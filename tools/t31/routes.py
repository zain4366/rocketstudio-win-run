"""The routes of the Explorer, the launch replay, video and the frames of a sudden start, asked the way the pages ask them (verify_T31 A1): the development sidecar with its real engine processes, one per group,
over HTTP.

`python tools/t31/routes.py [group ...]` prints one line per feature. Each feature is a function that returns True, or something that says what was wrong."""

from __future__ import annotations

import csv
import http.client
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from t30.routes import App as _App  # noqa: E402
from t30.routes import example  # noqa: E402

TOKEN = "t31" * 16
L1, KNSB, THREE = "l1-generic-h", "knsb-dual-deploy", "three-stage-model"
MP4, WEBM, PNG = b"\0\0\0\x20ftypisom" + b"m" * 5000, b"\x1a\x45\xdf\xa3" + b"w" * 5000, b"\x89PNG\r\n\x1a\n" + b"p" * 600
OLD_HISTORY = Path(__file__).with_name("history_before.sqlite")


class App(_App):
    """A sidecar with a data folder of its own, which may begin with a given history of runs; what it exports lands in the same temporary folder."""

    def __init__(self, name: str, program: list[str] | None = None, history: Path | None = None):
        self.dir = Path(tempfile.mkdtemp(prefix=f"t31-{name}-"))
        self.user, self.out = self.dir / "user", self.dir / "out"
        self.user.mkdir()
        if history is not None:
            shutil.copy(history, self.user / "runs.sqlite")
        env = {**os.environ, "ROCKETSTUDIO_TOKEN": TOKEN, "ROCKETSTUDIO_USER_DATA": str(self.user), "ROCKETSTUDIO_EXPORT_DIR": str(self.out), "ROCKETSTUDIO_LOG_DIR": str(self.dir / "logs"), "PYTHONPATH": str(ROOT / "engine"), "PYTHONUTF8": "1"}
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

    def ask(self, method: str, path: str, body=None):
        s, raw = self.raw(method, path, None if body is None else json.dumps(body).encode(), "application/json")
        try:
            return s, json.loads(raw or b"null")
        except ValueError:
            return s, {"raw": raw[:300].decode("utf-8", "replace")}

    def raw(self, method: str, path: str, data: bytes | None = None, kind: str = "application/octet-stream", length: int | None = None) -> tuple[int, bytes]:
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=600)
        try:
            c.request(method, path, data, {"X-RS-Token": TOKEN, **({"Content-Type": kind} if data is not None else {}), **({"Content-Length": str(length)} if length is not None else {})})
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def refused(self, path: str, body=None, method: str = "POST") -> dict:
        s, v = self.ask(method, path, None if method == "GET" else body or {})
        assert 400 <= s < 500, (path, s, v)
        return v.get("error") or v

    def runs(self, q: str = "") -> dict:
        return self.get("/v1/explorer/runs" + q)

    def newest(self, module: str = "") -> dict:
        return self.runs(f"?module={module}" if module else "")["rows"][0]

    def job(self, path: str, body=None) -> dict:
        j = self.wait(self.post(path, body)["job_id"])
        assert j["state"] == "done", j
        return j["result"]

    def store(self):
        """The app's own history, read beside it."""
        from rocketstudio.core.store import RunStore
        return RunStore(self.user / "runs.sqlite")

    def change(self, module: str, **set_) -> None:
        self.post("/v1/project/inputs", {"module": module, "set": {k.replace("__", "."): v for k, v in set_.items()}})

    def fins(self, span_m: float) -> None:
        d = self.module("design")["inputs"]

        def walk(c):
            for x in c.get("children") or []:
                if x.get("type") == "trapezoid_fins":
                    x["span_m"] = span_m
                walk(x)
        walk(d["rocket"])
        self.post("/v1/project/inputs", {"module": "design", "inputs": d})

    def heavy(self, kg: float) -> None:
        """The first mass inside the rocket weighs `kg`."""
        d = self.module("design")["inputs"]

        def first(c):
            for x in c.get("children") or []:
                if x.get("type") == "mass_component":
                    x["mass_kg"] = kg
                    return True
                if first(x):
                    return True
            return False
        assert first(d["rocket"])
        self.post("/v1/project/inputs", {"module": "design", "inputs": d})

    def document(self) -> str:
        return self.get("/v1/project/document")["text"]

    def design_text(self) -> str:
        """The design that is open, as the history would keep it."""
        from rocketstudio.core import snapshot
        from rocketstudio.io import project_file
        return snapshot.text(snapshot.take(project_file.loads(self.document())))

    def flow(self, t_end_s: float = 8.0e-5) -> dict:
        """A small sudden start through the engine's own solver, as a computer without a graphics card runs it."""
        if "cfd" not in json.loads(self.document())["modules"]:
            self.post("/v1/project/inputs", {"module": "nozzle", "inputs": self.get("/v1/nozzle/defaults")["standalone"]})
            self.solve("nozzle")
            self.post("/v1/cfd/create", {})
        self.change("cfd", mesh="custom", cells=2000, max_iterations=100000, start="sudden", t_end_s=t_end_s)
        j = self.wait(self.post("/v1/project/solve", {"module": "cfd"})["job_id"])
        assert j["state"] == "done" and j["result"]["outcomes"][-1]["status"] == "solved", j
        return self.get("/v1/cfd/frames")


