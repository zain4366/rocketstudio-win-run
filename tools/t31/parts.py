"""What tools/run_T31.py stage "engine" measures for verify_T31, in shares that run side by side. Each function returns a part (or a share of one) of results/T31/engine.json.

restore:<project>    R1  designs brought back from the history, byte for byte, with one undo step
rerun:<group>        R2  stored cases solved again by the app's own engine processes; "cached" counts the solver calls of the same inputs
recorded             R3  what a run of every kind leaves in the history
many                 R4  the Explorer's answers with 5000 runs, asked over HTTP
values               R5  the numbers of the table and of the correlogram against the stored ones
between:<project>    L2  the replay (the page's own code, tools/t31/page_state.mjs) against the flight solver's continuous solution
grain                L4  the drawn propellant against the motor's result and the flight's propellant mass
api:<group>          A1  tools/t31/routes.py
unchanged            Z1  tools/t31/before_t31.py
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import json
import math
import random
import subprocess
import sys
import tempfile
import time
from functools import partial
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t31"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import verify_T31 as V  # noqa: E402

RESTORED = {"solid": ("solid",), "motor_library": ("motor_library", "design", "environment"), "hybrid": ("thermo", "hybrid"), "liquid": ("liquid",)}           # what is solved of a project before its design changes
VIEWS = 5                                                    # each answer of R4 is asked for this often; the slowest counts


def example(name: str):
    from rocketstudio.io import project_file
    return project_file.load(ROOT / "examples" / f"{name}.rocketstudio")


@contextlib.contextmanager
def history():
    from rocketstudio.core.store import RunStore
    with tempfile.TemporaryDirectory(prefix="t31_") as d, RunStore(Path(d) / "runs.sqlite") as s:
        yield s


def solve(p, m, store, **kw):
    from rocketstudio.core import pipeline
    for o in pipeline.solve(p, m, store=store, **kw):
        if o.status == "failed":
            raise RuntimeError(f"{o.module}: {o.error}")


# ----------------------------------------------------------------------------- R1

def _other_numbers(x, k: list[int]):
    """The same inputs with every length, mass and pressure a little larger: another design in every module."""
    if isinstance(x, dict):
        return {a: _other_numbers(b, k) if not (isinstance(b, float) and a.endswith(("_m", "_kg", "_Pa", "_K")) and b > 0) else (k.__setitem__(0, k[0] + 1), b * 1.0137)[1] for a, b in x.items()}
    return [_other_numbers(b, k) for b in x] if isinstance(x, list) else x


def p_restore(name: str) -> dict:
    import hashlib

    from rocketstudio.api.session import ProjectSession
    from rocketstudio.core import snapshot
    from rocketstudio.explore import restore
    from rocketstudio.io import project_file
    rows = []
    with history() as store:
        p = example(name)
        for k, mods in RESTORED.items():
            for m in mods if k in p.modules else ():
                if m in p.modules:
                    solve(p, m, store)
        stored = snapshot.text(snapshot.take(p)).encode()
        for r in store.list(limit=100):
            q, n = copy.deepcopy(p), [0]
            for m in q.modules.values():
                m.inputs = _other_numbers(m.inputs, n)
            q.settings = q.settings.model_copy(update={"mode": "simple", **{k: {"kept": [k, 1.5]} for k in V.KEPT if k != "mode"}})          # what belongs to the person, not to the design
            s = ProjectSession()
            s.open_text(project_file.dumps(q))
            before, steps = s.document(), len(s._undo)
            set_before = json.loads(before)["settings"]
            text_before = snapshot.text(snapshot.take(s.document_copy())).encode()
            restore.put_back(s, store, r["id"])
            after = snapshot.text(snapshot.take(s.document_copy())).encode()
            kept_text = snapshot.text(store.design(store.design_of(r["id"])[0])).encode()
            set_after, undo = json.loads(s.document())["settings"], len(s._undo) - steps
            s.undo()
            rows.append({"project": name, "module": r["module"], "changed_before": text_before != kept_text, "design_equal": after == kept_text == stored, "undone_bytes_equal": s.document() == before, "stored_bytes": len(kept_text), "restored_bytes": len(after),
                         "stored_sha256": hashlib.sha256(kept_text).hexdigest(), "restored_sha256": hashlib.sha256(after).hexdigest(), "undo_steps": undo, "numbers_changed": n[0], "kept": {k: set_after.get(k) == set_before.get(k) and set_before.get(k) is not None for k in V.KEPT}})
    return {"rows": rows}


# ----------------------------------------------------------------------------- R2, R3

def p_rerun(group: str) -> dict:
    """Solved in the app and solved again by its "Run again"."""
    import routes as R
    a, rows = R.App(f"rerun-{group}"), []
    plan = {"flight": (("l1-generic-h", "flight", ("environment", "aero", "design", "recovery", "flight")),), "structures": (("l1-generic-h", "structures", ("structures",)),), "mc": (("l1-generic-h", None, ("mc",)),),
            "solid": (("knsb-dual-deploy", "solid", ("solid",)),), "hybrid": (("hybrid-gox-htpb-regulated", "hybrid", ("thermo", "hybrid")),), "liquid": (("liquid-lox-rp1-pressure-fed", "nozzle", ("liquid", "nozzle")),)}[group]
    try:
        for project, module, wanted in plan:
            a.open(project)
            if module == "structures" and "structures" not in json.loads(a.document())["modules"]:
                a.post("/v1/project/inputs", {"module": "structures", "inputs": {}})
            if module is None:
                a.monte_carlo()
            else:
                a.solve(module)
            if "thermo" in wanted:
                a.solve("thermo")
            for m in wanted:
                i = a.newest(m)["id"]
                r = a.job("/v1/explorer/rerun", {"run": i})
                rows.append({"module": m, "project": project, "identical": r["identical"], "new_run": r["run_id"] != i and a.newest(m)["id"] == r["run_id"], "engines_changed": r["engines_changed"]})
    finally:
        a.close()
    return {"rows": rows}


def p_cached() -> dict:
    """The same inputs a second time: how often a solver was called, and whether the history grew."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    reg, calls, rows = Registry.default(), [0], []

    def counted(fn):
        def f(*a):
            calls[0] += 1
            return fn(*a)
        return f
    for m in reg.ids() if hasattr(reg, "ids") else list(reg._specs):
        if reg._specs[m].solver is not None:
            reg._specs[m] = dataclasses.replace(reg._specs[m], solver=counted(reg._specs[m].solver))
    with history() as store:
        for m, name in (("solid", "knsb-dual-deploy"), ("aero", "l1-generic-h"), ("flight", "l1-generic-h")):
            p = example(name)
            solve(p, m, store)
            if not calls[0]:
                raise RuntimeError(f"{m}: the first solve called no solver")
            q, n, calls[0] = example(name), store.count(), 0
            solve(q, m, store)
            rows.append({"module": m, "solver_calls": calls[0], "same_values": pipeline.canonical_json(q.results[m].values) == pipeline.canonical_json(p.results[m].values), "rows_added": store.count() - n})
    return {"cached": rows}


