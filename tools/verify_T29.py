"""verify_T29: flow in a motor's port, flow round the rocket's body, drag tables (PLAN 11 T29 "Checks first"; PLAN 8.10 and 8.19; ADR-032).

Run with the engine venv's Python (tools/verify_T29.ps1). Reads what tools/run_T29.py measured (results/T29/engine.json: engine parts; flow.json: flows worked out by the app's own
WebGPU kernels) and the page run tools/t29/e2e_T29.cjs (results/T29/ui.json); runs the repository checks and the unit tests itself. Results measured in the cloud or on GitHub's own
Windows machines count, as for T24 to T28; the last line names the sources used.

The published numbers and the exact solutions stand in this file and the errors are worked out here. Every threshold was written in the commit "T29: checks", before any engine code
(ADR-032). Never loosened (PLAN 11.0 rule 4).

Checks
  S1  Prandtl-Meyer expansion round a corner: pressure and Mach number behind the fan, pressure through the fan
  S2  cones in a supersonic stream against Taylor and Maccoll: pressure on the surface, angle of the shock
  S3  port flow: what the burning wall makes leaves through the nozzle, at the start, at the peak and at the end of the burn; it is the motor's own mass flow; the forces balance
  S4  port flow: Culick's solution for a long round port: both velocities, pressure drop
  S5  drag of ogive noses on a cylinder at supersonic speed against the published fit (McCoy, BRL 1981) and against a second method
  S6  the same nose below the speed of sound has no pressure drag (d'Alembert)
  S7  f32 on the graphics card against f64 in the engine, with the burning wall and with the body
  S8  port flow against the app's one-dimensional numbers: chamber pressure, core Mach number (SOL-15)
  W1  a sweep's points equal the same Mach numbers worked out one by one
  R1  meshes: cells of the presets for both new cases, memory estimate against what the solver takes
  R2  time estimate against the run
  B1  rockets of the examples: every asked Mach number runs to a converged flow whose mass balances
  D1  the drag table in Aerodynamics: the curve is the build-up's with the body's pressure drag from the table; the flight uses it; the build-up's own curve is what it was
  A1  every route in API_FEATURES answered as it should
  V1  the golden cases V-CFD-06 to V-CFD-09 pass
  Z1  projects from before T29: saved bytes, input hashes and solved values equal the code before T29, bit for bit
  P1  page run: every T29 ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests; no bare "null" on a page
  P2  page switch < PAGE_SWITCH_MS on every tab, first and later visits, also while a port flow is being worked out
  P3  contrast as T18 in four themes on every tab
  P4  keyboard: every control of every tab reached by Tab
  P5  the smallest and the largest window of the plan: nothing cut off, no sideways scrolling
  P6  both pictures are to scale and a probe reads what the engine reads there
  K1  no network module in the new engine code; the page code names no address
  Q1  PLAN rows frozen at T29; ADR-032; UI_SPEC rows; each case has its source; no product name in results/T29
  U1  T29 unit tests: 0 failed, 0 skipped
  H1  results current: the code hash in results/T29/metrics.json equals the hash of the code now

Prints one line per check and "verify_T29: PASS" only if all pass.
"""

from __future__ import annotations

import ast
import functools
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T29"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from verify_T28 import _fail, _le, _num, _rel, _true, kliegel_levine, pressure, pytest_summary  # noqa: E402

