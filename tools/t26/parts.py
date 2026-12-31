"""The measurements of T26 (tools/run_T26.py engine; verify_T26 reads what they return from results/T26/engine.json).

Every part drives the code the app runs: rocketstudio.liquid for the numbers, the sidecar over HTTP and the command line for the wiring. What the numbers should be is worked out in verify_T26 itself, or
is published (validation/cases/V-LIQ-*). A part returns only what the check needs, in SI."""

from __future__ import annotations

import copy
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "engine" / "tests" / "unit", ROOT / "tools" / "t26"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import before_t26 as before  # noqa: E402

LINES = {"oxidizer": {"line_length_m": 1.5, "line_diameter_m": 0.015, "valve_id": "bv-3/4", "fittings_k": 2.0}, "fuel": {"line_length_m": 0.8, "line_diameter_m": 0.012, "valve_id": "bv-1/2"}}
# pair: (chamber pressure, mixture ratio, area ratio)
PAIRS = {"LOX/ethanol": (2.0e6, 1.4, 4.0), "LOX/RP-1": (2.5e6, 2.3, 6.0), "LOX/methane": (2.0e6, 3.0, 8.0), "LOX/LH2": (1.5e6, 5.0, 20.0), "NTO/MMH": (0.8e6, 1.65, 45.0), "NTO/Aerozine-50": (0.85e6, 1.6, 45.0), "N2O/ethanol": (2.0e6, 4.0, 5.0), "H2O2/RP-1": (2.0e6, 6.5, 8.0)}


def case(name: str) -> dict:
    from rocketstudio.core.golden import CASES_DIR, load_case
    return load_case(CASES_DIR / name).data["data"]


def preset(name: str, **more) -> dict:
    """A starting engine of the app; `more` replaces whole sections or parts of them."""
    from rocketstudio.liquid import module
    d = module.default_inputs(name)
    for k, v in more.items():
        d[k] = {**(d.get(k) or {}), **v}
    return d


def solve(d: dict) -> dict:
    from rocketstudio.liquid import engine, module
    return engine.solve(module.plain(module.LiquidInputs.model_validate(d)))


def simple(pair: str, thrust: float = 5000.0, **more) -> dict:
    """A pressure-fed engine of the pair, without a jacket."""
    ox, fu = pair.split("/", 1)
    pc, of, eps = PAIRS[pair]
    return {"propellant": {"oxidizer": ox, "fuel": fu}, "operating": {"pc_Pa": pc, "of": of, "eps": eps, "ambient_p_Pa": 0.0 if eps > 15 else 101325.0}, "target": {"kind": "vacuum_thrust", "value": thrust}, "cooling": {"kind": "none"}, "tanks": {"burn_time_s": 10.0}, **more}


def refusal(d: dict) -> dict:
    from rocketstudio.liquid.library import LiquidError
    try:
        v = solve(d)
    except LiquidError as exc:
        return exc.as_dict()
    return {"code": "", "message": "", "fix": "", "status": v["coupled"]["status"]}


# ----------------------------------------------------------------------------- performance, sizing, hardware

def p_lm() -> dict:
    from rocketstudio.liquid import golden
    return {"ours": golden.lm_ascent(case("V-LIQ-01")["inputs"])}


def p_huzel_huang() -> dict:
    from rocketstudio.liquid import golden
    return {"ours": golden.huzel_huang(case("V-LIQ-02")["inputs"])}


def _numbers(v: dict) -> dict[str, float]:
    p, c, f = v["performance"], v["chamber"], v["feed"]
    return {**{k: p[k] for k in ("thrust_vac_N", "thrust_N", "isp_vac_s", "mdot_kg_s", "mdot_oxidizer_kg_s", "mdot_fuel_kg_s", "throat_area_m2")}, **{k: c[k] for k in ("throat_diameter_m", "exit_diameter_m", "chamber_diameter_m", "length_to_throat_m", "volume_m3")},
            "oxidizer_orifice_m2": v["injector"]["streams"][0]["total_area_m2"], "fuel_orifice_m2": v["injector"]["streams"][1]["total_area_m2"], "oxidizer_supply_Pa": f["oxidizer"]["supply_Pa"], "fuel_supply_Pa": f["fuel"]["supply_Pa"], "dry_mass_kg": v["dry_mass"]["total_kg"]}


