"""T23a FLT-23: the drag correction from a measured apogee, and the flight input that carries it."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("rocketpy")

from t23a_helpers import case, text  # noqa: E402
from rocketstudio.core import pipeline, state  # noqa: E402
from rocketstudio.flight import calibrate as K  # noqa: E402
from rocketstudio.flight.case import CaseError, fly_fast  # noqa: E402
from rocketstudio.flight.module import FlightInputs  # noqa: E402
from rocketstudio.io import project_file  # noqa: E402


@pytest.mark.parametrize("true", [0.8, 1.25])
def test_a_known_drag_is_found_again(true):
    c = case("l1-generic-h")
    y = fly_fast(c, inputs=K.corrected(K.bare(c["inputs"]), true))["apogee_agl_m"]
    r = K.find(c, y, engine="3dof")
    assert r["factor"] == pytest.approx(true, rel=1e-4) and r["reached_m"] == pytest.approx(y, rel=1e-5) and r["engine"] == "3dof"
    assert r["difference_m"] == pytest.approx(y - r["predicted_m"]) and r["motor_spread_m"] > 0 and r["within_motor_spread"] is False


def test_the_6dof_reaches_the_measured_apogee_too():
    c = case("l1-generic-h")
    y = K._apogee_6dof(c, K.corrected(K.bare(c["inputs"]), 1.1))
    r = K.find(c, y, engine="6dof")
    assert r["factor"] == pytest.approx(1.1, rel=2e-3) and r["reached_m"] == pytest.approx(y, rel=K.TOL) and 2 <= r["flights"]["6dof"] <= 1 + K.STEPS_6DOF


@pytest.mark.parametrize("y, says", [(5000.0, "even half the drag"), (100.0, "twice the drag")])
def test_what_no_drag_explains_is_refused(y, says):
    with pytest.raises(CaseError) as e:
        K.find(case("l1-generic-h"), y, engine="3dof")
    assert e.value.code == "NOT_THE_DRAG" and says in e.value.message and "mass" in e.value.fix


def test_a_small_miss_is_inside_the_motors_spread():
    c = case("l1-generic-h")
    y = fly_fast(c, inputs=K.bare(c["inputs"]))["apogee_agl_m"] * 1.002
    assert K.find(c, y, engine="3dof")["within_motor_spread"] is True
    with pytest.raises(CaseError):
        K.find(c, float("nan"))


def test_an_applied_correction_is_part_of_the_flight_and_none_is_no_input():
    assert FlightInputs.model_validate({"drag_calibration": None}).model_dump(mode="python") == {}
    with pytest.raises(ValueError):
        FlightInputs.model_validate({"drag_calibration": {"factor": 3.0}})
    p = project_file.loads(text("l1-generic-h"))
    before, h0 = project_file.dumps(p), state.own_hash(p, "flight")
    p.modules["flight"].inputs["drag_calibration"] = {"factor": 0.9, "name": "A flight", "date": "2026-10-01"}
    assert state.own_hash(p, "flight") != h0
    pipeline.solve(p, "flight", use_cache=False)
    v = p.results["flight"].values
    assert v["flown_inputs"]["drag_calibration"]["factor"] == 0.9 and "0.900" in json.dumps(v) and "2026-10-01" in json.dumps(v)
    del p.modules["flight"].inputs["drag_calibration"]
    assert state.own_hash(p, "flight") == h0 and len(before) > 0


def test_twice_the_drag_flies_lower_with_both_engines():
    c = case("l2-generic-j")
    b = K.bare(c["inputs"])
    assert fly_fast(c, inputs=K.corrected(b, 2.0))["apogee_agl_m"] < 0.95 * fly_fast(c, inputs=b)["apogee_agl_m"]
    assert K._apogee_6dof(c, K.corrected(b, 2.0)) < 0.95 * K._apogee_6dof(c, b)
