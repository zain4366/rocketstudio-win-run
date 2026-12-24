"""PRP-03: O/F and chamber-pressure sweeps, the optimum O/F and the Isp(O/F, pc) map.

A sweep is a list of (O/F, pc) points at one exit condition. Points are solved in chunks by a
runner: serially, by a process pool (`pool_runner`, the CLI and tests), or by the sidecar's engine
worker processes (rocketstudio.api.t7). Every point goes through the PRP-06 chain, so a sweep
works (as an estimate, and says so) when NASA CEA is not available.

Spec (SI):
  {"kind": "of" | "pc" | "map",
   "propellants": {"fuel": [...], "oxidizer": [...]}, "model": "shifting", "ambient_p_Pa": 101325.0,
   "eps": 20.0 | "pe_Pa": 101325.0, "options": {...},
   "of": {"min", "max", "n"} | {"values": [...]},         swept in "of" and "map"; one value in "pc"
   "pc_Pa": {"values": [...]} | {"min", "max", "n"},      curves in "of"; swept in "pc" and "map"
   "objective": "Isp_vac_s" | "Isp_sl_s" | "Isp_amb_s" | "cstar_m_s"}
Result: axes, one array per quantity [i_pc][i_of], the optimum O/F per pressure, the sources used,
and the points that failed (a failed point is null in the arrays, never a guessed number).
Standard library only.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import ideal

KINDS = ("of", "pc", "map")
QUANTITIES = ("Isp_vac_s", "Isp_amb_s", "Isp_sl_s", "cstar_m_s", "Tc_K", "gamma", "M_kg_mol")
OBJECTIVES = ("Isp_vac_s", "Isp_sl_s", "Isp_amb_s", "cstar_m_s")
MAX_POINTS = 6000
MAX_AXIS = 401
SEA_LEVEL_PA = 101325.0
CHUNK = 12                      # points per request to a worker (progress steps of ~0.1 s)


class SweepError(ValueError):
    def __init__(self, code: str, message: str, field: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.field, self.fix = code, message, field, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": "", "fix": self.fix, "field": self.field}


def _axis(a: Any, field: str, log: bool = False) -> list[float]:
    if isinstance(a, (int, float)) and not isinstance(a, bool):
        vals = [float(a)]
    elif isinstance(a, (list, tuple)):
        vals = [float(v) for v in a]                 # an already normalised axis
    elif isinstance(a, Mapping) and a.get("values") is not None:
        vals = [float(v) for v in a["values"]]
    elif isinstance(a, Mapping):
        try:
            lo, hi, n = float(a["min"]), float(a["max"]), int(a["n"])
        except (KeyError, TypeError, ValueError):
            raise SweepError("BAD_AXIS", f"{field} needs min, max and n (or values)", field=field) from None
        if n < 2 or not hi > lo:
            raise SweepError("BAD_AXIS", f"{field}: max must be above min and n at least 2", field=field)
        if log and lo > 0 and a.get("spacing", "linear") == "log":
            vals = [lo * (hi / lo) ** (i / (n - 1)) for i in range(n)]
        else:
            vals = [lo + (hi - lo) * i / (n - 1) for i in range(n)]
        vals[-1] = hi
    else:
        raise SweepError("BAD_AXIS", f"{field} must be a number, a list of values or min/max/n", field=field)
    if not vals or len(vals) > MAX_AXIS or any(not math.isfinite(v) for v in vals):
        raise SweepError("BAD_AXIS", f"{field} needs 1 to {MAX_AXIS} finite values", field=field)
    return vals


def normalise(spec: Mapping[str, Any]) -> dict:
    """Validated sweep spec with explicit axes; SweepError names the field."""
    kind = spec.get("kind")
    if kind not in KINDS:
        raise SweepError("BAD_KIND", "kind must be of, pc or map", field="kind")
    props = spec.get("propellants")
    if not isinstance(props, Mapping) or not props.get("fuel"):
        raise SweepError("BAD_PROPELLANTS", "propellants must be {fuel: [...], oxidizer: [...]}", field="propellants")
    eps, pe = spec.get("eps"), spec.get("pe_Pa")
    if (eps is None) == (pe is None):
        raise SweepError("EXIT_SPEC", "give exactly one of eps or pe_Pa", field="eps")
    ofs = _axis(spec.get("of"), "of")
    pcs = _axis(spec.get("pc_Pa"), "pc_Pa", log=True)
    if any(v < 0 for v in ofs) or any(v <= 0 for v in pcs):
        raise SweepError("BAD_AXIS", "O/F must be >= 0 and pc > 0", field="of")
    if kind == "of" and len(ofs) < 3:
        raise SweepError("BAD_AXIS", "an O/F sweep needs at least 3 mixture ratios", field="of")
    if kind == "pc" and (len(pcs) < 3 or len(ofs) != 1):
        raise SweepError("BAD_AXIS", "a pc sweep needs one O/F and at least 3 pressures", field="pc_Pa")
    if kind == "map" and (len(ofs) < 3 or len(pcs) < 3):
        raise SweepError("BAD_AXIS", "a map needs at least 3 x 3 points", field="of")
    if sorted(ofs) != ofs or sorted(pcs) != pcs or len(set(ofs)) != len(ofs) or len(set(pcs)) != len(pcs):
        raise SweepError("BAD_AXIS", "axis values must be increasing", field="of")
    if len(ofs) * len(pcs) > MAX_POINTS:
        raise SweepError("TOO_MANY_POINTS", f"{len(ofs) * len(pcs)} points; at most {MAX_POINTS}", field="of",
                         fix="use fewer steps")
    if pe is not None and not 0 < float(pe) < min(pcs):
        raise SweepError("BAD_PE", "exit pressure must be below every chamber pressure", field="pe_Pa")
    obj = spec.get("objective", "Isp_vac_s")
    if obj not in OBJECTIVES:
        raise SweepError("BAD_OBJECTIVE", f"objective must be one of {', '.join(OBJECTIVES)}", field="objective")
    model = spec.get("model", "shifting")
    if model not in ("shifting", "frozen_chamber", "frozen_throat"):
        raise SweepError("BAD_MODEL", "unknown flow model", field="model")
    return {"kind": kind, "propellants": {"fuel": list(props["fuel"]), "oxidizer": list(props.get("oxidizer") or [])},
            "model": model, "ambient_p_Pa": float(spec.get("ambient_p_Pa", SEA_LEVEL_PA)),
            "eps": None if eps is None else float(eps), "pe_Pa": None if pe is None else float(pe),
            "options": dict(spec.get("options") or {}), "of": ofs, "pc_Pa": pcs, "objective": obj}


def points(spec: Mapping[str, Any]) -> list[tuple[float, float]]:
    """(O/F, pc) pairs, pressure-major: all mixture ratios of the first pressure first."""
    return [(of, pc) for pc in spec["pc_Pa"] for of in spec["of"]]


def chunks(pts: Sequence, size: int = CHUNK) -> list[list]:
    return [list(pts[i:i + size]) for i in range(0, len(pts), size)]


def common(spec: Mapping[str, Any]) -> dict:
    return {k: spec[k] for k in ("propellants", "model", "ambient_p_Pa", "eps", "pe_Pa", "options")}


def solve_chunk(com: Mapping[str, Any], pts: Iterable[Sequence[float]], sources: Sequence[str] | None = None,
                custom: Mapping[str, Any] | None = None) -> list[dict]:
    """One row per point: the swept quantities and the source kind, or {"error": code, "message"}."""
    from . import sources as src
    rows = []
    for of, pc in pts:
        try:
            ev = src.evaluate(com["propellants"], float(of), float(pc), eps=com["eps"], pe_Pa=com["pe_Pa"],
                              model=com["model"], ambient_p_Pa=com["ambient_p_Pa"], options=com["options"],
                              sources=sources, custom=custom)
        except Exception as exc:  # noqa: BLE001 - a failed point is reported, the sweep goes on
            rows.append({"error": str(getattr(exc, "code", type(exc).__name__)), "message": str(exc)[:200]})
            continue
        v = ev.values
        isp_sl = (v["c_vac_m_s"] - SEA_LEVEL_PA * v["eps"] * v["cstar_m_s"] / float(pc)) / ideal.G0
        rows.append({"Isp_vac_s": v["Isp_vac_s"], "Isp_amb_s": v["Isp_amb_s"], "Isp_sl_s": isp_sl,
                     "cstar_m_s": v["cstar_m_s"], "Tc_K": v["Tc_K"], "gamma": v["gamma"], "M_kg_mol": v["M_kg_mol"],
                     "eps": v["eps"], "kind": ev.kind, "label": ev.label})
    return rows


def optimum(xs: Sequence[float], ys: Sequence[float | None]) -> dict | None:
    """Maximum of y(x): the best sample, refined by the vertex of the parabola through it and its
    two neighbours when it is not at an end of the range."""
    best = None
    for i, y in enumerate(ys):
        if y is not None and math.isfinite(y) and (best is None or y > ys[best]):
            best = i
    if best is None:
        return None
    out = {"index": best, "x": float(xs[best]), "y": float(ys[best]), "refined": False,
           "at_edge": best in (0, len(xs) - 1)}
    if not out["at_edge"] and ys[best - 1] is not None and ys[best + 1] is not None:
        x0, x1, x2 = xs[best - 1], xs[best], xs[best + 1]
        y0, y1, y2 = ys[best - 1], ys[best], ys[best + 1]
        d = (x0 - x1) * (x0 - x2) * (x1 - x2)
        a = (x2 * (y1 - y0) + x1 * (y0 - y2) + x0 * (y2 - y1)) / d
        b = (x2 * x2 * (y0 - y1) + x1 * x1 * (y2 - y0) + x0 * x0 * (y1 - y2)) / d
        if a < 0:
            xv = -b / (2 * a)
            if x0 <= xv <= x2:
                c = y1 - a * x1 * x1 - b * x1
                out.update(x=float(xv), y=float(a * xv * xv + b * xv + c), refined=True)
    return out


def band(xs: Sequence[float], ys: Sequence[float | None], y_max: float, rel_drop: float) -> list[float] | None:
    """[x_low, x_high] of the contiguous range around the maximum where y >= y_max (1 - rel_drop),
    with the crossings found by linear interpolation between samples."""
    lim = y_max * (1.0 - rel_drop)
    best = max((i for i, y in enumerate(ys) if y is not None), key=lambda i: ys[i], default=None)
    if best is None:
        return None
    lo = hi = best
    while lo > 0 and ys[lo - 1] is not None and ys[lo - 1] >= lim:
        lo -= 1
    while hi < len(xs) - 1 and ys[hi + 1] is not None and ys[hi + 1] >= lim:
        hi += 1
    x_lo, x_hi = float(xs[lo]), float(xs[hi])
    if lo > 0 and ys[lo - 1] is not None and ys[lo] != ys[lo - 1]:
        x_lo = xs[lo - 1] + (xs[lo] - xs[lo - 1]) * (lim - ys[lo - 1]) / (ys[lo] - ys[lo - 1])
    if hi < len(xs) - 1 and ys[hi + 1] is not None and ys[hi] != ys[hi + 1]:
        x_hi = xs[hi] + (xs[hi + 1] - xs[hi]) * (ys[hi] - lim) / (ys[hi] - ys[hi + 1])
    return [float(x_lo), float(x_hi)]


def assemble(spec: Mapping[str, Any], rows: Sequence[dict]) -> dict:
    """Sweep result from the rows of `points(spec)`, in that order."""
    ofs, pcs = spec["of"], spec["pc_Pa"]
    n_of = len(ofs)
    if len(rows) != n_of * len(pcs):
        raise SweepError("INCOMPLETE", f"{len(rows)} rows for {n_of * len(pcs)} points")
    data = {q: [[None] * n_of for _ in pcs] for q in QUANTITIES}
    failed, kinds, labels = [], {}, {}
    for k, row in enumerate(rows):
        j, i = divmod(k, n_of)
        if "error" in row:
            failed.append({"of": ofs[i], "pc_Pa": pcs[j], "code": row["error"], "message": row.get("message", "")})
            continue
        for q in QUANTITIES:
            data[q][j][i] = row[q]
        kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
        labels.setdefault(row["kind"], row.get("label", row["kind"]))
    obj = spec["objective"]
    opt = []
    if spec["kind"] in ("of", "map"):
        for j, pc in enumerate(pcs):
            o = optimum(ofs, data[obj][j])
            opt.append(None if o is None else {"pc_Pa": pc, "of": o["x"], "value": o["y"], "refined": o["refined"],
                                               "at_edge": o["at_edge"], "index": o["index"]})
    order = [k for k in ("cea", "table", "screening") if k in kinds]
    return {"kind": spec["kind"], "of": list(ofs), "pc_Pa": list(pcs), "objective": obj,
            "eps": spec["eps"], "pe_Pa": spec["pe_Pa"], "model": spec["model"], "ambient_p_Pa": spec["ambient_p_Pa"],
            "data": data, "optimum": opt, "points": len(rows), "failed": failed,
            "sources": [{"kind": k, "points": kinds[k], "label": labels[k],
                         "badge": None if k == "cea" else "ESTIMATE"} for k in order],
            "estimate": any(k != "cea" for k in kinds)}


Runner = Callable[[dict, list[list], Callable[[int, int], None] | None, Callable[[], bool] | None], list[dict]]


def serial_runner(sources: Sequence[str] | None = None, custom: Mapping[str, Any] | None = None) -> Runner:
    def run(com, chunk_list, progress=None, cancelled=None):
        rows: list[dict] = []
        total = sum(len(c) for c in chunk_list)
        for c in chunk_list:
            if cancelled is not None and cancelled():
                raise InterruptedError("sweep cancelled")
            rows.extend(solve_chunk(com, c, sources, custom))
            if progress is not None:
                progress(len(rows), total)
        return rows
    return run


def _pool_chunk(args):
    com, pts, sources, custom = args
    return solve_chunk(com, pts, sources, custom)


def pool_runner(processes: int, sources: Sequence[str] | None = None, custom: Mapping[str, Any] | None = None) -> Runner:
    """Process pool (spawned workers, each with its own NASA CEA): the CLI and the laptop checks.
    The sidecar uses its engine workers instead (rocketstudio.api.t7), which it can stop at once."""
    def run(com, chunk_list, progress=None, cancelled=None):
        import multiprocessing as mp
        total = sum(len(c) for c in chunk_list)
        out: list[list[dict] | None] = [None] * len(chunk_list)
        done = 0
        with mp.get_context("spawn").Pool(processes) as pool:
            jobs = [pool.apply_async(_pool_chunk, ((com, c, sources, custom),)) for c in chunk_list]
            for k, j in enumerate(jobs):
                while True:
                    if cancelled is not None and cancelled():
                        pool.terminate()
                        raise InterruptedError("sweep cancelled")
                    try:
                        out[k] = j.get(timeout=0.05)
                        break
                    except mp.TimeoutError:
                        continue
                done += len(chunk_list[k])
                if progress is not None:
                    progress(done, total)
        return [r for c in out for r in (c or [])]
    return run


def run(spec: Mapping[str, Any], runner: Runner | None = None, progress: Callable[[int, int], None] | None = None,
        cancelled: Callable[[], bool] | None = None, chunk: int = CHUNK) -> dict:
    """Validate, solve every point with `runner` (serial by default) and assemble the result."""
    s = normalise(spec)
    rows = (runner or serial_runner())(common(s), chunks(points(s), chunk), progress, cancelled)
    return assemble(s, rows)
