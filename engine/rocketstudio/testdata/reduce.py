"""TST-03 (UX-TD2): reduction of a prepared record to total impulse, burn time, average and peak thrust, motor class, Isp, c*,
Cf, injector Cd and O/F, each with how it was found, and the residuals that check the record against itself.

motor (all optional, SI): throat_diameter_m | throat_area_m2, propellant_mass_kg, oxidizer_mass_kg, fuel_mass_kg,
  injector {area_m2 | holes + hole_diameter_m, density_kg_m3, upstream: "p_tank" | "p_injector"}
Definitions (ADR-020): integrals over the detected (or dragged) burn by the trapezoid rule on the processed channels;
  burn time = end - start; average thrust = It / tb; Isp = It / (g0 mp); c* = At * integral(Pc) / mp; Cf = It / (At * integral(Pc));
  Cd = integral(mdot_ox) / integral(A sqrt(2 rho dp)), dp = upstream - Pc; O/F = oxidizer / fuel mass.
Masses: given masses first, else the integrals of the mass-flow channels (and the tank-mass load cell as a residual).
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np

from .errors import TestDataError
from .process import Prepared, integral, window

G0 = 9.80665


def _pos(m: Mapping[str, Any], k: str) -> float | None:
    v = m.get(k)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        raise TestDataError("BAD_MOTOR", f"{k} must be a positive number", field=f"motor.{k}")
    return float(v)


def throat_area(m: Mapping[str, Any]) -> float | None:
    a = _pos(m, "throat_area_m2")
    if a:
        return a
    d = _pos(m, "throat_diameter_m")
    return math.pi * d * d / 4.0 if d else None


def injector_area(inj: Mapping[str, Any]) -> float | None:
    a = _pos(inj, "area_m2")
    if a:
        return a
    h, d = inj.get("holes"), _pos(inj, "hole_diameter_m")
    if isinstance(h, int) and not isinstance(h, bool) and h >= 1 and d:
        return h * math.pi * d * d / 4.0
    return None


def _kpi(value, unit: str, how: str, residual: float | None = None) -> dict[str, Any]:
    return {"value": value, "unit": unit, "how": how, "residual": residual}


def reduce(p: Prepared, motor: Mapping[str, Any] | None = None) -> dict[str, Any]:
    from ..solid.ballistics import motor_class
    m = dict(motor or {})
    ts, te = p.start_s, p.end_s
    tb = te - ts
    out: dict[str, Any] = {"burn": {"start_s": ts, "end_s": te, "burn_time_s": tb, "channel": p.burn_channel, "threshold": p.threshold,
                                    "threshold_fraction": p.fraction, "baseline": p.baseline, "peak": p.peak, "manual": p.manual,
                                    "sample_interval_s": p.dt, "time_shift_s": p.time_shift_s}}
    k: dict[str, Any] = {}
    res: dict[str, Any] = {"signal": {}}
    t = p.t
    for q, y in p.processed.items():
        tt, yr = window(t, p.raw[q], ts, te)
        _, yp = window(t, y, ts, te)
        d = yr - yp
        res["signal"][q] = {"rms": float(np.sqrt(np.mean(d * d))) if len(d) else 0.0, "max_abs": float(np.max(np.abs(d))) if len(d) else 0.0,
                            "noise_sigma": p.noise_sigma.get(q, 0.0), "despiked": p.despiked.get(q, 0)}
    it = None
    if "thrust" in p.processed:
        it = integral(t, p.processed["thrust"], ts, te)
        it_raw = integral(t, p.raw["thrust"], ts, te)
        k["total_impulse_Ns"] = _kpi(it, "N s", "trapezoid of the processed thrust over the burn", (it_raw - it) / it if it else None)
        k["burn_time_s"] = _kpi(tb, "s", f"between the {p.fraction:.0%}-of-peak crossings" + (" (handles dragged)" if any(p.manual.values()) else ""))
        k["average_thrust_N"] = _kpi(it / tb, "N", "total impulse / burn time")
        _, yy = window(t, p.processed["thrust"], ts, te)
        k["peak_thrust_N"] = _kpi(float(np.max(yy)), "N", "highest processed thrust in the burn")
        c = motor_class(it, it / tb) if it > 0 else None
        k["class"] = _kpi(c["designation"] if c else None, "", "NAR/TRA letter and average thrust")
        out["class_letter"] = c["letter"] if c else None
        res["impulse_raw_vs_processed"] = (it_raw - it) / it if it else None
    # masses
    integ = {q: integral(t, p.processed[q], ts, te) for q in ("mdot_ox", "mdot_fuel", "mdot") if q in p.processed}
    mox = _pos(m, "oxidizer_mass_kg")
    mfu = _pos(m, "fuel_mass_kg")
    mp = _pos(m, "propellant_mass_kg")
    mox_how = "given" if mox else None
    if mox is None and "mdot_ox" in integ:
        mox, mox_how = integ["mdot_ox"], "integral of the oxidizer flow"
    mfu_how = "given" if mfu else None
    if mfu is None and "mdot_fuel" in integ:
        mfu, mfu_how = integ["mdot_fuel"], "integral of the fuel flow"
    mp_how = "given"
    if mp is None and mox and mfu:
        mp, mp_how = mox + mfu, f"oxidizer ({mox_how}) + fuel ({mfu_how})"
    if mox and "mdot_ox" in integ and mox_how == "given":
        res["oxidizer_mass"] = (integ["mdot_ox"] - mox) / mox
    if mfu and "mdot_fuel" in integ and mfu_how == "given":
        res["fuel_mass"] = (integ["mdot_fuel"] - mfu) / mfu
    if "m_tank" in p.processed and mox:
        mt = p.processed["m_tank"]
        dm = float(np.interp(ts, t, mt) - np.interp(te, t, mt))
        res["tank_mass_vs_oxidizer"] = (dm - mox) / mox
    if mp:
        k["propellant_mass_kg"] = _kpi(mp, "kg", mp_how)
    if mox and mfu:
        k["of"] = _kpi(mox / mfu, "", f"oxidizer ({mox_how}) / fuel ({mfu_how})")
    if it and mp:
        k["isp_s"] = _kpi(it / (G0 * mp), "s", "It / (g0 propellant mass)")
    At = throat_area(m)
    if "pc" in p.processed:
        ipc = integral(t, p.processed["pc"], ts, te)
        _, pp = window(t, p.processed["pc"], ts, te)
        k["pc_average_Pa"] = _kpi(ipc / tb, "Pa", "integral of Pc / burn time")
        k["pc_max_Pa"] = _kpi(float(np.max(pp)), "Pa", "highest processed Pc in the burn")
        if At and mp and ipc > 0:                  # a dead transducer (integral 0) gives no c* and no Cf
            cs = At * ipc / mp
            other = None
            if mox and mfu and (mox_how != "given" or mfu_how != "given") and _pos(m, "propellant_mass_kg"):
                other = (At * ipc / (mox + mfu) - cs) / cs
            if other is not None:
                res["cstar_mass_vs_flows"] = other
            k["cstar_m_s"] = _kpi(cs, "m/s", "At integral(Pc) / propellant mass", other)
        if At and it and ipc > 0:
            k["cf"] = _kpi(it / (At * ipc), "", "It / (At integral(Pc))")
    inj = m.get("injector") or {}
    if inj and "mdot_ox" in p.processed:
        A = injector_area(inj)
        rho = _pos(inj, "density_kg_m3")
        up = inj.get("upstream") or ("p_injector" if "p_injector" in p.processed else "p_tank")
        if A and rho and up in p.processed and "pc" in p.processed:
            dp = np.maximum(p.processed[up] - p.processed["pc"], 0.0)
            ideal = integral(t, A * np.sqrt(2.0 * rho * dp), ts, te)
            if ideal > 0:
                k["cd"] = _kpi(integ["mdot_ox"] / ideal, "", f"integral(mdot_ox) / integral(A sqrt(2 rho ({up} - Pc)))")
    if "mdot" in p.processed:                      # a cold- or water-flow record (TST-06): its averages; Cd from coldflow.py
        k["mdot_average_kg_s"] = _kpi(integral(t, p.processed["mdot"], ts, te) / tb, "kg/s", "integral of the flow / flow time")
    if "dp" in p.processed:
        k["dp_average_Pa"] = _kpi(integral(t, p.processed["dp"], ts, te) / tb, "Pa", "integral of the pressure drop / flow time")
    if not k:
        raise TestDataError("NOTHING_TO_REDUCE", "the record has no thrust or chamber pressure to reduce", field="channels")
    out["kpis"] = k
    out["residuals"] = res
    keys = {"Isp": "isp_s", "c*": "cstar_m_s", "Cf": "cf", "Cd": "cd", "O/F": "of"}
    out["missing"] = [name for name, key in keys.items() if key not in k]
    out["missing_needs"] = {"Isp": "propellant mass", "c*": "throat diameter, propellant mass and Pc", "Cf": "throat diameter and Pc",
                            "Cd": "injector area, liquid density, upstream pressure, Pc and oxidizer flow",
                            "O/F": "oxidizer and fuel masses or flows"}
    return out


def measured_curve(p: Prepared) -> tuple[list[float], list[float]]:
    """The processed thrust over the burn with time from the burn start (for .eng/.rse, TST-05)."""
    if "thrust" not in p.processed:
        raise TestDataError("NO_THRUST", "the record has no thrust channel to export", field="channels")
    tt, yy = window(p.t, p.processed["thrust"], p.start_s, p.end_s)
    return [float(x - p.start_s) for x in tt], [max(float(v), 0.0) for v in yy]
