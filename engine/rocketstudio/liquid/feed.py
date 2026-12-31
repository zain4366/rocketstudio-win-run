"""LIQ-03, LIQ-06, LIQ-10: from the tanks to the chamber.

The pressure budget adds what each part of a stream takes: injector, cooling jacket, valve, line, fittings. Every part drops with the square of the flow, so a stream is one number:
    p_supply - pc = K mdot^2
The coupled solve finds the chamber pressure at which the two streams bring what the throat takes, with c* at the mixture ratio that results:
    mdot_ox(pc) + mdot_fuel(pc) = pc At / c*(pc, O/F)
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from .library import LiquidError, source, valve

GPM = 6.30901964e-5
PSI = 6894.757293168361
RHO_WATER_60F = 999.016                  # the reference of a specific gravity
FRICTION_FACTOR = 0.02                   # Darcy, turbulent flow in drawn tube: guidance, enter your own
LINE_VELOCITY = 7.0                      # m/s, sizes a line nobody gave a diameter for: guidance
RESIDUAL = 1e-9
OF_SPAN = 3.0                            # mixture ratio may leave the design value by this factor before the solve gives up


def valve_drop(mdot: float, rho: float, cv: float) -> float:
    """LIQ-10: Q[gpm] = Cv sqrt(dp[psi] / SG)."""
    q = mdot / rho / GPM
    return (q / cv) ** 2 * rho / RHO_WATER_60F * PSI


def line_drop(mdot: float, rho: float, diameter: float, length: float, friction: float = FRICTION_FACTOR, k: float = 0.0) -> float:
    """Darcy-Weisbach with the loss coefficients of the fittings: (f L / D + k) rho v^2 / 2."""
    v = mdot / (rho * math.pi / 4.0 * diameter * diameter)
    return (friction * length / diameter + k) * 0.5 * rho * v * v


def line_diameter(mdot: float, rho: float) -> float:
    return math.sqrt(4.0 * mdot / (math.pi * rho * LINE_VELOCITY))


def budget(name: str, mdot: float, rho: float, pc: float, injector_dp: float, spec: Mapping[str, Any] | None = None, jacket_dp: float = 0.0, turbine: Mapping[str, float] | None = None) -> dict[str, Any]:
    """LIQ-06: the pressure a stream needs at its supply (tank, or pump discharge), item by item from the chamber back. `turbine`: what a closed cycle puts between the pump and the injector."""
    s = dict(spec or {})
    d = float(s.get("line_diameter_m") or line_diameter(mdot, rho))
    length, f, k = float(s.get("line_length_m") if s.get("line_length_m") is not None else 1.0), float(s.get("friction_factor") or FRICTION_FACTOR), float(s.get("fittings_k") or 0.0)
    items = [{"id": "chamber", "title": "Chamber pressure", "dp_Pa": pc}, {"id": "injector", "title": "Injector", "dp_Pa": injector_dp}]
    for part, title in (("turbine", "Turbine"), ("preburner", "Preburner injector")):
        if turbine and turbine.get(part):
            items.append({"id": part, "title": title, "dp_Pa": float(turbine[part])})
    if jacket_dp > 0:
        items.append({"id": "jacket", "title": "Cooling jacket", "dp_Pa": jacket_dp})
    cv, vid = s.get("valve_cv"), s.get("valve_id")
    if vid:
        cv = valve(vid, f"feed.{name}.valve_id")["cv"]
    if cv:
        items.append({"id": "valve", "title": "Main valve", "dp_Pa": valve_drop(mdot, rho, float(cv)), "cv": float(cv), "valve_id": vid, "source": source("swagelok") if vid else "entered Cv"})
    items.append({"id": "line", "title": "Line and fittings", "dp_Pa": line_drop(mdot, rho, d, length, f, k), "diameter_m": d, "length_m": length, "friction_factor": f, "fittings_k": k, "velocity_m_s": mdot / (rho * math.pi / 4 * d * d)})
    if s.get("extra_dp_Pa"):
        items.append({"id": "extra", "title": "Other", "dp_Pa": float(s["extra_dp_Pa"])})
    total = sum(i["dp_Pa"] for i in items)
    return {"stream": name, "items": items, "supply_Pa": total, "losses_Pa": total - pc, "density_kg_m3": rho, "mdot_kg_s": mdot, "resistance": (total - pc) / (mdot * mdot), "line_diameter_m": d, "line_length_m": length}


def flow_from_supply(supply: float, pc: float, resistance: float) -> float:
    return math.sqrt((supply - pc) / resistance) if supply > pc else 0.0


def flow_for_tank(tank: float, pc: float, injector_dp: float, rho: float, spec: Mapping[str, Any] | None, injector_resistance: float = 0.0, field: str = "target.value") -> float:
    """LIQ-02: the flow at which a given line, valve and tank pressure leave the wanted chamber pressure and injector drop (or `injector_resistance`, for holes of a given size). The line must have a size: one chosen by its flow could take any."""
    s = dict(spec or {})
    if not s.get("line_diameter_m"):
        raise LiquidError("MISSING_FIELD", "sizing from a tank pressure needs the diameter of the oxidizer line", why="the flow is what the pressure left over drives through the line and the valve", field="feed.oxidizer.line_diameter_m")
    left = tank - pc - injector_dp - float(s.get("extra_dp_Pa") or 0.0)
    if left <= 0:
        raise LiquidError("TANK_BELOW_CHAMBER", f"a tank at {tank / 1e5:.4g} bar cannot feed a chamber at {pc / 1e5:.4g} bar", why=f"the chamber and the injector alone take {(pc + injector_dp) / 1e5:.4g} bar",
                          fix="raise the tank pressure, or lower the chamber pressure or the injector's drop", field=field)
    one = sum(i["dp_Pa"] for i in budget("oxidizer", 1.0, rho, 0.0, 0.0, {**s, "extra_dp_Pa": None})["items"]) + injector_resistance
    if one <= 0:
        raise LiquidError("NO_RESISTANCE", "this line has no resistance: the tank pressure does not set a flow", fix="give the line a length, fittings or a valve", field="feed.oxidizer")
    return math.sqrt(left / one)


def coupled(gas: Any, eta_c: float, at: float, supply: Mapping[str, float], resistance: Mapping[str, float], pc_start: float, of_design: float, max_steps: int = 80) -> dict[str, Any]:
    """LIQ-03: the chamber pressure and mixture ratio this hardware settles at. Always answers with a status; numbers only when it converged."""
    so, sf = supply["oxidizer"], supply["fuel"]
    top = min(so, sf)
    hist: list[list[float]] = []

    def not_converged(message: str, why: str = "") -> dict[str, Any]:
        return {"status": "not_converged", "converged": False, "message": message, "why": why, "steps": len(hist), "history": hist}

    def balance(pc: float) -> tuple[float, float, float, float]:
        mo, mf = flow_from_supply(so, pc, resistance["oxidizer"]), flow_from_supply(sf, pc, resistance["fuel"])
        of = min(max(mo / mf if mf > 0 else math.inf, of_design / OF_SPAN), of_design * OF_SPAN)
        cs = eta_c * gas.at(pc, of)["cstar_m_s"]
        r = mo + mf - pc * at / cs
        hist.append([pc, r / max(mo + mf, 1e-30)])
        return r, mo, mf, cs
    if not top > 0:
        return not_converged("One of the tanks has no pressure.")
    lo, hi = 1e-3 * top, top * (1.0 - 1e-12)
    try:
        f_lo, f_hi = balance(lo)[0], balance(hi)[0]
        if f_lo <= 0:
            return not_converged("The throat takes more than the two streams bring at any chamber pressure.", "the injector or the lines are far too small for this throat")
        if f_hi >= 0:
            of = flow_from_supply(max(so, sf), top, resistance["oxidizer" if so > sf else "fuel"])
            return not_converged(f"No chamber pressure lets both propellants flow: the {'oxidizer' if so > sf else 'fuel'} alone ({of:.3g} kg/s) holds the chamber at the pressure of the other tank.",
                                 "the two tank pressures are too far apart for these lines")
        x, steps = min(max(pc_start, lo), hi), 0
        for steps in range(1, max_steps + 1):                      # a secant step kept inside the bracket, else its middle
            fx, mo, mf, cs = balance(x)
            if abs(fx) <= RESIDUAL * (mo + mf):
                break
            if fx > 0:
                lo, f_lo = x, fx
            else:
                hi, f_hi = x, fx
            nxt = lo - f_lo * (hi - lo) / (f_hi - f_lo)
            if steps % 3 == 0 or not lo < nxt < hi:
                nxt = 0.5 * (lo + hi)
            x = nxt
        else:
            return not_converged(f"The chamber pressure did not settle within {max_steps} steps.")
    except LiquidError as exc:
        return not_converged(f"The thermochemistry gave no answer on the way: {exc.message}", exc.why)
    of = mo / mf if mf > 0 else math.inf
    if not of_design / OF_SPAN < of < of_design * OF_SPAN:
        return not_converged(f"The streams settle at a mixture ratio of {of:.3g}, more than {OF_SPAN:g} times away from the design value.", "the two tank pressures are too far apart for these lines")
    return {"status": "converged", "converged": True, "message": "", "pc_Pa": x, "of": of, "mdot_oxidizer_kg_s": mo, "mdot_fuel_kg_s": mf, "mdot_kg_s": mo + mf, "cstar_m_s": cs, "residual_rel": fx / (mo + mf), "steps": steps, "history": hist[2:]}
