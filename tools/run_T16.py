"""run_T16: Monte Carlo v1 measurements (T16). Called by tools/run_T16.ps1, one stage at a time.

Stages
  env      versions of the engine venv (RocketPy pinned 1.13.0), physical cores               -> results/T16/env.json
  engine   every engine measurement verify_T16 reads: bit-identical runs serially and in pools of 1, 2 and physical-core
           workers (D1), ellipse coverage on 100,000 Gaussian points (E1), our statistics vs RocketPy's own MonteCarlo on the
           rebuilt Calisto (R1), the 1,000-run wall time with the app's warm pool (W1), cancel / resume / extend (C1), the
           watchdog on a hung run (K1), stale propagation (S1), byte identity (B1), the provider (P1), outputs (M1), the Flight
           cards' +-1 sigma and the 3-sigma ceiling line through the sidecar routes (U2), network attempts (N1)
                                                                                                -> results/T16/engine.json
  report   metrics (code hash) and a summary                                                   -> results/T16/metrics.json, summary.md

Every result file says where it was measured: "laptop" only when ROCKET_T16_SOURCE says so (run_T16.ps1 sets it); any other
source is a dry run and never counts. ROCKET_T16_QUICK=1 (cloud dry runs only) shrinks the run counts; the verify thresholds
then fail, as they should.

Usage:  python tools/run_T16.py <stage>
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import platform
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T16"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests" / "unit"))
sys.path.insert(0, str(ROOT / "tools"))

SOURCE = os.environ.get("ROCKET_T16_SOURCE", "cloud-dry-run")
QUICK = os.environ.get("ROCKET_T16_QUICK") == "1" and SOURCE != "laptop"
N_REPRO = 24
N_XC = 60 if QUICK else 500
N_WALL = 120 if QUICK else 1000
N_CANCEL = 60
WATCHDOG_TEST_S = 30.0

# Everything T16's measured numbers depend on (verify_T16 H1). The page run depends on the whole shell, so every UI file is in.
HASHED = ["engine/rocketstudio/mc/*.py", "engine/rocketstudio/flight/*.py", "engine/rocketstudio/recovery/*.py",
          "engine/rocketstudio/design/*.py", "engine/rocketstudio/aero/*.py", "engine/rocketstudio/motors/module.py",
          "engine/rocketstudio/core/*.py", "engine/rocketstudio/api/*.py", "engine/rocketstudio/io/project_file.py",
          "engine/tests/unit/test_mc_*.py", "engine/tests/unit/test_api_mc*.py", "engine/tests/unit/t16_helpers.py",
          "engine/tests/unit/t15_helpers.py", "engine/tests/unit/t14_helpers.py", "engine/tests/data/projects/*.rocketstudio",
          "engine/requirements.txt", "validation/cases/V-FLT-21/*", "app/sidecar/rocketstudio-sidecar.spec", "app/ui/shell/index.html",
          "app/ui/shell/js/*.js", "app/ui/shell/js/*/*.js", "app/ui/shell/css/*.css", "tools/run_T16.py", "tools/t16/*.cjs",
          "tools/t16/*.ps1"]


def code_hash() -> str:
    """Hash of everything T16's measured numbers depend on (verify_T16 H1). POSIX path order, LF."""
    files = sorted({f for p in HASHED for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def jload(p: Path):
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_clean(v) for v in o]
    if hasattr(o, "item"):
        return _clean(o.item())
    return o


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(_clean(obj), indent=1, ensure_ascii=False, default=str, allow_nan=False) + "\n", encoding="utf-8")


def now() -> str:
    return __import__("datetime").datetime.now().isoformat(timespec="seconds")


def say(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


# ----------------------------------------------------------------------------- env

def stage_env() -> int:
    from importlib.metadata import version
    from rocketstudio.mc.runner import physical_cores
    vs = {}
    for d in ("numpy", "scipy", "pydantic", "pytest", "rocketpy", "netCDF4", "matplotlib", "dill", "simplekml"):
        try:
            vs[d] = version(d)
        except Exception:  # noqa: BLE001
            vs[d] = None
    env = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(), "versions": vs,
           "physical_cores": physical_cores(), "logical_cpus": os.cpu_count(), "date": now()}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    return 0


# ----------------------------------------------------------------------------- shared

class Counter:
    """Flights and connection attempts over the stage (verify_T16 N1): every run reports the attempts its NetworkGuard saw."""

    def __init__(self):
        self.lock = threading.Lock()
        self.flights = 0
        self.attempts = 0
        self.examples: list = []

    def add_runs(self, runs: dict) -> None:
        with self.lock:
            for r in runs.values():
                self.flights += 1
                self.attempts += int(r.get("attempts") or 0)


COUNT = Counter()
_POOLS: dict = {}


