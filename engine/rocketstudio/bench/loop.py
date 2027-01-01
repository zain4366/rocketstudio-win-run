"""The board flies the rocket (T32a, ADR-037 decisions 11 to 14): a parachute opens when the board says so, and the rest of the flight and of its readings follow from that.

What is flown before a test starts (`prepare`): the project's flight, and the same flight with no parachute at all. The stream starts with the readings of the second one: what the board
sees when it does nothing. Each signal of the board opens its parachute after the parachute's own delay, at least REACT_S, and from there on the flight is worked out anew:

  a leg     a point with the rocket's dry mass under the open canopy, in the flight's own wind, air and gravity; the equations are those of RocketPy's flight under a parachute
            (canopy's air carried along, Earth's turning), so a board that does everything right lands where the project's flight lands. Runge-Kutta steps of at most STEP_S, shorter
            while the canopy brakes hard
  readings  the sensors' own model (flight.avionics) along the new path. The noise of a reading belongs to its number, so a reading that the new path leaves as it was is the same to the bit

Of two open parachutes the larger one counts, as in RocketPy, where the later one replaces the earlier (there it is always the larger).
Nothing here can fire anything: it listens to what the board says, as the bench always did."""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from . import mavlink, text
from .settings import BITS, SENSORS, BenchInputs, Rule
from .trace import WIDTH, Trace, check_rate, merge, per_second

REACT_S = 0.25                                                  # from the signal to the open canopy, at least: an ejection charge needs about that long, and the new flight is ready in it
STEP_S = 0.1
FIRST_S, CHUNK_S, LEAD_S = 0.5, 1.0, 4.0                        # readings made at once after a signal, then per helping, and how far ahead of the stream they are kept


@dataclass
class Chute:
    key: str                                                    # of its planned event
    id: str
    name: str
    cd_s: float
    radius: float
    height: float
    added_mass: float
    delay_s: float


@dataclass
class Base:
    """What stays the same from test to test."""
    motion: Any                                                 # of the flight without parachutes
    trace: Trace                                                # its readings, down to the ground, beside the planned flight's events and heights
    path: list[list[float]]                                     # [flight time, height above the ground] of it
    chutes: dict[str, Chute]                                    # by the key of the planned event
    cfg: Any                                                    # the sensors (flight.avionics.Avionics)
    env: dict
    burnout_s: float
    planned_landing: dict
    ballistic: dict                                             # the landing when the board does nothing


class Leg:
    """The way down under one canopy, worked out as far as it is asked for."""

    def __init__(self, t: float, y: np.ndarray, chute: Chute, part: dict):
        b = part["built"]
        self.chute, self.part, self.start = chute, part, float(t)
        e, self.mass = b.environment, float(b.rocket.dry_mass)
        self.rho, self.g, self.u, self.v, self.ground = e.density.get_value_opt, e.gravity.get_value_opt, e.wind_velocity_x.get_value_opt, e.wind_velocity_y.get_value_opt, float(e.elevation)
        _, self.wy, self.wz = (float(x) for x in e.earth_rotation_vector)
        self.carried = chute.added_mass * (2.0 / 3.0) * math.pi * chute.radius ** 2 * chute.height          # m3 of air that moves with the canopy
        self.attitude = [float(x) for x in y[6:10]]
        self.ts, self.ys = [float(t)], [[float(x) for x in y[:6]]]
        self.ds = [self._f(self.ys[0])]
        self.landed = False

    def _f(self, y: list[float]) -> list[float]:
        _, _, z, vx, vy, vz = y
        rho = self.rho(z)
        ax, ay = vx - self.u(z), vy - self.v(z)
        k = -0.5 * rho * self.chute.cd_s * math.sqrt(ax * ax + ay * ay + vz * vz)
        m = self.mass + self.carried * rho
        return [vx, vy, vz, k * ax / m - 2 * (vz * self.wy - vy * self.wz), k * ay / m - 2 * vx * self.wz, (k * vz - self.mass * self.g(z)) / m + 2 * vx * self.wy]

    def grow(self, until: float) -> None:
        while not self.landed and self.ts[-1] < until:
            t, y, d = self.ts[-1], self.ys[-1], self.ds[-1]
            brake = self.rho(y[2]) * self.chute.cd_s * math.sqrt((y[3] - self.u(y[2])) ** 2 + (y[4] - self.v(y[2])) ** 2 + y[5] ** 2) / self.mass
            h = min(STEP_S, 0.4 / brake if brake > 0 else STEP_S)
            add = lambda k, s: [a + s * b for a, b in zip(y, k)]  # noqa: E731
            k2 = self._f(add(d, h / 2))
            k3 = self._f(add(k2, h / 2))
            k4 = self._f(add(k3, h))
            n = [a + h / 6 * (p + 2 * q + 2 * r + s) for a, p, q, r, s in zip(y, d, k2, k3, k4)]
            self._add(t + h, n)
            if n[2] <= self.ground:
                lo, hi = t, t + h
                for _ in range(50):
                    mid = (lo + hi) / 2
                    lo, hi = (mid, hi) if self.at(mid)[0][2] > self.ground else (lo, mid)
                end = [float(x) for x in self.at(hi)[0][:6]]
                del self.ts[-1], self.ys[-1], self.ds[-1]
                self._add(float(hi), end)
                self.landed = True

    def _add(self, t: float, y: list[float]) -> None:
        self.ds.append(self._f(y))                                          # the time last: another thread may be reading
        self.ys.append(y)
        self.ts.append(t)

    def at(self, t: float) -> tuple[np.ndarray, np.ndarray, dict]:
        """(state, derivative, part) as flight.avionics.Motion gives them: under a canopy the axes stay as they were at its opening."""
        t = min(max(t, self.ts[0]), self.ts[-1])
        i = min(max(bisect.bisect_right(self.ts, t) - 1, 0), max(len(self.ts) - 2, 0))
        if len(self.ts) == 1:
            y = self.ys[0]
        else:
            h = self.ts[i + 1] - self.ts[i]
            s = (t - self.ts[i]) / h
            w = ((1 + 2 * s) * (1 - s) ** 2, h * s * (1 - s) ** 2, s * s * (3 - 2 * s), h * s * s * (s - 1))
            y = [w[0] * a + w[1] * b + w[2] * c + w[3] * d for a, b, c, d in zip(self.ys[i], self.ds[i], self.ys[i + 1], self.ds[i + 1])]
        d = self._f(y)
        return np.array([*y, *self.attitude, 0.0, 0.0, 0.0]), np.array([*d, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]), self.part


