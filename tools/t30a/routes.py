"""The routes of the Flight Computer Bench asked the way the page asks them (verify_T30a A1): the development sidecar with its real engine processes, one per group, over HTTP.

`python tools/t30a/routes.py [group ...]` prints one line per feature. Each feature is a function that returns True, or a text that says what was wrong."""

from __future__ import annotations

import csv
import importlib.util
import io
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
_spec = importlib.util.spec_from_file_location("t30_routes", ROOT / "tools" / "t30" / "routes.py")      # a sidecar of its own with a data folder of its own, as T30's checks have it
_t30 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_t30)

FEATURES: dict[str, dict] = {}
QUICK = {"pad_s": 1.0, "stop_after_s": 1.0}


class App(_t30.App):
    def state(self) -> dict:
        return self.get("/v1/bench/state")

    def bench(self, inputs: dict) -> dict:
        return self.post("/v1/bench/inputs", {"inputs": inputs})

    def test(self, inputs: dict | None = None, each=None, **run) -> dict:
        """Settings, a test, its result in full."""
        if inputs is not None:
            self.bench(inputs)
        j = self.wait(self.post("/v1/bench/run", run)["job_id"], each)
        assert j["state"] in ("done", "cancelled"), j
        return {**self.get("/v1/bench/last"), "job": j}

    def flown(self, name: str = "l1-generic-h") -> None:
        self.open(name)
        self.solve("flight")


def feature(group: str):
    def add(fn):
        FEATURES.setdefault(group, {})[fn.__name__] = fn
        return fn
    return add


def _code(v: dict) -> str:
    return (v.get("error") or v).get("code", "")


# ----------------------------------------------------------------------------- before a flight, settings

@feature("settings")
def no_flight_said(a: App):
    a.post("/v1/project/new", {"name": "Empty", "discard": True})
    empty = a.state()
    r = a.refused("/v1/bench/run")
    a.open("l1-generic-h")
    s = a.state()
    return True if empty["why"]["code"] == s["why"]["code"] == _code(r) == "NOT_SOLVED" and empty["planned"] == [] and "Flight page" in s["why"]["fix"] else str((empty["why"], s["why"], r))


@feature("settings")
def needs_6dof_said(a: App):
    a.open("l1-generic-h")
    a.post("/v1/project/inputs", {"module": "flight", "inputs": {**(a.module("flight").get("inputs") or {}), "engine": "3dof"}})
    a.solve("flight")
    s, r = a.state(), a.refused("/v1/bench/run")
    return True if s["why"]["code"] == _code(r) == "NEEDS_6DOF" else str((s["why"], r))


@feature("settings")
def state(a: App):
    a.flown("l2-generic-j")
    s = a.state()
    keys, rules = [e["key"] for e in s["planned"]], {r["event"]: r["text"] for r in s["inputs"]["rules"]}
    ok = (s["why"] is None and {"launch", "burnout", "apogee", "drogue", "main", "landing"} <= set(keys) and rules == {"apogee": "EVENT APOGEE", "drogue": "EVENT DROGUE", "main": "EVENT MAIN"} and s["own_rules"] is False
          and s["inputs"]["connection"] == "loop" and s["inputs"]["format"] == "text" and len(s["choices"]["columns"]) == 15 and s["tests"] == [] and s["last"] is None and s["job"] is None and len(s["curve"]) > 100
          and abs(s["end_s"] - (next(e["t_s"] for e in s["planned"] if e["key"] == "main") + 5.0)) < 1e-9)
    return True if ok else str({k: s[k] for k in ("why", "planned", "inputs", "end_s")})[:900]


@feature("settings")
def inputs_one_undo_step(a: App):
    a.open("l1-generic-h")
    before = a.get("/v1/project/document")["text"]
    a.bench({"format": "mavlink", "pad_s": 7.5, "rules": [{"id": "a", "event": "none", "text": "ERROR"}]})
    after = a.state()["inputs"]
    now = a.module("flight")["status"] if "status" in a.module("flight") else None
    a.post("/v1/project/undo")
    back = a.get("/v1/project/document")["text"]
    a.post("/v1/project/redo")
    again = a.state()["inputs"]
    return True if after["format"] == "mavlink" and after["pad_s"] == 7.5 and back == before and again == after and '"bench"' not in before else str((after, back == before, now))[:900]


