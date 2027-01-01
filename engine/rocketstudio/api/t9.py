"""Sidecar side of the Solid Motor and Nozzle pages (T9; UI_SPEC 5.4, 5.6; SOL-*, NOZ-*).

Everything the pages show is built by the engine packages (rocketstudio.solid.view,
rocketstudio.nozzle); these routes only read the project and hand the result over.

Job kinds (T8 carry-over)
  solid.simulate {}     solve the project's solid motor in grain definition mode
  solid.size {}         solve it in sizing mode (targets -> proposal, compared with the simulation)
  Both run the T5 pipeline in the thermochemistry engine worker (where NASA CEA lives), report
  progress, and are cancelled by stopping that worker: the job ends at once and nothing is merged
  into the project or the run store. When the engine is not available they run in this process
  from the embedded data, cancellable between steps.

Routes (all SI; errors {code, message, why, fix, field})
  GET  /v1/solid/defaults          example motor, grain shapes and their fields, burn-rate records
  POST /v1/solid/preview           {segment}: port outline of one segment; {inputs}: motor section
  GET  /v1/solid/section           section of the project's motor
  GET  /v1/solid/review            KPIs, class, peak, curves, events, targets, labels
  GET  /v1/solid/port-flow         core Mach number, port-to-throat ratio and mass flux by segment, with the guidance alert
                                   against the project's limits (SOL-15, T21a)
  GET  /v1/solid/igniter           T32a (SOL-16): charge that fills the free volume, the published rule beside it, the sources
  POST /v1/solid/igniter           {material?, target_Pa?, force_J_kg?, charge_kg?}: the same with these choices, kept in the project (one undo step)
  GET  /v1/solid/burnback          stored burning fronts with their time; area and Kn against web
  GET  /v1/solid/drawings          drawing entity lists with title blocks
  POST /v1/solid/export            {kind: eng|rse|csv|dxf_section|dxf_port} -> export folder
  POST /v1/solid/apply-proposal    sizing result -> grain definition inputs (one undo step)
  GET  /v1/nozzle/defaults         inputs for a nozzle on the motor, and for a nozzle on its own
  GET  /v1/nozzle/view             result of the nozzle module with status and labels
  POST /v1/nozzle/preview          {geometry} or {} (the project's current inputs): contour only
  POST /v1/nozzle/geometry         {throat_diameter_m?, exit_diameter_m?, half_angle_rad?}: writes
                                   the shared geometry where the project keeps it
  GET  /v1/nozzle/export-preview   the entity list the DXF will hold, units, point count
  POST /v1/nozzle/export           {kind: dxf|csv|stl|step, solid?: gas|wall, wall_m?, chamber?, chamber_length_m?} -> export folder (the last four
                                   for stl and step: T27, t27.py)
"""

from __future__ import annotations

import base64
import math
import re
from typing import Any, Callable

from ..core.jobs import JobCancelled
from .engines import EngineError
from .ui_routes import RouteError, export_save

DEFAULT_HALF_ANGLE = 0.2617993877991494    # 15 degrees, as NozzleIn and GeometryIn
NOZZLE_EXPORTS = ("dxf", "csv", "stl", "step")
GAMMA_UNKNOWN = 1.2                        # T27: draws a contour by characteristics while the motor or engine has no result yet
GEOMETRY_KEYS = ("throat_diameter_m", "exit_diameter_m", "half_angle_rad")
SOLID_EXPORTS = {"eng": ".eng", "rse": ".rse", "csv": ".csv", "dxf_section": "_section.dxf", "dxf_port": "_port.dxf"}
MODE_OF = {"solid.simulate": "grain", "solid.size": "sizing"}
SAFE = re.compile(r"[^A-Za-z0-9._ -]+")


def _route_error(exc: Exception, status: int = 422) -> RouteError:
    d = exc.as_dict() if hasattr(exc, "as_dict") else {"code": "T9_ERROR", "message": str(exc)}
    return RouteError(str(d.get("code") or "T9_ERROR"), str(d.get("message") or exc), str(d.get("why") or ""),
                      str(d.get("fix") or ""), str(d.get("field") or ""), status=status)


def _module(sc: Any, mid: str) -> dict:
    m = sc.session.module(mid)
    if m["inputs"] is None:
        m["status"] = "absent"
    return m


def is_motor(inputs: Any) -> bool:
    """True for solid inputs in the T8 form (the UI demo project keeps a placeholder there)."""
    return isinstance(inputs, dict) and isinstance(inputs.get("propellant"), dict)


