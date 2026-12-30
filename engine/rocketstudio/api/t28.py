"""Sidecar side of Flowfield Studio (T28; UX-CF1 to CF4, CF6; ADR-031). The page's graphics card works a flow out; everything else is answered here. SI; errors {code, message, why, fix, field}.

Routes
  GET  /v1/cfd/page          inputs, state, the nozzle's state, choices, and the numbers of the last result (without its field)
  POST /v1/cfd/create        {}: the module's first inputs, with the user's defaults
  POST /v1/cfd/estimate      {adapter?}: cells, memory, time, and what stands in the way
  POST /v1/cfd/case          {adapter?, timing?}: the case as one block of bytes (cfd_host/case.pack)
  POST /v1/cfd/finish        the finished field as one block of bytes: the engine judges it and stores the result
  GET  /v1/cfd/mesh          the corners of the cells of the last result, as one block of bytes
  GET  /v1/cfd/field?name=   one quantity in every cell, as one block of bytes
  POST /v1/cfd/probe         {x_m, r_m}
  POST /v1/cfd/line          {from: [x, r], to: [x, r], points?, save?}: every quantity along a line; with `save` as a CSV file
  POST /v1/cfd/streamlines   {count?}
  POST /v1/cfd/vtk           {}: a VTK file for ParaView, in the export folder
  POST /v1/cfd/picture?name= the page's PNG, into the export folder
  POST /v1/cfd/rate          {adapter, cells, model, plume?, ms_per_iteration}: how fast this card is
Solving without a graphics card: POST /v1/project/solve {module: "cfd"}, up to the coarse mesh."""

from __future__ import annotations

import json
import math
import re
import threading
from pathlib import Path
from typing import Any

import numpy as np

from .ui_routes import RouteError

BINARY_MAX = 64 << 20
PICTURE_MAX = 32 << 20
PENDING = 2                                    # cases handed out and not finished yet
RATES_KEPT = 12
NEAR = 1.6                                     # a measured speed counts for meshes up to this factor larger or smaller
SPREAD = 2.0                                   # the time estimate's range: half to twice
CPU_MS_PER_CELL = 2.7e-3
_lock = threading.Lock()


def _state(sc: Any) -> dict:
    with _lock:
        if not hasattr(sc, "cfd_state"):
            sc.cfd_state = {"cases": {}, "next": 1, "flow": None}
        return sc.cfd_state


# ----------------------------------------------------------------------------- the page

def _nozzle(sc: Any) -> dict:
    """What the flow field takes from the Nozzle page, and its state there."""
    def look(values, result_status, status, why, error):
        ok = values is not None and result_status == "solved"
        out = {"status": status, "why": why, "error": error, "values": None}
        if ok:
            out["values"] = {k: values[k] for k in ("contour", "geometry", "operating", "source")}
        return out
    return sc.session.peek("nozzle", look)


def _inputs(sc: Any, body: dict | None = None):
    from pydantic import ValidationError

    from ..cfd_host import module as cm
    raw = (body or {}).get("inputs") or sc.session.inputs_of("cfd")
    if raw is None:
        raise RouteError("NO_INPUTS", "this project has no flow field yet", fix="press Create", field="cfd", status=409)
    try:
        return cm.CfdInputs.model_validate(raw)
    except ValidationError as exc:
        e = exc.errors()[0]
        text = str(e.get("msg", "")).removeprefix("Value error, ")
        at = ".".join(str(x) for x in e.get("loc", ())) or next((f for w, f in (("cells", "cells"), ("chamber", "pc_Pa"), ("altitude", "altitude_m"), ("ambient", "ambient_p_Pa"), ("molar", "molar_mass_kg_mol")) if w in text), "")
        raise RouteError("BAD_INPUTS", text, field=at) from None


def _defaults(sc: Any) -> dict:
    from ..cfd_host import module as cm
    from ..core import settings_file as S
    return cm.default_inputs(S.module_defaults(sc.prefs.get(), "cfd"))


