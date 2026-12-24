"""verify_T21a: A propellant per grain segment and the core Mach alert (PLAN 11 T21a "Checks first"; PLAN 8.4, 8.8; ADR-026).

Run with the engine venv's Python (tools/verify_T21a.ps1). Reads what tools/run_T21a.py measured (results/T21a/engine.json, openmotor.json) and the
page run tools/t21a/e2e_T21a.cjs (results/T21a/ui.json); runs the repository checks and the unit tests itself.

Igniter sizing (SOL-16) was left out of this task by the owner ("leave the part which you think is blocking and make other ones"). It has no check
here, and Q2 makes sure that PLAN says so instead of calling it built.

Every threshold below was written in the commit "T21a: checks", before any engine code (ADR-026). Never loosened (PLAN 11.0 rule 4).

Checks
  S1  one propellant in every segment (SOL-14): >= SAME_MOTORS_MIN motors. Entered segment by segment the result is the single-propellant result bit for
      bit; solved by the per-segment solver with every segment kept apart, every curve and every number is within SAME_TOL
  S2  two or more propellants: BATES stacks against the segment-sum solution worked out outside the engine: greatest pressure, vacuum impulse, burn
      time and each segment's burnout within STACK_TOL
  S3  the segments' shares add up to the motor (SUM_TOL); each segment's burnt mass and the nozzle's outflow against the propellant (MASS_TOL)
  S4  web steps doubled: the impulse of a mixed motor moves by less than CONVERGENCE_TOL
  M1  core Mach (SOL-15): every segment of >= MACH_MOTORS_MIN motors at every instant against the isentropic area-Mach relation solved here
      (MACH_TOL); the published pairs of the cited guideline to their printed digits
  M2  the guidance alert: MACH_CASES give their level, segment and time; the limits are cited, editable, can be switched off, and stale no result
  D1  what reads a motor reads a mixed one: motor files, nozzle, Monte Carlo, report, drawings, calibration, loss build-up
  O1  the openMotor cross-check of T8 and T21 on this code (development only, never shipped)
  V1  the golden cases V-SOL-14 and V-SOL-15 pass
  Z1  motors and projects from before T21a: solved values, input hashes and saved bytes equal the code before T21a, bit for bit
  P1  time of one mixed solve
  A1  every route in API_FEATURES answered as it should
  P3  page run: every T21a ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests
  P4  page switch < PAGE_SWITCH_MS on every Solid Motor tab, first and later visits
  P5  contrast as T18 in four themes on those tabs
  P6  keyboard: every control on those tabs reachable by Tab
  K1  no network module in the new code; no address in the new page files
  Q2  PLAN rows frozen at T21a; SOL-16 recorded as not built; no product name in results/T21a
  U1  T21a unit tests: 0 failed, 0 skipped
  H2  results current: the code hash in results/T21a/metrics.json equals the hash of the code now

Prints one line per check and "verify_T21a: PASS" only if all pass.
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
OUT = ROOT / "results" / "T21a"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

# ---- thresholds (written in "T21a: checks", before any engine code; ADR-026; never loosened, PLAN 11.0 rule 4)
SAME_TOL = 1e-9                   # PLAN 8.4 SOL-14
SAME_MOTORS_MIN = 8
SAME_KINDS = ("transients", "classic", "hot_cold", "throat_erosion", "map_grain", "end_burner", "ric")
STACK_TOL = 0.005                 # PLAN 8.4 SOL-14
STACK_CASES = ("equal_exponent", "different_exponents", "different_gas", "three_propellants", "pressure_ranges")
STACK_COMPARED = ("pc_max_Pa", "total_impulse_vac_Ns", "burn_time_s", "burnout_s")
SUM_TOL = 1e-9
MASS_TOL = 0.005
CONVERGENCE_TOL = 0.0025          # PLAN 8.4: 500 web steps, total impulse change < 0.25 %
MIXED_MOTORS_MIN = 4
MACH_TOL = 0.001                  # PLAN 8.4 SOL-15
MACH_MOTORS_MIN = 6
MACH_POINTS_MIN = 200
PUBLISHED_MACH = ((0.50, 1.2, 1.36), (0.70, 1.2, 1.10))          # core Mach, gamma, port-to-throat area ratio as printed (Rogers, 2005)
MACH_LIMITS = {"warn_above": 0.50, "strong_above": 0.70}
MACH_CASES = {"wide_core": "none", "narrow_core": "caution", "very_narrow_core": "strong", "aft_segment_narrow": "caution"}
MACH_SOURCE = "Rogers"
DOWNSTREAM = ("eng_file", "rse_file", "csv_file", "nozzle_page", "monte_carlo_nominal", "monte_carlo_draws", "report", "drawings", "calibration_keeps_segments", "loss_build_up",
              "sizing_drops_segments", "ric_import_replaces", "section_names_propellant", "burnback_times")
OPENMOTOR_TOL = {"pc_max": 0.03, "it": 0.02, "burn_time": 0.03}   # PLAN 8.4 (frozen at G1)
OPENMOTOR_FILES = ("bates_knsb.ric", "finocyl_apcp.ric", "moon_apcp.ric", "bates_knsb_erosion.ric", "finocyl_apcp_erosion.ric")
GOLDEN_CASES = ("V-SOL-14", "V-SOL-15")
BEFORE_MOTORS_MIN = 12
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
MIXED_SOLVE_S = 5.0               # default settings, hot and cold runs, 4 segments of 2 propellants, no thermochemistry program
API_FEATURES = ("mixed_solves", "unknown_propellant_refused", "duplicate_name_refused", "unused_propellant_allowed", "review_shares", "review_kn_pc_by_segment", "port_flow",
                "alert_levels", "alert_follows_limit", "limit_change_keeps_result", "limit_bad_refused", "limit_reset", "old_result_named", "burnback_by_propellant", "undo_restores",
                "old_project_bytes")
PAGE_SWITCH_MS = 150.0            # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5               # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 120
THEMES = ("dark", "light", "hc-dark", "hc-light")
TABS = ("solid/Define", "solid/Review", "solid/Burnback", "solid/Port flow")
T21A_IDS = ("UX-SM7", "UX-SM8", "UX-SM9", "SOL-14", "SOL-15", "SET-09")
UI_FEATURES = ("propellant_added", "propellant_edited", "propellant_in_use_not_removable", "propellant_removed", "segment_propellant_chosen", "mixed_solved", "shares_table",
               "kn_by_segment", "pressure_by_segment", "burnback_by_propellant", "port_flow_mach", "port_flow_area_ratio", "port_flow_mass_flux", "alert_none", "alert_caution",
               "alert_strong", "alert_on_review", "limit_link", "limit_edited_follows", "old_result_named", "undo", "units", "single_motor_unchanged")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx")
NEW_CODE = ("solid/stack.py", "solid/bore.py")
NEW_JS = ("pages/solid_propellants.js", "pages/solid_portflow.js")
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
OPENMOTOR_SOURCES = ("laptop-openmotor", "cloud-openmotor", "github-windows-openmotor")
UI_SOURCES = ("webview2", "chrome-cloud", "github-windows-webview2")
RUN_HINT = "tools/run_T21a.py all"
PLAN_ROWS = ("Propellant per segment (SOL-14)", "Core Mach alert (SOL-15)")
UNIT_FILES_MIN = 4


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


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def need(eng, part: str, sources=ENGINE_SOURCES, name="engine.json"):
    if not eng:
        return None, f"results/T21a/{name} not measured yet ({RUN_HINT})"
    if eng.get("source") not in sources:
        return None, f"{name} measured in {eng.get('source')!r}, not one of {', '.join(sources)}"
    p = eng.get(part)
    if not p:
        return None, f"{name} has no '{part}' ({RUN_HINT})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, f"results/T21a/ui.json not measured yet ({RUN_HINT})"
    if ui.get("source") not in UI_SOURCES:
        return None, f"ui.json from {ui.get('source')!r}, not one of {', '.join(UI_SOURCES)}"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


def area_ratio(mach: float, g: float) -> float:
    """A/A* of the isentropic area-Mach relation, written out here on its own."""
    return (1.0 / mach) * (2.0 / (g + 1.0) * (1.0 + (g - 1.0) / 2.0 * mach * mach)) ** ((g + 1.0) / (2.0 * (g - 1.0)))


def subsonic_mach(ratio: float, g: float) -> float:
    """The subsonic Mach number of an area ratio >= 1, by bisection."""
    lo, hi = 1e-12, 1.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if area_ratio(mid, g) > ratio else (lo, mid)
    return 0.5 * (lo + hi)


# ----------------------------------------------------------------------------- engine checks

def s1(eng):
    p, why = need(eng, "same")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    if len(rows) < SAME_MOTORS_MIN:
        probs.append(f"{len(rows)} motors (>= {SAME_MOTORS_MIN})")
    for k in set(SAME_KINDS) - {k for r in rows for k in r.get("kinds") or []}:
        probs.append(f"no motor of the kind {k}")
    for r in rows:
        n = r.get("motor")
        if r.get("entered_per_segment_identical") is not True:
            probs.append(f"{n}: entered per segment it differs from the single-propellant result ({r.get('differs')})")
        if not _num(r.get("groups")) >= 1 or (_num(r.get("segments")) > 1 and r.get("groups") != r.get("segments")):
            probs.append(f"{n}: {r.get('groups')} of {r.get('segments')} segments kept apart")
        if not _num(r.get("compared")) >= 40:
            probs.append(f"{n}: only {r.get('compared')} curves and numbers compared")
        if not _le(r.get("worst_rel"), SAME_TOL):
            probs.append(f"{n}: {r.get('worst_what')} off by {r.get('worst_rel')} (<= {SAME_TOL:g})")
        else:
            worst = max(worst, abs(_num(r.get("worst_rel"))))
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} motors: bit for bit when entered per segment; segments solved apart, worst {worst:.1e} (<= {SAME_TOL:g})"


def s2(eng):
    p, why = need(eng, "stack")
    if p is None:
        return False, why
    rows, probs, worst = {r.get("case"): r for r in p.get("rows") or []}, [], {k: 0.0 for k in STACK_COMPARED}
    for c in STACK_CASES:
        r = rows.get(c)
        if not r:
            probs.append(f"{c}: not compared")
            continue
        if not _num(r.get("propellants")) >= 2:
            probs.append(f"{c}: {r.get('propellants')} propellants")
        for k in STACK_COMPARED:
            v = (r.get("rel") or {}).get(k)
            if not _le(v, STACK_TOL):
                probs.append(f"{c}: {k} off by {v} (<= {STACK_TOL:g})")
            else:
                worst[k] = max(worst[k], abs(_num(v)))
    if probs:
        return _fail(probs)
    return True, f"{len(STACK_CASES)} stacks against the segment-sum solution: worst " + ", ".join(f"{k.rsplit('_', 1)[0]} {v * 100:.3f} %" for k, v in worst.items()) + f" (<= {STACK_TOL * 100:g} %)"


def s3(eng):
    p, why = need(eng, "balance")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if len(rows) < MIXED_MOTORS_MIN:
        probs.append(f"{len(rows)} mixed motors (>= {MIXED_MOTORS_MIN})")
    for r in rows:
        for k, tol in (("impulse_shares_rel", SUM_TOL), ("mass_shares_rel", SUM_TOL), ("kn_shares_rel", SUM_TOL), ("segment_mass_worst_rel", MASS_TOL), ("outflow_rel", MASS_TOL)):
            if not _le(r.get(k), tol):
                probs.append(f"{r.get('motor')}: {k} {r.get(k)} (<= {tol:g})")
    if probs:
        return _fail(probs)
    return True, (f"{len(rows)} mixed motors: shares add up within {SUM_TOL:g}; burnt mass per segment worst {max(abs(r['segment_mass_worst_rel']) for r in rows) * 100:.3f} %, "
                  f"outflow worst {max(abs(r['outflow_rel']) for r in rows) * 100:.3f} % (<= {MASS_TOL * 100:g} %)")


def s4(eng):
    p, why = need(eng, "convergence")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if len(rows) < MIXED_MOTORS_MIN:
        probs.append(f"{len(rows)} mixed motors (>= {MIXED_MOTORS_MIN})")
    for r in rows:
        if r.get("steps") != [500, 1000]:
            probs.append(f"{r.get('motor')}: steps {r.get('steps')}")
        v = _num(r.get("impulse_rel"))
        if not (math.isfinite(v) and abs(v) < CONVERGENCE_TOL):
            probs.append(f"{r.get('motor')}: impulse moves by {r.get('impulse_rel')} (< {CONVERGENCE_TOL:g})")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} mixed motors, 500 to 1000 web steps: worst {max(abs(r['impulse_rel']) for r in rows) * 100:.4f} % (< {CONVERGENCE_TOL * 100:g} %)"


def m1(eng):
    """The Mach numbers are recomputed here from the recorded area ratios, so the part cannot grade itself."""
    p, why = need(eng, "mach")
    if p is None:
        return False, why
    rows, probs, worst, n = p.get("rows") or [], [], 0.0, 0
    if len({r.get("motor") for r in rows}) < MACH_MOTORS_MIN:
        probs.append(f"{len({r.get('motor') for r in rows})} motors (>= {MACH_MOTORS_MIN})")
    if not any(r.get("mixed") for r in rows):
        probs.append("no mixed motor")
    for r in rows:
        where = f"{r.get('motor')} segment {r.get('segment')}"
        for ratio, g, mach in r.get("points") or []:
            if not (_num(ratio) >= 1.0 and _num(g) > 1.0):
                probs.append(f"{where}: area ratio {ratio}, gamma {g}")
                continue
            e = abs(_num(mach) / subsonic_mach(ratio, g) - 1.0)
            n += 1
            if not _le(e, MACH_TOL):
                probs.append(f"{where}: Mach {mach} at A/A* {ratio} (off by {e:.2g})")
            else:
                worst = max(worst, e)
    if n < MACH_POINTS_MIN:
        probs.append(f"{n} points (>= {MACH_POINTS_MIN})")
    pub = {(_num(x.get("mach")), _num(x.get("gamma"))): x for x in p.get("published") or []}
    for mach, g, ratio in PUBLISHED_MACH:
        x = pub.get((mach, g)) or {}
        if round(_num(x.get("area_ratio")) if x else math.nan, 2) != ratio:
            probs.append(f"Mach {mach} at gamma {g}: area ratio {x.get('area_ratio')}, printed {ratio}")
    if probs:
        return _fail(probs)
    return True, f"{n} points of {len(rows)} segments against the area-Mach relation: worst {worst:.1e} (<= {MACH_TOL:g}); {len(PUBLISHED_MACH)} published pairs reproduced"


def m2(eng):
    p, why = need(eng, "alert")
    if p is None:
        return False, why
    rows, probs = {r.get("case"): r for r in p.get("rows") or []}, []
    for c, level in MACH_CASES.items():
        r = rows.get(c) or {}
        if r.get("level") != level:
            probs.append(f"{c}: level {r.get('level')!r}, not {level!r}")
        elif level != "none" and not (r.get("segment_ok") is True and r.get("time_ok") is True and r.get("text")):
            probs.append(f"{c}: segment {r.get('segment_ok')}, time {r.get('time_ok')}, text {bool(r.get('text'))}")
    if (p.get("defaults") or {}) != MACH_LIMITS:
        probs.append(f"default limits {p.get('defaults')}")
    if MACH_SOURCE not in str(p.get("source")):
        probs.append(f"the limits name no source ({p.get('source')!r})")
    for k in ("raised_limit_clears", "lowered_limit_raises", "switched_off", "result_stays_current", "stored_only_when_changed", "labelled_guidance"):
        if p.get(k) is not True:
            probs.append(f"{k}: {p.get(k)}")
    if probs:
        return _fail(probs)
    return True, f"{len(MACH_CASES)} motors give their level, segment and time; limits {MACH_LIMITS['warn_above']:g} and {MACH_LIMITS['strong_above']:g} (cited), editable, off, and no result goes stale"


def d1(eng):
    p, why = need(eng, "downstream")
    if p is None:
        return False, why
    probs = [f"{f}: {p.get(f)}" for f in DOWNSTREAM if p.get(f) is not True]
    if probs:
        return _fail(probs)
    return True, f"{len(DOWNSTREAM)} readers of a motor follow a mixed one"


def o1(om):
    p, why = need(om, "motors", OPENMOTOR_SOURCES, "openmotor.json")
    if p is None:
        return False, why
    probs, worst, rows = [], {k: 0.0 for k in OPENMOTOR_TOL}, {m.get("file"): m for m in p}
    if not str(om.get("openmotor_commit") or "").strip():
        probs.append("no openMotor commit recorded")
    if om.get("bundled") is not False:
        probs.append("openMotor must be recorded as not shipped")
    for f in OPENMOTOR_FILES:
        m = rows.get(f)
        if not m:
            probs.append(f"{f}: not compared")
            continue
        if m.get("openmotor_errors"):
            probs.append(f"{f}: openMotor errors {m['openmotor_errors'][:2]}")
        for k, tol in OPENMOTOR_TOL.items():
            v = (m.get("rel") or {}).get(k)
            if not _le(v, tol):
                probs.append(f"{f}: {k} {v} (<= {tol:g})")
            else:
                worst[k] = max(worst[k], abs(_num(v)))
    if probs:
        return _fail(probs)
    return True, f"{len(OPENMOTOR_FILES)} motors: worst " + ", ".join(f"{k} {v * 100:.2f} %" for k, v in worst.items())


def v1(eng):
    p, why = need(eng, "golden")
    if p is None:
        return False, why
    rows = {r.get("case"): r for r in p.get("rows") or []}
    probs = [f"{c}: {(rows.get(c) or {}).get('status')} {(rows.get(c) or {}).get('summary', '')}" for c in GOLDEN_CASES if (rows.get(c) or {}).get("status") != "pass"]
    if probs:
        return _fail(probs)
    return True, f"{', '.join(GOLDEN_CASES)} pass"


def z1(eng):
    p, why = need(eng, "unchanged")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append("the commit compared with is not recorded")
    motors = {r.get("case") for r in rows if r.get("what") == "solid"}
    if len(motors) < BEFORE_MOTORS_MIN:
        probs.append(f"{len(motors)} motors (>= {BEFORE_MOTORS_MIN})")
    for c in EXAMPLES:
        for k in ("input_hash", "file"):
            if not any(r.get("case") == c and r.get("what") == k for r in rows):
                probs.append(f"{c} {k}: not compared")
    probs += [f"{r.get('case')} {r.get('what')}: differs" for r in rows if not r.get("before") or r.get("before") != r.get("now")]
    if probs:
        return _fail(probs)
    return True, f"{len(motors)} motors and {len(EXAMPLES)} projects, {len(rows)} digests equal {p['before_commit'][:7]}"


def p1(eng):
    p, why = need(eng, "speed")
    if p is None:
        return False, why
    v = _num(p.get("mixed_solve_s"))
    ok = 0 < v <= MIXED_SOLVE_S and _num(p.get("segments")) >= 4 and _num(p.get("propellants")) >= 2 and p.get("runs") == 3
    return ok, f"{v:.2f} s for {p.get('segments')} segments of {p.get('propellants')} propellants, {p.get('runs')} temperatures (<= {MIXED_SOLVE_S:g} s)"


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
    for i in T21A_IDS:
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
    return True, f"{len(T21A_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


def p4(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    sw, probs, worst = u.get("page_switch") or {}, [], 0.0
    for key in TABS:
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
    return True, f"{len(TABS)} tabs, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms (< {PAGE_SWITCH_MS:g})"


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
        missing = set(TABS) - set(t.get("tabs") or [])
        if missing:
            probs.append(f"{th}: not sampled on {sorted(missing)}")
    if probs:
        return _fail(probs)
    return True, f"{len(THEMES)} themes on every tab: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}"


def p6(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    k, probs = u.get("keyboard") or {}, []
    for key in TABS:
        r = (k.get("tabs") or {}).get(key)
        if not r:
            probs.append(f"{key}: not walked")
        elif not (_num(r.get("focusable")) > 0 and r.get("reached") == r.get("focusable")):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab ({str(r.get('missed'))[:120]})")
    if probs:
        return _fail(probs)
    return True, f"{len(TABS)} tabs: every control reached by Tab"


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
    lines = (root / "PLAN.md").read_text(encoding="utf-8").splitlines()
    for row in PLAN_ROWS:
        if "frozen at T21a" not in next((ln for ln in lines if ln.startswith("| " + row)), ""):
            probs.append(f"PLAN row '{row}' is not frozen at T21a")
    if "not built in T21a" not in next((ln for ln in lines if ln.startswith("| Igniter sizing (SOL-16)")), ""):
        probs.append("PLAN does not say that igniter sizing (SOL-16) is not built")
    if not list((root / "docs" / "adr").glob("ADR-026*.md")):
        probs.append("ADR-026 missing")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T21a"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    if probs:
        return _fail(probs)
    return True, f"{len(PLAN_ROWS)} PLAN rows frozen at T21a; SOL-16 recorded as not built; ADR-026 present"


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t21a_*.py"))
    if len(tests) < UNIT_FILES_MIN:
        return False, f"only {len(tests)} T21a test files (>= {UNIT_FILES_MIN})"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t21a" / "test_verify_T21a.py")],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t21a.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h2(m):
    from run_T21a import code_hash
    if not m:
        return False, f"results/T21a/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, om, ui, m):
    return [
        ("S1 one propellant in every segment (SOL-14)", lambda: s1(eng)),
        ("S2 stacks of two and more propellants (SOL-14)", lambda: s2(eng)),
        ("S3 the segments' shares and masses (SOL-14)", lambda: s3(eng)),
        ("S4 web-step convergence of a mixed motor", lambda: s4(eng)),
        ("M1 core Mach against the area-Mach relation (SOL-15)", lambda: m1(eng)),
        ("M2 core Mach guidance alert (SOL-15, SET-09)", lambda: m2(eng)),
        ("D1 the other pages read a mixed motor", lambda: d1(eng)),
        ("O1 openMotor cross-check", lambda: o1(om)),
        ("V1 golden cases", lambda: v1(eng)),
        ("Z1 motors as before T21a, bit for bit", lambda: z1(eng)),
        ("P1 time of a mixed solve", lambda: p1(eng)),
        ("A1 API", lambda: a1(eng)),
        ("P3 page run: T21a IDs and features, 0 console errors", lambda: p3(ui)),
        ("P4 page switch < 150 ms on the Solid Motor tabs", lambda: p4(ui)),
        ("P5 contrast in four themes", lambda: p5(ui)),
        ("P6 keyboard reachable", lambda: p6(ui)),
        ("K1 nothing reaches out", k1),
        ("Q2 frozen rows, SOL-16 not built, ADR-026", q2),
        ("U1 T21a unit tests", u1),
        ("H2 results current", lambda: h2(m)),
    ]


def verdict(rows: list[tuple[str, object, str]], eng, om, ui) -> tuple[str, int]:
    failed = [r[0] for r in rows if r[1] is not True]
    if failed:
        return f"verify_T21a: FAIL ({len(failed)} failed)", 1
    return f"verify_T21a: PASS (engine: {(eng or {}).get('source')}, openMotor: {(om or {}).get('source')}, page: {(ui or {}).get('source')})", 0


def main() -> int:
    eng, om, ui, m = load("engine.json"), load("openmotor.json"), load("ui.json"), load("metrics.json")
    rows = []
    for label, fn in checks(eng, om, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        rows.append((label, ok, msg))
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}", flush=True)
    text, code = verdict(rows, eng, om, ui)
    print(text)
    return code


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
