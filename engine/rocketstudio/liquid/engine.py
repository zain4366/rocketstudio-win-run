"""LIQ-01 to LIQ-08, LIQ-10, LIQ-12, LIQ-14 to LIQ-17: the whole engine in one solve.

Order of work
    1  thermochemistry at the operating point; the fuel film takes its share (LIQ-01, LIQ-15)
    2  throat, flows and thrust from the target (LIQ-02), chamber and contour (LIQ-04)
    3  jacket (LIQ-14), and the pump cycles whose turbine it feeds (LIQ-17); its outlet warms the fuel and the film, so 1 to 3 repeat until they settle
    4  injector (LIQ-05), pressure budget (LIQ-06), the other cycles, tanks and pressurant (LIQ-10)
    5  the coupled solve: what this hardware does at the pressures it is given (LIQ-03)
    6  heat along the wall (LIQ-08), stability (LIQ-12), separation (LIQ-07), dry mass (LIQ-16)
Every part answers for itself; what cannot be answered says so instead of giving a number.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable, Mapping

import numpy as np

from ..nozzle import separation
from ..propellants import ideal
from . import chamber, cycles, drymass, feed, film, heat, injector, library, performance, stability, tanks
from .library import LiquidError

LOCK = threading.RLock()
PASSES, SETTLED = 25, 1e-5
INLET_MARGIN = 2.0e5                             # Pa over the vapour pressure at a pump's inlet, where none is entered: own starting value
GENERATOR_SHARE = 0.80                           # a gas generator's pressure over the lower pump discharge: own starting value
WALL_DEFAULT, SHELL_DEFAULT, TANK_DEFAULT = "OFHC copper", "347", "Aluminum, generic, bulk"
STREAMS = ("oxidizer", "fuel")
EFFECTS_LEFT_OUT = [
    "start, shutdown and throttling: one steady operating point",
    "droplet size, mixing and evaporation: the c* efficiency stands for them",
    "compressibility of a propellant that enters the injector as a gas",
    "boiling, coking and radiation in the cooling check; conduction along the wall",
    "manifolds, turns and tolerances of the cooling jacket: its real pressure drop can be several times the one shown",
    "pressure of the liquid column in the tanks and lines",
    "damping, flame response and baffles in the stability screening",
    "bearings, seals, inducers and every shape inside a pump or turbine (LIQ-09)",
]


def tank_material(name: str, entered: Mapping[str, Any]) -> dict[str, Any]:
    """STR-03: strength and density of the tanks' material, from the lists of the Rocket Designer and Structures or as entered."""
    from ..design import materials as dm
    from ..structures import materials as sm
    strength, rho, src = entered.get("strength_Pa"), entered.get("density_kg_m3"), []
    if strength is None:
        m = sm.lookup(name)
        strength = sm.value(m, "tension_Pa")
        if strength is None:
            raise LiquidError("MISSING_FIELD", f"no published tensile strength for {name!r}", fix="enter the strength of your sheet, or choose another material", field="tanks.strength_Pa")
        src.append((sm.sources().get(m["tension_Pa"]["source"]) or {}).get("title") or m["tension_Pa"]["source"])
    if rho is None:
        try:
            r = dm.by_name(name)
        except KeyError:
            raise LiquidError("MISSING_FIELD", f"no density for {name!r}", fix="enter the density, or choose a material of the list", field="tanks.density_kg_m3") from None
        rho = r["density"]
        src.append(str(r["source"]))
    return {"name": name, "strength": float(strength), "density": float(rho), "source": "; ".join(src) or "entered"}


def shell_material(name: str) -> dict[str, Any]:
    m = library.wall(name)
    if m.get("yield_Pa") is None:
        raise LiquidError("MISSING_FIELD", f"no published yield strength for {name}", fix="choose another material for the shell", field="mass.shell_material")
    return {"name": name, "strength_Pa": m["yield_Pa"], "density_kg_m3": m["density_kg_m3"]}


def wall_pressure(contour: Mapping[str, list], at: float, pc: float, gamma: float) -> Callable[[float], float]:
    """Static pressure along the wall, constant gamma."""
    xs, rs = np.asarray(contour["x_m"]), np.asarray(contour["r_m"])
    grid = np.linspace(0.0, xs[-1], 60)
    p = [pc * ideal.pressure_ratio(ideal.mach_from_area_ratio(max(math.pi * float(np.interp(x, xs, rs)) ** 2 / at, 1.0), gamma), gamma) for x in grid]
    return lambda x: pc if x <= 0 else float(np.interp(x, grid, p))


# ----------------------------------------------------------------------------- one cycle for one engine

def cycle_input(c: Mapping[str, Any], r: Mapping[str, Any], scale: float = 1.0) -> dict[str, Any]:
    """The engine as cycles.py takes it. r: what `solve` knows about it, see `_known`."""
    out: dict[str, Any] = {"eta_pump_oxidizer": c.get("oxidizer_pump_efficiency") or cycles.PUMP_EFFICIENCY, "eta_pump_fuel": c.get("fuel_pump_efficiency") or cycles.PUMP_EFFICIENCY, "eta_mechanical": c.get("mechanical_efficiency") or cycles.MECHANICAL_EFFICIENCY,
                           "isp_vac_s": r["isp_vac_s"], "isp_s": r["isp_s"], "ambient_Pa": r["ambient_Pa"]}
    for s in STREAMS:
        x = r[s]
        out.update({f"mdot_{s}": x["mdot"], f"rho_{s}": x["rho"], f"inlet_{s}_Pa": x["inlet_Pa"], f"discharge_{s}_Pa": scale * (r["pc_Pa"] + x["injector_Pa"] + x["line_Pa"] + x.get("jacket_Pa", 0.0)), f"fluid_{s}": x["pump_fluid"], f"T_{s}": x["T"]})
    return out


