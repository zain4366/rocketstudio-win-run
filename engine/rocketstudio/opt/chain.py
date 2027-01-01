"""OPT-01, OPT-05 (T30): from a project's inputs to its flight numbers, through the production solvers.

`evaluate(source, data)` runs, in the pipeline's order and with the pipeline's functions, the solid motor (when the active
configuration flies the project's own), the motor library, the rocket's mass properties, the aerodynamics, the environment and the
3-DOF flight with its descent, and picks the quantities that a goal, a constraint or a gradient is about. With `PRODUCTION` as
source the numbers are floats and equal what the pages show; with a `twin(world)` the same call runs in the differentiated twin and
every answer carries its derivatives (rocketstudio.opt.ad).

Only the nominal grain temperature is burnt: the hot and cold curves do not enter the flight.
"""

from __future__ import annotations

import copy
import importlib
import math
import warnings as _warnings
from typing import Any

import numpy as np

from .ad.dual import value

# id -> (words, unit kind, SI unit)
OUTPUTS: dict[str, tuple[str, str, str]] = {
    "apogee_m": ("Apogee", "altitude", "m"),
    "max_mach": ("Max Mach", "ratio", "1"),
    "max_speed_m_s": ("Max speed", "speed", "m/s"),
    "max_acceleration_m_s2": ("Max acceleration", "acceleration", "m/s2"),
    "rail_exit_speed_m_s": ("Rail-exit speed", "speed", "m/s"),
    "stability_cal": ("Stability margin", "stability", "cal"),
    "landing_distance_m": ("Landing distance", "altitude", "m"),
    "landing_speed_m_s": ("Landing speed", "speed", "m/s"),
    "total_impulse_Ns": ("Total impulse", "impulse", "N s"),
    "liftoff_mass_kg": ("Lift-off mass", "mass", "kg"),
    "length_m": ("Rocket length", "length", "m"),
    "max_pressure_Pa": ("Max chamber pressure", "pressure", "Pa"),
}
# OPT-05: what the sensitivity table is about
SENSITIVITY_OUTPUTS = ("apogee_m", "max_mach", "rail_exit_speed_m_s", "stability_cal", "landing_distance_m", "total_impulse_Ns")


MIN_DT_S = 1e-3


class ChainError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


# ----------------------------------------------------------------------------- inputs

def _inputs(project: Any, module: str) -> dict:
    st = project.modules.get(module)
    return (st.inputs or {}) if st is not None else {}


def _full(m: Any) -> Any:
    """Every field of a validated input model, defaults included, as plain data."""
    if hasattr(type(m), "model_fields"):
        return {k: _full(getattr(m, k)) for k in type(m).model_fields}
    if isinstance(m, dict):
        return {k: _full(v) for k, v in m.items()}
    if isinstance(m, (list, tuple)):
        return [_full(v) for v in m]
    return m


def flies_project_solid(ml_inputs: dict) -> bool:
    from ..motors.module import PROJECT_SOLID
    active = ml_inputs.get("active") or next((c["id"] for c in ml_inputs.get("configurations") or []), None)
    return any(m["motor"] == PROJECT_SOLID for c in ml_inputs.get("configurations") or [] if c["id"] == active for s in c["stages"] for m in s["mounts"])


def _own_motors(project: Any, ml: dict) -> dict[str, dict]:
    """T32a: the project's hybrid motor or liquid engine where the active configuration flies it: read from its solved result, and never varied."""
    from ..core import state
    from ..core.modules import ModuleError
    from ..motors import own
    active = ml.get("active") or next((c["id"] for c in ml["configurations"]), None)
    out = {}
    for mid in own.used(ml):
        key = next(k for k, v in own.MODULE_OF.items() if v == mid)
        if key == own.SOLID:
            continue
        st = state.statuses(project).get(mid)
        r = project.results.get(mid)
        if st != "solved" or r is None:
            if any(m["motor"] == key for c in ml["configurations"] if c["id"] == active for s in c["stages"] for m in s["mounts"]):
                raise ChainError("NOT_SOLVED", f"the rocket flies {own.NAMES[key]}, which is not solved", fix=f"solve the {own.PAGES[key]} page first", field=mid)
            continue
        try:
            out[key] = own.motor(key, {mid: r.values, "_inputs": {mid: _inputs(project, mid)}})
        except ModuleError as exc:
            raise ChainError(exc.code, exc.message, exc.why, exc.fix, exc.field) from None
    return out