def pool(n: int, hooks: bool = False):
    """A warm pool of n of the app's engine workers (WorkerPool.dev: `python -m rocketstudio.api --worker flight` of this venv)."""
    from rocketstudio.mc import runner
    key = (n, hooks)
    if key not in _POOLS:
        env = dict(os.environ)
        if hooks:
            env[runner.TEST_HOOKS_ENV] = "1"
        else:
            env.pop(runner.TEST_HOOKS_ENV, None)
        p = runner.WorkerPool.dev(n, LOGS / "pool" / f"n{n}{'_hooks' if hooks else ''}", env=env)
        t0 = time.perf_counter()
        info = p.warm()
        p.first_warm_s = time.perf_counter() - t0
        bad = [i for i in info if not isinstance(i, dict) or i.get("error")]
        if bad:
            raise RuntimeError(f"pool of {n}: warm-up failed: {bad[0]}")
        _POOLS[key] = p
    return _POOLS[key]


def stop_pools() -> None:
    for p in _POOLS.values():
        p.stop()
    _POOLS.clear()


def run_pool(p, case, indices, cancel=None):
    from t16_helpers import Collect
    c = Collect()
    st = p.run(case, LOGS / "pool" / "cases", list(indices), c, cancel)
    COUNT.add_runs(c.runs)
    return c.runs, st


def run_serial(case, indices):
    from t16_helpers import serial
    runs = serial(case, indices)
    COUNT.add_runs(runs)
    return runs


def _dual_case(mc: dict | None = None):
    from t16_helpers import case_of, mc_project
    return case_of(mc_project(mc or {"runs": 10}))


def _calisto_case(mc: dict):
    from t16_helpers import calisto_project, case_of
    return case_of(calisto_project(mc))


# ----------------------------------------------------------------------------- engine parts

def m_repro() -> dict:
    """D1: the same runs serially and in pools of 1, 2 and physical-core workers."""
    from rocketstudio.mc import runner
    pc = runner.physical_cores()
    case = _dual_case({"runs": N_REPRO, "parameters": {"wind_speed": {"mode": "per_layer"}, "fin_cant": {"on": True}}})
    idx = list(range(N_REPRO))
    variants = []
    serial = run_serial(case, idx)
    d0 = runner.digest(serial)
    variants.append({"name": "serial", "workers": 0, "digest": d0, "n_ok": sum(1 for r in serial.values() if r["ok"])})
    for k in sorted({1, 2, pc}):
        say(f"repro: pool of {k}")
        runs, st = run_pool(pool(k), case, idx[::-1] if k % 2 else idx)
        d = runner.digest(runs)
        first = None
        if d != d0:
            first = next((i for i in idx if runner.digest({i: runs.get(i, {})}) != runner.digest({i: serial[i]})), None)
        variants.append({"name": f"pool_{k}", "workers": k, "digest": d, "n_ok": sum(1 for r in runs.values() if r["ok"]),
                         "lost": st["lost"], "first_diff": first})
    again = runner.digest(run_serial(case, idx))
    other = dict(case, seed=int(case["seed"]) + 1)
    d_other = runner.digest(run_serial(other, idx[:6]))
    return {"rocket": "T14 dual-deployment rocket, every parameter on (wind per layer, fin cant on)", "n_runs": N_REPRO,
            "physical_cores": pc, "seed": case["seed"], "variants": variants, "repeat_digest_equal": again == d0,
            "other_seed_digest_differs": d_other != runner.digest({i: serial[i] for i in idx[:6]})}


def m_ellipse() -> dict:
    """E1: coverage of the PLAN 8.9 ellipses on 100,000 synthetic Gaussian points (our stats code)."""
    import numpy as np
    from rocketstudio.mc import stats
    cov = np.array([[400.0, 150.0], [150.0, 100.0]])
    rng = np.random.default_rng(20261118)
    xy = (np.linalg.cholesky(cov) @ rng.standard_normal((2, 100_000))).T + np.array([1200.0, -300.0])
    e = stats.ellipses(xy)
    rows = [{"label": el["key"], "r": el["r"], "fraction": el["inside"], "theory": el["theory"]} for el in e["ellipses"]]
    return {"n": int(len(xy)), "cov": cov.tolist(), "mean": [1200.0, -300.0], "seed": 20261118, "rows": rows,
            "sample_cov": e["cov"]}


