"""Negative and positive tests of verify_T28 (T28 "Checks first"): every measured check passes data that meets its threshold, refuses data that misses it by a little,
refuses a missing part and a source nobody named. Made-up inputs only."""

from __future__ import annotations

import copy
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T28 as V  # noqa: E402

HASH = "c" * 64
G = {"solver": "webgpu", "adapter": "a graphics card"}


def nozzle(kind: str) -> dict:
    g, eps, m = 1.2, 8.0, V.mach_of_area(8.0, 1.2)
    lam = 0.985
    cd = V.kliegel_levine(g, 1.5) * 1.004
    d = {"type": kind, "gamma": g, "area_ratio": eps, "throat_curvature": 1.5, "divergence_factor": lam, "verdict": "floor", "mass_balance": 0.004, "force_balance": -0.004, "cd": cd,
         "cf_vac": cd * (lam * V.cf_momentum(m, g) + eps * V.pressure(m, g)) * 1.009}
    if kind == "moc":
        d.update(design_mach=m, exit_axis_mach=m * 1.009, exit_wall_mach=m * 0.991, cf_vac=cd * V.cf_vac(m, g) * 0.996)
    return d


@pytest.fixture(scope="module")
def flow() -> dict:
    b, r = V.wedge_shock(2.5, 15.0, 1.4)
    lam = 0.5 * (1 + math.cos(math.radians(15)))
    return {"source": "cloud", "adapter": "a graphics card", "code_hash": HASH,
            "sod": {**G, "cells": 400, "time_step": "solver", "shock_error_cells": 1.9, "contact_error_cells": -2.9, "density_l1": 4.9e-3, "f32_f64_max": 9e-5},
            "nozzle_q1d": {**G, "gamma": 1.4, "area_ratio": 3.0, "exit_mach": V.mach_of_area(3.0, 1.4) * 1.009, "cd": 0.9955, "mass_balance": -0.0049},
            "normal_shock": {**G, "cell_m": 0.01, "divergent_length_m": 1.0, "shock_x_m": 0.619, "exact_x_m": 0.6},
            "wedge": {**G, "mach": 2.5, "angle_deg": 15.0, "gamma": 1.4, "beta_deg": b + 0.49, "p2_p1": r * 0.991},
            "conical15": {**G, "gamma": 1.4, "cap_area_ratio": 4.0, "cap_mach": V.mach_of_area(4.0, 1.4) * 0.991, "divergence_factor": lam * 1.0049},
            "as_t4": {**G, "rows": [{"case": c, "iterations": 200, "largest": 9e-6} for c in V.T4_CASES]}, "f32_f64": {**G, "rows": [{"case": c, "iterations": 100, "largest": 9e-5} for c in V.F32_CASES]},
            "couette": {**G, "rows": [{"viscosity": c, "mach": 0.8, "velocity_error": 0.009, "temperature_error": 0.009} for c in V.COUETTE_CASES]},
            "flat_plate": {**G, "rows": [{"re_x": x, "cf": 0.664115 / math.sqrt(x) * 1.029, "profile_error": 0.019} for x in (3e3, 6e3, 1e4)]},
            "pipe": {**G, "profile_error": 0.019, "wall_shear_error": -0.019}, "nozzles": {**G, "rows": [nozzle(t) for t in ("moc",) + V.NOZZLES]},
            "plumes": {**G, "adapted": {"axis_pressure_error": 0.019}, "cells": {"jet_mach": 2.1, "pe_over_pa": 1.1, "cell_length_d": V.pack_cell(2.1) * 0.951}, "disk": {"p0_over_pa": 30.0, "disk_x_d": V.mach_disk(30.0) * 1.049}},
            "sudden_start": {**G, "thrust_end_N": 100.9, "thrust_steady_N": 100.0, "time_reached_s": 1e-3, "time_asked_s": 1e-3, "at_rest_first": True, "thrust_rises": True},
            "memory": {**G, "rows": [{"case": str(i), "estimated_bytes": 1019, "allocated_bytes": 1000} for i in range(3)]},
            "time_estimate": {**G, "rows": [{"case": str(i), "estimated_ms_per_iteration": 1.39, "ms_per_iteration": 1.0, "estimated_s": 29.0, "seconds": 10.0} for i in range(3)]},
            "engines": {**G, "rows": [{"engine": e, "status": "solved", "verdict": "floor", "thrust_N": 102.9, "thrust_expected_N": 100.0, "mass_balance": 0.004, "force_balance": 0.004, "domain": "nozzle_plume"} for e in V.ENGINES]}}


def field(k: float) -> dict:
    return {"min": 0.0, "max": 2.0 * k, "mean": 1.0 * k, "weighted": 1.1 * k}


