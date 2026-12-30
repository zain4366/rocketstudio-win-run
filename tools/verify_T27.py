"""verify_T27: the liquid engine pages, two nozzle contours by the method of characteristics, the nozzle as a solid (PLAN 11 T27 "Checks first"; PLAN 8.17; ADR-030).

Run with the engine venv's Python (tools/verify_T27.ps1). Reads what tools/run_T27.py measured (results/T27/engine.json), what FreeCAD read from the STEP files
(results/T27/freecad.json, tools/t27/freecad_read.py) and the page run tools/t27/e2e_T27.cjs (results/T27/ui.json); runs the repository checks and the unit tests itself.
Results measured in the cloud or on GitHub's own Windows machines count, as for T24 to T26; the last line names the sources used (ADR-030 decision 1).

The published numbers stand in this file and the errors are worked out here; volumes are worked out here from the formulas of the wall, not from the app's points. Every
threshold was written in the commit "T27: checks", before any engine code (ADR-030). Never loosened (PLAN 11.0 rule 4).

Checks
  M1  Prandtl-Meyer function: the printed table of NACA Report 1135, the closed form worked out here for five gammas, its inverse, its limits
  M2  minimum-length nozzle by the method of characteristics: area ratio and exit Mach number against isentropic flow <= MOC_TOL, plane and round; in plane flow the angle
      at the throat is half the Prandtl-Meyer angle; uniform parallel flow at the exit; thrust equal to the ideal nozzle's
  M3  truncated ideal contour (NOZ-01) against two published nozzles: DLR (Stark 2010) and Institut Pprime (Bakulu 2020)
  M4  the two contours as the page builds them: throat, exit and length as asked for; angles fall without a kink; twice the net changes nothing that matters; what cannot be
      built is refused with the reason
  X1  STL (NOZ-06): read back from its bytes: every edge shared by two triangles, outward, millimetres, volume against the formulas <= VOLUME_TOL
  X2  STEP (NOZ-06): opened in FreeCAD: one valid closed solid with the same length and diameters <= STEP_DIM_TOL and the volume <= VOLUME_TOL
  X3  what the page saves: file names, units, no path of this computer; refused while the result is outdated
  G1  3-D preview (NOZ-05): the shape that is exported, closed, fast enough to follow typing
  E1  examples (SH-09): the sea-level oxygen and kerosene engine and the lunar-module-class engine open and solve to the end; the second against NASA's numbers
  A1  every route in API_FEATURES answered as it should
  V1  the golden cases V-MOC-01 to V-MOC-03 pass
  Z1  projects from before T27: saved bytes, input hashes and solved values (motors, hybrids, liquid engines, nozzles) equal the code before T27, bit for bit
  P1  page run: every T27 ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests; no bare "null" on a page
  P2  page switch < PAGE_SWITCH_MS on every new tab, first and later visits
  P3  contrast as T18 in four themes on every new tab
  P4  keyboard: every control of every new tab reached by Tab
  P5  the smallest and the largest window of the plan: nothing cut off, no sideways scrolling
  P6  the engine drawing is to scale (UX-L2)
  J1  the pressure drop of the cooling jacket is marked as not validated wherever the pages show it (ADR-029)
  K1  no network module in the new engine code; the page code names no address
  Q1  PLAN rows frozen at T27; ADR-030; UI_SPEC rows; each case has its source; no product name in results/T27
  U1  T27 unit tests: 0 failed, 0 skipped
  H1  results current: the code hash in results/T27/metrics.json equals the hash of the code now

Prints one line per check and "verify_T27: PASS" only if all pass.
"""

from __future__ import annotations

import ast
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T27"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

LB, IN = 0.45359237, 0.0254
# ---- thresholds and published numbers (written in "T27: checks", before any engine code; ADR-030; never loosened, PLAN 11.0 rule 4)
# M1: NACA Report 1135 (1953), Table II, gamma 1.4: Mach number: angle in degrees, printed to 0.01 deg or better
PM_TABLE = {1.5: 11.91, 2.0: 26.38, 2.5: 39.12, 3.0: 49.76, 4.0: 65.78, 5.0: 76.92}
PM_TABLE_TOL_DEG = 0.0055          # half of the last printed digit, and the table's own rounding
PM_GAMMAS = (1.1, 1.2, 1.3, 1.4, 5.0 / 3.0)
PM_TOL_DEG = 1e-9
PM_INVERSE_TOL = 1e-9
# M2
MOC_TOL = 0.005                    # PLAN T27: exit Mach number and area ratio vs isentropic <= 0.5 %
MOC_CASES_MIN = 12                 # of each kind, plane and round
MOC_EXIT_ANGLE_DEG = 0.1
MOC_THRUST_TOL = 0.005
# M3: {quantity: (published value, tolerance)}; relative for lengths and Mach numbers, degrees for angles
TIC_REF = {
    # R. Stark, dissertation, RWTH Aachen 2010, Table 3.1: nitrogen, design Mach number 5.15, throat radius 10 mm, length 148.25 mm; wall Mach number at the exit:
    # R. Stark and C. Genin, "Flow Separation in Rocket Nozzles under High Altitude Condition" (the same nozzle)
    "DLR": {"exit_radius_m": (0.010 * math.sqrt(20.6), 0.02), "exit_angle_deg": (5.7, 0.5), "exit_wall_mach": (4.4, 0.02)},
    # F. Bakulu et al., "Jet resonance in truncated ideally contoured nozzle", arXiv 2007.04704: air, Mach 3.5, throat 38 mm, length 182.7 mm, exit 97 mm
    "Pprime": {"exit_radius_m": (0.0485, 0.02)}}