def page(sc: Any, q: dict | None = None) -> dict:
    from ..cfd_host import mesh as M
    from ..cfd_host import module as cm
    from ..cfd_host import post

    def look(values, result_status, status, why, error):
        res = {k: v for k, v in values.items() if k != "field"} if values and result_status == "solved" else None
        return {"status": status, "why": why, "error": error, "results": res}
    out = sc.session.peek("cfd", look)
    inputs = sc.session.inputs_of("cfd")
    if inputs is None:
        out.update(status="absent", defaults=_defaults(sc))               # what "Start CFD" would begin with, so that the page can show it before anything is in the project
    r = (sc.session.project.results.get("cfd") if sc.session.project is not None else None)
    out.update(module="cfd", inputs=inputs, warnings=list(r.warnings) if r is not None else [], credibility=[c.model_dump(mode="json") for c in r.credibility] if r is not None else [],
               solved_utc=r.provenance.finished_utc if r is not None and r.status == "solved" else None)
    n = _nozzle(sc)
    op = (n["values"] or {}).get("operating") or {}
    out["nozzle"] = {"status": n["status"], "why": n["why"], "error": n["error"], "source": (n["values"] or {}).get("source"), "contour": ((n["values"] or {}).get("geometry") or {}).get("type"),
                     **{k: op.get(k) for k in ("pc_Pa", "pc_max_Pa", "ambient_p_Pa", "gamma", "cstar_m_s", "exit_mach", "throat_area_m2", "exit_area_m2")}}
    out["choices"] = {"sources": cm.SOURCES, "domains": cm.DOMAINS, "models": cm.MODELS, "starts": cm.STARTS, "presets": M.PRESETS, "cells": [M.CELLS_MIN, M.CELLS_MAX], "cpu_cells": cm.CPU_CELLS_MAX,
                      "fields": [{"id": k, "label": t, "unit": u, "scale": s} for k, (t, u, s) in post.FIELDS.items()]}
    out["label"] = cm.LABEL
    return out


def create(sc: Any, body: dict) -> dict:
    if sc.session.inputs_of("cfd") is None:
        d = _defaults(sc)
        sc.session.set_inputs("cfd", inputs=d)
    return page(sc)


def refresh_gas(sc: Any) -> None:
    """The molar mass of the engine's gas into the inputs, when it is the engine's to give: one place decides, and the result names it."""
    raw = sc.session.inputs_of("cfd")
    if raw is None or raw.get("gas", "engine") != "engine":
        return
    m = engine_molar_mass(sc)
    if m is not None and (raw.get("molar_mass_kg_mol") is None or abs(raw["molar_mass_kg_mol"] / m - 1) > 1e-9):
        sc.session.adopt("cfd", {"molar_mass_kg_mol": m})


def engine_molar_mass(sc: Any) -> float | None:
    src = ((sc.session.inputs_of("nozzle") or {}).get("engine") or {}).get("source")

    def look(values, result_status, status, why, error):
        if not values or result_status != "solved":
            return None
        if src == "liquid":
            m = (values.get("performance") or {}).get("molar_mass_kg_mol")
        else:
            m = (values.get("thermo") or {}).get("M_kg_mol") or (values.get("thermo") or {}).get("molar_mass_kg_mol")
        return float(m) if m and 0.002 <= float(m) <= 0.2 else None
    return sc.session.peek(src, look) if src in ("solid", "liquid") else None


# ----------------------------------------------------------------------------- estimates (CFD-08, SET-07)

def _adapter(body: dict) -> dict:
    a = body.get("adapter")
    a = a if isinstance(a, dict) else {}
    big = a.get("max_buffer_bytes")
    return {"name": str(a.get("name") or "")[:160], "max_buffer_bytes": int(big) if isinstance(big, (int, float)) and not isinstance(big, bool) and big > 0 else None}


def card_memory(name: str) -> dict:
    """The memory of the card with this name, from the system; the smallest card's when none matches."""
    from ..core import gpus
    rows = [r for r in gpus.listing() if r.get("memory_bytes")]
    if not rows:
        return {"bytes": None, "from": "the system does not say how much memory the graphics card has"}
    words = {w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) > 1}
    best = max(rows, key=lambda r: (len(words & set(re.findall(r"[a-z0-9]+", f"{r['name']} {r['vendor']}".lower()))), -r["memory_bytes"]))
    if words & set(re.findall(r"[a-z0-9]+", f"{best['name']} {best['vendor']}".lower())):
        return {"bytes": int(best["memory_bytes"]), "from": best["name"]}
    low = min(rows, key=lambda r: r["memory_bytes"])
    return {"bytes": int(low["memory_bytes"]), "from": f"{low['name']} (the smallest card of this computer)"}


