"""SH-13 / SET-01: unit-expression parser and conversion table (UI_SPEC 11 check 3).

Expected values are exact numbers built here from NIST SP 811 (2008) Appendix B definitions,
independent of the module's own table: the parsed float must equal the correctly rounded value
of the exact number (float(Fraction)), not merely be close to it.
"""

import json
import math
from fractions import Fraction as F
from pathlib import Path

import pytest

from rocketstudio import units

DATA = Path(__file__).resolve().parents[1] / "data" / "unit_parser_cases.json"
CASES = json.loads(DATA.read_text(encoding="utf-8"))["cases"]

# NIST SP 811 (2008), Appendix B.8/B.9; international yard and pound (1959); CGPM 1901 (g_n).
NS = {
    "F": F,
    "IN": F("0.0254"),                 # inch = 2.54 cm exactly
    "FT": F("0.3048"),                 # foot = 12 in
    "MI": F("1609.344"),               # statute mile = 5280 ft
    "LB": F("0.45359237"),             # pound (avoirdupois)
    "GRAIN": F("0.45359237") / 7000,   # grain = 1/7000 lb
    "G0": F("9.80665"),                # standard acceleration of gravity
    "PI": F(math.pi),                  # the double pi, as the module documents
}


def expected(expr: str) -> float:
    return float(eval(expr, {"__builtins__": {}}, NS))  # noqa: S307 - fixed test table


def test_SH_13_case_table_size():
    assert len(CASES) >= 30
    assert sum("expect" in c for c in CASES) >= 30


@pytest.mark.parametrize("case", CASES, ids=[c["text"] or "<empty>" for c in CASES])
def test_SH_13_parse_case(case):
    kw = {"default_unit": case["default_unit"]} if "default_unit" in case else {}
    if "expect" in case:
        got = units.parse(case["text"], case["quantity"], **kw)
        assert isinstance(got, float)
        assert got == expected(case["expect"]), (case, got, expected(case["expect"]))
    else:
        with pytest.raises(units.UnitError) as e:
            units.parse(case["text"], case["quantity"], **kw)
        assert e.value.code == case["error"]
        d = e.value.as_dict()
        assert set(d) == {"code", "message", "why", "fix", "field"} and d["message"]


def test_SET_01_every_quantity_has_si_and_imperial_units():
    for q in ("length", "mass", "pressure", "force", "impulse", "temperature", "speed", "angle",
              "density"):
        spec = units.QUANTITIES[q]
        assert spec.si_unit in spec.units and spec.imperial_unit in spec.units
        assert units.display_unit(q, "SI") == spec.si_unit
        assert units.display_unit(q, "Imperial") == spec.imperial_unit
    assert units.QUANTITIES["thrust"].dim == units.QUANTITIES["force"].dim


def test_SET_01_every_unit_has_a_source():
    for sym, u in units.UNITS.items():
        assert u.source and len(u.source) > 10, sym


def test_SET_01_round_trip_within_two_ulps():
    for q, spec in units.QUANTITIES.items():
        for sym in spec.units:
            # Offset units (degC, degF) lose absolute precision near 0 K by construction; use
            # temperatures that occur (LOX, room, chamber).
            xs = (90.17, 293.15, 3500.0) if units.UNITS[sym].offset else (0.0123, 1.0, 287.5, 6.9e6)
            for x in xs:
                back = units.to_si(units.from_si(x, sym, q), sym, q)
                assert abs(back - x) <= 2 * math.ulp(x), (q, sym, x, back)


def test_SET_01_custom_override_per_quantity():
    assert units.display_unit("length", "SI", {"length": "in"}) == "in"
    with pytest.raises(units.UnitError) as e:
        units.display_unit("length", "SI", {"length": "kg"})
    assert e.value.code == "DIMENSION"


def test_SH_13_parse_exact_returns_fraction():
    assert units.parse_exact("2 in + 5 mm", "length") == 2 * NS["IN"] + F(5, 1000)