FEATURES: dict[str, dict] = {}


def feature(group: str):
    def put(fn):
        FEATURES.setdefault(group, {})[fn.__name__] = fn
        return fn
    return put


# ----------------------------------------------------------------------------- the runs table, tags, the correlogram's numbers

@feature("runs")
def empty_history_said(a: App):
    v = a.runs()
    return v["count"] == 0 and v["rows"] == [] and v["total"] == 0 or v


@feature("runs")
def runs_listed(a: App):
    a.open(L1)
    a.solve("flight")                                                       # with everything before it
    for span in (0.05, 0.06, 0.07):
        a.fins(span)
        a.solve("aero")
    a.open(KNSB)
    a.solve("solid")
    v = a.runs("?limit=100")
    ids = [r["id"] for r in v["rows"]]
    without = {r["module"] for r in v["rows"] if not r["results"]} - {"motor_library", "environment"}          # these two only pass inputs on
    return without or (v["count"] == v["total"] == len(ids) and ids == sorted(ids, reverse=True) and {"motor_library", "design", "aero", "environment", "recovery", "flight", "solid"} == {m["id"] for m in v["modules"]}
            and all(r["whole"] and r["type"] and r["created_utc"] for r in v["rows"])) or v


@feature("runs")
def runs_filtered(a: App):
    n = a.runs("?limit=100")["rows"]
    solid, one = a.runs("?module=solid"), a.runs("?project=" + urllib.parse.quote(n[0]["project"] or ""))
    return (solid["total"] == 1 and solid["rows"][0]["module"] == "solid" and one["total"] == sum(r["project"] == n[0]["project"] for r in n) < len(n) and a.runs("?status=failed")["total"] == 0
            and a.refused("/v1/explorer/runs?status=x", method="GET")["code"] == "BAD_FILTER") or (solid, one)


@feature("runs")
def runs_searched(a: App):
    i = a.newest("flight")["id"]
    got = [a.runs(f"?q={q}")["total"] for q in ("knsb", "aerodynamics", "aerodynamics%20nothing", "%25")]
    return got == [1, a.runs("?module=aero")["total"], 0, 0] and a.runs(f"?q=%23{i}")["rows"][0]["id"] == i or got


@feature("runs")
def runs_sorted_and_paged(a: App):
    all_ = [r["id"] for r in a.runs("?limit=100")["rows"]]
    pages = [r["id"] for k in range(0, len(all_), 4) for r in a.runs(f"?limit=4&offset={k}")["rows"]]
    m = a.post("/v1/explorer/matrix", {"filter": {"module": "aero"}, "columns": ["aero.margin_cal.launch_alpha0"]})
    of = dict(zip(m["runs"], m["columns"][0]["values"]))
    up = [of[r["id"]] for r in a.runs("?module=aero&sort=aero.margin_cal.launch_alpha0&down=0")["rows"]]
    return pages == all_ and up == sorted(of.values()) and len(set(up)) >= 3 and a.refused("/v1/explorer/runs?sort=x;drop", method="GET")["code"] == "BAD_SORT" or (pages, up)


