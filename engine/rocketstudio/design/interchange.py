"""DES-13 (T24): what the RockSim and RASAero files share: safe reading, masses per part, and the fidelity report.

Reading (QA-02). A file is data: it is parsed in memory after its size is checked, any DTD, entity or other declaration is refused before
the parser sees it, and the number of elements, their depth and every number are limited. Nothing but ExchangeError leaves a reader.

Masses per part (`flat_masses`). The formats know a part's own mass and CG, not "this part with everything inside it weighs ...". An
override that covers a subtree is spread over the parts in it: every mass times the same factor, every CG moved by the same distance, which is
exactly what the mass properties do with the subtree's body (massprops._with_overrides), so the sum stays the same.

Fidelity (`fidelity`). An export is read back with our own reader and compared field by field with the design it came from. Every field that
differs gets a line: a prepared sentence where the format has a rule, else its name with both values. So nothing can change without a line,
and the page shows the list before the file is saved."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import numpy as np

from . import massprops as mp
from . import model, shapes

MAX_BYTES = 20_000_000
MAX_ELEMENTS = 400_000
MAX_DEPTH = 60
MAX_PARTS = 2000
DECL = re.compile(rb"<!\s*(DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION)", re.I)


class ExchangeError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix = code, message, why, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": ""}


# ----------------------------------------------------------------------------- reading

def read_xml(data: Any, root: str, fmt: str) -> ET.Element:
    """The root element of a file whose root must be <root>; refuses everything a design file has no reason to hold."""
    if not isinstance(data, (bytes, bytearray)):
        raise ExchangeError("NOT_BYTES", f"a {fmt} file is read as bytes")
    if len(data) > MAX_BYTES:
        raise ExchangeError("TOO_LARGE", f"the file is over {MAX_BYTES // 1_000_000} MB", "a design file is far smaller", "check that it is the right file")
    data = bytes(data)
    if not data.strip():
        raise ExchangeError("EMPTY", "the file is empty", fix="save the design again in the program that wrote it")
    probe = data.replace(b"\x00", b"")                      # a UTF-16 file cannot hide a declaration
    if DECL.search(probe):
        raise ExchangeError("DECLARATION", "the file declares its own XML entities or types", "a design file never needs them; they can be used to attack a reader",
                            "open and save it in the program that wrote it")
    if probe.count(b"<") > MAX_ELEMENTS * 2:
        raise ExchangeError("TOO_MANY", f"the file has more than {MAX_ELEMENTS} elements")
    parser = ET.XMLPullParser(("start", "end"))
    top, depth, count = None, 0, 0
    try:
        for i in range(0, len(data), 65536):
            parser.feed(data[i:i + 65536])
            for ev, el in parser.read_events():
                if ev == "start":
                    if top is None:
                        top = el
                    depth += 1
                    count += 1
                    if depth > MAX_DEPTH:
                        raise ExchangeError("TOO_DEEP", f"elements are nested more than {MAX_DEPTH} deep")
                    if count > MAX_ELEMENTS:
                        raise ExchangeError("TOO_MANY", f"the file has more than {MAX_ELEMENTS} elements")
                else:
                    depth -= 1
        parser.close()
    except ExchangeError:
        raise
    except (ET.ParseError, ValueError, LookupError, UnicodeError) as exc:
        raise ExchangeError("NOT_XML", f"not a readable {fmt} file", f"{type(exc).__name__}: {str(exc)[:120]}", "save it again in the program that wrote it") from None
    if top is None or top.tag != root:
        raise ExchangeError("WRONG_ROOT", f"not a {fmt} design file", f"it starts with <{str(getattr(top, 'tag', ''))[:40]}>, not <{root}>", f"choose a {fmt} design file")
    return top


def text(el: ET.Element, tag: str, default: str = "", limit: int = 120) -> str:
    v = el.findtext(tag)
    if v is None:
        return default
    return "".join(ch if ch.isprintable() else " " for ch in v).strip()[:limit]


def number(el: ET.Element, tag: str, default: float = 0.0, lo: float = -1e7, hi: float = 1e7) -> float:
    """A number of the file in the file's unit. A missing or empty entry is the default; anything else that is no finite number in the range
    is refused: a guessed size would be a wrong rocket."""
    v = el.findtext(tag)
    if v is None or not v.strip():
        return default
    try:
        x = float(v)
    except ValueError:
        raise ExchangeError("BAD_NUMBER", f"<{tag}> of '{text(el, 'Name') or el.tag}' is not a number", f"it reads {v.strip()[:30]!r}",
                            "correct it in the program that wrote the file") from None
    if not math.isfinite(x) or not lo <= x <= hi:
        raise ExchangeError("OUT_OF_RANGE", f"<{tag}> of '{text(el, 'Name') or el.tag}' is out of range", f"it reads {v.strip()[:30]!r}; allowed {lo:g} to {hi:g}",
                            "correct it in the program that wrote the file")
    return x


def flag(el: ET.Element, tag: str, default: bool = False) -> bool:
    v = (el.findtext(tag) or "").strip().lower()
    return default if not v else v in ("1", "1.", "1.0", "true", "yes")


def fmt_num(v: float) -> str:
    """A number as written into a file: nine decimals of the file's unit at most, no exponent, no negative zero."""
    s = f"{float(v):.9f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# ----------------------------------------------------------------------------- masses per part