# M4
BUILT_TOL = 1e-6                   # throat, exit and length of the wall against what was asked for
NET_TOL = 0.001                    # radius anywhere with twice the net, relative to the exit radius
KINK_DEG = 1.5                     # largest change of the wall angle between neighbouring points after the throat arc
PEAK_RADII = 2.0                   # corrected check (ADR-030, "A correction to M4"): a round ideal contour is steepest just behind the throat, not at the end of its expansion
WALLS_MIN = 8
REFUSED_WALLS = ("tic_too_short", "tic_needs_gamma", "moc_needs_gamma", "exit_not_larger")
# X1, X2
SOLIDS = ("conical, gas", "bell, gas", "conical, wall", "bell, wall", "tic, gas", "moc, gas", "tic, wall", "moc, wall", "bell with chamber, gas", "bell with chamber, wall")
VOLUME_TOL = 0.005                 # PLAN T27: volume vs analytic <= 0.5 %
STL_DIM_TOL = 0.001                # a round body is a polygon in an STL
STEP_DIM_TOL = 1e-6                # PLAN T27: "opens in FreeCAD with the same dimensions"
# X3
EXPORT_KINDS = ("dxf", "csv", "stl", "step")
# G1
SCENE_S = 1.0                      # UX-P6: anything longer has to show progress
CONTOUR_S = 1.0
# E1
EXAMPLES_NEW = ("liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class")
LM_REF = {"thrust_vac_N": (15568.8, 0.01), "isp_vac_s": (311.8, 0.03), "mdot_oxidizer_kg_s": (6.9 * LB, 0.03), "mdot_fuel_kg_s": (4.3 * LB, 0.03),
          "throat_area_m2": (16.44 * IN ** 2, 0.05), "exit_diameter_m": (31.0 * IN, 0.05)}             # as verify_T26 L1; thrust 3,500 lbf nominal
MASS_TOL = 0.001
SUMMERFIELD = 0.4
API_FEATURES = ("nozzle_defaults_liquid", "nozzle_reads_liquid", "nozzle_liquid_refuses_geometry", "nozzle_tic_solves", "nozzle_moc_solves", "nozzle_preview_uses_the_gas", "nozzle_scene",
                "nozzle_scene_wall", "nozzle_export_stl", "nozzle_export_step", "nozzle_export_chamber", "nozzle_export_wall_refused", "nozzle_export_stale_refused", "nozzle_export_unknown_refused",
                "liquid_calc_steps", "liquid_search_finds", "liquid_point_from_propellants", "liquid_page_table_units", "examples_listed", "examples_tutorials", "new_project_liquid", "cli_solves_example")
GOLDEN_CASES = ("V-MOC-01", "V-MOC-02", "V-MOC-03")
OLD_EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model", "hybrid-n2o-htpb-blowdown", "hybrid-gox-htpb-regulated")
OLD_RESULTS = ("solid", "hybrid", "liquid", "nozzle")
# pages
PAGE_SWITCH_MS = 150.0             # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5                # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 60
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("liquid/Define", "liquid/Injector", "liquid/Feed", "liquid/Thermal", "liquid/Cycle", "liquid/Stability", "nozzle/Contour", "nozzle/3-D", "nozzle/Export")
WINDOWS = ("1280x720", "1536x864", "1920x1080")
SCALE_TOL = 0.005
T27_IDS = ("UX-L1", "UX-L2", "UX-L3", "UX-L4", "UX-L5", "UX-L6", "UX-L7", "UX-N1", "UX-N3", "UX-N4", "NOZ-01", "NOZ-05", "NOZ-06", "LIQ-17", "SH-09")
UI_FEATURES = ("start_from_a_preset", "define_cards", "target_five_kinds", "target_answers_shown", "point_from_propellants", "element_diagrams", "budget_table_inputs", "nozzle_link", "solve_button",
               "kpi_row", "kpis_equal_engine", "drawing_labels", "drawing_hover", "solve_summary", "stale_flag", "not_converged_said", "refusal_said", "undo", "units",
               "injector_table", "injector_face", "injector_checks", "injector_warns", "feed_waterfall", "feed_adds_up", "feed_pressurant", "feed_tanks",
               "thermal_curve", "thermal_screening_label", "thermal_wall_and_coolant", "thermal_uncooled", "cycle_picker", "cycle_balance_table", "cycle_diagram", "cycle_compare", "cycle_label", "cycle_refused",
               "cycle_pressure_fed_said", "stability_modes", "stability_dead_time", "mass_estimate",
               "nozzle_liquid_source", "nozzle_liquid_read_only", "nozzle_tic", "nozzle_moc", "nozzle_moc_facts", "nozzle_3d", "nozzle_3d_section", "nozzle_export_step", "nozzle_export_stl", "nozzle_export_wall",
               "example_lox_rp1", "example_lm", "wizard_liquid")
