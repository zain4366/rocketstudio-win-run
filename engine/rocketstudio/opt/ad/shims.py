"""OPT-05 (T30, ADR-033): `math` and `numpy` for numbers that carry derivatives.

The program being differentiated keeps calling `math.sqrt`, `np.interp`, `np.where`...; the twin loader (`rocketstudio.opt.ad.twin`)
gives it these stand-ins instead of the modules. With plain arguments they call the real function. With numbers that carry
derivatives they return the real function's value and its derivative by the rule written here. A numpy function without a rule
refuses such an argument by name, so a derivative is never dropped in silence.
"""

from __future__ import annotations

import builtins
import math as _math
from typing import Any, Callable

import numpy as _np

from .dual import Dual, DualArray, value

_TINY = 0.0


class NoRule(TypeError):
    """A numpy function met a number with derivatives and no rule says how to differentiate it."""


# ----------------------------------------------------------------------------- kit

class DualKit:
    """What the shims and rules need to know about the numbers: the scalar and array classes, the elementary functions and the few
    operations on a number's derivative part."""
    S = Dual
    A = DualArray
    name = "dual"

    def __init__(self):
        self.n = 0                       # directions of the run (set by whoever makes the independent variables)
        self.notes: set[str] = set()     # rules used that are not exact (rules.NOTES)

    def seeds(self, values: list) -> list:
        """The numbers as independent variables: number i moves along direction i."""
        self.n = len(values)
        self.notes = set()
        eye = _np.eye(self.n)
        return [Dual(float(v), eye[i]) for i, v in enumerate(values)]

    def moves(self, x: Any) -> bool:
        return type(x) is Dual and bool(x.d.any())

    def moving(self, *xs: Any) -> bool:
        return any(self.moves(v) for x in xs for v in x)

    def rebase(self, x: Any, v: float) -> Any:
        """The value v with x's derivatives."""
        return Dual(v, x.d) if type(x) is Dual else v

    def implicit(self, g: Any, v: float, slope: float) -> Any:
        """The root v of g(x, p) = 0: dx/dp = -(dg/dp) / (dg/dx), g given at x = v with the derivatives of p."""
        return Dual(v, g.d / -slope) if type(g) is Dual else v

    def slope(self, f: Callable, x: float) -> float:
        """df/dx at x of an f whose other numbers may carry derivatives."""
        n = max(self.n, 1)
        a, b = f(Dual(x, _np.ones(n))), f(x)
        return float((a.d - (b.d if type(b) is Dual else 0.0))[0]) if type(a) is Dual else 0.0

    # name -> (function, slope(x))
    UNARY: dict[str, tuple[Callable, Callable]] = {
        "exp": (_np.exp, _np.exp), "expm1": (_np.expm1, _np.exp), "log": (_np.log, lambda x: 1.0 / x), "log1p": (_np.log1p, lambda x: 1.0 / (1.0 + x)),
        "log10": (_np.log10, lambda x: 1.0 / (x * _math.log(10.0))), "log2": (_np.log2, lambda x: 1.0 / (x * _math.log(2.0))),
        "sin": (_np.sin, _np.cos), "cos": (_np.cos, lambda x: -_np.sin(x)), "tan": (_np.tan, lambda x: 1.0 + _np.tan(x) ** 2),
        "arcsin": (_np.arcsin, lambda x: 1.0 / _np.sqrt(1.0 - x * x)), "arccos": (_np.arccos, lambda x: -1.0 / _np.sqrt(1.0 - x * x)),
        "arctan": (_np.arctan, lambda x: 1.0 / (1.0 + x * x)), "sinh": (_np.sinh, _np.cosh), "cosh": (_np.cosh, _np.sinh),
        "tanh": (_np.tanh, lambda x: 1.0 - _np.tanh(x) ** 2), "abs": (_np.abs, _np.sign), "radians": (_np.radians, lambda x: _np.full_like(x, _math.pi / 180.0, dtype=float)),
        "degrees": (_np.degrees, lambda x: _np.full_like(x, 180.0 / _math.pi, dtype=float)), "square": (_np.square, lambda x: 2.0 * x),
        "sqrt": (_np.sqrt, lambda x: _np.divide(0.5, _np.sqrt(x), out=_np.zeros_like(_np.asarray(x, float)), where=_np.asarray(x) > 0)),
    }

    @classmethod
    def unary(cls, name: str, x: Any) -> Any:
        f, s = cls.UNARY[name]
        return cls.A.of(x).elementwise(f, s)

    @staticmethod
    def multi(f: Callable, xs: list) -> Any:
        """f(list of arrays) for an f that only places entries (concatenate, stack...)."""
        a = [DualArray.of(x) for x in xs]
        v = _np.asarray(f([x.val for x in a]))
        n = next((x.der.shape[-1] for x in a if x.der is not None), None)
        if n is None:
            return DualArray(v)
        d = [None if x.der is None else _np.moveaxis(x.der, -1, 0) for x in a]
        z = [_np.zeros(x.val.shape) for x in a]
        return DualArray(v, _np.stack([_np.asarray(f([z[j] if d[j] is None else d[j][k] for j in range(len(a))])) for k in range(n)], axis=-1))

    @staticmethod
    def where(c, a, b) -> Any:
        a, b = DualArray.of(a), DualArray.of(b)
        c = _np.asarray(c)
        v = _np.where(c, a.val, b.val)
        n = next((x.der.shape[-1] for x in (a, b) if x.der is not None), None)
        if n is None:
            return DualArray(v)
        full = v.shape + (n,)
        def lined(x):
            if x.der is None:
                return 0.0
            t = x.der.reshape((1,) * (v.ndim - x.val.ndim) + x.der.shape)
            return _np.broadcast_to(t, full)
        cc = c.reshape((1,) * (v.ndim - c.ndim) + c.shape)[..., None]
        return DualArray(v, _np.where(cc, lined(a), lined(b))).out() if v.ndim else DualArray(v, _np.where(bool(c), lined(a), lined(b)) * _np.ones(n)).out()

    @staticmethod
    def solve(a, b) -> Any:
        a, b = DualArray.of(a), DualArray.of(b)
        x = _np.linalg.solve(a.val, b.val)
        n = next((q.der.shape[-1] for q in (a, b) if q.der is not None), None)
        if n is None:
            return DualArray(x)
        cols = []
        for k in range(n):
            r = _np.zeros_like(x) if b.der is None else b.der[..., k]
            if a.der is not None:
                r = r - a.der[..., k] @ x
            cols.append(_np.linalg.solve(a.val, r))
        return DualArray(x, _np.stack(cols, axis=-1))


