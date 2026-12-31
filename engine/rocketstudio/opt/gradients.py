"""OPT-05 (T30): the local sensitivity table: how apogee, max Mach, rail-exit speed, stability margin, landing distance and total
impulse answer to every numeric input of the project. PLAN 8.20; ADR-033.

One run of the differentiated solvers (rocketstudio.opt.ad) gives the derivatives of all outputs by all inputs. The values of that
run are the flight's own numbers, and the table is refused where they are not: a derivative of something else would be worse than
none.

A derivative has a unit that says little ("metres of apogee per metre of span"), so every row also carries what one small step of the
input does: one per cent of its value, or, where a per cent means nothing (an angle, a position, a value of 0), one degree, a
millimetre, ten grams and the like. The table is ranked by that effect.

`shares` puts the Monte Carlo's twelve parameters next to MC-04: with the spread of each parameter, a rocket that answered in a
straight line would owe the share (derivative x standard deviation)^2 of its scatter to it. That is what MC-04's first-order index
measures from many flights, so the two columns can be compared; where they differ, the rocket does not answer in a straight line.
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable

import numpy as np

from . import chain, variables
from .ad.dual import value
from .ad.rules import NOTES

OUTPUTS = chain.SENSITIVITY_OUTPUTS
SAME = 1e-9                         # the run's values against the flight's
# the step of an input whose per cent says nothing: a position or an angle, or anything that is 0 now
STEP = {"length": (1e-3, "+1 mm"), "altitude": (10.0, "+10 m"), "angle": (math.radians(1.0), "+1°"), "angle_deg": (1.0, "+1°"), "mass": (1e-2, "+10 g"), "density": (10.0, "+10 kg/m³"), "time": (0.1, "+0.1 s"),
        "pressure": (1e4, "+10 kPa"), "temperature": (1.0, "+1 K"), "volume": (1e-6, "+1 cm³"), "area": (1e-4, "+1 cm²"), "speed": (1.0, "+1 m/s"), "acceleration": (0.01, "+0.01 m/s²"),
        "surface_density": (0.01, "+10 g/m²"), "line_density": (1e-3, "+1 g/m"), "ratio": (0.01, "+0.01")}
NO_PER_CENT = ("angle", "angle_deg")
PER_CENT = 0.01


class GradientError(chain.ChainError):
    pass


def step_of(v: variables.Variable) -> tuple[float, str]:
    if v.value != 0.0 and v.kind not in NO_PER_CENT and v.path[-1] != "offset" and v.module != "spread":
        return PER_CENT * abs(v.value), "+1 %"
    if v.module == "spread" and v.value == 1.0:
        return PER_CENT, "+1 %"
    return STEP[v.kind]


def _run(world: Any, data: dict, vs: list[variables.Variable], motors: Any, watch: Callable[[], None] | None) -> dict:
    source = chain.Twin(world)
    source.watch = watch
    world.kit.notes.clear()
    return chain.evaluate(source, variables.with_values(data, vs, world.kit.seeds([v.value for v in vs])), motors=motors)


def _finite(r: dict, n: int) -> np.ndarray:
    ok = np.ones(n, bool)
    for k in chain.OUTPUTS:
        if hasattr(r.get(k), "d"):
            ok &= np.isfinite(r[k].d)
    return ok


def table(project: Any, configuration: str | None = None, watch: Callable[[], None] | None = None, on_step: Callable[[float, str], None] | None = None) -> dict:
    """The derivatives of OUTPUTS by every input. Raises ChainError where the project has nothing to fly."""
    from .ad import twin
    t0 = time.perf_counter()
    step = on_step or (lambda fraction, message: None)
    data = chain.complete_inputs(project, configuration)
    step(0.02, "flying the project")
    try:
        flight = chain.evaluate(chain.PRODUCTION, data)
    except Exception as exc:  # noqa: BLE001 - whatever stops the flight stops the table, with the same words
        raise GradientError("NOT_FLOWN", f"the project does not fly: {getattr(exc, 'message', None) or exc}"[:300], fix="solve the flight first and follow what its page says", field="flight") from None
    everything = variables.of_project(data, chain.devices(data))
    left: list[tuple[variables.Variable, str]] = []
    vs, world, r = everything, twin.world(), None
    step(0.1, f"working out the derivatives by {len(vs)} inputs in one run")
    # a material that was never chosen has the weight 0: one step of it would say what choosing one does, which is no small step. Other inputs may have no derivative at 0
    # (a size of 0): if one spoils the run for the others, it is taken again without them
    unset = [v for v in everything if v.value == 0.0 and v.path[-1] == "density"]
    zeros = [v for v in everything if v.value == 0.0]
    for without in (unset, zeros):
        gone = {v.id for v in without}
        vs = [v for v in everything if v.id not in gone]
        try:
            r = _run(world, data, vs, None, watch)
        except NotImplementedError as exc:
            raise GradientError("NO_RULE", "a step of this project's flight has no derivative rule", str(exc), "the design optimiser's derivative-free method works without derivatives", "") from None
        except (ArithmeticError, ValueError) as exc:
            if len(gone) == len(zeros):
                raise GradientError("NOT_DIFFERENTIABLE", f"the derivatives of this flight could not be worked out: {getattr(exc, 'message', None) or exc}"[:300]) from None
            continue
        if any(not math.isfinite(value(r[k])) for k in OUTPUTS if r[k] is not None):
            continue
        left = [(v, "no material is chosen" if v.path[-1] == "density" else "0 now, and without a derivative there") for v in without]
        break
    if r is None:
        raise GradientError("NOT_DIFFERENTIABLE", "the derivatives of this flight could not be worked out")
    for k in chain.OUTPUTS:
        a, b = r[k], flight[k]
        if (a is None) != (b is None) or (b is not None and abs(value(a) - b) > SAME * max(abs(b), 1e-12)):
            raise GradientError("OTHER_FLIGHT", f"the run with derivatives gave another {chain.OUTPUTS[k][0].lower()} ({value(a)}) than the flight ({b}), so its derivatives are not shown", fix="report this project")
    ok = _finite(r, len(vs))
    rows = []
    for i, v in enumerate(vs):
        if not ok[i]:
            left.append((v, "at a kink of the flight: its derivative is infinite or different on both sides"))
            continue
        size, words = step_of(v)
        d = {k: float(r[k].d[i]) if hasattr(r[k], "d") else 0.0 for k in OUTPUTS}
        rows.append({**v.as_dict(), "step": size, "step_words": words, "derivative": d, "effect": {k: d[k] * size for k in OUTPUTS},
                     "elasticity": {k: d[k] * v.value / flight[k] if v.value and flight[k] else None for k in OUTPUTS}})
    return {"outputs": {k: flight[k] for k in OUTPUTS}, "rows": rows, "left_out": [{**v.as_dict(), "why": why} for v, why in left], "notes": [NOTES[n] for n in sorted(world.kit.notes) if n in NOTES],
            "nominal": _nominal(data, flight["length_m"]), "inputs": len(everything), "seconds": time.perf_counter() - t0, "configuration": data["motor_library"].get("active")}


def _nominal(data: dict, length: float) -> dict[str, float]:
    """What the Monte Carlo's default spreads of the mass and the CG are shares of (mc.params.resolve)."""
    from ..design import massprops
    return {"structure_mass_kg": float(massprops.structure(data["design"])["body"].m), "length_m": float(length)}


def ranked(rows: list[dict], output: str) -> list[dict]:
    """The rows by the size of their effect on one output, those without any left out."""
    return sorted((r for r in rows if r["effect"][output] != 0.0), key=lambda r: -abs(r["effect"][output]))


def shares(rows: list[dict], spreads: dict[str, float], output: str) -> dict[str, float]:
    """{Monte Carlo parameter: its share of the scatter of `output`} if the rocket answered in a straight line; `spreads`: {parameter: standard deviation}."""
    d = {r["id"].removeprefix("spread:"): r["derivative"][output] for r in rows if r["module"] == "spread"}
    parts = {k: (d[k] * sd) ** 2 for k, sd in spreads.items() if k in d}
    whole = sum(parts.values())
    return {k: p / whole for k, p in parts.items()} if whole > 0 else {}
