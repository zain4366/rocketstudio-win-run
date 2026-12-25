"""FLT-24 (T23a; ADR-027 decisions 7 and 8): may I launch now? One verdict from the weather at hand, the rocket and the field.

Nothing here downloads. The weather is a profile that is already in the cache (rocketstudio.weather.cache) or the project's own wind table; a wind
measured at the pad takes the place of the lowest level. With it the project is flown by the 3-DOF.

  quick_ellipse(case, env, ...)  where it may land: every Monte Carlo parameter that is on is moved by plus and minus one standard deviation, one at a
                                 time; half the difference of the two landing points is that parameter's part of the spread, and the parts add as
                                 independent errors do (first order). The points' mean against the nominal one gives the shift of the centre.
  assess(facts, limits)          the rows, each go, caution or no-go, and the verdict: the worst row decides. What is not known is a caution.

PLAN 8.8 holds the limits. The surface wind and the angle of the rail are the NAR and Tripoli high-power codes'; the others are this app's.
Always guidance: the range safety officer decides.
"""

from __future__ import annotations

import copy
import datetime as dt
import math
import re
from typing import Any, Callable

import numpy as np

GUIDANCE = "Guidance only: the range safety officer and your club's safety code decide."
CODE = "NAR and Tripoli high-power safety codes"
OURS = "this app's default"
RAIL_MAX_DEG = 20.0
DEFAULTS = {"surface_no_go_m_s": 8.9, "surface_caution_m_s": 6.7, "aloft_caution_m_s": 15.0, "valid_h": 3.0, "age_h": 12.0}
RANGES = {"surface_no_go_m_s": (0.5, 30.0), "surface_caution_m_s": (0.5, 30.0), "aloft_caution_m_s": (1.0, 100.0), "valid_h": (0.5, 72.0), "age_h": (0.5, 240.0)}
VERDICTS = ("go", "caution", "no_go")
TITLES = {"weather": "Weather data", "weather_age": "Age of the weather", "surface_wind": "Wind at the ground", "aloft_wind": "Wind aloft", "rail": "Rail angle",
          "landing": "Landing in the field", "ceiling": "Altitude ceiling", "apogee_3sigma": "Highest likely apogee", "checks": "Safety checks"}
NEAR_GROUND_M = 30.0
OBSERVED_AT_M = 3.0
AWAY_MAX_KM = 50.0                 # a forecast's grid is 13 to 28 km wide: farther away it is another place's weather


class FieldDayError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


# ----------------------------------------------------------------------------- what the user has set (settings.field_day)

def _utc(text: Any) -> dt.datetime | None:
    m = re.match(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})", str(text or ""))
    try:
        return dt.datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:{m.group(3)}") if m else None
    except ValueError:
        return None


def settings(given: dict | None) -> dict:
    """{weather_id, observed: {speed_m_s, from_deg} | None, launch_utc, limits}, checked and complete."""
    g = given or {}
    if not isinstance(g, dict) or set(g) - {"weather_id", "observed", "launch_utc", "limits"}:
        raise FieldDayError("BAD_REQUEST", "the go/no-go check takes the weather, the wind at the pad, the launch time and the limits")
    out: dict[str, Any] = {"weather_id": None, "observed": None, "launch_utc": None, "limits": dict(DEFAULTS)}
    if g.get("weather_id") is not None:
        if not isinstance(g["weather_id"], str) or len(g["weather_id"]) > 100:
            raise FieldDayError("BAD_REQUEST", "choose one of the downloaded profiles", field="weather_id")
        out["weather_id"] = g["weather_id"]
    o = g.get("observed")
    if o is not None:
        try:
            v, d = float(o["speed_m_s"]), float(o.get("from_deg") or 0.0)
        except (TypeError, ValueError, KeyError, AttributeError):
            raise FieldDayError("BAD_WIND", "the wind at the pad is a speed and the direction it comes from", field="observed") from None
        if not (math.isfinite(v) and 0.0 <= v <= 60.0 and math.isfinite(d) and -360.0 <= d <= 360.0):
            raise FieldDayError("BAD_WIND", "the wind at the pad is 0 to 60 m/s from 0 to 360 deg", field="observed")
        out["observed"] = {"speed_m_s": v, "from_deg": d % 360.0}
    if g.get("launch_utc"):
        t = _utc(g["launch_utc"])
        if t is None:
            raise FieldDayError("BAD_TIME", "the launch time is written 2026-12-24T15:00 (UTC)", field="launch_utc")
        out["launch_utc"] = t.strftime("%Y-%m-%dT%H:%M")
    for k, v in (g.get("limits") or {}).items():
        if k not in DEFAULTS:
            raise FieldDayError("BAD_LIMIT", f"there is no limit {str(k)[:40]!r}", field="limits")
        lo, hi = RANGES[k]
        if not (isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi):
            raise FieldDayError("BAD_LIMIT", f"this limit is {lo:g} to {hi:g}", field=f"limits.{k}")
        out["limits"][k] = float(v)
    if out["limits"]["surface_caution_m_s"] > out["limits"]["surface_no_go_m_s"]:
        raise FieldDayError("BAD_LIMIT", "the caution wind is above the no-go wind", fix="lower it, or raise the no-go limit", field="limits.surface_caution_m_s")
    return out


