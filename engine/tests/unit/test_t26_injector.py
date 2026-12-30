"""T26, LIQ-05: injector elements, momentum ratio, packing."""

from __future__ import annotations

import math

import pytest

from rocketstudio.liquid import injector
from rocketstudio.liquid.library import LiquidError

BASE = {"mdot_ox": 2.0, "mdot_fuel": 1.4, "rho_ox": 1140.0, "rho_fuel": 790.0, "pc": 2.0e6, "chamber_diameter": 0.12}


@pytest.mark.parametrize("element", list(injector.ELEMENTS))
def test_LIQ_05_every_element_passes_its_flow(element):
    d = injector.design(element, **BASE)
    ox, fu = d["streams"]
    for s, m in ((ox, 2.0), (fu, 1.4)):
        assert injector.flow(s["cd"], s["total_area_m2"], s["density_kg_m3"], s["dp_Pa"]) == pytest.approx(m, rel=1e-12)
        if s["orifices"] and s["diameter_m"]:
            assert s["orifices"] * math.pi / 4.0 * s["diameter_m"] ** 2 == pytest.approx(s["total_area_m2"], rel=1e-12)
    assert d["momentum_ratio_ox_fuel"] == pytest.approx(2.0 * ox["velocity_m_s"] / (1.4 * fu["velocity_m_s"]), rel=1e-12)
    assert sum(r["elements"] for r in d["rings"]) == (d["elements"] if element != "pintle" else 0)
    assert d["label"] == "screening" and all(d["sources"].values())


def test_LIQ_05_a_real_element_has_whole_holes():
    d = injector.design("triplet", **BASE)
    ox, fu = d["streams"]
    per_o, per_f = injector.ELEMENTS["triplet"]
    assert ox["orifices"] == per_o * d["elements"] and fu["orifices"] == per_f * d["elements"]


def test_LIQ_05_holes_that_exist_set_the_pressure_drop():
    given = {"oxidizer": {"orifices": 40, "diameter_m": 0.002}, "fuel": {"orifices": 40, "diameter_m": 0.0015}}
    d = injector.design("doublet", **BASE, spec=given)
    ox = d["streams"][0]
    assert ox["given"] and ox["dp_Pa"] == pytest.approx((2.0 / (ox["cd"] * 40 * math.pi / 4.0 * 0.002 ** 2)) ** 2 / (2.0 * 1140.0), rel=1e-12)
    assert d["of_at_equal_drop"] == pytest.approx(ox["cd"] * 0.002 ** 2 * math.sqrt(1140.0) / (d["streams"][1]["cd"] * 0.0015 ** 2 * math.sqrt(790.0)), rel=1e-12)
    assert any("need different pressures" in w for w in d["warnings"])


def test_LIQ_05_too_little_metal_between_holes_is_said():
    web = injector.ligament(0.01, 12, 0.004)
    assert web["ligament_m"] == pytest.approx(0.02 * math.sin(math.pi / 12) - 0.004) and web["warned"]
    d = injector.design("pintle", **BASE, spec={"pintle_diameter_m": 0.012})
    assert any("Too little metal" in w for w in d["warnings"])


def test_LIQ_05_a_single_hole_has_no_neighbour():
    d = injector.design("doublet", 0.01, 0.007, 1140.0, 790.0, 2.0e6, 0.02)
    assert d["elements"] == 1 and d["packing"] == []


@pytest.mark.parametrize(("spec", "words"), [({"oxidizer": {"dp_over_pc": 0.05}}, "Low drops invite chugging"), ({"oxidizer": {"cd": 0.3}}, "Cd 0.3"), ({"impingement_rad": math.radians(100.0)}, "jets meet at 100 deg"), ({"elements": 3000}, "clog easily")])
def test_LIQ_05_guidance_speaks_up(spec, words):
    assert any(words in w for w in injector.design("doublet", **BASE, spec=spec)["warnings"])


def test_LIQ_05_equal_momenta_leave_along_the_axis():
    d = injector.design("doublet", 1.0, 1.0, 1000.0, 1000.0, 2e6, 0.1)
    assert d["detail"]["resultant_rad"] == pytest.approx(0.0, abs=1e-12) and d["detail"]["resultant_towards"] == "axis"
    assert injector.design("triplet", **BASE)["detail"]["resultant_rad"] == 0.0


def test_LIQ_05_an_unknown_element_is_refused():
    with pytest.raises(LiquidError) as e:
        injector.design("shower", **BASE)
    assert e.value.code == "UNKNOWN_ELEMENT" and "showerhead" in e.value.fix