def memory_limit(total: int | None, percent: float, largest_buffer: int | None) -> int | None:
    """Bytes a flow field may take, or None when nothing is known."""
    return int(total * percent / 100) if total else int(largest_buffer * percent / 100) if largest_buffer else None


def largest_mesh(i: Any, nozzle: dict, limit: int) -> int:
    """Cells of the largest mesh of this case that stays under the limit, to the next lower thousand."""
    from ..cfd_host import mesh as M
    lo, hi = 0, M.CELLS_MAX
    while hi - lo > 1000:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if mid < M.CELLS_MIN or _bytes(i, nozzle, mid) <= limit else (lo, mid)
    return lo // 1000 * 1000


def _bytes(i: Any, nozzle: dict, cells: int) -> int:
    from ..cfd_host import case as C
    from ..cfd_host import module as cm
    c, _ = cm.build(i, nozzle, cells)
    return C.memory_bytes(c.mesh.shape[1], c.mesh.shape[0], c.laminar, c.calm > 0)


def iterations_expected(c: Any, orders: float) -> int:
    """Iterations a run of this size usually takes. Steady: they grow with the number of cells across the flow; from T28's own runs (results/T28). A sudden start: its time over the first step."""
    if c.unsteady:
        from ..cfd_host import flow as F
        s = F.Solver(c)
        return max(1, int(2.6 * c.t_end / float(s.local_dt(s.U)[s.gas].min())))
    return int(ITERATIONS[c.meta["domain"], c.laminar] * math.sqrt(c.mesh.cells))


ITERATIONS = {("nozzle", False): 230, ("nozzle", True): 260, ("nozzle_plume", False): 380, ("nozzle_plume", True): 430}


def _rates_file(sc: Any) -> Path | None:
    p = getattr(sc.prefs, "path", None)
    return Path(p).with_name("cfd_rates.json") if p else None


def rates(sc: Any) -> dict:
    st, f = _state(sc), _rates_file(sc)
    if "rates" not in st:
        d = {}
        if f and f.is_file():
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                d = {}
        st["rates"] = {str(k): [r for r in v if isinstance(r, dict) and {"cells", "model", "ms"} <= r.keys()] for k, v in d.items() if isinstance(v, list)} if isinstance(d, dict) else {}
    return st["rates"]


def rate(sc: Any, body: dict) -> dict:
    """Keeps how long one iteration takes on a card; the newest measurement of a size replaces the older one."""
    a = _adapter(body)
    ms, cells, model = body.get("ms_per_iteration"), body.get("cells"), body.get("model")
    for v, k in ((ms, "ms_per_iteration"), (cells, "cells")):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise RouteError("BAD_VALUE", f"{k} must be a positive number", field=k)
    if model not in ("euler", "laminar") or not a["name"]:
        raise RouteError("BAD_VALUE", "name the adapter and the model", field="model")
    keep(sc, a["name"], int(cells), str(model), body.get("plume") is True, float(ms))
    return {"kept": True, "rows": len(rates(sc)[a["name"]])}


def keep(sc: Any, name: str, cells: int, model: str, plume: bool, ms: float) -> None:
    all_ = rates(sc)
    with _lock:
        rows = [r for r in all_.get(name, []) if (r["model"], r.get("plume")) != (model, plume) or not 1 / 1.1 < r["cells"] / cells < 1.1]
        all_[name] = [{"cells": cells, "model": model, "plume": plume, "ms": ms}, *rows][:RATES_KEPT]
        f = _rates_file(sc)
        if f:
            try:
                f.parent.mkdir(parents=True, exist_ok=True)
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(all_, indent=1), encoding="utf-8")
                tmp.replace(f)
            except OSError:
                pass


