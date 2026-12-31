"""NOZ-05, NOZ-06 (T27): the nozzle as a solid of revolution, for the 3-D preview and for STEP and STL files.

Two solids can be made from a solved contour:
  gas   what the gas fills: from the inlet plane (or the front of the chamber) to the exit plane, down to the axis. It is the shape a mould or a tool needs.
  wall  a wall of one thickness around the gas: its outer face is the inner wall moved outwards by the thickness, measured square to the wall. Where two moved
        pieces would cross (behind a throat whose arcs are smaller than the wall is thick) the outer one of them counts, as if a ball of that radius had been
        rolled along the inner wall. Both ends are cut square to the axis.
Nothing else is made up: no flange, no thread, no groove, no tolerance.

The profile keeps what each piece is: a straight line becomes a cylinder or a cone in the STEP file, an arc a ring surface, the parabola of a bell stays that
parabola, and the two contours by characteristics are cubic splines through their points. The STL and the preview are the same profile cut into short lines
and turned in steps.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Mapping

import numpy as np

from ..core.appinfo import app_ref
from ..design import mesh as M
from ..design.meshfiles import stl_bytes
from ..io import step_min

KINDS = ("gas", "wall")
AROUND = {"view": 96, "file": 180}
ARC_STEP = {"view": math.radians(6.0), "file": math.radians(2.0)}
CURVE_POINTS = {"view": 40, "file": 70}
SPLINE_POINTS = 60                       # of the wall's points that a spline of the STEP file goes through
WALL_MIN, WALL_MAX = 1e-5, 1.0           # m


class SolidError(ValueError):
    def __init__(self, code: str, message: str, *, why: str = "", fix: str = "", field: str = "") -> None:
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


@dataclass
class Piece:
    """One piece of a wall, a graph r(x) from x0 to x1. `seg` cuts out a part of it as a segment of io/step_min.py, `pts` as points."""
    x0: float
    x1: float
    r: Callable[[np.ndarray], np.ndarray]
    slope: Callable[[float], float]
    seg: Callable[[float, float], tuple]
    pts: Callable[[float, float, str], np.ndarray]
    kind: str


def _line(xa: float, ra: float, xb: float, rb: float) -> Piece:
    m = (rb - ra) / (xb - xa)
    r = lambda x: ra + m * (np.asarray(x, dtype=float) - xa)                      # noqa: E731
    at = lambda x: ra if x == xa else rb if x == xb else float(r(x))               # noqa: E731  (the ends stay exact)
    return Piece(xa, xb, r, lambda x: m, lambda a, b: ("line", (a, at(a)), (b, at(b))), lambda a, b, d: np.array([[a, at(a)], [b, at(b)]]), "line")


def _arc(xc: float, rc: float, rad: float, a0: float, a1: float, below: bool) -> Piece:
    """Part of a circle: the angle from the vertical through its centre runs from a0 to a1 (positive aft); `below`: the part under the centre."""
    s = -1.0 if below else 1.0
    xa, xb = xc + rad * math.sin(a0), xc + rad * math.sin(a1)

    def r(x):
        return rc + s * np.sqrt(np.maximum(rad * rad - (np.asarray(x, dtype=float) - xc) ** 2, 0.0))

    def slope(x: float) -> float:
        t = math.asin(max(-1.0, min(1.0, (x - xc) / rad)))
        return -s * math.tan(t)

    def pts(a: float, b: float, detail: str) -> np.ndarray:
        t0, t1 = (math.asin(max(-1.0, min(1.0, (v - xc) / rad))) for v in (a, b))
        t = np.linspace(t0, t1, max(2, int(math.ceil(abs(t1 - t0) / ARC_STEP[detail])) + 1))
        q = np.column_stack([xc + rad * np.sin(t), rc + s * rad * np.cos(t)])
        q[0, 0], q[-1, 0] = a, b
        return q
    return Piece(xa, xb, r, slope, lambda a, b: ("arc", (a, float(r(a))), (b, float(r(b))), (xc, rc), rad), pts, "arc")


def _spline_segment(x: np.ndarray, r: np.ndarray, s0: float, s1: float) -> tuple:
    """A cubic spline r(x) through the points with these end slopes, as a B-spline curve of the STEP file."""
    from scipy.interpolate import make_interp_spline
    span = float(x[-1] - x[0])
    u = (x - x[0]) / span
    b = make_interp_spline(u, r, k=3, bc_type=([(1, s0 * span)], [(1, s1 * span)]))
    t, c = b.t, b.c
    g = (t[1:len(c) + 1] + t[2:len(c) + 2] + t[3:len(c) + 3]) / 3.0            # the poles of x(u) = x0 + u span
    poles = [(float(x[0] + a * span), float(v)) for a, v in zip(g, c)]
    poles[0], poles[-1] = (float(x[0]), float(r[0])), (float(x[-1]), float(r[-1]))
    knots, mults = np.unique(t, return_counts=True)
    return ("spline", poles[0], poles[-1], 3, poles, [float(k) for k in knots], [int(m) for m in mults])


def _curve(x: np.ndarray, r: np.ndarray, s0: float, s1: float, exact: tuple | None = None) -> Piece:
    """A smooth wall through points with the slopes at its ends; `exact` its own segment when the whole of it is used (the bell's parabola)."""
    from scipy.interpolate import CubicSpline
    c = CubicSpline(x, r, bc_type=((1, s0), (1, s1)))
    d = c.derivative()

    def grid(a: float, b: float, n: int) -> np.ndarray:
        q = np.linspace(0.0, 1.0, n)
        g = a + (b - a) * (0.4 * q + 0.6 * q * q)
        g[0], g[-1] = a, b
        return g

    def at(g: np.ndarray) -> np.ndarray:
        v = c(g)
        if g[0] == x[0]:
            v[0] = r[0]
        if g[-1] == x[-1]:
            v[-1] = r[-1]
        return v

    def seg(a: float, b: float) -> tuple:
        if exact is not None and a == x[0] and b == x[-1]:
            return exact
        g = grid(a, b, SPLINE_POINTS)
        return _spline_segment(g, at(g), float(d(a)), float(d(b)))

    def pts(a: float, b: float, detail: str) -> np.ndarray:
        g = grid(a, b, CURVE_POINTS[detail])
        return np.column_stack([g, at(g)])
    return Piece(float(x[0]), float(x[-1]), lambda v: c(v), lambda v: float(d(v)), seg, pts, "curve")


def inner_wall(geometry: Mapping[str, Any], contour: Mapping[str, Any], chamber_length: float = 0.0) -> list[Piece]:
    """The wall that touches the gas, from the front to the exit, from a solved contour (nozzle/module.py's geometry and contour)."""
    g, st = geometry, geometry["stations"]
    rt = 0.5 * float(g["throat_diameter_m"])
    ru, rd = float(g["upstream_radius_m"]), float(g["downstream_radius_m"])
    x0, r_in, b = float(st["inlet"]["x_m"]), float(st["inlet"]["r_m"]), -float(st["inlet"]["angle_rad"])
    out: list[Piece] = []
    if chamber_length > 0:
        out.append(_line(x0 - chamber_length, r_in, x0, r_in))
    xa, ra = -ru * math.sin(b), rt + ru * (1.0 - math.cos(b))
    if x0 < xa - 1e-12 * rt:
        out.append(_line(x0, r_in, xa, ra))
    out.append(_arc(0.0, rt + ru, ru, -b, 0.0, True))
    out[-1].x0 = xa
    kind = g["type"]
    e = st["exit"]
    if kind == "conical":
        s = st["cone_start"]
        out.append(_arc(0.0, rt + rd, rd, 0.0, float(s["angle_rad"]), True))
        out.append(_line(float(s["x_m"]), float(s["r_m"]), float(e["x_m"]), float(e["r_m"])))
    elif kind == "bell":
        s = st["inflection"]
        out.append(_arc(0.0, rt + rd, rd, 0.0, float(s["angle_rad"]), True))
        xn, rn, xe, re = float(s["x_m"]), float(s["r_m"]), float(e["x_m"]), float(e["r_m"])
        m1, m2 = math.tan(float(s["angle_rad"])), math.tan(float(e["angle_rad"]))
        xq = ((re - m2 * xe) - (rn - m1 * xn)) / (m1 - m2)
        rq = rn + m1 * (xq - xn)
        t = np.linspace(0.0, 1.0, 241)
        x = (1 - t) ** 2 * xn + 2 * (1 - t) * t * xq + t * t * xe
        r = (1 - t) ** 2 * rn + 2 * (1 - t) * t * rq + t * t * re
        out.append(_curve(x, r, m1, m2, ("spline", (xn, rn), (xe, re), 2, [(xn, rn), (xq, rq), (xe, re)], [0.0, 1.0], [3, 3])))
    else:
        s = st["corner" if kind == "moc" else "inflection"]
        if kind == "tic":
            out.append(_arc(0.0, rt + rd, rd, 0.0, float(s["angle_rad"]), True))
        x, r = np.asarray(contour["x_m"], dtype=float), np.asarray(contour["r_m"], dtype=float)
        k = int(np.searchsorted(x, float(s["x_m"]) + 1e-6 * rt, side="right"))
        x, r = np.concatenate([[float(s["x_m"])], x[k:]]), np.concatenate([[float(s["r_m"])], r[k:]])
        x[-1], r[-1] = float(e["x_m"]), float(e["r_m"])
        out.append(_curve(x, r, math.tan(float(s["angle_rad"])), math.tan(float(e["angle_rad"]))))
    for p, q in zip(out, out[1:]):                                             # neighbours share their point exactly
        q.x0 = p.x1
    return out


def _moved(p: Piece, t: float) -> Piece | None:
    """The piece moved outwards by t, square to itself; None when nothing of it is left (an arc smaller than t)."""
    if p.kind == "line":
        m = p.slope(p.x0)
        c = 1.0 / math.hypot(1.0, m)
        dx, dr = -t * m * c, t * c
        return _line(p.x0 + dx, float(p.r(p.x0)) + dr, p.x1 + dx, float(p.r(p.x1)) + dr)
    if p.kind == "arc":
        _, a, b, (xc, rc), rad = p.seg(p.x0, p.x1)
        if rad - t <= 1e-9:
            return None
        return _arc(xc, rc, rad - t, math.asin((a[0] - xc) / rad), math.asin((b[0] - xc) / rad), True)
    q = np.linspace(0.0, 1.0, 401)
    x = p.x0 + (p.x1 - p.x0) * (0.4 * q + 0.6 * q * q)
    r = np.asarray(p.r(x), dtype=float)
    m = np.array([p.slope(float(v)) for v in x])
    c = 1.0 / np.hypot(1.0, m)
    xo, ro = x - t * m * c, r + t * c
    if np.any(np.diff(xo) <= 0):
        raise SolidError("WALL_TOO_THICK", "a wall this thick folds over itself behind the throat", why="the wall bends more tightly than its own thickness there",
                         fix="choose a thinner wall", field="wall_m")
    return _curve(xo, ro, float(m[0]), float(m[-1]))


def outer_wall(inner: list[Piece], t: float) -> list[tuple[Piece, float, float]]:
    """The outer face over the length of the inner wall: [(piece, from, to)] in order."""
    xa, xb = inner[0].x0, inner[-1].x1
    pieces: list[Piece] = []
    for i, p in enumerate(inner):
        q = _moved(p, t)
        if q is not None:
            pieces.append(q)
        if i + 1 < len(inner):                                                 # a corner that points outwards: a ball rolls around it
            s0, s1 = math.atan(p.slope(p.x1)), math.atan(inner[i + 1].slope(inner[i + 1].x0))
            if s1 < s0 - 1e-9:
                pieces.append(_arc(p.x1, float(p.r(p.x1)), t, -s0, -s1, False))
    # straight on beyond both ends, so that the ends can be cut square
    first, last = pieces[0], pieces[-1]
    m0, m1 = inner[0].slope(xa), inner[-1].slope(xb)
    if first.x0 > xa:
        more = _line(xa - t, float(first.r(first.x0)) - m0 * (first.x0 - xa + t), first.x1 if first.kind == "line" else first.x0, float(first.r(first.x1 if first.kind == "line" else first.x0)))
        pieces[:1] = [more] if first.kind == "line" else [more, first]
    if last.x1 < xb:
        last = pieces[-1]
        more = _line(last.x0 if last.kind == "line" else last.x1, float(last.r(last.x0 if last.kind == "line" else last.x1)), xb + t, float(last.r(last.x1)) + m1 * (xb + t - last.x1))
        pieces[-1:] = [more] if last.kind == "line" else [last, more]
    eps = 1e-9 * (xb - xa)

    def height(p: Piece, x: np.ndarray) -> np.ndarray:
        x = np.atleast_1d(np.asarray(x, dtype=float))
        out = np.full(x.shape, -np.inf)
        ok = (x >= p.x0 - eps) & (x <= p.x1 + eps)
        out[ok] = p.r(np.clip(x[ok], p.x0, p.x1))
        return out
    edges = [v for p in pieces for v in (p.x0, p.x1) if xa < v < xb]
    grid = np.unique(np.concatenate([np.linspace(xa, xb, 6001), np.array(edges), np.array(edges) + 2 * eps, np.array(edges) - 2 * eps]))
    grid = grid[(grid >= xa) & (grid <= xb)]
    top = np.argmax(np.vstack([height(p, grid) for p in pieces]), axis=0)
    out: list[tuple[Piece, float, float]] = []
    start = xa
    for i in range(1, len(grid)):
        a, b = int(top[i - 1]), int(top[i])
        if a == b:
            continue
        lo, hi = float(grid[i - 1]), float(grid[i])
        f = lambda x: float(height(pieces[a], x)[0] - height(pieces[b], x)[0])  # noqa: E731
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if f(mid) >= 0.0 else (lo, mid)
        out.append((pieces[a], start, 0.5 * (lo + hi)))
        start = 0.5 * (lo + hi)
    out.append((pieces[int(top[-1])], start, xb))
    small = 1e-6 * (xb - xa)
    keep = [s for s in out if s[2] - s[1] > small]
    for i in range(1, len(keep)):                                              # what was too short to be a face is given to its neighbour
        keep[i] = (keep[i][0], keep[i - 1][2], keep[i][2])
    return [(p, xa if i == 0 else a, xb if i == len(keep) - 1 else b) for i, (p, a, b) in enumerate(keep)]


def _join(segs: list[tuple]) -> list[tuple]:
    """Neighbours end and start in the same point: the first of the two gives it."""
    out = [segs[0]]
    for s in segs[1:]:
        p = out[-1][2]
        if s[0] == "spline":
            s = (s[0], p, s[2], s[3], [p, *s[4][1:]], s[5], s[6])
        else:
            s = (s[0], p, *s[2:])
        out.append(s)
    return out


def _back(s: tuple) -> tuple:
    """The segment run the other way."""
    if s[0] == "spline":
        k = s[5]
        return ("spline", s[2], s[1], s[3], s[4][::-1], [k[-1] + k[0] - v for v in k[::-1]], s[6][::-1])
    return (s[0], s[2], s[1], *s[3:])


def _checked(values: Mapping[str, Any], what: str, wall: float | None, chamber: float) -> tuple[list[Piece], list | None]:
    if what not in KINDS:
        raise SolidError("BAD_SOLID", f"unknown solid {what!r}", fix="one of: " + ", ".join(KINDS), field="solid")
    if chamber < 0 or not math.isfinite(chamber) or chamber > 100:
        raise SolidError("BAD_VALUE", "the chamber's length must be between 0 and 100 m", field="chamber_length_m")
    inner = inner_wall(values["geometry"], values["contour"], chamber)
    if what == "gas":
        return inner, None
    if wall is None or not isinstance(wall, (int, float)) or isinstance(wall, bool) or not WALL_MIN <= wall <= WALL_MAX:
        raise SolidError("WALL_NEEDED", "a wall needs its thickness", why="no thickness follows from the flow; it is a decision about strength, heat and how the part is made",
                         fix="enter the wall thickness", field="wall_m")
    return inner, outer_wall(inner, float(wall))


def profile(values: Mapping[str, Any], *, what: str = "gas", wall: float | None = None, chamber: float = 0.0) -> list[tuple]:
    """The closed profile as segments of io/step_min.py."""
    inner, outer = _checked(values, what, wall, chamber)
    low = _join([p.seg(p.x0, p.x1) for p in inner])
    if outer is None:
        a, b = low[0][1], low[-1][2]
        return [("line", (a[0], 0.0), a), *low, ("line", b, (b[0], 0.0))]
    up = _join([p.seg(a, b) for p, a, b in outer])
    return [("line", low[0][1], up[0][1]), *up, ("line", up[-1][2], low[-1][2]), *[_back(s) for s in low[::-1]]]


def loop(values: Mapping[str, Any], *, what: str = "gas", wall: float | None = None, chamber: float = 0.0, detail: str = "file") -> np.ndarray:
    """The closed profile as points (x, r)."""
    inner, outer = _checked(values, what, wall, chamber)

    def points(parts: list) -> np.ndarray:
        rows = [p.pts(a, b, detail) for p, a, b in parts]
        return np.vstack([rows[0], *[r[1:] for r in rows[1:]]])
    low = points([(p, p.x0, p.x1) for p in inner])
    if outer is None:
        return np.vstack([[low[0, 0], 0.0], low, [low[-1, 0], 0.0]])
    return np.vstack([points(outer), low[::-1]])


def mesh(values: Mapping[str, Any], *, detail: str = "file", **kw: Any) -> M.Mesh:
    return M.revolve(loop(values, detail=detail, **kw), AROUND[detail])


def dimensions(values: Mapping[str, Any], *, what: str = "gas", wall: float | None = None, chamber: float = 0.0) -> dict[str, float]:
    """The sizes a drawing of the solid would carry, from its exact pieces (metres)."""
    inner, outer = _checked(values, what, wall, chamber)
    g = values["geometry"]
    r = max(float(p.r(v)) for p in inner for v in (p.x0, p.x1))
    if outer is not None:
        r = max(float(np.max(p.r(np.linspace(a, b, 200)))) for p, a, b in outer)
    return {"length_m": inner[-1].x1 - inner[0].x0, "largest_diameter_m": 2.0 * r, "throat_diameter_m": float(g["throat_diameter_m"]), "exit_diameter_m": float(g["exit_diameter_m"]),
            "inlet_diameter_m": 2.0 * float(g["stations"]["inlet"]["r_m"])}


def _title(values: Mapping[str, Any], what: str, wall: float | None, chamber: float) -> str:
    g = values["geometry"]
    name = {"conical": "conical", "bell": "bell", "tic": "truncated ideal", "moc": "minimum-length"}[g["type"]]
    return (f"{name} nozzle, throat {1e3 * g['throat_diameter_m']:.4g} mm, exit {1e3 * g['exit_diameter_m']:.4g} mm, " + ("gas volume" if what == "gas" else f"wall {1e3 * float(wall or 0):.4g} mm")
            + (", with chamber" if chamber > 0 else ""))


def to_stl(values: Mapping[str, Any], *, what: str = "gas", wall: float | None = None, chamber: float = 0.0) -> bytes:
    m = mesh(values, what=what, wall=wall, chamber=chamber)
    return stl_bytes(m.v[m.f] * 1000.0, _title(values, what, wall, chamber))


def to_step(values: Mapping[str, Any], *, what: str = "gas", wall: float | None = None, chamber: float = 0.0) -> str:
    a = app_ref()
    return step_min.revolved(profile(values, what=what, wall=wall, chamber=chamber), name=_title(values, what, wall, chamber),
                             description="millimetres; the axis of the nozzle is the x axis, the throat at x = 0" + ("" if what == "gas" else "; first design, not a drawing to make the part from"),
                             program=f"{a['name']} {a['version']}")


def volume(m: M.Mesh) -> float:
    return M.signed_volume(m)
