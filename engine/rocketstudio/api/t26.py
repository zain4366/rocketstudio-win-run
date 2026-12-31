"""Sidecar side of the liquid engine (T26; LIQ-01 to LIQ-08, LIQ-10, LIQ-12, LIQ-14 to LIQ-17, STR-03; ADR-029). The pages are T27; these routes
give them the engine. Solving goes through the generic project solve (POST /v1/project/solve {module: "liquid"}, job project.solve), so the
engine runs through the stale graph like every other module. Units SI; errors {code, message, why, fix, field}.

Routes
  GET  /v1/liquid/options     propellants with what the app knows about each, injector elements, cycles, targets, valves, wall and tank materials, labels
  GET  /v1/liquid/defaults    starting engines (?preset=...), one per way of feeding
  GET  /v1/liquid/view        the project's engine: inputs, status, values, warnings, credibility, the section drawing
  POST /v1/liquid/inputs      {inputs}: check and write the project's engine (one undo step)
  POST /v1/liquid/evaluate    {inputs} or {}: solve without storing anything
  POST /v1/liquid/contour     {inputs} or {}: the wall contour and the section drawing (the solved engine's, or that of the inputs)
  POST /v1/liquid/heat        {inputs} or {}: heat flux and jacket along the wall as a table with units, and as CSV text
  POST /v1/liquid/cycles      {inputs} or {}: all five pump cycles for one engine, each balanced or refused with the greatest chamber pressure
  POST /v1/liquid/stability   {source: "liquid" | "hybrid", dead_time_s?}: LIQ-12 for the project's solved engine or hybrid motor
"""

from __future__ import annotations

import copy
import csv
import io
import math
from typing import Any

from .ui_routes import RouteError

MODULE = "liquid"


def _err(exc: Any, status: int = 422) -> RouteError:
    d = exc.as_dict()
    return RouteError(d["code"], d["message"], d["why"], d["fix"], d["field"], status=status)


def options(sc: Any, q: dict) -> dict:
    from ..design import materials as dm
    from ..liquid import cycles, injector, library, module, performance
    from ..structures import materials as sm
    d = library.data()
    prop = []
    from ..propellants import library as plib
    role = {r["id"]: r["role"] for r in plib.bundled()["library"]["liquids"]}
    for r in d["propellants"]:
        prop.append({"id": r["id"], "role": role.get(r["id"]), "phase": r["phase"], "T_K": r["T_K"], "note": r.get("note", ""), "source": library.source(r["source"]), "can_cool": role.get(r["id"]) == "fuel" and bool(r.get("fluid")), "can_film": role.get(r["id"]) == "fuel" and bool(r.get("fluid"))})
    tanks = [{"name": r["name"], "density_kg_m3": r["density"], "strength_Pa": sm.value(sm.lookup(r["name"]), "tension_Pa")} for r in dm.records() if r["type"] == "bulk" and sm.lookup(r["name"])["listed"]]
    return {"propellants": prop, "elements": [{"id": k, "title": v} for k, v in injector.TITLES.items()], "cycles": [{"id": k, "title": v} for k, v in cycles.CYCLES.items()], "targets": list(performance.TARGETS), "valves": [{**v, "source": library.source(v["source"])} for v in d["valves"]],
            "wall_materials": [{"id": w["id"], "name": w.get("name") or w["id"], "service_K": w["service_K"], "source": library.source(w["source"])} for w in d["wall_materials"]], "tank_materials": tanks, "pressurants": [p["id"] for p in d["pressurants"]],
            "presets": [{"id": k, "title": v} for k, v in module.PRESETS.items()], "defaults": {"cstar_efficiency": performance.CSTAR_EFFICIENCY, "nozzle_efficiency": performance.NOZZLE_EFFICIENCY, "efficiency_source": performance.EFFICIENCY_SOURCE},
            "labels": {"cycle": cycles.LABEL, "other": "screening", "mass": "rough estimate"}}


def defaults(sc: Any, q: dict) -> dict:
    from ..liquid import module
    from ..liquid.library import LiquidError
    preset = (q.get("preset") or ["pressure_fed"])[0]
    try:
        return {"preset": preset, "inputs": module.default_inputs(preset), "presets": [{"id": k, "title": v} for k, v in module.PRESETS.items()]}
    except LiquidError as exc:
        raise _err(exc) from None


def _solved(sc: Any, mid: str) -> dict | None:
    """The module's values while they belong to its inputs; an outdated result counts as none."""
    m = sc.session.module(mid)
    return m["result"]["values"] if m["inputs"] is not None and m["status"] == "solved" else None