def _result(m: dict) -> tuple[dict | None, list, list]:
    r = m.get("result")
    if not r or r.get("status") != "solved" or not r.get("values"):
        return None, [], []
    return r["values"], list(r.get("credibility") or []), list(r.get("warnings") or [])


def _stem(sc: Any, what: str) -> str:
    name = SAFE.sub("_", str(sc.session.status().get("name") or "project")).strip(" ._") or "project"
    return f"{name}_{what}"


# ------------------------------------------------------------------------------ job kinds

def make_validate(sc: Any, kind: str) -> Callable[[dict], dict]:
    def validate(params: dict) -> dict:
        if params:
            raise RouteError("BAD_PARAMS", f"{kind} takes no parameters: it solves the project's solid motor", field="params")
        sc.session.check_solvable("solid")
        inputs = sc.session.module("solid")["inputs"]
        mode = inputs.get("mode", "grain") if isinstance(inputs, dict) else None
        if mode != MODE_OF[kind]:
            other = "solid.size" if kind == "solid.simulate" else "solid.simulate"
            raise RouteError("WRONG_MODE", f"the motor is in {mode or 'no'} mode; {kind} needs {MODE_OF[kind]} mode",
                             fix=f"switch the Define page to {'sizing' if kind == 'solid.size' else 'grain definition'} mode, or run {other}",
                             field="mode", status=409)
        return {}
    return validate


def make_job(sc: Any, kind: str) -> Callable:
    def job(ctx) -> dict:
        doc = sc.session.document()
        try:
            state = str((sc.engines.status().get("thermo") or {}).get("state"))
        except Exception:  # noqa: BLE001
            state = ""
        if state == "error":
            from .worker import pipeline_solve
            ctx.progress(0.02, "thermochemistry engine not available: using embedded data")
            res = pipeline_solve({"document": doc, "module": "solid", "use_cache": False, "force": True, "store": None,
                                  "settings": {"thermo_sources": ["table", "screening"]}}, None, ctx)
            where = "sidecar (engine not available)"
        else:
            ctx.progress(0.02, "sending the motor to the engine")
            ctx.on_cancel(lambda: getattr(sc.engines, "interrupt", lambda n: None)("thermo"))

            def on_progress(msg: dict) -> None:
                try:
                    ctx.progress(0.03 + 0.94 * float(msg.get("fraction", 0.0)), str(msg.get("message", "")))
                except Exception:  # noqa: BLE001
                    pass
            try:
                res = sc.engines.request("thermo", "pipeline_solve", {"document": doc, "module": "solid", "use_cache": True,
                                                                      "force": False, "store": "default"},
                                         timeout=1800.0, on_progress=on_progress)
            except EngineError:
                if ctx.cancelled:
                    raise JobCancelled(ctx.job_id) from None
                raise
            where = "engine worker"
        ctx.check_cancelled()                      # cancelled: nothing is merged into the project
        outs = res.get("outcomes") or []
        sc.session.merge_solved(res["document"], [o["module"] for o in outs] or ["solid"])
        ctx.progress(1.0, "results merged")
        return {"outcomes": outs, "states": res.get("states"), "where": where, "kind": kind}
    return job


def job_kinds(sc: Any) -> dict[str, tuple[Callable, Callable]]:
    return {k: (make_validate(sc, k), make_job(sc, k)) for k in MODE_OF}


# ------------------------------------------------------------------------------ solid routes

def solid_defaults(sc: Any) -> dict:
    from ..solid import view
    return view.defaults()


def solid_preview(sc: Any, body: dict) -> dict:
    from ..solid import view
    if isinstance(body.get("segment"), dict):
        return view.cross_section(body["segment"])
    if isinstance(body.get("inputs"), dict):
        return view.section(body["inputs"])
    raise RouteError("BAD_BODY", "give a segment or the motor inputs", field="segment")


def solid_section(sc: Any) -> dict:
    from ..solid import view
    m = _module(sc, "solid")
    if not is_motor(m["inputs"]):
        return {"parts": [], "length_m": 0.0, "grain_length_m": 0.0, "radius_m": 0.0, "errors": [], "status": m["status"]}
    values, _, _ = _result(m)
    return dict(view.section(m["inputs"], values), status=m["status"])


def solid_review(sc: Any) -> dict:
    from ..solid import view
    m = _module(sc, "solid")
    values, cred, warnings = _result(m)
    out = view.review(values, m["inputs"] if is_motor(m["inputs"]) else None, cred, warnings, m["status"], _core_limit(sc))
    out["why_stale"] = m.get("why") or []
    r = m.get("result") or {}
    if r.get("status") == "failed":
        out["error"] = r.get("error")
    return out


