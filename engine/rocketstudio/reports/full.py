"""The combined design review of every module (RPT-01; T25, ADR-025 decision 12), and the sections it shares with the document packs.

A topic is one section made from one module's result: `topic(ctx, doc, id)` adds it to a document, or a line that says what to do when there is
nothing to show. The combined report has a section for every solved module, before them a contents list and the summary, after them the inputs
with where each came from, what the methods leave out, the warnings and the provenance. As in every report (reports.kinds) nothing is computed
here: each number is a stored result, printed by the app's own formatter.
"""

from __future__ import annotations

import copy
import math
import re
from typing import Any, Callable

from ..help.words import plain
from . import pictures, plots
from .doc import Document, Num, Section
from .kinds import (DEG, SECTIONS, Ctx, T, _check_rows, _details, _flight_kpis, _provenance, _stale_section, build_flight, build_review, build_solid, count,
                    deg, quoted_status, utc_text)

HEAVY = ("field", "series", "runs", "histograms", "burnback", "flown_inputs", "catalogue", "categories", "presets", "instants", "trajectory")
INPUT_ROWS = 90                 # per module; the rest stays in the project file, and the report says so
SKIP_INPUTS = {"id", "color", "opacity", "appearance", "comment", "hidden", "locked", "points", "key", "sha256", "thrust_curve", "channels", "outline", "polygons"}


def values(ctx: Ctx, mid: str) -> dict:
    """A solved module's values without its long lists ({} when it is not solved)."""
    def pick(v, rs, *_):
        return copy.deepcopy({k: x for k, x in v.items() if k not in HEAVY}) if isinstance(v, dict) and rs == "solved" else {}
    return ctx.get("values:" + mid, lambda: ctx.sc.session.peek(mid, pick)) or {}


def solved(ctx: Ctx) -> list[str]:
    """The modules with a result, in pipeline order (a stale result is a result, and the report says that it is stale)."""
    return [m for m in ((ctx.status() or {}).get("modules") or {}) if values(ctx, m)]


def title_of(ctx: Ctx, mid: str) -> str:
    return TITLES.get(mid) or (((ctx.status() or {}).get("modules") or {}).get(mid) or {}).get("title") or mid


# ================================================================================ building blocks

def _absorb(ctx: Ctx, sec: Section, doc: Document, builder: Callable, kind: str, sel: set[str], heads: bool = True) -> None:
    """The sections another report's builder makes, as groups of one section."""
    sub = Document(kind=kind, title="", subtitle="", fmt=doc.fmt, status={})
    n0 = len(doc.fmt.nums)
    builder(ctx, sub, sel, {})
    unprinted = {id(r) for s in sub.sections if s.id == "details" for b in s.blocks for r in _nums_of(b.data)}
    doc.fmt.nums[n0:] = [n for n in doc.fmt.nums[n0:] if id(n) not in unprinted]
    titles = dict(SECTIONS[kind])
    for s in sub.sections:
        if s.id == "details":
            continue
        if heads and len(sel) > 1:
            sec.para(titles.get(s.id, s.title), style="group")
        sec.blocks += s.blocks


def _nums_of(x: Any) -> list[Num]:
    if isinstance(x, Num):
        return [x]
    if isinstance(x, dict):
        return [n for v in x.values() for n in _nums_of(v)]
    if isinstance(x, (list, tuple)):
        return [n for v in x for n in _nums_of(v)]
    return []


def _get(v: Any, path: str) -> Any:
    for k in path.split("."):
        v = v.get(k) if isinstance(v, dict) else None
    return v


def _kv(ctx: Ctx, sec: Section, v: dict, rows: list[tuple], key: str, cols: int = 2) -> None:
    """rows: (label, path, kind or None for a plain number or "text"); a missing value leaves its row out."""
    fmt, out = ctx.fmt, []
    for lab, path, kind in rows:
        opts = None
        if kind == "kpa":                          # max-Q reads in kPa in SI, as on the Flight page
            kind, opts = "pressure", ctx.kpa()
        x = _get(v, path)
        if x is None or x == "" or isinstance(x, (dict, list)):
            continue
        k = f"{key}.{path}"
        out.append((lab, T(fmt, x, k) if kind == "text" else fmt.n(x, k, 4) if kind is None else fmt.q(x, kind, k, opts)))
    if out:
        sec.kv(out, cols=cols)


def _badge(ctx: Ctx, sec: Section, v: dict, key: str) -> None:
    src = v.get("thermo_source") or v.get("source")
    sec.para("Credibility: ", str(v.get("badge") or "—"), *([" · Source: ", T(ctx.fmt, src, f"{key}.source")] if src else []), ".")


def _curve(ctx: Ctx, sec: Section, key: str, title: str, x: tuple, y: tuple, series: list[dict]) -> None:
    if any(len(s.get("x") or []) > 1 and any(v is not None for v in s.get("y") or []) for s in series):
        sec.plot(plots.build(ctx.fmt, key, title, {"kind": x[0], "label": x[1]}, {"kind": y[0], "label": y[1]}, series))


# ================================================================================ topics

def t_summary(ctx: Ctx, doc: Document, sec: Section) -> None:
    fmt = doc.fmt
    f = (ctx.flight() or {}).get("result") or {}
    if f:
        _flight_kpis(ctx, sec, f.get("summary") or {}, "full.flight", screen=False)
    own = values(ctx, "solid").get("nominal") or values(ctx, "hybrid").get("nominal") or {}
    if own:
        sec.kpis([("Total impulse", fmt.q(own.get("total_impulse_Ns"), "impulse", "full.motor.it")), ("Vacuum Isp", fmt.q(own.get("isp_vac_s"), "isp", "full.motor.isp")),
                  ("Peak chamber pressure", fmt.q(own.get("pc_max_Pa"), "pressure", "full.motor.pc")), ("Burn time", fmt.q(own.get("burn_time_s"), "time", "full.motor.tb"))])
    rows = []
    for m, info in ((ctx.status() or {}).get("modules") or {}).items():
        v = values(ctx, m)
        n = len(_warn_list(v))
        rows.append([title_of(ctx, m), {"solved": "Solved", "stale": "Stale", "failed": "Failed", "unsolved": "Not solved"}.get(info.get("status"), str(info.get("status"))),
                     str(v.get("badge") or "—"), count(fmt, n, f"full.mod.{m}.warn") if n else "none"])
    sec.table(["Module", "State", "Credibility", "Warnings"], rows, [0.42, 0.18, 0.24, 0.16])


def t_thermo(ctx: Ctx, doc: Document, sec: Section) -> None:
    v = values(ctx, "thermo")
    _badge(ctx, sec, v, "thermo")
    _kv(ctx, sec, v, [("Chamber temperature", "Tc_K", "temperature"), ("Molar mass (kg/mol)", "M_kg_mol", None), ("Ratio of specific heats", "gamma", None),
                      ("Characteristic velocity", "cstar_m_s", "cstar"), ("Vacuum Isp", "Isp_vac_s", "isp"), ("Isp at ambient pressure", "Isp_amb_s", "isp"),
                      ("Expansion ratio", "eps", None), ("Exit pressure", "pe_Pa", "pressure"), ("Exit Mach number", "Me", "mach"), ("Vacuum thrust coefficient", "Cf_vac", None)], "thermo")


def t_solid(ctx: Ctx, doc: Document, sec: Section) -> None:
    pic = pictures.solid(ctx.inputs("solid"))
    if pic:
        sec.picture(pictures.spec(pic))
        if pic["note"]:
            sec.para(pic["note"], style="muted")
    _absorb(ctx, sec, doc, build_solid, "solid_motor", {"summary", "inputs", "performance", "curves", "events"})


