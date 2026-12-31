"""Nozzle designer as a project module (NOZ-01 to NOZ-04; UX-N1, N2).

Inputs (SI, project file modules.nozzle.inputs)
  engine     {"source": "solid" | "liquid" | null}. With "solid" the throat, exit and half angle are the
             solid motor's own inputs (modules.solid.inputs.nozzle): one place in the project, so
             a change on either page marks the other stale. With "liquid" (T26) they are the liquid
             engine's result, as are the gas and the thrust. With null the geometry and the gas are
             entered here.
  contour    type "conical" | "bell" | "tic" | "moc" (T27: truncated ideal contour with tic_fraction or
             tic_design_mach; minimum-length nozzle; both use the gas of the engine), bell_fraction, optional theta_n_rad / theta_e_rad (entered
             angles replace the table), upstream and downstream throat radius ratios, convergent
             half angle, optional inlet diameter, number of points on the divergent wall
  geometry   standalone only: throat_diameter_m, exit_diameter_m, half_angle_rad
  gas        standalone only: gamma, pc_Pa, cstar_m_s
  altitudes_m  chosen altitudes for the separation screening (sea level is always included)
  curve      max_altitude_m, points: the thrust and Isp curve

Result: geometry and stations, wall contour with wall angle, quasi-1D profile (area ratio, Mach,
p/pc), the operating point taken from the motor, the screening table and the altitude curve.
Everything that depends on the motor is ESTIMATE, as the motor is (PLAN 8.13).

Separation: rocketstudio.nozzle.separation, the same functions the solid motor's ballistics call.
The Summerfield row at the motor's ambient pressure uses the motor's lowest steady exit pressure,
so it is the motor's own flag.
"""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from ..core import credibility as cr
from ..core.modules import SolverOutput
from ..propellants import ideal
from . import contour as contour_mod
from . import flow, separation

MODULE_ID = "nozzle"
ADAPTED_BAND = 0.05               # |pe/pa - 1| within this is called adapted
METHODS = {
    "nozzle.contour": ("Nozzle contour: cone or parabolic bell", "Sutton and Biblarz, Rocket Propulsion Elements, 7th ed., section 3.4 and "
                       "Table 3-4; G. V. R. Rao, ARS Journal 30(6), 1960"),
    "nozzle.quasi1d": ("Quasi-one-dimensional isentropic flow, constant gamma", "Ames Research Staff, NACA Report 1135 (1953)"),
    "nozzle.screening": ("Flow-separation screening: Summerfield and Schmucker", separation.SUMMERFIELD_SOURCE + "; " + separation.SCHMUCKER_SOURCE),
}


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# T27: contours by the method of characteristics. Its record is added only to a result that uses it, so the results of cones and bells stay as they were.
MOC_METHOD = ("nozzle.moc", "Nozzle contour by the method of characteristics: truncated ideal contour and minimum-length nozzle",
              "NACA Report 1135 (1953); J. L. Tuttle and D. H. Blount, NASA RP-1104 (1983); M. J. Zucrow and J. D. Hoffman, Gas Dynamics")


class EngineRef(_M):
    source: Literal["solid", "liquid"] | None = "solid"


