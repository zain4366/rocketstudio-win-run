"""Shared by the T31 tests: example projects, a history filled by real solves, and a small app whose history that is."""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path

from rocketstudio.core import pipeline, snapshot
from rocketstudio.core.schema import ModuleData
from rocketstudio.core.store import RunStore
from rocketstudio.io import project_file

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "examples"
L1, KNSB, THREE = "l1-generic-h", "knsb-dual-deploy", "three-stage-model"
FAST = ("motor_library", "design", "aero", "environment")


@lru_cache(maxsize=8)
def _text(name: str) -> str:
    return (EXAMPLES / f"{name}.rocketstudio").read_text(encoding="utf-8")


def example(name: str = L1):
    return project_file.loads(_text(name))


def text(project) -> str:
    return snapshot.text(snapshot.take(project))


def fins(project, span_m: float) -> None:
    """Changes one number of the rocket."""
    def walk(c):
        for x in c.get("children") or []:
            if x.get("type") == "trapezoid_fins":
                x["span_m"] = span_m
            walk(x)
    walk(project.modules["design"].inputs["rocket"])


def solve(project, store, *modules, **kw):
    for m in modules:
        out = pipeline.solve(project, m, store=store, upstream=False, **kw)[-1]
        assert out.status != "failed", (m, out.error)


def newest(store) -> int:
    return store.list(limit=1)[0]["id"]


__all__ = ["EXAMPLES", "FAST", "KNSB", "L1", "ModuleData", "ROOT", "RunStore", "THREE", "copy", "example", "fins", "json", "newest", "pipeline", "project_file", "snapshot", "solve", "text"]
