"""run_T21: the measurements verify_T21 reads (results/T21/), on the laptop (PLAN 11.0 rule 3; T21).

Stages (python tools/run_T21.py <stage>):
  env        versions in the engine venv                                                            -> results/T21/env.json
  engine     every measured engine part of verify_T21 (E1 S1 L1 C1 A1 M6 F1 Z1 Z2 D1 M1)              -> results/T21/engine.json
  openmotor  our side of the dev-only openMotor cross-check with throat erosion, joined with what tools/t8/openmotor_run.py
             measured in the openMotor venv (logs/openmotor_raw.json)                               -> results/T21/openmotor.json
  report     metrics.json with the code hash, summary.md with one row per check
The page run (P1-P4) is tools/t21/e2e_T21.cjs (results/T21/ui.json). The source written is $ROCKET_T21_SOURCE ("laptop" from
run_T21.ps1); anything else never counts (verify_T21 T1), and runs smaller (3-DOF, one worker) unless $ROCKET_T21_FULL=1 asks for the
laptop's sizes (the rehearsal on GitHub Actions, ADR-021 decision 15). Each part runs on its own: a failing part is recorded with its error and
the others still run. Sizes are arguments, so the unit tests run the same code smaller. Z1 and D1 compare with the code before T21
(the parent of the commit "T21: checks") checked out as a git worktree.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T21"
LOGS = OUT / "logs"
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "tools"))
SOURCE = os.environ.get("ROCKET_T21_SOURCE", "dev")
FULL = SOURCE == "laptop" or os.environ.get("ROCKET_T21_FULL") == "1"      # 6-DOF and the worker pool, as the laptop run
OM_SOURCE = "laptop-openmotor" if SOURCE == "laptop" else f"{SOURCE}-openmotor"
RIC = ROOT / "engine" / "tests" / "data" / "ric"
EXAMPLE = ROOT / "examples" / "knsb-dual-deploy.rocketstudio"
SOBOL_N, SOBOL_SEEDS = 65536, (1, 2, 3, 4, 5)
LHS_NS, LHS_SEEDS = (10, 37, 100, 500, 1000), (1, 2, 3, 4, 5)
CORR_N, CORR_SEEDS = 1000, (1, 2, 3, 4, 5)
AUTOSTOP_CAP, AUTOSTOP_BANDS, AUTOSTOP_SEED = 5000, (0.005, 0.01), 7
MC06_N = 1000
TST08_N = 100
SENS_N = 64
OM_FILES = ("bates_knsb_erosion.ric", "finocyl_apcp_erosion.ric")


def _pool_size() -> int:
    """The app's pool size (physical cores); at least 2 away from the laptop, so that a pool is compared with one worker at all."""
    from rocketstudio.mc import runner
    n = runner.physical_cores()
    return n if SOURCE == "laptop" else max(2, n)


def code_hash() -> str:
    """Hash of everything T21's measured numbers depend on (verify_T21 H2). POSIX path order, LF."""
    pats = ["engine/rocketstudio/mc/*.py", "engine/rocketstudio/solid/*.py", "engine/rocketstudio/testdata/*.py", "engine/rocketstudio/api/t21.py",
            "engine/rocketstudio/api/t16.py", "engine/rocketstudio/api/t20.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/flight/*.py",
            "engine/rocketstudio/motors/*.py", "engine/requirements.txt", "validation/cases/V-MC-01/case.yaml", "validation/cases/V-SOL-12/case.yaml",
            "engine/tests/data/ric/*.ric", "examples/knsb-dual-deploy.rocketstudio", "engine/tests/unit/test_t21_*.py", "tools/run_T21.py",
            "tools/t21/*.py", "tools/t21/e2e_T21.cjs", "app/ui/shell/js/pages/mc*.js", "app/ui/shell/js/pages/solid_erosion.js",
            "app/ui/shell/js/pages/solid_define.js", "app/ui/shell/js/pages/testdata*.js", "app/ui/shell/js/nav.js"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _err(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:400]


def _part(name: str, fn, out: dict) -> None:
    t = time.perf_counter()
    print(f"-- {name}", flush=True)
    try:
        out[name] = fn()
    except Exception as exc:  # noqa: BLE001
        out[name] = {"error": _err(exc)}
        LOGS.mkdir(parents=True, exist_ok=True)
        (LOGS / f"error_{name}.txt").write_text(traceback.format_exc(), encoding="utf-8")
    print(f"   {time.perf_counter() - t:.1f} s{' ERROR ' + out[name]['error'] if isinstance(out[name], dict) and out[name].get('error') else ''}",
          flush=True)


def _canon(x) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=True, default=str)


# ----------------------------------------------------------------------------- E1: Ishigami (V-MC-01)

def p_sobol(n: int = SOBOL_N, seeds=SOBOL_SEEDS, bootstrap: int = 1000) -> dict:
    from rocketstudio.mc import sobol
    an = sobol.ishigami_analytic()
    rows = []
    for s in seeds:
        r = sobol.ishigami_run(n, s, bootstrap=bootstrap)
        rows.append({"seed": s, "S": r["S"], "ST": r["ST"], "S_ci": r["S_ci"], "ST_ci": r["ST_ci"], "level": r["level"], "bootstrap": r["bootstrap"],
                     "worst_abs": max(max(abs(a - b) for a, b in zip(r["S"], an["S"])), max(abs(a - b) for a, b in zip(r["ST"], an["ST"])))})
    return {"N": n, "evaluations_per_seed": n * 5, "estimators": sobol.ESTIMATORS, "analytic": {"S": an["S"], "ST": an["ST"]}, "rows": rows}


# ----------------------------------------------------------------------------- L1, C1: the design (MC-07)

def _rows(given: dict) -> list[dict]:
    from rocketstudio.mc import params as P
    off = {k: {"on": False} for k in P.IDS}
    off.update(given)
    return P.resolve(off, {})


LHS_GIVEN = {"wind_speed": {"on": True, "dist": "normal", "sd": 0.2, "mode": "per_layer"},
             "wind_direction": {"on": True, "dist": "normal", "sd": 10.0},
             "thrust_scale": {"on": True, "dist": "custom", "values": [0.95, 1.0, 1.05], "weights": [1, 2, 1]},
             "drag_scale": {"on": True, "dist": "normal", "sd": 0.6},
             "rail_inclination": {"on": True, "dist": "uniform", "half_range": 1.0},
             "chute_cd": {"on": True, "dist": "normal", "sd": 0.05}}
