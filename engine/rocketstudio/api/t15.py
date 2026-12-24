"""Sidecar side of the Flight page (T15; UI_SPEC 5.12 UX-F1..F4, UX-F8, 5.22 UX-MP1; FLT-01..04, 06, 09, 10, 11, 15, 17, 18;
SET-04 Settings > Launch site defaults).

Every number the page shows is the flight module's solved result (rocketstudio.flight.module through the pipeline, job
project.solve in the flight engine worker) or, for the warnings, the ceiling and the summary-card colours, their evaluation
against the project's SET-09 limits when read (rocketstudio.flight.checks), so a changed limit changes them at once and stales
nothing. Expressions of the plot builder are evaluated here (rocketstudio.flight.expressions). The page computes nothing.

Routes (SI; errors {code, message, why, fix, field})
  GET  /v1/flight/state            the result without its series (status Solved / Stale / Unsolved, why), summary cards with their
                                   verdicts (T16: and each card's Monte Carlo sigma and runs while that result is fresh, UX-C19),
                                   events, warnings and markers, ceiling (T16: with the Monte Carlo 3-sigma apogee), failure modes,
                                   the catalogue and presets,
                                   a decimated trajectory for the 2-D view and ground track, the environment (resolved, profile),
                                   the flight inputs, the configurations, the launch-site default; why the page is empty
  POST /v1/flight/solve            {} solve flight (creates the aero, environment (from the SET-04 default), recovery and flight
                                   inputs first if the project has none, one undo step): 202 {job_id}
  POST /v1/flight/inputs           {inputs}: modules.flight.inputs (FlightInputs), one undo step
  POST /v1/flight/environment      {inputs}: modules.environment.inputs (EnvironmentInputs), one undo step
  POST /v1/flight/atmosphere       {text, name?, apply?}: parse a custom atmosphere CSV (FLT-02); with apply the rows (and its wind
                                   columns, as the wind table) are written to the environment, one undo step
  POST /v1/flight/series           {vars: [id], expressions?: [text]}: the time and the requested series (and expressions' values
                                   with their units), from the solved result
  POST /v1/flight/expression       {expr}: syntax and unit check (position of an error); values too when the flight is solved
  GET  /v1/flight/site_default     SET-04 launch-site default (user preference "launch_site") and the fields it can hold
  POST /v1/flight/site_default     {default}: set it (or null to clear it); new projects' environments start from it
"""

from __future__ import annotations

import copy
import math
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .t14 import _clean, _design, _limits, _parse, _session_err
from .ui_routes import RouteError

TRAJ_MAX = 1500
RING_STEPS = (10.0, 20.0, 50.0, 100.0, 200.0, 500.0, 1000.0, 2000.0, 5000.0)


def _configs(sc: Any, inputs: dict | None) -> tuple[str | None, list[dict]]:
    ml = sc.session.inputs_of("motor_library") or {}
    cfgs = [{"id": c.get("id"), "name": c.get("name") or c.get("id")} for c in ml.get("configurations") or [] if isinstance(c, dict)]
    want = (inputs or {}).get("configuration") if isinstance(inputs, dict) else None
    if want and any(c["id"] == want for c in cfgs):
        return want, cfgs
    act = ml.get("active")
    return (act if any(c["id"] == act for c in cfgs) else (cfgs[0]["id"] if cfgs else None)), cfgs


def _decimate(t: list, cols: dict, n: int = TRAJ_MAX) -> dict:
    m = len(t)
    idx = np.unique(np.linspace(0, m - 1, min(n, m)).round().astype(int)) if m else np.array([], int)
    return {"t": [t[i] for i in idx], **{k: [v[i] for i in idx] for k, v in cols.items()}}


def ring_step(extent_m: float) -> float:
    """UX-MP1: range-ring spacing, about four rings out to the farthest point (user may override)."""
    for s in RING_STEPS:
        if extent_m / s <= 5.0:
            return s
    return RING_STEPS[-1]


