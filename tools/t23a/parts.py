"""The engine measurements of T23a (tools/run_T23a.py engine; verify_T23a reads what they return from results/T23a/engine.json).

Each part starts a sidecar of its own on an empty data folder with the made-up motor library (motors.py). What the app answers is compared with
something worked out here another way: a full 6-DOF run of the project with the motor in it, sums by hand from the motor's own curve and masses,
a sort and a filter written here, the numbers of the project's own Monte Carlo runs."""

from __future__ import annotations

import base64
import contextlib
import copy
import csv
import io
import json
import math
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "engine" / "tests" / "unit", ROOT / "tools" / "t23a"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import altimeter  # noqa: E402
import before_t23a as before  # noqa: E402
import motors  # noqa: E402
import weather  # noqa: E402

G0 = 9.80665
ROCKETS = ("l1-generic-h", "l2-generic-j", "l3-generic-m")
PER_ROCKET = 8
NUMBERS = ("apogee_agl_m", "rail_exit_speed_m_s", "max_speed_m_s", "max_mach")
FIELD = [[-1500.0, -1500.0], [1500.0, -1500.0], [1500.0, 1500.0], [-1500.0, 1500.0]]


# ----------------------------------------------------------------------------- a sidecar, and connections that would leave this computer

@contextlib.contextmanager
def app(example: str | None = None):
    """A sidecar with the made-up motors, its solves in this process: .req (status, answer), .call (the answer or an error), .job, .sc."""
    from t17_helpers import Box
    was = os.environ.get("ROCKETSTUDIO_USER_DATA")
    with tempfile.TemporaryDirectory(prefix="t23a_", ignore_cleanup_errors=True) as tmp:
        motors.install(Path(tmp) / "user")
        box = Box(Path(tmp))

        def call(method, path, body=None):
            st, b = box.req(method, path, body)
            if st not in (200, 202):
                raise RuntimeError(f"{method} {path}: {st} {b}")
            return b

        def done(path, body=None):
            j = box.job(path, body)
            if j.get("state") != "done":
                raise RuntimeError(f"{path}: {j.get('state')} {j.get('error') or j.get('why')}")
            return j["result"]
        box.call, box.done = call, done
        try:
            if example:
                box.sc.session.open_text(text(example), f"{example}.rocketstudio")
            yield box
        finally:
            box.stop()
            if was is None:
                os.environ.pop("ROCKETSTUDIO_USER_DATA", None)
            else:
                os.environ["ROCKETSTUDIO_USER_DATA"] = was


def text(example: str) -> str:
    return (ROOT / "examples" / f"{example}.rocketstudio").read_text(encoding="utf-8")


class Guard:
    """Counts every attempt of this process to look up or reach another computer, and stops it."""

    def __enter__(self):
        import socket
        self.socket, self.tried = socket, 0
        self.real = (socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo)
        here = ("127.0.0.1", "::1", "localhost", None)

        def stop(host):
            if host not in here:
                self.tried += 1
                raise OSError("no connection in this measurement")

        def connect(s, address):
            stop(address[0] if isinstance(address, tuple) else None)
            return self.real[0](s, address)

        def connect_ex(s, address):
            stop(address[0] if isinstance(address, tuple) else None)
            return self.real[1](s, address)

        def getaddrinfo(host, *a, **k):
            stop(host.decode() if isinstance(host, bytes) else host)
            return self.real[2](host, *a, **k)
        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = connect, connect_ex, getaddrinfo
        return self

    def __exit__(self, *_):
        self.socket.socket.connect, self.socket.socket.connect_ex, self.socket.getaddrinfo = self.real

    def catches(self) -> bool:
        """A connection made on purpose (a documentation address, RFC 5737) is noticed; it is not counted."""
        n = self.tried
        with contextlib.suppress(OSError):
            self.socket.create_connection(("192.0.2.1", 80), timeout=0.2)
        seen, self.tried = self.tried > n, n
        return seen


# ----------------------------------------------------------------------------- by hand

def impulse(points: list) -> tuple[float, float]:
    """(N s, burn time) of a thrust curve by the trapezoid rule, from ignition."""
    p = points if points[0][0] == 0.0 else [[0.0, 0.0], *points]
    return math.fsum(0.5 * (b[1] + a[1]) * (b[0] - a[0]) for a, b in zip(p, p[1:])), p[-1][0]


