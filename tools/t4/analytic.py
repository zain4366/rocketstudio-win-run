"""Analytic references for the T4 CFD checks (independent of app/ui/gpu/cases.js).

- exact Riemann solver for the Euler equations (Toro 2009, ch. 4) for the Sod tube
- isentropic area-Mach relation and its inverse
- normal-shock relations; quasi-1D back pressure for a shock at a given area ratio
- theta-beta-M oblique-shock relation (weak branch)
- conical-nozzle divergence factor lambda = (1 + cos a)/2
Standard library only.
"""

from __future__ import annotations

import math


# ------------------------------------------------------------------ isentropic, 1-D

def area_ratio(M: float, g: float) -> float:
    return ((2 / (g + 1)) * (1 + 0.5 * (g - 1) * M * M)) ** ((g + 1) / (2 * (g - 1))) / M


def mach_from_area(ar: float, g: float, supersonic: bool) -> float:
    """Inverse of area_ratio by bisection on the chosen branch (monotone there; 200 halvings reach
    machine precision)."""
    if ar <= 1.0:
        return 1.0
    lo, hi = (1.0, 100.0) if supersonic else (1e-12, 1.0)
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if (area_ratio(mid, g) > ar) == supersonic:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def p_over_p0(M: float, g: float) -> float:
    return (1 + 0.5 * (g - 1) * M * M) ** (-g / (g - 1))


def rho_over_rho0(M: float, g: float) -> float:
    return (1 + 0.5 * (g - 1) * M * M) ** (-1 / (g - 1))


def mass_flux_star(p0: float, rho0: float, g: float) -> float:
    """rho* a* (choked mass flux per unit area) from stagnation conditions."""
    rs = rho0 * (2 / (g + 1)) ** (1 / (g - 1))
    ps = p0 * (2 / (g + 1)) ** (g / (g - 1))
    return rs * math.sqrt(g * ps / rs)


# ------------------------------------------------------------------ shocks

def normal_shock(M1: float, g: float) -> dict:
    M2 = math.sqrt((1 + 0.5 * (g - 1) * M1 * M1) / (g * M1 * M1 - 0.5 * (g - 1)))
    p21 = 1 + 2 * g / (g + 1) * (M1 * M1 - 1)
    r21 = (g + 1) * M1 * M1 / ((g - 1) * M1 * M1 + 2)
    p0r = (r21 ** (g / (g - 1))) * ((1 / p21) ** (1 / (g - 1)))
    return {"M2": M2, "p2_p1": p21, "rho2_rho1": r21, "p02_p01": p0r}


def back_pressure_for_shock(As: float, Ae: float, g: float, p0: float = 1.0) -> dict:
    M1 = mach_from_area(As, g, True)
    ns = normal_shock(M1, g)
    Me = mach_from_area(Ae * ns["p02_p01"], g, False)  # A*_2 = A*_1 / (p02/p01)
    return {"M1": M1, "Me": Me, "pb": p0 * ns["p02_p01"] * p_over_p0(Me, g), **ns}


def shock_area_for_back_pressure(pb: float, Ae: float, g: float, p0: float = 1.0) -> float:
    """Inverse of back_pressure_for_shock by bisection (pb falls as the shock moves out)."""
    lo, hi = 1.0 + 1e-9, Ae
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if back_pressure_for_shock(mid, Ae, g, p0)["pb"] > pb:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def theta_from_beta(beta: float, M: float, g: float) -> float:
    return math.atan(2 / math.tan(beta) * (M * M * math.sin(beta) ** 2 - 1)
                     / (M * M * (g + math.cos(2 * beta)) + 2))


def oblique_shock(M1: float, theta_deg: float, g: float) -> dict:
    """Weak-branch shock angle by bisection between the Mach angle and the max-deflection angle."""
    th = math.radians(theta_deg)
    mu = math.asin(1 / M1)
    # max-deflection angle: scan then refine
    best, bmax = -1.0, mu
    for k in range(1, 20000):
        b = mu + (math.pi / 2 - mu) * k / 20000
        t = theta_from_beta(b, M1, g)
        if t > best:
            best, bmax = t, b
    if th > best:
        raise ValueError("detached shock")
    lo, hi = mu, bmax
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if theta_from_beta(mid, M1, g) < th:
            lo = mid
        else:
            hi = mid
    beta = 0.5 * (lo + hi)
    Mn1 = M1 * math.sin(beta)
    ns = normal_shock(Mn1, g)
    M2 = ns["M2"] / math.sin(beta - th)
    return {"beta_deg": math.degrees(beta), "p2_p1": ns["p2_p1"], "rho2_rho1": ns["rho2_rho1"], "M2": M2}


def lambda_conical(alpha_deg: float) -> float:
    return 0.5 * (1 + math.cos(math.radians(alpha_deg)))


# ------------------------------------------------------------------ exact Riemann solver (Toro ch. 4)

