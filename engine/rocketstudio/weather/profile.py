"""A downloaded profile as ordinary project inputs (ADR-023 decision 3): environment.atmosphere's custom rows (pressure and temperature against
height above sea level) and environment.wind's levels (above the ground at the site). A flight then needs nothing but the project."""

from __future__ import annotations

import math
from typing import Any

from ..flight.atmosphere import R0_EARTH, wind_from
from . import WeatherError

WIND_MAX_M_S = 100.0                                                       # what environment.WindLevel accepts
LEVELS_MAX = 200
MODEL_WIND_HEIGHT_M = 10.0


def geometric(z_gpm: float) -> float:
    """Height in metres from geopotential metres (US Standard Atmosphere 1976, the same conversion the ISA tables use)."""
    return R0_EARTH * z_gpm / (R0_EARTH - z_gpm)


def to_inputs(p: dict[str, Any], elevation_m: float) -> dict[str, Any]:
    warnings: list[str] = []
    rows, wind = [], []
    s = p.get("surface")
    ground = None
    if s:
        ground = geometric(s["z_gpm"])
        rows.append({"altitude_asl_m": ground, "pressure_Pa": s["hpa"] * 100.0, "temperature_K": s["t_k"]})
        wind.append((MODEL_WIND_HEIGHT_M, s["u_m_s"], s["v_m_s"]))
        if abs(ground - elevation_m) > 100.0:
            warnings.append(f"The forecast's ground is at {ground:.0f} m there and the site at {elevation_m:.0f} m: the wind close to the ground is less certain.")
    for r in p["levels"]:
        z = geometric(r["z_gpm"])
        if rows and (z <= rows[-1]["altitude_asl_m"] + 1.0 or r["hpa"] * 100.0 >= rows[-1]["pressure_Pa"]):
            continue
        rows.append({"altitude_asl_m": z, "pressure_Pa": r["hpa"] * 100.0, "temperature_K": r["t_k"]})
        if r.get("u_m_s") is not None and r.get("v_m_s") is not None and z - elevation_m > (wind[-1][0] if wind else -1e-9):
            wind.append((z - elevation_m, r["u_m_s"], r["v_m_s"]))
    if len(rows) < 2:
        raise WeatherError("TOO_FEW_LEVELS", "the profile has too few levels above the site", status=422)
    if rows[0]["altitude_asl_m"] > elevation_m + 1.0:
        warnings.append(f"The profile starts {rows[0]['altitude_asl_m'] - elevation_m:.0f} m above the site; the standard atmosphere's shape is continued down to it.")
    if len(wind) > LEVELS_MAX:
        k = math.ceil(len(wind) / (LEVELS_MAX - 1))
        wind = wind[::k] + ([wind[-1]] if (len(wind) - 1) % k else [])
        warnings.append(f"Every {k}th wind level was kept (at most {LEVELS_MAX}).")
    levels, fast = [], False
    for h, u, v in wind:
        sp, d = wind_from(u, v)
        fast |= sp > WIND_MAX_M_S
        levels.append({"height_agl_m": max(0.0, h), "speed_m_s": min(sp, WIND_MAX_M_S), "from_deg": d})
    if fast:
        warnings.append(f"Winds above {WIND_MAX_M_S:.0f} m/s were limited to that.")
    if not levels:
        warnings.append("The profile holds no wind above the site.")
    return {"atmosphere": {"model": "custom", "rows": rows, "source": label(p)}, "wind": {"levels": levels}, "warnings": warnings}


def label(p: dict[str, Any]) -> str:
    """At most 200 characters: source, valid time, run, and where the values belong to."""
    g = p["grid"]
    run = f", run {p['run_utc']}Z +{p['forecast_h']} h" if p.get("run_utc") else ""
    at = g.get("name") or f"grid point {g['lat']:.3f}, {g['lon']:.3f}"
    return f"{p['title']}, valid {p['valid_utc']}Z{run}, {at}, {g['distance_m'] / 1000.0:.1f} km from the site"[:200]
