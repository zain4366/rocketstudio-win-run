"""verify_T15: Flight module (PLAN 11.0 rule 4; T15 "Checks first"; FLT-01, FLT-02, FLT-03, FLT-04, FLT-06, FLT-09, FLT-10,
FLT-11, FLT-15, FLT-17, FLT-18, SET-04, UX-F1..F4, UX-F8, UX-MP1; PLAN 4.3, 4.6, 8.7, 8.8, 8.11, 8.12).

Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Run with the engine venv's Python (tools/verify_T15.ps1). Reads what tools/run_T15.py measured (results/T15: engine.json from
source "laptop", ui/e2e.json from the installed app, source "webview2", and the offline capture of the page run) and runs the
code checks and unit tests itself. Cloud dry runs carry other source names and never count. Thresholds are PLAN 8.7's and the
T15 prompt's, written here before any T15 flight code, and never loosened (PLAN 11.0 rule 4).

Engine (source "laptop"; the same code runs in the cloud as a dry run)
  R1  Calisto (V-FLT-21) and Bella Lui (V-FLT-01) rebuilt in our model (design components, a motor configuration, the
      environment module, the flight inputs) and flown through our pipeline and adapter: apogee and max speed each within
      0.5 % of RocketPy's own result for the same rocket (the T3 case flown by RocketPy 1.13.0 through the case adapter,
      which reproduces RocketPy's own notebooks within 0.015 %; PLAN 8.7 "wrapper fidelity"); both rockets present
  R2  Bella Lui (rebuilt, our pipeline) vs the measured apogee 458.97 m: reported, within 2 % (PLAN 8.7 reference)
  M1  our static margin (rocketstudio.aero, launch, Mach 0, alpha 0) vs RocketPy's own static_margin(0) of the rocket our
      adapter built from the same design: within 0.1 cal on every project the engine stage flies (>= 3)
  A1  the adapter gives RocketPy our model: total mass at t = 0 equals our launch mass (<= 1e-9 relative), CG within
      1e-6 m, pitch inertia I11 within 1e-6 relative; the drag RocketPy flies equals our power-off and power-on tables at
      every Mach of the table (<= 1e-9); the wind RocketPy flies equals our wind table at every level (<= 1e-9 m/s); each
      parachute's CdS equals the recovery module's drag area (<= 1e-9 relative); every rocket checked (>= 3)
  B1  ballistic impact point (no parachute) of the RocketPy 6-DOF flight vs our 3-DOF: the distance between the two impact
      points within 5 % of the 6-DOF impact distance from the pad, for the rebuilt Calisto and Bella Lui (both present)
  E1  FLT-06 parachute triggers: apogee, timer (after launch) and motor ejection deploy within one sampling period
      (1 / sampling rate) + 1e-6 s of their event time (+ lag); an altitude trigger deploys within (descent speed / sampling
      rate + 0.01 m) of its altitude; the accelerometer trigger within 0.05 s + one sampling period of apogee on a vertical
      flight; sensor noise: the same seed gives a bit-identical flight, noise on changes the deployment, noise 0 equals no
      noise exactly
  F1  FLT-17 failure modes on a dual-deployment rocket: no parachute, drogue only, main at apogee, motor failure at t and
      early deployment each give a finite impact point and impact speed, in the 6-DOF and in our 3-DOF footprint; the
      ballistic impact speed is above the drogue-only one, which is above the nominal; main at apogee lands later than
      nominal; motor failure reaches a lower apogee than nominal; the early deployment happens at the set time (one
      sampling period); on a single-deployment rocket drogue only says why it does not apply
  C1  FLT-18 ceiling: the verdict is "warn" exactly when the apogee is above the ceiling, for the site's ceiling and for the
      Settings > Safety checks limit; moving the ceiling across the apogee flips the verdict with no new solve; the Monte
      Carlo 3-sigma apogee says "n/a until Monte Carlo" (T16)
  W1  FLT-15 flight warnings: each kind (above Mach limit, deployment under thrust, high angle of attack, recovery at high
      speed, low rail-exit speed, low stability margin, above the ceiling) is raised in the case built for it, with a time
      inside the flight and a plot marker; a benign flight raises none of the kinds it does not earn
  V1  FLT-10 plot variables: >= 6 categories, every variable with a category, unit and a series as long as the time; the
      presets (UX-F4: altitude/velocity/acceleration, stability, aero, forces, motor, recovery) name only existing
      variables; expressions: values equal numpy's for the same formula (<= 1e-12 relative), units inferred right for
      every listed expression, a syntax error gives its position, unsafe expressions refused (>= 5)
  E2  FLT-02 / FLT-03 / SET-04 environment: a custom CSV atmosphere is reproduced at its rows (<= 1e-9 relative) and RocketPy's
      environment built from it equals ours at sampled heights (pressure, temperature, density <= 1e-6 relative; wind <= 1e-9
      m/s); the launch date reaches RocketPy; a new project's environment takes the SET-04 launch-site defaults; the ISA path
      is unchanged (T14's layered-drift cases give the same numbers bit for bit)
  S1  stale propagation (UX-X1, SH-04): a motor change marks flight Stale (also design, environment and recovery changes;
      a flight input change marks flight and Monte Carlo Stale); undoing each makes them Solved again
  P1  flight is in core.modules.PROVIDERS with a pydantic input model; it depends on design, motor_library, aero, environment
      and recovery; the pipeline solves flight for a project with a rocket and a motor
  B2  old project files open and save byte-identical with T15's registry (engine/tests/data/projects, a T15 project whose
      flight inputs were changed and reset)
  N1  0 network connection attempts (NetworkGuard) over every RocketPy flight the engine stage runs (>= 10 flights)
Page path, measured in the installed app on the laptop (source "webview2")
  P2  Flight page switch < 150 ms (UX-PF1, PLAN 8.11): first visit and >= 3 later visits
  G1  plot builder: a 10,000-point plot redraws at >= 30 frames per second (PLAN 8.11)
  U1  page run (UX-F1, UX-F2, UX-F3, UX-F4, UX-F8, UX-MP1, FLT-09, FLT-10, FLT-11, FLT-15, FLT-17, FLT-18, SET-04): every ID has
      at least one assertion and none failed; the numbers on the page equal the solved result's; 0 console errors; >= 10
      screenshots on disk (Dark and Light; the owner approves them)
  N2  0 network packets in the page run (PLAN 4.3, 11.0 rule 7): tools/offline_check.ps1 -Task T15 with tools/t15/
      tour_T15.ps1 (the shipped app solves flight with RocketPy and opens every Flight tab): 0 app network events and 0 DNS
      queries outside the named exceptions, loopback traffic seen, a default route up, the tour finished without errors
Code
  X1  no third-party branding in the page's UI strings (UI_SPEC 11 check 9) and no address off this computer in its code
      (PLAN 11.0 rule 7)
  T2  T15 unit tests (test_flight_*.py, test_api_flight*.py, tools/t15/test_verify_T15.py): 0 failed, 0 skipped (RocketPy is
      installed on the laptop, so no test may skip)
  H1  results current: results/T15/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T15: PASS" only if all pass.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from measured_on import counts  # noqa: E402

OUT = ROOT / "results" / "T15"

# ---- thresholds (T15 prompt, PLAN 8.7, 8.8, 8.11, 8.12; never loosened, PLAN 11.0 rule 4)
REBUILT_TOL = 0.005             # PLAN 8.7 wrapper fidelity: apogee <= 0.5 %, max speed <= 0.5 %
REBUILT_CASES = ("V-FLT-21", "V-FLT-01")      # Calisto, Bella Lui
MEASURED_CASE = "V-FLT-01"
MEASURED_APOGEE_M = 458.97      # PLAN 8.7: Bella Lui measured (RocketPy publication)
MEASURED_TOL = 0.02             # PLAN 8.7: <= 2 %
MARGIN_TOL = 0.1                # PLAN 8.7: static margin ours vs RocketPy <= 0.1 cal
MARGIN_PROJECTS_MIN = 3
ADAPTER_MASS_REL = 1e-9
ADAPTER_CG_M = 1e-6
ADAPTER_I11_REL = 1e-6
ADAPTER_DRAG_ABS = 1e-9
ADAPTER_WIND_ABS = 1e-9
ADAPTER_CDS_REL = 1e-9
ADAPTER_ROCKETS_MIN = 3
BALLISTIC_TOL = 0.05            # T15 prompt: ballistic impact vs our 3-DOF <= 5 %
EVENT_EXTRA_S = 1e-6
ALTITUDE_EXTRA_M = 0.01
ACCEL_VERTICAL_S = 0.05         # as T14 E1
EVENT_KINDS = ("apogee", "altitude", "launch", "ejection", "accelerometer")
FAILURE_MODES = ("no_parachute", "drogue_only", "main_at_apogee", "motor_failure", "early_deployment")
WARNING_KINDS = ("mach", "deploy_under_thrust", "high_alpha", "recovery_speed", "rail_exit", "stability", "ceiling")
CATEGORIES_MIN = 6
PRESETS = ("altitude", "stability", "aero", "forces", "motor", "recovery")
EXPR_TOL = 1e-12
UNSAFE_MIN = 5
CSV_TOL = 1e-9
ENV_THERMO_REL = 1e-6
ENV_WIND_ABS = 1e-9
FLIGHT_DEPS = ("design", "motor_library", "aero", "environment", "recovery")
FLIGHTS_MIN = 10
PAGE_SWITCH_MS = 150.0          # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 3
PLOT_FPS_MIN = 30.0             # PLAN 8.11: 10k-point plots >= 30 fps
PLOT_POINTS_MIN = 10000
SHOTS_MIN = 10
UX_IDS = ("UX-F1", "UX-F2", "UX-F3", "UX-F4", "UX-F8", "UX-MP1", "FLT-09", "FLT-10", "FLT-11", "FLT-15", "FLT-17", "FLT-18", "SET-04")
ROCKETPY_VERSION = "1.14.0"          # the pin of engine/requirements.txt; 1.13.0 until T32a (ADR-037)
SOURCE = "laptop"
UI_SOURCE = "webview2"
RUN_HINT = "laptop: tools\\run_T15.ps1 -Stage all"
PAGE_FILES = ("app/ui/shell/js/pages/flight*.js",)
BRANDS = re.compile(r"\b(RPL|Engine Workbench|OpenRocket|RocketPy|ShockXRay|AltOS|Google Earth|OpenStreetMap|Mapbox)\b")
OFFBOX = re.compile(r"""["'`]\s*(?:https?|wss?)://(?!127\.0\.0\.1|localhost)""", re.I)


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