def speed(rows: list[dict], cells: int, model: str, plume: bool) -> dict | None:
    """{ms, near} from the measurements of one card: the nearest size, scaled with the cells. A plume is more work for every cell: a speed measured without one is not near, and the page measures again."""
    same = [r for r in rows if r["model"] == model]
    if not same:
        return None
    r = min(same, key=lambda r: (r.get("plume") is not plume, abs(math.log(r["cells"] / cells))))
    return {"ms": r["ms"] * cells / r["cells"], "near": r.get("plume") is plume and 1 / NEAR <= cells / r["cells"] <= NEAR}


def estimate(sc: Any, body: dict) -> dict:
    from ..cfd_host import case as C
    from ..cfd_host import mesh as M
    from ..cfd_host import module as cm
    from ..core import settings_file as S
    from ..core.modules import ModuleError
    i = _inputs(sc, body)
    n = _nozzle(sc)
    if n["values"] is None:
        raise RouteError("NO_NOZZLE", "this project has no solved nozzle yet" if n["status"] != "failed" else "the project's nozzle could not be solved", why="the flow field takes its contour and its gas",
                         fix="set up the nozzle on the Nozzle page and solve it", field="geometry_source", status=409)
    try:
        c, k = cm.build(i, n["values"])
    except ModuleError as exc:
        raise RouteError(exc.code, exc.message, exc.why, exc.fix, exc.field, status=409) from None
    a = _adapter(body)
    nj, ni = c.mesh.shape
    size = C.memory_bytes(ni, nj, c.laminar, c.calm > 0)
    mem, percent = card_memory(a["name"]), float(S.get(sc.prefs.get(), "gpu.memory_percent"))
    limit = memory_limit(mem["bytes"], percent, a["max_buffer_bytes"])
    model = i.model
    out: dict[str, Any] = {"cells": c.mesh.cells, "columns": ni, "rows": nj, "wanted_cells": i.wanted_cells, "memory": {"bytes": size, "limit_bytes": limit, "percent": percent, "card": mem, "fits": limit is None or size <= limit},
                           "cpu_possible": c.mesh.cells <= cm.CPU_CELLS_MAX, "ambient_p_Pa": k["ambient_p_Pa"], "t_end_s": k.get("t_end_s"), "pe_over_pa": c.meta["pe_over_pa_1d"], "throat_reynolds": c.meta["throat_reynolds"],
                           "nozzle_status": n["status"], "presets": {p: v for p, v in M.PRESETS.items()}}
    largest_one = 16 * max((ni + 1) * nj, ni * (nj + 1))
    if a["max_buffer_bytes"] and largest_one > a["max_buffer_bytes"]:
        out["memory"]["fits"] = False
    if not out["memory"]["fits"]:
        out["memory"]["largest_cells"] = largest_mesh(i, n["values"], limit or size)
    its = iterations_expected(c, i.orders)
    if not c.unsteady:
        its = min(its, i.max_iterations)
    s = speed(rates(sc).get(a["name"], []), c.mesh.cells, model, c.calm > 0) if a["name"] else None
    out["time"] = {"iterations": its, "ms_per_iteration": s["ms"] if s else None, "measured_near": bool(s and s["near"]), "seconds": its * s["ms"] / 1000 if s else None,
                   "low_s": its * s["ms"] / 1000 / SPREAD if s else None, "high_s": its * s["ms"] / 1000 * SPREAD if s else None, "cpu_seconds": its * CPU_MS_PER_CELL * c.mesh.cells / 1000 * (1.6 if c.laminar else 1.0)}
    return out


# ----------------------------------------------------------------------------- the case out, the field in

