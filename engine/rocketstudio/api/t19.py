"""Sidecar side of the hybrid motor engine (T19; HYB-01..05, HYB-08, HYB-09; ADR-019). The pages are T20; these routes give them
the engine. Solving goes through the generic project solve (POST /v1/project/solve {module: "hybrid"}, job project.solve), so the
hybrid module runs through the stale graph like every other module.

Routes (all SI; errors {code, message, why, fix, field})
  GET  /v1/hybrid/defaults     example inputs for each feed (simulate and sizing), the pairs with a thermochemistry grid, the feeds
  GET  /v1/hybrid/laws         the regression law library (HYB-03) with tested ranges, conditions and sources
  POST /v1/hybrid/law_curve    {law_id} or {law: {...custom...}}: the law over its tested range (data for T20's plot)
  POST /v1/hybrid/law_check    {law: {...}}: validate a custom law (the same rules as the library)
  POST /v1/hybrid/injector     {T1_K, P1_Pa, P2_Pa | dp_Pa: [...], cd, area_m2 | holes + hole_diameter_m}: Dyer with SPI and HEM
  POST /v1/hybrid/n2o          {T_K}: N2O saturation properties (CoolProp, Lemmon and Span 2006)
  GET  /v1/hybrid/review       the project's hybrid module: inputs, status, result values, warnings, credibility
  POST /v1/hybrid/inputs       {inputs}: validate and write the project's hybrid inputs (one undo step)
"""

from __future__ import annotations

import copy
import math
from typing import Any

from .ui_routes import RouteError

MODULE = "hybrid"


def _err(exc: Exception, status: int = 422) -> RouteError:
    d = exc.as_dict() if hasattr(exc, "as_dict") else {"code": "T19_ERROR", "message": str(exc)}
    return RouteError(str(d.get("code") or "T19_ERROR"), str(d.get("message") or exc), str(d.get("why") or ""),
                      str(d.get("fix") or ""), str(d.get("field") or ""), status=status)


def _num(body: dict, k: str, positive: bool = True) -> float:
    v = body.get(k)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or (positive and v <= 0):
        raise RouteError("BAD_NUMBER", f"{k} must be a positive number", field=k)
    return float(v)


def defaults(sc: Any) -> dict:
    from ..hybrid import apart, golden, grid, regression
    sims = {f: golden.demo_motor(f) for f in golden.DEMO_FEEDS}
    # a new motor starts with the tank model that passes the published test (ADR-037 decision 20); the sizing stays with the equilibrium tank, which needs no diameter
    feed = sims["n2o_blowdown"]["feed"]
    feed["tank"].update(model="liquid_vapour_apart", inner_diameter_m=0.12)
    feed["injector"]["cd_vapour"] = apart.CD_VAPOUR
    sizing = {}
    for f, tg in golden.SIZING_TARGETS.items():
        d = golden.demo_motor(f)
        d.update(mode="sizing", sizing=dict(tg))
        sizing[f] = d
    return {"simulate": sims, "sizing": sizing, "pairs": list(grid.PAIRS), "pairs_with_grid": grid.shipped(),
            "of_ranges": {p: [grid.OF_MIN[p], grid.OF_MAX] for p in grid.PAIRS},
            "feeds": ["constant", "n2o_blowdown", "gox_regulated", "n2o_pressurant"], "injector_models": ["dyer", "hem", "spi"], "tank_models": ["liquid_vapour_apart", "equilibrium"], "cd_vapour": apart.CD_VAPOUR,
            "laws": [r["id"] for r in regression.library()], "settings": {"dt_s": 0.001, "burn_end_fraction": 0.02}}


def laws(sc: Any) -> dict:
    from ..hybrid import regression
    return {"laws": regression.library(), "units": list(regression.UNITS)}


def law_curve(sc: Any, body: dict) -> dict:
    from ..hybrid import regression
    try:
        if body.get("law_id"):
            return regression.law_curve(str(body["law_id"]), int(body.get("points") or regression.CURVE_POINTS))
        if isinstance(body.get("law"), dict):
            return regression.law_curve(body["law"], int(body.get("points") or regression.CURVE_POINTS))
    except regression.RegressionError as exc:
        raise _err(exc) from None
    raise RouteError("BAD_LAW", "give law_id or law", field="law_id")