JACKET_PLACES = ("Feed", "Thermal", "Cycle")
JACKET_WORDS = "not validated"
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx", "http.server", "socketserver")
NEW_CODE = ("nozzle/moc.py", "nozzle/solid.py", "io/step_min.py", "api/t27.py")
NEW_JS = ("pages/liquid.js", "pages/liquid_define.js", "pages/liquid_drawings.js", "pages/liquid_tabs.js", "pages/nozzle_3d.js")
UNIT_FILES_MIN = 5
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
UI_SOURCES = ("webview2", "chrome-cloud", "chrome-github", "github-windows-webview2")
RUN_HINT = "tools/run_T27.py"
PLAN_ROWS = ("Contours by the method of characteristics (NOZ-01)", "Nozzle as a solid (NOZ-05, NOZ-06)", "Liquid engine pages (UX-L1…L7, UX-N4)", "Liquid examples (SH-09)")
UI_ROWS = ("UX-L6", "UX-L7", "UX-N4")


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _num(x) -> float:
    if isinstance(x, bool):
        return math.nan
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    """x is a finite number with |x| <= tol (a missing number is not)."""
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _rel(a, b) -> float:
    b = _num(b)
    return _num(a) / b - 1.0 if b else math.nan


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def _true(d: dict, keys, what: str) -> list[str]:
    """One line per key that is not exactly True."""
    return [f"{what} {k}: {str((d or {}).get(k))[:120]}" for k in keys if (d or {}).get(k) is not True]


def need(eng, part: str):
    if not eng:
        return None, f"results/T27/engine.json not measured yet ({RUN_HINT} engine)"
    if eng.get("source") not in ENGINE_SOURCES:
        return None, f"engine.json measured in {eng.get('source')!r}, not one of {', '.join(ENGINE_SOURCES)}"
    p = eng.get(part)
    if not p:
        return None, f"engine.json has no '{part}' ({RUN_HINT} engine)"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, f"results/T27/ui.json not measured yet ({RUN_HINT} page)"
    if ui.get("source") not in UI_SOURCES:
        return None, f"ui.json from {ui.get('source')!r}, not one of {', '.join(UI_SOURCES)}"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


# ----------------------------------------------------------------------------- compressible flow, worked out here

def pm_deg(m: float, g: float) -> float:
    b = math.sqrt(m * m - 1.0)
    k = math.sqrt((g + 1.0) / (g - 1.0))
    return math.degrees(k * math.atan(b / k) - math.atan(b))


def area_ratio(m: float, g: float) -> float:
    return ((2.0 / (g + 1.0)) * (1.0 + 0.5 * (g - 1.0) * m * m)) ** ((g + 1.0) / (2.0 * (g - 1.0))) / m


def ideal_cf_vac(m: float, g: float) -> float:
    """Vacuum thrust over pc At of a nozzle with uniform flow of Mach number m at its exit."""
    p = (1.0 + 0.5 * (g - 1.0) * m * m) ** (-g / (g - 1.0))
    return area_ratio(m, g) * p * (1.0 + g * m * m)


def m1(eng):
    p, why = need(eng, "prandtl_meyer")
    if p is None:
        return False, why
    probs, n, worst = [], 0, 0.0
    rows = p.get("rows") or []
    for m, want in PM_TABLE.items():
        r = next((x for x in rows if x.get("gamma") == 1.4 and x.get("mach") == m), None) or {}
        if not _le(_num(r.get("angle_deg")) - want, PM_TABLE_TOL_DEG):
            probs.append(f"M {m:g}: {r.get('angle_deg')} deg against the printed {want}")
    for g in PM_GAMMAS:
        mine = [r for r in rows if _le(_num(r.get("gamma")) - g, 1e-12)]
        if len(mine) < 8 or max((_num(r.get("mach")) for r in mine), default=0) < 10:
            probs.append(f"gamma {g:.4g}: {len(mine)} Mach numbers (>= 8, to 10)")
        for r in mine:
            n += 1
            e = _num(r.get("angle_deg")) - pm_deg(_num(r.get("mach")), g)
            back = _rel(r.get("mach_back"), r.get("mach"))
            if not _le(e, PM_TOL_DEG) or not _le(back, PM_INVERSE_TOL):
                probs.append(f"gamma {g:.4g} M {r.get('mach')}: off by {e:.2e} deg, inverse {back:.2e}")
            else:
                worst = max(worst, abs(back))
    probs += _true(p, ("one_at_mach_one", "limit_angle", "subsonic_refused", "beyond_limit_refused"), "limits")
    if probs:
        return _fail(probs)
    return True, f"{len(PM_TABLE)} printed angles met; {n} points of {len(PM_GAMMAS)} gammas equal the closed form; inverse worst {worst:.1e}"