def run_cycle(kind: str, c: Mapping[str, Any], r: Mapping[str, Any], scale: float = 1.0) -> dict[str, Any]:
    """LIQ-17: one cycle for the engine r. `scale` multiplies every pressure from the injector back, to look for the greatest one that balances."""
    if kind not in cycles.CYCLES:
        raise LiquidError("UNKNOWN_CYCLE", f"unknown cycle {kind!r}", fix="one of: " + ", ".join(cycles.CYCLES), field="cycle.kind")
    e, fu = cycle_input(c, r, scale), r["fuel"]
    eta_t = c.get("turbine_efficiency") or cycles.TURBINE_EFFICIENCY
    out_Pa = c.get("exhaust_Pa")
    if kind == "electric_pump":
        return cycles.electric_pump(e, r.get("burn_time_s") or 0.0, c.get("electric_efficiency") or cycles.ELECTRIC_EFFICIENCY, c.get("battery_specific_energy_J_kg"), c.get("battery_specific_power_W_kg"), c.get("motor_specific_power_W_kg"))
    if kind in ("gas_generator", "staged_combustion"):
        side = c.get("preburner") or "fuel_rich" if kind == "staged_combustion" else "fuel_rich"
        T = c.get("turbine_inlet_K") or cycles.TURBINE_INLET_K[side]

        def gas(p: float) -> dict[str, Any]:
            g = c.get("drive_gas")
            if g:
                return {"gas": cycles.IdealGas(g["cp_J_kgK"], g["gamma"]), "of": g["of"], "source": "entered", "warnings": []}
            key = (side, round(T, 3), round(math.log(p) / 0.02))                   # the gas hardly depends on its pressure: steps of 2 %
            seen = r.setdefault("_drive_gas", {})
            if key not in seen:
                seen[key] = cycles.drive_gas(r["oxidizer"]["id"], fu["id"], T, math.exp(key[2] * 0.02), side)
            return seen[key]
        if kind == "gas_generator":
            p1 = scale * c["generator_Pa"] if c.get("generator_Pa") else GENERATOR_SHARE * min(e["discharge_oxidizer_Pa"], e["discharge_fuel_Pa"])
            p2 = out_Pa or max(p1 / (c.get("pressure_ratio") or cycles.PRESSURE_RATIO), 1.5 * r["ambient_Pa"])
            g = gas(p1)
            a = cycles.gas_generator(e, g, T, p1, p2, eta_t, c.get("arrangement") or "one_turbine")
            a["warnings"] += g["warnings"]
            return a
        full = "fuel" if side == "fuel_rich" else "oxidizer"
        x = r[full]
        behind = scale * (r["pc_Pa"] + x["injector_Pa"])
        g = gas(1.6 * behind)
        a = cycles.staged_combustion(e, g, T, behind, scale * (x["line_Pa"] + x.get("jacket_Pa", 0.0)), eta_t, side)
        a["warnings"] += g["warnings"]
        return a
    # the two expanders: heated fuel
    f = fu["pump_fluid"]
    if f is None:
        raise LiquidError("NO_DRIVE_GAS", f"{fu['id']} cannot drive an expander: the app has no properties of it as a hot gas", why="an expander needs a fuel that leaves the jacket as a clean gas, such as hydrogen or methane", fix="another cycle, or another fuel", field="cycle.kind")
    T = c.get("turbine_inlet_K") or fu.get("jacket_K")
    if not T:
        raise LiquidError("MISSING_FIELD", "an expander needs the temperature of the heated fuel", why="it comes from the regenerative jacket of this engine", fix="switch the regenerative jacket on, or enter the turbine inlet temperature", field="cycle.turbine_inlet_K")
    if kind == "expander":
        return cycles.expander(e, cycles.RealGas(f), T, scale * (r["pc_Pa"] + fu["injector_Pa"]), scale * (fu["line_Pa"] + fu.get("jacket_Pa", 0.0)), eta_t, c.get("turbine_share") or 1.0)
    p1 = scale * (r["pc_Pa"] + fu["injector_Pa"])
    return cycles.expander_bleed(e, cycles.RealGas(f), T, p1, out_Pa or max(p1 / (c.get("pressure_ratio") or cycles.PRESSURE_RATIO), 1.5 * r["ambient_Pa"]), eta_t)


def greatest_pressure(kind: str, c: Mapping[str, Any], r: Mapping[str, Any]) -> float | None:
    """About the greatest chamber pressure at which this cycle still balances, all drops growing with it and the heated fuel's temperature held."""
    if kind == "electric_pump":
        return None
    s = cycles.greatest(lambda x: run_cycle(kind, c, r, x), 1.0)
    return s * r["pc_Pa"] if s else None


