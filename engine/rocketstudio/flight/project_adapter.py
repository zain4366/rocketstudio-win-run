"""FLT-01, FLT-02, FLT-03, FLT-04, FLT-06 (T15): our project to RocketPy 1.14.0 (pinned, ADR-006) objects.

`build(design, ml_values, aero_values, env_values, inputs, variant)` turns the solved upstream modules of a project into a
RocketPy Environment, GenericMotor and Rocket plus the Flight arguments, and keeps beside them every number it gave RocketPy
(`Built.info`) so that the adapter can be checked against our own model (verify_T15 A1). The conventions are ADR-006's (PLAN 9):
rocket axis "nose_to_tail" with the origin at the nose tip, so our x passes unchanged; motor "nozzle_to_combustion_chamber"
with its origin at the nozzle exit; RocketPy's East-North-Up frame with z above sea level; wind from our table as u and v.

What comes from where (ADR-015):
  mass, CG, inertia   rocketstudio.design.massprops: the structure (rocket without motors) is RocketPy's rocket "without motor"
                      (mass, CG, I11 = I22 pitch and yaw, I33 roll about that CG); the motors of the configuration's first
                      stage are one GenericMotor on the axis whose nozzle is at the mount's aft end + overhang, with the motor's
                      own mass model of massprops (a solid cylinder of the motor's diameter and length, CG at half its length,
                      loaded and empty), so RocketPy's mass, CG and inertia at t = 0 equal ours
  thrust              the configuration's launch thrust curve (rocketstudio.design.mounts.link: clusters summed), linear
                      interpolation; the propellant burns in proportion to the impulse delivered (RocketPy's GenericMotor
                      and our 3-DOF agree on this)
  drag                our power-off and power-on Cd(Mach) tables of the aero result (T12, Mach 0.05 to 2, held below and
                      above), or the flight inputs' own table or constant (inputs.drag); reference area = the aero result's
  surfaces            nose cones, transitions (RocketPy tails, also shoulders) and fin sets (trapezoidal, elliptical, free
                      form) at their placed positions, with their cant; RocketPy's own Barrowman computes CP from them (an
                      independent check of ours, verify_T15 M1); tube fins, pods and boosters are left out and said so
  rail                the rail buttons (or a launch lug's two ends) furthest apart are the upper and lower buttons
  recovery            every parachute and streamer of the configuration with the recovery module's drag area and trigger:
                      apogee is RocketPy's own trigger (lag = the device's delay); altitude (a barometric altimeter on the
                      noisy pressure, inverted exactly), the timer after launch, the motor's ejection charge (burnout + delay)
                      and the accelerometer altimeter are trigger functions (the timers read the simulation time, see
                      `_sim_time`); sensor noise and sampling rate from inputs.sensors
  environment         site, date, gravity, ISA (RocketPy's standard atmosphere, equal to US 1976 below 32 km) or the
                      custom table sampled every 5 m from our profile, and the wind table as u(z) and v(z)

Variants (FLT-17 failure modes, `Variant`): devices left out, a device's trigger replaced, the thrust cut at a time with the
unburnt propellant kept as dead mass, or every device deployed at one time. T16 (MC-01) adds the Monte Carlo dispersions a
variant can carry: thrust scale (the curve times k: impulse times k, the same propellant), burn-time scale (time stretched by
b, thrust divided by b: the same impulse), drag scale (both Cd tables), the structure's mass and CG moved (its inertia about
its own CG kept), every fin set's cant moved, and each device's drag area scaled and its delay moved. Each is applied only when
it differs from its neutral value, so a flight without them is the T15 flight bit for bit.
"""

from __future__ import annotations

import copy
import math
import sys
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .. import plugins
from .rocketpy_adapter import seed_noise

G_ALTIMETER = 9.80665              # the g an accelerometer altimeter subtracts (PLAN 8.1 g0)
CALM_WIND_M_S = 0.1                # below this everywhere, with the rail above CALM_INCLINATION_DEG, the 6-DOF flies the rail at
CALM_INCLINATION_DEG = 89.5        # CALM_INCLINATION_DEG (ADR-015 decision 9; measured: 0.4 s instead of > 3 min, apogee 0.01 %)
NOSE_KINDS = {"conical": "conical", "ellipsoid": "elliptical", "power": "powerseries"}


class AdapterError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


@dataclass
class Variant:
    """FLT-17: a change to the nominal flight. `devices`: None keeps all, else the ids flown; `retrigger`: {id: event};
    `motor_fail_t_s`: thrust stops at that time; `deploy_all_at_s`: every device deploys at that time (timer).
    T16 (MC-01) dispersions, neutral by default: `thrust_scale` k (thrust x k), `burn_time_scale` b (time x b, thrust / b),
    `drag_scale` (Cd tables x s), `structure_mass_add_kg` and `structure_cg_add_m` (the rocket without motors), `fin_cant_add_deg`
    (every fin set), `device_cda_scale` {id: factor} and `device_delay_add_s` {id: s} (each recovery device)."""
    devices: list[str] | None = None
    retrigger: dict[str, str] = field(default_factory=dict)
    motor_fail_t_s: float | None = None
    deploy_all_at_s: float | None = None
    thrust_scale: float = 1.0
    burn_time_scale: float = 1.0
    drag_scale: float = 1.0
    structure_mass_add_kg: float = 0.0
    structure_cg_add_m: float = 0.0
    fin_cant_add_deg: float = 0.0
    device_cda_scale: dict[str, float] = field(default_factory=dict)
    device_delay_add_s: dict[str, float] = field(default_factory=dict)


