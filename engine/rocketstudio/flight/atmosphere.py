"""Atmosphere and wind for the flight module (FLT-02; PLAN 8.1, 8.7).

* `ISA`: U.S. Standard Atmosphere 1976 (NOAA/NASA/USAF), layers to 84.852 km geopotential.
  The hydrostatic constant uses the standard's own g0*M0/R* = 0.034163195 K/m; density and
  speed of sound use R = 287.053 J/(kg K) and gamma = 1.4 (PLAN 8.1).
* `LayeredAtmosphere`: tabulated profile against altitude above sea level (ASL): temperature,
  pressure, density, speed of sound and wind components. Built from wind levels on top of ISA,
  or from any other source (e.g. a RocketPy Environment sampled by the adapter).
* `Vacuum`: zero pressure and density (analytic checks).

Conventions (PLAN 8.7, ADR-006):
* Wind is given meteorologically: speed and the direction it blows FROM, degrees clockwise from
  North. Components are East (u) and North (v) velocity of the air: u = -s sin(from),
  v = -s cos(from). A west wind (from 270 deg) has u > 0.
* Wind levels are heights above ground level (AGL); profiles are stored against ASL altitude.

All quantities SI. Every atmosphere can produce a `UniformTable` (fixed altitude step) that
the 3-DOF interpolates with O(1) index arithmetic.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

G0 = 9.80665                 # m/s2, PLAN 8.1
R_AIR = 287.053              # J/(kg K), PLAN 8.1
GAMMA = 1.4
GMR = 0.034163195            # K/m, g0*M0/R* in U.S. Standard Atmosphere 1976
R0_EARTH = 6356766.0         # m, U.S. Standard Atmosphere 1976 effective Earth radius

# (geopotential base m, base temperature K, lapse rate K/m)
_LAYERS = [(0.0, 288.15, -0.0065), (11000.0, 216.65, 0.0), (20000.0, 216.65, 0.001),
           (32000.0, 228.65, 0.0028), (47000.0, 270.65, 0.0), (51000.0, 270.65, -0.0028),
           (71000.0, 214.65, -0.002), (84852.0, 186.946, 0.0)]


def _base_pressures():
    p = [101325.0]
    for (h0, t0, lr), (h1, _, _) in zip(_LAYERS[:-1], _LAYERS[1:]):
        if lr == 0.0:
            p.append(p[-1] * math.exp(-GMR * (h1 - h0) / t0))
        else:
            p.append(p[-1] * (t0 / (t0 + lr * (h1 - h0))) ** (GMR / lr))
    return p


_P_BASE = _base_pressures()


def geopotential(z_geometric_m: float) -> float:
    """Geopotential altitude (m') from geometric altitude (m), US 1976 Earth radius."""
    return R0_EARTH * z_geometric_m / (R0_EARTH + z_geometric_m)


def isa_geopotential(h: float):
    """(T K, p Pa, rho kg/m3, a m/s) at geopotential altitude h (m'). Below 0 extends layer 1."""
    i = 0
    while i + 1 < len(_LAYERS) and h >= _LAYERS[i + 1][0]:
        i += 1
    h0, t0, lr = _LAYERS[i]
    p0 = _P_BASE[i]
    t = t0 + lr * (h - h0)
    if lr == 0.0:
        p = p0 * math.exp(-GMR * (h - h0) / t0)
    else:
        p = p0 * (t0 / t) ** (GMR / lr)
    return t, p, p / (R_AIR * t), math.sqrt(GAMMA * R_AIR * t)


def wind_uv(speed_m_s: float, from_deg: float):
    """East and North air-velocity components of a wind blowing FROM `from_deg` (clockwise from N)."""
    r = math.radians(from_deg)
    return -speed_m_s * math.sin(r), -speed_m_s * math.cos(r)


def wind_from(u: float, v: float):
    """Inverse of wind_uv: (speed, direction it blows FROM in degrees clockwise from North)."""
    s = math.hypot(u, v)
    if s == 0.0:
        return 0.0, 0.0
    return s, math.degrees(math.atan2(-u, -v)) % 360.0


@dataclass
class UniformTable:
    """Profile on a uniform altitude grid (ASL): z0 + k*dz. Columns: rho, a, u, v, p, T."""
    z0: float
    dz: float
    rho: np.ndarray
    a: np.ndarray
    u: np.ndarray
    v: np.ndarray
    p: np.ndarray
    T: np.ndarray

    def __post_init__(self):
        self.n = len(self.rho)
        # Python lists for the scalar 3-DOF path (list indexing is much faster than numpy scalars)
        self.rho_l, self.a_l = self.rho.tolist(), self.a.tolist()
        self.u_l, self.v_l = self.u.tolist(), self.v.tolist()


class _Atmosphere:
    """Common interface: at(z_asl) -> (T, p, rho, a); at_full adds (u, v)."""

    def at(self, z_asl: float):
        return self.at_full(z_asl)[:4]

    def at_full(self, z_asl: float):  # pragma: no cover - abstract
        raise NotImplementedError

    def table(self, z_min: float, z_max: float, dz: float = 5.0) -> UniformTable:
        n = int(math.ceil((z_max - z_min) / dz)) + 2
        z = z_min + dz * np.arange(n)
        cols = np.array([self.at_full(float(zz)) for zz in z])
        return UniformTable(z_min, dz, rho=cols[:, 2], a=cols[:, 3], u=cols[:, 4], v=cols[:, 5],
                            p=cols[:, 1], T=cols[:, 0])


def isa_geopotential_array(h):
    """Vectorised isa_geopotential for an array of geopotential altitudes."""
    h = np.asarray(h, dtype=float)
    bases = np.array([l[0] for l in _LAYERS])
    i = np.clip(np.searchsorted(bases, h, side="right") - 1, 0, len(_LAYERS) - 1)
    h0 = bases[i]
    t0 = np.array([l[1] for l in _LAYERS])[i]
    lr = np.array([l[2] for l in _LAYERS])[i]
    p0 = np.array(_P_BASE)[i]
    t = t0 + lr * (h - h0)
    iso = lr == 0.0
    safe_lr = np.where(iso, 1.0, lr)
    p = np.where(iso, p0 * np.exp(-GMR * (h - h0) / t0), p0 * (t0 / t) ** (GMR / safe_lr))
    return t, p, p / (R_AIR * t), np.sqrt(GAMMA * R_AIR * t)


class ISA(_Atmosphere):
    """U.S. Standard Atmosphere 1976 at geometric altitude above sea level, no wind."""

    def at_full(self, z_asl: float):
        t, p, rho, a = isa_geopotential(geopotential(z_asl))
        return t, p, rho, a, 0.0, 0.0

    def table(self, z_min: float, z_max: float, dz: float = 5.0) -> UniformTable:
        key = (z_min, z_max, dz)
        cache = self.__dict__.setdefault("_tables", {})
        if key not in cache:
            n = int(math.ceil((z_max - z_min) / dz)) + 2
            z = z_min + dz * np.arange(n)
            t, p, rho, a = isa_geopotential_array(R0_EARTH * z / (R0_EARTH + z))
            zero = np.zeros(n)
            cache[key] = UniformTable(z_min, dz, rho=rho, a=a, u=zero, v=zero.copy(), p=p, T=t)
        return cache[key]


class Vacuum(_Atmosphere):
    """No air: p = rho = 0 (speed of sound kept finite so Mach stays defined)."""

    def at_full(self, z_asl: float):
        return 288.15, 0.0, 0.0, math.sqrt(GAMMA * R_AIR * 288.15), 0.0, 0.0


class LayeredAtmosphere(_Atmosphere):
    """Tabulated profile against ASL altitude, linear interpolation, end values held constant."""

    def __init__(self, z_asl, T, p, rho, a, u, v):
        self.z = np.asarray(z_asl, dtype=float)
        if np.any(np.diff(self.z) <= 0):
            raise ValueError("LayeredAtmosphere altitudes must increase strictly")
        self.cols = [np.asarray(c, dtype=float) for c in (T, p, rho, a, u, v)]

    def at_full(self, z_asl: float):
        return tuple(float(np.interp(z_asl, self.z, c)) for c in self.cols)

    def table(self, z_min: float, z_max: float, dz: float = 5.0) -> UniformTable:
        key = (z_min, z_max, dz)
        cache = self.__dict__.setdefault("_tables", {})
        if key not in cache:
            n = int(math.ceil((z_max - z_min) / dz)) + 2
            z = z_min + dz * np.arange(n)
            T, p, rho, a, u, v = (np.interp(z, self.z, c) for c in self.cols)
            cache[key] = UniformTable(z_min, dz, rho=rho, a=a, u=u, v=v, p=p, T=T)
        return cache[key]

    @classmethod
    def from_wind_levels(cls, levels, elevation_m: float, base: _Atmosphere | None = None,
                         top_agl_m: float = 50000.0):
        """Wind levels [{z_m (AGL), wind_speed_m_s, wind_from_deg}] over a base atmosphere (ISA).

        Wind components are interpolated linearly in u and v between levels and held constant
        outside them; temperature, pressure, density and speed of sound come from `base`."""
        base = base or ISA()
        lv = sorted(levels, key=lambda d: d["z_m"])
        zw = np.array([elevation_m + d["z_m"] for d in lv])
        uv = np.array([wind_uv(d["wind_speed_m_s"], d["wind_from_deg"]) for d in lv])
        grid = np.unique(np.concatenate([zw, np.linspace(elevation_m - 500.0, elevation_m + top_agl_m, 2001)]))
        thermo = np.array([base.at(float(z)) for z in grid])
        u = np.interp(grid, zw, uv[:, 0])
        v = np.interp(grid, zw, uv[:, 1])
        return cls(grid, thermo[:, 0], thermo[:, 1], thermo[:, 2], thermo[:, 3], u, v)
