"""SOL-10 / MOT-02: RASP engine files (.eng), read and write.

Format (one or more motors per file)
    ; comment lines
    <designation> <diameter mm> <length mm> <delays> <propellant kg> <total kg> <manufacturer>
       <time s> <thrust N>
       ...
       <time s> 0.0
The curve starts at (0, 0) implicitly, so the first point has t > 0; the last point has zero
thrust. The classic RASP limit of 32 points is kept on export (`reduce_curve`), because older
readers stop there.

`read` returns plain data and never raises anything but MotorFileError (QA-02). `write` formats
numbers with fixed decimals so that export -> import -> export gives the same text.
"""

from __future__ import annotations

import math
import re
from typing import Any, Mapping, Sequence

from .errors import MotorFileError, decode

MAX_BYTES = 1_000_000
MAX_MOTORS = 64
MAX_POINTS = 2000
RASP_POINTS = 32
NAME_RE = re.compile(r"[^A-Za-z0-9._+\-/]")


def _clean(name: str, default: str) -> str:
    out = NAME_RE.sub("_", str(name or "").strip())[:32]
    return out or default


def _float(tok: str, what: str, line_no: int, lo: float | None = None, hi: float = 1e9) -> float:
    try:
        v = float(tok)
    except ValueError:
        raise MotorFileError("ENG_BAD_NUMBER", f"line {line_no}: {what} is not a number ({tok[:20]!r})") from None
    if not math.isfinite(v):
        raise MotorFileError("ENG_BAD_NUMBER", f"line {line_no}: {what} is not finite")
    if lo is not None and v < lo:
        raise MotorFileError("ENG_BAD_NUMBER", f"line {line_no}: {what} must not be below {lo:g}")
    if abs(v) > hi:
        raise MotorFileError("ENG_BAD_NUMBER", f"line {line_no}: {what} = {v:g} is not plausible (limit {hi:g})")
    return v


def read(data: bytes | str, strict: bool = True) -> list[dict[str, Any]]:
    """Motors of a RASP .eng file (SI units).

    strict=True (T8, the app's own files): the format as written above, nothing repaired.
    strict=False (T10, MOT-02: files from other programs and from ThrustCurve.org): the leniency of
    OpenRocket's RASP loader, each repair named in the motor's "repairs" list: text after ";" on a
    data line is a comment; a point at t = 0 is accepted (the curve then starts at its thrust); equal
    consecutive times (a step) are accepted; a zero-thrust point inside the curve does not end the
    motor (only the next header line or the end of the file does); a curve that does not end at zero
    thrust is closed by a zero point at its last time (adds no impulse)."""
    if not strict:
        return _read_lenient(data)
    text = decode(data, ".eng", MAX_BYTES)
    motors: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    comments: list[str] = []
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith(";"):
            if cur is None:
                comments.append(" ".join(line[1:].split())[:200].strip())
            continue
        tok = line.split()
        if cur is None:
            if len(tok) < 7:
                raise MotorFileError("ENG_BAD_HEADER", f"line {no}: a motor header needs 7 fields (designation, diameter, "
                                     f"length, delays, propellant mass, total mass, manufacturer); found {len(tok)}")
            if len(motors) >= MAX_MOTORS:
                raise MotorFileError("ENG_TOO_MANY", f"more than {MAX_MOTORS} motors in one file")
            dia, length = _float(tok[1], "diameter", no, 0.0, 1e5), _float(tok[2], "length", no, 0.0, 1e6)
            mp, mt = _float(tok[4], "propellant mass", no, 0.0, 1e7), _float(tok[5], "total mass", no, 0.0, 1e7)
            if dia <= 0 or length <= 0:
                raise MotorFileError("ENG_BAD_HEADER", f"line {no}: diameter and length must be positive")
            if mt < mp:
                raise MotorFileError("ENG_BAD_HEADER", f"line {no}: total mass is below the propellant mass")
            cur = {"designation": tok[0][:64], "diameter_m": dia / 1000.0, "length_m": length / 1000.0, "delays": tok[3][:64],
                   "propellant_mass_kg": mp, "total_mass_kg": mt, "manufacturer": " ".join(tok[6:])[:64],
                   "comments": comments[-20:], "points": []}
            comments = []
            continue
        if len(tok) < 2:
            raise MotorFileError("ENG_BAD_POINT", f"line {no}: a data line needs a time and a thrust")
        t, f = _float(tok[0], "time", no, 0.0, 1e5), _float(tok[1], "thrust", no, 0.0, 1e9)
        pts = cur["points"]
        if pts and t <= pts[-1][0]:
            raise MotorFileError("ENG_BAD_POINT", f"line {no}: times must increase")
        if not pts and t <= 0.0:
            raise MotorFileError("ENG_BAD_POINT", f"line {no}: the first point must be after t = 0")
        if len(pts) >= MAX_POINTS:
            raise MotorFileError("ENG_TOO_MANY", f"more than {MAX_POINTS} points in one motor")
        pts.append([t, f])
        if f == 0.0:
            motors.append(_finish(cur))
            cur = None
    if cur is not None:
        if not cur["points"]:
            raise MotorFileError("ENG_NO_DATA", f"motor {cur['designation']}: no thrust data")
        raise MotorFileError("ENG_NO_END", f"motor {cur['designation']}: the curve does not end with zero thrust")
    if not motors:
        raise MotorFileError("ENG_NO_MOTOR", "no motor found in the file")
    return motors


