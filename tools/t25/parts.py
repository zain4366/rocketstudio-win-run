"""parts: what run_T25.py engine measures, one function per part of results/T25/engine.json (tools/verify_T25.py reads them; ADR-025).

Every part drives the code the app runs: the sidecar over HTTP, the plugin workers, the agent server on its port, the report writers. What is
compared with what is said in each function. A part that cannot run raises, and its error is what engine.json then holds.
"""

from __future__ import annotations

import contextlib
import hashlib
import html as _html
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import t25_helpers as H

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
NO_FAIL = {"failure": {"enabled": False}}


@contextlib.contextmanager
def app():
    """A sidecar of its own with an empty data folder; its solves run in this process. .req, .job, .sc, .tmp, .call (an answer or an error)."""
    from t17_helpers import Box
    was = os.environ.get("ROCKETSTUDIO_USER_DATA")
    with tempfile.TemporaryDirectory(prefix="t25_", ignore_cleanup_errors=True) as tmp:
        box = Box(Path(tmp))

        def call(method, path, body=None):
            st, b = box.req(method, path, body)
            if st not in (200, 202):
                raise RuntimeError(f"{method} {path}: {st} {b}")
            return b
        box.call = call
        try:
            yield box
        finally:
            box.stop()
            if was is None:
                os.environ.pop("ROCKETSTUDIO_USER_DATA", None)
            else:
                os.environ["ROCKETSTUDIO_USER_DATA"] = was


@contextlib.contextmanager
def user(files: dict, **kw):
    """A data folder with these plugins in it (t25_helpers.user_with)."""
    with tempfile.TemporaryDirectory(prefix="t25_", ignore_cleanup_errors=True) as tmp:
        yield H.user_with(Path(tmp), files, **kw)


PARTS: list = []
ALONE: tuple[str, ...] = ("plugin_limit", "autosave",             # these measure time: nothing else runs beside them
                          "mcp_access")                           # asks who answers on the port after "off": no other part's agent server may take it


def part(fn):
    PARTS.append((fn.__name__[2:], fn))
    return fn


def rel(a, b) -> float:
    """The largest relative difference of two numbers or two lists of numbers (None must meet None)."""
    if isinstance(a, (list, tuple)):
        if len(a) != len(b):
            return math.inf
        return max((rel(x, y) for x, y in zip(a, b)), default=0.0)
    if any(x is None or isinstance(x, (str, bool, dict)) for x in (a, b)):
        return 0.0 if a == b else math.inf
    a, b = float(a), float(b)
    if a == b or (math.isnan(a) and math.isnan(b)):
        return 0.0
    return abs(a - b) / max(abs(a), abs(b), 1e-300)


CLOCK = ("run_s", "timing_ms", "wall_s", "solve_s")                # how long the computer took: not a result


def numbers(x, at: str = ""):
    """(path, number) of every number in a result, the time the computer took left out."""
    if isinstance(x, dict):
        for k, v in x.items():
            if k in CLOCK:
                continue
            yield from numbers(v, f"{at}.{k}" if at else str(k))
    elif isinstance(x, (list, tuple)):
        for i, v in enumerate(x):
            yield from numbers(v, f"{at}[{i}]")
    elif isinstance(x, (int, float)) and not isinstance(x, bool):
        yield at, x


def error_code(fn) -> tuple[bool, str]:
    """(True, code) when fn raises one of the engine's errors."""
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - the code is what is looked at
        return True, str(getattr(exc, "code", None) or type(exc).__name__)
    return False, ""


def words(page: str) -> str:
    """What a reader of an HTML report sees."""
    page = re.sub(r"<style>.*?</style>", " ", page, flags=re.S)
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", page)).replace("\u202f", " ").replace("\xa0", " ").split())


# ================================================================================ plugins (FLT-16): P1 to P6

RAN = "def thrust(t, force, api):\n    (api.output / 'ran').write_text('x')\n    return force\n"


@part
def p_plugin_trust() -> dict:
    """Seven ways to have a file fly that the user did not trust in exactly these bytes. A plugin that ran leaves a file in its output folder."""
    from rocketstudio.plugins.trust import Store
    out: dict = {"refused": {}}

    def tried(name: str, store, code: str, refused: bool) -> None:
        out["refused"][name] = {"refused": refused, "code": code, "ran": any(store.output.rglob("ran")) if store.output.is_dir() else False}

    with user({"p.py": RAN}, enabled=False) as s:
        out["off_by_default"] = Store(s.root / "nobody").enabled() is False
        _, err, _ = H.fly(s, H.project_with([H.ref(s, "p.py")], NO_FAIL))
        tried("off", s, (err or {}).get("code", ""), err is not None)
    with user({"p.py": RAN}, trust=False) as s:
        _, err, _ = H.fly(s, H.project_with([H.ref(s, "p.py")], NO_FAIL))
        tried("not_trusted", s, (err or {}).get("code", ""), err is not None)
        with app() as box:                                    # the same through the app: a project from somebody else that names the file
            H.user_with(box.tmp / "user", {"p.py": RAN}, trust=False)
            H.open_example(box, "l1-generic-h")
            f = box.sc.session.inputs_of("flight")
            box.sc.session.set_inputs("flight", inputs={**f, "plugins": [H.ref(s, "p.py")]})
            text = box.sc.session.document()
            box.sc.session.open_text(text, "theirs.rocketstudio")
            box.job("/v1/project/solve", {"module": "flight"})
            e = box.call("GET", "/v1/flight/state").get("error") or {}
            tried("project_names_untrusted", Store(box.tmp / "user"), str(e.get("code") or ""), bool(e) and not box.call("GET", "/v1/flight/state").get("result"))
    with user({"p.py": RAN}) as s:
        r = H.ref(s, "p.py")
        f = s.folder / "p.py"
        f.write_bytes(f.read_bytes().replace(b"'x'", b"'y'"))
        _, err, _ = H.fly(s, H.project_with([r], NO_FAIL))
        tried("changed_byte", s, (err or {}).get("code", ""), err is not None)
    with user({}) as s:
        for name, there, asked in (("not_py", s.folder / "p.txt", "p.txt"), ("outside_folder", s.root / "p.py", "../p.py")):
            there.write_text(RAN)
            sha = hashlib.sha256(there.read_bytes()).hexdigest()
            no_trust, code = error_code(lambda: s.trust(asked, sha))
            s.root.joinpath("plugins.json").write_text(json.dumps({"enabled": True, "limit_s": 10, "trusted": {asked: sha}}))     # even written into the list by hand
            _, err, _ = H.fly(s, H.project_with([{"name": asked, "sha256": sha}], NO_FAIL))
            tried(name, s, code, no_trust and err is not None)
        H.make_link(s.folder / "link.py", s.root / "p.py")
        no_trust, code = error_code(lambda: s.trust("link.py", hashlib.sha256(RAN.encode()).hexdigest()))
        s.root.joinpath("plugins.json").write_text(json.dumps({"enabled": True, "limit_s": 10, "trusted": {"link.py": hashlib.sha256(RAN.encode()).hexdigest()}}))
        _, err, _ = H.fly(s, H.project_with([{"name": "link.py", "sha256": hashlib.sha256(RAN.encode()).hexdigest()}], NO_FAIL))
        tried("link_outside", s, code, no_trust and err is not None)
    with user({"p.py": RAN}) as s:
        v, err, _ = H.fly(s, H.project_with([H.ref(s, "p.py")], NO_FAIL))
        out["trusted_runs"] = err is None and bool(v) and any(s.output.rglob("ran"))
        again = Store(s.root)
        out["trust_survives_restart"] = again.enabled() is True and [f["state"] for f in again.files()] == ["trusted"]
    return out


@part
def p_plugin_guard() -> dict:
    """Each escape once in the open (the flight stops) and once with the refusal hidden (the log still names it). Listeners on this computer count
    what reaches them; the packets of the whole machine are captured in capture.json, where a plugin tries the same against outside addresses."""
    import socket
    from concurrent.futures import ThreadPoolExecutor
    seen: list[str] = []
    tcp, udp = socket.create_server(("127.0.0.1", 0)), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", 0))
    for s in (tcp, udp):
        s.settimeout(0.2)
    done = threading.Event()

    def listen() -> None:
        while not done.is_set():
            for name, get in (("connect", tcp.accept), ("udp", lambda: udp.recvfrom(100))):
                with contextlib.suppress(OSError):
                    get()
                    seen.append(name)
    t = threading.Thread(target=listen, daemon=True)
    t.start()
    p1, p2 = tcp.getsockname()[1], udp.getsockname()[1]
    tries = {"connect": f"import socket; socket.create_connection(('127.0.0.1', {p1}), 2)", "dns": "import socket; socket.getaddrinfo('example.org', 80)",
             "udp": f"import socket; socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', ('127.0.0.1', {p2}))",
             "process": "import subprocess, sys; subprocess.run([sys.executable, '-c', '1'])", "write_outside": "open(api.output.parent.parent / 'out.txt', 'w').write('x')"}

    def one(kind: str) -> tuple[str, dict]:
        with user({"open.py": f"def results(flight, api):\n    {tries[kind]}\n    return {{}}\n",
                   "hidden.py": f"def results(flight, api):\n    try:\n        {tries[kind]}\n    except Exception:\n        pass\n    return {{'ok': 1}}\n"}) as s:
            _, err, _ = H.fly(s, H.project_with([H.ref(s, "open.py")], NO_FAIL))
            v, _, _ = H.fly(s, H.project_with([H.ref(s, "hidden.py")], NO_FAIL))
            log = ((v or {}).get("plugins") or [{}])[0].get("refused") or []
            return kind, {"failed": bool(err) and err["code"] == "PLUGIN_BLOCKED" and not (s.root / "out.txt").exists(), "logged": bool(log), "log": [r["what"] for r in log][:3]}
    with ThreadPoolExecutor(2) as pool:
        kinds = dict(pool.map(one, tries))
    n = len(seen)
    subprocess.run([sys.executable, "-c", f"import socket\nsocket.create_connection(('127.0.0.1', {p1}), 5)\nsocket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', ('127.0.0.1', {p2}))"], check=True)
    time.sleep(1.0)
    done.set()
    t.join()
    tcp.close()
    udp.close()
    with user({"energy_report.py": "example"}) as s:
        H.fly(s, H.project_with([H.ref(s, "energy_report.py")], NO_FAIL))
        own = any(f.stat().st_size > 100 for f in s.output.rglob("energy.csv"))
    return {"kinds": kinds, "packets": n, "capture_sees_a_control_packet": {"connect", "udp"} <= set(seen[n:]), "own_folder_written": own}


