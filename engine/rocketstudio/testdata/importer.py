"""TST-01 (UX-TD1): CSV import of hot-fire, static-fire and cold-flow records with column mapping and a unit per column.

Two steps, as the wizard shows them:
  sniff(text)              delimiter, decimal mark, comment lines, header row, columns with the unit read from the header,
                           the first PREVIEW_ROWS data rows as text, and a proposed mapping (quantity per column)
  parse(text, mapping)     the mapped channels in SI as a Record (time strictly increasing, every value finite)

mapping = {"columns": {quantity: {"column": name or index, "unit": unit, "gauge": bool}}, "ambient_Pa": 101325.0,
           "skip_bad_rows": false}. Quantities: QUANTITIES below. Pressures may be gauge (the ambient is added).
Every malformed file ends in a TestDataError with a code (QA-02); nothing else escapes.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from .errors import TestDataError

MAX_BYTES = 50_000_000
MAX_ROWS = 2_000_000
MAX_COLUMNS = 64
MIN_ROWS = 5
PREVIEW_ROWS = 20
COMMENT_PREFIXES = ("#", ";", "//", "%")

# quantity -> (unit quantity in rocketstudio.units, SI unit, label)
QUANTITIES: dict[str, tuple[str, str, str]] = {
    "time": ("time", "s", "Time"),
    "thrust": ("force", "N", "Thrust (load cell)"),
    "pc": ("pressure", "Pa", "Chamber pressure"),
    "p_tank": ("pressure", "Pa", "Tank pressure"),
    "p_injector": ("pressure", "Pa", "Injector inlet pressure"),
    "dp": ("pressure", "Pa", "Pressure drop (cold flow)"),
    "mdot_ox": ("mass_flow", "kg/s", "Oxidizer mass flow"),
    "mdot_fuel": ("mass_flow", "kg/s", "Fuel mass flow"),
    "mdot": ("mass_flow", "kg/s", "Mass flow (cold flow)"),
    "m_tank": ("mass", "kg", "Tank mass (load cell)"),
    "T_tank": ("temperature", "K", "Tank temperature"),
}
MEASURED = tuple(q for q in QUANTITIES if q != "time")
_GUESS = (("time", r"^(t|time|zeit|tiempo|sec|seconds?)\b|time"), ("thrust", r"thrust|force|load|kraft|\bf\b"),
          ("pc", r"chamber|\bpc\b|p_?c\b|combustion|^pressure\b"), ("p_tank", r"tank|run"), ("p_injector", r"inj|manifold|feed"),
          ("dp", r"\bdp\b|delta.?p|diff"), ("mdot_ox", r"ox.*(flow|mdot)|mdot.?ox"), ("mdot_fuel", r"fuel.*(flow|mdot)|mdot.?f"),
          ("mdot", r"mdot|flow|m_dot"), ("m_tank", r"mass|weight|scale"), ("T_tank", r"temp|\bt_?tank"))
_UNIT_ALIASES = {"sec": "s", "secs": "s", "seconds": "s", "second": "s", "msec": "ms", "n": "N", "newton": "N", "newtons": "N", "kn": "kN", "lb": "lbf", "lbs": "lbf",
                 "lbf": "lbf", "kgf": "kgf", "pa": "Pa", "pascal": "Pa", "pascals": "Pa", "kpa": "kPa", "mpa": "MPa", "bar": "bar", "psi": "psi", "psia": "psia",
                 "psig": "psi", "barg": "bar", "kpag": "kPa", "mpag": "MPa", "bara": "bar", "atm": "atm", "kg/s": "kg/s", "g/s": "g/s", "lb/s": "lb/s", "lbm/s": "lb/s", "kg": "kg",
                 "g": "g", "k": "K", "c": "degC", "degc": "degC", "°c": "degC", "f": "degF", "degf": "degF", "°f": "degF"}
_GAUGE = ("psig", "barg", "kpag", "mpag", "gauge")


@dataclass
class Record:
    """Mapped channels in SI (lists of floats, one per row) and what the import did."""
    channels: dict[str, list[float]]
    units: dict[str, str]
    columns: dict[str, str]
    rows: int
    dropped_rows: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"channels": self.channels, "units": self.units, "columns": self.columns, "rows": self.rows,
                "dropped_rows": self.dropped_rows[:50], "notes": self.notes}


def _decode(data: bytes | str) -> str:
    if isinstance(data, (bytes, bytearray)):
        if len(data) > MAX_BYTES:
            raise TestDataError("FILE_TOO_LARGE", f"the file is larger than {MAX_BYTES // 1_000_000} MB", field="file")
        raw = bytes(data)
        if b"\x00" in raw[:65536]:
            raise TestDataError("NOT_TEXT", "the file is not text (it holds NUL bytes)", fix="export the record as CSV", field="file")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
    elif isinstance(data, str):
        if len(data) > MAX_BYTES:
            raise TestDataError("FILE_TOO_LARGE", f"the file is larger than {MAX_BYTES // 1_000_000} MB", field="file")
        text = data[1:] if data.startswith("\ufeff") else data
    else:
        raise TestDataError("NOT_TEXT", "the file must be text", field="file")
    if "\x00" in text:
        raise TestDataError("NOT_TEXT", "the file is not text (it holds NUL bytes)", fix="export the record as CSV", field="file")
    if not text.strip():
        raise TestDataError("EMPTY", "the file is empty", field="file")
    return text


def _lines(text: str) -> tuple[list[tuple[int, str]], list[str]]:
    body, comments = [], []
    for no, ln in enumerate(text.splitlines(), 1):
        s = ln.strip()
        if not s:
            continue
        if s.startswith(COMMENT_PREFIXES):
            comments.append(s)
            continue
        body.append((no, ln.rstrip("\r")))
    return body, comments


def _split(line: str, delim: str) -> list[str]:
    if delim == " ":
        return line.split()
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


def _to_float(cell: str, decimal: str) -> float:
    s = cell.strip().strip('"').strip()
    if decimal == ",":
        s = s.replace(".", "").replace(",", ".") if s.count(",") == 1 and s.count(".") >= 1 else s.replace(",", ".")
    return float(s)


def _is_num(cell: str, decimal: str) -> bool:
    try:
        v = _to_float(cell, decimal)
    except ValueError:
        return False
    return math.isfinite(v)


def _sniff_format(body: list[tuple[int, str]]) -> tuple[str, str]:
    sample = [ln for _, ln in body[:60]]
    best = None
    for delim in ("\t", ";", ",", " "):
        counts = [len(_split(ln, delim)) for ln in sample]
        if not counts or max(counts) < 2:
            continue
        common = max(set(counts), key=counts.count)
        share = counts.count(common) / len(counts)
        score = (share, common if common <= MAX_COLUMNS else 0, delim != " ")
        if best is None or score > best[0]:
            best = (score, delim)
    if best is None:
        raise TestDataError("ONE_COLUMN", "every line holds one value: no delimiter found (comma, semicolon, tab or spaces)",
                            fix="a record needs a time column and at least one measured column", field="file")
    delim = best[1]
    decimal = "."
    if delim in (";", "\t", " "):
        cells = [c for ln in sample[1:] for c in _split(ln, delim)]
        commas = sum(1 for c in cells if re.fullmatch(r"-?\d+,\d+([eE][-+]?\d+)?", c.strip()))
        dots = sum(1 for c in cells if re.fullmatch(r"-?\d*\.\d+([eE][-+]?\d+)?", c.strip()))
        if commas > dots:
            decimal = ","
    return delim, decimal


def unit_from_header(name: str) -> tuple[str, str | None, bool]:
    """(bare name, unit or None, gauge) from 'Thrust (lbf)', 'Pc [psig]', 'time_s' or 'Pc, MPa'."""
    s = name.strip().strip('"')
    m = re.match(r"^(.*?)[\s_]*[\(\[\{]\s*([^\)\]\}]+?)\s*[\)\]\}]\s*$", s)
    unit = None
    base = s
    if m:
        base, unit = m.group(1).strip(), m.group(2).strip()
    else:
        m2 = re.match(r"^(.*?)[\s_,/]+([A-Za-z°/]+)$", s)
        if m2 and m2.group(2).lower() in _UNIT_ALIASES:
            base, unit = m2.group(1).strip(), m2.group(2)
    gauge = bool(unit and unit.lower() in _GAUGE)
    if unit is not None:
        u = _UNIT_ALIASES.get(unit.lower(), unit)
        from ..units import UNITS
        unit = u if u in UNITS else None
    return base or s, unit, gauge


def _fits(unit: str | None, quantity: str) -> bool:
    if unit is None:
        return True
    try:
        _convert(1.0, unit, QUANTITIES[quantity][0], False, 0.0)
    except TestDataError:
        return False
    return True


def guess_quantity(name: str, taken: set[str], unit: str | None = None) -> str | None:
    """The quantity a column name suggests; one the header's unit rules out is passed over ('Tank temp (K)' is no pressure)."""
    low = name.lower()
    for q, pat in _GUESS:
        if q not in taken and re.search(pat, low) and _fits(unit, q):
            return q
    return None


