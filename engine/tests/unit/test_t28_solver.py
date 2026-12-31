"""T28: the engine's own flow solver (CFD-01, CFD-02): what must hold on any mesh."""

from __future__ import annotations

import numpy as np
import pytest

from t28_helpers import C, F, GAS, simple


def small(cells=1500, **kw):
    return C.nozzle_case(simple(), GAS, cells=cells, **kw)


def test_gas_at_rest_stays_at_rest():
    """The pressure of the round mesh's slanted cells balances in the closed part, to rounding."""
    c = small(domain="nozzle_plume", t_end_s=1e-6)
    pa, ra = c.meta["ambient_p"], c.meta["ambient_rho"]
    c.slots[C.INLET - 1] = (F.SLIP, (0.0,) * 4)
    s = F.Solver(c)
    for _ in range(20):
        s.step()
    W = F.primitive(s.U, c.gamma)[~c.mesh.blank]
    assert np.abs(W[:, 3] / pa - 1).max() < 1e-10 and np.abs(W[:, 0] / ra - 1).max() < 1e-10 and np.abs(W[:, 1:3]).max() < 1e-10


def test_no_gas_goes_through_a_wall_or_the_axis():
    c = small(domain="nozzle_plume")
    s = F.Solver(c)
    for _ in range(50):
        s.step()
    m = c.mesh
    assert np.abs(s.FJ[m.nj_in, :m.i_exit, 0]).max() < 1e-12 and np.abs(s.FJ[0, :, 0]).max() < 1e-12
    assert np.abs(s.FJ[m.nj_in, :m.i_exit, 3]).max() < 1e-12
    assert (s.FI[m.nj_in + 1:, 1:m.i_exit] == 0).all()


def test_what_leaves_a_cell_enters_its_neighbour():
    """The sum over all cells is what passes the boundary."""
    c = small(domain="nozzle_plume")
    s = F.Solver(c)
    s.step()
    R, FI, FJ = s.residual(s.U)
    m = c.mesh
    net = FI[:, -1, 0].sum() - FI[:m.nj_in, 0, 0].sum() - FI[m.nj_in:, m.i_exit, 0].sum() + FJ[-1, m.i_exit:, 0].sum() - FJ[0, :, 0].sum()
    assert R[..., 0][~m.blank].sum() == pytest.approx(net, abs=1e-12)


@pytest.mark.parametrize("model", ["euler", "laminar"])
def test_choked_flow_goes_through_the_throat(model):
    c = small(domain="nozzle", laminar=model == "laminar")
    s = F.Solver(c)
    first = max(s.step() for _ in range(5))
    for _ in range(1200):
        r = s.step()
    from rocketstudio.cfd_host.gas import choked
    out = s.FI[:, -1, 0].sum() * 2
    assert r < 0.03 * first and s.FI[:, 0, 0].sum() * 2 == pytest.approx(out, rel=0.02)
    assert 0.96 * choked(c.gamma) < out < 1.002 * choked(c.gamma)


def test_a_sudden_start_ends_when_asked_and_takes_one_step_for_all_cells():
    c = small(domain="nozzle", t_end_s=4e-6)
    s = F.Solver(c)
    assert c.unsteady and not s.done
    dt = s.local_dt(s.U)[s.gas].min()
    s.step()
    assert s.time == pytest.approx(min(dt, c.t_end))
    n = 1
    while not s.done:
        s.step()
        n += 1
        assert n < 5000
    assert s.time == c.t_end and np.isfinite(s.U).all()


def test_32_bits_follow_64():
    c = small(domain="nozzle_plume")
    a, b = F.Solver(c), F.Solver(c, np.float32)
    for _ in range(60):
        a.step(), b.step()
    A, B = (F.primitive(np.asarray(s.U, float), c.gamma)[~c.mesh.blank] for s in (a, b))
    assert b.U.dtype == np.float32 and np.abs(B[:, [0, 3]] / A[:, [0, 3]] - 1).max() < 1e-4


def test_damping_leaves_a_steady_flow_alone():
    """Selective frequency damping takes a flow to its running average: with both equal and no change, nothing happens."""
    c = small(domain="nozzle_plume")
    s = F.Solver(c)
    before = s.U.copy()
    s._calm(s.local_dt(s.U))
    assert c.calm > 0 and np.abs(s.U - before).max() < 1e-14 and small(domain="nozzle").calm == 0
