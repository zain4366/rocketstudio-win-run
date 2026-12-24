"""Motors for the T21a tests: grain segments of different propellants, solved outside the engine by tools/t21a/segment_sum.py."""

from __future__ import annotations

import copy
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "tools" / "t21a") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools" / "t21a"))
import segment_sum  # noqa: E402

NAMES = ("Slow one", "Steep one")


def two() -> dict:
    """Three BATES segments; the middle one burns another propellant with another exponent. The propellants have names."""
    m = segment_sum.motor_inputs(segment_sum.STACKS["different_exponents"])
    m["propellant"]["name"], m["more_propellants"][0]["name"] = NAMES
    return m


def one() -> dict:
    """The same three segments, all of the motor's own propellant."""
    m = two()
    m.pop("more_propellants")
    for s in m["segments"]:
        s.pop("propellant_key", None)
    return m


def solve(inputs: dict, settings: dict | None = None):
    from rocketstudio.solid import checks
    return checks.solve(copy.deepcopy(inputs), settings)


@lru_cache(maxsize=None)
def _solved(which: str):
    return solve({"two": two, "one": one}[which]())


def solved(which: str) -> dict:
    """The values of `two` or `one`, solved once for all tests: do not change them."""
    return _solved(which).values
