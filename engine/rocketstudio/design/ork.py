"""DES-13: OpenRocket .ork import (geometry, materials, overrides, motor configurations, recovery).

An .ork file is a zip archive holding rocket.ork (XML; OpenRocket 15.03 to 24.12), or, from older
versions, gzip-compressed or plain XML. It is read as data (PLAN 4.1): nothing of OpenRocket's code is
used. Safety (QA-02): the archive is read in memory, never extracted; at most 64 entries and 50 MB of
XML (counted while reading, so a lying size header cannot pass); a compression ratio over 200:1 is
refused; any DTD, entity or other declaration is refused before parsing; only rocket.ork (or the one
.ork/.xml entry) is read.

Every element and attribute path of the <rocket> tree has a coverage status (COVERAGE):
  used        read into the model and used in the mass, geometry or configuration
  read-only   kept in the design for a later module (aerodynamics T12, recovery T14, flight T15,
              staging T23) or for display, not used in T11's numbers
  ignored     not imported, with the reason (a decal's picture, the inside's own colour)
  unsupported an OpenRocket feature the model cannot represent; the import warns naming the field
              and the component
Paths not listed are treated as unsupported and warned the same way (RQ12; results/T11/ork_coverage.md).

Units: OpenRocket stores lengths in m, masses in kg, densities in SI for the material type, and
angles in degrees (cant, rotation, angle offsets, radial and cluster directions); angles become
radians here.
"""

from __future__ import annotations

import copy
import gzip
import hashlib
import io
import math
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from typing import Any, Callable

from . import model
from .airfoil import AirfoilError  # noqa: F401  (re-exported for callers)

MAX_XML_BYTES = 50_000_000
MAX_ARCHIVE_BYTES = 100_000_000
MAX_ENTRIES = 64
MAX_RATIO = 200.0
MAX_COMPONENTS = 5000
DECL = re.compile(rb"<!\s*(DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION)", re.I)


class OrkError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix = code, message, why, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": ""}


# ------------------------------------------------------------------------------------------- reading

def read_xml_bytes(data: bytes) -> bytes:
    """The rocket XML of an .ork file (zip, gzip or plain), with every size limit applied."""
    if not isinstance(data, (bytes, bytearray)):
        raise OrkError("ORK_NOT_BYTES", "an .ork file is read as bytes")
    if len(data) > MAX_ARCHIVE_BYTES:
        raise OrkError("ORK_TOO_LARGE", f"file over {MAX_ARCHIVE_BYTES // 1_000_000} MB")
    if data[:2] == b"PK":
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
            infos = zf.infolist()
        except (zipfile.BadZipFile, ValueError, OSError, EOFError, NotImplementedError, zlib.error) as e:
            raise OrkError("ORK_BAD_ZIP", f"not a readable zip archive ({type(e).__name__})") from None
        if len(infos) > MAX_ENTRIES:
            raise OrkError("ORK_TOO_MANY_ENTRIES", f"{len(infos)} entries in the archive (at most {MAX_ENTRIES})")
        names = [i.filename for i in infos]
        pick = [i for i in infos if i.filename == "rocket.ork"]
        if not pick:
            pick = [i for i in infos if i.filename.lower().endswith((".ork", ".xml")) and "/" not in i.filename.strip("/")]
        if len(pick) != 1:
            raise OrkError("ORK_NO_ROCKET", "the archive has no rocket.ork", why=f"entries: {names[:5]}")
        info = pick[0]
        if info.file_size > MAX_XML_BYTES:
            raise OrkError("ORK_TOO_LARGE", "rocket.ork over 50 MB")
        if info.compress_size > 0 and info.file_size / info.compress_size > MAX_RATIO:
            raise OrkError("ORK_ZIP_BOMB", "compression ratio over 200:1 refused")
        try:
            with zf.open(info) as f:
                out = f.read(MAX_XML_BYTES + 1)
        except (zipfile.BadZipFile, ValueError, OSError, EOFError, NotImplementedError, RuntimeError, zlib.error) as e:
            raise OrkError("ORK_BAD_ZIP", f"rocket.ork cannot be read ({type(e).__name__})") from None
        if len(out) > MAX_XML_BYTES:
            raise OrkError("ORK_TOO_LARGE", "rocket.ork over 50 MB")
        if info.compress_size > 0 and len(out) / max(info.compress_size, 1) > MAX_RATIO:
            raise OrkError("ORK_ZIP_BOMB", "compression ratio over 200:1 refused")
        return out
    if data[:2] == b"\x1f\x8b":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as g:
                out = g.read(MAX_XML_BYTES + 1)
        except (OSError, EOFError, ValueError, zlib.error) as e:
            raise OrkError("ORK_BAD_GZIP", f"not a readable gzip file ({type(e).__name__})") from None
        if len(out) > MAX_XML_BYTES:
            raise OrkError("ORK_TOO_LARGE", "rocket XML over 50 MB")
        if len(out) / max(len(data), 1) > MAX_RATIO:
            raise OrkError("ORK_ZIP_BOMB", "compression ratio over 200:1 refused")
        return bytes(out)
    if data.lstrip()[:1] == b"<":
        return bytes(data)
    raise OrkError("ORK_NOT_ORK", "not an OpenRocket file (zip, gzip or XML expected)")


