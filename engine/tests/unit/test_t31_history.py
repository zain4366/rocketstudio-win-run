"""T31: the history of runs: the design beside every run, tags, deleting, old histories, re-runs, and designs that come back (EXP-01, EXP-02, EXP-03)."""

from __future__ import annotations

import shutil
import sys

import pytest

from rocketstudio.api.session import ProjectSession, SessionError
from rocketstudio.core import state
from rocketstudio.explore import columns, restore, runs
from t31_helpers import FAST, KNSB, L1, ROOT, ModuleData, RunStore, example, fins, json, newest, pipeline, project_file, snapshot, solve, text


@pytest.fixture()
def store(tmp_path):
    with RunStore(tmp_path / "runs.sqlite") as s:
        yield s


def opened(project) -> ProjectSession:
    s = ProjectSession()
    s.open_text(project_file.dumps(project))
    return s


def pieces(project) -> int:
    """How many different pieces a design has: modules with the same inputs (none, say) share one."""
    d = snapshot.take(project)
    return len({json.dumps(x) for x in (d["settings"], *d["modules"].values())})


def count(store, table: str) -> int:
    return store._all(f"SELECT COUNT(*) n FROM {table}")[0]["n"]


def test_every_run_keeps_the_whole_design_and_shares_what_did_not_change(store):
    p = example()
    solve(p, store, "motor_library", "design")
    assert count(store, "designs") == 1 and count(store, "pieces") == pieces(p)
    before = text(p)
    fins(p, 0.071)
    solve(p, store, "design")
    assert count(store, "designs") == 2 and count(store, "pieces") == pieces(p) + 1                       # only the rocket's piece is new
    first, second = (store.design(store.design_of(i)[0]) for i in (newest(store) - 1, newest(store)))
    assert snapshot.text(first) == before and snapshot.text(second) == text(p) and before != text(p)
    assert store.design_of(newest(store))[1] == p.project.created_utc


def test_the_key_order_of_the_design_is_kept(store):
    p = example()
    p.modules["environment"] = ModuleData(inputs=dict(reversed(list(p.modules["environment"].inputs.items()))))
    solve(p, store, "environment")
    assert snapshot.text(store.design(store.design_of(newest(store))[0])) == text(p)


def test_a_failed_run_is_kept_with_its_error(store, monkeypatch):
    p = example()

    def broken(*_a):
        raise RuntimeError("the wind table is torn")
    from dataclasses import replace

    from rocketstudio.core.modules import Registry
    reg = Registry.default()
    monkeypatch.setitem(reg._specs, "environment", replace(reg.get("environment"), solver=broken))
    assert pipeline.solve(p, "environment", store=store, upstream=False)[-1].status == "failed"
    row = runs.table(store, {"status": "failed"})["rows"][0]
    assert row["status"] == "failed" and "torn" in row["error"] and row["whole"] and row["results"] == []
    assert runs.table(store, {"q": "torn"})["total"] == 1


def test_a_design_comes_back_byte_for_byte_and_one_undo_takes_it_away(store):
    p = example()
    solve(p, store, *FAST)
    run, stored = newest(store), text(p)
    s = opened(p)
    s.set_inputs("environment", {"rail.length_m": 1.23})
    changed = s.document_copy()
    fins(changed, 0.05)
    s.set_inputs("design", inputs=changed.modules["design"].inputs)
    before, steps = s.document(), len(s._undo)
    out = restore.put_back(s, store, run)
    assert out["changed"] and out["whole"] and text(s.document_copy()) == stored and len(s._undo) == steps + 1
    assert out["brought_back"] and set(FAST) <= {m for m, v in state.statuses(s.document_copy()).items() if v == "solved"}
    after = s.document()
    s.undo()
    assert s.document() == before                                                                                 # results included
    s.redo()
    assert s.document() == after
    s.undo()
    assert s.document() == before


def test_restore_leaves_records_alone(store):
    p = example()
    solve(p, store, "environment")
    s = opened(p)
    s.set_inputs("environment", {"rail.length_m": 1.23})
    s.set_settings("simple")
    s.set_simulations(rows=[])
    kept = json.loads(s.document())["settings"]
    restore.put_back(s, store, newest(store))
    now = json.loads(s.document())["settings"]
    assert now == kept and now["mode"] == "simple"


def test_the_same_design_is_no_step(store):
    p = example()
    solve(p, store, "environment")
    s = opened(p)
    out = restore.put_back(s, store, newest(store))
    assert out["changed"] is False and s._undo == [] and out["same_project"] is True


def test_results_come_back_without_a_solver(store, monkeypatch):
    p = example()
    solve(p, store, *FAST)
    q = example()
    from rocketstudio.core.modules import Registry
    reg = Registry.default()
    from dataclasses import replace

    def never(*_a):
        raise AssertionError("a solver ran")
    for m in FAST:
        monkeypatch.setitem(reg._specs, m, replace(reg.get(m), solver=never))
    assert set(pipeline.bring_back(q, store)) == set(FAST)
    assert q.results["aero"].values == p.results["aero"].values and q.results["aero"].provenance.cache.hit


def test_a_run_of_another_project_opens_as_a_new_one(store):
    p = example(KNSB)
    solve(p, store, "solid")
    s = opened(example(L1))
    out = restore.put_back(s, store, newest(store), "new")
    now = s.document_copy()
    assert out["into"] == "new" and text(now) == text(p) and now.project.name == p.project.name and s.path is None and state.status(now, "solid") == "solved"


