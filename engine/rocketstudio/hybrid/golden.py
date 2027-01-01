"""QA-01 runners for the hybrid validation cases (V-HYB-*) and the measurement functions run_T19 uses (verify_T19).

  hybrid_regression_closed_form  V-HYB-01  constant-flow single port vs the closed-form radius (<= 0.5 %)
  hybrid_mass_conservation       V-HYB-02  four feeds, mass bookkeeping (<= 0.1 %)
  hybrid_n2o_saturation          V-HYB-03  CoolProp vs NIST WebBook (<= 0.1 %), table vs direct (<= 1e-4)
  hybrid_dyer_injector           V-HYB-04  Dyer vs Waxman et al. 2013 Fig. 11 (<= 10 % per two-phase point)
  hybrid_blowdown_test           V-HYB-05  emptying tank, liquid and vapour apart, vs Zilliac and Karabeyoglu test 1 (<= 10 %)
  hybrid_law_library             V-HYB-06  library records vs the transcribed tables
  hybrid_grid_interpolation      V-HYB-07  grid vs direct NASA CEA (<= 0.2 %)
A case whose reference is not digitised yet fails with "reference pending" (never passes on missing data).
"""

from __future__ import annotations

import copy
import math
import random
from typing import Any, Mapping

from ..core.golden import Case
from . import feeds as feeds_mod
from . import grid as grid_mod
from . import injector, n2o, regression

DEMO_BASE = {"propellant": {"pair": "N2O/HTPB", "fuel_density_kg_m3": 930.0, "combustion_efficiency": 0.95},
             "regression": {"law_id": "ZK06-02"}, "grain": {"port_diameter_m": 0.03, "outer_diameter_m": 0.09, "length_m": 0.5},
             "nozzle": {"throat_diameter_m": 0.022, "exit_diameter_m": 0.05, "efficiency": 0.98}, "ambient_p_Pa": 101325.0}
DEMO_FEEDS = {
    "constant": {"kind": "constant", "mdot_kg_s": 0.8, "duration_s": 3.0, "oxidizer": "N2O"},
    "n2o_blowdown": {"kind": "n2o_blowdown", "tank": {"volume_m3": 0.006, "temperature_K": 290.0, "fill_fraction": 0.85},
                     "injector": {"cd": 0.65, "holes": 12, "hole_diameter_m": 0.0015, "model": "dyer"}},
    "gox_regulated": {"kind": "gox_regulated", "regulator": {"pressure_Pa": 6.0e6}, "injector": {"cd": 0.8, "area_m2": 5.0e-5},
                      "bottle": {"volume_m3": 0.02, "pressure_Pa": 15e6}, "oxidizer": "GOX"},
    "n2o_pressurant": {"kind": "n2o_pressurant", "tank": {"volume_m3": 0.004, "temperature_K": 280.0, "fill_fraction": 0.8},
                       "pressurant": {"mode": "blowdown", "pressure_Pa": 5.5e6},
                       "injector": {"cd": 0.65, "holes": 10, "hole_diameter_m": 0.0015, "model": "dyer"}},
}
SIZING_TARGETS = {
    "constant": {"average_thrust_N": 1500.0, "burn_time_s": 4.0, "pc_ignition_Pa": 3.0e6, "of_average": 6.0, "grain_od_m": 0.11},
    "n2o_blowdown": {"average_thrust_N": 1200.0, "burn_time_s": 5.0, "pc_ignition_Pa": 2.8e6},
    "gox_regulated": {"average_thrust_N": 800.0, "burn_time_s": 4.0, "pc_ignition_Pa": 2.5e6, "of_average": 2.2},
    "n2o_pressurant": {"average_thrust_N": 1000.0, "burn_time_s": 4.0, "pc_ignition_Pa": 3.0e6, "of_average": 6.5},
}


def demo_motor(feed: str) -> dict[str, Any]:
    d = copy.deepcopy(DEMO_BASE)
    d["feed"] = copy.deepcopy(DEMO_FEEDS[feed])
    if feed == "gox_regulated":
        d["propellant"]["pair"] = "GOX/HTPB"
    return d