def parse_xml(xml: bytes) -> ET.Element:
    if DECL.search(xml):
        raise OrkError("ORK_DTD", "the file declares a DTD or entities, which are refused",
                       fix="OpenRocket never writes them; re-save the file from OpenRocket")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise OrkError("ORK_BAD_XML", f"the XML does not parse ({str(e)[:80]})") from None
    if root.tag != "openrocket":
        raise OrkError("ORK_NOT_ORK", f"the XML root is <{root.tag[:40]}>, not <openrocket>")
    if root.find("rocket") is None:
        raise OrkError("ORK_NO_ROCKET", "the file has no <rocket>")
    return root


# ------------------------------------------------------------------------------------------- coverage

ORK_TYPES = {
    "stage": "stage", "parallelstage": "booster", "podset": "pod_set", "nosecone": "nose_cone", "bodytube": "body_tube",
    "transition": "transition", "innertube": "inner_tube", "tubecoupler": "tube_coupler", "centeringring": "centering_ring",
    "bulkhead": "bulkhead", "engineblock": "engine_block", "launchlug": "launch_lug", "railbutton": "rail_button",
    "trapezoidfinset": "trapezoid_fins", "ellipticalfinset": "elliptical_fins", "freeformfinset": "freeform_fins",
    "tubefinset": "tube_fins", "parachute": "parachute", "streamer": "streamer", "shockcord": "shock_cord",
    "masscomponent": "mass_component",
}

U, R, I, X = "used", "read-only", "ignored", "unsupported"
_COMMON = {"name": (U, "component name"), "id": (U, "component id (kept, links motors and deployments)"),
           "comment": (R, "kept as the component's comment"), "appearance": (R, "paint colour and opacity, for the views (T24)"),
           "insideappearance": (I, "only the outside's colour is kept"), "finish": (R, "surface finish: T12 roughness"),
           "material": (U, "material name, type and density"), "material@type": (U, "material type"),
           "material@density": (U, "material density (SI for the type)"), "material@group": (I, "OpenRocket's material group label"),
           "overridemass": (U, "mass override"), "overridesubcomponentsmass": (U, "mass override covers the subtree"),
           "overridecg": (U, "CG override"), "overridesubcomponentscg": (U, "CG override covers the subtree"),
           "overridecd": (R, "CD override: T12"), "overridesubcomponentscd": (R, "CD override covers the subtree: T12"),
           "preset": (R, "preset reference kept (manufacturer, part number)"),
           "preset@manufacturer": (R, "preset manufacturer"), "preset@partno": (R, "preset part number"),
           "preset@digest": (I, "OpenRocket's internal preset digest"), "preset@type": (R, "preset type"),
           "axialoffset": (U, "axial position"), "axialoffset@method": (U, "axial position method"),
           "position": (I, "legacy copy of axialoffset (OpenRocket writes both)"), "position@type": (I, "legacy copy of axialoffset"),
           "radialposition": (U, "radial position of an inner part"), "radialdirection": (U, "radial direction (degrees)"),
           "instancecount": (U, "number of instances"), "instanceseparation": (U, "spacing of instances"),
           "angleoffset": (U, "angle offset (degrees)"), "angleoffset@method": (R, "angle offset method"),
           "radiusoffset": (U, "radial offset"), "radiusoffset@method": (U, "radial offset method"),
           "rotation": (R, "fin set rotation (degrees); equal to angleoffset in 24.12 files"),
           "packedlength": (U, "packed length (with an automatic radius: the packed volume is kept)"),
           "packedradius": (U, "packed radius (auto: the inside of the parent)"), "length": (U, "length"),
           "thickness": (U, "wall or fin thickness"), "filled": (U, "solid part")}
_SHOULDER = {f"{e}shoulder{k}": (U, f"{e} shoulder {k}") for e in ("fore", "aft") for k in ("radius", "length", "thickness", "capped")}
_MOTOR = {"motormount": (U, "motor mount"), "motormount/ignitionevent": (R, "ignition event: T15"),
          "motormount/ignitiondelay": (R, "ignition delay: T15"), "motormount/overhang": (U, "motor overhang"),
          "motormount/motor": (U, "motor per configuration"), "motormount/motor@configid": (U, "configuration id"),
          "motormount/motor/type": (R, "motor type (single-use, reload, hybrid)"),
          "motormount/motor/manufacturer": (U, "motor manufacturer"), "motormount/motor/digest": (R, "OpenRocket's curve digest"),
          "motormount/motor/designation": (U, "motor designation"), "motormount/motor/diameter": (U, "motor diameter"),
          "motormount/motor/length": (U, "motor length"), "motormount/motor/delay": (U, "ejection delay"),
          "motormount/ignitionconfiguration": (R, "ignition per configuration: T15"),
          "motormount/ignitionconfiguration@configid": (R, "configuration id"),
          "motormount/ignitionconfiguration/ignitionevent": (R, "ignition event: T15"),
          "motormount/ignitionconfiguration/ignitiondelay": (R, "ignition delay: T15")}
_FIN = {"fincount": (U, "number of fins"), "cant": (U, "cant angle (degrees)"), "crosssection": (U, "cross-section"),
        "filletradius": (U, "fillet radius"), "filletmaterial": (U, "fillet material"), "filletmaterial@type": (U, "fillet material type"),
        "filletmaterial@density": (U, "fillet material density"), "filletmaterial@group": (I, "OpenRocket's material group label"),
        "tabheight": (U, "fin tab height"), "tablength": (U, "fin tab length"), "tabposition": (U, "fin tab position"),
        "tabposition@relativeto": (U, "fin tab position reference"), "tabposition@method": (U, "fin tab position method"),
        "rootchord": (U, "root chord"), "tipchord": (U, "tip chord"), "sweeplength": (U, "sweep length"), "height": (U, "span"),
        "finpoints": (U, "freeform fin points"), "finpoints/point": (U, "freeform fin point"),
        "finpoints/point@x": (U, "point x"), "finpoints/point@y": (U, "point y"), "sweepangle": (R, "sweep angle (follows the length)")}
