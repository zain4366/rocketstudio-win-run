"""Sidecar side of the Propellants page (T7; UI_SPEC 5.2; PRP-03 to PRP-08).

Routes (all SI; errors {code, message, why, fix, field})
  GET  /v1/propellants/library            bundled library + ingredients + the user's custom records
  POST /v1/propellants/custom             {kind: ingredient|propellant, record}: add or replace
  POST /v1/propellants/custom/remove      {kind, id}
  POST /v1/propellants/custom/export      {filename?}: the shareable library file -> export folder
  POST /v1/propellants/custom/import      {text}: merge a shared library file (PRP-07 guard first)
  GET  /v1/propellants/point              view of the project's thermo result (KPIs, stations, species,
                                          data source used)
  POST /v1/propellants/losses             {inputs}: PRP-08 loss build-up on the project's thermo result; with a
                                          solid motor in the project, throat diameter, mean throat diameter,
                                          half angle, burn time and L* are taken from it (T8), not from the body
  GET  /v1/propellants/loss-inputs        where those loss inputs come from: {"from": "project", ...} with a
                                          solid motor (rocketstudio.solid.project_link), else {"from": "page"}
Job kind
  thermo.sweep {spec}                     PRP-03 sweep; result = rocketstudio.propellants.sweep result

Sweeps run in engine worker processes: the thermo engine and, for larger sweeps, extra thermo
workers started on first use (a process pool the sidecar can stop at once). Cancel kills the
workers that are computing (the thermo engine restarts, as for a cancelled solve) and the job ends
with the cancelled event without waiting for them. When the thermo engine is not available the
sweep, like a solve, is answered by the fallback tiers in this process (PRP-06); NASA CEA itself is
never imported here.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..core.jobs import JobCancelled
from .engines import EngineError, EngineProcess
from .ui_routes import RouteError, export_save

log = logging.getLogger("rocketstudio.t7")

POOL_MIN_POINTS = 96           # smaller sweeps run in the thermo engine alone (under a second)
POOL_MAX_WORKERS = 4           # processes in all (T1 V8 measured 4 on the 4-core laptop)
POOL_IDLE_S = 120.0            # extra workers are stopped after this long without a sweep
FALLBACK_SOURCES = ("table", "screening")
CANCEL_POLL_S = 0.01


def _route_error(exc: Exception, status: int = 422) -> RouteError:
    d = exc.as_dict() if hasattr(exc, "as_dict") else {"code": "T7_ERROR", "message": str(exc)}
    return RouteError(str(d.get("code") or "T7_ERROR"), str(d.get("message") or exc), str(d.get("why") or ""),
                      str(d.get("fix") or ""), str(d.get("field") or ""), status=status)


def thermo_state(sc: Any) -> str:
    try:
        return str((sc.engines.status().get("thermo") or {}).get("state") or "unknown")
    except Exception:  # noqa: BLE001
        return "unknown"


# ------------------------------------------------------------------------------ library routes

def _custom_path(sc: Any) -> Path:
    from ..propellants import library
    return library.custom_path(sc.user_dir) if sc.user_dir else library.custom_path()


def library_get(sc: Any) -> dict:
    from ..propellants import library, tables
    try:
        custom = library.load_custom(_custom_path(sc))
        problem = None
    except library.LibraryError as exc:
        custom, problem = library.empty_custom(), exc.as_dict()
    cat = library.catalogue(custom)
    cat["tables"] = [{"pair": t["pair"], "propellant_key": k[0], "model": k[1], "source": t["source"],
                      "of": [t["axes"]["of"][0], t["axes"]["of"][-1]], "pc_Pa": [t["axes"]["pc_Pa"][0], t["axes"]["pc_Pa"][-1]],
                      "eps_ref": t["eps_ref"]} for k, t in tables.tables().items()]
    cat["custom_file"] = str(_custom_path(sc))
    cat["custom_problem"] = problem
    cat["engine"] = thermo_state(sc)
    from ..core import settings_file
    cat["model_default"] = settings_file.get(sc.prefs.get(), "solver_defaults.thermo_model")          # T25 (SET-03): what a new point starts with
    return cat


def custom_upsert(sc: Any, body: dict) -> dict:
    from ..propellants import library
    try:
        rec = library.upsert_custom(str(body.get("kind")), body.get("record") or {}, _custom_path(sc))
    except library.LibraryError as exc:
        raise _route_error(exc) from None
    return {"saved": rec, "file": str(_custom_path(sc))}


def custom_remove(sc: Any, body: dict) -> dict:
    from ..propellants import library
    try:
        ok = library.remove_custom(str(body.get("kind")), str(body.get("id")), _custom_path(sc))
    except library.LibraryError as exc:
        raise _route_error(exc) from None
    return {"removed": ok}


def custom_export(sc: Any, body: dict) -> dict:
    from ..propellants import library
    try:
        doc = library.load_custom(_custom_path(sc))
    except library.LibraryError as exc:
        raise _route_error(exc) from None
    name = str(body.get("filename") or "propellant_library.json")
    res = export_save(sc.export_dir, {"filename": name, "text": library.dumps_custom(doc)})
    return dict(res, ingredients=len(doc["ingredients"]), propellants=len(doc["propellants"]))


def custom_import(sc: Any, body: dict) -> dict:
    from ..propellants import library
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        raise RouteError("NO_FILE", "give the library file's text", field="text")
    try:
        return {"imported": library.import_custom(text, _custom_path(sc))}
    except library.LibraryError as exc:
        raise _route_error(exc) from None


# ------------------------------------------------------------------------------ point and losses

def _thermo(sc: Any) -> dict:
    return sc.session.module("thermo")


def point_get(sc: Any) -> dict:
    from ..propellants import view
    m = _thermo(sc)
    res = m.get("result") or {}
    solved = res.get("status") == "solved"
    v = view.point_view(res.get("values") if solved else None, m.get("inputs"), res.get("credibility"), res.get("warnings"))
    v.update(status=m.get("status"), why=m.get("why") or [], inputs=m.get("inputs"), error=res.get("error"),
             credibility=(res.get("credibility") or [None])[0], engine=thermo_state(sc),
             provenance={"engines": (res.get("provenance") or {}).get("engines"),
                         "duration_s": (res.get("provenance") or {}).get("duration_s"),
                         "cache_hit": ((res.get("provenance") or {}).get("cache") or {}).get("hit")} if res else None)
    return v


PROJECT_LOSS_KEYS = (("divergence", "half_angle_rad", "half_angle_rad"), ("boundary_layer", "throat_diameter_m", "throat_diameter_m"),
                     ("boundary_layer", "time_s", "time_s"), ("two_phase", "lstar_m", "lstar_m"),
                     ("two_phase", "throat_diameter_m", "throat_diameter_m"), ("erosion", "throat_diameter_m", "throat_diameter_m"),
                     ("erosion", "throat_diameter_mean_m", "throat_diameter_mean_m"))


def loss_inputs_get(sc: Any) -> dict:
    """T8 carry-over from T7: the loss inputs that belong to the motor are project data."""
    from ..solid import project_link
    proj = getattr(sc.session, "project", None)
    li = project_link.loss_inputs(proj) if proj is not None else None
    return li if li is not None else {"from": "page"}


def losses_post(sc: Any, body: dict) -> dict:
    """PRP-08 build-up. With a solid motor in the project its values replace the page's."""
    li = loss_inputs_get(sc)
    inputs = {k: dict(v) for k, v in (body.get("inputs") or {}).items() if isinstance(v, dict)} if isinstance(body.get("inputs"), dict) else {}
    used = {}
    if li.get("from") == "project":
        for loss, key, src in PROJECT_LOSS_KEYS:
            if li.get(src) is not None:
                inputs.setdefault(loss, {})[key] = li[src]
                used[f"{loss}.{key}"] = li[src]
    out = _losses_build(sc, {"inputs": inputs})
    out["loss_inputs_from"] = li.get("from")
    out["loss_inputs_project"] = used
    if li.get("from") == "project":
        out["credibility"]["input_sources"]["loss inputs"] = ("solid motor of the project (throat, half angle, burn time, L*); "
                                                              "other loss inputs: user input")
    return out


