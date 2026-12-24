"""Shared helpers for the T24a tests and tools/t24a: a rocket that follows the Challenge's design rules, its motor (our own made-up F), projects
with it, and a server with a project open."""

from __future__ import annotations

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MOTOR = {"designation": "TEST-F", "manufacturer": "Generic", "diameter_m": 0.029, "length_m": 0.114, "total_mass_kg": 0.098, "propellant_mass_kg": 0.034, "delays": "6",
         "points": [[0.01, 28.0], [0.05, 45.0], [0.3, 43.0], [0.8, 37.0], [1.2, 29.0], [1.45, 18.0], [1.55, 0.0]], "origin": "generic", "licence": "app", "source": "made up for the tests"}


def rocket(eggs: bool = True, chute_m: float = 0.455, large_radius_m: float = 0.0335, large_length_m: float = 0.32, small_radius_m: float = 0.0208, small_length_m: float = 0.42,
           ballast_kg: float = 0.215) -> dict:
    """Nose cone, a wide tube for the eggs, a transition, a narrow tube with the motor, fins and the parachute."""
    from rocketstudio.design import edit
    d = edit.starter()
    stage = d["rocket"]["children"][0]
    for c in list(stage["children"]):
        d, _ = edit.apply(d, {"op": "delete", "id": c["id"]})
    sid = stage["id"]

    def add(what: str, parent: str, **fields) -> str:
        nonlocal d
        d, info = edit.apply(d, {"op": "add", "type": what, "parent": parent, "fields": fields})
        return info["id"]
    paper = {"name": "Paper", "type": "bulk", "density": 700.0}
    balsa = {"name": "Balsa", "type": "bulk", "density": 170.0}
    add("nose_cone", sid, name="Nose cone", length_m=0.14, shape="ogive", shape_param=1.0, aft_radius_m=large_radius_m, thickness_m=0.0012, material=paper)
    wide = add("body_tube", sid, name="Egg tube", outer_radius_m=large_radius_m, length_m=large_length_m, thickness_m=0.0008, material=paper)
    add("transition", sid, name="Transition", fore_radius_m=large_radius_m, aft_radius_m=small_radius_m, length_m=0.06, thickness_m=0.0012, material=paper)
    thin = add("body_tube", sid, name="Motor tube", outer_radius_m=small_radius_m, length_m=small_length_m, thickness_m=0.0008, material=paper)
    add("inner_tube", thin, name="Motor mount", outer_radius_m=0.0155, length_m=0.12, thickness_m=0.0008, position={"method": "bottom", "offset": 0.0}, material=paper, motor_mount={"overhang_m": 0.005})
    add("trapezoid_fins", thin, name="Fins", fin_count=4, root_chord_m=0.09, tip_chord_m=0.05, sweep_m=0.04, span_m=0.075, thickness_m=0.0032, material=balsa)
    add("parachute", thin, name="Parachute", diameter_m=chute_m, deploy={"event": "apogee", "altitude_m": 0.0, "delay_s": 0.0})
    add("mass_component", wide, name="Altimeter", kind="altimeter", mass_kg=0.012, packed_length_m=0.03, packed_radius_m=0.01)
    if ballast_kg:
        add("mass_component", wide, name="Ballast", kind="mass", mass_kg=ballast_kg, packed_length_m=0.03, packed_radius_m=0.01, position={"method": "top", "offset": 0.0})
    if eggs:
        for i, at in enumerate((-0.03, 0.03)):
            add("mass_component", wide, name=f"Egg {i + 1}", kind="payload", mass_kg=0.059, packed_length_m=0.06, packed_radius_m=0.0225, position={"method": "middle", "offset": at})
    return d


def ml_inputs(design: dict, motor: dict | None = None, count: int = 1) -> dict:
    from rocketstudio.design import mounts
    ids = [c["id"] for c in mounts.mount_components(design)]
    return {"motors": {"f": copy.deepcopy(motor or MOTOR)}, "configurations": [{"id": "c1", "name": "Default", "stages": [{"name": "Stage 1", "mounts": [{"motor": "f", "count": count, "name": ids[0]}]}]}], "active": "c1"}


def env(rail_m: float = 1.83, elevation_m: float = 100.0, wind: float = 2.0) -> dict:
    from t14_helpers import env_inputs
    return env_inputs(levels=[(0.0, wind, 270.0), (300.0, wind * 1.5, 260.0)], rail_m=rail_m, inclination_deg=90.0, elevation_m=elevation_m)


def project(design: dict | None = None, *, motor: bool = True, runs: int = 0, seed: int = 11, env_: dict | None = None):
    """design, motor configuration, aero, environment, recovery and flight; with runs, a Monte Carlo too."""
    from rocketstudio.core.schema import ModuleData
    from t15_helpers import flight_project
    d = design if design is not None else rocket()
    p = flight_project(d, env=env_ or env(), ml=ml_inputs(d) if motor else {"motors": {}, "configurations": [], "active": None}, flight={"failure": {"enabled": False}})
    if runs:
        p.modules["mc"] = ModuleData(inputs={"runs": runs, "seed": seed})
    return p


def box_with(tmp: Path | None, p=None):
    """A sidecar with the project open."""
    from rocketstudio.io import project_file
    from t17_helpers import Box
    box = Box(tmp)
    if p is not None:
        box.sc.session.open_text(project_file.dumps(p), "challenge.rocketstudio")
    return box


def solve(box, module: str) -> str:
    return box.job("/v1/project/solve", {"module": module}).get("state")


def limits(**own) -> dict:
    """The file's limits; own={"duration": {"max_s": 41}}."""
    from rocketstudio.cert import arc
    rules = arc.load()
    return arc.limits_of(rules, {"limits": own})


def example(name: str) -> dict:
    return json.loads((ROOT / "examples" / f"{name}.rocketstudio").read_text(encoding="utf-8"))
