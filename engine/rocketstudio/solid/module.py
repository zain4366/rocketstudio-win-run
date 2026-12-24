"""The solid motor module of the project pipeline (SOL-01 to SOL-08, SOL-11; SH-06 / API-01).

`python -m rocketstudio solve solid <project>` and the sidecar go through `solve` below; the
work is in motor.py (grain definition mode) and sizing.py (sizing mode). Inputs are SI, in the
schema order written to the project file.

Project inputs (modules.solid.inputs)
  mode         "grain" (segments given) or "sizing" (targets given; SOL-01)
  propellant   library_id | reference (entered performance values), of, density_kg_m3, burn_rate
               (library_id or ranges, sigma_p_per_K, T_ref_K, source), viscosity_Pa_s,
               combustion_efficiency, thermo_pressure_Pa (None: burn-average)
  more_propellants  other propellants of the motor (SOL-14, T21a; absent = none): the fields of `propellant` plus a short `key`
  segments     forward to aft: shape, outer_diameter_m, length_m, the shape's own dimensions,
               inhibited {forward, aft, port}, propellant_key (one of more_propellants; absent = `propellant`)
  nozzle       throat_diameter_m, exit_diameter_m, half_angle_rad, efficiency, throat_erosion {material, model, rate,
               source} (SOL-12, T21; absent = no erosion)
  ambient_p_Pa, grain_temperature {nominal_K, delta_K}, free_volume_m3, igniter {mass_kg, burn_time_s}
  case         inner_diameter_m, wall_thickness_m, material, yield_strength_Pa, ultimate_strength_Pa,
               strength_factor, sf_target, sf_warn, density_kg_m3, retention {...}
  hardware     dry_mass_kg, length_m, outer_diameter_m (for the motor files, SOL-10)
  sizing       total_impulse_Ns, burn_time_s, max_pc_Pa, grain_od_m and optional limits
  losses       frozen-flow Isp and condensed-phase amount for the delivered-performance build-up
               (PRP-08). The other loss inputs are the motor itself: throat diameter and half angle
               from `nozzle`, burn time and L* from the result (T7 carry-over: these no longer live
               in the Propellants page preferences).

Solver settings (project.settings.solver.solid; SET-03): map_size 512, web_steps 500 (PLAN 8.4),
transients true, fmm_backend "auto", ignition_fraction 0.90, burn_end_fraction 0.02,
separation_ratio 0.4, thermo_sources (the PRP-06 tiers allowed, as for thermo).
"""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from ..core.modules import SolverOutput

MODULE_ID = "solid"
MORE_PROPELLANTS_MAX = 8


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Reference(_M):
    """Combustion properties entered by the user or read from a motor file (SOL-04)."""
    Tc_K: float = Field(gt=0)
    M_kg_mol: float = Field(gt=0)
    gamma: float = Field(gt=1)
    cstar_m_s: float | None = Field(None, gt=0)       # None: from Tc, M, gamma (ideal relation)
    pc_Pa: float = Field(6894757.293168, gt=0)        # pressure the values are quoted at
    source: str = Field(min_length=12)


class BurnRateRange(_M):
    p_min_Pa: float = Field(ge=0)
    p_max_Pa: float = Field(gt=0)
    a_m_s_Pa_n: float = Field(gt=0)
    n: float = Field(gt=-1, lt=1)


class BurnRate(_M):
    library_id: str | None = None                     # data/propellants/burn_rates.json
    ranges: list[BurnRateRange] | None = None
    sigma_p_per_K: float | None = None                # temperature sensitivity of burn rate (SOL-11)
    T_ref_K: float | None = Field(None, gt=0)
    source: str = ""

    @model_validator(mode="after")
    def _one(self):
        if (self.library_id is None) == (self.ranges is None):
            raise ValueError("give exactly one of library_id or ranges")
        if self.ranges is not None and len(self.source.strip()) < 12:
            raise ValueError("entered burn-rate ranges need a source (where the numbers come from)")
        return self


class Propellant(_M):
    name: str = ""
    library_id: str | None = None                     # data/propellants/library.json, solids
    of: float | None = Field(None, ge=0)              # oxidizer/fuel mass ratio (None: library default)
    reference: Reference | None = None
    density_kg_m3: float = Field(gt=0)
    burn_rate: BurnRate
    viscosity_Pa_s: float | None = Field(None, gt=0)  # gas viscosity for erosive screening (SOL-06)
    combustion_efficiency: float = Field(1.0, gt=0, le=1.05)
    thermo_pressure_Pa: float | None = Field(None, gt=0)

    @model_validator(mode="after")
    def _one(self):
        if (self.library_id is None) == (self.reference is None):
            raise ValueError("give exactly one of library_id or reference")
        return self


