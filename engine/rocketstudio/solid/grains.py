"""SOL-02: the grain library. Each shape gives the initial port of one segment as a level set
phi0(x, y) on the cross-section (negative in the port, positive in the propellant, zero on the
burning surface), built from exact signed-distance primitives; fast marching (fmm.py) turns it
into distance through the web. Shapes with a closed-form burnback also give it directly
(`analytic_table`), which the solver uses and verify_T8 K1 compares with the map.

Shapes and their parameters (all lengths in metres, cross-section centred on the grain axis):

  bates        core_diameter                         cylindrical port, ends burning (default)
  tubular      core_diameter                         cylindrical port, both ends inhibited (default)
  star         points, tip_radius, valley_radius     star polygon: tips at tip_radius, valleys at
                                                     valley_radius
  finocyl      core_diameter, fins, fin_width,       cylindrical port with rectangular fins that
               fin_length                            reach fin_length beyond the core radius
  moon         core_diameter, core_offset            cylindrical port off the axis
  c_slot       slot_width, slot_offset               slot from x = slot_offset out to the case wall
  slotted      slots, slot_width, slot_length,       rectangular slots from the axis to slot_length
               core_diameter (0 = none)              (4 slots = cross-shaped port)
  end_burner   (none)                                solid cylinder burning on its aft face
  rod_tube     core_diameter, rod_diameter,          tube burning on its bore plus a rod burning on
               support_diameter (0 = none)           its outside; the support does not burn
  custom       polygons [[ [x, y], ... ], ...]       port outlines drawn in the app or read from DXF

The outer surface is bonded to the case or liner and never burns. Faces: `inhibited.forward`,
`inhibited.aft` (end faces) and `inhibited.port` (the port surface) per segment.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Mapping

import numpy as np

SHAPES = ("bates", "tubular", "star", "finocyl", "moon", "c_slot", "slotted", "end_burner", "rod_tube", "custom")
ANALYTIC = ("bates", "tubular", "end_burner", "rod_tube")
DEFAULT_INHIBITED = {"tubular": (True, True), "end_burner": (True, False)}     # (forward, aft)
MAX_POLYGON_POINTS = 20000
SEGMENT_CHUNK = 64


class GrainError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


# ------------------------------------------------------------------------------ primitives

def sd_circle(X, Y, cx: float, cy: float, r: float):
    return np.hypot(X - cx, Y - cy) - r


def sd_box(X, Y, cx: float, cy: float, half_len: float, half_wid: float, angle: float):
    """Rectangle centred at (cx, cy), half_len along the direction `angle`, half_wid across."""
    c, s = math.cos(angle), math.sin(angle)
    u = (X - cx) * c + (Y - cy) * s
    v = -(X - cx) * s + (Y - cy) * c
    qx, qy = np.abs(u) - half_len, np.abs(v) - half_wid
    return np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0)) + np.minimum(np.maximum(qx, qy), 0.0)


def polygon_area(pts) -> float:
    p = np.asarray(pts, dtype=float)
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def sd_polygon(X, Y, pts):
    """Exact signed distance to a closed polygon (negative inside, even-odd rule)."""
    p = np.asarray(pts, dtype=float)
    if p.ndim != 2 or p.shape[1] != 2 or len(p) < 3:
        raise GrainError("BAD_POLYGON", "a port outline needs at least 3 points", field="polygons")
    if len(p) > MAX_POLYGON_POINTS:
        raise GrainError("BAD_POLYGON", f"a port outline may hold at most {MAX_POLYGON_POINTS} points", field="polygons")
    shape = np.shape(X)
    x, y = np.ravel(X), np.ravel(Y)
    d2 = np.full(x.shape, np.inf)
    inside = np.zeros(x.shape, dtype=bool)
    a, b = p, np.roll(p, -1, axis=0)
    for i in range(0, len(p), SEGMENT_CHUNK):
        ax, ay = a[i:i + SEGMENT_CHUNK, 0][:, None], a[i:i + SEGMENT_CHUNK, 1][:, None]
        bx, by = b[i:i + SEGMENT_CHUNK, 0][:, None], b[i:i + SEGMENT_CHUNK, 1][:, None]
        ex, ey = bx - ax, by - ay
        wx, wy = x[None, :] - ax, y[None, :] - ay
        ee = ex * ex + ey * ey
        tt = np.clip((wx * ex + wy * ey) / np.where(ee > 0, ee, 1.0), 0.0, 1.0)
        dx, dy = wx - ex * tt, wy - ey * tt
        d2 = np.minimum(d2, np.min(dx * dx + dy * dy, axis=0))
        # even-odd crossing test of the horizontal ray to +x
        cond = (ay > y[None, :]) != (by > y[None, :])
        with np.errstate(divide="ignore", invalid="ignore"):
            xi = ax + (y[None, :] - ay) * ex / np.where(ey != 0, ey, 1.0)
        inside ^= (np.sum(cond & (x[None, :] < xi), axis=0) % 2).astype(bool)
    d = np.sqrt(d2)
    return np.where(inside, -d, d).reshape(shape)


# ------------------------------------------------------------------------------ shapes

@dataclass(frozen=True)
class Grid:
    n: int
    h: float
    x: np.ndarray            # node coordinates along one axis (same for y)
    radius: float            # grain outer radius

    def mesh(self):
        return np.meshgrid(self.x, self.x)


def make_grid(outer_diameter: float, n: int) -> Grid:
    """n x n nodes covering the grain disc with a two-cell margin."""
    if n < 32:
        raise GrainError("BAD_MAP_SIZE", "the port map needs at least 32 points across", field="map_size")
    R = 0.5 * outer_diameter
    h = 2.0 * R / (n - 5)
    return Grid(n=n, h=h, x=-R - 2.0 * h + h * np.arange(n), radius=R)


def _f(seg: Mapping[str, Any], key: str, lo: float | None = None, hi: float | None = None, default: Any = None,
       strict: bool = True) -> float:
    v = seg.get(key, default)
    if v is None:
        raise GrainError("MISSING_FIELD", f"{seg.get('shape', 'grain')}: {key} is required", field=key)
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise GrainError("BAD_VALUE", f"{key} must be a number", field=key) from None
    if not math.isfinite(v):
        raise GrainError("BAD_VALUE", f"{key} must be finite", field=key)
    if lo is not None and (v <= lo if strict else v < lo):
        raise GrainError("BAD_VALUE", f"{key} must be {'above' if strict else 'at least'} {lo:g}", field=key)
    if hi is not None and v >= hi:
        raise GrainError("BAD_VALUE", f"{key} = {v:g} m does not fit inside the grain (limit {hi:g} m)",
                         fix="reduce it or increase the grain diameter", field=key)
    return v


def _n(seg: Mapping[str, Any], key: str, lo: int, hi: int) -> int:
    v = seg.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v or not lo <= int(v) <= hi:
        raise GrainError("BAD_VALUE", f"{key} must be a whole number from {lo} to {hi}", field=key)
    return int(v)


def star_polygon(points: int, tip_radius: float, valley_radius: float) -> list[list[float]]:
    pts = []
    for k in range(2 * points):
        r = tip_radius if k % 2 == 0 else valley_radius
        a = math.pi * k / points
        pts.append([r * math.cos(a), r * math.sin(a)])
    return pts


def validate(seg: Mapping[str, Any]) -> dict:
    """Checked copy of one segment's geometry (shape, outer diameter, length, shape parameters)."""
    shape = seg.get("shape")
    if shape not in SHAPES:
        raise GrainError("UNKNOWN_SHAPE", f"unknown grain shape {shape!r}", fix="one of: " + ", ".join(SHAPES),
                         field="shape")
    D = _f(seg, "outer_diameter_m", 0.0)
    L = _f(seg, "length_m", 0.0)
    R = 0.5 * D
    out: dict[str, Any] = {"shape": shape, "outer_diameter_m": D, "length_m": L}
    if shape in ("bates", "tubular"):
        out["core_diameter_m"] = _f(seg, "core_diameter_m", 0.0, D)
    elif shape == "star":
        out["points"] = _n(seg, "points", 3, 64)
        out["tip_radius_m"] = _f(seg, "tip_radius_m", 0.0, R)
        out["valley_radius_m"] = _f(seg, "valley_radius_m", 0.0, out["tip_radius_m"])
    elif shape == "finocyl":
        out["core_diameter_m"] = _f(seg, "core_diameter_m", 0.0, D)
        out["fins"] = _n(seg, "fins", 1, 64)
        out["fin_width_m"] = _f(seg, "fin_width_m", 0.0, D)
        out["fin_length_m"] = _f(seg, "fin_length_m", 0.0, R - 0.5 * out["core_diameter_m"])
    elif shape == "moon":
        out["core_diameter_m"] = _f(seg, "core_diameter_m", 0.0, D)
        out["core_offset_m"] = _f(seg, "core_offset_m", 0.0, R - 0.5 * out["core_diameter_m"], strict=False)
    elif shape == "c_slot":
        out["slot_width_m"] = _f(seg, "slot_width_m", 0.0, D)
        out["slot_offset_m"] = _f(seg, "slot_offset_m", -R, R, default=0.0)
    elif shape == "slotted":
        out["slots"] = _n(seg, "slots", 1, 64)
        out["slot_width_m"] = _f(seg, "slot_width_m", 0.0, D)
        out["slot_length_m"] = _f(seg, "slot_length_m", 0.0, R)
        out["core_diameter_m"] = _f(seg, "core_diameter_m", 0.0, D, default=0.0, strict=False)
    elif shape == "rod_tube":
        out["core_diameter_m"] = _f(seg, "core_diameter_m", 0.0, D)
        out["rod_diameter_m"] = _f(seg, "rod_diameter_m", 0.0, out["core_diameter_m"])
        out["support_diameter_m"] = _f(seg, "support_diameter_m", 0.0, out["rod_diameter_m"], default=0.0, strict=False)
    elif shape == "custom":
        polys = seg.get("polygons")
        if not isinstance(polys, (list, tuple)) or not polys:
            raise GrainError("MISSING_FIELD", "custom: polygons (port outlines) are required", field="polygons")
        clean = []
        for poly in polys:
            try:
                p = np.asarray(poly, dtype=float)
            except (TypeError, ValueError):
                raise GrainError("BAD_POLYGON", "port outlines must be lists of [x, y] points", field="polygons") from None
            if p.ndim != 2 or p.shape[1] != 2 or len(p) < 3 or not np.all(np.isfinite(p)):
                raise GrainError("BAD_POLYGON", "a port outline needs at least 3 finite [x, y] points", field="polygons")
            if len(p) > MAX_POLYGON_POINTS:
                raise GrainError("BAD_POLYGON", f"a port outline may hold at most {MAX_POLYGON_POINTS} points",
                                 field="polygons")
            if abs(polygon_area(p)) <= 0.0:
                raise GrainError("BAD_POLYGON", "a port outline has zero area", field="polygons")
            clean.append(p.tolist())
        out["polygons"] = clean
    inh = seg.get("inhibited") or {}
    if not isinstance(inh, Mapping):
        raise GrainError("BAD_VALUE", "inhibited must be an object {forward, aft, port}", field="inhibited")
    fwd0, aft0 = DEFAULT_INHIBITED.get(shape, (False, False))
    fwd = bool(inh.get("forward", fwd0))
    aft = bool(inh.get("aft", aft0))
    port = bool(inh.get("port", False))
    if shape == "end_burner":
        fwd, port = True, False                       # by definition: burns on the aft face only
        if aft:
            raise GrainError("NOTHING_BURNS", "an end burner with its aft face inhibited has no burning surface",
                             field="inhibited")
    if port and fwd and aft:
        raise GrainError("NOTHING_BURNS", "every face of this segment is inhibited", field="inhibited")
    out["inhibited"] = {"forward": fwd, "aft": aft, "port": port}
    return out


