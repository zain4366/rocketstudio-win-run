"""STR-11 (T14): parachute opening shock and inflation time by the Knacke method, the zippering flag's inputs, and the
shock cord's energy-absorption sizing.

Knacke, T. W., Parachute Recovery Systems Design Manual, NWC TP 6575 (1991):
  fill time       tf = n D0 / v (Section 5.4.3, p. 5-43), fill constant n = 4.0 for standard-porosity solid flat circular
                  canopies, 2.5 for low porosity
  opening force   F = (CdS)p q Cx X1 (Section 5.4.6; Table 5-7, validation V-REC-02), Cx the opening-force coefficient
                  (1.7 in Table 5-7 for a solid flat canopy, infinite mass), X1 the force-reduction factor
  X1 (Pflanz)     Method 2 (p. 5-58): the ballistic parameter A = 2 W / ((CdS)p rho g v tf) and the drag area growing as
                  (t / tf)^n during the fill (n = 1 ribbon and ringslot, n = 2 solid cloth flat circular). With gravity
                  left out during the fill, m dv/dt = -1/2 rho v^2 (CdS)p (t/tf)^n integrates to
                      v / v1 = 1 / (1 + tau^(n+1) / ((n+1) A)),  tau = t / tf
                  and the force over its steady value at v1 is g(tau) = tau^n (v/v1)^2. X1 is the maximum of g on [0, 1]:
                  at tau*^(n+1) = n (n+1) A / (n+2) when that is below 1, X1 = tau*^n ((n+2) / (2n+2))^2; otherwise at
                  tau = 1, X1 = 1 / (1 + 1/((n+1) A))^2. Infinite mass (A -> infinity) gives X1 = 1, as Table 5-7 says.

Shock cord (ADR-014 decision 7): the cord is a linear spring of stiffness k = F_b / (eps L) (breaking strength F_b reached
at elongation eps over length L). It must absorb the snatch energy E = 1/2 m v^2 of the descending mass m at the deployment
speed v (worst case: the canopy side stops while the rest runs on); its peak force is sqrt(2 E k), and the shortest cord
whose peak force stays at F_b / SF is L_min = 2 E SF^2 / (F_b eps). The energy is an upper bound (drag during the stretch
and the canopy's own give are left out): ESTIMATE.
"""

from __future__ import annotations

import math

RHO0 = 1.225                  # kg/m3, PLAN 8.1 (equivalent airspeed reference)
FILL_N_STANDARD = 4.0         # Knacke p. 5-43
FILL_N_LOW_POROSITY = 2.5
GROWTH_N_SOLID = 2            # Knacke p. 5-58: solid cloth, flat circular
CX_SOLID_FLAT = 1.7           # Knacke Table 5-7
METHOD = ("opening force F = CdS q Cx X1 (Knacke 1991, 5.4.6), X1 by Pflanz's method with the drag area growing as (t/tf)^2 "
          "(solid cloth), fill time tf = n D0 / v with n = 4.0 (p. 5-43); gravity during the fill and canopy mass left out: ESTIMATE")


def q_from_eas(v_eas_m_s: float) -> float:
    """Dynamic pressure from the equivalent airspeed (sea-level density, PLAN 8.1)."""
    return 0.5 * RHO0 * v_eas_m_s * v_eas_m_s


def fill_time(diameter_m: float, speed_m_s: float, n: float = FILL_N_STANDARD) -> float:
    """STR-11: canopy fill (inflation) time tf = n D0 / v (Knacke p. 5-43)."""
    return n * diameter_m / speed_m_s if speed_m_s > 0 else math.inf


def ballistic_parameter(mass_kg: float, cds_m2: float, rho: float, speed_m_s: float, tf_s: float) -> float:
    """Knacke p. 5-58: A = 2 W / ((CdS)p rho g v tf) = 2 m / ((CdS)p rho v tf)."""
    den = cds_m2 * rho * speed_m_s * tf_s
    return 2.0 * mass_kg / den if den > 0 else math.inf


def pflanz_x1(a: float, n: float = GROWTH_N_SOLID) -> float:
    """STR-11: Pflanz force-reduction factor X1 for the ballistic parameter A and drag-area growth exponent n (closed form of
    the maximum, see the module docstring)."""
    if not a > 0:
        return 0.0
    if math.isinf(a):
        return 1.0
    ts = n * (n + 1) * a / (n + 2)                         # tau*^(n+1)
    if ts < 1.0:
        return ts ** (n / (n + 1)) * ((n + 2) / (2 * n + 2)) ** 2
    return 1.0 / (1.0 + 1.0 / ((n + 1) * a)) ** 2


def opening_force(cds_m2: float, q_pa: float, cx: float, x1: float) -> float:
    """STR-11: F = (CdS)p q Cx X1 (Knacke 5.4.6; V-REC-02)."""
    return cds_m2 * q_pa * cx * x1


def shock(cds_m2: float, mass_kg: float, speed_m_s: float, rho: float, diameter_m: float, n_fill: float = FILL_N_STANDARD,
          n_growth: float = GROWTH_N_SOLID, cx: float = CX_SOLID_FLAT) -> dict:
    """STR-11: one canopy's opening: q, fill time, A, X1 and the force (N), with the deceleration it gives (g)."""
    q = 0.5 * rho * speed_m_s * speed_m_s
    tf = fill_time(diameter_m, speed_m_s, n_fill)
    a = ballistic_parameter(mass_kg, cds_m2, rho, speed_m_s, tf)
    x1 = pflanz_x1(a, n_growth)
    f = opening_force(cds_m2, q, cx, x1)
    return {"q_Pa": q, "fill_time_s": tf, "fill_n": n_fill, "growth_n": n_growth, "cx": cx, "ballistic_A": a, "x1": x1, "force_N": f,
            "decel_g": f / (mass_kg * 9.80665) if mass_kg > 0 else math.inf}


def cord_peak_force(energy_j: float, breaking_n: float, elongation: float, length_m: float) -> float:
    """Peak force of a linear cord absorbing `energy_j`: sqrt(2 E k), k = F_b / (eps L)."""
    if length_m <= 0 or elongation <= 0:
        return math.inf
    return math.sqrt(2.0 * energy_j * breaking_n / (elongation * length_m))


def cord_min_length(energy_j: float, breaking_n: float, elongation: float, factor: float) -> float:
    """STR-11: the shortest cord whose peak force stays at F_b / SF: L_min = 2 E SF^2 / (F_b eps)."""
    return 2.0 * energy_j * factor * factor / (breaking_n * elongation)