class NamedPropellant(Propellant):
    """SOL-14 (T21a): another propellant of the same motor; a segment names it by its key."""
    key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,32}$")


class Inhibited(_M):
    forward: bool | None = None                       # None: the shape's default
    aft: bool | None = None
    port: bool = False


class Segment(_M):
    shape: Literal["bates", "tubular", "star", "finocyl", "moon", "c_slot", "slotted", "end_burner", "rod_tube", "custom"]
    outer_diameter_m: float = Field(gt=0)
    length_m: float = Field(gt=0)
    inhibited: Inhibited = Field(default_factory=Inhibited)
    core_diameter_m: float | None = None
    core_offset_m: float | None = None
    points: int | None = None
    tip_radius_m: float | None = None
    valley_radius_m: float | None = None
    fins: int | None = None
    fin_width_m: float | None = None
    fin_length_m: float | None = None
    slots: int | None = None
    slot_width_m: float | None = None
    slot_length_m: float | None = None
    slot_offset_m: float | None = None
    rod_diameter_m: float | None = None
    support_diameter_m: float | None = None
    polygons: list[list[list[float]]] | None = None
    propellant_key: str | None = None                 # SOL-14 (T21a); left out of the dump when absent (old projects unchanged)

    @model_serializer(mode="wrap")
    def _drop_absent(self, handler):
        d = handler(self)
        if isinstance(d, dict) and d.get("propellant_key") is None:
            d.pop("propellant_key", None)
        return d

    def geometry(self) -> dict[str, Any]:
        d = {k: v for k, v in self.model_dump(mode="python").items() if v is not None and k != "inhibited"}
        d["inhibited"] = {k: v for k, v in self.inhibited.model_dump(mode="python").items() if v is not None}
        return d


class ThroatErosion(_M):
    """SOL-12 (T21; rocketstudio.solid.erosion): the throat insert's erosion. rate 0 = no erosion."""
    material: Literal["graphite", "phenolic", "steel", "aluminium", "copper", "ceramic", "other"] = "graphite"
    model: Literal["pressure", "constant"] = "pressure"
    rate: float = Field(0.0, ge=0, le=1e-3)
    source: str = Field("", max_length=600)


class NozzleIn(_M):
    throat_diameter_m: float = Field(gt=0)
    exit_diameter_m: float = Field(gt=0)
    half_angle_rad: float = Field(math.radians(15.0), ge=0, le=math.radians(45.0))
    efficiency: float = Field(1.0, gt=0, le=1.0)
    throat_erosion: ThroatErosion | None = None          # SOL-12 (T21); left out of the dump when absent (old projects unchanged)

    @model_validator(mode="after")
    def _exit(self):
        if self.exit_diameter_m < self.throat_diameter_m:
            raise ValueError("exit_diameter_m must not be smaller than throat_diameter_m")
        return self

    @model_serializer(mode="wrap")
    def _drop_absent(self, handler):
        d = handler(self)
        if isinstance(d, dict) and d.get("throat_erosion") is None:
            d.pop("throat_erosion", None)
        return d


class GrainTemperature(_M):
    nominal_K: float = Field(293.0, gt=0)             # PLAN 8.4
    delta_K: float = Field(25.0, ge=0)


class Igniter(_M):
    mass_kg: float = Field(0.0, ge=0)
    burn_time_s: float = Field(0.05, gt=0)


class Retention(_M):
    type: Literal["bolts", "snap_ring"]
    count: int | None = None
    bolt_diameter_m: float | None = None
    bolt_minor_diameter_m: float | None = None
    bolt_shear_strength_Pa: float | None = None
    edge_distance_m: float | None = None
    ring_thickness_m: float | None = None
    groove_depth_m: float | None = None
    ring_shear_strength_Pa: float | None = None
    case_shear_strength_Pa: float | None = None
    case_bearing_strength_Pa: float | None = None


class Case(_M):
    inner_diameter_m: float = Field(gt=0)
    wall_thickness_m: float = Field(gt=0)
    material: str = ""
    yield_strength_Pa: float = Field(gt=0)
    ultimate_strength_Pa: float = Field(gt=0)
    strength_factor: float = Field(1.0, gt=0, le=1)
    sf_target: float = Field(2.0, gt=0)               # PLAN 8.4
    sf_warn: float = Field(1.5, gt=0)
    density_kg_m3: float | None = Field(None, gt=0)
    retention: Retention | None = None