def t_hybrid(ctx: Ctx, doc: Document, sec: Section) -> None:
    fmt, v = doc.fmt, values(ctx, "hybrid")
    pic = pictures.hybrid(ctx.inputs("hybrid"))
    if pic:
        sec.picture(pictures.spec(pic))
        if pic["note"]:
            sec.para(pic["note"], style="muted")
    _badge(ctx, sec, {"badge": _get(v, "regression.badge"), "source": v.get("source")}, "hybrid")
    _kv(ctx, sec, v, [("Total impulse", "nominal.total_impulse_Ns", "impulse"), ("Class", "nominal.class.designation", "text"), ("Vacuum Isp", "nominal.isp_vac_s", "isp"),
                      ("Average thrust", "nominal.average_thrust_N", "thrust"), ("Peak thrust", "nominal.peak_thrust_N", "thrust"), ("Burn time", "nominal.burn_time_s", "time"),
                      ("Peak chamber pressure", "nominal.pc_max_Pa", "pressure"), ("Average chamber pressure", "nominal.pc_average_Pa", "pressure"),
                      ("Average O/F", "nominal.of_average", "of"), ("O/F at the start", "of_shift.start", "of"), ("O/F at the end", "of_shift.end", "of"),
                      ("Oxidizer used", "nominal.oxidizer_used_kg", "mass"), ("Fuel used", "nominal.fuel_used_kg", "mass"),
                      ("Port at the start", "nominal.port_diameter_initial_m", "length"), ("Port at the end", "nominal.port_diameter_final_m", "length")], "hybrid")
    c = _get(v, "nominal.curves") or {}
    t = c.get("t_s") or []
    _curve(ctx, sec, "hybrid.thrust", "Thrust against time", ("time", "Time"), ("thrust", "Thrust"), [{"name": "Thrust", "x": t, "y": c.get("thrust_amb_N") or []}])
    _curve(ctx, sec, "hybrid.pc", "Chamber pressure against time", ("time", "Time"), ("pressure", "Chamber pressure"), [{"name": "Chamber", "x": t, "y": c.get("pc_Pa") or []}])
    flags = _get(v, "hazards.flags") or []
    if flags:
        sec.table(["Hazard flag", "State"], [[T(fmt, x.get("condition") or x.get("id"), f"hybrid.haz{i}.t"),
                                              ["Raised" + (": " if x.get("detail") else ""), T(fmt, x.get("detail") or "", f"hybrid.haz{i}.m")] if x.get("raised") else "Not raised"]
                                             for i, x in enumerate(flags)], [0.6, 0.4])
        sec.para(T(fmt, _get(v, "hazards.label"), "hybrid.haz.label"), style="muted")


def t_liquid(ctx: Ctx, doc: Document, sec: Section) -> None:
    """T26: the liquid engine. Everything here is a screening or a rough estimate and says so."""
    fmt, v = doc.fmt, values(ctx, "liquid")
    pic = pictures.liquid(v)
    if pic:
        sec.picture(pictures.spec(pic))
        if pic["note"]:
            sec.para(pic["note"], style="muted")
    _badge(ctx, sec, {"badge": "ESTIMATE", "source": v.get("source")}, "liq")
    _kv(ctx, sec, v, [("Vacuum thrust", "engine.thrust_vac_N", "thrust"), ("Vacuum Isp", "engine.isp_vac_s", "isp"), ("Thrust at the ambient pressure", "engine.thrust_N", "thrust"), ("Isp at the ambient pressure", "engine.isp_s", "isp"),
                      ("Chamber pressure", "operating.pc_Pa", "pressure"), ("Mixture ratio (chamber)", "operating.of", "of"), ("Expansion ratio", "operating.eps", None), ("Characteristic velocity", "performance.cstar_m_s", "cstar"),
                      ("c* efficiency", "performance.cstar_efficiency", None), ("Nozzle efficiency", "performance.nozzle_efficiency", None), ("Oxidizer flow", "engine.mdot_oxidizer_kg_s", "mass_flow"), ("Fuel flow", "engine.mdot_fuel_kg_s", "mass_flow"),
                      ("Throat diameter", "chamber.throat_diameter_m", "length"), ("Chamber diameter", "chamber.chamber_diameter_m", "length"), ("Exit diameter", "chamber.exit_diameter_m", "length"), ("L*", "chamber.lstar_m", "altitude"),
                      ("Contraction ratio", "chamber.contraction_ratio", None), ("Total length", "chamber.total_length_m", "length")], "liq")
    inj = v.get("injector") or {}
    if inj:
        sec.para("Injector: ", T(fmt, inj.get("title"), "liq.inj.t"), ", ", count(fmt, inj.get("elements"), "liq.inj.n"), " elements; oxidizer to fuel momentum ratio ", fmt.n(inj.get("momentum_ratio_ox_fuel"), "liq.inj.mr", 3), ".")
        rows = []
        for i, s in enumerate(inj.get("streams") or []):
            k = f"liq.inj.{i}"
            rows.append([T(fmt, str(s.get("stream")).capitalize(), f"{k}.s"), fmt.q(s.get("mdot_kg_s"), "mass_flow", f"{k}.m"), count(fmt, s.get("orifices"), f"{k}.o") if s.get("orifices") else "Annular", fmt.q(s.get("diameter_m") or s.get("gap_m"), "length", f"{k}.d"),
                         fmt.q(s.get("dp_Pa"), "pressure", f"{k}.dp"), fmt.q(s.get("velocity_m_s"), "speed", f"{k}.v")])
        sec.table(["Side", "Flow", "Holes", "Diameter or gap", "Pressure drop", "Speed"], rows, [0.16, 0.16, 0.14, 0.2, 0.18, 0.16])
    fd = v.get("feed") or {}
    rows = [[T(fmt, name.capitalize(), f"liq.f.{name}{i}.n"), T(fmt, x.get("title"), f"liq.f.{name}{i}.t"), fmt.q(x.get("dp_Pa"), "pressure", f"liq.f.{name}{i}.p")] for name in ("oxidizer", "fuel") for i, x in enumerate((fd.get(name) or {}).get("items") or [])]
    if rows:
        sec.table(["Side", "Pressure budget, from the chamber back", "Pressure"], rows, [0.2, 0.55, 0.25])
    c = v.get("coupled") or {}
    if c.get("converged"):
        sec.para("With these supply pressures the engine settles at a chamber pressure of ", fmt.q(c.get("pc_Pa"), "pressure", "liq.c.pc"), " and a mixture ratio of ", fmt.n(c.get("of"), "liq.c.of", 3), ".")
    elif c.get("message"):
        sec.para(T(fmt, c["message"], "liq.c.msg"))
    cool = v.get("cooling") or {}
    fx = (cool.get("flux") or {}).get("curves") or {}
    _curve(ctx, sec, "liq.flux", "Heat flux along the wall (screening)", ("length", "From the throat"), ("heat_flux", "Heat flux"), [{"name": "Bartz", "x": fx.get("x_m") or [], "y": fx.get("q_W_m2") or []}])
    if fx:
        sec.para("For a wall held at ", fmt.q(cool["flux"].get("wall_K"), "temperature", "liq.flux.w"), "." + (" Below zero the wall is warmer than the film on it." if min(fx["q_W_m2"]) < 0 else ""), style="muted")
    j = cool.get("jacket") or {}
    if j:
        _kv(ctx, sec, j, [("Hottest wall", "wall_max_K", "temperature"), ("Wall material good to", "service_K", "temperature"), ("Coolant warms by", "coolant_rise_K", "temperature_delta"), ("Pressure drop of the jacket", "pressure_drop_Pa", "pressure")], "liq.j")
        sec.para(count(fmt, (j.get("geometry") or {}).get("channels"), "liq.j.n"), " channels.")
        jc = j.get("curves") or {}
        _curve(ctx, sec, "liq.wall", "Cooling jacket: temperatures along the wall (screening)", ("length", "From the throat"), ("temperature", "Temperature"),
               [{"name": n, "x": jc.get("x_m") or [], "y": jc.get(k) or []} for n, k in (("Wall, gas side", "wall_hot_K"), ("Wall, coolant side", "wall_cold_K"), ("Coolant", "coolant_K"))])
    if cool.get("film"):
        _kv(ctx, sec, cool["film"], [("Film, share of the whole flow", "fraction", None), ("Film effectiveness at the throat", "throat_effectiveness", None), ("Vacuum Isp without the film", "isp_vac_without_s", "isp")], "liq.film")
    cy = v.get("cycle") or {}
    if cy:
        sec.para("Pump cycle: ", T(fmt, cy.get("title"), "liq.cy.t"), " (", T(fmt, cy.get("label"), "liq.cy.l"), ").")
        sec.table(["Pump", "Flow", "Head", "Power"], [[T(fmt, x.get("name"), f"liq.cy.{i}.n"), fmt.q(x.get("mdot_kg_s"), "mass_flow", f"liq.cy.{i}.m"), fmt.q(x.get("head_m"), "altitude", f"liq.cy.{i}.h"), fmt.q(x.get("power_W"), "power", f"liq.cy.{i}.p")] for i, x in enumerate(cy.get("pumps") or [])], [0.4, 0.2, 0.2, 0.2])
        rows = [[T(fmt, x.get("name"), f"liq.tu.{i}.n"), fmt.q(x.get("inlet_K"), "temperature", f"liq.tu.{i}.T"), fmt.q(x.get("inlet_Pa"), "pressure", f"liq.tu.{i}.p"), fmt.n(x.get("pressure_ratio"), f"liq.tu.{i}.r", 3), fmt.q(x.get("mdot_kg_s"), "mass_flow", f"liq.tu.{i}.m")] for i, x in enumerate(cy.get("turbines") or [])]
        if rows:
            sec.table(["Turbine", "Inlet temperature", "Inlet pressure", "Pressure ratio", "Flow"], rows, [0.24, 0.2, 0.2, 0.18, 0.18])
        _kv(ctx, sec, cy, [("Isp given up for the turbine", "isp_loss_s", "isp"), ("Battery", "battery_mass_kg", "mass")], "liq.cy")
    tk = v.get("tanks") or {}
    if tk:
        sec.table(["Tank", "Propellant", "Volume", "Pressure", "Wall", "Tank mass"], [[T(fmt, s.capitalize(), f"liq.tk.{s}.n"), fmt.q(tk[s].get("loaded_kg"), "mass", f"liq.tk.{s}.m"), fmt.q(tk[s].get("volume_m3"), "volume", f"liq.tk.{s}.v"), fmt.q(tk[s].get("pressure_Pa"), "pressure", f"liq.tk.{s}.p"),
                                                                                      fmt.q(tk[s].get("wall_m"), "length", f"liq.tk.{s}.w"), fmt.q(tk[s].get("mass_kg"), "mass", f"liq.tk.{s}.k")] for s in ("oxidizer", "fuel") if tk.get(s)], [0.16, 0.18, 0.18, 0.16, 0.14, 0.18])
    st = v.get("stability") or {}
    if st:
        m = st.get("modes_Hz") or {}
        sec.para("Acoustic modes of the chamber (", T(fmt, st.get("label"), "liq.st.l"), "): ", *(x for i, k in enumerate(("1L", "1T", "1R")) for x in ((", " if i else ""), f"{k} ", fmt.q(m.get(k), "frequency", f"liq.st.{k}"))), ".")
    dm = v.get("dry_mass") or {}
    if dm:
        sec.table([f"Dry mass ({dm.get('label')})", "Mass"], [*([T(fmt, x.get("title"), f"liq.dm.{i}.t"), fmt.q(x.get("mass_kg"), "mass", f"liq.dm.{i}.m")] for i, x in enumerate(dm.get("parts") or [])), ["Engine", fmt.q(dm.get("total_kg"), "mass", "liq.dm.total")]], [0.7, 0.3])
    sec.para("Left out: " + "; ".join(map(plain, v.get("effects_left_out") or [])) + ".", style="muted")


