"""Build the five v0.1 example projects (SH-09) through the app's own routes, in an in-process sidecar (T18).

Every example is made the way a user makes it: a new project, the rocket built part by part with the Designer's edit commands,
the motor put in its mount from the Motor Library (a generic motor this app solved, T10) or from the project's own Solid Motor page,
the deployment set on Structures & Recovery, the launch site and wind on the Flight page. Nothing third-party is used, except in the
RocketPy validated flight, which is T15's rebuild of a published RocketPy validation case (V-FLT-03, cited in examples/index.json).

The files hold inputs only: an example solves when it is opened (verify_T18 E1 refuses stored results). The goldens are seeded on
the laptop by tools/run_T18.py (stage examples), never here.

Usage: python tools/t18/make_examples.py            (writes examples/*.rocketstudio and examples/index.json)
       python tools/t18/make_examples.py --check    (exit 1 if the files on disk differ from what this script writes)
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "engine" / "tests" / "unit"))
EX = ROOT / "examples"
CREATED = "2026-11-26T00:00:00.000Z"

SITE = {"elevation_m": 400.0, "latitude_deg": 39.5, "longitude_deg": -8.3}        # a generic field (our choice)
WIND = [{"height_agl_m": 0, "speed_m_s": 3.0, "from_deg": 270}, {"height_agl_m": 500, "speed_m_s": 6.0, "from_deg": 260},
        {"height_agl_m": 2000, "speed_m_s": 10.0, "from_deg": 250}]


def mat(name: str) -> dict:
    from rocketstudio.design.materials import by_name
    return by_name(name)


# ----------------------------------------------------------------------------- rockets (our own designs)

ROCKETS = {
    "l1": {"name": "Generic L1 rocket (54 mm, H)", "radius": 0.0275, "nose": (0.26, "ogive"), "tubes": [("Airframe", 0.95)],
           "body_mat": "Blue Tube, bulk", "thick": 0.0015, "mount": (0.0195, 0.25), "fins": (3, 0.15, 0.06, 0.09, 0.095, 0.003, "Plywood, aircraft, 1/8 in. bulk"),
           "chutes": [("Main parachute", 0, 0.9, "apogee", 0.0)], "masses": [("Shock cord and nomex", 0, 0.06)],
           "motor": "generic:generic-h", "rail": 1.83},
    "l2": {"name": "Generic L2 rocket (76 mm, J, dual deployment)", "radius": 0.0385, "nose": (0.38, "ogive"),
           "tubes": [("Payload / main bay", 0.45), ("Booster", 0.75)], "body_mat": "Fiberglass, G12, filament wound tube, bulk", "thick": 0.0016,
           "mount": (0.0285, 0.45), "fins": (3, 0.20, 0.08, 0.13, 0.11, 0.0032, "Fiberglass, G10, bulk"),
           "chutes": [("Drogue", 1, 0.45, "apogee", 0.0), ("Main parachute", 0, 1.5, "altitude", 200.0)],
           "masses": [("Avionics bay", 0, 0.35), ("Shock cords", 1, 0.15)], "motor": "generic:generic-j", "rail": 2.44},
    "l3": {"name": "Generic L3 rocket (152 mm, M, dual deployment)", "radius": 0.0785, "nose": (0.76, "ogive"),
           "tubes": [("Payload / main bay", 0.9), ("Booster", 1.3)], "body_mat": "Fiberglass, G12, filament wound tube, bulk", "thick": 0.0025,
           "mount": (0.0495, 0.85), "fins": (3, 0.40, 0.14, 0.26, 0.23, 0.0048, "Fiberglass, G10, bulk"),
           "chutes": [("Drogue", 1, 0.9, "apogee", 0.0), ("Main parachute", 0, 3.0, "altitude", 300.0)],
           "masses": [("Avionics bay", 0, 1.2), ("Shock cords and hardware", 1, 0.6)], "motor": "generic:generic-m", "rail": 3.66},
    "knsb": {"name": "KNSB dual deployment (76 mm, own 54 mm KNSB motor)", "radius": 0.0385, "nose": (0.38, "ogive"),
             "tubes": [("Payload / main bay", 0.5), ("Booster", 0.8)], "body_mat": "Fiberglass, G12, filament wound tube, bulk", "thick": 0.0016,
             "mount": (0.0285, 0.55), "fins": (3, 0.20, 0.08, 0.13, 0.11, 0.0032, "Fiberglass, G10, bulk"),
             "chutes": [("Drogue", 1, 0.45, "apogee", 0.0), ("Main parachute", 0, 1.5, "altitude", 200.0)],
             "masses": [("Avionics bay", 0, 0.35), ("Shock cords", 1, 0.15)], "motor": "project:solid", "rail": 2.44},
}


def knsb_motor() -> dict:
    """Our own KNSB motor for the dual-deployment example: four BATES grains in a 54 mm case (designed here, solved by the app)."""
    j = json.loads((ROOT / "data" / "motors" / "generic" / "generic-j.json").read_text(encoding="utf-8"))
    inp = copy.deepcopy(j["inputs"])
    seg = copy.deepcopy(inp["segments"][0])
    seg.update(outer_diameter_m=0.044, length_m=0.08, core_diameter_m=0.019)
    inp["segments"] = [copy.deepcopy(seg) for _ in range(4)]
    inp["nozzle"].update(throat_diameter_m=0.0118, exit_diameter_m=0.03)
    inp["hardware"] = {"dry_mass_kg": 0.65, "length_m": 0.42, "outer_diameter_m": 0.054, "designation": "KNSB-54-4G",
                       "manufacturer": "Example (this project)"}
    return inp


def build_rocket(box, key: str) -> None:
    from rocketstudio.design import edit
    r = ROCKETS[key]
    d = edit.starter("empty")
    sid = d["rocket"]["children"][0]["id"]
    d["rocket"]["name"] = r["name"]
    L, shape = r["nose"]
    d, _ = edit.apply(d, {"op": "add", "type": "nose_cone", "parent": sid, "fields": {
        "name": "Nose cone", "aft_radius_m": r["radius"], "length_m": L, "shape": shape, "shape_param": 1.0, "thickness_m": r["thick"],
        "aft_shoulder": {"radius": round(r["radius"] - r["thick"], 6), "length": round(2 * r["radius"], 6), "thickness": r["thick"],
                         "capped": True},
        "material": mat(r["body_mat"])}})
    tubes = []
    for name, length in r["tubes"]:
        d, i = edit.apply(d, {"op": "add", "type": "body_tube", "parent": sid, "fields": {
            "name": name, "outer_radius_m": r["radius"], "length_m": length, "thickness_m": r["thick"], "material": mat(r["body_mat"])}})
        tubes.append(i["id"])
    aft = tubes[-1]
    mr, ml = r["mount"]
    d, _ = edit.apply(d, {"op": "add", "type": "inner_tube", "parent": aft, "fields": {
        "name": "Motor mount", "outer_radius_m": mr, "length_m": ml, "thickness_m": 0.0015, "position": {"method": "bottom", "offset": 0.0},
        "material": mat("Phenolic, bulk"), "motor_mount": {"overhang_m": 0.01, "ignition_event": "automatic", "ignition_delay_s": 0.0, "motors": {}}}})
    n, root, tip, sweep, span, th, fmat = r["fins"]
    d, _ = edit.apply(d, {"op": "add", "type": "trapezoid_fins", "parent": aft, "fields": {
        "name": "Fins", "fin_count": n, "root_chord_m": root, "tip_chord_m": tip, "sweep_m": sweep, "span_m": span, "thickness_m": th,
        "material": mat(fmat)}})
    for name, tube, mass in r["masses"]:
        d, _ = edit.apply(d, {"op": "add", "type": "mass_component", "parent": tubes[tube], "fields": {
            "name": name, "mass_kg": mass, "position": {"method": "top", "offset": 0.05}}})
    for name, tube, dia, _, _ in r["chutes"]:
        d, _ = edit.apply(d, {"op": "add", "type": "parachute", "parent": tubes[tube], "fields": {
            "name": name, "diameter_m": dia, "position": {"method": "top", "offset": 0.08}, "material": mat("Ripstop nylon")}})
    st, s = box.req("POST", "/v1/project/inputs", {"module": "design", "inputs": d})
    assert st == 200, s


def place_motor(box, key: str) -> None:
    st, s = box.req("GET", "/v1/design/state")
    mount = s["mounts"][0]["id"]
    st, s = box.req("POST", "/v1/design/motor", {"mount_id": mount, "key": ROCKETS[key]["motor"]})
    assert st == 200, s


def deploy(box, key: str) -> None:
    d = box.sc.session.inputs_of("design")
    by_name = {}

    def walk(c):
        if c.get("type") == "parachute":
            by_name[c["name"]] = c["id"]
        for x in c.get("children", []):
            walk(x)
    walk(d["rocket"])
    for name, _, _, event, alt in ROCKETS[key]["chutes"]:
        st, s = box.req("POST", "/v1/recovery/deploy", {"id": by_name[name], "event": event, "altitude_m": alt, "delay_s": 0.0})
        assert st == 200, s


def environment(box, key: str) -> None:
    env = {"site": dict(SITE), "rail": {"length_m": ROCKETS[key]["rail"], "inclination_deg": 88.0, "heading_deg": 0.0},
           "wind": {"levels": copy.deepcopy(WIND)}}
    st, s = box.req("POST", "/v1/flight/environment", {"inputs": env})
    assert st == 200, s


def document(box) -> str:
    st, d = box.req("GET", "/v1/project/document")
    assert st == 200, d
    doc = json.loads(d["text"])
    doc.pop("results", None)
    doc["project"]["created_utc"] = CREATED
    from rocketstudio.io import project_file
    return project_file.dumps(project_file.loads(json.dumps(doc)))


def make_generic(box, key: str, name: str, about: str) -> str:
    box.req("POST", "/v1/project/new", {"name": name})
    build_rocket(box, key)
    if key == "knsb":
        st, s = box.req("POST", "/v1/project/inputs", {"module": "solid", "inputs": knsb_motor()})
        assert st == 200, s
        j = box.job("/v1/project/solve", {"module": "solid"})
        assert j.get("state") == "done", j
    place_motor(box, key)
    deploy(box, key)
    environment(box, key)
    # the modules Run flight would create with their defaults (t15.solve), set now so the file holds the whole project
    missing = {m: {} for m in ("aero", "recovery", "flight") if box.sc.session.inputs_of(m) is None}
    if missing:
        box.sc.session.set_many(missing)
    from rocketstudio.io import project_file
    p = project_file.loads(document(box))
    p.project.description = about
    return project_file.dumps(p)


def make_valetudo() -> str:
    from rocketstudio.flight import rebuild
    from rocketstudio.io import project_file
    case = rebuild.load_case("V-FLT-03")
    p = rebuild.project(case, None)
    p.project.name = "Valetudo (Projeto Jupiter, 2019): a RocketPy validated flight"
    p.project.created_utc = CREATED
    ml = p.modules["motor_library"].inputs
    for k, mo in ml["motors"].items():
        mo.update(designation="Keron (Projeto Jupiter)", manufacturer="Projeto Jupiter", licence="free",
                  source="RocketPy repository v1.13.0 (MIT): validation/cases/V-FLT-03 keron_thrust_curve.csv")
    p.project.description = ("RocketPy's published validation flight Valetudo (Projeto Jupiter, LASC 2019), rebuilt in this app's model "
                             "(T15). Inputs from RocketPy's repository at v1.13.0, MIT licence: see Help > Validation, V-FLT-03.")
    return project_file.dumps(p)


INDEX = {
    "description": "v0.1 example projects (SH-09; T18). Inputs only: each solves when opened. Goldens in goldens/ are seeded once on the "
                   "laptop (tools/run_T18.py examples). Built by tools/t18/make_examples.py; never edited by hand.",
    "examples": [
        {"id": "l1-generic-h", "file": "l1-generic-h.rocketstudio", "level": "L1", "difficulty": "beginner", "tutorial": "tut-l1",
         "title": "L1 certification rocket (H motor)",
         "description": "A 54 mm cardboard-and-Blue-Tube rocket on the app's generic H motor, one parachute at apogee. The usual first "
                        "high-power flight: check stability, rail-exit speed and descent rate, then print the flight card.",
         "motor": "Generic H (38 mm, KNSB), solved by this app", "modules": ["design", "motor_library", "aero", "recovery", "flight"],
         "third_party": []},
        {"id": "l2-generic-j", "file": "l2-generic-j.rocketstudio", "level": "L2", "difficulty": "intermediate", "tutorial": "tut-l2",
         "title": "L2 certification rocket (J motor, dual deployment)",
         "description": "A 76 mm fibreglass rocket on the generic J motor: drogue at apogee, main at 200 m. Look at the descent rates, "
                        "the drift in wind and the certification check for L2.",
         "motor": "Generic J (56 mm, KNSB), solved by this app", "modules": ["design", "motor_library", "aero", "recovery", "flight"],
         "third_party": []},
        {"id": "l3-generic-m", "file": "l3-generic-m.rocketstudio", "level": "L3", "difficulty": "advanced", "tutorial": "tut-l3",
         "title": "L3 certification rocket (M motor, dual deployment)",
         "description": "A 152 mm fibreglass rocket on the generic M motor with a 98 mm mount: drogue at apogee, main at 300 m. Check "
                        "Max-Q, fin flutter margin and the landing spread before the L3 paperwork.",
         "motor": "Generic M (98 mm, KNSB), solved by this app", "modules": ["design", "motor_library", "aero", "recovery", "flight"],
         "third_party": []},
        {"id": "knsb-dual-deploy", "file": "knsb-dual-deploy.rocketstudio", "level": "L2", "difficulty": "intermediate",
         "tutorial": "tut-knsb", "title": "KNSB motor with dual deployment",
         "description": "Design a four-grain BATES KNSB motor on the Solid Motor page, put it in a 76 mm rocket and fly it with a drogue "
                        "at apogee and the main at 200 m. The motor, the rocket and the flight all come from this project.",
         "motor": "KNSB 54 mm, 4 BATES grains (this project's Solid Motor page)",
         "modules": ["solid", "design", "motor_library", "aero", "recovery", "flight"], "third_party": []},
        {"id": "rocketpy-valetudo", "file": "rocketpy-valetudo.rocketstudio", "level": "L3", "difficulty": "advanced", "tutorial": "tut-valetudo",
         "title": "A RocketPy validated flight: Valetudo (2019)",
         "description": "Projeto Jupiter's Valetudo rocket, one of RocketPy's published validation flights, rebuilt in this app's model and "
                        "flown through the whole pipeline. Compare the apogee with RocketPy's published 815 m on Help > Validation.",
         "motor": "Keron (Projeto Jupiter), thrust curve from RocketPy's repository",
         "modules": ["design", "motor_library", "aero", "environment", "recovery", "flight"],
         "third_party": [
             {"what": "thrust curve", "item": "keron_thrust_curve.csv (Projeto Jupiter's Keron motor)",
              "source": "RocketPy repository, docs/examples/valetudo_flight_sim.ipynb and data/, tag v1.13.0 (commit 9bd6ad3)",
              "licence": "MIT (RocketPy repository licence)", "citation": "Ceotto, G. H. et al., RocketPy: Six Degree-of-Freedom Rocket "
              "Trajectory Simulator, Journal of Aerospace Engineering 34(6), 2021; RocketPy flight examples, Valetudo"},
             {"what": "drag tables", "item": "Cd_PowerOff_RASAero.csv, Cd_PowerOn_RASAero.csv",
              "source": "RocketPy repository, tag v1.13.0 (commit 9bd6ad3)", "licence": "MIT (RocketPy repository licence)",
              "citation": "as above"},
             {"what": "geometry, masses, parachutes, launch", "item": "the notebook's rocket definition",
              "source": "RocketPy repository, tag v1.13.0 (commit 9bd6ad3)", "licence": "MIT (RocketPy repository licence)",
              "citation": "as above"}]},
    ],
}


def build() -> dict[str, str]:
    from t17_helpers import Box
    out = {}
    box = Box()
    try:
        out["l1-generic-h"] = make_generic(box, "l1", "L1 certification rocket (H motor)",
                                           "Example (SH-09): an L1 certification rocket on the app's generic H motor (ours, not a real product).")
        out["l2-generic-j"] = make_generic(box, "l2", "L2 certification rocket (J motor, dual deployment)",
                                           "Example (SH-09): an L2 rocket on the app's generic J motor, drogue at apogee and main at 200 m.")
        out["l3-generic-m"] = make_generic(box, "l3", "L3 certification rocket (M motor, dual deployment)",
                                           "Example (SH-09): an L3 rocket on the app's generic M motor, drogue at apogee and main at 300 m.")
        out["knsb-dual-deploy"] = make_generic(box, "knsb", "KNSB motor with dual deployment",
                                               "Example (SH-09): this project's own four-grain KNSB motor in a 76 mm dual-deployment rocket.")
    finally:
        box.stop()
    out["rocketpy-valetudo"] = make_valetudo()
    return out


def main(argv: list[str]) -> int:
    files = build()
    index = json.dumps(INDEX, indent=1, ensure_ascii=False) + "\n"
    # T20: later tasks' examples (hybrid, tools/t20/make_examples.py) keep their entries after T18's five
    try:
        mine = {x["id"] for x in INDEX["examples"]}
        later = [x for x in json.loads((EX / "index.json").read_text(encoding="utf-8")).get("examples") or [] if x.get("id") not in mine]
    except (OSError, ValueError):
        later = []
    if later:
        index = json.dumps(dict(INDEX, examples=list(INDEX["examples"]) + later), indent=1, ensure_ascii=False) + "\n"
    if "--check" in argv:
        bad = [k for k, t in files.items() if (EX / f"{k}.rocketstudio").read_text(encoding="utf-8") != t]
        if (EX / "index.json").read_text(encoding="utf-8") != index:
            bad.append("index.json")
        print("make_examples --check:", "OK" if not bad else f"differ: {bad}")
        return 1 if bad else 0
    EX.mkdir(exist_ok=True)
    for k, t in files.items():
        (EX / f"{k}.rocketstudio").write_text(t, encoding="utf-8", newline="\n")
    (EX / "index.json").write_text(index, encoding="utf-8", newline="\n")
    print(f"wrote {len(files)} examples and index.json to {EX}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
