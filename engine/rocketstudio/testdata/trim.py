"""TST-09: trim a measured thrust curve and reduce it to a motor file's point budget (PLAN 8.4 row; ADR-020).

Trim rule (stated; verify_T20 R3 re-computes it from the raw file):
  1. negative thrust is set to 0; samples whose time does not increase are dropped; a RASP curve that starts after t = 0 gets the
     file format's implicit origin (0, 0) (the caller says so: `rasp_origin`);
  2. the threshold is `fraction` (default 5 %, TST-02's burn-detection default) of the curve's peak;
  3. start = the first rise through the threshold, end = the last fall through it after the peak, both interpolated linearly
     between the samples around the crossing (a curve already above the threshold at its first or last sample starts or ends
     there);
  4. trimmed curve, time from the start: (0, F_thr), every sample strictly between start and end, (end - start, F_thr), then
     (end - start + one median sample interval, 0): the motor stops over one sample. Ignition noise before the start and the
     low tail after the end are cut.

Reduction (default 32 points, the RASP convention): the first point, the peak sample and the final zero are always kept; points
are added where the piecewise-linear curve through the kept points is furthest from the trimmed curve (weighted by the local
sample spacing) until the budget is used. The curve is then written as a motor file writes it: the implicit origin (0, 0), the
first point moved to a small time > 0. Last, the thrust of every kept point except the peak and the final zero is scaled by one
factor k so the trapezoid impulse of the written curve equals the trimmed curve's (a point that would pass the peak is held at
the peak). The peak sample and its instant are therefore exact; the impulse is exact to round-off; the shape error is reported.

Plain numpy; no network, no file access (the callers read and write files).
"""

from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np

from .errors import TestDataError

FRACTION_DEFAULT = 0.05
MAX_POINTS_DEFAULT = 32
MAX_POINTS_RANGE = (4, 1000)
FRACTION_RANGE = (0.001, 0.5)
RULE_TEXT = ("trim at {pct:g} % of the peak (first rise and last fall, interpolated), zero one sample after the end; "
             "reduced to at most {n} points, peak kept, impulse kept by one scale factor (TST-09)")


def _clean(t: Sequence[float], f: Sequence[float], rasp_origin: bool) -> tuple[np.ndarray, np.ndarray]:
    try:
        tt = np.asarray([float(x) for x in t], dtype=float)
        ff = np.asarray([float(x) for x in f], dtype=float)
    except (TypeError, ValueError):
        raise TestDataError("BAD_CURVE", "the thrust curve must be two lists of numbers", field="curve") from None
    if tt.size != ff.size or tt.size < 2 or not (np.all(np.isfinite(tt)) and np.all(np.isfinite(ff))):
        raise TestDataError("BAD_CURVE", "the thrust curve must be two equal lists of at least 2 finite numbers", field="curve")
    keep = [0]
    for i in range(1, tt.size):
        if tt[i] > tt[keep[-1]]:
            keep.append(i)
    tt, ff = tt[keep], np.maximum(ff[keep], 0.0)
    if rasp_origin and tt[0] > 0:
        tt, ff = np.concatenate(([0.0], tt)), np.concatenate(([0.0], ff))
    if tt.size < 2:
        raise TestDataError("BAD_CURVE", "the thrust curve needs at least 2 increasing times", field="curve")
    return tt, ff


