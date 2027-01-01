"""Who sits at the other end of the loop-back (ADR-035 decision 13): a practice computer that finds the events by itself, one that knows them, and a plain wire."""

from __future__ import annotations

from collections import deque
from typing import Any

import numpy as np

from . import mavlink, text
from .settings import BenchInputs, Rule, word
from .trace import Trace, pressure_altitude

LAUNCH_M_S2, LAUNCH_S = 20.0, 0.1                                  # along the rocket: twice what it reads at rest, for a tenth of a second
CLIMB_S = 0.5                                                      # the stretch over which the climb rate is taken


class Player:
    port: Any = None

    def begin(self) -> None:
        """The port is there; nothing has been sent yet."""

    def receive(self, data: bytes, now: float) -> None:
        raise NotImplementedError

    def say(self, line: str) -> None:
        self.port.send(line.encode("ascii", "replace") + b"\n")


class Wire(Player):
    """TX joined to RX."""

    def receive(self, data: bytes, now: float) -> None:
        self.port.send(data)


def reader_of(inp: BenchInputs) -> Any:
    return mavlink.Reader() if inp.format == "mavlink" else text.Reader(inp.text)


class Practice(Player):
    """A small dual-deployment computer as they are built: lift-off from the acceleration, apogee where the height from the air pressure stops to grow, the main on the way down at its height.
    It sees nothing but the stream, and says what it does as `EVENT DROGUE 17110` with its own clock in milliseconds."""

    def __init__(self, inp: BenchInputs, planned: list[dict]):
        self.reader, self.nose = reader_of(inp), inp.text.nose_axis if inp.format == "text" else "+z"
        self.on_pad, self.ground = deque(maxlen=400), None
        self.push: float | None = None
        self.launch: float | None = None
        self.track: deque = deque()                                 # (time, height) of the last CLIMB_S
        self.apogee: float | None = None
        self.falling = 0
        top = next((e["t_s"] for e in planned if e["role"] == "apogee"), None)
        out = [e for e in planned if e["kind"] == "deployment"]
        self.at_apogee = [e["key"] for e in out if top is None or e["t_s"] - top < 5.0]
        self.at_height = [(e["key"], float(e["altitude_agl_m"] or 0.0)) for e in out if e["key"] not in self.at_apogee]
        self.greeted = False

    def receive(self, data: bytes, now: float) -> None:
        for r in self.reader.feed(data):
            self.reading(r)

    def fire(self, key: str, t: float) -> None:
        self.say(f"{word(key)} {round(t * 1000)}")

    def reading(self, r: dict) -> None:
        t = r.get("clock", r.get("time"))
        if not self.greeted:
            self.greeted = True
            missing = [w for w, k in (("a time", t), ("the acceleration", r.get("accel_x")), ("the air pressure", r.get("pressure", r.get("pressure_altitude")))) if k is None]
            self.say("PRACTICE COMPUTER READY" + (f", BUT THE STREAM LACKS {' AND '.join(missing).upper()}" if missing else ""))
        if t is None:
            return
        fresh = int(r.get("fresh", 15))
        if self.launch is None and fresh & 1 and all(f"accel_{a}" in r for a in "xyz"):
            a = text.back(np.array([[r["accel_x"], r["accel_y"], r["accel_z"]]]), self.nose)[0][2]
            self.push = (t if self.push is None else self.push) if a > LAUNCH_M_S2 else None
            if self.push is not None and t - self.push >= LAUNCH_S:
                self.launch, self.ground = self.push, float(np.mean(list(self.on_pad)[:-10] or self.on_pad)) if self.on_pad else None
                self.fire("launch", t)
        h = r.get("pressure_altitude")
        if h is None and "pressure" in r:
            h = float(pressure_altitude(r["pressure"]))
        if h is None or not fresh & 4:
            return
        if self.launch is None:
            self.on_pad.append(h)
            return
        if self.ground is None:
            return
        self.track.append((t, h - self.ground))
        while t - self.track[0][0] > CLIMB_S:
            self.track.popleft()
        if len(self.track) < 4 or t - self.launch < 1.0:
            return
        ts, hs = np.array(self.track).T
        ts = ts - ts.mean()
        climb, height = float((ts * hs).sum() / (ts * ts).sum()), float(hs.mean())
        if self.apogee is None:
            self.falling = self.falling + 1 if climb < 0 else 0
            if self.falling >= 3:
                self.apogee = t
                self.fire("apogee", t)
                for k in self.at_apogee:
                    self.fire(k, t)
        else:
            for k, at in [x for x in self.at_height if height + 0.5 * CLIMB_S * climb <= x[1]]:
                self.at_height.remove((k, at))
                self.fire(k, t)


class Perfect(Player):
    """Answers each rule in its own way with the first line at or after the planned event: what a computer looks like that does all of it right."""

    def __init__(self, inp: BenchInputs, trace: Trace, rules: list[Rule]):
        self.reader, self.text = reader_of(inp), inp.format == "text"
        at = {e["key"]: e["t_s"] for e in trace.planned}
        self.todo = sorted(((at[r.event], n, r) for n, r in enumerate(rules) if r.on and r.event in at), key=lambda x: x[:2])
        self.trace, self.lines, self.t0 = trace, 0, float(trace.t[0])
        self.controls = [0.0] * 16

    def begin(self) -> None:
        for _, _, r in self.todo:
            if r.way == "pin" and r.edge == "off":
                self.port.set_pin(r.pin, True)

    def receive(self, data: bytes, now: float) -> None:
        for r in self.reader.feed(data):
            t = float(self.trace.t[min(self.lines, len(self.trace) - 1)]) if self.text else self.t0 + r["clock"]
            self.lines += 1
            while self.todo and self.todo[0][0] <= t + 1e-9:
                self.answer(self.todo.pop(0)[2], t)

    def answer(self, r: Rule, t: float) -> None:
        if r.way == "text":
            self.say(r.text.replace("{t_ms}", str(round((t - self.t0) * 1000))).replace("{t_s}", f"{t - self.t0:.3f}"))
        elif r.way == "pin":
            self.port.set_pin(r.pin, r.edge == "on")
        else:
            self.controls[r.channel - 1] = r.above + 1.0
            self.port.send(mavlink.packet(mavlink.HIL_ACTUATOR_CONTROLS, (round((t - self.t0) * 1e6), 0, *self.controls, 0), 0, 1, 1))


def make(inp: BenchInputs, trace: Trace, rules: list[Rule]) -> Player:
    return {"practice": lambda: Practice(inp, trace.planned), "perfect": lambda: Perfect(inp, trace, rules), "wire": Wire}[inp.player]()