# ---- thresholds and published numbers (written in "T29: checks", before any engine code; ADR-032; never loosened, PLAN 11.0 rule 4)
# S1
PM_CASES = ((2.0, 10.0), (3.0, 15.0))                       # Mach number ahead of the corner, angle in degrees
PM_P, PM_MACH, PM_FAN = 0.01, 0.01, 0.02                    # pressure and Mach number behind the fan; mean error of the pressure through the fan over the pressure ahead
# S2 (PLAN 11 T29: 2 %)
CONES = ((2.0, 10.0), (2.0, 20.0), (3.0, 15.0))             # Mach number, half angle
CONE_P, CONE_SHOCK_DEG = 0.02, 1.0
# S3 (PLAN 11 T29: 0.5 %)
MASS_BALANCE, FORCE_BALANCE, MASS_FLOW = 0.005, 0.005, 0.001
INSTANTS = ("start", "peak", "end")
MOTORS = ("bates", "tubular", "star")
# S4: F. E. C. Culick, AIAA Journal 4(8), 1966, 1462-1464
CULICK_U, CULICK_V, CULICK_DP = 0.02, 0.03, 0.03            # of the speed on the axis, of the largest speed inwards, of the pressure drop
CULICK_LENGTH_MIN, CULICK_MACH = 5.0, (0.03, 0.2)           # port length over radius; Mach number on the axis at the port's end
# S5: R. L. McCoy, BRL ARBRL-TR-02293, 1981: standard deviation 5 % of the head's drag, half of it for noses longer than one calibre
OGIVES = ((3.0, 1.5), (3.0, 2.0), (3.0, 3.0), (5.0, 2.0), (5.0, 3.0))    # length of the nose in calibres, Mach number
OGIVE_CD = 0.05                                             # two standard deviations
# Owner's decision of 2026-12-31 (results/T29/failure_reports.md, FR-T29-01), after the first runs: every nose is also judged against a second method (tools/t29/ogive_exact.py: the same equations marched
# along the nose with the shock fitted) within 2 %, and McCoy's 5 % holds for four of the five. For the fifth his fit is itself 7.6 % off that method; how far the flow is from the fit there is printed, not judged.
OGIVE_EXACT = 0.02
FIT_OFF = (5.0, 2.0)
EXACT_CONES, EXACT_CONE_CP = ((3.0, 2.0), (3.0, 3.0)), 0.005    # the second method itself, on cones (length in calibres, Mach number) against Taylor and Maccoll
# S6
SUBSONIC_CD, SUBSONIC_MACH = 0.01, (0.4, 0.8)
# S7
F32_F64, F32_CASES = 1e-4, ("port", "body_supersonic", "body_subsonic")
# S8
PORT_PRESSURE, PORT_MACH, PORT_MACH_TO = 0.02, 0.05, 0.40   # the core Mach number is compared where it is below PORT_MACH_TO
# W1
SWEEP_CD = 0.005                                            # of the drag coefficient, plus SWEEP_CD_ABS
SWEEP_CD_ABS, SWEEP_POINTS_MIN = 5e-4, 5
# R1, R2
PRESETS = {"draft": 6_000, "coarse": 25_000, "medium": 100_000, "fine": 200_000}
PRESET_CELLS, MEMORY_TOL = 0.05, 0.02
RATE_TOL, TIME_FACTOR = 0.40, 3.0
# B1
ROCKETS_MIN, ROCKET_MACHS_MIN = 3, 3
# D1
TABLE_TOL = 1e-9
API_FEATURES = ("three_cases_offered", "port_without_grain_said", "port_unsolved_grain_said", "port_instants", "port_custom_time", "port_custom_outside_refused", "port_round_ports_exact", "port_other_ports_equivalent_said", "port_shape_refused",
                "port_inhibited_faces", "port_two_propellants", "port_estimate_and_case", "port_finish", "port_after_change_is_outdated", "port_compared_with_one_dimensional", "port_lines_start_at_the_wall",
                "body_without_rocket_said", "body_from_rocket", "body_fins_left_out_said", "body_no_angle_said", "body_altitude", "body_mach_near_one_said", "body_friction_refused", "body_estimate_and_case", "body_finish", "body_drag_by_part",
                "sweep_points", "sweep_table", "sweep_stopped_keeps_points", "sweep_wrong_points_refused", "sweep_one_field_kept", "estimate_presets", "estimate_memory_limit", "finish_judges_itself", "finish_wrong_size_refused",
                "probe", "line", "streamlines", "vtk", "field_every_name", "cpu_port", "cpu_body", "send_table", "send_leaves_out_unsettled_points", "send_without_table_refused", "aero_source_cfd", "aero_source_cfd_needs_table", "aero_overlay", "aero_table_of_another_shape_said",
                "aero_normal_force_stays", "flight_uses_table", "undo_send", "nozzle_case_as_before", "t28_project_opens", "history_without_field", "search_finds", "calc_steps", "report_section")
GOLDEN_CASES = ("V-CFD-06", "V-CFD-07", "V-CFD-08", "V-CFD-09")
OLD_EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model", "hybrid-n2o-htpb-blowdown", "hybrid-gox-htpb-regulated", "liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class")
OLD_RESULTS = ("solid", "aero", "cfd", "flight")
# pages
PAGE_SWITCH_MS = 150.0             # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5                # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 40
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("flowfield/Field, port", "flowfield/Field, body", "flowfield/Drag table", "solid/Port flow", "aero/Sweeps")
WINDOWS = ("1280x720", "1536x864", "1920x1080")
SCALE_TOL, PROBE_TOL = 0.01, 0.005
T29_IDS = ("UX-SM5", "UX-CF1", "UX-CF2", "UX-CF4", "UX-CF6", "UX-AE2", "CFD-03", "CFD-04", "SOL-09", "AER-04")
UI_FEATURES = ("three_cases", "nozzle_case_still", "port_instants", "port_custom_time", "port_mesh_live", "port_run", "port_run_progress", "port_run_cancel", "port_picture", "port_lines", "port_grain_drawn", "port_results", "port_one_dimensional",
               "body_altitude", "body_no_angle_said", "body_fins_said", "one_mach", "mach_sweep", "sweep_run", "sweep_progress", "sweep_stop", "sweep_point_shown", "body_picture", "body_drawn", "pressure_along_body", "drag_table", "drag_by_part", "drag_plot", "drag_csv",
               "send_to_aerodynamics", "send_said", "aero_curve", "aero_choice", "aero_choice_used", "aero_unavailable_why", "aero_other_shape_said", "port_tab_viewer", "port_tab_instants", "port_tab_run", "port_tab_field", "port_tab_core_flow_still", "port_tab_to_studio",
               "page_usable_while_running", "residuals", "badge", "probe", "line_probe", "png_header", "vtk", "stale_flag", "undo", "units", "wrong_input_said", "label_preliminary", "no_adapter_said")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx", "http.server", "socketserver")
NEW_CODE = ("cfd_host/port.py", "cfd_host/body.py", "cfd_host/sweep.py", "api/t29.py")
NEW_JS = ("cfd/kernels.wgsl", "cfd/solver.js", "cfd/run.js", "cfd/viewer.js", "cfd/portview.js", "pages/flowfield.js", "pages/solid_portflow.js")
UNIT_FILES_MIN = 5
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
UI_SOURCES = ("webview2", "chrome-cloud", "chrome-github", "github-windows-webview2")
RUN_HINT = "tools/run_T29.py"
PLAN_ROWS = ("Port flow (CFD-03, SOL-09)", "Outside of the rocket (CFD-04)", "Drag table to Aerodynamics (AER-04)", "Meshes, estimates and sweeps (CFD-08)", "Pages (UX-SM5, UX-CF1, UX-CF6, UX-AE2)")
UI_ROWS = ("UX-SM5", "UX-CF1", "UX-CF6", "UX-AE2")
SETTLED = ("converged", "floor")


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def need(doc, part: str, name: str = "engine"):
    if not doc:
        return None, f"results/T29/{name}.json not measured yet ({RUN_HINT} {name})"
    if doc.get("source") not in ENGINE_SOURCES:
        return None, f"{name}.json measured in {doc.get('source')!r}, not one of {', '.join(ENGINE_SOURCES)}"
    p = doc.get(part)
    if not p:
        return None, f"{name}.json has no '{part}' ({RUN_HINT} {name})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_flow(fl, part: str):
    """A flow counts only when the app's WebGPU kernels worked it out."""
    p, why = need(fl, part, "flow")
    if p is not None and (p.get("solver") != "webgpu" or not p.get("adapter")):
        return None, f"{part}: solved by {p.get('solver')!r} on {p.get('adapter')!r}, not by the WebGPU kernels"
    return p, why