class ContourIn(_M):
    type: Literal["conical", "bell", "tic", "moc"] = "conical"
    bell_fraction: float = Field(0.8, ge=0.5, le=1.2)
    tic_fraction: float | None = Field(None, ge=contour_mod.TIC_FRACTION_MIN, le=contour_mod.TIC_FRACTION_MAX)      # nothing entered: 100 % of the 15 degree cone
    tic_design_mach: float | None = Field(None, gt=1.0, le=12.0)                                                      # entered: the length follows from it
    theta_n_rad: float | None = Field(None, gt=0, lt=math.radians(60.0))
    theta_e_rad: float | None = Field(None, gt=0, lt=math.radians(45.0))
    upstream_radius_ratio: float = Field(contour_mod.UPSTREAM_RATIO, ge=0.1, le=10)
    downstream_radius_ratio: float = Field(contour_mod.DOWNSTREAM_RATIO, ge=0.05, le=10)
    convergent_half_angle_rad: float = Field(contour_mod.CONVERGENT_HALF_ANGLE, ge=math.radians(5.0), le=math.radians(80.0))
    inlet_diameter_m: float | None = Field(None, gt=0)
    points: int = Field(contour_mod.POINTS_DEFAULT, ge=contour_mod.POINTS_MIN, le=contour_mod.POINTS_MAX)

    @model_validator(mode="after")
    def _both(self):
        if (self.theta_n_rad is None) != (self.theta_e_rad is None):
            raise ValueError("enter both bell angles (inflection and exit) or neither")
        return self

    @model_serializer(mode="wrap")
    def _without_unused(self, handler):
        """T27's two fields are written only when something is entered: older projects keep their input hashes."""
        d = handler(self)
        for k in ("tic_fraction", "tic_design_mach"):
            if d.get(k) is None:
                d.pop(k, None)
        return d


class GeometryIn(_M):
    throat_diameter_m: float = Field(gt=0)
    exit_diameter_m: float = Field(gt=0)
    half_angle_rad: float = Field(math.radians(15.0), gt=0, le=math.radians(45.0))


class GasIn(_M):
    gamma: float = Field(gt=ideal.GAMMA_MIN, lt=ideal.GAMMA_MAX)
    pc_Pa: float = Field(gt=0)
    cstar_m_s: float = Field(gt=0)
    ambient_p_Pa: float = Field(101325.0, ge=0)


class CurveIn(_M):
    max_altitude_m: float = Field(30000.0, gt=0, le=200000.0)
    points: int = Field(61, ge=5, le=501)


class NozzleInputs(_M):
    engine: EngineRef = Field(default_factory=EngineRef)
    contour: ContourIn = Field(default_factory=ContourIn)
    geometry: GeometryIn | None = None
    gas: GasIn | None = None
    altitudes_m: list[float] = Field(default_factory=lambda: [1500.0, 3000.0, 10000.0], max_length=12)
    curve: CurveIn = Field(default_factory=CurveIn)

    @model_validator(mode="after")
    def _source(self):
        if self.engine.source is None and (self.geometry is None or self.gas is None):
            raise ValueError("a nozzle without a motor needs its geometry (throat, exit, half angle) and gas (gamma, pc, c*)")
        if self.engine.source is not None and self.geometry is not None:
            raise ValueError("with a motor as the source the throat, exit and half angle are the motor's inputs; "
                             "remove geometry here (one place in the project)")
        if any(not (0.0 <= h <= 200000.0) for h in self.altitudes_m):
            raise ValueError("altitudes_m must be between 0 and 200 km")
        return self


def default_inputs(source: str | None = "solid") -> dict[str, Any]:
    d: dict[str, Any] = {"engine": {"source": source}, "contour": ContourIn().model_dump(mode="json"), "geometry": None, "gas": None,
                         "altitudes_m": [1500.0, 3000.0, 10000.0], "curve": CurveIn().model_dump(mode="json")}
    if source is None:
        d["geometry"] = {"throat_diameter_m": 0.02, "exit_diameter_m": 0.06, "half_angle_rad": math.radians(15.0)}
        d["gas"] = {"gamma": 1.2, "pc_Pa": 3.0e6, "cstar_m_s": 1500.0, "ambient_p_Pa": 101325.0}
    return d


def geometry_dict(contour_in: dict, throat: float, exit_: float, half_angle: float, inlet: float | None, gamma: float | None = None) -> dict[str, Any]:
    g = {k: v for k, v in contour_in.items() if v is not None}
    if gamma is not None and g.get("type") in contour_mod.BY_CHARACTERISTICS:
        g["gamma"] = gamma
    g.update(throat_diameter_m=throat, exit_diameter_m=exit_, half_angle_rad=half_angle)
    if g.get("inlet_diameter_m") is None and inlet:
        g["inlet_diameter_m"] = inlet
    return g


