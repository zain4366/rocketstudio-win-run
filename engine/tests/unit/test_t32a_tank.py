"""T32a: the emptying N2O tank with liquid and vapour apart (HYB-02): its own limits, what it keeps, and how a project chooses it."""

import copy
import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from rocketstudio.hybrid import apart, feeds, golden, injector, module, motor, n2o

CASE = json.loads((Path(golden.__file__).resolve().parents[3] / "validation" / "cases" / "V-HYB-05" / "case.yaml").read_text(encoding="utf-8"))


def motor_with(**tank) -> dict:
    d = golden.demo_motor("n2o_blowdown")
    d["feed"]["tank"].update({"model": "liquid_vapour_apart", "inner_diameter_m": 0.12, **tank})
    return d


@pytest.fixture(scope="module")
def burn():
    return motor.simulate(motor_with(wall={"mass_kg": 2.0, "cp_J_kgK": 896.0}), {"dt_s": 0.01})


def test_the_published_test_is_met_and_its_own_factor_is_not_used():
    c = golden.blowdown_compare(CASE, 0.005)
    used = [p for p in c["points"] if p["p_meas_Pa"] >= 0.25 * c["p0_measured_Pa"]]
    assert len(used) >= 15 and max(abs(p["p_model_Pa"] / p["p_meas_Pa"] - 1.0) for p in used) <= 0.10
    assert abs(c["burn_time"]["model_s"] / c["burn_time"]["measured_s"] - 1.0) <= 0.10
    assert apart.EVAPORATION_FACTOR == pytest.approx(572.0) and 1300.0 not in apart.EVAPORATION_FACTORS.values()


def test_the_liquid_stays_warmer_than_the_vapour_and_the_pressure_below_its_vapour_pressure(burn):
    wet = [r for r in burn["records"][5:] if r["liquid_mass_kg"] > 0.02]
    assert len(wet) > 200
    assert all(r["T_tank_K"] > r["T_vapour_K"] for r in wet)
    assert all(r["p_tank_Pa"] < n2o.sat(r["T_tank_K"]).p for r in wet)


def test_mass_and_energy_are_kept(burn):
    m, y = burn["motor"], burn["y_end"]
    feed = m.feed
    assert feed.m0 - feed.mass(y[motor.N_BASE:], 0.0) == pytest.approx(y[2], rel=1e-9)
    i = CASE["inputs"]
    r = golden.drain(i, 0.01, 2.0, {"model": i["tank_model"], "inner_diameter_m": i["tank_inner_diameter_m"]})
    f = r["feed"]
    assert f.energy(f.init()) - f.energy(r["y"]) == pytest.approx(r["gone_J"], rel=1e-9)


def test_an_endless_evaporation_gives_back_the_tank_in_balance():
    """With fifty times the factor the liquid stays within a fraction of a kelvin of its surface: the older model."""
    d = {"kind": "n2o_blowdown", "tank": {"volume_m3": 0.006, "temperature_K": 290.0, "fill_fraction": 0.85}, "injector": {"cd": 0.65, "holes": 12, "hole_diameter_m": 0.0015}}
    old = feeds.make(copy.deepcopy(d))
    d["tank"].update(model="liquid_vapour_apart", inner_diameter_m=0.12)
    new = feeds.make(d)
    new.factor = 3e4
    ys = [old.init(), new.init()]
    for k, f in enumerate((old, new)):
        y = ys[k]
        for _ in range(1000):
            a = f.derivs(y, f.deliver(y, 2.0e6, 0.0, {}))
            mid = [u + 0.001 * v for u, v in zip(y, a)]
            b = f.derivs(mid, f.deliver(mid, 2.0e6, 0.0, {}))
            y = [u + 0.002 * v for u, v in zip(y, b)]
        ys[k] = y
    assert new.pressure(ys[1], {}) == pytest.approx(old.tank(ys[0]).p, rel=0.01)


def test_a_wall_warms_the_tank():
    cold = motor.simulate(motor_with(), {"dt_s": 0.01})["records"]
    warm = motor.simulate(motor_with(wall={"mass_kg": 3.0, "cp_J_kgK": 896.0}), {"dt_s": 0.01})["records"]
    at = min(len(cold), len(warm)) - 20
    assert warm[at]["p_tank_Pa"] > cold[at]["p_tank_Pa"] * 1.005


