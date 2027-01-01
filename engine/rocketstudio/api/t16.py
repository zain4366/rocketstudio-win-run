"""Sidecar side of the Monte Carlo page (T16; UI_SPEC 5.13 UX-MC1, UX-MC2, UX-MC3; 4 UX-C19; MC-01, MC-02, MC-03, MC-05, MC-08;
FLT-17 and FLT-18 on the landing map and the ceiling line; PLAN 8.9).

Every number the page shows is the Monte Carlo module's solved result (rocketstudio.mc.module through the pipeline, job mc.run
in this process, the runs on the warm worker pool) or, for the launch-field check, its evaluation when read
(rocketstudio.mc.module.field_check), so drawing a field stales nothing. The page computes nothing.

The pool (PLAN 8.9): `McPool` keeps the physical cores' number of flight engine workers (the same executable and environment
as the flight engine, `--worker flight`), started and warmed (one short flight each) the first time the page opens, reused by
every Monte Carlo, stopped after MC_IDLE_S without one or when the app closes. One run per request; a run that does not answer
in time is stopped by the watchdog and reported (rocketstudio.mc.runner). Cancel keeps every finished run in the result, which
then says it is incomplete; Resume (or any later run of the same case) flies only the missing runs.

Routes (SI; errors {code, message, why, fix, field})
  GET  /v1/mc/state     status (Solved / Stale / Unsolved, why), the inputs and the resolved stochastic-input table (nominal
                        values from the solved project), presets, the pool, the result without its run columns (statistics,
                        ellipses, histograms, convergence, the nominal track and failure-mode impact points, the landing points),
                        the launch field and its check, the ceiling line, the running job; why the page is empty
  POST /v1/mc/inputs    {inputs}: modules.mc.inputs (McInputs), one undo step
  POST /v1/mc/field     {boundary: [[m East, m North], ...] | null, ellipse?}: the launch field (environment site), one undo step;
                        stales nothing (read-time check)
  POST /v1/mc/run       {resume?}: creates the missing inputs (one undo step), then 202 {job_id} (job mc.run)
  GET  /v1/mc/live      ?since=k: the running job's progress (runs done, failed, ETA) and the landing points from k on
  POST /v1/mc/runs      {offset, limit}: rows of the runs table (index, seed, draws, outputs, status)
  GET  /v1/mc/pool      the pool's state; POST /v1/mc/pool {warm: true}: start and warm it in the background
"""

from __future__ import annotations

import copy
import logging
import math
import os
import threading
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .t14 import _clean, _design, _limits, _parse, _session_err
from .ui_routes import RouteError

log = logging.getLogger("rocketstudio.api.t16")
MC_IDLE_S = 1800.0
UP = ("design", "motor_library", "aero", "environment", "recovery", "flight")


# ----------------------------------------------------------------------------- the pool

