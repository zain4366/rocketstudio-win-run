"""LIQ-17: which pump cycle can feed this engine. Screening: not turbomachinery design.

Pump     head H = isentropic rise of enthalpy / g0 (real fluid), else dp / (rho g0)          P = mdot g0 H / eta
Turbine  work w = eta (h_in - h_isentropic at the outlet): real gas for a heated fuel, constant heat capacity for burnt gas          P = eta_m mdot w
Balance  turbines = pumps, solved for what the cycle leaves open:
    gas generator      its flow; the exhaust goes overboard and costs specific impulse
    expander           the turbine's inlet pressure; the whole fuel flow, heated by the jacket, drives it and burns after it
    expander, bleed    the flow of heated fuel that drives the turbine and goes overboard
    staged combustion  the turbine's inlet pressure; one propellant burns with a little of the other, drives the turbine and burns again
    electric pump      the battery: energy for the burn, or power, whichever weighs more
A cycle without a balance is refused, with the greatest chamber pressure that has one. No shape of a pump or turbine anywhere (LIQ-09).
"""

from __future__ import annotations

import math
from typing import Any, Callable, Mapping, Sequence

from ..propellants import ideal
from .library import G0, R_U, Fluid, LiquidError, data, drive_gas_kerosene

LABEL = "screening: not turbomachinery design"
CYCLES = {"gas_generator": "Gas generator", "expander": "Expander (closed)", "expander_bleed": "Expander (bleed)", "staged_combustion": "Staged combustion", "electric_pump": "Electric pump"}
# own starting values, between the small pumps of the RL10 (0.57 to 0.64, TM-107318) and the large ones of the J-2 and the F-1 (0.73 to 0.80, SP-8107)
PUMP_EFFICIENCY, TURBINE_EFFICIENCY, MECHANICAL_EFFICIENCY = 0.65, 0.60, 0.98
ELECTRIC_EFFICIENCY = 0.90                       # motor and inverter together: own starting value
TURBINE_INLET_K = {"fuel_rich": 920.0, "oxidizer_rich": 750.0}      # fuel rich: the J-2 and several others of SP-8081, Table I; oxidizer rich: own value
PRESSURE_RATIO = 15.0                            # across a turbine that exhausts overboard: the J-2 18, the F-1 16 (SP-8107)
EXHAUST_AREA_RATIO, EXHAUST_EFFICIENCY = 4.0, 0.95
KEROSENE_GENERATOR_OF = 0.4                      # own value for the split of the tanks only: SP-8110's table does not print the mixture ratio
PREBURNER_DROP = 0.15                            # injector of the preburner over its pressure


class IdealGas:
    """Burnt gas of constant heat capacity."""

    def __init__(self, cp: float, gamma: float, R: float | None = None):
        self.cp, self.gamma, self.R = cp, gamma, R or cp * (gamma - 1.0) / gamma

    def expand(self, T: float, p1: float, p2: float, eta: float) -> tuple[float, float]:
        """Work per kilogram and exit temperature."""
        w = eta * self.cp * T * (1.0 - (p2 / p1) ** ((self.gamma - 1.0) / self.gamma))
        return w, T - w / self.cp

    def exhaust(self, T: float) -> tuple[float, float]:
        return R_U / self.R, self.gamma


class RealGas:
    """A propellant heated in the jacket."""

    def __init__(self, fluid: Fluid):
        self.f = fluid

    def expand(self, T: float, p1: float, p2: float, eta: float) -> tuple[float, float]:
        a = self.f.tp(T, p1)
        w = eta * (a.h - self.f.ps(p2, a.s).h)
        return w, self.f.hp(a.h - w, p2).T

    def exhaust(self, T: float) -> tuple[float, float]:
        M, cp = self.f.ideal_gas(T)
        return M, cp / (cp - R_U / M)