def need_ui(ui):
    if not ui:
        return None, f"results/T29/ui.json not measured yet ({RUN_HINT} page)"
    if ui.get("source") not in UI_SOURCES:
        return None, f"ui.json from {ui.get('source')!r}, not one of {', '.join(UI_SOURCES)}"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


# ----------------------------------------------------------------------------- compressible flow, worked out here

def prandtl_meyer(m: float, g: float) -> float:
    """The angle nu(M) in degrees (NACA Report 1135, equation 171c)."""
    k = math.sqrt((g + 1) / (g - 1))
    b = math.sqrt(m * m - 1)
    return math.degrees(k * math.atan(b / k) - math.atan(b))


def after_corner(m: float, angle_deg: float, g: float) -> tuple[float, float]:
    """(Mach number, pressure over the pressure ahead) behind an expansion round a corner."""
    want, lo, hi = prandtl_meyer(m, g) + angle_deg, m, 80.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if prandtl_meyer(mid, g) < want else (lo, mid)
    m2 = 0.5 * (lo + hi)
    return m2, pressure(m2, g) / pressure(m, g)


def taylor_maccoll(m: float, half_angle_deg: float, g: float) -> tuple[float, float]:
    """(pressure on the cone over the pressure ahead, angle of the shock in degrees): the equation of Taylor and Maccoll from the shock down to the cone, the shock found by bisection."""
    def cone_of(beta: float) -> tuple[float, float]:
        mn = m * math.sin(beta)
        if mn <= 1.0:
            return 0.0, 1.0
        delta = math.atan(2 / math.tan(beta) * (mn * mn - 1) / (m * m * (g + math.cos(2 * beta)) + 2))
        p2 = 1 + 2 * g / (g + 1) * (mn * mn - 1)
        mn2 = math.sqrt((1 + 0.5 * (g - 1) * mn * mn) / (g * mn * mn - 0.5 * (g - 1)))
        m2 = mn2 / math.sin(beta - delta)
        v = 1 / math.sqrt(2 / ((g - 1) * m2 * m2) + 1)                     # speed over the largest speed
        y, t, h = [v * math.cos(beta - delta), -v * math.sin(beta - delta)], beta, -beta / 4000

        def slope(t, y):
            a = 0.5 * (g - 1) * (1 - y[0] ** 2 - y[1] ** 2)
            return [y[1], (y[1] ** 2 * y[0] - a * (2 * y[0] + y[1] / math.tan(t))) / (a - y[1] ** 2)]
        while True:
            k1 = slope(t, y)
            k2 = slope(t + h / 2, [y[i] + h / 2 * k1[i] for i in (0, 1)])
            k3 = slope(t + h / 2, [y[i] + h / 2 * k2[i] for i in (0, 1)])
            k4 = slope(t + h, [y[i] + h * k3[i] for i in (0, 1)])
            new = [y[i] + h / 6 * (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i]) for i in (0, 1)]
            if new[1] >= 0 or t + h <= 1e-4:                               # nothing flows through the cone
                s = -y[1] / (new[1] - y[1]) if new[1] != y[1] else 0.0
                vc = y[0] + s * (new[0] - y[0])
                mc = math.sqrt(2 / (g - 1) * vc * vc / (1 - vc * vc))
                return t + s * h, p2 * pressure(mc, g) / pressure(m2, g)
            y, t = new, t + h
    lo, hi, want = math.asin(1 / m), math.radians(75), math.radians(half_angle_deg)
    for _ in range(60):                                                    # the weak shock: the cone's angle grows with the shock's
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if cone_of(mid)[0] < want else (lo, mid)
    return cone_of(0.5 * (lo + hi))[1], math.degrees(0.5 * (lo + hi))


def head_drag(calibres: float, m: float, ogive: float = 1.0) -> float:
    """Drag coefficient of a pointed nose on a cylinder (base not counted): R. L. McCoy, MC DRAG, BRL ARBRL-TR-02293, February 1981, supersonic head drag; `ogive` 1: tangent ogive, 0: cone."""
    t, b = 1.0 / calibres, math.sqrt(m * m - 1)
    c1, c2, c3, c4 = 0.7156 - 0.5313 * ogive + 0.5950 * ogive ** 2, 0.0796 + 0.0779 * ogive, 1.587 + 0.049 * ogive, 0.1122 + 0.1658 * ogive
    return (c1 - c2 * t * t) * (t * b) ** (c3 + c4 * t) / (m * m - 1)


# ----------------------------------------------------------------------------- flows by the WebGPU kernels

def _by(rows, *keys) -> dict:
    return {tuple(r.get(k) for k in keys): r for r in rows or []}


