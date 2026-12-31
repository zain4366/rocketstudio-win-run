"""The measurements of verify_T30a, part by part (tools/run_T30a.py engine). Every part gives plain numbers; the limits and the verdicts are in tools/verify_T30a.py.

A part may come in shares ("flight:l2-generic-j text"): they run side by side and are put together by `join`. `python tools/t30a/parts.py [share ...]` prints them."""

from __future__ import annotations

import base64
import json
import math
import os
import subprocess
import sys
import time
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t30a"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import receivers  # noqa: E402
import verify_T30a as V  # noqa: E402

G = 9.80665
PROJECTS = tuple(dict.fromkeys((*V.STREAM_PROJECTS, *V.PRACTICE_PROJECTS)))


def col(key: str, unit: str, digits: int) -> dict:
    return {"key": key, "unit": unit, "digits": digits}


# Each project in its own kind of text lines, so that separators, check values, units, axes and empty cells are all sent once. Without an entry: the lines a new project starts with.
TEXTS = {
    "l2-generic-j": {"separator": "semicolon", "check": "crc16", "end": "crlf", "missing": "empty", "header": True, "prefix": "$HIL", "nose_axis": "-x",
                     "columns": [col("clock", "us", 0), col("accel_x", "g", 4), col("accel_y", "g", 4), col("accel_z", "mg", 1), col("gyro_x", "deg/s", 3), col("gyro_y", "deg/s", 2), col("gyro_z", "rad/s", 5), col("pressure", "hPa", 3),
                                 col("latitude", "1e-7 deg", 0), col("longitude", "1e-7 deg", 0), col("gnss_altitude", "mm", 0)]},
    "knsb-dual-deploy": {"separator": "tab", "check": "none", "prefix": "", "nose_axis": "+y",
                         "columns": [col("line", "1", 0), col("time", "s", 4), col("clock", "s", 3), col("pressure", "kPa", 5), col("accel_z", "m/s2", 3), col("accel_y", "m/s2", 3), col("accel_x", "m/s2", 3), col("gyro_z", "rad/s", 6),
                                     col("gyro_x", "rad/s", 6), col("gyro_y", "rad/s", 6), col("fresh", "1", 0), col("gnss_altitude", "ft", 2), col("longitude", "deg", 8), col("latitude", "deg", 8)]},
}
# units per SI unit, and which of the rocket's axes (z to the nose) a board's axis is: written down here again, not taken from the app
UNIT = {"m/s2": 1.0, "g": 1 / G, "mg": 1000 / G, "rad/s": 1.0, "deg/s": 180 / math.pi, "Pa": 1.0, "hPa": 0.01, "kPa": 0.001, "deg": 1.0, "1e-7 deg": 1e7, "m": 1.0, "ft": 1 / 0.3048, "mm": 1000.0, "s": 1.0, "ms": 1e3, "us": 1e6, "1": 1.0}
BOARD = {"+z": {"x": "+x", "y": "+y", "z": "+z"}, "-x": {"x": "-z", "y": "+x", "z": "-y"}, "+y": {"x": "+y", "y": "+z", "z": "+x"}, "+x": {"x": "+z", "y": "+x", "z": "+y"}}


def project(name: str, avionics: dict | None = None):
    """An example, flown; `avionics` for the sensors' rates."""
    import warnings

    from rocketstudio.core import pipeline
    from rocketstudio.io import project_file
    p = project_file.load(ROOT / "examples" / f"{name}.rocketstudio")
    if avionics:
        p.modules["flight"].inputs["avionics"] = avionics
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        pipeline.solve(p, "flight")
    if p.results["flight"].status != "solved":
        raise RuntimeError(f"{name}: {p.results['flight'].error}")
    return p


def rates(hz: float) -> dict:
    return {"accelerometer": {"rate_hz": hz}, "gyroscope": {"rate_hz": hz}, "barometer": {"rate_hz": hz / 2}, "gnss": {"rate_hz": 5.0}}


def trace_of(p, inp):
    import warnings

    from rocketstudio.bench import trace
    from rocketstudio.io import project_file
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return trace.of_flight(project_file.dumps(p), inp)


