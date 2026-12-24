"""TST-08 (T21; ADR-021 decision 10; V-SOL-12): the throat erosion coefficient fitted from a static fire.

Model: openMotor's pressure-linked erosion (SOL-12 "pressure"), d(D_t)/dt = 2 c_e Pc, so over the firing
    D_post - D_pre = 2 c_e integral Pc dt   ->   c_e = (D_post - D_pre) / (2 I),   I = integral Pc dt
I is the trapezoid of the processed chamber-pressure channel (absolute) over the burn window (T20's detected start and end, or the
dragged handles), the window's ends interpolated between samples. Erosion outside the window (a hot nozzle before the detected
start or after the end) is not counted: widen the window with the handles if the record shows flow there.

Uncertainty (GUM, type B for the diameters): each diameter measured with standard uncertainty u_D (a pin-gauge step, a
micrometer's), so u(D_post - D_pre) = sqrt(2) u_D; the record's white noise sigma (T20's first-difference estimate on the raw
channel) through the trapezoid weights, u_noise(I)^2 = sigma^2 sum w_i^2; an optional relative calibration uncertainty u_cal of the
pressure transducer, u_cal(I) = u_cal I. u(c_e)^2 = (u(dD) / (2 I))^2 + (c_e u(I) / I)^2; interval c_e +/- z u(c_e), z the normal
quantile of the level (1.96 at 95 %). Stored as a TST-07 record (id "erosion_coeff", target "solid"), ready for MC-06 and SOL-12.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from .errors import TestDataError
from .process import Prepared

LEVEL = 0.95
UNIT = "m/(s Pa)"
METHOD = ("closed-form inversion of openMotor's pressure-linked erosion, c_e = (D_post - D_pre) / (2 integral Pc dt); GUM "
          "uncertainty from the diameters, the pressure noise and the transducer calibration; normal interval")


def window(p: Prepared, channel: str = "pc") -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(t, y, trapezoid weights of the samples inside) over [start, end], the ends interpolated."""
    t, y = p.t, p.processed[channel]
    a, b = float(p.start_s), float(p.end_s)
    inside = (t > a) & (t < b)
    ti = t[inside]
    yi = y[inside]
    ya, yb = float(np.interp(a, t, y)), float(np.interp(b, t, y))
    tt = np.concatenate([[a], ti, [b]])
    yy = np.concatenate([[ya], yi, [yb]])
    h = np.diff(tt)
    w = np.zeros(len(tt))
    w[:-1] += 0.5 * h
    w[1:] += 0.5 * h
    return tt, yy, w[1:-1]


def fit(p: Prepared, throat_pre_m: float, throat_post_m: float, diameter_sd_m: float, pressure_cal_rel: float = 0.0,
        level: float = LEVEL, channel: str = "pc") -> dict[str, Any]:
    from scipy.special import ndtri
    if channel not in p.processed:
        raise TestDataError("NO_CHANNEL", "the erosion fit needs a chamber-pressure channel", fix="map the chamber pressure on the "
                            "Import tab", field="erosion.record_id")
    if not (throat_pre_m > 0 and throat_post_m > 0):
        raise TestDataError("BAD_INPUT", "give the throat diameter measured before and after the firing", field="erosion.throat_pre_m")
    if not diameter_sd_m > 0:
        raise TestDataError("BAD_INPUT", "give the diameters' measurement uncertainty (one standard uncertainty, e.g. the pin-gauge "
                            "step or the micrometer's)", field="erosion.diameter_sd_m")
    tt, yy, w = window(p, channel)
    I = float(np.sum(0.5 * (yy[1:] + yy[:-1]) * np.diff(tt)))
    if not I > 0:
        raise TestDataError("NO_BURN", "the chamber pressure integrates to zero over the burn window", field="burn")
    dD = float(throat_post_m - throat_pre_m)
    c = dD / (2.0 * I)
    sig = float((p.noise_sigma or {}).get(channel) or 0.0)
    u_dD = math.sqrt(2.0) * float(diameter_sd_m)
    u_I_noise = sig * math.sqrt(float(np.sum(w * w)))
    u_I_cal = float(pressure_cal_rel) * I
    u_I = math.hypot(u_I_noise, u_I_cal)
    u_c = math.sqrt((u_dD / (2.0 * I)) ** 2 + (c * u_I / I) ** 2)
    z = float(ndtri(1.0 - (1.0 - level) / 2.0))
    n = int(len(tt))
    rec = {"id": "erosion_coeff", "value": c, "std_error": u_c, "ci_low": c - z * u_c, "ci_high": c + z * u_c, "level": level,
           "unit": UNIT, "method": METHOD, "points": n, "dof": max(n - 1, 1), "model": "pressure"}
    tb = float(tt[-1] - tt[0])
    notes = []
    if dD <= 0:
        notes.append("the throat did not grow (post-fire diameter not larger): no erosion measured; a negative value means build-up "
                     "(slag), which SOL-12 does not model, so it cannot be applied")
    elif dD < 2.0 * u_dD:
        notes.append(f"the measured growth ({dD * 1e3:.3g} mm) is less than twice its uncertainty ({u_dD * 1e3:.3g} mm): the "
                     "coefficient is barely resolved")
    return {"model": "pressure", "parameters": [rec], "value": c, "std_error": u_c, "level": level, "unit": UNIT,
            "integral_Pa_s": I, "window_s": [float(tt[0]), float(tt[-1])], "burn_s": tb, "samples": n,
            "throat_pre_m": float(throat_pre_m), "throat_post_m": float(throat_post_m), "growth_m": dD,
            "mean_recession_m_s": dD / (2.0 * tb) if tb > 0 else None,
            "uncertainty": {"diameter_sd_m": float(diameter_sd_m), "growth_m": u_dD, "noise_sigma_Pa": sig, "integral_noise_Pa_s": u_I_noise,
                            "integral_cal_Pa_s": u_I_cal, "pressure_cal_rel": float(pressure_cal_rel), "z": z},
            "method": METHOD, "notes": notes,
            "calculation": {"formula": "c_e = (D_post - D_pre) / (2 integral Pc dt)",
                            "substituted": f"c_e = ({throat_post_m:.6g} - {throat_pre_m:.6g}) / (2 x {I:.6g}) = {c:.6g} {UNIT}",
                            "uncertainty": f"u = sqrt(({u_dD:.3g} / (2 x {I:.6g}))^2 + ({c:.3g} x {u_I:.3g} / {I:.6g})^2) = {u_c:.3g} {UNIT}"}}


