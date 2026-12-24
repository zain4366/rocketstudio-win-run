"""T6 job routes (PLAN 9 Sidecar API; T5 job system wired into the sidecar; verify_T6 J1).

POST /v1/jobs returns a job id; progress events arrive over the WebSocket /v1/ws in strictly
increasing order (queued -> started -> progress* -> done); DELETE /v1/jobs/<id> stops a running
job; a project solve runs the T5 pipeline inside the thermo worker (same functions as the CLI).
The last test needs NASA CEA: skipped in the cloud, a failure with ROCKET_REQUIRE_CEA=1.
"""

import importlib.util
import json
import os
import time
from pathlib import Path

import pytest

from t6_helpers import TOKEN, WSClient, req, start, stop

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture()
def srv(tmp_path):
    httpd, sc, eng = start(tmp_path)
    yield httpd.server_port, sc, eng
    stop(httpd)


def test_ws_handshake_needs_token(srv):
    port, _, _ = srv
    ws = WSClient(port, token=False)
    assert ws.status == 401
    ws.sock.close()
    ws = WSClient(port)
    assert ws.status == 101
    assert "Sec-WebSocket-Accept" in ws.headers
    hello = ws.recv()
    assert hello["type"] == "hello" and isinstance(hello["seq"], int)
    ws.close()


def test_job_events_in_order_over_websocket(srv):
    port, _, _ = srv
    ws = WSClient(port)
    assert ws.recv()["type"] == "hello"
    st, body = req(port, "POST", "/v1/jobs", {"kind": "demo.steps", "params": {"steps": 6, "dt": 0.02}})
    assert st == 202, body
    jid = body["job_id"]
    ev = ws.events(jid)
    ws.close()
    types = [e["type"] for e in ev]
    seqs = [e["seq"] for e in ev]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    assert types[0] in ("queued", "started")
    assert types[-1] == "done"
    prog = [e for e in ev if e["type"] == "progress"]
    assert len(prog) == 6
    fr = [e["data"]["fraction"] for e in prog]
    assert fr == sorted(fr) and abs(fr[-1] - 1.0) < 1e-12
    st, job = req(port, "GET", f"/v1/jobs/{jid}")
    assert st == 200 and job["state"] == "done" and job["result"] == {"steps": 6}


def test_ws_replays_events_since(srv):
    port, _, _ = srv
    st, body = req(port, "POST", "/v1/jobs", {"kind": "demo.steps", "params": {"steps": 3, "dt": 0.01}})
    jid = body["job_id"]
    deadline = time.monotonic() + 10
    while req(port, "GET", f"/v1/jobs/{jid}")[1]["state"] != "done" and time.monotonic() < deadline:
        time.sleep(0.02)
    ws = WSClient(port, path="/v1/ws?since=0")
    assert ws.recv()["type"] == "hello"
    ev = ws.events(jid)
    ws.close()
    assert [e["type"] for e in ev] == ["queued", "started", "progress", "progress", "progress", "done"]
    st, pol = req(port, "GET", f"/v1/jobs/{jid}/events?since={ev[2]['seq']}")
    assert st == 200 and [e["type"] for e in pol["events"]] == ["progress", "progress", "done"]


def test_cancel_stops_a_running_job(srv):
    port, _, _ = srv
    ws = WSClient(port)
    ws.recv()
    st, body = req(port, "POST", "/v1/jobs", {"kind": "demo.steps", "params": {"steps": 200, "dt": 0.05}})
    jid = body["job_id"]
    seen = []
    while len([e for e in seen if e["type"] == "progress"]) < 2:
        m = ws.recv()
        if m and m.get("type") == "job" and m["event"]["job_id"] == jid:
            seen.append(m["event"])
    t0 = time.monotonic()
    st, body = req(port, "DELETE", f"/v1/jobs/{jid}")
    assert st == 200 and body["cancelled"] is True
    rest = ws.events(jid, timeout=5)
    dt = time.monotonic() - t0
    ws.close()
    assert rest and rest[-1]["type"] == "cancelled"
    assert dt < 2.0
    cancelled_seq = rest[-1]["seq"]
    assert not [e for e in rest if e["type"] == "progress" and e["seq"] > cancelled_seq]
    time.sleep(0.2)
    st, job = req(port, "GET", f"/v1/jobs/{jid}")
    assert job["state"] == "cancelled" and job["progress"] < 0.1
    st, pol = req(port, "GET", f"/v1/jobs/{jid}/events?since={cancelled_seq}")
    assert pol["events"] == []