def t_nozzle(ctx: Ctx, doc: Document, sec: Section) -> None:
    v = values(ctx, "nozzle")
    _badge(ctx, sec, v, "nozzle")
    _kv(ctx, sec, v, [("Shape", "geometry.type", "text"), ("Throat diameter", "geometry.throat_diameter_m", "length"), ("Exit diameter", "geometry.exit_diameter_m", "length"),
                      ("Expansion ratio", "geometry.area_ratio", None), ("Divergent length", "geometry.length_m", "length"), ("Total length", "geometry.total_length_m", "length"),
                      ("Exit Mach number", "operating.exit_mach", "mach"), ("Exit pressure", "operating.pe_Pa", "pressure"), ("Vacuum thrust", "operating.thrust_vac_N", "thrust"),
                      ("Vacuum thrust coefficient", "operating.cf_vac", None), ("Basis", "operating.basis", "text")], "nozzle")
    c = v.get("contour") or {}
    _curve(ctx, sec, "nozzle.contour", "Contour: radius along the axis", ("length", "Along the axis"), ("length", "Radius"), [{"name": "Wall", "x": c.get("x_m") or [], "y": c.get("r_m") or []}])
    a = v.get("altitude") or {}
    _curve(ctx, sec, "nozzle.alt", "Thrust against altitude", ("altitude", "Altitude"), ("thrust", "Thrust"), [{"name": "Thrust", "x": a.get("altitude_m") or [], "y": a.get("thrust_N") or []}])


def t_cfd(ctx: Ctx, doc: Document, sec: Section) -> None:
    """T28: the flow field's numbers. The picture is saved on the Flowfield Studio page: a report draws from stored results only, and has no graphics card."""
    fmt, v = doc.fmt, values(ctx, "cfd")
    c, m, k = v.get("convergence") or {}, v.get("mesh") or {}, v.get("case") or {}
    _badge(ctx, sec, {"badge": v.get("badge"), "source": (v.get("solver") or {}).get("name")}, "cfd")
    sec.para(T(fmt, v.get("label"), "cfd.label"), style="muted")
    sec.para(T(fmt, k.get("name"), "cfd.case"), ", ", T(fmt, str(k.get("model_name") or "").lower(), "cfd.model"), ": ", count(fmt, m.get("cells"), "cfd.cells"), " cells, ", count(fmt, c.get("iterations"), "cfd.its"), " iterations, ", T(fmt, c.get("words"), "cfd.words"), ".")
    if k.get("source") == "solid":
        _port_flow(ctx, fmt, sec, v)
        return
    if k.get("source") == "design":
        _body_flow(ctx, fmt, sec, v)
        return
    _kv(ctx, sec, v, [("Thrust", "exit.thrust_N", "thrust"), ("Vacuum thrust", "exit.thrust_vac_N", "thrust"), ("Specific impulse", "exit.isp_s", "isp"), ("Mass flow", "exit.mdot_kg_s", "mass_flow"), ("Exit Mach number", "exit.mach", "mach"), ("Exit pressure", "exit.pressure_Pa", "pressure"),
                      ("Chamber pressure", "gas.p0_Pa", "pressure"), ("Ambient pressure", "case.ambient_p_Pa", "pressure"), ("Thrust, one-dimensional", "one_dimensional.thrust_N", "thrust"), ("Exit Mach number, one-dimensional", "one_dimensional.mach", "mach")], "cfd")
    rows = [[T(fmt, r.get("part"), f"cfd.f{i}.n"), fmt.q(r.get("axial_N"), "thrust", f"cfd.f{i}.x")] for i, r in enumerate((v.get("forces") or {}).get("rows") or [])]
    if rows:
        sec.table(["Axial force on", "Force"], rows, [0.7, 0.3])
    rows = [[T(fmt, r.get("label"), f"cfd.s{i}.l"), fmt.q(r.get("mach"), "mach", f"cfd.s{i}.m"), fmt.q(r.get("pressure_Pa"), "pressure", f"cfd.s{i}.p"), "Likely" if r.get("separates") else "No"] for i, r in enumerate(v.get("screening") or [])]
    if rows:
        sec.table(["Separation screening", "Mach number", "Wall pressure", "Separation"], rows, [0.46, 0.18, 0.2, 0.16])
    ln = v.get("lines") or {}
    names = (("wall", "Wall"), ("axis", "Axis"))
    _curve(ctx, sec, "cfd.mach", "Mach number along the nozzle and the plume", ("length", "Along the axis"), ("mach", "Mach number"), [{"name": n, "x": (ln.get(q) or {}).get("x_m") or [], "y": (ln.get(q) or {}).get("mach") or [], "style": "solid" if q == "axis" else "dashed"} for q, n in names if ln.get(q)])