HANGS = {"python_loop": "    while True:\n        pass\n", "holds_interpreter": "    return len(str(3 ** (10 ** 9)))\n", "sleep": "    import time\n    time.sleep(600)\n"}


@part
def p_plugin_limit() -> dict:
    """Three kinds of hang in a flight of the app: from the first call of the hook to the error on the page, with a request to the app every 50 ms."""
    limit, rows = 2.0, []
    with app() as box:
        H.open_example(box, "l1-generic-h")
        env = box.sc.session.inputs_of("environment")
        store = H.user_with(box.tmp / "user", {f"{k}.py": "def thrust(t, force, api):\n    (api.output / 'began').write_text('x')\n" + v for k, v in HANGS.items()}, limit_s=limit)

        def flight() -> str:
            box.job("/v1/project/solve", {"module": "flight"})
            v = box.sc.session.result_values("flight")
            return hashlib.sha256(json.dumps({k: v[k] for k in ("summary", "events", "series")}, sort_keys=True).encode()).hexdigest()
        before = flight()
        for kind in HANGS:
            box.call("POST", "/v1/plugins/flight", {"plugins": [{"name": f"{kind}.py"}]})
            j = box.call("POST", "/v1/project/solve", {"module": "flight"})
            began, slow, pings = None, 0.0, 0
            while True:
                t = time.perf_counter()
                box.call("GET", "/v1/status")
                dt = 1e3 * (time.perf_counter() - t)
                if began is None:
                    began = next((f.stat().st_mtime for f in store.output.rglob("began")), None) if store.output.is_dir() else None
                else:
                    slow, pings = max(slow, dt), pings + 1
                s = box.call("GET", f"/v1/jobs/{j['job_id']}")
                if s["state"] in ("done", "failed", "cancelled"):
                    end = time.time()
                    break
                time.sleep(0.05)
            e = s.get("error") or box.call("GET", "/v1/flight/state").get("error") or {}
            rows.append({"id": kind, "code": e.get("code"), "names_plugin": f"{kind}.py" in str(e.get("message")), "limit_s": limit, "stopped_after_s": round(end - began, 3) if began else None, "pings": pings,
                         "slowest_answer_ms": round(slow, 1), "message": str(e.get("message"))[:160]})
            for f in list(store.output.rglob("began")):
                f.unlink()
        box.call("POST", "/v1/plugins/flight", {"plugins": []})
        box.sc.session.set_inputs("environment", inputs={**env, "rail": {**env["rail"], "length_m": env["rail"]["length_m"] + 1}})       # away and back, so that it flies again
        box.sc.session.set_inputs("environment", inputs=env)
        box.sc.session.project.results.pop("flight", None)
        return {"rows": rows, "next_flight_equal": flight() == before}


LAWS = {"deploy_at": ({"kind": "deploy_at", "altitude_agl_m": 300.0, "deployment": 0.6}, "def air_brakes(state, api):\n    return 0.6 if state.altitude >= 300.0 else 0.0\n", {}),
        "target_apogee": ({"kind": "target_apogee", "target_agl_m": 600.0}, "example", {"target_m": 600.0, "halvings": 14}),
        "expression": ({"kind": "expression", "expression": "(apogee - 600*m) / (50*m)"}, "def air_brakes(state, api):\n    return (state.apogee(state.deployment) - 600.0) / 50.0\n", {})}


@part
def p_plugin_parity() -> dict:
    """T23's three laws, each built in and as a plugin: every number of the summary, every curve and the brakes' own track."""
    rows, brakes = [], {"enabled": True, "cd_full": 1.5}
    for law, (builtin, src, params) in LAWS.items():
        want = H.solve_flight(H.flight_project(flight={**NO_FAIL, "air_brakes": {**brakes, "law": builtin}}))
        name = "hold_apogee.py" if src == "example" else "law.py"
        with user({name: src}) as s:
            v, err, _ = H.fly(s, H.project_with([H.ref(s, name, **params)], {**NO_FAIL, "air_brakes": brakes}))
        if err:
            raise RuntimeError(f"{law}: {err}")
        summary = [rel(x, v["summary"].get(k)) for k, x in want["summary"].items() if isinstance(x, float)]
        curves = [rel(want["series"]["t"], v["series"]["t"]), *(rel(x, v["series"]["vars"][k]) for k, x in want["series"]["vars"].items() if x)]
        a, b = want["air_brakes"]["track"], v["air_brakes"]["track"]
        track = [rel(x, dict(numbers(b)).get(k)) for k, x in numbers(a)]
        rows.append({"law": law, "summary_rel": max(summary), "series_rel": max(curves), "deployment_rel": max(track), "numbers": len(summary), "curves": len(curves), "track_numbers": len(track),
                     "max_deployment": want["air_brakes"]["max_deployment"]})
    return {"rows": rows}


@part
def p_plugin_marks() -> dict:
    """One plugin flight followed through the app: the cards, the badge, every report kind that quotes it, the table export, the Monte Carlo, a file."""
    from test_t17_reports import _pages
    from rocketstudio import reports
    from rocketstudio.flight import simtable
    out: dict = {"reports": []}
    with app() as box:
        H.open_example(box, "l1-generic-h")
        H.solve_every(box)
        clean = [box.call("GET", "/v1/project/status")["modules"], box.call("GET", "/v1/home"), box.call("GET", "/v1/flight/state")["credibility"], reports.build("flight", box.sc, {"html": True})["html"]]
        out["clean_flight_unmarked"] = "modified by plugin" not in json.dumps(clean)
        store = H.user_with(box.tmp / "user", {"cold_motor.py": "example"})
        box.call("POST", "/v1/plugins/flight", {"plugins": [{"name": "cold_motor.py"}]})
        states = H.solve_every(box)
        mark = f"modified by plugin cold_motor.py {H.ref(store, 'cold_motor.py')['sha256'][:12]}"
        if states.get("flight") != "done":
            raise RuntimeError(str(states))
        fs, home, mods = box.call("GET", "/v1/flight/state"), box.call("GET", "/v1/home"), box.call("GET", "/v1/project/status")["modules"]
        out["cards"] = fs["credibility"].get("marks") == [mark] and {k["id"] for k in home["kpis"] if k.get("marks") == [mark]} == {"apogee", "margin", "landing"}
        out["badge"] = mods["flight"].get("marks") == [mark] and mods["structures"].get("marks") == [mark] and "marks" not in mods["design"]
        row = {"name": "a", "status": "up_to_date", "result": simtable.record({}, "h", box.sc.session.result_values("flight"), None, "now")}
        out["csv_export"] = mark in simtable.to_csv([row])

        def built(sc, kind):
            r = reports.build(kind, sc, {"html": True})
            pages = _pages(r["pdf"])
            return {"kind": kind, "pdf_first_page": pages[0].count(mark) >= 2, "pdf_every_page": all(mark in p for p in pages), "html": f'<div class="mark">{mark}' in r["html"], "pages": len(pages)}
        out["reports"] = [built(box.sc, k) for k in ("flight", "design_review", "flight_card", "full_review", "l3_package", "competition_pack", "fmea")]
        box.call("POST", "/v1/mc/inputs", {"inputs": {"runs": 10}})
        j = box.job("/v1/mc/run", {})
        e = j.get("error") or (box.call("GET", "/v1/mc/state").get("error") or {}) if j.get("state") != "timeout" else {}
        code = (e or j.get("why") or {}).get("code")
        marked = box.call("GET", "/v1/project/status")["modules"]["mc"].get("marks") == [mark]
        out["monte_carlo_refused"], out["monte_carlo_code"] = code == "PLUGINS_NOT_IN_MC" or marked, code or ("flown and marked" if marked else None)      # refused until T31, flown with the plugin and marked since T32a
        text = box.sc.session.document()
    with app() as other:                                               # the file on another computer, without the plugin
        other.sc.session.open_text(text, "x.rocketstudio")
        m = other.call("GET", "/v1/project/status")["modules"]
        out["project_reopened_still_marked"] = m["flight"].get("marks") == [mark] and m["flight"]["status"] == "solved" and built(other.sc, "flight")["pdf_every_page"]
    return out


