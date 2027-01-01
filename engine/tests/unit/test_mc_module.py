"""T16 MC-01, MC-02, MC-03, MC-05, MC-08: the Monte Carlo module through the pipeline (serial runs): AsGiven inputs, stale
propagation (flight and upstream stale it; limits, ceiling, field and workers stale nothing), a run with no dispersion is the
nominal flight bit for bit, cancel keeps the finished runs and resume equals an uninterrupted run, a larger N reuses the runs,
a failed run is reported, the read-time checks (field, 3-sigma apogee, card sigmas), and project files stay byte-identical."""

from __future__ import annotations

import copy
import os

import pytest

pytest.importorskip("rocketpy")

from t16_helpers import OFF, Ctx, case_of, mc_project, serial, solve_up  # noqa: E402


def _reg():
    from rocketstudio.core.modules import Registry
    return Registry.default()


def test_inputs_are_stored_as_given():
    from rocketstudio.mc.module import McInputs
    assert McInputs.model_validate({}).model_dump(mode="python") == {}
    m = McInputs.model_validate({"runs": 100, "parameters": {"drag_scale": {"sd": 0.1}}})
    assert m.model_dump(mode="python") == {"runs": 100, "parameters": {"drag_scale": {"sd": 0.1}}}
    with pytest.raises(Exception):
        McInputs.model_validate({"parameters": {"nope": {}}})
    with pytest.raises(Exception):
        McInputs.model_validate({"runs": 5})
    with pytest.raises(Exception):
        McInputs.model_validate({"parameters": {"thrust_scale": {"dist": "custom"}}})
    with pytest.raises(Exception):
        McInputs.model_validate({"parameters": {"thrust_scale": {"mode": "per_layer"}}})


def test_provider_and_dependencies():
    from rocketstudio.core.modules import PROVIDERS
    from rocketstudio.design.inputs import AsGiven
    spec = _reg().get("mc")
    assert "rocketstudio.mc.module" in PROVIDERS and issubclass(spec.input_model, AsGiven)
    assert set(spec.depends_on) >= {"flight", "design", "motor_library", "aero", "environment", "recovery"}


def test_zero_dispersion_run_is_the_nominal_flight():
    from rocketstudio.mc import runner
    p = mc_project({"runs": 10, "parameters": OFF})
    up = solve_up(p)
    case = case_of(p)
    rec = runner.run_one(case, 3)
    sm = up["flight"]["summary"]
    assert rec["ok"] and rec["sample"] == {}
    for k in runner.OUT_KEYS:
        assert rec["out"][k] == sm.get(k), k


def _solve(p, ctx=None):
    from rocketstudio.core import pipeline
    out = pipeline.solve(p, "mc", registry=_reg(), ctx=ctx, use_cache=False, force=True)
    bad = [(o.module, o.error) for o in out if o.status == "failed"]
    assert not bad, bad
    return p.results["mc"].values