def trim(t: Sequence[float], f: Sequence[float], fraction: float = FRACTION_DEFAULT, rasp_origin: bool = False) -> dict[str, Any]:
    """The stated trim rule. Returns the trimmed curve (time from the start) and the crossing instants in the input's clock."""
    if not (FRACTION_RANGE[0] <= fraction <= FRACTION_RANGE[1]):
        raise TestDataError("BAD_TRIM", f"the trim fraction must be {FRACTION_RANGE[0]:g} to {FRACTION_RANGE[1]:g} of the peak",
                            field="export.trim_fraction")
    tt, ff = _clean(t, f, rasp_origin)
    pk = float(ff.max())
    if not pk > 0:
        raise TestDataError("NO_THRUST", "the curve has no positive thrust to trim", field="curve")
    thr = fraction * pk
    ip = int(np.argmax(ff))
    i0 = int(np.argmax(ff[:ip + 1] >= thr))
    start = float(tt[0]) if i0 == 0 else float(tt[i0 - 1] + (thr - ff[i0 - 1]) * (tt[i0] - tt[i0 - 1]) / (ff[i0] - ff[i0 - 1]))
    above = np.nonzero(ff[ip:] >= thr)[0]
    i1 = ip + int(above[-1])
    end = float(tt[-1]) if i1 == tt.size - 1 else float(tt[i1] + (ff[i1] - thr) * (tt[i1 + 1] - tt[i1]) / (ff[i1] - ff[i1 + 1]))
    dt = float(np.median(np.diff(tt)))
    inside = (tt > start) & (tt < end)
    f_start = float(ff[0]) if i0 == 0 else thr
    f_end = float(ff[-1]) if i1 == tt.size - 1 else thr
    t_tr = np.concatenate(([0.0], tt[inside] - start, [end - start, end - start + dt]))
    f_tr = np.concatenate(([f_start], ff[inside], [f_end, 0.0]))
    # an inside sample exactly at a crossing instant would repeat a time: drop the repeat
    ok = np.concatenate(([True], np.diff(t_tr) > 0))
    t_tr, f_tr = t_tr[ok], f_tr[ok]
    return {"t_s": t_tr.tolist(), "thrust_N": f_tr.tolist(), "start_s": start, "end_s": end, "peak_N": pk, "threshold_N": thr,
            "fraction": fraction, "sample_interval_s": dt, "points_in": int(tt.size), "points": int(t_tr.size),
            "cut_before": int(np.count_nonzero(tt < start)), "cut_after": int(np.count_nonzero(tt > end)),
            "impulse_Ns": _impulse(t_tr, f_tr)}


def _impulse(t: np.ndarray, f: np.ndarray) -> float:
    return float(np.sum(0.5 * (f[1:] + f[:-1]) * np.diff(t)))


def _written(t: np.ndarray, f: np.ndarray, idx: list[int]) -> tuple[np.ndarray, np.ndarray]:
    """The kept points as a RASP/RockSim file holds them: implicit origin (0, 0), first explicit time > 0."""
    xs, ys = t[idx].copy(), f[idx].copy()
    if xs[0] <= 0:
        nxt = xs[1] if xs.size > 1 else 1e-3
        xs[0] = min(1e-3, 0.5 * nxt)
    return np.concatenate(([0.0], xs)), np.concatenate(([0.0], ys))


def reduce_points(t_s: Sequence[float], thrust_N: Sequence[float], max_points: int = MAX_POINTS_DEFAULT) -> dict[str, Any]:
    """At most max_points points (the trimmed curve's last point a zero), peak kept, impulse kept (see the module text)."""
    if isinstance(max_points, bool) or not isinstance(max_points, int) or not MAX_POINTS_RANGE[0] <= max_points <= MAX_POINTS_RANGE[1]:
        raise TestDataError("BAD_TRIM", f"the point budget must be a whole number {MAX_POINTS_RANGE[0]} to {MAX_POINTS_RANGE[1]}",
                            field="export.max_points")
    t = np.asarray(t_s, dtype=float)
    f = np.asarray(thrust_N, dtype=float)
    m = t.size
    if m < 3 or f[-1] != 0.0:
        raise TestDataError("BAD_CURVE", "reduce a trimmed curve (at least 3 points, the last one a zero)", field="curve")
    target = _impulse(t, f)
    ip = int(np.argmax(f))
    keep = sorted({0, ip, m - 1})
    w = np.empty(m)
    w[0], w[-1] = t[1] - t[0], t[-1] - t[-2]
    w[1:-1] = 0.5 * (t[2:] - t[:-2])
    while len(keep) < min(max_points, m):
        err = np.abs(f - np.interp(t, t[keep], f[keep])) * w
        err[keep] = -1.0
        j = int(np.argmax(err))
        if err[j] <= 0:
            break
        keep = sorted(set(keep) | {j})
    # shape error before the impulse scale (what the reduction alone costs)
    shape = float(np.max(np.abs(f - np.interp(t, t[keep], f[keep])))) if m else 0.0
    xs, ys = _written(t, f, keep)
    pk = float(f[ip])
    # one scale factor on the free points (not the origin, the peak or the final zero) so the written impulse equals the target
    free = np.ones(xs.size, dtype=bool)
    free[0] = free[-1] = False
    free[1 + keep.index(ip)] = False
    c = np.zeros(xs.size)
    c[1:-1] = 0.5 * (xs[2:] - xs[:-2])
    c[-1] = 0.5 * (xs[-1] - xs[-2])
    k = 1.0
    for _ in range(len(keep) + 1):
        i_free = float(np.sum(ys[free] * c[free]))
        i_fix = float(np.sum(ys[~free] * c[~free]))
        if i_free <= 0:
            break
        k = (target - i_fix) / i_free
        over = free & (ys * k > pk)
        if not over.any():
            ys[free] *= k
            break
        ys[over] = pk
        free &= ~over
    else:
        k = math.nan
    pts = [[float(a), float(b)] for a, b in zip(xs[1:], ys[1:])]
    return {"points": pts, "count": len(pts), "max_points": max_points, "scale": float(k), "shape_error_N": shape,
            "impulse_trimmed_Ns": target, "impulse_reduced_Ns": _impulse(xs, ys), "peak_trimmed_N": pk,
            "peak_reduced_N": float(ys.max()), "peak_time_s": float(xs[1 + keep.index(ip)])}