def m2(eng):
    p, why = need(eng, "minimum_length")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], {"area": 0.0, "mach": 0.0, "angle": 0.0, "thrust": 0.0}
    for plane in (True, False):
        k = [r for r in rows if r.get("plane") is plane]
        if len(k) < MOC_CASES_MIN or len({r.get("gamma") for r in k}) < 3:
            probs.append(f"{'plane' if plane else 'round'}: {len(k)} nozzles of {len({r.get('gamma') for r in k})} gammas (>= {MOC_CASES_MIN} of 3)")
    for r in rows:
        g, m = _num(r.get("gamma")), _num(r.get("design_mach"))
        name = f"{'plane' if r.get('plane') else 'round'} gamma {g:g} M {m:.3g}"
        e = {"area": _rel(r.get("area_ratio"), area_ratio(m, g)), "mach": max((_rel(r.get(k), m) for k in ("exit_wall_mach", "exit_axis_mach")), key=lambda x: abs(x) if math.isfinite(x) else math.inf),
             "thrust": _rel(r.get("cf_vac"), ideal_cf_vac(m, g))}
        for k, tol in (("area", MOC_TOL), ("mach", MOC_TOL), ("thrust", MOC_THRUST_TOL)):
            if not _le(e[k], tol):
                probs.append(f"{name}: {k} off by {e[k] * 100:.3f} % (<= {tol * 100:g} %)")
            else:
                worst[k] = max(worst[k], abs(e[k]))
        if not _le(r.get("exit_wall_angle_deg"), MOC_EXIT_ANGLE_DEG):
            probs.append(f"{name}: the wall leaves at {r.get('exit_wall_angle_deg')} deg")
        if r.get("plane"):
            a = _rel(r.get("throat_angle_deg"), 0.5 * pm_deg(m, g))
            if not _le(a, MOC_TOL):
                probs.append(f"{name}: throat angle {r.get('throat_angle_deg')} deg against {0.5 * pm_deg(m, g):.3f}")
            else:
                worst["angle"] = max(worst["angle"], abs(a))
            if r.get("angle_falls") is not True:
                probs.append(f"{name}: the wall angle does not fall from the corner to the exit")
        elif not 0 < _num(r.get("throat_angle_deg")) < 0.5 * pm_deg(m, g):
            probs.append(f"{name}: throat angle {r.get('throat_angle_deg')} deg is not below that of plane flow")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} nozzles: area ratio worst {worst['area'] * 100:.3f} %, exit Mach {worst['mach'] * 100:.3f} %, thrust {worst['thrust'] * 100:.3f} %, plane throat angle {worst['angle'] * 100:.3f} % (<= {MOC_TOL * 100:g} %)"


def m3(eng):
    p, why = need(eng, "published_tic")
    if p is None:
        return False, why
    probs, text = [], []
    for name, refs in TIC_REF.items():
        o = p.get(name) or {}
        for k, (ref, tol) in refs.items():
            deg = k.endswith("_deg")
            e = _num(o.get(k)) - ref if deg else _rel(o.get(k), ref)
            shown = f"{name} {k}: {_num(o.get(k)):.5g} against {ref:.5g}"
            if not _le(e, tol):
                probs.append(f"{shown} (allowed {tol:g}{' deg' if deg else ' relative'})")
            else:
                text.append(f"{name} {k.rsplit('_', 1)[0].replace('_', ' ')} {e:+.2f} deg" if deg else f"{name} {k.removesuffix('_m').replace('_', ' ')} {e * 100:+.1f} %")
    if probs:
        return _fail(probs)
    return True, ", ".join(text) + f"; opening angle of the DLR nozzle {_num((p.get('DLR') or {}).get('opening_angle_deg')):.1f} deg (published 17.3, not judged: ADR-030)"


def m4(eng):
    p, why = need(eng, "walls")
    if p is None:
        return False, why
    rows, probs, net = p.get("rows") or [], [], 0.0
    for t in ("tic", "moc"):
        if sum(r.get("type") == t for r in rows) < WALLS_MIN:
            probs.append(f"{t}: {sum(r.get('type') == t for r in rows)} walls (>= {WALLS_MIN})")
    for r in rows:
        name = f"{r.get('type')} gamma {r.get('gamma')} area ratio {_num(r.get('area_ratio')):.3g}"
        for k in ("throat_radius", "exit_radius") + (("length",) if r.get("type") == "tic" else ()):
            if not _le(_rel(r.get(f"{k}_m"), r.get(f"asked_{k}_m")), BUILT_TOL):
                probs.append(f"{name}: {k} {r.get(f'{k}_m')} against {r.get(f'asked_{k}_m')}")
        if not _le(r.get("largest_step_deg"), KINK_DEG) or r.get("one_steepest_point") is not True or not _le(r.get("steepest_at_throat_radii"), PEAK_RADII) or r.get("radius_grows") is not True:
            probs.append(f"{name}: angle step {r.get('largest_step_deg')} deg, one steepest point {r.get('one_steepest_point')} at {r.get('steepest_at_throat_radii')} throat radii, radius grows {r.get('radius_grows')}")
        if not _le(r.get("net_doubled_rel"), NET_TOL):
            probs.append(f"{name}: twice the net moves the wall by {r.get('net_doubled_rel')}")
        else:
            net = max(net, abs(_num(r["net_doubled_rel"])))
        f, cone = _num(r.get("divergence_factor")), _num(r.get("cone_factor_same_length"))
        if r.get("type") == "tic" and not cone < f <= 1.0005:
            probs.append(f"{name}: divergence factor {f} is not between the cone's {cone} and 1")
        if r.get("type") == "moc" and not _le(f - 1.0, MOC_THRUST_TOL):
            probs.append(f"{name}: divergence factor {f} of a nozzle with parallel flow")
    ref = p.get("refused") or {}
    for k in REFUSED_WALLS:
        x = ref.get(k) or {}
        if not x.get("code") or not x.get("message") or not (x.get("fix") or x.get("why")):
            probs.append(f"{k}: not refused with a reason ({x})")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} walls end where they were asked to; twice the net moves them by {net * 100:.3f} % at most (<= {NET_TOL * 100:g} %); {len(REFUSED_WALLS)} impossible ones refused"