# ----------------------------------------------------------------------------- math

class MathShim:
    """The `math` module; every function takes numbers with or without derivatives."""

    def __init__(self, kit: Any):
        S = kit.S
        for k in ("pi", "e", "inf", "nan", "tau", "gcd", "comb", "factorial", "isqrt", "lcm", "perm"):
            setattr(self, k, getattr(_math, k))

        def value_only(f):
            return lambda *a, **kw: f(*[value(x) for x in a], **{k: value(v) for k, v in kw.items()})
        for k in ("isfinite", "isnan", "isinf", "isclose", "floor", "ceil", "trunc", "ulp"):
            setattr(self, k, value_only(getattr(_math, k)))

        m = _math
        inf = m.inf

        def rule(f, slope):
            def g(x):
                if type(x) is S:
                    return x.chain(f(x.v), slope(x.v))
                return f(x)
            return g

        def sqrt(x, _s=m.sqrt):
            if type(x) is S:
                r = _s(x.v)
                if r > 0.0:
                    return x.chain(r, 0.5 / r)
                return Dual(r, _np.where(x.d == 0.0, 0.0, inf * _np.sign(x.d)))
            return _s(x)
        self.sqrt = sqrt
        self.exp = rule(m.exp, m.exp)
        self.expm1 = rule(m.expm1, m.exp)
        self.log1p = rule(m.log1p, lambda x: 1.0 / (1.0 + x))
        self.log10 = rule(m.log10, lambda x: 1.0 / (x * m.log(10.0)))
        self.log2 = rule(m.log2, lambda x: 1.0 / (x * m.log(2.0)))
        self.sin = rule(m.sin, m.cos)
        self.cos = rule(m.cos, lambda x: -m.sin(x))
        self.tan = rule(m.tan, lambda x: 1.0 + m.tan(x) ** 2)
        self.asin = rule(m.asin, lambda x: 1.0 / m.sqrt(1.0 - x * x) if abs(x) < 1.0 else 0.0)
        self.acos = rule(m.acos, lambda x: -1.0 / m.sqrt(1.0 - x * x) if abs(x) < 1.0 else 0.0)
        self.atan = rule(m.atan, lambda x: 1.0 / (1.0 + x * x))
        self.sinh = rule(m.sinh, m.cosh)
        self.cosh = rule(m.cosh, m.sinh)
        self.tanh = rule(m.tanh, lambda x: 1.0 - m.tanh(x) ** 2)
        self.radians = rule(m.radians, lambda x: m.pi / 180.0)
        self.degrees = rule(m.degrees, lambda x: 180.0 / m.pi)
        self.fabs = lambda x: abs(x) if type(x) is S else m.fabs(x)
        self.gamma = rule(m.gamma, lambda x: _no("math.gamma"))
        self.erf = rule(m.erf, lambda x: 2.0 / m.sqrt(m.pi) * m.exp(-x * x))

        def log(x, base=None):
            if type(x) is S:
                y = x.chain(m.log(x.v), 1.0 / x.v)
                return y if base is None else y / log(base)
            return m.log(x) if base is None else m.log(x) / log(base) if type(base) is S else m.log(x, base)
        self.log = log

        def pow_(x, y):
            return x ** y if type(x) is S or type(y) is S else m.pow(x, y)
        self.pow = pow_

        def hypot(*a):
            if any(type(x) is S for x in a):
                h = m.hypot(*[value(x) for x in a])
                if h == 0.0:
                    return next(x for x in a if type(x) is S).like(0.0)
                d = 0.0
                for x in a:
                    if type(x) is S:
                        d = d + (x.v / h) * x.d
                return Dual(h, d)
            return m.hypot(*a)
        self.hypot = hypot
        self.dist = lambda p, q: hypot(*[a - b for a, b in zip(p, q)])

        def atan2(y, x):
            if type(x) is S or type(y) is S:
                a, b = value(y), value(x)
                r2 = a * a + b * b
                s = next(q for q in (x, y) if type(q) is S)
                if r2 == 0.0:
                    return s.like(m.atan2(a, b))
                d = 0.0
                if type(y) is S:
                    d = d + (b / r2) * y.d
                if type(x) is S:
                    d = d - (a / r2) * x.d
                return Dual(m.atan2(a, b), d)
            return m.atan2(y, x)
        self.atan2 = atan2

        def fsum(xs):
            xs = list(xs)
            if any(type(x) is S for x in xs):
                return Dual(m.fsum(value(x) for x in xs), sum(x.d for x in xs if type(x) is S))
            return m.fsum(xs)
        self.fsum = fsum

        def prod(xs, start=1):
            p = start
            for x in xs:
                p = p * x
            return p
        self.prod = prod
        self.copysign = lambda x, y: (x if m.copysign(1.0, x.v) == m.copysign(1.0, value(y)) else -x) if type(x) is S else m.copysign(x, value(y))
        self.fmod = lambda x, y: x - y * m.trunc(value(x) / value(y)) if type(x) is S or type(y) is S else m.fmod(x, y)
        self.remainder = lambda x, y: x - y * round(value(x) / value(y)) if type(x) is S or type(y) is S else m.remainder(x, y)

    def __getattr__(self, name):
        raise NoRule(f"math.{name} has no derivative rule (rocketstudio.opt.ad.shims)")


