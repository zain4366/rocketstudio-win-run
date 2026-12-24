"""FLT-10, UX-F4 (T15): the plot builder's expression language: values equal numpy's, units inferred, syntax errors with a
position, unsafe input refused (it is walked, never evaluated)."""

from __future__ import annotations

import numpy as np
import pytest

from rocketstudio.flight import expressions as ex
from rocketstudio.flight import series as S


def _ser():
    t = np.linspace(0.0, 10.0, 101)
    return {"t": t, "altitude": 3.0 * t * t, "speed": 1.0 + t, "mass": 2.0 - 0.1 * t, "acceleration": np.full_like(t, 9.0),
            "density": np.full_like(t, 1.2), "alpha": 0.01 * t, "thrust": 10.0 * np.exp(-t), "vz": 6.0 * t}


@pytest.mark.parametrize("expr,fn,unit", [
    ("speed**2", lambda s: s["speed"] ** 2, "m2/s2"),
    ("altitude / t", lambda s: np.divide(s["altitude"], s["t"]), "m/s"),
    ("mass * acceleration", lambda s: s["mass"] * s["acceleration"], "N"),
    ("0.5 * density * speed**2", lambda s: 0.5 * s["density"] * s["speed"] ** 2, "Pa"),
    ("thrust / (mass * g0)", lambda s: s["thrust"] / (s["mass"] * 9.80665), "1"),
    ("deg(alpha)", lambda s: np.degrees(s["alpha"]), "1"),
    ("sqrt(altitude)", lambda s: np.sqrt(s["altitude"]), "m^(1/2)"),
    ("ddt(altitude)", lambda s: np.gradient(s["altitude"], s["t"]), "m/s"),
    ("integral(vz)", lambda s: np.concatenate([[0.0], np.cumsum(0.5 * (s["vz"][1:] + s["vz"][:-1]) * np.diff(s["t"]))]), "m"),
    ("hypot(speed, vz)", lambda s: np.hypot(s["speed"], s["vz"]), "m/s"),
    ("-altitude + 2*altitude", lambda s: s["altitude"], "m"),
    ("sin(alpha) * speed", lambda s: np.sin(s["alpha"]) * s["speed"], "m/s"),
    ("mass * speed**2 / 2", lambda s: s["mass"] * s["speed"] ** 2 / 2, "J"),
])
def test_values_equal_numpy_and_units(expr, fn, unit):
    s = _ser()
    with np.errstate(all="ignore"):
        r = ex.evaluate(expr, s)
        want = fn(s)
    ok = np.isfinite(want)
    assert np.array_equal(np.isfinite(r["values"]), ok)
    assert np.max(np.abs(r["values"][ok] - want[ok]) / np.maximum(np.abs(want[ok]), 1e-300)) <= 1e-12
    assert r["unit"] == unit


@pytest.mark.parametrize("expr", ["speed +", "2 * (altitude", "altitude speed", "**2"])
def test_syntax_error_has_position(expr):
    with pytest.raises(ex.ExprError) as e:
        ex.evaluate(expr, _ser())
    assert isinstance(e.value.position, int) and e.value.kind == "syntax"


@pytest.mark.parametrize("expr", ["__import__('os')", "speed.__class__", "open('x')", "[x for x in t]", "lambda: 1", "speed[0]",
                                  "'text'", "speed if t else t", "exec('1')", "speed < t"])
def test_unsafe_refused(expr):
    with pytest.raises(ex.ExprError) as e:
        ex.evaluate(expr, _ser())
    assert e.value.kind in ("unsafe", "syntax")


@pytest.mark.parametrize("expr", ["altitude + t", "exp(altitude)", "sin(speed)", "altitude ** t"])
def test_unit_errors(expr):
    with pytest.raises(ex.ExprError) as e:
        ex.evaluate(expr, _ser())
    assert e.value.kind == "unit"


def test_unknown_variable_and_check():
    with pytest.raises(ex.ExprError):
        ex.evaluate("nothing * 2", _ser())
    c = ex.check("speed**2", [c[0] for c in S.CATALOGUE if c[0] != "t"])
    assert c == {"ok": True, "unit": "m2/s2"}
    c = ex.check("speed *", ["speed"])
    assert c["ok"] is False and isinstance(c["position"], int)


def test_catalogue_and_presets():
    ids = {c[0] for c in S.CATALOGUE}
    assert len(S.CATEGORIES) >= 6 and len(ids) == len(S.CATALOGUE)
    for p in S.PRESETS.values():
        assert p["x"] in ids and set(p["y"]) <= ids and len(p["y"]) <= 4
    for c in S.CATALOGUE:
        assert c[4] in ex.UNIT_DIMS, c