def m_crosscheck() -> dict:
    """R1: ours vs RocketPy's own MonteCarlo, rebuilt Calisto, the same dispersions."""
    from rocketstudio.flight.rocketpy_adapter import rocketpy_version
    from rocketstudio.mc import crosscheck as X
    from rocketstudio.mc import runner
    case = _calisto_case({"runs": N_XC, "parameters": X.mc_parameters()})
    zero = X.zero_dispersion(case)
    say(f"crosscheck: ours, {N_XC} runs")
    t0 = time.perf_counter()
    runs, st = run_pool(pool(runner.physical_cores()), case, range(N_XC))
    t_ours = time.perf_counter() - t0
    ours = {k: [runs[i]["out"][k] for i in sorted(runs) if runs[i]["ok"]] for k in X.XC_QUANTITIES}
    say(f"crosscheck: RocketPy's MonteCarlo, {N_XC} runs (serial)")
    rp = X.rocketpy_mc(case, N_XC, folder=str(LOGS / "rocketpy_mc"))
    with COUNT.lock:
        COUNT.flights += rp["n"]
        COUNT.attempts += rp["network_attempts"]
    q = X.compare(ours, rp["values"])
    return {"rocketpy_version": rocketpy_version(), "rocket": "V-FLT-21 Calisto rebuilt in our model, as our adapter gives it to RocketPy",
            "n_ours": len(ours["apogee_agl_m"]), "n_rocketpy": rp["n"], "failed_ours": sum(1 for r in runs.values() if not r["ok"]) + len(st["lost"]),
            "failed_rocketpy": rp["failed"], "parameters": list(X.XC_PARAMETERS), "settings": X.SETTINGS, "plots_called": rp["plots_called"],
            "network_attempts": rp["network_attempts"] + sum(int(r.get("attempts") or 0) for r in runs.values()), "quantities": q,
            "zero_dispersion": zero, "wall_s": {"ours": t_ours, "rocketpy": rp["wall_s"]}, "rocketpy_seed": rp["seed"],
            "tolerance": "means within 3 SE of the difference; (s_ours/s_rocketpy)^2 inside the two-sided 99 % F band (n1-1, n2-1)"}


