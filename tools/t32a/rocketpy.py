"""T32a R1 and R2: impact without a parachute as verify_T15 B1 measures it, and the pitch rate when the lower rail button leaves, quick model against RocketPy 1.14."""

from __future__ import annotations

import importlib.metadata
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ("engine/requirements.txt", "engine/rocketstudio/flight/*.py")
for _p in (str(ROOT / "engine" / "tests" / "unit"), str(ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def ballistic(cid: str) -> dict:
    import run_T15 as t15
    _, p = t15._rebuilt_project(cid)
    v = t15._solve(p, {**p.modules["flight"].inputs, "failure": {"enabled": True, "modes": ["no_parachute"]}})
    m = v["failure"]["modes"][0]
    a, b = m["6dof"]["impact_m"], m["3dof"]["impact_m"]
    return {"case": cid, "impact_6dof_m": a, "impact_3dof_m": b, "distance_6dof_m": math.hypot(*a), "rel": math.hypot(a[0] - b[0], a[1] - b[1]) / math.hypot(*a)}


def rail(name: str, p) -> dict:
    """The same project in both models, up to the moment the rocket is free."""
    from rocketstudio.flight import module as fm
    from rocketstudio.flight.module import FlightInputs
    from t15_helpers import fly, upstream
    fl, b = fly(p, {**(p.modules["flight"].inputs or {}), "failure": {"enabled": False}})
    t = float(fl.tip_off_end_time)
    six = math.hypot(float(fl.w1.get_value_opt(t)), float(fl.w2.get_value_opt(t)))
    up = upstream(p)
    quick = fm.run_3dof(up["design"]["design"], up["motor_library"], up["aero"], up["environment"], FlightInputs.model_validate(p.modules["flight"].inputs or {}))["_asc"]
    return {"case": name, "quick": quick.free_pitch_rate_rad_s, "rocketpy": six, "quick_t_s": quick.free_time_s, "rocketpy_t_s": t,
            "tip_off_s": t - float(fl.out_of_rail_time), "speed_quick_m_s": quick.rail_exit_speed_m_s, "speed_rocketpy_m_s": float(fl.out_of_rail_velocity)}


def rail_projects() -> list:
    """Rockets with two rail buttons, in wind: T15's rebuilt published rockets and an example of ours with buttons added."""
    import run_T15 as t15
    from rocketstudio.core import pipeline
    from rocketstudio.design import edit, model
    from rocketstudio.io import project_file
    out = t15._projects()[:len(t15.REBUILT)]
    p = project_file.load(ROOT / "examples" / "l2-generic-j.rocketstudio")
    d, tube = p.modules["design"].inputs, None
    for c, _ in model.walk(d["rocket"]):
        tube = c if c["type"] == "body_tube" and (tube is None or c["length_m"] > tube["length_m"]) else tube
    L = tube["length_m"]
    d, _ = edit.apply(d, {"op": "add", "type": "rail_button", "parent": tube["id"], "fields": {"name": "Rail buttons", "instance_count": 2, "instance_separation_m": 0.5 * L,
                                                                                              "position": {"method": "top", "offset": 0.45 * L}}})
    p.modules["design"].inputs = d
    env = p.modules["environment"].inputs
    env["rail"]["inclination_deg"] = 85.0
    env["wind"] = {"levels": [{"height_agl_m": 2.0, "speed_m_s": 6.0, "from_deg": 270.0}, {"height_agl_m": 500.0, "speed_m_s": 9.0, "from_deg": 280.0}]}
    pipeline.solve(p, "recovery")
    return [*out, ("l2-generic-j, 6 m/s across an 85 deg rail", p)]


def measure() -> dict:
    import run_T15 as t15
    return {"version": importlib.metadata.version("rocketpy"), "ballistic": [ballistic(c) for c in t15.REBUILT], "rail": [rail(n, p) for n, p in rail_projects()]}
