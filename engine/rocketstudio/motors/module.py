"""MOT-04: motor configurations, the project's one place for "which motors fly" (module motor_library).

Project inputs (modules.motor_library.inputs), SI:
  motors          {key: embedded motor}: the curve and masses of every motor a configuration uses,
                  copied from the library when the user picks it ("Use in flight"), so the project
                  solves the same on any computer; origin, licence and source travel with it.
                  "project:solid" is not listed here: it is the project's own solid motor, read from
                  the solid result (the module then depends on solid, and a change there marks the
                  configurations Stale)
  configurations  [{id, name, stages: [{name, mounts: [{motor, count, ejection_delay, ignition_delay_s,
                  name}]}]}], stages from the bottom (first to burn) up; a cluster is `count` identical
                  motors of one mount lit together; ejection_delay in s after burnout, "plugged" (no
                  ejection charge) or null (not set)
  active          id of the configuration in use
T11's rocket model maps its motor mounts to these stages and mounts; T15's flight reads the solved
values (inputs.motor.source = "motor_library" in the flight module), so both read the same data.

Solved values: per configuration and stage, each mount with its cluster curve (thrust x count),
total impulse, class and designation of the cluster (units.motor_class, units.motor_designation),
burn time, masses x count, delay; per stage and configuration the total impulse and class.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..core.modules import SolverOutput
from .. import units
from . import curve

MODULE_ID = "motor_library"
PROJECT_SOLID = "project:solid"
ORIGINS = ("generic", "user", "thrustcurve", "project", "thrustcurve_bundled")
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmbeddedMotor(_M):
    designation: str = Field(min_length=1, max_length=64)
    manufacturer: str = Field("", max_length=64)
    diameter_m: float = Field(gt=0, le=2.0)
    length_m: float = Field(gt=0, le=10.0)
    total_mass_kg: float | None = Field(None, ge=0)
    propellant_mass_kg: float | None = Field(None, ge=0)
    delays: str = Field("", max_length=64)
    points: list[list[float]] = Field(min_length=2, max_length=5000)
    origin: Literal["generic", "user", "thrustcurve"]
    licence: str = Field("unknown", max_length=16)
    source: str = Field("", max_length=300)
    badge: str | None = None

    @field_validator("points")
    @classmethod
    def _curve(cls, v: list[list[float]]) -> list[list[float]]:
        last = -1.0
        for p in v:
            if len(p) != 2 or not all(isinstance(x, (int, float)) for x in p):
                raise ValueError("each point is [time s, thrust N]")
            t, f = float(p[0]), float(p[1])
            if not (t >= 0 and f >= 0) or t < last or t != t or f != f or t > 1e5 or f > 1e9:
                raise ValueError("times must not decrease; time and thrust must be finite and not negative")
            last = t
        if curve.impulse(v) <= 0:
            raise ValueError("the curve has no impulse")
        return v


class Mount(_M):
    motor: str = Field(min_length=1, max_length=120)
    count: int = Field(1, ge=1, le=64)
    ejection_delay: float | Literal["plugged"] | None = None
    ignition_delay_s: float = Field(0.0, ge=0, le=600)
    name: str = Field("", max_length=64)

    @field_validator("ejection_delay")
    @classmethod
    def _delay(cls, v):
        if isinstance(v, (int, float)) and not isinstance(v, bool) and not (0.0 <= float(v) <= 60.0):
            raise ValueError("an ejection delay is 0 to 60 s after burnout, or \"plugged\"")
        return v


class Stage(_M):
    name: str = Field("", max_length=64)
    mounts: list[Mount] = Field(default_factory=list, max_length=16)


class Configuration(_M):
    id: str = Field(pattern=ID_RE.pattern)
    name: str = Field("", max_length=80)
    stages: list[Stage] = Field(min_length=1, max_length=8)


class MotorLibraryInputs(_M):
    motors: dict[str, EmbeddedMotor] = Field(default_factory=dict)
    configurations: list[Configuration] = Field(default_factory=list, max_length=64)
    active: str | None = None

    @model_validator(mode="after")
    def _refs(self):
        ids = [c.id for c in self.configurations]
        if len(set(ids)) != len(ids):
            raise ValueError("configuration ids must be unique")
        if self.active is not None and self.active not in ids:
            raise ValueError(f"active configuration {self.active!r} is not one of {ids}")
        for c in self.configurations:
            for s in c.stages:
                for m in s.mounts:
                    if m.motor != PROJECT_SOLID and m.motor not in self.motors:
                        raise ValueError(f"configuration {c.id}: motor {m.motor!r} is not in the project's motors")
        for k in self.motors:
            if not ID_RE.match(k):
                raise ValueError(f"motor key {k!r} has characters that are not allowed")
        return self


def uses_solid(inputs: Any) -> bool:
    """Dynamic dependency (core.modules): a configuration flies the project's own solid motor."""
    try:
        for c in (inputs or {}).get("configurations") or []:
            for s in c.get("stages") or []:
                for m in s.get("mounts") or []:
                    if isinstance(m, dict) and m.get("motor") == PROJECT_SOLID:
                        return True
    except AttributeError:
        return False
    return False


