"""T26, LIQ-03, LIQ-06, LIQ-10: pressure budget, coupled solve, valves and lines."""

from __future__ import annotations

import math

import pytest
from t26_helpers import small, solve, solved

from rocketstudio.liquid import feed


class Gas:
    """A gas whose c* does not depend on anything: the coupled solve then has a closed form."""

    def at(self, pc, of):
        return {"cstar_m_s": 1500.0}


def closed(supply, resistance, at):
    """pc from a quadratic when both streams share one supply pressure: k sqrt(ps - pc) = pc At / c*."""
    k = 1.0 / math.sqrt(resistance["oxidizer"]) + 1.0 / math.sqrt(resistance["fuel"])
    a = at / 1500.0
    b = (k / a) ** 2
    return 0.5 * (-b + math.sqrt(b * b + 4.0 * b * supply))


def test_LIQ_03_against_a_closed_form():
    res = {"oxidizer": 4.0e5, "fuel": 9.0e5}
    r = feed.coupled(Gas(), 1.0, 1e-3, {"oxidizer": 3e6, "fuel": 3e6}, res, 1.0e6, 1.5)
    assert r["converged"] and r["pc_Pa"] == pytest.approx(closed(3e6, res, 1e-3), rel=1e-8) and r["of"] == pytest.approx(1.5, rel=1e-9)


@pytest.mark.parametrize(("supply", "words"), [({"oxidizer": 9e6, "fuel": 1e6}, "oxidizer"), ({"oxidizer": 1e6, "fuel": 9e6}, "fuel"), ({"oxidizer": 0.0, "fuel": 0.0}, "no pressure")])
def test_LIQ_03_without_a_common_pressure_there_are_no_numbers(supply, words):
    r = feed.coupled(Gas(), 1.0, 1e-3, supply, {"oxidizer": 4e5, "fuel": 4e5}, 1e6, 1.0)
    assert r["status"] == "not_converged" and words in r["message"] and "pc_Pa" not in r and "of" not in r


def test_LIQ_03_at_its_own_pressures_the_engine_gives_its_design_point():
    v = solved("small")
    c = v["coupled"]
    assert c["converged"] and c["pc_Pa"] == pytest.approx(2.0e6, rel=1e-8) and c["of"] == pytest.approx(1.4, rel=1e-8)


def test_LIQ_03_more_tank_pressure_more_chamber_pressure():
    p = solved("small")["feed"]["supply_Pa"]
    c = [solve(small(tanks={"burn_time_s": 10.0, **{f"{s}_Pa": f * p[s] for s in p}}))["coupled"]["pc_Pa"] for f in (0.9, 1.0, 1.1)]
    assert c[0] < c[1] < c[2]


def test_LIQ_03_a_mixture_away_from_the_design_is_said():
    p = solved("small")["feed"]["supply_Pa"]
    v = solve(small(tanks={"burn_time_s": 10.0, "oxidizer_Pa": 1.15 * p["oxidizer"], "fuel_Pa": p["fuel"]}))
    assert v["coupled"]["of"] > 1.45 and any("mixture ratio of" in w for w in v["warnings"])


def test_LIQ_06_the_budget_adds_up_and_names_its_items():
    spec = {"line_diameter_m": 0.02, "line_length_m": 2.0, "fittings_k": 3.0, "valve_cv": 6.0, "extra_dp_Pa": 5e4}
    b = feed.budget("fuel", 1.2, 800.0, 2e6, 4e5, spec, jacket_dp=3e5, turbine={"turbine": 1e6, "preburner": 0.0})
    assert [i["id"] for i in b["items"]] == ["chamber", "injector", "turbine", "jacket", "valve", "line", "extra"]
    assert sum(i["dp_Pa"] for i in b["items"]) == pytest.approx(b["supply_Pa"], rel=1e-14) and b["losses_Pa"] == pytest.approx(b["supply_Pa"] - 2e6)


def test_LIQ_10_valve_and_line():
    assert feed.valve_drop(999.016 * 6.30901964e-5 * 5.0, 999.016, 5.0) == pytest.approx(6894.757, rel=1e-6)            # 5 gpm of water through Cv 5: one psi
    v = 2.0 / (1000.0 * math.pi / 4.0 * 0.03 ** 2)
    assert feed.line_drop(2.0, 1000.0, 0.03, 4.0, 0.02, 1.5) == pytest.approx((0.02 * 4.0 / 0.03 + 1.5) * 500.0 * v * v, rel=1e-12)
    assert 2.0 / (1000.0 * math.pi / 4.0 * feed.line_diameter(2.0, 1000.0) ** 2) == pytest.approx(feed.LINE_VELOCITY)


def test_LIQ_10_a_valve_of_the_library_brings_its_source():
    v = solve(small(feed={"kind": "pressure_fed", "oxidizer": {"valve_id": "bv-1/2"}}))
    i = next(x for x in v["feed"]["oxidizer"]["items"] if x["id"] == "valve")
    assert "MS-01-146" in i["source"] and i["dp_Pa"] > 0
