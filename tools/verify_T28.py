"""verify_T28: the flow field solver and its page, Flowfield Studio (PLAN 11 T28 "Checks first"; PLAN 8.10 and 8.18; ADR-031).

Run with the engine venv's Python (tools/verify_T28.ps1). Reads what tools/run_T28.py measured (results/T28/engine.json: engine parts; flow.json: flows worked out by the app's own
WebGPU kernels), what VTK or ParaView read from the exported file (results/T28/vtk.json, tools/t28/vtk_read.py) and the page run tools/t28/e2e_T28.cjs (results/T28/ui.json); runs the
repository checks and the unit tests itself. Results measured in the cloud or on GitHub's own Windows machines count, as for T24 to T27; the last line names the sources used.

The published numbers and the exact solutions stand in this file and the errors are worked out here. Every threshold was written in the commit "T28: checks", before any engine code
(ADR-031); those of PLAN 8.10 are T4's, frozen at G1. Never loosened (PLAN 11.0 rule 4).

Checks
  S1  shock tube of Sod, unsteady with the solver's own time step: shock, contact, density; f32 on the graphics card against f64
  S2  quasi-1D nozzle: exit Mach number, flow, mass balance
  S3  normal shock in a nozzle: position
  S4  wedge: shock angle, pressure ratio
  S5  15 degree cone nozzle: exit Mach number on the cap, divergence factor
  S6  the production kernels give what T4's kernels give (rectangular grids)
  S7  f32 on the graphics card against f64 in the engine, on a nozzle with plume and with viscosity
  L1  laminar: compressible Couette flow against the exact solution (constant viscosity, and viscosity that follows temperature)
  L2  laminar: flat plate against Blasius
  L3  laminar: round pipe against Hagen-Poiseuille
  C1  convergence monitor: the page's and the engine's monitor give the wanted verdict on every made-up history; a stalled residual with a drifting integral is not "converged"
  N1  nozzles of the app: a minimum-length nozzle leaves with its design Mach number; cone, bell and truncated ideal contour have the thrust of their divergence factor and the flow of
      Kliegel and Levine; mass and forces balance
  N2  plume: an adapted jet keeps its pressure; the shock cells of a nearly adapted jet have Prandtl's and Pack's length; the Mach disk of a sonic jet stands where Ashkenas and Sherman found it
  N3  sudden start ends in the steady flow
  R1  meshes: cells of the presets, memory estimate against what the solver takes, the limit is kept
  R2  time estimate against the run
  X1  VTK (CFD-09): read again by VTK or ParaView: cells, points, area, every field
  E1  the project's engines: solid motor, liquid engine and a nozzle of its own run to a converged flow whose thrust fits the engine's number
  A1  every route in API_FEATURES answered as it should
  V1  the golden cases V-CFD-01 to V-CFD-05 pass
  Z1  projects from before T28: saved bytes, input hashes and solved values equal the code before T28, bit for bit
  P1  page run: every T28 ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests; no bare "null" on a page
  P2  page switch < PAGE_SWITCH_MS on every tab, first and later visits, also while a flow field is being worked out
  P3  contrast as T18 in four themes on every tab
  P4  keyboard: every control of every tab reached by Tab
  P5  the smallest and the largest window of the plan: nothing cut off, no sideways scrolling
  P6  the picture is to scale and a probe reads what the engine reads there
  P7  the saved PNG carries header, colour bar and footer (UX-CF3)
  K1  no network module in the new engine code; the page code names no address
  Q1  PLAN rows frozen at T28; ADR-031; UI_SPEC rows; each case has its source; no product name in results/T28
  U1  T28 unit tests: 0 failed, 0 skipped
  H1  results current: the code hash in results/T28/metrics.json equals the hash of the code now

Prints one line per check and "verify_T28: PASS" only if all pass.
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
OUT = ROOT / "results" / "T28"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

# ---- thresholds and published numbers (written in "T28: checks", before any engine code; ADR-031; never loosened, PLAN 11.0 rule 4)
# S1 to S5: PLAN 8.10, T4's, frozen at G1
SOD_CELLS = 400
SOD_SHOCK_CELLS, SOD_CONTACT_CELLS, SOD_L1, F32_F64 = 2.0, 3.0, 5e-3, 1e-4
NOZZLE_MACH, NOZZLE_CD, MASS_BALANCE = 0.01, 0.005, 0.005
SHOCK_CELLS, SHOCK_LENGTH = 2.0, 0.01
WEDGE_BETA_DEG, WEDGE_P = 0.5, 0.01
CONE_MACH, CONE_LAMBDA = 0.01, 0.005
# S6, S7
T4_SAME = 1e-5                     # largest difference of density or pressure after T4_ITERATIONS, relative
T4_ITERATIONS = 200
T4_CASES = ("nozzle_q1d", "wedge", "conical15")
F32_CASES = ("nozzle_plume", "nozzle_laminar", "sudden_start")
# L1 to L3
COUETTE_TOL = 0.01                 # velocity of the wall's, temperature of its largest rise
COUETTE_CASES = ("constant", "power")
BLASIUS_CF, BLASIUS_U = 0.03, 0.02 # skin friction 0.664 / sqrt(Re x); velocity profile
PIPE_TOL = 0.02                    # profile 2 (1 - r2), wall shear 4 mu U / R
# C1
VERDICTS = ("converged", "floor", "not_converged", "diverged")
MONITOR_CASES_MIN = 10
# N1
MOC_MACH, MOC_THRUST = 0.01, 0.005
NOZZLE_THRUST, NOZZLE_FLOW = 0.01, 0.005
NOZZLES = ("conical", "bell", "tic")
# N2
ADAPTED_P = 0.02
PACK_LENGTH = 0.05                 # Pack (1950): 2 pi beta / 2.4048 radii between cells
DISK_X = 0.05                      # Ashkenas and Sherman (1966): x / d = 0.67 sqrt(p0 / pa)
DISK_RATIOS = (15.0, 60.0)         # the pressure ratio of the case lies here
# N3
START_THRUST = 0.01
# R1, R2
PRESETS = {"draft": 6_000, "coarse": 25_000, "medium": 100_000, "fine": 200_000}
PRESET_CELLS, MEMORY_TOL, MEMORY_LIMIT = 0.05, 0.02, 0.70
RATE_TOL, TIME_FACTOR = 0.40, 3.0
# X1
VTK_TOL = 1e-6
VTK_FIELDS = ("pressure_Pa", "mach", "density_kg_m3", "temperature_K", "speed_m_s", "velocity_m_s", "pressure_coefficient")
# E1
ENGINES = ("solid", "liquid", "own")
ENGINE_THRUST = 0.03
API_FEATURES = ("page_absent", "defaults_from_settings", "inputs_from_nozzle", "estimate_presets", "estimate_memory_limit", "case_and_arrays", "finish_stores_result", "finish_judges_itself", "finish_wrong_size_refused",
                "finish_unknown_case_refused", "finish_after_change_is_outdated", "field_every_name", "probe", "probe_outside", "line", "line_csv", "streamlines", "vtk", "picture_saved", "unavailable_cases_say_why",
                "no_nozzle_said", "ambient_too_low_refused", "cpu_solve", "cpu_too_large_refused", "solve_all_leaves_it", "document_without_field", "history_without_field", "search_finds", "calc_steps", "settings_texts", "rate_kept")
GOLDEN_CASES = ("V-CFD-01", "V-CFD-02", "V-CFD-03", "V-CFD-04", "V-CFD-05")
OLD_EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model", "hybrid-n2o-htpb-blowdown", "hybrid-gox-htpb-regulated", "liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class")
OLD_RESULTS = ("solid", "hybrid", "liquid", "nozzle")
# pages
PAGE_SWITCH_MS = 150.0             # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5                # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 40
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("flowfield/Field", "flowfield/Residuals", "flowfield/Export")
WINDOWS = ("1280x720", "1536x864", "1920x1080")
SCALE_TOL, PROBE_TOL = 0.01, 0.005
T28_IDS = ("UX-CF1", "UX-CF2", "UX-CF3", "UX-CF4", "UX-CF6", "CFD-01", "CFD-02", "CFD-06", "CFD-07", "CFD-08", "CFD-09", "CFD-10", "CFD-11", "SET-07")
UI_FEATURES = ("case_picker", "unavailable_cases_say_why", "source_shown", "mesh_presets_live", "mesh_custom", "memory_estimate", "time_estimate", "adapter_shown", "adapter_help", "model_picker", "start_picker", "limits", "run_live", "run_progress",
               "run_cancel", "run_finishes", "page_usable_while_running", "field_every", "field_units", "colormap_picker", "shock_colormap", "range_lock", "streamlines", "mesh_overlay", "probe", "line_probe", "mirror", "zoom_pan", "reset_view",
               "colour_bar", "residual_plot", "integral_plot", "badge_converged", "badge_not_converged", "forces_table", "screening", "warnings", "stale_flag", "undo", "units", "png", "png_header", "png_footer", "vtk", "csv", "cpu_run", "label_preliminary",
               "no_adapter_said", "wrong_input_said", "settings_live")
FOOTER_WORDS = ("nonreacting", "preliminary")
HEADER_PARTS = ("case", "solver", "model", "cells", "iterations")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx", "http.server", "socketserver")
NEW_CODE = ("cfd_host/gas.py", "cfd_host/mesh.py", "cfd_host/flow.py", "cfd_host/monitor.py", "cfd_host/case.py", "cfd_host/post.py", "cfd_host/vtk.py", "cfd_host/module.py", "api/t28.py")
NEW_JS = ("cfd/solver.js", "cfd/monitor.js", "cfd/run.js", "cfd/viewer.js", "cfd/picture.js", "pages/flowfield.js")
UNIT_FILES_MIN = 5
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
UI_SOURCES = ("webview2", "chrome-cloud", "chrome-github", "github-windows-webview2")
RUN_HINT = "tools/run_T28.py"
PLAN_ROWS = ("Laminar flow (CFD-02)", "Nozzles and plumes (CFD-01)", "Convergence monitor (CFD-07)", "Meshes, estimates and files (CFD-08, CFD-09)", "Flowfield Studio (UX-CF1…CF4, UX-CF6)")
UI_ROWS = ("UX-CF1", "UX-CF2", "UX-CF4", "UX-CF6")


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


def need(doc, part: str, name: str = "engine"):
    if not doc:
        return None, f"results/T28/{name}.json not measured yet ({RUN_HINT} {name})"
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
        return None, f"results/T28/ui.json not measured yet ({RUN_HINT} page)"
    if ui.get("source") not in UI_SOURCES:
        return None, f"ui.json from {ui.get('source')!r}, not one of {', '.join(UI_SOURCES)}"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


# ----------------------------------------------------------------------------- compressible flow, worked out here

def area_ratio(m: float, g: float) -> float:
    return ((2.0 / (g + 1.0)) * (1.0 + 0.5 * (g - 1.0) * m * m)) ** ((g + 1.0) / (2.0 * (g - 1.0))) / m


def mach_of_area(eps: float, g: float) -> float:
    """Supersonic Mach number of an area ratio."""
    lo, hi = 1.0, 60.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if area_ratio(mid, g) < eps else (lo, mid)
    return 0.5 * (lo + hi)


def pressure(m: float, g: float) -> float:
    return (1.0 + 0.5 * (g - 1.0) * m * m) ** (-g / (g - 1.0))


def cf_momentum(m: float, g: float) -> float:
    return area_ratio(m, g) * pressure(m, g) * g * m * m


def cf_vac(m: float, g: float) -> float:
    return area_ratio(m, g) * pressure(m, g) * (1.0 + g * m * m)


def wedge_shock(m: float, theta_deg: float, g: float) -> tuple[float, float]:
    """Weak shock: its angle in degrees and p2/p1 (NACA 1135)."""
    th = math.radians(theta_deg)

    def f(b):
        return 2.0 / math.tan(b) * (m * m * math.sin(b) ** 2 - 1.0) / (m * m * (g + math.cos(2 * b)) + 2.0) - math.tan(th)
    lo = hi = math.asin(1.0 / m)
    while f(hi) < 0:                                       # up to the first crossing: the weak shock
        lo, hi = hi, hi + 1e-3
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if f(mid) < 0 else (lo, mid)
    b = 0.5 * (lo + hi)
    return math.degrees(b), 1.0 + 2.0 * g / (g + 1.0) * ((m * math.sin(b)) ** 2 - 1.0)


def kliegel_levine(g: float, r: float) -> float:
    """Flow coefficient of a choked throat with the wall radius r (in throat radii): J. R. Kliegel and J. N. Levine, AIAA Journal 7(7), 1969."""
    n = 1.0 + r
    return 1.0 - (g + 1.0) / n ** 2 * (1 / 96 - (8 * g - 27) / (2304 * n) + (754 * g * g - 757 * g + 3633) / (276480 * n * n))


def pack_cell(mj: float) -> float:
    """Length between shock cells over the jet's diameter: D. C. Pack, Quarterly Journal of Mechanics and Applied Mathematics 3, 1950 (first zero of J0)."""
    return math.pi * math.sqrt(mj * mj - 1.0) / 2.404825557695773