def _fin(x) -> bool:
    return math.isfinite(_num(x))


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _rel(a, b) -> float:
    a, b = _num(a), _num(b)
    if not (math.isfinite(a) and math.isfinite(b)) or b == 0:
        return math.nan
    return abs(a - b) / abs(b)


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def _eng(eng, part: str):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return None, msg
    err = (eng.get("errors") or {}).get(part)
    if err:
        return None, f"{part} crashed in the engine stage: {err}"
    d = eng.get(part)
    if not d:
        return None, f"engine.json has no {part!r}"
    return d, ""


# ----------------------------------------------------------------------------- engine

def r1(eng):
    d, msg = _eng(eng, "rebuilt")
    if d is None:
        return False, msg
    rows = {r.get("case"): r for r in d.get("rows") or []}
    probs, worst = [], 0.0
    if d.get("rocketpy_version") != ROCKETPY_VERSION:
        probs.append(f"RocketPy {d.get('rocketpy_version')!r}, pinned {ROCKETPY_VERSION}")
    for cid in REBUILT_CASES:
        r = rows.get(cid)
        if not r:
            probs.append(f"{cid} not rebuilt")
            continue
        ours, own = r.get("ours") or {}, r.get("rocketpy_own") or {}
        for q in ("apogee_agl_m", "max_speed_m_s"):
            e = _rel(ours.get(q), own.get(q))
            if not (math.isfinite(e) and e <= REBUILT_TOL):
                probs.append(f"{cid} {q}: ours {ours.get(q)} vs RocketPy's own {own.get(q)} ({e * 100:.3f} % vs 0.5 %)")
            elif math.isfinite(e):
                worst = max(worst, e)
    if probs:
        return _fail(probs)
    return True, f"{len(REBUILT_CASES)} rockets rebuilt, worst {worst * 100:.3f} % (apogee and max speed) vs 0.5 %"


