"""Sidecar side of the Structures & Recovery page's Recovery and Safety checks tabs and of Settings > Safety checks (T14;
UI_SPEC 5.11 UX-SR3, UX-SR4, 5.18; STR-04, 05, 06, 08, 09, 11, 12, 13, SET-09).

Every number the page shows is the recovery module's solved result (rocketstudio.recovery.module through the pipeline, job
project.solve) or, for the sizing calculator, rocketstudio.recovery.descent; the safety checks are evaluated against the
project's SET-09 limits when they are read (rocketstudio.recovery.safety), so a changed limit changes the verdict at once.
The page computes nothing itself.

Routes (SI; errors {code, message, why, fix, field})
  GET  /v1/recovery/state        the result (with its Solved / Stale / Unsolved status), the safety checks, the devices and
                                 their deployment for the configuration, the environment, the recovery inputs, the pin
                                 library, the configurations; why the page is empty when it is
  POST /v1/recovery/solve        {} solve recovery (creates the recovery, environment and aero inputs first if the project has
                                 none, one undo step): 202 {job_id}
  POST /v1/recovery/inputs       {inputs}: modules.recovery.inputs (RecoveryInputs), one undo step
  POST /v1/recovery/environment  {inputs}: modules.environment.inputs (EnvironmentInputs), one undo step
  POST /v1/recovery/size         {mass_kg, rate_m_s, cd, altitude_m?}: the parachute diameter for a target descent rate, its
                                 drag area and the main-descent guideline's verdict for that rate
  POST /v1/recovery/deploy       {id, event, altitude_m?, delay_s?, configuration?}: a device's deployment, for one motor
                                 configuration (deploy_by_config) or for all (deploy); a design edit, one undo step
  GET  /v1/safety/limits         the defaults (PLAN 8.8), the project's changes and the limits in force, with titles
  POST /v1/safety/limits         {patch: {check: {field: value}}} or {reset: true}: one undo step; stored only when set
"""

from __future__ import annotations

import copy
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .ui_routes import RouteError


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def _parse(model: type[BaseModel], body: Any):
    try:
        return model.model_validate(body if isinstance(body, dict) else {})
    except ValidationError as exc:
        e = exc.errors()[0]
        loc = ".".join(str(x) for x in e.get("loc", ()))
        raise RouteError("BAD_REQUEST", f"{loc or 'body'}: {e.get('msg')}", "the request does not match the route's schema",
                         "send the fields the route lists", loc, status=422) from None


def _session_err(exc) -> RouteError:
    d = exc.as_dict()
    return RouteError(d["code"], d["message"], d.get("why", ""), d.get("fix", ""), d.get("field", ""), status=getattr(exc, "status", 422))


def _design(sc: Any) -> dict | None:
    from ..design.model import DesignError, normalize_design
    d = sc.session.inputs_of("design")
    if not isinstance(d, dict) or not isinstance(d.get("rocket"), dict):
        return None
    try:
        return normalize_design(d)
    except DesignError:
        return None


def _limits(sc: Any) -> tuple[dict | None, dict]:
    from ..recovery import limits
    stored = sc.session.safety_stored()
    try:
        return stored, limits.resolve(stored)
    except limits.LimitError:
        return stored, limits.resolve(None)


def solid_limits(sc: Any) -> dict:
    """The solid motor's limits in force (SOL-15, T21a); the defaults when the stored ones cannot be used, as _limits."""
    from ..recovery import limits
    try:
        return limits.resolve_solid(sc.session.safety_stored())
    except limits.LimitError:
        return limits.resolve_solid(None)


def _active_config(sc: Any, rec_inputs: dict | None) -> tuple[str | None, list[dict]]:
    ml = sc.session.inputs_of("motor_library") or {}
    cfgs = [{"id": c.get("id"), "name": c.get("name") or c.get("id")} for c in ml.get("configurations") or [] if isinstance(c, dict)]
    want = (rec_inputs or {}).get("configuration") if isinstance(rec_inputs, dict) else None
    if want and any(c["id"] == want for c in cfgs):
        return want, cfgs
    act = ml.get("active")
    if act and any(c["id"] == act for c in cfgs):
        return act, cfgs
    return (cfgs[0]["id"] if cfgs else None), cfgs


