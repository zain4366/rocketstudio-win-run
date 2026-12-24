"""SOL-03: burnback tables. From the distance-through-the-web map T(x, y) of a segment's
cross-section (fmm.py) to burning perimeter and port area against web regressed, then to the
burning area, propellant volume and port area of each segment and of the motor.

Cross-section (per segment shape)
  perimeter P(w)   length of the contour T = w inside the grain (marching squares with linear
                   interpolation on each cell edge, clipped to the grain disc; a contour through
                   a saddle cell is split by the cell-centre value)
  port area Ap(w)  Ap(0) + integral of P dw (the co-area identity for |grad T| = 1), so gas
                   generation and free volume stay consistent by construction; Ap(0) is the port
                   area counted on the map with a one-cell linear ramp across the boundary.
                   `closure`, the difference between Ap at full web and the grain disc as a
                   fraction of the propellant area, measures how well the map's perimeter
                   integrates to the propellant area (verify_T8 G1).
  The four closed-form shapes (BATES, tubular, rod-and-tube, end burner) use their formulas
  unless `force_map` asks for the map (verify_T8 K1 compares the two).

Segment (length L0, outer surface bonded, end faces forward/aft, optional inhibited port)
  n_e      number of burning end faces;  L(w) = L0 - n_e w
  A_b(w)   P(w) L(w) [port not inhibited] + n_e (A_grain - Ap(w))     for w < w_burnout
  V(w)     (A_grain - Ap(w)) L(w)
  w_burnout  the smaller of the cross-section web and L0 / n_e
Motor: every segment regresses by the same web (one chamber pressure, no erosive coupling), so
the motor tables are sums over segments on one web grid: `web_steps` uniform steps to the last
burnout, plus each segment's burnout web and each closed-form break, so that steps in burning area
are not smeared over a web step.
"""

from __future__ import annotations

import json
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

import numpy as np

from . import fmm, grains

MAP_DEFAULT = 512              # PLAN 8.4
MAP_FINE = 1024
WEB_STEPS_DEFAULT = 500        # PLAN 8.4
CONTOUR_LEVELS_DEFAULT, CONTOUR_LEVELS_MIN, CONTOUR_LEVELS_MAX = 32, 8, 128    # burning fronts kept for the Burnback page
WEB_STEPS_FINE = 1000
MAP_MIN, MAP_MAX = 64, 2048
WEB_MIN, WEB_MAX = 50, 5000
CELL_CHUNK = 30_000
JUMP_EPS = 1e-9                # relative offset of the point just before a step in burning area
_CACHE_MAX = 6

_cache: "OrderedDict[str, CrossSection]" = OrderedDict()
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


@dataclass
class CrossSection:
    """Burning perimeter and port area against web for one segment shape."""
    path: str                       # "analytic" | "fast-marching" | "end-face"
    backend: str                    # who made the map ("" for analytic)
    web: float                      # web at which the cross-section is burnt out
    grain_area: float               # area that can hold propellant
    port_area0: float
    w: np.ndarray | None = None     # uniform levels 0..web (map path)
    per: np.ndarray | None = None
    area: np.ndarray | None = None
    closure: float = 0.0
    map_size: int = 0
    seg: dict = field(default_factory=dict)
    breaks: tuple[float, ...] = ()  # webs where the perimeter steps (closed-form shapes)
    contour_webs: tuple[float, ...] = ()     # webs of the stored burning fronts (map path, when asked for)
    contours: tuple = ()                     # per web: polylines [[x, y], ...] in metres

    def perimeter(self, w) -> np.ndarray:
        w = np.asarray(w, dtype=float)
        if self.path == "end-face":
            return np.zeros_like(w)
        if self.path == "analytic":
            return grains.analytic_table(self.seg, w)[0]
        return np.where(w < self.web, np.interp(w, self.w, self.per), 0.0)

    def port_area(self, w) -> np.ndarray:
        w = np.asarray(w, dtype=float)
        if self.path == "end-face":
            return np.zeros_like(w)
        if self.path == "analytic":
            return grains.analytic_table(self.seg, w)[1]
        return np.where(w < self.web, np.interp(w, self.w, self.area), self.grain_area)


