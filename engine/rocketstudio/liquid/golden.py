"""QA-01 runners for the liquid validation cases (V-LIQ-*) and the measurement functions run_T26 uses (verify_T26).

  liquid_ascent_engine          V-LIQ-01  Apollo LM ascent engine
  liquid_constant_gamma_engine  V-LIQ-02  worked example of NASA SP-125
  liquid_tube_jacket            V-LIQ-03  RL10A-3-3A cooling jacket
  liquid_channel_station        V-LIQ-04  NASA Lewis channel-wall cylinder at its throat
  liquid_cycle_tables           V-LIQ-05  RL10 cycle table, MIT expander example
  liquid_cycle_engines          V-LIQ-06  RL10 test points, J-2, F-1
  liquid_stability_closed_forms V-LIQ-07  acoustic modes, chugging limit
"""

from __future__ import annotations

import math
from typing import Any, Callable, Mapping

import numpy as np

from . import cycles, heat, library, performance, stability, tanks

INCH, PSI = 0.0254, 6894.757293168361


def rl10_jacket(c: Mapping[str, Any], stations: int = 120) -> dict[str, Any]:
    """The jacket of V-LIQ-03 with the engine of the app: two rows of tubes, first the short ones to the nozzle's end, then the long ones back to the injector."""
    pr = library.propellants(c["oxidizer"], c["fuel"])
    eta = c["cstar_efficiency"]
    g = performance.Combustion(pr, eps=c["eps"]).at(c["pc_Pa"], c["of"])
    gas = heat.HotGas(pr, c["of"], c["pc_Pa"], g["tc_K"], eta * g["cstar_m_s"], eta)
    rt = c["throat_radius_in"] * INCH
    at = math.pi * rt * rt
    mdot_gas = c["pc_Pa"] * at / (eta * g["cstar_m_s"])
    fluid, wall, t = library.Fluid(c["coolant"]), library.wall(c["wall_material"]), c["wall_m"]
    xe, ze = [a * INCH for a, _ in c["gas_area_ratios"]], [math.copysign(math.sqrt(e - 1.0), a) for a, e in c["gas_area_ratios"]]
    # the crown of a tube closes the gap to its neighbours: an arc of this angle over the chord it spans
    arc = math.radians(c["crown_arc_deg"])
    exposed = 0.5 * arc / math.sin(0.5 * arc)
    overlap = c["overlap_from_in"] * INCH

    def paths(height: float, n: int) -> list[list[dict[str, float]]]:
        out = []
        for key, tubes, back in (("short_profile_in", c["short_tubes"], False), ("long_profile_in", c["long_tubes"], True)):
            rows = [[v * INCH for v in r] for r in c[key]]
            out.append(heat.tube_path(rows, t, lambda x: c["short_tubes"] + c["long_tubes"] if x > overlap else c["long_tubes"], tubes, back, n * (2 if back else 1), exposed, height))
        return out
    lo, hi = 0.2, 1.5                             # the tubes' height is read from a small figure; the coolant volume of the jacket is printed
    for _ in range(50):
        f = 0.5 * (lo + hi)
        lo, hi = (lo, f) if heat.tube_totals(paths(f, 200))[1] > c["coolant_volume_in3"] * INCH ** 3 else (f, hi)
    short, long_ = paths(f, stations)
    for s in short + long_:
        s["gas_r"] = rt * math.sqrt(1.0 + float(np.interp(s["x"], xe, ze)) ** 2)
    first = fluid.tp(c["coolant_in_K"], c["coolant_in_Pa"])
    mdot, rough = c["mdot_coolant_kg_s"], c["tube_roughness_in"] * INCH
    for _ in range(20):
        a = heat.march(gas, short, fluid, mdot, first.h, c["coolant_in_Pa"], wall, t, at, rough)
        b = heat.march(gas, long_, fluid, mdot, a["outlet"]["h0_J_kg"], a["outlet"]["p_Pa"], wall, t, at, rough)
        q = a["heat_into_coolant_W"] + b["heat_into_coolant_W"]
        if abs(q / mdot_gas - gas.returned) < 1e-6 * q / mdot_gas:
            break
        gas = gas.with_returned(q / mdot_gas)
    rows = a["rows"] + b["rows"]
    return {"coolant_rise_K": b["outlet"]["T_K"] - c["coolant_in_K"], "wall_max_K": max(r["wall_hot_K"] for r in rows), "flux_max_W_m2": max(r["q_W_m2"] for r in rows), "pressure_drop_Pa": c["coolant_in_Pa"] - b["outlet"]["p_Pa"],
            "fitted_factor": heat.BARTZ / 0.026, "heat_from_flux_W": a["heat_from_flux_W"] + b["heat_from_flux_W"], "heat_into_coolant_W": q, "tube_height_factor": f, "exposed_factor": exposed}


