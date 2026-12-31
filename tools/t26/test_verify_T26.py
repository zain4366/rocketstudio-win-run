"""Negative and positive tests of verify_T26 (T26 "Checks first"): every measured check passes data that meets its threshold, refuses data that misses it by a
little, refuses a missing part and a source nobody named. Made-up inputs only."""

from __future__ import annotations

import copy
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T26 as V  # noqa: E402


def values(refs: dict, share: float = 0.9, tol: float | None = None) -> dict:
    """Each published number, off by the given share of its tolerance."""
    return {k: (r[0] if isinstance(r, tuple) else r) * (1.0 + share * (r[1] if isinstance(r, tuple) else tol)) for k, r in refs.items()}


def coupled(i: int) -> dict:
    pc, at, cs = 5.0e6, 0.01, 1800.0
    m = pc * at / cs * 1.0009
    return {"design": f"d{i}", "pair": f"p{i % V.PAIRS_MIN}", "converged": True, "pc_Pa": pc, "pc_design_Pa": pc * (1.05 if i == 0 else 1.0), "throat_area_m2": at, "cstar_m_s": cs,
            "mdot_oxidizer_kg_s": m * 0.7, "mdot_fuel_kg_s": m * 0.3, "oxidizer_tank_Pa": 7e6, "fuel_tank_Pa": 6.5e6,
            "pressure_chain": {"oxidizer": [5e6, 1.5e6, 0.5e6], "fuel": [5e6, 1.0e6, 0.5e6]}}


def stream(name: str, m: float, rho: float) -> dict:
    dp, d, n = 1.0e6, 0.001, 40
    return {"stream": name, "cd": m / (n * math.pi / 4 * d * d * math.sqrt(2 * rho * dp)), "orifices": n, "diameter_m": d, "density_kg_m3": rho, "dp_Pa": dp, "mdot_kg_s": m,
            "velocity_m_s": math.sqrt(2 * dp / rho)}


def element(kind: str) -> dict:
    a, b = stream("oxidizer", 1.0, 1141.0), stream("fuel", 0.4, 800.0)
    return {"element": kind, "streams": [a, b], "momentum_ratio_ox_fuel": a["mdot_kg_s"] * a["velocity_m_s"] / (b["mdot_kg_s"] * b["velocity_m_s"])}


def packing(name: str, on_ring: int) -> dict:
    web = 2 * 0.05 * math.sin(math.pi / on_ring) - 0.002
    return {"case": name, "ring_radius_m": 0.05, "on_ring": on_ring, "diameter_m": 0.002, "ligament_m": web, "needed_m": 0.002, "warned": web < 0.002}


def valve(cv: float) -> dict:
    rho, m = 1141.0, 1.0
    gpm = m / rho / 6.30901964e-5
    return {"cv": cv, "mdot_kg_s": m, "density_kg_m3": rho, "dp_Pa": (gpm / cv) ** 2 * rho / 999.016 * V.PSI}


def tank(shape: str) -> dict:
    k = 1.0 if shape == "cylinder" else 0.5
    return {"case": shape, "shape": shape, "propellant_kg": 100.0, "density_kg_m3": 1000.0, "ullage_fraction": 0.05, "volume_m3": 0.1 / 0.95, "meop_Pa": 3e6, "radius_m": 0.2, "safety_factor": 1.5,
            "strength_Pa": 300e6, "wall_required_m": k * 3e6 * 0.2 * 1.5 / 300e6}


def cycle(kind: str, i: int) -> dict:
    pumps = [{"name": n, "density_kg_m3": rho, "head_m": 1000.0, "volume_flow_m3_s": 0.01, "efficiency": 0.7, "power_W": rho * V.G0 * 1000.0 * 0.01 / 0.7} for n, rho in (("fuel", 800.0), ("oxidizer", 1141.0))]
    total = sum(p["power_W"] for p in pumps)
    return {"cycle": kind, "case": f"c{i}", "pumps": pumps, "turbines": [{"mdot_kg_s": 1.0, "work_J_kg": total * 1.0009 / 0.98}], "mechanical_efficiency": 0.98, "isp_loss_s": 3.0,
            "battery_mass_kg": 10.0, "battery_power_W": total / 0.8, "electric_efficiency": 0.8}


