"""LIQ-16: what the engine weighs without propellant. Rough estimate, for DES-14's budget before anything is drawn.

    shell of chamber and nozzle    t = max(p r SF / S, smallest wall), p the gas's pressure at that station
    jacket                         liner, ribs and close-out as thick as the liner
    injector                       two plates of thickness r sqrt(3 pc SF / (4 S)) (round plate clamped at its edge) with a rim
    ablative liner                 thickness x density, if there is one
    turbopumps                     1.5 torque^0.6 each (kg, N m), turbine included; torque = power / speed, the speed from the inlet pressure or entered
    valves, lines, ignition, mounts, wiring   a share of the whole
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import numpy as np

from .library import G0, LiquidError, data

LABEL = "rough estimate"
SAFETY_FACTOR = 2.0
MIN_SHELL = 1.0e-3
INJECTOR_RIM = 1.3                               # rim, posts and manifolds over the two plain plates: own value
ACCESSORIES = 0.45                               # share of the finished engine: own value, between the LM ascent engine and the J-2
ABLATIVE = {"thickness_m": 0.018, "density_kg_m3": 1700.0}       # silica-phenolic wall of a small storable engine: own starting values
MIN_NPSH = 3.0                                   # m: below this the inlet is taken to have a boost stage


def shaft_speed(q: float, inlet_Pa: float, vapour_Pa: float | None, rho: float) -> tuple[float, float]:
    """Angular speed a pump may run at without cavitation, from the suction specific speed Omega = w sqrt(Q) / (g NPSH)^0.75; and the NPSH."""
    npsh = (inlet_Pa - (vapour_Pa or 0.0)) / (rho * G0)
    return data()["suction_specific_speed"]["value"] * (G0 * max(npsh, MIN_NPSH)) ** 0.75 / math.sqrt(q), npsh


def turbopumps(pumps: Sequence[Mapping[str, Any]], vapour: Mapping[str, float | None], speeds: Mapping[str, float] | None = None) -> list[dict[str, Any]]:
    c = data()["turbopump_mass"]
    out = []
    for p in pumps:
        w = (speeds or {}).get(p["stream"])
        if w:
            npsh, how = None, "entered"
        else:
            w, npsh = shaft_speed(p["volume_flow_m3_s"], p["inlet_Pa"], vapour.get(p["stream"]), p["density_kg_m3"])
            how = "suction specific speed"
        torque = p["power_W"] / w
        out.append({"name": p["name"], "speed_rad_s": w, "speed_from": how, "npsh_m": npsh, "torque_Nm": torque, "mass_kg": c["coefficient"] * torque ** c["exponent"]})
    return out


def estimate(contour: Mapping[str, Sequence[float]], pressure: Any, pc: float, chamber_diameter: float, shell: Mapping[str, float], *, jacket: Mapping[str, float] | None = None, ablative: Mapping[str, float] | None = None, pumps: Sequence[Mapping[str, Any]] | None = None, electric: Mapping[str, float] | None = None,
             accessories: float = ACCESSORIES, safety_factor: float = SAFETY_FACTOR) -> dict[str, Any]:
    """`pressure(x)`: gas pressure on the wall. `shell`: strength_Pa, density_kg_m3. `jacket`: wall_m, height_m, rib_share, liner_density_kg_m3, x_from_m, x_to_m, pressure_Pa. `pumps`: rows with mass_kg."""
    if not 0 <= accessories < 0.95:
        raise LiquidError("BAD_VALUE", "the share of valves, lines and mounts lies between 0 and 0.95", field="mass.accessories_share")
    x, r = np.asarray(contour["x_m"], float), np.asarray(contour["r_m"], float)
    S, rho = shell["strength_Pa"], shell["density_kg_m3"]
    ds = np.hypot(np.diff(x), np.diff(r))
    xm, rm = 0.5 * (x[1:] + x[:-1]), 0.5 * (r[1:] + r[:-1])
    p = np.array([pressure(float(v)) for v in xm])
    if jacket:
        lo, hi = sorted((jacket["x_from_m"], jacket["x_to_m"]))
        cooled = (xm >= lo) & (xm <= hi)
        p = np.where(cooled, np.maximum(p, jacket["pressure_Pa"]), p)       # the outer shell of a jacket holds the coolant
    t = np.maximum(p * rm * safety_factor / S, MIN_SHELL)
    area = 2.0 * math.pi * rm * ds
    parts = [{"id": "shell", "title": "Chamber and nozzle", "mass_kg": float(np.sum(area * t) * rho)}]
    if jacket:
        parts.append({"id": "jacket", "title": "Cooling jacket", "mass_kg": float(np.sum(area[cooled]) * (jacket["wall_m"] + jacket["height_m"] * jacket["rib_share"]) * jacket["liner_density_kg_m3"])})
    if ablative:
        parts.append({"id": "ablative", "title": "Ablative liner", "mass_kg": float(np.sum(area[xm <= ablative.get("x_to_m", math.inf)]) * ablative["thickness_m"] * ablative["density_kg_m3"])})
    rc = 0.5 * chamber_diameter
    plate = max(rc * math.sqrt(3.0 * pc * safety_factor / (4.0 * S)), 3.0e-3)
    parts.append({"id": "injector", "title": "Injector", "mass_kg": 2.0 * math.pi * rc * rc * plate * rho * INJECTOR_RIM})
    for q in pumps or []:
        parts.append({"id": "turbopump", "title": q["name"], "mass_kg": q["mass_kg"]})
    if electric:
        parts.append({"id": "battery", "title": "Battery", "mass_kg": electric["battery_mass_kg"]})
        parts.append({"id": "motor", "title": "Electric motors", "mass_kg": electric["motor_mass_kg"]})
    base = sum(q["mass_kg"] for q in parts if q["id"] != "battery")
    parts.append({"id": "accessories", "title": "Valves, lines, ignition, mounts, wiring", "mass_kg": base * accessories / (1.0 - accessories)})
    return {"parts": parts, "total_kg": sum(q["mass_kg"] for q in parts), "accessories_share": accessories, "safety_factor": safety_factor, "injector_plate_m": plate, "shell_max_m": float(t.max()), "label": LABEL}