def s1(fl):
    p, why = need_flow(fl, "prandtl_meyer")
    if p is None:
        return False, why
    rows, probs, worst = _by(p.get("rows"), "mach", "angle_deg"), [], [0.0, 0.0, 0.0]
    for m, a in PM_CASES:
        r = rows.get((m, a)) or {}
        g = _num(r.get("gamma"))
        m2, ratio = after_corner(m, a, g) if g > 1 else (math.nan, math.nan)
        e = (_rel(r.get("wall_p_ratio"), ratio), _rel(r.get("wall_mach"), m2), _num(r.get("fan_error")))
        if not all(_le(x, tol) for x, tol in zip(e, (PM_P, PM_MACH, PM_FAN))):
            probs.append(f"Mach {m}, {a} deg: pressure {r.get('wall_p_ratio')} against {ratio:.4f}, Mach {r.get('wall_mach')} against {m2:.4f}, fan {r.get('fan_error')}")
        else:
            worst = [max(w, abs(x)) for w, x in zip(worst, e)]
    return _fail(probs) if probs else (True, f"{len(PM_CASES)} corners: pressure {worst[0] * 100:.2f} % (<= {PM_P * 100:g} %), Mach {worst[1] * 100:.2f} % (<= {PM_MACH * 100:g} %), through the fan {worst[2] * 100:.2f} % (<= {PM_FAN * 100:g} %)")


def s2(fl):
    p, why = need_flow(fl, "cones")
    if p is None:
        return False, why
    rows, probs, worst = _by(p.get("rows"), "mach", "half_angle_deg"), [], [0.0, 0.0]
    for m, a in CONES:
        r = rows.get((m, a)) or {}
        g = _num(r.get("gamma"))
        ratio, beta = taylor_maccoll(m, a, g) if g > 1 else (math.nan, math.nan)
        e = _rel(r.get("surface_p_ratio"), ratio), _num(r.get("shock_angle_deg")) - beta
        if r.get("verdict") not in SETTLED or not _le(e[0], CONE_P) or not _le(e[1], CONE_SHOCK_DEG):
            probs.append(f"Mach {m}, {a} deg: {r.get('verdict')}, pressure {r.get('surface_p_ratio')} against {ratio:.4f}, shock {r.get('shock_angle_deg')} deg against {beta:.2f}")
        else:
            worst = [max(w, abs(x)) for w, x in zip(worst, e)]
    return _fail(probs) if probs else (True, f"{len(CONES)} cones: pressure {worst[0] * 100:.2f} % (<= {CONE_P * 100:g} %), shock {worst[1]:.2f} deg (<= {CONE_SHOCK_DEG:g})")


def s3(fl):
    p, why = need_flow(fl, "ports")
    if p is None:
        return False, why
    rows, probs, worst = _by(p.get("rows"), "motor", "instant"), [], [0.0, 0.0, 0.0]
    for motor in MOTORS:
        for at in INSTANTS:
            r = rows.get((motor, at)) or {}
            e = _num(r.get("mass_balance")), _num(r.get("force_balance")), _rel(r.get("mass_flow_kg_s"), r.get("motor_mass_flow_kg_s"))
            if r.get("status") != "solved" or r.get("verdict") not in SETTLED or not all(_le(x, tol) for x, tol in zip(e, (MASS_BALANCE, FORCE_BALANCE, MASS_FLOW))):
                probs.append(f"{motor}, {at}: {r.get('status')}, {r.get('verdict')}, mass balance {r.get('mass_balance')}, forces {r.get('force_balance')}, flow {r.get('mass_flow_kg_s')} kg/s of the motor's {r.get('motor_mass_flow_kg_s')}")
            else:
                worst = [max(w, abs(x)) for w, x in zip(worst, e)]
    return _fail(probs) if probs else (True, f"{len(MOTORS)} motors at {len(INSTANTS)} instants converge: mass balance {worst[0] * 100:.2f} % (<= {MASS_BALANCE * 100:g} %), forces {worst[1] * 100:.2f} % (<= {FORCE_BALANCE * 100:g} %), the motor's own flow to {worst[2] * 100:.3f} %")


def s4(fl):
    p, why = need_flow(fl, "culick")
    if p is None:
        return False, why
    e = {"speed along the port": (p.get("axial_error"), CULICK_U), "speed inwards": (p.get("radial_error"), CULICK_V), "pressure drop": (p.get("pressure_drop_error"), CULICK_DP)}
    probs = [f"{k} off by {v} (<= {tol:g})" for k, (v, tol) in e.items() if not _le(v, tol)]
    if not _num(p.get("length_over_radius")) >= CULICK_LENGTH_MIN or not CULICK_MACH[0] <= _num(p.get("centre_mach")) <= CULICK_MACH[1]:
        probs.append(f"port {p.get('length_over_radius')} radii long, Mach {p.get('centre_mach')} on the axis at its end")
    return _fail(probs) if probs else (True, ", ".join(f"{k} {abs(_num(v)) * 100:.2f} % (<= {tol * 100:g} %)" for k, (v, tol) in e.items()))


@functools.lru_cache(maxsize=None)
def second_method(calibres: float, m: float, shape: str = "ogive") -> float:
    """Head drag by tools/t29/ogive_exact.py, about seven seconds each."""
    sys.path.insert(0, str(ROOT / "tools" / "t29"))
    import ogive_exact
    return ogive_exact.drag(calibres, m, shape)


