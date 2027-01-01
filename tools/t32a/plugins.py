"""T32a P1 to P4: a Monte Carlo whose flight has plugins."""

from __future__ import annotations

import copy
import random
import re
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

from t32a.common import unchanged

FILES = ("engine/rocketstudio/plugins/*.py", "engine/rocketstudio/mc/*.py", "engine/rocketstudio/api/worker.py", "engine/rocketstudio/api/t16.py", "engine/rocketstudio/flight/module.py",
         "engine/rocketstudio/flight/project_adapter.py", "data/plugins/*.py")
RUNS = 12
COMPARED = ("apogee_agl_m", "apogee_t_s", "max_speed_m_s", "max_mach", "rail_exit_speed_m_s", "landing_x_m", "landing_y_m", "impact_speed_m_s", "flight_time_s", "min_stability_margin_cal")

GUSTY = '''"""Random numbers of every kind, a file in every run, and something left behind in the module."""
import random
import numpy as np
PARAMS = {}
LEFT = []
def drag(mach, cd, motor_on, api):
    k = api.memory.setdefault("k", random.uniform(0.9, 1.1))
    return cd * k * (1.0 + 0.5 * len(LEFT))
def wind(height_m, east, north, api):
    return east + np.random.normal(0.0, 0.5), north
def thrust(t, force, api):
    LEFT.append(t) if not LEFT and t > 1e9 else None
    (api.output / "a.txt").write_text("x")
    return force
def results(flight, api):
    (api.output / "called.txt").write_text("x")
'''
SOMETIMES = '''"""In one run of the twelve: {what}."""
import random
PARAMS = {{}}
X = random.random()
def drag(mach, cd, motor_on, api):
    if X < {below!r}:
        {code}
    return cd
'''


def _store(tmp: Path, files: dict, **kw):
    from t25_helpers import user_with
    return user_with(tmp, files, **kw)


def _with(case: dict, rows: list) -> dict:
    return {**case, "flight_inputs": {**copy.deepcopy(case["flight_inputs"]), "plugins": rows}}


def _solved(up: dict, case: dict, runs: dict) -> dict:
    """The Monte Carlo's own result from runs that are there already."""
    from rocketstudio.mc import module as M
    fv = {**up["flight"], "flown_inputs": case["flight_inputs"]}
    ctx = SimpleNamespace(mc_runner=lambda c, todo, on_result, cancel: [on_result(runs[i]) for i in todo] and {}, mc_cancel=threading.Event(), cancelled=False, progress=lambda *_: None)
    return M.solve(M.McInputs(runs=RUNS), {**up, "flight": fv}, {}, ctx).values


def _fly(store, case: dict, n: int, runs=range(RUNS)) -> dict:
    from rocketstudio.plugins.process import Pool
    from t16_helpers import Collect
    got = Collect()
    with Pool(SimpleNamespace(user_dir=store.root, engines=None), case["flight_inputs"]["plugins"], n, store.root / "logs") as p:
        p.run(case, store.root / "cases", list(runs), got, threading.Event())
    return got.runs


def _threshold() -> tuple[int, float]:
    """The run whose first random number is the smallest, and a number between it and the next one."""
    from rocketstudio.mc.sampling import sensor_seed
    first = sorted((random.Random(sensor_seed(42, i)).random(), i) for i in range(RUNS))
    return first[0][1], (first[0][0] + first[1][0]) / 2