def stored(s: dict) -> dict | None:
    """Only what differs from an untouched page."""
    lim = {k: v for k, v in s["limits"].items() if v != DEFAULTS[k]}
    out = {k: s[k] for k in ("weather_id", "observed", "launch_utc") if s[k] is not None}
    return ({**out, "limits": lim} if lim else out) or None


# ----------------------------------------------------------------------------- the weather

def conditions(env_inputs: dict | None, profile: dict | None, observed: dict | None) -> dict:
    """{env, weather, warnings}: the launch environment to fly in and where its weather is from. `profile`: a cached download."""
    from ..weather.profile import label, to_inputs
    from . import environment
    raw = copy.deepcopy(env_inputs or {})
    w: dict[str, Any] = {"source": "none", "title": None, "valid_utc": None, "downloaded_utc": None}
    warnings: list[str] = []
    if profile is not None:
        x = to_inputs(profile, float((raw.get("site") or {}).get("elevation_m") or 0.0))
        raw["atmosphere"], raw["wind"], warnings = x["atmosphere"], x["wind"], x["warnings"]
        w = {"source": "download", "title": label(profile), "valid_utc": profile.get("valid_utc"), "downloaded_utc": profile.get("downloaded_utc")}
    elif (raw.get("wind") or {}).get("levels"):
        text = str((raw.get("atmosphere") or {}).get("source") or "")
        m = re.search(r"valid (\S+?)Z", text)                                    # a download applied to the project says what it is
        w = {"source": "project", "title": text or "The project's own wind table", "valid_utc": m.group(1) if m else None, "downloaded_utc": None}
    env = environment.resolve(raw)
    lv = env["wind"]["levels"]
    w["levels"] = len(lv)
    w["away_km"] = _away_km(profile, env["site"]) if profile is not None else None
    if observed is not None:
        if lv and lv[0]["height_agl_m"] <= NEAR_GROUND_M:
            lv[0] = {**lv[0], **observed}
        else:
            lv.insert(0, {"height_agl_m": OBSERVED_AT_M, **observed})
    w["observed"] = observed is not None
    return {"env": env, "weather": w, "warnings": warnings}


def _away_km(profile: dict, site: dict) -> float | None:
    """From the place the download is for to the project's launch site; None when either is not known."""
    from .geodesy import GeodesyError, inverse
    at = (profile.get("lat"), profile.get("lon"), site.get("latitude_deg"), site.get("longitude_deg"))
    if any(x is None for x in at):
        return None
    try:
        return inverse(*(float(x) for x in at))[0] / 1000.0
    except GeodesyError:                                                         # nearly opposite points of the Earth
        return 20000.0


def aloft(env: dict, top_m: float) -> tuple[float, float]:
    """(greatest wind speed between the ground and `top_m`, its height)."""
    from .environment import profile_of
    p, elev = profile_of(env), float(env["site"]["elevation_m"])
    hs = sorted({0.0, float(top_m)} | {float(x["height_agl_m"]) for x in env["wind"]["levels"] if x["height_agl_m"] < top_m} | {top_m * i / 40.0 for i in range(41)})
    v = [math.hypot(*p.wind(elev + h)) for h in hs]
    i = int(np.argmax(v))
    return float(v[i]), hs[i]


# ----------------------------------------------------------------------------- where it may land