def lewis_cylinder(c: Mapping[str, Any]) -> dict[str, Any]:
    """The throat of V-LIQ-04: an annular passage, so the equation takes its hydraulic diameter."""
    pr = library.propellants(c["oxidizer"], c["fuel"])
    eta = c["cstar_efficiency"]
    g = performance.Combustion(pr, eps=4.0).at(c["pc_Pa"], c["of"])
    gas = heat.HotGas(pr, c["of"], c["pc_Pa"], g["tc_K"], eta * g["cstar_m_s"], eta)
    fluid, wall = library.Fluid(c["coolant"]), library.wall(c["wall_material"])
    ch = heat.channel(c["channel_width_m"], c["channel_height_m"], c["rib_m"])
    ch["hot_width"] = math.pi * c["inner_diameter_m"] / c["channels"]
    ch["G"] = c["mdot_coolant_kg_s"] / (c["channels"] * ch["area"])
    s = heat.station(gas, gas.at(1.0, True), c["inner_diameter_m"] - c["centerbody_diameter_m"], heat.Coolant(fluid), fluid.tp(c["coolant_K"], c["coolant_Pa"], True), ch, wall, c["wall_m"])
    return {"wall_K": s["wall_hot_K"], "flux_W_m2": s["q_W_m2"], "wall_cold_K": s["wall_cold_K"], "h_coolant_W_m2K": s["h_coolant_W_m2K"]}


def lm_ascent(c: Mapping[str, Any]) -> dict[str, float]:
    """V-LIQ-01: the engine from its thrust, chamber pressure, mixture ratio and area ratio, with the app's own default efficiencies; the tanks from the loads."""
    pr = library.propellants(c["oxidizer"], c["fuel"])
    d = performance.delivered(performance.Combustion(pr, eps=c["eps"]).at(c["pc_Pa"], c["of"]), c["pc_Pa"], performance.CSTAR_EFFICIENCY, performance.NOZZLE_EFFICIENCY, 0.0)
    s = performance.size("vacuum_thrust", c["thrust_vac_N"], d, c["pc_Pa"], c["of"])
    vo, vf = (tanks.volume(c[f"{k}_kg"], c[f"{k}_density_kg_m3"], ullage_m3=c["ullage_m3"]) for k in ("oxidizer", "fuel"))
    he = library.pressurant("helium")
    m = tanks.regulated_mass(he, vo["liquid_m3"] + vf["liquid_m3"], c["tank_Pa"], c["helium_Pa"], c["helium_end_Pa"], c["temperature_K"])
    return {"isp_vac_s": d["isp_vac_s"], "mdot_oxidizer_kg_s": s["mdot_oxidizer_kg_s"], "mdot_fuel_kg_s": s["mdot_fuel_kg_s"], "throat_area_m2": s["throat_area_m2"], "exit_diameter_m": s["throat_diameter_m"] * math.sqrt(c["eps"]), "oxidizer_tank_volume_m3": vo["volume_m3"],
            "fuel_tank_volume_m3": vf["volume_m3"], "helium_bottle_mass_kg": tanks.gas_in("helium", c["helium_bottle_m3"], c["helium_Pa"], c["temperature_K"]), "helium_isothermal_kg": m["isothermal_kg"], "helium_adiabatic_kg": m["adiabatic_kg"]}


