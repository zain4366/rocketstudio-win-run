"""FLT-02 atmosphere (T3): US Standard Atmosphere 1976 (PLAN 8.1) and wind conventions (PLAN 8.7).

Reference values: U.S. Standard Atmosphere, 1976 (NOAA/NASA/USAF), Table I, geopotential
altitudes. Wind is meteorological: direction it blows FROM, degrees clockwise from North.
"""

import math

import pytest

from rocketstudio.flight import atmosphere as A

US1976 = [  # geopotential m, T K, p Pa, rho kg/m3
    (0.0, 288.150, 101325.0, 1.2250),
    (11000.0, 216.650, 22632.06, 0.36392),
    (20000.0, 216.650, 5474.889, 0.088035),
    (32000.0, 228.650, 868.0187, 0.013225),
]


@pytest.mark.parametrize("h,T,p,rho", US1976)
def test_isa_layers_geopotential(h, T, p, rho):
    t, pp, rr, a = A.isa_geopotential(h)
    assert t == pytest.approx(T, rel=1e-6)
    assert pp == pytest.approx(p, rel=2e-6)
    assert rr == pytest.approx(rho, rel=2e-4)
    assert a == pytest.approx(math.sqrt(1.4 * 287.053 * T), rel=1e-9)


def test_geometric_to_geopotential():
    # r0 = 6 356 766 m (US 1976): 11 km geopotential is 11 019.07 m geometric
    assert A.geopotential(11019.07) == pytest.approx(11000.0, abs=0.01)
    t, *_ = A.ISA().at(11019.07)
    assert t == pytest.approx(216.65, abs=1e-3)


@pytest.mark.parametrize("frm,u,v", [(0.0, 0.0, -1.0), (90.0, -1.0, 0.0), (180.0, 0.0, 1.0),
                                     (270.0, 1.0, 0.0), (45.0, -math.sqrt(0.5), -math.sqrt(0.5))])
def test_wind_from_to_uv(frm, u, v):
    uu, vv = A.wind_uv(1.0, frm)
    assert uu == pytest.approx(u, abs=1e-12)
    assert vv == pytest.approx(v, abs=1e-12)
    spd, back = A.wind_from(uu, vv)
    assert spd == pytest.approx(1.0)
    assert back % 360.0 == pytest.approx(frm % 360.0, abs=1e-9)


def test_layered_wind_interpolates_in_altitude_above_sea_level():
    atm = A.LayeredAtmosphere.from_wind_levels(
        [{"z_m": 0.0, "wind_speed_m_s": 2.0, "wind_from_deg": 270.0},
         {"z_m": 1000.0, "wind_speed_m_s": 10.0, "wind_from_deg": 270.0}], elevation_m=500.0)
    _, _, _, _, u, v = atm.at_full(1000.0)       # 1000 m ASL = 500 m above ground
    assert u == pytest.approx(6.0) and v == pytest.approx(0.0, abs=1e-12)