def film_point(x: float) -> dict:
    r = {"entrainment_fraction": 0.05, "effective_distance_m": x, "injection_radius_m": 0.05, "fraction": 0.05}
    return {**r, "effectiveness": V.film_effectiveness(r)}


def mode(motor: str) -> dict:
    a, d, length = 1200.0, 0.3, 0.5
    return {"case": motor, "motor": motor, "sound_speed_m_s": a, "diameter_m": d, "length_m": length,
            "modes_Hz": {"1L": a / 2 / length, "1T": 1.8411837813406593 * a / math.pi / d, "1R": 3.8317059702075125 * a / math.pi / d}}


def separation(alt: float, pa: float) -> dict:
    pe, m = 40000.0, 3.0
    return {"altitude_m": alt, "pe_Pa": pe, "pa_Pa": pa, "mach_exit": m, "expansion": "overexpanded" if pe < pa else "underexpanded", "summerfield": pe < 0.4 * pa,
            "schmucker": pe < (1.88 * m - 1) ** -0.64 * pa}


REGULATED = {"mode": "regulated", "case": "He", "gas_R": 2077.1, "gas_gamma": 5 / 3, "temperature_K": 300.0, "bottle_Pa": 30e6, "bottle_end_Pa": 5e6, "tank_Pa": 3e6, "volume_m3": 1.0}
BLOW = {"mode": "blowdown", "case": "N2", "bottle": "isothermal", "gas_gamma": 1.4, "start_Pa": 3e6, "ullage_start_m3": 0.5, "ullage_end_m3": 1.0, "answer": 1.5e6}


