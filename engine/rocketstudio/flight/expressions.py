"""FLT-10, UX-F4 (T15): custom computed variables for the plot builder: a small expression language over the flight's series,
with a syntax check that gives the position of the error and unit inference.

Language: numbers; variable ids of rocketstudio.flight.series.CATALOGUE; constants pi, e, g0 (PLAN 8.1); + - * / ** and unary
minus; functions sqrt, abs, exp, log, log10, sin, cos, tan, asin, acos, atan, atan2, min, max (element-wise, two arguments),
hypot, deg (radians to degrees, gives a dimensionless number), ddt (time derivative), integral (cumulative integral over time,
trapezoidal). Nothing else is accepted: no attributes, subscripts, strings, comparisons, lambdas or other calls, so an
expression can only compute (it is walked here, never passed to eval).

Units: every value carries its SI dimension (exponents of m, kg, s, K and rad); + and - need equal dimensions; * and / add
and subtract them; ** needs a plain number as exponent; sqrt halves; trigonometric functions take angles or plain numbers;
exp and log take plain numbers; ddt subtracts s, integral adds s. The unit is written with the named units N, Pa, J, W
when the dimension is exactly theirs, else as m, kg, s, K, rad with exponents ("m2/s2", "kg/m3"); "1" for a plain number.
"""

from __future__ import annotations

import ast
import math
from fractions import Fraction
from typing import Any

import numpy as np

BASE = ("m", "kg", "s", "K", "rad")
NAMED = {"N": {"kg": 1, "m": 1, "s": -2}, "Pa": {"kg": 1, "m": -1, "s": -2}, "J": {"kg": 1, "m": 2, "s": -2},
         "W": {"kg": 1, "m": 2, "s": -3}}
UNIT_DIMS = {"s": {"s": 1}, "m": {"m": 1}, "m/s": {"m": 1, "s": -1}, "m/s2": {"m": 1, "s": -2}, "1": {}, "rad": {"rad": 1},
             "Pa": NAMED["Pa"], "rad/s": {"rad": 1, "s": -1}, "N": NAMED["N"], "kg": {"kg": 1}, "kg/s": {"kg": 1, "s": -1},
             "kg/m3": {"kg": 1, "m": -3}, "K": {"K": 1}, "m2": {"m": 2}}
CONSTANTS = {"pi": (math.pi, {}), "e": (math.e, {}), "g0": (9.80665, {"m": 1, "s": -2})}
FUNCS = {"sqrt", "abs", "exp", "log", "log10", "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "min", "max", "hypot", "deg",
         "ddt", "integral"}
MAX_LEN = 300


class ExprError(Exception):
    def __init__(self, message: str, position: int | None = None, kind: str = "syntax"):
        super().__init__(message)
        self.message, self.position, self.kind = message, position, kind

    def as_dict(self) -> dict:
        return {"code": "BAD_EXPRESSION" if self.kind != "unsafe" else "UNSAFE_EXPRESSION", "message": self.message, "why": self.kind,
                "fix": "use variable ids, numbers, + - * / **, and the listed functions", "field": "expression", "position": self.position}


def _clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if v != 0}


def _add(a: dict, b: dict, k: int = 1) -> dict:
    out = dict(a)
    for n, e in b.items():
        out[n] = out.get(n, 0) + k * e
    return _clean(out)


def _scale(a: dict, f) -> dict:
    return _clean({n: e * f for n, e in a.items()})


def _exp_txt(e) -> str:
    e = Fraction(e).limit_denominator(12)
    return "" if e == 1 else (str(e.numerator) if e.denominator == 1 else f"^({e})")


def unit_string(dims: dict) -> str:
    d = _clean({k: Fraction(v).limit_denominator(12) for k, v in dims.items()})
    if not d:
        return "1"
    for name, nd in NAMED.items():
        if d == nd:
            return name
    num = " ".join(f"{b}{_exp_txt(d[b])}" for b in BASE if d.get(b, 0) > 0)
    den = " ".join(f"{b}{_exp_txt(-d[b])}" for b in BASE if d.get(b, 0) < 0)
    return (num or "1") + (f"/{den}" if den else "")


def _pos(node: ast.AST, src: str) -> int:
    return int(getattr(node, "col_offset", 0))


def _angle_ok(d: dict) -> bool:
    return not d or d == {"rad": 1}