@feature("runs")
def run_details(a: App):
    i = a.newest("flight")["id"]
    d = a.get(f"/v1/explorer/run?id={i}")
    with a.store() as s:
        r = s.get(i)
    return (d["id"] == i and d["module"] == "flight" and len(d["versions"]) == len(r["versions"]) and all(r["versions"][k] == v for k, v in d["versions"].items() if k != "app") and d["versions"]["app"] in r["versions"].values() and "rocketpy" in d["versions"] and {"flight.summary.apogee_agl_m", "aero.margin_cal.launch_alpha0"} <= {x["column"] for x in d["results"]}
            and next(x["value"] for x in d["results"] if x["column"] == "flight.summary.apogee_agl_m") == r["result"]["summary"]["apogee_agl_m"]) or d


@feature("runs")
def run_details_name_the_differences(a: App):
    a.open(L1)
    i = a.newest("aero")["id"]
    d = a.get(f"/v1/explorer/run?id={i}")
    return d["same_project"] and not d["same_design"] and [(x["label"].split(" › ")[-1], x["value"]) for x in d["differences"]] == [("span", 0.07)] or d


@feature("runs")
def unknown_run_refused(a: App):
    e = [a.refused("/v1/explorer/run?id=99999", method="GET"), a.refused("/v1/explorer/restore", {"run": 99999}), a.refused("/v1/explorer/rerun", {"run": 99999}), a.refused("/v1/explorer/delete", {"runs": [99999]})]
    return [x["code"] for x in e] == ["NO_RUN"] * 4 or e


@feature("runs")
def tag_added(a: App):
    i = a.newest()["id"]
    v = a.post("/v1/explorer/tags", {"runs": [i], "add": ["  best   one "]})
    return v["tags"] == {str(i): ["best one"]} and a.newest()["tags"] == ["best one"] or v


@feature("runs")
def tag_filter(a: App):
    v = a.runs("?tag=best%20one")
    return v["total"] == 1 and v["rows"][0]["id"] == a.newest()["id"] and v["tags"] == [{"tag": "best one", "runs": 1}] and a.runs("?q=BEST")["total"] == 1 or v


@feature("runs")
def tag_removed(a: App):
    i = a.newest()["id"]
    a.post("/v1/explorer/tags", {"runs": [i], "remove": ["best one"]})
    v = a.runs()
    return v["tags"] == [] and v["rows"][0]["tags"] == [] or v


@feature("runs")
def bad_tag_refused(a: App):
    i = a.newest()["id"]
    e = [a.refused("/v1/explorer/tags", {"runs": [i], "add": [t]})["code"] for t in ("a,b", "x" * 41, "  ")]
    return e == ["BAD_TAG"] * 3 or e


@feature("runs")
def columns_listed(a: App):
    v = a.get("/v1/explorer/axes?module=aero")
    by = {c["column"]: c for c in v["columns"]}
    return by["design.Fins.span_m"]["differs"] and not by["design.length_m"]["differs"] and "design.Fins.span_m" in v["suggested"] and any(c.startswith("aero.") for c in v["suggested"]) or v


@feature("runs")
def correlogram_points(a: App):
    cols = ["design.Fins.span_m", "aero.margin_cal.launch_alpha0", "aero.cp_x_alpha0_m"]
    v, wrong = a.post("/v1/explorer/matrix", {"filter": {"module": "aero"}, "columns": cols}), []
    with a.store() as s:
        for k, i in enumerate(v["runs"]):
            r = s.get(i)["result"]
            wrong += [i] if [c["values"][k] for c in v["columns"]][1:] != [r["margin_cal"]["launch_alpha0"], r["cp_x_alpha0_m"]] else []
    return len(v["runs"]) == 4 and wrong == [] and sorted(v["columns"][0]["values"])[:3] == [0.05, 0.06, 0.07] or (wrong, v)