def _ref(rows: list[tuple[str, float, float]]) -> dict[str, Any]:
    if not rows:
        return {"status": "fail", "compared": 0, "worst_ratio": 99.0, "summary": "nothing compared"}
    worst = max(rows, key=lambda r: (r[1] / r[2]) if math.isfinite(r[1]) else math.inf)
    bad = [f"{n}: {e:.4%} > {t:.3%}" for n, e, t in rows if not e <= t]
    return {"status": "fail" if bad else "pass", "compared": len(rows), "worst_ratio": worst[1] / worst[2],
            "summary": "; ".join(bad[:3]) if bad else f"{len(rows)} values, worst {worst[0]} {worst[1]:.4%} of {worst[2]:.3%} allowed"}


def _pending(case: Case) -> dict | None:
    if case.data.get("reference_status") not in ("digitised", "transcribed"):
        return {"points": [], "reference": {"status": "fail", "compared": 0, "worst_ratio": 99.0,
                                            "summary": f"reference pending: {case.data.get('reference_status')}"}}
    return None


# ----------------------------------------------------------------------------------- V-HYB-01

def closed_form_case(c: Mapping[str, Any], dt: float = 0.001, grid_folder: Any = None) -> dict[str, Any]:
    """One constant-flow motor against the closed form (verify_T19 R1)."""
    from . import motor
    law = regression.find(c["law_id"])
    d = copy.deepcopy(DEMO_BASE)
    d["regression"] = {"law_id": c["law_id"]}
    d["propellant"]["fuel_density_kg_m3"] = float(c["fuel_density_kg_m3"])
    d["grain"] = {"port_diameter_m": c["port_diameter_m"], "outer_diameter_m": c["grain_od_m"], "length_m": c["length_m"]}
    d["feed"] = {"kind": "constant", "mdot_kg_s": c["mdot_ox_kg_s"], "duration_s": c["duration_s"], "oxidizer": law["oxidizer"]}
    if law["oxidizer"] == "GOX":
        d["propellant"]["pair"] = "GOX/HTPB"
    # throat sized so the chamber is choked at a moderate pressure for this flow (the closed form does not depend on it)
    d["nozzle"] = {"throat_diameter_m": math.sqrt(4.0 * c["mdot_ox_kg_s"] * 1.2 * 1500.0 / 2.5e6 / math.pi), "exit_diameter_m": 0.0, "efficiency": 1.0}
    d["nozzle"]["exit_diameter_m"] = 2.0 * d["nozzle"]["throat_diameter_m"]
    sim = motor.simulate(d, {"dt_s": dt, "burn_end_fraction": 0.001}, None, grid_folder)
    R0, mo, rho, L = 0.5 * c["port_diameter_m"], float(c["mdot_ox_kg_s"]), float(c["fuel_density_kg_m3"]), float(c["length_m"])
    wr = wm = 0.0
    for r in sim["records"]:
        Rc = regression.closed_form_radius(law, R0, mo, r["t_s"])
        mfc = rho * 2 * math.pi * Rc * L * regression.rate(law, mo / (math.pi * Rc * Rc))
        wr = max(wr, abs(0.5 * r["port_diameter_m"] - Rc) / Rc)
        wm = max(wm, abs(r["mdot_fuel_kg_s"] - mfc) / mfc)
    t_end = sim["records"][-1]["t_s"]
    Re = regression.closed_form_radius(law, R0, mo, t_end)
    fb_c = rho * math.pi * (Re ** 2 - R0 ** 2) * L
    return {"name": c["name"], "law": c["law_id"], "n": law["n"], "dt_s": dt, "points": len(sim["records"]), "max_rel_R": wr,
            "max_rel_mdot_fuel": wm, "rel_fuel_burned": abs(sim["y_end"][1] - fb_c) / fb_c, "t_end_s": t_end}


def run_closed_form(case: Case, ctx: dict) -> dict:
    tol = case.data["tolerance"]
    rows, points = [], []
    for c in case.data["cases"]:
        r = closed_form_case(c, float(case.data.get("dt_s", 0.001)))
        rows += [(f"{c['name']} R", r["max_rel_R"], tol["port_radius_rel"]), (f"{c['name']} mdot_f", r["max_rel_mdot_fuel"], tol["mdot_fuel_rel"]),
                 (f"{c['name']} fuel burned", r["rel_fuel_burned"], tol["fuel_burned_rel"])]
        law = regression.find(c["law_id"])
        R_end = regression.closed_form_radius(law, 0.5 * c["port_diameter_m"], c["mdot_ox_kg_s"], c["duration_s"])
        points.append({"key": c["name"], "values": {"closed_form_R_end_m": R_end, "a_si": law["a_si"], "n": law["n"]}})
    return {"points": points, "reference": _ref(rows)}


