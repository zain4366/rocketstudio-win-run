"""T14 sidecar routes (UI_SPEC 5.11 UX-SR3, SR4; 5.18 Settings > Safety checks, SET-09): the recovery state with the
safety checks evaluated against the project's limits, the environment and recovery inputs, the parachute sizing calculator,
deployment events per configuration, the limits read, changed (one undo step, written only when set) and reset, and the
Rocket Designer's live numbers following the stability limit."""

from __future__ import annotations

import time

import pytest

from t6_helpers import req, start, stop
from t7_helpers import DownEngines


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, eng = start(tmp_path, engines=DownEngines())
    req(httpd.server_port, "POST", "/v1/project/new", {"name": "t14"})
    yield httpd.server_port, sc, tmp_path
    stop(httpd)


def _rocket_with_motor(port):
    st, s = req(port, "POST", "/v1/design/new", {"kind": "starter"})
    st, s = req(port, "POST", "/v1/design/motor", {"mount_id": s["mounts"][0]["id"], "key": "generic:generic-h"})
    assert st == 200
    return s


def _solve(port):
    st, j = req(port, "POST", "/v1/recovery/solve", {})
    assert st == 202, j
    for _ in range(600):
        st, job = req(port, "GET", f"/v1/jobs/{j['job_id']}")
        if job["state"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("solve did not finish")


def test_state_without_rocket_says_what_to_do(up):
    port, _, _ = up
    st, s = req(port, "GET", "/v1/recovery/state")
    assert st == 200 and s["has_design"] is False and s["fix"]
    assert s["checks"] and all(c["verdict"] in ("na", "off") for c in s["checks"])


def test_solve_state_and_checks(up):
    port, _, _ = up
    _rocket_with_motor(port)
    st, s = req(port, "GET", "/v1/recovery/state")
    assert st == 200 and s["has_design"] and s["status"] in ("unsolved", "absent")
    job = _solve(port)
    assert job["state"] == "done", job
    st, s = req(port, "GET", "/v1/recovery/state")
    assert s["status"] == "solved" and s["result"]["ascent"]["apogee_m"] > 0
    ids = {c["id"] for c in s["checks"]}
    assert {"stability", "rail_exit", "thrust_weight", "landing_ke", "main_descent"} <= ids
    assert all(c["guidance"].startswith("guidance") for c in s["checks"])
    assert s["result"]["joints"][0]["charge"]["label"] == "estimate — ground-test it"


def test_limits_change_verdict_without_a_solve_and_undo(up):
    port, sc, _ = up
    _rocket_with_motor(port)
    _solve(port)
    st, s = req(port, "GET", "/v1/recovery/state")
    rail = next(c for c in s["checks"] if c["id"] == "rail_exit")
    v = rail["value"]
    st, lim = req(port, "POST", "/v1/safety/limits", {"patch": {"rail_exit": {"min_m_s": v + 1.0}}})
    assert st == 200 and lim["stored"] == {"rail_exit": {"min_m_s": v + 1.0}}
    st, s2 = req(port, "GET", "/v1/recovery/state")
    assert next(c for c in s2["checks"] if c["id"] == "rail_exit")["verdict"] == "warn"
    assert s2["status"] == "solved"                                  # a limit is not an input: nothing went Stale
    st, _ = req(port, "POST", "/v1/project/undo", {})
    st, lim = req(port, "GET", "/v1/safety/limits")
    assert lim["stored"] is None
    st, lim = req(port, "POST", "/v1/safety/limits", {"patch": {"rail_exit": {"min_m_s": -5}}})
    assert st == 422 and lim["field"]
    st, lim = req(port, "POST", "/v1/safety/limits", {"patch": {"landing_ke": {"max_J": 75.0}}})
    st, lim = req(port, "POST", "/v1/safety/limits", {"reset": True})
    assert st == 200 and lim["stored"] is None
    doc = req(port, "GET", "/v1/project/document")[1]["text"]
    assert '"safety"' not in doc


def test_designer_live_follows_the_stability_limit(up):
    port, _, _ = up
    _rocket_with_motor(port)
    st, L = req(port, "POST", "/v1/design/live", {"nocache": True})
    m = L["margin_cal"]
    assert L["guide"]["min_cal"] == 1.0
    req(port, "POST", "/v1/safety/limits", {"patch": {"stability": {"min_cal": round(m + 0.5, 3), "max_cal": round(m + 2.0, 3)}}})
    st, L2 = req(port, "POST", "/v1/design/live", {})
    assert L2["guide"]["min_cal"] == round(m + 0.5, 3) and L2["stability_status"] == "amber"


def test_environment_recovery_inputs_and_sizing(up):
    port, _, _ = up
    _rocket_with_motor(port)
    st, s = req(port, "POST", "/v1/recovery/environment", {"inputs": {"wind": {"levels": [{"height_agl_m": 0, "speed_m_s": 4, "from_deg": 270}]}}})
    assert st == 200 and s["environment"]["wind"]["levels"][0]["speed_m_s"] == 4
    st, e = req(port, "POST", "/v1/recovery/environment", {"inputs": {"rail": {"length_m": -1}}})
    assert st == 422 and e["field"]
    st, z = req(port, "POST", "/v1/recovery/size", {"mass_kg": 0.0623, "rate_m_s": 3.0, "cd": 0.75, "altitude_m": 0.0})
    assert st == 200 and z["diameter_m"] > 0.4 and z["verdict"] in ("pass", "warn")
    st, z = req(port, "POST", "/v1/recovery/size", {"mass_kg": -1, "rate_m_s": 3.0, "cd": 0.75})
    assert st == 422


def test_deploy_per_configuration(up):
    port, _, _ = up
    s = _rocket_with_motor(port)
    st, r = req(port, "GET", "/v1/recovery/state")
    dev = r["devices"][0]
    st, r = req(port, "POST", "/v1/recovery/deploy", {"id": dev["id"], "event": "altitude", "altitude_m": 210.0, "delay_s": 0.0,
                                                      "configuration": r["configuration"]})
    assert st == 200
    d = next(x for x in r["devices"] if x["id"] == dev["id"])
    assert (d["event"], d["altitude_m"]) == ("altitude", 210.0) and d["per_configuration"] is True
    st, e = req(port, "POST", "/v1/recovery/deploy", {"id": dev["id"], "event": "warp"})
    assert st == 422
    assert s