def mach_disk(ratio: float) -> float:
    """x / d of the Mach disk of a sonic jet: H. Ashkenas and F. S. Sherman, 1966."""
    return 0.67 * math.sqrt(ratio)


# ----------------------------------------------------------------------------- flows by the WebGPU kernels

def s1(fl):
    p, why = need_flow(fl, "sod")
    if p is None:
        return False, why
    probs = []
    if p.get("cells") != SOD_CELLS or p.get("time_step") != "solver":
        probs.append(f"{p.get('cells')} cells, time step by {p.get('time_step')} (wanted {SOD_CELLS}, the solver's own)")
    for k, tol in (("shock_error_cells", SOD_SHOCK_CELLS), ("contact_error_cells", SOD_CONTACT_CELLS), ("density_l1", SOD_L1), ("f32_f64_max", F32_F64)):
        if not _le(p.get(k), tol):
            probs.append(f"{k} {p.get(k)} (<= {tol:g})")
    if probs:
        return _fail(probs)
    return True, f"shock {p['shock_error_cells']:.2f} cells, contact {p['contact_error_cells']:.2f}, density L1 {p['density_l1']:.1e}, f32 against f64 {p['f32_f64_max']:.1e} (<= {F32_F64:g})"


def s2(fl):
    p, why = need_flow(fl, "nozzle_q1d")
    if p is None:
        return False, why
    g = _num(p.get("gamma"))
    m = mach_of_area(_num(p.get("area_ratio")), g) if _num(p.get("area_ratio")) > 1 else math.nan
    e = {"exit Mach": (_rel(p.get("exit_mach"), m), NOZZLE_MACH), "flow": (_num(p.get("cd")) - 1.0, NOZZLE_CD), "mass balance": (p.get("mass_balance"), MASS_BALANCE)}
    probs = [f"{k} off by {v} (<= {tol:g})" for k, (v, tol) in e.items() if not _le(v, tol)]
    return _fail(probs) if probs else (True, ", ".join(f"{k} {_num(v) * 100:+.3f} %" for k, (v, _) in e.items()))