def drive_gas(oxidizer: str, fuel: str, T: float, p: float, side: str = "fuel_rich") -> dict[str, Any]:
    """The gas of a generator or preburner that leaves at T: CEA at the mixture ratio that gives T, or NASA SP-8110's table for fuel-rich kerosene and oxygen."""
    from ..propellants import sources
    from ..thermo.api import ThermoError, equilibrium
    from .library import propellants
    if side == "fuel_rich" and [oxidizer.replace("GOX", "LOX"), fuel] == data()["drive_gas_kerosene"]["pair"]:
        g = drive_gas_kerosene(T)
        return {"gas": IdealGas(g["cp_J_kgK"], g["gamma"], g["R_J_kgK"]), "of": KEROSENE_GENERATOR_OF, "source": data()["sources"]["sp8110"], "warnings": [] if g["inside_table"] else [f"{T:.0f} K is outside the drive gas table of SP-8110 (866 to 1,200 K): its end value is used."],
                "cp_J_kgK": g["cp_J_kgK"], "gamma": g["gamma"], "R_J_kgK": g["R_J_kgK"]}
    ex = sources.expand(propellants(oxidizer, fuel))

    def state(of: float) -> Any:
        rows = [(r[0], r[1] * w, r[2]) for role, w in (("fuel", 1.0 / (1.0 + of)), ("oxidizer", of / (1.0 + of))) if w > 0 for r in ex[role]]
        for shift in (0.0, 1e-3, -1e-3, 5e-3, -5e-3):      # CEA fails to settle at single points where soot or water appears
            try:
                return equilibrium("HP", rows, p * (1.0 + shift)).state
            except ThermoError as exc:
                if exc.code != "NOT_CONVERGED":
                    raise LiquidError(exc.code, exc.message, why=exc.why, field="cycle") from None
        raise LiquidError("NO_DRIVE_GAS", f"no equilibrium for the drive gas at a mixture ratio of {of:.3g}", fix="enter the drive gas (cp, gamma, mixture ratio)", field="cycle.drive_gas")
    # from almost pure propellant towards stoichiometric until the gas is hot enough; nearly pure cold propellant has no equilibrium in CEA's range, and is skipped
    of, step, lo, hi = (1e-3, 1.35, None, None) if side == "fuel_rich" else (1e3, 1.0 / 1.35, None, None)
    for _ in range(60):
        try:
            t = state(of).T
        except LiquidError as exc:
            if exc.code != "NO_DRIVE_GAS":
                raise
            t = None
        if t is not None and t >= T:
            hi = of
            break
        lo = of if t is not None else lo
        of *= step
    if hi is None:
        raise LiquidError("NO_DRIVE_GAS", f"no mixture ratio on this side gives {T:.0f} K", field="cycle.turbine_inlet_K")
    if lo is None:
        raise LiquidError("NO_DRIVE_GAS", f"even almost pure {fuel if side == 'fuel_rich' else oxidizer} leaves the generator at {t:.0f} K, hotter than the {T:.0f} K asked for", why="this propellant decomposes and gives heat by itself", fix=f"a turbine inlet temperature above {t:.0f} K, or an entered drive gas", field="cycle.turbine_inlet_K")
    for _ in range(60):
        mid = math.sqrt(lo * hi)
        s = state(mid)
        if abs(s.T - T) < 1e-6 * T or abs(hi / lo - 1.0) < 1e-10:
            break
        lo, hi = (mid, hi) if s.T < T else (lo, mid)
    R = R_U / s.M
    return {"gas": IdealGas(s.cp_fr, s.cp_fr / (s.cp_fr - R), R), "of": mid, "source": "NASA CEA equilibrium, frozen heat capacity", "warnings": [], "cp_J_kgK": s.cp_fr, "gamma": s.cp_fr / (s.cp_fr - R), "R_J_kgK": R}


# ----------------------------------------------------------------------------- pumps and turbines

