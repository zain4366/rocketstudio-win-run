"""FLT-02 (ISA, custom CSV atmosphere, the wind table), FLT-03 (site, rail, date), SET-04 (T15), STR-12 (T14): the launch
environment module.

modules.environment.inputs, shared by recovery (T14), flight (T15) and Monte Carlo (T16) so that every one of them flies the
same site, rail and wind (ADR-014 decision 2). Written through EnvironmentInputs (AsGiven: only the fields that were given
are stored, so an untouched project stays byte-identical, and a project written before T15 opens unchanged):

  site        {elevation_m, latitude_deg?, longitude_deg?,           launch site above sea level (m); T15 adds the launch date
               date_utc?, gravity_m_s2?, ceiling_agl_m?,             and time (UTC, "YYYY-MM-DDTHH:MM"), a constant gravity
               field_boundary_m?, field_ellipse?}                    (None: RocketPy's latitude and height model) and the site's
                                                                     altitude ceiling or waiver (FLT-18); T16 adds the launch
                                                                     field (MC-05): its boundary as corners in metres East and
                                                                     North of the pad, and which landing ellipse must fit in it
                                                                     (3 sigma by default)
  rail        {length_m, inclination_deg, heading_deg}               PLAN 9: inclination 90 = vertical, heading clockwise
                                                                     from North; the defaults equal the Rocket Designer's
                                                                     live strip (rocketstudio.design.live.LAUNCH)
  atmosphere  {model: "isa"}                                         US Standard Atmosphere 1976 (PLAN 8.1)
              {model: "custom", rows: [{altitude_asl_m, pressure_Pa,  T15: a tabulated profile (read from a CSV by parse_csv;
               temperature_K}], source?}                             the rows are stored, so the project solves the same on any
                                                                     computer): temperature linear and pressure log-linear between
                                                                     rows; above and below the table ISA's shape continues from
                                                                     the end row (continuous); density p / (R T), speed of sound
                                                                     sqrt(gamma R T) with PLAN 8.1's R and gamma
  wind        {levels: [{height_agl_m, speed_m_s, from_deg}]}        the multi-level wind table (STR-12): heights above
                                                                     ground, speed, the direction it blows FROM, degrees
                                                                     clockwise from North (PLAN 8.7, 9); u and v are
                                                                     interpolated linearly between levels and held
                                                                     constant below the lowest and above the highest. A CSV
                                                                     with wind columns fills this table (one wind source)

`Profile` is the wind table over the base atmosphere (ISA or the custom table): thermodynamics exactly from the base, wind
from the table; `Profile.layered()` gives the LayeredAtmosphere the 3-DOF flies.
"""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..design.inputs import AsGiven
from . import atmosphere as atm

MODULE_ID = "environment"
LEVELS_MAX = 200


DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
ROWS_MAX = 2000


class Site(AsGiven):
    model_config = ConfigDict(extra="forbid")
    elevation_m: float = Field(0.0, ge=-500.0, le=9000.0, description="launch site above sea level (m)")
    latitude_deg: float | None = Field(None, ge=-90.0, le=90.0)
    longitude_deg: float | None = Field(None, ge=-180.0, le=180.0)
    date_utc: str | None = Field(None, description="FLT-03 launch date and time, UTC, YYYY-MM-DDTHH:MM")
    gravity_m_s2: float | None = Field(None, ge=9.7, le=9.9, description="constant gravity; None: latitude and height model")
    ceiling_agl_m: float | None = Field(None, gt=0.0, le=2e5, description="FLT-18 the site's altitude ceiling (waiver), above ground")
    field_boundary_m: list[list[float]] | None = Field(None, max_length=200,
                                                       description="MC-05 the launch field's corners, [m East, m North] of the pad")
    field_ellipse: Literal["1sigma", "2sigma", "95", "3sigma"] | None = Field(None, description="MC-05 the ellipse that must fit")
    name: str | None = Field(None, max_length=80, description="FLT-20 (T23) the stored launch site these values came from")

    @field_validator("field_boundary_m")
    @classmethod
    def _field(cls, v):
        if v is None:
            return v
        if len(v) < 3 or any(len(p) != 2 or not all(math.isfinite(float(x)) and abs(float(x)) <= 1e6 for x in p) for p in v):
            raise ValueError("a launch field needs at least 3 corners, each [m East, m North] within 1000 km of the pad")
        return v

    @field_validator("date_utc")
    @classmethod
    def _date(cls, v):
        if v is None:
            return v
        if not DATE_RE.match(v):
            raise ValueError("date_utc must be YYYY-MM-DDTHH:MM (UTC)")
        datetime.strptime(v, "%Y-%m-%dT%H:%M")
        return v


