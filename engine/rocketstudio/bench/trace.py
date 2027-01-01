"""The sensor readings of the simulated flight, one line per moment at which a sensor reads (the lines of FLT-21's file), and the events that the flight planned."""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..flight.atmosphere import _LAYERS, _P_BASE, GMR
from .settings import BITS, MAX_LINES_PER_S, SENSORS, BenchInputs, end_of, planned, rules_of

WIDTH = {"accelerometer": 3, "gyroscope": 3, "barometer": 1, "gnss": 3}


class BenchError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


@dataclass
class Trace:
    t: np.ndarray                                                  # flight time of each line, s; negative before ignition
    new: np.ndarray                                                # which sensors read in it (settings.BITS)
    values: dict[str, np.ndarray]                                  # per sensor: its last reading at every line; NaN before the first
    velocity: np.ndarray                                           # east, north, up at the lines with a GNSS reading, m/s, without noise
    rate_hz: float                                                 # of the fastest sensor
    planned: list[dict] = field(default_factory=list)
    curve: list[list[float]] = field(default_factory=list)         # [flight time, height above the ground]
    gnss_sd: tuple[float, float] = (1.0, 1.0)
    notes: list[str] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.t)

    @property
    def period_s(self) -> float:
        return 1.0 / self.rate_hz

    def samples(self, upto: int | None = None) -> dict[str, int]:
        new = self.new if upto is None else self.new[:upto]
        return {k: int(((new & BITS[k]) != 0).sum()) for k in SENSORS if k in self.values}

    def height_at(self, t: float) -> float | None:
        c = self.curve
        if not c:
            return None
        if t <= c[0][0]:
            return c[0][1]
        if t >= c[-1][0]:
            return c[-1][1]
        i = bisect.bisect_right(c, [t, float("inf")]) - 1
        (a, x), (b, y) = c[i], c[i + 1]
        return x + (y - x) * (t - a) / ((b - a) or 1.0)


def merge(rec: dict[str, dict]) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    """(moments, new-bits, readings held) of the sensors' own series."""
    keys = {k: np.round(np.asarray(r["t"], float), 6) for k, r in rec.items()}
    t = np.unique(np.concatenate(list(keys.values())))
    new, held = np.zeros(len(t), np.uint8), {}
    for k, own in keys.items():
        at = np.searchsorted(t, own)
        new[at] |= BITS[k]
        last = np.searchsorted(own, t, side="right") - 1                       # the reading in force at each line, -1 before the first
        v = np.asarray(rec[k]["values"], float).reshape(len(own), WIDTH[k])
        h = v[np.maximum(last, 0)] if len(own) else np.full((len(t), WIDTH[k]), np.nan)
        h[last < 0] = np.nan
        held[k] = h
    return t, new, held


def curve_of(values: dict, keep: int = 400) -> list[list[float]]:
    s = values.get("series") or {}
    pts = [[float(a), float(b)] for a, b in zip(s.get("t") or [], (s.get("vars") or {}).get("altitude") or []) if a is not None and b is not None]
    if len(pts) <= keep:
        return pts
    n = len(pts)                                                                # even in time, with the top kept
    want = {round(i * (n - 1) / (keep - 1)) for i in range(keep)} | {max(range(n), key=lambda i: pts[i][1])}
    return [pts[i] for i in sorted(want)]


def of_flight(document: str, inp: BenchInputs) -> Trace:
    """The project's flight flown again with its sensors on (FLT-21's own code), as far as the test goes."""
    from ..flight import avionics
    f = avionics.flown(document)
    events = planned(f["values"])
    cfg = f["cfg"].model_copy(update={"pad_s": inp.pad_s})
    on = [k for k in SENSORS if getattr(cfg, k).enabled]
    check_rate(max((getattr(cfg, k).rate_hz for k in on), default=0.0))
    rec = avionics.record(f["flight"], f["built"], cfg, f["env"], until_s=end_of(inp, events, rules_of(inp, events)))
    t, new, held = merge(rec)
    check_rate(per_second(t))
    vel = np.zeros((len(t), 3))
    if "gnss" in rec:
        motion = avionics.Motion(f["flight"], f["built"])
        for i in np.flatnonzero(new & BITS["gnss"]):
            if t[i] >= motion.t0:
                vel[i] = motion.at(float(t[i]))[0][3:6]
    return Trace(t=t, new=new, values=held, velocity=vel, rate_hz=max(float(getattr(cfg, k).rate_hz) for k in on), planned=events, curve=curve_of(f["values"]),
                 gnss_sd=(float(cfg.gnss.noise_sd), float(cfg.gnss.vertical_noise_sd)), notes=f["notes"])


def per_second(t: np.ndarray) -> float:
    """The most lines in one second."""
    if len(t) < 2:
        return float(len(t))
    return float((np.searchsorted(t, t + 1.0 - 1e-9) - np.arange(len(t))).max())


def check_rate(lines: float) -> None:
    if lines > MAX_LINES_PER_S:
        raise BenchError("TOO_FAST", f"{lines:,.0f} lines per second are more than the {MAX_LINES_PER_S:g} that this computer can send on time", "each reading leaves at its own moment",
                         "lower the sensors' rates, or give them rates that fall together", "sensors")


def pressure_altitude(p_Pa: Any) -> np.ndarray:
    """Height in the standard atmosphere at which the pressure is p (US 1976, geopotential m; flight.atmosphere's layers turned round)."""
    p = np.asarray(p_Pa, float)
    out = np.full(p.shape, np.nan)
    with np.errstate(all="ignore"):
        for i, ((h0, t0, lr), p0) in enumerate(zip(_LAYERS, _P_BASE)):
            top = _P_BASE[i + 1] if i + 1 < len(_P_BASE) else 0.0
            here = (p > top) & ((p <= p0) | (i == 0))
            h = h0 - t0 / GMR * np.log(p / p0) if lr == 0.0 else h0 + t0 / lr * ((p / p0) ** (-lr / GMR) - 1.0)
            out[here] = h[here]
    return out


def standard_temperature(p_Pa: Any) -> np.ndarray:
    """The standard atmosphere's temperature (K) where the pressure is p."""
    h = pressure_altitude(p_Pa)
    out = np.full(h.shape, np.nan)
    for i, (h0, t0, lr) in enumerate(_LAYERS):
        here = (h >= h0) | ((i == 0) & np.isfinite(h))
        out[here] = t0 + lr * (h[here] - h0)
    return out