def pump(name: str, stream: str, mdot: float, rho: float, p1: float, p2: float, eta: float, fluid: Fluid | None = None, T: float | None = None) -> dict[str, Any]:
    if not p2 > p1:
        raise LiquidError("PUMP_WITHOUT_RISE", f"the {name.lower()} has nothing to do: {p1 / 1e5:.4g} bar in, {p2 / 1e5:.4g} bar out", fix="check the inlet pressure", field="cycle")
    if fluid is not None and T is not None:
        a = fluid.tp(T, p1)
        work = fluid.ps(p2, a.s).h - a.h
        rho = a.rho
        T2 = fluid.hp(a.h + work / eta, p2).T
    else:
        work, T2 = (p2 - p1) / rho, None
    head = work / G0
    q = mdot / rho
    return {"name": name, "stream": stream, "density_kg_m3": rho, "inlet_Pa": p1, "discharge_Pa": p2, "head_m": head, "mdot_kg_s": mdot, "volume_flow_m3_s": q, "efficiency": eta, "power_W": rho * G0 * head * q / eta, "exit_K": T2}


def turbine(name: str, gas: Any, mdot: float, T: float, p1: float, p2: float, eta: float) -> dict[str, Any]:
    w, T2 = gas.expand(T, p1, p2, eta)
    return {"name": name, "mdot_kg_s": mdot, "work_J_kg": w, "inlet_K": T, "inlet_Pa": p1, "outlet_Pa": p2, "outlet_K": T2, "pressure_ratio": p1 / p2, "efficiency": eta, "power_W": mdot * w}


def _bisect(f: Callable[[float], float], a: float, b: float, tol: float = 1e-12) -> float:
    fa = f(a)
    for _ in range(200):
        m = 0.5 * (a + b)
        fm = f(m)
        if fm == 0 or abs(b - a) <= tol * abs(b):
            break
        if (fm > 0) == (fa > 0):
            a, fa = m, fm
        else:
            b = m
    return 0.5 * (a + b)


def overboard(gas: Any, T: float, p: float, ambient: float = 0.0, area_ratio: float = EXHAUST_AREA_RATIO) -> tuple[float, float]:
    """Specific impulse of a turbine's exhaust through a small nozzle: in vacuum, and at the ambient pressure (never below zero)."""
    M, g = gas.exhaust(T)
    cs, n = ideal.cstar(T, M, g), ideal.nozzle(g, p, eps=area_ratio)
    vac = EXHAUST_EFFICIENCY * cs * n["Cf_vac"] / G0
    return vac, max(vac - cs * ambient / p * area_ratio / G0, 0.0)


def _answer(cycle: str, pumps: list[dict], turbines: list[dict], eta_m: float, drag: float = 0.0, **more: Any) -> dict[str, Any]:
    need = sum(p["power_W"] for p in pumps) + drag
    got = eta_m * sum(t["power_W"] for t in turbines)
    return {"cycle": cycle, "title": CYCLES[cycle], "label": LABEL, "pumps": pumps, "turbines": turbines, "mechanical_efficiency": eta_m, "pump_power_W": need, "drag_W": drag, "balance_rel": got / need - 1.0 if turbines else 0.0, "warnings": [], **more}


def _pumps(e: Mapping[str, Any], ox: float, fu: float, p_ox: float, p_fuel: float) -> list[dict]:
    """The two main pumps. e: the engine, see `solve`."""
    return [pump("Oxidizer pump", "oxidizer", ox, e["rho_oxidizer"], e["inlet_oxidizer_Pa"], p_ox, e["eta_pump_oxidizer"], e.get("fluid_oxidizer"), e.get("T_oxidizer")),
            pump("Fuel pump", "fuel", fu, e["rho_fuel"], e["inlet_fuel_Pa"], p_fuel, e["eta_pump_fuel"], e.get("fluid_fuel"), e.get("T_fuel"))]


