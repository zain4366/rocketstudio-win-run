"""NOZ-05: nozzle contour as DXF and CSV. The DXF text comes from rocketstudio.io.dxf_min (our own
writer, ADR-009); the preview shows the same entity list that is written."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from ..core.appinfo import app_ref
from ..io import dxf_min

LAYERS = ("CONTOUR", "AXIS", "STATIONS")


def entities(values: Mapping[str, Any]) -> list[tuple]:
    """Upper wall as one polyline, the axis, and the throat and exit planes. Metres; x from the throat."""
    c = values["contour"]
    pts = [[float(x), float(r)] for x, r in zip(c["x_m"], c["r_m"])]
    x0, x1 = pts[0][0], pts[-1][0]
    rt, re_ = pts[c["throat_index"]][1], pts[-1][1]
    return [("polyline", pts, False, "CONTOUR"), ("line", x0, 0.0, x1, 0.0, "AXIS"),
            ("line", 0.0, 0.0, 0.0, rt, "STATIONS"), ("line", x1, 0.0, x1, re_, "STATIONS")]


def entities_hash(ents) -> str:
    return hashlib.sha256(json.dumps([list(e) for e in ents], sort_keys=True).encode()).hexdigest()


def to_dxf(values: Mapping[str, Any]) -> str:
    a = app_ref()
    g = values["geometry"]
    return dxf_min.write(entities(values), f"{a['name']} {a['version']} nozzle contour, {g['type']}, area ratio {g['area_ratio']:.4g}, "
                                           "upper wall from inlet to exit, x from the throat")


def preview(values: Mapping[str, Any]) -> dict[str, Any]:
    ents = entities(values)
    pts = ents[0][1]
    return {"entities": [list(e) for e in ents], "units": "mm", "points": len(pts), "layers": list(LAYERS), "hash": entities_hash(ents),
            "bounds_m": [pts[0][0], 0.0, pts[-1][0], max(p[1] for p in pts)],
            "note": "Coordinates are written in millimetres (DXF R12, $INSUNITS 4). The contour is the upper wall; revolve it about the AXIS layer."}


def reread_deviation(text: str, values: Mapping[str, Any]) -> dict[str, Any]:
    """Largest distance (m) between the contour and the CONTOUR polyline read back from `text`."""
    doc = dxf_min.read(text)
    poly = next(p for p in doc["polylines"] if p["layer"] == "CONTOUR")
    want = entities(values)[0][1]
    got = poly["points"]
    dev = max((((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in zip(want, got)), default=float("inf"))
    if len(want) != len(got):
        dev = float("inf")
    return {"max_deviation_m": dev, "points": len(want), "points_reread": len(got), "units": "mm" if doc["unit_m"] == 1e-3 else str(doc["unit_m"])}


def to_csv(values: Mapping[str, Any]) -> str:
    a = app_ref()
    g, c, p = values["geometry"], values["contour"], values.get("profile") or {}
    lines = [f"# {a['name']} {a['version']} nozzle contour ({g['type']}); SI units; x from the throat plane",
             f"# throat diameter {g['throat_diameter_m']!r} m, exit diameter {g['exit_diameter_m']!r} m, area ratio {g['area_ratio']!r}",
             "x_m,r_m,wall_angle_rad,area_ratio,mach,p_over_pc"]
    for i, (x, r, w) in enumerate(zip(c["x_m"], c["r_m"], c["wall_angle_rad"])):
        extra = [p[k][i] if p.get(k) else "" for k in ("area_ratio", "mach", "p_over_pc")]
        lines.append(",".join(repr(v) if v != "" else "" for v in (x, r, w, *extra)))
    return "\n".join(lines) + "\n"