def contour_values(c: contour_mod.Contour) -> dict[str, Any]:
    geo = dict(c.dims, type=c.type, stations=c.stations, angles_from=c.angles_from, in_table_range=c.in_table_range,
               divergence=c.divergence)
    geo.setdefault("half_angle_rad", None)
    return {"geometry": geo,
            "contour": {"x_m": [round(v, 9) for v in c.x.tolist()], "r_m": [round(v, 9) for v in c.r.tolist()],
                        "wall_angle_rad": [round(v, 9) for v in c.angle.tolist()], "throat_index": c.divergent_from}}


def _expansion(pe: float, pa: float) -> str:
    if not pa > 0:
        return "under-expanded"
    x = pe / pa
    return "adapted" if abs(x - 1.0) <= ADAPTED_BAND else "over-expanded" if x < 1.0 else "under-expanded"


def _records(sources: dict[str, str], moc: bool = False) -> list[cr.CredibilityRecord]:
    methods = cr.load_methods()
    out = []
    for mid, (title, ref) in [*METHODS.items(), *([(MOC_METHOD[0], MOC_METHOD[1:])] if moc else [])]:
        m = methods.get(mid) or cr.MethodRecord(method_id=mid, title=title, module=MODULE_ID, kind="estimate", reference=ref)
        out.append(cr.evaluate(m, {}, sources))
    return out


