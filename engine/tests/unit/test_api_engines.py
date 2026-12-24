"""Engine worker processes (ADR-002 finding 6, ADR-007): a crash or hang in an engine never takes
the sidecar down; stray stdout from native code never breaks the protocol. Uses the built-in
"echo" test engine, so it runs without CEA or RocketPy."""

import os
import sys
from pathlib import Path

import pytest

from rocketstudio.api import paths
from rocketstudio.api.engines import EngineError, EngineManager, EngineProcess

ENGINE_DIR = Path(__file__).resolve().parents[2]


def make(name="echo", **kw):
    env = dict(os.environ, PYTHONPATH=str(ENGINE_DIR))
    e = EngineProcess(name, paths.worker_argv(name), env=env, ready_timeout=60.0, **kw)
    e.start()
    return e


@pytest.fixture()
def echo():
    e = make()
    assert e.wait_ready(60.0), e.status()
    yield e
    e.stop()


def test_ready_status_has_times_and_info(echo):
    s = echo.status()
    assert s["state"] == "ready"
    assert s["ready_ms"] >= s["spawned_ms"] > 0
    assert s["info"]["engine"] == "echo"
    assert s["pid"] > 0


def test_request_round_trip(echo):
    assert echo.request("echo", {"a": 1, "b": [1.5, "x"]}) == {"a": 1, "b": [1.5, "x"]}


def test_stray_stdout_does_not_break_protocol(echo):
    """Native libraries (CEA is Fortran) may print to stdout; the worker moves fd 1 to stderr."""
    assert echo.request("print", {"text": "CRITICAL: noise from native code"}) == {"printed": True}
    assert echo.request("echo", {"k": 2}) == {"k": 2}


def test_engine_error_keeps_shape(echo):
    with pytest.raises(EngineError) as ei:
        echo.request("fail", {"code": "OF_RANGE", "field": "of"})
    d = ei.value.as_dict()
    assert d["code"] == "OF_RANGE" and d["field"] == "of"
    assert set(d) == {"code", "message", "why", "fix", "field"}
    assert echo.request("echo", {"still": "alive"}) == {"still": "alive"}


def test_crash_is_reported_and_engine_restarts(echo):
    with pytest.raises(EngineError) as ei:
        echo.request("crash", {"exit_code": 3})
    assert ei.value.code == "ENGINE_CRASHED"
    assert echo.wait_ready(60.0)
    assert echo.status()["restarts"] == 1
    assert echo.request("echo", {"after": "restart"}) == {"after": "restart"}


def test_hang_times_out_and_engine_restarts(echo):
    with pytest.raises(EngineError) as ei:
        echo.request("sleep", {"s": 30}, timeout=1.0)
    assert ei.value.code == "ENGINE_TIMEOUT"
    assert echo.wait_ready(60.0)
    assert echo.request("echo", {"x": 1}) == {"x": 1}


def test_unknown_op_is_an_engine_error(echo):
    with pytest.raises(EngineError) as ei:
        echo.request("nope", {})
    assert ei.value.code == "UNKNOWN_OP"


def test_failed_warmup_is_state_error():
    e = make("echo_failwarm")
    assert not e.wait_ready(30.0)
    s = e.status()
    assert s["state"] == "error"
    assert s["error"]["code"] == "WARMUP_FAILED"
    with pytest.raises(EngineError) as ei:
        e.request("echo", {})
    assert ei.value.code == "ENGINE_UNAVAILABLE"
    e.stop()


def test_manager_status_and_routing():
    env = dict(os.environ, PYTHONPATH=str(ENGINE_DIR))
    mgr = EngineManager({"a": EngineProcess("echo", paths.worker_argv("echo"), env=env),
                         "b": EngineProcess("echo", paths.worker_argv("echo"), env=env)})
    mgr.start_all()
    try:
        assert mgr.wait_all_ready(60.0)
        st = mgr.status()
        assert set(st) == {"a", "b"} and all(v["state"] == "ready" for v in st.values())
        assert mgr.request("b", "echo", {"n": 5}) == {"n": 5}
        with pytest.raises(EngineError) as ei:
            mgr.request("zzz", "echo", {})
        assert ei.value.code == "UNKNOWN_ENGINE"
    finally:
        mgr.stop_all()


def test_worker_argv_dev_and_frozen(monkeypatch):
    assert paths.worker_argv("thermo") == [sys.executable, "-m", "rocketstudio.api", "--worker", "thermo"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert paths.worker_argv("thermo") == [sys.executable, "--worker", "thermo"]


def test_frozen_env_points_cea_at_bundle(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    env = {}
    paths.configure_frozen_env(env)
    assert Path(env["ROCKETSTUDIO_CEA_DATA"]) == tmp_path / "cea" / "data"
    assert Path(env["ROCKETSTUDIO_DATA"]) == tmp_path / "data"
    env3 = {"ROCKETSTUDIO_LOG_DIR": str(tmp_path / "app" / "logs"), "MPLCONFIGDIR": "temp-from-rthook"}
    paths.configure_frozen_env(env3)
    assert Path(env3["MPLCONFIGDIR"]) == tmp_path / "app" / "mplconfig"
    env2 = {"ROCKETSTUDIO_CEA_DATA": "keep"}
    paths.configure_frozen_env(env2)
    assert env2["ROCKETSTUDIO_CEA_DATA"] == "keep"


def test_dev_paths_find_repo_ui_and_constants():
    assert (paths.ui_dir() / "index.html").is_file()
    c = paths.constants()
    assert c["PACKAGE_NAME"] == "rocketstudio" and c["APP_NAME"]


class _Pipe:
    """The worker's input, with something that happens just before the first write."""

    def __init__(self, real, first):
        self.real, self.first = real, first

    def write(self, data):
        first, self.first = self.first, None
        if first:
            first()
        return self.real.write(data)

    def __getattr__(self, name):
        return getattr(self.real, name)


def test_a_cancel_between_taking_the_worker_and_writing_to_it(echo):
    """T25: interrupt() closes the pipe, and writing to a closed pipe is a ValueError: the request ends as every cancelled one does."""
    echo._proc.stdin = _Pipe(echo._proc.stdin, echo.interrupt)
    with pytest.raises(EngineError) as ei:
        echo.request("echo", {"k": 1})
    assert ei.value.as_dict()["code"] == "ENGINE_CRASHED"
    assert echo.request("echo", {"still": "alive"}) == {"still": "alive"}


def test_a_worker_stopped_between_ready_and_the_request(echo):
    """T25: a cancelled flight with plugins stops its worker for good."""
    ready = echo.wait_ready

    def then_stopped(timeout=None):
        ok = ready(timeout)
        echo.stop()
        return ok
    echo.wait_ready = then_stopped
    with pytest.raises(EngineError) as ei:
        echo.request("echo", {"k": 1})
    assert ei.value.as_dict()["code"] == "ENGINE_UNAVAILABLE"