def huzel_huang(c: Mapping[str, Any]) -> dict[str, float]:
    """V-LIQ-02: sample calculations (1-2) and (1-3) of NASA SP-125. The book gives its nozzle efficiency at sea level."""
    ideal_gas = performance.ConstantGas(c["tc_K"], c["molar_mass_kg_mol"], c["gamma"], c["eps"])
    pc, pa = c["pc_Pa"], c["ambient_Pa"]
    g = ideal_gas.at(pc, 0.0)
    d = performance.delivered(g, pc, c["cstar_actual_m_s"] / g["cstar_m_s"], c["cf_efficiency_sl"], pa, basis="ambient")
    at = c["mdot_kg_s"] * d["cstar_m_s"] / pc
    # the book's ideal impulse at sea level is that of the ideal c*
    return {"cstar_ideal_m_s": g["cstar_m_s"], "cstar_m_s": d["cstar_m_s"], "cf_ideal_sl": d["cf_ideal"], "cf_ideal_vac": d["cf_vac_ideal"], "cf_sl": d["cf"], "cf_vac": d["cf_vac"], "isp_ideal_sl_s": d["isp_ideal_s"], "isp_ideal_vac_s": d["isp_vac_ideal_s"], "isp_sl_s": d["isp_s"],
            "isp_vac_s": d["isp_vac_s"], "thrust_sl_N": d["cf"] * pc * at, "throat_area_m2": at, "exit_area_m2": at * c["eps"], "pe_Pa": g["pe_Pa"], "te_K": g["te_K"], "mach_exit": g["mach_exit"], "throat_p_Pa": g["pt_Pa"], "throat_t_K": g["tt_K"]}


# ----------------------------------------------------------------------------- pump cycles

def rl10_engine(c: Mapping[str, Any], mdot_ox: float, mdot_fuel: float, ox_discharge: float) -> dict[str, Any]:
    return {"mdot_oxidizer": mdot_ox, "mdot_fuel": mdot_fuel, "rho_oxidizer": 1100.0, "rho_fuel": 70.0, "inlet_oxidizer_Pa": c["oxidizer_inlet_Pa"], "inlet_fuel_Pa": c["fuel_inlet_Pa"], "discharge_oxidizer_Pa": ox_discharge, "eta_pump_oxidizer": c["oxidizer_pump_efficiency"],
            "eta_pump_fuel": c["fuel_pump_1_efficiency"], "eta_mechanical": 1.0, "fluid_oxidizer": library.Fluid("Oxygen"), "fluid_fuel": library.Fluid("ParaHydrogen"), "T_oxidizer": c["oxidizer_inlet_K"], "T_fuel": c["fuel_inlet_K"], "isp_vac_s": 0.0, "isp_s": 0.0}


def rl10_table(c: Mapping[str, Any]) -> dict[str, float]:
    """V-LIQ-05: the RL10A-3-3A at its table's flows, heat and pressure drops; the balance finds the pump's discharge pressure."""
    e = rl10_engine(c, c["mdot_oxidizer_kg_s"], c["mdot_fuel_kg_s"], c["oxidizer_discharge_Pa"])
    f = c["mdot_fuel_kg_s"]
    r = cycles.expander(e, cycles.RealGas(e["fluid_fuel"]), 0.0, c["pc_Pa"] + c["drop_turbine_to_chamber_Pa"], c["drop_discharge_to_jacket_Pa"] + c["drop_jacket_Pa"] + c["drop_jacket_to_turbine_Pa"], c["turbine_efficiency"], c["mdot_turbine_kg_s"] / f,
                        [{"efficiency": c["fuel_pump_1_efficiency"], "share": c["mdot_stage_1_kg_s"] / f, "discharge_Pa": c["interstage_Pa"]}, {"efficiency": c["fuel_pump_2_efficiency"], "share": c["mdot_stage_2_kg_s"] / f}], c["drag_W"], c["jacket_heat_W"])
    ox, p1, p2 = r["pumps"]
    t = r["turbines"][0]
    return {"fuel_pump_1_W": p1["power_W"], "fuel_pump_2_W": p2["power_W"], "oxidizer_pump_W": ox["power_W"], "turbine_W": t["power_W"], "turbine_work_J_kg": t["work_J_kg"], "turbine_pressure_ratio": t["pressure_ratio"], "turbine_exit_K": t["outlet_K"], "fuel_pump_discharge_Pa": p2["discharge_Pa"]}