def view(sc: Any, q: dict) -> dict:
    from ..reports import pictures
    m = sc.session.module(MODULE)
    r = m.get("result") or {}
    v = r.get("values") if r.get("status") == "solved" else None
    return {"module": MODULE, "status": m["status"] if m["inputs"] is not None else "absent", "why": m.get("why"), "inputs": m["inputs"], "values": v, "warnings": r.get("warnings") or [], "credibility": r.get("credibility") or [], "error": r.get("error"),
            "picture": pictures.liquid(v)}


def _checked(raw: Any) -> Any:
    from ..liquid.module import LiquidInputs
    if not isinstance(raw, dict):
        raise RouteError("BAD_INPUTS", "give inputs {...}", field="inputs")
    try:
        return LiquidInputs.model_validate(raw)
    except Exception as exc:  # noqa: BLE001 - pydantic's message is the answer
        e = exc.errors()[0] if hasattr(exc, "errors") else {}
        loc = ".".join(str(x) for x in e.get("loc", ()))
        raise RouteError("BAD_INPUTS", f"{loc or 'inputs'}: {str(e.get('msg') or exc).removeprefix('Value error, ')}"[:300], why=str(exc)[:1500], field=loc or "inputs", status=422) from None


def set_inputs(sc: Any, body: dict) -> dict:
    _checked(body.get("inputs"))
    return sc.session.set_inputs(MODULE, None, copy.deepcopy(body["inputs"]))


def _inputs(sc: Any, body: dict) -> Any:
    raw = body.get("inputs")
    if raw is None:
        raw = sc.session.module(MODULE)["inputs"]
        if raw is None:
            raise RouteError("NO_ENGINE", "the project has no liquid engine yet", fix="start one from a preset", field="inputs", status=409)
    return _checked(raw)


def _solve(sc: Any, body: dict) -> dict:
    """Solve without the project: the answer still holds what the cycle comparison needs."""
    from ..liquid import engine, module
    from ..liquid.library import LiquidError
    try:
        return engine.solve(module.plain(_inputs(sc, body)))
    except LiquidError as exc:
        raise _err(exc) from None


def evaluate(sc: Any, body: dict) -> dict:
    v = _solve(sc, body)
    v.pop("_known")
    return {"values": v, "warnings": v.pop("warnings")}


def _values(sc: Any, body: dict) -> dict:
    """The project's own result while it is current, else a solve of the inputs."""
    m = sc.session.module(MODULE)
    if body.get("inputs") is None and m["status"] == "solved":
        return m["result"]["values"]
    return _solve(sc, body)


def contour(sc: Any, body: dict) -> dict:
    from ..reports import pictures
    v = _values(sc, body)
    return {"contour": v["contour"], "chamber": v["chamber"], "picture": pictures.liquid(v)}


HEAT_COLUMNS = (("x_m", "From the throat", "m"), ("r_m", "Radius", "m"), ("q_W_m2", "Heat flux", "W/m2"), ("adiabatic_wall_K", "Adiabatic wall", "K"), ("gas_T_K", "Gas", "K"), ("gas_p_Pa", "Gas pressure", "Pa"), ("film_effectiveness", "Film effectiveness", "1"))
JACKET_COLUMNS = (("x_m", "From the throat", "m"), ("wall_hot_K", "Wall, gas side", "K"), ("wall_cold_K", "Wall, coolant side", "K"), ("coolant_K", "Coolant", "K"), ("coolant_Pa", "Coolant pressure", "Pa"), ("coolant_velocity_m_s", "Coolant speed", "m/s"), ("q_W_m2", "Heat flux", "W/m2"))


def _table(cols: tuple, curves: dict) -> dict:
    head = [{"key": k, "title": t, "unit": u} for k, t, u in cols]
    out = io.StringIO()
    out.write("# screening\n")
    w = csv.writer(out, lineterminator="\n")                              # some titles hold a comma
    w.writerow([f"{t} [{u}]" for _, t, u in cols])
    w.writerows([f"{curves[k][i]:.8g}" for k, _, _ in cols] for i in range(len(curves["x_m"])))
    return {"columns": head, "values": {k: curves[k] for k, _, _ in cols}, "csv": out.getvalue()}