LHS_KIND = {"wind_speed": "per_layer", "wind_direction": "normal", "thrust_scale": "custom", "drag_scale": "truncated_factor",
            "rail_inclination": "uniform", "chute_cd": "per_device"}


def p_lhs(ns=LHS_NS, seeds=LHS_SEEDS) -> dict:
    import numpy as np
    from rocketstudio.mc import design as D
    rows = _rows(LHS_GIVEN)
    cases = []
    for n in ns:
        for s in seeds:
            cols, V, U = D.matrix(rows, s, n, 3, ["dev-a", "dev-b"], sampling_kind="lhs")
            ins = []
            for c, (pid, it, r) in enumerate(cols):
                su = np.floor(U[:, c] * n).astype(int)
                cu = np.bincount(np.clip(su, 0, n - 1), minlength=n)
                cont = r["dist"] in ("normal", "uniform")
                rec = {"id": D.col_key(pid, it), "kind": LHS_KIND[pid], "dist": r["dist"], "continuous": cont,
                       "u_one_per_stratum": bool(np.all(cu == 1)), "u_counts_bad": int(np.sum(cu != 1))}
                if cont:
                    sv = np.floor(D.cdf(r, V[:, c]) * n).astype(int)
                    cv = np.bincount(np.clip(sv, 0, n - 1), minlength=n)
                    rec["value_one_per_stratum"] = bool(np.all(cv == 1))
                    rec["value_counts_bad"] = int(np.sum(cv != 1))
                if pid == "drag_scale":
                    rec["truncated_share"] = float(D._ndtr((1e-3 - 1.0) / 0.6))
                ins.append(rec)
            cases.append({"N": n, "seed": s, "inputs": ins})
    return {"cases": cases, "rows": {k: v for k, v in LHS_GIVEN.items()}}


CORR_GIVEN = {"structure_mass": {"on": True, "dist": "normal", "sd": 0.05}, "structure_cg": {"on": True, "dist": "normal", "sd": 0.005},
              "thrust_scale": {"on": True, "dist": "normal", "sd": 0.02}, "burn_time": {"on": True, "dist": "uniform", "half_range": 0.05},
              "drag_scale": {"on": True, "dist": "normal", "sd": 0.05}, "rail_inclination": {"on": True, "dist": "normal", "sd": 0.5},
              "rail_heading": {"on": True, "dist": "custom", "values": [-4.0, -2.0, 0.0, 2.0, 4.0]}}
CORR_MATRICES = {"mass_cg": (["structure_mass", "structure_cg"], [[1.0, 0.8], [0.8, 1.0]]),
                 "motor_drag": (["thrust_scale", "burn_time", "drag_scale"], [[1.0, 0.5, -0.3], [0.5, 1.0, 0.2], [-0.3, 0.2, 1.0]]),
                 "rail": (["rail_inclination", "rail_heading"], [[1.0, -0.6], [-0.6, 1.0]])}
REFUSED = [("not_psd_triangle", ["structure_mass", "structure_cg", "thrust_scale"], [[1, 0.9, 0.9], [0.9, 1, -0.9], [0.9, -0.9, 1]], "MC_CORRELATION_NOT_PSD"),
           ("not_psd_all_negative", ["structure_mass", "structure_cg", "thrust_scale"], [[1, -0.6, -0.6], [-0.6, 1, -0.6], [-0.6, -0.6, 1]], "MC_CORRELATION_NOT_PSD"),
           ("not_psd_four", ["structure_mass", "structure_cg", "thrust_scale", "drag_scale"],
            [[1, 0.95, 0.95, 0.95], [0.95, 1, 0.95, -0.95], [0.95, 0.95, 1, 0.95], [0.95, -0.95, 0.95, 1]], "MC_CORRELATION_NOT_PSD"),
           ("asymmetric", ["structure_mass", "structure_cg"], [[1, 0.5], [0.4, 1]], "MC_CORRELATION_INVALID"),
           ("diagonal_not_one", ["structure_mass", "structure_cg"], [[2, 0.5], [0.5, 1]], "MC_CORRELATION_INVALID"),
           ("above_one", ["structure_mass", "structure_cg"], [[1, 1.2], [1.2, 1]], "MC_CORRELATION_INVALID"),
           ("unknown_input", ["structure_mass", "no_such_input"], [[1, 0.5], [0.5, 1]], "MC_CORRELATION_INVALID")]


def p_correlation(n: int = CORR_N, seeds=CORR_SEEDS) -> dict:
    import numpy as np
    from rocketstudio.mc import design as D
    rows = _rows(CORR_GIVEN)
    cases = []
    for name, (ids, R) in CORR_MATRICES.items():
        for samp in ("random", "lhs"):
            for s in seeds:
                cols, V, _ = D.matrix(rows, s, n, 1, [], sampling_kind=samp, corr={"ids": ids, "matrix": R})
                _, V0, _ = D.matrix(rows, s, n, 1, [], sampling_kind=samp, corr=None)
                keys = [D.col_key(p, it) for p, it, _ in cols]
                idx = [keys.index(i) for i in ids]
                A = D.spearman(V[:, idx])
                same = all(np.array_equal(np.sort(V[:, c]), np.sort(V0[:, c])) for c in range(V.shape[1]))
                cases.append({"matrix": name, "ids": ids, "sampling": samp, "seed": s, "N": n, "target": R, "achieved": A.tolist(),
                              "max_abs_err": float(max(abs(A[i][j] - R[i][j]) for i in range(len(ids)) for j in range(len(ids)) if i != j)),
                              "marginals_identical": bool(same)})
    refused = []
    cols = D.columns(rows, 1, [])
    for name, ids, M, want in REFUSED:
        try:
            D.validate({"ids": ids, "matrix": M}, cols)
            refused.append({"name": name, "expected": want, "code": None, "message": "accepted"})
        except D.DesignError as exc:
            refused.append({"name": name, "expected": want, "code": exc.code, "message": exc.message})
    return {"cases": cases, "refused": refused, "method": "Iman-Conover, van der Waerden scores, Cholesky correction, 2 sin(pi r/6)"}


# ----------------------------------------------------------------------------- the T16 test project

