"""SH-13: unit-aware input expressions ("2 in + 5 mm", "300 psi", "1e5 Pa").

Grammar (whitespace is free between tokens):
    expression := [sign] term (("+" | "-") term)*
    term       := number [unit]
    number     := digits ["." digits] [exponent] | "." digits [exponent] | integer "/" integer
    unit       := atom (("*" | "·" | "/" | " ") atom)*      e.g. "lbf*s", "N s", "kg/m^3"
    atom       := name [exponent]                                e.g. "m", "m3", "m^-2", "m²"

Rules
  * Every number is read as an exact rational (fractions.Fraction) and every factor is exact
    (table.py), so the result is the correctly rounded float of the exact value.
  * A bare number takes `default_unit` (the field's display unit) when given; without it, a
    bare number is accepted only for dimensionless quantities.
  * Unit names are case-sensitive ("MPa" is not "mPa"). If a name is not found, a case-insensitive
    match is accepted only when it is unique ("PSI" -> psi; "KN" is refused: kN or knot).
  * Offset units (degC, degF) are allowed only as the single unit of a single term of an
    absolute temperature: "20 degC + 5 K" is refused instead of guessing what was meant.
  * Commas are refused (thousands separators are ambiguous between locales).
"""

from __future__ import annotations

import re
from fractions import Fraction
from typing import Iterable

from . import table
from .table import QUANTITIES, UNITS, Dim, dmul, dpow


class UnitError(ValueError):
    """Error with the sidecar's error shape {code, message, why, fix, field} (PLAN 9)."""

    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


_NUM = re.compile(r"(\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_INT = re.compile(r"\d+")
_SUP = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5",
        "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁻": "-"}
_NAME = r"[A-Za-zµμ°℃℉%]+"
_ATOM = re.compile(rf"({_NAME})(\^[+-]?\d+|[⁻]?[⁰¹²³⁴-⁹]+|\d+)?")
_MULT = "*·⋅×"
_LOOKUP = table.lookup_table()
_LOWER: dict[str, list[str]] = {}
for _k, _v in _LOOKUP.items():
    for _s in _v:
        lst = _LOWER.setdefault(_k.lower(), [])
        if _s not in lst:
            lst.append(_s)


def _quantity(q: str):
    try:
        return QUANTITIES[q]
    except KeyError:
        raise UnitError("UNKNOWN_QUANTITY", f"unknown quantity {q!r}",
                        fix="one of: " + ", ".join(QUANTITIES)) from None


def resolve_atom(name: str):
    """Unit for one spelled name (exact, then unique case-insensitive)."""
    hits = _LOOKUP.get(name)
    if hits and len(hits) == 1:
        return UNITS[hits[0]]
    cand = _LOWER.get(name.lower(), [])
    if len(cand) == 1:
        return UNITS[cand[0]]
    if len(cand) > 1:
        shown = ", ".join(UNITS[c].display for c in cand)
        raise UnitError("AMBIGUOUS_UNIT", f"'{name}' could mean {shown}",
                        why="unit names are case-sensitive", fix=f"type one of: {shown}")
    hint = " (gauge pressure is not accepted: enter absolute pressure, e.g. psia)" if name == "psig" else ""
    raise UnitError("UNKNOWN_UNIT", f"unknown unit '{name}'{hint}",
                    fix="use a unit listed in Settings > Units")


