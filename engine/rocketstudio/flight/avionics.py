"""FLT-21 (T23, ADR-023 decision 10): what a flight computer's sensors would have recorded on the solved flight, as CSV for testing avionics.

Sensors: a three-axis accelerometer and gyroscope, a barometer and a GNSS receiver, each with its own rate, noise, bias, resolution and range
(modules.flight.inputs.avionics). Body axes: z along the rocket towards the nose, x and y across it.
  accelerometer  specific force at the sensor: R^T (a - g) + w' x r + w x (w x r). At rest on the pad it reads +g along the rail, as a
                 real one does (RocketPy's own sensor leaves gravity out unless asked, and then subtracts it)
  gyroscope      the body rates
  barometer      the atmosphere's pressure at the sensor's height (no port, dynamic or lag effects)
  GNSS           WGS84 latitude and longitude of the rocket and its height above sea level
The state between two solver steps is a cubic Hermite through both ends' states and derivatives, and the accelerations come from RocketPy's
own equations of motion at that state, not from differences. White noise from numpy's PCG64 with the given seed, one stream per sensor:
the same inputs and seed give the same file. Under a canopy the model has no attitude, so the axes stay as they were at its opening.
"""

from __future__ import annotations

import json
import math
from typing import Any

import numpy as np
from pydantic import Field

from ..core.appinfo import app_ref
from ..design.inputs import AsGiven

COLUMNS = {"accelerometer": ("accel_x_m_s2", "accel_y_m_s2", "accel_z_m_s2"), "gyroscope": ("gyro_x_rad_s", "gyro_y_rad_s", "gyro_z_rad_s"),
           "barometer": ("pressure_Pa",), "gnss": ("latitude_deg", "longitude_deg", "gnss_altitude_m")}
DIGITS = {"accelerometer": 5, "gyroscope": 6, "barometer": 2, "gnss": (8, 8, 3)}
MAX_ROWS = 400000


class Sensor(AsGiven):
    enabled: bool = True
    rate_hz: float = Field(100.0, ge=0.1, le=2000)
    noise_sd: float = Field(0.0, ge=0, le=1e5)
    bias: float = Field(0.0, ge=-1e5, le=1e5)
    resolution: float = Field(0.0, ge=0, le=1e4)
    range_max: float | None = Field(None, gt=0, le=1e7)


class Accelerometer(Sensor):
    noise_sd: float = Field(0.3, ge=0, le=1000)


class Gyroscope(Sensor):
    noise_sd: float = Field(0.005, ge=0, le=100)


class Barometer(Sensor):
    rate_hz: float = Field(50.0, ge=0.1, le=2000)
    noise_sd: float = Field(5.0, ge=0, le=1e4)


class Gnss(Sensor):
    rate_hz: float = Field(5.0, ge=0.1, le=100)
    noise_sd: float = Field(2.0, ge=0, le=1000)                    # m, East and North
    vertical_noise_sd: float = Field(4.0, ge=0, le=1000)


class Avionics(AsGiven):
    seed: int = Field(1, ge=0, le=2**31 - 1)
    pad_s: float = Field(2.0, ge=0, le=60)
    position_m: float | None = Field(None, ge=0, le=100)            # from the nose tip; empty: the dry centre of mass
    accelerometer: Accelerometer = Field(default_factory=Accelerometer)
    gyroscope: Gyroscope = Field(default_factory=Gyroscope)
    barometer: Barometer = Field(default_factory=Barometer)
    gnss: Gnss = Field(default_factory=Gnss)


# ----------------------------------------------------------------------------- the true motion

def _rot(q) -> np.ndarray:
    from .staging import _rot as r
    n = math.sqrt(sum(float(x) ** 2 for x in q)) or 1.0
    return r([float(x) / n for x in q])


