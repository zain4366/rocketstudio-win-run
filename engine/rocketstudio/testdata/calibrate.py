"""TST-04, TST-07 (UX-TD3): calibration of the design model to a test, every parameter with its standard error and confidence
interval, ready for Monte Carlo (MC-06).

Method (ADR-020 decision 5): weighted nonlinear least squares (scipy.optimize.least_squares, trust region) of the model's Pc and
thrust against the processed record inside the burn, the first and last EDGE_FRACTION of the burn left out (ignition transient
and tail-off are not in a quasi-steady model). Each channel is weighted by its noise sigma (from the record's first
differences). The ignition instant is a nuisance parameter fitted with the others (the threshold crossing is up to one sample off
the model's t = 0). For the hybrid a measured fuel mass (weighed before and after) adds one residual with its own sigma.
The rate parameter is fitted as ln(r_ref), r_ref = a X_ref^n (X_ref the mean Pc or the initial Gox), which decorrelates a and n;
a and its standard error follow by the delta method.
Uncertainty: covariance = s^2 (J^T J)^-1 with s^2 = SSR / (N - p); interval = value +/- t(1 - (1 - level)/2, N - p) x standard
error. Stored per parameter: id, value, std_error, ci_low, ci_high, level, unit, method, points, dof, initial.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np

from . import models
from .errors import TestDataError
from .process import Prepared

LEVEL = 0.95
EDGE_FRACTION = 0.03
MAX_FIT_POINTS = 20000
METHOD = "weighted least squares (trust region), covariance s^2 (J^T J)^-1, Student t interval"


def _sigma(y: np.ndarray, sigma: float) -> float:
    scale = float(np.max(np.abs(y))) if len(y) else 1.0
    return max(float(sigma), 1e-9 * max(scale, 1e-30))


def fit_window(p: Prepared, edge: float = EDGE_FRACTION) -> np.ndarray:
    tb = p.end_s - p.start_s
    m = (p.t >= p.start_s + edge * tb) & (p.t <= p.end_s - edge * tb)
    idx = np.nonzero(m)[0]
    if len(idx) > MAX_FIT_POINTS:
        idx = idx[:: int(math.ceil(len(idx) / MAX_FIT_POINTS))]
    return idx


def initial(model: str, p: Prepared, f: Mapping[str, float], reduction: Mapping[str, Any] | None, given: Mapping[str, Any] | None) -> dict[str, float]:
    g = dict(given or {})
    k = (reduction or {}).get("kpis") or {}
    out: dict[str, float] = {}
    cs = (k.get("cstar_m_s") or {}).get("value")
    cf = (k.get("cf") or {}).get("value")
    out["eta_cstar"] = float(g.get("eta_cstar") or (cs / f["cstar_m_s"] if cs else 1.0))
    out["eta_cf"] = float(g.get("eta_cf") or (cf / f["cf"] if cf else 1.0))
    tb = p.end_s - p.start_s
    if model == "solid_bates":
        out["n"] = float(g.get("n") or 0.35)
        if g.get("a"):
            out["a"] = float(g["a"])
        else:
            web = min(0.5 * (f["outer_diameter_m"] - f["core_diameter_m"]), 0.5 * f["segment_length_m"])
            pc = p.processed.get("pc")
            pm = float(np.mean(pc[fit_window(p)])) if pc is not None else 5e6
            out["a"] = (web / tb) / pm ** out["n"]
    else:
        out["n"] = float(g.get("n") or 0.5)
        if g.get("a"):
            out["a"] = float(g["a"])
        else:
            R0, L, rho = 0.5 * f["port_diameter_m"], f["length_m"], f["fuel_density_kg_m3"]
            mf = f.get("fuel_mass_kg")
            Rend = math.sqrt(R0 * R0 + mf / (rho * math.pi * L)) if mf else 1.5 * R0
            G0 = _mean_mox(p, f) / (math.pi * R0 * R0)
            out["a"] = ((Rend - R0) / tb) / G0 ** out["n"]
    return out


def _mean_mox(p: Prepared, f: Mapping[str, float]) -> float:
    if "mdot_ox" in p.processed:
        return float(np.mean(p.processed["mdot_ox"][fit_window(p)]))
    if "mdot_ox_kg_s" in f:
        return f["mdot_ox_kg_s"]
    raise TestDataError("NO_OXIDIZER_FLOW", "the hybrid model needs the oxidizer flow: map it, or enter a constant flow", field="fixed.mdot_ox_kg_s")


def calibrate(p: Prepared, model: str, fixed: Mapping[str, Any], init: Mapping[str, Any] | None = None,
              free: tuple[str, ...] | list[str] | None = None, reduction: Mapping[str, Any] | None = None,
              level: float = LEVEL, fuel_mass: Mapping[str, Any] | None = None) -> dict[str, Any]:
    from scipy.optimize import least_squares
    from scipy.stats import t as student_t
    f = models.check_fixed(model, fixed)
    fm = dict(fuel_mass or {})
    if fm.get("kg"):
        f["fuel_mass_kg"] = float(fm["kg"])
    free = tuple(free or models.PARAMS)
    bad = [x for x in free if x not in models.PARAMS]
    if bad or not free:
        raise TestDataError("BAD_FREE", f"free parameters must be among {', '.join(models.PARAMS)}", field="free")
    if not (0.5 < level < 1.0):
        raise TestDataError("BAD_LEVEL", "the confidence level must be between 0.5 and 1", field="level")
    chans = [q for q in ("pc", "thrust") if q in p.processed]
    if not chans:
        raise TestDataError("NO_CHANNEL", "calibration needs chamber pressure or thrust", field="channels")
    if "pc" not in chans and ("eta_cstar" in free and "eta_cf" in free):
        raise TestDataError("UNIDENTIFIABLE", "with thrust alone the c* and Cf efficiencies cannot be told apart",
                            fix="map chamber pressure, or hold one efficiency fixed", field="free")
    if "thrust" not in chans and "eta_cf" in free:
        raise TestDataError("UNIDENTIFIABLE", "chamber pressure alone says nothing about the Cf efficiency",
                            fix="map thrust, or hold the Cf efficiency fixed", field="free")
    idx = fit_window(p)
    if len(idx) < len(free) + 5:
        raise TestDataError("TOO_FEW_POINTS", f"{len(idx)} samples inside the burn to fit {len(free)} parameters", field="burn")
    t_abs = p.t[idx]
    data = {q: p.processed[q][idx] for q in chans}
    sig = {q: _sigma(data[q], p.noise_sigma.get(q, 0.0)) for q in chans}
    mox_full = p.processed.get("mdot_ox") if model == "hybrid_single_port" else None
    p0 = initial(model, p, f, reduction, init)
    if model == "solid_bates":
        xref = float(np.mean(data["pc"])) if "pc" in data else 5e6
    else:
        xref = _mean_mox(p, f) / (math.pi * (0.5 * f["port_diameter_m"]) ** 2)
    nuisance = model == "solid_bates"                    # ignition instant fitted for the solid only (the hybrid's is the oxidizer's)
    names = list(free) + (["t0"] if nuisance else [])
    use_mass = model == "hybrid_single_port" and fm.get("kg") and fm.get("sigma_kg")

    def unpack(x: np.ndarray) -> tuple[dict[str, float], float]:
        q = dict(p0)
        for i, nm in enumerate(free):
            q[nm] = float(x[i])
        if "a" in free:
            q["a"] = math.exp(float(x[free.index("a")])) * xref ** (-q["n"])
        return q, (float(x[-1]) if nuisance else 0.0)

    x0 = np.array([math.log(p0["a"] * xref ** p0["n"]) if nm == "a" else p0[nm] for nm in free] + ([0.0] if nuisance else []))

    origin = p.start_s
    if mox_full is not None and np.any(mox_full > 0):
        origin = float(p.t[int(np.argmax(mox_full > 0))])   # the hybrid ignites when the oxidizer flow starts

    def model_at(q: dict[str, float], dt0: float) -> dict[str, np.ndarray]:
        # on the whole record: the hybrid's port integral runs from ignition, so the model is never started inside the window
        return models.evaluate(model, q, f, p.t - (origin + dt0), mox_full)

    on = p.t > origin

    def resid(x: np.ndarray) -> np.ndarray:
        q, dt0 = unpack(x)
        try:
            out = model_at(q, dt0)
        except TestDataError:
            return np.full(sum(len(data[c]) for c in chans) + (1 if use_mass else 0), 1e6)
        r = [(out[c][idx] - data[c]) / sig[c] for c in chans]
        if use_mass:
            r.append(np.array([(float(np.trapezoid(out["mdot_fuel"][on], p.t[on])) - f["fuel_mass_kg"]) / float(fm["sigma_kg"])]))
        return np.concatenate(r)

    res = least_squares(resid, x0, method="trf", x_scale="jac", xtol=1e-14, ftol=1e-14, gtol=1e-14, max_nfev=4000)
    if not np.all(np.isfinite(res.x)):
        raise TestDataError("FIT_FAILED", "the fit did not converge", why=str(res.message), field="calibration")
    N, k = len(res.fun), len(res.x)
    dof = N - k
    ssr = float(np.sum(res.fun ** 2))
    s2 = ssr / dof if dof > 0 else math.nan
    J = res.jac
    try:
        cov_x = np.linalg.inv(J.T @ J) * s2
    except np.linalg.LinAlgError:
        cov_x = np.linalg.pinv(J.T @ J) * s2
    q, dt0 = unpack(res.x)
    # delta method to the reported parameters
    G = np.eye(k)
    if "a" in free:
        ia = free.index("a")
        G[ia, :] = 0.0
        G[ia, ia] = q["a"]
        if "n" in free:
            G[ia, free.index("n")] = -q["a"] * math.log(xref)
    cov = G @ cov_x @ G.T
    tq = float(student_t.ppf(1.0 - (1.0 - level) / 2.0, max(dof, 1)))
    units = models.UNITS[model]
    recs = []
    for i, nm in enumerate(free):
        se = float(math.sqrt(max(cov[i, i], 0.0)))
        recs.append({"id": nm, "value": q[nm], "std_error": se, "ci_low": q[nm] - tq * se, "ci_high": q[nm] + tq * se,
                     "level": level, "unit": units[nm], "method": METHOD, "points": N, "dof": dof, "initial": p0[nm],
                     "model": model})
    sd = np.sqrt(np.maximum(np.diag(cov), 1e-300))
    corr = (cov / np.outer(sd, sd)).tolist()
    fitted = {r["id"]: r["value"] for r in recs}
    span = None
    if model == "hybrid_single_port":
        gx = model_at(q, dt0)["gox"][idx]
        span = [float(np.min(gx)), float(np.max(gx))]
    held = {nm: p0[nm] for nm in models.PARAMS if nm not in free}
    return {"model": model, "label": models.LABELS[model], "parameters": recs, "held": held, "fixed": f,
            "ignition_offset_s": {"value": dt0, "std_error": float(math.sqrt(max(cov[-1, -1], 0.0))) if nuisance else 0.0,
                                  "fitted": nuisance},
            "correlation": {"names": names, "matrix": corr}, "level": level, "dof": dof, "points": N,
            "reduced_chi2": s2, "channels": chans, "sigma": sig, "window_s": [float(t_abs[0]), float(t_abs[-1])],
            "converged": bool(res.success), "message": str(res.message), "evaluations": int(res.nfev),
            "fuel_mass_residual": bool(use_mass), "x_ref": xref, "values": dict(held, **fitted), "origin_s": origin, "gox_span": span,
            "initial": p0}


def overlay(p: Prepared, cal: Mapping[str, Any], max_points: int = 1500) -> dict[str, Any]:
    """Model before (initial values) and after (fitted) against the processed record (UX-TD3 overlay)."""
    model, f = cal["model"], cal["fixed"]
    n = len(p.t)
    step = max(1, int(math.ceil(n / max_points)))
    t = p.t[::step]
    mox = np.interp(t, p.t, p.processed["mdot_ox"]) if (model == "hybrid_single_port" and "mdot_ox" in p.processed) else None
    t0 = cal.get("origin_s", p.start_s) + float(cal["ignition_offset_s"]["value"])
    before = models.evaluate(model, cal["initial"], f, t - cal.get("origin_s", p.start_s), mox)
    after = models.evaluate(model, cal["values"], f, t - t0, mox)
    out = {"t_s": t.tolist()}
    for c in ("pc", "thrust"):
        if c in p.processed:
            out[c] = {"test": p.processed[c][::step].tolist(), "before": before[c].tolist(), "after": after[c].tolist()}
    return out
