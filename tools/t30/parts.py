"""The measurements of verify_T30, part by part (tools/run_T30.py engine). Every part gives plain numbers; the limits and the verdicts are in tools/verify_T30.py.

A part may come in shares ("gradients:l1-generic-h"): they are worked out side by side and put together by `join`. `python tools/t30/parts.py [share ...]` prints them."""

from __future__ import annotations

import copy
import json
import sys
import time
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t30"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import verify_T30 as V  # noqa: E402
from reference import central, complex_step, data_of, flown, key, quotient, size, variables_of  # noqa: E402


def project(name: str):
    from rocketstudio.io import project_file
    return project_file.load(ROOT / "examples" / f"{name}.rocketstudio")


def _slopes(data: dict, vs: list) -> tuple[dict, dict]:
    """(values, {output: derivative by each of `vs`}) of one run with derivatives."""
    from rocketstudio.opt import chain, variables
    from rocketstudio.opt.ad import twin
    w = twin.world()
    r = chain.evaluate(chain.Twin(w), variables.with_values(data, vs, w.kit.seeds([v.value for v in vs])))
    return {k: float(getattr(r[k], "v", r[k])) for k in V.OUTPUTS}, {k: r[k].d.tolist() if hasattr(r[k], "d") else [0.0] * len(vs) for k in V.OUTPUTS}


def _named(data: dict, names) -> list:
    known = {key(v): v for v in variables_of(data)}
    return [known[n] for n in names]


# ----------------------------------------------------------------------------- gradients

def p_gradients(name: str, share: int, of: int) -> dict:
    """G1, G2: all inputs of the project carry their derivatives in one run; each named input is then moved from outside. Shares take every `of`-th input."""
    data = data_of(name)
    everything = variables_of(data)
    value, slope = _slopes(data, everything)
    rows = []
    for i, v in enumerate(everything):
        if key(v) not in V.INPUTS[name][share::of]:
            continue
        c, z = central(data, v, V.OUTPUTS), complex_step(data, v, V.OUTPUTS)
        rows.append({"project": name, "input": key(v), "size": size(v),
                     "outputs": {k: {"value": value[k], "gradient": slope[k][i], "central": c[k][0] if c[k] else None, "uncertainty": c[k][1] if c[k] else None, "complex_step": z[k]} for k in V.OUTPUTS}})
    return {"rows": rows}


def p_same_values() -> dict:
    """G3: the run with derivatives and the flight of the production code."""
    from rocketstudio.opt import chain
    rows = []
    for name in V.SAME_PROJECTS:
        data = data_of(name, one_law=False)
        run, _ = _slopes(data, [v for v in variables_of(data) if v.value or v.path[-1] != "density"])           # as the table: a material that was never chosen has no small step
        own = chain.evaluate(chain.PRODUCTION, data)
        rows += [{"project": name, "output": k, "run": run[k], "flight": float(own[k])} for k in V.OUTPUTS]
    return {"rows": rows}


def _over(data: dict, names, step: float) -> dict:
    vs = _named(data, names)
    value, slope = _slopes(data, vs)
    rows = []
    for i, v in enumerate(vs):
        q = quotient(lambda x, v=v: flown(data, v, x), v.value, step * size(v), V.FREE_OUTPUTS) or {}
        rows += [{"input": key(v), "output": k, "size": size(v), "value": value[k], "gradient": slope[k][i], "quotient": q.get(k)} for k in V.FREE_OUTPUTS]
    return {"step": step, "rows": rows}


def p_free_solver() -> dict:
    """G4: the motor's inputs with nothing held: every solver chooses its own steps. Where the motor's solver takes another number of them on one side, the distance is halved (FR-T30-01); every distance tried is recorded."""
    from rocketstudio.solid import motor
    data, thin, seen = data_of("knsb-dual-deploy"), motor._keep, []
    vs = _named(data, V.MOTOR_INPUTS)
    value, slope = _slopes(data, vs)

    def counting(n, must=()):
        seen.append(n)
        return thin(n, must)

    def fly(v, x: float) -> tuple[list, dict]:
        seen.clear()
        out = flown(data, v, x)
        return list(seen), out
    rows, tries = [], []
    try:
        motor._keep = counting
        here, _ = fly(vs[0], vs[0].value)
        for i, v in enumerate(vs):
            for halved in range(V.FREE_HALVINGS + 1):
                step = V.FREE_STEP / 2 ** halved
                (n_up, up), (n_down, down) = fly(v, v.value + step * size(v)), fly(v, v.value - step * size(v))
                tries.append({"input": key(v), "step": step, "points": here, "points_up": n_up, "points_down": n_down})
                if n_up == n_down == here:
                    break
            rows += [{"input": key(v), "output": k, "step": step, "size": size(v), "value": value[k], "gradient": slope[k][i], "quotient": (up[k] - down[k]) / (2 * step * size(v))} for k in V.FREE_OUTPUTS]
    finally:
        motor._keep = thin
    return {"step": V.FREE_STEP, "tries": tries, "rows": rows}


