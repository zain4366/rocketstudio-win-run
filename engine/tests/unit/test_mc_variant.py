"""T16 MC-01 through T15's adapter: each dispersion a Variant carries reaches RocketPy (and our 3-DOF) as intended, a neutral
Variant leaves the T15 flight unchanged bit for bit, and the Monte Carlo's summary subset equals the Flight page's."""

from __future__ import annotations

import math

import pytest

pytest.importorskip("rocketpy")

from t16_helpers import mc_project, solve_up  # noqa: E402


@pytest.fixture(scope="module")
def up():
    return solve_up(mc_project())


def _build(up, var=None):
    from rocketstudio.flight import module as fm
    from rocketstudio.flight import project_adapter as pa
    inp = fm.FlightInputs.model_validate({"failure": {"enabled": False}})
    return pa.build(up["design"]["design"], up["motor_library"], up["aero"], up["environment"], inp, var)


def test_thrust_and_burn_time(up):
    from rocketstudio.flight.project_adapter import Variant
    b0, b1 = _build(up), _build(up, Variant(thrust_scale=1.1))
    assert abs(float(b1.motor.total_impulse) / float(b0.motor.total_impulse) - 1.1) < 1e-9
    assert float(b1.motor.burn_out_time) == float(b0.motor.burn_out_time)
    assert float(b1.motor.propellant_initial_mass) == float(b0.motor.propellant_initial_mass)
    b2 = _build(up, Variant(burn_time_scale=1.2))
    assert abs(float(b2.motor.burn_out_time) / float(b0.motor.burn_out_time) - 1.2) < 1e-9
    assert abs(float(b2.motor.total_impulse) / float(b0.motor.total_impulse) - 1.0) < 1e-9


def test_drag_mass_cg_cant(up):
    from rocketstudio.flight.project_adapter import Variant
    b0 = _build(up)
    b1 = _build(up, Variant(drag_scale=1.07))
    for m in (0.1, 0.5, 0.9):
        assert abs(float(b1.rocket.power_off_drag(m)) / float(b0.rocket.power_off_drag(m)) - 1.07) < 1e-12
        assert abs(float(b1.rocket.power_on_drag(m)) / float(b0.rocket.power_on_drag(m)) - 1.07) < 1e-12
    b2 = _build(up, Variant(structure_mass_add_kg=0.1, structure_cg_add_m=0.02))
    assert abs(float(b2.rocket.mass) - float(b0.rocket.mass) - 0.1) < 1e-12
    assert abs(float(b2.rocket.center_of_mass_without_motor) - float(b0.rocket.center_of_mass_without_motor) - 0.02) < 1e-12
    assert abs(float(b2.rocket.total_mass(0)) - b2.info["launch_mass_kg"]) < 1e-9
    assert abs(float(b2.rocket.center_of_mass(0)) - b2.info["launch_cg_m"]) < 1e-9
    b3 = _build(up, Variant(fin_cant_add_deg=0.5))
    fins0 = [c.component for c in b0.rocket.aerodynamic_surfaces if hasattr(c.component, "cant_angle")]
    fins3 = [c.component for c in b3.rocket.aerodynamic_surfaces if hasattr(c.component, "cant_angle")]
    assert fins0 and all(abs(float(f3.cant_angle) - float(f0.cant_angle) - 0.5) < 1e-12 for f0, f3 in zip(fins0, fins3))


def test_devices(up):
    from rocketstudio.flight.project_adapter import Variant
    b0 = _build(up)
    ids = [d["id"] for d in b0.devices]
    b1 = _build(up, Variant(device_cda_scale={ids[0]: 1.2}, device_delay_add_s={ids[-1]: 0.3}))
    p0 = {p.name: p for p in b0.rocket.parachutes}
    p1 = {p.name: p for p in b1.rocket.parachutes}
    assert abs(p1[ids[0]].cd_s / p0[ids[0]].cd_s - 1.2) < 1e-12
    assert abs(p1[ids[-1]].lag - p0[ids[-1]].lag - 0.3) < 1e-12
    b2 = _build(up, Variant(device_delay_add_s={ids[-1]: -50.0}))
    assert {p.name: p for p in b2.rocket.parachutes}[ids[-1]].lag == 0.0


def test_neutral_variant_is_the_t15_flight(up):
    from rocketstudio.flight import module as fm
    from rocketstudio.flight.project_adapter import Variant
    inp = fm.FlightInputs.model_validate({"failure": {"enabled": False}})
    a = up["design"]["design"], up["motor_library"], up["aero"], up["environment"], inp
    f0, b0, _ = fm.run_6dof(*a)
    f1, b1, _ = fm.run_6dof(*a, Variant(device_cda_scale={}, device_delay_add_s={}))
    assert float(f0.apogee) == float(f1.apogee) and float(f0.x_impact) == float(f1.x_impact) and float(f0.t_final) == float(f1.t_final)
    r0, r1 = fm.run_3dof(*a, keep=False), fm.run_3dof(*a, Variant(), keep=False)
    assert r0["impact_m"] == r1["impact_m"] and r0["apogee_agl_m"] == r1["apogee_agl_m"]


def test_3dof_applies_the_dispersions(up):
    from rocketstudio.flight import module as fm
    from rocketstudio.flight.project_adapter import Variant
    inp = fm.FlightInputs.model_validate({"failure": {"enabled": False}, "engine": "3dof"})
    a = up["design"]["design"], up["motor_library"], up["aero"], up["environment"], inp
    r0 = fm.run_3dof(*a, keep=False)
    assert fm.run_3dof(*a, Variant(thrust_scale=1.1), keep=False)["apogee_agl_m"] > r0["apogee_agl_m"]
    assert fm.run_3dof(*a, Variant(drag_scale=1.3), keep=False)["apogee_agl_m"] < r0["apogee_agl_m"]
    assert fm.run_3dof(*a, Variant(structure_mass_add_kg=0.2), keep=False)["apogee_agl_m"] < r0["apogee_agl_m"]


def test_summary_subset_equals_the_full_summary(up):
    from rocketstudio.flight import module as fm
    from rocketstudio.flight.series import SUMMARY_VARS
    inp = fm.FlightInputs.model_validate({"failure": {"enabled": False}})
    fl, built, _ = fm.run_6dof(up["design"]["design"], up["motor_library"], up["aero"], up["environment"], inp)
    _, full, ev_full, _, _ = fm.summary_6dof(fl, built)
    _, part, ev_part, _, _ = fm.summary_6dof(fl, built, SUMMARY_VARS)
    assert full == part and ev_full == ev_part
    assert all(not (isinstance(v, float) and math.isnan(v)) for v in full.values() if v is not None)


def test_flight_result_carries_its_flown_inputs(up):
    fi = up["flight"]["flown_inputs"]
    assert fi["engine"] == "6dof" and fi["integrator"]["rtol"] == 1e-6 and fi["sensors"]["seed"] == 42 and fi["failure"]["enabled"] is False
