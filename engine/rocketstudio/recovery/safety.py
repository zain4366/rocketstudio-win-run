"""STR-08, STR-11 (zippering flag), STR-13, SET-09 (T14): the safety-check engine.

`evaluate(measures, limits)` compares what a flight measured with the limits in force (rocketstudio.recovery.limits.resolve:
PLAN 8.8 defaults plus the project's changes) and gives one row per check: value, unit, the limit shown, verdict (pass, warn,
na when there is nothing to compare or the limit is not set, off when switched off) and why. The verdicts are computed when
they are read, never stored with a result, so changing a limit changes the verdict at once and stales nothing.

Every limit comes from `limits`; this file holds none (verify_T14 L1). Every row is labelled GUIDANCE: these are common
guidelines, not rules; the club's or organisation's safety code decides.
"""

from __future__ import annotations

import math
from typing import Any

from . import limits as L

GUIDANCE = "guidance — follow your club's safety code"


def _ok(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))


def _row(cid: str, value: Any, unit: str, limit: dict, verdict: str, why: str, lim: dict) -> dict:
    return {"id": cid, "title": L.TITLES[cid], "value": value, "unit": unit, "limit": limit, "verdict": verdict, "why": why,
            "enabled": lim[cid]["enabled"], "guidance": GUIDANCE}


def _range(cid: str, value: Any, unit: str, lo_key: str, hi_key: str, lim: dict, what: str) -> dict:
    c = lim[cid]
    limit = {lo_key: c[lo_key], hi_key: c[hi_key]}
    if not c["enabled"]:
        return _row(cid, value, unit, limit, "off", "switched off in Settings > Safety checks", lim)
    if not _ok(value):
        return _row(cid, value, unit, limit, "na", f"no {what} in this flight", lim)
    if value < c[lo_key]:
        return _row(cid, value, unit, limit, "warn", f"{value:.3g} {unit} is below {c[lo_key]:g} {unit}", lim)
    if value > c[hi_key]:
        return _row(cid, value, unit, limit, "warn", f"{value:.3g} {unit} is above {c[hi_key]:g} {unit}", lim)
    return _row(cid, value, unit, limit, "pass", f"inside {c[lo_key]:g} to {c[hi_key]:g} {unit}", lim)


def _at_least(cid: str, value: Any, unit: str, key: str, lim: dict, what: str) -> dict:
    c = lim[cid]
    limit = {key: c[key]}
    if not c["enabled"]:
        return _row(cid, value, unit, limit, "off", "switched off in Settings > Safety checks", lim)
    if not _ok(value):
        return _row(cid, value, unit, limit, "na", f"no {what} in this flight", lim)
    if value < c[key]:
        return _row(cid, value, unit, limit, "warn", f"{value:.3g}{' ' + unit if unit else ''} is below {c[key]:g}", lim)
    return _row(cid, value, unit, limit, "pass", f"at least {c[key]:g}{' ' + unit if unit else ''}", lim)


def _at_most(cid: str, value: Any, unit: str, key: str, lim: dict, what: str, warn_why: str = "", unset: str = "") -> dict:
    c = lim[cid]
    limit = {key: c[key]}
    if not c["enabled"]:
        return _row(cid, value, unit, limit, "off", "switched off in Settings > Safety checks", lim)
    if c[key] is None:
        return _row(cid, value, unit, limit, "na", unset or "no limit set: set one in Settings > Safety checks", lim)
    if not _ok(value):
        return _row(cid, value, unit, limit, "na", f"no {what} in this flight", lim)
    if value > c[key]:
        return _row(cid, value, unit, limit, "warn", f"{value:.4g} {unit} is above {c[key]:g} {unit}" + (f": {warn_why}" if warn_why else ""), lim)
    return _row(cid, value, unit, limit, "pass", f"at most {c[key]:g} {unit}", lim)


def _mach(value: Any, lim: dict) -> dict:
    c = lim["max_mach"]
    limit = {"warn_above": c["warn_above"], "ceiling": c["ceiling"]}
    if not c["enabled"]:
        return _row("max_mach", value, "", limit, "off", "switched off in Settings > Safety checks", lim)
    if not _ok(value):
        return _row("max_mach", value, "", limit, "na", "no flight", lim)
    if c["ceiling"] is not None and value > c["ceiling"]:
        return _row("max_mach", value, "", limit, "warn", f"Mach {value:.3g} is above your ceiling {c['ceiling']:g}", lim)
    if value > c["warn_above"]:
        return _row("max_mach", value, "", limit, "warn", f"Mach {value:.3g} is above {c['warn_above']:g}: the aerodynamic methods "
                    "change regime (transonic estimates, PLAN 8.6)", lim)
    return _row("max_mach", value, "", limit, "pass", f"at most Mach {c['warn_above']:g}", lim)


