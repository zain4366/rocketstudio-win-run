"""T11: DES-02 shapes, DES-03 fins and airfoils (closed forms; no OpenRocket data)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from rocketstudio.design import airfoil, fins, shapes

L, R = 0.3, 0.05


@pytest.mark.parametrize("shape,k", [("conical", 0.0), ("ogive", 1.0), ("ogive", 0.5), ("ellipsoid", 0.0), ("power", 0.5),
                                     ("power", 1.0), ("parabolic", 0.0), ("parabolic", 1.0), ("haack", 0.0), ("haack", 1 / 3)])
def test_DES_02_profiles_meet_both_ends_and_grow(shape, k):
    p = shapes.Profile(shape, L, 0.0, R, k)
    x = np.linspace(0, L, 2001)
    r = p.radius(x)
    assert abs(r[0]) < 1e-12 and abs(r[-1] - R) < 1e-12
    assert np.all(np.diff(r) >= -1e-12)


def test_DES_02_tangent_ogive_is_tangent_and_secant_bulges():
    t = shapes.Profile("ogive", L, 0.0, R, 1.0)
    assert abs(float((t.radius(L) - t.radius(L - 1e-7)) / 1e-7)) < 1e-4
    s = shapes.Profile("ogive", L, 0.0, R, 0.5)
    cone = shapes.Profile("conical", L, 0.0, R)
    assert float(s.radius(L / 2)) > float(cone.radius(L / 2))
    assert shapes.Profile("ogive", L, 0.0, R, 1e-4).radius(L / 2) == pytest.approx(R / 2)


def test_DES_02_bad_shape_or_parameter_refused():
    with pytest.raises(shapes.ShapeError):
        shapes.Profile("bullet", L, 0, R, 0)
    with pytest.raises(shapes.ShapeError):
        shapes.Profile("haack", L, 0, R, 0.5)


def test_DES_05_closed_form_volumes():
    cone = shapes.revolve(shapes.Profile("conical", L, 0, R).radius, L, 0.0, True)
    assert cone.volume == pytest.approx(math.pi * R * R * L / 3, rel=1e-12)
    assert cone.cg_x == pytest.approx(0.75 * L, rel=1e-12)
    ell = shapes.revolve(shapes.Profile("ellipsoid", L, 0, R).radius, L, 0.0, True)
    assert ell.volume == pytest.approx(2 / 3 * math.pi * R * R * L, rel=1e-6)
    for C in (0.0, 1 / 3):
        h = shapes.revolve(shapes.Profile("haack", L, 0, R, C).radius, L, 0.0, True)
        assert h.volume == pytest.approx(R * R * L / 2 * (math.pi + 3 * math.pi * C / 8), rel=1e-6)


def test_DES_02_wall_thickness_filled_and_clipping():
    prof = shapes.Profile("ogive", L, 0, R, 1.0)
    full = shapes.revolve(prof.radius, L, 0.002, True)
    hollow = shapes.revolve(prof.radius, L, 0.002, False)
    assert 0 < hollow.volume < full.volume
    assert shapes.revolve(prof.radius, L, 1.0, False).volume == pytest.approx(full.volume, rel=1e-12)
    cl = shapes.Profile("power", 0.1, 0.02, 0.04, 0.5, clipped=True)
    un = shapes.Profile("power", 0.1, 0.02, 0.04, 0.5, clipped=False)
    for p in (cl, un):
        assert float(p.radius(0.0)) == pytest.approx(0.02, abs=1e-9) and float(p.radius(0.1)) == pytest.approx(0.04, abs=1e-9)
    assert float(cl.radius(0.05)) != pytest.approx(float(un.radius(0.05)), abs=1e-5)
    boat = shapes.Profile("conical", 0.05, 0.04, 0.02)
    assert float(boat.radius(0.0)) == pytest.approx(0.04) and float(boat.radius(0.05)) == pytest.approx(0.02)


def test_DES_05_cylinder_exact():
    b = shapes.cylinder(0.4, 0.03, 0.028)
    v = math.pi * (0.03 ** 2 - 0.028 ** 2) * 0.4
    assert b.volume == pytest.approx(v)
    assert b.i_axial_per_density == pytest.approx(v * (0.03 ** 2 + 0.028 ** 2) / 2)


def test_DES_03_trapezoid_elliptical_freeform():
    a, cx, cy = fins.trapezoid_closed_form(0.08, 0.04, 0.03, 0.06)
    t = fins.trapezoid(0.08, 0.04, 0.03, 0.06)
    assert (t.area, t.cx, t.cy) == pytest.approx((a, cx, cy), rel=1e-12)
    e = fins.elliptical(0.08, 0.06)
    th = np.linspace(0, math.pi, 100001)
    poly = fins.polygon(np.column_stack([0.04 - 0.04 * np.cos(th), 0.06 * np.sin(th)]))
    assert poly.area == pytest.approx(e.area, rel=1e-6)
    assert poly.sxx == pytest.approx(e.sxx, rel=1e-6) and poly.syy == pytest.approx(e.syy, rel=1e-6)
    cw = fins.polygon([[0, 0], [0.08, 0], [0.07, 0.06], [0.03, 0.06]])      # counter-clockwise order
    assert cw.area == pytest.approx(fins.polygon([[0, 0], [0.03, 0.06], [0.07, 0.06], [0.08, 0]]).area)


def test_DES_03_sections_tabs_fillets():
    pf = fins.trapezoid(0.08, 0.04, 0.03, 0.06)
    t = 0.003
    assert fins.section_volume(pf, t, "square") == pytest.approx(t * pf.area)
    assert fins.section_volume(pf, t, "rounded") == pytest.approx(t * pf.area - t * t * (1 - math.pi / 4) * 0.06)
    assert fins.section_volume(pf, t, "airfoil") == pytest.approx(fins.NACA_KAPPA * t * pf.area)
    assert fins.section_volume(pf, t, "airfoil", 0.75) == pytest.approx(0.75 * t * pf.area)
    assert 0.684 < fins.NACA_KAPPA < 0.686
    assert fins.fillet_volume(0.005, 0.08) == pytest.approx(2 * 0.005 ** 2 * (1 - math.pi / 4) * 0.08)
    assert fins.tab_rect({"height": 0.01, "length": 0.04, "position": {"method": "middle", "offset": 0}}, 0.08) == (0.02, 0.06, -0.01, 0.0)
    assert fins.tab_rect({"height": 0.01, "length": 0.04, "position": {"method": "top", "offset": 0.005}}, 0.08)[0] == 0.005
    assert fins.tab_rect({}, 0.08) is None


def _naca(fmt: str) -> str:
    x = (1 - np.cos(np.linspace(0, np.pi, 61))) / 2
    yt = 0.12 * 5 * (0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1015 * x ** 4)
    if fmt == "selig":
        pts = list(zip(x[::-1], yt[::-1])) + [(a, -b) for a, b in zip(x[1:], yt[1:])]
        return "NACA 0012\n" + "\n".join(f"{a:.6f} {b:.6f}" for a, b in pts)
    return (f"NACA 0012\n{len(x)}. {len(x)}.\n\n" + "\n".join(f"{a:.6f} {b:.6f}" for a, b in zip(x, yt)) + "\n\n"
            + "\n".join(f"{a:.6f} {-b:.6f}" for a, b in zip(x, yt)))


def test_DES_03_airfoil_dat_both_formats():
    s, le = airfoil.parse_dat(_naca("selig")), airfoil.parse_dat(_naca("lednicer").encode())
    assert s["format"] == "selig" and le["format"] == "lednicer"
    assert s["thickness_ratio"] == pytest.approx(0.12, abs=2e-3)
    assert s["kappa"] == pytest.approx(le["kappa"], abs=1e-3) == pytest.approx(fins.NACA_KAPPA, abs=5e-3)


# Short ids: pytest puts the test id in an environment variable, which Windows caps at 32,767
# characters (T11 laptop round 1: a 1 MB parameter broke the run). The big input is built in the test.
@pytest.mark.parametrize("bad", ["", "name only\n", "N\n0 0\nzero zero\n1 0\n", "N\n5. 5.\n\n0 0\n1 0\n", "N\n0 0\n1 0\n2 0\n",
                                 "TOO_LARGE"], ids=["empty", "name_only", "text_point", "bad_counts", "no_thickness", "over_1MB"])
def test_DES_03_airfoil_malformed_refused(bad):
    data = b"\xff" * 1_000_001 if bad == "TOO_LARGE" else bad
    with pytest.raises(airfoil.AirfoilError):
        airfoil.parse_dat(data)
