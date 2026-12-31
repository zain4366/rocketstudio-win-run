"""NOZ-01 (T27): nozzle walls by the method of characteristics: minimum-length nozzles and truncated ideal contours.

Steady, irrotational, supersonic flow of a gas with one constant ratio of specific heats, plane or round about the axis. In such a flow two families of
lines (characteristics) cross at the Mach angle mu = asin(1/M) to the flow, whose angle is theta. Along them, with nu the Prandtl-Meyer angle and s the
length along the line (r the distance from the axis; the right-hand sides are zero in plane flow):

    C-  (slope theta - mu)     d(theta + nu) =  sin(mu) sin(theta) / r  ds
    C+  (slope theta + mu)     d(theta - nu) = -sin(mu) sin(theta) / r  ds

A net of both families is marched from the throat (Zucrow and Hoffman, Gas Dynamics; NACA Report 1135 for the relations of one-dimensional flow):

  start      the flow through the throat is taken as plane, uniform and just above Mach 1 (START_MACH = 1.005), as NASA RP-1104 (Tuttle and Blount, 1983)
             does for its perfect bell nozzles. The first C- from the throat's edge to the axis is then straight.
  expansion  the wall turns outwards: at a point (a sharp corner, radius ratio 0) or along a circular arc behind the throat. Each step gives one C- from the
             wall to the axis. It ends with the C- that reaches the axis at the design Mach number.
  turning    from that point of the axis a straight C+ with uniform, parallel flow runs to the lip of the nozzle. Between it and the last C- the net is
             marched upstream; the wall is the line that holds in the mass flow that crosses the last C-.

In plane flow the wall is steepest where the expansion ends. In round flow its angle still grows by a few degrees just behind that point and falls from there: the
wall has an inflection there, as Aldo and Argrow (1993, NASA document 19940019183) report for round minimum-length nozzles ("the axisymmetric contour contains an inflection point just downstream
of the throat").

The wall that comes out turns the flow parallel with no wave left: an ideal contour. With the sharp corner it is the shortest one there is, the
minimum-length nozzle. Cut off before its lip, where the wall has little slope left to give, it is a truncated ideal contour (TIC).

Not in the model: the boundary layer, the curved sonic line behind a rounded throat, a change of gamma along the nozzle, chemistry, and shocks from a wall
that is not smooth. A real nozzle of this kind has its wall moved outwards by the boundary layer's displacement thickness.

All lengths here are in throat radii (half the throat's height in plane flow). contour.py gives them a size.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

START_MACH = 1.005
MACH_MAX = 12.0                          # the largest design Mach number that is tried
LINES = 64                               # C- lines of the expansion for the finished wall
LINES_FAST = 28                          # while a design Mach number is looked for
_TABLE = 4000


class FlowError(ValueError):
    """The flow asked for does not exist or the net could not be marched."""


class OutOfReach(FlowError):
    """No ideal contour has this exit at this length. `side`: "short", "long" or "low" (design Mach number too low); `length` and `mach` are the limit that is met."""

    def __init__(self, side: str, message: str, length: float, mach: float) -> None:
        super().__init__(message)
        self.side, self.length, self.mach = side, length, mach


# ----------------------------------------------------------------------------------------- Prandtl and Meyer

def prandtl_meyer(mach: float, gamma: float) -> float:
    """Angle (rad) through which a flow turns from Mach 1 to `mach` (NACA Report 1135, eq. 171c)."""
    if not gamma > 1.0:
        raise FlowError("the ratio of specific heats must be above 1")
    if not mach >= 1.0:
        raise FlowError(f"the Prandtl-Meyer angle is for supersonic flow; Mach {mach:g} is below 1")
    b, k = math.sqrt(mach * mach - 1.0), math.sqrt((gamma + 1.0) / (gamma - 1.0))
    return k * math.atan(b / k) - math.atan(b)


def prandtl_meyer_limit(gamma: float) -> float:
    """The angle at which the gas would have expanded into a vacuum."""
    return 0.5 * math.pi * (math.sqrt((gamma + 1.0) / (gamma - 1.0)) - 1.0)


def mach_from_prandtl_meyer(angle: float, gamma: float) -> float:
    """The inverse of prandtl_meyer."""
    if not 0.0 <= angle < prandtl_meyer_limit(gamma):
        raise FlowError(f"no flow turns by {math.degrees(angle):g} deg: the limit for this gas is {math.degrees(prandtl_meyer_limit(gamma)):.2f} deg")
    if angle == 0.0:
        return 1.0
    # nu grows as (M^2 - 1)^(3/2) near Mach 1: solve for b = sqrt(M^2 - 1), where Newton's steps are tame; bisection guards them
    k2 = (gamma + 1.0) / (gamma - 1.0)
    k = math.sqrt(k2)
    lo, hi = 0.0, 1.0
    f = lambda b: k * math.atan(b / k) - math.atan(b) - angle            # noqa: E731
    while f(hi) < 0.0:
        lo, hi = hi, hi * 2.0
    b = 0.5 * (lo + hi)
    for _ in range(200):
        v = f(b)
        if v > 0.0:
            hi = b
        else:
            lo = b
        d = 1.0 / (1.0 + b * b / k2) - 1.0 / (1.0 + b * b)
        n = b - v / d if d > 0.0 else math.inf
        n = n if lo < n < hi else 0.5 * (lo + hi)
        if abs(n - b) <= 1e-15 * n:
            b = n
            break
        b = n
    return math.sqrt(1.0 + b * b)


def _pressure(mach: float, g: float) -> float:
    return (1.0 + 0.5 * (g - 1.0) * mach * mach) ** (-g / (g - 1.0))


def _flux(mach: float, g: float) -> float:
    """rho V over its value at Mach 1: one over the area ratio."""
    return mach * ((2.0 / (g + 1.0)) * (1.0 + 0.5 * (g - 1.0) * mach * mach)) ** (-(g + 1.0) / (2.0 * (g - 1.0)))


def area_ratio(mach: float, g: float) -> float:
    return 1.0 / _flux(mach, g)


class _Gas:
    """Mach number and Mach angle from nu by a table, even in nu^(1/3) (Mach number is smooth in it at Mach 1)."""

    def __init__(self, gamma: float, design_mach: float) -> None:
        self.gamma = gamma
        nu = prandtl_meyer(design_mach, gamma)
        top = min(nu * 1.6, 0.4 * nu + 0.6 * prandtl_meyer_limit(gamma))
        self.du = top ** (1.0 / 3.0) / _TABLE
        m = np.array([mach_from_prandtl_meyer((i * self.du) ** 3, gamma) for i in range(0, _TABLE + 1, 40)])
        nu = (np.arange(_TABLE + 1) * self.du) ** 3
        full = np.interp(np.arange(_TABLE + 1), np.arange(0, _TABLE + 1, 40), m)          # a first guess; Newton makes it exact
        full[0] = 1.0
        k2 = (gamma + 1.0) / (gamma - 1.0)
        k = math.sqrt(k2)
        b = np.sqrt(np.maximum(full * full - 1.0, 1e-12))
        for _ in range(12):
            f = k * np.arctan(b / k) - np.arctan(b) - nu
            d = 1.0 / (1.0 + b * b / k2) - 1.0 / (1.0 + b * b)
            b = np.maximum(b - np.where(d > 0, f / np.where(d > 0, d, 1.0), 0.0), 1e-9)
        b[0] = 0.0
        mach = np.sqrt(1.0 + b * b)
        self._mach, self._mu = mach.tolist(), np.arcsin(1.0 / mach).tolist()

    def _at(self, nu: float, table: list) -> float:
        u = (nu if nu > 0.0 else 0.0) ** (1.0 / 3.0) / self.du
        i = int(u)
        if i >= _TABLE:
            if u > _TABLE * 1.02:
                raise FlowError("the flow expands beyond the design Mach number")
            i = _TABLE - 1
        return table[i] + (table[i + 1] - table[i]) * (u - i)

    def mu(self, nu: float) -> float:
        return self._at(nu, self._mu)

    def mach(self, nu: float) -> float:
        return self._at(nu, self._mach)


# ----------------------------------------------------------------------------------------- the net. A point is (x, r, theta, nu, mu)

_sin, _cos, _tan, _hypot = math.sin, math.cos, math.tan, math.hypot
_STEPS = 3


def _cross(gas: _Gas, a: tuple, b: tuple, round_: bool) -> tuple:
    """The point where the C- through `a` meets the C+ through `b`. The C- may be followed upstream (the new point left of `a`)."""
    ax, ar, at, an, am = a
    bx, br, bt, bn, bm = b
    t, n = 0.5 * (at + bt + an - bn), 0.5 * (an + bn + at - bt)
    sa = _sin(am) * _sin(at) / ar if round_ else 0.0
    ta, tb = _tan(at - am), _tan(bt + bm)
    x = r = 0.0
    for k in range(_STEPS + 1):
        if k:
            m = gas.mu(n)
            ta, tb = _tan(0.5 * (at - am + t - m)), _tan(0.5 * (bt + bm + t + m))
        else:
            m = 0.5 * (am + bm)
        x = (ar - br - ta * ax + tb * bx) / (tb - ta)
        r = ar + ta * (x - ax)
        qa = qb = 0.0
        if round_:
            sp = _sin(m) * _sin(t) / r
            sb = _sin(bm) * _sin(bt) / br if br > 1e-9 else sp
            da = _hypot(x - ax, r - ar)
            qa = 0.5 * (sp + sa) * (da if x >= ax else -da)
            qb = 0.5 * (sp + sb) * _hypot(x - bx, r - br)
        jm, jp = at + an + qa, bt - bn - qb
        t, n = 0.5 * (jm + jp), 0.5 * (jm - jp)
    return (x, r, t, n, gas.mu(n))


def _on_axis(gas: _Gas, a: tuple, round_: bool) -> tuple:
    ax, ar, at, an, am = a
    s = _sin(am) * _sin(at) / ar if round_ else 0.0
    n, m, x = an + at, am, ax
    for _ in range(_STEPS + 1):
        x = ax - ar / _tan(0.5 * (at - am - m))
        n = at + an + (s * _hypot(x - ax, ar) * 0.5 * (1.0 + _sin(m) / _sin(am)) if round_ else 0.0)
        m = gas.mu(n)
    return (x, 0.0, 0.0, n, m)


def _foot(prev: list, x: float, r: float, slope: float) -> tuple[int, list]:
    """Where the line of this slope through (x, r) meets the C- line `prev`: (index of the point before, the values there)."""
    f0 = (r - prev[0][1]) - slope * (x - prev[0][0])
    for i in range(len(prev) - 1):
        p, q = prev[i], prev[i + 1]
        f1 = (r - q[1]) - slope * (x - q[0])
        if f0 * f1 <= 0.0 and f0 != f1:
            f = f0 / (f0 - f1)
            return i, [p[k] + f * (q[k] - p[k]) for k in range(5)]
        f0 = f1
    raise FlowError("the net does not close behind the throat")


def _on_arc(gas: _Gas, prev: list, ratio: float, angle: float, round_: bool) -> tuple[tuple, int]:
    """The point of the arc where the wall has this angle, from the C+ that reaches it, and that C+'s foot on the line before."""
    x, r = ratio * _sin(angle), 1.0 + ratio * (1.0 - _cos(angle))
    n = prev[0][3] + (angle - prev[0][2])
    i = 0
    for _ in range(6):
        m = gas.mu(n)
        _, at = _foot(prev, x, r, _tan(angle + m))
        i, at = _foot(prev, x, r, _tan(0.5 * (angle + m + at[2] + at[4])))
        q = 0.0
        if round_:
            q = 0.5 * (_sin(m) * _sin(angle) / r + (_sin(at[4]) * _sin(at[2]) / at[1] if at[1] > 1e-9 else 0.0)) * _hypot(x - at[0], r - at[1])
        n = angle - (at[2] - at[3] - q)
    return (x, r, angle, n, gas.mu(n)), i


