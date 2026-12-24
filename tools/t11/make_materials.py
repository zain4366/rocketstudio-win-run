"""Builds data/materials.json (DES-04) from the bundled openrocket-database snapshot and the default
materials that OpenRocket 24.12 writes into its .ork files. Re-run after a snapshot upgrade:

    python tools/t11/make_materials.py

Every record: name, type (bulk kg/m3, surface kg/m2, line kg/m), density (SI for its type), group,
source. Densities in the .orc file are read as SI for their type whatever its UnitsOfMeasure
attribute says (the file's own header notes the attributes are often wrong and unused).
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SNAP = ROOT / "data" / "parts" / "openrocket-database"
OUT = ROOT / "data" / "materials.json"

# Upstream records whose Type contradicts their value and neighbours (fixed here, noted per record;
# the .orc file itself stays byte-identical).
TYPE_FIX = {"Elastic, flat, 3/8 in. width": ("line", "type corrected from BULK: the value is kg/m like the other flat elastics")}

# OpenRocket 24.12's default materials, as it writes them into .ork files (name, type, density in SI
# for the type, OpenRocket's group). Values read as data from the 17 example files of OpenRocket 24.12;
# the names let an imported design and a new one use the same words.
OR_DEFAULTS = [
    ("Cardboard", "bulk", 680.0, "PaperProducts"), ("Paper (office)", "bulk", 820.0, "PaperProducts"),
    ("Balsa", "bulk", 170.0, "Woods"), ("Basswood", "bulk", 500.0, "Woods"), ("Pine", "bulk", 530.0, "Woods"),
    ("Plywood (birch)", "bulk", 630.0, "Woods"), ("Polystyrene", "bulk", 1050.0, "Plastics"),
    ("Polycarbonate (Lexan)", "bulk", 1200.0, "Plastics"), ("PETG - 100% infill", "bulk", 1250.0, "Plastics"),
    ("Ripstop nylon", "surface", 0.067, "Fabrics"), ("Polyethylene (heavy)", "surface", 0.04, "Plastics"),
    ("Elastic cord (round 2 mm, 1/16 in)", "line", 0.0018, "ThreadsLines"),
    ("Elastic braided cord (flat 3.2 mm, 1/8 in)", "line", 0.00106, "ThreadsLines"),
    ("Elastic braided cord (flat 4 mm, 5/32 in)", "line", 0.002, "ThreadsLines"),
    ("Elastic braided cord (flat 6.4 mm, 1/4 in)", "line", 0.00254, "ThreadsLines"),
    ("Elastic rubber band (flat 3.2 mm, 1/8 in)", "line", 0.00297638, "ThreadsLines"),
    ("Braided nylon (2 mm, 1/16 in)", "line", 0.001, "ThreadsLines"),
    ("Tubular nylon (14 mm, 9/16 in)", "line", 0.016, "ThreadsLines"),
    ("Kevlar thread 800 (1.1 mm, 3/64 in)", "line", 9.9211e-4, "ThreadsLines"),
    ("Thread (heavy-duty)", "line", 3.0e-4, "ThreadsLines"),
]


def main() -> int:
    man = json.loads((SNAP / "manifest.json").read_text(encoding="utf-8"))
    src_db = (f"openrocket-database generic_materials.orc by Dave Cook (Apache-2.0), commit {man['commit'][:7]} "
              f"({man['commit_date']}), bundled in data/parts/openrocket-database")
    src_or = "OpenRocket 24.12 default material, value as stored in its .ork files (read as data)"
    root = ET.parse(SNAP / "generic_materials.orc").getroot()
    recs, names = [], set()
    for m in root.find("Materials"):
        if m.tag != "Material":
            continue
        name = (m.findtext("Name") or "").strip()
        typ = (m.findtext("Type") or "").strip().lower()
        dens = float((m.findtext("Density") or "nan").strip())
        rec = {"name": name, "type": typ, "density": dens, "group": "openrocket-database", "source": src_db}
        if name in TYPE_FIX:
            rec["type"], rec["note"] = TYPE_FIX[name]
        if name in names:
            continue
        names.add(name)
        recs.append(rec)
    for name, typ, dens, group in OR_DEFAULTS:
        if name not in names:
            names.add(name)
            recs.append({"name": name, "type": typ, "density": dens, "group": group, "source": src_or})
    doc = {"schema_version": 1,
           "description": ("Structural and recovery materials (DES-04). type: bulk (density kg/m3), surface (kg/m2), "
                           "line (kg/m). Every record names its source. Built by tools/t11/make_materials.py."),
           "records": recs}
    OUT.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(recs)} materials -> {OUT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