@dataclass
class PartMass:
    """One instance of a part as the formats weigh it: its mass and the CG from its own front."""
    mass_kg: float
    cg_m: float
    plain: bool = True                     # the geometry gives it: no override, no fillet, nothing a format could not compute


def flat_masses(rocket: dict, places: dict) -> tuple[dict[str, PartMass], dict[str, tuple[float, float]]]:
    """({part id: per-instance mass and CG with every override applied}, {assembly id: (mass, x) of a mass that belongs to no part}).

    `rocket` is normalized and resolved. The sum over all instances is massprops.structure's mass and CG."""
    out: dict[str, PartMass] = {}
    loose: dict[str, tuple[float, float]] = {}

    def agg(c: dict, parent: dict | None) -> tuple[mp.Rigid, list[str]]:
        pl = places[c["id"]]
        n = max(len(pl.instances), 1)
        x0 = float(np.mean([i[0] for i in pl.instances])) if pl.instances else 0.0
        own, _ = mp.own_body(c, pl, parent)
        kids, inside = mp.Rigid(), []
        for ch in c["children"]:
            b, ids = agg(ch, c)
            kids = kids + b
            inside += ids
        ov = c.get("overrides") or {}
        own2, _ = mp._with_overrides({**c, "overrides": {k: v for k, v in ov.items() if not (k.startswith("mass") and ov.get("mass_subtree")) and
                                                         not (k.startswith("cg") and ov.get("cg_subtree"))}}, own, mp.Rigid(), pl)
        per = PartMass(own2.m / n, float(own2.c[0]) - x0 if own2.m > 0 else mp.length_of(c) / 2, abs(own2.m - own.m) < 1e-15 and (own2.m <= 0 or abs(float(own2.c[0] - own.c[0])) < 1e-15))
        if c["type"] in ("rocket", *model.ASSEMBLY_TYPES):
            if own2.m > 0:
                loose[c["id"]] = (own2.m, float(own2.c[0]))
        else:
            out[c["id"]] = per
        inside.append(c["id"])
        tot = own2 + kids
        if ov.get("mass_kg") is not None and ov.get("mass_subtree"):
            want = ov["mass_kg"] * n
            if tot.m > 1e-12:
                f = want / tot.m
                for i in inside:
                    if i in out:
                        out[i] = PartMass(out[i].mass_kg * f, out[i].cg_m, False)
                    if i in loose:
                        loose[i] = (loose[i][0] * f, loose[i][1])
                tot = tot.scaled(f)
            elif want > 0:
                b = mp._set_mass(tot, want, c, pl)
                if c["id"] in out:
                    out[c["id"]] = PartMass(want / n, mp.length_of(c) / 2, False)
                else:
                    loose[c["id"]] = (want, float(b.c[0]))
                tot = b
        if ov.get("cg_m") is not None and ov.get("cg_subtree") and tot.m > 0:
            dx = x0 + ov["cg_m"] - float(tot.c[0])
            for i in inside:
                if i in out:
                    out[i] = PartMass(out[i].mass_kg, out[i].cg_m + dx, False)
                if i in loose:
                    loose[i] = (loose[i][0], loose[i][1] + dx)
            tot = tot.moved([dx, 0.0, 0.0])
        return tot, inside
    agg(rocket, None)
    return out, loose


