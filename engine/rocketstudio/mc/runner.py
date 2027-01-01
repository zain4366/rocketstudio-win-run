"""MC-02 (T16; PLAN 8.9): fly a Monte Carlo: one run, and many runs serially or in a pool of engine worker processes.

A case is everything a run needs, as JSON: the solved design, motor configurations, aerodynamics and environment values, the
inputs the nominal flight was flown with (T15's flown_inputs), the resolved stochastic-input table, the master seed, the
recovery devices and the number of wind levels. Its key is the SHA-256 of its canonical JSON. A run is

  run_one(case, i):  draws (sampling.sample: one PCG64 stream per run and parameter, seeded from hash(master, i)) ->
                     perturb (the environment's wind and rail, a Variant for the rest, the run's sensor-noise seed) ->
                     the T15 flight (rocketstudio.flight.module.run_6dof or run_3dof, through T15's adapter, inside a
                     NetworkGuard) -> the T15 summary (summary_6dof with series.SUMMARY_VARS, or summary_3dof) ->
                     the outputs OUT_KEYS, the draws, the time it took, the connection attempts

so a run is a pure function of (case, i): the same seed and inputs give the same run, bit for bit, in any process and in any
order (PLAN 8.9 reproducibility). The pool:

  * workers are the app's own engine workers (`<sidecar> --worker flight`, rocketstudio.api.engines.EngineProcess; in the
    development tree `python -m rocketstudio.api --worker flight`): persistent, warmed by flying a small rocket once, one run
    per request. No multiprocessing pool and no per-child task limit (T3: Python 3.12's ProcessPoolExecutor with one hangs
    on Windows); the default size is the physical cores' number (PLAN 8.9)
  * watchdog: a run that does not answer in time is stopped (the worker is restarted, warm again in the background) and is
    reported as failed "stopped by the watchdog"; the others go on. The limit is WATCHDOG_FIRST_S until three runs have
    finished, then max(WATCHDOG_MIN_S, WATCHDOG_FACTOR x their median)
  * cancel: no new run starts, the runs in flight are stopped (their workers restarted), every finished run is kept
  * a flight with plugins (T32a, ADR-037 decisions 15 to 17): the runs fly in workers of their own, armed with the plugins' guard (rocketstudio.plugins.process.Pool); these workers
    never load a plugin. Each run loads the plugins afresh and starts the shared random numbers from its seed, so it stays a pure function of (case, i)
  * results are kept by run index, so the statistics never depend on the pool size or the finishing order
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import statistics
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

OUT_KEYS = ("apogee_agl_m", "apogee_t_s", "max_speed_m_s", "max_mach", "max_acceleration_m_s2", "rail_exit_speed_m_s",
            "min_stability_margin_cal", "max_q_Pa", "landing_x_m", "landing_y_m", "landing_distance_m", "landing_bearing_deg",
            "impact_speed_m_s", "main_descent_m_s", "drogue_descent_m_s", "main_deploy_speed_m_s", "flight_time_s", "liftoff_mass_kg")
WATCHDOG_FIRST_S = 900.0
WATCHDOG_MIN_S = 120.0
WATCHDOG_FACTOR = 20.0
TEST_HOOKS_ENV = "ROCKETSTUDIO_MC_TEST_HOOKS"


# ----------------------------------------------------------------------------- the machine

def physical_cores() -> int:
    """PLAN 8.9: the pool's default size. Windows: GetLogicalProcessorInformation (RelationProcessorCore records); macOS:
    hw.physicalcpu; Linux: distinct (physical id, core id) pairs in /proc/cpuinfo; otherwise half the logical processors (at least 1)."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class SLPI(ctypes.Structure):
                _fields_ = [("ProcessorMask", ctypes.c_size_t), ("Relationship", ctypes.c_int), ("_u", ctypes.c_ulonglong * 2)]
            k32 = ctypes.windll.kernel32
            n = wintypes.DWORD(0)
            k32.GetLogicalProcessorInformation(None, ctypes.byref(n))
            buf = (SLPI * (n.value // ctypes.sizeof(SLPI)))()
            if k32.GetLogicalProcessorInformation(buf, ctypes.byref(n)):
                cores = sum(1 for x in buf if x.Relationship == 0)
                if cores > 0:
                    return cores
        elif sys.platform == "darwin":
            import ctypes
            n, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
            if ctypes.CDLL(None).sysctlbyname(b"hw.physicalcpu", ctypes.byref(n), ctypes.byref(size), None, ctypes.c_size_t(0)) == 0 and n.value > 0:
                return n.value
        else:
            pairs, phys, core = set(), None, None
            with open("/proc/cpuinfo", encoding="utf-8") as f:
                for line in f:
                    k, _, v = line.partition(":")
                    k = k.strip()
                    if k == "physical id":
                        phys = v.strip()
                    elif k == "core id":
                        core = v.strip()
                    elif not k and phys is not None and core is not None:
                        pairs.add((phys, core))
                        phys = core = None
            if phys is not None and core is not None:
                pairs.add((phys, core))
            if pairs:
                return len(pairs)
    except Exception:  # noqa: BLE001 - fall back below
        pass
    return max(1, (os.cpu_count() or 2) // 2)


# ----------------------------------------------------------------------------- case

def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def case_key(case: dict) -> str:
    return hashlib.sha256(canonical({k: v for k, v in case.items() if k not in ("test", "watchdog_s")}).encode()).hexdigest()


def write_case(case: dict, folder: str | Path) -> tuple[str, str]:
    """The case as a file a worker reads once (path, key)."""
    key = case_key(case)
    p = Path(folder) / f"mc_case_{key[:16]}.json"
    if not p.is_file():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(canonical(case), encoding="utf-8")
        os.replace(tmp, p)
    return str(p), key


_CASES: dict[str, dict] = {}


def load_case(path: str, key: str) -> dict:
    """A worker's cache of cases by key (the last two)."""
    c = _CASES.get(key)
    if c is None:
        c = json.loads(Path(path).read_text(encoding="utf-8"))
        if case_key(c) != key:
            raise RuntimeError("the Monte Carlo case file does not match its key")
        while len(_CASES) >= 2:
            _CASES.pop(next(iter(_CASES)))
        _CASES[key] = c
    return c


# ----------------------------------------------------------------------------- one run

def _plain(x):
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if hasattr(x, "item"):
        x = x.item()
    if isinstance(x, float) and x != x:
        return None
    return x


def run_one(case: dict, index: int) -> dict:
    """One Monte Carlo run (see the module text). Never raises: a failed run is returned with its error."""
    from ..flight import module as fm
    from ..flight.rocketpy_adapter import NetworkGuard
    from ..flight.series import SUMMARY_VARS
    from ..plugins import PluginError, flying_run
    from . import perturb, sampling
    t0 = time.perf_counter()
    hooks = os.environ.get(TEST_HOOKS_ENV) == "1"
    if hooks and index in ((case.get("test") or {}).get("hang") or []):
        time.sleep(1e6)                                # verify_T16 K1: a hung run for the watchdog (test hook only)
    s = sampling.sample_run(case, int(index))                     # T21: T16's sampling.sample when the case has no design
    rec = {"index": int(index), "ok": False, "out": None, "sample": _plain({k: v for k, v in s.items() if not k.startswith("_")}),
           "redraws": int(s["_redraws"]), "sensor_seed": int(s["_sensor_seed"]), "attempts": 0, "error": None}
    guard = NetworkGuard()
    try:
        if hooks and index in ((case.get("test") or {}).get("fail") or []):
            raise RuntimeError("test hook: this run fails")
        env = perturb.environment(case["env"], s)
        inp = perturb.flight_inputs(fm.FlightInputs.model_validate(case["flight_inputs"]), s)
        var = perturb.variant(s)
        from . import propulsion
        ml = propulsion.ml_for(case, s) or case["ml"]           # T21 (MC-06): the run's re-solved motor; else the case's own
        with flying_run(inp.plugins, rec["sensor_seed"]) as host, guard:
            env = env if host is None else host.wind(env)
            if case.get("engine") == "3dof":
                r3 = fm.run_3dof(case["design"], ml, case["aero"], env, inp, var)
                _, sm, _, _, _, _ = fm.summary_3dof(r3, case["design"], ml, inp, float(env["site"]["elevation_m"]))
            else:
                fl, built, _ = fm.run_6dof(case["design"], ml, case["aero"], env, inp, var, guard)
                _, sm, _, _, _ = fm.summary_6dof(fl, built, SUMMARY_VARS)
        rec["out"] = {k: _plain(sm.get(k)) for k in OUT_KEYS}
        rec["ok"] = True
    except PluginError as exc:
        rec["error"] = exc.message[:300]
    except Exception as exc:  # noqa: BLE001 - one failed run is reported, the others go on
        rec["error"] = f"{type(exc).__name__}: {exc}"[:300]
    rec["attempts"] = int(guard.attempts)
    rec["run_s"] = time.perf_counter() - t0
    return rec


def digest(records: dict[int, dict]) -> str:
    """verify_T16 D1: SHA-256 over every run's index, status, outputs and draws (exact float text), in index order."""
    rows = [[i, r.get("ok"), r.get("out"), r.get("sample"), r.get("error") if not r.get("ok") else None]
            for i, r in sorted(records.items())]
    return hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=True).encode()).hexdigest()


def warm() -> dict:
    """A worker's warm-up: one short RocketPy flight of a small built-in rocket (the first flight in a process costs ~3x a
    later one, T3), under the network guard."""
    from rocketpy import Environment, Flight, GenericMotor, Rocket
    from ..flight.rocketpy_adapter import NetworkGuard
    t0 = time.perf_counter()
    with NetworkGuard() as g:
        env = Environment(elevation=0.0)
        env.set_atmospheric_model(type="standard_atmosphere")
        mot = GenericMotor(thrust_source=[(0.0, 0.0), (0.1, 120.0), (1.0, 100.0), (1.1, 0.0)], burn_time=1.1, chamber_radius=0.015,
                           chamber_height=0.15, chamber_position=0.075, propellant_initial_mass=0.06, nozzle_radius=0.012, dry_mass=0.08,
                           dry_inertia=(2e-4, 2e-4, 1e-5), center_of_dry_mass_position=0.075, nozzle_position=0,
                           coordinate_system_orientation="nozzle_to_combustion_chamber")
        r = Rocket(radius=0.025, mass=0.6, inertia=(0.03, 0.03, 2e-4), power_off_drag=0.5, power_on_drag=0.5,
                   center_of_mass_without_motor=0.45, coordinate_system_orientation="nose_to_tail")
        r.add_motor(mot, position=0.9)
        r.add_nose(length=0.15, kind="ogive", position=0.0)
        r.add_trapezoidal_fins(3, root_chord=0.08, tip_chord=0.04, span=0.05, position=0.8)
        fl = Flight(rocket=r, environment=env, rail_length=1.0, inclination=85.0, heading=0.0, terminate_on_apogee=True)
        ap = float(fl.apogee)
    return {"warm_s": time.perf_counter() - t0, "apogee_m": ap, "attempts": g.attempts}


# ----------------------------------------------------------------------------- many runs

class Cancelled(Exception):
    pass


def watchdog_s(case: dict, done_s: list[float]) -> float:
    if case.get("watchdog_s"):
        return float(case["watchdog_s"])
    if len(done_s) < 3:
        return WATCHDOG_FIRST_S
    return max(WATCHDOG_MIN_S, WATCHDOG_FACTOR * statistics.median(done_s))


def run_serial(case: dict, indices: list[int], on_result: Callable[[dict], None], cancel: threading.Event | None = None) -> None:
    """In this process, one after another (tests, the CLI). No watchdog: a run here cannot be stopped from outside."""
    key = case_key(case) if _DRAIN else None
    for i in indices:
        if cancel is not None and cancel.is_set():
            return
        if key is not None and draining(key):
            return
        on_result(run_one(case, i))


# T21 (MC-09): runs of a case stop being started once its auto-stop has found the stop; the runs in flight finish (no worker is
# restarted, unlike a cancel). Keyed by the case key, so the T16 closures that start the pool need no new argument.
_DRAIN: dict[str, threading.Event] = {}


def drain_event(key: str) -> threading.Event:
    ev = _DRAIN.get(key)
    if ev is None:
        ev = _DRAIN[key] = threading.Event()
    return ev


def drain_done(key: str) -> None:
    _DRAIN.pop(key, None)


def draining(key: str) -> bool:
    ev = _DRAIN.get(key)
    return ev is not None and ev.is_set()


def failed_record(index: int, why: str, run_s: float = 0.0) -> dict:
    return {"index": int(index), "ok": False, "out": None, "sample": None, "redraws": 0, "sensor_seed": None, "attempts": 0,
            "error": why, "run_s": run_s}


def run_pool(workers: list, case: dict, case_path: str, key: str, indices: list[int], on_result: Callable[[dict], None],
             cancel: threading.Event | None = None) -> dict:
    """MC-02: the runs in `indices` on the workers (EngineProcess-like: request(op, args, timeout), interrupt(), state), one
    run per request, each worker taking the next index as it finishes. Returns {"lost": [indices not run], "watchdog": n}."""
    from ..api.engines import EngineError
    cancel = cancel or threading.Event()
    q: queue.Queue = queue.Queue()
    for i in indices:
        q.put(int(i))
    lock = threading.Lock()
    done_s: list[float] = []
    busy: dict[int, Any] = {}
    stats = {"watchdog": 0, "lost": [], "restarts": 0}

    def work(k: int, w) -> None:
        while not cancel.is_set():
            if draining(key):                                       # T21 (MC-09): auto-stop drains the pool
                return
            try:
                i = q.get_nowait()
            except queue.Empty:
                return
            with lock:
                busy[k] = w
                limit = watchdog_s(case, done_s)
            t0 = time.perf_counter()
            try:
                rec = w.request("mc_run", {"case_path": case_path, "case_key": key, "index": i}, timeout=limit)
            except EngineError as exc:
                with lock:
                    busy.pop(k, None)
                if cancel.is_set():
                    return                                          # stopped by the cancel: not a result
                if exc.code == "ENGINE_TIMEOUT":
                    rec = failed_record(i, f"stopped by the watchdog after {limit:.0f} s (the worker was restarted)", time.perf_counter() - t0)
                    with lock:
                        stats["watchdog"] += 1
                elif exc.code == "ENGINE_UNAVAILABLE":
                    q.put(i)                                       # this worker cannot run: another one takes the run
                    return
                elif exc.code.startswith("PLUGIN_"):                # T32a: a plugin ran over its time, or brought its worker down; the message names it
                    rec = failed_record(i, exc.message, time.perf_counter() - t0)
                    with lock:
                        stats["restarts"] += 1
                else:
                    rec = failed_record(i, f"the worker stopped during the run: {exc.message}", time.perf_counter() - t0)
                    with lock:
                        stats["restarts"] += 1
            with lock:
                busy.pop(k, None)
                if rec.get("ok"):
                    done_s.append(float(rec.get("run_s") or 0.0))
            if cancel.is_set() and not rec.get("ok") and "watchdog" not in str(rec.get("error")):
                return
            try:
                on_result(rec)
            except Exception:  # noqa: BLE001 - a broken callback must not lose the pool's runs
                import logging
                logging.getLogger("rocketstudio.mc.runner").exception("Monte Carlo result callback failed (run %s)", rec.get("index"))

    threads = [threading.Thread(target=work, args=(k, w), daemon=True, name=f"mc-run-{k}") for k, w in enumerate(workers)]
    for t in threads:
        t.start()
    stopped = False
    while any(t.is_alive() for t in threads):
        if cancel.is_set() and not stopped:
            stopped = True
            with lock:
                for w in list(busy.values()):
                    try:
                        w.interrupt()                                  # hard stop of the runs in flight
                    except Exception:  # noqa: BLE001
                        pass
        for t in threads:
            t.join(0.1)
    while True:
        try:
            stats["lost"].append(q.get_nowait())
        except queue.Empty:
            break
    return stats


class WorkerPool:
    """The app's persistent warm pool (PLAN 8.9): `n` engine workers of the flight engine's executable, started and warmed once,
    reused for every Monte Carlo until stopped. `make(k)` builds worker k (an EngineProcess); `dev(n, folder)` builds them for
    the development tree and the tools (tools/run_T16.py), the sidecar builds them from its flight engine (api/t16.py)."""

    def __init__(self, make: Callable[[int], Any], n: int):
        self.make, self.n = make, int(n)
        self.workers: list = []
        self.lock = threading.Lock()
        self.started_s: float | None = None
        self.warm_s: float | None = None
        self.warm_info: list = []

    @classmethod
    def dev(cls, n: int, folder: str | Path, env: dict | None = None) -> "WorkerPool":
        from ..api import paths
        from ..api.engines import EngineProcess
        e = dict(os.environ if env is None else env)
        e.pop("ROCKETSTUDIO_TOKEN", None)
        e.update(PYTHONUNBUFFERED="1", MPLBACKEND="Agg", PYTHONIOENCODING="utf-8")
        if not paths.is_frozen():
            eng = str(paths.REPO / "engine")
            e["PYTHONPATH"] = eng + (os.pathsep + e["PYTHONPATH"] if e.get("PYTHONPATH") else "")
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)

        def make(k: int):
            return EngineProcess(f"mc{k + 1}", paths.worker_argv("flight"), env=e, cwd=str(folder),
                                 log_path=folder / f"engine_mc{k + 1}.log", ready_timeout=300.0, default_timeout=WATCHDOG_FIRST_S,
                                 max_restarts=1000)
        return cls(make, n)

    def start(self) -> None:
        with self.lock:
            t0 = time.perf_counter()
            while len(self.workers) < self.n:
                w = self.make(len(self.workers))
                w.start()
                self.workers.append(w)
            for w in self.workers:
                if getattr(w, "state", "") == "stopped":
                    w.start()
            self.started_s = time.perf_counter() - t0

    def warm(self, timeout: float = 600.0) -> list:
        """Start the workers and fly the warm-up flight in each, in parallel; returns each worker's warm-up info."""
        self.start()
        t0 = time.perf_counter()
        info: list = [None] * len(self.workers)

        def one(k, w):
            try:
                info[k] = w.request("mc_warm", {}, timeout=timeout)
            except Exception as exc:  # noqa: BLE001
                info[k] = {"error": f"{type(exc).__name__}: {exc}"}
        ts = [threading.Thread(target=one, args=(k, w), daemon=True) for k, w in enumerate(self.workers)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.warm_s = time.perf_counter() - t0
        self.warm_info = info
        return info

    def resize(self, n: int) -> None:
        with self.lock:
            n = max(1, int(n))
            while len(self.workers) > n:
                self.workers.pop().stop()
            self.n = n
        self.start()

    def ready(self) -> int:
        return sum(1 for w in self.workers if getattr(w, "state", "") == "ready")

    def run(self, case: dict, folder: str | Path, indices: list[int], on_result, cancel=None) -> dict:
        path, key = write_case(case, folder)
        self.start()
        return run_pool(list(self.workers), case, path, key, indices, on_result, cancel)

    def stop(self) -> None:
        with self.lock:
            ws, self.workers = self.workers, []
        for w in ws:
            try:
                w.stop()
            except Exception:  # noqa: BLE001
                pass

    def pids(self) -> list[int]:
        return [w.pid for w in self.workers if getattr(w, "pid", None)]
