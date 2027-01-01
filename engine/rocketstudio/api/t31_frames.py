"""CFD-09, UX-CF5 (T31, ADR-034 decision 20): the pictures of a sudden start in time, between the page's solver, their file (cfd_host/frames.py) and the page's player.

  POST /v1/cfd/frames/keep?id=&time=&iteration=   body: the state of every cell as the graphics card has it (density, momentum, energy; 32-bit): {kept, count}
  POST /v1/cfd/frames/drop        {id}: the run was cancelled: nothing stays
  GET  /v1/cfd/frames             the set of the shown result: {id, count, times_s, iterations, here, why, bytes}
  GET  /v1/cfd/frames/field?id=&name=&first=&count=   one quantity in every cell of several pictures, as one block of bytes, with the range of each
"""

from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any

import numpy as np

from ..cfd_host import frames as FR
from .ui_routes import RouteError

BLOCK = 8 << 20                                    # bytes of one answer, about: the page stays quick between two of them


def folder(sc: Any) -> Path | None:
    """Beside the history of runs; None where the app has no user folder (a test without one)."""
    return Path(sc.user_dir) / FR.FOLDER if getattr(sc, "user_dir", None) is not None else None


def begin(sc: Any, case: Any) -> FR.Keeper | None:
    """The set of a run that begins on the graphics card; None for a steady flow. A folder that cannot be written costs the pictures, not the run."""
    f = folder(sc)
    if f is None or not case.unsteady:
        return None
    try:
        return FR.Keeper(f, case)
    except OSError:
        return None


def _keeper(sc: Any, key: Any) -> FR.Keeper:
    from . import t28
    got = t28._state(sc)["cases"].get(str(key or ""))
    if got is None or got.get("frames") is None:
        raise RouteError("UNKNOWN_CASE", "no sudden start with this name is running", field="id", status=409)
    return got["frames"]


def _refused(exc: FR.FramesError) -> RouteError:
    status = {"NO_FRAMES": 404, "BAD_ID": 400, "BAD_FRAME": 400}.get(exc.code, 409)
    return RouteError(exc.code, exc.message, fix="run the sudden start again to see it in time" if exc.code in ("NO_FRAMES", "BAD_FRAMES") else "", field="id" if exc.code == "BAD_ID" else "", status=status)


def keep(handler: Any, q: dict) -> dict:
    from . import t28
    k = _keeper(handler.sc, q.get("id"))
    raw = t28._raw(handler, t28.BINARY_MAX)
    if len(raw) != 4 * k.case.U0.size:
        raise RouteError("BAD_FRAME", f"the picture has {len(raw) // 16:,} cells, its case {k.case.U0.size // 4:,}", field="frame")
    try:
        t, it = float(q.get("time", "")), int(q.get("iteration", ""))
    except ValueError:
        raise RouteError("BAD_VALUE", "a picture needs its time and its iteration", field="time") from None
    if not math.isfinite(t):
        raise RouteError("BAD_VALUE", "the time is not a number", field="time")
    try:
        return {"kept": True, "count": k.add(np.frombuffer(raw, dtype="<f4"), t, it)}
    except FR.FramesError as exc:
        raise _refused(exc) from None
    except OSError as exc:
        k.drop()
        raise RouteError("NOT_KEPT", "the pictures of this start cannot be stored", why=str(exc.strerror or exc.__class__.__name__), fix="make room on the disk; the run itself goes on", status=507) from None


def drop(sc: Any, body: dict) -> dict:
    _keeper(sc, body.get("id")).drop()
    return {"dropped": True}


# ----------------------------------------------------------------------------- the shown result's set

def shown(sc: Any) -> dict | None:
    return sc.session.peek("cfd", lambda v, rs, s, w, e: v.get("frames") if v and rs == "solved" else None)


def about(sc: Any, q: dict | None = None) -> dict:
    a, f = shown(sc), folder(sc)
    if not a:
        return {"id": None, "count": 0, "times_s": [], "iterations": [], "here": False, "why": "the shown result is no sudden start with stored pictures", "bytes": 0}
    p = FR.path_of(f, a["id"]) if f is not None else None
    here = p is not None and p.is_file()
    return {**a, "here": here, "why": "" if here else "the pictures between the start and the end stay on the computer that worked them out, until the run is deleted from the Explorer or newer ones need the room",
            "bytes": p.stat().st_size if here and p is not None else 0}


