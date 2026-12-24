"""MOT-03: numbers of a thrust curve, the class letter and the curves the pages draw.

Every number here is computed from the curve as the file gives it (with the implicit (0, 0) start of
the RASP convention), never taken from what a file or a catalogue states about itself; those stated
values are kept beside it for comparison. The class letter and designation come from
rocketstudio.units (the one implementation, T5).
"""

from __future__ import annotations

import math
from typing import Any, Sequence

from .. import units


def full(points: Sequence[Sequence[float]]) -> list[list[float]]:
    """The curve with its start: (0, 0) first unless the file starts at t = 0 itself."""
    pts = [[float(t), float(f)] for t, f in points]
    if not pts:
        return [[0.0, 0.0]]
    return pts if pts[0][0] == 0.0 else [[0.0, 0.0]] + pts


def impulse(points: Sequence[Sequence[float]]) -> float:
    """Total impulse in N s by the trapezoid rule over the full curve."""
    p = full(points)
    return math.fsum(0.5 * (p[i][1] + p[i + 1][1]) * (p[i + 1][0] - p[i][0]) for i in range(len(p) - 1))


def stats(points: Sequence[Sequence[float]]) -> dict[str, Any]:
    """Total impulse, burn time (last point), peak and average thrust, class and designation."""
    p = full(points)
    it = impulse(p)
    tb = p[-1][0]
    peak = max(f for _, f in p)
    avg = it / tb if tb > 0 else 0.0
    out = {"total_impulse_Ns": it, "burn_time_s": tb, "peak_thrust_N": peak, "average_thrust_N": avg, "points": len(p),
           "class": None, "designation": None}
    if it > 0 and avg > 0:
        try:
            out["class"] = units.motor_class(it)
            out["designation"] = units.motor_designation(it, avg)
        except units.UnitError:
            pass
    return out


def mini(points: Sequence[Sequence[float]], n: int = 24) -> list[list[float]]:
    """A sparkline: the curve sampled at n + 1 equal times (list rows, UX-ML2)."""
    p = full(points)
    tb = p[-1][0]
    if tb <= 0:
        return [[0.0, 0.0]]
    out = []
    j = 0
    for k in range(n + 1):
        t = tb * k / n
        while j < len(p) - 2 and p[j + 1][0] < t:
            j += 1
        (t0, f0), (t1, f1) = p[j], p[j + 1]
        f = f0 if t1 <= t0 else f0 + (f1 - f0) * (min(max(t, t0), t1) - t0) / (t1 - t0)
        out.append([round(t, 6), round(f, 4)])
    return out


def scaled(points: Sequence[Sequence[float]], count: int) -> list[list[float]]:
    """A cluster of `count` identical motors lit together: thrust times count."""
    return [[float(t), float(f) * count] for t, f in points]


def on_grid(curves: Sequence[Sequence[Sequence[float]]], max_points: int = 1200) -> dict[str, Any]:
    """Overlay of up to 6 curves on one time base (MOT-03, the Compare tab): the union of their
    times (thinned evenly when long), each curve linearly interpolated, zero after its end."""
    fulls = [full(c) for c in curves]
    ts = sorted({t for c in fulls for t, _ in c})
    if len(ts) > max_points:
        step = (len(ts) - 1) / (max_points - 1)
        ts = sorted({ts[round(k * step)] for k in range(max_points)})
    ys = []
    for c in fulls:
        y, j = [], 0
        for t in ts:
            if t > c[-1][0]:
                y.append(0.0)
                continue
            while j < len(c) - 2 and c[j + 1][0] < t:
                j += 1
            (t0, f0), (t1, f1) = c[j], c[min(j + 1, len(c) - 1)]
            y.append(f0 if t1 <= t0 else f0 + (f1 - f0) * (t - t0) / (t1 - t0))
        ys.append(y)
    return {"t_s": ts, "thrust_N": ys}


def parse_delays(text: str) -> dict[str, Any]:
    """Delays as a file lists them ("4-6-8", "4,6,8", "P", "0", "S-M-L"): numbers in s, plugged."""
    s = str(text or "").strip()
    nums: list[float] = []
    plugged = False
    other = False
    for tok in s.replace(",", "-").replace("/", "-").split("-"):
        tok = tok.strip()
        if not tok:
            continue
        if tok.upper() in ("P", "PLUGGED", "NONE"):
            plugged = True
            continue
        try:
            v = float(tok)
        except ValueError:
            other = True
            continue
        if math.isfinite(v) and v >= 0:
            nums.append(v)
    return {"seconds": sorted(set(nums)), "plugged": plugged, "unparsed": other}
