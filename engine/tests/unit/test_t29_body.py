"""T29 (CFD-04, CFD-08; ADR-032): the outline of a rocket's bodies, its mesh, and the drag of a nose at one Mach number and in a sweep."""

from __future__ import annotations

import numpy as np
import pytest

from rocketstudio.cfd_host import flow as F
from rocketstudio.cfd_host import known_flows as K
from rocketstudio.cfd_host import sweep as W
from rocketstudio.cfd_host.case import CaseError
from t29_helpers import B, model


# ------------------------------------------------------------------ outline

def test_the_outline_is_the_rockets_bodies_on_the_axis():
    m = model()
    o = B.outline(m)
    assert o.x[0] == 0 and o.r[0] == pytest.approx(0, abs=1e-6) and (np.diff(o.x) > 0).all()
    assert o.length == pytest.approx(max(x + b.length for b in m.bodies for x, _, _ in b.instances) - min(x for b in m.bodies for x, _, _ in b.instances))
    assert {p["id"] for p in o.parts if not p.get("step")} <= {b.id for b in m.bodies}
    assert set(f.name for f in m.fins) <= set(o.left_out)


def test_a_change_of_the_outside_changes_the_key_and_nothing_else_does():
    o = B.simple("ogive", 3.0, 6.0)
    d = o.as_dict()
    assert B.outline_key(o) == B.outline_key(d) == B.outline_key(B.Outline.from_dict(d))
    assert B.outline_key({**d, "r_m": [r * 1.001 for r in d["r_m"]]}) != B.outline_key(o)
    assert B.outline_key({**d, "left_out": ["Fins"]}) == B.outline_key(o)


def test_a_step_becomes_a_short_slope_whose_drag_is_kept_apart():
    a, b = ({"id": "a", "name": "Nose"}, np.array([0, 0.1]), np.array([0, 0.02])), ({"id": "b", "name": "Tube"}, np.array([0.1, 0.5]), np.array([0.03, 0.03]))
    o = B._put_together([a, b], 1e-3, [])
    step = [p for p in o.parts if p.get("step")]
    assert len(step) == 1 and step[0]["x0"] == pytest.approx(0.1) and step[0]["x1"] - step[0]["x0"] < 0.1 and "10 mm" in o.notes[0]
    assert o.radius == pytest.approx(0.03)


@pytest.mark.parametrize("given,code", [([0.05], "BAD_MACH"), ([1.0, 9.0], "BAD_MACH"), (list(np.linspace(0.4, 3, 40)), "BAD_SWEEP")])
def test_mach_numbers_the_flow_cannot_take_are_refused(given, code):
    with pytest.raises(CaseError) as e:
        W.machs(given)
    assert e.value.code == code


def test_a_sweep_runs_upwards_without_doubles():
    assert W.machs([2.0, 0.8, 0.8, 1.2]) == [0.8, 1.2, 2.0] and W.machs(None) == list(W.DEFAULT_MACHS)


# ------------------------------------------------------------------ mesh and case

@pytest.mark.parametrize("machs", [[0.6], [1.5, 3.0]])
@pytest.mark.parametrize("cells", [6000, 100000])
def test_the_mesh_has_the_cells_asked_for_and_columns_at_the_joints(machs, cells):
    o = B.outline(model())
    m = B.body_mesh(o, cells, machs)
    assert m.cells == pytest.approx(cells, rel=0.05)
    s = m.spec["scale_m"]
    for p in o.parts:
        assert np.abs(m.x[0] * s - p["x1"]).min() < 1e-6 * s
    assert np.asarray(m.spec["far"]) >= (12 if min(machs) < 1.15 else 6)


def test_air_without_a_body_stays_as_it_is():
    d = {"gamma": 1.4, "mach": 2.0, "angle_deg": 0.0, "length": 1.0, "height": 0.5, "cells": [12, 8]}
    c = K.corner(d)
    s = F.Solver(c)
    for _ in range(20):
        s.step()
    assert np.abs(F.primitive(s.U, 1.4) - np.array([1.0, 2.0, 0.0, 1 / 1.4])).max() < 1e-12