class BoardFlight:
    """One test's flight. It is a motion (flight.avionics.Motion) of its own: `at`, `t0`, `t1`, `parts`. `fire` and `extend` are called by one thread; the sending thread reads `trace` and
    `frames`, which only ever change after the lines that are out."""

    def __init__(self, base: Base, inp: BenchInputs, rules: list[Rule]):
        self.base, self.inp, b = base, inp, base.trace
        self.trace = Trace(t=b.t, new=b.new, values=dict(b.values), velocity=b.velocity, rate_hz=b.rate_hz, planned=b.planned, curve=b.curve, gnss_sd=b.gnss_sd, notes=list(b.notes))
        self.frames: list[bytes] = encode(self.trace, inp)
        self.parts, self.t0 = base.motion.parts, base.motion.t0
        self.legs: list[Leg] = []
        self.opened: list[dict] = []
        self.until, self.complete = float(b.t[-1]), True              # how far the readings reach, and whether that is the ground
        self.stop_at: float | None = None                              # where the stream may stop, once there is nothing left for the board to do
        self.watched = {r.event for r in rules if r.on and r.event in base.chutes}
        self.late_swaps = 0
        self.news = len(self.frames)                                  # the first line that is new since somebody asked

    # ------------------------------------------------------------------ the motion
    @property
    def t1(self) -> float:
        if not self.legs:
            return self.base.motion.t1
        return self.legs[-1].ts[-1] if self.legs[-1].landed else math.inf

    def at(self, t: float) -> tuple[np.ndarray, np.ndarray, dict]:
        for leg in reversed(self.legs):
            if t >= leg.start:
                return leg.at(t)
        return self.base.motion.at(t)

    def grow(self, until: float) -> None:
        if self.legs:
            self.legs[-1].grow(until)

    def height(self, t: float) -> float:
        """Above the ground, where the flight is worked out already."""
        return max(0.0, float(self.at(t)[0][2]) - float(self.parts[0]["built"].environment.elevation))

    # ------------------------------------------------------------------ what the board does
    def fire(self, key: str, signal_s: float, sent: int = 0) -> dict | None:
        """The board fired this event's parachute at `signal_s` (flight time at which the signal arrived); `sent`: lines that are out already. The row for the result, or None for an event
        without a parachute or one that was fired before."""
        chute = self.base.chutes.get(key)
        if chute is None or any(o["event"] == key for o in self.opened):
            return None
        row = {"event": key, "name": chute.name, "signal_s": float(signal_s), "open_s": None, "height_m": None, "speed_m_s": None, "what": "opened"}
        self.opened.append(row)
        if signal_s < self.t0:
            row["what"] = "on_pad"                                       # the charge is gone, and the rocket flies without it
            return self._left(row)
        at = float(signal_s) + max(REACT_S, chute.delay_s)
        if at < self.base.burnout_s:
            at, row["what"] = self.base.burnout_s, "burning"
        self.grow(at + STEP_S)
        if at >= self.t1:
            row["what"] = "too_late"
            return self._left(row)
        y, _, part = self.at(at)
        row.update(open_s=at, height_m=self.height(at), speed_m_s=float(np.linalg.norm(y[3:6])))
        over = self.legs[-1].chute if self.legs else None
        if over is not None and over.cd_s > chute.cd_s:
            chute = over                                                   # a small canopy beside a large one: the large one goes on
        self.legs.append(Leg(at, y, chute, part))
        keep = int(np.searchsorted(self.trace.t, at, side="right"))
        if keep < sent:
            keep, self.late_swaps = sent, self.late_swaps + 1
        self.until = min(self.until, max(at, float(self.trace.t[keep - 1])))
        self.complete = False
        self._cut(keep)
        self.extend(self.until + FIRST_S)
        return self._left(row)

    def _left(self, row: dict) -> dict:
        if self.watched <= {o["event"] for o in self.opened}:
            self.stop_at = max([o["open_s"] for o in self.opened if o["open_s"] is not None], default=row["signal_s"]) + self.inp.stop_after_s if self.inp.stop == "after_last" else None
        return row

    def _cut(self, keep: int) -> None:
        tr = self.trace
        self.news = min(self.news, keep)
        del self.frames[keep:]                                             # first the lines, then what they were made of: the sending thread looks at the lines
        tr.t, tr.new, tr.velocity, tr.values = tr.t[:keep], tr.new[:keep], tr.velocity[:keep], {k: v[:keep] for k, v in tr.values.items()}

    def extend(self, until: float) -> bool:
        """Readings along the flight as far as `until`; True when they reach the ground."""
        if self.complete:
            return True
        from ..flight import avionics
        self.grow(until)
        end = min(until, self.t1)
        rec = avionics.record(None, None, self.base.cfg, self.base.env, until_s=end, after_s=self.until, motion=self)
        self._append(*merge(rec), rec)
        self.until, self.complete = end, end >= self.t1
        return self.complete

    def _append(self, t: np.ndarray, new: np.ndarray, held: dict, rec: dict) -> None:
        if not len(t):
            return
        tr = self.trace
        line = len(tr)
        for k, v in held.items():                                          # a sensor that has not read since holds its last reading
            gone = np.isnan(v).all(axis=1)
            if line and gone.any():
                v[gone] = tr.values[k][-1]
        vel = np.zeros((len(t), 3))
        if "gnss" in rec:
            for i in np.flatnonzero(new & BITS["gnss"]):
                vel[i] = self.at(float(t[i]))[0][3:6]
        piece = Trace(t=t, new=new, values=held, velocity=vel, rate_hz=tr.rate_hz, gnss_sd=tr.gnss_sd)
        frames = encode(piece, self.inp, after=(tr, self.frames))
        tr.t, tr.new, tr.velocity = np.concatenate([tr.t, t]), np.concatenate([tr.new, new]), np.concatenate([tr.velocity, vel])
        tr.values = {k: np.concatenate([v, held.get(k, np.full((len(t), WIDTH[k]), np.nan))]) for k, v in tr.values.items()}
        self.frames += frames

    # ------------------------------------------------------------------ what came of it
    def landing(self) -> dict:
        if not self.legs:
            return dict(self.base.ballistic)
        self.grow(math.inf)
        y, t = self.legs[-1].ys[-1], float(self.legs[-1].ts[-1])
        return {"t_s": t, "x_m": y[0], "y_m": y[1], "distance_m": math.hypot(y[0], y[1]), "speed_m_s": math.sqrt(y[3] ** 2 + y[4] ** 2 + y[5] ** 2)}

    def curve(self, keep: int = 400) -> list[list[float]]:
        """[flight time, height above the ground] of the flight that came of it."""
        first = self.legs[0].start if self.legs else math.inf
        pts = [p for p in self.base.path if p[0] < first]
        level = float(self.parts[0]["built"].environment.elevation)
        for n, leg in enumerate(self.legs):
            stop = self.legs[n + 1].start if n + 1 < len(self.legs) else math.inf
            pts += [[t, max(0.0, y[2] - level)] for t, y in zip(leg.ts, leg.ys) if t < stop]
        step = max(1, math.ceil(len(pts) / keep))
        return pts if step == 1 else [*pts[:-1:step], pts[-1]]

    def result(self) -> dict:
        land = self.landing()
        return {"landing": land, "planned_landing": self.base.planned_landing, "opened": self.opened, "ballistic": not self.legs, "curve": self.curve(), "late_swaps": self.late_swaps,
                "never": [c.name for k, c in self.base.chutes.items() if not any(o["event"] == k and o["open_s"] is not None for o in self.opened)]}


