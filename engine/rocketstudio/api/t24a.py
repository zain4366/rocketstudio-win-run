"""Sidecar side of T24a: the American Rocketry Challenge tab (CERT-08, UX-CE6) and the Charge & vents tab (STR-14, UX-SR5; ADR-028).
Numbers and texts come from the engine package (cert.arc, recovery.ejection); the pages compute nothing.

Routes (SI, but the Challenge's score in feet and seconds, as its rules count; errors {code, message, why, fix, field}):
  GET  /v1/arc                 the rules with their year and link, each checked against the design; score, spread, flight sheet, eggs
  POST /v1/arc/set             one change (cert.arc.merge), one undo step
  POST /v1/arc/eggs            {place?, mass_kg?}: the eggs as payload parts of the design, one undo step
  POST /v1/arc/score           {reading_ft, times_s, goal_ft?, eggs_ok?}: the points of a flight; nothing is kept
  GET  /v1/charges             every bay with its charge and pins, the vents, the sources
  POST /v1/charges/set         one change (recovery.ejection.merge), one undo step
  POST /v1/charges/size        {bay: {...}} or {vents: {...}}: an answer while the user types; nothing is kept
  POST /v1/charges/use         {bay}: pressure, measures and pins into the Recovery tab's inputs, one undo step
What a project keeps of both lies in its fly-day settings (parts "arc" and "charges"); none of it makes a result stale, but "use" and "eggs", which
change the project itself."""

from __future__ import annotations

from typing import Any

from .t25 import _ctx, _err
from .ui_routes import RouteError


def _design(sc: Any) -> dict | None:
    from . import t13
    try:
        return t13._design(sc, required=False)
    except RouteError:                                  # a design that does not pass its checks has no bays to size; the Designer says why
        return None


# ----------------------------------------------------------------------------- the American Rocketry Challenge

def arc(sc: Any, q: dict | None = None) -> dict:
    from ..cert import CertError
    from ..cert import arc as A
    try:
        return A.state(_ctx(sc), sc.session.fly_day().get("arc"))
    except CertError as exc:
        raise _err(exc) from None


def arc_set(sc: Any, body: dict) -> dict:
    from ..cert import CertError
    from ..cert import arc as A
    try:
        new = A.merge(sc.session.fly_day().get("arc"), body)
    except CertError as exc:
        raise _err(exc) from None
    sc.session.set_fly_day("arc", new)
    return arc(sc)


def arc_eggs(sc: Any, body: dict) -> dict:
    from ..cert import CertError
    from ..cert import arc as A
    from . import t13
    d, rules = t13._design(sc), A.load()
    try:
        cmds = A.egg_commands(d, body.get("place"), body.get("mass_kg"), rules, A.limits_of(rules, sc.session.fly_day().get("arc")))
    except CertError as exc:
        raise _err(exc) from None
    t13.do_edit(sc, {"commands": cmds, "live": False})
    return {"added": len(cmds), **arc(sc)}


def arc_score(sc: Any, body: dict) -> dict:
    from ..cert import CertError
    from ..cert import arc as A
    rules, stored = A.load(), sc.session.fly_day().get("arc")
    limits = A.limits_of(rules, stored)
    try:
        f = A._flight_row({k: body[k] for k in ("reading_ft", "times_s", "eggs_ok") if k in body}, {}, limits)
    except CertError as exc:
        raise _err(exc) from None
    goal = body.get("goal_ft")
    goal = A.goal_of(stored, limits)[1] if not A._number(goal) else float(goal)
    return {"goal_ft": goal, **A.score(f["reading_ft"], f["times_s"], goal, limits, f["eggs_ok"])}


# ----------------------------------------------------------------------------- ejection charges and vents

def _x_err(exc: Any) -> RouteError:
    return RouteError(exc.code, exc.message, "", exc.fix, exc.field, status=422)


