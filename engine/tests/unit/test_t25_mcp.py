"""T25: the agent server (API-04). The protocol by itself, the door of the listener, what an agent may do and must ask for, and that no
answer holds a propellant's make-up (PRP-07)."""

from __future__ import annotations

import base64
import json
import socket
import threading

import pytest
from t25_helpers import AgentClient

from rocketstudio.mcp import filter as F
from rocketstudio.mcp.protocol import LEGACY, MODERN, Protocol
from rocketstudio.mcp.server import HOST, AgentServer, Keys
from rocketstudio.mcp.tools import MAX_PROJECTS, TOOLS, WRITES, Alone, Toolbox

M = "io.modelcontextprotocol/"


class Fake:
    """Tools that only count."""

    def __init__(self):
        self.ran = []

    def list(self):
        return [{"name": "look", "description": "", "inputSchema": {"type": "object"}}]

    def call(self, name, args, client=""):
        if name != "look":
            raise KeyError(name)
        self.ran.append((args, client))
        return {"content": [{"type": "text", "text": "ok"}], "structuredContent": {"ok": 1}, "isError": False}


def proto():
    f = Fake()
    return Protocol(f, "x", "X", "1", "how to use it"), f


def modern(method, params=None, rid=1, **headers):
    p = {**(params or {}), "_meta": {M + "protocolVersion": MODERN, M + "clientInfo": {"name": "agent", "version": "1"}, M + "clientCapabilities": {}}}
    h = {"MCP-Protocol-Version": MODERN, "Mcp-Method": method, **({"Mcp-Name": p["name"]} if "name" in p else {}), **headers}
    return {k: v for k, v in h.items() if v is not None}, json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": p}).encode()


# ---------------------------------------------------------------------------------------------- the messages

def test_discover_says_what_the_server_is():
    p, _ = proto()
    s, b = p.handle(*modern("server/discover"))
    r = b["result"]
    assert s == 200 and r["supportedVersions"][0] == MODERN and set(LEGACY) < set(r["supportedVersions"])
    assert r["resultType"] == "complete" and r["capabilities"] == {"tools": {}} and r["_meta"][M + "serverInfo"]["name"] == "x" and r["instructions"] and r["ttlMs"] >= 0 and r["cacheScope"] == "private"


def test_a_call_in_the_current_way():
    p, f = proto()
    s, b = p.handle(*modern("tools/list"))
    assert s == 200 and b["result"]["resultType"] == "complete" and b["result"]["tools"][0]["name"] == "look" and {"ttlMs", "cacheScope"} <= set(b["result"])
    s, b = p.handle(*modern("tools/call", {"name": "look", "arguments": {"a": 1}}, rid="abc"))
    assert s == 200 and b["id"] == "abc" and b["result"]["structuredContent"] == {"ok": 1} and b["result"]["resultType"] == "complete"
    assert f.ran == [({"a": 1}, "agent")]


@pytest.mark.parametrize("version", LEGACY)
def test_a_session_in_the_older_way(version):
    p, f = proto()

    def send(method, params=None, rid=1, **h):
        m = {"jsonrpc": "2.0", "method": method, "params": params or {}, **({"id": rid} if rid is not None else {})}
        return p.handle(h, json.dumps(m).encode())
    s, b = send("initialize", {"protocolVersion": version, "capabilities": {}, "clientInfo": {"name": "old", "version": "1"}})
    assert s == 200 and b["result"]["protocolVersion"] == version and b["result"]["serverInfo"]["title"] == "X" and "resultType" not in b["result"]
    h = {"MCP-Protocol-Version": version}
    assert send("notifications/initialized", rid=None, **h) == (202, None)
    assert send("ping", **h)[1]["result"] == {}
    assert send("tools/list", **h)[1]["result"] == {"tools": f.list()}
    assert send("tools/call", {"name": "look"}, **h)[1]["result"]["isError"] is False and len(f.ran) == 1


