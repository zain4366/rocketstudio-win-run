"""Sidecar side of T29: port flow, flow round the body, Mach sweeps and the drag table (UX-SM5, UX-CF1, UX-CF6, UX-AE2; CFD-03, CFD-04, SOL-09, AER-04; ADR-032). SI; errors {code, message, why, fix, field}.
api/t28.py has the routes every case shares; it asks here what a case is made from.

Routes
  POST /v1/cfd/next          the finished field of one Mach number of a sweep as one block of bytes; answers the state the next one begins with, as one block of bytes
  POST /v1/cfd/send          {}: the drag table of the last sweep into the Aerodynamics inputs (one undo step); the settled points only
  POST /v1/cfd/table         {}: the drag table as a CSV file, in the export folder"""

from __future__ import annotations

import math
from typing import Any

from .ui_routes import RouteError

MODULE_OF = {"nozzle": "nozzle", "solid": "solid", "design": "design"}
ABSENT = {"solid": "The project has no solid motor yet: set one up on the Solid Motor page.", "design": "The project has no rocket yet: build or import one on the Rocket Designer page."}
CSV_HEAD = ("mach", "cd_body_pressure_flow", "cd_body_pressure_build_up", "cd_total_with_flow", "cd_total_build_up", "converged", "iterations")


# ----------------------------------------------------------------------------- what a case is made from

def source(sc: Any, name: str) -> dict:
    """{status, why, error, values}: `values` is what cfd_host.module.build takes, None when there is nothing to build from."""
    from . import t28
    if name == "nozzle":
        return t28._nozzle(sc)

    def look(values, result_status, status, why, error):
        return {"status": status, "why": why, "error": error, "values": values if values is not None and result_status == "solved" else None}
    out = sc.session.peek(name, look)
    if name == "solid":
        if out["values"] is not None:
            out["values"] = {"inputs": sc.session.inputs_of("solid") or {}, "values": out["values"]}
        return out
    if out["status"] != "absent":                              # the rocket itself, as it is now: its result only adds masses
        from . import t12
        try:
            out["values"] = {"design": t12._design(sc)}
        except RouteError as exc:
            out.update(values=None, status="absent" if exc.code == "NO_ROCKET" else "failed", error=out["error"] or {"code": exc.code, "message": exc.message, "why": exc.why, "fix": exc.fix, "field": exc.field})
    return out


def missing(name: str, n: dict) -> RouteError:
    """Why no case can be made of a source without values."""
    failed = n["status"] == "failed"
    if name == "nozzle":
        return RouteError("NO_NOZZLE", "the project's nozzle could not be solved" if failed else "this project has no solved nozzle yet", why="the flow field takes its contour and its gas", fix="set up the nozzle on the Nozzle page and solve it", field="geometry_source", status=409)
    if name == "solid":
        return RouteError("NO_MOTOR", "this project's solid motor could not be simulated" if failed else "this project has no solid motor yet" if n["status"] == "absent" else "this project's solid motor has not been simulated yet",
                          why="the port flow takes the grain, the pressure and the gas from it", fix="simulate the motor on the Solid Motor page" if n["status"] != "absent" else "set up a motor on the Solid Motor page", field="geometry_source", status=409)
    e = n["error"] or {}
    return RouteError("NO_ROCKET", e.get("message") or "this project has no rocket yet", why=e.get("why") or "the flow round the body takes its outline", fix=e.get("fix") or "build or import a rocket on the Rocket Designer page", field="geometry_source", status=409)


def sources(sc: Any) -> list[dict]:
    """The case list (UX-CF1): a case whose source the project does not have at all is shown with the reason."""
    from ..cfd_host import module as cm
    out = []
    for s in cm.SOURCES:
        absent = s["id"] in ABSENT and sc.session.inputs_of(s["id"]) in (None, {})
        out.append({**s, "available": not absent, "why": ABSENT[s["id"]] if absent else ""})
    return out


