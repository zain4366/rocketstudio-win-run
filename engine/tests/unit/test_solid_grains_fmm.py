"""SOL-02, SOL-03: grain primitives, both fast-marching backends, burnback tables."""

import math

import numpy as np
import pytest

from rocketstudio.solid import burnback, checks, fmm, grains
from t8_helpers import need_skfmm


def circle_map(n=256, r0=0.3):
    h = 2.0 / (n - 5)
    x = -1.0 - 2 * h + h * np.arange(n)
    X, Y = np.meshgrid(x, x)
    r = np.hypot(X, Y)
    return r - r0, h, r


def test_own_fmm_distance_to_circle_converges():
    """Measured: max error 0.21 cell, halving with the cell size (first order overall)."""
    errs = []
    for n in (128, 256):
        phi, h, r = circle_map(n)
        T, label = fmm.distance_map(phi, h, "own", limit=r <= 1.0 + 3 * h)
        m = (r > 0.3) & (r <= 1.0)
        errs.append(np.abs(T - (r - 0.3))[m].max())
        assert errs[-1] < 0.25 * h
        assert label == fmm.OWN_LABEL
    assert errs[1] < 0.6 * errs[0]


def test_skfmm_and_own_agree():
    need_skfmm()
    phi, h, r = circle_map(192)
    a, la = fmm.distance_map(phi, h, "own")
    b, lb = fmm.distance_map(phi, h, "scikit-fmm")
    m = (r > 0.3) & (r <= 1.0)
    # The own solver is first order (README: largest error 0.21 cell against the exact distance),
    # scikit-fmm second order: they differ by the own solver's error. Laptop round 2 measured
    # 0.051 h here (scikit-fmm 2025.6.23), so the bound is the documented own-solver accuracy.
    assert np.abs(a - b)[m].max() < 0.25 * h
    assert lb.startswith("scikit-fmm")


def test_fmm_errors_and_cancel():
    with pytest.raises(fmm.FmmError) as e:
        fmm.distance_map(np.ones((20, 20)), 0.1, "own")
    assert e.value.code == "NO_INTERFACE"
    with pytest.raises(fmm.FmmError):
        fmm.distance_map(np.full((20, 20), np.nan), 0.1, "own")
    with pytest.raises(fmm.FmmError):
        fmm.resolve_backend("fast")

    class Stop(Exception):
        pass
    calls = []

    def cancel():
        calls.append(1)
        if len(calls) > 2:
            raise Stop
    phi, h, _ = circle_map(256)
    with pytest.raises(Stop):
        fmm.distance_map(phi, h, "own", cancel=cancel)


def test_sd_polygon_square():
    sq = [[-1, -1], [1, -1], [1, 1], [-1, 1]]
    X = np.array([[0.0, 2.0, 1.0, 0.5]])
    Y = np.array([[0.0, 0.0, 3.0, 0.9]])
    d = grains.sd_polygon(X, Y, sq)
    assert np.allclose(d, [[-1.0, 1.0, 2.0, -0.1]])
    assert grains.polygon_area(sq) == pytest.approx(4.0)


@pytest.mark.parametrize("bad,code", [
    ({"shape": "hex", "outer_diameter_m": 0.05, "length_m": 0.1}, "UNKNOWN_SHAPE"),
    ({"shape": "bates", "outer_diameter_m": 0.05, "length_m": 0.1, "core_diameter_m": 0.06}, "BAD_VALUE"),
    ({"shape": "bates", "outer_diameter_m": 0.05, "length_m": 0.1}, "MISSING_FIELD"),
    ({"shape": "star", "outer_diameter_m": 0.05, "length_m": 0.1, "points": 2, "tip_radius_m": 0.01, "valley_radius_m": 0.005}, "BAD_VALUE"),
    ({"shape": "star", "outer_diameter_m": 0.05, "length_m": 0.1, "points": 5, "tip_radius_m": 0.01, "valley_radius_m": 0.02}, "BAD_VALUE"),
    ({"shape": "custom", "outer_diameter_m": 0.05, "length_m": 0.1, "polygons": [[[0, 0], [1, 1]]]}, "BAD_POLYGON"),
    ({"shape": "custom", "outer_diameter_m": 0.05, "length_m": 0.1, "polygons": [[[0, 0], [0.01, 0], [0.02, 0]]]}, "BAD_POLYGON"),
    ({"shape": "bates", "outer_diameter_m": 0.05, "length_m": 0.1, "core_diameter_m": 0.02,
      "inhibited": {"forward": True, "aft": True, "port": True}}, "NOTHING_BURNS"),
    ({"shape": "end_burner", "outer_diameter_m": 0.05, "length_m": 0.1, "inhibited": {"aft": True}}, "NOTHING_BURNS"),
])
def test_validation_errors(bad, code):
    with pytest.raises(grains.GrainError) as e:
        grains.validate(bad)
    assert e.value.code == code


