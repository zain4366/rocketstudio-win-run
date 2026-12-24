"""SOL-03: distance through the web by fast marching on a 2-D port map.

`distance_map(phi0, h)` returns the signed distance T (m) from the zero contour of `phi0`: negative
inside the port, positive in the propellant, so the burning front after regressing a web w is the
contour T = w. Two backends (PLAN 4.1, 8.4):

  scikit-fmm   `skfmm.distance(phi0, dx=h)` (BSD-3-Clause, cleared in T0, pinned in
               requirements.txt). The shipped path.
  own          second-order fast marching (Sethian 1996; the same scheme: upwind differences,
               points accepted in order of distance from a binary heap), in plain Python on NumPy
               arrays. Used when scikit-fmm is not installed and as an independent check of it
               (verify_T8 K2). About 60 times slower. Measured on a circle (T8): distance error
               at most 0.21 of a cell (mean 0.03), halving with the cell size, i.e. first order
               overall (the second-order stencil is limited by the first-order initial band).
               Burning area, which is what the motor uses, meets the 0.5 % Kn check.

`backend="auto"` takes scikit-fmm when it imports, else our own. Every map names the backend
that made it. `cancel` is called between heap batches (our own code) and before and after the
library call (scikit-fmm, which cannot be interrupted: a 1024^2 map takes well under a second
there); it raises to stop.

Initial band (our own code): a grid point with a neighbour of the other sign gets its distance
from linear interpolation of phi0 along each axis, combined as 1/d^2 = 1/dx^2 + 1/dy^2, as
scikit-fmm does, so phi0 only needs the right zero contour, not exact distances.
"""

from __future__ import annotations

import heapq
import math
from typing import Callable

import numpy as np

BACKENDS = ("auto", "scikit-fmm", "own")
OWN_LABEL = "own fast marching (rocketstudio.solid.fmm)"
CANCEL_EVERY = 2000            # heap pops between cancel checks (about 10 ms)


class FmmError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


def skfmm_version() -> str | None:
    """Version of scikit-fmm when it is installed (not imported here: find it by metadata)."""
    try:
        from importlib.metadata import version
        return str(version("scikit-fmm"))
    except Exception:  # noqa: BLE001
        return None


def have_skfmm() -> bool:
    import importlib.util
    return importlib.util.find_spec("skfmm") is not None


def resolve_backend(backend: str = "auto") -> str:
    if backend not in BACKENDS:
        raise FmmError("BAD_BACKEND", f"unknown fast-marching backend {backend!r}", fix=", ".join(BACKENDS),
                       field="fmm_backend")
    if backend == "auto":
        return "scikit-fmm" if have_skfmm() else "own"
    if backend == "scikit-fmm" and not have_skfmm():
        raise FmmError("SKFMM_MISSING", "scikit-fmm is not installed", fix="use the backend 'own' or 'auto'",
                       field="fmm_backend")
    return backend


def backend_label(backend: str = "auto") -> str:
    b = resolve_backend(backend)
    return f"scikit-fmm {skfmm_version() or '?'}" if b == "scikit-fmm" else OWN_LABEL


def _check(phi0: np.ndarray) -> None:
    if phi0.ndim != 2 or min(phi0.shape) < 8:
        raise FmmError("BAD_MAP", "the port map must be a 2-D array of at least 8 x 8 points")
    if not np.all(np.isfinite(phi0)):
        raise FmmError("BAD_MAP", "the port map holds non-finite values")
    if not (np.any(phi0 > 0) and np.any(phi0 <= 0)):
        raise FmmError("NO_INTERFACE", "the port map has no port boundary",
                       why="every point is propellant, or every point is port",
                       fix="check the port dimensions against the grain diameter", field="segments")


def initial_band(phi0: np.ndarray, h: float) -> np.ndarray:
    """Unsigned distance to the zero contour for points next to it (inf elsewhere)."""
    pos = phi0 > 0
    inv2 = np.zeros_like(phi0, dtype=float)
    near = np.zeros(phi0.shape, dtype=bool)
    for axis in (0, 1):
        best = np.full(phi0.shape, np.inf)
        for shift in (1, -1):
            nb = np.roll(phi0, shift, axis=axis)
            nb_pos = np.roll(pos, shift, axis=axis)
            valid = pos != nb_pos
            # the rolled-in edge is not a neighbour
            edge = [slice(None)] * 2
            edge[axis] = 0 if shift == 1 else -1
            valid[tuple(edge)] = False
            denom = np.abs(phi0) + np.abs(nb)
            d = np.where(valid, h * np.abs(phi0) / np.where(denom > 0, denom, 1.0), np.inf)
            d = np.where(valid & (denom == 0), 0.0, d)
            best = np.minimum(best, d)
        hit = np.isfinite(best)
        near |= hit
        with np.errstate(divide="ignore"):
            inv2 += np.where(hit, 1.0 / np.maximum(best, 1e-300) ** 2, 0.0)
    out = np.full(phi0.shape, np.inf)
    out[near] = 1.0 / np.sqrt(inv2[near])
    return out


