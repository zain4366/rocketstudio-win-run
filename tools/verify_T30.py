"""verify_T30: the optimiser, the engine optimiser and exact gradients (PLAN 11 T30 "Checks first"; PLAN 8.20; ADR-033).

Run with the engine venv's Python (tools/verify_T30.ps1). Reads what tools/run_T30.py measured (results/T30/engine.json), the sizes of the Windows build (results/T30/sizes.json) and the page
run tools/t30/e2e_T30.cjs (results/T30/ui.json); runs the repository checks and the unit tests itself. Results measured in the cloud or on GitHub's own Windows machines count, as for T24 to
T29; the last line names the sources used.

The published numbers stand in this file or in validation/cases and the errors are worked out here. Every threshold was written in the commit "T30: checks", before the engine code (ADR-033).
Never loosened (PLAN 11.0 rule 4).

Checks
  G1  gradients against central differences of the production solvers: 20 named inputs of three projects, six outputs each
  G2  the same gradients against the complex step
  G3  the gradient run gives the flight's own numbers
  G4  the motor's inputs once more with nothing held: the production solvers as they are
  G5  a burn-rate law in ranges (KNSB as in the example) against differences over wide steps
  G6  the whole table (every numeric input, six outputs) is worked out in reasonable time
  O1  ballast for a target apogee: both methods, flown again by the app
  O2  the gradient method reaches the derivative-free optimum with fewer rockets flown
  O3  limits and constraints are kept; the best motor is the one that flying each of them finds
  E1  best O/F against the optimum of the propellant sweep (PRP-03)
  E2  best expansion ratio at an ambient pressure: the exit pressure is the ambient pressure
  E3  best engine for apogee against a grid of flights
  D1  "Apply to design" gives the numbers that were shown and is one step to undo, to the last byte
  S1  sizes of the Windows build (PLAN 8.14); no new package
  A1  every route in API_FEATURES answered as it should
  V1  the golden cases V-OPT-01 and V-OPT-02 pass
  Z1  projects from before T30: saved bytes, input hashes and solved values equal the code before T30, bit for bit
  P1  page run: every T30 ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests; no bare "null" on a page
  P2  page switch < PAGE_SWITCH_MS on every tab, first and later visits, also while an optimiser runs
  P3  contrast as T18 in four themes on every tab
  P4  keyboard: every control of every tab reached by Tab
  P5  the smallest and the largest window of the plan: nothing cut off, no sideways scrolling
  P6  the two rockets of the before/after picture are drawn to one scale
  K1  no network module in the new engine code; the page code names no address
  Q1  PLAN rows frozen at T30, RQ25 answered; ADR-033; UI_SPEC rows; each case has its source; no product name in results/T30
  U1  T30 unit tests: 0 failed, 0 skipped
  H1  results current: the code hash in results/T30/metrics.json equals the hash of the code now

Prints one line per check and "verify_T30: PASS" only if all pass.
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
OUT = ROOT / "results" / "T30"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from verify_T28 import _fail, _le, _num, _rel, _true, pytest_summary  # noqa: E402

# ---- thresholds (written in "T30: checks", before the engine code; ADR-033; never loosened, PLAN 11.0 rule 4)
# G1, G2 (PLAN 11 T30)
CENTRAL, COMPLEX = 1e-4, 1e-8
# What is compared is an elasticity: per cent of the output for one per cent of the input. Below NOTHING an input has no effect: a difference quotient of a flight cannot tell it from none.
NOTHING = 1e-6
OUTPUTS = ("apogee_m", "max_mach", "rail_exit_speed_m_s", "stability_cal", "landing_distance_m", "total_impulse_Ns")
INPUTS_MIN = 20
# part | parameter, as rocketstudio.opt.variables names them. Left out are inputs at a kink of the flight, where a derivative exists on one side only and a central difference means nothing: a
# heading or a cant of 0, a delay or a fillet of 0, a nose shape at the end of its range, and the heights of the wind levels, which the wind table samples every 5 m.
INPUTS = {
    "l1-generic-h": ("Nose cone|length_m", "Nose cone|thickness_m", "Airframe|length_m", "Airframe|material.density", "Nose cone + Airframe|outer_radius_m", "Motor mount|length_m",
                     "Fins|root_chord_m", "Fins|tip_chord_m", "Fins|sweep_m", "Fins|span_m", "Fins|thickness_m", "Shock cord and nomex|mass_kg", "Main parachute|diameter_m",
                     "GEN-H|total_mass_kg", "GEN-H|propellant_mass_kg", "Launch site|site.elevation_m", "Rail|rail.length_m", "Rail|rail.inclination_deg", "Wind level 2|wind.levels.1.speed_m_s",
                     "|thrust_scale"),
    "knsb-dual-deploy": ("Solid motor|propellant.density_kg_m3", "Solid motor|propellant.burn_rate.ranges.0.a_m_s_Pa_n", "Solid motor|propellant.burn_rate.ranges.0.n",
                         "Grain segments 1, 2, 3, 4|segments.0.outer_diameter_m", "Grain segments 1, 2, 3, 4|segments.0.length_m", "Grain segments 1, 2, 3, 4|segments.0.core_diameter_m",
                         "Solid motor|nozzle.throat_diameter_m", "Solid motor|nozzle.exit_diameter_m", "Solid motor|nozzle.half_angle_rad", "Solid motor|nozzle.efficiency",
                         "Solid motor|hardware.dry_mass_kg", "Nose cone|length_m", "Booster|length_m", "Fins|root_chord_m", "Fins|span_m", "Shock cords|mass_kg", "Main parachute|deploy.altitude_m",
                         "Drogue|diameter_m", "Rail|rail.inclination_deg", "Wind level 1|wind.levels.0.speed_m_s"),
    "l3-generic-m": ("Nose cone|length_m", "Payload / main bay|length_m", "Booster|thickness_m", "Nose cone + Payload / main bay + Booster|outer_radius_m", "Motor mount|material.density",
                     "Fins|tip_chord_m", "Fins|sweep_m", "Fins|span_m", "Fins|material.density", "Avionics bay|mass_kg", "Main parachute|diameter_m", "Main parachute|deploy.altitude_m",
                     "GEN-M|total_mass_kg", "Launch site|site.elevation_m", "Wind level 2|wind.levels.1.from_deg", "Wind level 3|wind.levels.2.speed_m_s", "|drag_scale", "|structure_mass", "|chute_cd",
                     "|wind_speed"),
}
MOTOR_INPUTS = tuple(k for k in INPUTS["knsb-dual-deploy"] if k.startswith(("Solid motor", "Grain")))
# G3
SAME = 1e-12
SAME_PROJECTS = ("l1-generic-h", "l2-generic-j", "l3-generic-m", "knsb-dual-deploy", "rocketpy-valetudo")
# G4: the solver chooses its own time steps on each side, which a difference over a step of 1e-3 sees. Where their number changes inside the step, the result jumps, and the step is halved, three times at most (FR-T30-01)
FREE, FREE_STEP, FREE_HALVINGS, FREE_OUTPUTS = 1e-3, 1e-3, 3, ("apogee_m", "total_impulse_Ns")
# G5: Nakka's law of KNSB jumps where its ranges meet, so only differences over many jumps' motion mean something, and only roughly
RANGES, RANGES_STEP = 0.15, 5e-3
RANGES_INPUTS = ("Solid motor|propellant.density_kg_m3", "Grain segments 1, 2, 3, 4|segments.0.outer_diameter_m", "Grain segments 1, 2, 3, 4|segments.0.length_m", "Grain segments 1, 2, 3, 4|segments.0.core_diameter_m",
                 "Solid motor|nozzle.throat_diameter_m", "Solid motor|nozzle.exit_diameter_m")
# G6
TABLE_S, TABLE_INPUTS_MIN = 60.0, 60
# O1, O2 (PLAN 11 T30)
TARGET_APOGEE = 0.005
OPTIMUM, OPTIMUM_CASES_MIN = 0.005, 3
METHODS = ("gradient", "derivative_free")
# O3
LIMIT_TOL = 1e-3                                            # of the limit's own size; a variable stays within its range exactly
MOTORS_MIN = 3
# E1 (PLAN 11 T30), E2, E3
BEST_OF, BEST_OF_PAIRS_MIN = 0.05, 4
EXIT_PRESSURE, EXIT_PRESSURE_MIN = 0.02, 2
COUPLED, COUPLED_ENGINES, COUPLED_GRID_MIN = 0.005, ("liquid", "hybrid"), 12
# D1
SHOWN = 1e-9
# S1 (PLAN 8.14)
SIDECAR_MB, INSTALLER_MB = 700.0, 300.0
API_FEATURES = ("no_rocket_said", "no_motor_said", "quick_mode_said", "variables_listed", "bad_bounds_refused", "unknown_variable_refused", "no_variable_refused", "goal_each", "target_goal", "constraint_each", "run_gradient", "run_derivative_free",
                "run_motor_choice", "live_history", "cancel_keeps_best", "max_evaluations_held", "result_before_after", "active_limits_named", "apply_one_undo", "apply_gives_the_shown_numbers", "apply_after_change_refused", "undo_apply_exact",
                "stale_after_edit", "deployment_altitude_variable", "ballast_made_when_missing", "multi_stage_rocket", "solid_motor_variables", "chamber_pressure_constraint", "impossible_constraint_said", "failed_points_survived", "six_dof_check",
                "engine_liquid", "engine_hybrid", "engine_solid", "engine_no_engine_said", "engine_goal_isp", "engine_goal_apogee", "engine_without_rocket_apogee_refused", "engine_limits_named", "engine_apply_undo",
                "sensitivity_table", "sensitivity_ranked", "sensitivity_units", "sensitivity_beside_mc", "sensitivity_not_worked_out_said", "sensitivity_outdated_said", "csv", "search_finds", "calc_steps", "report_section",
                "old_project_without_opt", "save_and_open")
GOLDEN_CASES = ("V-OPT-01", "V-OPT-02")
OLD_EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model", "hybrid-n2o-htpb-blowdown", "hybrid-gox-htpb-regulated", "liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class")
OLD_RESULTS = ("solid", "aero", "flight", "liquid")
# pages
PAGE_SWITCH_MS = 150.0             # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5                # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 40
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("optimize/Rocket", "optimize/Engine", "optimize/Sensitivity", "mc/Sensitivity")
WINDOWS = ("1280x720", "1536x864", "1920x1080")
SCALE_TOL = 0.01
T30_IDS = ("UX-OP1", "UX-OP2", "UX-OP3", "OPT-01", "OPT-02", "OPT-03", "OPT-05")
UI_FEATURES = ("variables_table", "variable_add", "variable_remove", "variable_on_off", "variable_bounds", "wrong_bounds_said", "goal_picker", "target_goal", "constraints_table", "method_choice", "method_cost_said", "motor_choice", "run", "run_progress",
               "goal_plot", "best_card", "cancel", "cancel_keeps_best", "page_usable_while_running", "before_after_table", "before_after_picture", "limits_named", "apply", "apply_undo", "outdated_said", "no_rocket_said", "six_dof_shown",
               "engine_page", "engine_goal", "engine_run", "engine_result", "engine_plot", "engine_apply", "engine_none_said", "sensitivity_run", "sensitivity_table", "sensitivity_output_choice", "sensitivity_bars", "sensitivity_filter", "sensitivity_beside_mc",
               "sensitivity_outdated", "csv_history", "csv_sensitivity", "units", "undo", "badge", "keyboard_run")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx", "http.server", "socketserver")
NEW_CODE = ("opt/module.py", "opt/optimise.py", "opt/engine_opt.py", "opt/gradients.py", "opt/chain.py", "opt/variables.py", "opt/golden.py", "opt/ad/dual.py", "opt/ad/shims.py", "opt/ad/twin.py", "opt/ad/rules.py", "api/t30.py")
NEW_JS = ("pages/optimize.js", "pages/optimize_engine.js", "pages/optimize_sens.js")
UNIT_FILES_MIN = 5
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
UI_SOURCES = ("webview2", "chrome-cloud", "chrome-github", "github-windows-webview2")
SIZE_SOURCES = ("laptop", "github-windows")
RUN_HINT = "tools/run_T30.py"
PLAN_ROWS = ("Exact gradients (OPT-05)", "Design optimiser (OPT-01, OPT-02)", "Engine optimiser (OPT-03)", "Pages (UX-OP1 to UX-OP3)")
UI_ROWS = ("UX-OP1", "UX-OP2", "UX-OP3")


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
        return None, f"results/T30/{name}.json not measured yet ({RUN_HINT} {name})"
    if doc.get("source") not in ENGINE_SOURCES:
        return None, f"{name}.json measured in {doc.get('source')!r}, not one of {', '.join(ENGINE_SOURCES)}"
    p = doc.get(part)
    if not p:
        return None, f"{name}.json has no '{part}' ({RUN_HINT} {name})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, f"results/T30/ui.json not measured yet ({RUN_HINT} page)"
    if ui.get("source") not in UI_SOURCES:
        return None, f"ui.json from {ui.get('source')!r}, not one of {', '.join(UI_SOURCES)}"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


# ----------------------------------------------------------------------------- gradients

def off(ours, reference, size, value) -> float:
    """Relative error of a derivative; `size` is the input's size and `value` the output's, which give the smallest derivative that counts."""
    ours, reference, floor = _num(ours), _num(reference), NOTHING * abs(_num(value)) / _num(size) if _num(size) > 0 else math.nan
    if not math.isfinite(floor):
        return math.nan
    whole = max(abs(reference), floor)
    if ours == reference:
        return 0.0
    return abs(ours - reference) / whole if whole > 0 else math.nan


def _gradient_rows(eng):
    p, why = need(eng, "gradients")
    if p is None:
        return None, why
    rows, probs = {(r.get("project"), r.get("input")): r for r in p.get("rows") or []}, []
    for project, inputs in INPUTS.items():
        if len(set(inputs)) < INPUTS_MIN:
            probs.append(f"{project}: {len(set(inputs))} inputs (>= {INPUTS_MIN})")
        probs += [f"{project}, {i}: not measured" for i in inputs if (project, i) not in rows]
    return (None, "; ".join(probs[:4])) if probs else (rows, "")


def _against(eng, key: str, tol: float, what: str):
    rows, why = _gradient_rows(eng)
    if rows is None:
        return False, why
    probs, worst, where, moving = [], 0.0, "", 0
    for project, inputs in INPUTS.items():
        for i in inputs:
            r = rows[project, i]
            for k in OUTPUTS:
                o = (r.get("outputs") or {}).get(k) or {}
                e = off(o.get("gradient"), o.get(key), r.get("size"), o.get("value"))
                moving += abs(_num(o.get(key))) * _num(r.get("size")) > NOTHING * abs(_num(o.get("value")))
                if not e <= tol:
                    probs.append(f"{project}, {i}, {k}: {o.get('gradient')} against {o.get(key)} ({e:.1e})")
                elif e > worst:
                    worst, where = e, f"{project}, {i}, {k}"
    return _fail(probs) if probs else (True, f"{len(INPUTS)} projects x {INPUTS_MIN} inputs x {len(OUTPUTS)} outputs, {moving} of them not zero: largest difference from {what} {worst:.1e} (<= {tol:g}; {where})")


def g1(eng):
    return _against(eng, "central", CENTRAL, "central differences")


def g2(eng):
    return _against(eng, "complex_step", COMPLEX, "the complex step")


def g3(eng):
    p, why = need(eng, "same_values")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    for project in SAME_PROJECTS:
        mine = {r.get("output"): r for r in rows if r.get("project") == project}
        for k in OUTPUTS:
            r = mine.get(k) or {}
            e = 0.0 if r.get("run") is not None and r.get("run") == r.get("flight") else _rel(r.get("run"), r.get("flight"))
            if not _le(e, SAME):
                probs.append(f"{project}, {k}: {r.get('run')} in the gradient run, {r.get('flight')} in the flight")
            else:
                worst = max(worst, abs(e))
    return _fail(probs) if probs else (True, f"{len(SAME_PROJECTS)} projects, {len(OUTPUTS)} outputs: largest difference {worst:.0e} (<= {SAME:g})")


def _wide(eng, part: str, inputs, tol: float, step: float, what: str):
    p, why = need(eng, part)
    if p is None:
        return False, why
    if not _le(_rel(p.get("step"), step), 1e-9):
        return False, f"measured over steps of {p.get('step')}, not {step:g}"
    rows, probs, worst = {(r.get("input"), r.get("output")): r for r in p.get("rows") or []}, [], 0.0
    for i in inputs:
        for k in FREE_OUTPUTS:
            r = rows.get((i, k)) or {}
            e = off(r.get("gradient"), r.get("quotient"), r.get("size"), r.get("value"))
            if not e <= tol:
                probs.append(f"{i}, {k}: {r.get('gradient')} against {r.get('quotient')} ({e * 100:.2f} %)")
            else:
                worst = max(worst, e)
    return _fail(probs) if probs else (True, f"{len(inputs)} inputs, {what}: within {worst * 100:.2f} % (<= {tol * 100:g} %)")


def g4(eng):
    """The step of an input follows from the solver's numbers of points alone: the first of 1e-3, 5e-4, ... with the same number on both sides as in the middle."""
    p, why = need(eng, "free_solver")
    if p is None:
        return False, why
    probs, halved = [], []
    for i in MOTOR_INPUTS:
        tries = [t for t in p.get("tries") or [] if t.get("input") == i]
        same = [bool(t.get("points")) and t.get("points") == t.get("points_up") == t.get("points_down") for t in tries]
        used = {r.get("step") for r in p.get("rows") or [] if r.get("input") == i}
        if not tries or same != [False] * (len(same) - 1) + [True] or len(tries) > FREE_HALVINGS + 1:
            probs.append(f"{i}: no distance with the same number of points on both sides ({[(t.get('step'), t.get('points_down'), t.get('points'), t.get('points_up')) for t in tries]})")
        elif [t.get("step") for t in tries] != [FREE_STEP / 2 ** k for k in range(len(tries))] or used != {tries[-1]["step"]}:
            probs.append(f"{i}: judged over {sorted(used, key=str)}, tried {[t.get('step') for t in tries]}")
        elif len(tries) > 1:
            halved.append(f"{i.split('|')[1]} over {tries[-1]['step']:g}")
    if probs:
        return _fail(probs)
    ok, text = _wide(eng, "free_solver", MOTOR_INPUTS, FREE, FREE_STEP, "the solvers left free")
    return ok, text + (f"; {', '.join(halved)}, because the solver's number of points changes inside {FREE_STEP:g} (FR-T30-01)" if ok and halved else "")