def good_eng() -> dict:
    closed = 3e6 / (2077.1 * 300.0) / (1 - 5 / 30)
    return {
        "source": "cloud",
        "lm": {"ours": {**values(V.LM_REF), "helium_isothermal_kg": 5.0, "helium_adiabatic_kg": 8.0}},
        "huzel_huang": {"ours": values(V.HH_REF, tol=V.HH_TOL)},
        "targets": {"rows": [{"design": f"d{i}", "target": t, "worst_rel": 9e-7, "worst_what": "pc_Pa", "compared": 12} for i in range(3) for t in V.TARGETS]},
        "coupled": {"rows": [coupled(i) for i in range(V.DESIGNS_MIN)],
                    "refused": [{"case": "tank_below_chamber", "status": "not_converged", "message": "x"}, {"case": "no_flow_split", "code": "NO_SOLUTION", "message": "x"}]},
        "hardware": {"injector": [element(e) for e in V.INJECTOR_ELEMENTS], "packing": [packing("wide", 20), packing("tight", 100)], "valves": [valve(cv) for cv in (5.0, 10.0, 20.0)],
                     "tanks": [tank("cylinder"), tank("sphere")],
                     "pressurant": [{**REGULATED, "bottle": "isothermal", "answer": closed * 1.005}, {**REGULATED, "bottle": "adiabatic", "answer": closed * 5 / 3 * 1.005}, BLOW]},
        "rl10_jacket": {"ours": {"coolant_rise_K": V.RL10_DT_K * 1.14, "wall_max_K": V.RL10_WALL_K * 0.86, "flux_max_W_m2": V.RL10_FLUX * 1.19, "fitted_factor": 1.0, "pressure_drop_Pa": 1.5e6}},
        "lewis_cylinder": {"ours": {"wall_K": V.LEWIS_WALL_K * 1.14, "flux_W_m2": V.LEWIS_FLUX * 0.81}},
        "cooling_numerics": {"rows": [{"case": f"c{i}", "heat_from_flux_W": 1.0009e6, "heat_into_coolant_W": 1e6, "wall_max_K": 800.0, "coolant_rise_K": 300.0,
                                       "doubled": {"wall_max_K": 807.0, "coolant_rise_K": 301.0, "heat_into_coolant_W": 1.005e6}} for i in range(3)]},
        "film": {"points": [film_point(x) for x in (0.0001, 0.0005, 0.001, 0.01, 0.02, 0.04, 0.06, 0.1, 0.2, 0.3, 0.5, 0.8)],
                 "rows": [{"fraction": f, "wall_max_K": 900 - 1000 * f, "heat_load_W": 1e6 * (1 - f), "isp_vac_s": 300 - 50 * f} for f in V.FILM_FRACTIONS], "zero_film_identical": True, "labelled": True},
        "cycles": {"rows": [cycle(c, i) for c in V.CYCLES for i in range(6)]},
        "published_cycles": {"rl10_table": values(V.RL10_TABLE, tol=V.CYCLE_TOL), "mit_expander": values(V.MIT_TABLE, -0.9, V.CYCLE_TOL)},
        "published_engines": {"rl10_test": {tp: {"turbine_inlet_Pa": (a - 17.1) * V.PSI * 1.045, "fuel_pump_discharge_Pa": b * V.PSI * 0.955} for tp, (a, b) in V.RL10_TEST.items()},
                              **{e: values(r) for e, r in V.GG_REF.items()}},
        "cycle_limits": {"refused": {c: {"code": "X", "message": "x", "fix": "x"} for c in ("expander_too_much_pressure", "gas_generator_no_drop", "staged_too_much_pressure")},
                         "labels": {c: V.CYCLE_LABEL for c in V.CYCLES}, "keys": ["pump_power_W", "head_m"]},
        "stability": {"modes": [mode("liquid"), mode("hybrid")], "chug": [{"gain": k, "dead_over_residence": V.chug_limit(k) * 1.0009} for k in (1.1, 1.5, 2.0, 3.0, 4.0, 6.0)],
                      **{k: True for k in ("stable_when_gain_below_one", "low_injector_drop_flagged", "coupling_flagged", "labelled", "hybrid_result_unchanged")}},
        "separation": {"rows": [separation(a, p) for a, p in ((0, 120000.0), (2000, 80000.0), (5000, 54000.0), (9000, 30000.0), (30000, 1200.0))]},
        "dry_mass": {"engines": {e: m * 1.9 for e, m in V.MASS_REF_KG.items()}, "parts_kg": [10.0, 20.0], "total_kg": 30.0,
                     "budget": {"row_kg": 30.0, "mass_before_kg": 100.0, "mass_after_kg": 130.0, "label": V.MASS_LABEL, "off_when_not_chosen": True}},
        "api": {k: True for k in V.API_FEATURES},
        "golden": {"rows": [{"case": c, "status": "pass"} for c in V.GOLDEN_CASES]},
        "unchanged": {"before_commit": "0" * 40, "rows": [{"case": f"m{i} hybrid", "what": "result", "before": "a", "now": "a"} for i in range(V.BEFORE_RESULTS_MIN)]
                      + [{"case": c, "what": k, "before": "a", "now": "a"} for c in V.EXAMPLES for k in ("input_hash", "file", "budget")]},
        "speed": {"full_solve_s": 14.9, "switched_on": ["regenerative", "film", "cycle", "tanks", "stability", "coupled"]},
    }


ENG = {"lm": V.l1, "huzel_huang": V.l2, "targets": V.l3, "coupled": V.l4, "hardware": V.l5, "rl10_jacket": V.h1, "lewis_cylinder": V.h2, "cooling_numerics": V.h3, "film": V.h4,
       "cycles": V.c1, "published_cycles": V.c2, "published_engines": V.c3, "cycle_limits": V.c4, "stability": V.s1, "separation": V.s2, "dry_mass": V.m1, "api": V.a1, "golden": V.v1,
       "unchanged": V.z1, "speed": V.p1}


