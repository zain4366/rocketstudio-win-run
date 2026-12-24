"""FLT-08: positions on the WGS84 ellipsoid (ADR-023 decision 9).

inverse(lat1, lon1, lat2, lon2) -> (distance m, azimuth deg from true north); direct(lat, lon, azimuth, distance) -> (lat, lon).
Vincenty's iterative formulas (Survey Review XXIII 176, 1975), better than 1 mm where they converge; nearly antipodal points do not
converge and raise GeodesyError. A flight's flat east/north offsets are read as a distance and azimuth from the pad.
"""

from __future__ import annotations

import math

A = 6378137.0                         # WGS84 semi-major axis (defining constant)
F = 1.0 / 298.257223563               # WGS84 flattening (defining constant)
B = A * (1.0 - F)


class GeodesyError(ValueError):
    pass


def _check(lat: float, lon: float) -> None:
    if not (math.isfinite(lat) and math.isfinite(lon) and -90.0 <= lat <= 90.0 and -540.0 <= lon <= 540.0):
        raise GeodesyError(f"latitude {lat}, longitude {lon} is not a place on the Earth")


def _wrap(lon: float) -> float:
    return (lon + 180.0) % 360.0 - 180.0


def _series(u2: float) -> tuple[float, float]:
    a = 1.0 + u2 / 16384.0 * (4096.0 + u2 * (-768.0 + u2 * (320.0 - 175.0 * u2)))
    b = u2 / 1024.0 * (256.0 + u2 * (-128.0 + u2 * (74.0 - 47.0 * u2)))
    return a, b


def _dsigma(b: float, ss: float, cs: float, c2m: float) -> float:
    return b * ss * (c2m + b / 4.0 * (cs * (-1.0 + 2.0 * c2m ** 2) - b / 6.0 * c2m * (-3.0 + 4.0 * ss ** 2) * (-3.0 + 4.0 * c2m ** 2)))


def inverse(lat1: float, lon1: float, lat2: float, lon2: float) -> tuple[float, float]:
    _check(lat1, lon1)
    _check(lat2, lon2)
    if lat1 == lat2 and _wrap(lon1) == _wrap(lon2):
        return 0.0, 0.0
    u1, u2 = (math.atan((1.0 - F) * math.tan(math.radians(x))) for x in (lat1, lat2))
    su1, cu1, su2, cu2 = math.sin(u1), math.cos(u1), math.sin(u2), math.cos(u2)
    dl = math.radians(_wrap(lon2 - lon1))
    lam = dl
    for _ in range(200):
        sl, cl = math.sin(lam), math.cos(lam)
        ss = math.hypot(cu2 * sl, cu1 * su2 - su1 * cu2 * cl)
        if ss == 0.0:
            return 0.0, 0.0
        cs = su1 * su2 + cu1 * cu2 * cl
        sigma = math.atan2(ss, cs)
        sa = cu1 * cu2 * sl / ss
        c2a = 1.0 - sa * sa
        c2m = cs - 2.0 * su1 * su2 / c2a if c2a > 1e-15 else 0.0
        c = F / 16.0 * c2a * (4.0 + F * (4.0 - 3.0 * c2a))
        new = dl + (1.0 - c) * F * sa * (sigma + c * ss * (c2m + c * cs * (-1.0 + 2.0 * c2m ** 2)))
        if abs(new - lam) < 1e-13:
            lam = new
            break
        lam = new
    else:
        raise GeodesyError("the two points are nearly opposite each other on the Earth")
    a, b = _series(c2a * (A * A - B * B) / (B * B))
    s = B * a * (sigma - _dsigma(b, ss, cs, c2m))
    az = math.degrees(math.atan2(cu2 * math.sin(lam), cu1 * su2 - su1 * cu2 * math.cos(lam)))
    return s, az % 360.0


def direct(lat: float, lon: float, azimuth_deg: float, distance_m: float) -> tuple[float, float]:
    _check(lat, lon)
    if not (math.isfinite(azimuth_deg) and math.isfinite(distance_m)):
        raise GeodesyError("azimuth and distance must be numbers")
    if distance_m == 0.0:
        return lat, _wrap(lon)
    az = math.radians(azimuth_deg)
    tu1 = (1.0 - F) * math.tan(math.radians(lat))
    cu1 = 1.0 / math.sqrt(1.0 + tu1 * tu1)
    su1 = tu1 * cu1
    s1 = math.atan2(tu1, math.cos(az))
    sa = cu1 * math.sin(az)
    c2a = 1.0 - sa * sa
    a, b = _series(c2a * (A * A - B * B) / (B * B))
    sigma = distance_m / (B * a)
    for _ in range(200):
        c2m = math.cos(2.0 * s1 + sigma)
        new = distance_m / (B * a) + _dsigma(b, math.sin(sigma), math.cos(sigma), c2m)
        done = abs(new - sigma) < 1e-14
        sigma = new
        if done:
            break
    ss, cs, c2m = math.sin(sigma), math.cos(sigma), math.cos(2.0 * s1 + sigma)
    x = su1 * ss - cu1 * cs * math.cos(az)
    lat2 = math.atan2(su1 * cs + cu1 * ss * math.cos(az), (1.0 - F) * math.hypot(sa, x))
    lam = math.atan2(ss * math.sin(az), cu1 * cs - su1 * ss * math.cos(az))
    c = F / 16.0 * c2a * (4.0 + F * (4.0 - 3.0 * c2a))
    dl = lam - (1.0 - c) * F * sa * (sigma + c * ss * (c2m + c * cs * (-1.0 + 2.0 * c2m ** 2)))
    return math.degrees(lat2), _wrap(lon + math.degrees(dl))


def offset(lat: float, lon: float, east_m: float, north_m: float) -> tuple[float, float]:
    """Latitude and longitude of a point east_m and north_m from (lat, lon)."""
    return direct(lat, lon, math.degrees(math.atan2(east_m, north_m)), math.hypot(east_m, north_m))


def east_north(lat0: float, lon0: float, lat: float, lon: float) -> tuple[float, float]:
    """The flat east and north offsets (m) of (lat, lon) from (lat0, lon0); the reverse of offset()."""
    s, az = inverse(lat0, lon0, lat, lon)
    return s * math.sin(math.radians(az)), s * math.cos(math.radians(az))