def p_ranges() -> dict:
    """G5: the law of KNSB as the example has it, in ranges."""
    return _over(data_of("knsb-dual-deploy", one_law=False), V.RANGES_INPUTS, V.RANGES_STEP)


def p_table_time() -> dict:
    """G6: the table as the page asks for it, with nothing beside it."""
    from rocketstudio.opt import gradients
    rows = []
    for name in V.INPUTS:
        t = time.perf_counter()
        r = gradients.table(project(name))
        rows.append({"project": name, "inputs": len(r["rows"]), "left_out": len(r["left_out"]), "seconds": time.perf_counter() - t})
    return {"rows": rows}


# ----------------------------------------------------------------------------- the rocket

def study(p, changes: list[tuple], goal: dict, limits: list[dict], method: str, flights: int = 150, motors=None) -> dict:
    """`changes`: (start of the part's name, last name of the input, least, most)."""
    from rocketstudio.opt import chain, optimise
    known = optimise.list_variables(chain.complete_inputs(p))
    find = lambda part, last: "ballast" if part == "ballast" else next(v.id for v in known if v.part.startswith(part) and v.path[-1] == last)  # noqa: E731
    return optimise.run(p, {"goal": {"target": None, **goal}, "constraints": [{"min": None, "max": None, **c} for c in limits], "method": method, "max_flights": flights, "motors": motors,
                            "variables": [{"id": find(a, k), "min": lo, "max": hi} for a, k, lo, hi in changes]})


