"""Shared helpers for the T7 sidecar tests: engines for the Propellants routes without NASA CEA."""

from __future__ import annotations

import os
import time
from pathlib import Path

from rocketstudio.api import paths
from rocketstudio.api.engines import EngineManager, EngineProcess
from t6_helpers import req

ROOT = Path(__file__).resolve().parents[3]
LOX_RP1 = {"fuel": [{"name": "RP-1", "fraction": 1.0, "T_K": 298.15}], "oxidizer": [{"name": "O2(L)", "fraction": 1.0, "T_K": 90.17}]}
THERMO_INPUTS = {"propellants": LOX_RP1, "of": 2.6, "pc_Pa": 7.0e6, "eps": 20.0, "pe_Pa": None, "model": "shifting",
                 "ambient_p_Pa": 101325.0, "options": {}}


class DownEngines:
    """The thermochemistry engine failed to start (e.g. NASA CEA missing): state "error"."""

    def __init__(self):
        self.calls = []

    def status(self):
        return {"thermo": {"state": "error", "error": {"code": "WARMUP_FAILED", "message": "no CEA"}},
                "flight": {"state": "starting"}}

    def request(self, name, op, args, timeout=None, on_progress=None):
        self.calls.append((name, op))
        raise AssertionError("an engine in the error state must not be asked")

    def interrupt(self, name):
        self.calls.append((name, "interrupt"))


def table_engines(tmp_path, user_dir=None) -> EngineManager:
    """A real engine manager whose "thermo" engine is the thermo_tables test worker (embedded
    tables and screening only), so sweeps run in real worker processes without NASA CEA."""
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    env["PYTHONPATH"] = str(ROOT / "engine") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    if user_dir:
        env["ROCKETSTUDIO_USER_DATA"] = str(user_dir)
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    em = EngineManager({"thermo": EngineProcess("thermo", paths.worker_argv("thermo_tables"), env=env, cwd=logs,
                                                log_path=logs / "engine_thermo.log", ready_timeout=60.0)})
    em.start_all()
    assert em.wait_all_ready(60.0), em.status()
    return em


def wait_job(port, jid, timeout=60.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        st, job = req(port, "GET", f"/v1/jobs/{jid}")
        assert st == 200, job
        if job["state"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {jid} did not finish in {timeout} s")


def pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return bool(ok) and code.value == 259                                 # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    try:                                                                     # a zombie is not alive
        with open(f"/proc/{int(pid)}/stat", encoding="utf-8") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True
