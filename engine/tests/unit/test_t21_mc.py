"""T21: the Monte Carlo module with Latin hypercube, correlation, auto-stop, the split by source and the sensitivity (MC-04, MC-06,
MC-07, MC-09), on T16's test project flown by the 3-DOF engine (fast, no RocketPy needed)."""

import copy

import pytest

from rocketstudio.core import pipeline
from rocketstudio.core.modules import Registry
from rocketstudio.mc import autostop, module as M, runner
from t16_helpers import OFF, mc_project, solve_up

REG = Registry.default()


@pytest.fixture(scope="module")
def proj():
    p = mc_project({"runs": 12}, flight={"failure": {"enabled": False}, "engine": "3dof"})
    solve_up(p)
    return p


def solve(p, mc):
    q = copy.deepcopy(p)
    q.modules["mc"].inputs = copy.deepcopy(mc)
    pipeline.solve(q, "mc", registry=REG)
    r = q.results["mc"]
    return r


def test_default_case_has_nothing_new(proj):
    up = {m: proj.results[m].values for m in ("design", "motor_library", "aero", "environment", "recovery", "flight")}
    case = M.build_case(up, M.McInputs.model_validate({"runs": 12}))
    assert "mc_design" not in case and "propulsion" not in case and "motor_notes" not in case
    assert M.McInputs.model_validate({"runs": 12}).model_dump(mode="python") == {"runs": 12}
    v = solve(proj, {"runs": 12}).values
    assert "mc_design" not in v and "autostop" not in v and "sensitivity" not in v


def test_lhs_and_correlation_solve(proj):
    r = solve(proj, {"runs": 30, "sampling": "lhs", "parameters": {"structure_mass": {"sd": 0.02}, "structure_cg": {"sd": 0.003}},
                     "correlation": {"ids": ["structure_mass", "structure_cg"], "matrix": [[1, 0.8], [0.8, 1]]}})
    assert r.status == "solved", r.error
    v = r.values
    assert v["mc_design"]["sampling"] == "lhs" and v["mc_design"]["correlation"]["ids"] == ["structure_mass", "structure_cg"]
    assert v["runs_ok"] == 30


def test_non_psd_matrix_fails_with_its_code(proj):
    r = solve(proj, {"runs": 10, "correlation": {"ids": ["structure_mass", "structure_cg", "thrust_scale"],
                                                 "matrix": [[1, 0.9, 0.9], [0.9, 1, -0.9], [0.9, -0.9, 1]]}})
    assert r.status == "failed" and r.error.code == "MC_CORRELATION_NOT_PSD"


def test_autostop_stops_where_the_rule_says_and_repeats(proj):
    mc = {"runs": 2500, "seed": 3, "parameters": {**OFF, "drag_scale": {"on": True, "sd": 0.05}, "wind_speed": {"on": True, "sd": 0.1}},
          "auto_stop": {"on": True, "band": 0.02}}
    a = solve(proj, mc).values
    b = solve(proj, mc).values
    st = a["autostop"]
    assert st["stopped"] and st["k"] >= 200 and st["runs"] < 2500
    assert a["convergence"]["stop"] == {"k": st["k"], "runs": st["runs"]}
    recs = M.records_from_values(a)
    assert max(recs) == st["runs"] - 1
    assert autostop.scan(recs, autostop.settings(mc["auto_stop"]))[0] == st["k"]
    assert runner.digest(recs) == runner.digest(M.records_from_values(b))


def test_split_adds_up(proj):
    v = solve(proj, {"runs": 300, "seed": 2, "parameters": {**OFF, "drag_scale": {"on": True}, "thrust_scale": {"on": True},
                                                           "rail_inclination": {"on": True}}}).values
    sp = v["split"]["apogee_agl_m"]
    assert abs(sum(sp["shares"].values()) - 1.0) < 1e-9
    assert sp["shares"]["rocket"] > 0.2 and sp["shares"]["motor"] > 0.05
    assert "of which" in sp["text"] and "from the motor" in sp["text"]


def test_sensitivity_small_run(proj):
    mc = {"runs": 12, "seed": 4, "parameters": {**OFF, "drag_scale": {"on": True}, "thrust_scale": {"on": True}},
          "sensitivity": {"on": True, "base_runs": 32, "bootstrap": 100}}
    a = solve(proj, mc).values
    s = a["sensitivity"]
    assert s["inputs"] == ["thrust_scale", "drag_scale"] or sorted(s["inputs"]) == ["drag_scale", "thrust_scale"]
    assert s["runs_total"] == 32 * 4 and s["runs_done"] == 128
    rows = s["outputs"]["apogee_agl_m"]["rows"]
    assert {r["input"] for r in rows} == {"thrust_scale", "drag_scale"}
    assert rows[0]["ST"] >= rows[1]["ST"]
    assert len(s["scatter"]["x"]["drag_scale"]) == 32
    b = solve(proj, mc).values
    assert b["sensitivity"]["digest"] == s["digest"]