def trim_reduce(t: Sequence[float], f: Sequence[float], fraction: float = FRACTION_DEFAULT, max_points: int = MAX_POINTS_DEFAULT,
                rasp_origin: bool = False) -> dict[str, Any]:
    tr = trim(t, f, fraction, rasp_origin)
    rd = reduce_points(tr["t_s"], tr["thrust_N"], max_points)
    rel_i = abs(rd["impulse_reduced_Ns"] - rd["impulse_trimmed_Ns"]) / rd["impulse_trimmed_Ns"] if rd["impulse_trimmed_Ns"] > 0 else math.nan
    rel_p = abs(rd["peak_reduced_N"] - rd["peak_trimmed_N"]) / rd["peak_trimmed_N"]
    return {"trimmed": tr, "reduced": rd, "impulse_rel": rel_i, "peak_rel": rel_p,
            "rule": RULE_TEXT.format(pct=100.0 * fraction, n=max_points)}


def mass_cg(points: Sequence[Sequence[float]], hardware: dict[str, Any]) -> dict[str, Any]:
    """Propellant mass and motor CG at each written point (and at t = 0), for the .rse CG curve.

    Propellant falls in proportion to the impulse delivered (the usual assumption for a measured curve). CG from the motor's
    forward end: (m_dry x_dry + m_p(t) x_p(t)) / (m_dry + m_p(t)); x_dry = dry_cg_m, x_p moves linearly with the burned fraction
    from propellant_cg_start_m to propellant_cg_end_m. Each defaults to half the motor length (said in `cg_from`)."""
    L = float(hardware["length_m"])
    mp = float(hardware["propellant_mass_kg"])
    md = float(hardware.get("dry_mass_kg") or 0.0)
    given = {k: hardware.get(k) for k in ("dry_cg_m", "propellant_cg_start_m", "propellant_cg_end_m")}
    for k, v in given.items():
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.0 <= v <= L):
            raise TestDataError("BAD_EXPORT", f"{k} must be between 0 and the motor length (from the forward end)", field=f"export.{k}")
    xd = float(given["dry_cg_m"]) if given["dry_cg_m"] is not None else 0.5 * L
    x0 = float(given["propellant_cg_start_m"]) if given["propellant_cg_start_m"] is not None else 0.5 * L
    x1 = float(given["propellant_cg_end_m"]) if given["propellant_cg_end_m"] is not None else x0
    xs = np.concatenate(([0.0], [p[0] for p in points]))
    ys = np.concatenate(([0.0], [p[1] for p in points]))
    cum = np.concatenate(([0.0], np.cumsum(0.5 * (ys[1:] + ys[:-1]) * np.diff(xs))))
    frac = cum / cum[-1] if cum[-1] > 0 else np.zeros_like(cum)
    m = mp * (1.0 - frac)
    xp = x0 + (x1 - x0) * frac
    tot = md + m
    cg = np.where(tot > 0, (md * xd + m * xp) / np.where(tot > 0, tot, 1.0), xd)
    missing = [k for k, v in given.items() if v is None]
    return {"mass_kg": m[1:].tolist(), "cg_m": cg[1:].tolist(), "mass0_kg": float(m[0]), "cg0_m": float(cg[0]),
            "cg_from": "entered" if not missing else f"half the motor length for {', '.join(missing)} (not entered)"}
