"""Reduced-order design models the Test Data module calibrates (TST-04; ADR-020 decision 4).

Both are the quasi-steady 0-D ballistics our solid and hybrid engines use, written so that one evaluation over a record takes
well under a millisecond (a least-squares fit needs hundreds), with the theoretical c* and Cf held fixed (from the design's solved
result or entered) and four parameters calibrated:

  solid_bates          BATES grain (N segments, outer and core diameter, segment length; ends and core burning), burn rate
                       r = a Pc^n (SI: m/s, Pa); Pc = (eta_cstar c* rho a Ab / At)^(1/(1-n)); F = eta_cf Cf Pc At
                       t(w) = integral dw / (a Pc(w)^n), w the web burned (fine grid, trapezoid), sampled by interpolation
  hybrid_single_port   one circular port, r = a Gox^n (SI: m/s, kg/(m2 s)), oxidizer flow from the record (or constant),
                       R^(2n+1) = R0^(2n+1) + (2n+1) a pi^-n integral(mdot_ox^n dt) (exact for any oxidizer history),
                       mdot_f = rho_f 2 pi R L r; Pc = eta_cstar c* (mdot_ox + mdot_f) / At; F = eta_cf Cf Pc At

params: a, n, eta_cstar, eta_cf; t is the time since ignition (s), and starts at or before ignition (the hybrid's port integral
runs along t). Fixed inputs in SI (FIXED below).
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np

from .errors import TestDataError

PARAMS = ("a", "n", "eta_cstar", "eta_cf")
UNITS = {"solid_bates": {"a": "m/(s Pa^n)", "n": "1", "eta_cstar": "1", "eta_cf": "1"},
         "hybrid_single_port": {"a": "m/s per (kg/(m2 s))^n", "n": "1", "eta_cstar": "1", "eta_cf": "1"}}
FIXED = {"solid_bates": ("segments", "outer_diameter_m", "core_diameter_m", "segment_length_m", "density_kg_m3", "throat_diameter_m",
                         "cstar_m_s", "cf"),
         "hybrid_single_port": ("port_diameter_m", "outer_diameter_m", "length_m", "fuel_density_kg_m3", "throat_diameter_m",
                                "cstar_m_s", "cf")}
LABELS = {"solid_bates": "Solid BATES grain (burn rate a Pc^n)", "hybrid_single_port": "Hybrid single circular port (regression a Gox^n)"}
W_POINTS = 4001


def check_fixed(model: str, fixed: Mapping[str, Any]) -> dict[str, float]:
    if model not in FIXED:
        raise TestDataError("UNKNOWN_MODEL", f"unknown model {model!r}", fix="one of: " + ", ".join(FIXED), field="model")
    out = {}
    for k in FIXED[model]:
        v = fixed.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise TestDataError("BAD_FIXED", f"{k} must be a positive number", fix=f"enter {k} on the Calibration tab", field=f"fixed.{k}")
        out[k] = float(v)
    if model == "solid_bates" and not out["core_diameter_m"] < out["outer_diameter_m"]:
        raise TestDataError("BAD_FIXED", "the core diameter must be smaller than the outer diameter", field="fixed.core_diameter_m")
    if model == "hybrid_single_port" and not out["port_diameter_m"] < out["outer_diameter_m"]:
        raise TestDataError("BAD_FIXED", "the port must be smaller than the grain outer diameter", field="fixed.port_diameter_m")
    v = fixed.get("mdot_ox_kg_s")
    if v is not None:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
            raise TestDataError("BAD_FIXED", "mdot_ox_kg_s must be a positive number", field="fixed.mdot_ox_kg_s")
        out["mdot_ox_kg_s"] = float(v)
    return out


def _bates_ab(f: Mapping[str, float], w: np.ndarray) -> np.ndarray:
    D, d, L, N = f["outer_diameter_m"], f["core_diameter_m"], f["segment_length_m"], f["segments"]
    core = d + 2.0 * w
    return N * (math.pi * core * np.maximum(L - 2.0 * w, 0.0) + 2.0 * (math.pi / 4.0) * np.maximum(D * D - core * core, 0.0))


def solid_bates(p: Mapping[str, float], f: Mapping[str, float], t: np.ndarray) -> dict[str, np.ndarray]:
    a, n, ec, ef = p["a"], p["n"], p["eta_cstar"], p["eta_cf"]
    if not (a > 0 and -0.5 < n < 0.95 and ec > 0 and ef > 0):
        raise TestDataError("BAD_PARAMS", "parameters out of the model's range (a > 0, n < 0.95, efficiencies > 0)", field="params")
    At = math.pi * f["throat_diameter_m"] ** 2 / 4.0
    wmax = min(0.5 * (f["outer_diameter_m"] - f["core_diameter_m"]), 0.5 * f["segment_length_m"])
    w = np.linspace(0.0, wmax, W_POINTS)
    ab = _bates_ab(f, w)
    k = ec * f["cstar_m_s"] * f["density_kg_m3"] * a / At
    pc_w = (k * np.maximum(ab, 1e-30)) ** (1.0 / (1.0 - n))
    dtdw = 1.0 / (a * pc_w ** n)
    tw = np.concatenate(([0.0], np.cumsum(0.5 * (dtdw[1:] + dtdw[:-1]) * np.diff(w))))
    tt = np.asarray(t, dtype=float)
    burning = (tt >= 0.0) & (tt <= tw[-1])
    pc = np.where(burning, np.interp(tt, tw, pc_w), 0.0)
    wt = np.where(burning, np.interp(tt, tw, w), np.where(tt > tw[-1], wmax, 0.0))
    mdot = np.where(burning, f["density_kg_m3"] * np.interp(tt, tw, ab) * a * pc ** n, 0.0)
    thrust = ef * f["cf"] * pc * At
    return {"pc": pc, "thrust": thrust, "web_m": wt, "mdot": mdot, "burnout_s": np.array(tw[-1])}


def hybrid_single_port(p: Mapping[str, float], f: Mapping[str, float], t: np.ndarray, mdot_ox: np.ndarray | None = None) -> dict[str, np.ndarray]:
    a, n, ec, ef = p["a"], p["n"], p["eta_cstar"], p["eta_cf"]
    if not (a > 0 and 0.05 < n < 1.45 and ec > 0 and ef > 0):
        raise TestDataError("BAD_PARAMS", "parameters out of the model's range (a > 0, 0.05 < n < 1.45, efficiencies > 0)", field="params")
    tt = np.asarray(t, dtype=float)
    if mdot_ox is None:
        if "mdot_ox_kg_s" not in f:
            raise TestDataError("NO_OXIDIZER_FLOW", "the hybrid model needs the oxidizer flow: map it, or enter a constant flow",
                                field="fixed.mdot_ox_kg_s")
        mox = np.where(tt >= 0.0, f["mdot_ox_kg_s"], 0.0)
    else:
        mox = np.where(tt >= 0.0, np.maximum(np.asarray(mdot_ox, dtype=float), 0.0), 0.0)
    At = math.pi * f["throat_diameter_m"] ** 2 / 4.0
    R0, Rout, L, rho = 0.5 * f["port_diameter_m"], 0.5 * f["outer_diameter_m"], f["length_m"], f["fuel_density_kg_m3"]
    g = mox ** n
    areas = 0.5 * (g[1:] + g[:-1]) * np.diff(tt)
    cross = (tt[:-1] < 0.0) & (tt[1:] >= 0.0)          # the step that holds ignition: from t = 0 only
    areas[cross] = g[1:][cross] * tt[1:][cross]
    cum = np.concatenate(([0.0], np.cumsum(areas)))
    m = 2.0 * n + 1.0
    R = (R0 ** m + m * a * math.pi ** (-n) * cum) ** (1.0 / m)
    R = np.minimum(R, Rout)
    r = np.where(R < Rout, a * (mox / (math.pi * R * R)) ** n, 0.0)
    mf = rho * 2.0 * math.pi * R * L * r
    pc = ec * f["cstar_m_s"] * (mox + mf) / At
    thrust = ef * f["cf"] * pc * At
    return {"pc": pc, "thrust": thrust, "port_diameter_m": 2.0 * R, "mdot_fuel": mf, "mdot_ox": mox, "gox": mox / (math.pi * R * R)}


def evaluate(model: str, p: Mapping[str, float], f: Mapping[str, float], t: np.ndarray, mdot_ox: np.ndarray | None = None) -> dict[str, np.ndarray]:
    if model == "solid_bates":
        return solid_bates(p, f, t)
    if model == "hybrid_single_port":
        return hybrid_single_port(p, f, t, mdot_ox)
    raise TestDataError("UNKNOWN_MODEL", f"unknown model {model!r}", fix="one of: " + ", ".join(FIXED), field="model")