class Rail(AsGiven):
    model_config = ConfigDict(extra="forbid")
    length_m: float = Field(1.0, ge=0.0, le=30.0, description="effective rail (rod) length the rocket travels guided (m)")
    inclination_deg: float = Field(90.0, ge=30.0, le=90.0, description="from horizontal; 90 = vertical")
    heading_deg: float = Field(0.0, ge=0.0, le=360.0, description="clockwise from North")


class AtmRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    altitude_asl_m: float = Field(ge=-1000.0, le=100000.0)
    pressure_Pa: float = Field(gt=0.0, le=2e5)
    temperature_K: float = Field(gt=100.0, le=400.0)


class Atmosphere(AsGiven):
    model_config = ConfigDict(extra="forbid")
    model: Literal["isa", "custom"] = "isa"
    rows: list[AtmRow] | None = Field(None, max_length=ROWS_MAX)
    source: str | None = Field(None, max_length=200)

    @field_validator("rows")
    @classmethod
    def _rows(cls, v):
        if v is None:
            return v
        zs = [r.altitude_asl_m for r in v]
        if len(zs) < 2:
            raise ValueError("a custom atmosphere needs at least 2 rows")
        if any(b <= a for a, b in zip(zs, zs[1:])):
            raise ValueError("custom atmosphere altitudes must increase from row to row")
        return v

    @model_validator(mode="after")
    def _custom(self):
        if self.model == "custom" and not self.rows:
            raise ValueError("a custom atmosphere needs its rows (import a CSV: altitude_asl_m, pressure_Pa, temperature_K)")
        return self


class WindLevel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    height_agl_m: float = Field(ge=0.0, le=30000.0)
    speed_m_s: float = Field(ge=0.0, le=100.0)
    from_deg: float = Field(ge=0.0, le=360.0)


class Wind(AsGiven):
    model_config = ConfigDict(extra="forbid")
    levels: list[WindLevel] = Field(default_factory=list, max_length=LEVELS_MAX)

    @field_validator("levels")
    @classmethod
    def _distinct(cls, v):
        hs = [x.height_agl_m for x in v]
        if len(set(hs)) != len(hs):
            raise ValueError("two wind levels at the same height")
        return v


class EnvironmentInputs(AsGiven):
    """FLT-02 / STR-12: modules.environment.inputs (SI)."""
    model_config = ConfigDict(extra="forbid")
    site: Site = Field(default_factory=Site)
    rail: Rail = Field(default_factory=Rail)
    atmosphere: Atmosphere = Field(default_factory=Atmosphere)
    wind: Wind = Field(default_factory=Wind)


def resolve(inputs: Any) -> dict:
    """Every field with its default, wind levels sorted by height (raises pydantic's ValidationError)."""
    m = inputs if isinstance(inputs, EnvironmentInputs) else EnvironmentInputs.model_validate(inputs or {})
    lv = sorted(({"height_agl_m": float(x.height_agl_m), "speed_m_s": float(x.speed_m_s), "from_deg": float(x.from_deg)}
                 for x in m.wind.levels), key=lambda d: d["height_agl_m"])
    atm_ = {"model": m.atmosphere.model}
    if m.atmosphere.model == "custom":
        atm_["rows"] = [{"altitude_asl_m": float(r.altitude_asl_m), "pressure_Pa": float(r.pressure_Pa), "temperature_K": float(r.temperature_K)}
                        for r in m.atmosphere.rows or []]
        atm_["source"] = m.atmosphere.source
    site = {"elevation_m": float(m.site.elevation_m), "latitude_deg": m.site.latitude_deg, "longitude_deg": m.site.longitude_deg}
    for k in ("date_utc", "gravity_m_s2", "ceiling_agl_m", "field_boundary_m", "field_ellipse", "name"):  # only when given (T14 results' shape)
        if getattr(m.site, k) is not None:
            site[k] = getattr(m.site, k)
    return {"site": site,
            "rail": {"length_m": float(m.rail.length_m), "inclination_deg": float(m.rail.inclination_deg), "heading_deg": float(m.rail.heading_deg)},
            "atmosphere": atm_, "wind": {"levels": lv}}