def complete_inputs(project: Any, configuration: str | None = None) -> dict[str, Any]:
    """{module: inputs with every default filled in} of the modules a flight is computed from. Raises ChainError where the project
    has no rocket or no motor to fly. `configuration`: this motor configuration instead of the project's active one."""
    from pydantic import ValidationError
    from ..aero.module import AeroInputs
    from ..design.inputs import DesignInputs
    from ..flight.environment import EnvironmentInputs
    from ..flight.module import FlightInputs
    from ..motors.module import MotorLibraryInputs
    if not _inputs(project, "design").get("rocket"):
        raise ChainError("NO_ROCKET", "the project has no rocket to optimise", fix="build one in the Rocket Designer, or open an example", field="design")
    try:
        design = DesignInputs.model_validate(_inputs(project, "design"))
        if design.quick is not None and design.quick.enabled:
            raise ChainError("QUICK_MODE", "the rocket is in quick mode (mass, diameter and Cd only)", "its parts are not flown, so there is nothing to change",
                             "turn quick mode off in the Rocket Designer", "design.quick")
        ml = _full(MotorLibraryInputs.model_validate(_inputs(project, "motor_library")))
        if not ml["configurations"]:
            raise ChainError("NO_MOTOR", "the rocket has no motor to fly", fix="choose a motor in the Rocket Designer or the Motor Library", field="motor_library")
        flight = _full(FlightInputs.model_validate(_inputs(project, "flight")))
        if configuration is not None:
            if all(c["id"] != configuration for c in ml["configurations"]):
                raise ChainError("NO_CONFIGURATION", "the project no longer has one of the motor configurations to try", fix="choose the motors again", field="motors")
            flight["configuration"] = configuration
        out = {"design": design.design(), "motor_library": ml, "environment": _full(EnvironmentInputs.model_validate(_inputs(project, "environment"))),
               "flight": flight, "aero": _full(AeroInputs.model_validate(_inputs(project, "aero"))), "solid": None, "solid_settings": None}
        if flight.get("configuration"):
            out["motor_library"]["active"] = flight["configuration"]
        if flies_project_solid(ml):
            from ..solid.module import SolidInputs
            s = SolidInputs.model_validate(_inputs(project, "solid"))
            if s.mode != "grain":
                raise ChainError("SIZING_MODE", "the solid motor is in sizing mode", "its grain is worked out from targets, so its dimensions are no inputs",
                                 "adopt the proposed grain on the Solid Motor page first", "solid.mode")
            d = s.model_dump(mode="python")
            d["segments"] = [x.geometry() for x in s.segments]
            out["solid"] = d
            out["solid_settings"] = dict(project.settings.solver.get("solid", {}) or {})
        mine = _own_motors(project, out["motor_library"])
        if mine:
            out["own_motors"] = mine
    except ValidationError as exc:
        e = exc.errors()[0]
        raise ChainError("BAD_INPUTS", f"the project's inputs are not complete: {e['msg']}", field=".".join(map(str, e["loc"]))) from None
    return out


class Rec:
    """Validated inputs as an object for the twin: attributes, and model_dump as pydantic's models have it."""

    def __init__(self, plain: dict):
        self.__dict__.update({k: rec(v) for k, v in plain.items()})

    def model_dump(self, **kw) -> dict:
        return {k: _dump(v) for k, v in self.__dict__.items()}


def rec(x: Any) -> Any:
    if isinstance(x, dict):
        return Rec(x) if all(isinstance(k, str) and k.isidentifier() for k in x) else {k: rec(v) for k, v in x.items()}
    return [rec(v) for v in x] if isinstance(x, (list, tuple)) else x


def _dump(x: Any) -> Any:
    if isinstance(x, Rec):
        return x.model_dump()
    if isinstance(x, dict):
        return {k: _dump(v) for k, v in x.items()}
    return [_dump(v) for v in x] if isinstance(x, list) else x


class Production:
    """The solvers themselves, with floats."""
    name = "production"
    numpy = np
    watch = None

    def get(self, rel: str) -> Any:
        return importlib.import_module(f"rocketstudio.{rel}")

    def inputs(self, rel: str, model: str, plain: dict) -> Any:
        return getattr(self.get(rel), model).model_validate(plain)

    def motors(self, plain: dict) -> Any:
        return self.inputs("motors.module", "MotorLibraryInputs", plain)


PRODUCTION = Production()


class Twin:
    """The solvers of a differentiated world (rocketstudio.opt.ad.twin.World)."""
    name = "twin"

    def __init__(self, world: Any):
        self.world = world
        self.get = world.get
        self.numpy = world.np
        self.watch = None                                      # called between the steps of a long run; an exception from it ends the run

    def inputs(self, rel: str, model: str, plain: dict) -> Any:
        return Rec(plain)

    def motors(self, plain: dict) -> Any:
        r = Rec({k: v for k, v in plain.items() if k != "motors"})
        r.motors = {k: Rec(m) for k, m in plain["motors"].items()}
        return r


# ----------------------------------------------------------------------------- the chain

