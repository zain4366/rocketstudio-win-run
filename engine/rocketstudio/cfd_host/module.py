"""Flowfield Studio as a project module (T28, T29; CFD-01 to CFD-04, CFD-07, CFD-08, CFD-10, CFD-11, SOL-09; ADR-031, ADR-032).

Inputs (SI, project file modules.cfd.inputs)
  geometry_source   "nozzle": the project's nozzle, its contour and its gas; "solid": the gas in the bore of the solid motor at an instant of the burn (port.py); "design": the air round the rocket's
                    body at one Mach number or many (body.py, sweep.py). The last two are inviscid and steady
  domain            "nozzle_plume" | "nozzle"
  model             "euler" (no friction) | "laminar" | "turbulent" (T32a, turbulence.py; a steady flow only)
  start             "steady" | "sudden": from ambient gas at rest, chamber conditions at the inlet from the first instant, until t_end_s (nothing entered: long enough to settle)
  mesh              "draft" | "coarse" | "medium" | "fine" | "custom" with `cells`
  chamber           "average" | "highest" pressure of the engine, or "own" with pc_Pa
  ambient           "engine": the pressure the engine was worked out for; "altitude" with altitude_m; "own" with ambient_p_Pa. ambient_T_K
  gas               "engine": molar mass from the engine's result, kept in molar_mass_kg_mol by the page; "own"
  plume_length_d    exit diameters; nothing entered: 6, longer for a strongly under-expanded jet
  max_iterations, orders     when a steady run ends (PLAN 8.10)
  instant, t_burn_s, gap_m   "solid": "start" | "peak" | "end" | "custom" with t_burn_s; the gap between two segments, assumed when nothing is entered
  machs                      "design": Mach numbers in any order; altitude_m is the height of the air (nothing entered: sea level)

A sudden start keeps its pictures in time where `ctx.frames_folder` says (frames.py); the result then names them.
A finished field from the graphics card reaches the solver as `ctx.finished_flow` (api/t28.py); without one the engine's own solver runs, up to the coarse mesh."""

from __future__ import annotations

import math
import time
from dataclasses import replace
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from ..core import credibility as cr
from ..core.modules import ModuleError, SolverOutput
from . import body as B
from . import case as C
from . import flow as F
from . import frames
from . import mesh as M
from . import monitor as mon
from . import port as P
from . import post
from . import sweep as W_
from .gas import Gas

MODULE_ID = "cfd"
CPU_CELLS_MAX = 26_250                                       # the coarse mesh and what its rounding may add
MOLAR_MASS_ASSUMED = 0.024
LABEL = "nonreacting, preliminary: not combustion CFD, not conjugate heat transfer"
SOURCES = [{"id": "nozzle", "label": "The project's nozzle", "available": True, "why": ""}, {"id": "solid", "label": "Port flow in the grain", "available": True, "why": ""},
           {"id": "design", "label": "Outside of the rocket", "available": True, "why": ""}]
NEW_INPUTS = ("instant", "t_burn_s", "gap_m", "machs")        # T29: written only when they are used, so that a project of before keeps its bytes and its hash
MODELS = {"euler": "Inviscid (Euler)", "laminar": "Laminar", "turbulent": "Turbulent"}
DOMAINS = {"nozzle_plume": "Nozzle and plume", "nozzle": "Nozzle alone"}
STARTS = {"steady": "Steady flow", "sudden": "Sudden start"}
SETTLE = 6.0                                                 # a sudden start: passes of a sound wave through the nozzle until it has settled
HISTORY_ROWS = 600


