"""verify_T14: Recovery and safety checks (PLAN 11.0 rule 4; T14 "Checks first"; STR-04, STR-05, STR-06, STR-08, STR-09,
STR-11, STR-12, STR-13, SET-09, UX-SR3, UX-SR4; PLAN 8.1, 8.8, 8.11, 8.12, 8.13; UI_SPEC 5.11, 5.18, 10, 11).

Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Run with the engine venv's Python (tools/verify_T14.ps1). Reads what tools/run_T14.py measured (results/T14: engine.json from
source "laptop", ui/e2e.json from the installed app, source "webview2", and the offline capture of the page run) and runs the
code checks and unit tests itself. Cloud dry runs carry other source names and never count. Thresholds are PLAN's and the T14
prompt's, written here before any T14 code, and never loosened (PLAN 11.0 rule 4).

Engine (source "laptop"; the same code runs in the cloud as a dry run)
  W1  hand-calc worked examples, each cited with source and page (validation/cases/V-REC-01..03: case.yaml and source.md
      naming the page), <= 0.5 %: parachute sizing for a target descent rate (V-REC-01), Knacke opening force (V-REC-02,
      Table 5-7), ideal-gas ejection charge (V-REC-03). A printed value with fewer than 3 significant figures cannot resolve
      0.5 % and is checked as a bracket (the case files say which, written before any T14 code); every case has >= 1 row
      compared at the tolerance. Also: Knacke's 2.547 (p. 5-129) equals 8/pi to 0.05 %; Pflanz X1 -> 1 for infinite mass
      (A = 1e6: X1 >= 0.999) and the closed-form maximum equals a brute-force maximum over the inflation (<= 1e-6)
  D1  STR-12 layered drift vs the single-layer limit case, equal: for >= 3 descents (single deployment, dual deployment, a
      timer deployment), a wind table of >= 5 levels all with the same speed and direction gives the same landing point and
      wind drift as the one-level table (<= 1e-9 relative), and the wind drift equals wind x descent time (<= 1e-9
      relative); with a sheared table of >= 5 levels the per-layer drifts add up to the total (<= 1e-9 relative) and differ
      from the single-layer answer (the layers are used)
  E1  STR-04 deployment events and dual/single deployment: apogee (+ delay), altitude (during descent), timer (after
      launch), accelerometer (integrated single-axis velocity reaches zero) and motor ejection (burnout + motor delay) each
      deploy when their definition says: time within 1e-6 s of the event for apogee, timer and ejection; altitude within
      1e-6 m of the set altitude; accelerometer within 0.05 s of apogee for a vertical flight, and on a tilted one its
      velocity estimate at apogee equals V - g x integral(1 - sin gamma) dt recomputed independently from the trajectory
      (<= 1e-6 m/s) with the deployment after apogee when that estimate is positive and before it when negative
      (corrected before any run: the first draft said "before apogee" for every tilted flight, but the sign depends on
      the drag against the gravity the sensor does not see along the path; ADR-014 decision 4); a dual-deployment flight has the drogue at apogee and the main at its altitude, a single one its chute
      at apogee; the deploy fields of an .ork file reach the events (deployevent, deployaltitude, deploydelay, per
      configuration)
  O1  STR-11 opening shock and STR-13: Knacke fill time tf = n D0 / v; zippering flag raised exactly when the main's
      deployment speed is above the limit; shock-cord energy sizing gives a minimum length that holds the cord's peak force
      under its rating / design factor; landing kinetic energy per separately descending part, the parts' masses adding up
      to the descending mass (<= 1e-9 relative)
  C1  STR-05 and STR-09: every charge is labelled "estimate — ground-test it"; shear pins both ways: with the count the
      sizing gives, the hold margin under the drag and coast loads and the separation margin at the ejection pressure are
      both >= their design factors; a joint that no pin count satisfies is flagged, never given a count
  L1  SET-09 every check reads its limit from settings: for every PLAN 8.8 / STR-08 check, changing its limit across the
      measured value changes the verdict, and changing it back restores it; the Rocket Designer's stability bar follows the
      same SET-09 limit; limits are written to the project only when set (an untouched project saves byte-identical); and,
      checked here in the code: no limit literal outside the defaults table (recovery/safety.py and the routes have no
      PLAN 8.8 number, design/live.py has no GUIDE table and its stability_status none, the page scripts compare against
      none)
  B1  old project files still open and save byte-identical with T14's registry (engine/tests/data/projects, the T11 .ork
      round trip, a T14 project whose limits were changed and reset)
  M1  carry-overs: rocketstudio.recovery.module and rocketstudio.flight.environment in core.modules.PROVIDERS, each with a
      pydantic input model; recovery depends on design, motor_library, aero and environment; the pipeline solves recovery
      for a project with a rocket and a motor; the .ork deploy fields are "used" in design/ork.py (T11 K1 keeps a status
      for every path)
  S1  stale propagation (UX-X1, SH-04): a design change, a motor change and an environment change each mark recovery Stale;
      a recovery change marks flight Stale; undoing each makes them Solved again
Page path, measured in the installed app on the laptop (source "webview2")
  P1  Structures & Recovery page switch < 150 ms (UX-PF1, PLAN 8.11): first visit and >= 3 later visits
  U1  page run (UX-SR3, UX-SR4, SET-09, STR-04, STR-05, STR-08): every ID has at least one assertion and none failed;
      the numbers on the page equal the solved result's; 0 console errors; >= 8 screenshots on disk (Dark and Light; the
      owner approves them)
  N1  0 network packets in the page run (PLAN 4.3, 11.0 rule 7): tools/offline_check.ps1 -Task T14 with tools/t14/
      tour_T14.ps1 (the shipped app solves recovery, opens both tabs and Settings > Safety checks): 0 app network events and
      0 DNS queries outside the named exceptions, loopback traffic seen (positive control), a default route up, the tour
      finished without errors
Code
  X1  no third-party branding in the page's UI strings (UI_SPEC 11 check 9) and no address off this computer in its code
      (PLAN 11.0 rule 7)
  T2  T14 unit tests (test_recovery_*.py, test_flight_environment*.py, test_api_recovery*.py, tools/t14/test_verify_T14.py):
      0 failed, 0 skipped
  H1  results current: results/T14/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T14: PASS" only if all pass.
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
OUT = ROOT / "results" / "T14"
CASES = ROOT / "validation" / "cases"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (T14 prompt, PLAN 8.8, 8.11, 8.12; never loosened, PLAN 11.0 rule 4)
WORKED_TOL = 0.005              # T14 prompt: hand-calc worked examples <= 0.5 %
WORKED_CASES = ("V-REC-01", "V-REC-02", "V-REC-03")
KNACKE_CONST_TOL = 0.0005       # 2.547 vs 8/pi (four printed figures)
X1_INFINITE_MIN = 0.999
X1_FORM_TOL = 1e-6
EQUAL_TOL = 1e-9                # D1 "equal": relative
DRIFT_CASES_MIN = 3
DRIFT_LEVELS_MIN = 5
EVENT_T_TOL = 1e-6              # s
EVENT_Z_TOL = 1e-6              # m
ACCEL_VERTICAL_TOL = 0.05       # s
EVENT_KINDS = ("apogee", "altitude", "launch", "accelerometer", "ejection")     # "launch" = timer after launch (ADR-014)
KE_SUM_TOL = 1e-9
PAGE_SWITCH_MS = 150.0          # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 3
SHOTS_MIN = 8
UX_IDS = ("UX-SR3", "UX-SR4", "SET-09", "STR-04", "STR-05", "STR-08")
CHARGE_LABEL = "estimate — ground-test it"
GUIDANCE_LABEL = "guidance — follow your club's safety code"
# every PLAN 8.8 check and the two STR-08 adds (max-Q, motor class vs flyer level), with the limit fields L1 moves
REQUIRED_LIMITS = {
    "stability": ("min_cal", "max_cal"), "rail_exit": ("min_m_s",), "thrust_weight": ("min",), "max_mach": ("warn_above", "ceiling"),
    "max_q": ("max_Pa",), "main_descent": ("min_m_s", "max_m_s"), "drogue_descent": ("min_m_s", "max_m_s"), "landing_ke": ("max_J",),
    "main_deploy_speed": ("max_m_s",), "altitude_ceiling": ("max_m",), "motor_class": ("max_class",),
}
PLAN_88_NUMBERS = (1.0, 3.0, 15.0, 5.0, 0.8, 4.5, 7.6, 30.0, 102.0, 40.0)
PROVIDERS_NEEDED = ("rocketstudio.recovery.module", "rocketstudio.flight.environment")
RECOVERY_DEPS = ("design", "motor_library", "aero", "environment")
ORK_DEPLOY_PATHS = ("deployevent", "deployaltitude", "deploydelay", "deploymentconfiguration")
SOURCE = "laptop"
UI_SOURCE = "webview2"
RUN_HINT = "laptop: tools\\run_T14.ps1 -Stage all"
PAGE_FILES = ("app/ui/shell/js/pages/structures*.js", "app/ui/shell/js/pages/safety*.js")
BRANDS = re.compile(r"\b(RPL|Engine Workbench|OpenRocket|ShockXRay|AltOS|Rocketmime|Fruity Chutes)\b")
OFFBOX = re.compile(r"""["'`]\s*(?:https?|wss?)://(?!127\.0\.0\.1|localhost)""", re.I)
PAGE_REF = re.compile(r"\b(?:pp?\.\s*\d|page\b|section\b|table\s+\d|example\b)", re.I)


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def need(d, what: str, source: str = SOURCE):
    if not d:
        return False, f"{what} not measured yet ({RUN_HINT})"
    if not counts(d, source):
        return False, f"{what} measured in {d.get('source')!r}, needs {source!r}"
    return True, ""


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