def dry_mass(design: dict) -> float:
    """The rocket without any motor, from the design's own mass sum."""
    from rocketstudio.design import live, model
    return live.compute(model.clone(design), None)["mass"]["launch_kg"]


def rel(a: float, b: float) -> float:
    return a / b - 1.0


def record(key: str) -> dict:
    return next(r for r in motors.records()[0] if r["key"] == key)


def everything(box, **body) -> dict:
    box.done("/v1/flier/finder/run", body)
    return box.call("POST", "/v1/flier/finder", {**body, "limit": 5000})


# ----------------------------------------------------------------------------- MOT-05

def p_finder() -> dict:
    """The list's numbers against a full run of the project (6-DOF, the project's own engine) with the motor put into the rocket by the app's own
    button. Of each list, sorted by apogee, eight motors evenly spaced from the highest to the lowest."""
    rows, skipped = [], []
    for name in ROCKETS:
        with app(name) as box:
            q = everything(box)
            good = [r for r in q["rows"] if not r.get("error")]
            skipped += [{"rocket": name, "motor": r["designation"], "why": r["error"]["message"]} for r in q["rows"] if r.get("error")]
            picked = [good[round(i * (len(good) - 1) / (PER_ROCKET - 1))] for i in range(min(PER_ROCKET, len(good)))]
            base = dry_mass(box.sc.session.inputs_of("design"))
            for r in {x["key"]: x for x in picked}.values():
                box.call("POST", "/v1/flier/finder/use", {"key": r["key"], "mount": q["mount"]})
                box.done("/v1/flight/solve")
                v = box.sc.session.result_values("flight")
                m = record(r["key"])
                J, burn = impulse(m["points"])
                by_hand = J / burn / ((base + m["total_mass_kg"]) * G0)
                rows.append({"motor": r["designation"], "rocket": name, "engine": v["engine"], "listed": {k: r[k] for k in NUMBERS}, "flown": {k: v["summary"][k] for k in NUMBERS},
                             "thrust_weight": r["thrust_weight"], "thrust_weight_rel": rel(r["thrust_weight"], by_hand)})
    return {"rows": rows, "not_flown": skipped}


def _mount(design: dict) -> tuple[float, float]:
    """(inner diameter, length) of the tube that is the motor mount, from the design itself."""
    hit = []

    def walk(c):
        if (c.get("motor_mount") or {}).get("enabled", True) and c.get("motor_mount"):
            hit.append(c)
        for x in c.get("children") or []:
            walk(x)
    walk(design["rocket"])
    c = hit[0]
    return 2.0 * (c["outer_radius_m"] - c["thickness_m"]), c["length_m"] + max((c["motor_mount"].get("overhang_m") or 0.0), 0.0)


def p_listing() -> dict:
    fit, out = [], {}
    recs = motors.records()[0]
    for name in ROCKETS:
        with app(name) as box:
            q = box.call("POST", "/v1/flier/finder", {})
            bore, longest = _mount(box.sc.session.inputs_of("design"))
            now = box.call("GET", "/v1/motors/configs")["inputs"]["motors"]
            for m in now.values():                                               # a motor that is in the mount fits it, however narrow the tube is drawn
                bore, longest = max(bore, m["diameter_m"]), max(longest, m["length_m"])
            want = {r["key"] for r in recs if r["diameter_m"] <= bore + 1e-4 and r["length_m"] <= longest + 1e-4}
            box.done("/v1/flier/finder/run", {})
            got = {r["key"] for r in box.call("POST", "/v1/flier/finder", {"limit": 5000})["rows"]}
            got = {k for k in got if k.startswith("tc:")}                        # the three generic motors of the app are in the library too
            fit.append({"rocket": name, "listed": len(got), "left_out": len(recs) - len(got), "missing": sorted(want - got), "extra": sorted(got - want), "bore_mm": bore * 1000, "fitting": q["fitting"]})
    out["fit"] = fit
    out["cluster"] = _cluster()
    with app("l1-generic-h") as box:
        q = everything(box)
        rows = q["rows"]
        out["orders"] = {k: _ordered(box, k, rows) for k in ("apogee_agl_m", "rail_exit_speed_m_s", "thrust_weight", "max_mach", "max_speed_m_s", "delay_s")}
        out["filters"] = _filters(box, rows)
    return out


