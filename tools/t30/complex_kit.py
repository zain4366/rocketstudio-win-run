"""T30: complex-step differentiation of the same solvers, to check the derivatives of rocketstudio.opt.ad (verify_T30 B2).

The twin loader runs the production code with another kind of number: a complex one whose imaginary part is a step of 1e-30. For an
analytic function f(x + ih) = f(x) + ih f'(x) + O(h^2), so Im f / h is the derivative without the subtraction that spoils a finite
difference. No differentiation rule is used: what is multiplied here are complex numbers by Python's and numpy's own arithmetic.
Comparisons use the real part. One input moves per run.
"""

from __future__ import annotations

import cmath
import math
from typing import Any

import numpy as np

from rocketstudio.opt.ad import dual, shims

H = 1e-30
_PLAIN = (float, int, np.floating, np.integer)


def raw(x: Any) -> Any:
    return x.z if type(x) in (Cx, CxArray) else x


def real(x: Any) -> Any:
    if type(x) is Cx:
        return x.z.real
    if type(x) is CxArray:
        return x.val
    return x


class Cx:
    __slots__ = ("z",)
    __array_ufunc__ = None

    def __init__(self, z):
        self.z = complex(z)

    @property
    def v(self):
        return self.z.real

    val = v

    def chain(self, *a):
        raise NotImplementedError

    def _op(self, o, f):
        if type(o) is Cx or isinstance(o, _PLAIN):
            return Cx(f(self.z, raw(o)))
        return NotImplemented if not isinstance(o, np.ndarray) else CxArray(np.asarray(f(self.z, o)))

    def __add__(self, o):
        return self._op(o, lambda a, b: a + b)

    __radd__ = __add__

    def __sub__(self, o):
        return self._op(o, lambda a, b: a - b)

    def __rsub__(self, o):
        return self._op(o, lambda a, b: b - a)

    def __mul__(self, o):
        return self._op(o, lambda a, b: a * b)

    __rmul__ = __mul__

    def __truediv__(self, o):
        return self._op(o, lambda a, b: a / b)

    def __rtruediv__(self, o):
        return self._op(o, lambda a, b: b / a)

    def __pow__(self, o):
        if type(o) is int and 0 <= o <= 8:
            z = 1.0
            for _ in range(o):
                z = z * self.z
            return Cx(z)
        if self.z == 0:
            return Cx(0.0 if real(o) > 0 else 1.0)
        return Cx(cmath.exp(raw(o) * cmath.log(self.z))) if self.z.real > 0 else Cx(self.z ** raw(o))

    def __rpow__(self, o):
        return Cx(cmath.exp(self.z * math.log(o)))

    def __mod__(self, o):
        return self - o * math.floor(self.v / real(o))

    def __floordiv__(self, o):
        return float(self.v // real(o))

    def __neg__(self):
        return Cx(-self.z)

    def __pos__(self):
        return self

    def __abs__(self):
        return self if self.v >= 0 else Cx(-self.z)

    def __lt__(self, o):
        return self.v < real(o)

    def __le__(self, o):
        if type(o) is Cx:
            return self.v <= o.v
        return self.v < o or (self.v == o and not (dual.TIES and self.z.imag != 0))

    def __gt__(self, o):
        if type(o) is Cx:
            return self.v > o.v
        return self.v > o or (self.v == o and dual.TIES and self.z.imag != 0)

    def __ge__(self, o):
        return self.v >= real(o)

    def __eq__(self, o):
        return self.v == o.v if type(o) is Cx else self.v == o and self.z.imag == 0

    def __ne__(self, o):
        return not self == o

    def __hash__(self):
        return hash(self.v)

    def __bool__(self):
        return self.z != 0

    def __int__(self):
        return int(self.v)

    __trunc__ = __int__

    def __floor__(self):
        return math.floor(self.v)

    def __ceil__(self):
        return math.ceil(self.v)

    def __round__(self, nd=None):
        return round(self.v) if nd is None else Cx(complex(round(self.v, nd), self.z.imag))

    def __format__(self, spec):
        return format(self.v, spec)

    def __str__(self):
        return str(self.v)

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def item(self):
        return self


def _key(k):
    return tuple(real(x) for x in k) if type(k) is tuple else real(k)


class CxArray:
    __slots__ = ("z",)
    __array_ufunc__ = None
    __hash__ = None

    def __init__(self, z):
        self.z = np.asarray(z)
        if self.z.dtype != complex:
            self.z = self.z.astype(complex)

    @staticmethod
    def of(x):
        if type(x) is CxArray:
            return x
        if type(x) is Cx:
            return CxArray(np.asarray(x.z))
        if isinstance(x, (list, tuple)):
            return CxArray(np.array([CxArray.of(v).z if isinstance(v, (Cx, CxArray, list, tuple)) else v for v in x], dtype=complex))
        return CxArray(np.asarray(x))

    val = property(lambda s: s.z.real)
    der = property(lambda s: s.z.imag / H)
    shape = property(lambda s: s.z.shape)
    ndim = property(lambda s: s.z.ndim)
    size = property(lambda s: s.z.size)
    dtype = property(lambda s: np.dtype(float))
    T = property(lambda s: CxArray(s.z.T))

    def out(self):
        return self if self.z.ndim else Cx(self.z[()])

    def __len__(self):
        return len(self.z)

    def __iter__(self):
        for i in range(len(self.z)):
            yield self[i]

    def structural(self, f):
        return CxArray(f(self.z.real) + 1j * f(self.z.imag))

    def reshape(self, *s):
        return CxArray(self.z.reshape(*s))

    def ravel(self):
        return CxArray(self.z.reshape(-1))

    flatten = ravel

    def copy(self):
        return CxArray(self.z.copy())

    def __deepcopy__(self, memo):
        return self.copy()

    def astype(self, dtype, copy=True):
        return self.copy() if np.issubdtype(np.dtype(dtype), np.floating) else self.val.astype(dtype)

    def tolist(self):
        return Cx(self.z[()]) if self.z.ndim == 0 else [Cx(v) for v in self.z] if self.z.ndim == 1 else [self[i].tolist() for i in range(len(self.z))]

    def item(self):
        return Cx(self.z.reshape(()).item())

    def __getitem__(self, k):
        v = self.z[_key(k)]
        return CxArray(v) if isinstance(v, np.ndarray) else Cx(v)

    def __setitem__(self, k, x):
        self.z[_key(k)] = CxArray.of(x).z

    def _op(self, o, f):
        return CxArray(f(self.z, CxArray.of(o).z)).out() if isinstance(o, (Cx, CxArray, np.ndarray) + _PLAIN) else NotImplemented

    def __add__(self, o):
        return self._op(o, np.add)

    __radd__ = __iadd__ = __add__

    def __sub__(self, o):
        return self._op(o, np.subtract)

    def __rsub__(self, o):
        return self._op(o, lambda a, b: b - a)

    def __mul__(self, o):
        return self._op(o, np.multiply)

    __rmul__ = __mul__

    def __truediv__(self, o):
        return self._op(o, np.divide)

    def __rtruediv__(self, o):
        return self._op(o, lambda a, b: b / a)

    def __pow__(self, o):
        if type(o) is int and 0 <= o <= 8:
            r = CxArray(np.ones(self.shape))
            for _ in range(o):
                r = CxArray(r.z * self.z)
            return r.out()
        z, p = np.broadcast_arrays(self.z, CxArray.of(o).z)
        with np.errstate(all="ignore"):
            return CxArray(np.where(z == 0, np.where(p == 0, 1.0, 0.0), np.exp(p * np.log(np.where(z == 0, 1.0, z))))).out()

    def __rpow__(self, o):
        return CxArray(np.exp(self.z * np.log(raw(o)))).out()

    def __mod__(self, o):
        return self - o * np.floor(self.val / real(o))

    def __neg__(self):
        return CxArray(-self.z)

    def __pos__(self):
        return self

    def __abs__(self):
        return CxArray(np.where(self.val >= 0, self.z, -self.z))

    def __matmul__(self, o):
        return CxArray(np.dot(self.z, CxArray.of(o).z)).out()

    dot = __matmul__

    def __rmatmul__(self, o):
        return CxArray(np.dot(CxArray.of(o).z, self.z)).out()

    def __lt__(self, o):
        return self.val < real(o)

    def __le__(self, o):
        return self.val <= real(o)

    def __gt__(self, o):
        return self.val > real(o)

    def __ge__(self, o):
        return self.val >= real(o)

    def __eq__(self, o):
        e = self.val == real(o)
        return e if type(o) in (Cx, CxArray) else e & (self.z.imag == 0)

    def __ne__(self, o):
        return ~np.asarray(self == o)

    def __bool__(self):
        return bool(self.z)

    def sum(self, axis=None, keepdims=False):
        return CxArray(self.z.real.sum(axis=axis, keepdims=keepdims) + 1j * self.z.imag.sum(axis=axis, keepdims=keepdims)).out()

    def mean(self, axis=None):
        return CxArray(self.z.mean(axis=axis)).out()

    def cumsum(self, axis=None):
        return CxArray(np.cumsum(self.z, axis=axis))

    def pick(self, arg, axis=None):
        if axis is None:
            return self.ravel()[int(arg(self.val))]
        i = np.expand_dims(arg(self.val, axis=axis), axis)
        return CxArray(np.take_along_axis(self.z, i, axis).squeeze(axis)).out()

    def max(self, axis=None):
        return self.pick(np.argmax, axis)

    def min(self, axis=None):
        return self.pick(np.argmin, axis)

    def argmax(self, axis=None):
        return self.val.argmax(axis)

    def argmin(self, axis=None):
        return self.val.argmin(axis)

    def any(self, axis=None):
        return self.val.any(axis)

    def all(self, axis=None):
        return self.val.all(axis)


class ComplexKit:
    S, A, name = Cx, CxArray, "complex"
    UNARY = {k: getattr(np, k) for k in ("exp", "expm1", "log", "log1p", "log10", "log2", "sin", "cos", "tan", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
                                         "square", "sqrt")}
    UNARY.update(abs=lambda z: np.where(z.real >= 0, z, -z), radians=lambda z: z * (math.pi / 180.0), degrees=lambda z: z * (180.0 / math.pi))

    def __init__(self):
        self.n, self.notes, self.math = 1, set(), ComplexMath()

    def seeds(self, values, i):
        return [Cx(complex(v, H if j == i else 0.0)) for j, v in enumerate(values)]

    def moves(self, x):
        return type(x) is Cx and x.z.imag != 0

    def moving(self, *xs):
        return any(self.moves(v) for x in xs for v in x)

    def rebase(self, x, v):
        return Cx(complex(v, x.z.imag)) if type(x) is Cx else v

    def implicit(self, g, v, slope):
        return Cx(complex(v, -g.z.imag / slope)) if type(g) is Cx else v

    def slope(self, f, x):
        a, b = f(Cx(complex(x, H))), f(x)
        return (a.z.imag - (b.z.imag if type(b) is Cx else 0.0)) / H if type(a) is Cx else 0.0

    @classmethod
    def unary(cls, name, x):
        return CxArray(cls.UNARY[name](CxArray.of(x).z)).out()

    @staticmethod
    def multi(f, xs):
        return CxArray(f([CxArray.of(x).z for x in xs]))

    @staticmethod
    def where(c, a, b):
        return CxArray(np.where(c, CxArray.of(a).z, CxArray.of(b).z)).out()

    @staticmethod
    def solve(a, b):
        return CxArray(np.linalg.solve(CxArray.of(a).z, CxArray.of(b).z))

    @staticmethod
    def hypot(a, b):
        return CxArray(np.sqrt(a.z * a.z + b.z * b.z)).out()

    @staticmethod
    def arctan2(y, x):
        """The angle of (x, y): atan2 is not analytic as written, its angle is that of the arctangent of y / x."""
        r2 = x.val ** 2 + y.val ** 2
        return CxArray(np.arctan2(y.val, x.val) + 1j * (x.val * y.z.imag - y.val * x.z.imag) / np.where(r2 > 0, r2, np.inf)).out()

    @staticmethod
    def with_values(r, v):
        return CxArray(np.asarray(v, float) + 1j * CxArray.of(r).z.imag).out()


class ComplexMath(shims.MathShim):
    """`math` by `cmath`."""

    def __init__(self):
        super().__init__(ComplexKit)
        for name in ("sqrt", "exp", "log10", "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh"):
            setattr(self, name, self._both(getattr(math, name), getattr(cmath, name)))
        self.expm1 = self._both(math.expm1, lambda z: complex(math.expm1(z.real), z.imag * math.exp(z.real)))
        self.log1p = self._both(math.log1p, lambda z: cmath.log(1.0 + z))
        self.log2 = self._both(math.log2, lambda z: cmath.log(z) / math.log(2.0))
        self.radians = self._both(math.radians, lambda z: z * (math.pi / 180.0))
        self.degrees = self._both(math.degrees, lambda z: z * (180.0 / math.pi))
        self.isfinite = lambda x: math.isfinite(real(x))
        self.isnan = lambda x: math.isnan(real(x))
        self.isinf = lambda x: math.isinf(real(x))
        self.floor = lambda x: math.floor(real(x))
        self.ceil = lambda x: math.ceil(real(x))
        self.trunc = lambda x: math.trunc(real(x))
        self.isclose = lambda a, b, **kw: math.isclose(real(a), real(b), **kw)
        self.fabs = abs

        def log(x, base=None):
            y = Cx(cmath.log(x.z)) if type(x) is Cx else math.log(x)
            return y if base is None else y / log(base)
        self.log = log

        def hypot(*a):
            if not any(type(x) is Cx for x in a):
                return math.hypot(*a)
            return Cx(cmath.sqrt(sum(raw(x) * raw(x) for x in a)))
        self.hypot = hypot

        def atan2(y, x):
            if type(x) is not Cx and type(y) is not Cx:
                return math.atan2(y, x)
            a, b = complex(raw(y)), complex(raw(x))
            t = cmath.atan(a / b) if abs(b.real) >= abs(a.real) and b != 0 else -cmath.atan(b / a) if a != 0 else 0j       # their real parts differ by a constant
            return Cx(complex(math.atan2(a.real, b.real), t.imag))
        self.atan2 = atan2
        self.fsum = lambda xs: (lambda v: Cx(complex(math.fsum(real(x) for x in v), math.fsum(raw(x).imag for x in v if type(x) is Cx))) if any(type(x) is Cx for x in v)
                                else math.fsum(v))(list(xs))
        self.copysign = lambda x, y: (x if math.copysign(1.0, real(x)) == math.copysign(1.0, real(y)) else -x) if type(x) is Cx else math.copysign(x, real(y))
        self.fmod = lambda x, y: x - y * math.trunc(real(x) / real(y)) if Cx in (type(x), type(y)) else math.fmod(x, y)
        self.remainder = lambda x, y: x - y * round(real(x) / real(y)) if Cx in (type(x), type(y)) else math.remainder(x, y)

    @staticmethod
    def _both(plain, cplx):
        return lambda x: Cx(cplx(x.z)) if type(x) is Cx else plain(x)