class McPool:
    """PLAN 8.9's persistent warm pool for the sidecar (see the module text)."""

    def __init__(self, sc: Any):
        self.sc = sc
        self.lock = threading.Lock()
        self.pool = None
        self.state = "cold"
        self.error: str | None = None
        self.timer: threading.Timer | None = None
        self.warm_thread: threading.Thread | None = None
        self.last_warm_s: float | None = None

    def _folder(self) -> Path:
        ld = getattr(self.sc, "log_dir", None)
        return Path(ld) if ld else Path(os.environ.get("TEMP") or "/tmp") / "rocketstudio_mc"

    def _make_pool(self, n: int):
        from ..mc import runner
        from .engines import EngineProcess
        tmpl = (getattr(self.sc.engines, "engines", None) or {}).get("flight") if self.sc.engines is not None else None
        if isinstance(tmpl, EngineProcess):
            folder = Path(tmpl.log_path).parent if tmpl.log_path else self._folder()

            def make(k: int):
                return EngineProcess(f"mc{k + 1}", tmpl.argv, env=tmpl.env, cwd=tmpl.cwd, log_path=folder / f"engine_mc{k + 1}.log",
                                     ready_timeout=max(tmpl.ready_timeout, 300.0), default_timeout=runner.WATCHDOG_FIRST_S,
                                     max_restarts=1000)
            return runner.WorkerPool(make, n)
        return runner.WorkerPool.dev(n, self._folder())

    def size(self, want: int | None = None) -> int:
        from ..mc.runner import physical_cores
        return int(want) if want else physical_cores()

    def get(self, n: int):
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            if self.pool is None:
                self.pool = self._make_pool(n)
            elif self.pool.n != n:
                self.pool.resize(n)
            return self.pool

    def warm_async(self, n: int | None = None) -> None:
        """Start and warm the pool in the background (the page calls this when it opens)."""
        n = self.size(n)
        with self.lock:
            if self.warm_thread is not None and self.warm_thread.is_alive():
                return
            if self.pool is not None and self.state == "warm" and self.pool.n == n and self.pool.ready() == n:
                return
        pool = self.get(n)

        def go():
            self.state = "warming"
            t0 = time.perf_counter()
            try:
                info = pool.warm()
                bad = [i for i in info if not isinstance(i, dict) or i.get("error")]
                self.state, self.error = ("warm", None) if not bad else ("error", str(bad[0])[:300])
            except Exception as exc:  # noqa: BLE001 - shown on the page; the Monte Carlo can still run
                self.state, self.error = "error", f"{type(exc).__name__}: {exc}"
            self.last_warm_s = time.perf_counter() - t0
            self.idle()
        self.warm_thread = threading.Thread(target=go, daemon=True, name="mc-pool-warm")
        self.warm_thread.start()

    def idle(self) -> None:
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
            self.timer = threading.Timer(MC_IDLE_S, self.stop)
            self.timer.daemon = True
            self.timer.start()

    def stop(self) -> None:
        with self.lock:
            p, self.pool = self.pool, None
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            self.state = "cold"
        if p is not None:
            p.stop()

    def status(self) -> dict:
        from ..mc.runner import physical_cores
        p = self.pool
        return {"state": self.state, "workers": p.n if p else 0, "ready": p.ready() if p else 0, "physical_cores": physical_cores(),
                "warm_s": self.last_warm_s, "error": self.error, "pids": p.pids() if p else []}


def pool_of(sc: Any) -> McPool:
    p = getattr(sc, "mc_pool", None)
    if p is None:
        p = McPool(sc)
        sc.mc_pool = p
    return p


def stop(sc: Any) -> None:
    p = getattr(sc, "mc_pool", None)
    if p is not None:
        p.stop()


# ----------------------------------------------------------------------------- the job

class _Live:
    def __init__(self, job_id: str, total: int, workers: int, state: str = "running"):
        self.job_id, self.total, self.workers = job_id, total, workers
        self.lock = threading.Lock()
        self.points: list = []
        self.done = self.ok = self.failed = 0
        self.t0 = time.perf_counter()
        self.reused = 0
        self.state = state                  # preparing (the flight first) | running | finished

    def add(self, rec: dict, k: int, n: int | None = None) -> None:
        with self.lock:
            self.done = k
            if rec.get("ok"):
                self.ok += 1
                o = rec.get("out") or {}
                if o.get("landing_x_m") is not None and o.get("landing_y_m") is not None:
                    self.points.append([int(rec["index"]), float(o["landing_x_m"]), float(o["landing_y_m"])])
            else:
                self.failed += 1

    def view(self, since: int) -> dict:
        with self.lock:
            el = time.perf_counter() - self.t0
            fresh = self.done - self.reused
            eta = el / fresh * (self.total - self.done) if fresh > 0 and self.done < self.total else None
            return {"job_id": self.job_id, "state": self.state, "done": self.done, "total": self.total, "ok": self.ok, "failed": self.failed,
                    "elapsed_s": el, "eta_s": eta, "workers": self.workers, "points": self.points[since:], "next": len(self.points),
                    "message": getattr(self, "message", "")}