class CfdInputs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    geometry_source: Literal["nozzle", "solid", "design"] = "nozzle"
    domain: Literal["nozzle_plume", "nozzle"] = "nozzle_plume"
    model: Literal["euler", "laminar", "turbulent"] = "euler"
    start: Literal["steady", "sudden"] = "steady"
    t_end_s: float | None = Field(None, gt=0, le=60)
    mesh: Literal["draft", "coarse", "medium", "fine", "custom"] = "medium"
    cells: int | None = Field(None, ge=M.CELLS_MIN, le=M.CELLS_MAX)
    chamber: Literal["average", "highest", "own"] = "average"
    pc_Pa: float | None = Field(None, gt=0, le=1e9)
    ambient: Literal["engine", "altitude", "own"] = "engine"
    altitude_m: float | None = Field(None, ge=0, le=100_000)
    ambient_p_Pa: float | None = Field(None, ge=0, le=1e8)
    ambient_T_K: float = Field(288.15, ge=100, le=1000)
    gas: Literal["engine", "own"] = "engine"
    molar_mass_kg_mol: float | None = Field(None, ge=0.002, le=0.2)
    plume_length_d: float | None = Field(None, ge=2, le=40)
    max_iterations: int = Field(mon.CAP, ge=100, le=mon.CAP)
    orders: float = Field(mon.ORDERS_MIN, ge=mon.ORDERS_MIN, le=8)
    instant: Literal["start", "peak", "end", "custom"] | None = None
    t_burn_s: float | None = Field(None, ge=0, le=3600)
    gap_m: float | None = Field(None, ge=0, le=1)
    machs: list[float] | None = Field(None, min_length=1, max_length=W_.POINTS_MAX)

    @model_serializer(mode="wrap")
    def _drop_absent(self, handler):
        d = handler(self)
        for k in NEW_INPUTS:
            if d.get(k) is None:
                d.pop(k, None)
        return d

    @model_validator(mode="after")
    def _own_values(self):
        for choice, value, text in ((self.mesh == "custom", self.cells, "the number of cells of an own mesh"), (self.chamber == "own", self.pc_Pa, "the chamber pressure"),
                                    (self.ambient == "altitude", self.altitude_m, "the altitude"), (self.ambient == "own", self.ambient_p_Pa, "the ambient pressure"), (self.gas == "own", self.molar_mass_kg_mol, "the molar mass")):
            if choice and value is None:
                raise ValueError(f"enter {text}")
        if self.instant == "custom" and self.t_burn_s is None and self.geometry_source == "solid":
            raise ValueError("enter the time in the burn")
        if self.geometry_source != "nozzle" and (self.model != "euler" or self.start != "steady"):
            raise ValueError("this case is worked out without friction and as a steady flow only")
        if self.model == "turbulent" and self.start != "steady":
            raise ValueError("a turbulent flow is worked out as a steady flow only")
        if self.geometry_source == "design":
            try:
                W_.machs(self.machs)
            except C.CaseError as exc:
                raise ValueError(exc.message) from None
        return self

    @property
    def wanted_cells(self) -> int:
        return int(self.cells) if self.mesh == "custom" else M.PRESETS[self.mesh]


def default_inputs(changes: dict | None = None) -> dict[str, Any]:
    """The inputs of a new flow field; `changes`: what the user's settings say (core/settings_file.module_defaults)."""
    return CfdInputs(**(changes or {})).model_dump(mode="json", exclude_none=True)


# ----------------------------------------------------------------------------- from the nozzle's result to a case

def conditions(i: CfdInputs, nozzle: dict) -> dict[str, Any]:
    """Gas and surroundings: {gas, p0_from, ambient_p_Pa, ambient_from, molar_mass_from}."""
    from ..nozzle.flow import ambient_pressure
    op = nozzle["operating"]
    p0, p0_from = {"average": (op["pc_Pa"], "average chamber pressure of the engine"), "highest": (op["pc_max_Pa"], "highest chamber pressure of the engine"), "own": (i.pc_Pa, "entered")}[i.chamber]
    if i.ambient == "engine":
        pa, pa_from = op["ambient_p_Pa"], "the pressure the engine was worked out for"
    elif i.ambient == "altitude":
        pa, pa_from = ambient_pressure(i.altitude_m), f"standard atmosphere at {i.altitude_m:g} m"
    else:
        pa, pa_from = i.ambient_p_Pa, "entered"
    m = i.molar_mass_kg_mol or MOLAR_MASS_ASSUMED
    m_from = "entered" if i.gas == "own" else "the engine's combustion gas" if i.molar_mass_kg_mol else "assumed"
    return {"gas": Gas(float(op["gamma"]), float(p0), float(op["cstar_m_s"]), float(m)), "p0_from": p0_from, "ambient_p_Pa": float(pa), "ambient_from": pa_from, "molar_mass_from": m_from}


def time_to_settle(c: F.Case) -> float:
    """Seconds a sudden start takes: some passes of sound through the nozzle, and the jet's way through the plume."""
    m = c.mesh
    x = m.x[0]
    ie = m.i_exit if m.i_exit is not None else len(x) - 1
    return float((SETTLE * (x[ie] - x[0]) + 1.5 * (x[-1] - x[ie])) * c.meta["scale"]["time_s"])


