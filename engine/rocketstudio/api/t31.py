"""Sidecar side of the Explorer, the launch replay, video and the playback of a sudden start (T31; UI_SPEC 5.16 UX-EX1, UX-EX2, 5.12 UX-F5, UX-CF5; EXP-01 to EXP-03, FLT-12, RPT-03, CFD-09; ADR-034).

Routes (SI; errors {code, message, why, fix, field})
  GET  /v1/explorer/runs      ?module, status, project, tag, q, sort, down, offset, limit: a page of the history of runs, with what the filters can choose
  GET  /v1/explorer/run       ?id: one run: inputs, results, versions, warnings, how its design differs from the open one
  GET  /v1/explorer/axes      the same filters: every number that an axis of the correlogram can show
  POST /v1/explorer/matrix    {filter, columns}: the runs' values of one to six numbers
  POST /v1/explorer/tags      {runs, add, remove}
  POST /v1/explorer/delete    {runs}: for good
  POST /v1/explorer/restore   {run, into: project | new}: the run's design back, one undo step, with the results that the history has for it
  POST /v1/explorer/csv       {filter}: {filename, text}
  POST /v1/explorer/rerun     {run}: 202 {job_id} (job explorer.rerun): the stored case solved again, compared with the stored numbers
  GET  /v1/flight/replay      everything the launch replay draws (rocketstudio.flight.replay); the attitude too, once it is known
  POST /v1/flight/replay/attitude   {}: 202 {job_id} (job flight.attitude): the same flight flown again for its attitude, 1 to 3 s
  /v1/video/...               saving videos and picture sequences: t31_video.py
  /v1/cfd/frames...           the pictures of a sudden start in time: t31_frames.py
"""

from __future__ import annotations

import contextlib
import logging
import threading
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .t14 import _clean, _parse
from .ui_routes import RouteError

log = logging.getLogger("rocketstudio.api.t31")


# ----------------------------------------------------------------------------- the history of runs

@contextlib.contextmanager
def history(sc: Any):
    """The history of runs of the running app; None where the app has no user folder (a test without one), so nothing is ever written to somebody's real history by a test."""
    from ..core.store import RunStore
    if getattr(sc, "user_dir", None) is None:
        yield None
        return
    store = RunStore(Path(sc.user_dir) / "runs.sqlite")
    try:
        yield store
    finally:
        store.close()


@contextlib.contextmanager
def _open(sc: Any):
    """As history(), for a route: without a user folder there is nothing to show, and what the Explorer refuses becomes the route's answer."""
    from ..explore.restore import RestoreError
    from ..explore.runs import ExploreError
    from .session import SessionError
    with history(sc) as store:
        if store is None:
            raise RouteError("NO_HISTORY", "this app runs without a user folder, so it keeps no history of runs", status=409)
        try:
            yield store
        except (ExploreError, RestoreError, SessionError) as exc:
            raise RouteError(exc.code, exc.message, exc.why, exc.fix, exc.field, status=exc.status) from None


FILTERS = ("module", "status", "project", "tag", "q")


class Filter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    module: str | None = Field(None, max_length=60)
    status: str | None = Field(None, max_length=20)
    project: str | None = Field(None, max_length=300)
    tag: str | None = Field(None, max_length=60)
    q: str | None = Field(None, max_length=300)


class MatrixReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: Filter = Filter()
    columns: list[str] = Field(max_length=50)


class CsvReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: Filter = Filter()


class TagsReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runs: list[int]
    add: list[str] = Field(default_factory=list, max_length=20)
    remove: list[str] = Field(default_factory=list, max_length=20)


class RunsReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runs: list[int]


class RestoreReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: int = Field(gt=0)
    into: Literal["project", "new"] = "project"


def _filter(q: dict) -> dict:
    return _parse(Filter, {k: q[k] for k in FILTERS if q.get(k)}).model_dump()


def _int(q: dict, name: str, default: int, hi: int = 10**9) -> int:
    raw = q.get(name)
    if raw is None or raw == "":
        return default
    try:
        v = int(raw)
    except ValueError:
        v = -1
    if not 0 <= v <= hi:
        raise RouteError("BAD_VALUE", f"{name} must be a whole number from 0 to {hi}", field=name)
    return v


def runs(sc: Any, q: dict) -> dict:
    from ..explore import runs as X
    with _open(sc) as store:
        return X.table(store, _filter(q), sort=q.get("sort") or "date", down=q.get("down", "1") != "0", offset=_int(q, "offset", 0), limit=_int(q, "limit", 50))


