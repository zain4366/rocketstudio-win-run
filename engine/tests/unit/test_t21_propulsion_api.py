"""T21: motor uncertainty in the Monte Carlo (MC-06) on the KNSB example with a calibrated motor, the linearised estimate, and the
T21 sidecar routes (correlation check, erosion apply as one undo step). Uses tools/run_T21.py's own functions, smaller."""

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import run_T21 as R  # noqa: E402
from rocketstudio.core import pipeline, schema, state  # noqa: E402
from rocketstudio.core.modules import Registry  # noqa: E402
from rocketstudio.mc import module as M, params as P, propulsion as PR, runner  # noqa: E402

REG = Registry.default()


@pytest.fixture(scope="module")
def cal_proj():
    p, cal = R._calibrated_project("3dof")
    for m in ("solid", "motor_library", "design", "aero", "environment", "recovery", "flight"):
        out = pipeline.solve(p, m, registry=REG)
        assert out[-1].status == "solved", (m, out[-1].error)
    p.modules["mc"] = schema.ModuleData(inputs={"runs": 10})
    return p, cal


def _case(p, mc):
    q = copy.deepcopy(p)
    q.modules["mc"].inputs = mc
    up = {d: q.results[d].values for d in state.upstream_hashes(q, "mc", REG) if d in q.results}
    up["_inputs"] = {"solid": state.normalised_inputs(q, "solid", REG)}
    return M.build_case(up, M.McInputs.model_validate(mc))


def test_motor_rows_come_from_test_data_and_grain_temperature(cal_proj):
    p, cal = cal_proj
    case = _case(p, {"runs": 10, "parameters": {k: {"on": False} for k in P.IDS}, "propulsion": {"on": True}})
    ids = {r["id"]: r for r in case["rows"] if r["id"].startswith("motor_")}
    assert {"motor_rate", "motor_n", "motor_eta_cstar", "motor_eta_cf", "motor_grain_temperature"} <= set(ids)
    assert ids["motor_rate"]["from"] == "test_data" and ids["motor_grain_temperature"]["from"] == "grain_temperature"
    assert ids["motor_grain_temperature"]["sd"] == pytest.approx(12.5)
    assert {"motor_rate", "motor_n"} <= set(case["motor_block"]["ids"]) and "mc_design" not in case
    assert "propulsion" in case


def test_dependencies_only_with_motor_rows(cal_proj):
    p, _ = cal_proj
    q = copy.deepcopy(p)
    assert "test_data" not in REG.deps_of(q, "mc")
    q.modules["mc"].inputs = {"runs": 10, "propulsion": {"on": True}}
    assert {"test_data", "solid"} <= set(REG.deps_of(q, "mc"))


def test_zero_draws_resolve_to_the_stored_curve(cal_proj):
    p, _ = cal_proj
    case = _case(p, {"runs": 10, "propulsion": {"on": True}})
    pts = PR.solved_curve(case["propulsion"], {"motor_eta_cf": 0.0, "motor_grain_temperature": 0.0})
    cur = p.results["solid"].values["nominal"]["curves"]
    assert pts == [[float(t), float(f)] for t, f in zip(cur["t_s"], cur["thrust_amb_N"])]
    ml = PR.ml_with(case["ml"], pts)
    assert ml == case["ml"]


def test_motor_only_monte_carlo_and_linearised(cal_proj):
    p, _ = cal_proj
    mc = {"runs": 40, "seed": 5, "parameters": {k: {"on": False} for k in P.IDS}, "propulsion": {"on": True}}
    q = copy.deepcopy(p)
    q.modules["mc"].inputs = mc
    pipeline.solve(q, "mc", registry=REG)
    r = q.results["mc"]
    assert r.status == "solved", r.error
    v = r.values
    assert v["runs_ok"] == 40 and v["stats"]["apogee_agl_m"]["sd"] > 0
    case = _case(p, mc)
    on = [x for x in case["rows"] if x.get("on")]
    plan = PR.linear_plan(on)
    case["mc_design"] = {"kind": "explicit", "samples": plan}
    recs = {}
    runner.run_serial(case, list(range(len(plan))), lambda x: recs.__setitem__(x["index"], x))
    lin = PR.linearised(on, [recs[i] for i in range(len(plan))], "apogee_agl_m")
    assert lin["sigma"] > 0 and len(lin["gradient"]) == len(on)


def test_a_calibrated_row_is_not_correlated_twice(cal_proj):
    from rocketstudio.core.modules import ModuleError
    p, _ = cal_proj
    on = {"runs": 10, "propulsion": {"on": True}, "parameters": {"structure_mass": {"on": True, "sd": 0.02}}}
    with pytest.raises(ModuleError) as e:
        _case(p, {**on, "correlation": {"ids": ["structure_mass", "motor_n"], "matrix": [[1, 0.5], [0.5, 1]]}})
    assert e.value.code == "MC_CORRELATION_INVALID" and "motor_n" in e.value.message
    # the grain temperature is not part of the calibration: it can be correlated
    case = _case(p, {**on, "correlation": {"ids": ["structure_mass", "motor_grain_temperature"], "matrix": [[1, 0.5], [0.5, 1]]}})
    assert case["mc_design"]["correlation"]["ids"] == ["structure_mass", "motor_grain_temperature"]


def test_motor_rows_say_when_the_motor_is_not_the_calibrated_one(cal_proj):
    p, _ = cal_proj
    td, sv = p.results["test_data"].values, p.results["solid"].values
    si = state.normalised_inputs(p, "solid", REG)
    _, _, notes = PR.rows(td, si, sv, {"on": True})
    assert not any("not the calibrated one" in n for n in notes), notes
    other = copy.deepcopy(si)
    other["propellant"]["burn_rate"]["ranges"][0]["a_m_s_Pa_n"] *= 1.5
    _, _, notes = PR.rows(td, other, sv, {"on": True})
    assert any("not the calibrated one" in n and "Burn rate" in n for n in notes), notes
    other = copy.deepcopy(si)
    other["nozzle"]["efficiency"] = 1.0                          # the limit of the Cf efficiency: only draws below it are possible
    _, _, notes = PR.rows(td, other, sv, {"on": True})
    assert any("physical limit" in n and "Cf" in n for n in notes), notes


def test_t21_routes(cal_proj):
    p, _ = cal_proj
    td = {"records": [{"id": "e", "name": "e", "channels": R.trace(p.results["solid"].values["nominal"]["curves"]),
                       "mapping": {"columns": {"time": {"column": "t"}}}, "settings": {"filter": {"mode": "none"}}}],
          "active": "e", "erosion": {"record_id": "e", "throat_pre_m": 0.0079, "throat_post_m": 0.0082, "diameter_sd_m": 2e-5}}
    out = R._api_checks(p, td)
    assert out["correlation_error_via_api"], out.get("correlation_error_body")
    assert out["erosion_apply_one_undo"] and out["erosion_undo_restores"], out
