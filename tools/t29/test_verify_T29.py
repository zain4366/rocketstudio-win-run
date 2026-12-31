"""Negative and positive tests of verify_T29 (T29 "Checks first"): every measured check passes data that meets its threshold, refuses data that misses it by a little,
refuses a missing part and a source nobody named. Made-up inputs only."""

from __future__ import annotations

import math
import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T29 as V  # noqa: E402

HASH = "c" * 64
G = {"solver": "webgpu", "adapter": "a graphics card"}


def port(motor: str, instant: str) -> dict:
    g = 1.2
    return {"motor": motor, "instant": instant, "status": "solved", "verdict": "floor", "mass_balance": 0.0049, "force_balance": -0.0049, "mass_flow_kg_s": 1.0009, "motor_mass_flow_kg_s": 1.0, "gamma": g, "throat_curvature": 1.5,
            "nozzle_total_pressure_Pa": 4e6 / V.kliegel_levine(g, 1.5) * 1.019, "motor_pressure_Pa": 4e6, "core": [{"mach": 0.2 * 0.951, "mach_1d": 0.2}, {"mach": 0.9, "mach_1d": 0.5}]}


SECOND = {(3.0, 1.5): 0.105186, (3.0, 2.0): 0.098552, (3.0, 3.0): 0.089911, (5.0, 2.0): 0.039619, (5.0, 3.0): 0.036651}      # what tools/t29/ogive_exact.py gives, seven seconds each


def second(calibres: float, m: float, shape: str = "ogive") -> float:
    return SECOND[calibres, m] if shape == "ogive" else (V.taylor_maccoll(m, math.degrees(math.atan(0.5 / calibres)), 1.4)[0] - 1) / (0.7 * m * m) * 1.004


@pytest.fixture(autouse=True)
def quick_second_method(monkeypatch):
    monkeypatch.setattr(V, "second_method", second)


@pytest.fixture(scope="module")
def flow() -> dict:
    pm, cones, ogives = [], [], []
    for m, a in V.PM_CASES:
        m2, r = V.after_corner(m, a, 1.4)
        pm.append({"mach": m, "angle_deg": a, "gamma": 1.4, "wall_p_ratio": r * 1.009, "wall_mach": m2 * 0.991, "fan_error": 0.019})
    for m, a in V.CONES:
        r, beta = V.taylor_maccoll(m, a, 1.4)
        cones.append({"mach": m, "half_angle_deg": a, "gamma": 1.4, "surface_p_ratio": r * 1.019, "shock_angle_deg": beta - 0.99, "verdict": "converged"})
    for n, m in V.OGIVES:
        ogives.append({"calibres": n, "mach": m, "gamma": 1.4, "cd": SECOND[n, m] * (0.981 if SECOND[n, m] > V.head_drag(n, m) else 1.019), "verdict": "floor"})
    return {"source": "cloud", "adapter": "a graphics card", "code_hash": HASH, "prandtl_meyer": {**G, "rows": pm}, "cones": {**G, "rows": cones}, "ports": {**G, "rows": [port(m, i) for m in V.MOTORS for i in V.INSTANTS]},
            "culick": {**G, "axial_error": 0.019, "radial_error": -0.029, "pressure_drop_error": 0.029, "length_over_radius": 6.0, "centre_mach": 0.1}, "ogives": {**G, "rows": ogives},
            "subsonic": {**G, "cd": -0.009, "mach": 0.5, "verdict": "floor"}, "f32_f64": {**G, "rows": [{"case": c, "iterations": 100, "largest": 9e-5} for c in V.F32_CASES]},
            "sweep": {**G, "rows": [{"mach": m, "cd_sweep": 0.1004, "cd_alone": 0.1, "verdict": "floor", "verdict_alone": "converged"} for m in (0.5, 0.9, 1.2, 2.0, 3.0)]},
            "memory": {**G, "rows": [{"case": str(i), "estimated_bytes": 1019, "allocated_bytes": 1000} for i in range(3)]},
            "time_estimate": {**G, "rows": [{"case": str(i), "source": s, "estimated_ms_per_iteration": 1.39, "ms_per_iteration": 1.0, "estimated_s": 29.0, "seconds": 10.0} for i, s in enumerate(("solid", "design", "design"))]},
            "rockets": {**G, "rows": [{"rocket": n, "mach": m, "status": "solved", "verdict": "floor", "mass_balance": -0.0049, "cd": 0.1} for n in ("a", "b", "c") for m in (0.5, 1.2, 2.0)]}}