# ----------------------------------------------------------------------------- the nozzle as a solid: volumes worked out here

def _integral(f, a: float, b: float, n: int = 400) -> float:
    """Gauss-Legendre with five points in each of n parts."""
    xs = (0.0, 0.5384693101056831, 0.9061798459386640)
    ws = (0.5688888888888889, 0.4786286704993665, 0.2369268850561891)
    h, s = (b - a) / n, 0.0
    for i in range(n):
        c = a + (i + 0.5) * h
        for x, w in zip(xs, ws):
            s += w * (f(c + 0.5 * h * x) + f(c - 0.5 * h * x)) if x else w * f(c)
    return 0.5 * h * s


def wall_formula(d: dict) -> list[tuple]:
    """The inner wall of a conical or bell nozzle as formulas: [(from, to, x(t), r(t), dx/dt)], from the dimensions asked for (nozzle/contour.py's own definition in NOZ-01, written again here)."""
    rt, re_, r_in = 0.5 * d["throat_diameter_m"], 0.5 * d["exit_diameter_m"], 0.5 * d["inlet_diameter_m"]
    ru, rd, b = d["upstream_radius_ratio"] * rt, d["downstream_radius_ratio"] * rt, d["convergent_half_angle_rad"]
    out = []
    xa, ra = -ru * math.sin(b), rt + ru * (1.0 - math.cos(b))
    x0 = xa - (r_in - ra) / math.tan(b)
    ch = d.get("chamber_length_m") or 0.0
    if ch:
        out.append((x0 - ch, x0, lambda t: t, lambda t: r_in, lambda t: 1.0))
    out.append((x0, xa, lambda t: t, lambda t: ra + (xa - t) * math.tan(b), lambda t: 1.0))
    out.append((-b, 0.0, lambda t: ru * math.sin(t), lambda t: rt + ru * (1.0 - math.cos(t)), lambda t: ru * math.cos(t)))
    if d["type"] == "conical":
        a = d["half_angle_rad"]
        xs, rs = rd * math.sin(a), rt + rd * (1.0 - math.cos(a))
        out.append((0.0, a, lambda t: rd * math.sin(t), lambda t: rt + rd * (1.0 - math.cos(t)), lambda t: rd * math.cos(t)))
        out.append((xs, xs + (re_ - rs) / math.tan(a), lambda t: t, lambda t: rs + (t - xs) * math.tan(a), lambda t: 1.0))
        return out
    tn, te, L = d["theta_n_rad"], d["theta_e_rad"], d["length_m"]
    xn, rn = rd * math.sin(tn), rt + rd * (1.0 - math.cos(tn))
    xq = ((re_ - math.tan(te) * L) - (rn - math.tan(tn) * xn)) / (math.tan(tn) - math.tan(te))
    rq = rn + math.tan(tn) * (xq - xn)
    out.append((0.0, tn, lambda t: rd * math.sin(t), lambda t: rt + rd * (1.0 - math.cos(t)), lambda t: rd * math.cos(t)))
    out.append((0.0, 1.0, lambda t: (1 - t) ** 2 * xn + 2 * (1 - t) * t * xq + t * t * L, lambda t: (1 - t) ** 2 * rn + 2 * (1 - t) * t * rq + t * t * re_,
                lambda t: 2 * (1 - t) * (xq - xn) + 2 * t * (L - xq)))
    return out


def gas_volume(d: dict) -> float:
    return math.pi * sum(_integral(lambda t, r=r, dx=dx: r(t) ** 2 * dx(t), a, b) for a, b, _x, r, dx in wall_formula(d))


def shell_volume(d: dict, wall: float) -> float:
    """Between the inner wall and the surface at the distance `wall` from it, cut off square at both ends: at each x the farthest reach of balls rolled along the inner wall."""
    import numpy as np
    pts = [(x(t), r(t)) for a, b, x, r, _dx in wall_formula(d) for t in np.linspace(a, b, 1500)]
    q = np.array(sorted(pts))
    # beyond the ends the wall is taken to go on straight, so that the cut faces are square and the wall there is as thick as anywhere
    (xa, ra), (xb, rb) = q[0], q[-1]
    sa, sb = -math.tan(0.0 if d.get("chamber_length_m") else d["convergent_half_angle_rad"]), math.tan(d["half_angle_rad"] if d["type"] == "conical" else d["theta_e_rad"])
    more = np.linspace(0.0, 2.0 * wall, 200)[1:]
    q = np.vstack([np.column_stack([xa - more[::-1], ra - sa * more[::-1]]), q, np.column_stack([xb + more, rb + sb * more])])
    xs = np.linspace(xa, xb, 3001)
    outer = np.empty_like(xs)
    for i, x in enumerate(xs):
        near = q[np.abs(q[:, 0] - x) <= wall]
        outer[i] = np.max(near[:, 1] + np.sqrt(np.maximum(wall ** 2 - (near[:, 0] - x) ** 2, 0.0)))
    return math.pi * float(np.trapezoid(outer ** 2, xs)) - gas_volume(d)


def points_volume(c: dict) -> float:
    """Revolved volume of a wall given as points (the two contours without a formula)."""
    x, r = c["x_m"], c["r_m"]
    return math.pi * sum((x[i + 1] - x[i]) * (r[i] ** 2 + r[i] * r[i + 1] + r[i + 1] ** 2) / 3.0 for i in range(len(x) - 1))


