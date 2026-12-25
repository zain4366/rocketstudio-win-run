"""The engine measurements of T21a (tools/run_T21a.py engine; verify_T21a reads what they return from results/T21a/engine.json).

What a mixed motor should do is worked out by segment_sum.py, which imports nothing of the engine. Mach numbers are given with their area ratios, and
verify_T21a solves the relation again itself."""

from __future__ import annotations

import copy
import json
import math
import sys
import tempfile
import time
import types
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "engine" / "tests" / "unit", ROOT / "tools" / "t21a"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import before_t21a as before  # noqa: E402
import segment_sum  # noqa: E402

RIC = ROOT / "engine" / "tests" / "data" / "ric"
SMALL = before.SMALL
THROAT = 0.012
CORES = {"wide_core": [0.024] * 3, "narrow_core": [0.01325] * 3, "very_narrow_core": [0.0123] * 3, "aft_segment_narrow": [0.024, 0.024, 0.024, 0.01325]}      # m


def _rel(a, b) -> float:
    return abs(a / b - 1.0) if b else abs(a)


def solve(inputs: dict, settings: dict | None = None):
    from rocketstudio.solid import checks
    return checks.solve(inputs, settings)


def _keyed(inputs: dict) -> dict:
    """The same motor with a propellant entered for every segment, all of them the motor's own under other names."""
    m = copy.deepcopy(inputs)
    m["more_propellants"] = [dict(copy.deepcopy(m["propellant"]), key=f"s{i + 1}", name=f"Batch {i + 1}") for i in range(min(len(m["segments"]), 8))]
    for i, s in enumerate(m["segments"][:8]):
        s["propellant_key"] = f"s{i + 1}"
    return m


# ----------------------------------------------------------------------------- one propellant (S1)

def _apart(inputs: dict, settings: dict) -> tuple[int, int, float, str]:
    """The motor solved by the old solver and by stack.py with every segment kept apart: (segments, values compared, worst relative difference, of what).

    While the chamber fills, both integrate the same equations with LSODA, whose own error (1e-8) is larger than the difference looked for, and whose
    steps differ with the last bit. So for this comparison both get a tolerance of 1e-12 and give their values at the same instants. Everything after
    the fill is as the app solves it."""
    import scipy.integrate as SI
    from rocketstudio.solid import ballistics, burnback, module, motor, stack, thermo_link
    inp = module.SolidInputs.model_validate(inputs)
    d = inp.model_dump(mode="python")
    d["segments"] = [s.geometry() for s in inp.segments]
    s = motor.settings_in_force(settings)
    geo = burnback.motor_geometry(d["segments"], map_size=s["map_size"], web_steps=s["web_steps"], backend=s["fmm_backend"], free_volume=float(d.get("free_volume_m3", 0.0)))
    nz, prop = motor.make_nozzle(d["nozzle"]), d["propellant"]
    law, gas, rho, eta = motor.make_law(prop), thermo_link.evaluate(prop, 5e6, nz.eps, 101325.0), float(prop["density_kg_m3"]), float(prop.get("combustion_efficiency", 1.0))
    own, n = SI.solve_ivp, len(geo.segments)

    def tight(f, span, y0, **k):
        k.update(rtol=1e-12, atol=[a * 1e-4 for a in k["atol"]], t_eval=np.linspace(0.0, 2.0, 8001))
        return own(f, span, y0, **k)
    worst, what, count = 0.0, "", 0
    for T in (293.0, 318.0):
        kw = dict(ambient_p=101325.0, grain_T=T, transients=bool(s["transients"]), ignition_fraction=float(s["ignition_fraction"]), burn_end_fraction=float(s["burn_end_fraction"]),
                  separation_ratio=float(s["separation_ratio"]))
        if d["nozzle"].get("throat_erosion"):
            kw["erosion"] = dict(d["nozzle"]["throat_erosion"])
        SI.solve_ivp = tight
        try:
            a = ballistics.simulate(geo, law, gas, rho, nz, combustion_efficiency=eta, **kw)
            b = stack.simulate(geo, [stack.Stream(law, gas, rho, eta, str(i)) for i in range(n)], list(range(n)), nz, **kw)
        finally:
            SI.solve_ivp = own
        pairs = []
        for k, x in a.channels.items():
            y = np.asarray(b.channels[k], dtype=float)
            x = np.asarray(x, dtype=float)
            if x.shape != y.shape or not np.array_equal(np.isnan(x), np.isnan(y)):
                return n, count, math.inf, f"{k}: other instants"
            ok = ~np.isnan(x)
            if ok.any():
                pairs.append((k, float(np.max(np.abs(x[ok] - y[ok])) / (np.max(np.abs(x[ok])) or 1.0))))

        def flat(q, p=""):
            for k, v in q.items():
                yield from flat(v, f"{p}{k}.") if isinstance(v, dict) else [(p + k, v)]
        other = dict(flat(b.summary))
        for k, v in flat(a.summary):
            w = other.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and isinstance(w, (int, float)):
                pairs.append((k, abs(v - w) / (abs(v) or 1.0)))
            elif v != w:
                pairs.append((k, math.inf))
        count += len(pairs)
        k, e = max(pairs, key=lambda q: q[1])
        if e >= worst:
            worst, what = e, k
    return n, count, worst, what


