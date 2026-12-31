"""Sidecar side of the Aerodynamics page (T12; UI_SPEC 5.10; AER-01..03, AER-05..08, UX-AE1..AE3).

Every number the page shows is computed by rocketstudio.aero from the project's rocket
(modules.design.inputs, written by the .ork import and, from T13, by the Rocket Designer); these routes
read the project and hand the result over. The page computes nothing itself.

Routes (all SI; angles in degrees where named _deg; errors {code, message, why, fix, field})
  GET  /v1/aero/state      the rocket in the project (name, configurations, stages), the source each curve
                           used by the flight comes from (AE2), and why the page is empty when it is
  POST /v1/aero/analyze    {configuration?, mach, alpha_deg, roll_rate, crosswind_m_s?, speed_m_s?, altitude_m?,
                           motors?}: the component table (AE1), totals, margins, through the burn and at the
                           wind angle (AER-05), dynamic stability (AER-08), drag breakdown power off and on
                           vs Mach (AE3, AER-07), warnings (AER-06) and badges
  POST /v1/aero/sweep      {variable: mach|alpha|roll_rate, start, stop, points (<= 401), configuration?, mach,
                           alpha_deg, roll_rate}: every coefficient against the variable, and its CSV (AE2)
  POST /v1/aero/source     {cd, cna}: the source each curve used by the flight comes from (AE2 radio); "builtin",
                           "imported" when the project's table holds the curve (AER-04, T22; api/t22.py), or "cfd" for the
                           drag when a sweep of Flowfield Studio was sent here (AER-04, T29; api/t29.py); stored in
                           modules.aero.inputs.flight_source (one undo step)
"""

from __future__ import annotations

import math
from typing import Any

from .ui_routes import RouteError

SOURCES = ("builtin", "imported", "cfd")
SWEEP_POINTS_MAX = 401
VARIABLES = {"mach": (0.01, 5.0), "alpha": (-30.0, 30.0), "roll_rate": (-2000.0, 2000.0)}


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def _design(sc: Any) -> dict:
    m = sc.session.module("design")
    d = m.get("inputs")
    if not isinstance(d, dict) or not isinstance(d.get("rocket"), dict):
        raise RouteError("NO_ROCKET", "the project has no rocket yet", "the Aerodynamics page analyses the project's rocket",
                         "import an OpenRocket .ork file, open an example, or build the rocket in the Rocket Designer", "design",
                         status=409)
    from ..design.model import DesignError, normalize_design
    try:
        return normalize_design(d)
    except DesignError as exc:
        raise RouteError(exc.code, exc.message, "the stored rocket does not pass the design checks", exc.fix or "fix the rocket",
                         str(exc.as_dict().get("field") or ""), status=422) from None


def _num(body: dict, key: str, default: float, lo: float, hi: float) -> float:
    v = body.get(key, default)
    if v is None:
        v = default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise RouteError("BAD_VALUE", f"{key} must be a finite number", "", f"give a number from {lo} to {hi}", key)
    v = float(v)
    if not lo <= v <= hi:
        raise RouteError("OUT_OF_RANGE", f"{key} {v:g} is outside {lo:g}..{hi:g}", "the methods are not defined there",
                         f"give a value from {lo:g} to {hi:g}", key)
    return v


def _motors(body: dict) -> dict | None:
    mot = body.get("motors")
    if mot is None:
        return None
    if not isinstance(mot, dict):
        raise RouteError("BAD_VALUE", "motors must be an object {mount id: motor}", "", "", "motors")
    keys = ("launch_mass_kg", "burnout_mass_kg", "length_m", "launch_cg_m", "burnout_cg_m")
    out = {}
    for k, m in mot.items():
        if not isinstance(m, dict) or any(not isinstance(m.get(x), (int, float)) or not math.isfinite(float(m.get(x))) for x in keys):
            raise RouteError("BAD_MOTOR", f"motor for mount {k}: needs {', '.join(keys)}", "", "", "motors")
        out[str(k)] = {x: float(v) for x, v in m.items() if isinstance(v, (int, float))}
    return out