def g5(eng):
    return _wide(eng, "ranges", RANGES_INPUTS, RANGES, RANGES_STEP, "burn-rate law in ranges")


def g6(eng):
    p, why = need(eng, "table_time")
    if p is None:
        return False, why
    rows, probs = {r.get("project"): r for r in p.get("rows") or []}, []
    for project in INPUTS:
        r = rows.get(project) or {}
        if not 0 < _num(r.get("seconds")) <= TABLE_S or not _num(r.get("inputs")) >= TABLE_INPUTS_MIN:
            probs.append(f"{project}: {r.get('inputs')} inputs in {r.get('seconds')} s (>= {TABLE_INPUTS_MIN} inputs in <= {TABLE_S:g} s)")
    return _fail(probs) if probs else (True, ", ".join(f"{k}: {rows[k]['inputs']} inputs in {_num(rows[k]['seconds']):.0f} s" for k in INPUTS) + f" (<= {TABLE_S:g} s)")


# ----------------------------------------------------------------------------- the optimisers

def o1(eng):
    p, why = need(eng, "ballast")
    if p is None:
        return False, why
    rows, probs, text = {r.get("method"): r for r in p.get("rows") or []}, [], []
    for m in METHODS:
        r = rows.get(m) or {}
        e, x = _rel(r.get("apogee_flown_m"), p.get("target_m")), _num(r.get("ballast_kg"))
        if not _le(e, TARGET_APOGEE) or not x > 0 or not abs(_rel(p.get("target_m"), p.get("apogee_before_m"))) > 0.05:
            probs.append(f"{m}: {r.get('ballast_kg')} kg flies to {r.get('apogee_flown_m')} m, target {p.get('target_m')} m (from {p.get('apogee_before_m')} m)")
        else:
            text.append(f"{m} {x * 1000:.0f} g, {e * 100:+.2f} %")
    return _fail(probs) if probs else (True, f"target {_num(p['target_m']):.0f} m from {_num(p['apogee_before_m']):.0f} m: " + "; ".join(text) + f" (<= {TARGET_APOGEE * 100:g} %)")