MISSING = {"nozzle": ("NO_NOZZLE", "the flow field needs the project's nozzle, and it has not been solved", "solve the nozzle first"), "solid": ("NO_MOTOR", "the port flow needs the project's solid motor, and it has not been simulated", "simulate the motor on the Solid Motor page"),
           "design": ("NO_ROCKET", "the flow round the body needs the project's rocket, and there is none", "design a rocket on the Rocket Designer page")}


def given(i: CfdInputs, upstream: dict) -> dict:
    """What the case is made from: the nozzle's result; the motor's inputs and result; the rocket. ModuleError when it is not there."""
    v = upstream.get(i.geometry_source)
    if not v or (i.geometry_source == "design" and not isinstance(v.get("design"), dict)):
        code, message, fix = MISSING[i.geometry_source]
        raise ModuleError(code, message, fix=fix, field="geometry_source")
    if i.geometry_source == "solid":
        return {"inputs": (upstream.get("_inputs") or {}).get("solid") or {}, "values": v}
    return v


def build(i: CfdInputs, source: dict, cells: int | None = None) -> tuple[F.Case, dict[str, Any]]:
    """The case and the conditions it stands for; ModuleError with the field when it cannot be made. source: what `given` returns."""
    if i.geometry_source == "nozzle":
        return _build_nozzle(i, source, cells)
    try:
        if i.geometry_source == "solid":
            p = P.motor_at(source["inputs"], source["values"], i.instant or "peak", i.t_burn_s, i.gap_m, i.molar_mass_kg_mol if i.gas == "own" else None)
            return P.on_mesh(P.port_mesh(p, cells or i.wanted_cells), p), {"gas": p.gas, "port": p, "instants": P.instants(source["values"])}
        model = body_model(source)
        o, gas, wanted = B.outline(model), B.air(i.altitude_m or 0.0), W_.machs(i.machs)
        return W_.cases(o, gas, wanted, cells or i.wanted_cells), {"gas": gas, "outline": o, "machs": wanted, "altitude_m": i.altitude_m or 0.0, "model": model}
    except C.CaseError as exc:
        raise ModuleError(exc.code, exc.message, why=exc.why, fix=exc.fix, field=exc.field) from None


def body_model(source: dict) -> Any:
    """The aerodynamic view of the rocket's active stages, as the drag build-up takes them."""
    from ..aero import geometry
    from ..aero.module import configuration
    return geometry.build(source["design"], configuration(source["design"], None)[0])


def _build_nozzle(i: CfdInputs, nozzle: dict, cells: int | None = None) -> tuple[F.Case, dict[str, Any]]:
    k = conditions(i, nozzle)
    g = nozzle["geometry"]
    kw = dict(cells=cells or i.wanted_cells, domain=i.domain, ambient_p_Pa=k["ambient_p_Pa"], ambient_T_K=i.ambient_T_K, laminar=i.model == "laminar", turbulent=i.model == "turbulent", plume_length_d=i.plume_length_d)
    try:
        c = C.nozzle_case(nozzle["contour"], k["gas"], **kw, name=DOMAINS[i.domain])
        if i.start == "sudden":
            t = i.t_end_s or time_to_settle(c)
            rt = c.meta["scale"]["length_m"]
            c = C.on_mesh(c.mesh, k["gas"], rt, ambient_p_Pa=k["ambient_p_Pa"], ambient_T_K=i.ambient_T_K, laminar=i.model == "laminar", t_end_s=t, name=DOMAINS[i.domain])
            k["t_end_s"] = t
    except C.CaseError as exc:
        raise ModuleError(exc.code, exc.message, why=exc.why, fix=exc.fix, field=exc.field) from None
    k["divergence"] = (g.get("divergence") or {}).get("factor")
    return c, k


# ----------------------------------------------------------------------------- the engine's own solver