def parse_unit(text: str) -> tuple[Fraction, Dim, Fraction, bool]:
    """Unit expression -> (factor, dim, offset, single_atom). Offset is nonzero only for a single
    affine atom with exponent 1."""
    s = text.strip()
    for c in _MULT:
        s = s.replace(c, "*")
    s = re.sub(r"\s*([*/])\s*", r"\1", s)
    s = re.sub(r"\s+", "*", s)
    if not s:
        raise UnitError("BAD_SYNTAX", "empty unit")
    factor, dim = Fraction(1), table.NONE
    pos, op, n_atoms, affine_unit = 0, "*", 0, None
    while pos < len(s):
        m = _ATOM.match(s, pos)
        if not m:
            raise UnitError("BAD_SYNTAX", f"cannot read unit '{text.strip()}' at '{s[pos:]}'")
        name, exp_txt = m.group(1), m.group(2)
        u = resolve_atom(name)
        if exp_txt:
            e = exp_txt.lstrip("^")
            e = "".join(_SUP.get(c, c) for c in e)
            power = int(e)
        else:
            power = 1
        if op == "/":
            power = -power
        factor *= u.factor ** power
        dim = dmul(dim, dpow(u.dim, power))
        n_atoms += 1
        if u.affine:
            affine_unit = (u, power)
        pos = m.end()
        if pos < len(s):
            if s[pos] not in "*/":
                raise UnitError("BAD_SYNTAX", f"cannot read unit '{text.strip()}' at '{s[pos:]}'")
            op = s[pos]
            pos += 1
            if pos == len(s):
                raise UnitError("BAD_SYNTAX", f"unit '{text.strip()}' ends with an operator")
    single = n_atoms == 1
    offset = Fraction(0)
    if affine_unit is not None:
        u, power = affine_unit
        if not (single and power == 1):
            raise UnitError("AFFINE_UNIT", f"{u.display} cannot be combined with other units",
                            fix="use K for temperature differences inside compound units")
        offset = u.offset
    return factor, dim, offset, single


def _terms(text: str) -> list[tuple[int, Fraction, str]]:
    """Split an expression into (sign, exact number, unit text) terms."""
    s = text
    if re.search(r"\d,\d", s):
        raise UnitError("THOUSANDS_SEPARATOR", f"'{text.strip()}': commas are not accepted",
                        why="1,000 means one thousand or one depending on the locale",
                        fix="type the number without separators, e.g. 1000")
    out: list[tuple[int, Fraction, str]] = []
    pos, n = 0, len(s)

    def ws(p: int) -> int:
        while p < n and s[p].isspace():
            p += 1
        return p

    pos = ws(pos)
    sign = 1
    if pos < n and s[pos] in "+-":
        sign = -1 if s[pos] == "-" else 1
        pos = ws(pos + 1)
    while True:
        m = _NUM.match(s, pos)
        if not m:
            raise UnitError("BAD_SYNTAX", f"expected a number at '{s[pos:].strip() or 'end'}' in '{text.strip()}'",
                            fix="e.g. '2 in + 5 mm' or '300 psi'")
        num_txt = m.group(0)
        pos = m.end()
        value = Fraction(num_txt)
        im = _INT.fullmatch(num_txt)
        if im and pos < n and s[pos] == "/" and pos + 1 < n and s[pos + 1].isdigit():
            dm = _INT.match(s, pos + 1)
            den = int(dm.group(0))
            if den == 0:
                raise UnitError("BAD_SYNTAX", "division by zero")
            value = value / den
            pos = dm.end()
        # unit text runs to the next + or - that is not an exponent sign
        start = pos
        while pos < n:
            c = s[pos]
            if c in "+-" and not (pos > start and s[pos - 1] == "^"):
                break
            pos += 1
        unit_txt = s[start:pos].strip()
        out.append((sign, value, unit_txt))
        pos = ws(pos)
        if pos >= n:
            break
        sign = -1 if s[pos] == "-" else 1
        pos = ws(pos + 1)
        if pos >= n or s[pos] in "+-":
            raise UnitError("BAD_SYNTAX", f"'{text.strip()}': an operator must be followed by a number")
    return out