def _view(values: dict | None, status: str | None) -> dict:
    """The result as the page needs it: without the series (fetched per plot), with a decimated trajectory."""
    if not values or "summary" not in values:
        return {}
    out = {k: copy.deepcopy(v) for k, v in values.items() if k not in ("series",)}
    from ..plugins import marks_of
    if marks_of(values):
        out["marks"] = marks_of(values)                                               # T25 (FLT-16)
    s = values.get("series") or {}
    V = s.get("vars") or {}
    cols = {k: V[k] for k in ("altitude", "x_east", "y_north", "range") if k in V}
    out["trajectory"] = _decimate(s.get("t") or [], cols)
    pts = [(x, y) for x, y in zip(cols.get("x_east") or [], cols.get("y_north") or []) if x is not None and y is not None]
    fm = (values.get("failure") or {}).get("modes") or []
    for m in fm:
        for e in ("6dof", "3dof"):
            if (m.get(e) or {}).get("impact_m"):
                pts.append(tuple(m[e]["impact_m"]))
    ext = max([math.hypot(x, y) for x, y in pts] + [1.0])
    out["ground"] = {"extent_m": ext, "ring_step_m": ring_step(ext), "north_up": True,
                     "background": None, "background_note": "offline grid (no map tiles are downloaded; a user-supplied MBTiles or GeoTIFF "
                                                             "background arrives with the map import, UX-MP1)"}
    return out


def _credibility(view: dict | None) -> dict | None:
    """T17 (HLP-07 UI): the flight result's method and its textbook reference for the cards' credibility popover (UX-C17)."""
    if not view:
        return None
    from ..help.content import ref_text
    m = view.get("method") or {}
    return {"badge": view.get("badge"), "method_id": f"flight.{view.get('engine') or '6dof'}", "method_title": m.get("name"),
            "reference": ref_text("rocketpy2021"), "error": {}, "tolerance": {}, "validated_range": {}, "out_of_range": [],
            "verification": [], "input_sources": {}, **({"marks": view["marks"]} if view.get("marks") else {})}                         # T25 (FLT-16)


def state(sc: Any) -> dict:
    """GET /v1/flight/state."""
    from ..flight import checks, environment, module as fmod
    from ..recovery import limits, safety
    stored, lim = _limits(sc)
    d = _design(sc)
    env_raw = sc.session.inputs_of("environment")
    try:
        env = environment.resolve(env_raw or {})
        env_err = None
    except ValidationError as exc:
        env, env_err = environment.resolve({}), str(exc.errors()[0].get("msg"))

    def pick(values, rstatus, status, why, error):
        vals = values if rstatus == "solved" else None
        return {"view": _view(vals, status), "status": status, "why": why, "error": error if rstatus == "failed" else None,
                "values": vals and {k: vals[k] for k in ("summary", "measures", "series", "events", "deployments") if k in vals}}

    pk = sc.session.peek("flight", pick)
    vals = pk["values"]
    from . import t16
    ceil = checks.ceiling(vals, env, lim, t16.mc_for_ceiling(sc))                   # T16: the Monte Carlo 3-sigma apogee (FLT-18)
    warns = checks.warnings(vals, lim, ceil) if vals else []
    cards = checks.cards(vals, lim, ceil) if vals else safety.evaluate({}, lim)
    view = pk["view"]
    env["profile"] = environment.sample(env, (view.get("summary") or {}).get("apogee_agl_m") if view else None)
    finp = sc.session.inputs_of("flight")
    cfg, cfgs = _configs(sc, finp)
    try:
        resolved_inputs = _full(fmod.FlightInputs.model_validate(finp or {}))
    except ValidationError:
        resolved_inputs = None
    out: dict[str, Any] = {
        "has_design": d is not None, "status": pk["status"], "why_stale": pk["why"], "result": view or None, "error": pk["error"],
        "cards": cards, "cards_summary": safety.summary(cards), "warnings": warns, "markers": checks.markers(view, warns) if view else [],
        "ceiling": ceil, "guidance": safety.GUIDANCE, "limits": lim, "limits_stored": stored, "titles": limits.TITLES,
        "environment": env, "environment_inputs": env_raw, "environment_error": env_err, "inputs": finp, "inputs_resolved": resolved_inputs,
        "configuration": cfg, "configurations": cfgs, "site_default": (sc.prefs.get() or {}).get("launch_site"),
        "failure_titles": fmod.FAILURE_TITLES, "engines": ["6dof", "3dof"],
        "mc": t16.card_block(sc),                                                 # T16 UX-C19: +-1 sigma on the cards when fresh
        "credibility": _credibility(view),                                        # T17 HLP-07 UI: the cards' credibility popover
    }
    if d is None:
        out.update(why="the project has no rocket yet", fix="import an OpenRocket .ork file, open an example, or build the rocket in the "
                   "Rocket Designer")
        return _clean(out)
    from ..recovery.module import devices_of
    out["devices"] = [{k: x.get(k) for k in ("id", "name", "kind", "event", "altitude_m", "delay_s", "cda_m2", "per_configuration")}
                      for x in devices_of(d, cfg, None)]
    out["has_motor"] = bool(cfgs)
    if not cfgs:
        out.update(why="the rocket has no motor yet", fix="select the motor mount in the Rocket Designer, then Choose motor")
    out["rocket"] = d["rocket"].get("name", "")
    return _clean(out)