def _upstream_solved(proj, reg) -> bool:
    from ..core import state
    return all(m in proj.modules and state.status(proj, m, reg) == "solved" for m in UP)


def attach_pool(sc: Any, ctx: Any, inp: Any) -> _Live:
    """Gives a Monte Carlo solve (rocketstudio.mc.module.solve) this process's warm worker pool and a live view of its runs. T31: a stored Monte Carlo that is run again uses it too."""
    mp = pool_of(sc)
    n_workers = mp.size(inp.workers)
    pool = mp.get(n_workers)
    live = _Live(ctx.job_id, int(inp.runs), n_workers)
    sc.mc_live = live                       # replaces the "preparing" buffer the run route made for this job
    cancel = threading.Event()
    ctx.on_cancel(cancel.set)
    folder = mp._folder()

    def run(case, todo, on_result, cancel_ev):
        rows = (case.get("flight_inputs") or {}).get("plugins")
        if rows:                                                        # T32a (FLT-16): workers of their own, made for this Monte Carlo and thrown away after it
            from ..plugins.process import Pool
            with Pool(sc, rows, n_workers, folder) as own:
                return own.run(case, folder, todo, on_result, cancel_ev)
        mp.state = "running"
        try:
            return pool.run(case, folder, todo, on_result, cancel_ev)
        finally:
            mp.state = "warm"
            mp.idle()
    ctx.mc_runner = run
    ctx.mc_cancel = cancel
    ctx.mc_workers = n_workers
    ctx.mc_on_result = live.add
    return live


def run_job(sc: Any, ctx: Any, resume: bool = False) -> dict:
    """MC-02: the Monte Carlo of the open project: the flight (and what it reads) solved first in the flight engine if needed,
    then the runs on the warm pool, the result merged into the session (also after a cancel: the finished runs are kept)."""
    from ..core import pipeline, state
    from ..core.modules import Registry
    from ..io import project_file
    from ..mc import module as M
    from .ui_routes import make_solve_job
    reg = Registry.default()
    proj = project_file.loads(sc.session.document())
    from ..plugins import process as plugin_process
    if plugin_process.plugin_rows(proj):                            # T32a: switched off, not trusted or changed: said before anything flies
        plugin_process.config_of(sc, plugin_process.plugin_rows(proj))
    for extra in [m for m in reg.deps_of(proj, "mc") if m not in UP and m in proj.modules]:     # T21 (MC-06): test data, solid
        if state.status(proj, extra, reg) != "solved":
            make_solve_job(sc)(ctx, module=extra)
            ctx.check_cancelled()
            proj = project_file.loads(sc.session.document())
    if not _upstream_solved(proj, reg):
        ctx.progress(0.01, "flying the nominal flight first")
        if getattr(sc, "mc_live", None) is not None and sc.mc_live.job_id == ctx.job_id:
            sc.mc_live.message = "flying the nominal flight first"
        make_solve_job(sc)(ctx, module="flight")
        ctx.check_cancelled()
        proj = project_file.loads(sc.session.document())
        if not _upstream_solved(proj, reg):
            bad = [m for m in UP if state.status(proj, m, reg) != "solved"]
            from .engines import EngineError
            raise EngineError("UPSTREAM_NOT_SOLVED", f"{', '.join(bad)} could not be solved", fix="open the Flight page and run the flight",
                              field=bad[0] if bad else "flight")
    inp = M.McInputs.model_validate(proj.modules["mc"].inputs or {})
    prev_v = proj.results["mc"].values if "mc" in proj.results and proj.results["mc"].status == "solved" else None
    live = attach_pool(sc, ctx, inp)
    ctx.mc_previous = M.records_from_values(prev_v) if prev_v else {}
    ctx.mc_previous_key = (prev_v or {}).get("case_key")
    ctx.mc_previous_values = prev_v                                 # T21: the sensitivity's runs are reused by their own key
    live.reused = len([i for i in ctx.mc_previous if i < inp.runs]) if ctx.mc_previous else 0
    from .t31 import history
    try:
        with history(sc) as store:                                  # T31 (EXP-01): every Monte Carlo is in the history of runs
            outs = pipeline.solve(proj, "mc", registry=reg, store=store, use_cache=False, force=True, upstream=False, ctx=ctx)
    finally:
        live.state = "finished"
    sc.session.merge_solved(project_file.dumps(proj), ["mc"])
    v = proj.results["mc"].values if "mc" in proj.results else {}
    ctx.progress(1.0, "results merged")
    return {"outcomes": [o.as_dict() for o in outs], "runs_done": v.get("runs_done"), "runs_ok": v.get("runs_ok"),
            "complete": v.get("complete"), "states": state.statuses(proj)}


