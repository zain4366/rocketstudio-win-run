"""SET-09, STR-08 (T14): the safety-guideline limits. DEFAULTS below is the one place their values are written (PLAN 8.8;
verify_T14 L1 checks that no other code holds them). A project stores only the limits changed from these
(project settings.safety, {check id: {field: value}}); `resolve` gives every limit in force.

Each check: enabled (on/off) plus its limit fields. None means "not set": the check shows n/a until the user sets it (the
site's altitude ceiling, a max-Q limit, the flyer's level). Choices PLAN 8.8 leaves open are recorded in ADR-014 decision 5:
max-Q has no general limit (it depends on the airframe; T22 computes loads), so it is not set by default; motor class vs
flyer level uses the usual certification limits by level (no level: G; L1: I; L2: L; L3: O) until T17 brings the dated
organisation rules (data/rules/cert_rules.json), and is not checked until a level is chosen.

SOLID_DEFAULTS (SOL-15, T21a) holds the limits of the solid motor's own pages in the same store and under the same rules, apart from the
flight's checks: the core Mach number is compared on Solid Motor > Port flow (solid/bore.py), not by safety.evaluate. `resolve` gives the
flight's limits, `resolve_solid` the motor's; both check everything that is stored.
"""

from __future__ import annotations

import copy
import math
from typing import Any

CLASSES = "ABCDEFGHIJKLMNO"
LEVELS = ("none", "L1", "L2", "L3")

# check id -> {field: default}. Units in the field names (SI); "cal" calibers; Pa; J; m/s; m.
DEFAULTS: dict[str, dict[str, Any]] = {
    "stability": {"enabled": True, "min_cal": 1.0, "max_cal": 3.0},
    "rail_exit": {"enabled": True, "min_m_s": 15.0},
    "thrust_weight": {"enabled": True, "min": 5.0},
    "max_mach": {"enabled": True, "warn_above": 0.8, "ceiling": None},
    "max_q": {"enabled": True, "max_Pa": None},
    "main_descent": {"enabled": True, "min_m_s": 4.5, "max_m_s": 7.6},
    "drogue_descent": {"enabled": True, "min_m_s": 15.0, "max_m_s": 30.0},
    "landing_ke": {"enabled": True, "max_J": 102.0},
    "main_deploy_speed": {"enabled": True, "max_m_s": 40.0},
    "altitude_ceiling": {"enabled": True, "max_m": None},
    "motor_class": {"enabled": True, "level": None, "max_class": None,
                    "by_level": {"none": "G", "L1": "I", "L2": "L", "L3": "O"}},
}

# SOL-15: C. E. Rogers, High Power Rocketry, January 2005 (solid/bore.py SOURCE)
SOLID_DEFAULTS: dict[str, dict[str, Any]] = {"core_mach": {"enabled": True, "warn_above": 0.5, "strong_above": 0.7}}

# field -> (lowest, highest) accepted; None-able fields are the ones whose default is None
RANGES: dict[str, tuple[float, float]] = {
    "min_cal": (-5.0, 20.0), "max_cal": (0.0, 50.0), "min_m_s": (0.0, 500.0), "max_m_s": (0.0, 500.0), "min": (0.0, 100.0),
    "warn_above": (0.0, 10.0), "strong_above": (0.0, 1.0), "ceiling": (0.0, 30.0), "max_Pa": (0.0, 1e8), "max_J": (0.0, 1e7), "max_m": (0.0, 2e5),
}
NULLABLE = {(c, f) for c, d in DEFAULTS.items() for f, v in d.items() if v is None}

TITLES = {
    "stability": "Static stability margin", "rail_exit": "Rail-exit velocity", "thrust_weight": "Thrust-to-weight at lift-off",
    "max_mach": "Maximum Mach number", "max_q": "Maximum dynamic pressure (max-Q)", "main_descent": "Main descent rate",
    "drogue_descent": "Drogue descent rate", "landing_ke": "Landing kinetic energy per part",
    "main_deploy_speed": "Main deployment speed", "altitude_ceiling": "Altitude ceiling (site)",
    "motor_class": "Motor class for the flyer's level",
}
SOLID_TITLES = {"core_mach": "Core Mach number (solid motor)"}