# ----------------------------------------------------------------------------- synthetic static fires (verify_T21 F1)

def synthetic(motor_inputs: dict, coeff: float, *, settings: dict | None = None) -> dict[str, Any]:
    """A static fire made by our own solver with a known erosion coefficient (SOL-12 pressure model): the full-resolution chamber
    pressure trace from ignition to burn end, and the throat before and after (noise-free)."""
    import copy

    from ..solid import motor as solid_motor
    d = copy.deepcopy(motor_inputs)
    d["nozzle"]["throat_erosion"] = {"material": "graphite", "model": "pressure", "rate": float(coeff), "source": "synthetic"}
    from ..solid import module as smod
    inp = smod.SolidInputs.model_validate(d)
    dd = inp.model_dump(mode="python")
    dd["segments"] = [s.geometry() for s in inp.segments]
    s = solid_motor.settings_in_force(settings)
    from ..solid import burnback
    geo = burnback.motor_geometry(dd["segments"], map_size=s["map_size"], web_steps=s["web_steps"], backend=s["fmm_backend"],
                                  free_volume=float(dd.get("free_volume_m3", 0.0)), contour_levels=s["contour_levels"])
    sim = solid_motor.simulate_all(dd, geo, s)
    res = sim["runs"]["nominal"]
    ch = res.channels
    return {"t_s": np.asarray(ch["t_s"]), "pc_Pa": np.asarray(ch["pc_Pa"]), "thrust_N": np.asarray(ch["thrust_amb_N"]),
            "throat_pre_m": float(ch["throat_diameter_m"][0]), "throat_post_m": float(ch["throat_diameter_m"][-1]), "coeff": float(coeff)}


def noisy_record(syn: dict, *, noise_rel: float, diameter_sd_m: float, seed: int) -> tuple[Any, float, float]:
    """The synthetic trace with white pressure noise (noise_rel x the mean pressure) and both diameters measured with
    diameter_sd_m (seeded). Returns (record, D_pre measured, D_post measured)."""
    from .importer import Record
    rng = np.random.default_rng(seed)
    pc = syn["pc_Pa"]
    sig = noise_rel * float(np.mean(pc))
    pcn = pc + sig * rng.standard_normal(len(pc)) if noise_rel > 0 else pc.copy()
    pre = syn["throat_pre_m"] + (diameter_sd_m * rng.standard_normal() if diameter_sd_m > 0 else 0.0)
    post = syn["throat_post_m"] + (diameter_sd_m * rng.standard_normal() if diameter_sd_m > 0 else 0.0)
    rec = Record(channels={"time": syn["t_s"].tolist(), "pc": pcn.tolist(), "thrust": syn["thrust_N"].tolist()}, units={}, columns={},
                 rows=len(pc))
    return rec, pre, post