def p_recorded() -> dict:
    import routes as R
    from rocketstudio.core import snapshot
    a, rows = R.App("recorded"), []

    def look(m: str, whole: str):
        r = next((x for x in a.runs(f"?module={m}&limit=100")["rows"] if x["module"] == m), None)
        if r is None:
            rows.append({"module": m, "in_history": False})
            return
        with a.store() as s:
            run, kept = s.get(r["id"]), s.design_of(r["id"])
            text = snapshot.text(s.design(kept[0])) if kept else None
        rows.append({"module": m, "in_history": True, "design_complete": text == whole, "versions": {"python", "rocketstudio"} <= {k.lower() for k in run["versions"]}, "inputs": isinstance(run["inputs"].get("inputs"), dict) and "upstream" in run["inputs"], "result": bool(run["result"]),
                     "key_results": bool(r["results"]) and all(isinstance(x["value"], (int, float)) for x in r["results"])})
    try:
        a.open("l1-generic-h")
        a.solve("flight")
        whole = a.design_text()
        for m in ("design", "aero", "flight"):
            look(m, whole)
        a.monte_carlo()
        look("mc", a.design_text())
        a.rocket(max_flights=6)
        look("opt", a.design_text())
        a.open("knsb-dual-deploy")
        a.solve("solid")
        look("solid", a.design_text())
        a.open("hybrid-gox-htpb-regulated")
        a.solve("thermo")
        look("thermo", a.design_text())
        a.post("/v1/project/new", {"name": "flow"})
        a.flow()
        look("cfd", a.design_text())
    finally:
        a.close()
    return {"rows": rows}


