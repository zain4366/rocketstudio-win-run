"""The hybrid motor module of the project pipeline (HYB-01..05, HYB-08, HYB-09; SH-06 / API-01; ADR-019).

`python -m rocketstudio solve hybrid <project>` and the sidecar go through `solve` below; the work is in motor.py and results.py
(simulate mode) and sizing.py (sizing mode). Inputs are SI, in the schema order written to the project file.

Project inputs (modules.hybrid.inputs)
  mode          "simulate" (motor given) or "sizing" (targets given; HYB-01)
  propellant    pair (a library hybrid pair with a CEA grid), fuel_density_kg_m3, combustion_efficiency (c* efficiency)
  regression    law_id (data/regression_laws.json) or custom {id, oxidizer, fuel, a, n, units, gox range, conditions, source}
  grain         port_diameter_m, outer_diameter_m, length_m (one circular port)
  nozzle        throat_diameter_m, exit_diameter_m, efficiency (thrust-coefficient efficiency)
  feed          kind: constant {mdot_kg_s, duration_s | oxidizer_mass_kg, oxidizer}
                      n2o_blowdown {tank {volume_m3, temperature_K, n2o_mass_kg | fill_fraction, wall {mass_kg, cp_J_kgK}},
                                    injector {cd, area_m2 | holes + hole_diameter_m, model dyer|hem|spi}}
                      gox_regulated {regulator {pressure_Pa, temperature_K, dropout_dp_Pa}, injector {cd, area}, bottle {...},
                                     duration_s}
                      n2o_pressurant {tank {...}, pressurant {mode regulated|blowdown, pressure_Pa, temperature_K, bottle {...}},
                                      injector {...}}
  ambient_p_Pa, hardware {dry_mass_kg, length_m, outer_diameter_m, designation, manufacturer},
  hazard_limits {near_critical_K, meop_Pa, min_injector_dp_fraction, max_storage_K, max_liquid_fraction} (HYB-09 guidance)
  sizing        average_thrust_N, burn_time_s, pc_ignition_Pa, of_average (optional), grain_od_m (optional), injector_dp_fraction,
                port_gox_kg_m2s, fill_ullage (tank feeds)

Solver settings (project.settings.solver.hybrid): dt_s 0.001 (PLAN 8.5), burn_end_fraction 0.02, t_max_s, max_points.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from ..core.modules import SolverOutput

MODULE_ID = "hybrid"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _without_absent(d: dict, names: tuple[str, ...]) -> dict:
    """T32a's fields are written only where they are used, so that a project of before keeps its bytes and its hash."""
    return {k: v for k, v in d.items() if v is not None or k not in names}


class Propellant(_M):
    pair: str
    fuel_density_kg_m3: float = Field(gt=0)
    combustion_efficiency: float = Field(1.0, gt=0, le=1.05)


class CustomLaw(_M):
    id: str
    name: str = ""
    oxidizer: str
    fuel: str
    a: float = Field(gt=0)
    n: float = Field(gt=0, lt=1.5)
    units: str
    a_si: float | None = None
    gox_min_kg_m2s: float = Field(gt=0)
    gox_max_kg_m2s: float = Field(gt=0)
    conditions: str
    source: str


class Regression(_M):
    law_id: str | None = None
    custom: CustomLaw | None = None

    @model_validator(mode="after")
    def _one(self):
        if (self.law_id is None) == (self.custom is None):
            raise ValueError("give exactly one of law_id or custom")
        return self


class Grain(_M):
    port_diameter_m: float = Field(gt=0)
    outer_diameter_m: float = Field(gt=0)
    length_m: float = Field(gt=0)


class Nozzle(_M):
    throat_diameter_m: float = Field(gt=0)
    exit_diameter_m: float = Field(gt=0)
    efficiency: float = Field(1.0, gt=0, le=1.0)


class Wall(_M):
    mass_kg: float = Field(0.0, ge=0)
    cp_J_kgK: float = Field(0.0, ge=0)


