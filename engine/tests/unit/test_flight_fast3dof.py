"""FLT own 3-DOF (T3): analytic cases V-FLT-10/11 and engine behaviour. Needs numpy only.

Closed forms (vertical, vacuum, constant gravity g, constant thrust F, linear mass loss):
  m(t) = m0 - mdot t,  ve = F / mdot
  v(t) = ve ln(m0 / m) - g t
  h(t) = ve t - g t^2 / 2 - ve (m / mdot) ln(m0 / m)
Drag-free coast from burnout (h_b, v_b): apogee h_b + v_b^2 / (2 g) at t_b + v_b / g.
"""

import math

import numpy as np
import pytest

from rocketstudio.flight import atmosphere, fast3dof

G = 9.80665
F, M0, MP, TB = 2000.0, 20.0, 5.0, 4.0


def closed_form():
    mdot = MP / TB
    ve = F / mdot
    m = M0 - MP
    v_b = ve * math.log(M0 / m) - G * TB
    h_b = ve * TB - 0.5 * G * TB ** 2 - ve * (m / mdot) * math.log(M0 / m)
    return h_b, v_b, h_b + v_b ** 2 / (2 * G), TB + v_b / G


def vacuum_input(**kw):
    base = dict(
        dry_mass_kg=M0 - MP, propellant_mass_kg=MP,
        thrust_time_s=[0.0, TB], thrust_N=[F, F],
        reference_area_m2=0.01, cd_mach=[0.0, 5.0], cd_power_off=[0.0, 0.0], cd_power_on=[0.0, 0.0],
        rail_length_m=0.0, inclination_deg=90.0, heading_deg=0.0,
        elevation_m=0.0, gravity_m_s2=G, atmosphere=atmosphere.Vacuum(),
    )
    base.update(kw)
    return fast3dof.Fast3DofInput(**base)


def test_V_FLT_10_vacuum_constant_thrust_burn():
    h_b, v_b, _, _ = closed_form()
    r = fast3dof.simulate(vacuum_input())
    assert r.burnout_time_s == pytest.approx(TB, rel=1e-12)
    assert r.burnout_altitude_agl_m == pytest.approx(h_b, rel=1e-3)
    assert r.burnout_speed_m_s == pytest.approx(v_b, rel=1e-3)
    # RK4 at 5 ms on a smooth problem is far better than the 0.1 % tolerance
    assert r.burnout_altitude_agl_m == pytest.approx(h_b, rel=1e-8)


def test_V_FLT_11_drag_free_coast():
    _, _, h_a, t_a = closed_form()
    r = fast3dof.simulate(vacuum_input())
    assert r.apogee_agl_m == pytest.approx(h_a, rel=1e-3)
    assert r.apogee_time_s == pytest.approx(t_a, rel=1e-3)
    assert r.apogee_agl_m == pytest.approx(h_a, rel=1e-8)


def test_rail_phase_constant_acceleration():
    """On a vertical rail in vacuum the exit speed is the 1-D kinematic value (mass ~ constant)."""
    L = 2.0
    r = fast3dof.simulate(vacuum_input(rail_length_m=L, propellant_mass_kg=1e-9))
    a = F / (M0 - MP) - G
    assert r.rail_exit_speed_m_s == pytest.approx(math.sqrt(2 * a * L), rel=1e-6)
    assert r.rail_exit_time_s == pytest.approx(math.sqrt(2 * L / a), rel=1e-4)


def test_heading_convention_east():
    """Heading 90 deg from North points East (+x); inclination 80 deg from horizontal."""
    r = fast3dof.simulate(vacuum_input(inclination_deg=80.0, heading_deg=90.0, rail_length_m=1.0))
    assert r.apogee_x_m > 0 and abs(r.apogee_y_m) < 1e-6 * r.apogee_x_m


def _north_wind():
    return atmosphere.LayeredAtmosphere.from_wind_levels(
        [{"z_m": 0.0, "wind_speed_m_s": 8.0, "wind_from_deg": 0.0},
         {"z_m": 20000.0, "wind_speed_m_s": 8.0, "wind_from_deg": 0.0}], elevation_m=0.0)


def test_weathercock_into_wind():
    """Wind FROM North (meteorological 0 deg) blows toward -y; a stable rocket turns into it,
    so the ascent drifts to +y (upwind) while the wind acts on it (zero-AoA assumption,
    attitude 'airflow')."""
    r = fast3dof.simulate(vacuum_input(atmosphere=_north_wind(), cd_power_on=[0.4, 0.4], cd_power_off=[0.4, 0.4],
                                       rail_length_m=1.0, attitude="airflow"))
    assert r.apogee_y_m > 0


def test_velocity_attitude_drifts_downwind():
    """Default attitude 'velocity' (gravity turn): the wind only pushes through drag, so the
    ascent drifts downwind (-y for a wind from North) and loses less height than 'airflow'."""
    kw = dict(atmosphere=_north_wind(), cd_power_on=[0.4, 0.4], cd_power_off=[0.4, 0.4], rail_length_m=1.0)
    r = fast3dof.simulate(vacuum_input(**kw))
    r_air = fast3dof.simulate(vacuum_input(attitude="airflow", **kw))
    assert r.apogee_y_m < 0
    assert r.apogee_agl_m > r_air.apogee_agl_m


def test_drag_lowers_apogee_and_respects_power_on_off():
    atm = atmosphere.ISA()
    dragless = fast3dof.simulate(vacuum_input(atmosphere=atm))
    on_only = fast3dof.simulate(vacuum_input(atmosphere=atm, cd_power_on=[0.5, 0.5]))
    both = fast3dof.simulate(vacuum_input(atmosphere=atm, cd_power_on=[0.5, 0.5], cd_power_off=[0.5, 0.5]))
    assert both.apogee_agl_m < on_only.apogee_agl_m < dragless.apogee_agl_m


def test_batch_matches_scalar():
    atm = atmosphere.ISA()
    inputs = [vacuum_input(atmosphere=a, cd_power_on=[0.4, 0.5], cd_power_off=[0.45, 0.55],
                           inclination_deg=inc, heading_deg=hd, rail_length_m=3.0, elevation_m=elev, attitude=att)
              for inc, hd, elev, att, a in ((90.0, 0.0, 0.0, "velocity", atm), (85.0, 45.0, 400.0, "airflow", atm),
                                            (88.0, 270.0, 1400.0, "velocity", _north_wind()))]
    single = [fast3dof.simulate(i) for i in inputs]
    batch = fast3dof.simulate_batch(inputs)
    for s, b in zip(single, batch):
        assert b.apogee_agl_m == pytest.approx(s.apogee_agl_m, rel=1e-9)
        assert b.apogee_time_s == pytest.approx(s.apogee_time_s, rel=1e-9)
        assert b.max_speed_m_s == pytest.approx(s.max_speed_m_s, rel=1e-9)


def test_thrust_curve_impulse_and_mass_flow():
    """Mass flow follows thrust (mdot = F mp / I), as in RocketPy: all propellant gone at burnout."""
    t = np.array([0.0, 0.1, 1.0, 2.5, 3.0])
    f = np.array([0.0, 1500.0, 1200.0, 900.0, 0.0])
    inp = vacuum_input(thrust_time_s=t.tolist(), thrust_N=f.tolist())
    r = fast3dof.simulate(inp, keep_trajectory=True)
    assert r.burnout_time_s == pytest.approx(3.0)
    m_end = r.trajectory["mass_kg"][np.searchsorted(r.trajectory["t_s"], 3.0)]
    assert m_end == pytest.approx(M0 - MP, rel=1e-9)