def p_same() -> dict:
    from rocketstudio.solid import checks, ric
    demo, rows = checks.demo_motors(), []
    cases: list[tuple[str, dict, dict, list[str]]] = []
    for name in ("BATES x3", "Tubular", "Star", "Finocyl", "Moon", "Rod and tube", "End burner"):
        kinds = ["transients", "hot_cold"] + (["end_burner"] if name == "End burner" else ["map_grain"] if name in ("Star", "Finocyl", "Moon") else [])
        cases.append((name, demo[name], dict(SMALL), kinds))
    cases.append(("BATES x3, classic", demo["BATES x3"], dict(SMALL, transients=False), ["classic", "hot_cold"]))
    for model, rate in (("pressure", 1e-10), ("constant", 2e-4)):
        m = copy.deepcopy(demo["BATES x3"])
        m["nozzle"]["throat_erosion"] = {"material": "graphite", "model": model, "rate": rate, "source": "a test value"}
        cases.append((f"BATES x3, throat erosion ({model})", m, dict(SMALL), ["transients", "throat_erosion"]))
    for f in ("mixed_apcp.ric", "bates_knsb.ric"):
        r = ric.read((RIC / f).read_bytes(), f)
        cases.append((f, r["inputs"], dict(r.get("settings") or {}, **SMALL), ["ric"]))
    for name, m, st, kinds in cases:
        one, per = solve(m, st), solve(_keyed(m), st)
        differs = [k for k in one.values if before.digest(one.values[k]) != before.digest(per.values.get(k)) and k != "by_segment"]
        if one.warnings != per.warnings:
            differs.append("warnings")
        n, count, worst, what = _apart(m, st)
        rows.append({"motor": name, "kinds": kinds, "entered_per_segment_identical": not differs, "differs": differs, "segments": n, "groups": n, "compared": count, "worst_rel": worst, "worst_what": what})
    return {"rows": rows, "method": _apart.__doc__}


# ----------------------------------------------------------------------------- several propellants (S2, S3, S4)

def p_stack() -> dict:
    rows = []
    for name, s in segment_sum.STACKS.items():
        want = segment_sum.solve(s)
        out = {}
        for mode, transients in (("classic", False), ("app", True)):
            v = solve(segment_sum.motor_inputs(s), {"transients": transients}).values
            got = dict(v["nominal"], burnout_s=[r["t_burnout_s"] for r in v["by_segment"]["segments"]])
            out[mode] = {k: max(_rel(a, b) for a, b in zip(got[k], want[k], strict=True)) if isinstance(want[k], list) else _rel(got[k], want[k]) for k in want}
        rows.append({"case": name, "propellants": len(s["propellants"]), "segments": len(s["segments"]), "reference": want, "rel": out["classic"], "rel_with_ignition_and_tail_off": out["app"]})
    return {"rows": rows, "reference": "tools/t21a/segment_sum.py: the classic motor (no ignition fill, no tail-off) solved outside the engine; `rel` compares the app in that mode"}