def solve(inputs: NozzleInputs, upstream: dict, settings: dict, ctx: Any) -> SolverOutput:
    cin = inputs.contour.model_dump(mode="python")
    warnings: list[str] = []
    progress = getattr(ctx, "progress", None)
    if inputs.engine.source == "solid":
        sv = upstream["solid"]
        nz, nom, th = sv["nozzle"], sv["nominal"], sv["thermo"]
        geo_in = geometry_dict(cin, nz["throat_diameter_m"], nz["exit_diameter_m"], nz["half_angle_rad"], nz.get("inlet_diameter_m"), float(th["gamma"]))
        gamma, pc, pc_max = float(th["gamma"]), float(nom["pc_average_Pa"]), float(nom["pc_max_Pa"])
        pe = float(nom["pe_over_pc"]) * pc
        sep = nom["separation"]
        pe_min = sep.get("pe_min_Pa")
        tb = float(nom["burn_time_s"])
        thrust_vac, mdot = float(nom["total_impulse_vac_Ns"]) / tb, float(nom["mass_expelled_kg"]) / tb
        ratio, pa_motor = float(sep["criterion_pe_over_pa"]), float(nom["ambient_p_Pa"])
        thermo_source = str(sv.get("source", ""))
        sources = {"geometry": "solid motor inputs (modules.solid.inputs.nozzle)", "gas": f"solid motor result: {thermo_source[:200]}",
                   "operating point": "solid motor result: burn-average chamber pressure, vacuum thrust and mass flow"}
        cstar = float(nom["cstar_effective_m_s"])
        cf_vac = float(nom["cf_vac_delivered"])
    elif inputs.engine.source == "liquid":
        lv = upstream["liquid"]
        perf, ch = lv["performance"], lv["chamber"]
        geo_in = geometry_dict(cin, ch["throat_diameter_m"], ch["exit_diameter_m"], math.radians(15.0), ch["chamber_diameter_m"], float(perf["gamma"]))
        gamma, pc, pe, cstar, cf_vac = (float(perf[k]) for k in ("gamma", "pc_Pa", "pe_Pa", "cstar_m_s", "cf_vac"))
        pc_max, pe_min, sep = pc, None, None
        thrust_vac, mdot = float(perf["thrust_vac_N"]), float(perf["mdot_kg_s"])
        ratio, pa_motor = separation.SUMMERFIELD_RATIO, float(lv["operating"]["ambient_p_Pa"])
        thermo_source = str(lv.get("source", ""))
        sources = {"geometry": "liquid engine result: throat, exit and chamber diameter", "gas": f"liquid engine result: {thermo_source[:200]}", "operating point": "liquid engine result: design point"}
    else:
        g, gas = inputs.geometry, inputs.gas
        geo_in = geometry_dict(cin, g.throat_diameter_m, g.exit_diameter_m, g.half_angle_rad, None, gas.gamma)
        gamma, pc, pc_max, cstar = gas.gamma, gas.pc_Pa, gas.pc_Pa, gas.cstar_m_s
        pe_min, ratio, pa_motor, sep = None, separation.SUMMERFIELD_RATIO, gas.ambient_p_Pa, None
        thermo_source = "gamma, chamber pressure and c* entered on the Nozzle page (constant-gamma ideal nozzle)"
        sources = {"geometry": "user input (Nozzle page)", "gas": "user input (gamma, pc, c*)"}
    try:
        c = contour_mod.build(geo_in)
    except contour_mod.NozzleError as exc:
        from ..core.modules import ModuleError
        raise ModuleError(exc.code, exc.message, why=exc.why, fix=exc.fix, field=f"contour.{exc.field}" if exc.field else "contour") from None
    warnings += c.warnings
    if progress:
        progress(0.3, "contour")
    out = contour_values(c)
    eps = c.dims["area_ratio"]
    at, ae = 0.25 * math.pi * c.dims["throat_diameter_m"] ** 2, 0.25 * math.pi * c.dims["exit_diameter_m"] ** 2
    prof = flow.axis_profile(c, gamma)
    out["profile"] = {k: [round(v, 9) for v in vals] for k, vals in prof.items()}
    me = prof["mach"][-1]
    if inputs.engine.source is None:
        lam = c.divergence["factor"] if c.divergence["factor"] is not None else 1.0
        idn = ideal.nozzle(gamma, pc, eps=eps)
        pe = idn["pe_Pa"]
        cf_vac = lam * idn["Cf_mom"] + (pe / pc) * eps
        thrust_vac, mdot = cf_vac * pc * at, pc * at / cstar
        pe_min = pe
        if c.divergence["factor"] is None:
            warnings.append("no correction factor is tabulated for this bell, so the thrust is not reduced for divergence")
    elif inputs.engine.source == "solid" and c.type == "bell":
        lam = c.divergence["factor"]
        cone = 0.5 * (1.0 + math.cos(float(sv["nozzle"]["half_angle_rad"])))
        warnings.append("The motor's thrust uses the conical divergence factor "
                        f"{cone:.4f} for its half angle of {math.degrees(float(sv['nozzle']['half_angle_rad'])):.1f} deg; "
                        + (f"this bell contour's tabulated factor is {lam:.4f}." if lam is not None else
                           "no factor is tabulated for this bell contour.")
                        + " The motor result is not changed by the contour chosen here.")
    elif c.type in contour_mod.BY_CHARACTERISTICS:
        lam = c.divergence["factor"]
        if inputs.engine.source == "solid":
            own = 0.5 * (1.0 + math.cos(float(sv["nozzle"]["half_angle_rad"])))
            text = f"The motor's thrust uses the conical divergence factor {own:.4f}"
        else:
            own = perf.get("divergence_factor")
            text = "The engine's thrust uses its own nozzle" + (f" with the divergence factor {float(own):.4f}" if own is not None else "")
        warnings.append(f"{text}; this contour's factor, from the pressure on its wall, is {lam:.4f}. The engine's result is not changed by the contour chosen here.")
    out["operating"] = {"gamma": gamma, "pc_Pa": pc, "pc_max_Pa": pc_max, "pe_Pa": pe, "pe_min_Pa": pe_min, "exit_mach": me,
                        "thrust_vac_N": thrust_vac, "mdot_kg_s": mdot, "cf_vac": cf_vac, "cstar_m_s": cstar,
                        "isp_vac_s": thrust_vac / (mdot * flow.G0), "throat_area_m2": at, "exit_area_m2": ae, "ambient_p_Pa": pa_motor,
                        "basis": {"solid": "burn averages of the solid motor", "liquid": "design point of the liquid engine"}.get(inputs.engine.source, "entered gas, ideal nozzle"),
                        "exit_mach_basis": "quasi-1D, constant gamma, at the geometric area ratio"}
    if progress:
        progress(0.6, "separation screening")
    pe_s = pe_min if pe_min is not None else pe
    rows = []
    for h in [0.0] + [float(x) for x in inputs.altitudes_m if float(x) != 0.0]:
        pa = flow.ambient_pressure(h)
        crit = {r["criterion"]: r for r in separation.screen(pe_s, pa, me, ratio)}
        rows.append({"altitude_m": h, "label": "Sea level" if h == 0.0 else None, "pa_Pa": pa, "pe_over_pa": pe / pa,
                     "pe_min_over_pa": pe_s / pa, "expansion": _expansion(pe, pa), "criteria": crit})
    motor_row = None
    if sep is not None:
        flag = bool(pe_min is not None and separation.summerfield_separates(pe_min, pa_motor, ratio))
        motor_row = {"flag": flag, "ambient_p_Pa": pa_motor, "pe_over_pa_min": sep.get("pe_over_pa_min"), "motor_flag": bool(sep["flag"]),
                     "agrees": flag is bool(sep["flag"]),
                     "note": "Summerfield at the motor's ambient pressure with its lowest steady exit pressure: the same call the motor makes."}
        if flag:
            warnings.append(f"Flow separation likely at the motor's ambient pressure (Summerfield screening): exit pressure falls to "
                            f"{sep.get('pe_over_pa_min'):.2f} of ambient, below {ratio:g}.")
    out["screening"] = {"ratio": ratio, "rows": rows, "motor": motor_row, "exit_pressure_used": "lowest steady exit pressure of the burn"
                        if sep is not None else "exit pressure of the liquid engine's design point" if inputs.engine.source else "exit pressure at the entered chamber pressure",
                        "labels": {"summerfield": {"badge": cr.ESTIMATE, "label": separation.LABEL, "source": separation.SUMMERFIELD_SOURCE},
                                   "schmucker": {"badge": cr.ESTIMATE, "label": separation.LABEL, "source": separation.SCHMUCKER_SOURCE}}}
    n = inputs.curve.points
    alts = [inputs.curve.max_altitude_m * i / (n - 1) for i in range(n)]
    curve = flow.altitude_curve(thrust_vac=thrust_vac, exit_area=ae, mdot=mdot, altitudes=alts)
    curve["summerfield"] = [bool(separation.summerfield_separates(pe_s, pa, ratio)) for pa in curve["pa_Pa"]]
    curve["schmucker"] = [bool(separation.schmucker_separates(pe_s, pa, me)) for pa in curve["pa_Pa"]]
    curve["note"] = "thrust = vacuum thrust - ambient pressure x exit area (nozzle flowing full); where a criterion is flagged the value is not reliable"
    out["altitude"] = curve
    out.update(source=inputs.engine.source or "standalone", badge=cr.ESTIMATE, thermo_source=thermo_source)
    return SolverOutput(values=out, warnings=warnings, credibility=_records(sources, c.type in contour_mod.BY_CHARACTERISTICS))


def engines() -> dict[str, str]:
    from importlib.metadata import version
    try:
        return {"numpy": str(version("numpy"))}
    except Exception:  # noqa: BLE001
        return {"numpy": "?"}


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, NozzleInputs, engines, task="T9")