def march(c: F.Case, cap: int, orders: float, ctx: Any = None) -> dict[str, Any]:
    """The engine's own solver to its end: the same samples and the same rule as the page."""
    s, m = F.Solver(c), None if c.unsteady else mon.Monitor(cap, orders)
    level = P.Level(**c.meta["level"]) if c.watch == "port" else None
    rows, t0, told = [], time.perf_counter(), 0.0
    first = 0.0
    keep = frames.Keeper(ctx.frames_folder, c) if c.unsteady and getattr(ctx, "frames_folder", None) else None          # T31: a sudden start's pictures in time
    while True:
        r = s.step()
        n = s.iterations
        if keep and not s.done:
            keep.offer(s.U, s.time, n)
        if n <= mon.FIRST or n % mon.EVERY == 0 or s.done or n >= cap:
            rows.append([n, *sample(s, r), s.time])
            first = max(first, r) if n <= mon.FIRST else first
            if m is not None and m.add(*rows[-1][:6]):
                break
            k = level.add(n, *rows[-1][4:6]) if level else 0.0
            if k:
                s.U *= k
        if s.done or (c.unsteady and n >= cap):
            break
        now = time.perf_counter()
        if ctx is not None and now - told > 0.25:
            told = now
            check = getattr(ctx, "check_cancelled", None)
            if check:
                try:
                    check()
                except BaseException:
                    if keep:
                        keep.drop()
                    raise
            down = math.log10(first / r) if first > 0 and r > 0 else 0.0
            part = s.time / c.t_end if c.unsteady else max(0.0, min(0.95, down / orders))
            getattr(ctx, "progress", lambda *a: None)(part, f"iteration {n:,}, residual {r:.1e}")
    U = s.U
    if not np.isfinite(U[~c.mesh.blank]).all():
        if keep:
            keep.drop()
        raise ModuleError("DIVERGED", "the flow field diverged", why=f"a number stopped being finite after {s.iterations:,} iterations", fix="try a finer mesh, or the inviscid model", field="mesh")
    dt = time.perf_counter() - t0
    return {"U": U, **({"nu": s.turb.nu} if s.turb else {}), "history": rows, "stopped": False, "frames": keep, "solver": {"id": "numpy", "name": "the engine's own solver, 64-bit", "adapter": None, "seconds": dt, "ms_per_iteration": 1000 * dt / s.iterations, "bytes": None}}


def sample(s: F.Solver, residual: float) -> tuple[float, float, float, float, float]:
    """(residual, thrust, Mach number, flow in, flow out) as solver.js reads them."""
    c = s.case
    nj, ie = c.mesh.nj_in or c.mesh.shape[0], c.mesh.i_exit or c.mesh.shape[1]
    out, W = s.FI[:nj, ie], F.primitive(s.U[:nj, ie - 1], c.gamma)
    mach = np.sqrt((W[:, 1] ** 2 + W[:, 2] ** 2) * W[:, 0] / (c.gamma * W[:, 3]))
    mass = out[:, 0]
    thrust, into, away = float(out[:, 1].sum()), float(s.FI[:nj, 0, 0].sum()), float(mass.sum())
    if c.watch == "port":
        into = c.meta["mass_in"]
    elif c.watch == "body":
        a, b = c.meta["body"]
        thrust, away = -float(s.FJ[0, a:b, 1].sum()), away + float(s.FJ[-1, :, 0].sum())
    return residual, thrust, float((mach * mass).sum() / mass.sum()) if mass.sum() else 0.0, into, away


# ----------------------------------------------------------------------------- the result

def solve(inputs: CfdInputs, upstream: dict, settings: dict, ctx: Any) -> SolverOutput:
    source = given(inputs, upstream)
    done = getattr(ctx, "finished_flow", None)
    if done is None:
        c, k = build(inputs, source)
        if c.mesh.cells > CPU_CELLS_MAX:
            raise ModuleError("TOO_LARGE_FOR_CPU", f"{c.mesh.cells:,} cells are too many for the engine's own solver, which takes up to {CPU_CELLS_MAX:,}", why="a run of this size belongs on the graphics card",
                              fix="start it on the Flowfield Studio page, or choose the coarse or the draft mesh", field="mesh")
        done = march(c, inputs.max_iterations, inputs.orders, ctx) if inputs.geometry_source != "design" else march_sweep(inputs, c, k, ctx)
    else:
        c, k = done["case"], done["conditions"]
    return {"nozzle": finish, "solid": finish_port, "design": finish_body}[inputs.geometry_source](inputs, source, c, k, done)


def march_sweep(i: CfdInputs, c: F.Case, k: dict[str, Any], ctx: Any) -> dict[str, Any]:
    """Every Mach number with the engine's own solver, one after the other."""
    points, n = [], len(k["machs"])

    class Part:
        """The share of one point in the whole progress."""
        def __init__(self, at: int):
            self.at = at

        def check_cancelled(self) -> None:
            getattr(ctx, "check_cancelled", lambda: None)()

        def progress(self, part: float, text: str = "") -> None:
            getattr(ctx, "progress", lambda *a: None)((self.at + part) / n, f"Mach {k['machs'][self.at]:g} ({self.at + 1} of {n}), {text}")
    for at, mach in enumerate(k["machs"]):
        if at:
            c = W_.next_case(c, points[-1]["U"], k["gas"], mach)
        points.append({"mach": mach, **march(c, i.max_iterations, i.orders, Part(at))})
    return {"points": points}