def _levels_from_map(T: np.ndarray, grid: grains.Grid, n_levels: int, web: float, r_in: float,
                     cancel: Callable[[], None] | None) -> np.ndarray:
    """Contour length of T = k dw (k = 0..n_levels) inside the annulus r_in <= r <= R."""
    n = grid.n
    h, x0, R = grid.h, float(grid.x[0]), grid.radius
    dw = web / n_levels
    if cancel is not None:
        cancel()
    a, b, c, d = T[:-1, :-1], T[:-1, 1:], T[1:, 1:], T[1:, :-1]
    finite = np.isfinite(a) & np.isfinite(b) & np.isfinite(c) & np.isfinite(d)
    stack = np.stack([a, b, c, d])
    with np.errstate(invalid="ignore"):
        cmin = np.where(finite, stack.min(axis=0), np.inf)
        cmax = np.where(finite, stack.max(axis=0), -np.inf)
    k_lo = np.maximum(np.ceil(cmin / dw), 0.0)
    k_hi = np.minimum(np.ceil(cmax / dw) - 1.0, float(n_levels))
    with np.errstate(invalid="ignore"):
        count = np.where(finite, np.maximum(k_hi - k_lo + 1.0, 0.0), 0.0).astype(np.int64)
    cells = np.flatnonzero(count.ravel() > 0)
    out = np.zeros(n_levels + 1)
    af, bf, cf, df = a.ravel(), b.ravel(), c.ravel(), d.ravel()
    cnt, klo = count.ravel(), k_lo.ravel()
    for s in range(0, len(cells), CELL_CHUNK):
        if cancel is not None:
            cancel()
        cc = cells[s:s + CELL_CHUNK]
        reps = cnt[cc]
        idx = np.repeat(cc, reps)
        first = np.cumsum(reps) - reps
        within = np.arange(len(idx)) - np.repeat(first, reps)
        k = klo[idx].astype(np.int64) + within
        L = k * dw
        va, vb, vc, vd = af[idx] - L, bf[idx] - L, cf[idx] - L, df[idx] - L
        sa, sb, sc, sd = va > 0, vb > 0, vc > 0, vd > 0
        i, j = np.divmod(idx, n - 1)
        xj, yi = x0 + h * j, x0 + h * i

        def frac(v1, v2):
            den = v1 - v2
            return np.where(den != 0, v1 / np.where(den != 0, den, 1.0), 0.5)

        e = (sa != sb, sb != sc, sd != sc, sa != sd)               # bottom, right, top, left
        px = (xj + h * frac(va, vb), xj + h, xj + h * frac(vd, vc), xj)
        py = (yi, yi + h * frac(vb, vc), yi + h, yi + h * frac(va, vd))
        ncross = e[0].astype(np.int8) + e[1] + e[2] + e[3]

        def seglen(p, q, mask):
            x1, y1, x2, y2 = px[p][mask], py[p][mask], px[q][mask], py[q][mask]
            ln = np.hypot(x2 - x1, y2 - y1)
            r1, r2 = np.hypot(x1, y1), np.hypot(x2, y2)
            lo, hi = np.minimum(r1, r2), np.maximum(r1, r2)
            span = hi - lo
            inside = np.clip((np.minimum(hi, R) - np.maximum(lo, r_in)) / np.where(span > 0, span, 1.0), 0.0, 1.0)
            inside = np.where(span > 0, inside, ((lo <= R) & (lo >= r_in)).astype(float))
            return np.bincount(k[mask], weights=ln * inside, minlength=n_levels + 1)

        two = ncross == 2
        for p in range(4):
            for q in range(p + 1, 4):
                m = two & e[p] & e[q]
                if m.any():
                    out += seglen(p, q, m)
        four = ncross == 4
        if four.any():
            centre_pos = (va + vb + vc + vd) > 0
            same = four & (centre_pos == sa)           # a and c joined through the centre
            other = four & ~(centre_pos == sa)
            for p, q, m in ((0, 1, same), (2, 3, same), (0, 3, other), (1, 2, other)):
                if m.any():
                    out += seglen(p, q, m)
    return out