def p_targets() -> dict:
    """LIQ-02: the engine found from its thrust, then from each other number of it. The thrust given last is the one the tank pressure led to."""
    rows = []
    for pair in ("LOX/ethanol", "NTO/MMH", "N2O/ethanol"):
        base = simple(pair, feed={"kind": "pressure_fed", **copy.deepcopy(LINES)})
        ref = _numbers(solve(base))
        for t, k in (("mass_flow", "mdot_kg_s"), ("throat_diameter", "throat_diameter_m"), ("injector", "oxidizer_orifice_m2"), ("tank_pressure", "oxidizer_supply_Pa"), ("vacuum_thrust", "thrust_vac_N")):
            got = _numbers(solve({**base, "target": {"kind": t, "value": got[k] if t == "vacuum_thrust" else ref[k]}}))
            worst = max(ref, key=lambda n: abs(got[n] / ref[n] - 1.0))
            rows.append({"design": pair, "target": t, "worst_rel": abs(got[worst] / ref[worst] - 1.0), "worst_what": worst, "compared": len(ref)})
    return {"rows": rows}


def p_coupled() -> dict:
    """LIQ-03: engines of eight pairs at their design pressures and at others."""
    rows = []
    for pair in PAIRS:
        base = simple(pair)
        ref = solve(base)
        sup = ref["feed"]["supply_Pa"]
        for name, a, b in (("as designed", 1.0, 1.0), ("both tanks 8 % up", 1.08, 1.08), ("oxidizer 6 % up, fuel 4 % down", 1.06, 0.96), ("oxidizer 5 % down, fuel 5 % up", 0.95, 1.05)):
            v = ref if a == b == 1.0 else solve({**base, "tanks": {"burn_time_s": 10.0, "oxidizer_Pa": a * sup["oxidizer"], "fuel_Pa": b * sup["fuel"]}})
            c = v["coupled"]
            rows.append({"design": f"{pair}, {name}", "pair": pair, "converged": c["converged"], "message": c.get("message"), "throat_area_m2": v["chamber"]["throat_area_m2"], **{k: c.get(k) for k in ("pc_Pa", "pc_design_Pa", "of", "cstar_m_s", "mdot_oxidizer_kg_s", "mdot_fuel_kg_s")},
                         "oxidizer_tank_Pa": v["feed"]["supply_Pa"]["oxidizer"], "fuel_tank_Pa": v["feed"]["supply_Pa"]["fuel"], "pressure_chain": {s: [i["dp_Pa"] for i in x] for s, x in (c.get("pressure_chain") or {}).items()}})
    low = refusal(simple("LOX/ethanol", feed={"kind": "pressure_fed", **copy.deepcopy(LINES)}, target={"kind": "tank_pressure", "value": 1.9e6}))
    far = solve(simple("LOX/ethanol", tanks={"burn_time_s": 10.0, "oxidizer_Pa": 9.0e6, "fuel_Pa": 1.0e6}))["coupled"]
    return {"rows": rows, "refused": [{"case": "tank_below_chamber", **low}, {"case": "no_flow_split", "status": far["status"], "message": far["message"], "numbers_given": "pc_Pa" in far}]}


def p_hardware() -> dict:
    """LIQ-05, LIQ-06, LIQ-10, STR-03: the sizes in the answers, with what they were worked out from."""
    from rocketstudio.liquid import injector, library
    out: dict = {"injector": [], "packing": [], "valves": [], "tanks": [], "pressurant": []}
    keep = ("stream", "cd", "orifices", "diameter_m", "area_m2", "density_kg_m3", "dp_Pa", "mdot_kg_s", "velocity_m_s")
    for el in injector.ELEMENTS:
        v = solve(simple("LOX/ethanol", injector={"element": el}))["injector"]
        out["injector"].append({"element": el, "streams": [{k: s.get(k) for k in keep if s.get(k) is not None} for s in v["streams"]], "momentum_ratio_ox_fuel": v["momentum_ratio_ox_fuel"]})
        out["packing"] += [{**p, "case": f"{el}, {p['case']}"} for p in v["packing"] if p["on_ring"] > 1][:2]
    crowded = solve(simple("LOX/ethanol", injector={"element": "pintle", "pintle_diameter_m": 0.012}))["injector"]
    out["packing"] += [{**p, "case": f"12 mm pintle, {p['case']}"} for p in crowded["packing"]]
    for vid in ("bv-3/8", "bv-1/2", "bv-3/4", "bv-1"):
        f = solve(simple("LOX/ethanol", feed={"kind": "pressure_fed", "oxidizer": {"valve_id": vid}}))["feed"]["oxidizer"]
        i = next(x for x in f["items"] if x["id"] == "valve")
        out["valves"].append({"valve": vid, "cv": i["cv"], "mdot_kg_s": f["mdot_kg_s"], "density_kg_m3": f["density_kg_m3"], "dp_Pa": i["dp_Pa"]})
    for shape in ("cylinder", "sphere"):
        for u in (0.03, 0.1):
            t = solve(simple("LOX/RP-1", tanks={"burn_time_s": 40.0, "shape": shape, "ullage_fraction": u}))["tanks"]
            out["tanks"] += [{"case": f"{s}, {shape}, ullage {u}", "shape": shape, "propellant_kg": t[s]["loaded_kg"], **{k: t[s][k] for k in ("density_kg_m3", "ullage_fraction", "volume_m3", "meop_Pa", "radius_m", "safety_factor", "strength_Pa", "wall_required_m")}} for s in ("oxidizer", "fuel")]
    for gas in ("helium", "nitrogen"):
        g = library.pressurant(gas)
        for kind in ("isothermal", "adiabatic"):
            spec = {"mode": "regulated", "gas": gas, "expansion": kind, "bottle_Pa": 25.0e6, "temperature_K": 290.0}
            p = solve(simple("LOX/ethanol", pressurant=spec))["pressurant"]
            out["pressurant"] += [{"mode": "regulated", "case": f"{gas}, {t['stream']}, {kind}", "bottle": kind, "gas_R": g["R_J_kgK"], "gas_gamma": g["gamma"], "temperature_K": 290.0, "bottle_Pa": 25.0e6, "bottle_end_Pa": p["bottle_end_Pa"], "tank_Pa": t["tank_Pa"], "volume_m3": t["displaced_m3"], "answer": t[f"{kind}_kg"]} for t in p["tanks"]]
            v = solve(simple("LOX/ethanol", tanks={"burn_time_s": 10.0, "ullage_fraction": 0.4}, pressurant={"mode": "blowdown", "gas": gas, "expansion": kind}))
            for t in v["pressurant"]["tanks"]:
                u0 = v["tanks"][t["stream"]]["ullage_m3"]
                out["pressurant"].append({"mode": "blowdown", "case": f"{gas}, {t['stream']}, {kind}", "bottle": kind, "gas_R": g["R_J_kgK"], "gas_gamma": g["gamma"], "temperature_K": 293.15, "start_Pa": t["start_Pa"], "ullage_start_m3": u0,
                                          "ullage_end_m3": u0 + v["tanks"][t["stream"]]["used_kg"] / v["tanks"][t["stream"]]["density_kg_m3"], "answer": t["end_Pa"]})
    return out


