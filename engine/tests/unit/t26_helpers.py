"""Engines for the T26 tests."""

from __future__ import annotations

import copy
import json
from functools import lru_cache

import pytest

from rocketstudio.liquid import engine, module
from rocketstudio.liquid.library import LiquidError


def solve(d: dict) -> dict:
    """The whole engine from module inputs, checked as the app checks them."""
    return engine.solve(module.plain(module.LiquidInputs.model_validate(d)))


def preset(name: str, **more) -> dict:
    """A starting engine of the app; `more` changes parts of its sections."""
    d = module.default_inputs(name)
    for k, v in more.items():
        d[k] = {**(d.get(k) or {}), **v}
    return d


def small(**more) -> dict:
    """Oxygen and ethanol, 5 kN, fed by pressure."""
    d = {"propellant": {"oxidizer": "LOX", "fuel": "ethanol"}, "operating": {"pc_Pa": 2.0e6, "of": 1.4, "eps": 4.0}, "target": {"kind": "vacuum_thrust", "value": 5000.0}, "tanks": {"burn_time_s": 10.0}}
    for k, v in more.items():
        d[k] = {**(d.get(k) or {}), **v}
    return d


@lru_cache(maxsize=None)
def _solved(name: str) -> str:
    return json.dumps(strip(solve(small() if name == "small" else preset(name))), default=str)


def solved(name: str) -> dict:
    """The result of a starting engine, solved once per run."""
    return json.loads(_solved(name))


def strip(v: dict) -> dict:
    return {k: x for k, x in copy.copy(v).items() if k not in ("_known", "solver")}


def refused(d: dict) -> LiquidError:
    with pytest.raises(LiquidError) as e:
        solve(d)
    assert e.value.message and e.value.code
    return e.value