@feature("settings")
def bad_inputs_refused(a: App):
    a.flown()
    C = lambda **x: {"text": {"columns": [{"key": "clock", "unit": "ms", "digits": 0, **x}]}}  # noqa: E731
    rule = {"id": "r", "event": "apogee", "text": "A"}
    bad = {"unit": C(unit="kg"), "column": C(key="colour"), "digits": C(digits=12), "no columns": {"text": {"columns": []}}, "twice": {"text": {"columns": C()["text"]["columns"] * 2}}, "prefix": {"text": {"prefix": "a,b"}},
           "star": {"text": {"prefix": "a*"}}, "empty cells between spaces": {"text": {"separator": "space", "missing": "empty"}}, "baud": {"serial": {"baud": 10}}, "pad": {"pad_s": -1}, "word": {"player": "ghost"}, "no text": {"rules": [{**rule, "text": "  "}]},
           "two times": {"rules": [{**rule, "text": "{t_ms} {t_s}"}]}, "same id": {"rules": [rule, rule]}, "channel": {"rules": [{**rule, "way": "actuator", "channel": 17}]}, "no such event": {"rules": [{**rule, "event": "teatime"}]}, "unknown": {"speed": 2}}
    before = a.state()["inputs"]
    wrong = [k for k, x in bad.items() if _code(a.refused("/v1/bench/inputs", {"inputs": x})) not in ("BAD_SETTINGS", "NO_EVENT")]
    said = a.refused("/v1/bench/inputs", {"inputs": bad["prefix"]})
    return True if not wrong and a.state()["inputs"] == before and "separator" in str(said) else str((wrong, said))


@feature("settings")
def preview(a: App):
    a.open("l1-generic-h")
    p = a.bench({})["preview"]
    t = a.bench({"text": {"header": True, "check": "none", "prefix": "", "separator": "semicolon", "columns": [{"key": "clock", "unit": "s", "digits": 2}, {"key": "accel_z", "unit": "g", "digits": 1}, {"key": "fresh", "unit": "1", "digits": 0}]}})["preview"]
    m = a.bench({"format": "mavlink"})["preview"]
    usb = a.bench({"connection": "port", "serial": {"own_usb": True, "baud": 9600}})["preview"]["load"]
    ok = (p["lines"][0].startswith("$SIM,0,") and p["header"] is None and 50 < p["load"]["percent"] < 100 and t["header"] == "#clock_s;accel_z_g;fresh" and t["lines"][:2] == ["0.00;10.1;15", "0.01;10.1;3"]
          and m["lines"][0].startswith("HEARTBEAT: FD 09") and any(x.startswith("HIL_GPS: FD") for x in m["lines"]) and usb["percent"] is None and usb["full"] is False)
    return True if ok else str((p, t, m["lines"], usb))[:900]


@feature("settings")
def example_receiver(a: App):
    a.open("l1-generic-h")
    a.bench({"text": {"check": "crc16"}, "serial": {"baud": 230400}})
    t = a.get("/v1/bench/example")
    a.bench({"format": "mavlink"})
    m = a.get("/v1/bench/example")
    return True if all(w in t["text"] for w in ("struct BenchLine", "accel_z_m_s2", "0x1021", "Serial.begin(230400)")) and "mavlink_msg_hil_sensor_decode" in m["text"] and (t["format"], m["format"]) == ("text", "mavlink") else str((t, m))[:900]


@feature("settings")
def port_list(a: App):
    r = a.get("/v1/bench/ports")
    return True if isinstance(r["ports"], list) and r["error"] is None and r["last"] is None and all(set(p) == {"name", "description", "maker", "usb"} for p in r["ports"]) else str(r)