def case(sc: Any, body: dict) -> bytes:
    from ..cfd_host import case as C
    from ..cfd_host import module as cm
    from ..core.modules import ModuleError
    n = _nozzle(sc)
    timing = bool(body.get("timing"))
    if n["values"] is None or (n["status"] != "solved" and not timing):
        raise RouteError("NOZZLE_NOT_SOLVED", "the nozzle has to be solved first", why="its inputs changed since its last result" if n["values"] else "it has no result yet", fix="solve the nozzle", field="geometry_source", status=409)
    if not timing:
        refresh_gas(sc)
    i = _inputs(sc)
    e = estimate(sc, body)
    if not e["memory"]["fits"]:
        m = e["memory"]
        limit = f"{m['limit_bytes'] / 1e6:.0f} MB" if m["limit_bytes"] else "what one buffer of the card holds"
        raise RouteError("NO_MEMORY", f"this mesh takes {m['bytes'] / 1e6:.0f} MB, more than the limit of {limit}", why=f"the limit is {m['percent']:g} % of the graphics card's memory (Settings, GPU)",
                         fix=f"the largest mesh that fits has about {m['largest_cells']:,} cells", field="mesh", status=409)
    try:
        c, k = cm.build(i, n["values"])
    except ModuleError as exc:
        raise RouteError(exc.code, exc.message, exc.why, exc.fix, exc.field, status=409) from None
    head = C.header(c)
    st = _state(sc)
    if not timing:
        with _lock:
            key = f"case-{st['next']}"
            st["next"] += 1
            st["cases"][key] = {"case": c, "conditions": k, "document": sc.session.document(photos=False), "inputs": i, "opened": getattr(sc.session, "opened", 0)}
            for old in list(st["cases"])[:-PENDING]:
                del st["cases"][old]
        head["id"] = key
    head["spec"] = c.mesh.spec
    head["rules"] = {"cap": i.max_iterations, "orders": i.orders, "expected": e["time"]["iterations"]}
    head["model"] = i.model
    head["names"] = {"case": c.name, "model": cm.MODELS[i.model]}
    return C.pack({**head, **drawing(c)[0]}, {**C.arrays(c), **({} if timing else drawing(c)[1])})


def drawing(c: Any) -> tuple[dict, dict]:
    """What the page draws a field on: the corners of the cells in metres, and which cells hold gas."""
    m, L = c.mesh, c.meta["scale"]["length_m"]
    nj, ni = m.shape
    return {"columns": ni, "rows": nj, "wall_row": m.nj_in or nj, "exit_column": m.i_exit or ni}, {"nodes": np.stack([m.x, m.y], axis=-1) * L, "there": (~m.blank).astype(float)}


def mesh(sc: Any, q: dict) -> bytes:
    from ..cfd_host import case as C
    head, a = drawing(flow(sc)[0].case)
    return C.pack(head, a)


def finish(sc: Any, raw: bytes) -> dict:
    """The field of a case handed out before. The project is solved with the inputs the case was made from, so a change made meanwhile shows as outdated."""
    from ..cfd_host import case as C
    from ..core import pipeline
    from ..core.store import RunStore
    from ..io import project_file
    try:
        head, a = C.unpack(raw)
        key, U, hist = head.get("id"), a["U"], a["history"].reshape(-1, 7).astype(float)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise RouteError("BAD_FIELD", "the finished flow cannot be read", why="its block of bytes is not complete", fix="start the run again", field="field") from None
    st = _state(sc)
    with _lock:
        got = st["cases"].get(key)
    if got is None:
        raise RouteError("UNKNOWN_CASE", "this flow belongs to no case that was handed out", why="another run was started since, or the app was restarted", fix="start the run again", field="id", status=409)
    if got["opened"] != getattr(sc.session, "opened", 0):
        raise RouteError("OTHER_PROJECT", "this flow belongs to a project that is no longer open", fix="open that project and start the run again", field="id", status=409)
    c = got["case"]
    if U.size != c.U0.size or not len(hist):
        raise RouteError("BAD_FIELD", f"the finished flow has {U.size // 4:,} cells, its case {c.U0.size // 4:,}", fix="start the run again", field="field")
    def told(k: str) -> float:
        v = head.get(k)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 else 0.0
    ms, cells = told("ms_per_iteration"), c.mesh.cells
    name = str(head.get("adapter") or "WebGPU adapter")[:160]
    ok = ms > 0

    class Finished:
        """What the module's solver finds instead of a field it has to work out."""
        finished_flow = {"case": c, "conditions": got["conditions"], "U": U, "history": hist.tolist(), "stopped": bool(head.get("stopped")),
                         "solver": {"id": "webgpu", "name": "graphics card, 32-bit", "adapter": name, "seconds": told("seconds"), "ms_per_iteration": ms if ok else None,
                                    "bytes": int(told("bytes")) or None}}

        def check_cancelled(self) -> None:
            return None

        def progress(self, fraction: float, message: str = "") -> None:
            return None
    proj = project_file.loads(got["document"])
    store = RunStore()
    try:
        out = pipeline.solve(proj, "cfd", store=store, use_cache=False, force=True, upstream=False, ctx=Finished())[-1]
    finally:
        store.close()
    if out.status == "failed":
        e = out.error or {}
        raise RouteError(e.get("code") or "FAILED", e.get("message") or "the flow could not be used", e.get("why") or "", e.get("fix") or "", e.get("field") or "", status=409)
    sc.session.merge_solved(project_file.dumps(proj), ["cfd"])
    with _lock:
        st["cases"].pop(key, None)
    if ok and len(hist) > 5:
        keep(sc, name, cells, got["inputs"].model, c.calm > 0, ms)
    return page(sc)