def o2(eng):
    p, why = need(eng, "optimisers")
    if p is None:
        return False, why
    rows, probs, text = p.get("cases") or [], [], []
    if len(rows) < OPTIMUM_CASES_MIN:
        probs.append(f"{len(rows)} cases (>= {OPTIMUM_CASES_MIN})")
    for r in rows:
        g, d = r.get("gradient") or {}, r.get("derivative_free") or {}
        sign = {"max": 1.0, "min": -1.0}.get(r.get("goal"), math.nan)
        worse = -sign * _rel(g.get("value"), d.get("value"))                     # how much worse the gradient method's goal is; better is no error
        better = sign * _rel(d.get("value"), r.get("before"))
        if not worse <= OPTIMUM or not better > 0.01 or not 0 < _num(g.get("rockets")) < _num(d.get("rockets")):
            probs.append(f"{r.get('case')}: {g.get('value')} in {g.get('rockets')} rockets against {d.get('value')} in {d.get('rockets')} (before {r.get('before')})")
        else:
            text.append(f"{r['case']}: {-worse * 100:+.2f} %, {g['rockets']} rockets for {d['rockets']} ({_num(g.get('seconds')):.0f} s for {_num(d.get('seconds')):.0f} s)")
    return _fail(probs) if probs else (True, "; ".join(text) + f" (no worse than {OPTIMUM * 100:g} %, fewer rockets; the time is printed, not judged)")


