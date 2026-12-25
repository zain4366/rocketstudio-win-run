"""Negative and positive tests of verify_T23a (T23a "Checks first"): every measured check passes data that meets its threshold, refuses data that
misses it by a little, refuses a missing part and a source nobody named, and an open check is never called a pass. Made-up inputs only."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T23a as V  # noqa: E402


def good_eng() -> dict:
    flown = {k: 100.0 for k in V.FINDER_COMPARED}
    return {
        "source": "cloud",
        "finder": {"rows": [{"motor": f"m{i}", "rocket": f"r{i % 3}", "engine": "6dof", "listed": {k: 104.9 for k in V.FINDER_COMPARED}, "flown": dict(flown),
                             "thrust_weight_rel": 0.0} for i in range(V.FINDER_MOTORS_MIN)]},
        "listing": {"fit": [{"rocket": f"r{i}", "listed": 5, "left_out": 2, "missing": [], "extra": []} for i in range(3)],
                    "cluster": {"count": 3, "mass_rel": 0.0, "thrust_weight_rel": 0.0}, "orders": {k: True for k in V.FINDER_ORDERS},
                    "filters": {k: {"listed": 4, "expected": 4, "removed": 2} for k in V.FINDER_FILTERS}},
        "delay": {"cases": [{"case": c, "delay_s": d, "warning": "why" if V.DELAY_WARNED[c] else None} for c, d in V.DELAY_CASES.items()],
                  "flights": [{"rocket": f"r{i}", "ideal_error_s": 0.0} for i in range(3)], "monte_carlo": {"runs": 60, "sd_s": 0.3, "sd_rel_error": 0.0}},
        "calibration": {"rows": [{"id": f"c{i}", "true_factor": 0.8 + 0.1 * i, "found_factor": (0.8 + 0.1 * i) * 1.009, "apogee_after_rel": 0.001, "through_importer": True}
                                 for i in range(V.CD_CASES_MIN)], "impossible": {"refused": True, "message": "why"}},
        "logbook": {**{k: True for k in ("prediction_kept", "overlay_equal", "photo_equal", "file_equal", "one_undo_each", "log_removed_named")}, "difference_error_m": 0.0},
        "gonogo": {"rows": [{"case": c, "verdict": v, "reasons": [r] if r else [], "guidance": "x"} for c, (v, r) in V.GONOGO_CASES.items()], "connections_tried": 0},
        "ellipse": {"rows": [{"rocket": f"r{i}", "runs": 500, "major_rel": 0.2, "minor_rel": -0.2, "centre_sigma": 0.4} for i in range(2)]},
        "unchanged": {"before_commit": "0" * 40, "rows": [{"case": c, "what": k, "before": "a", "now": "a"} for c in V.EXAMPLES for k in ("input_hash", "file", "flight_3dof")]},
        "speed": {"seconds_per_motor": 0.2, "motors": 20},
        "api": {k: True for k in V.API_FEATURES},
    }


def good_lib() -> dict:
    return {"source": "github-windows", "motors": 1000, "origin": "downloaded", "connections_tried": 0, "guard_catches": True,
            "rockets": [{"rocket": f"r{i}", "ranked": 9, "fitting": 9, "failed_unexplained": []} for i in range(3)]}


def good_ui() -> dict:
    return {
        "source": "chrome-cloud", "ids": {i: [{"name": "x", "ok": True}] for i in V.T23A_IDS}, "features": {f: True for f in V.UI_FEATURES},
        "console_errors": 0, "external_requests": 0,
        "page_switch": {t: {"first_ms": 100.0, "later_ms": [50.0] * V.LATER_VISITS_MIN} for t in V.NEW_TABS},
        "contrast": {th: {"samples": 200, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for th in V.THEMES},
        "keyboard": {"tabs": {t: {"focusable": 9, "reached": 9} for t in V.NEW_TABS}},
    }


ENG = {"finder": V.f1, "listing": V.f2, "delay": V.d1, "calibration": V.c1, "logbook": V.l1, "gonogo": V.g1, "ellipse": V.g2, "unchanged": V.z1, "speed": V.s1, "api": V.a1}
UI = {"p3": V.p3, "p4": V.p4, "p5": V.p5, "p6": V.p6}


def edited(doc: dict, path: tuple, value):
    d = copy.deepcopy(doc)
    x = d
    for k in path[:-1]:
        x = x[k]
    x[path[-1]] = value
    return d


@pytest.mark.parametrize("part", ENG)
def test_good_engine_numbers_pass(part):
    ok, msg = ENG[part](good_eng())
    assert ok is True, msg


@pytest.mark.parametrize("part", ENG)
def test_a_missing_part_or_an_unnamed_source_never_passes(part):
    g = good_eng()
    assert ENG[part](None)[0] is False
    assert ENG[part]({k: v for k, v in g.items() if k != part})[0] is False
    assert ENG[part]({**g, "source": "dev"})[0] is False
    assert ENG[part]({**g, part: {"error": "boom"}})[0] is False


BAD = [
    ("finder", ("finder", "rows", 3, "listed", "apogee_agl_m"), 105.1), ("finder", ("finder", "rows", 3, "listed", "max_mach"), None),
    ("finder", ("finder", "rows", 3, "engine"), "3dof"), ("finder", ("finder", "rows", 3, "motor"), "m4"), ("finder", ("finder", "rows", 0, "thrust_weight_rel"), 1e-6),
    ("listing", ("listing", "fit", 0, "missing"), ["x"]), ("listing", ("listing", "fit", 0, "extra"), ["x"]), ("listing", ("listing", "fit", 0, "left_out"), 0),
    ("listing", ("listing", "cluster", "count"), 1), ("listing", ("listing", "orders", "max_mach"), False), ("listing", ("listing", "filters", "certified", "listed"), 5),
    ("listing", ("listing", "filters", "availability", "removed"), 0),
    ("delay", ("delay", "cases", 1, "delay_s"), 7.0), ("delay", ("delay", "cases", 3, "warning"), None), ("delay", ("delay", "cases", 7, "delay_s"), 0.0),
    ("delay", ("delay", "flights", 0, "ideal_error_s"), 1e-3), ("delay", ("delay", "monte_carlo", "sd_rel_error"), 0.01),
    ("calibration", ("calibration", "rows", 0, "found_factor"), 0.8 * 1.011), ("calibration", ("calibration", "rows", 0, "apogee_after_rel"), 0.003),
    ("calibration", ("calibration", "rows", 0, "through_importer"), False), ("calibration", ("calibration", "impossible", "refused"), False),
    ("logbook", ("logbook", "photo_equal"), False), ("logbook", ("logbook", "prediction_kept"), None), ("logbook", ("logbook", "difference_error_m"), 0.01),
    ("gonogo", ("gonogo", "rows", 1, "verdict"), "caution"), ("gonogo", ("gonogo", "rows", 0, "reasons"), ["ceiling"]), ("gonogo", ("gonogo", "rows", 2, "reasons"), ["surface_wind"]),
    ("gonogo", ("gonogo", "connections_tried"), 1), ("gonogo", ("gonogo", "rows", 0, "guidance"), ""),
    ("ellipse", ("ellipse", "rows", 0, "major_rel"), 0.26), ("ellipse", ("ellipse", "rows", 0, "centre_sigma"), 0.6), ("ellipse", ("ellipse", "rows", 0, "runs"), 100),
    ("unchanged", ("unchanged", "rows", 4, "now"), "b"), ("unchanged", ("unchanged", "before_commit"), "main"),
    ("speed", ("speed", "seconds_per_motor"), 0.26), ("speed", ("speed", "seconds_per_motor"), 0.0), ("api", ("api", "delay"), False)]


@pytest.mark.parametrize("part,path,value", BAD)
def test_numbers_that_miss_by_a_little_fail(part, path, value):
    assert ENG[part](edited(good_eng(), path, value))[0] is False


def test_the_library_check_is_open_without_a_file_and_strict_with_one():
    assert V.f3(None)[0] is V.OPEN
    assert V.f3(good_lib())[0] is True
    for path, value in ((("motors",), 999), (("source",), "cloud"), (("connections_tried",), 1), (("connections_tried",), None), (("guard_catches",), False),
                        (("rockets", 0, "ranked"), 8), (("rockets", 0, "failed_unexplained"), ["k"])):
        assert V.f3(edited(good_lib(), path, value))[0] is False, path


@pytest.mark.parametrize("name", UI)
def test_page_checks(name):
    assert UI[name](good_ui())[0] is True
    assert UI[name](None)[0] is False
    assert UI[name]({**good_ui(), "source": "dev"})[0] is False
    assert UI[name]({**good_ui(), "error": "boom"})[0] is False


@pytest.mark.parametrize("name,path,value", [
    ("p3", ("ids", "MOT-05"), []), ("p3", ("ids", "UX-GN1"), [{"name": "x", "ok": False}]), ("p3", ("features", "gonogo_no_go"), None), ("p3", ("console_errors",), 1),
    ("p3", ("external_requests",), None), ("p4", ("page_switch", "go-no-go", "first_ms"), 150.0), ("p4", ("page_switch", "go-no-go", "later_ms"), [50.0] * 4),
    ("p5", ("contrast", "light", "worst_text"), 4.49), ("p5", ("contrast", "dark", "worst_line"), 2.9), ("p5", ("contrast", "dark", "tabs"), []),
    ("p6", ("keyboard", "tabs", "motor-library/Finder", "reached"), 8)])
def test_page_numbers_that_miss_fail(name, path, value):
    assert UI[name](edited(good_ui(), path, value))[0] is False


def test_an_open_check_is_counted_and_never_called_a_pass():
    e, u = good_eng(), good_ui()
    assert V.verdict([("F1 a", True, ""), ("F3 b", V.OPEN, "")], e, u) == ("verify_T23a: PASS, 1 checks open: F3 (engine: cloud, page: chrome-cloud)", 0)
    assert V.verdict([("F1 a", False, ""), ("F3 b", V.OPEN, "")], e, u)[1] == 1
    assert V.verdict([("F1 a", None, "")], e, u)[1] == 1
    assert V.verdict([("F1 a", True, "")], e, u)[0].startswith("verify_T23a: PASS (")