def gas_generator(e: Mapping[str, Any], gas: Mapping[str, Any], T: float, p1: float, p2: float, eta_t: Any, arrangement: str = "one_turbine", basis: str = "chamber") -> dict[str, Any]:
    """`basis`: whether the engine's flows are those of the chamber (the generator's come on top) or of the whole engine. `eta_t`: one efficiency, or {"fuel", "oxidizer"} for two turbines in series."""
    if not p1 > p2:
        raise LiquidError("NO_TURBINE_DROP", f"the generator at {p1 / 1e5:.4g} bar cannot drive a turbine that exhausts at {p2 / 1e5:.4g} bar", why="a turbine lives on the pressure it takes away", fix="a higher chamber pressure, a higher generator pressure or a lower exhaust pressure", field="cycle.exhaust_Pa")
    of, g, eta_m = gas["of"], gas["gas"], e["eta_mechanical"]

    def pumps_for(m: float) -> list[dict]:
        more = m if basis == "chamber" else 0.0
        return _pumps(e, e["mdot_oxidizer"] + more * of / (1.0 + of), e["mdot_fuel"] + more / (1.0 + of), e["discharge_oxidizer_Pa"], e["discharge_fuel_Pa"])

    def turbines_for(m: float, pumps: list[dict]) -> tuple[list[dict], float]:
        if arrangement == "one_turbine":
            eta = eta_t["fuel"] if isinstance(eta_t, Mapping) else eta_t
            t = turbine("Turbine", g, m, T, p1, p2, eta)
            return [t], eta_m * t["power_W"] - sum(p["power_W"] for p in pumps)
        # two in series: each takes the pressure ratio its pump needs; the generator's flow is right when nothing is left over
        out, Ti, pi = [], T, p1
        for name, p in (("fuel", pumps[1]), ("oxidizer", pumps[0])):
            eta = eta_t[name] if isinstance(eta_t, Mapping) else eta_t
            w = p["power_W"] / (eta_m * m)
            x = 1.0 - w / (eta * g.cp * Ti)
            if x <= 0:
                return [], -1.0
            po = pi * x ** (g.gamma / (g.gamma - 1.0))
            t = turbine(f"{name.capitalize()} turbine", g, m, Ti, pi, po, eta)
            out.append(t)
            Ti, pi = t["outlet_K"], po
        return out, pi - p2

    def left(m: float) -> float:
        p = pumps_for(m)
        return turbines_for(m, p)[1]
    top = e["mdot_oxidizer"] + e["mdot_fuel"]
    if left(top) < 0:
        raise LiquidError("NO_BALANCE", "the gas generator would need more propellant than the chamber", fix="a lower chamber pressure, a hotter or higher-pressure generator, or better pumps", field="cycle")
    m = _bisect(left, 1e-9 * top, top)
    pumps = pumps_for(m)
    turbines, _ = turbines_for(m, pumps)
    vac, amb = overboard(g, turbines[-1]["outlet_K"], p2, e.get("ambient_Pa", 0.0))
    main = top if basis == "chamber" else top - m
    whole = main + m
    return _answer("gas_generator", pumps, turbines, eta_m, generator={"mdot_kg_s": m, "of": of, "temperature_K": T, "pressure_Pa": p1, "exhaust_Pa": p2, "source": gas["source"]}, arrangement=arrangement, overboard_kg_s=m, overboard_share=m / whole, exhaust_isp_vac_s=vac,
                   mdot_oxidizer_kg_s=pumps[0]["mdot_kg_s"], mdot_fuel_kg_s=pumps[1]["mdot_kg_s"], isp_vac_s=(main * e["isp_vac_s"] + m * vac) / whole, isp_s=(main * e["isp_s"] + m * amb) / whole, isp_loss_s=m * (e["isp_vac_s"] - vac) / whole)