def s5(fl):
    p, why = need_flow(fl, "ogives")
    if p is None:
        return False, why
    rows, probs, text = _by(p.get("rows"), "calibres", "mach"), [], []
    for n, m in EXACT_CONES:
        e = _rel(second_method(n, m, "cone"), (taylor_maccoll(m, math.degrees(math.atan(0.5 / n)), 1.4)[0] - 1) / (0.7 * m * m))
        if not _le(e, EXACT_CONE_CP):
            probs.append(f"the second method on a cone of {n:g} calibres at Mach {m:g}: {e * 100:+.2f} % off Taylor and Maccoll")
    for n, m in OGIVES:
        r = rows.get((n, m)) or {}
        fit, exact = head_drag(n, m), second_method(n, m)
        e, x, off = _rel(r.get("cd"), fit), _rel(r.get("cd"), exact), (n, m) == FIT_OFF
        if r.get("verdict") not in SETTLED or not _le(x, OGIVE_EXACT) or not (off or _le(e, OGIVE_CD)) or not _le(_num(r.get("gamma")) - 1.4, 1e-9):
            probs.append(f"{n:g} calibres at Mach {m:g}: {r.get('verdict')}, drag {r.get('cd')} against {exact:.4f} ({x * 100:+.1f} %) and McCoy's {fit:.4f} ({e * 100:+.1f} %)")
        else:
            text.append(f"{n:g} cal Mach {m:g} {x * 100:+.1f} % ({e * 100:+.1f} %{', not judged: FR-T29-01' if off else ''})")
    return _fail(probs) if probs else (True, ", ".join(text) + f": off the second method (<= {OGIVE_EXACT * 100:g} %) and in brackets off McCoy's fit (<= {OGIVE_CD * 100:g} %)")


def s6(fl):
    p, why = need_flow(fl, "subsonic")
    if p is None:
        return False, why
    ok = p.get("verdict") in SETTLED and _le(p.get("cd"), SUBSONIC_CD) and SUBSONIC_MACH[0] <= _num(p.get("mach")) <= SUBSONIC_MACH[1]
    return ok, f"pressure drag {p.get('cd')} at Mach {p.get('mach')}, {p.get('verdict')} (<= {SUBSONIC_CD:g})"


def s7(fl):
    p, why = need_flow(fl, "f32_f64")
    if p is None:
        return False, why
    rows = {r.get("case"): r for r in p.get("rows") or []}
    probs = [f"{c}: {(rows.get(c) or {}).get('iterations')} iterations, largest difference {(rows.get(c) or {}).get('largest')}" for c in F32_CASES
             if not _num((rows.get(c) or {}).get("iterations")) >= 100 or not _le((rows.get(c) or {}).get("largest"), F32_F64)]
    return _fail(probs) if probs else (True, f"{len(F32_CASES)} cases: largest difference {max(_num(rows[c]['largest']) for c in F32_CASES):.1e} (<= {F32_F64:g})")


def s8(fl):
    p, why = need_flow(fl, "ports")
    if p is None:
        return False, why
    rows, probs, worst, n = _by(p.get("rows"), "motor", "instant"), [], [0.0, 0.0], 0
    for motor in MOTORS:
        for at in INSTANTS:
            r = rows.get((motor, at)) or {}
            g, rc = _num(r.get("gamma")), _num(r.get("throat_curvature"))
            cd = kliegel_levine(g, rc) if g > 1 and rc > 0 else math.nan
            e = _rel(_num(r.get("nozzle_total_pressure_Pa")) * cd, r.get("motor_pressure_Pa"))
            if not _le(e, PORT_PRESSURE):
                probs.append(f"{motor}, {at}: total pressure at the nozzle {r.get('nozzle_total_pressure_Pa')} Pa, the motor's {r.get('motor_pressure_Pa')} Pa: {e * 100:+.2f} % with the throat's flow coefficient")
            else:
                worst[0] = max(worst[0], abs(e))
            for k, c in enumerate(r.get("core") or []):
                if not _num(c.get("mach_1d")) < PORT_MACH_TO:
                    continue
                d = _rel(c.get("mach"), c.get("mach_1d"))
                n += 1
                if not _le(d, PORT_MACH):
                    probs.append(f"{motor}, {at}, grain {k + 1}: Mach {c.get('mach')} against {c.get('mach_1d')}")
                else:
                    worst[1] = max(worst[1], abs(d))
    if n < 6:
        probs.append(f"{n} core Mach numbers compared (>= 6)")
    return _fail(probs) if probs else (True, f"chamber pressure within {worst[0] * 100:.2f} % (<= {PORT_PRESSURE * 100:g} %), {n} core Mach numbers within {worst[1] * 100:.1f} % of SOL-15's (<= {PORT_MACH * 100:g} %)")


def w1(fl):
    p, why = need_flow(fl, "sweep")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    if len(rows) < SWEEP_POINTS_MIN or not any(_num(r.get("mach")) < 1 for r in rows) or not any(_num(r.get("mach")) > 1 for r in rows):
        probs.append(f"{len(rows)} points (>= {SWEEP_POINTS_MIN}, on both sides of Mach 1)")
    for r in rows:
        off = abs(_num(r.get("cd_sweep")) - _num(r.get("cd_alone")))
        if r.get("verdict") not in SETTLED or r.get("verdict_alone") not in SETTLED or not off <= SWEEP_CD * abs(_num(r.get("cd_alone"))) + SWEEP_CD_ABS:
            probs.append(f"Mach {r.get('mach')}: {r.get('cd_sweep')} ({r.get('verdict')}) in the sweep, {r.get('cd_alone')} ({r.get('verdict_alone')}) alone")
        else:
            worst = max(worst, off)
    return _fail(probs) if probs else (True, f"{len(rows)} points, largest difference of the drag coefficient {worst:.1e} (<= {SWEEP_CD * 100:g} % and {SWEEP_CD_ABS:g})")


