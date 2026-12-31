"""Shared by the T29 tests: solved motors, a small rocket, and flows that take a few seconds."""

from __future__ import annotations

import copy
import math
from functools import lru_cache
from pathlib import Path

from rocketstudio.cfd_host import body as B
from rocketstudio.cfd_host import module as cm
from rocketstudio.cfd_host import port as P
from rocketstudio.core import pipeline
from rocketstudio.io import project_file
from rocketstudio.solid import checks
from t21a_helpers import segment_sum

EXAMPLES = Path(__file__).resolve().parents[3] / "examples"
KNSB = "knsb-dual-deploy"
SMALL = {"map_size": 256, "web_steps": 200}


@lru_cache(maxsize=8)
def motor(name: str = "BATES x3", inhibited: str = "") -> tuple[dict, dict]:
    """(inputs, result) of a solved demo motor; inhibited: "fore", "aft" or both faces of every segment."""
    m = segment_sum.motor_inputs(segment_sum.STACKS["different_gas"]) if name == "two propellants" else copy.deepcopy(checks.demo_motors()[name])
    if inhibited:
        for s in m["segments"]:
            s["inhibited"] = {"forward": "fore" in inhibited, "aft": "aft" in inhibited}
    return m, checks.solve(m, SMALL).values


def port(name: str = "BATES x3", instant: str = "peak", inhibited: str = "", **kw) -> P.Port:
    return P.motor_at(*motor(name, inhibited), instant, **kw)


@lru_cache(maxsize=4)
def example(name: str = KNSB):
    """An example project with its rocket solved."""
    p = project_file.loads((EXAMPLES / f"{name}.rocketstudio").read_text(encoding="utf-8"))
    out = pipeline.solve(p, "design", use_cache=False)[-1]
    assert out.status == "solved", out
    return p


def model(name: str = KNSB):
    return cm.body_model(example(name).results["design"].values)


def area(radius: float) -> float:
    return math.pi * radius ** 2


__all__ = ["B", "EXAMPLES", "KNSB", "P", "SMALL", "area", "checks", "cm", "example", "model", "motor", "port"]
