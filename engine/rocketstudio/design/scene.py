"""DES-08 (2-D), UX-RD3 (T13): the rocket's side and back views as a retained scene in metres.

The engine draws nothing; it gives the outlines, to scale, from the same placement and shapes the mass and
aerodynamics use (rocketstudio.design.massprops.place, shapes.Profile, fin planforms), so the drawing cannot
disagree with the numbers. The page keeps the scene, transforms it to the screen (zoom, pan, rotation about the
axis with the dial) and hit-tests it; it rebuilds nothing per frame (ADR-013 decision 2).

side items  {id, type, name, kind, hidden, depth, mass_kg, cg_x_m, x0, x1, shapes, fins}
            shapes: [{poly: [[x, y], ...], inst: [[ly, lz], ...]}]: a closed outline in the plane through the axis
            (x from the nose tip, positive aft; y radial), drawn once per instance at the lateral offset (ly, lz):
            on screen y_view = poly_y + ly cos(phi) - lz sin(phi) for the rotation phi
            fins: [{x0, r, ang, ly, lz, outline}]: one per fin, the planform in fin-local coordinates (x along the
            root from its leading edge, y outward), its root leading edge at x0 and radius r, at roll angle ang:
            y_view = ly cos(phi) - lz sin(phi) + (r + y) cos(ang + phi)
back items  {id, type, name, kind, hidden, circles: [[ly, lz, r_out, r_in]], fins: [{ang, r, span, thickness, ly, lz}]}
            looking forward from behind the rocket, y to the right, z up, rotated by phi on screen
kinds       body, internal, fin, recovery, mass, lug, motor (the colour and dash of each are the page's)
"""

from __future__ import annotations

import copy
import math
from typing import Any

import numpy as np

from . import model
from .massprops import (aft_radius, fin_planform, inner_radius, outer_radius_at, place, profile, resolve_auto, structure)
from .model import ASSEMBLY_TYPES, BODY_TYPES, FIN_TYPES

BODY_SAMPLES = 48            # points along a nose cone or transition outline
KIND = {"nose_cone": "body", "body_tube": "body", "transition": "body", "inner_tube": "internal", "tube_coupler": "internal",
        "centering_ring": "internal", "bulkhead": "internal", "engine_block": "internal", "parachute": "recovery",
        "streamer": "recovery", "shock_cord": "recovery", "mass_component": "mass", "launch_lug": "lug", "rail_button": "lug",
        "add_on": "lug",
        "trapezoid_fins": "fin", "elliptical_fins": "fin", "freeform_fins": "fin", "tube_fins": "fin"}
DEPTH = {"internal": 1, "recovery": 2, "mass": 2, "motor": 1, "body": 3, "fin": 4, "lug": 4}


def _rect(x0: float, x1: float, y0: float, y1: float) -> list[list[float]]:
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _body_outline(c: dict, x0: float) -> list[list[float]]:
    L = c["length_m"]
    if c["type"] == "body_tube":
        r = c["outer_radius_m"]
        return _rect(x0, x0 + L, -r, r)
    pr = profile(c)
    xs = np.linspace(0.0, L, BODY_SAMPLES + 1)
    rs = np.asarray(pr.radius(xs), dtype=float)
    top = [[x0 + float(x), float(r)] for x, r in zip(xs, rs)]
    bot = [[x0 + float(x), -float(r)] for x, r in zip(xs[::-1], rs[::-1])]
    return top + bot


def _shoulders(c: dict, x0: float) -> list[list[list[float]]]:
    out = []
    L = c["length_m"]
    for key, fore in (("aft_shoulder", False), ("fore_shoulder", True)):
        sh = c.get(key) or {}
        if sh.get("length", 0) > 0 and sh.get("radius", 0) > 0:
            a, b = (x0 - sh["length"], x0) if fore else (x0 + L, x0 + L + sh["length"])
            out.append(_rect(a, b, -sh["radius"], sh["radius"]))
    return out


def _along(shapes: list[dict], xs: list[float], x0: float) -> list[dict]:
    """T24: a part repeated along the rocket (rings, rail buttons) drawn at every place, not only at the first."""
    out = []
    for sh in shapes:
        for x in dict.fromkeys(round(v, 9) for v in xs):
            out.append({**sh, "poly": [[p[0] + x - x0, p[1]] for p in sh["poly"]],
                        "inst": [i for i, v in zip(sh["inst"], xs) if round(v, 9) == x]})
    return out


