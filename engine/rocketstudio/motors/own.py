"""HYB-06, LIQ-18, MOT-04 (T32a, ADR-037 decisions 5 to 7): the project's own engines as motors of a configuration.

    project:solid    the Solid Motor page's result      (T10, rocketstudio.motors.module.solid_motor)
    project:hybrid   the Hybrid Motor page's result
    project:liquid   the Liquid Engine page's result

An own engine is read from its solved result, never recomputed: thrust at the page's ambient pressure, the mass it uses up, what stays aboard (dry parts, residual and unburnt
propellant, pressurant), length, diameter, and the centres of gravity full and empty from a list of parts along its axis. Lengths are from the front end (away from the nozzle).

Where the parts sit
    hybrid   the oxidizer tank at the front, as long as its volume needs inside the engine's diameter; the chamber at the rear as the Drawings tab draws it (grain, a post-chamber of a
             quarter of the grain, a 45 degree convergent, a 15 degree cone). Liquid lies at the rear of the tank, its vapour and oxygen gas fill it. The hardware's mass is entered as one
             number, so it sits at half the length. Where tank and chamber are longer than the length entered, the tank gets the space in front of the chamber.
    liquid   one behind the other without gaps: pressurant bottle, oxidizer tank, fuel tank, engine; each with its mass at its middle
"""

from __future__ import annotations

import math
from typing import Any, Mapping

SOLID, HYBRID, LIQUID = "project:solid", "project:hybrid", "project:liquid"
MODULE_OF = {SOLID: "solid", HYBRID: "hybrid", LIQUID: "liquid"}
NAMES = {SOLID: "this project's solid motor", HYBRID: "this project's hybrid motor", LIQUID: "this project's liquid engine"}
PAGES = {SOLID: "Solid Motor", HYBRID: "Hybrid Motor", LIQUID: "Liquid Engine"}


def _module_error(*a: str, **kw: str):
    from ..core.modules import ModuleError
    return ModuleError(*a, **kw)


