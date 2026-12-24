"""Negative and positive tests of verify_T21a (T21a "Checks first"): every measured check passes data that meets its threshold, refuses data that
misses it by a little, refuses a missing part and a source nobody named. Made-up inputs only."""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T21a as V  # noqa: E402


def points(n: int, g: float = 1.2) -> list:
    return [[r, g, V.subsonic_mach(r, g) * 1.0009] for r in (1.05 + 0.1 * i for i in range(n))]


def good_eng() -> dict:
    return {
        "source": "cloud",
        "same": {"rows": [{"motor": f"m{i}", "kinds": list(V.SAME_KINDS), "entered_per_segment_identical": True, "segments": 3, "groups": 3, "compared": 60,
                           "worst_rel": 9e-10, "worst_what": "pc_Pa"} for i in range(V.SAME_MOTORS_MIN)]},
        "stack": {"rows": [{"case": c, "propellants": 2, "rel": {k: 0.0049 for k in V.STACK_COMPARED}} for c in V.STACK_CASES]},
        "balance": {"rows": [{"motor": f"m{i}", "impulse_shares_rel": 0.0, "mass_shares_rel": 1e-12, "kn_shares_rel": 0.0, "segment_mass_worst_rel": 0.001, "outflow_rel": -0.004}
                             for i in range(V.MIXED_MOTORS_MIN)]},
        "convergence": {"rows": [{"motor": f"m{i}", "steps": [500, 1000], "impulse_rel": -0.0001} for i in range(V.MIXED_MOTORS_MIN)]},
        "mach": {"rows": [{"motor": f"m{i}", "segment": 1, "mixed": i == 0, "points": points(40)} for i in range(V.MACH_MOTORS_MIN)],
                 "published": [{"mach": m, "gamma": g, "area_ratio": V.area_ratio(m, g)} for m, g, _ in V.PUBLISHED_MACH]},
        "alert": {"rows": [{"case": c, "level": lv, "segment_ok": True, "time_ok": True, "text": "x"} for c, lv in V.MACH_CASES.items()],
                  "defaults": dict(V.MACH_LIMITS), "source": "C. E. Rogers, 2005", "raised_limit_clears": True, "lowered_limit_raises": True, "switched_off": True,
                  "result_stays_current": True, "stored_only_when_changed": True, "labelled_guidance": True},
        "downstream": {k: True for k in V.DOWNSTREAM},
        "golden": {"rows": [{"case": c, "status": "pass"} for c in V.GOLDEN_CASES]},
        "unchanged": {"before_commit": "0" * 40, "rows": [{"case": f"m{i}", "what": "solid", "before": "a", "now": "a"} for i in range(V.BEFORE_MOTORS_MIN)]
                      + [{"case": c, "what": k, "before": "a", "now": "a"} for c in V.EXAMPLES for k in ("input_hash", "file")]},
        "speed": {"mixed_solve_s": 4.9, "segments": 4, "propellants": 2, "runs": 3},
        "api": {k: True for k in V.API_FEATURES},
    }


def good_om() -> dict:
    return {"source": "github-windows-openmotor", "openmotor_commit": "abc", "bundled": False,
            "motors": [{"file": f, "rel": {"pc_max": 0.029, "it": -0.019, "burn_time": 0.029}, "openmotor_errors": []} for f in V.OPENMOTOR_FILES]}


def good_ui() -> dict:
    return {
        "source": "chrome-cloud", "ids": {i: [{"name": "x", "ok": True}] for i in V.T21A_IDS}, "features": {f: True for f in V.UI_FEATURES},
        "console_errors": 0, "external_requests": 0,
        "page_switch": {t: {"first_ms": 100.0, "later_ms": [50.0] * V.LATER_VISITS_MIN} for t in V.TABS},
        "contrast": {th: {"samples": 200, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.TABS)} for th in V.THEMES},
        "keyboard": {"tabs": {t: {"focusable": 9, "reached": 9} for t in V.TABS}},
    }


ENG = {"same": V.s1, "stack": V.s2, "balance": V.s3, "convergence": V.s4, "mach": V.m1, "alert": V.m2, "downstream": V.d1, "golden": V.v1, "unchanged": V.z1, "speed": V.p1,
       "api": V.a1}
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
    ("same", ("same", "rows", 1, "worst_rel"), 1.1e-9), ("same", ("same", "rows", 1, "worst_rel"), None), ("same", ("same", "rows", 1, "entered_per_segment_identical"), False),
    ("same", ("same", "rows", 1, "groups"), 1), ("same", ("same", "rows", 1, "compared"), 5),
    ("stack", ("stack", "rows", 0, "rel", "burnout_s"), 0.0051), ("stack", ("stack", "rows", 2, "case"), "x"), ("stack", ("stack", "rows", 0, "propellants"), 1),
    ("balance", ("balance", "rows", 0, "impulse_shares_rel"), 1e-8), ("balance", ("balance", "rows", 0, "segment_mass_worst_rel"), 0.0051), ("balance", ("balance", "rows", 0, "outflow_rel"), None),
    ("convergence", ("convergence", "rows", 0, "impulse_rel"), 0.0025), ("convergence", ("convergence", "rows", 0, "steps"), [100, 200]),
    ("mach", ("mach", "rows", 0, "points", 3, 2), 0.5), ("mach", ("mach", "rows", 0, "mixed"), False), ("mach", ("mach", "published", 0, "area_ratio"), 1.35),
    ("alert", ("alert", "rows", 1, "level"), "strong"), ("alert", ("alert", "rows", 2, "segment_ok"), False), ("alert", ("alert", "defaults", "warn_above"), 0.55),
    ("alert", ("alert", "source"), ""), ("alert", ("alert", "result_stays_current"), False),
    ("downstream", ("downstream", "monte_carlo_nominal"), False), ("golden", ("golden", "rows", 0, "status"), "fail"),
    ("unchanged", ("unchanged", "rows", 4, "now"), "b"), ("unchanged", ("unchanged", "before_commit"), "main"),
    ("speed", ("speed", "mixed_solve_s"), 5.1), ("speed", ("speed", "runs"), 1), ("api", ("api", "port_flow"), False)]


