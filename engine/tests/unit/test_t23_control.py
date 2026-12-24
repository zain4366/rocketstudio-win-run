"""FLT-07, FLT-08, FLT-21 (T23): RocketPy's published air-brake example, our three control laws, the Earth's rotation, simulated sensors."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("rocketpy")

from pydantic import ValidationError  # noqa: E402
from t15_helpers import WIND, env_inputs, flight_project, solve_flight, upstream  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]


def _brakes(law: dict, **kw) -> dict:
    return {"failure": {"enabled": False}, "air_brakes": {"enabled": True, "cd_full": 1.5, "law": law, **kw}}


def test_published_air_brake_example():
    from rocketstudio.flight import cases
    from rocketstudio.flight import rocketpy_adapter as ra
    folder = ROOT / "validation" / "cases" / "V-FLT-30"
    r = ra.run(cases.load(folder), terminate_on_apogee=True, time_overshoot=False)
    assert abs(r["apogee_agl_m"] / 3013.504 - 1) <= 0.01
    assert r["burnout_time_s"] == pytest.approx(3.9)


def test_target_apogee_is_held():
    v = solve_flight(flight_project(flight=_brakes({"kind": "target_apogee", "target_agl_m": 600.0})))
    a = v["air_brakes"]
    assert abs(v["summary"]["apogee_agl_m"] / 600.0 - 1) <= 0.02
    assert 0.0 <= a["min_deployment"] and a["max_deployment"] <= 1.0 and a["max_step"] <= a["step_limit"] + 1e-12
    assert a["first_open_t_s"] >= v["summary"]["burnout_t_s"] - 1e-9


def test_expression_law_and_its_refusals():
    from rocketstudio.flight.airbrakes import AirBrakes, check_expression
    assert check_expression("(apogee - 600*m)/(50*m)") is None
    assert "plain number" in check_expression("apogee - 600*m")
    assert check_expression("apogee - 600") and check_expression("ddt(vz)/(9.8*m/s**2)")
    for bad in ("__import__('os')", "open('x')", "altitude.real"):
        with pytest.raises(ValidationError):
            AirBrakes.model_validate({"enabled": True, "law": {"kind": "expression", "expression": bad}})


def test_a_law_without_its_number_is_refused_by_name():
    from rocketstudio.flight import module as fm
    from rocketstudio.flight.project_adapter import AdapterError
    up = upstream(flight_project())
    a = (up["design"]["design"], up["motor_library"], up["aero"], up["environment"])
    for law, code in (({"kind": "target_apogee"}, "NO_TARGET"), ({"kind": "expression"}, "NO_LAW")):
        with pytest.raises(AdapterError) as e:
            fm.run_6dof(*a, fm.FlightInputs.model_validate(_brakes(law)))
        assert e.value.code == code


def test_cd_table_is_read_in_both_directions():
    from rocketstudio.flight.airbrakes import AirBrakes, cd_function
    f = cd_function(AirBrakes(cd_table=[(0.5, 0.0, 0.4), (0.5, 1.0, 0.6), (1.0, 0.0, 1.0), (1.0, 1.0, 1.4)]))
    assert f(0.0, 0.5) == 0.0 and f(0.5, 0.5) == pytest.approx(0.5) and f(1.0, 2.0) == pytest.approx(1.4) and f(0.25, 0.0) == pytest.approx(0.2)


def test_ordinary_results_keep_their_shape():
    v = solve_flight(flight_project(flight={"failure": {"enabled": False}}))
    assert not {"staging", "air_brakes"} & set(v) and not {"earth", "air_brakes", "avionics"} & set(v["flown_inputs"])


def test_earth_rotation_drifts_a_drop_east():
    """A stone dropped at 45 deg north has moved (1/3) w g t^3 cos(lat) to the east after t; without rotation, nowhere. Stopped just above
    the ground: RocketPy finds the instant of impact from a cubic through the last step, which an exact parabola leaves without a cubic term."""
    from rocketpy import Flight
    from rocketstudio.flight import module as fm
    from rocketstudio.flight import project_adapter as pa
    env = env_inputs(rail_m=2.0)
    env["site"].update(latitude_deg=45.0, longitude_deg=0.0, gravity_m_s2=9.80665)
    up = upstream(flight_project(env=env, flight={}))
    east, t0, t = {}, 100.0, 17.0                            # the drop starts at t0, long after the motor has burnt out
    for on in (True, False):
        inp = fm.FlightInputs.model_validate({"earth": {"rotation": on}})
        b = pa.build(up["design"]["design"], up["motor_library"], up["aero"], up["environment"], inp, pa.Variant(devices=[], drag_scale=0.0))
        b.rocket.aerodynamic_surfaces.clear()
        fl = Flight(rocket=b.rocket, environment=b.environment, rail_length=1.0, initial_solution=[t0, 0, 0, 1500.0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0], max_time=t0 + t)
        east[on] = float(fl.x(t0 + t))
    exact = 7.2921159e-5 * 9.80665 * t ** 3 * math.cos(math.radians(45.0)) / 3
    assert abs(east[True] / exact - 1) <= 0.01 and abs(east[False]) < 1e-6


@pytest.fixture(scope="module")
def flown():
    from rocketstudio.flight import module as fm
    env = env_inputs(levels=WIND, rail_m=2.0, inclination_deg=86.0)
    env["site"].update(latitude_deg=33.0, longitude_deg=-107.0, elevation_m=1400.0)
    up = upstream(flight_project(env=env, flight={}))
    a = (up["design"]["design"], up["motor_library"], up["aero"], up["environment"], fm.FlightInputs())
    fl, b, _ = fm.run_6dof(*a)
    return a, fl, b


def test_sensors_equal_rocketpys_own(flown):
    from rocketpy import Accelerometer, Barometer, Flight, Gyroscope
    from rocketstudio.flight import avionics as av
    from rocketstudio.flight import project_adapter as pa
    a, fl, _ = flown
    b = pa.build(*a)
    zero = dict(noise_density=0, noise_variance=0, random_walk_density=0, random_walk_variance=0, constant_bias=0, temperature_bias=0, temperature_scale_factor=0)
    sensors = [Accelerometer(sampling_rate=50, **zero), Gyroscope(sampling_rate=50, **zero), Barometer(sampling_rate=50, **zero)]
    for s in sensors:                                        # RocketPy measures the place against csys * (dry centre of mass)
        b.rocket.add_sensor(s, (0, 0, b.rocket._csys * b.rocket.center_of_dry_mass_position))
    Flight(rocket=b.rocket, environment=b.environment, **{**b.flight_kwargs, "time_overshoot": False})
    data = [np.array(s.measured_data, float) for s in sensors]
    _, i = np.unique(data[0][:, 0], return_index=True)       # it records the instant a canopy opens twice, before and after: the first is ours
    i = i[data[0][i, 0] < min(fl.t_final, data[0][-1, 0])]
    tr = av.truth(av.Motion(fl, flown[2]), data[0][i, 0], None, 1400.0)
    for ours, ref in ((tr["accel"], data[0][i, 1:4]), (tr["rate"], data[1][i, 1:4]), (tr["pressure"][:, None], data[2][i, 1:2])):
        assert math.sqrt(float(((ours - ref) ** 2).mean())) <= 1e-3 * float(np.abs(ref).max())


def test_avionics_file(flown):
    from rocketstudio.flight import avionics as av
    a, fl, b = flown
    cfg = av.Avionics(accelerometer={"noise_sd": 0.4, "rate_hz": 50}, gyroscope={"rate_hz": 50}, gnss={"noise_sd": 0.0, "vertical_noise_sd": 0.0})
    rec = av.record(fl, b, cfg, a[3])
    text = av.to_csv(rec, cfg)
    assert text == av.to_csv(av.record(fl, b, cfg, a[3]), cfg)
    assert text != av.to_csv(av.record(fl, b, av.Avionics.model_validate({**cfg.model_dump(), "seed": 9}), a[3]), cfg)
    assert abs(float((rec["accelerometer"]["values"] - rec["accelerometer"]["true"]).std()) / 0.4 - 1) <= 0.05
    pad = rec["accelerometer"]["t"] < 0
    assert pad.sum() == 100 and np.allclose(rec["accelerometer"]["true"][pad][:, 2], 9.79, atol=0.05)      # +g along the rail at rest
    end = rec["gnss"]["values"][-1]
    from rocketstudio.flight.geodesy import east_north
    e, n = east_north(33.0, -107.0, end[0], end[1])
    assert abs(e - float(fl.x_impact)) < 8 and abs(n - float(fl.y_impact)) < 8
    rows = [r for r in text.splitlines() if not r.startswith("#")]
    assert rows[0].startswith("time_s,accel_x_m_s2") and all(r.count(",") == rows[0].count(",") for r in rows)