def _core_limit(sc: Any) -> dict:
    from .t14 import solid_limits
    return solid_limits(sc)["core_mach"]


def solid_port_flow(sc: Any) -> dict:
    from ..solid import view
    m = _module(sc, "solid")
    values, _, _ = _result(m)
    return dict(view.port_flow(values, m["status"], _core_limit(sc)), why_stale=m.get("why") or [])


def solid_burnback(sc: Any) -> dict:
    from ..solid import view
    m = _module(sc, "solid")
    values, _, _ = _result(m)
    return view.burnback(values, m["status"])


def solid_drawings(sc: Any) -> dict:
    from ..solid import view
    m = _module(sc, "solid")
    if not is_motor(m["inputs"]) or not m["inputs"].get("segments") or not m["inputs"].get("nozzle"):
        return {"drawings": [], "status": m["status"], "stale": m["status"] == "stale", "can_export": False, "files": [],
                "note": "Drawings need a grain definition: segments and a nozzle."}
    values, _, _ = _result(m)
    st = sc.session.status()
    try:
        return view.drawings(m["inputs"], values, st.get("name") or "", m["status"], st.get("revision", 1))
    except Exception as exc:  # noqa: BLE001 - a bad dimension is shown, not thrown
        if not hasattr(exc, "as_dict"):
            raise
        return {"drawings": [], "status": m["status"], "stale": m["status"] == "stale", "can_export": False, "files": [],
                "error": exc.as_dict(), "note": exc.as_dict().get("message", "")}


def _solved_motor(sc: Any) -> tuple[dict, dict]:
    m = _module(sc, "solid")
    values, _, _ = _result(m)
    if values is None or m["status"] != "solved":
        raise RouteError("NOT_SOLVED", "the motor has no current result to export",
                         why="the result is stale: inputs changed since the last run" if m["status"] == "stale" else "it has not been solved",
                         fix="Simulate the motor, then export", field="solid", status=409)
    return values, m["inputs"]


def solid_export(sc: Any, body: dict) -> dict:
    from ..solid import export
    kind = body.get("kind")
    if kind not in SOLID_EXPORTS:
        raise RouteError("BAD_KIND", f"unknown export kind {kind!r}", fix="one of: " + ", ".join(SOLID_EXPORTS), field="kind", status=400)
    values, inputs = _solved_motor(sc)
    try:
        if kind.startswith("dxf_"):
            src = values["sizing"]["proposed_inputs"] if values.get("mode") == "sizing" else inputs
            text = export.to_dxf(values, src)[kind[4:]]
        else:
            text = {"eng": export.to_eng, "rse": export.to_rse, "csv": export.to_csv}[kind](values)
    except Exception as exc:  # noqa: BLE001
        if not hasattr(exc, "as_dict"):
            raise
        raise _route_error(exc) from None
    return dict(export_save(sc.export_dir, {"filename": _stem(sc, "motor") + SOLID_EXPORTS[kind], "text": text}), kind=kind)


def solid_igniter(sc: Any, body: dict | None = None) -> dict:
    """SOL-16 (T32a): igniter sizing for the motor as it was simulated. With a body the choices are checked and kept."""
    from ..solid import igniter as I
    m = _module(sc, "solid")
    values, _, _ = _result(m)
    solved = bool(values and is_motor(m["inputs"]))
    stored = sc.session.fly_day().get("igniter") or {}
    try:
        mot = I.motor(values, m["inputs"]) if solved else None
        if body is not None:
            stored = I.check(body, mot["ambient_Pa"] if mot else 0.0)
            sc.session.set_fly_day("igniter", None if stored == I.check({}) else stored)
        choice = I.check(stored)
        sized = I.size(mot, choice) if mot else None
    except I.IgniterError as exc:
        raise RouteError(exc.code, exc.message, "", exc.fix, exc.field, status=422) from None
    return {"solved": solved, "status": m["status"], "label": I.LABEL, "choice": choice, "materials": [{"id": k, **v} for k, v in I.MATERIALS.items()], "result": sized}


def solid_apply_proposal(sc: Any, body: dict) -> dict:
    m = _module(sc, "solid")
    values, _, _ = _result(m)
    prop = ((values or {}).get("sizing") or {}).get("proposed_inputs")
    if not prop:
        raise RouteError("NO_PROPOSAL", "there is no sizing proposal to use", fix="run Size first", field="solid", status=409)
    new = dict(m["inputs"])
    new.update(mode="grain", segments=prop["segments"], nozzle=prop["nozzle"])
    return sc.session.set_inputs("solid", inputs=new)