def s3(fl):
    p, why = need_flow(fl, "normal_shock")
    if p is None:
        return False, why
    dx, length = _num(p.get("cell_m")), _num(p.get("divergent_length_m"))
    off = _num(p.get("shock_x_m")) - _num(p.get("exact_x_m"))
    tol = max(SHOCK_CELLS * dx, SHOCK_LENGTH * length)
    ok = _le(off, tol) if math.isfinite(tol) else False
    return ok, f"shock at {p.get('shock_x_m')} m, exact {p.get('exact_x_m')} m, off by {off / length if length else math.nan:.4f} of the length (<= {tol / length if length else math.nan:.4f})"


def s4(fl):
    p, why = need_flow(fl, "wedge")
    if p is None:
        return False, why
    b, r = wedge_shock(_num(p.get("mach")), _num(p.get("angle_deg")), _num(p.get("gamma")))
    probs = []
    if not _le(_num(p.get("beta_deg")) - b, WEDGE_BETA_DEG):
        probs.append(f"shock angle {p.get('beta_deg')} deg against {b:.3f}")
    if not _le(_rel(p.get("p2_p1"), r), WEDGE_P):
        probs.append(f"p2/p1 {p.get('p2_p1')} against {r:.4f}")
    return _fail(probs) if probs else (True, f"shock angle {_num(p['beta_deg']) - b:+.3f} deg (<= {WEDGE_BETA_DEG}), p2/p1 {_rel(p['p2_p1'], r) * 100:+.3f} %")


