"""T12 unit tests: the own 3-DOF's pitch (weathercocking) term (FLT-01; T12 prompt, from T3)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from rocketstudio.flight import cases, fast3dof as F, rocketpy_adapter as rpa

ROOT = Path(__file__).resolve().parents[3]


def _case(cid="V-FLT-23", wind=None, inclination=None):
    c = copy.deepcopy(cases.load(ROOT / "validation/cases" / cid))
    if inclination is not None:
        c["launch"]["inclination_deg"] = inclination
    if wind is not None:
        c["environment"]["atmosphere"] = {"model": "layered", "levels": [{"z_m": 0.0, "wind_speed_m_s": wind, "wind_from_deg": 90.0},
                                                                         {"z_m": 5000.0, "wind_speed_m_s": wind, "wind_from_deg": 90.0}]}
    return c


def test_pitch_term_no_wind_vertical_equals_gravity_turn():
    c = _case(inclination=90.0)
    c["environment"]["atmosphere"] = {"model": "standard"}
    a, b = F.simulate(rpa.fast3dof_input(c)), F.simulate(rpa.fast3dof_input(c, attitude="pitch"))
    assert b.apogee_agl_m == pytest.approx(a.apogee_agl_m, rel=1e-9)


def test_pitch_term_turns_into_the_wind():
    c = _case("V-FLT-25", wind=6.0, inclination=90.0)
    v, p = F.simulate(rpa.fast3dof_input(c)), F.simulate(rpa.fast3dof_input(c, attitude="pitch"))
    assert p.apogee_agl_m < v.apogee_agl_m                 # weathercocking costs altitude
    assert p.apogee_x_m > 0 > v.apogee_x_m                 # turns upwind (wind from the east: +x); the gravity turn drifts downwind


def test_pitch_terms_margin_matches_case_geometry():
    c = _case("V-FLT-21")
    t, f = cases.read_thrust(c)
    pt = rpa.pitch_terms(c, t, f)
    assert 2.0 < pt["margin_t0_cal"] < 2.4                    # RocketPy 1.13.0: 2.194 cal (results/T3)
    assert pt["cg_x_m"][0] > pt["cg_x_m"][-1]                  # the CG moves forward as the propellant (aft) burns
    assert all(i > 0 for i in pt["inertia_kg_m2"])


def test_pitch_term_inputs_required_and_batch_refused():
    c = _case()
    inp = rpa.fast3dof_input(c)
    with pytest.raises(ValueError):
        F.simulate(F.Fast3DofInput(**{**inp.__dict__, "attitude": "pitch"}))
    p = rpa.fast3dof_input(c, attitude="pitch")
    with pytest.raises(ValueError):
        F.simulate_batch([p])


# ----------------------------------------------------------------------------- T15: RocketPy's variable-mass pitch terms

def test_variable_mass_terms_formula_and_burnout():
    """ADR-015 decision 14: D = mdot S11 - dI_cdm/dt - tau z, zero after burnout, with the case's geometry passed through."""
    c = _case("V-FLT-21")
    inp = rpa.fast3dof_input(c, attitude="pitch")
    assert inp.pitch_dry_cg_x_m is not None and inp.pitch_nozzle_x_m is not None and inp.pitch_nozzle_radius_m > 0
    P = F._Prepared(inp)
    assert P.vm
    t = 0.4 * P.t_burn
    f, m = P.thrust_mass(t, True)
    mdot = -P.m_prop * f / P.i_total
    z = F._hold(P.cg_t, P.cg_x, t) - P.x_cdm
    zd = F._slope(P.cg_t, P.cg_x, t)
    zn = P.x_noz - P.x_cdm
    idot = F._slope(P.ip_t, P.ip, t) + mdot * z * z + 2 * m * z * zd
    want = mdot * (0.25 * P.r_noz ** 2 + 0.25 * zn ** 2) - idot - (2 * mdot * (zn - z) - 2 * m * zd) * z
    assert F._vm_damping(P, t, f, m, True) == pytest.approx(want, rel=1e-12)
    assert F._vm_damping(P, P.t_burn + 0.1, 0.0, P.m_dry, False) == 0.0


def test_variable_mass_terms_change_nothing_without_rotation():
    """No wind, vertical rail: w stays 0, so the extra moment D w is 0 and the flight is still the gravity turn."""
    c = _case("V-FLT-21", inclination=90.0)
    c["environment"]["atmosphere"] = {"model": "standard"}
    a = F.simulate(rpa.fast3dof_input(c))
    b = F.simulate(rpa.fast3dof_input(c, attitude="pitch"))
    assert b.apogee_agl_m == pytest.approx(a.apogee_agl_m, rel=1e-9)


def test_variable_mass_terms_are_optional():
    """Without the dry CG and nozzle the pitch term is T12's, unchanged (old inputs fly as before)."""
    c = _case("V-FLT-21", wind=5.0, inclination=85.0)
    inp = rpa.fast3dof_input(c, attitude="pitch")
    plain = F.Fast3DofInput(**{**inp.__dict__, "pitch_dry_cg_x_m": None, "pitch_nozzle_x_m": None})
    assert not F._Prepared(plain).vm
    a, b = F.simulate(plain), F.simulate(inp)
    assert a.apogee_agl_m != b.apogee_agl_m                        # the terms act during the burn in wind
    assert abs(a.apogee_agl_m - b.apogee_agl_m) / a.apogee_agl_m < 0.01