def _cluster() -> dict:
    """Three tubes with one motor each: the mass and the thrust-to-weight by hand."""
    with app("l1-generic-h") as box:
        d = copy.deepcopy(box.sc.session.inputs_of("design"))

        def walk(c):
            if c.get("motor_mount"):
                c["cluster"] = "3-ring"
            for x in c.get("children") or []:
                walk(x)
        walk(d["rocket"])
        box.call("POST", "/v1/project/inputs", {"module": "design", "inputs": d})
        q = everything(box, filters={"text": "TX38-150"})
        r = next(x for x in q["rows"] if not x.get("error"))
        m, n = record(r["key"]), r["count"]
        J, burn = impulse(m["points"])
        mass = dry_mass(d) + n * m["total_mass_kg"]
        return {"count": n, "motor": r["designation"], "mass_rel": rel(r["launch_mass_kg"], mass), "thrust_weight_rel": rel(r["thrust_weight"], n * J / burn / (mass * G0))}


def _ordered(box, key: str, rows: list[dict]) -> bool:
    ok = True
    for down in (True, False):
        got = box.call("POST", "/v1/flier/finder", {"sort": key, "descending": down, "limit": 5000})["rows"]
        have = [r[key] for r in got if r.get(key) is not None]
        ok = ok and [r.get(key) for r in got[len(have):]] == [None] * (len(got) - len(have)) and have == sorted(have, reverse=down)
        ok = ok and {r["key"] for r in got} == {r["key"] for r in rows} and len(got) == len(rows) and len(set(have)) > 1
    return bool(ok)


def _filters(box, rows: list[dict]) -> dict:
    """How many motors each filter must leave, from the made-up catalogue and the default limits (PLAN 8.8) written out here."""
    known = {r["key"]: (r, motors.catalogue(i)) for i, r in enumerate(motors.records()[0])}
    own = [r["key"] for r in rows]
    letter = lambda k: (known[k][0]["stats"] if k in known else next(x for x in rows if x["key"] == k))["class"]  # noqa: E731
    cat = lambda k: known[k][1] if k in known else {}  # noqa: E731
    maker = "Lakeside Test Motors"
    nar = "National Association of Rocketry, Inc."
    ceiling = statistics.median(r["apogee_agl_m"] for r in rows if not r.get("error"))
    box.call("POST", "/v1/safety/limits", {"patch": {"altitude_ceiling": {"max_m": ceiling}, "stability": {"max_cal": 5.0}}})

    def passes(r) -> bool:
        return not r.get("error") and 1.0 <= r["margin_cal"] <= 5.0 and r["rail_exit_speed_m_s"] >= 15.0 and r["thrust_weight"] >= 5.0 and r["max_mach"] <= 0.8 and r["apogee_agl_m"] <= ceiling
    want = {"class_min": ({"class_min": "H"}, [k for k in own if letter(k) >= "H"]), "class_max": ({"class_max": "H"}, [k for k in own if letter(k) <= "H"]),
            "certified": ({"certified": True}, [k for k in own if cat(k).get("certOrg", "Uncertified") != "Uncertified"]),
            "cert_org": ({"cert_org": nar}, [k for k in own if cat(k).get("certOrg") == nar]),
            "availability": ({"availability": ["regular", "occasional"]}, [k for k in own if cat(k).get("availability") in ("regular", "occasional")]),
            "same_diameter": ({"same_diameter": True}, [r["key"] for r in rows if r["diameter_m"] == 0.038]),
            "manufacturer": ({"manufacturer": [maker]}, [k for k in own if k in known and known[k][0]["manufacturer"] == maker]),
            "checks_pass": ({"checks_pass": True}, [r["key"] for r in rows if passes(r)])}
    out = {}
    for name, (f, keys) in want.items():
        got = {r["key"] for r in box.call("POST", "/v1/flier/finder", {"filters": f, "limit": 5000})["rows"]}
        out[name] = {"listed": len(got), "expected": len(keys), "removed": len(rows) - len(got), "same_motors": got == set(keys)}
        if got != set(keys):
            out[name]["listed"] = f"{len(got)}, other motors than expected"
    return out


