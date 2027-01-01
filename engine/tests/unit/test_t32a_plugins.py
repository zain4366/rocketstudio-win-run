"""T32a (FLT-16, MC-02; ADR-037 decisions 15 to 17): plugins in the Monte Carlo. tools/t32a/plugins.py measures the repeatability on twelve runs; here are the rules one by one."""

from __future__ import annotations

import copy
import random
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("rocketpy")

from t16_helpers import Collect, mc_project, solve_up  # noqa: E402
from t25_helpers import ref, user_with  # noqa: E402

from rocketstudio.mc import module as M  # noqa: E402
from rocketstudio.mc import runner  # noqa: E402
from rocketstudio.plugins import PluginError, flying_run, host, process  # noqa: E402
from rocketstudio.plugins.guard import GUARD  # noqa: E402

DRAW = '''"""A random drag."""
import random
import numpy as np
PARAMS = {"spread": 0.1}
SEEN = []
def drag(mach, cd, motor_on, api):
    SEEN.append(mach)
    api.log(f"{len(SEEN)}")
    return cd * api.memory.setdefault("k", 1 + api.params["spread"] * (random.random() + np.random.random()))
'''


@pytest.fixture(scope="module")
def up():
    return solve_up(mc_project({"runs": 10}))


def rows_of(store, **params):
    from rocketstudio.flight.module import PluginRef
    return [PluginRef.model_validate(ref(store, "draw.py", **params))]


def case_with(up, rows):
    f = {**up["flight"], "flown_inputs": {**up["flight"]["flown_inputs"], "plugins": rows}}
    return M.build_case({**up, "flight": f}, M.McInputs(runs=10)), f


def test_the_case_names_the_plugin_and_its_values(tmp_path, up):
    s = user_with(tmp_path, {"draw.py": DRAW})
    a, _ = case_with(up, [ref(s, "draw.py")])
    b, _ = case_with(up, [ref(s, "draw.py", spread=0.2)])
    c, _ = case_with(up, [{**ref(s, "draw.py"), "sha256": "0" * 64}])
    plain = M.build_case(up, M.McInputs(runs=10))
    assert len({runner.case_key(x) for x in (a, b, c, plain)}) == 4


def test_a_process_that_may_not_run_plugins_says_so(tmp_path, up):
    s = user_with(tmp_path, {"draw.py": DRAW})
    _, f = case_with(up, [ref(s, "draw.py")])
    with pytest.raises(PluginError) as e:
        M.solve(M.McInputs(runs=10), {**up, "flight": f}, {}, None)
    assert e.value.code == "PLUGINS_NOT_HERE"


@pytest.fixture
def allowed(tmp_path, monkeypatch):
    """This process may run the plugins of a user's folder, and is left without the guard's hook afterwards."""
    s = user_with(tmp_path, {"draw.py": DRAW})
    monkeypatch.setattr(GUARD, "armed", True)                        # the hook cannot be taken out of a process again, so the tests do not add it
    monkeypatch.setattr(host, "_PERMIT", {**s.config(), "marker": str(tmp_path), "on_timeout": lambda *a: None})
    return s


def test_every_run_starts_afresh_from_its_own_seed(tmp_path, allowed):
    def run(seed):
        with flying_run(rows_of(allowed), seed) as h:
            h.new_flight()
            k = h.drag([(0.1, 1.0)], False)[0][1]
            assert h.plugins[0].log == ["1"] and h.plugins[0].module.SEEN == [0.1]
            return k
    random.seed(5)
    np.random.seed(5)
    outside = random.random(), np.random.random()
    random.seed(5)
    np.random.seed(5)
    a = [run(1), run(2), run(1)]
    assert a[0] == a[2] != a[1]
    assert (random.random(), np.random.random()) == outside          # a notebook's own random numbers go on as if nothing had been flown


def test_what_a_run_writes_is_thrown_away(tmp_path, allowed):
    with flying_run(rows_of(allowed), 1) as h:
        out = h.plugins[0].output
        (out / "a.txt").write_text("x")
        assert out.is_dir() and tmp_path in out.parents and allowed.config()["output"] not in str(out)
    assert not out.exists() and not list(tmp_path.glob("run-*"))


def test_a_flight_without_plugins_is_left_alone():
    random.seed(7)
    a = random.getstate()
    with flying_run([], 3) as h:
        assert h is None and random.getstate() == a


def test_a_worker_that_a_plugin_brought_down_comes_back(tmp_path, up):
    """The plugin leaves Python in two of four runs: both say so by name, and the worker flies the other two."""
    text = '"""Leaves."""\nimport os, random\nPARAMS = {}\nX = random.random()\ndef drag(mach, cd, motor_on, api):\n    if X < %r:\n        os._exit(3)\n    return cd\n'
    from rocketstudio.mc.sampling import sensor_seed
    x = {i: random.Random(sensor_seed(42, i)).random() for i in range(4)}
    below = sorted(x.values())[2]
    s = user_with(tmp_path, {"leaves.py": text % below})
    case, _ = case_with(up, [ref(s, "leaves.py")])
    got = Collect()
    with process.Pool(SimpleNamespace(user_dir=s.root, engines=None), copy.deepcopy(case["flight_inputs"]["plugins"]), 1, tmp_path / "logs") as p:
        st = p.run(case, tmp_path / "cases", [0, 1, 2, 3], got)
    assert st["lost"] == [] and st["restarts"] == 2
    for i in range(4):
        assert got.runs[i]["ok"] == (x[i] >= below)
        assert x[i] >= below or got.runs[i]["error"].startswith("plugin leaves.py ended the process in drag")


SLOW_TO_END = '''
import json, sys, time
from pathlib import Path
from rocketstudio.api.engines import PROTO
from rocketstudio.plugins.guard import EXIT, MARKER
say = lambda d: print(PROTO + json.dumps(d), flush=True)
say({"type": "ready", "info": {}})
for line in sys.stdin:
    r = json.loads(line[len(PROTO):])
    if r["args"]["index"] == 0:
        (Path(r["args"]["plugins"]["marker"]) / MARKER).write_text(json.dumps({"plugin": "slow.py", "hook": "drag", "since": time.time() - 2.0, "limit_s": 1.0}))
        say({"id": r["id"], "ok": False, "error": {"code": "PLUGIN_TIMEOUT", "message": "plugin slow.py took more than 1 s in one call of drag; the flight was stopped"}})
        time.sleep(0.5)
        sys.exit(EXIT)
    say({"id": r["id"], "ok": True, "result": {"index": r["args"]["index"], "ok": True}})
'''


def test_the_run_after_a_hang_is_not_given_to_the_worker_that_is_ending(tmp_path):
    """The worker says that a plugin ran over its time and then ends. What is asked in between went to a process that was about to end, and was blamed on the plugin."""
    import sys

    from rocketstudio.api import paths
    from rocketstudio.api.engines import EngineError, EngineProcess
    w = process._Armed(EngineProcess("slow", [sys.executable, "-c", SLOW_TO_END], env=paths.worker_env(), max_restarts=1000), {}, str(tmp_path))
    w.process.start()
    try:
        for again in range(2):
            with pytest.raises(EngineError) as e:
                w.request("mc_run", {"index": 0}, timeout=30.0)
            assert e.value.code == "PLUGIN_TIMEOUT", again
            assert w.request("mc_run", {"index": 1}, timeout=30.0) == {"index": 1, "ok": True}
    finally:
        w.process.stop()
