"""AER-12: aerodynamic heating, a screening: how hot the air at the surface gets along the trajectory.

    stagnation (total) temperature  T0  = T (1 + (g - 1)/2 M^2)            nose tip, fin leading edges
    recovery temperature            Taw = T (1 + r (g - 1)/2 M^2)          along the body

r is the recovery factor: sqrt(Pr) for a laminar layer, and for a turbulent one Tucker and Maslen, NACA TN 2296 (1951), eq. 19,

    r = Pr^((N + 1 + 0.528 M^2) / (3 N + 1 + M^2))

with N the velocity-profile exponent (7 here) and Pr = 0.72. At low speed it gives 0.887; for large N it becomes the classical
Pr^(1/3) = 0.896. These are the temperatures the surface
tends to; how close a skin gets in a short flight (its heat capacity, conduction and radiation) is left out, so a part whose
limit is above them is safe by this measure and one whose limit is below them needs a closer look.
"""

from __future__ import annotations

import math

PRANDTL = 0.72
PROFILE_N = 7.0
LABEL = "screening: air temperatures at the surface, not the skin's own temperature"


def recovery_factor_laminar(prandtl: float = PRANDTL) -> float:
    return math.sqrt(prandtl)


def recovery_factor_turbulent(mach: float, prandtl: float = PRANDTL, n: float = PROFILE_N) -> float:
    """AER-12: TN 2296 eq. 19 (within about 1 % of the report's own table)."""
    return prandtl ** ((n + 1.0 + 0.528 * mach * mach) / (3.0 * n + 1.0 + mach * mach))


def total_temperature(T: float, mach: float) -> float:
    return T * (1.0 + 0.2 * mach * mach)


def recovery_temperature(T: float, mach: float, r: float) -> float:
    return T * (1.0 + 0.2 * r * mach * mach)


def along(t, temperature, mach) -> dict:
    """AER-12: both temperatures at every trajectory point and their largest values."""
    pts = []
    for ti, T, m in zip(t, temperature, mach):
        r = recovery_factor_turbulent(m)
        pts.append({"t_s": ti, "T_K": T, "mach": m, "recovery_factor": r, "total_K": total_temperature(T, m),
                    "recovery_K": recovery_temperature(T, m, r)})
    top = max(pts, key=lambda p: p["total_K"]) if pts else None
    return {"points": pts, "max_total_K": max((p["total_K"] for p in pts), default=None),
            "max_recovery_K": max((p["recovery_K"] for p in pts), default=None), "max_at_t_s": top["t_s"] if top else None,
            "max_at_mach": top["mach"] if top else None}