def _spread(row: dict) -> tuple[float, float]:
    """(mean, standard deviation) of a Monte Carlo parameter, in its own space (a factor or an added amount)."""
    c = 1.0 if row["kind"] == "scale" else 0.0
    if row["dist"] == "normal":
        return c, float(row.get("sd") or 0.0)
    if row["dist"] == "uniform":
        return c, float(row.get("half_range") or 0.0) / math.sqrt(3.0)
    x = np.array(row["values"], float)
    p = np.array(row.get("weights") or [1.0] * len(x), float)
    m = float(np.sum(p * x) / p.sum())
    return m, math.sqrt(float(np.sum(p * (x - m) ** 2) / p.sum()))


def moves(rows: list[dict], n_layers: int, device_ids: list[str]) -> list[tuple[str, dict, dict]]:
    """(name, sample at + 1 sd, sample at - 1 sd) for each independent draw, as mc.sampling would write them."""
    from ..mc.params import SPECS
    out = []
    for r in rows:
        if not r.get("on") or r["id"] not in SPECS:                              # the solid motor's own rows (T21) need its solver: left out
            continue
        m, sd = _spread(r)
        if sd <= 0.0:
            continue
        pid, items = r["id"], SPECS[r["id"]].get("items")
        if items == "layers" and r.get("mode") == "per_layer":
            for i in range(max(n_layers, 1)):
                at = lambda s: [m + (s * sd if j == i else 0.0) for j in range(max(n_layers, 1))]  # noqa: E731, B023
                out.append((f"{pid}[{i}]", {pid: at(1)}, {pid: at(-1)}))
        elif items == "devices":
            for d in device_ids:
                out.append((f"{pid}[{d}]", {pid: {x: m + (sd if x == d else 0.0) for x in device_ids}}, {pid: {x: m - (sd if x == d else 0.0) for x in device_ids}}))
        else:
            out.append((pid, {pid: m + sd}, {pid: m - sd}))
    return out


def quick_ellipse(case: dict, env: dict, mc_parameters: dict | None = None, nominal: dict | None = None, progress: Callable[[float, str], None] | None = None) -> dict:
    """{mean, cov, apogee_sd_m, flights, parts: [{id, east_m, north_m, apogee_m}]} of the landing point, metres East and North of the pad."""
    from ..mc import params, perturb
    from ..mc.module import nominal_of
    from .case import fly_fast
    nom = nominal_of(case["design"], case["ml"], env, {"configuration": {"id": case["inputs"].configuration}})
    todo = moves(params.resolve(mc_parameters, nom), len(env["wind"]["levels"]), nom["device_ids"])
    r0 = nominal or fly_fast(case, env=env)
    x0, a0 = np.array(r0["impact_m"], float), float(r0["apogee_agl_m"])
    shift, cov, var_a, parts = np.zeros(2), np.zeros((2, 2)), 0.0, []
    for i, (name, up, down) in enumerate(todo):
        if progress:
            progress(i / len(todo), f"moving {name}")
        r = [fly_fast(case, perturb.variant(s), env=perturb.environment(env, s)) for s in (up, down)]
        p, q = (np.array(x["impact_m"], float) for x in r)
        d, da = 0.5 * (p - q), 0.5 * (r[0]["apogee_agl_m"] - r[1]["apogee_agl_m"])
        shift += 0.5 * (p + q) - x0
        cov += np.outer(d, d)
        var_a += da * da
        parts.append({"id": name, "east_m": float(d[0]), "north_m": float(d[1]), "apogee_m": float(da)})
    return {"mean": (x0 + shift).tolist(), "cov": cov.tolist(), "apogee_sd_m": math.sqrt(var_a), "apogee_m": a0, "flights": 2 * len(todo), "parts": parts}


def ellipses(mean: list[float], cov: list) -> list[dict]:
    """The Monte Carlo page's levels of an ellipse with this centre and covariance."""
    from ..mc import stats
    C = np.asarray(cov, float)
    C = C + np.eye(2) * max(1e-6, 1e-9 * float(np.trace(C)))                     # calm and vertical: a point, still an ellipse to draw
    lam = np.sort(np.linalg.eigvalsh(C))[::-1]
    return [{"key": k, "label": lab, "r": r, "semi_major_m": r * math.sqrt(lam[0]), "semi_minor_m": r * math.sqrt(lam[1]), "polygon": stats.ellipse_polygon(mean, C, r)}
            for k, lab, r in stats.LEVELS]


# ----------------------------------------------------------------------------- the verdict

