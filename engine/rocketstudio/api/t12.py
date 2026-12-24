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
  POST /v1/aero/source     {cd, cna}: the source each curve used by the flight comes from (AE2 radio); "builtin"
                           is the only source until imported tables (T22, AER-04) and CFD (T29) exist; stored in
                           modules.aero.inputs.flight_source (one undo step)
"""

from __future__ import annotations

import math
from typing import Any

from .ui_routes import RouteError

SOURCES = ("builtin",)                       # T22 adds "imported", T29 "cfd" (AER-04)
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
    cfgs = [{"id": c.get("id"), "name": c.get("name") or c.get("id"), "default": bool(c.get("default")),
             "stages_active": c.get("stages_active")} for c in d.get("configurations") or []]
    return {"has_design": True, "name": d["rocket"].get("name", ""), "configurations": cfgs,
            "flight_source": {"cd": src.get("cd", "builtin"), "cna": src.get("cna", "builtin")},
            "sources": [{"id": "builtin", "label": "Built-in estimate (extended Barrowman, Niskanen drag build-up)", "available": True},
                        {"id": "imported", "label": "Imported table (RASAero, CSV): T22", "available": False},
                        {"id": "cfd", "label": "CFD (Flowfield Studio): T29", "available": False}],
            "status": aero.get("status")}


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
    return _clean(r)


def source(sc: Any, body: dict) -> dict:
    """POST /v1/aero/source: the source the flight uses for each curve (AE2)."""
    choice = {}
    for k in ("cd", "cna"):
        v = body.get(k, "builtin")
        if v not in SOURCES:
            raise RouteError("SOURCE_UNAVAILABLE", f"{k}: source {v!r} is not available", "only the built-in estimate exists until "
                             "imported tables (T22) and CFD (T29)", "choose the built-in estimate", k, status=422)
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
