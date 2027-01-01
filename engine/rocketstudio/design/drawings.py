"""STR-07, DES-13 (T24): build drawings at true size, made from the design (ADR-024 decision 7).

A drawing is {id, kind, title, notes, parts, pieces, entities, box}. Entities are those of rocketstudio.io.dxf_min, in metres with y up, each on a layer:

  CUT     cut along it            MARK    draw or engrave it            FOLD   fold or glue edge
  CENTER  centre lines            TEXT    labels

Kinds (rocketstudio.design.drawfiles writes them as SVG, DXF and 1:1 PDF pages):

  fin      the fin to cut, with its tab; grain and front marked
  nose     the outline of a nose cone or transition through its axis, with its shoulders: hold it against the part while sanding
  wrap     a strip to wrap round a body tube: a line for every fin, launch lug, rail button and add-on on it
  rings    centering rings and bulkheads, with one hole per motor tube of a cluster
  guide    a plate with a slot per fin that slides over the tube and holds the fins square while the glue sets
  shroud   the flat pattern of a conical transition or nose, rolled from a sheet
  side     the whole rocket from the side (DXF and SVG only)

The outline of a fin or ring is the same data its mesh and its mass use (rocketstudio.design.mesh)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from . import fins as finmod
from . import massprops as mp
from . import mesh, model

KINDS = ("fin", "nose", "wrap", "rings", "guide", "shroud", "side")
TITLES = {"fin": "Fin template", "nose": "Profile template", "wrap": "Fin marking wrap", "rings": "Ring", "guide": "Fin placement guide", "shroud": "Flat pattern", "side": "Side view"}
LAYERS = ("CUT", "MARK", "FOLD", "CENTER", "TEXT")
GLUE = 0.010                        # glue tab of a wrap and of a shroud
GUIDE_GAP = 0.0003                  # added to a guide's hole radius and to each side of a slot, so it slides
STEP = math.radians(1.0)            # chord of a drawn arc that is not a circle entity


class DrawingError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix = code, message, why, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": "id"}


def _arc(cx: float, cy: float, r: float, a0: float, a1: float) -> list[list[float]]:
    n = max(2, math.ceil(abs(a1 - a0) / STEP))
    return [[cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n)] for i in range(n + 1)]


def box_of(entities: list[tuple]) -> tuple[float, float, float, float]:
    """(x0, y0, x1, y1) of everything but text."""
    xs, ys = [], []
    for e in entities:
        if e[0] == "line":
            xs += [e[1], e[3]]
            ys += [e[2], e[4]]
        elif e[0] == "circle":
            xs += [e[1] - e[3], e[1] + e[3]]
            ys += [e[2] - e[3], e[2] + e[3]]
        elif e[0] == "polyline":
            xs += [p[0] for p in e[1]]
            ys += [p[1] for p in e[1]]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else (0.0, 0.0, 0.0, 0.0)


def _drawing(kind: str, did: str, title: str, parts: list[dict], pieces: int, ents: list[tuple], notes: list[str] | None = None) -> dict[str, Any]:
    return {"id": did, "kind": kind, "title": title, "parts": [{"id": c["id"], "name": c["name"]} for c in parts], "pieces": pieces, "notes": notes or [], "entities": ents, "box": box_of(ents)}


def _mm(x: float) -> str:
    return f"{x * 1000:.1f}".rstrip("0").rstrip(".") + " mm"


def _label(ents: list[tuple], x: float, y: float, text: str, h: float = 0.004) -> None:
    ents.append(("text", x, y, h, text, "TEXT"))


# ================================================================================ one kind each

def fin(c: dict, pieces: int) -> dict[str, Any]:
    pts = mesh.fin_outline(c)
    ents: list[tuple] = [("polyline", pts, True, "CUT")]
    pf = mp.fin_planform(c)
    root = pf.root_chord
    if (c.get("tab") or {}).get("height", 0) > 0 and c["tab"].get("length", 0) > 0:
        ents.append(("line", 0.0, 0.0, root, 0.0, "MARK"))                              # where the tube's surface meets the fin
    x0, y0 = root * 0.32, max(pf.span * 0.12, 0.004)
    a = min(root * 0.25, 0.04)                                                          # arrow to the front, which is also the best grain on small fins
    ents += [("line", x0, y0, x0 + a, y0, "MARK"), ("line", x0, y0, x0 + a * 0.2, y0 + a * 0.1, "MARK"), ("line", x0, y0, x0 + a * 0.2, y0 - a * 0.1, "MARK")]
    h = min(0.004, max(pf.span * 0.05, 0.0015))
    _label(ents, x0 + a * 1.1, y0 - h / 2, "front", h)
    notes = [f"Cut {pieces} from {_mm(c['thickness_m'])} {(c.get('material') or {}).get('name') or 'sheet'}"]
    if c["cross_section"] != "square":
        bevel = f"to a point over {1000 * finmod.bevel_of(c):.4g} mm"
        notes.append(f"Then sand the edges: {({'rounded': 'rounded', 'bevelled': bevel}).get(c['cross_section'], 'to an airfoil')}")
    return _drawing("fin", f"fin:{c['id']}", f"{c['name']}: fin template", [c], pieces, ents, notes)


def _profile_half(c: dict, n: int = 361) -> list[list[float]]:
    """[(x, r)] of the outside from front to rear, shoulders included."""
    prof, L = mp.profile(c), c["length_m"]
    x = L * (1 - np.cos(np.linspace(0, math.pi, n))) / 2
    r = np.asarray(prof.radius(x), float)
    pts = [[float(a), float(max(b, 0.0))] for a, b in zip(x, r)]
    fs, af = c.get("fore_shoulder") or {}, c.get("aft_shoulder") or {}
    if fs.get("length", 0) > 0 and fs.get("radius", 0) > 0:
        pts = [[-fs["length"], fs["radius"]], [0.0, fs["radius"]]] + pts
    if af.get("length", 0) > 0 and af.get("radius", 0) > 0:
        pts += [[L, af["radius"]], [L + af["length"], af["radius"]]]
    return pts


def nose(c: dict, pieces: int) -> dict[str, Any]:
    half = _profile_half(c)
    low = [[x, -r] for x, r in reversed(half) if r > 1e-9]
    ents: list[tuple] = [("polyline", [*half, *low], True, "CUT")]
    x0, x1 = half[0][0], half[-1][0]
    ents.append(("line", x0, 0.0, x1, 0.0, "CENTER"))
    L, R = c["length_m"], max(r for _, r in half)
    step = next((s for s in (0.01, 0.02, 0.05, 0.1, 0.2) if L / s <= 12), 0.5)
    prof = mp.profile(c)
    k = 0
    while k * step <= L + 1e-9:                                                         # stations with their diameters, to check with a caliper
        x = k * step
        r = float(prof.radius(min(x, L)))
        if r > 1e-6:
            ents.append(("line", x, -r, x, r, "MARK"))
            if r > 0.006:
                _label(ents, x + 0.001, 0.001, f"{2000 * r:.1f}", min(0.0025, step * 0.2))
        k += 1
    notes = ["The outline through the axis; the figures are diameters in mm at each line"]
    if c["type"] == "nose_cone":
        notes.append(f"Length {_mm(L)}, base diameter {_mm(2 * R)}")
    return _drawing("nose", f"nose:{c['id']}", f"{c['name']}: profile template", [c], pieces, ents, notes)


def _around(tube: dict, places: dict) -> list[dict]:
    """What stands on a tube: [{part, kind, x0, x1 (from the tube's front), angles}] in the order of the fins."""
    x_tube = places[tube["id"]].instances[0][0]
    out = []
    for c in tube["children"]:
        if c["type"] in ("trapezoid_fins", "elliptical_fins", "freeform_fins", "tube_fins"):
            n = c["fin_count"]
            ang = [c["angle_offset_rad"] + 2 * math.pi * i / n for i in range(n)]
        elif c["type"] in ("launch_lug", "rail_button", "add_on"):
            ang = [c["angle_offset_rad"]]
        else:
            continue
        x0 = places[c["id"]].instances[0][0] - x_tube
        n_x = c.get("instance_count", 1) if c["type"] in ("launch_lug", "rail_button", "add_on") else 1
        length = mp.length_of(c) if c["type"] != "rail_button" else c["outer_diameter_m"]
        out.append({"part": c, "x0": x0, "x1": x0 + length, "angles": ang, "more": [x0 + i * c.get("instance_separation_m", 0.0) for i in range(n_x)]})
    return out


def wrap(tube: dict, places: dict, pieces: int) -> dict[str, Any] | None:
    """Along x: the tube, front to the left. Along y: once round it, printed side out. Seen so, y runs against the angle of the back view."""
    on = _around(tube, places)
    fins = [o for o in on if o["part"]["type"] not in ("launch_lug", "rail_button", "add_on")]
    if not fins:
        return None
    C = 2 * math.pi * tube["outer_radius_m"]
    x0 = min(o["x0"] for o in fins) - 0.008
    x1 = max(o["x1"] for o in fins) + 0.008
    if x1 > tube["length_m"] and x1 - 0.008 <= tube["length_m"] + 1e-6:                 # its rear edge on the tube's end when the fins are close to it
        x1 = tube["length_m"]
    x0 = max(x0, 0.0) if fins and min(o["x0"] for o in fins) >= 0 else x0
    ents: list[tuple] = [("polyline", [[x0, 0.0], [x1, 0.0], [x1, C], [x1, C + GLUE], [x0, C + GLUE], [x0, C]], True, "CUT"), ("line", x0, C, x1, C, "FOLD")]
    _label(ents, x0 + 0.002, C + GLUE * 0.3, "glue", 0.003)
    seam = fins[0]["angles"][0] + math.pi / fins[0]["part"]["fin_count"]                # half a division from the first fin, so no line falls on the glue
    names: dict[float, list[str]] = {}                                                  # one label per line, whatever shares it
    for o in on:
        p = o["part"]
        is_fin = o in fins
        for i, a in enumerate(o["angles"]):
            y = (seam - a) % (2 * math.pi) * tube["outer_radius_m"]
            y = 0.0 if C - y < 1e-7 else y
            names.setdefault(round(y, 6), []).append(f"{p['name']} {i + 1}" if len(o["angles"]) > 1 else p["name"])
            ents.append(("line", x0, y, x1, y, "MARK" if is_fin else "CENTER"))
            half = min(0.004, C / 40) if is_fin else 0.003
            for x in (o["x0"], o["x1"]) if is_fin else o["more"]:
                if x0 - 1e-9 <= x <= x1 + 1e-9:
                    ents.append(("line", x, y - half, x, y + half, "MARK" if is_fin else "CENTER"))
    for y, ns in names.items():
        _label(ents, x0 + 0.011, y + 0.0012, ", ".join(ns), 0.003)
    left = tube["length_m"] - x1
    notes = [f"Wrap it round {tube['name']}: its right edge " + ("on the rear end of the tube" if abs(left) < 5e-5 else f"{_mm(abs(left))} {'in front of' if left > 0 else 'behind'} the rear end of the tube"),
             "The cut edge meets the glue line; short cross lines are the front and rear of each root"]
    return _drawing("wrap", f"wrap:{tube['id']}", f"{tube['name']}: fin marking wrap", [tube, *(o["part"] for o in on)], pieces, ents, notes)


def ring(c: dict, parent: dict | None, pieces: int) -> dict[str, Any]:
    """A centering ring or bulkhead as its mesh has it."""
    R = c["outer_radius_m"]
    holes = mesh.ring_holes(c, parent) if c["type"] == "centering_ring" else []
    ents: list[tuple] = [("circle", 0.0, 0.0, R, "CUT")]
    ents += [("circle", y, z, r, "CUT") for y, z, r in holes]                           # as the back view: from behind, y to the right, z up
    m = min(R * 0.15, 0.006)
    ents += [("line", -m, 0.0, m, 0.0, "CENTER"), ("line", 0.0, -m, 0.0, m, "CENTER")]
    notes = [f"Cut {pieces} from {_mm(c['length_m'])} {(c.get('material') or {}).get('name') or 'sheet'}", f"Outside {_mm(2 * R)}" + (f", hole{'s' if len(holes) > 1 else ''} {_mm(2 * holes[0][2])}" if holes else "")]
    return _drawing("rings", f"rings:{c['id']}", f"{c['name']}: {'ring' if holes else 'disc'}", [c], pieces, ents, notes)


def guide(tube: dict, c: dict, others: list[dict]) -> dict[str, Any]:
    """Two of them hold the fins. The slots are as long as the span, so the plates slide on over the fins."""
    R = tube["outer_radius_m"]
    span = mp.fin_planform(c).span
    reach = R + span + 0.002
    outer = reach + max(0.012, 0.1 * R)
    n, half = c["fin_count"], c["thickness_m"] / 2 + GUIDE_GAP
    rh = R + GUIDE_GAP
    if half * n >= math.pi * rh * 0.9:
        raise DrawingError("NO_ROOM", f"the fins of '{c['name']}' are too thick for a guide on this tube")
    d = math.asin(half / rh)
    pts: list[list[float]] = []
    for i in reversed(range(n)):                                                        # as the back view: from behind, angles anticlockwise from the right
        a = c["angle_offset_rad"] + 2 * math.pi * i / n
        u, v = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
        foot = rh * math.cos(d)
        pts += [[foot * u[0] + half * v[0], foot * u[1] + half * v[1]], [reach * u[0] + half * v[0], reach * u[1] + half * v[1]],
                [reach * u[0] - half * v[0], reach * u[1] - half * v[1]], [foot * u[0] - half * v[0], foot * u[1] - half * v[1]]]
        arc = _arc(0.0, 0.0, rh, a - d, a - 2 * math.pi / n + d)
        pts += arc[1:-1]
    ents: list[tuple] = [("circle", 0.0, 0.0, outer, "CUT"), ("polyline", pts, True, "CUT"), ("line", -outer * 0.98, 0.0, -rh, 0.0, "CENTER")]
    notes = [f"Cut 2 from stiff board: slide them over {tube['name']} and the fins, one near each end of the root", f"Slots {_mm(2 * half)} wide, hole {_mm(2 * rh)}: {_mm(2 * GUIDE_GAP)} loose"]
    if others:
        notes.append("Slide it on before " + ", ".join(o["name"] for o in others[:4]) + " are glued on, or cut it open there")
    return _drawing("guide", f"guide:{c['id']}", f"{c['name']}: placement guide", [tube, c], 2, ents, notes)


def shroud(c: dict, pieces: int) -> dict[str, Any] | None:
    """The sheet of a cone or conical transition: a sector of a ring, with a glue tab along one edge."""
    if c["shape"] != "conical" or c["length_m"] <= 0:
        return None
    r1, r2 = mp.fore_radius(c), mp.aft_radius(c)
    lo, hi, L = min(r1, r2), max(r1, r2), c["length_m"]
    if hi <= 0:
        return None
    if hi - lo < 1e-9:
        w = 2 * math.pi * hi
        ents: list[tuple] = [("polyline", [[0, 0], [w, 0], [w + GLUE, 0], [w + GLUE, L], [w, L], [0, L]], True, "CUT"), ("line", w, 0.0, w, L, "FOLD")]
    else:
        s = math.hypot(L, hi - lo)
        k = s / (hi - lo)                                                               # sheet radius per part radius
        ra, rb = lo * k, hi * k
        th = 2 * math.pi / k
        g = GLUE / rb
        a0 = math.pi / 2 - (th + g) / 2 if th + g < math.pi else 0.0
        out = _arc(0.0, 0.0, rb, a0, a0 + th)
        tab_out = _arc(0.0, 0.0, rb, a0 + th, a0 + th + g)[1:]
        inn = _arc(0.0, 0.0, ra, a0 + th + g, a0) if ra > 1e-6 else [[0.0, 0.0]]
        ents = [("polyline", [*out, *tab_out, *inn], True, "CUT"), ("line", ra * math.cos(a0 + th), ra * math.sin(a0 + th), rb * math.cos(a0 + th), rb * math.sin(a0 + th), "FOLD")]
    notes = [f"Roll it to diameters {_mm(2 * r1)} and {_mm(2 * r2)} over {_mm(L)}; the edge meets the glue line", "For thin sheet: the size is that of the outside"]
    return _drawing("shroud", f"shroud:{c['id']}", f"{c['name']}: flat pattern", [c], pieces, ents, notes)


def side(design: dict) -> dict[str, Any]:
    """The rocket from the side, as the 2-D view shows it unturned: the outside on CUT, what is inside on MARK."""
    from . import scene
    ents: list[tuple] = []
    for it in scene.build(design)["side"]:
        if it["hidden"]:
            continue
        for sh in it["shapes"]:
            layer = "CUT" if it["kind"] in ("body", "lug", "fin") and sh.get("role") != "shoulder" else "MARK"
            ents += [("polyline", [[float(x), float(y + ly)] for x, y in sh["poly"]], True, layer) for ly, _ in sh["inst"]]
        for f in it["fins"]:
            ca = math.cos(f["ang"])
            if abs(ca) > 1e-6:                                                          # a fin seen edge on is a line on the body
                ents.append(("polyline", [[float(f["x0"] + x), float(f["ly"] + (f["r"] + y) * ca)] for x, y in f["outline"]], True, "CUT"))
    if not ents:
        raise DrawingError("NOTHING", "the rocket has nothing to draw", "every part is hidden or has no size", "show a part")
    x0, _, x1, _ = box_of(ents)
    ents.append(("line", x0 - 0.02, 0.0, x1 + 0.02, 0.0, "CENTER"))
    return _drawing("side", "side", f"{design['rocket']['name']}: side view", [], 1, ents)


# ================================================================================ all of a design

def build(design: dict, kinds: tuple[str, ...] | None = None, ids: list[str] | None = None) -> list[dict[str, Any]]:
    """Every drawing of the design in building order: rings, fins, wraps, guides, noses, flat patterns, side view. `ids`: drawing ids to keep."""
    rocket = model.normalize_design({"rocket": design["rocket"]})["rocket"]
    mp.resolve_auto(rocket)
    places = mp.place(rocket)
    told_apart = model.labels(rocket)
    for c, p in model.walk(rocket):
        if p is not None:
            c["name"] = told_apart[c["id"]]
    want = set(kinds or KINDS)
    out: list[dict] = []

    def add(d: dict | None) -> None:
        if d is not None and d["kind"] in want and (ids is None or d["id"] in ids):
            out.append(d)
    every = [(c, p) for c, p in model.walk(rocket)]
    n = {i: max(len(p.instances), 1) for i, p in places.items()}
    for c, p in every:
        if c["type"] in ("centering_ring", "bulkhead") and c["outer_radius_m"] > 0:
            add(ring(c, p, n[c["id"]]))
    for c, _ in every:
        if c["type"] in ("trapezoid_fins", "elliptical_fins", "freeform_fins") and mp.fin_planform(c).area > 0:
            add(fin(c, n[c["id"]]))
    for c, _ in every:
        if c["type"] == "body_tube" and c["outer_radius_m"] > 0:
            add(wrap(c, places, n[c["id"]]))
    for c, p in every:
        if c["type"] in ("trapezoid_fins", "elliptical_fins", "freeform_fins") and p is not None and p["type"] == "body_tube" and mp.fin_planform(c).area > 0:
            try:
                add(guide(p, c, [k for k in p["children"] if k["type"] in ("launch_lug", "rail_button", "add_on")]))
            except DrawingError:
                pass
    cones = [c for c, _ in every if c["type"] in ("nose_cone", "transition") and c["length_m"] > 0 and max(mp.fore_radius(c), mp.aft_radius(c)) > 0]
    for make in (nose, shroud):
        for c in cones:
            add(make(c, n[c["id"]]))
    if "side" in want and (ids is None or "side" in ids) and any(c["type"] in model.BODY_TYPES and not c["hidden"] for c, _ in every):
        add(side({**design, "rocket": rocket}))
    return out


def summary(d: dict) -> dict[str, Any]:
    x0, y0, x1, y1 = d["box"]
    return {k: d[k] for k in ("id", "kind", "title", "pieces", "notes", "parts")} | {"width_m": x1 - x0, "height_m": y1 - y0}