def _key(seg: Mapping[str, Any], map_size: int, backend: str, n_levels: int, contour_levels: int = 0) -> str:
    geo = {k: v for k, v in seg.items() if k not in ("length_m", "inhibited")}
    return json.dumps([geo, map_size, backend, n_levels, contour_levels], sort_keys=True)


def cross_section(seg: Mapping[str, Any], *, map_size: int = MAP_DEFAULT, n_levels: int = WEB_STEPS_DEFAULT,
                  backend: str = "auto", force_map: bool = False, cancel: Callable[[], None] | None = None,
                  contour_levels: int = 0) -> CrossSection:
    """Perimeter and port-area table of a validated segment's cross-section. With contour_levels
    > 0 the map path also keeps the burning front at that many equal web steps (plus web 0), taken
    from the same distance map, for the Burnback page."""
    shape = seg["shape"]
    grain_area = grains.cross_section_area(seg)
    if shape == "end_burner":
        return CrossSection("end-face", "", math.inf, grain_area, 0.0, seg=dict(seg))
    if shape in grains.ANALYTIC and not force_map:
        w0 = np.zeros(1)
        breaks: tuple[float, ...] = (grains.web_2d(seg),)
        if shape == "rod_tube":
            D = seg["outer_diameter_m"]
            breaks = tuple(sorted({0.5 * (D - seg["core_diameter_m"]),
                                   0.5 * (seg["rod_diameter_m"] - seg["support_diameter_m"])}))
        return CrossSection("analytic", "", grains.web_2d(seg), grain_area,
                            float(grains.analytic_table(seg, w0)[1][0]), seg=dict(seg), breaks=breaks)
    if not MAP_MIN <= int(map_size) <= MAP_MAX:
        raise grains.GrainError("BAD_MAP_SIZE", f"map size must be from {MAP_MIN} to {MAP_MAX}", field="map_size")
    b = fmm.resolve_backend(backend)
    key = _key(seg, int(map_size), b, int(n_levels), int(contour_levels))
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None:
            _cache.move_to_end(key)
            return hit
    grid = grains.make_grid(seg["outer_diameter_m"], int(map_size))
    X, Y = grid.mesh()
    r = np.hypot(X, Y)
    R, h = grid.radius, grid.h
    r_in = 0.5 * seg["support_diameter_m"] if shape == "rod_tube" else 0.0
    if cancel is not None:
        cancel()
    phi = grains.phi0(seg, grid, cancel)
    if cancel is not None:
        cancel()
    inside = r <= R
    if not np.any((phi > 0) & inside):
        raise grains.GrainError("NO_PROPELLANT", "the port covers the whole cross-section: no propellant is left",
                                fix="reduce the port dimensions", field="segments")
    if not np.any((phi <= 0) & inside):
        raise grains.GrainError("NO_PORT", "the port lies outside the grain", fix="check the port position and size",
                                field="segments")
    T, label = fmm.distance_map(phi, h, b, cancel=cancel, limit=r <= R + 3.0 * h)
    domain = inside & (r >= r_in)
    web = float(np.max(T[domain & np.isfinite(T)])) + 0.5 * h
    # one-cell linear ramps: fraction of each node's cell inside the port, and inside the grain
    disc = np.clip(0.5 + (R - r) / h, 0.0, 1.0) * np.clip(0.5 + (r - r_in) / h, 0.0, 1.0) if r_in > 0 \
        else np.clip(0.5 + (R - r) / h, 0.0, 1.0)
    Tf = np.where(np.isfinite(T), T, np.inf)
    a0 = float(np.sum(np.clip(0.5 - Tf / h, 0.0, 1.0) * disc) * h * h)
    per = _levels_from_map(T, grid, int(n_levels), web, r_in, cancel)
    w = np.linspace(0.0, web, int(n_levels) + 1)
    area = a0 + np.concatenate([[0.0], np.cumsum(0.5 * (per[1:] + per[:-1]) * np.diff(w))])
    closure = float((area[-1] - grain_area) / max(grain_area - a0, 1e-300))
    cwebs, clines = fronts_from_map(T, grid, web, int(contour_levels), cancel) if contour_levels else ((), ())
    cs = CrossSection("fast-marching", label, web, grain_area, a0, w=w, per=per, area=np.minimum(area, grain_area),
                      closure=closure, map_size=int(map_size), seg=dict(seg), contour_webs=cwebs, contours=clines)
    with _cache_lock:
        _cache[key] = cs
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return cs


