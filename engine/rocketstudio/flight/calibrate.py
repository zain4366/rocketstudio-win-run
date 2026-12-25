"""FLT-23 (T23a; ADR-027 decision 6): the drag correction from a real flight.

One factor on both Cd(Mach) tables, found so that the project's own flight engine reaches the apogee that was measured. The 3-DOF, a few hundredths
of a second a flight, finds the factor; when the project flies the 6-DOF, that engine then corrects it in a few steps. A factor outside 0.5 to 2 is
refused with the reason: something else than the drag is wrong then (a wrong mass or motor, a motor that failed, a log that was read wrongly).

Everything that made the flight miss lands in this one number: the motor's own variation, the mass, the wind. So the answer says what the usual
spread of a motor's impulse alone does to the apogee; a difference smaller than that says nothing about the drag.
"""

from __future__ import annotations

import math
from typing import Any, Callable

from .case import CaseError, fly_fast

LOW, HIGH = 0.5, 2.0
TOL_FAST = 1e-6                    # on the apogee, relative
TOL = 2e-4
STEPS_6DOF = 6
IMPULSE_SPREAD = 0.02              # the Monte Carlo's default standard deviation of the thrust (mc.params thrust_scale)


def corrected(inputs: Any, factor: float, **about: Any) -> Any:
    """The flight inputs with this factor in force."""
    from .module import DragCalibration
    return inputs.model_copy(update={"drag_calibration": DragCalibration(factor=min(max(factor, LOW), HIGH), **about)})


def bare(inputs: Any) -> Any:
    """The flight inputs without any correction."""
    return type(inputs).model_validate({k: v for k, v in inputs.model_dump(mode="python").items() if k != "drag_calibration"})


def _apogee_6dof(case: dict, inputs: Any) -> float:
    from .module import impact_6dof, run_6dof
    fl, built, _ = run_6dof(case["design"], case["ml"], case["aero"], case["env"], inputs)
    return float(impact_6dof(fl, built)["apogee_agl_m"])


def _invert(f: Callable[[float], float], target: float, lo: float, hi: float) -> float | None:
    """k with f(k) = target for the falling f, by regula falsi in log k (Illinois); None when target is outside [f(hi), f(lo)]."""
    a, b = math.log(lo), math.log(hi)
    fa, fb = f(lo) - target, f(hi) - target
    if fa < 0 or fb > 0:
        return None
    side = 0
    x = a
    for _ in range(60):
        x = (fa * b - fb * a) / (fa - fb) if fa != fb else 0.5 * (a + b)
        fx = f(math.exp(x)) - target
        if abs(fx) <= TOL_FAST * target or b - a < 1e-10:
            break
        if fx > 0:
            a, fa = x, fx
            fb *= 0.5 if side == 1 else 1.0
            side = 1
        else:
            b, fb = x, fx
            fa *= 0.5 if side == -1 else 1.0
            side = -1
    return math.exp(x)


def find(case: dict, measured_apogee_m: float, progress: Callable[[float, str], None] | None = None, engine: str | None = None) -> dict:
    """{factor, engine, predicted_m (without a correction), reached_m, measured_m, difference_m, motor_spread_m, motor_spread_factor, flights}."""
    from .project_adapter import Variant
    step = progress or (lambda f, m: None)
    y = float(measured_apogee_m)
    if not (math.isfinite(y) and y > 0):
        raise CaseError("NO_APOGEE", "there is no measured apogee to correct the drag with", "", "link a log with a height, or enter the apogee", "measured_apogee_m", 422)
    base, eng = bare(case["inputs"]), engine or case["inputs"].engine
    seen: dict[float, float] = {}

    def fast(k: float) -> float:
        if k not in seen:
            seen[k] = float(fly_fast(case, inputs=corrected(base, k))["apogee_agl_m"])
        return seen[k]

    def refuse(low: bool) -> CaseError:
        a = fast(LOW if low else HIGH)
        return CaseError("NOT_THE_DRAG", f"no drag between half and twice the predicted one reaches {y:.0f} m: " + (f"even half the drag gives {a:.0f} m" if low else f"twice the drag still gives {a:.0f} m"),
                         "the drag is not what made this flight miss", "check the rocket's mass, the motor, the launch site's height and the log's units", "measured_apogee_m", 409)
    step(0.05, "looking for the drag with the 3-DOF")
    nominal = float(fly_fast(case, inputs=base)["apogee_agl_m"])
    k = _invert(fast, y, LOW, HIGH)
    if k is None:
        raise refuse(fast(LOW) < y)
    reached, n6 = fast(k), 0
    if eng == "6dof":
        step(0.3, "checking with the 6-DOF")
        nominal = _apogee_6dof(case, base)
        n6 = 1
        aim = y
        for i in range(STEPS_6DOF):
            reached = _apogee_6dof(case, corrected(base, k))
            n6 += 1
            step(0.4 + 0.5 * (i + 1) / STEPS_6DOF, f"6-DOF flight {n6}: {reached:.0f} m for {y:.0f} m")
            if abs(reached / y - 1.0) <= TOL:
                break
            aim *= y / reached                                       # what the 3-DOF must reach for the 6-DOF to reach y
            k2 = _invert(fast, aim, LOW, HIGH)
            if k2 is None:
                raise refuse(fast(LOW) < aim)
            k = k2
        else:
            raise CaseError("NOT_FOUND", "the 6-DOF did not settle on a drag for this apogee", f"the nearest flight reached {reached:.1f} m for {y:.1f} m", "try the 3-DOF engine", "engine", 409)
    step(0.95, "what the motor's own spread does")
    up, down = (float(fly_fast(case, Variant(thrust_scale=1.0 + s), corrected(base, k))["apogee_agl_m"]) for s in (IMPULSE_SPREAD, -IMPULSE_SPREAD))
    spread_m = 0.5 * abs(up - down)
    return {"factor": float(k), "engine": eng, "predicted_m": nominal, "reached_m": float(reached), "measured_m": y, "difference_m": y - nominal, "motor_spread_m": spread_m,
            "motor_spread_rel": IMPULSE_SPREAD, "within_motor_spread": abs(y - nominal) <= spread_m, "flights": {"3dof": len(seen) + 3, "6dof": n6}}