def _port_flow(ctx: Ctx, fmt: Any, sec: Section, v: dict) -> None:
    """T29 (CFD-03, SOL-09): the gas in the motor's port at one instant of the burn."""
    p = v.get("port") or {}
    _kv(ctx, sec, v, [("Time after ignition", "port.t_s", "time"), ("Pressure at the head end", "port.head_pressure_Pa", "pressure"), ("Total pressure ahead of the nozzle", "port.nozzle_total_pressure_Pa", "pressure"),
                      ("Chamber pressure of the motor", "port.motor_pressure_Pa", "pressure"), ("Mass flow", "port.mdot_kg_s", "mass_flow"), ("Mass flow of the motor", "port.motor_mdot_kg_s", "mass_flow")], "cfd")
    rows = [[count(fmt, r.get("segment"), f"cfd.c{i}.n"), fmt.q(r.get("mach"), "mach", f"cfd.c{i}.m"), fmt.q(r.get("mach_1d"), "mach", f"cfd.c{i}.o"), fmt.q(r.get("pressure_Pa"), "pressure", f"cfd.c{i}.p")] for i, r in enumerate(p.get("core") or [])]
    if rows:
        sec.table(["Aft end of segment", "Mach number", "One-dimensional", "Pressure"], rows, [0.3, 0.22, 0.24, 0.24])
    for i, t in enumerate(p.get("notes") or []):
        sec.para(T(fmt, t, f"cfd.note{i}"), style="muted")
    ln, names = v.get("lines") or {}, (("wall", "Wall"), ("axis", "Axis"))
    _curve(ctx, sec, "cfd.pressure", "Pressure along the port and the nozzle", ("length", "Along the axis"), ("pressure", "Pressure"), [{"name": n, "x": (ln.get(q) or {}).get("x_m") or [], "y": (ln.get(q) or {}).get("p_Pa") or [], "style": "solid" if q == "axis" else "dashed"} for q, n in names if ln.get(q)])


def _body_flow(ctx: Ctx, fmt: Any, sec: Section, v: dict) -> None:
    """T29 (CFD-04, AER-04): the pressure drag of the rocket's body at every Mach number of the run."""
    b = v.get("body") or {}
    _kv(ctx, sec, v, [("Length of the body", "body.length_m", "length"), ("Largest diameter", "body.diameter_m", "length"), ("Altitude of the air", "body.altitude_m", "altitude")], "cfd")
    rows = [[fmt.q(r.get("mach"), "mach", f"cfd.w{i}.m"), fmt.n(r.get("cd"), f"cfd.w{i}.c", 4), fmt.n(r.get("build_up_body_pressure"), f"cfd.w{i}.b", 4), fmt.n(r.get("total"), f"cfd.w{i}.t", 4), T(fmt, str(r.get("words") or ""), f"cfd.w{i}.s")] for i, r in enumerate(v.get("sweep") or [])]
    if rows:
        sec.para("Pressure drag of the bodies on the rocket's axis, at zero angle of attack. The whole rocket is the drag build-up with this part in it; friction, base, fins and add-ons stay the build-up's.")
        sec.table(["Mach number", "Body, this flow", "Body, build-up", "Whole rocket", "State"], rows, [0.16, 0.18, 0.18, 0.18, 0.3])
    if b.get("left_out"):
        sec.para("Not in this flow: ", T(fmt, ", ".join(b["left_out"]), "cfd.left"), ".", style="muted")
    rows_ = v.get("sweep") or []
    if len(rows_) > 1:
        _curve(ctx, sec, "cfd.drag", "Drag coefficient of the rocket against Mach number", ("mach", "Mach number"), ("ratio", "Drag coefficient"), [{"name": "With the body's pressure drag from the flow", "x": [r.get("mach") for r in rows_], "y": [r.get("total") for r in rows_], "style": "solid"},
                                                                                                                                       {"name": "Drag build-up", "x": [r.get("mach") for r in rows_], "y": [r.get("build_up_total") for r in rows_], "style": "dashed"}])


KPI_KINDS = (("_Ns", "impulse"), ("_Pa", "pressure"), ("_kg", "mass"), ("_N", "thrust"), ("_m_s", "speed"), ("_s", "time"))
TEST_LABELS = {"isp_s": ("Isp", "isp"), "cstar_m_s": ("Characteristic velocity", "cstar"), "total_impulse_Ns": ("Total impulse", "impulse"), "burn_time_s": ("Burn time", "time"),
               "average_thrust_N": ("Average thrust", "thrust"), "peak_thrust_N": ("Peak thrust", "thrust"), "pc_average_Pa": ("Average chamber pressure", "pressure"),
               "pc_max_Pa": ("Peak chamber pressure", "pressure")}


def t_test_data(ctx: Ctx, doc: Document, sec: Section) -> None:
    fmt, v = doc.fmt, values(ctx, "test_data")
    for rid, r in (v.get("records") or {}).items():
        sec.para(T(fmt, r.get("name") or rid, f"td.{rid}.name"), style="group")
        sec.para("Cold flow" if r.get("kind") == "cold_flow" else "Hot fire", ", ", count(fmt, r.get("rows"), f"td.{rid}.rows"), " rows",
                 *([", class ", T(fmt, r["class_letter"], f"td.{rid}.class")] if r.get("class_letter") else []), ".")
        rows = []
        for k, x in (r.get("kpis") or {}).items():
            x = x.get("value") if isinstance(x, dict) else x
            if isinstance(x, str) and x:
                rows.append((k.capitalize(), T(fmt, x, f"td.{rid}.{k}")))
            elif isinstance(x, (int, float)) and not isinstance(x, bool):
                lab, kind = TEST_LABELS.get(k) or (k.rsplit("_", 1)[0].replace("_", " ").capitalize(), next((q for s, q in KPI_KINDS if k.endswith(s)), None))
                rows.append((lab, fmt.q(x, kind, f"td.{rid}.{k}") if kind else fmt.n(x, f"td.{rid}.{k}", 4)))
        if rows:
            sec.kv(rows, cols=2)
        ser = r.get("series") or {}
        for name, lab, kind in (("thrust", "Thrust", "thrust"), ("pc", "Chamber pressure", "pressure")):
            _curve(ctx, sec, f"td.{rid}.{name}.plot", f"Measured {lab.lower()}", ("time", "Time"), (kind, lab),
                   [{"name": n, "x": (ser.get(q) or {}).get("t_s") or [], "y": (ser.get(q) or {}).get(name) or [], "style": st} for q, n, st in
                    (("raw", "As recorded", "dashed"), ("processed", "Processed", "solid")) if (ser.get(q) or {}).get(name)])
    if not v.get("records"):
        sec.para("No record is imported on the Test Data page.")


def t_motor_library(ctx: Ctx, doc: Document, sec: Section) -> None:
    fmt, v = doc.fmt, values(ctx, "motor_library")
    for i, c in enumerate(v.get("configurations") or []):
        k = f"ml.{i}"
        sec.para(T(fmt, c.get("name"), f"{k}.name"), " (flown)" if c.get("id") == v.get("active") else "", style="group")
        rows, curves = [], []
        for j, (s, m) in enumerate((s, m) for s in c.get("stages") or [] for m in s.get("mounts") or []):
            q = f"{k}.m{j}"
            rows.append([T(fmt, s.get("name"), f"{q}.stage"), [count(fmt, m.get("count") or 1, f"{q}.n"), " × ", T(fmt, m.get("designation") or "—", f"{q}.des")],
                         T(fmt, m.get("manufacturer") or "—", f"{q}.maker"), T(fmt, m.get("class") or "—", f"{q}.class"), fmt.q(m.get("total_impulse_Ns"), "impulse", f"{q}.it"),
                         fmt.q(m.get("burn_time_s"), "time", f"{q}.tb"), T(fmt, m.get("ejection_delay") or "—", f"{q}.delay")])
            pts = m.get("thrust_curve") or []
            curves.append({"name": str(m.get("designation") or "Motor"), "x": [p[0] for p in pts], "y": [p[1] for p in pts]})
        if rows:
            sec.table(["Stage", "Motor", "Maker", "Class", "Total impulse", "Burn time", "Delay"], rows, [0.15, 0.2, 0.19, 0.08, 0.15, 0.12, 0.11])
        if c.get("id") == v.get("active"):
            _curve(ctx, sec, f"{k}.plot", "Thrust of one motor against time", ("time", "Time"), ("thrust", "Thrust"), curves[:6])