@feature("settings")
def port_names_refused(a: App):
    a.flown()
    a.bench({"connection": "port"})
    bad = [n for n in ("socket://127.0.0.1:4000", "rfc2217://host:23", "loop://", "\\\\.\\PhysicalDrive0", "/dev/sda", "COM", "") if _code(a.refused("/v1/bench/run", {"port": n, "word": True})) != "BAD_PORT"]
    gone = a.wait(a.post("/v1/bench/run", {"port": "COM250" if sys.platform == "win32" else "/dev/ttyUSB250", "word": True})["job_id"])
    return True if not bad and gone["state"] == "failed" and gone["error"]["code"] == "PORT_NOT_OPEN" and gone["error"]["fix"] else str((bad, gone.get("error")))


@feature("settings")
def real_port_needs_the_word(a: App):
    a.flown()
    a.bench({"connection": "port"})
    r = a.refused("/v1/bench/run", {"port": "COM5"})
    s, j = a.ask("POST", "/v1/jobs", {"kind": "bench.run", "params": {"port": "COM5"}})
    s2, j2 = a.ask("POST", "/v1/jobs", {"kind": "bench.run", "params": {"port": "COM5", "word": "yes please"}})
    return True if _code(r) == "NOT_CONFIRMED" and s == 422 and _code(j) == "NOT_CONFIRMED" and s2 >= 400 and "igniters" in str(r) else str((r, s, j, s2, j2))


@feature("settings")
def overfull_refused(a: App):
    a.flown()
    s = a.bench({"serial": {"baud": 19200}})
    r = a.refused("/v1/bench/run")
    a.post("/v1/project/inputs", {"module": "flight", "inputs": {**(a.module("flight").get("inputs") or {}), "avionics": {"accelerometer": {"rate_hz": 2000.0}}}})
    fast = a.state()["preview"]["why"]
    return True if s["preview"]["load"]["full"] is True and _code(r) == "LINE_FULL" and "baud" in str(r) and fast["code"] == "TOO_FAST" else str((s["preview"]["load"], r, fast))


# ----------------------------------------------------------------------------- tests

@feature("runs")
def practice_run(a: App):
    a.flown()
    r = a.test({**QUICK, "player": "practice"})
    ok = (r["state"] == "finished" and r["lines"] == r["lines_of_the_trace"] > 1000 and r["summary"]["all_as_planned"] and {e["event"] for e in r["events"]} == {"apogee", "main"} and r["log"][0]["text"] == "PRACTICE COMPUTER READY"
          and all(0.0 < e["off_s"] < 1.0 and e["planned_height_m"] > 700 for e in r["events"]) and r["timing"]["kept"] is not None and r["echo"] is None)
    return True if ok else str({k: r[k] for k in ("state", "summary", "events", "log", "timing")})[:900]


@feature("runs")
def live_since(a: App):
    a.flown()
    a.bench({**QUICK, "player": "perfect", "rules": [{"id": "l", "event": "launch", "text": "UP"}, {"id": "a", "event": "apogee", "text": "TOP"}]})
    jid, seen, logs, since, states = a.post("/v1/bench/run")["job_id"], [], [], 0, set()
    while a.get(f"/v1/jobs/{jid}")["state"] in ("queued", "running"):
        v = a.get(f"/v1/bench/live?since={since}")
        logs += v["log"]
        since = v["next"]
        states.add(v["state"])
        if v.get("sent"):
            seen.append((v["sent"], v["t_s"], [e["verdict"] for e in v["events"]]))
        time.sleep(0.15)
    v = a.get(f"/v1/bench/live?since={since}")
    logs += v["log"]
    ok = (len(seen) > 20 and all(b[0] >= x[0] for x, b in zip(seen, seen[1:])) and [x["text"] for x in logs] == ["UP", "TOP"] and seen[0][2] in (["not_sent", "not_sent"], ["waiting", "not_sent"], ["on_time", "not_sent"])
          and any(x[2] == ["on_time", "not_sent"] for x in seen) and "sending" in states and v["state"] == "finished" and a.ask("GET", "/v1/bench/live?since=x")[0] == 422)
    return True if ok else str((len(seen), seen[:2], logs, states, v["state"]))[:900]