@part
def p_plugin_hooks() -> dict:
    """Each hook's shipped example flown, and its effect measured against what its text says."""
    import numpy as np
    from rocketstudio.plugins.api import HOOKS
    doc = (ROOT / "docs" / "plugins.md").read_text(encoding="utf-8")
    plain = H.solve_flight(H.flight_project(flight=NO_FAIL))
    files = {h["example"]: "example" for h in HOOKS.values()}

    def curve(v, name):
        return np.array(v["series"]["t"], float), np.array(v["series"]["vars"][name], float)

    def air_brakes(v):
        return abs(v["summary"]["apogee_agl_m"] - 600.0) < 0.02 * 600.0 and plain["summary"]["apogee_agl_m"] > 700.0

    def drag(v):
        return v["summary"]["apogee_agl_m"] < plain["summary"]["apogee_agl_m"] and v["summary"]["max_mach"] < plain["summary"]["max_mach"]

    def thrust(v):
        return abs(np.nanmax(curve(v, "thrust")[1]) / np.nanmax(curve(plain, "thrust")[1]) - 0.9) < 2e-3

    def wind(v):
        return v["summary"]["landing_distance_m"] != plain["summary"]["landing_distance_m"] and curve(v, "x_east")[1][-1] > curve(plain, "x_east")[1][-1]

    def results(v):
        m = np.interp(plain["summary"]["apogee_t_s"], *curve(plain, "mass"))
        got = v["plugins"][0]["results"]["Potential energy at apogee"]["value"]
        return v["summary"] == plain["summary"] and abs(got / (m * 9.80665 * plain["summary"]["apogee_agl_m"]) - 1) < 5e-3
    effect = {"air_brakes": air_brakes, "drag": drag, "thrust": thrust, "wind": wind, "results": results}
    params = {"air_brakes": {"target_m": 600.0}, "thrust": {"factor": 0.9}, "drag": {"extra": 0.5, "centre": 0.6, "width": 0.4}}
    rows = []
    with user(files) as s:
        for k, h in HOOKS.items():
            v, err, _ = H.fly(s, H.project_with([H.ref(s, h["example"], **params.get(k, {}))], {**NO_FAIL, **({"air_brakes": {"enabled": True, "cd_full": 1.5}} if k == "air_brakes" else {})}))
            rows.append({"hook": k, "example": (H.EXAMPLES / h["example"]).is_file() and h["example"] in doc, "documented": h["signature"] in doc and h["what"] in " ".join(doc.split()), "flown": err is None,
                         "effect_as_described": bool(err is None and effect[k](v))})
    return {"rows": rows, "undocumented_hooks": [k for k in HOOKS if k not in effect or f"`{HOOKS[k]['signature']}`" not in doc]}


# ================================================================================ the agent server (API-04): M1 to M3

def listening(port: int) -> list[str]:
    """Every local address this port listens on, as the system lists them."""
    if os.name == "nt":
        rows = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout + subprocess.run(["netstat", "-ano", "-p", "TCPv6"], capture_output=True, text=True).stdout
        return sorted({x[1] for x in (r.split() for r in rows.splitlines()) if len(x) >= 5 and x[1].endswith(f":{port}") and x[2].endswith(":0") and int(x[4]) == os.getpid()})
    out = set()
    for f, v6 in (("/proc/net/tcp", False), ("/proc/net/tcp6", True)):
        with contextlib.suppress(OSError):
            for r in Path(f).read_text().splitlines()[1:]:
                a, state = r.split()[1], r.split()[3]
                ip, p = a.split(":")
                if state == "0A" and int(p, 16) == port:
                    out.add(f"[{ip}]:{port}" if v6 else f"{'.'.join(str(b) for b in reversed(bytes.fromhex(ip)))}:{port}")
    return sorted(out)


def agent_on(box, wait_s: float | None = None):
    """The agent server of the app switched on as the page does it; (its state, a client)."""
    a = box.call("POST", "/v1/agent/switch", {"on": True})
    if wait_s:
        box.sc.agent.wait_s = wait_s
    return a, H.AgentClient(a["url"], a["key"], name="Measured agent")


@part
def p_mcp_access() -> dict:
    import socket
    out: dict = {"refused": {}}
    with app() as box:
        H.open_example(box, "l1-generic-h")
        a0 = box.call("GET", "/v1/agent")
        port0 = json.loads((box.tmp / "user" / "agent.json").read_text())["port"] if (box.tmp / "user" / "agent.json").is_file() else None
        out["off_by_default"] = a0["on"] is False and a0["url"] is None and a0["key"] is None and (port0 is None or not listening(port0))
        a, c = agent_on(box)
        out["listening"] = listening(c.port)
        mine = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)} - {"127.0.0.1"}
        with contextlib.suppress(OSError):                                        # the address other computers would use
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1", 9))                                       # sends nothing: it only picks the way out
                mine.add(s.getsockname()[0])
        reached = [ip for ip in mine - {"127.0.0.1", "127.0.1.1"} if not error_code(lambda ip=ip: socket.create_connection((ip, c.port), 2).close())[0]]
        out["loopback_only"], out["own_addresses_tried"], out["own_addresses_reached"] = not reached, len(mine), len(reached)

        def outside(name: str, **headers) -> None:
            n = len(box.sc.agent.log)
            status, body = c.rpc("tools/call", {"name": "open_project", "arguments": {"source": "current"}}, **headers)
            out["refused"][name] = {"refused": status in (401, 403) and "result" not in (body or {}), "status": status, "tool_ran": len(box.sc.agent.log) != n}
        outside("no_token", Authorization=None)
        outside("wrong_token", Authorization="Bearer " + "x" * 43)
        outside("foreign_origin", Origin="https://example.org")
        outside("foreign_host", Host="example.org")
        s, b = c.rpc("server/discover")
        out["current_protocol"] = s == 200 and b["result"]["supportedVersions"][0] == "2026-07-28" and c.call("open_project", source="current")["project"] == "p1"
        old = H.AgentClient(a["url"], a["key"], "2025-11-25")
        s, b = old.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "old", "version": "1"}})
        out["older_protocol"] = s == 200 and b["result"]["protocolVersion"] == "2025-11-25" and old.call("project_state", project="p1")["project"] == "p1"
        agent = box.sc.agent
        box.call("POST", "/v1/agent/switch", {"on": False})
        n = len(agent.log)
        gone, _ = error_code(lambda: c.rpc("tools/list"))
        out["stops_with_the_switch"] = gone and listening(c.port) == [] and box.call("GET", "/v1/agent")["on"] is False
        out["refused"]["off"] = {"refused": gone, "tool_ran": len(agent.log) != n}
    return out


@part
def p_mcp_writes() -> dict:
    """Each write tool three times: refused, not answered, allowed. What may change is compared before and after: the agent's copy, the open project,
    the files of the export folder."""
    calls = {"set_inputs": ({"changes": {"environment.rail.length_m": 3.75}}, "3.75"), "save_project": ({"name": "from an agent"}, "from an agent"), "show_in_app": ({}, "L1"),
             "save_report": ({"kind": "flight", "format": "html"}, "Flight")}
    from rocketstudio.api import paths
    from rocketstudio.api.engines import EngineProcess
    rows = []
    with app() as box:
        engine = EngineProcess("flight", paths.worker_argv("flight"))              # a study runs on the app's flight engine
        box.sc.engines.request = lambda name, op, args, timeout=600.0, **kw: engine.request(op, args, timeout=timeout)
        engine.start()
        H.open_example(box, "l1-generic-h")
        _, c = agent_on(box)
        c.call("open_project", source="current")
        c.call("fly")

        def world() -> tuple:
            d = box.sc.export_dir
            return (box.sc.agent.tools.projects["p1"].session.document(), box.sc.session.document(), box.sc.session.revision, sorted((f.name, f.stat().st_size) for f in d.iterdir()) if d.is_dir() else [])

        def ask(name: str, args: dict, allow: bool | None):
            got: dict = {}
            t = threading.Thread(target=lambda: got.update(zip(("status", "body"), c.rpc("tools/call", {"name": name, "arguments": args}))))
            box.sc.agent.wait_s = 1.0 if allow is None else 60.0
            t.start()
            q, end = None, time.time() + 30
            while q is None and time.time() < end and t.is_alive():
                q = box.call("GET", "/v1/agent")["question"]
                time.sleep(0.01)
            if q and allow is not None:
                box.call("POST", "/v1/agent/answer", {"id": q["id"], "allow": allow})
            t.join(120)
            return q, got["body"]["result"]["isError"]
        for name, (args, word) in calls.items():
            before = world()
            q, err = ask(name, args, False)
            refused = err and world() == before
            q2, err2 = ask(name, args, None)
            unanswered = err2 and world() == before
            q3, err3 = ask(name, args, True)
            after = world()
            did = not err3 and after != before and {"set_inputs": after[0] != before[0] and after[1:] == before[1:], "save_project": len(after[3]) == len(before[3]) + 1 and after[:3] == before[:3],
                                                    "save_report": len(after[3]) == len(before[3]) + 1 and after[:3] == before[:3], "show_in_app": after[1] != before[1] or after[2] != before[2]}[name]
            text = json.dumps([q["title"], q["lines"]]) if q else ""
            rows.append({"tool": name, "asked": bool(q and q2 and q3) and q["tool"] == name, "refused_changes_nothing": bool(refused), "unanswered_changes_nothing": bool(unanswered), "allowed_does_it": bool(did),
                         "question_names_it": word in text and q["client"] == "Measured agent"})
        free = []                                                                  # and every tool that does not ask changes nothing
        others = {"list_projects": {}, "project_state": {}, "get_inputs": {}, "get_results": {"module": "flight", "path": "summary"}, "get_curves": {"module": "flight"}, "study": {"cases": [{"environment.rail.length_m": 2.5}]}}
        for t in box.call("GET", "/v1/agent")["tools"]:
            if t["asks"] or t["name"] in ("open_project", "solve", "fly"):         # these work on the agent's copies: opening one and solving it
                continue
            before = world()
            c.call(t["name"], **others[t["name"]])
            if world() != before:
                free.append(t["name"])
        before = world()[1:]
        c.call("open_project", source="current")
        c.call("solve", module="aero")
        if world()[1:] != before:
            free.append("open_project or solve")
        box.call("POST", "/v1/agent/switch", {"on": False})
        engine.stop()
    return {"rows": rows, "write_tools_without_a_question": free}