def rl10_test(c: Mapping[str, Any], points: Mapping[str, Any]) -> dict[str, Any]:
    """V-LIQ-06: the same engine on the stand. Drops go with the square of the flow over the density, from the table's values."""
    h2, o2 = library.Fluid("ParaHydrogen"), library.Fluid("Oxygen")
    rf, ro = h2.tp(c["fuel_inlet_K"], c["fuel_inlet_Pa"]).rho, o2.tp(c["oxidizer_inlet_K"], c["oxidizer_inlet_Pa"]).rho
    f0 = c["mdot_fuel_kg_s"]
    t = rl10_table(c)
    p1 = c["pc_Pa"] + c["drop_turbine_to_chamber_Pa"]
    p1 *= t["turbine_pressure_ratio"]
    # the table's own turbine inlet: its exit temperature and work
    warm0 = h2.hp(h2.tp(t["turbine_exit_K"], p1 / t["turbine_pressure_ratio"]).h + t["turbine_work_J_kg"], p1)
    def rate(p: Mapping[str, Any]) -> float:
        return (p["fuel_m3_s"] * rf / f0) ** 2 * warm0.rho / h2.tp(p["turbine_inlet_K"], p1).rho
    # the jacket of the engine on the stand, from its one measured drop: engines of the type differ
    jacket = next(p["jacket_drop_Pa"] / rate(p) for p in points.values() if p.get("jacket_drop_Pa"))
    out = {}
    for name, p in points.items():
        mf, mo = p["fuel_m3_s"] * rf, p["oxidizer_m3_s"] * ro
        cold = (mf / f0) ** 2
        warm = rate(p)
        e = rl10_engine(c, mo, mf, p["oxidizer_discharge_Pa"])
        st = [{"efficiency": c["fuel_pump_1_efficiency"], "share": c["mdot_stage_1_kg_s"] / f0, "discharge_Pa": c["interstage_Pa"]}, {"efficiency": c["fuel_pump_2_efficiency"], "share": c["mdot_stage_2_kg_s"] / f0}]
        r = cycles.expander(e, cycles.RealGas(h2), p["turbine_inlet_K"], p["pc_Pa"] + c["drop_turbine_to_chamber_Pa"] * warm, c["drop_discharge_to_jacket_Pa"] * cold + (jacket + c["drop_jacket_to_turbine_Pa"]) * warm, c["turbine_efficiency"], c["mdot_turbine_kg_s"] / f0, st, c["drag_W"])
        out[name] = {"turbine_inlet_Pa": r["turbine_inlet_Pa"], "fuel_pump_discharge_Pa": r["pumps"][-1]["discharge_Pa"]}
    return out


def mit_expander(c: Mapping[str, Any]) -> dict[str, float]:
    """V-LIQ-05: every pressure of the lecture's example is a share of the injector's, so the greatest one is the limit of the balance."""
    gas = cycles.IdealGas(c["cp_J_kgK"], c["gamma"])
    ox = c["of"] / (1.0 + c["of"])

    def at(p: float) -> dict[str, Any]:
        e = {"mdot_oxidizer": ox, "mdot_fuel": 1.0 - ox, "rho_oxidizer": c["oxidizer_density_kg_m3"], "rho_fuel": c["fuel_density_kg_m3"], "inlet_oxidizer_Pa": c["tank_over_injector"] * p, "inlet_fuel_Pa": c["tank_over_injector"] * p, "discharge_oxidizer_Pa": p, "eta_pump_oxidizer": c["efficiency"],
             "eta_pump_fuel": c["efficiency"], "eta_mechanical": 1.0, "isp_vac_s": 0.0, "isp_s": 0.0}
        return cycles.expander(e, gas, c["turbine_inlet_K"], p, c["cooling_drop_over_injector"] * p, c["efficiency"])
    p = cycles.greatest(at, 5.0e6)
    return {"injector_pressure_max_Pa": p, "turbine_pressure_ratio_at_max": at(p)["best_pressure_ratio"]}


