"""FLT-01, FLT-02, FLT-03, FLT-04, FLT-06, FLT-09, FLT-10, FLT-11, FLT-15, FLT-17, FLT-18 (T15): the flight module (module id
"flight"; project inputs = modules.flight.inputs through FlightInputs).

`compute(design, ml_values, aero_values, env_values, recovery_values, inputs)` flies the project's rocket with the motors of a
motor configuration in the launch environment and gives everything the Flight page shows:

  engine "6dof" (default)  RocketPy 1.14.0 (pinned, ADR-006) through rocketstudio.flight.project_adapter, LSODA, rtol 1e-6,
                           max 600 s (PLAN 8.7), inside the network guard; every catalogue variable (rocketstudio.flight.series)
  engine "3dof"            our own fast 3-DOF (FLT-01 ✚): the pitch-term ascent of rocketstudio.flight.fast3dof (T12) and the
                           descent of rocketstudio.recovery.events (T14) with the same devices and triggers; the series a
                           point mass has. It is also the engine of the failure-mode footprints beside each 6-DOF failure run
  summary (FLT-09)         apogee, max speed and Mach, peak acceleration, rail-exit speed, minimum stability margin (rail exit
                           to apogee), max-Q, landing distance and bearing, descent rates (drogue: just before the main
                           opens; main: at landing), lift-off mass, flight time, burnout
  events                   lift-off, rail exit, burnout, max-Q, apogee, each trigger and inflation, landing (plot markers, UX-F3)
  measures                 what the safety checks (rocketstudio.recovery.safety, SET-09 limits) compare: the verdicts and the
                           FLT-15 warnings and FLT-18 ceiling are evaluated when read (rocketstudio.flight.checks), so a changed
                           limit changes them at once and stales nothing (as T14)
  failure (FLT-17)         no parachute, drogue only, main at apogee, motor failure at t, early deployment: impact point and
                           speed of each, in the 6-DOF and in the 3-DOF footprint

Registered in core.modules.PROVIDERS (T15) with FlightInputs; it depends on design, motor_library, aero, environment and
recovery (core.modules.DECLARED), so changing any of them (the motor above all, UX-X1) marks flight Stale.
"""

from __future__ import annotations

import contextlib
import copy
import math
import time
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .. import plugins
from ..core.modules import PROPULSION
from ..design.inputs import AsGiven
from . import series as S
from .airbrakes import AirBrakes
from .avionics import Avionics

MODULE_ID = "flight"
METHOD_6DOF = {
    "name": "RocketPy 6-DOF (pinned 1.14.0, ADR-006) through rocketstudio.flight.project_adapter",
    "integrator": "LSODA, rtol 1e-6, RocketPy's default atol, max 600 s (PLAN 8.7)",
    "inputs": ["mass, CG and inertia from rocketstudio.design.massprops", "drag tables from the aerodynamics (T12) or the flight inputs",
               "lifting surfaces built from the design; RocketPy's own Barrowman gives their lift", "the motor configuration's thrust curve",
               "the launch environment (site, rail, ISA or a custom table, wind table)", "the recovery devices and triggers"],
    "effects_left_out": ["interference between a pod or booster and the body, and between parting stages", "tube fins' lift", "fin airfoil lift curves (flat plates)",
                         "off-axis cluster inertia", "parachute inflation dynamics beyond RocketPy's lag and added mass",
                         "thrust misalignment", "dispersion (the Monte Carlo page, T16)"],
    "known_issues": [],                                                     # FR-T15-01, the moment reference during the burn, is corrected in RocketPy 1.14.0
}
METHOD_3DOF = {
    "name": "own fast 3-DOF: pitch-term ascent (rocketstudio.flight.fast3dof, T12) and point-mass descent (rocketstudio.recovery.events, T14)",
    "integrator": "RK4 5 ms burn / 20 ms coast (ascent); RK4 10 ms / 50 ms under a canopy (descent)",
    "includes": ["RocketPy 1.14's variable-mass pitch terms during the burn (jet damping, inertia rate, jet Coriolis moment)",
                 "the turn about the lower rail button while only that one is on the rail", "without an open parachute: the turnover past apogee"],
    "effects_left_out": ["roll and yaw", "lift on the descent", "a deployment during the ascent changes nothing until apogee",
                         "Earth rotation", "weathercocking of a staged flight (thrust along the velocity)"],
}


# ----------------------------------------------------------------------------- inputs

class MotorSource(AsGiven):
    model_config = ConfigDict(extra="forbid")
    source: str = Field("motor_library", description="where the motor comes from: the motor configurations (solid, library, file)")

    @field_validator("source")
    @classmethod
    def _src(cls, v):
        if v not in PROPULSION:
            raise ValueError(f"motor source must be one of {', '.join(PROPULSION)}")
        return v


class Drag(AsGiven):
    """Where the Cd(Mach) the flight uses comes from: the aerodynamics (default), a table, or a constant."""
    model_config = ConfigDict(extra="forbid")
    source: Literal["aero", "table", "constant"] = "aero"
    power_off: list[list[float]] | None = Field(None, max_length=400)
    power_on: list[list[float]] | None = Field(None, max_length=400)
    cd: float | None = Field(None, gt=0.0, le=5.0)

    @field_validator("power_off", "power_on")
    @classmethod
    def _tab(cls, v):
        if v is None:
            return v
        last = -1.0
        for p in v:
            if len(p) != 2 or not all(math.isfinite(float(x)) for x in p) or not (0.0 <= p[0] <= 30.0) or not (0.0 < p[1] <= 5.0):
                raise ValueError("each row is [Mach 0..30, Cd 0..5]")
            if p[0] <= last:
                raise ValueError("Mach must increase from row to row")
            last = p[0]
        if len(v) < 2:
            raise ValueError("a drag table needs at least 2 rows")
        return v

    @model_validator(mode="after")
    def _need(self):
        if self.source == "table" and not self.power_off:
            raise ValueError("a drag table needs power_off rows")
        if self.source == "constant" and self.cd is None:
            raise ValueError("a constant drag needs cd")
        return self


class Integrator(AsGiven):
    model_config = ConfigDict(extra="forbid")
    rtol: float = Field(1e-6, ge=1e-10, le=1e-3)
    max_time_s: float = Field(600.0, gt=1.0, le=7200.0)
    max_step_s: float | None = Field(None, gt=0.0, le=10.0)


class Sensors(AsGiven):
    """FLT-06: the deployment electronics' sampling and the barometric noise RocketPy adds to the pressure it gives triggers."""
    model_config = ConfigDict(extra="forbid")
    sampling_rate_hz: float = Field(100.0, ge=1.0, le=2000.0)
    noise_mean_Pa: float = Field(0.0, ge=-1000.0, le=1000.0)
    noise_sd_Pa: float = Field(0.0, ge=0.0, le=5000.0)
    noise_corr: float = Field(0.0, ge=0.0, lt=1.0, description="time correlation of the noise between samples")
    seed: int = Field(42, ge=0, le=2**31 - 1)


