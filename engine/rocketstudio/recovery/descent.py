"""STR-04, STR-06 (T14): drag areas of parachutes and streamers, the steady descent rate, and parachute sizing for a
target descent rate.

Steady descent: the weight equals the drag, m g = 1/2 rho v^2 (Cd S), so v = sqrt(2 m g / (rho Cd S)); for a canopy of
nominal diameter D, S = pi D^2 / 4 and the diameter for a rate v is D = sqrt(8 m g / (pi rho Cd v^2)) (Knacke, NWC TP 6575,
p. 5-128 and p. 5-129; validation V-REC-01).

Streamers: a correlation (ESTIMATE). Niskanen, OpenRocket technical documentation 13.05 (2013), Appendix C, eq. C.6,
fitted to wind-tunnel measurements of polyethylene and other streamers at 6 to 12 m/s:
    Cd = 0.034 ((rho_m + 25 g/m^2) / 105 g/m^2) ((l + 1 m) / l),  reference area w l
with rho_m the material's surface density and l the length; its validation set had 12 to 27 % error in Cd (10 to 15 % in
descent rate). The correlation is labelled as such wherever it is shown.
"""

from __future__ import annotations

import math

from ..flight.atmosphere import G0

STREAMER_METHOD = ("streamer drag: correlation of Niskanen 2013, Appendix C eq. C.6 (wind-tunnel fit, 12-27 % error in Cd); "
                   "ESTIMATE")
STREAMER_DEFAULT_SURFACE_KG_M2 = 0.080     # the fit's material: 80 g/m2 polyethylene (eq. C.4)
PARACHUTE_CD_AUTO = 0.8                    # a flat circular canopy on its nominal area, the design model's default


def parachute_cda(diameter_m: float, cd: float) -> float:
    """STR-04: drag area Cd S of a canopy of nominal diameter D (S = pi D^2 / 4)."""
    return cd * math.pi * diameter_m * diameter_m / 4.0


def terminal_velocity(mass_kg: float, cda_m2: float, rho: float, g: float = G0) -> float:
    """STR-06: steady descent rate v = sqrt(2 m g / (rho Cd S))."""
    if cda_m2 <= 0 or rho <= 0:
        return math.inf
    return math.sqrt(2.0 * mass_kg * g / (rho * cda_m2))


def diameter_for_rate(mass_kg: float, rate_m_s: float, cd: float, rho: float, g: float = G0) -> float:
    """STR-04: nominal diameter for a target descent rate, D = sqrt(8 m g / (pi rho Cd v^2)) (V-REC-01)."""
    if mass_kg <= 0 or rate_m_s <= 0 or cd <= 0 or rho <= 0:
        raise ValueError("mass, rate, Cd and density must be positive")
    return math.sqrt(8.0 * mass_kg * g / (math.pi * rho * cd * rate_m_s * rate_m_s))


def streamer_cd(length_m: float, width_m: float, surface_density_kg_m2: float | None) -> float:
    """STR-04 (correlation, ESTIMATE): Niskanen 2013 eq. C.6, on the strip area w l. Surface density in kg/m^2 (None: the
    fit's 80 g/m^2)."""
    if length_m <= 0 or width_m <= 0:
        return 0.0
    rho_m = STREAMER_DEFAULT_SURFACE_KG_M2 if surface_density_kg_m2 is None else surface_density_kg_m2
    return 0.034 * ((rho_m + 0.025) / 0.105) * ((length_m + 1.0) / length_m)


def streamer_cda(length_m: float, width_m: float, surface_density_kg_m2: float | None) -> float:
    return streamer_cd(length_m, width_m, surface_density_kg_m2) * length_m * width_m
