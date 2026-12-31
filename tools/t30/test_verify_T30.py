"""Negative and positive tests of verify_T30 (T30 "Checks first"): every measured check passes data that meets its threshold, refuses data that misses it by a little,
refuses a missing part and a source nobody named. Made-up inputs only."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T30 as V  # noqa: E402

HASH = "c" * 64


def gradient(project: str, name: str) -> dict:
    return {"project": project, "input": name, "size": 0.1,
            "outputs": {k: {"value": 100.0, "gradient": 50.0, "central": 50.0 * (1 + 0.99e-4), "complex_step": 50.0 * (1 - 0.99e-8)} for k in V.OUTPUTS}}


def case(name: str, goal: str) -> dict:
    s = 1.0 if goal == "max" else -1.0
    common = {"constraints": [{"key": "stability_cal", "min": 1.5, "max": None, "value": 1.5 * (1 - 0.9e-3)}], "variables": [{"id": "a", "value": 0.2, "min": 0.1, "max": 0.2}]}
    return {"case": name, "goal": goal, "before": 100.0 - s * 10, "gradient": {"value": 100.0 * (1 - s * 0.0049), "rockets": 9, "seconds": 30.0, **copy.deepcopy(common)}, "derivative_free": {"value": 100.0, "rockets": 30, "seconds": 6.0, **copy.deepcopy(common)}}


@pytest.fixture(scope="module")
def engine() -> dict:
    unchanged = [{"case": f"{k}: {i}", "what": "result", "before": "a", "now": "a"} for k in V.OLD_RESULTS for i in range(2)] + [{"case": c, "what": w, "before": "b", "now": "b"} for c in V.OLD_EXAMPLES for w in ("input_hash", "file")]
    wide = [{"input": i, "output": k, "size": 0.1, "value": 100.0, "gradient": 50.0} for i in V.MOTOR_INPUTS for k in V.FREE_OUTPUTS]
    even = {"step": V.FREE_STEP, "points": [600], "points_up": [600], "points_down": [600]}
    tries = [{**even, "input": i} for i in V.MOTOR_INPUTS[1:]] + [{**even, "input": V.MOTOR_INPUTS[0], "points_up": [601]}, {**even, "input": V.MOTOR_INPUTS[0], "step": V.FREE_STEP / 2}]
    applied = {"case": "a", "changed": True, "undone_bytes_equal": True, "redone_bytes_equal": True, "undo_steps": 1, "numbers": {"apogee_m": [100.0, 100.0 * (1 + 0.9e-9)]}}
    return {"source": "cloud", "code_hash": HASH,
            "gradients": {"rows": [gradient(p, i) for p, names in V.INPUTS.items() for i in names]},
            "same_values": {"rows": [{"project": p, "output": k, "run": 1.0 + 0.9e-12, "flight": 1.0} for p in V.SAME_PROJECTS for k in V.OUTPUTS]},
            "free_solver": {"step": V.FREE_STEP, "tries": tries, "rows": [{**r, "step": tries[-1]["step"] if r["input"] == V.MOTOR_INPUTS[0] else V.FREE_STEP, "quotient": 50.0 * (1 + 0.99e-3)} for r in wide]},
            "ranges": {"step": V.RANGES_STEP, "rows": [{**r, "quotient": 50.0 / 1.14} for r in wide]},
            "table_time": {"rows": [{"project": p, "inputs": 80, "seconds": 59.0} for p in V.INPUTS]},
            "ballast": {"target_m": 600.0, "apogee_before_m": 750.0, "rows": [{"method": m, "ballast_kg": 0.1, "apogee_flown_m": 602.9} for m in V.METHODS]},
            "optimisers": {"cases": [case("a", "max"), case("b", "max"), case("c", "min")]},
            "motor_choice": {"chosen": "m2", "rows": [{"motor": f"m{i}", "best_alone": float(i)} for i in range(3)]},
            "best_of": {"rows": [{"pair": f"p{i}", "of": 2.549, "sweep_of": 2.5, "sweep_at_edge": False} for i in range(4)]},
            "best_expansion": {"rows": [{"case": f"e{i}", "eps": 8.0, "exit_pressure_Pa": 101325.0 * 1.019, "ambient_pressure_Pa": 101325.0} for i in range(2)]},
            "coupled": {"rows": [{"engine": n, "apogee_m": 995.1, "grid_apogee_m": 1000.0, "grid_points": 12} for n in V.COUPLED_ENGINES]},
            "apply": {"rows": [{**copy.deepcopy(applied), "what": w} for w in ("rocket", "engine")]},
            "api": {f: True for f in V.API_FEATURES}, "golden": {"cases": [{"id": c, "status": "pass"} for c in V.GOLDEN_CASES]}, "unchanged": {"before_commit": "a" * 40, "rows": unchanged}}


@pytest.fixture(scope="module")
def page() -> dict:
    rows = [{"which": w, "what": f"d{i}", "size_m": 0.1, "drawn_px": 100.9, "changed": w == "after" and i == 0} for w in ("before", "after") for i in range(3)]
    return {"source": "chrome-cloud", "ids": {i: [{"name": "n", "ok": True}] for i in V.T30_IDS}, "features": {f: True for f in V.UI_FEATURES}, "console_errors": 0, "external_requests": 0, "stray_words": 0,
            "page_switch": {k: {"first_ms": 80.0, "later_ms": [30.0] * V.LATER_VISITS_MIN} for k in V.NEW_TABS}, "while_running": {"switch_ms": [100.0] * V.LATER_VISITS_MIN},
            "contrast": {t: {"samples": 200, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for t in V.THEMES}, "keyboard": {"tabs": {k: {"focusable": 9, "reached": 9} for k in V.NEW_TABS}},
            "windows": {w: {k: {"sideways_px": 0, "cut_off": []} for k in V.NEW_TABS} for w in V.WINDOWS}, "scale": {"px_per_m": 1000.0, "rows": rows}}


SIZES = {"source": "github-windows", "sidecar_bytes": 699e6, "installer_bytes": 299e6, "optimiser_in_build": True, "packages_as_before": True}
ENGINE = {"gradients": V.g1, "same_values": V.g3, "free_solver": V.g4, "ranges": V.g5, "table_time": V.g6, "ballast": V.o1, "optimisers": V.o2, "motor_choice": V.o3, "best_of": V.e1, "best_expansion": V.e2, "coupled": V.e3, "apply": V.d1,
          "api": V.a1, "golden": V.v1, "unchanged": V.z1}
PAGE = {"features": V.p1, "page_switch": V.p2, "while_running": V.p2, "contrast": V.p3, "keyboard": V.p4, "windows": V.p5, "scale": V.p6}


def _set(d, path, value):
    d = copy.deepcopy(d)
    at = d
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = value(at[path[-1]]) if callable(value) else value
    return d


def test_the_relative_error_of_a_derivative():
    assert V.off(1.0, 1.0, 0.1, 100.0) == 0.0 and V.off(0.0, 0.0, 0.1, 100.0) == 0.0
    assert V.off(1.01, 1.0, 0.1, 100.0) == pytest.approx(0.01)
    assert V.off(1e-9, 0.0, 0.1, 100.0) == pytest.approx(1e-6)          # a whole input of 0.1 would move the output by 1e-10 of 100: nothing
    for bad in ((None, 1.0, 0.1, 1.0), (1.0, None, 0.1, 1.0), (1.0, 1.0, 0.0, 1.0), (1.0, 1.0, 0.1, None)):
        assert not V.off(*bad) <= 1.0


def test_every_project_has_its_named_inputs():
    assert all(len(set(v)) >= V.INPUTS_MIN for v in V.INPUTS.values()) and len(V.INPUTS) == 3 and len(V.MOTOR_INPUTS) >= 6


@pytest.mark.parametrize("part", ENGINE)
def test_good_measurements_pass_and_missing_ones_do_not(engine, part):
    ok, msg = ENGINE[part](engine)
    assert ok is True, msg
    for bad in (None, {}, {**engine, "source": "dev"}, {k: v for k, v in engine.items() if k != part}, {**engine, part: {"error": "x"}}):
        assert ENGINE[part](bad)[0] is not True


def test_the_complex_step_and_the_sizes(engine):
    assert V.g2(engine)[0] is True and V.s1(SIZES)[0] is True
    for bad in (None, {**SIZES, "source": "cloud"}, {**SIZES, "sidecar_bytes": 701e6}, {**SIZES, "installer_bytes": 301e6}, {**SIZES, "optimiser_in_build": False}, {**SIZES, "packages_as_before": None}, {**SIZES, "sidecar_bytes": None}):
        assert V.s1(bad)[0] is not True


@pytest.mark.parametrize("part", PAGE)
def test_a_good_page_run_passes_and_a_missing_one_does_not(page, part):
    ok, msg = PAGE[part](page)
    assert ok is True, msg
    for bad in (None, {**page, "source": "dev"}, {**page, "error": "x"}, {k: v for k, v in page.items() if k != part}):
        assert PAGE[part](bad)[0] is not True


K = V.OUTPUTS[0]


@pytest.mark.parametrize("check,path,value", [
    (V.g1, ("gradients", "rows", 0, "outputs", K, "central"), 50.0 * (1 + 1.01e-4)), (V.g1, ("gradients", "rows", 59, "outputs", K, "central"), None), (V.g1, ("gradients", "rows"), lambda r: r[1:]), (V.g1, ("gradients", "rows", 3, "outputs"), {}),
    (V.g2, ("gradients", "rows", 0, "outputs", K, "complex_step"), 50.0 * (1 + 1.01e-8)), (V.g2, ("gradients", "rows", 7, "outputs", K, "gradient"), 0.0),
    (V.g3, ("same_values", "rows", 0, "run"), 1.0 + 2e-12), (V.g3, ("same_values", "rows"), lambda r: r[1:]), (V.g3, ("same_values", "rows", 0, "flight"), None),
    (V.g4, ("free_solver", "rows", 0, "quotient"), 50.0 * 1.0011), (V.g4, ("free_solver", "step"), 5e-3), (V.g4, ("free_solver", "rows"), lambda r: r[1:]), (V.g4, ("free_solver", "tries"), []), (V.g4, ("free_solver", "tries", 0, "points_down"), [599]),
    (V.g4, ("free_solver", "tries", 0, "step"), 5e-4), (V.g4, ("free_solver", "tries", -2, "points_up"), [600]), (V.g4, ("free_solver", "tries", -1, "points_up"), [601]), (V.g4, ("free_solver", "rows", 0, "step"), V.FREE_STEP), (V.g4, ("free_solver", "rows", 3, "step"), 5e-4),
    (V.g5, ("ranges", "rows", 0, "quotient"), 50.0 / 1.2), (V.g5, ("ranges", "step"), None),
    (V.g6, ("table_time", "rows", 0, "seconds"), 61.0), (V.g6, ("table_time", "rows", 0, "inputs"), 59), (V.g6, ("table_time", "rows"), lambda r: r[1:]),
    (V.o1, ("ballast", "rows", 0, "apogee_flown_m"), 603.1), (V.o1, ("ballast", "rows", 1, "ballast_kg"), 0.0), (V.o1, ("ballast", "rows"), lambda r: r[:1]), (V.o1, ("ballast", "apogee_before_m"), 610.0),
    (V.o2, ("optimisers", "cases", 0, "gradient", "value"), 99.4), (V.o2, ("optimisers", "cases", 2, "gradient", "value"), 100.6), (V.o2, ("optimisers", "cases", 0, "gradient", "rockets"), 30), (V.o2, ("optimisers", "cases"), lambda r: r[:2]), (V.o2, ("optimisers", "cases", 0, "before"), 99.9),
    (V.o3, ("optimisers", "cases", 0, "gradient", "constraints", 0, "value"), 1.498), (V.o3, ("optimisers", "cases", 1, "derivative_free", "variables", 0, "value"), 0.2000001), (V.o3, ("optimisers", "cases", 1, "derivative_free", "constraints"), []), (V.o3, ("motor_choice", "chosen"), "m1"), (V.o3, ("motor_choice", "rows"), lambda r: r[1:]),
    (V.o3, ("optimisers", "cases"), lambda r: [{**c, **{m: {**c[m], "constraints": [{**c[m]["constraints"][0], "value": 2.0}]} for m in V.METHODS}} for c in r]),
    (V.e1, ("best_of", "rows", 0, "of"), 2.551), (V.e1, ("best_of", "rows", 0, "sweep_at_edge"), True), (V.e1, ("best_of", "rows"), lambda r: r[1:]), (V.e2, ("best_expansion", "rows", 0, "exit_pressure_Pa"), 101325.0 * 1.021), (V.e2, ("best_expansion", "rows"), lambda r: r[1:]),
    (V.e3, ("coupled", "rows", 0, "apogee_m"), 994.9), (V.e3, ("coupled", "rows", 0, "grid_points"), 11), (V.e3, ("coupled", "rows"), lambda r: r[1:]),
    (V.d1, ("apply", "rows", 0, "undone_bytes_equal"), False), (V.d1, ("apply", "rows", 1, "undo_steps"), 2), (V.d1, ("apply", "rows", 0, "numbers"), {}), (V.d1, ("apply", "rows", 0, "numbers", "apogee_m"), [100.0, 100.0 * (1 + 2e-9)]), (V.d1, ("apply", "rows"), lambda r: r[1:]),
    (V.a1, ("api", V.API_FEATURES[0]), "no"), (V.v1, ("golden", "cases", 0, "status"), "fail"), (V.z1, ("unchanged", "rows", 0, "now"), "x"), (V.z1, ("unchanged", "rows"), lambda r: r[:-1]), (V.z1, ("unchanged", "before_commit"), "main")])
def test_a_measurement_that_misses_its_limit_fails(engine, check, path, value):
    assert check(_set(engine, path, value))[0] is not True


@pytest.mark.parametrize("check,path,value", [
    (V.p1, ("ids", "UX-OP1"), []), (V.p1, ("ids", "UX-OP1"), [{"name": "n", "ok": False}]), (V.p1, ("features", V.UI_FEATURES[0]), None), (V.p1, ("console_errors",), 1), (V.p1, ("stray_words",), None),
    (V.p2, ("page_switch", V.NEW_TABS[0], "first_ms"), 151.0), (V.p2, ("page_switch", V.NEW_TABS[1], "later_ms"), [30.0]), (V.p2, ("while_running", "switch_ms"), [151.0] * 5),
    (V.p3, ("contrast", "dark", "worst_text"), 4.4), (V.p3, ("contrast", "light", "worst_line"), 2.9), (V.p3, ("contrast", "light", "samples"), 39), (V.p3, ("contrast", "hc-dark", "tabs"), []),
    (V.p4, ("keyboard", "tabs", V.NEW_TABS[0], "reached"), 8), (V.p5, ("windows", V.WINDOWS[0], V.NEW_TABS[0], "sideways_px"), 1), (V.p5, ("windows", V.WINDOWS[2], V.NEW_TABS[1], "cut_off"), ["x"]),
    (V.p6, ("scale", "rows", 0, "drawn_px"), 101.1), (V.p6, ("scale", "rows"), lambda r: r[:5]), (V.p6, ("scale", "rows", 3, "changed"), False), (V.p6, ("scale", "px_per_m"), None)])
def test_a_page_run_that_misses_its_limit_fails(page, check, path, value):
    assert check(_set(page, path, value))[0] is not True


def test_repository_checks_refuse_an_empty_repository(tmp_path):
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    (tmp_path / "engine" / "rocketstudio").mkdir(parents=True)
    for f in ("PLAN.md", "UI_SPEC.md"):
        (tmp_path / f).write_text("nothing\n", encoding="utf-8")
    assert V.k1(tmp_path)[0] is not True and V.q1(tmp_path)[0] is not True


def test_a_network_module_and_an_address_are_found(tmp_path):
    for rel in V.NEW_CODE:
        f = tmp_path / "engine" / "rocketstudio" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("import math\n", encoding="utf-8")
    for rel in V.NEW_JS:
        f = tmp_path / "app" / "ui" / "shell" / "js" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("export const a = 1;\n", encoding="utf-8")
    assert V.k1(tmp_path)[0] is True
    (tmp_path / "engine" / "rocketstudio" / V.NEW_CODE[0]).write_text("import urllib.request\n", encoding="utf-8")
    assert V.k1(tmp_path)[0] is not True
    (tmp_path / "engine" / "rocketstudio" / V.NEW_CODE[0]).write_text("import math\n", encoding="utf-8")
    (tmp_path / "app" / "ui" / "shell" / "js" / V.NEW_JS[0]).write_text("fetch('https://example.org/x')\n", encoding="utf-8")
    assert V.k1(tmp_path)[0] is not True


def test_no_results_at_all_fail_every_measured_check():
    for label, fn in V.checks(None, None, None, None):
        if label[0] in "GOEDSAVZP" or label.startswith("H1"):
            assert fn()[0] is not True, label