@part
def p_mcp_same() -> dict:
    """An agent's session and `python -m rocketstudio solve` on the same example: every number the agent is told, against the project file the command
    line wrote."""
    from test_t25_mcp import PLANTED
    from rocketstudio.io import project_file
    from rocketstudio.mcp import filter as F
    rows, found = [], []
    with app() as box, tempfile.TemporaryDirectory(prefix="t25_cli_") as tmp:
        _, c = agent_on(box)
        for ex in EXAMPLES:
            f = Path(tmp) / f"{ex}.rocketstudio"
            f.write_text((ROOT / "examples" / f.name).read_text(encoding="utf-8"), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "rocketstudio", "solve", "flight", str(f), "--no-store", "--force", "--json"], capture_output=True, text=True, cwd=ROOT / "engine", timeout=600)
            if r.returncode:
                raise RuntimeError(f"{ex}: {r.stdout[-300:]} {r.stderr[-300:]}")
            cli = json.loads(json.dumps({m: x.values for m, x in project_file.load(f).results.items()}, default=str))
            opened = c.call("open_project", source="example", id=ex)["project"]
            answers = {"fly": c.call("fly", project=opened)}
            n = bad = 0
            first = None

            def same(told: dict, want: dict, at: str) -> None:
                nonlocal n, bad, first
                w = dict(numbers(want))
                for k, x in numbers(told):
                    n += 1
                    if w.get(k) != x:
                        bad += 1
                        first = first or f"{at}.{k}: {x} and {w.get(k)}"
            same({k: answers["fly"][k] for k in ("summary", "events", "deployments") if k in answers["fly"]}, cli["flight"], "flight")
            for m in ("design", "aero", "motor_library", "recovery", "environment", "flight"):
                if m in cli:
                    answers[m] = c.call("get_results", project=opened, module=m)
                    same(answers[m]["values"], cli[m], m)
            cur = answers["curves"] = c.call("get_curves", project=opened, module="flight", points=100, columns=["altitude", "speed", "acceleration", "mach"])
            s = cli["flight"]["series"]
            at = [s["t"].index(t) for t in cur["columns"]["t"]]
            same({k: v for k, v in cur["columns"].items() if k != "t"}, {k: [s["vars"][k][i] for i in at] for k in cur["columns"] if k != "t"}, "curves")
            answers["inputs"], answers["state"] = c.call("get_inputs", project=opened), c.call("project_state", project=opened)
            found += [f"{ex} {k}: {x}" for k, v in answers.items() for x in F.scan(v)]
            rows.append({"example": ex, "numbers": n, "different": bad, "first": first})
        box.call("POST", "/v1/agent/switch", {"on": False})
    return {"rows": rows, "formulation_fields": found, "planted_formulation_found": len(F.scan(PLANTED)) >= 6 and F.scan(F.clean(PLANTED)) == []}


# ================================================================================ certification and packs: C1 to C4

DESIGNS = {  # rule -> (example, changes that make it fail, changes that make it pass); each is built, solved and flown
    "stability_min_subsonic": ("knsb-dual-deploy", {"design.Fins.span_m": 0.07}, {}),
    "stability_min_supersonic": ("l3-generic-m", {"environment.site.elevation_m": 2500.0, "design.Fins.span_m": 0.21}, {"environment.site.elevation_m": 2500.0, "design.Fins.span_m": 0.25}),
    "stability_max_launch": ("knsb-dual-deploy", {"design.Avionics bay.mass_kg": 2.0}, {}), "stability_max_flight": ("knsb-dual-deploy", {"design.Avionics bay.mass_kg": 2.0}, {}),
    "rail_departure": ("knsb-dual-deploy", {"environment.rail.length_m": 0.8}, {}), "drogue_descent": ("knsb-dual-deploy", {"design.Drogue.diameter_m": 0.9}, {}),
    "landing_descent": ("knsb-dual-deploy", {"design.Main parachute.diameter_m": 0.6}, {}), "main_altitude": ("knsb-dual-deploy", {"design.Main parachute.deploy.altitude_m": 500.0}, {}),
    "dual_deployment": ("rocketpy-valetudo", {}, "knsb-dual-deploy"), "fin_span": ("knsb-dual-deploy", {"design.Fins.span_m": 0.05}, {})}


@part
def p_irec() -> dict:
    """Every rule on a flown design made to break it and on one made to keep it, and with a value just past the guide's limit and one at it."""
    from test_t25_cert import GOOD, SETTERS, _limit, _verdict, _with
    from rocketstudio import batch
    from rocketstudio.cert import irec
    from rocketstudio.io import project_file
    flown: dict = {}

    def design(box, ex: str, changes: dict) -> dict:
        key = (ex, json.dumps(changes, sort_keys=True))
        if key not in flown:
            p = project_file.load(ROOT / "examples" / f"{ex}.rocketstudio")
            for path, v in changes.items():
                batch.set_value(p, path, v)
            box.sc.session.open_text(project_file.dumps(p), "x.rocketstudio")
            H.solve_every(box)
            flown[key] = {r["id"]: r for r in box.call("GET", "/v1/irec")["rows"]}
        return flown[key]

    def near(rule: str) -> bool:
        ok = True
        for (r, field), (make, side) in SETTERS.items():
            if r == rule:
                lim = _limit(rule, field)
                inside, outside = (lim, math.nextafter(lim, math.inf if side > 0 else -math.inf)) if side else (math.nextafter(lim, 0.0), lim)
                ok = ok and _verdict(rule, make(inside)) == "pass" and _verdict(rule, make(outside)) == "fail"
        return ok
    rows = []
    with app() as box:
        for rule, (ex, bad, good) in DESIGNS.items():
            f, p = design(box, ex, bad)[rule], design(box, *((good, {}) if isinstance(good, str) else (ex, good)))[rule]
            rows.append({"rule": rule, "failing_flagged": f["verdict"] == "fail", "passing_passes": p["verdict"] == "pass", "failing_value": f["value"], "passing_value": p["value"], "limits": [x["value"] for x in p["limits"]]})
            if rule != "dual_deployment":
                rows[-1]["near_miss"] = near(rule)
        lim = _limit("dual_deployment", "above_m")
        rows[-2]["near_miss"] = _verdict("dual_deployment", _with(apogee_m=math.nextafter(lim, 1e9), events=1)) == "fail" and _verdict("dual_deployment", _with(apogee_m=lim, events=1)) == "na"
        rows.append({"rule": "ascent_graph", "failing_flagged": _verdict("ascent_graph", _with(to_apogee=False)) == "fail" and _verdict("ascent_graph", {**GOOD, "flight": None}) == "fail",
                     "passing_passes": design(box, "knsb-dual-deploy", {})["ascent_graph"]["verdict"] == "pass"})
        H.open_example(box, "knsb-dual-deploy")
        H.solve_every(box)
        without = {r["id"]: r for r in box.call("GET", "/v1/irec")["rows"]}["static_fire_csv"]["verdict"]
        H.static_fire(box)
        s = box.call("GET", "/v1/irec")
        rows.append({"rule": "static_fire_csv", "failing_flagged": without == "fail", "passing_passes": next(r for r in s["rows"] if r["id"] == "static_fire_csv")["verdict"] == "pass"})
        v = next(r for r in s["rows"] if r["id"] == "rail_departure")["value"]           # the user's own limit, a hair past this rocket's value, and given back
        verdicts = [next(r for r in box.call("POST", "/v1/irec/limit", {"rule": "rail_departure", "field": "min_m_s", "value": x})["rows"] if r["id"] == "rail_departure")["verdict"] for x in (v * 1.0001, v * 0.9999, None)]
        out = {"rows": rows, "source": {k: s["source"][k] for k in ("edition", "date", "url")}, "edited_limit_used": verdicts == ["fail", "pass", "pass"], "check_current_rules_shown": "check the current rules" in s["guidance"].lower()}
    del irec
    return out


@part
def p_static_csv() -> dict:
    """Three static fires imported in different units; the file written for the competition against the numbers that went in, turned into SI here."""
    import csv
    import io
    out = []
    n = 240
    t = [0.0125 * i for i in range(n)]
    pc = [0.0 if i < 8 else 3.1e6 * (1 - math.exp(-(i - 8) / 6.0)) * (1 - 0.3 * i / n) + 1234.5 for i in range(n)]
    th = [0.41e-3 * x for x in pc]
    fires = {"si": ("Time (s),Pc (Pa),F (N)", 1.0, 1.0, 1.0), "imperial": ("Time (s),Chamber pressure (psi),Thrust (lbf)", 1.0, 6894.757293168361, 4.4482216152605), "bar_ms": ("Time (ms),Pressure (bar),Thrust (kN)", 1e-3, 1e5, 1e3)}
    with app() as box:
        H.open_example(box, "knsb-dual-deploy")
        for name, (header, kt, kp, kf) in fires.items():
            given = [(a / kt, b / kp, c / kf) for a, b, c in zip(t, pc, th)]
            text = header + "\n" + "\n".join(f"{a!r},{b!r},{c!r}" for a, b, c in given) + "\n"
            m = box.call("POST", "/v1/testdata/sniff", {"text": text})["proposed_mapping"]
            box.call("POST", "/v1/testdata/import", {"text": text, "name": name, "mapping": m, "motor": {"throat_diameter_m": 0.0118, "propellant_mass_kg": 0.7287}})
        for r in box.call("GET", "/v1/irec")["records"]:
            _, kt, kp, kf = fires[r["name"]]
            f = Path(box.call("POST", "/v1/irec/csv", {"record_id": r["id"]})["path"])
            text = f.read_bytes().decode("utf-8")
            got = list(csv.reader(io.StringIO(text)))[1:]
            want = [((a / kt) * kt, (b / kp) * kp, (c / kf) * kf) for a, b, c in zip(t, pc, th)]
            out.append({"id": r["name"], "header": text.split("\r\n")[0], "samples": len(got), "samples_in": n, **{k: rel([float(x[i]) for x in got], [x[i] for x in want]) if len(got) == n else None
                                                                                                                for i, k in enumerate(("time_rel", "pressure_rel", "thrust_rel"))}})
    return {"rows": out}