def usable(c: F.Case, U: Any) -> np.ndarray:
    """The state of a finished field, as it is stored; ModuleError when it holds numbers no gas has."""
    there = ~c.mesh.blank
    U = np.where(there[..., None], np.asarray(U, float).reshape(c.U0.shape), F.conserved(1.0, 0.0, 0.0, 1.0, c.gamma))
    W = F.primitive(U, c.gamma)
    if not np.isfinite(W[there]).all() or not (W[there][:, 0] > 0).all() or not (W[there][:, 3] > 0).all():
        raise ModuleError("DIVERGED", "the flow field is not usable", why="it holds densities or pressures that are not positive numbers", fix="try a finer mesh, or the inviscid model", field="mesh")
    return np.where(there[..., None], W.astype("f4").astype(float), W)                        # what is stored is what is shown


def _common(i: CfdInputs, c: F.Case, gas: Gas, name: str, domain: str) -> dict[str, Any]:
    L = c.meta["scale"]["length_m"]
    return {"case": {"source": i.geometry_source, "name": name, "domain": domain, "model": "euler", "model_name": MODELS["euler"], "start": "steady", "t_end_s": None, "preset": i.mesh, "ambient_p_Pa": None, "ambient_from": None, "ambient_T_K": None, "contour": None, "engine": None},
            "mesh": {"cells": c.mesh.cells, "columns": c.mesh.shape[1], "rows": c.mesh.shape[0], "rows_in_nozzle": None, "throat_radius_m": L, "exit_radius_m": None, "exit_x_m": None, "spec": c.mesh.spec}, "label": LABEL, "badge": cr.ESTIMATE}


def finish_port(i: CfdInputs, source: dict, c: F.Case, k: dict[str, Any], done: dict[str, Any]) -> SolverOutput:
    """The stored result of a port's flow (CFD-03, SOL-09)."""
    W, gas, p = usable(c, done["U"]), k["gas"], k["port"]
    f = P.PortFlow(c, W, gas)
    f.port = p
    out = _common(i, c, gas, "Port flow", "port")
    out["case"].update(instant=p.instant, instant_name=P.INSTANTS[p.instant], t_s=p.t_s)
    out.update(gas={"gamma": gas.gamma, "p0_Pa": gas.p0_Pa, "p0_from": "the solid motor's chamber pressure at this instant", "T0_K": gas.t0_K, "cstar_m_s": gas.cstar_m_s, "molar_mass_kg_mol": gas.molar_mass_kg_mol,
                    "molar_mass_from": "entered" if i.gas == "own" else "the propellant's combustion gas", "throat_reynolds": c.meta["throat_reynolds"], "viscosity_Pa_s": None, "prandtl": None},
               convergence=_convergence(i, c, done["history"], bool(done.get("stopped"))), solver=dict(done["solver"]), **P.results(f), instants=k["instants"], field=post.encode(W, ~c.mesh.blank))
    warn = _settled_warnings(out) + list(p.notes)
    if i.mesh == "draft" or c.mesh.cells < 10_000:
        warn.append("A mesh this small is for a first look: the profile across a narrow port is coarse.")
    return SolverOutput(values=out, warnings=warn, credibility=_known(["cfd.euler", "cfd.port"], {"geometry": "solid motor result: grain at this instant", "gas": "solid motor result: gamma, c*, chamber pressure", "ambient": "none: the mesh ends where the flow is supersonic"}))