# ----------------------------------------------------------------------------- looking at a result

def flow(sc: Any):
    """The last result as post.Flow, kept until another one replaces it."""
    from ..cfd_host import post
    st = _state(sc)
    values = sc.session.peek("cfd", lambda v, rs, s, w, e: v if v and rs == "solved" and v.get("field") else None)
    if values is None:
        raise RouteError("NO_RESULT", "there is no flow field yet", fix="press Start CFD", field="cfd", status=409)
    with _lock:
        hit = st["flow"]
        if hit is None or hit[0] is not values:
            st["flow"] = hit = (values, post.Flow.of(values))
        return hit[1], values


def _name(q: dict) -> str:
    from ..cfd_host import post
    name = q.get("name") or "mach"
    name = name[0] if isinstance(name, list) else name
    if name not in post.FIELDS:
        raise RouteError("UNKNOWN_FIELD", f"there is no quantity {str(name)[:40]!r}", fix="one of " + ", ".join(post.FIELDS), field="name")
    return name


def field(sc: Any, q: dict) -> bytes:
    from ..cfd_host import case as C
    from ..cfd_host import post
    f, v = flow(sc)
    name = _name(q)
    a = f.field(name).astype("<f4")
    label, unit, scale = post.FIELDS[name]
    return C.pack({"name": name, "label": label, "unit": unit, "scale": scale, "rows": a.shape[0], "columns": a.shape[1], "range": v["ranges"][name]}, {"q": np.where(np.isfinite(a), a, 0.0)})


def _place(x: Any, name: str) -> tuple[float, float]:
    if not isinstance(x, (list, tuple)) or len(x) != 2 or not all(isinstance(q, (int, float)) and not isinstance(q, bool) and math.isfinite(q) for q in x):
        raise RouteError("BAD_VALUE", f"{name} must be two numbers, x and r in metres", field=name)
    return float(x[0]), float(x[1])


def probe(sc: Any, body: dict) -> dict:
    x, r = _place([body.get("x_m"), body.get("r_m")], "x_m")
    got = flow(sc)[0].probe(x, r)
    return {"inside": got is not None, **(got or {"x_m": x, "r_m": r})}


def line(sc: Any, body: dict) -> dict:
    from ..cfd_host import post
    a, b = _place(body.get("from"), "from"), _place(body.get("to"), "to")
    if math.hypot(b[0] - a[0], b[1] - a[1]) <= 0:
        raise RouteError("BAD_VALUE", "the line has no length", field="to")
    n = body.get("points", 200)
    if isinstance(n, bool) or not isinstance(n, int) or not 2 <= n <= 5000:
        raise RouteError("BAD_VALUE", "points must be a whole number from 2 to 5000", field="points")
    out = flow(sc)[0].line(a, b, n)
    if not body.get("save"):
        return out
    names = list(post.FIELDS)
    rows = [",".join(["distance_m", "x_m", "r_m", *names])]
    for k in range(n):
        rows.append(",".join([f"{out['distance_m'][k]:.9g}", f"{out['x_m'][k]:.9g}", f"{out['r_m'][k]:.9g}", *("" if out["fields"][f][k] is None else f"{out['fields'][f][k]:.9g}" for f in names)]))
    return _save(sc, _file(sc, "flow field line", ".csv"), ("\r\n".join(rows) + "\r\n").encode("ascii"))