# ----------------------------------------------------------------------------- cooling

def p_rl10_jacket() -> dict:
    from rocketstudio.liquid import golden
    return {"ours": golden.rl10_jacket(case("V-LIQ-03")["inputs"])}


def p_lewis_cylinder() -> dict:
    from rocketstudio.liquid import golden
    return {"ours": golden.lewis_cylinder(case("V-LIQ-04")["inputs"])}


def p_cooling_numerics() -> dict:
    """LIQ-14: the heat that leaves the gas against the coolant's enthalpy, and the answer with twice the stations."""
    from rocketstudio.liquid import golden
    keys, rows = ("wall_max_K", "coolant_rise_K", "heat_into_coolant_W"), []
    c = case("V-LIQ-03")["inputs"]
    a, b = golden.rl10_jacket(c), golden.rl10_jacket(c, 240)
    rows.append({"case": "RL10A-3-3A tubes, 120 stations", "heat_from_flux_W": a["heat_from_flux_W"], **{k: a[k] for k in keys}, "doubled": {k: b[k] for k in keys}})
    methane = {**preset("gas_generator"), "propellant": {"oxidizer": "LOX", "fuel": "methane"}, "operating": {"pc_Pa": 4.0e6, "of": 3.2, "eps": 15.0, "ambient_p_Pa": 101325.0}}
    for name, d in (("RP-1 with film, gas generator", preset("gas_generator")), ("hydrogen, expander", preset("expander")), ("methane, gas generator", methane)):
        j = {n: solve({**d, "cooling": {**d["cooling"], "regenerative": {"direction": "counterflow", "stations": n}}})["cooling"]["jacket"] for n in (80, 160)}
        rows.append({"case": f"{name}, 80 stations", "heat_from_flux_W": j[80]["heat_from_flux_W"], **{k: j[80][k] for k in keys}, "doubled": {k: j[160][k] for k in keys}})
    return {"rows": rows}


def _bare(v: dict) -> str:
    v = {k: x for k, x in v.items() if k not in ("_known", "solver")}
    return json.dumps(v, sort_keys=True, default=str)


def p_film() -> dict:
    """LIQ-15: the film's effectiveness, and one engine with more and more film."""
    from rocketstudio.liquid import film
    points = [{"entrainment_fraction": e, "effective_distance_m": x, "injection_radius_m": 0.08, "fraction": f, "effectiveness": film.effectiveness(e, x, 0.08, f)} for e in (0.004, 0.012) for x in (0.02, 0.1, 0.4, 1.0) for f in (0.02, 0.05, 0.1)]
    rows, first = [], None
    for f in (0.0, 0.02, 0.05, 0.10):
        v = solve(preset("gas_generator", cooling={"film": {"fraction": f}}))
        first = first or v
        rows.append({"fraction": f, "wall_max_K": v["cooling"]["jacket"]["wall_max_K"], "heat_load_W": v["cooling"]["jacket"]["heat_from_flux_W"], "isp_vac_s": v["performance"]["isp_vac_s"], "core_of": (v["cooling"]["film"] or {}).get("core_of")})
    none = preset("gas_generator")
    none["cooling"].pop("film")
    return {"points": points, "rows": rows, "zero_film_identical": _bare(solve(none)) == _bare(first), "labelled": v["cooling"]["film"]["label"] == "screening"}


