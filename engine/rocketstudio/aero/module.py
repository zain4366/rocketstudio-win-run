"""AER-01..03, AER-05..08, UX-AE1..AE3: the aerodynamics service the sidecar routes and the CLI call.

`analyze(design, ...)` returns everything the Aerodynamics page shows for one flight configuration and
one condition: the component table (UX-AE1), the drag breakdown vs Mach power off and on (UX-AE3), the
static margins (launch, burnout, through the burn, at the wind-induced angle), dynamic stability at the
condition, validity warnings and the badge of every number. `sweep(design, var, values, ...)` is the
sweep tool (UX-AE2) with its CSV. Inputs are SI; angles in degrees where named _deg.

Motors are optional ({mount id: {launch_mass_kg, burnout_mass_kg, length_m, launch_cg_m, burnout_cg_m,
diameter_m?}}, rocketstudio.design.massprops' format): without them the margins are those of the
structure alone and say so.
"""

from __future__ import annotations

import copy
import math

from . import barrowman as bm
from . import drag as dg
from . import dynamics as dy
from . import geometry as geo
from . import stability as st
from . import sweep as sw

MACH_GRID = tuple(round(0.05 * i, 2) for i in range(1, 41))          # 0.05 .. 2.0 (UX-AE3)
IN = 0.0254
METHOD = {
    "name": "extended Barrowman and Niskanen drag build-up (rocketstudio.aero)",
    "references": ["Niskanen, OpenRocket technical documentation 13.05 (2013), sections 3.2-3.4, App. B",
                   "Barrowman and Barrowman, The theoretical prediction of the center of pressure, NARAM-8 (1966)",
                   "Box, Bishop and Hunt, Estimating the dynamic and aerodynamic parameters of passively controlled high power "
                   "rockets for flight simulation (2009)"],
    "effects_left_out": ["fin-tip vortices and fin-body interference drag (Niskanen 3.4)", "nonlinear body lift beyond "
                         "Galejs' sin^2 term (AER-09: on the High angle tab only)", "transonic and supersonic body CN_alpha changes (assumed equal to "
                         "subsonic, Niskanen p. 22)", "Mach above 0.8: interpolations and correlations, ESTIMATE"],
}


def configuration(design: dict, config_id: str | None):
    """The active stages of a flight configuration (None: the design's default, else every stage)."""
    cfgs = design.get("configurations") or []
    c = next((c for c in cfgs if c.get("id") == config_id), None) if config_id else None
    if c is None and cfgs and config_id is None:
        c = next((c for c in cfgs if c.get("default")), None)
    return (c or {}).get("stages_active"), (c or {}).get("id")