def expected(s: dict) -> tuple[float | None, str]:
    """(the volume, where it comes from) of a solid."""
    d = s.get("dims") or {}
    if d.get("type") in ("conical", "bell"):
        return (shell_volume(d, d["wall_m"]), "formula") if d.get("wall_m") else (gas_volume(d), "formula")
    return (None, "") if d.get("wall_m") else (points_volume(s["contour"]), "contour points")


def _solids(eng, check) -> tuple[bool, str]:
    p, why = need(eng, "solids")
    if p is None:
        return False, why
    probs, worst, n = [], 0.0, 0
    for name in SOLIDS:
        s = p.get(name) or {}
        if not s or s.get("error"):
            probs.append(f"{name}: {s.get('error') or 'not measured'}")
            continue
        want, how = expected(s)
        e = check(name, s, want, probs)
        n += 1
        if e is not None:
            worst = max(worst, abs(e))
    if probs:
        return _fail(probs)
    return True, f"{n} solids, volume worst {worst * 100:.3f} % (<= {VOLUME_TOL * 100:g} %)"


def x1(eng):
    def check(name, s, want, probs):
        r, d = s.get("stl") or {}, s["dims"]
        if r.get("open_edges") != 0 or r.get("doubled_edges") != 0 or not _num(r.get("triangles")) >= 500 or not _num(r.get("volume_m3")) > 0:
            probs.append(f"{name}: {r.get('open_edges')} open edges, {r.get('doubled_edges')} used more than twice, {r.get('triangles')} triangles, volume {r.get('volume_m3')}")
        for k, ref in (("length_m", s.get("length_m")), ("largest_diameter_m", s.get("largest_diameter_m"))):
            if not _le(_rel(r.get(k), ref), STL_DIM_TOL):
                probs.append(f"{name}: {k} {r.get(k)} against {ref}")
        if want is None:                                          # a wall around a contour without a formula: the STEP file, read by FreeCAD, is its reference (X2)
            return None
        e = _rel(r.get("volume_m3"), want)
        if not _le(e, VOLUME_TOL):
            probs.append(f"{name}: volume {r.get('volume_m3')} against {want} ({e * 100:.2f} %)")
        return e
    ok, msg = _solids(eng, check)
    return ok, msg + ("; every edge shared by two triangles" if ok else "")


def x2(eng, fc):
    if not fc:
        return False, "results/T27/freecad.json not measured yet (tools/run_T27.py freecad)"
    if fc.get("source") not in ENGINE_SOURCES or not re.match(r"FreeCAD \d+\.\d+", str(fc.get("opened_with"))):
        return False, f"opened with {fc.get('opened_with')!r} in {fc.get('source')!r}"
    if not eng or fc.get("code_hash") != eng.get("code_hash"):
        return False, "FreeCAD read files of other code than engine.json's"

    def check(name, s, want, probs):
        r = (fc.get("solids") or {}).get(name) or {}
        if r.get("solids") != 1 or r.get("valid") is not True or r.get("closed") is not True:
            probs.append(f"{name}: {r.get('solids')} solids, valid {r.get('valid')}, closed {r.get('closed')} {r.get('error') or ''}")
        for k in ("length_m", "throat_diameter_m", "exit_diameter_m", "inlet_diameter_m", "largest_diameter_m"):
            if not _le(_rel(r.get(k), s.get(k)), STEP_DIM_TOL):
                probs.append(f"{name}: {k} {r.get(k)} against {s.get(k)}")
        stl = (s.get("stl") or {}).get("volume_m3")
        e = _rel(r.get("volume_m3"), stl if want is None else want)
        if not _le(e, VOLUME_TOL) or not _le(_rel(r.get("volume_m3"), stl), VOLUME_TOL):
            probs.append(f"{name}: volume {r.get('volume_m3')} against {want} and the STL's {stl}")
        return e
    ok, msg = _solids(eng, check)
    return ok, msg + (f"; opened with {fc['opened_with']}, dimensions <= {STEP_DIM_TOL:g}" if ok else "")


def x3(eng):
    p, why = need(eng, "saved")
    if p is None:
        return False, why
    probs, rows = [], {r.get("kind"): r for r in p.get("rows") or []}
    for k in EXPORT_KINDS:
        r = rows.get(k) or {}
        if not str(r.get("filename", "")).endswith("." + k) or not _num(r.get("bytes")) > 500:
            probs.append(f"{k}: {r.get('filename')} with {r.get('bytes')} bytes")
        probs += _true(r, ("units_named", "no_path_of_this_computer", "same_bytes_twice"), k)
    probs += _true(p, ("outdated_refused",), "saved")
    if probs:
        return _fail(probs)
    return True, f"{len(EXPORT_KINDS)} kinds of file saved with their units and without a path; an outdated nozzle is not exported"