def state(sc: Any) -> dict:
    """GET /v1/recovery/state."""
    from ..flight import environment
    from ..recovery import limits, module as rm, safety, shearpins
    stored, lim = _limits(sc)
    d = _design(sc)
    mod = sc.session.module("recovery")
    status = mod.get("status")
    res = mod.get("result") or {}
    values = res.get("values") if res.get("status") == "solved" else None
    if values is not None and "ascent" not in values:
        values = None                     # a placeholder result (the UI gallery's demo project) holds no recovery numbers
    measures = (values or {}).get("measures") or {}
    checks = safety.evaluate(measures, lim)
    env_raw = sc.session.inputs_of("environment")
    try:
        env = environment.resolve(env_raw or {})
        env_err = None
    except ValidationError as exc:
        env, env_err = environment.resolve({}), str(exc.errors()[0].get("msg"))
    env["profile"] = environment.sample(env, (values or {}).get("ascent", {}).get("apogee_m"))
    rec_inputs = mod.get("inputs")
    cfg, cfgs = _active_config(sc, rec_inputs)
    out: dict[str, Any] = {"has_design": d is not None, "status": status, "why_stale": mod.get("why") or [], "result": values,
                           "error": res.get("error") if res.get("status") == "failed" else None, "checks": checks,
                           "checks_summary": safety.summary(checks), "guidance": safety.GUIDANCE, "limits": lim, "limits_stored": stored,
                           "titles": limits.TITLES, "environment": env, "environment_inputs": env_raw, "environment_error": env_err,
                           "inputs": rec_inputs, "configuration": cfg, "configurations": cfgs,
                           "pins": shearpins.load_pins(), "pin_factors": dict(zip(("min", "max"), shearpins.env_factors()))}
    if d is None:
        out.update(why="the project has no rocket yet", fix="import an OpenRocket .ork file, open an example, or build the rocket in the "
                   "Rocket Designer", devices=[])
        return _clean(out)
    out["devices"] = rm.devices_of(d, cfg, None)
    out["has_motor"] = bool(cfgs)
    if not cfgs:
        out.update(why="the rocket has no motor yet", fix="select the motor mount in the Rocket Designer, then Choose motor")
    out["rocket"] = d["rocket"].get("name", "")
    return _clean(out)


def solve(sc: Any, body: dict) -> dict:
    """POST /v1/recovery/solve: create missing inputs (one undo step), then the pipeline job."""
    from ..core.settings_file import module_defaults
    from .session import SessionError
    if _design(sc) is None:
        raise RouteError("NO_ROCKET", "the project has no rocket yet", "recovery flies the project's rocket",
                         "build or import a rocket first", "design", status=409)
    missing = {m: module_defaults(sc.prefs.get() or {}, m) for m in ("aero", "environment", "recovery") if sc.session.inputs_of(m) is None}      # T25 (SET-03, SET-04)
    try:
        if missing:
            sc.session.set_many(missing)
        jid = sc.submit_job("project.solve", {"module": "recovery"})
    except SessionError as exc:
        raise _session_err(exc) from None
    return {"job_id": jid, "kind": "project.solve", "created": sorted(missing)}


def set_inputs(sc: Any, body: dict) -> dict:
    """POST /v1/recovery/inputs."""
    from ..recovery.module import RecoveryInputs
    from .session import SessionError
    raw = body.get("inputs")
    if not isinstance(raw, dict):
        raise RouteError("BAD_REQUEST", "inputs must be an object", "", "send {inputs: {...}}", "inputs", status=422)
    m = _parse(RecoveryInputs, raw)
    try:
        sc.session.set_inputs("recovery", inputs=m.model_dump(mode="python"))
    except SessionError as exc:
        raise _session_err(exc) from None
    return state(sc)


def set_environment(sc: Any, body: dict) -> dict:
    """POST /v1/recovery/environment."""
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


class SizeReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mass_kg: float = Field(gt=0, le=1e4)
    rate_m_s: float = Field(gt=0, le=200.0)
    cd: float = Field(gt=0, le=10.0)
    altitude_m: float = Field(0.0, ge=-500.0, le=30000.0)


def size(sc: Any, body: dict) -> dict:
    """POST /v1/recovery/size (STR-04): the diameter for a target descent rate at an altitude (ISA)."""
    from ..flight.atmosphere import ISA
    from ..recovery import descent, safety
    r = _parse(SizeReq, body)
    rho = ISA().at(r.altitude_m)[2]
    dia = descent.diameter_for_rate(r.mass_kg, r.rate_m_s, r.cd, rho)
    _, lim = _limits(sc)
    chk = next(c for c in safety.evaluate({"main_descent_m_s": r.rate_m_s}, lim) if c["id"] == "main_descent")
    return _clean({"diameter_m": dia, "area_m2": math.pi * dia * dia / 4.0, "cda_m2": descent.parachute_cda(dia, r.cd), "rho_kg_m3": rho,
                   "rate_m_s": r.rate_m_s, "verdict": chk["verdict"], "why": chk["why"], "limit": chk["limit"],
                   "method": "D = sqrt(8 m g / (pi rho Cd v^2)) at the altitude's ISA density (Knacke p. 5-129; V-REC-01)"})


class DeployReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^.+$", max_length=64)
    event: Literal["ejection", "apogee", "altitude", "launch", "accelerometer", "never"]
    altitude_m: float = Field(0.0, ge=0.0, le=1e5)
    delay_s: float = Field(0.0, ge=0.0, le=600.0)
    configuration: str | None = Field(None, max_length=64)


def deploy(sc: Any, body: dict) -> dict:
    """POST /v1/recovery/deploy (STR-04): a device's deployment for one configuration or all; a design edit."""
    from ..design import edit
    from .session import SessionError
    r = _parse(DeployReq, body)
    d = _design(sc)
    if d is None:
        raise RouteError("NO_ROCKET", "the project has no rocket yet", "", "build or import a rocket first", "design", status=409)
    from ..design.model import find
    c = find(d, r.id)
    if c is None or c.get("type") not in ("parachute", "streamer"):
        raise RouteError("NOT_A_DEVICE", f"no parachute or streamer with id {r.id}", "", "pick one of the devices listed", "id", status=422)
    dep = {"event": r.event, "altitude_m": r.altitude_m, "delay_s": r.delay_s}
    if r.configuration:
        by = copy.deepcopy(c.get("deploy_by_config") or {})
        by[r.configuration] = dep
        cmd = {"op": "set", "id": r.id, "path": "deploy_by_config", "value": by}
    else:
        cmd = {"op": "set", "id": r.id, "path": "deploy", "value": dep}
    try:
        new_d, _ = edit.apply(d, cmd)
    except edit.EditError as exc:
        e = exc.as_dict()
        raise RouteError(e.get("code", "BAD_EDIT"), e.get("message", "the edit was refused"), e.get("why", ""), e.get("fix", ""),
                         e.get("field", ""), status=422) from None
    stored = sc.session.inputs_of("design") or {}
    keep = {k: stored[k] for k in stored if k not in ("schema", "rocket", "configurations", "source")}
    try:
        sc.session.set_inputs("design", inputs={**{k: new_d[k] for k in ("schema", "rocket", "configurations", "source")}, **keep})
    except SessionError as exc:
        raise _session_err(exc) from None
    return state(sc)


def limits_get(sc: Any) -> dict:
    """GET /v1/safety/limits."""
    from ..recovery import limits, safety
    stored, lim = _limits(sc)
    lim = {**lim, **solid_limits(sc)}
    return _clean({"defaults": limits.all_defaults(), "stored": stored, "resolved": lim, "titles": limits.all_titles(), "levels": list(limits.LEVELS),
                   "classes": limits.CLASSES, "guidance": safety.GUIDANCE})


class LimitsReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patch: dict[str, dict[str, Any]] | None = None
    reset: bool = False


def limits_set(sc: Any, body: dict) -> dict:
    """POST /v1/safety/limits (SET-09)."""
    from .session import SessionError
    r = _parse(LimitsReq, body)
    if not r.reset and r.patch is None:
        raise RouteError("BAD_REQUEST", "give patch {check: {field: value}} or reset: true", "", "", "patch", status=422)
    try:
        sc.session.set_safety(r.patch, r.reset)
    except SessionError as exc:
        raise _session_err(exc) from None
    return limits_get(sc)


def guide(sc: Any) -> dict:
    """The Rocket Designer's stability bar: the project's SET-09 stability limit (t13._live)."""
    from ..recovery import limits
    _, lim = _limits(sc)
    return limits.stability_guide(lim)


GET = {"/v1/recovery/state": state, "/v1/safety/limits": limits_get}
POST = {"/v1/recovery/solve": solve, "/v1/recovery/inputs": set_inputs, "/v1/recovery/environment": set_environment,
        "/v1/recovery/size": size, "/v1/recovery/deploy": deploy, "/v1/safety/limits": limits_set}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a /v1/recovery/ or /v1/safety/ route; False when the path is not one."""
    if not path.startswith(("/v1/recovery/", "/v1/safety/")):
        return False
    sc = handler.sc
    if method == "GET" and path in GET:
        handler._json(200, GET[path](sc))
        return True
    if method == "POST" and path in POST:
        out = POST[path](sc, handler._body())
        handler._json(202 if path == "/v1/recovery/solve" else 200, out)
        return True
    if path in GET or path in POST:
        handler._err(405, "METHOD", f"{method} not allowed on {path}")
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