def _mixed() -> dict[str, dict]:
    """Motors of several propellants for the balances: BATES stacks, a map grain, an end burner ahead of BATES, an eroding throat."""
    from rocketstudio.solid import checks
    demo = checks.demo_motors()
    out = {k: segment_sum.motor_inputs(segment_sum.STACKS[k]) for k in ("different_exponents", "three_propellants", "pressure_ranges")}
    other = dict(segment_sum.motor_inputs(segment_sum.STACKS["three_propellants"])["more_propellants"][1], key="other")
    m = copy.deepcopy(demo["Finocyl"])
    m["more_propellants"] = [other]
    m["segments"] = [dict(m["segments"][0], length_m=0.5 * m["segments"][0]["length_m"]) for _ in range(2)]
    m["segments"][0]["propellant_key"] = "other"
    m["nozzle"] = dict(m["nozzle"], throat_diameter_m=1.15 * m["nozzle"]["throat_diameter_m"], exit_diameter_m=1.15 * m["nozzle"]["exit_diameter_m"])
    out["finocyl of two propellants"] = m
    m = copy.deepcopy(out["different_exponents"])
    m["segments"] = [{"shape": "end_burner", "outer_diameter_m": m["segments"][0]["outer_diameter_m"], "length_m": 0.012, "propellant_key": "p2"}, *m["segments"]]
    m["segments"][2].pop("propellant_key")
    out["end burner ahead of BATES"] = m
    m = copy.deepcopy(out["different_exponents"])
    m["nozzle"]["throat_erosion"] = {"material": "graphite", "model": "pressure", "rate": 1e-10, "source": "a test value"}
    out["different_exponents, eroding throat"] = m
    return out


def p_balance() -> dict:
    rows = []
    for name, m in _mixed().items():
        for mode, transients in (("", True), (", classic", False)):
            v = solve(m, {"transients": transients}).values
            by, n = v["by_segment"], v["nominal"]
            segs, m0 = by["segments"], n["propellant_mass_kg"]
            full = _streams(m, transients)
            rows.append({"motor": name + mode, "segments": len(segs), "propellants": len(by["propellants"]),
                         "impulse_shares_rel": max(_rel(sum(r["total_impulse_Ns"] for r in segs), n["total_impulse_Ns"]), abs(sum(r["impulse_fraction"] for r in segs) - 1.0), full["share"]),
                         "mass_shares_rel": max(_rel(sum(r["propellant_mass_kg"] for r in segs), m0), _rel(sum(p["propellant_mass_kg"] for p in by["propellants"]), m0)),
                         "kn_shares_rel": full["kn"], "segment_mass_worst_rel": full["mass"], "outflow_rel": _rel(n["mass_expelled_kg"] + full["left"], m0 - n["propellant_unburnt_kg"]),
                         "gas_left_in_the_chamber_kg": full["left"]})
    return {"rows": rows, "note": "Kn, gas shares and burnt mass are taken at every instant of the solver"}


def _streams(inputs: dict, transients: bool) -> dict:
    """At every instant the solver has: the segments' Kn against the motor's, each segment's gas integrated over the burn against its propellant, and the
    gas still in the chamber at the end."""
    from rocketstudio.solid import bore, burnback, module, motor
    inp = module.SolidInputs.model_validate(inputs)
    d = inp.model_dump(mode="python")
    d["segments"] = [s.geometry() for s in inp.segments]
    s = motor.settings_in_force({"transients": transients})
    geo = burnback.motor_geometry(d["segments"], map_size=s["map_size"], web_steps=s["web_steps"], backend=s["fmm_backend"], free_volume=float(d.get("free_volume_m3", 0.0)))
    sim = motor.simulate_all(d, geo, s)
    res = sim["runs"]["nominal"]
    f = bore.segment_flow(geo, res, sim["streams"], sim["of_segment"], sim["nozzle"])
    t, kn = f["t"], res.channels["kn"]
    burnt = np.sum(0.5 * (f["made"][:, 1:] + f["made"][:, :-1]) * np.diff(t), axis=1)
    want = np.array([sim["streams"][k].density * (g.volume0 - float(g.volume(f["webs"][k][-1]))) for k, g in zip(sim["of_segment"], geo.segments)])
    left = 0.0
    if transients:                                          # p V / (R T) of the gas that never left: with the last mixture
        from rocketstudio.solid import stack
        RT = stack.Mixture(sim["streams"], sim["nozzle"]).flow(res.shares[:, -1])[0]
        left = float(res.channels["pc_Pa"][-1] * res.channels["free_volume_m3"][-1] / RT)
    return {"kn": float(np.max(np.abs(np.sum(f["area"] / f["At"], axis=0) - kn)) / np.max(kn)), "mass": float(np.max(np.abs(burnt / want - 1.0))),
            "share": float(np.max(np.abs(np.sum(f["share"], axis=0) - 1.0))), "left": left}


def p_convergence() -> dict:
    rows = []
    for name, m in _mixed().items():
        if "eroding" in name:
            continue
        a, b = (solve(m, {"web_steps": n}).values["nominal"] for n in (500, 1000))
        rows.append({"motor": name, "steps": [500, 1000], "impulse_rel": b["total_impulse_Ns"] / a["total_impulse_Ns"] - 1.0, "pc_max_rel": b["pc_max_Pa"] / a["pc_max_Pa"] - 1.0})
    return {"rows": rows}