# ----------------------------------------------------------------------------- R4, R5

def _many(path: Path, runs: int, flights: int) -> None:
    """A history as a busy year leaves it: `flights` flights with their full results and the design, aerodynamics and site runs before them, each with another fin, rail and wind."""
    from rocketstudio.core.store import RunStore
    from rocketstudio.core import snapshot
    rnd = random.Random(31)
    with RunStore(path) as store:
        p = example("l1-generic-h")
        solve(p, "flight", store)
        real = {r["module"]: store.get(r["id"]) for r in store.list(limit=20)}
        store._db.execute("PRAGMA synchronous=OFF")
        design = snapshot.take(p)
        for k in range(runs - store.count()):
            m = "flight" if k < flights else ("aero", "design", "environment")[k % 3]
            d = {**design, "modules": dict(design["modules"])}
            f = 1.0 + 0.4 * rnd.random()
            d["modules"]["design"] = _scaled(design["modules"]["design"], "span_m", f)
            d["modules"]["environment"] = _scaled(design["modules"]["environment"], "length_m", 1.0 + 0.5 * rnd.random())
            r = real[m]
            v = r["result"]
            if m == "flight":
                v = {**v, "summary": {**v["summary"], "apogee_agl_m": v["summary"]["apogee_agl_m"] / f ** 0.5 + rnd.gauss(0, 2.0)}}
            store.record(module=m, kind="solve", status="solved", cache_key=f"{m}{k}", input_hash=f"i{k}", own_input_hash=f"o{k}", inputs={"inputs": d["modules"][m], "upstream": r["inputs"]["upstream"]}, versions=r["versions"], settings=r["settings"],
                         values=v, warnings=r["warnings"], credibility=r["credibility"], project_name=f"rocket {k % 7}", design=d, project_key="k", duration_s=0.1)


def _scaled(x, key: str, f: float):
    if isinstance(x, dict):
        return {k: v * f if k == key and isinstance(v, float) else _scaled(v, key, f) for k, v in x.items()}
    return [_scaled(v, key, f) for v in x] if isinstance(x, list) else x


def p_many() -> dict:
    import routes as R
    with tempfile.TemporaryDirectory(prefix="t31_many_") as d:
        f = Path(d) / "runs.sqlite"
        t = time.perf_counter()
        _many(f, V.MANY_RUNS, 1200)
        built = time.perf_counter() - t
        size = f.stat().st_size
        a = R.App("many", history=f)
    try:
        t = time.perf_counter()
        first = a.runs()
        first_ms, looks = (time.perf_counter() - t) * 1000, 1
        while a.runs()["unread"]:                                # a history that this version has not read yet is read page by page behind the table
            looks += 1
        read_s = time.perf_counter() - t

        def slowest(ask) -> float:
            ms = []
            for k in range(VIEWS):
                t = time.perf_counter()
                ask(k)
                ms.append((time.perf_counter() - t) * 1000)
            return max(ms)
        lists = slowest(lambda k: a.runs(f"?offset={k * 700}&limit=50" + ("&sort=flight.summary.apogee_agl_m&module=flight" if k == 3 else "")))
        words = ("rocket%203", "flight%20generic", "aerodynamics", "%23123", "nothing%20of%20the%20kind")
        finds = slowest(lambda k: a.runs(f"?q={words[k]}"))
        cols = ["design.Fins.span_m", "environment.rail.length_m", "flight.summary.apogee_agl_m", "flight.summary.max_speed_m_s", "aero.margin_cal.launch_alpha0", "design.launch.mass_kg"]
        got = {}

        def plot(k):
            got.update(a.post("/v1/explorer/matrix", {"filter": {"module": "flight"}, "columns": cols}))
        plots, n = slowest(plot), a.runs()["count"]
    finally:
        a.close()
    return {"runs": n, "plotted_runs": len(got["runs"]), "columns": len(got["columns"]), "list_ms": lists, "find_ms": finds, "plot_ms": plots, "asked_each": VIEWS, "first_answer_ms": first_ms, "first_reading_s": read_s, "first_reading_answers": looks,
            "unread_at_first": first["unread"], "history_mb": size / 1e6, "built_s": built}


