"""One Mach number or many round the same body, and the drag table for the flight (CFD-04, CFD-08; ADR-032 decisions 12 to 14).

All points share one mesh. They run in rising order, each from the finished flow of the one before; each has its own verdict. The field of one point is kept: the last one that settled, or the last one."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import numpy as np

from . import body as B
from . import flow as F
from . import monitor as mon
from .case import CaseError
from .gas import Gas

POINTS_MAX = 24
DEFAULT_MACHS = (0.4, 0.7, 0.9, 1.1, 1.3, 1.6, 2.0)
NEAR_ONE = (0.95, 1.05)


def machs(given: Sequence[float] | None) -> list[float]:
    """The Mach numbers in rising order; CaseError when they are not ones the flow can take."""
    out = sorted({round(float(m), 4) for m in (given or DEFAULT_MACHS)})
    if not out or len(out) > POINTS_MAX:
        raise CaseError("BAD_SWEEP", f"{len(out)} Mach numbers: a sweep has 1 to {POINTS_MAX}", field="machs")
    for m in out:
        if not B.MACH_MIN <= m <= B.MACH_MAX:
            raise CaseError("BAD_MACH", f"Mach {m:g} is outside {B.MACH_MIN:g} to {B.MACH_MAX:g}", why="below, the time step of this solver makes no headway; above, air is no longer a gas with constant heat capacity", fix="take a Mach number inside", field="machs")
    return out


def cases(o: B.Outline, gas: Gas, wanted: Sequence[float], cells: int) -> F.Case:
    """The first point's case; the others follow from it with `next_case`."""
    m = B.body_mesh(o, cells, wanted)
    return B.on_mesh(m, gas, wanted[0])


def next_case(before: F.Case, U: np.ndarray, gas: Gas, mach: float) -> F.Case:
    """The case of the next Mach number, starting from a finished flow."""
    U = np.asarray(U, float).reshape(before.U0.shape)
    W = F.primitive(U, B.GAMMA)
    usable = np.isfinite(W).all() and (W[..., 0] > 0).all() and (W[..., 3] > 0).all()
    return B.on_mesh(before.mesh, gas, mach, U0=B.scaled(U, before.meta["mach"], mach) if usable else None)


def table(o: B.Outline, points: Sequence[Mapping[str, Any]], model: Any, altitude_m: float) -> list[dict[str, Any]]:
    """One row per Mach number: the body's pressure drag from the flow by part, the same from the drag build-up, and the rocket's whole coefficient with either."""
    from ..aero import drag as D
    air, rows = D.isa(altitude_m), []
    for p in points:
        d, conv = p["drag"], p["convergence"]
        up = D.build_up(model, p["mach"], air)
        by = {r["id"]: r for r in up["rows"]}
        mine = [r for r in d["parts"] if not r["step"] and r["id"] in by]
        free = [r for r in mine if by[r["id"]].get("override") is None]
        rows.append({"mach": p["mach"], "cd": d["cd"], "cd_steps": d["cd_steps"], "parts": d["parts"], "build_up_body_pressure": float(sum(by[r["id"]]["pressure"] for r in mine)), "build_up_total": float(up["cd"]),
                     "total": float(up["cd"] + sum(r["cd"] - by[r["id"]]["pressure"] for r in free)), "verdict": conv["verdict"], "words": conv["words"], "converged": conv["converged"], "iterations": conv["iterations"], "orders": conv["orders"], "balance": p["balance"]})
    return rows


def verdict(rows: Sequence[Sequence[float]], cap: int, orders: float) -> dict[str, Any]:
    m = mon.judge([r[:6] for r in rows], cap, orders)
    v = m.verdict or "not_converged"
    return {"verdict": v, "words": mon.WORDS[v], "converged": v in ("converged", "floor"), "iterations": int(rows[-1][0]), "orders": m.fallen, "change": m.change if math.isfinite(m.change) else None}


def for_flight(values: Mapping[str, Any]) -> dict[str, Any]:
    """What "Send to Aerodynamics" stores there (AER-04): the settled points only, with the outline they belong to."""
    b = values["body"]
    rows = [r for r in values["sweep"] if r["converged"]]
    if len(rows) < 2:
        raise CaseError("TOO_FEW_POINTS", ("no" if not rows else str(len(rows))) + " Mach number" + ("" if len(rows) < 2 else "s") + " settled", why="a curve for the flight needs at least two", fix="run a sweep over the Mach numbers of the flight", field="machs")
    names = [(p["id"], p["name"]) for p in rows[0]["parts"] if not p["step"]]
    return {"name": f"flow field, {values['mesh']['cells']:,} cells", "mach": [r["mach"] for r in rows], "parts": [{"id": i, "name": n, "cd": [next(p["cd"] for p in r["parts"] if p["id"] == i and not p["step"]) for r in rows]} for i, n in names],
            "ref_area_m2": b["outline"]["ref_area_m2"], "outline_key": b["outline_key"], "altitude_m": b["altitude_m"], "cells": values["mesh"]["cells"], "left_out_points": [r["mach"] for r in values["sweep"] if not r["converged"]]}