def simplify(line: list[list[float]], tol: float) -> list[list[float]]:
    """Douglas-Peucker: drop points closer than tol to the line through their kept neighbours."""
    n = len(line)
    if n < 3:
        return line
    p = np.asarray(line, dtype=float)
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        d = p[b] - p[a]
        L = float(np.hypot(d[0], d[1]))
        q = p[a + 1:b] - p[a]
        dist = np.abs(q[:, 0] * d[1] - q[:, 1] * d[0]) / L if L > 0 else np.hypot(q[:, 0], q[:, 1])
        k = int(np.argmax(dist))
        if dist[k] > tol:
            m = a + 1 + k
            keep[m] = True
            stack += [(a, m), (m, b)]
    return p[keep].tolist()


def fronts_from_map(T: np.ndarray, grid: grains.Grid, web: float, levels: int,
                    cancel: Callable[[], None] | None = None) -> tuple[tuple[float, ...], tuple]:
    """Burning fronts T = w at `levels` equal web steps from 0 to the last web that still has a
    front, as polylines simplified to 0.05 cell. Marching squares on the map the solver has."""
    webs = np.linspace(0.0, max(web - 0.5 * grid.h, 0.0), int(levels) + 1)
    out = []
    for w in webs.tolist():
        if cancel is not None:
            cancel()
        segs = _segments_at(T, grid, w)
        if cancel is not None:                  # each of the three steps takes up to ~20 ms on a 512^2 map
            cancel()
        lines = _chain(segs, grid.h)
        if cancel is not None:
            cancel()
        out.append([simplify(ln, 0.05 * grid.h) for ln in lines if len(ln) >= 3])
    return tuple(webs.tolist()), tuple(out)


@dataclass
class SegmentTable:
    seg: dict
    cs: CrossSection
    n_ends: int
    port_burns: bool
    length0: float
    web_burnout: float

    def length(self, w) -> np.ndarray:
        return np.maximum(self.length0 - self.n_ends * np.asarray(w, dtype=float), 0.0)

    def burning_area(self, w) -> np.ndarray:
        w = np.asarray(w, dtype=float)
        ap = self.cs.port_area(w) if self.port_burns else np.full_like(w, self.cs.port_area0)
        a = self.n_ends * (self.cs.grain_area - ap)
        if self.port_burns:
            a = a + self.cs.perimeter(w) * self.length(w)
        return np.where(w < self.web_burnout, a, 0.0)

    def port_area(self, w) -> np.ndarray:
        w = np.asarray(w, dtype=float)
        if self.cs.path == "end-face":
            return np.full_like(w, np.nan)
        return self.cs.port_area(w) if self.port_burns else np.full_like(w, self.cs.port_area0)

    def perimeter(self, w) -> np.ndarray:
        w = np.asarray(w, dtype=float)
        return self.cs.perimeter(w) if self.port_burns else np.zeros_like(w)

    def volume(self, w) -> np.ndarray:
        w = np.asarray(w, dtype=float)
        ap = self.cs.port_area(w) if self.port_burns else np.full_like(w, self.cs.port_area0)
        return np.where(w < self.web_burnout, (self.cs.grain_area - ap) * self.length(w), 0.0)

    @property
    def volume0(self) -> float:
        return float((self.cs.grain_area - self.cs.port_area0) * self.length0)

    @property
    def bounding_volume(self) -> float:
        return 0.25 * math.pi * self.seg["outer_diameter_m"] ** 2 * self.length0


