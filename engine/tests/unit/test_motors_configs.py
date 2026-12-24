"""MOT-04: motor configurations in one place (modules.motor_library.inputs): stages, clusters,
ejection delays in seconds or "plugged"; classes from rocketstudio.units; the stale graph (a change
marks dependents Stale; a configuration that flies the project's own solid motor follows it); our
solved motor appears in the library automatically, from the solid result, never recomputed."""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from rocketstudio import units
from rocketstudio.core import pipeline, state
from rocketstudio.core.modules import Registry, SolverOutput
from rocketstudio.core.schema import ModuleData, new_project
from rocketstudio.io import eng
from rocketstudio.motors import curve, project
from rocketstudio.motors.module import MotorLibraryInputs, PROJECT_SOLID

ROOT = Path(__file__).resolve().parents[3]


def embedded(name="generic-j"):
    m = eng.read((ROOT / f"data/motors/generic/{name}.eng").read_bytes())[0]
    return {"designation": m["designation"], "manufacturer": "Generic", "diameter_m": m["diameter_m"], "length_m": m["length_m"],
            "total_mass_kg": m["total_mass_kg"], "propellant_mass_kg": m["propellant_mass_kg"], "delays": "6-10-14",
            "points": m["points"], "origin": "generic", "licence": "app", "source": "generic J", "badge": "ESTIMATE"}


def configs(delay=10.0, count=3, extra_stage=True, use_solid=False):
    stages = [{"name": "Booster", "mounts": [{"motor": "generic:generic-j", "count": count, "ejection_delay": "plugged"}]}]
    if extra_stage:
        stages.append({"name": "Sustainer", "mounts": [{"motor": PROJECT_SOLID if use_solid else "generic:generic-h", "count": 1,
                                                        "ejection_delay": delay, "ignition_delay_s": 0.5}]})
    motors = {"generic:generic-j": embedded("generic-j")}
    if extra_stage and not use_solid:
        motors["generic:generic-h"] = dict(embedded("generic-h"), delays="4-6-8")
    return {"motors": motors, "configurations": [{"id": "two-stage", "name": "Two stage", "stages": stages}], "active": "two-stage"}


def registry_with_flight():
    """The real registry plus a stand-in flight solver (T15 builds the real one) so the stale graph
    downstream of the motor configurations can be shown now."""
    reg = Registry()
    import importlib
    from rocketstudio.core.modules import PROVIDERS
    for mod in PROVIDERS:
        importlib.import_module(mod).register(reg)
    reg.register_solver("flight", lambda i, up, s, c: SolverOutput(values={"saw": sorted(up)}), None, None)
    return reg


def solve(p, mid, reg):
    out = pipeline.solve(p, mid, registry=reg, settings={"thermo_sources": ["table"]} if mid == "solid" else None)
    assert out[-1].status in ("solved", "already-solved"), out[-1].error
    return p.results[mid].values


def test_validation_refuses_bad_delays_and_unknown_motors():
    MotorLibraryInputs.model_validate(configs())
    bad = configs()
    bad["configurations"][0]["stages"][1]["mounts"][0]["ejection_delay"] = -2.0
    with pytest.raises(ValidationError):
        MotorLibraryInputs.model_validate(bad)
    bad = configs()
    bad["configurations"][0]["stages"][0]["mounts"][0]["motor"] = "tc:missing"
    with pytest.raises(ValidationError):
        MotorLibraryInputs.model_validate(bad)
    bad = configs()
    bad["active"] = "nope"
    with pytest.raises(ValidationError):
        MotorLibraryInputs.model_validate(bad)