def o3(eng):
    p, why = need(eng, "optimisers")
    if p is None:
        return False, why
    m, why = need(eng, "motor_choice")
    if m is None:
        return False, why
    probs, n, touched = [], 0, 0
    for r in p.get("cases") or []:
        for method in METHODS:
            s = r.get(method) or {}
            if not s.get("constraints") or not s.get("variables"):
                probs.append(f"{r.get('case')}, {method}: no constraints or variables recorded")
            for c in s.get("constraints") or []:
                x, lo, hi = _num(c.get("value")), c.get("min"), c.get("max")
                bad = (lo is not None and x < _num(lo) - LIMIT_TOL * abs(_num(lo))) or (hi is not None and x > _num(hi) + LIMIT_TOL * abs(_num(hi)))
                n, touched = n + 1, touched + any(b is not None and _le(_rel(x, b), LIMIT_TOL) for b in (lo, hi))
                if bad or not math.isfinite(x):
                    probs.append(f"{r.get('case')}, {method}: {c.get('key')} {c.get('value')} outside {lo} to {hi}")
            probs += [f"{r.get('case')}, {method}: {v.get('id')} {v.get('value')} outside {v.get('min')} to {v.get('max')}" for v in s.get("variables") or [] if not _num(v.get("min")) <= _num(v.get("value")) <= _num(v.get("max"))]
    if not touched:
        probs.append("no constraint was active at an optimum, so none was tested")
    rows = m.get("rows") or []
    if len(rows) < MOTORS_MIN or any(not math.isfinite(_num(r.get("best_alone"))) for r in rows):
        probs.append(f"{len(rows)} motors optimised one by one (>= {MOTORS_MIN})")
    elif m.get("chosen") != max(rows, key=lambda r: _num(r["best_alone"])).get("motor"):
        probs.append(f"motor {m.get('chosen')} chosen, {max(rows, key=lambda r: _num(r['best_alone'])).get('motor')} is the best of {len(rows)}")
    return _fail(probs) if probs else (True, f"{n} constraints kept ({touched} of them active), every variable within its range; motor {m['chosen']} is the best of {len(rows)}")