def charges(sc: Any, q: dict | None = None) -> dict:
    from ..recovery import ejection as X
    rec = sc.session.peek("recovery", lambda v, rs, st, *_: {"status": st, "values": {"joints": [dict(j) for j in v["joints"]], "devices": [{"id": d["id"], "event": d["event"]} for d in v["devices"]]}
                                                              if rs == "solved" else None})
    design = _design(sc)
    return {**X.state(design, sc.session.inputs_of("recovery"), rec["values"], sc.session.fly_day().get("charges")), "has_design": design is not None, "recovery_status": rec["status"]}


def charges_set(sc: Any, body: dict) -> dict:
    from ..recovery import ejection as X
    now = charges(sc)
    stored = sc.session.fly_day().get("charges")
    if "bay" in body:
        row = next((r for r in now["bays"] if r["key"] == body["bay"]), None)
        if row is None:
            raise RouteError("UNKNOWN_BAY", "the project has no such bay", field="bay", status=404)
        if row["source"] == "design" and isinstance(body.get("values"), dict):
            body = {**body, "values": X.with_length(stored, row["key"], body["values"], row["length_m"])}
    try:
        new = X.merge(stored, body)
    except X.EjectionError as exc:
        raise _x_err(exc) from None
    if "bay" in body and body.get("values"):                    # numbers that cannot be sized together are refused, not kept
        key = body["bay"]
        entry = next((x for x in (new or {}).get("own") or [] if x["id"] == key), None) or {**{k: row[k] for k in ("diameter_m", "length_m")}, **(((new or {}).get("bays") or {}).get(key) or {})}
        _sized(entry)
    sc.session.set_fly_day("charges", new)
    return charges(sc)


def _sized(b: dict) -> dict:
    from ..recovery import ejection as X
    try:
        return X.size_bay(b)
    except X.EjectionError as exc:
        raise _x_err(exc) from None


def charges_size(sc: Any, body: dict) -> dict:
    from ..recovery import ejection as X
    try:
        if isinstance(body.get("bay"), dict):
            b = X._check(body["bay"], "own")
            if any(b.get(k) is None for k in X.REQUIRED):
                raise X.EjectionError("BAD_VALUE", "a bay needs its inside diameter and its length", "diameter_m")
            return {"bay": _sized(b)}
        v = X.merge(None, {"vents": body.get("vents") if isinstance(body.get("vents"), dict) else {}})
        v = (v or {}).get("vents") or {}
        if any(v.get(k) is None for k in X.REQUIRED):
            raise X.EjectionError("BAD_VALUE", "the bay needs its inside diameter and its length", "diameter_m")
        return {"vents": X.vents(v["diameter_m"], v["length_m"], v.get("ports") or X.data()["vents"]["ports"])}
    except X.EjectionError as exc:
        raise _x_err(exc) from None


def charges_use(sc: Any, body: dict) -> dict:
    from ..recovery import ejection as X
    row = next((r for r in charges(sc)["bays"] if r["key"] == body.get("bay")), None)
    if row is None:
        raise RouteError("UNKNOWN_BAY", "the project has no such bay", field="bay", status=404)
    try:
        new = X.use(sc.session.inputs_of("recovery"), row)
    except X.EjectionError as exc:
        raise _x_err(exc) from None
    sc.session.set_inputs("recovery", inputs=new)
    return charges(sc)


GET = {"/v1/arc": arc, "/v1/charges": charges}
POST = {"/v1/arc/set": arc_set, "/v1/arc/eggs": arc_eggs, "/v1/arc/score": arc_score, "/v1/charges/set": charges_set, "/v1/charges/size": charges_size, "/v1/charges/use": charges_use}
PREFIXES = ("/v1/arc", "/v1/charges")


def handle(handler: Any, method: str, path: str, q: dict) -> None:
    if path in GET or path in POST:
        want = "GET" if path in GET else "POST"
        if method != want:
            return handler._err(405, "METHOD", f"use {want} on {path}")
        r = GET[path](handler.sc, q) if want == "GET" else POST[path](handler.sc, handler._body())
        return handler._json(200, r)
    return handler._err(404, "NOT_FOUND", f"no route {path}")