def analyze(design: dict, config_id: str | None = None, motors: dict | None = None, mach: float = 0.3,
            alpha_deg: float = 0.0, roll_rate: float = 0.0, crosswind_m_s: float = 0.0, speed_m_s: float | None = None,
            altitude_m: float = 0.0, burn_time_s: float | None = None, thrust_t=None, thrust_n=None) -> dict:
    """UX-AE1, UX-AE3, AER-05..08: the Aerodynamics page's numbers for one configuration and condition."""
    stages, cid = configuration(design, config_id)
    m = geo.build(design, stages)
    air = dg.isa(altitude_m)
    mareas = st.motor_base_areas(design, m, motors)
    tab = sw.table(m, mach, alpha_deg, roll_rate, air, mareas)
    launch = st.mass_state(design, motors, stages, 0.0)
    burnout = st.mass_state(design, motors, stages, 1.0) if motors else launch
    # The headline numbers are at the page's condition (Mach and angle of attack, body lift included), as in
    # OpenRocket's component analysis; the alpha = 0 values are kept beside them (static margin as usually
    # quoted) and the dynamic-stability coefficients are linearised about alpha = 0 (small perturbations).
    a0 = bm.analyze(m, mach, 0.0)
    aa = bm.analyze(m, mach, math.radians(alpha_deg)) if alpha_deg else a0
    out = {"configuration": cid, "condition": {"mach": mach, "alpha_deg": alpha_deg, "roll_rate_rad_s": roll_rate,
                                               "altitude_m": altitude_m},
           "table": tab, "cp_x_m": aa["cp_x_m"], "cna": aa["cna"], "cn": aa["cn"], "badge": aa["badge"], "regime": aa["regime"],
           "cna_alpha0": a0["cna"], "cp_x_alpha0_m": a0["cp_x_m"],
           "ref_length_m": m.ref_length, "ref_area_m2": m.ref_area, "length_m": m.length, "fineness": m.fineness,
           "mass": {"launch": launch, "burnout": burnout, "with_motors": bool(motors)},
           "margin_cal": {"launch": st.margin(aa["cp_x_m"], launch["cg_x_m"], m.ref_length),
                          "burnout": st.margin(aa["cp_x_m"], burnout["cg_x_m"], m.ref_length),
                          "launch_alpha0": st.margin(a0["cp_x_m"], launch["cg_x_m"], m.ref_length)},
           "warnings": list(tab["warnings"]), "method": METHOD}
    if not motors:
        out["warnings"].append({"code": "NO_MOTOR", "message": "no motor data: margins are for the rocket without its motor"})
    d_off = dg.curve(m, MACH_GRID, air)
    d_on = dg.curve(m, MACH_GRID, air, True, mareas) if mareas else dict(d_off, power_on=True)
    out["drag"] = {"power_off": d_off, "power_on": d_on, "regimes": {"subsonic": [0, 0.8], "transonic": [0.8, 1.2],
                                                                       "supersonic": [1.2, None]}}
    if motors:
        bt = burn_time_s if burn_time_s is not None else (thrust_t[-1] if thrust_t else 1.0)
        out["through_burn"] = st.through_burn(design, motors, stages, bt, mach, thrust_t, thrust_n, 21, m)
    v = speed_m_s if speed_m_s is not None else mach * air.speed_of_sound
    if crosswind_m_s:
        out["wind"] = st.at_wind(m, launch["cg_x_m"], v, crosswind_m_s, mach, air)
        out["warnings"] += [w for w in out["wind"]["warnings"] if w["code"] == "ALPHA_ABOVE_10"]
    c1, c2 = dy.moment_coefficients(a0["rows"], a0["cna"], a0["cp_x_m"], launch["cg_x_m"], air.density, v, m.ref_area)
    out["dynamic"] = {"speed_m_s": v, "c1_N_m_per_rad": c1, "c2_N_m_s_per_rad": c2,
                      "omega_n_rad_s": dy.natural_frequency(c1, launch["pitch_inertia_kg_m2"]),
                      "damping_ratio": dy.damping_ratio(c1, c2, launch["pitch_inertia_kg_m2"]),
                      "roll_rate_rad_s": roll_rate}
    wn = out["dynamic"]["omega_n_rad_s"]
    if wn > 0 and roll_rate and abs(abs(roll_rate) - wn) / wn < 0.1:
        out["warnings"].append({"code": "ROLL_PITCH_RESONANCE", "message": f"roll rate {abs(roll_rate):.1f} rad/s is within 10 % of the "
                                f"pitch natural frequency {wn:.1f} rad/s (AER-08)"})
    return out


def sweep(design: dict, var: str, values, config_id: str | None = None, mach: float = 0.3, alpha_deg: float = 0.0,
          roll_rate: float = 0.0, altitude_m: float = 0.0, motors: dict | None = None) -> dict:
    """UX-AE2 / AER-03: every coefficient vs Mach, alpha or roll rate, and its CSV."""
    stages, _ = configuration(design, config_id)
    m = geo.build(design, stages)
    rows = sw.sweep(m, var, values, mach, alpha_deg, roll_rate, dg.isa(altitude_m), st.motor_base_areas(design, m, motors))
    return {"variable": var, "rows": rows, "csv": sw.to_csv(rows)}


# ----------------------------------------------------------------------------- V-AERO-01 (TIR-33)