def test_the_next_mach_number_starts_from_the_flow_before():
    c, o = K.ogive({"calibres": 2.0, "mach": 1.5, "cells": 1200})
    U = F.Solver(c).U
    n = W.next_case(c, U, B.air(0), 2.0)
    w = F.primitive(n.U0, B.GAMMA)
    assert n.mesh is c.mesh and n.meta["mach"] == 2.0 and w[-1, 0, 1] == pytest.approx(B.ahead(2.0)[1]) and (w[..., 3] > 0).all()
    bad = np.array(U)
    bad[0, 0] = np.nan
    assert np.isfinite(W.next_case(c, bad, B.air(0), 2.0).U0).all()                               # a flow that broke gives a fresh start


# ------------------------------------------------------------------ drag

@pytest.fixture(scope="module")
def nose():
    d = {"calibres": 3.0, "mach": 2.0, "cells": 1800}
    c, o = K.ogive(d)
    s = F.Solver(c)
    for _ in range(700):
        s.step()
    return d, c, o, s


def test_the_drag_of_a_nose_is_near_the_published_one(nose):
    d, c, o, s = nose
    cd = K.measure_ogive(d, c, F.primitive(s.U, B.GAMMA), o)["cd"]
    assert cd == pytest.approx(K.head_drag(3.0, 2.0), rel=0.06)


def test_a_cylinder_has_no_pressure_drag_and_the_parts_add_up(nose):
    _, c, o, s = nose
    f = B.BodyFlow(c, F.primitive(s.U, B.GAMMA), B.air(0))
    f.shape = o
    g = f.drag()
    by = {p["id"]: p["cd"] for p in g["parts"]}
    assert abs(by["cylinder"]) < 1e-9 and g["cd"] == pytest.approx(by["nose"]) and abs(f.balance()) < 0.01
    skin = f.lines()["skin"]
    assert skin["x_m"] == sorted(skin["x_m"]) and int(np.argmax(skin["cp"])) < 5                  # the highest pressure is at the tip
    assert [q["kind"] for q in f.outlines()] == ["body", "sting"] and len(f.streamlines(5)) == 5


def test_the_runs_own_force_gives_the_same_coefficient(nose):
    """The page shows the drag while it runs: (force - less) * per."""
    from rocketstudio.cfd_host import module as cm
    _, c, o, s = nose
    k = B.drag_scale(c, o.ref_area_m2)
    row = cm.sample(s, 1.0)
    FJ = s.residual(s.U)[2]
    assert max(abs((q - k["less"]) * k["per"] - B.drag(c, FJ, o)["cd"]) for q in [min(row, key=lambda q: abs((q - k["less"]) * k["per"] - B.drag(c, FJ, o)["cd"]))]) < 1e-9


# ------------------------------------------------------------------ exact answers of the checks

def test_expansion_and_cones_have_their_limits():
    nu = np.degrees(K.prandtl_meyer(2.0, 1.4))
    assert nu == pytest.approx(26.38, abs=0.005)                                                   # NACA Report 1135, table II
    assert float(K.mach_of_angle(np.radians(nu), 1.4)) == pytest.approx(2.0, abs=1e-9)
    p, beta = K.cone_exact(2.0, 5.0, 1.4)
    t = np.radians(5.0)
    slender = 2 * t * t * np.log(2 / (np.sqrt(3) * t))                                             # pressure coefficient of slender-body theory
    assert p - 1 == pytest.approx(0.7 * 4 * slender, rel=0.15) and beta == pytest.approx(30.0, abs=0.2)     # a slim cone: hardly more than the Mach angle
    rows = [K.cone_exact(2.0, a, 1.4) for a in (5, 10, 15, 20)]
    assert all(a[0] < b[0] and a[1] < b[1] for a, b in zip(rows, rows[1:]))