@feature("runs")
def perfect_run(a: App):
    a.flown("l1-generic-h")
    rules = [{"id": "t", "event": "burnout", "text": "BURN {t_ms} ms"}, {"id": "p", "event": "apogee", "way": "pin", "pin": "dsr"}, {"id": "q", "event": "main", "way": "pin", "pin": "ri", "edge": "off"}, {"id": "s", "event": "launch", "text": "UP {t_s}"}]
    r = a.test({**QUICK, "player": "perfect", "rules": rules})
    m = a.test({**QUICK, "player": "perfect", "format": "mavlink", "rules": [{"id": "a", "event": "apogee", "way": "actuator", "channel": 3, "above": 0.5}, {"id": "t", "event": "main", "text": "MAIN"}]})
    off = {e["rule"]: e["off_s"] for e in r["events"]}
    ok = r["summary"]["all_as_planned"] and m["summary"]["all_as_planned"] and all(-0.011 <= x <= 0.03 for x in off.values()) and next(e for e in r["events"] if e["rule"] == "t")["own_time"] is True
    return True if ok else str((r["events"], m["events"], m["log"]))[:900]


@feature("runs")
def wire_run(a: App):
    a.flown()
    r = a.test({**QUICK, "player": "wire"})
    m = a.test({**QUICK, "player": "wire", "format": "mavlink"})
    ok = all(x["echo"] and x["echo"]["lines"] == x["echo"]["of"] == x["lines"] and x["echo"]["delay_50_ms"] < 5.0 and [e["verdict"] for e in x["events"]] == ["missing", "missing"] and len(x["log"]) < 5 for x in (r, m))
    return True if ok else str((r["echo"], m["echo"], r["log"][:4], r["events"]))[:900]


@feature("more")
def keep_and_undo(a: App):
    a.flown()
    empty = _code(a.refused("/v1/bench/keep"))
    a.test({**QUICK, "stop_after_s": 0.0})
    before = a.get("/v1/project/document")["text"]
    s = a.post("/v1/bench/keep", {"name": "First board"})
    twice = _code(a.refused("/v1/bench/keep"))
    t = s["tests"][0]
    a.post("/v1/project/undo")
    undone = a.get("/v1/project/document")["text"] == before
    a.post("/v1/project/redo")
    left = a.post("/v1/bench/remove", {"id": t["id"]})["tests"]
    gone = a.ask("POST", "/v1/bench/remove", {"id": t["id"]})[0]
    ok = empty == "NO_TEST" and s["kept"] and t["name"] == "First board" and t["summary"]["all_as_planned"] and "log" not in t and t["outdated"] is False and twice == "ALREADY_KEPT" and undone and left == [] and gone == 404
    return True if ok else str((empty, t, twice, undone, left, gone))[:900]


@feature("more")
def cancel(a: App):
    a.flown()
    a.bench({**QUICK, "stop": "landing"})
    jid = a.post("/v1/bench/run")["job_id"]
    while a.get("/v1/bench/live").get("sent", 0) < 200:
        time.sleep(0.05)
    t = time.perf_counter()
    a.ask("DELETE", f"/v1/jobs/{jid}")
    j = a.wait(jid)
    took = time.perf_counter() - t
    r = a.get("/v1/bench/last")
    while a.get("/v1/bench/live")["state"] != "finished":
        time.sleep(0.05)
    again = a.test({**QUICK, "stop_after_s": 0.0})
    ok = j["state"] == "cancelled" and took < 3.0 and r["state"] == "cancelled" and 200 <= r["lines"] < r["lines_of_the_trace"] and {e["verdict"] for e in r["events"]} == {"not_sent"} and again["state"] == "finished"
    return True if ok else str((j["state"], took, r["state"], r["lines"], r["events"], again["state"]))[:900]


@feature("more")
def one_at_a_time(a: App):
    a.flown()
    a.bench(QUICK)
    jid = a.post("/v1/bench/run")["job_id"]
    r = a.refused("/v1/bench/run")
    s, second = a.ask("POST", "/v1/jobs", {"kind": "bench.run", "params": {}})
    a.ask("DELETE", f"/v1/jobs/{jid}")
    a.wait(jid)
    return True if _code(r) == "BUSY" and s == 409 and _code(second) == "BUSY" else str((r, s, second))