def _full(model) -> dict:
    """Every field of an AsGiven model with its default (the page shows the defaults it would fly)."""
    def walk(m):
        out = {}
        for k in type(m).model_fields:
            v = getattr(m, k)
            out[k] = walk(v) if isinstance(v, BaseModel) else [walk(x) if isinstance(x, BaseModel) else copy.deepcopy(x) for x in v] if isinstance(v, list) else copy.deepcopy(v)
        return out
    return walk(model)


def solve(sc: Any, body: dict) -> dict:
    """POST /v1/flight/solve: create missing inputs (one undo step; the environment from the SET-04 default), then the job."""
    from ..core.settings_file import module_defaults
    from .session import SessionError
    if _design(sc) is None:
        raise RouteError("NO_ROCKET", "the project has no rocket yet", "the flight flies the project's rocket", "build or import a rocket first",
                         "design", status=409)
    missing = {m: {} for m in ("aero", "recovery", "flight") if sc.session.inputs_of(m) is None}
    prefs = sc.prefs.get() or {}
    for m in ("flight", "mc"):
        if m in missing:
            missing[m] = module_defaults(prefs, m)                                          # T25 (SET-03): {} unless the user set defaults of their own
    if sc.session.inputs_of("environment") is None:
        try:
            missing["environment"] = module_defaults(prefs, "environment")
        except Exception:  # noqa: BLE001 - a bad stored default never blocks a flight: ISA defaults
            missing["environment"] = {}
    try:
        if missing:
            sc.session.set_many(missing)
        jid = sc.submit_job("project.solve", {"module": "flight"})
    except SessionError as exc:
        raise _session_err(exc) from None
    return {"job_id": jid, "kind": "project.solve", "created": sorted(missing)}


def set_inputs(sc: Any, body: dict) -> dict:
    """POST /v1/flight/inputs."""
    from ..flight.module import FlightInputs
    from .session import SessionError
    raw = body.get("inputs")
    if not isinstance(raw, dict):
        raise RouteError("BAD_REQUEST", "inputs must be an object", "", "send {inputs: {...}}", "inputs", status=422)
    m = _parse(FlightInputs, raw)
    try:
        sc.session.set_inputs("flight", inputs=m.model_dump(mode="python"))
    except SessionError as exc:
        raise _session_err(exc) from None
    return state(sc)


def set_environment(sc: Any, body: dict) -> dict:
    """POST /v1/flight/environment (the same module the Recovery tab edits)."""
    from ..flight.environment import EnvironmentInputs
    from .session import SessionError
    raw = body.get("inputs")
    if not isinstance(raw, dict):
        raise RouteError("BAD_REQUEST", "inputs must be an object", "", "send {inputs: {...}}", "inputs", status=422)
    m = _parse(EnvironmentInputs, raw)
    try:
        sc.session.set_inputs("environment", inputs=m.model_dump(mode="python"))
    except SessionError as exc:
        raise _session_err(exc) from None
    return state(sc)


class CsvReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=2_000_000)
    name: str = Field("custom.csv", max_length=200)
    apply: bool = False


def atmosphere(sc: Any, body: dict) -> dict:
    """POST /v1/flight/atmosphere (FLT-02): parse a CSV; with apply, write it to the environment (one undo step)."""
    from ..flight import environment
    from .session import SessionError
    r = _parse(CsvReq, body)
    env_raw = copy.deepcopy(sc.session.inputs_of("environment") or {})
    elev = float(((env_raw.get("site") or {}).get("elevation_m")) or 0.0)
    try:
        parsed = environment.parse_csv(r.text, elev)
    except environment.CsvError as exc:
        d = exc.as_dict()
        raise RouteError(d["code"], d["message"], d["why"], d["fix"], d["field"], status=422) from None
    out = {"rows": len(parsed["rows"]), "wind_levels": len(parsed["wind_levels"]), "warnings": parsed["warnings"],
           "from_m": parsed["rows"][0]["altitude_asl_m"], "to_m": parsed["rows"][-1]["altitude_asl_m"], "applied": False}
    if r.apply:
        env_raw["atmosphere"] = {"model": "custom", "rows": parsed["rows"], "source": r.name}
        if parsed["wind_levels"]:
            env_raw["wind"] = {"levels": parsed["wind_levels"]}
        m = _parse(environment.EnvironmentInputs, env_raw)
        try:
            sc.session.set_inputs("environment", inputs=m.model_dump(mode="python"))
        except SessionError as exc:
            raise _session_err(exc) from None
        out["applied"] = True
    return _clean(out)


class SeriesReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vars: list[str] = Field(default_factory=list, max_length=12)
    expressions: list[str] = Field(default_factory=list, max_length=4)


def series(sc: Any, body: dict) -> dict:
    """POST /v1/flight/series (FLT-10): t and the requested variables (and expressions) of the solved flight."""
    from ..flight import expressions as ex
    from ..flight.series import BY_ID
    r = _parse(SeriesReq, body)

    def pick(values, rstatus, status, why, error):
        if rstatus != "solved" or not values or "series" not in values:
            return None
        s = values["series"]
        need = set(r.vars)
        if r.expressions:
            need |= set(s["vars"])
        return {"t": list(s["t"]), "vars": {k: list(s["vars"][k]) for k in need if k in s["vars"]}, "status": status}

    got = sc.session.peek("flight", pick)
    if got is None:
        raise RouteError("NOT_SOLVED", "the flight has no result yet", "", "run the flight", "flight", status=409)
    out = {"t": got["t"], "vars": {}, "units": {}, "status": got["status"], "expressions": []}
    for v in r.vars:
        if v == "t":
            continue
        if v not in got["vars"]:
            raise RouteError("UNKNOWN_VARIABLE", f"no variable {v!r} in this flight", "", "pick one from the list", "vars", status=422)
        out["vars"][v] = got["vars"][v]
        out["units"][v] = BY_ID[v][4] if v in BY_ID else "1"
    if r.expressions:
        arr = {"t": np.asarray(got["t"], float), **{k: np.asarray([np.nan if x is None else x for x in vv], float) for k, vv in got["vars"].items()}}
        for e in r.expressions:
            try:
                res = ex.evaluate(e, arr)
                out["expressions"].append({"expr": e, "ok": True, "unit": res["unit"], "values": res["values"].tolist()})
            except ex.ExprError as exc:
                out["expressions"].append({"expr": e, "ok": False, "error": exc.message, "position": exc.position, "kind": exc.kind})
    return _clean(out)


class ExprReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expr: str = Field(max_length=400)


def expression(sc: Any, body: dict) -> dict:
    """POST /v1/flight/expression (FLT-10): the live syntax and unit check."""
    from ..flight import expressions as ex
    from ..flight.series import CATALOGUE
    r = _parse(ExprReq, body)
    return _clean(ex.check(r.expr, [c[0] for c in CATALOGUE if c[0] != "t"]))


def site_default_get(sc: Any) -> dict:
    from ..flight.environment import SITE_DEFAULT_KEYS
    return {"default": (sc.prefs.get() or {}).get("launch_site"), "fields": list(SITE_DEFAULT_KEYS),
            "note": "new projects' launch environment starts from this default (SET-04); the open project keeps its own"}


class SiteReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default: dict[str, float | None] | None = None


def site_default_set(sc: Any, body: dict) -> dict:
    r = _parse(SiteReq, body)
    d = {k: v for k, v in (r.default or {}).items() if v is not None}
    sc.prefs.update({"launch_site": d})
    return site_default_get(sc)


GET = {"/v1/flight/state": state, "/v1/flight/site_default": site_default_get}
POST = {"/v1/flight/solve": solve, "/v1/flight/inputs": set_inputs, "/v1/flight/environment": set_environment,
        "/v1/flight/atmosphere": atmosphere, "/v1/flight/series": series, "/v1/flight/expression": expression,
        "/v1/flight/site_default": site_default_set}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a /v1/flight/ route; False when the path is not one."""
    if not path.startswith("/v1/flight/"):
        return False
    sc = handler.sc
    if method == "GET" and path in GET:
        handler._json(200, GET[path](sc))
        return True
    if method == "POST" and path in POST:
        out = POST[path](sc, handler._body())
        handler._json(202 if path == "/v1/flight/solve" else 200, out)
        return True
    if path in GET or path in POST:
        handler._err(405, "METHOD", f"{method} not allowed on {path}")
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