def m_walltime() -> dict:
    """W1: 1,000 runs of the rebuilt Calisto with the default dispersion table, on the app's warm pool (physical cores)."""
    from rocketstudio.mc import module as M
    from rocketstudio.mc import runner
    pc = runner.physical_cores()
    case = _calisto_case({"runs": N_WALL})
    p = pool(pc)
    say(f"walltime: {N_WALL} runs on {pc} workers")
    t0 = time.perf_counter()
    runs, st = run_pool(p, case, range(N_WALL))
    wall = time.perf_counter() - t0
    ok = [r for r in runs.values() if r["ok"]]
    times = sorted(float(r["run_s"]) for r in ok)
    v = M.assemble(case, runs, N_WALL, wall_s=wall, workers=pc)
    from rocketstudio.mc import runner as R
    (LOGS / "walltime_result.json").write_text(json.dumps(_clean({k: v[k] for k in ("stats", "landing", "convergence", "timing", "warnings")}),
                                                          indent=1), encoding="utf-8")
    _CACHE["wall_values"] = v
    return {"n_runs": N_WALL, "ok": len(ok), "failed": len(runs) - len(ok), "lost": len(st["lost"]), "workers": pc, "physical_cores": pc,
            "pool": "app", "wall_s": wall, "pool_start_s": getattr(p, "first_warm_s", None), "per_run_median_s": times[len(times) // 2] if times else None,
            "per_run_p95_s": times[int(0.95 * (len(times) - 1))] if times else None, "rocket": "V-FLT-21 Calisto rebuilt, default dispersion table",
            "digest": R.digest(runs), "estimate_min": [15, 40]}


_CACHE: dict = {}


class _Ctx:
    def __init__(self, runner_fn, workers, cancel_after=None, previous=None, previous_key=None):
        self.cancelled = False
        self.mc_cancel = threading.Event()
        self.mc_runner, self.mc_workers = runner_fn, workers
        self.mc_previous, self.mc_previous_key = previous, previous_key
        self.cancel_after = cancel_after

    def progress(self, f, m=""):
        pass

    def check_cancelled(self):
        return None

    def mc_on_result(self, rec, k, n):
        if self.cancel_after is not None and k >= self.cancel_after:
            self.mc_cancel.set()


def m_cancel() -> dict:
    """C1: cancel after >= 15 runs keeps them; resume and extend equal uninterrupted runs (the module's solve on the pool)."""
    from rocketstudio.mc import module as M
    from rocketstudio.mc import runner
    from t16_helpers import mc_project, solve_up
    pc = runner.physical_cores()
    p = pool(pc)

    def runner_fn(case, todo, on_result, cancel):
        st = p.run(case, LOGS / "pool" / "cases", todo, on_result, cancel)
        return st

    proj = mc_project({"runs": N_CANCEL})
    up = solve_up(proj)

    def solve(n, ctx):
        out = M.solve(M.McInputs.model_validate({"runs": n}), up, {}, ctx).values
        COUNT.add_runs({i: r for i, r in M.records_from_values(out).items()})
        return out
    full = solve(N_CANCEL, _Ctx(runner_fn, pc))
    part = solve(N_CANCEL, _Ctx(runner_fn, pc, cancel_after=15))
    kept, ref = M.records_from_values(part), M.records_from_values(full)
    kept_eq = bool(kept) and all(runner.digest({i: kept[i]}) == runner.digest({i: ref[i]}) for i in kept)
    res = solve(N_CANCEL, _Ctx(runner_fn, pc, previous=kept, previous_key=part["case_key"]))
    ext = solve(N_CANCEL + 20, _Ctx(runner_fn, pc, previous=M.records_from_values(res), previous_key=res["case_key"]))
    full80 = solve(N_CANCEL + 20, _Ctx(runner_fn, pc))
    _CACHE["cancel_full"] = full
    return {"n": N_CANCEL, "kept": part["runs_done"], "complete_after_cancel": part["complete"], "cancelled_flag": part["cancelled"],
            "kept_equal_uninterrupted": kept_eq,
            "resumed_equal_uninterrupted": runner.digest(M.records_from_values(res)) == runner.digest(ref) and res["complete"],
            "stats_equal": res["stats"] == full["stats"] and res["landing"] == full["landing"] and res["convergence"] == full["convergence"],
            "resumed_flew": N_CANCEL - res["timing"]["reused_runs"], "extend_from": N_CANCEL, "extend_to": N_CANCEL + 20,
            "extend_reused": ext["timing"]["reused_runs"] == N_CANCEL,
            "extended_equal": runner.digest(M.records_from_values(ext)) == runner.digest(M.records_from_values(full80))}


def m_watchdog() -> dict:
    """K1: a hung run (test hook) is stopped by the watchdog, the others finish, the pool goes on."""
    from rocketstudio.mc import runner
    case = dict(_dual_case({"runs": 10}), test={"hang": [3]}, watchdog_s=WATCHDOG_TEST_S)
    p = pool(2, hooks=True)
    t0 = time.perf_counter()
    runs, st = run_pool(p, case, range(8))
    el = time.perf_counter() - t0
    after, _ = run_pool(p, case, [8, 9])
    r3 = runs.get(3) or {}
    return {"hang_index": 3, "watchdog_s": WATCHDOG_TEST_S, "hung_reported": (not r3.get("ok")) and bool(r3.get("error")),
            "reason": r3.get("error"), "others_finished": all(runs[i]["ok"] for i in (0, 1, 2, 4, 5, 6, 7) if i in runs) and len(runs) == 8,
            "pool_alive_after": all(r["ok"] for r in after.values()) and len(after) == 2, "elapsed_s": el, "watchdog_stops": st["watchdog"],
            "physical_cores": runner.physical_cores(), "default_workers": _default_workers()}


def _default_workers() -> int:
    """The pool size the app uses when the project does not set one (api/t16.McPool.size)."""
    from rocketstudio.api.t16 import McPool

    class _SC:
        engines = None
        log_dir = None
    return McPool(_SC()).size(None)


def m_stale() -> dict:
    from rocketstudio.core import pipeline, state
    from rocketstudio.core.modules import Registry
    from t16_helpers import mc_project
    reg = Registry.default()
    p = mc_project({"runs": 10})
    pipeline.solve(p, "mc", registry=reg, use_cache=False)
    COUNT.flights += 10
    stale, not_stale, undo = {}, {}, {}

    def trial(name, mod, new, bucket, want):
        old = copy.deepcopy(p.modules[mod].inputs)
        p.modules[mod].inputs = new
        bucket[name] = state.status(p, "mc", reg) == want and (want == "stale" or state.status(p, "flight", reg) == "solved")
        p.modules[mod].inputs = old
        undo[name] = state.status(p, "mc", reg) == "solved"

    fl = copy.deepcopy(p.modules["flight"].inputs)
    trial("flight_inputs", "flight", {**fl, "sensors": {"noise_sd_Pa": 30.0}}, stale, "stale")
    des = copy.deepcopy(p.modules["design"].inputs)
    tube = next(c for c in des["rocket"]["children"][0]["children"] if c["type"] == "body_tube")
    tube["length_m"] *= 1.1
    trial("design", "design", des, stale, "stale")
    ml = copy.deepcopy(p.modules["motor_library"].inputs)
    ml["configurations"][0]["stages"][0]["mounts"][0]["ejection_delay"] = 9.0
    trial("motor", "motor_library", ml, stale, "stale")
    env = copy.deepcopy(p.modules["environment"].inputs)
    env["wind"]["levels"][0]["speed_m_s"] += 1.0
    trial("environment", "environment", env, stale, "stale")
    trial("recovery", "recovery", {"fill_n": 2.5}, stale, "stale")
    trial("mc_inputs", "mc", {"runs": 10, "parameters": {"drag_scale": {"sd": 0.2}}}, stale, "stale")
    trial("workers", "mc", {"runs": 10, "workers": 3}, not_stale, "solved")
    e2 = copy.deepcopy(p.modules["environment"].inputs)
    e2.setdefault("site", {})["ceiling_agl_m"] = 300.0
    trial("ceiling", "environment", e2, not_stale, "solved")
    e3 = copy.deepcopy(p.modules["environment"].inputs)
    e3.setdefault("site", {}).update(field_boundary_m=[[0, 0], [500, 0], [500, 500], [0, 500]], field_ellipse="95")
    trial("field", "environment", e3, not_stale, "solved")
    p.settings.safety = {"rail_exit": {"min_m_s": 40.0}, "altitude_ceiling": {"max_m": 100.0}}
    not_stale["limit"] = state.status(p, "mc", reg) == "solved" and state.status(p, "flight", reg) == "solved"
    p.settings.safety = None
    undo["limit"] = state.status(p, "mc", reg) == "solved"
    return {"stale": stale, "not_stale": not_stale, "undo_restores": all(undo.values()), "undo_each": undo}


def m_bytes() -> dict:
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.io import project_file
    from t16_helpers import mc_project
    reg = Registry.default()
    files = sorted((ENGINE / "tests" / "data" / "projects").glob("*.rocketstudio"))
    failed, n = [], 0
    for f in files:
        raw = f.read_bytes()
        n += 1
        if project_file.dumps(project_file.loads(raw.decode("utf-8")), reg).encode("utf-8") != raw:
            failed.append(f.name)
    p = mc_project({})
    text = project_file.dumps(p, reg)
    p.modules["mc"].inputs = {"runs": 100, "seed": 7, "parameters": {"drag_scale": {"sd": 0.2}}}
    changed = project_file.dumps(p, reg)
    p.modules["mc"].inputs = {}
    reset_ok = project_file.dumps(p, reg) == text and changed != text
    q = mc_project({"runs": 10})
    pipeline.solve(q, "mc", registry=reg, use_cache=False)
    COUNT.flights += 10
    t2 = project_file.dumps(q, reg)
    return {"files": n, "identical": n - len(failed), "failed": failed, "mc_reset_identical": reset_ok,
            "mc_result_roundtrip": project_file.dumps(project_file.loads(t2), reg) == t2}


def m_carry() -> dict:
    from pydantic import BaseModel
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import PROVIDERS, Registry
    from rocketstudio.design.inputs import AsGiven
    from t16_helpers import mc_project
    reg = Registry.default()
    spec = reg.get("mc")
    p = mc_project({"runs": 10})
    out = pipeline.solve(p, "mc", registry=reg, use_cache=False)
    COUNT.flights += 10
    m = spec.input_model
    return {"mc_in_providers": "rocketstudio.mc.module" in PROVIDERS, "input_model": getattr(m, "__name__", None),
            "input_model_is_asgiven": isinstance(m, type) and issubclass(m, BaseModel) and issubclass(m, AsGiven),
            "mc_deps": list(spec.depends_on), "pipeline_solved": sorted(o.module for o in out if o.status in ("solved", "already-solved"))}


def m_outputs() -> dict:
    """M1 on a real result (the cancel stage's uninterrupted run, or the wall-time run)."""
    import numpy as np
    from rocketstudio.mc import module as M
    from rocketstudio.mc import stats
    v = _CACHE.get("cancel_full") or _CACHE.get("wall_values")
    if v is None or not (v.get("nominal") or {}).get("failure"):
        # the earlier stages fly projects with the failure modes off (speed); the map needs them (FLT-17): the dual-deployment
        # project with the flight's default failure modes, 30 runs in this process
        from t16_helpers import mc_project
        from rocketstudio.core import pipeline
        from rocketstudio.core.modules import Registry
        p = mc_project({"runs": 30}, flight={})
        pipeline.solve(p, "mc", registry=Registry.default(), use_cache=False)
        COUNT.flights += 30
        v = p.results["mc"].values
    R = v["runs"]
    worst = 0.0
    fields = set()
    for k, t in v["stats"].items():
        a = np.asarray([x for x, ok in zip(R["out"][k], R["ok"]) if ok and x is not None], float)
        if a.size < 2:
            continue
        ref = {"mean": np.mean(a), "sd": np.std(a, ddof=1), "min": a.min(), "max": a.max(), "p5": np.percentile(a, 5),
               "p50": np.percentile(a, 50), "p95": np.percentile(a, 95)}
        for f, x in ref.items():
            fields.add(f)
            worst = max(worst, abs(t[f] - float(x)) / max(abs(float(x)), 1e-300))
    ell = v["landing"]
    lam = np.linalg.eigvalsh(np.asarray(ell["cov"]))[::-1]
    ax = max(max(abs((e["semi_major_m"] / e["r"]) ** 2 - lam[0]) / lam[0], abs((e["semi_minor_m"] / e["r"]) ** 2 - lam[1]) / lam[1])
             for e in ell["ellipses"])
    mx, my = ell["mean"]
    s3 = 3.0 * math.sqrt(lam[0])
    polys = {"holds": [[mx - 2 * s3, my - 2 * s3], [mx + 2 * s3, my - 2 * s3], [mx + 2 * s3, my + 2 * s3], [mx - 2 * s3, my + 2 * s3]],
             "cuts": [[mx - 0.3 * s3, my - 0.3 * s3], [mx + 0.3 * s3, my - 0.3 * s3], [mx + 0.3 * s3, my + 0.3 * s3], [mx - 0.3 * s3, my + 0.3 * s3]],
             "notch": [[mx - 2 * s3, my - 2 * s3], [mx + 2 * s3, my - 2 * s3], [mx + 2 * s3, my + 2 * s3], [mx + 0.05 * s3, my + 2 * s3],
                       [mx, my + 0.1 * s3], [mx - 0.05 * s3, my + 2 * s3], [mx - 2 * s3, my + 2 * s3]],
             "triangle": [[mx - 3 * s3, my - 2 * s3], [mx + 3 * s3, my - 2 * s3], [mx, my + 3 * s3]]}
    agree = True
    for poly in polys.values():
        for e in ell["ellipses"]:
            agree &= stats.field_fit(poly, ell["mean"], ell["cov"], e["r"])["fits"] == stats.field_fit_dense(poly, ell["mean"], ell["cov"], e["r"])
    fc_hold, fc_cut = M.field_check(v, polys["holds"]), M.field_check(v, polys["cuts"])
    ap = [x for x, ok in zip(R["out"]["apogee_agl_m"], R["ok"]) if ok and x is not None]
    c = v["convergence"]
    t = stats.table(ap)
    hs = all(sum(h["counts"]) == h["n"] == v["runs_ok"] for h in v["histograms"].values() if h)
    return {"n": v["runs_ok"], "stats_fields": sorted(fields), "stats_max_rel": worst, "axes_max_rel": ax,
            "field": {"inside_pass": fc_hold["verdict"] == "pass", "cut_warn": fc_cut["verdict"] == "warn", "exact_vs_dense": agree,
                      "cases": len(polys) * len(ell["ellipses"])},
            "convergence_last_equal": c["apogee_mean"][-1] == t["mean"] and c["apogee_sd"][-1] == t["sd"], "hist_sum_ok": hs,
            "failure_points": len(v["nominal"]["failure"]), "nominal_track_points": len(v["nominal"]["track"]),
            # ADR-016 decision 12: what a stored result costs in the project file (compact JSON, as the project stores it)
            "stored_bytes": len(json.dumps(v, separators=(",", ":"), default=str).encode()),
            "stored_bytes_per_run": len(json.dumps(v, separators=(",", ":"), default=str).encode()) / max(1, len(R["index"]))}


def m_kpi() -> dict:
    """U2 through the sidecar routes (a test sidecar in this process; the flight in-process, the Monte Carlo on its own pool)."""
    import http.client
    from t6_helpers import req, start, stop

    class FlightDown:
        def status(self):
            return {"thermo": {"state": "error"}, "flight": {"state": "error"}}

        def request(self, *a, **k):
            raise RuntimeError("not used")

        def interrupt(self, name):
            pass
    tmp = Path(tempfile.mkdtemp(prefix="rs_t16_kpi_"))
    os.environ["ROCKETSTUDIO_USER_DATA"] = str(tmp / "user")
    httpd, sc, _ = start(tmp, engines=FlightDown())
    port = httpd.server_port
    try:
        req(port, "POST", "/v1/project/new", {"name": "t16 kpi"})
        st, s = req(port, "POST", "/v1/design/new", {"kind": "starter"})
        req(port, "POST", "/v1/design/motor", {"mount_id": s["mounts"][0]["id"], "key": "generic:generic-h"})
        req(port, "POST", "/v1/flight/environment", {"inputs": {"wind": {"levels": [{"height_agl_m": 0, "speed_m_s": 4, "from_deg": 270},
                                                                                   {"height_agl_m": 500, "speed_m_s": 8, "from_deg": 250}]}}})
        req(port, "POST", "/v1/mc/inputs", {"inputs": {"runs": 40}})
        st, j = req(port, "POST", "/v1/mc/run", {})
        while True:
            st, job = req(port, "GET", f"/v1/jobs/{j['job_id']}")
            if job["state"] in ("done", "failed", "cancelled"):
                break
            time.sleep(0.2)
        st, m = req(port, "GET", "/v1/mc/state")
        st, f = req(port, "GET", "/v1/flight/state")
        COUNT.flights += 40
        stats_ = m["result"]["stats"]
        from rocketstudio.mc.module import CARD_KEYS
        cards = []
        for cid, c in (f["mc"]["cards"] or {}).items():
            exp = stats_[CARD_KEYS[cid]]["sd"]
            cards.append({"id": cid, "sigma": c["sigma"], "expected": exp, "rel": abs(c["sigma"] - exp) / max(abs(exp), 1e-300), "samples": len(c["samples"])})
        t = stats_["apogee_agl_m"]
        a3 = t["mean"] + 3 * t["sd"]
        nominal = f["result"]["summary"]["apogee_agl_m"]
        env = req(port, "GET", "/v1/project/module/environment")[1]["inputs"]
        env2 = copy.deepcopy(env)
        env2["site"] = {**(env2.get("site") or {}), "ceiling_agl_m": (nominal + a3) / 2.0}
        req(port, "POST", "/v1/flight/environment", {"inputs": env2})
        st, f2 = req(port, "GET", "/v1/flight/state")
        env3 = copy.deepcopy(env)
        env3["site"] = {**(env3.get("site") or {}), "ceiling_agl_m": a3 + 50.0}
        req(port, "POST", "/v1/flight/environment", {"inputs": env3})
        st, f3 = req(port, "GET", "/v1/flight/state")
        flips = f2["ceiling"]["mc_verdict"] == "warn" and f2["ceiling"]["verdict"] == "warn" and f3["ceiling"]["mc_verdict"] == "pass" \
            and f3["ceiling"]["verdict"] == "pass"
        no_solve = f2["status"] == "solved" and f3["status"] == "solved" and m["status"] == "solved"
        st, mm = req(port, "GET", "/v1/mc/state")
        no_solve = no_solve and mm["status"] == "solved"
        req(port, "POST", "/v1/flight/inputs", {"inputs": {"sensors": {"noise_sd_Pa": 20.0}}})
        st, f4 = req(port, "GET", "/v1/flight/state")
        return {"cards": cards, "hidden_when_stale": f4["mc"]["fresh"] is False and not f4["mc"]["cards"],
                "ceiling": {"mc_3sigma_m": f2["ceiling"]["mc_3sigma_m"], "expected_m": a3,
                            "rel": abs(f2["ceiling"]["mc_3sigma_m"] - a3) / a3 if f2["ceiling"]["mc_3sigma_m"] is not None else None,
                            "verdict_flips": flips, "no_solve": no_solve, "stale_text": f4["ceiling"]["mc_3sigma"],
                            "text_fresh": f2["ceiling"]["mc_3sigma"]}}
    finally:
        stop(httpd)


def stage_engine() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    from rocketstudio.mc.runner import physical_cores
    out: dict = {"source": SOURCE, "date": now(), "code_hash": code_hash(), "physical_cores": physical_cores(), "quick": QUICK}
    errors: dict = {}
    timing: dict = {}

    def part(name, fn):
        t0 = time.perf_counter()
        say(f"engine: {name}")
        try:
            out[name] = fn()
        except Exception as exc:  # noqa: BLE001 - recorded; verify_T16 fails the check that needs it
            import traceback
            errors[name] = f"{type(exc).__name__}: {exc}"
            (LOGS / f"engine_{name}_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            say(f"engine: {name} FAILED: {errors[name]}")
        timing[name] = round(time.perf_counter() - t0, 3)

    try:
        part("ellipse", m_ellipse)
        part("repro", m_repro)
        part("walltime", m_walltime)
        part("cancel", m_cancel)
        part("watchdog", m_watchdog)
        part("crosscheck", m_crosscheck)
        part("stale", m_stale)
        part("byte_identity", m_bytes)
        part("carry", m_carry)
        part("outputs", m_outputs)
        part("kpi", m_kpi)
    finally:
        stop_pools()
    out["network"] = {"flights": COUNT.flights, "attempts": COUNT.attempts, "examples": COUNT.examples}
    out["errors"], out["timing_s"] = errors, timing
    jdump(out, OUT / "engine.json")
    say(f"engine: {len(errors)} errors {list(errors)}; {COUNT.flights} flights, {COUNT.attempts} network attempts; timing {timing}")
    return 0 if not errors else 1


# ----------------------------------------------------------------------------- report

def stage_report() -> int:
    eng, ui = jload(OUT / "engine.json") or {}, jload(OUT / "ui" / "e2e.json") or {}
    cap, tour = jload(LOGS / "offline" / "offline_check_app.json") or {}, jload(LOGS / "offline" / "tour_report.json") or {}
    import verify_T16 as v
    rows = []
    for label, fn in v.checks(eng, ui, cap, tour, None):
        if label.startswith(("T2", "H1")):
            continue
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {exc}"
        rows.append({"check": label.split(" ")[0], "title": label, "pass": bool(ok), "detail": msg})
    xc = eng.get("crosscheck") or {}
    wt = eng.get("walltime") or {}
    metrics = {"source": eng.get("source"), "ui_source": ui.get("source"), "date": now(), "code_hash": code_hash(),
               "thresholds": {"ellipse_rel": v.ELLIPSE_REL_TOL, "xc_mean_se": v.XC_MEAN_SE, "xc_f_level": v.XC_F_LEVEL,
                              "page_switch_ms": v.PAGE_SWITCH_MS, "wall_estimate_min": list(v.WALL_ESTIMATE_MIN)},
               "ellipse": (eng.get("ellipse") or {}).get("rows"), "repro": eng.get("repro"), "crosscheck": xc.get("quantities"),
               "walltime": wt, "cancel": eng.get("cancel"), "network": eng.get("network"),
               "page_switch": (ui.get("perf") or {}).get("page_switch"), "checks": rows}
    jdump(metrics, OUT / "metrics.json")
    lines = ["# T16 Monte Carlo v1: results", "", f"Engine source: {eng.get('source')}; page run: {ui.get('source')}; code hash "
             f"{metrics['code_hash'][:12]}; {now()}", "", "| Check | Result | Detail |", "|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['title']} | {'PASS' if r['pass'] else 'FAIL'} | {str(r['detail']).replace('|', '/')} |")
    if wt:
        lines += ["", "## 1,000-run wall time (PLAN 2 estimate 15-40 min)", "",
                  f"{wt.get('n_runs')} runs of the rebuilt Calisto (default dispersion table) on {wt.get('workers')} workers "
                  f"({wt.get('physical_cores')} physical cores): {(wt.get('wall_s') or 0) / 60:.1f} min; pool start-up and warm-up "
                  f"{wt.get('pool_start_s') or 0:.1f} s; median {wt.get('per_run_median_s') or 0:.2f} s per run (p95 {wt.get('per_run_p95_s') or 0:.2f} s)."]
    if xc.get("quantities"):
        lo, hi = (v.f_band(int(xc["n_ours"]), int(xc["n_rocketpy"])) if xc.get("n_ours") and xc.get("n_rocketpy") else (None, None))
        lines += ["", "## Ours vs RocketPy's own MonteCarlo (rebuilt Calisto, the same dispersions)", "",
                  f"Tolerance written before running: means within {v.XC_MEAN_SE:g} standard errors of the difference; sigma ratio squared "
                  f"inside the two-sided 99 % F band ({lo:.3f} to {hi:.3f})." if lo else "", "",
                  "| Quantity | Ours mean | RocketPy mean | z (SE) | Ours sd | RocketPy sd | (sd ratio)^2 |", "|---|---|---|---|---|---|---|"]
        for k, q in xc["quantities"].items():
            lines.append(f"| {k} | {q['ours']['mean']:.4g} | {q['rocketpy']['mean']:.4g} | {q['z']:+.2f} | {q['ours']['sd']:.4g} | "
                         f"{q['rocketpy']['sd']:.4g} | {q['sd_ratio_sq']:.3f} |")
        z = xc.get("zero_dispersion") or {}
        if z:
            lines += ["", f"No dispersion (the same built objects through RocketPy's stochastic classes): apogee {z.get('apogee_rel', 0):.1e} "
                      f"relative, landing points {z.get('landing_apart_m', 0):.2f} m apart (RocketPy's StochasticParachute keeps only CdS)."]
    lines += ["", "## Method notes", "", "Every Monte Carlo run is the T15 flight with dispersed inputs; the 6-DOF carries FR-T15-01's known issue "
              "(RocketPy 1.13.0's burn-phase moment reference), listed in the Monte Carlo's method notes. Our 3-DOF stays rigid-body correct "
              "(ADR-015 decision 14).",
              "", "Known failure: T15 merged with verify_T15 B1 failing as written (FR-T15-01, owner's instruction 2026-11-18), so "
              "verify_all reports FAIL on that check alone. run_T16.ps1's verify stage accepts exactly that (verify_T15 failing on B1 "
              "alone, verify_all on verify_T15 alone) and fails on anything else; logs/known_failures.json records it."]
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = {"env": stage_env, "engine": stage_engine, "report": stage_report}.get(stage)
    if fn is None:
        print("usage: run_T16.py env|engine|report")
        return 2
    return fn()


if __name__ == "__main__":
    sys.exit(main())
