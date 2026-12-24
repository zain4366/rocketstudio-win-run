"""Certification mode (CERT-01, UX-CE1, UX-CE2; PLAN C9 and the risk "wrong safety guidance taken as authoritative"; T17).

The rules live in data/rules/cert_rules.json: organisations, their levels with the motor impulse classes a certification flight
at that level uses, and what the level usually needs, every entry dated and sourced. Nothing about an organisation is written in
this code. Every answer carries the guidance label of the rules file ("Guidance only; check your organisation's current
rules."), and a level's class limits can be edited by the user (stored in the project's fly-day settings, only when they differ
from the file), so the app never presents its copy of the rules as authoritative.

The motor class comes from total impulse through rocketstudio.units.format.motor_class (PLAN 8.2: inclusive upper limits, so
640 N s is still I and the next float above it is J).
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from ..units.format import motor_class

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FRACTIONAL = {"1/8A": -3, "1/4A": -2, "1/2A": -1}


class CertError(ValueError):
    def __init__(self, code: str, message: str, field: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.field, self.fix = code, message, field, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": "", "fix": self.fix, "field": self.field}


def rules_path() -> Path:
    from ..core.appinfo import data_dir
    p = data_dir() / "rules" / "cert_rules.json"
    if p.is_file():
        return p
    return Path(__file__).resolve().parents[3] / "data" / "rules" / "cert_rules.json"


def load_rules(path: str | Path | None = None) -> dict:
    """The rules file, checked: a date and a source on the file, on every level and on every requirement."""
    p = Path(path) if path else rules_path()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CertError("RULES_UNREADABLE", f"the certification rules file cannot be read: {exc}", fix=str(p)) from None
    probs = []
    if not (isinstance(d.get("date"), str) and DATE_RE.match(d["date"])):
        probs.append("file date")
    if not str(d.get("source") or "").strip():
        probs.append("file source")
    for o in d.get("organisations") or []:
        for lv in o.get("levels") or []:
            for r in [lv] + list(lv.get("requirements") or []):
                if not (isinstance(r.get("date"), str) and DATE_RE.match(r["date"])) or not str(r.get("source") or "").strip():
                    probs.append(f"{o.get('id')} {lv.get('level')} {r.get('id', 'level')}")
            for k in ("min_class", "max_class"):
                if lv.get(k) is not None and class_rank(lv[k]) is None:
                    probs.append(f"{o.get('id')} {lv.get('level')} {k} {lv.get(k)!r}")
    if probs:
        raise CertError("RULES_INCOMPLETE", "the certification rules file lacks a date or source: " + ", ".join(probs[:4]),
                        fix="every level and requirement needs 'date' (YYYY-MM-DD) and 'source'")
    return d


def class_rank(cls: str) -> int | None:
    if cls in _FRACTIONAL:
        return _FRACTIONAL[cls]
    if isinstance(cls, str) and len(cls) == 1 and "A" <= cls.upper() <= "Z":
        return ord(cls.upper()) - ord("A")
    return None


def organisations(rules: dict | None = None) -> list[dict]:
    return list((rules or load_rules()).get("organisations") or [])


def level_rule(org: str, level: str, rules: dict | None = None, overrides: dict | None = None) -> dict:
    """One level of one organisation, with the user's class limits on top (overrides {"ORG:LEVEL": {min_class, max_class}})."""
    rules = rules or load_rules()
    o = next((x for x in rules.get("organisations") or [] if x.get("id") == org), None)
    if o is None:
        raise CertError("UNKNOWN_ORG", f"no organisation {org!r} in the rules file", "org",
                        "one of: " + ", ".join(x.get("id") for x in rules.get("organisations") or []))
    lv = next((x for x in o.get("levels") or [] if x.get("level") == level), None)
    if lv is None:
        raise CertError("UNKNOWN_LEVEL", f"{org} has no level {level!r}", "level",
                        "one of: " + ", ".join(x.get("level") for x in o.get("levels") or []))
    out = copy.deepcopy(lv)
    out["org"], out["org_name"] = org, o.get("name") or org
    ov = (overrides or {}).get(f"{org}:{level}") or {}
    out["edited"] = {k: ov[k] for k in ("min_class", "max_class") if ov.get(k) and ov[k] != lv.get(k)}
    out.update(out["edited"])
    return out


def check_motor(total_impulse_Ns: float, org: str, level: str, overrides: dict | None = None, rules: dict | None = None) -> dict:
    """CERT-01: the motor's class against the level's classes. verdict: pass (inside), below (too small for this level's
    certification flight) or above (needs a higher level)."""
    rules = rules or load_rules()
    lv = level_rule(org, level, rules, overrides)
    cls = motor_class(total_impulse_Ns)
    r, lo, hi = class_rank(cls), class_rank(lv["min_class"]), class_rank(lv["max_class"])
    verdict = "below" if r < lo else "above" if r > hi else "pass"
    words = {"pass": f"class {cls} is a {level} certification motor ({lv['min_class']} to {lv['max_class']})",
             "below": f"class {cls} is below {level} (needs {lv['min_class']} to {lv['max_class']})",
             "above": f"class {cls} is above {level} (needs {lv['min_class']} to {lv['max_class']}; a higher level)"}[verdict]
    return {"org": org, "level": level, "total_impulse_Ns": float(total_impulse_Ns), "motor_class": cls, "verdict": verdict,
            "min_class": lv["min_class"], "max_class": lv["max_class"], "edited": lv["edited"], "rule": lv.get("rule"),
            "date": lv.get("date"), "source": lv.get("source"), "why": words, "guidance": rules.get("guidance")}


def merge_overrides(stored: dict | None, org: str, level: str, min_class: str | None, max_class: str | None,
                    rules: dict | None = None) -> dict | None:
    """Editable limits: store a level's classes only where they differ from the rules file; None when nothing differs."""
    rules = rules or load_rules()
    base = level_rule(org, level, rules)
    cur = copy.deepcopy(stored or {})
    entry = {}
    for k, v in (("min_class", min_class), ("max_class", max_class)):
        if v is None:
            continue
        v = str(v).upper()
        if class_rank(v) is None:
            raise CertError("BAD_CLASS", f"{k} must be a motor class letter", k)
        if v != base[k]:
            entry[k] = v
    lo = class_rank(entry.get("min_class", base["min_class"]))
    hi = class_rank(entry.get("max_class", base["max_class"]))
    if lo > hi:
        raise CertError("BAD_RANGE", "the lowest class must not be above the highest", "min_class")
    key = f"{org}:{level}"
    if entry:
        cur[key] = entry
    else:
        cur.pop(key, None)
    return cur or None
