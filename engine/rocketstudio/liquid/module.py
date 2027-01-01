"""The liquid engine module of the project pipeline (LIQ-01 to LIQ-08, LIQ-10, LIQ-12, LIQ-14 to LIQ-17, STR-03; SH-06 / API-01; ADR-029).

`python -m rocketstudio solve liquid <project>` and the sidecar go through `solve` below; the work is in engine.py. Inputs are SI, in the schema
order written to the project file. Everything but the propellants, the operating point and the target may be left out: the result says what was
taken instead and where it comes from.

Project inputs (modules.liquid.inputs)
  propellant    oxidizer, fuel (ids of the propellant library), temperatures and densities in the tanks, model shifting | frozen
  operating     pc_Pa, of, eps or pe_Pa, ambient_p_Pa
  target        kind vacuum_thrust | mass_flow | throat_diameter | injector (oxidizer hole area) | tank_pressure (oxidizer), value
  efficiency    cstar, nozzle
  chamber       lstar_m, contraction_ratio, convergent_half_angle_rad, nozzle bell | conical, bell_fraction, nozzle_half_angle_rad
  injector      element, elements, impingement_rad, pintle_diameter_m, post_wall_m, oxidizer and fuel {cd, dp_over_pc | orifices + diameter_m | area_m2}
  feed          kind pressure_fed | pump_fed, oxidizer and fuel {line_diameter_m, line_length_m, friction_factor, fittings_k, valve_cv | valve_id, extra_dp_Pa}
  tanks         burn_time_s, residual_fraction, ullage_fraction, shape, radius_m, wall_m, material, strength_Pa, density_kg_m3, safety_factor,
                oxidizer_Pa, fuel_Pa (the tanks you have; at a pump-fed engine the pump inlets)
  pressurant    gas, mode regulated | blowdown | none, temperature_K, bottle_Pa, bottle_end_Pa, expansion adiabatic | isothermal, margin
  cooling       kind none | regenerative | ablative, material, wall_K (for the heat flux curve), regenerative {channels, rib_m, height_m, ...}, film {fraction, x_m, entrainment_fraction}, ablative
  cycle         kind gas_generator | expander | expander_bleed | staged_combustion | electric_pump, efficiencies, turbine_inlet_K, ...
  stability     dead_time_s, oxidizer_sound_speed_m_s, fuel_sound_speed_m_s
  mass          accessories_share, shell_material, pump speeds
"""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..core import credibility as cr
from ..core.modules import ModuleError, SolverOutput
from .library import LiquidError