def test_initialize_with_an_unknown_version_offers_ours():
    p, _ = proto()
    s, b = p.handle({}, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-01-01"}}).encode())
    assert s == 200 and b["result"]["protocolVersion"] == LEGACY[0]


@pytest.mark.parametrize("change, code", [({"Mcp-Method": "tools/list"}, -32020), ({"Mcp-Method": None}, -32020), ({"Mcp-Name": "other"}, -32020), ({"Mcp-Name": None}, -32020), ({"MCP-Protocol-Version": "2025-11-25"}, -32020),
                                          ({"MCP-Protocol-Version": None}, -32020), ({"Mcp-Name": "=?base64?%%?="}, -32020)])
def test_headers_must_agree_with_the_message(change, code):
    p, f = proto()
    s, b = p.handle(*modern("tools/call", {"name": "look"}, rid=7, **change))
    assert (s, b["error"]["code"], b["id"]) == (400, code, 7) and f.ran == []


def test_a_name_in_base64_is_read():
    p, f = proto()
    s, _ = p.handle(*modern("tools/call", {"name": "look"}, **{"Mcp-Name": "=?base64?" + base64.b64encode(b"look").decode() + "?="}))
    assert s == 200 and len(f.ran) == 1


def test_unknown_versions_are_named_with_ours():
    p, f = proto()
    h, body = modern("tools/call", {"name": "look"})
    m = json.loads(body)
    m["params"]["_meta"][M + "protocolVersion"] = "2031-01-01"
    s, b = p.handle({**h, "MCP-Protocol-Version": "2031-01-01"}, json.dumps(m).encode())
    assert s == 400 and b["error"]["code"] == -32022 and b["error"]["data"]["requested"] == "2031-01-01" and MODERN in b["error"]["data"]["supported"]
    s, b = p.handle({"MCP-Protocol-Version": "1999-01-01"}, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode())
    assert s == 400 and b["error"]["code"] == -32022 and f.ran == []


@pytest.mark.parametrize("body, status, code", [(b"{", 400, -32700), (b"\xff\xfe", 400, -32700), (b"[]", 400, -32600), (b'[{"jsonrpc":"2.0","id":1,"method":"ping"}]', 400, -32600), (b"3", 400, -32600), (b'{"id":1,"method":"ping"}', 400, -32600),
                                                (b'{"jsonrpc":"2.0","id":1}', 400, -32600), (b'{"jsonrpc":"2.0","id":1,"method":"ping","params":[]}', 400, -32600), (b'{"jsonrpc":"2.0","id":true,"method":"ping"}', 400, -32600),
                                                (b'{"jsonrpc":"2.0","id":null,"method":"ping"}', 400, -32600), (b"[" * 200000, 400, -32700)],
                         ids=lambda v: str(v)[:40])
def test_what_is_no_message(body, status, code):
    s, b = proto()[0].handle({}, body)
    assert (s, b["error"]["code"]) == (status, code)


def test_unknown_methods_and_tools():
    p, f = proto()
    assert [(s, b["error"]["code"]) for s, b in (p.handle(*modern("nothing/here")), p.handle({}, b'{"jsonrpc":"2.0","id":1,"method":"nothing/here"}'))] == [(404, -32601), (200, -32601)]
    s, b = p.handle(*modern("tools/call", {"name": "rm"}))
    assert (s, b["error"]["code"]) == (200, -32602)
    s, b = p.handle(*modern("tools/call", {"name": "look", "arguments": [1]}))
    assert (s, b["error"]["code"]) == (200, -32602) and f.ran == []


def test_notifications_and_answers_get_no_answer():
    p, _ = proto()
    assert p.handle({}, b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{}}') == (202, None)
    assert p.handle({}, b'{"jsonrpc":"2.0","id":4,"result":{}}') == (202, None)


def test_a_fault_in_a_tool_does_not_end_the_server():
    p, f = proto()
    f.list = lambda: 1 / 0
    s, b = p.handle(*modern("tools/list"))
    assert s == 200 and b["error"]["code"] == -32603


# ---------------------------------------------------------------------------------------------- the door

@pytest.fixture
def served(tmp_path):
    f = Fake()
    srv = AgentServer(Protocol(f, "x", "X", "1", ""), Keys(tmp_path))
    srv.keys.port = 0
    srv.start()
    yield srv, f, AgentClient(srv.url, srv.keys.key)
    srv.stop()


def test_the_door_opens_to_the_key(served):
    srv, f, c = served
    assert c.call("look", a=2) == {"ok": 1} and f.ran == [({"a": 2}, "test agent")]
    old = AgentClient(srv.url, srv.keys.key, "2025-11-25")
    assert old.call("look") == {"ok": 1}
    assert srv._http.server_address[0] == "127.0.0.1" and HOST == "127.0.0.1"


def test_a_connected_agent_is_shut_out_when_the_server_stops(served):
    import http.client
    srv, f, c = served
    line = http.client.HTTPConnection(c.host, c.port, timeout=10)              # kept open, as an agent's program does
    ask = {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}}
    head = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "Authorization": f"Bearer {c.key}", "MCP-Protocol-Version": "2025-11-25"}
    line.request("POST", c.path, json.dumps(ask), head)
    r = line.getresponse()
    assert r.status == 200 and r.read() and line.sock is not None
    srv.stop()
    line.auto_open = 0
    with pytest.raises((OSError, http.client.HTTPException)):
        line.request("POST", c.path, json.dumps({**ask, "id": 2}), head)
        line.getresponse()
    line.close()
    with pytest.raises(OSError):
        http.client.HTTPConnection(c.host, c.port, timeout=5).connect()


