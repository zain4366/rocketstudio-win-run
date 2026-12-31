"""T29 (CFD-03, SOL-09; ADR-032): the motor at an instant of its burn, the mesh of its port, and a short flow in it."""

from __future__ import annotations

import math

import numpy as np
import pytest

from rocketstudio.cfd_host import flow as F
from rocketstudio.cfd_host.case import CaseError
from t29_helpers import P, area, cm, motor, port


def refused(code, f, *a, **kw):
    with pytest.raises(CaseError) as e:
        f(*a, **kw)
    assert e.value.code == code and e.value.message
    return e.value


# ------------------------------------------------------------------ the motor at an instant

def test_the_named_instants_lie_in_the_burn():
    _, v = motor()
    t, n = P.instants(v), v["nominal"]
    assert n["t_ignition_s"] == t["start"] <= t["peak"] <= t["end"] <= t["to"] <= n["t_web_burnout_s"]


@pytest.mark.parametrize("name", ["BATES x3", "Tubular", "Star", "two propellants"])
@pytest.mark.parametrize("instant", ["start", "peak", "end"])
def test_the_grain_gives_the_motors_own_flow(name, instant):
    p = port(name, instant)
    made = sum(sum(g.flow.values()) for g in p.grains)
    assert made == pytest.approx(p.mass_flow, rel=1e-9)
    assert p.mass_flow == pytest.approx(p.gas.p0_Pa * area(p.throat_radius) / p.gas.cstar_m_s, rel=1e-12)
    assert all(0 < g.radius <= g.outer * (1 + 1e-9) and g.x1 > g.x0 for g in p.grains)


def test_each_face_burns_by_its_area():
    m, _ = motor()
    p, s = port(instant="start"), m["segments"][0]
    g = p.grains[0]
    ap, ag, length = area(g.radius), area(0.5 * s["outer_diameter_m"]), g.x1 - g.x0
    assert g.flow["bore"] / g.flow["fore"] == pytest.approx(2 * math.pi * g.radius * length / (ag - ap), rel=5e-3) and g.flow["fore"] == g.flow["aft"]


@pytest.mark.parametrize("inhibited,burns", [("fore", {"bore", "aft"}), ("aft", {"bore", "fore"}), ("fore aft", {"bore"})])
def test_an_inhibited_face_gives_no_gas_and_stays(inhibited, burns):
    p = port(inhibited=inhibited)
    first, L = p.grains[0], motor()[0]["segments"][0]["length_m"]
    assert {f for f, v in first.flow.items() if v > 0} == burns
    web = p.web[0]
    assert first.x1 - first.x0 == pytest.approx(L - web * (len(burns) - 1), rel=1e-9) and web > 0


def test_a_port_that_is_not_round_becomes_a_round_one_of_the_same_area():
    from rocketstudio.solid import burnback
    m, _ = motor("Star")
    p = port("Star", "start")
    seg = cm.P._segments(*motor("Star"))[0]
    tab = burnback.segment_table(seg, map_size=256, n_levels=200)
    assert area(p.grains[0].radius) == pytest.approx(tab.port_area(p.web[0]), rel=1e-9)
    assert not p.grains[0].round and any("same area" in n and "estimate" in n for n in p.notes)


def test_each_segment_has_its_own_propellants_gas():
    p = port("two propellants")
    th = [g.theta for g in p.grains]
    assert len(set(np.round(th, 6))) == 2 and min(th) < 1 < max(th)
    flows = np.array([sum(g.flow.values()) for g in p.grains])
    assert float((flows * np.array(th)).sum() / flows.sum()) == pytest.approx(1.0, abs=5e-3)      # the mean of c* squared is the nozzle's


def test_a_time_outside_the_burn_is_refused_with_the_times_that_are_not():
    e = refused("TIME_OUTSIDE_BURN", P.motor_at, *motor(), "custom", 99.0)
    t = P.instants(motor()[1])
    assert f"{t['from']:.4g}" in e.why and f"{t['to']:.4g}" in e.why
    assert port(instant="custom", t_s=0.5 * (t["from"] + t["to"])).instant == "custom"


def test_a_grain_with_a_rod_on_the_axis_has_no_round_flow():
    assert refused("PORT_NOT_ROUND", P.motor_at, *motor("Rod and tube"), "peak").fix


def test_an_end_burner_is_the_closed_end():
    p = port("End burner", inhibited="fore")
    assert p.grains[0].radius == 0 and p.left == p.grains[0].x1 and p.grains[0].flow["bore"] == 0


def test_own_gap_and_the_assumed_one():
    a, b = port(), port(gap_m=0.01)
    assert any("Assumed" in n for n in a.notes) and not any("Assumed" in n for n in b.notes)
    assert b.grains[1].x0 - b.grains[0].x1 == pytest.approx(0.01 + 2 * b.web[0], rel=1e-9)