def edited(doc: dict, path: tuple, value):
    d = copy.deepcopy(doc)
    x = d
    for k in path[:-1]:
        x = x[k]
    x[path[-1]] = value
    return d


@pytest.mark.parametrize("part", ENG)
def test_good_numbers_pass(part):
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
    (("lm", "ours", "isp_vac_s"), 311.8 * 1.031), (("lm", "ours", "helium_adiabatic_kg"), 5.5), (("lm", "ours", "throat_area_m2"), None),
    (("huzel_huang", "ours", "isp_sl_s"), 275 * 1.011), (("huzel_huang", "ours", "mach_exit"), None),
    (("targets", "rows", 1, "worst_rel"), 1.1e-6), (("targets", "rows", 1, "compared"), 3), (("targets", "rows", 1, "target"), "x"),
    (("coupled", "rows", 3, "converged"), None), (("coupled", "rows", 3, "mdot_fuel_kg_s"), 8.4), (("coupled", "rows", 0, "pc_design_Pa"), 5e6), (("coupled", "refused"), []),
    (("coupled", "rows", 2, "pressure_chain", "fuel"), [5e6, 1.0e6, 0.4e6]),
    (("hardware", "injector"), []), (("hardware", "injector", 0, "momentum_ratio_ox_fuel"), 1.0), (("hardware", "injector", 1, "streams", 0, "mdot_kg_s"), 1.0001),
    (("hardware", "packing", 1, "warned"), False), (("hardware", "valves", 0, "dp_Pa"), 1.0), (("hardware", "tanks", 0, "wall_required_m"), 0.0031), (("hardware", "tanks", 1, "volume_m3"), 0.1),
    (("hardware", "pressurant", 1, "answer"), 5.0), (("hardware", "pressurant", 2, "answer"), 1.6e6),
    (("rl10_jacket", "ours", "coolant_rise_K"), V.RL10_DT_K * 1.16), (("rl10_jacket", "ours", "wall_max_K"), V.RL10_WALL_K * 0.84), (("rl10_jacket", "ours", "flux_max_W_m2"), V.RL10_FLUX * 0.79),
    (("rl10_jacket", "ours", "fitted_factor"), 1.08), (("lewis_cylinder", "ours", "wall_K"), 778 * 1.16), (("lewis_cylinder", "ours", "flux_W_m2"), 54e6 * 1.21),
    (("cooling_numerics", "rows", 0, "heat_from_flux_W"), 1.0011e6), (("cooling_numerics", "rows", 1, "doubled", "wall_max_K"), 809.0), (("cooling_numerics", "rows", 1, "doubled", "wall_max_K"), None),
    (("film", "points", 5, "effectiveness"), 0.5), (("film", "rows", 2, "isp_vac_s"), 300.0), (("film", "zero_film_identical"), None), (("film", "rows", 0, "fraction"), 0.01),
    (("cycles", "rows", 0, "pumps", 0, "power_W"), 1.0e5), (("cycles", "rows", 0, "turbines", 0, "mdot_kg_s"), 1.002), (("cycles", "rows", 0, "isp_loss_s"), 0.0), (("cycles", "rows", 29, "battery_mass_kg"), None),
    (("cycles", "rows", 29, "battery_power_W"), 1.0), (("cycles", "rows"), []),
    (("published_cycles", "rl10_table", "turbine_pressure_ratio"), 1.402 * 1.051), (("published_cycles", "mit_expander", "injector_pressure_max_Pa"), None),
    (("published_engines", "rl10_test", "TP3", "fuel_pump_discharge_Pa"), 1112.5 * V.PSI * 1.051), (("published_engines", "J-2", "turbine_flow_kg_s"), 7 * V.LB * 1.11),
    (("published_engines", "F-1"), {}), (("cycle_limits", "refused", "staged_too_much_pressure"), {}), (("cycle_limits", "labels", "expander"), "screening"),
    (("cycle_limits", "keys"), ["impeller_diameter_m"]), (("cycle_limits", "keys"), []),
    (("stability", "modes", 0, "modes_Hz", "1T"), 2346.0), (("stability", "modes", 1, "motor"), "liquid"), (("stability", "chug", 0, "dead_over_residence"), 1.0), (("stability", "coupling_flagged"), None),
    (("separation", "rows", 0, "expansion"), "underexpanded"), (("separation", "rows", 0, "summerfield"), False), (("separation", "rows", 0, "schmucker"), None),
    (("dry_mass", "engines", "J-2"), 3480 * V.LB * 2.01), (("dry_mass", "engines", "J-2"), 3480 * V.LB * 0.49), (("dry_mass", "parts_kg"), [10.0, 19.0]), (("dry_mass", "budget", "mass_after_kg"), 129.0),
    (("dry_mass", "budget", "label"), "calculated"), (("api", "cli_solve"), None), (("golden", "rows", 0, "status"), "fail"), (("unchanged", "rows", 3, "now"), "b"), (("unchanged", "before_commit"), "main"),
    (("speed", "full_solve_s"), 15.1), (("speed", "switched_on"), ["cycle"])]


