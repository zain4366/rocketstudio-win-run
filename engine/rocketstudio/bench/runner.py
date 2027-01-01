"""The test itself: every line leaves at its own moment, what comes back is stamped as it arrives, and the bench says how well it kept the time (ADR-035 decisions 3, 7, 8, 10).

Pace: line k is due at start + (t_k - t_0) on the computer's steady clock (time.perf_counter). The sending thread sleeps until shortly before and gives the processor away in the last
half millisecond, so a late line never moves the lines after it. During the test Python's garbage collector is off and, on Windows, the process has a high priority.
"""

from __future__ import annotations

import gc
import math
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from typing import Any

import numpy as np

from . import compare, mavlink, players, text
from .loop import CHUNK_S, LEAD_S, BoardFlight
from .ports import LoopPort, SerialPort, bits_per_byte
from .settings import BenchInputs, Rule, rules_of
from .trace import BenchError, Trace

SPIN_S = 0.0005
LISTEN_S = 1.0                                                          # after the last line, for an answer that is on its way; longer while a rule can still be met
SHOW_S = 0.1                                                            # how often the page hears of it
LOG_KEPT = 5000
LINE_MOST = 512                                                         # a longer line of the board is cut
FULL, NEARLY = 100.0, 80.0


class Cancelled(Exception):
    pass


@contextmanager
def _quiet():
    """The computer's attention for the length of a test."""
    old_switch, old_class, on = sys.getswitchinterval(), None, gc.isenabled()
    k32 = None
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            k32.GetPriorityClass.argtypes, k32.SetPriorityClass.argtypes = [ctypes.c_void_p], [ctypes.c_void_p, ctypes.c_uint32]
            old_class = k32.GetPriorityClass(k32.GetCurrentProcess())
            k32.SetPriorityClass(k32.GetCurrentProcess(), 0x80)                       # HIGH_PRIORITY_CLASS
        except Exception:  # noqa: BLE001 - the pace is measured anyway
            k32 = None
    sys.setswitchinterval(0.0005)
    gc.collect()
    gc.disable()
    try:
        yield
    finally:
        if on:
            gc.enable()
        sys.setswitchinterval(old_switch)
        if k32 is not None and old_class:
            k32.SetPriorityClass(k32.GetCurrentProcess(), old_class)


def frames_of(trace: Trace, inp: BenchInputs) -> list[bytes]:
    return mavlink.encode(trace, inp.mavlink) if inp.format == "mavlink" else text.encode(trace, inp.text)


def load(t: np.ndarray, sizes: Any, inp: BenchInputs) -> dict:
    """How full the line is: {bytes_per_s (the fullest second), percent (None: the board's own USB), line_s (one line of ordinary length on the wire)}."""
    c = np.concatenate([[0.0], np.cumsum(np.asarray(sizes, float))])
    ends = np.searchsorted(t, np.asarray(t) + 1.0 - 1e-9)
    most = float((c[ends] - c[:-1]).max()) if len(t) else 0.0
    per_s = inp.serial.baud / bits_per_byte(inp.serial)
    wire = inp.connection == "loop" or not inp.serial.own_usb
    return {"bytes_per_s": most, "percent": 100.0 * most / per_s if wire else None, "line_s": float(np.median(sizes)) / per_s if wire and len(t) else 0.0}


def check_load(x: dict, inp: BenchInputs) -> None:
    if x["percent"] is not None and x["percent"] > FULL:
        raise BenchError("LINE_FULL", f"the stream needs {x['percent']:.0f} % of what {inp.serial.baud:,} baud can carry", f"{x['bytes_per_s']:,.0f} bytes in the fullest second",
                         "choose a higher baud rate, fewer columns or slower sensors; for a board with a USB port of its own, say so in the port's settings", "serial.baud")