# ------------------------------------------------------------------------------ nozzle routes

def _owner(sc: Any) -> tuple[str, dict[str, str], dict | None]:
    """Where the shared geometry lives: (module, {key: dotted path}, current values or None)."""
    n, s = _module(sc, "nozzle"), _module(sc, "solid")
    src = ((n["inputs"] or {}).get("engine") or {}).get("source", "solid") if n["inputs"] is not None else ("solid" if is_motor(s["inputs"]) else None)
    if src == "solid":
        nz = (s["inputs"] or {}).get("nozzle") if is_motor(s["inputs"]) else None
        cur = dict(nz) if isinstance(nz, dict) else None
        if cur is not None:
            cur.setdefault("half_angle_rad", DEFAULT_HALF_ANGLE)      # the motor's own default when it is not written out
        return "solid", {k: f"nozzle.{k}" for k in GEOMETRY_KEYS}, cur
    if src == "liquid":                                               # T26: the engine's own result, nothing to enter here
        ch = ((_module(sc, "liquid").get("result") or {}).get("values") or {}).get("chamber") or {}
        return "liquid", {}, {**{k: ch[k] for k in ("throat_diameter_m", "exit_diameter_m")}, "half_angle_rad": DEFAULT_HALF_ANGLE} if ch else None
    g = (n["inputs"] or {}).get("geometry") if n["inputs"] else None
    return "nozzle", {k: f"geometry.{k}" for k in GEOMETRY_KEYS}, dict(g) if isinstance(g, dict) else None


def _for_engine(liquid: Any) -> dict:
    """T27: nozzle inputs that start as the nozzle the liquid engine is solved with (liquid/chamber.py: bell of 80 %, 30 degrees into the throat, unless entered)."""
    from ..nozzle import module as nmod
    d = nmod.default_inputs("liquid")
    ch = (liquid or {}).get("chamber") or {}
    c = d["contour"]
    c["type"] = ch.get("nozzle") or "bell"
    if c["type"] == "bell" and ch.get("bell_fraction"):
        c["bell_fraction"] = ch["bell_fraction"]
    c["convergent_half_angle_rad"] = ch.get("convergent_half_angle_rad") or math.radians(30.0)
    return d


def _gas_of(sc: Any) -> tuple[float | None, str]:
    """The isentropic exponent the nozzle module would use, and where it comes from (None: nothing solved yet)."""
    n = _module(sc, "nozzle")
    src = ((n["inputs"] or {}).get("engine") or {}).get("source", "solid") if n["inputs"] is not None else "solid"
    if src is None:
        g = ((n["inputs"] or {}).get("gas") or {}).get("gamma")
        return (float(g), "the gas entered on this page") if g else (None, "")
    v, _, _ = _result(_module(sc, src))
    g = ((v or {}).get("thermo") or {}).get("gamma") if src == "solid" else ((v or {}).get("performance") or {}).get("gamma")
    return (float(g), "the solid motor's result" if src == "solid" else "the liquid engine's result") if g else (None, "")


def engine_note(sc: Any, values: dict | None) -> str | None:
    """T27: how the contour drawn here differs from the one the liquid engine was solved with; its performance does not follow this page."""
    v, _, _ = _result(_module(sc, "liquid"))
    if not values or not v or values.get("source") != "liquid":
        return None
    c, g = v["chamber"], values["geometry"]
    names = {"conical": "a cone", "bell": "a bell", "tic": "a truncated ideal contour", "moc": "a minimum-length nozzle"}
    same = g["type"] == c["nozzle_type"] and abs(g["length_m"] / c["nozzle_length_m"] - 1.0) < 1e-3
    if same and abs(g["convergent_half_angle_rad"] - c["convergent_half_angle_rad"]) < 1e-6:
        return None
    if same:
        return "The way into the throat drawn here is not the one the engine was solved with; its performance does not change."
    return (f"The engine was solved with {names[c['nozzle_type']]} {c['nozzle_length_m'] * 1e3:.4g} mm long; this page draws {names[g['type']]} {g['length_m'] * 1e3:.4g} mm long. "
            "The engine's thrust and Isp do not follow this page: the nozzle efficiency on the Liquid Engine page is where a better contour counts.")