def r2(eng):
    d, msg = _eng(eng, "rebuilt")
    if d is None:
        return False, msg
    m = d.get("measured") or {}
    if m.get("case") != MEASURED_CASE or _num(m.get("measured_m")) != MEASURED_APOGEE_M:
        return False, f"measured reference {m.get('case')}/{m.get('measured_m')} (needs {MEASURED_CASE} {MEASURED_APOGEE_M} m)"
    e = _rel(m.get("ours_m"), MEASURED_APOGEE_M)
    if not (math.isfinite(e) and e <= MEASURED_TOL):
        return False, f"Bella Lui ours {m.get('ours_m')} m vs measured {MEASURED_APOGEE_M} m ({e * 100:.2f} % vs 2 %)"
    sgn = (_num(m.get("ours_m")) - MEASURED_APOGEE_M) / MEASURED_APOGEE_M
    return True, f"Bella Lui {_num(m.get('ours_m')):.2f} m vs measured {MEASURED_APOGEE_M} m: {sgn * 100:+.2f} % (reference 2 %)"


def m1(eng):
    d, msg = _eng(eng, "margin")
    if d is None:
        return False, msg
    rows = d.get("rows") or []
    probs, worst = [], 0.0
    if len(rows) < MARGIN_PROJECTS_MIN:
        probs.append(f"{len(rows)} projects compared (>= {MARGIN_PROJECTS_MIN})")
    for r in rows:
        diff = _num(r.get("ours_cal")) - _num(r.get("rocketpy_cal"))
        if not (math.isfinite(diff) and abs(diff) <= MARGIN_TOL):
            probs.append(f"{r.get('name')}: ours {r.get('ours_cal')} vs RocketPy {r.get('rocketpy_cal')} cal")
        elif math.isfinite(diff):
            worst = max(worst, abs(diff))
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} projects, worst {worst:.3f} cal vs 0.1"