def side_view(ctx: Ctx, sec: Section) -> bool:
    """The rocket from the side with its CG and CP marked."""
    d = (ctx.design() or {}).get("design")
    L = ctx.live() or {}
    pic = ctx.get("side_view", lambda: pictures.rocket(d, None, {"cg": L.get("cg_x_m"), "cp": L.get("cp_x_m")})) if d else None
    if pic:
        sec.picture(pictures.spec(pic, "Side view to scale, with the motors in"))
    return bool(pic)


def parts_table(ctx: Ctx, sec: Section, key: str = "parts") -> bool:
    """DES-15: every part with its material and mass."""
    from ..api import t24
    fmt = ctx.fmt
    b = ctx.get("build", lambda: t24.build_state(ctx.sc)) or {}
    rows = (b.get("parts") or {}).get("rows") or []
    if not rows:
        return False
    sec.table(["Part", "Pieces", "Material", "Mass", "Supplier"],
              [[T(fmt, r.get("name"), f"{key}.{i}.n"), count(fmt, r.get("quantity"), f"{key}.{i}.q"), T(fmt, r.get("material") or "—", f"{key}.{i}.m"), fmt.q(r.get("mass_kg"), "mass", f"{key}.{i}.kg"),
                T(fmt, " ".join(x for x in (r.get("supplier"), r.get("part_no")) if x) or "—", f"{key}.{i}.s")] for i, r in enumerate(rows)], [0.26, 0.09, 0.32, 0.13, 0.2])
    return True


def t_design(ctx: Ctx, doc: Document, sec: Section) -> None:
    side_view(ctx, sec)
    _absorb(ctx, sec, doc, build_review, "design_review", {"vehicle"})
    sec.para("Parts", style="group")
    parts_table(ctx, sec)


def t_aero(ctx: Ctx, doc: Document, sec: Section) -> None:
    _absorb(ctx, sec, doc, build_review, "design_review", {"stability"})
    d = (ctx.aero() or {}).get("drag") or {}
    _curve(ctx, sec, "aero.cd", "Drag coefficient against Mach number", ("mach", "Mach number"), ("ratio", "Drag coefficient"),
           [{"name": lab, "x": (d.get(k) or {}).get("mach") or [], "y": (d.get(k) or {}).get("cd") or []} for k, lab in (("power_off", "Coasting"), ("power_on", "Motor burning"))])


def t_environment(ctx: Ctx, doc: Document, sec: Section) -> None:
    fs = ctx.flight() or {}
    if fs.get("result"):
        _absorb(ctx, sec, doc, build_flight, "flight", {"environment"})
        return
    fmt, v = doc.fmt, values(ctx, "environment")
    _kv(ctx, sec, v, [("Elevation", "site.elevation_m", "altitude"), ("Rail length", "rail.length_m", "length"), ("Atmosphere", "atmosphere.model", "text")], "env")
    for lab, path in (("Latitude", "site.latitude_deg"), ("Longitude", "site.longitude_deg"), ("Rail inclination", "rail.inclination_deg"), ("Rail heading", "rail.heading_deg")):
        if _get(v, path) is not None:
            sec.kv([(lab, fmt.q(deg(_get(v, path)), "angle", f"env.{path}", DEG))])


def t_recovery(ctx: Ctx, doc: Document, sec: Section) -> None:
    fmt = doc.fmt
    _absorb(ctx, sec, doc, build_review, "design_review", {"recovery"})
    v = values(ctx, "recovery")
    op = v.get("opening") or []
    if op:
        sec.table(["Opening of", "Speed", "Opening force", "Deceleration (g)", "Credibility"],
                  [[T(fmt, x.get("name"), f"rec.op{i}.n"), fmt.q(x.get("speed_m_s"), "speed", f"rec.op{i}.v"), fmt.q(x.get("force_N"), "thrust", f"rec.op{i}.F"), fmt.n(x.get("decel_g"), f"rec.op{i}.g", 3),
                    str(x.get("badge") or "—")] for i, x in enumerate(op)], [0.3, 0.16, 0.2, 0.18, 0.16])
    land = _get(v, "landing.parts") or []
    if land:
        sec.table(["Part that lands", "Mass", "Landing speed", "Kinetic energy"],
                  [[T(fmt, x.get("name") or "—", f"rec.l{i}.n"), fmt.q(x.get("mass_kg"), "mass", f"rec.l{i}.m"), fmt.q(x.get("landing_speed_m_s"), "speed", f"rec.l{i}.v"),
                    fmt.q(x.get("ke_J"), "energy", f"rec.l{i}.e")] for i, x in enumerate(land)], [0.4, 0.2, 0.2, 0.2])
    for i, j in enumerate(v.get("joints") or []):
        ch, pins = j.get("charge") or {}, j.get("pins") or {}
        co2 = ch.get("kind") == "co2"
        g = ch.get("co2_g" if co2 else "bp_g")
        runs: list = [T(fmt, j.get("name"), f"rec.j{i}.n"), ": "]
        if g is not None:
            runs += ["CO2 " if co2 else "black powder ", fmt.q(g / 1000.0, "mass", f"rec.j{i}.m", {"overrides": {"mass": "g"}})]
        if pins.get("count") is not None and pins.get("possible"):
            runs += [", ", count(fmt, pins["count"], f"rec.j{i}.p"), " shear pins (", T(fmt, pins.get("pin_label"), f"rec.j{i}.pin"), ")"]
        if len(runs) > 2:
            sec.para(*runs, "; ", T(fmt, j.get("label") or v.get("charge_label"), f"rec.j{i}.label"), ".")


def flight_curves(ctx: Ctx, sec: Section, key: str = "fl") -> None:
    ser = ctx.series(["altitude", "speed", "acceleration", "mach"]) or {}
    t, V = ser.get("t") or [], ser.get("vars") or {}
    for var, kind, title, lab in (("altitude", "apogee", "Altitude above ground against time", "Altitude AGL"), ("speed", "speed", "Speed against time", "Speed"),
                                  ("acceleration", "acceleration", "Acceleration against time", "Acceleration")):
        _curve(ctx, sec, f"{key}.{var}", title, ("time", "Time"), (kind, lab), [{"name": lab, "x": t, "y": V.get(var) or []}])


def stability_curve(ctx: Ctx, sec: Section, key: str = "fl") -> bool:
    """The stability margin from leaving the rail to the first deployment (the rocket flies on its fins only as long)."""
    ser = ctx.series(["stability_margin"]) or {}
    t, y = ser.get("t") or [], (ser.get("vars") or {}).get("stability_margin") or []
    r = (ctx.flight() or {}).get("result") or {}
    sm = r.get("summary") or {}
    t0 = sm.get("rail_exit_t_s") or 0.0
    ends = [d.get("trigger_t_s") for d in r.get("deployments") or [] if d.get("trigger_t_s") is not None] + [sm.get("apogee_t_s")]
    t1 = min((x for x in ends if isinstance(x, (int, float))), default=math.inf)
    p = [(a, b) for a, b in zip(t, y) if b is not None and t0 <= a <= t1]
    _curve(ctx, sec, f"{key}.margin", "Stability margin from the rail to the first deployment", ("time", "Time"), ("stability", "Stability margin"),
           [{"name": "Margin", "x": [a for a, _ in p], "y": [b for _, b in p]}])
    return len(p) > 1