def phi0(seg: Mapping[str, Any], grid: Grid, cancel: Callable[[], None] | None = None) -> np.ndarray:
    """Level set of the initial port on the grid (negative in the port). `seg` is validated. `cancel` is
    called between the port's pieces (fins, slots, polygons) so a job can stop inside a large map."""
    tick = cancel or (lambda: None)
    X, Y = grid.mesh()
    s = seg["shape"]
    R = grid.radius
    big = 4.0 * R
    if s in ("bates", "tubular"):
        return sd_circle(X, Y, 0.0, 0.0, 0.5 * seg["core_diameter_m"])
    if s == "moon":
        return sd_circle(X, Y, seg["core_offset_m"], 0.0, 0.5 * seg["core_diameter_m"])
    if s == "rod_tube":
        r = np.hypot(X, Y)
        return np.maximum(r - 0.5 * seg["core_diameter_m"], 0.5 * seg["rod_diameter_m"] - r)
    if s == "star":
        return sd_polygon(X, Y, star_polygon(seg["points"], seg["tip_radius_m"], seg["valley_radius_m"]))
    if s == "finocyl":
        rc = 0.5 * seg["core_diameter_m"]
        phi = sd_circle(X, Y, 0.0, 0.0, rc)
        tip = rc + seg["fin_length_m"]
        for k in range(seg["fins"]):
            tick()
            a = 2.0 * math.pi * k / seg["fins"]
            phi = np.minimum(phi, sd_box(X, Y, 0.5 * tip * math.cos(a), 0.5 * tip * math.sin(a), 0.5 * tip,
                                         0.5 * seg["fin_width_m"], a))
        return phi
    if s == "slotted":
        phi = np.full(X.shape, np.inf)
        if seg["core_diameter_m"] > 0:
            phi = sd_circle(X, Y, 0.0, 0.0, 0.5 * seg["core_diameter_m"])
        ln = seg["slot_length_m"]
        for k in range(seg["slots"]):
            tick()
            a = 2.0 * math.pi * k / seg["slots"]
            phi = np.minimum(phi, sd_box(X, Y, 0.5 * ln * math.cos(a), 0.5 * ln * math.sin(a), 0.5 * ln,
                                         0.5 * seg["slot_width_m"], a))
        return phi
    if s == "c_slot":
        x0 = seg["slot_offset_m"]
        return sd_box(X, Y, 0.5 * (x0 + big), 0.0, 0.5 * (big - x0), 0.5 * seg["slot_width_m"], 0.0)
    if s == "custom":
        phi = np.full(X.shape, np.inf)
        for poly in seg["polygons"]:
            tick()
            phi = np.minimum(phi, sd_polygon(X, Y, poly))
        return phi
    raise GrainError("NO_MAP", f"{s} has no port map (it burns on its end face)")