def finish_body(i: CfdInputs, source: dict, c: F.Case, k: dict[str, Any], done: dict[str, Any]) -> SolverOutput:
    """The stored result of one Mach number or a sweep round the body (CFD-04, CFD-08)."""
    gas, o, points, kept = k["gas"], k["outline"], [], []
    for p in done["points"]:
        at = B.on_mesh(c.mesh, gas, p["mach"])
        try:
            W = usable(at, p["U"])
        except ModuleError:
            if len(done["points"]) == 1:
                raise
            points.append({"mach": p["mach"], "drag": None, "history": p["history"], "solver": p["solver"]})
            continue
        f = B.BodyFlow(at, W, gas)
        f.shape = o
        points.append({"mach": p["mach"], "drag": f.drag(), "balance": f.balance(), "convergence": _convergence(i, at, p["history"], bool(p.get("stopped")), f), "solver": p["solver"]})
        kept.append((points[-1], f, W))
    if not kept:
        raise ModuleError("DIVERGED", "no Mach number gave a usable flow", fix="try a finer mesh", field="mesh")
    shown, f, W = next((q for q in reversed(kept) if q[0]["convergence"]["converged"]), kept[-1])
    out = _common(i, c, gas, "Outside of the rocket", "body")
    out["case"].update(mach=shown["mach"], machs=[p["mach"] for p in points], machs_wanted=k["machs"])
    lost = [p["mach"] for p in points if p["drag"] is None]
    whole = [p for p in points if p["drag"] is not None]
    solver = dict(shown["solver"], seconds=sum(p["solver"].get("seconds") or 0.0 for p in points))
    out.update(gas={"gamma": gas.gamma, "p0_Pa": gas.p0_Pa, "p0_from": f"standard atmosphere at {k['altitude_m']:g} m", "T0_K": gas.t0_K, "cstar_m_s": gas.cstar_m_s, "molar_mass_kg_mol": gas.molar_mass_kg_mol, "molar_mass_from": "air", "throat_reynolds": None,
                    "viscosity_Pa_s": None, "prandtl": None},
               convergence=shown["convergence"], solver=solver, sweep=W_.table(o, whole, k["model"], k["altitude_m"]), lost_machs=lost,
               body={"outline": o.as_dict(), "outline_key": B.outline_key(o), "altitude_m": k["altitude_m"], "length_m": o.length, "diameter_m": 2 * o.radius, "base_radius_m": o.base_radius, "cd": shown["drag"]["cd"], "left_out": o.left_out, "notes": o.notes, "alpha_deg": 0.0},
               drag=shown["drag"], lines=f.lines(), ranges=f.ranges(), balance={"mass": shown["balance"], "force": None, "steady": True}, histories=[{"mach": p["mach"], "history": p["convergence"]["history"]} for p in whole], field=post.encode(W, ~c.mesh.blank))
    warn = _settled_warnings(out) if len(points) == 1 else [f"Mach {r['mach']:g}: {r['words']}, {r['orders']:.1f} orders. This point is not sent to Aerodynamics." for r in out["sweep"] if not r["converged"]]
    warn += [f"Mach {m:g}: the flow diverged. Try a finer mesh." for m in lost]
    if len(points) < len(k["machs"]):
        warn.append(f"The sweep was stopped after {len(points)} of {len(k['machs'])} Mach numbers.")
    if any(W_.NEAR_ONE[0] <= p["mach"] <= W_.NEAR_ONE[1] for p in points):
        warn.append("Between Mach 0.95 and 1.05 the disturbance of a body reaches very far to the side: these points are the least certain ones.")
    if o.left_out:
        warn.append(f"Not in this flow: {', '.join(o.left_out)}. Their drag comes from the drag build-up.")
    warn += o.notes
    if i.mesh == "draft" or c.mesh.cells < 10_000:
        warn.append("A mesh this small is for a first look: shocks are smeared, and the drag is less certain.")
    return SolverOutput(values=out, warnings=warn, credibility=_known(["cfd.euler", "cfd.body"], {"geometry": "rocket design: bodies on the axis of the active stages", "gas": f"standard atmosphere at {k['altitude_m']:g} m", "ambient": f"standard atmosphere at {k['altitude_m']:g} m"}))


def _known(ids: list[str], src: dict[str, str]) -> list[cr.CredibilityRecord]:
    known = cr.load_methods()
    return [cr.evaluate(known.get(m) or cr.MethodRecord(method_id=m, title=m, module=MODULE_ID, kind="estimate", reference="ADR-032"), {}, src) for m in ids]


def _settled_warnings(v: dict[str, Any]) -> list[str]:
    conv = v["convergence"]
    if conv["converged"]:
        return []
    return [("The run was stopped" if conv["stopped"] else f"The run ended after {conv['iterations']:,} iterations") + f" with the residual {conv['orders']:.1f} orders down: not converged. The picture and the numbers may still change."]