# ----------------------------------------------------------------------------- MOT-06

def p_delay() -> dict:
    from rocketstudio.flight import delay as D
    sold = lambda s, plugged=False: {"seconds": [float(x) for x in s], "plugged": plugged}  # noqa: E731
    cases = {"exact": (10.0 - 2.0, sold([6, 8, 10])), "round_down": (8.3 - 1.5, sold([4, 6, 10])), "nearest_is_later": (6.9, sold([4, 7])), "all_longer": (4.2, sold([6, 10, 14])),
             "lag": (9.1 - 2.1 - 1.5, sold([3, 5, 7])), "adjustable_cti": (10.4, D.sold("16", "Cesaroni Technology Inc.", True)), "adjustable_aerotech": (9.3, D.sold("14A", "AeroTech")),
             "plugged_only": (8.0, D.sold("P"))}
    rows = [{"case": k, **{x: r[x] for x in ("ideal_s", "delay_s", "warning", "text")}} for k, (ideal, s) in cases.items() for r in [D.recommend(ideal, s)]]
    flights = []
    for name in ("l1-generic-h", "l2-generic-j", "l3-generic-m", "knsb-dual-deploy", "lag"):
        with app("l1-generic-h" if name == "lag" else name) as box:
            lag = 0.0
            if name == "lag":                                                    # a chute release that opens 1.5 s after the charge
                d, lag = copy.deepcopy(box.sc.session.inputs_of("design")), 1.5

                def walk(c):
                    if c.get("type") == "parachute":
                        c["deploy"] = {**(c.get("deploy") or {}), "event": "ejection", "delay_s": lag}
                    for x in c.get("children") or []:
                        walk(x)
                walk(d["rocket"])
                box.call("POST", "/v1/project/inputs", {"module": "design", "inputs": d})
            box.done("/v1/flight/solve")
            v, r = box.sc.session.result_values("flight"), box.call("GET", "/v1/flier/delay")
            at = {e["id"]: e["t_s"] for e in v["events"] if e.get("id")} if v["events"] and "id" in v["events"][0] else {e["label"].lower(): e["t_s"] for e in v["events"]}
            up = next(t for k, t in at.items() if k.startswith("apogee"))
            out_ = max(t for k, t in at.items() if "burnout" in k)
            flights.append({"rocket": name, "ideal_s": r["ideal_s"], "lag_s": r["lag_s"], "ideal_error_s": r["ideal_s"] - (up - out_ - lag)})
    with app("l1-generic-h") as box:
        box.done("/v1/flight/solve")
        box.call("POST", "/v1/mc/inputs", {"inputs": {"runs": 60, "seed": 11}})
        box.done("/v1/mc/run")
        r, runs = box.call("GET", "/v1/flier/delay"), box.sc.session.result_values("mc")["runs"]
        burn = box.sc.session.result_values("flight")["summary"]["burnout_t_s"]
        k = runs["sample"].get("burn_time") or [1.0] * len(runs["ok"])
        x = [a - burn * f for a, f, good in zip(runs["out"]["apogee_t_s"], k, runs["ok"]) if good]
        mc = {"runs": r["runs"], "sd_s": r["plus_minus_s"], "sd_rel_error": rel(r["plus_minus_s"], statistics.stdev(x))}
    return {"cases": rows, "flights": flights, "monte_carlo": mc}


# ----------------------------------------------------------------------------- FLT-23

def p_calibration() -> dict:
    """A log flown with a known factor on the drag, written as an altimeter's file, read by the app's importer, and the factor found from it."""
    from rocketstudio.flight import calibrate as K, case as C, logs
    from rocketstudio.io import project_file
    rows = []
    for i, (name, true) in enumerate((("l1-generic-h", 1.12), ("l1-generic-h", 0.80), ("l2-generic-j", 0.85), ("l3-generic-m", 1.05), ("rocketpy-valetudo", 0.90), ("knsb-dual-deploy", 1.25))):
        c = C.of_project(project_file.loads(text(name)))
        log = logs.read(altimeter.eggtimer(altimeter.flight(c, true), seed=i))
        y = log.summary()["max_height_m"]
        r = K.find(c, y)
        again = altimeter.flight(c, r["factor"])["apogee_m"]
        rows.append({"id": f"{name} x {true}", "true_factor": true, "found_factor": r["factor"], "measured_m": y, "engine": r["engine"], "apogee_after_rel": rel(again, y),
                     "through_importer": log.maker == "Eggtimer" and len(log.traces["height_m"]["t"]) > 100})
    try:
        K.find(C.of_project(project_file.loads(text("l1-generic-h"))), 5000.0)
        no = {"refused": False, "message": None}
    except C.CaseError as exc:
        no = {"refused": True, "code": exc.code, "message": exc.message}
    return {"rows": rows, "impossible": no}