def at(sc: Any, f: Any, k: Any) -> Any:
    """The flow `f` of the shown result (post.Flow) at picture k, for a probe, a line or a file; the result itself for the last picture or None."""
    a = shown(sc)
    if k is None:
        return f
    if isinstance(k, bool) or not isinstance(k, int) or not a or not 0 <= k < a["count"]:
        raise RouteError("BAD_FRAME", "there is no such picture", field="frame")
    if k == a["count"] - 1:
        return f
    try:
        with FR.Frames(folder(sc) or "", a["id"]) as s:
            return _with(f, s.W(k, f.there))
    except FR.FramesError as exc:
        raise _refused(exc) from None


def _with(f: Any, W: np.ndarray) -> Any:
    """The same mesh and gas with another state; what was worked out from the mesh stays."""
    out = copy.copy(f)
    out.__dict__ = {k: v for k, v in f.__dict__.items() if k in ("case", "gas", "geo", "there")}
    out.W = W
    return out


def field(sc: Any, q: dict) -> bytes:
    from ..cfd_host import case as C
    from ..cfd_host import post
    from . import t28
    a, name = shown(sc), t28._name(sc, q)
    if not a or q.get("id") != a["id"]:
        raise RouteError("OTHER_FRAMES", "these pictures belong to another result", fix="load the page again", field="id", status=409)
    try:
        first, count = int(q.get("first", 0)), int(q.get("count", 1))
    except ValueError:
        first = count = -1
    if first < 0 or count < 1 or first + count > a["count"]:
        raise RouteError("BAD_FRAME", f"the pictures are numbered 0 to {a['count'] - 1}", field="first")
    f, _ = t28.flow(sc)
    f.geo                                                                         # once for all of them
    count = min(count, max(1, BLOCK // (4 * f.there.size)))
    out, ranges = np.empty((count, *f.there.shape), dtype="<f4"), []
    try:
        with FR.Frames(folder(sc) or "", a["id"]) as s:
            for k in range(count):
                x = _with(f, s.W(first + k, f.there)).field(name)
                inside = x[f.there]
                lo, hi = np.percentile(inside, (0.5, 99.5))
                ranges.append([float(inside.min()), float(inside.max()), float(lo), float(hi)])
                out[k] = np.where(f.there, x, 0.0)
    except FR.FramesError as exc:
        raise _refused(exc) from None
    label, unit, scale = post.FIELDS[name]
    return C.pack({"name": name, "label": label, "unit": unit, "scale": scale, "first": first, "count": count, "of": a["count"], "rows": out.shape[1], "columns": out.shape[2], "ranges": ranges}, {"q": out.reshape(-1)})


# ----------------------------------------------------------------------------- the history

def of_runs(store: Any, ids: list[int]) -> list[str]:
    """The sets that these runs of the history name."""
    out = set()
    for k in range(0, len(ids), 900):
        part = ids[k:k + 900]
        for r in store._all(f"SELECT json_extract(result_json, '$.frames.id') AS id FROM runs WHERE module = 'cfd' AND result_json IS NOT NULL AND id IN ({','.join('?' * len(part))})", part):
            if r["id"]:
                out.add(r["id"])
    return sorted(out)


def forget(sc: Any, store: Any, keys: list[str]) -> int:
    """Removes the sets that no run of the history names any more (after some were deleted)."""
    f = folder(sc)
    if f is None or not keys:
        return 0
    used = {r["id"] for r in store._all("SELECT json_extract(result_json, '$.frames.id') AS id FROM runs WHERE module = 'cfd' AND result_json IS NOT NULL")}
    return FR.remove(f, [k for k in keys if k not in used])


GET = {"/v1/cfd/frames": about}
GET_BYTES = {"/v1/cfd/frames/field": field}
RAW = {"/v1/cfd/frames/keep": keep}
POST = {"/v1/cfd/frames/drop": drop}
