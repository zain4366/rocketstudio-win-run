"""The routes of the Optimize page asked the way the page asks them (verify_T30 A1, D1, and the raw material of tools/run_T30.py stage "api"): the development sidecar with its real engine processes, one per group, over HTTP.

`python tools/t30/routes.py [group ...]` prints one line per feature. Each feature is a function that returns True, or a text that says what was wrong."""

from __future__ import annotations

import copy
import csv
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
TOKEN = "t30" * 16


class App:
    """A sidecar of its own with a data folder of its own: the source's, or `program` (tools/t30/built.py)."""

    def __init__(self, name: str, program: list[str] | None = None):
        self.dir = Path(tempfile.mkdtemp(prefix=f"t30-{name}-"))
        env = {**os.environ, "ROCKETSTUDIO_TOKEN": TOKEN, "ROCKETSTUDIO_USER_DATA": str(self.dir / "user"), "ROCKETSTUDIO_LOG_DIR": str(self.dir / "logs"), "PYTHONPATH": str(ROOT / "engine"), "PYTHONUTF8": "1"}
        self.log = open(self.dir / "server.txt", "w+", encoding="utf-8")
        self.proc = subprocess.Popen(program or [sys.executable, "-m", "rocketstudio.api"], env=env, stdout=self.log, stderr=subprocess.STDOUT, cwd=ROOT)
        self.port, self.events, self.applied = None, [], []
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(600):
            m = re.search(r"ROCKETSTUDIO_READY (\{.*\})", (self.dir / "server.txt").read_text(encoding="utf-8"))
            if m:
                self.port = json.loads(m.group(1))["port"]
                return
            if self.proc.poll() is not None:
                break
            time.sleep(0.1)
        raise RuntimeError((self.dir / "server.txt").read_text(encoding="utf-8")[-2000:])

    def close(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def ask(self, method: str, path: str, body=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, data=None if body is None else json.dumps(body).encode(), headers={"X-RS-Token": TOKEN, "Content-Type": "application/json"})
        try:
            with self.opener.open(r, timeout=180) as f:
                return f.status, json.loads(f.read() or b"null")
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {"raw": raw[:300].decode("utf-8", "replace")}

    def get(self, path: str):
        s, v = self.ask("GET", path)
        assert s == 200, (path, s, v)
        return v

    def post(self, path: str, body=None):
        s, v = self.ask("POST", path, body or {})
        assert s in (200, 202), (path, s, v)
        return v

    def refused(self, path: str, body=None) -> dict:
        s, v = self.ask("POST", path, body or {})
        assert 400 <= s < 500, (path, s, v)
        return v.get("error") or v

    # ------------------------------------------------------------------------- the project
    def open(self, project) -> None:
        """An example's name or a project."""
        from rocketstudio.io import project_file
        if isinstance(project, str):
            path = ROOT / "examples" / f"{project}.rocketstudio"
        else:
            path = self.dir / f"p{time.time_ns()}.rocketstudio"
            project_file.save(project, path)
        self.post("/v1/project/open", {"path": str(path)})

    def inputs_text(self) -> str:
        """Every module's inputs as the project file holds them."""
        d = json.loads(self.get("/v1/project/document")["text"])
        return json.dumps({m: x.get("inputs") for m, x in d["modules"].items()}, sort_keys=True)

    def module(self, name: str) -> dict:
        return self.get(f"/v1/project/module/{name}")

    def wait(self, job: str, each=None) -> dict:
        while True:
            v = self.get(f"/v1/jobs/{job}")
            if v["state"] in ("done", "failed", "cancelled"):
                return v
            if each is not None and each(v):
                each = None
            time.sleep(0.05)

    def solve(self, module: str) -> dict:
        j = self.wait(self.post("/v1/project/solve", {"module": module})["job_id"])
        assert j["state"] == "done", j
        r = self.module(module)["result"]
        assert r["status"] == "solved", r
        return r

    # ------------------------------------------------------------------------- the optimiser
    def state(self) -> dict:
        return self.get("/v1/opt/state")

    def rocket(self, each=None, **changes) -> dict:
        """The suggested study with `changes`, run; the stored result."""
        now = self.get("/v1/project/module/opt").get("inputs") or {}
        st = {**self.state()["rocket"]["suggested"], **changes}
        self.post("/v1/opt/inputs", {"inputs": {**now, "rocket": st}})
        return self.study("rocket", each)

    def engine(self, each=None, **settings) -> dict:
        now = self.get("/v1/project/module/opt").get("inputs") or {}
        self.post("/v1/opt/inputs", {"inputs": {**now, "engine": settings}})
        return self.study("engine", each)

    def study(self, what: str, each=None) -> dict:
        r = self.post("/v1/opt/run", {"what": what})
        j = self.wait(r["job_id"], each)
        assert j["state"] in ("done", "cancelled"), j                      # a cancelled study keeps its best design
        s = self.state()[what]
        assert s["result"], s
        return s["result"]

    def monte_carlo(self) -> dict:
        """A small Monte Carlo of three spreads with its sensitivity; the spreads that were set."""
        on = {k: {"on": k in ("thrust_scale", "structure_mass", "rail_inclination")} for k in ("wind_speed", "wind_direction", "thrust_scale", "burn_time", "drag_scale", "structure_mass", "structure_cg", "rail_inclination", "rail_heading", "fin_cant", "chute_cd", "chute_delay")}
        self.post("/v1/project/inputs", {"module": "mc", "inputs": {"runs": 10, "parameters": on, "sensitivity": {"on": True, "base_runs": 16, "bootstrap": 100}}})
        j = self.wait(self.post("/v1/mc/run")["job_id"])
        assert j["state"] == "done", j
        return on

    def text(self) -> str:
        """The project as its file holds it, with every result."""
        path = self.dir / f"t{time.time_ns()}.rocketstudio"
        self.post("/v1/project/save", {"path": str(path)})
        return path.read_text(encoding="utf-8")


def example(name: str):
    from rocketstudio.io import project_file
    return project_file.load(ROOT / "examples" / f"{name}.rocketstudio")


def with_engine(kind: str):
    """The L3 rocket with the engine it could fly: a 1.8 kN LOX/ethanol engine burning 5 s, or the oxygen hybrid of the examples."""
    p = example("l3-generic-m")
    if kind == "liquid":
        m = example("liquid-lox-rp1-pressure-fed").modules["liquid"]
        m.inputs["target"]["value"], m.inputs["tanks"]["burn_time_s"], m.inputs["propellant"]["fuel"], m.inputs["operating"]["of"] = 1800.0, 5.0, "ethanol", 1.2
        p.modules["liquid"] = m
    else:
        p.modules["hybrid"] = example("hybrid-gox-htpb-regulated").modules["hybrid"]
    return p


def near(a, b, rel: float) -> bool:
    return a is not None and b is not None and abs(a - b) <= rel * max(abs(b), 1e-12)


def var(state: dict, name: str, part: str | None = None) -> dict:
    """A row of the variables table from the list the page offers."""
    v = [c for c in state["rocket"]["catalog"] if (c["id"] == name or c["id"].endswith(name)) and (part is None or c["part"] == part)]
    assert v, (name, sorted(c["id"] for c in state["rocket"]["catalog"]))
    return {"id": v[0]["id"], "on": True, "min": v[0]["min"], "max": v[0]["max"]}


FEATURES: dict[str, dict] = {}


def feature(group: str):
    def put(fn):
        FEATURES.setdefault(group, {})[fn.__name__] = fn
        return fn
    return put


# ----------------------------------------------------------------------------- what is refused, and why

@feature("said")
def no_rocket_said(a: App):
    a.post("/v1/project/new", {"name": "empty"})
    w, e = a.state()["rocket"]["why"], a.refused("/v1/opt/run", {"what": "rocket"})
    return (w["code"], e["code"]) == ("NO_ROCKET", "NO_ROCKET") and bool(w["fix"]) or (w, e)


@feature("said")
def no_motor_said(a: App):
    p = example("l1-generic-h")
    p.modules["motor_library"].inputs = {**p.modules["motor_library"].inputs, "configurations": [], "active": None}
    a.open(p)
    w, e = a.state()["rocket"]["why"], a.refused("/v1/opt/run", {"what": "rocket"})
    return (w["code"], e["code"]) == ("NO_MOTOR", "NO_MOTOR") or (w, e)


@feature("said")
def quick_mode_said(a: App):
    p = example("l1-generic-h")
    p.modules["design"].inputs = {**p.modules["design"].inputs, "quick": {"enabled": True, "mass_kg": 1.0, "diameter_m": 0.055, "cd": 0.5}}
    a.open(p)
    w = a.state()["rocket"]["why"]
    return w["code"] == "QUICK_MODE" or w


@feature("said")
def variables_listed(a: App):
    a.open("l1-generic-h")
    c = a.state()["rocket"]["catalog"]
    ids = [v["id"] for v in c]
    return len(c) > 20 and len(set(ids)) == len(ids) and all(v["part"] and v["label"] and v["kind"] and v["max"] > v["min"] and v["value"] is not None for v in c) or c


@feature("said")
def bad_bounds_refused(a: App):
    v = var(a.state(), ":span_m")
    e = a.refused("/v1/opt/inputs", {"inputs": {"rocket": {"variables": [{**v, "min": v["max"], "max": v["min"]}]}}})
    return "above the smallest" in e["message"] or e


@feature("said")
def unknown_variable_refused(a: App):
    e = a.refused("/v1/opt/inputs", {"inputs": {"rocket": {"variables": [{"id": "design:gone:span_m", "on": True, "min": 0.1, "max": 0.2}]}}})
    return e["code"] == "UNKNOWN_VARIABLE" or e


@feature("said")
def no_variable_refused(a: App):
    a.post("/v1/opt/inputs", {"inputs": {"rocket": {"variables": [{**var(a.state(), ":span_m"), "on": False}]}}})
    e = a.refused("/v1/opt/run", {"what": "rocket"})
    return e["code"] == "NO_VARIABLES" and bool(e["fix"]) or e


@feature("said")
def engine_no_engine_said(a: App):
    e, w = a.refused("/v1/opt/run", {"what": "engine"}), a.state()["engine"]["why"]
    return e["code"] == w["code"] == "NO_ENGINE" or (e, w)


@feature("said")
def engine_solid(a: App):
    a.open("knsb-dual-deploy")
    s = a.state()
    return s["engine"]["solid"] is True and s["engine"]["why"]["code"] == "NO_ENGINE" and "Rocket tab" in s["engine"]["why"]["fix"] and any(v["id"].endswith("throat_diameter_m") for v in s["rocket"]["catalog"]) or s["engine"]


@feature("said")
def engine_without_rocket_apogee_refused(a: App):
    a.open("liquid-lox-rp1-pressure-fed")
    a.post("/v1/opt/inputs", {"inputs": {"engine": {"engine": "liquid", "goal": "apogee_m"}}})
    e = a.refused("/v1/opt/run", {"what": "engine"})
    return e["code"] in ("NO_ROCKET", "NO_MOTOR") or e


@feature("said")
def old_project_without_opt(a: App):
    a.open("l1-generic-h")
    before = a.inputs_text()
    s = a.state()
    return s["inputs"] is None and s["rocket"]["result"] is None and a.inputs_text() == before and '"opt"' not in before and a.get("/v1/project/status")["dirty"] is False or s["inputs"]


# ----------------------------------------------------------------------------- the rocket study

@feature("rocket")
def run_derivative_free(a: App):
    a.open("l1-generic-h")
    r = a.rocket(method="derivative_free")
    a.free = r
    return r["status"] == "done" and r["best"]["kept"] and r["best"]["values"]["apogee_m"] > r["before"]["apogee_m"] and r["gradients"] == 0 or r["status"]


@feature("rocket")
def result_before_after(a: App):
    r = a.free
    keys = {o["id"] for o in a.state()["outputs"]}
    moved = {v["id"]: (v["before"], v["after"]) for v in r["best"]["variables"]}
    return keys == set(r["before"]) == set(r["best"]["values"]) and all(b != c for b, c in moved.values()) and r["drawing"]["before"]["items"] != r["drawing"]["after"]["items"] or (keys, moved)


@feature("rocket")
def six_dof_check(a: App):
    c = a.free["check"]
    return c["engine"] == "6dof" and near(c["after"]["apogee_m"], a.free["best"]["values"]["apogee_m"], 0.02) and c["after"]["apogee_m"] > c["before"]["apogee_m"] or c


@feature("rocket")
def active_limits_named(a: App):
    r = a.free
    return [(q["key"], q["side"]) for q in r["best"]["limits"]] == [("stability_cal", "min")] and any(v["at_end"] for v in r["best"]["variables"]) or r["best"]


@feature("rocket")
def apply_gives_the_shown_numbers(a: App):
    shown = a.free
    before, a.steps = a.inputs_text(), a.get("/v1/project/status")
    a.post("/v1/opt/apply", {"what": "rocket"})
    after = a.inputs_text()
    a.applied_ok = a.state()["rocket"]["status"] == "applied"
    f = a.solve("flight")["values"]["summary"]
    a.post("/v1/project/undo")
    a.undone = a.inputs_text() == before and after != before
    a.post("/v1/project/redo")
    redone = a.inputs_text() == after
    a.post("/v1/project/undo")
    a.applied.append({"what": "rocket", "case": "l1-generic-h", "changed": after != before, "undone_bytes_equal": a.undone, "redone_bytes_equal": redone, "undo_steps": 1,
                      "numbers": {"apogee_m": [shown["check"]["after"]["apogee_m"], f["apogee_agl_m"]], "max_mach": [shown["check"]["after"]["max_mach"], f["max_mach"]], "rail_exit_speed_m_s": [shown["check"]["after"]["rail_exit_speed_m_s"], f["rail_exit_speed_m_s"]]}})
    return all(near(x, y, 1e-9) for x, y in a.applied[-1]["numbers"].values()) or a.applied[-1]


@feature("rocket")
def apply_one_undo(a: App):
    return a.undone and a.applied_ok or (a.undone, a.applied_ok)


@feature("rocket")
def undo_apply_exact(a: App):
    return a.applied[-1]["undone_bytes_equal"] and a.applied[-1]["redone_bytes_equal"] or a.applied[-1]


@feature("rocket")
def csv_files(a: App):
    f = a.post("/v1/opt/csv", {"what": "rocket"})
    rows = list(csv.reader(io.StringIO(f["text"].lstrip("\ufeff"))))
    a.csv_ok = f["filename"].endswith(".csv") and len(rows) == len(a.free["rows"]) + 1 and len({len(r) for r in rows}) == 1
    return a.csv_ok or f["text"][:400]


@feature("rocket")
def save_and_open(a: App):
    path = str(a.dir / "saved.rocketstudio")
    one = a.state()["rocket"]
    a.post("/v1/project/save", {"path": path})
    a.post("/v1/project/new", {"name": "other"})
    a.post("/v1/project/open", {"path": path})
    two = a.state()["rocket"]
    return two["status"] == "current" and two["result"] == one["result"] or two["status"]


@feature("rocket")
def stale_after_edit(a: App):
    d = a.module("design")["inputs"]
    e = copy.deepcopy(d)
    e["rocket"]["name"] = "Another name"
    fins = [c for s in e["rocket"]["children"] for b in s["children"] for c in b.get("children", []) if "fins" in c["type"]]
    fins[0]["span_m"] *= 1.01
    a.post("/v1/project/inputs", {"module": "design", "inputs": e})
    old = a.state()["rocket"]["status"]
    a.refusal = a.refused("/v1/opt/apply", {"what": "rocket"})
    a.post("/v1/project/undo")
    return (old, a.state()["rocket"]["status"]) == ("outdated", "current") or old


@feature("rocket")
def apply_after_change_refused(a: App):
    return a.refusal["code"] == "PROJECT_CHANGED" or a.refusal


@feature("rocket")
def run_gradient(a: App):
    r = a.rocket(method="gradient")
    return r["status"] == "done" and r["gradients"] > 0 and r["flights"] < a.free["flights"] and near(r["best"]["values"]["apogee_m"], a.free["best"]["values"]["apogee_m"], 5e-3) or (r["status"], r["flights"], r["gradients"], r["best"]["values"]["apogee_m"])


@feature("rocket")
def live_history(a: App):
    rows, at = [], [0]

    def each(_job):
        v = a.get(f"/v1/opt/live?since={at[0]}")
        rows.extend(v["rows"])
        at[0] = v["next"]
    r = a.rocket(each, method="derivative_free")
    each(None)
    best = [q["goal"] for q in rows if q["best"] and q["kept"]]
    return rows == r["rows"] and len(rows) == r["rows"][-1]["n"] and best == sorted(best) and a.state()["job"] is None or (len(rows), len(r["rows"]), best)


@feature("rocket")
def cancel_keeps_best(a: App):
    def each(job):
        if a.get("/v1/opt/live")["next"] >= 4:
            a.ask("DELETE", f"/v1/jobs/{job['id']}")
            return True
        return False
    s = a.state()
    r = a.rocket(each, variables=[var(s, k) for k in (":span_m", ":root_chord_m", ":tip_chord_m", ":sweep_m")], method="derivative_free")
    kept = [q["goal"] for q in r["rows"] if q["kept"]]
    return r["status"] == "cancelled" and near(r["best"]["values"]["apogee_m"], max(kept), 1e-3) and bool(r["message"]) or (r["status"], r["message"], kept)


@feature("rocket")
def max_evaluations_held(a: App):
    r = a.rocket(max_flights=7, method="derivative_free")
    return r["flights"] <= 7 and r["best"] is not None and "flights" in r["message"] or (r["flights"], r["message"])


MIN_GOALS = ("landing_distance_m", "landing_speed_m_s", "liftoff_mass_kg", "length_m", "max_pressure_Pa", "max_acceleration_m_s2")
SHARES = 4                          # twelve studies each of the goals and of the limits: in four apps at once


def _goals(a: App, i: int):
    a.open("knsb-dual-deploy")
    s, bad = a.state(), []
    for key in list(s["goals"])[i::SHARES]:
        kind = "min" if key in MIN_GOALS else "max"
        vs = [var(s, ":span_m"), var(s, "ballast")] + ([var(s, "nozzle.throat_diameter_m")] if key in ("total_impulse_Ns", "max_pressure_Pa") else []) + ([var(s, ":length_m", "Nose cone")] if key == "length_m" else [])
        r = a.rocket(goal={"key": key, "kind": kind, "target": None}, variables=vs, constraints=[], max_flights=14)
        x, y = r["before"][key], r["best"]["values"][key]
        if r["goal"]["key"] != key or not (y >= x * (1 - 1e-9) if kind == "max" else y <= x * (1 + 1e-9)):
            bad.append((key, x, y))
    return not bad or bad


def _limits(a: App, i: int):
    s, bad = a.state(), []
    r = a.rocket(variables=[var(s, ":span_m"), var(s, "ballast")], constraints=[], max_flights=12)
    for key in list(s["limits"])[i::SHARES]:
        x = r["best"]["values"][key]
        up = key not in ("rail_exit_speed_m_s", "stability_cal", "total_impulse_Ns")
        q = a.rocket(variables=[var(s, ":span_m"), var(s, "ballast")], constraints=[{"key": key, "on": True, "min": None if up else 0.97 * x, "max": 1.03 * x if up else None}], max_flights=12)
        y = q["best"]["values"][key]
        if not q["best"]["kept"] or not (y <= 1.03 * x * 1.001 if up else y >= 0.97 * x * 0.999) or q["constraints"][0]["key"] != key:
            bad.append((key, x, y, q["best"]["kept"]))
    return not bad or bad


@feature("goals")
def solid_motor_variables(a: App):
    a.open("knsb-dual-deploy")
    r = a.rocket(variables=[var(a.state(), "nozzle.throat_diameter_m"), var(a.state(), "nozzle.exit_diameter_m")], constraints=[{"key": "max_pressure_Pa", "on": True, "min": None, "max": 6.0e6}], max_flights=40)
    a.solid = r
    b = r["best"]
    return b["kept"] and b["values"]["apogee_m"] > r["before"]["apogee_m"] and near(r["check"]["after"]["apogee_m"], b["values"]["apogee_m"], 0.02) or (b, r["check"])


@feature("goals")
def chamber_pressure_constraint(a: App):
    b = a.solid["best"]
    return b["values"]["max_pressure_Pa"] <= 6.0e6 * 1.001 or b["values"]["max_pressure_Pa"]


@feature("goals")
def impossible_constraint_said(a: App):
    r = a.rocket(constraints=[{"key": "rail_exit_speed_m_s", "on": True, "min": 400.0, "max": None}], max_flights=20)
    return r["best"]["kept"] is False and r["best"]["missed"] > 0.1 and "limit" in r["message"] or (r["best"]["missed"], r["message"])


@feature("goals")
def failed_points_survived(a: App):
    v = {**var(a.state(), "ballast"), "max": 400.0}
    r = a.rocket(variables=[v, var(a.state(), ":span_m")], constraints=[], goal={"key": "apogee_m", "kind": "target", "target": 1200.0}, max_flights=60)
    lost = [q for q in r["rows"] if q["error"]]
    return bool(lost) and r["best"]["kept"] and near(r["best"]["values"]["apogee_m"], 1200.0, 5e-3) or (len(lost), r["best"]["values"]["apogee_m"])


@feature("more")
def target_goal(a: App):
    a.open("l1-generic-h")
    r = a.rocket(goal={"key": "apogee_m", "kind": "target", "target": 700.0}, variables=[var(a.state(), "ballast")], constraints=[])
    a.ballast = r
    return near(r["best"]["values"]["apogee_m"], 700.0, 5e-3) or r["best"]


@feature("more")
def ballast_made_when_missing(a: App):
    text = a.inputs_text()
    a.post("/v1/opt/apply", {"what": "rocket"})
    after = a.inputs_text()
    a.post("/v1/project/undo")
    return '"Ballast"' not in text and '"Ballast"' in after and a.inputs_text() == text or after[:300]


def three_motors():
    """An L1 rocket with its motor, a weaker and a stronger one, each in a configuration of its own."""
    p = example("l1-generic-h")
    ml = copy.deepcopy(p.modules["motor_library"].inputs)
    key, one = next(iter(ml["motors"].items()))
    c = ml["configurations"][0]
    for name, f in (("weak", 0.8), ("strong", 1.2)):
        m = copy.deepcopy(one)
        curve = next(k for k in ("samples", "curve", "thrust_curve", "points") if k in m)
        m[curve] = [[t, y * f] for t, y in m[curve]]
        for k in ("total_impulse_Ns", "average_thrust_N", "max_thrust_N"):
            if isinstance(m.get(k), (int, float)):
                m[k] *= f
        m["designation"] = f"{one.get('designation', key)} {name}"
        ml["motors"][name] = m
        q = json.loads(json.dumps(c).replace(json.dumps(key), json.dumps(name)))
        q["id"], q["name"] = name, name
        ml["configurations"].append(q)
    p.modules["motor_library"].inputs = ml
    return p


@feature("more")
def run_motor_choice(a: App):
    p = three_motors()
    c = p.modules["motor_library"].inputs["configurations"][0]
    a.open(p)
    r = a.rocket(motors=[c["id"], "weak", "strong"], max_flights=60)
    best = max(r["motors"], key=lambda m: m["goal"])
    a.post("/v1/opt/apply", {"what": "rocket"})
    active = a.module("motor_library")["inputs"]["active"]
    a.post("/v1/project/undo")
    return len(r["motors"]) == 3 and best["motor"] == r["motor"] == "strong" == active or (r["motors"], r["motor"], active)


@feature("more")
def multi_stage_rocket(a: App):
    a.open("three-stage-model")
    r = a.rocket(constraints=[], max_flights=16)
    return r["best"] is not None and r["best"]["values"]["apogee_m"] >= r["before"]["apogee_m"] or r["status"]


@feature("more")
def deployment_altitude_variable(a: App):
    a.open("rocketpy-valetudo")
    s = a.state()
    v = [c for c in s["rocket"]["catalog"] if c["id"].endswith("deploy.altitude_m")]
    if not v:
        a.open("knsb-dual-deploy")
        s = a.state()
    r = a.rocket(variables=[var(s, "altitude_m")], constraints=[], goal={"key": "landing_distance_m", "kind": "min", "target": None}, max_flights=25)
    return r["best"]["values"]["landing_distance_m"] < r["before"]["landing_distance_m"] and r["best"]["variables"][0]["kind"] == "altitude" or r["best"]


# ----------------------------------------------------------------------------- the engine study

@feature("engine")
def engine_liquid(a: App):
    a.open(with_engine("liquid"))
    r = a.engine(engine="liquid", goal="isp_s")
    a.isp = r
    return r["engine"] == "liquid" and r["after"]["isp_s"] > r["before"]["isp_s"] and r["inputs"] is not None and [c[0] for c in zip(r["curve"]["of"])] == sorted(r["curve"]["of"]) or r["after"]


@feature("engine")
def engine_goal_isp(a: App):
    r = a.engine(engine="liquid", goal="isp_vac_s", variables=[{"id": "of", "on": True, "min": 0.9, "max": 3.0}])
    return r["goal"] == "isp_vac_s" and r["after"]["isp_vac_s"] > r["before"]["isp_vac_s"] and near(r["after"]["eps"], r["before"]["eps"], 1e-9) or r["after"]


@feature("engine")
def engine_limits_named(a: App):
    r = a.engine(engine="liquid", goal="isp_s", variables=[{"id": "of", "on": True, "min": 1.0, "max": 1.4}])
    return r["best"]["at_end"] == ["of"] and near(r["best"]["x"]["of"], 1.4, 1e-3) or r["best"]


@feature("engine")
def engine_goal_apogee(a: App):
    r = a.engine(engine="liquid", goal="apogee_m")
    a.high = r
    return r["flight"]["after"]["apogee_m"] > r["flight"]["before"]["apogee_m"] and near(r["after"]["thrust_N"], r["before"]["thrust_N"], 0.02) or r["flight"]


@feature("engine")
def engine_apply_undo(a: App):
    before = a.inputs_text()
    a.post("/v1/opt/apply", {"what": "engine"})
    after = a.inputs_text()
    n = a.solve("liquid")["values"]
    page = _find(n, "isp_s", "of", "eps")
    a.post("/v1/project/undo")
    undone = a.inputs_text() == before
    a.post("/v1/project/redo")
    redone = a.inputs_text() == after
    a.post("/v1/project/undo")
    shown = a.high["after"]
    a.applied.append({"what": "engine", "case": "liquid", "changed": after != before, "undone_bytes_equal": undone, "redone_bytes_equal": redone, "undo_steps": 1, "numbers": {k: [shown[k], page[k]] for k in ("of", "eps", "isp_s")}})
    return undone and redone and after != before and all(near(x, y, 1e-6) for x, y in a.applied[-1]["numbers"].values()) or a.applied[-1]


@feature("engine")
def engine_calc_steps(a: App):
    r, out = a.state()["engine"]["result"], {}
    want = {"opt-engine-best": (r["flight"]["after"]["apogee_m"] if r["goal"] == "apogee_m" else r["after"][r["goal"]]), **{f"opt-engine-{k}": r["after"][k] for k in ("of", "eps", "pc_Pa")}}
    for cid, x in want.items():
        s, v = a.ask("POST", "/v1/help/calc", {"id": cid, "value": x, "kind": "ratio"})
        if s != 200 or v["source"] != "the solved result" or abs(v["result"]["value"] - x) > 1e-12 * abs(x) or not v["inputs"]:
            out[cid] = (s, v, x)
    return not out or out


@feature("hybrid")
def engine_hybrid(a: App):
    a.open(with_engine("hybrid"))
    r = a.engine(engine="hybrid", goal="isp_s")
    return r["engine"] == "hybrid" and r["after"]["isp_s"] > r["before"]["isp_s"] and r["inputs"] is not None or (r["before"], r["after"])


# ----------------------------------------------------------------------------- the sensitivity table

@feature("sens")
def sensitivity_table(a: App):
    a.open("rocketpy-valetudo")
    r = a.study("sensitivity")
    a.table = r
    keys = set(r["outputs"])
    return len(r["rows"]) > 60 and len(keys) == 6 and all(set(q["derivative"]) == set(q["effect"]) == keys and all(math.isfinite(x) for x in q["derivative"].values()) for q in r["rows"]) or len(r["rows"])


@feature("sens")
def sensitivity_ranked(a: App):
    from rocketstudio.opt import gradients
    o = gradients.ranked(a.table["rows"], "apogee_m")
    e = [abs(q["effect"]["apogee_m"]) for q in o]
    return e == sorted(e, reverse=True) and e[0] > 0 or e[:5]


@feature("sens")
def sensitivity_units(a: App):
    t = a.get("/v1/units/table")
    bad = {q["kind"] for q in a.table["rows"] + a.table["left_out"]} - set(t["quantities"]) - {"angle_deg"}
    return not bad and all(q["step_words"] for q in a.table["rows"]) or bad


@feature("sens")
def sensitivity_not_worked_out_said(a: App):
    left = a.table["left_out"]
    return len(left) > 0 and all(q["why"] for q in left) and len(left) + len(a.table["rows"]) == a.table["inputs"] or left[:3]


@feature("sens")
def sensitivity_csv(a: App):
    f = a.post("/v1/opt/csv", {"what": "sensitivity"})
    rows = list(csv.reader(io.StringIO(f["text"].lstrip("\ufeff"))))
    return len(rows) == len(a.table["rows"]) + 1 and len({len(r) for r in rows}) == 1 or rows[:2]


@feature("sens")
def sensitivity_beside_mc(a: App):
    on = a.monte_carlo()
    s = a.state()
    share = s["sensitivity"]["shares"]["apogee_m"]
    return s["monte_carlo"] is not None and "outputs" in s["monte_carlo"]["sensitivity"] and {"thrust_scale", "structure_mass"} <= set(share) <= set(k for k in on if on[k]["on"]) and near(sum(share.values()), 1.0, 1e-9) or (share, s["monte_carlo"] and list(s["monte_carlo"]["sensitivity"]))


@feature("sens")
def sensitivity_outdated_said(a: App):
    f = a.module("environment")["inputs"]
    a.post("/v1/project/inputs", {"module": "environment", "inputs": {**f, "rail": {**f["rail"], "length_m": f["rail"]["length_m"] * 1.1}}})
    old = a.state()["sensitivity"]["status"]
    a.post("/v1/project/undo")
    return (old, a.state()["sensitivity"]["status"]) == ("outdated", "current") or old


@feature("sens")
def search_finds(a: App):
    hit = {q: a.get(f"/v1/search?q={q}&limit=30") for q in ("optimiser", "sensitivity", "ballast")}
    text = {q: json.dumps(v).lower() for q, v in hit.items()}
    return "optimize" in text["optimiser"] and "optimize" in text["sensitivity"] or {q: t[:300] for q, t in text.items()}


@feature("sens")
def calc_steps(a: App):
    """Every card of the page: its steps come from the solved result and end at the number the card shows."""
    a.rocket(max_flights=12)
    st = a.state()
    r, t = st["rocket"]["result"], st["sensitivity"]["result"]
    k = r["goal"]["key"]
    top = max((abs(q["effect"][k]) for q in t["rows"] if not q["id"].startswith("spread:rail_")))
    want = {"opt-best": r["best"]["values"][k], "opt-before": r["before"][k], "opt-flights": r["flights"], "opt-limits": len(r["constraints"]), "opt-sens-top": top, "opt-sens-now": t["outputs"][k], "opt-sens-inputs": len(t["rows"])}
    out = {}
    for cid, x in want.items():
        s, v = a.ask("POST", "/v1/help/calc", {"id": cid, "value": x, "kind": "ratio", "context": {"output": k}})
        if s != 200 or v["source"] != "the solved result" or abs(v["result"]["value"] - x) > 1e-12 * abs(x) or not v["inputs"] or not v["formula"] or not v["references"]:
            out[cid] = (s, v, x)
    return not out or out


@feature("sens")
def report_section(a: App):
    """The combined review has the study, with the numbers of the page."""
    v = a.post("/v1/reports/preview", {"kind": "full_review"})
    text = json.dumps(v)
    return all(w in text for w in ("Optimisation", "The best rocket", "What counts most", "Best, 6-DOF")) and "has no section of its own" not in text or text[:400]


def _find(v, *keys) -> dict:
    """The first value of each key in a solved result, outermost first."""
    out, todo = {}, [v]
    while todo:
        q = todo.pop(0)
        if isinstance(q, dict):
            for k in keys:
                if k in q and k not in out and isinstance(q[k], (int, float)):
                    out[k] = float(q[k])
            todo += list(q.values())
    return out


NAMES = {"csv_files": "csv"}
for _i in range(SHARES):
    FEATURES[f"each{_i}"] = {"goal_each": partial(_goals, i=_i), "constraint_each": partial(_limits, i=_i)}


def run_group(group: str) -> dict:
    a, out = App(group), {"features": {}, "apply": [], "wrong": {}}
    try:
        for name, fn in FEATURES[group].items():
            t = time.perf_counter()
            try:
                r = fn(a)
            except Exception as exc:  # noqa: BLE001 - one feature that breaks says so; the others are asked all the same
                r = f"{type(exc).__name__}: {exc}"
            ok = r is True
            out["features"][NAMES.get(name, name)] = ok
            if not ok:
                out["wrong"][name] = str(r)[:900]
            print(f"  {'ok  ' if ok else 'WRONG'} {group:7s} {name} ({time.perf_counter() - t:.1f} s)" + ("" if ok else f": {str(r)[:900]}"), flush=True)
        out["apply"] = a.applied
    finally:
        a.close()
    return out


def run(groups=None, at_once: int = 4) -> dict:
    """Every group in a process of its own: {"features": {name: bool}, "apply": rows, "wrong": {name: words}}."""
    from concurrent.futures import ProcessPoolExecutor
    todo = list(groups or FEATURES)
    out = {"features": {}, "apply": [], "wrong": {}}
    with ProcessPoolExecutor(max(1, min(at_once, len(todo)))) as ex:
        for r in ex.map(run_group, todo):
            for k, ok in r["features"].items():                              # a feature asked in shares holds when each share does
                out["features"][k] = ok and out["features"].get(k, True)
            out["apply"] += r["apply"]
            out["wrong"].update(r["wrong"])
    return out


if __name__ == "__main__":
    r = run(sys.argv[1:])
    print(f"{sum(r['features'].values())} of {len(r['features'])} features answered as they should")
    raise SystemExit(0 if all(r["features"].values()) else 1)