# ----------------------------------------------------------------------------- pump cycles

def _cycle_row(name: str, a: dict) -> dict:
    return {"cycle": a["cycle"], "case": name, "pumps": [{k: q[k] for k in ("name", "density_kg_m3", "head_m", "volume_flow_m3_s", "efficiency", "power_W")} for q in a["pumps"]], "turbines": [{k: t[k] for k in ("mdot_kg_s", "work_J_kg")} for t in a["turbines"]],
            "mechanical_efficiency": a["mechanical_efficiency"], **{k: a[k] for k in ("isp_loss_s", "battery_mass_kg", "battery_power_W", "electric_efficiency") if k in a}}


def p_cycles() -> dict:
    """LIQ-17: whole engines of all five cycles, and each cycle of one engine at a range of pressures."""
    from rocketstudio.liquid import cycles, engine, module
    rows = []
    hydrogen, kerosene = preset("expander"), preset("gas_generator")
    whole = [("hydrogen, closed expander", hydrogen), ("hydrogen, bleed expander", {**hydrogen, "cycle": {"kind": "expander_bleed"}}), ("hydrogen, staged combustion, 100 bar", {**hydrogen, "operating": {**hydrogen["operating"], "pc_Pa": 10e6}, "cycle": {"kind": "staged_combustion"}}),
             ("kerosene, gas generator", kerosene), ("kerosene, gas generator, turbines in series", {**kerosene, "cycle": {"kind": "gas_generator", "arrangement": "series"}}), ("kerosene, staged combustion, oxidizer-rich", {**kerosene, "cycle": {"kind": "staged_combustion", "preburner": "oxidizer_rich"}}),
             ("kerosene, electric pumps", {**kerosene, "cycle": {"kind": "electric_pump"}})]
    known = {}
    for name, d in whole:
        v = solve(d)
        rows.append(_cycle_row(name, v["cycle"]))
        known[name] = v["_known"]
    for fuel, k in (("hydrogen", "hydrogen, closed expander"), ("kerosene", "kerosene, electric pumps")):
        for kind in cycles.CYCLES:
            if fuel == "kerosene" and kind.startswith("expander"):
                continue
            c = module.plain(module.LiquidInputs.model_validate({**kerosene, "cycle": {"kind": kind}}))["cycle"]
            for scale in (0.4, 0.55, 0.7, 0.85, 1.0):
                rows.append(_cycle_row(f"{fuel}, {scale:g} of the pressures", engine.run_cycle(kind, c, known[k], scale)))
    return {"rows": rows}


def p_published_cycles() -> dict:
    from rocketstudio.liquid import golden
    c = case("V-LIQ-05")
    return {"rl10_table": golden.rl10_table(c["rl10"]), "mit_expander": golden.mit_expander(c["mit"])}


def p_published_engines() -> dict:
    from rocketstudio.liquid import golden
    c = case("V-LIQ-06")
    return {"rl10_test": golden.rl10_test(golden.rl10_inputs(), c["rl10_test"]), **{n: golden.gas_generator_engine(x) for n, x in c["gas_generator"].items()}}


def _keys(v, out: set) -> set:
    if isinstance(v, dict):
        out |= set(v)
        for x in v.values():
            _keys(x, out)
    elif isinstance(v, list):
        for x in v[:3]:
            _keys(x, out)
    return out


def p_cycle_limits() -> dict:
    from rocketstudio.liquid import cycles
    h = preset("expander")
    out = {"refused": {"expander_too_much_pressure": refusal({**h, "operating": {**h["operating"], "pc_Pa": 8.0e6}}), "gas_generator_no_drop": refusal(preset("gas_generator", cycle={"exhaust_Pa": 9.0e6})),
                       "staged_too_much_pressure": refusal({**h, "operating": {**h["operating"], "pc_Pa": 40e6}, "cycle": {"kind": "staged_combustion"}})}, "labels": {}}
    keys: set = set()
    for kind in cycles.CYCLES:
        v = solve({**h, "cycle": {"kind": kind}})
        out["labels"][kind] = v["cycle"]["label"]
        _keys({k: x for k, x in v.items() if k != "_known"}, keys)
    return {**out, "keys": sorted(keys)}