@pytest.fixture(scope="module")
def engine() -> dict:
    unchanged = [{"case": f"{k}: {i}", "what": "result", "before": "a", "now": "a"} for k in V.OLD_RESULTS for i in range(3)] + [{"case": c, "what": w, "before": "b", "now": "b"} for c in V.OLD_EXAMPLES for w in ("input_hash", "file")]
    wants = ["converged", "floor", "not_converged", "diverged", "converged", "floor", "not_converged", "not_converged", "diverged"]
    return {"source": "cloud", "code_hash": HASH,
            "monitor": {"rows": [{"case": f"h{i}", "want": w, "page": w, "engine": w, "page_at": 100, "engine_at": 100} for i, w in enumerate(wants)] + [{"case": "stalled_drifting_thrust", "want": "not_converged", "page": "not_converged", "engine": "not_converged", "page_at": 9, "engine_at": 9}]},
            "meshes": {"rows": [{"domain": d, "preset": k, "cells": n * 1.049} for d in ("nozzle", "nozzle_plume") for k, n in V.PRESETS.items()], "limit_refused": True, "below_limit_allowed": True, "limit_default": 0.7},
            "vtk": {"cells": 100, "points": 121, "area_m2": 0.5, "fields": {f: field(1.0) for f in V.VTK_FIELDS}}, "api": {f: True for f in V.API_FEATURES}, "golden": {"cases": [{"id": c, "status": "pass"} for c in V.GOLDEN_CASES]},
            "unchanged": {"before_commit": "a" * 40, "rows": unchanged}}


