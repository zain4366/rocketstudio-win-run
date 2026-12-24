"""FLT-22: hobby altimeter and tracker logs (RQ16, ADR-023 decision 11).

read(data, name="", mapping=None) -> Log. A log is a set of traces, each with its own time list, in SI:

  height_m (above the pad) · altitude_m (above sea level) · speed_m_s (vertical) · accel_axial_m_s2, accel_lateral_m_s2 (as the unit
  reads them) · pressure_pa · temperature_k · voltage_v · latitude_deg, longitude_deg, gps_altitude_m · gyro_*_rad_s

The makers' layouts were read from real files (validation/flight_ext/logs/sources.json): Altus Metrum, Eggtimer, Featherweight Raven,
Missile Works RRC3, PerfectFlite .pf2, CATS. A file is recognised by its header, or without a header by what its columns hold; where
that is not certain, NEEDS_MAPPING asks for the columns and nothing is guessed. Delimiter, decimal comma and text encoding are detected.
GPX and KML tracks give positions (track()); merge() joins a low-rate and a high-rate file of one flight.
Every malformed file ends in a LogError with a code; nothing else escapes.
"""

from __future__ import annotations

import hashlib
import math
import re
import statistics
from dataclasses import dataclass, field
from typing import Any, Mapping

MAX_BYTES = 50_000_000
MAX_ROWS = 2_000_000
MAX_COLUMNS = 256
PREVIEW_ROWS = 12
FT = 0.3048
G0 = 9.80665
MPH = 0.44704
SPIKE_M_S = 2000.0                    # a height that changes faster than this between two samples is a pressure spike, not the rocket
ATM = 101325.0
ALTUS_NONE = 2147483647.0             # AltosUI writes this where it has no value

# trace -> (label, unit shown, unit quantity of rocketstudio.units)
TRACES: dict[str, tuple[str, str]] = {
    "height_m": ("Height above the pad", "m"), "altitude_m": ("Altitude above sea level", "m"), "speed_m_s": ("Vertical speed", "m/s"),
    "accel_axial_m_s2": ("Axial acceleration", "m/s²"), "accel_lateral_m_s2": ("Lateral acceleration", "m/s²"),
    "pressure_pa": ("Pressure", "Pa"), "temperature_k": ("Temperature", "K"), "voltage_v": ("Battery voltage", "V"),
    "latitude_deg": ("Latitude", "°"), "longitude_deg": ("Longitude", "°"), "gps_altitude_m": ("GPS altitude", "m"),
    "gyro_roll_rad_s": ("Roll rate", "rad/s"), "gyro_pitch_rad_s": ("Pitch rate", "rad/s"), "gyro_yaw_rad_s": ("Yaw rate", "rad/s"),
}
# the units a mapped column may be given in: unit -> (factor, offset) to SI
UNITS: dict[str, dict[str, tuple[float, float]]] = {
    "time": {"s": (1.0, 0.0), "ms": (1e-3, 0.0), "min": (60.0, 0.0)},
    "length": {"m": (1.0, 0.0), "ft": (FT, 0.0)},
    "speed": {"m/s": (1.0, 0.0), "ft/s": (FT, 0.0), "mph": (MPH, 0.0), "km/h": (1.0 / 3.6, 0.0)},
    "accel": {"m/s²": (1.0, 0.0), "g": (G0, 0.0), "ft/s²": (FT, 0.0)},
    "pressure": {"Pa": (1.0, 0.0), "hPa": (100.0, 0.0), "mbar": (100.0, 0.0), "atm": (ATM, 0.0), "kPa": (1000.0, 0.0)},
    "temperature": {"K": (1.0, 0.0), "°C": (1.0, 273.15), "°F": (5.0 / 9.0, 273.15 - 160.0 / 9.0)},
    "voltage": {"V": (1.0, 0.0)}, "angle": {"°": (1.0, 0.0)}, "rate": {"rad/s": (1.0, 0.0), "°/s": (math.pi / 180.0, 0.0)},
}
KIND = {"height_m": "length", "altitude_m": "length", "gps_altitude_m": "length", "speed_m_s": "speed", "accel_axial_m_s2": "accel",
        "accel_lateral_m_s2": "accel", "pressure_pa": "pressure", "temperature_k": "temperature", "voltage_v": "voltage",
        "latitude_deg": "angle", "longitude_deg": "angle", "gyro_roll_rad_s": "rate", "gyro_pitch_rad_s": "rate", "gyro_yaw_rad_s": "rate"}


class LogError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", preview: dict | None = None):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.preview = code, message, why, fix, field, preview

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