def g1(eng):
    p, why = need(eng, "scene")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if {r.get("type") for r in rows} != {"conical", "bell", "tic", "moc"}:
        probs.append(f"contours shown: {sorted({str(r.get('type')) for r in rows})}")
    for r in rows:
        if r.get("open_edges") != 0 or not _le(_rel(r.get("volume_m3"), r.get("stl_volume_m3")), VOLUME_TOL):
            probs.append(f"{r.get('type')}: {r.get('open_edges')} open edges, volume {r.get('volume_m3')} against the STL's {r.get('stl_volume_m3')}")
        if not 0 < _num(r.get("seconds")) <= SCENE_S:
            probs.append(f"{r.get('type')}: {r.get('seconds')} s (<= {SCENE_S:g})")
    c = p.get("contour_s") or {}
    if not c or not all(0 < _num(v) <= CONTOUR_S for v in c.values()):
        probs.append(f"seconds for a new contour {c} (<= {CONTOUR_S:g})")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} contours shown as closed solids, slowest {max(r['seconds'] for r in rows):.2f} s; a new wall in {max(c.values()):.2f} s at most (<= {CONTOUR_S:g} s)"


# ----------------------------------------------------------------------------- examples, routes, old projects

def e1(eng):
    p, why = need(eng, "examples")
    if p is None:
        return False, why
    probs = []
    for i in EXAMPLES_NEW:
        r = p.get(i) or {}
        if r.get("states") != {"liquid": "solved", "nozzle": "solved"} or r.get("converged") is not True or r.get("inputs_only") is not True:
            probs.append(f"{i}: states {r.get('states')}, converged {r.get('converged')}, inputs only {r.get('inputs_only')}")
        flow_in = _num(r.get("mdot_oxidizer_kg_s")) + _num(r.get("mdot_fuel_kg_s"))
        if not _le(_num(r.get("pc_Pa")) * _num(r.get("throat_area_m2")) / _num(r.get("cstar_m_s")) / flow_in - 1.0, MASS_TOL):
            probs.append(f"{i}: the flows do not balance")
        if not r.get("sources") or not r.get("tutorial"):
            probs.append(f"{i}: sources {r.get('sources')}, tutorial {r.get('tutorial')}")
    a = p.get(EXAMPLES_NEW[0]) or {}
    if a.get("propellant") != "LOX/RP-1" or a.get("feed") != "pressure_fed" or not _le(_num(a.get("ambient_p_Pa")) - 101325.0, 1e-6):
        probs.append(f"{EXAMPLES_NEW[0]}: {a.get('propellant')}, {a.get('feed')}, ambient {a.get('ambient_p_Pa')}")
    if not _num(a.get("pe_over_pa")) > SUMMERFIELD or a.get("separates") is not False:
        probs.append(f"{EXAMPLES_NEW[0]}: exit pressure {a.get('pe_over_pa')} of ambient, separates {a.get('separates')}")
    b, worst = p.get(EXAMPLES_NEW[1]) or {}, 0.0
    for k, (ref, tol) in LM_REF.items():
        e = _rel(b.get(k), ref)
        if not _le(e, tol):
            probs.append(f"{EXAMPLES_NEW[1]}: {k} {b.get(k)} against {ref:.5g} ({e * 100:+.1f} %, allowed {tol * 100:g} %)")
        else:
            worst = max(worst, abs(e) / tol)
    if probs:
        return _fail(probs)
    return True, f"{len(EXAMPLES_NEW)} examples solve to the end; the lunar-module-class engine meets {len(LM_REF)} published numbers (worst {worst * 100:.0f} % of its tolerance)"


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
        for k in ("input_hash", "file"):
            if not any(r.get("case") == c and r.get("what") == k for r in rows):
                probs.append(f"{c} {k}: not compared")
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
    for i in T27_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    probs += [f"feature {f}: {feat.get(f)}" for f in UI_FEATURES if feat.get(f) is not True]
    for k in ("console_errors", "external_requests", "stray_words"):
        if u.get(k) != 0:
            probs.append(f"{u.get(k)} {k.replace('_', ' ')}")
    if probs:
        return _fail(probs)
    return True, f"{len(T27_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


def p2(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    sw, probs, worst = u.get("page_switch") or {}, [], 0.0
    for key in NEW_TABS:
        r = sw.get(key) or {}
        first, rest = _num(r.get("first_ms")), [_num(x) for x in r.get("later_ms") or []]
        if not (math.isfinite(first) and first < PAGE_SWITCH_MS):
            probs.append(f"{key}: first visit {r.get('first_ms')} ms (< {PAGE_SWITCH_MS:g})")
        if len(rest) < LATER_VISITS_MIN:
            probs.append(f"{key}: {len(rest)} later visits (>= {LATER_VISITS_MIN})")
        elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in rest):
            probs.append(f"{key}: later worst {max(rest):.1f} ms (< {PAGE_SWITCH_MS:g})")
        else:
            worst = max(worst, first, *rest)
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} tabs, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms (< {PAGE_SWITCH_MS:g})"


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
        missing = set(NEW_TABS) - set(t.get("tabs") or [])
        if missing:
            probs.append(f"{th}: not sampled on {sorted(missing)}")
    if probs:
        return _fail(probs)
    return True, f"{len(THEMES)} themes on {len(NEW_TABS)} tabs: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}"


def p4(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs = []
    for key in NEW_TABS:
        r = ((u.get("keyboard") or {}).get("tabs") or {}).get(key)
        if not r:
            probs.append(f"{key}: not walked")
        elif not (_num(r.get("focusable")) > 0 and r.get("reached") == r.get("focusable")):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab")
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} tabs: every control reached by Tab"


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
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} tabs in {len(WINDOWS)} window sizes: nothing cut off"