@pytest.fixture(scope="module")
def page() -> dict:
    tabs = {k: {"first_ms": 80.0, "later_ms": [30.0] * V.LATER_VISITS_MIN} for k in V.NEW_TABS}
    return {"source": "chrome-cloud", "ids": {i: [{"name": "n", "ok": True}] for i in V.T28_IDS}, "features": {f: True for f in V.UI_FEATURES}, "console_errors": 0, "external_requests": 0, "stray_words": 0, "page_switch": tabs,
            "while_running": {"switch_ms": [100.0] * V.LATER_VISITS_MIN}, "contrast": {t: {"samples": 200, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for t in V.THEMES},
            "keyboard": {"tabs": {k: {"focusable": 9, "reached": 9} for k in V.NEW_TABS}}, "windows": {w: {k: {"sideways_px": 0, "cut_off": []} for k in V.NEW_TABS} for w in V.WINDOWS},
            "scale": {"px_per_m": 1000.0, "rows": [{"what": f"d{i}", "size_m": 0.1, "drawn_px": 100.9} for i in range(3)], "probes": [{"what": f"p{i}", "page": 1.0049, "engine": 1.0} for i in range(3)]},
            "picture": {"width": 1600, "height": 900, "bytes": 90000, "header": {k: "x" for k in V.HEADER_PARTS}, "footer": "Nonreacting · preliminary", "colour_bar_unit": "bar", "colour_bar_ticks": 5, "header_painted": True, "footer_painted": True, "colour_bar_painted": True}}


def _set(d, path, value):
    d = copy.deepcopy(d)
    at = d
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = value(at[path[-1]]) if callable(value) else value
    return d


FLOW = {"sod": V.s1, "nozzle_q1d": V.s2, "normal_shock": V.s3, "wedge": V.s4, "conical15": V.s5, "as_t4": V.s6, "f32_f64": V.s7, "couette": V.l1, "flat_plate": V.l2, "pipe": V.l3, "nozzles": V.n1, "plumes": V.n2, "sudden_start": V.n3, "time_estimate": V.r2, "engines": V.e1}
ENGINE = {"monitor": V.c1, "api": V.a1, "golden": V.v1, "unchanged": V.z1}
PAGE = {"features": V.p1, "page_switch": V.p2, "while_running": V.p2, "contrast": V.p3, "keyboard": V.p4, "windows": V.p5, "scale": V.p6, "picture": V.p7}


@pytest.mark.parametrize("part", FLOW)
def test_good_flows_pass_and_missing_ones_do_not(flow, part):
    ok, msg = FLOW[part](flow)
    assert ok is True, msg
    for bad in (None, {}, {**flow, "source": "dev"}, {k: v for k, v in flow.items() if k != part}, {**flow, part: {"error": "x"}}, _set(flow, (part, "solver"), "reference"), _set(flow, (part, "adapter"), "")):
        assert FLOW[part](bad)[0] is not True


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
    (V.s1, ("sod", "shock_error_cells"), 2.1), (V.s1, ("sod", "contact_error_cells"), -3.1), (V.s1, ("sod", "density_l1"), 5.1e-3), (V.s1, ("sod", "f32_f64_max"), 1.1e-4), (V.s1, ("sod", "cells"), 200), (V.s1, ("sod", "time_step"), "given"),
    (V.s2, ("nozzle_q1d", "exit_mach"), lambda x: x * 1.002), (V.s2, ("nozzle_q1d", "cd"), 0.9949), (V.s2, ("nozzle_q1d", "mass_balance"), 0.0051), (V.s3, ("normal_shock", "shock_x_m"), 0.6201), (V.s3, ("normal_shock", "cell_m"), None),
    (V.s4, ("wedge", "beta_deg"), lambda x: x + 0.02), (V.s4, ("wedge", "p2_p1"), lambda x: x * 0.998), (V.s5, ("conical15", "cap_mach"), lambda x: x * 0.998), (V.s5, ("conical15", "divergence_factor"), lambda x: x * 1.0002),
    (V.s6, ("as_t4", "rows", 1, "largest"), 1.1e-5), (V.s6, ("as_t4", "rows", 1, "iterations"), 199), (V.s6, ("as_t4", "rows"), lambda r: r[:2]), (V.s7, ("f32_f64", "rows", 0, "largest"), 1.1e-4), (V.s7, ("f32_f64", "rows", 0, "iterations"), 99),
    (V.l1, ("couette", "rows", 0, "velocity_error"), 0.011), (V.l1, ("couette", "rows", 1, "temperature_error"), None), (V.l1, ("couette", "rows"), lambda r: r[:1]), (V.l1, ("couette", "rows", 0, "mach"), 0.1),
    (V.l2, ("flat_plate", "rows", 0, "cf"), lambda x: x * 1.002), (V.l2, ("flat_plate", "rows", 0, "profile_error"), 0.021), (V.l2, ("flat_plate", "rows"), lambda r: r[:2]), (V.l3, ("pipe", "profile_error"), 0.021), (V.l3, ("pipe", "wall_shear_error"), 0.021),
    (V.n1, ("nozzles", "rows", 0, "exit_wall_mach"), lambda x: x * 0.998), (V.n1, ("nozzles", "rows", 0, "cf_vac"), lambda x: x * 0.998), (V.n1, ("nozzles", "rows", 1, "cf_vac"), lambda x: x * 1.002), (V.n1, ("nozzles", "rows", 1, "cd"), lambda x: x * 1.002),
    (V.n1, ("nozzles", "rows", 2, "verdict"), "not_converged"), (V.n1, ("nozzles", "rows", 2, "mass_balance"), 0.0051), (V.n1, ("nozzles", "rows", 2, "force_balance"), 0.0051), (V.n1, ("nozzles", "rows"), lambda r: r[:3]),
    (V.n2, ("plumes", "adapted", "axis_pressure_error"), 0.021), (V.n2, ("plumes", "cells", "cell_length_d"), lambda x: x * 0.998), (V.n2, ("plumes", "cells", "pe_over_pa"), 1.4), (V.n2, ("plumes", "disk", "disk_x_d"), lambda x: x * 1.002), (V.n2, ("plumes", "disk", "p0_over_pa"), 10.0),
    (V.n3, ("sudden_start", "thrust_end_N"), 101.1), (V.n3, ("sudden_start", "time_reached_s"), 0.9e-3), (V.n3, ("sudden_start", "at_rest_first"), False),
    (V.r2, ("time_estimate", "rows", 0, "estimated_ms_per_iteration"), 1.41), (V.r2, ("time_estimate", "rows", 0, "estimated_s"), 30.1), (V.r2, ("time_estimate", "rows"), lambda r: r[:2]),
    (V.e1, ("engines", "rows", 0, "thrust_N"), 103.1), (V.e1, ("engines", "rows", 0, "verdict"), "not_converged"), (V.e1, ("engines", "rows"), lambda r: r[:2]), (V.e1, ("engines", "rows"), lambda r: [{**x, "domain": "nozzle"} for x in r])])
def test_a_flow_that_misses_its_limit_fails(flow, check, path, value):
    assert check(_set(flow, path, value))[0] is not True


@pytest.mark.parametrize("check,path,value", [
    (V.c1, ("monitor", "rows", 2, "page"), "floor"), (V.c1, ("monitor", "rows", 9, "engine"), "floor"), (V.c1, ("monitor", "rows", 1, "page_at"), 200), (V.c1, ("monitor", "rows"), lambda r: r[:9]),
    (V.a1, ("api", V.API_FEATURES[0]), "no"), (V.v1, ("golden", "cases", 0, "status"), "fail"), (V.z1, ("unchanged", "rows", 0, "now"), "x"), (V.z1, ("unchanged", "rows"), lambda r: r[1:]), (V.z1, ("unchanged", "before_commit"), "HEAD")])
def test_a_measurement_that_misses_its_limit_fails(engine, check, path, value):
    assert check(_set(engine, path, value))[0] is not True