# ----------------------------------------------------------------------------- core Mach number (M1, M2)

def p_mach() -> dict:
    from rocketstudio.solid import bore, burnback, checks, module, motor
    demo = checks.demo_motors()
    motors = {k: demo[k] for k in ("BATES x3", "Tubular", "Star", "Finocyl", "Moon", "Rod and tube")} | _mixed()
    rows = []
    for name, m in motors.items():
        inp = module.SolidInputs.model_validate(m)
        d = inp.model_dump(mode="python")
        d["segments"] = [s.geometry() for s in inp.segments]
        s = motor.settings_in_force(SMALL)
        geo = burnback.motor_geometry(d["segments"], map_size=s["map_size"], web_steps=s["web_steps"], backend=s["fmm_backend"], free_volume=float(d.get("free_volume_m3", 0.0)))
        sim = motor.simulate_all(d, geo, s)
        f = bore.segment_flow(geo, sim["runs"]["nominal"], sim["streams"], sim["of_segment"], sim["nozzle"])
        for i in range(len(geo.segments)):
            ok = np.flatnonzero(np.isfinite(f["mach"][i]) & (f["area_ratio"][i] >= 1.0))
            pick = ok[np.unique(np.linspace(0, len(ok) - 1, 24).astype(int))] if len(ok) else []
            rows.append({"motor": name, "segment": i + 1, "mixed": len(sim["streams"]) > 1, "points": [[float(f["area_ratio"][i][j]), float(f["gamma"][i][j]), float(f["mach"][i][j])] for j in pick]})
    return {"rows": rows, "published": [{"mach": M, "gamma": g, "area_ratio": float(bore.area_ratio(M, g))} for M, g in ((0.50, 1.2), (0.70, 1.2))]}


def _bore_motor(cores: list[float]) -> dict:
    """BATES segments of the slow test propellant with these cores, forward to aft."""
    m = segment_sum.motor_inputs({"throat": THROAT, "exit": 0.030, "propellants": [segment_sum.SLOW], "segments": [0] * len(cores)})
    m.pop("more_propellants")
    for s, c in zip(m["segments"], cores):
        s["core_diameter_m"] = c
    return m


def p_alert() -> dict:
    """The port-to-throat ratio at the end of ignition decides: (core / 12 mm)^2 and gamma 1.13 give the Mach number by hand (verify_T21a's relation)."""
    from rocketstudio.core import state
    from rocketstudio.io import project_file
    from rocketstudio.recovery import limits
    from rocketstudio.solid import bore, view
    lim0 = limits.resolve_solid(None)["core_mach"]
    want = {"wide_core": "none", "narrow_core": "caution", "very_narrow_core": "strong", "aft_segment_narrow": "caution"}
    rows, kept = [], {}
    for case in want:
        cores = CORES[case]
        v = solve(_bore_motor(cores)).values
        a = bore.alert(v["by_segment"], lim0)
        kept[case] = v
        t, m = v["by_segment"]["curves"]["t_s"], v["by_segment"]["curves"]["core_mach"][len(cores) - 1]
        peak = max((y, x) for x, y in zip(t, m) if y is not None)
        first = min(x for x, y in zip(t, m) if y is not None)
        rows.append({"case": case, "cores_mm": [round(1e3 * c, 1) for c in cores], "level": a["level"], "expected": want[case], "mach": a["mach"], "text": a["text"], "t_s": a["t_s"],
                     # by hand: the last segment sees all the gas and the narrowest port, and the port only gets wider, so the highest value is where the steady burn starts
                     "segment_ok": a["segment"] == len(cores), "time_ok": abs(a["t_s"] - peak[1]) <= 1e-5 and a["t_s"] - first <= 1e-5 and _rel(a["mach"], peak[0]) <= 1e-5})
    narrow = kept["narrow_core"]["by_segment"]
    up = limits.merge(None, {"core_mach": {"warn_above": 0.69}})
    down = limits.merge(None, {"core_mach": {"warn_above": 0.1, "strong_above": 0.4}})
    off = limits.merge(None, {"core_mach": {"enabled": False}})

    def level(stored, by=narrow):
        return bore.alert(by, limits.resolve_solid(stored)["core_mach"])["level"]
    p = project_file.load(ROOT / "examples" / "knsb-dual-deploy.rocketstudio")
    text, hashes = project_file.dumps(p), {m: state.own_hash(p, m) for m in p.modules}
    p.settings.safety = up
    changed = project_file.dumps(p)
    same_hash = {m: state.own_hash(p, m) for m in p.modules} == hashes
    p.settings.safety = limits.merge(up, {"core_mach": {"warn_above": 0.5}})
    page = view.port_flow(kept["narrow_core"], "solved", lim0)["alert"]
    return {"rows": rows, "defaults": {k: lim0[k] for k in ("warn_above", "strong_above")}, "source": page["source"], "raised_limit_clears": level(up) == "none",
            "lowered_limit_raises": level(down) == "strong" and level(down, kept["wide_core"]["by_segment"]) == "caution", "switched_off": level(off) == "off", "result_stays_current": same_hash,
            "stored_only_when_changed": up == {"core_mach": {"warn_above": 0.69}} and changed != text and p.settings.safety is None and project_file.dumps(p) == text,
            "labelled_guidance": "guidance" in page["guidance"] and "not a rule" in page["guidance"]}


