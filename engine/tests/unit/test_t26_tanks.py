"""T26, LIQ-06, LIQ-10, STR-03: tanks, bottle, blowdown."""

from __future__ import annotations

import math

import pytest
from t26_helpers import refused, small, solve, solved

from rocketstudio.liquid import library, tanks
from rocketstudio.liquid.library import LiquidError


@pytest.mark.parametrize("shape", ["cylinder", "sphere"])
def test_STR_03_volume_wall_and_mass(shape):
    t = tanks.vessel(0.2, 3e6, shape, strength=250e6, density=2700.0)
    r, L = t["radius_m"], t["cylinder_length_m"]
    assert math.pi * r * r * L + 4.0 / 3.0 * math.pi * r ** 3 == pytest.approx(0.2, rel=1e-12)
    assert t["wall_required_m"] == pytest.approx((1.0 if shape == "cylinder" else 0.5) * 3e6 * r * t["safety_factor"] / 250e6, rel=1e-12)
    assert t["mass_kg"] == pytest.approx((2.0 * math.pi * r * L + 4.0 * math.pi * r * r) * t["wall_m"] * 2700.0, rel=1e-12)
    assert t["safety_factor_reached"] == pytest.approx(t["safety_factor"], rel=1e-9) and t["state"] == "ok"


def test_STR_03_a_thin_wall_you_have_is_judged():
    t = tanks.vessel(0.2, 3e6, wall=0.001)
    assert t["wall_m"] == 0.001 and t["wall_from"] == "entered" and t["safety_factor_reached"] < 1.0 and t["state"] != "ok"


def test_STR_03_a_radius_that_holds_too_much():
    with pytest.raises(LiquidError) as e:
        tanks.vessel(0.01, 3e6, radius=0.5)
    assert e.value.code == "TANK_TOO_WIDE" and "mm" in e.value.fix


def test_LIQ_10_ullage_and_residuals():
    v = tanks.volume(100.0, 1000.0, 0.1)
    assert v["volume_m3"] == pytest.approx(0.1 / 0.9) and v["ullage_m3"] == pytest.approx(v["volume_m3"] * 0.1)
    e = solve(small(tanks={"burn_time_s": 20.0, "residual_fraction": 0.05, "ullage_fraction": 0.08}))
    t = e["tanks"]["fuel"]
    assert t["used_kg"] == pytest.approx(20.0 * e["engine"]["mdot_fuel_kg_s"]) and t["loaded_kg"] == pytest.approx(1.05 * t["used_kg"]) and t["ullage_fraction"] == pytest.approx(0.08)


def test_LIQ_06_two_limits_for_the_bottle():
    g = library.pressurant("helium")
    m = tanks.regulated_mass(g, 0.5, 2e6, 30e6, 3e6, 290.0)
    assert m["isothermal_kg"] == pytest.approx(2e6 * 0.5 / (g["R_J_kgK"] * 290.0) / 0.9) and m["adiabatic_kg"] == pytest.approx(g["gamma"] * m["isothermal_kg"])
    b = tanks.bottle("helium", 1.0, 30e6, 290.0)
    assert b["volume_m3"] * b["density_kg_m3"] == pytest.approx(1.0) and 1.1 < b["compressibility"] < 1.2                    # helium at 300 bar is 14 % less dense than an ideal gas


def test_LIQ_06_a_bottle_that_cannot_feed_is_refused_with_its_numbers():
    e = refused(small(pressurant={"mode": "regulated", "bottle_Pa": 3.0e6}))
    assert e.code == "BOTTLE_TOO_LOW" and "30 bar" in e.message and e.fix


def test_LIQ_06_blowdown():
    assert tanks.blowdown_end(3e6, 0.1, 0.2) == pytest.approx(1.5e6) and tanks.blowdown_end(3e6, 0.1, 0.2, 1.4) == pytest.approx(3e6 * 0.5 ** 1.4)
    v = solve(small(tanks={"burn_time_s": 10.0, "ullage_fraction": 0.5}, pressurant={"mode": "blowdown", "gas": "nitrogen"}))
    assert v["end_of_burn"]["converged"] and v["end_of_burn"]["pc_Pa"] < v["coupled"]["pc_Pa"]
    w = solve(small(tanks={"burn_time_s": 10.0, "ullage_fraction": 0.05}, pressurant={"mode": "blowdown"}))
    t = w["pressurant"]["tanks"][0]
    assert t["ratio"] > 10 and not w["end_of_burn"]["converged"] and "pc_Pa" not in w["end_of_burn"]                    # a twentieth of the pressure feeds nothing: no numbers, a warning
    assert any("no longer feed the chamber" in x for x in w["warnings"])


def test_LIQ_10_without_a_burn_time_there_are_no_tanks():
    d = small()
    d["tanks"] = {}
    v = solve(d)
    assert v["tanks"] is None and v["coupled"]["converged"]


def test_STR_03_a_material_without_a_published_strength_asks_for_it():
    e = refused(small(tanks={"burn_time_s": 10.0, "material": "Cardboard"}))
    assert e.field.startswith("tanks.") and e.fix
    v = solve(small(tanks={"burn_time_s": 10.0, "material": "my alloy", "strength_Pa": 400e6, "density_kg_m3": 2800.0}))
    assert v["tanks"]["material"]["source"] == "entered" and solved("small")["tanks"]["material"]["source"] != "entered"
