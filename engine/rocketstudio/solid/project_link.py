"""Links between the solid motor in a project and other modules.

`loss_inputs(project)` gives the delivered-performance loss inputs (PRP-08) of a project with
a solid motor: throat diameter and half angle from the solid inputs, burn time and L* from the
solved result (T7 carry-over: they are project data now, not Propellants page preferences).
Returns None when the project has no solid motor; values that need a solved result are None
until it is solved, and `stale` says when the result no longer matches the inputs.
"""

from __future__ import annotations

from typing import Any


def loss_inputs(project: Any) -> dict[str, Any] | None:
    from ..core import state
    md = project.modules.get("solid")
    if md is None:
        return None
    nz = (md.inputs or {}).get("nozzle") or {}
    out: dict[str, Any] = {"from": "project", "throat_diameter_m": nz.get("throat_diameter_m"),
                           "half_angle_rad": nz.get("half_angle_rad", 0.2617993877991494), "time_s": None, "lstar_m": None,
                           "throat_diameter_mean_m": nz.get("throat_diameter_m"), "status": "unsolved"}
    try:
        out["status"] = state.status(project, "solid")
    except Exception:  # noqa: BLE001
        pass
    res = project.results.get("solid")
    if res is not None and res.status == "solved":
        li = res.values.get("loss_inputs") or {}
        for k in ("time_s", "lstar_m", "throat_diameter_mean_m", "isp_frozen_s", "condensed_mol_per_100g"):
            if li.get(k) is not None:
                out[k] = li[k]
        if res.values.get("mode") == "sizing":               # the proposal defines the nozzle
            for k in ("throat_diameter_m", "half_angle_rad"):
                out[k] = li.get(k, out[k])
    out["stale"] = out["status"] == "stale"
    return out