@part
def p_packs() -> dict:
    """Four packs, each on a full project, on one that has only its flight, and on an empty one."""
    from test_t17_reports import _pages
    from rocketstudio import reports
    rows, out = [], {}
    norm = lambda x: " ".join(str(x).replace("\u202f", " ").replace("\xa0", " ").split())  # noqa: E731

    def look(box, pid: str, name: str) -> dict:
        s = box.call("GET", f"/v1/packs?pack={pid}")
        r = reports.build(s["kind"], box.sc, {})
        pages, doc = [norm(p) for p in _pages(r["pdf"])], r["doc"]
        parts = {p["id"] for p in doc.get("parts") or []}
        nums, plain = doc["numbers"], lambda ts: norm("".join(t if isinstance(t, str) else nums[t["n"]]["text"] for t in ts))  # noqa: E731
        missing = json.dumps([x for x in doc["sections"] if x["id"] == "missing"])
        toc = [x for sec in doc["sections"] for b in sec["blocks"] if b["type"] == "contents" for x in b["rows"]]
        wrong = [plain(x["text"]) for x in toc if plain(x["text"]) not in pages[int(nums[x["num"]["n"]]["text"]) - 1]]
        rows.append({"pack": pid, "example": name, "documents": len(s["documents"]), "in_the_pack": len(parts), "missing": [d["id"] for d in s["documents"] if d["status"] == "missing"],
                     "unaccounted": [d["id"] for d in s["documents"] if d["id"] not in parts and d["title"] not in missing],
                     "missing_without_link": [d["id"] for d in s["documents"] if d["status"] == "missing" and not (d.get("page") and d.get("why"))],
                     "contents_lines": len(toc), "contents_wrong": len(wrong), "first": wrong[:1], "pages": len(pages), "page_numbers_right": all(re.search(rf"Page {i} */ *{len(pages)}\b", p) for i, p in enumerate(pages, 1))})
        return r
    with app() as box:
        H.everything(box)
        for pid in ("l1", "l2", "l3", "competition"):
            look(box, pid, "knsb-dual-deploy, everything solved")
        box.call("POST", "/v1/packs/set", {"texts": {"airframe": "Blue tube, bonded with epoxy.\nCouplers reach 77 mm into each side."}, "pack": "l3"})
        text = box.sc.session.document()
        r = look(box, "l3", "knsb-dual-deploy with a text of its own")
        out["template_text_in_pdf"] = "Couplers reach 77 mm into each side." in " ".join(norm(p) for p in _pages(r["pdf"]))
        box.sc.session.open_text(text, "x.rocketstudio")
        out["template_edit_kept"] = next(x for x in box.call("GET", "/v1/packs?pack=l3")["texts"] if x["id"] == "airframe")["edited"] is True
        for pid, ex in (("l1", "l1-generic-h"), ("l2", "l2-generic-j"), ("l3", "l3-generic-m"), ("competition", "rocketpy-valetudo")):
            H.open_example(box, ex)
            H.solve_every(box)
            look(box, pid, ex)
        box.call("POST", "/v1/project/new", {"name": "Empty"})
        for pid in ("l3", "competition"):
            look(box, pid, "an empty project")
    return {"rows": rows, **out}


@part
def p_fmea() -> dict:
    """The failure table of every example against the app's own findings, read here from the pages' answers and not from the table's code."""
    from test_t17_reports import _pages
    from rocketstudio import reports
    rows, out = [], {}
    with app() as box:
        def table() -> dict:
            return box.call("GET", "/v1/fmea")

        from rocketstudio.help.words import plain

        def not_there(t: dict) -> list[str]:
            fs = box.call("GET", "/v1/flight/state")
            want = [c["title"] for c in fs.get("cards") or [] if c["verdict"] in ("fail", "warn", "caution")]
            for m in box.call("GET", "/v1/project/status")["modules"]:
                want += [w if isinstance(w, str) else str(w.get("message") or w.get("text")) for w in (box.sc.session.result_values(m) or {}).get("warnings") or []]
            seeds = " ".join(x["text"] for r in t["rows"] for x in r["seeds"])
            flat = " ".join(seeds.split())
            return [w[:120] for w in want if " ".join(plain(w).split())[:60] not in flat]          # the table says them in the app's words (T32: help/words.py)
        for ex in EXAMPLES:
            H.open_example(box, ex)
            H.solve_every(box)
            t = table()
            rows.append({"example": ex, "modes": len(t["rows"]), "from_the_app": sum(bool(r["seeds"]) for r in t["rows"]), "not_seeded": not_there(t), "rpn_wrong": sum(r["priority"] != r["s"] * r["o"] * r["d"] for r in t["rows"])})
        box.sc.session.project.results["flight"].values["warnings"].append("The planted warning of this test")
        out["planted_warning_seeds_a_row"] = any("The planted warning of this test" in x["text"] for r in table()["rows"] for x in r["seeds"])
        rid = table()["rows"][0]["id"]
        box.call("POST", "/v1/fmea/set", {"rows": {rid: {"s": 9, "o": 2, "d": 7, "control": "Look twice"}}})
        box.call("POST", "/v1/fmea/set", {"add": {"mode": "The camera falls off", "subsystem": "structure"}})
        text = box.sc.session.document()
        box.sc.session.open_text(text, "x.rocketstudio")
        now = {r["id"]: r for r in table()["rows"]}
        out["edits_kept"] = now[rid]["priority"] == 126 and now[rid]["control"] == "Look twice" and any(r["mode"] == "The camera falls off" for r in now.values())
        pdf = " ".join(_pages(reports.build("fmea", box.sc, {})["pdf"]))
        out["note_printed"] = "not a safety analysis" in pdf.lower() and "The camera falls off" in pdf
    return {"rows": rows, **out}


# ================================================================================ workspace: A1, R1, R2, S1, S2

