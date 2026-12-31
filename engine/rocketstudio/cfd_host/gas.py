"""The gas of a flow field and the scales it is solved with (CFD-01; ADR-031 decisions 7 to 9).

One constant ratio of specific heats. The total temperature belongs to the characteristic velocity the engine reports: c* = sqrt(R T0) / G with
G = sqrt(g) (2 / (g + 1)) ^ ((g + 1) / (2 (g - 1))), so that the flow through the throat is the engine's. Viscosity: D. R. Bartz, Jet Propulsion 27 (1957), mu = 1.184e-7 M^0.5 T^0.6 Pa s with M in
g/mol, Prandtl number 4 g / (9 g - 5)."""

from __future__ import annotations

import math
from dataclasses import dataclass

R_UNIVERSAL = 8.31446261815324
BARTZ_MU, BARTZ_EXPONENT = 1.184e-7, 0.6
AMBIENT_T = 288.15


def choked(g: float) -> float:
    return math.sqrt(g) * (2 / (g + 1)) ** ((g + 1) / (2 * (g - 1)))


@dataclass(frozen=True)
class Gas:
    gamma: float
    p0_Pa: float
    cstar_m_s: float
    molar_mass_kg_mol: float

    @property
    def rt0(self) -> float:
        return (self.cstar_m_s * choked(self.gamma)) ** 2

    @property
    def r_specific(self) -> float:
        return R_UNIVERSAL / self.molar_mass_kg_mol

    @property
    def t0_K(self) -> float:
        return self.rt0 / self.r_specific

    @property
    def rho0(self) -> float:
        return self.p0_Pa / self.rt0

    @property
    def velocity(self) -> float:
        """The unit of velocity, sqrt(p0 / rho0)."""
        return math.sqrt(self.rt0)

    @property
    def prandtl(self) -> float:
        return 4 * self.gamma / (9 * self.gamma - 5)

    @property
    def mu0(self) -> float:
        """Pa s at the total temperature."""
        return BARTZ_MU * math.sqrt(self.molar_mass_kg_mol * 1000) * self.t0_K ** BARTZ_EXPONENT

    def throat_reynolds(self, throat_radius_m: float) -> float:
        """With the throat's diameter and the state at Mach 1."""
        g = self.gamma
        t = 2 / (g + 1)
        rho, a = self.rho0 * t ** (1 / (g - 1)), math.sqrt(g * t) * self.velocity
        return rho * a * 2 * throat_radius_m / (self.mu0 * t ** BARTZ_EXPONENT)


# ----------------------------------------------------------------------------- isentropic flow

def area_ratio(m: float, g: float) -> float:
    return ((2 / (g + 1)) * (1 + 0.5 * (g - 1) * m * m)) ** ((g + 1) / (2 * (g - 1))) / m


def mach_of_area(eps, g: float, supersonic):
    """Mach number of an area ratio on either branch; numbers or arrays."""
    import numpy as np
    eps = np.maximum(np.asarray(eps, float), 1.0)
    up = np.broadcast_to(supersonic, eps.shape)
    lo, hi = np.where(up, 1.0, 1e-6), np.where(up, 200.0, 1.0)
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        f = ((2 / (g + 1)) * (1 + 0.5 * (g - 1) * mid * mid)) ** ((g + 1) / (2 * (g - 1))) / mid > eps
        high = f == up
        lo, hi = np.where(high, lo, mid), np.where(high, mid, hi)
    return 0.5 * (lo + hi)


def static(m, g: float):
    """(p / p0, rho / rho0, speed over sqrt(p0 / rho0)) at a Mach number."""
    t = 1 + 0.5 * (g - 1) * m * m
    return t ** (-g / (g - 1)), t ** (-1 / (g - 1)), m * (g / t) ** 0.5


def mach_of_pressure(p: float, g: float) -> float:
    return math.sqrt(max(0.0, 2 / (g - 1) * (p ** (-(g - 1) / g) - 1)))