def segment_table(seg: Mapping[str, Any], **kw) -> SegmentTable:
    """Burnback of one segment (SOL-02 inhibited faces, SOL-03). `seg` as given by the user."""
    s = grains.validate(seg)
    cs = cross_section(s, **kw)
    inh = s["inhibited"]
    n_ends = int(not inh["forward"]) + int(not inh["aft"])
    port_burns = not inh["port"] and cs.path != "end-face"
    L0 = s["length_m"]
    web_ends = L0 / n_ends if n_ends else math.inf
    web = min(cs.web if port_burns else math.inf, web_ends)
    if not math.isfinite(web):
        raise grains.GrainError("NOTHING_BURNS", "this segment has no burning surface", field="inhibited")
    return SegmentTable(seg=s, cs=cs, n_ends=n_ends, port_burns=port_burns, length0=L0, web_burnout=web)


@dataclass
class MotorGeometry:
    """Motor burnback on one web grid (SI)."""
    segments: list[SegmentTable]
    w: np.ndarray                    # web regressed, m
    burning_area: np.ndarray         # m2 (sum)
    volume: np.ndarray               # propellant volume left, m3
    seg_burning_area: np.ndarray     # [segment, level]
    seg_port_area: np.ndarray        # NaN for a segment without a port
    seg_perimeter: np.ndarray
    chamber_volume: float            # bounding cylinders of the segments + extra free volume
    web_end: float
    map_size: int
    web_steps: int
    backend: str                     # fast-marching backend label ("" when no map was needed)

    @property
    def volume0(self) -> float:
        return float(sum(s.volume0 for s in self.segments))

    def free_volume(self) -> np.ndarray:
        inert = sum(0.25 * math.pi * s.seg.get("support_diameter_m", 0.0) ** 2 * s.length0 for s in self.segments)
        return self.chamber_volume - inert - self.volume


def motor_geometry(segments: list[Mapping[str, Any]], *, map_size: int = MAP_DEFAULT, web_steps: int = WEB_STEPS_DEFAULT,
                   backend: str = "auto", force_map: bool = False, free_volume: float = 0.0,
                   cancel: Callable[[], None] | None = None, contour_levels: int = 0,
                   progress: Callable[[float, str], None] | None = None) -> MotorGeometry:
    """Burnback tables of a motor (SOL-03). Segments are listed from the forward end to the aft
    (nozzle) end."""
    if not segments:
        raise grains.GrainError("NO_SEGMENTS", "the motor needs at least one propellant segment", field="segments")
    if not WEB_MIN <= int(web_steps) <= WEB_MAX:
        raise grains.GrainError("BAD_WEB_STEPS", f"web steps must be from {WEB_MIN} to {WEB_MAX}", field="web_steps")
    tables: list[SegmentTable] = []
    for i, seg in enumerate(segments):
        if cancel is not None:
            cancel()
        if progress is not None:
            progress(i / len(segments), f"burnback map, segment {i + 1} of {len(segments)}")
        try:
            t = segment_table(seg, map_size=map_size, n_levels=web_steps, backend=backend, force_map=force_map,
                              cancel=cancel, contour_levels=contour_levels)
        except grains.GrainError as exc:
            exc.field = f"segments[{i}].{exc.field}" if exc.field and not exc.field.startswith("segments") else (exc.field or f"segments[{i}]")
            exc.message = f"segment {i + 1}: {exc.message}"
            raise
        if t.cs.path == "end-face" and i != 0:
            raise grains.GrainError("END_BURNER_POSITION", "an end burner must be the forward-most segment",
                                    why="it has no port for the gas of segments ahead of it", field=f"segments[{i}].shape")
        tables.append(t)
    web_end = max(t.web_burnout for t in tables)
    pts = set(np.linspace(0.0, web_end, int(web_steps) + 1).tolist())
    for t in tables:
        for wb in (t.web_burnout, *(t.cs.breaks if t.port_burns else ())):
            if 0.0 < wb <= web_end:
                pts.add(wb)
                pts.add(wb * (1.0 - JUMP_EPS))
    w = np.array(sorted(pts))
    seg_ab = np.array([t.burning_area(w) for t in tables])
    seg_ap = np.array([t.port_area(w) for t in tables])
    seg_per = np.array([t.perimeter(w) for t in tables])
    vol = np.sum([t.volume(w) for t in tables], axis=0)
    labels = sorted({t.cs.backend for t in tables if t.cs.backend})
    if progress is not None:
        progress(1.0, "burnback tables ready")
    return MotorGeometry(segments=tables, w=w, burning_area=seg_ab.sum(axis=0), volume=vol, seg_burning_area=seg_ab,
                         seg_port_area=seg_ap, seg_perimeter=seg_per,
                         chamber_volume=float(sum(t.bounding_volume for t in tables) + free_volume), web_end=web_end,
                         map_size=int(map_size), web_steps=int(web_steps), backend="; ".join(labels))


