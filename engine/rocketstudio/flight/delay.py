"""MOT-06 (T23a; ADR-027 decision 4): the ejection delay to fly with.

PLAN 8.8: the time from burnout to apogee less the deployment lag, rounded down to the nearest delay the motor is sold with; a warning when no
sold delay is within 1 s. Rounded down, because a chute that opens a little early still moves upwards slowly, while one that opens late falls.
When a longer sold delay is nearer, the text names it and leaves the choice to the flier.

  sold(...)       the delays a motor can be bought or set to: the numbers of its file ("6-8-10", "4,7,P", "14A"), and for a motor whose delay is
                  drilled shorter the longest one less the steps of its maker's drilling tool (CUTS)
  recommend(...)  the choice, what it means at the chute, and the warning
  of_flight(...)  the same from a solved flight's own events; `spread` gives its +- from the Monte Carlo's runs

The lag is the delay set on the parachute that the ejection charge deploys (a chute release, a pilot chute); most rockets have none.
"""

from __future__ import annotations

import math
import re
from typing import Any

import numpy as np

WARN_S = 1.0                     # PLAN 8.8
# Seconds a maker's tool takes off the delay grain (ADR-027 "Sources"); the shortest delay each allows
CUTS = {"cesaroni": ((3.0, 5.0, 7.0, 9.0), 0.0), "aerotech": ((2.0, 4.0, 6.0, 8.0), 4.0)}
_ADJ = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[aA]\s*$")
_EPS = 1e-9


def maker(manufacturer: str | None) -> str:
    """Whose drilling tool fits: Cesaroni's (also for unknown makers it stays unknown: no steps are made up)."""
    m = str(manufacturer or "").lower()
    if "cesaroni" in m or m in ("cti", "ctr"):
        return "cesaroni"
    if "aerotech" in m or "rcs" in m or m in ("at", "rouse-tech", "rouse tech"):
        return "aerotech"
    return ""


def sold(text: str | None, manufacturer: str | None = None, adjustable: bool | None = None) -> dict[str, Any]:
    """{seconds, plugged, adjustable, longest_s, cuts_s, note}: every delay the motor can be flown with."""
    from ..motors.curve import parse_delays
    toks, adj = [], bool(adjustable)
    for tok in str(text or "").replace(",", "-").replace("/", "-").split("-"):
        m = _ADJ.match(tok)
        if m:                                                                   # "14A": sold with 14 s, drilled shorter
            adj = True
            tok = m.group(1)
        toks.append(tok)
    info = parse_delays("-".join(toks))
    secs = set(info["seconds"])
    out = {"seconds": sorted(secs), "plugged": bool(info["plugged"]), "adjustable": adj, "longest_s": max(secs) if secs else None, "cuts_s": [], "note": ""}
    if adj and secs:
        cuts, least = CUTS.get(maker(manufacturer), ((), 0.0))
        out["cuts_s"] = list(cuts)
        secs |= {max(secs) - c for c in cuts if max(secs) - c >= max(least, 1e-6) - _EPS}
        out["seconds"] = sorted(secs)
        out["note"] = (f"adjustable: {max(secs):g} s less " + ", ".join(f"{c:g}" for c in cuts) + " s with the maker's tool"
                       + (f", never under {least:g} s" if least else "") if cuts else
                       "adjustable: the drilling steps of this maker are not known, only the listed delays are offered")
    return out