def e1(eng):
    p, why = need(eng, "best_of")
    if p is None:
        return False, why
    rows, probs, text = p.get("rows") or [], [], []
    if len({r.get("pair") for r in rows}) < BEST_OF_PAIRS_MIN:
        probs.append(f"{len({r.get('pair') for r in rows})} propellant pairs (>= {BEST_OF_PAIRS_MIN})")
    for r in rows:
        e = _num(r.get("of")) - _num(r.get("sweep_of"))
        if not _le(e, BEST_OF) or r.get("sweep_at_edge") is not False:
            probs.append(f"{r.get('pair')}: O/F {r.get('of')}, the sweep's optimum {r.get('sweep_of')}")
        else:
            text.append(f"{r['pair']} {_num(r['of']):.3f} ({e:+.3f})")
    return _fail(probs) if probs else (True, "; ".join(text) + f" (<= {BEST_OF:g})")


def e2(eng):
    p, why = need(eng, "best_expansion")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    if len(rows) < EXIT_PRESSURE_MIN:
        probs.append(f"{len(rows)} engines (>= {EXIT_PRESSURE_MIN})")
    for r in rows:
        e = _rel(r.get("exit_pressure_Pa"), r.get("ambient_pressure_Pa"))
        if not _le(e, EXIT_PRESSURE):
            probs.append(f"{r.get('case')}: exit pressure {r.get('exit_pressure_Pa')} Pa at expansion ratio {r.get('eps')}, ambient {r.get('ambient_pressure_Pa')} Pa")
        else:
            worst = max(worst, abs(e))
    return _fail(probs) if probs else (True, f"{len(rows)} engines: exit pressure within {worst * 100:.2f} % of the ambient pressure (<= {EXIT_PRESSURE * 100:g} %)")