def nozzle_defaults(sc: Any) -> dict:
    from ..nozzle import module as nmod
    from ..nozzle import rao
    s = _module(sc, "solid")
    t = rao.table()
    lq = _module(sc, "liquid")
    return {"with_motor": nmod.default_inputs("solid"), "standalone": nmod.default_inputs(None), "has_motor": is_motor(s["inputs"]),
            "with_engine": _for_engine(lq["inputs"]), "has_engine": lq["inputs"] is not None,
            "table": {"source": t["source"], "verified": bool(t.get("verified")), "note": t.get("note", ""),
                      "area_ratios": t["area_ratios"], "length_fractions": t["length_fractions"]}}


def nozzle_view(sc: Any) -> dict:
    from ..nozzle import rao
    n, s = _module(sc, "nozzle"), _module(sc, "solid")
    values, cred, warnings = _result(n)
    module, paths, current = _owner(sc)
    t = rao.table()
    out: dict[str, Any] = {"status": n["status"], "stale": n["status"] == "stale", "why_stale": n.get("why") or [], "inputs": n["inputs"],
                           "motor_status": s["status"], "has_motor": is_motor(s["inputs"]), "geometry_owner": dict(paths, module=module),
                           "shared_geometry": current, "badge": None, "thermo_source": None, "geometry": None, "contour": None,
                           "profile": None, "operating": None, "screening": None, "altitude": None, "warnings": warnings,
                           "credibility": cred, "error": None,
                           "table": {"source": t["source"], "verified": bool(t.get("verified")), "note": t.get("note", ""),
                                     "area_ratios": t["area_ratios"], "length_fractions": t["length_fractions"]}}
    from .t27 import chamber_length
    lq = _module(sc, "liquid")
    out.update(has_engine=lq["inputs"] is not None, engine_status=lq["status"], engine_note=engine_note(sc, values), chamber=chamber_length(sc))
    r = n.get("result") or {}
    if r.get("status") == "failed":
        out["error"] = r.get("error")
    if values:
        out.update({k: values.get(k) for k in ("badge", "thermo_source", "geometry", "contour", "profile", "operating", "screening", "altitude")})
        out["source"] = values.get("source")
    return out


def nozzle_preview(sc: Any, body: dict) -> dict:
    from ..nozzle import contour, flow
    from ..nozzle import module as nmod
    g = body.get("geometry")
    more: list[str] = []
    if not isinstance(g, dict):
        n = _module(sc, "nozzle")
        owner, _, current = _owner(sc)
        if owner == "liquid" and not current:
            raise RouteError("ENGINE_NOT_SOLVED", "the liquid engine has no result yet, so its throat and exit are not known", fix="solve the nozzle: the engine is solved first", field="engine", status=409)
        if not current or not current.get("throat_diameter_m") or not current.get("exit_diameter_m"):
            raise RouteError("NO_GEOMETRY", "the project has no nozzle geometry yet", fix="enter a throat and an exit diameter",
                             field="throat_diameter_m", status=409)
        cin = dict(nmod.ContourIn().model_dump(mode="python"), **((n["inputs"] or {}).get("contour") or {}))
        s = _module(sc, "solid")
        inlet = None
        if owner == "liquid":
            inlet = _result(_module(sc, "liquid"))[0]["chamber"]["chamber_diameter_m"]
        elif is_motor(s["inputs"]):
            inlet = max((float(x.get("outer_diameter_m") or 0.0) for x in s["inputs"].get("segments") or []), default=0.0) or None
        g = nmod.geometry_dict(cin, current["throat_diameter_m"], current["exit_diameter_m"],
                               current.get("half_angle_rad", 0.2617993877991494), inlet)
        if g["type"] in contour.BY_CHARACTERISTICS:                       # T27: these two need the gas
            gas, _ = _gas_of(sc)
            g["gamma"] = gas or GAMMA_UNKNOWN
            if gas is None:
                more.append(f"Drawn for a gas with an isentropic exponent of {GAMMA_UNKNOWN:g}: the {'motor' if owner == 'solid' else 'engine'} has no result yet. The contour changes a little when it has.")
    try:
        c = contour.build(g)
    except contour.NozzleError as exc:
        raise _route_error(exc) from None
    out = nmod.contour_values(c)
    out["warnings"] = list(c.warnings) + more
    gamma = body.get("gamma")
    if isinstance(gamma, (int, float)) and 1.01 < gamma < 1.67:
        out["profile"] = flow.axis_profile(c, float(gamma))
    return out