@pytest.mark.parametrize("part,path,value", BAD)
def test_numbers_that_miss_by_a_little_fail(part, path, value):
    assert ENG[part](edited(good_eng(), path, value))[0] is False


def test_a_kind_or_a_motor_too_few_fails():
    g = good_eng()
    for r in g["same"]["rows"]:
        r["kinds"] = [k for k in V.SAME_KINDS if k != "throat_erosion"]
    assert V.s1(g)[0] is False
    assert V.z1(edited(good_eng(), ("unchanged", "rows"), good_eng()["unchanged"]["rows"][3:]))[0] is False


def test_openmotor():
    assert V.o1(good_om())[0] is True
    assert V.o1(None)[0] is False
    for path, value in ((("motors", 0, "rel", "it"), 0.021), (("motors", 0, "rel", "pc_max"), None), (("source",), "dev"), (("bundled",), None), (("openmotor_commit",), ""),
                        (("motors",), good_om()["motors"][1:])):
        assert V.o1(edited(good_om(), path, value))[0] is False, path


def test_the_openmotor_measurement_names_what_the_check_reads():
    spec = importlib.util.spec_from_file_location("t21a_openmotor_join", ROOT / "tools" / "t21a" / "openmotor_join.py")
    openmotor_join = importlib.util.module_from_spec(spec)          # not through sys.path: other tasks' folders have files of the same names
    spec.loader.exec_module(openmotor_join)
    om = {"file": "bates_knsb.ric", "factors": {"delivered_factor": 0.95}, "pc_max_Pa": 4e6, "it_Ns": 900.0, "burn_time_s": 1.5, "propellant_mass_kg": 0.9, "errors": []}
    m = openmotor_join.join({"openmotor_commit": "x", "motors": [om]})["motors"][0]
    assert set(V.OPENMOTOR_TOL) <= set(m["rel"]) and all(isinstance(v, float) for v in m["rel"].values())


@pytest.mark.parametrize("name", UI)
def test_page_checks(name):
    assert UI[name](good_ui())[0] is True
    assert UI[name](None)[0] is False
    assert UI[name]({**good_ui(), "source": "dev"})[0] is False
    assert UI[name]({**good_ui(), "error": "boom"})[0] is False


@pytest.mark.parametrize("name,path,value", [
    ("p3", ("ids", "SOL-15"), []), ("p3", ("ids", "UX-SM7"), [{"name": "x", "ok": False}]), ("p3", ("features", "alert_strong"), None), ("p3", ("console_errors",), 1),
    ("p3", ("external_requests",), None), ("p4", ("page_switch", "solid/Port flow", "first_ms"), 150.0), ("p4", ("page_switch", "solid/Define", "later_ms"), [50.0] * 4),
    ("p5", ("contrast", "light", "worst_text"), 4.49), ("p5", ("contrast", "dark", "worst_line"), 2.9), ("p5", ("contrast", "dark", "tabs"), []),
    ("p6", ("keyboard", "tabs", "solid/Review", "reached"), 8)])
def test_page_numbers_that_miss_fail(name, path, value):
    assert UI[name](edited(good_ui(), path, value))[0] is False


def test_the_area_mach_relation_written_here_gives_the_published_pairs():
    for mach, g, ratio in V.PUBLISHED_MACH:
        assert round(V.area_ratio(mach, g), 2) == ratio
        assert abs(V.subsonic_mach(V.area_ratio(mach, g), g) - mach) < 1e-12


def test_the_last_line_never_calls_a_failure_a_pass():
    e, o, u = good_eng(), good_om(), good_ui()
    assert V.verdict([("S1 a", True, "")], e, o, u) == ("verify_T21a: PASS (engine: cloud, openMotor: github-windows-openmotor, page: chrome-cloud)", 0)
    assert V.verdict([("S1 a", True, ""), ("S2 b", False, "")], e, o, u) == ("verify_T21a: FAIL (1 failed)", 1)
    assert V.verdict([("S1 a", None, "")], e, o, u)[1] == 1