def evaluate(expr: str, series: dict, units: dict[str, str] | None = None) -> dict:
    """{values (array on the series' t), unit, dims} or ExprError (syntax: position; unsafe: refused; unit: mismatch)."""
    from .series import BY_ID
    src = (expr or "").strip()
    if not src:
        raise ExprError("the expression is empty", 0)
    if len(src) > MAX_LEN:
        raise ExprError(f"longer than {MAX_LEN} characters", MAX_LEN)
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as exc:
        return_pos = max(0, int((exc.offset or 1) - 1))
        raise ExprError(f"syntax error: {exc.msg}", return_pos) from None
    t = np.asarray(series["t"], float)
    unit_of = dict(units or {})
    for k in series:
        if k not in unit_of:
            unit_of[k] = BY_ID[k][4] if k in BY_ID else "1"

    def ev(n: ast.AST):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant):
            if isinstance(n.value, bool) or not isinstance(n.value, (int, float)):
                raise ExprError("only numbers are allowed as constants", _pos(n, src), "unsafe")
            return float(n.value), {}
        if isinstance(n, ast.Name):
            if n.id in series:
                return np.asarray(series[n.id], float), dict(UNIT_DIMS.get(unit_of[n.id], {}))
            if n.id in CONSTANTS:
                v, d = CONSTANTS[n.id]
                return v, dict(d)
            if n.id.startswith("__") or n.id in FUNCS:
                raise ExprError(f"{n.id!r} is not allowed here", _pos(n, src), "unsafe")
            raise ExprError(f"unknown variable {n.id!r}", _pos(n, src))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v, d = ev(n.operand)
            return (-v if isinstance(n.op, ast.USub) else v), d
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            a, da = ev(n.left)
            if isinstance(n.op, ast.Pow):
                if not isinstance(n.right, (ast.Constant, ast.UnaryOp)):
                    raise ExprError("the exponent must be a number", _pos(n.right, src), "unit")
                p, dp = ev(n.right)
                if dp or not isinstance(p, float):
                    raise ExprError("the exponent must be a plain number", _pos(n.right, src), "unit")
                with np.errstate(all="ignore"):
                    return np.power(a, p), _scale(da, Fraction(p).limit_denominator(12))
            b, db = ev(n.right)
            with np.errstate(all="ignore"):
                if isinstance(n.op, (ast.Add, ast.Sub)):
                    if da != db:
                        raise ExprError(f"cannot {'add' if isinstance(n.op, ast.Add) else 'subtract'} {unit_string(da)} and "
                                        f"{unit_string(db)}", _pos(n, src), "unit")
                    return (a + b if isinstance(n.op, ast.Add) else a - b), da
                if isinstance(n.op, ast.Mult):
                    return a * b, _add(da, db)
                return np.divide(a, b), _add(da, db, -1)
        if isinstance(n, ast.Call):
            if not isinstance(n.func, ast.Name) or n.func.id not in FUNCS or n.keywords:
                raise ExprError("only the listed functions can be called", _pos(n, src), "unsafe")
            f, args = n.func.id, [ev(a) for a in n.args]
            two = ("atan2", "min", "max", "hypot")
            if len(args) != (2 if f in two else 1):
                raise ExprError(f"{f} takes {2 if f in two else 1} argument{'s' if f in two else ''}", _pos(n, src))
            (v, d) = args[0]
            with np.errstate(all="ignore"):
                if f == "sqrt":
                    return np.sqrt(v), _scale(d, Fraction(1, 2))
                if f == "abs":
                    return np.abs(v), d
                if f in ("exp", "log", "log10"):
                    if d:
                        raise ExprError(f"{f} needs a plain number, not {unit_string(d)}", _pos(n, src), "unit")
                    return {"exp": np.exp, "log": np.log, "log10": np.log10}[f](v), {}
                if f in ("sin", "cos", "tan"):
                    if not _angle_ok(d):
                        raise ExprError(f"{f} needs an angle, not {unit_string(d)}", _pos(n, src), "unit")
                    return {"sin": np.sin, "cos": np.cos, "tan": np.tan}[f](v), {}
                if f in ("asin", "acos", "atan"):
                    if d:
                        raise ExprError(f"{f} needs a plain number", _pos(n, src), "unit")
                    return {"asin": np.arcsin, "acos": np.arccos, "atan": np.arctan}[f](v), {"rad": 1}
                if f == "deg":
                    if not _angle_ok(d):
                        raise ExprError("deg needs an angle in radians", _pos(n, src), "unit")
                    return np.degrees(v), {}
                if f in two:
                    (w, e2) = args[1]
                    if d != e2:
                        raise ExprError(f"{f} needs two values of the same unit", _pos(n, src), "unit")
                    if f == "atan2":
                        return np.arctan2(v, w), {"rad": 1}
                    if f == "hypot":
                        return np.hypot(v, w), d
                    return (np.minimum(v, w) if f == "min" else np.maximum(v, w)), d
                if f == "ddt":
                    vv = np.broadcast_to(np.asarray(v, float), t.shape)
                    return (np.gradient(vv, t) if len(t) > 1 else np.zeros_like(t)), _add(d, {"s": 1}, -1)
                if f == "integral":
                    vv = np.broadcast_to(np.asarray(v, float), t.shape)
                    cum = np.concatenate([[0.0], np.cumsum(0.5 * (vv[1:] + vv[:-1]) * np.diff(t))]) if len(t) > 1 else np.zeros_like(t)
                    return cum, _add(d, {"s": 1})
        raise ExprError(f"{type(n).__name__} is not allowed in an expression", _pos(n, src), "unsafe")

    v, d = ev(tree)
    vals = np.broadcast_to(np.asarray(v, float), t.shape).astype(float)
    return {"values": vals, "unit": unit_string(d), "dims": {k: float(x) for k, x in d.items()}}


def check(expr: str, series_keys: list[str]) -> dict:
    """Syntax and unit check without data (the page's live check while typing): ok, unit, or the error with its position."""
    fake = {k: np.zeros(2) for k in series_keys}
    fake["t"] = np.array([0.0, 1.0])
    try:
        r = evaluate(expr, fake)
        return {"ok": True, "unit": r["unit"]}
    except ExprError as exc:
        return {"ok": False, "error": exc.message, "position": exc.position, "kind": exc.kind}
