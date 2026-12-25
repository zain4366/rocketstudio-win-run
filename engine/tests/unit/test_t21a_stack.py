"""T21a, SOL-14: the solver for segments of different propellants, against tools/t21a/segment_sum.py, which shares no code with it."""

from __future__ import annotations

import copy

import numpy as np
import pytest
from t21a_helpers import NAMES, segment_sum, solve, solved, two


@pytest.mark.parametrize("name", sorted(segment_sum.STACKS))
def test_against_the_segment_sum(name):
    s = segment_sum.STACKS[name]
    want = segment_sum.solve(s, dt=8e-3)
    v = solve(segment_sum.motor_inputs(s), {"transients": False}).values
    n = v["nominal"]
    for k in ("pc_max_Pa", "total_impulse_vac_Ns", "burn_time_s"):
        assert n[k] == pytest.approx(want[k], rel=1e-4), k
    assert [r["t_burnout_s"] for r in v["by_segment"]["segments"]] == pytest.approx(want["burnout_s"], rel=1e-4)


def test_the_shares_add_up_to_the_motor():
    v = solved("two")
    n, by = v["nominal"], v["by_segment"]
    assert by["mixed"] and [p["name"] for p in by["propellants"]] == list(NAMES)
    assert sum(r["total_impulse_Ns"] for r in by["segments"]) == pytest.approx(n["total_impulse_Ns"], rel=1e-9)
    assert sum(r["impulse_fraction"] for r in by["segments"]) == pytest.approx(1.0, abs=1e-9)
    assert sum(r["propellant_mass_kg"] for r in by["segments"]) == pytest.approx(n["propellant_mass_kg"], rel=1e-9)
    c = by["curves"]
    assert np.allclose(np.sum(c["share"], axis=0), 1.0, atol=1e-5)
    assert np.max(c["thrust_amb_N"]) == pytest.approx(n["peak_thrust_N"], rel=1e-5)


def test_the_steeper_propellant_burns_faster_above_its_crossing():
    segs = solved("two")["by_segment"]["segments"]
    assert segs[1]["t_burnout_s"] < 0.9 * segs[0]["t_burnout_s"]
    assert segs[0]["t_burnout_s"] == pytest.approx(segs[2]["t_burnout_s"], rel=1e-9)


def test_order_of_the_segments_does_not_change_the_thrust():
    m = two()
    m["segments"] = [m["segments"][i] for i in (1, 0, 2)]
    a, b = solve(m).values, solved("two")
    assert a["nominal"]["total_impulse_Ns"] == pytest.approx(b["nominal"]["total_impulse_Ns"], rel=1e-9)
    # but the gas of the segments ahead passes through other ports
    assert a["by_segment"]["segments"][0]["core"]["mach_max"] != pytest.approx(b["by_segment"]["segments"][0]["core"]["mach_max"], rel=1e-3)


def test_hot_and_cold_take_each_propellants_own_sensitivity():
    m = two()
    m["propellant"]["burn_rate"]["sigma_p_per_K"] = 0.002
    v = solve(m).values
    assert v["hot"]["pc_max_Pa"] > v["nominal"]["pc_max_Pa"] > v["cold"]["pc_max_Pa"]
    m["more_propellants"][0]["burn_rate"]["sigma_p_per_K"] = 0.004
    w = solve(m).values
    assert w["hot"]["pc_max_Pa"] > v["hot"]["pc_max_Pa"] and w["nominal"]["pc_max_Pa"] == v["nominal"]["pc_max_Pa"]


def test_the_burn_rate_law_shown_says_whose_it_is():
    assert solved("two")["burn_rate"]["propellant"] == NAMES[0]
    assert "propellant" not in solved("one")["burn_rate"]


def test_the_inputs_are_not_changed_by_a_solve():
    m = two()
    kept = copy.deepcopy(m)
    solve(m)
    assert m == kept
