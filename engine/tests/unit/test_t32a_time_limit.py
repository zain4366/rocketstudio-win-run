"""T32a: a flight that its time limit stops in the air says so, and its last moment stands where RocketPy gives zeros (they read like a landing at rest on the pad)."""

import copy

import pytest

from rocketstudio.core import pipeline
from t15_helpers import flight_project


def _fly(limit):
    p = flight_project()
    inp = copy.deepcopy(p.modules["flight"].inputs or {})
    inp["integrator"] = {**(inp.get("integrator") or {}), "max_time_s": limit}
    inp["failure"] = {"enabled": False}
    p.modules["flight"].inputs = inp
    pipeline.solve(p, "flight")
    r = p.results["flight"]
    assert r.status == "solved", r.error
    return r


@pytest.fixture(scope="module")
def flights():
    whole = _fly(600.0)
    half = _fly(0.5 * (whole.values["summary"]["apogee_t_s"] + whole.values["summary"]["flight_time_s"]))
    return whole, half


def test_a_landing_has_no_such_warning(flights):
    assert not any("time limit" in str(w) for w in flights[0].warnings + flights[0].values["warnings"])


def test_a_stopped_flight_says_so(flights):
    s, said = flights[1].values["summary"], [str(w) for w in flights[1].values["warnings"]]
    assert sum("stopped at its time limit" in w and "Maximum time" in w for w in said) == 1, said
    assert s["main_descent_m_s"] > 1.0 and s["impact_vertical_m_s"] == s["main_descent_m_s"]
    assert 0.0 < s["landing_distance_m"] < flights[0].values["summary"]["landing_distance_m"]


def test_the_landing_energy_is_not_zero(flights):
    whole, half = (sum(r.values["measures"]["landing_ke_J"]) for r in flights)
    assert half > whole > 0.0                                             # it still came down under the drogue
