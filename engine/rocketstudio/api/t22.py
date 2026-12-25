"""Sidecar routes of T22: imported aero tables, high angle of attack, roll and wind (AER-04, AER-09, AER-10, AER-11; UI_SPEC 5.10) and
the structures page's Loads, Fin flutter and Heating tabs (STR-01, STR-02, STR-10, AER-12; UX-SR1, UX-SR2). All SI, angles in
degrees where named _deg; errors {code, message, why, fix, field}. The pages compute nothing.

  POST /v1/aero/import         {name, base64 | text}: read a RASAero II or CSV table (AER-04) and keep it in modules.aero.inputs.imported
                               (one undo step; a table already there is replaced); answers GET /v1/aero/state
  POST /v1/aero/import/clear   take the table away; a curve that used it goes back to the built-in estimate in the same step
  POST /v1/aero/high-alpha     {configuration?, mach, alpha_max_deg, step_deg}: CN and CP against the angle of attack (AER-09)
  POST /v1/aero/roll-wind      {configuration?, angle_deg, altitude_m}: roll rate from a fin misalignment (AER-10) and the
                               weathercocking angle (AER-11), with the project's own rail-exit speed and wind when it has flown
  GET  /v1/structures/state    the inputs with their defaults, the solved result, its status and why it is stale, the rocket's outline
  POST /v1/structures/inputs   {inputs}: checked and stored (one undo step)
  POST /v1/structures/solve    create the missing inputs (one undo step), then the pipeline job (flies first when needed)
  POST /v1/structures/instant  {t_s}: the diagrams, stresses and joints at one time of the solved flight (UX-SR1 picker)
"""

from __future__ import annotations

import base64
from typing import Any

from .ui_routes import RouteError

ROUTES = ("/v1/aero/import", "/v1/aero/import/clear", "/v1/aero/high-alpha", "/v1/aero/roll-wind")
PREFIX = "/v1/structures/"
EXIT_SPEEDS = [8.0 + 2.0 * i for i in range(17)]          # m/s, the plot's axis
WINDS = [2.0, 4.0, 6.0, 8.0, 10.0]


def _aero_inputs(sc: Any) -> dict:
    d = sc.session.inputs_of("aero")
    return d if isinstance(d, dict) else {}


def _store(sc: Any, module: str, inputs: dict) -> None:
    from .session import SessionError
    from .t14 import _session_err
    try:
        sc.session.set_inputs(module, inputs=inputs)
    except SessionError as exc:
        raise _session_err(exc) from None


def aero_import(sc: Any, body: dict) -> dict:
    """POST /v1/aero/import (AER-04)."""
    from ..aero import imported as im
    from . import t12
    name = str(body.get("name") or "table").replace("\\", "/").rsplit("/", 1)[-1][:120]
    if isinstance(body.get("text"), str):
        data: bytes | str = body["text"]
    else:
        try:
            data = base64.b64decode(str(body.get("base64") or ""), validate=True)
        except ValueError:
            raise RouteError("BAD_BASE64", "base64 data does not decode", field="base64") from None
    try:
        table = im.parse(data, name)
    except im.AeroTableError as exc:
        raise RouteError(exc.code, exc.message, exc.why, exc.fix, exc.field, status=422) from None
    inputs = _aero_inputs(sc)
    src = dict(inputs.get("flight_source") or {})
    for curve in ("cd", "cna"):                                  # a new table without a curve the flight took from the old one
        if src.get(curve) == "imported" and not im.has_curve(table, curve):
            src[curve] = "builtin"
    inputs["imported"] = table
    if src:
        inputs["flight_source"] = src
    _store(sc, "aero", inputs)
    return t12.state(sc)


def aero_import_clear(sc: Any, body: dict) -> dict:
    """POST /v1/aero/import/clear."""
    from . import t12
    inputs = _aero_inputs(sc)
    if inputs.pop("imported", None) is None:
        return t12.state(sc)
    src = {k: ("builtin" if v == "imported" else v) for k, v in (inputs.get("flight_source") or {}).items()}
    if src:
        inputs["flight_source"] = src
    _store(sc, "aero", inputs)
    return t12.state(sc)