@pytest.mark.parametrize("check,path,value", [
    (V.p1, ("features", V.UI_FEATURES[3]), False), (V.p1, ("console_errors",), 1), (V.p1, ("stray_words",), 1), (V.p1, ("ids", "UX-CF4"), []), (V.p2, ("page_switch", V.NEW_TABS[0], "first_ms"), 150.0), (V.p2, ("page_switch", V.NEW_TABS[0], "later_ms"), [30.0] * 4),
    (V.p2, ("while_running", "switch_ms"), [30.0, 30.0, 30.0, 30.0, 151.0]), (V.p3, ("contrast", "light", "worst_text"), 4.49), (V.p3, ("contrast", "dark", "tabs"), ["flowfield/Field"]), (V.p4, ("keyboard", "tabs", V.NEW_TABS[2], "reached"), 8),
    (V.p5, ("windows", "1280x720", V.NEW_TABS[1], "sideways_px"), 3), (V.p5, ("windows", "1280x720", V.NEW_TABS[1], "cut_off"), ["#x"]), (V.p6, ("scale", "rows", 0, "drawn_px"), 101.1), (V.p6, ("scale", "probes", 0, "page"), 1.0051), (V.p6, ("scale", "probes"), []),
    (V.p7, ("picture", "footer"), "preliminary"), (V.p7, ("picture", "header", "cells"), ""), (V.p7, ("picture", "colour_bar_painted"), False), (V.p7, ("picture", "width"), 640)])
def test_a_page_that_misses_its_limit_fails(page, check, path, value):
    assert check(_set(page, path, value))[0] is not True


def test_meshes_and_memory(engine, flow):
    ok, msg = V.r1(engine, flow)
    assert ok is True, msg
    for e, f in ((None, flow), (engine, None), (_set(engine, ("meshes", "rows", 0, "cells"), 6400), flow), (_set(engine, ("meshes", "rows"), lambda r: r[1:]), flow), (_set(engine, ("meshes", "limit_refused"), False), flow), (_set(engine, ("meshes", "limit_default"), 0.8), flow),
                 (engine, _set(flow, ("memory", "rows", 0, "estimated_bytes"), 1021)), (engine, _set(flow, ("memory", "rows"), lambda r: r[:2]))):
        assert V.r1(e, f)[0] is not True


def test_the_file_as_vtk_reads_it(engine):
    vtk = {"source": "cloud", "read_with": "ParaView 5.13", "code_hash": HASH, "file": {"cells": 100, "points": 121, "area_m2": 0.5 * (1 + 9e-7), "cell_types": ["quad"], "fields": {f: field(1 + 9e-7) for f in V.VTK_FIELDS}}}
    ok, msg = V.x1(engine, vtk)
    assert ok is True, msg
    for path, value in ((("read_with",), "our own reader"), (("source",), "dev"), (("code_hash",), "x"), (("file", "cells"), 99), (("file", "area_m2"), 0.500001), (("file", "cell_types"), ["quad", "triangle"]), (("file", "fields", "mach"), field(1.00001)), (("file", "fields", "velocity_m_s"), {})):
        assert V.x1(engine, _set(vtk, path, value))[0] is not True, path
    assert V.x1(engine, None)[0] is not True


def test_the_exact_solutions_worked_out_here():
    """Against printed numbers: NACA 1135 (area ratio, oblique shock), the first zero of J0."""
    assert V.area_ratio(2.0, 1.4) == pytest.approx(1.6875, abs=1e-4) and V.mach_of_area(25.0, 1.4) == pytest.approx(5.0, abs=1e-3)
    assert V.pressure(2.0, 1.4) == pytest.approx(0.1278, abs=1e-4)
    b, r = V.wedge_shock(3.0, 20.0, 1.4)                       # NACA 1135, chart 2 and table: beta 37.76 deg, p2/p1 3.771
    assert b == pytest.approx(37.764, abs=5e-3) and r == pytest.approx(3.7713, abs=2e-3)
    assert V.cf_momentum(3.0, 1.2) + V.area_ratio(3.0, 1.2) * V.pressure(3.0, 1.2) == pytest.approx(V.cf_vac(3.0, 1.2), rel=1e-12)
    assert 0.99 < V.kliegel_levine(1.2, 1.5) < 1.0 and V.kliegel_levine(1.4, 1e6) == pytest.approx(1.0, abs=1e-9)
    assert V.pack_cell(2.0) == pytest.approx(1.3064 * math.sqrt(3.0), rel=1e-4) and V.mach_disk(100.0) == pytest.approx(6.7)


def test_pytest_summary_line():
    assert V.pytest_summary("x\n12 passed in 3.4s\nCEA: warning") == "12 passed in 3.4s"