def a1(eng):
    d, msg = _eng(eng, "adapter")
    if d is None:
        return False, msg
    rows = d.get("rows") or []
    probs = []
    if len(rows) < ADAPTER_ROCKETS_MIN:
        probs.append(f"{len(rows)} rockets checked (>= {ADAPTER_ROCKETS_MIN})")
    lims = (("mass_rel", ADAPTER_MASS_REL), ("cg_diff_m", ADAPTER_CG_M), ("i11_rel", ADAPTER_I11_REL),
            ("drag_max_abs", ADAPTER_DRAG_ABS), ("wind_max_abs", ADAPTER_WIND_ABS), ("cds_max_rel", ADAPTER_CDS_REL))
    for r in rows:
        for k, tol in lims:
            if not _le(r.get(k), tol):
                probs.append(f"{r.get('name')}: {k} {r.get(k)} (<= {tol:g})")
        if r.get("drag_points", 0) < 2:
            probs.append(f"{r.get('name')}: {r.get('drag_points')} drag points compared")
    if probs:
        return _fail(probs)
    w = {k: max(abs(_num(r.get(k))) for r in rows) for k, _ in lims}
    return True, (f"{len(rows)} rockets: mass {w['mass_rel']:.1e}, CG {w['cg_diff_m']:.1e} m, I11 {w['i11_rel']:.1e}, drag "
                  f"{w['drag_max_abs']:.1e}, wind {w['wind_max_abs']:.1e} m/s, CdS {w['cds_max_rel']:.1e}")


def b1(eng):
    d, msg = _eng(eng, "ballistic")
    if d is None:
        return False, msg
    rows = {r.get("case"): r for r in d.get("rows") or []}
    probs, out = [], []
    for cid in REBUILT_CASES:
        r = rows.get(cid)
        if not r:
            probs.append(f"{cid}: no ballistic comparison")
            continue
        p6, p3 = r.get("impact_6dof_m") or [], r.get("impact_3dof_m") or []
        if len(p6) != 2 or len(p3) != 2 or not all(_fin(x) for x in p6 + p3):
            probs.append(f"{cid}: impact points {p6} / {p3}")
            continue
        rng = math.hypot(_num(p6[0]), _num(p6[1]))
        err = math.hypot(_num(p3[0]) - _num(p6[0]), _num(p3[1]) - _num(p6[1]))
        if not rng > 0:
            probs.append(f"{cid}: 6-DOF impact at the pad")
            continue
        e = err / rng
        out.append(f"{cid} {e * 100:.1f} %")
        if e > BALLISTIC_TOL:
            probs.append(f"{cid}: impact points {err:.0f} m apart = {e * 100:.1f} % of the {rng:.0f} m 6-DOF impact distance (5 %)")
    if probs:
        return _fail(probs)
    return True, "ballistic impact 3-DOF vs 6-DOF: " + ", ".join(out) + " of the impact distance vs 5 %"


