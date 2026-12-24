"""FLT-09 (colouring), FLT-15, FLT-18 (T15): what a flight result is checked against, evaluated when it is read.

As in T14 (ADR-014 decision 5), limits are not module inputs: they live in the project's settings (SET-09) and the verdicts are
computed when the result is read, so changing a limit changes the colours, the warnings and the ceiling verdict at once and
marks nothing Stale. Every limit comes from rocketstudio.recovery.limits; this file holds none except PLAN 8.6's Barrowman
validity angle, which is the aerodynamics' own (rocketstudio.aero.barrowman.VALID_ALPHA), not a safety guideline.

warnings(values, limits, ceiling)  FLT-15: each kind with the first time it happens, the value and the limit, for the plots:
  mach                 above the max-Mach limit (method change: transonic estimates)
  deploy_under_thrust  a device triggers while the motor still burns
  high_alpha           angle of attack above 10 deg between rail exit and apogee while the dynamic pressure is at least 5 %
                       of max-Q (Barrowman's small-angle validity, where the air loads matter: near apogee the airspeed tends to
                       zero and the angle of attack means nothing)
  tumbling             angle of attack above 90 deg in the same window
  recovery_speed       a device opens faster than the deployment-speed limit (zippering risk)
  rail_exit            rail-exit speed below its limit
  stability            stability margin below its limit between rail exit and apogee
  ceiling              apogee above the ceiling
ceiling(values, env, limits, mc)   FLT-18: the site's ceiling (environment site.ceiling_agl_m) when set, else the Safety-checks
                                   limit, against the nominal apogee and (T16) the Monte Carlo 3-sigma apogee, mean + 3 sd of the
                                   runs' apogees, when a fresh Monte Carlo result exists (n/a while there is none or it is stale);
                                   the verdict warns when either is above the ceiling
cards(values, limits, ceiling)     the safety checks of rocketstudio.recovery.safety on this flight's measures, with the ceiling
"""

from __future__ import annotations

import copy
import math
from typing import Any

import numpy as np

from ..aero.barrowman import VALID_ALPHA
from ..recovery import safety

TUMBLE = math.pi / 2.0
Q_FRACTION = 0.05            # high alpha and tumbling count where q >= 5 % of max-Q (near apogee alpha means little)
KINDS = ("mach", "deploy_under_thrust", "high_alpha", "tumbling", "recovery_speed", "rail_exit", "stability", "ceiling")
MC_NA = "n/a until Monte Carlo runs for these inputs: the 3-sigma apogee is checked when a fresh Monte Carlo result exists"
MC_STALE = "n/a until Monte Carlo runs again: its result is stale (the flight or something it reads changed)"


def _ok(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))


def ceiling(values: dict | None, env: dict | None, lim: dict, mc: dict | None = None) -> dict:
    """FLT-18: the ceiling in force, its source, the nominal apogee (and the Monte Carlo 3-sigma apogee, T16) against it, and
    the verdict. `mc`: {"status": the Monte Carlo's state, "values": its result values} or None."""
    site = ((env or {}).get("site") or {}).get("ceiling_agl_m") if env else None
    c = lim["altitude_ceiling"]
    if site is not None:
        value, src = float(site), "site"
    elif c.get("max_m") is not None:
        value, src = float(c["max_m"]), "limit"
    else:
        value, src = None, None
    ap = ((values or {}).get("summary") or {}).get("apogee_agl_m")
    if not c.get("enabled", True):
        verdict, why = "off", "the altitude-ceiling check is switched off in Settings > Safety checks"
    elif value is None:
        verdict, why = "na", "set the site's ceiling (Launch site) or a limit in Settings > Safety checks"
    elif not _ok(ap):
        verdict, why = "na", "no apogee yet: run the flight"
    elif ap > value:
        verdict, why = "warn", f"apogee {ap:.0f} m is above the {src} ceiling {value:.0f} m"
    else:
        verdict, why = "pass", f"apogee {ap:.0f} m is within the {src} ceiling {value:.0f} m ({value - ap:.0f} m margin)"
    out = {"ceiling_m": value, "source": src, "apogee_m": ap, "verdict": verdict, "why": why, "mc_3sigma": MC_NA,
           "mc_3sigma_m": None, "mc_verdict": None, "nominal_verdict": verdict, "guidance": safety.GUIDANCE}
    if mc and mc.get("status") == "stale":
        out["mc_3sigma"] = MC_STALE
    elif mc and mc.get("status") == "solved" and mc.get("values"):
        from ..mc.module import three_sigma_apogee
        a3 = three_sigma_apogee(mc["values"])
        if a3 is not None:
            t = mc["values"]["stats"]["apogee_agl_m"]
            out["mc_3sigma_m"] = a3
            basis = f"{a3:.0f} m (mean {t['mean']:.0f} m + 3 x {t['sd']:.1f} m, {t['n']} runs)"
            if verdict in ("off",) or value is None:
                out["mc_verdict"], out["mc_3sigma"] = verdict, f"{basis}: {why}"
            elif a3 > value:
                out["mc_verdict"] = "warn"
                out["mc_3sigma"] = f"{basis}: above the {src} ceiling {value:.0f} m"
                if verdict == "pass":
                    out["verdict"] = "warn"
                    out["why"] = f"nominal apogee {ap:.0f} m is within the {src} ceiling {value:.0f} m, but the Monte Carlo 3-sigma apogee {a3:.0f} m is above it"
            else:
                out["mc_verdict"] = "pass"
                out["mc_3sigma"] = f"{basis}: within the {src} ceiling {value:.0f} m ({value - a3:.0f} m margin)"
    return out