def _expand(gas: _Gas, design: float, ratio: float, round_: bool, lines: int) -> list[list]:
    """The C- lines of the expansion, wall to axis, ending with the one that reaches the axis at the design Mach number."""
    g = gas.gamma
    target, first = prandtl_meyer(design, g), prandtl_meyer(START_MACH, g)
    if target <= 2.0 * first:
        raise FlowError(f"the exit Mach number must be above {START_MACH:g}")
    m0 = math.asin(1.0 / START_MACH)
    n0 = max(lines // 2, 8)
    prev = [(i / n0 / _tan(m0), 1.0 - i / n0, 0.0, first, m0) for i in range(n0 + 1)]
    out, angle = [prev], 0.0
    step = target / (4.0 if round_ else 2.0) / lines

    def line(prev: list, a: float) -> list:
        if ratio <= 0.0:
            n = first + a
            pts, start = [(0.0, 1.0, a, n, gas.mu(n))], 0
        else:
            w, start = _on_arc(gas, prev, ratio, a, round_)
            pts = [w]
        for p in prev[start + 1:-1]:
            pts.append(_cross(gas, pts[-1], p, round_))
        pts.append(_cross(gas, pts[-1], prev[-1], round_))
        pts.append(_on_axis(gas, pts[-1], round_))
        return pts

    for k in range(1, 40 * lines):
        nxt = angle + step * min(1.0, (k / 6.0) ** 1.5)
        if nxt >= math.radians(75.0):
            break
        cur = line(prev, nxt)
        if cur[-1][3] >= target:
            lo, hi, flo, fhi = angle, nxt, prev[-1][3] - target, cur[-1][3] - target
            if len(out) > 2 and -flo < 0.5 * (fhi - flo):                  # the last step would be a sliver: its cells near the axis would be bad, so the line before goes
                out.pop()
                prev = out[-1]
            for _ in range(30):
                a = lo - flo * (hi - lo) / (fhi - flo)
                cur = line(prev, a)
                f = cur[-1][3] - target
                if abs(f) < 1e-11:
                    break
                if f > 0:
                    hi, fhi, flo = a, f, flo * 0.5
                else:
                    lo, flo, fhi = a, f, fhi * 0.5
            out.append(cur)
            return out
        out.append(cur)
        prev, angle = cur, nxt
    raise FlowError(f"no wall opens far enough for Mach {design:g} with this gas")


class _Curve:
    """r(x) of a wall whose slope is known at points: the slope is a monotone cubic (Fritsch and Carlson) between them and the radius its integral, so neither the
    radius nor the angle can ripple. What is left between the integral and the radius the mass flow asks for at the end is `gap`; it is spread smoothly."""

    def __init__(self, x: np.ndarray, slope: np.ndarray, r0: float, r1: float) -> None:
        self.x, self.y = x, slope
        h = np.diff(x)
        d = np.diff(slope) / h
        m = np.empty_like(x)
        m[0], m[-1] = d[0], d[-1]
        same = d[1:] * d[:-1] > 0
        w0, w1 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
        with np.errstate(divide="ignore", invalid="ignore"):
            m[1:-1] = np.where(same, (w0 + w1) / (w0 / d[:-1] + w1 / d[1:]), 0.0)
        self.h, self.m = h, m
        self.r = r0 + np.concatenate([[0.0], np.cumsum(h * 0.5 * (slope[:-1] + slope[1:]) + h * h * (m[:-1] - m[1:]) / 12.0)])
        self.gap = float(r1 - self.r[-1])

    def __call__(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(radius, slope)"""
        i = np.clip(np.searchsorted(self.x, x, side="right") - 1, 0, len(self.h) - 1)
        h, s = self.h[i], np.clip((x - self.x[i]) / self.h[i], 0.0, 1.0)
        y0, y1, m0, m1 = self.y[i], self.y[i + 1], self.m[i] * h, self.m[i + 1] * h
        s2, s3, s4 = s * s, s ** 3, s ** 4
        slope = (2 * s3 - 3 * s2 + 1) * y0 + (s3 - 2 * s2 + s) * m0 + (3 * s2 - 2 * s3) * y1 + (s3 - s2) * m1
        r = self.r[i] + h * ((s4 / 2 - s3 + s) * y0 + (s4 / 4 - 2 * s3 / 3 + s2 / 2) * m0 + (s3 - s4 / 2) * y1 + (s4 / 4 - s3 / 3) * m1)
        span = self.x[-1] - self.x[0]
        u = (x - self.x[0]) / span
        return r + self.gap * u * u * (3 - 2 * u), slope + self.gap * 6 * u * (1 - u) / span


@dataclass
class Wall:
    """An ideal contour. Lengths in throat radii; the wall from the throat (x = 0) to the lip, or to where it was cut."""
    gamma: float
    design_mach: float
    round: bool
    arc_ratio: float
    throat_angle: float                      # where the expansion ends: at the corner, or at the end of the arc
    arc: np.ndarray                          # (n, 4): x, r, theta, mach along the arc behind the throat
    turn: np.ndarray                         # (n, 4): the rest of the wall, from the end of the arc to the lip
    axis_mach: float
    mass_error: float                        # mass flow counted across the last C- against the flow through the throat
    curve: _Curve
    points: int = 0

    @property
    def steepest(self) -> tuple[float, float]:
        """(x, angle) where the wall is steepest."""
        i = int(np.argmax(self.turn[:, 2]))
        return float(self.turn[i, 0]), float(self.turn[i, 2])

    @property
    def length(self) -> float:
        return float(self.turn[-1, 0])

    @property
    def lip(self) -> float:
        return float(self.turn[-1, 1])

    def sample(self, x) -> np.ndarray:
        """(n, 4): x, r, theta, mach of the wall behind the arc."""
        x = np.atleast_1d(np.asarray(x, dtype=float))
        r, slope = self.curve(x)
        return np.column_stack([x, r, np.arctan(slope), np.interp(x, self.turn[:, 0], self.turn[:, 3])])

    def thrust(self, length: float | None = None) -> float:
        """Vacuum thrust over chamber pressure and throat area, of the wall up to `length`: the flow through the throat and the pressure on the wall."""
        g, m = self.gamma, START_MACH
        t = self.turn
        if length is not None and length < self.length:
            t = np.vstack([t[t[:, 0] < length], self.sample(length)])
        w = np.vstack([self.arc, t[1:]]) if self.arc_ratio > 0 else t
        p = np.array([_pressure(float(k), g) for k in w[:, 3]])
        a = w[:, 1] ** 2 if self.round else w[:, 1]
        # between two points the pressure follows a power of the area, as it does in the flow
        p0, p1, a0, a1 = p[:-1], p[1:], a[:-1], a[1:]
        with np.errstate(divide="ignore", invalid="ignore"):
            n = -np.log(p1 / p0) / np.log(a1 / a0)
            part = (p1 * a1 - p0 * a0) / (1.0 - n)
        plain = 0.5 * (p0 + p1) * (a1 - a0)
        part = np.where(np.isfinite(part) & (np.abs(n - 1.0) > 1e-3) & (a1 - a0 > 1e-9 * a0) & (np.abs(n) < 50), part, plain)
        return _pressure(m, g) * (1.0 + g * m * m) + float(np.sum(part))


def ideal(gamma: float, design_mach: float, *, arc_ratio: float = 0.0, plane: bool = False, lines: int = LINES) -> Wall:
    """The ideal contour for this gas and exit Mach number. arc_ratio 0 is the minimum-length nozzle, else the radius of the arc behind the throat over the
    throat's radius."""
    if not 1.0 < gamma < 1.7:
        raise FlowError("the ratio of specific heats must be between 1 and 1.7")
    if not START_MACH < design_mach <= MACH_MAX:
        raise FlowError(f"the exit Mach number must be between {START_MACH:g} and {MACH_MAX:g}")
    round_ = not plane
    gas = _Gas(gamma, design_mach)
    net = _expand(gas, design_mach, arc_ratio, round_, lines)
    last = net[-1][::-1]                                                   # from the axis to the wall
    g, md = gamma, math.asin(1.0 / design_mach)
    nd = prandtl_meyer(design_mach, g)

    def flow(p: tuple) -> float:                                           # mass that crosses a C- per unit of its length
        return _flux(gas.mach(p[3]), g) * _sin(p[4]) * (p[1] if round_ else 1.0)
    passed = [0.0]
    for a, b in zip(last, last[1:]):
        passed.append(passed[-1] + 0.5 * (flow(a) + flow(b)) * _hypot(b[0] - a[0], b[1] - a[1]))
    total = passed[-1]
    lip = math.sqrt(2.0 * total / _flux(design_mach, g)) if round_ else total / _flux(design_mach, g)
    length = lip / _sin(md)
    count = 2 * lines
    a = min(1.0, _hypot(last[1][0] - last[0][0], last[1][1] - last[0][1]) * count / length)
    x0 = last[0][0]
    row = [(x0 + q * _cos(md), q * _sin(md), 0.0, nd, md) for q in ((a * (j / count) + (1.0 - a) * (j / count) ** 2) * length for j in range(count + 3))]
    wall = [(x0 + length * _cos(md), lip, 0.0, design_mach)]
    n_points = sum(len(k) for k in net) + len(row)
    for i in range(1, len(last) - 1):
        new, held = [last[i]], passed[i]
        for p in row[1:]:
            q = _cross(gas, p, new[-1], round_)
            d = 0.5 * (flow(new[-1]) + flow(q)) * _hypot(q[0] - new[-1][0], q[1] - new[-1][1])
            b = new[-1]
            new.append(q)
            if held + d >= total:
                f = (total - held) / d
                v = [b[k] + f * (q[k] - b[k]) for k in range(4)]
                wall.append((v[0], v[1], v[2], gas.mach(v[3])))
                break
            held += d
        else:
            raise FlowError("the net does not reach the wall")
        n_points += len(new)
        row = new
    w = last[-1]
    wall.append((w[0], w[1], w[2], gas.mach(w[3])))
    turn = np.array(wall[::-1], dtype=float)
    turn = turn[np.concatenate([[True], np.diff(turn[:, 0]) > 1e-6 * length])]
    turn[-1, 2] = 0.0
    top = int(np.argmax(turn[:, 2]))                                       # plane flow: the corner. Round flow: a little behind it (see the text above)
    smooth = np.concatenate([np.maximum.accumulate(turn[:top, 2]), np.minimum.accumulate(turn[top:, 2])])
    if np.max(np.abs(turn[:, 2] - smooth)) > math.radians(0.1) or np.any(turn[:, 2] < -math.radians(0.02)):
        raise FlowError("the wall found by the net is not smooth")         # what is left out here is the net's own noise, far below a tenth of a degree
    turn[:, 2] = np.maximum(smooth, 0.0)
    curve = _Curve(turn[:, 0], np.tan(turn[:, 2]), float(turn[0, 1]), lip)
    if abs(curve.gap) > 0.01 * lip:
        raise FlowError("the wall found by the net does not hold its mass flow")
    turn[:, 1] = curve(turn[:, 0])[0]
    arc = np.array([(k[0][0], k[0][1], k[0][2], gas.mach(k[0][3])) for k in net], dtype=float)
    through = _flux(START_MACH, g) * (0.5 if round_ else 1.0)
    return Wall(gamma, design_mach, round_, arc_ratio, float(w[2]), arc, turn, gas.mach(net[-1][-1][3]), total / through - 1.0, curve, n_points)


# ----------------------------------------------------------------------------------------- walls of an asked size

def _mach_of_area(area: float, g: float) -> float:
    lo, hi = 1.0, 2.0
    while area_ratio(hi, g) < area:
        lo, hi = hi, hi * 1.5
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if area_ratio(mid, g) < area else (lo, mid)
    return 0.5 * (lo + hi)


def _meet(wall: Wall, x: float, radius: float) -> Wall:
    """The last millionth: the wall goes through (x, radius) exactly."""
    c = wall.curve
    u = (x - c.x[0]) / (c.x[-1] - c.x[0])
    c.gap += (radius - float(c(np.array([x]))[0][0])) / (u * u * (3.0 - 2.0 * u))
    wall.turn[:, 1] = c(wall.turn[:, 0])[0]
    return wall


def _solve(f, a: float, fa: float, b: float, fb: float, tol: float, n: int = 40):
    """Regula falsi (Illinois) for f(x) = (value, thing) between a and b; gives the thing at the root."""
    thing = None
    for _ in range(n):
        x = b - fb * (b - a) / (fb - fa)
        v, thing = f(x)
        if abs(v) <= tol:
            break
        if v * fb < 0.0:
            a, fa = b, fb
        else:
            fa *= 0.5
        b, fb = x, v
    return thing


@lru_cache(maxsize=64)
def minimum_length(gamma: float, exit_radius: float, lines: int = LINES) -> Wall:
    """The round minimum-length nozzle whose exit has this radius (in throat radii)."""
    m = _mach_of_area(exit_radius ** 2, gamma)
    if not START_MACH * 1.05 < m <= MACH_MAX:
        raise FlowError(f"an area ratio of {exit_radius ** 2:.4g} asks for Mach {m:.3g} at the exit; this calculation covers {START_MACH * 1.05:.2f} to {MACH_MAX:g}")

    def f(x: float):
        w = ideal(gamma, x, lines=lines)
        return w.lip / exit_radius - 1.0, w
    a, b = m, m * (1.0 + 1e-3)
    (fa, wa), (fb, _) = f(a), f(b)
    w = wa if abs(fa) <= 1e-7 else _solve(f, a, fa, b, fb, 1e-7, 12)
    return _meet(w, w.length, exit_radius)


@dataclass
class Cut:
    """A truncated ideal contour: an ideal wall and where it ends."""
    wall: Wall
    length: float


def _shortest(gamma: float, exit_radius: float, arc_ratio: float) -> float:
    """The length of the shortest cut there is for this exit: that of the largest design Mach number the calculation takes."""
    for m in (MACH_MAX, 10.0, 8.0, 6.5, 5.5):
        try:
            w = ideal(gamma, m, arc_ratio=arc_ratio, lines=LINES_FAST)
        except FlowError:
            continue
        if w.lip > exit_radius:
            return _where(w, exit_radius)
    raise FlowError("no ideal contour of this gas reaches this exit")


def _where(w: Wall, radius: float) -> float:
    """x where the wall has this radius."""
    if radius <= w.turn[0, 1]:
        raise FlowError("the exit lies on the arc behind the throat")
    lo, hi = float(w.turn[0, 0]), w.length
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if float(w.curve(np.array([mid]))[0][0]) < radius else (lo, mid)
    return 0.5 * (lo + hi)


@lru_cache(maxsize=64)
def truncated(gamma: float, exit_radius: float, length: float | None, arc_ratio: float, design_mach: float | None = None, lines: int = LINES) -> Cut:
    """The ideal contour that has this exit radius at this length; or, with a design Mach number, the length where its contour has the exit radius."""
    least = _mach_of_area(exit_radius ** 2, gamma)
    if not START_MACH * 1.05 < least < MACH_MAX:
        raise FlowError(f"an area ratio of {exit_radius ** 2:.4g} asks for Mach {least:.3g} at the exit; this calculation covers {START_MACH * 1.05:.2f} to {MACH_MAX:g}")
    if design_mach is not None:
        w = ideal(gamma, design_mach, arc_ratio=arc_ratio, lines=lines)
        if w.lip <= exit_radius:
            raise OutOfReach("low", f"the ideal contour for Mach {design_mach:.3g} is only {w.lip / exit_radius:.1%} as wide as this exit", w.length, least)
        x = _where(w, exit_radius)
        return Cut(_meet(w, x, exit_radius), x)

    def f(m: float, n: int):
        w = ideal(gamma, m, arc_ratio=arc_ratio, lines=n)
        if length >= w.length:
            return w.lip / exit_radius - 1.0, w
        return float(w.curve(np.array([length]))[0][0]) / exit_radius - 1.0, w
    # the full ideal nozzle of this exit is the longest one
    a = least
    fa, w = f(a, LINES_FAST)
    if length > w.length * 1.0005:
        raise OutOfReach("long", "the nozzle is longer than the ideal contour of this area ratio, which already turns the flow parallel", w.length, least)
    b = a
    fb = fa
    while fb <= 0.0:
        a, fa = b, fb
        b = min(b * 1.08, MACH_MAX)
        if a >= MACH_MAX:
            raise OutOfReach("short", "no ideal contour is this wide after so short a length", _shortest(gamma, exit_radius, arc_ratio), MACH_MAX)
        try:
            fb, w = f(b, LINES_FAST)
        except FlowError:
            raise OutOfReach("short", "no ideal contour is this wide after so short a length", _where(ideal(gamma, a, arc_ratio=arc_ratio, lines=LINES_FAST), exit_radius), a) from None
    if fa < 0.0:
        w = _solve(lambda m: f(m, LINES_FAST), a, fa, b, fb, 1e-5)
    m = w.design_mach
    (f0, w0) = f(m, lines)
    if abs(f0) > 1e-7:
        m1 = m * (1.0 - math.copysign(2e-3, f0))
        f1, w1 = f(m1, lines)
        for _ in range(12):
            if abs(f1) <= 1e-7 or f1 == f0:
                break
            m, m1, f0 = m1, min(m1 - f1 * (m1 - m) / (f1 - f0), MACH_MAX), f1
            f1, w1 = f(m1, lines)
        if abs(f1) > 1e-4:
            raise FlowError("the design Mach number of this wall could not be found")
        w0 = w1
    x = min(length, w0.length)
    return Cut(_meet(w0, x, exit_radius), x)
