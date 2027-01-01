"""What each weather and terrain button asks for, and what it makes of the answer (FLT-02, RQ24; ADR-023 decisions 1 to 4).

  prepare(button, params, now)      checks everything that needs no network; raises WeatherError (a site outside the HRRR grid ends here,
                                    before a grant or a request)
  fetch(plan, client, ctx)          the download: a Profile dict, or a terrain dict (with the tile's own bytes)

The value is the one at the nearest grid point and nearest hour, with no interpolation in space or time; both are written into the result.
Heights are geopotential metres above sea level as the files give them; profile.py converts them.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from ..flight import geodesy
from . import WeatherError, cdf, geotiff, grib2, grids

SCHEMA = "rocketstudio.weather_profile/1"
G0 = 9.80665
TOP_M = (1000.0, 30000.0, 10000.0)                                          # least, most, default top of a profile, above sea level

# HRRR's grid over the contiguous United States, as its files state it (read 2026-12-22 from hrrr.t12z.wrfprsf00.grib2)
HRRR_GRID = {"kind": "lambert", "nx": 1799, "ny": 1059, "points": 1799 * 1059, "radius_m": 6371229.0, "lat1": 21.138123, "lon1": 237.280472,
             "lad": 38.5, "lov": 262.5, "latin1": 38.5, "latin2": 38.5, "dx": 3000.0, "dy": 3000.0, "scan": 64, "wind_on_grid": True}

SOURCES: dict[str, dict[str, Any]] = {
    "hrrr": {"title": "HRRR forecast (NOAA)", "button": "weather.hrrr", "licence": "NOAA data, open to the public; no endorsement by NOAA is implied.",
             "base": "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/", "size": "about 50 MB",
             "about": "Contiguous United States, 3 km grid, hourly since 2014, forecasts 18 to 48 hours ahead."},
    "gfs": {"title": "GFS forecast (NOAA)", "button": "weather.gfs", "licence": "NOAA data, open to the public; no endorsement by NOAA is implied.",
            "base": "https://noaa-gfs-bdp-pds.s3.amazonaws.com/", "size": "about 60 MB", "about": "The whole Earth, 0.25 degree grid, forecasts up to 5 days ahead."},
    "era5": {"title": "ERA5 reanalysis (Copernicus)", "button": "weather.era5", "licence": "Contains Copernicus Climate Change Service information.",
             "base": "https://storage.googleapis.com/gcp-public-data-arco-era5/raw/date-variable-pressure_level/", "size": "about 2 MB",
             "about": "The whole Earth, 0.25 degree grid, past weather hour by hour."},
    "sounding": {"title": "Balloon sounding (Iowa Environmental Mesonet)", "button": "weather.sounding",
                 "licence": "Sounding data from the Iowa Environmental Mesonet, Iowa State University (public domain).",
                 "base": "https://mesonet.agron.iastate.edu/", "second": "https://iem.weather.im/", "size": "under 1 MB", "about": "Measured, usually at 00 and 12 UTC; the nearest station can be far away."},
    "terrain": {"title": "Copernicus DEM GLO-30", "button": "terrain.dem",
                "licence": "Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the "
                           "European Union and ESA; all rights reserved. The organisations in charge of the Copernicus programme carry no liability for its use.",
                "base": "https://copernicus-dem-30m.s3.amazonaws.com/", "size": "about 3 MB", "about": "Surface height every 30 m, trees and buildings included."},
}
BY_BUTTON = {v["button"]: k for k, v in SOURCES.items()}
ERA5_LEVELS = (1000, 975, 950, 925, 900, 875, 850, 825, 800, 775, 750, 700, 650, 600, 550, 500, 450, 400, 350, 300, 250, 225, 200, 175, 150, 125, 100, 70, 50, 30, 20, 10)


def _utc(s: Any) -> datetime:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        raise WeatherError("BAD_TIME", "the launch date and time is not valid", fix="use UTC, YYYY-MM-DDTHH:MM", field="valid_utc", status=400) from None
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M")


def _num(p: dict, k: str, lo: float, hi: float, label: str, default: float | None = None) -> float:
    v = p.get(k, default)
    if v is None:
        v = default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise WeatherError("BAD_VALUE" if v is not None else "NO_SITE", f"{label} is missing or outside {lo:g} to {hi:g}",
                           fix="enter the launch site's latitude and longitude first" if k in ("latitude_deg", "longitude_deg") else "", field=k, status=400)
    return float(v)


def isa_pressure_hpa(z_m: float) -> float:
    from ..flight.atmosphere import geopotential, isa_geopotential
    return isa_geopotential(geopotential(z_m))[1] / 100.0


def prepare(button: str, params: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    src = BY_BUTTON.get(button)
    if src is None:
        raise WeatherError("UNKNOWN_BUTTON", f"no weather button {str(button)[:40]!r}", field="button", status=400)
    now = now or datetime.now(timezone.utc)
    plan: dict[str, Any] = {"source": src, "button": button, "lat": _num(params, "latitude_deg", -90.0, 90.0, "The site's latitude"),
                            "lon": _num(params, "longitude_deg", -180.0, 180.0, "The site's longitude"), "now": now}
    if src == "terrain":
        return plan
    if src == "era5" and not params.get("valid_utc"):          # it is published days later, so "now" is never in it
        raise WeatherError("NO_DATE", "ERA5 holds past weather, so it needs the date of the launch", fix="enter a launch date in the past, or use a forecast",
                           field="valid_utc")
    valid = _utc(params["valid_utc"]) if params.get("valid_utc") else now
    plan["asked_utc"] = _iso(valid)
    plan["top_m"] = _num(params, "top_m", TOP_M[0], TOP_M[1], "The top of the profile (m)", TOP_M[2])
    plan["elevation_m"] = None if params.get("elevation_m") is None else _num(params, "elevation_m", -500.0, 9000.0, "The site's elevation (m)")
    hour = (valid + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
    if src == "hrrr":
        if grids.nearest(HRRR_GRID, plan["lat"], plan["lon"]) is None:
            raise WeatherError("OUTSIDE_HRRR_DOMAIN", "this launch site is outside the area HRRR covers",
                               why="HRRR covers the contiguous United States and a strip around it; nothing was requested",
                               fix="use the GFS forecast, which covers the whole Earth", field="latitude_deg", status=422)
        plan["runs"] = _runs(hour, now, 1, 2.0, lambda h: 48 if h % 6 == 0 else 18, 48, "HRRR", datetime(2014, 7, 30, tzinfo=timezone.utc))
    elif src == "gfs":
        plan["runs"] = _runs(hour, now, 6, 5.0, lambda h: 120, 120, "GFS", datetime(2021, 1, 1, tzinfo=timezone.utc))
    elif src == "era5":
        if valid > now:
            raise WeatherError("IN_THE_FUTURE", "ERA5 holds past weather only", fix="use a forecast for a launch still to come", field="valid_utc")
        if hour.year < 1940:
            raise WeatherError("TOO_EARLY", "ERA5 starts in 1940", field="valid_utc")
        plan["hour"] = hour
    else:
        if valid > now:
            raise WeatherError("IN_THE_FUTURE", "a balloon sounding is a measurement of the past", fix="use a forecast for a launch still to come", field="valid_utc")
        st = params.get("station")
        if st is not None and not re.fullmatch(r"[A-Za-z0-9]{3,5}", str(st)):
            raise WeatherError("BAD_STATION", "a sounding station is 3 to 5 letters or digits", field="station", status=400)
        plan["station"] = str(st).upper() if st else None
        near = (valid + timedelta(hours=6)).replace(minute=0, second=0, microsecond=0)
        first = near.replace(hour=near.hour // 12 * 12)
        first = first if first <= now else first - timedelta(hours=12)
        plan["times"] = [first - timedelta(hours=12 * k) for k in range(3)]
    return plan


def _runs(hour: datetime, now: datetime, every: int, delay_h: float, reach: Callable[[int], int], most: int, name: str, start: datetime) -> list[tuple[datetime, int]]:
    """The model runs to try, best first: (run time, forecast hour). A past hour uses the newest run at or before it, a future one the newest
    run that reaches it."""
    if hour < start:
        raise WeatherError("TOO_EARLY", f"the {name} archive starts in {start.year}", fix="use ERA5 for older dates", field="valid_utc")
    newest = now - timedelta(hours=delay_h)
    run = min(hour, newest)
    run = run.replace(hour=run.hour // every * every, minute=0, second=0, microsecond=0)
    out = []
    for _ in range(60):
        f = int((hour - run).total_seconds() // 3600)
        if f > most:
            break
        if 0 <= f <= reach(run.hour):
            out.append((run, f))
        if len(out) == 3:
            break
        run -= timedelta(hours=every)
    if not out:
        raise WeatherError("TOO_FAR_AHEAD", f"{name} does not forecast that far ahead", why=f"its runs reach at most {most} hours",
                           fix="come back closer to the launch, or use GFS (5 days)" if name == "HRRR" else "come back closer to the launch", field="valid_utc")
    return out


# --------------------------------------------------------------------------------------------- the forecasts (GRIB2 with an index)

def parse_idx(text: str) -> list[dict[str, Any]]:
    rows = []
    for ln in text.splitlines():
        p = ln.split(":")
        if len(p) >= 6 and p[1].isdigit():
            rows.append({"start": int(p[1]), "name": p[3], "level": p[4]})
    starts = sorted({r["start"] for r in rows})
    nxt = dict(zip(starts, starts[1:]))
    for r in rows:
        r["end"] = nxt[r["start"]] - 1 if r["start"] in nxt else None
    return rows


def choose_levels(available: list[int], surface_hpa: float | None, top_m: float) -> list[int]:
    """The pressure levels worth fetching: every one in the first 200 hPa above the ground, then 50 hPa apart to 500 hPa, then 100 hPa apart,
    up to the first one above top_m."""
    lv = sorted((p for p in available if surface_hpa is None or p < surface_hpa), reverse=True)
    if not lv:
        return []
    ground, top, out = surface_hpa or lv[0], isa_pressure_hpa(top_m), []
    for p in lv:
        gap = 0 if p >= ground - 200.0 else 50 if p >= 500 else 100
        if not out or out[-1] - p >= gap:
            out.append(p)
        if out[-1] <= top:
            break
    return out


def _ranges(rows: list[dict[str, Any]]) -> list[tuple[int, int, list[dict[str, Any]]]]:
    """Neighbouring records in one request."""
    out: list[tuple[int, int, list]] = []
    for r in sorted(rows, key=lambda r: r["start"]):
        if out and out[-1][1] + 1 == r["start"]:
            out[-1] = (out[-1][0], r["end"], out[-1][2] + [r])
        elif not out or out[-1][0] != r["start"]:
            out.append((r["start"], r["end"], [r]))
    return out


def _forecast(plan: dict, client: Any, ctx: Any, progress: Callable) -> dict[str, Any]:
    from ..net import NetError
    src = plan["source"]
    base, text, run, f, url = SOURCES[src]["base"], None, None, 0, ""
    for run, f in plan["runs"]:
        url = base + (f"hrrr.{run:%Y%m%d}/conus/hrrr.t{run:%H}z.wrfprsf{f:02d}.grib2" if src == "hrrr" else
                      f"gfs.{run:%Y%m%d}/{run:%H}/atmos/gfs.t{run:%H}z.pgrb2.0p25.f{f:03d}")
        progress(0.02, f"asking for the {src.upper()} run of {_iso(run)} UTC")
        try:
            text = client.get(url + ".idx", ctx=ctx).decode("ascii", "replace")
            break
        except NetError as exc:
            if exc.code != "NOT_FOUND":
                raise
    if text is None:
        raise WeatherError("NOT_PUBLISHED", f"no {src.upper()} run is available for that time", why="the newest runs are not published yet, or the archive has a gap",
                           fix="try an hour or two later, or another time", field="valid_utc", status=404)
    rows = {(r["name"], r["level"]): r for r in parse_idx(text) if r["end"] is not None}
    point: dict[str, Any] = {}
    n = [0, 1]

    def take(wanted: list[tuple[str, str]], part: tuple[float, float]) -> dict[tuple[str, str], float]:
        found = [rows[k] for k in wanted if k in rows]
        got: dict[tuple[str, str], float] = {}
        jobs = _ranges(found)
        for k, (a, b, recs) in enumerate(jobs):
            progress(part[0] + (part[1] - part[0]) * k / max(1, len(jobs)), f"downloading {recs[0]['level']}")
            fl = grib2.fields(client.get(url, a, b, ctx=ctx))
            n[0] += 1
            for r in recs:
                x = next((x for x in fl if x.name == r["name"] and _level_text(x) == r["level"]), None)
                if x is None:
                    raise WeatherError("BAD_FILE", f"the file's index does not fit its records ({r['name']} {r['level']})", fix="try again later", status=502)
                valid = _utc(x.ref_utc) + timedelta(hours=x.forecast_h)
                if valid != run + timedelta(hours=f):
                    raise WeatherError("BAD_FILE", f"a record is for {_iso(valid)}, not {_iso(run + timedelta(hours=f))} UTC", status=502)
                if not point:
                    if src == "hrrr" and any(abs(x.grid[q] - HRRR_GRID[q]) > 1e-6 for q in ("nx", "ny", "lat1", "lon1", "lov", "latin1", "latin2", "dx", "dy")):
                        raise WeatherError("BAD_FILE", "HRRR's grid has changed since this version was written", fix="use the GFS forecast", status=502)
                    at = grids.nearest(x.grid, plan["lat"], plan["lon"])
                    if at is None:
                        raise WeatherError("OUTSIDE_GRID", "the site is outside the forecast's grid", status=422)
                    point.update(at, grid=x.grid)
                elif x.grid["points"] != point["grid"]["points"]:
                    raise WeatherError("BAD_FILE", "the records are on different grids", status=502)
                got[r["name"], r["level"]] = float(x.value(point["index"]))
        return got

    ground = take([("PRES", "surface"), ("HGT", "surface"), ("TMP", "2 m above ground"), ("UGRD", "10 m above ground"), ("VGRD", "10 m above ground")], (0.05, 0.15))
    ps = ground.get(("PRES", "surface"))
    have = [int(m.group(1)) for (nm, lv) in rows if nm == "HGT" and (m := re.fullmatch(r"(\d+) mb", lv)) and all((q, lv) in rows for q in ("TMP", "UGRD", "VGRD"))]
    levels = choose_levels(have, None if ps is None else ps / 100.0, plan["top_m"])
    if len(levels) < 3:
        raise WeatherError("BAD_FILE", "the forecast file holds too few pressure levels", status=502)
    v = take([(q, f"{p} mb") for p in levels for q in ("HGT", "TMP", "UGRD", "VGRD")], (0.15, 0.97))
    out = []
    for p in levels:
        u, w = grids.earth_wind(point["grid"], v["UGRD", f"{p} mb"], v["VGRD", f"{p} mb"], point["lon"])
        out.append({"hpa": float(p), "z_gpm": v["HGT", f"{p} mb"], "t_k": v["TMP", f"{p} mb"], "u_m_s": u, "v_m_s": w})
    surface = None
    if len(ground) == 5:
        u, w = grids.earth_wind(point["grid"], ground["UGRD", "10 m above ground"], ground["VGRD", "10 m above ground"], point["lon"])
        surface = {"hpa": ps / 100.0, "z_gpm": ground["HGT", "surface"], "t_k": ground["TMP", "2 m above ground"], "u_m_s": u, "v_m_s": w}
    return _profile(plan, run + timedelta(hours=f), out, surface, point, {"run_utc": _iso(run), "forecast_h": f, "file": url})


def _level_text(x: grib2.Field) -> str:
    if x.surface == "isobaric":
        return f"{x.level / 100.0:g} mb"
    return "surface" if x.surface == "surface" else f"{x.level:g} m above ground"


def _profile(plan: dict, valid: datetime, levels: list[dict], surface: dict | None, point: dict, extra: dict) -> dict[str, Any]:
    s = SOURCES[plan["source"]]
    for r in levels + ([surface] if surface else []):
        for k, lo, hi in (("hpa", 0.5, 1100.0), ("z_gpm", -1000.0, 60000.0), ("t_k", 130.0, 340.0), ("u_m_s", -200.0, 200.0), ("v_m_s", -200.0, 200.0)):
            if r.get(k) is not None and not lo <= r[k] <= hi:                # NaN fails too
                raise WeatherError("BAD_FILE", f"a value in the file is not possible ({k} = {r[k]:g})", status=502)
    return {"schema": SCHEMA, "source": plan["source"], "title": s["title"], "licence": s["licence"], "valid_utc": _iso(valid), "asked_utc": plan["asked_utc"],
            "lat": plan["lat"], "lon": plan["lon"], "levels": levels, "surface": surface,
            "grid": {"lat": point["lat"], "lon": point["lon"], "name": point.get("name"),
                     "distance_m": geodesy.inverse(plan["lat"], plan["lon"], point["lat"], point["lon"])[0], **({"index": point["index"]} if "index" in point else {})}, **extra}


# --------------------------------------------------------------------------------------------- ERA5 (one netCDF file per variable, level and day)

ERA5_HEAD = 20480


def _era5(plan: dict, client: Any, ctx: Any, progress: Callable) -> dict[str, Any]:
    from ..net import NetError
    hour, point = plan["hour"], {}
    ground = plan["elevation_m"]
    start = None if ground is None else isa_pressure_hpa(max(ground, -400.0)) + 25.0          # one level below the ground, so the profile reaches it
    levels = choose_levels(list(ERA5_LEVELS), start, plan["top_m"])

    def one(var: str, hpa: int) -> float:
        url = f"{SOURCES['era5']['base']}{hour:%Y/%m/%d}/{var}/{hpa}.nc"
        head = client.get(url, 0, ERA5_HEAD - 1, ctx=ctx)
        h = cdf.header(head)
        name = next((k for k in h.variables if len(h.variables[k]["dims"]) == 3), None)
        if name is None or [h.dims[d][0] for d in h.variables[name]["dims"]] != ["time", "latitude", "longitude"]:
            raise WeatherError("BAD_FILE", "the ERA5 file is not laid out as expected", status=502)
        lat, lon, tm = h.array("latitude", head), h.array("longitude", head), h.array("time", head)
        want = (hour - datetime(1900, 1, 1, tzinfo=timezone.utc)).total_seconds() / 3600.0
        if want not in tm or h.variables["time"]["attrs"].get("units", "").split(" since ")[0] != "hours":
            raise WeatherError("BAD_FILE", "the ERA5 file does not hold that hour", status=502)
        j = min(range(len(lat)), key=lambda k: abs(lat[k] - plan["lat"]))
        i = min(range(len(lon)), key=lambda k: abs((lon[k] - plan["lon"] + 180.0) % 360.0 - 180.0))
        point.update(lat=lat[j], lon=(lon[i] + 180.0) % 360.0 - 180.0, index=j * len(lon) + i)
        a, size = h.position(name, tm.index(want), j, i)
        x = h.value(name, client.get(url, a, a + size - 1, ctx=ctx))
        if x is None:
            raise WeatherError("BAD_FILE", f"ERA5 has no value there ({var}, {hpa} hPa)", status=502)
        return x

    out = []
    for k, p in enumerate(levels):
        progress(0.02 + 0.95 * k / len(levels), f"downloading {p} hPa")
        try:
            out.append({"hpa": float(p), "z_gpm": one("geopotential", p) / G0, "t_k": one("temperature", p), "u_m_s": one("u_component_of_wind", p),
                        "v_m_s": one("v_component_of_wind", p)})
        except NetError as exc:
            if exc.code == "NOT_FOUND" and not out:
                raise WeatherError("NOT_PUBLISHED", "ERA5 has no data for that day yet", why="the reanalysis follows some time after the day itself",
                                   fix="choose an earlier date, or use the HRRR or GFS archive", field="valid_utc", status=404) from None
            raise
    return _profile(plan, hour, out, None, point, {"run_utc": None, "forecast_h": None, "file": f"{SOURCES['era5']['base']}{hour:%Y/%m/%d}/"})


# --------------------------------------------------------------------------------------------- balloon soundings

def _sounding(plan: dict, client: Any, ctx: Any, progress: Callable) -> dict[str, Any]:
    from ..net import NetError
    base, want = SOURCES["sounding"]["base"], plan["station"]
    progress(0.05, "asking for the list of sounding stations")
    try:
        doc = client.get_json(base + "geojson/network/RAOB.geojson", ctx=ctx)
    except NetError as exc:                       # the service has two addresses; the first may be down or send callers to the second (a redirect itself is never followed)
        if exc.code not in ("REDIRECT_REFUSED", "DOWNLOAD_FAILED"):
            raise
        base = SOURCES["sounding"]["second"]
        progress(0.08, "asking the service's second address")
        doc = client.get_json(base + "geojson/network/RAOB.geojson", ctx=ctx)
    st = []
    for f in (doc or {}).get("features") or []:
        pr, c = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or []
        sid = str(pr.get("sid") or "")
        if len(c) >= 2 and re.fullmatch(r"[A-Z0-9]{3,5}", sid) and (pr.get("online") is True or sid == want):
            st.append((geodesy.inverse(plan["lat"], plan["lon"], float(c[1]), float(c[0]))[0] if abs(c[1]) <= 90 else math.inf, sid, str(pr.get("sname") or sid)[:60],
                       float(c[1]), float(c[0])))
    st = sorted(x for x in st if want in (None, x[1], x[1][1:]))
    if not st:
        raise WeatherError("NO_STATION", f"no sounding station {want!r}" if want else "the service listed no sounding stations", field="station", status=404)
    for s in st[:1 if want else 2]:
        for k, t in enumerate(plan["times"]):
            progress(0.2 + 0.2 * k, f"asking {s[2]} for {_iso(t)} UTC")
            ans = client.get_json(f"{base}json/raob.py?ts={t:%Y%m%d%H%M}&station={s[1]}", ctx=ctx)
            rows = ((ans or {}).get("profiles") or [{}])[0].get("profile") or []
            out, zs = [], -math.inf
            for r in rows:
                p, z, tc, d, kt = (r.get(q) if isinstance(r.get(q), (int, float)) else None for q in ("pres", "hght", "tmpc", "drct", "sknt"))
                if p is None or z is None or tc is None or z <= zs or p <= 0:
                    continue
                zs, u, v = z, None, None
                if d is not None and kt is not None:
                    from ..flight.atmosphere import wind_uv
                    u, v = wind_uv(kt * 1852.0 / 3600.0, d)
                out.append({"hpa": float(p), "z_gpm": float(z), "t_k": tc + 273.15, "u_m_s": u, "v_m_s": v})
                if z > plan["top_m"]:
                    break
            if len(out) >= 5:
                return _profile(plan, t, out, None, {"lat": s[3], "lon": s[4], "name": f"{s[2]} ({s[1]})"},
                                {"run_utc": None, "forecast_h": None, "station": s[1], "file": f"{base}json/raob.py"})
    raise WeatherError("NOT_PUBLISHED", f"{st[0][2]} has no sounding for that time", why="the three launches before that time were asked for", fix="choose another time or station",
                       field="valid_utc", status=404)


# --------------------------------------------------------------------------------------------- terrain

def tile_name(lat: float, lon: float) -> str:
    a, o = math.floor(lat), math.floor((lon + 180.0) % 360.0 - 180.0)
    return f"Copernicus_DSM_COG_10_{'N' if a >= 0 else 'S'}{abs(a):02d}_00_{'E' if o >= 0 else 'W'}{abs(o):03d}_00_DEM"


def _terrain(plan: dict, client: Any, ctx: Any, progress: Callable) -> dict[str, Any]:
    from ..net import NetError
    nm = tile_name(plan["lat"], plan["lon"])
    url = f"{SOURCES['terrain']['base']}{nm}/{nm}.tif"
    progress(0.05, "asking for the terrain tile")
    try:
        head = client.get(url, 0, 65535, ctx=ctx)
    except NetError as exc:
        if exc.code != "NOT_FOUND":
            raise
        raise WeatherError("NO_TILE", "there is no terrain tile for this place", why="open sea has none, and a few countries are left out",
                           fix="type the site's elevation yourself", field="latitude_deg", status=404) from None
    h = geotiff.header(head)
    k, r, c, plat, plon = h.locate(plan["lat"], plan["lon"])
    progress(0.3, "downloading the terrain around the site")
    a, n = h.tiles[k]
    raw = client.get(url, a, a + n - 1, ctx=ctx)
    z = float(geotiff.decode(h, raw)[r, c])
    if not -500.0 <= z <= 9000.0:
        raise WeatherError("BAD_FILE", f"the terrain height {z:g} m is not possible", status=502)
    s = SOURCES["terrain"]
    return {"schema": "rocketstudio.terrain/1", "source": "terrain", "title": s["title"], "licence": s["licence"], "lat": plan["lat"], "lon": plan["lon"],
            "elevation_m": z, "pixel": {"lat": plat, "lon": plon, "distance_m": geodesy.inverse(plan["lat"], plan["lon"], plat, plon)[0]},
            "tile": {"name": nm, "number": k, "row": r, "column": c, "first_byte": a, "bytes": n}, "file": url, "_head": head, "_raw": raw}


def fetch(plan: dict[str, Any], client: Any, ctx: Any = None) -> dict[str, Any]:
    from ..net import utc_now
    prog = (lambda f, m: ctx.progress(f, m)) if ctx is not None else (lambda f, m: None)
    out = {"hrrr": _forecast, "gfs": _forecast, "era5": _era5, "sounding": _sounding, "terrain": _terrain}[plan["source"]](plan, client, ctx, prog)
    out["downloaded_utc"] = utc_now()
    out["requests"], out["bytes_received"] = len(client.requests), client.bytes_received
    out["hosts"] = sorted({r["host"] for r in client.requests})
    return out