def cards(values: dict | None, lim: dict, ceil: dict | None = None) -> list[dict]:
    """FLT-09 colouring: the safety checks on the flight's measures; the ceiling row uses the ceiling in force."""
    m = dict((values or {}).get("measures") or {})
    lim2 = copy.deepcopy(lim)
    if ceil and ceil.get("ceiling_m") is not None:
        lim2["altitude_ceiling"]["max_m"] = ceil["ceiling_m"]
    return safety.evaluate(m, lim2)


def _first(t: np.ndarray, mask: np.ndarray):
    idx = np.nonzero(mask)[0]
    return (int(idx[0]), float(t[idx[0]])) if len(idx) else (None, None)


def warnings(values: dict | None, lim: dict, ceil: dict | None = None) -> list[dict]:
    """FLT-15: flight warnings with their times (each kind once, at its first time)."""
    if not values or not values.get("series"):
        return []
    ser = values["series"]
    t = np.asarray(ser["t"], float)
    V = ser["vars"]

    def arr(k):
        a = V.get(k)
        return np.asarray([np.nan if x is None else x for x in a], float) if a is not None else None

    sm = values.get("summary") or {}
    t_ap = sm.get("apogee_t_s") or (float(t[-1]) if len(t) else 0.0)
    t_rail = sm.get("rail_exit_t_s") or 0.0
    t_bo = sm.get("burnout_t_s") or 0.0
    out = []

    def add(kind, ts, msg, value=None, limit=None):
        out.append({"kind": kind, "t_s": ts, "message": msg, "value": value, "limit": limit})

    mach = arr("mach")
    if mach is not None and lim["max_mach"].get("enabled", True):
        wa = lim["max_mach"]["warn_above"]
        i, ts = _first(t, np.nan_to_num(mach, nan=0.0) > wa)
        if i is not None:
            add("mach", ts, f"above Mach {wa:g} at t = {ts:.2f} s (transonic: drag and stability are estimates)", float(mach[i]), wa)
    for d in values.get("deployments") or []:
        if d.get("trigger_t_s") is not None and d["trigger_t_s"] < t_bo - 1e-9:
            add("deploy_under_thrust", d["trigger_t_s"], f"{d.get('name')} triggers at t = {d['trigger_t_s']:.2f} s while the motor still burns "
                f"(burnout {t_bo:.2f} s)", d["trigger_t_s"], t_bo)
            break
    alpha = arr("alpha")
    q = arr("dynamic_pressure")
    if alpha is not None:
        win = (t >= t_rail) & (t <= t_ap)
        if q is not None and np.isfinite(q).any():         # where the air loads matter: q >= Q_FRACTION of max-Q (ADR-015 d. 10)
            qmax = float(np.nanmax(np.where(win, q, np.nan))) if win.any() else 0.0
            win = win & (np.nan_to_num(q, nan=0.0) >= Q_FRACTION * qmax)
        a = np.where(win, np.nan_to_num(alpha, nan=0.0), 0.0)
        i, ts = _first(t, a > VALID_ALPHA)
        if i is not None:
            add("high_alpha", ts, f"angle of attack {math.degrees(a[i]):.1f} deg above {math.degrees(VALID_ALPHA):.0f} deg at t = {ts:.2f} s "
                "(Barrowman assumes small angles)", float(a[i]), VALID_ALPHA)
        i, ts = _first(t, a > TUMBLE)
        if i is not None:
            add("tumbling", ts, f"angle of attack above 90 deg at t = {ts:.2f} s before apogee: the rocket tumbles", float(a[i]), TUMBLE)
    dl = lim["main_deploy_speed"]
    if dl.get("enabled", True) and dl.get("max_m_s") is not None:
        for d in values.get("deployments") or []:
            if _ok(d.get("speed_m_s")) and d["speed_m_s"] > dl["max_m_s"]:
                add("recovery_speed", d["inflated_t_s"], f"{d.get('name')} opens at {d['speed_m_s']:.0f} m/s, above {dl['max_m_s']:g} m/s "
                    "(zippering and opening-load risk)", d["speed_m_s"], dl["max_m_s"])
                break
    rl = lim["rail_exit"]
    if rl.get("enabled", True) and _ok(sm.get("rail_exit_speed_m_s")) and sm["rail_exit_speed_m_s"] < rl["min_m_s"]:
        add("rail_exit", t_rail, f"rail-exit speed {sm['rail_exit_speed_m_s']:.1f} m/s below {rl['min_m_s']:g} m/s", sm["rail_exit_speed_m_s"],
            rl["min_m_s"])
    st = lim["stability"]
    marg = arr("stability_margin")
    if marg is not None and st.get("enabled", True):
        win = (t >= t_rail) & (t <= t_ap)
        i, ts = _first(t, win & (np.nan_to_num(marg, nan=np.inf) < st["min_cal"]))
        if i is not None:
            add("stability", ts, f"stability margin {marg[i]:.2f} cal below {st['min_cal']:g} cal at t = {ts:.2f} s", float(marg[i]), st["min_cal"])
    if ceil and ceil.get("verdict") == "warn":
        add("ceiling", t_ap, ceil["why"], ceil.get("apogee_m"), ceil.get("ceiling_m"))
    out.sort(key=lambda w: w["t_s"])
    return out


def markers(values: dict | None, warns: list[dict]) -> list[dict]:
    """UX-F3, FLT-15: everything the plots mark: the flight events and the warnings, each with its time."""
    ev = [{"t_s": e["t_s"], "kind": e["kind"], "label": e["label"], "type": "event"} for e in (values or {}).get("events") or []]
    return sorted(ev + [{"t_s": w["t_s"], "kind": w["kind"], "label": w["message"], "type": "warning"} for w in warns], key=lambda m: m["t_s"])
