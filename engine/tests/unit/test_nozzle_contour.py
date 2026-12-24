"""NOZ-01, NOZ-02: conical and Rao parabolic bell contours (rocketstudio.nozzle.contour, rao)."""

import math

import numpy as np
import pytest

from rocketstudio.nozzle import contour, rao

RT = 0.007
TABLE = [(0.8, 10, 6.45, 25.0, 10.0, 0.985), (0.8, 25, 11.94, 30.0, 8.0, 0.987), (0.8, 50, 18.12, 32.0, 7.5, 0.988),
         (0.6, 10, 4.84, 32.5, 17.0, 0.961), (0.6, 25, 8.96, 36.0, 14.0, 0.968), (0.6, 50, 13.59, 39.0, 18.0, 0.974)]


def geo(kind="conical", eps=8.0, **kw):
    g = {"type": kind, "throat_diameter_m": 2 * RT, "exit_diameter_m": 2 * RT * math.sqrt(eps), "half_angle_rad": math.radians(15.0)}
    g.update(kw)
    return g


@pytest.mark.parametrize("deg", [10.0, 15.0, 18.0, 25.0])
def test_NOZ_01_conical_length_formula_and_divergence_factor(deg):
    a = math.radians(deg)
    c = contour.build(geo(half_angle_rad=a))
    rd = c.dims["downstream_radius_m"]
    want = (RT * (math.sqrt(8.0) - 1.0) + rd * (1.0 / math.cos(a) - 1.0)) / math.tan(a)
    assert c.dims["length_m"] == pytest.approx(want, rel=1e-12)
    assert c.divergence["factor"] == pytest.approx(0.5 * (1.0 + math.cos(a)), rel=1e-14)
    assert c.dims["reference_cone_length_m"] == pytest.approx(RT * (math.sqrt(8.0) - 1.0) / math.tan(math.radians(15.0)), rel=1e-12)
    assert c.stations["exit"]["angle_rad"] == pytest.approx(a, abs=1e-12)


def test_NOZ_01_cone_factor_is_the_printed_value():
    assert contour.build(geo()).divergence["factor"] == pytest.approx(0.9829, rel=1e-4)       # Sutton Table 3-4


def test_NOZ_02_dimensions_and_stations():
    c = contour.build(geo(inlet_diameter_m=0.05))
    d = c.dims
    assert d["throat_diameter_m"] == 2 * RT and d["area_ratio"] == pytest.approx(8.0)
    assert d["upstream_radius_m"] == pytest.approx(1.5 * RT) and d["downstream_radius_m"] == pytest.approx(0.382 * RT)
    assert d["total_length_m"] == pytest.approx(d["convergent_length_m"] + d["length_m"])
    assert c.stations["throat"]["x_m"] == 0.0 and c.stations["throat"]["r_m"] == RT
    assert c.stations["inlet"]["r_m"] == pytest.approx(0.025) and c.stations["inlet"]["x_m"] < 0
    assert c.x[0] == pytest.approx(c.stations["inlet"]["x_m"]) and c.x[-1] == pytest.approx(d["length_m"])
    assert c.r[-1] == pytest.approx(RT * math.sqrt(8.0)) and float(c.r.min()) == pytest.approx(RT)
    assert np.all(np.diff(c.x) > 0)


@pytest.mark.parametrize("kind", ["conical", "bell"])
def test_NOZ_02_wall_is_continuous_in_position_and_slope(kind):
    c = contour.build(geo(kind, eps=25.0, bell_fraction=0.8, points=400))
    j = c.joints()
    assert j["position_m"] <= 1e-9 and j["slope_rad"] <= 1e-6
    # the stored wall angle is the slope of the stored points
    num = np.arctan2(np.diff(c.r), np.diff(c.x))
    mid = 0.5 * (c.angle[1:] + c.angle[:-1])
    assert float(np.max(np.abs(num - mid))) < 2e-3