def volume_check(t: SegmentTable, n: int = 4000) -> float:
    """|integral of burning area over web - initial volume| / initial volume for one segment
    (verify_T8 G1)."""
    w = np.linspace(0.0, t.web_burnout * (1.0 - 1e-12), n + 1)
    ab = t.burning_area(w)
    integral = float(np.sum(0.5 * (ab[1:] + ab[:-1]) * np.diff(w)))
    return abs(integral - t.volume0) / t.volume0


def contour_polylines(seg: Mapping[str, Any], web: float, *, map_size: int = MAP_DEFAULT, backend: str = "auto",
                      cancel: Callable[[], None] | None = None) -> list[list[list[float]]]:
    """Polylines of the burning front at one web, in metres (burnback contour views, SOL-03;
    the port drawing of SOL-10). Uses the map for every shape with a port."""
    s = grains.validate(seg)
    if s["shape"] == "end_burner":
        return []
    grid = grains.make_grid(s["outer_diameter_m"], int(map_size))
    X, Y = grid.mesh()
    r = np.hypot(X, Y)
    T, _ = fmm.distance_map(grains.phi0(s, grid, cancel), grid.h, backend, cancel=cancel, limit=r <= grid.radius + 3.0 * grid.h)
    return _chain(_segments_at(T, grid, float(web)), grid.h)


def _segments_at(T: np.ndarray, grid: grains.Grid, level: float) -> list[tuple[float, float, float, float]]:
    n, h, x0, R = grid.n, grid.h, float(grid.x[0]), grid.radius
    a, b, c, d = T[:-1, :-1] - level, T[:-1, 1:] - level, T[1:, 1:] - level, T[1:, :-1] - level
    ok = np.isfinite(a) & np.isfinite(b) & np.isfinite(c) & np.isfinite(d)
    sa, sb, sc, sd = a > 0, b > 0, c > 0, d > 0
    mixed = ok & ~((sa == sb) & (sb == sc) & (sc == sd))
    out = []
    for i, j in zip(*np.nonzero(mixed)):
        va, vb, vc, vd = a[i, j], b[i, j], c[i, j], d[i, j]
        xj, yi = x0 + h * j, x0 + h * i
        pts = {}
        if (va > 0) != (vb > 0):
            pts[0] = (xj + h * va / (va - vb), yi)
        if (vb > 0) != (vc > 0):
            pts[1] = (xj + h, yi + h * vb / (vb - vc))
        if (vd > 0) != (vc > 0):
            pts[2] = (xj + h * vd / (vd - vc), yi + h)
        if (va > 0) != (vd > 0):
            pts[3] = (xj, yi + h * va / (va - vd))
        if len(pts) == 2:
            pairs = [tuple(pts)]
        else:
            same = ((va + vb + vc + vd) > 0) == (va > 0)
            pairs = [(0, 1), (2, 3)] if same else [(0, 3), (1, 2)]
        for p, q in pairs:
            (x1, y1), (x2, y2) = pts[p], pts[q]
            if math.hypot(0.5 * (x1 + x2), 0.5 * (y1 + y2)) <= R:
                out.append((x1, y1, x2, y2))
    return out