def dispersed_thrust(thrust: list, var: Variant) -> list:
    """T16: the thrust curve with the variant's thrust and burn-time scales (unchanged when both are 1)."""
    k, b = float(var.thrust_scale), float(var.burn_time_scale)
    if k == 1.0 and b == 1.0:
        return thrust
    return [(float(t) * b, float(f) * k / b) for t, f in thrust]


def dispersed_drag(tab: list, var: Variant) -> list:
    """T16: a Cd(Mach) table times the variant's drag scale (unchanged when it is 1)."""
    s = float(var.drag_scale)
    if s == 1.0:
        return tab
    return [(m, c * s) for m, c in tab]


def dispersed_mass(mass_kg: float, cg_m: float, var: Variant, struct_mass_kg: float, struct_cg_m: float) -> tuple[float, float]:
    """T16: a mass and CG that include the structure, after the structure's mass grows by dm and its CG moves by dx:
    M' = M + dm, x' = (M x - ms xs + (ms + dm)(xs + dx)) / M'. Unchanged when dm and dx are 0."""
    dm, dx = float(var.structure_mass_add_kg), float(var.structure_cg_add_m)
    if dm == 0.0 and dx == 0.0:
        return mass_kg, cg_m
    m2 = mass_kg + dm
    return m2, (mass_kg * cg_m - struct_mass_kg * struct_cg_m + (struct_mass_kg + dm) * (struct_cg_m + dx)) / m2


def dispersed_device(d: dict, var: Variant) -> dict:
    """T16: a recovery device with its drag area scaled and its delay moved (never below 0). A copy; unchanged when neutral."""
    k = float(var.device_cda_scale.get(d["id"], 1.0))
    dd = float(var.device_delay_add_s.get(d["id"], 0.0))
    if k == 1.0 and dd == 0.0:
        return d
    out = dict(d)
    if k != 1.0:
        out["cda_m2"] = float(d["cda_m2"]) * k
        if d.get("cd"):
            out["cd"] = float(d["cd"]) * k
    if dd != 0.0:
        out["delay_s"] = max(0.0, float(d.get("delay_s") or 0.0) + dd)
    return out


@dataclass
class Built:
    environment: Any
    motor: Any
    rocket: Any
    flight_kwargs: dict
    info: dict
    devices: list[dict]
    triggers: dict
    air_brakes: Any = None               # T23: the control law's record (rocketstudio.flight.airbrakes.Controller)


# ----------------------------------------------------------------------------- simulation clock

def _sim_time() -> float:
    """The time at which RocketPy evaluates a parachute trigger. RocketPy's trigger functions receive pressure, height,
    the state and (optionally) sensors and the state derivative, but not the time; the time is the local `t` of
    Flight._evaluate_parachute_trigger, the frame that calls the trigger's wrapper. Read from there (pinned version; checked
    by tests/unit/test_flight_triggers.py and verify_T15 E1)."""
    f = sys._getframe(1)
    for _ in range(8):
        if f is None:
            break
        if f.f_code.co_name == "_evaluate_parachute_trigger" and "t" in f.f_locals:
            return float(f.f_locals["t"])
        f = f.f_back
    raise RuntimeError("parachute trigger called outside RocketPy's trigger evaluation (a RocketPy version other than the pinned one?)")


def body_axis(q) -> tuple[float, float, float]:
    """The rocket's axis (tail to nose) in the inertial frame from RocketPy's attitude quaternion (e0, e1, e2, e3): the third
    column of the body-to-inertial rotation (RocketPy Matrix.transformation)."""
    e0, e1, e2, e3 = (float(x) for x in q)
    return 2.0 * (e1 * e3 + e0 * e2), 2.0 * (e2 * e3 - e0 * e1), 1.0 - 2.0 * (e1 * e1 + e2 * e2)


def timer_trigger(t_fire: float, log: list):
    """FLT-06: deploy when the simulation time reaches t_fire (timer after launch, motor ejection, early deployment)."""
    def trig(p, h, y):
        t = _sim_time()
        if t >= t_fire - 1e-12:
            log.append(t)
            return True
        return False
    return trig


def accelerometer_trigger(t_after: float, log: list, est: list):
    """FLT-06 / STR-04 (as T14 ADR-014 decision 4): an altimeter that integrates its single-axis accelerometer as if the flight
    were vertical, v_est = integral (a . e + g e_z - g) dt (specific force along the axis minus g), and deploys when v_est reaches
    zero after burnout (`t_after`). Written in the identical form v_est = v . e - integral v . de + g integral (e_z - 1) dt
    (integration by parts of a . e), whose integrands are smooth: sampling the trigger at 100 Hz then adds no error at the
    thrust steps, as an altimeter integrating at its own high rate would not. `est` keeps (t, v_est) for the results."""
    state = {"t": None, "v": None, "e": None, "i1": 0.0, "i2": 0.0, "ez": None}

    def trig(p, h, y):
        t = _sim_time()
        e = body_axis(y[6:10])
        v = (float(y[3]), float(y[4]), float(y[5]))
        if state["t"] is not None and t > state["t"]:
            vm = [0.5 * (a + b) for a, b in zip(v, state["v"])]
            de = [a - b for a, b in zip(e, state["e"])]
            state["i1"] += vm[0] * de[0] + vm[1] * de[1] + vm[2] * de[2]
            state["i2"] += 0.5 * ((e[2] - 1.0) + (state["ez"] - 1.0)) * (t - state["t"])
        if state["t"] is None or t > state["t"]:
            state["t"], state["v"], state["e"], state["ez"] = t, v, e, e[2]
        v_est = (v[0] * e[0] + v[1] * e[1] + v[2] * e[2]) - state["i1"] + G_ALTIMETER * state["i2"]
        est.append((t, v_est))
        if t > t_after and v_est <= 0.0:
            log.append(t)
            return True
        return False
    return trig


