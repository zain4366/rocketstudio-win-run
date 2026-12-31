"""AER-04 from CFD (T29; ADR-032 decision 13): the pressure drag of the body from a sweep of Flowfield Studio, put into the drag build-up in place of the build-up's own.

The table (AeroInputs.cfd, made by cfd_host/sweep.for_flight) holds, for some Mach numbers, the pressure drag coefficient of every body part on the axis. The curve for the flight is the build-up less its
own pressure drag of those parts plus the table's; friction, base, fins, lugs, buttons, pods and add-ons stay the build-up's, power off and power on. A part whose drag the user has overridden keeps the
override. Linear between the table's Mach numbers, end values outside. The table belongs to one outline of the body; `changed` says whether the rocket still has it."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

import numpy as np

from . import drag as dg

NO_NORMAL_FORCE = "a flow without an angle of attack has no normal force: CN_alpha stays with the built-in method or an imported table"
NAME = "drag build-up with the body's pressure drag from the flow field"


def corrections(model: Any, table: Mapping[str, Any], machs: Sequence[float], rows_at: Sequence[Mapping[str, Any]]) -> list[float]:
    """What the table changes on the total at each Mach number; rows_at: dg.build_up of the same Mach numbers."""
    out = []
    parts = {p["id"]: p["cd"] for p in table["parts"]}
    for m, up in zip(machs, rows_at):
        out.append(float(sum(np.interp(m, table["mach"], parts[r["id"]]) - r["pressure"] for r in up["rows"] if r["id"] in parts and r.get("override") is None)))
    return out


def grid(table: Mapping[str, Any], machs: Sequence[float]) -> list[float]:
    """The Aerodynamics page's Mach numbers and the table's own."""
    return sorted({round(float(m), 6) for m in (*machs, *table["mach"])})


def flight_curve(model: Any, table: Mapping[str, Any], machs: Sequence[float], air: Any = None, motor_areas: Mapping[str, float] | None = None) -> dict[str, Any]:
    """{name, source, mach, power_off, power_on, body_pressure}: the whole coefficient for the flight, as aero/imported.flight_curves gives it for an imported table."""
    ms = grid(table, machs)
    pairs = [dg.build_up_pair(model, m, air, dict(motor_areas or {})) for m in ms]
    d = corrections(model, table, ms, [a for a, _ in pairs])
    return {"name": table.get("name") or "flow field", "source": "cfd", "mach": ms, "power_off": [float(a["cd"] + x) for (a, _), x in zip(pairs, d)], "power_on": [float(b["cd"] + x) for (_, b), x in zip(pairs, d)],
            "body_pressure": [float(sum(np.interp(m, table["mach"], p["cd"]) for p in table["parts"])) for m in ms]}


def with_motor_areas(model: Any, curve: Mapping[str, Any], air: Any, motor_areas: Mapping[str, float]) -> dict[str, Any]:
    """The same curve with other motors: the body's pressure drag stays, the power-on base drag follows the motors."""
    pairs = [dg.build_up_pair(model, m, air, dict(motor_areas)) for m in curve["mach"]]
    return {**curve, "power_on": [float(x + b["cd"] - a["cd"]) for x, (a, b) in zip(curve["power_off"], pairs)]}


def changed(model: Any, table: Mapping[str, Any]) -> bool:
    """Whether the outline of the body is another one than the table's."""
    from ..cfd_host import body
    from ..cfd_host.case import CaseError
    try:
        return body.outline_key(body.outline(model)) != table.get("outline_key")
    except CaseError:
        return True


def warnings(model: Any, table: Mapping[str, Any]) -> list[dict[str, str]]:
    m = table["mach"]
    out = [{"code": "CFD_RANGE", "message": f"body pressure drag from the {table.get('name') or 'flow field'}: Mach {m[0]:g} to {m[-1]:g}; outside it the end values are held"}]
    if changed(model, table):
        out.append({"code": "CFD_OTHER_SHAPE", "message": "the drag table from the flow field belongs to another outside of the rocket: run the sweep again and send it to Aerodynamics"})
    return out