_DEPLOY = {"deployevent": (U, "deployment event (T14 recovery events)"), "deployaltitude": (U, "deployment altitude (T14)"),
           "deploydelay": (U, "deployment delay (T14)"), "deploymentconfiguration": (U, "deployment per configuration (T14)"),
           "deploymentconfiguration@configid": (U, "configuration id"),
           "deploymentconfiguration/deployevent": (U, "deployment event per configuration"),
           "deploymentconfiguration/deployaltitude": (U, "deployment altitude per configuration"),
           "deploymentconfiguration/deploydelay": (U, "deployment delay per configuration"),
           "cd": (U, "drag coefficient (auto: 0.8 parachute, correlation streamer; T14)")}
_SEP = {"separationevent": (U, "separation event (T23)"), "separationdelay": (U, "separation delay (T23)"),
        "separationaltitude": (I, "separation altitude: a stage that drops off at a height is not flown (T23)"),
        "separationconfiguration": (U, "separation per configuration (T23)"),
        "separationconfiguration@configid": (U, "configuration id"),
        "separationconfiguration/separationevent": (U, "separation event per configuration (T23)"),
        "separationconfiguration/separationdelay": (U, "separation delay per configuration (T23)"),
        "separationconfiguration/separationaltitude": (I, "separation altitude per configuration: not flown (T23)")}

PER_TYPE: dict[str, dict] = {
    "rocket": {"designer": (R, "designer"), "designtype": (R, "design type"), "revision": (R, "revision"),
               "referencetype": (U, "reference length type"), "customreference": (U, "custom reference length"),
               "motorconfiguration": (U, "flight configuration"), "motorconfiguration@configid": (U, "configuration id"),
               "motorconfiguration@default": (U, "default configuration"), "motorconfiguration/name": (U, "configuration name"),
               "motorconfiguration/stage": (U, "stage active in the configuration"),
               "motorconfiguration/stage@number": (U, "stage number"), "motorconfiguration/stage@active": (U, "stage active"),
               "kitname": (R, "kit name"), "manufacturer": (R, "kit manufacturer"),
               "flightconfiguration": (U, "flight configuration (newer name)")},
    "stage": dict(_SEP),
    "parallelstage": dict(_SEP),
    "podset": {},
    "nosecone": {"shape": (U, "shape"), "shapeparameter": (U, "shape parameter"), "shapeclipped": (U, "clipped profile"),
                 "aftradius": (U, "base radius (auto or value)"), "isflipped": (U, "nose cone used as a tail cone"),
                 "foreradius": (U, "fore radius (flipped)"), **_SHOULDER},
    "transition": {"shape": (U, "shape"), "shapeparameter": (U, "shape parameter"), "shapeclipped": (U, "clipped profile"),
                   "foreradius": (U, "fore radius (auto or value)"), "aftradius": (U, "aft radius (auto or value)"), **_SHOULDER},
    "bodytube": {"radius": (U, "outer radius (auto or value)"), **_MOTOR},
    "innertube": {"outerradius": (U, "outer radius"), "clusterconfiguration": (U, "cluster layout"),
                  "clusterscale": (U, "cluster spacing scale"), "clusterrotation": (U, "cluster rotation (degrees)"), **_MOTOR},
    "tubecoupler": {"outerradius": (U, "outer radius (auto or value)")},
    "centeringring": {"outerradius": (U, "outer radius (auto or value)"), "innerradius": (U, "inner radius (auto or value)")},
    "bulkhead": {"outerradius": (U, "outer radius (auto or value)")},
    "engineblock": {"outerradius": (U, "outer radius (auto or value)")},
    "launchlug": {"radius": (U, "outer radius")},
    "railbutton": {"outerdiameter": (U, "outer diameter"), "innerdiameter": (U, "inner diameter"), "height": (U, "height"),
                   "baseheight": (U, "base height"), "flangeheight": (U, "flange height"), "screwheight": (U, "screw height"),
                   "screwmass": (U, "screw mass"), "nutmass": (U, "nut mass")},
    "trapezoidfinset": dict(_FIN), "ellipticalfinset": dict(_FIN), "freeformfinset": dict(_FIN),
    "tubefinset": {"fincount": (U, "number of tubes"), "radius": (U, "tube outer radius (auto or value)")},
    "parachute": {"diameter": (U, "canopy diameter"), "linecount": (U, "number of lines"), "linelength": (U, "line length"),
                  "linematerial": (U, "line material"), "linematerial@type": (U, "line material type"),
                  "linematerial@density": (U, "line material density"), "linematerial@group": (I, "OpenRocket's group label"),
                  "spillholediameter": (X, "spill hole (not in the model; canopy counted full)"), **_DEPLOY},
    "streamer": {"striplength": (U, "strip length"), "stripwidth": (U, "strip width"), **_DEPLOY},
    "shockcord": {"cordlength": (U, "cord length")},
    "masscomponent": {"mass": (U, "mass"), "masscomponenttype": (R, "kind of mass component")},
}
ROCKET_LEVEL = ("axialoffset", "axialoffset@method", "position", "position@type")


