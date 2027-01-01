"""Text lines, documented down to the byte (docs/flight_computer_bench.md says the same in words).

A line is: the word at its start and a separator (when there is a word), the columns joined by the separator, `*` and the check value (when there is one), the line end.
  numbers      plain decimals with a point and the digits of their column; no thousands separators, no exponent
  missing      a sensor without a new reading in this line repeats its last one ("hold") or leaves its cells empty ("empty"). Until a sensor's first reading its cells are empty, or
               `nan` where spaces separate the columns
  check value  over every byte before the `*`, without a `$` at the very start. "xor": all bytes XORed, two hexadecimal digits (as NMEA 0183). "crc16": CRC-16/CCITT-FALSE
               (polynomial 0x1021, start 0xFFFF, nothing reflected), four hexadecimal digits. Capital letters
  header       on request a first line `#` and the columns' names, without a check value"""

from __future__ import annotations

import math
from functools import reduce
from operator import xor

import numpy as np

from .settings import BITS, CHECKS, COLUMNS, ENDS, SEPARATORS, Text

__all__ = ["CHECKS", "check_value", "crc16", "encode", "header", "names", "Reader", "axes"]


def _crc_table() -> list[int]:
    out = []
    for i in range(256):
        c = i << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
        out.append(c)
    return out


CRC = _crc_table()


def crc16(data: bytes) -> int:
    c = 0xFFFF
    for b in data:
        c = ((c << 8) & 0xFFFF) ^ CRC[(c >> 8) ^ b]
    return c


def check_value(kind: str, body: bytes) -> str:
    if body.startswith(b"$"):
        body = body[1:]
    return f"{reduce(xor, body, 0):02X}" if kind == "xor" else f"{crc16(body):04X}" if kind == "crc16" else ""


# The board's axes from the rocket's (z to the nose), all of them turns without a mirror image: which rocket axis and sign each of the board's axes has.
TURNS = {"+z": ((0, 1), (1, 1), (2, 1)), "+x": ((2, 1), (0, 1), (1, 1)), "+y": ((1, 1), (2, 1), (0, 1)),
         "-z": ((0, 1), (1, -1), (2, -1)), "-x": ((2, -1), (0, 1), (1, -1)), "-y": ((0, 1), (2, -1), (1, 1))}


def axes(v: np.ndarray, nose: str) -> np.ndarray:
    """Vectors (n, 3) in the rocket's axes as a board sees them whose axis `nose` points to the nose."""
    return np.stack([v[:, i] * s for i, s in TURNS[nose]], axis=1)


def back(v: np.ndarray, nose: str) -> np.ndarray:
    out = np.empty_like(v)
    for k, (i, s) in enumerate(TURNS[nose]):
        out[:, i] = v[:, k] * s
    return out


def column_values(trace, key: str, nose: str, t0: float | None = None, line: int = 0) -> np.ndarray:
    """One column at every line, in SI. `t0`, `line`: the time and the number that the stream's clock and its lines count from, for a trace that goes on from another."""
    from .trace import pressure_altitude
    n = len(trace)
    if key == "clock":
        return trace.t - (trace.t[0] if t0 is None else t0)
    if key == "time":
        return np.array(trace.t)
    if key == "line":
        return np.arange(line, line + n, dtype=float)
    if key == "fresh":
        return trace.new.astype(float)
    sensor = COLUMNS[key][1]
    v = trace.values.get(sensor)
    if v is None:
        return np.full(n, math.nan)
    if sensor in ("accelerometer", "gyroscope"):
        return axes(v, nose)[:, "xyz".index(key[-1])]
    if key == "pressure":
        return v[:, 0]
    if key == "pressure_altitude":
        return pressure_altitude(v[:, 0])
    return v[:, ("latitude", "longitude", "gnss_altitude").index(key)]


def number(x: float, digits: int) -> str:
    s = f"{x:.{digits}f}"
    return s[1:] if s[0] == "-" and not s.strip("-0.") else s                     # no "-0.00"


def names(fmt: Text) -> list[str]:
    """The columns' names, as the header line and the example receiver write them: accel_z_m_s2, latitude_1e7_deg."""
    return [c.key + ("" if c.unit == "1" else "_" + c.unit.replace("/", "_").replace(" ", "_").replace("-", "")) for c in fmt.columns]


def header(fmt: Text) -> bytes:
    return ("#" + SEPARATORS[fmt.separator].join(names(fmt)) + ENDS[fmt.end]).encode("ascii")


def encode(trace, fmt: Text, t0: float | None = None, line: int = 0) -> list[bytes]:
    """One line per moment of the trace, without the header (`t0`, `line`: column_values)."""
    sep, end, cells = SEPARATORS[fmt.separator], ENDS[fmt.end], []
    nothing = "nan" if fmt.separator == "space" else ""
    for c in fmt.columns:
        sensor = COLUMNS[c.key][1]
        v = column_values(trace, c.key, fmt.nose_axis, t0, line) * COLUMNS[c.key][2][c.unit][0]
        show = np.isfinite(v)
        if fmt.missing == "empty" and sensor:
            show &= (trace.new & BITS[sensor]) != 0
        cells.append([number(x, c.digits) if s else nothing for x, s in zip(v.tolist(), show.tolist())])
    start = [fmt.prefix] if fmt.prefix else []
    out = []
    for row in zip(*cells):
        body = sep.join([*start, *row]).encode("ascii")
        out.append(body + (f"*{check_value(fmt.check, body)}" if fmt.check != "none" else "").encode("ascii") + end.encode("ascii"))
    return out


class Reader:
    """Reads such lines back (the practice computer's own ears): bytes in, one dict of SI values per good line out."""

    def __init__(self, fmt: Text):
        self.fmt, self.buffer, self.bad = fmt, b"", 0

    def feed(self, data: bytes) -> list[dict]:
        self.buffer += data
        *lines, self.buffer = self.buffer.split(b"\n")
        return [r for r in map(self.line, lines) if r is not None]

    def line(self, raw: bytes) -> dict | None:
        raw = raw.rstrip(b"\r")
        if not raw or raw.startswith(b"#"):
            return None
        if self.fmt.check != "none":
            raw, _, given = raw.rpartition(b"*")
            if given.decode("ascii", "replace") != check_value(self.fmt.check, raw):
                self.bad += 1
                return None
        cells = raw.decode("ascii", "replace").split(SEPARATORS[self.fmt.separator])
        if self.fmt.prefix and (cells.pop(0) if cells else "") != self.fmt.prefix or len(cells) != len(self.fmt.columns):
            self.bad += 1
            return None
        out = {}
        for c, x in zip(self.fmt.columns, cells):
            if x and x != "nan":
                out[c.key] = float(x) / COLUMNS[c.key][2][c.unit][0]
        return out