def encode(trace: Trace, inp: BenchInputs, after: tuple[Trace, list[bytes]] | None = None) -> list[bytes]:
    """The trace's lines; `after`: the stream so far, whose clock and numbers go on."""
    if after is None or not len(after[0]):
        return mavlink.encode(trace, inp.mavlink) if inp.format == "mavlink" else text.encode(trace, inp.text)
    so_far, frames = after
    t0 = float(so_far.t[0])
    if inp.format == "mavlink":
        return mavlink.encode(trace, inp.mavlink, t0=t0, seq=mavlink.last_number(frames[-1]) + 1, second=int(round((float(so_far.t[-1]) - t0) * 1e6) // 1_000_000))
    return text.encode(trace, inp.text, t0=t0, line=len(so_far))


# ----------------------------------------------------------------------------- from a project

def chutes_of(events: list[dict], built: Any, names: dict[str, str]) -> dict[str, Chute]:
    """The parachutes that the planned flight opened, by the key of their event."""
    by = {p.name: p for p in built.rocket.parachutes}
    return {e["key"]: Chute(e["key"], e["device"], names.get(e["device"]) or e["label"], float(p.cd_s), float(p.radius), float(p.height), float(p.added_mass_coefficient), float(p.lag))
            for e in events if (p := by.get(e.get("device"))) is not None}


def prepare(document: str, inp: BenchInputs) -> Base:
    """The project's flight and the flight without parachutes, with the readings of the second one down to the ground."""
    from ..flight import avionics
    from ..flight import module as fm
    from ..flight.project_adapter import Variant
    from .settings import planned
    from .trace import curve_of
    f = avionics.flown(document)
    p, v, env = f["project"], f["values"], f["env"]
    events = planned(v)
    fi = fm.FlightInputs.model_validate(p.modules["flight"].inputs)
    fl, built, _ = fm.run_6dof(p.results["design"].values["design"], p.results["motor_library"].values, p.results["aero"].values, env, fi, Variant(devices=[]))
    motion = avionics.Motion(fl, built)
    cfg = f["cfg"].model_copy(update={"pad_s": inp.pad_s})
    on = [k for k in SENSORS if getattr(cfg, k).enabled]
    check_rate(max((getattr(cfg, k).rate_hz for k in on), default=0.0))
    rec = avionics.record(fl, built, cfg, env, motion=motion)
    t, new, held = merge(rec)
    check_rate(per_second(t))
    vel = np.zeros((len(t), 3))
    if "gnss" in rec:
        for i in np.flatnonzero(new & BITS["gnss"]):
            if t[i] >= motion.t0:
                vel[i] = motion.at(float(t[i]))[0][3:6]
    down, land = fm.impact_6dof(fl, built), v.get("landing") or {}
    level = float(built.environment.elevation)
    path = {"series": {"t": [float(x[0]) for x in fl.solution], "vars": {"altitude": [max(0.0, float(x[3]) - level) for x in fl.solution]}}}
    trace = Trace(t=t, new=new, values=held, velocity=vel, rate_hz=max(float(getattr(cfg, k).rate_hz) for k in on), planned=events, curve=curve_of(v),
                  gnss_sd=(float(cfg.gnss.noise_sd), float(cfg.gnss.vertical_noise_sd)), notes=f["notes"])
    return Base(motion=motion, trace=trace, path=curve_of(path), chutes=chutes_of(events, avionics.Motion(f["flight"], f["built"]).parts[-1]["built"], {d["id"]: d["name"] for d in v.get("deployments") or []}), cfg=cfg, env=env,
                burnout_s=float((built.info or {}).get("last_burnout_s") or built.motor.burn_out_time),
                planned_landing={"t_s": land.get("t_s"), "x_m": land.get("x_m"), "y_m": land.get("y_m"), "distance_m": land.get("distance_m"), "speed_m_s": land.get("impact_speed_m_s")},
                ballistic={"t_s": down["landing_t_s"], "x_m": down["impact_m"][0], "y_m": down["impact_m"][1], "distance_m": down["distance_m"], "speed_m_s": down["impact_speed_m_s"]})