def state(sc: Any) -> dict:
    """GET /v1/aero/state."""
    try:
        d = _design(sc)
    except RouteError as exc:
        return {"has_design": False, "why": exc.message, "fix": exc.fix}
    aero = sc.session.module("aero")
    src = ((aero.get("inputs") or {}).get("flight_source") or {}) if isinstance(aero.get("inputs"), dict) else {}
    from ..aero.imported import has_curve
    table, flow = _imported(sc), _flow_table(sc)
    has = {k: has_curve(table, k) for k in ("cd", "cna")}
    cfgs = [{"id": c.get("id"), "name": c.get("name") or c.get("id"), "default": bool(c.get("default")),
             "stages_active": c.get("stages_active")} for c in d.get("configurations") or []]
    return {"has_design": True, "name": d["rocket"].get("name", ""), "configurations": cfgs,
            "flight_source": {"cd": src.get("cd", "builtin"), "cna": src.get("cna", "builtin")},
            "sources": [{"id": "builtin", "label": "Built-in estimate (extended Barrowman, Niskanen drag build-up)", "available": True},
                        {"id": "imported", "label": f"Imported table: {table['name']}" if table else "Imported table (RASAero, CSV): none yet",
                         "available": any(has.values()), "curves": has},
                        {"id": "cfd", "label": f"CFD, {flow['name']}" if flow else "CFD (Flowfield Studio): none yet", "available": bool(flow), "curves": {"cd": bool(flow), "cna": False},
                         "why": {"cd": "" if flow else NO_FLOW_TABLE, "cna": NO_NORMAL_FORCE}}],
            "imported": _clean(_imported_view(table, d)) if table else None, "cfd": _clean(_flow_view(flow, d)) if flow else None, "status": aero.get("status")}


NO_FLOW_TABLE = "run a sweep round the outside of the rocket in Flowfield Studio and send it to Aerodynamics"
NO_NORMAL_FORCE = "the flow has no angle of attack, so it has no normal force"


def _flow_table(sc: Any) -> dict | None:
    """AER-04 (T29): the drag table sent from Flowfield Studio, None without one."""
    inputs = sc.session.inputs_of("aero")
    t = inputs.get("cfd") if isinstance(inputs, dict) else None
    return t if isinstance(t, dict) and t.get("mach") else None


def _flow_view(table: dict, design: dict) -> dict:
    """The drag table as the page draws it: the whole coefficient at the table's own Mach numbers, and whether the rocket still has the outside the table belongs to."""
    from ..aero import drag as dg
    from ..aero import flowfield as ff
    from ..aero import geometry as geo
    from ..aero import module as am
    m = geo.build(design, am.configuration(design, None)[0])
    c = ff.flight_curve(m, table, table["mach"], dg.isa(table.get("altitude_m") or 0.0))
    return {"name": table["name"], "rows": len(table["mach"]), "mach": c["mach"], "cd": c["power_off"], "cd_body_pressure": c["body_pressure"], "altitude_m": table.get("altitude_m") or 0.0, "cells": table.get("cells"),
            "left_out_points": table.get("left_out_points") or [], "other_shape": ff.changed(m, table)}


def _imported(sc: Any) -> dict | None:
    """AER-04: the project's imported table, None without one."""
    inputs = sc.session.module("aero").get("inputs")
    t = inputs.get("imported") if isinstance(inputs, dict) else None
    return t if isinstance(t, dict) and t.get("mach") else None


def _imported_view(table: dict, design: dict) -> dict:
    """The table as the page draws it: the CP in metres also when the file gave it in % of the length."""
    from ..aero import geometry as geo
    m = geo.build(design, None)
    cp = table.get("cp_m") or ([m.x_front + p / 100.0 * m.length for p in table["cp_percent"]] if table.get("cp_percent") else None)
    return {"name": table.get("name") or "table", "rows": len(table["mach"]), "mach": table["mach"], "cd": table.get("cd_off"),
            "cd_power_on": table.get("cd_on"), "cna": table.get("cna_per_rad"), "cp_x_m": cp, "columns": table.get("columns") or {},
            "notes": table.get("notes") or [], "alpha_deg": table.get("alpha_deg")}


def analyze(sc: Any, body: dict) -> dict:
    """POST /v1/aero/analyze."""
    from ..aero import module as am
    from ..design.model import DesignError
    d = _design(sc)
    try:
        r = am.analyze(d, body.get("configuration"), _motors(body), _num(body, "mach", 0.3, 0.01, 5.0),
                       _num(body, "alpha_deg", 0.0, -30.0, 30.0), _num(body, "roll_rate", 0.0, -2000.0, 2000.0),
                       _num(body, "crosswind_m_s", 0.0, 0.0, 60.0), body.get("speed_m_s"), _num(body, "altitude_m", 0.0, -500.0, 20000.0))
    except DesignError as exc:
        raise RouteError(exc.code, exc.message, "", exc.fix, str(exc.as_dict().get("field") or ""), status=422) from None
    return _clean(r)