def measure() -> dict:
    from rocketstudio.mc import module as M
    from rocketstudio.mc import runner
    from rocketstudio.plugins import PluginError, mark, marks_of, process
    from t16_helpers import mc_project, serial, solve_up
    from t25_helpers import fly, project_with, ref
    out: dict = {"refused": {}}
    up = solve_up(mc_project({"runs": RUNS}))
    plain = M.build_case(up, M.McInputs(runs=RUNS))
    still = copy.deepcopy(plain)
    for r in still["rows"]:
        r["on"] = False
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        tmp = Path(d)
        # without scatter: the flight itself
        s = _store(tmp / "a", {"cold_motor.py": "example", "sea_breeze.py": "example"})
        rows = [ref(s, "cold_motor.py"), ref(s, "sea_breeze.py")]
        flight, err, _ = fly(s, project_with(rows))
        assert err is None, err
        one = _fly(s, _with(still, rows), 1, [0])[0]
        out["zero_scatter"] = [{"what": k, "mc": (one["out"] or {}).get(k), "flight": flight["summary"].get(k)} for k in COMPARED]
        out["differs_from_without"] = one["out"]["apogee_agl_m"] != serial(still, [0])[0]["out"]["apogee_agl_m"]
        # the same bits with one and three workers, and again, for a plugin with random numbers
        s = _store(tmp / "b", {"gusty.py": GUSTY})
        case = _with(plain, [ref(s, "gusty.py")])
        runs = {"1": _fly(s, case, 1), "3": _fly(s, case, 3), "again": _fly(s, case, 3, list(range(RUNS))[::-1])}
        out["digests"] = {k: runner.digest(v) for k, v in runs.items()}
        out["runs"], out["ok"] = len(runs["1"]), sum(r["ok"] for r in runs["1"].values())
        out["random_plugin_repeats"] = len(set(out["digests"].values())) == 1 and len({r["out"]["apogee_agl_m"] for r in runs["1"].values()}) == RUNS
        out["files_thrown_away"] = [p.name for p in s.root.rglob("*.txt")] == [] and not list(Path(tempfile.gettempdir()).glob("plugins-*/*/run-*"))
        values, said = _solved(up, case, runs["1"]), mark(case["flight_inputs"]["plugins"][0])
        out["marked"] = marks_of(values) == [said] and said in values["warnings"] and values["runs_ok"] == RUNS
        # who says no
        for why, kw in (("off", {"enabled": False}), ("not trusted", {"trust": False}), ("changed", {})):
            s = _store(tmp / why.replace(" ", ""), {"gusty.py": GUSTY}, **kw)
            rows = [ref(s, "gusty.py")]
            if why == "changed":
                (s.folder / "gusty.py").write_text(GUSTY + "\n")
            try:
                process.config_of(SimpleNamespace(user_dir=s.root), rows)
                out["refused"][why] = None
            except PluginError as exc:
                out["refused"][why] = exc.code
        # one that hangs, one that reaches out: in one run each, which is named, and the others go on
        which, below = _threshold()
        go_on, out["others_said"] = [], {}
        for key, what, code, says in (("hang_named", "hangs", "while True: pass", "took more than"), ("network_named", "connects", "import socket; socket.create_connection(('127.0.0.1', 9))", "connect")):
            s = _store(tmp / key, {"sometimes.py": SOMETIMES.format(what=what, below=below, code=code)}, limit_s=1.0)
            got = _fly(s, _with(plain, [ref(s, "sometimes.py")]), 3)
            e = got[which]["error"] or ""
            out[key] = not got[which]["ok"] and "sometimes.py" in e and says in e
            out[key + "_says"] = e
            out["others_said"][key] = {str(i): got[i]["error"] if i in got else "no result" for i in range(RUNS) if i != which and not (i in got and got[i]["ok"])}
            go_on.append(all(i in got and got[i]["ok"] for i in range(RUNS) if i != which) and len(got) == RUNS)
        out["others_go_on"] = all(go_on)
        # the standing workers' code, which a Monte Carlo without plugins flies on
        r = serial(case, [0])[0]
        out["app_workers_never_load"] = not r["ok"] and "process of their own" in r["error"]
    out["unchanged"] = unchanged("plugins", digests())
    return out


def digests() -> dict:
    """Two Monte Carlos without plugins: independent draws, and a Latin hypercube. The parts' ids, which the chutes' draws go by, are random in the helper's rocket: numbered here."""
    from rocketstudio.io import project_file
    from rocketstudio.mc import runner
    from t16_helpers import case_of, mc_project, serial
    out = {}
    for what, mc, n in (("independent draws", {"runs": 10}, 5), ("Latin hypercube", {"runs": 10, "sampling": "lhs"}, 4)):
        text = project_file.dumps(mc_project(mc))
        for k, d in enumerate(dict.fromkeys(re.findall(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", text))):
            text = text.replace(d, f"00000000-0000-4000-8000-{k:012d}")
        out[what] = runner.digest(serial(case_of(project_file.loads(text)), range(n)))
    return out