def p6(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    s, probs, worst = u.get("scale") or {}, [], 0.0
    if len(s.get("rows") or []) < 4:
        probs.append(f"{len(s.get('rows') or [])} lengths measured on the drawing (>= 4)")
    for r in s.get("rows") or []:
        e = _rel(_num(r.get("drawn_px")) / _num(s.get("px_per_m")), r.get("size_m"))
        if not _le(e, SCALE_TOL):
            probs.append(f"{r.get('what')}: drawn {r.get('drawn_px')} px, {e * 100:+.2f} %")
        else:
            worst = max(worst, abs(e))
    if probs:
        return _fail(probs)
    return True, f"{len(s['rows'])} lengths on the drawing within {worst * 100:.2f} % of one scale (<= {SCALE_TOL * 100:g} %)"


def j1(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    d, probs = u.get("jacket_warning") or {}, []
    for tab in JACKET_PLACES:
        if JACKET_WORDS not in str(d.get(tab) or "").lower():
            probs.append(f"{tab}: {str(d.get(tab))[:120]!r} does not say '{JACKET_WORDS}'")
    return _fail(probs) if probs else (True, f"'{JACKET_WORDS}' beside the jacket's pressure drop on {', '.join(JACKET_PLACES)}")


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
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_CODE)} engine files open no connection; {len(NEW_JS)} page files name no address"


def q1(root: Path = ROOT):
    probs = []
    plan, spec = ((root / f).read_text(encoding="utf-8") for f in ("PLAN.md", "UI_SPEC.md"))
    for row in PLAN_ROWS:
        if "frozen at T27" not in next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), ""):
            probs.append(f"PLAN row '{row}' is not frozen at T27")
    probs += [f"UI_SPEC has no change row for {i}" for i in UI_ROWS if not any(i in ln and "T27" in ln for ln in spec.splitlines() if ln.startswith("|"))]
    if not list((root / "docs" / "adr").glob("ADR-030*.md")):
        probs.append("ADR-030 missing")
    for c in GOLDEN_CASES:
        f = root / "validation" / "cases" / c / "source.md"
        if not f.is_file() or "Citation:" not in f.read_text(encoding="utf-8"):
            probs.append(f"{c}: source.md without a citation")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T27"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    if probs:
        return _fail(probs)
    return True, f"{len(PLAN_ROWS)} PLAN rows frozen at T27; {len(UI_ROWS)} UI_SPEC rows; ADR-030; {len(GOLDEN_CASES)} cases with their sources"


def pytest_summary(out: str) -> str:
    """pytest's own last line. NASA CEA writes its warnings through a buffer of its own that is emptied when the program ends, after that line."""
    lines = out.strip().splitlines()
    return next((ln for ln in reversed(lines) if re.search(r"\b\d+ (passed|failed|errors?|skipped)\b.* in [\d.]+s", ln)), lines[-1] if lines else "(no output)")


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t27_*.py"))
    if len(tests) < UNIT_FILES_MIN:
        return False, f"only {len(tests)} T27 test files (>= {UNIT_FILES_MIN})"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t27" / "test_verify_T27.py")],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t27.txt").write_text((p.stdout + p.stderr).replace(str(Path.home()), "~"), encoding="utf-8")
    tail = pytest_summary(p.stdout)
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h1(m):
    from run_T27 import code_hash
    if not m:
        return False, f"results/T27/metrics.json missing ({RUN_HINT} report)"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, fc, ui, m):
    return [
        ("M1 Prandtl-Meyer function (NOZ-01, V-MOC-01)", lambda: m1(eng)),
        ("M2 minimum-length nozzle vs isentropic flow (NOZ-01, V-MOC-01)", lambda: m2(eng)),
        ("M3 truncated ideal contour vs published nozzles (NOZ-01, V-MOC-02, 03)", lambda: m3(eng)),
        ("M4 the walls the page builds (NOZ-01)", lambda: m4(eng)),
        ("X1 STL closed, volume (NOZ-06)", lambda: x1(eng)),
        ("X2 STEP opened in FreeCAD (NOZ-06)", lambda: x2(eng, fc)),
        ("X3 saved files (NOZ-06)", lambda: x3(eng)),
        ("G1 3-D preview (NOZ-05)", lambda: g1(eng)),
        ("E1 examples (SH-09)", lambda: e1(eng)),
        ("A1 API", lambda: a1(eng)),
        ("V1 golden cases", lambda: v1(eng)),
        ("Z1 projects as before T27, bit for bit", lambda: z1(eng)),
        ("P1 page run: IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard", lambda: p4(ui)),
        ("P5 window sizes", lambda: p5(ui)),
        ("P6 engine drawing to scale (UX-L2)", lambda: p6(ui)),
        ("J1 jacket pressure drop marked (ADR-029)", lambda: j1(ui)),
        ("K1 nothing reaches out", k1),
        ("Q1 frozen rows, ADR-030, sources", q1),
        ("U1 T27 unit tests", u1),
        ("H1 results current", lambda: h1(m)),
    ]


def main() -> int:
    eng, fc, ui, m = load("engine.json"), load("freecad.json"), load("ui.json"), load("metrics.json")
    failed = 0
    for label, fn in checks(eng, fc, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        failed += ok is not True
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T27: FAIL ({failed} failed)" if failed else f"verify_T27: PASS (engine: {eng['source']}, STEP: {fc['opened_with']}, page: {ui['source']})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
