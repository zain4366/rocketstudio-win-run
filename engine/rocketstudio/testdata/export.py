"""TST-05: the measured (reduced) thrust curve as .eng and .rse for the Flight page, through the SOL-10 writers.

The reduced burn is laid out as a motor result (nominal.curves, nominal summary, hardware) with `measured: True`, so
rocketstudio.solid.export writes it and its comments say "measured thrust curve", not "predicted". Masses and dimensions come
from the record's export block (hardware: outer_diameter_m, length_m, propellant_mass_kg, dry_mass_kg, designation,
manufacturer); the propellant mass falls in proportion to the impulse delivered (the usual assumption for a measured curve).

TST-09 (trim.py): unless the export block says trim: false, the curve over the burn handles is trimmed by the stated rule
(trim_fraction, default 5 % of the peak) and reduced to max_points (default 32) with the peak and the impulse kept; the .eng and
.rse hold exactly those points, and the .rse carries the CG curve (dry_cg_m, propellant_cg_start_m, propellant_cg_end_m from the
forward end; half the length when not entered, and the file says so).
"""

from __future__ import annotations

from typing import Any, Mapping

import numpy as np

from ..solid import export as sol
from .errors import TestDataError
from .process import Prepared
from .reduce import measured_curve
from . import trim as tr


def _pos(hw: Mapping[str, Any], k: str, required: bool = True) -> float | None:
    v = hw.get(k)
    if v is None and not required:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
        raise TestDataError("BAD_EXPORT", f"{k} must be a positive number to write a motor file", fix=f"enter {k} on the Calibration tab",
                            field=f"export.{k}")
    return float(v)


def values(p: Prepared, reduction: Mapping[str, Any], hardware: Mapping[str, Any], name: str = "") -> dict[str, Any]:
    hw = dict(hardware or {})
    t, f = measured_curve(p)
    mp = _pos(hw, "propellant_mass_kg", required=False) or ((reduction.get("kpis") or {}).get("propellant_mass_kg") or {}).get("value")
    if not mp:
        raise TestDataError("BAD_EXPORT", "the propellant mass is needed for a motor file", fix="enter it in the record's motor block",
                            field="export.propellant_mass_kg")
    from .reduce import throat_area
    return curve_values(t, f, dict(hw, propellant_mass_kg=mp), f"static fire {name}".strip(), throat_area(reduction.get("motor") or {}))


def curve_values(t, f, hardware: Mapping[str, Any], source: str, throat_area_m2: float | None = None,
                 rasp_origin: bool = False) -> dict[str, Any]:
    """Any measured curve (a reduced record, or a motor file's curve) laid out for the SOL-10 writers, trimmed and reduced by
    TST-09 unless hardware["trim"] is False."""
    from ..solid.ballistics import motor_class
    hw = dict(hardware or {})
    mp = _pos(hw, "propellant_mass_kg")
    od, ln = _pos(hw, "outer_diameter_m"), _pos(hw, "length_m")
    dry = hw.get("dry_mass_kg")
    dry = float(dry) if isinstance(dry, (int, float)) and not isinstance(dry, bool) and dry >= 0 else 0.0
    cp = None
    if hw.get("trim", True) is not False:
        cp = curve_points(t, f, {**hw, "propellant_mass_kg": mp, "outer_diameter_m": od, "length_m": ln, "dry_mass_kg": dry},
                          rasp_origin)
        t, f = cp["trimmed_t_s"], cp["trimmed_thrust_N"]
    tt, ff = np.asarray(t, dtype=float), np.asarray(f, dtype=float)
    cum = np.concatenate(([0.0], np.cumsum(0.5 * (ff[1:] + ff[:-1]) * np.diff(tt))))
    it = float(cum[-1])
    tb = float(tt[-1] - tt[0])
    if cp:                                         # burn time between the trim crossings (the closing zero is not burning)
        tb = float(cp["summary"]["end_s"] - cp["summary"]["start_s"])
    m = mp * (1.0 - cum / it) if it > 0 else np.full_like(tt, mp)
    nom = {"curves": {"t_s": tt.tolist(), "thrust_amb_N": ff.tolist(), "propellant_mass_kg": m.tolist()}, "total_impulse_Ns": it,
           "burn_time_s": tb, "average_thrust_N": it / tb, "peak_thrust_N": float(ff.max()), "isp_s": it / (9.80665 * mp),
           "class": motor_class(it, it / tb)}
    if throat_area_m2:
        nom["throat_area_m2"] = throat_area_m2
    out = {"measured": True, "nominal": nom, "source": source,
           "hardware": {"outer_diameter_m": od, "length_m": ln, "dry_mass_kg": dry,
                        "dry_mass_from": "entered" if hw.get("dry_mass_kg") is not None else "not given: the file carries the propellant mass only",
                        "propellant_mass_kg": mp, "loaded_mass_kg": dry + mp, "designation": str(hw.get("designation") or ""),
                        "manufacturer": str(hw.get("manufacturer") or "")}}
    if cp:
        out["curve_points"] = cp
    return out


def _int(v: Any, default: int) -> int:
    return default if v is None else v


def curve_points(t, f, hw: Mapping[str, Any], rasp_origin: bool = False) -> dict[str, Any]:
    """TST-09 on one measured curve: the trimmed curve, the reduced points with mass and CG, and the numbers the pages show."""
    frac = hw.get("trim_fraction", tr.FRACTION_DEFAULT)
    if isinstance(frac, bool) or not isinstance(frac, (int, float)):
        raise TestDataError("BAD_TRIM", "trim_fraction must be a number (0.05 = 5 % of the peak)", field="export.trim_fraction")
    r = tr.trim_reduce(t, f, float(frac), _int(hw.get("max_points"), tr.MAX_POINTS_DEFAULT), rasp_origin)
    pts = r["reduced"]["points"]
    mc = tr.mass_cg(pts, hw)
    return {"t_s": [p[0] for p in pts], "thrust_N": [p[1] for p in pts], "mass_kg": mc["mass_kg"], "cg_m": mc["cg_m"],
            "cg0_m": mc["cg0_m"], "cg_from": mc["cg_from"], "rule": r["rule"],
            "trimmed_t_s": r["trimmed"]["t_s"], "trimmed_thrust_N": r["trimmed"]["thrust_N"],
            "summary": {"start_s": r["trimmed"]["start_s"], "end_s": r["trimmed"]["end_s"], "fraction": r["trimmed"]["fraction"],
                        "points_in": r["trimmed"]["points_in"], "points_trimmed": r["trimmed"]["points"],
                        "cut_before": r["trimmed"]["cut_before"], "cut_after": r["trimmed"]["cut_after"],
                        "points_reduced": r["reduced"]["count"], "max_points": r["reduced"]["max_points"],
                        "impulse_trimmed_Ns": r["reduced"]["impulse_trimmed_Ns"], "impulse_reduced_Ns": r["reduced"]["impulse_reduced_Ns"],
                        "peak_trimmed_N": r["reduced"]["peak_trimmed_N"], "peak_reduced_N": r["reduced"]["peak_reduced_N"],
                        "impulse_rel": r["impulse_rel"], "peak_rel": r["peak_rel"], "scale": r["reduced"]["scale"],
                        "shape_error_N": r["reduced"]["shape_error_N"]}}


def to_eng(v: Mapping[str, Any]) -> str:
    return sol.to_eng(v)


def to_rse(v: Mapping[str, Any]) -> str:
    return sol.to_rse(v)