@pytest.fixture(scope="module")
def engine() -> dict:
    unchanged = [{"case": f"{k}: {i}", "what": "result", "before": "a", "now": "a"} for k in V.OLD_RESULTS for i in range(3)] + [{"case": c, "what": w, "before": "b", "now": "b"} for c in V.OLD_EXAMPLES for w in ("input_hash", "file")]
    return {"source": "cloud", "code_hash": HASH, "meshes": {"rows": [{"source": s, "preset": k, "cells": n * 1.049} for s in ("solid", "design") for k, n in V.PRESETS.items()]},
            "drag_table": {"rows": [{"mach": m, "cd": 0.5, "cd_without_body_pressure": 0.4, "cd_body_pressure": 0.1} for m in (0.5, 1.0, 1.5, 2.0)], "build_up_as_before": True, "flight_source_named": True, "ends_held": True, "other_shape_warned": True,
                           "apogee_build_up_m": 1000.0, "apogee_cfd_m": 990.0},
            "api": {f: True for f in V.API_FEATURES}, "golden": {"cases": [{"id": c, "status": "pass"} for c in V.GOLDEN_CASES]}, "unchanged": {"before_commit": "a" * 40, "rows": unchanged}}


@pytest.fixture(scope="module")
def page() -> dict:
    one = {"px_per_m": 1000.0, "rows": [{"what": f"d{i}", "size_m": 0.1, "drawn_px": 100.9} for i in range(3)], "probes": [{"what": f"p{i}", "page": 1.0049, "engine": 1.0} for i in range(3)]}
    return {"source": "chrome-cloud", "ids": {i: [{"name": "n", "ok": True}] for i in V.T29_IDS}, "features": {f: True for f in V.UI_FEATURES}, "console_errors": 0, "external_requests": 0, "stray_words": 0,
            "page_switch": {k: {"first_ms": 80.0, "later_ms": [30.0] * V.LATER_VISITS_MIN} for k in V.NEW_TABS}, "while_running": {"switch_ms": [100.0] * V.LATER_VISITS_MIN},
            "contrast": {t: {"samples": 200, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for t in V.THEMES}, "keyboard": {"tabs": {k: {"focusable": 9, "reached": 9} for k in V.NEW_TABS}},
            "windows": {w: {k: {"sideways_px": 0, "cut_off": []} for k in V.NEW_TABS} for w in V.WINDOWS}, "scale": {"port": one, "body": copy.deepcopy(one)}}


def _set(d, path, value):
    d = copy.deepcopy(d)
    at = d
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = value(at[path[-1]]) if callable(value) else value
    return d


FLOW = {"prandtl_meyer": V.s1, "cones": V.s2, "ports": V.s3, "culick": V.s4, "ogives": V.s5, "subsonic": V.s6, "f32_f64": V.s7, "sweep": V.w1, "time_estimate": V.r2, "rockets": V.b1}
ENGINE = {"drag_table": V.d1, "api": V.a1, "golden": V.v1, "unchanged": V.z1}
PAGE = {"features": V.p1, "page_switch": V.p2, "while_running": V.p2, "contrast": V.p3, "keyboard": V.p4, "windows": V.p5, "scale": V.p6}


def test_the_exact_solutions():
    """NACA Report 1135: nu(2) = 26.38 deg, nu(3) = 49.76 deg; a 10 degree cone at Mach 2: surface pressure coefficient 0.104, shock at 31.2 deg."""
    assert V.prandtl_meyer(2.0, 1.4) == pytest.approx(26.38, abs=0.005) and V.prandtl_meyer(3.0, 1.4) == pytest.approx(49.757, abs=0.005)
    r, beta = V.taylor_maccoll(2.0, 10.0, 1.4)
    assert (r - 1) / (0.7 * 4) == pytest.approx(0.104, abs=0.001) and beta == pytest.approx(31.2, abs=0.05)
    # McCoy's fit for cones against the exact cone pressure: his own statement is 2.5 % for one standard deviation
    for n, m in ((3.0, 2.0), (3.0, 3.0), (5.0, 2.0)):
        exact = (V.taylor_maccoll(m, math.degrees(math.atan(0.5 / n)), 1.4)[0] - 1) / (0.7 * m * m)
        assert V.head_drag(n, m, 0.0) == pytest.approx(exact, rel=0.05)


def test_the_second_method_for_noses_is_tested_itself(flow, monkeypatch):
    """The owner's decision on FR-T29-01: 2 % against a second method, which first has to give the exact answer for cones; McCoy's fit is judged for four noses of five."""
    assert abs(SECOND[V.FIT_OFF] / V.head_drag(*V.FIT_OFF) - 1) > V.OGIVE_CD and all(abs(SECOND[k] / V.head_drag(*k) - 1) <= V.OGIVE_CD for k in V.OGIVES if k != V.FIT_OFF)
    assert "FR-T29-01" in V.s5(flow)[1]
    monkeypatch.setattr(V, "second_method", lambda n, m, shape="ogive": second(n, m, shape) * (1.0 if shape == "ogive" else 1.002))
    assert V.s5(flow)[0] is not True


@pytest.mark.parametrize("part", FLOW)
def test_good_flows_pass_and_missing_ones_do_not(flow, part):
    ok, msg = FLOW[part](flow)
    assert ok is True, msg
    for bad in (None, {}, {**flow, "source": "dev"}, {k: v for k, v in flow.items() if k != part}, {**flow, part: {"error": "x"}}, _set(flow, (part, "solver"), "reference"), _set(flow, (part, "adapter"), "")):
        assert FLOW[part](bad)[0] is not True


def test_ports_against_one_dimensional_numbers(flow):
    ok, msg = V.s8(flow)
    assert ok is True, msg
    for bad in (None, _set(flow, ("ports", "rows", 0, "nozzle_total_pressure_Pa"), lambda x: x * 1.002), _set(flow, ("ports", "rows", 4, "core", 0, "mach"), 0.189), _set(flow, ("ports", "rows"), lambda r: [{**x, "core": []} for x in r])):
        assert V.s8(bad)[0] is not True


@pytest.mark.parametrize("part", ENGINE)
def test_good_measurements_pass_and_missing_ones_do_not(engine, part):
    ok, msg = ENGINE[part](engine)
    assert ok is True, msg
    for bad in (None, {}, {**engine, "source": "dev"}, {k: v for k, v in engine.items() if k != part}, {**engine, part: {"error": "x"}}):
        assert ENGINE[part](bad)[0] is not True


@pytest.mark.parametrize("part", PAGE)
def test_a_good_page_run_passes_and_a_missing_one_does_not(page, part):
    ok, msg = PAGE[part](page)
    assert ok is True, msg
    for bad in (None, {**page, "source": "dev"}, {**page, "error": "x"}, {k: v for k, v in page.items() if k != part}):
        assert PAGE[part](bad)[0] is not True


@pytest.mark.parametrize("check,path,value", [
    (V.s1, ("prandtl_meyer", "rows", 0, "wall_p_ratio"), lambda x: x * 1.002), (V.s1, ("prandtl_meyer", "rows", 1, "wall_mach"), lambda x: x * 0.998), (V.s1, ("prandtl_meyer", "rows", 1, "fan_error"), 0.021), (V.s1, ("prandtl_meyer", "rows"), lambda r: r[:1]),
    (V.s2, ("cones", "rows", 0, "surface_p_ratio"), lambda x: x * 1.002), (V.s2, ("cones", "rows", 1, "shock_angle_deg"), lambda x: x - 0.02), (V.s2, ("cones", "rows", 2, "verdict"), "not_converged"), (V.s2, ("cones", "rows"), lambda r: r[1:]),
    (V.s3, ("ports", "rows", 0, "mass_balance"), 0.0051), (V.s3, ("ports", "rows", 4, "force_balance"), 0.0051), (V.s3, ("ports", "rows", 8, "mass_flow_kg_s"), 1.0011), (V.s3, ("ports", "rows", 3, "verdict"), "not_converged"), (V.s3, ("ports", "rows"), lambda r: r[1:]),
    (V.s4, ("culick", "axial_error"), 0.021), (V.s4, ("culick", "radial_error"), None), (V.s4, ("culick", "pressure_drop_error"), 0.031), (V.s4, ("culick", "length_over_radius"), 4.0), (V.s4, ("culick", "centre_mach"), 0.3),
    (V.s5, ("ogives", "rows", 0, "cd"), lambda x: x * 1.002), (V.s5, ("ogives", "rows", 3, "cd"), lambda x: x * 1.002), (V.s5, ("ogives", "rows", 0, "cd"), 0.105186 * 0.985), (V.s5, ("ogives", "rows", 4, "verdict"), "diverged"), (V.s5, ("ogives", "rows"), lambda r: r[:4]), (V.s5, ("ogives", "rows", 1, "gamma"), 1.3),
    (V.s6, ("subsonic", "cd"), 0.011), (V.s6, ("subsonic", "mach"), 0.1), (V.s6, ("subsonic", "verdict"), "not_converged"), (V.s7, ("f32_f64", "rows", 0, "largest"), 1.1e-4), (V.s7, ("f32_f64", "rows", 1, "iterations"), 99),
    (V.w1, ("sweep", "rows", 0, "cd_sweep"), 0.1011), (V.w1, ("sweep", "rows", 1, "verdict"), "not_converged"), (V.w1, ("sweep", "rows"), lambda r: r[1:]), (V.w1, ("sweep", "rows"), lambda r: [{**x, "mach": 2.0} for x in r]),
    (V.r2, ("time_estimate", "rows", 0, "estimated_ms_per_iteration"), 1.41), (V.r2, ("time_estimate", "rows", 0, "estimated_s"), 30.1), (V.r2, ("time_estimate", "rows"), lambda r: r[1:]),
    (V.b1, ("rockets", "rows", 0, "mass_balance"), 0.0051), (V.b1, ("rockets", "rows", 0, "verdict"), "not_converged"), (V.b1, ("rockets", "rows"), lambda r: r[:6]), (V.b1, ("rockets", "rows"), lambda r: [x for x in r if x["mach"] > 1])])
def test_a_flow_that_misses_its_limit_fails(flow, check, path, value):
    assert check(_set(flow, path, value))[0] is not True


@pytest.mark.parametrize("check,path,value", [
    (V.d1, ("drag_table", "rows", 1, "cd"), 0.5 + 1e-8), (V.d1, ("drag_table", "build_up_as_before"), False), (V.d1, ("drag_table", "apogee_cfd_m"), 1000.0), (V.d1, ("drag_table", "rows"), lambda r: r[:3]),
    (V.a1, ("api", V.API_FEATURES[0]), "no"), (V.v1, ("golden", "cases", 0, "status"), "fail"), (V.z1, ("unchanged", "rows", 0, "now"), "x"), (V.z1, ("unchanged", "rows"), lambda r: r[:-1]), (V.z1, ("unchanged", "before_commit"), "main")])
def test_a_measurement_that_misses_its_limit_fails(engine, check, path, value):
    assert check(_set(engine, path, value))[0] is not True


def test_meshes_and_memory(engine, flow):
    assert V.r1(engine, flow)[0] is True
    for e, f in ((None, flow), (engine, None), (_set(engine, ("meshes", "rows", 0, "cells"), 6_301), flow), (_set(engine, ("meshes", "rows"), lambda r: r[:7]), flow), (engine, _set(flow, ("memory", "rows", 0, "estimated_bytes"), 1021)), (engine, _set(flow, ("memory", "rows"), lambda r: r[:2]))):
        assert V.r1(e, f)[0] is not True


@pytest.mark.parametrize("check,path,value", [
    (V.p1, ("ids", "UX-SM5"), []), (V.p1, ("ids", "UX-SM5"), [{"name": "n", "ok": False}]), (V.p1, ("features", V.UI_FEATURES[0]), None), (V.p1, ("console_errors",), 1), (V.p1, ("stray_words",), None),
    (V.p2, ("page_switch", V.NEW_TABS[0], "first_ms"), 151.0), (V.p2, ("page_switch", V.NEW_TABS[1], "later_ms"), [30.0]), (V.p2, ("while_running", "switch_ms"), [151.0] * 5),
    (V.p3, ("contrast", "dark", "worst_text"), 4.4), (V.p3, ("contrast", "light", "worst_line"), 2.9), (V.p3, ("contrast", "light", "samples"), 39), (V.p3, ("contrast", "hc-dark", "tabs"), []),
    (V.p4, ("keyboard", "tabs", V.NEW_TABS[0], "reached"), 8), (V.p5, ("windows", V.WINDOWS[0], V.NEW_TABS[0], "sideways_px"), 1), (V.p5, ("windows", V.WINDOWS[2], V.NEW_TABS[1], "cut_off"), ["x"]),
    (V.p6, ("scale", "port", "rows", 0, "drawn_px"), 101.1), (V.p6, ("scale", "body", "probes", 0, "page"), 1.0051), (V.p6, ("scale", "body", "rows"), [])])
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
        if label[0] in "SWRBDAVZP" or label.startswith("H1"):
            assert fn()[0] is not True, label