def test_clusters_classes_and_delays():
    reg = registry_with_flight()
    p = new_project("t10")
    p.modules["motor_library"] = ModuleData(inputs=configs(delay=7.0))
    v = solve(p, "motor_library", reg)
    c = v["configurations"][0]
    boost, sus = c["stages"]
    m = boost["mounts"][0]
    single = curve.impulse(embedded()["points"])
    assert m["total_impulse_Ns"] == pytest.approx(3 * single, rel=1e-12)
    assert m["class"] == units.motor_class(3 * single) and m["motor_class"] == units.motor_class(single)
    assert m["ejection_delay"] == "plugged"
    assert max(f for _, f in m["thrust_curve"]) == pytest.approx(3 * max(f for _, f in embedded()["points"]))
    assert sus["mounts"][0]["ignition_delay_s"] == 0.5
    assert c["total_impulse_Ns"] == pytest.approx(boost["total_impulse_Ns"] + sus["total_impulse_Ns"])
    w = p.results["motor_library"].warnings
    assert any("7 s is not one the motor lists" in x for x in w)
    p.modules["motor_library"] = ModuleData(inputs=configs(delay=6.0))
    solve(p, "motor_library", reg)
    assert not any("not one the motor lists" in x for x in p.results["motor_library"].warnings)


def test_changing_a_configuration_marks_the_flight_stale_and_undo_clears():
    reg = registry_with_flight()
    p = new_project("t10")
    p.modules["motor_library"] = ModuleData(inputs=configs())
    p.modules["flight"] = ModuleData(inputs={"motor": {"source": "motor_library"}})
    solve(p, "flight", reg)
    assert p.results["flight"].values["saw"] == ["motor_library"]
    assert state.status(p, "flight", reg) == "solved"
    old = copy.deepcopy(p.modules["motor_library"].inputs)
    p.modules["motor_library"] = ModuleData(inputs=configs(count=2))
    assert state.status(p, "motor_library", reg) == "stale" and state.status(p, "flight", reg) == "stale"
    p.modules["motor_library"] = ModuleData(inputs=old)
    assert state.status(p, "flight", reg) == "solved"


def test_a_configuration_with_the_project_motor_follows_the_solid_motor():
    reg = registry_with_flight()
    p = new_project("t10")
    p.modules["solid"] = ModuleData(inputs=json.loads((ROOT / "data/motors/generic/generic-h.json").read_text())["inputs"])
    p.modules["motor_library"] = ModuleData(inputs=configs(use_solid=True))
    assert "solid" in reg.deps_of(p, "motor_library")
    v = solve(p, "motor_library", reg)
    sol = p.results["solid"].values
    mount = v["configurations"][0]["stages"][1]["mounts"][0]
    assert mount["motor"] == PROJECT_SOLID and mount["badge"] == "ESTIMATE"
    assert mount["thrust_curve"][-1][0] == pytest.approx(sol["nominal"]["curves"]["t_s"][-1])
    inp = copy.deepcopy(p.modules["solid"].inputs)
    inp["nozzle"]["throat_diameter_m"] *= 1.05
    p.modules["solid"] = ModuleData(inputs=inp)
    assert state.status(p, "motor_library", reg) == "stale"


def test_our_solved_motor_appears_from_the_result():
    from rocketstudio.solid import export
    reg = registry_with_flight()
    p = new_project("t10")
    p.modules["solid"] = ModuleData(inputs=json.loads((ROOT / "data/motors/generic/generic-j.json").read_text())["inputs"])
    sol = solve(p, "solid", reg)
    view = {"inputs": p.modules["solid"].inputs, "status": "solved", "result": json.loads(p.results["solid"].model_dump_json())}
    rec = project.record(view)
    nom = sol["nominal"]
    assert rec["stats"]["total_impulse_Ns"] == nom["total_impulse_Ns"] and rec["stats"]["burn_time_s"] == nom["burn_time_s"]
    assert rec["designation"] == export.eng_motor(sol)["designation"] and rec["badge"] == "ESTIMATE"
    assert rec["thermo_source"] == sol["source"] and rec["state"] == "solved"
    assert rec["stats"]["class"] == units.motor_class(nom["total_impulse_Ns"]) == rec["solver_class"]
    assert project.record(dict(view, status="stale"))["state"] == "stale"
    assert project.record(dict(view, result=None)) is None and project.record(None) is None