class CustomAtmosphere(atm._Atmosphere):
    """FLT-02 (T15): a tabulated profile (ASL rows of pressure and temperature), no wind. Between rows temperature is linear
    and pressure log-linear (exact for an isothermal layer, and what an exponential atmosphere does); outside the table
    the ISA shape continues from the end row, so the profile is continuous: T = T_end + (T_isa(z) - T_isa(z_end)),
    p = p_end p_isa(z) / p_isa(z_end). Density p / (R T) and speed of sound sqrt(gamma R T), R and gamma of PLAN 8.1."""

    def __init__(self, rows: list[dict]):
        self.z = np.array([float(r["altitude_asl_m"]) for r in rows])
        self.T = np.array([float(r["temperature_K"]) for r in rows])
        self.lnp = np.log(np.array([float(r["pressure_Pa"]) for r in rows]))
        self._isa = atm.ISA()

    def at_full(self, z_asl: float):
        z = float(z_asl)
        if z < self.z[0] or z > self.z[-1]:
            i = 0 if z < self.z[0] else -1
            ti, pi_ = self._isa.at(z)[:2]
            t0, p0 = self._isa.at(float(self.z[i]))[:2]
            T = float(self.T[i]) + (ti - t0)
            p = math.exp(float(self.lnp[i])) * pi_ / p0
        else:
            T = float(np.interp(z, self.z, self.T))
            p = math.exp(float(np.interp(z, self.z, self.lnp)))
        rho = p / (atm.R_AIR * T)
        return T, p, rho, math.sqrt(atm.GAMMA * atm.R_AIR * T), 0.0, 0.0


def base_of(env_values: dict | None):
    """The base atmosphere of resolved environment values: ISA or the custom table."""
    a = (env_values or {}).get("atmosphere") or {}
    if a.get("model") == "custom" and a.get("rows"):
        return CustomAtmosphere(a["rows"])
    return atm.ISA()


CSV_COLUMNS = {"altitude_asl_m": ("altitude_asl_m", "altitude_m", "altitude", "z_m", "height_asl_m"),
               "height_agl_m": ("height_agl_m", "height_m", "agl_m"),
               "pressure_Pa": ("pressure_pa", "pressure", "p_pa"), "pressure_hPa": ("pressure_hpa", "p_hpa"),
               "temperature_K": ("temperature_k", "temperature", "t_k"), "temperature_C": ("temperature_c", "t_c"),
               "wind_speed_m_s": ("wind_speed_m_s", "wind_m_s", "wind_speed", "speed_m_s"),
               "wind_from_deg": ("wind_from_deg", "wind_direction_deg", "direction_deg", "from_deg")}


class CsvError(ValueError):
    def __init__(self, message: str, line: int = 0, fix: str = ""):
        super().__init__(message)
        self.message, self.line, self.fix = message, line, fix

    def as_dict(self) -> dict:
        return {"code": "BAD_CSV", "message": self.message, "why": f"line {self.line}" if self.line else "",
                "fix": self.fix or "columns (units in the header): altitude_asl_m or height_agl_m, pressure_Pa or pressure_hPa, "
                "temperature_K or temperature_C; optional wind_speed_m_s, wind_from_deg", "field": "csv"}