@feature("more")
def kept_test_outdated(a: App):
    a.flown()
    a.test({**QUICK, "stop_after_s": 0.0})
    a.post("/v1/bench/keep")
    env = a.module("environment").get("inputs")
    a.post("/v1/project/inputs", {"module": "environment", "inputs": {**env, "rail": {**env["rail"], "length_m": env["rail"]["length_m"] * 1.2}}})
    stale = a.state()
    a.solve("flight")
    s = a.state()
    return True if stale["why"]["code"] == "STALE" and s["why"] is None and s["tests"][0]["outdated"] is True and s["last"]["outdated"] is True else str((stale["why"], s["why"], s["tests"][0]["outdated"], s["last"]["outdated"]))


@feature("more")
def saved_and_opened_again(a: App):
    a.flown()
    a.test({**QUICK, "stop_after_s": 0.0, "text": {"check": "crc16"}})
    a.post("/v1/bench/keep", {"name": "Kept"})
    d = a.get("/v1/project/document")["text"]
    a.open("l2-generic-j")
    other = a.state()
    path = a.dir / "again.rocketstudio"
    path.write_text(d, encoding="utf-8")
    a.post("/v1/project/open", {"path": str(path)})
    s = a.state()
    ok = other["last"] is None and other["tests"] == [] and s["inputs"]["text"]["check"] == "crc16" and s["tests"][0]["name"] == "Kept" and s["tests"][0]["outdated"] is False and a.get("/v1/project/document")["text"] == d
    return True if ok else str((other["last"], s["tests"], s["inputs"]["text"]["check"]))[:900]


@feature("files")
def csv_(a: App):
    a.flown()
    r = a.test({**QUICK, "stop_after_s": 0.0})
    f = a.post("/v1/bench/csv")
    rows = list(csv.DictReader(io.StringIO(f["text"].lstrip("\ufeff"))))
    a.post("/v1/bench/keep")
    kept = a.post("/v1/bench/csv", {"id": r["id"]})["text"]
    ok = f["filename"].endswith(".csv") and [x["Event"] for x in rows] == [e["label"] for e in r["events"]] and all(float(x["Difference [s]"]) == e["off_s"] for x, e in zip(rows, r["events"])) and rows[0]["Verdict"] == "on time" and kept == f["text"]
    return True if ok else str((f, rows))[:900]


@feature("files")
def log_file(a: App):
    if not a.state()["last"]:
        a.flown()
        a.test({**QUICK, "stop_after_s": 0.0})
    r, f = a.get("/v1/bench/last"), a.post("/v1/bench/log")
    lines = f["text"].splitlines()
    return True if f["filename"].endswith(".txt") and lines[0].startswith("#") and len(lines) == len(r["log"]) + 1 and lines[1].endswith("PRACTICE COMPUTER READY") else str(f)[:900]


@feature("files")
def agent_cannot_reach_it(a: App):
    from rocketstudio.mcp import tools
    text, names = Path(tools.__file__).read_text(encoding="utf-8"), [t["name"] for t in a.get("/v1/agent")["tools"]]
    return True if "bench" not in text.lower() and len(names) > 5 and not any(w in n for n in names for w in ("bench", "serial", "port_")) else str(names)[:600]


NAMES = {"csv_": "csv"}


def run_group(group: str) -> dict:
    a, out = App(group), {"features": {}, "wrong": {}}
    try:
        for name, fn in FEATURES[group].items():
            t = time.perf_counter()
            try:
                r = fn(a)
            except Exception as exc:  # noqa: BLE001 - said, the others still run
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
    from concurrent.futures import ProcessPoolExecutor
    todo = list(groups or FEATURES)
    out = {"features": {}, "wrong": {}}
    with ProcessPoolExecutor(max(1, min(at_once, len(todo)))) as ex:
        for r in ex.map(run_group, todo):
            out["features"].update(r["features"])
            out["wrong"].update(r["wrong"])
    return out


if __name__ == "__main__":
    r = run(sys.argv[1:])
    print(f"{sum(r['features'].values())} of {len(r['features'])} features answered as they should")
    raise SystemExit(0 if all(r["features"].values()) else 1)