def e1(eng):
    d, msg = _eng(eng, "events")
    if d is None:
        return False, msg
    rows = {r.get("event"): r for r in d.get("rows") or []}
    probs = []
    for k in EVENT_KINDS:
        r = rows.get(k)
        if not r:
            probs.append(f"{k}: not flown")
            continue
        per = 1.0 / _num(r.get("sampling_rate_hz")) if _num(r.get("sampling_rate_hz")) > 0 else math.nan
        if k == "altitude":
            tol = abs(_num(r.get("descent_speed_m_s"))) * per + ALTITUDE_EXTRA_M
            dz = abs(_num(r.get("deploy_altitude_agl_m")) - _num(r.get("set_altitude_agl_m")))
            if not (math.isfinite(dz) and math.isfinite(tol) and dz <= tol):
                probs.append(f"altitude: deployed at {r.get('deploy_altitude_agl_m')} m for {r.get('set_altitude_agl_m')} m (tol {tol:.3f} m)")
            continue
        tol = (ACCEL_VERTICAL_S if k == "accelerometer" else 0.0) + per + EVENT_EXTRA_S
        dt = abs(_num(r.get("trigger_t_s")) - _num(r.get("expected_t_s")))
        if not (math.isfinite(dt) and math.isfinite(tol) and dt <= tol):
            probs.append(f"{k}: triggered at {r.get('trigger_t_s')} s, expected {r.get('expected_t_s')} s (tol {tol:.4f} s)")
        lag = _num(r.get("lag_s"))
        if not _le(_num(r.get("inflated_t_s")) - _num(r.get("trigger_t_s")) - lag, 1e-6):
            probs.append(f"{k}: inflation {r.get('inflated_t_s')} s is not trigger + lag {lag}")
    n = d.get("noise") or {}
    if n.get("same_seed_identical") is not True:
        probs.append("noise: the same seed did not give a bit-identical flight")
    if n.get("noise_changes_deployment") is not True:
        probs.append("noise: switching it on did not change the deployment (not used)")
    if n.get("zero_noise_equals_none") is not True:
        probs.append("noise: noise 0 differs from no noise")
    if probs:
        return _fail(probs)
    return True, (f"{len(EVENT_KINDS)} triggers within one sampling period of their events (altitude within the descent per sample); "
                  "noise reproducible by seed, used, and 0 = none")


def f1(eng):
    d, msg = _eng(eng, "failure")
    if d is None:
        return False, msg
    modes = {m.get("id"): m for m in d.get("modes") or []}
    probs = []
    for mid in FAILURE_MODES:
        m = modes.get(mid)
        if not m:
            probs.append(f"{mid}: not flown")
            continue
        for eng_ in ("6dof", "3dof"):
            r = m.get(eng_) or {}
            if not (len(r.get("impact_m") or []) == 2 and all(_fin(x) for x in r["impact_m"]) and _num(r.get("impact_speed_m_s")) > 0):
                probs.append(f"{mid} {eng_}: impact {r.get('impact_m')}, speed {r.get('impact_speed_m_s')}")
    nom = d.get("nominal") or {}
    try:
        v = {k: _num((modes[k].get("6dof") or {}).get("impact_speed_m_s")) for k in ("no_parachute", "drogue_only")}
        if not (v["no_parachute"] > v["drogue_only"] > _num(nom.get("impact_speed_m_s"))):
            probs.append(f"impact speeds ballistic {v['no_parachute']}, drogue only {v['drogue_only']}, nominal {nom.get('impact_speed_m_s')} "
                         "not in falling order")
        if not _num((modes["main_at_apogee"].get("6dof") or {}).get("landing_t_s")) > _num(nom.get("landing_t_s")):
            probs.append("main at apogee does not land later than nominal")
        if not _num((modes["motor_failure"].get("6dof") or {}).get("apogee_agl_m")) < _num(nom.get("apogee_agl_m")):
            probs.append("motor failure does not reach a lower apogee")
        ed = modes["early_deployment"].get("6dof") or {}
        per = 1.0 / _num(ed.get("sampling_rate_hz")) if _num(ed.get("sampling_rate_hz")) > 0 else math.nan
        if not (abs(_num(ed.get("deploy_t_s")) - _num(ed.get("set_t_s"))) <= per + EVENT_EXTRA_S):
            probs.append(f"early deployment at {ed.get('deploy_t_s')} s for {ed.get('set_t_s')} s")
    except KeyError:
        pass
    single = d.get("single_deployment") or {}
    if not (single.get("drogue_only_applies") is False and single.get("why")):
        probs.append("single-deployment rocket: drogue only does not say why it does not apply")
    if probs:
        return _fail(probs)
    return True, (f"{len(FAILURE_MODES)} modes with impact points and speeds in the 6-DOF and the 3-DOF; speeds ballistic > drogue only > "
                  "nominal; main at apogee lands later; motor failure lower; early deployment on time; n/a explained")