def s5(fl):
    p, why = need_flow(fl, "conical15")
    if p is None:
        return False, why
    lam = 0.5 * (1.0 + math.cos(math.radians(15.0)))
    m = mach_of_area(_num(p.get("cap_area_ratio")), _num(p.get("gamma"))) if _num(p.get("cap_area_ratio")) > 1 else math.nan
    probs = []
    if not _le(_rel(p.get("cap_mach"), m), CONE_MACH):
        probs.append(f"Mach on the cap {p.get('cap_mach')} against {m:.4f}")
    if not _le(_rel(p.get("divergence_factor"), lam), CONE_LAMBDA):
        probs.append(f"divergence factor {p.get('divergence_factor')} against {lam:.5f}")
    return _fail(probs) if probs else (True, f"Mach on the cap {_rel(p['cap_mach'], m) * 100:+.3f} %, divergence factor {_rel(p['divergence_factor'], lam) * 100:+.3f} %")


def s6(fl):
    p, why = need_flow(fl, "as_t4")
    if p is None:
        return False, why
    rows = {r.get("case"): r for r in p.get("rows") or []}
    probs = [f"{c}: {(rows.get(c) or {}).get('iterations')} iterations, largest difference {(rows.get(c) or {}).get('largest')}" for c in T4_CASES
             if (rows.get(c) or {}).get("iterations") != T4_ITERATIONS or not _le((rows.get(c) or {}).get("largest"), T4_SAME)]
    return _fail(probs) if probs else (True, f"{len(T4_CASES)} cases, {T4_ITERATIONS} iterations: largest difference {max(_num(rows[c]['largest']) for c in T4_CASES):.1e} (<= {T4_SAME:g})")


def s7(fl):
    p, why = need_flow(fl, "f32_f64")
    if p is None:
        return False, why
    rows = {r.get("case"): r for r in p.get("rows") or []}
    probs = [f"{c}: {(rows.get(c) or {}).get('iterations')} iterations, largest difference {(rows.get(c) or {}).get('largest')}" for c in F32_CASES
             if not _num((rows.get(c) or {}).get("iterations")) >= 100 or not _le((rows.get(c) or {}).get("largest"), F32_F64)]
    return _fail(probs) if probs else (True, f"{len(F32_CASES)} cases: largest difference {max(_num(rows[c]['largest']) for c in F32_CASES):.1e} (<= {F32_F64:g})")


def l1(fl):
    p, why = need_flow(fl, "couette")
    if p is None:
        return False, why
    rows, probs, worst = {r.get("viscosity"): r for r in p.get("rows") or []}, [], 0.0
    for c in COUETTE_CASES:
        r = rows.get(c) or {}
        for k in ("velocity_error", "temperature_error"):
            if not _le(r.get(k), COUETTE_TOL):
                probs.append(f"{c}: {k} {r.get(k)} (<= {COUETTE_TOL:g})")
            else:
                worst = max(worst, abs(_num(r[k])))
        if not _num(r.get("mach")) >= 0.5:
            probs.append(f"{c}: Mach {r.get('mach')}: the heating by friction does not show")
    return _fail(probs) if probs else (True, f"velocity and temperature within {worst * 100:.2f} % (<= {COUETTE_TOL * 100:g} %)")