def status(ork_tag: str, path: str) -> tuple[str, str]:
    """Coverage status of a path inside one component (path relative to the component element)."""
    table = {**_COMMON, **PER_TYPE.get(ork_tag, {})}
    if path in table:
        return table[path]
    head = path.split("/")[0].split("@")[0]
    if head == "appearance":
        return (R, "paint colour and opacity, for the views (T24)") if "/paint" in path else \
            (I, "a decal's picture is not imported: add it again under Appearance")
    if head == "insideappearance":
        return (I, "only the outside's colour is kept")
    return (X, "not read by the importer")


def iter_paths(rocket: ET.Element):
    """Yield (ork component tag, path within the component, component name) for every element and attribute."""
    def comp(el: ET.Element, tag: str):
        name = (el.findtext("name") or tag).strip()
        for ch in el:
            if ch.tag == "subcomponents":
                for sub in ch:
                    yield from comp(sub, sub.tag)
                continue
            yield from sub_paths(tag, ch, ch.tag, name)

    def sub_paths(tag, el, path, name):
        yield tag, path, name
        for a in el.attrib:
            yield tag, f"{path}@{a}", name
        if path.split("/")[0] in ("appearance", "insideappearance"):
            return
        for g in el:
            yield from sub_paths(tag, g, f"{path}/{g.tag}", name)

    yield from comp(rocket, "rocket")


def coverage_table() -> dict[str, dict[str, str]]:
    """Every path the importer knows, '<ork tag>/<path>' -> {status, why}."""
    out = {}
    for tag in ("rocket", *[t for t in ORK_TYPES]):
        for p, (s, why) in {**_COMMON, **PER_TYPE.get(tag, {})}.items():
            out[f"{tag}/{p}"] = {"status": s, "why": why}
    return out


# ------------------------------------------------------------------------------------------- values

def _txt(el: ET.Element, tag: str) -> str | None:
    v = el.findtext(tag)
    return v.strip() if v is not None else None


def _f(el: ET.Element, tag: str, default: float | None = None, lo: float = -1e6, hi: float = 1e6) -> float | None:
    v = _txt(el, tag)
    if v is None or v == "" or v.lower().startswith("auto"):
        if v and v.lower().startswith("auto") and len(v.split()) == 2:
            try:
                x = float(v.split()[1])
                return x if math.isfinite(x) and lo <= x <= hi else default
            except ValueError:
                return default
        return default
    try:
        x = float(v)
    except ValueError:
        return default
    return x if math.isfinite(x) and lo <= x <= hi else default


def _auto(el: ET.Element, tag: str) -> bool:
    v = _txt(el, tag)
    return bool(v) and v.lower().startswith("auto")


def _b(el: ET.Element, tag: str, default: bool = False) -> bool:
    v = _txt(el, tag)
    return default if v is None else v.lower() == "true"


def _deg(el: ET.Element, tag: str) -> float:
    return math.radians(_f(el, tag, 0.0, -1e5, 1e5) or 0.0)


def _material(el: ET.Element | None, default_type: str = "bulk") -> dict:
    if el is None:
        return {"name": "", "type": default_type, "density": 0.0, "source": ""}
    try:
        d = float(el.get("density", "0"))
    except ValueError:
        d = 0.0
    if not math.isfinite(d) or d < 0 or d > 1e6:
        d = 0.0
    typ = (el.get("type") or default_type).lower()
    if typ not in ("bulk", "surface", "line"):
        typ = default_type
    return {"name": (el.text or "").strip()[:120], "type": typ, "density": d, "source": "imported from .ork"}


def _position(el: ET.Element, default: str = "top") -> dict:
    a = el.find("axialoffset")
    if a is None:
        a = el.find("position")
        meth = (a.get("type") if a is not None else None) or default
    else:
        meth = a.get("method") or default
    meth = meth.lower()
    if meth not in model.POSITION_METHODS:
        meth = default
    try:
        off = float((a.text or "0").strip()) if a is not None else 0.0
    except ValueError:
        off = 0.0
    if not math.isfinite(off) or abs(off) > 1e4:
        off = 0.0
    return {"method": meth, "offset": off}


def _overrides(el: ET.Element) -> dict:
    o = {"mass_kg": _f(el, "overridemass", None, 0.0, 1e6), "mass_subtree": _b(el, "overridesubcomponentsmass"),
         "cg_m": _f(el, "overridecg", None, -1e4, 1e4), "cg_subtree": _b(el, "overridesubcomponentscg"),
         "cd": _f(el, "overridecd", None, 0.0, 1e3), "cd_subtree": _b(el, "overridesubcomponentscd")}
    return o


def _count(el: ET.Element, tag: str, default: int = 1, hi: int = 64) -> int:
    v = _f(el, tag, None, 0, 1e6)
    if v is None:
        return default
    return int(min(max(round(v), 1), hi))


def _shoulder(el: ET.Element, end: str) -> dict:
    return {"radius": _f(el, f"{end}shoulderradius", 0.0, 0, 100) or 0.0, "length": _f(el, f"{end}shoulderlength", 0.0, 0, 100) or 0.0,
            "thickness": _f(el, f"{end}shoulderthickness", 0.0, 0, 100) or 0.0, "capped": _b(el, f"{end}shouldercapped")}