@dataclass
class Log:
    maker: str
    format: str
    traces: dict[str, dict[str, list[float]]]          # name -> {"t": [...], "v": [...]}
    events: list[dict] = field(default_factory=list)
    stated: dict[str, float] = field(default_factory=dict)
    rows_in_file: int = 0
    rows_read: int = 0
    mapping: str = "automatic"
    notes: list[str] = field(default_factory=list)
    sha256: str = ""

    def digest(self) -> str:
        """SHA-256 over every trace's exact numbers (float.hex), for 'identical bit for bit'."""
        h = hashlib.sha256()
        for k in sorted(self.traces):
            tr = self.traces[k]
            h.update(f"{k}:{len(tr['t'])}\n".encode())
            for a in ("t", "v"):
                h.update("\n".join(float(x).hex() for x in tr[a]).encode())
        return h.hexdigest()

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        h = self.traces.get("height_m")
        if h and h["v"]:
            bad = spikes(h)
            i = max((k for k in range(len(h["v"])) if k not in bad), key=h["v"].__getitem__)
            out["max_height_m"], out["t_max_height_s"], out["height_spikes"] = h["v"][i], h["t"][i], len(bad)
        v = self.traces.get("speed_m_s")
        if v and v["v"]:
            out["max_speed_m_s"] = max(v["v"])
        ts = [t for tr in self.traces.values() for t in (tr["t"][0], tr["t"][-1]) if tr["t"]]
        if ts:
            out["t_first_s"], out["t_last_s"] = min(ts), max(ts)
        out.update({f"stated_{k}": x for k, x in self.stated.items()})
        return out

    def as_dict(self) -> dict[str, Any]:
        return {"maker": self.maker, "format": self.format, "traces": self.traces, "events": self.events, "summary": self.summary(),
                "rows_in_file": self.rows_in_file, "rows_read": self.rows_read, "mapping": self.mapping, "notes": self.notes, "sha256": self.sha256}


def spikes(tr: Mapping[str, list[float]]) -> set[int]:
    """Samples of a height trace that no rocket could have reached from the last good sample (an ejection charge's pressure pulse in the
    altimeter bay does this). They stay in the trace; the highest point is not taken from them. A new level that lasts longer than a second
    is accepted, so a gap in the file is no spike."""
    t, v, out, good = tr["t"], tr["v"], set(), 0
    step = _step(t) or 0.05
    for i in range(1, len(t)):
        if abs(v[i] - v[good]) > SPIKE_M_S * max(t[i] - t[good], step) and t[i] - t[good] <= 1.0:
            out.add(i)
        else:
            good = i
    return out


# --------------------------------------------------------------------------------------------- text, cells

def decode(data: bytes | str) -> str:
    if isinstance(data, str):
        text = data
        if len(text) > MAX_BYTES:
            raise LogError("FILE_TOO_LARGE", f"the file is larger than {MAX_BYTES // 1_000_000} MB", field="file")
    else:
        raw = bytes(data)
        if len(raw) > MAX_BYTES:
            raise LogError("FILE_TOO_LARGE", f"the file is larger than {MAX_BYTES // 1_000_000} MB", field="file")
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            enc = "utf-16"
        elif len(raw) >= 4 and raw[1:2] == b"\x00" and raw[3:4] == b"\x00":
            enc = "utf-16-le"
        elif b"\x00" in raw[:65536]:
            raise LogError("NOT_TEXT", "the file is not text", why="it is the altimeter's own binary file or another kind of file",
                           fix="in the altimeter's program, export the flight as CSV or text", field="file")
        else:
            enc = "utf-8-sig"
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
    text = text.lstrip("\ufeff")
    if "\x00" in text:
        raise LogError("NOT_TEXT", "the file is not text", fix="export the flight as CSV or text", field="file")
    if not text.strip():
        raise LogError("EMPTY", "the file is empty", field="file")
    return text


_NUM = re.compile(r"^[+-]?(\d+([.]\d*)?|[.]\d+)([eE][+-]?\d+)?$")


def number(cell: str, decimal: str = ".") -> float | None:
    """The cell's number, or None when it holds none ('', '-', 'NaN')."""
    s = cell.strip().strip('"').strip()
    if decimal == ",":
        if "." in s:
            return None
        s = s.replace(",", ".")
    if not _NUM.match(s):
        return None
    v = float(s)
    return v if math.isfinite(v) else None


def _split(line: str, delim: str) -> list[str]:
    if '"' not in line:
        return [c.strip() for c in line.split(delim)]
    out, cur, q = [], [], False
    for ch in line:
        if ch == '"':
            q = not q
        elif ch == delim and not q:
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur).strip())
    return out


@dataclass
class Table:
    delim: str
    decimal: str
    head: list[str]                   # every line before the first data row
    header: list[str]                 # the column names (from the last head line that has any), [] without one
    rows: list[list[str]]             # data rows, blank ones left out
    used: set[int] = field(default_factory=set)       # rows that gave at least one value
    resorted: bool = False                             # the file's rows were not in time order

    def trace(self, t: list[float | None], v: list[float | None], factor: float = 1.0, offset: float = 0.0, none: float | None = None) -> dict | None:
        """The rows where both the time and the value are given, in time order (equal times keep the file's order)."""
        rows = [(a, i, b) for i, (a, b) in enumerate(zip(t, v)) if a is not None and b is not None and b != none]
        self.used.update(i for _, i, _ in rows)
        if any(q[0] < p[0] for p, q in zip(rows, rows[1:])):
            rows.sort(key=lambda x: (x[0], x[1]))
            self.resorted = True
        return {"t": [a for a, _, _ in rows], "v": [b * factor + offset for _, _, b in rows]} if len(rows) >= 2 else None


def _strip_header(line: str, delim: str) -> list[str]:
    s = line.strip().lstrip("#").strip()
    m = re.match(r"^[Dd]ata:?\s*[;,\t]?\s*\((.*)\)\s*[;,\t]*$", s)                 # PerfectFlite: Data: (Time, Altitude, ...)
    if m:
        s = m.group(1)
        delim = next((d for d in (delim, ",", ";", "\t") if d in s), delim)
    return [c.strip().strip('"') for c in _split(s, delim)]