def e3(eng):
    p, why = need(eng, "coupled")
    if p is None:
        return False, why
    rows, probs, text = {r.get("engine"): r for r in p.get("rows") or []}, [], []
    for name in COUPLED_ENGINES:
        r = rows.get(name) or {}
        worse = -_rel(r.get("apogee_m"), r.get("grid_apogee_m"))
        if not worse <= COUPLED or not _num(r.get("grid_points")) >= COUPLED_GRID_MIN:
            probs.append(f"{name}: apogee {r.get('apogee_m')} m, best of {r.get('grid_points')} grid points {r.get('grid_apogee_m')} m")
        else:
            text.append(f"{name}: {_num(r['apogee_m']):.0f} m, {-worse * 100:+.2f} % against the best of {r['grid_points']}")
    return _fail(probs) if probs else (True, "; ".join(text) + f" (no worse than {COUPLED * 100:g} %)")


def d1(eng):
    p, why = need(eng, "apply")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    for what in ("rocket", "engine"):
        if not any(r.get("what") == what for r in rows):
            probs.append(f"{what}: not applied")
    for r in rows:
        probs += _true(r, ("changed", "undone_bytes_equal", "redone_bytes_equal"), f"{r.get('what')} {r.get('case')}")
        if r.get("undo_steps") != 1:
            probs.append(f"{r.get('what')} {r.get('case')}: {r.get('undo_steps')} steps to undo (1)")
        if not r.get("numbers"):
            probs.append(f"{r.get('what')} {r.get('case')}: no numbers compared")
        for k, (shown, now) in (r.get("numbers") or {}).items():
            e = 0.0 if shown == now else _rel(now, shown)
            if not _le(e, SHOWN):
                probs.append(f"{r.get('what')} {r.get('case')}, {k}: {shown} shown, {now} after")
            else:
                worst = max(worst, abs(e))
    return _fail(probs) if probs else (True, f"{len(rows)} designs applied: one step to undo, the project's bytes as before; {sum(len(r['numbers']) for r in rows)} numbers as shown to {worst:.0e}")


