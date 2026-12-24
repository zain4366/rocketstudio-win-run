"""verify_T23a: Motor finder, recommended delay, flight logbook, go/no-go (PLAN 11 T23a "Checks first"; PLAN 8.7, 8.8; ADR-027).

Run with the engine venv's Python (tools/verify_T23a.ps1). Reads what tools/run_T23a.py measured (results/T23a/engine.json, library.json) and the
page run tools/t23a/e2e_T23a.cjs (results/T23a/ui.json); runs the repository checks and the unit tests itself.

Where the numbers may come from. The owner asked for the tests to run in the cloud or on GitHub Actions (PLAN v1.2.8), so the sources in
ENGINE_SOURCES and UI_SOURCES count here, and the last line names the one used. ThrustCurve.org's files may not be copied into a repository,
so F3 is measured where the app itself has them (results/T23a/library.json): from the installer's snapshot, or on a GitHub Windows machine from
the app's own Download button. Until that file exists F3 is OPEN, which is not a pass.

Every threshold below was written in the commit "T23a: checks", before any engine code (ADR-027). Never loosened (PLAN 11.0 rule 4).

Checks
  F1  finder (MOT-05): for >= FINDER_MOTORS_MIN motors in >= FINDER_ROCKETS_MIN rockets the listed apogee, rail-exit speed, greatest speed and
      Mach equal a full 6-DOF flight of the project with that motor within the 3-DOF's tolerance; thrust-to-weight equals the hand calculation
  F2  the list: exactly the motors that fit (diameter, length, masses known), clusters lit together; each filter and each order as counted
      independently
  F3  the ThrustCurve.org motors ranked offline: >= LIBRARY_MOTORS_MIN in the library, no connection tried
  D1  recommended delay (MOT-06): DELAY_CASES worked out by hand (rounded down, warning, plugged, adjustable); in a flight, burnout, apogee and lag
      as the flight's own events; the +- equals the Monte Carlo runs' standard deviation
  C1  drag calibration (FLT-23): the Cd of a synthetic log found within CD_TOL in >= CD_CASES_MIN cases, read back through the log importer;
      the flight with the correction reaches the measured apogee within CAL_APOGEE_TOL
  L1  logbook (FLT-23): the kept prediction does not change with the design; the overlay equals the comparison's own numbers; photos come back
      byte for byte; the project file reads back equal; every change is one undo step
  G1  go/no-go (FLT-24): the verdict and the deciding reason of GONOGO_CASES scripted weather cases
  G2  its quick landing ellipse against a Monte Carlo with the same settings: centre and size
  Z1  projects from before T23a: solved values, input hashes and saved bytes equal the code before T23a, bit for bit
  S1  finder time per motor
  A1  every route in API_FEATURES answered as it should
  P3  page run: every T23a ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests
  P4  page switch < PAGE_SWITCH_MS on every new tab, first and later visits
  P5  contrast as T18 in four themes on every new tab
  P6  keyboard: every control on the new tabs reachable by Tab
  K1  no network module in the new code; no address in the new page files
  Q2  PLAN rows frozen at T23a; no product name in results/T23a
  U1  T23a unit tests: 0 failed, 0 skipped
  H2  results current: the code hash in results/T23a/metrics.json equals the hash of the code now

Prints one line per check and "verify_T23a: PASS" only if all pass.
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
OUT = ROOT / "results" / "T23a"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

# ---- thresholds (written in "T23a: checks", before any engine code; ADR-027; never loosened, PLAN 11.0 rule 4)
FINDER_MOTORS_MIN = 20            # T23a prompt: on 20 motors
FINDER_ROCKETS_MIN = 3
TOL_3DOF = 0.05                   # PLAN 8.7: 3-DOF apogee vs RocketPy <= 5 %
FINDER_COMPARED = ("apogee_agl_m", "rail_exit_speed_m_s", "max_speed_m_s", "max_mach")
BY_HAND_TOL = 1e-9
FINDER_ORDERS = ("apogee_agl_m", "rail_exit_speed_m_s", "thrust_weight", "max_mach", "max_speed_m_s", "delay_s")
FINDER_FILTERS = ("class_min", "class_max", "certified", "cert_org", "availability", "same_diameter", "manufacturer", "checks_pass")
LIBRARY_MOTORS_MIN = 1000         # the ThrustCurve.org database holds more than this many motors with a curve
LIBRARY_SOURCES = ("laptop", "github-windows")
DELAY_CASES = {                   # by hand: apogee - burnout - lag, then the longest sold delay that is not longer
    "exact": 8.0, "round_down": 6.0, "nearest_is_later": 4.0, "all_longer": 6.0, "lag": 5.0, "adjustable_cti": 9.0, "adjustable_aerotech": 8.0, "plugged_only": None}
DELAY_WARN_S = 1.0                # PLAN 8.8
DELAY_WARNED = {"exact": False, "round_down": False, "nearest_is_later": False, "all_longer": True, "lag": False, "adjustable_cti": False,
                "adjustable_aerotech": False, "plugged_only": True}
DELAY_FLIGHTS_MIN = 3
CD_TOL = 0.01                     # T23a prompt: a known Cd from a synthetic log <= 1 %
CD_CASES_MIN = 5
CAL_APOGEE_TOL = 0.002
GONOGO_CASES = {                  # scripted weather -> (verdict, the row that decides)
    "calm_fresh": ("go", None), "surface_wind": ("no_go", "surface_wind"), "aloft_drift": ("no_go", "landing"), "old_weather": ("caution", "weather_age"),
    "low_ceiling": ("no_go", "ceiling"), "no_weather": ("caution", "weather")}
ELLIPSE_RUNS_MIN = 500
ELLIPSE_SIZE_TOL = 0.25           # the 3-sigma semi-axes against the Monte Carlo's
ELLIPSE_CENTRE_TOL = 0.5          # in standard deviations of the Monte Carlo's landing points
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
FINDER_S_PER_MOTOR = 0.25
API_FEATURES = ("finder_options", "finder_job", "finder_use_motor", "finder_cancel", "finder_csv", "delay", "delay_use", "logbook_add", "logbook_edit", "logbook_remove",
                "photo_add", "photo_get", "photo_bad_refused", "overlay", "calibrate_job", "calibration_apply", "calibration_clear", "field_day_job",
                "field_day_settings", "bad_request_refused", "undo_restores", "no_flight_refused")
PAGE_SWITCH_MS = 150.0            # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5               # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 120
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("motor-library/Finder", "logbook/Flights", "logbook/Predicted and measured", "logbook/Drag correction", "go-no-go")
T23A_IDS = ("UX-ML4", "UX-F9", "UX-FC1", "UX-LB1", "UX-LB2", "UX-LB3", "UX-GN1", "MOT-05", "MOT-06", "FLT-23", "FLT-24")
UI_FEATURES = ("finder_runs", "finder_cancel", "finder_sorts", "finder_filter_class", "finder_filter_certified", "finder_filter_availability", "finder_uses_motor",
               "finder_csv", "finder_empty_state", "delay_on_flight", "delay_used", "delay_on_card", "delay_monte_carlo", "log_flight_added", "log_flight_edited",
               "log_photo", "log_overlay", "log_removed_undo", "calibration_found", "calibration_applied", "calibration_cleared", "gonogo_go", "gonogo_no_go",
               "gonogo_caution", "gonogo_observed_wind", "gonogo_limits", "gonogo_map", "units", "results_stay_current")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx")
NEW_CODE = ("motors/finder.py", "flight/delay.py", "flight/logbook.py", "flight/calibrate.py", "flight/fieldday.py", "flight/case.py", "api/t23a.py")
NEW_JS = ("pages/motor_finder.js", "pages/logbook.js", "pages/gonogo.js", "pages/flight_delay.js")
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
UI_SOURCES = ("webview2", "chrome-cloud", "github-windows-webview2")
RUN_HINT = "tools/run_T23a.py all"
PLAN_ROWS = ("Motor finder (MOT-05)", "Drag calibration (FLT-23)", "Recommended ejection delay (MOT-06)", "Field-day go/no-go (FLT-24)")
UNIT_FILES_MIN = 6
OPEN = "open"


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    """x is a finite number with |x| <= tol (a missing number is not)."""
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def need(eng, part: str):
    if not eng:
        return None, f"results/T23a/engine.json not measured yet ({RUN_HINT})"
    if eng.get("source") not in ENGINE_SOURCES:
        return None, f"engine.json measured in {eng.get('source')!r}, not one of {', '.join(ENGINE_SOURCES)}"
    p = eng.get(part)
    if not p:
        return None, f"engine.json has no '{part}' ({RUN_HINT})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, f"results/T23a/ui.json not measured yet ({RUN_HINT})"
    if ui.get("source") not in UI_SOURCES:
        return None, f"ui.json from {ui.get('source')!r}, not one of {', '.join(UI_SOURCES)}"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


# ----------------------------------------------------------------------------- engine checks

def f1(eng):
    p, why = need(eng, "finder")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], {k: 0.0 for k in FINDER_COMPARED}
    if len({r.get("motor") for r in rows}) < FINDER_MOTORS_MIN:
        probs.append(f"{len({r.get('motor') for r in rows})} motors (>= {FINDER_MOTORS_MIN})")
    if len({r.get("rocket") for r in rows}) < FINDER_ROCKETS_MIN:
        probs.append(f"{len({r.get('rocket') for r in rows})} rockets (>= {FINDER_ROCKETS_MIN})")
    for r in rows:
        n = f"{r.get('motor')} in {r.get('rocket')}"
        if r.get("engine") != "6dof":
            probs.append(f"{n}: compared with {r.get('engine')!r}, not a 6-DOF flight")
        for k in FINDER_COMPARED:
            a, b = _num((r.get("listed") or {}).get(k)), _num((r.get("flown") or {}).get(k))
            e = abs(a / b - 1.0) if b else math.nan
            if not _le(e, TOL_3DOF):
                probs.append(f"{n}: {k} {a:.5g} listed, {b:.5g} flown (<= {TOL_3DOF * 100:g} %)")
            else:
                worst[k] = max(worst[k], e)
        if not _le(r.get("thrust_weight_rel"), BY_HAND_TOL):
            probs.append(f"{n}: thrust-to-weight off by {r.get('thrust_weight_rel')}")
    if probs:
        return _fail(probs)
    return True, (f"{len(rows)} flights of {len({r['motor'] for r in rows})} motors: worst " + ", ".join(f"{k.split('_')[0]}{' exit' if 'exit' in k else ''} {k.split('_')[1] if k.startswith('max') else ''}".strip()
                  + f" {worst[k] * 100:.2f} %" for k in FINDER_COMPARED) + f" (<= {TOL_3DOF * 100:g} %)")


def f2(eng):
    p, why = need(eng, "listing")
    if p is None:
        return False, why
    probs = []
    for r in p.get("fit") or []:
        for k in ("missing", "extra"):
            if r.get(k):
                probs.append(f"{r.get('rocket')}: {k} {r[k][:3]}")
        if not r.get("listed"):
            probs.append(f"{r.get('rocket')}: nothing listed")
        if not r.get("left_out"):
            probs.append(f"{r.get('rocket')}: no motor that does not fit was offered to the finder")
    if len(p.get("fit") or []) < FINDER_ROCKETS_MIN:
        probs.append(f"{len(p.get('fit') or [])} rockets listed for (>= {FINDER_ROCKETS_MIN})")
    c = p.get("cluster") or {}
    if not (_num(c.get("count")) >= 2 and _le(c.get("mass_rel"), BY_HAND_TOL) and _le(c.get("thrust_weight_rel"), BY_HAND_TOL)):
        probs.append(f"cluster: {c}")
    for k in FINDER_ORDERS:
        if (p.get("orders") or {}).get(k) is not True:
            probs.append(f"order by {k}: {(p.get('orders') or {}).get(k)}")
    for k in FINDER_FILTERS:
        r = (p.get("filters") or {}).get(k) or {}
        if not r.get("expected") or r.get("listed") != r.get("expected") or not _num(r.get("removed")) > 0:
            probs.append(f"filter {k}: {r}")
    if probs:
        return _fail(probs)
    return True, f"{len(p['fit'])} rockets: every fitting motor and no other; {len(FINDER_ORDERS)} orders, {len(FINDER_FILTERS)} filters; {c['count']} motors in a cluster"


def f3(lib):
    if lib is None:
        return OPEN, "needs the ThrustCurve.org motors: run_T23a.py library on a computer whose app has them (GitHub's Windows job, or the laptop)"
    probs = []
    if lib.get("source") not in LIBRARY_SOURCES:
        probs.append(f"measured in {lib.get('source')!r}, not one of {', '.join(LIBRARY_SOURCES)}")
    if lib.get("error"):
        probs.append(str(lib["error"])[:200])
    if not _num(lib.get("motors")) >= LIBRARY_MOTORS_MIN:
        probs.append(f"{lib.get('motors')} motors in the library (>= {LIBRARY_MOTORS_MIN})")
    if lib.get("connections_tried") != 0:
        probs.append(f"{lib.get('connections_tried')} connections tried")
    if lib.get("guard_catches") is not True:
        probs.append("a connection made on purpose was not noticed")
    rows = lib.get("rockets") or []
    if len(rows) < FINDER_ROCKETS_MIN:
        probs.append(f"{len(rows)} rockets (>= {FINDER_ROCKETS_MIN})")
    for r in rows:
        if not _num(r.get("ranked")) > 0 or r.get("ranked") != r.get("fitting"):
            probs.append(f"{r.get('rocket')}: {r.get('ranked')} of {r.get('fitting')} fitting motors ranked")
        if r.get("failed_unexplained"):
            probs.append(f"{r.get('rocket')}: {r['failed_unexplained'][:3]} have no numbers and no reason")
    if probs:
        return _fail(probs)
    return True, f"{lib['motors']} motors ({lib.get('origin')}): {', '.join(str(r['ranked']) for r in rows)} ranked for {len(rows)} rockets, no connection tried"


def d1(eng):
    p, why = need(eng, "delay")
    if p is None:
        return False, why
    probs, by = [], {r.get("case"): r for r in p.get("cases") or []}
    for c, want in DELAY_CASES.items():
        r = by.get(c)
        if not r:
            probs.append(f"{c}: not tried")
            continue
        if not (r.get("delay_s") == want if want is None else _le(_num(r.get("delay_s")) - want, BY_HAND_TOL)):
            probs.append(f"{c}: {r.get('delay_s')} s, by hand {want} s")
        if bool(r.get("warning")) is not DELAY_WARNED[c]:
            probs.append(f"{c}: warning {r.get('warning')!r}")
    fl = p.get("flights") or []
    if len(fl) < DELAY_FLIGHTS_MIN:
        probs.append(f"{len(fl)} flights (>= {DELAY_FLIGHTS_MIN})")
    for r in fl:
        if not _le(r.get("ideal_error_s"), BY_HAND_TOL):
            probs.append(f"{r.get('rocket')}: ideal delay off by {r.get('ideal_error_s')} s")
    mc = p.get("monte_carlo") or {}
    if not (_num(mc.get("runs")) >= 30 and _num(mc.get("sd_s")) > 0 and _le(mc.get("sd_rel_error"), BY_HAND_TOL)):
        probs.append(f"Monte Carlo +-: {mc}")
    if probs:
        return _fail(probs)
    return True, f"{len(DELAY_CASES)} cases as worked out by hand; {len(fl)} flights; +- {mc['sd_s']:.2f} s from {mc['runs']} runs"


def c1(eng):
    p, why = need(eng, "calibration")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    if len(rows) < CD_CASES_MIN:
        probs.append(f"{len(rows)} cases (>= {CD_CASES_MIN})")
    if not (min([_num(r.get("true_factor")) for r in rows] or [1]) < 1 < max([_num(r.get("true_factor")) for r in rows] or [1])):
        probs.append("more and less drag than predicted are not both tried")
    for r in rows:
        e = abs(_num(r.get("found_factor")) / _num(r.get("true_factor")) - 1.0)
        if not _le(e, CD_TOL):
            probs.append(f"{r.get('id')}: {r.get('found_factor')} for {r.get('true_factor')} (<= {CD_TOL * 100:g} %)")
        else:
            worst = max(worst, e)
        if not _le(r.get("apogee_after_rel"), CAL_APOGEE_TOL):
            probs.append(f"{r.get('id')}: the corrected flight misses the measured apogee by {r.get('apogee_after_rel')} (<= {CAL_APOGEE_TOL})")
        if r.get("through_importer") is not True:
            probs.append(f"{r.get('id')}: the log was not read from a file")
    im = p.get("impossible") or {}
    if im.get("refused") is not True or not im.get("message"):
        probs.append("an apogee no drag explains was not refused with a reason")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} logs: the drag found within {worst * 100:.2f} % (<= {CD_TOL * 100:g} %); an impossible apogee refused"


def l1(eng):
    p, why = need(eng, "logbook")
    if p is None:
        return False, why
    probs = [f"{k}: {p.get(k)}" for k in ("prediction_kept", "overlay_equal", "photo_equal", "file_equal", "one_undo_each", "log_removed_named") if p.get(k) is not True]
    if not _le(p.get("difference_error_m"), BY_HAND_TOL):
        probs.append(f"apogee difference off by {p.get('difference_error_m')} m")
    if probs:
        return _fail(probs)
    return True, "prediction kept, overlay as the comparison, photos and file equal, one undo step each"


def g1(eng):
    p, why = need(eng, "gonogo")
    if p is None:
        return False, why
    by, probs = {r.get("case"): r for r in p.get("rows") or []}, []
    for c, (verdict, reason) in GONOGO_CASES.items():
        r = by.get(c)
        if not r:
            probs.append(f"{c}: not tried")
            continue
        if r.get("verdict") != verdict:
            probs.append(f"{c}: {r.get('verdict')} (want {verdict}): {str(r.get('reasons'))[:120]}")
        if reason is None and r.get("reasons"):
            probs.append(f"{c}: reasons {r.get('reasons')}")
        if reason is not None and reason not in (r.get("reasons") or []):
            probs.append(f"{c}: {reason} is not among the reasons {r.get('reasons')}")
        if not r.get("guidance"):
            probs.append(f"{c}: not marked as guidance")
    if p.get("connections_tried") != 0:
        probs.append(f"{p.get('connections_tried')} connections tried")
    if probs:
        return _fail(probs)
    return True, f"{len(GONOGO_CASES)} weather cases: " + ", ".join(f"{c} {v.replace('_', '-')}" for c, (v, _) in GONOGO_CASES.items())


def g2(eng):
    p, why = need(eng, "ellipse")
    if p is None:
        return False, why
    rows, probs, ws, wc = p.get("rows") or [], [], 0.0, 0.0
    if len(rows) < 2:
        probs.append(f"{len(rows)} rockets (>= 2)")
    for r in rows:
        if not _num(r.get("runs")) >= ELLIPSE_RUNS_MIN:
            probs.append(f"{r.get('rocket')}: {r.get('runs')} runs (>= {ELLIPSE_RUNS_MIN})")
        for k in ("major_rel", "minor_rel"):
            if not _le(r.get(k), ELLIPSE_SIZE_TOL):
                probs.append(f"{r.get('rocket')}: {k} {r.get(k)} (<= {ELLIPSE_SIZE_TOL})")
            else:
                ws = max(ws, abs(_num(r[k])))
        if not _le(r.get("centre_sigma"), ELLIPSE_CENTRE_TOL):
            probs.append(f"{r.get('rocket')}: centre {r.get('centre_sigma')} standard deviations off (<= {ELLIPSE_CENTRE_TOL})")
        else:
            wc = max(wc, _num(r["centre_sigma"]))
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} rockets: axes within {ws * 100:.0f} % (<= {ELLIPSE_SIZE_TOL * 100:g} %), centre within {wc:.2f} standard deviations"


def z1(eng):
    p, why = need(eng, "unchanged")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append("the commit compared with is not recorded")
    for c in EXAMPLES:
        for k in ("input_hash", "file", "flight_3dof"):
            r = next((x for x in rows if x.get("case") == c and x.get("what") == k), None)
            if not r or not r.get("before") or r.get("before") != r.get("now"):
                probs.append(f"{c} {k}: {'differs' if r else 'not compared'}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} digests equal {p['before_commit'][:7]}"


def s1(eng):
    p, why = need(eng, "speed")
    if p is None:
        return False, why
    v, n = _num(p.get("seconds_per_motor")), _num(p.get("motors"))
    ok = v > 0 and v <= FINDER_S_PER_MOTOR and n >= FINDER_MOTORS_MIN
    return ok, f"{v * 1000:.0f} ms per motor over {p.get('motors')} motors (<= {FINDER_S_PER_MOTOR * 1000:g} ms)"


def a1(eng):
    p, why = need(eng, "api")
    if p is None:
        return False, why
    probs = [f"{f}: {p.get(f)}" for f in API_FEATURES if p.get(f) is not True]
    if probs:
        return _fail(probs)
    return True, f"{len(API_FEATURES)} features answered"


# ----------------------------------------------------------------------------- page checks

def p3(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, cov, feat = [], u.get("ids") or {}, u.get("features") or {}
    for i in T23A_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    probs += [f"feature {f}: {feat.get(f)}" for f in UI_FEATURES if feat.get(f) is not True]
    for k in ("console_errors", "external_requests"):
        if u.get(k) != 0:
            probs.append(f"{u.get(k)} {k.replace('_', ' ')}")
    if probs:
        return _fail(probs)
    return True, f"{len(T23A_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


def p4(ui):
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


def p5(ui):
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
    return True, f"{len(THEMES)} themes on every new tab: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}"


def p6(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    k, probs = u.get("keyboard") or {}, []
    for key in NEW_TABS:
        r = (k.get("tabs") or {}).get(key)
        if not r:
            probs.append(f"{key}: not walked")
        elif not (_num(r.get("focusable")) > 0 and r.get("reached") == r.get("focusable")):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab ({str(r.get('missed'))[:120]})")
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} tabs: every control reached by Tab"


# ----------------------------------------------------------------------------- repository checks

def k1(root: Path = ROOT):
    probs, pkg, js = [], root / "engine" / "rocketstudio", root / "app" / "ui" / "shell" / "js"
    for rel in NEW_CODE:
        f = pkg / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else [])
            probs += [f"{rel} imports {nm}" for nm in names if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES)]
    for rel in NEW_JS:
        f = js / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        for m in re.findall(r"https?://[^\s\"'`)]+", f.read_text(encoding="utf-8")):
            if not m.startswith("http://www.w3.org/"):                     # an XML namespace is a name, not an address
                probs.append(f"{rel} names {m}")
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_CODE)} engine files import no network module; {len(NEW_JS)} page files name no address"


def q2(root: Path = ROOT):
    probs = []
    plan = (root / "PLAN.md").read_text(encoding="utf-8")
    for row in PLAN_ROWS:
        line = next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), "")
        if "frozen at T23a" not in line:
            probs.append(f"PLAN row '{row}' is not frozen at T23a")
    if not list((root / "docs" / "adr").glob("ADR-027*.md")):
        probs.append("ADR-027 missing")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T23a"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    if probs:
        return _fail(probs)
    return True, f"{len(PLAN_ROWS)} PLAN rows frozen at T23a; ADR-027 present"


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t23a_*.py"))
    if len(tests) < UNIT_FILES_MIN:
        return False, f"only {len(tests)} T23a test files (>= {UNIT_FILES_MIN})"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t23a" / "test_verify_T23a.py")],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t23a.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h2(m):
    from run_T23a import code_hash
    if not m:
        return False, f"results/T23a/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, ui, lib, m):
    return [
        ("F1 finder as full flights (MOT-05)", lambda: f1(eng)),
        ("F2 finder lists, orders and filters (MOT-05)", lambda: f2(eng)),
        ("F3 ThrustCurve.org motors ranked offline (MOT-05)", lambda: f3(lib)),
        ("D1 recommended delay (MOT-06)", lambda: d1(eng)),
        ("C1 drag calibration (FLT-23)", lambda: c1(eng)),
        ("L1 logbook (FLT-23)", lambda: l1(eng)),
        ("G1 go/no-go on scripted weather (FLT-24)", lambda: g1(eng)),
        ("G2 quick landing ellipse (FLT-24)", lambda: g2(eng)),
        ("Z1 projects as before T23a, bit for bit", lambda: z1(eng)),
        ("S1 finder time", lambda: s1(eng)),
        ("A1 API", lambda: a1(eng)),
        ("P3 page run: T23a IDs and features, 0 console errors", lambda: p3(ui)),
        ("P4 page switch < 150 ms on every new tab", lambda: p4(ui)),
        ("P5 contrast in four themes", lambda: p5(ui)),
        ("P6 keyboard reachable", lambda: p6(ui)),
        ("K1 nothing reaches out", k1),
        ("Q2 frozen rows, ADR-027", q2),
        ("U1 T23a unit tests", u1),
        ("H2 results current", lambda: h2(m)),
    ]


def verdict(rows: list[tuple[str, object, str]], eng, ui) -> tuple[str, int]:
    """The last line and the exit code: 1 as soon as one check failed; an open check is counted, never called a pass."""
    failed, waiting = [r[0] for r in rows if r[1] is not True and r[1] is not OPEN], [r[0].split()[0] for r in rows if r[1] is OPEN]
    where = f" (engine: {(eng or {}).get('source')}, page: {(ui or {}).get('source')})"
    if failed:
        return f"verify_T23a: FAIL ({len(failed)} failed)", 1
    if waiting:
        return f"verify_T23a: PASS, {len(waiting)} checks open: {', '.join(waiting)}{where}", 0
    return f"verify_T23a: PASS{where}", 0


def main() -> int:
    eng, ui, m = load("engine.json"), load("ui.json"), load("metrics.json")
    rows = []
    for label, fn in checks(eng, ui, load("library.json"), m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        rows.append((label, ok, msg))
        print(f"[{'PASS' if ok is True else 'OPEN' if ok is OPEN else 'FAIL'}] {label}: {msg}", flush=True)
    text, code = verdict(rows, eng, ui)
    print(text)
    return code


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