def _path(x, path: str):
    """The number at a path like a.b[2].c of a stored document."""
    import re
    for k in re.findall(r"[^.\[\]]+", path):
        x = x[int(k)] if isinstance(x, list) else x[k]
    return x


def _part_named(c: dict, name: str):
    for x in c.get("children") or []:
        if x.get("name") == name:
            return x
        if (got := _part_named(x, name)) is not None:
            return got
    return None


def p_values() -> dict:
    """Every number that the table and the correlogram give, read again from the stored rows by a plain reader of its own."""
    from rocketstudio.explore import runs as X
    table, plot, wrong = 0, 0, []
    with history() as store:
        for name, f in (("l1-generic-h", (1.0, 0.8, 1.2, 1.3, 0.9)), ("l2-generic-j", (1.0, 1.1, 0.9, 1.2)), ("knsb-dual-deploy", (1.0, 1.15, 0.9))):
            for k in f:
                p = example(name)
                p.modules["design"].inputs = _scaled(p.modules["design"].inputs, "span_m", k)
                p.modules["environment"].inputs = _scaled(p.modules["environment"].inputs, "length_m", 2.0 - 0.5 * k)
                solve(p, "flight", store)
        while store.runs_without_numbers(X.C.VERSION, 1):
            X.read_new(store)

        def stored(run: dict, column: str):
            """The stored value of a column of run `run`: of the design, of the run's own result or of what it was solved from."""
            head, _, rest = column.partition(".")
            design = store.design(store.design_of(run["id"])[0])["modules"]
            for where in (([run["result"]] if head == run["module"] else []) + [(run["inputs"]["upstream"] or {}).get(head)] + [design.get(head)]):
                if where is None:
                    continue
                try:
                    return _path(where, rest)
                except (KeyError, IndexError, TypeError):
                    pass
            if head == "design":
                part, _, key = rest.partition(".")
                c = _part_named(design["design"]["rocket"], part)
                if c is not None:
                    with contextlib.suppress(KeyError, IndexError, TypeError):
                        return _path(c, key)
            return KeyError
        for r in X.table(store, {}, limit=500)["rows"]:
            run = store.get(r["id"])
            for c in r["inputs"] + r["results"]:
                if isinstance(c["value"], (int, float)) and not isinstance(c["value"], bool):
                    v = stored(run, c["column"])
                    v = len(v) if isinstance(v, list) else v                 # "Segments": how many there are
                    table += 1
                    if v is KeyError or v != c["value"]:
                        wrong.append(f"table, run {r['id']} {c['column']}: {c['value']} for {v}")
        for m in ("flight", "aero", "design"):
            cols = [c["column"] for c in X.axes(store, {"module": m})["columns"] if c["differs"]]
            for k in range(0, len(cols), 6):
                got = X.matrix(store, {"module": m}, cols[k:k + 6])
                for j, i in enumerate(got["runs"]):
                    run = store.get(i)
                    for c in got["columns"]:
                        v = stored(run, c["column"])
                        if c["values"][j] is None:
                            continue
                        plot += 1
                        if v is KeyError or v != c["values"][j]:
                            wrong.append(f"correlogram, run {i} {c['column']}: {c['values'][j]} for {v}")
    return {"table": table, "correlogram": plot, "wrong": wrong[:40], "wrong_count": len(wrong)}


# ----------------------------------------------------------------------------- L2, L4