def job_kinds(sc: Any) -> dict:
    def validate(params: dict) -> dict:
        return {"resume": bool((params or {}).get("resume", False))}

    def job(ctx, resume: bool = False) -> dict:
        return run_job(sc, ctx, resume)
    return {"mc.run": (validate, job)}


# ----------------------------------------------------------------------------- routes

def _view(values: dict | None) -> dict | None:
    """The result as the page needs it: without the run columns (the runs table pages them), with the landing points."""
    if not values or "stats" not in values:
        return None
    out = {k: copy.deepcopy(v) for k, v in values.items() if k != "runs"}
    R = values.get("runs") or {}
    xs, ys = (R.get("out") or {}).get("landing_x_m") or [], (R.get("out") or {}).get("landing_y_m") or []
    out["points"] = [[i, x, y] for i, ok, x, y in zip(R.get("index") or [], R.get("ok") or [], xs, ys) if ok and x is not None and y is not None]
    return out


def _ground(view: dict | None, field: list | None, nominal: dict | None = None) -> dict:
    """UX-MP1 for the landing map: the extent (farthest point, ellipse, track, impact point or field corner from the pad) and the
    range-ring spacing (T15's rule)."""
    from .t15 import ring_step
    pts: list = []
    v = view or {}
    pts += [(p[1], p[2]) for p in v.get("points") or []]
    for e in ((v.get("landing") or {}).get("ellipses") or []):
        pts += [tuple(q) for q in e.get("polygon") or []]
    nom = v.get("nominal") or nominal or {}
    pts += [tuple(q) for q in nom.get("track") or []]
    for m in nom.get("failure") or []:
        for k in ("impact_6dof_m", "impact_3dof_m"):
            if m.get(k):
                pts.append(tuple(m[k]))
    pts += [tuple(q) for q in field or []]
    ext = max([math.hypot(float(x), float(y)) for x, y in pts if x is not None and y is not None] + [50.0])
    return {"extent_m": ext, "ring_step_m": ring_step(ext), "north_up": True, "background": None,
            "background_note": "offline grid: no map is downloaded"}


def _env_inputs(sc: Any) -> dict:
    return copy.deepcopy(sc.session.inputs_of("environment") or {})


def _field(sc: Any) -> tuple[list | None, str]:
    site = (_env_inputs(sc).get("site") or {})
    return site.get("field_boundary_m"), site.get("field_ellipse") or "3sigma"


def _resolved_table(sc: Any, inputs: dict | None) -> dict:
    """The stochastic-input table with each parameter's nominal value from the solved project (when solved)."""
    from ..mc import module as M
    from ..mc import params as P
    try:
        inp = M.McInputs.model_validate(inputs or {})
    except ValidationError:
        inp = M.McInputs()
    given = {k: v.model_dump(mode="python") for k, v in (inp.parameters or {}).items()}

    def pick(values, rstatus, status, why, error):
        return values if rstatus == "solved" else None
    up = {m: sc.session.peek(m, pick) for m in UP}
    nominal = {}
    if all(up.get(m) is not None for m in ("design", "motor_library", "environment", "flight")):
        try:
            nominal = M.nominal_of(up["design"]["design"], up["motor_library"], up["environment"], up["flight"])
        except Exception:  # noqa: BLE001 - the table still shows the spreads
            nominal = {}
    rows = P.resolve(given, nominal)
    for r in rows:
        r["spread"] = P.spread_text(r)
        r["given"] = sorted((given.get(r["id"]) or {}).keys())
    return {"runs": inp.runs, "seed": inp.seed, "workers": inp.workers, "parameters": rows}


