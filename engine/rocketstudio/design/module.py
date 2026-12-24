"""DES-01 / DES-05 / DES-12: the design module's solver (module id "design", project inputs =
modules.design.inputs = a design, see model.py and inputs.py).

Solved values: structure mass, CG and inertia tensor (with RocketPy's I11, I22, I33 and products), the
length and reference diameter, one row per component (own and subtree mass and CG, instances,
override used), the geometry warnings with the components they name, and (T13) the motors of the active
motor configuration on the rocket's mounts with the lift-off and burnout mass properties
(rocketstudio.design.mounts.link: a mount's name is the id of the component that holds it), and the
normalized design itself, so the solvers downstream (aero, recovery, flight) read exactly the rocket this
result is for.

Registered in core.modules.PROVIDERS from T13 (ADR-011 decision 8) with the pydantic input model
DesignInputs. The module depends on motor_library when the rocket has a motor mount and the project has
motor configurations (core.modules.DECLARED), so a motor change marks it, aero and flight Stale (UX-X1).
"""

from __future__ import annotations

from typing import Any

from ..core.modules import SolverOutput
from . import checks, massprops, model, mounts
from .inputs import DesignInputs

MODULE_ID = "design"


def solve(inputs: Any, upstream: dict, settings: dict, ctx: Any) -> SolverOutput:
    """DES-05: mass properties and geometry warnings of the project's rocket."""
    if isinstance(inputs, DesignInputs):
        design = inputs.design()
    else:
        design = model.normalize_design(inputs if isinstance(inputs, dict) else dict(inputs))
    link = mounts.link(design, upstream.get("motor_library")) if upstream.get("motor_library") else None
    res = massprops.compute(design, (link or {}).get("motors") or None)
    warns = checks.check(design)
    values = {"structure": res["structure"], "length_m": res["length_m"], "reference_diameter_m": res["reference_diameter_m"],
              "components": res["components"], "geometry_warnings": warns, "design": design}
    if link is not None:
        values["motors"] = {"configuration": link["configuration"], "linked": link["linked"], "by_mount": link["motors"]}
        for k in ("launch", "burnout"):
            if k in res:
                values[k] = res[k]
    out_warn = [w["message"] for w in warns] + ((link or {}).get("warnings") or [])
    return SolverOutput(values=values, warnings=out_warn)


def has_motor_mount(inputs: Any) -> bool:
    """Dynamic dependency (core.modules): the rocket holds a motor."""
    try:
        return any(c.get("motor_mount") is not None for c, _ in model.walk((inputs or {}).get("rocket") or {}))
    except (AttributeError, TypeError, KeyError):
        return False


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, DesignInputs, None, task="T13")