@pytest.mark.parametrize("fraction,eps,length,tn,te,lam", TABLE)
def test_NOZ_01_rao_bell_reproduces_the_published_table(fraction, eps, length, tn, te, lam):
    c = contour.build(geo("bell", eps=float(eps), bell_fraction=fraction, points=600))
    assert c.dims["length_m"] / RT == pytest.approx(length, rel=0.01)
    m = contour.measured_angles(c)
    assert math.degrees(m["theta_n_rad"]) == pytest.approx(tn, rel=0.01)
    assert math.degrees(m["theta_e_rad"]) == pytest.approx(te, rel=0.01)
    assert c.divergence["factor"] == pytest.approx(lam, rel=1e-12) and c.in_table_range
    assert "Sutton" in c.angles_from
    # the parabola starts on the downstream throat arc, tangent to it
    n = c.stations["inflection"]
    rd = c.dims["downstream_radius_m"]
    assert n["x_m"] == pytest.approx(rd * math.sin(math.radians(tn)), rel=1e-9)
    assert n["r_m"] == pytest.approx(RT + rd * (1.0 - math.cos(math.radians(tn))), rel=1e-9)


def test_rao_table_interpolates_between_nodes_and_holds_the_edge_outside():
    a = rao.angles(10.0, 0.7)
    assert math.degrees(a["theta_n_rad"]) == pytest.approx(0.5 * (25.0 + 32.5)) and a["inside"] and a["how"] == "interpolated"
    lo, hi = rao.angles(10.0, 0.8), rao.angles(25.0, 0.8)
    mid = rao.angles(math.sqrt(250.0), 0.8)                      # half way in ln(eps)
    assert mid["theta_n_rad"] == pytest.approx(0.5 * (lo["theta_n_rad"] + hi["theta_n_rad"]))
    out = rao.angles(6.0, 0.9)
    assert not out["inside"] and out["lambda"] is None and "nearest tabulated" in out["how"]
    assert out["theta_n_rad"] == pytest.approx(math.radians(25.0)) and out["theta_e_rad"] == pytest.approx(math.radians(10.0))
    assert len(rao.table()["rows"]) == 6 and "Table 3-4" in rao.table()["source"]


def test_bell_outside_the_table_is_flagged_and_entered_angles_are_used():
    c = contour.build(geo("bell", eps=6.0, bell_fraction=0.8))
    assert not c.in_table_range and c.divergence["factor"] is None
    assert any("outside" in w and "Table 3-4" in w for w in c.warnings)
    c2 = contour.build(geo("bell", eps=6.0, bell_fraction=0.8, theta_n_rad=math.radians(23.0), theta_e_rad=math.radians(12.0)))
    m = contour.measured_angles(c2)
    assert math.degrees(m["theta_n_rad"]) == pytest.approx(23.0, rel=0.01) and math.degrees(m["theta_e_rad"]) == pytest.approx(12.0, rel=0.01)
    assert c2.angles_from == "entered"


@pytest.mark.parametrize("bad,code", [
    (dict(theta_n_rad=math.radians(5.0), theta_e_rad=math.radians(4.0)), "BELL_INFEASIBLE"),
    (dict(theta_n_rad=math.radians(20.0), theta_e_rad=math.radians(30.0)), "BELL_INFEASIBLE"),
    (dict(bell_fraction=0.2), "BAD_VALUE"), (dict(exit_diameter_m=0.001), "BAD_VALUE"), (dict(points=5), "BAD_VALUE"),
    (dict(type="spike"), "UNKNOWN_TYPE"), (dict(inlet_diameter_m=0.001), "BAD_VALUE"), (dict(half_angle_rad=0.0, type="conical"), "BAD_VALUE"),
])
def test_bad_geometry_is_refused_with_the_error_shape(bad, code):
    g = geo("bell", eps=10.0, bell_fraction=0.8)
    g.update(bad)
    with pytest.raises(contour.NozzleError) as e:
        contour.build(g)
    assert e.value.code == code and set(e.value.as_dict()) == {"code", "message", "why", "fix", "field"}