def table(text: str) -> Table:
    lines = [ln.rstrip("\r") for ln in text.splitlines()]
    body = [ln for ln in lines if ln.strip()]
    tail = body[max(0, len(body) // 4):][:400] or body
    best = None
    for delim in ("\t", ";", ","):
        counts = [len(_split(ln, delim)) for ln in tail]
        n = max(set(counts), key=counts.count)
        if n < 2 or n > MAX_COLUMNS:
            continue
        cells = [c for ln in tail[:80] for c in _split(ln, delim)]
        good = max(sum(number(c, d) is not None or not c for c in cells) for d in (".", ","))
        score = (counts.count(n) / len(counts) > 0.9, good / max(1, len(cells)) > 0.4, delim != ",", n)
        if best is None or score > best[0]:
            best = (score, delim)
    if best is None or not best[0][0]:
        raise LogError("NO_COLUMNS", "no columns found in this file", why="the lines do not split evenly at commas, semicolons or tabs",
                       fix="export the flight as CSV or text", field="file")
    delim = best[1]
    cells = [c for ln in tail for c in _split(ln, delim)]               # with a comma delimiter, only a quoted cell can hold a comma
    commas = sum(bool(re.fullmatch(r"[+-]?\d*,\d+([eE][+-]?\d+)?", c)) for c in cells)
    dots = sum(bool(re.fullmatch(r"[+-]?\d*\.\d+([eE][+-]?\d+)?", c)) for c in cells)
    decimal = "," if commas > dots else "."
    first = None
    for i, ln in enumerate(body):
        c = _split(ln, delim)
        nums = sum(number(x, decimal) is not None for x in c)
        if len(c) >= 2 and number(c[0], decimal) is not None and nums >= 2 and not ln.lstrip().startswith("#"):
            first = i
            break
    if first is None:
        raise LogError("NO_ROWS", "no rows of numbers found in this file", field="file")
    head, rows = body[:first], []
    for ln in body[first:]:
        c = _split(ln, delim)
        if any(c):
            rows.append(c)
    if len(rows) > MAX_ROWS:
        raise LogError("FILE_TOO_LARGE", f"more than {MAX_ROWS} rows", field="file")
    header: list[str] = []
    if head:
        h = _strip_header(head[-1], delim)
        if len(h) >= 2 and sum(bool(re.search(r"[A-Za-z]", x)) for x in h) >= 0.6 * len([x for x in h if x]):
            header = h
    return Table(delim, decimal, head, header, rows)


# --------------------------------------------------------------------------------------------- traces

def _column(tb: Table, i: int) -> list[float | None]:
    d = tb.decimal
    return [number(r[i], d) if i < len(r) else None for r in tb.rows]


def _put(traces: dict, name: str, tr: dict | None) -> None:
    if tr is not None:
        traces[name] = tr


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _step(t: list[float | None]) -> float:
    x = [a for a in t[:400] if a is not None]
    d = [b - a for a, b in zip(x, x[1:]) if b > a]
    return statistics.median(d) if d else 0.0


ALTUS_STATES = {"startup", "idle", "pad", "boost", "fast", "coast", "drogue", "main", "landed", "invalid", "test", "stateless"}
_ALTUS_FRONT = {"accel_axial_m_s2": (7, 1.0, 0.0), "pressure_pa": (8, 1.0, 0.0), "altitude_m": (9, 1.0, 0.0), "height_m": (10, 1.0, 0.0),
                "speed_m_s": (11, 1.0, 0.0), "temperature_k": (12, 1.0, 273.15), "voltage_v": (15, 1.0, 0.0)}
_ALTUS_GPS_FROM_END = {"latitude_deg": 48, "longitude_deg": 47, "gps_altitude_m": 46}       # 51 columns from 'connected' to 'sat32'


def _altus_ok(tb: Table) -> bool:
    if len(tb.header) >= 16 and {"serial", "flight", "statename"} <= {_norm(x) for x in tb.header}:
        return True
    sample = tb.rows[:50]
    return all(len(r) >= 16 for r in sample) and all(r[6].strip().lower() in ALTUS_STATES for r in sample) and all(
        (number(r[0], tb.decimal) or 0) in range(1, 20) for r in sample)


def _altus(tb: Table) -> Log:
    n = statistics.mode(len(r) for r in tb.rows)
    names = [_norm(x) for x in tb.header]
    front, t_col, state, notes = dict(_ALTUS_FRONT), 4, 6, []
    if names and "call" not in names:                                    # older AltosUI files have no call sign column
        front = {k: (i - 1, a, b) for k, (i, a, b) in front.items()}
        t_col, state = 3, 5
    if names and len(names) != n:
        notes.append(f"This file names {len(names)} columns but holds {n}: columns were read by their place, not by their name.")
    t = _column(tb, t_col)
    tr: dict = {}
    for k, (i, a, b) in front.items():
        if i < n:
            _put(tr, k, tb.trace(t, _column(tb, i), a, b, ALTUS_NONE))
    if n >= 16 + 51:
        for k, e in _ALTUS_GPS_FROM_END.items():
            _put(tr, k, tb.trace(t, _column(tb, n - e), none=ALTUS_NONE))
    # the 82-column layout (TeleMega) has a rate gyro after the three accelerometer axes; AltosUI once wrote only 75 names over it
    if n == 82 and (not names or "call" in names):
        for k, i in (("gyro_roll_rad_s", 19), ("gyro_pitch_rad_s", 20), ("gyro_yaw_rad_s", 21)):
            _put(tr, k, tb.trace(t, _column(tb, i), math.pi / 180.0, 0.0, ALTUS_NONE))
    events, last = [], None
    for r, a in zip(tb.rows, t):
        s = r[state].strip().lower() if state < len(r) else ""
        if s != last and a is not None:
            events.append({"t_s": a, "name": s})
            last = s
    return Log("Altus Metrum", "AltosUI CSV", tr, events, notes=notes)


def _eggtimer_ok(tb: Table) -> bool:
    names = [_norm(x) for x in tb.header]
    if names:
        return names[0].startswith("t") and "alt" in names and any(x in names for x in ("veloc", "fveloc", "vraw"))
    n = statistics.mode(len(r) for r in tb.rows)
    if n != 11:
        return False
    t = _column(tb, 0)[:400]
    s = _step(t)
    flags = [number(r[i], tb.decimal) for r in tb.rows for i in range(5, 11) if len(r) == 11]
    return s > 0 and all(x is not None for x in flags) and sum(x != 0 for x in flags) < 0.2 * len(flags) and flags != []


def _eggtimer(tb: Table) -> Log:
    names = [_norm(x) for x in tb.header] or ["t", "alt", "veloc", "filtalt", "fveloc", "lda", "lowv", "apogee", "no", "drogue", "main"]
    find = lambda *a: next((names.index(x) for x in a if x in names), None)
    t = _column(tb, 0)
    ms = _step(t) >= 5.0                                                  # the TRS counts milliseconds, the Quantum seconds
    t = [None if x is None else x * 1e-3 for x in t] if ms else t
    tr: dict = {}
    alt, falt, vel = find("alt"), find("filtalt", "falt"), find("fveloc", "vfilt", "veloc", "vraw")
    _put(tr, "height_m", tb.trace(t, _column(tb, alt), FT))
    if vel is not None:
        _put(tr, "speed_m_s", tb.trace(t, _column(tb, vel), FT))
    events, stated = [], {}
    for key, col in (("low-speed detect", "lowv"), ("launch detect", "lda"), ("apogee", "apogee"), ("nose over", "no"), ("drogue", "drogue"), ("main", "main")):
        i = find(col)
        if i is None:
            continue
        for a, x in zip(t, _column(tb, i)):
            if a is not None and x:
                events.append({"t_s": a, "name": key})
                if key == "apogee":
                    stated["apogee_m"] = x * FT
                break
    notes = ["Height is the unfiltered barometric height; speed is the unit's filtered speed."] if falt is not None else []
    v, h = tr.get("speed_m_s"), tr.get("height_m")
    if v and h and max(abs(x) for x in v["v"]) > 3000.0:
        notes.append("The speeds in this file are not believable: its decimal points were probably lost when it was saved.")
    return Log("Eggtimer", "Eggtimer CSV", tr, sorted(events, key=lambda e: e["t_s"]), stated, notes=notes)


_BITS = re.compile(r"^b[01]{2,8}$")
RAVEN_ALL = ("axial accel (gs)", "baro (atm)", "current draw (a)", "lateral accel (gs)", "temperature (f)", "velocity (accel-ft/sec)",
             "volts battery (v)", "volts pyro 3rd (v)", "volts pyro 4th (v)", "volts pyro apogee (v)", "volts pyro main (v)", "altitude (accel-ft)",
             "altitude (baro-ft-agl)", "altitude (baro-ft-asl)", "velocity (accel-ft/sec) 2", "velocity (accel-mph)")
_RAVEN_TRACE = {"axial accel (gs)": ("accel_axial_m_s2", G0, 0.0), "lateral accel (gs)": ("accel_lateral_m_s2", G0, 0.0), "baro (atm)": ("pressure_pa", ATM, 0.0),
                "temperature (f)": ("temperature_k", 5.0 / 9.0, 273.15 - 160.0 / 9.0), "velocity (accel-ft/sec)": ("speed_m_s", FT, 0.0),
                "volts battery (v)": ("voltage_v", 1.0, 0.0), "altitude (baro-ft-agl)": ("height_m", FT, 0.0), "altitude (ft-agl)": ("height_m", FT, 0.0),
                "altitude (baro-ft-asl)": ("altitude_m", FT, 0.0), "altitude (ft-asl)": ("altitude_m", FT, 0.0)}


def _raven_ok(tb: Table) -> bool:
    r = tb.rows[0]
    return len(r) >= 3 and len(r) // 3 >= 1 and all(_BITS.match(r[i]) for i in range(2, len(r) - len(r) % 3, 3)) and len(r) % 3 in (0, 1)


def _raven(tb: Table) -> Log:
    n = len(tb.rows[0]) // 3
    if tb.header:
        chans = [tb.header[3 * k + 1].strip().strip("[]").lower() if 3 * k + 1 < len(tb.header) else "" for k in range(n)]
    elif n == len(RAVEN_ALL):
        chans = list(RAVEN_ALL)
    else:
        raise LogError("NEEDS_MAPPING", f"this looks like a Raven file with {n} channels, but nothing says which they are",
                       fix="choose what each column holds", field="mapping", preview=_preview(tb))
    tr: dict = {}
    for k, c in enumerate(chans):
        m = _RAVEN_TRACE.get(c)
        if m and m[0] not in tr:
            _put(tr, m[0], tb.trace(_column(tb, 3 * k), _column(tb, 3 * k + 1), m[1], m[2]))
    events, prev = [], None
    for r in tb.rows:
        if len(r) > 2 and _BITS.match(r[2]):
            t = number(r[0], tb.decimal)
            for i, ch in enumerate(r[2][1:]):
                if prev and ch == "1" and i < len(prev) and prev[i] == "0" and t is not None:
                    events.append({"t_s": t, "name": f"event bit {i + 1}"})
            prev = r[2][1:]
    return Log("Featherweight", "Raven export", tr, events)


def _rrc3_ok(tb: Table) -> bool:
    names = [_norm(x) for x in tb.header if x]
    if names:
        return names[:5] == ["time", "altitude", "pressure", "velocity", "temperature"] and "events" in names
    s = [r for r in tb.rows[:200] if len(r) >= 7]
    if not s or statistics.mode(len(r) for r in tb.rows) not in (7, 8):
        return False
    p = [number(r[2], tb.decimal) for r in s]
    return all(x is not None and 100.0 < x < 1200.0 for x in p) and all(number(r[5], tb.decimal) is None and r[5] for r in s)


def _isa_height(p: float) -> float:
    return 44330.77 * (1.0 - (p / 1013.25) ** 0.190263)                   # US 1976, below 11 km, p in hPa


def _rrc3(tb: Table) -> Log:
    t, alt, p = _column(tb, 0), _column(tb, 1), _column(tb, 2)
    ok = [(a, _isa_height(q)) for a, q in zip(alt, p) if a is not None and q is not None and q > 0]
    ratios = [(a - ok[0][0]) / (z - ok[0][1]) for a, z in ok if z - ok[0][1] > 30.0]        # the median, so that a pressure spike decides nothing
    ratio = statistics.median(ratios) if ratios else math.nan
    if not (0.7 < ratio < 1.4 or 2.3 < ratio < 4.6):
        raise LogError("UNITS_UNCLEAR", "the heights fit neither metres nor feet when compared with the pressures",
                       fix="choose the columns and units yourself", field="mapping", preview=_preview(tb))
    metric = ratio < 1.4
    f = 1.0 if metric else FT
    tr: dict = {}
    _put(tr, "height_m", tb.trace(t, alt, f))
    _put(tr, "speed_m_s", tb.trace(t, _column(tb, 3), f))
    _put(tr, "pressure_pa", tb.trace(t, p, 100.0))
    a, b = (1.0, 273.15) if metric else (5.0 / 9.0, 273.15 - 160.0 / 9.0)
    _put(tr, "temperature_k", tb.trace(t, _column(tb, 4), a, b))
    _put(tr, "voltage_v", tb.trace(t, _column(tb, 6)))
    events, seen = [], set()
    for r, x in zip(tb.rows, t):
        e = next((c for c in r[4:] if c and c != "-" and number(c, tb.decimal) is None), "")
        if x is not None and e and e not in seen:
            seen.add(e)
            events.append({"t_s": x, "name": e.lower()})
    events.sort(key=lambda e: e["t_s"])
    return Log("Missile Works", "RRC3 mDACS export", tr, events,
               notes=[f"The file does not state its units: {'metric' if metric else 'US'} units follow from its heights and pressures."])


def _pf2_ok(tb: Table) -> bool:
    if any("perfectflite" in ln.lower() for ln in tb.head):
        return True
    names = [_norm(x) for x in tb.header]
    if names:
        return names[:3] == ["time", "altitude", "velocity"] and len(names) == 5 and names[3].startswith("temperature") and names[4].startswith("volt")
    s = [r for r in tb.rows[:400] if len(r) == 5]
    if len(s) < min(20, len(tb.rows)) or statistics.mode(len(r) for r in tb.rows) != 5:
        return False
    c = [[number(r[i], tb.decimal) for r in s] for i in range(5)]
    if any(x is None for col in c for x in col):
        return False
    whole = all(float(x).is_integer() for col in c[1:3] for x in col)
    return whole and abs(_step(c[0]) - 0.05) < 1e-6 and all(1.5 <= x <= 20.0 for x in c[4])


def _pf2(tb: Table) -> Log:
    t = _column(tb, 0)
    tr: dict = {}
    _put(tr, "height_m", tb.trace(t, _column(tb, 1), FT))
    _put(tr, "speed_m_s", tb.trace(t, _column(tb, 2), FT))
    _put(tr, "temperature_k", tb.trace(t, _column(tb, 3), 5.0 / 9.0, 273.15 - 160.0 / 9.0))
    _put(tr, "voltage_v", tb.trace(t, _column(tb, 4)))
    text, stated, events = "\n".join(tb.head), {}, []
    m = re.search(r"Apogee:\s*([\d.,]+)\s*'", text)
    if m and (x := number(m.group(1), tb.decimal)) is not None:
        stated["apogee_m"] = x * FT
    for key in ("Drogue", "Main"):
        m = re.search(key + r" At:\s*([\d.,]+)\s*Sec", text)
        if m and (x := number(m.group(1), tb.decimal)) is not None:
            events.append({"t_s": x, "name": key.lower()})
    return Log("PerfectFlite", "PerfectFlite data file", tr, events, stated)


def _cats_ok(tb: Table) -> bool:
    names = {_norm(x) for x in tb.header}
    return "ts" in names and bool(names & {"filteredaltitudeagl", "height"})


def _cats(tb: Table) -> Log:
    names = [_norm(x) for x in tb.header]
    t = _column(tb, names.index("ts"))
    tr: dict = {}
    for k, cands in (("height_m", ("filteredaltitudeagl", "height")), ("speed_m_s", ("velocity",)), ("accel_axial_m_s2", ("filteredacceleration", "acceleration"))):
        i = next((names.index(c) for c in cands if c in names), None)
        if i is not None:
            _put(tr, k, tb.trace(t, _column(tb, i)))
    return Log("CATS", "CATS configurator CSV", tr)


FORMATS = (("Altus Metrum", _altus_ok, _altus), ("Featherweight", _raven_ok, _raven), ("Eggtimer", _eggtimer_ok, _eggtimer),
           ("Missile Works", _rrc3_ok, _rrc3), ("PerfectFlite", _pf2_ok, _pf2), ("CATS", _cats_ok, _cats))


# --------------------------------------------------------------------------------------------- mapping by hand

_GUESS = (("latitude_deg", r"\blat"), ("longitude_deg", r"\blon|\blng"), ("gps_altitude_m", r"gps.*alt|gnss.*alt"),
          ("altitude_m", r"alt.*(asl|msl)|asl|msl"), ("height_m", r"alt|height|\bz\b"), ("speed_m_s", r"vel|speed|\bvz?\b"),
          ("accel_lateral_m_s2", r"lateral.*acc|acc.*lateral"), ("accel_axial_m_s2", r"acc|\ba\b"), ("pressure_pa", r"press|baro"),
          ("temperature_k", r"temp"), ("voltage_v", r"volt|batt"))
_UNIT_WORDS = (("ft/s²", r"ft/s(ec)?(\^?2|²)"), ("m/s²", r"m/s(\^?2|²)"), ("ft/s", r"ft/s|fps"), ("m/s", r"m/s"), ("mph", r"mph"), ("ms", r"\bms\b|msec"),
               ("ft", r"\bft\b|feet|foot"), ("m", r"\bm\b|met(er|re)s?"), ("g", r"\bgs?\b"), ("hPa", r"hpa"), ("mbar", r"mbar"), ("kPa", r"kpa"), ("Pa", r"\bpa\b"),
               ("atm", r"\batm\b"), ("°C", r"°c|\bc\b|degc"), ("°F", r"°f|\bf\b|degf"), ("K", r"\bk\b"), ("V", r"\bv\b|volt"), ("s", r"\bs\b|sec"))


def _preview(tb: Table) -> dict[str, Any]:
    n = min(MAX_COLUMNS, max(len(r) for r in tb.rows[:200]))
    names = [(tb.header[i] if i < len(tb.header) and tb.header[i] else f"Column {i + 1}") for i in range(n)]
    cols, taken = [], set()
    for i, nm in enumerate(names):
        low = nm.lower() if tb.header else ""
        q = "time" if (i == 0 and (not low or re.search(r"\bt(s|ime)?\b|time", low))) or re.search(r"^t(s|ime)?\b|^time", low) and "time" not in taken else next(
            (k for k, pat in _GUESS if low and k not in taken and re.search(pat, low)), None)
        kind = "time" if q == "time" else KIND.get(q or "", "")
        unit = next((u for u, pat in _UNIT_WORDS if u in UNITS.get(kind, {}) and re.search(pat, low)), None)
        if q:
            taken.add(q)
        cols.append({"index": i, "name": nm, "quantity": q, "unit": unit})
    return {"delimiter": tb.delim, "decimal": tb.decimal, "columns": cols, "rows": [r[:n] for r in tb.rows[:PREVIEW_ROWS]], "row_count": len(tb.rows),
            "quantities": {"time": "Time", **{k: v[0] for k, v in TRACES.items()}}, "units": {k: list(UNITS[KIND.get(k, "time")]) for k in ("time", *TRACES)}}


def _mapped(tb: Table, mapping: Mapping[str, Any]) -> Log:
    """mapping = {"columns": [{"index", "quantity", "unit", "time": index of its own time column (optional)}], "maker": ...}"""
    cols = mapping.get("columns")
    if not isinstance(cols, list) or not all(isinstance(c, Mapping) for c in cols):
        raise LogError("BAD_MAPPING", "the mapping must list the columns", field="mapping")
    n = max(len(r) for r in tb.rows[:200])
    times: dict[int, list] = {}
    default = None
    for c in cols:
        if c.get("quantity") == "time":
            i, unit = c.get("index"), c.get("unit") or "s"
            if not isinstance(i, int) or not 0 <= i < n or unit not in UNITS["time"]:
                raise LogError("BAD_MAPPING", "the time column or its unit is not valid", field="mapping")
            f = UNITS["time"][unit][0]
            times[i] = [None if x is None else x * f for x in _column(tb, i)] if f != 1.0 else _column(tb, i)
            default = i if default is None else default
    if default is None:
        raise LogError("BAD_MAPPING", "choose which column is the time", field="mapping")
    tr: dict = {}
    for c in cols:
        q = c.get("quantity")
        if q in (None, "", "time"):
            continue
        if q not in TRACES or q in tr:
            raise LogError("BAD_MAPPING", f"{str(q)[:40]!r} is not a quantity, or is chosen twice", field="mapping")
        i, unit, ti = c.get("index"), c.get("unit"), c.get("time", default)
        if not isinstance(i, int) or not 0 <= i < n or ti not in times:
            raise LogError("BAD_MAPPING", f"{TRACES[q][0]}: its column or its time column is not valid", field="mapping")
        if unit not in UNITS[KIND[q]]:
            raise LogError("BAD_MAPPING", f"{TRACES[q][0]}: choose its unit", fix="one of " + ", ".join(UNITS[KIND[q]]), field="mapping")
        a, b = UNITS[KIND[q]][unit]
        _put(tr, q, tb.trace(times[ti], _column(tb, i), a, b))
    maker = str(mapping.get("maker") or "")[:40] or "Unknown maker"
    return Log(maker, "columns chosen by hand", tr, mapping="by hand")


def _as_bytes(data: bytes | str) -> bytes:
    return data.encode("utf-8") if isinstance(data, str) else bytes(data)


def preview(data: bytes | str) -> dict[str, Any]:
    """What the import wizard shows first: the recognised maker (or None) and the columns with a proposed mapping."""
    tb = table(decode(data))
    maker = next((m for m, ok, _ in FORMATS if _safe(ok, tb)), None)
    return {**_preview(tb), "maker": maker}


def _safe(ok, tb: Table) -> bool:
    try:
        return bool(ok(tb))
    except (IndexError, ValueError, statistics.StatisticsError):
        return False


def read(data: bytes | str, name: str = "", mapping: Mapping[str, Any] | None = None) -> Log:
    tb = table(decode(data))
    try:
        if mapping is not None:
            log = _mapped(tb, mapping)
        else:
            fn = next((f for _, ok, f in FORMATS if _safe(ok, tb)), None)
            if fn is None:
                raise LogError("NEEDS_MAPPING", "the altimeter was not recognised", why="the column names match none of the known makers" if tb.header else
                               "the file has no column names", fix="choose what each column holds", field="mapping", preview=_preview(tb))
            log = fn(tb)
    except (IndexError, ValueError, statistics.StatisticsError) as exc:
        raise LogError("BAD_FILE", "the file could not be read as an altimeter log", why=str(exc)[:160], fix="choose the columns yourself",
                       field="file", preview=_preview(tb)) from None
    if not log.traces:
        raise LogError("NO_TRACES", "no usable trace found in this file", fix="choose the columns yourself", field="mapping", preview=_preview(tb))
    log.rows_in_file = len(tb.rows)
    log.rows_read = len(tb.used)
    if tb.resorted:
        log.notes.append("The rows of this file are not in time order; they were sorted by their time.")
    if log.rows_read < log.rows_in_file:
        log.notes.append(f"{log.rows_in_file - log.rows_read} of {log.rows_in_file} rows gave no value for any trace.")
    log.sha256 = hashlib.sha256(_as_bytes(data)).hexdigest()
    n = log.summary().get("height_spikes")
    if n:
        log.notes.append(f"{n} height {'sample jumps' if n == 1 else 'samples jump'} faster than any rocket moves, as a pressure pulse from an ejection charge does. "
                         "They are kept in the trace but not used for the highest point.")
    return log


# --------------------------------------------------------------------------------------------- paired files

def _interp(tr: dict, t: float) -> float | None:
    from bisect import bisect_right
    ts = tr["t"]
    if t < ts[0] or t > ts[-1]:
        return None
    i = min(max(bisect_right(ts, t), 1), len(ts) - 1)
    a, b = ts[i - 1], ts[i]
    return tr["v"][i] if b == a else tr["v"][i - 1] + (tr["v"][i] - tr["v"][i - 1]) * (t - a) / (b - a)


def shift(ref: dict, other: dict, span_s: float = 5.0) -> tuple[float, float]:
    """(seconds to add to `other`'s times, rms left) that puts `other` on `ref`: least squares over a coarse grid, then refined."""
    step = max(1e-3, min(_step(ref["t"]), _step(other["t"])) or 1e-3)
    n = min(1500, len(ref["t"]))
    pick = [int(i * (len(ref["t"]) - 1) / max(1, n - 1)) for i in range(n)]
    pts = [(ref["t"][i], ref["v"][i]) for i in pick]

    def cost(dt: float) -> float:
        s, k = 0.0, 0
        for t, v in pts:
            o = _interp(other, t - dt)
            if o is not None:
                s += (o - v) ** 2
                k += 1
        return s / k if k >= max(10, 0.3 * len(pts)) else math.inf

    lo, hi, d = -span_s, span_s, max(step, 2.0 * span_s / 400.0)
    best = 0.0
    while True:
        m = int(round((hi - lo) / d))
        best = min((lo + i * d for i in range(m + 1)), key=lambda x: (cost(x), abs(x)))
        if d <= step / 20.0:
            break
        lo, hi, d = best - 2.0 * d, best + 2.0 * d, d / 5.0
    c = cost(best)
    if not math.isfinite(c):
        raise LogError("NO_OVERLAP", "the two files do not overlap in time", field="files")
    return best, math.sqrt(c)


def merge(low: Log, high: Log, offset_s: float | None = None) -> tuple[Log, dict[str, Any]]:
    """One log from a slow and a fast file of the same flight. The slow file keeps its clock; the offset is found from a trace both have,
    unless it is given. A trace in both files is taken from the fast one; the slow one's copy stays as '<name> (slow)'."""
    both = [k for k in ("accel_axial_m_s2", "height_m", "speed_m_s", "pressure_pa") if k in low.traces and k in high.traces]
    rms = None
    if offset_s is None:
        if not both:
            raise LogError("NO_COMMON_TRACE", "the two files share no trace to line them up with", fix="enter the time offset", field="offset")
        offset_s, rms = shift(low.traces[both[0]], high.traces[both[0]])
    tr = {k: {"t": list(v["t"]), "v": list(v["v"])} for k, v in low.traces.items()}
    for k, v in high.traces.items():
        if k in tr:
            tr[f"{k} (slow)"] = tr[k]
        tr[k] = {"t": [t + offset_s for t in v["t"]], "v": list(v["v"])}
    log = Log(high.maker if high.maker == low.maker else f"{low.maker} + {high.maker}", "two files merged", tr, sorted(low.events + [{**e, "t_s": e["t_s"] + offset_s} for e in high.events], key=lambda e: e["t_s"]),
              {**high.stated, **low.stated}, low.rows_in_file + high.rows_in_file, low.rows_read + high.rows_read, low.mapping, low.notes + high.notes)
    return log, {"offset_s": offset_s, "from_trace": both[0] if rms is not None else None, "rms": rms, "rows_low": low.rows_read, "rows_high": high.rows_read}


# --------------------------------------------------------------------------------------------- tracker tracks

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def track(data: bytes | str) -> dict[str, Any]:
    """GPX (trkpt, wpt) or KML (gx:Track, LineString, Point): {"format", "points": [{lat, lon, alt_m, t_s}], "landing": {...}}. t_s counts
    from the first timed point. A document type or entity declaration is refused."""
    import xml.etree.ElementTree as ET
    from datetime import datetime
    text = decode(data)
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.I):
        raise LogError("XML_REFUSED", "the file declares its own document type", why="such declarations can make a small file expand without end", field="file")
    try:
        root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text))
    except ET.ParseError as exc:
        raise LogError("BAD_XML", "the file is not well-formed GPX or KML", why=str(exc)[:160], field="file") from None
    pts: list[dict] = []

    def add(lat, lon, alt, when) -> None:
        la, lo = number(str(lat or "")), number(str(lon or ""))
        if la is None or lo is None or not (abs(la) <= 90.0 and abs(lo) <= 180.0):
            raise LogError("BAD_TRACK", "a point has no valid latitude and longitude", field="file")
        t = None
        if when:
            try:
                t = datetime.fromisoformat(when.strip().replace("Z", "+00:00")).timestamp()
            except (ValueError, OverflowError, OSError):
                t = None
        pts.append({"lat": la, "lon": lo, "alt_m": number(str(alt or "")), "t": t})

    kind = _local(root.tag).lower()
    if kind == "gpx":
        nodes = [e for e in root.iter() if _local(e.tag) == "trkpt"] or [e for e in root.iter() if _local(e.tag) in ("rtept", "wpt")]
        for e in nodes:
            sub = {_local(c.tag): (c.text or "") for c in e}
            add(e.get("lat"), e.get("lon"), sub.get("ele"), sub.get("time"))
    elif kind == "kml":
        for e in root.iter():
            if _local(e.tag) == "Track":
                when = [c.text or "" for c in e if _local(c.tag) == "when"]
                coord = [(c.text or "").split() for c in e if _local(c.tag) == "coord"]
                for i, c in enumerate(coord):
                    if len(c) >= 2:
                        add(c[1], c[0], c[2] if len(c) > 2 else None, when[i] if i < len(when) else None)
        if not pts:
            lines = [e for e in root.iter() if _local(e.tag) == "LineString"] or [e for e in root.iter() if _local(e.tag) == "Point"]
            texts = [(c.text or "") for e in lines for c in e if _local(c.tag) == "coordinates"]
            for c in (x.split(",") for x in max(texts, key=len, default="").split()):
                if len(c) >= 2:
                    add(c[1], c[0], c[2] if len(c) > 2 else None, None)
    else:
        raise LogError("BAD_XML", f"<{kind[:30]}> is neither GPX nor KML", field="file")
    if not pts:
        raise LogError("NO_TRACK", "no track points found in this file", field="file")
    if len(pts) > MAX_ROWS:
        raise LogError("FILE_TOO_LARGE", f"more than {MAX_ROWS} points", field="file")
    t0 = next((p["t"] for p in pts if p["t"] is not None), None)
    for p in pts:
        t = p.pop("t")
        p["t_s"] = None if t is None or t0 is None else t - t0
    return {"format": kind, "points": pts, "landing": landing(pts)}


def landing(pts: list[dict], still_m: float = 10.0) -> dict[str, Any]:
    """The place the track ends: the median of the last points that all lie within still_m of the very last one (a tracker at rest scatters
    by a few metres), and how many they are."""
    from . import geodesy
    last, rest = pts[-1], []
    for p in reversed(pts):
        if geodesy.inverse(p["lat"], p["lon"], last["lat"], last["lon"])[0] > still_m:
            break
        rest.append(p)
    alts = [p["alt_m"] for p in rest if p["alt_m"] is not None]
    return {"lat": statistics.median(p["lat"] for p in rest), "lon": statistics.median(p["lon"] for p in rest),
            "alt_m": statistics.median(alts) if alts else None, "points": len(rest)}