@feature("runs")
def unknown_column_refused(a: App):
    e = a.refused("/v1/explorer/matrix", {"columns": ["nothing.at_all"]})
    return e["code"] == "UNKNOWN_COLUMN" or e


@feature("runs")
def too_many_columns_refused(a: App):
    e = [a.refused("/v1/explorer/matrix", {"columns": [f"a{i}" for i in range(7)]})["code"], a.refused("/v1/explorer/matrix", {"columns": []})["code"]]
    return e == ["TOO_MANY_COLUMNS", "NO_COLUMNS"] or e


@feature("runs")
def csv_(a: App):
    t = list(csv.reader(io.StringIO(a.post("/v1/explorer/csv", {"filter": {"module": "aero"}})["text"])))
    return len(t) == 5 and len({len(r) for r in t}) == 1 and {0.05, 0.06, 0.07} <= {float(r[t[0].index("design.Fins.span_m [m]")]) for r in t[1:]} or t


@feature("runs")
def search_finds(a: App):
    """The search of the whole app leads to the new pages by the words a person would type."""
    d = json.loads((ROOT / "data" / "help" / "search.json").read_text(encoding="utf-8"))["features"]
    want, got = {"launch replay": ("flight", "Replay"), "export video": ("flight", "Replay"), "correlogram": ("explorer", "Correlogram")}, {}
    for words, place in want.items():
        got[words] = [(f["page"], f.get("tab")) for f in d if all(w in (f["title"] + " " + f.get("words", "")).lower() for w in words.split())]
    return all(place in got[words] for words, place in want.items()) or got


@feature("runs")
def delete_runs(a: App):
    n, i = a.runs()["count"], a.newest("environment")["id"]
    v = a.post("/v1/explorer/delete", {"runs": [i]})
    return v["deleted"] == 1 and v["count"] == n - 1 and a.refused(f"/v1/explorer/run?id={i}", method="GET")["code"] == "NO_RUN" or v


@feature("runs")
def delete_keeps_the_others(a: App):
    rows = a.runs("?limit=100")["rows"]
    gone, left = [r["id"] for r in rows if r["module"] == "aero"][:2], [r for r in rows if r["module"] == "aero"][2:]
    a.post("/v1/explorer/delete", {"runs": gone})
    now = a.runs("?limit=100")["rows"]
    a.post("/v1/explorer/restore", {"run": left[0]["id"]})                  # its design is still whole
    with a.store() as s:
        from rocketstudio.core import snapshot
        same = snapshot.text(s.design(s.design_of(left[0]["id"])[0])) == a.design_text()
    return [r["id"] for r in now] == [r["id"] for r in rows if r["id"] not in gone] and same or now


# ----------------------------------------------------------------------------- restore and run again

@feature("restore")
def restore_design(a: App):
    a.open(L1)
    a.solve("flight")
    a.kept = a.design_text()
    a.fins(0.09)
    a.change("environment", rail__length_m=3.3)
    a.before = a.document()
    v = a.post("/v1/explorer/restore", {"run": a.newest("flight")["id"]})
    a.restored = v
    return v["changed"] and v["whole"] and v["same_project"] and a.design_text() == a.kept or v


@feature("restore")
def restore_brings_results_back(a: App):
    from rocketstudio.core import state
    from rocketstudio.io import project_file
    now = state.statuses(project_file.loads(a.document()))
    return "flight" in a.restored["brought_back"] and all(now[m] == "solved" for m in ("design", "aero", "flight")) or (a.restored, now)


@feature("restore")
def restore_one_undo(a: App):
    a.post("/v1/project/undo")
    return a.document() == a.before


@feature("restore")
def restore_same_design_said(a: App):
    i = a.newest("flight")["id"]
    a.post("/v1/explorer/restore", {"run": i})
    v = a.post("/v1/explorer/restore", {"run": i})
    return v["changed"] is False or v