def expander(e: Mapping[str, Any], gas: Any, T: float, exit_Pa: float, losses_Pa: float, eta_t: float, turbine_share: float = 1.0, stages: Sequence[Mapping[str, Any]] | None = None, drag_W: float = 0.0, heat_W: float | None = None) -> dict[str, Any]:
    """The closed expander. `exit_Pa`: behind the turbine (chamber, injector and line); `losses_Pa`: from the fuel pump to the turbine (valve, line, jacket). `heat_W` instead of T: what the jacket gives the
    fuel after the pump's own work. `stages`: fuel pump stages with efficiency, flow share and discharge pressure (the last one open)."""
    st = list(stages or [{"efficiency": e["eta_pump_fuel"], "share": 1.0}])
    eta_m = e["eta_mechanical"]

    def run(p1: float) -> tuple[list[dict], dict]:
        pumps = [pump("Oxidizer pump", "oxidizer", e["mdot_oxidizer"], e["rho_oxidizer"], e["inlet_oxidizer_Pa"], e["discharge_oxidizer_Pa"], e["eta_pump_oxidizer"], e.get("fluid_oxidizer"), e.get("T_oxidizer"))]
        pi, Ti, heat = e["inlet_fuel_Pa"], e.get("T_fuel"), 0.0
        for i, s in enumerate(st):
            last = i == len(st) - 1
            p = pump("Fuel pump" if len(st) == 1 else f"Fuel pump, stage {i + 1}", "fuel", e["mdot_fuel"] * s["share"], e["rho_fuel"], pi, p1 + losses_Pa if last else s["discharge_Pa"], s["efficiency"], e.get("fluid_fuel"), Ti)
            pumps.append(p)
            pi, Ti = p["discharge_Pa"], p["exit_K"]
        T1 = T
        if heat_W is not None:
            f = e["fluid_fuel"]
            T1 = f.hp(f.tp(Ti, pi).h + heat_W / (e["mdot_fuel"] * turbine_share), p1).T
        return pumps, turbine("Turbine", gas, e["mdot_fuel"] * turbine_share, T1, p1, exit_Pa, eta_t)

    def left(p1: float) -> float:
        try:
            pumps, t = run(p1)
        except LiquidError as exc:
            if exc.code in ("PUMP_WITHOUT_RISE", "FLUID_STATE"):
                return -math.inf
            raise
        return eta_m * t["power_W"] - sum(p["power_W"] for p in pumps) - drag_W
    # turbine less pumps rises from below zero to one maximum and falls again: the smaller of its two roots is the engine
    a, b = exit_Pa * (1.0 + 1e-9), 12.0 * exit_Pa
    gr = 0.5 * (math.sqrt(5.0) - 1.0)
    c, d = b - gr * (b - a), a + gr * (b - a)
    fc, fd = left(c), left(d)
    for _ in range(60):
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - gr * (b - a)
            fc = left(c)
        else:
            a, c, fc = c, d, fd
            d = a + gr * (b - a)
            fd = left(d)
        if b - a < 1e-5 * b:
            break
    best = 0.5 * (a + b)
    if left(best) <= 0:
        raise LiquidError("NO_BALANCE", "the heated fuel does not carry enough energy to drive the pumps at this chamber pressure", why=f"even at the best turbine pressure ratio ({best / exit_Pa:.2f}) the turbine gives {-left(best) / 1e3:.4g} kW less than the pumps need", fix="a lower chamber pressure, a hotter jacket (longer chamber), or another cycle", field="cycle")
    p1 = _bisect(left, exit_Pa * (1.0 + 1e-9), best)
    pumps, t = run(p1)
    return _answer("expander", pumps, [t], eta_m, drag_W, overboard_kg_s=0.0, overboard_share=0.0, mdot_oxidizer_kg_s=e["mdot_oxidizer"], mdot_fuel_kg_s=e["mdot_fuel"], isp_vac_s=e["isp_vac_s"], isp_s=e["isp_s"], isp_loss_s=0.0, turbine_inlet_Pa=p1, best_pressure_ratio=best / exit_Pa)