def _header(tok: list[str], no: int, comments: list[str]) -> dict[str, Any]:
    if len(tok) < 7:
        raise MotorFileError("ENG_BAD_HEADER", f"line {no}: a motor header needs 7 fields (designation, diameter, "
                             f"length, delays, propellant mass, total mass, manufacturer); found {len(tok)}")
    dia, length = _float(tok[1], "diameter", no, 0.0, 1e5), _float(tok[2], "length", no, 0.0, 1e6)
    mp, mt = _float(tok[4], "propellant mass", no, 0.0, 1e7), _float(tok[5], "total mass", no, 0.0, 1e7)
    if dia <= 0 or length <= 0:
        raise MotorFileError("ENG_BAD_HEADER", f"line {no}: diameter and length must be positive")
    if mt < mp:
        raise MotorFileError("ENG_BAD_HEADER", f"line {no}: total mass is below the propellant mass")
    return {"designation": tok[0][:64], "diameter_m": dia / 1000.0, "length_m": length / 1000.0, "delays": tok[3][:64],
            "propellant_mass_kg": mp, "total_mass_kg": mt, "manufacturer": " ".join(tok[6:])[:64],
            "comments": comments[-20:], "points": []}


def _is_number(tok: str) -> bool:
    try:
        float(tok)
        return True
    except ValueError:
        return False


def _read_lenient(data: bytes | str) -> list[dict[str, Any]]:
    """MOT-02 / QA-02: RASP files from other programs (see `read`, strict=False)."""
    text = decode(data, ".eng", MAX_BYTES)
    motors: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    comments: list[str] = []

    def close(m: dict[str, Any]) -> None:
        pts = m["points"]
        if len(motors) >= MAX_MOTORS:
            raise MotorFileError("ENG_TOO_MANY", f"more than {MAX_MOTORS} motors in one file")
        if not pts:
            raise MotorFileError("ENG_NO_DATA", f"motor {m['designation']}: no thrust data")
        if pts[-1][1] != 0.0:
            pts.append([pts[-1][0], 0.0])
            m["repairs"].append("the curve did not end at zero thrust: closed at its last time")
        motors.append(_finish(m))

    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.split(";", 1)[0].strip() if not raw.strip().startswith(";") else raw.strip()
        if not line:
            continue
        if line.startswith(";"):
            if len(comments) < 200:
                comments.append(" ".join(line[1:].split())[:200].strip())   # kept for the next header
            continue
        tok = line.split()
        if not _is_number(tok[0]):
            if cur is not None:
                close(cur)
            cur = _header(tok, no, comments)
            cur["repairs"] = []
            comments = []
            continue
        if cur is None:
            raise MotorFileError("ENG_BAD_HEADER", f"line {no}: data before any motor header")
        if len(tok) < 2:
            raise MotorFileError("ENG_BAD_POINT", f"line {no}: a data line needs a time and a thrust")
        t, f = _float(tok[0], "time", no, 0.0, 1e5), _float(tok[1], "thrust", no, 0.0, 1e9)
        pts = cur["points"]
        if pts and t < pts[-1][0]:
            raise MotorFileError("ENG_BAD_POINT", f"line {no}: times must not decrease")
        if pts and t == pts[-1][0] and "a step (two points at one time)" not in cur["repairs"]:
            cur["repairs"].append("a step (two points at one time)")
        if not pts and t == 0.0:
            if f == 0.0:
                cur["repairs"].append("an explicit (0, 0) point: kept as the origin")
                continue
            cur["repairs"].append("a first point at t = 0 with thrust: the curve starts at that thrust")
        if len(pts) >= MAX_POINTS:
            raise MotorFileError("ENG_TOO_MANY", f"more than {MAX_POINTS} points in one motor")
        pts.append([t, f])
    if cur is not None:
        close(cur)
    if not motors:
        raise MotorFileError("ENG_NO_MOTOR", "no motor found in the file")
    return motors


def _finish(m: dict[str, Any]) -> dict[str, Any]:
    if len(m["points"]) < 2:
        raise MotorFileError("ENG_NO_DATA", f"motor {m['designation']}: fewer than 2 data points")
    start = [] if m["points"][0][0] == 0.0 else [[0.0, 0.0]]
    t = [p[0] for p in start + m["points"]]
    f = [p[1] for p in start + m["points"]]
    m["total_impulse_Ns"] = sum(0.5 * (f[i + 1] + f[i]) * (t[i + 1] - t[i]) for i in range(len(t) - 1))
    m["burn_time_s"] = float(t[-1])
    m["peak_thrust_N"] = float(max(f))
    return m


