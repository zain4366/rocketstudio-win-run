"""FLT-12 (T31, UX-F5; ADR-034 decisions 10 to 15): what the launch replay draws, all of it from the project's own results.

`replay(project)`    the flight's samples as they are stored (never thinned, smoothed or rounded), its events, the stages with the paths of what they drop, the parachutes, the rail, the motors
                     with the propellant that is left, and the grain as it burns
`attitude(...)`      where the rocket points and how it is rolled: the stored flight does not say, so the same inputs are flown again (1 to 3 s) and the attitude is taken from that flight, but only if every
                     number of it is the stored one. Otherwise the rocket is drawn along its path, and the page says so.

Frames: x east, y north, height above the launch site (m); the attitude as RocketPy's e0..e3 at the flight's own sample times, whose third axis points to the nose. Lengths along the rocket count from the
nose tip aft, as everywhere in the design.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

SHOWN = ("altitude", "x_east", "y_north", "range", "speed", "vx", "vy", "vz", "mach", "acceleration", "airspeed", "attitude", "path_angle", "dynamic_pressure", "thrust", "mass", "propellant_mass", "descent_rate",
         "wind_speed")
WEB_POINTS = 160                                   # steps of web of one segment's drawing; its straight pieces are exact, a fast-marching one is drawn from 160 levels
TUBE_OUTER, TUBE_LENGTH, TUBE_PORT_MIN = 0.44, 0.80, 0.12          # the drawn tube of a motor whose grain nobody publishes: outer radius per motor diameter, length per motor length, least port per outer radius
TUBE_DENSITY = 1700.0                              # kg/m3, of common composite propellant: only the size of that drawing depends on it
HALF_CONVERGENT = math.radians(45.0)
OWN_MOTOR = "project:solid"                         # a hybrid's and a liquid engine's inside is the plain tube (T32a)
SAID = {
    "attitude_flown": "The attitude is from the same flight, flown again: every number of it equals the stored flight.",
    "attitude_path": "The rocket is drawn along its path: this flight has no attitude of its own.",
    "attitude_3dof": "The rocket is drawn along its path: a 3-DOF flight has no attitude.",
    "attitude_plugins": "The rocket is drawn along its path: plugins flew along, and they are not started for a replay.",
    "attitude_differs": "The rocket is drawn along its path: flown again, this flight comes out with other numbers than the stored one.",
    "canopy": "Under a parachute the attitude is not simulated: the rocket is drawn hanging from its lines.",
    "dropped": "Dropped stages follow their calculated paths and are drawn pointing along them.",
    "grain_own": "The grain is the project's own: it burns back as in the motor's result. Ports that are not round are drawn round, with the same area.",
    "grain_tube": "The inside of this motor is a drawing: nobody publishes its grain. The volume drawn is the propellant that is left.",
}


def _comps(design: dict) -> dict[str, dict]:
    from ..design import model
    return {c["id"]: c for c, _ in model.walk(design["rocket"])}


def status_of(project: Any) -> str:
    """"none" (never flown), "solved" or "stale" (the design has changed since)."""
    from ..core import state
    if project.results.get("flight") is None:
        return "none"
    return "solved" if state.statuses(project).get("flight") == "solved" else "stale"


def replay(project: Any) -> dict:
    st = status_of(project)
    if st == "none":
        return {"status": "none"}
    v = project.results["flight"].values
    res = {k: r.values for k, r in project.results.items()}
    if "solid" in res:
        res["_solid_inputs"] = _solid_inputs(project)
    design = (res.get("design") or {}).get("design")
    ml = res.get("motor_library")
    ser = v["series"]
    x = ser["vars"]
    plan = _plan(design, ml, v) if design else None
    grains: list[dict] = []
    motors = _motors(design, ml, v, plan, res, grains) if design else []
    legs, parts = _stages(design, v, plan)
    scene = _size(design)
    drops = {p["id"] for p in parts}
    said = ["attitude_3dof" if v["engine"] == "3dof" else "attitude_path"]
    if v.get("deployments") or any(p["deployments"] for p in parts):
        said.append("canopy")
    if parts:
        said.append("dropped")
    said += [k for k in ("grain_own", "grain_tube") if any(g["kind"] == k[6:] for g in grains)]
    return {
        "status": st, "engine": v["engine"], "badge": v["badge"], "refly": v["engine"] != "3dof" and not v.get("plugins") and st == "solved",
        "why_path": "attitude_3dof" if v["engine"] == "3dof" else "attitude_plugins" if v.get("plugins") else "attitude_path",
        "name": project.project.name, "configuration": (v.get("configuration") or {}).get("name"),
        "t": ser["t"], "vars": {k: x[k] for k in SHOWN if k in x}, "end_s": ser["t"][-1], "apogee_m": (v.get("summary") or {}).get("apogee_agl_m"),
        "events": [{"kind": e["kind"], "t_s": e["t_s"], "label": e["label"], "of": "part" if e.get("id") in drops and e["kind"] not in ("ignition", "burnout", "separation") else "rocket"} for e in v.get("events") or []],
        "deployments": _canopies(design, v.get("deployments") or []), "legs": legs, "parts": parts, "motors": motors, "grains": grains, "rail": (v.get("environment") or {}).get("rail"),
        "elevation_m": (v.get("environment") or {}).get("elevation_m"), "rocket": scene, "said": {k: SAID[k] for k in said}, "words": SAID,
    }


def _solid_inputs(project: Any) -> dict | None:
    """The grain as the solid motor's solver reads it."""
    from ..solid.module import SolidInputs
    try:
        m = SolidInputs.model_validate(project.modules["solid"].inputs)
        return {**m.model_dump(mode="python"), "segments": [s.geometry() for s in m.segments]}
    except Exception:  # noqa: BLE001 - changed since the flight and not readable now: the tube is drawn
        return None