@pytest.mark.parametrize("headers, status", [({"Authorization": None}, 401), ({"Authorization": "Bearer nonsense"}, 401), ({"Authorization": "Bearer "}, 401), ({"Authorization": "Basic x"}, 401), ({"Origin": "https://evil.example"}, 403),
                                             ({"Origin": "null"}, 403), ({"Origin": "http://127.0.0.1:1"}, 403), ({"Host": "evil.example"}, 403), ({"Host": "127.0.0.1"}, 403), ({"Content-Type": "text/plain"}, 415),
                                             ({"Content-Type": None}, 415)])
def test_the_door_stays_shut(served, headers, status):
    _, f, c = served
    s, _ = c.rpc("tools/call", {"name": "look", "arguments": {}}, **headers)
    assert s == status and f.ran == []


def test_only_post_only_one_address_no_endless_message(served):
    srv, f, c = served
    for m in ("GET", "DELETE", "PUT", "OPTIONS"):
        assert c.post(None, method=m)[0] == 405
    c.path = "/other"
    assert c.rpc("tools/list")[0] == 404
    c.path = "/mcp"
    s, _ = c.post(None, {"Content-Length": "9999999999"}, raw=b"x")
    assert s == 413 and f.ran == []


def test_a_page_of_this_address_may(served):
    srv, f, c = served
    assert c.rpc("tools/list", Origin=f"http://127.0.0.1:{srv.port}")[0] == 200


def test_stop_closes_the_port(tmp_path):
    srv = AgentServer(proto()[0], Keys(tmp_path))
    srv.keys.port = 0
    srv.start()
    port = srv.port
    socket.create_connection((HOST, port), 2).close()
    srv.stop()
    with pytest.raises(OSError):
        socket.create_connection((HOST, port), 2)
    assert not srv.running
    srv.stop()                                                                    # twice is fine


def test_a_taken_port_gives_way_to_another(tmp_path):
    with socket.socket() as s:
        s.bind((HOST, 0))
        s.listen()
        k = Keys(tmp_path)
        k.port = s.getsockname()[1]
        srv = AgentServer(proto()[0], k)
        srv.start()
        try:
            assert srv.port != s.getsockname()[1] and Keys(tmp_path).port == srv.port
        finally:
            srv.stop()


def test_the_key_is_kept_and_renewed(tmp_path):
    a = Keys(tmp_path)
    assert len(a.key) >= 40 and Keys(tmp_path).key == a.key
    old = a.key
    assert a.renew() != old and Keys(tmp_path).key == a.key
    assert "on" not in json.loads((tmp_path / "agent.json").read_text())
    (tmp_path / "agent.json").write_text('{"key": "short", "port": "x"}')
    assert len(Keys(tmp_path).key) >= 40
    assert Keys(None).key


# ---------------------------------------------------------------------------------------------- what an agent can do

@pytest.fixture(scope="module")
def motor_text():
    from rocketstudio import examples
    return examples.text_of("l1-generic-h")


@pytest.fixture
def box(tmp_path, motor_text):
    app = Alone(motor_text[1], motor_text[0], tmp_path / "exports", tmp_path / "user")
    asked = []

    def ask(q):
        asked.append(q)
        return box_.allow
    box_ = Toolbox(app, ask)
    box_.allow, box_.asked = False, asked
    return box_


def ok(r):
    assert not r["isError"], r["content"][0]["text"]
    assert json.loads(r["content"][0]["text"]) == json.loads(json.dumps(r["structuredContent"], default=str))
    return r["structuredContent"]


def no(r):
    assert r["isError"]
    return r["content"][0]["text"]


def test_every_tool_is_described():
    for name, t in TOOLS.items():
        s = t["inputSchema"]
        assert t["description"].endswith(".") and t["title"] and s["type"] == "object" and s["additionalProperties"] is False and set(s.get("required", [])) <= set(s["properties"])
        assert callable(getattr(Toolbox, f"t_{name}"))
    assert set(WRITES) == {"set_inputs", "save_project", "save_report", "show_in_app"}