# ----------------------------------------------------------------------------- stability, separation, mass

def p_stability() -> dict:
    """LIQ-12 for liquid engines and for hybrid motors."""
    from rocketstudio.hybrid import golden as hybrid_golden
    from rocketstudio.hybrid import module as hybrid
    from rocketstudio.liquid import stability
    keep = ("sound_speed_m_s", "diameter_m", "length_m", "modes_Hz")
    modes = []
    for pair in ("LOX/ethanol", "LOX/LH2", "NTO/MMH"):
        s = solve(simple(pair))["stability"]
        modes.append({"case": pair, "motor": "liquid", **{k: s[k] for k in keep}})
    unchanged, labelled = True, s["label"] == "screening"
    for feed in ("n2o_blowdown", "gox_regulated"):
        d = hybrid_golden.demo_motor(feed)
        v, _, _ = hybrid.run_simulate(d, {}, None)
        was = json.dumps(v, sort_keys=True, default=str)
        r = stability.screen_hybrid(v, d, 0.002)
        unchanged = unchanged and json.dumps(v, sort_keys=True, default=str) == was
        labelled = labelled and r["label"] == "screening"
        modes += [{"case": f"{feed}, {x['at']}", "motor": "hybrid", **{k: x[k] for k in keep}} for x in r["instants"]]
    chug = [{"gain": k, "dead_over_residence": stability.dead_time_limit(k, 1.0)} for k in (1.05, 1.2, 1.5, 2.0, 2.5, 3.5, 6.0)]
    # half the weight of each side on the chamber's pressure: below one no dead time makes it grow
    stiff = solve(simple("LOX/ethanol", injector={"element": "doublet", "oxidizer": {"dp_over_pc": 0.6}, "fuel": {"dp_over_pc": 0.6}}, stability={"dead_time_s": 0.05}))["stability"]["chugging"]
    soft = solve(simple("LOX/ethanol", injector={"element": "doublet", "oxidizer": {"dp_over_pc": 0.05}, "fuel": {"dp_over_pc": 0.05}}, stability={"dead_time_s": 0.005}))
    f1 = modes[0]["modes_Hz"]["1L"]
    line = solve(simple("LOX/ethanol", feed={"kind": "pressure_fed", "oxidizer": {"line_length_m": 1000.0 / (4.0 * f1), "line_diameter_m": 0.02}}, stability={"oxidizer_sound_speed_m_s": 1000.0}))
    return {"modes": modes, "chug": chug, "hybrid_result_unchanged": unchanged, "labelled": labelled, "stable_when_gain_below_one": stiff["gain"] < 1.0 and stiff["stable"] is True and stiff["limit_s"] is None,
            "low_injector_drop_flagged": all(x["low"] for x in soft["stability"]["injector"]) and soft["stability"]["chugging"]["stable"] is False and any("chugging" in w.lower() for w in soft["warnings"]),
            "coupling_flagged": any(n["mode"] == "1L" for x in line["stability"]["feed"] for n in x["near"]) and any("resonates" in w for w in line["warnings"])}


def p_separation() -> dict:
    """LIQ-07: one engine from the ground up."""
    from rocketstudio.nozzle import flow
    rows = []
    for h in (0.0, 4000.0, 8000.0, 12000.0, 16000.0, 25000.0):
        d = simple("LOX/RP-1")
        d["operating"].update(eps=30.0, ambient_p_Pa=float(flow.ambient_pressure(h)))
        v = solve(d)
        by = {c["criterion"]: c["separates"] for c in v["separation"]["criteria"]}
        rows.append({"altitude_m": h, "pe_Pa": v["separation"]["pe_Pa"], "pa_Pa": v["separation"]["ambient_p_Pa"], "mach_exit": v["separation"]["mach_exit"], "expansion": v["performance"]["expansion"], **by})
    return {"rows": rows}


ENGINES = {"LM ascent": {"propellant": {"oxidizer": "NTO", "fuel": "Aerozine-50"}, "operating": {"pc_Pa": 827370.9, "of": 1.6, "eps": 45.6, "ambient_p_Pa": 0.0}, "target": {"kind": "vacuum_thrust", "value": 15568.78}, "cooling": {"kind": "ablative"}},
           "RL10A-3-3A": {"propellant": {"oxidizer": "LOX", "fuel": "LH2"}, "operating": {"pc_Pa": 3.275e6, "of": 5.0, "eps": 61.0, "ambient_p_Pa": 0.0}, "target": {"kind": "vacuum_thrust", "value": 73400.0}, "efficiency": {"cstar": 0.99}, "chamber": {"lstar_m": 0.95, "contraction_ratio": 4.0},
                          "injector": {"element": "coaxial_swirl"}, "feed": {"kind": "pump_fed"}, "tanks": {"burn_time_s": 300.0}, "cooling": {"kind": "regenerative"}, "cycle": {"kind": "expander"}},
           "J-2": {"propellant": {"oxidizer": "LOX", "fuel": "LH2"}, "operating": {"pc_Pa": 5.26e6, "of": 5.5, "eps": 27.5, "ambient_p_Pa": 0.0}, "target": {"kind": "vacuum_thrust", "value": 1.0231e6}, "chamber": {"contraction_ratio": 1.58}, "injector": {"element": "coaxial_swirl"},
                   "feed": {"kind": "pump_fed"}, "tanks": {"burn_time_s": 300.0, "oxidizer_Pa": 268896.0, "fuel_Pa": 206843.0}, "cooling": {"kind": "regenerative"}, "cycle": {"kind": "gas_generator", "arrangement": "series", "pressure_ratio": 18.0}}}


