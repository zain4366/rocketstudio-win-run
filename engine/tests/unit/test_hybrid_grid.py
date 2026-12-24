"""The thermochemistry grid's blocks (HYB-04; ADR-019 decision 14): split at limits that move with Pc, exact to the limit on both
sides, clamped and flagged outside. The numbers are invented shapes; verify_T19 G1 compares the real grids with NASA CEA."""

from __future__ import annotations

import copy
import math

import pytest

from rocketstudio.hybrid import grid as G


def limit(pc: float) -> float:
    return 2.9 - 0.01 * math.log(pc / 1e6)


def f(of: float, pc: float) -> dict[str, float]:
    """Smooth on each side of limit(pc); gamma jumps there, as equilibrium gamma does where solid carbon disappears."""
    x = math.log(pc / 1e6)
    return {"Tc_K": 2000.0 + 150.0 * of + 10.0 * x, "M_kg_mol": 0.020 + 0.0004 * of, "cstar_m_s": 1300.0 + 60.0 * of - of * of + x,
            "gamma": (1.23 if of < limit(pc) else 1.28) + 0.004 * of, "Cf_vac": 1.66 + 0.003 * of}


def doc() -> dict:
    pcs = G.DEFAULT_PC
    edges = [[1.6] * len(pcs), [limit(p) for p in pcs], [G.OF_MAX] * len(pcs)]
    ts = [[0.98 * i / 13 for i in range(14)], [0.02 + 0.98 * i / 39 for i in range(40)]]
    blocks = [{"t": t, "values": {q: [[f(G.node_of(lo, hi, x), p)[q] for lo, hi, p in zip(edges[k], edges[k + 1], pcs)] for x in t]
                                  for q in G.QUANTITIES}} for k, t in enumerate(ts)]
    return {"schema": G.SCHEMA, "pair": "N2O/HTPB", "eps_ref": G.EPS_REF, "axes": {"pc_Pa": pcs}, "of_edges": edges, "blocks": blocks}


def test_HYB_04_blocks_are_exact_up_to_a_moving_limit():
    g = G.Grid(doc())
    for pc in (1.0e5, 3.3e5, 2.7e6, 9.9e6, 1.0e7):
        for d in (-0.5, -1e-2, -1e-6, 1e-6, 1e-2, 0.5, 6.0):
            of = limit(pc) + d
            raw, note = g.raw(of, pc)
            assert note == ""
            for q, v in f(of, pc).items():
                assert raw[q] == pytest.approx(v, rel=2e-5), (q, of, pc)
            assert g.cstar(of, pc) == raw["cstar_m_s"]
    pts = g.cell_centres()
    assert len(pts) == (len(G.DEFAULT_PC) - 1) * (14 + 40)       # 13 + 39 cells, and one at the limit in each block
    assert any(0 < of - limit(pc) < 0.06 for of, pc in pts) and any(0 < limit(pc) - of < 0.02 for of, pc in pts)


def test_HYB_04_outside_the_grid_is_clamped_and_flagged():
    g = G.Grid(doc())
    for of, pc, at in ((0.4, 1e6, (1.6, 1e6)), (50.0, 1e6, (20.0, 1e6)), (4.0, 5e4, (4.0, 1e5)), (4.0, 3e7, (4.0, 1e7))):
        raw, note = g.raw(of, pc)
        assert "outside the grid" in note and raw == g.raw(*at)[0]
        assert g.point(of, pc, 5.0).clamped == note


def test_HYB_04_malformed_grids_are_refused():
    for change, code in ((lambda d: d.update(schema="rocketstudio.hybrid-grid/1"), "GRID_SCHEMA"),
                         (lambda d: d["of_edges"].pop(), "GRID_SHAPE"),
                         (lambda d: d["of_edges"][1].__setitem__(3, 1.5), "GRID_AXES"),
                         (lambda d: d["of_edges"][0].__setitem__(3, 1.5), "GRID_AXES"),
                         (lambda d: d["blocks"][1]["values"]["gamma"].pop(), "GRID_SHAPE"),
                         (lambda d: d["blocks"][0]["values"]["Tc_K"][2].__setitem__(1, float("nan")), "GRID_VALUE")):
        d = copy.deepcopy(doc())
        change(d)
        with pytest.raises(G.GridError) as e:
            G.Grid(d)
        assert e.value.code == code


def test_HYB_04_the_generators_axes():
    ts = [G.block_t(k) for k in range(len(G.BLOCK_NODES))]
    assert ts[0][0] == 0.0 and ts[-1][-1] == 1.0 and [len(t) for t in ts] == list(G.BLOCK_NODES)
    assert all(t[0] == G.LIMIT_GAP for t in ts[1:]) and all(t[-1] == pytest.approx(1.0 - G.LIMIT_GAP) for t in ts[:-1])
    assert set(G.OF_MIN) == set(G.PAIRS) and len(G.EDGES) == len(G.BLOCK_NODES) + 1