def _model(sc: Any, body: dict):
    from ..aero import geometry as geo
    from ..aero import module as am
    from . import t12
    d = t12._design(sc)
    stages, _ = am.configuration(d, body.get("configuration"))
    return d, stages, geo.build(d, stages)


def high_alpha(sc: Any, body: dict) -> dict:
    """POST /v1/aero/high-alpha (AER-09)."""
    from ..aero import extensions as ex
    from .t12 import _clean, _num
    _, _, m = _model(sc, body)
    return _clean(ex.high_alpha(m, _num(body, "mach", 0.3, 0.01, 5.0), _num(body, "alpha_max_deg", 30.0, 1.0, 60.0),
                                _num(body, "step_deg", 1.0, 0.1, 10.0)))


def roll_wind(sc: Any, body: dict) -> dict:
    """POST /v1/aero/roll-wind (AER-10, AER-11)."""
    from ..aero import extensions as ex
    from ..flight import environment as envm
    from .t12 import _clean, _num
    d, stages, _ = _model(sc, body)
    angle = _num(body, "angle_deg", 0.5, 0.0, 10.0)
    dv = sc.session.result_values("design") or {}
    motors = (dv.get("motors") or {}).get("by_mount") or None
    own = sc.session.peek("flight", lambda v, rs, st, why, err: (v["summary"], st) if rs == "solved" and "summary" in (v or {}) else None)
    exit_speed = (own[0] or {}).get("rail_exit_speed_m_s") if own else None
    wind = None
    try:
        import math
        p = envm.profile_of(envm.resolve(sc.session.inputs_of("environment") or {}))
        wind = math.hypot(*p.wind(p.elevation_m))
    except ValueError:
        pass                                                     # a site that does not check yet has no wind to show
    top = max(300.0, 1.1 * float((own[0] or {}).get("max_speed_m_s") or 0.0)) if own else 300.0
    r = ex.misalignment(d, motors, stages, angle, [top * i / 30 for i in range(1, 31)], _num(body, "altitude_m", 0.0, -500.0, 20000.0))
    return _clean({"misalignment": r, "weathercock": ex.weathercock(EXIT_SPEEDS, WINDS, exit_speed, wind), "has_motor": bool(motors),
                   "flight_status": own[1] if own else None})


# ----------------------------------------------------------------------------- structures

def _outline(design: dict) -> list[dict]:
    """The rocket's side outline for the drawing above the diagrams (UX-SR1): the Rocket Designer's own scene (DES-08) flattened to
    polygons [[x, y], ...] in metres, x from the nose tip."""
    import math
    from ..design import scene
    out = []
    for it in scene.build(design)["side"]:
        if it["hidden"] or it["kind"] not in ("body", "fin", "lug"):
            continue
        polys = [[[x, y + ly] for x, y in s["poly"]] for s in it["shapes"] if s.get("role") != "shoulder" for ly, _ in s["inst"]]
        polys += [[[f["x0"] + x, f["ly"] + (f["r"] + y) * math.cos(f["ang"])] for x, y in f["outline"]] for f in it["fins"]]
        out.append({"id": it["id"], "name": it["name"], "kind": it["kind"], "polys": polys})
    return out


def state(sc: Any) -> dict:
    """GET /v1/structures/state."""
    from pydantic import ValidationError
    from ..flight.module import _full_inputs
    from ..structures.module import StructuresInputs
    from .t14 import _active_config, _clean, _design
    mod = sc.session.module("structures")
    res = mod.get("result") or {}
    values = res.get("values") if res.get("status") == "solved" else None
    if values is not None and "worst" not in values:
        values = None                                            # the UI gallery's placeholder result
    raw = mod.get("inputs")
    err = None
    try:
        inp = StructuresInputs.model_validate(raw or {})
    except ValidationError as exc:
        inp, err = StructuresInputs(), str(exc.errors()[0].get("msg"))
    d = _design(sc)
    out = {"has_design": d is not None, "status": mod.get("status"), "why_stale": mod.get("why") or [], "result": values,
           "error": res.get("error") if res.get("status") == "failed" else None, "inputs": raw, "inputs_error": err,
           "settings": {k: v for k, v in _full_inputs(inp).items() if k != "materials"},
           "materials_own": {k: v.model_dump(mode="python") for k, v in inp.materials.items()}}
    _, cfgs = _active_config(sc, None)
    out["has_motor"] = bool(cfgs)
    out["outline"] = _outline(d) if d is not None else []
    if d is None:
        out.update(why="the project has no rocket yet", fix="import an OpenRocket .ork file, open an example, or build the rocket in the "
                   "Rocket Designer")
    elif not cfgs:
        out.update(why="the rocket has no motor yet", fix="select the motor mount in the Rocket Designer, then Choose motor")
    return _clean(out)