def _no(name: str) -> float:
    raise NoRule(f"{name} has no derivative rule (rocketstudio.opt.ad.shims)")


# ----------------------------------------------------------------------------- numpy

VALUE_ONLY = ("isfinite", "isnan", "isinf", "any", "all", "nonzero", "flatnonzero", "argmax", "argmin", "argsort", "searchsorted", "sign", "floor", "ceil", "trunc",
              "rint", "nanargmax", "nanargmin", "shape", "ndim", "size", "array_equal", "allclose", "isclose", "isin", "logical_and", "logical_or", "logical_not",
              "count_nonzero", "signbit", "floor_divide", "less", "greater", "less_equal", "greater_equal", "equal", "not_equal", "lexsort", "digitize")
PLACING = ("ravel", "reshape", "transpose", "roll", "repeat", "tile", "flip", "flipud", "fliplr", "broadcast_to", "squeeze", "expand_dims", "atleast_1d", "atleast_2d",
           "diag", "trace", "take", "delete", "triu", "tril", "swapaxes", "moveaxis", "rot90", "resize")
JOINING = ("concatenate", "stack", "hstack", "vstack", "column_stack", "dstack")
ALIAS = {"absolute": "abs", "fabs": "abs", "asin": "arcsin", "acos": "arccos", "atan": "arctan", "deg2rad": "radians", "rad2deg": "degrees", "conjugate": "conj"}