# ----------------------------------------------------------------------------- what reads a motor (D1)

def _values_of_two() -> tuple[dict, object]:
    m = segment_sum.motor_inputs(segment_sum.STACKS["different_exponents"])
    m["propellant"]["name"], m["more_propellants"][0]["name"] = "Slow one", "Steep one"
    m["hardware"] = {"dry_mass_kg": 0.5}
    return m, solve(m)


def p_downstream() -> dict:
    from rocketstudio.api import t20
    from rocketstudio.io import eng, rse
    from rocketstudio.mc import propulsion
    from rocketstudio.nozzle import module as nmod
    from rocketstudio.solid import export, module, ric, view
    m, out = _values_of_two()
    v, n, res = out.values, out.values["nominal"], {}

    def impulse(points):
        return sum(0.5 * (a[1] + b[1]) * (b[0] - a[0]) for a, b in zip([[0.0, 0.0], *points], points))
    e = eng.read(export.to_eng(v))[0]
    res["eng_file"] = _rel(impulse([list(q) for q in e["points"]]), n["total_impulse_Ns"]) <= 0.005 and _rel(e["propellant_mass_kg"], n["propellant_mass_kg"]) <= 1e-3
    r = rse.read(export.to_rse(v))[0]
    res["rse_file"] = _rel(impulse([list(q)[:2] for q in r["points"]]), n["total_impulse_Ns"]) <= 0.005 and _rel(r["propellant_mass_kg"], n["propellant_mass_kg"]) <= 1e-3
    c = export.read_csv(export.to_csv(v))
    res["csv_file"] = _rel(impulse(list(zip(c["t_s"], c["thrust_amb_N"]))), n["total_impulse_Ns"]) <= 0.005 and c["pc_Pa"] == n["curves"]["pc_Pa"]
    nz = nmod.solve(nmod.NozzleInputs.model_validate(nmod.default_inputs("solid")), {"solid": v}, {}, None).values
    res["nozzle_page"] = _rel(nz["geometry"]["throat_diameter_m"], m["nozzle"]["throat_diameter_m"]) <= 1e-12 and _rel(nz["operating"]["gamma"], v["thermo"]["gamma"]) <= 1e-12
    block = json.loads(json.dumps(propulsion.case_block(m, v)))
    curve = propulsion.solved_curve(block, {})
    stored = list(zip(n["curves"]["t_s"], n["curves"]["thrust_amb_N"]))
    res["monte_carlo_nominal"] = len(curve) == len(stored) and max(max(abs(a[0] - b[0]) / n["burn_time_s"], abs(a[1] - b[1]) / n["peak_thrust_N"]) for a, b in zip(curve, stored)) <= 1e-9
    fast = propulsion.solved_curve(block, {"motor_rate": 0.05})
    by_hand = copy.deepcopy(m)
    for p in [by_hand["propellant"], *by_hand["more_propellants"]]:
        for q in p["burn_rate"]["ranges"]:
            q["a_m_s_Pa_n"] *= 1.05
    w = solve(by_hand).values["nominal"]
    res["monte_carlo_draws"] = _rel(fast[-1][0], w["burn_time_s"]) <= 1e-6 and _rel(max(f for _, f in fast), w["peak_thrust_N"]) <= 1e-6 and fast[-1][0] < curve[-1][0]
    res["report"] = _report(m, v)
    res["drawings"] = len(view.drawings(m, v, "x", "solved")["drawings"]) == 2 and _drawn(export.to_dxf(v, m), m)
    res["loss_build_up"] = bool(v["delivered"]) and _rel(v["loss_inputs"]["lstar_m"], n["lstar_mean_m"]) <= 1e-12

    class Session:
        kept = None

        def module(self, mid):
            cal = {"model": "solid_bates", "record_id": "fire 1", "level": 0.95, "values": {"n": 0.4}, "parameters": [
                {"id": "a", "value": 2.0e-5, "ci_low": 1.9e-5, "ci_high": 2.1e-5}, {"id": "n", "value": 0.40, "ci_low": 0.39, "ci_high": 0.41}, {"id": "eta_cstar", "value": 0.97, "ci_low": 0.96, "ci_high": 0.98}]}
            td = {"status": "solved", "inputs": {}, "result": {"status": "solved", "values": {"calibration": cal, "records": {}}}}
            return dict(td) if mid == "test_data" else {"status": "solved", "inputs": copy.deepcopy(m), "result": {"status": "solved", "values": v}}

        def set_inputs(self, mid, inputs=None, **_):
            Session.kept = inputs
            return {}
    done = t20.apply(types.SimpleNamespace(session=Session()), {})
    k = Session.kept
    res["calibration_keeps_segments"] = (k["more_propellants"] == m["more_propellants"] and [s.get("propellant_key") for s in k["segments"]] == [s.get("propellant_key") for s in m["segments"]]
                                         and k["propellant"]["burn_rate"]["ranges"][0]["n"] == 0.40 and any("other propellants" in x for x in done["skipped"]))
    size = {"mode": "sizing", "propellant": m["propellant"], "sizing": {"total_impulse_Ns": 1200.0, "burn_time_s": 2.0, "max_pc_Pa": 6.0e6, "grain_od_m": 0.05}}
    a, b = solve(size, SMALL).values, solve(dict(size, more_propellants=m["more_propellants"]), SMALL).values
    res["sizing_drops_segments"] = "more_propellants" not in b["sizing"]["proposed_inputs"] and before.digest(a) == before.digest(b)
    r = ric.read((RIC / "mixed_apcp.ric").read_bytes(), "mixed_apcp.ric")["inputs"]
    res["ric_import_replaces"] = "more_propellants" not in module.SolidInputs.model_validate(r).model_dump(mode="json") and not any("propellant_key" in s for s in r["segments"])
    parts = [p for p in view.section(m, v)["parts"] if p["kind"] == "segment"]
    res["section_names_propellant"] = [p["dimensions"]["Propellant"]["text"] for p in parts] == ["Slow one", "Steep one", "Slow one"]
    bb = view.burnback(v)
    ends = {s["propellant"]: s["levels"][-1]["t_s"] for s in bb["sets"]}
    want = {x["propellant"]: x["t_burnout_s"] for x in bb["segments"]}
    res["burnback_times"] = set(ends) == {"Slow one", "Steep one"} and all(abs(ends[k] - want[k]) <= 2e-3 * want[k] for k in ends) and ends["Steep one"] < ends["Slow one"]
    return res


