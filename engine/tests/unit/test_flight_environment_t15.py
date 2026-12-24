"""FLT-02, FLT-03, SET-04 (T15): the environment module's new fields (launch date, gravity, site ceiling), the custom CSV
atmosphere (rows reproduced, continuity outside the table, RocketPy's environment equal to ours), the launch-site default, and
projects written before T15 unchanged."""

from __future__ import annotations

import math

import numpy as np
import pytest
from pydantic import ValidationError

from rocketstudio.flight import atmosphere as atm
from rocketstudio.flight import environment as E

CSV = """# a sounding of our own (a cold day)
altitude_asl_m,pressure_hPa,temperature_C,wind_speed_m_s,wind_from_deg
100,1000.0,2.0,3.0,250
600,941.5,-1.2,6.0,255
1500,843.0,-7.0,11.0,262
3000,700.0,-17.5,18.0,270
6000,470.0,-38.0,25.0,275
"""


def test_parse_csv_rows_and_wind():
    r = E.parse_csv(CSV, elevation_m=100.0)
    assert len(r["rows"]) == 5 and r["rows"][0] == {"altitude_asl_m": 100.0, "pressure_Pa": 100000.0, "temperature_K": 275.15}
    assert [w["height_agl_m"] for w in r["wind_levels"]] == [0.0, 500.0, 1400.0, 2900.0, 5900.0]
    prof = E.CustomAtmosphere(r["rows"])
    for row in r["rows"]:
        T, p, rho, a = prof.at(row["altitude_asl_m"])
        assert abs(T - row["temperature_K"]) / row["temperature_K"] <= 1e-12
        assert abs(p - row["pressure_Pa"]) / row["pressure_Pa"] <= 1e-12
        assert abs(rho - p / (atm.R_AIR * T)) <= 1e-15


def test_custom_profile_is_continuous_outside_the_table():
    prof = E.CustomAtmosphere(E.parse_csv(CSV, 100.0)["rows"])
    for z in (100.0, 6000.0):
        lo, hi = prof.at(z - 1e-6), prof.at(z + 1e-6)
        assert abs(lo[0] - hi[0]) < 1e-6 and abs(lo[1] - hi[1]) / hi[1] < 1e-8
    assert prof.at(8000.0)[1] < prof.at(6000.0)[1]


@pytest.mark.parametrize("bad,msg", [("x,y\n1,2\n", "altitude"), ("altitude_m,pressure_Pa\n1,2\n", "temperature"),
                                     ("altitude_m,pressure_Pa,temperature_K\n1,100,280\n", "2 rows"),
                                     ("altitude_m,pressure_Pa,temperature_K\n1,100,280\n1,90,270\n", "same altitude"),
                                     ("altitude_m,pressure_Pa,temperature_K\n1,100,280\nx,1,1\n", "line 3"), ("", "empty")])
def test_parse_csv_errors_name_the_problem(bad, msg):
    with pytest.raises(E.CsvError) as e:
        E.parse_csv(bad)
    assert msg in e.value.message


def test_inputs_new_fields_and_validation():
    m = E.EnvironmentInputs.model_validate({"site": {"elevation_m": 10.0, "date_utc": "2026-06-01T14:30", "gravity_m_s2": 9.81,
                                                     "ceiling_agl_m": 1500.0}})
    r = E.resolve(m)
    assert r["site"]["date_utc"] == "2026-06-01T14:30" and r["site"]["ceiling_agl_m"] == 1500.0
    for bad in ({"site": {"date_utc": "2026-13-01T00:00"}}, {"site": {"date_utc": "June"}}, {"atmosphere": {"model": "custom"}},
                {"atmosphere": {"model": "custom", "rows": [{"altitude_asl_m": 0, "pressure_Pa": 1e5, "temperature_K": 288}]}}):
        with pytest.raises(ValidationError):
            E.EnvironmentInputs.model_validate(bad)


def test_old_inputs_dump_unchanged():
    raw = {"site": {"elevation_m": 300.0}, "rail": {"length_m": 2.0, "inclination_deg": 85.0, "heading_deg": 10.0},
           "wind": {"levels": [{"height_agl_m": 0.0, "speed_m_s": 3.0, "from_deg": 270.0}]}}
    assert E.EnvironmentInputs.model_validate(raw).model_dump(mode="python") == raw
    r = E.resolve(raw)
    assert set(r["site"]) == {"elevation_m", "latitude_deg", "longitude_deg"} and r["atmosphere"] == {"model": "isa"}


def test_isa_profile_unchanged_by_t15():
    e = E.resolve({"site": {"elevation_m": 200.0}, "wind": {"levels": [{"height_agl_m": 0.0, "speed_m_s": 5.0, "from_deg": 270.0}]}})
    p = E.profile_of(e)
    assert type(p.base) is atm.ISA
    for z in (0.0, 1000.0, 11000.0):
        assert p.at(z) == atm.ISA().at(z)


def test_site_default_set04():
    d = {"elevation_m": 1400.0, "latitude_deg": 32.99, "longitude_deg": -106.97, "rail_length_m": 5.2, "inclination_deg": 85.0,
         "heading_deg": 0.0}
    inp = E.from_site_default(d)
    r = E.resolve(inp)
    assert r["site"]["elevation_m"] == 1400.0 and r["rail"] == {"length_m": 5.2, "inclination_deg": 85.0, "heading_deg": 0.0}
    assert E.from_site_default(None) == {} and E.from_site_default({"elevation_m": None}) == {}
    with pytest.raises(ValidationError):
        E.from_site_default({"inclination_deg": 10.0})


def test_rocketpy_environment_equals_ours():
    pytest.importorskip("rocketpy")
    from rocketstudio.flight import project_adapter as pa
    parsed = E.parse_csv(CSV, 100.0)
    e = E.resolve({"site": {"elevation_m": 100.0, "latitude_deg": 45.0, "longitude_deg": 7.0, "date_utc": "2026-06-01T14:00"},
                   "atmosphere": {"model": "custom", "rows": parsed["rows"]}, "wind": {"levels": parsed["wind_levels"]}})
    env = pa.build_environment(e)
    prof = E.profile_of(e)
    for h in np.linspace(0.0, 7000.0, 57):
        z = 100.0 + float(h)
        T, p, rho, _ = prof.at(z)
        assert abs(float(env.pressure(z)) - p) / p <= 1e-6
        assert abs(float(env.temperature(z)) - T) / T <= 1e-6
        assert abs(float(env.density(z)) - rho) / rho <= 1e-6
        u, v = prof.wind(z)
        assert abs(float(env.wind_velocity_x(z)) - u) <= 1e-9 and abs(float(env.wind_velocity_y(z)) - v) <= 1e-9
    assert env.datetime_date.year == 2026 and env.datetime_date.month == 6 and env.datetime_date.hour == 14
