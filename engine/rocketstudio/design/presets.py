"""DES-06 / CERT-06: component presets (manufacturer parts) from OpenRocket .orc parts files.

Two sources, read as data:
  bundled  the pinned openrocket-database snapshot in data/parts/openrocket-database (Apache-2.0,
           G1); its date is the snapshot commit's date from manifest.json (not the checkout time)
  user     the .orc files of the user's own OpenRocket installation (by default OpenRocket's
           ComponentPresets folder in the user's application data, or any folder given); date = the
           file's modification time
For the same manufacturer, part number and type the newer record wins (ties: the user's). A file
that does not parse is skipped with a warning naming it; it never stops the others.

.orc format (OpenRocketComponent 0.1): <Materials> with <Material> {Name, Density, Type} and
<Components> with one element per part (BodyTube, NoseCone, Transition, TubeCoupler, CenteringRing,
BulkHead, EngineBlock, LaunchLug, Parachute, Streamer) carrying Manufacturer, PartNumber,
Description, Material (by name, with a Type attribute), dimensions with a Unit attribute (in, mm,
cm, m, ft) and an optional Mass (g, kg, oz, lb). Densities are SI for their type (kg/m3, kg/m2,
kg/m) whatever UnitsOfMeasure says (the database's own generic_materials.orc notes the attribute is
unreliable).
"""

from __future__ import annotations

import json
import math
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[3]


def _bundled() -> Path:
    """The parts snapshot through core.appinfo.data_dir(), so the installed sidecar reads its bundled copy (T13)."""
    from ..core.appinfo import data_dir
    return data_dir() / "parts" / "openrocket-database"


BUNDLED = _bundled()
MAX_FILE_BYTES = 20_000_000
DECL = re.compile(rb"<!\s*(DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION)", re.I)
LENGTH = {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254, "ft": 0.3048}
MASS = {"kg": 1.0, "g": 0.001, "oz": 0.028349523125, "lb": 0.45359237}
TYPES = {"BodyTube": "body_tube", "NoseCone": "nose_cone", "Transition": "transition", "TubeCoupler": "tube_coupler",
         "CenteringRing": "centering_ring", "BulkHead": "bulkhead", "EngineBlock": "engine_block", "LaunchLug": "launch_lug",
         "Parachute": "parachute", "Streamer": "streamer"}
DIMS = {"InsideDiameter": "inner_diameter_m", "OutsideDiameter": "outer_diameter_m", "Length": "length_m",
        "ShoulderDiameter": "shoulder_diameter_m", "ShoulderLength": "shoulder_length_m", "Thickness": "thickness_m",
        "AftOutsideDiameter": "aft_diameter_m", "ForeOutsideDiameter": "fore_diameter_m",
        "AftShoulderDiameter": "aft_shoulder_diameter_m", "AftShoulderLength": "aft_shoulder_length_m",
        "ForeShoulderDiameter": "fore_shoulder_diameter_m", "ForeShoulderLength": "fore_shoulder_length_m",
        "Diameter": "diameter_m", "LineLength": "line_length_m", "Width": "width_m"}


class PresetError(ValueError):
    pass


def default_user_dirs() -> list[Path]:
    """Where OpenRocket keeps a user's own .orc files (Windows first; the code stays portable)."""
    out = []
    for env in ("APPDATA",):
        if os.environ.get(env):
            out.append(Path(os.environ[env]) / "OpenRocket" / "ComponentPresets")
    out.append(Path.home() / ".openrocket" / "ComponentPresets")
    out.append(Path.home() / "Library" / "Application Support" / "OpenRocket" / "ComponentPresets")
    return out


def _len(el: ET.Element) -> float | None:
    try:
        v = float((el.text or "").strip())
    except ValueError:
        return None
    u = (el.get("Unit") or "m").strip().lower()
    f = LENGTH.get(u)
    return v * f if f and math.isfinite(v) and 0 <= v * f <= 100 else None