@feature("restore")
def restore_as_new_project(a: App):
    a.open(KNSB)
    a.solve("solid")
    want, name = a.design_text(), json.loads(a.document())["project"]["name"]
    a.open(L1)
    v = a.post("/v1/explorer/restore", {"run": a.newest("solid")["id"], "into": "new"})
    return v["into"] == "new" and a.design_text() == want and json.loads(a.document())["project"]["name"] == name or v


@feature("restore")
def rerun_same(a: App):
    n, i = a.runs()["count"], a.newest("solid")["id"]
    v = a.job("/v1/explorer/rerun", {"run": i})
    return v["identical"] is True and v["engines_changed"] is False and v["of"] == i and a.runs()["count"] == n + 1 and a.newest("solid")["kind"] == "rerun" or v


@feature("restore")
def rerun_says_new_versions(a: App):
    i = a.newest("solid")["id"]
    db = sqlite3.connect(a.user / "runs.sqlite", timeout=30)
    with db:
        db.execute("UPDATE runs SET versions_json = ? WHERE id = ?", (json.dumps({"app": "0.0.1"}), i))
    db.close()
    v = a.job("/v1/explorer/rerun", {"run": i})
    return v["engines_changed"] is True and v["identical"] is True or v


@feature("restore")
def failed_run_recorded(a: App):
    a.open(L1)
    a.fins(0.05)
    a.heavy(60.0)                                                           # its motor does not lift that
    j = a.wait(a.post("/v1/project/solve", {"module": "flight"})["job_id"])
    r = a.runs("?status=failed")
    return r["total"] >= 1 and bool(r["rows"][0]["error"]) and r["rows"][0]["whole"] and r["rows"][0]["results"] == [] or (j, r["rows"])


@feature("old")
def old_history_opens(a: App):
    v = a.runs()
    return v["count"] == 5 and not any(r["whole"] for r in v["rows"]) and all(r["results"] for r in v["rows"] if r["module"] in ("design", "aero")) or v


@feature("old")
def restore_old_run_inputs_only(a: App):
    a.open(L1)
    a.change("environment", rail__length_m=3.3)
    a.fins(0.09)
    fins = json.dumps(a.module("design")["inputs"], sort_keys=True)
    i = a.newest("environment")["id"]
    v = a.post("/v1/explorer/restore", {"run": i})
    e = a.refused("/v1/explorer/restore", {"run": i, "into": "new"})
    return v["whole"] is False and a.module("environment")["inputs"]["rail"]["length_m"] != 3.3 and json.dumps(a.module("design")["inputs"], sort_keys=True) == fins and "before" in e["message"] or (v, e)


# ----------------------------------------------------------------------------- Monte Carlo, optimiser, flow

@feature("studies")
def monte_carlo_recorded(a: App):
    a.open(L1)
    a.monte_carlo()
    r = a.newest("mc")
    return r["whole"] and [i["label"] for i in r["inputs"]] == ["Motor", "Flights", "Seed"] and any("Apogee" in x["label"] for x in r["results"]) or r


@feature("studies")
def rerun_monte_carlo(a: App):
    v = a.job("/v1/explorer/rerun", {"run": a.newest("mc")["id"]})
    return v["identical"] is True or v


@feature("studies")
def optimiser_recorded(a: App):
    a.rocket(max_flights=6)
    r = a.newest("opt")
    d = a.get(f"/v1/explorer/run?id={r['id']}")
    return r["whole"] and bool(r["results"]) and d["rerun"]["how"] == "page" or (r, d["rerun"])


@feature("frames")
def frames_kept(a: App):
    a.post("/v1/project/new", {"name": "flow"})
    f = a.flow()
    a.first = f
    s, b = a.raw("GET", f"/v1/cfd/frames/field?id={f['id']}&name=mach&first=0&count=1")
    t = f["times_s"]
    return f["here"] and f["count"] >= 24 and t[0] == 0.0 and all(y > x for x, y in zip(t, t[1:])) and s == 200 and len(b) > 1000 or f


