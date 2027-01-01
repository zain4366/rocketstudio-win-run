"""MOT-04: the open project's own solid motor in the library, automatically. T32a: its hybrid motor and its liquid engine too.

Built from the module's result only (rocketstudio.solid.export.eng_motor for the file values,
the result's own nominal numbers and stored curve); nothing is recomputed. The record carries the
result's state: Solved, or Stale when the motor's inputs changed since it was solved, and the
ESTIMATE badge with the thermochemistry source the solver named. No solved result, no record.
"""

from __future__ import annotations

from typing import Any

from .. import units
from . import own
from .library import make_record
from .module import PROJECT_SOLID

MADE_ON = {"solid": "Solid Motor", "hybrid": "Hybrid Motor", "liquid": "Liquid Engine"}


def records(module_of: Any) -> list[dict[str, Any]]:
    """The own engines of a project that are solved; `module_of(id)` is the session's module view."""
    out = []
    for key, mid in own.MODULE_OF.items():
        try:
            rec = record(module_of(mid), key)
        except Exception:  # noqa: BLE001 - no such module, or a placeholder
            rec = None
        if rec:
            out.append(rec)
    return out


def record(view: dict | None, key: str = PROJECT_SOLID) -> dict[str, Any] | None:
    """`view`: the session's module view {status, inputs, result: {status, values, ...}} of the engine's module, or None."""
    if not isinstance(view, dict):
        return None
    mid = own.MODULE_OF[key]
    res = view.get("result") or {}
    values = res.get("values") or {}
    state = view.get("status")
    if res.get("status") != "solved" or state not in ("solved", "stale"):
        return None
    try:
        sm = own.motor(key, {mid: values, "_inputs": {mid: view.get("inputs") or {}}})
    except Exception:  # noqa: BLE001 - a result of another form (old project), or a liquid engine without tanks, is simply not listed
        return None
    nom = sm["nominal"] if key == own.LIQUID else values["nominal"]
    rec = make_record(dict({k: v for k, v in sm.items() if k not in ("parts", "warnings", "cg_full_m", "cg_empty_m")}, comments=[], repairs=[]), key=key, origin="project",
                      file=None, licence="app", source={"kind": "project", "text": f"this project's {MADE_ON[mid]} result", "thermo_source": values.get("source")},
                      extra={"badge": values.get("badge") or "ESTIMATE", "labels": ["this project"], "state": state,
                             "thermo_source": values.get("source"), "propellant": _propellant(view), "type": "solved"})
    # the headline numbers are the solver's own (not the curve re-integrated); the class letter is
    # rocketstudio.units' (the one implementation), applied to the solver's total impulse
    it, avg = float(nom["total_impulse_Ns"]), float(nom["average_thrust_N"])
    rec["stats"].update(total_impulse_Ns=it, average_thrust_N=avg, burn_time_s=float(nom["burn_time_s"]),
                        peak_thrust_N=float(nom.get("peak_thrust_N") or rec["stats"]["peak_thrust_N"]),
                        **{"class": units.motor_class(it), "designation": units.motor_designation(it, avg)})
    rec["solver_class"] = (nom.get("class") or {}).get("letter")
    rec["from_result"] = {"total_impulse_Ns": it, "average_thrust_N": avg, "burn_time_s": float(nom["burn_time_s"]),
                          "eng_motor_designation": sm["designation"]}
    return rec


def _propellant(m: dict) -> str:
    inp = m.get("inputs") if isinstance(m.get("inputs"), dict) else {}
    pair = inp.get("propellant") or {}
    if pair.get("pair"):                                         # the hybrid's pair, the liquid's two streams (T32a)
        return str(pair["pair"])[:64]
    if pair.get("oxidizer") and pair.get("fuel"):
        return f"{pair['oxidizer']}/{pair['fuel']}"[:64]
    by = ((m.get("result") or {}).get("values") or {}).get("by_segment") or {}
    if by.get("mixed"):                                          # SOL-14 (T21a)
        return " + ".join(str(p["name"]) for p in by["propellants"])[:64]
    p = ((m.get("inputs") or {}).get("propellant") or {}) if isinstance(m.get("inputs"), dict) else {}
    return str(p.get("name") or p.get("library_id") or "this project's propellant")[:64]
