"""UX-L1 to UX-L7 (T27): what the Liquid Engine page shows, worked out from a solved engine. The page draws and formats; every number, sum, position and
judgement comes from here. SI throughout; a column or a row names its display kind (units/format.py), so a table always carries its units.

Nothing is solved here and nothing is added to the engine's own result.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from . import injector as inj
from .library import data

SIDES = ("oxidizer", "fuel")
JACKET_NOTE = ("The pressure drop of the cooling jacket is not validated. For the RL10A-3-3A test the app calculates 41 psi and the engine measured 226 psi: the drop goes with about the third power of the "
               "channel height, and manifolds and turns are left out. Do not size a pump or a tank by it.")
HOLES_MAX = 3000                         # more than this many openings are not drawn one by one
RESULTANT_MAX_DEG = 10.0                 # as injector.design


# display kinds of units/format.py under a unit of their own, and whole numbers
SHOWN: dict[str, dict[str, Any]] = {"percent": {"kind": "ratio", "unit": "pct"}, "milliseconds": {"kind": "time", "unit": "ms"}, "count": {"kind": "ratio", "whole": True}, "kilowatts": {"kind": "power", "unit": "kW"},
                                    "small_area": {"kind": "area", "unit_si": "mm2"}}            # unit_si: only where the user's units are SI


def _as(kind: str) -> dict[str, Any]:
    return dict(SHOWN.get(kind) or {"kind": kind})


def _row(title: str, value: Any, kind: str = "ratio", note: str = "", **more: Any) -> dict[str, Any]:
    return {"title": title, "value": value, **_as(kind), **({"note": note} if note else {}), **more}


def _col(key: str, title: str, kind: str = "ratio", **more: Any) -> dict[str, Any]:
    return {"key": key, "title": title, **_as(kind), **more}


# ----------------------------------------------------------------------------- UX-L2: results

def kpis(v: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The whole engine, a gas generator's exhaust and flow included; c* and Cf are the chamber's."""
    e, p, pa = v["engine"], v["performance"], v["operating"]["ambient_p_Pa"]
    out = [_row("Vacuum thrust", e["thrust_vac_N"], "thrust", id="thrust_vac"), _row("Vacuum Isp", e["isp_vac_s"], "isp", id="isp_vac")]
    if pa > 0:
        out += [_row("Thrust at ambient", e["thrust_N"], "thrust", id="thrust"), _row("Isp at ambient", e["isp_s"], "isp", id="isp")]
    return out + [_row("c*", p["cstar_m_s"], "cstar", id="cstar"), _row("Vacuum Cf", p["cf_vac"], id="cf_vac"), _row("Total flow", e["mdot_kg_s"], "mass_flow", id="mdot"),
                  _row("Oxidizer flow", e["mdot_oxidizer_kg_s"], "mass_flow", id="mdot_ox"), _row("Fuel flow", e["mdot_fuel_kg_s"], "mass_flow", id="mdot_fuel")]


TARGET_TITLES = {"vacuum_thrust": ("Vacuum thrust of the chamber", "thrust"), "mass_flow": ("Propellant flow of the chamber", "mass_flow"), "throat_diameter": ("Throat diameter", "length"),
                 "injector": ("Oxidizer orifice area", "small_area"), "tank_pressure": ("Oxidizer tank pressure", "pressure")}


PUMPED = "a pump sets its own discharge pressure"


def targets(v: Mapping[str, Any]) -> dict[str, Any]:
    """LIQ-02: the five quantities an engine can be sized from, each with what this engine has."""
    p, asked = v["performance"], v["operating"]["target"]
    pump = v["feed"]["kind"] == "pump_fed"
    got = {"vacuum_thrust": p["thrust_vac_N"], "mass_flow": p["mdot_kg_s"], "throat_diameter": p["throat_diameter_m"], "injector": v["injector"]["streams"][0]["total_area_m2"],
           "tank_pressure": None if pump else v["feed"]["oxidizer"]["supply_Pa"]}
    rows = [_row(t, got[k], kind, PUMPED if got[k] is None else "", id=k, asked=k == asked["kind"]) for k, (t, kind) in TARGET_TITLES.items()]
    return {"kind": asked["kind"], "asked": asked["value"], "rows": rows, "exit": {"eps": p["eps"], "pe_Pa": p["pe_Pa"]}}


def solve_summary(v: Mapping[str, Any], status: str) -> dict[str, Any]:
    """UX-L2: did it converge, in how many steps, how closely."""
    c, s = v["coupled"], v["solver"]
    if c["status"] == "not_applicable":
        state, text = "not_applicable", c["message"]
        ok = bool(s["settled"]) and abs(v["cycle"]["balance_rel"]) < 1e-6 if v.get("cycle") else bool(s["settled"])
    else:
        ok = bool(c["converged"]) and bool(s["settled"])
        state = "converged" if ok else "not_converged"
        text = f"Chamber, injector and feed agree, with {c['held']}." if ok else (c.get("message") or "The passes over jacket, film and pump cycle did not settle.")
    rows = [_row("Steps", c.get("steps"), "count"), _row("Residual", c.get("residual_rel"), "ratio", "share of the flow left over"), _row("Passes over jacket and cycle", s["passes"], "count")]
    if v.get("cycle"):
        rows.append(_row("Pump cycle balance", v["cycle"]["balance_rel"], "ratio", "turbine power left over, as a share of the pumps'"))
    if c["status"] != "not_applicable":
        rows += [_row("Chamber pressure found", c.get("pc_Pa"), "pressure"), _row("Mixture ratio found", c.get("of"), "of")]
    rows.append(_row("Solve time", s["seconds"], "time"))
    title = {"converged": "Converged", "not_converged": "Not converged"}.get(state) or ("Balanced by the pump cycle" if ok else "Not balanced")
    return {"state": state, "ok": ok, "title": title, "text": text, "rows": rows, "stale": status == "stale", "warnings": None}