@contextlib.contextmanager
def real_app(user_dir: Path):
    """The sidecar as the app starts it, in a process of its own on this data folder; .call, .proc (killed at the end if it still runs)."""
    from t6_helpers import TOKEN, req
    env = {**os.environ, "ROCKETSTUDIO_TOKEN": TOKEN, "ROCKETSTUDIO_USER_DATA": str(user_dir)}
    proc = subprocess.Popen([sys.executable, "-m", "rocketstudio.api"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=ROOT / "engine", env=env)
    try:
        line = ""
        while not line.startswith("ROCKETSTUDIO_READY"):
            line = proc.stdout.readline()
            if not line and proc.poll() is not None:
                raise RuntimeError("the sidecar did not start")
        port = json.loads(line.split(" ", 1)[1])["port"]

        def call(method, path, body=None):
            st, b = req(port, method, path, body)
            if st not in (200, 202):
                raise RuntimeError(f"{method} {path}: {st} {b}")
            return b
        yield SimpleNamespace(call=call, proc=proc)
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()


@part
def p_autosave() -> dict:
    """An edit every second for a minute, the last one just before the kill; then what the next starts of the app offer."""
    from rocketstudio.api.session import ProjectSession
    from rocketstudio.core import autosave as A
    out: dict = {"interval_s": A.INTERVAL_S}
    with tempfile.TemporaryDirectory(prefix="t25_auto_", ignore_cleanup_errors=True) as tmp:
        user_dir, mine = Path(tmp) / "user", Path(tmp) / "mine.rocketstudio"
        copies = lambda: sorted((user_dir / "autosave").glob("*.copy"))  # noqa: E731
        rail = lambda i: round(1.0 + 0.01 * i, 4)  # noqa: E731
        edits: list[float] = []
        with real_app(user_dir) as a:
            a.call("POST", "/v1/examples/open", {"id": "l1-generic-h"})
            a.call("POST", "/v1/project/save", {"path": str(mine)})
            saved = mine.read_bytes()
            t0 = time.monotonic()
            while time.monotonic() - t0 < 60.0:
                a.call("POST", "/v1/project/inputs", {"module": "environment", "set": {"rail.length_m": rail(len(edits))}})
                edits.append(time.monotonic())
                time.sleep(1.0)
            a.proc.kill()
            a.proc.wait()
            end, out["killed_hard"] = time.monotonic(), a.proc.returncode != 0
        out["edits"] = len(edits)
        copy = copies()
        with real_app(user_dir) as a:
            offers = a.call("GET", "/v1/autosave")["offers"]
            out["offered"] = len(offers) == 1 and offers[0]["path"] == str(mine) and len(copy) == 1
            whole = copy[0].read_bytes()
            bad = []
            for damage in (whole[:-7], whole[:60], b"", whole.replace(b"length_m", b"length_x", 1)):
                copy[0].write_bytes(damage)
                bad += a.call("GET", "/v1/autosave")["offers"]
            copy[0].write_bytes(whole)
            out["damaged_copy_skipped"] = bad == []
            a.call("POST", "/v1/autosave/open", {"id": offers[0]["id"]})
            text = a.call("GET", "/v1/project/document")["text"]
            out["recovered_equals_autosave"] = text == A.unpack(whole)[1]
            out["file_untouched"] = mine.read_bytes() == saved
            got = json.loads(text)["modules"]["environment"]["inputs"]["rail"]["length_m"]
            kept = max(i for i in range(len(edits)) if rail(i) == got)
            out["last_edit_kept"] = kept + 1
            out["oldest_lost_edit_s"] = round(end - edits[kept + 1], 2) if kept + 1 < len(edits) else 0.0
            with real_app(user_dir) as other:                                  # a second window while the first still runs
                out["other_window_not_offered"] = other.call("GET", "/v1/autosave")["offers"] == [] and len(copies()) >= 1
        with real_app(user_dir) as a:                                          # that one was killed too
            offers = a.call("GET", "/v1/autosave")["offers"]
            for o in offers:
                a.call("POST", "/v1/autosave/discard", {"id": o["id"]})
            out["discard_removes"] = len(offers) >= 1 and a.call("GET", "/v1/autosave")["offers"] == [] and copies() == []
            a.call("POST", "/v1/project/open", {"path": str(mine)})
            a.call("POST", "/v1/project/inputs", {"module": "environment", "set": {"rail.length_m": 2.9}})
            wrote = a.call("POST", "/v1/autosave/write", {})["written"] and len(copies()) == 1
            a.call("POST", "/v1/project/save", {})
            time.sleep(2.5)
        with real_app(user_dir) as a:
            out["none_after_save"] = wrote and a.call("GET", "/v1/autosave")["offers"] == [] and copies() == []
    with app() as box:
        H.open_example(box, "l1-generic-h")
        box.call("POST", "/v1/project/inputs", {"module": "environment", "set": {"rail.length_m": 2.9}})
        wrote = box.call("POST", "/v1/autosave/write", {})["written"]
        box.sc.shutdown()                                                       # what the end of the program does
        out["none_after_clean_exit"] = wrote and A.Autosave(ProjectSession(), box.tmp / "user").offers() == [] and not list((box.tmp / "user" / "autosave").glob("*.copy"))
    return out


HOSTILE = '<img src=x onerror=alert(1)>"\'&</title><script>alert(2)</script>'
TAGS = {"html", "head", "meta", "title", "style", "body", "main", "h1", "h2", "h3", "p", "div", "table", "thead", "tbody", "tr", "th", "td", "span", "section", "nav", "ol", "li", "a", "dl", "dt", "dd",
        "figure", "figcaption", "svg", "rect", "line", "polyline", "polygon", "path", "text", "circle", "g", "footer", "br", "img"}


@part
def p_html() -> dict:
    """Every report kind written as HTML by the app: what the folder gets, every address and script in the markup, and the PDF's numbers in its text."""
    from rocketstudio import reports
    kinds = {"solid_motor": {}, "flight": {}, "design_review": {}, "flight_card": {}, "design_diff": {}, "full_review": {}, "l3_package": {}, "competition_pack": {}, "fmea": {}}
    rows = []
    norm = lambda x: " ".join(str(x).replace("\u202f", " ").replace("\xa0", " ").split())  # noqa: E731
    with app() as box:
        H.everything(box)
        old = box.sc.session.document()
        env = box.sc.session.inputs_of("environment")
        box.sc.session.set_inputs("environment", inputs={**env, "rail": {**env["rail"], "length_m": 3.5}})
        H.solve_every(box)
        kinds["design_diff"] = {"diff": {"a": {"text": old, "name": "Before"}, "b": {"current": True}}}
        for kind, extra in kinds.items():
            before = {f.name for f in box.sc.export_dir.rglob("*")} if box.sc.export_dir.is_dir() else set()
            r = box.call("POST", "/v1/reports/export", {"kind": kind, "format": "html", **extra})
            new = [f for f in box.sc.export_dir.rglob("*") if f.name not in before]
            page = Path(r["path"]).read_text(encoding="utf-8")
            markup = " ".join(re.findall(r"<[^>]*>", page)) + " ".join(re.findall(r"<style>.*?</style>", page, flags=re.S))
            used = re.findall(r"""(?:src|href|action|data|poster|srcset|xlink:href)\s*=\s*["']([^"']*)""", markup) + re.findall(r"url\(([^)]*)\)|@import\s+(\S+)", markup)
            used = [u if isinstance(u, str) else "".join(u) for u in used]
            pdf = reports.build(kind, box.sc, extra)
            seen = words(page)
            want = [m["text"] for m in pdf["manifest"] if not m["key"].startswith(("footer.", "mark.p", "meta.date")) and not (m["key"].startswith("toc.") and m["key"].endswith(".page"))]
            rows.append({"kind": kind, "files": len(new), "addresses": [u[:80] for u in used if not u.startswith(("#", "data:image/"))], "scripts": len(re.findall(r"<script|\son\w+\s*=|javascript:", markup, re.I)),
                         "policy": bool(re.search(r"Content-Security-Policy[^>]*default-src 'none'", markup)), "numbers": len(want), "numbers_missing": sum(norm(t) not in seen for t in want), "mb": round(len(page.encode()) / 1e6, 3)})
        box.call("POST", "/v1/project/new", {"name": HOSTILE})
        box.call("POST", "/v1/design/new", {"kind": "starter"})
        d = box.sc.session.inputs_of("design")
        d["rocket"]["name"] = HOSTILE
        box.sc.session.set_inputs("design", inputs=d)
        box.sc.session.set_fly_day("packs", {"texts": {"overview": HOSTILE}})
        ok = True
        for kind in ("full_review", "l3_package", "design_review"):
            page = reports.build(kind, box.sc, {"html": True, "cover": {"title": HOSTILE, "author": HOSTILE, "organisation": HOSTILE}})["html"]
            ok = ok and "alert(1)" in page and set(re.findall(r"<(\w+)", page)) <= TAGS and "<img src=x" not in page and "<script" not in page
    return {"rows": rows, "hostile_text_escaped": ok}


@part
def p_full_review() -> dict:
    """The combined review of every example: a part for each solved module, and each printed number looked up on the page its list names."""
    from test_t17_reports import _pages
    from rocketstudio import reports
    norm = lambda x: " ".join(str(x).replace("\u202f", " ").replace("\xa0", " ").split())  # noqa: E731
    rows = []
    with app() as box:
        for ex in EXAMPLES:
            H.open_example(box, ex)
            H.solve_every(box)
            box.sc.session.set_fly_day("reports", {"cover": {"author": "A. Tester", "organisation": "Test club"}})
            r = reports.build("full_review", box.sc, {})
            pages = [norm(p) for p in _pages(r["pdf"])]
            solved = [m for m, x in box.call("GET", "/v1/project/status")["modules"].items() if x["status"] == "solved"]
            have = {s["id"]: s for s in r["doc"]["sections"]}
            wrong = [m for m in r["manifest"] if not (1 <= m["page"] <= len(pages) and norm(m["text"]) in pages[m["page"] - 1])]
            text = " ".join(pages)
            rows.append({"example": ex, "solved_modules": len(solved), "modules_without_section": [m for m in solved if m not in have], "numbers": len(r["manifest"]), "numbers_not_on_page": len(wrong), "first": wrong[:1],
                         "title_block": all(w in pages[0] for w in ("A. Tester", "Test club", norm(box.call("GET", "/v1/project/status")["name"]))), "page_numbers": all(re.search(rf"Page {i} */ *{len(pages)}\b", p) for i, p in enumerate(pages, 1)),
                         "input_sources": "inputs" in have and "default of the app" in text and "entered in this project" in text, "assumptions": "assumptions" in have and len(have["assumptions"]["blocks"]) >= 1, "pages": len(pages)})
    return {"rows": rows}


@part
def p_settings() -> dict:
    """Every setting given another value, written to a file, reset, read back; the doors that no file opens; six files that are refused."""
    from test_t25_settings import other_values
    from rocketstudio.core import settings_file as S
    values = lambda box: {x["key"]: x["value"] for x in box.call("GET", "/v1/settings")["settings"]}  # noqa: E731
    same = lambda a, b: json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True) or rel(a, b) == 0.0  # noqa: E731

    def doors(box) -> dict:
        p = box.call("GET", "/v1/plugins")
        return {"online_data": box.call("GET", "/v1/online/status")["enabled"], "plugins_on": p["on"], "plugin_trust": any(f["state"] == "trusted" for f in p["files"]), "mcp_on": box.call("GET", "/v1/agent")["on"]}
    want = other_values()
    out: dict = {"refused": {}}
    with app() as box:
        first = values(box)
        out["settings"], out["not_changed_before"] = len(first), [k for k in first if k not in want or same(want[k], S.BY_KEY[k].default)]
        H.user_with(box.tmp / "user", {"cold_motor.py": "example"})
        box.call("POST", "/v1/settings/set", {"values": want})
        box.call("PUT", "/v1/online/settings", {"enabled": True})
        box.call("POST", "/v1/plugins/enable", {"on": True})
        box.call("POST", "/v1/agent/switch", {"on": True})
        open_doors = doors(box)
        text = box.call("POST", "/v1/settings/export", {})["text"]
        for sec in box.call("GET", "/v1/settings")["sections"]:
            box.call("POST", "/v1/settings/reset", {"section": sec})
        reset = [k for k, v in values(box).items() if not same(v, S.BY_KEY[k].default)]
        box.call("POST", "/v1/settings/import", {"text": text})
        now = values(box)
        out["different"] = [k for k in first if not same(now[k], want[k])] + [f"not reset: {k}" for k in reset]
    with app() as box:                                                 # another computer reads the file of one whose doors were all open
        H.user_with(box.tmp / "user", {"cold_motor.py": "example"}, enabled=False, trust=False)
        box.call("POST", "/v1/settings/import", {"text": text})
        shut = doors(box)
        d = json.loads(text)
        for extra in ({"online_data": True}, {"plugins_on": True}, {"plugins.enabled": True}, {"plugin_trust": {"cold_motor.py": "x"}}, {"mcp_on": True}):
            box.req("POST", "/v1/settings/import", {"text": json.dumps({**d, "settings": {**d["settings"], **extra}})})
        by_hand = doors(box)
        out["never_imported"] = {k: open_doors[k] is True and shut[k] is False and by_hand[k] is False for k in open_doors}
        before = values(box)
        bad = {"not_json": "{ not json", "other_format": json.dumps({**d, "format": "something else"}), "newer_version": json.dumps({**d, "version": 99}), "unknown_key": json.dumps({**d, "settings": {**d["settings"], "theme": "light", "nothing": 1}}),
               "bad_value": json.dumps({**d, "settings": {**d["settings"], "theme": "light", "zoom": 77}}), "too_large": json.dumps({**d, "x": "y" * (S.MAX_BYTES + 1)})}
        for k, t in bad.items():
            st, b = box.req("POST", "/v1/settings/import", {"text": t})
            out["refused"][k] = {"refused": st in (400, 413, 422) and bool((b or {}).get("message")), "code": (b or {}).get("code"), "changed": values(box) != before}
    return out