def streamlines(sc: Any, body: dict) -> dict:
    n = body.get("count", 12)
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 60:
        raise RouteError("BAD_VALUE", "count must be a whole number from 1 to 60", field="count")
    f, _ = flow(sc)
    if f.case.unsteady:
        raise RouteError("NOT_STEADY", "streamlines are for a steady flow", why="this field is one instant of a sudden start", fix="run the steady flow to see them", field="streamlines", status=409)
    return {"lines": f.streamlines(n)}


# ----------------------------------------------------------------------------- files

def _file(sc: Any, what: str, ext: str) -> str:
    st = sc.session.status()
    return f"{st.get('name') or 'project'} {what}{ext}"


def _save(sc: Any, name: str, data: bytes) -> dict:
    import base64

    from .ui_routes import default_export_dir, export_save
    folder = Path(sc.export_dir or default_export_dir())
    return export_save(folder, {"filename": name, "base64": base64.b64encode(data).decode("ascii")})


def vtk(sc: Any, body: dict) -> dict:
    from ..cfd_host import vtk as V
    f, v = flow(sc)
    return {**_save(sc, _file(sc, "flow field", ".vtk"), V.dumps(f, V.title(v, str(sc.app_info.get("name") or "")))), "cells": v["mesh"]["cells"], "fields": len(V.CELL_FIELDS) + 1}


def picture(sc: Any, raw: bytes, q: dict) -> dict:
    from ..cfd_host import post
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RouteError("NOT_A_PNG", "the picture is not a PNG", field="picture")
    name = _name(q)
    return _save(sc, _file(sc, f"flow field {re.sub(' *[(].*', '', post.FIELDS[name][0]).lower()}", ".png"), raw)


# ----------------------------------------------------------------------------- routing

GET = {"/v1/cfd/page": page}
GET_BYTES = {"/v1/cfd/field": field, "/v1/cfd/mesh": mesh}
POST = {"/v1/cfd/create": create, "/v1/cfd/estimate": estimate, "/v1/cfd/probe": probe, "/v1/cfd/line": line, "/v1/cfd/streamlines": streamlines, "/v1/cfd/vtk": vtk, "/v1/cfd/rate": rate}
POST_BYTES = {"/v1/cfd/case": case}
RAW = {"/v1/cfd/finish": BINARY_MAX, "/v1/cfd/picture": PICTURE_MAX}


def _raw(handler: Any, limit: int) -> bytes:
    try:
        n = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        n = -1
    if n < 0 or n > limit:
        handler.close_connection = True
        raise RouteError("BODY_TOO_LARGE" if n > 0 else "BAD_LENGTH", f"the request is larger than {limit >> 20} MiB" if n > 0 else "Content-Length is not a number", status=413 if n > 0 else 400)
    out = handler.rfile.read(n) if n else b""
    if len(out) != n:
        raise RouteError("BAD_LENGTH", "the request ended early")
    return out


def handle(handler: Any, method: str, path: str, q: dict[str, str]) -> bool:
    """Answer a T28 route; False when the path is no route."""
    sc = handler.sc
    want = "GET" if path in GET or path in GET_BYTES else "POST" if path in POST or path in POST_BYTES or path in RAW else None
    if want is None:
        return False
    if method != want:
        handler._err(405, "METHOD", f"use {want} on {path}")
        return True
    if path in GET:
        handler._json(200, GET[path](sc, q))
    elif path in GET_BYTES:
        handler._send(200, GET_BYTES[path](sc, q), "application/octet-stream")
    elif path in RAW:
        raw = _raw(handler, RAW[path])
        handler._json(200, finish(sc, raw) if path.endswith("finish") else picture(sc, raw, q))
    else:
        body = handler._body()
        if path in POST:
            handler._json(200, POST[path](sc, body))
        else:
            handler._send(200, POST_BYTES[path](sc, body), "application/octet-stream")
    return True