def _deploy(el: ET.Element) -> dict:
    ev = (_txt(el, "deployevent") or "ejection").lower()
    return {"event": ev if ev in model.DEPLOY_EVENTS else "ejection", "altitude_m": _f(el, "deployaltitude", 200.0, -1e5, 1e6),
            "delay_s": _f(el, "deploydelay", 0.0, 0.0, 1e4)}


SHAPE_MAP = {"conical": "conical", "ogive": "ogive", "ellipsoid": "ellipsoid", "power": "power", "parabolic": "parabolic",
             "haack": "haack"}
CROSS_MAP = {"square": "square", "rounded": "rounded", "airfoil": "airfoil"}


# ------------------------------------------------------------------------------------------- import

class _Ctx:
    def __init__(self):
        self.warnings: list[str] = []
        self.count = 0
        self.mounts: dict[str, dict] = {}      # component id -> {configid: motor}
        self.counts = {"geometry": 0, "materials": 0, "overrides": 0, "motor_configs": 0, "recovery": 0}

    def warn(self, msg: str):
        if msg not in self.warnings and len(self.warnings) < 500:
            self.warnings.append(msg)


def _component(el: ET.Element, ctx: _Ctx) -> dict | None:
    ctx.count += 1
    if ctx.count > MAX_COMPONENTS:
        raise OrkError("ORK_TOO_MANY", f"more than {MAX_COMPONENTS} components")
    tag = el.tag
    t = ORK_TYPES.get(tag)
    name = (_txt(el, "name") or tag)[:120]
    if t is None:
        ctx.warn(f"component <{tag[:40]}> '{name}' is not supported and was skipped (with anything inside it)")
        return None
    cid = (_txt(el, "id") or model.new_id())[:64]
    c: dict[str, Any] = {"id": cid, "type": t, "name": name, "comment": (_txt(el, "comment") or "")[:2000]}
    ov = _overrides(el)
    c["overrides"] = ov
    if any(ov[k] is not None for k in ("mass_kg", "cg_m", "cd")):
        ctx.counts["overrides"] += 1
    pr = el.find("preset")
    if pr is not None:
        c["preset"] = {"manufacturer": (pr.get("manufacturer") or "")[:80], "part_no": (pr.get("partno") or "")[:80],
                       "type": (pr.get("type") or "")[:40]}
    mat = el.find("material")
    if mat is not None:
        c["material"] = _material(mat, {"parachute": "surface", "streamer": "surface", "shock_cord": "line"}.get(t, "bulk"))
        ctx.counts["materials"] += 1
    if el.findtext("finish"):
        c["finish"] = _txt(el, "finish")[:20]
    paint = el.find("appearance/paint")
    if paint is not None:                                        # DES-08 (T24): the colour of the views; never a number of a result
        rgba = [_channel(paint.get(k), d) for k, d in (("red", 0), ("green", 0), ("blue", 0), ("alpha", 255))]
        c["appearance"] = {"color": "#{:02x}{:02x}{:02x}".format(*rgba[:3]), "opacity": round(rgba[3] / 255.0, 3)}
    if t not in ("stage",) and t not in model.BODY_TYPES:
        c["position"] = _position(el, "bottom" if t.endswith("_fins") else "top")
    if t in ("stage", "booster"):
        def sep(x: ET.Element) -> dict:
            return {"event": (_txt(x, "separationevent") or "upperignition")[:30], "delay_s": _f(x, "separationdelay", 0.0, 0, 1e4)}
        c["separation"] = own = sep(el)
        by = {(x.get("configid") or "")[:64]: sep(x) for x in el.findall("separationconfiguration")}
        by = {k: v for k, v in by.items() if k and v != own}                    # T23: only a configuration that differs is kept
        if by:
            c["separation"] = {**own, "by_config": by}
    if t in ("booster", "pod_set"):
        c["instance_count"] = _count(el, "instancecount", 1)
        ro = el.find("radiusoffset")
        meth = (ro.get("method") if ro is not None else "surface") or "surface"
        c["radius_offset"] = {"method": meth if meth in model.RADIUS_METHODS else "surface", "value_m": _f(el, "radiusoffset", 0.0) or 0.0}
        c["angle_offset_rad"] = _deg(el, "angleoffset")
    if t == "nose_cone":
        _shape(el, c, ctx)
        c["length_m"] = _f(el, "length", 0.0, 0, 100) or 0.0
        c["thickness_m"] = _f(el, "thickness", 0.0, 0, 100) or 0.0
        c["flipped"] = _b(el, "isflipped")
        tag_r = "foreradius" if c["flipped"] and el.find("foreradius") is not None and el.find("aftradius") is None else "aftradius"
        c["aft_radius_m"] = _f(el, tag_r, 0.0, 0, 100) or 0.0
        c["aft_radius_auto"] = _auto(el, tag_r)
        c["aft_shoulder"] = _shoulder(el, "aft") if not c["flipped"] or el.find("aftshoulderlength") is not None else _shoulder(el, "fore")
        c["filled"] = _b(el, "filled") or (_txt(el, "thickness") or "").lower() == "filled"
        ctx.counts["geometry"] += 1
    elif t == "transition":
        _shape(el, c, ctx)
        c["length_m"] = _f(el, "length", 0.0, 0, 100) or 0.0
        c["thickness_m"] = _f(el, "thickness", 0.0, 0, 100) or 0.0
        for end in ("fore", "aft"):
            c[f"{end}_radius_m"] = _f(el, f"{end}radius", 0.0, 0, 100) or 0.0
            c[f"{end}_radius_auto"] = _auto(el, f"{end}radius")
            c[f"{end}_shoulder"] = _shoulder(el, end)
        c["filled"] = _b(el, "filled") or (_txt(el, "thickness") or "").lower() == "filled"
        ctx.counts["geometry"] += 1
    elif t == "body_tube":
        c["length_m"] = _f(el, "length", 0.0, 0, 1000) or 0.0
        c["thickness_m"] = _f(el, "thickness", 0.0, 0, 100) or 0.0
        c["outer_radius_m"] = _f(el, "radius", 0.0, 0, 100) or 0.0
        c["outer_radius_auto"] = _auto(el, "radius")
        c["filled"] = _b(el, "filled") or (_txt(el, "thickness") or "").lower() == "filled"
        ctx.counts["geometry"] += 1
    elif t in ("inner_tube", "tube_coupler", "centering_ring", "bulkhead", "engine_block", "launch_lug", "rail_button"):
        c["instance_count"] = _count(el, "instancecount", 1)
        c["instance_separation_m"] = _f(el, "instanceseparation", 0.0, -100, 100) or 0.0
        c["radial_position_m"] = _f(el, "radialposition", 0.0, 0, 100) or 0.0
        c["radial_direction_rad"] = _deg(el, "radialdirection")
        if t == "rail_button":
            for k, tg in (("outer_diameter_m", "outerdiameter"), ("inner_diameter_m", "innerdiameter"), ("height_m", "height"),
                          ("base_height_m", "baseheight"), ("flange_height_m", "flangeheight"), ("screw_height_m", "screwheight")):
                c[k] = _f(el, tg, 0.0, 0, 10) or 0.0
            c["angle_offset_rad"] = _deg(el, "angleoffset")
        else:
            c["length_m"] = _f(el, "length", 0.0, 0, 100) or 0.0
            rt = "radius" if t == "launch_lug" else "outerradius"
            c["outer_radius_m"] = _f(el, rt, 0.0, 0, 100) or 0.0
            if t in ("tube_coupler", "centering_ring", "bulkhead", "engine_block"):
                c["outer_radius_auto"] = _auto(el, rt)
            if t in ("inner_tube", "tube_coupler", "engine_block", "launch_lug"):
                c["thickness_m"] = _f(el, "thickness", 0.0, 0, 100) or 0.0
            if t == "centering_ring":
                c["inner_radius_m"] = _f(el, "innerradius", 0.0, 0, 100) or 0.0
                c["inner_radius_auto"] = _auto(el, "innerradius")
            if t == "launch_lug":
                c["angle_offset_rad"] = _deg(el, "angleoffset")
            if t == "inner_tube":
                cl = (_txt(el, "clusterconfiguration") or "single").lower()
                if cl not in model.CLUSTERS or cl == "custom":
                    ctx.warn(f"'{name}': cluster layout '{cl[:20]}' is not supported; read as a single tube")
                    cl = "single"
                c["cluster"] = cl
                c["cluster_scale"] = _f(el, "clusterscale", 1.0, 0.01, 100) or 1.0
                c["cluster_rotation_rad"] = _deg(el, "clusterrotation")
        ctx.counts["geometry"] += 1
    elif t in ("trapezoid_fins", "elliptical_fins", "freeform_fins"):
        c["fin_count"] = _count(el, "fincount", _count(el, "instancecount", 3))
        c["thickness_m"] = _f(el, "thickness", 0.0, 0, 10) or 0.0
        cs = (_txt(el, "crosssection") or "square").lower()
        c["cross_section"] = CROSS_MAP.get(cs, "square")
        c["cant_rad"] = _deg(el, "cant")
        c["angle_offset_rad"] = _deg(el, "angleoffset") if el.find("angleoffset") is not None else _deg(el, "rotation")
        c["fillet_radius_m"] = _f(el, "filletradius", 0.0, 0, 10) or 0.0
        fm = el.find("filletmaterial")
        if fm is not None:
            c["fillet_material"] = _material(fm)
        th, tl = _f(el, "tabheight", 0.0, 0, 10) or 0.0, _f(el, "tablength", 0.0, 0, 10) or 0.0
        tp = el.find("tabposition")
        rel = ((tp.get("relativeto") or tp.get("method")) if tp is not None else "center") or "center"
        meth = {"front": "top", "top": "top", "center": "middle", "middle": "middle", "end": "bottom", "bottom": "bottom"}.get(rel.lower(), "middle")
        c["tab"] = {"height": th, "length": tl, "position": {"method": meth, "offset": _f(el, "tabposition", 0.0, -10, 10) or 0.0}}
        if t == "trapezoid_fins":
            c["root_chord_m"] = _f(el, "rootchord", 0.0, 0, 100) or 0.0
            c["tip_chord_m"] = _f(el, "tipchord", 0.0, 0, 100) or 0.0
            c["sweep_m"] = _f(el, "sweeplength", 0.0, -100, 100) or 0.0
            c["span_m"] = _f(el, "height", 0.0, 0, 100) or 0.0
        elif t == "elliptical_fins":
            c["root_chord_m"] = _f(el, "rootchord", 0.0, 0, 100) or 0.0
            c["span_m"] = _f(el, "height", 0.0, 0, 100) or 0.0
        else:
            pts = []
            fp = el.find("finpoints")
            for p in (fp if fp is not None else []):
                try:
                    x, y = float(p.get("x", "nan")), float(p.get("y", "nan"))
                except ValueError:
                    continue
                if math.isfinite(x) and math.isfinite(y) and abs(x) < 100 and abs(y) < 100:
                    pts.append([x, y])
                if len(pts) > 2000:
                    break
            if len(pts) < 3:
                raise OrkError("ORK_BAD_FIN", f"freeform fin '{name}' has fewer than 3 valid points")
            c["points"] = pts
        ctx.counts["geometry"] += 1
    elif t == "tube_fins":
        c["fin_count"] = _count(el, "fincount", _count(el, "instancecount", 6))
        c["length_m"] = _f(el, "length", 0.0, 0, 100) or 0.0
        c["thickness_m"] = _f(el, "thickness", 0.0, 0, 100) or 0.0
        c["outer_radius_m"] = _f(el, "radius", 0.0, 0, 100) or 0.0
        c["outer_radius_auto"] = _auto(el, "radius")
        c["angle_offset_rad"] = _deg(el, "angleoffset")
        ctx.counts["geometry"] += 1
    elif t in model.PACKED_TYPES:
        c["packed_length_m"] = _f(el, "packedlength", 0.0, 0, 100) or 0.0
        c["packed_radius_m"] = _f(el, "packedradius", 0.0, 0, 100) or 0.0
        c["packed_radius_auto"] = _auto(el, "packedradius")
        c["radial_position_m"] = _f(el, "radialposition", 0.0, 0, 100) or 0.0
        c["radial_direction_rad"] = _deg(el, "radialdirection")
        if t == "mass_component":
            c["mass_kg"] = _f(el, "mass", 0.0, 0, 1e5) or 0.0
            k = (_txt(el, "masscomponenttype") or "masscomponent").lower()
            c["kind"] = k if k in model.MASS_KINDS else "masscomponent"
        elif t == "shock_cord":
            c["cord_length_m"] = _f(el, "cordlength", 0.0, 0, 1e4) or 0.0
        else:
            if t == "parachute":
                c["diameter_m"] = _f(el, "diameter", 0.0, 0, 1e3) or 0.0
                c["line_count"] = int(min(max(_f(el, "linecount", 0, 0, 64) or 0, 0), 64))
                c["line_length_m"] = _f(el, "linelength", 0.0, 0, 1e3) or 0.0
                c["line_material"] = _material(el.find("linematerial"), "line")
            else:
                c["strip_length_m"] = _f(el, "striplength", 0.0, 0, 1e3) or 0.0
                c["strip_width_m"] = _f(el, "stripwidth", 0.0, 0, 1e3) or 0.0
            c["cd"] = _f(el, "cd", 0.8 if t == "parachute" else 0.0, 0, 100)
            c["cd_auto"] = _auto(el, "cd") or _txt(el, "cd") is None
            c["deploy"] = _deploy(el)
            byc = {}
            for dc in el.findall("deploymentconfiguration"):
                cfg = (dc.get("configid") or "")[:64]
                if cfg:
                    byc[cfg] = _deploy(dc)
            c["deploy_by_config"] = byc
            ctx.counts["recovery"] += 1
        ctx.counts["geometry"] += 1
    mm = el.find("motormount")
    if mm is not None and t in ("body_tube", "inner_tube"):
        motors = {}
        ign = {}
        for ic in mm.findall("ignitionconfiguration"):
            ign[(ic.get("configid") or "")[:64]] = {"event": (_txt(ic, "ignitionevent") or "automatic")[:20],
                                                   "delay_s": _f(ic, "ignitiondelay", 0.0, 0, 1e4)}
        for m in mm.findall("motor"):
            cfg = (m.get("configid") or "")[:64]
            if not cfg:
                continue
            delay = (_txt(m, "delay") or "").lower()
            try:
                dv: Any = float(delay)
                if not math.isfinite(dv) or dv < 0 or dv > 1e3:
                    dv = None
            except ValueError:
                dv = "plugged" if delay in ("none", "plugged") else None
            motors[cfg] = {"designation": (_txt(m, "designation") or "")[:64], "manufacturer": (_txt(m, "manufacturer") or "")[:64],
                           "digest": (_txt(m, "digest") or "")[:64], "type": (_txt(m, "type") or "")[:20],
                           "diameter_m": _f(m, "diameter", 0.0, 0, 10), "length_m": _f(m, "length", 0.0, 0, 100),
                           "delay": dv, "ignition": ign.get(cfg)}
            ctx.counts["motor_configs"] += 1
        c["motor_mount"] = {"overhang_m": _f(mm, "overhang", 0.0, -100, 100) or 0.0,
                            "ignition_event": (_txt(mm, "ignitionevent") or "automatic")[:20],
                            "ignition_delay_s": _f(mm, "ignitiondelay", 0.0, 0, 1e4) or 0.0, "motors": motors}
    # unsupported or unknown fields of this component, warned by name (K1)
    for p in _own_paths(el):
        s, why = status(tag, p)
        if s == X:
            ctx.warn(f"'{name}' ({tag}): field '{p}' is not supported ({why}); it was not imported")
    kids = []
    sc = el.find("subcomponents")
    for sub in (sc if sc is not None else []):
        k = _component(sub, ctx)
        if k is not None:
            kids.append(k)
    c["children"] = kids
    return c