def test_solve_cancel_resume_extend():
    from rocketstudio.mc import module as M
    from rocketstudio.mc import runner
    p = mc_project({"runs": 16})
    full = _solve(p)
    assert full["complete"] and full["runs_done"] == 16 and full["runs_ok"] == 16
    assert set(full["stats"]["apogee_agl_m"]) >= {"n", "mean", "sd", "min", "max", "p5", "p50", "p95"}
    assert [e["key"] for e in full["landing"]["ellipses"]] == ["1sigma", "2sigma", "3sigma", "95"]
    assert full["convergence"]["n"][-1] == 16 and sum(full["histograms"]["apogee_agl_m"]["counts"]) == 16
    assert full["nominal"]["track"] and full["method"]["known_issues"] == []
    d_full = runner.digest(M.records_from_values(full))
    # cancel after 5 results: the finished runs are kept, each equal to the uninterrupted run's
    q = mc_project({"runs": 16})
    q.modules = copy.deepcopy(p.modules)
    q.results = {k: v for k, v in copy.deepcopy(p.results).items() if k != "mc"}
    part = _solve(q, Ctx(cancel_after=5))
    assert part["cancelled"] and not part["complete"] and 5 <= part["runs_done"] < 16
    kept = M.records_from_values(part)
    ref = M.records_from_values(full)
    assert all(runner.digest({i: kept[i]}) == runner.digest({i: ref[i]}) for i in kept)
    # resume: only the missing runs fly; the result equals the uninterrupted run
    res = _solve(q, Ctx(previous=kept, previous_key=part["case_key"]))
    assert res["complete"] and runner.digest(M.records_from_values(res)) == d_full and res["stats"] == full["stats"]
    assert res["timing"]["reused_runs"] == part["runs_done"]
    # extend 16 -> 20: the 16 are reused and the result equals an uninterrupted 20
    q.modules["mc"].inputs = {"runs": 20}
    ext = _solve(q, Ctx(previous=M.records_from_values(res), previous_key=res["case_key"]))
    r20 = mc_project({"runs": 20})
    r20.modules = copy.deepcopy(q.modules)
    r20.results = {k: v for k, v in copy.deepcopy(q.results).items() if k != "mc"}
    ref20 = _solve(r20)
    assert ext["timing"]["reused_runs"] == 16 and runner.digest(M.records_from_values(ext)) == runner.digest(M.records_from_values(ref20))
    # a previous result of another case is not reused
    q.modules["mc"].inputs = {"runs": 20, "seed": 7}
    other = _solve(q, Ctx(previous=M.records_from_values(res), previous_key=res["case_key"]))
    assert other["timing"]["reused_runs"] == 0


def test_stale_propagation():
    from rocketstudio.core import state
    p = mc_project({"runs": 10})
    _solve(p)
    reg = _reg()
    assert state.status(p, "mc", reg) == "solved"

    def flips(mod, new):
        old = copy.deepcopy(p.modules[mod].inputs)
        p.modules[mod].inputs = new
        st = state.status(p, "mc", reg)
        p.modules[mod].inputs = old
        assert state.status(p, "mc", reg) == "solved"
        return st
    assert flips("flight", {"failure": {"enabled": False}, "sensors": {"noise_sd_Pa": 30.0}}) == "stale"
    ml = copy.deepcopy(p.modules["motor_library"].inputs)
    ml["configurations"][0]["stages"][0]["mounts"][0]["ejection_delay"] = 9.0
    assert flips("motor_library", ml) == "stale"
    env = copy.deepcopy(p.modules["environment"].inputs)
    env["wind"]["levels"][0]["speed_m_s"] += 1.0
    assert flips("environment", env) == "stale"
    assert flips("recovery", {"fill_n": 2.5}) == "stale"
    assert flips("mc", {"runs": 11}) == "stale"
    assert flips("mc", {"runs": 10, "seed": 43}) == "stale"
    assert flips("mc", {"runs": 10, "parameters": {"drag_scale": {"sd": 0.2}}}) == "stale"
    # nothing stale: workers, the site's ceiling and launch field, a safety limit
    assert flips("mc", {"runs": 10, "workers": 3}) == "solved"
    env = copy.deepcopy(p.modules["environment"].inputs)
    env.setdefault("site", {}).update(ceiling_agl_m=500.0, field_boundary_m=[[0, 0], [100, 0], [100, 100]], field_ellipse="95")
    assert flips("environment", env) == "solved"
    p.settings.safety = {"rail_exit": {"min_m_s": 30.0}}
    assert state.status(p, "mc", reg) == "solved" and state.status(p, "flight", reg) == "solved"


def test_field_on_a_project_without_a_site_stales_nothing():
    from rocketstudio.core import state
    p = mc_project({"runs": 10})
    env = copy.deepcopy(p.modules["environment"].inputs)
    env.pop("site", None)
    p.modules["environment"].inputs = env
    _solve(p)
    reg = _reg()
    p.modules["environment"].inputs = {**env, "site": {"field_boundary_m": [[0, 0], [100, 0], [100, 100]]}}
    assert state.status(p, "mc", reg) == "solved" and state.status(p, "flight", reg) == "solved"
    p.modules["environment"].inputs = {**env, "site": {"field_ellipse": "95", "ceiling_agl_m": 300.0}}
    assert state.status(p, "mc", reg) == "solved"