def altitude_trigger(alt_agl: float, elevation: float, inverse, log: list):
    """FLT-06: a barometric altimeter: the (noisy) pressure RocketPy gives the trigger is turned into altitude with the exact
    inverse of the flight's own pressure profile (`inverse`: pressure -> altitude ASL, a 1 m table), and the device deploys when
    descending through `alt_agl`. With no noise this is the geometric altitude; with noise, the noise's altitude error."""
    def trig(p, h, y):
        if float(y[5]) >= 0.0:
            return False
        z = inverse(float(p))
        if z - elevation < alt_agl:
            log.append(_sim_time())
            return True
        return False
    return trig


def pressure_inverse(env, elevation: float, top_agl: float = 40000.0, dz: float = 1.0):
    """pressure -> altitude ASL from RocketPy's own pressure profile, tabulated every dz (linear between: error < 1e-4 m)."""
    zs = np.arange(elevation - 200.0, elevation + top_agl + dz, dz)
    ps = np.asarray(env.pressure.get_value(zs.tolist()), dtype=float)
    order = np.argsort(ps)
    pp, zz = ps[order], zs[order]

    def inv(p: float) -> float:
        return float(np.interp(p, pp, zz))
    return inv


# ----------------------------------------------------------------------------- pieces

def placements(design: dict) -> dict:
    from ..design.massprops import place, resolve_auto
    from ..design.model import clone
    r = clone(design["rocket"])
    resolve_auto(r)
    return place(r), r


def _nose_kind(c: dict, warns: list) -> tuple[str, float | None]:
    shape, k = c.get("shape", "ogive"), float(c.get("shape_param") or 0.0)
    if shape == "ogive":
        if abs(k - 1.0) > 1e-9:
            warns.append(f"{c.get('name') or 'nose cone'}: secant ogive (shape parameter {k:g}) flown as RocketPy's ogive")
            return "ogive", None
        return "tangent", None
    if shape == "haack":
        if abs(k) < 1e-9:
            return "von karman", None
        if abs(k - 1.0 / 3.0) < 1e-6:
            return "lvhaack", None
        warns.append(f"{c.get('name') or 'nose cone'}: Haack series C = {k:g} flown as the nearest of von Karman and LV-Haack")
        return ("von karman" if k < 1.0 / 6.0 else "lvhaack"), None
    if shape == "parabolic":
        if abs(k - 1.0) > 1e-9:
            warns.append(f"{c.get('name') or 'nose cone'}: parabolic series K = {k:g} flown as RocketPy's parabolic (K = 1)")
        return "parabolic", None
    if shape == "power":
        return "powerseries", (k if k > 0 else 0.5)
    return NOSE_KINDS.get(shape, "conical"), None


def _drag_tables(aero_values: dict, inputs: Any) -> tuple[list, list, str]:
    """(power off, power on, where they come from): what every flight uses, 6-DOF, 3-DOF, staged, Monte Carlo and loads."""
    off, on, src = _drag_source(aero_values, inputs)
    c = getattr(inputs, "drag_calibration", None)                      # FLT-23 (T23a): the applied correction, on whichever table is in use
    if c is None:
        return off, on, src
    k = float(c.factor)
    return [(m, x * k) for m, x in off], [(m, x * k) for m, x in on], f"{src} x {k:.3f}, corrected from the flight of {c.date or c.name or 'record'}"


def _drag_source(aero_values: dict, inputs: Any) -> tuple[list, list, str]:
    d = getattr(inputs, "drag", None)
    src = getattr(d, "source", "aero") if d is not None else "aero"
    if src == "constant":
        cd = float(d.cd)
        return [(0.0, cd), (10.0, cd)], [(0.0, cd), (10.0, cd)], "constant Cd (flight inputs)"
    if src == "table":
        off = [(float(m), float(c)) for m, c in d.power_off]
        on = [(float(m), float(c)) for m, c in (d.power_on or d.power_off)]
        return off, on, "drag table (flight inputs)"
    imp = (aero_values.get("flight_curves") or {}).get("cd")          # AER-04 (T22): the source chosen on the Aerodynamics page
    if imp:
        off, on = ([(float(m), float(c)) for m, c in zip(imp["mach"], imp[k])] for k in ("power_off", "power_on"))
        return off, on, f"drag build-up with the body's pressure drag from the {imp['name']} (Aerodynamics)" if imp.get("source") == "cfd" else f"imported table {imp['name']} (Aerodynamics)"
    dr = aero_values["drag"]
    off = list(zip((float(x) for x in dr["power_off"]["mach"]), (float(x) for x in dr["power_off"]["cd"])))
    on = list(zip((float(x) for x in dr["power_on"]["mach"]), (float(x) for x in dr["power_on"]["cd"])))
    return off, on, "aerodynamics (T12 drag build-up)"


def _with_zero(tab: list) -> list:
    """RocketPy's drag Function holds the end values outside the table; add Mach 0 at the first Cd so the table starts at 0."""
    tab = sorted(tab)
    return ([(0.0, tab[0][1])] if tab[0][0] > 0.0 else []) + tab


def wind_points(env_values: dict) -> tuple[list, list, list]:
    """Our wind table as RocketPy's wind_u and wind_v (ASL height, East and North air velocity), and the ASL heights."""
    from .atmosphere import wind_uv
    elev = float(env_values["site"]["elevation_m"])
    lv = sorted(env_values["wind"]["levels"], key=lambda d: d["height_agl_m"])
    if not lv:
        return [(elev, 0.0), (elev + 1.0, 0.0)], [(elev, 0.0), (elev + 1.0, 0.0)], [elev]
    zs = [elev + float(x["height_agl_m"]) for x in lv]
    uv = [wind_uv(float(x["speed_m_s"]), float(x["from_deg"])) for x in lv]
    u = [(z, a) for z, (a, _) in zip(zs, uv)]
    v = [(z, b) for z, (_, b) in zip(zs, uv)]
    if len(u) == 1:                                    # a Function needs two points; constant either way
        u.append((zs[0] + 1.0, u[0][1]))
        v.append((zs[0] + 1.0, v[0][1]))
    return u, v, zs