class Tap:
    """Keeps what reaches the loop's far end, with its moment, and passes it on to `player`."""

    def __init__(self, player=None):
        self.player, self.got = player, []

    def __setattr__(self, k, v):
        object.__setattr__(self, k, v)
        if k == "port" and self.player is not None:
            self.player.port = v

    def begin(self) -> None:
        if self.player is not None:
            self.player.begin()

    def receive(self, data: bytes, now: float) -> None:
        self.got.append((now, data))
        if self.player is not None:
            self.player.receive(data, now)


def bench(tr, inp, player, emit=lambda m: None):
    """One test in the loop-back as the app runs it, with this player. (result, Run)."""
    from rocketstudio.bench import ports, runner
    r = runner.Run(tr, inp, ports.LoopPort(player), emit)
    return r(), r


# ----------------------------------------------------------------------------- C1, C2, E3: whole flights

def expected(p, inp, until: float) -> list[dict]:
    """The lines as the trace has them, put together here from the sensors' own series: [{t, new: {sensor: values}}] in time order."""
    import warnings

    from rocketstudio.flight import avionics
    from rocketstudio.io import project_file
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        f = avionics.flown(project_file.dumps(p))
        rec = avionics.record(f["flight"], f["built"], f["cfg"].model_copy(update={"pad_s": inp.pad_s}), f["env"])                # the whole flight, as FLT-21's file has it
    rows: dict[float, dict] = {}
    for k, r in rec.items():
        for t, v in zip(r["t"], r["values"]):
            if t <= until + 1e-9:
                rows.setdefault(round(float(t), 6), {})[k] = [float(x) for x in v]
    return [{"t": t, "new": rows[t]} for t in sorted(rows)]


def cell(row: dict, held: dict, key: str, nose: str, i: int, t0: float):
    """What a column should say, in SI, or None where nothing is known."""
    if key in ("clock", "time", "line"):
        return {"clock": row["t"] - t0, "time": row["t"], "line": float(i)}[key]
    if key == "fresh":
        return float(sum({"accelerometer": 1, "gyroscope": 2, "barometer": 4, "gnss": 8}[k] for k in row["new"]))
    sensor = {"accel": "accelerometer", "gyro": "gyroscope", "pressure": "barometer"}.get(key.split("_")[0], "gnss")
    v = held.get(sensor)
    if v is None:
        return None
    if sensor in ("accelerometer", "gyroscope"):
        a = BOARD[nose][key[-1]]
        return v["xyz".index(a[1])] * (1.0 if a[0] == "+" else -1.0)
    return v[{"pressure": 0, "latitude": 0, "longitude": 1, "gnss_altitude": 2}[key]]


SENSOR = {"accel": "accelerometer", "gyro": "gyroscope", "pressure": "barometer", "latitude": "gnss", "longitude": "gnss", "gnss": "gnss"}


def judge_text(want: list[dict], got: list[dict], bad: int, fmt, names: list[str]) -> dict:
    """Counts and the largest distance in units of the last digit. A line is recognised by its clock (or its number), which every format here has."""
    clock = next((n, c) for n, c in zip(names, fmt.columns) if c.key == "clock")
    t0, f = want[0]["t"], UNIT[clock[1].unit]
    at = {round((w["t"] - t0) * f, clock[1].digits): i for i, w in enumerate(want)}
    order = [at.get(round(g.get(clock[0], -1.0), clock[1].digits)) for g in got]
    held, worst, where, values, read = {}, 0.0, "", 0, dict.fromkeys(V.SENSORS, 0)
    by_line = {i: g for i, g in zip(order, got) if i is not None}
    for i, w in enumerate(want):
        held.update(w["new"])
        g = by_line.get(i)
        if g is None:
            continue
        for n, c in zip(names, fmt.columns):
            sensor = SENSOR.get(c.key.split("_")[0])
            x = cell(w, held, c.key, fmt.nose_axis, i, t0)
            if fmt.missing == "empty" and sensor and sensor not in w["new"]:
                x = None
            if (x is None) != (n not in g):
                worst, where = math.inf, f"line {i}, {n}: {g.get(n)} for {x}"
            elif x is not None:
                e = abs(g[n] - x * UNIT[c.unit]) * 10 ** c.digits
                values += 1
                if e > worst:
                    worst, where = e, f"line {i}, {n}: {g[n]!r} for {x * UNIT[c.unit]!r}"
        for s in w["new"]:                                                        # read as new: a cell that is there (empty cells), or its bit
            keys = [n for n, c in zip(names, fmt.columns) if SENSOR.get(c.key.split("_")[0]) == s]
            bits = {"accelerometer": 1, "gyroscope": 2, "barometer": 4, "gnss": 8}[s]
            read[s] += all(k in g for k in keys) and (fmt.missing == "empty" or bool(int(g[names[[c.key for c in fmt.columns].index("fresh")]]) & bits))
    known = [i for i in order if i is not None]
    return {"received": len(got), "twice": len(known) - len(set(known)), "out_of_order": sum(b < a for a, b in zip(known, known[1:])) + order.count(None), "not_readable": bad, "values": values,
            "worst_last_digits": worst, "worst_at": where, "samples": {s: {"trace": sum(s in w["new"] for w in want), "read": read[s]} for s in V.SENSORS}}


