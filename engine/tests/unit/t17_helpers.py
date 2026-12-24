"""Shared helpers for the T17 tests and tools/run_T17.py (engine stage): an in-process sidecar whose flight and recovery solves
run in the sidecar process, a starter rocket with a motor, a site, a rail and a wind table, and solving what the reports quote."""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path


class _NoEngines:
    """Engines answer as down: the flight and recovery solves run in the sidecar process (the jobs' fallback, as in T15's tests)."""

    def status(self):
        return {"thermo": {"state": "error"}, "flight": {"state": "error", "error": {"code": "T17", "message": "in-process"}}}

    def request(self, *a, **k):
        raise RuntimeError("no engine in the T17 engine stage")

    def interrupt(self, name):
        pass


class Box:
    def __init__(self, tmp: Path | None = None):
        from t6_helpers import start
        self.tmp = Path(tmp) if tmp else Path(tempfile.mkdtemp(prefix="t17_"))
        os.environ["ROCKETSTUDIO_USER_DATA"] = str(self.tmp / "user")
        self.httpd, self.sc, _ = start(self.tmp, engines=_NoEngines())
        self.port = self.httpd.server_port

    def req(self, method, path, body=None):
        from t6_helpers import req
        return req(self.port, method, path, body)

    def job(self, path, body=None, timeout=900.0):
        st, j = self.req("POST", path, body or {})
        if st not in (200, 202) or "job_id" not in (j or {}):
            return {"state": "failed", "why": j}
        t0 = time.time()
        while time.time() - t0 < timeout:
            st, s = self.req("GET", f"/v1/jobs/{j['job_id']}")
            if s.get("state") in ("done", "failed", "cancelled"):
                return s
            time.sleep(0.1)
        return {"state": "timeout"}

    def stop(self):
        from t6_helpers import stop
        stop(self.httpd)


def starter(box: Box, name: str, chute: bool = True, site: bool = True):
    box.req("POST", "/v1/project/new", {"name": name})
    st, s = box.req("POST", "/v1/design/new", {"kind": "starter"})
    box.req("POST", "/v1/design/motor", {"mount_id": s["mounts"][0]["id"], "key": "generic:generic-h"})
    if not chute:
        d = box.sc.session.inputs_of("design")

        def strip(c):
            c["children"] = [strip(x) for x in c.get("children", []) if x.get("type") not in ("parachute", "streamer")]
            return c
        d["rocket"] = strip(d["rocket"])
        box.sc.session.set_inputs("design", inputs=d)
    env = {"rail": {"length_m": 2.0, "inclination_deg": 87.0, "heading_deg": 0.0},
           "wind": {"levels": [{"height_agl_m": 0, "speed_m_s": 3, "from_deg": 270}, {"height_agl_m": 500, "speed_m_s": 8, "from_deg": 250}]}}
    if chute:
        # the parachute opens at apogee (the generic motor's ejection charge is plugged: at "ejection" it would stay closed)
        d = box.sc.session.inputs_of("design")
        ids = []

        def find(c):
            if c.get("type") == "parachute":
                ids.append(c["id"])
            for x in c.get("children", []):
                find(x)
        find(d["rocket"])
        for i in ids:
            box.req("POST", "/v1/recovery/deploy", {"id": i, "event": "apogee", "altitude_m": 0, "delay_s": 0})
    if site:
        env["site"] = {"elevation_m": 300, "latitude_deg": 40.0, "longitude_deg": -105.0}
    box.req("POST", "/v1/flight/environment", {"inputs": env})


def solve_all(box: Box, solid: bool = True) -> dict:
    out = {"flight": box.job("/v1/flight/solve").get("state"), "recovery": box.job("/v1/recovery/solve").get("state")}
    if solid:
        from rocketstudio.solid import view
        box.req("POST", "/v1/project/inputs", {"module": "solid", "inputs": view.defaults()["inputs"]})
        out["solid"] = box.job("/v1/project/solve", {"module": "solid"}).get("state")
    return out


def fins_of(box: Box) -> dict:
    d = box.sc.session.inputs_of("design")
    found = []

    def walk(c):
        if c.get("type") == "trapezoid_fins":
            found.append(c)
        for x in c.get("children", []):
            walk(x)
    walk(d["rocket"])
    return found[0]
