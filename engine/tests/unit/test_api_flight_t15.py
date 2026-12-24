"""T15 sidecar routes (UI_SPEC 5.12 UX-F1..F4, F8; 5.22 UX-MP1; FLT-09, 10, 11, 15, 17, 18; SET-04): the flight state with the
summary cards, warnings and ceiling evaluated against the project's limits, the series and expressions of the plot builder,
the custom atmosphere CSV, the flight inputs (one undo step), the launch-site default for new projects."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("rocketpy")

from t6_helpers import req, start, stop  # noqa: E402

CSV = "altitude_asl_m,pressure_Pa,temperature_K,wind_speed_m_s,wind_from_deg\n0,101325,288.15,3,270\n2000,79495,275.15,8,260\n6000,47181,249.15,15,255\n"


class FlightDown:
    """Both engines failed to start: the flight solves in the sidecar process (the job's fallback)."""

    def __init__(self):
        self.calls = []

    def status(self):
        return {"thermo": {"state": "error"}, "flight": {"state": "error", "error": {"code": "WARMUP_FAILED", "message": "test"}}}

    def request(self, name, op, args, timeout=None, on_progress=None):
        raise AssertionError("an engine in the error state must not be asked")

    def interrupt(self, name):
        self.calls.append(name)


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, eng = start(tmp_path, engines=FlightDown())
    req(httpd.server_port, "POST", "/v1/project/new", {"name": "t15"})
    yield httpd.server_port, sc
    stop(httpd)


def _rocket(port):
    st, s = req(port, "POST", "/v1/design/new", {"kind": "starter"})
    st, s = req(port, "POST", "/v1/design/motor", {"mount_id": s["mounts"][0]["id"], "key": "generic:generic-h"})
    assert st == 200


def _solve(port):
    st, j = req(port, "POST", "/v1/flight/solve", {})
    assert st == 202, j
    for _ in range(1200):
        st, job = req(port, "GET", f"/v1/jobs/{j['job_id']}")
        if job["state"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("solve did not finish")


def test_empty_states_say_what_to_do(up):
    port, _ = up
    st, s = req(port, "GET", "/v1/flight/state")
    assert st == 200 and s["has_design"] is False and s["fix"]
    _rocket(port)
    st, s = req(port, "GET", "/v1/flight/state")
    assert s["has_design"] and s["has_motor"] and s["status"] in ("unsolved", "absent") and s["result"] is None


def test_solve_state_series_expression(up):
    port, _ = up
    _rocket(port)
    st, _ = req(port, "POST", "/v1/flight/inputs", {"inputs": {"failure": {"modes": ["no_parachute"]}}})
    assert st == 200
    job = _solve(port)
    assert job["state"] == "done", job
    st, s = req(port, "GET", "/v1/flight/state")
    assert s["status"] == "solved" and s["result"]["summary"]["apogee_agl_m"] > 0
    assert "series" not in s["result"] and len(s["result"]["trajectory"]["t"]) > 10
    assert {c["id"] for c in s["cards"]} >= {"stability", "rail_exit", "max_mach", "altitude_ceiling"}
    assert s["ceiling"]["mc_3sigma"].startswith("n/a") and s["result"]["ground"]["ring_step_m"] > 0
    assert any(m["type"] == "event" for m in s["markers"])
    assert s["result"]["failure"]["modes"][0]["6dof"]["impact_m"]
    st, ser = req(port, "POST", "/v1/flight/series", {"vars": ["altitude", "speed"], "expressions": ["speed**2", "speed +"]})
    assert st == 200 and len(ser["vars"]["altitude"]) == len(ser["t"]) and ser["units"]["speed"] == "m/s"
    good, bad = ser["expressions"]
    assert good["ok"] and good["unit"] == "m2/s2" and abs(good["values"][5] - ser["vars"]["speed"][5] ** 2) < 1e-9
    assert bad["ok"] is False and isinstance(bad["position"], int)
    st, e = req(port, "POST", "/v1/flight/series", {"vars": ["nope"]})
    assert st == 422
    st, c = req(port, "POST", "/v1/flight/expression", {"expr": "mass * acceleration"})
    assert c == {"ok": True, "unit": "N"}


def test_limit_moves_ceiling_without_stale(up):
    port, _ = up
    _rocket(port)
    req(port, "POST", "/v1/flight/inputs", {"inputs": {"failure": {"enabled": False}}})
    _solve(port)
    st, s = req(port, "GET", "/v1/flight/state")
    ap = s["result"]["summary"]["apogee_agl_m"]
    st, _ = req(port, "POST", "/v1/safety/limits", {"patch": {"altitude_ceiling": {"max_m": ap - 10.0}}})
    st, s2 = req(port, "GET", "/v1/flight/state")
    assert s2["status"] == "solved" and s2["ceiling"]["verdict"] == "warn" and any(w["kind"] == "ceiling" for w in s2["warnings"])
    st, _ = req(port, "POST", "/v1/safety/limits", {"patch": {"altitude_ceiling": {"max_m": ap + 10.0}}})
    st, s3 = req(port, "GET", "/v1/flight/state")
    assert s3["ceiling"]["verdict"] == "pass"


def test_motor_change_marks_flight_stale_and_undo(up):
    port, _ = up
    _rocket(port)
    req(port, "POST", "/v1/flight/inputs", {"inputs": {"failure": {"enabled": False}}})
    _solve(port)
    st, s = req(port, "GET", "/v1/project/module/motor_library")
    ml = s["inputs"]
    ml["configurations"][0]["stages"][0]["mounts"][0]["ejection_delay"] = 9.0
    st, _ = req(port, "POST", "/v1/project/inputs", {"module": "motor_library", "inputs": ml})
    st, s = req(port, "GET", "/v1/flight/state")
    assert s["status"] == "stale" and any("motor_library" in w for w in s["why_stale"])
    req(port, "POST", "/v1/project/undo", {})
    st, s = req(port, "GET", "/v1/flight/state")
    assert s["status"] == "solved"


def test_atmosphere_csv_and_inputs_undo(up):
    port, sc = up
    _rocket(port)
    st, r = req(port, "POST", "/v1/flight/atmosphere", {"text": CSV, "name": "day.csv"})
    assert st == 200 and r["rows"] == 3 and r["wind_levels"] == 3 and r["applied"] is False
    st, r = req(port, "POST", "/v1/flight/atmosphere", {"text": CSV, "name": "day.csv", "apply": True})
    assert r["applied"] and sc.session.inputs_of("environment")["atmosphere"]["model"] == "custom"
    st, r = req(port, "POST", "/v1/flight/atmosphere", {"text": "x,y\n1,2\n"})
    assert st == 422 and r["code"] == "BAD_CSV"
    st, s = req(port, "POST", "/v1/flight/inputs", {"inputs": {"engine": "3dof"}})
    assert s["inputs"] == {"engine": "3dof"} and s["inputs_resolved"]["engine"] == "3dof"
    req(port, "POST", "/v1/project/undo", {})
    assert sc.session.inputs_of("flight") is None
    st, r = req(port, "POST", "/v1/flight/inputs", {"inputs": {"engine": "4dof"}})
    assert st == 422


def test_site_default_set04_new_project(up):
    port, sc = up
    st, r = req(port, "POST", "/v1/flight/site_default", {"default": {"elevation_m": 1400.0, "rail_length_m": 5.2, "inclination_deg": 85.0}})
    assert st == 200 and r["default"]["elevation_m"] == 1400.0
    st, r = req(port, "PUT", "/v1/prefs", {"launch_site": {"inclination_deg": 5.0}})
    assert st != 200
    _rocket(port)
    req(port, "POST", "/v1/flight/inputs", {"inputs": {"failure": {"enabled": False}}})
    _solve(port)
    env = sc.session.inputs_of("environment")
    assert env == {"site": {"elevation_m": 1400.0}, "rail": {"length_m": 5.2, "inclination_deg": 85.0}}