MODULE_ID = "liquid"
CYCLE = Literal["gas_generator", "expander", "expander_bleed", "staged_combustion", "electric_pump"]
ELEMENT = Literal["doublet", "like_doublet", "triplet", "showerhead", "pintle", "coaxial_swirl"]
TARGET = Literal["vacuum_thrust", "mass_flow", "throat_diameter", "injector", "tank_pressure"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def _pos(**kw: Any) -> Any:
    return Field(None, **{"gt": 0, **kw})


class Propellant(_M):
    oxidizer: str
    fuel: str
    oxidizer_T_K: float | None = _pos(le=1000)
    fuel_T_K: float | None = _pos(le=1000)
    oxidizer_density_kg_m3: float | None = _pos(le=3000)
    fuel_density_kg_m3: float | None = _pos(le=3000)
    model: Literal["shifting", "frozen"] = "shifting"


class Operating(_M):
    pc_Pa: float = Field(gt=1e4, le=5e7)
    of: float = Field(gt=0, le=100)
    eps: float | None = _pos(ge=1.01, le=400)
    pe_Pa: float | None = _pos()
    ambient_p_Pa: float = Field(101325.0, ge=0, le=1e6)

    @model_validator(mode="after")
    def _one(self):
        if (self.eps is None) == (self.pe_Pa is None):
            raise ValueError("give exactly one of eps (area ratio) and pe_Pa (exit pressure)")
        return self


class Target(_M):
    kind: TARGET = "vacuum_thrust"
    value: float = Field(gt=0)


class Efficiency(_M):
    cstar: float | None = _pos(le=1.02)
    nozzle: float | None = _pos(le=1.0)


class Chamber(_M):
    lstar_m: float | None = _pos(le=20)
    contraction_ratio: float | None = _pos(le=100)
    convergent_half_angle_rad: float | None = _pos(ge=math.radians(5.0), le=math.radians(80.0))
    nozzle: Literal["bell", "conical"] = "bell"
    bell_fraction: float | None = _pos(ge=0.5, le=1.2)
    nozzle_half_angle_rad: float | None = _pos(le=math.radians(45.0))


class Stream(_M):
    cd: float | None = _pos(le=1.0)
    dp_over_pc: float | None = _pos(le=5.0)
    orifices: int | None = _pos(le=100000)
    diameter_m: float | None = _pos(le=1.0)
    area_m2: float | None = _pos(le=10.0)

    @model_validator(mode="after")
    def _holes(self):
        if (self.orifices is None) != (self.diameter_m is None):
            raise ValueError("give the number of holes and their diameter, or neither")
        if self.area_m2 is not None and self.orifices is not None:
            raise ValueError("give the holes or their total area, not both")
        return self


class Injector(_M):
    element: ELEMENT = "doublet"
    elements: int | None = _pos(le=100000)
    impingement_rad: float | None = _pos(lt=math.pi)
    pintle_diameter_m: float | None = _pos(le=2)
    post_wall_m: float | None = _pos(le=0.05)
    oxidizer: Stream = Field(default_factory=Stream)
    fuel: Stream = Field(default_factory=Stream)


class Line(_M):
    line_diameter_m: float | None = _pos(le=2)
    line_length_m: float | None = Field(None, ge=0, le=1000)
    friction_factor: float | None = _pos(le=1)
    fittings_k: float | None = Field(None, ge=0, le=1000)
    valve_cv: float | None = _pos(le=1e6)
    valve_id: str | None = None
    extra_dp_Pa: float | None = Field(None, ge=0, le=1e8)

    @model_validator(mode="after")
    def _valve(self):
        if self.valve_cv is not None and self.valve_id is not None:
            raise ValueError("give a valve of the library or a Cv, not both")
        return self


class Feed(_M):
    kind: Literal["pressure_fed", "pump_fed"] = "pressure_fed"
    oxidizer: Line = Field(default_factory=Line)
    fuel: Line = Field(default_factory=Line)


class Tanks(_M):
    burn_time_s: float | None = _pos(le=1e5)
    residual_fraction: float | None = Field(None, ge=0, le=0.5)
    ullage_fraction: float | None = Field(None, ge=0, lt=1)
    shape: Literal["cylinder", "sphere"] = "cylinder"
    radius_m: float | None = _pos(le=20)
    wall_m: float | None = _pos(le=0.5)
    material: str | None = None
    strength_Pa: float | None = _pos(le=1e10)
    density_kg_m3: float | None = _pos(le=3e4)
    safety_factor: float | None = _pos(ge=1, le=20)
    oxidizer_Pa: float | None = _pos(le=1e8)
    fuel_Pa: float | None = _pos(le=1e8)


class Pressurant(_M):
    mode: Literal["regulated", "blowdown", "none"] = "regulated"
    gas: Literal["helium", "nitrogen"] = "helium"
    temperature_K: float | None = _pos(le=1000)
    bottle_Pa: float | None = _pos(le=1e8)
    bottle_end_Pa: float | None = _pos(le=1e8)
    expansion: Literal["adiabatic", "isothermal"] = "adiabatic"
    margin: float | None = Field(None, ge=0, le=5)


class Channels(_M):
    channels: int | None = _pos(ge=3, le=5000)
    rib_m: float | None = _pos(le=0.05)
    height_m: float | None = _pos(le=0.1)
    height_injector_m: float | None = _pos(le=0.1)
    height_nozzle_m: float | None = _pos(le=0.1)
    wall_m: float | None = _pos(le=0.05)
    to_area_ratio: float | None = _pos(ge=1.01, le=400)
    direction: Literal["counterflow", "coflow"] = "counterflow"
    roughness_m: float | None = Field(None, ge=0, le=1e-3)
    stations: int | None = _pos(ge=20, le=600)


class FilmIn(_M):
    fraction: float = Field(0.0, ge=0, le=0.5)
    x_m: float | None = Field(None, lt=0)
    entrainment_fraction: float | None = _pos(le=1)


class Ablative(_M):
    thickness_m: float | None = _pos(le=0.5)
    density_kg_m3: float | None = _pos(le=3e4)
    x_to_m: float | None = None


class Cooling(_M):
    kind: Literal["none", "regenerative", "ablative"] = "none"
    material: str | None = None
    wall_K: float | None = _pos(le=4000)
    regenerative: Channels = Field(default_factory=Channels)
    film: FilmIn = Field(default_factory=FilmIn)
    ablative: Ablative = Field(default_factory=Ablative)


class DriveGas(_M):
    cp_J_kgK: float = Field(gt=0, le=1e5)
    gamma: float = Field(gt=1, lt=2)
    of: float = Field(gt=0)


class Cycle(_M):
    kind: CYCLE = "gas_generator"
    oxidizer_pump_efficiency: float | None = _pos(le=1)
    fuel_pump_efficiency: float | None = _pos(le=1)
    turbine_efficiency: float | None = _pos(le=1)
    mechanical_efficiency: float | None = _pos(le=1)
    turbine_inlet_K: float | None = _pos(le=3000)
    preburner: Literal["fuel_rich", "oxidizer_rich"] = "fuel_rich"
    arrangement: Literal["one_turbine", "series"] = "one_turbine"
    generator_Pa: float | None = _pos(le=1e8)
    pressure_ratio: float | None = _pos(gt=1, le=1000)
    exhaust_Pa: float | None = _pos(le=1e8)
    turbine_share: float | None = _pos(le=1)
    drive_gas: DriveGas | None = None
    electric_efficiency: float | None = _pos(le=1)
    battery_specific_energy_J_kg: float | None = _pos(le=1e8)
    battery_specific_power_W_kg: float | None = _pos(le=1e6)
    motor_specific_power_W_kg: float | None = _pos(le=1e6)


class Stability(_M):
    dead_time_s: float | None = _pos(le=1)
    oxidizer_sound_speed_m_s: float | None = _pos(le=10000)
    fuel_sound_speed_m_s: float | None = _pos(le=10000)


class Mass(_M):
    accessories_share: float | None = Field(None, ge=0, le=0.9)
    shell_material: str | None = None
    oxidizer_pump_speed_rad_s: float | None = _pos(le=2e5)
    fuel_pump_speed_rad_s: float | None = _pos(le=2e5)


class LiquidInputs(_M):
    propellant: Propellant
    operating: Operating
    target: Target
    efficiency: Efficiency = Field(default_factory=Efficiency)
    chamber: Chamber = Field(default_factory=Chamber)
    injector: Injector = Field(default_factory=Injector)
    feed: Feed = Field(default_factory=Feed)
    tanks: Tanks = Field(default_factory=Tanks)
    pressurant: Pressurant = Field(default_factory=Pressurant)
    cooling: Cooling = Field(default_factory=Cooling)
    cycle: Cycle = Field(default_factory=Cycle)
    stability: Stability = Field(default_factory=Stability)
    mass: Mass = Field(default_factory=Mass)


def plain(inputs: LiquidInputs) -> dict[str, Any]:
    return inputs.model_dump(mode="python", exclude_none=True)


def default_inputs(preset: str = "pressure_fed") -> dict[str, Any]:
    """Starting engines, one per way of feeding; they are examples, not recommendations."""
    small: dict[str, Any] = {"propellant": {"oxidizer": "LOX", "fuel": "ethanol"}, "operating": {"pc_Pa": 2.0e6, "of": 1.4, "eps": 4.0}, "target": {"kind": "vacuum_thrust", "value": 5000.0},
                             "feed": {"kind": "pressure_fed", "oxidizer": {"line_diameter_m": 0.015, "line_length_m": 1.5, "fittings_k": 2.0, "valve_id": "bv-3/4"}, "fuel": {"line_diameter_m": 0.012, "line_length_m": 0.8, "fittings_k": 2.0, "valve_id": "bv-1/2"}}, "tanks": {"burn_time_s": 10.0}}
    pumped: dict[str, Any] = {"propellant": {"oxidizer": "LOX", "fuel": "RP-1"}, "operating": {"pc_Pa": 5.0e6, "of": 2.4, "eps": 12.0}, "target": {"kind": "vacuum_thrust", "value": 50000.0}, "injector": {"element": "like_doublet"}, "feed": {"kind": "pump_fed"},
                              "tanks": {"burn_time_s": 120.0}, "cooling": {"kind": "regenerative", "film": {"fraction": 0.03}}, "cycle": {"kind": "gas_generator"}}
    cold: dict[str, Any] = {"propellant": {"oxidizer": "LOX", "fuel": "LH2"}, "operating": {"pc_Pa": 3.0e6, "of": 5.5, "eps": 50.0, "ambient_p_Pa": 0.0}, "target": {"kind": "vacuum_thrust", "value": 80000.0}, "chamber": {"lstar_m": 1.0, "contraction_ratio": 4.0},
                            "injector": {"element": "coaxial_swirl"}, "feed": {"kind": "pump_fed"}, "tanks": {"burn_time_s": 300.0}, "cooling": {"kind": "regenerative"}, "cycle": {"kind": "expander"}}
    storable: dict[str, Any] = {"propellant": {"oxidizer": "NTO", "fuel": "MMH"}, "operating": {"pc_Pa": 8.0e5, "of": 1.65, "eps": 45.0, "ambient_p_Pa": 0.0}, "target": {"kind": "vacuum_thrust", "value": 4000.0}, "injector": {"element": "doublet"},
                                "tanks": {"burn_time_s": 200.0, "shape": "sphere"}, "cooling": {"kind": "ablative"}}
    table = {"pressure_fed": small, "gas_generator": pumped, "expander": cold, "storable": storable}
    if preset not in table:
        raise LiquidError("UNKNOWN_PRESET", f"unknown starting engine {preset!r}", fix="one of: " + ", ".join(table))
    return LiquidInputs.model_validate(table[preset]).model_dump(mode="json", exclude_none=True)


PRESETS = {"pressure_fed": "Small pressure-fed engine, oxygen and ethanol", "gas_generator": "Pump-fed, gas generator, oxygen and kerosene", "expander": "Pump-fed, expander, oxygen and hydrogen", "storable": "Storable, ablative chamber, for vacuum"}


def _credibility(v: dict[str, Any], d: dict[str, Any]) -> list[cr.CredibilityRecord]:
    """What stands behind each part (UX-X4); the screenings are estimates and say so."""
    est = cr.ESTIMATE
    out = [cr.CredibilityRecord(method_id="liquid.performance", badge=est, validation_case="V-LIQ-01", verification=["V-LIQ-02"], reference="Apollo lunar module ascent engine; NASA SP-125 sample calculations", input_sources={"gas": v["propellant"]["thermo"][:200], "efficiencies": v["performance"]["efficiency_source"][:200]}),
           cr.CredibilityRecord(method_id="liquid.coupled", badge=est, reference="closed forms of the feed system (ADR-029)"),
           cr.CredibilityRecord(method_id="liquid.stability", badge=est, verification=["V-LIQ-07"], reference="acoustic modes and chugging limit in closed form; screening"),
           cr.CredibilityRecord(method_id="liquid.dry_mass", badge=est, reference="Apollo lunar module ascent engine, RL10A-3-3A, J-2: within a factor of two; rough estimate")]
    if v["cooling"]["flux"]:
        out.append(cr.CredibilityRecord(method_id="liquid.heat", badge=est, validation_case="V-LIQ-03" if v["cooling"]["jacket"] else "V-LIQ-04", verification=["V-LIQ-04"], reference="RL10A-3-3A engine test (NASA TM-107318); NASA Lewis channel-wall chamber; screening", input_sources={"wall": v["cooling"]["material"]}))
    if v["cooling"]["film"]:
        out.append(cr.CredibilityRecord(method_id="liquid.film", badge=est, reference="NASA SP-8124, Appendices A and B; screening"))
    if v["cycle"]:
        out.append(cr.CredibilityRecord(method_id="liquid.cycle", badge=est, validation_case="V-LIQ-06", verification=["V-LIQ-05"], reference="RL10A-3-3A, J-2 and F-1; screening: not turbomachinery design", input_sources={"cycle": v["cycle"]["cycle"]}))
    return out


def solve(inputs: LiquidInputs, upstream: dict, settings: dict, ctx: Any) -> SolverOutput:
    """The module through the pipeline."""
    from . import engine
    d = plain(inputs)
    try:
        v = engine.solve(d, getattr(ctx, "progress", None))
    except LiquidError as exc:
        raise ModuleError(exc.code, exc.message, why=exc.why, fix=exc.fix, field=exc.field) from None
    v.pop("_known", None)
    warnings = v.pop("warnings")
    v["label"] = "screening"
    v["source"] = v["propellant"]["thermo"]
    return SolverOutput(values=v, warnings=warnings, credibility=_credibility(v, d))


def engines() -> dict[str, str]:
    """Versions for provenance and the cache key."""
    from importlib.metadata import version

    from .library import data
    out = {"liquid library": str(data()["date"])}
    for name in ("CoolProp", "numpy"):
        try:
            out[name] = str(version(name))
        except Exception:  # noqa: BLE001
            out[name] = "?"
    return out


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, LiquidInputs, engines, task="T26")