def build_environment(env_values: dict, max_height_m: float | None = None):
    """FLT-02 / FLT-03: RocketPy Environment from resolved environment values (rocketstudio.flight.environment.resolve)."""
    from rocketpy import Environment
    from . import environment as envm
    site = env_values["site"]
    kw = dict(latitude=float(site.get("latitude_deg") or 0.0), longitude=float(site.get("longitude_deg") or 0.0),
              elevation=float(site["elevation_m"]))
    if site.get("date_utc"):
        d = site["date_utc"]
        kw["date"] = (int(d[0:4]), int(d[5:7]), int(d[8:10]), int(d[11:13]))
        kw["timezone"] = "UTC"
    if site.get("gravity_m_s2") is not None:
        kw["gravity"] = float(site["gravity_m_s2"])
    if max_height_m:
        kw["max_expected_height"] = float(max_height_m)
    env = Environment(**kw)
    u, v, _ = wind_points(env_values)
    a = env_values.get("atmosphere") or {}
    if a.get("model") == "custom":
        prof = envm.CustomAtmosphere(a["rows"])
        elev = float(site["elevation_m"])
        top = max(float(a["rows"][-1]["altitude_asl_m"]), elev + (max_height_m or 30000.0) + 2000.0)
        bot = min(float(a["rows"][0]["altitude_asl_m"]), elev - 100.0)
        zs = np.unique(np.concatenate([np.arange(bot, top + 5.0, 5.0), [r["altitude_asl_m"] for r in a["rows"]]]))
        th = [prof.at(float(z)) for z in zs]
        env.set_atmospheric_model(type="custom_atmosphere", pressure=[(float(z), float(t[1])) for z, t in zip(zs, th)],
                                  temperature=[(float(z), float(t[0])) for z, t in zip(zs, th)], wind_u=u, wind_v=v)
    else:
        env.set_atmospheric_model(type="custom_atmosphere", pressure=None, temperature=None, wind_u=u, wind_v=v)
    if max_height_m:
        env.max_expected_height = float(max_height_m)
    return env


def _rail_buttons(places: dict) -> tuple[float, float, float] | None:
    xs, ang = [], 45.0
    for pl in places.values():
        c = pl.comp
        if c["type"] == "rail_button":
            for (x, _, _, _) in pl.instances:
                xs.append(float(x) + 0.5 * float(c.get("outer_diameter_m") or 0.0))
                ang = math.degrees(float(c.get("angle_offset_rad") or 0.0)) % 360.0 or 45.0
    if len(xs) < 2:                                       # AER-13 (T22): rail guides ride the rail as buttons do
        for pl in places.values():
            c = pl.comp
            if c["type"] == "add_on" and c.get("addon_kind") == "rail_guide":
                for (x, _, _, _) in pl.instances:
                    xs.append(float(x) + 0.5 * float(c.get("length_m") or 0.0))
                    ang = math.degrees(float(c.get("angle_offset_rad") or 0.0)) % 360.0 or 45.0
    if len(xs) >= 2:
        return min(xs), max(xs), ang
    for pl in places.values():
        c = pl.comp
        if c["type"] == "launch_lug" and pl.instances:
            x0 = float(pl.instances[0][0])
            return x0, x0 + float(c.get("length_m") or 0.0), 45.0
    return None


def _fin_radius(pl, places) -> float:
    from ..design.massprops import outer_radius_at
    par = pl.parent
    if par is None:
        return 0.0
    ppl = places.get(par["id"])
    xl = float(pl.instances[0][0]) - float(ppl.instances[0][0]) if ppl and ppl.instances else 0.0
    try:
        return float(outer_radius_at(par, max(0.0, xl)))
    except Exception:  # noqa: BLE001 - a parent without a profile: its outer radius
        return float(par.get("outer_radius_m") or par.get("aft_radius_m") or 0.0)


def _outboard_ids(rocket: dict) -> dict:
    """T23 (DES-01): {component id: id of the pod set or booster it sits on}."""
    out: dict = {}

    def go(c, host):
        if host:
            out[c["id"]] = host
        for ch in c.get("children") or []:
            go(ch, ch["id"] if ch["type"] in ("pod_set", "booster") else host)
    go(rocket, None)
    return out