def _drawn(files: dict, m: dict) -> bool:
    """The CAD files: the section holds a closed line for every segment, the port drawing the core of the first segment."""
    section, port = (files[k].replace("\r", "").split("\n") for k in ("section", "port"))
    return sum(x.strip() in ("LWPOLYLINE", "POLYLINE") for x in section) >= len(m["segments"]) and any(x.strip() in ("CIRCLE", "LWPOLYLINE", "POLYLINE") for x in port)


def _report(m: dict, v: dict) -> bool:
    """The solid motor report of a project that holds the mixed motor names both propellants and the core Mach number."""
    import io
    from pypdf import PdfReader
    from rocketstudio import reports
    from t17_helpers import Box
    from t7_helpers import wait_job
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        box = Box(Path(tmp))
        try:
            box.req("POST", "/v1/project/new", {"name": "Two propellants"})
            box.req("POST", "/v1/project/inputs", {"module": "solid", "inputs": m})
            j = wait_job(box.port, box.req("POST", "/v1/jobs", {"kind": "solid.simulate", "params": {}})[1]["job_id"], timeout=120.0)
            if j["state"] != "done":
                raise RuntimeError(f"solid.simulate: {j}")
            r = reports.build("solid_motor", box.sc, {})
            text = " ".join(" ".join((p.extract_text() or "").split()) for p in PdfReader(io.BytesIO(r["pdf"])).pages)
        finally:
            box.stop()
    return not r.get("errors") and all(x in text for x in ("Slow one", "Steep one", "Share of impulse", "core Mach number", "Rogers"))


# ----------------------------------------------------------------------------- the rest