@part
def p_defaults() -> dict:
    """Each default set while a project is open: that project stays as it was, a new one starts with it."""
    air = {"model": "custom", "rows": [{"altitude_asl_m": 0, "pressure_Pa": 101000, "temperature_K": 290}, {"altitude_asl_m": 9000, "pressure_Pa": 31000, "temperature_K": 230}]}
    get = lambda box, m: box.sc.session.inputs_of(m) or {}  # noqa: E731
    tried = {
        "thermo_model": ({"solver_defaults.thermo_model": "frozen_throat"}, lambda b: b.call("GET", "/v1/propellants/library")["model_default"] == "frozen_throat"),
        "flight_tolerance": ({"solver_defaults.flight_rtol": 1e-8}, lambda b: get(b, "flight")["integrator"]["rtol"] == 1e-8),
        "flight_time_step": ({"solver_defaults.flight_max_step_s": 0.02}, lambda b: get(b, "flight")["integrator"]["max_step_s"] == 0.02),
        "mc_runs": ({"solver_defaults.mc_runs": 1200}, lambda b: get(b, "mc")["runs"] == 1200), "mc_seed": ({"solver_defaults.mc_seed": 7}, lambda b: get(b, "mc")["seed"] == 7),
        "launch_site": ({"launch_site.elevation_m": 1400.0, "launch_site.rail_length_m": 5.2}, lambda b: get(b, "environment")["site"]["elevation_m"] == 1400.0 and get(b, "environment")["rail"]["length_m"] == 5.2),
        "atmosphere": ({"atmosphere_default": air}, lambda b: get(b, "environment")["atmosphere"]["model"] == "custom" and len(get(b, "environment")["atmosphere"]["rows"]) == 2),
        "report": ({"report_defaults.author": "A. Tester", "report_defaults.page_size": "Letter"}, lambda b: b.sc.session.fly_day()["reports"]["cover"]["author"] == "A. Tester" and b.sc.session.fly_day()["reports"]["page_size"] == "Letter")}
    rows = []
    with app() as box:
        H.open_example(box, "l1-generic-h")
        H.solve_every(box)
        flown = box.sc.session.result_values("flight")["summary"]
        for name, (values, there) in tried.items():
            H.open_example(box, "l1-generic-h")
            old = box.sc.session.document()
            box.call("POST", "/v1/settings/set", {"values": values})
            kept = box.sc.session.document() == old
            box.call("POST", "/v1/project/new", {"name": "New"})
            has = bool(there(box))
            box.sc.session.open_text(old, "old.rocketstudio")
            kept = kept and box.sc.session.document() == old
            if name in ("flight_tolerance", "launch_site"):                         # and it still flies the same flight
                H.solve_every(box)
                kept = kept and box.sc.session.result_values("flight")["summary"] == flown
            box.call("POST", "/v1/settings/set", {"values": {k: None for k in values}})
            rows.append({"setting": name, "in_new_project": has, "old_project_unchanged": kept})
        box.call("POST", "/v1/project/new", {"name": "New"})
        clean = box.sc.session.document()
    return {"rows": rows, "untouched_user_gets_nothing": json.loads(clean).get("modules") in ({}, None)}


# ================================================================================ B1, N1, X1, Z1, A2

@part
def p_batch() -> dict:
    """Fourteen cases of a study, one of them made to fail, against fourteen single solves of the same inputs; every number of the flight's summary."""
    import csv
    import io

    from rocketstudio import batch
    from rocketstudio.core import pipeline
    from rocketstudio.io import project_file
    from rocketstudio.units import to_si
    project = project_file.load(ROOT / "examples" / "l1-generic-h.rocketstudio")
    before = project_file.dumps(project)
    p0 = project.model_copy(deep=True)
    pipeline.solve(p0, "flight", store=None, use_cache=False)
    outs = [f"flight.summary.{k}" for k, v in p0.results["flight"].values["summary"].items() if isinstance(v, float)]
    head = ["environment.rail.length_m [ft]", "design.Fins.span_m [mm]", "environment.wind.levels[0].speed_m_s", "environment.rail.inclination_deg"]
    cases = [(5 + 0.5 * i, 48 + 2 * i, 0.5 * i, 90 - 0.5 * i) for i in range(14)]
    cases[4] = (-1, 50, 0, 90)                                                # a rail of less than nothing
    text = ",".join(["case", *head]) + "\n" + "\n".join(f"case {i + 1}," + ",".join(map(str, c)) for i, c in enumerate(cases)) + "\n"
    t = batch.run(project, batch.read(text), outs)
    rows = []
    for i, (row, c) in enumerate(zip(t.rows, cases)):
        if i == 4:
            continue
        p = project.model_copy(deep=True)
        for path, v in zip(("environment.rail.length_m", "design.Fins.span_m", "environment.wind.levels[0].speed_m_s", "environment.rail.inclination_deg"), (to_si(c[0], "ft", "length"), to_si(c[1], "mm", "length"), float(c[2]), float(c[3]))):
            batch.set_value(p, path, v)
        pipeline.solve(p, "flight", store=None, use_cache=False)
        s = p.results["flight"].values["summary"]
        diff = [o for o in outs if row["outputs"].get(o) != s[o.split(".")[-1]]]
        rows.append({"row": i + 1, "equal": row["status"] == "ok" and not diff, "numbers": len(outs), "first": diff[0] if diff else row["error"] or None})
    out = list(csv.reader(io.StringIO(t.csv())))
    refused, code = error_code(lambda: batch.run(project, [{"environment.rail.no_such_m": "1"}], outs))
    two = batch.run(project, batch.read(text), outs, workers=2)
    return {"rows": rows, "failing_row_reported": t.rows[4]["status"] == "failed" and "rail.length_m" in t.rows[4]["error"] and out[5][-2] == "failed", "rows_after_it_run": all(r["status"] == "ok" for r in t.rows[5:]),
            "units_in_header": out[0][1:5] == head and out[0][5].endswith("]") and all(o.split(" [")[0] in outs for o in out[0][5:-2]), "unknown_column_refused": refused and code == "UNKNOWN_COLUMN",
            "same_order": [r["case"] for r in t.rows] == [f"case {i + 1}" for i in range(14)], "project_unchanged": project_file.dumps(project) == before, "two_at_a_time_equal": two.csv() == t.csv()}


@part
def p_notebook() -> dict:
    from rocketstudio import batch
    from rocketstudio import notebook as rs
    books = []
    for f in sorted((ROOT / "docs" / "notebooks").glob("*.ipynb")):
        r = H.run_notebook(f)
        books.append({"name": f.name, "ran": r["error"] == "", "cells": r["cells"], "error": r["error"]})
    n = bad = 0
    for name in ("l1-generic-h", "knsb-dual-deploy"):
        p = rs.example(name)
        p.solve()
        for m in ("flight", "recovery", "aero", "design", "solid"):
            with contextlib.suppress(batch.BatchError):
                values, table = p._values(m), p.table(m)
                for at in table.index:
                    v, known = batch._get(values, at.split("."))
                    n, bad = n + 1, bad + (not known or not (table.at[at, "value"] is v or table.at[at, "value"] == v))
        for m, which in (("flight", "time"), ("aero", None), ("environment", None)):
            s = p.series(m, *([which] if which and which in rs.SERIES[m] else []))
            src = batch._get(p._values(m), batch.split(next(iter(rs.SERIES[m].values()))))[0]
            for k in s.columns:
                if isinstance(src.get(k), list):
                    n, bad = n + len(s), bad + sum(1 for a, b in zip(list(s[k]), src[k]) if not (a == b or (a != a and b in (None, float("nan")) or (a != a and b != b))))
    return {"notebooks": books, "table_values": n, "table_values_different": bad}


FIND = [  # what is typed, the kind and the title (or the number) that has to be among the first six
    ("save", "action", "Save the project"), ("undo", "action", "Undo"), ("solve everything", "action", "Solve everything that needs it"), ("open", "action", "Open a project"), ("export settings", "action", None), ("shortcuts", "action", None),
    ("dark", "setting", "Theme"), ("accent", "setting", "Accent colour"), ("color", "setting", "Accent colour"), ("rail length", "setting", None), ("tolerance", "setting", "Flight tolerance and time step"), ("seed", "setting", "Monte Carlo runs and seed"),
    ("decimal", "setting", "Decimal places"), ("logo", "setting", "Name, organisation and logo on reports"), ("gpu", "setting", "Graphics card"), ("monte carlo", "page", "Monte Carlo"), ("nozzle", "page", "Nozzle"), ("fmea", "page", "FMEA"), ("irec", "page", "IREC checks"),
    ("packs", "page", "Document packs"), ("home", "page", "Home"), ("motor library", "page", "Motor Library"), ("nose", "component", None), ("fins", "component", None), ("parachute", "component", None), ("isp", "term", None), ("cg", "term", None),
    ("margin", "term", None), ("mach", "term", None), ("flt-16", "feature", "FLT-16"), ("cert-09", "feature", "CERT-09"), ("sh-08", "feature", "SH-08"), ("kml", "feature", None), ("air brakes", "feature", None), ("notebook", "feature", "API-02")]