# ----------------------------------------------------------------------------- shapes a format does not have

def fit_shape(prof: shapes.Profile, families: Iterable[tuple[str, tuple[float, float]]], n: int = 201) -> tuple[str, float, float]:
    """(family, parameter, largest radius difference) of the closest shape among `families` [(name, (lowest, highest parameter))], drawn the
    way a file is read back (clipped)."""
    x = np.linspace(0.0, prof.length, n)
    want = np.asarray(prof.radius(x), dtype=float)
    best = ("conical", 0.0, math.inf)
    for name, (lo, hi) in families:
        def miss(k: float, name=name) -> float:
            p = shapes.Profile(name, prof.length, prof.r_fore, prof.r_aft, k, True)
            return float(np.max(np.abs(np.asarray(p.radius(x), dtype=float) - want)))
        ks = [lo] if hi <= lo else list(np.linspace(lo, hi, 21))
        got = min(((miss(k), k) for k in ks), key=lambda t: t[0])
        if hi > lo:
            step = (hi - lo) / 20
            for _ in range(24):
                step /= 2
                got = min([got] + [(miss(k), k) for k in (got[1] - step, got[1] + step) if lo <= k <= hi], key=lambda t: t[0])
        if got[0] < best[2] - 1e-12:
            best = (name, float(got[1]), got[0])
    return best


# ----------------------------------------------------------------------------- the fidelity report

LABELS = {"name": "Name", "comment": "Notes", "hidden": "Hidden in the views", "locked": "Locked", "preset": "Parts-list preset", "appearance": "Colours and decals",
          "overrides": "Mass, CG and drag overrides", "material": "Material", "finish": "Surface finish", "position": "Position", "length_m": "Length",
          "shape": "Shape", "shape_param": "Shape parameter", "clipped": "Clipped shape", "flipped": "Turned nose cone", "filled": "Solid inside",
          "thickness_m": "Wall thickness", "outer_radius_m": "Outer radius", "inner_radius_m": "Inner radius", "aft_radius_m": "Rear radius",
          "fore_radius_m": "Front radius", "aft_shoulder": "Rear shoulder", "fore_shoulder": "Front shoulder", "motor_mount": "Motor mount",
          "cluster": "Cluster", "cluster_scale": "Cluster spacing", "cluster_rotation_rad": "Cluster rotation", "cluster_points": "Cluster pattern",
          "instance_count": "Repeat count", "instance_separation_m": "Repeat spacing", "radial_position_m": "Distance from the axis",
          "radial_direction_rad": "Direction from the axis", "angle_offset_rad": "Angle around the body", "fin_count": "Number of fins", "cross_section": "Fin cross-section",
          "airfoil": "Imported airfoil", "bevel_length_m": "Bevel of the fin edges", "cant_rad": "Cant angle", "tab": "Fin tab", "fillet_radius_m": "Fillets", "fillet_material": "Fillet material",
          "root_chord_m": "Root chord", "tip_chord_m": "Tip chord", "sweep_m": "Sweep", "span_m": "Span", "points": "Fin outline", "diameter_m": "Diameter",
          "cd": "Drag coefficient", "cd_auto": "Automatic drag coefficient", "line_count": "Lines", "line_length_m": "Line length", "line_material": "Line material",
          "deploy": "Deployment", "deploy_by_config": "Deployment per configuration", "strip_length_m": "Streamer length", "strip_width_m": "Streamer width",
          "cord_length_m": "Cord length", "packed_length_m": "Packed length", "packed_radius_m": "Packed radius", "mass_kg": "Mass", "kind": "Kind of mass",
          "separation": "Stage separation", "radius_offset": "Distance of the pod", "designer": "Designer", "revision": "Revision", "reference": "Reference length",
          "outer_diameter_m": "Button outer diameter", "inner_diameter_m": "Button neck diameter", "height_m": "Height", "base_height_m": "Button foot height",
          "flange_height_m": "Button head height", "screw_height_m": "Screw height", "addon_kind": "Kind of add-on", "width_m": "Width",
          "nose_length_m": "Nose length", "base_fraction": "Blunt share", "plate_angle_rad": "Plate angle", "frontal_area_m2": "Frontal area"}


