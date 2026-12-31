"""T26, LIQ-17, LIQ-09: pump cycles. The balances are repeated here with plain formulas."""

from __future__ import annotations

import math

import pytest
from t26_helpers import preset, refused, solve, solved

from rocketstudio.liquid import cycles, engine
from rocketstudio.liquid.library import G0, LiquidError

ENGINE = {"mdot_oxidizer": 10.0, "mdot_fuel": 4.0, "rho_oxidizer": 1140.0, "rho_fuel": 800.0, "inlet_oxidizer_Pa": 3e5, "inlet_fuel_Pa": 3e5, "discharge_oxidizer_Pa": 7e6, "discharge_fuel_Pa": 9e6, "eta_pump_oxidizer": 0.65, "eta_pump_fuel": 0.6, "eta_mechanical": 0.98, "isp_vac_s": 320.0, "isp_s": 290.0, "ambient_Pa": 0.0}
GAS = {"gas": cycles.IdealGas(2600.0, 1.12), "of": 0.4, "source": "test"}


def shaft(mdot, rho, dp, eta):
    return mdot * dp / rho / eta


def test_LIQ_17_a_pump_by_hand():
    p = cycles.pump("Fuel pump", "fuel", 4.0, 800.0, 3e5, 9e6, 0.6)
    assert p["head_m"] == pytest.approx(8.7e6 / 800.0 / G0) and p["power_W"] == pytest.approx(shaft(4.0, 800.0, 8.7e6, 0.6)) and p["volume_flow_m3_s"] == pytest.approx(0.005)
    with pytest.raises(LiquidError) as e:
        cycles.pump("Fuel pump", "fuel", 4.0, 800.0, 3e5, 3e5, 0.6)
    assert e.value.code == "PUMP_WITHOUT_RISE"


def test_LIQ_17_a_gas_generator_by_hand():
    a = cycles.gas_generator(ENGINE, GAS, 900.0, 5e6, 3e5, 0.55)
    w = 0.55 * 2600.0 * 900.0 * (1.0 - (3e5 / 5e6) ** (0.12 / 1.12))
    of = 0.4
    per = shaft(of / (1 + of), 1140.0, 6.7e6, 0.65) + shaft(1 / (1 + of), 800.0, 8.7e6, 0.6)                 # the generator's own propellant is pumped as well
    m = (shaft(10.0, 1140.0, 6.7e6, 0.65) + shaft(4.0, 800.0, 8.7e6, 0.6)) / (0.98 * w - per)
    assert a["generator"]["mdot_kg_s"] == pytest.approx(m, rel=1e-9) and abs(a["balance_rel"]) < 1e-9
    assert a["isp_vac_s"] == pytest.approx((14.0 * 320.0 + m * a["exhaust_isp_vac_s"]) / (14.0 + m)) and a["isp_loss_s"] == pytest.approx(320.0 - a["isp_vac_s"])


def test_LIQ_17_two_turbines_in_series_each_drive_their_pump():
    a = cycles.gas_generator(ENGINE, GAS, 900.0, 5e6, 3e5, 0.55, "series")
    fuel, ox = a["turbines"]
    assert fuel["outlet_Pa"] == pytest.approx(ox["inlet_Pa"]) and fuel["outlet_K"] == pytest.approx(ox["inlet_K"]) and ox["outlet_Pa"] == pytest.approx(3e5, rel=1e-6)
    assert 0.98 * fuel["power_W"] == pytest.approx(a["pumps"][1]["power_W"], rel=1e-9) and 0.98 * ox["power_W"] == pytest.approx(a["pumps"][0]["power_W"], rel=1e-9)


def test_LIQ_17_an_electric_pump_by_hand():
    a = cycles.electric_pump(ENGINE, 100.0, 0.9, 7.2e5, 5000.0, 5000.0)
    need = shaft(10.0, 1140.0, 6.7e6, 0.65) + shaft(4.0, 800.0, 8.7e6, 0.6)
    assert a["battery_power_W"] == pytest.approx(need / 0.9) and a["battery_mass_kg"] == pytest.approx(max(need / 0.9 * 100.0 / 7.2e5, need / 0.9 / 5000.0)) and a["battery_set_by"] == "power" and a["motor_mass_kg"] == pytest.approx(need / 5000.0)
    assert cycles.electric_pump(ENGINE, 300.0, 0.9, 7.2e5, 5000.0, 5000.0)["battery_set_by"] == "energy"
    with pytest.raises(LiquidError) as e:
        cycles.electric_pump(ENGINE, 0.0)
    assert e.value.field == "tanks.burn_time_s"