def _t16_project(engine: str, path: Path, mc: dict | None = None) -> Path:
    sys.path.insert(0, str(ROOT / "engine" / "tests" / "unit"))
    from t16_helpers import mc_project
    from rocketstudio.io import project_file
    p = mc_project(mc or {"runs": 40}, flight={"failure": {"enabled": False}, "engine": engine})
    path.write_text(project_file.dumps(p), encoding="utf-8")
    return path


class _Ctx:
    def __init__(self, runner_fn=None, workers=None):
        self.cancelled = False
        import threading
        self.mc_cancel = threading.Event()
        self.mc_runner, self.mc_workers = runner_fn, workers
        self.mc_previous, self.mc_previous_key, self.mc_previous_values = None, None, None

    def progress(self, f, m=""):
        pass

    def check_cancelled(self):
        pass


def _pool_runner(workers: int, folder: Path):
    from rocketstudio.mc import runner
    pool = runner.WorkerPool.dev(workers, folder)
    pool.warm()

    def run(case, todo, on_result, cancel):
        return pool.run(case, folder, todo, on_result, cancel)
    return pool, run


def _solve_mc(path: Path, mc: dict, workers: int = 1, folder: Path | None = None):
    """Solve the project's Monte Carlo with these inputs (1 worker: in this process; more: the warm pool). Its values."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.io import project_file
    p = project_file.loads(path.read_text(encoding="utf-8"))
    p.modules["mc"].inputs = copy.deepcopy(mc)
    pool = None
    if workers > 1:
        pool, fn = _pool_runner(workers, folder or Path(tempfile.mkdtemp()))
        ctx = _Ctx(fn, workers)
    else:
        ctx = _Ctx()
    try:
        pipeline.solve(p, "mc", registry=Registry.default(), ctx=ctx)
    finally:
        if pool is not None:
            pool.stop()
    r = p.results["mc"]
    if r.status != "solved":
        raise RuntimeError(f"Monte Carlo failed: {r.error}")
    return r.values, p


def _digest(v: dict) -> str:
    from rocketstudio.mc import module as M
    from rocketstudio.mc import runner
    return runner.digest(M.records_from_values(v))


# ----------------------------------------------------------------------------- A1: auto-stop (MC-09)

def p_autostop(cap: int = AUTOSTOP_CAP, bands=AUTOSTOP_BANDS, pool: int | None = None, never_cap: int = 300) -> dict:
    from rocketstudio.mc import runner
    tmp = Path(tempfile.mkdtemp())
    proj = _t16_project("3dof", tmp / "autostop.rocketstudio")
    pool = pool if pool is not None else (_pool_size() if FULL else 1)
    out = []
    for band in bands:
        for w in sorted({1, pool}):
            mc = {"runs": cap, "seed": AUTOSTOP_SEED, "auto_stop": {"on": True, "band": band}}
            v1, _ = _solve_mc(proj, mc, w, tmp / f"pool_{w}")
            v2, _ = _solve_mc(proj, mc, w, tmp / f"pool_{w}")
            a = v1.get("autostop") or {}
            conv = v1["convergence"]
            out.append({"seed": AUTOSTOP_SEED, "band": band, "workers": w, "window": a.get("window"), "min_runs": a.get("min_runs"), "cap": cap,
                        "convergence": {k: conv.get(k) for k in ("apogee_mean", "apogee_sd", "distance_mean", "distance_sd", "stop")},
                        "stop_k": a.get("k"), "stop_index": a.get("runs"), "runs_ok": v1["runs_ok"],
                        "runs_failed": v1["runs_done"] - v1["runs_ok"], "digest": _digest(v1), "repeat_digest": _digest(v2),
                        "repeat_stop_k": (v2.get("autostop") or {}).get("k"), "wall_s": v1["timing"]["wall_s"]})
            print(f"   band {band} workers {w}: stop k {a.get('k')} (run {a.get('runs')}), repeat {out[-1]['repeat_stop_k']}", flush=True)
    vn, _ = _solve_mc(proj, {"runs": never_cap, "seed": AUTOSTOP_SEED, "auto_stop": {"on": True, "band": 1e-6}})
    never = {"band": 1e-6, "cap": never_cap, "stop_k": (vn.get("autostop") or {}).get("k"), "runs_done": vn["runs_done"]}
    return {"engine": "3dof", "runs": out, "never": never, "pool": pool}


# ----------------------------------------------------------------------------- S1: sensitivity of the project's Monte Carlo (MC-04)

def p_sensitivity(n_base: int = SENS_N, engine: str | None = None, workers: int | None = None) -> dict:
    from rocketstudio.mc import runner
    tmp = Path(tempfile.mkdtemp())
    engine = engine or ("6dof" if FULL else "3dof")
    workers = workers if workers is not None else (_pool_size() if FULL else 1)
    proj = _t16_project(engine, tmp / "sens.rocketstudio")
    mc = {"runs": 20, "seed": 11, "sensitivity": {"on": True, "base_runs": n_base, "bootstrap": 1000}}
    v1, _ = _solve_mc(proj, mc, workers, tmp / "pool")
    v2, _ = _solve_mc(proj, mc, workers, tmp / "pool")
    s1, s2 = v1["sensitivity"], v2["sensitivity"]
    dispersed = sorted({"+".join(g) for g in s1["groups"]})
    return {"engine": engine, "workers": workers, "N": s1["N"], "runs": s1["runs_total"], "inputs": s1["inputs"], "dispersed_groups": dispersed,
            "dropped": s1["dropped"], "level": s1["level"], "bootstrap": s1["bootstrap"],
            "outputs": {o: {"rows": b.get("rows") or [], "sum_S": b.get("sum_S"), "sd": b.get("sd")} for o, b in s1["outputs"].items()},
            "digest": s1["digest"], "repeat_digest": s2["digest"]}


# ----------------------------------------------------------------------------- the KNSB example with a calibrated motor (MC-06, F1)

def _example():
    from rocketstudio.io import project_file
    return project_file.loads(EXAMPLE.read_text(encoding="utf-8"))


def _solid_inputs(p) -> dict:
    from rocketstudio.solid.module import SolidInputs
    return SolidInputs.model_validate(p.modules["solid"].inputs).model_dump(mode="python")


def _calibrated_project(engine: str, sigma_p: float = 0.002, noise: float = 0.005, seed: int = 21):
    """The KNSB example whose motor is calibrated to a synthetic static fire (TST-04/07) and the calibration applied as T20's apply
    does, plus a temperature sensitivity (sigma_p, our test input) so the grain-temperature row exists; the flight engine as asked.
    The static fire is T20's own synthetic generator (testdata.synth, the reduced-order BATES model) on this motor's grain, nozzle
    and combustion properties, with a KNSB-like law as one power law (7.6 mm/s at 4 MPa, n 0.3) and efficiencies 0.95 and 0.97:
    our synthetic data, nothing measured."""
    from rocketstudio.core import pipeline, schema
    from rocketstudio.core.modules import Registry
    from rocketstudio.testdata import synth
    reg = Registry.default()
    p = _example()
    p.modules["flight"].inputs = {**(p.modules["flight"].inputs or {}), "engine": engine, "failure": {"enabled": False}}
    pipeline.solve(p, "solid", registry=reg)
    sv = p.results["solid"].values
    si = _solid_inputs(p)
    seg = si["segments"][0]
    fixed = {"segments": len(si["segments"]), "outer_diameter_m": seg["outer_diameter_m"], "core_diameter_m": seg["core_diameter_m"],
             "segment_length_m": seg["length_m"], "density_kg_m3": si["propellant"]["density_kg_m3"],
             "throat_diameter_m": si["nozzle"]["throat_diameter_m"], "cstar_m_s": sv["thermo"]["cstar_m_s"],
             "cf": sv["nominal"]["cf_vac_delivered"]}
    truth = {"a": 7.95e-5, "n": 0.3, "eta_cstar": 0.95, "eta_cf": 0.97}         # 7.6 mm/s at 4 MPa, n 0.3
    rec, tr = synth.solid_record(params=truth, fixed=fixed, noise=noise, seed=seed)
    td = {"records": [{"id": "sf1", "name": "synthetic static fire (T20 generator on the KNSB motor, T21)", "channels": rec.channels,
                       "mapping": {"columns": {"time": {"column": "t"}}}, "motor": {"throat_diameter_m": fixed["throat_diameter_m"],
                                                                                  "propellant_mass_kg": tr["propellant_mass_kg"]},
                       "settings": {"filter": {"mode": "none"}, "despike": False, "tare": {"mode": "none"}}}],
          "active": "sf1", "calibration": {"record_id": "sf1", "model": "solid_bates", "fixed": fixed, "target": "solid"}}
    p.modules["test_data"] = schema.ModuleData(inputs=td)
    pipeline.solve(p, "test_data", registry=reg)
    cal = p.results["test_data"].values["calibration"]
    vals = {r["id"]: r["value"] for r in cal["parameters"]}
    si2 = copy.deepcopy(p.modules["solid"].inputs)
    pmax = float(sv["nominal"]["pc_max_Pa"])
    si2["propellant"]["burn_rate"] = {"ranges": [{"p_min_Pa": 0.0, "p_max_Pa": max(pmax * 3.0, 1e5), "a_m_s_Pa_n": float(vals["a"]), "n": float(vals["n"])}],
                                      "source": "calibrated to test record sf1 (run_T21 M6)", "sigma_p_per_K": sigma_p}
    if 0.0 < vals["eta_cstar"] <= 1.05:                     # as T20's apply: a value outside the input's range is not applied
        si2["propellant"]["combustion_efficiency"] = float(vals["eta_cstar"])
    if 0.0 < vals["eta_cf"] <= 1.0:
        si2["nozzle"]["efficiency"] = float(vals["eta_cf"])
    p.modules["solid"].inputs = si2
    return p, cal


def p_mc06(n: int = MC06_N, engine: str | None = None, workers: int | None = None) -> dict:
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.io import project_file
    from rocketstudio.mc import params as P
    from rocketstudio.mc import propulsion as PR
    from rocketstudio.mc import runner
    reg = Registry.default()
    engine = engine or ("6dof" if FULL else "3dof")
    workers = workers if workers is not None else (_pool_size() if FULL else 1)
    p, cal = _calibrated_project(engine)
    for m in ("solid", "motor_library", "design", "aero", "environment", "recovery", "flight"):
        pipeline.solve(p, m, registry=reg)
    tmp = Path(tempfile.mkdtemp())
    path = tmp / "mc06.rocketstudio"
    from rocketstudio.core import schema
    p.modules["mc"] = schema.ModuleData(inputs={"runs": 10})
    path.write_text(project_file.dumps(p), encoding="utf-8")
    off = {k: {"on": False} for k in P.IDS}
    mc_motor = {"runs": n, "seed": 5, "parameters": off, "propulsion": {"on": True}}
    v, pp = _solve_mc(path, mc_motor, workers, tmp / "pool")
    rows = (v.get("motor_rows") or {}).get("rows") or []
    on_rows = [r for r in rows if r.get("on")]
    # the linearised estimate: explicit runs of the same case
    from rocketstudio.mc import module as M
    from rocketstudio.core import state
    up = {d: pp.results[d].values for d in state.upstream_hashes(pp, "mc") if d in pp.results}
    up["_inputs"] = {"solid": state.normalised_inputs(pp, "solid")}
    case = M.build_case(up, M.McInputs.model_validate(mc_motor))
    plan = PR.linear_plan(on_rows)
    case["mc_design"] = {"kind": "explicit", "samples": plan}
    recs: dict[int, dict] = {}
    if workers > 1:
        pool, fn = _pool_runner(workers, tmp / "pool_lin")
        try:
            fn(case, list(range(len(plan))), lambda r: recs.__setitem__(int(r["index"]), r), None)
        finally:
            pool.stop()
    else:
        runner.run_serial(case, list(range(len(plan))), lambda r: recs.__setitem__(int(r["index"]), r))
    outs = [recs[i] for i in range(len(plan))]
    blk = (v.get("motor_rows") or {}).get("block")
    pearson = {"ids": blk["ids"], "matrix": blk["pearson"]} if blk else None
    motor_corr = pearson
    res = {}
    for o in ("apogee_agl_m", "max_speed_m_s", "landing_distance_m"):
        lin = PR.linearised(on_rows, outs, o, pearson)
        res[o] = {"sigma_mc": (v["stats"].get(o) or {}).get("sd"), "sigma_lin": lin.get("sigma"), "gradient": lin.get("gradient"),
                  "nominal": lin.get("nominal")}
    split_motor = {o: {"shares": b["shares"], "text": b.get("text"), "sd": b["sd"]} for o, b in (v.get("split") or {}).items()}
    mc_all = {"runs": n, "seed": 6, "propulsion": {"on": True}}
    va, _ = _solve_mc(path, mc_all, workers, tmp / "pool")
    split_all = {o: {"shares": b["shares"], "text": b.get("text"), "sd": b["sd"]} for o, b in (va.get("split") or {}).items()}
    return {"N": n, "engine": engine, "workers": workers, "only_motor_on": all(r["id"].startswith("motor_") for r in on_rows) and bool(on_rows),
            "motor_rows": [{"id": r["id"], "from": r["from"], "sd": r["sd"], "nominal": r.get("nominal"), "on": r["on"]} for r in rows],
            "correlation": motor_corr, "outputs": res, "split_motor_only": split_motor, "split_all": split_all,
            "calibration": [{k: x.get(k) for k in ("id", "value", "std_error")} for x in cal["parameters"]],
            "runs_ok": v["runs_ok"], "runs_ok_all": va["runs_ok"]}


# ----------------------------------------------------------------------------- F1: TST-08 on synthetic static fires

def p_tst08(n: int = TST08_N, coeff: float = 1e-10, noise_rel: float = 0.01, diameter_sd_m: float = 2e-5) -> dict:
    import numpy as np
    from rocketstudio.testdata import erosion as E, process
    p = _example()
    syn = E.synthetic(_solid_inputs(p), coeff)

    def fit(noise, dsd, seed):
        rec, pre, post = E.noisy_record(syn, noise_rel=noise, diameter_sd_m=dsd, seed=seed)
        pr = process.prepare(rec, {"filter": {"mode": "none"}, "despike": False, "tare": {"mode": "none"},
                                   "burn": {"channel": "pc", "start_s": float(syn["t_s"][0]), "end_s": float(syn["t_s"][-1])}})
        return E.fit(pr, pre, post, max(dsd, 1e-12), 0.0)
    nf = fit(0.0, 0.0, 0)
    inside, half, record = 0, [], None
    for s in range(1, n + 1):
        f = fit(noise_rel, diameter_sd_m, s)
        r = f["parameters"][0]
        inside += r["ci_low"] <= coeff <= r["ci_high"]
        half.append((r["ci_high"] - r["value"]) / abs(r["value"]))
        if s == 1:
            record = r
    return {"realisations": n, "level": 0.95, "coverage": inside / n, "noise_free_rel": abs(nf["value"] - coeff) / coeff,
            "median_half_width_rel": float(np.median(half)), "record": record, "coeff": coeff,
            "generator": (f"our solid solver (KNSB example motor) with the pressure-linked erosion coefficient {coeff:g} m/(s Pa): the full-resolution "
                          f"chamber-pressure trace from ignition to burn end, white noise {noise_rel:.0%} of the mean pressure, both throat "
                          f"diameters measured with sd {diameter_sd_m * 1e3:g} mm"),
            "samples": len(syn["t_s"]), "growth_m": syn["throat_post_m"] - syn["throat_pre_m"]}


# ----------------------------------------------------------------------------- Z1, D1: the code before T21

def base_commit() -> str:
    r = subprocess.run(["git", "-C", str(ROOT), "log", "--format=%H", "--grep=^T21: checks$", "-1"], capture_output=True, text=True)
    first = r.stdout.strip()
    if not first:
        raise RuntimeError("the commit 'T21: checks' was not found")
    r = subprocess.run(["git", "-C", str(ROOT), "rev-parse", f"{first}^"], capture_output=True, text=True)
    return r.stdout.strip()


def base_tree() -> tuple[str, Path]:
    c = base_commit()
    d = Path(tempfile.gettempdir()) / f"rs_T21_base_{c[:12]}"
    if not (d / "engine" / "rocketstudio").is_dir():
        subprocess.run(["git", "-C", str(ROOT), "worktree", "prune"], capture_output=True)
        r = subprocess.run(["git", "-C", str(ROOT), "worktree", "add", "--detach", "-f", str(d), c], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"git worktree add failed: {r.stderr[-300:]}")
    return c, d


def _dump(tree: Path, kind: str, arg: Path) -> dict:
    env = dict(os.environ, PYTHONPATH=str(tree / "engine"), MPLBACKEND="Agg", PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "t21" / "dump.py"), kind, str(arg)], capture_output=True, text=True, env=env,
                       cwd=str(tree), encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"dump {kind} in {tree.name}: {r.stderr[-400:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def zero_cases() -> list[dict]:
    from rocketstudio.solid import ric
    p = _example()
    knsb = p.modules["solid"].inputs
    hot = copy.deepcopy(knsb)
    hot["propellant"]["burn_rate"] = {"ranges": [{"p_min_Pa": 0.0, "p_max_Pa": 2e7, "a_m_s_Pa_n": 1.7146e-6, "n": 0.619}], "sigma_p_per_K": 0.002,
                                      "source": "run_T21 Z1 test law (single range, sigma_p set: hot and cold curves)"}
    cases = [{"name": "knsb_example", "inputs": knsb, "settings": {}}, {"name": "knsb_example_no_transients", "inputs": knsb, "settings": {"transients": False}},
             {"name": "knsb_hot_cold", "inputs": hot, "settings": {}}]
    for f in ("bates_knsb.ric", "moon_apcp.ric", "finocyl_apcp.ric", "star_apcp.ric"):
        r = ric.read((RIC / f).read_bytes(), f)
        cases.append({"name": f, "inputs": r["inputs"], "settings": dict(r["settings"], map_size=256)})
    return cases


def p_sol12_zero() -> dict:
    c, tree = base_tree()
    tmp = Path(tempfile.mkdtemp())
    cases = zero_cases()
    absent = tmp / "absent.json"
    absent.write_text(json.dumps(cases), encoding="utf-8")
    zero = []
    for cs in cases:
        z = copy.deepcopy(cs)
        z["inputs"]["nozzle"]["throat_erosion"] = {"material": "graphite", "model": "pressure", "rate": 0.0, "source": "Z1"}
        zero.append(z)
    zf = tmp / "zero.json"
    zf.write_text(json.dumps(zero), encoding="utf-8")
    base = _dump(tree, "solid", absent)
    now = _dump(ROOT, "solid", absent)
    nz = _dump(ROOT, "solid", zf)
    motors = [{"name": cs["name"], "base": base.get(cs["name"]), "absent": now.get(cs["name"]), "zero": nz.get(cs["name"])} for cs in cases]
    return {"base_commit": c, "motors": motors}


def p_sol12_constant(rate: float = 2e-4) -> dict:
    import numpy as np
    from rocketstudio.solid import ballistics, burnback, motor as SM, ric
    from rocketstudio.solid.module import SolidInputs
    p = _example()
    out = []
    r = ric.read((RIC / "bates_knsb.ric").read_bytes(), "bates_knsb.ric")
    for name, raw, settings in (("knsb_example", p.modules["solid"].inputs, {}), ("bates_knsb.ric", r["inputs"], dict(r["settings"], transients=False))):
        inp = SolidInputs.model_validate(raw)
        d = inp.model_dump(mode="python")
        d["segments"] = [s.geometry() for s in inp.segments]
        s = SM.settings_in_force(settings)
        geo = burnback.motor_geometry(d["segments"], map_size=s["map_size"], web_steps=s["web_steps"], backend=s["fmm_backend"],
                                      free_volume=float(d.get("free_volume_m3", 0.0)), contour_levels=s["contour_levels"])
        base = SM.simulate_all(d, geo, s)
        gas = base["gas"]
        d2 = copy.deepcopy(d)
        d2["nozzle"]["throat_erosion"] = {"material": "graphite", "model": "constant", "rate": rate, "source": "Z2"}
        er = SM.simulate_all(d2, geo, s, gas=gas)["runs"]["nominal"]
        ch = er.channels
        d0 = float(d["nozzle"]["throat_diameter_m"])
        ana = 0.25 * math.pi * (d0 + 2.0 * rate * ch["t_s"]) ** 2
        area_rel = np.abs(ch["throat_area_m2"] - ana) / ana
        kn_rel = np.abs(ch["kn"] - ch["burning_area_m2"] / ch["throat_area_m2"]) / np.maximum(np.abs(ch["kn"]), 1e-300)
        out.append({"name": name, "transients": bool(s["transients"]), "rate_m_s": rate, "steps": int(len(ch["t_s"])),
                    "area_max_rel": float(area_rel.max()), "kn_max_rel": float(kn_rel.max()),
                    "pc_max_eroded_Pa": float(er.summary["pc_max_Pa"]), "pc_max_uneroded_Pa": float(base["runs"]["nominal"].summary["pc_max_Pa"]),
                    "throat_growth_m": float(er.summary["throat_erosion"]["throat_growth_m"]),
                    "total_impulse_Ns": [float(base["runs"]["nominal"].summary["total_impulse_Ns"]), float(er.summary["total_impulse_Ns"])]})
    return {"motors": out}


def p_old_projects() -> dict:
    c, tree = base_tree()
    tmp = Path(tempfile.mkdtemp())
    projects = []
    engines = ("3dof", "6dof") if FULL else ("3dof",)
    for eng in engines:
        f = _t16_project(eng, tmp / f"t16_{eng}.rocketstudio", {"runs": 40})
        b, n = _dump(tree, "mc", f), _dump(ROOT, "mc", f)
        projects.append({"name": f"t16_dual_deploy_{eng}", "engine": eng, "base_digest": b.get("digest"), "now_digest": n.get("digest"),
                         "base_stats": b.get("stats"), "now_stats": n.get("stats"), "apogee_mean": [b.get("apogee_mean"), n.get("apogee_mean")],
                         "error": b.get("error") or n.get("error")})
    from rocketstudio.mc.module import McInputs
    m = McInputs()
    return {"base_commit": c, "projects": projects, "defaults": {"sampling": m.sampling or "random", "correlation": m.correlation, "auto_stop": m.auto_stop}}


# ----------------------------------------------------------------------------- M1: module and API

def trace(curves: dict) -> dict:
    """A record's channels from a solved motor's stored curves: time strictly increasing (the stored 9-digit times can repeat)."""
    import numpy as np
    t = np.asarray(curves["t_s"], float)
    keep = np.concatenate([[True], np.diff(t) > 0])
    return {"time": t[keep].tolist(), "pc": np.asarray(curves["pc_Pa"], float)[keep].tolist(),
            "thrust": np.asarray(curves["thrust_amb_N"], float)[keep].tolist()}


def p_module(eng_so_far: dict) -> dict:
    from rocketstudio.core import pipeline, schema, state
    from rocketstudio.mc.module import McInputs
    from rocketstudio.solid import ric
    res = {}
    sens = eng_so_far.get("sensitivity") or {}
    res["sensitivity_in_result"] = bool(sens.get("outputs")) and not sens.get("error")
    m6 = eng_so_far.get("mc06") or {}
    res["split_in_result"] = bool(m6.get("split_all")) and not m6.get("error")
    res["motor_rows_from_test_data"] = any(r.get("from") == "test_data" for r in m6.get("motor_rows") or [])
    a1 = eng_so_far.get("autostop") or {}
    res["autostop_in_result"] = any(r.get("stop_k") for r in a1.get("runs") or [])
    tmp = Path(tempfile.mkdtemp())
    proj = _t16_project("3dof", tmp / "m1.rocketstudio")
    v, _ = _solve_mc(proj, {"runs": 12, "sampling": "lhs"})
    res["lhs_selectable"] = (v.get("mc_design") or {}).get("sampling") == "lhs"
    v0, _ = _solve_mc(proj, {"runs": 12})
    res["random_default"] = McInputs().sampling is None and "mc_design" not in v0
    r = ric.read((RIC / "bates_knsb_erosion.ric").read_bytes(), "bates_knsb_erosion.ric")
    res["ric_erosion_imported"] = (r["inputs"]["nozzle"].get("throat_erosion") or {}).get("rate") == 1e-10
    # the erosion fit through the pipeline, then apply and undo through the sidecar
    p = _example()
    pipeline.solve(p, "solid")
    sv = p.results["solid"].values
    import numpy as np
    cur = sv["nominal"]["curves"]
    td = {"records": [{"id": "e1", "name": "erosion test", "channels": trace(cur),
                       "mapping": {"columns": {"time": {"column": "t"}}}, "settings": {"filter": {"mode": "none"}, "despike": False}}],
          "active": "e1", "erosion": {"record_id": "e1", "throat_pre_m": 0.0079, "throat_post_m": 0.0082, "diameter_sd_m": 2e-5}}
    p.modules["test_data"] = schema.ModuleData(inputs=td)
    pipeline.solve(p, "test_data")
    ev = p.results["test_data"].values.get("erosion") or {}
    res["erosion_fit_in_result"] = bool(ev.get("parameters")) and any(u.get("id") == "erosion_coeff" for u in p.results["test_data"].values["uncertainty"])
    p.modules["test_data"].inputs["erosion"]["throat_post_m"] = 0.0083
    res["erosion_stale_on_change"] = state.status(p, "test_data") == "stale"
    p.modules["test_data"].inputs["erosion"]["throat_post_m"] = 0.0082
    res.update(_api_checks(p, td))
    del np
    return res


def _api_checks(p, td) -> dict:
    sys.path.insert(0, str(ROOT / "engine" / "tests" / "unit"))
    from t6_helpers import req, start, stop
    from t7_helpers import DownEngines
    out = {}
    with tempfile.TemporaryDirectory() as tdir:
        os.environ["ROCKETSTUDIO_USER_DATA"] = str(Path(tdir) / "user")
        httpd, sc, _ = start(Path(tdir), engines=DownEngines())
        try:
            port = httpd.server_port
            req(port, "POST", "/v1/project/new", {"name": "t21"})
            req(port, "POST", "/v1/project/inputs", {"module": "solid", "inputs": p.modules["solid"].inputs})
            req(port, "POST", "/v1/project/inputs", {"module": "test_data", "inputs": td})
            st, body = req(port, "POST", "/v1/mc/correlation/check", {"ids": ["structure_mass", "structure_cg", "thrust_scale"],
                                                                     "matrix": [[1, 0.9, 0.9], [0.9, 1, -0.9], [0.9, -0.9, 1]]})
            out["correlation_error_via_api"] = st == 422 and (body or {}).get("code") == "MC_CORRELATION_NOT_PSD"
            out["correlation_error_body"] = body
            from rocketstudio.api.worker import pipeline_solve
            r = pipeline_solve({"document": sc.session.document(), "module": "test_data", "use_cache": False, "force": True, "store": None,
                                "settings": None}, None, None)
            sc.session.merge_solved(r["document"], ["test_data"])
            before = req(port, "GET", "/v1/project/status")[1].get("revision")
            sb = sc.session.module("solid")["inputs"]
            st, body = req(port, "POST", "/v1/testdata/apply-erosion", {})
            sa = sc.session.module("solid")["inputs"]
            after = req(port, "GET", "/v1/project/status")[1].get("revision")
            out["apply_status"] = st
            out["apply_body"] = {k: (body or {}).get(k) for k in ("code", "message", "why", "rate")}
            out["erosion_apply_one_undo"] = (st == 200 and (sa.get("nozzle") or {}).get("throat_erosion", {}).get("rate", 0) > 0 and sa != sb
                                             and (after - before == 1 if isinstance(after, int) and isinstance(before, int) else True))
            req(port, "POST", "/v1/project/undo", {})
            out["erosion_undo_restores"] = sc.session.module("solid")["inputs"] == sb
        finally:
            stop(httpd)
    return out


# ----------------------------------------------------------------------------- stages

def load(rel: str):
    p = OUT / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


def stage_engine(only: list[str] | None = None) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    eng: dict = load("engine.json") if only else None
    if not eng or eng.get("source") != SOURCE:
        eng = {}
    eng.update({"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S")})
    parts = (("sobol_ishigami", p_sobol), ("lhs", p_lhs), ("correlation", p_correlation), ("tst08", p_tst08), ("sol12_constant", p_sol12_constant),
             ("sol12_zero", p_sol12_zero), ("old_projects", p_old_projects), ("autostop", p_autostop), ("sensitivity", p_sensitivity),
             ("mc06", p_mc06), ("module", lambda: p_module(eng)))
    for name, fn in parts:
        if only and name not in only:
            continue
        _part(name, fn, eng)
        (OUT / "engine.json").write_text(json.dumps(eng, indent=1, default=str, allow_nan=True) + "\n", encoding="utf-8")
    return 0


def stage_openmotor() -> int:
    """Join openMotor's numbers for the erosion motors (tools/t8/openmotor_run.py, logs/openmotor_raw.json) with ours, like with like as
    run_T8 does (divergence 0 in both, openMotor's fixed thrust factors as our nozzle efficiency, classic quasi-steady, openMotor's
    burnout threshold and map size), with openMotor's erosion coefficient imported into SOL-12 (pressure model)."""
    from rocketstudio.solid import checks, ric
    raw = load("logs/openmotor_raw.json")
    if not raw:
        print("logs/openmotor_raw.json missing: run tools/t8/openmotor_run.py in the openMotor venv first (run_T21.ps1 -Stage openmotor)")
        return 1
    motors = []
    for om in raw["motors"]:
        r = ric.read((RIC / om["file"]).read_bytes(), om["file"])
        inp = r["inputs"]
        inp["nozzle"]["half_angle_rad"] = 0.0
        inp["nozzle"]["efficiency"] = om["factors"]["delivered_factor"]
        settings = dict(r["settings"], transients=False)
        v = checks.solve(inp, settings).values["nominal"]
        te = v.get("throat_erosion") or {}
        ours = {"pc_max_Pa": v["pc_max_Pa"], "it_Ns": v["total_impulse_Ns"], "burn_time_s": v["burn_time_s"],
                "propellant_mass_kg": v["propellant_mass_kg"], "isp_s": v["isp_s"], "throat_growth_m": te.get("throat_growth_m")}
        rel = {k: abs(ours[k] - om[k]) / abs(om[k]) for k in ("pc_max_Pa", "it_Ns", "burn_time_s", "propellant_mass_kg")}
        motors.append({"name": om["file"], "erosion_coeff_m_s_Pa": (inp["nozzle"].get("throat_erosion") or {}).get("rate"), "ours": ours,
                       "openmotor": {k: om[k] for k in ("pc_max_Pa", "it_Ns", "burn_time_s", "propellant_mass_kg", "isp_s")},
                       "rel": rel, "openmotor_errors": om["errors"], "factors": om["factors"], "settings": settings})
        print(f"{om['file']}: Pc,max {rel['pc_max_Pa']:.2%}, It {rel['it_Ns']:.2%}, burn time {rel['burn_time_s']:.2%}")
    doc = {"source": OM_SOURCE, "openmotor_commit": raw["openmotor_commit"], "openmotor_python": raw.get("python"), "bundled": False,
           "method": stage_openmotor.__doc__.split("\n\n")[0].replace("\n    ", " "), "motors": motors}
    (OUT / "openmotor.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return 0


def stage_env() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    from importlib.metadata import version
    env = {"source": SOURCE, "python": sys.version.split()[0]}
    for d in ("rocketpy", "cea", "numpy", "scipy", "pydantic", "scikit-fmm", "CoolProp"):
        try:
            env[d] = version(d)
        except Exception:  # noqa: BLE001
            env[d] = None
    (OUT / "env.json").write_text(json.dumps(env, indent=1) + "\n", encoding="utf-8")
    return 0


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items() if k not in ("convergence", "record", "cases", "inputs", "rows", "achieved", "target")}
    if isinstance(v, list) and len(v) > 40:
        return f"[{len(v)} items]"
    return v