def finish(i: CfdInputs, nozzle: dict, c: F.Case, k: dict[str, Any], done: dict[str, Any]) -> SolverOutput:
    """The stored result from a finished field U (as conserved quantities) and its history."""
    there = ~c.mesh.blank
    W = usable(c, done["U"])
    if c.turbulent:
        nu = np.where(there, np.asarray(done["nu"], float).reshape(c.mesh.shape), 0.0)
        if not np.isfinite(nu).all() or (nu < 0).any():
            raise ModuleError("DIVERGED", "the turbulence of the flow field is not usable", why="it holds numbers that no flow has", fix="try a finer mesh, or the inviscid model", field="mesh")
        c = replace(c, nu0=nu.astype("f4").astype(float))
    fl = post.Flow(c, W, k["gas"])
    values = post.results(fl, divergence=k["divergence"])
    gas, rows = k["gas"], done["history"]
    convergence = _convergence(i, c, rows, bool(done.get("stopped")))
    steady = not c.unsteady
    op = nozzle["operating"]
    out: dict[str, Any] = {
        "case": {"source": i.geometry_source, "name": c.name, "domain": i.domain, "model": i.model, "model_name": MODELS[i.model], "start": i.start, "t_end_s": k.get("t_end_s"), "preset": i.mesh, "ambient_p_Pa": k["ambient_p_Pa"],
                 "ambient_from": k["ambient_from"], "ambient_T_K": i.ambient_T_K, "contour": nozzle["geometry"]["type"], "engine": nozzle.get("source")},
        "gas": {"gamma": gas.gamma, "p0_Pa": gas.p0_Pa, "p0_from": k["p0_from"], "T0_K": gas.t0_K, "cstar_m_s": gas.cstar_m_s, "molar_mass_kg_mol": gas.molar_mass_kg_mol, "molar_mass_from": k["molar_mass_from"],
                "throat_reynolds": c.meta["throat_reynolds"], "viscosity_Pa_s": gas.mu0 if c.laminar else None, "prandtl": gas.prandtl if c.laminar else None},
        "mesh": {"cells": c.mesh.cells, "columns": c.mesh.shape[1], "rows": c.mesh.shape[0], "rows_in_nozzle": c.mesh.nj_in, "throat_radius_m": c.meta["scale"]["length_m"],
                 "exit_radius_m": c.meta["exit_radius"] * c.meta["scale"]["length_m"], "exit_x_m": float(c.mesh.x[0, c.mesh.i_exit]) * c.meta["scale"]["length_m"], "spec": c.mesh.spec},
        "convergence": convergence, "solver": dict(done["solver"]), **values, "engine_thrust_vac_N": op["thrust_vac_N"], "label": LABEL, "badge": cr.ESTIMATE, "field": post.encode(W, there),
    }
    kept = done["frames"].finish(out["field"], W, rows[-1][6], rows[-1][0]) if done.get("frames") else None
    if kept:                                                                                       # T31: which pictures in time belong to this result; they are not in it
        out["frames"] = kept
    if c.turbulent:                                                                                # T32a: what the eddy viscosity follows from; results of before have no such part
        out["eddy"] = post.encode_eddy(c.nu0, there)
    return SolverOutput(values=out, warnings=_warnings(i, out, steady), credibility=_records(i, out))


def _convergence(i: CfdInputs, c: F.Case, rows: list, stopped: bool, body: Any = None) -> dict[str, Any]:
    a = np.asarray(rows, float)
    n = int(a[-1, 0])
    if c.unsteady:
        reached = float(a[-1, 6] * c.meta["scale"]["time_s"])
        ok = a[-1, 6] >= c.t_end * (1 - 1e-6)
        out = {"verdict": "ended" if ok else "not_ended", "words": "ran to its end" if ok else "stopped before its end", "converged": None, "iterations": n, "time_reached_s": reached, "orders": None, "change": None, "balance": None}
    else:
        m = mon.judge([r[:6] for r in rows], i.max_iterations, i.orders)
        v = m.verdict or "not_converged"
        change = m.change
        out = {"verdict": v, "words": mon.WORDS[v], "converged": v in ("converged", "floor"), "iterations": n, "time_reached_s": None, "orders": m.fallen, "change": change if math.isfinite(change) else None,
               "balance": m.balance if math.isfinite(m.balance) else None}
    keep = a if len(a) <= HISTORY_ROWS else a[np.unique(np.round(np.linspace(0, len(a) - 1, HISTORY_ROWS)).astype(int))]
    s = c.meta["scale"]
    unit = 2 * math.pi * s["pressure_Pa"] * s["length_m"] ** 2
    flow = 2 * math.pi * s["density_kg_m3"] * s["velocity_m_s"] * s["length_m"] ** 2
    pa = math.pi * c.meta["exit_radius"] ** 2 * c.meta["ambient_p"] * s["pressure_Pa"] * s["length_m"] ** 2
    if body is not None:                                                                         # the skin's force as a drag coefficient on the reference area, steps between parts included
        k = B.drag_scale(c, body.shape.ref_area_m2)
        cd = (keep[:, 2] - k["less"]) * k["per"]
        out.update(stopped=stopped, max_iterations=i.max_iterations, orders_wanted=i.orders, history={"iteration": keep[:, 0].astype(int).tolist(), "residual": post._short(keep[:, 1]), "cd": post._short(cd)})
        return out
    out.update(stopped=stopped, max_iterations=i.max_iterations, orders_wanted=i.orders,
               history={"iteration": keep[:, 0].astype(int).tolist(), "residual": post._short(keep[:, 1]), "thrust_N": post._short(keep[:, 2] * unit - pa), "mach": post._short(keep[:, 3]), "mass_in_kg_s": post._short(keep[:, 4] * flow),
                        "mass_out_kg_s": post._short(keep[:, 5] * flow), **({"time_s": post._short(keep[:, 6] * s["time_s"])} if c.unsteady else {})})
    return out