def parse_orc(data: bytes, file: str, date: str, origin: str) -> list[dict[str, Any]]:
    """CERT-06: every part of one .orc file, SI, with its material resolved from the file."""
    if len(data) > MAX_FILE_BYTES:
        raise PresetError(f"{file}: over 20 MB")
    if DECL.search(data):
        raise PresetError(f"{file}: declares a DTD or entities (refused)")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise PresetError(f"{file}: XML does not parse ({str(e)[:60]})") from None
    if root.tag != "OpenRocketComponent":
        raise PresetError(f"{file}: root <{root.tag[:30]}> is not <OpenRocketComponent>")
    mats: dict[tuple[str, str], float] = {}
    for m in root.iter("Material"):
        name = (m.findtext("Name") or "").strip()
        typ = (m.findtext("Type") or "").strip().lower()
        try:
            d = float((m.findtext("Density") or "").strip())
        except ValueError:
            continue
        if name and typ in ("bulk", "surface", "line") and math.isfinite(d) and d > 0:
            mats[(name, typ)] = d
    out = []
    comps = root.find("Components")
    for el in (comps if comps is not None else []):
        t = TYPES.get(el.tag)
        if t is None:
            continue
        rec: dict[str, Any] = {"type": t, "manufacturer": (el.findtext("Manufacturer") or "").strip()[:80],
                               "part_no": (el.findtext("PartNumber") or "").strip()[:80],
                               "description": (el.findtext("Description") or "").strip()[:200],
                               "origin": origin, "file": file, "date": date}
        for tag, key in DIMS.items():
            e = el.find(tag)
            if e is not None:
                v = _len(e)
                if v is not None:
                    rec[key] = v
        me = el.find("Mass")
        if me is not None:
            try:
                v = float((me.text or "").strip()) * MASS.get((me.get("Unit") or "kg").strip().lower(), float("nan"))
                if math.isfinite(v) and v >= 0:
                    rec["mass_kg"] = v
            except ValueError:
                pass
        for tag, key in (("Material", "material"), ("LineMaterial", "line_material")):
            e = el.find(tag)
            if e is not None:
                name, typ = (e.text or "").strip(), (e.get("Type") or "bulk").strip().lower()
                rec[key] = {"name": name, "type": typ, "density": mats.get((name, typ)), "source": f"{origin}: {file}"}
        for tag, key in (("Shape", "shape"), ("Filled", "filled"), ("LineCount", "line_count"), ("Sides", "sides")):
            v = el.findtext(tag)
            if v is not None:
                v = v.strip()
                rec[key] = (v.lower() == "true") if key == "filled" else (int(float(v)) if key in ("line_count", "sides")
                                                                          and re.fullmatch(r"\d+(\.0+)?", v) else v.lower())
        out.append(rec)
    return out


def _key(r: dict) -> tuple[str, str, str]:
    return (r["manufacturer"].strip().lower(), r["part_no"].strip().lower(), r["type"])


class Presets:
    """DES-06: searchable preset library (bundled snapshot + the user's .orc files, newer wins)."""

    def __init__(self, bundled: Path | None = BUNDLED, user_dirs: Iterable[Path] | None = None):
        self.records: list[dict] = []
        self.warnings: list[str] = []
        self.parse_errors: list[str] = []
        self.counts = {"bundled": 0, "user": 0, "user_files": 0, "replaced_by_user": 0, "replaced_by_bundled": 0}
        best: dict[tuple, dict] = {}
        order: list[tuple] = []

        def add(recs: list[dict]):
            for r in recs:
                k = _key(r)
                if k not in best:
                    best[k] = r
                    order.append(k)
                    continue
                old = best[k]
                newer = r["date"] > old["date"] or (r["date"] == old["date"] and r["origin"] == "user")
                if newer:
                    if r["origin"] == "user" and old["origin"] == "bundled":
                        self.counts["replaced_by_user"] += 1
                    if r["origin"] == "bundled" and old["origin"] == "user":
                        self.counts["replaced_by_bundled"] += 1
                    best[k] = r

        if bundled is not None and bundled.is_dir():
            man = json.loads((bundled / "manifest.json").read_text(encoding="utf-8")) if (bundled / "manifest.json").is_file() else {}
            date = str(man.get("commit_date", "1970-01-01")) + "T00:00:00+00:00"
            for p in sorted(bundled.iterdir(), key=lambda q: q.name.lower()):
                if p.suffix.lower() != ".orc":
                    continue
                try:
                    recs = parse_orc(p.read_bytes(), p.name, date, "bundled")
                    self.counts["bundled"] += len(recs)
                    add(recs)
                except (PresetError, OSError) as e:
                    self.parse_errors.append(str(e))
        for d in (user_dirs or []):
            d = Path(d)
            if not d.is_dir():
                continue
            for p in sorted(d.iterdir(), key=lambda q: q.name.lower()):
                if p.suffix.lower() != ".orc" or not p.is_file():
                    continue
                date = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")
                try:
                    recs = parse_orc(p.read_bytes(), p.name, date, "user")
                    self.counts["user"] += len(recs)
                    self.counts["user_files"] += 1
                    add(recs)
                except (PresetError, OSError) as e:
                    self.warnings.append(f"your parts file {p.name} was skipped: {e}")
        self.records = [best[k] for k in order]

    def search(self, text: str = "", type_: str | None = None, diameter_m: float | None = None, tol_m: float = 0.0005,
               limit: int = 200) -> list[dict]:
        """DES-06: parts whose manufacturer, part number or description contains every word of `text`,
        of `type_`, with an outside (or canopy) diameter within tol of `diameter_m`."""
        words = [w for w in text.lower().split() if w]
        out = []
        for r in self.records:
            if type_ and r["type"] != type_:
                continue
            hay = f"{r['manufacturer']} {r['part_no']} {r['description']}".lower()
            if any(w not in hay for w in words):
                continue
            if diameter_m is not None:
                d = r.get("outer_diameter_m", r.get("diameter_m", r.get("aft_diameter_m")))
                if d is None or abs(d - diameter_m) > tol_m:
                    continue
            out.append(r)
            if len(out) >= limit:
                break
        return out


