"""FLT-20: magnetic declination from the World Magnetic Model 2025 (NCEI, public domain; data/flight/WMM2025.COF).

field(lat, lon, height_m, year) -> {declination_deg, inclination_deg, x_nt, y_nt, z_nt, h_nt, f_nt}. Height is above the WGS84 ellipsoid.
The spherical-harmonic sum of the WMM2025 technical report (Schmidt semi-normalised associated Legendre functions, geocentric then
rotated to geodetic axes). Valid from 2025.0 to 2030.0; other dates are refused, because the model's yearly change is only good for
those five years.
"""

from __future__ import annotations

import math
from datetime import date, datetime
from functools import lru_cache

from ..core.appinfo import _bundle
from . import geodesy

RE = 6371200.0                        # the model's reference radius (m), WMM technical report
NMAX = 12
VALID = (2025.0, 2030.0)


class WmmError(ValueError):
    pass


@lru_cache(maxsize=1)
def _coefficients() -> tuple[float, dict]:
    lines = (_bundle() / "data" / "flight" / "WMM2025.COF").read_text(encoding="ascii").splitlines()
    epoch, out = float(lines[0].split()[0]), {}
    for ln in lines[1:]:
        p = ln.split()
        if len(p) != 6:
            break
        out[int(p[0]), int(p[1])] = tuple(float(x) for x in p[2:])
    if len(out) != NMAX * (NMAX + 3) // 2:
        raise WmmError("the magnetic model's coefficient file is damaged")
    return epoch, out


def decimal_year(d: date | datetime | str) -> float:
    if isinstance(d, str):
        d = datetime.fromisoformat(d.replace("Z", "+00:00"))
    first = date(d.year, 1, 1)
    days = (date(d.year + 1, 1, 1) - first).days
    return d.year + (date(d.year, d.month, d.day) - first).days / days


def field(lat_deg: float, lon_deg: float, height_m: float, year: float) -> dict:
    if not (math.isfinite(lat_deg) and math.isfinite(lon_deg) and abs(lat_deg) <= 90.0 and abs(lon_deg) <= 360.0 and math.isfinite(height_m)):
        raise WmmError("latitude, longitude and height must be numbers on the Earth")
    if not VALID[0] <= year <= VALID[1]:
        raise WmmError(f"the magnetic model covers {VALID[0]:.0f} to {VALID[1]:.0f}, not {year:.1f}")
    epoch, co = _coefficients()
    dt = year - epoch
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    e2 = geodesy.F * (2.0 - geodesy.F)
    rc = geodesy.A / math.sqrt(1.0 - e2 * math.sin(lat) ** 2)
    p = (rc + height_m) * math.cos(lat)
    z = (rc * (1.0 - e2) + height_m) * math.sin(lat)
    r = math.hypot(p, z)
    sp = z / r                                                     # sine of the geocentric latitude
    cp = max(math.sqrt(max(0.0, 1.0 - sp * sp)), 1e-12)            # kept off the pole itself, where east is not defined
    # Schmidt semi-normalised P(n, m) of sin(latitude) and its derivative with respect to latitude
    pl, dp = {(0, 0): 1.0}, {(0, 0): 0.0}
    for n in range(1, NMAX + 1):
        for m in range(0, n + 1):
            if n == m:
                k = 1.0 if n == 1 else math.sqrt((2.0 * n - 1.0) / (2.0 * n))
                pl[n, m] = k * cp * pl[n - 1, m - 1]
                dp[n, m] = k * (cp * dp[n - 1, m - 1] - sp * pl[n - 1, m - 1])
            else:
                k1 = (2.0 * n - 1.0) / math.sqrt(n * n - m * m)
                k2 = math.sqrt(((n - 1.0) ** 2 - m * m) / (n * n - m * m)) if n - 2 >= m else 0.0
                a, da = pl[n - 1, m], dp[n - 1, m]
                pl[n, m] = k1 * sp * a - k2 * pl.get((n - 2, m), 0.0)
                dp[n, m] = k1 * (sp * da + cp * a) - k2 * dp.get((n - 2, m), 0.0)
    xs = ys = zs = 0.0
    for n in range(1, NMAX + 1):
        f = (RE / r) ** (n + 2)
        for m in range(0, n + 1):
            g, h, gd, hd = co[n, m]
            g, h = g + dt * gd, h + dt * hd
            c, s = math.cos(m * lon), math.sin(m * lon)
            xs -= f * (g * c + h * s) * dp[n, m]
            ys += f * m * (g * s - h * c) * pl[n, m] / cp
            zs -= f * (n + 1.0) * (g * c + h * s) * pl[n, m]
    psi = math.asin(max(-1.0, min(1.0, sp))) - lat                 # geocentric minus geodetic latitude
    x = xs * math.cos(psi) - zs * math.sin(psi)
    zz = xs * math.sin(psi) + zs * math.cos(psi)
    hh = math.hypot(x, ys)
    return {"declination_deg": math.degrees(math.atan2(ys, x)), "inclination_deg": math.degrees(math.atan2(zz, hh)),
            "x_nt": x, "y_nt": ys, "z_nt": zz, "h_nt": hh, "f_nt": math.hypot(hh, zz)}


def declination(lat_deg: float, lon_deg: float, height_m: float = 0.0, when: date | datetime | str | float | None = None) -> dict:
    """Declination with its model, date and warnings, for the launch-site card. A compass reading = true heading - declination (east +)."""
    year = when if isinstance(when, (int, float)) else decimal_year(when or date.today())
    f = field(lat_deg, lon_deg, height_m, float(year))
    warn = []
    if f["h_nt"] < 6000.0:                                         # the WMM's own caution and blackout zones
        warn.append("A compass is unreliable here: the horizontal field is weak (near a magnetic pole).")
    return {"declination_deg": f["declination_deg"], "inclination_deg": f["inclination_deg"], "horizontal_nt": f["h_nt"], "year": year,
            "model": "WMM2025 (NOAA NCEI)", "warnings": warn}
