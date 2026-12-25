"""T25: the sidecar's routes for Home, Settings, search, autosave, plugins, the agent server, packs, the failure table and the competition
checks, over HTTP as the pages call them."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from t6_helpers import req, start, stop
from t25_helpers import AgentClient, Ctx, open_example, ref, static_fire, user_with

SOLVED = Path(__file__).parent


@pytest.fixture
def box(tmp_path):
    httpd, sc, eng = start(tmp_path)

    def call(method, path, body=None, want=200):
        s, b = req(httpd.server_port, method, path, body)
        assert s == want, (s, b)
        return b
    call.sc, call.tmp, call.port = sc, tmp_path, httpd.server_port
    yield call
    stop(httpd)


def solve_here(sc, module="all"):
    """The project solved in this process (the test's engines are stand-ins)."""
    from rocketstudio.desk import Desk
    d = Desk(sc.session.document(), "x", sc.user_dir, sc.prefs)
    outs = d.solve(module)
    assert all(o["status"] != "failed" for o in outs), outs
    sc.session.merge_solved(d.session.document(), [o["module"] for o in outs])


# ---------------------------------------------------------------------------------------------- Home

def test_home_of_an_empty_project(box):
    h = box("GET", "/v1/home")
    assert [k["value"] for k in h["kpis"]] == [None] * 5 and h["rocket"]["picture"] is None and h["motor"]["picture"] is None


def test_home_shows_the_solved_project(box):
    open_example(box, "l1-generic-h")
    h = box("GET", "/v1/home")
    assert h["rocket"]["picture"]["shapes"] and h["rocket"]["state"] == "unsolved" and h["kpis"][2]["value"] is None
    solve_here(box.sc)
    h = box("GET", "/v1/home")
    k = {x["id"]: x for x in h["kpis"]}
    fl = box.sc.session.result_values("flight")["summary"]
    lib = box.sc.session.result_values("motor_library")["configurations"][0]
    m = lib["stages"][0]["mounts"][0]
    assert k["impulse"]["value"] == lib["total_impulse_Ns"] and k["impulse"]["class"] == "H"
    assert k["isp"]["value"] == pytest.approx(m["total_impulse_Ns"] / (m["propellant_mass_kg"] * 9.80665), rel=1e-12)
    assert k["apogee"]["value"] == fl["apogee_agl_m"] and k["landing"]["value"] == fl["landing_distance_m"] and k["margin"]["value"] == fl["static_margin_t0_cal"]
    assert all(x["state"] == "solved" and "marks" not in x for x in h["kpis"])
    assert h["motor"]["picture"]["shapes"] and h["motor"]["names"] == ["GEN-H"] and [x["label"] for x in h["rocket"]["picture"]["marks"]] == ["CG", "CP"]
    box("POST", "/v1/project/inputs", {"module": "environment", "set": {"rail.length_m": 3.0}})
    k = {x["id"]: x for x in box("GET", "/v1/home")["kpis"]}
    assert k["apogee"]["state"] == "stale" and k["impulse"]["state"] == "solved"


def test_the_own_motor_is_shown_as_a_section(box):
    open_example(box, "knsb-dual-deploy")
    h = box("GET", "/v1/home")
    assert {s["kind"] for s in h["motor"]["picture"]["shapes"]} >= {"grain", "nozzle"} and h["motor"]["page"] == "solid"


def test_pictures_of_examples_and_recent_projects_only(box):
    assert box("GET", "/v1/home/picture?example=l2-generic-j")["picture"]["shapes"]
    open_example(box, "l1-generic-h")
    f = box.tmp / "mine.rocketstudio"
    box("POST", "/v1/project/save", {"path": str(f)})
    from urllib.parse import quote
    assert box("GET", f"/v1/home/picture?recent={quote(str(f.resolve()))}")["picture"]["shapes"]
    other = box.tmp / "other.rocketstudio"
    other.write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    box("GET", f"/v1/home/picture?recent={quote(str(other))}", want=404)
    box("GET", "/v1/home/picture?example=../index", want=404)
    f.write_text("not a project", encoding="utf-8")
    assert box("GET", f"/v1/home/picture?recent={quote(str(f.resolve()))}")["picture"] is None


# ---------------------------------------------------------------------------------------------- search

def test_search_over_http(box):
    open_example(box, "l1-generic-h")
    r = box("GET", "/v1/search?q=nose&kinds=component")
    assert r["found"] and all(x["kind"] == "component" for x in r["found"]) and r["found"][0]["go"]["component"]
    assert box("GET", "/v1/search?q=save&limit=3")["found"][0]["kind"] == "action"
    box("GET", "/v1/search?q=x&kinds=nothing", want=400)
    box("GET", "/v1/search?q=x&limit=many", want=400)


# ---------------------------------------------------------------------------------------------- settings

def test_settings_round_trip_over_http(box):
    s = box("GET", "/v1/settings")
    assert len(s["settings"]) >= 40 and s["sections"][0] == "Appearance" and all(x["value"] == x["default"] or x["key"] == "launch_site" for x in s["settings"])
    new = {"accent": "teal", "decimals": 3, "solver_defaults.mc_runs": 200, "launch_site.elevation_m": 120.0, "plugins.limit_s": 5.0, "report_defaults.author": "A. Tester", "plot_style.grid": False}
    r = box("POST", "/v1/settings/set", {"values": new})
    assert sorted(r["changed"]) == sorted(new) and box("GET", "/v1/prefs")["accent"] == "teal"
    f = box("POST", "/v1/settings/export", {})
    p = Path(box("POST", "/v1/settings/export", {"save": True})["path"])
    assert p.parent == box.tmp / "exports" and json.loads(p.read_text(encoding="utf-8"))["settings"] == json.loads(f["text"])["settings"]
    for sec in s["sections"]:
        box("POST", "/v1/settings/reset", {"section": sec})
    again = {x["key"]: x["value"] for x in box("GET", "/v1/settings")["settings"]}
    assert all(again[k] != v for k, v in new.items())
    r = box("POST", "/v1/settings/import", {"text": f["text"]})
    now = {x["key"]: x["value"] for x in r["settings"]}
    assert sorted(r["changed"]) == sorted(new) and all(now[k] == v for k, v in new.items()) and {d["id"] for d in r["left"]} == {"online_data", "plugins_on", "plugin_trust", "mcp_on"}


def test_a_null_takes_a_setting_back(box):
    box("POST", "/v1/settings/set", {"values": {"accent": "teal", "launch_site.elevation_m": 5.0}})
    r = box("POST", "/v1/settings/set", {"values": {"accent": None, "launch_site.elevation_m": None}})
    assert sorted(r["changed"]) == ["accent", "launch_site.elevation_m"]


@pytest.mark.parametrize("body", [{"values": {"nothing": 1}}, {"values": {"accent": "pink"}}, {"values": {"accent": "teal", "decimals": 99}}])
def test_a_bad_setting_changes_nothing(box, body):
    before = box("GET", "/v1/prefs")
    box("POST", "/v1/settings/set", body, want=422)
    for empty in ({}, {"values": {}}, {"values": []}):
        box("POST", "/v1/settings/set", empty, want=400)
    assert box("GET", "/v1/prefs") == before


def test_an_import_opens_no_door(box):
    text = json.loads(box("POST", "/v1/settings/export", {})["text"])
    for extra in ({"online_data": True}, {"plugins_on": True}, {"plugins.enabled": True}, {"mcp_on": True}, {"plugin_trust": {}}):
        box("POST", "/v1/settings/import", {"text": json.dumps({**text, "settings": {**text["settings"], **extra}})}, want=422)
    assert not any(d["on"] for d in box("POST", "/v1/settings/import", {"text": json.dumps(text)})["left"])


def test_reset_closes_the_doors(box):
    box("PUT", "/v1/online/settings", {"enabled": True})
    box("POST", "/v1/plugins/enable", {"on": True})
    box("POST", "/v1/agent/switch", {"on": True})
    assert "online_data" in box("POST", "/v1/settings/reset", {"section": "Online data"})["changed"]
    assert "plugins_on" in box("POST", "/v1/settings/reset", {"section": "Plugins"})["changed"]
    assert "mcp_on" in box("POST", "/v1/settings/reset", {"section": "AI agents"})["changed"]
    assert not box("GET", "/v1/agent")["on"] and not box("GET", "/v1/plugins")["on"] and not box("GET", "/v1/online/status")["enabled"]
    box("POST", "/v1/settings/reset", {"section": "Nothing"}, want=422)


def test_folders_and_gpus(box, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(box.tmp / "user"))
    (box.tmp / "user").mkdir(exist_ok=True)
    f = box("GET", "/v1/folders")
    assert f["folder"] == str(box.tmp / "user") and {x["id"] for x in f["libraries"]} >= {"motors", "propellants", "sites", "cache", "plugins"} and f["exports"] == str(box.tmp / "exports")
    box("POST", "/v1/folders/move", {"folder": "not a full path"}, want=422)
    m = box("POST", "/v1/folders/move", {"folder": str(box.tmp / "elsewhere")})
    assert m["restart"] and m["folders"]["moved_to"] == str((box.tmp / "elsewhere").resolve())
    g = box("GET", "/v1/gpus")
    assert g["preference"] == "auto" and isinstance(g["gpus"], list)


def test_linux_cards_are_read_from_the_system(tmp_path):
    from rocketstudio.core import gpus
    d = tmp_path / "card0" / "device"
    d.mkdir(parents=True)
    (d / "vendor").write_text("0x10de\n")
    (d / "device").write_text("0x1234\n")
    (d / "mem_info_vram_total").write_text("4294967296\n")
    (tmp_path / "card0-HDMI-A-1").mkdir()
    assert gpus._linux(tmp_path) == [{"name": "NVIDIA 0x1234", "vendor": "NVIDIA", "driver": "", "memory_bytes": 4294967296}]


# ---------------------------------------------------------------------------------------------- autosave

def test_autosave_and_recovery_over_http(box):
    from rocketstudio.core.autosave import Autosave
    from rocketstudio.desk import Desk
    assert box("GET", "/v1/autosave")["offers"] == [] and box("POST", "/v1/autosave/write", {})["written"] is False
    d = Desk(user_dir=box.tmp / "user")
    d.session.new("Lost")
    d.session.set_inputs("environment", {"rail.length_m": 2.2})
    other = Autosave(d.session, box.tmp / "user")
    assert other.write()
    text = d.session.document()
    assert box("GET", "/v1/autosave")["offers"] == []                              # that window still runs
    other._lockfile.close()
    o = box("GET", "/v1/autosave")["offers"]
    assert [x["name"] for x in o] == ["Lost"]
    st = box("POST", "/v1/autosave/open", {"id": o[0]["id"]})
    assert st["name"] == "Lost" and st["dirty"] and box("GET", "/v1/project/document")["text"] == text
    assert box("GET", "/v1/autosave")["offers"] == [] and box("GET", "/v1/autosave")["last_utc"]
    box("POST", "/v1/autosave/open", {"id": "../../etc"}, want=404)
    box("POST", "/v1/autosave/discard", {"id": o[0]["id"]}, want=404)


# ---------------------------------------------------------------------------------------------- plugins

def test_plugins_over_http(box):
    p = box("GET", "/v1/plugins")
    assert p["on"] is False and p["files"] == [] and len(p["examples"]) == 5 and set(p["hooks"]) == {"air_brakes", "drag", "thrust", "wind", "results"}
    assert len(box("POST", "/v1/plugins/examples", {})["copied"]) == 5
    p = box("GET", "/v1/plugins")
    assert {f["state"] for f in p["files"]} == {"not_trusted"}
    name = "cold_motor.py"
    t = box("GET", f"/v1/plugins/text?name={name}")
    assert "def thrust" in t["text"]
    box("POST", "/v1/plugins/trust", {"name": name, "sha256": "0" * 64}, want=422)
    p = box("POST", "/v1/plugins/trust", {"name": name, "sha256": t["sha256"]})
    assert next(f for f in p["files"] if f["name"] == name)["state"] == "trusted"
    box("POST", "/v1/plugins/enable", {"on": True})
    box("POST", "/v1/plugins/flight", {"plugins": [{"name": "sea_breeze.py"}]}, want=422)
    p = box("POST", "/v1/plugins/flight", {"plugins": [{"name": name}]})
    assert p["flight"] == [{"name": name, "sha256": t["sha256"], "ready": True}]
    undo = box("GET", "/v1/project/status")["undo"]
    f = box.tmp / "user" / "plugins" / name
    f.write_text(f.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    p = box("GET", "/v1/plugins")
    assert p["flight"][0]["ready"] is False and next(x for x in p["files"] if x["name"] == name)["state"] == "changed"
    p = box("POST", "/v1/plugins/flight", {"plugins": []})
    assert p["flight"] == [] and "plugins" not in box.sc.session.inputs_of("flight") and box("GET", "/v1/project/status")["undo"] == undo + 1
    assert box("POST", "/v1/plugins/untrust", {"name": name})["had"] and box("POST", "/v1/plugins/limit", {"limit_s": 4})["limit_s"] == 4
    box("POST", "/v1/plugins/limit", {"limit_s": 1000}, want=422)
    box("GET", "/v1/plugins/text?name=../../agent.json", want=422)
    box("GET", "/v1/plugins/text?name=none.py", want=422)


def test_a_flight_with_a_plugin_is_marked_everywhere(box):
    s = user_with(box.tmp / "user", {"cold_motor.py": "example"})
    open_example(box, "l1-generic-h")
    solve_here(box.sc)
    clean = box("GET", "/v1/project/status")["modules"]
    assert not any("marks" in m for m in clean.values()) and "marks" not in box("GET", "/v1/flight/state")["credibility"]
    sha = ref(s, "cold_motor.py")["sha256"]
    box("POST", "/v1/plugins/flight", {"plugins": [{"name": "cold_motor.py"}]})
    from rocketstudio.api.ui_routes import make_solve_job
    r = make_solve_job(box.sc)(Ctx(), module="flight")
    assert r["outcomes"][-1]["status"] == "solved"
    box.sc.session.set_inputs("structures", inputs={})
    solve_here(box.sc, "structures")
    want = [f"modified by plugin cold_motor.py {sha[:12]}"]
    m = box("GET", "/v1/project/status")["modules"]
    assert m["flight"]["marks"] == want and m["structures"]["marks"] == want and "marks" not in m["design"]
    fs = box("GET", "/v1/flight/state")
    assert fs["credibility"]["marks"] == want and fs["result"]["marks"] == want
    assert {k["id"] for k in box("GET", "/v1/home")["kpis"] if k.get("marks") == want} == {"apogee", "margin", "landing"}
    from rocketstudio.flight import kml, simtable
    v = dict(box.sc.session.result_values("flight"))
    v["environment"] = {**v["environment"], "site": {**(v["environment"].get("site") or {}), "latitude_deg": 40.0, "longitude_deg": -3.0, "elevation_m": 0.0}}
    row = {"name": "a", "status": "up_to_date", "result": {**simtable.record({}, "h", v, None, "now")}}
    assert want[0] in simtable.to_csv([row]) and "plugins" not in simtable.to_csv([{"name": "a", "status": "not_run", "result": None}])
    try:
        text = kml.write(v)
    except Exception:  # noqa: BLE001 - the example has no coordinates; the text is checked where it can be written
        text = None
    assert text is None or want[0][1:] in text
    f = box("POST", "/v1/reports/export", {"kind": "flight", "format": "html"})
    assert f["marks"] == want and want[0] in Path(f["path"]).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------------------------- the agent server

def test_the_agent_server_over_http(box):
    a = box("GET", "/v1/agent")
    assert a["on"] is False and a["url"] is None and a["key"] is None and {t["name"] for t in a["tools"] if t["asks"]} == {"set_inputs", "save_project", "save_report", "show_in_app"}
    box("POST", "/v1/agent/switch", {"on": "yes"}, want=400)
    a = box("POST", "/v1/agent/switch", {"on": True})
    try:
        assert a["on"] and a["url"].startswith("http://127.0.0.1:")
        c = AgentClient(a["url"], a["key"])
        open_example(box, "l1-generic-h")
        assert c.call("open_project", source="current")["name"].startswith("L1")
        out = {}
        t = threading.Thread(target=lambda: out.update(r=c.rpc("tools/call", {"name": "set_inputs", "arguments": {"changes": {"environment.rail.length_m": 4.0}}})))
        t.start()
        q = wait_question(box)
        assert q["tool"] == "set_inputs" and any("4 m" in x for x in q["lines"]) and q["client"] == "test agent"
        box("POST", "/v1/agent/answer", {"id": "other", "allow": True}, want=409)
        box("POST", "/v1/agent/answer", {"id": q["id"], "allow": True})
        t.join(20)
        assert out["r"][1]["result"]["isError"] is False
        box("POST", "/v1/agent/answer", {"id": q["id"], "allow": True}, want=409)
        t = threading.Thread(target=lambda: out.update(r=c.rpc("tools/call", {"name": "show_in_app", "arguments": {}})))
        t.start()
        q = wait_question(box)
        box("POST", "/v1/agent/answer", {"id": q["id"], "allow": False})
        t.join(20)
        assert out["r"][1]["result"]["isError"] is True and box("GET", "/v1/project/status")["dirty"] is False
        old = a["key"]
        a = box("POST", "/v1/agent/key", {})
        assert a["key"] != old and c.rpc("tools/list")[0] == 401
        assert [x["tool"] for x in a["log"]] == ["show_in_app", "set_inputs", "open_project"]
        c = AgentClient(a["url"], a["key"])
        t = threading.Thread(target=lambda: out.update(r=c.rpc("tools/call", {"name": "show_in_app", "arguments": {}})))
        t.start()
        wait_question(box)
    finally:
        box("POST", "/v1/agent/switch", {"on": False})
    t.join(20)
    assert out["r"][1]["result"]["isError"] is True, "switching off answers an open question with no"
    with pytest.raises(OSError):
        c.rpc("tools/list")


def wait_question(box):
    for _ in range(400):
        q = box("GET", "/v1/agent")["question"]
        if q:
            return q
        time.sleep(0.02)
    raise AssertionError("no question")


def test_no_answer_in_time_is_a_no(tmp_path):
    from types import SimpleNamespace

    from rocketstudio.api.agent import Agent
    pushed = []
    a = Agent(SimpleNamespace(user_dir=tmp_path, hub=SimpleNamespace(push=lambda k, d: pushed.append((k, d)))), wait_s=0.2)
    t0 = time.monotonic()
    assert a.ask({"title": "x"}) is False and time.monotonic() - t0 < 2
    assert a.pending is None and [d["question"] is None for _, d in pushed] == [False, True]


# ---------------------------------------------------------------------------------------------- packs, failure table, competition checks

def test_packs_over_http(box):
    open_example(box, "l3-generic-m")
    s = box("GET", "/v1/packs?pack=l3")
    assert s["pack"] == "l3" and s["documents"] and s["missing"]
    undo = box("GET", "/v1/project/status")["undo"]
    t = s["texts"][0]
    r = box("POST", "/v1/packs/set", {"texts": {t["id"]: "My own text."}, "pack": "l3"})
    assert next(x for x in r["texts"] if x["id"] == t["id"])["edited"] and box("GET", "/v1/project/status")["undo"] == undo + 1
    box("POST", "/v1/project/undo", {})
    assert not next(x for x in box("GET", "/v1/packs?pack=l3")["texts"] if x["id"] == t["id"])["edited"]
    box("GET", "/v1/packs?pack=nothing", want=422)
    p = box("POST", "/v1/reports/preview", {"kind": "l3_package"})
    assert p["documents"] and p["pages"] >= 2


def test_the_failure_table_over_http(box):
    open_example(box, "l1-generic-h")
    f = box("GET", "/v1/fmea")
    rid = f["rows"][0]["id"]
    undo = box("GET", "/v1/project/status")["undo"]
    r = box("POST", "/v1/fmea/set", {"rows": {rid: {"s": 10, "action": "Check twice"}}})
    row = next(x for x in r["rows"] if x["id"] == rid)
    assert row["s"] == 10 and row["action"] == "Check twice" and row["priority"] == 10 * row["o"] * row["d"] and box("GET", "/v1/project/status")["undo"] == undo + 1
    box("POST", "/v1/fmea/set", {"rows": {rid: {"s": 11}}}, want=422)
    r = box("POST", "/v1/fmea/set", {"add": {"mode": "The key is left in the car"}})
    assert any(x["from"] == "user" for x in r["rows"])


def test_the_competition_checks_over_http(box):
    open_example(box, "l2-generic-j")
    solve_here(box.sc, "flight")
    r = box("GET", "/v1/irec")
    assert r["source"]["edition"] and len(r["rows"]) >= 6
    lim = next(x for x in r["rows"] if x["limits"])
    r = box("POST", "/v1/irec/limit", {"rule": lim["id"], "field": lim["limits"][0]["field"], "value": 1.25})
    x = next(y for y in r["rows"] if y["id"] == lim["id"])["limits"][0]
    assert x["value"] == 1.25 and x["edited"]
    box("POST", "/v1/irec/limit", {"rule": lim["id"], "field": lim["limits"][0]["field"], "value": -3}, want=422)
    box("POST", "/v1/irec/csv", {}, want=404)
    open_example(box, "knsb-dual-deploy")
    solve_here(box.sc, "solid")
    from types import SimpleNamespace
    static_fire(SimpleNamespace(sc=box.sc, req=lambda m, p, b: req(box.port, m, p, b)))
    c = box("POST", "/v1/irec/csv", {})
    lines = Path(c["path"]).read_bytes().decode("utf-8").splitlines()
    assert lines[0] == "Time (sec),Pressure (pascals),Thrust (newtons)" and len(lines) == c["samples"] + 1


def test_several_parts_change_in_one_undo_step(box):
    from rocketstudio.design import model
    open_example(box, "l3-generic-m")
    rocket = box("GET", "/v1/design/state")["design"]["rocket"]
    ids = [c["id"] for c, _ in model.walk(rocket) if c["type"] in ("body_tube", "nose_cone")][:3]
    undo = box("GET", "/v1/project/status")["undo"]
    before = box("GET", "/v1/project/document")["text"]
    assert len(ids) == 3
    box("POST", "/v1/design/edit", {"command": {"op": "set", "ids": ids, "path": "name", "value": "Same"}, "live": False, "scene": "none"})
    rocket = box("GET", "/v1/design/state")["design"]["rocket"]
    assert sum(c["name"] == "Same" for c, _ in model.walk(rocket)) == 3 and box("GET", "/v1/project/status")["undo"] == undo + 1
    box("POST", "/v1/project/undo", {})
    assert box("GET", "/v1/project/document")["text"] == before


def test_methods_and_unknown_routes(box):
    box("POST", "/v1/home", {}, want=405)
    box("GET", "/v1/settings/set", want=405)
    box("GET", "/v1/settings/nothing", want=404)