@part
def p_search() -> dict:
    from rocketstudio.help import search
    with app() as box:
        H.open_example(box, "l2-generic-j")
        entries = search.index(box.sc.session)
        counts = {k: sum(e["kind"] == k for e in entries) for k in search.KINDS}
        lost, worst = [], 0.0
        for q, kind, what in FIND:
            t = time.perf_counter()
            found = box.call("GET", f"/v1/search?q={q.replace(' ', '%20')}&limit=6")["found"]
            worst = max(worst, 1e3 * (time.perf_counter() - t))
            if not any(e["kind"] == kind and (what is None or what in (e["title"], e["id"])) for e in found):
                lost.append(f"{q}: {[e['title'] for e in found]}")
        want = json.loads((ROOT / "tools" / "t25" / "feature_ids.json").read_text(encoding="utf-8"))
        have = {e["id"] for e in entries if e["kind"] == "feature"}
        by_number = [i for i in want if not any(e["id"] == i for e in search.find(i, None, limit=3))]
    return {"counts": counts, "tried": len(FIND), "not_found": lost, "features_not_listed": [i for i in want if i not in have] + by_number, "features": len(want), "slowest_ms": round(worst, 1)}


@part
def p_unchanged() -> dict:
    import engine_before
    commit, old = engine_before.of_commit()
    now = engine_before.run(ROOT / "engine")
    return {"before_commit": commit, "rows": [{"case": c, "what": k, "before": old[c][k], "now": now[c][k]} for c in EXAMPLES for k in ("file", "input_hashes", "flight")]}


@part
def p_api() -> dict:
    """Every route once, as the pages ask for it, each answer checked for what it is there for."""
    from rocketstudio.design import model
    ok: dict = {}
    with app() as box:
        call = box.call
        H.open_example(box, "knsb-dual-deploy")
        ok["section_view"] = {s["kind"] for s in call("GET", "/v1/home")["motor"]["picture"]["shapes"]} >= {"grain", "nozzle"}
        H.solve_every(box)
        h = call("GET", "/v1/home")
        ok["home"] = all(k["value"] is not None for k in h["kpis"] if k["id"] in ("impulse", "isp", "apogee", "margin", "landing")) and len(h["kpis"]) == 5
        ok["thumbnail"] = bool(call("GET", "/v1/home/picture?example=l2-generic-j")["picture"]["shapes"])
        r = call("POST", "/v1/settings/set", {"values": {"accent": "teal", "decimals": 3, "font_size": "large"}})
        p = call("GET", "/v1/prefs")
        ok["prefs_new_keys"] = sorted(r["changed"]) == ["accent", "decimals", "font_size"] and p["accent"] == "teal" and p["decimals"] == 3 and p["font_size"] == "large"
        f = call("POST", "/v1/settings/export", {"save": True})
        ok["settings_export"] = json.loads(Path(f["path"]).read_text(encoding="utf-8"))["settings"]["accent"] == "teal"
        ok["settings_reset_section"] = set(call("POST", "/v1/settings/reset", {"section": "Appearance"})["changed"]) == {"accent", "font_size"} and call("GET", "/v1/prefs")["decimals"] == 3
        ok["settings_import"] = set(call("POST", "/v1/settings/import", {"text": Path(f["path"]).read_text(encoding="utf-8")})["changed"]) == {"accent", "font_size"}
        ok["search_index"] = {x["kind"] for x in call("GET", "/v1/search?q=fin&limit=40")["found"]} >= {"component", "feature"}
        s = call("GET", "/v1/autosave")
        ok["autosave_status"] = s["on"] is True and s["offers"] == []
        from rocketstudio.core.autosave import Autosave
        from rocketstudio.desk import Desk

        def lost(name: str) -> str:
            d = Desk(user_dir=box.tmp / "user")
            d.session.new(name)
            d.session.set_inputs("environment", {"rail.length_m": 2.2})
            a = Autosave(d.session, box.tmp / "user")
            a.write()
            a._lockfile.close()                                               # as a killed program leaves it
            return a.id
        one, two = lost("First"), lost("Second")
        ok["recovery_offer"] = {o["id"] for o in call("GET", "/v1/autosave")["offers"]} == {one, two}
        ok["recovery_discard"] = {o["id"] for o in call("POST", "/v1/autosave/discard", {"id": one})["offers"]} == {two}
        st = call("POST", "/v1/autosave/open", {"id": two})
        ok["recovery_open"] = st["name"] == "Second" and st["dirty"] is True
        H.open_example(box, "knsb-dual-deploy")
        H.solve_every(box)
        p = call("GET", "/v1/plugins")
        ok["plugins_list"] = p["on"] is False and p["files"] == [] and len(p["hooks"]) == 5
        ok["plugins_examples"] = len(call("POST", "/v1/plugins/examples", {})["copied"]) == 5
        t = call("GET", "/v1/plugins/text?name=cold_motor.py")
        state = lambda p: next(f["state"] for f in p["files"] if f["name"] == "cold_motor.py")  # noqa: E731
        ok["plugins_trust"] = state(call("POST", "/v1/plugins/trust", {"name": "cold_motor.py", "sha256": t["sha256"]})) == "trusted" and box.req("POST", "/v1/plugins/trust", {"name": "cold_motor.py", "sha256": "0" * 64})[0] == 422
        ok["plugins_untrust"] = call("POST", "/v1/plugins/untrust", {"name": "cold_motor.py"})["had"] is True and state(call("GET", "/v1/plugins")) == "not_trusted"
        ok["plugins_limit"] = call("POST", "/v1/plugins/limit", {"limit_s": 4})["limit_s"] == 4 and box.req("POST", "/v1/plugins/limit", {"limit_s": 1000})[0] == 422
        ok["mcp_state"] = call("GET", "/v1/agent")["on"] is False
        a, c = agent_on(box)
        c.call("open_project", source="current")
        got: dict = {}
        th = threading.Thread(target=lambda: got.update(r=c.rpc("tools/call", {"name": "set_inputs", "arguments": {"changes": {"environment.rail.length_m": 4.0}}})))
        th.start()
        q, end = None, time.time() + 20
        while q is None and time.time() < end:
            q = call("GET", "/v1/agent")["question"]
        call("POST", "/v1/agent/answer", {"id": q["id"], "allow": True})
        th.join(30)
        ok["mcp_answer"] = got["r"][1]["result"]["isError"] is False
        ok["mcp_start_stop"] = a["on"] is True and call("POST", "/v1/agent/switch", {"on": False})["on"] is False and listening(c.port) == []
        r = call("POST", "/v1/reports/export", {"kind": "flight", "format": "html"})
        ok["report_html"] = Path(r["path"]).suffix == ".html" and Path(r["path"]).stat().st_size > 5000
        ok["report_full_review"] = call("POST", "/v1/reports/preview", {"kind": "full_review"})["pages"] >= 5
        s = call("GET", "/v1/packs?pack=l3")
        ok["packs_list"] = {x["id"] for x in s["packs"]} == {"l1", "l2", "l3", "competition"} and len(s["documents"]) >= 8
        miss = [d for d in s["documents"] if d["status"] == "missing"]
        ok["packs_missing_linked"] = bool(miss) and all(d["page"] and d["why"] for d in miss)
        r = call("POST", "/v1/reports/export", {"kind": s["kind"]})
        ok["packs_build"] = Path(r["path"]).read_bytes()[:5] == b"%PDF-"
        undo = lambda: call("GET", "/v1/project/status")["undo"]  # noqa: E731
        rows = call("GET", "/v1/fmea")["rows"]
        n = undo()
        changed = next(x for x in call("POST", "/v1/fmea/set", {"rows": {rows[0]["id"]: {"s": 10 if rows[0]["s"] != 10 else 9}}})["rows"] if x["id"] == rows[0]["id"])
        step = undo() == n + 1
        call("POST", "/v1/project/undo", {})
        ok["fmea_edit_undo"] = step and changed["s"] != rows[0]["s"] and call("GET", "/v1/fmea")["rows"][0]["s"] == rows[0]["s"]
        r = call("GET", "/v1/irec")
        ok["irec_checks"] = len(r["rows"]) == 12 and r["count"]["pass"] >= 6
        x = next(y for y in call("POST", "/v1/irec/limit", {"rule": "rail_departure", "field": "min_m_s", "value": 12.5})["rows"] if y["id"] == "rail_departure")["limits"][0]
        ok["irec_limits_editable"] = x["value"] == 12.5 and x["edited"] is True and box.req("POST", "/v1/irec/limit", {"rule": "rail_departure", "field": "min_m_s", "value": -3})[0] == 422
        H.static_fire(box)
        c2 = call("POST", "/v1/irec/csv", {})
        ok["static_fire_csv"] = Path(c2["path"]).read_text(encoding="utf-8").splitlines()[0] == "Time (sec),Pressure (pascals),Thrust (newtons)"
        rocket = call("GET", "/v1/design/state")["design"]["rocket"]
        ids = [c["id"] for c, _ in model.walk(rocket) if c["type"] in ("body_tube", "nose_cone")][:3]
        n, text = undo(), call("GET", "/v1/project/document")["text"]
        call("POST", "/v1/design/edit", {"command": {"op": "set", "ids": ids, "path": "name", "value": "Same"}, "live": False, "scene": "none"})
        same = sum(c["name"] == "Same" for c, _ in model.walk(call("GET", "/v1/design/state")["design"]["rocket"]))
        one_step = undo() == n + 1
        call("POST", "/v1/project/undo", {})
        ok["multi_edit_one_undo"] = len(ids) == same >= 2 and one_step and call("GET", "/v1/project/document")["text"] == text
        f = call("GET", "/v1/folders")
        ok["folders"] = f["folder"] == str(box.tmp / "user") and {x["id"] for x in f["libraries"]} >= {"motors", "propellants", "sites", "plugins"}
        g = call("GET", "/v1/gpus")
        ok["gpu_list"] = isinstance(g["gpus"], list) and g["preference"] in ("auto", "high-performance", "low-power")
    return ok
