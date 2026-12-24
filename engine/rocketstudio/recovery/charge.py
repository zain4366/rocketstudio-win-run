"""STR-05 (T14): ejection-charge estimate by the ideal-gas law, labelled "estimate — ground-test it".

The bay is a cylinder of inner diameter d and length L closed by a bulkhead or the nose cone's shoulder: the pressure rise p
pushes on the area A = pi d^2 / 4 with the force p A, and the gas needed is m = p V / (R T), V = A L.

Black powder: R = 22.16 ft lbf/(lbm R) and T = 3307 R, the values in common use (Nakka, Appendix H, 2024); validated against
a published worked example (V-REC-03). CO2: R = R* / M(CO2) at the bay's temperature (default 20 C), the cartridge's
gas expanding into the bay. The ideal-gas estimate leaves out heat loss to the bay walls, gas leaking past the coupler,
incomplete burning and the bay's free volume taken by the parachute: real charges are found by ground tests.
"""

from __future__ import annotations

import math

LABEL = "estimate — ground-test it"
FT, LBM, LBF = 0.3048, 0.45359237, 4.4482216152605
R_BP = 22.16 * LBF * FT / LBM * 1.8            # J/(kg K): 22.16 ft lbf/(lbm R), R = 5/9 K
T_BP = 3307.0 / 1.8                            # K: 3307 R
R_UNIVERSAL = 8.314462618                      # J/(mol K), PLAN 8.1
M_CO2 = 0.0440095                              # kg/mol
R_CO2 = R_UNIVERSAL / M_CO2
CO2_CARTRIDGES_G = (8.0, 12.0, 16.0, 25.0, 38.0, 45.0)
PSI = 6894.757293168
METHOD = ("ideal gas p V = m R T in the bay (pi d^2 / 4 x L); black powder R = 22.16 ft lbf/(lbm R), T = 3307 R; CO2 at the bay "
          "temperature. Heat loss, leaks, unburnt powder and the volume the parachute takes are left out: " + LABEL)


def area(diameter_m: float) -> float:
    return math.pi * diameter_m * diameter_m / 4.0


def pressure_for_force(force_n: float, diameter_m: float) -> float:
    """STR-05: pressure rise that pushes the bulkhead (diameter d) with `force_n`."""
    return force_n / area(diameter_m)


def bp_mass_kg(pressure_pa: float, volume_m3: float) -> float:
    """STR-05: black-powder mass for a pressure rise in a volume, m = p V / (R T) (V-REC-03)."""
    return pressure_pa * volume_m3 / (R_BP * T_BP)


def co2_mass_kg(pressure_pa: float, volume_m3: float, temperature_k: float = 293.15) -> float:
    """STR-05: CO2 mass for a pressure rise in a volume at the bay's temperature."""
    return pressure_pa * volume_m3 / (R_CO2 * temperature_k)


def size(diameter_m: float, length_m: float, pressure_pa: float, temperature_k: float = 293.15) -> dict:
    """STR-05: the charge for a bay: black powder and CO2 masses, the force on the bulkhead, the smallest common CO2
    cartridge that holds the CO2 needed, labelled LABEL."""
    a = area(diameter_m)
    v = a * length_m
    bp = bp_mass_kg(pressure_pa, v)
    co2 = co2_mass_kg(pressure_pa, v, temperature_k)
    cart = next((c for c in CO2_CARTRIDGES_G if c >= co2 * 1000.0), None)
    return {"diameter_m": diameter_m, "length_m": length_m, "volume_m3": v, "pressure_Pa": pressure_pa, "pressure_psi": pressure_pa / PSI,
            "force_N": pressure_pa * a, "bp_g": bp * 1000.0, "co2_g": co2 * 1000.0, "co2_cartridge_g": cart, "label": LABEL,
            "method": METHOD}
