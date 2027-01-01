"""What the bench keeps in the project (`settings.bench`, written only when set): the settings and the tests that the user kept. SI."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import ConfigDict, Field, field_validator, model_validator

from ..flight.atmosphere import G0
from ..design.inputs import AsGiven

FT = 0.3048
# key: (words, sensor, {unit: (units per SI unit, digits to start with)})
COLUMNS: dict[str, tuple[str, str, dict[str, tuple[float, int]]]] = {
    "clock": ("Time since the first line", "", {"s": (1.0, 3), "ms": (1e3, 0), "us": (1e6, 0)}),
    "time": ("Flight time, negative before ignition", "", {"s": (1.0, 3), "ms": (1e3, 0)}),
    "line": ("Number of the line, from 0", "", {"1": (1.0, 0)}),
    "accel_x": ("Acceleration, axis x", "accelerometer", {"m/s2": (1.0, 2), "g": (1 / G0, 4), "mg": (1e3 / G0, 1)}),
    "accel_y": ("Acceleration, axis y", "accelerometer", {"m/s2": (1.0, 2), "g": (1 / G0, 4), "mg": (1e3 / G0, 1)}),
    "accel_z": ("Acceleration, axis z", "accelerometer", {"m/s2": (1.0, 2), "g": (1 / G0, 4), "mg": (1e3 / G0, 1)}),
    "gyro_x": ("Turning rate, axis x", "gyroscope", {"rad/s": (1.0, 4), "deg/s": (57.29577951308232, 3)}),
    "gyro_y": ("Turning rate, axis y", "gyroscope", {"rad/s": (1.0, 4), "deg/s": (57.29577951308232, 3)}),
    "gyro_z": ("Turning rate, axis z", "gyroscope", {"rad/s": (1.0, 4), "deg/s": (57.29577951308232, 3)}),
    "pressure": ("Air pressure", "barometer", {"Pa": (1.0, 1), "hPa": (1e-2, 3), "kPa": (1e-3, 4)}),
    "pressure_altitude": ("Pressure altitude in the standard atmosphere", "barometer", {"m": (1.0, 2), "ft": (1 / FT, 1)}),
    "latitude": ("Latitude, north positive", "gnss", {"deg": (1.0, 6), "1e-7 deg": (1e7, 0)}),
    "longitude": ("Longitude, east positive", "gnss", {"deg": (1.0, 6), "1e-7 deg": (1e7, 0)}),
    "gnss_altitude": ("GNSS height above sea level", "gnss", {"m": (1.0, 1), "ft": (1 / FT, 0), "mm": (1e3, 0)}),
    "fresh": ("Which sensors are new in this line", "", {"1": (1.0, 0)}),
}
SENSORS = ("accelerometer", "gyroscope", "barometer", "gnss")
BITS = {"accelerometer": 1, "gyroscope": 2, "barometer": 4, "gnss": 8}
SEPARATORS = {"comma": ",", "semicolon": ";", "tab": "\t", "space": " "}
ENDS = {"lf": "\n", "crlf": "\r\n"}
CHECKS = ("none", "xor", "crc16")
AXES = ("+x", "-x", "+y", "-y", "+z", "-z")
PINS = {"cts": "CTS", "dsr": "DSR", "cd": "DCD", "ri": "RI"}
BAUD = (9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600, 1000000, 2000000)
PLAYERS = {"practice": "Practice computer", "perfect": "Perfect computer", "wire": "A wire from TX to RX"}
MAX_LINES_PER_S = 500.0                                                     # what the pace is kept at on an ordinary computer (measured: 200)
PRINTABLE = re.compile(r"[\x21-\x7e]*")


class _Given(AsGiven):
    model_config = ConfigDict(extra="forbid")


class Column(_Given):
    key: str
    unit: str
    digits: int = Field(3, ge=0, le=9)

    @model_validator(mode="after")
    def _known(self):
        if self.key not in COLUMNS:
            raise ValueError(f"there is no column {self.key!r}")
        if self.unit not in COLUMNS[self.key][2]:
            raise ValueError(f"{COLUMNS[self.key][0]} has no unit {self.unit!r}")
        return self


def column(key: str, unit: str | None = None, digits: int | None = None) -> dict:
    units = COLUMNS[key][2]
    unit = unit or next(iter(units))
    return {"key": key, "unit": unit, "digits": units[unit][1] if digits is None else digits}


START_COLUMNS = ("clock", "accel_x", "accel_y", "accel_z", "gyro_x", "gyro_y", "gyro_z", "pressure", "latitude", "longitude", "gnss_altitude", "fresh")


class Text(_Given):
    columns: list[Column] = Field(default_factory=lambda: [Column(**column(k, "ms" if k == "clock" else None)) for k in START_COLUMNS], min_length=1, max_length=40)
    separator: Literal["comma", "semicolon", "tab", "space"] = "comma"
    prefix: str = Field("$SIM", max_length=16)
    end: Literal["lf", "crlf"] = "lf"
    check: Literal["none", "xor", "crc16"] = "xor"
    missing: Literal["hold", "empty"] = "hold"
    header: bool = False
    nose_axis: Literal["+x", "-x", "+y", "-y", "+z", "-z"] = "+z"

    @model_validator(mode="after")
    def _readable(self):
        if len({(c.key, c.unit) for c in self.columns}) != len(self.columns):
            raise ValueError("a column is in the table twice with the same unit")
        if not PRINTABLE.fullmatch(self.prefix) or "*" in self.prefix or SEPARATORS[self.separator] in self.prefix:
            raise ValueError("the word at the start of a line takes letters, digits and signs, without spaces, without * and without the separator")
        if self.separator == "space" and self.missing == "empty":
            raise ValueError("empty cells cannot be told apart when spaces separate the columns: choose another separator, or repeat the last value")
        return self


class Mavlink(_Given):
    system: int = Field(255, ge=1, le=255)
    component: int = Field(190, ge=1, le=255)


class Serial(_Given):
    baud: int = Field(115200, ge=300, le=4000000)
    parity: Literal["none", "even", "odd"] = "none"
    stop_bits: Literal[1, 2] = 1
    own_usb: bool = False                                                      # the board has a USB port of its own: the baud rate means nothing there
    reset: bool = True                                                         # DTR and RTS on at opening, which restarts many boards


class Rule(_Given):
    id: str = Field(min_length=1, max_length=40)
    on: bool = True
    event: str = Field(min_length=1, max_length=60)                            # a planned event's key, or "none": must not come
    way: Literal["text", "pin", "actuator"] = "text"
    text: str = Field("", max_length=80)
    pin: Literal["cts", "dsr", "cd", "ri"] = "cts"
    edge: Literal["on", "off"] = "on"
    channel: int = Field(1, ge=1, le=16)
    above: float = Field(0.5, ge=-1e6, le=1e6)
    early_s: float = Field(1.0, ge=0, le=600)
    late_s: float = Field(1.0, ge=0, le=600)

    @field_validator("text")
    @classmethod
    def _one_time(cls, v: str) -> str:
        if sum(v.count(m) for m in ("{t_s}", "{t_ms}")) > 1:
            raise ValueError("a text takes one time only, {t_s} or {t_ms}")
        if any(ord(c) < 32 for c in v):
            raise ValueError("a text is one line without control characters")
        return v

    @model_validator(mode="after")
    def _something_to_look_for(self):
        if self.on and self.way == "text" and not self.text.replace("{t_s}", "").replace("{t_ms}", "").strip():
            raise ValueError("write the text that the computer's line contains")
        return self


class BenchInputs(_Given):
    connection: Literal["loop", "port"] = "loop"
    player: Literal["practice", "perfect", "wire"] = "practice"
    format: Literal["text", "mavlink"] = "text"
    text: Text = Field(default_factory=Text)
    mavlink: Mavlink = Field(default_factory=Mavlink)
    serial: Serial = Field(default_factory=Serial)
    pad_s: float = Field(5.0, ge=0, le=300)                                    # still on the pad before ignition
    settle_s: float = Field(2.0, ge=0, le=60)                                  # after opening a port, before anything is sent
    send_first: str = Field("", max_length=200)
    wait_for: str = Field("", max_length=80)
    wait_s: float = Field(15.0, ge=1, le=600)
    stop: Literal["after_last", "landing"] = "after_last"
    stop_after_s: float = Field(5.0, ge=0, le=600)
    board_flies: bool = False                                                  # T32a: a parachute opens when the board fires it, and the rest of the flight follows from that (bench/loop.py)
    rules: list[Rule] | None = Field(None, max_length=30)                      # None: one for apogee and one for each parachute

    @field_validator("rules")
    @classmethod
    def _apart(cls, v):
        if v is not None and len({r.id for r in v}) != len(v):
            raise ValueError("two rules have the same id")
        return v

    @field_validator("send_first", "wait_for")
    @classmethod
    def _plain(cls, v: str) -> str:
        if not v.isascii() or not v.isprintable():
            raise ValueError("letters, digits and signs without accents only")
        return v


TESTS_KEPT = 50


def of(settings: Any) -> dict:
    """{inputs, tests} of a project's settings (a copy; empty when it has none)."""
    import copy
    b = copy.deepcopy(getattr(settings, "bench", None) or {})
    return {"inputs": b.get("inputs") or {}, "tests": b.get("tests") or []}


