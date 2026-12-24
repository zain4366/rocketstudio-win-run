"""T16 sidecar routes (UI_SPEC 5.13 UX-MC1, UX-MC2, UX-MC3; UX-C19; MC-01, MC-02, MC-03, MC-05, MC-08; FLT-17, FLT-18): the
Monte Carlo state and table, a run as a job on the warm pool (the flight solved first), live progress, the runs table, the
launch field (stales nothing), cancel keeping the finished runs and resume, and the Flight page's +-1 sigma and 3-sigma line."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("rocketpy")

from t6_helpers import req, start, stop  # noqa: E402


class FlightDown:
    """Both engines failed to start: the flight solves in the sidecar process; the Monte Carlo pool is its own workers."""

    def status(self):
        return {"thermo": {"state": "error"}, "flight": {"state": "error", "error": {"code": "WARMUP_FAILED", "message": "test"}}}

    def request(self, name, op, args, timeout=None, on_progress=None):
        raise AssertionError("an engine in the error state must not be asked")

    def interrupt(self, name):
        pass


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, eng = start(tmp_path, engines=FlightDown())
    req(httpd.server_port, "POST", "/v1/project/new", {"name": "t16"})
    yield httpd.server_port, sc
    stop(httpd)


def _rocket(port):
    st, s = req(port, "POST", "/v1/design/new", {"kind": "starter"})
    st, s = req(port, "POST", "/v1/design/motor", {"mount_id": s["mounts"][0]["id"], "key": "generic:generic-h"})
    assert st == 200
    st, e = req(port, "POST", "/v1/flight/environment", {"inputs": {"wind": {"levels": [{"height_agl_m": 0, "speed_m_s": 4, "from_deg": 270},
                                                                                       {"height_agl_m": 500, "speed_m_s": 8, "from_deg": 250}]}}})
    assert st == 200


def _wait(port, jid, ms=600000):
    end = time.time() + ms / 1000
    while time.time() < end:
        st, job = req(port, "GET", f"/v1/jobs/{jid}")
        if job["state"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_empty_states(up):
    port, _ = up
    st, s = req(port, "GET", "/v1/mc/state")
    assert st == 200 and s["has_design"] is False and s["fix"] and s["result"] is None
    assert [r["id"] for r in s["resolved"]["parameters"]][:2] == ["wind_speed", "wind_direction"] and s["presets"]["quick"] == 100
    st, e = req(port, "POST", "/v1/mc/run", {})
    assert st == 409 and e["code"] == "NO_ROCKET"


def test_run_live_runs_field_cards_ceiling(up):
    port, sc = up
    _rocket(port)
    st, s = req(port, "POST", "/v1/mc/inputs", {"inputs": {"runs": 12, "workers": 2}})
    assert st == 200 and s["resolved"]["runs"] == 12
    st, s = req(port, "POST", "/v1/mc/inputs", {"inputs": {"runs": 5}})
    assert st == 422
    st, j = req(port, "POST", "/v1/mc/run", {})
    assert st == 202 and j["kind"] == "mc.run" and "flight" in j["created"]
    seen = 0
    while True:
        st, lv = req(port, "GET", f"/v1/mc/live?since={seen}")
        seen = lv.get("next", seen)
        st, job = req(port, "GET", f"/v1/jobs/{j['job_id']}")
        if job["state"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.2)
    assert job["state"] == "done", job
    st, s = req(port, "GET", "/v1/mc/state")
    r = s["result"]
    assert s["status"] == "solved" and r["complete"] and r["runs_ok"] == 12 and len(r["points"]) == 12 and "runs" not in r
    assert r["nominal"]["track"] and len(r["nominal"]["failure"]) >= 1                   # FLT-17 on the landing map
    assert s["resolved"]["parameters"][0]["nominal"] and s["pool"]["workers"] == 2
    st, t = req(port, "POST", "/v1/mc/runs", {"offset": 2, "limit": 5})
    assert st == 200 and t["n"] == 12 and [x["index"] for x in t["rows"]] == [2, 3, 4, 5, 6] and t["rows"][0]["apogee_agl_m"] > 0
    # the field: drawn, checked when read, stales nothing
    mx, my = r["landing"]["mean"]
    big = [[mx - 3000, my - 3000], [mx + 3000, my - 3000], [mx + 3000, my + 3000], [mx - 3000, my + 3000]]
    st, s = req(port, "POST", "/v1/mc/field", {"boundary": big})
    assert st == 200 and s["field"]["check"]["verdict"] == "pass" and s["status"] == "solved"
    st, s = req(port, "POST", "/v1/mc/field", {"boundary": [[mx, my], [mx + 1, my], [mx + 1, my + 1], [mx, my + 1]], "ellipse": "1sigma"})
    assert s["field"]["check"]["verdict"] == "warn" and s["field"]["ellipse"] == "1sigma" and s["status"] == "solved"
    st, e = req(port, "POST", "/v1/mc/field", {"boundary": [[0, 0], [1, 1], [1, 0], [0, 1]]})
    assert st == 422 and e["code"] == "BAD_FIELD"
    # UX-C19 and FLT-18 on the Flight page
    st, f = req(port, "GET", "/v1/flight/state")
    mc = f["mc"]
    assert mc["fresh"] and abs(mc["cards"]["apogee"]["sigma"] - r["stats"]["apogee_agl_m"]["sd"]) == 0.0 and len(mc["cards"]["apogee"]["samples"]) == 12
    a3 = r["stats"]["apogee_agl_m"]["mean"] + 3 * r["stats"]["apogee_agl_m"]["sd"]
    assert f["ceiling"]["mc_3sigma_m"] == a3 or f["ceiling"]["mc_3sigma_m"] is None
    env = req(port, "GET", "/v1/project/module/environment")[1]["inputs"]
    env["site"] = {**(env.get("site") or {}), "ceiling_agl_m": (f["result"]["summary"]["apogee_agl_m"] + a3) / 2}
    req(port, "POST", "/v1/flight/environment", {"inputs": env})
    st, f = req(port, "GET", "/v1/flight/state")
    assert f["ceiling"]["mc_3sigma_m"] == a3 and f["ceiling"]["mc_verdict"] == "warn" and f["ceiling"]["verdict"] == "warn" and f["status"] == "solved"
    # a flight input change: the Monte Carlo is stale, the sigmas are hidden and the 3-sigma line reads n/a
    req(port, "POST", "/v1/flight/inputs", {"inputs": {"sensors": {"noise_sd_Pa": 20.0}}})
    st, f = req(port, "GET", "/v1/flight/state")
    assert f["mc"]["fresh"] is False and f["mc"]["cards"] == {} and f["ceiling"]["mc_3sigma"].startswith("n/a")
    st, s = req(port, "GET", "/v1/mc/state")
    assert s["status"] == "stale" and s["why_stale"]


def test_cancel_keeps_runs_and_resume(up):
    port, sc = up
    _rocket(port)
    req(port, "POST", "/v1/mc/inputs", {"inputs": {"runs": 40, "workers": 2}})
    st, j = req(port, "POST", "/v1/mc/run", {})
    while True:
        st, lv = req(port, "GET", "/v1/mc/live?since=0")
        if lv.get("done", 0) >= 4:
            break
        time.sleep(0.1)
    st, c = req(port, "DELETE", f"/v1/jobs/{j['job_id']}")
    job = _wait(port, j["job_id"])
    assert job["state"] == "cancelled"
    st, s = req(port, "GET", "/v1/mc/state")
    r = s["result"]
    assert r is not None and r["cancelled"] and not r["complete"] and 4 <= r["runs_done"] < 40
    kept = r["runs_done"]
    st, j2 = req(port, "POST", "/v1/mc/run", {"resume": True})
    job = _wait(port, j2["job_id"])
    assert job["state"] == "done", job
    st, s = req(port, "GET", "/v1/mc/state")
    assert s["result"]["complete"] and s["result"]["runs_done"] == 40 and s["result"]["timing"]["reused_runs"] == kept
