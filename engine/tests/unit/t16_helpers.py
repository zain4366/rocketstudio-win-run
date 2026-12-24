"""Shared helpers for the T16 tests and tools/run_T16.py (engine stage): projects with a Monte Carlo module, the solved values
the Monte Carlo reads, cases, and runs collected by index."""

from __future__ import annotations

import copy
import threading

from t15_helpers import WIND, env_inputs, flight_project, rocket  # noqa: F401  (re-exported for run_T16)

UP = ("design", "motor_library", "aero", "environment", "recovery", "flight")
OFF = {pid: {"on": False} for pid in ("wind_speed", "wind_direction", "thrust_scale", "burn_time", "drag_scale", "structure_mass",
                                      "structure_cg", "rail_inclination", "rail_heading", "fin_cant", "chute_cd", "chute_delay")}


def mc_project(mc: dict | None = None, flight: dict | None = None, **kw):
    """A T15 flight project (dual deployment, wind table) with a Monte Carlo module."""
    from rocketstudio.core.schema import ModuleData
    p = flight_project(flight=flight if flight is not None else {"failure": {"enabled": False}}, **kw)
    p.modules["mc"] = ModuleData(inputs=copy.deepcopy(mc if mc is not None else {"runs": 12}))
    return p


def calisto_project(mc: dict | None = None):
    """The rebuilt Calisto (V-FLT-21, T15's rebuild) with a Monte Carlo module (verify_T16 R1's rocket)."""
    from rocketstudio.core.schema import ModuleData
    from rocketstudio.flight import rebuild
    p = rebuild.project(rebuild.load_case("V-FLT-21"), None)
    p.modules["flight"].inputs = {**(p.modules["flight"].inputs or {}), "failure": {"enabled": False}}
    p.modules["mc"] = ModuleData(inputs=copy.deepcopy(mc if mc is not None else {"runs": 10}))
    return p


def solve_up(p) -> dict:
    """Solve everything the Monte Carlo reads; their values."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    reg = Registry.default()
    for m in UP:
        out = pipeline.solve(p, m, registry=reg)
        bad = [(o.module, o.error) for o in out if o.status == "failed"]
        assert not bad, bad
    return {m: p.results[m].values for m in UP}


def case_of(p, mc: dict | None = None) -> dict:
    from rocketstudio.mc import module as M
    up = solve_up(p)
    return M.build_case(up, M.McInputs.model_validate(mc if mc is not None else (p.modules["mc"].inputs or {})))


class Collect:
    """on_result for the runners: the runs by index (thread-safe)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.runs: dict[int, dict] = {}

    def __call__(self, rec: dict) -> None:
        with self.lock:
            self.runs[int(rec["index"])] = rec


def serial(case: dict, indices) -> dict[int, dict]:
    from rocketstudio.mc import runner
    c = Collect()
    runner.run_serial(case, list(indices), c)
    return c.runs


class Ctx:
    """A pipeline context for the Monte Carlo solver (progress, cancel after k results, previous runs)."""

    def __init__(self, cancel_after: int | None = None, previous=None, previous_key=None, runner=None, workers=None):
        self.cancelled = False
        self.messages: list = []
        self.mc_cancel = threading.Event()
        self.mc_previous = previous
        self.mc_previous_key = previous_key
        self.mc_runner = runner
        self.mc_workers = workers
        self.k = 0
        self.cancel_after = cancel_after

    def progress(self, f, msg=""):
        self.messages.append((f, msg))

    def check_cancelled(self):
        return None

    def mc_on_result(self, rec, k, n):
        self.k = k
        if self.cancel_after is not None and k >= self.cancel_after:
            self.mc_cancel.set()