def outline(seg: Mapping[str, Any], n_arc: int = 180) -> list[list[list[float]]]:
    """Closed polylines of the initial port outline, for drawings (SOL-10 .dxf). Circles are
    returned as n_arc-gons here; the DXF writer draws true circles from `circles()`."""
    s = seg["shape"]
    if s == "star":
        return [star_polygon(seg["points"], seg["tip_radius_m"], seg["valley_radius_m"])]
    if s == "custom":
        return [list(map(list, p)) for p in seg["polygons"]]
    return []


def circles(seg: Mapping[str, Any]) -> list[tuple[float, float, float]]:
    """(cx, cy, r) circles that are part of the initial port outline, for drawings."""
    s = seg["shape"]
    if s in ("bates", "tubular"):
        return [(0.0, 0.0, 0.5 * seg["core_diameter_m"])]
    if s == "moon":
        return [(seg["core_offset_m"], 0.0, 0.5 * seg["core_diameter_m"])]
    if s == "rod_tube":
        out = [(0.0, 0.0, 0.5 * seg["core_diameter_m"]), (0.0, 0.0, 0.5 * seg["rod_diameter_m"])]
        if seg["support_diameter_m"] > 0:
            out.append((0.0, 0.0, 0.5 * seg["support_diameter_m"]))
        return out
    return []