def s1(sz):
    if not sz:
        return False, f"results/T30/sizes.json not measured yet (the Windows build; {RUN_HINT} sizes)"
    if sz.get("source") not in SIZE_SOURCES:
        return False, f"sizes.json from {sz.get('source')!r}, not one of {', '.join(SIZE_SOURCES)}"
    side, inst, probs = _num(sz.get("sidecar_bytes")) / 1e6, _num(sz.get("installer_bytes")) / 1e6, []
    if not 0 < side <= SIDECAR_MB or not 0 < inst <= INSTALLER_MB:
        probs.append(f"sidecar {side:.0f} MB (<= {SIDECAR_MB:g}), installer {inst:.0f} MB (<= {INSTALLER_MB:g})")
    probs += _true(sz, ("optimiser_in_build", "packages_as_before"), "build")
    return _fail(probs) if probs else (True, f"sidecar {side:.0f} MB (<= {SIDECAR_MB:g}), installer {inst:.0f} MB (<= {INSTALLER_MB:g}), no new package ({sz['source']})")


# ----------------------------------------------------------------------------- routes, golden cases, old projects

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
        if sum(str(r.get("case")).startswith(kind) and r.get("what") == "result" for r in rows) < 2:
            probs.append(f"{kind}: fewer than 2 solved results compared")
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
    for i in T30_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    probs += [f"feature {f}: {feat.get(f)}" for f in UI_FEATURES if feat.get(f) is not True]
    probs += [f"{u.get(k)} {k.replace('_', ' ')}" for k in ("console_errors", "external_requests", "stray_words") if u.get(k) != 0]
    return _fail(probs) if probs else (True, f"{len(T30_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests")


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
        probs.append(f"while an optimiser runs: {[round(x, 1) for x in run]} ms ({LATER_VISITS_MIN} visits < {PAGE_SWITCH_MS:g})")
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
    s, probs, worst = u.get("scale") or {}, [], 0.0
    rows = s.get("rows") or []
    for which in ("before", "after"):
        if sum(r.get("which") == which for r in rows) < 3:
            probs.append(f"{which}: {sum(r.get('which') == which for r in rows)} lengths measured (>= 3)")
    for r in rows:
        e = _rel(_num(r.get("drawn_px")) / _num(s.get("px_per_m")) if _num(s.get("px_per_m")) > 0 else math.nan, r.get("size_m"))
        if not _le(e, SCALE_TOL):
            probs.append(f"{r.get('which')}, {r.get('what')}: drawn {r.get('drawn_px')} px, {e * 100:+.2f} %")
        else:
            worst = max(worst, abs(e))
    if not any(r.get("which") == "after" and r.get("changed") is True for r in rows):
        probs.append("no length that the optimiser changed was measured")
    return _fail(probs) if probs else (True, f"{len(rows)} lengths of both rockets within {worst * 100:.2f} % of one scale (<= {SCALE_TOL * 100:g} %)")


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
        if "frozen at T30" not in next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), ""):
            probs.append(f"PLAN row '{row}' is not frozen at T30")
    if "RQ25 is answered" not in plan:
        probs.append("PLAN does not say that RQ25 is answered")
    probs += [f"UI_SPEC has no change row for {i}" for i in UI_ROWS if not any(i in ln and "T30" in ln for ln in spec.splitlines() if ln.startswith("|"))]
    if not list((root / "docs" / "adr").glob("ADR-033*.md")):
        probs.append("ADR-033 missing")
    for c in GOLDEN_CASES:
        f = root / "validation" / "cases" / c / "source.md"
        if not f.is_file() or "Citation:" not in f.read_text(encoding="utf-8"):
            probs.append(f"{c}: source.md without a citation")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T30"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    return _fail(probs) if probs else (True, f"{len(PLAN_ROWS)} PLAN rows frozen at T30, RQ25 answered; {len(UI_ROWS)} UI_SPEC rows; ADR-033; {len(GOLDEN_CASES)} cases with their sources")