@pytest.mark.parametrize("path,value", BAD)
def test_numbers_that_miss_by_a_little_fail(path, value):
    assert ENG[path[0]](edited(good_eng(), path, value))[0] is False


def test_the_pressurant_steps_agree_with_the_closed_form():
    for bottle, k in (("isothermal", 1.0), ("adiabatic", 5 / 3)):
        r = {**REGULATED, "bottle": bottle}
        assert V.helium_steps(r) == pytest.approx(k * 3e6 / (2077.1 * 300.0) / (1 - 5 / 30), rel=1e-5)


def test_the_chugging_limit_is_a_root_of_the_loop():
    import cmath
    for k in (1.05, 2.0, 5.0):
        w = math.sqrt(k * k - 1)
        assert abs(1 + 1j * w + k * cmath.exp(-1j * w * V.chug_limit(k))) < 1e-12


def test_no_new_code_is_a_failure(tmp_path):
    assert V.k1(tmp_path)[0] is False


def test_verdict():
    assert V.verdict([("a", True, "")], {"source": "cloud"}) == ("verify_T26: PASS (engine: cloud)", 0)
    assert V.verdict([("a", True, ""), ("b", None, "")], {})[1] == 1


def test_packaged_program_is_compared_number_by_number():
    import packaged
    a = {"p": 2.0e6, "rows": [{"q": 1.0}, {"q": 1e-9}], "solver": {"seconds": 1.0}, "name": "x", "ok": True}
    assert packaged.compare(a, {**a, "solver": {"seconds": 9.0}}) == (3, 0.0, "")
    n, worst, where = packaged.compare(a, {**a, "p": 2.0e6 * (1 + 1e-6)})
    assert n == 3 and 0.9e-6 < worst < 1.1e-6 and where == "p"
    assert packaged.compare(a, {**a, "rows": [{"q": 1.0}, {"q": 2e-9}]})[1] < 2e-3                      # a rounding rest beside large numbers of its kind
    assert packaged.compare(a, {k: v for k, v in a.items() if k != "p"})[1] == float("inf")
    assert packaged.compare({}, {})[1] == float("inf")


def test_u1_reads_pytests_own_line():
    noise = "\nWARNING: EqSolver_solve: Too many singular matrices encountered.\n"
    assert V.pytest_summary("....\n223 passed, 2 warnings in 61.20s (0:01:01)" + noise).startswith("223 passed")
    assert "1 failed" in V.pytest_summary("FAILED x - 3 passed\n1 failed, 222 passed in 60.00s" + noise)
    assert V.pytest_summary("") == "(no output)" and "passed" not in V.pytest_summary("ImportError" + noise)