def p_ballast() -> dict:
    """O1: the weight that brings a rocket down to a target, put in the project and flown by the project's own Flight module (3-DOF, the engine of the search)."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.schema import ModuleData
    from rocketstudio.opt import module

    def apogee(p) -> float:
        q = p.model_copy(deep=True)
        q.results = {}
        q.modules["flight"] = ModuleData(inputs={**(q.modules["flight"].inputs if "flight" in q.modules else {}), "engine": "3dof"})
        o = pipeline.solve(q, "flight", use_cache=False)[-1]
        if o.status != "solved":
            raise RuntimeError(f"{o.module}: {o.error}")
        return float(q.results["flight"].values["summary"]["apogee_agl_m"])
    p, target, rows = project("l1-generic-h"), 600.0, []
    for method in V.METHODS:
        r = study(p, [("ballast", "ballast", 0.0, 0.5)], {"key": "apogee_m", "kind": "target", "target": target}, [{"key": "stability_cal", "min": 1.0}], method)
        q = p.model_copy(deep=True)
        for m, inputs in module.apply_changes(p, "rocket", r).items():
            q.modules[m] = ModuleData(inputs=inputs)
        rows.append({"method": method, "ballast_kg": r["best"]["variables"][0]["after"], "apogee_flown_m": apogee(q), "rockets": r["flights"], "status": r["status"]})
    return {"target_m": target, "apogee_before_m": apogee(p), "rows": rows}


CASES = {
    "apogee of an L1 rocket, four numbers of fins and nose": ("l1-generic-h", {"key": "apogee_m", "kind": "max"}, [{"key": "stability_cal", "min": 1.5}],
                                                              [("Fins", "span_m", 0.05, 0.14), ("Fins", "root_chord_m", 0.08, 0.22), ("Fins", "sweep_m", 0.0, 0.15), ("Nose", "length_m", 0.13, 0.39)]),
    "apogee of the KNSB rocket, two of its fins and its throat": ("knsb-dual-deploy", {"key": "apogee_m", "kind": "max"}, [{"key": "stability_cal", "min": 1.5, "max": 3.0}, {"key": "max_pressure_Pa", "max": 7e6}],
                                                                  [("Fins", "span_m", 0.06, 0.16), ("Fins", "tip_chord_m", 0.03, 0.15), ("Solid", "throat_diameter_m", 0.0105, 0.0135)]),
    "mass of an L3 rocket, four numbers of fins and booster": ("l3-generic-m", {"key": "liftoff_mass_kg", "kind": "min"}, [{"key": "stability_cal", "min": 1.5}, {"key": "landing_speed_m_s", "max": 8.0}],
                                                               [("Fins", "span_m", 0.12, 0.35), ("Fins", "root_chord_m", 0.2, 0.5), ("Fins", "thickness_m", 0.003, 0.008), ("Booster", "length_m", 1.2, 1.8)]),
}


def p_optimisers(case: str) -> dict:
    """O2, O3: one study by both methods from the same start, within the same ranges and limits."""
    name, goal, limits, changes = CASES[case]
    row = {"case": case, "goal": goal["kind"]}
    for method in V.METHODS:
        r = study(project(name), changes, goal, limits, method)
        b = r["best"]
        row["before"] = r["before"][goal["key"]]
        row[method] = {"value": b["values"][goal["key"]], "rockets": r["flights"], "seconds": r["seconds"], "status": r["status"],
                       "constraints": [{**c, "value": b["values"][c["key"]]} for c in r["constraints"]], "variables": [{"id": f"{v['part']}|{v['label']}", "value": v["after"], "min": v["min"], "max": v["max"]} for v in b["variables"]]}
    return {"cases": [row]}


def p_motor_choice() -> dict:
    """O3: three motors tried in one study against a study of each motor alone."""
    import routes
    from rocketstudio.io import project_file
    p = project_file.loads(project_file.dumps(routes.three_motors()))
    changes = [("Fins", "span_m", 0.06, 0.15), ("Fins", "root_chord_m", 0.08, 0.2)]
    goal, limits = {"key": "apogee_m", "kind": "max"}, [{"key": "stability_cal", "min": 1.0}]
    ids = [c["id"] for c in p.modules["motor_library"].inputs["configurations"]]
    r = study(p, changes, goal, limits, "derivative_free", 120, ids)
    return {"chosen": r["motor"], "rows": [{"motor": i, "best_alone": study(p, changes, goal, limits, "derivative_free", 60, [i])["best"]["values"]["apogee_m"]} for i in ids]}


# ----------------------------------------------------------------------------- the engine

def _liquid(oxidizer: str, fuel: str, of: float, pc: float, eps: float):
    p = project("liquid-lox-rp1-pressure-fed")
    m = p.modules["liquid"].inputs
    m["propellant"].update(oxidizer=oxidizer, fuel=fuel)
    m["operating"].update(of=of, pc_Pa=pc, eps=eps)
    return p


def p_best_of() -> dict:
    """E1: the mixture ratio with the largest vacuum impulse, by the engine study and by the Propellants page's sweep over the same range."""
    from rocketstudio.opt import engine_opt
    from rocketstudio.propellants import sweep
    rows = []
    for ox, fuel, of, pc, eps in (("LOX", "RP-1", 2.2, 7e6, 40.0), ("LOX", "LH2", 5.0, 7e6, 40.0), ("NTO", "MMH", 1.6, 1e6, 40.0), ("LOX", "ethanol", 1.4, 2.4e6, 4.0)):
        p, lo, hi = _liquid(ox, fuel, of, pc, eps), 0.5 * of, 2.0 * of
        r = engine_opt.run(p, {"engine": "liquid", "goal": "isp_vac_s", "variables": [{"id": "of", "min": lo, "max": hi}], "max_points": 60})
        s = sweep.run({"kind": "of", "propellants": engine_opt.subject(p, "liquid").propellants, "of": {"min": lo, "max": hi, "n": 41}, "pc_Pa": {"values": [pc]}, "objective": "Isp_vac_s", "eps": eps})
        o = s["optimum"][0]
        rows.append({"pair": f"{ox}/{fuel}", "of": r["best"]["x"]["of"], "engines": r["points"], "sweep_of": o["of"], "sweep_at_edge": bool(o.get("at_edge"))})
    return {"rows": rows}


def p_best_expansion() -> dict:
    """E2: with a lossless nozzle the best one expands to the outside pressure. (With losses it ends at that pressure over the efficiency: engine/tests/unit/test_t30_engine.py.)"""
    from rocketstudio.opt import engine_opt
    rows = []
    for case, ambient in (("LOX/RP-1 at sea level", 101325.0), ("LOX/ethanol at 3 km", 70109.0), ("GOX/HTPB hybrid at sea level", 101325.0)):
        if "hybrid" in case:
            kind, p = "hybrid", project("hybrid-gox-htpb-regulated")
            p.modules["hybrid"].inputs["nozzle"] = {**(p.modules["hybrid"].inputs.get("nozzle") or {}), "efficiency": 1.0}
        else:
            kind, p = "liquid", _liquid("LOX", case.split()[0].split("/")[1], 2.2 if "RP-1" in case else 1.4, 3e6, 5.0)
            m = p.modules["liquid"].inputs
            m["efficiency"] = {**(m.get("efficiency") or {}), "nozzle": 1.0}
            m["operating"]["ambient_p_Pa"] = ambient
        e = engine_opt.subject(p, kind)
        if e.eta_n != 1.0 or abs(e.ambient - ambient) > 1.0:
            raise RuntimeError(f"{case}: nozzle efficiency {e.eta_n}, outside pressure {e.ambient}")
        now = (e.quick() or e.now())["eps"]
        r = engine_opt.run(p, {"engine": kind, "goal": "isp_s", "variables": [{"id": "eps", "min": 1.5, "max": max(12.0, 2.5 * now)}], "max_points": 60})
        rows.append({"case": case, "eps": r["best"]["x"]["eps"], "exit_pressure_Pa": r["best"]["values"]["exit_pressure_Pa"], "ambient_pressure_Pa": e.ambient})
    return {"rows": rows}