def p_dry_mass() -> dict:
    """LIQ-16 against three engines that were weighed, and in the vehicle's budget (DES-14)."""
    from rocketstudio.design import build
    from rocketstudio.io import project_file
    v = {n: solve(d) for n, d in ENGINES.items()}
    one = v["LM ascent"]
    design = project_file.load(ROOT / "examples" / "l2-generic-j.rocketstudio").modules["design"].inputs
    off, on, plain = build.mass_budget(design, None, {}, one), build.mass_budget(design, None, {"liquid_engine": True}, one), build.mass_budget(design, None, {})
    row = next(p for r in on["rows"] for p in r["parts"] if p["id"] == "liquid_engine")
    return {"engines": {n: x["dry_mass"]["total_kg"] for n, x in v.items()}, "parts_kg": [p["mass_kg"] for p in one["dry_mass"]["parts"]], "total_kg": one["dry_mass"]["total_kg"],
            "budget": {"row_kg": row["mass_kg"], "mass_before_kg": plain["mass_kg"], "mass_after_kg": on["mass_kg"], "label": row["label"], "off_when_not_chosen": off == plain}}


# ----------------------------------------------------------------------------- app

def _cli(*args: str, home: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "rocketstudio", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(home), env={**os.environ, "PYTHONPATH": str(ROOT / "engine")}, timeout=300)