def _warnings(i: CfdInputs, v: dict[str, Any], steady: bool) -> list[str]:
    out = []
    conv = v["convergence"]
    if steady and not conv["converged"]:
        out.append(("The run was stopped" if conv["stopped"] else f"The run ended after {conv['iterations']:,} iterations") + f" with the residual {conv['orders']:.1f} orders down: not converged. The picture and the numbers may still change.")
    if conv["verdict"] == "not_ended":
        out.append(f"The sudden start was stopped after {conv['time_reached_s'] * 1000:.3g} ms of {v['case']['t_end_s'] * 1000:.3g} ms.")
    low = [r for r in v["screening"] if r["separates"]]
    if low:
        r = low[0]
        out.append(f"Flow separation likely: at {'the exit' if r['where'] == 'exit' else 'a Mach number of %.2f on the wall' % r['mach']} the pressure is {r['pressure_over_ambient']:.2f} of ambient, below "
                   f"{' and '.join(c['title'] for c in r['criteria'] if c['separates'])}'s limit. This picture shows the nozzle flowing full, which it would not.")
    if v["case"]["model"] == "laminar":
        b = v["boundary_layer"]
        out.append(f"The Reynolds number in the throat is {b['throat_reynolds']:.2g}: a real motor's boundary layer is turbulent, and thicker than this laminar one.")
        if b["cells"] < 8:
            out.append(f"Only {b['cells']} cells lie across the boundary layer: friction and heat at the wall are not resolved. Take a finer mesh.")
    if v["case"]["model"] == "turbulent" and v["boundary_layer"]["cells"] < 5:
        out.append(f"Only {v['boundary_layer']['cells']} cells lie across the boundary layer: friction at the wall is rough. Take a finer mesh.")
    if v["gas"]["molar_mass_from"] == "assumed":
        out.append(f"The gas's molar mass is assumed ({v['gas']['molar_mass_kg_mol'] * 1000:g} g/mol). It changes temperatures, not pressures, Mach numbers or thrust.")
    if i.mesh == "draft" or v["mesh"]["cells"] < 10_000:
        out.append("A mesh this small is for a first look: shocks are smeared over a larger part of the plume.")
    return out


def _records(i: CfdInputs, v: dict[str, Any]) -> list[cr.CredibilityRecord]:
    known = cr.load_methods()
    src = {"geometry": f"nozzle result: {v['case']['contour']} contour", "gas": f"nozzle result: gamma, c*; chamber pressure: {v['gas']['p0_from']}; molar mass: {v['gas']['molar_mass_from']}", "ambient": v["case"]["ambient_from"]}
    out = []
    for mid in ("cfd.euler", *([f"cfd.{i.model}"] if i.model != "euler" else []), *(["cfd.plume"] if i.domain == "nozzle_plume" else []), "nozzle.screening"):
        m = known.get(mid) or cr.MethodRecord(method_id=mid, title=mid, module=MODULE_ID, kind="estimate", reference="ADR-031")
        out.append(cr.evaluate(m, {}, src))
    return out


def without_field(values: dict) -> dict:
    """The result as the run history and the documents for other solvers keep it (ADR-031 decision 18)."""
    return {k: x for k, x in values.items() if k not in ("field", "eddy")}


def engines() -> dict[str, str]:
    from importlib.metadata import version
    return {"numpy": str(version("numpy"))}


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, CfdInputs, engines, task="T28", history=without_field, manual=True)
