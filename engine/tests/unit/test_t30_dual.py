"""T30 (OPT-05): numbers that carry their derivatives. Every rule is compared with the derivative written by hand or with central differences, and the values with ordinary numbers."""

from __future__ import annotations

import math

import numpy as np
import pytest

from rocketstudio.opt.ad import shims
from rocketstudio.opt.ad.dual import Dual, DualArray, value

KIT = shims.DualKit()
M, N = shims.MathShim(KIT), shims.NumpyShim(KIT, shims.float_class(KIT))


def slopes(f, *xs):
    """(value, derivatives) of f at xs, all numbers moving."""
    r = f(*KIT.seeds(list(xs)))
    return value(r), np.asarray(r.d)


@pytest.mark.parametrize("f, x, y, want", [
    (lambda a, b: a + 2.0 * b - 1.0, 3.0, 4.0, (1.0, 2.0)),
    (lambda a, b: 5.0 - a * b, 3.0, 4.0, (-4.0, -3.0)),
    (lambda a, b: a / b, 3.0, 4.0, (0.25, -3.0 / 16.0)),
    (lambda a, b: 2.0 / a + b, 4.0, 1.0, (-0.125, 1.0)),
    (lambda a, b: a ** 3 + b ** 0.5, 2.0, 9.0, (12.0, 1.0 / 6.0)),
    (lambda a, b: a ** b, 2.0, 3.0, (12.0, 8.0 * math.log(2.0))),
    (lambda a, b: 2.0 ** a + b, 3.0, 0.0, (8.0 * math.log(2.0), 1.0)),
    (lambda a, b: abs(a) * b, -3.0, 2.0, (-2.0, 3.0)),
    (lambda a, b: (a % 2.0) * b, 7.5, 1.0, (1.0, 1.5)),
    (lambda a, b: -(+a) + b, 1.0, 1.0, (-1.0, 1.0)),
])
def test_arithmetic(f, x, y, want):
    v, d = slopes(f, x, y)
    assert v == pytest.approx(f(x, y), rel=1e-15) and d == pytest.approx(want, rel=1e-14)


@pytest.mark.parametrize("name, x", [("sqrt", 2.0), ("exp", 0.3), ("log", 0.7), ("log10", 3.0), ("sin", 0.4), ("cos", 0.4), ("tan", 0.4), ("asin", 0.3), ("acos", 0.3), ("atan", 1.3), ("sinh", 0.5), ("cosh", 0.5), ("tanh", 0.5), ("radians", 30.0), ("degrees", 0.5)])
def test_functions_of_one_number(name, x):
    f, h = getattr(math, name), 1e-6
    v, d = slopes(getattr(M, name), x)
    assert v == f(x) and d[0] == pytest.approx((f(x + h) - f(x - h)) / (2 * h), rel=1e-8)


def test_functions_of_two_numbers():
    v, d = slopes(M.hypot, 3.0, 4.0)
    assert v == 5.0 and d == pytest.approx([0.6, 0.8])
    v, d = slopes(M.atan2, 1.0, 2.0)
    assert v == math.atan2(1.0, 2.0) and d == pytest.approx([0.4, -0.2])


def test_a_function_without_a_rule_is_refused_and_not_silently_wrong():
    x, = KIT.seeds([0.5])
    with pytest.raises(shims.NoRule, match="lgamma"):
        M.lgamma(x)
    with pytest.raises(shims.NoRule, match="prod"):
        N.prod(N.array([x, x]))
    assert float(N.prod(N.array([2.0, 3.0]))) == 6.0                         # numbers that do not move go through as they are


def test_a_number_that_moves_equals_no_fixed_number():
    """Production code tests a factor with `== 1.0` to skip work: a factor of 1 that is being differentiated must not be skipped."""
    a, = KIT.seeds([1.0])
    assert not a == 1.0 and a != 1.0 and a > 1.0 and not a <= 1.0 and not a < 1.0                 # it counts as just above, where its slope is known
    assert Dual(1.0, np.zeros(1)) == 1.0


def test_a_root_is_differentiated_by_the_implicit_function():
    """x^2 = p at p = 9: dx/dp = 1/6, whatever found the root."""
    p, = KIT.seeds([9.0])
    x = KIT.implicit(3.0 * 3.0 - p, 3.0, 6.0)
    assert x.v == 3.0 and x.d[0] == pytest.approx(1.0 / 6.0)


@pytest.mark.parametrize("f", [
    lambda n, x: n.sum(x * x), lambda n, x: n.cumsum(x)[2] * x[0], lambda n, x: n.max(x) * n.min(x), lambda n, x: n.interp(0.4, x, n.array([1.0, 2.0, 4.0])), lambda n, x: n.interp(x[0] + 0.3, n.array([0.0, 0.5, 2.0]), x),
    lambda n, x: n.dot(x, x[::-1]), lambda n, x: n.linalg.norm(x), lambda n, x: n.sum(n.where(x > 0.4, x ** 2, 3.0 * x)), lambda n, x: n.sum(n.sqrt(x) * n.exp(-x)), lambda n, x: n.concatenate([x, 2.0 * x])[4] * x[1],
    lambda n, x: n.linalg.solve(n.array([[x[0], 1.0], [0.0, x[1]]]), n.array([x[2], 1.0]))[0], lambda n, x: n.sum(n.outer(x, x)), lambda n, x: n.trapezoid(x * x, n.array([0.0, 1.0, 3.0])), lambda n, x: n.sum(n.clip(x, 0.3, 0.6)),
    lambda n, x: n.arctan2(x[0], x[1]) + n.hypot(x[1], x[2]), lambda n, x: n.sum(n.diff(x) ** 2), lambda n, x: n.mean(x) * x[2]],
    ids=["sum", "cumsum", "max_min", "interp_x", "interp_y", "dot", "norm", "where", "elementwise", "concatenate", "solve", "outer", "trapezoid", "clip", "arctan2", "diff", "mean"])
def test_arrays(f):
    x0 = np.array([0.25, 0.5, 0.9])
    r = f(N, N.array(KIT.seeds(list(x0))))
    assert float(value(r)) == pytest.approx(float(f(np, x0)), rel=1e-14)
    h = 1e-6
    want = [(f(np, x0 + h * e) - f(np, x0 - h * e)) / (2 * h) for e in np.eye(3)]
    assert np.asarray(r.d) == pytest.approx(np.array(want, float), rel=1e-7, abs=1e-9)


def test_an_array_keeps_its_derivatives_through_indexing_and_copies():
    x = N.array(KIT.seeds([1.0, 2.0, 3.0]))
    y = x.copy()
    y[1] = 7.0
    assert isinstance(x, DualArray) and value(y[1]) == 7.0 and not KIT.moves(y[1])
    assert value(x[1]) == 2.0 and list(x[1].d) == [0.0, 1.0, 0.0] and list(y[2].d) == [0.0, 0.0, 1.0]
    assert [value(v) for v in x[x > 1.5]] == [2.0, 3.0]
