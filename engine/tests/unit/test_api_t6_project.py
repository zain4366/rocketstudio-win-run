"""T6 project routes (SH-04 UI side, UX-X1, UX-X4, UX-S9; UI_SPEC 11.6 through the sidecar).

The sidecar holds the open project and calls the T5 functions (io.project_file, core.state) the
CLI uses. Stale states come from the T5 stale graph, never from UI logic.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from t6_helpers import req, start, stop

ROOT = Path(__file__).resolve().parents[3]
PROJECTS = ROOT / "engine" / "tests" / "data" / "projects"


@pytest.fixture()
def srv(tmp_path):
    httpd, sc, eng = start(tmp_path)
    yield httpd.server_port, sc, tmp_path
    stop(httpd)


def states(body):
    return {m: d["status"] for m, d in body["modules"].items()}


def test_status_without_project_is_a_new_untitled_project(srv):
    port, _, _ = srv
    st, body = req(port, "GET", "/v1/project/status")
    assert st == 200 and body["name"] == "Untitled" and body["path"] is None
    assert body["dirty"] is False and body["modules"] == {} and body["mode"] == "full"


def test_demo_project_then_throat_edit_marks_downstream_stale(srv):
    port, _, _ = srv
    st, body = req(port, "POST", "/v1/project/demo")
    assert st == 200
    assert set(states(body).values()) == {"solved"}
    st, body = req(port, "POST", "/v1/project/inputs",
                   {"module": "solid", "set": {"throat_diameter_m": 0.013}})
    assert st == 200
    s = states(body)
    assert {m for m, v in s.items() if v == "stale"} == {"solid", "flight", "mc", "structures"}
    assert s["design"] == s["aero"] == s["recovery"] == "solved"
    assert "inputs changed" in body["modules"]["solid"]["why"]
    assert body["dirty"] is True and body["undo"] == 1
    st, body = req(port, "POST", "/v1/project/undo")
    assert set(states(body).values()) == {"solved"} and body["redo"] == 1
    st, body = req(port, "POST", "/v1/project/redo")
    assert states(body)["flight"] == "stale"


def test_nested_set_and_unknown_module(srv):
    port, _, _ = srv
    req(port, "POST", "/v1/project/demo")
    st, body = req(port, "POST", "/v1/project/inputs", {"module": "solid", "set": {"grain.core_m": 0.021}})
    assert st == 200 and states(body)["solid"] == "stale"
    st, mod = req(port, "GET", "/v1/project/module/solid")
    assert mod["inputs"]["grain"]["core_m"] == 0.021 and mod["inputs"]["grain"]["segments"] == 4
    st, body = req(port, "POST", "/v1/project/inputs", {"module": "warp", "set": {"x": 1}})
    assert st == 404 and body["code"] == "UNKNOWN_MODULE" and body["field"] == "module"
    st, body = req(port, "POST", "/v1/project/inputs", {"module": "solid", "set": {"": 1}})
    assert st == 400 and body["code"] == "BAD_PATH"


def test_undo_keeps_100_steps(srv):
    port, _, _ = srv
    req(port, "POST", "/v1/project/new", {"name": "u"})
    for i in range(105):
        req(port, "POST", "/v1/project/inputs", {"module": "design", "set": {"length_m": 1.0 + i / 1000}})
    st, body = req(port, "GET", "/v1/project/status")
    assert body["undo"] == 100


def test_open_text_save_is_byte_identical(srv):
    port, _, tmp = srv
    for p in sorted(PROJECTS.glob("*.rocketstudio")):
        text = p.read_text(encoding="utf-8")
        st, body = req(port, "POST", "/v1/project/open", {"text": text, "filename": p.name})
        assert st == 200, (p.name, body)
        assert body["path"] is None and body["dirty"] is False
        st, body = req(port, "POST", "/v1/project/save", {})
        assert st == 409 and body["code"] == "NO_PATH"
        out = tmp / ("copy_" + p.name)
        st, body = req(port, "POST", "/v1/project/save", {"path": str(out)})
        assert st == 200 and body["path"] == str(out) and body["dirty"] is False
        assert out.read_bytes() == p.read_bytes(), p.name


def test_open_path_and_bad_files(srv):
    port, _, tmp = srv
    p = PROJECTS / "p4_pipeline_stale.rocketstudio"
    st, body = req(port, "POST", "/v1/project/open", {"path": str(p)})
    assert st == 200 and body["path"] == str(p)
    assert states(body)["solid"] in ("stale", "solved", "unsolved")
    st, body = req(port, "POST", "/v1/project/open", {"path": str(tmp / "nope.rocketstudio")})
    assert st == 404 and body["code"] == "NOT_FOUND"
    st, body = req(port, "POST", "/v1/project/open", {"text": "{not json", "filename": "x.rocketstudio"})
    assert st == 422 and body["code"] and body["message"]


def test_mode_is_remembered_per_project(srv):
    port, _, tmp = srv
    req(port, "POST", "/v1/project/new", {"name": "m"})
    st, body = req(port, "POST", "/v1/project/settings", {"mode": "simple"})
    assert st == 200 and body["mode"] == "simple"
    out = tmp / "m.rocketstudio"
    req(port, "POST", "/v1/project/save", {"path": str(out)})
    req(port, "POST", "/v1/project/new", {"name": "other"})
    st, body = req(port, "POST", "/v1/project/open", {"path": str(out)})
    assert body["mode"] == "simple"
    st, body = req(port, "POST", "/v1/project/settings", {"mode": "expert"})
    assert st == 400 and body["field"] == "mode"


def test_solve_needs_a_solver(srv, monkeypatch):
    port, _, _ = srv
    req(port, "POST", "/v1/project/demo")
    # T15: flight has a solver now; Monte Carlo (T16) was the demo's module without one. T16: Monte Carlo has one too;
    # structures (T22) is the demo's module without one. T22: structures has one; the module without one is Optimise (T30).
    # T30: every module has a solver now, so Optimise's is taken away for this test. Intent unchanged
    from rocketstudio.core.modules import Registry
    reg = Registry.default()
    monkeypatch.setitem(reg._specs, "opt", replace(reg.get("opt"), solver=None))
    st, body = req(port, "POST", "/v1/project/solve", {"module": "opt"})
    assert st == 409 and body["code"] == "NO_SOLVER"
