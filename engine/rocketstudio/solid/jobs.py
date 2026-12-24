"""Solid motor computations as jobs (PLAN 9; T7 carry-over: burnback maps and sizing must be
cancellable so that T9 can run them from the pages).

Job functions have the signature fn(ctx, **params) of rocketstudio.core.jobs: ctx.progress and
ctx.check_cancelled are passed down into the burnback map (between heap batches of our own fast
marching, around the scikit-fmm call, between chunks of the contour extraction), the web march
and the sizing iterations, so a cancel ends the job with JobCancelled and nothing is stored.
T9 registers JOB_KINDS with the sidecar (rocketstudio.api is not touched in T8); a solid motor in
a project is also solved by the existing "project.solve" job, which passes its ctx to the solver.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from . import module


def _validate(params: Any) -> dict:
    if not isinstance(params, Mapping) or not isinstance(params.get("inputs"), Mapping):
        raise ValueError("params must be {inputs: {...solid motor inputs...}, settings: {...}}")
    settings = params.get("settings") or {}
    if not isinstance(settings, Mapping):
        raise ValueError("settings must be an object")
    return {"inputs": dict(params["inputs"]), "settings": dict(settings)}


def _run(ctx: Any, inputs: dict, settings: dict, mode: str) -> dict:
    m = module.SolidInputs.model_validate(dict(inputs, mode=mode))
    out = module.solve(m, {}, settings, ctx)
    return {"values": out.values, "warnings": out.warnings,
            "credibility": [c.model_dump(mode="python") for c in out.credibility]}


def job_simulate(ctx: Any, inputs: dict, settings: dict | None = None) -> dict:
    """SOL-03/SOL-05 as a job: burnback and ballistics of the given segments."""
    return _run(ctx, inputs, settings or {}, "grain")


def job_size(ctx: Any, inputs: dict, settings: dict | None = None) -> dict:
    """SOL-01 sizing as a job."""
    return _run(ctx, inputs, settings or {}, "sizing")


JOB_KINDS: dict[str, tuple[Callable[[Any], dict], Callable]] = {
    "solid.simulate": (_validate, job_simulate),
    "solid.size": (_validate, job_size),
}