def _size(design: dict | None) -> dict:
    from ..design import massprops as mp
    from ..design import model
    if not design:
        return {"length_m": 1.0, "radius_m": 0.05}
    rocket = model.clone(design["rocket"])
    mp.resolve_auto(rocket)
    places = mp.place(rocket)
    ends, r = [0.0], 0.0
    for c, _ in model.walk(rocket):
        pl = places.get(c["id"])
        if pl is None or not pl.instances:
            continue
        if c["type"] in model.BODY_TYPES:
            ends += [i[0] + pl.length for i in pl.instances]
            r = max([r, *(math.hypot(i[1], i[2]) + float(c.get(k) or 0.0) for i in pl.instances for k in ("outer_radius_m", "aft_radius_m"))])
    return {"length_m": float(max(ends)), "radius_m": float(r)}


# ----------------------------------------------------------------------------- the stages

def _plan(design: dict, ml: dict | None, v: dict) -> Any:
    from . import staging
    cfg = (v.get("configuration") or {}).get("id")
    if not v.get("staging") or not staging.needed(design, ml, cfg):
        return None
    try:
        return staging.schedule(design, ml, cfg)
    except Exception:  # noqa: BLE001 - the design has changed since: drawn as one rocket
        return None


def _stages(design: dict | None, v: dict, plan: Any) -> tuple[list[dict], list[dict]]:
    """The legs of the flight with the components that are gone in each, and what was dropped with its path."""
    end = v["series"]["t"][-1]
    if plan is None:
        return [{"t0_s": 0.0, "t1_s": end, "gone": []}], []
    from . import staging
    own, _ = staging._owners(design["rocket"], (plan.link.get("configuration") or {}).get("id"))
    rep = v["staging"]
    legs, parts = [], []
    all_ids = set(plan.assemblies)
    for k, leg in enumerate(plan.legs[:len(rep["legs"])]):
        away = all_ids - set(leg.attached)
        legs.append({"t0_s": rep["legs"][k]["t0_s"], "t1_s": rep["legs"][k]["t1_s"], "gone": [c for c, a in own.items() if a in away]})
    by = {p["id"]: p for p in rep.get("parts") or []}
    for d in plan.drops:
        p = by.get(d["id"])
        if p is None:
            continue
        tr = p["track"]
        parts.append({"id": d["id"], "name": d["name"], "count": p["count"], "t_s": p["t_separation_s"], "how": p["how"], "at_x_m": float(staging.dropped_body(plan, d).c[0]),
                      "components": [c for c, a in own.items() if a in d["ids"]], "t": tr["t_s"], "x_east": tr["x_m"], "y_north": tr["y_m"], "altitude": tr["z_agl_m"], "vz": tr["vz_m_s"],
                      "landed_t_s": p["landing"]["t_s"], "deployments": _canopies(design, [{"id": q["id"], "name": q["name"], "kind": q["kind"], "trigger_t_s": q["t_s"], "inflated_t_s": q["t_s"]} for q in p["deployments"]])})
    return legs, parts


