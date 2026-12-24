"""Synthetic test records from known models (verify_T20 C1, D1, R2, B1; the unit tests). Seeded and reproducible; nothing here
is measured data. The planted values are exact, so a reduction or a fit can be compared with them."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from . import models
from .importer import Record

SOLID_FIXED = {"segments": 1, "outer_diameter_m": 0.075, "core_diameter_m": 0.02, "segment_length_m": 0.30, "density_kg_m3": 1800.0,
               "throat_diameter_m": 0.015, "cstar_m_s": 1500.0, "cf": 1.45}
SOLID_TRUE = {"a": 6.0e-5, "n": 0.32, "eta_cstar": 0.95, "eta_cf": 0.97}
HYBRID_FIXED = {"port_diameter_m": 0.025, "outer_diameter_m": 0.07, "length_m": 0.35, "fuel_density_kg_m3": 930.0,
                "throat_diameter_m": 0.014, "cstar_m_s": 1550.0, "cf": 1.40}
HYBRID_TRUE = {"a": 1.98e-4, "n": 0.325, "eta_cstar": 0.93, "eta_cf": 0.96}
HYBRID_MOX = 0.25
HYBRID_BURN = 5.0


def _grid(pre: float, burn: float, post: float, fs: float) -> np.ndarray:
    n = int(round((pre + burn + post) * fs)) + 1
    return np.arange(n) / fs - pre


def solid_record(params=None, fixed=None, noise: float = 0.005, seed: int = 0, fs: float = 1000.0, pre: float = 0.3, post: float = 0.4,
                 offset_N: float = 0.0) -> tuple[Record, dict[str, Any]]:
    p = dict(SOLID_TRUE, **(params or {}))
    f = dict(SOLID_FIXED, **(fixed or {}))
    probe = models.solid_bates(p, f, np.array([0.0]))
    tb = float(probe["burnout_s"])
    t = _grid(pre, tb, post, fs)
    out = models.solid_bates(p, f, t)
    rng = np.random.default_rng(seed)
    pcm, fm = float(np.mean(out["pc"][out["pc"] > 0])), float(np.mean(out["thrust"][out["thrust"] > 0]))
    pc = out["pc"] + noise * pcm * rng.standard_normal(len(t)) + 101325.0 * 0.0
    th = out["thrust"] + noise * fm * rng.standard_normal(len(t)) + offset_N
    rec = Record(channels={"time": (t + pre).tolist(), "pc": pc.tolist(), "thrust": th.tolist()}, units={}, columns={}, rows=len(t))
    truth = {"params": p, "fixed": f, "ignition_s": pre, "burnout_s": pre + tb, "sigma": {"pc": noise * pcm, "thrust": noise * fm},
             "propellant_mass_kg": f["density_kg_m3"] * f["segments"] * (math.pi / 4.0) * (f["outer_diameter_m"] ** 2 - f["core_diameter_m"] ** 2)
             * f["segment_length_m"]}
    return rec, truth


def hybrid_record(params=None, fixed=None, noise: float = 0.005, seed: int = 0, fs: float = 1000.0, pre: float = 0.3, post: float = 0.4,
                  mox: float = HYBRID_MOX, burn: float = HYBRID_BURN, mass_sigma_rel: float = 0.005) -> tuple[Record, dict[str, Any]]:
    p = dict(HYBRID_TRUE, **(params or {}))
    f = dict(HYBRID_FIXED, **(fixed or {}))
    t = _grid(pre, burn, post, fs)
    mo = np.where((t >= 0) & (t <= burn), mox, 0.0)
    out = models.hybrid_single_port(p, f, t, mo)
    on = (t >= 0) & (t <= burn)
    for k in ("pc", "thrust", "mdot_fuel"):
        out[k] = np.where(on, out[k], 0.0)
    rng = np.random.default_rng(seed)
    pcm, fmn = float(np.mean(out["pc"][on])), float(np.mean(out["thrust"][on]))
    pc = out["pc"] + noise * pcm * rng.standard_normal(len(t))
    th = out["thrust"] + noise * fmn * rng.standard_normal(len(t))
    fuel = float(np.trapezoid(out["mdot_fuel"], t))     # over the record (zero outside the burn), as the fit integrates it
    fuel_meas = fuel * (1.0 + mass_sigma_rel * rng.standard_normal()) if noise > 0 else fuel
    rec = Record(channels={"time": (t + pre).tolist(), "pc": pc.tolist(), "thrust": th.tolist(), "mdot_ox": mo.tolist()},
                 units={}, columns={}, rows=len(t))
    truth = {"params": p, "fixed": f, "ignition_s": pre, "burnout_s": pre + burn, "fuel_mass_kg": fuel, "fuel_mass_measured_kg": fuel_meas,
             "fuel_mass_sigma_kg": max(mass_sigma_rel * fuel, 1e-9), "oxidizer_mass_kg": mox * burn,
             "sigma": {"pc": noise * pcm, "thrust": noise * fmn}}
    return rec, truth


def coldflow_points(cd: float = 0.66, area_m2: float = 2.0e-6 * 12, rho: float = 998.0, n: int = 20, noise: float = 0.01,
                    seed: int = 0) -> tuple[list[dict[str, float]], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dps = np.linspace(2e5, 2.5e6, n)
    mdot = cd * area_m2 * np.sqrt(2.0 * rho * dps)
    meas = mdot * (1.0 + noise * rng.standard_normal(n)) if noise else mdot
    return [{"dp_Pa": float(a), "mdot_kg_s": float(b)} for a, b in zip(dps, meas)], {"cd": cd, "area_m2": area_m2, "rho": rho}