def p_golden() -> dict:
    from rocketstudio.core import golden
    rep = golden.run(golden.CASES_DIR, golden.GOLDEN_DIR, only=["V-SOL-14", "V-SOL-15"], seed_missing=False)
    rows = []
    for c in rep["cases"]:
        ref, gold = c.get("reference") or {}, c.get("golden") or {}
        ok = ref.get("status") == "pass" and gold.get("status") == "pass"
        rows.append({"case": c.get("id") or c.get("case"), "status": "pass" if ok else "fail", "summary": f"{ref.get('summary')}; golden values: {gold.get('status')}"})
    return {"rows": rows}


def p_unchanged() -> dict:
    """verify_T21a Z1 against tools/t21a/before.json. Another system rounds the last bits of a sine its own way: there the old commit is solved again,
    where the repository's history is at hand."""
    doc = json.loads(before.FILE.read_text(encoding="utf-8"))
    old = doc
    if doc.get("system") != before.system():
        old = before.of_commit(doc["commit"])
    now, rows = before.hashes(), []
    for case, kinds in old["cases"].items():
        rows += [{"case": case, "what": k, "before": h, "now": (now.get(case) or {}).get(k)} for k, h in kinds.items()]
    return {"before_commit": doc["commit"], "system": before.system(), "rows": rows}


def p_speed() -> dict:
    m = segment_sum.motor_inputs({"throat": 0.0125, "exit": 0.031, "propellants": [segment_sum.SLOW, segment_sum.HOT_STEEP], "segments": [0, 1, 0, 1]})
    m["propellant"]["burn_rate"]["sigma_p_per_K"], m["more_propellants"][0]["burn_rate"]["sigma_p_per_K"] = 0.002, 0.0015
    solve(m)                                            # imports and the data files
    took = []
    for _ in range(3):
        t = time.perf_counter()
        v = solve(m).values
        took.append(time.perf_counter() - t)
    return {"mixed_solve_s": sorted(took)[1], "all_s": took, "segments": len(v["by_segment"]["segments"]), "propellants": len(v["by_segment"]["propellants"]), "runs": sum(k in v for k in ("nominal", "hot", "cold"))}