class Bottle(_M):
    volume_m3: float = Field(gt=0)
    pressure_Pa: float = Field(gt=0)
    temperature_K: float = Field(293.15, gt=0)


class Tank(_M):
    volume_m3: float = Field(gt=0)
    temperature_K: float = Field(gt=0)
    n2o_mass_kg: float | None = Field(None, gt=0)
    fill_fraction: float | None = Field(None, gt=0, lt=1)
    wall: Wall | None = None
    model: Literal["equilibrium", "liquid_vapour_apart"] | None = None      # none: equilibrium (every project before T32a)
    inner_diameter_m: float | None = Field(None, gt=0)

    @model_serializer(mode="wrap")
    def _drop_absent(self, handler):
        return _without_absent(handler(self), ("model", "inner_diameter_m"))

    @model_validator(mode="after")
    def _one(self):
        if (self.n2o_mass_kg is None) == (self.fill_fraction is None):
            raise ValueError("give exactly one of n2o_mass_kg or fill_fraction")
        if self.model == "liquid_vapour_apart" and self.inner_diameter_m is None:
            raise ValueError("liquid and vapour apart need the tank's inner_diameter_m")
        return self


class Injector(_M):
    cd: float = Field(gt=0, le=1.0)
    area_m2: float | None = Field(None, gt=0)
    holes: int | None = Field(None, ge=1)
    hole_diameter_m: float | None = Field(None, gt=0)
    model: Literal["dyer", "hem", "spi"] = "dyer"
    cd_vapour: float | None = Field(None, gt=0, le=1.0)                     # the vapour after the liquid, tank model "liquid_vapour_apart" only

    @model_serializer(mode="wrap")
    def _drop_absent(self, handler):
        return _without_absent(handler(self), ("cd_vapour",))

    @model_validator(mode="after")
    def _area(self):
        if self.area_m2 is None and (self.holes is None or self.hole_diameter_m is None):
            raise ValueError("give area_m2 or holes and hole_diameter_m")
        return self


class Regulator(_M):
    pressure_Pa: float = Field(gt=0)
    temperature_K: float = Field(293.15, gt=0)
    dropout_dp_Pa: float = Field(0.0, ge=0)


class Pressurant(_M):
    mode: Literal["regulated", "blowdown"] = "regulated"
    pressure_Pa: float = Field(gt=0)
    temperature_K: float | None = Field(None, gt=0)
    bottle: Bottle | None = None


class Feed(_M):
    kind: Literal["constant", "n2o_blowdown", "gox_regulated", "n2o_pressurant"]
    mdot_kg_s: float | None = Field(None, gt=0)
    duration_s: float | None = Field(None, gt=0)
    oxidizer_mass_kg: float | None = Field(None, gt=0)
    oxidizer: Literal["N2O", "GOX", "LOX", "H2O2"] | None = None
    tank: Tank | None = None
    injector: Injector | None = None
    regulator: Regulator | None = None
    bottle: Bottle | None = None
    pressurant: Pressurant | None = None

    @model_validator(mode="after")
    def _kind(self):
        k = self.kind
        need = {"constant": ("mdot_kg_s",), "n2o_blowdown": ("tank", "injector"), "gox_regulated": ("regulator", "injector"),
                "n2o_pressurant": ("tank", "injector", "pressurant")}[k]
        miss = [f for f in need if getattr(self, f) is None]
        if miss:
            raise ValueError(f"feed {k} needs {', '.join(miss)}")
        if k == "constant" and self.duration_s is None and self.oxidizer_mass_kg is None:
            raise ValueError("feed constant needs duration_s or oxidizer_mass_kg")
        if k == "n2o_pressurant" and self.tank.model == "liquid_vapour_apart":
            raise ValueError("liquid and vapour apart is for the self-pressurising tank; the pressurant-topped tank holds its pressure by helium")
        if k == "gox_regulated" and self.duration_s is None and self.bottle is None:
            raise ValueError("feed gox_regulated needs duration_s or a bottle")
        return self


