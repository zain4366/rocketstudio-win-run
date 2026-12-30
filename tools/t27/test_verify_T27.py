"""Negative and positive tests of verify_T27 (T27 "Checks first"): every measured check passes data that meets its threshold, refuses data that misses it by a little,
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

import verify_T27 as V  # noqa: E402

HASH = "c" * 64


def dims(kind: str, wall: float | None = None, chamber: float | None = None) -> dict:
    d = {"type": kind, "throat_diameter_m": 0.05, "exit_diameter_m": 0.15, "inlet_diameter_m": 0.12, "upstream_radius_ratio": 1.5, "downstream_radius_ratio": 0.382, "convergent_half_angle_rad": math.radians(45)}
    if kind == "conical":
        d["half_angle_rad"] = math.radians(15)
    if kind == "bell":
        d.update(theta_n_rad=math.radians(28), theta_e_rad=math.radians(10), length_m=0.8 * 0.05 / math.tan(math.radians(15)))
    if wall:
        d["wall_m"] = wall
    if chamber:
        d["chamber_length_m"] = chamber
    return d


def solid(name: str) -> dict:
    kind = name.split(",")[0].split(" ")[0]
    d = dims(kind, 0.004 if name.endswith("wall") else None, 0.1 if "chamber" in name else None)
    s = {"dims": d, "length_m": 0.3, "largest_diameter_m": 0.15, "throat_diameter_m": 0.05, "exit_diameter_m": 0.15, "inlet_diameter_m": 0.12, "contour": {"x_m": [0.0, 0.1, 0.2], "r_m": [0.02, 0.03, 0.05]}}
    want, _ = V.expected(s)
    s["stl"] = {"open_edges": 0, "doubled_edges": 0, "triangles": 40000, "volume_m3": (want or 3e-4) * 0.997, "length_m": 0.3, "largest_diameter_m": 0.15 * 0.9995}
    return s


def freecad(solids: dict) -> dict:
    out = {}
    for n, s in solids.items():
        want, _ = V.expected(s)
        out[n] = {"solids": 1, "valid": True, "closed": True, "volume_m3": want or s["stl"]["volume_m3"] * 1.001, **{k: s[k] for k in ("length_m", "throat_diameter_m", "exit_diameter_m", "inlet_diameter_m", "largest_diameter_m")}}
    return {"source": "cloud", "opened_with": "FreeCAD 26.3.0", "code_hash": HASH, "solids": out}


def pm_rows() -> list[dict]:
    return [{"gamma": g, "mach": m, "angle_deg": V.pm_deg(m, g), "mach_back": m * (1 + 5e-10)} for g in V.PM_GAMMAS for m in (1.01, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 10.0)]


def moc_row(plane: bool, g: float, m: float) -> dict:
    return {"plane": plane, "gamma": g, "design_mach": m, "area_ratio": V.area_ratio(m, g) * 1.0045, "exit_wall_mach": m * 0.9955, "exit_axis_mach": m, "exit_wall_angle_deg": 0.05, "cf_vac": V.ideal_cf_vac(m, g) * 0.996,
            "throat_angle_deg": V.pm_deg(m, g) * (0.5 * 1.004 if plane else 0.3), "angle_falls": True if plane else None}


def wall(kind: str, i: int) -> dict:
    return {"type": kind, "gamma": 1.2, "area_ratio": 5.0 + i, "throat_radius_m": 0.02, "asked_throat_radius_m": 0.02, "exit_radius_m": 0.05, "asked_exit_radius_m": 0.05, "length_m": 0.1, "asked_length_m": 0.1, "largest_step_deg": 1.0,
            "one_steepest_point": True, "steepest_at_throat_radii": 1.1, "radius_grows": True, "net_doubled_rel": 5e-4, "divergence_factor": 0.99 if kind == "tic" else 0.998, "cone_factor_same_length": 0.98}


def example(lm: bool) -> dict:
    d = {"states": {"liquid": "solved", "nozzle": "solved"}, "converged": True, "inputs_only": True, "sources": ["a"], "tutorial": "t", "pc_Pa": 2e6, "throat_area_m2": 0.01, "cstar_m_s": 1700.0, "propellant": "LOX/RP-1", "feed": "pressure_fed",
         "ambient_p_Pa": 101325.0, "pe_over_pa": 0.6, "separates": False}
    if lm:
        d.update({k: r * (1 + 0.8 * t) for k, (r, t) in V.LM_REF.items()})
    if lm:
        m = d["mdot_oxidizer_kg_s"] + d["mdot_fuel_kg_s"]
        d["pc_Pa"] = m * d["cstar_m_s"] / d["throat_area_m2"]
    else:
        m = d["pc_Pa"] * d["throat_area_m2"] / d["cstar_m_s"]
        d.update(mdot_oxidizer_kg_s=0.7 * m, mdot_fuel_kg_s=0.3 * m * 1.0009)
    return d


@pytest.fixture(scope="module")
def good() -> dict:
    solids = {n: solid(n) for n in V.SOLIDS}
    unchanged = [{"case": f"{k}: {i}", "what": "result", "before": "a", "now": "a"} for k in V.OLD_RESULTS for i in range(3)] + [{"case": c, "what": w, "before": "b", "now": "b"} for c in V.OLD_EXAMPLES for w in ("input_hash", "file")]
    return {"source": "cloud", "code_hash": HASH, "prandtl_meyer": {"rows": pm_rows(), "one_at_mach_one": True, "limit_angle": True, "subsonic_refused": True, "beyond_limit_refused": True},
            "minimum_length": {"rows": [moc_row(p, g, m) for p in (True, False) for g in (1.2, 1.3, 1.4) for m in (2.0, 2.5, 3.0, 4.0)]},
            "published_tic": {n: {k: r + 0.9 * t if k.endswith("_deg") else r * (1 + 0.9 * t) for k, (r, t) in refs.items()} for n, refs in V.TIC_REF.items()},
            "walls": {"rows": [wall(t, i) for t in ("tic", "moc") for i in range(V.WALLS_MIN)], "refused": {k: {"code": "X", "message": "m", "fix": "f"} for k in V.REFUSED_WALLS}},
            "solids": solids, "saved": {"rows": [{"kind": k, "filename": f"a_nozzle.{k}", "bytes": 9000, "units_named": True, "no_path_of_this_computer": True, "same_bytes_twice": True} for k in V.EXPORT_KINDS], "outdated_refused": True},
            "scene": {"rows": [{"type": t, "open_edges": 0, "volume_m3": 1e-3, "stl_volume_m3": 1.001e-3, "seconds": 0.3} for t in ("conical", "bell", "tic", "moc")], "contour_s": {"tic": 0.5, "moc": 0.1}},
            "examples": {V.EXAMPLES_NEW[0]: example(False), V.EXAMPLES_NEW[1]: example(True)}, "api": {f: True for f in V.API_FEATURES}, "golden": {"cases": [{"id": c, "status": "pass"} for c in V.GOLDEN_CASES]},
            "unchanged": {"before_commit": "a" * 40, "rows": unchanged}}


@pytest.fixture(scope="module")
def page() -> dict:
    tabs = {k: {"first_ms": 80.0, "later_ms": [30.0] * V.LATER_VISITS_MIN} for k in V.NEW_TABS}
    return {"source": "chrome-cloud", "ids": {i: [{"name": "n", "ok": True}] for i in V.T27_IDS}, "features": {f: True for f in V.UI_FEATURES}, "console_errors": 0, "external_requests": 0, "stray_words": 0, "page_switch": tabs,
            "contrast": {t: {"samples": 200, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for t in V.THEMES}, "keyboard": {"tabs": {k: {"focusable": 9, "reached": 9} for k in V.NEW_TABS}},
            "windows": {w: {k: {"sideways_px": 0, "cut_off": []} for k in V.NEW_TABS} for w in V.WINDOWS}, "scale": {"px_per_m": 1000.0, "rows": [{"what": f"d{i}", "size_m": 0.1, "drawn_px": 100.4} for i in range(4)]},
            "jacket_warning": {t: "Pressure drop of the jacket: not validated" for t in V.JACKET_PLACES}}


ENGINE = {"prandtl_meyer": V.m1, "minimum_length": V.m2, "published_tic": V.m3, "walls": V.m4, "solids": V.x1, "saved": V.x3, "scene": V.g1, "examples": V.e1, "api": V.a1, "golden": V.v1, "unchanged": V.z1}
PAGE = {"features": V.p1, "page_switch": V.p2, "contrast": V.p3, "keyboard": V.p4, "windows": V.p5, "scale": V.p6, "jacket_warning": V.j1}


@pytest.mark.parametrize("part", ENGINE)
def test_good_measurements_pass_and_missing_ones_do_not(good, part):
    ok, msg = ENGINE[part](good)
    assert ok is True, msg
    for bad in (None, {}, {**good, "source": "dev"}, {k: v for k, v in good.items() if k != part}, {**good, part: {"error": "x"}}):
        assert ENGINE[part](bad)[0] is not True


@pytest.mark.parametrize("part", PAGE)
def test_a_good_page_run_passes_and_a_missing_one_does_not(page, part):
    ok, msg = PAGE[part](page)
    assert ok is True, msg
    for bad in (None, {**page, "source": "dev"}, {**page, "error": "x"}, {k: v for k, v in page.items() if k != part}):
        assert PAGE[part](bad)[0] is not True


def _set(d, path, value):
    d = copy.deepcopy(d)
    at = d
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = value(at[path[-1]]) if callable(value) else value
    return d


@pytest.mark.parametrize("check,path,value", [
    (V.m1, ("prandtl_meyer", "rows", 3, "angle_deg"), lambda x: x + 1e-6), (V.m1, ("prandtl_meyer", "rows", 3, "mach_back"), lambda x: x * (1 + 1e-8)), (V.m1, ("prandtl_meyer", "limit_angle"), False),
    (V.m1, ("prandtl_meyer", "rows"), lambda r: r[:30]),
    (V.m2, ("minimum_length", "rows", 0, "area_ratio"), lambda x: x * 1.001), (V.m2, ("minimum_length", "rows", 0, "exit_wall_mach"), lambda x: x * 0.999), (V.m2, ("minimum_length", "rows", 0, "throat_angle_deg"), lambda x: x * 1.002),
    (V.m2, ("minimum_length", "rows", 20, "exit_wall_angle_deg"), 0.11), (V.m2, ("minimum_length", "rows", 20, "cf_vac"), lambda x: x * 0.998), (V.m2, ("minimum_length", "rows"), lambda r: r[:20]), (V.m2, ("minimum_length", "rows", 20, "throat_angle_deg"), 60.0),
    (V.m3, ("published_tic", "DLR", "exit_radius_m"), lambda x: x * 1.003), (V.m3, ("published_tic", "DLR", "exit_angle_deg"), lambda x: x + 0.06), (V.m3, ("published_tic", "Pprime", "exit_radius_m"), None),
    (V.m4, ("walls", "rows", 0, "exit_radius_m"), 0.0500001), (V.m4, ("walls", "rows", 0, "length_m"), 0.1000002), (V.m4, ("walls", "rows", 0, "largest_step_deg"), 1.6), (V.m4, ("walls", "rows", 0, "net_doubled_rel"), 1.1e-3), (V.m4, ("walls", "rows", 0, "one_steepest_point"), False), (V.m4, ("walls", "rows", 0, "steepest_at_throat_radii"), 2.1),
    (V.m2, ("minimum_length", "rows", 0, "angle_falls"), False),
    (V.m4, ("walls", "rows", 0, "divergence_factor"), 0.979), (V.m4, ("walls", "refused", "moc_needs_gamma"), {}), (V.m4, ("walls", "rows"), lambda r: r[:15]),
    (V.x1, ("solids", "bell, gas", "stl", "open_edges"), 1), (V.x1, ("solids", "conical, gas", "stl", "volume_m3"), lambda x: x * 0.997), (V.x1, ("solids", "conical, wall", "stl", "volume_m3"), lambda x: x * 1.009), (V.x1, ("solids", "bell, gas", "stl", "length_m"), 0.301),
    (V.x1, ("solids", "tic, gas"), {"error": "x"}), (V.x1, ("solids", "tic, wall", "stl", "doubled_edges"), 2),
    (V.x3, ("saved", "rows", 2, "filename"), "a.obj"), (V.x3, ("saved", "rows", 3, "no_path_of_this_computer"), False), (V.x3, ("saved", "outdated_refused"), False),
    (V.g1, ("scene", "rows", 1, "seconds"), 1.01), (V.g1, ("scene", "rows", 1, "open_edges"), 2), (V.g1, ("scene", "contour_s", "tic"), 1.2), (V.g1, ("scene", "rows"), lambda r: r[:3]),
    (V.e1, ("examples", V.EXAMPLES_NEW[1], "isp_vac_s"), 322.0), (V.e1, ("examples", V.EXAMPLES_NEW[0], "separates"), True), (V.e1, ("examples", V.EXAMPLES_NEW[0], "mdot_fuel_kg_s"), lambda x: x * 1.01), (V.e1, ("examples", V.EXAMPLES_NEW[0], "states"), {"liquid": "solved"}),
    (V.e1, ("examples", V.EXAMPLES_NEW[0], "tutorial"), None),
    (V.a1, ("api", V.API_FEATURES[0]), "no"), (V.v1, ("golden", "cases", 0, "status"), "fail"), (V.z1, ("unchanged", "rows", 0, "now"), "x"), (V.z1, ("unchanged", "rows"), lambda r: r[1:]), (V.z1, ("unchanged", "before_commit"), "HEAD")])
def test_a_measurement_that_misses_its_limit_fails(good, check, path, value):
    assert check(_set(good, path, value))[0] is not True


@pytest.mark.parametrize("check,path,value", [
    (V.p1, ("features", V.UI_FEATURES[3]), False), (V.p1, ("console_errors",), 1), (V.p1, ("stray_words",), 1), (V.p1, ("ids", "UX-L4"), []), (V.p2, ("page_switch", V.NEW_TABS[0], "first_ms"), 150.0), (V.p2, ("page_switch", V.NEW_TABS[0], "later_ms"), [30.0] * 4),
    (V.p3, ("contrast", "light", "worst_text"), 4.49), (V.p3, ("contrast", "dark", "tabs"), ["liquid/Define"]), (V.p4, ("keyboard", "tabs", V.NEW_TABS[2], "reached"), 8), (V.p5, ("windows", "1280x720", V.NEW_TABS[1], "sideways_px"), 3),
    (V.p5, ("windows", "1280x720", V.NEW_TABS[1], "cut_off"), ["#x"]), (V.p6, ("scale", "rows", 0, "drawn_px"), 101.0), (V.p6, ("scale", "rows"), []), (V.j1, ("jacket_warning", "Cycle"), "Pressure drop 610 kPa")])
def test_a_page_that_misses_its_limit_fails(page, check, path, value):
    assert check(_set(page, path, value))[0] is not True


def test_step_files_as_freecad_read_them(good):
    fc = freecad(good["solids"])
    ok, msg = V.x2(good, fc)
    assert ok is True, msg
    assert V.x2(good, None)[0] is not True
    for path, value in ((("solids", "bell, gas", "solids"), 2), (("solids", "bell, gas", "valid"), False), (("solids", "bell, gas", "throat_diameter_m"), 0.0500001), (("solids", "bell, gas", "volume_m3"), lambda x: x * 1.006), (("opened_with",), "a text editor"),
                        (("source",), "dev"), (("code_hash",), "x"), (("solids", "moc, wall"), {})):
        assert V.x2(good, _set(fc, path, value))[0] is not True, path


def test_the_volumes_worked_out_here():
    """A plain cone frustum and its shell, in closed form."""
    d = {**dims("conical"), "downstream_radius_ratio": 1e-9, "upstream_radius_ratio": 1e-9, "inlet_diameter_m": 0.05 + 1e-9}
    r0, r1, a = 0.025, 0.075, math.radians(15)
    L = (r1 - r0) / math.tan(a)
    assert V.gas_volume(d) == pytest.approx(math.pi * L * (r0 * r0 + r0 * r1 + r1 * r1) / 3, rel=1e-6)
    t = 0.003
    grown = t / math.cos(a)
    shell = math.pi * L * (((r0 + grown) ** 2 + (r0 + grown) * (r1 + grown) + (r1 + grown) ** 2) - (r0 * r0 + r0 * r1 + r1 * r1)) / 3
    assert V.shell_volume(d, t) == pytest.approx(shell, rel=3e-3)
    assert V.gas_volume(dims("bell", chamber=0.1)) - V.gas_volume(dims("bell")) == pytest.approx(math.pi * 0.06 ** 2 * 0.1, rel=1e-9)


def test_isentropic_relations_against_naca_1135():
    assert V.area_ratio(2.0, 1.4) == pytest.approx(1.6875, abs=1e-4) and V.area_ratio(5.0, 1.4) == pytest.approx(25.0, abs=1e-3)
    assert V.pm_deg(3.0, 1.4) == pytest.approx(49.757, abs=1e-3)
    assert V.ideal_cf_vac(1.0, 1.4) == pytest.approx((2 / 2.4) ** 3.5 * 2.4, rel=1e-12)


def test_pytest_summary_line():
    assert V.pytest_summary("x\n12 passed in 3.4s\nCEA: warning") == "12 passed in 3.4s"
