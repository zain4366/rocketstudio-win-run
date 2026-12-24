"""T7: sweeps as jobs (PLAN 9; PRP-03): POST /v1/jobs {kind: thermo.sweep}, progress over the
WebSocket in order, worker processes, cancel within 200 ms with no progress after it. The engine
is the thermo_tables test worker (embedded tables), so this runs without NASA CEA; the laptop run
(tools/run_T7.py engine) repeats the timing with NASA CEA workers."""

import time

import pytest

from rocketstudio.api import t7
from t6_helpers import WSClient, req, start, stop
from t7_helpers import LOX_RP1, DownEngines, pid_alive, table_engines, wait_job

CANCEL_S = 0.200


def spec(**kw):
    s = {"kind": "of", "propellants": LOX_RP1, "eps": 20.0, "of": {"min": 2.0, "max": 3.0, "n": 21},
         "pc_Pa": {"values": [2e6, 7e6, 2e7]}}
    s.update(kw)
    return s


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    em = table_engines(tmp_path, tmp_path / "user")
    httpd, sc, _ = start(tmp_path, engines=em)
    yield httpd.server_port, sc, em
    stop(httpd)
    em.stop_all()


def test_PRP_03_sweep_job_events_in_order_and_result(up):
    port, sc, _ = up
    ws = WSClient(port)
    assert ws.recv()["type"] == "hello"
    st, body = req(port, "POST", "/v1/jobs", {"kind": "thermo.sweep", "params": {"spec": spec()}})
    assert st == 202, body
    ev = ws.events(body["job_id"])
    ws.close()
    types = [e["type"] for e in ev]
    seqs = [e["seq"] for e in ev]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    assert types[0] in ("queued", "started") and types[-1] == "done"
    fr = [e["data"]["fraction"] for e in ev if e["type"] == "progress"]
    assert len(fr) >= 3 and fr == sorted(fr) and fr[-1] == 1.0
    job = wait_job(port, body["job_id"])
    r = job["result"]
    assert r["points"] == 63 and r["failed"] == [] and len(r["optimum"]) == 3
    assert r["sources"][0]["kind"] == "table" and r["sources"][0]["badge"] == "ESTIMATE"
    assert r["run"]["where"] == "engine workers" and r["run"]["workers"] == 1      # small sweep: the thermo engine alone
    # the job gives what the library function gives
    from rocketstudio.propellants import sweep
    direct = sweep.run(spec(), runner=sweep.serial_runner(("table", "screening")))
    assert r["data"] == direct["data"] and r["optimum"] == direct["optimum"]


def test_PRP_03_large_sweep_uses_the_process_pool_and_equals_serial(up):
    port, sc, _ = up
    sc.sweep_pool.max_workers = 3
    big = spec(kind="map", of={"min": 2.0, "max": 3.0, "n": 25}, pc_Pa={"min": 2e6, "max": 2e7, "n": 12, "spacing": "log"},
               options={"test_delay_s": 0.002})
    st, body = req(port, "POST", "/v1/jobs", {"kind": "thermo.sweep", "params": {"spec": big}})
    assert st == 202, body
    job = wait_job(port, body["job_id"], timeout=120)
    assert job["state"] == "done", job
    r = job["result"]
    assert r["points"] == 300 and r["run"]["workers"] >= 2, r["run"]
    from rocketstudio.propellants import sweep
    direct = sweep.run(dict(big, options={}), runner=sweep.serial_runner(("table", "screening")))
    assert r["data"] == direct["data"]
    assert len(sc.sweep_pool.pids()) == 2


def test_J1_cancel_stops_a_running_sweep_within_200_ms(up):
    port, sc, em = up
    sc.sweep_pool.max_workers = 3
    slow = spec(kind="map", of={"min": 2.0, "max": 3.0, "n": 40}, pc_Pa={"min": 2e6, "max": 2e7, "n": 20},
                options={"test_delay_s": 0.02})
    times = []
    for _ in range(3):
        ws = WSClient(port)
        assert ws.recv()["type"] == "hello"
        st, body = req(port, "POST", "/v1/jobs", {"kind": "thermo.sweep", "params": {"spec": slow}})
        jid = body["job_id"]
        got = []
        while sum(1 for e in got if e["type"] == "progress") < 3:        # it is running and reporting
            m = ws.recv()
            if m.get("type") == "job" and m["event"]["job_id"] == jid:
                got.append(m["event"])
        pids = [em.engines["thermo"].pid, *sc.sweep_pool.pids()]
        t0 = time.perf_counter()
        st, res = req(port, "DELETE", f"/v1/jobs/{jid}")
        assert st == 200 and res["cancelled"] is True
        while got[-1]["type"] not in ("cancelled", "done", "failed"):
            m = ws.recv()
            if m.get("type") == "job" and m["event"]["job_id"] == jid:
                got.append(m["event"])
        times.append(time.perf_counter() - t0)
        assert got[-1]["type"] == "cancelled"
        # nothing after the cancelled event, and the processes that were computing are gone
        time.sleep(0.3)
        st, evs = req(port, "GET", f"/v1/jobs/{jid}/events?since={got[-1]['seq']}")
        assert evs["events"] == []
        ws.close()
        end = time.monotonic() + 3.0
        while any(pid_alive(p) for p in pids) and time.monotonic() < end:
            time.sleep(0.02)
        assert not any(pid_alive(p) for p in pids), pids
        assert wait_job(port, jid)["state"] == "cancelled"
        assert em.engines["thermo"].wait_ready(60.0)                 # the thermo engine came back
    assert max(times) <= CANCEL_S, times
    # and the next sweep works
    st, body = req(port, "POST", "/v1/jobs", {"kind": "thermo.sweep", "params": {"spec": spec()}})
    assert wait_job(port, body["job_id"])["state"] == "done"


def test_PRP_06_sweep_in_the_sidecar_when_the_engine_is_down(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, eng = start(tmp_path, engines=DownEngines())
    try:
        port = httpd.server_port
        st, body = req(port, "POST", "/v1/jobs", {"kind": "thermo.sweep", "params": {"spec": spec()}})
        job = wait_job(port, body["job_id"])
        assert job["state"] == "done" and job["result"]["run"]["workers"] == 0
        assert job["result"]["estimate"] is True and eng.calls == []
    finally:
        stop(httpd)


def test_sweep_job_validation(up):
    port, _, _ = up
    st, err = req(port, "POST", "/v1/jobs", {"kind": "thermo.sweep", "params": {"spec": spec(kind="x")}})
    assert st == 400 and err["code"] == "BAD_KIND" and err["field"] == "kind"
    st, err = req(port, "POST", "/v1/jobs", {"kind": "thermo.sweep", "params": {}})
    assert st == 400 and err["field"] == "spec"
    st, err = req(port, "POST", "/v1/jobs", {"kind": "thermo.sweep", "params": {"spec": spec(of={"min": 1, "max": 9, "n": 401},
                                                                                              pc_Pa={"min": 1e6, "max": 9e6, "n": 100}, kind="map")}})
    assert st == 400 and err["code"] == "TOO_MANY_POINTS"


def test_pool_size_follows_the_machine():
    class SC:
        engines = None
    p = t7.SweepPool(SC())
    assert 1 <= p.max_workers <= t7.POOL_MAX_WORKERS and p.acquire(4) == []      # no engine template: no extra workers