def l2(fl):
    p, why = need_flow(fl, "flat_plate")
    if p is None:
        return False, why
    probs, worst, rows = [], [0.0, 0.0], p.get("rows") or []
    if len(rows) < 3:
        probs.append(f"{len(rows)} stations (>= 3)")
    for r in rows:
        e = _rel(r.get("cf"), 0.664115 / math.sqrt(_num(r.get("re_x")))) if _num(r.get("re_x")) > 0 else math.nan
        if not _le(e, BLASIUS_CF) or not _le(r.get("profile_error"), BLASIUS_U):
            probs.append(f"Re {r.get('re_x')}: friction off by {e * 100:.2f} %, profile by {r.get('profile_error')}")
        else:
            worst = [max(worst[0], abs(e)), max(worst[1], abs(_num(r["profile_error"])))]
    return _fail(probs) if probs else (True, f"{len(rows)} stations: friction {worst[0] * 100:.2f} % (<= {BLASIUS_CF * 100:g} %), profile {worst[1] * 100:.2f} % (<= {BLASIUS_U * 100:g} %)")


def l3(fl):
    p, why = need_flow(fl, "pipe")
    if p is None:
        return False, why
    probs = [f"{k} {p.get(k)} (<= {PIPE_TOL:g})" for k in ("profile_error", "wall_shear_error") if not _le(p.get(k), PIPE_TOL)]
    return _fail(probs) if probs else (True, f"profile {_num(p['profile_error']) * 100:.2f} %, wall shear {_num(p['wall_shear_error']) * 100:.2f} % (<= {PIPE_TOL * 100:g} %)")


def c1(eng):
    p, why = need(eng, "monitor")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if len(rows) < MONITOR_CASES_MIN:
        probs.append(f"{len(rows)} histories (>= {MONITOR_CASES_MIN})")
    if {r.get("want") for r in rows} != set(VERDICTS):
        probs.append(f"verdicts asked for: {sorted({str(r.get('want')) for r in rows})}")
    if not any(r.get("case") == "stalled_drifting_thrust" and r.get("want") == "not_converged" for r in rows):
        probs.append("the history with a stalled residual and a drifting thrust is missing")
    probs += [f"{r.get('case')}: page {r.get('page')} at {r.get('page_at')}, engine {r.get('engine')} at {r.get('engine_at')}, wanted {r.get('want')}" for r in rows
              if not r.get("want") == r.get("page") == r.get("engine") or r.get("page_at") != r.get("engine_at")]
    return _fail(probs) if probs else (True, f"{len(rows)} histories: page and engine agree with the wanted verdict; stalled with a drifting integral is not converged")


def n1(fl):
    p, why = need_flow(fl, "nozzles")
    if p is None:
        return False, why
    rows, probs, text = {r.get("type"): r for r in p.get("rows") or []}, [], []
    for t in ("moc",) + NOZZLES:
        r = rows.get(t) or {}
        g, eps = _num(r.get("gamma")), _num(r.get("area_ratio"))
        if not eps > 1:
            probs.append(f"{t}: not measured")
            continue
        if r.get("verdict") not in ("converged", "floor") or not _le(r.get("mass_balance"), MASS_BALANCE) or not _le(r.get("force_balance"), MASS_BALANCE):
            probs.append(f"{t}: {r.get('verdict')}, mass balance {r.get('mass_balance')}, force balance {r.get('force_balance')}")
        cd = kliegel_levine(g, _num(r.get("throat_curvature"))) if t != "moc" else None
        if cd is not None and not _le(_rel(r.get("cd"), cd), NOZZLE_FLOW):
            probs.append(f"{t}: flow coefficient {r.get('cd')} against {cd:.4f}")
        if t == "moc":
            m = _num(r.get("design_mach"))
            e = [_rel(r.get(k), m) for k in ("exit_axis_mach", "exit_wall_mach")]
            if not all(_le(x, MOC_MACH) for x in e):
                probs.append(f"moc: exit Mach {r.get('exit_axis_mach')} on the axis, {r.get('exit_wall_mach')} at the wall against {m}")
            want, tol = cf_vac(m, g), MOC_THRUST
        else:
            m = mach_of_area(eps, g)
            want, tol = _num(r.get("divergence_factor")) * cf_momentum(m, g) + eps * pressure(m, g), NOZZLE_THRUST
        f = _rel(_num(r.get("cf_vac")) / _num(r.get("cd")), want)
        if not _le(f, tol):
            probs.append(f"{t}: thrust per flow {f * 100:+.2f} % (<= {tol * 100:g} %)")
        else:
            text.append(f"{t} thrust {f * 100:+.2f} %")
    return _fail(probs) if probs else (True, ", ".join(text) + f"; the minimum-length nozzle leaves within {MOC_MACH * 100:g} % of its Mach number")


