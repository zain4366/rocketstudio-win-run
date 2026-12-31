"""LIQ-04: the chamber from L* and the contraction ratio, and the wall from the injector face to the nozzle exit.

    V = L* At    (injector face to throat, the convergent included)          Ac = eps_c At
The convergent and the nozzle are the contours of the nozzle module (NOZ-01, NOZ-02); the cylinder takes the rest of the volume.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np

from ..nozzle import contour as nozzle_contour
from .library import LiquidError, data, source

CONTRACTION_SOURCE = "Ac / At = 0.469479 At^-0.3 + 1.25 (At in m2): R. W. Humble, G. N. Henry and W. J. Larson, Space Propulsion Analysis and Design, 1995"


def default_lstar(oxidizer: str, fuel: str, gas_fuel: bool = False) -> dict[str, Any]:
    """The middle of the published range of L* for the pair (NASA SP-125, Table 4-1), or 1 m where the table has no row."""
    d = data()["characteristic_length"]
    for r in d["rows"]:
        if oxidizer in r["oxidizers"] and fuel in r["fuels"]:
            lo, hi = r["gas_L_m"] if gas_fuel and r.get("gas_L_m") else r["L_m"]
            return {"value": 0.5 * (lo + hi), "range": [lo, hi], "source": source(r["source"]), "note": r.get("note", "")}
    return {"value": d["default_L_m"][0], "range": None, "source": source(d["default_source"]), "note": "no published range for this pair in the library"}


def default_contraction(at: float) -> float:
    return 0.469479 * at ** -0.3 + 1.25


def build(at: float, eps: float, lstar: float, contraction: float, half_angle: float = math.radians(30.0), nozzle: Mapping[str, Any] | None = None, points: int = 160) -> dict[str, Any]:
    """Dimensions and wall contour; x = 0 at the throat, negative towards the injector."""
    if not lstar > 0:
        raise LiquidError("BAD_VALUE", "L* must be positive", field="chamber.lstar_m")
    if not contraction > 1.05:
        raise LiquidError("BAD_VALUE", f"a contraction ratio of {contraction:.3g} leaves no chamber: it must be above 1.05", field="chamber.contraction_ratio")
    dt = math.sqrt(4.0 * at / math.pi)
    dc = dt * math.sqrt(contraction)
    g = {"type": "bell", "bell_fraction": 0.8, "points": points, **{k: v for k, v in (nozzle or {}).items() if v is not None}}
    if g["type"] == "conical":
        g.setdefault("half_angle_rad", math.radians(15.0))
    g.update(throat_diameter_m=dt, exit_diameter_m=dt * math.sqrt(eps), inlet_diameter_m=dc, convergent_half_angle_rad=half_angle)
    try:
        c = nozzle_contour.build(g)
    except nozzle_contour.NozzleError as exc:
        raise LiquidError(exc.code, exc.message, why=exc.why, fix=exc.fix, field=f"chamber.{exc.field}" if exc.field else "chamber") from None
    k = c.divergent_from
    x, r = c.x, c.r
    v_conv = float(np.sum((x[1:k + 1] - x[:k]) * math.pi / 3.0 * (r[:k] ** 2 + r[:k] * r[1:k + 1] + r[1:k + 1] ** 2)))
    volume, ac = lstar * at, contraction * at
    cyl = (volume - v_conv) / ac
    if cyl < 0:
        raise LiquidError("CHAMBER_TOO_SHORT", "this L* is smaller than the volume of the convergent part alone", why=f"L* {lstar:.3g} m gives {volume * 1e6:.4g} cm3; the convergent alone holds {v_conv * 1e6:.4g} cm3",
                          fix="enter a larger L*, a smaller contraction ratio or a steeper convergent", field="chamber.lstar_m")
    xs = np.concatenate([[x[0] - cyl], x]) if cyl > 1e-9 else x
    rs = np.concatenate([[r[0]], r]) if cyl > 1e-9 else r
    return {"throat_diameter_m": dt, "chamber_diameter_m": dc, "exit_diameter_m": dt * math.sqrt(eps), "throat_area_m2": at, "chamber_area_m2": ac, "exit_area_m2": eps * at, "lstar_m": lstar, "contraction_ratio": contraction,
            "volume_m3": volume, "convergent_volume_m3": v_conv, "cylinder_length_m": cyl, "convergent_length_m": float(-x[0]), "length_to_throat_m": cyl + float(-x[0]), "nozzle_length_m": float(c.dims["length_m"]),
            "total_length_m": cyl + float(c.dims["total_length_m"]), "convergent_half_angle_rad": half_angle, "nozzle_type": c.type, "nozzle_angles_from": c.angles_from, "warnings": list(c.warnings),
            "contour": {"x_m": [float(v) for v in xs], "r_m": [float(v) for v in rs]}, "upstream_radius_m": float(c.dims["upstream_radius_m"]), "downstream_radius_m": float(c.dims["downstream_radius_m"])}


def residence_time(volume: float, mdot: float, pc: float, tc: float, molar_mass: float) -> float:
    """Mass of gas in the chamber over the flow through it, s (LIQ-12 uses it for chugging)."""
    return volume * pc * molar_mass / (8.314462618 * tc) / mdot