def to_component(p: dict) -> dict:
    """DES-06: component fields from a preset (SI), for a new or replaced component."""
    t = p["type"]
    mat = dict(p.get("material") or {})
    if mat.get("density") is None:
        mat["density"] = 0.0
    c: dict[str, Any] = {"type": t, "name": p.get("description") or p.get("part_no") or t, "material": mat,
                         "preset": {"manufacturer": p["manufacturer"], "part_no": p["part_no"], "type": t}}
    od, idd = p.get("outer_diameter_m"), p.get("inner_diameter_m")
    if t in ("body_tube", "tube_coupler", "launch_lug", "inner_tube", "engine_block"):
        if od:
            c["outer_radius_m"] = od / 2
            if t != "body_tube":
                c["outer_radius_auto"] = False if t != "launch_lug" else None
        if od and idd is not None:
            c["thickness_m"] = max((od - idd) / 2, 0.0)
        if p.get("length_m") is not None:
            c["length_m"] = p["length_m"]
    elif t in ("centering_ring", "bulkhead"):
        if od:
            c["outer_radius_m"], c["outer_radius_auto"] = od / 2, False
        if t == "centering_ring" and idd is not None:
            c["inner_radius_m"], c["inner_radius_auto"] = idd / 2, False
        if p.get("length_m") is not None:
            c["length_m"] = p["length_m"]
    elif t == "nose_cone":
        c.update(length_m=p.get("length_m", 0.0), aft_radius_m=(od or 0.0) / 2, shape=p.get("shape", "ogive"),
                 filled=bool(p.get("filled", False)), thickness_m=p.get("thickness_m", 0.002))
        if p.get("shoulder_diameter_m"):
            c["aft_shoulder"] = {"radius": p["shoulder_diameter_m"] / 2, "length": p.get("shoulder_length_m", 0.0),
                                 "thickness": p.get("thickness_m", 0.002), "capped": False}
    elif t == "transition":
        c.update(length_m=p.get("length_m", 0.0), fore_radius_m=(p.get("fore_diameter_m") or 0.0) / 2,
                 aft_radius_m=(p.get("aft_diameter_m") or 0.0) / 2, shape=p.get("shape", "conical"),
                 filled=bool(p.get("filled", False)), thickness_m=p.get("thickness_m", 0.002))
    elif t == "parachute":
        c.update(diameter_m=p.get("diameter_m", 0.0), line_count=p.get("line_count", 6), line_length_m=p.get("line_length_m", 0.0))
        if p.get("line_material"):
            lm = dict(p["line_material"])
            lm["density"] = lm.get("density") or 0.0
            c["line_material"] = lm
    elif t == "streamer":
        c.update(strip_length_m=p.get("length_m", 0.0), strip_width_m=p.get("width_m", 0.0))
    if p.get("mass_kg") is not None:
        c["overrides"] = {"mass_kg": p["mass_kg"], "mass_subtree": False, "cg_m": None, "cg_subtree": False, "cd": None,
                          "cd_subtree": False}
    if c.get("outer_radius_auto") is None:
        c.pop("outer_radius_auto", None)
    if t == "nose_cone" and c.get("shape") == "haack":
        c["shape_param"] = 0.0
    return c
