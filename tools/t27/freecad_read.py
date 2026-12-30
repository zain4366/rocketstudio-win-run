"""T27 X2: run by FreeCAD's own command line (freecadcmd): opens every STEP file of a folder and writes what FreeCAD finds in it.

  T27_STEP_DIR  folder with *.step, T27_STEP_OUT  the JSON file to write

For each file: the number of solids, whether FreeCAD calls the shape valid and closed, its volume, and the sizes read from the circles of its edges (metres):
no number of the app is used. The file is opened the way a user opens one (Import into a document) and read once more as a shape."""

import json
import os
import traceback
from pathlib import Path

import FreeCAD
import Import
import Part

folder, out = Path(os.environ["T27_STEP_DIR"]), Path(os.environ["T27_STEP_OUT"])
MM = 1e-3


def read(path: Path) -> dict:
    doc = FreeCAD.newDocument("t27")
    try:
        Import.insert(str(path), doc.Name)
        opened = [o for o in doc.Objects if getattr(o, "Shape", None) is not None and o.Shape.Solids]
        in_document = sum(len(o.Shape.Solids) for o in opened)
        labels = [o.Label for o in opened]
    finally:
        FreeCAD.closeDocument(doc.Name)
    shape = Part.Shape()
    shape.read(str(path))
    solid = shape.Solids[0] if shape.Solids else None
    if solid is None:
        return {"solids": 0, "error": "no solid in the file"}
    rings = [(e.Curve.Center.x, e.Curve.Radius) for e in solid.Edges if isinstance(e.Curve, Part.Circle) and abs(abs(e.Curve.Axis.x) - 1.0) < 1e-9 and abs(e.Curve.Center.y) < 1e-9]
    xs = [x for x, _ in rings]
    x0, x1 = min(xs), max(xs)
    at = lambda x: min(r for a, r in rings if abs(a - x) < 1e-7)              # noqa: E731  (of a wall the inner circle)
    kinds = {}
    for f in solid.Faces:
        k = type(f.Surface).__name__
        kinds[k] = kinds.get(k, 0) + 1
    return {"solids": len(shape.Solids), "in_document": in_document, "label": labels[0] if labels else None, "valid": bool(solid.isValid()), "closed": bool(solid.isClosed()), "volume_m3": solid.Volume * MM ** 3,
            "length_m": (x1 - x0) * MM, "throat_diameter_m": 2.0 * min(r for a, r in rings if abs(a) < 1e-7) * MM, "exit_diameter_m": 2.0 * at(x1) * MM, "inlet_diameter_m": 2.0 * at(x0) * MM,
            "largest_diameter_m": 2.0 * max(r for _, r in rings) * MM, "faces": kinds, "box_length_m": solid.BoundBox.XLength * MM}


rows = {}
for p in sorted(folder.glob("*.step")):
    try:
        rows[p.stem] = read(p)
    except Exception as exc:  # noqa: BLE001
        rows[p.stem] = {"error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-600:]}
v = FreeCAD.Version()
out.write_text(json.dumps({"opened_with": f"FreeCAD {v[0]}.{v[1]}.{v[2]} ({v[3]})", "kernel": Part.OCC_VERSION, "solids": rows}, indent=1), encoding="utf-8")
print("read", len(rows), "files")
