"""The nearest grid point to a place, on the two grids the forecasts use, and the wind there in East and North components."""

from __future__ import annotations

import math
from typing import Any


def _wrap(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


def _cone(g: dict[str, Any]) -> tuple[float, float]:
    p1, p2 = math.radians(g["latin1"]), math.radians(g["latin2"])
    t = lambda p: math.tan(math.pi / 4.0 + p / 2.0)
    n = math.sin(p1) if abs(p1 - p2) < 1e-9 else math.log(math.cos(p1) / math.cos(p2)) / math.log(t(p2) / t(p1))
    return n, g["radius_m"] * math.cos(p1) * t(p1) ** n / n


def _xy(g: dict[str, Any], lat: float, lon: float) -> tuple[float, float]:
    n, f = _cone(g)
    rho = f / math.tan(math.pi / 4.0 + math.radians(lat) / 2.0) ** n
    th = n * math.radians(_wrap(lon - g["lov"]))
    return rho * math.sin(th), -rho * math.cos(th)


def nearest(g: dict[str, Any], lat: float, lon: float) -> dict[str, Any] | None:
    """{index, i, j, lat, lon} of the grid point nearest to (lat, lon); None when the place lies outside the grid."""
    up = bool(g["scan"] & 0x40)                                            # rows run northwards
    if g["kind"] == "latlon":
        i = round(((lon - g["lon1"]) % 360.0) / g["dx"])
        if i >= g["nx"]:
            if abs(g["nx"] * g["dx"] - 360.0) > 1e-6:
                return None
            i -= g["nx"]
        j = round((lat - g["lat1"]) / g["dy"]) * (1 if up else -1)
        if not 0 <= j < g["ny"]:
            return None
        glat, glon = g["lat1"] + j * g["dy"] * (1 if up else -1), _wrap(g["lon1"] + i * g["dx"])
    else:
        if lat <= -89.0:
            return None
        x0, y0 = _xy(g, g["lat1"], g["lon1"])
        x, y = _xy(g, lat, lon)
        i, j = round((x - x0) / g["dx"]), round((y - y0) / g["dy"])
        if not (0 <= i < g["nx"] and 0 <= j < g["ny"]) or not up:
            return None
        n, f = _cone(g)
        gx, gy = x0 + i * g["dx"], y0 + j * g["dy"]
        glat = math.degrees(2.0 * math.atan((f / math.hypot(gx, gy)) ** (1.0 / n)) - math.pi / 2.0)
        glon = _wrap(g["lov"] + math.degrees(math.atan2(gx, -gy)) / n)
    return {"index": j * g["nx"] + i, "i": i, "j": j, "lat": glat, "lon": glon}


def earth_wind(g: dict[str, Any], u: float, v: float, lon: float) -> tuple[float, float]:
    """East and North wind from the file's u and v at a grid point (a Lambert file gives them along its own rows and columns)."""
    if not g["wind_on_grid"] or g["kind"] == "latlon":
        return u, v
    a = _cone(g)[0] * math.radians(_wrap(lon - g["lov"]))
    return math.cos(a) * u + math.sin(a) * v, -math.sin(a) * u + math.cos(a) * v
