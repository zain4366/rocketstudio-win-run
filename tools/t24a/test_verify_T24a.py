"""Negative and positive tests of verify_T24a (T24a "Checks first"): every measured check passes data that meets its threshold, refuses data that
misses it by a little, and refuses a missing part and a source nobody named. Made-up inputs only."""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T24a as V  # noqa: E402


def yes(*keys) -> dict:
    return {k: True for k in keys}


def good_eng() -> dict:
    return {
        "source": "cloud",
        "score": {"clauses": [{"id": k, "section": "4.6", "want": 2.0, "got": 2.0} if k not in ("no_reading", "broken_egg") else
                              {"id": k, "section": "4.4", "want": None, "got": None, "why": "x"} for k in V.CLAUSES],
                  "published": [{"source": f"s{i % 2}", "reading_ft": 812, "time_s": 36.5, "want": 14.0, "got": 14.0} for i in range(V.PUBLISHED_MIN)],
                  "finals": [{"want": 11.0, "got": 11.0, "scores_possible": True} for _ in range(V.FINALS_ROWS_MIN)], "rules_hold_an_example": False},
        "distribution": {**yes("runs_same_bits", "scores_same_bits", "other_seed_differs", "reopened_same_bits"), "runs": V.MC_RUNS_MIN, "workers": [1, 3],
                         "numbers": [{"id": f"n{i}", "rel": 0.0} for i in range(V.MC_NUMBERS_MIN)], "best_two_rel": 1e-15, "best_two_triples": 1000},
        "reading": {"sea_level": [{"temperature_c": t, "rel": 0.001} for t in range(5)], "other_fields": [{"elevation_m": z, "off_ft": 0.5} for z in range(5)],
                    "whole_feet": True},
        "rules": {"rows": [{"rule": k, **yes("failing_flagged", "passing_passes", "at_the_limit_passes", "why_said")} for k in V.RULES], "by_hand": list(V.BY_HAND),
                  **yes("whole_design_passes", "without_a_motor_not_a_pass", "without_a_design_not_a_pass"), "in_the_file": [*V.RULES, *V.BY_HAND, *V.SCORING]},
        "year": {"source": {"year": 2027, "edition": "2027, revision 27", "date": "2025-06-16", "url": "https://example.org/x.pdf"}, "read": "2026-12-24",
                 "thresholds": V.THRESHOLDS_MIN, "without_section": [], "without_year_api": [], "without_year_report": [],
                 **yes("check_current_rules_api", "check_current_rules_report", "link_in_report", "own_limit_marked", "own_year_marked")},
        "limits": {**yes("used_at_once", "kept_in_the_project", "one_undo_step", "file_value_takes_it_out", "nothing_stale", "every_limit_editable", "score_uses_own_limits"),
                   "refused": {k: {"refused": True, "changed": False} for k in V.REFUSED_LIMITS}},
        "eggs": {**yes("mass_in_the_rules_range", "size_in_the_rules", "undo_gives_the_file_back", "rule_passes_after", "added_once_only", "no_place_said"),
                 "count": 2, "mass_rel": 0.0, "undo_steps": 1},
        "charge": {"examples": [{"id": f"f{i}", "source": "s", "got": 0.6853, "want": 0.685, "half_last_digit": 0.0005, "full_digits": True} for i in range(2)]
                   + [{"id": f"r{i}", "source": "s", "got": 3.21, "want": 3.2, "half_last_digit": 0.05, "full_digits": False} for i in range(3)], "same_as_recovery": True},
        "target": {"rows": [{"id": f"t{i}", "limited_by": k, "rel": 0.0} for i, k in enumerate(("pressure", "pressure", "pressure", "force", "force", "own"))],
                   **yes("source_named", "bad_values_refused")},
        "pins": {"rows": [{"id": k, "want": "ok" if k == "holds_and_separates" else k, "got": "ok" if k == "holds_and_separates" else k, "why": "x"} for k in V.PIN_CASES],
                 "random_joints": 200, "random_different": 0},
        "vents": {"manual_rule": [{"id": i, "rel": 0.0} for i in range(6)], "manual_table": [{"id": i, "rel": 0.05} for i in range(V.VENT_TABLE_MIN)],
                  "area_rule": [{"id": i, "rel": 0.016} for i in range(3)], **yes("ports_share_the_area", "drill_not_smaller")},
        "label": {**yes(*V.LABELLED), "text": V.LABEL},
        "packs": {"rows": [{"kind": k, **yes("in_the_pack", "in_the_contents", "source_named", "ground_test_lines"), "numbers": 10, "numbers_different": 0} for k in V.PACK_KINDS],
                  **yes("missing_named_with_link", "link_leads_to_the_tab", "arc_checks_in_the_pack", "arc_checks_not_asked_of_others")},
        "unchanged": {"before_commit": "0" * 40, "rows": [{"case": c, "what": k, "before": "a", "now": "a"} for c in V.EXAMPLES for k in V.UNCHANGED]},
        "api": {**yes(*V.API_FEATURES), "preview_ms": {"answers": 50, "p95": 8.0}},
    }