def r1(eng, fl):
    p, why = need(eng, "meshes")
    if p is None:
        return False, why
    m, why = need_flow(fl, "memory")
    if m is None:
        return False, why
    probs, worst, rows = [], 0.0, _by(p.get("rows"), "source", "preset")
    for case in ("solid", "design"):
        probs += [f"{case} {k}: {(rows.get((case, k)) or {}).get('cells')} cells, not {n:,}" for k, n in PRESETS.items() if not _le(_rel((rows.get((case, k)) or {}).get("cells"), n), PRESET_CELLS)]
    runs = m.get("rows") or []
    if len(runs) < 3:
        probs.append(f"{len(runs)} runs with their memory (>= 3)")
    for r in runs:
        e = _rel(r.get("estimated_bytes"), r.get("allocated_bytes"))
        if not _le(e, MEMORY_TOL):
            probs.append(f"{r.get('case')}: {r.get('estimated_bytes')} bytes estimated, {r.get('allocated_bytes')} taken")
        else:
            worst = max(worst, abs(e))
    return _fail(probs) if probs else (True, f"{len(PRESETS)} presets for both cases within {PRESET_CELLS * 100:g} %; memory estimate {worst * 100:.2f} % off (<= {MEMORY_TOL * 100:g} %)")


def r2(fl):
    p, why = need_flow(fl, "time_estimate")
    if p is None:
        return False, why
    rows, probs, rate, total = p.get("rows") or [], [], 0.0, 1.0
    if len(rows) < 3 or not {"solid", "design"} <= {r.get("source") for r in rows}:
        probs.append(f"{len(rows)} runs of {sorted({str(r.get('source')) for r in rows})} (>= 3, both new cases)")
    for r in rows:
        e = _rel(r.get("estimated_ms_per_iteration"), r.get("ms_per_iteration"))
        t = _num(r.get("estimated_s")) / _num(r.get("seconds")) if _num(r.get("seconds")) > 0 else math.nan
        if not _le(e, RATE_TOL) or not 1 / TIME_FACTOR <= t <= TIME_FACTOR:
            probs.append(f"{r.get('case')}: {r.get('estimated_ms_per_iteration')} ms per iteration estimated, {r.get('ms_per_iteration')} measured; {r.get('estimated_s')} s against {r.get('seconds')} s")
        else:
            rate, total = max(rate, abs(e)), max(total, t, 1 / t)
    return _fail(probs) if probs else (True, f"{len(rows)} runs: time per iteration within {rate * 100:.0f} % (<= {RATE_TOL * 100:g} %), whole run within a factor of {total:.1f} (<= {TIME_FACTOR:g})")


# ----------------------------------------------------------------------------- the app's rockets, Aerodynamics, routes, old projects

def b1(fl):
    p, why = need_flow(fl, "rockets")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    names = {r.get("rocket") for r in rows}
    if len(names) < ROCKETS_MIN:
        probs.append(f"{len(names)} rockets (>= {ROCKETS_MIN})")
    for n in sorted(map(str, names)):
        mine = [r for r in rows if str(r.get("rocket")) == n]
        if len(mine) < ROCKET_MACHS_MIN or not any(_num(r.get("mach")) < 1 for r in mine) or not any(_num(r.get("mach")) > 1 for r in mine):
            probs.append(f"{n}: {len(mine)} Mach numbers (>= {ROCKET_MACHS_MIN}, on both sides of Mach 1)")
        for r in mine:
            if r.get("status") != "solved" or r.get("verdict") not in SETTLED or not _le(r.get("mass_balance"), MASS_BALANCE) or not math.isfinite(_num(r.get("cd"))):
                probs.append(f"{n} at Mach {r.get('mach')}: {r.get('status')}, {r.get('verdict')}, mass balance {r.get('mass_balance')}, drag {r.get('cd')}")
            else:
                worst = max(worst, abs(_num(r["mass_balance"])))
    return _fail(probs) if probs else (True, f"{len(names)} rockets, {len(rows)} points converge; mass balance {worst * 100:.2f} % (<= {MASS_BALANCE * 100:g} %)")


def d1(eng):
    p, why = need(eng, "drag_table")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    if len(rows) < 4:
        probs.append(f"{len(rows)} Mach numbers (>= 4)")
    for r in rows:
        off = _num(r.get("cd")) - (_num(r.get("cd_without_body_pressure")) + _num(r.get("cd_body_pressure")))
        if not _le(off, TABLE_TOL):
            probs.append(f"Mach {r.get('mach')}: {r.get('cd')} is not {r.get('cd_without_body_pressure')} + {r.get('cd_body_pressure')}")
        else:
            worst = max(worst, abs(off))
    probs += _true(p, ("build_up_as_before", "flight_source_named", "ends_held", "other_shape_warned"), "Aerodynamics")
    a, b = _num(p.get("apogee_build_up_m")), _num(p.get("apogee_cfd_m"))
    if not (a > 0 and b > 0 and a != b):
        probs.append(f"apogee {p.get('apogee_build_up_m')} m with the build-up, {p.get('apogee_cfd_m')} m with the table")
    return _fail(probs) if probs else (True, f"{len(rows)} points: the build-up with the table's pressure drag to {worst:.0e}; the flight uses it: apogee {b:.1f} m against {a:.1f} m")


def a1(eng):
    p, why = need(eng, "api")
    if p is None:
        return False, why
    probs = _true(p, API_FEATURES, "api")
    return _fail(probs) if probs else (True, f"{len(API_FEATURES)} features answered as they should")