def p_api() -> dict:
    """Every route over HTTP, the command line, the agent's tools, the report and the nozzle page's module."""
    from rocketstudio.hybrid import golden as hybrid_golden
    from rocketstudio.mcp import tools
    from t6_helpers import req, start, stop
    from t7_helpers import DownEngines, wait_job
    res: dict = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        httpd, _, _ = start(Path(tmp), engines=DownEngines())
        port = httpd.server_port
        try:
            def get(path):
                return req(port, "GET", path)[1]

            def post(path, body=None):
                return req(port, "POST", path, body or {})

            def run(module):
                return wait_job(port, post("/v1/project/solve", {"module": module})[1]["job_id"], timeout=120.0)["result"]["outcomes"]
            post("/v1/project/open", {"path": str(ROOT / "examples" / "l2-generic-j.rocketstudio"), "discard": True})
            o = get("/v1/liquid/options")
            res["options"] = {"LOX", "LH2", "RP-1", "NTO"} <= {p["id"] for p in o["propellants"]} and len(o["elements"]) == 6 and len(o["cycles"]) == 5 and len(o["targets"]) == 5 and all(x["source"] for x in o["propellants"] + o["valves"] + o["wall_materials"])

            def entered():
                """What undo is for: everything entered. Results stay, marked as outdated where they are."""
                return json.dumps({k: x for k, x in json.loads(get("/v1/project/document")["text"]).items() if k != "results"}, sort_keys=True)
            before_doc = entered()
            solved = []
            for p in o["presets"]:
                d = get(f"/v1/liquid/defaults?preset={p['id']}")
                solved.append(post("/v1/liquid/inputs", {"inputs": d["inputs"]})[0] == 200 and run("liquid")[-1]["status"] == "solved")
            res["defaults_solve"] = len(solved) == 4 and all(solved)
            for _ in range(12):
                if entered() == before_doc:
                    break
                post("/v1/project/undo")
            res["undo_restores"] = entered() == before_doc and get("/v1/liquid/view")["status"] == "absent"
            d = get("/v1/liquid/defaults?preset=gas_generator")["inputs"]
            post("/v1/liquid/inputs", {"inputs": d})
            run("liquid")
            v = get("/v1/liquid/view")
            res["solve_stores_result"] = v["status"] == "solved" and v["values"]["engine"]["thrust_vac_N"] > 0 and len(v["credibility"]) >= 6 and get("/v1/project/status")["modules"]["liquid"]["status"] == "solved"
            rev, small = get("/v1/project/status")["revision"], copy.deepcopy(d)
            small["target"]["value"] = 20000.0
            st, b = post("/v1/liquid/evaluate", {"inputs": small})
            res["evaluate_changes_nothing"] = st == 200 and abs(b["values"]["performance"]["thrust_vac_N"] - 20000.0) < 1e-6 and get("/v1/project/status")["revision"] == rev and get("/v1/liquid/view")["values"] == v["values"]
            b = post("/v1/liquid/contour")[1]
            xs, rs = b["contour"]["x_m"], b["contour"]["r_m"]
            res["contour_drawn"] = len(xs) == len(rs) > 50 and xs == sorted(xs) and abs(min(rs) * 2.0 - b["chamber"]["throat_diameter_m"]) < 1e-9 and len(b["picture"]["shapes"]) >= 3
            b = post("/v1/liquid/heat")[1]
            t = b["flux"]
            res["heat_table"] = all(len(t["values"][c["key"]]) == len(t["values"]["x_m"]) >= 50 and c["unit"] for c in t["columns"]) and len(t["csv"].splitlines()) == 2 + len(t["values"]["x_m"]) and max(b["jacket"]["values"]["wall_hot_K"]) == b["jacket"]["wall_max_K"] and b["label"] == "screening"
            b = post("/v1/liquid/cycles")[1]
            by = {r["cycle"]: r for r in b["rows"]}
            res["cycle_compare"] = len(by) == 5 and by["gas_generator"]["status"] == by["electric_pump"]["status"] == "balanced" and by["expander"]["status"] == "refused" and bool(by["expander"]["error"]["fix"]) and all(r["label"].startswith("screening") for r in b["rows"])
            b = post("/v1/liquid/stability", {"dead_time_s": 0.01})[1]
            res["stability_liquid"] = b["modes_Hz"] == v["values"]["stability"]["modes_Hz"] and b["chugging"]["stable"] is False and get("/v1/liquid/view")["values"]["stability"]["chugging"]["dead_time_s"] is None
            motor = hybrid_golden.demo_motor("n2o_blowdown")
            post("/v1/project/inputs", {"module": "hybrid", "inputs": motor})
            early = post("/v1/liquid/stability", {"source": "hybrid"})
            run("hybrid")
            st, b = post("/v1/liquid/stability", {"source": "hybrid", "dead_time_s": 0.002})
            res["stability_hybrid"] = early[0] == 409 and st == 200 and [x["at"] for x in b["instants"]][:2] == ["start", "peak pressure"] and all(x["modes_Hz"]["1L"] > 0 for x in b["instants"]) and b["label"] == "screening"
            m0 = get("/v1/design/build")["mass"]
            post("/v1/design/build/set", {"patch": {"liquid_engine": True}})
            m1 = get("/v1/design/build")["mass"]
            res["budget_row"] = abs(m1["mass_kg"] - m0["mass_kg"] - v["values"]["dry_mass"]["total_kg"]) < 1e-9 and m1["engine"]["label"] == "rough estimate" and "engine" not in m0
            bad = [post("/v1/liquid/inputs", {"inputs": {**d, "operating": {**d["operating"], **x}}}) for x in ({"of": -1.0}, {"pc_Pa": "much"}, {"colour": 3})]
            res["bad_input_refused"] = all(s in (400, 422) and "operating" in json.dumps(b) for s, b in bad) and get("/v1/liquid/view")["inputs"] == v["inputs"]
            st, b = post("/v1/liquid/evaluate", {"inputs": {**get("/v1/liquid/defaults?preset=storable")["inputs"], "cooling": {"kind": "regenerative"}}})
            res["missing_propellant_property_refused"] = st == 422 and b["code"] == "COOLANT_PROPERTIES_MISSING" and bool(b["fix"])
            far = get("/v1/liquid/defaults?preset=pressure_fed")["inputs"]
            far["tanks"].update(oxidizer_Pa=9.0e6, fuel_Pa=1.0e6)
            b = post("/v1/liquid/evaluate", {"inputs": far})[1]
            res["no_convergence_named"] = b["values"]["coupled"]["status"] == "not_converged" and bool(b["values"]["coupled"]["message"]) and "pc_Pa" not in b["values"]["coupled"] and any("no common operating point" in w for w in b["warnings"])
            x = v["values"]
            res["screening_labels"] = x["label"] == x["stability"]["label"] == x["cooling"]["jacket"]["label"] == x["cooling"]["film"]["label"] == x["injector"]["label"] == "screening" and x["dry_mass"]["label"] == "rough estimate" and x["cycle"]["label"] == "screening: not turbomachinery design" and all(c["badge"] == "ESTIMATE" for c in v["credibility"])
            post("/v1/project/inputs", {"module": "nozzle", "inputs": {"engine": {"source": "liquid"}}})
            out = run("nozzle")
            n = get("/v1/nozzle/view")
            refused = post("/v1/nozzle/geometry", {"throat_diameter_m": 0.02})
            res["nozzle_reads_liquid"] = out[-1]["status"] == "solved" and abs(n["operating"]["throat_area_m2"] / x["performance"]["throat_area_m2"] - 1.0) < 1e-9 and abs(n["operating"]["thrust_vac_N"] / x["performance"]["thrust_vac_N"] - 1.0) < 1e-9 and refused[0] == 409
            st, b = post("/v1/reports/preview", {"kind": "full_review"})
            text = json.dumps(b.get("doc"), ensure_ascii=False)
            res["report_section"] = st == 200 and "Liquid" in text and "Pump cycle" in text and "not turbomachinery design" in text and "rough estimate" in text and "Heat flux along the wall" in text
            doc = get("/v1/project/document")
        finally:
            stop(httpd)
        path = Path(tmp) / "engine.rocketstudio"
        raw = doc["text"]
        box = tools.Toolbox(tools.Alone(raw, "engine", Path(tmp)), lambda q: False)
        box.call("open_project", {"source": "current"})
        a = box.call("get_results", {"module": "liquid", "path": "engine"})
        c = box.call("get_curves", {"module": "liquid", "which": "jacket", "points": 20})
        res["agent_reads_result"] = not a["isError"] and a["structuredContent"]["values"]["isp_vac_s"] == x["engine"]["isp_vac_s"] and not c["isError"] and "wall_hot_K" in c["structuredContent"]["columns"]
        from rocketstudio.io import project_file
        p = project_file.loads(raw)
        p.results.clear()
        project_file.save(p, path)
        r = _cli("solve", "liquid", str(path), "--no-store", "--json", home=Path(tmp))
        q = project_file.load(path).results.get("liquid")
        res["cli_solve"] = r.returncode == 0 and q is not None and q.status == "solved" and abs(q.values["engine"]["isp_vac_s"] / x["engine"]["isp_vac_s"] - 1.0) < 1e-12
    return res