def _channel(v: str | None, default: int) -> int:
    """One colour channel 0 to 255; anything else is the default."""
    try:
        return max(0, min(255, int(float(v)))) if v is not None else default
    except (ValueError, OverflowError):
        return default


def _own_paths(el: ET.Element):
    for ch in el:
        if ch.tag == "subcomponents":
            continue
        stack = [(ch, ch.tag)]
        while stack:
            e, p = stack.pop()
            yield p
            for a in e.attrib:
                yield f"{p}@{a}"
            if p.split("/")[0] in ("appearance", "insideappearance"):
                continue
            for g in e:
                stack.append((g, f"{p}/{g.tag}"))


def _shape(el: ET.Element, c: dict, ctx: _Ctx) -> None:
    sh = (_txt(el, "shape") or "conical").lower()
    if sh not in SHAPE_MAP:
        ctx.warn(f"'{c['name']}': shape '{sh[:20]}' is not supported; read as conical")
        sh = "conical"
    c["shape"] = SHAPE_MAP[sh]
    from .shapes import DEFAULT_PARAM, PARAM_RANGE
    k = _f(el, "shapeparameter", DEFAULT_PARAM[c["shape"]], -10, 10)
    lo, hi = PARAM_RANGE[c["shape"]]
    c["shape_param"] = min(max(k if k is not None else DEFAULT_PARAM[c["shape"]], lo), hi)
    c["clipped"] = _b(el, "shapeclipped", True)


