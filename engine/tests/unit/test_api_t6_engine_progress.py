"""T6 additions to the engine worker protocol: progress messages during a request and interrupt()
(the hard stop behind a job's Cancel). Uses the built-in "echo" engine, so it runs without CEA."""

import os
import sys
import threading
import time
from pathlib import Path

import pytest

from rocketstudio.api import paths
from rocketstudio.api.engines import EngineError, EngineProcess

ENGINE_DIR = Path(__file__).resolve().parents[2]
PROJECTS = ENGINE_DIR / "tests" / "data" / "projects"


@pytest.fixture()
def echo():
    env = dict(os.environ, PYTHONPATH=str(ENGINE_DIR))
    e = EngineProcess("echo", paths.worker_argv("echo"), env=env, ready_timeout=60.0)
    e.start()
    assert e.wait_ready(60.0), e.status()
    yield e
    e.stop()


def test_progress_messages_reach_the_callback_in_order(echo):
    got = []
    res = echo.request("progress", {"n": 4}, on_progress=got.append)
    assert res == {"done": True}
    assert [m["fraction"] for m in got] == [0.25, 0.5, 0.75, 1.0]
    assert [m["message"] for m in got] == ["step 1", "step 2", "step 3", "step 4"]
    assert echo.request("echo", {"k": 1}) == {"k": 1}          # protocol still in step


def test_interrupt_stops_the_request_and_restarts_without_counting(echo):
    out = {}

    def run():
        try:
            echo.request("sleep", {"s": 30})
        except EngineError as exc:
            out["err"] = exc.code

    th = threading.Thread(target=run)
    th.start()
    time.sleep(0.5)
    t0 = time.monotonic()
    echo.interrupt()
    th.join(10)
    assert out.get("err") == "ENGINE_CRASHED"
    assert time.monotonic() - t0 < 5
    assert echo.wait_ready(60)
    assert echo.status()["restarts"] == 0
    assert echo.request("echo", {"after": True}) == {"after": True}


NO_OPT = ("import runpy, sys; from dataclasses import replace; from rocketstudio.core.modules import Registry; r = Registry.default(); "
          "r._specs['opt'] = replace(r.get('opt'), solver=None); sys.argv = ['rocketstudio.api', '--worker', 'echo']; "
          "runpy.run_module('rocketstudio.api', run_name='__main__')")


def test_pipeline_solve_op_runs_the_t5_pipeline():
    """A module without a solver comes back with the pipeline's own error (same as the CLI).
    T13: design and aero have solvers now, so p4's placeholder design (T5 shape) is replaced by a real rocket.
    T14: recovery has a solver too (and p4's T5 placeholder recovery inputs fail its input model; so would the T5
    placeholder solid motor that flight's motor source pulls in), so recovery and the motor source are taken out: the
    module without a solver on the way is flight itself (T15). T15: flight has a solver now; flight is taken out too and the
    module without a solver is Monte Carlo (T16). T16: Monte Carlo has a solver now; the module without one is structures
    (T22), which depends on flight only (taken out above). T22: structures has a solver now; the module without one is
    Optimise (T30). T30: every module has a solver now, so this worker starts with Optimise's taken away. Intent unchanged."""
    import json as _json
    from rocketstudio.design.edit import starter
    doc = _json.loads((PROJECTS / "p4_pipeline_stale.rocketstudio").read_text(encoding="utf-8"))
    doc["modules"]["design"]["inputs"] = starter()
    del doc["modules"]["recovery"]
    del doc["modules"]["flight"]
    doc["modules"]["opt"] = {"inputs": {}}
    text = _json.dumps(doc)
    e = EngineProcess("echo", [sys.executable, "-c", NO_OPT], env=dict(os.environ, PYTHONPATH=str(ENGINE_DIR)), ready_timeout=60.0)
    e.start()
    try:
        assert e.wait_ready(60.0), e.status()
        with pytest.raises(EngineError) as ei:
            e.request("pipeline_solve", {"document": text, "module": "opt", "store": None})
    finally:
        e.stop()
    assert ei.value.code == "NO_SOLVER"
