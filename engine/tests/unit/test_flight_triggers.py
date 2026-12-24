"""FLT-06 (T15): parachute triggers written as functions in the RocketPy flight: apogee, altitude, timer after launch, motor
ejection, the accelerometer altimeter; sensor noise reproducible by seed, used, and 0 equal to none (verify_T15 E1)."""

from __future__ import annotations

import pytest

pytest.importorskip("rocketpy")

from t15_helpers import env_inputs, flight_project, fly, rocket  # noqa: E402


def set_deploy(design, name, event, altitude=0.0, delay=0.0):
    from rocketstudio.design import edit, model
    c = next(c for c, _ in model.walk(design["rocket"]) if c.get("name") == name)
    d, _ = edit.apply(design, {"op": "set", "id": c["id"], "path": "deploy", "value": {"event": event, "altitude_m": altitude, "delay_s": delay}})
    return d


def single(event, altitude=0.0, delay=0.0, vertical=False, ej=6.0):
    from t14_helpers import ml_inputs
    d = set_deploy(rocket(dual=False), "Main", event, altitude, delay)
    env = env_inputs(levels=None if vertical else [(0.0, 3.0, 270.0)], rail_m=2.0, inclination_deg=90.0 if vertical else 87.0)
    return flight_project(d, env=env, ml=ml_inputs(d, delay=ej))


def first_deploy(fl):
    ev = sorted(fl.parachute_events, key=lambda e: e[0])
    return float(ev[0][0]), ev[0][1]


RATE = 100.0


def test_apogee_trigger_and_lag():
    fl, b = fly(single("apogee", delay=1.0))
    t, p = first_deploy(fl)
    assert fl.apogee_time - 1e-9 <= t <= fl.apogee_time + 1.0 / RATE + 1e-6
    assert p.lag == 1.0


def test_altitude_trigger_during_descent():
    d = set_deploy(rocket(), "Main", "altitude", 150.0)
    fl, b = fly(flight_project(d))
    elev = b.environment.elevation
    t = next(float(e[0]) for e in fl.parachute_events if e[1].name == next(x["id"] for x in b.devices if x["name"] == "Main"))
    z = float(fl.z(t)) - elev
    v = abs(float(fl.vz(t)))
    assert t > fl.apogee_time and abs(z - 150.0) <= v / RATE + 0.01


def test_timer_after_launch():
    fl, b = fly(single("launch", delay=4.0))
    t, _ = first_deploy(fl)
    assert 4.0 - 1e-9 <= t <= 4.0 + 1.0 / RATE + 1e-6


def test_motor_ejection():
    fl, b = fly(single("ejection", delay=0.5, ej=5.0))
    t, p = first_deploy(fl)
    want = float(b.motor.burn_out_time) + 5.0
    assert want - 1e-9 <= t <= want + 1.0 / RATE + 1e-6 and p.lag == 0.5


def test_accelerometer_vertical_near_apogee():
    fl, b = fly(single("accelerometer", vertical=True))
    t, _ = first_deploy(fl)
    assert abs(t - fl.apogee_time) <= 0.05 + 1.0 / RATE + 1e-6


def test_noise_seeded_used_and_zero_equals_none():
    p = flight_project(set_deploy(rocket(), "Main", "altitude", 150.0))
    base, _ = fly(p, {})
    zero, _ = fly(p, {"sensors": {"noise_sd_Pa": 0.0, "seed": 7}})
    noisy1, _ = fly(p, {"sensors": {"noise_sd_Pa": 200.0, "seed": 7}})
    noisy2, _ = fly(p, {"sensors": {"noise_sd_Pa": 200.0, "seed": 7}})
    ev = lambda f: [round(float(e[0]), 9) for e in f.parachute_events]  # noqa: E731
    assert ev(base) == ev(zero) and float(base.t_final) == float(zero.t_final)
    assert ev(noisy1) == ev(noisy2) and float(noisy1.t_final) == float(noisy2.t_final)
    assert ev(noisy1) != ev(base)


def test_sim_time_outside_rocketpy_raises():
    from rocketstudio.flight import project_adapter as pa
    with pytest.raises(RuntimeError):
        pa._sim_time()


def test_body_axis_at_rail():
    import math
    fl, b = fly(single("apogee"))
    from rocketstudio.flight.project_adapter import body_axis
    e = body_axis(fl.solution[0][7:11])
    assert abs(e[2] - math.sin(math.radians(87.0))) < 1e-9 and abs(e[1] - math.cos(math.radians(87.0))) < 1e-9