# ----------------------------------------------------------------------------------- V-HYB-02

def mass_run(feed: str, dt: float = 0.001, grid_folder: Any = None) -> dict[str, Any]:
    from . import module
    d = demo_motor(feed)
    vals, _, _ = module.run_simulate(d, {"dt_s": dt}, None, grid_folder)
    mb = vals["mass_balance"]
    return {"feed": feed, "ox_rel": mb["ox_rel"], "fuel_rel": mb["fuel_rel"], "nozzle_rel": mb["nozzle_rel"],
            "vapour_phase_included": mb["vapour_phase_included"], "values": vals}


def run_mass(case: Case, ctx: dict) -> dict:
    tol = float(case.data["tolerance"]["mass_rel"])
    rows, points = [], []
    for f in case.data["feeds"]:
        r = mass_run(f, float(case.data.get("dt_s", 0.001)))
        rows += [(f"{f} {k}", r[k], tol) for k in ("ox_rel", "fuel_rel", "nozzle_rel")]
        n = r["values"]["nominal"]
        points.append({"key": f, "values": {"oxidizer_used_kg": n["oxidizer_used_kg"], "fuel_used_kg": n["fuel_used_kg"]}})
    return {"points": points, "reference": _ref(rows)}


# ----------------------------------------------------------------------------------- V-HYB-03