def good_ui() -> dict:
    return {
        "source": "chrome-cloud", "ids": {i: [{"name": "x", "ok": True}] for i in V.T24A_IDS}, "features": yes(*V.UI_FEATURES),
        "console_errors": 0, "external_requests": 0, "stray_words": 0,
        "page_switch": {t: {"first_ms": 100.0, "later_ms": [50.0] * V.LATER_VISITS_MIN} for t in V.NEW_TABS},
        "contrast": {th: {"samples": V.CONTRAST_SAMPLES_MIN, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for th in V.THEMES},
        "keyboard": {"tabs": {t: {"focusable": 5, "reached": 5} for t in V.NEW_TABS}},
    }


PARTS = {"s1": "score", "s2": "distribution", "s3": "reading", "r1": "rules", "r2": "year", "r3": "limits", "g1": "eggs", "e1": "charge", "e2": "target",
         "e3": "pins", "e4": "vents", "e5": "label", "l1": "packs", "z1": "unchanged", "a1": "api"}
WITH_PAGE = ("r2", "e5")
UI = ("p1", "p2", "p3", "p4")


def ask(name, eng, ui=None):
    fn = getattr(V, name)
    return fn(eng, good_ui() if ui is None else ui) if name in WITH_PAGE else fn(eng)


@pytest.mark.parametrize("name", list(PARTS))
def test_good_engine_numbers_pass(name):
    ok, msg = ask(name, good_eng())
    assert ok is True, msg


@pytest.mark.parametrize("name", list(PARTS))
def test_missing_failed_or_foreign_numbers_fail(name):
    assert ask(name, None)[0] is False
    e = good_eng()
    e["source"] = "somewhere"
    assert ask(name, e)[0] is False
    for bad in (None, {}, {"error": "crashed"}, {"x": 1}):
        e = good_eng()
        e[PARTS[name]] = bad
        assert ask(name, e)[0] is False, bad


def _set(doc, path, value):
    cur = doc
    for p in path[:-1]:
        cur = cur[p]
    if value is KeyError:
        del cur[path[-1]]
    else:
        cur[path[-1]] = value


BAD = [
    ("s1", ("score", "clauses", 1, "got"), 2.01), ("s1", ("score", "clauses", 0), {"id": "x"}), ("s1", ("score", "clauses", 2, "section"), ""),
    ("s1", ("score", "clauses", V.CLAUSES.index("broken_egg"), "got"), 0.0), ("s1", ("score", "clauses", V.CLAUSES.index("no_reading"), "why"), ""),
    ("s1", ("score", "published", 0, "got"), 14.04), ("s1", ("score", "published"), []), ("s1", ("score", "finals", 3, "got"), 11.04),
    ("s1", ("score", "finals", 3, "scores_possible"), False), ("s1", ("score", "finals"), []), ("s1", ("score", "rules_hold_an_example"), None),
    ("s2", ("distribution", "scores_same_bits"), False), ("s2", ("distribution", "runs"), V.MC_RUNS_MIN - 1), ("s2", ("distribution", "workers"), [2, 2]),
    ("s2", ("distribution", "numbers", 0, "rel"), 1.1e-12), ("s2", ("distribution", "numbers", 0, "rel"), None), ("s2", ("distribution", "other_seed_differs"), False),
    ("s2", ("distribution", "best_two_rel"), 1e-9), ("s2", ("distribution", "best_two_triples"), 10),
    ("s3", ("reading", "sea_level", 0, "rel"), 0.0021), ("s3", ("reading", "other_fields", 0, "off_ft"), -0.61), ("s3", ("reading", "whole_feet"), False),
    ("s3", ("reading", "other_fields"), []),
    ("r1", ("rules", "rows", 0, "failing_flagged"), False), ("r1", ("rules", "rows", 9, "at_the_limit_passes"), False), ("r1", ("rules", "by_hand"), []),
    ("r1", ("rules", "without_a_motor_not_a_pass"), False), ("r1", ("rules", "in_the_file"), list(V.RULES)),
    ("r2", ("year", "source", "year"), 2026), ("r2", ("year", "source", "url"), "www"), ("r2", ("year", "without_year_report"), ["eggs"]),
    ("r2", ("year", "thresholds"), V.THRESHOLDS_MIN - 1), ("r2", ("year", "own_limit_marked"), False), ("r2", ("year", "read"), "today"),
    ("r3", ("limits", "one_undo_step"), False), ("r3", ("limits", "refused", "text", "changed"), True), ("r3", ("limits", "refused", "min_above_max"), KeyError),
    ("r3", ("limits", "nothing_stale"), False),
    ("g1", ("eggs", "count"), 1), ("g1", ("eggs", "mass_rel"), 1e-9), ("g1", ("eggs", "undo_steps"), 2), ("g1", ("eggs", "undo_gives_the_file_back"), False),
    ("e1", ("charge", "examples", 0, "got"), 0.6920), ("e1", ("charge", "examples", 2, "got"), 3.26), ("e1", ("charge", "examples", 0, "full_digits"), False),
    ("e1", ("charge", "same_as_recovery"), False), ("e1", ("charge", "examples", 1, "source"), " "), ("e1", ("charge", "examples", 2, "got"), None),
    ("e2", ("target", "rows", 0, "rel"), 1.1e-9), ("e2", ("target", "rows", 5, "limited_by"), "force"), ("e2", ("target", "source_named"), False),
    ("e3", ("pins", "rows", 1, "got"), "ok"), ("e3", ("pins", "rows", 1, "why"), ""), ("e3", ("pins", "random_different"), 1), ("e3", ("pins", "random_joints"), 199),
    ("e4", ("vents", "manual_rule", 0, "rel"), 1e-6), ("e4", ("vents", "manual_table", 0, "rel"), 0.081), ("e4", ("vents", "area_rule", 0, "rel"), -0.021),
    ("e4", ("vents", "ports_share_the_area"), False), ("e4", ("vents", "drill_not_smaller"), None),
    ("e5", ("label", "l3_package_pdf"), False), ("e5", ("label", "text"), "estimate"),
    ("l1", ("packs", "rows", 0, "numbers_different"), 1), ("l1", ("packs", "rows", 0, "numbers"), 9), ("l1", ("packs", "rows", 1, "in_the_contents"), False),
    ("l1", ("packs", "missing_named_with_link"), False), ("l1", ("packs", "arc_checks_not_asked_of_others"), False),
    ("z1", ("unchanged", "rows", 0, "now"), "b"), ("z1", ("unchanged", "rows"), []), ("z1", ("unchanged", "before_commit"), "abc"),
    ("a1", ("api", "arc_state"), False), ("a1", ("api", "preview_ms", "p95"), 50.1), ("a1", ("api", "preview_ms", "answers"), 10),
]


@pytest.mark.parametrize("name,path,value", BAD, ids=[f"{n}-{'.'.join(str(x) for x in p)}-{i}" for i, (n, p, _) in enumerate(BAD)])
def test_a_miss_fails(name, path, value):
    e = good_eng()
    _set(e, path, value)
    ok, msg = ask(name, e)
    assert ok is False and msg


def test_every_engine_check_has_a_bad_case():
    assert {b[0] for b in BAD} == set(PARTS)


@pytest.mark.parametrize("name,feature", [("r2", "arc_check_current_rules"), ("e5", "charges_label")])
def test_checks_that_need_the_page_too(name, feature):
    u = good_ui()
    u["features"][feature] = False
    assert ask(name, good_eng(), u)[0] is False
    assert ask(name, good_eng(), {})[0] is False


@pytest.mark.parametrize("name", UI)
def test_page_checks(name):
    fn = getattr(V, name)
    assert fn(good_ui())[0] is True
    assert fn(None)[0] is False
    u = good_ui()
    u["source"] = "elsewhere"
    assert fn(u)[0] is False
    u = good_ui()
    u["error"] = "stopped"
    assert fn(u)[0] is False


BAD_UI = [
    ("p1", ("ids", "UX-CE6"), []), ("p1", ("ids", "CERT-08"), [{"ok": False}]), ("p1", ("features", "arc_score_shown"), False), ("p1", ("console_errors",), 1),
    ("p1", ("external_requests",), None), ("p1", ("stray_words",), 2),
    ("p2", ("page_switch", V.NEW_TABS[0], "first_ms"), 150.0), ("p2", ("page_switch", V.NEW_TABS[1], "later_ms"), [50.0] * 4), ("p2", ("page_switch", V.NEW_TABS[1], "later_ms"), [50.0] * 5 + [151.0]),
    ("p2", ("page_switch", V.NEW_TABS[1]), KeyError),
    ("p3", ("contrast", "dark", "worst_text"), 4.49), ("p3", ("contrast", "light", "worst_line"), 2.9), ("p3", ("contrast", "hc-dark", "samples"), V.CONTRAST_SAMPLES_MIN - 1),
    ("p3", ("contrast", "hc-light", "tabs"), [V.NEW_TABS[0]]),
    ("p4", ("keyboard", "tabs", V.NEW_TABS[0], "reached"), 4), ("p4", ("keyboard", "tabs", V.NEW_TABS[1]), KeyError),
]


@pytest.mark.parametrize("name,path,value", BAD_UI)
def test_a_page_miss_fails(name, path, value):
    u = good_ui()
    _set(u, path, value)
    assert getattr(V, name)(u)[0] is False


def test_nothing_measured_is_a_fail(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(V, "OUT", tmp_path)
    monkeypatch.setattr(V, "load", lambda rel: None)
    monkeypatch.setattr(V, "u1", lambda: (True, "not run here"))
    assert V.main() == 1
    assert "verify_T24a: FAIL" in capsys.readouterr().out


def test_no_connection_from_the_new_code(tmp_path):
    pkg, js, data = tmp_path / "engine" / "rocketstudio", tmp_path / "app" / "ui" / "shell" / "js", tmp_path / "data"
    for base, names in ((pkg, V.NEW_CODE), (js, V.NEW_JS)):
        for n in names:
            (base / n).parent.mkdir(parents=True, exist_ok=True)
            (base / n).write_text("", encoding="utf-8")
    for n in V.NEW_DATA:
        (data / n).parent.mkdir(parents=True, exist_ok=True)
        (data / n).write_text('{"read": "2026-12-24", "source": {"url": "https://example.org"}}', encoding="utf-8")
    assert V.k1(tmp_path)[0] is True
    (pkg / V.NEW_CODE[0]).write_text("import socket\n", encoding="utf-8")
    assert V.k1(tmp_path)[0] is False
    (pkg / V.NEW_CODE[0]).write_text("", encoding="utf-8")
    (js / V.NEW_JS[0]).write_text("const u = 'https://example.org/x';", encoding="utf-8")
    assert V.k1(tmp_path)[0] is False
    (js / V.NEW_JS[0]).write_text("", encoding="utf-8")
    (data / V.NEW_DATA[0]).write_text('{"read": "2026-12-24"}', encoding="utf-8")
    assert V.k1(tmp_path)[0] is False


def test_frozen_rows(tmp_path):
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    (tmp_path / "PLAN.md").write_text("\n".join(f"| {r} | x *(frozen at T24a)* |" for r in V.PLAN_ROWS), encoding="utf-8")
    (tmp_path / "UI_SPEC.md").write_text("\n".join(f"| 2026-12-24 · T24a | {i} |" for i in V.UI_ROWS), encoding="utf-8")
    (tmp_path / "docs" / "adr" / "ADR-028-x.md").write_text("### FR-T24a-01: x\n", encoding="utf-8")
    assert V.q1(tmp_path)[0] is True
    (tmp_path / "PLAN.md").write_text("| Vent holes (STR-14) | proposed |", encoding="utf-8")
    assert V.q1(tmp_path)[0] is False


def test_every_check_is_listed_once():
    labels = [x[0].split()[0] for x in V.checks(None, None, None)]
    assert len(labels) == len(set(labels)) == 23
    assert set(re.findall(r"^  ([A-Z]\d) ", V.__doc__, re.M)) == set(labels)


def test_good_numbers_are_not_changed_by_the_checks():
    e, u = good_eng(), good_ui()
    e2, u2 = copy.deepcopy(e), copy.deepcopy(u)
    for n in PARTS:
        ask(n, e, u)
    for n in UI:
        getattr(V, n)(u)
    assert e == e2 and u == u2