def c1(eng):
    d, msg = _eng(eng, "ceiling")
    if d is None:
        return False, msg
    rows = d.get("rows") or []
    probs = []
    srcs = {r.get("source") for r in rows}
    if not {"site", "limit"} <= srcs:
        probs.append(f"ceiling sources tried {sorted(s for s in srcs if s)} (site and limit)")
    for r in rows:
        want = "warn" if _num(r.get("apogee_m")) > _num(r.get("ceiling_m")) else "pass"
        if r.get("verdict") != want:
            probs.append(f"{r.get('source')} ceiling {r.get('ceiling_m')} m, apogee {r.get('apogee_m')} m: {r.get('verdict')} (wants {want})")
    if not any(r.get("verdict") == "warn" for r in rows) or not any(r.get("verdict") == "pass" for r in rows):
        probs.append("the ceiling was not moved across the apogee both ways")
    if d.get("resolved") is not False:
        probs.append("moving the ceiling needed a new solve")
    if not str(d.get("mc_3sigma") or "").lower().startswith("n/a"):
        probs.append(f"Monte Carlo 3-sigma: {d.get('mc_3sigma')!r} (n/a until T16)")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} ceilings (site and limit) across the apogee: warn exactly above; no solve; 3-sigma n/a until T16"


def w1(eng):
    d, msg = _eng(eng, "warnings")
    if d is None:
        return False, msg
    kinds = d.get("kinds") or {}
    probs = []
    for k in WARNING_KINDS:
        r = kinds.get(k) or {}
        if r.get("raised") is not True:
            probs.append(f"{k}: not raised in its case")
            continue
        t, tf = _num(r.get("t_s")), _num(r.get("flight_time_s"))
        if not (math.isfinite(t) and math.isfinite(tf) and 0.0 <= t <= tf):
            probs.append(f"{k}: time {r.get('t_s')} outside the flight (0..{r.get('flight_time_s')})")
        if r.get("on_plot") is not True:
            probs.append(f"{k}: no plot marker")
    extra = d.get("benign_unearned") or []
    if extra:
        probs.append(f"benign flight raised {extra}")
    if "benign_unearned" not in d:
        probs.append("no benign flight checked")
    if probs:
        return _fail(probs)
    return True, f"{len(WARNING_KINDS)} warning kinds raised with times and plot markers; the benign flight raised none unearned"


def v1(eng):
    d, msg = _eng(eng, "variables")
    if d is None:
        return False, msg
    probs = []
    cats = d.get("categories") or []
    if len(cats) < CATEGORIES_MIN:
        probs.append(f"{len(cats)} categories (>= {CATEGORIES_MIN})")
    if d.get("all_have_unit_and_category") is not True:
        probs.append(f"variables without unit or category: {d.get('missing')}")
    if d.get("series_lengths_ok") is not True:
        probs.append("a series is not as long as the time")
    pres = d.get("presets") or {}
    for p in PRESETS:
        if p not in pres:
            probs.append(f"preset {p} missing")
        elif pres[p].get("unknown"):
            probs.append(f"preset {p} names unknown variables {pres[p]['unknown']}")
    ex = d.get("expressions") or []
    if not ex:
        probs.append("no expressions evaluated")
    for e in ex:
        if not _le(e.get("max_rel"), EXPR_TOL):
            probs.append(f"{e.get('expr')}: values differ from numpy by {e.get('max_rel')}")
        if e.get("unit") != e.get("expected_unit"):
            probs.append(f"{e.get('expr')}: unit {e.get('unit')!r}, expected {e.get('expected_unit')!r}")
    se = d.get("syntax_error") or {}
    if not (isinstance(se.get("position"), int) and se.get("message")):
        probs.append(f"syntax error report {se}")
    un = d.get("unsafe") or []
    if len(un) < UNSAFE_MIN or not all(u.get("refused") for u in un):
        probs.append(f"unsafe expressions: {sum(1 for u in un if u.get('refused'))} of {len(un)} refused (>= {UNSAFE_MIN})")
    if probs:
        return _fail(probs)
    return True, (f"{len(cats)} categories, {d.get('count')} variables, {len(PRESETS)} presets; {len(ex)} expressions equal numpy with "
                  f"units; syntax position; {len(un)} unsafe refused")