def _canopies(design: dict | None, deps: list[dict]) -> list[dict]:
    comps = _comps(design) if design else {}
    out = []
    for d in deps:
        c = comps.get(d["id"], {})
        size = c.get("diameter_m") or math.sqrt(4.0 * float(d.get("cda_m2") or 0.1) / (0.8 * math.pi))
        strip = c.get("type") == "streamer" or d.get("kind") == "streamer"
        out.append({"id": d["id"], "name": d["name"], "kind": "streamer" if strip else "parachute", "trigger_t_s": d["trigger_t_s"], "inflated_t_s": max(d["inflated_t_s"], d["trigger_t_s"]), "role": d.get("role"),
                    "diameter_m": float(c.get("strip_width_m") or 0.05) if strip else float(size), "lines_m": float(c.get("strip_length_m") or 0.5) if strip else max(float(c.get("line_length_m") or 0.0), 0.9 * float(size)),
                    "color": (c.get("appearance") or {}).get("color")})
    return out


# ----------------------------------------------------------------------------- the motors and what burns in them

def _motors(design: dict, ml: dict | None, v: dict, plan: Any, res: dict, grains: list[dict]) -> list[dict]:
    """Every motor that was lit: where it sits, when it burns, the part of its propellant that is left over time, and which grain is drawn in it."""
    from . import staging
    from ..design import massprops as mp
    from ..design import model
    cfg = (v.get("configuration") or {}).get("id")
    _, rows = staging._mounts(design, ml, cfg)
    x, t = v["series"]["vars"], np.asarray(v["series"]["t"], float)
    rocket = model.clone(design["rocket"])
    mp.resolve_auto(rocket)
    places = mp.place(rocket)
    burns = {b.mount_id: b for b in plan.burns if b.t_ign is not None} if plan is not None else {}
    left_all = np.array([q if q is not None else 0.0 for q in x.get("propellant_mass") or []], float)
    out = []
    for comp, m, _ in rows:
        pl = places.get(comp["id"])
        if pl is None or not pl.instances:
            continue
        L, D = float(m["length_m"]), float(m["diameter_m"])
        kg = float(m.get("propellant_mass_kg") or 0.0) / max(int(m.get("count") or 1), 1)
        if plan is not None:
            b = burns.get(comp["id"])
            if b is None:
                continue
            t0, t1 = float(b.t_ign), float(b.t_end)
            whole = b.propellant(t0)
            tt = np.unique(np.concatenate([[t0], t[(t > t0) & (t < t1)], [t1]]))
            left = np.array([b.propellant(float(a)) for a in tt]) / whole if whole > 0 else np.zeros_like(tt)
        else:
            t0, t1 = 0.0, float(m.get("burn_time_s") or 0.0)
            if len(left_all) and left_all[0] > 0:
                keep = t <= t1 * (1.0 + 1e-9)
                tt, left = t[keep], left_all[keep] / left_all[0]
            else:                                                             # a 3-DOF flight's series has the mass only: the thrust curve says how much is left
                c = np.asarray(m["thrust_curve"], float)
                imp = np.concatenate([[0.0], np.cumsum(0.5 * (c[1:, 1] + c[:-1, 1]) * np.diff(c[:, 0]))])
                tt, left = c[:, 0], 1.0 - imp / imp[-1] if imp[-1] > 0 else np.ones(len(c))
        aft = float(pl.length) + float((comp.get("motor_mount") or {}).get("overhang_m") or 0.0)
        own = m.get("motor") == OWN_MOTOR and (res.get("solid") or {}).get("mode") == "grain"
        g = _own_grain(res["solid"], res["_solid_inputs"], L, D) if own else None
        if g is None:
            g = _tube(L, D, kg)
        if g not in grains:
            grains.append(g)
        for i in pl.instances:
            out.append({"mount": comp["id"], "name": m.get("designation") or "Motor", "t_ignition_s": t0, "t_burnout_s": t1, "x0_m": float(i[0] + aft - L), "length_m": L, "diameter_m": D, "y_m": float(i[1]), "z_m": float(i[2]),
                        "propellant_kg": kg, "left": {"t": [float(a) for a in tt], "part": [float(a) for a in left]}, "grain": grains.index(g)})
    return out