def p_golden() -> dict:
    from rocketstudio.core import golden
    rep = golden.run(golden.CASES_DIR, golden.GOLDEN_DIR, only=[f"V-LIQ-0{i}" for i in range(1, 8)], seed_missing=False)
    rows = []
    for c in rep["cases"]:
        ref, gold = c.get("reference") or {}, c.get("golden") or {}
        ok = ref.get("status") == "pass" and gold.get("status") == "pass"
        rows.append({"case": c.get("id") or c.get("case"), "status": "pass" if ok else "fail", "summary": f"{ref.get('summary')}; golden values: {gold.get('status')}"})
    return {"rows": rows}


def p_unchanged() -> dict:
    """verify_T26 Z1 against tools/t26/before.json. Another system rounds the last bits of a sine its own way: there the old commit is solved again, where it is at hand."""
    doc = json.loads(before.FILE.read_text(encoding="utf-8"))
    old = doc if doc.get("system") == before.system() else before.of_commit(doc["commit"])
    now, rows = before.hashes(), []
    for name, kinds in old["cases"].items():
        rows += [{"case": name, "what": k, "before": h, "now": (now.get(name) or {}).get(k)} for k, h in kinds.items()]
    return {"before_commit": doc["commit"], "system": before.system(), "rows": rows}


def p_speed() -> dict:
    """Cooling jacket, film, pump cycle, tanks, stability and the coupled solve in one engine; the median of three."""
    d = preset("gas_generator", stability={"dead_time_s": 0.001})
    solve(preset("pressure_fed"))                       # imports and the data files
    took = []
    for _ in range(3):
        t = time.perf_counter()
        v = solve(d)
        took.append(time.perf_counter() - t)
    on = [k for k, x in (("regenerative", v["cooling"]["jacket"]), ("film", v["cooling"]["film"]), ("cycle", v["cycle"]), ("tanks", v["tanks"]), ("stability", v["stability"]["chugging"]["dead_time_s"]), ("coupled", v["coupled"]["converged"])) if x]
    return {"full_solve_s": sorted(took)[1], "all_s": took, "switched_on": on}


PARTS = [("lm", p_lm), ("huzel_huang", p_huzel_huang), ("targets", p_targets), ("coupled", p_coupled), ("hardware", p_hardware), ("rl10_jacket", p_rl10_jacket), ("lewis_cylinder", p_lewis_cylinder), ("cooling_numerics", p_cooling_numerics), ("film", p_film), ("cycles", p_cycles),
         ("published_cycles", p_published_cycles), ("published_engines", p_published_engines), ("cycle_limits", p_cycle_limits), ("stability", p_stability), ("separation", p_separation), ("dry_mass", p_dry_mass), ("golden", p_golden), ("unchanged", p_unchanged), ("speed", p_speed), ("api", p_api)]