class Hardware(_M):
    dry_mass_kg: float | None = Field(None, ge=0)     # case, closures, nozzle, liner (everything but propellant)
    length_m: float | None = Field(None, gt=0)
    outer_diameter_m: float | None = Field(None, gt=0)
    designation: str = ""
    manufacturer: str = ""


class Sizing(_M):
    """SOL-01 targets. The app proposes BATES segments, a throat and an expansion ratio."""
    total_impulse_Ns: float = Field(gt=0)
    burn_time_s: float = Field(gt=0)
    max_pc_Pa: float = Field(gt=0)
    grain_od_m: float = Field(gt=0)
    pressure_margin: float = Field(0.10, ge=0, lt=0.9)     # nominal peak aimed at (1 - margin) x max, before the hot check
    min_port_to_throat: float = Field(2.0, gt=0)
    exit_pressure_Pa: float | None = Field(None, gt=0)     # None: expand to ambient at the mean pressure
    max_segments: int = Field(12, ge=1, le=40)


class LossExtras(_M):
    isp_frozen_s: float | None = Field(None, gt=0)
    condensed_mol_per_100g: float | None = Field(None, ge=0)
    throat_diameter_mean_m: float | None = Field(None, gt=0)


class SolidInputs(_M):
    mode: Literal["grain", "sizing"] = "grain"
    propellant: Propellant
    more_propellants: list[NamedPropellant] | None = Field(None, max_length=MORE_PROPELLANTS_MAX)     # SOL-14 (T21a); as propellant_key
    segments: list[Segment] = Field(default_factory=list)
    nozzle: NozzleIn | None = None
    ambient_p_Pa: float = Field(101325.0, ge=0)
    grain_temperature: GrainTemperature = Field(default_factory=GrainTemperature)
    free_volume_m3: float = Field(0.0, ge=0)
    igniter: Igniter = Field(default_factory=Igniter)
    case: Case | None = None
    hardware: Hardware = Field(default_factory=Hardware)
    sizing: Sizing | None = None
    losses: LossExtras = Field(default_factory=LossExtras)

    @model_validator(mode="after")
    def _mode(self):
        if self.mode == "grain":
            if not self.segments:
                raise ValueError("grain definition mode needs at least one segment")
            if self.nozzle is None:
                raise ValueError("grain definition mode needs the nozzle")
        elif self.sizing is None:
            raise ValueError("sizing mode needs the sizing targets")
        return self

    @model_validator(mode="after")
    def _propellant_keys(self):
        keys = [p.key for p in self.more_propellants or []]
        twice = sorted({k for k in keys if keys.count(k) > 1})
        if twice:
            raise ValueError(f"two propellants of this motor have the same key: {', '.join(twice)}")
        for i, s in enumerate(self.segments):
            if s.propellant_key is not None and s.propellant_key not in keys:
                raise ValueError(f"segment {i + 1} names the propellant {s.propellant_key!r}, which this motor does not have"
                                 + (f" (it has: {', '.join(keys)})" if keys else ""))
        return self

    @model_serializer(mode="wrap")
    def _drop_absent(self, handler):
        d = handler(self)
        if isinstance(d, dict) and not d.get("more_propellants"):
            d.pop("more_propellants", None)
        return d


def solve(inputs: SolidInputs, upstream: dict, settings: dict, ctx: Any) -> SolverOutput:
    """SOL-01/SOL-05 through the pipeline: grain definition or sizing."""
    from . import motor, sizing
    d = inputs.model_dump(mode="python")
    d["segments"] = [s.geometry() for s in inputs.segments]
    if inputs.mode == "sizing":
        values, warnings, cred = sizing.run(d, settings or {}, ctx)
    else:
        values, warnings, cred = motor.run(d, settings or {}, ctx)
    return SolverOutput(values=values, warnings=warnings, credibility=cred)


def engines() -> dict[str, str]:
    """Versions for provenance and the cache key (the fast-marching backend changes the map)."""
    from . import fmm
    out = {"scikit-fmm": fmm.skfmm_version() or "not installed (own fast marching)"}
    for name in ("numpy", "scipy"):
        try:
            from importlib.metadata import version
            out[name] = str(version(name))
        except Exception:  # noqa: BLE001
            out[name] = "?"
    return out


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, SolidInputs, engines, task="T8")