def law_check(sc: Any, body: dict) -> dict:
    from ..hybrid import regression
    try:
        return {"valid": True, "law": regression.validate_law(body.get("law") or {})}
    except regression.RegressionError as exc:
        return {"valid": False, "error": exc.as_dict()}


def injector_preview(sc: Any, body: dict) -> dict:
    from ..hybrid import injector, n2o
    T1, P1, cd = _num(body, "T1_K"), _num(body, "P1_Pa"), _num(body, "cd")
    if body.get("area_m2") is not None:
        area = _num(body, "area_m2")
    else:
        area = int(_num(body, "holes")) * math.pi * _num(body, "hole_diameter_m") ** 2 / 4.0
    dps = body.get("dp_Pa")
    p2s = [P1 - float(x) for x in dps] if isinstance(dps, list) else [_num(body, "P2_Pa")]
    if len(p2s) > 400:
        raise RouteError("TOO_MANY", "at most 400 points", field="dp_Pa")
    try:
        pv = n2o.sat(T1).p
        rows = []
        for p2 in p2s:
            f = injector.two_phase(T1, P1, p2, cd, area)
            rows.append(dict(f.as_dict(), P2_Pa=p2, dp_Pa=P1 - p2))
    except (injector.InjectorError, n2o.N2OError) as exc:
        raise _err(exc) from None
    return {"T1_K": T1, "P1_Pa": P1, "Pv_Pa": pv, "cd": cd, "area_m2": area, "points": rows, "properties": n2o.backend_label(),
            "method": "Dyer NHNE (Solomon 2011 form) with SPI and HEM (HYB-08)"}


def n2o_sat(sc: Any, body: dict) -> dict:
    from ..hybrid import n2o
    T = _num(body, "T_K")
    try:
        s = n2o.sat(T)
    except n2o.N2OError as exc:
        raise _err(exc) from None
    return {"T_K": T, "p_Pa": s.p, "rho_l_kg_m3": s.rho_l, "rho_v_kg_m3": s.rho_v, "h_l_J_kg": s.h_l, "h_v_J_kg": s.h_v,
            "s_l_J_kgK": s.s_l, "s_v_J_kgK": s.s_v, "source": n2o.backend_label()}


def review(sc: Any) -> dict:
    m = sc.session.module(MODULE)
    r = m.get("result") or {}
    return {"module": MODULE, "status": m["status"] if m["inputs"] is not None else "absent", "why": m.get("why"),
            "inputs": m["inputs"], "values": r.get("values") if r.get("status") == "solved" else None,
            "warnings": r.get("warnings") or [], "credibility": r.get("credibility") or [], "error": r.get("error")}


def set_inputs(sc: Any, body: dict) -> dict:
    from ..hybrid.module import HybridInputs
    inputs = body.get("inputs")
    if not isinstance(inputs, dict):
        raise RouteError("BAD_INPUTS", "give inputs {...}", field="inputs")
    try:
        HybridInputs.model_validate(inputs)
    except Exception as exc:  # noqa: BLE001 - pydantic's message is the answer
        raise RouteError("BAD_INPUTS", str(exc).splitlines()[0][:300], why=str(exc)[:1500], field="inputs", status=422) from None
    return sc.session.set_inputs(MODULE, None, copy.deepcopy(inputs))


GET = {"/v1/hybrid/defaults": defaults, "/v1/hybrid/laws": laws, "/v1/hybrid/review": review}
POST = {"/v1/hybrid/law_curve": law_curve, "/v1/hybrid/law_check": law_check, "/v1/hybrid/injector": injector_preview,
        "/v1/hybrid/n2o": n2o_sat, "/v1/hybrid/inputs": set_inputs}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a /v1/hybrid/ route; False when the path is not one."""
    if not path.startswith("/v1/hybrid/"):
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