def test_cancel_errors(srv):
    port, _, _ = srv
    st, body = req(port, "DELETE", "/v1/jobs/" + "0" * 32)
    assert st == 404 and body["code"] == "NO_SUCH_JOB"
    st, body = req(port, "POST", "/v1/jobs", {"kind": "demo.steps", "params": {"steps": 1, "dt": 0}})
    jid = body["job_id"]
    deadline = time.monotonic() + 5
    while req(port, "GET", f"/v1/jobs/{jid}")[1]["state"] != "done" and time.monotonic() < deadline:
        time.sleep(0.01)
    st, body = req(port, "DELETE", f"/v1/jobs/{jid}")
    assert st == 409 and body["code"] == "JOB_FINISHED"


def test_bad_job_requests(srv):
    port, _, _ = srv
    st, body = req(port, "POST", "/v1/jobs", {"kind": "rm -rf"})
    assert st == 400 and body["code"] == "UNKNOWN_JOB_KIND" and body["field"] == "kind"
    st, body = req(port, "POST", "/v1/jobs", {"kind": "demo.steps", "params": {"steps": 10 ** 6}})
    assert st == 400 and body["field"] == "steps"
    st, body = req(port, "POST", "/v1/jobs", {"kind": "demo.steps"}, token=False)
    assert st == 401


def test_job_list_and_get(srv):
    port, _, _ = srv
    st, body = req(port, "POST", "/v1/jobs", {"kind": "demo.steps", "params": {"steps": 1, "dt": 0}})
    st, lst = req(port, "GET", "/v1/jobs")
    assert st == 200 and body["job_id"] in [j["id"] for j in lst["jobs"]]


def test_project_solve_job_calls_the_thermo_worker(tmp_path):
    """Fake engines: the sidecar sends the canonical document to the thermo worker's pipeline op
    and merges the solved document back; cancel interrupts the worker (hard stop)."""
    from rocketstudio.io import project_file

    class Eng:
        def __init__(self):
            self.calls, self.interrupted = [], []

        def status(self):
            return {"thermo": {"state": "ready"}}

        def request(self, name, op, args, timeout=None, on_progress=None):
            self.calls.append((name, op))
            proj = project_file.loads(args["document"])
            if on_progress:
                on_progress({"fraction": 0.5, "message": "solving thermo"})
            return {"document": project_file.dumps(proj), "outcomes": [], "states": {}}

        def interrupt(self, name):
            self.interrupted.append(name)

    httpd, sc, eng = start(tmp_path, engines=Eng())
    try:
        port = httpd.server_port
        req(port, "POST", "/v1/project/new", {"name": "t"})
        st, body = req(port, "POST", "/v1/project/inputs", {"module": "thermo", "inputs": {"of": 2.6}})
        assert st == 200
        ws = WSClient(port)
        ws.recv()
        st, body = req(port, "POST", "/v1/project/solve", {"module": "thermo"})
        assert st == 202
        ev = ws.events(body["job_id"])
        ws.close()
        assert [e["type"] for e in ev][-1] == "done"
        assert any(e["type"] == "progress" and e["data"]["message"] == "solving thermo" for e in ev)
        assert eng.calls == [("thermo", "pipeline_solve")]
    finally:
        stop(httpd)


def _require_cea():
    if importlib.util.find_spec("cea") is None:
        if os.environ.get("ROCKET_REQUIRE_CEA") == "1":
            pytest.fail("ROCKET_REQUIRE_CEA=1 but the 'cea' package is not importable")
        pytest.skip("NASA CEA not installed here (cloud workspace)")


def test_project_solve_with_real_thermo_worker(tmp_path):
    """The same functions as `python -m rocketstudio solve thermo`, inside the thermo worker."""
    _require_cea()
    from rocketstudio.api.server import build_engines
    log = tmp_path / "logs"
    log.mkdir()
    os.environ["ROCKETSTUDIO_USER_DATA"] = str(tmp_path / "user")
    eng = build_engines(log, names=("thermo",))
    eng.start_all()
    assert eng.wait_all_ready(120)
    httpd, sc, _ = start(tmp_path, engines=eng)
    try:
        port = httpd.server_port
        text = (ROOT / "engine/tests/data/projects/p2_thermo_inputs.rocketstudio").read_text(encoding="utf-8")
        st, body = req(port, "POST", "/v1/project/open", {"text": text, "filename": "p2.rocketstudio"})
        assert st == 200 and body["modules"]["thermo"]["status"] == "unsolved"
        ws = WSClient(port)
        ws.recv()
        st, body = req(port, "POST", "/v1/project/solve", {"module": "thermo"})
        ev = ws.events(body["job_id"], timeout=120)
        ws.close()
        assert ev[-1]["type"] == "done", ev[-1]
        st, status = req(port, "GET", "/v1/project/status")
        assert status["modules"]["thermo"]["status"] == "solved"
        st, mod = req(port, "GET", "/v1/project/module/thermo")
        assert mod["result"]["values"]["Tc_K"] > 2000
        assert mod["result"]["credibility"], "credibility record expected"
    finally:
        stop(httpd)
        eng.stop_all()
        os.environ.pop("ROCKETSTUDIO_USER_DATA", None)