def gas_generator_engine(c: Mapping[str, Any]) -> dict[str, float]:
    """V-LIQ-06: J-2 and F-1, whose flows are those of the whole engine."""
    if "thrust_vac_N" in c:
        m = c["thrust_vac_N"] / (c["isp_vac_s"] * library.G0)
        mo, mf, isp = m * c["of_engine"] / (1.0 + c["of_engine"]), m / (1.0 + c["of_engine"]), c["isp_vac_s"]
    else:
        mo, mf, isp = c["mdot_oxidizer_kg_s"], c["mdot_fuel_kg_s"], 300.0
    e = {"mdot_oxidizer": mo, "mdot_fuel": mf, "rho_oxidizer": c["oxidizer_density_kg_m3"], "rho_fuel": c["fuel_density_kg_m3"], "inlet_oxidizer_Pa": c["oxidizer_pump"]["inlet_Pa"], "inlet_fuel_Pa": c["fuel_pump"]["inlet_Pa"], "discharge_oxidizer_Pa": c["oxidizer_pump"]["discharge_Pa"],
         "discharge_fuel_Pa": c["fuel_pump"]["discharge_Pa"], "eta_pump_oxidizer": c["oxidizer_pump"]["efficiency"], "eta_pump_fuel": c["fuel_pump"]["efficiency"], "eta_mechanical": 1.0, "isp_vac_s": isp, "isp_s": isp}
    for side, pid in (("oxidizer", c["oxidizer"]), ("fuel", c["fuel"])):
        f = library.pump_fluid(pid)
        if f is not None:                         # the printed density says how warm the propellant was
            e.update({f"fluid_{side}": f, f"T_{side}": f.T_of_density(e[f"rho_{side}"], e[f"inlet_{side}_Pa"])})
    gas = cycles.drive_gas(c["oxidizer"], c["fuel"], c["turbine_inlet_K"], c["turbine_inlet_Pa"])
    eta = {"fuel": c["fuel_turbine_efficiency"], "oxidizer": c["oxidizer_turbine_efficiency"]} if c["arrangement"] == "series" else c["turbine_efficiency"]
    r = cycles.gas_generator(e, gas, c["turbine_inlet_K"], c["turbine_inlet_Pa"], c["exhaust_Pa"], eta, c["arrangement"], "engine")
    out = {"fuel_pump_W": r["pumps"][1]["power_W"], "oxidizer_pump_W": r["pumps"][0]["power_W"], "turbine_flow_kg_s": r["generator"]["mdot_kg_s"], "mdot_oxidizer_kg_s": mo, "mdot_fuel_kg_s": mf, "turbine_W": sum(t["power_W"] for t in r["turbines"]), "generator_of": gas["of"]}
    if c["arrangement"] == "series":
        out.update(fuel_turbine_pressure_ratio=r["turbines"][0]["pressure_ratio"], oxidizer_turbine_pressure_ratio=r["turbines"][1]["pressure_ratio"])
    return out


# ----------------------------------------------------------------------------- QA-01 runners

def _judge(points: list[dict], rows: list[tuple[str, float, float, float]]) -> dict[str, Any]:
    """rows: (name, ours, reference, relative tolerance)."""
    err = [(n, abs(a / b - 1.0), tol) for n, a, b, tol in rows]
    bad = [f"{n}: {e:.4%} > {t:.3%}" for n, e, t in err if not e <= t]
    w = max(err, key=lambda r: r[1] / r[2] if math.isfinite(r[1]) else math.inf)
    return {"points": points, "reference": {"status": "fail" if bad else "pass", "compared": len(err), "worst_ratio": w[1] / w[2], "summary": "; ".join(bad[:3]) if bad else f"{len(err)} values, worst {w[0]} {w[1]:.4%} of {w[2]:.3%} allowed"}}


