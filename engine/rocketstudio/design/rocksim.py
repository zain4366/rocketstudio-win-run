"""DES-13 (T24): RockSim design files (.rkt), read and written with our own code (ADR-024).

The format is XML: <RockSimDocument><DesignInformation><RocketDesign> with the parts of up to three stages, the top stage in <Stage3Parts>,
the next in <Stage2Parts>, <Stage1Parts>. No public description exists; the entries below are the ones the program's own files carry.

Units and codes
  lengths mm, diameters instead of radii; masses g; angles rad; a coefficient has no unit
  Density by DensityType: 0 bulk kg/m3, 1 surface g/cm2 (x 10 = kg/m2), 2 line kg/m
  LocationMode: 0 Xb behind the parent's front, 1 Xb behind the nose tip, 2 Xb ahead of the parent's rear (rear end to rear end)
  FinishCode 0 polished, 1 gloss, 2 matt, 3 unfinished; ConstructionType 0 solid, 1 hollow
  nose and transition ShapeCode 0 conical, 1 tangent ogive, 2 parabolic (its curve is the ellipse's), 3 elliptical, 4 Sears-Haack, 5 power series,
  6 parabolic series, 7 Haack series, the last three with ShapeParameter; fin ShapeCode 0 trapezoid, 1 ellipse, 2 free form (PointList)
  TipShapeCode 0 square, 1 rounded, 2 airfoil; Ring UsageCode 0 centering ring, 1 bulkhead, 2 engine block, 3 sleeve, 4 coupler
  UseKnownCG 1: KnownMass and KnownCG (from the part's front) replace the calculated ones; for a fin set KnownMass is the whole set's

What our writer does where the format has no place is in RULES; the page lists it before the file is saved. A part whose mass or CG the
file's geometry would not give (fillets, a separate shoulder wall, a weighed part) gets the known values, so mass and CG stay right."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from typing import Any
from xml.sax.saxutils import escape

from . import fins as finmod
from . import interchange as X
from . import massprops as mp
from . import mesh, model
from .interchange import ExchangeError, flag, fmt_num, number, text

FMT = "RockSim"
MM, GRAM = 1000.0, 1000.0
SHAPES_OUT = {"conical": 0, "ogive": 1, "ellipsoid": 3, "power": 5, "parabolic": 6, "haack": 7}
FAMILIES = (("conical", (0.0, 0.0)), ("ogive", (1.0, 1.0)), ("ellipsoid", (0.0, 0.0)), ("power", (0.05, 1.0)), ("parabolic", (0.0, 1.0)), ("haack", (0.0, 1 / 3)))
FINISH_OUT = {"mirror": 0, "finishpolished": 0, "polished": 0, "optimum": 1, "smooth": 1, "normal": 2, "unfinished": 3, "roughunfinished": 3, "rough": 3}
FINISH_IN = {0: "polished", 1: "smooth", 2: "normal", 3: "unfinished"}
SECTION = ("square", "rounded", "airfoil")
STAGES = ("Stage3Parts", "Stage2Parts", "Stage1Parts")
PART_TAGS = ("NoseCone", "Transition", "BodyTube", "FinSet", "CustomFinSet", "Ring", "LaunchLug", "MassObject", "Parachute", "Streamer", "TubeFinSet",
             "ExternalPod", "SubAssembly")
FINS = ("trapezoid_fins", "elliptical_fins", "freeform_fins")
SET_TYPES = (*FINS, "tube_fins")                       # one element holds the whole set


# ============================================================================= reading

class _Ctx:
    def __init__(self):
        self.warnings: list[str] = []
        self.parts = 0
        self.counts = {"geometry": 0, "materials": 0, "overrides": 0, "motor_configs": 0, "recovery": 0}

    def warn(self, msg: str) -> None:
        if msg not in self.warnings and len(self.warnings) < 300:
            self.warnings.append(msg)


def _len(el, tag: str, default: float = 0.0, hi: float = 1e5) -> float:
    return number(el, tag, default, 0.0, hi) / MM


def _material(el, tag: str = "Material", kind: str | None = None) -> dict:
    k = int(number(el, "DensityType", 0.0, 0, 9))
    typ = kind or {0: "bulk", 1: "surface", 2: "line"}.get(k, "bulk")
    d = number(el, "Density", 0.0, 0.0, 1e6)
    return {"name": text(el, tag), "type": typ, "density": d * 10.0 if typ == "surface" else d, "source": "imported from .rkt"}


def _shape(el, c: dict, ctx: _Ctx) -> None:
    code = int(number(el, "ShapeCode", 0, 0, 99))
    k = number(el, "ShapeParameter", 0.0, -100, 100)
    fam = {0: ("conical", 0.0), 1: ("ogive", 1.0), 2: ("ellipsoid", 0.0), 3: ("ellipsoid", 0.0), 4: ("haack", 1 / 3), 5: ("power", k), 6: ("parabolic", k), 7: ("haack", k)}
    if code not in fam:
        ctx.warn(f"'{c['name']}': shape code {code} is not known; read as a cone")
    shape, p = fam.get(code, ("conical", 0.0))
    from .shapes import PARAM_RANGE
    lo, hi = PARAM_RANGE[shape]
    if not lo - 1e-9 <= p <= hi + 1e-9:
        ctx.warn(f"'{c['name']}': shape parameter {p:g} is outside {lo:g} to {hi:g}; the nearest limit is used")
    c["shape"], c["shape_param"], c["clipped"] = shape, min(max(p, lo), hi), True


def _wall(el, c: dict) -> None:
    c["filled"] = int(number(el, "ConstructionType", 1, 0, 9)) == 0
    c["thickness_m"] = _len(el, "WallThickness")


def _shoulder(el, dia: str, length: str, c: dict) -> dict:
    r, L = _len(el, dia) / 2, _len(el, length)
    if L <= 0 or r <= 0:
        return {"radius": r if L > 0 else 0.0, "length": L if r > 0 else 0.0, "thickness": 0.0, "capped": False}
    return {"radius": r, "length": L, "thickness": r if c["filled"] else min(c["thickness_m"], r), "capped": False}


def _place(el, c: dict, top_only: bool = False) -> None:
    xb, m = number(el, "Xb", 0.0) / MM, int(number(el, "LocationMode", 0, 0, 9))
    c["position"] = {"method": "absolute", "offset": xb} if m == 1 else ({"method": "bottom", "offset": -xb} if m == 2 else {"method": "top", "offset": xb})


def _lateral(el, c: dict) -> None:
    c["radial_position_m"] = _len(el, "RadialLoc")
    c["radial_direction_rad"] = number(el, "RadialAngle", 0.0, -1e4, 1e4)


def _known(el, c: dict, per: int = 1) -> bool:
    if not flag(el, "UseKnownCG"):
        return False
    c["overrides"] = {"mass_kg": number(el, "KnownMass", 0.0, 0.0, 1e9) / GRAM / per, "cg_m": number(el, "KnownCG", 0.0) / MM}
    return True


def _pack(el, c: dict, parent: dict, cg_m: float | None) -> None:
    """RockSim gives a parachute, a streamer or a cord no packed size. One whose CG is given is drawn that long round it; else it is a point."""
    c["packed_length_m"] = max(2.0 * cg_m, 0.0) if cg_m is not None else 0.0
    c["packed_radius_m"] = round(mp.inner_radius({**model.FIELDS.get(parent["type"], {}), **parent}) * 0.9, 9) if parent["type"] in ("body_tube", "inner_tube", "tube_coupler") else 0.0


def _part(el: ET.Element, parent: dict, ctx: _Ctx, first: bool) -> list[dict]:
    """The component(s) of one element, with what is attached to it."""
    ctx.parts += 1
    if ctx.parts > X.MAX_PARTS:
        raise ExchangeError("TOO_MANY", f"more than {X.MAX_PARTS} parts")
    tag = el.tag
    c: dict[str, Any] = {"id": model.new_id(), "name": text(el, "Name") or tag, "children": []}
    fin = FINISH_IN.get(int(number(el, "FinishCode", 2, 0, 99)))
    no, mfg = text(el, "PartNo", limit=80), text(el, "PartMfg", limit=80)
    if tag == "SubAssembly":
        ctx.warn(f"'{c['name']}': a subassembly is read as the parts in it")
        return [k for ch in _attached(el) for k in _part(ch, parent, ctx, False)]
    if no or mfg:
        c["preset"] = {"manufacturer": mfg, "part_no": no, "type": ""}
    per = 1
    if tag in ("NoseCone", "Transition"):
        c["type"] = "nose_cone" if tag == "NoseCone" else "transition"
        c["length_m"] = _len(el, "Len")
        _shape(el, c, ctx)
        _wall(el, c)
        if tag == "NoseCone":
            c["aft_radius_m"] = _len(el, "BaseDia") / 2
            c["aft_shoulder"] = _shoulder(el, "ShoulderOD", "ShoulderLen", c)
        else:
            c["fore_radius_m"], c["aft_radius_m"] = _len(el, "FrontDia") / 2, _len(el, "RearDia") / 2
            c["fore_shoulder"] = _shoulder(el, "FrontShoulderDia", "FrontShoulderLen", c)
            c["aft_shoulder"] = _shoulder(el, "RearShoulderDia", "RearShoulderLen", c)
    elif tag == "BodyTube":
        inside = flag(el, "IsInsideTube") or parent["type"] not in ("stage", "pod_set", "booster")
        ro = _len(el, "OD") / 2
        c.update(type="inner_tube" if inside else "body_tube", length_m=_len(el, "Len"), outer_radius_m=ro, thickness_m=max(ro - _len(el, "ID") / 2, 0.0))
        if not inside and c["thickness_m"] >= ro > 0:
            c["filled"] = True
        if flag(el, "IsMotorMount"):
            c["motor_mount"] = {"overhang_m": max(number(el, "EngineOverhang", 0.0) / MM, 0.0)}
        if inside:
            _place(el, c)
            _lateral(el, c)
    elif tag in ("FinSet", "CustomFinSet"):
        code = 2 if tag == "CustomFinSet" else int(number(el, "ShapeCode", 0, 0, 99))
        per = n = _count(el, "FinCount", 3)
        c.update(type=FINS[code] if code in (0, 1, 2) else FINS[0], fin_count=n, thickness_m=_len(el, "Thickness"),
                 cross_section=SECTION[min(int(number(el, "TipShapeCode", 0, 0, 99)), 2)], cant_rad=number(el, "CantAngle", 0.0, -7, 7),
                 angle_offset_rad=number(el, "RadialAngle", 0.0, -1e4, 1e4), instance_count=1)
        root = _len(el, "RootChord")
        if c["type"] == "freeform_fins":
            c["points"] = _points(el, c["name"], ctx)
            root = finmod.polygon(c["points"]).root_chord
        else:
            c.update(root_chord_m=root, span_m=_len(el, "SemiSpan"))
            if c["type"] == "trapezoid_fins":
                c.update(tip_chord_m=_len(el, "TipChord"), sweep_m=number(el, "SweepDistance", 0.0) / MM)
        tl, td = _len(el, "TabLength"), _len(el, "TabDepth")
        if tl > 0 and td > 0:
            c["tab"] = {"height": td, "length": tl, "position": {"method": "top", "offset": number(el, "TabOffset", 0.0) / MM}}
        _place(el, c)
    elif tag == "TubeFinSet":
        ro = _len(el, "OD") / 2
        per = n = _count(el, "TubeCount", 6)
        c.update(type="tube_fins", fin_count=n, length_m=_len(el, "Len"), outer_radius_m=ro, thickness_m=max(ro - _len(el, "ID") / 2, 0.0),
                 angle_offset_rad=number(el, "RadialAngle", 0.0, -1e4, 1e4), instance_count=1)
        _place(el, c)
    elif tag == "Ring":
        code = int(number(el, "UsageCode", 0, 0, 99))
        ro, ri = _len(el, "OD") / 2, _len(el, "ID") / 2
        c.update(length_m=_len(el, "Len"), outer_radius_m=ro)
        if code == 1:
            c["type"] = "bulkhead"
            if ri > 0:
                ctx.warn(f"'{c['name']}': a bulkhead with a hole is read without it")
        elif code == 2:
            c.update(type="engine_block", thickness_m=max(ro - ri, 0.0))
        elif code == 4:
            c.update(type="tube_coupler", thickness_m=max(ro - ri, 0.0))
        else:
            if code == 3:
                ctx.warn(f"'{c['name']}': a sleeve is read as a centering ring")
            c.update(type="centering_ring", inner_radius_m=min(ri, ro))
        for k in ("outer_radius_auto", "inner_radius_auto"):
            if k in model.FIELDS[c["type"]]:
                c[k] = False
        _place(el, c)
        _lateral(el, c)
    elif tag == "LaunchLug":
        ro = _len(el, "OD") / 2
        c.update(type="launch_lug", length_m=_len(el, "Len"), outer_radius_m=ro, thickness_m=max(ro - _len(el, "ID") / 2, 0.0),
                 angle_offset_rad=number(el, "RadialAngle", 0.0, -1e4, 1e4))
        _place(el, c)
    elif tag == "MassObject":
        L, m = _len(el, "Len"), number(el, "KnownMass", 0.0, 0.0, 1e9) / GRAM
        cg = number(el, "KnownCG", 0.0) / MM
        _place(el, c)
        _lateral(el, c)
        if int(number(el, "TypeCode", 0, 0, 99)) == 1:
            c.update(type="shock_cord", cord_length_m=L, material=_material(el, kind="line"))
            _pack(el, c, parent, cg if flag(el, "UseKnownCG") else None)
            if m > 0 and abs(m - L * c["material"]["density"]) > 1e-12 + 1e-9 * m:
                c["overrides"] = {"mass_kg": m}
        else:
            c.update(type="mass_component", mass_kg=m, packed_length_m=L, packed_radius_m=0.0)
            if flag(el, "UseKnownCG") and abs(cg - L / 2) > 1e-9:
                c["overrides"] = {"cg_m": cg}
    elif tag in ("Parachute", "Streamer"):
        _place(el, c)
        _lateral(el, c)
        cd = number(el, "DragCoefficient", 0.0, 0.0, 100.0)
        if tag == "Parachute":
            c.update(type="parachute", diameter_m=_len(el, "Dia", 0.0, 1e6), line_count=_count(el, "ShroudLineCount", 0, 0), line_length_m=_len(el, "ShroudLineLen", 0.0, 1e6),
                     line_material={"name": text(el, "ShroudLineMaterial"), "type": "line", "density": number(el, "ShroudLineMassPerMM", 0.0, 0.0, 1e3) , "source": "imported from .rkt"})
            if number(el, "SpillHoleDia", 0.0) > 0:
                ctx.warn(f"'{c['name']}': the spill hole is not kept")
            if number(el, "ChuteCount", 1.0) > 1:
                ctx.warn(f"'{c['name']}': {number(el, 'ChuteCount'):g} parachutes in one entry are read as one")
        else:
            c.update(type="streamer", strip_length_m=_len(el, "Len", 0.0, 1e6), strip_width_m=_len(el, "Width"))
        if cd > 0:
            c.update(cd=cd, cd_auto=False)
        c["material"] = _material(el, kind="surface")
        _pack(el, c, parent, number(el, "KnownCG", 0.0) / MM if flag(el, "UseKnownCG") else None)
        ctx.counts["recovery"] += 1
    elif tag == "ExternalPod":
        c.update(type="booster" if flag(el, "Detachable") else "pod_set", instance_count=1, angle_offset_rad=number(el, "RadialAngle", 0.0, -1e4, 1e4),
                 radius_offset={"method": "absolute", "value_m": number(el, "RadialLoc", 0.0) / MM})
        _place(el, c)
    else:                                                          # an element that is no part we know
        ctx.warn(f"<{tag[:40]}> '{c['name']}' is not a part this reader knows; it was left out")
        return []
    if "finish" in model.FIELDS[c["type"]] and fin:
        c["finish"] = fin
    if "material" in model.FIELDS[c["type"]] and "material" not in c:
        c["material"] = _material(el)
    if c.get("material", {}).get("density"):
        ctx.counts["materials"] += 1
    ctx.counts["geometry"] += c["type"] in model.BODY_TYPES
    if tag not in ("MassObject", "ExternalPod") and _known(el, c, per):
        if c["type"] in ("parachute", "streamer"):                 # the CG only says how long the pack is drawn
            c["overrides"]["cg_m"] = None
        ctx.counts["overrides"] += 1
    kids = []
    for i, ch in enumerate(_attached(el)):
        kids += _part(ch, c, ctx, i == 0)
    c["children"] = _fitting(kids, c, ctx)
    return [c]


def _fitting(kids: list[dict], c: dict, ctx: _Ctx) -> list[dict]:
    out = []
    for k in kids:
        if c["type"] in model.PARENTS.get(k["type"], ()):
            out.append(k)
        else:
            ctx.warn(f"'{k['name']}' cannot sit in '{c['name']}'; it was left out")
    return out


def _attached(el: ET.Element) -> list[ET.Element]:
    a = el.find("AttachedParts")
    return list(a) if a is not None else []


def _count(el, tag: str, default: int, lo: int = 1) -> int:
    n = int(round(number(el, tag, default, 0, 1e6)))
    return min(max(n, lo), 64)


def _points(el, name: str, ctx: _Ctx) -> list[list[float]]:
    raw = [p for p in (el.findtext("PointList") or "").split("|") if p.strip()]
    if not 3 <= len(raw) <= 2000:
        raise ExchangeError("BAD_OUTLINE", f"the fin outline of '{name}' has {len(raw)} points", "an outline needs 3 to 2000", "draw the fin again")
    pts = []
    for p in raw:
        try:
            a, b = (float(v) / MM for v in p.split(","))
        except ValueError:
            raise ExchangeError("BAD_NUMBER", f"the fin outline of '{name}' holds {p.strip()[:30]!r}", "each point is x,y") from None
        if not (math.isfinite(a) and math.isfinite(b)) or max(abs(a), abs(b)) > 100:
            raise ExchangeError("OUT_OF_RANGE", f"a point of the fin outline of '{name}' is out of range")
        pts.append([a, b])
    if pts[0] == pts[-1]:
        pts.pop()
    if pts[0][0] > pts[-1][0]:                                     # the program lists them from the rear of the root forward
        pts.reverse()
    x0 = pts[0][0]
    return [[a - x0, b] for a, b in pts]


def read(data: bytes, filename: str = "") -> dict:
    """DES-13: a .rkt file as a design {schema, rocket, configurations, source, warnings, counts}; only ExchangeError is raised."""
    import hashlib
    root = X.read_xml(data, "RockSimDocument", FMT)
    try:
        return _read(root, filename, hashlib.sha256(bytes(data)).hexdigest())
    except model.DesignError as exc:
        raise ExchangeError("BAD_VALUE", f"the rocket does not fit the model: {exc.message}", fix="correct it in the program that wrote the file") from None
    except (KeyError, IndexError, TypeError, OverflowError, ZeroDivisionError, RecursionError) as exc:
        raise ExchangeError("BAD_FILE", "the file is damaged", type(exc).__name__, "save it again in the program that wrote it") from None


def _read(root: ET.Element, filename: str, sha: str) -> dict:
    rd = root.find("DesignInformation/RocketDesign")
    if rd is None:
        raise ExchangeError("NO_ROCKET", "the file holds no rocket design", "there is no <RocketDesign> in it", "choose a design file, not an engine file")
    ctx = _Ctx()
    stages = []
    n = _count(rd, "StageCount", 1)
    for i, tag in enumerate(STAGES):
        holder = rd.find(tag)
        els = list(holder) if holder is not None else []
        if not els and (i >= n or i > 0):
            continue
        st: dict[str, Any] = {"id": model.new_id(), "type": "stage", "name": "Sustainer" if i == 0 else f"Booster {i}", "children": []}
        kids = []
        for k, el in enumerate(els):
            kids += _part(el, st, ctx, k == 0)
        st["children"] = _fitting(kids, st, ctx)
        stages.append(st)
    if not any(c["type"] in model.BODY_TYPES for s in stages for c in s["children"]):
        raise ExchangeError("NO_PARTS", "the design has no body parts", "a rocket needs a nose cone or a tube", "choose a file with a rocket in it")
    rocket = model.normalize({"id": model.new_id(), "type": "rocket", "name": text(rd, "Name") or "Rocket", "children": stages})
    _known_stages(rd, rocket, ctx)
    if root.find("SimulationResultsList") is not None and len(root.find("SimulationResultsList")):
        ctx.warn("The motors and simulations of the file are not read: choose the motors here")
    _check_mass(rd, rocket, ctx)
    return {"schema": model.SCHEMA, "rocket": rocket, "configurations": [], "source": {"kind": "rkt", "file": filename[:200], "sha256": sha},
            "warnings": ctx.warnings, "counts": ctx.counts, "unresolved_motors": []}


def _known_stages(rd: ET.Element, rocket: dict, ctx: _Ctx) -> None:
    """RockSim can hold a weighed mass and CG per stage (UseKnownMass); the CGs are of the stage with those above it, from the nose tip."""
    if not flag(rd, "UseKnownMass"):
        return
    m_above, mx_above, x0 = 0.0, 0.0, 0.0
    for st, tm, tc in zip(rocket["children"], ("Stage3Mass", "Stage2Mass", "Stage1Mass"), ("Stage3CG", "Stage32CGAlone", "Stage321CGAlone")):
        m = number(rd, tm, 0.0, 0.0, 1e9) / GRAM
        stack = {"Stage3CG": "Stage3CG", "Stage32CGAlone": "Stage32CG", "Stage321CGAlone": "Stage321CG"}[tc]
        cg = number(rd, stack, 0.0) / MM
        if m > 0:
            x = ((m_above + m) * cg - mx_above) / m if cg > 0 else None
            st["overrides"].update(mass_kg=m, mass_subtree=True)
            if x is not None:
                st["overrides"].update(cg_m=x - x0, cg_subtree=True)
            m_above, mx_above = m_above + m, mx_above + m * (x if x is not None else x0)
            ctx.counts["overrides"] += 1
        x0 += mp.assembly_length(st)


def _check_mass(rd: ET.Element, rocket: dict, ctx: _Ctx) -> None:
    """The program stores the mass it calculated: say so when ours is more than 2 % away."""
    want = sum(number(rd, t, 0.0, 0.0, 1e9) for t in ("Stage3Mass", "Stage2Mass", "Stage1Mass")) / GRAM
    if want <= 0:
        return
    got = mp.structure({"rocket": model.clone(rocket)})["body"].m
    if got > 0 and abs(got / want - 1) > 0.02:
        ctx.warn(f"The file gives {want * 1000:.0f} g without motors, this design weighs {got * 1000:.0f} g: check the materials and the weighed parts")


# ============================================================================= writing

RULES: dict[str, str] = {
    "comment": "Notes have no place in the file",
    "hidden": "Hidden parts are written like the others",
    "locked": "Locks are not written",
    "appearance": "Colours, surface patterns and decals are not written",
    "separation": "When a stage or booster drops off is a simulation setting in RockSim: set it there",
    "deploy": "When a parachute or streamer opens is a simulation setting in RockSim: set it there",
    "deploy_by_config": "When a parachute or streamer opens is a simulation setting in RockSim: set it there",
    "packed_radius_m": "Packed sizes across are not written",
    "packed_length_m": "Packed lengths are not written; the CG is",
    "cluster": "A cluster is written as separate tubes",
    "cluster_scale": "A cluster is written as separate tubes",
    "cluster_rotation_rad": "A cluster is written as separate tubes",
    "cluster_points": "A cluster is written as separate tubes",
    "instance_count": "Repeated parts are written one by one",
    "instance_separation_m": "Repeated parts are written one by one",
    "cross_section": "Bevelled fin edges are written as RockSim's airfoil: its nearest section; the fin keeps its mass",
    "bevel_length_m": "Bevelled fin edges are written as RockSim's airfoil: its nearest section; the fin keeps its mass",
    "airfoil": "An imported fin airfoil is written as RockSim's own airfoil; the fin keeps its mass",
    "fillet_radius_m": "Fin fillets are not written; their mass is in the fin's",
    "fillet_material": "Fin fillets are not written; their mass is in the fin's",
    "finish": "The surface finish becomes the nearest of RockSim's four",
    "designer": "Designer, revision and reference length are not written",
    "revision": "Designer, revision and reference length are not written",
    "reference": "Designer, revision and reference length are not written",
    "kind": "The kind of a mass (altimeter, battery, ...) is not written",
    "motor_mount": "Ignition and motors are simulation settings in RockSim: choose the motors there",
    "position": "A position from the middle, or of a repeated part, is written from the front",
    "radius_offset": "A pod's distance is written from axis to axis",
    "preset": "Of a parts-list preset the maker and part number are written",
}


def _rules(c: dict, f: str, b: dict | None) -> str | None:
    t = c["type"]
    if t == "rail_button" and f not in ("comment", "appearance", "hidden", "locked", "finish"):
        return "A rail button is written as a launch lug of its size with its mass"
    if t == "add_on" and f not in ("comment", "appearance", "hidden", "locked"):
        return "An add-on is written as a mass at its place; its drag is not in the file"
    if f == "type":
        return "A turned nose cone, or one that is not at the front, is written as a transition"
    if t == "nose_cone" and b is not None and b["type"] == "transition":
        return "A turned nose cone, or one that is not at the front, is written as a transition"
    if f == "overrides":
        o, p = c["overrides"], (b or {}).get("overrides") or {}
        if o["cd"] is not None:
            return "A drag coefficient set by hand is not written"
        if o["mass_subtree"] or o["cg_subtree"]:
            return "A mass or CG given for a part with everything in it is spread over the parts in it"
        if o["mass_kg"] is None and p.get("mass_kg") is not None or o["cg_m"] is None and p.get("cg_m") is not None:
            return "Parts the file cannot weigh by itself carry their mass and CG as known values"
        return "A mass or CG set by hand is written with the other of the two"
    if f in ("aft_shoulder", "fore_shoulder"):
        return "A shoulder's own wall and its cap are not written; the part keeps its mass"
    if f == "name" and t in ("stage", "rocket"):
        return "Stage names are not written"
    if f in ("shape", "shape_param", "clipped"):
        return None
    if f == "tab":
        return "A fin tab's place is written from the front of the root"
    if f == "material" and t in ("add_on", "mass_component"):
        return None
    if f in ("cd", "cd_auto"):
        return "The automatic drag coefficient is written as RockSim's automatic value" if c.get("cd_auto") else None
    if f in ("radial_position_m", "radial_direction_rad") and t == "inner_tube":
        return "A cluster is written as separate tubes"
    if f == "angle_offset_rad" and t in ("pod_set", "booster"):
        return "Repeated parts are written one by one"
    return RULES.get(f)


class _Writer:
    """Turns the parts into elements, one per instance, and remembers which part each came from."""

    def __init__(self, rocket: dict, places: dict, masses: dict, loose: dict):
        self.rocket, self.places, self.masses, self.loose = rocket, places, masses, loose
        self.origin: list[str | None] = []                 # in the order the reader meets them
        self.elements: list[tuple[dict, str | None, X.PartMass | None]] = []
        self.notes: list[tuple[str, dict, tuple[str, ...]]] = []

    # ---- one element: {"tag", "fields": [(tag, text)], "kids": [...]}
    def base(self, c: dict, m: X.PartMass | None, xb: float, mode: int, count: int = 1, rad: tuple[float, float] = (0.0, 0.0)) -> list:
        mat = c.get("material") or {}
        kind = {"bulk": 0, "surface": 1, "line": 2}.get(mat.get("type") or "bulk", 0)
        dens = float(mat.get("density") or 0.0) / (10.0 if kind == 1 else 1.0)
        pre = c.get("preset") or {}
        g, cg = ((m.mass_kg * count * GRAM, m.cg_m * MM) if m else (0.0, 0.0))
        out = [("KnownMass", fmt_num(g)), ("Density", fmt_num(dens)), ("Material", mat.get("name") or ""), ("Name", c["name"]), ("KnownCG", fmt_num(cg)),
               ("UseKnownCG", "0"), ("Xb", fmt_num(xb * MM)), ("CalcMass", fmt_num(g)), ("CalcCG", fmt_num(cg)), ("DensityType", str(kind)),
               ("RadialLoc", fmt_num(rad[0] * MM)), ("RadialAngle", fmt_num(rad[1])), ("LocationMode", str(mode)),
               ("FinishCode", str(FINISH_OUT.get(str(c.get("finish", "normal")).lower(), 2)))]
        if isinstance(pre, dict) and (pre.get("part_no") or pre.get("manufacturer")):
            out += [("PartMfg", str(pre.get("manufacturer") or "")), ("PartNo", str(pre.get("part_no") or ""))]
        return out

    def take(self, tag: str, fields: list, cid: str | None, m: X.PartMass | None) -> dict:
        el = {"tag": tag, "fields": fields, "kids": []}
        self.elements.append((el, cid, m))
        self.origin.append(cid)
        return el

    def shape(self, c: dict) -> list:
        prof = mp.profile(c)
        name, k = c["shape"], c["shape_param"]
        exact = (name != "ogive" or k >= 1 - 1e-9) and (c["type"] == "nose_cone" or c.get("clipped", True) or name == "conical" or min(prof.r_fore, prof.r_aft) <= 0)
        if exact and name == "power" and k < 0.01:
            exact = False
        if not exact:
            name, k, miss = X.fit_shape(prof, FAMILIES)
            what = "A secant ogive" if c["shape"] == "ogive" and c["shape_param"] < 1 else "A shape that is not cut from a full nose cone"
            fam = {"parabolic": "parabolic series", "power": "power series", "haack": "Haack series", "conical": "cone", "ogive": "tangent ogive", "ellipsoid": "ellipse"}[name]
            self.notes.append((f"{what} is written as the nearest shape RockSim has ({fam}); '{c['name']}' is within {miss * 1000:.2f} mm", c, ("shape", "shape_param", "clipped")))
        return [("ShapeCode", str(SHAPES_OUT[name])), ("ShapeParameter", fmt_num(k if name in ("power", "parabolic", "haack") else 0.0))]

    def wall(self, c: dict) -> list:
        return [("WallThickness", fmt_num(c["thickness_m"] * MM)), ("ConstructionType", "0" if c["filled"] else "1")]

    def body(self, c: dict, i: int, first: bool) -> dict:
        t, m = c["type"], self.masses.get(c["id"])
        b = self.base(c, m, 0.0, 0)
        if t == "body_tube":
            ro, ri = c["outer_radius_m"], 0.0 if c["filled"] else max(c["outer_radius_m"] - c["thickness_m"], 0.0)
            return self.take("BodyTube", b + self.tube(c, ro, ri, False), c["id"], m)
        if t == "nose_cone" and not c["flipped"] and first:
            sh = c["aft_shoulder"]
            return self.take("NoseCone", b + [("Len", fmt_num(c["length_m"] * MM)), ("BaseDia", fmt_num(c["aft_radius_m"] * 2 * MM)),
                                              ("ShoulderLen", fmt_num(sh["length"] * MM)), ("ShoulderOD", fmt_num(sh["radius"] * 2 * MM))]
                             + self.wall(c) + self.shape(c), c["id"], m)
        if t == "nose_cone":
            fs, rs = (c["aft_shoulder"], model.SHOULDER) if c["flipped"] else (model.SHOULDER, c["aft_shoulder"])
        else:
            fs, rs = c["fore_shoulder"], c["aft_shoulder"]
        return self.take("Transition", b + [("Len", fmt_num(c["length_m"] * MM)), ("FrontDia", fmt_num(mp.fore_radius(c) * 2 * MM)), ("RearDia", fmt_num(mp.aft_radius(c) * 2 * MM)),
                                            ("FrontShoulderLen", fmt_num(fs["length"] * MM)), ("RearShoulderLen", fmt_num(rs["length"] * MM)),
                                            ("FrontShoulderDia", fmt_num(fs["radius"] * 2 * MM)), ("RearShoulderDia", fmt_num(rs["radius"] * 2 * MM))]
                         + self.wall(c) + self.shape(c), c["id"], m)

    def tube(self, c: dict, ro: float, ri: float, inside: bool) -> list:
        mm = c.get("motor_mount")
        return [("OD", fmt_num(ro * 2 * MM)), ("ID", fmt_num(ri * 2 * MM)), ("Len", fmt_num(c["length_m"] * MM)), ("IsMotorMount", "1" if mm is not None else "0"),
                ("MotorDia", fmt_num(ri * 2 * MM if mm is not None else 0.0)), ("EngineOverhang", fmt_num((mm or {}).get("overhang_m", 0.0) * MM)),
                ("IsInsideTube", "1" if inside else "0")]

    def children(self, c: dict, el: dict, ip: int) -> None:
        """Everything attached to instance `ip` of part `c`."""
        for ch in c["children"]:
            pl, pp = self.places[ch["id"]], self.places[c["id"]]
            n = max(len(pl.instances) // max(len(pp.instances), 1), 1)
            block = pl.instances[ip * n:(ip + 1) * n]
            if ch["type"] in SET_TYPES:                                        # one element holds the whole set
                el["kids"].append(self.inner(ch, c, block[0], pp.instances[ip], n, single=True))
                continue
            for k, inst in enumerate(block):
                if ch["type"] in ("pod_set", "booster"):
                    el["kids"].append(self.pod(ch, c, inst, pp.instances[ip], ip * n + k))
                    continue
                e = self.inner(ch, c, inst, pp.instances[ip], 1, single=n == 1)
                el["kids"].append(e)
                self.children(ch, e, ip * n + k)

    def pod(self, ch: dict, parent: dict, inst, at, i: int) -> dict:
        r = math.hypot(inst[1] - at[1], inst[2] - at[2])
        xb, mode = self.where(ch, inst, at, True) if parent["type"] not in model.ASSEMBLY_TYPES else (inst[0], 1)
        el = self.take("ExternalPod", self.base(ch, None, xb, mode, rad=(r, inst[3])) + [("AutoCalcRadialDistance", "0"), ("AutoCalcRadialAngle", "0"),
                       ("Detachable", "1" if ch["type"] == "booster" else "0")], ch["id"], None)
        self.assembly(ch, el, i)
        return el

    def assembly(self, a: dict, el: dict, i: int) -> None:
        """The body parts of a stage or pod; what a stage holds beside them hangs on its first body part."""
        bodies = [c for c in a["children"] if c["type"] in model.BODY_TYPES]
        others = [c for c in a["children"] if c["type"] not in model.BODY_TYPES]
        for k, c in enumerate(bodies):
            e = self.body(c, i, k == 0 and a["type"] != "stage" or k == 0 and a is self.rocket["children"][0])
            el["kids"].append(e)
            self.children(c, e, i)
            if k == 0:
                if a["id"] in self.loose:
                    m, x = self.loose[a["id"]]
                    x0 = self.places[c["id"]].instances[i][0]
                    pm = X.PartMass(m / max(len(self.places[a["id"]].instances), 1), 0.0)
                    e["kids"].append(self.take("MassObject", self.base({"type": "mass_component", "name": f"{a['name']}: given mass"}, pm, x - x0, 0)
                                               + [("Len", "0"), ("TypeCode", "0")], None, pm))
                    self.notes.append(("The mass given for a stage or pod as a whole is written as a mass at its CG", a, ("overrides",)))
                for o in others:
                    pl = self.places[o["id"]]
                    n = max(len(pl.instances) // max(len(self.places[a["id"]].instances), 1), 1)
                    for q in range(n):
                        e["kids"].append(self.pod(o, a, pl.instances[i * n + q], self.places[a["id"]].instances[i], i * n + q))

    def where(self, ch: dict, inst, at, single: bool) -> tuple[float, int]:
        pos = ch["position"]
        if single and pos["method"] == "top":
            return pos["offset"], 0
        if single and pos["method"] == "bottom" and ch["type"] not in ("parachute", "streamer", "shock_cord", "rail_button"):
            return -pos["offset"], 2
        if single and pos["method"] == "absolute":
            return pos["offset"], 1
        return inst[0] - at[0], 0

    def inner(self, ch: dict, parent: dict, inst, at, count: int, single: bool) -> dict:
        t, m = ch["type"], self.masses.get(ch["id"])
        xb, mode = self.where(ch, inst, at, single)
        dy, dz = inst[1] - at[1], inst[2] - at[2]
        rad = (math.hypot(dy, dz), math.atan2(dz, dy) if math.hypot(dy, dz) > 1e-12 else 0.0)
        if single and "radial_position_m" in ch and t not in ("launch_lug", "rail_button") and ch.get("cluster", "single") == "single":
            rad = (ch["radial_position_m"], ch["radial_direction_rad"])
        if t in (*SET_TYPES, "launch_lug", "rail_button", "add_on"):
            rad = (rad[0], ch["angle_offset_rad"])
        L = fmt_num(ch.get("length_m", 0.0) * MM)
        b = self.base(ch, m, xb, mode, count, rad)
        if t in FINS:
            pf = mp.fin_planform(ch)
            f = [("FinCount", str(ch["fin_count"])), ("RootChord", fmt_num(pf.root_chord * MM)),
                 ("TipChord", fmt_num((ch.get("tip_chord_m", 0.0)) * MM)), ("SemiSpan", fmt_num((ch.get("span_m") or pf.span) * MM)), ("SweepDistance", fmt_num(ch.get("sweep_m", 0.0) * MM)),
                 ("Thickness", fmt_num(ch["thickness_m"] * MM)), ("ShapeCode", str(FINS.index(t))), ("TipShapeCode", str(SECTION.index("airfoil" if ch["cross_section"] == "bevelled" else ch["cross_section"]))),
                 ("CantAngle", fmt_num(ch["cant_rad"]))]
            tr = finmod.tab_rect(ch.get("tab") or {}, pf.root_chord)
            f += [("TabLength", fmt_num((tr[1] - tr[0]) * MM if tr else 0.0)), ("TabDepth", fmt_num(-tr[2] * MM if tr else 0.0)), ("TabOffset", fmt_num(tr[0] * MM if tr else 0.0))]
            if t == "freeform_fins":
                x0 = ch["points"][0][0]
                f.append(("PointList", "".join(f"{fmt_num((x - x0) * MM)},{fmt_num(y * MM)}|" for x, y in reversed(ch["points"]))))
            return self.take("CustomFinSet" if t == "freeform_fins" else "FinSet", b + f, ch["id"], m)
        if t == "tube_fins":
            ro = ch["outer_radius_m"]
            return self.take("TubeFinSet", b + [("OD", fmt_num(ro * 2 * MM)), ("ID", fmt_num(max(ro - ch["thickness_m"], 0.0) * 2 * MM)), ("Len", L), ("TubeCount", str(ch["fin_count"]))], ch["id"], m)
        if t == "inner_tube":
            return self.take("BodyTube", b + self.tube(ch, ch["outer_radius_m"], max(ch["outer_radius_m"] - ch["thickness_m"], 0.0), True), ch["id"], m)
        if t in ("centering_ring", "bulkhead", "engine_block", "tube_coupler"):
            ro = ch["outer_radius_m"]
            ri = ch["inner_radius_m"] if t == "centering_ring" else 0.0 if t == "bulkhead" else max(ro - ch["thickness_m"], 0.0)
            code = {"centering_ring": 0, "bulkhead": 1, "engine_block": 2, "tube_coupler": 4}[t]
            return self.take("Ring", b + [("OD", fmt_num(ro * 2 * MM)), ("ID", fmt_num(ri * 2 * MM)), ("Len", L), ("UsageCode", str(code)), ("AutoSize", "0")], ch["id"], m)
        if t in ("launch_lug", "rail_button"):
            if t == "launch_lug":
                ro, ri = ch["outer_radius_m"], max(ch["outer_radius_m"] - ch["thickness_m"], 0.0)
            else:
                ro, ri, L = ch["height_m"] / 2, 0.0, fmt_num(ch["outer_diameter_m"] * MM)
            return self.take("LaunchLug", b + [("OD", fmt_num(ro * 2 * MM)), ("ID", fmt_num(ri * 2 * MM)), ("Len", L)], ch["id"], m)
        if t == "parachute":
            lm = ch["line_material"]
            return self.take("Parachute", b + [("Dia", fmt_num(ch["diameter_m"] * MM)), ("SpillHoleDia", "0"), ("ShroudLineCount", str(ch["line_count"])), ("Thickness", "0"),
                                               ("ShroudLineLen", fmt_num(ch["line_length_m"] * MM)), ("ChuteCount", "1"), ("ShroudLineMassPerMM", fmt_num(lm.get("density") or 0.0)),
                                               ("ShroudLineMaterial", lm.get("name") or ""), ("DragCoefficient", fmt_num(0.0 if ch["cd_auto"] else ch["cd"]))], ch["id"], m)
        if t == "streamer":
            return self.take("Streamer", b + [("Len", fmt_num(ch["strip_length_m"] * MM)), ("Width", fmt_num(ch["strip_width_m"] * MM)),
                                              ("DragCoefficient", fmt_num(0.0 if ch["cd_auto"] else ch["cd"]))], ch["id"], m)
        ln = {"shock_cord": ch.get("cord_length_m", 0.0), "mass_component": ch.get("packed_length_m", 0.0)}.get(t, ch.get("length_m", 0.0))
        return self.take("MassObject", b + [("Len", fmt_num(ln * MM)), ("TypeCode", "1" if t == "shock_cord" else "0")], ch["id"], m)


def _xml(el: dict, depth: int, out: list[str]) -> None:
    pad = "  " * depth
    out.append(f"{pad}<{el['tag']}>")
    out += [f"{pad}  <{k}>{escape(v)}</{k}>" for k, v in el["fields"]]
    out.append(f"{pad}  <AttachedParts>")
    for k in el["kids"]:
        _xml(k, depth + 2, out)
    out += [f"{pad}  </AttachedParts>", f"{pad}</{el['tag']}>"]


def _document(rocket: dict, stages: list[dict], stage_mass: list[tuple[float, float]]) -> bytes:
    out = ['<?xml version="1.0" encoding="UTF-8"?>', "<RockSimDocument>", "<FileVersion>4</FileVersion>", "<DesignInformation>", "<RocketDesign>",
           f"  <Name>{escape(rocket['name'])}</Name>", f"  <StageCount>{len(stages)}</StageCount>"]
    out += [f"  <{k}>{v}</{k}>" for k, v in (("DisplayFlags", 1), ("ViewType", 0), ("ViewStageCount", 3), ("ViewTypeEdit", 0), ("ViewStageCountEdit", 3), ("UseKnownMass", 0))]
    cum_m = cum_mx = 0.0
    stack = []
    for i in range(3):
        m, x = stage_mass[i] if i < len(stage_mass) else (0.0, 0.0)
        cum_m, cum_mx = cum_m + m, cum_mx + m * x
        stack.append((m, cum_mx / cum_m if cum_m > 0 and i < len(stage_mass) else 0.0))
    for (m, cg), tm, tc in zip(stack, ("Stage3Mass", "Stage2Mass", "Stage1Mass"), ("Stage3CG", "Stage32CG", "Stage321CG")):
        out += [f"  <{tm}>{fmt_num(m * GRAM)}</{tm}>", f"  <{tc}>{fmt_num(cg * MM)}</{tc}>"]
    for i, tag in enumerate(STAGES):
        out.append(f"  <{tag}>")
        for k in stages[i]["kids"] if i < len(stages) else []:
            _xml(k, 2, out)
        out.append(f"  </{tag}>")
    out += ["</RocketDesign>", "</DesignInformation>", "<SimulationResultsList>", "</SimulationResultsList>", "</RockSimDocument>", ""]
    return "\n".join(out).encode("utf-8")


def write(design: dict) -> dict[str, Any]:
    """{data, report, back}: the .rkt bytes, the fidelity report (a list of lines) and the design our reader makes of the file."""
    rocket = model.normalize_design({"rocket": design["rocket"]})["rocket"]
    mp.resolve_auto(rocket)
    places = mp.place(rocket)
    stages = [s for s in rocket["children"] if s["type"] == "stage"]
    if len(stages) > 3:
        raise ExchangeError("TOO_MANY_STAGES", f"RockSim holds at most three stages; this rocket has {len(stages)}", fix="export a copy with three stages or fewer")
    if not any(c["type"] in model.BODY_TYPES for s in stages for c in s["children"]):
        raise ExchangeError("NO_PARTS", "the rocket has no body parts yet", fix="add a nose cone or a body tube first")
    masses, loose = X.flat_masses(rocket, places)
    w = _Writer(rocket, places, masses, loose)
    w.origin.append(rocket["id"])
    out = []
    for i, s in enumerate(stages):
        el = {"tag": "", "fields": [], "kids": []}
        w.origin.append(s["id"])
        w.assembly(s, el, 0)
        out.append(el)
    sums = []
    for s in stages:
        b = mp.structure({"rocket": {**rocket, "children": [s]}})["body"]
        x0 = places[s["id"]].instances[0][0]
        sums.append((b.m, float(b.c[0]) + x0 if b.m > 0 else 0.0))
    data = _document(rocket, out, sums)
    # a first reading shows which parts the geometry in the file weighs wrongly: those carry known values
    back = read(data)
    comps = [c for c, _ in model.walk(back["rocket"])]
    if len(comps) != len(w.origin):
        raise ExchangeError("ROUND_TRIP", "the written file does not read back as the same parts", f"{len(comps)} parts instead of {len(w.origin)}")
    rb = model.clone(back["rocket"])
    mp.resolve_auto(rb)
    pb = mp.place(rb)
    got, _ = X.flat_masses(rb, pb)
    parts = [c for c in comps if c["type"] not in ("rocket", "stage")]
    for (el, _cid, want), c in zip(w.elements, parts):
        have = got.get(c["id"])
        if want is None or have is None:
            continue
        packed = el["tag"] in ("Parachute", "Streamer") or el["tag"] == "MassObject"
        if packed or abs(want.mass_kg - have.mass_kg) > 1e-9 * max(want.mass_kg, 1e-9) or (want.mass_kg > 0 and abs(want.cg_m - have.cg_m) > 1e-9):
            el["fields"] = [(k, "1") if k == "UseKnownCG" else (k, v) for k, v in el["fields"]]
    data = _document(rocket, out, sums)
    back = read(data)
    report = X.Report()
    for sentence, c, fields in w.notes:
        report.add(sentence, c, *fields)
    X.fidelity(rocket, back["rocket"], w.origin, FMT, _rules, report)
    return {"data": data, "report": report.as_list(), "back": back, "origin": w.origin}