class _Meta(type):
    def __instancecheck__(cls, x):
        return isinstance(x, cls._real) or isinstance(x, cls._extra)


class _Ufunc:
    """A numpy ufunc with its methods (`np.add.at`, `np.maximum.accumulate`)."""

    def __init__(self, shim, name, call):
        self._shim, self._name, self._call = shim, name, call

    def __call__(self, *a, **kw):
        return self._call(*a, **kw)

    def at(self, target, idx, vals):
        A = self._shim.kit.A
        if not isinstance(target, A):
            if self._shim.active(vals):
                raise NoRule(f"numpy.{self._name}.at into a plain array")
            return getattr(_np, self._name).at(target, idx, vals)
        if self._name != "add":
            raise NoRule(f"numpy.{self._name}.at has no derivative rule")
        idx = _np.asarray(value(idx))
        v = self._shim.broadcast_to(A.of(vals), idx.shape + target.shape[1:])
        for q, i in enumerate(idx.tolist()):
            target[i] = target[i] + (v[q] if isinstance(v, (A, _np.ndarray)) else v)

    def accumulate(self, x, axis=0):
        if not self._shim.active(x):
            return getattr(_np, self._name).accumulate(value(x), axis)
        A = self._shim.kit.A
        a = A.of(x)
        if self._name == "add":
            return a.cumsum(axis)
        if self._name in ("maximum", "minimum") and a.ndim == 1:
            better = (lambda p, q: p > q) if self._name == "maximum" else (lambda p, q: p < q)
            idx, best = [], 0
            for i, v in enumerate(a.val.tolist()):
                best = i if better(v, a.val[best]) else best
                idx.append(best)
            return a[_np.array(idx, dtype=int)]
        raise NoRule(f"numpy.{self._name}.accumulate has no derivative rule")

    def reduce(self, x, axis=0):
        if not self._shim.active(x):
            return getattr(_np, self._name).reduce(value(x), axis)
        a = self._shim.kit.A.of(x)
        return {"add": a.sum, "maximum": a.max, "minimum": a.min}[self._name](axis)

    def outer(self, a, b):
        if not self._shim.active((a, b)):
            return getattr(_np, self._name).outer(value(a), value(b))
        A = self._shim.kit.A
        a, b = A.of(a).ravel(), A.of(b).ravel()
        return self._call(a.reshape(-1, 1), b.reshape(1, -1))


class _Linalg:
    def __init__(self, shim):
        self._shim = shim
        self.LinAlgError = _np.linalg.LinAlgError

    def solve(self, a, b):
        return self._shim.kit.solve(a, b) if self._shim.active((a, b)) else _np.linalg.solve(value(a), value(b))

    def norm(self, x, ord=None, axis=None, keepdims=False):
        if not self._shim.active(x):
            return _np.linalg.norm(value(x), ord, axis, keepdims)
        if ord not in (None, 2):
            raise NoRule("numpy.linalg.norm: only the 2-norm has a derivative rule")
        a = self._shim.kit.A.of(x)
        return self._shim.sqrt((a * a).sum(axis, keepdims))

    def inv(self, a):
        return self.solve(a, _np.eye(len(a))) if self._shim.active(a) else _np.linalg.inv(value(a))

    def __getattr__(self, name):
        f = getattr(_np.linalg, name)

        def g(*a, **kw):
            if self._shim.active(a) or self._shim.active(list(kw.values())):
                raise NoRule(f"numpy.linalg.{name} has no derivative rule (rocketstudio.opt.ad.shims)")
            return f(*[value(x) for x in a], **kw)
        return g