def _own(phi0: np.ndarray, h: float, cancel: Callable[[], None] | None, limit: np.ndarray | None) -> np.ndarray:
    """Second-order fast marching on the positive side; the negative side keeps the band values
    and -max(|phi0|, h) deeper in (only its sign and the band matter for contours at w >= 0)."""
    tick = cancel or (lambda: None)
    ny, nx = phi0.shape
    band = initial_band(phi0, h)
    tick()
    pos = phi0 > 0
    T = np.full(phi0.shape, np.inf)
    known = np.isfinite(band) & pos
    T[known] = band[known]
    allowed = pos if limit is None else (pos & limit)

    t = T.ravel().tolist()                         # plain lists: fastest element access in CPython
    acc = (np.isfinite(band) & pos).ravel().tolist()
    ok = allowed.ravel().tolist()
    tick()
    INF = math.inf
    inv_h2 = 1.0 / (h * h)
    a2 = 2.25 * inv_h2                             # (3/(2h))^2
    heap: list[tuple[float, int]] = []
    push, pop = heapq.heappush, heapq.heappop

    def solve(k: int) -> float:
        """Smallest solution of the upwind quadratic at point k from accepted neighbours."""
        i, j = divmod(k, nx)
        a = b = c = 0.0
        tmin = INF
        for step, lo, hi, pos_ in ((1, 0, nx - 1, j), (nx, 0, ny - 1, i)):
            t1 = INF
            d = 0
            if pos_ > lo and acc[k - step]:
                t1, d = t[k - step], -step
            if pos_ < hi and acc[k + step] and t[k + step] < t1:
                t1, d = t[k + step], step
            if d == 0:
                continue
            if t1 < tmin:
                tmin = t1
            k2 = k + 2 * d
            second = False
            if d < 0:
                second = pos_ - 2 >= lo and acc[k2] and t[k2] <= t1
            else:
                second = pos_ + 2 <= hi and acc[k2] and t[k2] <= t1
            if second:
                tm = (4.0 * t1 - t[k2]) / 3.0
                a += a2
                b -= 2.0 * a2 * tm
                c += a2 * tm * tm
            else:
                a += inv_h2
                b -= 2.0 * inv_h2 * t1
                c += inv_h2 * t1 * t1
        if a == 0.0:
            return INF
        c -= 1.0
        disc = b * b - 4.0 * a * c
        if disc < 0.0:
            return tmin + h
        val = (-b + math.sqrt(disc)) / (2.0 * a)
        return val if val >= tmin else tmin + h

    def neighbours(k: int):
        i, j = divmod(k, nx)
        if j > 0:
            yield k - 1
        if j < nx - 1:
            yield k + 1
        if i > 0:
            yield k - nx
        if i < ny - 1:
            yield k + nx

    for n0, k in enumerate(np.flatnonzero(np.isfinite(band) & pos).tolist()):
        if n0 % CANCEL_EVERY == 0:
            tick()
        for m in neighbours(k):
            if ok[m] and not acc[m]:
                v = solve(m)
                if v < t[m]:
                    t[m] = v
                    push(heap, (v, m))
    n = 0
    while heap:
        v, k = pop(heap)
        if acc[k] or v > t[k]:
            continue
        acc[k] = True
        n += 1
        if cancel is not None and n % CANCEL_EVERY == 0:
            cancel()
        for m in neighbours(k):
            if ok[m] and not acc[m]:
                nv = solve(m)
                if nv < t[m]:
                    t[m] = nv
                    push(heap, (nv, m))
    tick()
    out = np.asarray(t, dtype=float).reshape(phi0.shape)
    neg = ~pos
    out[neg] = -np.maximum(np.abs(phi0[neg]), h)
    nb = np.isfinite(band) & neg
    out[nb] = -band[nb]
    return out


CALLS = 0                       # fast-marching maps computed in this process (the Burnback view must add none)


def distance_map(phi0: np.ndarray, h: float, backend: str = "auto", cancel: Callable[[], None] | None = None,
                 limit: np.ndarray | None = None) -> tuple[np.ndarray, str]:
    """Signed distance (m) from the zero contour of phi0 on a square grid of spacing h, and the
    label of the backend that made it. `limit` (bool array) marks the points worth computing
    (our own code skips the rest and leaves them at +inf; scikit-fmm computes the whole map)."""
    phi0 = np.asarray(phi0, dtype=float)
    _check(phi0)
    if not (h > 0 and math.isfinite(h)):
        raise FmmError("BAD_MAP", "grid spacing must be positive")
    global CALLS
    b = resolve_backend(backend)
    if cancel is not None:
        cancel()
    CALLS += 1
    if b == "scikit-fmm":
        import skfmm
        T = np.asarray(skfmm.distance(phi0, dx=float(h), order=2), dtype=float)   # skfmm refuses NumPy scalars
        if cancel is not None:
            cancel()
        if limit is not None:
            T = np.where(limit | (T <= 0), T, np.inf)
        return T, backend_label("scikit-fmm")
    return _own(phi0, h, cancel, limit), OWN_LABEL
