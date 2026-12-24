"""EXP-01 (run store) and EXP-03 (cache by input hash, re-run): SQLite run history."""

import json
import sqlite3

import pytest

from rocketstudio.core import modules, pipeline, schema, store as store_mod
from rocketstudio.core.canonical import canonical_json


@pytest.fixture
def setup(tmp_path):
    calls = []

    def solver(inputs, upstream, settings, ctx):
        calls.append(dict(inputs))
        a = inputs["a"]
        return {"x": a * 1.1, "curve": [a / 3.0, a / 7.0, 0.1 + 0.2], "label": "ok"}

    version = {"stub": "1.0"}
    reg = modules.Registry()
    reg.register_solver("design", solver, engines=lambda: dict(version))
    st = store_mod.RunStore(tmp_path / "runs.sqlite")
    p = schema.new_project("cache", created_utc="2026-11-10T00:00:00.000Z")
    p.modules["design"] = schema.ModuleData(inputs={"a": 3.0})
    yield p, reg, st, calls, version
    st.close()


def test_EXP_03_second_identical_solve_is_a_hit(setup):
    p, reg, st, calls, _ = setup
    o1 = pipeline.solve(p, "design", registry=reg, store=st)[-1]
    v1 = canonical_json(p.results["design"].values)
    assert o1.cache_hit is False and len(calls) == 1
    del p.results["design"]
    o2 = pipeline.solve(p, "design", registry=reg, store=st)[-1]
    assert o2.cache_hit is True and len(calls) == 1
    assert canonical_json(p.results["design"].values) == v1
    assert p.results["design"].values == json.loads(v1)
    assert p.results["design"].provenance.cache.hit is True
    assert o2.run_id == o1.run_id


def test_EXP_03_no_cache_recomputes_identically(setup):
    p, reg, st, calls, _ = setup
    pipeline.solve(p, "design", registry=reg, store=st)
    v1 = canonical_json(p.results["design"].values)
    o = pipeline.solve(p, "design", registry=reg, store=st, use_cache=False, force=True)[-1]
    assert len(calls) == 2 and o.cache_hit is False
    assert canonical_json(p.results["design"].values) == v1


def test_EXP_01_store_has_full_inputs_versions_results(setup):
    p, reg, st, calls, _ = setup
    o = pipeline.solve(p, "design", registry=reg, store=st)[-1]
    run = st.get(o.run_id)
    assert run["module"] == "design" and run["status"] == "solved"
    assert run["inputs"]["inputs"] == {"a": 3.0} and run["inputs"]["upstream"] == {}
    assert run["versions"]["stub"] == "1.0" and "rocketstudio" in run["versions"]
    assert run["result"]["x"] == 3.0 * 1.1
    assert run["input_hash"] == p.results["design"].input_hash
    assert [r["id"] for r in st.list(module="design")] == [o.run_id]
    with sqlite3.connect(st.path) as c:
        assert c.execute("select value from meta where key='schema_version'").fetchone()[0] == "1"


def test_EXP_03_rerun_reproduces(setup):
    p, reg, st, calls, _ = setup
    o = pipeline.solve(p, "design", registry=reg, store=st)[-1]
    rr = pipeline.rerun(st, o.run_id, registry=reg)
    assert len(calls) == 2 and rr["identical"] is True and rr["run_id"] != o.run_id


def test_EXP_03_engine_version_change_misses_cache(setup):
    p, reg, st, calls, version = setup
    pipeline.solve(p, "design", registry=reg, store=st)
    version["stub"] = "1.1"
    del p.results["design"]
    o = pipeline.solve(p, "design", registry=reg, store=st)[-1]
    assert o.cache_hit is False and len(calls) == 2


def test_EXP_01_failed_runs_recorded_not_cached(setup):
    p, reg, st, calls, _ = setup
    p.modules["design"].inputs = {"b": 1}
    o = pipeline.solve(p, "design", registry=reg, store=st)[-1]
    assert o.status == "failed"
    assert st.get(o.run_id)["status"] == "failed" and st.get(o.run_id)["error"]["code"] == "SOLVER_EXCEPTION"
    o2 = pipeline.solve(p, "design", registry=reg, store=st, force=True)[-1]
    assert o2.cache_hit is False