@feature("frames")
def rerun_cfd_said(a: App):
    i = a.newest("cfd")["id"]
    e = a.refused("/v1/explorer/rerun", {"run": i})
    return e["code"] == "ON_ITS_PAGE" and bool(e.get("fix")) and a.get(f"/v1/explorer/run?id={i}")["rerun"]["how"] == "page" or e


@feature("frames")
def frames_of_another_result_refused(a: App):
    b = a.flow(6.0e-5)
    s, e = a.raw("GET", f"/v1/cfd/frames/field?id={a.first['id']}&name=mach")
    return b["id"] != a.first["id"] and s == 409 and json.loads(e)["code"] == "OTHER_FRAMES" or (s, e[:300])


@feature("frames")
def frames_deleted_with_the_result(a: App):
    v = a.post("/v1/explorer/delete", {"runs": [a.newest("cfd")["id"]]})
    now = a.get("/v1/cfd/frames")
    left = [p.name for p in a.user.glob("flow_frames/*")]
    return v["frames_deleted"] == 1 and now["here"] is False and bool(now["why"]) and left == [a.first["id"] + ".zip"] or (v, now, left)


# ----------------------------------------------------------------------------- the launch replay

def flown(a: App, name) -> dict:
    a.open(name)
    a.solve("flight")
    return a.get("/v1/flight/replay")


@feature("replay")
def replay_no_flight_said(a: App):
    a.post("/v1/project/new", {"name": "empty"})
    v, e = a.get("/v1/flight/replay"), a.refused("/v1/flight/replay/attitude")
    return v["status"] == "none" and e["code"] == "NO_FLIGHT" or (v, e)


@feature("replay")
def replay_six_dof(a: App):
    a.d = d = flown(a, L1)
    q = a.job("/v1/flight/replay/attitude")
    s = a.module("flight")["result"]["values"]["series"]
    return d["status"] == "solved" and d["t"] == s["t"] and d["vars"]["altitude"] == s["vars"]["altitude"] and q["same"] is True and len(q["e"]) == 4 and len(q["e"][0]) == len(d["t"]) and a.get("/v1/flight/replay")["attitude"]["same"] is True or q


@feature("replay")
def replay_parachutes(a: App):
    c = a.d["deployments"]
    return len(c) >= 1 and 0 < c[0]["trigger_t_s"] <= c[0]["inflated_t_s"] < a.d["end_s"] and c[0]["diameter_m"] > 0 and "canopy" in a.d["said"] or c


@feature("replay")
def replay_grain_library_motor(a: App):
    return [g["kind"] for g in a.d["grains"]] == ["tube"] and "drawing" in a.d["said"]["grain_tube"] or a.d["said"]


@feature("replay")
def replay_stale_said(a: App):
    a.fins(0.09)
    v, e = a.get("/v1/flight/replay"), a.refused("/v1/flight/replay/attitude")
    return v["status"] == "stale" and e["code"] == "FLIGHT_STALE" or (v["status"], e)


@feature("replay")
def replay_three_dof(a: App):
    a.open(L1)
    a.change("flight", engine="3dof")
    a.solve("flight")
    d = a.get("/v1/flight/replay")
    return d["status"] == "solved" and d["engine"] == "3dof" and d["refly"] is False and "attitude_3dof" in d["said"] or d["said"]


@feature("replay")
def replay_grain_own_motor(a: App):
    d = flown(a, KNSB)
    g = d["grains"][d["motors"][0]["grain"]]
    return g["kind"] == "own" and len(g["segments"]) >= 1 and "grain_own" in d["said"] or d["said"]


@feature("replay")
def replay_stages(a: App):
    d = flown(a, THREE)
    return len(d["legs"]) == 3 and len(d["parts"]) >= 2 and len({m["t_ignition_s"] for m in d["motors"]}) == 3 and "dropped" in d["said"] and a.job("/v1/flight/replay/attitude")["same"] is True or d["legs"]


