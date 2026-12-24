"""AER-03, AER-08: roll forcing and damping, pitch damping, dynamic stability and the roll-pitch
resonance warning.

Roll (Niskanen 2013 section 3.3):
  forcing   C_lf = N (y_MAC + r_t) (CN_alpha)_1 delta / d                                  (3.66)
  damping   C_ld = N CN_alpha0 omega / (A_ref d v0) sum c_i xi_i^2 dxi, CN_alpha0 = 2 pi / beta  (3.67-3.69)
            supersonic: N / (A_ref d) sum CP_i c_i xi_i dxi (3.72), CP_i the difference between the two sides at
            eta_i = omega xi_i / v0, 2 (K1 eta_i + K3 eta_i^3), half of it behind the Mach line from the tip, as the fin's
            lift (barrowman, FR-T12-01)
  the strip sum is exact for trapezoidal (3.70) and elliptical (3.71) fins
  equilibrium roll frequency f_eq = A_ref beta v0 (y_MAC + r_t) (CN_alpha)_1 delta / (4 pi^2 sum c xi^2 dxi)   (3.73)
  (y_MAC measured from the root; the moment arm from the axis is y_MAC + r_t, as in 3.66).
Pitch damping (Niskanen 2013 section 3.2.3), coefficients at pitch rate omega:
  body portion fore or aft of the CG, length l, mean radius r_t:  0.55 l^4 r_t omega^2 / (A_ref d v0^2)   (3.59)
  fins at distance xi from the CG:  0.6 min(N, 4) A_fin xi^3 omega^2 / (A_ref d v0^2)                    (3.60)
Dynamic stability (AER-08; the linear pitch model of Mandell, Caporaso and Bengen, Topics in Advanced Model
Rocketry, MIT Press 1973, ch. 9-11, as written by Box, Bishop and Hunt, Estimating the dynamic and
aerodynamic parameters of passively controlled high power rockets for flight simulation, 2009):
  corrective moment coefficient  C1 = 1/2 rho v^2 A_ref CN_alpha (x_CP - x_CG)                (N m / rad)
  damping moment coefficient     C2 = 1/2 rho v A_ref sum_i CN_alpha,i (x_i - x_CG)^2 + mdot (x_nozzle - x_CG)^2
                                                                                               (N m s / rad)
  natural frequency  omega_n = sqrt(C1 / I_L);  damping ratio  zeta = C2 / (2 sqrt(C1 I_L))
Roll-pitch resonance (AER-08): warned wherever the roll rate crosses the pitch natural frequency along a
flight (both in rad/s), and named with the time.
"""

from __future__ import annotations

import math

import numpy as np

from . import barrowman as bm
from . import geometry as geo


def roll_forcing(f: geo.FinSet, mach: float, aref: float, dref: float, cant: float | None = None) -> float:
    """AER-03: roll forcing coefficient of one fin set (all its fins and set instances), eq. 3.66."""
    d = f.cant if cant is None else cant
    c1 = bm.fin_cna1(f, mach, aref)
    return f.fin_count * f.sets * (f.mac_span + f.body_radius) * c1 * d / dref if dref > 0 else 0.0


def roll_damping(f: geo.FinSet, mach: float, aref: float, dref: float, omega: float, v0: float) -> float:
    """AER-03: roll damping coefficient of one fin set at roll rate omega (rad/s), eqs. 3.69 and 3.72."""
    if v0 <= 0 or aref <= 0 or dref <= 0:
        return 0.0
    n = f.fin_count * f.sets
    if mach < 1.0:
        cna0 = 2 * math.pi / max(math.sqrt(1 - mach * mach), 1e-3)
        return n * cna0 * omega / (aref * dref * v0) * f.roll_sum
    ys = f.strips_y
    if len(ys) == 0:
        return 0.0
    k1, k3 = bm.busemann_k(mach)
    dy = ys[1] - ys[0] if len(ys) > 1 else f.span
    xi = f.body_radius + ys
    eta = omega * xi / v0
    return n * float(np.sum(2.0 * (k1 * eta + k3 * eta ** 3) * bm.lifting_chords(f, mach) * xi) * dy) / (aref * dref)


def equilibrium_roll(f: geo.FinSet, mach: float, aref: float, v0: float, cant: float | None = None) -> float:
    """AER-03: equilibrium roll frequency (Hz) of one fin set, eq. 3.73 (subsonic)."""
    d = f.cant if cant is None else cant
    b = max(math.sqrt(abs(1 - mach * mach)), 1e-3)
    c1 = bm.fin_cna1(f, mach, aref)
    return aref * b * v0 * (f.mac_span + f.body_radius) * c1 * d / (4 * math.pi ** 2 * f.roll_sum) if f.roll_sum > 0 else 0.0