def t_flight(ctx: Ctx, doc: Document, sec: Section) -> None:
    _absorb(ctx, sec, doc, build_flight, "flight", {"summary", "events"})
    flight_curves(ctx, sec)
    stability_curve(ctx, sec)


def t_checks(ctx: Ctx, doc: Document, sec: Section) -> None:
    cards = (ctx.flight() or {}).get("cards")
    if cards:
        _absorb(ctx, sec, doc, build_flight, "flight", {"checks"})
    else:
        rc = (ctx.recovery() or {}).get("checks") or []
        if rc:
            sec.table(["Check", "Value", "Limit", "Verdict"], _check_rows(ctx, rc, "full.check"), [0.34, 0.2, 0.3, 0.16])
        else:
            sec.para("The safety checks need a flight: run it on the Flight page.")


def dispersion(ctx: Ctx, sec: Section, key: str = "mc") -> bool:
    fmt, v = ctx.fmt, values(ctx, "mc")
    st = v.get("stats") or {}
    if not st:
        return False
    sec.para(count(fmt, v.get("runs_ok"), f"{key}.runs"), " flights with every uncertain input drawn anew (seed ", count(fmt, v.get("seed"), f"{key}.seed"), "). Nine of ten flights lie between the low and the high end.")
    rows = []
    for f, lab, kind in (("apogee_agl_m", "Apogee (AGL)", "apogee"), ("max_speed_m_s", "Max speed", "speed"), ("rail_exit_speed_m_s", "Rail-exit speed", "speed"),
                         ("min_stability_margin_cal", "Min stability margin", "stability"), ("landing_distance_m", "Landing distance", "altitude"), ("main_descent_m_s", "Descent rate (main)", "speed")):
        x = st.get(f) or {}
        if x:
            rows.append([lab, *(fmt.q(x.get(q), kind, f"{key}.{f}.{q}") for q in ("mean", "sd", "p5", "p95"))])
    sec.table(["Result", "Mean", "Standard deviation", "Low end", "High end"], rows, [0.28, 0.18, 0.18, 0.18, 0.18])
    el = _get(v, "landing.ellipses") or []
    ser = [{"name": str(e.get("label") or e.get("key")), "x": [p[0] for p in e.get("polygon") or []] + [(e.get("polygon") or [[None]])[0][0]],
            "y": [p[1] for p in e.get("polygon") or []] + [(e.get("polygon") or [[None, None]])[0][1]]} for e in el if e.get("polygon")]
    _curve(ctx, sec, f"{key}.landing", "Landing area: distance east and north of the pad", ("altitude", "East"), ("altitude", "North"), ser)
    return True


def t_mc(ctx: Ctx, doc: Document, sec: Section) -> None:
    if not dispersion(ctx, sec):
        sec.para("Run the Monte Carlo on its page.")


def t_structures(ctx: Ctx, doc: Document, sec: Section) -> None:
    fmt, v = doc.fmt, values(ctx, "structures")
    _badge(ctx, sec, v, "str")
    w = v.get("worst") or {}
    _kv(ctx, sec, v, [("Largest bending moment", "worst.max_moment_N_m", "moment"), ("Largest axial load", "worst.max_axial_N", "thrust"), ("Largest shear", "worst.max_shear_N", "thrust"),
                      ("Max-Q", "worst.q_Pa", "kpa"), ("Factor of safety asked for", "inputs.factor_of_safety", None), ("Hottest recovery temperature", "heating.max_recovery_K", "temperature")], "str")
    _curve(ctx, sec, "str.moment", "Bending moment along the rocket at its worst instant", ("length", "From the nose tip"), ("moment", "Bending moment"),
           [{"name": "Bending moment", "x": w.get("x_m") or [], "y": w.get("bending_moment_N_m") or []}])
    rows = []
    for kind, items in (("Tube", v.get("parts")), ("Fin root", v.get("fins")), ("Joint", v.get("joints")), ("Flutter", _get(v, "flutter.fins"))):
        for i, x in enumerate(items or []):
            k = f"str.{kind.lower().replace(' ', '')}{i}"
            mg = x.get("min_margin") if kind == "Flutter" else x.get("margin")
            rows.append([kind, T(fmt, x.get("name"), f"{k}.n"), T(fmt, x.get("material") or "—", f"{k}.m"), fmt.n(mg, f"{k}.mg", 3),
                         {"pass": "Pass", "warn": "Warning", "fail": "Fail"}.get(x.get("verdict"), T(fmt, x.get("message") or "Not worked out", f"{k}.why"))])
    if rows:
        sec.table(["What", "Part", "Material", "Margin", "Verdict"], rows, [0.12, 0.26, 0.3, 0.12, 0.2])


def t_opt(ctx: Ctx, doc: Document, sec: Section) -> None:
    """T30 (OPT-01, OPT-03, OPT-05): what the optimiser found, before and after, and which inputs count most."""
    from ..api import t30
    v = values(ctx, "opt")
    now = ctx.get("opt:standing", lambda: t30.standings(ctx.sc, v)) or {}
    _badge(ctx, sec, {"badge": "ESTIMATE", "source": "the app's own flight in three degrees of freedom"}, "opt")
    if v.get("rocket"):
        _best_rocket(ctx, doc.fmt, sec, v["rocket"], now.get("rocket"))
    if v.get("engine"):
        _best_engine(ctx, doc.fmt, sec, v["engine"], now.get("engine"))
    if v.get("sensitivity"):
        _what_counts(ctx, doc.fmt, sec, v["sensitivity"], now.get("sensitivity"))


STANDING = {"applied": "These numbers have been put into the project.", "outdated": "The project has changed since: these numbers belong to an earlier design."}


def _opt_name(key: Any) -> tuple[str, str]:
    from ..opt import chain
    label, kind, _ = chain.OUTPUTS.get(str(key), (str(key), "ratio", ""))
    return label, {"apogee_m": "apogee", "max_mach": "mach"}.get(str(key), kind)      # they read as on the Flight page


def _opt_input(fmt: Any, x: Any, kind: Any, key: str) -> Any:
    """An input's number; angles that the project keeps in degrees read in degrees."""
    return fmt.q(deg(x), "angle", key, DEG) if kind == "angle_deg" and x is not None else fmt.q(x, kind or "ratio", key, DEG if kind == "angle" else None)


def _best_rocket(ctx: Ctx, fmt: Any, sec: Section, r: dict, standing: str | None) -> None:
    g, b = r.get("goal") or {}, r.get("best") or {}
    name, kind = _opt_name(g.get("key"))
    sec.para("The best rocket", style="group")
    aim = {"max": f"Goal: the largest {name.lower()}.", "min": f"Goal: the smallest {name.lower()}."}.get(str(g.get("kind")))
    sec.para(*([aim] if aim else [f"Goal: {name.lower()} of ", fmt.q(g.get("target"), kind, "opt.r.target"), "."]), " ", count(fmt, r.get("flights"), "opt.r.n"), " rockets flown, ",
             "with exact gradients. " if r.get("method") == "gradient" else "without gradients. ", T(fmt, str(r.get("message") or "").capitalize(), "opt.r.msg"), ".")
    if standing in STANDING:
        sec.para(STANDING[standing], style="muted")
    if not b:
        return
    rows = [[T(fmt, " ".join(x for x in (q.get("part"), str(q.get("label")).lower()) if x), f"opt.r.v{i}.n"), _opt_input(fmt, q.get("before"), q.get("kind"), f"opt.r.v{i}.a"), _opt_input(fmt, q.get("after"), q.get("kind"), f"opt.r.v{i}.b"),
             "End of its range" if q.get("at_end") else ""] for i, q in enumerate(b.get("variables") or [])]
    if rows:
        sec.table(["Changed", "Before", "Best", ""], rows, [0.4, 0.2, 0.2, 0.2])
    chk = r.get("check") or {}
    six = [(chk.get(w) or {}) if isinstance(chk.get(w), dict) and "error" not in chk[w] else {} for w in ("before", "after")]
    rows = []
    for k in b.get("values") or {}:
        if b["values"][k] is None:
            continue
        lab, kd = _opt_name(k)
        rows.append([lab, fmt.q((r.get("before") or {}).get(k), kd, f"opt.r.{k}.a"), fmt.q(b["values"][k], kd, f"opt.r.{k}.b"), fmt.q(six[0].get(k), kd, f"opt.r.{k}.c") if six[0].get(k) is not None else "—",
                     fmt.q(six[1].get(k), kd, f"opt.r.{k}.d") if six[1].get(k) is not None else "—"])
    sec.table(["Result", "Before", "Best", "Before, 6-DOF", "Best, 6-DOF"], rows, [0.28, 0.18, 0.18, 0.18, 0.18])
    rows = []
    for i, c in enumerate(r.get("constraints") or []):
        lab, kd = _opt_name(c.get("key"))
        x, lo, hi = b["values"].get(c.get("key")), c.get("min"), c.get("max")
        held = any(q.get("key") == c.get("key") for q in b.get("limits") or [])
        rows.append([lab, fmt.q(lo, kd, f"opt.r.c{i}.lo") if lo is not None else "—", fmt.q(hi, kd, f"opt.r.c{i}.hi") if hi is not None else "—", fmt.q(x, kd, f"opt.r.c{i}.x"), "Reached: it holds the goal back" if held else "Kept" if b.get("kept") else "See above"])
    if rows:
        sec.table(["Limit", "Least", "Most", "Best rocket", ""], rows, [0.26, 0.16, 0.16, 0.18, 0.24])
    ok = [(q["n"], q["goal"], q.get("kept")) for q in r.get("rows") or [] if q.get("goal") is not None]
    _curve(ctx, sec, "opt.r.goal", f"{name} of each rocket flown", ("ratio", "Rocket"), (kind, name), [{"name": "Rockets flown", "x": [a for a, _, _ in ok], "y": [y for _, y, _ in ok]}])