def _column_names(first: list[str], header: bool) -> list[str]:
    return [(c.strip().strip('"') if header else "") or f"column {i + 1}" for i, c in enumerate(first)]


def sniff(data: bytes | str) -> dict[str, Any]:
    """What the import wizard previews (UX-TD1): format, columns, units from the header, 20 rows, a proposed mapping."""
    text = _decode(data)
    body, comments = _lines(text)
    if len(body) < 2:
        raise TestDataError("TOO_FEW_ROWS", "the file holds fewer than 2 lines of data", field="file")
    delim, decimal = _sniff_format(body)
    first = _split(body[0][1], delim)
    header = not all(_is_num(c, decimal) for c in first if c != "")
    if len(first) > MAX_COLUMNS:
        raise TestDataError("TOO_MANY_COLUMNS", f"{len(first)} columns (at most {MAX_COLUMNS})", field="file")
    names = _column_names(first, header)
    data_lines = body[1:] if header else body
    cols = []
    taken: set[str] = set()
    for i, nm in enumerate(names):
        base, unit, gauge = unit_from_header(nm)
        q = guess_quantity(base, taken, unit) if header else None
        if q:
            taken.add(q)
        cols.append({"index": i, "name": nm, "unit_from_header": unit, "gauge": gauge, "quantity": q})
    if not header and len(names) >= 2:
        cols[0]["quantity"] = "time"
        cols[1]["quantity"] = "thrust"
    preview = [_split(ln, delim) for _, ln in data_lines[:PREVIEW_ROWS]]
    # a name two columns share does not say which one: the mapping then holds the column's position
    mapping = {"columns": {c["quantity"]: {"column": c["name"] if names.count(c["name"]) == 1 else c["index"], "unit": c["unit_from_header"] or QUANTITIES[c["quantity"]][1],
                                           "gauge": c["gauge"]} for c in cols if c["quantity"]}}
    return {"delimiter": delim, "decimal": decimal, "header": header, "columns": cols, "comments": comments[:20],
            "preview": preview, "rows": len(data_lines), "proposed_mapping": mapping,
            "quantities": {q: {"label": v[2], "si": v[1], "units": _units_for(v[0])} for q, v in QUANTITIES.items()}}