def build(design: dict, motors: dict | None = None) -> dict[str, Any]:
    """DES-08: the side and back views of `design` (normalized), in metres."""
    rocket = copy.deepcopy(design["rocket"])
    resolve_auto(rocket)
    places = place(rocket)
    s = structure({"rocket": rocket})
    rows = {r["id"]: r for r in s["rows"]}
    side, back = [], []
    length, rmax, reach = 0.0, 0.0, 0.0                       # reach: the farthest a drawn body part is from the axis (pods and boosters sit beside it)
    for c, parent in model.walk(rocket):
        t = c["type"]
        pl = places.get(c["id"])
        if pl is None or t in ("rocket", "stage") or t in ASSEMBLY_TYPES:
            continue
        kind = KIND.get(t, "internal")
        inst = [[float(y), float(z)] for (_, y, z, _) in pl.instances]
        x0 = float(pl.instances[0][0]) if pl.instances else 0.0
        row = rows.get(c["id"], {})
        item = {"id": c["id"], "type": t, "name": c["name"], "kind": kind, "hidden": bool(c.get("hidden")), "depth": DEPTH[kind],
                "color": (c.get("appearance") or {}).get("color", ""), "opacity": (c.get("appearance") or {}).get("opacity", 1.0),
                "mass_kg": row.get("own_mass_kg", 0.0), "cg_x_m": row.get("own_cg_x_m"), "shapes": [], "fins": []}
        bk = {"id": c["id"], "type": t, "name": c["name"], "kind": kind, "hidden": bool(c.get("hidden")), "circles": [], "fins": []}
        if t in BODY_TYPES:
            item["shapes"].append({"poly": _body_outline(c, x0), "inst": inst})
            for sh in _shoulders(c, x0):
                item["shapes"].append({"poly": sh, "inst": inst, "role": "shoulder"})
            r = max(aft_radius(c), c.get("fore_radius_m", 0.0) if t == "transition" else 0.0,
                    c["outer_radius_m"] if t == "body_tube" else 0.0, c["aft_radius_m"] if t == "nose_cone" else 0.0)
            ri = 0.0 if c.get("filled") else max(r - c.get("thickness_m", 0.0), 0.0)
            bk["circles"] = [[ly, lz, r, ri] for ly, lz in inst]
            length = max(length, x0 + c["length_m"])
            rmax = max(rmax, r)
            reach = max([reach, *(r + math.hypot(ly, lz) for ly, lz in inst)])
        elif t in ("trapezoid_fins", "elliptical_fins", "freeform_fins"):
            pf = fin_planform(c)
            outline = [[float(a), float(b)] for a, b in pf.outline]
            rb = outer_radius_at(parent, max(x0 - pl.parent_x, 0.0)) if parent is not None else 0.0
            for (x, y, z, ang) in pl.instances:
                item["fins"].append({"x0": float(x), "r": float(rb), "ang": float(ang), "ly": float(y), "lz": float(z), "outline": outline})
                bk["fins"].append({"ang": float(ang), "r": float(rb), "span": float(pf.span), "thickness": c["thickness_m"], "ly": float(y),
                                   "lz": float(z)})
        elif t == "tube_fins":
            r = c["outer_radius_m"]
            for (x, y, z, ang) in pl.instances:
                rb = outer_radius_at(parent, max(x - pl.parent_x, 0.0)) if parent is not None else 0.0
                cy, cz = y + (rb + r) * math.cos(ang), z + (rb + r) * math.sin(ang)
                item["shapes"].append({"poly": _rect(x, x + c["length_m"], -r, r), "inst": [[float(cy), float(cz)]]})
                bk["circles"].append([float(cy), float(cz), r, max(r - c["thickness_m"], 0.0)])
        elif t in ("launch_lug", "rail_button"):
            if t == "launch_lug":
                L, r = c["length_m"], c["outer_radius_m"]
                ri = max(r - c["thickness_m"], 0.0)
            else:
                L, r, ri = c["outer_diameter_m"], c["height_m"] / 2, 0.0
            rb = outer_radius_at(parent, max(x0 - pl.parent_x, 0.0)) if parent is not None else 0.0
            if t == "rail_button":                                 # massprops places it on the surface; centre half its height out
                inst = [[ly + r * math.cos(c["angle_offset_rad"]), lz + r * math.sin(c["angle_offset_rad"])] for ly, lz in inst]
                L_poly = _rect(x0, x0 + L, -r, r)
            else:
                L_poly = _rect(x0, x0 + L, -r, r)
            item["shapes"].append({"poly": L_poly, "inst": inst})
            bk["circles"] = [[ly, lz, r, ri] for ly, lz in inst]
        elif t == "add_on":                                        # AER-13: its side profile on the surface, turned by its angle
            L, hh = c["length_m"], c["height_m"]
            rb = outer_radius_at(parent, max(x0 - pl.parent_x, 0.0)) if parent is not None else 0.0
            nose = min(c["nose_length_m"], L) if c["addon_kind"] in ("camera_shroud", "raceway", "fairing") else 0.0
            tail = min(nose, L - nose) * (1.0 - c["base_fraction"] if c["addon_kind"] == "camera_shroud" else 1.0) if nose > 0 else 0.0
            outline = [[0.0, 0.0], [nose, hh], [L - tail, hh], [L, 0.0]]
            for (x, y, z, ang) in pl.instances:
                item["fins"].append({"x0": float(x), "r": float(rb), "ang": float(ang), "ly": float(y - rb * math.cos(ang)),
                                     "lz": float(z - rb * math.sin(ang)), "outline": outline})
                bk["fins"].append({"ang": float(ang), "r": float(rb), "span": float(hh), "thickness": c["width_m"],
                                   "ly": float(y - rb * math.cos(ang)), "lz": float(z - rb * math.sin(ang))})
        else:
            L = c.get("length_m", 0.0) if t not in model.PACKED_TYPES else c["packed_length_m"]
            if t in ("inner_tube", "tube_coupler"):
                r, ri = c["outer_radius_m"], max(c["outer_radius_m"] - c["thickness_m"], 0.0)
            elif t in ("centering_ring",):
                r, ri = c["outer_radius_m"], c["inner_radius_m"]
            elif t in ("bulkhead",):
                r, ri = c["outer_radius_m"], 0.0
            elif t == "engine_block":
                r, ri = c["outer_radius_m"], max(c["outer_radius_m"] - c["thickness_m"], 0.0)
            else:
                r = c.get("packed_radius_m") or (inner_radius(parent) * 0.9 if parent is not None else 0.0)
                ri = 0.0
            item["shapes"].append({"poly": _rect(x0, x0 + L, -r, r), "inst": inst})
            bk["circles"] = [[ly, lz, r, ri] for ly, lz in inst]
        if t not in FIN_TYPES and t != "add_on" and len({round(float(i[0]), 9) for i in pl.instances}) > 1:
            item["shapes"] = _along(item["shapes"], [float(i[0]) for i in pl.instances], x0)
        xs = [p[0] for sh in item["shapes"] for p in sh["poly"]] + [f["x0"] + p[0] for f in item["fins"] for p in f["outline"]]
        item["x0"], item["x1"] = (min(xs), max(xs)) if xs else (x0, x0)
        side.append(item)
        back.append(bk)
    if motors:
        for mid, m in motors.items():
            pl = places.get(mid)
            if pl is None:
                continue
            c = pl.comp
            oh = (c.get("motor_mount") or {}).get("overhang_m", 0.0)
            for (x, y, z, _) in pl.instances:
                aft = x + pl.length + oh
                r = m.get("diameter_m", 2 * c.get("outer_radius_m", 0.0)) / 2
                side.append({"id": f"motor:{mid}", "type": "motor", "name": "Motor", "kind": "motor", "hidden": False, "depth": DEPTH["motor"],
                             "mass_kg": m["launch_mass_kg"], "cg_x_m": aft - m["length_m"] + m["launch_cg_m"],
                             "shapes": [{"poly": _rect(aft - m["length_m"], aft, -r, r), "inst": [[float(y), float(z)]]}], "fins": [],
                             "x0": aft - m["length_m"], "x1": aft})
    side.sort(key=lambda it: it["depth"])
    fins_r = [math.hypot(f["ly"], f["lz"]) + f["r"] + max(p[1] for p in f["outline"]) for it in side for f in it["fins"] if f["outline"]]
    return {"length_m": length, "max_radius_m": rmax, "span_radius_m": max([rmax, reach, *fins_r]),
            "components": sum(1 for c, _ in model.walk(rocket) if c["type"] not in ("rocket", "stage")),
            "side": side, "back": back}