def judge_mavlink(want: list[dict], got: list[dict], bad: int) -> dict:
    import numpy as np
    t0 = want[0]["t"]
    at = {round((w["t"] - t0) * 1e6): i for i, w in enumerate(want)}
    lines: dict[int, dict] = {}
    order, wrong, where, values, read, twice = [], 0, "", 0, dict.fromkeys(V.SENSORS, 0), 0
    for m in got:
        if m["mavpackettype"] == "HEARTBEAT":
            continue
        i = at.get(m["time_usec"])
        order.append(i)
        if i is None:
            continue
        twice += m["mavpackettype"] in lines.setdefault(i, {})
        lines[i][m["mavpackettype"]] = m
    held: dict = {}
    f32 = lambda x: float(np.float32(x))  # noqa: E731
    for i, w in enumerate(want):
        held.update(w["new"])
        s, g = lines.get(i, {}).get("HIL_SENSOR"), lines.get(i, {}).get("HIL_GPS")
        pairs = []
        if s:
            for names, k in ((("xacc", "yacc", "zacc"), "accelerometer"), (("xgyro", "ygyro", "zgyro"), "gyroscope")):
                if k in held:
                    pairs += [(n, s[n], f32(x)) for n, x in zip(names, (held[k][2], held[k][0], held[k][1]))]
            if "barometer" in held:
                pairs.append(("abs_pressure", s["abs_pressure"], f32(held["barometer"][0] / 100)))
            for k, bits in (("accelerometer", 0b111), ("gyroscope", 0b111000), ("barometer", 1 << 9)):
                read[k] += k in w["new"] and s["fields_updated"] & bits == bits
                pairs.append((f"bits of the {k}", bool(s["fields_updated"] & bits), k in w["new"]))
            pairs.append(("bits of what is not simulated", s["fields_updated"] & (0b111 << 6 | 1 << 10), 0))
        if g:
            lat, lon, alt = held["gnss"]
            pairs += [("lat", g["lat"], round(lat * 1e7)), ("lon", g["lon"], round(lon * 1e7)), ("alt", g["alt"], round(alt * 1e3))]
            read["gnss"] += "gnss" in w["new"]
        values += len(pairs)
        for n, a, b in pairs:
            if a != b:
                wrong += 1
                where = where or f"line {i}, {n}: {a!r} for {b!r}"
    known = [i for i in order if i is not None]
    beats = [m["seq"] for m in got]
    return {"received": len(lines), "twice": twice, "out_of_order": sum(b < a for a, b in zip(known, known[1:])) + order.count(None) + sum((b - a) % 256 != 1 for a, b in zip(beats, beats[1:])), "not_readable": bad, "values": values,
            "not_equal_32_bit": wrong, "worst_at": where, "samples": {s: {"trace": sum(s in w["new"] for w in want), "read": read[s]} for s in V.SENSORS}, "messages": len(got)}