@feature("replay")
def replay_air_brakes(a: App):
    """Brakes that open in the flight: the same flight flown again still gives every stored number."""
    a.open("l3-generic-m")
    a.change("flight", air_brakes={"enabled": True, "cd_full": 1.5, "law": {"kind": "expression", "expression": "0.6"}})
    a.solve("flight")
    v = a.module("flight")["result"]["values"]
    return bool(v.get("air_brakes")) and a.job("/v1/flight/replay/attitude")["same"] is True or (list(v), v.get("air_brakes"))


# ----------------------------------------------------------------------------- video

@feature("video")
def video_saved(a: App):
    bad = []
    for ext, data in ((".mp4", MP4), (".webm", WEBM), (".mp4", MP4 + b"2")):
        s, b = a.raw("POST", f"/v1/video/save?name=my%20flight{ext}", data)
        v = json.loads(b)
        if s != 200 or Path(v["path"]).read_bytes() != data or v["bytes"] != len(data):
            bad.append(v)
    names = sorted(p.name for p in a.out.iterdir())
    return not bad and names == ["my flight (1).mp4", "my flight.mp4", "my flight.webm"] or (bad, names)


@feature("video")
def video_too_large_refused(a: App):
    s, b = a.raw("POST", "/v1/video/save?name=a.mp4", MP4, length=(1 << 30) + 1)
    return s == 413 and json.loads(b)["code"] == "BODY_TOO_LARGE" or (s, b[:200])


@feature("video")
def video_wrong_type_refused(a: App):
    got = [json.loads(a.raw("POST", f"/v1/video/save?name={n}", d)[1])["code"] for n, d in (("a.mp4", WEBM), ("a.webm", MP4), ("a.exe", MP4))]
    return got == ["NOT_A_VIDEO"] * 3 or got


@feature("video")
def sequence_saved(a: App):
    s = a.post("/v1/video/sequence", {"name": "burn", "frames": 3})
    for k in (0, 1, 2):
        a.raw("POST", f"/v1/video/frame?id={s['id']}&index={k}", PNG + bytes([k]))
    v = a.post("/v1/video/end", {"id": s["id"], "keep": True})
    files = sorted(Path(s["path"]).iterdir())
    return v["files"] == 3 and [f.name for f in files] == ["burn_0001.png", "burn_0002.png", "burn_0003.png"] and [f.read_bytes()[-1] for f in files] == [0, 1, 2] or v


@feature("video")
def sequence_wrong_name_refused(a: App):
    e = [a.refused("/v1/video/sequence", {"name": n, "frames": 3})["code"] for n in ("", "..", None)]
    s = a.post("/v1/video/sequence", {"name": "../../outside", "frames": 1})
    inside = Path(s["path"]).parent.resolve() == a.out.resolve()
    a.post("/v1/video/end", {"id": s["id"], "keep": False})
    return e == ["BAD_FILENAME"] * 3 and inside or (e, s)


NAMES = {"csv_": "csv"}


def run_group(group: str) -> dict:
    a, out = App(group, history=OLD_HISTORY if group == "old" else None), {"features": {}, "wrong": {}}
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
            print(f"  {'ok  ' if ok else 'WRONG'} {group:8s} {name} ({time.perf_counter() - t:.1f} s)" + ("" if ok else f": {str(r)[:900]}"), flush=True)
    finally:
        a.close()
    return out


def run(groups=None, at_once: int = 4) -> dict:
    """Every group in a process of its own: {"features": {name: bool}, "wrong": {name: words}}."""
    from concurrent.futures import ProcessPoolExecutor
    todo = list(groups or FEATURES)
    out = {"features": {}, "wrong": {}}
    with ProcessPoolExecutor(max(1, min(at_once, len(todo)))) as ex:
        for r in ex.map(run_group, todo):
            out["features"].update(r["features"])
            out["wrong"].update(r["wrong"])
    return out


__all__ = ["App", "FEATURES", "L1", "KNSB", "THREE", "example", "run", "run_group"]
if __name__ == "__main__":
    r = run(sys.argv[1:])
    print(f"{sum(r['features'].values())} of {len(r['features'])} features answered as they should")
    raise SystemExit(0 if all(r["features"].values()) else 1)