def _tube(L: float, D: float, kg: float) -> dict:
    """The drawing of a grain that nobody publishes: a tube with a round port, whose volume goes with the propellant that is left."""
    a, long = TUBE_OUTER * D, TUBE_LENGTH * L
    full = math.pi * a * a * long
    vol = min(max(kg / TUBE_DENSITY, 0.35 * full), (1.0 - TUBE_PORT_MIN ** 2) * full)
    return {"kind": "tube", "x0_m": 0.04 * L, "outer_m": a, "length_m": long, "volume_m3": vol, "density_kg_m3": kg / vol if vol > 0 else None, "nozzle": _nozzle(None, L, D, 0.04 * L + long)}


def _nozzle(nz: dict | None, L: float, D: float, x_grain: float) -> dict:
    """Throat and exit of the motor, for the drawing of its cut: the project's own nozzle, or one in the usual proportions of the motor's diameter."""
    if nz is None:
        nz = {"throat_diameter_m": 0.2 * D, "exit_diameter_m": 0.5 * D, "half_angle_rad": math.radians(15.0), "inlet_diameter_m": 0.8 * D}
    dt, de = float(nz["throat_diameter_m"]), float(nz["exit_diameter_m"])
    div = (de - dt) / 2.0 / math.tan(float(nz.get("half_angle_rad") or math.radians(15.0)))
    con = (min(float(nz.get("inlet_diameter_m") or 0.8 * D), 0.94 * D) - dt) / 2.0 / math.tan(HALF_CONVERGENT)
    room = max(L - x_grain, 1e-4)
    k = min(1.0, 0.98 * room / max(div + con, 1e-9))
    return {"throat_m": dt / 2.0, "exit_m": min(de, 0.98 * D) / 2.0, "inlet_m": dt / 2.0 + con, "x_throat_m": L - k * div, "x_inlet_m": L - k * (div + con)}


def _own_grain(solid: dict, inputs: Any, L: float, D: float) -> dict | None:
    """The project's own grain, segment by segment: its length and the radius of a round port of the same area over the burnt web, and the web over time from the motor's result."""
    from ..solid import burnback, motor
    if not inputs:
        return None
    try:
        geo = burnback.motor_geometry(inputs["segments"], map_size=int(solid["geometry"]["map_size"]), web_steps=int(solid["geometry"]["web_steps"]))
        _, of_segment = motor.propellant_groups(inputs)
    except Exception:  # noqa: BLE001 - the grain has changed since and no longer reads: the tube is drawn
        return None
    nom, by = solid["nominal"]["curves"], solid.get("by_segment") or {}
    mixed = bool(by.get("mixed"))
    t = by["curves"]["t_s"] if mixed else nom["t_s"]
    webs = by["curves"]["web_m"] if mixed else [nom["web_m"]]
    stack = sum(s.length0 for s in geo.segments)
    nz = _nozzle(solid.get("nozzle"), L, D, 0.02 * L)
    x = max(0.02 * L, nz["x_inlet_m"] - stack - 0.01 * L)
    squeeze = min(1.0, (nz["x_inlet_m"] - x) / stack) if stack > 0 else 1.0       # a stack longer than its case is drawn shorter
    segs = []
    for s, k in zip(geo.segments, of_segment):
        inh = s.seg["inhibited"]
        w = np.unique(np.concatenate([np.linspace(0.0, s.web_burnout, WEB_POINTS + 1), [b for b in (s.cs.breaks if s.port_burns else ()) if 0.0 < b < s.web_burnout]]))
        inert = 0.5 * float(s.seg.get("support_diameter_m") or 0.0)
        ap = s.port_area(w)
        port = np.zeros_like(w) if np.isnan(ap).all() else np.sqrt(np.maximum(ap, 0.0) / math.pi)
        grain = float(s.cs.grain_area)
        segs.append({"shape": s.seg["shape"], "x0_m": x, "length_m": s.length0 * squeeze, "squeeze": squeeze, "outer_m": math.sqrt(grain / math.pi) if inert == 0.0 else 0.5 * float(s.seg["outer_diameter_m"]), "area_m2": grain,
                     "burns_forward": not inh["forward"], "burns_aft": not inh["aft"], "web_m": [float(a) for a in w], "port_m": [float(a) for a in port], "long_m": [float(a) for a in s.length(w)],
                     "web_end_m": float(s.web_burnout), "web_of": int(k) if mixed else 0})
        x += s.length0 * squeeze
    return {"kind": "own", "t": t, "webs_m": webs, "segments": segs, "volume_m3": float(geo.volume0), "mass_kg": float(solid["nominal"]["propellant_mass_kg"]), "nozzle": nz}