def _best_engine(ctx: Ctx, fmt: Any, sec: Section, r: dict, standing: str | None) -> None:
    from ..opt import engine_opt
    lab = str(engine_opt.GOALS.get(str(r.get("goal")), ("",))[0])
    sec.para("The best engine", style="group")
    sec.para(T(fmt, r.get("pair") or str(r.get("engine")).capitalize(), "opt.e.pair"), f": largest {lab[:1].lower()}{lab[1:]}, ", count(fmt, r.get("points"), "opt.e.n"), " engines worked out.",
             " Same thrust and same propellant burned, flown in the place of the rocket's motor." if r.get("goal") == "apogee_m" else "")
    if standing in STANDING:
        sec.para(STANDING[standing], style="muted")
    a, b = r.get("before") or {}, r.get("after") or {}
    f = r.get("flight") or {}
    rows = [[n, fmt.q(a.get(k), kd, f"opt.e.{k}.a") if kd else fmt.n(a.get(k), f"opt.e.{k}.a", 4), fmt.q(b.get(k), kd, f"opt.e.{k}.b") if kd else fmt.n(b.get(k), f"opt.e.{k}.b", 4)]
            for n, k, kd in (("Mixture ratio", "of", "of"), ("Expansion ratio", "eps", None), ("Chamber pressure", "pc_Pa", "pressure"), ("Isp at the outside pressure", "isp_s", "isp"), ("Vacuum Isp", "isp_vac_s", "isp"), ("Thrust", "thrust_N", "thrust"),
                             ("Burn time", "burn_time_s", "time"), ("Total impulse", "total_impulse_Ns", "impulse"), ("Dry mass", "dry_mass_kg", "mass"), ("Throat diameter", "throat_diameter_m", "length"), ("Exit diameter", "exit_diameter_m", "length")) if a.get(k) is not None and b.get(k) is not None]
    x, y = (f.get("before") or {}).get("apogee_m"), (f.get("after") or {}).get("apogee_m")
    if x is not None and y is not None:
        rows.append(["Apogee of the rocket", fmt.q(x, "apogee", "opt.e.apo.a"), fmt.q(y, "apogee", "opt.e.apo.b")])
    if rows:
        sec.table(["Engine", "Before", "Best"], rows, [0.5, 0.25, 0.25])
    ends = [{"of": "mixture ratio", "eps": "expansion ratio", "pc_Pa": "chamber pressure"}.get(k, k) for k in (r.get("best") or {}).get("at_end") or []]
    if ends:
        sec.para("At the end of its range: " + ", ".join(ends) + ". A wider range may give a better engine.", style="muted")


def _what_counts(ctx: Ctx, fmt: Any, sec: Section, r: dict, standing: str | None) -> None:
    sec.para("What counts most", style="group")
    sec.para("The effect of one small step of each input at this design, from exact slopes: ", count(fmt, len(r.get("rows") or []), "opt.s.n"), " inputs worked out. The ten that move the apogee most:")
    if standing in STANDING:
        sec.para(STANDING[standing], style="muted")
    todo = sorted((q for q in r.get("rows") or [] if not str(q.get("id")).startswith("spread:rail_")), key=lambda q: -abs((q.get("effect") or {}).get("apogee_m") or 0.0))[:10]
    rows = [[T(fmt, " ".join(x for x in (q.get("part"), str(q.get("label")).lower()) if x), f"opt.s{i}.n"), _opt_input(fmt, q.get("value"), q.get("kind"), f"opt.s{i}.v"), T(fmt, q.get("step_words"), f"opt.s{i}.w"),
             fmt.q(q["effect"].get("apogee_m"), "altitude", f"opt.s{i}.a"), fmt.q(q["effect"].get("max_mach"), "mach", f"opt.s{i}.m"), fmt.q(q["effect"].get("stability_cal"), "stability", f"opt.s{i}.s")] for i, q in enumerate(todo)]
    if rows:
        sec.table(["Input", "Value", "Step", "Apogee", "Max Mach", "Stability"], rows, [0.32, 0.16, 0.13, 0.14, 0.12, 0.13])


TITLES = {"summary": "Summary", "contents": "Contents", "checks": "Safety checks", "thermo": "Thermochemistry", "solid": "Solid motor", "hybrid": "Hybrid motor", "liquid": "Liquid engine",
          "nozzle": "Nozzle", "test_data": "Motor test data", "motor_library": "Motors and configurations", "design": "Rocket design", "aero": "Aerodynamics and stability",
          "environment": "Launch site, rail, atmosphere and wind", "recovery": "Recovery", "flight": "Flight", "mc": "Dispersion (Monte Carlo)", "structures": "Structures and loads",
          "opt": "Optimisation", "cfd": "Flow field"}
TOPICS: dict[str, Callable[[Ctx, Document, Section], None]] = {
    "summary": t_summary, "checks": t_checks, "thermo": t_thermo, "solid": t_solid, "hybrid": t_hybrid, "liquid": t_liquid, "nozzle": t_nozzle, "test_data": t_test_data, "motor_library": t_motor_library,
    "design": t_design, "aero": t_aero, "environment": t_environment, "recovery": t_recovery, "flight": t_flight, "mc": t_mc, "structures": t_structures, "opt": t_opt, "cfd": t_cfd}


def topic(ctx: Ctx, doc: Document, tid: str, title: str | None = None) -> Section:
    sec = doc.section(tid, title or title_of(ctx, tid))
    fn = TOPICS.get(tid)
    if fn is None:                                                       # a module this version has no section for: say so rather than drop it
        sec.para("Solved; this report has no section of its own for it yet. Its values are in the project file.")
    else:
        fn(ctx, doc, sec)
    if not sec.blocks:
        sec.para("Nothing to show.")
    return sec


# ================================================================================ inputs, assumptions, warnings

def _warn_list(v: dict) -> list[str]:
    return [str(w.get("message") if isinstance(w, dict) else w) for w in v.get("warnings") or [] if w]


