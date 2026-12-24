"""STR-10: buckling of the body tubes under thrust and drag, alone and with the bending moment.

Column (Euler): P = pi^2 E I / (k L)^2, the whole rocket as one column with the tube's own bending stiffness; k = 1 (both ends
pinned) by default, conservative for a free body whose axial load dies away toward the nose.

Shell (local wrinkling): NASA SP-8007, "Buckling of thin-walled circular cylinders" (revised August 1968), section 4.2:

    sigma_cl = E / sqrt(3 (1 - mu^2)) t / r,   phi = (1/16) sqrt(r / t)  for r / t < 1500
    axial    gamma = 1 - 0.901 (1 - e^-phi)    (eq. 5, 6)
    bending  gamma = 1 - 0.731 (1 - e^-phi)    (eq. 9)
    together P / P_cr + M / M_cr = 1           (4.2.5)

with P_cr = 2 pi r t sigma, M_cr = pi r^2 t sigma and r the radius of the wall's middle surface. The report warns that its
lower bound may be unconservative for L / r above about 5, where few tests existed.
"""

from __future__ import annotations

import math

R_T_MAX = 1500.0
L_R_TESTED = 5.0


def shell(r: float, t: float, E: float, nu: float) -> dict:
    """STR-10: correlation factors and critical stresses of a thin cylinder of mean radius r."""
    phi = math.sqrt(r / t) / 16.0
    cl = E / math.sqrt(3.0 * (1.0 - nu * nu)) * t / r
    ga, gb = 1.0 - 0.901 * (1.0 - math.exp(-phi)), 1.0 - 0.731 * (1.0 - math.exp(-phi))
    return {"radius_m": r, "thickness_m": t, "E_Pa": E, "poisson": nu, "gamma_axial": ga, "gamma_bending": gb,
            "sigma_axial": ga * cl, "sigma_bending": gb * cl, "axial_critical_N": ga * cl * 2 * math.pi * r * t,
            "moment_critical_N_m": gb * cl * math.pi * r * r * t}


def euler(E: float, I: float, length: float, k: float = 1.0) -> float:
    """STR-10: Euler's load of a column."""
    return math.pi ** 2 * E * I / (k * length) ** 2 if length > 0 else math.inf


def interaction(axial: float, axial_critical: float, moment: float, moment_critical: float) -> float:
    """STR-10: P / P_cr + M / M_cr (tension does not count)."""
    return max(axial, 0.0) / axial_critical + abs(moment) / moment_critical