def tir33_design(ex: dict) -> tuple[dict, float]:
    """A design for one TIR-33 example (inches to metres) and the x of the real nose tip in it."""
    from ..design.model import component
    n = ex["nose"]
    r = ex["body_diameter_in"] * IN / 2
    nose = component("nose_cone", "nose", length_m=n["length_in"] * IN, shape=n["shape"], shape_param=n["shape_param"],
                     aft_radius_m=n["base_diameter_in"] * IN / 2)
    tip = n.get("imaginary_tip_ahead_in", 0.0) * IN
    parts = [nose]
    x = n["length_in"] * IN - tip                             # aft end of the nose, from the real tip
    end = ex["length_in"] * IN
    fins_by_tube: list = []
    sh = ex.get("shoulder")
    if sh:
        parts.append(component("body_tube", "body 1", length_m=sh["front_in"] * IN - x, outer_radius_m=r))
        parts.append(component("transition", "shoulder", length_m=sh["length_in"] * IN, shape="conical",
                               fore_radius_m=sh["fore_diameter_in"] * IN / 2, aft_radius_m=sh["aft_diameter_in"] * IN / 2))
        x = (sh["front_in"] + sh["length_in"]) * IN
        r = sh["aft_diameter_in"] * IN / 2
    tube_front = x
    for f in ex["fin_sets"]:
        fins_by_tube.append(component("trapezoid_fins", f["name"], fin_count=f["n"], root_chord_m=f["root_chord_in"] * IN,
                                      tip_chord_m=f["tip_chord_in"] * IN, sweep_m=f["sweep_in"] * IN, span_m=f["span_in"] * IN,
                                      thickness_m=0.0, position={"method": "top", "offset": f["root_le_in"] * IN - tube_front}))
    parts.append(component("body_tube", "body 2", length_m=end - tube_front, outer_radius_m=r, children=fins_by_tube))
    stage = component("stage", "stage", children=parts)
    rocket = component("rocket", ex["example"], children=[stage], reference={"type": "nosecone", "length_m": 0.0})
    return {"schema": 1, "rocket": rocket, "configurations": []}, tip


def tir33_rows(case: dict) -> list:
    """V-AERO-01: our CP and CN_alpha vs the printed values of every TIR-33 example."""
    out = []
    for ex in case["examples"]:
        d, tip = tir33_design(ex)
        m = geo.build(d)
        a = bm.analyze(m, 0.0, 0.0)
        cp_in = (a["cp_x_m"] - tip) / IN
        L = ex["length_in"]
        out.append({"example": ex["example"], "page": ex["page"], "ours_cp": cp_in, "printed_cp": ex["printed"]["cp_in"],
                    "ours_cna": a["cna"], "printed_cna": ex["printed"]["cna"], "length_in": L,
                    "err_rel_length": (cp_in - ex["printed"]["cp_in"]) / L,
                    "cna_rel": (a["cna"] - ex["printed"]["cna"]) / ex["printed"]["cna"]})
    return out


def clone(design: dict) -> dict:
    return copy.deepcopy(design)


# ----------------------------------------------------------------------------- pipeline provider (T13)
# Registered in core.modules.PROVIDERS from T13 (ADR-011 decision 8). The design comes from the design module's
# result (values["design"]: the normalized rocket that result is for) and the motors from its link to the motor
# configurations, so the aero result is always for the rocket and motors the design result is for.

from pydantic import ConfigDict, Field, model_validator  # noqa: E402

from ..design.inputs import AsGiven  # noqa: E402


class FlightSource(AsGiven):
    """UX-AE2: where each curve the flight uses comes from (built-in, an imported table (T22), a flow field's drag table (T29))."""
    model_config = ConfigDict(extra="forbid")
    cd: str = Field("builtin", pattern="^(builtin|imported|cfd)$")
    cna: str = Field("builtin", pattern="^(builtin|imported|cfd)$")


class Condition(AsGiven):
    model_config = ConfigDict(extra="forbid")
    mach: float = Field(0.3, ge=0.01, le=5.0)
    alpha_deg: float = Field(0.0, ge=-30.0, le=30.0)
    roll_rate: float = Field(0.0, ge=-2000.0, le=2000.0)
    altitude_m: float = Field(0.0, ge=-500.0, le=20000.0)