# ------------------------------------------------------------------------------ analytic burnback

def web_2d(seg: Mapping[str, Any]) -> float | None:
    """Web at which the cross-section is fully burnt, for the closed-form shapes."""
    s = seg["shape"]
    D = seg["outer_diameter_m"]
    if s in ("bates", "tubular"):
        return 0.5 * (D - seg["core_diameter_m"])
    if s == "rod_tube":
        return max(0.5 * (D - seg["core_diameter_m"]), 0.5 * (seg["rod_diameter_m"] - seg["support_diameter_m"]))
    return None


def analytic_table(seg: Mapping[str, Any], w: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """(burning perimeter, port area) of the cross-section at each web w, in closed form, or
    None for a shape that needs the map. The perimeter is zero once the web is gone; the port
    area is then the whole cross-section (less an inert support)."""
    s = seg["shape"]
    D = seg["outer_diameter_m"]
    w = np.asarray(w, dtype=float)
    if s in ("bates", "tubular"):
        d = seg["core_diameter_m"]
        web = 0.5 * (D - d)
        live = w < web
        per = np.where(live, math.pi * (d + 2.0 * w), 0.0)
        area = np.where(live, 0.25 * math.pi * (d + 2.0 * w) ** 2, 0.25 * math.pi * D * D)
        return per, area
    if s == "rod_tube":
        dc, dr, ds = seg["core_diameter_m"], seg["rod_diameter_m"], seg["support_diameter_m"]
        tube_live = w < 0.5 * (D - dc)
        rod_live = w < 0.5 * (dr - ds)
        per = np.where(tube_live, math.pi * (dc + 2.0 * w), 0.0) + np.where(rod_live, math.pi * (dr - 2.0 * w), 0.0)
        outer = np.where(tube_live, 0.25 * math.pi * (dc + 2.0 * w) ** 2, 0.25 * math.pi * D * D)
        inner = np.where(rod_live, 0.25 * math.pi * (dr - 2.0 * w) ** 2, 0.25 * math.pi * ds * ds)
        return per, outer - inner
    return None


def cross_section_area(seg: Mapping[str, Any]) -> float:
    """Area of the grain disc that can hold propellant (the disc less an inert rod support)."""
    a = 0.25 * math.pi * seg["outer_diameter_m"] ** 2
    if seg["shape"] == "rod_tube":
        a -= 0.25 * math.pi * seg["support_diameter_m"] ** 2
    return a