def segment_at(g: dict, k: int, t: float) -> dict:
    """What is left of segment k at t seconds after ignition: burnt web, length, port radius, volume. The page draws the same numbers (replay/state.js)."""
    s = g["segments"][k]
    web = float(np.interp(t, g["t"], g["webs_m"][s["web_of"]]))
    if web >= s["web_end_m"]:
        return {"web_m": web, "length_m": 0.0, "port_m": s["port_m"][-1], "volume_m3": 0.0}
    length, port = float(np.interp(web, s["web_m"], s["long_m"])), float(np.interp(web, s["web_m"], s["port_m"]))
    return {"web_m": web, "length_m": length, "port_m": port, "volume_m3": (s["area_m2"] - math.pi * port * port) * length}


def tube_at(g: dict, part: float) -> dict:
    """The drawn tube when `part` of the propellant is left."""
    port = math.sqrt(max(g["outer_m"] ** 2 - part * g["volume_m3"] / (math.pi * g["length_m"]), 0.0))
    return {"port_m": port, "volume_m3": math.pi * (g["outer_m"] ** 2 - port * port) * g["length_m"]}


# ----------------------------------------------------------------------------- the attitude

def inputs_of(project: Any) -> dict:
    """What `attitude` needs, as plain data (it may run in the flight engine's process)."""
    r = {k: v.values for k, v in project.results.items()}
    v = r["flight"]
    return {"design": r["design"]["design"], "motors": r.get("motor_library"), "aero": r["aero"], "environment": r.get("environment"), "inputs": v["flown_inputs"], "series": v["series"]}


def attitude(case: dict) -> dict:
    """{"same": True, "e": [[e0..], [e1..], [e2..], [e3..]], "x_ref": [[from t, x of the point that follows the path]]} from the same flight flown again; {"same": False, "why"} when it comes out different."""
    from . import environment as envm
    from . import module as F
    from . import series as S
    env = case["environment"] or envm.resolve({})
    inp = F.FlightInputs.model_validate(case["inputs"])
    if inp.engine == "3dof":
        return {"same": False, "why": "attitude_3dof"}
    if inp.plugins:
        return {"same": False, "why": "attitude_plugins"}
    fl, built, _ = F.run_6dof(case["design"], case["motors"], case["aero"], env, inp)
    ser, *_ = F.summary_6dof(fl, built)
    if S.pack(ser) != case["series"]:
        return {"same": False, "why": "attitude_differs"}
    t = np.asarray(ser["t"], float)
    legs = getattr(fl, "legs", None) or [(fl, built, None)]
    ends = [float(m.t1) if m is not None else math.inf for _, _, m in legs]
    which = np.minimum(np.searchsorted(ends, t, side="left"), len(legs) - 1)       # at the instant a stage leaves the sample is still the earlier leg's (StagedFlight.series)
    e = np.zeros((4, len(t)))
    for k, (one, _, _) in enumerate(legs):
        on = which == k
        if on.any():
            for i, fn in enumerate((one.e0, one.e1, one.e2, one.e3)):
                e[i, on] = S._vals(fn, t[on])
    refs = [[float(m.t0) if m is not None else 0.0, float(b.rocket.center_of_dry_mass_position)] for _, b, m in legs]
    return {"same": True, "e": [[float(a) for a in row] for row in e], "x_ref": refs}