GRID = {"liquid": (4, 4, 2), "hybrid": (4, 4, 1)}


def _engine_project(kind: str):
    import routes
    from rocketstudio.io import project_file
    return project_file.loads(project_file.dumps(routes.with_engine(kind)))


def _coupled_ranges(kind: str):
    from rocketstudio.opt import engine_opt
    p = _engine_project(kind)
    e = engine_opt.subject(p, kind)
    now = e.quick() or {k: e.now()[k] for k in engine_opt.VARIABLES}
    return p, engine_opt.default_ranges(now, e, "apogee_m")


def p_coupled(kind: str) -> dict:
    """E3, first half: the engine with the highest apogee, by the study."""
    from rocketstudio.opt import engine_opt
    p, ranges = _coupled_ranges(kind)
    r = engine_opt.run(p, {"engine": kind, "goal": "apogee_m", "variables": [{k: v[k] for k in ("id", "min", "max")} for v in ranges], "max_points": 60})
    return {"rows": [{"engine": kind, "apogee_m": r["flight"]["after"]["apogee_m"], "x": r["best"]["x"], "points": r["points"], "seconds": r["seconds"], "before_m": r["flight"]["before"]["apogee_m"]}]}


def p_coupled_grid(kind: str, share: int, of: int) -> dict:
    """E3, second half: engines on a grid over the same ranges, each sized and flown one by one; the pressure is worth most at the end of its range, so the grid has that end."""
    from rocketstudio.opt import engine_opt
    p, ranges = _coupled_ranges(kind)
    e, rocket = engine_opt.subject(p, kind), engine_opt.Rocket(p)
    e.watch = engine_opt.Watch()
    lo, hi = ({v["id"]: v[side] for v in ranges} for side in ("min", "max"))
    at = lambda k, i, n: hi[k] if n == 1 else lo[k] + (hi[k] - lo[k]) * (i / (n - 1) if k == "pc_Pa" else (i + 0.5) / n)  # noqa: E731
    a, b, c = GRID[kind]
    best, lost = None, []
    points = [(i, j, k) for i in range(a) for j in range(b) for k in range(c)][share::of]
    for i, j, k in points:
        x = {"of": at("of", i, a), "eps": at("eps", j, b), "pc_Pa": at("pc_Pa", k, c)}
        try:
            y = rocket.fly(e.sized(x)[1])["apogee_m"]
        except Exception as exc:  # noqa: BLE001 - an engine of the grid that cannot be built is written down
            lost.append({**x, "error": str(getattr(exc, "message", None) or exc)[:120]})
            continue
        if best is None or y > best[0]:
            best = (y, x)
    return {"grid": [{"engine": kind, "apogee_m": best and best[0], "x": best and best[1], "points": len(points), "lost": lost}]}


# ----------------------------------------------------------------------------- the app, the published cases, projects from before

def p_api(group: str) -> dict:
    """A1, D1: the routes asked as the page asks them (routes.py), a share of the features in an app of its own."""
    import routes
    r = routes.run_group(group)
    return {"features": r["features"], "apply": r["apply"], "wrong": r["wrong"]}


def p_golden() -> dict:
    from rocketstudio.core import golden
    rep = golden.run(golden.CASES_DIR, golden.GOLDEN_DIR, only=list(V.GOLDEN_CASES), seed_missing=False)
    rows = []
    for c in rep["cases"]:
        ref, gold = c.get("reference") or {}, c.get("golden") or {}
        rows.append({"id": c.get("id") or c.get("case"), "status": "pass" if ref.get("status") == gold.get("status") == "pass" else "fail", "summary": f"{ref.get('summary')}; golden values: {gold.get('status')}"})
    return {"cases": rows}