def _row(rid: str, verdict: str, why: str, value: Any = None, unit: str = "", limit: Any = None, source: str = OURS) -> dict:
    return {"id": rid, "title": TITLES[rid], "verdict": verdict, "why": why, "value": value, "unit": unit, "limit": limit, "source": source}


def assess(f: dict, limits: dict | None = None) -> dict:
    """{verdict, rows, reasons, guidance}. `f`: {weather, launch_utc, now_utc, surface_m_s, surface_from_deg, aloft_m_s, aloft_at_m, inclination_deg, ceiling_m,
    ceiling_source, apogee_m, apogee_3sigma_m, landing_m, field, ellipse: {mean, cov, source}, require, checks: [safety rows]}."""
    from ..mc import stats
    L = {**DEFAULTS, **(limits or {})}
    rows = []
    w = f["weather"]
    if w["source"] == "none":
        rows.append(_row("weather", "caution", "only the wind you measured at the pad is known; the wind aloft is taken to be the same" if w.get("observed") else
                         "no weather: the flight below is flown in calm air. Choose a downloaded profile, or enter the wind at the pad"))
    elif (w.get("away_km") or 0.0) > AWAY_MAX_KM:
        rows.append(_row("weather", "caution", f"it is for a place {w['away_km']:,.0f} km from this launch site", w["away_km"], "km", AWAY_MAX_KM))
    else:
        rows.append(_row("weather", "go", w["title"] or "the project's own wind table", w.get("away_km"), "km", AWAY_MAX_KM if w.get("away_km") is not None else None, source=""))
    # ---- its age
    now, valid, got = _utc(f.get("now_utc")), _utc(w.get("valid_utc")), _utc(w.get("downloaded_utc"))
    launch = _utc(f.get("launch_utc")) or now
    if w["source"] != "none":
        off = abs((valid - launch).total_seconds()) / 3600.0 if valid and launch else None
        age = (now - got).total_seconds() / 3600.0 if got and now else None
        lim = {"valid_h": L["valid_h"], "age_h": L["age_h"]}
        if off is None:
            rows.append(_row("weather_age", "caution", "this wind table does not say when it is for", None, "h", lim))
        elif off > L["valid_h"]:
            rows.append(_row("weather_age", "caution", f"it is for {_hours(off)} {'before' if valid < launch else 'after'} the launch", off, "h", lim))
        elif age is not None and age > L["age_h"]:
            rows.append(_row("weather_age", "caution", f"it was downloaded {_hours(age)} ago: a newer forecast may differ", age, "h", lim))
        else:
            rows.append(_row("weather_age", "go", f"for {_hours(off)} {'before' if valid < launch else 'after'} the launch" + (f", downloaded {_hours(age)} ago" if age is not None else ""),
                             off, "h", lim))
    # ---- the wind
    v, lim = f.get("surface_m_s"), {"no_go": L["surface_no_go_m_s"], "caution": L["surface_caution_m_s"]}
    src = CODE if L["surface_no_go_m_s"] == DEFAULTS["surface_no_go_m_s"] else "your limit"
    if v is None or w["source"] == "none" and not w.get("observed"):
        rows.append(_row("surface_wind", "caution", "not known", None, "m/s", lim, src))
    else:
        rows.append(_row("surface_wind", "no_go" if v > lim["no_go"] else "caution" if v > lim["caution"] else "go",
                         "above the no-go limit" if v > lim["no_go"] else "close to the limit" if v > lim["caution"] else "measured at the pad" if w.get("observed") else "from the weather data",
                         v, "m/s", lim, src))
    v = f.get("aloft_m_s")
    if v is None or w["source"] == "none":
        rows.append(_row("aloft_wind", "caution", "not known", None, "m/s", L["aloft_caution_m_s"]))
    else:
        rows.append(_row("aloft_wind", "caution" if v > L["aloft_caution_m_s"] else "go", f"strongest at {f.get('aloft_at_m') or 0.0:.0f} m, below the apogee", v, "m/s", L["aloft_caution_m_s"]))
    # ---- the rail
    tilt = 90.0 - float(f["inclination_deg"])
    rows.append(_row("rail", "no_go" if tilt > RAIL_MAX_DEG + 1e-9 else "go", "from vertical", tilt, "deg", RAIL_MAX_DEG, CODE))
    # ---- the field
    field, land, ell = f.get("field"), f.get("landing_m"), f.get("ellipse")
    need = f.get("require") or "3sigma"
    lab, r = next((lb, q) for k, lb, q in stats.LEVELS if k == need)
    ok, bad = stats.simple_polygon(field) if field else (False, "")
    if land is None:
        rows.append(_row("landing", "caution", "the flight gave no landing point", source="your field"))
    elif not ok:
        rows.append(_row("landing", "caution", f"the field boundary cannot be used: {bad}" if field else "no field boundary: draw it on the Monte Carlo page or load a saved launch site",
                         math.hypot(*land), "m", None, "your field"))
    else:
        inside = bool(stats.inside_mask([land], field)[0])
        C = np.asarray(ell["cov"], float) + np.eye(2) * 1e-6 if ell else None
        fit = stats.field_fit(field, ell["mean"], C, r) if ell else None
        how = {"mc": "Monte Carlo", "quick": "quick estimate"}.get((ell or {}).get("source"), "")
        if not inside:
            rows.append(_row("landing", "no_go", "the predicted landing point is outside the field", math.hypot(*land), "m", need, "your field"))
        elif fit is None:
            rows.append(_row("landing", "caution", "the landing point is inside; how far it may be off is not known", math.hypot(*land), "m", need, "your field"))
        elif not fit["fits"]:
            rows.append(_row("landing", "no_go", f"the {lab} landing ellipse ({how}) crosses the boundary by {abs(fit['margin_m']):.0f} m", math.hypot(*land), "m", need, "your field"))
        else:
            rows.append(_row("landing", "go", f"the {lab} landing ellipse ({how}) stays {fit['margin_m']:.0f} m inside the boundary", math.hypot(*land), "m", need, "your field"))
    # ---- the ceiling
    c, ap, a3 = f.get("ceiling_m"), f.get("apogee_m"), f.get("apogee_3sigma_m")
    src = {"site": "the launch site", "limit": "Settings, Safety checks"}.get(f.get("ceiling_source"), "")
    if ap is None:
        rows.append(_row("ceiling", "caution", "the flight gave no apogee", None, "m", c, src))
    elif c is None:
        rows.append(_row("ceiling", "caution", "no altitude ceiling entered: set the waiver's on the Flight page", ap, "m", None, src))
    else:
        rows.append(_row("ceiling", "no_go" if ap > c else "go", "the predicted apogee is above the ceiling" if ap > c else f"{c - ap:.0f} m under the ceiling", ap, "m", c, src))
        if a3 is not None and ap <= c:
            rows.append(_row("apogee_3sigma", "caution" if a3 > c else "go", "mean plus three standard deviations " + ("is above the ceiling" if a3 > c else "is under the ceiling"),
                             a3, "m", c, src))
    # ---- the rocket itself
    warned = [x for x in f.get("checks") or [] if x["verdict"] == "warn" and x["id"] != "altitude_ceiling"]
    if f.get("checks") is None:
        rows.append(_row("checks", "caution", "the safety checks could not be made", source="Settings, Safety checks"))
    else:
        rows.append(_row("checks", "caution" if warned else "go", "; ".join(f"{x['title']}: {x['why']}" for x in warned) if warned else "none of them warns", len(warned), "", 0,
                         "Settings, Safety checks"))
    worst = max((VERDICTS.index(x["verdict"]) for x in rows), default=1)
    return {"verdict": VERDICTS[worst], "rows": rows, "reasons": [x["id"] for x in rows if worst and x["verdict"] == VERDICTS[worst]], "guidance": GUIDANCE,
            "launch_utc": launch.strftime("%Y-%m-%dT%H:%M") if launch else None, "limits": L}