def solve_equilibrium_roll(f: geo.FinSet, mach: float, aref: float, dref: float, v0: float, cant: float | None = None) -> float:
    """AER-03: the roll rate (rad/s) at which forcing equals damping, found numerically (any Mach)."""
    target = roll_forcing(f, mach, aref, dref, cant)
    if target == 0:
        return 0.0
    lo, hi = 0.0, 1.0
    sgn = 1.0 if target > 0 else -1.0
    while sgn * roll_damping(f, mach, aref, dref, sgn * hi, v0) < abs(target) and hi < 1e6:
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if sgn * roll_damping(f, mach, aref, dref, sgn * mid, v0) < abs(target):
            lo = mid
        else:
            hi = mid
    return sgn * 0.5 * (lo + hi)


def pitch_damping_body(length: float, r_mean: float, omega: float, v0: float, aref: float, dref: float) -> float:
    """Niskanen eq. 3.59."""
    return 0.55 * length ** 4 * r_mean * omega ** 2 / (aref * dref * v0 ** 2) if v0 > 0 else 0.0


def pitch_damping_fins(n: int, a_fin: float, xi: float, omega: float, v0: float, aref: float, dref: float) -> float:
    """Niskanen eq. 3.60 (N > 4 counts as 4)."""
    return 0.6 * min(n, 4) * a_fin * abs(xi) ** 3 * omega ** 2 / (aref * dref * v0 ** 2) if v0 > 0 else 0.0


def pitch_damping(m: geo.AeroModel, x_cg: float, omega: float, v0: float) -> dict:
    """AER-03: pitch damping moment coefficient of the rocket (body fore and aft of the CG, fins), eqs. 3.58-3.60."""
    aref, dref = m.ref_area, m.ref_length
    x0, x1 = m.x_front, m.x_front + m.length
    fore_l, aft_l = max(x_cg - x0, 0.0), max(x1 - x_cg, 0.0)

    def mean_r(a, b):
        tot = w = 0.0
        for p in m.bodies:
            for (x, _, _) in p.instances[:1]:
                lo, hi = max(a, x), min(b, x + p.length)
                if hi > lo:
                    tot += (p.r_fore + p.r_aft) / 2 * (hi - lo)
                    w += hi - lo
        return tot / w if w > 0 else 0.0
    body = pitch_damping_body(fore_l, mean_r(x0, x_cg), omega, v0, aref, dref) + \
        pitch_damping_body(aft_l, mean_r(x_cg, x1), omega, v0, aref, dref)
    fins = 0.0
    for f in m.fins:
        xi = f.x_root + f.mac_lead + 0.25 * f.mac_length - x_cg
        fins += pitch_damping_fins(f.fin_count, f.area, xi, omega, v0, aref, dref) * f.sets
    return {"body": body, "fins": fins, "total": body + fins}


def moment_coefficients(rows: list, cna: float, x_cp: float, x_cg: float, rho: float, v: float, aref: float,
                        mdot: float = 0.0, x_nozzle: float | None = None) -> tuple[float, float]:
    """AER-08: corrective C1 (N m/rad) and damping C2 (N m s/rad) moment coefficients (module text)."""
    c1 = 0.5 * rho * v * v * aref * cna * (x_cp - x_cg)
    c2a = 0.5 * rho * v * aref * sum(r["cna"] * (r["cp_x"] - x_cg) ** 2 for r in rows)
    c2r = mdot * (x_nozzle - x_cg) ** 2 if (mdot and x_nozzle is not None) else 0.0
    return c1, c2a + c2r


def natural_frequency(c1: float, inertia: float) -> float:
    """AER-08: pitch natural frequency (rad/s); 0 when the rocket is not statically stable."""
    return math.sqrt(c1 / inertia) if c1 > 0 and inertia > 0 else 0.0


def damping_ratio(c1: float, c2: float, inertia: float) -> float:
    """AER-08: pitch damping ratio; nan when the rocket is not statically stable."""
    return c2 / (2.0 * math.sqrt(c1 * inertia)) if c1 > 0 and inertia > 0 else float("nan")


def resonance_warnings(t, roll_rate, omega_n, min_rate: float = 1.0) -> list:
    """AER-08: a warning wherever the roll rate (rad/s, absolute) crosses the pitch natural frequency (rad/s)."""
    out = []
    for i in range(1, len(t)):
        a0, a1 = abs(roll_rate[i - 1]) - omega_n[i - 1], abs(roll_rate[i]) - omega_n[i]
        if max(abs(roll_rate[i - 1]), abs(roll_rate[i])) < min_rate or omega_n[i] <= 0 or omega_n[i - 1] <= 0:
            continue
        if a0 == 0 or a0 * a1 < 0:
            w = a0 / (a0 - a1) if a0 != a1 else 0.0
            tc = t[i - 1] + w * (t[i] - t[i - 1])
            out.append({"code": "ROLL_PITCH_RESONANCE", "time_s": tc,
                        "message": f"roll rate crosses the pitch natural frequency at t = {tc:.2f} s (roll-pitch resonance, AER-08)"})
    return out