def _chain(segs: list[tuple[float, float, float, float]], h: float) -> list[list[list[float]]]:
    """Join marching-squares segments into polylines (end points shared between neighbouring
    cells are identical up to rounding)."""
    q = 1e-6 * h

    def key(x, y):
        return (round(x / q), round(y / q))

    ends: dict[tuple, list[int]] = {}
    for n, (x1, y1, x2, y2) in enumerate(segs):
        ends.setdefault(key(x1, y1), []).append(n)
        ends.setdefault(key(x2, y2), []).append(n)
    used = [False] * len(segs)
    lines = []
    for start in range(len(segs)):
        if used[start]:
            continue
        used[start] = True
        x1, y1, x2, y2 = segs[start]
        line = [[x1, y1], [x2, y2]]
        for forward in (True, False):
            while True:
                tip = line[-1] if forward else line[0]
                nxt = next((m for m in ends.get(key(*tip), []) if not used[m]), None)
                if nxt is None:
                    break
                used[nxt] = True
                a1, b1, a2, b2 = segs[nxt]
                other = [a2, b2] if key(a1, b1) == key(*tip) else [a1, b1]
                if forward:
                    line.append(other)
                else:
                    line.insert(0, other)
        lines.append(line)
    return lines


def port_outline(seg: Mapping[str, Any], map_size: int = 256) -> list[list[list[float]]]:
    """Initial port outline of a validated segment as polylines (m): marching squares on the
    signed port function itself (its zero contour is the port wall), so no fast marching."""
    grid = grains.make_grid(seg["outer_diameter_m"], int(map_size))
    lines = _chain(_segments_at(grains.phi0(seg, grid), grid, 0.0), grid.h)
    return [simplify(ln, 0.02 * grid.h) for ln in lines if len(ln) >= 3]


def front_sets(tables: list[SegmentTable], levels: int) -> tuple[list[dict], list[int | None]]:
    """Burning fronts for the Burnback page (SOL-03): one set per distinct cross-section, and for
    each segment the index of its set (None for a segment without a port). Closed-form shapes
    give circles {"c": [x, y, r]}; map shapes give the polylines {"p": [x0, y0, x1, y1, ...]}
    the solver took from its distance map. Coordinates in metres, rounded to 0.1 micrometre."""
    sets: list[dict] = []
    index: list[int | None] = []
    seen: dict[str, int] = {}
    for t in tables:
        cs = t.cs
        if cs.path == "end-face":
            index.append(None)
            continue
        key = _key(cs.seg, cs.map_size, cs.backend, 0)
        if key in seen:
            index.append(seen[key])
            continue
        seg = cs.seg
        R = 0.5 * seg["outer_diameter_m"]
        if cs.path == "analytic":
            webs = np.linspace(0.0, cs.web, int(levels) + 1).tolist()
            fronts = []
            for w in webs:
                f = []
                rc = 0.5 * seg["core_diameter_m"] + w
                if rc <= R * (1 + 1e-12):
                    f.append({"c": [0.0, 0.0, min(rc, R)]})
                if seg["shape"] == "rod_tube":
                    rr = 0.5 * seg["rod_diameter_m"] - w
                    if rr > 0.5 * seg["support_diameter_m"]:
                        f.append({"c": [0.0, 0.0, rr]})
                fronts.append(f)
            entry = {"method": "closed form", "map_size": None, "backend": None}
        else:
            webs = list(cs.contour_webs)
            fronts = [[{"p": [round(v, 7) for pt in ln for v in pt]} for ln in lines] for lines in cs.contours]
            entry = {"method": "fast-marching map", "map_size": cs.map_size, "backend": cs.backend}
        inert = 0.5 * seg.get("support_diameter_m", 0.0) if seg["shape"] == "rod_tube" else 0.0
        entry.update(shape=seg["shape"], outer_radius_m=R, inert_radius_m=inert, web_m=webs, fronts=fronts)
        seen[key] = len(sets)
        index.append(len(sets))
        sets.append(entry)
    return sets, index