def run(sc: Any, q: dict) -> dict:
    from ..explore import runs as X
    with _open(sc) as store:
        return _clean(X.details(store, _int(q, "id", 0), sc.session.document_copy()))


def axes(sc: Any, q: dict) -> dict:
    from ..explore import runs as X
    with _open(sc) as store:
        return X.axes(store, _filter(q))


def matrix(sc: Any, body: dict) -> dict:
    from ..explore import runs as X
    m = _parse(MatrixReq, body)
    with _open(sc) as store:
        return X.matrix(store, m.filter.model_dump(), m.columns)


def tags(sc: Any, body: dict) -> dict:
    from ..explore import runs as X
    m = _parse(TagsReq, body)
    with _open(sc) as store:
        return X.set_tags(store, m.runs, m.add, m.remove)


def delete(sc: Any, body: dict) -> dict:
    from ..explore import runs as X
    m = _parse(RunsReq, body)
    from . import t31_frames as FR
    with _open(sc) as store:
        ids = X.existing(store, m.runs)
        frames = FR.of_runs(store, ids)
        n = store.delete(ids)
        return {"deleted": n, "count": store.count(), "frames_deleted": FR.forget(sc, store, frames)}


def restore(sc: Any, body: dict) -> dict:
    from ..explore import restore as R
    m = _parse(RestoreReq, body)
    with _open(sc) as store:
        return R.put_back(sc.session, store, m.run, m.into)


def to_csv(sc: Any, body: dict) -> dict:
    from ..explore import runs as X
    m = _parse(CsvReq, body)
    with _open(sc) as store:
        return {"filename": "runs.csv", "text": X.to_csv(store, m.filter.model_dump())}


# ----------------------------------------------------------------------------- a stored case once more (EXP-03)

def _rerun_ready(sc: Any, params: dict) -> dict:
    from ..explore import runs as X
    m = _parse(RerunReq, params or {})
    with _open(sc) as store:
        X.existing(store, [m.run])
        how = X.how_to_rerun(store.get(m.run))
    if how["how"] != "here":
        raise RouteError("ON_ITS_PAGE", "this run cannot be repeated from here", how["why"], "press Restore this design", "run", status=409)
    return {"run": m.run}


class RerunReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: int = Field(gt=0)


def rerun(sc: Any, ctx: Any, run: int) -> dict:
    """The stored inputs through today's engines: in the engine worker of the module, a Monte Carlo on the worker pool; compared number by number with what is stored."""
    from ..core import pipeline
    from ..core.jobs import JobCancelled
    from .engines import EngineError
    from .ui_routes import ENGINE_FOR_MODULE
    with history(sc) as store:
        stored = store.get(run)
        module = stored["module"]
        if module == "mc":
            from ..mc.module import McInputs
            from .t16 import attach_pool
            live = attach_pool(sc, ctx, McInputs.model_validate(stored["inputs"]["inputs"]))
            try:
                return pipeline.rerun(store, run, ctx=ctx)
            finally:
                live.state = "finished"
        engine = ENGINE_FOR_MODULE.get(module, "thermo")
        try:
            alive = sc.engines is not None and str((sc.engines.status().get(engine) or {}).get("state")) != "error"
        except Exception:  # noqa: BLE001 - no engine processes here: in this process
            alive = False
        if not alive:
            return pipeline.rerun(store, run, ctx=ctx)
        path = str(store.path)
    ctx.progress(0.02, f"sending {module} to the {engine} engine")
    ctx.on_cancel(lambda: getattr(sc.engines, "interrupt", lambda n: None)(engine))

    def step(msg: dict) -> None:
        with contextlib.suppress(TypeError, ValueError):
            ctx.progress(0.05 + 0.9 * float(msg.get("fraction", 0.0)), str(msg.get("message", "")))
    try:
        out = sc.engines.request(engine, "pipeline_rerun", {"store": path, "run": run}, timeout=1800.0, on_progress=step)
    except EngineError:
        if ctx.cancelled:
            raise JobCancelled(ctx.job_id) from None
        raise
    ctx.check_cancelled()
    ctx.progress(1.0, "compared")
    return out


# ----------------------------------------------------------------------------- the launch replay (FLT-12)