def _interp(x: float, xs: list[float], ys: list[float]) -> float:
    """Linear interpolation on increasing xs (numpy.interp for points inside the range)."""
    lo, hi = 0, len(xs) - 1
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if xs[mid] <= x:
            lo = mid
        else:
            hi = mid
    return ys[lo] + (ys[hi] - ys[lo]) * (x - xs[lo]) / (xs[hi] - xs[lo])


def reduce_curve(t: Sequence[float], f: Sequence[float], n: int = RASP_POINTS) -> list[list[float]]:
    """At most n points (t > 0, last thrust 0) that follow the curve: points are added where
    the piecewise-linear curve through the kept points is furthest from the full one, weighted
    by the local time step. Plain Python (the T5 packages import no third-party library)."""
    try:
        t = [float(x) for x in t]
        f = [float(x) for x in f]
    except (TypeError, ValueError):
        raise MotorFileError("ENG_BAD_CURVE", "the thrust curve must be two lists of numbers") from None
    if len(t) != len(f) or len(t) < 2 or not all(math.isfinite(x) for x in t + f):
        raise MotorFileError("ENG_BAD_CURVE", "the thrust curve must be two equal lists of at least 2 finite numbers")
    if any(b < a for a, b in zip(t, t[1:])):
        raise MotorFileError("ENG_BAD_CURVE", "times must not decrease")
    tt, ff = [t[0]], [max(f[0], 0.0)]
    for a, b in zip(t[1:], f[1:]):
        if a > tt[-1]:
            tt.append(a)
            ff.append(max(b, 0.0))
    t, f = tt, ff
    if t[0] > 0:                                   # the implicit origin
        t, f = [0.0] + t, [0.0] + f
    if f[-1] != 0.0:                               # an explicit zero at the end
        t, f = t + [t[-1] + max(1e-3, 1e-3 * t[-1])], f + [0.0]
    m = len(t)
    w = [t[1] - t[0]] + [0.5 * (t[i + 1] - t[i - 1]) for i in range(1, m - 1)] + [t[-1] - t[-2]]
    keep = {0, m - 1, max(range(m), key=lambda i: (f[i], -i))}
    if f[0] > 0:                                   # a curve that starts at full thrust: keep its first step
        keep.add(1)
    while len(keep) - 1 < n and len(keep) < m:
        idx = sorted(keep)
        xs, ys = [t[i] for i in idx], [f[i] for i in idx]
        best, j = -1.0, 0
        for i in range(m):
            e = abs(f[i] - _interp(t[i], xs, ys)) * w[i]
            if e > best:
                best, j = e, i
        if best <= 0:
            break
        keep.add(j)
    pts = [[t[i], f[i]] for i in sorted(keep) if t[i] > 0]
    if f[0] > 0 and (not pts or pts[0][0] > 1e-3):
        pts.insert(0, [min(1e-3, 0.5 * pts[0][0]) if pts else 1e-3, f[0]])
        if len(pts) > n:
            pts.pop(1)
    pts[-1][1] = 0.0
    return pts


def write(motor: Mapping[str, Any]) -> str:
    """One motor as RASP .eng text. `motor`: designation, diameter_m, length_m, delays,
    propellant_mass_kg, total_mass_kg, manufacturer, points [[t, F], ...], comments [str]."""
    pts = [list(map(float, p)) for p in motor.get("points") or []]
    if len(pts) < 2 or pts[-1][1] != 0.0 or pts[0][0] <= 0.0:
        raise MotorFileError("ENG_BAD_CURVE", "an .eng curve needs at least 2 points, the first after t = 0 and the last "
                             "with zero thrust")
    lines = [f"; {' '.join(str(c).split())[:200].strip()}" for c in motor.get("comments") or []]
    lines.append("{} {:.2f} {:.1f} {} {:.4f} {:.4f} {}".format(
        _clean(motor.get("designation", ""), "Motor"), float(motor["diameter_m"]) * 1000.0, float(motor["length_m"]) * 1000.0,
        _clean(motor.get("delays", "P"), "P"), float(motor["propellant_mass_kg"]), float(motor["total_mass_kg"]),
        _clean(motor.get("manufacturer", ""), "Unknown")))
    last = -1.0
    for t, f in pts:
        ts = f"{t:.4f}"
        if float(ts) <= last:
            continue                                   # two points closer than the printed resolution
        last = float(ts)
        lines.append(f"   {ts} {f:.3f}")
    if not lines[-1].endswith(" 0.000"):
        lines.append(f"   {last + 0.0001:.4f} 0.000")
    return "\n".join(lines) + "\n;\n"