class NumpyShim:
    """The `numpy` module for the differentiated program."""

    def __init__(self, kit: Any, float_cls: type | None = None):
        self.kit = kit
        self._float = float_cls
        A, S = kit.A, kit.S
        self.ndarray = _Meta("ndarray", (), {"_real": _np.ndarray, "_extra": A})
        self.linalg = _Linalg(self)
        for n in VALUE_ONLY:
            setattr(self, n, self._value_only(getattr(_np, n)))
        for n in PLACING:
            setattr(self, n, self._placing(n))
        for n in JOINING:
            setattr(self, n, self._joining(n))
        for n in kit.UNARY:
            setattr(self, n, self._unary(n))
        for k, n in ALIAS.items():
            if n in kit.UNARY:
                setattr(self, k, getattr(self, n))
        for n in ("add", "subtract", "multiply", "divide", "power", "maximum", "minimum", "hypot", "arctan2", "mod"):
            setattr(self, n, _Ufunc(self, n, self._binary(n)))
        self.true_divide, self.fmax, self.fmin, self.atan2, self.remainder, self.pow = self.divide, self.maximum, self.minimum, self.arctan2, self.mod, self.power

    # ---- helpers
    def active(self, x: Any) -> bool:
        """Does x hold a number of the differentiated program?"""
        t = type(x)
        if t is self.kit.S or t is self.kit.A:
            return True
        if t in (list, tuple):
            return any(self.active(v) for v in x)
        return False

    def dt(self, d: Any) -> Any:
        """A dtype argument: the program's `float` is a stand-in class."""
        return float if d is self._float and d is not None else d

    def _value_only(self, f):
        def g(*a, **kw):
            if self.active(a) or self.active(tuple(kw.values())):
                a = [value(self.kit.A.of(x)) if self.active(x) else x for x in a]
                kw = {k: value(self.kit.A.of(x)) if self.active(x) else x for k, x in kw.items()}
            return f(*a, **kw)
        return g

    def _placing(self, name):
        f = getattr(_np, name)

        def g(x, *a, **kw):
            if not self.active(x):
                return f(x, *[value(v) for v in a], **kw)
            return self.kit.A.of(x).structural(lambda v: f(v, *a, **kw)).out()
        return g

    def _joining(self, name):
        f = getattr(_np, name)

        def g(xs, *a, **kw):
            xs = list(xs)
            if not self.active(xs):
                return f(xs, *a, **kw)
            return self.kit.multi(lambda v: f(v, *a, **kw), xs)
        return g

    def _unary(self, name):
        f = getattr(_np, name)

        def g(x, *a, **kw):
            if not self.active(x):
                return f(x, *a, **kw)
            return self.kit.unary(name, x)
        return g

    def _binary(self, name):
        f = getattr(_np, name)
        A = self.kit.A
        import operator
        ops = {"add": operator.add, "subtract": operator.sub, "multiply": operator.mul, "divide": operator.truediv, "power": operator.pow, "mod": operator.mod}

        def g(a, b, *rest, out=None, where=None, **kw):
            if not self.active((a, b)):
                if out is not None:
                    out = value(out)
                return f(value(a), value(b), *rest, **({"out": out} if out is not None else {}), **({"where": where} if where is not None else {}), **kw)
            a, b = A.of(a), A.of(b)
            if where is not None:
                w = value(where)
                safe = self.kit.where(w, b, 1.0) if name == "divide" else b
                return self.kit.where(w, A.of(ops[name](a, safe)), 0.0 if out is None else out)
            if name in ops:
                return ops[name](a, b)
            if name in ("maximum", "minimum"):
                v = f(a.val, b.val)
                pick = (a.val >= b.val) if name == "maximum" else (a.val <= b.val)
                r = A.of(self.kit.where(_np.where(_np.isnan(b.val), False, pick | _np.isnan(a.val)), a, b))
                assert _np.array_equal(r.val, v, equal_nan=True)
                return r.out()
            if name == "hypot":
                return self.kit.hypot(a, b) if hasattr(self.kit, "hypot") else _hypot(A, a, b)
            return self.kit.arctan2(a, b) if hasattr(self.kit, "arctan2") else _arctan2(A, a, b)
        return g

    # ---- making arrays
    def array(self, x, dtype=None, copy=True, ndmin=0, **kw):
        dtype = self.dt(dtype)
        if not self.active(x):
            return _np.array(x, dtype=dtype, ndmin=ndmin, **kw)
        a = self.kit.A.of(x)
        a = a.copy() if a is x else a
        if dtype is not None and not _np.issubdtype(_np.dtype(dtype), _np.floating):
            return a.astype(dtype)
        return a.astype(float) if a.val.dtype != float else a

    def asarray(self, x, dtype=None, **kw):
        dtype = self.dt(dtype)
        if not self.active(x):
            return _np.asarray(x, dtype=dtype, **kw)
        a = self.kit.A.of(x)
        if dtype is not None and not _np.issubdtype(_np.dtype(dtype), _np.floating):
            return a.astype(dtype)
        return a.astype(float) if a.val.dtype != float else a

    asanyarray = ascontiguousarray = asarray

    def _fresh(self, f, shape, dtype, *a):
        dtype = float if dtype is None else self.dt(dtype)
        v = f(value(shape), *a, dtype=dtype)
        return self.kit.A(v) if _np.issubdtype(v.dtype, _np.floating) else v

    def zeros(self, shape, dtype=None):
        return self._fresh(_np.zeros, shape, dtype)

    def ones(self, shape, dtype=None):
        return self._fresh(_np.ones, shape, dtype)

    def empty(self, shape, dtype=None):
        return self._fresh(_np.zeros, shape, dtype)

    def full(self, shape, fill, dtype=None):
        if not self.active(fill):
            v = _np.full(value(shape), fill, dtype=self.dt(dtype))
            return self.kit.A(v) if _np.issubdtype(v.dtype, _np.floating) else v
        a = self.kit.A(_np.zeros(shape))
        a[...] = fill
        return a

    def zeros_like(self, x, dtype=None):
        return self._fresh(_np.zeros, _np.shape(value(self.kit.A.of(x)) if self.active(x) else x), dtype)

    def ones_like(self, x, dtype=None):
        return self._fresh(_np.ones, _np.shape(value(self.kit.A.of(x)) if self.active(x) else x), dtype)

    empty_like = zeros_like

    def full_like(self, x, fill, dtype=None):
        return self.full(_np.shape(value(self.kit.A.of(x)) if self.active(x) else x), fill, dtype)

    def eye(self, n, *a, **kw):
        return self.kit.A(_np.eye(n))

    def arange(self, *a, dtype=None):
        if not self.active(a):
            return _np.arange(*a, dtype=self.dt(dtype))
        start, stop, step = (0.0, a[0], 1.0) if len(a) == 1 else (a[0], a[1], a[2] if len(a) > 2 else 1.0)
        v = _np.arange(*[value(x) for x in a])
        r = self.kit.A.of(_np.arange(len(v), dtype=float)) * step + start
        return _with_values(self.kit, r, v)

    def linspace(self, a, b, num=50, endpoint=True, retstep=False, dtype=None):
        if not self.active((a, b)):
            return _np.linspace(a, b, num, endpoint, retstep, self.dt(dtype))
        v, step = _np.linspace(value(a), value(b), num, endpoint, True)
        f = _np.arange(num) / max((num - 1) if endpoint else num, 1)
        r = _with_values(self.kit, self.kit.A.of(1.0 - f) * a + self.kit.A.of(f) * b, v)
        return (r, (b - a) / max((num - 1) if endpoint else num, 1)) if retstep else r

    def meshgrid(self, *xs, **kw):
        if not self.active(xs):
            return _np.meshgrid(*xs, **kw)
        A = self.kit.A
        idx = _np.meshgrid(*[_np.arange(len(value(A.of(x)))) for x in xs], **kw)
        return [A.of(x)[i] for x, i in zip(xs, idx)]

    def broadcast_arrays(self, *xs):
        if not self.active(xs):
            return _np.broadcast_arrays(*xs)
        shape = _np.broadcast_shapes(*[_np.shape(value(self.kit.A.of(x))) for x in xs])
        return [self.broadcast_to(self.asarray(x), shape) for x in xs]

    # ---- choosing
    def where(self, c, *ab):
        c = value(self.kit.A.of(c)) if self.active(c) else c
        if not ab:
            return _np.where(c)
        if not self.active(ab):
            return _np.where(c, *ab)
        return self.kit.where(c, *ab)

    def clip(self, x, lo=None, hi=None, **kw):
        if not self.active((x, lo, hi)):
            return _np.clip(x, lo, hi)
        v = _np.clip(value(self.kit.A.of(x)), None if lo is None else value(self.kit.A.of(lo)), None if hi is None else value(self.kit.A.of(hi)))
        r = self.kit.A.of(x)
        if lo is not None:
            r = self.kit.where(value(r) < value(self.kit.A.of(lo)), lo, r)
        if hi is not None:
            r = self.kit.where(value(r) > value(self.kit.A.of(hi)), hi, r)
        assert _np.array_equal(value(r), v, equal_nan=True)
        return r if not isinstance(r, self.kit.A) else r.out()

    def nan_to_num(self, x, nan=0.0, posinf=None, neginf=None, copy=True):
        if not self.active(x):
            return _np.nan_to_num(value(x), nan=nan, posinf=posinf, neginf=neginf)
        a = self.kit.A.of(x)
        v = _np.nan_to_num(a.val, nan=nan, posinf=posinf, neginf=neginf)
        return self.kit.where(_np.isfinite(a.val), a, v)

    def append(self, a, b, axis=None):
        if not self.active((a, b)):
            return _np.append(a, b, axis)
        A = self.kit.A
        a, b = A.of(a), A.of(b)
        return self.concatenate([a.ravel(), b.ravel()] if axis is None else [a, b], axis=0 if axis is None else axis)

    def diff(self, x, n=1, axis=-1):
        if not self.active(x):
            return _np.diff(x, n, axis)
        return self.kit.A.of(x).structural(lambda v: _np.diff(v, n, axis))

    def unique(self, x, **kw):
        if not self.active(x):
            return _np.unique(x, **kw)
        if kw:
            raise NoRule("numpy.unique with extra results has no derivative rule")
        a = self.kit.A.of(x).ravel()
        _, i = _np.unique(a.val, return_index=True)
        return a[i]

    def sort(self, x, axis=-1):
        if not self.active(x):
            return _np.sort(x, axis)
        a = self.kit.A.of(x)
        if a.ndim != 1:
            raise NoRule("numpy.sort of a matrix has no derivative rule")
        return a[_np.argsort(a.val, kind="stable")]

    # ---- reducing
    def _reduce(self, name, x, axis, **kw):
        if not self.active(x):
            return getattr(_np, name)(value(x), axis=axis, **kw)
        return getattr(self.kit.A.of(x), name)(axis, **kw)

    def sum(self, x, axis=None, **kw):
        return self._reduce("sum", x, axis, **kw)

    def mean(self, x, axis=None, **kw):
        return self._reduce("mean", x, axis, **kw)

    def max(self, x, axis=None):
        return self._reduce("max", x, axis)

    def min(self, x, axis=None):
        return self._reduce("min", x, axis)

    def cumsum(self, x, axis=None):
        return self._reduce("cumsum", x, axis)

    amax, amin = max, min

    def nanmax(self, x, axis=None):
        if not self.active(x):
            return _np.nanmax(value(x), axis=axis)
        return self.kit.A.of(x).pick(_np.nanargmax, axis)

    def nanmin(self, x, axis=None):
        if not self.active(x):
            return _np.nanmin(value(x), axis=axis)
        return self.kit.A.of(x).pick(_np.nanargmin, axis)

    def ptp(self, x, axis=None):
        return self.max(x, axis) - self.min(x, axis)

    def trapezoid(self, y, x=None, dx=1.0, axis=-1):
        if not self.active((y, x, dx)):
            return _np.trapezoid(value(y), value(x) if x is not None else None, value(dx), axis)
        y = self.kit.A.of(y)
        if y.ndim != 1:
            raise NoRule("numpy.trapezoid of a matrix has no derivative rule")
        d = dx if x is None else self.diff(self.asarray(x))
        return (d * (y[1:] + y[:-1]) / 2.0).sum(0)

    trapz = trapezoid

    # ---- products
    def dot(self, a, b):
        return self.kit.A.of(a).dot(b) if self.active((a, b)) else _np.dot(value(a), value(b))

    matmul = dot

    def outer(self, a, b):
        return self.multiply.outer(a, b)

    def cross(self, a, b, **kw):
        if not self.active((a, b)):
            return _np.cross(value(a), value(b), **kw)
        a, b = self.kit.A.of(a), self.kit.A.of(b)
        i, j = [1, 2, 0], [2, 0, 1]
        return self.kit.A.of(a[..., i] * b[..., j]) - a[..., j] * b[..., i]

    # ---- tables
    def interp(self, x, xp, fp, left=None, right=None, period=None):
        A = self.kit.A
        if not self.active((x, xp, fp, left, right)):
            return _np.interp(value(x), value(xp), value(fp), left, right, period)
        if period is not None:
            raise NoRule("numpy.interp with a period has no derivative rule")
        q, xa, fa = A.of(x), A.of(xp), A.of(fp)
        qv, xv = q.val.astype(float), xa.val
        n = len(xv)
        v = _np.interp(qv, xv, fa.val, None if left is None else value(left), None if right is None else value(right))
        if n == 1:
            r = A.of(self.zeros(qv.shape)) + fa[0]
        else:
            j = _np.clip(_np.searchsorted(xv, qv, side="right") - 1, 0, n - 2)
            x0, x1, f0, f1 = (A.of(a) for a in (xa[j], xa[j + 1], fa[j], fa[j + 1]))
            r = A.of((f1 - f0) / (x1 - x0)) * (q - x0) + f0
            r = self.kit.where(qv >= xv[-1], fa[-1], r)
        r = self.kit.where(qv < xv[0], fa[0] if left is None else left, r)
        r = self.kit.where(qv > xv[-1], fa[-1] if right is None else right, r)
        return _with_values(self.kit, r, _np.asarray(v))

    def gradient(self, f, *x, axis=None, edge_order=1):
        if not self.active((f, x)):
            return _np.gradient(value(f), *[value(q) for q in x], edge_order=edge_order)
        A = self.kit.A
        if len(x) != 1 or edge_order != 1 or A.of(f).ndim != 1:
            raise NoRule("numpy.gradient has a derivative rule only for a curve against its coordinates")
        v = _np.gradient(value(A.of(f)), value(A.of(x[0])))
        f, t = A.of(f), A.of(x[0])
        if t.ndim == 0:
            t = A.of(_np.arange(len(f), dtype=float)) * t
        d1, d2 = A.of(t[1:-1] - t[:-2]), A.of(t[2:] - t[1:-1])
        mid = f[:-2] * (-1.0 * d2 / (d1 * (d1 + d2))) + f[1:-1] * ((d2 - d1) / (d1 * d2)) + f[2:] * (d1 / (d2 * (d1 + d2)))
        r = self.concatenate([A.of((f[1:2] - f[0:1]) / (t[1:2] - t[0:1])), mid, A.of((f[-1:] - f[-2:-1]) / (t[-1:] - t[-2:-1]))])
        return _with_values(self.kit, r, v)

    def round(self, x, decimals=0):
        """The derivative of a rounded number is taken as the number's (see Dual.__round__)."""
        if not self.active(x):
            return _np.round(x, decimals)
        a = self.kit.A.of(x)
        return _with_values(self.kit, a, _np.round(a.val, decimals))

    around = round

    # ---- everything else
    def __getattr__(self, name):
        f = getattr(_np, name)
        if isinstance(f, type) or not callable(f):
            return f

        def g(*a, **kw):
            if self.active(a) or self.active(tuple(kw.values())):
                raise NoRule(f"numpy.{name} has no derivative rule (rocketstudio.opt.ad.shims)")
            return f(*a, **{k: self.dt(v) for k, v in kw.items()})
        return g


