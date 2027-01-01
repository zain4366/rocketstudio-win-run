"""Sidecar side of the Liquid Engine page and of the nozzle as a solid (T27; UX-L1 to UX-L7, UX-N4, NOZ-05, NOZ-06; ADR-030). Solving stays the generic project
solve; what the engine answers is api/t26.py's. SI; errors {code, message, why, fix, field}.

Routes
  GET  /v1/liquid/page        the project's engine as the page shows it: inputs, state, and from the result the KPIs, the dimensioned drawing, tables, charts and checks
  POST /v1/liquid/point       {}: propellants and operating point of the Propellants page, as inputs for the engine
  POST /v1/liquid/targets     {inputs} or {}: the five quantities an engine can be sized from, as this engine has them; nothing is stored
  POST /v1/liquid/compare     {inputs} or {}: the five pump cycles as a table
  POST /v1/liquid/dead-time   {dead_time_s}: chugging of the solved engine with another combustion dead time; nothing is stored
  POST /v1/liquid/export      {kind: eng | rse | csv}: the engine with its tanks as a motor file (LIQ-18, T32a)
  POST /v1/nozzle/scene       {solid?: gas | wall, wall_m?, chamber?: bool, chamber_length_m?, have?}: the 3-D preview of the solved nozzle
t9.py's POST /v1/nozzle/export makes the STEP and STL files with `solid_options` and the same fields.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from .ui_routes import RouteError

SCENE_VERSION = 1


# ----------------------------------------------------------------------------- the liquid engine's page

def page(sc: Any, q: dict | None = None) -> dict:
    from ..liquid import view
    m = sc.session.module("liquid")
    r = m.get("result") or {}
    v = r.get("values") if r.get("status") == "solved" else None
    warnings = r.get("warnings") or []
    status = m["status"] if m["inputs"] is not None else "absent"
    out: dict[str, Any] = {"module": "liquid", "status": status, "why": m.get("why") or [], "inputs": m["inputs"], "warnings": warnings, "credibility": r.get("credibility") or [], "error": r.get("error"), "results": None}
    if v:
        out["results"] = view.results(v, m["inputs"] or {}, status, warnings)
    return out


def point(sc: Any, body: dict) -> dict:
    """What the Propellants page holds, for the engine: one oxidizer and one fuel of the liquid library, chamber pressure, mixture ratio, area ratio or exit pressure. How warm the
    propellants are stored stays the engine's own input."""
    from ..liquid import library
    from ..propellants import library as plib
    d = sc.session.module("thermo")["inputs"]
    if not d:
        raise RouteError("NO_POINT", "the Propellants page has no operating point in this project", fix="set one there first, or enter it here", field="propellant", status=409)
    known = {r["id"] for r in library.data()["propellants"]}
    records = [r for r in plib.bundled()["library"]["liquids"] if r["id"] in known]
    out: dict[str, Any] = {"propellant": {}, "operating": {}}
    for role in ("oxidizer", "fuel"):
        parts = (d["propellants"].get(role)) or []
        ids = [p["name"] for p in parts]
        hit = next((r["id"] for r in records if r["role"] == role and (ids == [r["id"]] or _same_mix(parts, r["components"]))), None)
        if hit is None:
            raise RouteError("NOT_A_LIQUID", f"the {role} of the Propellants page is not one the liquid engine knows: {', '.join(ids) or 'none'}", why="the engine needs its density, vapour pressure and storage temperature",
                             fix="choose one of: " + ", ".join(r["id"] for r in records if r["role"] == role), field=f"propellant.{role}", status=409)
        out["propellant"][role] = hit
    out["propellant"]["model"] = "shifting" if d.get("model", "shifting") == "shifting" else "frozen"
    out["operating"] = {"pc_Pa": d["pc_Pa"], "of": d["of"], **({"eps": d["eps"]} if d.get("eps") else {"pe_Pa": d["pe_Pa"]}), "ambient_p_Pa": d.get("ambient_p_Pa", 101325.0)}
    from .t26 import _checked
    _checked({**out, "target": {"kind": "vacuum_thrust", "value": 1.0}})                          # outside the engine's range: said here, with the field
    return out


def _same_mix(a: list[dict], b: list[dict]) -> bool:
    x, y = ({c["name"]: float(c.get("fraction") or 1.0) for c in p} for p in (a, b))
    return x.keys() == y.keys() and all(abs(x[k] / sum(x.values()) - y[k] / sum(y.values())) < 1e-6 for k in x)


def targets(sc: Any, body: dict) -> dict:
    """For another kind of target the page needs the value that keeps the same engine. Pumps and jacket do not change the chamber's own numbers, so a pump-fed engine is worked out without them."""
    from ..liquid import view
    from .t26 import _inputs, _solve
    raw = _inputs(sc, body).model_dump(mode="json", exclude_none=True)
    pumped = raw["feed"]["kind"] == "pump_fed"
    if pumped:
        raw = {**raw, "feed": {**raw["feed"], "kind": "pressure_fed"}, "cooling": {"kind": "none"}}
    out = view.targets(_solve(sc, {"inputs": raw}))
    if pumped:
        out["rows"] = [{**r, "value": None, "note": view.PUMPED} if r["id"] == "tank_pressure" else r for r in out["rows"]]
    return out


def compare(sc: Any, body: dict) -> dict:
    from ..liquid import view
    from .t26 import cycle_compare
    return view.compare(cycle_compare(sc, body))


def dead_time(sc: Any, body: dict) -> dict:
    from ..liquid import view
    from .t26 import stability
    return view.stability_page(stability(sc, {"source": "liquid", "dead_time_s": body.get("dead_time_s")}))


# ----------------------------------------------------------------------------- the nozzle as a solid