def e2(eng):
    d, msg = _eng(eng, "environment")
    if d is None:
        return False, msg
    probs = []
    if not _le(d.get("csv_rows_max_rel"), CSV_TOL):
        probs.append(f"custom CSV rows reproduced to {d.get('csv_rows_max_rel')} (<= {CSV_TOL:g})")
    for k in ("p_max_rel", "T_max_rel", "rho_max_rel"):
        if not _le(d.get(k), ENV_THERMO_REL):
            probs.append(f"RocketPy vs ours {k} {d.get(k)} (<= {ENV_THERMO_REL:g})")
    if not _le(d.get("wind_max_abs"), ENV_WIND_ABS):
        probs.append(f"RocketPy vs ours wind {d.get('wind_max_abs')} m/s (<= {ENV_WIND_ABS:g})")
    if not _num(d.get("heights_compared")) >= 10:
        probs.append(f"{d.get('heights_compared')} heights compared (>= 10)")
    if d.get("date_reaches_rocketpy") is not True:
        probs.append("the launch date does not reach RocketPy")
    if d.get("set04_defaults_applied") is not True:
        probs.append("a new project's environment does not take the SET-04 launch-site defaults")
    if d.get("isa_unchanged") is not True:
        probs.append("the ISA / wind-table path changed (T14 layered-drift cases differ)")
    if probs:
        return _fail(probs)
    return True, (f"custom CSV rows {_num(d.get('csv_rows_max_rel')):.1e}; RocketPy = ours at {d.get('heights_compared')} heights; "
                  "date reaches RocketPy; SET-04 defaults; ISA path bit-identical")


def s1(eng):
    d, msg = _eng(eng, "stale")
    if d is None:
        return False, msg
    probs = [f"{k}: {d.get(k)}" for k in ("motor", "design", "environment", "recovery", "flight_to_mc", "undo_restores") if d.get(k) is not True]
    if probs:
        return _fail(probs)
    return True, "motor, design, environment and recovery changes mark flight Stale; a flight change marks Monte Carlo Stale; undo restores"


def p1(eng):
    d, msg = _eng(eng, "carry")
    if d is None:
        return False, msg
    probs = []
    if not d.get("flight_input_model_is_pydantic"):
        probs.append("flight is not a provider with a pydantic input model")
    deps = set(d.get("flight_deps") or [])
    if not set(FLIGHT_DEPS) <= deps:
        probs.append(f"flight depends on {sorted(deps)} (needs {', '.join(FLIGHT_DEPS)})")
    if "flight" not in (d.get("pipeline_solved") or []):
        probs.append(f"pipeline solved {d.get('pipeline_solved')}")
    if probs:
        return _fail(probs)
    return True, f"flight provider (pydantic), depends on {', '.join(FLIGHT_DEPS)}; pipeline solves it"


def b2(eng):
    d, msg = _eng(eng, "byte_identity")
    if d is None:
        return False, msg
    probs = []
    if not _num(d.get("files")) >= 5:
        probs.append(f"{d.get('files')} files round-tripped (>= 5)")
    if d.get("failed"):
        probs.append(f"not byte-identical: {d['failed'][:3]}")
    if d.get("identical") != d.get("files"):
        probs.append(f"{d.get('identical')} of {d.get('files')} identical")
    if d.get("flight_reset_identical") is not True:
        probs.append("a project whose flight inputs were changed and reset is not byte-identical")
    if probs:
        return _fail(probs)
    return True, f"{d['files']} files save -> open -> save byte-identical, flight inputs changed and reset included"


def n1(eng):
    d, msg = _eng(eng, "network")
    if d is None:
        return False, msg
    n, a = _num(d.get("flights")), _num(d.get("attempts"))
    if not n >= FLIGHTS_MIN:
        return False, f"{d.get('flights')} RocketPy flights under the guard (>= {FLIGHTS_MIN})"
    if a != 0:
        return False, f"{d.get('attempts')} connection attempts: {d.get('examples')}"
    return True, f"{int(n)} RocketPy flights, 0 connection attempts"


# ----------------------------------------------------------------------------- page path

def p2(ui):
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


