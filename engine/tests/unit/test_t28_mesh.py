"""T28: the mesh fitted to a contour (CFD-01, CFD-08), the gas and its scales."""

from __future__ import annotations

import math

import numpy as np
import pytest

from rocketstudio.cfd_host import mesh as M
from rocketstudio.cfd_host.gas import Gas, area_ratio, choked, mach_of_area, mach_of_pressure, static
from t28_helpers import C, GAS, RT, simple


@pytest.mark.parametrize("cells", [6000, 25000, 100000])
@pytest.mark.parametrize("plume", [False, True])
def test_a_preset_gets_the_cells_it_names(cells, plume):
    m = M.nozzle_mesh(simple(), cells, plume=plume, plume_length=24.0, plume_radius=10.0)
    assert abs(m.cells / cells - 1) < 0.02
    g = M.geometry(m)
    assert (g["V"][~m.blank] > 0).all() and (g["V"][m.blank] == 0).all()
    assert m.x[0, m.i_exit] == pytest.approx(5.0) and (np.diff(m.x[0]) > 0).all()


def test_the_volume_is_the_one_of_the_contour():
    m = M.nozzle_mesh(simple(), 20000)
    c = simple(points=4001)
    x, r = np.array(c["x_m"]) / RT, np.array(c["r_m"]) / RT
    want = np.trapezoid(0.5 * r * r, x) + 0.5 * r[0] ** 2 * (x[0] - m.x[0, 0])       # with the straight piece before the contour
    assert M.geometry(m)["V"].sum() == pytest.approx(want, rel=1e-3)


def test_the_mesh_comes_back_from_the_numbers_kept_with_a_result():
    m = M.nozzle_mesh(simple(), 6000, plume=True, plume_length=24.0, plume_radius=10.0)
    n = M.from_spec(m.spec)
    assert np.array_equal(m.x, n.x) and np.array_equal(m.y, n.y) and np.array_equal(m.blank, n.blank) and (m.i_exit, m.nj_in) == (n.i_exit, n.nj_in)


def test_neighbouring_cells_do_not_jump_in_size():
    m = M.nozzle_mesh(simple(), 25000, plume=True, plume_length=24.0, plume_radius=10.0)
    dx = np.diff(m.x[0])
    assert (np.maximum(dx[1:] / dx[:-1], dx[:-1] / dx[1:]) < 1.25).all()
    dy = np.diff(m.y[:, -1])
    assert (np.maximum(dy[1:] / dy[:-1], dy[:-1] / dy[1:]) < 1.25).all()


def test_with_friction_the_cells_at_the_wall_are_thin():
    a, b = (C.nozzle_case(simple(), GAS, cells=6000, domain="nozzle", laminar=q).mesh for q in (False, True))
    h = [np.diff(np.asarray(m.spec["rows"]))[-1] * m.nj_in for m in (a, b)]
    assert h[0] == pytest.approx(1.0) and h[1] == pytest.approx(C.WALL_CELL_LAMINAR, rel=0.3)


def test_faces_know_their_boundary():
    c = C.nozzle_case(simple(), GAS, cells=6000)
    m = c.mesh
    assert (c.I[:m.nj_in, 0] == -C.INLET).all() and (np.abs(c.J[0]) == C.AXIS).all() and (np.abs(c.J[m.nj_in, :m.i_exit]) == C.WALL).all()
    assert (np.abs(c.I[:, -1]) == C.OUTLET).all() and (c.I[m.nj_in + 1:, 1:m.i_exit] == M.CLOSED).all()


def test_the_scales_belong_to_the_engine():
    """Choked flow with this gas gives p0 At / c*, and c* gives the total temperature."""
    g = Gas(1.21, 6e6, 1600.0, 0.024)
    assert g.rho0 * g.velocity * choked(1.21) == pytest.approx(6e6 / 1600.0)
    assert math.sqrt(g.r_specific * g.t0_K) / choked(1.21) == pytest.approx(1600.0)
    assert g.prandtl == pytest.approx(4 * 1.21 / (9 * 1.21 - 5))


@pytest.mark.parametrize("gamma", [1.13, 1.4])
def test_one_dimensional_flow_both_ways(gamma):
    for m in (0.2, 1.7, 4.0):
        assert float(mach_of_area(area_ratio(m, gamma), gamma, m > 1)) == pytest.approx(m, rel=1e-9)
        assert mach_of_pressure(static(m, gamma)[0], gamma) == pytest.approx(m, rel=1e-9)
    assert area_ratio(2.0, 1.4) == pytest.approx(1.6875)