class ImportedTable(AsGiven):
    """AER-04 (T22): the external table as aero.imported.parse read it (one is stored; importing again replaces it)."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field("", max_length=120)
    mach: list[float] = Field(default_factory=list, max_length=6000)
    cd_off: list[float] | None = None
    cd_on: list[float] | None = None
    cna_per_rad: list[float] | None = None
    cp_m: list[float] | None = None
    cp_percent: list[float] | None = None
    rows: int = 0
    alpha_deg: float | None = None
    columns: dict[str, str] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _lengths(self):
        n = len(self.mach)
        if n < 2 or any(b <= a for a, b in zip(self.mach, self.mach[1:])):
            raise ValueError("an imported table needs at least two rising Mach numbers")
        for k in ("cd_off", "cd_on", "cna_per_rad", "cp_m", "cp_percent"):
            v = getattr(self, k)
            if v is not None and len(v) != n:
                raise ValueError(f"{k} has {len(v)} values for {n} Mach numbers")
        return self


class CfdPart(AsGiven):
    model_config = ConfigDict(extra="forbid")
    id: str | None = None
    name: str = Field("", max_length=200)
    cd: list[float]


class CfdTable(AsGiven):
    """AER-04 (T29): the body's pressure drag against Mach from a sweep of Flowfield Studio (cfd_host/sweep.for_flight; one is stored)."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field("", max_length=120)
    mach: list[float] = Field(default_factory=list, max_length=200)
    parts: list[CfdPart] = Field(default_factory=list, max_length=200)
    ref_area_m2: float = Field(gt=0)
    outline_key: str = ""
    altitude_m: float = 0.0
    cells: int = 0
    left_out_points: list[float] = Field(default_factory=list)

    @model_validator(mode="after")
    def _lengths(self):
        n = len(self.mach)
        if n < 2 or any(b <= a for a, b in zip(self.mach, self.mach[1:])):
            raise ValueError("a drag table from the flow field needs at least two rising Mach numbers")
        if not self.parts or any(len(p.cd) != n for p in self.parts):
            raise ValueError("every part of the drag table needs one value for each Mach number")
        return self


class AeroInputs(AsGiven):
    """modules.aero.inputs: the flight's curve sources (T12 /v1/aero/source), the solved condition and the imported table."""
    model_config = ConfigDict(extra="forbid")
    flight_source: FlightSource = Field(default_factory=FlightSource)
    condition: Condition = Field(default_factory=Condition)
    imported: ImportedTable | None = None                     # AER-04 (T22)
    cfd: CfdTable | None = None                               # AER-04 (T29)


def solve(inputs, upstream: dict, settings: dict, ctx):
    """AER-01..03, AER-05..08 through the pipeline: the Aerodynamics page's analysis at the stored condition."""
    from ..core.modules import ModuleError, SolverOutput
    dv = upstream.get("design") or {}
    design = dv.get("design")
    if not isinstance(design, dict):
        raise ModuleError("NO_DESIGN_RESULT", "the design result carries no rocket", fix="solve the design again", field="design")
    inp = inputs if isinstance(inputs, AeroInputs) else AeroInputs.model_validate(inputs or {})
    motors = ((dv.get("motors") or {}).get("by_mount")) or None
    c = inp.condition
    r = analyze(design, None, motors, c.mach, c.alpha_deg, c.roll_rate, 0.0, None, c.altitude_m)
    r["flight_source"] = {"cd": inp.flight_source.cd, "cna": inp.flight_source.cna}
    if "imported" in r["flight_source"].values():             # AER-04 (T22): built-in results stay as they were
        from .imported import AeroTableError, flight_curves
        try:
            curves, warns = flight_curves(geo.build(design, configuration(design, None)[0]),
                                          inp.imported.model_dump() if inp.imported else None, r["flight_source"])
        except AeroTableError as exc:
            raise ModuleError(exc.code, exc.message, exc.why, fix=exc.fix, field=exc.field) from None
        r["flight_curves"] = curves
        r["warnings"] += warns
    if "cfd" in r["flight_source"].values():                  # AER-04 (T29)
        from . import flowfield as ff
        if inp.flight_source.cna == "cfd":
            raise ModuleError("CFD_NO_NORMAL_FORCE", ff.NO_NORMAL_FORCE, fix="choose the built-in estimate or an imported table for CN_alpha", field="flight_source.cna")
        if inp.cfd is None:
            raise ModuleError("CFD_MISSING", "the flight's drag is set to CFD, but no drag table from the flow field is stored", fix="run a sweep in Flowfield Studio and send it to Aerodynamics, or choose the built-in estimate", field="flight_source.cd")
        stages = configuration(design, None)[0]
        m, table = geo.build(design, stages), inp.cfd.model_dump()
        r["flight_curves"] = {**(r.get("flight_curves") or {}), "cd": ff.flight_curve(m, table, MACH_GRID, dg.isa(c.altitude_m), st.motor_base_areas(design, m, motors))}
        r["warnings"] += ff.warnings(m, table)
    return SolverOutput(values=r, warnings=[w["message"] for w in r.get("warnings") or []])


def register(reg) -> None:
    reg.register_solver("aero", solve, AeroInputs, None, task="T13")