def heat(sc: Any, body: dict) -> dict:
    c = _values(sc, body)["cooling"]
    out: dict[str, Any] = {"label": "screening", "flux": None, "jacket": None}
    if c["flux"]:
        out["flux"] = {**_table(HEAT_COLUMNS, c["flux"]["curves"]), "wall_K": c["flux"]["wall_K"], "flux_max_W_m2": c["flux"]["flux_max_W_m2"], "heat_load_W": c["flux"]["heat_load_W"]}
    if c["jacket"]:
        out["jacket"] = {**_table(JACKET_COLUMNS, c["jacket"]["curves"]), "wall_max_K": c["jacket"]["wall_max_K"], "coolant_rise_K": c["jacket"]["coolant_rise_K"], "pressure_drop_Pa": c["jacket"]["pressure_drop_Pa"]}
    return out


def cycle_compare(sc: Any, body: dict) -> dict:
    """LIQ-17: every cycle for the engine as it is without one, so that a cycle that does not balance does not hide the others."""
    from ..liquid import cycles, engine, module
    from ..liquid.library import LiquidError
    d = module.plain(_inputs(sc, body))
    c = dict(d.get("cycle") or {})
    d["feed"] = {**(d.get("feed") or {}), "kind": "pump_fed"}
    try:                                                                # the engine and its jacket at the pressure of an electric pump: no turbine in the way
        v = engine.solve({**d, "cycle": {**c, "kind": "electric_pump"}, "tanks": {**(d.get("tanks") or {}), "burn_time_s": (d.get("tanks") or {}).get("burn_time_s") or 1.0}})
    except LiquidError as exc:
        raise _err(exc) from None
    known = v["_known"]
    if not (d.get("tanks") or {}).get("burn_time_s"):
        known["burn_time_s"] = None
    with engine.LOCK:
        rows = [engine.cycle_or_refusal(k, c, known) for k in cycles.CYCLES]
    return {"label": cycles.LABEL, "pc_Pa": v["operating"]["pc_Pa"], "rows": rows, "note": "The heated fuel is that of a jacket at the injector's pressure; a closed cycle runs its jacket at a higher one. Solve the engine with the cycle you choose."}


def stability(sc: Any, body: dict) -> dict:
    from ..liquid import stability as st
    from ..liquid.library import LiquidError
    src = body.get("source") or "liquid"
    if src not in ("liquid", "hybrid"):
        raise RouteError("BAD_SOURCE", f"unknown source {str(src)[:40]!r}", fix="liquid or hybrid", field="source")
    td = body.get("dead_time_s")
    if td is not None and (isinstance(td, bool) or not isinstance(td, (int, float)) or not math.isfinite(td) or td <= 0):
        raise RouteError("BAD_NUMBER", "dead_time_s must be a positive number", field="dead_time_s")
    v = _solved(sc, src)
    if v is None:
        raise RouteError("NOT_SOLVED", f"the {src} {'engine' if src == 'liquid' else 'motor'} has no result for its present inputs", fix="solve it first", field="source", status=409)
    try:
        if src == "hybrid":
            return {"source": src, **st.screen_hybrid(v, sc.session.module("hybrid")["inputs"], td)}
        s = v["stability"]
        lines = [{"stream": x["stream"], "length_m": x["length_m"], "sound_speed_m_s": x["sound_speed_m_s"]} for x in s["feed"]]
        shares = {x["stream"]: x["mdot_kg_s"] for x in v["injector"]["streams"]}
        total = sum(shares.values())
        return {"source": src, **st.screen(s["sound_speed_m_s"], s["diameter_m"], s["length_m"], v["operating"]["pc_Pa"], s["chugging"]["residence_s"], [{"stream": x["stream"], "share": shares[x["stream"]] / total, "dp_Pa": x["dp_Pa"]} for x in s["injector"]], td or s["chugging"]["dead_time_s"], lines)}
    except LiquidError as exc:
        raise _err(exc) from None


GET = {"/v1/liquid/options": options, "/v1/liquid/defaults": defaults, "/v1/liquid/view": view}
POST = {"/v1/liquid/inputs": set_inputs, "/v1/liquid/evaluate": evaluate, "/v1/liquid/contour": contour, "/v1/liquid/heat": heat, "/v1/liquid/cycles": cycle_compare, "/v1/liquid/stability": stability}


def handle(handler: Any, method: str, path: str, q: dict | None = None) -> bool:
    """Answer a /v1/liquid/ route; False when the path is not one."""
    if not path.startswith("/v1/liquid/"):
        return False
    sc = handler.sc
    if path in GET:
        if method != "GET":
            handler._err(405, "METHOD", f"use GET on {path}")
        else:
            handler._json(200, GET[path](sc, q or {}))
        return True
    if path in POST:
        if method != "POST":
            handler._err(405, "METHOD", f"use POST on {path}")
        else:
            body = handler._body()
            handler._json(200, POST[path](sc, body if isinstance(body, dict) else {}))
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