def _landing(values: Any, parts: Any, lim: dict) -> dict:
    c = lim["landing_ke"]
    limit = {"max_J": c["max_J"]}
    vals = [v for v in (values or []) if _ok(v)]
    if not c["enabled"]:
        return _row("landing_ke", vals, "J", limit, "off", "switched off in Settings > Safety checks", lim)
    if not vals:
        return _row("landing_ke", vals, "J", limit, "na", "no landing in this flight", lim)
    names = list(parts or [])
    names += [f"part {chr(ord('A') + k)}" for k in range(len(names), len(vals))]
    i = max(range(len(vals)), key=lambda k: vals[k])
    worst = names[i]
    if vals[i] > c["max_J"]:
        return _row("landing_ke", vals, "J", limit, "warn", f"{worst} lands with {vals[i]:.4g} J, above {c['max_J']:g} J", lim)
    return _row("landing_ke", vals, "J", limit, "pass", f"every part at most {c['max_J']:g} J (highest: {worst}, {vals[i]:.4g} J)", lim)


def _motor(letter: Any, lim: dict) -> dict:
    c = lim["motor_class"]
    top = L.max_class(lim)
    limit = {"level": c["level"], "max_class": top}
    if not c["enabled"]:
        return _row("motor_class", letter, "", limit, "off", "switched off in Settings > Safety checks", lim)
    if top is None:
        return _row("motor_class", letter, "", limit, "na", "choose your certification level in Settings > Safety checks", lim)
    if not (isinstance(letter, str) and letter and letter[0] in L.CLASSES):
        return _row("motor_class", letter, "", limit, "na", "no motor", lim)
    if L.CLASSES.index(letter[0]) > L.CLASSES.index(top):
        return _row("motor_class", letter, "", limit, "warn", f"a {letter[0]} motor is above {top}, the highest class for "
                    f"{c['level'] or 'the limit set'}; check your organisation's current rules", lim)
    return _row("motor_class", letter, "", limit, "pass", f"{letter[0]} is within {top}", lim)


def evaluate(measures: dict | None, lim: dict) -> list[dict]:
    """STR-08 / SET-09: one row per check in limits.DEFAULTS order."""
    m = measures or {}
    rows = {
        "stability": _range("stability", m.get("margin_cal"), "cal", "min_cal", "max_cal", lim, "stability margin"),
        "rail_exit": _at_least("rail_exit", m.get("rail_exit_m_s"), "m/s", "min_m_s", lim, "rail exit"),
        "thrust_weight": _at_least("thrust_weight", m.get("thrust_weight"), "", "min", lim, "motor"),
        "max_mach": _mach(m.get("max_mach"), lim),
        "max_q": _at_most("max_q", m.get("max_q_Pa"), "Pa", "max_Pa", lim, "flight",
                          unset="no general limit (it depends on the airframe): set one in Settings > Safety checks"),
        "main_descent": _range("main_descent", m.get("main_descent_m_s"), "m/s", "min_m_s", "max_m_s", lim, "main parachute"),
        "drogue_descent": _range("drogue_descent", m.get("drogue_descent_m_s"), "m/s", "min_m_s", "max_m_s", lim, "drogue"),
        "landing_ke": _landing(m.get("landing_ke_J"), m.get("landing_parts"), lim),
        "main_deploy_speed": _at_most("main_deploy_speed", m.get("main_deploy_m_s"), "m/s", "max_m_s", lim, "main deployment",
                                      warn_why="zippering risk (the shock cord can cut the airframe)"),
        "altitude_ceiling": _at_most("altitude_ceiling", m.get("apogee_m"), "m", "max_m", lim, "apogee",
                                     unset="set your site's ceiling in Settings > Safety checks (nominal apogee now; Monte Carlo "
                                           "3-sigma from T16)"),
        "motor_class": _motor(m.get("motor_class"), lim),
    }
    return [rows[c] for c in L.DEFAULTS]


def summary(rows: list[dict]) -> dict:
    n = {k: len([r for r in rows if r["verdict"] == k]) for k in ("pass", "warn", "na", "off")}
    return {"passed": n["pass"], "warnings": n["warn"], "not_applicable": n["na"], "off": n["off"], "checked": n["pass"] + n["warn"]}