def flown_log(box, example: str = "l1-generic-h", factor: float = 1.12) -> str:
    """The id of an altimeter log in the project, imported through the app's routes."""
    from rocketstudio.flight import case as C
    from rocketstudio.io import project_file
    raw = altimeter.eggtimer(altimeter.flight(C.of_project(project_file.loads(text(example))), factor)).encode()
    up = box.call("POST", "/v1/flight/logs/upload", {"name": "flight.csv", "base64": base64.b64encode(raw).decode()})
    box.call("POST", "/v1/flight/logs/import", {"upload_id": up["upload_id"], "names": ["flight.csv"], "title": "Altimeter"})
    return box.call("GET", "/v1/flier/logbook")["logs"][-1]["id"]


def _photo() -> bytes:
    from PIL import Image
    f = io.BytesIO()
    Image.effect_noise((320, 240), 60).convert("RGB").save(f, "JPEG", quality=85)
    return f.getvalue()


def p_logbook() -> dict:
    from rocketstudio.io import project_file
    with app("l1-generic-h") as box:
        steps, S = [], box.sc.session

        def one(path, body) -> dict:
            n = S.status()["undo"]
            r = box.call("POST", f"/v1/flier/logbook/{path}", body)
            steps.append(S.status()["undo"] - n)
            return r
        box.done("/v1/flight/solve")
        log = flown_log(box)
        i = one("add", {"date": "2026-10-03", "notes": "calm"})["id"]
        one("edit", {"id": i, "log_id": log, "site": "Club field"})
        raw = _photo()
        ph = one("photo", {"id": i, "name": "pad.jpg", "base64": base64.b64encode(raw).decode()})["photo"]
        photo_equal = base64.b64decode(box.call("POST", "/v1/flier/logbook/photo/get", {"id": i, "photo": ph})["base64"]) == raw
        # the overlay against FLT-13's own comparison: the same flight kept as a row of the simulation table, and the same log
        box.call("POST", "/v1/flight/simulations/rows", {"rows": [{"id": "same", "name": "As it is", "changes": {}}]})
        box.done("/v1/flight/simulations/run")
        a = box.call("POST", "/v1/flier/logbook/overlay", {"id": i})
        b = box.call("POST", "/v1/flight/compare", {"items": [{"kind": "row", "id": "same"}, {"kind": "log", "id": log}]})
        same = lambda x, y: {k: v for k, v in x.items() if k not in ("id", "name")} == {k: v for k, v in y.items() if k not in ("id", "name")}  # noqa: E731
        overlay_equal = [len(x[k]) for x in (a, b) for k in ("curves", "differences")] == [2, 1, 2, 1] and all(
            same(x, y) for k in ("curves", "differences") for x, y in zip(a[k], b[k])) and len(a["curves"][0]["vars"]["altitude"]["t"]) > 100
        f = box.call("GET", "/v1/flier/logbook")["flights"][0]
        difference = f["difference_m"] - (max_height(box, log) - S.result_values("flight")["summary"]["apogee_agl_m"])
        kept = copy.deepcopy(S.logbook()["flights"][0]["prediction"])
        # another rocket: what was predicted for the flown one stays
        d = copy.deepcopy(S.inputs_of("design"))
        d["rocket"]["children"][0]["children"][0]["length_m"] *= 1.5
        box.call("POST", "/v1/project/inputs", {"module": "design", "inputs": d})
        box.done("/v1/flight/solve")
        now = box.call("GET", "/v1/flier/logbook")
        prediction_kept = S.logbook()["flights"][0]["prediction"] == kept and now["flights"][0]["rocket_changed"] and now["flight"]["apogee_agl_m"] != kept["summary"]["apogee_agl_m"]
        # saved, opened and saved again
        saved = project_file.dumps(S.project)
        book = json.dumps(S.logbook(), sort_keys=True)
        S.open_text(saved, "again.rocketstudio")
        file_equal = project_file.dumps(S.project) == saved and json.dumps(S.logbook(), sort_keys=True) == book and raw == base64.b64decode(S.logbook()["flights"][0]["photos"][0]["base64"])
        box.call("POST", "/v1/flight/logs/remove", {"id": log})
        gone = box.call("GET", "/v1/flier/logbook")["flights"][0]
        st, why = box.req("POST", "/v1/flier/logbook/overlay", {"id": i})
        log_removed_named = gone["measured"]["log_missing"] is True and st == 409 and "no longer" in why["message"]
        one("photo/remove", {"id": i, "photo": ph})
        one("remove", {"id": i})
    return {"prediction_kept": prediction_kept, "overlay_equal": overlay_equal, "photo_equal": photo_equal, "file_equal": file_equal, "one_undo_each": steps == [1] * len(steps) and len(steps) >= 5,
            "log_removed_named": log_removed_named, "difference_error_m": difference, "photo_bytes": len(raw), "steps": len(steps)}


