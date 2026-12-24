"""MOT-04: the open project's own solid motor in the library, automatically.

Built from the project's solid result only (rocketstudio.solid.export.eng_motor for the file values,
the result's own nominal numbers and stored curve); nothing is recomputed. The record carries the
result's state: Solved, or Stale when the motor's inputs changed since it was solved, and the
ESTIMATE badge with the thermochemistry source the solver named. No solved result, no record.
"""

from __future__ import annotations

from typing import Any

from .. import units
from .library import make_record
from .module import PROJECT_SOLID, solid_motor


def record(solid_module: dict | None) -> dict[str, Any] | None:
    """`solid_module`: the session's module view {status, result: {status, values, ...}} or None."""
    if not isinstance(solid_module, dict):
        return None
    res = solid_module.get("result") or {}
    values = res.get("values") or {}
    state = solid_module.get("status")
    if res.get("status") != "solved" or "nominal" not in values or state not in ("solved", "stale"):
        return None
    try:
        sm = solid_motor(values)
    except Exception:  # noqa: BLE001 - a result of another form (old project) is simply not listed
        return None
    nom = values["nominal"]
    rec = make_record(dict(sm, comments=[], repairs=[]), key=PROJECT_SOLID, origin="project", file=None, licence="app",
                      source={"kind": "project", "text": "this project's Solid Motor result", "thermo_source": values.get("source")},
                      extra={"badge": values.get("badge") or "ESTIMATE", "labels": ["this project"], "state": state,
                             "thermo_source": values.get("source"), "propellant": _propellant(solid_module), "type": "solved"})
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
    by = ((m.get("result") or {}).get("values") or {}).get("by_segment") or {}
    if by.get("mixed"):                                          # SOL-14 (T21a)
        return " + ".join(str(p["name"]) for p in by["propellants"])[:64]
    p = ((m.get("inputs") or {}).get("propellant") or {}) if isinstance(m.get("inputs"), dict) else {}
    return str(p.get("name") or p.get("library_id") or "this project's propellant")[:64]