def p_unchanged() -> dict:
    """Z1. The last bits of a sine differ between systems: elsewhere than where before.json was written the old commit is hashed again."""
    import before_t30 as B
    was = json.loads(B.FILE.read_text(encoding="utf-8"))
    if was["system"] != B.system():
        was = B.of_commit(was["commit"])
    now = B.hashes()
    return {"before_commit": was["commit"], "system": B.system(), "rows": [{"case": c, "what": w, "before": d, "now": (now.get(c) or {}).get(w)} for c, x in was["cases"].items() for w, d in x.items()]}


def finished_projects() -> dict[str, str]:
    """{all, motors}: the L3 rocket and a liquid engine with a finished rocket study, engine study, sensitivity table and a small Monte Carlo with its sensitivity; an L1 rocket with three motors, nothing optimised yet."""
    import routes
    a, out = routes.App("e2e"), {}
    try:
        a.open(routes.with_engine("liquid"))
        a.monte_carlo()
        a.rocket(max_flights=60)
        a.engine(engine="liquid", goal="isp_s")
        a.study("sensitivity")
        s = a.state()
        if wrong := {k: s[k]["status"] for k in ("rocket", "engine", "sensitivity") if s[k]["status"] != "current"}:
            raise RuntimeError(f"a later study made an earlier one outdated: {wrong}")
        out["all"] = a.text()
        a.open(routes.three_motors())
        out["motors"] = a.text()
    finally:
        a.close()
    return out


# ----------------------------------------------------------------------------- the shares and how they come together

def _shares() -> list[tuple[str, object]]:
    from routes import FEATURES
    out: list[tuple[str, object]] = [(f"coupled_grid:{k} {i}", partial(p_coupled_grid, k, i, 4)) for k in V.COUPLED_ENGINES for i in range(4)]
    out += [(f"coupled:{k}", partial(p_coupled, k)) for k in V.COUPLED_ENGINES]
    out += [(f"optimisers:{c}", partial(p_optimisers, c)) for c in CASES]
    out += [(f"gradients:{n} {i}", partial(p_gradients, n, i, 4 if n == "knsb-dual-deploy" else 2)) for n in V.INPUTS for i in range(4 if n == "knsb-dual-deploy" else 2)]
    out += [(f"api:{g}", partial(p_api, g)) for g in FEATURES]
    out += [("same_values", p_same_values), ("free_solver", p_free_solver), ("ranges", p_ranges), ("ballast", p_ballast), ("motor_choice", p_motor_choice), ("best_of", p_best_of), ("best_expansion", p_best_expansion), ("golden", p_golden),
            ("unchanged", p_unchanged), ("table_time", p_table_time)]
    return out


PARTS = _shares()
ALONE = ("table_time",)                  # measures how long something takes: nothing runs beside it


def join(shares: dict[str, dict]) -> dict:
    """The parts as verify_T30 reads them. A share that failed makes its whole part an error."""
    out: dict[str, dict] = {}
    for name, r in shares.items():
        part = name.partition(":")[0]
        if r.get("error"):
            out[part] = {"error": f"{name}: {r['error']}"}
        elif (out.get(part) or {}).get("error"):
            continue
        elif ":" not in name:
            out[part] = r
        elif part == "api":
            a, d = out.setdefault("api", {}), out.setdefault("apply", {"rows": []})
            for k, ok in r["features"].items():
                a[k] = ok and a.get(k, True)
            if r["wrong"]:
                a.setdefault("wrong", {}).update(r["wrong"])
            if "error" not in d:
                d["rows"] += r["apply"]
        else:
            into = out.setdefault(part, {})
            for k, v in r.items():
                into[k] = into.get(k, []) + v
    grid = out.pop("coupled_grid", None)
    c = out.get("coupled")
    if grid is not None and c is not None and "error" not in c:
        if grid.get("error"):
            out["coupled"] = grid
        else:
            for row in c["rows"]:
                g = [q for q in grid["grid"] if q["engine"] == row["engine"]]
                flown_ = [q for q in g if q["apogee_m"] is not None]
                top = max(flown_, key=lambda q: q["apogee_m"], default={})
                row.update(grid_apogee_m=top.get("apogee_m"), grid_x=top.get("x"), grid_points=sum(q["points"] - len(q["lost"]) for q in g), grid_lost=sum(len(q["lost"]) for q in g))
    return out


if __name__ == "__main__":
    for name in sys.argv[1:] or [n for n, _ in PARTS]:
        print(name, json.dumps(copy.deepcopy(dict(PARTS)[name]()), indent=1, default=str))