def max_height(box, log: str) -> float:
    """The highest sample of the log's height as it stands in the project."""
    x = next(q for q in box.sc.session.simulations()["logs"] if q["id"] == log)
    return max(x["traces"]["height_m"]["v"])


# ----------------------------------------------------------------------------- FLT-24

def field_day(box, profile: dict | None = None, ceiling: float | None = 2000.0, field: list | None = FIELD, wind: bool = True, **settings) -> dict:
    """The check's answer for the project with this field, this ceiling and this downloaded weather (None: none)."""
    from rocketstudio.weather.cache import Cache
    env = copy.deepcopy(box.sc.session.inputs_of("environment") or {})
    env["site"] = {**(env.get("site") or {}), "ceiling_agl_m": ceiling, "field_boundary_m": field}
    if not wind:
        env.pop("wind", None)
    box.call("POST", "/v1/flight/environment", {"inputs": env})
    ident = Cache(box.sc.user_dir).store(profile)["id"] if profile else None
    box.call("POST", "/v1/flier/field-day", {"weather_id": ident, **settings})
    box.done("/v1/flier/field-day/check")
    return box.call("GET", "/v1/flier/field-day")["result"]


def p_gonogo() -> dict:
    """The six scripted cases with the L1 example, whose stability margin of 3.06 cal passes a limit of 3.5 cal set in the project."""
    import datetime as dt
    now, h = weather.utc_now(), lambda x: dt.timedelta(hours=x)
    cases = {"calm_fresh": {"profile": weather.profile(2.5, 1.0)}, "surface_wind": {"profile": weather.profile(11.0, 0.5)}, "aloft_drift": {"profile": weather.profile(4.0, 25.0)},
             "old_weather": {"profile": weather.profile(2.5, 1.0, valid=now - h(20), downloaded=now - h(26))}, "low_ceiling": {"profile": weather.profile(2.5, 1.0), "ceiling": 500.0},
             "no_weather": {"profile": None, "wind": False}}
    rows = []
    with Guard() as g:
        for name, k in cases.items():
            with app("l1-generic-h") as box:
                box.call("POST", "/v1/safety/limits", {"patch": {"stability": {"max_cal": 3.5}}})
                r = field_day(box, **k)
                rows.append({"case": name, "verdict": r["verdict"], "reasons": r["reasons"], "guidance": r["guidance"], "rows": {x["id"]: x["verdict"] for x in r["rows"]}})
        tried = g.tried
    return {"rows": rows, "connections_tried": tried}


def _one(job: tuple) -> dict:
    from rocketstudio.mc import runner
    return runner.run_one(*job)


