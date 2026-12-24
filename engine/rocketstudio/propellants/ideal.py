"""Constant-gamma (ideal) rocket relations, SI. Used by the embedded-table and screening tiers of
the fallback chain (PRP-06) and by the loss build-up (PRP-08). Standard library only.

Relations (perfect gas, isentropic, one-dimensional; Sutton & Biblarz, Rocket Propulsion Elements,
9th ed., chapter 3; Huzel & Huang, NASA SP-125, chapter 1):
    Gamma(g)   = sqrt(g) (2/(g+1))^((g+1)/(2(g-1)))
    c*         = sqrt(R T / M) / Gamma
    A/At       = (1/Ma) [(2/(g+1)) (1 + (g-1)/2 Ma^2)]^((g+1)/(2(g-1)))
    p/pc       = (1 + (g-1)/2 Ma^2)^(-g/(g-1))
    Cf_vac     = Gamma sqrt(2g/(g-1) (1 - (pe/pc)^((g-1)/g))) + (pe/pc) eps
    Cf_amb     = Cf_vac - (pa/pc) eps
"""

from __future__ import annotations

import math

R_UNIVERSAL = 8.314462618       # J/(mol K), CODATA 2018 (PLAN 8.1)
G0 = 9.80665                    # m/s^2 (PLAN 8.1)
GAMMA_MIN, GAMMA_MAX = 1.01, 1.67


def big_gamma(g: float) -> float:
    return math.sqrt(g) * (2.0 / (g + 1.0)) ** ((g + 1.0) / (2.0 * (g - 1.0)))


def cstar(T: float, M: float, g: float) -> float:
    """Characteristic velocity (m/s) from chamber T (K), molar mass (kg/mol) and gamma."""
    return math.sqrt(R_UNIVERSAL * T / M) / big_gamma(g)


def area_ratio(mach: float, g: float) -> float:
    return (1.0 / mach) * ((2.0 / (g + 1.0)) * (1.0 + 0.5 * (g - 1.0) * mach * mach)) ** ((g + 1.0) / (2.0 * (g - 1.0)))


def pressure_ratio(mach: float, g: float) -> float:
    """p / pc at Mach number `mach`."""
    return (1.0 + 0.5 * (g - 1.0) * mach * mach) ** (-g / (g - 1.0))


def temperature_ratio(mach: float, g: float) -> float:
    return 1.0 / (1.0 + 0.5 * (g - 1.0) * mach * mach)


def mach_from_area_ratio(eps: float, g: float) -> float:
    """Supersonic Mach number for A/At = eps >= 1 (bisection; exact to 1e-13 relative)."""
    if eps < 1.0:
        raise ValueError("area ratio must be >= 1")
    if eps == 1.0:
        return 1.0
    lo, hi = 1.0, 2.0
    while area_ratio(hi, g) < eps:
        hi *= 2.0
        if hi > 1e4:
            raise ValueError("area ratio too large")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if area_ratio(mid, g) < eps:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-13 * hi:
            break
    return 0.5 * (lo + hi)


def mach_from_pressure_ratio(pe_over_pc: float, g: float) -> float:
    if not 0.0 < pe_over_pc < 1.0:
        raise ValueError("pe/pc must be between 0 and 1")
    return math.sqrt(2.0 / (g - 1.0) * (pe_over_pc ** (-(g - 1.0) / g) - 1.0))


def cf_vac(eps: float, g: float) -> float:
    """Vacuum thrust coefficient of an ideal nozzle with area ratio eps."""
    ma = mach_from_area_ratio(eps, g)
    pr = pressure_ratio(ma, g)
    return big_gamma(g) * math.sqrt(2.0 * g / (g - 1.0) * (1.0 - pr ** ((g - 1.0) / g))) + pr * eps


def gamma_from_cf_vac(cf: float, eps: float) -> float:
    """The gamma for which the ideal Cf_vac at `eps` equals `cf` (Cf_vac falls as gamma rises)."""
    lo, hi = GAMMA_MIN, GAMMA_MAX
    f_lo, f_hi = cf_vac(eps, lo) - cf, cf_vac(eps, hi) - cf
    if f_lo < 0.0:
        return lo
    if f_hi > 0.0:
        return hi
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if cf_vac(eps, mid) - cf > 0.0:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-14:
            break
    return 0.5 * (lo + hi)


def nozzle(g: float, pc: float, eps: float | None = None, pe: float | None = None, pa: float = 0.0) -> dict:
    """Ideal nozzle for one exit condition (give eps or pe). Returns eps, exit Mach, pe, the vacuum
    and ambient thrust coefficients and the exit-velocity coefficient c_e/c*."""
    if (eps is None) == (pe is None):
        raise ValueError("give exactly one of eps or pe")
    if eps is not None:
        ma = mach_from_area_ratio(float(eps), g)
    else:
        ma = mach_from_pressure_ratio(float(pe) / pc, g)
    e = area_ratio(ma, g)
    pr = pressure_ratio(ma, g)
    cf_mom = big_gamma(g) * math.sqrt(2.0 * g / (g - 1.0) * (1.0 - pr ** ((g - 1.0) / g)))
    cfv = cf_mom + pr * e
    return {"eps": e, "Me": ma, "pe_Pa": pr * pc, "Te_over_Tc": temperature_ratio(ma, g), "Cf_mom": cf_mom,
            "Cf_vac": cfv, "Cf_amb": cfv - pa / pc * e,
            "Tt_over_Tc": 2.0 / (g + 1.0), "pt_over_pc": (2.0 / (g + 1.0)) ** (g / (g - 1.0))}