def test_a_session_from_open_to_results(box):
    assert "l1-generic-h" in [x["id"] for x in ok(box.call("list_projects", {}))["examples"]]
    o = ok(box.call("open_project", {"source": "example", "id": "l1-generic-h"}))
    assert o["project"] == "p1" and o["modules"]["flight"]["state"] == "unsolved"
    f = ok(box.call("fly", {}))
    assert f["summary"]["apogee_agl_m"] > 100 and f["safety_checks"] and f["events"]
    st = ok(box.call("project_state", {"project": "p1"}))
    assert st["modules"]["flight"]["state"] == "solved"
    r = ok(box.call("get_results", {"module": "flight", "path": "summary"}))
    assert r["values"]["apogee_agl_m"] == f["summary"]["apogee_agl_m"]
    c = ok(box.call("get_curves", {"module": "flight", "points": 5}))
    assert c["points"] == 5 and all(len(x) == 5 for x in c["columns"].values()) and "t" in c["columns"]
    one = next(k for k in c["all_columns"] if k != "t")
    assert set(ok(box.call("get_curves", {"module": "flight", "columns": [one]}))["columns"]) == {"t", one}
    assert "no column" in no(box.call("get_curves", {"module": "flight", "columns": ["nothing"]}))
    assert box.asked == []


def test_the_open_project_is_never_touched(box, motor_text):
    ok(box.call("open_project", {"source": "current"}))
    box.allow = True
    ok(box.call("set_inputs", {"changes": {"environment.rail.length_m": 3.5}}))
    assert box.app.text == motor_text[1] and box.app.shown == 0


def test_the_study_changes_nothing(box):
    ok(box.call("open_project", {"source": "current"}))
    before = box.projects["p1"].session.document()
    s = ok(box.call("study", {"cases": [{"environment.rail.length_m": 2.0}, {"environment.rail.length_m [ft]": 12.0}], "results": ["flight.summary.apogee_agl_m"]}))
    assert [c["status"] for c in s["cases"]] == ["ok"] * 2 and s["cases"][0]["values"] != s["cases"][1]["values"]
    assert box.projects["p1"].session.document() == before and box.asked == []


def files(box):
    d = box.app.export_dir
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


CALLS = {"set_inputs": {"changes": {"environment.rail.length_m": 3.5, "design.Nose cone.length_m [mm]": 210}}, "save_project": {"name": "mine"}, "save_report": {"kind": "flight", "format": "html"}, "show_in_app": {}}


@pytest.mark.parametrize("tool", WRITES)
def test_a_write_asks_and_no_means_no(box, tool):
    ok(box.call("open_project", {"source": "current"}))
    before, shown = box.projects["p1"].session.document(), box.app.text
    assert "did not allow" in no(box.call(tool, CALLS[tool], "Agent <b>X</b>"))
    assert box.projects["p1"].session.document() == before and box.app.text == shown and files(box) == []
    q = box.asked[0]
    assert len(box.asked) == 1 and q["tool"] == tool and q["title"] and q["client"] == "Agent bX/b"
    if tool == "set_inputs":
        assert any("rail.length_m" in x and " to 3.5 m" in x for x in q["lines"]) and any("0.21 m" in x for x in q["lines"])
    box.allow = True
    r = ok(box.call(tool, CALLS[tool]))
    assert len(box.asked) == 2
    if tool == "set_inputs":
        assert box.projects["p1"].session.document() != before
        assert any(x["value"] == 3.5 for x in ok(box.call("get_inputs", {"contains": "rail.length"}))["inputs"])
    elif tool == "show_in_app":
        assert box.app.shown == 1
    else:
        assert files(box) == [r["saved"].rsplit("/", 1)[-1].rsplit("\\", 1)[-1]] and str(r["saved"]) == q["lines"][-1]


def test_every_write_asks_every_time(box):
    box.allow = True
    ok(box.call("open_project", {"source": "current"}))
    for i in range(3):
        ok(box.call("save_project", {"name": "same"}))
    assert files(box) == ["same (2).rocketstudio", "same (3).rocketstudio", "same.rocketstudio"] and len(box.asked) == 3


@pytest.mark.parametrize("name", ["../../evil", "C:\\Windows\\evil", "/etc/evil", "..", "", "con", "a" * 500, "x\x00y", "a:b"])
def test_a_file_stays_in_the_export_folder(box, name):
    box.allow = True
    ok(box.call("open_project", {"source": "current"}))
    r = ok(box.call("save_project", {"name": name}))
    from pathlib import Path
    p = Path(r["saved"])
    assert p.parent == box.app.export_dir and p.is_file() and p.suffix == ".rocketstudio" and len(p.name) < 120 and ":" not in p.name and p.stem.lower() != "con"