def n2o_points(case_data: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = []
    for p in case_data["points"]:
        s = n2o.direct_sat(float(p["T_K"]))
        out.append({"T_K": p["T_K"], "p_rel": abs(s.p / (p["p_MPa"] * 1e6) - 1), "rho_l_rel": abs(s.rho_l / p["rho_l_kg_m3"] - 1),
                    "rho_v_rel": abs(s.rho_v / p["rho_v_kg_m3"] - 1),
                    "dh_lv_rel": abs((s.h_v - s.h_l) / ((p["h_v_kJ_kg"] - p["h_l_kJ_kg"]) * 1e3) - 1),
                    "ds_lv_rel": abs((s.s_v - s.s_l) / ((p["s_v_kJ_kgK"] - p["s_l_kJ_kgK"]) * 1e3) - 1)})
    return out


def run_n2o(case: Case, ctx: dict) -> dict:
    tol = case.data["tolerance"]
    rows, points = [], []
    for q in n2o_points(case.data):
        for k in ("p_rel", "rho_l_rel", "rho_v_rel", "dh_lv_rel", "ds_lv_rel"):
            rows.append((f"{q['T_K']} K {k}", q[k], tol[k]))
        s = n2o.direct_sat(float(q["T_K"]))
        points.append({"key": f"{q['T_K']} K", "values": {"p_Pa": s.p, "rho_l": s.rho_l, "rho_v": s.rho_v}})
    tc = n2o.table_check()
    rows.append(("table vs direct", tc["max_rel"], tol["table_vs_direct_rel"]))
    return {"points": points, "reference": _ref(rows)}


# ----------------------------------------------------------------------------------- V-HYB-04

def dyer_points(case_data: Mapping[str, Any]) -> list[dict[str, Any]]:
    inj, up = case_data["injector"], case_data["upstream"]
    area = int(inj.get("holes", 1)) * math.pi * float(inj["diameter_m"]) ** 2 / 4.0
    T1, P1, cd = float(up["T1_K"]), float(up["P1_Pa"]), float(inj["cd"])
    pv = n2o.sat(T1).p
    out = []
    for p in case_data["points"]:
        P2 = P1 - float(p["dp_Pa"])
        f = injector.two_phase(T1, P1, P2, cd, area)
        out.append({"dp_Pa": p["dp_Pa"], "P2_Pa": P2, "two_phase": P2 < pv, "measured_kg_s": p["measured_kg_s"], "dyer_kg_s": f.dyer,
                    "spi_kg_s": f.spi, "hem_kg_s": f.hem, "kappa": f.kappa, "read_error_rel": p.get("read_error_rel"),
                    "rel": abs(f.dyer - p["measured_kg_s"]) / p["measured_kg_s"]})
    return out


def run_dyer(case: Case, ctx: dict) -> dict:
    pend = _pending(case)
    if pend:
        return pend
    tol = case.data["tolerance"]
    pts = dyer_points(case.data)
    tp = [p for p in pts if p["two_phase"]]
    rows = [(f"dP {p['dp_Pa'] / 1e6:.3f} MPa", p["rel"], tol["two_phase_point_rel"]) for p in tp]
    rows += [(f"read error dP {p['dp_Pa'] / 1e6:.3f} MPa", float(p["read_error_rel"]), tol["read_error_rel_max"]) for p in tp]
    ref = _ref(rows)
    if len(tp) < int(tol["points_min"]):
        ref = {"status": "fail", "compared": len(tp), "worst_ratio": 99.0, "summary": f"{len(tp)} two-phase points (need {tol['points_min']})"}
    return {"points": [{"key": f"{p['dp_Pa']:.0f}", "values": {k: p[k] for k in ("dyer_kg_s", "spi_kg_s", "hem_kg_s")}} for p in pts],
            "reference": ref}


# ----------------------------------------------------------------------------------- V-HYB-05

def drain(inputs: Mapping[str, Any], dt: float = 0.001, t_max: float = 30.0, tank: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Self-pressurising tank into a prescribed downstream pressure (the test's chamber-pressure polynomial), RK4 with the
    liquid run-out landed on; then vapour until the tank pressure meets the downstream pressure. `tank`: what to add to the tank (its model)."""
    poly = inputs["chamber_pressure_poly_Pa"]

    def p_down(t: float) -> float:
        v = 0.0
        for c in poly:
            v = v * t + c
        return v

    fd = {"kind": "n2o_blowdown", "tank": {"volume_m3": inputs["tank_volume_m3"], "temperature_K": inputs["T_initial_K"],
                                           "n2o_mass_kg": inputs["n2o_mass_kg"], "wall": {"mass_kg": inputs["tank_wall"]["mass_kg"],
                                                                                         "cp_J_kgK": inputs["tank_wall"]["cp_J_kgK"]}},
          "injector": {"cd": inputs["cd"], "area_m2": inputs["injector_area_m2"], "model": inputs["injector_model"]}}
    fd["tank"].update(tank or {})
    feed = feeds_mod.make(fd)
    phase: dict[str, Any] = {}
    y = feed.init()
    t = 0.0
    out = [{"t_s": 0.0, "p_tank_Pa": feed.state(y, phase, t)["p_tank_Pa"]}]
    runout = None

    n = len(y)
    y = y + [0.0, 0.0]                                                          # what has left: kg and J

    def f(t_, y_):
        dl = feed.deliver(y_[:n], p_down(t_), t_, phase)
        return feed.derivs(y_[:n], dl) + [dl.mdot, dl.mdot * dl.h_out], dl

    while t < t_max:
        d1, dl = f(t, y)
        if dl.mdot <= 0:
            break

        def stepped(h):
            k1 = d1
            y2 = [a + 0.5 * h * b for a, b in zip(y, k1)]
            k2, _ = f(t + 0.5 * h, y2)
            y3 = [a + 0.5 * h * b for a, b in zip(y, k2)]
            k3, _ = f(t + 0.5 * h, y3)
            y4 = [a + h * b for a, b in zip(y, k3)]
            k4, _ = f(t + h, y4)
            return [a + h / 6 * (p + 2 * q + 2 * r + s) for a, p, q, r, s in zip(y, k1, k2, k3, k4)]

        h = dt
        yn = stepped(h)
        if not phase.get("vapour"):
            e0 = feed.events(y[:n], phase)["liquid_runout"]
            e1 = feed.events(yn[:n], phase)["liquid_runout"]
            if e0 > 0 >= e1:
                lo, hi = 0.0, h
                while hi - lo > 1e-7:
                    mid = 0.5 * (lo + hi)
                    if feed.events(stepped(mid)[:n], phase)["liquid_runout"] <= 0:
                        hi = mid
                    else:
                        lo = mid
                h = hi
                yn = stepped(h)
                phase["vapour"] = True
                runout = t + h
        t += h
        y = yn
        st = feed.state(y[:n], phase, t)
        out.append({"t_s": t, **{k: st[k] for k in ("p_tank_Pa", "T_tank_K", "T_vapour_K", "m_oxidizer_kg", "liquid_mass_kg") if k in st}})
        if st["p_tank_Pa"] <= p_down(t) * 1.001:
            break
    return {"series": out, "runout_s": runout, "p0_Pa": out[0]["p_tank_Pa"], "feed": feed, "y": y[:n], "gone_kg": y[n], "gone_J": y[n + 1]}


def _interp(series: list[dict], t: float) -> float:
    for a, b in zip(series, series[1:]):
        if a["t_s"] <= t <= b["t_s"]:
            w = (t - a["t_s"]) / (b["t_s"] - a["t_s"]) if b["t_s"] > a["t_s"] else 0.0
            return a["p_tank_Pa"] + w * (b["p_tank_Pa"] - a["p_tank_Pa"])
    return math.nan


def blowdown_compare(case_data: Mapping[str, Any], dt: float = 0.001, tank: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The test against the tank model the case names (`inputs.tank_model`), or against `tank`. The chamber pressure is a polynomial over the test's own time, so the run ends with the test."""
    i = case_data["inputs"]
    if tank is None and i.get("tank_model"):
        tank = {"model": i["tank_model"], "inner_diameter_m": i["tank_inner_diameter_m"]}
    r = drain(i, dt, tank=tank, **({"t_max": case_data["points"][-1]["t_s"] + 0.05} if tank else {}))
    pts = [{"t_s": p["t_s"], "p_meas_Pa": p["p_Pa"], "p_model_Pa": _interp(r["series"], p["t_s"]), "read_error_rel": p.get("read_error_rel")}
           for p in case_data["points"]]
    tb = case_data.get("burn_time") or {}
    return {"case": case_data["id"], "points": pts, "p0_measured_Pa": case_data["points"][0]["p_Pa"] if case_data["points"] else None,
            "p0_model_Pa": r["p0_Pa"], "burn_time": {"measured_s": tb.get("measured_s"), "model_s": r["runout_s"],
                                                   "read_error_rel": tb.get("read_error_rel")}, "series": [{k: q[k] for k in ("t_s", "p_tank_Pa")} for q in r["series"][::50]],
            "tank_model": (tank or {}).get("model") or "equilibrium"}


def run_blowdown(case: Case, ctx: dict) -> dict:
    pend = _pending(case)
    if pend:
        return pend
    tol = case.data["tolerance"]
    c = blowdown_compare(case.data)
    p0 = c["p0_measured_Pa"]
    rows = []
    for p in c["points"]:
        if p["p_meas_Pa"] >= tol["pressure_floor_of_initial"] * p0:
            rows.append((f"t {p['t_s']:.2f} s", abs(p["p_model_Pa"] / p["p_meas_Pa"] - 1), tol["tank_pressure_rel"]))
            rows.append((f"read error t {p['t_s']:.2f} s", float(p["read_error_rel"]), tol["read_error_rel_max"]))
    tb = c["burn_time"]
    rows.append(("burn time", abs(tb["model_s"] / tb["measured_s"] - 1) if tb["model_s"] else math.inf, tol["burn_time_rel"]))
    return {"points": [{"key": "runout", "values": {"model_s": tb["model_s"]}}], "reference": _ref(rows)}


# ----------------------------------------------------------------------------------- V-HYB-06

def run_laws(case: Case, ctx: dict) -> dict:
    tol = case.data["tolerance"]
    lib = {r["id"]: r for r in regression.library()}
    rows, points = [], []
    for p in case.data["published"]:
        r = lib.get(p["id"])
        if r is None:
            rows.append((p["id"] + " missing", math.inf, tol["a_si_rel"]))
            continue
        if "gox_g_cm2s" in p:
            a_si = 1e-3 * p["a"] * 10 ** (-p["n"])
            lo, hi = 10 * p["gox_g_cm2s"][0], 10 * p["gox_g_cm2s"][1]
        else:
            a_si = 1e-3 * p["a"]
            lo, hi = p["gox_kg_m2s"]
        rows.append((f"{p['id']} a_si", abs(r["a_si"] / a_si - 1), tol["a_si_rel"]))
        rows.append((f"{p['id']} n", abs(r["n"] / p["n"] - 1), tol["a_si_rel"]))
        rows.append((f"{p['id']} range", max(abs(r["gox_min_kg_m2s"] / lo - 1), abs(r["gox_max_kg_m2s"] / hi - 1)), tol["range_rel"]))
        points.append({"key": p["id"], "values": {"a_si": r["a_si"], "n": r["n"]}})
    return {"points": points, "reference": _ref(rows)}


# ----------------------------------------------------------------------------------- V-HYB-07

def pair_props(pair: str) -> dict:
    import json
    from ..core.appinfo import data_dir
    lib = json.loads((data_dir() / "propellants" / "library.json").read_text(encoding="utf-8"))
    rec = next(r for r in lib["hybrid_pairs"] if r["id"] == pair)
    return {"fuel": rec["fuel"], "oxidizer": rec["oxidizer"]}


def cea_values(pair: str, of: float, pc: float, eps: float) -> dict[str, float]:
    from ..propellants import sources
    from ..propellants.module import result_values
    r = sources.cea_point(sources._plain(pair_props(pair)), of, pc, eps=eps)
    v = result_values(r)
    return {q: float(v[q]) for q in grid_mod.QUANTITIES}


def grid_compare(pair: str, n_random: int = 120, seed: int = 19, max_centres: int | None = None) -> dict[str, Any]:
    g = grid_mod.for_pair(pair)
    pts = g.cell_centres()
    if max_centres and len(pts) > max_centres:
        step = len(pts) / max_centres
        pts = [pts[int(i * step)] for i in range(max_centres)]
    rnd = random.Random(seed)
    pts += [(rnd.uniform(g.of[0], g.of[-1]), math.exp(rnd.uniform(g.lpc[0], g.lpc[-1]))) for _ in range(n_random)]
    worst = {q: 0.0 for q in grid_mod.QUANTITIES}
    at = {}
    for of, pc in pts:
        raw, _ = g.raw(of, pc)
        ref = cea_values(pair, of, pc, g.eps_ref)
        for q in grid_mod.QUANTITIES:
            e = abs(raw[q] / ref[q] - 1)
            if e > worst[q]:
                worst[q], at[q] = e, [of, pc]
    return {"pair": pair, "points": len(pts), "cell_centres_included": True, "max_rel": worst, "worst_at": at,
            "code_hash_match": g.doc.get("generator_code_hash") == grid_mod.generator_hash(),
            "generated_by_source": g.doc.get("generated_source"), "cea_version": g.doc.get("cea_version")}


def run_grid(case: Case, ctx: dict) -> dict:
    tol = case.data["tolerance"]
    rows, points = [], []
    for pair in case.data["pairs"]:
        c = grid_compare(pair)
        for q in grid_mod.QUANTITIES:
            rows.append((f"{pair} {q}", c["max_rel"][q], tol[q]))
        if c["points"] < int(case.data["points_min"]):
            rows.append((f"{pair} points", math.inf, 1.0))
        if not c["code_hash_match"]:
            rows.append((f"{pair} code hash", math.inf, 1.0))
        g = grid_mod.for_pair(pair)
        raw, _ = g.raw(5.5, 2.5e6)
        points.append({"key": pair, "values": {q: raw[q] for q in grid_mod.QUANTITIES}})
    return {"points": points, "reference": _ref(rows)}


FIGURE_KINDS = {"hybrid_dyer_injector": "V-HYB-04", "hybrid_blowdown_test": "V-HYB-05"}
OPEN_FAILURES: dict[str, str] = {}              # a case that fails as written stays out of the harness under its failure report's name


def _digitised(case_id: str) -> bool:
    import json
    from ..core.golden import CASES_DIR
    try:
        d = json.loads((CASES_DIR / case_id / "case.yaml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return d.get("reference_status") == "digitised" and bool(d.get("points"))


def register_golden(register) -> None:
    register("hybrid_regression_closed_form", run_closed_form)
    register("hybrid_mass_conservation", run_mass)
    register("hybrid_n2o_saturation", run_n2o)
    register("hybrid_law_library", run_laws)
    register("hybrid_grid_interpolation", run_grid)
    # the two figure-only cases get their runner once their reference is digitised; until then the harness lists them as having
    # no runner (verify_T5 is not failed by a reference that does not exist yet) and verify_T19 X1 and A1 fail on them
    if _digitised("V-HYB-04"):
        register("hybrid_dyer_injector", run_dyer)
    # FR-T19-02 (ADR-019, decision A) kept this case out of the harness while the tank was in equilibrium; the model with liquid and
    # vapour apart passes it as written (T32a, ADR-037 decision 20)
    if _digitised("V-HYB-05") and "V-HYB-05" not in OPEN_FAILURES:
        register("hybrid_blowdown_test", run_blowdown)
