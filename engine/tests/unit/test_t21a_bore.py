"""T21a, SOL-15: the core Mach number at the aft end of every segment and its guidance alert."""

from __future__ import annotations

import math

import numpy as np
import pytest
from t21a_helpers import segment_sum, solve, solved, two

from rocketstudio.recovery import limits
from rocketstudio.solid import bore

LIMIT = limits.SOLID_DEFAULTS["core_mach"]


def test_published_pairs():
    """C. E. Rogers, High Power Rocketry 36(1), 2005: port-to-throat 1.36 at Mach 0.50 and 1.10 at 0.70 for gamma 1.2."""
    assert round(float(bore.area_ratio(0.50, 1.2)), 2) == 1.36
    assert round(float(bore.area_ratio(0.70, 1.2)), 2) == 1.10


@pytest.mark.parametrize("gamma", [1.05, 1.13, 1.2, 1.4])
def test_the_inverse_of_the_relation(gamma):
    m = np.linspace(0.01, 1.0, 60)
    assert np.allclose(bore.core_mach(bore.area_ratio(m, gamma), np.full(60, gamma)), m, atol=2e-7)


def test_at_and_below_one_the_port_is_choked():
    r = bore.core_mach(np.array([1.0, 0.8]), np.array([1.2, 1.2]))
    assert np.all(np.asarray(r) == pytest.approx(1.0, abs=1e-6))


def test_every_segment_of_a_motor_of_one_propellant_has_its_curve():
    by = solved("one")["by_segment"]
    m = by["curves"]["core_mach"]
    assert len(m) == 3 and len(m[0]) == len(by["curves"]["t_s"])
    first = [next(x for x in c if x is not None) for c in m]
    assert first == sorted(first)                                     # each port carries the gas of all segments ahead of it
    s = by["segments"][2]["core"]
    assert s["mach_max"] == pytest.approx(max(x for x in m[2] if x is not None), rel=1e-5)
    gamma = solved("one")["thermo"]["gamma"]
    assert float(bore.area_ratio(s["mach_max"], gamma)) == pytest.approx(s["port_to_throat"], rel=1e-3)


def test_an_end_burner_has_no_port():
    m = two()
    m["segments"] = [{"shape": "end_burner", "outer_diameter_m": m["segments"][0]["outer_diameter_m"], "length_m": 0.012}, *m["segments"]]
    segs = solve(m).values["by_segment"]["segments"]
    assert segs[0]["core"] is None and segs[1]["core"]["mach_max"] > 0
    m["segments"] = m["segments"][:1]
    m["more_propellants"] = []
    m["nozzle"].update(throat_diameter_m=0.004, exit_diameter_m=0.01)
    a = bore.alert(solve(m).values["by_segment"], LIMIT)
    assert a["level"] == "na" and a["reason"] == "no_port"


def narrow(core):
    m = segment_sum.motor_inputs({"throat": 0.012, "exit": 0.03, "propellants": [segment_sum.SLOW], "segments": [0, 0, 0]})
    m.pop("more_propellants")
    for s in m["segments"]:
        s["core_diameter_m"] = core
    return solve(m).values["by_segment"]


@pytest.mark.parametrize("core, level", [(0.024, "none"), (0.01325, "caution"), (0.0123, "strong")])
def test_level_segment_and_time(core, level):
    by = narrow(core)
    a = bore.alert(by, LIMIT)
    assert a["level"] == level and a["segment"] == 3
    assert a["t_s"] == pytest.approx(by["segments"][2]["core"]["t_s"])
    assert f"{a['mach']:.2f}".rstrip("0") in a["text"] and "segment 3" in a["text"]
    assert ("fix" in a and bool(a["fix"])) == (level != "none")
    above = [s["above"] for s in a["segments"]]
    assert bool(above[2]) == (level != "none")
    for t0, t1 in above[2]:
        assert 0 <= t0 < t1


def test_the_alert_says_that_it_is_guidance_and_whose():
    a = bore.alert(narrow(0.01325), LIMIT)
    assert "guidance" in a["guidance"] and "not a rule" in a["guidance"] and "Rogers" in a["source"]


def test_switched_off_the_numbers_stay():
    a = bore.alert(narrow(0.0123), dict(LIMIT, enabled=False))
    assert a["level"] == "off" and a["mach"] > 0.7


def test_a_result_of_before_the_task_is_named():
    a = bore.alert(None, LIMIT)
    assert a["level"] == "na" and a["reason"] == "old_result" and "Simulate again" in a["text"]


def test_no_number_is_nan():
    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                yield from walk(v)
        elif isinstance(x, list):
            for v in x:
                yield from walk(v)
        elif isinstance(x, float):
            yield x
    assert all(math.isfinite(x) for x in walk(solved("two")["by_segment"]))