def export(sc: Any, body: dict) -> dict:
    """LIQ-18: RASP, RockSim and CSV files of the solved engine with its tanks."""
    from ..core.modules import ModuleError
    from ..liquid import export as lx
    from .t20 import _stem
    from .ui_routes import export_save
    kind = body.get("kind")
    if kind not in lx.EXPORTS:
        raise RouteError("BAD_KIND", f"unknown export kind {str(kind)[:40]!r}", fix="one of: " + ", ".join(lx.EXPORTS), field="kind", status=400)
    m = sc.session.module("liquid")
    r = m.get("result") or {}
    if r.get("status") != "solved" or m["status"] != "solved":
        raise RouteError("NOT_SOLVED", "the liquid engine has no current result to export", why="inputs changed since the last run" if m["status"] == "stale" else "it has not been solved",
                         fix="solve the engine, then export", field="liquid", status=409)
    try:
        text = lx.write(r["values"], kind)
    except ModuleError as exc:
        raise RouteError(exc.code, exc.message, why=exc.why, fix=exc.fix, field="tanks", status=409) from None
    return dict(export_save(sc.export_dir, {"filename": _stem(sc, "liquid") + lx.EXPORTS[kind], "text": text}), kind=kind)


def chamber_length(sc: Any) -> dict[str, Any]:
    """The chamber the nozzle sits on: {length_m, from}; length_m None when the project has none."""
    n = sc.session.module("nozzle")
    src = ((n["inputs"] or {}).get("engine") or {}).get("source", "solid")
    if src == "liquid":
        r = sc.session.module("liquid").get("result") or {}
        c = (r.get("values") or {}).get("chamber") if r.get("status") == "solved" else None
        if c:
            return {"length_m": float(c["cylinder_length_m"]), "from": "the liquid engine's cylindrical chamber"}
    elif src == "solid":
        from .t9 import is_motor
        s = sc.session.module("solid")["inputs"]
        if is_motor(s) and s.get("segments"):
            total = sum(float(x.get("length_m") or 0.0) for x in s["segments"])
            if total > 0:
                return {"length_m": total, "from": "the grain's length"}
    return {"length_m": None, "from": ""}


def _number(body: dict, key: str) -> float | None:
    x = body.get(key)
    if x is None:
        return None
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0:
        raise RouteError("BAD_VALUE", f"{key} must be a positive number", field=key)
    return float(x)


def solid_options(sc: Any, body: dict) -> dict[str, Any]:
    """The fields of a request as nozzle/solid.py takes them."""
    what = body.get("solid") or "gas"
    length = _number(body, "chamber_length_m")
    if length is None and body.get("chamber"):
        length = chamber_length(sc)["length_m"]
        if length is None:
            raise RouteError("NO_CHAMBER", "this nozzle belongs to no engine, so the chamber's length is not known", fix="enter the chamber's length, or leave the chamber out", field="chamber_length_m", status=409)
    return {"what": what, "wall": _number(body, "wall_m") if what == "wall" else None, "chamber": length or 0.0}


def scene(sc: Any, body: dict) -> dict:
    """The solved nozzle as triangles for the 3-D view, the front at x = 0; an outdated result is shown as such."""
    import numpy as np

    from ..design import mesh as M
    from ..design.scene3d import _payload
    from ..nozzle import solid
    from .t9 import _result
    n = sc.session.module("nozzle")
    values, _, _ = _result(n)
    if values is None:
        raise RouteError("NOT_SOLVED", "the nozzle has not been solved", fix="Solve the nozzle to see it", field="nozzle", status=409)
    opt = solid_options(sc, body)
    try:
        key = hashlib.sha256(json.dumps([SCENE_VERSION, values["geometry"], values["contour"], opt], sort_keys=True).encode()).hexdigest()[:20]
        m = solid.mesh(values, detail="view", **opt)
        dims = solid.dimensions(values, **opt)
    except solid.SolidError as exc:
        d = exc.as_dict()
        raise RouteError(d["code"], d["message"], d["why"], d["fix"], d["field"], status=422) from None
    front = float(np.min(m.v[:, 0]))
    m = M.Mesh(m.v - np.array([front, 0.0, 0.0]), m.f)
    length, reach = dims["length_m"], 0.5 * dims["largest_diameter_m"]
    part = {"id": "nozzle", "type": "nozzle", "name": "Nozzle", "kind": "motor", "parent": None, "depth": 0, "order": 0, "mesh": [key], "inst": [[0.0, 0.0, 0.0, 0.0]], "length_m": length}
    have = set(body.get("have") or [])
    return {"status": n["status"], "stale": n["status"] == "stale", "type": values["geometry"]["type"], "options": opt, "throat_x_m": -front, "dimensions": dims, "volume_m3": solid.volume(m), "triangles": int(len(m.f)),
            "chamber": chamber_length(sc), "scene": {"meshes": {} if key in have else {key: _payload([m])}, "keys": [key], "parts": [part], "length_m": length, "reach_m": reach, "x_min_m": 0.0}}


# ------------------------------------------------------------------------------ dispatch

GET = {"/v1/liquid/page": page}
POST = {"/v1/liquid/point": point, "/v1/liquid/targets": targets, "/v1/liquid/compare": compare, "/v1/liquid/dead-time": dead_time, "/v1/liquid/export": export, "/v1/nozzle/scene": scene}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a T27 route; False when the path is another task's."""
    if path not in GET and path not in POST:
        return False
    want = "GET" if path in GET else "POST"
    if method != want:
        handler._err(405, "METHOD", f"use {want} on {path}")
        return True
    if want == "GET":
        handler._json(200, GET[path](handler.sc))
    else:
        body = handler._body()
        handler._json(200, POST[path](handler.sc, body if isinstance(body, dict) else {}))
    return True
