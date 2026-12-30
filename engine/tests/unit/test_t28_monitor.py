"""T28: when a run is finished (CFD-07, PLAN 8.10), what a run takes, and the block of bytes the page gets."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

from rocketstudio.cfd_host import monitor as mon
from t28_helpers import C, GAS, simple

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools" / "t28"))
import histories  # noqa: E402


@pytest.mark.parametrize("h", histories.cases(), ids=lambda h: h["case"])
def test_every_history_gets_its_verdict(h):
    rows = [[float("nan") if x is None else x for x in r] for r in h["samples"]]
    m = mon.judge(rows, **h["options"])
    assert (m.verdict or "not_converged") == h["want"]


def test_a_converged_run_says_at_least_the_orders_that_were_asked_for():
    m = mon.judge([[n, 1.0, 1.0, 3.0, 1.0, 1.0] for n in range(1, 6)] + [[n, 10 ** (-n / 1000), 1.0, 3.0, 1.0, 1.0] for n in range(100, 9000, 100)])
    assert m.verdict == "converged" and m.fallen >= 4.0 and mon.words(m.verdict, m.fallen).startswith("converged, 4.")


def test_the_orders_asked_for_are_never_fewer_than_four_nor_the_iterations_more_than_the_cap():
    m = mon.Monitor(10 ** 9, 1.0)
    assert m.orders == 4.0 and m.cap == 200_000


def test_a_floor_needs_steady_numbers_and_a_mass_balance():
    def rows(out=1.0, thrust=lambda n: 1.0):
        return [[n, 1.0, 1.0, 3.0, 1.0, 1.0] for n in range(1, 6)] + [[n, max(10 ** (-n / 2000), 10 ** -2.6), thrust(n), 3.0, 1.0, out] for n in range(100, 60_001, 100)]
    assert mon.judge(rows()).verdict == "floor" and mon.judge(rows()).fallen == pytest.approx(2.6, abs=0.05)
    assert mon.judge(rows(out=0.99), 60_000).verdict == "not_converged"
    assert mon.judge(rows(thrust=lambda n: 1 + n * 1e-6), 60_000).verdict == "not_converged"


@pytest.mark.parametrize("kw", [{"domain": "nozzle"}, {"domain": "nozzle", "laminar": True}, {"domain": "nozzle_plume"}, {"domain": "nozzle_plume", "laminar": True}])
def test_the_memory_estimate_counts_the_arrays(kw):
    c = C.nozzle_case(simple(), GAS, cells=6000, **kw)
    nj, ni = c.mesh.shape
    a = C.arrays(c)
    faces = (ni + 1) * nj + ni * (nj + 1)
    sent = sum(4 * x.size for x in a.values())
    want = C.memory_bytes(ni, nj, c.laminar, c.calm > 0)
    assert sent < want < 4 * sent and a["faceI"].size + a["faceJ"].size == 4 * faces and a["U"].shape == (nj, ni, 4)
    assert C.memory_bytes(2 * ni, 2 * nj, c.laminar, c.calm > 0) == pytest.approx(4 * want, rel=0.05)


def test_a_block_of_bytes_comes_back_as_it_was():
    a = {"U": np.arange(12, dtype="<f4").reshape(3, 4), "history": np.ones((2, 7), "<f4")}
    head, b = C.unpack(C.pack({"id": "case-1", "text": "ä"}, a))
    assert head["id"] == "case-1" and head["text"] == "ä" and np.array_equal(b["U"], a["U"].ravel()) and b["history"].size == 14


@pytest.mark.parametrize("cut", [0, 3, 10, -4])
def test_a_block_that_is_cut_off_is_refused(cut):
    raw = C.pack({"id": "x"}, {"U": np.ones(8)})
    with pytest.raises(ValueError):
        C.unpack(raw[:cut])


def test_the_plume_is_as_long_as_its_shocks_need():
    """An under-expanded jet's mesh reaches past the Mach disk; a nearly adapted one keeps six diameters."""
    long = C.nozzle_case(simple(), GAS, cells=6000, ambient_p_Pa=4000.0)
    short = C.nozzle_case(simple(), GAS, cells=6000, ambient_p_Pa=101325.0)
    re = short.meta["exit_radius"]
    x = {k: (c.mesh.x[0, -1] - c.mesh.x[0, c.mesh.i_exit]) / (2 * re) for k, c in (("long", long), ("short", short))}
    ratio = long.meta["pe_over_pa_1d"]
    assert x["long"] == pytest.approx(1.6 * 0.69 * long.meta["exit_mach_1d"] * math.sqrt(1.2 * ratio), rel=1e-6)
    assert x["short"] >= 6.0 - 1e-9


def test_a_plume_without_an_edge_is_refused():
    with pytest.raises(C.CaseError) as e:
        C.nozzle_case(simple(), GAS, cells=6000, ambient_p_Pa=0.0)
    assert e.value.code == "AMBIENT_TOO_LOW" and e.value.fix
    with pytest.raises(C.CaseError) as e:
        C.nozzle_case(simple(), GAS, cells=6000, ambient_p_Pa=6e6)
    assert e.value.code == "AMBIENT_TOO_HIGH"