def v1(eng):
    p, why = need(eng, "golden")
    if p is None:
        return False, why
    rows = {r.get("id"): r for r in p.get("cases") or []}
    probs = [f"{c}: {(rows.get(c) or {}).get('status')} {str((rows.get(c) or {}).get('summary'))[:120]}" for c in GOLDEN_CASES if (rows.get(c) or {}).get("status") != "pass"]
    return _fail(probs) if probs else (True, f"{len(GOLDEN_CASES)} cases pass")


def z1(eng):
    p, why = need(eng, "unchanged")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append("the commit compared with is not recorded")
    for kind in OLD_RESULTS:
        if sum(str(r.get("case")).startswith(kind) and r.get("what") == "result" for r in rows) < 3:
            probs.append(f"{kind}: fewer than 3 solved results compared")
    for c in OLD_EXAMPLES:
        probs += [f"{c} {k}: not compared" for k in ("input_hash", "file") if not any(r.get("case") == c and r.get("what") == k for r in rows)]
    probs += [f"{r.get('case')} {r.get('what')}: differs" for r in rows if not r.get("before") or r.get("before") != r.get("now")]
    if probs:
        return _fail(probs)
    return True, f"{len(OLD_EXAMPLES)} projects and {sum(r.get('what') == 'result' for r in rows)} results, {len(rows)} digests equal {p['before_commit'][:7]}"


# ----------------------------------------------------------------------------- the page run

def p1(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, cov, feat = [], u.get("ids") or {}, u.get("features") or {}
    for i in T29_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    probs += [f"feature {f}: {feat.get(f)}" for f in UI_FEATURES if feat.get(f) is not True]
    probs += [f"{u.get(k)} {k.replace('_', ' ')}" for k in ("console_errors", "external_requests", "stray_words") if u.get(k) != 0]
    return _fail(probs) if probs else (True, f"{len(T29_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests")


def p2(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    sw, probs, worst = u.get("page_switch") or {}, [], 0.0
    for key in NEW_TABS:
        r = sw.get(key) or {}
        times = [_num(r.get("first_ms")), *(_num(x) for x in r.get("later_ms") or [])]
        if len(times) < LATER_VISITS_MIN + 1:
            probs.append(f"{key}: {len(times) - 1} later visits (>= {LATER_VISITS_MIN})")
        elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in times):
            probs.append(f"{key}: {[round(x, 1) for x in times]} ms (< {PAGE_SWITCH_MS:g})")
        else:
            worst = max(worst, *times)
    run = [_num(x) for x in (u.get("while_running") or {}).get("switch_ms") or []]
    if len(run) < LATER_VISITS_MIN or not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in run):
        probs.append(f"while a flow is worked out: {[round(x, 1) for x in run]} ms ({LATER_VISITS_MIN} visits < {PAGE_SWITCH_MS:g})")
    return _fail(probs) if probs else (True, f"{len(NEW_TABS)} tabs, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms; during a run {max(run):.1f} ms (< {PAGE_SWITCH_MS:g})")