def about(sc: Any) -> dict:
    """What the page shows of the motor and of the rocket before a run: {solid: {...}, design: {...}}."""
    from ..cfd_host import body as B
    from ..cfd_host import module as cm
    from ..cfd_host import port as P
    from ..cfd_host.case import CaseError
    s, d = source(sc, "solid"), source(sc, "design")
    v = (s["values"] or {}).get("values")
    solid = {k: s[k] for k in ("status", "why", "error")}
    if v and v.get("by_segment"):
        solid.update(instants=P.instants(v), segments=len(v["geometry"]["segments"]), peak_pressure_Pa=v["nominal"]["peak_pressure_instant"].get("pc_Pa"))
    design = {k: d[k] for k in ("status", "why", "error")}
    if d["values"]:
        design["name"] = (d["values"]["design"].get("rocket") or {}).get("name") or ""
        try:
            o = B.outline(cm.body_model(d["values"]))
            design.update(length_m=o.length, diameter_m=2 * o.radius, left_out=o.left_out, outline_key=B.outline_key(o))
        except CaseError as exc:
            design["error"] = {"code": exc.code, "message": exc.message, "why": exc.why, "fix": exc.fix, "field": exc.field}
    return {"solid": solid, "design": design}


def of_case(c: Any, k: dict) -> dict:
    """What an estimate says of the two new cases."""
    if c.watch == "port":
        p = k["port"]
        return {"port": {"instant": p.instant, "t_s": p.t_s, "instants": k["instants"], "motor_pressure_Pa": p.gas.p0_Pa, "mass_flow_kg_s": p.mass_flow, "gap_m": p.gap_m, "end_space_m": p.plenum_m, "burning_segments": len(p.grains), "estimate": not all(g.round for g in p.grains), "notes": p.notes}}
    if c.watch == "body":
        o = k["outline"]
        return {"body": {"machs": k["machs"], "altitude_m": k["altitude_m"], "length_m": o.length, "diameter_m": 2 * o.radius, "left_out": o.left_out, "notes": o.notes, "alpha_deg": 0.0}}
    return {}


# ----------------------------------------------------------------------------- a sweep, point by point

def add_point(got: dict, mach: float, U: Any, history: list, stopped: bool, solver: dict) -> None:
    got["points"].append({"mach": mach, "U": U, "history": history, "stopped": stopped, "solver": solver})


def next_point(sc: Any, raw: bytes) -> bytes:
    """Keeps one finished Mach number and answers the state the next one begins with."""
    from ..cfd_host import case as C
    from ..cfd_host import flow as F
    from ..cfd_host import sweep as W
    from . import t28
    head, key, got, U, hist, solver = t28.received(sc, raw)
    k = got["conditions"]
    machs, at = k.get("machs") or [], len(got.get("points") or [])
    if got["inputs"].geometry_source != "design" or at + 1 >= len(machs):
        raise RouteError("NO_NEXT_POINT", "this run has no further Mach number", fix="finish the run", field="id", status=409)
    c = got["case"]
    add_point(got, machs[at], U, hist, False, solver)
    new = W.next_case(c, U, k["gas"], machs[at + 1])
    got["case"] = new
    return C.pack({**C.header(new), "id": key, **point_head(new, k, at + 1)}, {"U": F.Solver(new).U})


def point_head(c: Any, k: dict, at: int) -> dict:
    """Which point of the sweep a case is, and how its samples turn into a drag coefficient."""
    from ..cfd_host import body as B
    from . import t28
    return {"machs": k["machs"], "point": at, "mach": k["machs"][at], "drag": B.drag_scale(c, k["outline"].ref_area_m2), "expected": t28.iterations_expected(c, 4.0)}


def finished(got: dict, U: Any, hist: list, stopped: bool, solver: dict) -> dict:
    """What the module's solver takes for a sweep: the points kept so far and this one. A point that was stopped before it settled is left out when others are finished."""
    from ..cfd_host import sweep as W
    k, i = got["conditions"], got["inputs"]
    at = len(got["points"])
    points = list(got["points"])
    if not (stopped and points and not W.verdict(hist, i.max_iterations, i.orders)["converged"]):
        points.append({"mach": k["machs"][at], "U": U, "history": hist, "stopped": stopped, "solver": solver})
    return {"case": got["case"], "conditions": k, "points": points}


# ----------------------------------------------------------------------------- the drag table (UX-CF6, AER-04)