def _units_for(kind: str) -> list[str]:
    from ..units import QUANTITIES as UQ
    u = UQ.get(kind)
    return list(u if isinstance(u, (tuple, list)) else getattr(u, "units", ()))


def _convert(value: float, unit: str, kind: str, gauge: bool, ambient: float) -> float:
    from ..units import UnitError, to_si
    try:
        v = to_si(value, unit, kind)
    except (UnitError, ValueError, TypeError, KeyError) as exc:
        raise TestDataError("UNIT", f"unit {unit!r} is not a {kind} unit", why=str(exc)[:200], field="unit") from None
    return v + ambient if gauge else v


def parse(data: bytes | str, mapping: Mapping[str, Any]) -> Record:
    """The mapped columns in SI. Raises TestDataError for every malformed file or mapping."""
    text = _decode(data)
    if not isinstance(mapping, Mapping) or not isinstance(mapping.get("columns"), Mapping):
        raise TestDataError("BAD_MAPPING", "the mapping must be {columns: {quantity: {column, unit}}}", field="mapping")
    body, _ = _lines(text)
    if len(body) < 2:
        raise TestDataError("TOO_FEW_ROWS", "the file holds fewer than 2 lines of data", field="file")
    delim, decimal = mapping.get("delimiter"), mapping.get("decimal")
    if delim is None or decimal is None:
        d2, dec2 = _sniff_format(body)
        delim, decimal = delim or d2, decimal or dec2
    if delim not in (",", ";", "\t", " ") or decimal not in (".", ","):
        raise TestDataError("BAD_MAPPING", "delimiter must be one of , ; tab space and decimal . or ,", field="delimiter")
    first = _split(body[0][1], delim)
    header = mapping.get("header")
    if header is None:
        header = not all(_is_num(c, decimal) for c in first if c != "")
    names = _column_names(first, bool(header))
    if len(names) > MAX_COLUMNS:
        raise TestDataError("TOO_MANY_COLUMNS", f"{len(names)} columns (at most {MAX_COLUMNS})", field="file")
    cols = mapping["columns"]
    unknown = [q for q in cols if q not in QUANTITIES]
    if unknown:
        raise TestDataError("UNKNOWN_QUANTITY", f"unknown quantity {unknown[0]!r}", fix="one of: " + ", ".join(QUANTITIES), field="mapping")
    if "time" not in cols:
        raise TestDataError("NO_TIME", "no column is mapped to time", fix="map one column to Time", field="mapping")
    if not any(q in cols for q in MEASURED):
        raise TestDataError("NO_CHANNEL", "no measured column is mapped", fix="map thrust, a pressure or a mass flow", field="mapping")
    idx, units, colnames = {}, {}, {}
    used: dict[int, str] = {}
    for q, spec in cols.items():
        if not isinstance(spec, Mapping):
            raise TestDataError("BAD_MAPPING", f"{q}: give {{column, unit}}", field=f"mapping.{q}")
        c = spec.get("column")
        if isinstance(c, bool):
            c = None
        if isinstance(c, int) and 0 <= c < len(names):
            i = c
        elif isinstance(c, str) and c in names:
            if names.count(c) > 1:
                raise TestDataError("AMBIGUOUS_COLUMN", f"{q}: {names.count(c)} columns are called {c!r}",
                                    fix="give the column's position (0 is the first)", field=f"mapping.{q}")
            i = names.index(c)
        else:
            raise TestDataError("UNKNOWN_COLUMN", f"{q}: no column {c!r} in the file", fix="pick one of: " + ", ".join(names[:12]),
                                field=f"mapping.{q}")
        if i in used:
            raise TestDataError("DUPLICATE_COLUMN", f"column {names[i]!r} is mapped to both {used[i]} and {q}", field=f"mapping.{q}")
        used[i] = q
        unit = spec.get("unit") or QUANTITIES[q][1]
        if not isinstance(unit, str):
            raise TestDataError("UNIT", f"{q}: unit must be text", field=f"mapping.{q}.unit")
        _convert(1.0, unit, QUANTITIES[q][0], False, 0.0)          # the unit is checked before any row
        idx[q], units[q], colnames[q] = i, unit, names[i]
    ambient = mapping.get("ambient_Pa", 101325.0)
    if isinstance(ambient, bool) or not isinstance(ambient, (int, float)) or not (0 <= float(ambient) < 1e6):
        raise TestDataError("BAD_MAPPING", "ambient_Pa must be a pressure between 0 and 1e6 Pa", field="ambient_Pa")
    skip = bool(mapping.get("skip_bad_rows", False))
    rows = body[1:] if header else body
    if len(rows) > MAX_ROWS:
        raise TestDataError("TOO_MANY_ROWS", f"{len(rows)} rows (at most {MAX_ROWS})", field="file")
    out = {q: [] for q in idx}
    dropped: list[int] = []
    width = len(names)
    for no, ln in rows:
        cells = _split(ln, delim)
        if len(cells) != width:
            if skip:
                dropped.append(no)
                continue
            raise TestDataError("RAGGED_ROW", f"line {no} has {len(cells)} cells for {width} columns", fix="tick 'skip bad rows' or fix the file",
                                field="file")
        vals = {}
        bad = None
        for q, i in idx.items():
            try:
                v = _to_float(cells[i], decimal)
            except ValueError:
                bad = ("NOT_A_NUMBER", f"line {no}, column {names[i]!r}: {cells[i][:20]!r} is not a number")
                break
            if not math.isfinite(v):
                bad = ("NOT_FINITE", f"line {no}, column {names[i]!r}: {cells[i][:20]!r} is not a finite number")
                break
            vals[q] = v
        if bad:
            if skip:
                dropped.append(no)
                continue
            raise TestDataError(bad[0], bad[1], fix="tick 'skip bad rows' or fix the file", field="file")
        for q, v in vals.items():
            out[q].append(v)
    n = len(out["time"])
    if n < MIN_ROWS:
        raise TestDataError("TOO_FEW_ROWS", f"{n} usable rows (at least {MIN_ROWS})", field="file")
    for q in out:
        kind = QUANTITIES[q][0]
        gauge = bool((cols[q] or {}).get("gauge")) and kind == "pressure"
        if units[q] == QUANTITIES[q][1] and not gauge:
            continue
        out[q] = [_convert(v, units[q], kind, gauge, float(ambient)) for v in out[q]]
    t = out["time"]
    for k in range(1, n):
        if not t[k] > t[k - 1]:
            raise TestDataError("TIME_NOT_INCREASING", f"time does not increase at data row {k + 1} ({t[k - 1]!r} then {t[k]!r})",
                                fix="sort the file by time and remove repeated samples", field="time")
    if any(abs(v) > 1e12 for q in out for v in out[q]):
        raise TestDataError("OUT_OF_RANGE", "a value is larger than 1e12 in SI units: check the unit chosen for each column",
                            field="mapping")
    notes = [f"{len(dropped)} bad rows skipped"] if dropped else []
    return Record(channels=out, units=dict(units), columns=colnames, rows=n, dropped_rows=dropped, notes=notes)


