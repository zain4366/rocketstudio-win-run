"""DES-13 (T24): RASAero II design files (.CDX1), read and written with our own code (ADR-024).

RASAero describes the outside of a rocket only: a nose cone, body tubes, conical transitions, fin canisters, a boattail and up to two boosters
under it, trapezoidal fins on tubes, two launch lugs or rail guides per tube. Weight is one number per flight: the loaded weight and its CG in
the simulation entry. Its Users Manual gives the inputs and their units (inches, pounds, feet); the file itself is undocumented.

Units and places
  lengths and diameters in, weights lb, altitudes ft above the ground; a fin's Location is the distance from the tube's rear to the front of its
  root (Users Manual, fin inputs); Location of every other part is its front from the nose tip
  <Surface> one finish for the whole rocket (names and sand roughness: Users Manual, Table 1)

Two readings of ours, because the manual does not say (ADR-024): a booster's launch weight and CG are of everything that flies at its lift-off
(the booster with the stages above it), and a booster's shoulder is ahead of its tube, not part of its length.

A design made from a file has no part weights: each stage gets one mass at the CG with the weight the file gives. Walls are not in the file."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from typing import Any

from . import fins as finmod
from . import interchange as X
from . import massprops as mp
from . import model
from .interchange import ExchangeError, flag, fmt_num, number, text

FMT = "RASAero"
IN, LB, FT = 0.0254, 0.45359237, 0.3048
FAMILIES = (("conical", (0.0, 0.0)), ("ogive", (1.0, 1.0)), ("haack", (0.0, 0.0)), ("haack", (1 / 3, 1 / 3)), ("power", (0.05, 1.0)), ("parabolic", (1.0, 1.0)), ("ellipsoid", (0.0, 0.0)))
SURFACES = (("Smooth (Zero Roughness)", 0.0), ("Polished", 0.00005), ("Sheet Metal", 0.00016), ("Smooth Paint", 0.00025), ("Camouflage Paint", 0.0004),
            ("Rough Camouflage Paint", 0.0012), ("Galvanized Metal", 0.006), ("Cast Iron (Very Rough)", 0.01))
WALL_M = 0.001                             # drawn for tubes read from a file, which holds no wall
SECTIONS = {"square": "Square", "rounded": "Rounded", "airfoil": "Subsonic NACA", "bevelled": "Hexagonal"}
FINS = ("trapezoid_fins", "elliptical_fins", "freeform_fins")
PARTS = ("NoseCone", "BodyTube", "Transition", "FinCan", "BoatTail", "Booster")


# ============================================================================= reading

class _Reader:
    def __init__(self):
        self.warnings: list[str] = []
        self.counts = {"geometry": 0, "materials": 0, "overrides": 0, "motor_configs": 0, "recovery": 0}
        self.made: dict[str, tuple[ET.Element, str]] = {}          # component id -> the element and what of it the component is
        self.parts = 0

    def warn(self, msg: str) -> None:
        if msg not in self.warnings and len(self.warnings) < 300:
            self.warnings.append(msg)

    def comp(self, el: ET.Element, role: str, type_: str, name: str, **f) -> dict:
        self.parts += 1
        if self.parts > X.MAX_PARTS:
            raise ExchangeError("TOO_MANY", f"more than {X.MAX_PARTS} parts")
        c = {"id": model.new_id(), "type": type_, "name": name, "children": [], **f}
        self.made[c["id"]] = (el, role)
        return c


def _in(el, tag: str, default: float = 0.0) -> float:
    return number(el, tag, default, 0.0, 1e5) * IN


def _nose_shape(el, r: _Reader) -> dict:
    s = text(el, "Shape").lower().replace("-", " ")
    k = number(el, "PowerLaw", 0.5, 0.0, 10.0)
    if "power" in s:
        return {"shape": "power", "shape_param": min(max(k, 0.0), 1.0)}
    for word, sh in (("karman", ("haack", 0.0)), ("tangent", ("ogive", 1.0)), ("lv haack", ("haack", 1 / 3)), ("parabolic", ("parabolic", 1.0)), ("ellip", ("ellipsoid", 0.0)),
                     ("conical", ("conical", 0.0)), ("haack", ("haack", 1 / 3)), ("ogive", ("ogive", 1.0))):
        if word in s:
            return {"shape": sh[0], "shape_param": sh[1]}
    r.warn(f"The nose shape '{text(el, 'Shape')[:30]}' is not known; read as a tangent ogive")
    return {"shape": "ogive", "shape_param": 1.0}


def _finish(name: str) -> str:
    from ..aero.geometry import finish_height
    rough = dict((n.lower(), h) for n, h in SURFACES).get(name.strip().lower())
    if rough is None:
        return "normal"
    h = rough * IN
    names = ("mirror", "finishpolished", "polished", "optimum", "smooth", "normal", "unfinished", "roughunfinished", "rough")
    if h == 0:
        return "mirror"
    return min(names[1:], key=lambda n: abs(math.log(finish_height(n) / h)))


def _tube(el, r: _Reader, name: str, finish: str) -> dict:
    L, d = _in(el, "Length"), _in(el, "Diameter")
    c = r.comp(el, "tube", "body_tube", name, length_m=L, outer_radius_m=d / 2, thickness_m=min(WALL_M, d / 4), finish=finish)
    r.counts["geometry"] += 1
    fins = list(el.findall("Fin"))
    if len(fins) > 1:
        r.warn(f"'{name}' lists {len(fins)} fin sets")
    for f in fins:
        n = int(round(number(f, "Count", 3, 0, 1000)))
        if n < 1:
            continue
        chord, span = _in(f, "Chord"), _in(f, "Span")
        if chord <= 0 or span <= 0:
            continue
        sec = text(f, "AirfoilSection").lower().replace("-", " ")
        if "square" in sec:
            cs = "square"
        elif "round" in sec:
            cs = "rounded"
        elif sec in ("hexagonal", "double wedge"):                      # T32a: both edges sharp; FX1 and FX3 are the lengths of their bevels
            cs = "bevelled"
        else:
            cs = "airfoil"
            if "naca" not in sec and sec:
                r.warn(f"The fin section '{text(f, 'AirfoilSection')[:30]}' is read as an airfoil")
        more = {}
        if cs == "bevelled":
            a, b = _in(f, "FX1"), _in(f, "FX3")
            more = {"bevel_length_m": chord / 2 if sec == "double wedge" else (a + b) / 2}
            if sec == "hexagonal" and abs(a - b) > 1e-6:
                r.warn("The fins' two bevels differ in length: both are read with the mean of the two")
        c["children"].append(r.comp(f, "fin", "trapezoid_fins", "Fins", fin_count=min(n, 64), root_chord_m=chord, tip_chord_m=_in(f, "TipChord"), span_m=span,
                                    sweep_m=number(f, "SweepDistance", 0.0) * IN, thickness_m=_in(f, "Thickness"), cross_section=cs, **more, finish=finish,
                                    position={"method": "top", "offset": L - number(f, "Location", 0.0) * IN}))
    ld, ll = _in(el, "LaunchLugDiameter"), _in(el, "LaunchLugLength")
    if ld > 0 and ll > 0:
        c["children"].append(r.comp(el, "lug", "launch_lug", "Launch lugs", length_m=ll, outer_radius_m=ld / 2, thickness_m=ld * 0.05, instance_count=2, finish=finish,
                                    instance_separation_m=L / 2, position={"method": "top", "offset": L / 4}))
    gd, gh = _in(el, "RailGuideDiameter"), _in(el, "RailGuideHeight")
    if gd > 0 and gh > 0:
        c["children"].append(r.comp(el, "lug", "rail_button", "Rail guides", outer_diameter_m=gd, inner_diameter_m=gd * 0.6, height_m=gh, base_height_m=gh * 0.2,
                                    flange_height_m=gh * 0.2, instance_count=2, instance_separation_m=L / 2, finish=finish, position={"method": "top", "offset": L / 4}))
    if number(el, "LaunchShoeArea", 0.0, 0.0, 1e6) > 0:
        r.warn(f"'{name}': launch shoes are not kept; add their drag as an add-on part")
    return c


def _cone(el, r: _Reader, role: str, name: str, L: float, r1: float, r2: float, finish: str) -> dict:
    r.counts["geometry"] += 1
    return r.comp(el, role, "transition", name, length_m=L, shape="conical", shape_param=0.0, fore_radius_m=r1, aft_radius_m=r2,
                  thickness_m=min(WALL_M, max(r1, r2) / 2), finish=finish)


def read(data: bytes, filename: str = "") -> dict:
    """DES-13: a .CDX1 file as a design {schema, rocket, configurations, source, warnings, counts}; only ExchangeError is raised."""
    import hashlib
    root = X.read_xml(data, "RASAeroDocument", FMT)
    d, _ = _guarded(root)
    d["source"] = {"kind": "cdx1", "file": filename[:200], "sha256": hashlib.sha256(bytes(data)).hexdigest()}
    return d


def _guarded(root: ET.Element) -> tuple[dict, _Reader]:
    r = _Reader()
    try:
        return _read(root, r), r
    except model.DesignError as exc:
        raise ExchangeError("BAD_VALUE", f"the rocket does not fit the model: {exc.message}", fix="correct it in the program that wrote the file") from None
    except (KeyError, IndexError, TypeError, OverflowError, ZeroDivisionError, RecursionError) as exc:
        raise ExchangeError("BAD_FILE", "the file is damaged", type(exc).__name__, "save it again in the program that wrote it") from None


def _read(root: ET.Element, r: _Reader) -> dict:
    rd = root.find("RocketDesign")
    if rd is None:
        raise ExchangeError("NO_ROCKET", "the file holds no rocket design", "there is no <RocketDesign> in it", "choose a design file")
    finish = _finish(text(rd, "Surface"))
    els = [e for e in rd if e.tag in PARTS]
    if not els:
        raise ExchangeError("NO_PARTS", "the design has no body parts", "a rocket needs a nose cone and a tube", "choose a file with a rocket in it")
    stages = [r.comp(rd, "stage0", "stage", "Sustainer")]
    kids = stages[0]["children"]
    n_tube = 0
    for el in els:
        L, d = _in(el, "Length"), _in(el, "Diameter")
        if el.tag == "NoseCone":
            if number(el, "BluntRadius", 0.0, 0.0, 1e4) > 0:
                r.warn("The nose tip's bluntness is not kept: the nose is read with a sharp tip")
            kids.append(r.comp(el, "nose", "nose_cone", "Nose cone", length_m=L, aft_radius_m=d / 2, thickness_m=min(WALL_M * 2, d / 4), finish=finish, **_nose_shape(el, r)))
            r.counts["geometry"] += 1
        elif el.tag in ("BodyTube", "FinCan"):
            n_tube += 1
            if el.tag == "FinCan":                                 # a sleeve whose rear is the rear of the tube it sits on
                inner = _in(el, "InsideDiameter")
                sh = _in(el, "ShoulderLength")
                r.warn("A fin canister is read as a cone and a tube that take the place of the end of the tube under it")
                if kids and kids[-1]["type"] == "body_tube" and kids[-1]["length_m"] > L:
                    kids[-1]["length_m"] -= L
                if 0 < sh < L and inner > 0:
                    kids.append(_cone(el, r, "shoulder", "Canister shoulder", sh, min(inner, d) / 2, d / 2, finish))
                    c = _tube(el, r, "Fin canister", finish)
                    c["length_m"] = L - sh
                    for f in c["children"]:
                        if f["type"] == "trapezoid_fins":
                            f["position"]["offset"] -= sh
                    kids.append(c)
                    continue
            kids.append(_tube(el, r, f"Body tube {n_tube}" if n_tube > 1 else "Body tube", finish))
        elif el.tag in ("Transition", "BoatTail"):
            r2 = _in(el, "RearDiameter") / 2
            kids.append(_cone(el, r, "cone", "Boattail" if el.tag == "BoatTail" else "Transition", L, d / 2, r2, finish))
        else:
            if len(stages) >= 3:
                raise ExchangeError("TOO_MANY_STAGES", "the file has more than two boosters", "RASAero flies at most three stages")
            st = r.comp(el, "stage", "stage", f"Booster {len(stages)}")
            stages.append(st)
            above = mp.aft_radius(kids[-1]) if kids and kids[-1]["type"] in model.BODY_TYPES else d / 2
            kids = st["children"]
            sh = _in(el, "ShoulderLength")
            if sh > 0:
                kids.append(_cone(el, r, "shoulder", "Interstage", sh, above, d / 2, finish))
            kids.append(_tube(el, r, "Booster tube", finish))
            bl, bd = _in(el, "BoattailLength"), _in(el, "BoattailRearDiameter")
            if bl > 0 and bd > 0:
                kids.append(_cone(el, r, "tail", "Boattail", bl, d / 2, bd / 2, finish))
    _weights(root, stages, r)
    _recovery(root, stages, r)
    name = text(rd, "Comments").split(" | ")[0][:80] or "Rocket"
    rocket = model.normalize({"id": model.new_id(), "type": "rocket", "name": name, "children": stages})
    r.warn(f"The file holds no walls: tubes and cones are drawn with walls of {WALL_M * 1000:g} mm that weigh nothing")
    return {"schema": model.SCHEMA, "rocket": rocket, "configurations": [], "source": {"kind": "cdx1"}, "warnings": r.warnings, "counts": r.counts, "unresolved_motors": []}


def _weights(root: ET.Element, stages: list[dict], r: _Reader) -> None:
    sim = root.find("SimulationList/Simulation")
    if sim is None:
        r.warn("The file has no simulation, so it gives no weight: add masses or weigh the parts here")
        return
    m0 = mx0 = 0.0
    named = []
    for st, wt, cg, eng in zip(stages, ("SustainerLaunchWt", "Booster1LaunchWt", "Booster2LaunchWt"), ("SustainerCG", "Booster1CG", "Booster2CG"),
                               ("SustainerEngine", "Booster1Engine", "Booster2Engine")):
        m, x = number(sim, wt, 0.0, 0.0, 1e7) * LB, _in(sim, cg)
        if text(sim, eng):
            named.append(text(sim, eng, limit=60))
        if m - m0 <= 1e-12:
            if m > 0 and st is not stages[0]:
                r.warn(f"'{st['name']}' weighs no more than the stages above it in the file; it gets no weight")
            continue
        own, xo = m - m0, (m * x - mx0) / (m - m0)
        holder = next((c for c in st["children"] if c["type"] == "body_tube"), None) or next((c for c in st["children"]), None)
        if holder is None:
            continue
        holder["children"].append(r.comp(sim, "weight", "mass_component", "Weight from the file", mass_kg=own, position={"method": "absolute", "offset": xo}))
        m0, mx0 = m, m * x
    if m0 <= 0:
        r.warn("The file's first simulation gives no weight: add masses or weigh the parts here")
    else:
        r.warn("The weight in the file is the loaded weight, with the motor: when you choose a motor here, take its mass off 'Weight from the file'")
    if named:
        r.warn("The file flies " + ", ".join(named) + ": choose the motor in the Motor Library")


def _recovery(root: ET.Element, stages: list[dict], r: _Reader) -> None:
    rec = root.find("Recovery")
    tube = next((c for c in stages[0]["children"] if c["type"] == "body_tube"), None)
    if rec is None or tube is None:
        return
    for i in ("1", "2"):
        size, dev = _in(rec, f"Size{i}"), text(rec, f"DeviceType{i}").lower()
        if size <= 0 or dev in ("", "none") or not flag(rec, f"Event{i}", True):
            continue
        ev = text(rec, f"EventType{i}").lower()
        if ev in ("", "none"):
            continue
        dep = {"event": "altitude", "altitude_m": number(rec, f"Altitude{i}", 0.0, 0.0, 1e6) * FT, "delay_s": 0.0} if "alt" in ev else {"event": "apogee", "altitude_m": 0.0, "delay_s": 0.0}
        tube["children"].append(r.comp(rec, f"chute{i}", "parachute", "Main parachute" if dep["event"] == "altitude" else "Parachute", diameter_m=size,
                                       cd=number(rec, f"CD{i}", 1.33, 0.0, 100.0), cd_auto=False, deploy=dep, line_count=0, line_length_m=0.0))
        r.counts["recovery"] += 1


# ============================================================================= writing

GONE = {"inner_tube": 1, "tube_coupler": 1, "centering_ring": 1, "bulkhead": 1, "engine_block": 1, "shock_cord": 1, "mass_component": 1, "streamer": 2}


def _rules(c: dict, f: str, b: dict | None) -> str | None:
    t = c["type"]
    if f == "*":
        if t in GONE and GONE[t] == 1:
            return "Inner parts are not in the file: it holds the outside only; their weight is in the loaded weight"
        return {"streamer": "Streamers are not in the file: it holds parachutes only",
                "parachute": "The file holds two parachutes, one at apogee and one at an altitude; the others are not written",
                "tube_fins": "Tube fins have no place in the file: its drag, lift and CP leave them out",
                "add_on": "Add-ons have no place in the file: their drag is left out",
                "pod_set": "Pods have no place in the file: its drag, lift and CP leave them out",
                "booster": "Strap-on boosters have no place in the file: its drag, lift and CP leave them out",
                "launch_lug": "The file holds one pair of launch lugs or rail guides per tube",
                "rail_button": "The file holds one pair of launch lugs or rail guides per tube"}.get(t) or \
            ("Fins sit on tubes only in the file: these are left out, and its lift and CP miss them" if t in FINS else None)
    if t == "parachute":
        if f in ("deploy", "deploy_by_config"):
            return "A parachute opens at apogee or at an altitude in the file; delays and other events are not written"
        return "Of a parachute the size, the drag coefficient and when it opens are written"
    if f in ("material", "thickness_m", "filled", "aft_shoulder", "fore_shoulder", "overrides", "fillet_radius_m", "fillet_material", "tab") and f != "thickness_m" or \
            f == "thickness_m" and t not in FINS:
        return "Walls, materials, shoulders and weights of parts are not in the file: it holds the loaded weight and its CG"
    if f == "motor_mount":
        return "Motors are not written: choose them in RASAero"
    if t in ("launch_lug", "rail_button"):
        return "Launch lugs and rail guides are written as one pair per tube, by diameter and length or height; where they sit is not written"
    if f == "finish":
        return "One surface finish for the whole rocket: the nearest to that of the longest part"
    if f == "name":
        return "Names of parts are not written"
    if f in ("comment", "appearance", "hidden", "locked", "preset"):
        return "Notes, colours, locks and parts-list presets are not written"
    if f in ("designer", "revision", "reference"):
        return "Designer, revision and reference length are not written"
    if f == "separation":
        return "When a stage drops off is not written: set it in RASAero"
    if f == "position":
        return "A fin's place is written from the rear of its tube"
    if f == "cant_rad":
        return "Fin cant is not in the file"
    if f == "airfoil":
        return "An imported fin airfoil is written as RASAero's NACA section"
    if f == "angle_offset_rad":
        return "How fins are turned about the body is not in the file"
    return None


class _Writer:
    def __init__(self, rocket: dict, places: dict):
        self.rocket, self.places = rocket, places
        self.report = X.Report()
        self.root = ET.Element("RASAeroDocument")
        self.of: dict[tuple[int, str], str] = {}

    def el(self, parent: ET.Element, tag: str, fields: list[tuple[str, Any]]) -> ET.Element:
        e = ET.SubElement(parent, tag)
        for k, v in fields:
            ET.SubElement(e, k).text = v if isinstance(v, str) else fmt_num(v)
        return e

    def mark(self, el: ET.Element, role: str, c: dict) -> None:
        self.of[(id(el), role)] = c["id"]

    def x0(self, c: dict) -> float:
        return self.places[c["id"]].instances[0][0]

    def nose(self, rd: ET.Element, c: dict) -> None:
        prof = mp.profile(c)
        name, k = c["shape"], c["shape_param"]
        fam = {("conical", None): "Conical", ("ogive", 1.0): "Tangent Ogive", ("haack", 0.0): "Von Karman Ogive", ("haack", 1 / 3): "LV-Haack", ("parabolic", 1.0): "Parabolic",
               ("ellipsoid", None): "Elliptical", ("power", None): "Power Law"}

        def label(n: str, p: float) -> str | None:
            return next((v for (a, q), v in fam.items() if a == n and (q is None or abs(q - p) < 1e-9)), None)
        lab = label(name, k)
        if lab is None or name == "power" and k < 0.05:
            name, k, miss = X.fit_shape(prof, FAMILIES)
            lab = label(name, k)
            self.report.add(f"The nose is written as the nearest shape RASAero has ({lab}); it is within {miss * 1000:.2f} mm", c, "shape", "shape_param")
        e = self.el(rd, "NoseCone", [("PartType", "NoseCone"), ("Length", c["length_m"] / IN), ("Diameter", c["aft_radius_m"] * 2 / IN), ("Shape", lab), ("BluntRadius", 0.0),
                                     ("Location", self.x0(c) / IN), ("Color", "Black"), ("PowerLaw", k if name == "power" else 0.0)])
        self.mark(e, "nose", c)
        for ch in c["children"]:
            if ch["type"] in FINS:
                self.report.add(_rules(ch, "*", None) or "", ch, "*")

    def fin(self, tube: ET.Element, f: dict, rear: float) -> None:
        pf = mp.fin_planform(f)
        cr, ct, sw, sp = f.get("root_chord_m", pf.root_chord), f.get("tip_chord_m", 0.0), f.get("sweep_m", 0.0), f.get("span_m") or pf.span
        if f["type"] != "trapezoid_fins":                       # same root, span and area, the quarter-chord point of the mean chord in its place
            from ..aero.geometry import fin_geometry
            g = fin_geometry(f)
            cr, sp = g["root_chord"], g["span"]
            ct = max(2 * g["area"] / sp - cr, 0.0)
            if ct == 0.0:
                cr = 2 * g["area"] / sp
            lam = ct / cr
            mac, y = 2 / 3 * cr * (1 + lam + lam * lam) / (1 + lam), sp / 3 * (1 + 2 * lam) / (1 + lam)
            want = g["mac_lead"] + g["mac_length"] / 4
            sw = (want - mac / 4) * sp / y
            self.report.add("Fins that are no trapezoid are written as the trapezoid with their area, span and centre of pressure", f, "type", "points", "root_chord_m", "span_m")
        bevel, section = finmod.bevel_of(f) / IN, SECTIONS[f["cross_section"]]
        if bevel and bevel >= cr / IN / 2 - 1e-9:
            bevel, section = 0.0, "Double Wedge"
        e = self.el(tube, "Fin", [("Count", str(f["fin_count"])), ("Chord", cr / IN), ("Span", sp / IN), ("SweepDistance", sw / IN), ("TipChord", ct / IN),
                                  ("Thickness", f["thickness_m"] / IN), ("LERadius", 0.0), ("Location", (rear - self.x0(f)) / IN), ("AirfoilSection", section),
                                  ("FX1", bevel), ("FX3", bevel)])
        self.mark(e, "fin", f)

    def lugs(self, c: dict) -> tuple[list[tuple[str, Any]], dict | None]:
        found = [k for k in c["children"] if k["type"] in ("launch_lug", "rail_button")]
        z = {"LaunchLugDiameter": 0.0, "LaunchLugLength": 0.0, "RailGuideDiameter": 0.0, "RailGuideHeight": 0.0, "LaunchShoeArea": 0.0}
        lead = found[0] if found else None
        if lead is not None:
            if lead["type"] == "launch_lug":
                z.update(LaunchLugDiameter=lead["outer_radius_m"] * 2 / IN, LaunchLugLength=lead["length_m"] / IN)
            else:
                z.update(RailGuideDiameter=lead["outer_diameter_m"] / IN, RailGuideHeight=lead["height_m"] / IN)
            for o in found[1:]:
                if o["type"] == lead["type"]:
                    self.report.add("Launch lugs and rail guides are written as one pair per tube, by diameter and length or height; where they sit is not written", o, "*")
        return list(z.items()), lead

    def tube(self, rd: ET.Element, c: dict) -> None:
        """One element per tube, or one per fin set: a tube carries one set in the file."""
        sets = sorted((k for k in c["children"] if k["type"] in FINS), key=self.x0)
        x, end = self.x0(c), self.x0(c) + c["length_m"]
        cuts = [x]
        for a, b in zip(sets, sets[1:]):
            cut = min(max((self.x0(a) + mp.length_of(a) + self.x0(b)) / 2, cuts[-1] + 1e-4), end - 1e-4)
            cuts.append(cut)
        cuts.append(end)
        if len(sets) > 1:
            self.report.add("A tube with more than one fin set is written as one tube per set", c, "length_m")
        lug, lead = self.lugs(c)
        for i in range(max(len(sets), 1)):
            a, b = cuts[i], cuts[i + 1]
            e = self.el(rd, "BodyTube", [("PartType", "BodyTube"), ("Length", (b - a) / IN), ("Diameter", c["outer_radius_m"] * 2 / IN),
                                         *(lug if i == 0 else [(k, 0.0) for k, _ in lug]), ("Location", a / IN), ("Color", "Black"),
                                         ("BoattailLength", 0.0), ("BoattailRearDiameter", 0.0), ("BoattailOffset", 0.0), ("Overhang", 0.0)])
            self.mark(e, "tube", c)
            if i == 0 and lead is not None:
                self.mark(e, "lug", lead)
            if sets:
                self.fin(e, sets[i], b)

    def cone(self, rd: ET.Element, c: dict, last: bool) -> None:
        r1, r2 = mp.fore_radius(c), mp.aft_radius(c)
        if c["shape"] != "conical" or c["type"] == "nose_cone":
            self.report.add("Transitions are cones in the file: a curved one keeps its length and diameters", c, "type", "shape", "shape_param", "clipped", "flipped", "aft_radius_m")
        tag = "BoatTail" if last and r2 < r1 else "Transition"
        e = self.el(rd, tag, [("PartType", tag), ("Length", c["length_m"] / IN), ("Diameter", r1 * 2 / IN), ("RearDiameter", r2 * 2 / IN), ("Location", self.x0(c) / IN), ("Color", "Black")])
        self.mark(e, "cone", c)

    def booster(self, rd: ET.Element, st: dict, above: float) -> None:
        body = [c for c in st["children"] if c["type"] in model.BODY_TYPES]
        tubes = [c for c in body if c["type"] == "body_tube"]
        if not tubes:
            raise ExchangeError("NO_TUBE", f"'{st['name']}' has no body tube", "a booster is a tube in RASAero", "add a body tube to that stage")
        i0, i1 = body.index(tubes[0]), body.index(tubes[-1])
        head, tail = body[:i0], body[i1 + 1:]
        r = max(t["outer_radius_m"] for t in tubes)
        lead = max(tubes, key=lambda t: (t["outer_radius_m"], t["length_m"]))
        if i1 > i0 or len(head) > 1 or len(tail) > 1:
            for c in body:
                if c is not lead:
                    self.report.add("A booster is one tube with a shoulder and a boattail in the file: its parts are joined to that", c, "*")
            self.report.add("A booster is one tube with a shoulder and a boattail in the file: its parts are joined to that", lead, "length_m", "outer_radius_m")
        L = sum(c["length_m"] for c in body[i0:i1 + 1])
        x0, end = self.x0(tubes[0]), self.x0(tubes[0]) + L
        sets = [f for t in body for f in t["children"] if f["type"] in FINS]
        sets.sort(key=self.x0)
        for f in sets[:-1]:
            self.report.add("A booster has one fin set in the file: the rearmost is written, and its lift and CP miss the others", f, "*")
        lug, lug_of = self.lugs(tubes[0])
        shoulder = sum(c["length_m"] for c in head)
        if head and abs(mp.fore_radius(head[0]) - above) > 1e-6:
            self.report.add("A booster's shoulder starts at the diameter above it in the file", head[0], "fore_radius_m")
        if not head and abs(r - above) > 1e-6:
            self.report.add("The step between two stages is not in the file", lead, "outer_radius_m")
        for c in (head[:1] + tail[-1:]):
            if c["shape"] != "conical" or c["type"] == "nose_cone":
                self.report.add("Transitions are cones in the file: a curved one keeps its length and diameters", c, "type", "shape", "shape_param", "clipped", "flipped", "aft_radius_m")
        e = self.el(rd, "Booster", [("PartType", "Booster"), ("Length", L / IN), ("Diameter", r * 2 / IN), ("InsideDiameter", above * 2 / IN), *lug, ("ShoulderLength", shoulder / IN),
                                    ("NozzleExitDiameter", 0.0), ("BoattailLength", sum(c["length_m"] for c in tail) / IN),
                                    ("BoattailRearDiameter", mp.aft_radius(tail[-1]) * 2 / IN if tail else 0.0), ("Location", (x0 - shoulder) / IN), ("Color", "Black")])
        self.mark(e, "stage", st)
        self.mark(e, "tube", lead)
        if len(head) == 1:
            self.mark(e, "shoulder", head[0])
        if len(tail) == 1:
            self.mark(e, "tail", tail[0])
        if lug_of is not None:
            self.mark(e, "lug", lug_of)
        if sets:
            self.fin(e, sets[-1], end)


def _surface(rocket: dict) -> str:
    from ..aero.geometry import finish_height
    body = [c for c, _ in model.walk(rocket) if c["type"] in model.BODY_TYPES]
    h = finish_height(max(body, key=lambda c: c["length_m"]).get("finish", "normal")) / IN
    if h <= 0:
        return SURFACES[0][0]
    return min(SURFACES[1:], key=lambda s: abs(math.log(s[1] / h)))[0]


def write(design: dict, motors: dict | None = None) -> dict[str, Any]:
    """{data, report, back}: the .CDX1 bytes, the fidelity report and the design our reader makes of the file. `motors` (mount id -> data, as
    massprops takes them) are part of the loaded weight."""
    rocket = model.normalize_design({"rocket": design["rocket"]})["rocket"]
    mp.resolve_auto(rocket)
    places = mp.place(rocket)
    stages = [s for s in rocket["children"] if s["type"] == "stage"]
    if len(stages) > 3:
        raise ExchangeError("TOO_MANY_STAGES", f"RASAero holds a sustainer and two boosters; this rocket has {len(stages)} stages", fix="export a copy with three stages or fewer")
    top = [c for c in stages[0]["children"] if c["type"] in model.BODY_TYPES] if stages else []
    if len(top) < 2 or top[0]["type"] != "nose_cone" or top[0]["flipped"] or not any(c["type"] == "body_tube" for c in top):
        raise ExchangeError("NO_NOSE", "RASAero needs a nose cone at the front and a body tube behind it", "its designs start that way", "put a nose cone first in the top stage")
    w = _Writer(rocket, places)
    ET.SubElement(w.root, "FileVersion").text = "2"
    rd = ET.SubElement(w.root, "RocketDesign")
    w.nose(rd, top[0])
    for i, c in enumerate(top[1:]):
        if c["type"] == "body_tube":
            w.tube(rd, c)
        else:
            w.cone(rd, c, i == len(top) - 2)
    r_above = mp.aft_radius(top[-1])
    for st in stages[1:]:
        w.booster(rd, st, r_above)
        r_above = mp.aft_radius([c for c in st["children"] if c["type"] in model.BODY_TYPES][-1])
    for k, v in (("Surface", _surface(rocket)), ("CP", "0"), ("ModifiedBarrowman", "False"), ("Turbulence", "False"), ("SustainerNozzle", "0"), ("Booster1Nozzle", "0"), ("Booster2Nozzle", "0"),
                 ("UseBooster1", str(len(stages) > 1)), ("UseBooster2", str(len(stages) > 2)), ("Comments", rocket["name"])):
        ET.SubElement(rd, k).text = v
    w.el(w.root, "LaunchSite", [("Altitude", 0.0), ("Pressure", 0.0), ("RodAngle", 0.0), ("RodLength", 0.0), ("Temperature", 59.0), ("WindSpeed", 0.0)])
    _write_recovery(w, rocket)
    ET.SubElement(w.root, "MachAlt")
    sim = [("SustainerEngine", "")]
    for i, nm in enumerate(("Sustainer", "Booster1", "Booster2")):
        m = x = 0.0
        if i < len(stages):
            res = mp.compute({"rocket": {**rocket, "children": stages[:i + 1]}}, motors)
            b = res.get("launch") or res["structure"]
            m, x = b["mass_kg"], b["cg_m"][0]
        if i:
            sim += [(f"{nm}Engine", ""), (f"Include{nm}", str(i < len(stages)))]
        sim += [(f"{nm}LaunchWt", m / LB), (f"{nm}NozzleDiameter", 0.0), (f"{nm}CG", x / IN)]
        sim += [(f"{nm}SeparationDelay", 0.0), (f"{nm}IgnitionDelay", 0.0)] if i else [("SustainerIgnitionDelay", 0.0)]
    s_el = w.el(ET.SubElement(w.root, "SimulationList"), "Simulation", sim)
    del s_el
    ET.indent(w.root)
    data = b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(w.root, encoding="utf-8") + b"\n"
    made, r = _guarded(w.root)                                # the same tree, so every part read knows the element it came from
    origin: list[str | None] = []
    for c, _ in model.walk(made["rocket"]):
        el, role = r.made.get(c["id"], (None, ""))
        origin.append(rocket["id"] if c["type"] == "rocket" else stages[0]["id"] if role == "stage0" else w.of.get((id(el), role)))
    back = read(data)
    if [c["type"] for c, _ in model.walk(back["rocket"])] != [c["type"] for c, _ in model.walk(made["rocket"])]:
        raise ExchangeError("ROUND_TRIP", "the written file does not read back as the same parts")
    if any(c.get("motor_mount") is not None for c, _ in model.walk(rocket)):
        w.report.add("Motors, the launch site and simulation settings are not written: choose the motor in RASAero" + ("" if motors else "; the loaded weight has no motor in it"))
    X.fidelity(rocket, back["rocket"], origin, FMT, _rules, w.report)
    return {"data": data, "report": w.report.as_list(), "back": back, "origin": origin}


def _write_recovery(w: _Writer, rocket: dict) -> None:
    chutes = [c for c, _ in model.walk(rocket) if c["type"] == "parachute" and c["deploy"]["event"] != "never"]
    low = [c for c in chutes if c["deploy"]["event"] == "altitude"]
    high = [c for c in chutes if c["deploy"]["event"] != "altitude"]
    pick = [*high[:1], *sorted(low, key=lambda c: -c["deploy"]["altitude_m"])[:1]]
    f: dict[str, Any] = {}
    for i in (1, 2):
        c = pick[i - 1] if i <= len(pick) else None
        alt = c is not None and c["deploy"]["event"] == "altitude"
        f.update({f"Altitude{i}": c["deploy"]["altitude_m"] / FT if alt else 0.0, f"DeviceType{i}": "Parachute" if c else "None", f"Event{i}": str(c is not None),
                  f"Size{i}": c["diameter_m"] / IN if c else 0.0, f"EventType{i}": ("Altitude" if alt else "Apogee") if c else "None", f"CD{i}": c["cd"] if c else 1.33})
    e = w.el(w.root, "Recovery", [(f"{k}{i}", f[f"{k}{i}"]) for k in ("Altitude", "DeviceType", "Event", "Size", "EventType", "CD") for i in (1, 2)])
    for i, c in enumerate(pick):
        w.mark(e, f"chute{i + 1}", c)