def stored(inputs: dict, tests: list) -> dict | None:
    out = {**({"inputs": inputs} if inputs else {}), **({"tests": tests} if tests else {})}
    return out or None


# ----------------------------------------------------------------------------- the planned events

def planned(values: dict) -> list[dict]:
    """The solved flight's events (flight.timeline) with a key each: its role, numbered from the second one of its kind on."""
    from ..flight import timeline
    seen: dict[str, int] = {}
    out = []
    there = {round(float(d["trigger_t_s"]), 6): d for d in values.get("deployments") or [] if d.get("trigger_t_s") is not None}
    for e in timeline.build(values)["events"]:
        n = seen[e["role"]] = seen.get(e["role"], 0) + 1
        label, device = e["label"], there.get(round(float(e["t_s"]), 6)) if e["kind"] == "deployment" else None
        if device and device["name"] and device["name"].lower() not in label.lower():
            label = f"{label} ({device['name']})"
        out.append({"key": e["role"] if n == 1 else f"{e['role']}:{n}", "role": e["role"], "kind": e["kind"], "label": label, "t_s": float(e["t_s"]), "altitude_agl_m": e.get("altitude_agl_m"),
                    **({"device": device["id"]} if device and device.get("id") else {})})
    return out


def start_rules(events: list[dict]) -> list[dict]:
    """A rule for apogee and one for each parachute. The words are those that the practice computer prints."""
    out = []
    for e in events:
        if e["kind"] in ("apogee", "deployment"):
            out.append({"id": e["key"].replace(":", "-"), "event": e["key"], "way": "text", "text": word(e["key"])})
    return out


def word(key: str) -> str:
    """What the loop's computers print for an event: DROGUE, MAIN, MAIN2."""
    return "EVENT " + key.replace(":", "").replace("_", " ").upper()


def rules_of(inp: BenchInputs, events: list[dict]) -> list[Rule]:
    return list(inp.rules) if inp.rules is not None else [Rule.model_validate(r) for r in start_rules(events)]


def end_of(inp: BenchInputs, events: list[dict], rules: list[Rule]) -> float:
    """The flight time at which the stream stops: as set, and never before the last rule's time is over, or its event would be called missing while it could still come."""
    landing = max((e["t_s"] for e in events), default=0.0)
    if inp.stop == "landing":
        return landing
    at = {e["key"]: e["t_s"] for e in events}
    last = max((at[r.event] for r in rules if r.on and r.event in at), default=None)
    if last is None:
        last = max((e["t_s"] for e in events if e["kind"] in ("apogee", "deployment")), default=landing)
    return min(landing, max([last + inp.stop_after_s, *(at[r.event] + r.late_s for r in rules if r.on and r.event in at)]))