def cycle_or_refusal(kind: str, c: Mapping[str, Any], r: Mapping[str, Any], limit: bool = True) -> dict[str, Any]:
    """One row of the comparison: the balance, or why there is none and up to which chamber pressure there would be one. (A gas generator balances until it burns as much as the chamber: its impulse says
    long before that where it stops being of use, so a balanced one gets no limit.)"""
    try:
        a = run_cycle(kind, c, r)
        return {"cycle": kind, "title": cycles.CYCLES[kind], "status": "balanced", "label": cycles.LABEL, "result": a, "pc_max_Pa": greatest_pressure(kind, c, r) if limit and kind != "gas_generator" else None}
    except LiquidError as exc:
        if exc.code == "NO_BALANCE" and limit:
            exc = no_balance(exc, kind, c, r)
        return {"cycle": kind, "title": cycles.CYCLES[kind], "status": "refused", "label": cycles.LABEL, "error": exc.as_dict(), "pc_max_Pa": getattr(exc, "pc_max_Pa", None)}


def no_balance(exc: LiquidError, kind: str, c: Mapping[str, Any], r: Mapping[str, Any]) -> LiquidError:
    top = greatest_pressure(kind, c, r)
    out = LiquidError(exc.code, exc.message, why=exc.why, fix=(f"a chamber pressure below about {top / 1e5:.3g} bar, or " if top else "") + exc.fix.replace("a lower chamber pressure, ", ""), field=exc.field)
    out.pc_max_Pa = top
    return out


# ----------------------------------------------------------------------------- the engine

def solve(d: Mapping[str, Any], progress: Callable[[float, str], None] | None = None) -> dict[str, Any]:
    """LIQ-01 to LIQ-17 in one answer. d: the module's inputs as a plain dict without empty fields (module.plain).
    CEA's solvers are kept between calls and start from their last answer: one engine at a time and from a clean start, so that the same inputs always give the same digits."""
    from ..thermo import api
    with LOCK:
        api.clear_cache()
        return _solve(d, progress)