def p_flight(name: str, fmt: str) -> dict:
    """A whole flight from the pad to the landing in real time, to the practice computer: what arrived read by the independent receivers (C1, C2), and what the practice computer found (E3)."""
    from rocketstudio.bench import example, players, settings, text
    p = project(name)
    events = settings.planned(p.results["flight"].values)
    inp = settings.BenchInputs.model_validate({"format": fmt, "stop": "landing", "text": TEXTS.get(name, {}), "serial": {"baud": 230400}})
    tr = trace_of(p, inp)
    tap = Tap(players.make(inp, tr, settings.rules_of(inp, events)))
    r, _ = bench(tr, inp, tap)
    want, data = expected(p, inp, r["until_s"] if r["until_s"] is not None else 0.0), b"".join(d for _, d in tap.got)
    end = max(e["t_s"] for e in events)
    if not end - 1.0 < r["until_s"] <= end + 1e-6:
        raise RuntimeError(f"the test ended at {r['until_s']} s, the landing is at {end} s")
    common = {"project": name, "format": fmt, "lines_of_the_trace": len(want), "sent": r["lines"], "until_s": r["until_s"], "timing": r["timing"]}
    if fmt == "text":
        names = text.names(inp.text)
        if inp.text.header and data.split(b"\r\n")[0].decode() != "#" + receivers.SEP[inp.text.separator].join(names):
            raise RuntimeError(f"header {data[:200]!r}")
        given = {"separator": inp.text.separator, "prefix": inp.text.prefix, "check": inp.text.check}
        rows = [{**common, "receiver": k, **judge_text(want, *f(), inp.text, names)} for k, f in (("own", lambda: receivers.own(data, given, names)), ("compiled", lambda: receivers.compiled(data, example.receiver(inp), names)))]
    else:
        rows = [{**common, "receiver": "pymavlink", **judge_mavlink(want, *receivers.pymavlink(data))}]
    found = {e["event"]: {"planned_s": e["planned_s"], "found_s": e["landed_s"], "verdict": e["verdict"]} for e in r["events"]}
    return {"stream": rows, "practice": {"project": name, "format": fmt, "events": found, "log": [x["text"] for x in r["log"]][:12]}}


# ----------------------------------------------------------------------------- J1, J2: the pace

