"""Shared by the T30 tests: example projects, a small app with one of them open, and quick studies."""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path

from rocketstudio.io import project_file
from rocketstudio.opt import chain, module, optimise

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "examples"
L1, KNSB, L3, TWO = "l1-generic-h", "knsb-dual-deploy", "l3-generic-m", "rocketpy-valetudo"


@lru_cache(maxsize=8)
def _text(name: str) -> str:
    return (EXAMPLES / f"{name}.rocketstudio").read_text(encoding="utf-8")


def example(name: str = L1):
    return project_file.loads(_text(name))


def with_engine(kind: str, name: str = L1):
    """A rocket whose project also has an engine: the inputs of the engine module's own example."""
    p = example(name)
    q = example({"liquid": "liquid-lox-rp1-pressure-fed", "hybrid": "hybrid-gox-htpb-regulated"}[kind])
    p.modules[kind] = copy.deepcopy(q.modules[kind])
    return p


def names(project) -> dict[str, str]:
    """{"part|last name of the path": id} of everything the optimiser may change."""
    return {f"{v['part']}|{v['id'].rpartition(':')[2]}": v["id"] for v in module.catalog(project)}


def study(project, changes: dict[str, tuple[float, float]], goal=("apogee_m", "max", None), limits=(), method="derivative_free", flights=30, motors=None) -> dict:
    """A rocket study run in this process; `changes`: {"part|name": (least, most)}."""
    known = names(project)
    return optimise.run(project, {"goal": dict(zip(("key", "kind", "target"), goal)), "variables": [{"id": known[k], "min": a, "max": b} for k, (a, b) in changes.items()],
                                  "constraints": [dict(zip(("key", "min", "max"), c)) for c in limits], "method": method, "max_flights": flights, "motors": motors})


def text_of(inputs) -> str:
    return json.dumps(inputs, sort_keys=True, ensure_ascii=False)


__all__ = ["EXAMPLES", "KNSB", "L1", "L3", "ROOT", "TWO", "chain", "example", "module", "names", "optimise", "study", "text_of", "with_engine"]