def _outboard_surface(rocket, pl, places: dict, var: Variant, warns: list, surfaces: list, nm: str) -> None:
    """T23 (DES-01): a lifting surface on a pod or booster, added once per instance at its own place beside the axis. The body and
    the pod do not change each other's flow (interference is not modelled)."""
    from rocketpy import EllipticalFins, FreeFormFins, NoseCone, Tail, TrapezoidalFins
    c, t = pl.comp, pl.comp["type"]
    if t not in ("nose_cone", "transition", "trapezoid_fins", "elliptical_fins", "freeform_fins"):
        return
    r_ref, n = float(rocket.radius), 1
    if t.endswith("fins"):
        n = int(c.get("fin_count") or 3) * max(1, int(c.get("instance_count") or 1))
        rb = _fin_radius(pl, places)
        cant = math.degrees(float(c.get("cant_rad") or 0.0)) + float(var.fin_cant_add_deg)
        kw = dict(rocket_radius=rb, cant_angle=cant, name=nm)

    def one():
        if t == "nose_cone":
            kind, power = _nose_kind(c, warns)
            more = {"power": power} if power is not None else {}
            return NoseCone(length=float(c["length_m"]), kind=kind, base_radius=float(c["aft_radius_m"]), rocket_radius=r_ref, name=nm, **more)
        if t == "transition":
            return Tail(top_radius=float(c["fore_radius_m"]), bottom_radius=float(c["aft_radius_m"]), length=float(c["length_m"]), rocket_radius=r_ref, name=nm)
        if t == "trapezoid_fins":
            return TrapezoidalFins(n, float(c["root_chord_m"]), float(c["tip_chord_m"]), float(c["span_m"]), sweep_length=float(c["sweep_m"]), **kw)
        if t == "elliptical_fins":
            return EllipticalFins(n, float(c["root_chord_m"]), float(c["span_m"]), **kw)
        return FreeFormFins(n, [(float(a), float(b)) for a, b in c["points"]], **kw)
    if t == "transition" and (abs(float(c["fore_radius_m"]) - float(c["aft_radius_m"])) < 1e-12 or float(c["length_m"]) <= 0):
        return
    spots = pl.instances[::int(c.get("fin_count") or 3)] if t.endswith("fins") else pl.instances
    rocket.add_surfaces([one() for _ in spots], [(float(y), float(z), float(x)) for x, y, z, _ in spots])
    surfaces.append({"type": {"nose_cone": "nose", "transition": "tail"}.get(t, t), "name": nm, "x_m": float(spots[0][0]), "outboard": len(spots),
                     **({"n": n} if t.endswith("fins") else {})})


# ----------------------------------------------------------------------------- build

def link_and_mass(design: dict, ml_values: dict | None, config_id: str | None):
    """The configuration's motors on the rocket (mounts.link) and massprops with them; raises AdapterError without a motor."""
    from ..design import massprops, mounts
    ml = copy.deepcopy(ml_values) if ml_values else None
    warns: list[str] = []
    if ml and config_id:
        if any(c.get("id") == config_id for c in ml.get("configurations") or []):
            ml["active"] = config_id
        else:
            warns.append(f"motor configuration {config_id!r} not found: the active one is flown")
    link = mounts.link(design, ml) if ml else None
    if not link or not link.get("thrust"):
        raise AdapterError("NO_MOTOR", "the rocket has no motor to fly", "a flight needs the thrust and masses of a motor configuration",
                           "choose a motor: select the motor mount in the Rocket Designer, then Choose motor (or Use in flight in the "
                           "Motor Library)", "motor_library")
    warns += link.get("warnings") or []
    mp = massprops.compute(copy.deepcopy(design), link["motors"] or None)
    return link, mp, warns


def motor_centres(mot: dict) -> tuple[float, float]:
    """T32a: (dry, propellant) centres of mass from the motor's front, of a motor whose centres full and empty are known."""
    ml, mb = float(mot["launch_mass_kg"]), float(mot["burnout_mass_kg"])
    cb = float(mot["burnout_cg_m"])
    return cb, (ml * float(mot["launch_cg_m"]) - mb * cb) / (ml - mb) if ml - mb > 1e-12 else cb


def _one_motor(link: dict, mp: dict, places: dict, var: Variant, warns: list):
    """The configuration's motors as one GenericMotor on the axis (a flight without stages), and the numbers `build` reports."""
    from rocketpy import GenericMotor
    # ---------------------------------------------------------------- motor (one GenericMotor for the first stage)
    rows = [r for r in mp.get("motors") or []]
    if not rows:
        raise AdapterError("NO_MOTOR", "the configuration's motors sit in no motor mount of this rocket", "", "link the motor to a mount",
                           "motor_library")
    lit = [x["mount_id"] for x in link.get("linked") or [] if x.get("stage") == 1]
    noz, Ls, Ds, m_l, m_b = [], [], [], 0.0, 0.0
    known, dry_x, prop_x = False, 0.0, 0.0                  # T32a: mass times distance ahead of its own nozzle, of engines whose parts are known
    for r in rows:
        mid = r["mount_id"]
        mot = link["motors"][mid]
        pl = places[mid]
        mm = pl.comp.get("motor_mount") or {}
        cnt = int(r["count"])
        for (x, y, z, _) in pl.instances:
            noz.append(float(x) + float(pl.length) + float(mm.get("overhang_m") or 0.0))
            if abs(y) > 1e-12 or abs(z) > 1e-12:
                warns.append("clustered motors off the axis: RocketPy flies them as one motor on the axis (their thrust and mass; the "
                             "inertia of the offsets is left out)")
        Ls.append(float(mot["length_m"]))
        Ds.append(float(mot.get("diameter_m") or 0.0))
        m_l += cnt * float(mot["launch_mass_kg"])
        m_b += cnt * float(mot["burnout_mass_kg"])
        xd, xp = motor_centres(mot)
        known = known or mot["launch_cg_m"] != Ls[-1] / 2 or mot["burnout_cg_m"] != Ls[-1] / 2
        dry_x += cnt * float(mot["burnout_mass_kg"]) * (Ls[-1] - xd)
        prop_x += cnt * (float(mot["launch_mass_kg"]) - float(mot["burnout_mass_kg"])) * (Ls[-1] - xp)
        if mid not in lit:
            warns.append(f"{pl.comp.get('name') or mid}: this motor is carried as mass only")
    if len(set(round(n, 9) for n in noz)) > 1 or len(set(Ls)) > 1:
        warns.append("motors at different positions are flown as one motor at the aft-most nozzle")
    x_noz, L, D = max(noz), max(Ls), max(Ds)
    r_m = D / 2.0
    m_prop = max(m_l - m_b, 0.0)
    m_dry = m_b
    c_dry = dry_x / m_b if known and m_b > 0 else L / 2.0
    c_prop = prop_x / m_prop if known and m_prop > 1e-9 else L / 2.0
    h_prop = 2.0 * min(c_prop, L - c_prop) if known else L                                  # the cylinder the propellant fills, about its own centre
    thrust = [(float(t), float(f)) for t, f in link["thrust"]]
    if thrust[0][0] > 0.0:
        thrust.insert(0, (0.0, 0.0))
    thrust = dispersed_thrust(thrust, var)                  # T16: thrust and burn-time scales (neutral: unchanged)
    if plugins.active() is not None:                        # T25 (FLT-16)
        thrust = plugins.active().thrust(thrust)
    if var.motor_fail_t_s is not None:
        tf = float(var.motor_fail_t_s)
        ts = np.array([p[0] for p in thrust])
        fs = np.array([p[1] for p in thrust])
        i_tot = float(np.trapezoid(fs, ts)) if hasattr(np, "trapezoid") else float(np.trapz(fs, ts))
        keep = [p for p in thrust if p[0] < tf]
        f_at = float(np.interp(tf, ts, fs))
        cut = keep + [(tf, f_at), (tf + 1e-3, 0.0)]
        cts, cfs = np.array([p[0] for p in cut]), np.array([p[1] for p in cut])
        i_cut = float(np.trapezoid(cfs, cts)) if hasattr(np, "trapezoid") else float(np.trapz(cfs, cts))
        burnt = m_prop * (i_cut / i_tot if i_tot > 0 else 0.0)
        m_dry += m_prop - burnt                       # the unburnt propellant stays in the case
        if known and m_dry > 0:
            c_dry = (m_b * c_dry + (m_prop - burnt) * c_prop) / m_dry
        m_prop = burnt
        thrust = cut
    burn_time = float(thrust[-1][0])
    motor = GenericMotor(thrust_source=thrust, burn_time=burn_time, chamber_radius=r_m, chamber_height=h_prop, chamber_position=c_prop,
                         propellant_initial_mass=max(m_prop, 1e-9), nozzle_radius=r_m, dry_mass=m_dry,
                         dry_inertia=(m_dry * (3 * r_m * r_m + L * L) / 12.0, m_dry * (3 * r_m * r_m + L * L) / 12.0, m_dry * r_m * r_m / 2.0),
                         center_of_dry_mass_position=c_dry, nozzle_position=0, interpolation_method="linear",
                         coordinate_system_orientation="nozzle_to_combustion_chamber")
    return motor, {"nozzle_x_m": x_noz, "length_m": L, "diameter_m": D, "launch_mass_kg": m_l, "burnout_mass_kg": m_b, "propellant_kg": m_prop,
                   "burn_time_s": burn_time, "count": sum(int(r["count"]) for r in rows), "model": "GenericMotor: solid cylinder, CG at " + ("the centre of mass of its parts" if known else "L/2")}