def stage_report() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "engine": _slim(load("engine.json") or {}),
         "openmotor": _slim(load("openmotor.json") or {})}
    ui = load("ui.json") or {}
    m["ui"] = {k: ui.get(k) for k in ("source", "console_errors", "external_requests", "page_switch", "contrast")}
    (OUT / "metrics.json").write_text(json.dumps(m, indent=1, default=str) + "\n", encoding="utf-8")
    try:
        import verify_T21 as V
        lines = ["# T21 results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
        eng, om, mm = load("engine.json"), load("openmotor.json"), load("metrics.json")
        for label, fn in V.checks(eng, om, ui or None, mm):
            if label.startswith("U1"):
                continue
            try:
                ok, msg = fn()
            except Exception as exc:  # noqa: BLE001
                ok, msg = False, f"crashed: {exc}"
            lines.append(f"| {label} | {'PASS' if ok else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
        (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        (OUT / "summary.md").write_text(f"# T21 results\n\nsummary not written: {exc}\n", encoding="utf-8")
    return 0


def stage_e2edata() -> int:
    """Inputs for the page run (tools/t21/e2e_T21.cjs), written to logs/e2e_inputs.json: the KNSB example's synthetic static fire
    (T20's generator, as M6 uses it; our synthetic data, nothing measured) as Test Data inputs with the calibration set up, and the
    throat diameters the erosion fit is given (a growth of 0.30 mm that we choose, 20 um measurement uncertainty). The page run
    opens the same example in the installed app, so the record matches its motor."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.testdata import synth
    LOGS.mkdir(parents=True, exist_ok=True)
    p = _example()
    pipeline.solve(p, "solid", registry=Registry.default())
    sv = p.results["solid"].values
    si = _solid_inputs(p)
    seg = si["segments"][0]
    fixed = {"segments": len(si["segments"]), "outer_diameter_m": seg["outer_diameter_m"], "core_diameter_m": seg["core_diameter_m"],
             "segment_length_m": seg["length_m"], "density_kg_m3": si["propellant"]["density_kg_m3"],
             "throat_diameter_m": si["nozzle"]["throat_diameter_m"], "cstar_m_s": sv["thermo"]["cstar_m_s"],
             "cf": sv["nominal"]["cf_vac_delivered"]}
    rec, tr = synth.solid_record(params={"a": 7.95e-5, "n": 0.3, "eta_cstar": 0.95, "eta_cf": 0.97}, fixed=fixed, noise=0.005, seed=21)
    r9 = lambda xs: [float(f"{x:.9g}") for x in xs]
    td = {"records": [{"id": "sf1", "name": "synthetic static fire (T20 generator on the KNSB motor, T21 page run)",
                       "channels": {k: r9(v) for k, v in rec.channels.items()}, "mapping": {"columns": {"time": {"column": "t"}}},
                       "motor": {"throat_diameter_m": fixed["throat_diameter_m"], "propellant_mass_kg": tr["propellant_mass_kg"]},
                       "settings": {"filter": {"mode": "none"}, "despike": False, "tare": {"mode": "none"}}}],
          "active": "sf1", "calibration": {"record_id": "sf1", "model": "solid_bates", "fixed": fixed, "target": "solid"}}
    dt = fixed["throat_diameter_m"]
    out = {"example": "knsb-dual-deploy", "test_data": td, "erosion": {"record_id": "sf1", "throat_pre_m": dt, "throat_post_m": dt + 3.0e-4,
                                                                         "diameter_sd_m": 2.0e-5, "pressure_cal_rel": 0.01, "level": 0.95},
           "code_hash": code_hash(), "note": "synthetic inputs for the page run; not a measurement"}
    (LOGS / "e2e_inputs.json").write_text(json.dumps(out) + "\n", encoding="utf-8")
    print(f"e2e inputs: {len(td['records'][0]['channels']['time'])} samples -> {LOGS / 'e2e_inputs.json'}")
    return 0


def stage_golden() -> int:
    """V-SOL-12 in the golden harness (QA-01; solid.erosion.golden_run): its golden seeded once on the laptop (as run_T19 seeds the
    V-HYB goldens), before run_T8's golden part runs every V-SOL case (verify_T8 A1)."""
    import subprocess
    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    out = LOGS / "golden_run.json"
    r = subprocess.run([sys.executable, "-m", "rocketstudio", "golden", "run", "--only", "V-SOL-12", "--seed-missing", "--out", str(out), "--json"],
                       cwd=str(ROOT), env=dict(os.environ, PYTHONPATH=str(ROOT / "engine")), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    (LOGS / "golden_run.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
    try:
        g = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        g = {"cases": [], "error": (r.stdout + r.stderr)[-600:]}
    cases = [c for c in g.get("cases") or [] if c.get("id") == "V-SOL-12"]
    (OUT / "golden.json").write_text(json.dumps({"source": SOURCE, "exit_code": r.returncode, "cases": cases, "error": g.get("error")},
                                                indent=1, default=str) + "\n", encoding="utf-8")
    print(f"golden: V-SOL-12 {[(c.get('reference') or {}).get('status') for c in cases]}, golden {[(c.get('golden') or {}).get('status') for c in cases]}, exit {r.returncode}")
    return 0 if r.returncode == 0 and cases and cases[0].get("ran") else 1


def main(argv: list[str]) -> int:
    if argv and argv[0] == "engine":
        return stage_engine(argv[1:] or None)
    stages = {"env": stage_env, "golden": stage_golden, "openmotor": stage_openmotor, "report": stage_report, "e2edata": stage_e2edata}
    if len(argv) != 1 or argv[0] not in stages:
        print("usage: run_T21.py env|golden|engine [part ...]|openmotor|e2edata|report")
        return 2
    return stages[argv[0]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