def test_an_unknown_input_is_said_before_anyone_is_asked(box):
    ok(box.call("open_project", {"source": "current"}))
    for bad in ({"environment.rail.nonsense": 1}, {"nothing.at.all": 1}, {"environment.rail.length_m": "long"}, {"environment.rail.length_m": {"a": 1}}, {}):
        no(box.call("set_inputs", {"changes": bad}))
    assert box.asked == []


@pytest.mark.parametrize("name, args, word", [("solve", {}, "'module' is missing"), ("solve", {"module": 3}, "string"), ("solve", {"module": "x", "force": True}, "no argument"), ("open_project", {"source": "web"}, "one of"),
                                              ("open_project", {"source": "example", "id": "zzz"}, "no example"), ("get_curves", {"module": "flight", "points": 9999}, "from 2 to 500"), ("get_curves", {"module": "flight", "points": True}, "integer"),
                                              ("study", {"cases": [{}] * 201}, "at most"), ("study", {"cases": ["x"]}, "object"), ("project_state", {"project": "p9"}, "no copy"), ("get_results", {"module": "nothing"}, "no module"),
                                              ("solve", {"module": "nothing"}, "nothing"), ("get_results", {"module": "flight"}, "not solved"), ("save_report", {"kind": "rm"}, "one of")])
def test_wrong_calls_say_what_is_wrong(box, name, args, word):
    ok(box.call("open_project", {"source": "current"}))
    assert word in no(box.call(name, args))


def test_no_project_open(box):
    assert "open_project" in no(box.call("fly", {}))


def test_only_a_few_copies_are_kept(box):
    for _ in range(MAX_PROJECTS + 2):
        ok(box.call("open_project", {"source": "current"}))
    assert list(box.projects) == [f"p{i}" for i in range(3, MAX_PROJECTS + 3)]


# ---------------------------------------------------------------------------------------------- PRP-07

PLANTED = {"formula": "C6H14O6", "oxidizer_percent": 1, "steps": {"mixing_order": 2, "cure_time_s": 3}, "parts": [{"name": "A", "fraction": 0.6}, {"name": "B", "percent": 40}], "note": "65 % KNO3 and 35 % sorbitol", "input_sources": {"x": 1},
           "propellants": {"fuel": []}, "ok": {"pressure_pa": 4e6, "of": 2.1}, "solid": {"of": 1.8, "burn_time_s": 2.0}}


def test_the_filter_drops_what_makes_a_propellant():
    c = F.clean(PLANTED)
    assert c == {"oxidizer_percent": 1, "steps": {}, "note": F.LEFT_OUT, "ok": {"pressure_pa": 4e6, "of": 2.1}, "solid": {"burn_time_s": 2.0}}
    assert len(F.scan(PLANTED)) >= 6 and F.scan(c) == []


@pytest.mark.parametrize("path, may", [("solid.of", False), ("thermo.propellants.fuel[0].fraction", False), ("thermo.of", True), ("hybrid.of", True), ("solid.grain.length_m", True), ("design.Cast nose.length_m", True), ("flight.time_step_s", True)])
def test_paths_an_agent_may_set(path, may):
    assert F.path_ok(path) is may


@pytest.mark.parametrize("example", ["knsb-dual-deploy", "l3-generic-m"])
def test_no_answer_holds_a_formulation(box, example):
    ok(box.call("open_project", {"source": "example", "id": example}))
    ok(box.call("solve", {"module": "all"}))
    answers = [box.call("project_state", {}), box.call("get_inputs", {}), box.call("fly", {})]
    for m in box.projects["p1"].session.status()["modules"]:
        answers.append(box.call("get_results", {"module": m}))
        answers.append(box.call("get_curves", {"module": m}))
    good = [r for r in answers if not r["isError"]]
    assert len(good) >= 8
    for r in answers:
        text = r["content"][0]["text"].lower()
        assert not any(w in text for w in ("kno3", "potassium nitrate", "sorbitol", "ammonium perchlorate", "htpb")), text[:300]
        assert F.scan(r.get("structuredContent", {})) == []


def test_two_agents_take_turns(box):
    out = []
    ts = [threading.Thread(target=lambda: out.append(box.call("open_project", {"source": "current"}))) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(ok(r)["project"] for r in out) == ["p1", "p2", "p3", "p4"]
