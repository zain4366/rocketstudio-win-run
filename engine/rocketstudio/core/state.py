"""SH-04 (engine side): input hashes and Unsolved / Solved / Stale / Failed per module.

own hash        sha256 of the module id and its canonical inputs (normalised through the module's
                input model when it validates, so 20 and 20.0, or a different key order, do not
                change it)
effective hash  sha256 of the own hash and the effective hashes of every dependency (recursively),
                "absent" for a dependency the project does not have

A result records the effective hash it was computed from. It is Solved (or Failed) while that
equals the current effective hash and Stale otherwise, so any change to a module's inputs marks
it and every module downstream of it Stale, and undoing the change makes them Solved again.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from .canonical import sha256_of
from .modules import Registry

ABSENT = "absent"


def _reg(registry: Registry | None) -> Registry:
    return registry or Registry.default()


def normalised_inputs(project: Any, mid: str, registry: Registry | None = None) -> dict:
    """Inputs as the module's input model writes them; the raw dict if there is no model or the
    inputs do not validate yet (an invalid field must not stop hashing or saving)."""
    reg = _reg(registry)
    raw = project.modules[mid].inputs
    spec = reg.get(mid) if mid in reg else None
    if spec is not None and spec.input_model is not None:
        try:
            return spec.input_model.model_validate(raw).model_dump(mode="python")
        except ValidationError:
            return raw
    return raw


def filled_inputs(project: Any, mid: str, registry: Registry | None = None) -> dict:
    """T25: the inputs with every default the solver will use written in (a module may keep only what the user entered); the inputs as
    they are when there is no model or they do not validate. For showing and naming inputs, never for hashing or saving."""
    reg = _reg(registry)
    raw = project.modules[mid].inputs
    model = reg.get(mid).input_model if mid in reg else None
    if model is None:
        return raw
    try:
        return fill(model, raw)
    except ValidationError:
        return raw


def fill(model: Any, raw: dict) -> dict:
    """`raw` through an input model, defaults written in; ValidationError when it does not fit."""
    def plain(x: Any) -> Any:
        if hasattr(type(x), "model_fields"):
            return {**{k: plain(getattr(x, k)) for k in type(x).model_fields}, **{k: plain(v) for k, v in (x.model_extra or {}).items()}}
        if isinstance(x, dict):
            return {k: plain(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [plain(v) for v in x]
        return x
    return plain(model.model_validate(raw))


def own_hash(project: Any, mid: str, registry: Registry | None = None) -> str:
    reg = _reg(registry)
    inp = normalised_inputs(project, mid, reg)
    spec = reg.get(mid) if mid in reg else None
    if spec is not None and spec.hash_view is not None and isinstance(inp, dict):
        inp = spec.hash_view(inp)              # T15: fields that never change the result (ModuleSpec.hash_view)
    return sha256_of({"module": mid, "inputs": inp})


def effective_hash(project: Any, mid: str, registry: Registry | None = None,
                   _memo: dict | None = None) -> str:
    reg = _reg(registry)
    memo = {} if _memo is None else _memo
    if mid in memo:
        return memo[mid]
    if mid not in project.modules:
        return ABSENT
    up = upstream_hashes(project, mid, reg, memo)
    h = sha256_of({"module": mid, "own": own_hash(project, mid, reg), "upstream": up})
    memo[mid] = h
    return h


def upstream_hashes(project: Any, mid: str, registry: Registry | None = None,
                    _memo: dict | None = None) -> dict[str, str]:
    reg = _reg(registry)
    memo = {} if _memo is None else _memo
    return {d: effective_hash(project, d, reg, memo) for d in reg.deps_of(project, mid)}


def status(project: Any, mid: str, registry: Registry | None = None, _memo: dict | None = None) -> str:
    """'absent' | 'unsolved' | 'solved' | 'failed' | 'stale'."""
    if mid not in project.modules:
        return ABSENT
    res = project.results.get(mid)
    if res is None:
        return "unsolved"
    if res.input_hash != effective_hash(project, mid, registry, _memo):
        return "stale"
    return res.status


def statuses(project: Any, registry: Registry | None = None) -> dict[str, str]:
    reg = _reg(registry)
    memo: dict = {}
    order = sorted(project.modules, key=reg.sort_key)
    return {m: status(project, m, reg, memo) for m in order}


def explain(project: Any, mid: str, registry: Registry | None = None) -> list[str]:
    """Why a module is Stale ([] when it is not)."""
    reg = _reg(registry)
    if status(project, mid, reg) != "stale":
        return []
    res = project.results[mid]
    out = []
    if res.own_input_hash != own_hash(project, mid, reg):
        out.append("inputs changed")
    now = upstream_hashes(project, mid, reg)
    for d, h in now.items():
        if d not in res.upstream:
            out.append(f"upstream {d} added")
        elif res.upstream[d] != h:
            out.append(f"upstream {d} {'removed' if h == ABSENT else 'changed'}")
    for d in res.upstream:
        if d not in now:
            out.append(f"no longer depends on {d}")
    return out or ["inputs changed"]