def import_ork(data: bytes, filename: str = "", lookup: Callable[[str, str], dict | None] | None = None) -> dict:
    """DES-13: an .ork file as a design {schema, rocket, configurations, source, warnings, counts}.

    `lookup(manufacturer, designation)` finds a motor in the local library (T10); motors it does not
    find stay in the design by name and are warned (the configuration keeps them)."""
    xml = read_xml_bytes(data)
    root = parse_xml(xml)
    rk = root.find("rocket")
    ctx = _Ctx()
    rocket: dict[str, Any] = {"id": (_txt(rk, "id") or model.new_id())[:64], "type": "rocket",
                              "name": (_txt(rk, "name") or "Rocket")[:120], "comment": (_txt(rk, "comment") or "")[:4000],
                              "designer": (_txt(rk, "designer") or "")[:120], "revision": (_txt(rk, "revision") or "")[:120]}
    ref = (_txt(rk, "referencetype") or "maximum").lower()
    rocket["reference"] = {"type": ref if ref in ("maximum", "nosecone", "custom") else "maximum",
                           "length_m": _f(rk, "customreference", 0.0, 0, 100) or 0.0}
    for p in _own_paths(rk):
        s, why = status("rocket", p)
        if s == X:
            ctx.warn(f"rocket '{rocket['name']}': field '{p}' is not supported ({why}); it was not imported")
    stages = []
    sc = rk.find("subcomponents")
    for st in (sc if sc is not None else []):
        if st.tag != "stage":
            ctx.warn(f"<{st.tag[:40]}> directly under the rocket is not supported and was skipped")
            continue
        s = _component(st, ctx)
        if s is not None:
            stages.append(s)
    if not stages:
        raise OrkError("ORK_NO_STAGE", "the rocket has no stage")
    rocket["children"] = stages
    configs = []
    for mc in rk.findall("motorconfiguration"):
        cid = (mc.get("configid") or "")[:64]
        if not cid:
            continue
        act = []
        for s in mc.findall("stage"):
            try:
                n = int(s.get("number", "-1"))
            except ValueError:
                continue
            if (s.get("active") or "true").lower() == "true" and 0 <= n < 64:
                act.append(n)
        configs.append({"id": cid, "name": (_txt(mc, "name") or "")[:120], "default": (mc.get("default") or "") == "true",
                        "stages_active": act})
    try:
        rocket_n = model.normalize(rocket)
    except model.DesignError as e:
        raise OrkError("ORK_BAD_VALUE", f"the rocket does not fit the model: {e.message}") from None
    # motors per configuration, by mount; resolve in the local library when a lookup is given
    unresolved = []
    for cfg in configs:
        mounts = {}
        for c, _ in model.walk(rocket_n):
            mm = c.get("motor_mount")
            if not mm:
                continue
            m = (mm.get("motors") or {}).get(cfg["id"])
            if not m:
                continue
            found = lookup(m["manufacturer"], m["designation"]) if lookup else None
            if found is None:
                unresolved.append(f"{m['manufacturer']} {m['designation']}".strip())
            mounts[c["id"]] = {**m, "library_key": (found or {}).get("key")}
        cfg["mounts"] = mounts
    for u in sorted(set(unresolved)):
        ctx.warn(f"motor '{u}' is not in your motor library: the configuration keeps it by name; import its .eng or "
                 f"download the ThrustCurve database to fly it")
    if configs and not any(c["default"] for c in configs):
        configs[0]["default"] = True
    from . import massprops       # validate: an imported rocket must give finite mass properties
    try:
        massprops.compute({"rocket": copy.deepcopy(rocket_n)})
    except model.DesignError as e:
        raise OrkError("ORK_BAD_VALUE", f"the rocket's mass properties cannot be computed: {e.message}") from None
    sha = hashlib.sha256(data).hexdigest()
    return {"schema": model.SCHEMA, "rocket": rocket_n, "configurations": configs,
            "source": {"kind": "ork", "file": filename[-200:], "sha256": sha, "creator": (root.get("creator") or "")[:60],
                       "format_version": (root.get("version") or "")[:10]},
            "warnings": ctx.warnings, "counts": dict(ctx.counts), "unresolved_motors": sorted(set(unresolved))}
