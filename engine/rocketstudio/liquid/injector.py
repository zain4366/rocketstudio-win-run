"""LIQ-05: injector elements. Every orifice is an incompressible restriction:
    mdot = Cd A sqrt(2 rho dp)          v = sqrt(2 dp / rho)
Elements: unlike doublet, like doublet, triplet (two oxidizer jets on one fuel jet), showerhead, pintle (radial holes against an annular sheet) and coaxial swirl (a swirling liquid
inside an annulus). Checks: injector drop over chamber pressure, momentum ratio, direction of the resulting jet, web between neighbouring orifices, share of the face taken, and whether entered
hardware gives the wanted mixture ratio.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from .library import LiquidError, data, source

# orifices per element (oxidizer, fuel); None: an area, not a row of holes
ELEMENTS = {"doublet": (1, 1), "like_doublet": (2, 2), "triplet": (2, 1), "showerhead": (1, 1), "pintle": (None, None), "coaxial_swirl": (None, None)}
TITLES = {"doublet": "Unlike doublet", "like_doublet": "Like doublet", "triplet": "Triplet", "showerhead": "Showerhead", "pintle": "Pintle", "coaxial_swirl": "Coaxial swirl"}
ORIFICE_DEFAULT = 1.5e-3                 # the oxidizer hole an element count is chosen for when none is given
ORIFICE_MIN = 0.4e-3                     # smaller holes clog and are hard to drill: guidance
WEB_OVER_DIAMETER, WEB_MIN = 1.0, 0.5e-3
SWIRL_CD = 0.35                          # own starting value for a swirling stream (its air core blocks part of the hole)
PINTLE_CHAMBER_RATIO, PINTLE_HOLES = 4.0, 20
WALL_MARGIN = 0.92                       # the outermost ring stands at this share of the chamber radius
OF_TOL = 0.02


def flow(cd: float, area: float, rho: float, dp: float) -> float:
    return cd * area * math.sqrt(2.0 * rho * dp)


def area_for(mdot: float, cd: float, rho: float, dp: float) -> float:
    return mdot / (cd * math.sqrt(2.0 * rho * dp))


def drop_for(mdot: float, cd: float, area: float, rho: float) -> float:
    return (mdot / (cd * area)) ** 2 / (2.0 * rho)


def velocity(rho: float, dp: float) -> float:
    return math.sqrt(2.0 * dp / rho)


def ligament(ring_radius: float, on_ring: int, diameter: float, needed: float | None = None) -> dict[str, Any]:
    """The web left between two neighbouring holes of one ring; wanted: one hole diameter (half the diameter of a whole coaxial element), at least 0.5 mm: guidance."""
    need = max(WEB_OVER_DIAMETER * diameter, WEB_MIN) if needed is None else needed
    web = 2.0 * ring_radius * math.sin(math.pi / on_ring) - diameter
    return {"ring_radius_m": ring_radius, "on_ring": on_ring, "diameter_m": diameter, "ligament_m": web, "needed_m": need, "warned": web < need}


def rings(elements: int, face_radius: float) -> list[dict[str, float]]:
    """Elements on concentric rings of equal spacing, as many on each as its circumference asks for."""
    n = max(1, round(math.sqrt(elements / math.pi)))
    outer = WALL_MARGIN * face_radius
    radii = [outer * (i + 0.5) / (n - 0.5) if n > 1 else 0.6 * face_radius for i in range(n)]
    total, out, left = sum(radii), [], elements
    for i, r in enumerate(radii):
        k = left if i == n - 1 else min(left, max(1, round(elements * r / total)))
        left -= k
        if k > 0:
            out.append({"radius_m": r, "elements": k})
    return out


def _stream(name: str, mdot: float, rho: float, pc: float, c: Mapping[str, Any], cd_default: float) -> dict[str, Any]:
    cd = float(c.get("cd") or cd_default)
    n, dia, area = c.get("orifices"), c.get("diameter_m"), c.get("area_m2")
    if n and dia:
        area = n * math.pi / 4.0 * dia * dia
    if area:                                                      # hardware given: the drop follows from the flow
        dp, given = drop_for(mdot, cd, area, rho), True
    else:
        dp, given = float(c.get("dp_over_pc") or 0.20) * pc, False
        area = area_for(mdot, cd, rho, dp)
    return {"stream": name, "mdot_kg_s": mdot, "density_kg_m3": rho, "cd": cd, "dp_Pa": dp, "dp_over_pc": dp / pc, "total_area_m2": area, "velocity_m_s": velocity(rho, dp), "given": given, "orifices": n, "diameter_m": dia}


def design(element: str, mdot_ox: float, mdot_fuel: float, rho_ox: float, rho_fuel: float, pc: float, chamber_diameter: float, spec: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The injector for one operating point. `spec`: elements, impingement_rad (included angle), pintle_diameter_m, swirl_stream, oxidizer {cd, dp_over_pc | orifices, diameter_m | area_m2}, fuel {...}."""
    if element not in ELEMENTS:
        raise LiquidError("UNKNOWN_ELEMENT", f"unknown injector element {element!r}", fix="one of: " + ", ".join(ELEMENTS), field="injector.element")
    s, lib = dict(spec or {}), data()["injector"]
    cd0 = lib["cd_default"]
    o_in, f_in = dict(s.get("oxidizer") or {}), dict(s.get("fuel") or {})
    ox = _stream("oxidizer", mdot_ox, rho_ox, pc, o_in, SWIRL_CD if element == "coaxial_swirl" else cd0)
    fu = _stream("fuel", mdot_fuel, rho_fuel, pc, f_in, cd0)
    warnings: list[str] = []
    per_o, per_f = ELEMENTS[element]
    n = s.get("elements")
    face = 0.5 * chamber_diameter
    packing: list[dict] = []
    detail: dict[str, Any] = {}
    if element == "pintle":
        dp_ = float(s.get("pintle_diameter_m") or chamber_diameter / PINTLE_CHAMBER_RATIO)
        holes = int(ox["orifices"] or PINTLE_HOLES)
        d_hole = math.sqrt(4.0 * ox["total_area_m2"] / (math.pi * holes))
        gap = math.sqrt((0.5 * dp_) ** 2 + fu["total_area_m2"] / math.pi) - 0.5 * dp_
        ox.update(orifices=holes, diameter_m=d_hole)
        fu.update(area_m2=fu["total_area_m2"], gap_m=gap, orifices=None, diameter_m=None)
        packing.append({"case": "radial holes of the pintle", **ligament(0.5 * dp_, holes, d_hole)})
        detail = {"pintle_diameter_m": dp_, "chamber_over_pintle": chamber_diameter / dp_, "blockage": holes * d_hole / (math.pi * dp_), "annulus_gap_m": gap}
        if gap < 0.2e-3:
            warnings.append(f"The fuel annulus is {gap * 1e3:.2f} mm wide: hard to make even around the pintle.")
        n = 1
    elif element == "coaxial_swirl":
        n = int(n or max(1, math.ceil(ox["total_area_m2"] / (math.pi / 4.0 * (3.0 * ORIFICE_DEFAULT) ** 2))))
        d_post = math.sqrt(4.0 * ox["total_area_m2"] / n / math.pi)
        wall = float(s.get("post_wall_m") or 0.5e-3)
        ri = 0.5 * d_post + wall
        gap = math.sqrt(ri * ri + fu["total_area_m2"] / n / math.pi) - ri
        ox.update(area_m2=ox["total_area_m2"], orifices=None, diameter_m=None, post_diameter_m=d_post)
        fu.update(area_m2=fu["total_area_m2"], orifices=None, diameter_m=None, gap_m=gap)
        outer = 2.0 * (ri + gap)
        for r in rings(n, face):
            packing.append({"case": f"elements at {r['radius_m'] * 1e3:.1f} mm", **ligament(r["radius_m"], r["elements"], outer, max(0.5 * outer, WEB_MIN))})
        detail = {"post_diameter_m": d_post, "post_wall_m": wall, "annulus_gap_m": gap, "element_diameter_m": outer}
    else:
        if ox["orifices"] and fu["orifices"]:
            if ox["orifices"] / per_o != fu["orifices"] / per_f:
                warnings.append(f"{ox['orifices']} oxidizer and {fu['orifices']} fuel holes do not make whole {TITLES[element].lower()} elements.")
            n = max(1, round(ox["orifices"] / per_o))
        n = int(n or max(1, math.ceil(ox["total_area_m2"] / (per_o * math.pi / 4.0 * ORIFICE_DEFAULT ** 2))))
        for x, per in ((ox, per_o), (fu, per_f)):
            x["orifices"] = int(x["orifices"] or n * per)
            x["diameter_m"] = math.sqrt(4.0 * x["total_area_m2"] / (math.pi * x["orifices"]))
            if x["diameter_m"] < ORIFICE_MIN:
                warnings.append(f"The {x['stream']} holes are {x['diameter_m'] * 1e3:.2f} mm wide: below {ORIFICE_MIN * 1e3:g} mm they clog easily. Use fewer elements.")
        for r in rings(n, face):
            for x, per in ((ox, per_o), (fu, per_f)):
                packing.append({"case": f"{x['stream']} holes at {r['radius_m'] * 1e3:.1f} mm", **ligament(r["radius_m"], max(1, round(r["elements"] * x["orifices"] / n)), x["diameter_m"])})
    packing = [p for p in packing if p["on_ring"] > 1]              # a single hole has no neighbour
    mo, mf = ox["mdot_kg_s"] * ox["velocity_m_s"], fu["mdot_kg_s"] * fu["velocity_m_s"]
    out = {"element": element, "title": TITLES[element], "elements": n, "streams": [ox, fu], "momentum_ratio_ox_fuel": mo / mf, "velocity_ratio_ox_fuel": ox["velocity_m_s"] / fu["velocity_m_s"], "packing": packing,
           "face_open_fraction": (ox["total_area_m2"] + fu["total_area_m2"]) / (math.pi * face * face), "detail": detail, "rings": rings(n, face) if element != "pintle" else [], "sources": {"cd": source(lib["cd_source"]), "dp": source(lib["dp_source"]),
           "impingement": source(lib["impingement_source"]), "cd_default": source(lib["cd_default_source"])}, "label": "screening"}
    if element in ("doublet", "triplet"):
        inc = math.degrees(float(s.get("impingement_rad") or math.radians(45.0)))
        lo, hi = lib["impingement_deg"]
        if not lo <= inc <= hi:
            warnings.append(f"The jets meet at {inc:g} deg; usual is {lo:g} to {hi:g} deg (NASA SP-125).")
        half = math.radians(0.5 * inc)
        # a doublet's two jets carry the pair away from the axis unless their momenta match; a triplet is symmetrical
        beta = 0.0 if element == "triplet" else math.atan2((mo - mf) * math.sin(half), (mo + mf) * math.cos(half))
        out["detail"] = {"impingement_rad": math.radians(inc), "resultant_rad": beta, "resultant_towards": "axis" if abs(beta) < 1e-9 else "the fuel side" if beta > 0 else "the oxidizer side"}
        if abs(math.degrees(beta)) > 10.0:
            warnings.append(f"The joined jet leaves {abs(math.degrees(beta)):.0f} deg off the axis: the momenta of the two jets differ by a factor of {max(mo / mf, mf / mo):.1f}.")
    lo, hi = lib["dp_over_pc_guidance"]
    for x in (ox, fu):
        if x["dp_over_pc"] < lo:
            warnings.append(f"The {x['stream']} side of the injector drops {x['dp_over_pc'] * 100:.0f} % of the chamber pressure; usual is {lo * 100:.0f} to {hi * 100:.0f} % (NASA SP-125). Low drops invite chugging.")
        if not lib["cd_range"][0] <= x["cd"] <= lib["cd_range"][1] and element != "coaxial_swirl":
            warnings.append(f"Cd {x['cd']:g} of the {x['stream']} side is outside {lib['cd_range'][0]:g} to {lib['cd_range'][1]:g} (NASA SP-125).")
    if any(p["warned"] for p in packing):
        w = min((p for p in packing if p["warned"]), key=lambda p: p["ligament_m"])
        warnings.append(f"Too little metal between holes ({w['case']}): {w['ligament_m'] * 1e3:.2f} mm, wanted {w['needed_m'] * 1e3:.2f} mm. Use fewer or smaller holes, or a wider chamber.")
    if ox["given"] and fu["given"]:                               # LIQ-05: entered hardware against the wanted mixture ratio, both sides at one pressure drop
        got = ox["cd"] * ox["total_area_m2"] * math.sqrt(rho_ox) / (fu["cd"] * fu["total_area_m2"] * math.sqrt(rho_fuel))
        want = mdot_ox / mdot_fuel
        out["of_at_equal_drop"] = got
        if abs(got / want - 1.0) > OF_TOL:
            warnings.append(f"At the same pressure drop on both sides these holes give a mixture ratio of {got:.2f}, not {want:.2f}: the two tanks need different pressures.")
    out["warnings"] = warnings
    return out