def u1():
    tests = sorted(str(p) for p in (ROOT / "engine" / "tests" / "unit").glob("test_t30_*.py"))
    if len(tests) < UNIT_FILES_MIN:
        return False, f"only {len(tests)} T30 test files (>= {UNIT_FILES_MIN})"
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t30" / "test_verify_T30.py")],
                       capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=str(ROOT / "engine")), cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t30.txt").write_text((p.stdout + p.stderr).replace(str(Path.home()), "~"), encoding="utf-8")
    tail = pytest_summary(p.stdout)
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h1(m):
    if not m:
        return False, f"results/T30/metrics.json missing ({RUN_HINT} report)"
    from run_T30 import code_hash
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, sz, ui, m):
    return [
        ("G1 gradients against central differences (OPT-05)", lambda: g1(eng)),
        ("G2 gradients against the complex step (OPT-05)", lambda: g2(eng)),
        ("G3 the gradient run gives the flight's numbers", lambda: g3(eng)),
        ("G4 motor inputs with the solvers left free", lambda: g4(eng)),
        ("G5 burn-rate law in ranges", lambda: g5(eng)),
        ("G6 time of the whole table", lambda: g6(eng)),
        ("O1 ballast for a target apogee (OPT-01)", lambda: o1(eng)),
        ("O2 gradient method against derivative-free (OPT-01, OPT-05)", lambda: o2(eng)),
        ("O3 constraints, ranges and the best motor (OPT-01)", lambda: o3(eng)),
        ("E1 best O/F against the propellant sweep (OPT-03)", lambda: e1(eng)),
        ("E2 best expansion ratio (OPT-03)", lambda: e2(eng)),
        ("E3 best engine for apogee (OPT-03)", lambda: e3(eng)),
        ("D1 apply to design, undo (OPT-02)", lambda: d1(eng)),
        ("S1 sizes of the build (PLAN 8.14)", lambda: s1(sz)),
        ("A1 API", lambda: a1(eng)),
        ("V1 golden cases", lambda: v1(eng)),
        ("Z1 projects as before T30, bit for bit", lambda: z1(eng)),
        ("P1 page run: IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard", lambda: p4(ui)),
        ("P5 window sizes", lambda: p5(ui)),
        ("P6 before/after picture to scale (UX-OP3)", lambda: p6(ui)),
        ("K1 nothing reaches out", k1),
        ("Q1 frozen rows, RQ25, ADR-033, sources", q1),
        ("U1 T30 unit tests", u1),
        ("H1 results current", lambda: h1(m)),
    ]


def main() -> int:
    eng, sz, ui, m = (load(f"{n}.json") for n in ("engine", "sizes", "ui", "metrics"))
    failed = 0
    for label, fn in checks(eng, sz, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        failed += ok is not True
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T30: FAIL ({failed} failed)" if failed else f"verify_T30: PASS (engine: {eng['source']}, build: {sz['source']}, page: {ui['source']})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