def test_bates_analytic_matches_published_example():
    """R. Nakka design1.html Example 2 (see checks.py)."""
    e = checks.hand_calculations()[0]
    assert e["id"] == "nakka-bates-kn"
    for r in e["rows"]:
        assert r["rel"] <= 0.01, r


@pytest.mark.parametrize("name,shape,seg", checks.KN_CASES)
def test_kn_map_vs_analytic_own_backend(name, shape, seg):
    r = checks.kn_vs_analytic(seg, map_size=256, backend="own")
    assert r["path"] == "fast-marching"
    assert r["max_rel"] <= 0.005, (name, r["max_rel"])


@pytest.mark.parametrize("shape", list(checks.SHAPE_EXAMPLES))
def test_every_shape_burns_back_and_conserves_volume(shape):
    seg = checks.SHAPE_EXAMPLES[shape]
    burnback.clear_cache()
    t = burnback.segment_table(seg, map_size=256, backend="own")
    assert t.web_burnout > 0 and t.burning_area(0.0) > 0
    assert burnback.volume_check(t) <= 0.005
    if shape not in grains.ANALYTIC:
        assert t.cs.path == "fast-marching"
        assert abs(t.cs.closure) < 0.01


def test_inhibited_faces_change_initial_area_exactly():
    D, d, L = 0.075, 0.022, 0.1
    ring = 0.25 * math.pi * (D * D - d * d)
    port = math.pi * d * L
    for inh, ends in (({}, 2), ({"forward": True}, 1), ({"forward": True, "aft": True}, 0)):
        t = burnback.segment_table({"shape": "bates", "outer_diameter_m": D, "length_m": L, "core_diameter_m": d, "inhibited": inh})
        assert float(t.burning_area(0.0)) == pytest.approx(port + ends * ring, rel=1e-12)
    t = burnback.segment_table({"shape": "bates", "outer_diameter_m": D, "length_m": L, "core_diameter_m": d, "inhibited": {"port": True}})
    assert float(t.burning_area(0.0)) == pytest.approx(2 * ring, rel=1e-12)
    t = burnback.segment_table({"shape": "tubular", "outer_diameter_m": D, "length_m": L, "core_diameter_m": d})
    assert float(t.burning_area(0.0)) == pytest.approx(port, rel=1e-12)


def test_motor_geometry_keeps_burnout_steps_and_end_burner_rule():
    segs = checks.bates(n=2) + [dict(checks.SHAPE_EXAMPLES["tubular"], length_m=0.05)]
    geo = burnback.motor_geometry(segs, web_steps=100)
    assert np.all(np.diff(geo.w) > 0)
    assert geo.burning_area[-1] == 0.0
    with pytest.raises(grains.GrainError) as e:
        burnback.motor_geometry(checks.bates(n=1) + [checks.SHAPE_EXAMPLES["end_burner"]])
    assert e.value.code == "END_BURNER_POSITION"
    with pytest.raises(grains.GrainError):
        burnback.motor_geometry([])


def test_contour_polylines_of_bates_are_circles():
    seg = checks.SHAPE_EXAMPLES["bates"]
    lines = burnback.contour_polylines(seg, 0.005, map_size=256, backend="own")
    pts = np.array([p for ln in lines for p in ln])
    r = np.hypot(pts[:, 0], pts[:, 1])
    assert np.abs(r - (0.011 + 0.005)).max() < 1e-4
