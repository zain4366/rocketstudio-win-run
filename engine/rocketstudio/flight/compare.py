"""FLT-13, UX-F7 (T23): flights laid over each other and over a real altimeter's log, with the difference against one of them.

A curve is {id, name, source: "run" | "log", t: [...], vars: {altitude, vz, speed, acceleration, mach, ...}} in SI; heights above the ground.
`overlay` puts every other curve on the reference's own times (linear between its samples, nothing outside its span) and gives, per variable,
the difference (curve less reference) with its largest value, its root mean square and when the largest is, and per curve the apogee, its time
and the highest speed. A curve compared with itself differs by exactly 0: its samples are used as they are.
`align` finds the seconds to add to a log's clock so that its height fits the reference's (rocketstudio.flight.logs.shift): an altimeter
starts its clock at launch detect, not at ignition.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

VARS = ("altitude", "vz", "speed", "acceleration", "mach", "dynamic_pressure", "stability_margin")
UNITS = {"altitude": "m", "vz": "m/s", "speed": "m/s", "acceleration": "m/s2", "mach": "1", "dynamic_pressure": "Pa", "stability_margin": "1"}
LOG_VARS = {"height_m": "altitude", "speed_m_s": "vz", "accel_axial_m_s2": "acceleration"}


class CompareError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def _arr(x: Any) -> np.ndarray:
    return np.array([math.nan if v is None else float(v) for v in x], float)


def curve_of_run(ident: str, name: str, series: dict) -> dict:
    v = series.get("vars") or {}
    return {"id": ident, "name": name, "source": "run", "t": list(series["t"]), "vars": {k: {"t": list(series["t"]), "v": list(v[k])} for k in VARS if k in v}}


def curve_of_log(ident: str, name: str, traces: dict, offset_s: float = 0.0) -> dict:
    """An imported log: each trace keeps its own times. Heights are the log's own (above its pad), without the samples no rocket could have
    reached (an ejection charge's pressure pulse; rocketstudio.flight.logs.spikes)."""
    from .logs import spikes
    out = {}
    for k, v in LOG_VARS.items():
        if k in traces:
            tr = traces[k]
            bad = spikes(tr) if k == "height_m" else set()
            if bad:
                traces = {**traces, k: {a: [x for i, x in enumerate(tr[a]) if i not in bad] for a in ("t", "v")}}
            out[v] = {"t": [float(t) + offset_s for t in traces[k]["t"]], "v": list(traces[k]["v"])}
    if not out:
        raise CompareError("NOTHING_TO_COMPARE", f"{name}: the log has no height, speed or acceleration", "", "import it with those columns mapped", "logs")
    return {"id": ident, "name": name, "source": "log", "vars": out}


def _key(c: dict) -> dict:
    """Apogee, its time and the highest speed of one curve."""
    out: dict[str, Any] = {"apogee_agl_m": None, "apogee_t_s": None, "max_speed_m_s": None}
    if "altitude" in c["vars"]:
        t, v = _arr(c["vars"]["altitude"]["t"]), _arr(c["vars"]["altitude"]["v"])
        if np.isfinite(v).any():
            i = int(np.nanargmax(v))
            out.update(apogee_agl_m=float(v[i]), apogee_t_s=float(t[i]))
    for k in ("speed", "vz"):
        if k in c["vars"] and np.isfinite(_arr(c["vars"][k]["v"])).any():
            out["max_speed_m_s"] = float(np.nanmax(_arr(c["vars"][k]["v"])))
            break
    return out


def _on(ref: dict, other: dict) -> np.ndarray:
    """`other`'s values on `ref`'s times; NaN outside its span."""
    t, x, y = _arr(ref["t"]), _arr(other["t"]), _arr(other["v"])
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    if len(x) == len(t) and np.array_equal(x, t):
        return y
    if len(x) < 2:
        return np.full_like(t, math.nan)
    return np.where((t >= x[0]) & (t <= x[-1]), np.interp(t, x, y), math.nan)


def overlay(curves: list[dict], reference: str | None = None, variables: list[str] | None = None) -> dict:
    if len(curves) < 2:
        raise CompareError("NEEDS_TWO", "choose at least two flights to compare", "", "tick another row or import a log", "items")
    ref = next((c for c in curves if c["id"] == reference), None) if reference else curves[0]
    if ref is None:
        raise CompareError("UNKNOWN_REFERENCE", "the reference is not among the chosen flights", "", "choose one of them", "reference")
    want = [v for v in (variables or VARS) if v in ref["vars"]]
    out: dict[str, Any] = {"reference": ref["id"], "variables": want, "units": {v: UNITS[v] for v in want}, "curves": [], "differences": []}
    base = _key(ref)
    for c in curves:
        k = _key(c)
        d = {a: (k[a] - base[a] if k[a] is not None and base[a] is not None else None) for a in k}
        out["curves"].append({"id": c["id"], "name": c["name"], "source": c["source"], "vars": {v: c["vars"][v] for v in VARS if v in c["vars"]}, "key": k, "key_difference": d})
        if c is ref:
            continue
        rows = {}
        for v in want:
            if v not in c["vars"]:
                continue
            r = ref["vars"][v]
            diff = _on(r, c["vars"][v]) - _arr(r["v"])
            ok = np.isfinite(diff)
            if not ok.any():
                continue
            i = int(np.nanargmax(np.abs(diff)))
            rows[v] = {"t": list(r["t"]), "v": [float(x) if math.isfinite(x) else None for x in diff], "max_abs": float(abs(diff[i])), "at_s": float(r["t"][i]),
                       "rms": float(np.sqrt(np.mean(diff[ok] ** 2))), "samples": int(ok.sum())}
        out["differences"].append({"id": c["id"], "vars": rows})
    return out


def align(ref: dict, log: dict, span_s: float = 10.0) -> dict:
    """Seconds to add to the log's clock, from the height (else the vertical speed) up to the reference's apogee and a little after: the
    descents differ too much to say anything about the clock."""
    from . import logs
    v = next((k for k in ("altitude", "vz") if k in ref["vars"] and k in log["vars"]), None)
    if v is None:
        raise CompareError("NO_COMMON_TRACE", "the log and the flight share no trace to line them up with", "", "enter the time offset by hand", "offset_s")
    top = _key(ref)["apogee_t_s"] or math.inf
    r = [(t, y) for t, y in zip(ref["vars"][v]["t"], ref["vars"][v]["v"]) if y is not None and t <= 1.2 * top]
    q = [(t, y) for t, y in zip(log["vars"][v]["t"], log["vars"][v]["v"]) if y is not None]
    if len(r) < 10 or len(q) < 10:
        raise CompareError("TOO_FEW_SAMPLES", "too few samples to line the two up", "", "enter the time offset by hand", "offset_s")
    try:
        dt, rms = logs.shift({"t": [a for a, _ in r], "v": [b for _, b in r]}, {"t": [a for a, _ in q], "v": [b for _, b in q]}, span_s)
    except logs.LogError as exc:
        raise CompareError(exc.code, exc.message, exc.why, "enter the time offset by hand", "offset_s") from None
    return {"offset_s": dt, "rms": rms, "variable": v}
