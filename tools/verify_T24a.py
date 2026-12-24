"""verify_T24a: American Rocketry Challenge mode, ejection charges and vent holes (PLAN 11 T24a "Checks first"; PLAN 8.8; ADR-028).

Run with the engine venv's Python (tools/verify_T24a.ps1). Reads what tools/run_T24a.py measured (results/T24a/engine.json) and the page run
tools/t24a/e2e_T24a.cjs (results/T24a/ui.json); runs the repository checks and the unit tests itself. Results measured in the cloud or on
GitHub's own Windows machines count, as for T24 and T25; the last line names the sources used (ADR-028 decision 1).

Every threshold below was written in the commit "T24a: checks", before any engine code (ADR-028). Never loosened (PLAN 11.0 rule 4).

Checks
  S1  score (CERT-08): every scoring clause of the rules, at its limits and one step beyond. The plan asks for "the rules' own worked examples";
      the 2027 rules hold none (FR-T24a-01), so published examples by others and the official 2026 finals table stand in for them
  S2  score distribution: the same seed gives the same runs and the same scores bit for bit with another number of workers, another seed does not;
      every number of the distribution recomputed by other code; the expected best two of three equals the count over every triple
  S3  altimeter reading (what the rules score) from the simulated height: the handbook's temperature formula near sea level; an altimeter
      program's own conversion elsewhere; whole feet, as these altimeters show
  R1  rules check on the design: every rule flags its crafted failing design and passes its crafted passing one, at the limit and just past it
  R2  every threshold is shown with the rules' year, edition, date and link and "check the current rules": in the API, on the page, in the report
  R3  limits editable: used at once, kept in the project, one undo step, nothing goes stale; refused values change nothing
  G1  egg payload preset: the eggs the rules ask for, one undo step gives the project back byte for byte, the mass goes up by exactly the eggs
  E1  ejection charge (STR-14) vs the cited worked examples <= CHARGE_REL; examples printed with fewer digits: the printed digits
  E2  target pressure: the cited rule on both sides of its change, and the user's own value
  E3  shear pins: verdicts of crafted joints (hold and separate) equal to an independent count
  E4  vent holes vs the altimeter manual's table and rule, and vs the area rule's published example
  E5  "estimate: confirm with a ground test" on every answer, card and document that gives a charge or a vent
  L1  document packs: the level 3 package holds the charges and vents with the calculator's own numbers, or names what is missing with a link
  Z1  projects from before T24a: the file, the input hashes, the recovery and the flight equal the code before T24a, bit for bit
  A1  every route in API_FEATURES answered as it should; a calculator answer within PREVIEW_MS
  P1  page run: every T24a ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests
  P2  page switch < PAGE_SWITCH_MS on both new tabs, first and later visits
  P3  contrast as T18 in four themes
  P4  keyboard: every control of both tabs reached by Tab
  K1  no network module in the new engine code; the page code names no address
  Q1  PLAN rows frozen at T24a; ADR-028 and FR-T24a-01 present; UI_SPEC rows; no product name in results/T24a
  U1  T24a unit tests: 0 failed, 0 skipped
  H1  results current: the code hash in results/T24a/metrics.json equals the hash of the code now

Prints one line per check and "verify_T24a: PASS" only if all pass.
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
OUT = ROOT / "results" / "T24a"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

# ---- thresholds (written in "T24a: checks", before any engine code; ADR-028; never loosened, PLAN 11.0 rule 4)
RULES_YEAR = 2027
CLAUSES = ("on_goal", "one_foot_high", "one_foot_low", "window_low_edge", "window_high_edge", "just_short", "just_long", "both_parts_add", "two_watches_mean",
           "half_a_hundredth_up", "one_watch_failed", "no_reading", "broken_egg", "best_two_of_three", "two_flights_only", "finals_sum", "finals_goal")
SCORE_TOL = 1e-9                  # points; the scores are whole hundredths
PUBLISHED_MIN = 4                 # single flights with a published score, by others than us
FINALS_ROWS_MIN = 12              # of the official 2026 finals table
MC_RUNS_MIN = 60
MC_NUMBERS_MIN = 10               # numbers of the distribution recomputed by other code
MC_REL = 1e-12
READING_SEA_LEVEL_REL = 0.002     # vs the handbook's formula, 0 to 35 degrees C, field up to 100 m
READING_ANY_FIELD_FT = 0.6        # vs an altimeter program's conversion of the same pressures (whole feet)
RULES = ("liftoff_mass", "overall_length", "large_tube", "second_tube", "one_stage", "motor_class", "total_impulse", "parachute", "eggs", "guidance")
BY_HAND = ("tethered", "approved_motor", "egg_size", "approved_altimeter", "no_external_control")
SCORING = ("altitude_goal", "finals_goal", "duration", "points", "flights")
THRESHOLDS_MIN = 18               # limits of the file, design and scoring together
REFUSED_LIMITS = ("text", "negative", "not_finite", "too_large", "unknown_rule", "unknown_field", "min_above_max")
EGG_MASS_REL = 1e-12
CHARGE_REL = 0.01                 # T24a prompt
CHARGE_EXAMPLES_MIN = 5
CHARGE_FULL_DIGITS_MIN = 2        # examples whose value is known to 3 digits or more
TARGET_REL = 1e-9
PIN_CASES = ("holds_and_separates", "too_few_pins", "too_many_pins", "no_count_works", "charge_too_small", "two_pins_at_least")
VENT_RULE_REL = 1e-9
VENT_TABLE_REL = 0.08             # the manual's table is in drill sizes; tubes of 3 in and more
VENT_TABLE_MIN = 8
VENT_AREA_REL = 0.02              # the area rule's example is printed with 3 digits, its holes with 1 to 2
LABEL = "estimate: confirm with a ground test"
LABELLED = ("charge_answer", "vent_answer", "stored_nothing_without", "l3_package_pdf", "competition_pack_pdf", "html_report", "use_in_recovery")
PACK_KINDS = ("l3_package", "competition_pack")
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
UNCHANGED = ("file", "input_hashes", "recovery", "flight")
API_FEATURES = ("arc_state", "arc_without_a_design", "arc_event", "arc_finals_goal_refused", "arc_limit_one_undo", "arc_eggs_one_undo", "arc_eggs_refused",
                "arc_flights_one_undo", "arc_flight_refused", "arc_score", "arc_score_stale", "arc_nothing_goes_stale", "charges_state", "charges_without_a_design",
                "charges_own_numbers", "charges_set_one_undo", "charges_set_refused", "charges_use_one_undo", "charges_used_same_grams", "vents_ports",
                "search_finds_both", "help_names_sources", "kept_after_reopen", "older_app_file_opens")
PREVIEW_MS = 50.0                 # PLAN 8.11: typing to its preview; 95 of 100 answers
PAGE_SWITCH_MS = 150.0            # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5               # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 60
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("certification/Rocketry Challenge", "structures/Charge & vents")
T24A_IDS = ("CERT-08", "STR-14", "UX-CE6", "UX-SR5")
UI_FEATURES = ("arc_year_and_link", "arc_check_current_rules", "arc_rules_listed", "arc_rule_passes", "arc_rule_fails", "arc_by_hand", "arc_limit_edit", "arc_limit_back",
               "arc_finals_goal", "arc_score_shown", "arc_score_distribution", "arc_score_needs_mc", "arc_score_needs_flight", "arc_eggs_added", "arc_flight_sheet",
               "arc_best_two", "arc_units", "charges_label", "charges_bays_from_design", "charges_own_numbers", "charges_pressure_changes_grams",
               "charges_source_shown", "charges_pins_ok", "charges_pins_flagged", "charges_ground_tests", "charges_use_in_recovery", "vents_two_methods",
               "vents_ports", "charges_to_pack", "charges_units")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx", "http.server", "socketserver")
NEW_CODE = ("cert/arc.py", "recovery/ejection.py", "api/t24a.py")
NEW_JS = ("pages/arc.js", "pages/charges.js")
NEW_DATA = ("rules/arc_rules.json", "recovery/ejection.json")
TESTS_MIN = 4
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
UI_SOURCES = ("webview2", "chrome-cloud", "chrome-github", "github-windows-webview2")
RUN_HINT = "tools/run_T24a.py"
PLAN_ROWS = ("Ejection charge (STR-14)", "Vent holes (STR-14)", "American Rocketry Challenge (CERT-08)")
UI_ROWS = ("UX-CE6", "UX-SR5")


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
        return float(x) if not isinstance(x, bool) else math.nan
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    """x is a finite number with |x| <= tol (a missing number is not)."""
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def _true(d: dict, keys, what: str) -> list[str]:
    """One line per key that is not exactly True."""
    return [f"{what} {k}: {(d or {}).get(k)}" for k in keys if (d or {}).get(k) is not True]


def need(eng, part: str):
    if not eng:
        return None, f"results/T24a/engine.json not measured yet ({RUN_HINT})"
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
        return None, f"results/T24a/ui.json not measured yet ({RUN_HINT})"
    if ui.get("source") not in UI_SOURCES:
        return None, f"ui.json from {ui.get('source')!r}, not one of {', '.join(UI_SOURCES)}"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


# ----------------------------------------------------------------------------- the American Rocketry Challenge

def s1(eng):
    p, why = need(eng, "score")
    if p is None:
        return False, why
    probs, cl = [], {r.get("id"): r for r in p.get("clauses") or []}
    for k in CLAUSES:
        r = cl.get(k) or {}
        if "want" not in r:
            probs.append(f"{k}: not tried")
        elif r["want"] is None:
            if r.get("got") is not None or not r.get("why"):
                probs.append(f"{k}: {r.get('got')} (no score, with the reason)")
        elif not _le(_num(r.get("got")) - _num(r["want"]), SCORE_TOL):
            probs.append(f"{k}: {r.get('got')} (rules: {r['want']})")
        if "want" in r and not r.get("section"):
            probs.append(f"{k}: names no section of the rules")
    pub, fin = p.get("published") or [], p.get("finals") or []
    if len(pub) < PUBLISHED_MIN or len({r.get("source") for r in pub}) < 2:
        probs.append(f"{len(pub)} published flights from {len({r.get('source') for r in pub})} places (>= {PUBLISHED_MIN} from 2)")
    probs += [f"published {r.get('reading_ft')} ft, {r.get('time_s')} s: {r.get('got')} (published {r.get('want')})" for r in pub if not _le(_num(r.get("got")) - _num(r.get("want")), SCORE_TOL)]
    if len(fin) < FINALS_ROWS_MIN:
        probs.append(f"{len(fin)} finals rows (>= {FINALS_ROWS_MIN})")
    probs += [f"finals row {i}: {r.get('got')} (table {r.get('want')})" for i, r in enumerate(fin) if not _le(_num(r.get("got")) - _num(r.get("want")), SCORE_TOL) or r.get("scores_possible") is not True]
    if p.get("rules_hold_an_example") is not False:
        probs.append("the rules' own examples: say whether there are any")
    if probs:
        return _fail(probs)
    return True, f"{len(CLAUSES)} clauses, {len(pub)} published flights and {len(fin)} finals results exact (the rules hold no worked example, FR-T24a-01)"


def s2(eng):
    p, why = need(eng, "distribution")
    if p is None:
        return False, why
    probs = _true(p, ("runs_same_bits", "scores_same_bits", "other_seed_differs", "reopened_same_bits"), "distribution")
    if not _num(p.get("runs")) >= MC_RUNS_MIN:
        probs.append(f"{p.get('runs')} runs (>= {MC_RUNS_MIN})")
    if len(set(p.get("workers") or [])) < 2:
        probs.append(f"workers {p.get('workers')}: two different numbers")
    rows = p.get("numbers") or []
    if len(rows) < MC_NUMBERS_MIN:
        probs.append(f"{len(rows)} numbers recomputed (>= {MC_NUMBERS_MIN})")
    probs += [f"{r.get('id')}: off by {r.get('rel')} (<= {MC_REL})" for r in rows if not _le(r.get("rel"), MC_REL)]
    if not _le(p.get("best_two_rel"), MC_REL) or not _num(p.get("best_two_triples")) >= 1000:
        probs.append(f"best two of three: off by {p.get('best_two_rel')} over {p.get('best_two_triples')} triples")
    if probs:
        return _fail(probs)
    return True, f"{p['runs']} runs with {' and '.join(str(w) for w in p['workers'])} workers: same bits; {len(rows)} numbers equal to other code's; best two of three over {p['best_two_triples']} triples"


def s3(eng):
    p, why = need(eng, "reading")
    if p is None:
        return False, why
    probs, sea, other = [], p.get("sea_level") or [], p.get("other_fields") or []
    if len(sea) < 5 or len(other) < 5:
        probs.append(f"{len(sea)} sea-level and {len(other)} other cases (>= 5 each)")
    probs += [f"{r.get('temperature_c')} C: {r.get('rel')} from the handbook (<= {READING_SEA_LEVEL_REL})" for r in sea if not _le(r.get("rel"), READING_SEA_LEVEL_REL)]
    probs += [f"field {r.get('elevation_m')} m: {r.get('off_ft')} ft (<= {READING_ANY_FIELD_FT})" for r in other if not _le(r.get("off_ft"), READING_ANY_FIELD_FT)]
    if p.get("whole_feet") is not True:
        probs.append(f"whole feet: {p.get('whole_feet')}")
    if probs:
        return _fail(probs)
    return True, (f"within {100 * max(abs(_num(r['rel'])) for r in sea):.3f} % of the handbook near sea level, "
                  f"{max(abs(_num(r['off_ft'])) for r in other):.2f} ft of an altimeter program elsewhere; whole feet")


def r1(eng):
    p, why = need(eng, "rules")
    if p is None:
        return False, why
    probs, rows = [], {r.get("rule"): r for r in p.get("rows") or []}
    for k in RULES:
        r = rows.get(k) or {}
        for f in ("failing_flagged", "passing_passes", "at_the_limit_passes", "why_said"):
            if r.get(f) is not True:
                probs.append(f"{k}: {f} {r.get(f)}")
    hand = set(p.get("by_hand") or [])
    if hand != set(BY_HAND):
        probs.append(f"by hand: {sorted(hand)}")
    probs += _true(p, ("whole_design_passes", "without_a_motor_not_a_pass", "without_a_design_not_a_pass"), "rules check")
    if set(p.get("in_the_file") or []) != set(RULES) | set(BY_HAND) | set(SCORING):
        probs.append(f"the file's rules: {sorted(p.get('in_the_file') or [])}")
    if probs:
        return _fail(probs)
    return True, f"{len(RULES)} rules flag their failing design and pass at the limit; {len(BY_HAND)} points named to check by hand"


def r2(eng, ui=None):
    p, why = need(eng, "year")
    if p is None:
        return False, why
    probs, src = [], p.get("source") or {}
    if src.get("year") != RULES_YEAR or not src.get("edition") or not re.fullmatch(r"\d{4}-\d\d-\d\d", str(src.get("date"))) or not str(src.get("url")).startswith("https://"):
        probs.append(f"source {src}")
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", str(p.get("read"))):
        probs.append(f"read on {p.get('read')}")
    if not _num(p.get("thresholds")) >= THRESHOLDS_MIN:
        probs.append(f"{p.get('thresholds')} thresholds (>= {THRESHOLDS_MIN})")
    if p.get("without_section") != [] or p.get("without_year_api") != [] or p.get("without_year_report") != []:
        probs.append(f"without section {p.get('without_section')}, year in the API {p.get('without_year_api')}, year in the report {p.get('without_year_report')}")
    probs += _true(p, ("check_current_rules_api", "check_current_rules_report", "link_in_report", "own_limit_marked", "own_year_marked"), "shown:")
    u = ((ui or {}).get("features") or {})
    probs += _true(u, ("arc_year_and_link", "arc_check_current_rules"), "page")
    if probs:
        return _fail(probs)
    return True, f"{p['thresholds']} thresholds, each with its section, the {src['year']} rules ({src['edition']}, {src['date']}) and the link; the page and the report say to check the current rules"


def r3(eng):
    p, why = need(eng, "limits")
    if p is None:
        return False, why
    probs = _true(p, ("used_at_once", "kept_in_the_project", "one_undo_step", "file_value_takes_it_out", "nothing_stale", "every_limit_editable", "score_uses_own_limits"), "limit")
    ref = p.get("refused") or {}
    probs += [f"{k}: {ref.get(k)}" for k in REFUSED_LIMITS if (ref.get(k) or {}).get("refused") is not True or (ref.get(k) or {}).get("changed") is not False]
    if probs:
        return _fail(probs)
    return True, f"every limit editable, used at once, one undo step, nothing stale; {len(REFUSED_LIMITS)} kinds of bad value refused"


def g1(eng):
    p, why = need(eng, "eggs")
    if p is None:
        return False, why
    probs = _true(p, ("mass_in_the_rules_range", "size_in_the_rules", "undo_gives_the_file_back", "rule_passes_after", "added_once_only", "no_place_said"), "eggs")
    if p.get("count") != 2:
        probs.append(f"{p.get('count')} eggs (2)")
    if not _le(p.get("mass_rel"), EGG_MASS_REL):
        probs.append(f"the rocket's mass went up by the eggs' to {p.get('mass_rel')} (<= {EGG_MASS_REL})")
    if p.get("undo_steps") != 1:
        probs.append(f"{p.get('undo_steps')} undo steps (1)")
    if probs:
        return _fail(probs)
    return True, "two eggs of the rules' size added in one step; undo gives the file back byte for byte; the mass goes up by exactly the eggs"


# ----------------------------------------------------------------------------- ejection charges and vents

def e1(eng):
    p, why = need(eng, "charge")
    if p is None:
        return False, why
    probs, rows, full, worst = [], p.get("examples") or [], 0, 0.0
    if len(rows) < CHARGE_EXAMPLES_MIN:
        probs.append(f"{len(rows)} examples (>= {CHARGE_EXAMPLES_MIN})")
    for r in rows:
        if not str(r.get("source") or "").strip():
            probs.append(f"{r.get('id')}: no source")
        got, want, half = _num(r.get("got")), _num(r.get("want")), _num(r.get("half_last_digit"))
        rel = abs(got - want) / want if want > 0 else math.nan
        if r.get("full_digits") is True:
            full += 1
            if not (math.isfinite(rel) and rel <= CHARGE_REL):
                probs.append(f"{r.get('id')}: {got} vs {want}, {100 * rel:.2f} % (<= {100 * CHARGE_REL:g} %)")
            else:
                worst = max(worst, rel)
        elif not (math.isfinite(rel) and (rel <= CHARGE_REL or abs(got - want) <= half * (1 + 1e-9))):
            probs.append(f"{r.get('id')}: {got} vs {want} printed (half its last digit: {half})")
    if full < CHARGE_FULL_DIGITS_MIN:
        probs.append(f"{full} examples known to 3 digits (>= {CHARGE_FULL_DIGITS_MIN})")
    if p.get("same_as_recovery") is not True:
        probs.append(f"the Recovery tab's own charge for the same bay: {p.get('same_as_recovery')}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} published examples reproduced; those with 3 digits within {100 * worst:.2f} % (<= {100 * CHARGE_REL:g} %); equal to the Recovery tab"


def e2(eng):
    p, why = need(eng, "target")
    if p is None:
        return False, why
    rows = p.get("rows") or []
    sides = {r.get("limited_by") for r in rows}
    probs = [f"{r.get('id')}: off by {r.get('rel')} (<= {TARGET_REL})" for r in rows if not _le(r.get("rel"), TARGET_REL)]
    if not {"pressure", "force", "own"} <= sides or len(rows) < 6:
        probs.append(f"{len(rows)} cases, limited by {sorted(str(x) for x in sides)} (6 with pressure, force and own)")
    probs += _true(p, ("source_named", "bad_values_refused"), "target")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} bays on both sides of the cited rule, and the user's own pressure"


def e3(eng):
    p, why = need(eng, "pins")
    if p is None:
        return False, why
    probs, rows = [], {r.get("id"): r for r in p.get("rows") or []}
    for k in PIN_CASES:
        r = rows.get(k) or {}
        if r.get("got") is None or r.get("got") != r.get("want"):
            probs.append(f"{k}: {r.get('got')} (want {r.get('want')})")
        elif not r.get("why") and k != "holds_and_separates":
            probs.append(f"{k}: says no reason")
    if not _num(p.get("random_joints")) >= 200 or p.get("random_different") != 0:
        probs.append(f"{p.get('random_different')} of {p.get('random_joints')} random joints judged otherwise by other code")
    if probs:
        return _fail(probs)
    return True, f"{len(PIN_CASES)} crafted joints judged right; {p['random_joints']} random ones equal to an independent count"


def e4(eng):
    p, why = need(eng, "vents")
    if p is None:
        return False, why
    probs, rows = [], p.get("manual_rule") or []
    if len(rows) < 6:
        probs.append(f"{len(rows)} rule cases (>= 6)")
    probs += [f"rule {r.get('id')}: {r.get('rel')} (<= {VENT_RULE_REL})" for r in rows if not _le(r.get("rel"), VENT_RULE_REL)]
    tab, big = p.get("manual_table") or [], 0.0
    if len(tab) < VENT_TABLE_MIN:
        probs.append(f"{len(tab)} table holes of tubes from 3 in (>= {VENT_TABLE_MIN})")
    for r in tab:
        if not _le(r.get("rel"), VENT_TABLE_REL):
            probs.append(f"table {r.get('id')}: {r.get('rel')} (<= {VENT_TABLE_REL})")
        else:
            big = max(big, abs(_num(r["rel"])))
    area = p.get("area_rule") or []
    if len(area) < 3:
        probs.append(f"{len(area)} area-rule numbers (>= 3)")
    probs += [f"area rule {r.get('id')}: {r.get('rel')} (<= {VENT_AREA_REL})" for r in area if not _le(r.get("rel"), VENT_AREA_REL)]
    if p.get("ports_share_the_area") is not True:
        probs.append("several ports do not add up to the one port's area")
    if p.get("drill_not_smaller") is not True:
        probs.append("the drill named is smaller than the hole")
    if probs:
        return _fail(probs)
    return True, f"the manual's rule exact, its table within {100 * big:.1f} % (drill sizes, tubes from 3 in); the area rule's example within {100 * VENT_AREA_REL:g} %"


def e5(eng, ui=None):
    p, why = need(eng, "label")
    if p is None:
        return False, why
    probs = _true(p, LABELLED, "label on")
    if p.get("text") != LABEL:
        probs.append(f"the words are {p.get('text')!r}")
    probs += _true((ui or {}).get("features") or {}, ("charges_label",), "page")
    if probs:
        return _fail(probs)
    return True, f"\"{LABEL}\" on every answer, on the page and in the documents"


def l1(eng):
    p, why = need(eng, "packs")
    if p is None:
        return False, why
    probs, rows = [], {r.get("kind"): r for r in p.get("rows") or []}
    for k in PACK_KINDS:
        r = rows.get(k) or {}
        for f in ("in_the_pack", "in_the_contents", "source_named", "ground_test_lines"):
            if r.get(f) is not True:
                probs.append(f"{k}: {f} {r.get(f)}")
        if not _num(r.get("numbers")) >= 10 or r.get("numbers_different") != 0:
            probs.append(f"{k}: {r.get('numbers_different')} of {r.get('numbers')} numbers differ from the calculator's")
    probs += _true(p, ("missing_named_with_link", "link_leads_to_the_tab", "arc_checks_in_the_pack", "arc_checks_not_asked_of_others"), "packs")
    if probs:
        return _fail(probs)
    return True, f"{len(PACK_KINDS)} packs hold the charges and vents with the calculator's numbers; what is missing is named with a link"


# ----------------------------------------------------------------------------- everything else

def z1(eng):
    p, why = need(eng, "unchanged")
    if p is None:
        return False, why
    probs, rows = [], {(r.get("case"), r.get("what")): r for r in p.get("rows") or []}
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append(f"compared with {p.get('before_commit')!r}")
    for c in EXAMPLES:
        for k in UNCHANGED:
            r = rows.get((c, k)) or {}
            if not r.get("before") or r.get("before") != r.get("now"):
                probs.append(f"{c} {k}: {str(r.get('before'))[:10]} before, {str(r.get('now'))[:10]} now")
    if probs:
        return _fail(probs)
    return True, f"{len(EXAMPLES) * len(UNCHANGED)} digests equal {p['before_commit'][:7]}"


def a1(eng):
    p, why = need(eng, "api")
    if p is None:
        return False, why
    probs = [f"{f}: {p.get(f)}" for f in API_FEATURES if p.get(f) is not True]
    ms = p.get("preview_ms") or {}
    if not (_num(ms.get("answers")) >= 50 and _le(ms.get("p95"), PREVIEW_MS)):
        probs.append(f"calculator: {ms.get('p95')} ms for 95 of 100 of {ms.get('answers')} answers (<= {PREVIEW_MS:g})")
    if probs:
        return _fail(probs)
    return True, f"{len(API_FEATURES)} features answered; the calculator within {_num(ms['p95']):.1f} ms"


def p1(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, cov, feat = [], u.get("ids") or {}, u.get("features") or {}
    for i in T24A_IDS:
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
    return True, f"{len(T24A_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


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
    return True, f"{len(THEMES)} themes on both tabs: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}"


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
        probs += [f"{rel} names {m}" for m in re.findall(r"https?://[^\s\"'`)]+", f.read_text(encoding="utf-8")) if not m.startswith("http://www.w3.org/")]
    for rel in NEW_DATA:
        try:
            d = json.loads((root / "data" / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            probs.append(f"data/{rel} missing or unreadable")
            continue
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", str(d.get("read"))) or "https://" not in json.dumps(d):
            probs.append(f"data/{rel} does not say where its numbers come from and when they were read")
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_CODE)} engine files open no connection; {len(NEW_JS)} page files name no address; {len(NEW_DATA)} data files name their sources"


def q1(root: Path = ROOT):
    probs = []
    plan, spec = ((root / f).read_text(encoding="utf-8") for f in ("PLAN.md", "UI_SPEC.md"))
    for row in PLAN_ROWS:
        line = next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), "")
        if "frozen at T24a" not in line:
            probs.append(f"PLAN row '{row}' is not frozen at T24a")
    probs += [f"UI_SPEC has no change row for {i}" for i in UI_ROWS if not any(i in ln and "T24a" in ln for ln in spec.splitlines() if ln.startswith("|"))]
    adr = "".join(f.read_text(encoding="utf-8") for f in (root / "docs" / "adr").glob("ADR-028*.md"))
    if "### FR-T24a-01" not in adr:
        probs.append("ADR-028 with the failure report FR-T24a-01 missing")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T24a"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    if probs:
        return _fail(probs)
    return True, f"{len(PLAN_ROWS)} PLAN rows frozen at T24a; {len(UI_ROWS)} UI_SPEC rows; ADR-028 and FR-T24a-01 present"


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t24a_*.py"))
    if len(tests) < TESTS_MIN:
        return False, f"only {len(tests)} T24a test files (>= {TESTS_MIN})"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t24a" / "test_verify_T24a.py")],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t24a.txt").write_text((p.stdout + p.stderr).replace(str(Path.home()), "~"), encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h1(m):
    from run_T24a import code_hash
    if not m:
        return False, f"results/T24a/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, ui, m):
    return [
        ("S1 score vs the rules (CERT-08)", lambda: s1(eng)),
        ("S2 score distribution, bit for bit (CERT-08)", lambda: s2(eng)),
        ("S3 altimeter reading (CERT-08)", lambda: s3(eng)),
        ("R1 rules check on the design (CERT-08)", lambda: r1(eng)),
        ("R2 every threshold with its rules year (CERT-08)", lambda: r2(eng, ui)),
        ("R3 limits editable (CERT-08)", lambda: r3(eng)),
        ("G1 egg payload preset (CERT-08)", lambda: g1(eng)),
        ("E1 ejection charge vs worked examples (STR-14)", lambda: e1(eng)),
        ("E2 target pressure (STR-14)", lambda: e2(eng)),
        ("E3 shear pins (STR-14)", lambda: e3(eng)),
        ("E4 vent holes (STR-14)", lambda: e4(eng)),
        ("E5 'confirm with a ground test' (STR-14)", lambda: e5(eng, ui)),
        ("L1 level 3 package (STR-14, CERT-02)", lambda: l1(eng)),
        ("Z1 projects as before T24a, bit for bit", lambda: z1(eng)),
        ("A1 API", lambda: a1(eng)),
        ("P1 page run: IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard", lambda: p4(ui)),
        ("K1 nothing reaches out; sources named", k1),
        ("Q1 frozen rows, ADR-028", q1),
        ("U1 T24a unit tests", u1),
        ("H1 results current", lambda: h1(m)),
    ]


def main() -> int:
    eng, ui, m = load("engine.json"), load("ui.json"), load("metrics.json")
    failed = 0
    for label, fn in checks(eng, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        failed += ok is not True
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T24a: FAIL ({failed} failed)" if failed else f"verify_T24a: PASS (engine: {eng['source']}, page: {ui['source']})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