@pytest.mark.parametrize("name", ["gas_generator", "expander"])
def test_LIQ_17_whole_engines_balance(name):
    c = solved(name)["cycle"]
    assert abs(c["balance_rel"]) < 1e-8 and c["mechanical_efficiency"] * sum(t["power_W"] for t in c["turbines"]) == pytest.approx(sum(p["power_W"] for p in c["pumps"]), rel=1e-8)
    assert c["label"] == "screening: not turbomachinery design"


def test_LIQ_17_a_cycle_that_cannot_balance_says_up_to_where_it_could():
    d = preset("expander")
    e = refused({**d, "operating": {**d["operating"], "pc_Pa": 1.2e7}})
    assert e.code == "NO_BALANCE" and "bar" in e.fix and e.pc_max_Pa and 3.0e6 < e.pc_max_Pa < 1.2e7
    x = refused(preset("gas_generator", cycle={"exhaust_Pa": 9.0e6}))
    assert x.code == "NO_TURBINE_DROP" and x.field == "cycle.exhaust_Pa"


def test_LIQ_17_a_fuel_that_does_not_make_a_clean_gas_cannot_drive_an_expander():
    e = refused(preset("gas_generator", cycle={"kind": "expander"}))
    assert e.code in ("NO_DRIVE_GAS", "MISSING_FIELD", "NO_BALANCE") and e.why and e.fix


def test_LIQ_17_a_hotter_generator_burns_less():
    a, b = (solve(preset("expander", cycle={"kind": "gas_generator", "turbine_inlet_K": t}))["cycle"]["generator"] for t in (850.0, 1000.0))
    assert a["of"] < b["of"] and a["mdot_kg_s"] > b["mdot_kg_s"]
    a, b = (solve(preset("gas_generator", cycle={"kind": "gas_generator", "turbine_inlet_K": t}))["cycle"]["generator"] for t in (850.0, 1000.0))
    assert a["mdot_kg_s"] > b["mdot_kg_s"] and "SP-8110" in a["source"]                         # kerosene: NASA's table


def test_LIQ_17_drive_gas_leaves_at_the_temperature_asked_for():
    from rocketstudio.thermo.api import clear_cache
    clear_cache()
    g = cycles.drive_gas("LOX", "LH2", 920.0, 4.0e6)
    assert 0.7 < g["of"] < 1.1 and g["gamma"] == pytest.approx(1.364, rel=0.01) and g["cp_J_kgK"] == pytest.approx(7997.0, rel=0.01)     # NASA SP-8110's table for this gas


def test_LIQ_09_nothing_of_a_pump_or_turbine_to_build():
    """The app balances powers. It draws no impeller, blade or inducer."""
    def keys(v):
        if isinstance(v, dict):
            for k, x in v.items():
                yield str(k).lower()
                yield from keys(x)
        elif isinstance(v, list):
            for x in v:
                yield from keys(x)
    found = set(keys(solved("gas_generator"))) | set(keys(solved("expander")))
    assert not [k for k in found if any(w in k for w in ("impeller", "blade", "inducer", "volute", "diffuser_angle", "vane"))]


def test_LIQ_17_the_comparison_keeps_every_row():
    from rocketstudio.liquid import module
    v = engine.solve(module.plain(module.LiquidInputs.model_validate(preset("expander", cycle={"kind": "electric_pump"}))))
    rows = {k: engine.cycle_or_refusal(k, {}, v["_known"]) for k in cycles.CYCLES}
    assert set(rows) == set(cycles.CYCLES) and rows["expander"]["status"] == "balanced" and rows["expander"]["pc_max_Pa"] > 3.0e6
    assert rows["gas_generator"]["pc_max_Pa"] is None and all(r["status"] == "balanced" or r["error"]["fix"] for r in rows.values())
    assert math.isfinite(rows["staged_combustion"].get("result", {}).get("isp_vac_s", 0.0))
