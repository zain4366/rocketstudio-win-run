"""LIQ-06, LIQ-10, STR-03: propellant tanks and the gas that empties them.

Tank      V = m / rho / (1 - ullage)     thin wall t = p r SF / S (cylinder), p r SF / 2 S (sphere)
Regulated the gas that leaves a bottle at p0, T0 fills the volume of the propellant at the tank's pressure. An ideal gas in a bottle that ends at p1:
              one temperature throughout   m0 = pt V / (R T0) / (1 - p1 / p0)
              no heat to the bottle        m0 = gamma pt V / (R T0) / (1 - p1 / p0)
          The truth lies between; the bottle's volume uses the real density of the gas at p0, T0.
Blowdown  the gas in the ullage expands: p1 = p0 (V0 / V1)^n, n = 1 or gamma.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from ..solid.case import state as strength_state
from .library import Fluid, LiquidError, pressurant

SAFETY_FACTOR = 2.0                      # on yield, as the motor case (PLAN 8.4)
MEOP_OVER_TANK = 1.10
MIN_WALL = 0.8e-3                        # thinner sheet is hard to weld: guidance
SLENDERNESS = 3.0                        # length over diameter of a cylindrical tank nobody gave a radius for


def volume(mass: float, rho: float, ullage_fraction: float | None = None, ullage_m3: float | None = None) -> dict[str, float]:
    """LIQ-10: the volume of a tank that holds this mass of liquid under its ullage."""
    liquid = mass / rho
    if ullage_m3 is not None:
        v = liquid + ullage_m3
    else:
        u = 0.05 if ullage_fraction is None else ullage_fraction
        if not 0 <= u < 1:
            raise LiquidError("BAD_VALUE", "the ullage is a share of the tank from 0 to 1", field="tanks.ullage_fraction")
        v = liquid / (1.0 - u)
    return {"liquid_m3": liquid, "volume_m3": v, "ullage_m3": v - liquid, "ullage_fraction": 1.0 - liquid / v}


def vessel(v: float, meop: float, shape: str = "cylinder", radius: float | None = None, strength: float = 255e6, density: float = 2700.0, safety_factor: float = SAFETY_FACTOR, wall: float | None = None) -> dict[str, Any]:
    """STR-03 (tanks): size, thin wall and mass of a pressure vessel of volume v; a cylinder has half-sphere ends. `wall` checks a wall you have."""
    if shape not in ("cylinder", "sphere"):
        raise LiquidError("BAD_VALUE", f"unknown tank shape {shape!r}", fix="cylinder or sphere", field="tanks.shape")
    ball = (3.0 * v / (4.0 * math.pi)) ** (1.0 / 3.0)
    if shape == "sphere":
        r, cyl = ball, 0.0
    else:
        # length over diameter: cylinder L, two half spheres: V = pi r^2 L + 4/3 pi r^3 with L + 2 r = SLENDERNESS 2 r
        r = float(radius) if radius else (v / (math.pi * (2.0 * SLENDERNESS - 2.0) + 4.0 * math.pi / 3.0)) ** (1.0 / 3.0)
        cyl = (v - 4.0 / 3.0 * math.pi * r ** 3) / (math.pi * r * r)
        if cyl < -1e-9:
            raise LiquidError("TANK_TOO_WIDE", f"a sphere of this radius alone holds more than the {v * 1e3:.4g} l needed", fix=f"enter a radius below {ball * 1e3:.4g} mm, or choose a sphere", field="tanks.radius_m")
        cyl = max(cyl, 0.0)
    k = 0.5 if shape == "sphere" else 1.0
    need = k * meop * r * safety_factor / strength
    t = float(wall) if wall else max(need, MIN_WALL)
    area = 2.0 * math.pi * r * cyl + 4.0 * math.pi * r * r
    stress = k * meop * r / t
    return {"shape": shape, "volume_m3": v, "radius_m": r, "cylinder_length_m": cyl, "length_m": cyl + 2.0 * r, "meop_Pa": meop, "strength_Pa": strength, "safety_factor": safety_factor, "wall_required_m": need, "wall_m": t,
            "wall_from": "entered" if wall else "strength" if need >= MIN_WALL else f"smallest sheet ({MIN_WALL * 1e3:g} mm)", "stress_Pa": stress, "safety_factor_reached": strength / stress, "state": strength_state(strength / stress * (1.0 + 1e-9), safety_factor),    # a wall made exactly as thick as needed is ok whatever its last digit
            "mass_kg": area * t * density, "thin_wall": t / r <= 0.1, "label": "screening: membrane stress only, no welds, ports or supports"}


def regulated_mass(gas: Mapping[str, float], volume_m3: float, tank_p: float, bottle_p: float, bottle_end_p: float, T: float) -> dict[str, float]:
    """LIQ-06: gas that must be loaded, kg, for the two limits of heat flow into the bottle."""
    if bottle_end_p >= bottle_p:
        raise LiquidError("BOTTLE_TOO_LOW", f"a bottle at {bottle_p / 1e5:.4g} bar cannot feed the tanks: it stops feeding at {bottle_end_p / 1e5:.4g} bar", why=f"the tanks stand at {tank_p / 1e5:.4g} bar and the regulator needs some pressure above that",
                          fix="a fuller bottle, a lower tank pressure, or pumps", field="pressurant.bottle_Pa")
    m = tank_p * volume_m3 / (gas["R_J_kgK"] * T) / (1.0 - bottle_end_p / bottle_p)
    return {"isothermal_kg": m, "adiabatic_kg": gas["gamma"] * m}


def blowdown_end(p0: float, v0: float, v1: float, gamma: float = 1.0) -> float:
    return p0 * (v0 / v1) ** gamma


def bottle(gas_id: str, mass: float, p: float, T: float, vessel_spec: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """A bottle for this mass of gas at p and T, by the real density of the gas."""
    g = pressurant(gas_id)
    rho = Fluid(g["fluid"]).tp(T, p).rho
    return {"gas": gas_id, "mass_kg": mass, "pressure_Pa": p, "temperature_K": T, "density_kg_m3": rho, "compressibility": p / (rho * g["R_J_kgK"] * T), **vessel(mass / rho, p, "sphere", **dict(vessel_spec or {}))}


def gas_in(gas_id: str, v: float, p: float, T: float) -> float:
    """Mass of gas in a volume at p and T."""
    return Fluid(pressurant(gas_id)["fluid"]).tp(T, p).rho * v


def pressurise(spec: Mapping[str, Any], tank_p: Mapping[str, float], displaced: Mapping[str, float], ullage: Mapping[str, float]) -> dict[str, Any]:
    """LIQ-06: the pressurant for both tanks. spec: gas, mode regulated | blowdown, temperature_K, bottle_Pa, bottle_end_Pa, expansion isothermal | adiabatic, margin."""
    g = pressurant(spec.get("gas") or "helium")
    T = float(spec.get("temperature_K") or 293.15)
    hot = (spec.get("expansion") or "adiabatic") == "adiabatic"
    if (spec.get("mode") or "regulated") == "blowdown":
        rows = []
        for s in ("oxidizer", "fuel"):
            v0, v1 = ullage[s], ullage[s] + displaced[s]
            rows.append({"stream": s, "start_Pa": tank_p[s], "end_Pa": blowdown_end(tank_p[s], v0, v1, g["gamma"] if hot else 1.0), "end_isothermal_Pa": blowdown_end(tank_p[s], v0, v1), "end_adiabatic_Pa": blowdown_end(tank_p[s], v0, v1, g["gamma"]),
                         "ratio": v1 / v0, "gas_kg": gas_in(g["id"], v0, tank_p[s], T)})
        return {"mode": "blowdown", "gas": g["id"], "expansion": "adiabatic" if hot else "isothermal", "tanks": rows, "gas_kg": sum(r["gas_kg"] for r in rows), "label": "screening"}
    p0 = float(spec.get("bottle_Pa") or 30.0e6)
    top = max(tank_p.values())
    p1 = float(spec.get("bottle_end_Pa") or 1.5 * top)
    if p1 <= top:
        raise LiquidError("BAD_VALUE", "the bottle must stop above the tanks' pressure", why=f"the regulator feeds tanks at {top / 1e5:.4g} bar", field="pressurant.bottle_end_Pa")
    rows, iso, adi = [], 0.0, 0.0
    for s in ("oxidizer", "fuel"):
        m = regulated_mass(g, displaced[s], tank_p[s], p0, p1, T)
        rows.append({"stream": s, "tank_Pa": tank_p[s], "displaced_m3": displaced[s], **m})
        iso, adi = iso + m["isothermal_kg"], adi + m["adiabatic_kg"]
    use = (adi if hot else iso) * (1.0 + float(spec.get("margin") or 0.0))
    b = bottle(g["id"], use, p0, T, {k: spec[k] for k in ("strength", "density", "safety_factor") if spec.get(k)})
    return {"mode": "regulated", "gas": g["id"], "expansion": "adiabatic" if hot else "isothermal", "tanks": rows, "isothermal_kg": iso, "adiabatic_kg": adi, "gas_kg": use, "bottle_end_Pa": p1, "bottle": b, "label": "screening"}