def solid_motor(values: dict) -> dict[str, Any]:
    """The project's solid motor as a configuration uses it: read from the solid result through
    rocketstudio.solid.export (masses, dimensions, designation) and the stored curve; nothing is
    recomputed (T9 carry-over)."""
    from ..solid import export
    em = export.eng_motor(values)
    cur = values["nominal"]["curves"]
    pts = [[float(t), float(f)] for t, f in zip(cur["t_s"], cur["thrust_amb_N"])]
    return {"designation": em["designation"], "manufacturer": em["manufacturer"], "diameter_m": em["diameter_m"],
            "length_m": em["length_m"], "total_mass_kg": em["total_mass_kg"], "propellant_mass_kg": em["propellant_mass_kg"],
            "delays": "P", "points": pts, "origin": "project", "licence": "app", "badge": values.get("badge") or "ESTIMATE",
            "source": f"this project's solid motor ({values.get('source', '')})"[:300],
            "nominal": {k: values["nominal"].get(k) for k in ("total_impulse_Ns", "average_thrust_N", "burn_time_s", "peak_thrust_N")}}


def _check_delay(m: Mount, motor: dict, where: str, warnings: list[str]) -> None:
    d = m.ejection_delay
    if d is None or d == "plugged":
        return
    info = curve.parse_delays(motor.get("delays") or "")
    if info["seconds"] and not any(abs(float(d) - s) < 1e-9 for s in info["seconds"]):
        warnings.append(f"{where}: ejection delay {float(d):g} s is not one the motor lists ({motor.get('delays')}); "
                        "check that the delay can be drilled or set to it")
    elif not info["seconds"] and info["plugged"]:
        warnings.append(f"{where}: the motor is listed as plugged (no ejection charge) but a {float(d):g} s delay is set")


def solve(inputs: MotorLibraryInputs, upstream: dict, settings: dict, ctx: Any) -> SolverOutput:
    """MOT-04 through the pipeline: every configuration resolved to curves and totals."""
    warnings: list[str] = []
    motors: dict[str, dict] = {k: m.model_dump(mode="python") for k, m in inputs.motors.items()}
    if any(m.motor == PROJECT_SOLID for c in inputs.configurations for s in c.stages for m in s.mounts):
        sv = upstream.get("solid")
        if not sv or "nominal" not in sv:
            from ..core.modules import ModuleError
            raise ModuleError("NO_SOLID_RESULT", "a configuration uses this project's solid motor, which is not solved",
                              fix="solve the Solid Motor page first", field="configurations")
        motors[PROJECT_SOLID] = solid_motor(sv)
    confs = []
    for c in inputs.configurations:
        stages = []
        c_it = 0.0
        for si, s in enumerate(c.stages):
            mounts = []
            s_it = 0.0
            for mi, m in enumerate(s.mounts):
                mo = motors[m.motor]
                st = curve.stats(mo["points"])
                cl_it = st["total_impulse_Ns"] * m.count
                where = f"{c.name or c.id}, stage {si + 1}{(' ' + s.name) if s.name else ''}, mount {mi + 1}"
                _check_delay(m, mo, where, warnings)
                if mo.get("licence") in ("other", "unknown"):
                    warnings.append(f"{where}: {mo['designation']} is a ThrustCurve file with licence '{mo['licence']}': "
                                    "this project file carries its curve; keep it for your own use")
                mounts.append({"motor": m.motor, "designation": mo["designation"], "manufacturer": mo.get("manufacturer", ""),
                               "origin": mo.get("origin"), "licence": mo.get("licence"), "badge": mo.get("badge"), "count": m.count,
                               "name": m.name, "ejection_delay": m.ejection_delay, "ignition_delay_s": m.ignition_delay_s,
                               "motor_total_impulse_Ns": st["total_impulse_Ns"], "total_impulse_Ns": cl_it,
                               "class": units.motor_class(cl_it), "class_designation": units.motor_designation(cl_it, st["average_thrust_N"] * m.count),
                               "motor_class": st["class"], "burn_time_s": st["burn_time_s"], "average_thrust_N": st["average_thrust_N"] * m.count,
                               "peak_thrust_N": st["peak_thrust_N"] * m.count, "diameter_m": mo["diameter_m"], "length_m": mo["length_m"],
                               "total_mass_kg": None if mo.get("total_mass_kg") is None else mo["total_mass_kg"] * m.count,
                               "propellant_mass_kg": None if mo.get("propellant_mass_kg") is None else mo["propellant_mass_kg"] * m.count,
                               "thrust_curve": curve.scaled(curve.full(mo["points"]), m.count)})
                s_it += cl_it
            stages.append({"name": s.name, "index": si + 1, "mounts": mounts, "total_impulse_Ns": s_it,
                           "class": units.motor_class(s_it) if s_it > 0 else None})
            c_it += s_it
        confs.append({"id": c.id, "name": c.name, "stages": stages, "total_impulse_Ns": c_it,
                      "class": units.motor_class(c_it) if c_it > 0 else None})
    if not inputs.configurations:
        warnings.append("no motor configuration yet: pick a motor and press \"Use in flight\"")
    values = {"configurations": confs, "active": inputs.active or (confs[0]["id"] if confs else None),
              "class_implementation": "rocketstudio.units.format.motor_class",
              "note": "Cluster thrust = count x motor thrust (identical motors lit together); stage and configuration "
                      "totals add the clusters. Burn times and delays are per mount."}
    return SolverOutput(values=values, warnings=warnings)


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, MotorLibraryInputs, None, task="T10")