def expander_bleed(e: Mapping[str, Any], gas: Any, T: float, p1: float, p2: float, eta_t: float) -> dict[str, Any]:
    if not p1 > p2:
        raise LiquidError("NO_TURBINE_DROP", f"heated fuel at {p1 / 1e5:.4g} bar cannot drive a turbine that exhausts at {p2 / 1e5:.4g} bar", fix="a higher chamber pressure or a lower exhaust pressure", field="cycle.exhaust_Pa")
    eta_m = e["eta_mechanical"]

    def run(m: float) -> tuple[list[dict], dict]:
        return _pumps(e, e["mdot_oxidizer"], e["mdot_fuel"] + m, e["discharge_oxidizer_Pa"], e["discharge_fuel_Pa"]), turbine("Turbine", gas, m, T, p1, p2, eta_t)

    def left(m: float) -> float:
        pumps, t = run(m)
        return eta_m * t["power_W"] - sum(p["power_W"] for p in pumps)
    top = e["mdot_fuel"]
    if left(top) < 0:
        raise LiquidError("NO_BALANCE", "the turbine would need more heated fuel than the chamber burns", fix="a lower chamber pressure, a hotter jacket, or another cycle", field="cycle")
    m = _bisect(left, 1e-9 * top, top)
    pumps, t = run(m)
    main = e["mdot_oxidizer"] + e["mdot_fuel"]
    vac, amb = overboard(gas, t["outlet_K"], p2, e.get("ambient_Pa", 0.0))
    return _answer("expander_bleed", pumps, [t], eta_m, overboard_kg_s=m, overboard_share=m / (main + m), exhaust_isp_vac_s=vac, mdot_oxidizer_kg_s=e["mdot_oxidizer"], mdot_fuel_kg_s=e["mdot_fuel"] + m, isp_vac_s=(main * e["isp_vac_s"] + m * vac) / (main + m),
                   isp_s=(main * e["isp_s"] + m * amb) / (main + m), isp_loss_s=m * (e["isp_vac_s"] - vac) / (main + m), turbine_inlet_Pa=p1)


def staged_combustion(e: Mapping[str, Any], gas: Mapping[str, Any], T: float, exit_Pa: float, losses_Pa: float, eta_t: float, side: str = "fuel_rich") -> dict[str, Any]:
    """All of one propellant and a little of the other burn in the preburner. `losses_Pa`: from the pump of the full stream to the preburner's injector (valve, line, jacket)."""
    of, g, eta_m = gas["of"], gas["gas"], e["eta_mechanical"]
    fuel_rich = side == "fuel_rich"
    full, little = (e["mdot_fuel"], e["mdot_fuel"] * of) if fuel_rich else (e["mdot_oxidizer"], e["mdot_oxidizer"] / of)
    if little >= (e["mdot_oxidizer"] if fuel_rich else e["mdot_fuel"]):
        raise LiquidError("NO_BALANCE", "the preburner would take all of the other propellant", fix="a cooler turbine inlet", field="cycle.turbine_inlet_K")

    def run(p1: float) -> tuple[list[dict], dict]:
        head = p1 * (1.0 + PREBURNER_DROP)
        if fuel_rich:
            pumps = _pumps(e, e["mdot_oxidizer"], e["mdot_fuel"], e["discharge_oxidizer_Pa"], head + losses_Pa)
            a, rho, eta, name = e["discharge_oxidizer_Pa"], e["rho_oxidizer"], e["eta_pump_oxidizer"], "Preburner oxidizer pump"
        else:
            pumps = _pumps(e, e["mdot_oxidizer"], e["mdot_fuel"], head + losses_Pa, e["discharge_fuel_Pa"])
            a, rho, eta, name = e["discharge_fuel_Pa"], e["rho_fuel"], e["eta_pump_fuel"], "Preburner fuel pump"
        if head > a:
            pumps.append(pump(name, "oxidizer" if fuel_rich else "fuel", little, rho, a, head, eta))
        return pumps, turbine("Turbine", g, full + little, T, p1, exit_Pa, eta_t)

    def left(p1: float) -> float:
        try:
            pumps, t = run(p1)
        except LiquidError as exc:
            if exc.code in ("PUMP_WITHOUT_RISE", "FLUID_STATE"):
                return -math.inf
            raise
        return eta_m * t["power_W"] - sum(p["power_W"] for p in pumps)
    grid = [exit_Pa * (1.0 + 0.02 * 1.12 ** i) for i in range(60)]
    values = [left(p) for p in grid]
    k = next((i for i, v in enumerate(values) if v > 0), None)
    if k is None:
        best = grid[max(range(len(grid)), key=values.__getitem__)]
        raise LiquidError("NO_BALANCE", "the preburner gas does not carry enough energy to drive the pumps at this chamber pressure", why=f"even at the best turbine pressure ratio ({best / exit_Pa:.2f}) the turbine gives less than the pumps need", fix="a lower chamber pressure, a hotter turbine inlet, better pumps, or another cycle", field="cycle")
    p1 = _bisect(left, exit_Pa * (1.0 + 1e-9) if k == 0 else grid[k - 1], grid[k])
    pumps, t = run(p1)
    return _answer("staged_combustion", pumps, [t], eta_m, generator={"mdot_kg_s": full + little, "of": of, "temperature_K": T, "pressure_Pa": p1, "exhaust_Pa": exit_Pa, "source": gas["source"], "side": side}, overboard_kg_s=0.0, overboard_share=0.0, mdot_oxidizer_kg_s=e["mdot_oxidizer"],
                   mdot_fuel_kg_s=e["mdot_fuel"], isp_vac_s=e["isp_vac_s"], isp_s=e["isp_s"], isp_loss_s=0.0, turbine_inlet_Pa=p1)