def page_state(doc: dict, times: list[float]) -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="t31_") as d:
        f = Path(d) / "in.json"
        f.write_text(json.dumps({"doc": doc, "times": times}), encoding="utf-8")
        p = subprocess.run(["node", str(ROOT / "tools" / "t31" / "page_state.mjs"), str(f)], capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    if p.returncode:
        raise RuntimeError(p.stderr[-600:])
    return json.loads(p.stdout)


def p_between(name: str) -> dict:
    """The flight flown once more; its solver's own functions of time at 100 times of the ascent, 100 of the rest and the middles of the 50 longest gaps between two stored samples."""
    from rocketstudio.flight import module as F
    from rocketstudio.flight import replay as R
    from rocketstudio.flight import series as S
    p = example(name)
    solve(p, "flight", None)
    doc, case = R.replay(p), R.inputs_of(p)
    doc["attitude"] = R.attitude(case)
    fl, built, _ = F.run_6dof(case["design"], case["motors"], case["aero"], case["environment"], F.FlightInputs.model_validate(case["inputs"]))
    ser, *_ = F.summary_6dof(fl, built)
    same = S.pack(ser) == case["series"] and doc["attitude"]["same"] is True
    t = np.asarray(doc["t"], float)
    legs = getattr(fl, "legs", None) or [(fl, built, None)]
    ends = [float(m.t1) if m is not None else math.inf for _, _, m in legs]
    rnd, top = random.Random(31), float(t[int(np.argmax(doc["vars"]["altitude"]))])
    gaps = np.argsort(np.diff(t))[::-1][:50]
    times = sorted([rnd.uniform(0.0, top) for _ in range(100)] + [rnd.uniform(top, float(t[-1])) for _ in range(100)] + [float(0.5 * (t[k] + t[k + 1])) for k in gaps])
    times = [x for x in times if x not in set(t.tolist())]
    elev, worst, where, turn, at_turn, axes = float(doc["elevation_m"] or 0.0), 0.0, None, 0.0, None, 0
    off = max(abs(float(legs[0][0].z(float(x))) - elev - a) for x, a in zip(t[:40], doc["vars"]["altitude"][:40]))
    if off > 1e-6:
        raise RuntimeError(f"the solver's height is {off} m off the series at the samples")
    for x, s in zip(times, page_state(doc, times)):
        one = legs[min(int(np.searchsorted(ends, x, side="left")), len(legs) - 1)][0]
        true = (float(one.x(x)), float(one.y(x)), float(one.z(x)) - elev)
        d = math.dist(true, s["at"])
        if d > worst:
            worst, where = d, x
        if not s["hanging"]:
            e = [float(f(x)) for f in (one.e0, one.e1, one.e2, one.e3)]
            n = math.sqrt(sum(q * q for q in e))
            a, b, c, g = (q / n for q in e)
            nose = (2 * (b * g + a * c), 2 * (c * g - a * b), 1 - 2 * (b * b + c * c))
            ang = 2 * math.degrees(math.asin(min(1.0, 0.5 * math.dist(nose, s["nose"]))))
            axes += 1
            if ang > turn:
                turn, at_turn = ang, x
    return {"rows": [{"project": name, "times": len(times), "worst_position_m": worst, "at_s": where, "apogee_m": float(doc["apogee_m"]), "worst_axis_deg": turn, "axis_at_s": at_turn, "axis_times": axes, "samples": len(t), "same_flight": same}]}


def _star_motor():
    """knsb-dual-deploy with a five-pointed star in the place of its round ports: the page draws such a port round, with the same area."""
    p = example("knsb-dual-deploy")
    for k in p.modules["solid"].inputs["segments"]:
        d = float(k["outer_diameter_m"])
        k.update(shape="star", core_diameter_m=None, points=5, tip_radius_m=0.27 * d, valley_radius_m=0.13 * d)
    return p


def p_grain() -> dict:
    """The propellant drawn at 20 times of the burn: in the project's own motor against the motor's result (FR-T31-01; the flight's mass is measured beside it), in a motor from the library against the flight's propellant mass."""
    from rocketstudio.flight import replay as R
    rows = []
    for name, p in (("knsb-dual-deploy", example("knsb-dual-deploy")), ("knsb-dual-deploy, star port", _star_motor()), ("l1-generic-h", example("l1-generic-h")), ("rocketpy-valetudo", example("rocketpy-valetudo")), ("three-stage-model", example("three-stage-model"))):
        solve(p, "flight", None)
        doc = R.replay(p)
        for k, m in enumerate(doc["motors"]):
            g, t0, t1 = doc["grains"][m["grain"]], m["t_ignition_s"], m["t_burnout_s"]
            part = np.linspace(0.02, 0.98, 20)
            times = [float(t0 + a * (t1 - t0)) for a in part]
            drawn = [s["grains"][k] for s in page_state(doc, times)]
            left = np.interp(times, m["left"]["t"], m["left"]["part"]) * m["propellant_kg"]
            row = {"project": name, "motor": m["name"], "kind": "own" if g["kind"] == "own" else "library", "times": len(times)}
            if g["kind"] == "own":
                s = p.results["solid"].values
                c, by = s["nominal"]["curves"], s.get("by_segment") or {}
                if by.get("mixed"):
                    raise RuntimeError("a motor of one propellant is expected here")
                since = np.array(times) - t0
                web, kg = np.interp(since, c["t_s"], c["web_m"]), np.interp(since, c["t_s"], c["propellant_mass_kg"])
                rho = float(s["nominal"]["propellant_mass_kg"]) / g["volume_m3"]
                kgs = np.array([d["volume"] for d in drawn]) * rho
                row.update(worst_web_rel=float(max(abs(w - b) / b for d, b in zip(drawn, web) for w in d["webs"])), worst_volume_rel=float(np.max(np.abs(kgs - kg) / kg)), flight_of_loaded=float(np.max(np.abs(kgs - left)) / m["propellant_kg"]))
            else:
                kgs = np.array([d["volume"] for d in drawn]) * g["density_kg_m3"]
                row.update(worst_web_rel=None, worst_volume_rel=float(np.max(np.abs(kgs - left) / left)))
            rows.append(row)
    return {"rows": rows}


# ----------------------------------------------------------------------------- A1, Z1

def p_api(group: str) -> dict:
    import routes as R
    return R.run_group(group)


def p_unchanged() -> dict:
    """The last bits of a sine differ between systems: elsewhere than where before.json was written the old commit is hashed again."""
    import before_t31 as B
    was = json.loads(B.FILE.read_text(encoding="utf-8"))
    if was["system"] != B.system():
        was = B.of_commit(was["commit"])
    now = B.hashes()
    return {"before_commit": was["commit"], "system": B.system(), "rows": [{"case": c, "what": w, "before": d, "now": (now.get(c) or {}).get(w)} for c, x in was["cases"].items() for w, d in x.items()]}


def _shares() -> list[tuple[str, object]]:
    from routes import FEATURES
    out: list[tuple[str, object]] = [("unchanged", p_unchanged), ("recorded", p_recorded), ("values", p_values), ("grain", p_grain)]
    out += [(f"rerun:{g}", partial(p_rerun, g)) for g in ("structures", "mc", "flight", "hybrid", "liquid", "solid")] + [("rerun:cached", p_cached)]
    out += [(f"between:{n}", partial(p_between, n)) for n in V.BETWEEN_FLIGHTS]
    out += [(f"restore:{n}", partial(p_restore, n)) for n in V.OLD_EXAMPLES]
    out += [(f"api:{g}", partial(p_api, g)) for g in FEATURES]
    return out + [("many", p_many)]


PARTS = _shares()
ALONE = ("many",)                         # measures how long something takes: nothing runs beside it


def join(shares: dict[str, dict]) -> dict:
    """The parts as verify_T31 reads them. A share that failed makes its whole part an error."""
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
            a = out.setdefault("api", {})
            a.update(r["features"])
            if r["wrong"]:
                a.setdefault("wrong", {}).update(r["wrong"])
        else:
            into = out.setdefault(part, {})
            for k, v in r.items():
                into[k] = into.get(k, []) + v
    return out


if __name__ == "__main__":
    for name in sys.argv[1:] or [n for n, _ in PARTS]:
        t0 = time.perf_counter()
        try:
            r = dict(PARTS)[name]()
        except Exception as exc:  # noqa: BLE001
            r = {"error": f"{type(exc).__name__}: {exc}"}
        print(f"{name} ({time.perf_counter() - t0:.1f} s)", json.dumps(r, default=str), flush=True)
