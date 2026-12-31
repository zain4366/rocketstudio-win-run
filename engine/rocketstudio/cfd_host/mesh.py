"""Meshes of the flow field solver (CFD-01, CFD-08; ADR-031 decision 6).

A mesh is one block of nodes (nj + 1 rows, ni + 1 columns). Column lines of a nozzle stand at one x each; behind the exit plane the block goes on past the nozzle's lip, and the corner outside the
nozzle is empty ("blank"). Geometry of cells and faces is worked out as in T4: plane, or round per radian (volume = area x radius of the centroid, face = length x mean radius, and the area again as
the source that keeps a uniform pressure at rest).

Face codes: 0 between two cells; +k boundary k with the gas on the lower side (left, below), -k with the gas on the upper side; CLOSED between two empty cells. k counts the case's boundaries from 1."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

CLOSED = 99
PRESETS = {"draft": 6_000, "coarse": 25_000, "medium": 100_000, "fine": 200_000}
CELLS_MIN, CELLS_MAX = 2_000, 400_000
ASPECT = 1.4                      # length of a cell over its height, in the nozzle
GROWTH = 1.06                     # largest ratio of neighbouring cells outside the jet


@dataclass
class Mesh:
    x: np.ndarray                 # nodes (nj + 1, ni + 1)
    y: np.ndarray
    blank: np.ndarray             # (nj, ni)
    axi: bool = True
    i_exit: int | None = None     # column line of the nozzle's exit plane
    nj_in: int | None = None      # rows inside the nozzle
    spec: dict = field(default_factory=dict)

    @property
    def shape(self) -> tuple[int, int]:
        return self.blank.shape

    @property
    def cells(self) -> int:
        return int(self.blank.size - self.blank.sum())


def geometry(m: Mesh) -> dict[str, np.ndarray]:
    """Volumes, areas, face normals and sizes; empty cells have the volume 0."""
    x, y = m.x, m.y
    px, py = np.stack([x[:-1, :-1], x[:-1, 1:], x[1:, 1:], x[1:, :-1]]), np.stack([y[:-1, :-1], y[:-1, 1:], y[1:, 1:], y[1:, :-1]])
    qx, qy = np.roll(px, -1, axis=0), np.roll(py, -1, axis=0)
    cr = px * qy - qx * py
    A = 0.5 * cr.sum(axis=0)
    if not (A[~m.blank] > 0).all():
        raise ValueError("the mesh has a cell without area")
    A = np.where(A > 0, A, 1.0)
    cx, cy = ((px + qx) * cr).sum(axis=0) / (6 * A), ((py + qy) * cr).sum(axis=0) / (6 * A)

    def faces(ax, ay, bx, by, sign):
        dx, dy = bx - ax, by - ay
        L = np.hypot(dx, dy)
        safe = np.where(L > 0, L, 1.0)
        return sign * dy / safe, -sign * dx / safe, L * (0.5 * (ay + by) if m.axi else 1.0), L
    nIx, nIy, SI, LI = faces(x[:-1], y[:-1], x[1:], y[1:], 1.0)
    nJx, nJy, SJ, LJ = faces(x[:, :-1], y[:, :-1], x[:, 1:], y[:, 1:], -1.0)
    V = np.where(m.blank, 0.0, A * cy if m.axi else A)
    src = np.where(m.blank, 0.0, A if m.axi else 0.0)
    return {"V": V, "src": src, "area": np.where(m.blank, 0.0, A), "cx": cx, "cy": cy, "nIx": nIx, "nIy": nIy, "SI": SI, "LI": LI, "nJx": nJx, "nJy": nJy, "SJ": SJ, "LJ": LJ}


def codes(blank: np.ndarray, imin=0, imax=0, jmin=0, jmax=0, up=0, right=0) -> tuple[np.ndarray, np.ndarray]:
    """Face codes of a block with an empty part. imin ... jmax: the boundary (1, 2, ...) of each side, one number or one per row or column; `up` stands on faces whose upper neighbour is empty (the
    nozzle's wall), `right` on faces whose left neighbour is empty (the plane outside the exit)."""
    nj, ni = blank.shape
    pad = np.ones((nj + 2, ni + 2), bool)
    pad[1:-1, 1:-1] = blank
    left, here = pad[1:-1, :-1], pad[1:-1, 1:]
    I = np.where(left & here, CLOSED, 0)
    below, above = pad[:-1, 1:-1], pad[1:, 1:-1]
    J = np.where(below & above, CLOSED, 0)
    I[left & ~here] = -right
    J[~below & above] = up
    J[below & ~above] = -up
    I[~left & here] = right

    def put(where, gas, value):
        where[...] = np.where(gas, value, CLOSED)
    put(I[:, 0], ~blank[:, 0], -np.asarray(imin))
    put(I[:, -1], ~blank[:, -1], np.asarray(imax))
    put(J[0], ~blank[0], -np.asarray(jmin))
    put(J[-1], ~blank[-1], np.asarray(jmax))
    return I.astype(np.int32), J.astype(np.int32)


# ----------------------------------------------------------------------------- nozzle, nozzle with plume

def _wall(contour: dict, inlet_length: float) -> tuple[np.ndarray, np.ndarray]:
    """The wall in throat radii: a cylinder ahead of the convergent part, then the contour."""
    x, r = np.asarray(contour["x_m"], float), np.asarray(contour["r_m"], float)
    keep = np.concatenate([[True], np.diff(x) > 1e-12 * max(1e-9, x[-1] - x[0])])
    x, r = x[keep], r[keep]
    k = int(np.argmin(r))
    rt = r[k]
    x, r = (x - x[k]) / rt, r / rt
    if inlet_length > 0 and k > 0:
        x, r = np.concatenate([[x[0] - inlet_length * r[0]], x]), np.concatenate([[r[0]], r])
    return x, r


def _march(x0: float, x1: float, n: int, size) -> np.ndarray:
    """n cells from x0 to x1 whose lengths follow size(x)."""
    t = np.linspace(x0, x1, 4001)
    w = np.concatenate([[0.0], np.cumsum(0.5 * (1 / size(t[1:]) + 1 / size(t[:-1])) * np.diff(t))])
    out = np.interp(np.linspace(0, w[-1], n + 1), w, t)
    out[0], out[-1] = x0, x1
    return out


def _weight(x0: float, x1: float, size) -> float:
    t = np.linspace(x0, x1, 4001)
    s = 1 / size(t)
    return float(0.5 * ((s[1:] + s[:-1]) * np.diff(t)).sum())


def _stretched(first: float, total: float, ratio: float) -> np.ndarray:
    """Distances 0 ... total whose steps grow from `first` by `ratio` at most."""
    n = max(2, math.ceil(math.log1p(total / first * (ratio - 1)) / math.log(ratio)))
    lo, hi = 1.0 + 1e-9, ratio
    for _ in range(80):
        q = 0.5 * (lo + hi)
        lo, hi = (q, hi) if first * (q ** n - 1) / (q - 1) < total else (lo, q)
    d = first * (np.power(hi, np.arange(n + 1)) - 1) / (hi - 1)
    return d * total / d[-1]


def _rows(n: int, wall: float) -> np.ndarray:
    """0 (axis) ... 1 (wall); `wall` is the height of the wall's cell over the mean height (1: even)."""
    s = np.linspace(0, 1, n + 1)
    if wall >= 0.999:
        return s
    lo, hi = 1e-6, 12.0
    for _ in range(80):
        b = 0.5 * (lo + hi)
        h = 1 - math.tanh(b * (1 - 1 / n)) / math.tanh(b)
        lo, hi = (b, hi) if h * n > wall else (lo, b)
    return np.tanh(hi * s) / math.tanh(hi)


def nozzle_mesh(contour: dict, cells: int, *, plume: bool = False, plume_length: float = 0.0, plume_radius: float = 0.0, wall_height: float = 1.0, inlet_length: float = 0.5) -> Mesh:
    """CFD-01, CFD-08: the nozzle's inside from its contour {x_m, r_m}, with about `cells` cells; with `plume` the space behind the exit too, `plume_length` long and `plume_radius` wide (both
    in throat radii, the radius from the axis). All lengths in throat radii, the throat at x = 0."""
    xw, rw = _wall(contour, inlet_length)
    re, xe = float(rw[-1]), float(xw[-1])

    def wall(t):
        return np.interp(t, xw, rw)

    def size(t):                              # cells as long as the wall is wide; near the throat never longer than there
        return np.minimum(wall(t), 1.0 + 0.6 * np.abs(t))
    length = _weight(xw[0], xe, size)

    def plan(nj: int):
        ni = max(8, round(length * nj / ASPECT))
        if not plume:
            return ni, 0, np.zeros(0)
        h = re / nj
        out = _stretched(h, plume_radius - re, GROWTH)
        return ni, max(8, round(plume_length / (ASPECT * h * 1.25))), out
    lo, hi = 6, 2000

    def total(nj):
        a, b, out = plan(nj)
        return nj * a + b * (nj + max(0, len(out) - 1))
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if total(mid) <= cells else (lo, mid)
    nj = lo if abs(total(lo) - cells) <= abs(total(hi) - cells) else hi
    ni, npl, out = plan(nj)
    left = cells - total(nj)                  # what the whole number of rows leaves over goes into the length
    if plume:
        npl = max(8, npl + round(left / (nj + len(out) - 1)))
    else:
        ni = max(8, ni + round(left / nj))
    x = _march(xw[0], xe, ni, size)
    if plume:
        step, far = x[-1] - x[-2], plume_length
        grow = min(3.0, max(1.0, 2 * far / (npl * step) - 1))
        x = np.concatenate([x, _march(xe, xe + far, npl, lambda t: step * (1 + (grow - 1) * (t - xe) / far))[1:]])
    spec = {"kind": "nozzle", "x": x.tolist(), "wall": wall(np.minimum(x, xe)).tolist(), "rows": _rows(nj, wall_height).tolist(), "out": (re + out[1:]).tolist() if plume else [], "i_exit": ni}
    return from_spec(spec)


def from_spec(spec: dict) -> Mesh:
    """The mesh again from the few numbers that are kept with a result."""
    x, w, s, out = (np.asarray(spec[k], float) for k in ("x", "wall", "rows", "out"))
    ie, nj = int(spec["i_exit"]), len(s) - 1
    y = np.concatenate([np.outer(s, w), np.repeat(out[:, None], len(x), axis=1)]) if len(out) else np.outer(s, w)
    blank = np.zeros((nj + len(out), len(x) - 1), bool)
    if len(out):
        blank[nj:, :ie] = True
        y[nj + 1:, :ie] = y[nj, :ie] + (out[:, None] - w[ie]) * (1.0 + 0 * y[nj, :ie])      # unused nodes, kept in order
    return Mesh(np.broadcast_to(x, y.shape).copy(), y, blank, True, ie, nj, spec)


# ----------------------------------------------------------------------------- gradients on faces (laminar)

def _shift(a: np.ndarray, clear: np.ndarray, step: int, axis: int) -> np.ndarray:
    """a of the neighbour `step` along `axis` where the way is clear, else a itself."""
    b = np.roll(a, -step, axis=axis)
    return np.where(clear, b, a)


def neighbours(I: np.ndarray, J: np.ndarray) -> tuple[np.ndarray, ...]:
    """For every cell, whether the neighbour to the right, left, above, below is gas."""
    return I[:, 1:] == 0, I[:, :-1] == 0, J[1:] == 0, J[:-1] == 0


def face_gradients(m: Mesh, g: dict, I: np.ndarray, J: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For every face between two cells the four numbers (ax, ay, bx, by) with gradient = a (right - left) + b (difference along the face); for a face on a boundary the distances of the first
    and the second cell from it along its normal."""
    cx, cy = g["cx"], g["cy"]
    r, l, u, d = neighbours(I, J)

    def pair(right_x, right_y, left_x, left_y, along):
        dx, dy = right_x - left_x, right_y - left_y
        bx, by = along
        D = dx * by - dy * bx
        flat = np.abs(D) < 1e-14 * (np.hypot(dx, dy) + 1e-300) ** 2
        D = np.where(flat, 1.0, D)
        n2 = np.where(dx * dx + dy * dy > 0, dx * dx + dy * dy, 1.0)
        return np.stack([np.where(flat, dx / n2, by / D), np.where(flat, dy / n2, -bx / D), np.where(flat, 0.0, -dy / D), np.where(flat, 0.0, dx / D)], axis=-1)
    nj, ni = m.shape
    gi, gj = np.zeros((nj, ni + 1, 4)), np.zeros((nj + 1, ni, 4))
    vx, vy = _shift(cx, u, 1, 0) - _shift(cx, d, -1, 0), _shift(cy, u, 1, 0) - _shift(cy, d, -1, 0)
    if ni > 1:
        gi[:, 1:-1] = pair(cx[:, 1:], cy[:, 1:], cx[:, :-1], cy[:, :-1], (0.5 * (vx[:, 1:] + vx[:, :-1]), 0.5 * (vy[:, 1:] + vy[:, :-1])))
    hx, hy = _shift(cx, r, 1, 1) - _shift(cx, l, -1, 1), _shift(cy, r, 1, 1) - _shift(cy, l, -1, 1)
    if nj > 1:
        gj[1:-1] = pair(cx[1:], cy[1:], cx[:-1], cy[:-1], (0.5 * (hx[1:] + hx[:-1]), 0.5 * (hy[1:] + hy[:-1])))
    fIx, fIy = 0.5 * (m.x[:-1] + m.x[1:]), 0.5 * (m.y[:-1] + m.y[1:])
    fJx, fJy = 0.5 * (m.x[:, :-1] + m.x[:, 1:]), 0.5 * (m.y[:, :-1] + m.y[:, 1:])
    for out, code, nx, ny, fx, fy, axis in ((gi, I, g["nIx"], g["nIy"], fIx, fIy, 1), (gj, J, g["nJx"], g["nJy"], fJx, fJy, 0)):
        jj, ii = np.nonzero((code != 0) & (code != CLOSED))
        gas_low = code[jj, ii] > 0
        step = np.where(gas_low, -1, 1)
        c1 = (jj, np.where(gas_low, ii - 1, ii)) if axis else (np.where(gas_low, jj - 1, jj), ii)
        c2 = (c1[0], c1[1] + step) if axis else (c1[0] + step, c1[1])
        n = m.shape[1] if axis else m.shape[0]
        inside = (c2[axis] >= 0) & (c2[axis] < n)
        c2 = tuple(np.where(inside, a, b) for a, b in zip(c2, c1))
        c2 = tuple(np.where(m.blank[c2], b, a) for a, b in zip(c2, c1))

        def dist(c):
            return np.abs((fx[jj, ii] - cx[c]) * nx[jj, ii] + (fy[jj, ii] - cy[c]) * ny[jj, ii])
        d1, d2 = dist(c1), dist(c2)
        out[jj, ii] = np.stack([d1, np.where(d2 > d1 * (1 + 1e-9), d2, 0.0), 0 * d1, 0 * d1], axis=-1)
    return gi, gj