def g1(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    p = (ui.get("perf") or {}).get("plot") or {}
    fps, pts = _num(p.get("fps")), _num(p.get("points"))
    if not pts >= PLOT_POINTS_MIN:
        return False, f"{p.get('points')} points plotted (>= {PLOT_POINTS_MIN})"
    if not (math.isfinite(fps) and fps >= PLOT_FPS_MIN):
        return False, f"{fps:.1f} fps with {int(pts)} points (>= {PLOT_FPS_MIN:g})"
    return True, f"{fps:.0f} fps redrawing {int(pts)} points vs >= {PLOT_FPS_MIN:g}"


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


def n2(cap, tour):
    probs = []
    if not cap:
        return False, f"capture of the page run not made ({RUN_HINT})"
    if cap.get("task") != "T15" or cap.get("mode") != "app":
        probs.append(f"capture {cap.get('task')}/{cap.get('mode')}, not T15/app")
    if cap.get("etw_ok") is not True:
        probs.append("ETW capture did not run")
    ev = _num(cap.get("app_events_not_excepted"))
    dns = _num(cap.get("app_dns_not_excepted"))
    if ev != 0 or dns != 0:
        probs.append(f"{cap.get('app_events_not_excepted')} app network events and {cap.get('app_dns_not_excepted')} DNS queries outside "
                     "the named exceptions: " + str([a.get("address") for a in cap.get("app_remote_addresses") or []][:3]))
    if not _num(cap.get("app_events_loopback")) > 0:
        probs.append("no loopback traffic seen (attribution unproven)")
    if not _num((cap.get("network") or {}).get("default_routes")) >= 1:
        probs.append("no default route during the capture (Wi-Fi off proves little)")
    t = (tour or {}).get("tour") or {}
    if "flight" not in (t.get("pages") or []):
        probs.append("the tour did not open the Flight page")
    if t.get("flight_status") != "solved":
        probs.append(f"flight in the tour: {t.get('flight_status')!r}")
    if t.get("errors"):
        probs.append(f"tour errors: {t['errors'][:2]}")
    if probs:
        return _fail(probs)
    return True, (f"0 app network events, 0 DNS queries outside the exceptions; {cap.get('app_events_loopback')} loopback events; "
                  "flight solved with RocketPy, every Flight tab in the run")


# ----------------------------------------------------------------------------- code

def page_files(root: Path = ROOT) -> list[Path]:
    return sorted({f for p in PAGE_FILES for f in root.glob(p) if f.is_file()})


def x1(root: Path = ROOT):
    files = page_files(root)
    if not files:
        return False, "no Flight page files"
    probs = []
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            s = line.strip()
            if s.startswith("//") or s.startswith("*"):
                continue
            if BRANDS.search(line):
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
    tests = sorted(str(p) for pat in ("test_flight_*.py", "test_api_flight*.py") for p in unit.glob(pat))
    if len(tests) < 5:
        return False, f"only {len(tests)} T15 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t15/test_verify_T15.py")], "t15")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T15 import code_hash
    if not m:
        return False, f"results/T15/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def checks(eng, ui, cap, tour, m):
    return [
        ("R1 Calisto and Bella Lui rebuilt: apogee and max speed <= 0.5 % vs RocketPy's own", lambda: r1(eng)),
        ("R2 Bella Lui vs measured 458.97 m (reference <= 2 %)", lambda: r2(eng)),
        ("M1 static margin ours vs RocketPy <= 0.1 cal", lambda: m1(eng)),
        ("A1 adapter gives RocketPy our mass, CG, inertia, drag, wind and parachutes", lambda: a1(eng)),
        ("B1 ballistic impact point 6-DOF vs our 3-DOF <= 5 %", lambda: b1(eng)),
        ("E1 FLT-06 triggers (apogee, altitude, timer, ejection, accelerometer) and sensor noise", lambda: e1(eng)),
        ("F1 FLT-17 failure modes with impact points", lambda: f1(eng)),
        ("C1 FLT-18 ceiling check", lambda: c1(eng)),
        ("W1 FLT-15 flight warnings with times on the plots", lambda: w1(eng)),
        ("V1 FLT-10 variables, presets and expressions", lambda: v1(eng)),
        ("E2 FLT-02/03, SET-04 environment: custom CSV, date, site defaults, ISA unchanged", lambda: e2(eng)),
        ("S1 stale propagation: motor change -> flight Stale", lambda: s1(eng)),
        ("P1 flight provider, dependencies, pipeline", lambda: p1(eng)),
        ("B2 old project files open and save byte-identical", lambda: b2(eng)),
        ("N1 0 network attempts during RocketPy flights", lambda: n1(eng)),
        ("P2 page switch to Flight < 150 ms", lambda: p2(ui)),
        ("G1 10k-point plot >= 30 fps", lambda: g1(ui)),
        ("U1 Flight page (UX-F1..F4, F8, MP1, FLT-09/10/11/15/17/18, SET-04)", lambda: u1(ui)),
        ("N2 0 network packets in the page run", lambda: n2(cap, tour)),
        ("X1 no third-party branding, no off-box address in the page", x1),
        ("T2 T15 unit tests", t2),
        ("H1 results current", lambda: h1(m)),
    ]


def main() -> int:
    eng, ui, m = load("engine.json"), load("ui/e2e.json"), load("metrics.json")
    cap, tour = load("logs/offline/offline_check_app.json"), load("logs/offline/tour_report.json")
    ok_all = True
    for label, fn in checks(eng, ui, cap, tour, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T15: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