def parse_exact(text: str, quantity: str, default_unit: str | None = None, field: str = "") -> Fraction:
    """Exact SI value (Fraction) of a unit expression for `quantity` (SH-13)."""
    q = _quantity(quantity)
    if text is None or not str(text).strip():
        raise UnitError("EMPTY", "enter a value", field=field)
    try:
        terms = _terms(str(text))
        total = Fraction(0)
        affine_terms = 0
        for sign, value, unit_txt in terms:
            if unit_txt:
                fac, dim, off, _single = parse_unit(unit_txt)
                shown = unit_txt
            elif default_unit and default_unit != "1":               # "1" is the table's name for "no unit", which nobody types (T28)
                fac, dim, off, _single = parse_unit(default_unit)
                shown = default_unit
            elif q.dim == table.NONE:
                fac, dim, off, shown = Fraction(1), table.NONE, Fraction(0), ""
            else:
                raise UnitError("MISSING_UNIT", f"'{text.strip()}': a unit is needed for {quantity}",
                                fix=f"e.g. '{value} {UNITS[q.si_unit].display}'")
            if dim != q.dim:
                raise UnitError("DIMENSION", f"'{shown}' is not a unit of {quantity}",
                                fix="units for this field: " + ", ".join(UNITS[u].display or u for u in q.units))
            if off and not q.affine:
                off = Fraction(0)          # temperature differences: degC/degF are sizes only
            if off:
                affine_terms += 1
            total += (sign * value + off) * fac
        if affine_terms and len(terms) > 1:
            raise UnitError("AFFINE_SUM", f"'{text.strip()}': degC/degF values cannot be added",
                            why="adding 5 to a temperature in degC is ambiguous (5 degC or 5 K?)",
                            fix="enter one temperature, or use K throughout")
        return total
    except UnitError as e:
        if not e.field:
            e.field = field
        raise


def parse(text: str, quantity: str, default_unit: str | None = None, field: str = "") -> float:
    """SI value (float, correctly rounded) of a unit expression for `quantity` (SH-13)."""
    exact = parse_exact(text, quantity, default_unit, field)
    try:
        return float(exact)
    except OverflowError:
        raise UnitError("OUT_OF_RANGE", f"'{str(text).strip()}' is too large", field=field) from None


def unit_of(symbol: str, quantity: str | None = None) -> tuple[Fraction, Fraction]:
    """(factor, offset) of a unit symbol or unit expression, checked against `quantity`."""
    u = UNITS.get(symbol)
    if u is not None:
        fac, dim, off = u.factor, u.dim, u.offset
    else:
        fac, dim, off, _ = parse_unit(symbol)
    if quantity is not None:
        q = _quantity(quantity)
        if dim != q.dim:
            raise UnitError("DIMENSION", f"'{symbol}' is not a unit of {quantity}")
        if not q.affine:
            off = Fraction(0)
    return fac, off


def to_si(value: float, unit: str, quantity: str | None = None) -> float:
    """Value in `unit` -> SI (exact arithmetic, one rounding)."""
    fac, off = unit_of(unit, quantity)
    return float((Fraction(value) + off) * fac)


def from_si(value_si: float, unit: str, quantity: str | None = None) -> float:
    """SI value -> value in `unit` (exact arithmetic, one rounding)."""
    fac, off = unit_of(unit, quantity)
    return float(Fraction(value_si) / fac - off)


def display_unit(quantity: str, system: str = "SI", overrides: dict[str, str] | None = None) -> str:
    """SET-01: display unit for a quantity in a unit system, with per-quantity overrides."""
    q = _quantity(quantity)
    if overrides and quantity in overrides:
        sym = overrides[quantity]
        unit_of(sym, quantity)                       # raises DIMENSION if it does not fit
        return sym
    if system == "SI":
        return q.si_unit
    if system == "Imperial":
        return q.imperial_unit
    raise UnitError("UNKNOWN_SYSTEM", f"unknown unit system {system!r}", fix="SI or Imperial")


def display_text(symbol: str) -> str:
    u = UNITS.get(symbol)
    return u.display if u is not None else symbol


def quantities_with(units: Iterable[str]) -> list[str]:
    return [q for q, spec in QUANTITIES.items() if set(units) <= set(spec.units)]