class Run:
    """One test. `emit` gets {"live": {...}} about ten times a second; `cancelled()` ends it early with what there is. `flight`: the flight that the board decides (bench/loop.py); `trace` is
    its trace then, and both it and the lines change while the test runs."""

    def __init__(self, trace: Trace, inp: BenchInputs, port: Any, emit: Callable[[dict], None] = lambda m: None, cancelled: Callable[[], bool] = lambda: False, flight: BoardFlight | None = None):
        self.trace, self.inp, self.port, self.emit, self.cancelled = trace, inp, port, emit, cancelled
        self.rules: list[Rule] = rules_of(inp, trace.planned)
        self.flight, self.signals, self.reaction_s = flight, queue.SimpleQueue(), 0.0
        self.frames = frames_of(trace, inp) if flight is None else flight.frames
        self.load = load(trace.t, [len(f) for f in self.frames], inp)
        self.matcher = compare.Matcher(self.rules, trace.planned, float(trace.t[0]))
        self.lock, self.stop, self.done = threading.Lock(), threading.Event(), threading.Event()
        self.state, self.start, self.sent, self.bytes_back = "opening", None, 0, 0
        self._late: list[float] = []
        if flight is not None:
            self.matcher.first = lambda rule, arrived: self.signals.put((rule.event, arrived))
        self.log: list[dict] = []
        self.log_total, self.lines_back = 0, 0
        self.echo: dict[int, float] = {}                                  # line of the stream -> when it came back
        self.error: BaseException | None = None
        self.heard = threading.Event()                                  # the text of `wait_for`
        self.rest = b""
        self.parser = mavlink.Parser() if inp.format == "mavlink" else None
        self.mine: dict[bytes, int] = {}                                 # our own lines, or the clocks of our packets, with their numbers: what comes back and is one of them is an echo
        self.clocks: dict[int, int] = {}
        self._learn(0)
        self.watch_pins = any(r.on and r.way == "pin" for r in self.rules)

    @property
    def late(self) -> np.ndarray:
        """How late each line left, s."""
        return np.array(self._late)

    def _learn(self, first: int) -> None:
        if self.parser is None:
            self.mine.update((f.rstrip(b"\r\n"), i) for i, f in enumerate(self.frames[first:], first))
        else:
            self.clocks.update((round(float(c) * 1e6), i) for i, c in enumerate(self.trace.t[first:] - self.trace.t[0], first))

    # ------------------------------------------------------------------------- what comes back
    def _flight_time(self, now: float) -> float | None:
        return None if self.start is None else now - self.start + float(self.trace.t[0])

    def _note(self, words: str, now: float, kind: str = "back") -> None:
        self.log_total += 1
        if len(self.log) < LOG_KEPT:
            self.log.append({"t_s": self._flight_time(now), "text": words, "kind": kind})

    def _line(self, words: str, now: float) -> None:
        if self.inp.wait_for and self.inp.wait_for.lower() in words.lower():
            self.heard.set()
        with self.lock:
            self.lines_back += 1
            self._note(words, now)
            t = self._flight_time(now)
            if t is not None:
                self.matcher.line(words, t)

    def _echoed(self, i: int, now: float) -> None:
        with self.lock:
            if not self.echo:
                self._note("(the stream's own lines come back)", now, "note")
            self.echo.setdefault(i, now)

    def _take(self, data: bytes, now: float) -> None:
        self.bytes_back += len(data)
        if self.parser is not None:
            for number, v in self.parser.feed(data):
                if number is None:
                    self._line(v, now)
                elif number == mavlink.STATUSTEXT:
                    self._line(mavlink.status_text(v), now)
                elif number == mavlink.HIL_ACTUATOR_CONTROLS:
                    if self.start is not None:
                        with self.lock:
                            self.matcher.actuators(v[2:18], self._flight_time(now))
                elif number in (mavlink.HIL_SENSOR, mavlink.HIL_GPS) and v[0] in self.clocks:
                    self._echoed(self.clocks[v[0]], now)
            return
        self.rest += data
        *lines, self.rest = self.rest.split(b"\n")
        for raw in lines:
            raw = raw.rstrip(b"\r")
            if (i := self.mine.get(raw)) is not None:
                self._echoed(i, now)
            elif raw.strip():
                self._line(raw[:LINE_MOST].decode("utf-8", "replace").strip(), now)
        self.rest = self.rest[-4 * LINE_MOST:]

    def _guard(self, work: Callable[[], None]) -> Callable[[], None]:
        def run() -> None:
            try:
                work()
            except BaseException as exc:  # noqa: BLE001 - raised again by the sending thread
                self.error = self.error or exc
                self.stop.set()
        return run

    def _listen(self) -> None:
        while not self.done.is_set():
            if data := self.port.read():
                self._take(data, time.perf_counter())

    def _fly(self) -> None:
        """Works out what the board has made of the flight, and keeps the lines ahead of the stream."""
        f = self.flight
        while not self.done.is_set():
            try:
                key, at = self.signals.get(timeout=0.02)
            except queue.Empty:
                if not f.complete and f.until < (self._flight_time(time.perf_counter()) or 0.0) + LEAD_S:
                    f.extend(f.until + CHUNK_S)
            else:
                f.fire(key, at, self.sent)
                if self.start is not None:
                    self.reaction_s = max(self.reaction_s, self._flight_time(time.perf_counter()) - at)
            if (first := f.news) < len(self.frames):
                f.news = len(self.frames)
                self._learn(first)

    def _look_at_pins(self) -> None:
        while not self.done.is_set():
            state = self.port.pins()
            if state is None:
                raise BenchError("NO_PINS", f"{self.port.name} has no input pins", "a rule waits for one of them", "choose another way back for the rule", "rules")
            now = time.perf_counter()
            with self.lock:
                self.matcher.pin(state, self._flight_time(now) if self.start is not None else float(self.trace.t[0]))
            time.sleep(0.001)

    # ------------------------------------------------------------------------- the page's view
    def _show(self) -> None:
        shown = 0
        while not self.done.wait(SHOW_S):
            if self.cancelled():
                self.stop.set()
            shown = self._tell(shown)
        self._tell(shown)

    def _tell(self, shown: int) -> int:
        with self.lock:
            sent = self.sent
            new = self.log[shown:shown + 200]
            at = float(self.trace.t[min(sent, len(self.trace)) - 1]) if sent else None
            rows = self.matcher.rows(at if sent else -1e9)
            back, echo = self.lines_back, len(self.echo)
        worst = max(self._late[-200:]) * 1e3 if sent else None
        flown = {} if self.flight is None else {"flown": {"height_m": self.flight.height(at) if sent else 0.0, "opened": [dict(o) for o in self.flight.opened]}}
        try:
            self.emit({"live": {"state": self.state, "t_s": at, "sent": sent, "of": len(self.trace), "late_ms": worst, "back": back, "echo": echo, "log": new, "events": rows, **flown}})
        except Exception:  # noqa: BLE001 - a view that is not taken never disturbs the test
            pass
        return shown + len(new)

    # ------------------------------------------------------------------------- the test
    def _pause(self, seconds: float) -> None:
        if self.stop.wait(seconds):
            self._ended()

    def _to_come(self, now: float) -> float:
        """How long a rule that is not met yet can still be met, in seconds."""
        if self.flight is not None:                                     # the stream went on for as long as the board had something to do
            return 0.0
        at = {e["key"]: e["t_s"] for e in self.trace.planned}
        with self.lock:
            open_ = [at[r.event] + r.late_s for r in self.rules if r.on and r.event in at and r.id not in self.matcher.landed]
        return max(open_, default=-math.inf) - (self._flight_time(now) or 0.0)

    def _ended(self) -> None:
        if self.error is not None:
            raise self.error
        raise Cancelled()

    def _send(self) -> None:
        t0, clock, sleep = float(self.trace.t[0]), time.perf_counter, time.sleep
        write, late, stop, frames, flight = self.port.write, self._late, self.stop.is_set, self.frames, self.flight
        if self.inp.format == "text" and self.inp.text.header:
            write(text.header(self.inp.text))
        start = clock() + 0.02
        with self.lock:
            self.start = start
        self.state = "sending"
        i = 0
        while True:
            whole = flight is None or flight.complete
            if i >= len(frames):
                if whole:
                    break
                sleep(SPIN_S)                                              # the board's new flight is still being worked out; the lines that follow say how late that made them
                if stop():
                    self._ended()
                continue
            frame, t = frames[i], float(self.trace.t[i])
            if flight is not None and flight.stop_at is not None and t > flight.stop_at:
                break
            at = start + (t - t0)
            while (wait := at - clock()) > 0:
                sleep(wait - SPIN_S if wait > SPIN_S else 0)
                if stop():
                    self._ended()
            late.append(clock() - at)
            write(frame)
            i += 1
            self.sent = i
            if stop():
                self._ended()

    def __call__(self) -> dict:
        """Runs it and gives the result (`result`), also after a cancel."""
        threads = [threading.Thread(target=self._guard(f), name=f"bench-{n}", daemon=True) for n, f in (("listen", self._listen), ("show", self._show), *((("fly", self._fly),) if self.flight is not None else ()), *((("pins", self._look_at_pins),) if self.watch_pins else ()))]
        how = "finished"
        check_load(self.load, self.inp)
        with _quiet():
            for th in threads:
                th.start()
            try:
                if self.inp.connection == "port":
                    self.state = "waiting for the board"
                    self._pause(self.inp.settle_s)
                if self.inp.send_first:
                    self.port.write(self.inp.send_first.encode("ascii") + b"\n")
                if self.inp.wait_for:
                    self.state = "waiting for the board"
                    end = time.perf_counter() + self.inp.wait_s
                    while not self.heard.wait(0.05):
                        if self.stop.is_set():
                            self._ended()
                        if time.perf_counter() > end:
                            raise BenchError("NO_ANSWER", f"the text \"{self.inp.wait_for}\" did not come within {self.inp.wait_s:g} s", f"{self.lines_back} lines came back" if self.lines_back else "nothing came back",
                                             "look at the baud rate and at the text, or start without waiting", "wait_for")
                self._send()
                self.state = "listening"
                last = self.port.left() * bits_per_byte(self.inp.serial) / self.inp.serial.baud if self.inp.connection == "port" else 0.0
                self._pause(LISTEN_S + min(last, 5.0))
                while (left := self._to_come(time.perf_counter())) > 0:             # an event close to the landing: its time runs on after the last line
                    self._pause(min(left, 0.05))
                if self.error is not None:
                    raise self.error
            except Cancelled:
                how = "cancelled"
            finally:
                self.done.set()
                for th in threads:
                    th.join(3.0)
                self.port.close()
        self.state = how
        return self.result(how)

    def timing(self) -> dict:
        """How late the lines left. `kept`: 99.9 % of them within one sample period."""
        late = np.sort(self.late[:self.sent]) * 1e3
        period = self.trace.period_s * 1e3
        if not len(late):
            return {"lines": 0, "period_ms": period, "kept": None}
        at = lambda q: float(late[min(len(late) - 1, int(np.ceil(q * len(late))) - 1)])  # noqa: E731
        return {"lines": len(late), "period_ms": period, "late_50_ms": at(0.5), "late_99_ms": at(0.99), "late_999_ms": at(0.999), "late_max_ms": float(late[-1]), "kept": at(0.999) <= period}

    def result(self, how: str) -> dict:
        sent, tr, own = self.sent, self.trace, self.flight
        until = float(tr.t[sent - 1]) if sent else None
        rows = self.matcher.rows(None if how == "finished" else until if until is not None else -1e9)
        for r in rows:
            if r["verdict"] == "waiting":                                     # cancelled inside its window: nobody knows whether it would have come
                r["verdict"] = "not_sent"
            # what the difference means in height
            r["planned_height_m"] = tr.height_at(r["planned_s"]) if r["planned_s"] is not None else None
            r["landed_height_m"] = None if r["landed_s"] is None else tr.height_at(r["landed_s"]) if own is None else own.height(r["landed_s"])
        echo = None
        if self.echo:
            t0 = float(tr.t[0])
            d = np.sort([(now - self.start - (float(tr.t[i]) - t0) - float(self.late[i])) * 1e3 for i, now in self.echo.items() if i < sent])
            echo = {"lines": len(self.echo), "of": sent, "delay_50_ms": float(np.median(d)) if len(d) else None, "delay_max_ms": float(d[-1]) if len(d) else None}
        return {"state": how, "connection": self.inp.connection, "player": self.inp.player if self.inp.connection == "loop" else None, "format": self.inp.format, "lines": sent, "lines_of_the_trace": len(tr),
                "samples": tr.samples(sent), "bytes": sum(len(f) for f in self.frames[:sent]), "load": self.load, "from_s": float(tr.t[0]), "until_s": until, "rate_hz": tr.rate_hz, "timing": self.timing(),
                "events": rows, "summary": compare.summary(rows), "back": {"lines": self.lines_back, "bytes": self.bytes_back, "broken": self.parser.bad if self.parser else 0, "log_total": self.log_total},
                "log": self.log, "echo": echo, "planned": tr.planned, "curve": tr.curve, "notes": tr.notes,
                **({"flown": {**own.result(), "reaction_ms": self.reaction_s * 1e3}} if own is not None else {})}


def open_port(inp: BenchInputs, name: str | None, trace: Trace) -> Any:
    if inp.connection == "port":
        return SerialPort(name or "", inp.serial)
    return LoopPort(players.make(inp, trace, rules_of(inp, trace.planned)))


def run(trace: Trace, inp: BenchInputs, port_name: str | None = None, emit: Callable[[dict], None] = lambda m: None, cancelled: Callable[[], bool] = lambda: False, flight: BoardFlight | None = None) -> dict:
    check_load(load(trace.t, [len(f) for f in frames_of(trace, inp)], inp), inp)               # before the port is touched
    port = open_port(inp, port_name, trace)
    try:
        r = Run(trace, inp, port, emit, cancelled, flight)
    except BaseException:
        port.close()
        raise
    return r()