def test_a_history_from_before_opens_and_gives_back_what_it_has(tmp_path):
    f = tmp_path / "runs.sqlite"
    shutil.copy(ROOT / "tools" / "t31" / "history_before.sqlite", f)
    with RunStore(f) as store:
        t = runs.table(store)
        assert t["total"] == 5 and not any(r["whole"] for r in t["rows"]) and t["unread"] == 0
        aero = next(r for r in t["rows"] if r["module"] == "environment")
        s = opened(example())
        s.set_inputs("environment", {"rail.length_m": 1.23})
        rest = {m: v.inputs for m, v in s.document_copy().modules.items() if m != "environment"}
        out = restore.put_back(s, store, aero["id"])
        now = s.document_copy()
        assert out["whole"] is False and now.modules["environment"].inputs["rail"]["length_m"] != 1.23 and {m: v.inputs for m, v in now.modules.items() if m != "environment"} == rest
        with pytest.raises(restore.RestoreError, match="before designs were kept"):
            restore.put_back(s, store, aero["id"], "new")
        again = pipeline.rerun(store, aero["id"])
        # that history was written on Linux; on another system the last digit of a sine may be another one
        assert again["identical"] is True if sys.platform == "linux" else numbers(store.get(again["run_id"])["result"]) == pytest.approx(numbers(store.get(aero["id"])["result"]), rel=1e-12, abs=1e-15)


def numbers(v) -> list[float]:
    if isinstance(v, (dict, list)):
        return [n for x in (v.values() if isinstance(v, dict) else v) for n in numbers(x)]
    return [v] if isinstance(v, (int, float)) else []


def test_a_history_of_this_version_opens_in_the_one_before(store):
    """The schema number and the first tables are as they were (ADR-034 decision 1)."""
    p = example()
    solve(p, store, "environment")
    assert store._all("SELECT value FROM meta WHERE key='schema_version'")[0]["value"] == "1"
    names = [r["name"] for r in store._all("PRAGMA table_info(runs)")]
    assert names == ["id", "created_utc", "module", "kind", "status", "cache_key", "input_hash", "own_input_hash", "project_name", "inputs_json", "versions_json", "settings_json", "result_json", "warnings_json",
                     "credibility_json", "error_json", "started_utc", "finished_utc", "duration_s"]


def test_restore_is_refused_when_the_project_changes_meanwhile(store):
    p = example()
    solve(p, store, "environment")
    s = opened(p)
    with pytest.raises(SessionError, match="changed"):
        s.put_design(snapshot.take(p), None, expect=s.revision + 1)


def test_deleting_takes_only_what_nobody_uses(store):
    p = example()
    solve(p, store, "motor_library", "design")
    fins(p, 0.071)
    solve(p, store, "design")
    keep = newest(store)
    store.tag([keep, keep - 1], ["a"])
    assert store.delete([keep - 1, keep - 2]) == 2
    assert store.count() == 1 and count(store, "designs") == 1 and count(store, "pieces") == pieces(p) and count(store, "tags") == 1
    assert snapshot.text(store.design(store.design_of(keep)[0])) == text(p)


def test_run_again_gives_the_same_numbers_and_keeps_the_design(store):
    p = example(KNSB)
    solve(p, store, "solid", "environment")
    for i in (newest(store) - 1, newest(store)):
        out = pipeline.rerun(store, i)
        assert out["identical"] is True and out["engines_changed"] is False and store.design_of(out["run_id"]) == store.design_of(i)
        assert store.get(out["run_id"])["kind"] == "rerun" and store.get(out["run_id"])["project_name"] == p.project.name


def test_run_again_says_when_numbers_differ(store):
    p = example()
    solve(p, store, "environment")
    i = newest(store)
    r = store.get(i)["result"]
    r["rail"]["length_m"] = 9.0
    store._db.execute("UPDATE runs SET result_json=?, versions_json=? WHERE id=?", (json.dumps(r), json.dumps({"app": "0.0.1"}), i))
    out = pipeline.rerun(store, i)
    assert out["identical"] is False and out["engines_changed"] is True


def test_times_are_no_result():
    a = {"x": 1.0, "run_s": 2.0, "rows": [{"seconds": 1, "y": 2}], "timing": {"a": 1}}
    b = {"x": 1.0, "run_s": 3.0, "rows": [{"seconds": 9, "y": 2}], "timing": {"a": 7}}
    assert pipeline.untimed(a) == pipeline.untimed(b) == {"x": 1.0, "rows": [{"y": 2}]}


@pytest.mark.parametrize("column,label,kind", [("design.Fins.span_m", "Rocket › Fins › span", "length"), ("solid.segments[1].core_diameter_m", "Solid motor › segments 2 › core diameter", "length"), ("flight.summary.apogee_agl_m", "Apogee", "altitude"),
                                               ("solid.nominal.isp_vac_s", "Specific impulse, vacuum (solid motor)", "isp"), ("mc.stats.apogee_agl_m.sd", "Apogee, 1 sigma", "altitude"), ("thermo.of", "Propellants › of", None), ("solid.segments", "Solid motor › number of segments", None)])
def test_names_and_units_of_columns(column, label, kind):
    assert (columns.label(column), columns.kind_of(column)) == (label, kind)
