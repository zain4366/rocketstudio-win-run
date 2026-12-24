"""HYB-06 (T20): hybrid motor files through the SOL-10 writers (rocketstudio.solid.export), and the hybrid drawings (UX-HY4).

The hybrid result is laid out like the solid one (results.py: nominal.curves, nominal summary, hardware), so .eng, .rse and .csv
are the SOL-10 writers unchanged; their comments name the motor hybrid (solid.export.motor_kind). The drawings are our own:
  section   the fuel grain (outer diameter, length) with its port, pre- and post-combustion chambers and the nozzle's throat
            and exit, x from the injector face, y radial (no tank: it is drawn on the Tank tab)
  port      the grain cross-section: outer circle and port circle at ignition and at burnout (when solved)
DXF through rocketstudio.io.dxf_min (ADR-009), millimetres in the file.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from ..core.appinfo import app_ref
from ..io import dxf_min
from ..solid import export as sol

PRE_CHAMBER_FRACTION = 0.15      # drawn only: pre- and post-combustion chambers as a fraction of the grain length
POST_CHAMBER_FRACTION = 0.25
EXPORTS = {"eng": ".eng", "rse": ".rse", "csv": ".csv", "dxf_section": "_section.dxf", "dxf_port": "_port.dxf"}


def geometry(inputs: Mapping[str, Any], values: Mapping[str, Any] | None = None) -> dict[str, float]:
    """Grain and nozzle of the motor as simulated: the inputs in simulate mode, the proposal in sizing mode."""
    sz = ((values or {}).get("sizing") or {}) if values else {}
    if inputs.get("mode") == "sizing":
        prop = sz.get("proposal") or {}
        g = prop.get("grain")
        if not g:
            return {}
        return {"port_diameter_m": float(g["port_diameter_m"]), "outer_diameter_m": float(g["outer_diameter_m"]),
                "length_m": float(g["length_m"]), "throat_diameter_m": float(prop["throat_diameter_m"]),
                "exit_diameter_m": float(prop["exit_diameter_m"])}
    g, nz = inputs.get("grain") or {}, inputs.get("nozzle") or {}
    if not g or not nz:
        return {}
    return {"port_diameter_m": float(g["port_diameter_m"]), "outer_diameter_m": float(g["outer_diameter_m"]), "length_m": float(g["length_m"]),
            "throat_diameter_m": float(nz["throat_diameter_m"]), "exit_diameter_m": float(nz["exit_diameter_m"])}


def section_entities(geo: Mapping[str, float], final_port_m: float | None = None) -> list[tuple]:
    R, r0, L = 0.5 * geo["outer_diameter_m"], 0.5 * geo["port_diameter_m"], geo["length_m"]
    pre, post = PRE_CHAMBER_FRACTION * L, POST_CHAMBER_FRACTION * L
    ents: list[tuple] = [("polyline", [[0.0, -R], [pre + L + post, -R], [pre + L + post, R], [0.0, R]], True, "CHAMBER"),
                         ("line", 0.0, -R, 0.0, R, "INJECTOR")]
    ents.append(("polyline", [[pre, -R], [pre + L, -R], [pre + L, R], [pre, R]], True, "GRAIN"))
    for s in (1.0, -1.0):
        ents.append(("line", pre, s * r0, pre + L, s * r0, "PORT"))
        if final_port_m:
            rf = min(0.5 * final_port_m, R)
            ents.append(("line", pre, s * rf, pre + L, s * rf, "PORT_BURNOUT"))
    x = pre + L + post
    rt, re_ = 0.5 * geo["throat_diameter_m"], 0.5 * geo["exit_diameter_m"]
    conv = max(R - rt, 0.0)
    div = (re_ - rt) / math.tan(math.radians(15.0))
    for s in (1.0, -1.0):
        ents.append(("polyline", [[x, s * R], [x + conv, s * rt], [x + conv + div, s * re_]], False, "NOZZLE"))
    ents.append(("line", x + conv, -rt, x + conv, rt, "NOZZLE"))
    return ents


def port_entities(geo: Mapping[str, float], final_port_m: float | None = None) -> list[tuple]:
    R, r0 = 0.5 * geo["outer_diameter_m"], 0.5 * geo["port_diameter_m"]
    ents: list[tuple] = [("circle", R, 0.0, R, "GRAIN"), ("circle", R, 0.0, r0, "PORT")]
    if final_port_m:
        ents.append(("circle", R, 0.0, min(0.5 * final_port_m, R), "PORT_BURNOUT"))
    return ents


def _final_port(values: Mapping[str, Any] | None) -> float | None:
    try:
        return float(values["nominal"]["port_diameter_final_m"]) if values else None
    except (KeyError, TypeError, ValueError):
        return None


def to_dxf(values: Mapping[str, Any] | None, inputs: Mapping[str, Any]) -> dict[str, str]:
    geo = geometry(inputs, values)
    if not geo:
        from ..io.errors import MotorFileError
        raise MotorFileError("NO_GEOMETRY", "the hybrid motor has no grain and nozzle to draw", fix="simulate, or size and solve, first")
    a = app_ref()
    note = f"{a['name']} {a['version']} hybrid motor drawing"
    fp = _final_port(values)
    return {"section": dxf_min.write(section_entities(geo, fp), note + ", longitudinal section"),
            "port": dxf_min.write(port_entities(geo, fp), note + ", grain cross-section")}


def to_eng(values: Mapping[str, Any]) -> str:
    return sol.to_eng(values)


def to_rse(values: Mapping[str, Any]) -> str:
    return sol.to_rse(values)


def to_csv(values: Mapping[str, Any]) -> str:
    return sol.to_csv(values)


def drawings(inputs: Mapping[str, Any], values: Mapping[str, Any] | None, project_name: str, status: str,
             revision: int | str = 1) -> dict[str, Any]:
    from ..solid import view
    geo = geometry(inputs, values)
    base = {"status": status, "stale": status == "stale", "can_export": bool(values) and status == "solved",
            "files": [{"kind": "eng", "label": "RASP engine file (.eng)"}, {"kind": "rse", "label": "RockSim engine file (.rse)"},
                      {"kind": "csv", "label": "Curves, SI columns (.csv)"}]}
    if not geo:
        return dict(base, drawings=[], can_export=False, note="Drawings need a grain and a nozzle: simulate, or size the motor first.")
    fp = _final_port(values) if status == "solved" else None
    out = []
    for did, title, ents in (("section", "Hybrid motor section", section_entities(geo, fp)), ("port", "Grain cross-section", port_entities(geo, fp))):
        out.append({"id": did, "title": title, "entities": view.entity_rows(ents), "bounds_m": view._bounds(ents), "points": view._points(ents),
                    "layers": sorted({str(e[-1]) for e in ents}), "title_block": view.title_block(project_name, title, status, revision),
                    "export_kind": f"dxf_{did}"})
    return dict(base, drawings=out, geometry=geo)