class Failure(AsGiven):
    """FLT-17: which failure modes run, the motor-failure time and the early-deployment time (None: half the burn, burnout)."""
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    modes: list[Literal["no_parachute", "drogue_only", "main_at_apogee", "motor_failure", "early_deployment"]] | None = None
    motor_fail_t_s: float | None = Field(None, gt=0.0, le=600.0)
    early_deploy_t_s: float | None = Field(None, ge=0.0, le=600.0)


class Earth(AsGiven):
    """FLT-08 (T23): the Coriolis and centrifugal effect of the turning Earth at the site's latitude (RocketPy's, on unless switched off)."""
    model_config = ConfigDict(extra="forbid")
    rotation: bool = True


class DragCalibration(AsGiven):
    """FLT-23 (T23a): the factor on both Cd(Mach) tables that makes the project's own flight reach the apogee a real flight measured
    (rocketstudio.flight.calibrate). In force only while the user has applied it; which flight it came from travels with it."""
    model_config = ConfigDict(extra="forbid")
    factor: float = Field(ge=0.5, le=2.0)
    flight: str = Field("", max_length=64)
    name: str = Field("", max_length=80)
    date: str = Field("", max_length=32)


class PluginRef(AsGiven):
    """FLT-16 (T25): a plugin by its file name and the SHA-256 of the text the project was made with; never its code."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=4, max_length=70, pattern=r"^[A-Za-z0-9][A-Za-z0-9_\-]*\.py$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    params: dict[str, bool | int | float | str] = Field(default_factory=dict, max_length=40)


class FlightInputs(AsGiven):
    """FLT-01..FLT-18: modules.flight.inputs (SI)."""
    model_config = ConfigDict(extra="forbid")
    motor: MotorSource = Field(default_factory=MotorSource)
    configuration: str | None = Field(None, max_length=64)
    engine: Literal["6dof", "3dof"] = "6dof"
    drag: Drag = Field(default_factory=Drag)
    integrator: Integrator = Field(default_factory=Integrator)
    sensors: Sensors = Field(default_factory=Sensors)
    failure: Failure = Field(default_factory=Failure)
    earth: Earth = Field(default_factory=Earth)                                 # T23 (FLT-08)
    air_brakes: AirBrakes = Field(default_factory=AirBrakes)                    # T23 (FLT-07)
    avionics: Avionics = Field(default_factory=Avionics)                        # T23 (FLT-21): the export's sensors; no part of the flight
    plugins: list[PluginRef] = Field(default_factory=list, max_length=8)        # T25 (FLT-16): the user's trusted Python plugins, in order
    drag_calibration: DragCalibration | None = None                             # T23a (FLT-23): the applied drag correction

    @model_validator(mode="before")
    @classmethod
    def _no_correction(cls, v):
        """A correction that is not there is not stored: the inputs (and every hash of them) stay those of a project that never had one."""
        return {k: x for k, x in v.items() if k != "drag_calibration" or x is not None} if isinstance(v, dict) else v


# in `flown_inputs` only when given: older results stay as they were (drag_calibration: T23a)
NEW_IN_T23 = ("earth", "air_brakes", "avionics", "plugins", "drag_calibration")


FAILURE_MODES = ("no_parachute", "drogue_only", "main_at_apogee", "motor_failure", "early_deployment")
FAILURE_TITLES = {"no_parachute": "No parachute (ballistic)", "drogue_only": "Drogue only", "main_at_apogee": "Main at apogee",
                  "motor_failure": "Motor failure", "early_deployment": "Early deployment"}


# ----------------------------------------------------------------------------- helpers

def _finite(x: Any) -> Any:
    if isinstance(x, float):
        return float(x) if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_finite(v) for v in x]
    if isinstance(x, np.generic):
        return _finite(x.item())
    return x


def _bearing(x: float, y: float) -> float:
    return math.degrees(math.atan2(x, y)) % 360.0 if math.hypot(x, y) > 0 else 0.0


def _at(ts: np.ndarray, ys: np.ndarray, t: float) -> float:
    return float(np.interp(t, ts, ys))


def _rocketpy_version() -> str:
    from .rocketpy_adapter import rocketpy_version
    return rocketpy_version()


class _Seeded:
    """np.random seeded for one flight, restored afterwards: for whatever draws from the global generator (RocketPy's parachutes have
    generators of their own since 1.14: rocketpy_adapter.seed_noise)."""

    def __init__(self, seed: int):
        self.seed = int(seed)

    def __enter__(self):
        self.state = np.random.get_state()
        np.random.seed(self.seed)

    def __exit__(self, *exc):
        np.random.set_state(self.state)
        return False


# ----------------------------------------------------------------------------- 6-DOF

def clean_solution(fl) -> int:
    """RocketPy (1.13 and 1.14) adds a flight phase at the same time as the one before it when two devices trigger at one sampling node
    (it says so: "Trying to add flight phase starting *together*..."); the solution then holds a repeated time, and the spline
    Functions built from it (vx, vy, vz and everything derived) get NaN coefficients. The repeated rows are removed (the last
    state at a time is kept) before any of those Functions is built; the integration itself is not touched. Returns the number
    of rows removed (reported with the result)."""
    sol = list(fl.solution)
    keep, n = [], 0
    for row in sol:
        if keep and float(row[0]) <= float(keep[-1][0]):
            keep[-1] = row
            n += 1
        else:
            keep.append(row)
    if n:
        fl.solution = keep
        for k in ("solution_array", "time"):
            fl.__dict__.pop(k, None)
    return n


def run_6dof(design, ml_values, aero_values, env_values, inputs, variant=None, guard=None):
    """One RocketPy flight: (Flight, Built, seconds). `guard` (a NetworkGuard) counts connection attempts across runs."""
    from rocketpy import Flight
    from . import burnstep, staging
    from . import project_adapter as pa
    from .rocketpy_adapter import NetworkGuard
    plugins.refuse_outside(inputs, "this calculation")                       # T25 (FLT-16): never flown without them, never without their guard
    if staging.needed(design, ml_values, inputs.configuration):              # T23 (FLT-05): a chain of flights
        return staging.fly_6dof(design, ml_values, aero_values, env_values, inputs, variant, guard)
    t0 = time.perf_counter()

    def one(careful):
        with _Seeded(inputs.sensors.seed), (NetworkGuard() if guard is None else contextlib.nullcontext()):
            built = pa.build(design, ml_values, aero_values, env_values, inputs, variant)
            kw = dict(rocket=built.rocket, environment=built.environment, **built.flight_kwargs)
            if not careful:
                return Flight(**kw), built
            t_b = float(built.motor.burn_out_time)
            return burnstep.flight(t_b, burnstep.step_for(t_b), **kw), built
    fl, built = one(False)
    if burnstep.on_rail(fl):                                                 # the integrator stepped over a short burn, or the rocket is too heavy
        fl, built = one(True)
        if burnstep.on_rail(fl):
            raise pa.AdapterError("NEVER_LEAVES_RAIL", "the rocket never leaves the rail", "the motor's thrust does not lift it",
                                  "choose a stronger motor, or make the rocket lighter", "motor_library")
    built.info["repeated_rows_removed"] = clean_solution(fl)
    return fl, built, time.perf_counter() - t0


def deployments_6dof(fl, built) -> list[dict]:
    """Trigger and inflation time, altitude and speed of every device that opened (RocketPy's parachute_events)."""
    elev = float(built.environment.elevation)
    by = {d["id"]: d for d in built.devices}
    out = []
    for ev in getattr(fl, "parachute_events", []) or []:
        t, p = float(ev[0]), ev[1]
        d = by.get(p.name, {})
        ti = t + float(p.lag)
        out.append({"id": p.name, "name": d.get("name", p.name), "kind": d.get("kind"), "event": d.get("flown_event"), "trigger_t_s": t,
                    "inflated_t_s": ti, "altitude_agl_m": float(fl.z(ti)) - elev, "speed_m_s": float(fl.speed(ti)),
                    "trigger_altitude_agl_m": float(fl.z(t)) - elev, "vz_at_trigger_m_s": float(fl.vz(t)), "cda_m2": float(p.cd_s)})
    out.sort(key=lambda r: r["inflated_t_s"])
    for i, r in enumerate(out):
        r["role"] = "main" if i == len(out) - 1 else ("drogue" if i == 0 else "intermediate")
    return out


IN_THE_AIR_M = 5.0        # a landing ends within centimetres of the ground


def impact_6dof(fl, built) -> dict:
    elev = float(built.environment.elevation)
    x, y = float(fl.x_impact), float(fl.y_impact)
    tf = float(fl.t_final)
    vz = float(fl.impact_velocity)
    up = float(fl.z(tf)) - elev
    if up > IN_THE_AIR_M:                                  # T32a: stopped at its time limit; RocketPy then gives zeros for the impact, which read like a landing at rest on the pad
        x, y, vz = float(fl.x(tf)), float(fl.y(tf)), float(fl.vz(tf))
    return {"impact_m": [x, y], "distance_m": math.hypot(x, y), "bearing_deg": _bearing(x, y), "impact_speed_m_s": abs(float(fl.speed(tf))),
            "vertical_m_s": abs(vz), "landing_t_s": tf, "apogee_agl_m": float(fl.apogee) - elev,
            "apogee_t_s": float(fl.apogee_time), "apogee_m": [float(fl.apogee_x), float(fl.apogee_y)], **({"in_the_air_m": up} if up > IN_THE_AIR_M else {})}


def not_landed(imp: dict) -> list[str]:
    """The warning of a flight that its time limit stopped above the ground."""
    up = imp.get("in_the_air_m")
    return [] if up is None else [f"The flight was stopped at its time limit, {imp['landing_t_s']:.0f} s after lift-off and still {up:.0f} m above the ground. What is called landing here is that moment: "
                                  "the rocket drifts farther than shown. Raise Maximum time under Advanced on the Flight page and fly again."]


# ----------------------------------------------------------------------------- 3-DOF

def _pitch_inputs(design, link, mp, aero_values):
    """The pitch term's inputs from our model: each lifting surface's CN_alpha and CP (Barrowman at Mach 0, alpha 0, as T12's
    pitch_terms), CG and pitch inertia against time (launch to burnout, by the burnt fraction of the impulse)."""
    from ..aero import barrowman as bm
    from ..aero import geometry as geo
    model = geo.build(design)
    a = bm.analyze(model, 0.0, 0.0)
    surf = [(r["cp_x"], r["cna"]) for r in a["rows"] if abs(r["cna"]) > 1e-12]
    if ((aero_values or {}).get("flight_curves") or {}).get("cna"):       # AER-04 (T22): the imported table's factor on the fins
        from ..aero.imported import fin_factor_at
        k, fin_ids = fin_factor_at(aero_values, 0.0), {f.id for f in model.fins} | {f.id for f in model.tube_fins}
        surf = [(r["cp_x"], r["cna"] * (k if r["id"] in fin_ids else 1.0)) for r in a["rows"] if abs(r["cna"]) > 1e-12]
    th = np.asarray(link["thrust"], float)
    imp = np.concatenate([[0.0], np.cumsum(0.5 * (th[1:, 1] + th[:-1, 1]) * np.diff(th[:, 0]))])
    frac = imp / imp[-1] if imp[-1] > 0 else np.zeros_like(imp)
    L, B = mp["launch"], mp["burnout"]
    cg = L["cg_m"][0] + frac * (B["cg_m"][0] - L["cg_m"][0])
    # inertia about the moving CG: interpolate the masses' second moments, as the propellant burns in place
    ii = L["rocketpy_inertia"]["I11"] + frac * (B["rocketpy_inertia"]["I11"] - L["rocketpy_inertia"]["I11"])
    return surf, th[:, 0].tolist(), cg.tolist(), ii.tolist()


def run_3dof(design, ml_values, aero_values, env_values, inputs, variant=None, keep=True):
    """Our 3-DOF flight with the same devices and triggers (FLT-01 fast path, FLT-17 footprints)."""
    from ..recovery import events as rev
    from ..recovery.module import _accel_estimate, devices_of
    from . import environment as envm
    from . import project_adapter as pa
    from .atmosphere import G0
    from .fast3dof import Fast3DofInput, simulate, turn_over
    from . import staging
    if inputs.plugins:                                                       # T25 (FLT-16)
        raise plugins.PluginError("PLUGINS_6DOF_ONLY", "the 3-DOF engine does not fly plugins", "plugins act on what enters the 6-DOF flight",
                                  "choose the 6-DOF engine, or take the plugins out of the flight", "engine")
    if staging.needed(design, ml_values, inputs.configuration):              # T23 (FLT-05)
        return staging.fly_3dof(design, ml_values, aero_values, env_values, inputs, variant, keep)
    var = variant or pa.Variant()
    link, mp, warns = pa.link_and_mass(design, ml_values, inputs.configuration)
    if var.structure_mass_add_kg != 0.0 or var.structure_cg_add_m != 0.0:
        # T16 (MC-01): the structure's mass and CG dispersed, as the 6-DOF adapter does (inertia about its own CG kept)
        mp = copy.deepcopy(mp)
        sm_, sx_ = float(mp["structure"]["mass_kg"]), float(mp["structure"]["cg_m"][0])
        for k in ("launch", "burnout"):
            m_, x_ = pa.dispersed_mass(float(mp[k]["mass_kg"]), float(mp[k]["cg_m"][0]), var, sm_, sx_)
            mp[k]["mass_kg"] = m_
            mp[k]["cg_m"] = [x_] + list(mp[k]["cg_m"][1:])
    places, _ = pa.placements(design)
    prof = envm.profile_of(env_values)
    elev = float(env_values["site"]["elevation_m"])
    rail = env_values["rail"]
    thrust = pa.dispersed_thrust([(float(t), float(f)) for t, f in link["thrust"]], var)     # T16: neutral = unchanged
    m_l, m_b = float(mp["launch"]["mass_kg"]), float(mp["burnout"]["mass_kg"])
    prop = m_l - m_b
    if var.motor_fail_t_s is not None:
        ts, fs = np.array([p[0] for p in thrust]), np.array([p[1] for p in thrust])
        i_tot = float(np.sum(0.5 * (fs[1:] + fs[:-1]) * np.diff(ts)))
        tf = float(var.motor_fail_t_s)
        cut = [p for p in thrust if p[0] < tf] + [(tf, float(np.interp(tf, ts, fs))), (tf + 1e-3, 0.0)]
        cts, cfs = np.array([p[0] for p in cut]), np.array([p[1] for p in cut])
        i_cut = float(np.sum(0.5 * (cfs[1:] + cfs[:-1]) * np.diff(cts)))
        burnt = prop * (i_cut / i_tot if i_tot > 0 else 0.0)
        m_b += prop - burnt
        prop = burnt
        thrust = cut
    off, on, _ = pa._drag_tables(aero_values, inputs)
    off, on = pa._with_zero(off), pa._with_zero(on)
    off, on = pa.dispersed_drag(off, var), pa.dispersed_drag(on, var)                       # T16: neutral = unchanged
    grid = sorted({m for m, _ in off} | {m for m, _ in on})
    cd_off = np.interp(grid, [m for m, _ in off], [c for _, c in off])
    cd_on = np.interp(grid, [m for m, _ in on], [c for _, c in on])
    aref = float(aero_values["ref_area_m2"])
    rb = pa._rail_buttons(places)
    rl = float(rail["length_m"])
    x_noz = max(float(places[r["mount_id"]].instances[0][0]) + float(places[r["mount_id"]].length)
                + float((places[r["mount_id"]].comp.get("motor_mount") or {}).get("overhang_m") or 0.0) for r in mp["motors"])
    eff = rl - abs(x_noz - rb[0]) if rb else rl
    surf, ct, cg, ii = _pitch_inputs(design, {"thrust": thrust}, mp, aero_values)
    # RocketPy's variable-mass pitch terms (ADR-015 decision 14): dry centre of mass = the burnout CG (rocket + empty motors,
    # with a failed motor's unburnt propellant), nozzle exit and radius as the adapter gives them to RocketPy
    r_noz = 0.5 * max(float((link.get("motors") or {}).get(r["mount_id"], {}).get("diameter_m") or 0.0) for r in mp["motors"])
    g = float(env_values["site"].get("gravity_m_s2") or G0)
    inp = Fast3DofInput(dry_mass_kg=m_b, propellant_mass_kg=max(prop, 0.0), thrust_time_s=[p[0] for p in thrust], thrust_N=[p[1] for p in thrust],
                        reference_area_m2=aref, cd_mach=list(grid), cd_power_off=cd_off.tolist(), cd_power_on=cd_on.tolist(),
                        rail_length_m=max(eff, 0.0), inclination_deg=float(rail["inclination_deg"]), heading_deg=float(rail["heading_deg"]),
                        elevation_m=elev, gravity_m_s2=g, atmosphere=prof.layered(), attitude="pitch", pitch_surfaces=surf,
                        cg_time_s=ct, cg_x_m=cg, pitch_inertia_time_s=ct, pitch_inertia_kg_m2=ii,
                        pitch_dry_cg_x_m=float(mp["burnout"]["cg_m"][0]), pitch_nozzle_x_m=x_noz, pitch_nozzle_radius_m=r_noz,
                        rail_button_x_m=rb[1] if rb else None, rail_length_lower_m=rl - abs(x_noz - rb[1]) if rb else None)     # T32a
    asc = simulate(inp, keep_trajectory=True)
    tr = asc.trajectory
    tacc, vest = _accel_estimate(tr, G0)
    t_burn = float(thrust[-1][0])
    devs = devices_of(design, (link.get("configuration") or {}).get("id"), None)
    ej = None
    cfg_id = (link.get("configuration") or {}).get("id")
    for st in (next((c for c in (ml_values or {}).get("configurations") or [] if c.get("id") == cfg_id), {}) or {}).get("stages") or []:
        for m in st.get("mounts") or []:
            d = m.get("ejection_delay")
            if isinstance(d, (int, float)) and not isinstance(d, bool):
                ej = float(d)
                break
        break
    active, opened, notes = [], [], []
    for d in devs:
        if var.devices is not None and d["id"] not in var.devices:
            continue
        d = pa.dispersed_device(d, var)                                                    # T16: neutral = unchanged
        ev = var.retrigger.get(d["id"], d["event"])
        dd = dict(d, event=ev)
        if var.deploy_all_at_s is not None:
            dd.update(event="launch", delay_s=float(var.deploy_all_at_s))
        ev = dd["event"]
        if ev in ("never", "lowerstageseparation"):
            continue
        if ev == "ejection":
            if ej is None:
                continue
            dd["t_trigger_s"] = t_burn + ej
        if ev == "accelerometer":
            for k in range(1, len(tacc)):
                if tacc[k] > t_burn and vest[k - 1] > 0 >= vest[k]:
                    f = vest[k - 1] / (vest[k - 1] - vest[k])
                    dd["t_trigger_s"] = float(tacc[k - 1] + f * (tacc[k] - tacc[k - 1]))
                    break
        tdep = None
        if dd.get("t_trigger_s") is not None:
            tdep = dd["t_trigger_s"] + float(dd.get("delay_s") or 0.0)
        elif ev == "launch":
            tdep = float(dd.get("delay_s") or 0.0)
        if tdep is not None and tdep < asc.apogee_time_s:
            opened.append(dd)
            notes.append(f"{dd['name']} opens during the ascent (t = {tdep:.2f} s): the 3-DOF opens it at apogee")
        else:
            active.append(dd)
    vx, vy, vz = asc.apogee_velocity_m_s or (0.0, 0.0, 0.0)
    start = {"t_s": asc.apogee_time_s, "x_m": asc.apogee_x_m, "y_m": asc.apogee_y_m, "z_asl_m": asc.apogee_asl_m, "vx": vx, "vy": vy,
             "vz": 0.0, "v_est": float(vest[-1]) if len(vest) else 0.0}
    # T32a: nothing is open at apogee and nothing opens before half its height: the rocket turns over by its own aerodynamics first
    turned = None
    if not opened and all(d["event"] == "altitude" and float(d["altitude_m"]) < 0.5 * asc.apogee_agl_m for d in active):
        turned = turn_over(asc, asc.apogee_asl_m - 0.5 * asc.apogee_agl_m)
        start.update(t_s=turned["t_s"][-1], x_m=turned["x_m"][-1], y_m=turned["y_m"][-1], z_asl_m=turned["z_m"][-1],
                     vx=turned["vx"][-1], vy=turned["vy"][-1], vz=turned["vz"][-1])
    machs, cdo = [m for m, _ in off], [c for _, c in off]
    levels = [x["height_agl_m"] for x in env_values["wind"]["levels"]] or [0.0]
    dsc = rev.descend(start, m_b, active, lambda M: float(np.interp(M, machs, cdo)) * aref, prof, elev, levels, opened=opened)
    if turned is not None and len(turned["t_s"]) > 1:                                       # the path between, before the descent's own
        d = dsc["trajectory"]
        for k, v in (("t_s", turned["t_s"]), ("z_agl_m", [z - elev for z in turned["z_m"]]), ("x_m", turned["x_m"]), ("y_m", turned["y_m"]),
                     ("vertical_m_s", [-v for v in turned["vz"]])):
            d[k] = [*v, *list(d[k])[1:]]
    land = dsc["landing"]
    out = {"impact_m": [land["x_m"], land["y_m"]], "distance_m": math.hypot(land["x_m"], land["y_m"]), "bearing_deg": _bearing(land["x_m"], land["y_m"]),
           "impact_speed_m_s": land["speed_m_s"], "vertical_m_s": land["vertical_m_s"], "landing_t_s": land["t_s"], "apogee_agl_m": asc.apogee_agl_m,
           "apogee_t_s": asc.apogee_time_s, "apogee_m": [asc.apogee_x_m, asc.apogee_y_m], "rail_exit_speed_m_s": asc.rail_exit_speed_m_s,
           "max_speed_m_s": asc.max_speed_m_s, "max_mach": asc.max_mach, "burnout_t_s": asc.burnout_time_s,
           "deployments": dsc["deployments"], "notes": notes + dsc["notes"] + warns}
    if keep:
        out["_asc"], out["_desc"], out["_mass_desc"], out["_elev"] = asc, dsc, m_b, elev
    return out


# ----------------------------------------------------------------------------- summary

def summarise(ser: dict, deps: list[dict], built_info: dict, fl: Any | None, imp: dict, elev: float) -> tuple[dict, list[dict]]:
    """FLT-09 cards and the event list (UX-F3 markers) from the series of a flight."""
    t = np.asarray(ser["t"], float)
    alt = np.asarray(ser["altitude"], float)
    t_ap = imp["apogee_t_s"]
    asc = t <= t_ap + 1e-9

    def peak(key, mask=asc):
        a = np.asarray(ser.get(key, np.full_like(t, np.nan)), float)
        a = np.where(mask & np.isfinite(a), a, -np.inf)
        i = int(np.argmax(a)) if len(a) else 0
        return (float(a[i]) if np.isfinite(a[i]) else None), float(t[i]) if len(t) else None

    sm = {}
    sm["apogee_agl_m"], sm["apogee_t_s"] = imp["apogee_agl_m"], t_ap
    sm["max_speed_m_s"], sm["max_speed_t_s"] = peak("speed")
    sm["max_mach"], sm["max_mach_t_s"] = peak("mach")
    sm["max_acceleration_m_s2"], sm["max_acceleration_t_s"] = peak("acceleration")
    sm["max_q_Pa"], sm["max_q_t_s"] = peak("dynamic_pressure")
    sm["rail_exit_speed_m_s"] = float(fl.out_of_rail_velocity) if fl is not None else imp.get("rail_exit_speed_m_s")
    sm["rail_exit_t_s"] = float(fl.out_of_rail_time) if fl is not None else None
    sm["burnout_t_s"] = float(built_info["motor"]["burn_time_s"])
    if "stability_margin" in ser and fl is not None:
        sel = (t >= sm["rail_exit_t_s"]) & asc
        a = np.where(sel & np.isfinite(ser["stability_margin"]), ser["stability_margin"], np.inf)
        i = int(np.argmin(a))
        sm["min_stability_margin_cal"], sm["min_stability_margin_t_s"] = (float(a[i]), float(t[i])) if np.isfinite(a[i]) else (None, None)
        sm["static_margin_t0_cal"] = float(fl.static_margin(0.0))
    sm["landing_distance_m"], sm["landing_bearing_deg"] = imp["distance_m"], imp["bearing_deg"]
    sm["landing_x_m"], sm["landing_y_m"] = imp["impact_m"]
    sm["impact_speed_m_s"], sm["impact_vertical_m_s"] = imp["impact_speed_m_s"], imp["vertical_m_s"]
    sm["flight_time_s"] = imp["landing_t_s"]
    sm["liftoff_mass_kg"] = built_info["launch_mass_kg"]
    sm["burnout_mass_kg"] = built_info["burnout_mass_kg"]
    main = deps[-1] if deps else None
    sm["main_descent_m_s"] = imp["vertical_m_s"] if main else None
    sm["drogue_descent_m_s"] = None
    if len(deps) >= 2:
        tm = main["trigger_t_s"]
        dr = np.asarray(ser.get("descent_rate"), float)
        sm["drogue_descent_m_s"] = _at(t, dr, tm)
    sm["main_deploy_speed_m_s"] = main["speed_m_s"] if main else None
    sm["main_deploy_altitude_m"] = main["altitude_agl_m"] if main else None
    ev = [{"kind": "launch", "t_s": 0.0, "altitude_agl_m": 0.0, "label": "Lift-off"}]
    if sm.get("rail_exit_t_s") is not None:
        ev.append({"kind": "rail_exit", "t_s": sm["rail_exit_t_s"], "altitude_agl_m": _at(t, alt, sm["rail_exit_t_s"]), "label": "Rail exit"})
    ev.append({"kind": "burnout", "t_s": sm["burnout_t_s"], "altitude_agl_m": _at(t, alt, sm["burnout_t_s"]), "label": "Burnout"})
    if sm.get("max_q_t_s") is not None and sm.get("max_q_Pa") is not None:
        ev.append({"kind": "max_q", "t_s": sm["max_q_t_s"], "altitude_agl_m": _at(t, alt, sm["max_q_t_s"]), "label": "Max-Q"})
    ev.append({"kind": "apogee", "t_s": t_ap, "altitude_agl_m": imp["apogee_agl_m"], "label": "Apogee"})
    for d in deps:
        ev.append({"kind": "trigger", "t_s": d["trigger_t_s"], "altitude_agl_m": d["trigger_altitude_agl_m"], "label": f"{d['name']} triggered",
                   "id": d["id"]})
        ev.append({"kind": d["role"], "t_s": d["inflated_t_s"], "altitude_agl_m": d["altitude_agl_m"], "label": f"{d['name']} open", "id": d["id"]})
    ev.append({"kind": "landing", "t_s": imp["landing_t_s"], "altitude_agl_m": 0.0, "label": "Landing"})
    ev.sort(key=lambda e: e["t_s"])
    return sm, ev


def measures_of(sm: dict, info: dict, recovery_values: dict | None) -> dict:
    """What rocketstudio.recovery.safety compares (STR-08, SET-09), from this flight."""
    th = None
    parts = ((recovery_values or {}).get("landing") or {}).get("parts") or []
    v = sm.get("impact_vertical_m_s") or 0.0
    ke = [0.5 * float(p["mass_kg"]) * v * v for p in parts] if parts else [0.5 * float(info["burnout_mass_kg"]) * v * v]
    names = [p.get("name") for p in parts] if parts else ["rocket"]
    asc = (recovery_values or {}).get("ascent") or {}
    th = asc.get("thrust_weight")
    margin = sm.get("min_stability_margin_cal")
    return {"margin_cal": margin if margin is not None else asc.get("margin_cal"), "rail_exit_m_s": sm.get("rail_exit_speed_m_s"),
            "thrust_weight": th, "max_mach": sm.get("max_mach"), "max_q_Pa": sm.get("max_q_Pa"),
            "main_descent_m_s": sm.get("main_descent_m_s"), "drogue_descent_m_s": sm.get("drogue_descent_m_s"), "landing_ke_J": ke,
            "landing_parts": names, "main_deploy_m_s": sm.get("main_deploy_speed_m_s"), "apogee_m": sm.get("apogee_agl_m"),
            "motor_class": asc.get("motor_class")}


# ----------------------------------------------------------------------------- failure modes

def failure_modes(design, ml_values, aero_values, env_values, inputs, nominal_deps: list[dict], burn_time: float, guard, progress=None) -> dict:
    """FLT-17: each failure mode flown in the 6-DOF and in the 3-DOF footprint."""
    from .project_adapter import Variant
    fi = inputs.failure
    modes = list(fi.modes or FAILURE_MODES)
    t_fail = float(fi.motor_fail_t_s) if fi.motor_fail_t_s is not None else 0.5 * burn_time
    t_early = float(fi.early_deploy_t_s) if fi.early_deploy_t_s is not None else burn_time
    main = nominal_deps[-1]["id"] if nominal_deps else None
    out = []
    for k, mid in enumerate(modes):
        row = {"id": mid, "title": FAILURE_TITLES[mid], "applies": True}
        if mid == "no_parachute":
            var = Variant(devices=[])
            row["what"] = "no device opens: the rocket falls ballistically"
        elif mid == "drogue_only":
            if len(nominal_deps) < 2:
                row.update(applies=False, why="single deployment: there is no drogue (the only device is the main)")
                out.append(row)
                continue
            var = Variant(devices=[d["id"] for d in nominal_deps if d["id"] != main])
            row["what"] = f"the main ({nominal_deps[-1]['name']}) does not open"
        elif mid == "main_at_apogee":
            if not main:
                row.update(applies=False, why="no device opens in the nominal flight")
                out.append(row)
                continue
            var = Variant(retrigger={main: "apogee"})
            row["what"] = f"the main ({nominal_deps[-1]['name']}) opens at apogee"
        elif mid == "motor_failure":
            var = Variant(motor_fail_t_s=t_fail)
            row["what"] = f"the motor stops at t = {t_fail:.2f} s (unburnt propellant stays in the case)"
            row["set_t_s"] = t_fail
        else:
            if not nominal_deps:
                row.update(applies=False, why="no device opens in the nominal flight")
                out.append(row)
                continue
            var = Variant(deploy_all_at_s=t_early)
            row["what"] = f"every device opens at t = {t_early:.2f} s"
            row["set_t_s"] = t_early
        if progress:
            progress(k / max(1, len(modes)), f"failure mode: {row['title']}")
        try:
            fl, built, sec = run_6dof(design, ml_values, aero_values, env_values, inputs, var, guard)
            r6 = impact_6dof(fl, built)
            deps = deployments_6dof(fl, built)
            r6["deployments"] = [{k2: d[k2] for k2 in ("id", "name", "trigger_t_s", "inflated_t_s", "altitude_agl_m", "speed_m_s")} for d in deps]
            r6["run_s"] = sec
            r6["sampling_rate_hz"] = built.info["sampling_rate_hz"]
            if mid == "early_deployment" and deps:
                r6["deploy_t_s"] = min(d["trigger_t_s"] for d in deps)
                r6["set_t_s"] = t_early
            r6["max_deploy_speed_m_s"] = max((d["speed_m_s"] for d in deps), default=None)
            row["6dof"] = r6
        except plugins.PluginError:                                           # T25: a plugin that fails stops the flight, here too
            raise
        except Exception as exc:  # noqa: BLE001 - one failed mode is reported, the others still run
            row["6dof"] = {"error": f"{type(exc).__name__}: {exc}"}
        try:
            r3 = run_3dof(design, ml_values, aero_values, env_values, inputs, var, keep=False)
            row["3dof"] = {k2: r3[k2] for k2 in ("impact_m", "distance_m", "bearing_deg", "impact_speed_m_s", "vertical_m_s", "landing_t_s",
                                                 "apogee_agl_m", "notes")}
        except plugins.PluginError as exc:                                    # T25: the 3-DOF footprint does not fly plugins
            row["3dof"] = {"error": exc.message}
        except Exception as exc:  # noqa: BLE001
            row["3dof"] = {"error": f"{type(exc).__name__}: {exc}"}
        out.append(row)
    return {"modes": out, "motor_fail_t_s": t_fail, "early_deploy_t_s": t_early,
            "note": "impact points with no dispersion; Monte Carlo ellipses arrive in T16 (MC-03)"}


# ----------------------------------------------------------------------------- one flight read (T15; reused by T16)

def summary_6dof(fl, built, only: tuple[str, ...] | None = None):
    """FLT-09 / FLT-10 from one RocketPy flight: (series, summary, events, deployments, impact). The Flight page reads every
    variable (only=None); a Monte Carlo run reads series.SUMMARY_VARS, which gives the same summary bit for bit (T16)."""
    elev = float(built.environment.elevation)
    deps = deployments_6dof(fl, built)
    imp = impact_6dof(fl, built)
    keep = [0.0, float(fl.out_of_rail_time), float(built.motor.burn_out_time), imp["apogee_t_s"], imp["landing_t_s"]]
    keep += [d["trigger_t_s"] for d in deps] + [d["inflated_t_s"] for d in deps]
    ser = fl.series(keep, only) if built.info.get("staged") else S.from_rocketpy(fl, built, keep, only)
    sm, events = summarise(ser, deps, built.info, fl, imp, elev)
    if built.info.get("staged") and only is None:                            # T23: every ignition, burnout and separation
        from .staging import events_with_stages
        events = events_with_stages(events, fl.report(), fl.t_final, ser)
    return ser, sm, events, deps, imp


def summary_3dof(r3: dict, design, ml_values, inp, elev: float):
    """FLT-09 from our 3-DOF flight (the fast engine): (series, summary, events, deployments, impact, info)."""
    from . import project_adapter as pa
    if "_info" in r3:                                                        # T23: a staged flight carries its own
        info = r3["_info"]
    else:
        link, mp, warns = pa.link_and_mass(design, ml_values, inp.configuration)
        info = {"launch_mass_kg": float(mp["launch"]["mass_kg"]), "burnout_mass_kg": float(mp["burnout"]["mass_kg"]),
                "motor": {"burn_time_s": float(link["thrust"][-1][0])}, "configuration": link.get("configuration") or {},
                "designations": link.get("designations") or [], "warnings": warns}
    ser = S.from_3dof(r3["_asc"], r3["_desc"], elev, r3["_mass_desc"])
    deps = []
    for d in r3["deployments"]:
        deps.append({"id": d["id"], "name": d.get("name") or d["id"], "trigger_t_s": d["t_s"], "inflated_t_s": d["t_s"],
                     "altitude_agl_m": d["altitude_agl_m"], "trigger_altitude_agl_m": d["altitude_agl_m"], "speed_m_s": d["speed_m_s"]})
    for i, d in enumerate(deps):
        d["role"] = "main" if i == len(deps) - 1 else ("drogue" if i == 0 else "intermediate")
    imp = {k: r3[k] for k in ("impact_m", "distance_m", "bearing_deg", "impact_speed_m_s", "vertical_m_s", "landing_t_s", "apogee_agl_m",
                              "apogee_t_s", "rail_exit_speed_m_s")}
    sm, events = summarise(ser, deps, info, None, imp, elev)
    if "_burns" in r3:                                                       # T23
        from .staging import events_with_stages
        events = events_with_stages(events, {"burns": r3["_burns"], "separations": r3["_separations"]}, float(imp["landing_t_s"]), ser)
    sm["max_speed_m_s"], sm["max_mach"] = r3["max_speed_m_s"], r3["max_mach"]
    return ser, sm, events, deps, imp, info


# ----------------------------------------------------------------------------- compute

def compute(design: dict, ml_values: dict | None, aero_values: dict, env_values: dict | None, recovery_values: dict | None, inputs: Any,
            ctx: Any = None) -> dict:
    """FLT-01..FLT-18: the Flight page's values."""
    from ..core.modules import ModuleError
    from . import environment as envm
    from .project_adapter import AdapterError
    from .rocketpy_adapter import NetworkGuard
    inp = inputs if isinstance(inputs, FlightInputs) else FlightInputs.model_validate(inputs or {})
    if inp.motor.source != "motor_library":
        raise ModuleError("MOTOR_SOURCE", f"motor source {inp.motor.source!r} is flown through a motor configuration",
                          "the flight takes its motors from the motor configurations (the project's solid motor, a library motor or a file)",
                          "in the Motor Library, Use in flight (or choose the motor in the Rocket Designer)", "motor.source")
    env = env_values or envm.resolve({})
    elev = float(env["site"]["elevation_m"])

    def prog(f, msg):
        if ctx is not None and hasattr(ctx, "progress"):
            ctx.progress(min(0.99, max(0.0, f)), msg)

    t_start = time.perf_counter()
    guard = NetworkGuard()
    if inp.plugins:                                                          # T25 (FLT-16): in the plugins' own process, or not at all
        if inp.engine == "3dof":
            run_3dof(design, ml_values, aero_values, env, inp)               # refuses, with the reason
        with plugins.flying(inp.plugins) as host:
            return _compute(design, ml_values, aero_values, host.wind(env), recovery_values, inp, prog, guard, t_start, host)
    return _compute(design, ml_values, aero_values, env, recovery_values, inp, prog, guard, t_start, None)


def _compute(design, ml_values, aero_values, env, recovery_values, inp, prog, guard, t_start, host) -> dict:
    """The flight itself; `host`: the plugins that fly along (T25), or None."""
    from ..core.modules import ModuleError
    from .project_adapter import AdapterError
    elev = float(env["site"]["elevation_m"])
    if host is not None and host.with_hook("air_brakes") and not inp.air_brakes.enabled:
        raise plugins.PluginError("PLUGIN_NO_BRAKES", f"plugin {host.with_hook('air_brakes')[0].name} moves the air brakes, and this rocket has none",
                                  "the plugin gives the wanted deployment; the brakes' drag and speed are the flight's", "switch the air brakes on, or take the plugin out of the flight",
                                  "air_brakes")
    try:
        if inp.engine == "3dof":
            prog(0.1, "flying the 3-DOF")
            r3 = run_3dof(design, ml_values, aero_values, env, inp)
            ser, sm, events, deps, imp, info = summary_3dof(r3, design, ml_values, inp, elev)
            fl = built = None
            warnings = list(r3["notes"])
            method, badge, rp_ver = METHOD_3DOF, "ESTIMATE", None
            adapter = {"engine": "3dof"}
            if ((aero_values or {}).get("flight_curves") or {}).get("cd") or inp.drag_calibration:   # AER-04 (T22), FLT-23: name it as the 6-DOF does
                from .project_adapter import _drag_tables
                adapter["drag_source"] = _drag_tables(aero_values, inp)[2]
        else:
            prog(0.05, "building the RocketPy flight")
            with guard:
                fl, built, sec = run_6dof(design, ml_values, aero_values, env, inp, None, guard)
                prog(0.35, "reading the flight")
                ser, sm, events, deps, imp = summary_6dof(fl, built)
                warnings = list(built.info["warnings"]) + not_landed(imp)
                fm = None
                if inp.failure.enabled:
                    fm = failure_modes(design, ml_values, aero_values, env, inp, deps,
                                       float(built.info.get("first_burnout_s", built.motor.burn_out_time)), guard,
                                       lambda f, m: prog(0.45 + 0.5 * f, m))
            info = built.info
            method = METHOD_6DOF
            # PLAN 8.13 / 8.6 as the aerodynamics badge: VERIFIED subsonic (max Mach < 0.8, where R1 validates the wrapper),
            # ESTIMATE transonic and supersonic (the drag and lift there have no validation case) (ADR-015 decision 10)
            from ..aero.barrowman import badge as _aero_badge
            badge = _aero_badge(float(sm.get("max_mach") or 0.0))
            rp_ver = _rocketpy_version()
            adapter = {"engine": "6dof", "drag_source": info["drag"]["source"], "ref_area_m2": info["drag"]["ref_area_m2"],
                       "surfaces": info["surfaces"], "motor": info["motor"], "rail_buttons": info["rail_buttons"], "devices": info["devices"],
                       "sampling_rate_hz": info["sampling_rate_hz"], "noise": info["noise"], "structure": info["structure"],
                       "static_margin_t0_cal": sm.get("static_margin_t0_cal"), "run_s": sec}
            if host is not None:                                              # T25: no validation case covers a flight a plugin changed
                badge = "ESTIMATE"
                host.results(sm, events, ser)
    except AdapterError as exc:
        d = exc.as_dict()
        raise ModuleError(d["code"], d["message"], d["why"], d["fix"], d["field"]) from None
    except RuntimeError as exc:
        raise ModuleError("FLIGHT_FAILED", str(exc), "the flight could not be flown", "check the motor's thrust against the lift-off mass",
                          "motor_library") from None
    if inp.drag_calibration:                                                 # T23a (FLT-23)
        c = inp.drag_calibration
        warnings.append(f"Flown with a drag correction: the predicted drag x {c.factor:.3f}, from the flight of {c.date or c.name or 'record'} in the logbook.")
    if inp.engine == "3dof":
        fm = None
        if inp.failure.enabled:
            from .project_adapter import Variant  # noqa: F401
            fm = {"modes": [], "note": "failure modes are flown with the 6-DOF engine (their 3-DOF footprints beside them)"}
    meas = measures_of(sm, info, recovery_values)
    margin_ours = ((aero_values or {}).get("margin_cal") or {}).get("launch_alpha0")
    out = {
        "engine": inp.engine, "badge": badge, "method": method, "rocketpy_version": rp_ver,
        "configuration": {"id": (info.get("configuration") or {}).get("id"), "name": (info.get("configuration") or {}).get("name"),
                          "class": (info.get("configuration") or {}).get("class"), "designations": info.get("designations") or []},
        "summary": sm, "events": events, "deployments": deps,
        "series": S.pack(ser), "catalogue": S.catalogue(sorted(ser)), "categories": S.CATEGORIES, "presets": S.PRESETS,
        "landing": {"x_m": imp["impact_m"][0], "y_m": imp["impact_m"][1], "distance_m": imp["distance_m"], "bearing_deg": imp["bearing_deg"],
                    "impact_speed_m_s": imp["impact_speed_m_s"], "vertical_m_s": imp["vertical_m_s"], "t_s": imp["landing_t_s"]},
        "apogee_m": imp.get("apogee_m"), "measures": meas, "failure": fm, "adapter": adapter,
        "margin_ours_cal": margin_ours, "environment": {"elevation_m": elev, "rail": env["rail"], "site": env["site"],
                                                       "wind_levels": env["wind"]["levels"], "atmosphere": env["atmosphere"].get("model")},
        **_t23_blocks(fl, r3 if inp.engine == "3dof" else None, built, sm, inp, warnings),
        "warnings": warnings, "network": {"attempts": guard.attempts, "examples": guard.examples}, "run_s": time.perf_counter() - t_start,
        # T16: the inputs this flight was flown with (every field, defaults included), so the Monte Carlo flies the same flight
        "flown_inputs": _full_inputs(inp),
    }
    if host is not None:                                                      # T25 (FLT-16): the mark lives in the result itself
        out["plugins"] = host.report()
        warnings += host.warnings + [r["mark"] for r in out["plugins"]]
    prog(1.0, "flown")
    return _finite(out)


def _t23_blocks(fl: Any, r3: dict | None, built: Any, sm: dict, inp: FlightInputs, warnings: list) -> dict:
    """T23: the stages and the air brakes of a flight that has them (an ordinary flight's result keeps its shape)."""
    out: dict = {}
    if fl is not None and built.info.get("staged"):
        out["staging"] = fl.report()
    elif r3 is not None and "_parts" in r3:
        out["staging"] = {"parts": r3["_parts"], "legs": r3["_legs"], "burns": r3["_burns"], "separations": r3["_separations"],
                          "method": "a point mass in a gravity turn; dropped parts as with the 6-DOF"}
    if built is not None and built.air_brakes is not None:
        from .airbrakes import report
        out["air_brakes"] = report(built.air_brakes, float(sm.get("apogee_t_s") or 0.0))
        if out["air_brakes"]["warning"]:
            warnings.append(out["air_brakes"]["warning"])
    elif r3 is not None and inp.air_brakes.enabled:
        warnings.append("air brakes are flown by the 6-DOF engine only: this flight keeps them closed")
    return out


def _full_inputs(model: Any) -> dict:
    """Every field of an AsGiven model with its default (its own dump writes only the given fields)."""
    out = {}
    for k in type(model).model_fields:
        if isinstance(model, FlightInputs) and k in NEW_IN_T23 and k not in model.model_fields_set:
            continue
        v = getattr(model, k)
        if k == "plugins" and isinstance(model, FlightInputs):                # T25: no key for a flight without any, given or not
            if v:
                out[k] = [_full_inputs(r) for r in v]
            continue
        out[k] = _full_inputs(v) if isinstance(v, BaseModel) else copy.deepcopy(v)
    return out


def solve(inputs: Any, upstream: dict, settings: dict, ctx: Any):
    """FLT-01..FLT-18 through the pipeline: design, motor configurations, aero, environment and recovery from their results."""
    from ..core.modules import ModuleError, SolverOutput
    from . import environment as envm
    dv = upstream.get("design") or {}
    design = dv.get("design")
    if not isinstance(design, dict):
        raise ModuleError("NO_DESIGN_RESULT", "the design result carries no rocket", fix="solve the design again", field="design")
    aero = upstream.get("aero")
    if not isinstance(aero, dict) or "drag" not in aero:
        raise ModuleError("NO_AERO_RESULT", "the aerodynamics result is missing", fix="solve the aerodynamics", field="aero")
    env = upstream.get("environment") or envm.resolve({})
    inp = inputs if isinstance(inputs, FlightInputs) else FlightInputs.model_validate(inputs or {})
    v = compute(design, upstream.get("motor_library"), aero, env, upstream.get("recovery"), inp, ctx)
    return SolverOutput(values=v, warnings=list(v.get("warnings") or []))


def engines() -> dict[str, str]:
    try:
        return {"rocketpy": _rocketpy_version()}
    except Exception:  # noqa: BLE001
        return {}


def hash_view(inputs: dict) -> dict:
    """T23: the flight's inputs as the stale hash sees them: without the sensors of the data export (FLT-21), which fly along and change
    nothing. Inputs without them come back unchanged, so every stored hash stays valid. T25: an empty list of plugins is no plugins."""
    if not isinstance(inputs, dict) or ("avionics" not in inputs and inputs.get("plugins", 1) != []):
        return inputs
    return {k: v for k, v in inputs.items() if k != "avionics" and not (k == "plugins" and v == [])}


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, FlightInputs, engines, task="T15", hash_view=hash_view)