def from_channels(channels: Mapping[str, Any]) -> Record:
    """A Record from channels already in SI (project file, synthetic data), with the same rules as parse."""
    if not isinstance(channels, Mapping) or "time" not in channels:
        raise TestDataError("NO_TIME", "the record has no time channel", field="channels")
    out = {}
    n = None
    for q, v in channels.items():
        if q not in QUANTITIES:
            raise TestDataError("UNKNOWN_QUANTITY", f"unknown channel {q!r}", field="channels")
        try:
            vals = [float(x) for x in v]
        except (TypeError, ValueError):
            raise TestDataError("NOT_A_NUMBER", f"channel {q} holds a value that is not a number", field="channels") from None
        if n is None:
            n = len(vals)
        if len(vals) != n:
            raise TestDataError("RAGGED_ROW", f"channel {q} has {len(vals)} values for {n}", field="channels")
        if not all(math.isfinite(x) for x in vals):
            raise TestDataError("NOT_FINITE", f"channel {q} holds a value that is not finite", field="channels")
        out[q] = vals
    if not any(q in out for q in MEASURED):
        raise TestDataError("NO_CHANNEL", "the record has no measured channel", field="channels")
    if (n or 0) < MIN_ROWS:
        raise TestDataError("TOO_FEW_ROWS", f"{n} rows (at least {MIN_ROWS})", field="channels")
    t = out["time"]
    if any(not t[k] > t[k - 1] for k in range(1, n)):
        raise TestDataError("TIME_NOT_INCREASING", "time does not increase", field="time")
    return Record(channels=out, units={q: QUANTITIES[q][1] for q in out}, columns={q: q for q in out}, rows=n)
