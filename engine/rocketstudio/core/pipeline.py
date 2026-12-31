"""SH-06 / API-01: solving modules of a project, with provenance, cache and the stale graph.

`solve(project, module)` solves the module and, first, every upstream module that is Unsolved or
Stale (a solved motor becomes the input of the flight automatically). Each solve:
  1. validates the inputs with the module's input model (error BAD_INPUTS, nothing computed);
  2. computes the cache key from the effective input hash, the upstream values used, the engine
     versions and the solver settings, and returns the stored result on a hit (EXP-03);
  3. otherwise calls the solver, records the run in the store (EXP-01) and writes a ResultRecord
     with provenance and credibility into project.results.
The CLI and the sidecar call these functions; the CLI never goes through HTTP (PLAN 9).
"""

from __future__ import annotations

import math
import time
import traceback
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from . import snapshot, state
from .appinfo import app_ref, base_engines, utc_now
from .canonical import canonical_json, sha256_of
from .credibility import CredibilityRecord
from .jobs import JobCancelled
from .modules import ModuleError, Registry, SolverOutput
from .schema import AppRef, CacheInfo, ErrorInfo, Provenance, ResultRecord


class PipelineError(ModuleError):
    """Raised for problems that stop a solve before any module runs."""


@dataclass
class Outcome:
    module: str
    status: str                  # solved | failed | already-solved
    cache_hit: bool | None
    run_id: int | None
    error: dict | None
    duration_s: float

    def as_dict(self) -> dict[str, Any]:
        return {"module": self.module, "status": self.status, "cache_hit": self.cache_hit,
                "run_id": self.run_id, "error": self.error, "duration_s": self.duration_s}


def _reg(registry: Registry | None) -> Registry:
    return registry or Registry.default()


def plan(project: Any, target: str, registry: Registry | None = None) -> list[str]:
    """Modules to solve, in order, so that `target` is solved from fresh upstream results."""
    reg = _reg(registry)
    order: list[str] = []
    memo: dict = {}

    def visit(m: str, path: tuple[str, ...]) -> None:
        if m in path:
            raise PipelineError("CYCLE", "module dependencies form a cycle: " + " -> ".join(path + (m,)))
        for d in reg.deps_of(project, m):
            if d not in project.modules:
                continue                       # the solver decides whether it needs it
            st = state.status(project, d, reg, memo)
            if st in ("unsolved", "stale"):
                visit(d, path + (m,))
            elif st == "failed":
                raise PipelineError("UPSTREAM_FAILED", f"{d} failed with these inputs; fix it before {m}",
                                    why=(project.results[d].error.message if project.results[d].error else ""),
                                    field=d)
        if m not in order:
            order.append(m)

    visit(target, ())
    return order


def _error_from(exc: BaseException, code: str = "SOLVER_EXCEPTION") -> ErrorInfo:
    if hasattr(exc, "as_dict"):
        try:
            d = exc.as_dict()
            return ErrorInfo(**{k: str(d.get(k) or "") for k in ("code", "message", "why", "fix", "field")})
        except Exception:  # noqa: BLE001
            pass
    last = traceback.format_exception_only(type(exc), exc)[-1].strip()
    return ErrorInfo(code=code, message=f"{type(exc).__name__}: {exc}", why=last)


def _validation_error(exc: ValidationError) -> ErrorInfo:
    parts = []
    first_field = ""
    for e in exc.errors()[:5]:
        loc = ".".join(str(x) for x in e.get("loc", ()))
        first_field = first_field or loc
        parts.append(f"{loc}: {e.get('msg')}" if loc else str(e.get("msg")))
    return ErrorInfo(code="BAD_INPUTS", message="; ".join(parts), field=first_field,
                     fix="correct the inputs named above")


def _finite(x: Any) -> bool:
    if isinstance(x, float):
        return math.isfinite(x)
    if isinstance(x, dict):
        return all(_finite(v) for v in x.values())
    if isinstance(x, (list, tuple)):
        return all(_finite(v) for v in x)
    return True