def sweep(sc: Any, body: dict) -> dict:
    """POST /v1/aero/sweep."""
    from ..aero import module as am
    var = body.get("variable")
    if var not in VARIABLES:
        raise RouteError("BAD_VARIABLE", f"variable must be one of {', '.join(VARIABLES)}", "", "", "variable")
    lo, hi = VARIABLES[var]
    a = _num(body, "start", lo if var != "mach" else 0.05, lo, hi)
    b = _num(body, "stop", {"mach": 2.0, "alpha": 15.0, "roll_rate": 100.0}[var], lo, hi)
    n = int(_num(body, "points", 41, 2, SWEEP_POINTS_MAX))
    if b <= a:
        raise RouteError("BAD_RANGE", "stop must be above start", "", "swap the two values", "stop")
    vals = [a + (b - a) * i / (n - 1) for i in range(n)]
    d = _design(sc)
    r = am.sweep(d, var, vals, body.get("configuration"), _num(body, "mach", 0.3, 0.01, 5.0),
                 _num(body, "alpha_deg", 0.0, -30.0, 30.0), _num(body, "roll_rate", 0.0, -2000.0, 2000.0),
                 _num(body, "altitude_m", 0.0, -500.0, 20000.0), _motors(body))
    table, flow = _imported(sc), _flow_table(sc)
    if table and var == "mach":                                  # UX-AE2 (T22): the imported curves at the sweep's Mach numbers
        t = _imported_view(table, d)
        r["overlays"] = [{"id": "imported", "label": f"Imported table: {t['name']}",
                          **{k: _at(vals, t["mach"], t[k]) for k in ("cd", "cd_power_on", "cna", "cp_x_m") if t.get(k)}}]
    if flow and var == "mach":                                   # UX-AE2 (T29): the drag with the flow field's table, where the table reaches
        r["overlays"] = [*(r.get("overlays") or []), _flow_overlay(flow, d, vals, body)]
    return _clean(r)


def _flow_overlay(table: dict, design: dict, machs: list, body: dict) -> dict:
    from ..aero import drag as dg
    from ..aero import flowfield as ff
    from ..aero import geometry as geo
    from ..aero import module as am
    from ..aero import stability as st
    m = geo.build(design, am.configuration(design, body.get("configuration"))[0])
    c = ff.flight_curve(m, table, machs, dg.isa(_num(body, "altitude_m", 0.0, -500.0, 20000.0)), st.motor_base_areas(design, m, _motors(body)))
    lo, hi = table["mach"][0], table["mach"][-1]
    at = {round(x, 6): k for k, x in enumerate(c["mach"])}
    return {"id": "cfd", "label": f"CFD, {table['name']}", **{name: [c[key][at[round(float(x), 6)]] if lo <= x <= hi else None for x in machs] for name, key in (("cd", "power_off"), ("cd_power_on", "power_on"))}}


def _at(x: list, xs: list, ys: list) -> list:
    """The table at x, linear between its rows, None outside it."""
    import numpy as np
    return [float(np.interp(v, xs, ys)) if xs[0] <= v <= xs[-1] else None for v in x]


def source(sc: Any, body: dict) -> dict:
    """POST /v1/aero/source: the source the flight uses for each curve (AE2)."""
    from ..aero.imported import has_curve
    choice = {}
    for k in ("cd", "cna"):
        v = body.get(k, "builtin")
        if v not in SOURCES:
            raise RouteError("SOURCE_UNAVAILABLE", f"{k}: source {str(v)[:40]!r} is not available", "a curve comes from the built-in estimate, an imported table or CFD", "choose one of these", k, status=422)
        if v == "cfd" and k == "cna":
            raise RouteError("SOURCE_UNAVAILABLE", "cna: CFD gives no normal force", NO_NORMAL_FORCE, "choose the built-in estimate or an imported table", k, status=422)
        if v == "cfd" and _flow_table(sc) is None:
            raise RouteError("SOURCE_UNAVAILABLE", "cd: the project has no drag table from a flow field", "the flight needs the whole curve", NO_FLOW_TABLE, k, status=422)
        if v == "imported" and not has_curve(_imported(sc), k):
            what = "drag (Cd)" if k == "cd" else "normal force (CN_alpha)"
            raise RouteError("SOURCE_UNAVAILABLE", f"{k}: the project has no imported {what} curve", "the flight needs the whole curve",
                             "import a table that has it, or choose the built-in estimate", k, status=422)
        choice[k] = v
    aero = sc.session.module("aero")
    inputs = dict(aero.get("inputs") or {}) if isinstance(aero.get("inputs"), dict) else {}
    inputs["flight_source"] = choice
    sc.session.set_inputs("aero", inputs=inputs)
    return state(sc)


GET = {"/v1/aero/state": state}
POST = {"/v1/aero/analyze": analyze, "/v1/aero/sweep": sweep, "/v1/aero/source": source}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a /v1/aero/ route; False when the path is not one."""
    if not path.startswith("/v1/aero/"):
        return False
    sc = handler.sc
    if path in GET:
        if method != "GET":
            handler._err(405, "METHOD", f"use GET on {path}")
            return True
        handler._json(200, GET[path](sc))
        return True
    if path in POST:
        if method != "POST":
            handler._err(405, "METHOD", f"use POST on {path}")
            return True
        handler._json(200, POST[path](sc, handler._body()))
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