def _fK(p, rK, pK, cK, g):
    if p > pK:
        A = 2 / ((g + 1) * rK)
        B = (g - 1) / (g + 1) * pK
        f = (p - pK) * math.sqrt(A / (p + B))
        df = math.sqrt(A / (B + p)) * (1 - (p - pK) / (2 * (B + p)))
    else:
        f = 2 * cK / (g - 1) * ((p / pK) ** ((g - 1) / (2 * g)) - 1)
        df = 1 / (rK * cK) * (p / pK) ** (-(g + 1) / (2 * g))
    return f, df


def riemann_star(L, R, g):
    rL, uL, pL = L
    rR, uR, pR = R
    cL, cR = math.sqrt(g * pL / rL), math.sqrt(g * pR / rR)
    p = max(1e-8, 0.5 * (pL + pR) - 0.125 * (uR - uL) * (rL + rR) * (cL + cR))
    for _ in range(100):
        fL, dL = _fK(p, rL, pL, cL, g)
        fR, dR = _fK(p, rR, pR, cR, g)
        pn = p - (fL + fR + uR - uL) / (dL + dR)
        pn = max(pn, 1e-10)
        if abs(pn - p) / (0.5 * (pn + p)) < 1e-14:
            p = pn
            break
        p = pn
    fL, _ = _fK(p, rL, pL, cL, g)
    fR, _ = _fK(p, rR, pR, cR, g)
    u = 0.5 * (uL + uR) + 0.5 * (fR - fL)
    return p, u


def riemann_sample(L, R, g, xi):
    """State (rho, u, p) at x/t = xi."""
    rL, uL, pL = L
    rR, uR, pR = R
    cL, cR = math.sqrt(g * pL / rL), math.sqrt(g * pR / rR)
    ps, us = riemann_star(L, R, g)
    gm = (g - 1) / (g + 1)
    if xi <= us:  # left of contact
        if ps > pL:  # left shock
            rs = rL * ((ps / pL + gm) / (gm * ps / pL + 1))
            S = uL - cL * math.sqrt((g + 1) / (2 * g) * ps / pL + (g - 1) / (2 * g))
            return (rL, uL, pL) if xi <= S else (rs, us, ps)
        rs = rL * (ps / pL) ** (1 / g)
        cs = cL * (ps / pL) ** ((g - 1) / (2 * g))
        if xi <= uL - cL:
            return (rL, uL, pL)
        if xi >= us - cs:
            return (rs, us, ps)
        u = 2 / (g + 1) * (cL + (g - 1) / 2 * uL + xi)
        c = 2 / (g + 1) * (cL + (g - 1) / 2 * (uL - xi))
        r = rL * (c / cL) ** (2 / (g - 1))
        return (r, u, pL * (c / cL) ** (2 * g / (g - 1)))
    if ps > pR:  # right shock
        rs = rR * ((ps / pR + gm) / (gm * ps / pR + 1))
        S = uR + cR * math.sqrt((g + 1) / (2 * g) * ps / pR + (g - 1) / (2 * g))
        return (rR, uR, pR) if xi >= S else (rs, us, ps)
    rs = rR * (ps / pR) ** (1 / g)
    cs = cR * (ps / pR) ** ((g - 1) / (2 * g))
    if xi >= uR + cR:
        return (rR, uR, pR)
    if xi <= us + cs:
        return (rs, us, ps)
    u = 2 / (g + 1) * (-cR + (g - 1) / 2 * uR + xi)
    c = 2 / (g + 1) * (cR - (g - 1) / 2 * (uR - xi))
    r = rR * (c / cR) ** (2 / (g - 1))
    return (r, u, pR * (c / cR) ** (2 * g / (g - 1)))


def sod_exact(xs, t=0.2, x0=0.5, g=1.4, L=(1.0, 0.0, 1.0), R=(0.125, 0.0, 0.1)):
    ps, us = riemann_star(L, R, g)
    rR, uR, pR = R
    cR = math.sqrt(g * pR / rR)
    S = uR + cR * math.sqrt((g + 1) / (2 * g) * ps / pR + (g - 1) / (2 * g))
    prof = [riemann_sample(L, R, g, (x - x0) / t) for x in xs]
    gm = (g - 1) / (g + 1)
    rsL = L[0] * (ps / L[2]) ** (1 / g)
    rsR = rR * ((ps / pR + gm) / (gm * ps / pR + 1))
    return {"profile": prof, "p_star": ps, "u_star": us, "shock_speed": S,
            "x_shock": x0 + S * t, "x_contact": x0 + us * t, "rho_starL": rsL, "rho_starR": rsR}


if __name__ == "__main__":
    e = sod_exact([0.5])
    print(f"Sod: p* {e['p_star']:.5f} u* {e['u_star']:.5f} rho*L {e['rho_starL']:.5f} rho*R {e['rho_starR']:.5f} "
          f"shock x {e['x_shock']:.5f}")
    print(f"area 2.024 g1.4 sup: M {mach_from_area(2.024, 1.4, True):.5f}")
    print(f"area 10 g1.2 sup: M {mach_from_area(10, 1.2, True):.5f}")
    print("back pressure As 1.5 Ae 2.024:", back_pressure_for_shock(1.5, 2.024, 1.4))
    print("wedge M2.5 15deg:", oblique_shock(2.5, 15, 1.4))
    print("lambda 15:", lambda_conical(15))
