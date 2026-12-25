"""T23a MOT-06 (PLAN 8.8): the recommended ejection delay: burnout to apogee less the lag, down to the nearest delay the motor is sold with."""

from __future__ import annotations

import math

import pytest

from rocketstudio.flight import delay as D


@pytest.mark.parametrize("text, maker, adjustable, seconds, plugged", [
    ("6-8-10", "Any", None, [6, 8, 10], False), ("4,7,10,P", "Any", None, [4, 7, 10], True), ("P", "Any", None, [], True), ("", "Any", None, [], False),
    ("16", "Cesaroni Technology Inc.", True, [7, 9, 11, 13, 16], False), ("14A", "AeroTech", None, [6, 8, 10, 12, 14], False),
    ("10", "AeroTech", True, [4, 6, 8, 10], False), ("12", "Unknown maker", True, [12], False)])
def test_the_delays_a_motor_is_sold_with(text, maker, adjustable, seconds, plugged):
    s = D.sold(text, maker, adjustable)
    assert s["seconds"] == seconds and s["plugged"] is plugged
    assert bool(s["note"]) == bool(s["adjustable"] and seconds)


def test_rounded_down_and_the_nearer_later_one_named():
    s = {"seconds": [4.0, 7.0], "plugged": False}
    r = D.recommend(6.9, s)
    assert r["delay_s"] == 4.0 and r["late_by_s"] == pytest.approx(-2.9) and r["warning"] is None
    assert "7 s is nearer but opens 0.1 s after apogee" in r["text"] and "2.9 s before apogee" in r["text"]
    assert D.recommend(7.0, s)["delay_s"] == 7.0                                   # a delay equal to the ideal one is not too long
    assert D.recommend(6.9999999999, s)["delay_s"] == 7.0


def test_the_warning_starts_one_second_away():
    s = {"seconds": [6.0, 10.0], "plugged": False}
    assert D.recommend(7.0, s)["warning"] is None and "within 1 s" in D.recommend(7.01, s)["warning"]
    late = D.recommend(4.2, s)
    assert late["delay_s"] == 6.0 and "opens too late" in late["warning"] and "after apogee" in late["text"]


def test_no_charge_no_delay_and_no_apogee():
    r = D.recommend(8.0, D.sold("P"))
    assert r["delay_s"] is None and "altimeter" in r["warning"] and "8.0 s would be ideal" in r["text"]
    assert "lists no delay" in D.recommend(8.0, D.sold(""))["warning"]
    assert "no apogee" in D.recommend(math.nan, D.sold("6"))["warning"]


def test_the_lag_is_that_of_what_the_charge_deploys():
    dev = [{"name": "Main", "event": "altitude", "delay_s": 9.0}, {"name": "Drogue", "event": "ejection", "delay_s": 1.5}]
    assert D.lag_of(dev) == {"lag_s": 1.5, "device": "Drogue", "by_charge": True}
    assert D.lag_of(dev[:1]) == {"lag_s": 0.0, "device": None, "by_charge": False} and D.lag_of(None)["lag_s"] == 0.0


def test_the_last_stage_that_burns_carries_the_charge():
    v = {"summary": {"apogee_t_s": 20.0, "burnout_t_s": 2.0}, "staging": {"burns": [{"t_burnout_s": 2.0, "designation": "A"}, {"t_burnout_s": 7.5, "designation": "B", "name": "Upper"}]}}
    r = D.of_flight(v, [], D.sold("10-12"))
    assert r["ideal_s"] == pytest.approx(12.5) and r["delay_s"] == 12.0 and r["motor"] == "B" and r["stage"] == "Upper"
    assert D.of_flight({"summary": {"apogee_t_s": None}}, [], D.sold("6")) is None


def test_plus_minus_from_the_monte_carlos_good_runs():
    runs = {"out": {"apogee_t_s": [10.0, 11.0, 12.0, 99.0]}, "sample": {"burn_time": [1.0, 1.1, 0.9, 1.0]}, "ok": [True, True, True, False]}
    s = D.spread({"runs": runs}, 2.0)
    x = [10.0 - 2.0, 11.0 - 2.2, 12.0 - 1.8]
    m = sum(x) / 3
    assert s["runs"] == 3 and s["mean_s"] == pytest.approx(m) and s["sd_s"] == pytest.approx(math.sqrt(sum((a - m) ** 2 for a in x) / 2))
    assert D.spread({"runs": {**runs, "ok": [True, True, False, False]}}, 2.0) is None and D.spread(None, 2.0) is None