def test_failed_run_is_reported_and_left_out(monkeypatch):
    from rocketstudio.mc import module as M
    from rocketstudio.mc import runner
    monkeypatch.setenv(runner.TEST_HOOKS_ENV, "1")
    p = mc_project({"runs": 10})
    case = case_of(p)
    case["test"] = {"fail": [4]}
    runs = serial(case, range(10))
    assert not runs[4]["ok"] and "test hook" in runs[4]["error"]
    v = M.assemble(case, runs, 10)
    assert v["runs_ok"] == 9 and v["stats"]["apogee_agl_m"]["n"] == 9 and v["failed"][0]["index"] == 4 and v["warnings"]


def test_read_time_checks():
    from rocketstudio.mc import module as M
    p = mc_project({"runs": 14})
    v = _solve(p)
    mx, my = v["landing"]["mean"]
    big = [[mx - 5000, my - 5000], [mx + 5000, my - 5000], [mx + 5000, my + 5000], [mx - 5000, my + 5000]]
    small = [[mx - 1, my - 1], [mx + 1, my - 1], [mx + 1, my + 1], [mx - 1, my + 1]]
    assert M.field_check(v, big)["verdict"] == "pass" and M.field_check(v, big)["landed_inside"] == 14
    assert M.field_check(v, small)["verdict"] == "warn"
    assert M.field_check(v, None)["verdict"] == "na" and M.field_check(v, [[0, 0], [1, 1], [1, 0], [0, 1]])["verdict"] == "na"
    t = v["stats"]["apogee_agl_m"]
    assert M.three_sigma_apogee(v) == t["mean"] + 3.0 * t["sd"]
    cs = M.card_sigmas(v)
    assert set(cs) >= {"apogee", "vmax", "rail", "landing", "time"} and cs["apogee"]["sigma"] == t["sd"] and len(cs["apogee"]["samples"]) == 14
    from rocketstudio.flight import checks
    from rocketstudio.flight import environment as E
    from rocketstudio.recovery import limits
    fv = p.results["flight"].values
    env = E.resolve({**p.modules["environment"].inputs, "site": {**p.modules["environment"].inputs.get("site", {}),
                                                                 "ceiling_agl_m": (fv["summary"]["apogee_agl_m"] + M.three_sigma_apogee(v)) / 2}})
    c = checks.ceiling(fv, env, limits.resolve(None), {"status": "solved", "values": v})
    assert c["nominal_verdict"] == "pass" and c["mc_verdict"] == "warn" and c["verdict"] == "warn" and c["mc_3sigma_m"] == M.three_sigma_apogee(v)
    assert checks.ceiling(fv, env, limits.resolve(None), {"status": "stale", "values": None})["mc_3sigma"].startswith("n/a")
    assert checks.ceiling(fv, env, limits.resolve(None))["mc_3sigma"] == checks.MC_NA


def test_project_files_stay_byte_identical():
    from rocketstudio.io import project_file
    from pathlib import Path
    reg = _reg()
    files = sorted((Path(__file__).resolve().parents[1] / "data" / "projects").glob("*.rocketstudio"))
    assert len(files) >= 5
    for f in files:
        raw = f.read_bytes()
        assert project_file.dumps(project_file.loads(raw.decode("utf-8")), reg).encode("utf-8") == raw, f.name
    p = mc_project({})
    text = project_file.dumps(p, reg)
    p.modules["mc"].inputs = {"runs": 100, "parameters": {"drag_scale": {"sd": 0.2}}}
    assert project_file.dumps(p, reg) != text
    p.modules["mc"].inputs = {}
    assert project_file.dumps(p, reg) == text
    q = mc_project({"runs": 10})
    _solve(q)
    t2 = project_file.dumps(q, reg)
    assert project_file.dumps(project_file.loads(t2), reg) == t2


def test_engine_3dof_case(tmp_path):
    p = mc_project({"runs": 10}, flight={"engine": "3dof", "failure": {"enabled": False}})
    v = _solve(p)
    assert v["engine"] == "3dof" and v["runs_ok"] == 10 and any("3-DOF" in w for w in v["warnings"])


def test_physical_cores():
    from rocketstudio.mc.runner import physical_cores
    n = physical_cores()
    assert 1 <= n <= (os.cpu_count() or n)