def n2(fl):
    p, why = need_flow(fl, "plumes")
    if p is None:
        return False, why
    probs, a, k, d = [], p.get("adapted") or {}, p.get("cells") or {}, p.get("disk") or {}
    if not _le(a.get("axis_pressure_error"), ADAPTED_P):
        probs.append(f"adapted jet: pressure on the axis off by {a.get('axis_pressure_error')} (<= {ADAPTED_P:g})")
    e = _rel(k.get("cell_length_d"), pack_cell(_num(k.get("jet_mach")))) if _num(k.get("jet_mach")) > 1 else math.nan
    if not _le(e, PACK_LENGTH) or not 1.0 < _num(k.get("pe_over_pa")) <= 1.25:
        probs.append(f"shock cells {k.get('cell_length_d')} diameters long at Mach {k.get('jet_mach')}, pe/pa {k.get('pe_over_pa')}: {e * 100:.1f} % off (<= {PACK_LENGTH * 100:g} %)")
    r = _num(d.get("p0_over_pa"))
    f = _rel(d.get("disk_x_d"), mach_disk(r)) if r > 0 else math.nan
    if not _le(f, DISK_X) or not DISK_RATIOS[0] <= r <= DISK_RATIOS[1]:
        probs.append(f"Mach disk at {d.get('disk_x_d')} diameters for p0/pa {d.get('p0_over_pa')}: {f * 100:.1f} % off (<= {DISK_X * 100:g} %)")
    return _fail(probs) if probs else (True, f"adapted jet {_num(a['axis_pressure_error']) * 100:.2f} %, shock cell length {e * 100:+.1f} % of Pack's, Mach disk {f * 100:+.1f} % of Ashkenas and Sherman's")


def n3(fl):
    p, why = need_flow(fl, "sudden_start")
    if p is None:
        return False, why
    probs = []
    if not _le(_rel(p.get("thrust_end_N"), p.get("thrust_steady_N")), START_THRUST):
        probs.append(f"thrust at the end {p.get('thrust_end_N')} N against {p.get('thrust_steady_N')} N steady")
    if not _le(_rel(p.get("time_reached_s"), p.get("time_asked_s")), 1e-6):
        probs.append(f"stopped at {p.get('time_reached_s')} s, asked for {p.get('time_asked_s')} s")
    probs += _true(p, ("at_rest_first", "thrust_rises"), "sudden start")
    return _fail(probs) if probs else (True, f"thrust at the end {_rel(p['thrust_end_N'], p['thrust_steady_N']) * 100:+.2f} % of the steady one (<= {START_THRUST * 100:g} %)")


def r1(eng, fl):
    p, why = need(eng, "meshes")
    if p is None:
        return False, why
    m, why = need_flow(fl, "memory")
    if m is None:
        return False, why
    probs = []
    for dom in ("nozzle", "nozzle_plume"):
        rows = {r.get("preset"): r for r in p.get("rows") or [] if r.get("domain") == dom}
        for k, n in PRESETS.items():
            if not _le(_rel((rows.get(k) or {}).get("cells"), n), PRESET_CELLS):
                probs.append(f"{dom} {k}: {(rows.get(k) or {}).get('cells')} cells, not {n:,}")
    probs += _true(p, ("limit_refused", "below_limit_allowed"), "memory limit")
    if not _le(_num(p.get("limit_default")) - MEMORY_LIMIT, 1e-12):
        probs.append(f"limit {p.get('limit_default')} (PLAN 8.10: {MEMORY_LIMIT})")
    worst, rows = 0.0, m.get("rows") or []
    if len(rows) < 3:
        probs.append(f"{len(rows)} runs with their memory (>= 3)")
    for r in rows:
        e = _rel(r.get("estimated_bytes"), r.get("allocated_bytes"))
        if not _le(e, MEMORY_TOL):
            probs.append(f"{r.get('case')}: {r.get('estimated_bytes')} bytes estimated, {r.get('allocated_bytes')} taken")
        else:
            worst = max(worst, abs(e))
    return _fail(probs) if probs else (True, f"{len(PRESETS)} presets on two domains within {PRESET_CELLS * 100:g} %; memory estimate {worst * 100:.2f} % off (<= {MEMORY_TOL * 100:g} %); more than {MEMORY_LIMIT * 100:g} % of the card is refused")


def r2(fl):
    p, why = need_flow(fl, "time_estimate")
    if p is None:
        return False, why
    rows, probs, rate, total = p.get("rows") or [], [], 0.0, 1.0
    if len(rows) < 3:
        probs.append(f"{len(rows)} runs (>= 3)")
    for r in rows:
        e = _rel(r.get("estimated_ms_per_iteration"), r.get("ms_per_iteration"))
        t = _num(r.get("estimated_s")) / _num(r.get("seconds")) if _num(r.get("seconds")) > 0 else math.nan
        if not _le(e, RATE_TOL) or not 1 / TIME_FACTOR <= t <= TIME_FACTOR:
            probs.append(f"{r.get('case')}: {r.get('estimated_ms_per_iteration')} ms per iteration estimated, {r.get('ms_per_iteration')} measured; {r.get('estimated_s')} s against {r.get('seconds')} s")
        else:
            rate, total = max(rate, abs(e)), max(total, t, 1 / t)
    return _fail(probs) if probs else (True, f"{len(rows)} runs: time per iteration within {rate * 100:.0f} % (<= {RATE_TOL * 100:g} %), whole run within a factor of {total:.1f} (<= {TIME_FACTOR:g})")