def set_inputs(sc: Any, body: dict) -> dict:
    """POST /v1/structures/inputs."""
    from ..structures.module import StructuresInputs
    from .t14 import _parse
    raw = body.get("inputs")
    if not isinstance(raw, dict):
        raise RouteError("BAD_REQUEST", "inputs must be an object", "", "send {inputs: {...}}", "inputs", status=422)
    m = _parse(StructuresInputs, raw)
    if m.flutter_fail > m.flutter_warn:
        raise RouteError("BAD_RANGE", "the fail margin is above the warn margin", "a fin would fail before it warns",
                         "give a fail margin at or below the warn margin", "flutter_fail", status=422)
    _store(sc, "structures", m.model_dump(mode="python"))
    return state(sc)


def solve(sc: Any, body: dict) -> dict:
    """POST /v1/structures/solve: create missing inputs (one undo step), then the pipeline job."""
    from ..core.settings_file import module_defaults
    from .session import SessionError
    from .t14 import _design, _session_err
    if _design(sc) is None:
        raise RouteError("NO_ROCKET", "the project has no rocket yet", "the loads are those of the project's rocket in its flight",
                         "build or import a rocket first", "design", status=409)
    missing = {m: module_defaults(sc.prefs.get() or {}, m) for m in ("aero", "environment", "recovery", "flight", "structures") if sc.session.inputs_of(m) is None}      # T25 (SET-03, SET-04)
    try:
        if missing:
            sc.session.set_many(missing)
        jid = sc.submit_job("project.solve", {"module": "structures"})
    except SessionError as exc:
        raise _session_err(exc) from None
    return {"job_id": jid, "kind": "project.solve", "created": sorted(missing)}


def instant(sc: Any, body: dict) -> dict:
    """POST /v1/structures/instant (UX-SR1): one time of the solved flight, worked out by the solver's own code."""
    from ..core.modules import ModuleError
    from ..structures import module as sm
    from .t12 import _clean, _num
    from .t14 import _parse
    t = _num(body, "t_s", 0.0, 0.0, 1e5)
    st = sc.session.module("structures")
    if st.get("status") != "solved":
        raise RouteError("STRUCTURES_NOT_SOLVED", "the loads are not solved for the project as it is now", "; ".join(str(w) for w in st.get("why") or []),
                         "solve the loads, then pick a time", "structures", status=409)
    up = {m: sc.session.result_values(m) for m in ("design", "motor_library", "aero", "environment", "flight")}
    try:
        return _clean(sm.instant(up, _parse(sm.StructuresInputs, st.get("inputs") or {}), t))
    except ModuleError as exc:
        d = exc.as_dict()
        raise RouteError(d["code"], d["message"], d.get("why") or "", d.get("fix") or "", d.get("field") or "", status=409) from None


GET = {"/v1/structures/state": state}
POST = {"/v1/aero/import": aero_import, "/v1/aero/import/clear": aero_import_clear, "/v1/aero/high-alpha": high_alpha,
        "/v1/aero/roll-wind": roll_wind, "/v1/structures/inputs": set_inputs, "/v1/structures/solve": solve,
        "/v1/structures/instant": instant}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a T22 route; False when the path is not one."""
    if path not in ROUTES and not path.startswith(PREFIX):
        return False
    sc = handler.sc
    table = GET if path in GET else POST if path in POST else None
    if table is None:
        handler._err(404, "NOT_FOUND", f"no route {path}")
        return True
    want = "GET" if table is GET else "POST"
    if method != want:
        handler._err(405, "METHOD", f"use {want} on {path}")
        return True
    handler._json(200, table[path](sc) if table is GET else table[path](sc, handler._body()))
    return True
