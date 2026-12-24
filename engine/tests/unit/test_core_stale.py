"""SH-04 (engine side) / SH-06: dependency graph and stale propagation (UI_SPEC 11 check 6).

UI_SPEC 11 check 6: change the motor's throat diameter -> Flight, Monte Carlo and Structures show
Stale; Solve again clears it. The real declared module graph is used; solvers are stubs.
"""

import pytest

from rocketstudio.core import modules, pipeline, schema, state
from rocketstudio.io import project_file

ALL = ("thermo", "solid", "design", "aero", "recovery", "flight", "mc", "structures")


def stub(module_id):
    def solve(inputs, upstream, settings, ctx):
        return {"module": module_id, "n_inputs": len(inputs), "upstream": sorted(upstream)}
    return solve


@pytest.fixture
def reg():
    r = modules.Registry()
    for m in ALL:
        r.register_solver(m, stub(m), engines=lambda: {"stub": "1"})
    return r


def project():
    p = schema.new_project("stale", created_utc="2026-11-10T00:00:00.000Z")
    p.modules["thermo"] = schema.ModuleData(inputs={"x": 1})
    p.modules["solid"] = schema.ModuleData(inputs={"throat_diameter_m": 0.0125, "segments": 4})
    p.modules["design"] = schema.ModuleData(inputs={"length_m": 1.8})
    p.modules["aero"] = schema.ModuleData(inputs={})
    p.modules["recovery"] = schema.ModuleData(inputs={"main_deploy_m": 150.0})
    p.modules["flight"] = schema.ModuleData(inputs={"motor": {"source": "solid"}, "rail_m": 3.0})
    p.modules["mc"] = schema.ModuleData(inputs={"runs": 500})
    p.modules["structures"] = schema.ModuleData(inputs={"fos": 2.0})
    return p


def test_SH_04_unsolved_then_solved(reg):
    p = project()
    assert set(state.statuses(p, registry=reg).values()) == {"unsolved"}
    pipeline.solve_all(p, registry=reg)
    assert set(state.statuses(p, registry=reg).values()) == {"solved"}


def test_SH_06_declared_motor_chain(reg):
    # T15: flight also reads the motor configurations and the environment (ADR-015 decision 2)
    assert set(reg.deps_of(project(), "flight")) == {"design", "motor_library", "aero", "environment", "recovery", "solid"}
    # T16: Monte Carlo reads the flight and what the flight reads (ADR-016 decision 1); intent unchanged
    assert set(reg.deps_of(project(), "mc")) == {"design", "motor_library", "aero", "environment", "recovery", "flight"}
    # T22: the loads read the flown rocket, its aerodynamics and the air beside the flight (ADR-022); intent unchanged
    assert set(reg.deps_of(project(), "structures")) == {"design", "motor_library", "aero", "environment", "flight"}
    assert set(reg.dependents(project(), "solid")) == {"flight", "mc", "structures"}


def test_UI_SPEC_11_6_throat_change_marks_chain_stale(reg):
    p = project()
    pipeline.solve_all(p, registry=reg)
    p.modules["solid"].inputs["throat_diameter_m"] = 0.0130
    st = state.statuses(p, registry=reg)
    assert {m for m, s in st.items() if s == "stale"} == {"solid", "flight", "mc", "structures"}
    assert {m for m, s in st.items() if s == "solved"} == {"thermo", "design", "aero", "recovery"}
    assert state.explain(p, "solid", registry=reg) == ["inputs changed"]
    assert state.explain(p, "flight", registry=reg) == ["upstream solid changed"]
    assert state.explain(p, "mc", registry=reg) == ["upstream flight changed"]
    # Solve again clears it (the pipeline solves stale upstream modules first).
    out = pipeline.solve(p, "structures", registry=reg)
    assert [o.module for o in out] == ["solid", "flight", "structures"]
    assert state.status(p, "mc", registry=reg) == "stale"
    pipeline.solve_all(p, registry=reg)
    assert set(state.statuses(p, registry=reg).values()) == {"solved"}


def test_SH_04_revert_restores_solved_and_downstream_only(reg):
    p = project()
    pipeline.solve_all(p, registry=reg)
    p.modules["solid"].inputs["throat_diameter_m"] = 0.0130
    p.modules["solid"].inputs["throat_diameter_m"] = 0.0125           # edit undone
    assert set(state.statuses(p, registry=reg).values()) == {"solved"}
    p.modules["flight"].inputs["rail_m"] = 4.0
    st = state.statuses(p, registry=reg)
    assert {m for m, s in st.items() if s == "stale"} == {"flight", "mc", "structures"}


def test_SH_04_key_order_does_not_change_hash(reg):
    p = project()
    pipeline.solve_all(p, registry=reg)
    p.modules["solid"].inputs = {"segments": 4, "throat_diameter_m": 0.0125}
    assert state.status(p, "solid", registry=reg) == "solved"


def test_SH_04_states_survive_save_and_open(reg, tmp_path):
    p = project()
    pipeline.solve_all(p, registry=reg)
    p.modules["solid"].inputs["throat_diameter_m"] = 0.0130
    before = state.statuses(p, registry=reg)
    f = tmp_path / "s.rocketstudio"
    project_file.save(p, f)
    assert state.statuses(project_file.load(f), registry=reg) == before


def test_SH_04_failed_and_absent(reg):
    def boom(inputs, upstream, settings, ctx):
        raise ValueError("no")
    reg.register_solver("aero", boom, engines=lambda: {"stub": "1"})
    p = project()
    out = pipeline.solve(p, "aero", registry=reg)
    assert out[-1].status == "failed" and state.status(p, "aero", registry=reg) == "failed"
    assert p.results["aero"].error.code == "SOLVER_EXCEPTION"
    with pytest.raises(pipeline.PipelineError) as e:
        pipeline.solve(p, "flight", registry=reg)
    assert e.value.code == "UPSTREAM_FAILED"
    del p.modules["mc"]
    assert state.status(p, "mc", registry=reg) == "absent"