@dataclass
class Report:
    """Lines {text, parts: [names], fields: [[component id, field]]}; one line per sentence, however many parts it is about."""
    lines: "dict[str, dict]" = field(default_factory=dict)

    def add(self, sentence: str, comp: dict | None = None, *fields: str) -> None:
        ln = self.lines.setdefault(sentence, {"text": sentence, "parts": [], "fields": []})
        if comp is not None:
            nm = comp.get("name") or comp["type"]
            if nm not in ln["parts"]:
                ln["parts"].append(nm)
            for f in fields:
                if [comp["id"], f] not in ln["fields"]:
                    ln["fields"].append([comp["id"], f])

    def named(self) -> set[tuple[str, str]]:
        return {(a, b) for ln in self.lines.values() for a, b in ln["fields"]}

    def as_list(self) -> list[dict]:
        return list(self.lines.values())


def _same(a: Any, b: Any, key: str = "") -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if key.endswith("_rad"):
            d = math.remainder(float(a) - float(b), 2 * math.pi)
            return abs(d) <= 1e-8
        return abs(a - b) <= 2e-9 + 1e-9 * max(abs(a), abs(b))
    if isinstance(a, dict) and isinstance(b, dict):
        return all(_same(a.get(k), b.get(k), k) for k in {*a, *b} if k != "source")          # where a density came from is no property of the part
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y, key) for x, y in zip(a, b))
    return a == b or (a in (None, "") and b in (None, ""))


def differences(a: dict, b: dict) -> list[str]:
    """The top-level fields of component `a` that component `b` does not have equal ("type" first when the types differ)."""
    out = ["type"] if a["type"] != b["type"] else []
    keys = {**model.COMMON, **model.FIELDS[a["type"]]}
    for k in [*keys, *(k for k in ("cluster_points", "bevel_length_m") if k in a)]:
        if k == "children":
            continue
        if k not in b:
            d = keys.get(k)
            if d is None and a.get(k) in (None, "", [], {}):
                continue
            out.append(k)
        elif not _same(a.get(k), b.get(k), k):
            out.append(k)
    return out


def _show(v: Any) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, (dict, list)):
        return "set" if v else "none"
    return str(v) if v not in (None, "") else "none"


def fidelity(rocket: dict, back: dict, origin: list[str | None], fmt: str, rules: Callable[[dict, str, dict | None], str | None], report: Report) -> Report:
    """Name every field of `rocket` (normalized, resolved) that `back` (the file read again) does not hold. `origin[i]` is the id of the part
    that made the i-th part of `back` in reading order. `rules(part, field, part read back)` gives the sentence, or None for the general one."""
    comps = {c["id"]: c for c, _ in model.walk(rocket)}
    first: dict[str, dict] = {}
    for (b, _), cid in zip(model.walk(back), origin):
        if cid is not None:
            first.setdefault(cid, b)
    for cid, a in comps.items():
        b = first.get(cid)
        if b is None:
            report.add(rules(a, "*", None) or f"{fmt} has no place for this part: it is left out", a, "*")
            continue
        named = report.named()
        for f in differences(a, b):
            if (cid, f) in named:
                continue
            lab = LABELS.get(f) or (f"Automatic {LABELS.get(f[:-5], f[:-5]).lower()}" if f.endswith("_auto") else f)
            if f.endswith("_auto") and a.get(f):
                report.add("Automatic sizes are written as the numbers they have now", a, f)
                continue
            report.add(rules(a, f, b) or f"{lab}: {_show(a.get(f))} becomes {_show(b.get(f))}", a, f)
    return report


def lost_everything(ids: set[str], report: Report) -> bool:
    return {a for a, f in report.named() if f == "*"} >= ids