def recommend(ideal_s: float, sold_: dict[str, Any]) -> dict[str, Any]:
    """{ideal_s, delay_s, late_by_s, nearest_s, warning, text}: the longest sold delay that is not longer than the ideal one; when all are longer,
    the shortest. `delay_s` None: the motor has no ejection charge that could be chosen."""
    ideal = float(ideal_s)
    secs = [float(x) for x in sold_.get("seconds") or []]
    out: dict[str, Any] = {"ideal_s": ideal, "delay_s": None, "late_by_s": None, "nearest_s": None, "warning": None, "text": "", "sold_s": secs,
                           "plugged": bool(sold_.get("plugged")), "adjustable": bool(sold_.get("adjustable"))}
    if not math.isfinite(ideal):
        out["warning"] = "the flight has no apogee to time the charge to"
        out["text"] = out["warning"]
        return out
    if not secs:
        out["warning"] = ("this motor has no ejection charge (plugged): deploy with an altimeter" if out["plugged"]
                          else "the motor's file lists no delay: check the maker's data sheet")
        out["text"] = f"{max(ideal, 0.0):.1f} s would be ideal; {out['warning']}"
        return out
    below = [x for x in secs if x <= ideal + _EPS]
    d = max(below) if below else min(secs)
    near = min(secs, key=lambda x: (abs(x - ideal), x))
    out.update(delay_s=d, late_by_s=d - ideal, nearest_s=near)
    diff = d - ideal
    when = "at apogee" if abs(diff) < 0.05 else f"{abs(diff):.1f} s {'after' if diff > 0 else 'before'} apogee"
    out["text"] = f"{d:g} s: opens {when} (ideal {max(ideal, 0.0):.1f} s)"
    if near > d + _EPS and near > ideal:
        out["text"] += f"; {near:g} s is nearer but opens {near - ideal:.1f} s after apogee"
    if abs(near - ideal) > WARN_S + _EPS:
        out["warning"] = (f"no delay this motor is sold with is within {WARN_S:g} s of the ideal {max(ideal, 0.0):.1f} s: "
                          + ("the shortest opens too late" if not below else "choose another motor or deploy with an altimeter"))
    if ideal < 0.0:
        out["warning"] = "the rocket is past its highest point before the motor has burnt out and the parachute could open: choose another motor or deploy with an altimeter"
    return out


def lag_of(devices: list[dict] | None) -> dict[str, Any]:
    """The delay set on what the ejection charge deploys: {lag_s, device, by_charge}. Several: the shortest (the first thing out)."""
    hit = [d for d in devices or [] if d.get("event") == "ejection"]
    if not hit:
        return {"lag_s": 0.0, "device": None, "by_charge": False}
    d = min(hit, key=lambda x: float(x.get("delay_s") or 0.0))
    return {"lag_s": float(d.get("delay_s") or 0.0), "device": d.get("name"), "by_charge": True}


def spread(mc_values: dict | None, burnout_s: float) -> dict[str, Any] | None:
    """The +- of the ideal delay: the standard deviation (n - 1) of apogee time less burnout over the Monte Carlo's runs. A run's burnout is the
    nominal one times its burn-time factor. None without at least 3 good runs."""
    r = (mc_values or {}).get("runs") or {}
    ap = (r.get("out") or {}).get("apogee_t_s") or []
    k = (r.get("sample") or {}).get("burn_time") or [None] * len(ap)
    x = [float(a) - burnout_s * (1.0 if f is None else float(f)) for a, f, ok in zip(ap, k, r.get("ok") or []) if ok and a is not None]
    if len(x) < 3:
        return None
    return {"runs": len(x), "sd_s": float(np.std(x, ddof=1)), "mean_s": float(np.mean(x))}


def burnout_of(flight_values: dict) -> dict[str, Any]:
    """Which burnout the delay counts from: the flight's, or for a staged rocket the last motor's (it carries the charge at the top)."""
    burns = (flight_values.get("staging") or {}).get("burns") or []
    if burns:
        b = max(burns, key=lambda x: float(x["t_burnout_s"]))
        return {"burnout_s": float(b["t_burnout_s"]), "motor": b.get("designation"), "stage": b.get("name")}
    des = (flight_values.get("configuration") or {}).get("designations") or []
    return {"burnout_s": float((flight_values.get("summary") or {})["burnout_t_s"]), "motor": des[0] if des else None, "stage": None}


def of_flight(flight_values: dict, devices: list[dict] | None, sold_: dict[str, Any] | None, mc_values: dict | None = None) -> dict[str, Any] | None:
    """The recommended delay of a solved flight; None when it has no apogee."""
    sm = flight_values.get("summary") or {}
    if sm.get("apogee_t_s") is None or (sm.get("burnout_t_s") is None and not (flight_values.get("staging") or {}).get("burns")):
        return None
    b, lag = burnout_of(flight_values), lag_of(devices)
    out = recommend(float(sm["apogee_t_s"]) - b["burnout_s"] - lag["lag_s"], sold_ or {"seconds": [], "plugged": False})
    sp = spread(mc_values, b["burnout_s"]) if mc_values else None
    if sp and not (flight_values.get("staging") or {}).get("burns"):
        out["plus_minus_s"], out["runs"] = sp["sd_s"], sp["runs"]
    out.update(burnout_s=b["burnout_s"], apogee_s=float(sm["apogee_t_s"]), motor=b["motor"], stage=b["stage"], **lag)
    return out