def p3(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, c = [], u.get("contrast") or {}
    for th in THEMES:
        t = c.get(th) or {}
        if not _num(t.get("samples")) >= CONTRAST_SAMPLES_MIN:
            probs.append(f"{th}: {t.get('samples')} samples (>= {CONTRAST_SAMPLES_MIN})")
        if not _num(t.get("worst_text")) >= TEXT_CONTRAST:
            probs.append(f"{th}: text {t.get('worst_text')} ({t.get('worst_text_where')}) (>= {TEXT_CONTRAST})")
        if not _num(t.get("worst_line")) >= LINE_CONTRAST:
            probs.append(f"{th}: lines {t.get('worst_line')} ({t.get('worst_line_where')}) (>= {LINE_CONTRAST})")
        if missing := set(NEW_TABS) - set(t.get("tabs") or []):
            probs.append(f"{th}: not sampled on {sorted(missing)}")
    return _fail(probs) if probs else (True, f"{len(THEMES)} themes on {len(NEW_TABS)} tabs: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}")


def p4(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, tabs = [], (u.get("keyboard") or {}).get("tabs") or {}
    for key in NEW_TABS:
        r = tabs.get(key) or {}
        if not (_num(r.get("focusable")) > 0 and r.get("reached") == r.get("focusable")):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab")
    return _fail(probs) if probs else (True, f"{len(NEW_TABS)} tabs: every control reached by Tab")


def p5(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, w = [], u.get("windows") or {}
    for size in WINDOWS:
        for key in NEW_TABS:
            r = (w.get(size) or {}).get(key)
            if not r:
                probs.append(f"{size} {key}: not looked at")
            elif r.get("sideways_px") != 0 or r.get("cut_off") != []:
                probs.append(f"{size} {key}: {r.get('sideways_px')} px sideways, cut off {str(r.get('cut_off'))[:100]}")
    return _fail(probs) if probs else (True, f"{len(NEW_TABS)} tabs in {len(WINDOWS)} window sizes: nothing cut off")


def p6(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, worst, off, n = [], 0.0, 0.0, 0
    for case in ("port", "body"):
        s = (u.get("scale") or {}).get(case) or {}
        if len(s.get("rows") or []) < 3 or len(s.get("probes") or []) < 3:
            probs.append(f"{case}: {len(s.get('rows') or [])} lengths and {len(s.get('probes') or [])} probes (>= 3 of each)")
        for r in s.get("rows") or []:
            e = _rel(_num(r.get("drawn_px")) / _num(s.get("px_per_m")), r.get("size_m"))
            if not _le(e, SCALE_TOL):
                probs.append(f"{case}, {r.get('what')}: drawn {r.get('drawn_px')} px, {e * 100:+.2f} %")
            else:
                worst, n = max(worst, abs(e)), n + 1
        for r in s.get("probes") or []:
            e = _rel(r.get("page"), r.get("engine"))
            if not _le(e, PROBE_TOL):
                probs.append(f"{case}, probe {r.get('what')}: page {r.get('page')}, engine {r.get('engine')}")
            else:
                off = max(off, abs(e))
    return _fail(probs) if probs else (True, f"{n} lengths within {worst * 100:.2f} % of one scale (<= {SCALE_TOL * 100:g} %); probes within {off * 100:.2f} % of the engine (<= {PROBE_TOL * 100:g} %)")


# ----------------------------------------------------------------------------- repository checks

def k1(root: Path = ROOT):
    probs, pkg, js = [], root / "engine" / "rocketstudio", root / "app" / "ui" / "shell" / "js"
    for rel in NEW_CODE:
        f = pkg / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else ([node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else [])
            probs += [f"{rel} imports {nm}" for nm in names if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES)]
    for rel in NEW_JS:
        f = js / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        probs += [f"{rel} names {m}" for m in re.findall(r"https?://[^\s\"'`)]+", f.read_text(encoding="utf-8")) if not m.startswith("http://www.w3.org/")]
    return _fail(probs) if probs else (True, f"{len(NEW_CODE)} engine files open no connection; {len(NEW_JS)} page files name no address")


def q1(root: Path = ROOT):
    probs = []
    plan, spec = ((root / f).read_text(encoding="utf-8") for f in ("PLAN.md", "UI_SPEC.md"))
    for row in PLAN_ROWS:
        if "frozen at T29" not in next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), ""):
            probs.append(f"PLAN row '{row}' is not frozen at T29")
    probs += [f"UI_SPEC has no change row for {i}" for i in UI_ROWS if not any(i in ln and "T29" in ln for ln in spec.splitlines() if ln.startswith("|"))]
    if not list((root / "docs" / "adr").glob("ADR-032*.md")):
        probs.append("ADR-032 missing")
    for c in GOLDEN_CASES:
        f = root / "validation" / "cases" / c / "source.md"
        if not f.is_file() or "Citation:" not in f.read_text(encoding="utf-8"):
            probs.append(f"{c}: source.md without a citation")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T29"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    return _fail(probs) if probs else (True, f"{len(PLAN_ROWS)} PLAN rows frozen at T29; {len(UI_ROWS)} UI_SPEC rows; ADR-032; {len(GOLDEN_CASES)} cases with their sources")


def u1():
    tests = sorted(str(p) for p in (ROOT / "engine" / "tests" / "unit").glob("test_t29_*.py"))
    if len(tests) < UNIT_FILES_MIN:
        return False, f"only {len(tests)} T29 test files (>= {UNIT_FILES_MIN})"
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t29" / "test_verify_T29.py")],
                       capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=str(ROOT / "engine")), cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t29.txt").write_text((p.stdout + p.stderr).replace(str(Path.home()), "~"), encoding="utf-8")
    tail = pytest_summary(p.stdout)
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h1(m):
    if not m:
        return False, f"results/T29/metrics.json missing ({RUN_HINT} report)"
    from run_T29 import code_hash
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, fl, ui, m):
    return [
        ("S1 Prandtl-Meyer expansion (CFD-04, V-CFD-06)", lambda: s1(fl)),
        ("S2 cones against Taylor and Maccoll (CFD-04, V-CFD-07)", lambda: s2(fl)),
        ("S3 port flow: mass and forces (CFD-03, SOL-09)", lambda: s3(fl)),
        ("S4 port flow against Culick (CFD-03, V-CFD-08)", lambda: s4(fl)),
        ("S5 ogive noses against McCoy and a second method (CFD-04, V-CFD-09)", lambda: s5(fl)),
        ("S6 no pressure drag below the speed of sound (CFD-04)", lambda: s6(fl)),
        ("S7 f32 on the graphics card vs f64", lambda: s7(fl)),
        ("S8 port flow against the one-dimensional numbers (SOL-15)", lambda: s8(fl)),
        ("W1 sweep as single runs (CFD-04)", lambda: w1(fl)),
        ("R1 meshes and memory (CFD-08)", lambda: r1(eng, fl)),
        ("R2 time estimate (UX-CF1)", lambda: r2(fl)),
        ("B1 rockets of the examples (CFD-04)", lambda: b1(fl)),
        ("D1 drag table in Aerodynamics (AER-04)", lambda: d1(eng)),
        ("A1 API", lambda: a1(eng)),
        ("V1 golden cases", lambda: v1(eng)),
        ("Z1 projects as before T29, bit for bit", lambda: z1(eng)),
        ("P1 page run: IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard", lambda: p4(ui)),
        ("P5 window sizes", lambda: p5(ui)),
        ("P6 pictures to scale, probes (UX-CF2)", lambda: p6(ui)),
        ("K1 nothing reaches out", k1),
        ("Q1 frozen rows, ADR-032, sources", q1),
        ("U1 T29 unit tests", u1),
        ("H1 results current", lambda: h1(m)),
    ]


def main() -> int:
    eng, fl, ui, m = (load(f"{n}.json") for n in ("engine", "flow", "ui", "metrics"))
    failed = 0
    for label, fn in checks(eng, fl, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        failed += ok is not True
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T29: FAIL ({failed} failed)" if failed else f"verify_T29: PASS (engine: {eng['source']}, flows: {fl['source']} on {fl.get('adapter')}, page: {ui['source']})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
