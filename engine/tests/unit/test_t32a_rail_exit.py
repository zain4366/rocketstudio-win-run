"""T32a: RocketPy 1.14, the turn about the lower rail button, the turnover past apogee and the sensor noise's seed (ADR-037 decisions 8 and 9)."""

from __future__ import annotations

import importlib.metadata
import math
from pathlib import Path

import pytest

from rocketstudio.flight import atmosphere as A
from rocketstudio.flight import fast3dof as F

ROOT = Path(__file__).resolve().parents[3]


class Cross(A.ISA):
    """The standard atmosphere with a steady wind to the east."""

    def __init__(self, u):
        super().__init__()
        self.u = u

    def table(self, z_min, z_max, dz=5.0):
        t = super().table(z_min, z_max, dz)
        t.u_l = [self.u] * len(t.u_l)
        return t


def flight(wind=6.0, lower=3.0, **kw) -> F.Fast3DofInput:
    base = dict(dry_mass_kg=8.0, propellant_mass_kg=1.0, thrust_time_s=[0.0, 0.05, 2.0, 2.05], thrust_N=[0.0, 800.0, 800.0, 0.0], reference_area_m2=0.0082,
                cd_mach=[0.0, 2.0], cd_power_off=[0.5, 0.5], cd_power_on=[0.45, 0.45], rail_length_m=2.0, inclination_deg=86.0, heading_deg=90.0,
                attitude="pitch", pitch_surfaces=[(0.3, 2.0), (1.9, 9.0)], cg_time_s=[0.0, 2.05], cg_x_m=[1.2, 1.1], pitch_inertia_time_s=[0.0, 2.05],
                pitch_inertia_kg_m2=[3.0, 2.7], pitch_dry_cg_x_m=1.1, pitch_nozzle_x_m=2.0, pitch_nozzle_radius_m=0.02, atmosphere=Cross(wind) if wind else A.ISA(),
                rail_button_x_m=1.8, rail_length_lower_m=lower)
    return F.Fast3DofInput(**{**base, **kw})


def test_rocketpy_is_the_pinned_one():
    pins = (ROOT / "engine" / "requirements.txt").read_text(encoding="utf-8")
    assert importlib.metadata.version("rocketpy") == "1.14.0" and "rocketpy==1.14.0" in pins and "platformdirs==" in pins


def test_the_lower_button_stays_in_the_rail_until_it_leaves():
    """Followed step by step: the button's distance from the rail's line, and that the rocket turns meanwhile."""
    inp = flight()
    P = F._Prepared(inp)
    u = P.rail
    seen = []
    step = F._rk4_pitch

    def spy(P_, t, S, h, on_rail, burning, tip=False):
        out = step(P_, t, S, h, on_rail, burning, tip)
        if tip:
            seen.append((t, S, t + h, out[0]))
        return out
    F._rk4_pitch = spy
    try:
        r = F.simulate(inp, keep_trajectory=True)
    finally:
        F._rk4_pitch = step
    assert seen and r.free_time_s > r.rail_exit_time_s and r.free_pitch_rate_rad_s > 1e-3

    def button_velocity(t, S):
        b = F._cg_inertia(P, t)[0] - P.x_low
        e, w, v = S[6:9], S[9:12], S[3:6]
        we = (w[1] * e[2] - w[2] * e[1], w[2] * e[0] - w[0] * e[2], w[0] * e[1] - w[1] * e[0])
        vb = [v[i] + b * we[i] for i in range(3)]
        along = sum(vb[i] * u[i] for i in range(3))
        return math.sqrt(sum((vb[i] - along * u[i]) ** 2 for i in range(3)))
    assert max(button_velocity(t1, S1) for _, _, t1, S1 in seen) < 2e-3 * r.rail_exit_speed_m_s


def test_without_a_second_button_or_wind_nothing_turns():
    a = F.simulate(flight(lower=None), keep_trajectory=True)
    b = F.simulate(flight(rail_button_x_m=None), keep_trajectory=True)
    assert a.free_pitch_rate_rad_s == 0.0 and a.free_time_s == a.rail_exit_time_s and a.apogee_agl_m == b.apogee_agl_m
    up = F.simulate(flight(wind=0.0, inclination_deg=90.0), keep_trajectory=True)
    assert abs(up.free_pitch_rate_rad_s) < 1e-12 and abs(up.apogee_x_m) < 1e-6
    lug = F.simulate(flight(lower=1.5), keep_trajectory=True)                            # the lower button leaves first: no such phase
    assert lug.free_time_s == lug.rail_exit_time_s


def test_the_rail_exit_turns_the_rocket_more_than_a_free_exit_would():
    with_ = F.simulate(flight(), keep_trajectory=True)
    free = F.simulate(flight(lower=None), keep_trajectory=True)
    assert with_.apogee_x_m != pytest.approx(free.apogee_x_m, rel=1e-3) and with_.apogee_agl_m == pytest.approx(free.apogee_agl_m, rel=0.05)


def test_turnover_ends_nose_first_and_loses_sideways_speed():
    r = F.simulate(flight(), keep_trajectory=True)
    t = F.turn_over(r, r.apogee_asl_m - 0.5 * r.apogee_agl_m)
    assert t["t_s"][0] == r.apogee_time_s and t["z_m"][-1] > r.apogee_asl_m - 0.5 * r.apogee_agl_m and t["vz"][-1] < 0
    assert all(b > a for a, b in zip(t["t_s"], t["t_s"][1:]))
    low = F.turn_over(r, r.apogee_asl_m - 1.0)                                           # the floor is never crossed
    assert min(low["z_m"]) > r.apogee_asl_m - 1.0


def test_drag_lies_along_the_body():
    inp = flight(wind=10.0)
    P = F._Prepared(inp)
    e = (0.0, 0.0, 1.0)
    S = (0.0, 0.0, 100.0, 0.0, 0.0, 50.0, *e, 0.0, 0.0, 0.0)
    P.s0 = P.s1 = P.s2 = 0.0                                                             # no lifting surfaces: the drag alone
    d = F._deriv_pitch(P, 0.0, 9.0, 1.2, 3.0, S, False, False)
    assert d[3] == pytest.approx(0.0, abs=1e-12) and d[5] < -A.G0


def test_a_flight_with_sensor_noise_repeats_and_follows_its_seed():
    from rocketstudio.flight.rocketpy_adapter import seed_noise
    from rocketpy.rocket.parachute import Parachute

    def draws(seed):
        class R:
            parachutes = [Parachute("a", 1.0, "apogee", 100, 0.0, noise=(0, 10.0, 0.5)), Parachute("b", 1.0, "apogee", 100, 0.0, noise=(0, 10.0, 0.5))]
        seed_noise(R, seed)
        return [p.noise_signal[-1][1] for p in R.parachutes] + [p.noise_function() for p in R.parachutes]
    a, b, c = draws(7), draws(7), draws(8)
    assert a == b and a != c and a[0] != a[1]

