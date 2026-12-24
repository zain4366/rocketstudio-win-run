"""FLT-10 (T15): the flight's time series, organised by category, with units, and the plot presets (UI_SPEC 5.12 UX-F4).

Every variable is stored in SI on one time grid (t, s, from ignition). `CATALOGUE` lists each variable once: id, label,
category, quantity (rocketstudio.units quantity name, so the page shows it in the user's unit system), the SI unit symbol used
by the expression editor's unit inference, and where it comes from. Angles are radians internally (PLAN 8.2).

From a RocketPy 6-DOF flight (`from_rocketpy`): RocketPy's own Flight attributes evaluated on its solution times (thinned to
at most N_MAX points, keeping every event time); from our 3-DOF (`from_3dof`): the ascent and descent trajectories with the
quantities a point mass has (the others are absent, and the page says so).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

N_MAX = 4000

# id, label, category, quantity, unit (SI symbol for expressions)
CATALOGUE: list[tuple[str, str, str, str, str]] = [
    ("t", "Time", "Time", "time", "s"),
    ("altitude", "Altitude above ground", "Position", "altitude", "m"),
    ("altitude_asl", "Altitude above sea level", "Position", "altitude", "m"),
    ("x_east", "Position East", "Position", "length", "m"),
    ("y_north", "Position North", "Position", "length", "m"),
    ("range", "Distance from the pad (horizontal)", "Position", "length", "m"),
    ("speed", "Speed (inertial)", "Velocity", "speed", "m/s"),
    ("vz", "Vertical velocity", "Velocity", "speed", "m/s"),
    ("vx", "Velocity East", "Velocity", "speed", "m/s"),
    ("vy", "Velocity North", "Velocity", "speed", "m/s"),
    ("horizontal_speed", "Horizontal speed", "Velocity", "speed", "m/s"),
    ("airspeed", "Airspeed (relative to the air)", "Velocity", "speed", "m/s"),
    ("acceleration", "Acceleration (magnitude)", "Acceleration", "acceleration", "m/s2"),
    ("az", "Vertical acceleration", "Acceleration", "acceleration", "m/s2"),
    ("ax", "Acceleration East", "Acceleration", "acceleration", "m/s2"),
    ("ay", "Acceleration North", "Acceleration", "acceleration", "m/s2"),
    ("mach", "Mach number", "Aerodynamics", "ratio", "1"),
    ("alpha", "Angle of attack", "Aerodynamics", "angle", "rad"),
    ("dynamic_pressure", "Dynamic pressure", "Aerodynamics", "pressure", "Pa"),
    ("reynolds", "Reynolds number", "Aerodynamics", "ratio", "1"),
    ("static_margin", "Static margin (Mach 0)", "Stability", "stability", "1"),
    ("stability_margin", "Stability margin (at the flight Mach)", "Stability", "stability", "1"),
    ("cg_x", "Centre of mass from the nose tip", "Stability", "length", "m"),
    ("attitude", "Attitude (axis above the horizon)", "Attitude", "angle", "rad"),
    ("path_angle", "Flight-path angle", "Attitude", "angle", "rad"),
    ("pitch_rate", "Pitch rate", "Attitude", "angular_rate", "rad/s"),
    ("yaw_rate", "Yaw rate", "Attitude", "angular_rate", "rad/s"),
    ("roll_rate", "Roll rate", "Attitude", "angular_rate", "rad/s"),
    ("thrust", "Thrust", "Forces", "force", "N"),
    ("drag", "Drag (axial aerodynamic force)", "Forces", "force", "N"),
    ("normal_force", "Normal aerodynamic force", "Forces", "force", "N"),
    ("weight", "Weight", "Forces", "force", "N"),
    ("mass", "Mass", "Motor and mass", "mass", "kg"),
    ("propellant_mass", "Propellant mass", "Motor and mass", "mass", "kg"),
    ("mass_flow", "Propellant mass flow", "Motor and mass", "mass_flow", "kg/s"),
    ("density", "Air density", "Atmosphere", "density", "kg/m3"),
    ("pressure", "Air pressure", "Atmosphere", "pressure", "Pa"),
    ("temperature", "Air temperature", "Atmosphere", "temperature", "K"),
    ("speed_of_sound", "Speed of sound", "Atmosphere", "speed", "m/s"),
    ("wind_speed", "Wind speed", "Atmosphere", "speed", "m/s"),
    ("descent_rate", "Descent rate (down positive)", "Recovery", "speed", "m/s"),
    ("drag_area", "Open recovery drag area (CdS)", "Recovery", "area", "m2"),
]
BY_ID = {c[0]: c for c in CATALOGUE}
CATEGORIES = list(dict.fromkeys(c[2] for c in CATALOGUE))

# UX-F4 presets: X and up to 4 Y
PRESETS = {
    "altitude": {"label": "Altitude, velocity, acceleration", "x": "t", "y": ["altitude", "vz", "speed", "acceleration"]},
    "stability": {"label": "Stability", "x": "t", "y": ["static_margin", "stability_margin", "alpha", "cg_x"]},
    "aero": {"label": "Aerodynamics", "x": "t", "y": ["mach", "dynamic_pressure", "alpha", "airspeed"]},
    "forces": {"label": "Forces", "x": "t", "y": ["thrust", "drag", "normal_force", "weight"]},
    "motor": {"label": "Motor", "x": "t", "y": ["thrust", "mass", "propellant_mass", "mass_flow"]},
    "recovery": {"label": "Recovery", "x": "t", "y": ["altitude", "descent_rate", "drag_area", "horizontal_speed"]},
    "trajectory": {"label": "Altitude vs distance", "x": "range", "y": ["altitude"]},
}


def catalogue(available: list[str] | None = None) -> list[dict]:
    """The catalogue as the page lists it (available: the ids present in a result; others are marked absent)."""
    have = set(available) if available is not None else None
    return [{"id": i, "label": l, "category": c, "quantity": q, "unit": u, "available": have is None or i in have}
            for i, l, c, q, u in CATALOGUE]


def _thin(t: np.ndarray, keep: list[float]) -> np.ndarray:
    """Indices of at most N_MAX samples, evenly by index, always the first, the last and the one nearest each kept time."""
    n = len(t)
    if n <= N_MAX:
        return np.arange(n)
    idx = set(np.linspace(0, n - 1, N_MAX - len(keep) - 2).round().astype(int).tolist())
    idx |= {0, n - 1}
    for k in keep:
        if k is not None and math.isfinite(k):
            idx.add(int(np.clip(np.searchsorted(t, k), 0, n - 1)))
    return np.array(sorted(idx))


def _vals(fn, t: np.ndarray) -> np.ndarray:
    """A RocketPy Function (or callable) on an array of times, as floats; non-finite values become NaN."""
    try:
        y = np.asarray(fn.get_value(t.tolist()) if hasattr(fn, "get_value") else [fn(x) for x in t], dtype=float)
    except Exception:  # noqa: BLE001 - some Functions only take scalars
        y = np.array([float(fn(float(x))) for x in t], dtype=float)
    if y.shape != t.shape:
        y = np.array([float(fn(float(x))) for x in t], dtype=float)
    return y


SUMMARY_VARS = ("altitude", "speed", "mach", "acceleration", "dynamic_pressure", "stability_margin", "descent_rate")


def from_rocketpy(flight: Any, built: Any, keep_times: list[float], only: tuple[str, ...] | None = None) -> dict:
    """FLT-10: every catalogue variable from a RocketPy 1.13.0 Flight, on its solution times (thinned). T16: `only` limits the
    work to the variables named (and the position, velocity and acceleration they are built from), with the same arithmetic,
    so a Monte Carlo run's summary (SUMMARY_VARS) equals the Flight page's bit for bit at a third of the cost."""
    def want(k: str) -> bool:
        return only is None or k in only
    t_all = np.asarray(flight.time, dtype=float)
    t_all = np.unique(t_all[np.isfinite(t_all)])
    t = t_all[_thin(t_all, keep_times)]
    elev = float(built.environment.elevation)
    r, m, env = built.rocket, built.motor, built.environment
    z = _vals(flight.z, t)
    x, y = _vals(flight.x, t), _vals(flight.y, t)
    vx, vy, vz = _vals(flight.vx, t), _vals(flight.vy, t), _vals(flight.vz, t)
    ax, ay, az = _vals(flight.ax, t), _vals(flight.ay, t), _vals(flight.az, t)
    out = {"t": t, "altitude": z - elev, "altitude_asl": z, "x_east": x, "y_north": y, "range": np.hypot(x, y),
           "vx": vx, "vy": vy, "vz": vz, "speed": np.sqrt(vx * vx + vy * vy + vz * vz), "horizontal_speed": np.hypot(vx, vy),
           "ax": ax, "ay": ay, "az": az, "acceleration": np.sqrt(ax * ax + ay * ay + az * az)}
    if want("airspeed"):
        out["airspeed"] = _vals(flight.free_stream_speed, t)
    if want("mach"):
        out["mach"] = _vals(flight.mach_number, t)
    if want("alpha"):
        out["alpha"] = np.radians(_vals(flight.angle_of_attack, t))
    if want("dynamic_pressure"):
        out["dynamic_pressure"] = _vals(flight.dynamic_pressure, t)
    if want("reynolds"):
        out["reynolds"] = _vals(flight.reynolds_number, t)
    if want("static_margin"):
        out["static_margin"] = _vals(flight.static_margin, t)
    if want("stability_margin"):
        out["stability_margin"] = _vals(flight.stability_margin, t)
    if want("cg_x"):
        out["cg_x"] = _vals(r.center_of_mass, t)
    if want("attitude"):
        out["attitude"] = np.radians(_vals(flight.attitude_angle, t))
    if want("path_angle"):
        out["path_angle"] = np.radians(_vals(flight.path_angle, t))
    if want("pitch_rate") or want("yaw_rate") or want("roll_rate"):
        out["pitch_rate"], out["yaw_rate"], out["roll_rate"] = _vals(flight.w1, t), _vals(flight.w2, t), _vals(flight.w3, t)
    tb = float(m.burn_out_time)
    if want("thrust"):
        out["thrust"] = np.where(t <= tb, _vals(m.thrust, np.clip(t, 0.0, tb)), 0.0)
    if want("drag"):
        out["drag"] = np.abs(_vals(flight.R3, t))
    if want("normal_force"):
        out["normal_force"] = np.hypot(_vals(flight.R1, t), _vals(flight.R2, t))
    if want("mass") or want("weight"):
        out["mass"] = _vals(r.total_mass, t)
    if want("propellant_mass"):
        out["propellant_mass"] = _vals(m.propellant_mass, t)
    if want("mass_flow"):
        out["mass_flow"] = np.where(t <= tb, -_vals(m.total_mass_flow_rate, np.clip(t, 0.0, tb)), 0.0)
    if want("weight"):
        g = np.array([float(env.gravity.get_value_opt(float(zz))) for zz in z])
        out["weight"] = out["mass"] * g
    if want("density"):
        out["density"] = np.array([float(env.density.get_value_opt(float(zz))) for zz in z])
    if want("pressure"):
        out["pressure"] = np.array([float(env.pressure.get_value_opt(float(zz))) for zz in z])
    if want("temperature"):
        out["temperature"] = np.array([float(env.temperature.get_value_opt(float(zz))) for zz in z])
    if want("speed_of_sound"):
        out["speed_of_sound"] = np.array([float(env.speed_of_sound.get_value_opt(float(zz))) for zz in z])
    if want("wind_speed"):
        out["wind_speed"] = np.array([float(env.wind_speed.get_value_opt(float(zz))) for zz in z])
    out["descent_rate"] = -vz
    if want("drag_area"):
        da = np.zeros_like(t)
        for ev in getattr(flight, "parachute_events", []) or []:
            tt, p = float(ev[0]), ev[1]
            da = da + np.where(t >= tt + float(p.lag), float(p.cd_s), 0.0)
        out["drag_area"] = da
    return out


def from_3dof(asc: Any, desc: dict | None, elev: float, mass_desc: float) -> dict:
    """FLT-01 fast path: the series a point mass has, from our 3-DOF ascent (fast3dof trajectory) and descent (recovery.events)."""
    tr = asc.trajectory or {}
    t = list(np.asarray(tr.get("t_s", []), float))
    z = list(np.asarray(tr.get("z_m", []), float) - elev)
    x = list(np.asarray(tr.get("x_m", np.zeros(len(t))), float))
    y = list(np.asarray(tr.get("y_m", np.zeros(len(t))), float))
    sp = list(np.asarray(tr.get("speed_m_s", []), float))
    mass = list(np.asarray(tr.get("mass_kg", []), float))
    vz = list(np.asarray(tr.get("vz_m_s", np.zeros(len(t))), float))
    if desc:
        d = desc["trajectory"]
        for i in range(1, len(d["t_s"])):
            t.append(float(d["t_s"][i]))
            z.append(float(d["z_agl_m"][i]))
            x.append(float(d["x_m"][i]))
            y.append(float(d["y_m"][i]))
            vz.append(-float(d["vertical_m_s"][i]))
            sp.append(float("nan"))
            mass.append(mass_desc)
    t_ = np.array(t)
    order = np.argsort(t_, kind="stable")
    arr = {k: np.asarray(v, float)[order] for k, v in (("t", t), ("altitude", z), ("x_east", x), ("y_north", y), ("speed", sp),
                                                         ("mass", mass), ("vz", vz))}
    arr["altitude_asl"] = arr["altitude"] + elev
    arr["range"] = np.hypot(arr["x_east"], arr["y_north"])
    arr["descent_rate"] = -arr["vz"]
    return arr


def pack(series: dict) -> dict:
    """JSON-ready: {t: [...], vars: {id: [...]}} with NaN as None."""
    def lst(a):
        return [float(v) if math.isfinite(v) else None for v in np.asarray(a, float).tolist()]
    return {"t": lst(series["t"]), "vars": {k: lst(v) for k, v in series.items() if k != "t"}}