def electric_pump(e: Mapping[str, Any], burn_time: float, electric_efficiency: float = ELECTRIC_EFFICIENCY, specific_energy: float | None = None, specific_power: float | None = None, motor_specific_power: float | None = None) -> dict[str, Any]:
    if not burn_time > 0:
        raise LiquidError("MISSING_FIELD", "an electric pump needs the burn time: it sizes the battery", field="tanks.burn_time_s")
    d = data()["batteries"]
    se, sp, mp = specific_energy or d["specific_energy_J_kg"], specific_power or d["specific_power_W_kg"], motor_specific_power or d["motor_specific_power_W_kg"]
    pumps = _pumps(e, e["mdot_oxidizer"], e["mdot_fuel"], e["discharge_oxidizer_Pa"], e["discharge_fuel_Pa"])
    need = sum(p["power_W"] for p in pumps)
    drawn = need / electric_efficiency
    by_energy, by_power = drawn * burn_time / se, drawn / sp
    out = _answer("electric_pump", pumps, [], 1.0, overboard_kg_s=0.0, overboard_share=0.0, mdot_oxidizer_kg_s=e["mdot_oxidizer"], mdot_fuel_kg_s=e["mdot_fuel"], isp_vac_s=e["isp_vac_s"], isp_s=e["isp_s"], isp_loss_s=0.0, battery_power_W=drawn, battery_energy_J=drawn * burn_time,
                  battery_mass_kg=max(by_energy, by_power), battery_set_by="energy" if by_energy >= by_power else "power", motor_mass_kg=need / mp, electric_efficiency=electric_efficiency, specific_energy_J_kg=se, specific_power_W_kg=sp)
    return out


def greatest(solve_at: Callable[[float], Any], start: float, lowest: float = 0.02) -> float | None:
    """The greatest scale of the chamber pressure (1: as asked) at which the cycle still balances, or None."""
    def ok(x: float) -> bool:
        try:
            solve_at(x)
            return True
        except LiquidError as exc:
            if exc.code not in ("NO_BALANCE", "NO_TURBINE_DROP", "FLUID_STATE"):
                raise
            return False
    a = start
    if ok(a):
        b = a
        while ok(b):
            a, b = b, 1.5 * b
            if b > 50.0 * start:
                return a
    else:
        b = a
        while not ok(a):
            a, b = a / 1.5, a
            if a < lowest * start:
                return None
    for _ in range(40):
        m = 0.5 * (a + b)
        a, b = (m, b) if ok(m) else (a, m)
        if b / a - 1.0 < 1e-7:
            break
    return a