def x1(eng, vtk):
    p, why = need(eng, "vtk")
    if p is None:
        return False, why
    v, why = need(vtk, "file", "vtk")
    if v is None:
        return False, why
    probs, worst = [], 0.0
    if not re.search(r"vtk|paraview", str(vtk.get("read_with")), re.I):
        probs.append(f"read with {vtk.get('read_with')!r}")
    if vtk.get("code_hash") != eng.get("code_hash"):
        probs.append("the file that was read belongs to other code")
    for k in ("cells", "points"):
        if not v.get(k) or v.get(k) != p.get(k):
            probs.append(f"{k}: {v.get(k)} read, {p.get(k)} written")
    if not _le(_rel(v.get("area_m2"), p.get("area_m2")), VTK_TOL) or v.get("cell_types") != ["quad"]:
        probs.append(f"area {v.get('area_m2')} m2 against {p.get('area_m2')}, cells {v.get('cell_types')}")
    for f in VTK_FIELDS:
        a, b = (v.get("fields") or {}).get(f) or {}, (p.get("fields") or {}).get(f) or {}
        e = [_rel(a.get(k), b.get(k)) if _num(b.get(k)) else _num(a.get(k)) for k in ("min", "max", "mean", "weighted")]
        if not b or not all(_le(x, VTK_TOL) for x in e):
            probs.append(f"{f}: read {a}, written {b}")
        else:
            worst = max(worst, *map(abs, e))
    return _fail(probs) if probs else (True, f"{vtk['read_with']}: {v['cells']:,} cells and {len(VTK_FIELDS)} fields read again, worst {worst:.1e} (<= {VTK_TOL:g})")


# ----------------------------------------------------------------------------- the app's engines, routes, old projects

def e1(fl):
    p, why = need_flow(fl, "engines")
    if p is None:
        return False, why
    rows, probs, worst = {r.get("engine"): r for r in p.get("rows") or []}, [], 0.0
    for k in ENGINES:
        r = rows.get(k) or {}
        e = _rel(r.get("thrust_N"), r.get("thrust_expected_N"))
        if r.get("status") != "solved" or r.get("verdict") not in ("converged", "floor"):
            probs.append(f"{k}: {r.get('status')}, {r.get('verdict')}")
        elif not _le(e, ENGINE_THRUST) or not _le(r.get("mass_balance"), MASS_BALANCE) or not _le(r.get("force_balance"), MASS_BALANCE):
            probs.append(f"{k}: thrust {e * 100:+.2f} %, mass balance {r.get('mass_balance')}, force balance {r.get('force_balance')}")
        else:
            worst = max(worst, abs(e))
    if not any((rows.get(k) or {}).get("domain") == "nozzle_plume" for k in ENGINES):
        probs.append("no engine was run with its plume")
    return _fail(probs) if probs else (True, f"{len(ENGINES)} engines converge; thrust within {worst * 100:.2f} % of the engine's gas in a nozzle of that divergence factor (<= {ENGINE_THRUST * 100:g} %)")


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
    for i in T28_IDS:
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
    return True, f"{len(T28_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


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
    run = [_num(x) for x in (u.get("while_running") or {}).get("switch_ms") or []]
    if len(run) < LATER_VISITS_MIN or not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in run):
        probs.append(f"while a flow field is worked out: {[round(x, 1) for x in run]} ms ({LATER_VISITS_MIN} visits < {PAGE_SWITCH_MS:g})")
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} tabs, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms; during a run {max(run):.1f} ms (< {PAGE_SWITCH_MS:g})"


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
    s, probs, worst, off = u.get("scale") or {}, [], 0.0, 0.0
    if len(s.get("rows") or []) < 3 or len(s.get("probes") or []) < 3:
        probs.append(f"{len(s.get('rows') or [])} lengths and {len(s.get('probes') or [])} probes (>= 3 of each)")
    for r in s.get("rows") or []:
        e = _rel(_num(r.get("drawn_px")) / _num(s.get("px_per_m")), r.get("size_m"))
        if not _le(e, SCALE_TOL):
            probs.append(f"{r.get('what')}: drawn {r.get('drawn_px')} px, {e * 100:+.2f} %")
        else:
            worst = max(worst, abs(e))
    for r in s.get("probes") or []:
        e = _rel(r.get("page"), r.get("engine"))
        if not _le(e, PROBE_TOL):
            probs.append(f"probe {r.get('what')}: page {r.get('page')}, engine {r.get('engine')}")
        else:
            off = max(off, abs(e))
    if probs:
        return _fail(probs)
    return True, f"{len(s['rows'])} lengths within {worst * 100:.2f} % of one scale (<= {SCALE_TOL * 100:g} %); {len(s['probes'])} probes within {off * 100:.2f} % of the engine (<= {PROBE_TOL * 100:g} %)"