class LimitError(ValueError):
    def __init__(self, message: str, field: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.field, self.fix = "BAD_LIMIT", message, field, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": "", "fix": self.fix, "field": self.field}


def _check_value(cid: str, fld: str, v: Any) -> Any:
    where = f"{cid}.{fld}"
    if fld == "enabled":
        if not isinstance(v, bool):
            raise LimitError(f"{where} must be true or false", where)
        return v
    if v is None:
        if (cid, fld) in NULLABLE:
            return None
        raise LimitError(f"{where} needs a value", where)
    if fld == "level":
        if v not in LEVELS:
            raise LimitError(f"{where} must be one of {', '.join(LEVELS)}", where)
        return v
    if fld == "max_class":
        if not (isinstance(v, str) and len(v) == 1 and v.upper() in CLASSES):
            raise LimitError(f"{where} must be a motor class letter A to O", where)
        return v.upper()
    if fld == "by_level":
        if not (isinstance(v, dict) and set(v) <= set(LEVELS)):
            raise LimitError(f"{where} maps levels ({', '.join(LEVELS)}) to class letters", where)
        return {k: _check_value(cid, "max_class", x) for k, x in v.items()}
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise LimitError(f"{where} must be a finite number", where)
    lo, hi = RANGES[fld]
    if not lo <= float(v) <= hi:
        raise LimitError(f"{where} must be {lo:g} to {hi:g}", where)
    return float(v)


def all_defaults() -> dict[str, dict[str, Any]]:
    """The defaults of the flight's checks, then the solid motor's (Settings > Safety checks lists them all)."""
    return copy.deepcopy({**DEFAULTS, **SOLID_DEFAULTS})


def all_titles() -> dict[str, str]:
    return {**TITLES, **SOLID_TITLES}


def resolve(stored: dict | None) -> dict[str, dict[str, Any]]:
    """Every limit of the flight's checks in force: the PLAN 8.8 defaults with the project's changes on top (checked)."""
    return {c: v for c, v in _resolve_all(stored).items() if c in DEFAULTS}


def resolve_solid(stored: dict | None) -> dict[str, dict[str, Any]]:
    """The solid motor's limits in force."""
    return {c: v for c, v in _resolve_all(stored).items() if c in SOLID_DEFAULTS}


def _resolve_all(stored: dict | None) -> dict[str, dict[str, Any]]:
    out = all_defaults()
    for cid, fields in (stored or {}).items():
        if cid not in out:
            raise LimitError(f"unknown safety check {cid!r}", cid, f"one of: {', '.join(out)}")
        if not isinstance(fields, dict):
            raise LimitError(f"{cid} must be an object", cid)
        for fld, v in fields.items():
            if fld not in out[cid]:
                raise LimitError(f"{cid} has no limit {fld!r}", f"{cid}.{fld}", f"one of: {', '.join(out[cid])}")
            out[cid][fld] = _check_value(cid, fld, v)
    for cid, lo, hi in (("stability", "min_cal", "max_cal"), ("main_descent", "min_m_s", "max_m_s"), ("drogue_descent", "min_m_s", "max_m_s")):
        if out[cid][lo] >= out[cid][hi]:
            raise LimitError(f"{cid}: the lower limit {out[cid][lo]:g} must be below the upper {out[cid][hi]:g}", f"{cid}.{lo}")
    m = out["core_mach"]
    if m["warn_above"] > m["strong_above"]:
        raise LimitError(f"core_mach: the caution level {m['warn_above']:g} must not be above the strong one {m['strong_above']:g}", "core_mach.warn_above")
    return out


def merge(stored: dict | None, patch: dict | None) -> dict | None:
    """SET-09: the stored limits after applying `patch` ({check: {field: value}}); values equal to their default are not
    stored, and nothing stored gives None (so the project file gains no settings.safety)."""
    if patch is not None and not isinstance(patch, dict):
        raise LimitError("the change must be an object {check: {field: value}}")
    cur = copy.deepcopy(stored or {})
    base = all_defaults()
    for cid, fields in (patch or {}).items():
        if cid not in base or not isinstance(fields, dict):
            raise LimitError(f"unknown safety check {cid!r}", cid, f"one of: {', '.join(base)}")
        for fld, v in fields.items():
            if fld not in base[cid]:
                raise LimitError(f"{cid} has no limit {fld!r}", f"{cid}.{fld}")
            cur.setdefault(cid, {})[fld] = _check_value(cid, fld, v)
    _resolve_all(cur)                                       # cross-field checks
    out: dict[str, dict] = {}
    for cid, fields in cur.items():
        keep = {f: v for f, v in fields.items() if v != base[cid][f]}
        if keep:
            out[cid] = keep
    return out or None


def stability_guide(resolved: dict) -> dict[str, float]:
    """The Rocket Designer's stability bar (UX-RD3) reads the same SET-09 limit as the safety checks."""
    s = resolved["stability"]
    return {"min_cal": s["min_cal"], "max_cal": s["max_cal"], "enabled": s["enabled"]}


def max_class(resolved: dict) -> str | None:
    m = resolved["motor_class"]
    if m["max_class"]:
        return m["max_class"]
    if m["level"]:
        return m["by_level"].get(m["level"])
    return None


def table() -> list[dict]:
    """Defaults and titles for the Settings page (Settings > Safety checks)."""
    titles = all_titles()
    return [{"id": c, "title": titles[c], "defaults": d} for c, d in all_defaults().items()]