def drawing(v: Mapping[str, Any]) -> dict[str, Any] | None:
    """UX-L2: the engine cut along its axis with its dimensions, x from the injector face, metres, all to one scale."""
    from ..reports import pictures
    pic = pictures.liquid(dict(v))
    if pic is None:
        return None
    c = v["chamber"]
    rc, rt, re = 0.5 * c["chamber_diameter_m"], 0.5 * c["throat_diameter_m"], 0.5 * c["exit_diameter_m"]
    xc, xt = c["cylinder_length_m"], c["length_to_throat_m"]
    xe = xt + c["nozzle_length_m"]
    half = [[x - v["contour"]["x_m"][0], r] for x, r in zip(v["contour"]["x_m"], v["contour"]["r_m"])]

    def dim(i: str, title: str, value: float, a: list[float], b: list[float], along: str, row: int = 0) -> dict[str, Any]:
        return {"id": i, "title": title, "value_m": value, "from": a, "to": b, "along": along, "row": row}
    dims = [dim("chamber_diameter", "Chamber diameter", 2 * rc, [0.35 * xc, -rc], [0.35 * xc, rc], "r"), dim("throat_diameter", "Throat diameter", 2 * rt, [xt, -rt], [xt, rt], "r"),
            dim("exit_diameter", "Exit diameter", 2 * re, [xe, -re], [xe, re], "r"), dim("cylinder_length", "Cylindrical chamber length", xc, [0.0, rc], [xc, rc], "x", 0),
            dim("length_to_throat", "Injector face to throat", xt, [0.0, rc], [xt, rt], "x", 1), dim("nozzle_length", "Throat to exit", c["nozzle_length_m"], [xt, rt], [xe, re], "x", 0),
            dim("total_length", "Injector face to exit", c["total_length_m"], [0.0, rc], [xe, re], "x", 2)]
    labels = [{"text": "Injector", "at": [0.0, 0.0], "side": "left"}, {"text": "Chamber", "at": [0.6 * xc, 0.0]}, {"text": "Throat", "at": [xt, 0.0]}, {"text": "Exit", "at": [xe, 0.0], "side": "right"}]
    return {"picture": pic, "contour": half, "dimensions": dims, "labels": labels, "box": pic["box"], "note": pic.get("note")}


# ----------------------------------------------------------------------------- UX-L3: injector

def face_pattern(v: Mapping[str, Any]) -> dict[str, Any]:
    """The injector seen from the chamber: every opening at its place, metres from the centre. Hole sizes and rings are the engine's; how far apart the holes of one element stand is drawn."""
    f, face = v["injector"], 0.5 * v["chamber"]["chamber_diameter_m"]
    out: dict[str, Any] = {"radius_m": face, "element": f["element"], "holes": [], "annuli": [], "rings_m": [r["radius_m"] for r in f["rings"]], "complete": True, "note": ""}
    if f["element"] == "pintle":
        r = 0.5 * f["detail"]["pintle_diameter_m"]
        ox, gap = f["streams"][0], f["detail"]["annulus_gap_m"]
        out["annuli"] = [{"x_m": 0.0, "y_m": 0.0, "inner_m": r, "outer_m": r + gap, "stream": "fuel"}]
        out["pintle_m"] = r
        half = 0.5 * ox["diameter_m"]
        out["slots"] = [{"angle_rad": 2.0 * math.pi * k / ox["orifices"], "half_width_m": half, "radius_m": r, "stream": "oxidizer"} for k in range(ox["orifices"])]
        out["note"] = "The oxidizer leaves through holes in the pintle's side, drawn as marks on its rim; the fuel leaves through the gap around it."
        return out
    if f["element"] == "coaxial_swirl":
        d = f["detail"]
        ri, gap = 0.5 * d["post_diameter_m"] + d["post_wall_m"], d["annulus_gap_m"]
        if f["elements"] * 2 > HOLES_MAX:
            out["complete"] = False
        else:
            for ring in f["rings"]:
                for k in range(ring["elements"]):
                    a = 2.0 * math.pi * k / ring["elements"]
                    x, y = ring["radius_m"] * math.sin(a), ring["radius_m"] * math.cos(a)
                    out["holes"].append({"x_m": x, "y_m": y, "radius_m": 0.5 * d["post_diameter_m"], "stream": "oxidizer"})
                    out["annuli"].append({"x_m": x, "y_m": y, "inner_m": ri, "outer_m": ri + gap, "stream": "fuel"})
        out["note"] = "Swirling oxidizer inside, fuel through the ring around it; sizes and rings to scale."
        return out
    per = inj.ELEMENTS[f["element"]]
    streams = f["streams"]
    if sum(s["orifices"] for s in streams) > HOLES_MAX:
        return {**out, "complete": False, "note": "Too many holes to draw one by one: the rings are shown."}
    d = max(s["diameter_m"] for s in streams)
    radii = out["rings_m"]
    pitch = min((b - a for a, b in zip(radii, radii[1:])), default=2.0 * min(radii[0], face - radii[0]))
    # radial places of an element's holes: (stream, step)
    order = {"doublet": [(0, -0.5), (1, 0.5)], "showerhead": [(0, -0.5), (1, 0.5)], "triplet": [(0, -1.0), (1, 0.0), (0, 1.0)], "like_doublet": [(0, -1.5), (0, -0.5), (1, 0.5), (1, 1.5)]}[f["element"]]
    span = max(abs(s) for _, s in order)
    step = min(2.2 * d, max(0.45 * pitch / span, 1.05 * d) if span else d)
    for ring in f["rings"]:
        for stream, s in order:
            x = streams[stream]
            n = max(1, round(ring["elements"] * x["orifices"] / f["elements"] / per[stream]))
            r = max(0.0, min(ring["radius_m"] + s * step, (face - 0.5 * x["diameter_m"]) * (1.0 - 1e-9)))
            for k in range(n):
                a = 2.0 * math.pi * k / n
                out["holes"].append({"x_m": r * math.sin(a), "y_m": r * math.cos(a), "radius_m": 0.5 * x["diameter_m"], "stream": x["stream"]})
    out["note"] = "Hole sizes and rings to scale; the distance between the holes of one element is drawn, not calculated."
    return out