def p_api() -> dict:
    """Every route of the pages with a motor of two propellants, through the sidecar itself."""
    from t6_helpers import req, start, stop
    from t7_helpers import DownEngines, wait_job
    from rocketstudio.io import project_file
    res: dict = {}
    m = segment_sum.motor_inputs(segment_sum.STACKS["different_exponents"])
    m["propellant"]["name"], m["more_propellants"][0]["name"] = "Slow one", "Steep one"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        httpd, sc, _ = start(Path(tmp), engines=DownEngines())
        port = httpd.server_port
        try:
            def put(inputs):
                return req(port, "POST", "/v1/project/inputs", {"module": "solid", "inputs": inputs})

            def simulate():
                j = wait_job(port, req(port, "POST", "/v1/jobs", {"kind": "solid.simulate", "params": {}})[1]["job_id"], timeout=120.0)
                return j["result"]["outcomes"][0]

            def solves():
                return simulate()["status"] == "solved"

            def refusal():
                """Why the motor is not simulated: the app takes every edit and says at the solve what is wrong with it."""
                out = simulate()
                return f"{out['error']['code']}: {out['error']['message']}" if out["status"] == "failed" else ""

            def get(path):
                return req(port, "GET", path)[1]
            req(port, "POST", "/v1/project/new", {"name": "two"})
            put(m)
            res["mixed_solves"] = solves()
            first = json.dumps(get("/v1/project/document"), sort_keys=True)
            bad = copy.deepcopy(m)
            bad["segments"][1]["propellant_key"] = "nobody"
            put(bad)
            why = refusal()
            res["unknown_propellant_refused"] = why.startswith("BAD_INPUTS") and "segment 2" in why and "nobody" in why
            bad = copy.deepcopy(m)
            bad["more_propellants"].append(copy.deepcopy(bad["more_propellants"][0]))
            put(bad)
            why = refusal()
            res["duplicate_name_refused"] = why.startswith("BAD_INPUTS") and "same key" in why
            put(m)
            solves()
            r = get("/v1/solid/review")
            by = r["by_segment"]
            res["review_shares"] = by["mixed"] and abs(sum(x["impulse_fraction"] for x in by["segments"]) - 1.0) <= 1e-9 and [x["propellant"] for x in by["segments"]] == ["Slow one", "Steep one", "Slow one"]
            res["review_kn_pc_by_segment"] = all(len(by["curves"][k]) == 3 and all(len(x) == len(by["curves"]["t_s"]) for x in by["curves"][k]) for k in ("kn", "pc_Pa", "thrust_amb_N")) and r["core_mach"]["level"] == "none"
            pf = get("/v1/solid/port-flow")
            res["port_flow"] = len(pf["segments"]) == 3 and all(len(pf["curves"][k]) == 3 for k in ("core_mach", "port_to_throat", "mass_flux_kg_m2s")) and pf["alert"]["segment"] == 3
            mach = pf["alert"]["mach"]
            bb = get("/v1/solid/burnback")
            res["burnback_by_propellant"] = [s["propellant"] for s in bb["sets"]] == ["Slow one", "Steep one"] and bb["fmm_calls"] == 0

            def limit(patch):
                return req(port, "POST", "/v1/safety/limits", patch)
            levels = [pf["alert"]["level"]]
            for w, s in ((round(mach - 0.05, 3), 0.9), (round(mach - 0.1, 3), round(mach - 0.05, 3))):
                limit({"patch": {"core_mach": {"strong_above": s, "warn_above": w}}})
                levels.append(get("/v1/solid/port-flow")["alert"]["level"])
            res["alert_levels"] = levels == ["none", "caution", "strong"]
            res["alert_follows_limit"] = get("/v1/solid/review")["core_mach"]["level"] == "strong"
            res["limit_change_keeps_result"] = get("/v1/project/status")["modules"]["solid"]["status"] == "solved"
            st, b = limit({"patch": {"core_mach": {"warn_above": 1.4}}})
            st2, b2 = limit({"patch": {"core_mach": {"warn_above": 0.8, "strong_above": 0.6}}})
            res["limit_bad_refused"] = st == 422 and st2 == 422 and "core_mach" in json.dumps(b) and "core_mach" in json.dumps(b2)
            st, b = limit({"reset": True})
            res["limit_reset"] = st == 200 and b["stored"] is None and b["resolved"]["core_mach"] == {"enabled": True, "warn_above": 0.5, "strong_above": 0.7} and get("/v1/solid/port-flow")["alert"]["level"] == "none"
            unused = copy.deepcopy(m)
            for s in unused["segments"]:
                s.pop("propellant_key", None)
            st, _ = put(unused)
            res["unused_propellant_allowed"] = st == 200 and solves() and get("/v1/solid/review")["by_segment"]["mixed"] is False
            for _ in range(4):
                req(port, "POST", "/v1/project/undo")
                if json.dumps(get("/v1/project/document"), sort_keys=True) == first:
                    break
            doc = get("/v1/project/document")
            res["undo_restores"] = [s.get("propellant_key") for s in _solid(doc)["segments"]] == [None, "p2", None]
            old = Path(tmp) / "old.rocketstudio"
            write_old(old)                                 # as the version before T21a saved it
            before_bytes = old.read_bytes()
            req(port, "POST", "/v1/project/open", {"path": str(old), "discard": True})
            pf, rv = get("/v1/solid/port-flow"), get("/v1/solid/review")
            res["old_result_named"] = pf["alert"].get("reason") == "old_result" and "Simulate again" in pf["alert"]["text"] and rv["by_segment"] is None and bool(rv["kpis"])
        finally:
            stop(httpd)
    res["old_project_bytes"] = project_file.dumps(project_file.loads(before_bytes.decode("utf-8"))).encode("utf-8") == before_bytes and b"by_segment" not in before_bytes
    return res


def _solid(doc: dict) -> dict:
    d = json.loads(doc["text"]) if isinstance(doc.get("text"), str) else doc
    return d["modules"]["solid"]["inputs"]


def write_old(path: Path) -> None:
    """A project with a solved motor as the version before T21a saved it: no core Mach numbers in the result."""
    from rocketstudio.core import pipeline
    from rocketstudio.io import project_file
    p = project_file.load(ROOT / "examples" / "knsb-dual-deploy.rocketstudio")
    m = segment_sum.motor_inputs(segment_sum.STACKS["equal_exponent"])
    m.pop("more_propellants")
    for s in m["segments"]:
        s.pop("propellant_key", None)
    p.modules["solid"].inputs = m
    pipeline.solve(p, "solid", use_cache=False)
    p.results["solid"].values.pop("by_segment")
    project_file.save(p, path)


PARTS = [("same", p_same), ("stack", p_stack), ("balance", p_balance), ("convergence", p_convergence), ("mach", p_mach), ("alert", p_alert), ("downstream", p_downstream), ("golden", p_golden),
         ("unchanged", p_unchanged), ("speed", p_speed), ("api", p_api)]