def p7(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    d, probs = u.get("picture") or {}, []
    if not _num(d.get("width")) >= 1280 or not _num(d.get("height")) >= 480 or not _num(d.get("bytes")) > 20000:
        probs.append(f"{d.get('width')} x {d.get('height')} px, {d.get('bytes')} bytes")
    head = d.get("header") or {}
    probs += [f"header without {k}" for k in HEADER_PARTS if not head.get(k)]
    foot = str(d.get("footer") or "").lower()
    probs += [f"footer {foot!r} does not say '{w}'" for w in FOOTER_WORDS if w not in foot]
    if not d.get("colour_bar_unit") or not _num(d.get("colour_bar_ticks")) >= 3:
        probs.append(f"colour bar: unit {d.get('colour_bar_unit')!r}, {d.get('colour_bar_ticks')} numbers")
    probs += _true(d, ("header_painted", "footer_painted", "colour_bar_painted"), "picture")
    return _fail(probs) if probs else (True, f"{d['width']} x {d['height']} px with {', '.join(HEADER_PARTS)}, colour bar in {d['colour_bar_unit']} and the footer")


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
        if "frozen at T28" not in next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), ""):
            probs.append(f"PLAN row '{row}' is not frozen at T28")
    probs += [f"UI_SPEC has no change row for {i}" for i in UI_ROWS if not any(i in ln and "T28" in ln for ln in spec.splitlines() if ln.startswith("|"))]
    if not list((root / "docs" / "adr").glob("ADR-031*.md")):
        probs.append("ADR-031 missing")
    for c in GOLDEN_CASES:
        f = root / "validation" / "cases" / c / "source.md"
        if not f.is_file() or "Citation:" not in f.read_text(encoding="utf-8"):
            probs.append(f"{c}: source.md without a citation")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T28"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    if probs:
        return _fail(probs)
    return True, f"{len(PLAN_ROWS)} PLAN rows frozen at T28; {len(UI_ROWS)} UI_SPEC rows; ADR-031; {len(GOLDEN_CASES)} cases with their sources"


def pytest_summary(out: str) -> str:
    """pytest's own last line. NASA CEA writes its warnings through a buffer of its own that is emptied when the program ends, after that line."""
    lines = out.strip().splitlines()
    return next((ln for ln in reversed(lines) if re.search(r"\b\d+ (passed|failed|errors?|skipped)\b.* in [\d.]+s", ln)), lines[-1] if lines else "(no output)")


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t28_*.py"))
    if len(tests) < UNIT_FILES_MIN:
        return False, f"only {len(tests)} T28 test files (>= {UNIT_FILES_MIN})"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t28" / "test_verify_T28.py")],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t28.txt").write_text((p.stdout + p.stderr).replace(str(Path.home()), "~"), encoding="utf-8")
    tail = pytest_summary(p.stdout)
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h1(m):
    from run_T28 import code_hash
    if not m:
        return False, f"results/T28/metrics.json missing ({RUN_HINT} report)"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, fl, vtk, ui, m):
    return [
        ("S1 shock tube (CFD-01, V-CFD-01)", lambda: s1(fl)),
        ("S2 quasi-1D nozzle (CFD-01, V-CFD-05)", lambda: s2(fl)),
        ("S3 normal shock (CFD-01, V-CFD-04)", lambda: s3(fl)),
        ("S4 wedge (CFD-01, V-CFD-02)", lambda: s4(fl)),
        ("S5 15 degree cone nozzle (CFD-01)", lambda: s5(fl)),
        ("S6 as T4's kernels", lambda: s6(fl)),
        ("S7 f32 on the graphics card vs f64", lambda: s7(fl)),
        ("L1 laminar Couette flow (CFD-02, V-CFD-03)", lambda: l1(fl)),
        ("L2 laminar flat plate (CFD-02)", lambda: l2(fl)),
        ("L3 laminar pipe (CFD-02)", lambda: l3(fl)),
        ("C1 convergence monitor (CFD-07)", lambda: c1(eng)),
        ("N1 nozzles of the app (CFD-01)", lambda: n1(fl)),
        ("N2 plumes (CFD-01)", lambda: n2(fl)),
        ("N3 sudden start (CFD-01)", lambda: n3(fl)),
        ("R1 meshes and memory (CFD-08, SET-07)", lambda: r1(eng, fl)),
        ("R2 time estimate (UX-CF1)", lambda: r2(fl)),
        ("X1 VTK read again (CFD-09)", lambda: x1(eng, vtk)),
        ("E1 the project's engines", lambda: e1(fl)),
        ("A1 API", lambda: a1(eng)),
        ("V1 golden cases", lambda: v1(eng)),
        ("Z1 projects as before T28, bit for bit", lambda: z1(eng)),
        ("P1 page run: IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard", lambda: p4(ui)),
        ("P5 window sizes", lambda: p5(ui)),
        ("P6 picture to scale, probes (UX-CF2)", lambda: p6(ui)),
        ("P7 saved picture (UX-CF3, CFD-11)", lambda: p7(ui)),
        ("K1 nothing reaches out", k1),
        ("Q1 frozen rows, ADR-031, sources", q1),
        ("U1 T28 unit tests", u1),
        ("H1 results current", lambda: h1(m)),
    ]


def main() -> int:
    eng, fl, vtk, ui, m = (load(f"{n}.json") for n in ("engine", "flow", "vtk", "ui", "metrics"))
    failed = 0
    for label, fn in checks(eng, fl, vtk, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        failed += ok is not True
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T28: FAIL ({failed} failed)" if failed else f"verify_T28: PASS (engine: {eng['source']}, flows: {fl['source']} on {fl.get('adapter')}, VTK: {vtk['read_with']}, page: {ui['source']})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