def build(design: dict, ml_values: dict | None, aero_values: dict, env_values: dict, inputs: Any, variant: Variant | None = None,
          recovery_values: dict | None = None, phase: Any = None) -> Built:
    """FLT-01..04, FLT-06: RocketPy objects for the project's rocket, motor configuration, environment and recovery. `phase` (T23,
    FLT-05): one leg of a staged flight (rocketstudio.flight.staging.leg_model): only what is still attached, with its own motors and drag."""
    from rocketpy import Rocket
    from ..recovery.module import devices_of
    var = variant or Variant()
    warns: list[str] = []
    cfg_id = getattr(inputs, "configuration", None)
    if phase is None:
        link, mp, w = link_and_mass(design, ml_values, cfg_id)
        warns += w
    else:
        link, mp, aero_values = phase.link, phase.mp, phase.aero
    cfg = link.get("configuration") or {}
    places, rocket_resolved = placements(design)
    struct = mp["structure"]
    launch, burnout = mp["launch"], mp["burnout"]

    # ---------------------------------------------------------------- motor (one GenericMotor for the first stage)
    motor, motor_info = _one_motor(link, mp, places, var, warns) if phase is None else phase.motor()
    if phase is not None:
        motor_info = phase.motor_info(motor_info)
    x_noz, burn_time = motor_info["nozzle_x_m"], motor_info["burn_time_s"]

    # ---------------------------------------------------------------- rocket
    off, on, drag_src = _drag_tables(aero_values, inputs)
    off, on = _with_zero(off), _with_zero(on)
    off, on = dispersed_drag(off, var), dispersed_drag(on, var)          # T16: drag scale (neutral: unchanged)
    if plugins.active() is not None:                                     # T25 (FLT-16)
        plugins.active().new_flight()
        off, on = plugins.active().drag(off, False), plugins.active().drag(on, True)
    aref = float(aero_values["ref_area_m2"])
    radius = math.sqrt(aref / math.pi)
    ri = struct["rocketpy_inertia"]
    s_mass, s_cg = float(struct["mass_kg"]), float(struct["cg_m"][0])
    if var.structure_mass_add_kg != 0.0 or var.structure_cg_add_m != 0.0:
        # T16: the structure's mass and CG dispersed; its inertia about its own CG is kept (ADR-016)
        s_mass, s_cg = s_mass + float(var.structure_mass_add_kg), s_cg + float(var.structure_cg_add_m)
    rocket = Rocket(radius=radius, mass=s_mass, inertia=(ri["I11"], ri["I22"], ri["I33"]), power_off_drag=off,
                    power_on_drag=on, center_of_mass_without_motor=s_cg, coordinate_system_orientation="nose_to_tail")
    rocket.add_motor(motor, position=x_noz)
    surfaces = []
    outboard = _outboard_ids(rocket_resolved)
    for pl in sorted(places.values(), key=lambda p: (float(p.instances[0][0]) if p.instances else 0.0)):
        c = pl.comp
        t = c["type"]
        if not pl.instances:
            continue
        if phase is not None and c["id"] in phase.off:             # T23: it left with an earlier stage
            continue
        x0 = float(pl.instances[0][0])
        nm = c.get("name") or t
        if c["id"] in outboard:                                    # T23 (DES-01): on a pod or a booster, once per instance, where it is
            _outboard_surface(rocket, pl, places, var, warns, surfaces, nm)
            continue
        if t == "nose_cone":
            if c.get("flipped"):
                warns.append(f"{nm}: a flipped nose cone is flown as a tail")
                rocket.add_tail(top_radius=0.0 + 1e-6, bottom_radius=float(c["aft_radius_m"]), length=float(c["length_m"]), position=x0)
                continue
            kind, power = _nose_kind(c, warns)
            kw = dict(length=float(c["length_m"]), kind=kind, position=x0, base_radius=float(c["aft_radius_m"]), name=nm)
            if power is not None:
                kw["power"] = power
            rocket.add_nose(**kw)
            surfaces.append({"type": "nose", "name": nm, "x_m": x0, "kind": kind})
        elif t == "transition":
            fr, ar = float(c["fore_radius_m"]), float(c["aft_radius_m"])
            if abs(fr - ar) > 1e-12 and float(c["length_m"]) > 0:
                rocket.add_tail(top_radius=fr, bottom_radius=ar, length=float(c["length_m"]), position=x0, name=nm)
                surfaces.append({"type": "tail", "name": nm, "x_m": x0})
        elif t in ("trapezoid_fins", "elliptical_fins", "freeform_fins"):
            n = int(c.get("fin_count") or 3) * max(1, int(c.get("instance_count") or 1))
            if n < 1:
                continue
            rb = _fin_radius(pl, places)
            cant = math.degrees(float(c.get("cant_rad") or 0.0))
            if var.fin_cant_add_deg != 0.0:
                cant += float(var.fin_cant_add_deg)                 # T16: fin cant dispersed (every fin set)
            if n < 3 and t != "freeform_fins":
                warns.append(f"{nm}: {n} fins (RocketPy's fin lift formulas are for 3 or more; flown as given)")
            if t == "trapezoid_fins":
                rocket.add_trapezoidal_fins(n, root_chord=float(c["root_chord_m"]), tip_chord=float(c["tip_chord_m"]), span=float(c["span_m"]),
                                            position=x0, cant_angle=cant, sweep_length=float(c["sweep_m"]), radius=rb, name=nm)
            elif t == "elliptical_fins":
                rocket.add_elliptical_fins(n, root_chord=float(c["root_chord_m"]), span=float(c["span_m"]), position=x0, cant_angle=cant,
                                           radius=rb, name=nm)
            else:
                pts = [(float(a), float(b)) for a, b in c["points"]]
                rocket.add_free_form_fins(n, shape_points=pts, position=x0, cant_angle=cant, radius=rb, name=nm)
            if c.get("cross_section") in ("airfoil", "bevelled"):
                warns.append(f"{nm}: {c['cross_section']} section flown as a flat plate (RocketPy needs a lift-curve file)")
            surfaces.append({"type": t, "name": nm, "x_m": x0, "n": n})
        elif t == "tube_fins":
            warns.append(f"{nm}: tube fins are not flown by the 6-DOF (no lift model in it); their drag is in the drag table")
    if (aero_values.get("flight_curves") or {}).get("cna"):              # AER-04 (T22): imported CN_alpha on the fins
        from ..aero.imported import apply_to_rocket
        apply_to_rocket(rocket, aero_values)
    rb_ = _rail_buttons(places)
    if rb_:
        rocket.set_rail_buttons(rb_[0], rb_[1], rb_[2])

    # ---------------------------------------------------------------- recovery devices
    devs = devices_of(design, cfg.get("id"), None)
    if phase is not None:
        devs = [d for d in devs if d["id"] in phase.ids] if phase.last else []
    ej = None
    for st in (next((c for c in (ml_values or {}).get("configurations") or [] if c.get("id") == cfg.get("id")), {}) or {}).get("stages") or []:
        for m in st.get("mounts") or []:
            d = m.get("ejection_delay")
            if isinstance(d, (int, float)) and not isinstance(d, bool):
                ej = float(d)
                break
        break
    sens = getattr(inputs, "sensors", None)
    rate = float(getattr(sens, "sampling_rate_hz", 100.0) or 100.0)
    noise = (float(getattr(sens, "noise_mean_Pa", 0.0) or 0.0), float(getattr(sens, "noise_sd_Pa", 0.0) or 0.0),
             float(getattr(sens, "noise_corr", 0.0) or 0.0))
    t_burn = burn_time
    if phase is not None:                                          # T23: the timing of the stage that is still flying
        ej, t_burn = phase.ejection_delay_s, phase.burnout_s
    env = build_environment(env_values)
    inverse = None
    triggers: dict = {}
    flown = []
    for d in devs:
        if var.devices is not None and d["id"] not in var.devices:
            d["status"] = "left out"
            continue
        d = dispersed_device(d, var)                        # T16: drag area and delay dispersed (neutral: unchanged)
        ev = var.retrigger.get(d["id"], d["event"])
        delay = float(d["delay_s"])
        if var.deploy_all_at_s is not None:
            ev, delay = "timer_abs", 0.0
        log: list = []
        est: list = []
        if ev == "never":
            d["status"] = "never"
            continue
        if ev == "lowerstageseparation" and (phase is None or phase.lower_separation_s is None):
            d["status"] = "no separation"
            warns.append(f"{d['name']}: deploys when the stage below separates, but no stage below it does; it stays closed")
            continue
        if ev == "apogee":
            trig, lag, expect = "apogee", delay, "apogee"
        elif ev == "altitude":
            if inverse is None:
                inverse = pressure_inverse(env, float(env_values["site"]["elevation_m"]))
            trig = altitude_trigger(float(d["altitude_m"]), float(env_values["site"]["elevation_m"]), inverse, log)
            lag, expect = delay, f"descending through {d['altitude_m']:g} m"
        elif ev == "launch":
            trig, lag, expect = timer_trigger(delay, log), 0.0, f"timer, t = {delay:g} s"
            d["t_trigger_s"] = delay
        elif ev == "timer_abs":
            tt = float(var.deploy_all_at_s)
            trig, lag, expect = timer_trigger(tt, log), 0.0, f"t = {tt:g} s"
            d["t_trigger_s"] = tt
        elif ev == "ejection":
            if ej is None:
                d["status"] = "no ejection charge"
                warns.append(f"{d['name']}: deploys at the motor's ejection charge, but the configuration's motor has no ejection delay "
                             "(plugged or not set); it stays closed")
                continue
            tt = t_burn + ej
            trig, lag, expect = timer_trigger(tt, log), delay, f"motor ejection, t = {tt:g} s"
            d["t_trigger_s"] = tt
        elif ev == "lowerstageseparation":
            tt = float(phase.lower_separation_s) + delay
            trig, lag, expect = timer_trigger(tt, log), 0.0, f"stage separation, t = {tt:g} s"
            d["t_trigger_s"] = tt
        elif ev == "accelerometer":
            trig, lag, expect = accelerometer_trigger(t_burn, log, est), delay, "accelerometer velocity reaches zero"
        else:
            d["status"] = "unsupported"
            continue
        kw = dict(cd_s=float(d["cda_m2"]), trigger=trig, sampling_rate=rate, lag=lag, noise=noise)
        if d["kind"] == "parachute" and d.get("diameter_m"):
            kw.update(radius=float(d["diameter_m"]) / 2.0, drag_coefficient=float(d["cd"]))
        elif d.get("cd"):
            kw.update(drag_coefficient=float(d["cd"]))
        rocket.add_parachute(d["id"], **kw)
        d.update(flown_event=ev, lag_s=lag, expect=expect, sampling_rate_hz=rate)
        triggers[d["id"]] = {"log": log, "est": est, "event": ev}
        flown.append(d)
    seed_noise(rocket, getattr(getattr(inputs, "sensors", None), "seed", 42))

    # ---------------------------------------------------------------- flight arguments
    rail = env_values["rail"]
    integ = getattr(inputs, "integrator", None)
    incl = float(rail["inclination_deg"])
    calm = max([float(x["speed_m_s"]) for x in env_values["wind"]["levels"]] or [0.0]) < CALM_WIND_M_S
    if calm and incl > CALM_INCLINATION_DEG:
        warns.append(f"calm air and a rail at {incl:g} deg: the rocket would stand balanced on its tail at apogee, which the 6-DOF "
                     f"integrates at a crawl; the rail is flown at {CALM_INCLINATION_DEG:g} deg (apogee changes by about 0.01 %; add the "
                     "site's wind for its real drift)")
        incl = CALM_INCLINATION_DEG
    fk = dict(rail_length=float(rail["length_m"]), inclination=incl, heading=float(rail["heading_deg"]),
              rtol=float(getattr(integ, "rtol", 1e-6) or 1e-6), max_time=float(getattr(integ, "max_time_s", 600.0) or 600.0),
              terminate_on_apogee=False)
    if getattr(integ, "max_step_s", None):
        fk["max_time_step"] = float(integ.max_step_s)
    u, v, zs = wind_points(env_values)
    l_mass, l_cg = dispersed_mass(float(launch["mass_kg"]), float(launch["cg_m"][0]), var, float(struct["mass_kg"]), float(struct["cg_m"][0]))
    b_mass, _ = dispersed_mass(float(burnout["mass_kg"]), float(burnout["cg_m"][0]), var, float(struct["mass_kg"]), float(struct["cg_m"][0]))
    # ---------------------------------------------------------------- T23: Earth rotation off, air brakes
    earth, ab, brakes = getattr(inputs, "earth", None), getattr(inputs, "air_brakes", None), None
    if earth is not None and not earth.rotation:
        env.earth_rotation_vector = [0.0, 0.0, 0.0]
    if ab is not None and ab.enabled and (phase is None or phase.last):
        from . import airbrakes
        brakes = airbrakes.attach(rocket, ab, t_burnout=t_burn, env_values=env_values, mass_kg=b_mass, area_m2=aref, drag_off=off)
        fk["time_overshoot"] = False                               # else a change of deployment would only count from the solver's next step on
    info = {
        "launch_mass_kg": l_mass, "launch_cg_m": l_cg,
        "launch_I11": float(launch["rocketpy_inertia"]["I11"]), "burnout_mass_kg": b_mass,
        "structure": {"mass_kg": s_mass, "cg_m": s_cg, "I11": ri["I11"], "I33": ri["I33"]},
        "motor": motor_info,
        "drag": {"source": drag_src, "power_off": off, "power_on": on, "ref_area_m2": aref, "ref_radius_m": radius},
        "wind": {"u": u, "v": v, "heights_asl_m": zs},
        "rail_buttons": list(rb_) if rb_ else None, "surfaces": surfaces,
        "devices": [{"id": d["id"], "name": d["name"], "kind": d["kind"], "cda_m2": d["cda_m2"], "event": d.get("flown_event"),
                     "lag_s": d.get("lag_s"), "expect": d.get("expect"), "t_trigger_s": d.get("t_trigger_s")} for d in flown],
        "sampling_rate_hz": rate, "noise": noise, "configuration": cfg, "designations": link.get("designations") or [],
        "ejection_delay_s": ej, "warnings": warns, "inclination_flown_deg": incl,
    }
    return Built(env, motor, rocket, fk, info, flown, triggers, brakes)