class Motion:
    """State and derivative of a solved RocketPy flight (or of the legs of a staged one) at any time."""

    def __init__(self, fl: Any, built: Any):
        legs = [(f, b) for f, b, _ in fl.legs] if hasattr(fl, "legs") else [(fl, built)]
        self.parts = []
        for f, b in legs:
            sol = np.array([row for row in f.solution], float)
            _, first = np.unique(sol[:, 0], return_index=True)
            sol = sol[first]
            ph = [p for p in f.flight_phases if getattr(p, "derivative", None) is not None]
            self.parts.append({"t": sol[:, 0], "y": sol[:, 1:], "starts": [float(p.t) for p in ph], "phases": ph, "on": None, "flight": f, "built": b, "d": {}})
        self.t0, self.t1 = float(self.parts[0]["t"][0]), float(self.parts[-1]["t"][-1])

    def _part(self, t: float) -> dict:
        for p in self.parts[:-1]:
            if t < p["t"][-1]:
                return p
        return self.parts[-1]

    @staticmethod
    def _f(p: dict, t: float):
        """The equations of motion in force at t. RocketPy keeps the canopies that are open on the Flight itself, set by each phase's
        callbacks: they are run again up to this phase, or a flight's end would decide the drag of its middle."""
        k = max(0, int(np.searchsorted(p["starts"], t, side="left")) - 1)             # at the change itself still the phase before
        if p["on"] != k:
            for ph in p["phases"][:k + 1]:
                for back in ph.callbacks:
                    back(p["flight"])
            p["on"] = k
        return p["phases"][k].derivative, k

    def at(self, t: float) -> tuple[np.ndarray, np.ndarray, dict]:
        """(state, derivative, part) at t."""
        p = self._part(t)
        ts, ys = p["t"], p["y"]
        t = min(max(t, ts[0]), ts[-1])
        i = min(max(int(np.searchsorted(ts, t, side="right")) - 1, 0), len(ts) - 2)
        f, k = self._f(p, t)
        h = ts[i + 1] - ts[i]
        for j in (i, i + 1):
            if (j, k) not in p["d"]:
                p["d"][(j, k)] = np.array(f(float(ts[j]), list(ys[j])), float)
        d0, d1 = p["d"][(i, k)], p["d"][(i + 1, k)]
        s = (t - ts[i]) / h
        y = (ys[i] * (1 + 2 * s) * (1 - s) ** 2 + h * d0 * s * (1 - s) ** 2 + ys[i + 1] * s * s * (3 - 2 * s) + h * d1 * s * s * (s - 1))
        return y, np.array(f(float(t), list(y)), float), p


def truth(motion: Motion, times: np.ndarray, x_m: float | None, elev: float) -> dict:
    """Noise-free readings at `times` (before t = 0 the rocket stands on the pad): specific force, plain acceleration, rates, pressure, position."""
    out = {k: np.zeros((len(times), 3)) for k in ("force", "accel", "rate", "position")}
    out["pressure"] = np.zeros(len(times))
    env = motion.parts[0]["built"].environment
    for n, t in enumerate(times):
        y, d, p = motion.at(float(max(t, motion.t0)))
        if t < motion.t0:                                       # on the pad
            d = np.zeros_like(d)
            y = np.concatenate([y[:3], np.zeros(3), y[6:10], np.zeros(3)])
        R = _rot(y[6:10])
        x_ref = float(p["built"].rocket.center_of_dry_mass_position)
        r = np.array([0.0, 0.0, x_ref - x_m]) if x_m is not None else np.zeros(3)
        w, dw = y[10:13], d[10:13]
        a = R.T @ d[3:6] + np.cross(dw, r) + np.cross(w, np.cross(w, r))
        g = float(env.gravity.get_value_opt(float(y[2])))
        out["accel"][n], out["force"][n], out["rate"][n] = a, a + R.T @ np.array([0.0, 0.0, g]), w
        z = float(y[2]) + float((R @ r)[2])
        out["pressure"][n] = float(env.pressure.get_value_opt(z))
        out["position"][n] = (y[0], y[1], z)
    # on the pad the rocket leans on the rail: gravity along the axis only
    pad = np.asarray(times) < motion.t0
    if pad.any():
        out["force"][pad, 0:2] = 0.0
    return out