def _losses_build(sc: Any, body: dict) -> dict:
    from ..core import credibility as cr
    from ..propellants import losses, sources, view
    m = _thermo(sc)
    res = m.get("result") or {}
    if res.get("status") != "solved" or not res.get("values"):
        raise RouteError("NO_IDEAL_POINT", "solve the propellant point first", fix="press Solve", status=409)
    inputs = body.get("inputs") if isinstance(body.get("inputs"), dict) else {}
    try:
        out = losses.build_up(view.ideal_for_losses(res["values"], m["inputs"]), inputs)
    except losses.LossError as exc:
        raise _route_error(exc) from None
    rec = sources.estimate_record(losses.METHOD_ID, "Loss build-up (data/propellants/loss_methods.json)",
                                  {"ideal point": str(res["values"].get("source", "")), "loss inputs": "user input"})
    out["credibility"] = rec.model_dump(mode="json")
    out["stale"] = m.get("status") == "stale"
    out["ideal_source"] = {"kind": sources.source_kind(res["values"]), "label": str(res["values"].get("source", ""))}
    assert cr.ESTIMATE == out["badge"]
    return out


# ------------------------------------------------------------------------------ sweep job

class SweepPool:
    """Extra thermo workers for large sweeps: the same worker executable as the thermo engine
    (`<sidecar> --worker thermo`), started on first use, stopped when idle or on cancel."""

    def __init__(self, sc: Any, max_workers: int | None = None):
        self.sc = sc
        cpus = os.cpu_count() or 2
        self.max_workers = max_workers if max_workers is not None else max(1, min(POOL_MAX_WORKERS, cpus // 2))
        self._lock = threading.Lock()
        self._extra: list[EngineProcess] = []
        self._timer: threading.Timer | None = None

    def _template(self) -> EngineProcess | None:
        engines = getattr(self.sc.engines, "engines", None)
        t = engines.get("thermo") if isinstance(engines, dict) else None
        return t if isinstance(t, EngineProcess) else None

    def acquire(self, want: int) -> list[EngineProcess]:
        """Up to `want` extra workers (started, maybe still warming up)."""
        t = self._template()
        if t is None:
            return []
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._extra = [e for e in self._extra if e.state != "stopped"]
            n = max(0, min(want, self.max_workers - 1))
            while len(self._extra) < n:
                k = len(self._extra) + 1
                lp = t.log_path.with_name(f"engine_thermo_pool{k}.log") if t.log_path else None
                e = EngineProcess(f"thermo-pool{k}", t.argv, env=t.env, cwd=t.cwd, log_path=lp,
                                  ready_timeout=t.ready_timeout, default_timeout=t.default_timeout)
                e.start()
                self._extra.append(e)
            return list(self._extra[:n])

    def release(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(POOL_IDLE_S, self.stop)
            self._timer.daemon = True
            self._timer.start()

    def stop(self) -> None:
        with self._lock:
            extra, self._extra = self._extra, []
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        for e in extra:
            try:
                e.stop()
            except Exception:  # noqa: BLE001
                log.exception("stopping %s failed", e.name)

    def pids(self) -> list[int]:
        with self._lock:
            return [e.pid for e in self._extra if e.pid]


def validate_sweep(sc: Any) -> Callable[[dict], dict]:
    def validate(params: dict) -> dict:
        from ..propellants import sweep
        spec = params.get("spec")
        if not isinstance(spec, dict):
            raise RouteError("BAD_PARAM", "spec must be the sweep specification object", field="spec")
        try:
            return {"spec": sweep.normalise(spec)}
        except sweep.SweepError as exc:
            raise _route_error(exc, 400) from None
    return validate


def make_sweep_job(sc: Any) -> Callable:
    def job_thermo_sweep(ctx, spec: dict) -> dict:
        """PRP-03 sweep as a job: chunks of points to worker processes, progress per chunk, hard
        cancel. Falls back to the table and screening tiers in this process when the thermo
        engine is not available (PRP-06)."""
        from ..propellants import library, sweep
        com, pts = sweep.common(spec), sweep.points(spec)
        chunk_list = sweep.chunks(pts)
        total = len(pts)
        try:
            custom = library.load_custom(_custom_path(sc))
        except library.LibraryError:
            custom = library.empty_custom()
        t0 = time.perf_counter()
        ctx.progress(0.0, f"0 of {total} points")
        state = thermo_state(sc)
        if state in ("error", "stopped", "unknown"):
            rows: list[dict] = []
            for c in chunk_list:
                ctx.check_cancelled()
                rows.extend(sweep.solve_chunk(com, c, FALLBACK_SOURCES, custom))
                ctx.progress(len(rows) / total, f"{len(rows)} of {total} points (thermochemistry engine not available)")
            out = sweep.assemble(spec, rows)
            out["run"] = {"workers": 0, "where": "sidecar (fallback tiers)", "seconds": time.perf_counter() - t0}
            return out

        extra = sc.sweep_pool.acquire(POOL_MAX_WORKERS) if total >= POOL_MIN_POINTS else []
        work: queue.Queue = queue.Queue()
        for i in range(len(chunk_list)):
            work.put(i)
        results: list[list[dict] | None] = [None] * len(chunk_list)
        done = queue.Queue()
        cancel = threading.Event()
        used: set[str] = set()

        def cancel_now() -> None:
            cancel.set()

            def kill() -> None:
                # hard stop, off the request thread: the thermo engine is replaced by a fresh
                # worker, the extra workers are stopped (restarted by the next large sweep)
                try:
                    getattr(sc.engines, "interrupt", lambda n: None)("thermo")
                finally:
                    sc.sweep_pool.stop()
            threading.Thread(target=kill, daemon=True, name="sweep-cancel").start()

        ctx.on_cancel(cancel_now)

        def serve(name: str, request: Callable[[dict], Any]) -> None:
            while not cancel.is_set():
                try:
                    i = work.get_nowait()
                except queue.Empty:
                    return
                args = {"common": com, "points": [list(p) for p in chunk_list[i]], "custom": custom}
                try:
                    rows = request(args)
                    if not isinstance(rows, list) or len(rows) != len(chunk_list[i]):
                        raise EngineError("BAD_ANSWER", "the engine returned a malformed sweep chunk")
                except EngineError as exc:
                    if cancel.is_set():
                        return
                    if exc.code == "ENGINE_UNAVAILABLE" and name != "thermo":
                        work.put(i)                 # an extra worker that did not start: leave its chunk to the others
                        return
                    rows = [{"error": exc.code, "message": exc.message[:200]} for _ in chunk_list[i]]
                except Exception as exc:  # noqa: BLE001
                    rows = [{"error": "SWEEP_CHUNK_FAILED", "message": str(exc)[:200]} for _ in chunk_list[i]]
                used.add(name)
                done.put((i, rows))

        threads = [threading.Thread(target=serve, daemon=True, name="sweep-thermo", args=(
            "thermo", lambda a: sc.engines.request("thermo", "sweep_chunk", a, timeout=600.0)))]
        for e in extra:
            threads.append(threading.Thread(target=serve, daemon=True, name=f"sweep-{e.name}", args=(
                e.name, lambda a, e=e: e.request("sweep_chunk", a, timeout=600.0))))
        for th in threads:
            th.start()
        n_done, got = 0, 0
        try:
            while got < len(chunk_list):
                if ctx.cancelled:
                    raise JobCancelled(ctx.job_id)
                try:
                    i, rows = done.get(timeout=CANCEL_POLL_S)
                except queue.Empty:
                    if not any(th.is_alive() for th in threads) and done.empty():
                        missing = [k for k, r in enumerate(results) if r is None]
                        for k in missing:
                            results[k] = [{"error": "ENGINE_UNAVAILABLE", "message": "no engine worker took this chunk"}
                                          for _ in chunk_list[k]]
                        got = len(chunk_list)
                    continue
                if results[i] is None:
                    results[i] = rows
                    got += 1
                    n_done += len(rows)
                    ctx.progress(n_done / total, f"{n_done} of {total} points, {max(1, len(used))} "
                                                 f"{'process' if len(used) <= 1 else 'processes'}")
        finally:
            if extra and not cancel.is_set():
                sc.sweep_pool.release()
        ctx.check_cancelled()
        out = sweep.assemble(spec, [r for c in results for r in (c or [])])
        out["run"] = {"workers": len(used), "where": "engine workers", "seconds": time.perf_counter() - t0}
        return out
    return job_thermo_sweep


# ------------------------------------------------------------------------------ dispatch

def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a /v1/propellants/ route; False when the path is not one."""
    if not path.startswith("/v1/propellants/"):
        return False
    sc = handler.sc
    name = path[len("/v1/propellants/"):]
    get = {"library": library_get, "point": point_get, "loss-inputs": loss_inputs_get}
    post = {"custom": custom_upsert, "custom/remove": custom_remove, "custom/export": custom_export,
            "custom/import": custom_import, "losses": losses_post}
    if name in get:
        if method != "GET":
            handler._err(405, "METHOD", f"use GET on {path}")
            return True
        handler._json(200, get[name](sc))
        return True
    if name in post:
        if method != "POST":
            handler._err(405, "METHOD", f"use POST on {path}")
            return True
        handler._json(200, post[name](sc, handler._body()))
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
