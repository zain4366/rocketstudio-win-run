"""Made-up weather for the T23a tests and measurements, in the form rocketstudio.weather keeps a download: calm or windy air of a chosen age, never
fetched from anywhere."""

from __future__ import annotations

import datetime as dt
import math


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def profile(surface_m_s: float, per_km_m_s: float = 1.0, from_deg: float = 270.0, valid: dt.datetime | None = None, downloaded: dt.datetime | None = None,
            lat: float = 39.5, lon: float = -8.3, ground_m: float = 0.0) -> dict:
    """A GFS-like profile: the standard atmosphere, the wind growing by `per_km_m_s` with height, all from one direction. The place is the L1 example's."""
    now = utc_now()
    a = math.radians(from_deg)

    def uv(v: float) -> dict:
        return {"u_m_s": -v * math.sin(a), "v_m_s": -v * math.cos(a)}

    def air(z: float) -> dict:
        return {"z_gpm": z, "hpa": 1013.25 * (1.0 - 2.25577e-5 * z) ** 5.25588, "t_k": 288.15 - 0.0065 * z}
    return {"source": "gfs", "title": "Test forecast", "lat": lat, "lon": lon, "elevation_m": ground_m, "run_utc": None, "forecast_h": None, "licence": "none",
            "grid": {"lat": lat, "lon": lon, "distance_m": 0.0}, "valid_utc": (valid or now).strftime("%Y-%m-%dT%H:%M"),
            "downloaded_utc": (downloaded or now).strftime("%Y-%m-%dT%H:%M:%SZ"), "surface": {**air(ground_m), **uv(surface_m_s)},
            "levels": [{**air(ground_m + h), **uv(surface_m_s + per_km_m_s * h / 1000.0)} for h in (250.0, 750.0, 1500.0, 3000.0, 5000.0, 8000.0, 10000.0)]}