# ----------------------------------------------------------------------------- engine

def case_files(cases: Path = CASES) -> list[str]:
    """W1: every worked-example case has its case.yaml and a source.md that names a page."""
    probs = []
    for cid in WORKED_CASES:
        d = cases / cid
        try:
            case = json.loads((d / "case.yaml").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            probs.append(f"{cid}: case.yaml missing or not JSON")
            continue
        src = (d / "source.md").read_text(encoding="utf-8") if (d / "source.md").is_file() else ""
        if not src.strip():
            probs.append(f"{cid}: source.md missing")
        elif not PAGE_REF.search(src):
            probs.append(f"{cid}: source.md names no page")
        if not any(e.get("page") for e in case.get("examples") or []):
            probs.append(f"{cid}: no example names its page")
        if not any(e.get("check", "tolerance") == "tolerance" for e in case.get("examples") or []):
            probs.append(f"{cid}: no example compared at the tolerance")
    return probs


def w1(eng, cases: Path = CASES):
    probs = case_files(cases)
    ok, msg = need(eng, "engine.json")
    if not ok:
        return _fail(probs + [msg])
    w = eng.get("worked") or {}
    rows = [r for r in w.get("rows") or [] if isinstance(r, dict)]
    worst, n_tol, n_br = 0.0, 0, 0
    for cid in WORKED_CASES:
        mine = [r for r in rows if r.get("case") == cid]
        if not mine:
            probs.append(f"{cid}: not computed")
            continue
        if not any(r.get("check") == "tolerance" for r in mine):
            probs.append(f"{cid}: no row compared at {WORKED_TOL:.1%}")
        for r in mine:
            if r.get("check") == "tolerance":
                if not _le(r.get("rel_err"), WORKED_TOL):
                    probs.append(f"{cid} {r.get('example')} {r.get('quantity')}: {_num(r.get('rel_err')) * 100:+.3f} % (> {WORKED_TOL:.1%})")
                else:
                    worst = max(worst, abs(_num(r["rel_err"])))
                    n_tol += 1
            elif r.get("check") == "bracket":
                lo, hi, pr = _num(r.get("lo")), _num(r.get("hi")), _num(r.get("printed"))
                if not (math.isfinite(lo) and math.isfinite(hi) and lo <= pr <= hi):
                    probs.append(f"{cid} {r.get('example')}: printed {pr} outside our bracket [{lo}, {hi}]")
                else:
                    n_br += 1
            else:
                probs.append(f"{cid}: row with check {r.get('check')!r}")
    f = w.get("formula") or {}
    if not _le(f.get("knacke_constant_rel"), KNACKE_CONST_TOL):
        probs.append(f"Knacke 2.547 vs 8/pi {f.get('knacke_constant_rel')}")
    pf = w.get("pflanz") or {}
    if not _num(pf.get("x1_infinite")) >= X1_INFINITE_MIN:
        probs.append(f"Pflanz X1 at A = 1e6 is {pf.get('x1_infinite')} (>= {X1_INFINITE_MIN})")
    if not _le(pf.get("closed_form_vs_grid"), X1_FORM_TOL):
        probs.append(f"Pflanz closed form vs grid maximum {pf.get('closed_form_vs_grid')}")
    if probs:
        return _fail(probs)
    return True, (f"{n_tol} values at <= {WORKED_TOL:.1%} (worst {worst * 100:.3f} %), {n_br} printed to < 3 figures inside their "
                  f"bracket; 3 cases cited with pages; Knacke 8/pi, Pflanz infinite mass and closed form")


def d1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    cases = [c for c in (eng.get("drift") or {}).get("cases") or [] if isinstance(c, dict)]
    probs = []
    if len(cases) < DRIFT_CASES_MIN:
        probs.append(f"{len(cases)} descents (>= {DRIFT_CASES_MIN})")
    kinds = {c.get("deploy") for c in cases}
    for k in ("single", "dual"):
        if k not in kinds:
            probs.append(f"no {k}-deployment descent")
    worst = 0.0
    for c in cases:
        n = c.get("name")
        if _num(c.get("levels")) < DRIFT_LEVELS_MIN:
            probs.append(f"{n}: {c.get('levels')} wind levels (>= {DRIFT_LEVELS_MIN})")
        for k in ("uniform_vs_single_rel", "wind_drift_vs_WT_rel"):
            if not _le(c.get(k), EQUAL_TOL):
                probs.append(f"{n}: {k} {c.get(k)} (> {EQUAL_TOL:g})")
            else:
                worst = max(worst, abs(_num(c[k])))
        sh = c.get("sheared") or {}
        if not _le(sh.get("layers_sum_vs_total_rel"), EQUAL_TOL):
            probs.append(f"{n}: sheared layers add to {sh.get('layers_sum_vs_total_rel')} of the total")
        if _num(sh.get("levels")) < DRIFT_LEVELS_MIN:
            probs.append(f"{n}: sheared table of {sh.get('levels')} levels")
        if not _num(sh.get("differs_from_single_rel")) > 1e-6:
            probs.append(f"{n}: the sheared table gives the single-layer answer (layers not used)")
    if probs:
        return _fail(probs)
    return True, (f"{len(cases)} descents ({', '.join(sorted(k for k in kinds if k))}): uniform {DRIFT_LEVELS_MIN}+ levels = one level and "
                  f"drift = W x T, worst {worst:.1e}; sheared layers add up and differ from the single-layer answer")


def e1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    ev = eng.get("events") or {}
    rows = {r.get("event"): r for r in ev.get("rows") or [] if isinstance(r, dict)}
    probs = []
    for k in EVENT_KINDS:
        r = rows.get(k)
        if not r:
            probs.append(f"{k}: not measured")
            continue
        if k == "altitude":
            if not _le(r.get("err_m"), EVENT_Z_TOL):
                probs.append(f"altitude deploys {r.get('err_m')} m from the set altitude")
        elif k == "accelerometer":
            if not _le(r.get("vertical_err_s"), ACCEL_VERTICAL_TOL):
                probs.append(f"accelerometer, vertical flight: {r.get('vertical_err_s')} s from apogee")
            if not _le(r.get("tilted_v_est_err_m_s"), 1e-6):
                probs.append(f"accelerometer, tilted flight: estimate at apogee off by {r.get('tilted_v_est_err_m_s')} m/s")
            if r.get("tilted_side_consistent") is not True:
                probs.append("accelerometer, tilted flight: deploys on the wrong side of apogee for its estimate")
        elif not _le(r.get("err_s"), EVENT_T_TOL):
            probs.append(f"{k}: {r.get('err_s')} s from its definition")
    dual, single = ev.get("dual") or {}, ev.get("single") or {}
    if dual.get("drogue_at_apogee") is not True or dual.get("main_at_altitude") is not True:
        probs.append(f"dual deployment: {dual}")
    if single.get("chute_at_apogee") is not True:
        probs.append(f"single deployment: {single}")
    ork = ev.get("ork") or {}
    if ork.get("reaches_events") is not True or not _num(ork.get("devices")) > 0:
        probs.append(f".ork deploy fields to events: {ork}")
    if probs:
        return _fail(probs)
    return True, (f"{len(EVENT_KINDS)} event kinds on their definition; dual (drogue at apogee, main at altitude) and single; "
                  f".ork deploy fields reach {ork['devices']} devices")


def o1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    o = eng.get("opening") or {}
    probs = []
    if not _le(o.get("fill_time_rel"), 1e-12):
        probs.append(f"fill time vs n D0 / v {o.get('fill_time_rel')}")
    z = o.get("zipper") or {}
    if z.get("below") is not False or z.get("above") is not True:
        probs.append(f"zippering flag below/above the limit: {z}")
    c = o.get("cord") or {}
    if c.get("min_length_holds") is not True or c.get("shorter_fails") is not True:
        probs.append(f"shock cord sizing: {c}")
    ke = eng.get("ke") or {}
    if not _num(ke.get("parts")) >= 2:
        probs.append(f"landing energy for {ke.get('parts')} parts (>= 2)")
    if not _le(ke.get("mass_sum_rel"), KE_SUM_TOL):
        probs.append(f"parts' masses vs the descending mass {ke.get('mass_sum_rel')}")
    if probs:
        return _fail(probs)
    return True, (f"fill time, zippering flag on the limit, cord minimum length holds and a shorter one fails; landing energy for "
                  f"{ke['parts']} parts, masses add up")


def c1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    p = eng.get("pins") or {}
    probs = []
    if p.get("label") != CHARGE_LABEL:
        probs.append(f"charge label {p.get('label')!r}")
    rows = [r for r in p.get("joints") or [] if isinstance(r, dict)]
    if not rows:
        probs.append("no joint sized")
    for r in rows:
        if r.get("feasible"):
            if not (_num(r.get("hold_margin")) >= _num(r.get("hold_factor")) and _num(r.get("sep_margin")) >= _num(r.get("sep_factor"))):
                probs.append(f"{r.get('name')}: hold {r.get('hold_margin')} / {r.get('hold_factor')}, separation {r.get('sep_margin')} / {r.get('sep_factor')}")
    inf = p.get("infeasible") or {}
    if inf.get("flagged") is not True or inf.get("count") is not None:
        probs.append(f"a joint no pin count satisfies: {inf}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} joints: hold and separation margins >= their factors; an impossible joint flagged without a count; charges labelled"


def l1_static(root: Path = ROOT) -> list[str]:
    """L1, code part: no PLAN 8.8 number outside the defaults table (recovery/limits.py)."""
    probs = []
    eng = root / "engine" / "rocketstudio"
    files = [f for f in sorted((eng / "recovery").glob("*.py")) if f.name in ("safety.py",)] + [eng / "api" / "t14.py"]
    for f in files:
        if not f.is_file():
            probs.append(f"{f.relative_to(root).as_posix()} missing")
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool) \
                    and float(node.value) in PLAN_88_NUMBERS:
                probs.append(f"{f.relative_to(root).as_posix()}:{node.lineno} literal {node.value}")
    live = eng / "design" / "live.py"
    if live.is_file():
        tree = ast.parse(live.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "GUIDE" for t in node.targets) \
                    and isinstance(node.value, ast.Dict):
                probs.append(f"design/live.py:{node.lineno} GUIDE is a literal table")
            if isinstance(node, ast.FunctionDef) and node.name == "stability_status":
                for n in ast.walk(node):
                    if isinstance(n, ast.Constant) and isinstance(n.value, float) and n.value != 0.0:
                        probs.append(f"design/live.py:{n.lineno} stability_status literal {n.value}")
    js_cmp = re.compile(r"[<>]=?\s*(?:1\.0|3\.0|15|4\.5|7\.6|30|102|40|0\.8)\b(?!\s*[%)]?\s*\*)")
    js_txt = re.compile(r"\b(?:1\.0|3\.0) cal\b|zone\(\s*0\s*,\s*1\s*,|zone\(\s*1\s*,\s*3\s*,")
    for pat in PAGE_FILES + ("app/ui/shell/js/pages/designer.js", "app/ui/shell/js/pages/misc.js"):
        for f in sorted(root.glob(pat)):
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                s = line.strip()
                if s.startswith("//"):
                    continue
                if js_txt.search(line) or (("structures" in f.name or "safety" in f.name) and js_cmp.search(line)):
                    probs.append(f"{f.relative_to(root).as_posix()}:{i} limit literal")
    return probs


def l1(eng, root: Path = ROOT):
    probs = l1_static(root)
    ok, msg = need(eng, "engine.json")
    if not ok:
        return _fail(probs + [msg])
    lim = eng.get("limits") or {}
    checks = lim.get("checks") or {}
    n = 0
    for cid, fields in REQUIRED_LIMITS.items():
        c = checks.get(cid) or {}
        for fld in fields:
            r = c.get(fld) or {}
            if r.get("flipped") is not True or r.get("restored") is not True:
                probs.append(f"{cid}.{fld}: flipped {r.get('flipped')}, restored {r.get('restored')}")
            else:
                n += 1
    if lim.get("designer_follows") is not True:
        probs.append("the Rocket Designer's stability bar does not follow the SET-09 limit")
    if lim.get("stored_only_when_set") is not True:
        probs.append("limits written to the project when not set")
    if lim.get("guidance_label") != GUIDANCE_LABEL:
        probs.append(f"checks labelled {lim.get('guidance_label')!r}")
    if probs:
        return _fail(probs)
    return True, (f"{n} limit fields of {len(REQUIRED_LIMITS)} checks move their verdicts and restore them; Designer bar follows; "
                  f"stored only when set; no limit literal outside the defaults table")


def b1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    b = eng.get("byte_identity") or {}
    probs = []
    if not _num(b.get("files")) >= 5:
        probs.append(f"{b.get('files')} files round-tripped (>= 5)")
    if b.get("failed"):
        probs.append(f"not byte-identical: {b['failed'][:3]}")
    if b.get("identical") != b.get("files"):
        probs.append(f"{b.get('identical')} of {b.get('files')} identical")
    if b.get("limits_reset_identical") is not True:
        probs.append("a project whose limits were changed and reset is not byte-identical")
    if probs:
        return _fail(probs)
    return True, f"{b['files']} files save -> open -> save byte-identical, limits changed and reset included"


def m1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    c = eng.get("carry") or {}
    probs = []
    prov = c.get("providers") or {}
    for p in PROVIDERS_NEEDED:
        if not (prov.get(p) or {}).get("input_model_is_pydantic"):
            probs.append(f"{p}: not a provider with a pydantic input model")
    deps = set(c.get("recovery_deps") or [])
    if not set(RECOVERY_DEPS) <= deps:
        probs.append(f"recovery depends on {sorted(deps)} (needs {', '.join(RECOVERY_DEPS)})")
    if "recovery" not in (c.get("pipeline_solved") or []):
        probs.append(f"pipeline solved {c.get('pipeline_solved')}")
    ork = c.get("ork_paths") or {}
    for p in ORK_DEPLOY_PATHS:
        if (ork.get(p) or "") != "used":
            probs.append(f".ork {p}: {ork.get(p)!r} (used)")
    if probs:
        return _fail(probs)
    return True, (f"recovery and environment providers (pydantic); recovery reads {', '.join(RECOVERY_DEPS)}; pipeline solves it; "
                  f".ork deploy fields used")


def s1_stale(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    s = eng.get("stale") or {}
    probs = [f"{k}: {s.get(k)}" for k in ("design", "motor", "environment", "recovery_to_flight", "undo_restores") if s.get(k) is not True]
    if probs:
        return _fail(probs)
    return True, "design, motor and environment changes mark recovery Stale; a recovery change marks flight Stale; undo restores"


# ----------------------------------------------------------------------------- page path

def p1(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    ps = (ui.get("perf") or {}).get("page_switch") or {}
    first, rest = _num(ps.get("first_ms")), [_num(x) for x in ps.get("later_ms") or []]
    probs = []
    if not (math.isfinite(first) and first < PAGE_SWITCH_MS):
        probs.append(f"first visit {first:.1f} ms (< {PAGE_SWITCH_MS:g})")
    if len(rest) < LATER_VISITS_MIN:
        probs.append(f"{len(rest)} later visits measured (>= {LATER_VISITS_MIN})")
    elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in rest):
        probs.append(f"later visits worst {max(rest):.1f} ms (< {PAGE_SWITCH_MS:g})")
    if probs:
        return _fail(probs)
    return True, f"first visit {first:.1f} ms, later worst {max(rest):.1f} ms vs < {PAGE_SWITCH_MS:g} ms"


def u1(ui, out: Path = OUT):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    cov = ui.get("coverage") or {}
    probs = []
    for i in UX_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(not x.get("ok") for x in a):
            probs.append(f"{i}: " + "; ".join(str(x.get("name"))[:60] for x in a if not x.get("ok"))[:120])
    if ui.get("console_errors") != 0:
        probs.append(f"{ui.get('console_errors')} console errors")
    if (ui.get("numbers") or {}).get("equal") is not True:
        probs.append(f"page numbers vs the solved result: {(ui.get('numbers') or {}).get('mismatch')}")
    shots = [s for s in ui.get("screenshots") or [] if (out / "ui" / str(s.get("file"))).is_file()]
    if len(shots) < SHOTS_MIN:
        probs.append(f"{len(shots)} screenshots on disk (>= {SHOTS_MIN})")
    themes = {s.get("theme") for s in shots}
    if not {"dark", "light"} <= themes:
        probs.append(f"screenshot themes {sorted(t for t in themes if t)}")
    if probs:
        return _fail(probs)
    return True, (f"{len(UX_IDS)} IDs, {sum(len(cov[i]) for i in UX_IDS)} assertions, 0 failed; page numbers = solved result; "
                  f"0 console errors; {len(shots)} screenshots")


def n1(cap, tour):
    probs = []
    if not cap:
        return False, f"capture of the page run not made ({RUN_HINT})"
    if cap.get("task") != "T14" or cap.get("mode") != "app":
        probs.append(f"capture {cap.get('task')}/{cap.get('mode')}, not T14/app")
    if cap.get("etw_ok") is not True:
        probs.append("ETW capture did not run")
    ev, dns = int(_num(cap.get("app_events_not_excepted")) if math.isfinite(_num(cap.get("app_events_not_excepted"))) else -1), \
        int(_num(cap.get("app_dns_not_excepted")) if math.isfinite(_num(cap.get("app_dns_not_excepted"))) else -1)
    if ev != 0 or dns != 0:
        probs.append(f"{ev} app network events and {dns} DNS queries outside the named exceptions: "
                     + str([a.get("address") for a in cap.get("app_remote_addresses") or []][:3]))
    if not _num(cap.get("app_events_loopback")) > 0:
        probs.append("no loopback traffic seen (attribution unproven)")
    if not _num((cap.get("network") or {}).get("default_routes")) >= 1:
        probs.append("no default route during the capture (Wi-Fi off proves little)")
    t = (tour or {}).get("tour") or {}
    if "structures" not in (t.get("pages") or []):
        probs.append("the tour did not open Structures & Recovery")
    if t.get("recovery_status") != "solved":
        probs.append(f"recovery in the tour: {t.get('recovery_status')!r}")
    if t.get("errors"):
        probs.append(f"tour errors: {t['errors'][:2]}")
    if probs:
        return _fail(probs)
    return True, (f"0 app network events, 0 DNS queries outside the exceptions; {cap.get('app_events_loopback')} loopback events; "
                  f"recovery solved, both tabs and Settings > Safety checks in the run")


# ----------------------------------------------------------------------------- code

def page_files(root: Path = ROOT) -> list[Path]:
    return sorted({f for p in PAGE_FILES for f in root.glob(p) if f.is_file()})


def x1(root: Path = ROOT):
    files = page_files(root)
    if not files:
        return False, "no Structures & Recovery page files"
    probs = []
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            s = line.strip()
            if s.startswith("//") or s.startswith("*"):
                continue
            if BRANDS.search(line) and ".ork" not in line:
                probs.append(f"{f.relative_to(root).as_posix()}:{i} names a third-party product")
            if OFFBOX.search(line):
                probs.append(f"{f.relative_to(root).as_posix()}:{i} has an address off this computer")
    if probs:
        return _fail(probs)
    return True, f"{len(files)} files: no third-party branding in UI strings, no address off this computer"


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail


def t2():
    unit = ROOT / "engine/tests/unit"
    tests = sorted(str(p) for pat in ("test_recovery_*.py", "test_flight_environment*.py", "test_api_recovery*.py") for p in unit.glob(pat))
    if len(tests) < 4:
        return False, f"only {len(tests)} T14 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t14/test_verify_T14.py")], "t14")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T14 import code_hash
    if not m:
        return False, f"results/T14/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def main() -> int:
    eng, ui, m = load("engine.json"), load("ui/e2e.json"), load("metrics.json")
    cap, tour = load("logs/offline/offline_check_app.json"), load("logs/offline/tour_report.json")
    checks = [
        ("W1 worked examples (sizing, Knacke, ideal-gas charge) <= 0.5 %, cited", lambda: w1(eng)),
        ("D1 STR-12 layered drift = single-layer limit case", lambda: d1(eng)),
        ("E1 STR-04 deployment events, dual and single deployment, .ork fields", lambda: e1(eng)),
        ("O1 STR-11 opening, zippering, shock cord; STR-13 landing energy per part", lambda: o1(eng)),
        ("C1 STR-05 charge label; STR-09 shear pins both ways", lambda: c1(eng)),
        ("L1 SET-09 every check reads its limit from settings", lambda: l1(eng)),
        ("B1 old project files open and save byte-identical", lambda: b1(eng)),
        ("M1 carry-overs: providers, dependencies, pipeline, .ork", lambda: m1(eng)),
        ("S1 stale propagation design/motor/environment -> recovery -> flight", lambda: s1_stale(eng)),
        ("P1 page switch to Structures & Recovery < 150 ms", lambda: p1(ui)),
        ("U1 Structures & Recovery page (UX-SR3, SR4, SET-09, STR-04, 05, 08)", lambda: u1(ui)),
        ("N1 0 network packets in the page run", lambda: n1(cap, tour)),
        ("X1 no third-party branding, no off-box address in the page", x1),
        ("T2 T14 unit tests", t2),
        ("H1 results current", lambda: h1(m)),
    ]
    ok_all = True
    for label, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T14: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