# ----------------------------------------------------------------------------- the sensors

def _measure(true: np.ndarray, s: Sensor, rng: Any, sd: Any = None) -> np.ndarray:
    v = np.asarray(true, float)
    v = v + float(s.bias) + rng.normal(0.0, 1.0, v.shape) * (float(s.noise_sd) if sd is None else np.asarray(sd, float))
    if s.resolution > 0:
        v = np.round(v / float(s.resolution)) * float(s.resolution)
    if s.range_max is not None:
        v = np.clip(v, -float(s.range_max), float(s.range_max))
    return v


def times_of(motion: Motion, rate_hz: float, pad_s: float, until_s: float | None = None) -> np.ndarray:
    t1 = motion.t1 if until_s is None else min(motion.t1, until_s)
    a, b = math.ceil(-pad_s * rate_hz - 1e-9), math.floor(t1 * rate_hz + 1e-9)
    return np.arange(a, b + 1) / float(rate_hz)


def record(fl: Any, built: Any, cfg: Avionics, env_values: dict, until_s: float | None = None, after_s: float | None = None, motion: Any = None) -> dict:
    """{sensor: {"t": [...], "values": rows, "true": rows}} for the sensors that are on; `until_s` stops earlier than the landing with the same readings up to there (T30a), `after_s` leaves
    the earlier ones out, and the others are the same (T32a). `motion`: another path than that of `fl`, with the same methods."""
    from . import geodesy
    from .project_adapter import AdapterError
    motion = motion or Motion(fl, built)
    site = env_values["site"]
    elev = float(site["elevation_m"])
    on = [k for k in COLUMNS if getattr(cfg, k).enabled]
    if not on:
        raise AdapterError("NO_SENSOR", "no sensor is switched on", "the file would be empty", "switch on at least one sensor", "avionics")
    total = sum(((motion.t1 if until_s is None else min(motion.t1, until_s)) + cfg.pad_s) * getattr(cfg, k).rate_hz for k in on)
    if total > MAX_ROWS:
        raise AdapterError("TOO_MANY_SAMPLES", f"{total:,.0f} samples are more than {MAX_ROWS:,}", "the file would be too large to be useful",
                           "lower the sensors' rates", "avionics")
    out, seen = {}, {}
    for n, k in enumerate(COLUMNS):
        s = getattr(cfg, k)
        if not s.enabled:
            continue
        t = times_of(motion, s.rate_hz, cfg.pad_s, until_s)
        skip = 0 if after_s is None else int(np.searchsorted(t, after_s + 1e-9, side="right"))
        t = t[skip:]
        if s.rate_hz not in seen:
            seen[s.rate_hz] = truth(motion, t, cfg.position_m, elev)
        tr, rng = seen[s.rate_hz], np.random.default_rng([int(cfg.seed), n])
        if skip:
            rng.normal(0.0, 1.0, (skip, len(COLUMNS[k])))                    # the noise of a reading goes by its number
        if k == "gnss":
            pos = _measure(tr["position"], s, rng, [s.noise_sd, s.noise_sd, cfg.gnss.vertical_noise_sd])
            lat0, lon0 = site.get("latitude_deg"), site.get("longitude_deg")
            conv = lambda q: [(*geodesy.offset(float(lat0), float(lon0), float(e), float(nn)), float(z)) for e, nn, z in q]  # noqa: E731
            if lat0 is None or lon0 is None:
                raise AdapterError("NO_SITE_POSITION", "the launch site has no latitude and longitude", "a GNSS record needs them", "enter the site's position, or switch the GNSS off",
                                   "avionics.gnss")
            true, val = np.array(conv(tr["position"])), np.array(conv(pos))
        else:
            true = {"accelerometer": tr["force"], "gyroscope": tr["rate"], "barometer": tr["pressure"][:, None]}[k]
            val = _measure(true, s, rng)
        out[k] = {"t": t, "values": val, "true": true}
    return out