def _balance(parts: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    """(full mass, its centre, empty mass, its centre) of parts {name, full_kg, empty_kg, x_m[, x_empty_m]}."""
    mf, me = sum(p["full_kg"] for p in parts), sum(p["empty_kg"] for p in parts)
    xf = sum(p["full_kg"] * p["x_m"] for p in parts) / mf
    return mf, xf, me, (sum(p["empty_kg"] * p.get("x_empty_m", p["x_m"]) for p in parts) / me if me > 0 else xf)


def hybrid_layout(values: Mapping[str, Any], inputs: Mapping[str, Any] | None) -> dict[str, Any]:
    from ..hybrid import export
    nom, hw = values["nominal"], values["hardware"]
    L, R = float(hw["length_m"]), 0.5 * float(hw["outer_diameter_m"])
    geo, warnings = export.geometry(inputs or {}, values), []
    ox, ox_left = float(nom["oxidizer_loaded_kg"] or nom["oxidizer_used_kg"]), float(nom.get("oxidizer_residual_kg") or 0.0)
    fuel, fuel_used = float(nom["fuel_loaded_kg"]), float(nom["fuel_used_kg"])
    x_ox = x_gas = x_fuel = L / 2.0
    tank = values.get("tank") or {}
    if geo:
        rt, re_, r = 0.5 * geo["throat_diameter_m"], 0.5 * geo["exit_diameter_m"], 0.5 * geo["outer_diameter_m"]
        behind = export.POST_CHAMBER_FRACTION * geo["length_m"] + max(r - rt, 0.0) + max(re_ - rt, 0.0) / math.tan(math.radians(15.0))
        front = L - behind - geo["length_m"] * (1.0 + export.PRE_CHAMBER_FRACTION)            # where the chamber begins
        x = L - behind - geo["length_m"] / 2.0
        if front > 0:
            x_fuel = x
            V = tank.get("volume_m3") or tank.get("bottle_volume_m3")
            lt = min(V / (math.pi * R * R), front) if V else front
            f = float(tank.get("liquid_volume_fraction") or 0.0)
            x_gas = lt / 2.0
            x_ox = x_gas if not 0.0 < f < 1.0 else lt - 0.5 * f * lt
            if V and V / (math.pi * R * R) > front * (1 + 1e-9):
                warnings.append(f"the oxidizer tank is {V / (math.pi * R * R):.3g} m long at this diameter and has {front:.3g} m in front of the chamber: check the hybrid's length and diameter")
        else:
            warnings.append("the hybrid's length leaves no room for its tank: its propellant sits at half the length. Enter the length of the whole engine, tank included")
    parts = [{"name": "Hardware", "full_kg": float(hw["dry_mass_kg"]), "empty_kg": float(hw["dry_mass_kg"]), "x_m": L / 2.0},
             {"name": "Oxidizer", "full_kg": ox, "empty_kg": ox_left, "x_m": x_ox, "x_empty_m": x_gas},
             {"name": "Fuel grain", "full_kg": fuel, "empty_kg": fuel - fuel_used, "x_m": x_fuel}]
    if not hw["dry_mass_kg"]:
        warnings.append("the hybrid's hardware has no mass: enter its dry mass on the Hybrid Motor page before you trust this flight")
    return {"length_m": L, "parts": parts, "warnings": warnings}


def liquid_layout(values: Mapping[str, Any]) -> dict[str, Any]:
    tanks, pr = values.get("tanks"), values.get("pressurant") or {}
    if not tanks or not tanks.get("burn_time_s"):
        raise _module_error("NO_TANKS", "this project's liquid engine has no burn time and no tanks", "a flight needs to know how long it burns and what it carries",
                            "enter a burn time on the Feed tab of the Liquid Engine page", "configurations")
    x, parts = 0.0, []
    b = pr.get("bottle")
    if b:
        gas, L = float(pr.get("gas_kg") or 0.0), float(b["length_m"])
        parts.append({"name": "Pressurant bottle", "full_kg": float(b["mass_kg"]) + gas, "empty_kg": float(b["mass_kg"]) + gas, "x_m": x + L / 2})
        x += L
    for side, name in (("oxidizer", "Oxidizer tank"), ("fuel", "Fuel tank")):
        t = tanks[side]
        L = float(t["length_m"])
        parts.append({"name": name, "full_kg": float(t["mass_kg"]) + float(t["loaded_kg"]), "empty_kg": float(t["mass_kg"]) + float(t["residual_kg"]), "x_m": x + L / 2})
        x += L
    m, L = float((values.get("dry_mass") or {}).get("total_kg") or 0.0), float(values["chamber"]["total_length_m"])
    parts.append({"name": "Engine", "full_kg": m, "empty_kg": m, "x_m": x + L / 2})
    warnings, end, pa = [], values.get("end_of_burn"), float(values["operating"]["ambient_p_Pa"])
    if end:
        low = f", to {end['thrust_vac_N']:.0f} N in vacuum" if end.get("converged") and end.get("thrust_vac_N") else ""
        warnings.append(f"the tanks of this liquid engine blow down, so its thrust falls towards the end{low}; the flight holds the rated thrust")
    if pa < 1000.0:
        warnings.append("the liquid engine's ambient pressure is that of space: its thrust near the ground is lower than the flight takes")
    return {"length_m": x + L, "parts": parts, "warnings": warnings}


def _record(kind: str, values: Mapping[str, Any], lay: dict[str, Any], points: list, **names: Any) -> dict[str, Any]:
    full, xf, empty, xe = _balance(lay["parts"])
    nom = values["nominal"]
    return {**names, "length_m": lay["length_m"], "total_mass_kg": full, "propellant_mass_kg": full - empty, "delays": "P", "points": points, "origin": "project", "licence": "app",
            "badge": values.get("badge") or "ESTIMATE", "source": f"{NAMES[kind]} ({values.get('source', '')})"[:300], "cg_full_m": xf, "cg_empty_m": xe, "parts": lay["parts"],
            "warnings": lay["warnings"], "nominal": {k: nom.get(k) for k in ("total_impulse_Ns", "average_thrust_N", "burn_time_s", "peak_thrust_N")}}


def hybrid_motor(values: Mapping[str, Any], inputs: Mapping[str, Any] | None) -> dict[str, Any]:
    from ..solid import export
    em, cur = export.eng_motor(values), values["nominal"]["curves"]
    pts = [[float(t), float(f)] for t, f in zip(cur["t_s"], cur["thrust_amb_N"])]
    return _record(HYBRID, values, hybrid_layout(values, inputs), pts, designation=em["designation"], manufacturer=em["manufacturer"], diameter_m=em["diameter_m"])


def liquid_motor(values: Mapping[str, Any]) -> dict[str, Any]:
    from ..liquid import export
    lay = liquid_layout(values)
    v = export.as_motor(values, lay)
    cur, hw = v["nominal"]["curves"], v["hardware"]
    return _record(LIQUID, v, lay, [[t, f] for t, f in zip(cur["t_s"], cur["thrust_amb_N"])], designation=hw["designation"], manufacturer=hw["manufacturer"], diameter_m=hw["outer_diameter_m"])


def motor(key: str, upstream: Mapping[str, Any]) -> dict[str, Any]:
    """The own engine `key` from the solved modules (`_inputs`: their inputs), or a ModuleError that says what is missing."""
    done = (upstream.get("_motors") or {}).get(key)                       # the optimiser reads an engine once and flies it many times
    if done:
        return done
    mid = MODULE_OF[key]
    v = upstream.get(mid)
    if not v or "nominal" not in v and "engine" not in v:
        raise _module_error(f"NO_{mid.upper()}_RESULT", f"a configuration uses {NAMES[key]}, which is not solved", fix=f"solve the {PAGES[key]} page first", field="configurations")
    if key == SOLID:
        from .module import solid_motor
        return solid_motor(v)
    return hybrid_motor(v, (upstream.get("_inputs") or {}).get("hybrid")) if key == HYBRID else liquid_motor(v)


def used(inputs: Any) -> list[str]:
    """The modules whose engines a project's motor configurations fly, in pipeline order."""
    got = set()
    try:
        for c in (inputs or {}).get("configurations") or []:
            for s in c.get("stages") or []:
                for m in s.get("mounts") or []:
                    if isinstance(m, dict) and m.get("motor") in MODULE_OF:
                        got.add(m["motor"])
    except AttributeError:
        return []
    return [MODULE_OF[k] for k in MODULE_OF if k in got]


def key_of(rec: Mapping[str, Any], otherwise: str) -> str:
    """The key a configuration names a library record by: an own engine by its own name, any other by `otherwise`."""
    return str(rec.get("key") or SOLID) if rec.get("origin") == "project" else otherwise
