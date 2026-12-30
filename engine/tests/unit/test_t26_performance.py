"""T26, LIQ-01, LIQ-02, LIQ-04, LIQ-07: operating point, one target, chamber, expansion."""

from __future__ import annotations

import math

import numpy as np
import pytest
from t26_helpers import refused, small, solve, solved

from rocketstudio.liquid import chamber, performance


def test_LIQ_01_the_numbers_belong_together():
    v = solved("small")
    p, c = v["performance"], v["chamber"]
    assert p["thrust_vac_N"] == pytest.approx(5000.0, rel=1e-12)
    assert p["mdot_oxidizer_kg_s"] / p["mdot_fuel_kg_s"] == pytest.approx(1.4, rel=1e-12)
    assert p["mdot_kg_s"] == pytest.approx(2.0e6 * p["throat_area_m2"] / p["cstar_m_s"], rel=1e-12)
    assert p["thrust_vac_N"] == pytest.approx(p["cf_vac"] * 2.0e6 * p["throat_area_m2"], rel=1e-12)
    assert p["thrust_vac_N"] - p["thrust_N"] == pytest.approx(101325.0 * c["exit_area_m2"], rel=1e-9)
    assert p["cstar_m_s"] == pytest.approx(0.96 * p["cstar_ideal_m_s"], rel=1e-12) and p["cf_vac"] == pytest.approx(0.95 * p["cf_vac_ideal"], rel=1e-12)


def test_LIQ_01_an_entered_efficiency_is_named_as_entered():
    v = solve(small(efficiency={"cstar": 0.9, "nozzle": 0.93}))
    assert v["performance"]["efficiency_source"] == "entered" and v["performance"]["cstar_m_s"] == pytest.approx(0.9 * v["performance"]["cstar_ideal_m_s"])


def test_LIQ_01_area_ratio_or_exit_pressure():
    a = solve(small())["performance"]
    b = solve(small(operating={"pc_Pa": 2.0e6, "of": 1.4, "eps": None, "pe_Pa": a["pe_Pa"]}))["performance"]
    assert b["eps"] == pytest.approx(4.0, rel=2e-3)


@pytest.mark.parametrize(("kind", "section", "key"), [("mass_flow", "performance", "mdot_kg_s"), ("throat_diameter", "performance", "throat_diameter_m")])
def test_LIQ_02_another_target_finds_the_same_engine(kind, section, key):
    v = solved("small")
    w = solve(small(target={"kind": kind, "value": v[section][key]}))
    for k in ("thrust_vac_N", "throat_area_m2", "mdot_fuel_kg_s"):
        assert w["performance"][k] == pytest.approx(v["performance"][k], rel=1e-9)


def test_LIQ_02_a_tank_pressure_needs_a_line_and_enough_pressure():
    line = {"kind": "pressure_fed", "oxidizer": {"line_diameter_m": 0.015, "line_length_m": 1.0}}
    assert refused(small(target={"kind": "tank_pressure", "value": 3e6})).field == "feed.oxidizer.line_diameter_m"
    e = refused(small(target={"kind": "tank_pressure", "value": 2.2e6}, feed=line))
    assert e.code == "TANK_BELOW_CHAMBER" and e.fix and "24 bar" in e.why
    assert solve(small(target={"kind": "tank_pressure", "value": 2.8e6}, feed=line))["feed"]["oxidizer"]["supply_Pa"] == pytest.approx(2.8e6, rel=1e-9)
    assert refused(small(target={"kind": "tank_pressure", "value": 3e6}, feed={"kind": "pump_fed"})).code == "BAD_TARGET"


def test_LIQ_04_volume_and_shape_of_the_chamber():
    v = solved("small")
    c, k = v["chamber"], v["contour"]
    assert c["volume_m3"] == pytest.approx(c["lstar_m"] * c["throat_area_m2"], rel=1e-9)
    x, r = np.array(k["x_m"]), np.array(k["r_m"])
    assert np.all(np.diff(x) > 0) and 2.0 * r.min() == pytest.approx(c["throat_diameter_m"], rel=1e-9) and 2.0 * r[0] == pytest.approx(c["chamber_diameter_m"], rel=1e-9) and 2.0 * r[-1] == pytest.approx(c["exit_diameter_m"], rel=1e-6)
    up = x <= 0
    assert np.trapezoid(math.pi * r[up] ** 2, x[up]) == pytest.approx(c["volume_m3"], rel=5e-3)         # the drawn wall holds the volume asked for


def test_LIQ_04_a_chamber_shorter_than_its_own_cone_is_refused():
    e = refused(small(chamber={"lstar_m": 0.05}))
    assert e.code == "CHAMBER_TOO_SHORT" and e.fix


def test_LIQ_04_residence_time():
    t = chamber.residence_time(1e-3, 2.0, 2e6, 3000.0, 0.024)
    assert t == pytest.approx(2e6 * 1e-3 / (8.314462618 / 0.024 * 3000.0) / 2.0, rel=1e-9)


def test_LIQ_07_expansion_is_named_rightly():
    assert performance.expansion(5e4, 101325.0) == "overexpanded" and performance.expansion(2e5, 101325.0) == "underexpanded"
    v = solve(small(operating={"pc_Pa": 2.0e6, "of": 1.4, "eps": 40.0}))
    assert all(c["separates"] for c in v["separation"]["criteria"]) and any("Flow separation expected" in w for w in v["warnings"])
    w = solve(small(operating={"pc_Pa": 2.0e6, "of": 1.4, "eps": 40.0, "ambient_p_Pa": 0.0}))
    assert not any(c["separates"] for c in w["separation"]["criteria"]) and not any("separation" in x for x in w["warnings"])


def test_LIQ_01_an_expansion_CEA_cannot_follow_is_explained():
    e = refused(small(propellant={"oxidizer": "LOX", "fuel": "LH2"}, operating={"pc_Pa": 3.05e6, "of": 0.52, "eps": 99.0}))
    assert e.code == "EXPANSION_NOT_SOLVED" and "area ratio" in e.fix