def p_ellipse() -> dict:
    """The estimate of the go/no-go page against 500 Monte Carlo flights with the same settings in the same wind, by both flight engines."""
    from concurrent.futures import ProcessPoolExecutor

    import numpy as np
    from rocketstudio.flight import case as C, fieldday, module as fm
    from rocketstudio.io import project_file
    from rocketstudio.mc import module as mcm, stats
    rows = []
    with ProcessPoolExecutor(max_workers=os.cpu_count() or 1) as pool:
        for name, engine in (("l2-generic-j", "6dof"), ("rocketpy-valetudo", "6dof"), ("l1-generic-h", "3dof")):
            c = C.of_project(project_file.loads(text(name)))
            flown = {**fm._full_inputs(c["inputs"]), "engine": engine}
            case = mcm.build_case({"flight": {"flown_inputs": flown, "configuration": {"id": None}}, "design": {"design": c["design"]}, "environment": c["env"], "motor_library": c["ml"],
                                   "aero": c["aero"]}, mcm.McInputs(runs=500, seed=7))
            runs = [r for r in pool.map(_one, [(case, i) for i in range(500)], chunksize=5) if r["ok"]]
            m = stats.ellipses([[r["out"]["landing_x_m"], r["out"]["landing_y_m"]] for r in runs])
            q = fieldday.quick_ellipse(c, c["env"])
            level = lambda es: next(e for e in es if e["key"] == "3sigma")  # noqa: E731
            a, b, d = level(fieldday.ellipses(q["mean"], q["cov"])), level(m["ellipses"]), np.array(q["mean"]) - np.array(m["mean"])
            rows.append({"rocket": f"{name} ({engine})", "runs": len(runs), "major_rel": rel(a["semi_major_m"], b["semi_major_m"]), "minor_rel": rel(a["semi_minor_m"], b["semi_minor_m"]),
                         "centre_sigma": float(np.sqrt(d @ np.linalg.solve(np.array(m["cov"]), d))), "quick_flights": q["flights"], "major_m": b["semi_major_m"]})
    return {"rows": rows}


# ----------------------------------------------------------------------------- old projects, speed, routes

def p_unchanged() -> dict:
    b = json.loads(before.FILE.read_text(encoding="utf-8"))
    if b["system"] != before.system():                                           # another system rounds a sine differently in the last bit
        b = before.of_commit(b["commit"])
    now = {n: before.hashes(n) for n in before.EXAMPLES}
    return {"before_commit": b["commit"], "system": before.system(),
            "rows": [{"case": n, "what": w, "before": b["cases"][n].get(w), "now": now[n][w]} for n in before.EXAMPLES for w in ("input_hash", "file", "flight_3dof")]}


def p_speed() -> dict:
    """The whole finder job, from the press of the button to the finished list."""
    with app("l1-generic-h") as box:
        box.call("POST", "/v1/flier/finder", {})
        t = time.perf_counter()
        r = box.done("/v1/flier/finder/run", {})
        s = time.perf_counter() - t
    return {"motors": r["flown"], "seconds": s, "seconds_per_motor": s / r["flown"]}


