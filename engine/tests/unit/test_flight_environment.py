"""FLT-02 (wind table, ISA; the custom CSV atmosphere is T15's) and STR-12 (T14): the environment module, reused unchanged by
the Flight page (T15): launch site, rail and a multi-level wind table, its pydantic input model writing only what was given,
the wind profile (linear in u and v between levels, held outside them, meteorological 'from' direction) and the layered
atmosphere the 3-DOF flies."""

from __future__ import annotations

import math

import pytest


def test_inputs_model_and_resolve():
    from rocketstudio.flight.environment import EnvironmentInputs, resolve
    assert EnvironmentInputs.model_validate({}).model_dump() == {}
    r = resolve({})
    assert r["site"]["elevation_m"] == 0.0 and r["rail"]["inclination_deg"] == 90.0 and r["wind"]["levels"] == []
    assert r["atmosphere"]["model"] == "isa"
    r = resolve({"wind": {"levels": [{"height_agl_m": 500, "speed_m_s": 9, "from_deg": 250}, {"height_agl_m": 0, "speed_m_s": 3, "from_deg": 270}]}})
    assert [x["height_agl_m"] for x in r["wind"]["levels"]] == [0.0, 500.0]          # sorted by height
    for bad in ({"rail": {"length_m": -1}}, {"wind": {"levels": [{"height_agl_m": 0, "speed_m_s": -2, "from_deg": 0}]}},
                {"wind": {"levels": [{"height_agl_m": 0, "speed_m_s": 2, "from_deg": 0}, {"height_agl_m": 0, "speed_m_s": 3, "from_deg": 0}]}},
                {"site": {"elevation_m": 1e6}}, {"nope": 1}):
        with pytest.raises(Exception):
            resolve(bad)


def test_profile_interpolates_u_v_and_holds_outside():
    from rocketstudio.flight.atmosphere import ISA, wind_uv
    from rocketstudio.flight.environment import Profile
    p = Profile([{"height_agl_m": 0, "speed_m_s": 4, "from_deg": 270}, {"height_agl_m": 1000, "speed_m_s": 10, "from_deg": 180}], 300.0)
    u0, v0 = wind_uv(4, 270)
    u1, v1 = wind_uv(10, 180)
    assert p.wind(300.0) == pytest.approx((u0, v0))
    assert p.wind(800.0) == pytest.approx(((u0 + u1) / 2, (v0 + v1) / 2))
    assert p.wind(5000.0) == pytest.approx((u1, v1)) and p.wind(0.0) == pytest.approx((u0, v0))
    assert p.at(1500.0) == ISA().at(1500.0)                    # thermodynamics: ISA, whatever the wind table
    assert Profile([], 0.0).wind(100.0) == (0.0, 0.0)


def test_layered_atmosphere_for_the_3dof():
    from rocketstudio.flight.atmosphere import wind_uv
    from rocketstudio.flight.environment import Profile
    p = Profile([{"height_agl_m": 0, "speed_m_s": 5, "from_deg": 270}], 100.0)
    la = p.layered()
    T, pr, rho, a, u, v = la.at_full(600.0)
    assert (u, v) == pytest.approx(wind_uv(5, 270))
    assert rho == pytest.approx(p.at(600.0)[2], rel=1e-4)


def test_module_registered_and_solves():
    from rocketstudio.core.modules import Registry
    reg = Registry.default()
    spec = reg.get("environment")
    out = spec.solver(spec.input_model.model_validate({"wind": {"levels": [{"height_agl_m": 0, "speed_m_s": 3, "from_deg": 90}]}}), {}, {}, None)
    v = out.values
    assert v["wind"]["levels"][0]["speed_m_s"] == 3.0 and v["profile"]["height_agl_m"][0] == 0.0
    assert all(math.isfinite(x) for x in v["profile"]["rho_kg_m3"])