def _flown(sc: Any) -> tuple[Any, str]:
    """The open project and the name of its flight's numbers."""
    from ..core.canonical import sha256_of
    p = sc.session.document_copy()
    r = p.results.get("flight")
    return p, "" if r is None else sha256_of([r.input_hash, r.values["series"], r.values.get("flown_inputs")])


def replay(sc: Any, q: dict) -> dict:
    from ..flight import replay as R
    p, key = _flown(sc)
    out = R.replay(p)
    if out["status"] != "none":
        out["key"] = key
        known = _attitudes(sc).get(key)
        if known is not None and out["status"] == "solved":
            out["attitude"] = known
    return _clean(out)


def _attitudes(sc: Any) -> dict:
    """The attitudes of the last flights replayed, by the flight's numbers."""
    if not hasattr(sc, "replay_attitudes"):
        sc.replay_attitudes = {}
    return sc.replay_attitudes


def _attitude_ready(sc: Any, params: dict) -> dict:
    from ..flight import replay as R
    p, key = _flown(sc)
    st = R.status_of(p)
    if st != "solved":
        raise RouteError("NO_FLIGHT" if st == "none" else "FLIGHT_STALE", "there is no flight to replay" if st == "none" else "the design has changed since this flight", fix="press Run flight", status=409)
    return {"case": R.inputs_of(p), "key": key}


def attitude(sc: Any, ctx: Any, case: dict, key: str) -> dict:
    from ..core.jobs import JobCancelled
    from ..flight import replay as R
    from .engines import EngineError
    ctx.progress(0.05, "flying the same flight again for its attitude")
    try:
        alive = sc.engines is not None and str((sc.engines.status().get("flight") or {}).get("state")) != "error"
    except Exception:  # noqa: BLE001 - no engine processes here: in this process
        alive = False
    if alive:
        ctx.on_cancel(lambda: getattr(sc.engines, "interrupt", lambda n: None)("flight"))
        try:
            out = sc.engines.request("flight", "replay_attitude", case, timeout=300.0)
        except EngineError:
            if ctx.cancelled:
                raise JobCancelled(ctx.job_id) from None
            raise
    else:
        out = R.attitude(case)
    ctx.check_cancelled()
    known = _attitudes(sc)
    while len(known) >= 4:
        known.pop(next(iter(known)))
    known[key] = out
    ctx.progress(1.0, "attitude known")
    return {**out, "key": key}


def job_kinds(sc: Any) -> dict:
    return {"explorer.rerun": (lambda params: _rerun_ready(sc, params), lambda ctx, run: rerun(sc, ctx, run)), "flight.attitude": (lambda params: _attitude_ready(sc, params), lambda ctx, case, key: attitude(sc, ctx, case, key))}


# ----------------------------------------------------------------------------- routing

GET = {"/v1/explorer/runs": runs, "/v1/explorer/run": run, "/v1/explorer/axes": axes, "/v1/flight/replay": replay}
POST = {"/v1/explorer/matrix": matrix, "/v1/explorer/tags": tags, "/v1/explorer/delete": delete, "/v1/explorer/restore": restore, "/v1/explorer/csv": to_csv}
JOBS = {"/v1/explorer/rerun": "explorer.rerun", "/v1/flight/replay/attitude": "flight.attitude"}
PREFIXES = ("/v1/explorer/", "/v1/flight/replay", "/v1/video/", "/v1/cfd/frames")
_lock = threading.Lock()


def handle(handler: Any, method: str, path: str, q: dict) -> bool:
    """Answer a T31 route; False when the path is no route."""
    from . import t31_frames as F
    from . import t31_video as V
    sc = handler.sc
    q = {k: v[0] if isinstance(v, list) else v for k, v in q.items()}
    get, raw, post = {**GET, **F.GET}, {**V.RAW, **F.RAW}, {**POST, **V.POST, **F.POST}
    want = "GET" if path in get or path in F.GET_BYTES else "POST" if path in post or path in JOBS or path in raw else None
    if want is None:
        return False
    if method != want:
        handler._err(405, "METHOD", f"use {want} on {path}")
    elif path in F.GET_BYTES:
        handler._send(200, F.GET_BYTES[path](sc, q), "application/octet-stream")
    elif path in get:
        handler._json(200, get[path](sc, q))
    elif path in JOBS:
        handler._json(202, {"job_id": sc.submit_job(JOBS[path], handler._body())})
    elif path in raw:
        handler._json(200, raw[path](handler, q))
    else:
        handler._json(200, post[path](sc, handler._body()))
    return True