class Hardware(_M):
    dry_mass_kg: float | None = Field(None, ge=0)
    length_m: float | None = Field(None, gt=0)
    outer_diameter_m: float | None = Field(None, gt=0)
    designation: str = ""
    manufacturer: str = ""


class HazardLimits(_M):
    near_critical_K: float | None = Field(None, gt=250, lt=309.52)
    meop_Pa: float | None = Field(None, gt=0)
    min_injector_dp_fraction: float | None = Field(None, ge=0, lt=2)
    max_storage_K: float | None = Field(None, gt=200, lt=309.52)
    max_liquid_fraction: float | None = Field(None, gt=0, le=1)


class Sizing(_M):
    average_thrust_N: float = Field(gt=0)
    burn_time_s: float = Field(gt=0)
    pc_ignition_Pa: float = Field(gt=0)
    of_average: float | None = Field(None, gt=0)
    grain_od_m: float | None = Field(None, gt=0)
    injector_dp_fraction: float = Field(0.20, gt=0, le=2.0)
    port_gox_kg_m2s: float | None = Field(None, gt=0)
    fill_ullage: float = Field(0.10, gt=0, lt=0.9)
    injector_cd: float = Field(0.65, gt=0, le=1.0)


class HybridInputs(_M):
    mode: Literal["simulate", "sizing"] = "simulate"
    propellant: Propellant
    regression: Regression
    grain: Grain | None = None
    nozzle: Nozzle | None = None
    feed: Feed
    ambient_p_Pa: float = Field(101325.0, ge=0)
    hardware: Hardware = Field(default_factory=Hardware)
    hazard_limits: HazardLimits = Field(default_factory=HazardLimits)
    sizing: Sizing | None = None

    @model_validator(mode="after")
    def _mode(self):
        if self.mode == "simulate":
            if self.grain is None or self.nozzle is None:
                raise ValueError("simulate mode needs the grain and the nozzle")
        elif self.sizing is None:
            raise ValueError("sizing mode needs the sizing targets")
        return self


def plain(inputs: HybridInputs) -> dict[str, Any]:
    d = inputs.model_dump(mode="python", exclude_none=True)
    if inputs.regression.custom is not None:
        d["regression"] = {"custom": inputs.regression.custom.model_dump(mode="python", exclude_none=True)}
    return d


def run_simulate(d: dict, settings: dict | None, ctx: Any = None, grid_folder: Any = None) -> tuple[dict, list[str], list]:
    from . import motor, results
    sim = motor.simulate(d, settings, ctx, grid_folder)
    return results.build(sim, d)


def solve(inputs: HybridInputs, upstream: dict, settings: dict, ctx: Any) -> SolverOutput:
    """HYB-01..05 through the pipeline: simulate or size."""
    d = plain(inputs)
    if inputs.mode == "sizing":
        from . import sizing
        values, warnings, cred = sizing.run(d, settings or {}, ctx)
    else:
        values, warnings, cred = run_simulate(d, settings or {}, ctx)
    return SolverOutput(values=values, warnings=warnings, credibility=cred)


def engines() -> dict[str, str]:
    """Versions for provenance and the cache key: CoolProp and the code hash of every shipped grid."""
    from . import grid, n2o
    out = {"CoolProp": n2o.coolprop_version()}
    for pair in grid.shipped():
        try:
            out[f"grid {pair}"] = str(grid.for_pair(pair).doc.get("generator_code_hash", "?"))[:16]
        except Exception:  # noqa: BLE001
            out[f"grid {pair}"] = "unreadable"
    for name in ("numpy", "scipy"):
        try:
            from importlib.metadata import version
            out[name] = str(version(name))
        except Exception:  # noqa: BLE001
            out[name] = "?"
    return out


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, HybridInputs, engines, task="T19")