def _late(moments: list[float], start: float, t) -> dict:
    late = [(a - start - float(x - t[0])) * 1e3 for a, x in zip(moments, t)]
    s, n, k = sorted(late), len(late), max(1, len(late) // 10)
    at = lambda q: s[min(n - 1, math.ceil(q * n) - 1)]  # noqa: E731
    med = lambda x: sorted(x)[len(x) // 2]  # noqa: E731
    return {"lines": n, "seconds": float(t[-1] - t[0]), "late_50_ms": at(0.5), "late_99_ms": at(0.99), "late_999_ms": at(0.999), "late_max_ms": s[-1], "earliest_ms": s[0], "drift_ms": med(late[-k:]) - med(late[:k])}


def p_timing() -> dict:
    """When each line reaches the loop's far end, against its moment. Nothing else runs beside it."""
    from rocketstudio.bench import settings
    rows = []
    for hz in V.RATES:
        p = project("l1-generic-h", rates(hz))
        for fmt in V.FORMATS:
            inp = settings.BenchInputs.model_validate({"format": fmt, "pad_s": 10.0, "stop_after_s": 2.0, "serial": {"baud": 460800}})
            tr, tap = None, Tap()
            tr = trace_of(p, inp)
            r, run = bench(tr, inp, tap)
            if len(tap.got) != len(tr):
                raise RuntimeError(f"{len(tap.got)} arrivals of {len(tr)} lines")
            rows.append({"format": fmt, "rate_hz": hz, **_late([a for a, _ in tap.got], run.start, tr.t), "said_by_the_bench": r["timing"]})
    return {"rows": rows}


class Board:
    """tools/t30a/board.py in a process of its own."""

    def __init__(self, where: str):
        self.p = subprocess.Popen([sys.executable, "-u", str(ROOT / "tools" / "t30a" / "board.py"), where], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        first = self.p.stdout.readline().split()
        if first[:1] != ["READY"]:
            raise RuntimeError(f"no board on {where}")
        self.name = first[1]

    def do(self, command: str) -> None:
        self.p.stdin.write(command + "\n")
        self.p.stdin.flush()

    def stop(self) -> tuple[list, bytes]:
        self.do("stop")
        d = json.loads(self.p.stdout.readline())
        self.p.wait(10)
        return d["chunks"], base64.b64decode(d["data"])


def pair() -> tuple[str, str, str]:
    """(kind, the board's end, the app's end; empty: the board says it). $ROCKET_PORT_PAIR names a com0com pair: COM21,COM20."""
    if given := os.environ.get("ROCKET_PORT_PAIR"):
        a, b = given.split(",")
        return "com0com", a, b
    if os.name == "nt":
        raise RuntimeError("no virtual port pair: $ROCKET_PORT_PAIR is not set (tools/t30a/port_pair.ps1)")
    return "pty", "pty", ""


def p_serial() -> dict:
    """The stream through the operating system's serial port to another process, with a text and (where the pair has pins) a pin coming back. The virtual pair carries at once: nothing is taken off for a wire."""
    import threading

    from rocketstudio.bench import ports, runner, settings
    kind, far, near = pair()
    rows, back = [], []
    p = project("l1-generic-h", rates(100.0))
    for fmt in V.FORMATS:
        rules = [{"id": "a", "event": "apogee", "text": "EVENT DROGUE"}, *([{"id": "p", "event": "main", "way": "pin", "pin": "cts"}] if kind == "com0com" else [])]
        inp = settings.BenchInputs.model_validate({"connection": "port", "format": fmt, "pad_s": 8.0, "stop_after_s": 2.0, "settle_s": 0.5, "rules": rules, "wait_for": "READY", "wait_s": 10.0, "send_first": "HIL ON"})
        tr, board = trace_of(p, inp), Board(far)
        run = runner.Run(tr, inp, ports.SerialPort(near or board.name, inp.serial))
        top = next(e["t_s"] for e in tr.planned if e["key"] == "apogee")

        def answer(run=run, board=board) -> None:
            time.sleep(1.0)
            board.do("say BOARD READY")
            while run.start is None:
                time.sleep(0.001)
            while time.perf_counter() < run.start + top + 0.2 - float(run.trace.t[0]):
                time.sleep(0.0005)
            board.do("say EVENT DROGUE")
            board.do("pin on")
        threading.Thread(target=answer, daemon=True).start()
        r = run()
        chunks, data = board.stop()
        first = data.index(b"\n") + 1 if data.startswith(b"HIL ON") else -1
        ends, total, k, moments = [], first, 0, []
        for f in run.frames:
            total += len(f)
            ends.append(total)
        for e in ends:
            while k < len(chunks) and chunks[k][1] < e:
                k += 1
            if k < len(chunks):
                moments.append(chunks[k][0])
        sent = b"".join(run.frames)
        same = sum(data[a:b] == f for a, b, f in zip([first, *ends], ends, run.frames))
        rows.append({"format": fmt, "rate_hz": 100.0, **_late(moments, run.start, tr.t), "lines": len(run.frames), "received": len(moments), "wrong_lines": len(run.frames) - same, "bytes_equal": data[first:] == sent, "asked_first": first > 0})
        back += [{"format": fmt, "way": e["way"], "off_s": e["off_s"], "verdict": e["verdict"]} for e in r["events"]]
    return {"pair": kind, "rows": rows, "back": back}


# ----------------------------------------------------------------------------- E1, E2: events

class Injector:
    """Answers with known events at known lines."""

    def __init__(self, at: dict[int, list]):
        self.at, self.line = at, 0

    def begin(self) -> None:
        pass

    def receive(self, data: bytes, now: float) -> None:
        for act in self.at.get(self.line, ()):
            act(self.port)
        self.line += 1


def p_injected(way: str, n: int, turn: int = 0) -> dict:
    """E1: `n` events by one way in one short test, each at a line of its own; where they land."""
    import random

    from rocketstudio.bench import mavlink, settings
    rnd = random.Random(f"{way} {n} {turn}")
    p = project("l1-generic-h")
    base = {"pad_s": 3.0, "stop_after_s": 0.0, "format": "text" if way in ("text", "text with the board's time", "pin") else "mavlink"}
    probe = trace_of(p, settings.BenchInputs.model_validate({**base, "rules": [{"id": "x", "event": "apogee", "text": "x"}]}))
    lines = sorted(rnd.sample(range(50, len(probe) - 20), n))
    t = probe.t
    rules, at = [], {}
    for i, k in enumerate(lines):
        r: dict = {"id": f"r{i}", "event": "apogee"}
        if way == "text":
            r["text"] = f"INJ {i:02d} FIRED"
            act = partial(lambda i, port: port.send(b"INJ %02d FIRED\r\n" % i), i)
        elif way == "text with the board's time":                                   # said a while later, as a computer does that writes its log slowly: the time in the line counts
            r["text"] = f"INJ {i:02d} AT {{t_ms}} MS"
            act = partial(lambda i, k, port: port.send(b"INJ %02d AT %d MS\n" % (i, round(float(t[k] - t[0]) * 1000))), i, k)
        elif way == "status text":
            r["text"] = f"INJ {i:02d} FIRED"
            act = partial(lambda i, port: port.send(mavlink.packet(mavlink.STATUSTEXT, (6, b"INJ %02d FIRED" % i, 0, 0), i, 1, 1)), i)
        elif way == "actuator":
            r.update(way="actuator", channel=i + 1, above=0.5)
            act = partial(lambda i, port: port.send(mavlink.packet(mavlink.HIL_ACTUATOR_CONTROLS, (0, 0, *([1.0] * (i + 1) + [0.0] * (15 - i)), 0), i, 1, 1)), i)
        else:
            pins = ("cts", "dsr", "cd", "ri")
            r.update(way="pin", pin=pins[i % 4], edge="on" if i < 4 else "off")
            act = partial(lambda pin, on, port: port.set_pin(pin, on), pins[i % 4], i < 4)
        rules.append(r)
        at.setdefault(k + (20 if way == "text with the board's time" else 0), []).append(act)
    inp = settings.BenchInputs.model_validate({**base, "rules": rules})
    r, _ = bench(probe, inp, Injector(at))
    landed = {e["rule"]: e["landed_s"] for e in r["events"]}
    return {"way": way, "period_ms": probe.period_s * 1e3, "injected": n, "landed_minus_sample_ms": [(landed[f"r{i}"] - float(t[k])) * 1e3 for i, k in enumerate(lines) if landed[f"r{i}"] is not None]}


def p_verdicts() -> dict:
    """E2: events at known distances from the plan, through the whole bench."""
    from rocketstudio.bench import settings
    p = project("l1-generic-h")
    rule = lambda i, text, event="apogee", **more: {"id": i, "event": event, "text": text, **more}  # noqa: E731
    rules = [rule("on time", "AAA"), rule("early", "BBB"), rule("late", "CCC"), rule("missing", "DDD"), rule("must not come, came", "EEE", "none"), rule("must not come, did not come", "FFF", "none"), rule("repeated", "GGG"),
             rule("event no longer in the flight", "HHH", "drogue"), rule("exactly at the edge", "JJJ {t_ms}", late_s=0.5)]
    inp = settings.BenchInputs.model_validate({"pad_s": 3.0, "stop_after_s": 3.0, "rules": rules})
    tr = trace_of(p, inp)
    top = next(e["t_s"] for e in tr.planned if e["key"] == "apogee")
    line = lambda s: int(round((top + s - float(tr.t[0])) * 100))  # noqa: E731
    say = lambda w: partial(lambda w, port: port.send(w.encode() + b"\n"), w)  # noqa: E731
    at = {line(0.4): [say("AAA fired")], line(-1.5): [say("bbb fired")], line(1.5): [say("CCC fired")], line(0.0): [say("EEE fired"), say("HHH fired")], line(0.1): [say("GGG")], line(0.2): [say("GGG")], line(0.3): [say("GGG")], line(0.5): [say("GGG")]}
    r, _ = bench(tr, inp, Injector(at))
    got = {e["rule"]: e["verdict"] for e in r["events"]}
    silent, _ = bench(tr, settings.BenchInputs.model_validate({"pad_s": 3.0, "stop_after_s": 3.0, "rules": rules[:1]}), Injector({}))
    got["nothing came back"] = silent["events"][0]["verdict"] if silent["back"]["lines"] == 0 else "something came back"
    return {"got": {k: got.get(k) for k in V.VERDICTS}, "repeats_sent": 3, "repeats_counted": next(e["repeats"] for e in r["events"] if e["rule"] == "repeated")}


# ----------------------------------------------------------------------------- N1, F1: sockets, refusals

def _tree(pid: int) -> list:
    import psutil
    try:
        p = psutil.Process(pid)
        return [p, *p.children(recursive=True)]
    except psutil.NoSuchProcess:
        return []


def _sockets(procs: list) -> list[dict]:
    import psutil
    out = []
    for p in procs:
        try:
            out += [{"pid": p.pid, "listen": c.status == "LISTEN", "udp": c.type == 2, "at": f"{c.laddr.ip}:{c.laddr.port}" if c.laddr else "", "to": f"{c.raddr.ip}:{c.raddr.port}" if c.raddr else ""}
                    for c in p.net_connections(kind="inet")]
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return out


def p_sockets() -> dict:
    """N1: the sockets of the app's processes before, during and after a test."""
    import socket

    import routes
    with socket.socket() as s:                                                        # a control: the same look finds a socket that is opened on purpose
        s.bind(("127.0.0.1", 0))
        s.listen()
        control = any(c["listen"] and c["at"].endswith(f":{s.getsockname()[1]}") for c in _sockets(_tree(os.getpid())))
    a, seen = routes.App("sockets"), []
    listening = lambda: sorted({c["at"] for c in _sockets(_tree(a.proc.pid)) if c["listen"]})  # noqa: E731
    try:
        a.open("l1-generic-h")
        a.solve("flight")
        a.bench({"pad_s": 2.0, "stop_after_s": 1.0})
        before, during, away, bench_pid, own, udp, looks = listening(), set(), set(), None, 0, 0, 0

        def look(_job) -> bool:
            nonlocal bench_pid, own, udp, looks
            procs = _tree(a.proc.pid)
            for p in procs:
                if bench_pid is None and p.pid != a.proc.pid:
                    try:
                        bench_pid = p.pid if p.cmdline()[-1:] == ["bench"] else None
                    except Exception:  # noqa: BLE001 - gone again
                        pass
            if a.get("/v1/bench/live")["state"] != "sending":
                return False
            now = _sockets(procs)
            looks += 1
            during.update(c["at"] for c in now if c["listen"])
            away.update(c["to"] for c in now if c["to"] and not c["to"].startswith(("127.", "::1")))
            own += sum(c["pid"] == bench_pid for c in now)
            udp += sum(c["udp"] for c in now)
            return False
        j = a.wait(a.post("/v1/bench/run", {})["job_id"], look)
        after = listening()
        if j["state"] != "done":
            raise RuntimeError(str(j))
        seen = a.get("/v1/bench/last")["lines"]
    finally:
        a.close()
    return {"control_seen": control, "listening_before": before, "listening_during": sorted(during), "listening_after": after, "to_other_machines": sorted(away), "bench_process_seen": bench_pid is not None, "bench_process_sockets": own, "udp": udp,
            "looks": looks, "lines_sent": seen}


def p_refusals() -> dict:
    """F1: asked over the routes as the page asks, with a virtual port that is really there."""
    import routes
    kind, far, near = pair()
    a, board = routes.App("refusals"), Board(far)
    port, names = near or board.name, {}
    try:
        a.open("l1-generic-h")
        a.solve("flight")
        a.bench({"connection": "port", "settle_s": 0.0})
        for n in V.BAD_NAMES:
            s, v = a.ask("POST", "/v1/bench/run", {"port": n, "word": True})
            names[n] = (v.get("error") or v).get("code") if s >= 400 else "started"
        s, v = a.ask("POST", "/v1/bench/run", {"port": port, "word": False})
        without = (v.get("error") or v).get("code") if s >= 400 else "started"
        s, v = a.ask("POST", "/v1/jobs", {"kind": "bench.run", "params": {"port": port}})                 # past the page's own route
        without = without if s >= 400 and (v.get("error") or v).get("code") == without else f"over the jobs: {s} {v}"
        time.sleep(0.5)
        opened = any("bench" in (p.cmdline()[-1:] or [""])[0] for p in _tree(a.proc.pid)) or _open_in(a.proc.pid, port)
        st = a.bench({"connection": "port", "serial": {"baud": 9600}})
        s, v = a.ask("POST", "/v1/bench/run", {"port": port, "word": True})
        full = (v.get("error") or v).get("code") if s >= 400 else "started"
        came = board.stop()[1]
    finally:
        a.close()
    return {"pair": kind, "names": names, "without_the_word": without, "port_opened_without_the_word": bool(opened or came), "overfull": full, "overfull_load_percent": st["preview"]["load"]["percent"]}


def _open_in(pid: int, port: str) -> bool:
    """Whether one of the processes holds the port (Linux; on Windows nothing but the bench's process, which was not started, could)."""
    for p in _tree(pid):
        d = Path(f"/proc/{p.pid}/fd")
        try:
            if d.is_dir() and any(os.readlink(f) == port for f in d.iterdir()):
                return True
        except OSError:
            continue
    return False


# ----------------------------------------------------------------------------- A1, Z1

def p_api(group: str) -> dict:
    import routes
    r = routes.run_group(group)
    return {"features": r["features"], "wrong": r["wrong"]}


def p_unchanged() -> dict:
    """Z1. The last bits of a sine differ between systems: elsewhere than where before.json was written the old commit is hashed again."""
    import before_t30a as B
    was = json.loads(B.FILE.read_text(encoding="utf-8"))
    if was["system"] != B.system():
        was = B.of_commit(was["commit"])
    now = B.hashes()
    return {"before_commit": was["commit"], "system": B.system(), "rows": [{"case": c, "what": w, "before": d, "now": (now.get(c) or {}).get(w)} for c, x in was["cases"].items() for w, d in x.items()]}


def finished_projects() -> dict[str, str]:
    """For the page run (run_T30a.py e2edata): a project with a solved flight, and the same one with a test kept in it that shows every verdict but one."""
    import routes
    rule = lambda i, event, text, **kw: {"id": i, "event": event, "way": "text", "text": text, **kw}  # noqa: E731
    a, text = routes.App("e2edata"), lambda: a.get("/v1/project/document")["text"]  # noqa: E731
    try:
        a.flown("knsb-dual-deploy")
        flown = text()
        a.test({"pad_s": 1.0, "stop_after_s": 1.0, "rules": [rule("a", "apogee", "EVENT APOGEE"), rule("b", "drogue", "EVENT DROGUE", late_s=0.0), rule("c", "drogue", "SECOND CHARGE"), rule("d", "none", "EVENT LAUNCH"), rule("e", "none", "ERROR")]})
        a.post("/v1/bench/keep", {"name": "Bench test 1"})
        a.post("/v1/bench/inputs", {"inputs": {"pad_s": 1.0, "stop_after_s": 1.0}})
        return {"flown": flown, "kept": text()}
    finally:
        a.close()


def _shares() -> list[tuple]:
    import routes
    out: list[tuple] = [(f"flight:{n} {f}", partial(p_flight, n, f)) for n in PROJECTS for f in V.FORMATS]
    out += [(f"injected:{w} {k}", partial(p_injected, w, 20 + k)) for w in (*V.WAYS[:2], "status text") for k in (0, 1)]                          # a test takes at most 30 rules; the number also seeds the choice of the lines
    out += [(f"injected:pin {k}", partial(p_injected, "pin", 8, k)) for k in range(5)] + [(f"injected:actuator {k}", partial(p_injected, "actuator", 16, k)) for k in range(3)]
    out += [("verdicts", p_verdicts), ("sockets", p_sockets), ("refusals", p_refusals), ("unchanged", p_unchanged)]
    out += [(f"api:{g}", partial(p_api, g)) for g in routes.FEATURES]
    return [*out, ("serial", p_serial), ("timing", p_timing)]


PARTS = _shares()
ALONE = ("serial", "timing")                                                    # measure the pace: nothing runs beside them


def join(shares: dict[str, dict]) -> dict:
    """The parts as verify_T30a reads them. A share that failed makes its whole part an error."""
    out: dict[str, dict] = {}

    def failed(part: str, name: str, words: str) -> None:
        out[part] = {"error": f"{name}: {words}"}
    for name, r in shares.items():
        part = name.partition(":")[0]
        for q in (("stream", "practice") if part == "flight" else (part,)):
            if r.get("error"):
                failed(q, name, r["error"])
            elif (out.get(q) or {}).get("error"):
                continue
            elif part == "flight":
                out.setdefault(q, {"rows": []})["rows"] += r[q] if q == "stream" else [r[q]]
            elif part == "injected":
                rows = out.setdefault(q, {"rows": []})["rows"]
                old = next((x for x in rows if x["way"] == r["way"]), None)
                if old is None:
                    rows.append(dict(r))
                else:
                    old["injected"] += r["injected"]
                    old["landed_minus_sample_ms"] = old["landed_minus_sample_ms"] + r["landed_minus_sample_ms"]
            elif part == "api":
                a = out.setdefault("api", {})
                for k, ok in r["features"].items():
                    a[k] = ok and a.get(k, True)
            else:
                out[q] = r
    return out


if __name__ == "__main__":
    todo = sys.argv[1:]
    for name, fn in PARTS:
        if not todo or name in todo or name.partition(":")[0] in todo:
            t = time.perf_counter()
            print(name, json.dumps(fn(), default=str)[:1800], f"({time.perf_counter() - t:.1f} s)", flush=True)