def _with_values(kit: Any, r: Any, v: _np.ndarray) -> Any:
    """r with its values replaced by v, numpy's own result (they differ by rounding at most)."""
    return kit.with_values(r, v) if hasattr(kit, "with_values") else (DualArray(v, DualArray.of(r).der)).out()


def _hypot(A, a, b):
    v = _np.hypot(a.val, b.val)
    with _np.errstate(all="ignore"):
        fa = _np.where(v > 0, a.val / _np.where(v > 0, v, 1.0), 0.0)
        fb = _np.where(v > 0, b.val / _np.where(v > 0, v, 1.0), 0.0)
    return DualArray(v, DualArray._sum(_np.shape(v), (fa, a.der), (fb, b.der))).out()


def _arctan2(A, y, x):
    v = _np.arctan2(y.val, x.val)
    r2 = y.val * y.val + x.val * x.val
    r2 = _np.where(r2 > 0, r2, _np.inf)
    return DualArray(v, DualArray._sum(_np.shape(v), (x.val / r2, y.der), (-y.val / r2, x.der))).out()


# ----------------------------------------------------------------------------- the program's float

def float_class(kit: Any) -> type:
    """`float` for the differentiated program: `float(x)` keeps a number's derivatives and `isinstance(x, float)` is true for it."""
    S, A = kit.S, kit.A

    class _FloatMeta(type):
        def __instancecheck__(cls, x):
            return isinstance(x, (builtins.float, S))

        def __call__(cls, x=0.0):
            if type(x) is S:
                return x
            if type(x) is A:
                return x.item()
            return builtins.float(x)

    return _FloatMeta("float", (builtins.float,), {})