def _hours(h: float) -> str:
    return f"{h * 60:.0f} min" if h < 1.0 else f"{h:.1f} h" if h < 48.0 else f"{h / 24.0:.0f} days"


# ----------------------------------------------------------------------------- the whole check

def check(case: dict, cond: dict, set_: dict, safety_limits: dict, now_utc: str, mc: dict | None = None, mc_parameters: dict | None = None, recovery: dict | None = None,
          progress: Callable[[float, str], None] | None = None) -> dict:
    """Fly the project in these conditions and judge it. `mc`: the values of a Monte Carlo result that is current and flew this same weather."""
    from ..mc.module import three_sigma_apogee
    from ..recovery import safety
    from . import project_adapter as pa
    from .atmosphere import G0
    from .case import fly_fast
    from .module import measures_of, summary_3dof
    step = progress or (lambda f, m: None)
    env = cond["env"]
    step(0.05, "flying in this weather")
    fly_error, r, sm, checks, track = None, None, {}, None, []
    try:
        r = fly_fast(case, env=env, keep=True)
        ser, sm, _, _, _, info = summary_3dof(r, case["design"], case["ml"], case["inputs"], float(env["site"]["elevation_m"]))
        meas = measures_of(sm, info, recovery)
        link, mp, _ = pa.link_and_mass(case["design"], case["ml"], case["inputs"].configuration)
        th = np.asarray(link["thrust"], float)
        meas["thrust_weight"] = float(np.sum(0.5 * (th[1:, 1] + th[:-1, 1]) * np.diff(th[:, 0]))) / float(th[-1, 0]) / (float(mp["launch"]["mass_kg"]) * G0)
        meas["margin_cal"] = (case["aero"].get("margin_cal") or {}).get("launch_alpha0")
        meas["motor_class"] = (link.get("configuration") or {}).get("class")
        checks = safety.evaluate(meas, safety_limits)
        xs, ys = ser.get("x_east"), ser.get("y_north")
        if xs is not None and len(xs):
            k = max(1, len(xs) // 200)
            track = [[float(a), float(b)] for a, b in zip([*xs[::k], xs[-1]], [*ys[::k], ys[-1]])]
    except Exception as exc:  # noqa: BLE001 - a rocket that cannot fly is a caution with its reason, not a failed page
        fly_error = str(getattr(exc, "message", "") or exc)
    ell, a3, quick = None, None, None
    if r is not None:
        land = (mc or {}).get("landing") or {}
        if mc and land.get("ellipses") and not land.get("degenerate"):
            ell, a3 = {"mean": land["mean"], "cov": land["cov"], "source": "mc", "runs": land.get("n")}, three_sigma_apogee(mc)
        else:
            quick = quick_ellipse(case, env, mc_parameters, r, lambda f, m: step(0.1 + 0.85 * f, m))
            ell, a3 = {"mean": quick["mean"], "cov": quick["cov"], "source": "quick", "runs": quick["flights"]}, quick["apogee_m"] + 3.0 * quick["apogee_sd_m"]
    site = env["site"]
    c = safety_limits["altitude_ceiling"]
    ceil, csrc = (site["ceiling_agl_m"], "site") if site.get("ceiling_agl_m") is not None else (c.get("max_m") if c.get("enabled", True) else None, "limit")
    lv = env["wind"]["levels"]
    top = float(r["apogee_agl_m"]) if r else 0.0
    va, ha = aloft(env, max(top, 10.0)) if lv else (None, None)
    facts = {"weather": cond["weather"], "launch_utc": set_["launch_utc"], "now_utc": now_utc, "surface_m_s": lv[0]["speed_m_s"] if lv else None,
             "aloft_m_s": va, "aloft_at_m": ha, "inclination_deg": env["rail"]["inclination_deg"], "ceiling_m": ceil, "ceiling_source": csrc,
             "apogee_m": top if r else None, "apogee_3sigma_m": a3, "landing_m": r["impact_m"] if r else None, "field": site.get("field_boundary_m"), "ellipse": ell,
             "require": site.get("field_ellipse"), "checks": checks}
    out = assess(facts, set_["limits"])
    out.update(facts=facts, weather=cond["weather"], warnings=[*cond["warnings"], *([f"The flight could not be flown: {fly_error}"] if fly_error else [])], now_utc=now_utc,
               engine="3dof", flight={"apogee_agl_m": top, "apogee_t_s": r["apogee_t_s"], "distance_m": r["distance_m"], "bearing_deg": r["bearing_deg"], "landing_t_s": r["landing_t_s"],
                                      "rail_exit_speed_m_s": r["rail_exit_speed_m_s"]} if r else None,
               map={"landing_m": r["impact_m"] if r else None, "track": track, "field": site.get("field_boundary_m"), "require": site.get("field_ellipse") or "3sigma",
                    "ellipses": ellipses(ell["mean"], ell["cov"]) if ell else [], "mean": ell["mean"] if ell else None, "source": ell["source"] if ell else None,
                    "runs": ell["runs"] if ell else None},
               wind=[{**x} for x in lv], site={k: site.get(k) for k in ("name", "elevation_m", "latitude_deg", "longitude_deg", "ceiling_agl_m")})
    step(1.0, "done")
    return out