def state(sc: Any) -> dict:
    """GET /v1/mc/state."""
    from ..flight import checks, environment
    from ..mc import module as M
    from ..mc import params as P
    stored, lim = _limits(sc)
    d = _design(sc)

    def pick(values, rstatus, status, why, error):
        return {"view": _view(values if rstatus in ("solved",) else None), "status": status, "why": why,
                "error": error if rstatus == "failed" else None, "values_for_check": values if rstatus == "solved" else None}
    pk = sc.session.peek("mc", pick)
    fpk = sc.session.peek("flight", lambda v, rs, st, why, err: {"status": st, "values": {"summary": (v or {}).get("summary")} if rs == "solved" else None})
    field, req = _field(sc)
    check = M.field_check(pk["values_for_check"], field, req) if pk["status"] in ("solved", "stale") else \
        {"verdict": "na", "why": "run the Monte Carlo to check the field", "require": req}
    try:
        env = environment.resolve(_env_inputs(sc))
    except ValidationError:
        env = environment.resolve({})
    ceil = checks.ceiling(fpk["values"], env, lim, {"status": pk["status"], "values": pk["values_for_check"]})
    inputs = sc.session.inputs_of("mc")
    live = getattr(sc, "mc_live", None)
    fnom = sc.session.peek("flight", lambda v, rs, st, why, err: _nominal_of_flight(v) if rs == "solved" else None)
    ground = _ground(pk["view"], field, fnom)
    out: dict[str, Any] = {
        "has_design": d is not None, "status": pk["status"], "why_stale": pk["why"], "error": pk["error"], "result": pk["view"],
        "flight_status": fpk["status"], "inputs": inputs, "resolved": _resolved_table(sc, inputs), "presets": M.PRESETS,
        "dists": list(P.DISTS), "pool": pool_of(sc).status(), "field": {"boundary": field, "ellipse": req, "check": check},
        "ceiling": ceil, "job": live.view(len(live.points)) if live is not None and live.state in ("preparing", "running") else None,
        "ground": ground, "nominal_flight": fnom,
        "limits_stored": stored,
    }
    ml = sc.session.inputs_of("motor_library") or {}
    out["has_motor"] = bool(ml.get("configurations"))
    if d is None:
        out.update(why="the project has no rocket yet", fix="import an OpenRocket .ork file, open an example, or build the rocket in the "
                   "Rocket Designer")
    elif not out["has_motor"]:
        out.update(why="the rocket has no motor yet", fix="select the motor mount in the Rocket Designer, then Choose motor")
    return _clean(out)


def _nominal_of_flight(fv: dict | None) -> dict | None:
    """The landing map before any Monte Carlo: the solved flight's track, landing and failure-mode points."""
    if not fv:
        return None
    from ..mc.module import _nominal_map
    return _nominal_map(fv)


def set_inputs(sc: Any, body: dict) -> dict:
    """POST /v1/mc/inputs."""
    from ..mc.module import McInputs
    from .session import SessionError
    raw = body.get("inputs")
    if not isinstance(raw, dict):
        raise RouteError("BAD_REQUEST", "inputs must be an object", "", "send {inputs: {...}}", "inputs", status=422)
    m = _parse(McInputs, raw)
    try:
        sc.session.set_inputs("mc", inputs=m.model_dump(mode="python"))
    except SessionError as exc:
        raise _session_err(exc) from None
    return state(sc)


class FieldReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    boundary: list[list[float]] | None = Field(None, max_length=200)
    ellipse: str | None = None


def set_field(sc: Any, body: dict) -> dict:
    """POST /v1/mc/field (MC-05): the launch field on the environment's site; stales nothing."""
    from ..flight.environment import EnvironmentInputs
    from ..mc import stats
    from .session import SessionError
    r = _parse(FieldReq, body)
    env = _env_inputs(sc)
    site = dict(env.get("site") or {})
    if r.boundary is None:
        site.pop("field_boundary_m", None)
    else:
        ok, why = stats.simple_polygon(r.boundary)
        if not ok:
            raise RouteError("BAD_FIELD", f"the field boundary is not a simple polygon: {why}", "corners in order around the field, edges "
                             "that do not cross", "draw the corners in order around the field", "boundary", status=422)
        site["field_boundary_m"] = [[float(a), float(b)] for a, b in r.boundary]
    if r.ellipse is not None:
        site["field_ellipse"] = r.ellipse
    if site:
        env["site"] = site
    else:
        env.pop("site", None)                # nothing left: no site at all (the stale hash sees no change)
    m = _parse(EnvironmentInputs, env)
    try:
        sc.session.set_inputs("environment", inputs=m.model_dump(mode="python"))
    except SessionError as exc:
        raise _session_err(exc) from None
    return state(sc)


class RunReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resume: bool = False


def run(sc: Any, body: dict) -> dict:
    """POST /v1/mc/run: create missing inputs (one undo step; the environment from the SET-04 default), then the job."""
    from ..core.settings_file import module_defaults
    from .session import SessionError
    r = _parse(RunReq, body)
    if _design(sc) is None:
        raise RouteError("NO_ROCKET", "the project has no rocket yet", "the Monte Carlo flies the project's rocket", "build or import a rocket first",
                         "design", status=409)
    missing = {m: {} for m in ("aero", "recovery", "flight", "mc") if sc.session.inputs_of(m) is None}
    prefs = sc.prefs.get() or {}
    for m in ("flight", "mc"):
        if m in missing:
            missing[m] = module_defaults(prefs, m)                                          # T25 (SET-03): {} unless the user set defaults of their own
    if sc.session.inputs_of("environment") is None:
        try:
            missing["environment"] = module_defaults(prefs, "environment")
        except Exception:  # noqa: BLE001 - a bad stored default never blocks a run: ISA defaults
            missing["environment"] = {}
    try:
        if missing:
            sc.session.set_many(missing)
        jid = sc.submit_job("mc.run", {"resume": r.resume})
    except SessionError as exc:
        raise _session_err(exc) from None
    # the live buffer belongs to this job from now on (an earlier job's points are never shown as this one's)
    sc.mc_live = _Live(jid, int((sc.session.inputs_of("mc") or {}).get("runs") or 500), 0, state="preparing")
    return {"job_id": jid, "kind": "mc.run", "created": sorted(missing)}


def live(sc: Any, query: dict) -> dict:
    lv = getattr(sc, "mc_live", None)
    if lv is None:
        return {"state": "none", "points": [], "next": 0}
    try:
        since = int((query.get("since") or ["0"])[0] or 0)
    except ValueError:
        raise RouteError("BAD_SINCE", "since must be an integer", field="since", status=422) from None
    return _clean(lv.view(max(0, since)))


class RunsReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offset: int = Field(0, ge=0)
    limit: int = Field(200, ge=1, le=2000)


