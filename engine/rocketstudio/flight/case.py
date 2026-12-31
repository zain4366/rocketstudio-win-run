"""T23a: a project's flight as plain data, solved in memory. The motor finder (MOT-05), the drag calibration (FLT-23) and the go/no-go check
(FLT-24) all fly the project many times with one thing changed; each starts from this one case:

  {design, ml, aero, env, inputs}   what flight.module.run_3dof and run_6dof take

Nothing is stored: the project's own results, their hashes and the run database stay as they are.
"""

from __future__ import annotations

from typing import Any


class CaseError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", status: int = 409):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def of_project(project: Any, recovery: bool = False) -> dict:
    """The case of a project (rocketstudio.core.schema.Project); raises CaseError when it has no rocket or a module cannot be solved. With `recovery`
    also the recovery module's values (the parts that land)."""
    from ..core import pipeline
    from ..core.schema import ModuleData
    from . import environment
    from .module import FlightInputs
    p = project.model_copy(deep=True)
    if "design" not in p.modules:
        raise CaseError("NO_ROCKET", "the project has no rocket yet", "", "build or import a rocket first", "design")
    for m in ("aero", "environment", "motor_library", *(("recovery",) if recovery else ())):
        if m not in p.modules:
            p.modules[m] = ModuleData(inputs={})
    for m in ("motor_library", "aero", *(("recovery",) if recovery else ())):
        for o in pipeline.solve(p, m, use_cache=False):
            if o.status == "failed" and o.module != "recovery":
                e = o.error or {}
                raise CaseError(e.get("code") or "NOT_SOLVED", e.get("message") or f"{m} could not be solved", e.get("why", ""), e.get("fix", ""), e.get("field", ""))
    return {"design": p.results["design"].values["design"], "ml": p.results["motor_library"].values, "aero": p.results["aero"].values,
            "env": environment.resolve(p.modules["environment"].inputs or {}),
            "inputs": FlightInputs.model_validate(p.modules["flight"].inputs if "flight" in p.modules else {}),
            **({"recovery": p.results["recovery"].values if "recovery" in p.results else None} if recovery else {})}


def with_motors(case: dict, ml: dict) -> dict:
    """The case with other motors: the power-on base drag follows the motors' diameter, as a new solve of the aerodynamics would give."""
    from ..aero import drag, flowfield, geometry, module as am, stability
    from ..design import mounts
    aero, link = case["aero"], mounts.link(case["design"], ml, _config(case, ml))
    if aero.get("drag") and (aero.get("condition") or {}).get("altitude_m") is not None:
        stages, _ = am.configuration(case["design"], None)
        model = geometry.build(case["design"], stages)
        areas = stability.motor_base_areas(case["design"], model, link["motors"] or None)
        air = drag.isa(aero["condition"]["altitude_m"])
        on = drag.curve(model, am.MACH_GRID, air, True, areas) if areas else dict(aero["drag"]["power_off"], power_on=True)
        aero = {**aero, "drag": {**aero["drag"], "power_on": on}}
        curve = (aero.get("flight_curves") or {}).get("cd")
        if curve and curve.get("source") == "cfd":                     # AER-04 (T29)
            aero["flight_curves"] = {**aero["flight_curves"], "cd": flowfield.with_motor_areas(model, curve, air, areas)}
    return {**case, "ml": ml, "aero": aero}


def _config(case: dict, ml: dict) -> str | None:
    c = case["inputs"].configuration
    return c if c and any(x.get("id") == c for x in ml.get("configurations") or []) else None


def fly_fast(case: dict, variant: Any = None, inputs: Any = None, env: dict | None = None, keep: bool = False) -> dict:
    """One 3-DOF flight of the case (flight.module.run_3dof)."""
    from .module import run_3dof
    return run_3dof(case["design"], case["ml"], case["aero"], env or case["env"], inputs or case["inputs"], variant, keep=keep)