def to_csv(rec: dict, cfg: Avionics, title: str = "", marks: list[str] | tuple = ()) -> str:
    """One row per moment at which a sensor reads; a sensor without a reading there leaves its cells empty."""
    names = [k for k in COLUMNS if k in rec]
    rows: dict[float, dict] = {}
    for k in names:
        dg = DIGITS[k] if isinstance(DIGITS[k], tuple) else (DIGITS[k],) * len(COLUMNS[k])
        for t, v in zip(rec[k]["t"], rec[k]["values"]):
            rows.setdefault(round(float(t), 6), {})[k] = [f"{float(x):.{d}f}" for x, d in zip(v, dg)]
    head = [f"# {app_ref()['name']} avionics data: made from a simulated flight, not measured" + (f" ({title})" if title else ""),
            "# time_s counts from ignition; accelerometer in body axes (z towards the nose), +g at rest; heights above sea level",
            "# settings: " + json.dumps(cfg.model_dump(), sort_keys=True), *(f"# {m}" for m in marks)]                                   # T25 (FLT-16)
    out = [*head, ",".join(["time_s", *(c for k in names for c in COLUMNS[k])])]
    for t in sorted(rows):
        r = rows[t]
        out.append(",".join([f"{t:.6f}", *(c for k in names for c in r.get(k, [""] * len(COLUMNS[k])))]))
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------------- from a project

def flown(document: str, config: dict | None = None) -> dict:
    """The project's solved 6-DOF flight flown again, for its sensors: {project, values, cfg, env, flight, built, notes}."""
    from ..core import state
    from ..io import project_file
    from . import module as fm
    from .project_adapter import AdapterError
    p = project_file.loads(document)
    if state.status(p, "flight") != "solved":
        raise AdapterError("NOT_SOLVED", "the flight has no result that fits the project as it is now", "the sensors ride on a flown flight", "run the flight first", "flight")
    v = p.results["flight"].values
    if v.get("engine") != "6dof":
        raise AdapterError("NEEDS_6DOF", "sensor data needs a 6-DOF flight", "the 3-DOF point has no attitude, so nothing turns the sensors", "choose the 6-DOF engine and run the flight",
                           "flight.engine")
    inp = fm.FlightInputs.model_validate(p.modules["flight"].inputs)
    cfg = Avionics.model_validate(config) if config is not None else (inp.avionics or Avionics())
    env, notes = p.results["environment"].values, []
    if cfg.gnss.enabled and None in (env["site"].get("latitude_deg"), env["site"].get("longitude_deg")) and "gnss" not in (config or {}):
        cfg = cfg.model_copy(update={"gnss": cfg.gnss.model_copy(update={"enabled": False})})
        notes.append("The GNSS was left out: the launch site has no latitude and longitude.")
    fl, built, _ = fm.run_6dof(p.results["design"].values["design"], p.results["motor_library"].values, p.results["aero"].values, env, inp)
    return {"project": p, "values": v, "cfg": cfg, "env": env, "flight": fl, "built": built, "notes": notes}


def export(document: str, config: dict | None = None, title: str = "") -> dict:
    """FLT-21: fly the project's solved 6-DOF flight again and read the sensors along it (the stored result has no attitude rates at every
    step). {"text", "rows", "sha256", "sensors", "notes", "seed"}; the same project and seed give the same text."""
    import hashlib

    from ..plugins import marks_of
    f = flown(document, config)
    cfg = f["cfg"]
    rec = record(f["flight"], f["built"], cfg, f["env"])
    marks = marks_of(f["values"])
    text = to_csv(rec, cfg, title or f["project"].project.name, marks)
    return {"text": text, "rows": text.count("\n") - 4 - len(marks), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "seed": int(cfg.seed), "notes": f["notes"],
            "sensors": [{"id": k, "samples": len(r["t"]), "rate_hz": float(getattr(cfg, k).rate_hz)} for k, r in rec.items()]}
