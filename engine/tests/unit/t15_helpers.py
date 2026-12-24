"""Shared helpers for the T15 tests and tools/run_T15.py (engine stage): projects with a flight module, the solved upstream values
of a project, and flights of our own rockets through the flight module."""

from __future__ import annotations

import copy

from t14_helpers import env_inputs, ml_inputs, project, rocket  # noqa: F401  (re-exported for run_T15)

WIND = [(0.0, 4.0, 270.0), (300.0, 6.0, 260.0), (1000.0, 9.0, 250.0)]


def flight_project(design=None, env=None, flight=None, ml=None, rec=None):
    """A T14-style project (design, motor configuration, aero, environment, recovery) with a flight module."""
    from rocketstudio.core.schema import ModuleData
    d = design if design is not None else rocket()
    p = project(d, ml=ml, env=env if env is not None else env_inputs(levels=WIND, rail_m=2.0, inclination_deg=88.0), rec=rec)
    p.modules["flight"] = ModuleData(inputs=copy.deepcopy(flight if flight is not None else {}))
    return p


def upstream(p) -> dict:
    """Solve the project up to flight's dependencies and give their values."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    reg = Registry.default()
    for m in ("design", "motor_library", "aero", "environment", "recovery"):
        out = pipeline.solve(p, m, registry=reg)
        bad = [(o.module, o.error) for o in out if o.status == "failed"]
        assert not bad, bad
    return {m: p.results[m].values for m in ("design", "motor_library", "aero", "environment", "recovery")}


def fly(p, inputs: dict | None = None, variant=None, engine: str = "6dof"):
    """One flight of project p's rocket through the flight module's 6-DOF (or 3-DOF) runner: (Flight or dict, Built or None)."""
    from rocketstudio.flight import module as fm
    up = upstream(p)
    inp = fm.FlightInputs.model_validate(inputs if inputs is not None else (p.modules["flight"].inputs or {}))
    if engine == "3dof":
        return fm.run_3dof(up["design"]["design"], up["motor_library"], up["aero"], up["environment"], inp, variant), None
    fl, built, _ = fm.run_6dof(up["design"]["design"], up["motor_library"], up["aero"], up["environment"], inp, variant)
    return fl, built


def solve_flight(p, inputs: dict | None = None):
    """The flight module's values for project p (pipeline)."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    if inputs is not None:
        p.modules["flight"].inputs = copy.deepcopy(inputs)
    out = pipeline.solve(p, "flight", registry=Registry.default())
    bad = [(o.module, o.error) for o in out if o.status == "failed"]
    assert not bad, bad
    return p.results["flight"].values