def _solve_one(project: Any, mid: str, reg: Registry, store: Any, use_cache: bool,
               settings: dict | None, ctx: Any, only_stored: bool = False) -> Outcome | None:
    spec = reg.get(mid)
    if spec.solver is None:
        raise PipelineError("NO_SOLVER", f"module '{mid}' has no solver yet (built in {spec.task})", field=mid)
    memo: dict = {}
    own = state.own_hash(project, mid, reg)
    eff = state.effective_hash(project, mid, reg, memo)
    up = state.upstream_hashes(project, mid, reg, memo)
    upstream_values = {d: project.results[d].values for d in up
                       if d in project.results and project.results[d].status == "solved"}
    if spec.reads_inputs is not None:                  # T21: inputs of the modules the solver reads (MC-06); none: unchanged
        wanted = [m for m in spec.reads_inputs(project.modules[mid].inputs or {}) if m in project.modules]
        if wanted:
            upstream_values = dict(upstream_values, _inputs={m: state.normalised_inputs(project, m, reg) for m in wanted})
    settings_used = dict(project.settings.solver.get(mid, {}) or {})
    settings_used.update(settings or {})
    t0 = time.perf_counter()
    started = utc_now()

    def finish(status, values, warnings, cred, error, engines, key, hit, run_id, dur, st, fin):
        project.results[mid] = ResultRecord(
            status=status, input_hash=eff, own_input_hash=own, upstream=up, values=values,
            warnings=warnings, error=error, credibility=cred,
            provenance=Provenance(app=AppRef(**app_ref()), engines=engines, settings=settings_used,
                                  started_utc=st, finished_utc=fin, duration_s=dur,
                                  cache=CacheInfo(hit=hit, key=key, run_id=run_id)))
        return Outcome(mid, status, hit, run_id, None if error is None else error.model_dump(), dur)

    raw = project.modules[mid].inputs
    try:
        inputs: Any = spec.input_model.model_validate(raw) if spec.input_model else dict(raw)
    except ValidationError as exc:
        if only_stored:
            return None
        err = _validation_error(exc)
        return finish("failed", {}, [], [], err, base_engines(), "", False, None,
                      time.perf_counter() - t0, started, utc_now())
    try:
        engines = {**base_engines(), **(spec.engines() if spec.engines else {})}
    except Exception as exc:  # noqa: BLE001 - e.g. the engine package is not installed
        if only_stored:
            return None
        err = _error_from(exc, "ENGINE_UNAVAILABLE")
        if err.code == "SOLVER_EXCEPTION":
            err.code = "ENGINE_UNAVAILABLE"
        return finish("failed", {}, [], [], err, base_engines(), "", False, None,
                      time.perf_counter() - t0, started, utc_now())
    key = sha256_of({"module": mid, "input_hash": eff, "upstream_values": sha256_of(upstream_values),
                     "engines": engines, "settings": settings_used})
    inputs_doc = {"inputs": state.normalised_inputs(project, mid, reg), "upstream": upstream_values}

    if store is not None and use_cache and spec.history is None:
        hit = store.lookup(key)
        if hit is not None:
            cred = [CredibilityRecord.model_validate(c) for c in (hit["credibility"] or [])]
            return finish("solved", hit["result"], hit["warnings"] or [], cred, None, engines, key, True,
                          hit["id"], hit["duration_s"] or 0.0, hit["started_utc"] or started,
                          hit["finished_utc"] or utc_now())
    if only_stored:
        return None

    error = None
    values: dict = {}
    warnings: list[str] = []
    cred: list[CredibilityRecord] = []
    try:
        out = spec.solver(inputs, upstream_values, settings_used, ctx)
        if isinstance(out, dict):
            out = SolverOutput(values=out)
        values, warnings = dict(out.values), [str(w) for w in out.warnings]
        cred = [c if isinstance(c, CredibilityRecord) else CredibilityRecord.model_validate(c)
                for c in out.credibility]
        if not _finite(values):
            raise PipelineError("NON_FINITE_RESULT", "the solver returned NaN or infinite values",
                                fix="report this as a bug with the project file")
        canonical_json(values)                      # JSON-able, or the error below
    except JobCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - any solver failure becomes a stored, failed result
        error = _error_from(exc)
        values, warnings, cred = {}, [], []
    dur = time.perf_counter() - t0
    finished = utc_now()
    status = "failed" if error else "solved"
    run_id = None
    if store is not None:
        run_id = store.record(
            module=mid, kind="solve", status=status, cache_key=key, input_hash=eff, own_input_hash=own,
            inputs=inputs_doc, versions=engines, settings=settings_used,
            values=None if error else spec.history(values) if spec.history is not None else values, warnings=None if error else warnings,
            credibility=None if error else [c.model_dump(mode="python") for c in cred],
            error=None if error is None else error.model_dump(), started_utc=started, finished_utc=finished,
            duration_s=dur, project_name=project.project.name, design=snapshot.take(project, reg), project_key=project.project.created_utc)
    return finish(status, values, warnings, cred, error, engines, key, False, run_id, dur, started, finished)


def bring_back(project: Any, store: Any, registry: Registry | None = None, settings: dict | None = None) -> list[str]:
    """T31 (EXP-02): every module that is not solved and whose inputs, upstream values, engines and settings match a stored run gets that run's result. Nothing is solved. Returns the modules filled."""
    reg = _reg(registry)
    out = []
    for m in reg.topo_order(project):
        if m not in reg or reg.get(m).solver is None or reg.get(m).history is not None or state.status(project, m, reg) == "solved":
            continue
        if any(state.status(project, d, reg) != "solved" for d in reg.deps_of(project, m) if d in project.modules and reg.get(d).solver is not None):
            continue
        if _solve_one(project, m, reg, store, True, settings, None, only_stored=True) is not None:
            out.append(m)
    return out