def runs(sc: Any, body: dict) -> dict:
    """POST /v1/mc/runs: rows of the runs table (the stored result's columns, by run index)."""
    from ..mc import sampling
    r = _parse(RunsReq, body)

    def pick(values, rstatus, status, why, error):
        if not values or "runs" not in values:
            return None
        R = values["runs"]
        n = len(R["index"])
        sl = slice(r.offset, min(n, r.offset + r.limit))
        return {"n": n, "status": status, "seed": values.get("seed"), "index": R["index"][sl], "ok": R["ok"][sl], "error": R["error"][sl],
                "run_s": R["run_s"][sl], "out": {k: v[sl] for k, v in R["out"].items()}, "sample": {k: v[sl] for k, v in R["sample"].items()}}
    got = sc.session.peek("mc", pick)
    if got is None:
        raise RouteError("NOT_SOLVED", "the Monte Carlo has no result yet", "", "run the Monte Carlo", "mc", status=409)
    rows = []
    for j, i in enumerate(got["index"]):
        # the 64-bit seed as 16 hex digits: a JSON number would lose its low bits in the browser
        row = {"index": i, "seed": f"{sampling.run_seed(int(got['seed']), int(i)):016x}", "ok": got["ok"][j], "error": got["error"][j],
               "run_s": got["run_s"][j]}
        for k, v in got["out"].items():
            row[k] = v[j]
        for k, v in got["sample"].items():
            x = v[j]
            row[f"draw_{k}"] = (sum(x) / len(x) if isinstance(x, list) and x else (sum(x.values()) / len(x) if isinstance(x, dict) and x else x))
        rows.append(row)
    return _clean({"n": got["n"], "offset": r.offset, "rows": rows, "status": got["status"],
                   "draw_note": "Per-layer and per-device draws are shown as their mean (the stored result keeps each one)"})


def pool_get(sc: Any) -> dict:
    return pool_of(sc).status()


class PoolReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    warm: bool = True
    workers: int | None = Field(None, ge=1, le=64)


def pool_post(sc: Any, body: dict) -> dict:
    r = _parse(PoolReq, body)
    if r.warm:
        inp = sc.session.inputs_of("mc") or {}
        pool_of(sc).warm_async(r.workers or (inp.get("workers") if isinstance(inp, dict) else None))
    return pool_of(sc).status()


GET = {"/v1/mc/state": state, "/v1/mc/pool": pool_get}
POST = {"/v1/mc/inputs": set_inputs, "/v1/mc/field": set_field, "/v1/mc/run": run, "/v1/mc/runs": runs, "/v1/mc/pool": pool_post}


def handle(handler: Any, method: str, path: str, query: dict | None = None) -> bool:
    """Answer a /v1/mc/ route; False when the path is not one."""
    if not path.startswith("/v1/mc/"):
        return False
    sc = handler.sc
    if method == "GET" and path == "/v1/mc/live":
        handler._json(200, live(sc, query or {}))
        return True
    if method == "GET" and path in GET:
        handler._json(200, GET[path](sc))
        return True
    if method == "POST" and path in POST:
        out = POST[path](sc, handler._body())
        handler._json(202 if path == "/v1/mc/run" else 200, out)
        return True
    if path in GET or path in POST or path == "/v1/mc/live":
        handler._err(405, "METHOD", f"{method} not allowed on {path}")
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True


def card_block(sc: Any) -> dict:
    """UX-C19 for the Flight page: the Monte Carlo's sd per summary card and the runs' values for the hover histogram, only
    when the Monte Carlo result is fresh (hidden, not dimmed, when it is stale or absent)."""
    from ..mc.module import card_sigmas

    def pick(values, rstatus, status, why, error):
        fresh = rstatus == "solved" and status == "solved" and bool(values)
        return {"status": status, "fresh": fresh, "cards": card_sigmas(values) if fresh else {},
                "runs": (values or {}).get("runs_ok") if fresh else None, "complete": (values or {}).get("complete") if fresh else None}
    return sc.session.peek("mc", pick)


def mc_for_ceiling(sc: Any) -> dict:
    """FLT-18: the Monte Carlo's state and values for the Flight page's ceiling line."""
    return sc.session.peek("mc", lambda v, rs, st, why, err: {"status": st, "values": v if rs == "solved" else None})


def _finite(x):
    return x if isinstance(x, (int, float)) and math.isfinite(x) else None