def _published(ours: Mapping[str, float], ref: Mapping[str, Mapping[str, float]], where: str = "") -> list[tuple[str, float, float, float]]:
    return [(f"{where}{k}", ours[k], v["value"], v["tol"]) for k, v in ref.items()]


def _one(measure: Callable[[Mapping[str, Any]], dict[str, float]]) -> Callable[[Any, dict], dict]:
    def run(case: Any, ctx: dict) -> dict:
        d = case.data["data"]
        o = measure(d["inputs"])
        return _judge([{"key": case.id, "values": o}], _published(o, d["published"]))
    return run


def run_cycle_tables(case: Any, ctx: dict) -> dict:
    d = case.data["data"]
    a, b = rl10_table(d["rl10"]), mit_expander(d["mit"])
    return _judge([{"key": "RL10A-3-3A", "values": a}, {"key": "MIT example", "values": b}], _published(a, d["rl10_published"], "RL10 ") + _published(b, d["mit_published"], "MIT "))


def rl10_inputs() -> dict[str, Any]:
    """The engine of V-LIQ-05, which V-LIQ-06 tests at other mixture ratios."""
    from ..core.golden import CASES_DIR, load_case
    return load_case(CASES_DIR / "V-LIQ-05").data["data"]["rl10"]


def run_cycle_engines(case: Any, ctx: dict) -> dict:
    d, pts, rows = case.data["data"], [], []
    tol = case.data["tolerance"]["rl10"]
    for n, o in rl10_test(rl10_inputs(), d["rl10_test"]).items():
        pts.append({"key": f"RL10 {n}", "values": o})
        rows += [(f"RL10 {n} {k}", o[k], d["rl10_test"][n][k], tol) for k in ("turbine_inlet_Pa", "fuel_pump_discharge_Pa")]
    for n, c in d["gas_generator"].items():
        o = gas_generator_engine(c)
        pts.append({"key": n, "values": o})
        rows += _published(o, d["gas_generator_published"][n], n + " ")
    return _judge(pts, rows)


def run_stability(case: Any, ctx: dict) -> dict:
    d, pts, rows = case.data["data"], [], []
    tol = case.data["tolerance"]
    for i, m in enumerate(d["modes"]):
        f = stability.modes(m["sound_speed_m_s"], m["diameter_m"], m["length_m"])
        pts.append({"key": f"modes {i + 1}", "values": f})
        a, D, L = m["sound_speed_m_s"], m["diameter_m"], m["length_m"]
        rows += [(f"modes {i + 1} {k}", f[k], v, tol["modes"]) for k, v in (("1L", a / (2.0 * L)), ("1T", 1.8411837813406593 * a / (math.pi * D)), ("1R", 3.8317059702075125 * a / (math.pi * D)))]
    for k in d["gains"]:
        w = math.sqrt(k * k - 1.0)
        x = stability.dead_time_limit(k, 1.0)
        pts.append({"key": f"chug {k:g}", "values": {"dead_over_residence": x}})
        rows.append((f"chug {k:g}", x, (math.pi - math.atan(w)) / w, tol["chug"]))
    return _judge(pts, rows)


def register_golden(register: Callable) -> None:
    register("liquid_ascent_engine", _one(lm_ascent))
    register("liquid_constant_gamma_engine", _one(huzel_huang))
    register("liquid_tube_jacket", _one(rl10_jacket))
    register("liquid_channel_station", _one(lewis_cylinder))
    register("liquid_cycle_tables", run_cycle_tables)
    register("liquid_cycle_engines", run_cycle_engines)
    register("liquid_stability_closed_forms", run_stability)