def solve(project: Any, target: str, *, registry: Registry | None = None, store: Any = None,
          use_cache: bool = True, force: bool = False, upstream: bool = True,
          settings: dict | None = None, ctx: Any = None) -> list[Outcome]:
    """Solve `target` (and stale/unsolved upstream modules first). Returns one Outcome per module;
    stops at the first failure."""
    reg = _reg(registry)
    spec = reg.get(target)
    if target not in project.modules:
        raise PipelineError("NO_INPUTS", f"the project has no inputs for '{target}'", field=target)
    if spec.solver is None:
        raise PipelineError("NO_SOLVER", f"module '{target}' has no solver yet (built in {spec.task})",
                            field=target)
    order = plan(project, target, reg) if upstream else [target]
    for m in order[:-1]:
        if reg.get(m).solver is None:
            raise PipelineError("NO_SOLVER", f"upstream module '{m}' must be solved first but has no solver "
                                             f"yet (built in {reg.get(m).task})", field=m)
    if not force and order == [target] and state.status(project, target, reg) == "solved":
        r = project.results[target]
        return [Outcome(target, "already-solved", r.provenance.cache.hit, r.provenance.cache.run_id, None, 0.0)]
    outcomes = []
    for m in order:
        if ctx is not None:
            ctx.check_cancelled()
        o = _solve_one(project, m, reg, store, use_cache, settings if m == target else None, ctx)
        outcomes.append(o)
        if o.status == "failed":
            break
    return outcomes


def solve_all(project: Any, *, registry: Registry | None = None, store: Any = None,
              use_cache: bool = True, ctx: Any = None) -> list[Outcome]:
    """Solve every module with a solver that is Unsolved or Stale, dependencies first."""
    reg = _reg(registry)
    outcomes = []
    for m in reg.topo_order(project):
        if m not in reg or reg.get(m).solver is None or reg.get(m).manual:
            continue
        if state.status(project, m, reg) in ("unsolved", "stale"):
            if ctx is not None:
                ctx.check_cancelled()
            outcomes.append(_solve_one(project, m, reg, store, use_cache, None, ctx))
    return outcomes


# T31: how long a solve took, on how many workers it ran and what the network guard counted, are no results: a run of the same case differs in them every time
TIMES = ("run_s", "seconds", "solve_s", "wall_s", "elapsed_s", "runtime_s", "ms_per_iteration", "timing", "network")


def untimed(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: untimed(x) for k, x in v.items() if k not in TIMES}
    return [untimed(x) for x in v] if isinstance(v, (list, tuple)) else v


def rerun(store: Any, run_id: int, registry: Registry | None = None, ctx: Any = None) -> dict[str, Any]:
    """EXP-03: re-run a stored case from its stored inputs; compare with the stored values."""
    reg = _reg(registry)
    run = store.get(run_id)
    spec = reg.get(run["module"])
    if spec.solver is None:
        raise PipelineError("NO_SOLVER", f"module '{run['module']}' has no solver")
    raw = run["inputs"]["inputs"]
    inputs: Any = spec.input_model.model_validate(raw) if spec.input_model else dict(raw)
    engines = {**base_engines(), **(spec.engines() if spec.engines else {})}
    t0 = time.perf_counter()
    started = utc_now()
    out = spec.solver(inputs, run["inputs"]["upstream"], run["settings"], ctx)
    if isinstance(out, dict):
        out = SolverOutput(values=out)
    dur = time.perf_counter() - t0
    if spec.history is not None:
        out.values = spec.history(out.values)
    kept = store.design_of(run_id)
    new_id = store.record(module=run["module"], kind="rerun", status="solved", cache_key=run["cache_key"]
                          if engines == run["versions"] else sha256_of({"rerun_of": run_id, "engines": engines}),
                          input_hash=run["input_hash"], own_input_hash=run["own_input_hash"],
                          inputs=run["inputs"], versions=engines, settings=run["settings"], values=out.values,
                          warnings=list(out.warnings),
                          credibility=[c.model_dump(mode="python") if isinstance(c, BaseModel) else c
                                       for c in out.credibility],
                          started_utc=started, finished_utc=utc_now(), duration_s=dur, project_name=run["project_name"],
                          design=store.design(kept[0]) if kept else None, project_key=kept[1] if kept else None)
    same = run["result"] is not None and canonical_json(untimed(out.values)) == canonical_json(untimed(run["result"]))
    return {"run_id": new_id, "of": run_id, "identical": same, "engines_changed": engines != run["versions"],
            "duration_s": dur}