def _sweep(sc: Any) -> dict:
    v = sc.session.peek("cfd", lambda values, rs, s, w, e: {k: values[k] for k in ("sweep", "body", "mesh", "case")} if values and rs == "solved" and values.get("sweep") else None)
    if v is None:
        raise RouteError("NO_TABLE", "there is no drag table yet", why="the last flow field is not one round the outside of the rocket", fix="run a sweep over Mach numbers in Flowfield Studio", field="cfd", status=409)
    return v


def sent(sc: Any) -> dict | None:
    """Whether the last sweep's table is the one in the Aerodynamics inputs, and whether the flight uses it; None without a sweep."""
    from ..cfd_host import sweep as W
    from ..cfd_host.case import CaseError
    try:
        t = W.for_flight(_sweep(sc))
    except RouteError:
        return None
    except CaseError as exc:
        return {"can": False, "why": f"{exc.message}: {exc.why}", "sent": False, "used": False, "machs": []}
    a = sc.session.inputs_of("aero") or {}
    have = a.get("cfd") or {}
    same = all(have.get(k) == t[k] for k in ("mach", "outline_key")) and [p.get("cd") for p in have.get("parts") or []] == [p["cd"] for p in t["parts"]]
    return {"can": True, "why": "", "sent": same, "used": same and (a.get("flight_source") or {}).get("cd") == "cfd", "machs": t["mach"]}


def send(sc: Any, body: dict) -> dict:
    """POST /v1/cfd/send: the table into the Aerodynamics inputs. Which curve the flight uses stays the user's choice there."""
    from ..aero.module import CfdTable
    from ..cfd_host import sweep as W
    from ..cfd_host.case import CaseError
    from . import t12, t22
    v = _sweep(sc)
    try:
        table = CfdTable.model_validate(W.for_flight(v)).model_dump(mode="json")
    except CaseError as exc:
        raise RouteError(exc.code, exc.message, exc.why, exc.fix, exc.field, status=409) from None
    inputs = t22._aero_inputs(sc)
    inputs["cfd"] = table
    t22._store(sc, "aero", inputs)
    st = t12.state(sc)
    return {"sent": {"name": table["name"], "machs": table["mach"], "left_out_points": table["left_out_points"]}, "used_by_the_flight": st["flight_source"]["cd"] == "cfd", "aero": st}


def table(sc: Any, body: dict) -> dict:
    """POST /v1/cfd/table: one row per Mach number, then the flow's pressure drag of every part."""
    from . import t28
    v = _sweep(sc)
    parts = [(p["id"], p["name"]) for p in v["sweep"][0]["parts"] if not p["step"]]

    def text(s: str) -> str:
        s = "".join(ch if ch >= " " else " " for ch in s)
        s = "'" + s if s[:1] in "=+-@" else s                       # a part's name never becomes a formula
        return '"' + s.replace('"', '""') + '"' if any(ch in s for ch in ',"') else s
    rows = [",".join([*CSV_HEAD, *(text(f"cd {name}") for _, name in parts)])]
    for r in v["sweep"]:
        by = {p["id"]: p["cd"] for p in r["parts"] if not p["step"]}
        rows.append(",".join([f"{r['mach']:g}", *(f"{r[k]:.9g}" for k in ("cd", "build_up_body_pressure", "total", "build_up_total")), "yes" if r["converged"] else "no", str(r["iterations"]), *(f"{by[i]:.9g}" for i, _ in parts)]))
    return t28._save(sc, t28._file(sc, "drag table", ".csv"), ("\r\n".join(rows) + "\r\n").encode("utf-8-sig"))


# ----------------------------------------------------------------------------- routing

POST = {"/v1/cfd/send": send, "/v1/cfd/table": table}


def handle(handler: Any, method: str, path: str) -> bool:
    """Answer a T29 route; False when the path is no route."""
    from . import t28
    if path not in POST and path != "/v1/cfd/next":
        return False
    if method != "POST":
        handler._err(405, "METHOD", f"use POST on {path}")
    elif path == "/v1/cfd/next":
        handler._send(200, next_point(handler.sc, t28._raw(handler, t28.BINARY_MAX)), "application/octet-stream")
    else:
        handler._json(200, POST[path](handler.sc, handler._body()))
    return True


def number(v: Any) -> float:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 else 0.0