# ------------------------------------------------------------------ mesh and case

@pytest.mark.parametrize("cells", [6000, 25000, 100000])
def test_the_mesh_has_the_cells_asked_for_and_lines_on_the_grain(cells):
    p = port()
    m = P.port_mesh(p, cells)
    assert m.cells == pytest.approx(cells, rel=0.05)
    rt = p.throat_radius
    shift = p.nozzle / rt - _inlet(m)
    for g, (ia, ib, j) in zip(p.grains, m.spec["blocks"]):
        assert m.x[0, ia] == pytest.approx(g.x0 / rt - shift, abs=1e-6) and m.x[0, ib] == pytest.approx(g.x1 / rt - shift, abs=1e-6)
        assert m.y[j, ia] == pytest.approx(g.radius / rt, rel=0.03)                             # a row line on the port's wall
        assert m.blank[j:, ia:ib].all() and not m.blank[:j].any()


def _inlet(m) -> float:
    x, w = np.asarray(m.spec["x"]), np.asarray(m.spec["wall"])
    return float(x[np.nonzero(w >= w[0] * (1 - 1e-12))[0][-1]])


def test_exactly_the_given_mass_enters():
    p = port()
    c = P.on_mesh(P.port_mesh(p, 3000), p)
    s = F.Solver(c)
    from rocketstudio.cfd_host import mesh as M
    FI, FJ = s.residual(s.U)[1:3]
    geo = M.geometry(c.mesh)
    unit = 2 * math.pi * p.gas.rho0 * p.gas.velocity * p.throat_radius ** 2
    assert c.meta["mass_in"] * unit == pytest.approx(p.mass_flow, rel=1e-6) and geo["SI"].shape == FI.shape[:2] and FJ.shape[:2] == geo["SJ"].shape


def test_a_port_survives_the_way_through_the_project_file():
    p = port()
    assert P.Port.from_dict(p.as_dict(), p.gas).as_dict() == p.as_dict()


# ------------------------------------------------------------------ the level of the pressure, and a flow

def test_the_level_moves_towards_what_the_throat_passes_and_rests_there():
    q = P.Level(200, 0.9, 0.03, 2e-4)
    assert q.add(50, 1.0, 0.5) == 0 and q.add(100, 1.0, 0.99) == 0
    assert q.add(200, 1.0, 0.99) == pytest.approx(1 + 0.9 * (1 / 0.99 - 1))
    assert q.add(300, 1.0, 0.5) == 0 and q.add(400, 1.0, 0.5) == pytest.approx(1.03)                  # never more than three percent at once
    assert q.add(500, 1.0, 1.0) == 0 and q.add(600, 1.0, 1.0001) == 0                                # close enough: nothing is done


@pytest.fixture(scope="module")
def flow():
    m, v = motor()
    i = cm.CfdInputs(geometry_source="solid", mesh="custom", cells=2000, instant="peak", max_iterations=2500)
    return cm.solve(i, {"_inputs": {"solid": m}, "solid": v}, {}, None)


def test_a_short_flow_is_near_the_one_dimensional_one(flow):
    v = flow.values
    p = v["port"]
    assert abs(v["balance"]["mass"]) < 0.03 and p["nozzle_total_pressure_Pa"] == pytest.approx(p["motor_pressure_Pa"], rel=0.03)
    machs = [r["mach"] for r in p["core"]]
    assert machs == sorted(machs) and len(machs) == 3
    for r in p["core"]:
        assert r["mach"] == pytest.approx(r["mach_1d"], rel=0.1)
    assert p["head_pressure_Pa"] > p["nozzle_total_pressure_Pa"] * 0.99


def test_what_is_stored_gives_the_same_flow_again(flow):
    f = P.PortFlow.of(flow.values)
    assert [r["mach"] for r in f.core()] == pytest.approx([r["mach"] for r in flow.values["port"]["core"]], rel=1e-9)
    rows = f.forces()["rows"]
    assert sum(r["axial_N"] for r in rows if r["id"] != "total") == pytest.approx(rows[-1]["axial_N"])
    lines = f.streamlines(6)
    assert 1 <= len(lines) <= 6 and all(len(q) > 5 for q in lines)
    kinds = [o["kind"] for o in f.outlines()]
    assert kinds[0] == "wall" and kinds.count("grain") == 3


def test_the_result_says_what_it_is(flow):
    v = flow.values
    assert v["badge"] == "ESTIMATE" and v["case"]["source"] == "solid" and v["case"]["instant"] == "peak"
    assert [c.method_id for c in flow.credibility] == ["cfd.euler", "cfd.port"] and any("Assumed" in w for w in flow.warnings)