def _flat(ctx: Ctx, mid: str) -> tuple[list[tuple[str, Any, bool]], int]:
    """([(path, value, entered by the user)], how many more there are) of a module's inputs, the solver's own defaults filled in."""
    from ..core.modules import Registry
    from ..core.state import fill
    from ..diff import flat_inputs
    raw = ctx.inputs(mid) or {}
    reg = Registry.default()
    model = reg.get(mid).input_model if mid in reg else None
    full = base = None
    if model is not None:
        try:
            full = fill(model, raw)
            base = fill(model, {})
        except Exception:  # noqa: BLE001 - a module whose inputs have no default is shown as entered
            pass
    flat = flat_inputs({"modules": {mid: {"inputs": full if full is not None else raw}}})
    dflt = flat_inputs({"modules": {mid: {"inputs": base}}}) if base is not None else {}
    given = flat_inputs({"modules": {mid: {"inputs": raw}}})
    out = []
    for p, v in flat.items():
        names = p.replace("[", ".").replace("]", "").split(".")
        if v in (None, "", [], {}) or (isinstance(v, str) and _ID.fullmatch(v)) or any(n in SKIP_INPUTS for n in names[1:]) or (names[-1].isdigit() and names[-2] not in ("nominal",)):
            continue
        out.append((p, v, p in given and dflt.get(p, _UNSET) != v))
    return out[:INPUT_ROWS], max(0, len(out) - INPUT_ROWS)


_UNSET = object()
_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")             # the app's own ids say nothing to a reader


def inputs_section(ctx: Ctx, doc: Document, mods: list[str]) -> Section:
    """Every module's inputs with where each came from, then the sources the methods named for theirs."""
    from ..diff import humanize, kind_of_key
    fmt = doc.fmt
    sec = doc.section("inputs", "Inputs and their sources")
    whole = {"modules": {m: {"inputs": ctx.inputs(m)} for m in mods}}
    for m in mods:
        rows, more = _flat(ctx, m)
        if m == "design":
            sec.para(title_of(ctx, m), style="group")
            sec.para("The rocket's parts and their materials are listed under ", title_of(ctx, m), "; each was entered in this project or imported with the design.")
            continue
        if not rows:
            continue
        sec.para(title_of(ctx, m), style="group")
        out = []
        for i, (p, v, mine) in enumerate(rows):
            k, kind, leaf = f"in.{m}.{i}", kind_of_key(p), p.split(".")[-1]
            lab = humanize(p, whole).split(" › ", 1)[-1]
            if leaf.endswith("_kg_m3"):
                kind, lab = "density", lab.removesuffix(" kg m3")
            elif leaf.endswith("_m3"):
                kind, lab = "volume", lab.removesuffix(" m3")
            elif kind == "length" and any(w in leaf for w in ("altitude", "elevation", "height_agl")):
                kind = "altitude"
            if isinstance(v, bool):
                val: Any = "yes" if v else "no"
            elif isinstance(v, (int, float)):
                val = fmt.q(deg(v), "angle", k, DEG) if p.endswith("_deg") else fmt.q(v, kind, k, DEG if kind == "angle" else None) if kind else count(fmt, v, k) if float(v).is_integer() else fmt.n(v, k, 6)
            else:
                val = T(fmt, str(v).replace("_", " ") if len(str(v)) < 40 else v, k)
            out.append([T(fmt, lab, f"{k}.l"), val, "entered in this project" if mine else "default of the app"])
        sec.table(["Input", "Value", "From"], out, [0.46, 0.32, 0.22])
        if more:
            sec.para(count(fmt, more, f"in.{m}.more"), " more inputs of this module are in the project file.", style="muted")
    rows = []
    for m in mods:
        cred = ctx.get("cred:" + m, lambda m=m: (ctx.sc.session.module(m).get("result") or {}).get("credibility")) or []
        for j, c in enumerate(cred):
            for q, (what, src) in enumerate((c.get("input_sources") or {}).items()):
                rows.append([title_of(ctx, m), T(fmt, what, f"src.{m}.{j}.{q}.w"), T(fmt, src, f"src.{m}.{j}.{q}.s")])
    if rows:
        sec.para("Sources named by the methods", style="group")
        sec.table(["Module", "Input", "Source"], rows, [0.2, 0.2, 0.6])
    return sec


def assumptions_section(ctx: Ctx, doc: Document, mods: list[str]) -> Section:
    fmt = doc.fmt
    sec = doc.section("assumptions", "Assumptions, and what the methods leave out")
    rows, refs = [], []
    for m in mods:
        v = values(ctx, m)
        meth = v.get("method") if isinstance(v.get("method"), dict) else {}
        left = list(meth.get("effects_left_out") or []) + list(v.get("effects_left_out") or []) + list(_get(v, "delivered.left_out") or [])
        rows += [[title_of(ctx, m), T(fmt, plain(x), f"as.{m}.{i}")] for i, x in enumerate(left)]
        cred = ctx.get("cred:" + m, lambda m=m: (ctx.sc.session.module(m).get("result") or {}).get("credibility")) or []
        refs += [[title_of(ctx, m), str(c.get("badge") or "—"), T(fmt, plain(c.get("reference")), f"ref.{m}.{i}")] for i, c in enumerate(cred) if c.get("reference")]
    if rows:
        sec.table(["Module", "Left out"], rows, [0.24, 0.76])
    else:
        sec.para("The solved modules name nothing they leave out.")
    if refs:
        sec.table(["Module", "Credibility", "Method and reference"], refs, [0.2, 0.18, 0.62])
    return sec


def warnings_section(ctx: Ctx, doc: Document) -> Section:
    from ..cert.fmea import findings
    fmt = doc.fmt
    sec = doc.section("warnings", "Warnings")
    rows = [[T(fmt, x["where"], f"w.{i}.m"), {"fail": "Failed check", "warn": "Warning"}.get(x["verdict"], "Note"), T(fmt, x["text"], f"w.{i}.t")] for i, x in enumerate(findings(ctx))]
    if rows:
        sec.table(["Where", "Kind", "What it says"], rows, [0.2, 0.15, 0.65])
    else:
        sec.para("No check failed and no module gave a warning.")
    return sec


# ================================================================================ the report

def contents_section(doc: Document, at: int) -> Section:
    """The list of contents, put at place `at` of the document once everything after it is built."""
    sec = Section("contents", "Contents", part=None)
    rows, part = [], None
    for s in doc.sections[at:]:
        if s.part is not None and s.part is not part:
            part = s.part
            rows.append({"text": [T(doc.fmt, part.title, f"toc.p.{part.id}")], "of": part, "num": doc.fmt.label("0", f"toc.p.{part.id}.page")})
        elif s.part is None:
            rows.append({"text": [T(doc.fmt, s.title, f"toc.{s.id}")], "of": s, "num": doc.fmt.label("0", f"toc.{s.id}.page")})
    sec.contents(rows)
    doc.sections.insert(at, sec)
    return sec


def build_full(ctx: Ctx, doc: Document, sel: set[str], opts: dict) -> None:
    have = solved(ctx)
    doc.status = quoted_status(ctx, "full_review", tuple((ctx.status() or {}).get("modules") or {}))
    _details(ctx, doc, opts)
    if not have:
        doc.section("summary", "Summary").para("Nothing is solved in this project yet. Solve a module on its page; this report then fills in.")
        return
    if "summary" in sel:
        topic(ctx, doc, "summary")
    if "checks" in sel:
        topic(ctx, doc, "checks")
    for m in have:
        if m in sel or m not in TOPICS:
            topic(ctx, doc, m)
    if "inputs" in sel:
        inputs_section(ctx, doc, have)
    if "assumptions" in sel:
        assumptions_section(ctx, doc, have)
    if "warnings" in sel:
        warnings_section(ctx, doc)
    if "provenance" in sel:
        _provenance(ctx, doc.section("provenance", "Provenance"), have, {})
    contents_section(doc, 1)


FULL_SECTIONS = [("summary", "Summary"), ("checks", TITLES["checks"])] + [(m, TITLES[m]) for m in TOPICS if m not in ("summary", "checks")] + [
    ("inputs", "Inputs and their sources"), ("assumptions", "Assumptions"), ("warnings", "Warnings"), ("provenance", "Provenance")]
__all__ = ["build_full", "topic", "side_view", "parts_table", "dispersion", "flight_curves", "stability_curve", "contents_section", "values", "solved", "utc_text", "_stale_section"]
