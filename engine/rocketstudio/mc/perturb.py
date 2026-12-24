"""MC-01 (T16): one run's draws applied to the project's flight.

Environment (a copy of the resolved environment values; the adapter builds RocketPy's environment from it, ADR-015):
  wind_speed       every level's speed x factor (one factor, or one per level)
  wind_direction   every level's "from" + offset, wrapped to 0..360 (one offset, or one per level)
  rail_inclination inclination + delta; above 90 deg the rail leans the other way (180 - i, heading + 180)
  rail_heading     heading + delta, wrapped to 0..360
Flight inputs: the sensor-noise seed of the run (T15's _Seeded seeds NumPy's global generator with it inside the run).
Everything else travels in a project_adapter.Variant, which both engines apply (T15's adapter, extended): thrust and burn-time
scales, drag scale, structure mass and CG, fin cant, each device's drag area and delay. T15's calm-vertical rule stays in the
adapter: a run whose wind is calm and whose rail is above 89.5 deg flies at 89.5 deg, as the nominal flight does.
"""

from __future__ import annotations

import copy
from typing import Any


def _wrap(deg: float) -> float:
    d = float(deg) % 360.0
    return 0.0 if d == 360.0 else d


def environment(env: dict, s: dict) -> dict:
    """The resolved environment values with the run's wind and rail draws (a copy; the input is not touched)."""
    e = copy.deepcopy(env)
    lv = e["wind"]["levels"]
    ws, wd = s.get("wind_speed"), s.get("wind_direction")
    for i, x in enumerate(lv):
        if ws is not None:
            k = ws[min(i, len(ws) - 1)] if isinstance(ws, list) else ws
            x["speed_m_s"] = float(x["speed_m_s"]) * float(k)
        if wd is not None:
            d = wd[min(i, len(wd) - 1)] if isinstance(wd, list) else wd
            x["from_deg"] = _wrap(float(x["from_deg"]) + float(d))
    r = e["rail"]
    if "rail_heading" in s:
        r["heading_deg"] = _wrap(float(r["heading_deg"]) + float(s["rail_heading"]))
    if "rail_inclination" in s:
        inc = float(r["inclination_deg"]) + float(s["rail_inclination"])
        if inc > 90.0:                                  # past vertical: the rail leans the other way
            inc = 180.0 - inc
            r["heading_deg"] = _wrap(float(r["heading_deg"]) + 180.0)
        r["inclination_deg"] = max(inc, 1.0)
    return e


def variant(s: dict):
    from ..flight.project_adapter import Variant
    v = Variant()
    if "thrust_scale" in s:
        v.thrust_scale = float(s["thrust_scale"])
    if "burn_time" in s:
        v.burn_time_scale = float(s["burn_time"])
    if "drag_scale" in s:
        v.drag_scale = float(s["drag_scale"])
    if "structure_mass" in s:
        v.structure_mass_add_kg = float(s["structure_mass"])
    if "structure_cg" in s:
        v.structure_cg_add_m = float(s["structure_cg"])
    if "fin_cant" in s:
        v.fin_cant_add_deg = float(s["fin_cant"])
    if "chute_cd" in s:
        v.device_cda_scale = {k: float(x) for k, x in s["chute_cd"].items()}
    if "chute_delay" in s:
        v.device_delay_add_s = {k: float(x) for k, x in s["chute_delay"].items()}
    return v


def flight_inputs(inputs: Any, s: dict):
    """The flight inputs with the run's sensor-noise seed."""
    m = inputs.model_copy(deep=True)
    m.sensors.seed = int(s["_sensor_seed"])
    return m