def parse_csv(text: str, elevation_m: float = 0.0) -> dict:
    """FLT-02 (T15): a custom atmosphere from a CSV (header with units in the names, PLAN 9). Returns {rows (ASL, Pa, K, sorted
    by altitude), wind_levels (AGL, when the CSV has wind columns), warnings}. Heights above ground are converted with the
    site's elevation. Raises CsvError naming the line."""
    lines = [ln for ln in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    data = [(i + 1, ln) for i, ln in enumerate(lines) if ln.strip() and not ln.lstrip().startswith(("#", ";"))]
    if not data:
        raise CsvError("the file is empty")
    hline, header = data[0]
    sep = ";" if header.count(";") > header.count(",") else ("\t" if "\t" in header and "," not in header else ",")
    names = [h.strip().strip('"').lower().replace(" ", "_").replace("(", "_").replace(")", "").replace("/", "_").strip("_") for h in header.split(sep)]
    col: dict[str, int] = {}
    for key, alts in CSV_COLUMNS.items():
        for j, n in enumerate(names):
            if n in alts and key not in col:
                col[key] = j
    if "altitude_asl_m" not in col and "height_agl_m" not in col:
        raise CsvError(f"no altitude column in the header ({header.strip()[:80]})", hline)
    if "pressure_Pa" not in col and "pressure_hPa" not in col:
        raise CsvError("no pressure column (pressure_Pa or pressure_hPa)", hline)
    if "temperature_K" not in col and "temperature_C" not in col:
        raise CsvError("no temperature column (temperature_K or temperature_C)", hline)
    rows, wind, warns = [], [], []
    for ln_no, ln in data[1:]:
        parts = [p.strip().strip('"') for p in ln.split(sep)]
        try:
            def get(k):
                return float(parts[col[k]]) if k in col and col[k] < len(parts) and parts[col[k]] != "" else None
            z = get("altitude_asl_m")
            if z is None:
                z = float(elevation_m) + get("height_agl_m")
            p = get("pressure_Pa")
            p = p if p is not None else get("pressure_hPa") * 100.0
            T = get("temperature_K")
            T = T if T is not None else get("temperature_C") + 273.15
        except (TypeError, ValueError, IndexError):
            raise CsvError(f"line {ln_no}: not a row of numbers ({ln.strip()[:60]})", ln_no) from None
        if not all(math.isfinite(x) for x in (z, p, T)) or p <= 0 or T <= 100.0:
            raise CsvError(f"line {ln_no}: pressure must be positive and temperature above 100 K", ln_no)
        rows.append({"altitude_asl_m": z, "pressure_Pa": p, "temperature_K": T})
        ws, wd = get("wind_speed_m_s"), get("wind_from_deg")
        if ws is not None and wd is not None:
            wind.append({"height_agl_m": max(0.0, z - float(elevation_m)), "speed_m_s": ws, "from_deg": wd % 360.0})
    rows.sort(key=lambda r: r["altitude_asl_m"])
    if len(rows) < 2:
        raise CsvError("at least 2 rows of data are needed")
    if any(b["altitude_asl_m"] <= a["altitude_asl_m"] for a, b in zip(rows, rows[1:])):
        raise CsvError("two rows at the same altitude")
    if len(rows) > ROWS_MAX:
        raise CsvError(f"{len(rows)} rows (at most {ROWS_MAX})")
    if rows[0]["altitude_asl_m"] > float(elevation_m):
        warns.append("the table starts above the launch site: ISA's shape is continued down to it")
    seen, wl = set(), []
    for w in sorted(wind, key=lambda d: d["height_agl_m"]):
        if w["height_agl_m"] not in seen:
            seen.add(w["height_agl_m"])
            wl.append(w)
    if len(wl) > LEVELS_MAX:
        wl = wl[:LEVELS_MAX]
        warns.append(f"wind: only the lowest {LEVELS_MAX} levels kept")
    return {"rows": rows, "wind_levels": wl, "warnings": warns}


class Profile:
    """STR-12: the wind table over ISA. at(z_asl) -> (T, p, rho, a) exactly as ISA; wind(z_asl) -> (u, v) East and North air
    velocity, linear in u and v between levels (heights above ground), held constant outside them; at_full adds (u, v)."""

    def __init__(self, levels: list[dict], elevation_m: float, base: Any = None):
        self.base = base if base is not None else atm.ISA()
        self.elevation_m = float(elevation_m)
        lv = sorted(levels or [], key=lambda d: float(d["height_agl_m"]))
        self.levels = [dict(x) for x in lv]
        self.h = [float(x["height_agl_m"]) for x in lv]
        uv = [atm.wind_uv(float(x["speed_m_s"]), float(x["from_deg"])) for x in lv]
        self.u = [p[0] for p in uv]
        self.v = [p[1] for p in uv]

    def at(self, z_asl: float):
        return self.base.at(z_asl)

    def wind(self, z_asl: float) -> tuple[float, float]:
        h, n = z_asl - self.elevation_m, len(self.h)
        if n == 0:
            return 0.0, 0.0
        if n == 1 or h <= self.h[0]:
            return self.u[0], self.v[0]
        if h >= self.h[-1]:
            return self.u[-1], self.v[-1]
        lo, hi = 0, n - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.h[mid] <= h:
                lo = mid
            else:
                hi = mid
        w = (h - self.h[lo]) / (self.h[hi] - self.h[lo])
        return self.u[lo] + w * (self.u[hi] - self.u[lo]), self.v[lo] + w * (self.v[hi] - self.v[lo])

    def at_full(self, z_asl: float):
        return (*self.at(z_asl), *self.wind(z_asl))

    def layered(self, top_agl_m: float = 50000.0) -> atm.LayeredAtmosphere | atm.ISA:
        """The atmosphere the 3-DOF flies: ISA when there is no wind, else rocketstudio.flight.atmosphere's layered profile
        built from these levels (the same interpolation)."""
        if not self.levels or all(x["speed_m_s"] == 0.0 for x in self.levels):
            if isinstance(self.base, CustomAtmosphere):          # T15: sampled for the 3-DOF's tables
                return atm.LayeredAtmosphere.from_wind_levels([{"z_m": 0.0, "wind_speed_m_s": 0.0, "wind_from_deg": 0.0}],
                                                              self.elevation_m, self.base, top_agl_m)
            return self.base
        return atm.LayeredAtmosphere.from_wind_levels([{"z_m": x["height_agl_m"], "wind_speed_m_s": x["speed_m_s"],
                                                        "wind_from_deg": x["from_deg"]} for x in self.levels], self.elevation_m,
                                                       self.base, top_agl_m)


def profile_of(env_values: dict | None) -> Profile:
    e = env_values or resolve({})
    return Profile(e["wind"]["levels"], e["site"]["elevation_m"], base_of(e))


def sample(env_values: dict, top_agl_m: float | None = None, n: int = 41) -> dict:
    """The profile the Recovery and Flight pages plot: wind speed, direction and density against height above ground."""
    p = profile_of(env_values)
    top = top_agl_m or max(3000.0, (p.h[-1] * 1.2) if p.h else 0.0)
    hs = sorted(set([float(x) for x in np.linspace(0.0, top, n)] + p.h))
    out = {"height_agl_m": [], "speed_m_s": [], "from_deg": [], "rho_kg_m3": [], "T_K": []}
    for h in hs:
        z = p.elevation_m + h
        u, v = p.wind(z)
        s, f = atm.wind_from(u, v)
        T, _, rho, _ = p.at(z)
        for k, x in (("height_agl_m", h), ("speed_m_s", s), ("from_deg", f), ("rho_kg_m3", rho), ("T_K", T)):
            out[k].append(float(x))
    return out


def solve(inputs: Any, upstream: dict, settings: dict, ctx: Any):
    """FLT-02 / STR-12: the resolved environment and its sampled profile."""
    from ..core.modules import SolverOutput
    r = resolve(inputs)
    for k in READ_TIME_SITE:                      # read from the inputs when a flight or a Monte Carlo is read (hash_view)
        r["site"].pop(k, None)
    r["profile"] = sample(r)
    warns = []
    if r["wind"]["levels"] and r["wind"]["levels"][0]["height_agl_m"] > 0.0:
        warns.append("the lowest wind level is above the ground: its wind is used down to the ground")
    rows = r["atmosphere"].get("rows")
    if rows and rows[0]["altitude_asl_m"] > r["site"]["elevation_m"]:
        warns.append("the custom atmosphere starts above the launch site: ISA's shape is continued down to it")
    return SolverOutput(values=r, warnings=warns)


SITE_DEFAULT_KEYS = {"elevation_m": ("site", "elevation_m"), "latitude_deg": ("site", "latitude_deg"),
                     "longitude_deg": ("site", "longitude_deg"), "rail_length_m": ("rail", "length_m"),
                     "inclination_deg": ("rail", "inclination_deg"), "heading_deg": ("rail", "heading_deg")}


def from_site_default(default: dict | None) -> dict:
    """SET-04 (T15): environment inputs for a new project from the user's launch-site default (Settings > Launch site defaults):
    {elevation_m, latitude_deg, longitude_deg, rail_length_m, inclination_deg, heading_deg, atmosphere: "isa"}. Only the
    fields the default sets are written; the result validates as EnvironmentInputs."""
    out: dict = {}
    for k, (sec, fld) in SITE_DEFAULT_KEYS.items():
        v = (default or {}).get(k)
        if v is not None:
            out.setdefault(sec, {})[fld] = float(v)
    EnvironmentInputs.model_validate(out)
    return out


READ_TIME_SITE = ("ceiling_agl_m", "field_boundary_m", "field_ellipse", "name")          # name: T23 (FLT-20)


def hash_view(inputs: dict) -> dict:
    """The environment's inputs as the stale hash sees them: without the site's altitude ceiling (FLT-18) and launch field
    (MC-05, T16), which no solver reads (their verdicts are evaluated when a flight or a Monte Carlo is read), so changing
    them marks nothing Stale. Inputs without them are returned unchanged, so every stored hash stays valid."""
    site = inputs.get("site") if isinstance(inputs, dict) else None
    if not isinstance(site, dict) or not any(k in site for k in READ_TIME_SITE):
        return inputs
    out = dict(inputs)
    out["site"] = {k: v for k, v in site.items() if k not in READ_TIME_SITE}
    if not out["site"]:
        del out["site"]                     # a site holding only read-time fields hashes as no site at all
    return out


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, EnvironmentInputs, None, task="T14", hash_view=hash_view)

