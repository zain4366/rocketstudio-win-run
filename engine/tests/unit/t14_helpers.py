"""Shared helpers for the T14 tests and tools/run_T14.py (engine stage): our own rockets with single and dual deployment,
the bundled generic motor in a motor configuration, environment inputs, and a project with every module T14 reads."""

from __future__ import annotations

import copy

from t13_helpers import generic_motor  # noqa: F401  (re-exported for run_T14)


def rocket(dual: bool = True, main_event: str = "altitude", main_altitude_m: float = 150.0, drogue_event: str = "apogee",
           drogue_delay_s: float = 0.0, streamer: bool = False) -> dict:
    """The T13 starter rocket (nose cone, 0.95 m body tube with a 38 mm mount, fins, parachute) made a dual-deployment
    rocket: a second body tube (the drogue bay) behind the nose with a drogue, the starter's parachute as the main."""
    from rocketstudio.design import edit, model
    d = edit.starter()
    sid = d["rocket"]["children"][0]["id"]
    tube = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "body_tube")
    main = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "parachute")
    d, _ = edit.apply(d, {"op": "set", "id": main["id"], "path": "name", "value": "Main"})
    d, _ = edit.apply(d, {"op": "set", "id": main["id"], "path": "diameter_m", "value": 0.9})
    if dual:
        d, _ = edit.apply(d, {"op": "set", "id": main["id"], "path": "deploy", "value": {"event": main_event, "altitude_m": main_altitude_m, "delay_s": 0.0}})
        d, info = edit.apply(d, {"op": "add", "type": "body_tube", "parent": sid, "index": 1,
                                 "fields": {"name": "Drogue bay", "outer_radius_m": 0.0275, "length_m": 0.3, "thickness_m": 0.001}})
        kind = "streamer" if streamer else "parachute"
        fields = {"name": "Drogue", "deploy": {"event": drogue_event, "altitude_m": 0.0, "delay_s": drogue_delay_s}}
        fields.update({"strip_length_m": 1.2, "strip_width_m": 0.1} if streamer else {"diameter_m": 0.3})
        d, _ = edit.apply(d, {"op": "add", "type": kind, "parent": info["id"], "fields": fields})
    else:
        d, _ = edit.apply(d, {"op": "set", "id": main["id"], "path": "deploy", "value": {"event": "apogee", "altitude_m": 0.0, "delay_s": 0.0}})
    assert tube["id"]
    return d


def ml_inputs(design: dict, delay: float | None = 6.0) -> dict:
    from t13_helpers import ml_inputs as base
    ml = base(design)
    if delay is not None:
        ml["configurations"][0]["stages"][0]["mounts"][0]["ejection_delay"] = delay
    return ml


def env_inputs(levels=None, rail_m: float = 2.0, inclination_deg: float = 90.0, elevation_m: float = 0.0) -> dict:
    out = {"site": {"elevation_m": elevation_m}, "rail": {"length_m": rail_m, "inclination_deg": inclination_deg, "heading_deg": 0.0}}
    if levels is not None:
        out["wind"] = {"levels": [{"height_agl_m": h, "speed_m_s": s, "from_deg": f} for h, s, f in levels]}
    return out


def project(design: dict, ml: dict | None = None, env: dict | None = None, rec: dict | None = None, flight: bool = False):
    from rocketstudio.core.schema import ModuleData, new_project
    p = new_project("t14", created_utc="2026-11-17T00:00:00.000Z")
    p.modules["motor_library"] = ModuleData(inputs=copy.deepcopy(ml if ml is not None else ml_inputs(design)))
    p.modules["design"] = ModuleData(inputs=copy.deepcopy(design))
    p.modules["aero"] = ModuleData(inputs={})
    p.modules["environment"] = ModuleData(inputs=copy.deepcopy(env if env is not None else env_inputs()))
    p.modules["recovery"] = ModuleData(inputs=copy.deepcopy(rec or {}))
    if flight:
        p.modules["flight"] = ModuleData(inputs={"motor": {"source": "motor_library"}})
    return p


def compute(design: dict, ml: dict | None = None, env: dict | None = None, rec: dict | None = None) -> dict:
    """The recovery values for one rocket, through the same function the pipeline's solver calls."""
    from rocketstudio.design.mounts import solved_configurations
    from rocketstudio.flight import environment
    from rocketstudio.recovery import module
    mlv = solved_configurations(ml if ml is not None else ml_inputs(design))
    envv = environment.resolve(env if env is not None else env_inputs())
    return module.compute(design, mlv, None, envv, rec or {})