def injector_checks(v: Mapping[str, Any], inputs: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The checks behind injector.design's warnings, one line each, passed ones too."""
    f, lib = v["injector"], data()["injector"]
    lo, hi = lib["dp_over_pc_guidance"]
    cl, ch = lib["cd_range"]
    out = []

    def check(i: str, title: str, ok: bool, value: Any, kind: str, wanted: str, why: str) -> None:
        out.append({"id": i, "title": title, "ok": bool(ok), "value": value, **_as(kind), "wanted": wanted, "why": why})
    for s in f["streams"]:
        n = s["stream"].capitalize()
        check(f"dp_{s['stream']}", f"{n} side: pressure drop over chamber pressure", s["dp_over_pc"] >= lo, s["dp_over_pc"], "percent", f"{lo * 100:.0f} to {hi * 100:.0f} % (NASA SP-125)", "a low drop lets chamber and feed swing together (chugging)")
        if s.get("diameter_m") and f["element"] != "pintle":
            check(f"hole_{s['stream']}", f"{n} side: hole diameter", s["diameter_m"] >= inj.ORIFICE_MIN, s["diameter_m"], "length", f"{inj.ORIFICE_MIN * 1e3:g} mm or more (guidance)", "smaller holes clog and are hard to drill")
        if f["element"] != "coaxial_swirl":
            check(f"cd_{s['stream']}", f"{n} side: discharge coefficient", cl <= s["cd"] <= ch, s["cd"], "ratio", f"{cl:g} to {ch:g} (NASA SP-125)", "outside it a flow test is the only basis")
    if f["packing"]:
        w = min(f["packing"], key=lambda p: p["ligament_m"] - p["needed_m"])
        check("web", f"Metal between neighbouring openings ({w['case']})", not any(p["warned"] for p in f["packing"]), w["ligament_m"], "length", f"{w['needed_m'] * 1e3:.2f} mm or more (guidance)", "too thin a web cracks or burns through")
    if f["element"] in ("doublet", "triplet"):
        a, b = lib["impingement_deg"]
        inc = f["detail"]["impingement_rad"]
        check("impingement", "Angle between the jets", a <= math.degrees(inc) <= b, inc, "angle", f"{a:g} to {b:g} deg (NASA SP-125)", "steeper jets splash back, flatter ones mix late")
        beta = f["detail"]["resultant_rad"]
        check("resultant", f"Direction of the joined jet, towards {f['detail']['resultant_towards']}", abs(math.degrees(beta)) <= RESULTANT_MAX_DEG, abs(beta), "angle", f"{RESULTANT_MAX_DEG:g} deg or less off the axis (guidance)", "a leaning spray heats one side of the wall")
    if f["element"] == "pintle":
        check("gap", "Width of the fuel gap", f["detail"]["annulus_gap_m"] >= 0.2e-3, f["detail"]["annulus_gap_m"], "length", "0.2 mm or more (guidance)", "a narrow gap is hard to make even around the pintle")
    if f.get("of_at_equal_drop") is not None:
        of = v["operating"]["of"]
        check("of", "Mixture ratio at one pressure drop on both sides", abs(f["of_at_equal_drop"] / of - 1.0) <= inj.OF_TOL, f["of_at_equal_drop"], "of", f"{of:.3g} within {inj.OF_TOL * 100:g} %", "otherwise the two tanks need different pressures")
    n_ox, n_fu = ((inputs.get("injector") or {}).get(s) or {} for s in SIDES)
    per = inj.ELEMENTS[f["element"]]
    if per[0] and n_ox.get("orifices") and n_fu.get("orifices"):
        check("whole", "Holes make whole elements", n_ox["orifices"] / per[0] == n_fu["orifices"] / per[1], f["elements"], "count", f"{per[0]} oxidizer and {per[1]} fuel holes each", "left-over holes have no partner")
    return out


def injector_page(v: Mapping[str, Any], inputs: Mapping[str, Any]) -> dict[str, Any]:
    f = v["injector"]
    names = {"oxidizer": v["propellant"]["oxidizer"]["id"], "fuel": v["propellant"]["fuel"]["id"]}
    gap, holes = f["element"] in ("pintle", "coaxial_swirl"), f["element"] != "coaxial_swirl"
    cols = [_col("side", "Stream", "text"), _col("openings", "Openings", "count")]
    if holes:
        cols.append(_col("diameter_m", "Hole diameter", "length"))
    if gap:
        cols.append(_col("gap_m", "Gap width", "length"))
        if f["element"] == "coaxial_swirl":
            cols.append(_col("post_diameter_m", "Post bore", "length"))
    cols += [_col("total_area_m2", "Total area", "small_area"), _col("cd", "Cd"), _col("dp_Pa", "Pressure drop", "pressure"), _col("dp_over_pc", "Drop / chamber", "percent"), _col("velocity_m_s", "Velocity", "speed"),
             _col("mdot_kg_s", "Flow", "mass_flow"), _col("momentum_N", "Momentum flow", "force"), _col("density_kg_m3", "Density", "density")]
    rows = []
    for s in f["streams"]:
        n = s["orifices"] if s.get("orifices") else f["elements"] if f["element"] == "coaxial_swirl" else 1
        rows.append({**{k: s.get(k) for k in ("diameter_m", "gap_m", "post_diameter_m", "total_area_m2", "cd", "dp_Pa", "dp_over_pc", "velocity_m_s", "mdot_kg_s", "density_kg_m3")}, "stream": s["stream"],
                     "side": f"{s['stream'].capitalize()} ({names[s['stream']]})", "openings": n, "momentum_N": s["mdot_kg_s"] * s["velocity_m_s"], "given": bool(s["given"])})
    facts = [_row("Elements", f["elements"], "count"), _row("Momentum ratio, oxidizer over fuel", f["momentum_ratio_ox_fuel"]), _row("Velocity ratio, oxidizer over fuel", f["velocity_ratio_ox_fuel"]),
             _row("Openings, share of the face", f["face_open_fraction"], "percent")]
    if f["element"] in ("doublet", "triplet"):
        facts.append(_row("Angle between the jets", f["detail"]["impingement_rad"], "angle"))
    if f["element"] == "pintle":
        facts += [_row("Pintle diameter", f["detail"]["pintle_diameter_m"], "length"), _row("Chamber over pintle diameter", f["detail"]["chamber_over_pintle"]), _row("Blockage of the pintle's rim", f["detail"]["blockage"], "percent")]
    checks = injector_checks(v, inputs)
    return {"element": f["element"], "title": f["title"], "columns": cols, "rows": rows, "facts": facts, "face": face_pattern(v), "checks": checks, "warned": sum(not c["ok"] for c in checks), "sources": f["sources"], "label": f["label"]}


# ----------------------------------------------------------------------------- UX-L4: feed

def waterfall(b: Mapping[str, Any], start: str) -> dict[str, Any]:
    """The pressure of one stream from its supply down to the chamber: each loss with the pressure before and after it."""
    losses = [i for i in b["items"] if i["id"] != "chamber"][::-1]
    pc = next(i["dp_Pa"] for i in b["items"] if i["id"] == "chamber")
    p, steps = b["supply_Pa"], [{"id": "supply", "title": start, "kind": "level", "from_Pa": 0.0, "to_Pa": b["supply_Pa"], "dp_Pa": None}]
    for i in losses:
        after = p - i["dp_Pa"]
        steps.append({"id": i["id"], "title": i["title"], "kind": "loss", "from_Pa": p, "to_Pa": after, "dp_Pa": i["dp_Pa"], "share": i["dp_Pa"] / b["losses_Pa"] if b["losses_Pa"] else 0.0,
                      **({"note": JACKET_NOTE, "validated": False} if i["id"] == "jacket" else {}), **({"source": i["source"]} if i.get("source") else {})})
        p = after
    steps.append({"id": "chamber", "title": "Chamber", "kind": "level", "from_Pa": 0.0, "to_Pa": pc, "dp_Pa": None})
    return {"stream": b["stream"], "steps": steps, "supply_Pa": b["supply_Pa"], "chamber_Pa": pc, "losses_Pa": b["losses_Pa"], "left_over_Pa": p - pc}


def _tank(t: Mapping[str, Any], name: str) -> dict[str, Any]:
    rows = [_row("Propellant loaded", t["loaded_kg"], "mass"), _row("of it left at the end", t["residual_kg"], "mass"), _row("Pressure", t["pressure_Pa"], "pressure"), _row("Volume", t["volume_m3"], "volume"),
            _row("Ullage", t["ullage_fraction"], "percent"), _row("Radius", t["radius_m"], "length"), _row("Length", t["length_m"], "length"), _row("Wall thickness", t["wall_m"], "length", "from strength" if t["wall_from"] == "strength" else t["wall_from"].replace("_", " ")),
            _row("Safety factor reached", t["safety_factor_reached"]), _row("Shell mass", t["mass_kg"], "mass")]
    return {"title": f"{name} tank", "shape": t["shape"], "ok": t["state"] == "ok", "rows": rows, "label": t["label"]}


def feed_page(v: Mapping[str, Any]) -> dict[str, Any]:
    f, pump = v["feed"], v["feed"]["kind"] == "pump_fed"
    out: dict[str, Any] = {"kind": f["kind"], "streams": [waterfall(f[s], "Pump outlet" if pump else "Tank") for s in SIDES], "jacket_note": JACKET_NOTE if v["cooling"]["jacket"] else None, "tanks": None, "pressurant": None, "needs_burn_time": v.get("tanks") is None}
    names = {s: v["propellant"][s]["id"] for s in SIDES}
    out["required"] = [_row(f"{s.capitalize()} ({names[s]}): {'pump outlet' if pump else 'tank'} pressure needed", f[s]["supply_Pa"], "pressure", id=s) for s in SIDES]
    if not pump:
        out["required"] += [_row(f"{s.capitalize()} tank pressure entered", f["supply_Pa"][s], "pressure", id=f"{s}_entered") for s in SIDES if abs(f["supply_Pa"][s] - f[s]["supply_Pa"]) > 1e-6 * f[s]["supply_Pa"]]
    t = v.get("tanks")
    if t:
        out["tanks"] = {"burn_time_s": t["burn_time_s"], "material": t["material"]["name"], "source": t["material"]["source"], "cards": [_tank(t[s], f"{s.capitalize()} ({names[s]})") for s in SIDES], "mass_kg": t["mass_kg"], "label": t["label"]}
    g = v.get("pressurant")
    if g:
        rows = [_row("Gas needed", g["gas_kg"], "mass", f"{g['expansion']} expansion" if g.get("expansion") else ""), _row("if the gas stays at one temperature", g["isothermal_kg"], "mass"), _row("if it takes up no heat", g["adiabatic_kg"], "mass")]
        b = g.get("bottle")
        if b:
            rows += [_row("Bottle pressure", b["pressure_Pa"], "pressure"), _row("Bottle volume", b["volume_m3"], "volume"), _row("Bottle wall", b["wall_m"], "length"), _row("Bottle mass, empty", b["mass_kg"], "mass")]
        out["pressurant"] = {"mode": g["mode"], "gas": g["gas"], "rows": [r for r in rows if r["value"] is not None], "label": g["label"]}
    end = v.get("end_of_burn")
    if end:
        out["end_of_burn"] = {"ok": bool(end["converged"]), "text": "At the end of the blowdown" if end["converged"] else "At the end of the blowdown the tanks no longer feed the chamber: " + end["message"],
                              "rows": [_row("Chamber pressure", end.get("pc_Pa"), "pressure"), _row("Mixture ratio", end.get("of"), "of"), _row("Vacuum thrust", end.get("thrust_vac_N"), "thrust")] if end["converged"] else []}
    return out


# ----------------------------------------------------------------------------- UX-L5: heat

def thermal_page(v: Mapping[str, Any]) -> dict[str, Any]:
    from .library import wall
    c = v["cooling"]
    service = wall(c["material"])["service_K"]
    out: dict[str, Any] = {"label": "screening estimate", "kind": c["kind"], "material": c["material"], "service_K": service, "flux": None, "jacket": None, "film": None, "facts": [], "notes": [], "jacket_note": None}
    fx, j = c["flux"], c["jacket"]
    x_throat = 0.0
    if fx:
        q = fx["curves"]
        out["flux"] = {"x_m": q["x_m"], "q_W_m2": q["q_W_m2"], "r_m": q["r_m"], "wall_K": fx["wall_K"], "adiabatic_wall_K": q["adiabatic_wall_K"], "film_effectiveness": q["film_effectiveness"]}
        out["facts"] += [_row("Peak heat flux", fx["flux_max_W_m2"], "heat_flux", id="flux_max"), _row("Place of the peak", fx["flux_max_x_m"], "length", "from the throat; minus is towards the injector", id="flux_max_x"),
                         _row("Heat into the wall, chamber and nozzle", fx["heat_load_W"], "kilowatts", id="heat_load"), _row("Wall held at", fx["wall_K"], "temperature", id="wall_held")]
    if j:
        q = j["curves"]
        out["jacket"] = {k: q[k] for k in ("x_m", "wall_hot_K", "wall_cold_K", "coolant_K", "coolant_Pa", "coolant_velocity_m_s", "q_W_m2")}
        over = j["wall_max_K"] > service
        out["facts"] += [_row("Hottest wall, gas side", j["wall_max_K"], "temperature", f"above the {service:g} K the material is good for" if over else f"the material is good for {service:g} K", id="wall_max", ok=not over),
                         _row("Coolant warms by", j["coolant_rise_K"], "temperature_delta", id="coolant_rise"), _row("Jacket pressure drop", j["pressure_drop_Pa"], "pressure", "not validated", id="jacket_dp", ok=False)]
        out["jacket_note"] = JACKET_NOTE
    if c["film"]:
        m = c["film"]
        out["film"] = [_row("Film flow", m["mdot_kg_s"], "mass_flow"), _row("Share of the fuel", m["fuel_share"], "percent"), _row("Vacuum Isp with the film", m["isp_vac_s"], "isp", m["loss_note"]), _row("without it", m["isp_vac_without_s"], "isp")]
    if c["kind"] == "none":
        out["notes"].append(f"This chamber has no cooling. The curve is the heat that flows into a wall held at {fx['wall_K']:g} K; an uncooled wall gets hotter until it fails or the burn ends." if fx else "This chamber has no cooling.")
    elif c["kind"] == "ablative":
        out["notes"].append("An ablative wall takes the heat by charring. The curve is the heat into its surface; how deep it chars is not calculated.")
    out["throat_x_m"] = x_throat
    return out


# ----------------------------------------------------------------------------- UX-L6: pump cycle (LIQ-17)

PUMP_COLUMNS = (_col("name", "Pump", "text"), _col("mdot_kg_s", "Flow", "mass_flow"), _col("inlet_Pa", "Inlet", "pressure"), _col("discharge_Pa", "Outlet", "pressure"), _col("head_m", "Head", "altitude"), _col("efficiency", "Efficiency", "percent"), _col("power_W", "Power", "kilowatts"))
TURBINE_COLUMNS = (_col("name", "Turbine", "text"), _col("mdot_kg_s", "Gas flow", "mass_flow"), _col("inlet_K", "Inlet", "temperature"), _col("inlet_Pa", "Inlet pressure", "pressure"), _col("outlet_Pa", "Outlet pressure", "pressure"), _col("pressure_ratio", "Pressure ratio"),
                   _col("efficiency", "Efficiency", "percent"), _col("power_W", "Power", "kilowatts"))


def balance(c: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Power given and power taken. The rows add up to nothing when the cycle balances."""
    rows = [_row(t["name"], t["power_W"], "kilowatts", id=f"turbine{i}", role="gives") for i, t in enumerate(c["turbines"])]
    if c["cycle"] == "electric_pump":
        rows.append(_row("Electric motor", c["pump_power_W"], "kilowatts", id="motor", role="gives"))
    else:
        lost = sum(t["power_W"] for t in c["turbines"]) * (1.0 - c["mechanical_efficiency"])
        rows.append(_row("Bearings and seals", -lost, "kilowatts", f"mechanical efficiency {c['mechanical_efficiency']:.3g}", id="mechanical", role="takes"))
    rows += [_row(p["name"], -p["power_W"], "kilowatts", id=f"pump{i}", role="takes") for i, p in enumerate(c["pumps"])]
    if c.get("drag_W"):
        rows.append(_row("Drag of the turbopump", -c["drag_W"], "kilowatts", id="drag", role="takes"))
    left, whole = sum(r["value"] for r in rows), c["pump_power_W"]
    rows.append(_row("Left over", left if abs(left) > 1e-9 * whole else 0.0, "kilowatts", id="sum", role="sum"))
    return rows


def _pipe(kind: str, points: list[list[float]], label: Mapping[str, Any] | None = None, at: list[float] | None = None) -> dict[str, Any]:
    return {"stream": kind, "points": points, **({"label": label, "at": at} if label else {})}


def diagram(v: Mapping[str, Any]) -> dict[str, Any]:
    """The flow diagram of the cycle on a grid 24 wide and 15 high: boxes with their numbers and the pipes between them."""
    c = v["cycle"]
    kind = c["cycle"]
    pumps = {p["stream"]: p for p in c["pumps"]}
    ts, gen, jacket = c["turbines"], c.get("generator"), v["cooling"]["jacket"]
    nodes: list[dict[str, Any]] = []

    def node(i: str, shape: str, title: str, x: float, y: float, w: float, h: float, rows: list | None = None, stream: str = "") -> None:
        nodes.append({"id": i, "shape": shape, "title": title, "x": x, "y": y, "w": w, "h": h, "rows": rows or [], "stream": stream})
    names = {s: v["propellant"][s]["id"] for s in SIDES}
    node("tank_ox", "tank", f"{names['oxidizer']} tank", 0.5, 0.5, 4.5, 1.8, [_row("", pumps["oxidizer"]["inlet_Pa"], "pressure")], "oxidizer")
    node("tank_fuel", "tank", f"{names['fuel']} tank", 19.0, 0.5, 4.5, 1.8, [_row("", pumps["fuel"]["inlet_Pa"], "pressure")], "fuel")
    for s, x in (("oxidizer", 0.5), ("fuel", 19.0)):
        node(f"pump_{'ox' if s == 'oxidizer' else 'fuel'}", "pump", pumps[s]["name"], x, 4.2, 4.5, 2.4, [_row("", pumps[s]["discharge_Pa"], "pressure"), _row("", pumps[s]["power_W"], "kilowatts")], s)
    if kind == "electric_pump":
        node("motor", "motor", "Electric motor", 9.2, 4.2, 5.6, 2.4, [_row("", c["pump_power_W"], "kilowatts")])
        node("battery", "battery", "Battery", 9.2, 0.5, 5.6, 1.8, [_row("", c["battery_mass_kg"], "mass")])
    else:
        node("turbine", "turbine", "Turbine" if len(ts) == 1 else "Turbines", 9.2, 4.2, 5.6, 2.4, [_row("", sum(t["power_W"] for t in ts), "kilowatts"), _row("", ts[0]["inlet_K"], "temperature")], "gas")
    if gen:
        node("generator", "burner", "Preburner" if kind == "staged_combustion" else "Gas generator", 9.2, 0.5, 5.6, 1.8, [_row("", gen["temperature_K"], "temperature"), _row("O/F", gen["of"], "of")], "gas")
    node("chamber", "chamber", "Chamber", 9.2, 9.4, 5.6, 2.6, [_row("", v["operating"]["pc_Pa"], "pressure"), _row("", v["performance"]["thrust_vac_N"], "thrust")])
    if jacket:
        node("jacket", "jacket", "Cooling jacket", 19.0, 9.4, 4.5, 2.6, [_row("", jacket["outlet"]["T_K"], "temperature", "at its outlet")], "fuel")
    mo, mf = c["mdot_oxidizer_kg_s"], c["mdot_fuel_kg_s"]
    pipes = [_pipe("oxidizer", [[2.75, 2.3], [2.75, 4.2]]), _pipe("fuel", [[21.25, 2.3], [21.25, 4.2]]), _pipe("shaft", [[5.0, 5.4], [9.2, 5.4]]), _pipe("shaft", [[14.8, 5.4], [19.0, 5.4]])]
    flow = lambda x: _row("", x, "mass_flow")                                                               # noqa: E731
    pipes.append(_pipe("oxidizer", [[2.75, 6.6], [2.75, 10.2], [9.2, 10.2]], flow(mo), [3.2, 9.7]))
    if kind == "electric_pump":
        pipes.append(_pipe("power", [[12.0, 2.3], [12.0, 4.2]]))
    fuel_in = [[19.0, 10.7], [14.8, 10.7]] if jacket else [[21.25, 6.6], [21.25, 10.7], [14.8, 10.7]]
    if jacket:
        pipes.append(_pipe("fuel", [[21.25, 6.6], [21.25, 9.4]], flow(mf), [21.7, 8.2]))
    if kind in ("electric_pump", "gas_generator"):
        pipes.append(_pipe("fuel", fuel_in, None if jacket else flow(mf), None if jacket else [15.4, 11.4]))
    if kind == "gas_generator":
        pipes += [_pipe("oxidizer", [[5.0, 4.8], [7.0, 4.8], [7.0, 1.4], [9.2, 1.4]]), _pipe("fuel", [[19.0, 4.8], [17.0, 4.8], [17.0, 1.4], [14.8, 1.4]]), _pipe("gas", [[12.0, 2.3], [12.0, 4.2]], flow(gen["mdot_kg_s"]), [12.4, 3.4]),
                  _pipe("gas", [[12.0, 6.6], [12.0, 7.9], [17.2, 7.9], [17.2, 14.2]], _row("overboard", c["overboard_kg_s"], "mass_flow"), [12.4, 8.6])]
    elif kind == "expander":
        pipes += [_pipe("fuel", [[19.0, 10.0], [16.4, 10.0], [16.4, 7.6], [13.4, 7.6], [13.4, 6.6]], _row("warmed fuel", ts[0]["mdot_kg_s"], "mass_flow"), [15.0, 7.2]), _pipe("fuel", [[10.6, 6.6], [10.6, 9.4]], _row("to the injector", c["mdot_fuel_kg_s"], "mass_flow"), [5.4, 8.0])]
    elif kind == "expander_bleed":
        pipes += [_pipe("fuel", [[19.0, 11.2], [14.8, 11.2]]), _pipe("fuel", [[19.0, 10.0], [16.4, 10.0], [16.4, 7.6], [13.4, 7.6], [13.4, 6.6]], flow(ts[0]["mdot_kg_s"]), [15.0, 7.2]),
                  _pipe("gas", [[10.6, 6.6], [10.6, 8.0], [7.4, 8.0], [7.4, 14.2]], _row("overboard", c["overboard_kg_s"], "mass_flow"), [3.2, 8.4])]
    elif kind == "staged_combustion":
        rich = gen.get("side") == "fuel_rich"
        if rich:
            pipes += [_pipe("fuel", [[19.0, 10.0], [17.0, 10.0], [17.0, 1.4], [14.8, 1.4]] if jacket else [[19.0, 4.8], [17.0, 4.8], [17.0, 1.4], [14.8, 1.4]]), _pipe("oxidizer", [[5.0, 4.8], [7.0, 4.8], [7.0, 1.4], [9.2, 1.4]])]
        else:
            pipes += [_pipe("oxidizer", [[5.0, 4.8], [7.0, 4.8], [7.0, 1.4], [9.2, 1.4]]), _pipe("fuel", [[19.0, 4.8], [17.0, 4.8], [17.0, 1.4], [14.8, 1.4]]), _pipe("fuel", fuel_in)]
        pipes += [_pipe("gas", [[12.0, 2.3], [12.0, 4.2]], flow(gen["mdot_kg_s"]), [12.4, 3.4]), _pipe("gas", [[12.0, 6.6], [12.0, 9.4]], _row("to the injector", gen["mdot_kg_s"], "mass_flow"), [12.4, 8.2])]
    pipes.append(_pipe("gas", [[12.0, 12.0], [12.0, 14.6]], _row("Isp", v["engine"]["isp_vac_s"], "isp"), [12.5, 13.6]))
    return {"w": 24.0, "h": 15.0, "nodes": nodes, "pipes": pipes}


def cycle_page(v: Mapping[str, Any]) -> dict[str, Any]:
    from .cycles import CYCLES, LABEL
    c = v.get("cycle")
    kinds = [{"id": k, "title": t} for k, t in CYCLES.items()]
    if not c:
        return {"kind": None, "label": LABEL, "kinds": kinds, "text": "This engine is fed by the pressure in its tanks. There is no pump and no cycle to balance.", "jacket_note": None}
    facts = [_row("Pumps need", c["pump_power_W"], "kilowatts", id="pump_power"), _row("Flow that leaves without the chamber", c["overboard_kg_s"], "mass_flow", id="overboard"), _row("Isp lost by it", c["isp_loss_s"], "isp", id="isp_loss")]
    if c.get("best_pressure_ratio"):
        facts.append(_row("Turbine pressure ratio with the most power", c["best_pressure_ratio"], id="best_ratio"))
    if c["cycle"] == "electric_pump":
        facts += [_row("Battery", c["battery_mass_kg"], "mass", f"set by {c['battery_set_by']}", id="battery"), _row("Motor", c["motor_mass_kg"], "mass", id="motor_mass"), _row("Battery energy", c["battery_energy_J"], "energy", id="battery_energy")]
    if c.get("generator"):
        facts.append(_row("Gas temperature", c["generator"]["temperature_K"], "temperature", c["generator"].get("source") or "", id="gas_T"))
    return {"kind": c["cycle"], "title": c["title"], "label": LABEL, "kinds": kinds, "balance": balance(c), "pumps": {"columns": list(PUMP_COLUMNS), "rows": c["pumps"]}, "turbines": {"columns": list(TURBINE_COLUMNS), "rows": c["turbines"]},
            "facts": facts, "diagram": diagram(v), "warnings": c["warnings"], "jacket_note": JACKET_NOTE if v["cooling"]["jacket"] else None}


def compare(answer: Mapping[str, Any]) -> dict[str, Any]:
    """api/t26.py's cycle comparison as a table: each cycle balanced, or refused with the chamber pressure it could reach."""
    cols = [_col("title", "Cycle", "text"), _col("state", "Balance", "text"), _col("isp_vac_s", "Vacuum Isp", "isp"), _col("pump_power_W", "Pump power", "kilowatts"), _col("overboard_kg_s", "Overboard flow", "mass_flow"),
            _col("pc_max_Pa", "Greatest chamber pressure", "pressure")]
    rows = []
    for r in answer["rows"]:
        a, e = r.get("result") or {}, r.get("error") or {}
        rows.append({"id": r["cycle"], "title": r["title"], "ok": bool(a), "state": "balances" if a else "does not balance" if e.get("code") == "NO_BALANCE" else "not possible here", "why": e.get("message") or "", "fix": e.get("fix") or "",
                     **{k: a.get(k) for k in ("isp_vac_s", "pump_power_W", "overboard_kg_s")}, "pc_max_Pa": r.get("pc_max_Pa")})
    return {"columns": cols, "rows": rows, "note": answer["note"], "label": answer["label"], "pc_Pa": answer["pc_Pa"]}


# ----------------------------------------------------------------------------- UX-L7: stability and mass

def stability_page(s: Mapping[str, Any]) -> dict[str, Any]:
    """`s`: a stability screening (the engine's own, or POST /v1/liquid/stability's with another dead time)."""
    names = {"1L": "First lengthwise", "2L": "Second lengthwise", "1T": "First sideways (tangential)", "2T": "Second sideways (tangential)", "3T": "Third sideways (tangential)", "1R": "First radial"}
    c = s["chugging"]
    td = c.get("dead_time_s")
    verdict = "enter a dead time to judge" if c.get("stable") is None else "steady" if c["stable"] else "swings grow"
    return {"modes": [{"id": k, "title": names.get(k, k), "frequency_Hz": f} for k, f in s["modes_Hz"].items()], "mode_columns": [_col("id", "Mode", "text"), _col("title", "Shape", "text"), _col("frequency_Hz", "Frequency", "frequency")],
            "chugging": {"verdict": verdict, "stable": c.get("stable"), "dead_time_s": td, "rows": [_row("Longest steady dead time", c["limit_s"], "milliseconds", "none: steady at any dead time" if c["limit_s"] is None else "", id="limit"),
                         _row("Dead time", td, "milliseconds", id="dead_time"), _row("Time the gas stays in the chamber", c["residence_s"], "milliseconds", id="residence"), _row("Frequency at the limit", c["frequency_Hz"], "frequency", id="frequency"), _row("Loop gain", c["gain"], id="gain")]},
            "stiffness": [_row(f"{x['stream'].capitalize()} side: injector drop over chamber pressure", x["dp_over_pc"], "percent", ok=not x["low"]) for x in s["injector"]],
            "lines": [{**_row(f"{x['stream'].capitalize()} line, quarter wave", x["quarter_wave_Hz"], "frequency", ("close to the " + ", ".join(n["mode"] for n in x["near"])) if x["near"] else ""), "ok": not x["near"]} for x in s["feed"]],
            "not_checked": list(s.get("lines_not_checked") or []), "warnings": list(s["warnings"]), "label": s["label"]}


def mass_page(v: Mapping[str, Any]) -> dict[str, Any]:
    m = v["dry_mass"]
    return {"label": m["label"], "columns": [_col("title", "Part", "text"), _col("mass_kg", "Mass", "mass")], "rows": [dict(p) for p in m["parts"]], "total_kg": m["total_kg"], "note": "Compared with three engines that flew, this estimate stays within a factor of two."}


# ----------------------------------------------------------------------------- the page

def nozzle_page(v: Mapping[str, Any]) -> dict[str, Any]:
    c, p = v["chamber"], v["performance"]
    s = v["separation"]
    return {"type": c["nozzle_type"], "rows": [_row("Area ratio", p["eps"]), _row("Throat diameter", c["throat_diameter_m"], "length"), _row("Exit diameter", c["exit_diameter_m"], "length"), _row("Length from the throat", c["nozzle_length_m"], "length"), _row("Exit pressure", p["pe_Pa"], "pressure")],
            "angles_from": c["nozzle_angles_from"], "separates": any(x["separates"] for x in s["criteria"]), "expansion": p["expansion"]}


def chamber_page(v: Mapping[str, Any]) -> dict[str, Any]:
    c = v["chamber"]
    return {"rows": [_row("L*", c["lstar_m"], "length", c["lstar_source"]), _row("Contraction ratio", c["contraction_ratio"], "ratio", c["contraction_source"]), _row("Chamber volume", c["volume_m3"], "volume"), _row("Time the gas stays", c["residence_s"], "milliseconds")], "lstar_range_m": c["lstar_range_m"], "lstar_note": c["lstar_note"]}


def taken(v: Mapping[str, Any]) -> dict[str, float]:
    """What the engine used for each input that may be left empty, by its path: the page shows it in the empty field."""
    c, i, k, t, g, j = v["chamber"], v["injector"], v["cycle"] or {}, v.get("tanks") or {}, v.get("pressurant") or {}, (v["cooling"].get("jacket") or {}).get("geometry") or {}
    out: dict[str, Any] = {"efficiency.cstar": v["performance"]["cstar_efficiency"], "efficiency.nozzle": v["performance"]["nozzle_efficiency"], "chamber.lstar_m": c["lstar_m"], "chamber.contraction_ratio": c["contraction_ratio"],
                           "chamber.convergent_half_angle_rad": c["convergent_half_angle_rad"], "injector.elements": i["elements"], "injector.impingement_rad": (i.get("detail") or {}).get("impingement_rad"), "cooling.wall_K": (v["cooling"].get("flux") or {}).get("wall_K"),
                           "tanks.residual_fraction": t.get("residual_fraction"), "pressurant.bottle_Pa": (g.get("bottle") or {}).get("pressure_Pa"), "pressurant.temperature_K": (g.get("bottle") or {}).get("temperature_K"),
                           "pressurant.bottle_end_Pa": g.get("bottle_end_Pa"), "mass.accessories_share": v["dry_mass"].get("accessories_share")}
    for n, who in enumerate(("oxidizer", "fuel")):
        p, s, b, tank = v["propellant"][who], i["streams"][n], v["feed"][who], t.get(who) or {}
        pipe = next((x for x in b["items"] if x["id"] == "line"), {})
        out |= {f"propellant.{who}_T_K": p["T_K"], f"propellant.{who}_density_kg_m3": p["density_kg_m3"], f"tanks.{who}_Pa": tank.get("pressure_Pa"), **{f"injector.{who}.{f}": s.get(f) for f in ("cd", "dp_over_pc", "orifices", "diameter_m")},
                f"feed.{who}.line_diameter_m": b.get("line_diameter_m"), f"feed.{who}.line_length_m": b.get("line_length_m"), **{f"feed.{who}.{f}": pipe.get(f) for f in ("friction_factor", "fittings_k")}}
    for f in ("ullage_fraction", "radius_m", "safety_factor"):
        a, b = ((t.get(who) or {}).get(f) for who in ("oxidizer", "fuel"))
        out[f"tanks.{f}"] = a if a == b else None                                             # one field for both tanks: shown only where they agree
    out |= {f"cooling.regenerative.{f}": j.get(f) for f in ("channels", "rib_m", "height_m", "wall_m", "to_area_ratio")}
    if k:
        turbine, gen = (k["turbines"] or [{}])[0], k.get("generator") or k.get("preburner") or {}
        out |= {"cycle.oxidizer_pump_efficiency": k["pumps"][0]["efficiency"], "cycle.fuel_pump_efficiency": k["pumps"][1]["efficiency"], "cycle.turbine_efficiency": turbine.get("efficiency"), "cycle.mechanical_efficiency": k.get("mechanical_efficiency"),
                "cycle.turbine_inlet_K": turbine.get("inlet_K"), "cycle.pressure_ratio": turbine.get("pressure_ratio"), "cycle.generator_Pa": gen.get("pressure_Pa") if k["cycle"] == "gas_generator" else None}
    for x in v["dry_mass"].get("turbopumps") or []:
        out[f"mass.{'oxidizer' if x['name'].startswith('Oxidizer') else 'fuel'}_pump_speed_rad_s"] = x.get("speed_rad_s")
    return {p: float(x) for p, x in out.items() if isinstance(x, (int, float)) and not isinstance(x, bool)}


def results(v: Mapping[str, Any], inputs: Mapping[str, Any], status: str = "solved", warnings: list | None = None) -> dict[str, Any]:
    out = {"kpis": kpis(v), "targets": targets(v), "solve": solve_summary(v, status), "drawing": drawing(v), "chamber": chamber_page(v), "injector": injector_page(v, inputs), "feed": feed_page(v), "thermal": thermal_page(v),
           "cycle": cycle_page(v), "stability": stability_page(v["stability"]), "mass": mass_page(v), "nozzle": nozzle_page(v), "taken": taken(v), "effects_left_out": v["effects_left_out"], "source": v["propellant"]["thermo"]}
    out["solve"]["warnings"] = len(warnings or [])
    m = motor_page(v)
    if m:
        out["motor"] = m
    return out


def motor_page(v: Mapping[str, Any]) -> dict[str, Any] | None:
    """LIQ-18 (T32a): the engine, its tanks and its pressurant as the motor a flight takes; None without a burn time."""
    from ..core.modules import ModuleError
    from ..motors import own
    from . import export
    try:
        lay = own.liquid_layout(v)
    except ModuleError:
        return None
    m = export.as_motor(v, lay)
    n, h = m["nominal"], m["hardware"]
    full, xf, empty, xe = own._balance(lay["parts"])
    rows = [_row("Total impulse", n["total_impulse_Ns"], "impulse", f"class {n['class']['letter']}"), _row("Thrust", n["peak_thrust_N"], "thrust", "at the ambient pressure of this page"), _row("Burn time", v["tanks"]["burn_time_s"], "time"),
            _row("Diameter", h["outer_diameter_m"], "length", "the widest part"), _row("Length", h["length_m"], "length", "bottle, tanks and engine in one line"), _row("Loaded mass", full, "mass"),
            _row("Propellant that burns", h["propellant_mass_kg"], "mass"), _row("Centre of gravity, full", xf, "length", "from the front"), _row("Centre of gravity, empty", xe, "length", "from the front")]
    return {"rows": rows, "warnings": lay["warnings"], "note": "Without plumbing, supports and gaps: the masses and the length are rough estimates. " + " ".join(f"{w[0].upper()}{w[1:]}." for w in lay["warnings"])
            + " Use in flight puts the engine into the motor configuration: the flight then follows every change made here. The .eng and .rse files hold the same curve for other simulators."}


def tables(page: Mapping[str, Any]) -> list[tuple[str, dict]]:
    """Every table column of the page, for the check that each number has a unit it can be shown in."""
    i, c, s, m = page["injector"], page["cycle"], page["stability"], page["mass"]
    out = [("injector", x) for x in i["columns"]] + [("stability", x) for x in s["mode_columns"]] + [("mass", x) for x in m["columns"]]
    if c.get("pumps"):
        out += [("pumps", x) for x in c["pumps"]["columns"]] + [("turbines", x) for x in c["turbines"]["columns"]]
    return out
