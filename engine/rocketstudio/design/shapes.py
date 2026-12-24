"""DES-02: nose cone and transition profiles, and the volume, CG and inertia of a body of revolution.

Profiles are the standard families (Crowell, "The Descriptive Geometry of Nose Cones", 1996; the
Haack series in Sears-Haack form). Radius r(x) at distance x from the front, length L, base radius R,
shape parameter k:

  conical      r = R x / L
  ogive        circular arc through the tip (0, 0) and the base (L, R) whose centre lies on the line
               r = -y0 at axial station L/k (k = 1 tangent ogive: slope 0 at the base; 0 < k < 1
               secant ogives, which bulge past the cone; k -> 0 tends to the cone). With xc = L/k the
               end conditions give y0 = (2 L xc - L^2 - R^2) / (2 R) and rho^2 = xc^2 + y0^2, so
               r = sqrt(rho^2 - (xc - x)^2) - y0. This is the parametrisation OpenRocket documents and
               stores in .ork files, so imported shape parameters mean the same thing.
  ellipsoid    r = R sqrt(2 xi - xi^2),          xi = x / L
  power        r = R xi^k,                        0 < k <= 1 (k = 1 cone, k = 0.5 "1/2 power")
  parabolic    r = R (2 xi - k xi^2) / (2 - k),   0 <= k <= 1 (k = 1 tangent parabola)
  haack        r = R / sqrt(pi) sqrt(theta - sin(2 theta)/2 + C sin^3 theta), theta = acos(1 - 2 xi),
               C = 0 LD-Haack (Von Karman), C = 1/3 LV-Haack

A transition from radius r1 (front) to r2 (aft) uses the same profile. Unclipped: the profile is
scaled so it spans exactly r1..r2 over L. Clipped: the profile of a longer nose of base radius
max(r1, r2) is cut where its radius equals min(r1, r2), so the shape is the front (or back) part of a
full nose cone.

Wall thickness t is measured perpendicular to the surface: the inner radius is
r_i = r - t sqrt(1 + r'^2), and where that is <= 0 the part is solid. "Filled" makes the whole
part solid. Mass properties are integrated over N frustum slices on a Chebyshev-spaced grid (dense
near both ends, where ellipsoid and Haack slopes are infinite); each slice is exact for a frustum.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

SHAPES = ("conical", "ogive", "ellipsoid", "power", "parabolic", "haack")
# default shape parameter of each family (OpenRocket's defaults, so a bare .ork shape means the same)
DEFAULT_PARAM = {"conical": 0.0, "ogive": 1.0, "ellipsoid": 0.0, "power": 0.5, "parabolic": 1.0, "haack": 0.0}
PARAM_RANGE = {"conical": (0.0, 0.0), "ogive": (0.0, 1.0), "ellipsoid": (0.0, 0.0), "power": (0.0, 1.0),
               "parabolic": (0.0, 1.0), "haack": (0.0, 1.0 / 3.0)}
SLICES = 2000


class ShapeError(ValueError):
    pass


def check_shape(shape: str, k: float) -> None:
    if shape not in SHAPES:
        raise ShapeError(f"unknown shape {shape!r}; one of {', '.join(SHAPES)}")
    lo, hi = PARAM_RANGE[shape]
    if not (lo - 1e-12 <= k <= hi + 1e-12):
        raise ShapeError(f"{shape} shape parameter {k} outside {lo}..{hi}")


def nose_radius(shape: str, x, L: float, R: float, k: float):
    """DES-02: radius of a nose of length L and base radius R at distance x (array) from the tip."""
    x = np.clip(np.asarray(x, dtype=float), 0.0, L)
    if L <= 0 or R <= 0:
        return np.zeros_like(x)
    xi = x / L
    if shape == "conical":
        return R * xi
    if shape == "ogive":
        if k < 1e-3:
            return R * xi
        xc = L / k
        y0 = (2.0 * L * xc - L * L - R * R) / (2.0 * R)
        rho2 = xc * xc + y0 * y0
        return np.sqrt(np.maximum(rho2 - (xc - x) ** 2, 0.0)) - y0
    if shape == "ellipsoid":
        return R * np.sqrt(np.maximum(2.0 * xi - xi * xi, 0.0))
    if shape == "power":
        if k <= 0:
            return np.where(xi > 0, R, 0.0)
        return R * np.power(xi, k)
    if shape == "parabolic":
        return R * (2.0 * xi - k * xi * xi) / (2.0 - k)
    if shape == "haack":
        th = np.arccos(np.clip(1.0 - 2.0 * xi, -1.0, 1.0))
        return R / math.sqrt(math.pi) * np.sqrt(np.maximum(th - np.sin(2.0 * th) / 2.0 + k * np.sin(th) ** 3, 0.0))
    raise ShapeError(f"unknown shape {shape!r}")


def _clip_length(shape: str, L: float, r_small: float, r_big: float, k: float) -> float:
    """Length L' of the full nose (base r_big) whose radius at L' - L equals r_small (clipped)."""
    if r_small <= 0:
        return L
    lo, hi = L, L * 2.0
    while float(nose_radius(shape, hi - L, hi, r_big, k)) < r_small:
        hi *= 2.0
        if hi > L * 1e9:
            return hi
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if float(nose_radius(shape, mid - L, mid, r_big, k)) < r_small:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


@dataclass(frozen=True)
class Profile:
    """DES-02: outer radius along a nose cone or transition (x from its front)."""
    shape: str
    length: float
    r_fore: float
    r_aft: float
    k: float = 0.0
    clipped: bool = True

    def __post_init__(self):
        check_shape(self.shape, self.k)

    def radius(self, x):
        x = np.asarray(x, dtype=float)
        L, r1, r2 = self.length, self.r_fore, self.r_aft
        if L <= 0:
            return np.full_like(x, max(r1, r2))
        if abs(r1 - r2) < 1e-15:
            return np.full_like(x, r1)
        small, big = min(r1, r2), max(r1, r2)
        grow = r2 > r1                              # radius grows from front to aft
        u = x if grow else L - x                    # distance from the small end
        if self.shape == "conical":
            return small + (big - small) * np.clip(u / L, 0, 1)
        if self.clipped and small > 0:
            Lf = _clip_length(self.shape, L, small, big, self.k)
            return nose_radius(self.shape, u + (Lf - L), Lf, big, self.k)
        return small + nose_radius(self.shape, u, L, big - small, self.k)


def grid(L: float, n: int = SLICES) -> np.ndarray:
    """Slice boundaries 0..L, dense near both ends (Chebyshev spacing)."""
    u = np.linspace(0.0, 1.0, n + 1)
    return L * (1.0 - np.cos(np.pi * u)) / 2.0


@dataclass
class Body:
    """Mass properties of a body of revolution about its own front (x from the front)."""
    volume: float
    cg_x: float               # from the front
    i_axial_per_density: float     # integral of r^2 dm about the axis, divided by density
    i_trans_per_density: float     # about a transverse axis through the CG, divided by density
    wetted_area: float
    planform_area: float


def revolve(radius_fn, L: float, thickness: float, filled: bool, n: int = SLICES) -> Body:
    """DES-05: volume, CG and inertia of the solid between outer r(x) and inner r - t sqrt(1 + r'^2)."""
    if L <= 0:
        return Body(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    x = grid(L, n)
    ro = np.asarray(radius_fn(x), dtype=float)
    dx = np.diff(x)
    r1, r2 = ro[:-1], ro[1:]
    hyp = np.sqrt((r2 - r1) ** 2 + dx ** 2)
    if filled or thickness <= 0:
        a1 = np.zeros_like(r1)
        a2 = np.zeros_like(r2)
    else:
        off = thickness * hyp / np.where(dx > 0, dx, 1.0)
        a1 = np.maximum(r1 - off, 0.0)
        a2 = np.maximum(r2 - off, 0.0)
    v_out = np.pi * dx * (r1 * r1 + r1 * r2 + r2 * r2) / 3.0
    v_in = np.pi * dx * (a1 * a1 + a1 * a2 + a2 * a2) / 3.0
    # frustum centroid from its small x end: dx (r1^2 + 2 r1 r2 + 3 r2^2) / (4 (r1^2 + r1 r2 + r2^2))
    def cx(p, q):
        den = p * p + p * q + q * q
        return np.where(den > 0, dx * (p * p + 2 * p * q + 3 * q * q) / (4.0 * np.where(den > 0, den, 1.0)), dx / 2.0)
    m_out_x = v_out * (x[:-1] + cx(r1, r2))
    m_in_x = v_in * (x[:-1] + cx(a1, a2))
    vol = float(np.sum(v_out - v_in))
    if vol <= 0:
        return Body(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    cg = float(np.sum(m_out_x - m_in_x) / vol)
    dv = v_out - v_in
    xm = x[:-1] + dx / 2.0
    ro2 = (r1 * r1 + r2 * r2) / 2.0
    ri2 = (a1 * a1 + a2 * a2) / 2.0
    # each slice as a thin annular disc: axial (ro^2 + ri^2)/2 per unit mass; transverse about its own
    # centre (ro^2 + ri^2)/4 + dx^2/12, then moved to the body's CG
    i_ax = float(np.sum(dv * (ro2 + ri2) / 2.0))
    i_tr = float(np.sum(dv * ((ro2 + ri2) / 4.0 + dx * dx / 12.0 + (xm - cg) ** 2)))
    wet = float(np.sum(np.pi * (r1 + r2) * hyp))
    plan = float(np.sum((r1 + r2) * dx))
    return Body(vol, cg, i_ax, i_tr, wet, plan)


def cylinder(L: float, r_out: float, r_in: float = 0.0) -> Body:
    """DES-05: exact hollow cylinder (tube, ring, disc)."""
    r_in = max(0.0, min(r_in, r_out))
    a = math.pi * (r_out * r_out - r_in * r_in)
    v = a * L
    s = r_out * r_out + r_in * r_in
    return Body(v, L / 2.0, v * s / 2.0, v * (s / 4.0 + L * L / 12.0), 2 * math.pi * r_out * L, 2 * r_out * L)
