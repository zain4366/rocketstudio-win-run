"""OPT-05 (T30, ADR-033): forward-mode automatic differentiation numbers.

`Dual` is one number with its derivatives along n directions (value v, tangent d of length n); `DualArray` is an array of them
(value array and an array one axis larger). They follow the differentiation rules exactly (no step size): what comes out is the
derivative of the program that ran, to rounding. Comparisons, rounding to integers and look-ups use the value, so a program takes
the same branches with them as with floats, and the values come out bit for bit the same.

Both refuse numpy's own functions (`__array_ufunc__ = None`, no `__float__`): numpy would silently drop the derivatives. The
functions that know them are in `rocketstudio.opt.ad.shims`.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

# a moving number that stands exactly on a fixed limit counts as just above it (see Dual.__lt__); the gradient's caller turns this
# off when it changed a value (rocketstudio.opt.gradients)
TIES = True
_PLAIN = (float, int, np.floating, np.integer)


class Dual:
    """A number with a tangent. `d` is a float array of length n, never None and never changed in place."""
    __slots__ = ("v", "d")
    __array_ufunc__ = None

    def __init__(self, v: float, d: np.ndarray):
        self.v = v
        self.d = d

    # ---- arithmetic
    def __add__(self, o):
        if type(o) is Dual:
            return Dual(self.v + o.v, self.d + o.d)
        if isinstance(o, _PLAIN):
            return Dual(self.v + o, self.d)
        return NotImplemented if not isinstance(o, np.ndarray) else DualArray.of(self) + o

    __radd__ = __add__

    def __sub__(self, o):
        if type(o) is Dual:
            return Dual(self.v - o.v, self.d - o.d)
        if isinstance(o, _PLAIN):
            return Dual(self.v - o, self.d)
        return NotImplemented if not isinstance(o, np.ndarray) else DualArray.of(self) - o

    def __rsub__(self, o):
        if isinstance(o, _PLAIN):
            return Dual(o - self.v, -self.d)
        return NotImplemented if not isinstance(o, np.ndarray) else (-DualArray.of(self)) + o

    def __mul__(self, o):
        if type(o) is Dual:
            return Dual(self.v * o.v, self.v * o.d + o.v * self.d)
        if isinstance(o, _PLAIN):
            return Dual(self.v * o, o * self.d)
        return NotImplemented if not isinstance(o, np.ndarray) else DualArray.of(self) * o

    __rmul__ = __mul__

    def __truediv__(self, o):
        if type(o) is Dual:
            q = self.v / o.v
            return Dual(q, (self.d - q * o.d) / o.v)
        if isinstance(o, _PLAIN):
            return Dual(self.v / o, self.d / o)
        return NotImplemented if not isinstance(o, np.ndarray) else DualArray.of(self) / o

    def __rtruediv__(self, o):
        if isinstance(o, _PLAIN):
            q = o / self.v
            return Dual(q, (-q / self.v) * self.d)
        return NotImplemented if not isinstance(o, np.ndarray) else DualArray.of(o) / self

    def __pow__(self, o):
        if isinstance(o, _PLAIN):
            if o == 2:
                return Dual(self.v ** o, (2.0 * self.v) * self.d)
            if o == 0:
                return Dual(self.v ** o, 0.0 * self.d)
            return Dual(self.v ** o, (o * self.v ** (o - 1)) * self.d if self.v != 0 or o >= 1 else _steep(self.d))
        if type(o) is Dual:
            p = self.v ** o.v
            a = (o.v * self.v ** (o.v - 1.0)) * self.d if self.v != 0 or o.v >= 1 else _steep(self.d)
            return Dual(p, a + (p * math.log(self.v)) * o.d if self.v > 0 else a)
        return NotImplemented

    def __rpow__(self, o):
        if isinstance(o, _PLAIN):
            p = o ** self.v
            return Dual(p, (p * math.log(o)) * self.d if o > 0 else 0.0 * self.d)
        return NotImplemented

    def __mod__(self, o):
        if isinstance(o, _PLAIN):
            return Dual(self.v % o, self.d)
        return self - o * math.floor(self.v / o.v)

    def __floordiv__(self, o):
        return float(self.v // value(o))

    def __rfloordiv__(self, o):
        return float(o // self.v)

    def __neg__(self):
        return Dual(-self.v, -self.d)

    def __pos__(self):
        return self

    def __abs__(self):
        return self if self.v >= 0 else Dual(-self.v, -self.d)

    # ---- the value decides every branch. A number that moves and stands exactly on a fixed limit (a delay of 0 s, `if h > 0`)
    # counts as just above it, so that the branch that knows its derivative is taken: most inputs that stand on a limit stand on
    # their lowest value.
    def __lt__(self, o):
        return self.v < (o.v if type(o) is Dual else o)

    def __le__(self, o):
        if type(o) is Dual:
            return self.v <= o.v
        return self.v < o or (self.v == o and not (TIES and self.d.any()))

    def __gt__(self, o):
        if type(o) is Dual:
            return self.v > o.v
        return self.v > o or (self.v == o and TIES and bool(self.d.any()))

    def __ge__(self, o):
        return self.v >= (o.v if type(o) is Dual else o)

    # A number that moves is not "equal to 1" or "zero": a program that skips a step at the neutral value (`if scale != 1.0`,
    # `x or 0.0`) must not skip it here, or the derivative would be lost with it. Two moving numbers are compared by value.
    def __eq__(self, o):
        if type(o) is Dual:
            return self.v == o.v
        return self.v == o and not self.d.any()

    def __ne__(self, o):
        return not self == o

    def __hash__(self):
        return hash(self.v)

    def __bool__(self):
        return bool(self.v) or bool(self.d.any())

    def __int__(self):
        return int(self.v)

    __trunc__ = __int__

    def __floor__(self):
        return math.floor(self.v)

    def __ceil__(self):
        return math.ceil(self.v)

    def __round__(self, nd=None):
        """Rounding a shown or stored number keeps its derivative (the staircase's own derivative, zero, is of no use)."""
        return round(self.v) if nd is None else Dual(round(self.v, nd), self.d)

    def __format__(self, spec):
        return format(self.v, spec)

    def __str__(self):
        return str(self.v)

    def __repr__(self):
        return f"Dual({self.v!r}, n={len(self.d)})"

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def is_integer(self):
        return float(self.v).is_integer()

    # ---- what the shims need
    @property
    def val(self):
        return self.v

    @property
    def der(self):
        return self.d

    def item(self):
        return self

    @staticmethod
    def make(v: float, d: np.ndarray) -> "Dual":
        return Dual(float(v), d)

    def like(self, v: float) -> "Dual":
        """The value v with no derivative."""
        return Dual(v, np.zeros_like(self.d))

    def chain(self, v: float, slope: float) -> "Dual":
        """f(self) from its value and its slope there."""
        return Dual(v, slope * self.d)



def value(x: Any) -> Any:
    """The plain number or array of x."""
    if type(x) is Dual:
        return x.v
    return getattr(x, "val", x) if getattr(type(x), "__array_ufunc__", 0) is None else x


def _ex(a: np.ndarray, nd: int) -> np.ndarray:
    """A tangent array lined up for broadcasting with values of nd axes (its direction axis stays last)."""
    return a.reshape(a.shape[:-1][:0] + (1,) * (nd - (a.ndim - 1)) + a.shape) if a.ndim - 1 < nd else a


class DualArray:
    """An array with tangents: `val` of any shape, `der` of shape val.shape + (n,) or None (no derivative yet)."""
    __slots__ = ("val", "der")
    __array_ufunc__ = None
    __hash__ = None

    def __init__(self, val: np.ndarray, der: np.ndarray | None = None):
        self.val = val
        self.der = der

    # ---- making
    @staticmethod
    def of(x: Any) -> "DualArray":
        """x (number, array, nested lists) as a DualArray; numbers keep numpy's own type rules."""
        if type(x) is DualArray:
            return x
        if type(x) is Dual:
            return DualArray(np.asarray(x.v), x.d)
        if isinstance(x, (list, tuple)):
            return DualArray._nested(x)
        return DualArray(np.asarray(x))

    @staticmethod
    def _nested(x) -> "DualArray":
        parts = [DualArray.of(v) if isinstance(v, (Dual, DualArray, list, tuple)) else v for v in x]
        if not any(type(p) is DualArray for p in parts):
            return DualArray(np.asarray(x))
        n = next((p.der.shape[-1] for p in parts if type(p) is DualArray and p.der is not None), None)
        vals = np.array([p.val if type(p) is DualArray else p for p in parts])
        if n is None:
            return DualArray(vals)
        der = np.zeros(vals.shape + (n,))
        for i, p in enumerate(parts):
            if type(p) is DualArray and p.der is not None:
                der[i] = p.der
        return DualArray(vals, der)

    def out(self) -> Any:
        """0-d arrays become numbers, as numpy's functions return them."""
        if self.val.ndim:
            return self
        v = self.val[()]
        if self.der is None:
            return v
        return Dual(float(v), self.der)

    def _n(self) -> int | None:
        return None if self.der is None else self.der.shape[-1]

    # ---- shape
    shape = property(lambda s: s.val.shape)
    ndim = property(lambda s: s.val.ndim)
    size = property(lambda s: s.val.size)
    dtype = property(lambda s: s.val.dtype)

    def __len__(self):
        return len(self.val)

    def __iter__(self):
        for i in range(len(self.val)):
            yield self[i]

    def structural(self, f) -> "DualArray":
        """f applied to the values and to the tangents of each direction (f only moves, picks or adds entries)."""
        if self.der is None:
            return DualArray(np.asarray(f(self.val)))
        d = np.moveaxis(self.der, -1, 0)
        return DualArray(np.asarray(f(self.val)), np.stack([np.asarray(f(x)) for x in d], axis=-1))

    def reshape(self, *s):
        s = s[0] if len(s) == 1 and isinstance(s[0], (tuple, list)) else s
        v = self.val.reshape(s)
        return DualArray(v, None if self.der is None else self.der.reshape(v.shape + (self.der.shape[-1],)))

    @property
    def T(self):
        k = self.val.ndim
        return DualArray(self.val.T, None if self.der is None else self.der.transpose(tuple(range(k))[::-1] + (k,)))

    def ravel(self):
        return self.reshape(-1)

    flatten = ravel

    def copy(self):
        return DualArray(self.val.copy(), None if self.der is None else self.der.copy())

    def __deepcopy__(self, memo):
        return self.copy()

    def astype(self, dtype, copy=True):
        if np.issubdtype(np.dtype(dtype), np.floating):
            return DualArray(self.val.astype(dtype), None if self.der is None else self.der.copy())
        return self.val.astype(dtype)

    def tolist(self):
        if self.der is None:
            return self.val.tolist()
        if self.val.ndim == 0:
            return Dual(float(self.val), self.der)
        if self.val.ndim == 1:
            return [Dual(v, d) for v, d in zip(self.val.tolist(), self.der)]
        return [self[i].tolist() for i in range(len(self.val))]

    def item(self):
        return self.reshape(()).out()

    # ---- entries
    @staticmethod
    def _key(k):
        if type(k) is tuple:
            return tuple(value(x) for x in k)
        return value(k)

    def __getitem__(self, k):
        k = DualArray._key(k)
        v = self.val[k]
        if self.der is None:
            return DualArray(v) if isinstance(v, np.ndarray) else v
        if type(k) is tuple:
            if any(x is Ellipsis for x in k):
                d = self.der[k + (slice(None),)]
            else:
                d = self.der[k]
        else:
            d = self.der[k + (slice(None),)] if False else (self.der[k] if k is not Ellipsis else self.der)
        return DualArray(v, d) if isinstance(v, np.ndarray) else Dual(float(v), d)

    def __setitem__(self, k, x):
        k = DualArray._key(k)
        a = DualArray.of(x)
        if a.der is not None and self.der is None:
            self.der = np.zeros(self.val.shape + (a.der.shape[-1],))
        self.val[k] = a.val
        if self.der is not None:
            tgt = self.der[k]
            self.der[k] = 0.0 if a.der is None else np.broadcast_to(_ex(a.der, tgt.ndim - 1), tgt.shape)

    # ---- arithmetic
    @staticmethod
    def _sum(shape, *terms) -> np.ndarray | None:
        """The sum of factor x tangent over the terms that have one, for a result of `shape`."""
        out = None
        nd = len(shape)
        for f, d in terms:
            if d is None:
                continue
            t = _ex(d, nd)
            if f is not None:
                f = np.asarray(f)
                t = f.reshape((1,) * (nd - f.ndim) + f.shape + (1,)) * t if f.ndim else f * t
            out = t if out is None else out + t
        if out is None:
            return None
        full = tuple(shape) + (out.shape[-1],)
        return out if out.shape == full else np.broadcast_to(out, full).copy()

    def _bin(self, o, f, fa, fb, swap=False):
        if not isinstance(o, (Dual, DualArray, np.ndarray) + _PLAIN):
            return NotImplemented
        b = DualArray.of(o)
        a = self
        if swap:
            a, b = b, a
        v = np.asarray(f(a.val, b.val))
        d = DualArray._sum(v.shape, (fa(a.val, b.val, v) if a.der is not None else None, a.der),
                           (fb(a.val, b.val, v) if b.der is not None else None, b.der))
        return DualArray(v, d).out()

    def __add__(self, o):
        return self._bin(o, np.add, lambda a, b, v: None, lambda a, b, v: None)

    __radd__ = __add__

    def __sub__(self, o):
        return self._bin(o, np.subtract, lambda a, b, v: None, lambda a, b, v: -1.0)

    def __rsub__(self, o):
        return self._bin(o, np.subtract, lambda a, b, v: None, lambda a, b, v: -1.0, True)

    def __mul__(self, o):
        return self._bin(o, np.multiply, lambda a, b, v: b, lambda a, b, v: a)

    __rmul__ = __mul__

    def __truediv__(self, o):
        return self._bin(o, np.divide, lambda a, b, v: 1.0 / b, lambda a, b, v: -v / b)

    def __rtruediv__(self, o):
        return self._bin(o, np.divide, lambda a, b, v: 1.0 / b, lambda a, b, v: -v / b, True)

    def __pow__(self, o):
        r = self._bin(o, np.power, _pow_a, _pow_b)
        if type(r) is DualArray and self.der is not None and not np.isfinite(r.der).all():                       # a root of 0: infinite where the 0 moves, nothing where it stays
            still = np.broadcast_to((self.val == 0)[..., None] & (self.der == 0), r.der.shape)
            r.der = np.where(still & np.isnan(r.der), 0.0, r.der)
        return r

    def __rpow__(self, o):
        return self._bin(o, np.power, _pow_a, _pow_b, True)

    def __mod__(self, o):
        return self._bin(o, np.mod, lambda a, b, v: None, lambda a, b, v: -np.floor(a / b))

    def __floordiv__(self, o):
        return np.floor_divide(self.val, value(o))

    def __neg__(self):
        return DualArray(-self.val, None if self.der is None else -self.der)

    def __pos__(self):
        return self

    def __abs__(self):
        return self.elementwise(np.abs, np.sign)

    def __matmul__(self, o):
        return matmul(self, o)

    def __rmatmul__(self, o):
        return matmul(o, self)

    def __iadd__(self, o):
        return self + o

    def elementwise(self, f, slope):
        """f(self) from the value function and the function that gives its slope."""
        v = np.asarray(f(self.val))
        if self.der is None:
            return DualArray(v).out()
        s = np.asarray(slope(self.val))
        return DualArray(v, s[..., None] * self.der if s.ndim else s * self.der).out()

    # ---- comparisons give plain bool arrays
    def __lt__(self, o):
        return self.val < value(o)

    def __le__(self, o):
        return self.val <= value(o)

    def __gt__(self, o):
        return self.val > value(o)

    def __ge__(self, o):
        return self.val >= value(o)

    def __eq__(self, o):                                     # as Dual: an entry that moves equals no fixed number
        e = self.val == value(o)
        return e if self.der is None or type(o) in (Dual, DualArray) else e & ~self.der.any(axis=-1)

    def __ne__(self, o):
        return ~np.asarray(self == o)

    def __bool__(self):
        return bool(self.val) or (self.der is not None and bool(self.der.any()))

    # ---- reductions
    def _axis(self, axis):
        return axis if axis is None or axis >= 0 else axis + self.val.ndim

    def sum(self, axis=None, keepdims=False):
        ax = self._axis(axis)
        v = np.asarray(self.val.sum(axis=ax, keepdims=keepdims))
        if self.der is None:
            return DualArray(v).out()
        d = self.der.reshape(-1, self.der.shape[-1]).sum(axis=0) if ax is None else self.der.sum(axis=ax, keepdims=keepdims)
        if ax is None and keepdims:
            d = d.reshape(v.shape + d.shape)
        return DualArray(v, d).out()

    def mean(self, axis=None):
        n = self.val.size if axis is None else self.val.shape[axis]
        v = np.asarray(self.val.mean(axis=axis))
        s = DualArray.of(self.sum(axis))
        return DualArray(v, None if s.der is None else s.der / n).out()

    def cumsum(self, axis=None):
        a = self if axis is not None or self.val.ndim == 1 else self.ravel()
        ax = 0 if axis is None else a._axis(axis)
        return DualArray(np.cumsum(a.val, axis=ax), None if a.der is None else np.cumsum(a.der, axis=ax))

    def pick(self, arg, axis=None):
        """The entries that `arg` (argmax, nanargmin...) points at."""
        if axis is None:
            return self.ravel()[int(arg(self.val))]
        ax = self._axis(axis)
        i = np.expand_dims(arg(self.val, axis=ax), ax)
        v = np.take_along_axis(self.val, i, ax).squeeze(ax)
        d = None if self.der is None else np.take_along_axis(self.der, i[..., None], ax).squeeze(ax)
        return DualArray(np.asarray(v), d).out()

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

    def dot(self, o):
        return matmul(self, o)

    def __repr__(self):
        return f"DualArray({self.val!r}, n={self._n()})"


def _steep(d):
    """The derivative of a root at 0: infinite in the directions in which the 0 moves, none in the others."""
    return np.where(d == 0, 0.0, np.copysign(math.inf, d))


def _pow_a(a, b, v):
    with np.errstate(all="ignore"):
        s = b * np.power(a, np.asarray(b, float) - 1.0)
    return np.where(np.asarray(b) == 0, 0.0, s)


def _pow_b(a, b, v):
    with np.errstate(all="ignore"):
        return np.where(np.asarray(a) > 0, v * np.log(np.where(np.asarray(a) > 0, a, 1.0)), 0.0)


def matmul(a: Any, b: Any) -> Any:
    """a @ b for vectors and matrices."""
    a, b = DualArray.of(a), DualArray.of(b)
    v = np.asarray(np.dot(a.val, b.val))
    d = None
    if a.der is not None:
        # move the direction axis first, multiply, and move it back last
        d = np.moveaxis(np.stack([np.dot(x, b.val) for x in np.moveaxis(a.der, -1, 0)]), 0, -1)
    if b.der is not None:
        e = np.moveaxis(np.stack([np.dot(a.val, x) for x in np.moveaxis(b.der, -1, 0)]), 0, -1)
        d = e if d is None else d + e
    return DualArray(v, d).out()


def seeds(values: list[float]) -> list[Dual]:
    """The numbers as independent variables: number i moves along direction i."""
    eye = np.eye(len(values))
    return [Dual(float(v), eye[i]) for i, v in enumerate(values)]


def tangent(x: Any, n: int) -> np.ndarray:
    """The derivatives of a result (zeros where it does not depend on any input)."""
    return np.array(x.d, dtype=float) if type(x) is Dual else np.zeros(n)