def _solve(d: Mapping[str, Any], progress: Callable[[float, str], None] | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    say = progress or (lambda f, m: None)
    pp, op, eff, ch_in, inj_in = d["propellant"], d["operating"], d.get("efficiency") or {}, d.get("chamber") or {}, d.get("injector") or {}
    fd, tk, cool, cyc = d.get("feed") or {}, d.get("tanks") or {}, d.get("cooling") or {}, dict(d.get("cycle") or {})
    warnings: list[str] = []
    ox_id, fu_id = pp["oxidizer"], pp["fuel"]
    pc, of, pa = op["pc_Pa"], op["of"], op.get("ambient_p_Pa", 101325.0)
    pump_fed = (fd.get("kind") or "pressure_fed") == "pump_fed"
    kind = cyc.get("kind") or "gas_generator" if pump_fed else None
    model = pp.get("model") or "shifting"
    pr = library.propellants(ox_id, fu_id)
    so = library.feed_state(ox_id, pp.get("oxidizer_T_K"), pp.get("oxidizer_density_kg_m3"), 1.2 * pc)
    sf = library.feed_state(fu_id, pp.get("fuel_T_K"), pp.get("fuel_density_kg_m3"), 1.2 * pc)
    eta_c, eta_n = eff.get("cstar") or performance.CSTAR_EFFICIENCY, eff.get("nozzle") or performance.NOZZLE_EFFICIENCY
    base = performance.Combustion(pr, op.get("eps"), op.get("pe_Pa"), model, pc, of)
    say(0.1, "thermochemistry")
    f_in = cool.get("film") or {}
    share = float(f_in.get("fraction") or 0.0)
    film_fluid = film.film_fluid(fu_id) if share > 0 else None
    regen = cool.get("kind") == "regenerative"
    coolant = None
    if regen:
        coolant = library.fluid(fu_id)
        if coolant is None:
            raise LiquidError("COOLANT_PROPERTIES_MISSING", f"the app has no published viscosity, conductivity and heat capacity for {fu_id}: its jacket cannot be checked", fix="use a fuel with fluid data (hydrogen, methane, kerosene, ethanol), another way of cooling, or film data", field="cooling.kind")
        note = library.record(fu_id).get("coolant_note")
        if note:
            warnings.append(f"Cooling with {fu_id}: {note}.")
    wall_id = cool.get("material") or WALL_DEFAULT
    wall = library.wall(wall_id)
    element = inj_in.get("element") or "doublet"
    if element not in injector.ELEMENTS:
        raise LiquidError("UNKNOWN_ELEMENT", f"unknown injector element {element!r}", fix="one of: " + ", ".join(injector.ELEMENTS), field="injector.element")
    cd0 = library.data()["injector"]["cd_default"]

    def stream_in(s: str) -> tuple[float, float | None, float]:
        """Cd, area if the holes are given, drop over chamber pressure if they are not."""
        x = inj_in.get(s) or {}
        area = x.get("area_m2") or (x["orifices"] * math.pi / 4.0 * x["diameter_m"] ** 2 if x.get("orifices") and x.get("diameter_m") else None)
        return float(x.get("cd") or (injector.SWIRL_CD if element == "coaxial_swirl" and s == "oxidizer" else cd0)), area, float(x.get("dp_over_pc") or 0.20)

    def drop(s: str, mdot: float, rho: float) -> float:
        cd, area, frac = stream_in(s)
        return injector.drop_for(mdot, cd, area, rho) if area else frac * pc

    def oxidizer_flow(value: float) -> float:
        """LIQ-02: the flow behind the two targets that name hardware."""
        cd, area, frac = stream_in("oxidizer")
        if d["target"]["kind"] == "injector":
            return injector.flow(cd, value, so["density_kg_m3"], frac * pc)
        if pump_fed:
            raise LiquidError("BAD_TARGET", "a tank pressure sizes only a pressure-fed engine: a pump sets its own discharge pressure", fix="another target, or a pressure-fed engine", field="target.kind")
        k = 1.0 / (2.0 * so["density_kg_m3"] * (cd * area) ** 2) if area else 0.0
        return feed.flow_for_tank(value, pc, 0.0 if area else frac * pc, so["density_kg_m3"], fd.get("oxidizer"), k)
    tg = d["target"]
    ls = chamber.default_lstar(ox_id, fu_id, gas_fuel=regen and fu_id == "LH2")
    lstar = ch_in.get("lstar_m") or ls["value"]
    nozzle = {"type": ch_in.get("nozzle") or "bell", "bell_fraction": ch_in.get("bell_fraction"), "half_angle_rad": ch_in.get("nozzle_half_angle_rad")}
    if nozzle["type"] != "bell":
        nozzle.pop("bell_fraction")
    # what the passes improve: the fuel at the injector, the pressure behind the jacket and its flow
    T_inj, rho_inj, behind, extra, jacket, cycle, hot, turbine_dp = sf["T_K"], sf["density_kg_m3"], None, 0.0, None, None, None, None
    needs_cycle = kind in ("expander", "expander_bleed", "staged_combustion")
    known: dict[str, Any] = {"_drive_gas": {}}
    seen = None
    for n in range(1, PASSES + 1):
        gas = film.FilmGas(base, share, film_fluid, T_inj) if share > 0 else base
        g = gas.at(pc, of)
        perf = performance.delivered(g, pc, eta_c, eta_n, pa)
        size = performance.size(tg["kind"], tg["value"], perf, pc, of, oxidizer_flow)
        at, mo, mf, m = size["throat_area_m2"], size["mdot_oxidizer_kg_s"], size["mdot_fuel_kg_s"], size["mdot_kg_s"]
        cr = ch_in.get("contraction_ratio") or chamber.default_contraction(at)
        dims = chamber.build(at, base.eps, lstar, cr, ch_in.get("convergent_half_angle_rad") or math.radians(30.0), nozzle)
        contour = dims["contour"]
        core_of = g.get("core_of", of)
        if hot is None and (regen or share > 0 or cool.get("heat", True)):
            hot = heat.HotGas(pr, core_of, pc, base.at(pc, core_of)["tc_K"], perf["cstar_m_s"], eta_c)
            say(0.3, "gas properties")
        elif hot is not None:
            hot = hot.with_cstar(perf["cstar_m_s"])
        layer = film.Film(hot, contour, at, m, share, film_fluid, T_inj, f_in.get("x_m"), f_in.get("entrainment_fraction")) if share > 0 else None
        dp_f = drop("fuel", mf * (1.0 - share * m / mf), rho_inj)
        dp_o = drop("oxidizer", mo, so["density_kg_m3"])
        if regen:
            p_out = behind if behind else pc + dp_f
            if kind in ("expander", "staged_combustion") and behind is None:
                p_out = 1.6 * (pc + dp_f)
            r_in = {k: v for k, v in (cool.get("regenerative") or {}).items() if k != "stations"}
            start = p_out + jacket["pressure_drop_Pa"] * ((mf + extra) / jacket["mdot_kg_s"]) ** 2 if jacket else None
            pump_f = library.pump_fluid(fu_id) if pump_fed and sf["phase"] == "liquid" else None
            T_cold = sf["T_K"]
            if pump_f is not None:                  # the pump's work warms the fuel before the jacket
                eta_p, p_to = cyc.get("fuel_pump_efficiency") or cycles.PUMP_EFFICIENCY, start or 1.3 * p_out
                T_cold = cycles.pump("Fuel pump", "fuel", mf, sf["density_kg_m3"], _inlet(tk, sf, "fuel"), p_to, eta_p, pump_f, sf["T_K"])["exit_K"]
            jacket = heat.regenerative(hot, contour, at, wall, coolant, mf + extra, T_cold, m, p_out=p_out, spec=r_in, stations=int((cool.get("regenerative") or {}).get("stations") or 80), film=layer, p_start=start)
            jacket["mdot_kg_s"] = mf + extra
            hot = hot.with_returned(jacket["returned_J_kg"])
        jacket_dp = jacket["pressure_drop_Pa"] if jacket else 0.0
        line = {s: feed.budget(s, w, x["density_kg_m3"], pc, 0.0, fd.get(s))["losses_Pa"] for s, w, x in (("oxidizer", mo, so), ("fuel", mf, sf))}
        T_new, rho_new, turbine_dp = (jacket["outlet"]["T_K"], None, None) if jacket else (sf["T_K"], sf["density_kg_m3"], None)
        known = {"pc_Pa": pc, "ambient_Pa": pa, "isp_vac_s": perf["isp_vac_s"], "isp_s": perf["isp_s"], "burn_time_s": tk.get("burn_time_s"), "_drive_gas": known["_drive_gas"],
                 "oxidizer": {"id": ox_id, "mdot": mo, "rho": so["density_kg_m3"], "T": so["T_K"], "injector_Pa": dp_o, "line_Pa": line["oxidizer"], "pump_fluid": library.pump_fluid(ox_id) if so["phase"] == "liquid" else None, "inlet_Pa": _inlet(tk, so, "oxidizer")},
                 "fuel": {"id": fu_id, "mdot": mf, "rho": sf["density_kg_m3"], "T": sf["T_K"], "injector_Pa": dp_f, "line_Pa": line["fuel"], "jacket_Pa": jacket_dp, "jacket_K": jacket["outlet"]["T_K"] if jacket else None, "pump_fluid": library.pump_fluid(fu_id) if sf["phase"] == "liquid" else None, "inlet_Pa": _inlet(tk, sf, "fuel")}}
        if needs_cycle:
            try:
                cycle = run_cycle(kind, cyc, known)
            except LiquidError as exc:
                raise no_balance(exc, kind, cyc, known) if exc.code == "NO_BALANCE" else exc from None
            t = cycle["turbines"][0]
            if kind == "expander_bleed":
                extra = cycle["overboard_kg_s"]
            elif kind == "expander" or (cyc.get("preburner") or "fuel_rich") == "fuel_rich":
                more = cycles.PREBURNER_DROP * t["inlet_Pa"] if kind == "staged_combustion" else 0.0
                behind, T_new = t["inlet_Pa"] + more, t["outlet_K"]
                turbine_dp = {"turbine": t["inlet_Pa"] - t["outlet_Pa"], "preburner": more}
                rho_new = coolant_density(known["fuel"]["pump_fluid"], T_new, pc + dp_f) if kind == "expander" else (pc + dp_f) / (_drive(known, cyc).R * T_new)
        if rho_new is None:
            rho_new = density_at(fu_id, sf, T_new, pc + dp_f)
        now = (T_new, rho_new, behind or 0.0, mf + extra, at)
        T_inj, rho_inj = T_new, rho_new
        if seen and max(abs(a - b) / max(abs(b), 1e-12) for a, b in zip(now, seen)) <= SETTLED:
            break
        seen = now
        say(0.3 + 0.4 * n / PASSES, "cooling and pump cycle" if needs_cycle else "cooling")
        if not regen and not needs_cycle:
            break
    else:
        warnings.append(f"Jacket, film and pump cycle did not settle within {PASSES} passes: the numbers are those of the last one.")
    settled = n < PASSES or not (regen or needs_cycle)
    say(0.75, "injector and feed")
    # -------------------------------------------------------------- injector and pressure budget
    film_flow = share * m
    in_ox, in_fuel, rho_fuel_in = mo, mf - film_flow, rho_inj
    if kind == "staged_combustion":                 # part of one propellant reaches the main injector as preburner gas with the other
        little = cycle["generator"]["mdot_kg_s"] - (mf if cycle["generator"]["side"] == "fuel_rich" else mo)
        if cycle["generator"]["side"] == "fuel_rich":
            in_ox, in_fuel = mo - little, in_fuel + little
    face = injector.design(element, in_ox, in_fuel, so["density_kg_m3"], rho_fuel_in, pc, dims["chamber_diameter_m"], inj_in)
    warnings += face["warnings"]
    dp_o, dp_f = face["streams"][0]["dp_Pa"], face["streams"][1]["dp_Pa"]
    budgets = {"oxidizer": feed.budget("oxidizer", mo, so["density_kg_m3"], pc, dp_o, fd.get("oxidizer")), "fuel": feed.budget("fuel", mf, sf["density_kg_m3"], pc, dp_f, fd.get("fuel"), jacket["pressure_drop_Pa"] if jacket else 0.0, turbine_dp)}
    known["oxidizer"]["injector_Pa"], known["fuel"]["injector_Pa"] = dp_o, dp_f
    if pump_fed and not needs_cycle:
        try:
            cycle = run_cycle(kind, cyc, known)
        except LiquidError as exc:
            raise no_balance(exc, kind, cyc, known) if exc.code == "NO_BALANCE" else exc from None
    whole = {"mdot_oxidizer_kg_s": cycle["mdot_oxidizer_kg_s"], "mdot_fuel_kg_s": cycle["mdot_fuel_kg_s"], "isp_vac_s": cycle["isp_vac_s"], "isp_s": cycle["isp_s"]} if cycle else {"mdot_oxidizer_kg_s": mo, "mdot_fuel_kg_s": mf, "isp_vac_s": perf["isp_vac_s"], "isp_s": perf["isp_s"]}
    whole["mdot_kg_s"] = whole["mdot_oxidizer_kg_s"] + whole["mdot_fuel_kg_s"]
    whole.update(of=whole["mdot_oxidizer_kg_s"] / whole["mdot_fuel_kg_s"], thrust_vac_N=whole["isp_vac_s"] * library.G0 * whole["mdot_kg_s"], thrust_N=whole["isp_s"] * library.G0 * whole["mdot_kg_s"])
    if cycle:
        warnings += cycle["warnings"]
    # -------------------------------------------------------------- tanks and pressurant
    if pump_fed:
        supply = {s: budgets[s]["supply_Pa"] for s in STREAMS}
        tank_p = {s: known[s]["inlet_Pa"] for s in STREAMS}
    else:
        supply = {s: float(tk.get(f"{s}_Pa") or budgets[s]["supply_Pa"]) for s in STREAMS}
        tank_p = supply
    store = tanks_and_gas(d, whole, so, sf, tank_p, warnings)
    # -------------------------------------------------------------- the coupled solve
    say(0.85, "coupled solve")
    if turbine_dp or kind == "staged_combustion":
        coupled = {"status": "not_applicable", "converged": False, "message": "In this cycle a turbine sits between the pump and the chamber: the pressures follow from the pump cycle's balance, not from a fixed supply."}
    else:
        coupled = settle(gas, eta_c, eta_n, at, supply, budgets, pc, of, pa, "the pumps' discharge pressures held" if pump_fed else "the tanks' pressures held")
        if coupled["converged"]:
            if abs(coupled["of"] / of - 1.0) > injector.OF_TOL:
                warnings.append(f"This hardware settles at a mixture ratio of {coupled['of']:.2f}, not {of:.2f}: chamber pressure {coupled['pc_Pa'] / 1e5:.1f} bar.")
        else:
            warnings.append("The chamber, the injector and the feed find no common operating point: " + coupled["message"])
        gas_block = store.get("pressurant")
        if gas_block and gas_block["mode"] == "blowdown" and not pump_fed:
            store["end_of_burn"] = settle(gas, eta_c, eta_n, at, {r["stream"]: r["end_Pa"] for r in gas_block["tanks"]}, budgets, pc, of, pa, "tank pressures at the end of the blowdown")
            if not store["end_of_burn"]["converged"]:
                warnings.append("At the end of the blowdown the tanks no longer feed the chamber: " + store["end_of_burn"]["message"])
    # -------------------------------------------------------------- heat, stability, separation, mass
    say(0.9, "heat and stability")
    held = float(cool.get("wall_K") or wall["service_K"])
    flux = heat.bartz(hot, contour, at, held, layer) if hot is not None else None
    if flux:
        flux["material"] = wall_id
    a_c = eta_c * g["sound_speed_m_s"]
    stay = chamber.residence_time(dims["volume_m3"], m, pc, eta_c ** 2 * g["tc_K"], g["molar_mass_kg_mol"])
    st = d.get("stability") or {}
    lines = []
    for s, x in (("oxidizer", so), ("fuel", sf)):
        spec = fd.get(s) or {}
        if spec.get("line_length_m"):
            speed = st.get(f"{s}_sound_speed_m_s")
            if not speed and x["phase"] == "liquid" and library.fluid(x["id"]) is not None:
                speed = library.fluid(x["id"]).sound_speed(x["T_K"], budgets[s]["supply_Pa"])
            if speed:
                lines.append({"stream": s, "length_m": spec["line_length_m"], "sound_speed_m_s": speed})
    shares = [{"stream": x["stream"], "share": x["mdot_kg_s"] / (in_ox + in_fuel), "dp_Pa": x["dp_Pa"]} for x in face["streams"]]
    steady = stability.screen(a_c, dims["chamber_diameter_m"], dims["length_to_throat_m"], pc, stay, shares, st.get("dead_time_s"), lines)
    steady["lines_not_checked"] = [s for s in STREAMS if s not in [x["stream"] for x in lines]]
    warnings += [w for w in steady["warnings"] if w not in warnings and "side of the injector drops" not in w]
    criteria = separation.screen(g["pe_Pa"], pa, g["mach_exit"])
    if any(c["separates"] for c in criteria):
        warnings.append(f"Flow separation expected in the nozzle at {pa / 1e5:.3g} bar outside ({separation.LABEL.lower()}: " + ", ".join(c["title"] for c in criteria if c["separates"]) + "): the thrust given there assumes a full nozzle.")
    mass = engine_mass(d, dims, at, pc, g["gamma"], jacket, wall, cycle, known)
    warnings += dims["warnings"] + (jacket["warnings"] if jacket else [])
    warnings += [w for w in base.warnings if w not in warnings]
    chamber_out = {k: v for k, v in dims.items() if k not in ("warnings", "contour")}
    chamber_out.update(lstar_source="entered" if ch_in.get("lstar_m") else ls["source"], lstar_range_m=ls["range"], lstar_note=ls["note"], contraction_source="entered" if ch_in.get("contraction_ratio") else chamber.CONTRACTION_SOURCE, residence_s=stay)
    cooling_out = {"kind": cool.get("kind") or "none", "material": wall_id, "jacket": curves(jacket, JACKET_CURVES), "flux": curves(flux, FLUX_CURVES), "film": None}
    if layer:
        cooling_out["film"] = {**layer.as_dict(), "mdot_kg_s": film_flow, "fuel_share": film_flow / mf, "core_of": core_of, "isp_vac_without_s": performance.delivered(base.at(pc, of), pc, eta_c, eta_n, pa)["isp_vac_s"], "isp_vac_s": perf["isp_vac_s"], "loss_note": "greatest loss: the film never mixes with the core"}
    return {"propellant": {"oxidizer": so, "fuel": sf, "model": model, "thermo": base.source, "thermo_kind": base.kind},
            "operating": {"pc_Pa": pc, "of": of, "eps": base.eps, "ambient_p_Pa": pa, "target": dict(tg)},
            "performance": {"pc_Pa": pc, "of": of, "eps": base.eps, **perf, **{k: g[k] for k in ("tc_K", "molar_mass_kg_mol", "gamma", "pe_Pa", "te_K", "mach_exit", "gamma_exit", "sound_speed_m_s")}, **size, "cstar_efficiency": eta_c, "nozzle_efficiency": eta_n, "efficiency_source": "entered" if eff.get("cstar") and eff.get("nozzle") else performance.EFFICIENCY_SOURCE,
                            "expansion": performance.expansion(g["pe_Pa"], pa), "pe_over_pa": g["pe_Pa"] / pa if pa > 0 else None},
            "engine": whole, "chamber": chamber_out, "contour": contour, "injector": {**face, "fuel_T_K": T_inj}, "feed": {"kind": "pump_fed" if pump_fed else "pressure_fed", "supply_Pa": supply, **budgets}, "coupled": coupled, "cooling": cooling_out, "cycle": cycle, **store,
            "stability": steady, "separation": {"ambient_p_Pa": pa, "pe_Pa": g["pe_Pa"], "mach_exit": g["mach_exit"], "criteria": criteria, "label": separation.LABEL}, "dry_mass": mass, "effects_left_out": list(EFFECTS_LEFT_OUT), "warnings": warnings,
            "solver": {"passes": n, "settled": settled, "seconds": time.perf_counter() - t0}, "_known": known}


JACKET_CURVES = ("x_m", "r_m", "wall_hot_K", "wall_cold_K", "coolant_K", "coolant_Pa", "coolant_velocity_m_s", "q_W_m2", "h_coolant_W_m2K", "adiabatic_wall_K", "gas_T_K", "gas_p_Pa", "film_effectiveness")
FLUX_CURVES = ("x_m", "r_m", "q_W_m2", "adiabatic_wall_K", "gas_T_K", "gas_p_Pa", "film_effectiveness")


def curves(part: Mapping[str, Any] | None, keys: tuple[str, ...]) -> dict[str, Any] | None:
    """The stations of a jacket or of the heat flux as columns along the wall, x rising."""
    if part is None:
        return None
    rows = sorted(part["rows"], key=lambda r: r["x_m"])
    return {**{k: v for k, v in part.items() if k != "rows"}, "curves": {k: [r[k] for r in rows] for k in keys}}


def _drive(known: Mapping[str, Any], c: Mapping[str, Any]) -> Any:
    g = c.get("drive_gas")
    return cycles.IdealGas(g["cp_J_kgK"], g["gamma"]) if g else list(known["_drive_gas"].values())[-1]["gas"]


def _inlet(tk: Mapping[str, Any], s: Mapping[str, Any], name: str) -> float:
    return float(tk.get(f"{name}_Pa") or (s["vapor_pressure_Pa"] or 0.0) + INLET_MARGIN)


def coolant_density(f: Any, T: float, p: float) -> float:
    return f.tp(T, p).rho


def density_at(pid: str, state: Mapping[str, Any], T: float, p: float) -> float:
    """Density at the injector of a fuel that a jacket has warmed. A stand-in fluid (kerosene) gives only the change."""
    f = library.fluid(pid)
    if f is None or abs(T - state["T_K"]) < 1e-9:
        return state["density_kg_m3"]
    if library.record(pid).get("coolant_note") or state["source"] == "entered":
        return state["density_kg_m3"] * f.tp(T, p).rho / f.tp(state["T_K"], p).rho
    return f.tp(T, p).rho


def settle(gas: Any, eta_c: float, eta_n: float, at: float, supply: Mapping[str, float], budgets: Mapping[str, Any], pc: float, of: float, pa: float, note: str) -> dict[str, Any]:
    """LIQ-03 with the performance at the point found and the pressure of every part at its flow."""
    a = feed.coupled(gas, eta_c, at, supply, {s: budgets[s]["resistance"] for s in STREAMS}, pc, of)
    a.update(supply_Pa=dict(supply), held=note)
    if a["converged"]:
        p = performance.delivered(gas.at(a["pc_Pa"], a["of"]), a["pc_Pa"], eta_c, eta_n, pa)
        a.update(isp_vac_s=p["isp_vac_s"], isp_s=p["isp_s"], thrust_vac_N=p["cf_vac"] * a["pc_Pa"] * at, thrust_N=p["cf"] * a["pc_Pa"] * at, pc_design_Pa=pc, of_design=of)
        a["pressure_chain"] = {s: [{"id": "chamber", "title": "Chamber pressure", "dp_Pa": a["pc_Pa"]}] + [{"id": i["id"], "title": i["title"], "dp_Pa": i["dp_Pa"] * (a[f"mdot_{s}_kg_s"] / budgets[s]["mdot_kg_s"]) ** 2} for i in budgets[s]["items"][1:]] for s in STREAMS}
    return a


def tanks_and_gas(d: Mapping[str, Any], whole: Mapping[str, float], so: Mapping[str, Any], sf: Mapping[str, Any], tank_p: Mapping[str, float], warnings: list[str]) -> dict[str, Any]:
    """LIQ-10, STR-03, LIQ-06: what the burn needs, the tanks around it and the gas that empties them."""
    tk = d.get("tanks") or {}
    tb = tk.get("burn_time_s")
    if not tb:
        return {"tanks": None, "pressurant": None}
    mat = tank_material(tk.get("material") or TANK_DEFAULT, tk)
    residual = float(tk["residual_fraction"]) if tk.get("residual_fraction") is not None else 0.02
    rows, displaced, ullage = {}, {}, {}
    for s, x in (("oxidizer", so), ("fuel", sf)):
        used = whole[f"mdot_{s}_kg_s"] * tb
        load = used * (1.0 + residual)
        v = tanks.volume(load, x["density_kg_m3"], tk.get("ullage_fraction"))
        meop = tanks.MEOP_OVER_TANK * tank_p[s]
        rows[s] = {"used_kg": used, "residual_kg": load - used, "loaded_kg": load, "density_kg_m3": x["density_kg_m3"], "pressure_Pa": tank_p[s], **v,
                   **tanks.vessel(v["volume_m3"], meop, tk.get("shape") or "cylinder", tk.get("radius_m"), mat["strength"], mat["density"], tk.get("safety_factor") or tanks.SAFETY_FACTOR, tk.get("wall_m"))}
        displaced[s], ullage[s] = used / x["density_kg_m3"], v["ullage_m3"]
        if x["vapor_pressure_Pa"] and tank_p[s] < x["vapor_pressure_Pa"]:
            warnings.append(f"The {s} tank at {tank_p[s] / 1e5:.3g} bar is below the vapour pressure of {x['id']} ({x['vapor_pressure_Pa'] / 1e5:.3g} bar at {x['T_K']:.0f} K): it boils.")
        if not rows[s]["thin_wall"]:
            warnings.append(f"The wall of the {s} tank is thicker than a tenth of its radius: the thin-wall formula no longer holds.")
        if rows[s]["state"] == "bad":
            warnings.append(f"The {s} tank's wall of {rows[s]['wall_m'] * 1e3:.2f} mm reaches a safety factor of {rows[s]['safety_factor_reached']:.2f}, wanted {rows[s]['safety_factor']:g}.")
    gas = None
    if (d.get("pressurant") or {}).get("mode") != "none":
        gas = tanks.pressurise({**(d.get("pressurant") or {}), "strength": mat["strength"], "density": mat["density"], "safety_factor": tk.get("safety_factor") or tanks.SAFETY_FACTOR}, tank_p, displaced, ullage)
    return {"tanks": {"burn_time_s": tb, "residual_fraction": residual, "material": mat, **rows, "mass_kg": sum(rows[s]["mass_kg"] for s in rows), "label": "screening"}, "pressurant": gas}


def engine_mass(d: Mapping[str, Any], dims: Mapping[str, Any], at: float, pc: float, gamma: float, jacket: Mapping[str, Any] | None, wall: Mapping[str, Any], cycle: Mapping[str, Any] | None, known: Mapping[str, Any]) -> dict[str, Any]:
    """LIQ-16."""
    ms, cool = d.get("mass") or {}, d.get("cooling") or {}
    shell = shell_material(ms.get("shell_material") or SHELL_DEFAULT)
    jk = None
    if jacket:
        g = jacket["geometry"]
        jk = {"wall_m": g["wall_m"], "height_m": g["height_m"], "rib_share": g["rib_m"] / (g["rib_m"] + g["width_throat_m"]), "liner_density_kg_m3": wall["density_kg_m3"], "x_from_m": g["x_from_m"], "x_to_m": g["x_to_m"], "pressure_Pa": jacket["inlet"]["p_Pa"]}
    ab = {**drymass.ABLATIVE, **(cool.get("ablative") or {})} if cool.get("kind") == "ablative" else None
    pumps = electric = None
    if cycle:
        vap = {s: library.feed_state(known[s]["id"], known[s]["T"])["vapor_pressure_Pa"] for s in STREAMS}
        pumps = drymass.turbopumps(cycle["pumps"], vap, {s: ms[f"{s}_pump_speed_rad_s"] for s in STREAMS if ms.get(f"{s}_pump_speed_rad_s")})
        if cycle["cycle"] == "electric_pump":
            electric = {"battery_mass_kg": cycle["battery_mass_kg"], "motor_mass_kg": cycle["motor_mass_kg"]}
    out = drymass.estimate(dims["contour"], wall_pressure(dims["contour"], at, pc, gamma), pc, dims["chamber_diameter_m"], shell, jacket=jk, ablative=ab, pumps=pumps, electric=electric, accessories=ms["accessories_share"] if ms.get("accessories_share") is not None else drymass.ACCESSORIES)
    return {**out, "shell_material": shell["name"], "turbopumps": pumps, "turbopump_source": library.data()["turbopump_mass"]["source"] if pumps else None}