def test_the_vapour_has_a_coefficient_of_its_own():
    a = motor.simulate(motor_with(), {"dt_s": 0.01})
    d = motor_with()
    d["feed"]["injector"]["cd_vapour"] = 0.42
    b = motor.simulate(d, {"dt_s": 0.01})
    at = a["events"][0]["t_s"]
    assert a["motor"].feed.cd_vapour == apart.CD_VAPOUR == 0.84 and b["events"][0]["t_s"] == pytest.approx(at, abs=1e-6)          # the liquid does not know it
    after = [next(r["mdot_ox_kg_s"] for r in s["records"] if r["t_s"] > at + 0.02) for s in (a, b)]
    assert after[1] / after[0] == pytest.approx(0.5, rel=0.05)


def test_flow_of_boiling_liquid_ends_where_the_pressures_meet_and_joins_the_saturated_flow():
    T = 285.0
    pv = n2o.sat(T).p
    f = injector.two_phase(T, 0.9 * pv, 0.9 * pv * (1 - 1e-9), 0.6, 1e-5, flashing=True)
    assert f.dyer < 1e-3 * injector.two_phase(T, pv, 2.0e6, 0.6, 1e-5).dyer
    a, b = injector.two_phase(T, pv * (1 - 1e-6), 2.0e6, 0.6, 1e-5, flashing=True), injector.two_phase(T, pv, 2.0e6, 0.6, 1e-5)
    assert a.dyer == pytest.approx(b.dyer, rel=1e-4) and a.hem == pytest.approx(b.hem, rel=1e-4)
    with pytest.raises(injector.InjectorError):
        injector.two_phase(T, 0.9 * pv, 2.0e6, 0.6, 1e-5)                                              # a tank in balance never asks for this


def test_transport_properties_against_other_tables():
    """Air Liquide's gas encyclopedia at 0 degC and 1 atm: 13.63 uPa s and 16.46 mW/(m K); the liquid's against the ESDU range it is given for."""
    assert apart.vapour_viscosity(273.15) == pytest.approx(13.63e-6, rel=0.03)
    assert apart.vapour_conductivity(273.15) == pytest.approx(16.46e-3, rel=0.06)
    assert 0.09 < apart.liquid_conductivity(280.0) < 0.11 and apart.liquid_conductivity(300.0) == apart.liquid_conductivity(283.15)
    assert 5e-5 < apart.liquid_viscosity(283.0) < 1e-4 < 1.5e-4 < apart.liquid_viscosity(230.0)


def test_inputs_say_what_is_missing():
    d = golden.demo_motor("n2o_blowdown")
    d["feed"]["tank"]["model"] = "liquid_vapour_apart"
    with pytest.raises(ValidationError, match="inner_diameter_m"):
        module.HybridInputs.model_validate(d)
    with pytest.raises(feeds.FeedError) as e:
        feeds.make(d["feed"])
    assert e.value.field == "feed.tank.inner_diameter_m" and e.value.fix
    d = golden.demo_motor("n2o_pressurant")
    d["feed"]["tank"].update(model="liquid_vapour_apart", inner_diameter_m=0.1)
    with pytest.raises(ValidationError, match="self-pressurising"):
        module.HybridInputs.model_validate(d)


def test_the_stored_result_names_its_model():
    v, w, creds = module.run_simulate(motor_with(), {"dt_s": 0.01})
    assert v["tank"]["choice"] == "liquid_vapour_apart" and v["tank"]["cd_vapour"] == 0.84
    cur = v["nominal"]["curves"]
    assert len(cur["T_vapour_K"]) == len(cur["t_s"]) and all(math.isfinite(x) for x in cur["T_vapour_K"])
    assert any(c.method_id == "hybrid.feed.n2o_blowdown_apart" for c in creds)
    assert not any("homogeneous equilibrium model" in e for e in v["effects_left_out"])
    old, _, _ = module.run_simulate(golden.demo_motor("n2o_blowdown"), {"dt_s": 0.01})
    assert "choice" not in old["tank"] and "T_vapour_K" not in old["nominal"]["curves"]


def test_a_new_motor_starts_with_it_and_the_sizing_does_not():
    from rocketstudio.api import t19
    d = t19.defaults(None)
    new = d["simulate"]["n2o_blowdown"]
    assert new["feed"]["tank"]["model"] == "liquid_vapour_apart" and "model" not in d["sizing"]["n2o_blowdown"]["feed"]["tank"]
    module.HybridInputs.model_validate(new)