def p_api() -> dict:
    out: dict[str, bool] = {}
    png = base64.b64encode(_photo()).decode()
    with app("l1-generic-h") as box:
        S, call = box.sc.session, box.call
        undo = lambda n=1: [call("POST", "/v1/project/undo", {}) for _ in range(n)]  # noqa: E731
        st, no = box.req("POST", "/v1/flier/logbook/add", {})
        out["no_flight_refused"] = st == 409 and no["code"] == "NO_FLIGHT"
        few = {"filters": {"class_min": "H", "class_max": "H"}}
        q = call("POST", "/v1/flier/finder", few)
        out["finder_options"] = q["to_fly"] == q["wanted"] > 2 and bool(q["choices"]["class"]) and bool(q["mounts"]) and q["rows"] == []
        out["finder_job"] = box.done("/v1/flier/finder/run", few)["flown"] == q["wanted"] and call("POST", "/v1/flier/finder", few)["to_fly"] == 0
        table = list(csv.reader(io.StringIO(call("POST", "/v1/flier/finder/csv", few)["text"])))
        out["finder_csv"] = len(table) == q["wanted"] + 1
        j, pressed = call("POST", "/v1/flier/finder/run", {}), False
        while (s := call("GET", f"/v1/jobs/{j['job_id']}"))["state"] in ("queued", "running"):
            if s["progress"] > 0.0 and not pressed:
                pressed = True
                call("DELETE", f"/v1/jobs/{j['job_id']}")
            time.sleep(0.01)
        rest = call("POST", "/v1/flier/finder", {})
        out["finder_cancel"] = s["state"] == "cancelled" and rest["to_fly"] > 0 and rest["matches"] > 0
        old = copy.deepcopy(S.inputs_of("motor_library"))
        key = next(r["key"] for r in motors.records()[0] if r["designation"] == "TX38-150R")
        used = call("POST", "/v1/flier/finder/use", {"key": key, "mount": q["mount"]})["used"]
        out["finder_use_motor"] = used["designation"] == "TX38-150R" and key in S.inputs_of("motor_library")["motors"]
        box.done("/v1/flight/solve")
        d = call("GET", "/v1/flier/delay")
        out["delay"] = d["available"] and d["delay_s"] == 7.0 and 7.0 < d["ideal_s"] < 10.0
        out["delay_use"] = call("POST", "/v1/flier/delay/use", {})["delay_s"] == 7.0 and call("GET", "/v1/flier/delay")["in_use"]
        undo(2)
        out["undo_restores"] = S.inputs_of("motor_library") == old
        box.done("/v1/flight/solve")
        log = flown_log(box)
        i = call("POST", "/v1/flier/logbook/add", {"date": "2026-10-03"})["id"]
        out["logbook_add"] = len(call("GET", "/v1/flier/logbook")["flights"]) == 1
        out["logbook_edit"] = call("POST", "/v1/flier/logbook/edit", {"id": i, "log_id": log, "outcome": "good"})["flights"][0]["measured"]["source"] == "log"
        p = call("POST", "/v1/flier/logbook/photo", {"id": i, "name": "a.jpg", "base64": png})["photo"]
        out["photo_add"] = len(call("GET", "/v1/flier/logbook")["flights"][0]["photos"]) == 1
        out["photo_get"] = call("POST", "/v1/flier/logbook/photo/get", {"id": i, "photo": p})["base64"] == png
        st, no = box.req("POST", "/v1/flier/logbook/photo", {"id": i, "name": "x.svg", "base64": base64.b64encode(b"<svg onload='x()'/>").decode()})
        out["photo_bad_refused"] = st == 422 and no["code"] == "BAD_PHOTO"
        out["overlay"] = len(call("POST", "/v1/flier/logbook/overlay", {"id": i})["curves"]) == 2
        c = box.done("/v1/flier/logbook/calibrate", {"id": i})
        out["calibrate_job"] = abs(rel(c["factor"], 1.12)) <= 0.01
        out["calibration_apply"] = call("POST", "/v1/flier/logbook/apply", {"id": c["id"]})["applied"]["factor"] == c["factor"] and S.status()["modules"]["flight"]["status"] == "stale"
        out["calibration_clear"] = call("POST", "/v1/flier/logbook/clear", {})["applied"] is None
        out["logbook_remove"] = call("POST", "/v1/flier/logbook/remove", {"id": i})["flights"] == []
        r = field_day(box, weather.profile(3.0))
        out["field_day_job"] = r["verdict"] in ("go", "caution", "no_go") and r["weather"]["source"] == "download"
        g = call("POST", "/v1/flier/field-day", {"limits": {"surface_no_go_m_s": 2.0, "surface_caution_m_s": 1.0}})
        out["field_day_settings"] = g["current"] and "surface_wind" in g["result"]["reasons"] and g["settings"]["limits"]["surface_no_go_m_s"] == 2.0
        bad = [box.req("POST", a, b)[0] for a, b in (("/v1/flier/finder", {"sort": "price"}), ("/v1/flier/finder", {"filters": {"colour": "red"}}), ("/v1/flier/logbook/edit", {"id": "none"}),
                                                     ("/v1/flier/field-day", {"limits": {"surface_no_go_m_s": 99}}), ("/v1/flier/field-day/check", {"x": 1}), ("/v1/flier/finder/use", {"key": 5}))]
        out["bad_request_refused"] = all(400 <= x < 500 for x in bad)
    return {k: bool(v) for k, v in out.items()}


PARTS = [("finder", p_finder), ("listing", p_listing), ("delay", p_delay), ("calibration", p_calibration), ("logbook", p_logbook), ("gonogo", p_gonogo), ("ellipse", p_ellipse),
         ("unchanged", p_unchanged), ("speed", p_speed), ("api", p_api)]