def motor_values(source: Any, data: dict) -> tuple[dict, dict | None]:
    """(solved motor library, solved solid motor or None)."""
    solid = None
    if data.get("solid"):
        d = dict(data["solid"], grain_temperature=dict(data["solid"]["grain_temperature"], delta_K=0.0))
        solid, _, _ = source.get("solid.motor").run(d, data.get("solid_settings") or {}, None)
    ml = source.get("motors.module").solve(source.motors(data["motor_library"]), {"solid": solid, "_motors": data.get("own_motors") or {}}, {}, None).values
    return ml, solid


def max_acceleration(source: Any, tr: dict) -> Any:
    """The largest gain of speed per second between two steps of the ascent (the 3-DOF's summary has no acceleration)."""
    np = source.numpy
    t, v = np.asarray(tr["t_s"]), np.asarray(tr["speed_m_s"])
    dt = t[1:] - t[:-1]
    ok = value(dt) > MIN_DT_S                                      # a step that only lands on an event is too short to divide by
    a = (v[1:] - v[:-1])[ok] / dt[ok]
    return a[int(np.argmax(a))]


def evaluate(source: Any, data: dict, motors: tuple[dict, dict | None] | None = None, keep: bool = False) -> dict[str, Any]:
    """The flight's numbers (keys of OUTPUTS). `motors`: motor_values' answer when the motor's inputs did not change. `keep`: also
    the solved parts, under "_parts"."""
    watch = source.watch or (lambda: None)
    ml, solid = motors or motor_values(source, data)
    watch()
    spread = data.get("spread")
    design = source.get("design.model").normalize_design(data["design"])
    with _warnings.catch_warnings():
        _warnings.simplefilter("ignore")
        link = source.get("design.mounts").link(design, ml)
        mp = source.get("design.massprops").compute(design, link["motors"] or None)
        watch()
        aero = source.get("aero.module").solve(source.inputs("aero.module", "AeroInputs", data["aero"]), {"design": {"design": design, "motors": {"by_mount": link["motors"]}}}, {}, None).values
        watch()
        env = source.get("flight.environment").resolve(source.inputs("flight.environment", "EnvironmentInputs", data["environment"]))
        var = None
        if spread:
            pert = source.get("mc.perturb")
            env = pert.environment(env, spread)
            var = pert.variant(spread)
        fm = source.get("flight.module")
        inp = source.inputs("flight.module", "FlightInputs", data["flight"])
        r3 = fm.run_3dof(design, ml, aero, env, inp, var)
    conf = next(c for c in ml["configurations"] if c["id"] == (link["configuration"] or {}).get("id"))
    scale = spread["thrust_scale"] if spread and "thrust_scale" in spread else 1.0
    out = {"apogee_m": r3["apogee_agl_m"], "max_mach": r3["max_mach"], "max_speed_m_s": r3["max_speed_m_s"], "max_acceleration_m_s2": max_acceleration(source, r3["_asc"].trajectory),
           "rail_exit_speed_m_s": r3["rail_exit_speed_m_s"], "stability_cal": aero["margin_cal"]["launch_alpha0"], "landing_distance_m": r3["distance_m"],
           "landing_speed_m_s": r3["impact_speed_m_s"], "total_impulse_Ns": conf["total_impulse_Ns"] * scale, "liftoff_mass_kg": mp["launch"]["mass_kg"],
           "length_m": mp["length_m"], "max_pressure_Pa": solid["nominal"]["pc_max_Pa"] if solid else None}
    if spread and var is not None and (var.structure_mass_add_kg != 0.0 or var.structure_cg_add_m != 0.0):
        # the flight disperses the structure itself (project_adapter.dispersed_mass); the static margin and the lift-off mass follow here
        pa = source.get("flight.project_adapter")
        L, st = mp["launch"], mp["structure"]
        m, x = pa.dispersed_mass(L["mass_kg"], L["cg_m"][0], var, st["mass_kg"], st["cg_m"][0])
        out["stability_cal"] = (aero["cp_x_alpha0_m"] - x) / aero["ref_length_m"]
        out["liftoff_mass_kg"] = m
    out = {k: float(v) if isinstance(v, (int, float, np.floating)) else v for k, v in out.items()}
    if keep:
        out["_parts"] = {"motor_library": ml, "solid": solid, "design": design, "mass": mp, "aero": aero, "environment": env, "flight": r3,
                         "link": link}
    return out


def devices(data: dict) -> list[dict]:
    from ..recovery.module import devices_of
    return devices_of(data["design"], data["motor_library"].get("active"), None)


def finite(out: dict) -> bool:
    return all(v is None or math.isfinite(value(v)) for k, v in out.items() if not k.startswith("_"))


def copy_data(data: dict) -> dict:
    return copy.deepcopy(data)