def nozzle_geometry(sc: Any, body: dict) -> dict:
    bad = [k for k in body if k not in GEOMETRY_KEYS]
    if bad or not body:
        raise RouteError("BAD_FIELD", "the shared nozzle geometry is throat_diameter_m, exit_diameter_m and half_angle_rad",
                         why=f"not one of them: {', '.join(bad)}" if bad else "nothing given", field=bad[0] if bad else "throat_diameter_m")
    for k, v in body.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
            raise RouteError("BAD_VALUE", f"{k} must be a positive number", field=k)
    module, paths, _ = _owner(sc)
    if not paths:
        raise RouteError("SET_BY_ENGINE", "this nozzle is the liquid engine's: its throat and exit follow from the engine's target and area ratio", fix="change them on the engine, or give the nozzle its own geometry", field=next(iter(body)), status=409)
    return sc.session.set_inputs(module, set_={paths[k]: float(v) for k, v in body.items()})


def _solved_nozzle(sc: Any) -> dict:
    n = _module(sc, "nozzle")
    values, _, _ = _result(n)
    if values is None or n["status"] != "solved":
        raise RouteError("NOT_SOLVED", "the nozzle has no current result to export",
                         why="the result is stale: inputs changed since the last run" if n["status"] == "stale" else "it has not been solved",
                         fix="Solve the nozzle, then export", field="nozzle", status=409)
    return values


def nozzle_export_preview(sc: Any) -> dict:
    from ..nozzle import export
    n = _module(sc, "nozzle")
    values, _, _ = _result(n)
    if values is None:
        return {"entities": [], "units": "mm", "points": 0, "layers": [], "hash": None, "status": n["status"], "can_export": False}
    return dict(export.preview(values), status=n["status"], can_export=n["status"] == "solved")


def nozzle_export(sc: Any, body: dict) -> dict:
    from ..nozzle import export, solid
    kind = body.get("kind")
    if kind not in NOZZLE_EXPORTS:
        raise RouteError("BAD_KIND", f"unknown export kind {kind!r}", fix="one of: " + ", ".join(NOZZLE_EXPORTS), field="kind", status=400)
    values = _solved_nozzle(sc)
    if kind in ("stl", "step"):                                               # T27 (NOZ-06)
        from .t27 import solid_options
        opt = solid_options(sc, body)
        name = _stem(sc, "nozzle") + ("_wall" if opt["what"] == "wall" else "_gas") + ("_chamber" if opt["chamber"] else "") + "." + kind
        try:
            data = {"base64": base64.b64encode(solid.to_stl(values, **opt)).decode("ascii")} if kind == "stl" else {"text": solid.to_step(values, **opt)}
        except solid.SolidError as exc:
            raise _route_error(exc) from None
        return dict(export_save(sc.export_dir, {"filename": name, **data}), kind=kind, options=opt)
    text = export.to_dxf(values) if kind == "dxf" else export.to_csv(values)
    return dict(export_save(sc.export_dir, {"filename": _stem(sc, "nozzle") + "." + kind, "text": text}), kind=kind)


# ------------------------------------------------------------------------------ dispatch

GET = {"/v1/solid/defaults": solid_defaults, "/v1/solid/section": solid_section, "/v1/solid/review": solid_review,
       "/v1/solid/port-flow": solid_port_flow, "/v1/solid/igniter": solid_igniter, "/v1/solid/burnback": solid_burnback, "/v1/solid/drawings": solid_drawings, "/v1/nozzle/defaults": nozzle_defaults,
       "/v1/nozzle/view": nozzle_view, "/v1/nozzle/export-preview": nozzle_export_preview}
POST = {"/v1/solid/preview": solid_preview, "/v1/solid/export": solid_export, "/v1/solid/apply-proposal": solid_apply_proposal, "/v1/solid/igniter": solid_igniter,
        "/v1/nozzle/preview": nozzle_preview, "/v1/nozzle/geometry": nozzle_geometry, "/v1/nozzle/export": nozzle_export}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a /v1/solid/ or /v1/nozzle/ route; False when the path is not one."""
    if not path.startswith(("/v1/solid/", "/v1/nozzle/")):
        return False
    sc, known = handler.sc, [m for m, t in (("GET", GET), ("POST", POST)) if path in t]
    if known and method not in known:
        handler._err(405, "METHOD", f"use {' or '.join(known)} on {path}")
        return True
    if known:
        handler._json(200, GET[path](sc) if method == "GET" else POST[path](sc, handler._body()))
        return True
    handler._err(404, "NOT_FOUND", f"no route {path}")
    return True
