"""Build T23's SH-09 example: a three-stage model rocket (FLT-05).

Our own design with three motors made up for it: round numbers, no product's curve, labelled so in the motor's source. The stages separate by
themselves, the upper motors light from the ejection charge of the stage below, the two dropped stages tumble down and the last stage comes
down on a parachute. The file holds inputs only (it solves when opened); the other tasks' examples and index entries are kept as they are.

Usage: python tools/t23/make_examples.py            (writes examples/three-stage-model.rocketstudio and its entry in examples/index.json)
       python tools/t23/make_examples.py --check    (exit 1 if the files on disk differ)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))
EX = ROOT / "examples"
CREATED = "2026-12-23T00:00:00.000Z"
ID, TITLE = "three-stage-model", "Three-stage model rocket"
ABOUT = ("A small cardboard rocket with three stages. Watch the event bar: each stage burns out, drops away and lights the next one; the dropped stages tumble "
         "down on their own (estimate) and the last stage lands on its parachute. Change a stage's ignition delay or separation in the Designer and fly it again.")
SOURCE = "Example motor made up for this project; not a real product"
SITE = {"elevation_m": 400.0, "latitude_deg": 39.5, "longitude_deg": -8.3}
WIND = [{"height_agl_m": 0, "speed_m_s": 1.5, "from_deg": 270}, {"height_agl_m": 300, "speed_m_s": 3.0, "from_deg": 260}, {"height_agl_m": 1000, "speed_m_s": 5.0, "from_deg": 250}]


def motor(name: str, points: list, propellant_g: float, case_g: float) -> dict:
    return {"designation": name, "manufacturer": "Example", "diameter_m": 0.018, "length_m": 0.07, "total_mass_kg": (propellant_g + case_g) / 1000.0,
            "propellant_mass_kg": propellant_g / 1000.0, "delays": "", "points": points, "origin": "user", "licence": "app", "source": SOURCE}


MOTORS = {"first": motor("EX-12", [[0.0, 0.0], [0.05, 18.0], [0.2, 13.0], [0.95, 11.0], [1.0, 0.0]], 14.0, 12.0),
          "middle": motor("EX-8", [[0.0, 0.0], [0.05, 12.0], [0.2, 8.5], [0.95, 7.5], [1.0, 0.0]], 9.5, 11.0),
          "top": motor("EX-6", [[0.0, 0.0], [0.05, 9.0], [0.2, 6.0], [1.15, 5.5], [1.2, 0.0]], 8.0, 11.0)}


def rocket() -> tuple[dict, dict]:
    """(design, motor configurations). Part ids are fixed, so that building it again gives the same file."""
    from rocketstudio.design import model
    from rocketstudio.design.materials import by_name
    comp, card, balsa = model.component, by_name("Cardboard, 0.689 g/cm3, bulk"), by_name("Balsa, bulk, 8 lb/ft3")
    mounts = {}

    def mount(key, name):
        t = comp("inner_tube", name, outer_radius_m=0.0095, length_m=0.07, thickness_m=0.0004, material=card, position={"method": "bottom", "offset": 0.0},
                 motor_mount={"overhang_m": 0.003, "ignition_event": "automatic", "ignition_delay_s": 0.0, "motors": {}})
        mounts[key] = t
        return t

    def fins(span, root):
        return comp("trapezoid_fins", "Fins", fin_count=4, root_chord_m=root, tip_chord_m=round(root * 0.6, 4), sweep_m=round(root * 0.5, 4), span_m=span,
                    thickness_m=0.0016, material=balsa, position={"method": "bottom", "offset": 0.0})

    def tube(name, length, inside):
        return comp("body_tube", name, inside, outer_radius_m=0.0125, length_m=length, thickness_m=0.0005, material=card)

    def button(name, method, offset):
        return comp("rail_button", name, position={"method": method, "offset": offset})
    # fins and tube are sized so that each stack is stable on its own (1.0 to 3.0 calibers, the app's limits) from the moment its motor lights:
    # static margins 1.45, 1.36 and 1.44 at ignition, 2.17, 1.94 and 2.16 at burnout (Mach 0.3)
    upper = tube("Upper tube", 0.30, [
        mount("top", "Third motor tube"), fins(0.040, 0.050),
        comp("mass_component", "Shock cord and wadding", mass_kg=0.004, packed_length_m=0.03, packed_radius_m=0.009, position={"method": "top", "offset": 0.04}),
        comp("parachute", "Parachute", diameter_m=0.35, cd=0.8, cd_auto=False, position={"method": "top", "offset": 0.08},
             deploy={"event": "apogee", "altitude_m": 100.0, "delay_s": 0.5})])
    sep = {"event": "upperignition", "delay_s": 0.0}
    stages = [comp("stage", "Third stage", [comp("nose_cone", "Nose cone", length_m=0.075, aft_radius_m=0.0125, shape="ogive", thickness_m=0.002, material=balsa), upper]),
              comp("stage", "Second stage", [tube("Second stage tube", 0.075, [mount("middle", "Second motor tube"), fins(0.048, 0.055)])], separation=sep),
              comp("stage", "First stage", [tube("First stage tube", 0.075, [mount("first", "First motor tube"), fins(0.065, 0.062),
                                                                             button("Rail button, upper", "top", 0.01), button("Rail button, lower", "bottom", -0.01)])],
                   separation=sep)]
    r = comp("rocket", TITLE, stages)
    fixed = {}
    for n, (c, _) in enumerate(list(model.walk(r))):
        fixed[c["id"]] = c["id"] = f"3s-{n:02d}"
    d = model.normalize_design({"schema": model.SCHEMA, "rocket": r, "configurations": [], "source": {"kind": "new"}})
    names = {"first": "First stage", "middle": "Second stage", "top": "Third stage"}
    conf = [{"name": names[k], "mounts": [{"motor": f"example:{k}", "count": 1, "ejection_delay": 5.0 if k == "top" else 0.0, "ignition_delay_s": 0.0, "name": fixed[mounts[k]["id"]]}]}
            for k in ("first", "middle", "top")]
    return d, {"motors": {f"example:{k}": m for k, m in MOTORS.items()}, "configurations": [{"id": "default", "name": "EX-12, EX-8, EX-6", "stages": conf}], "active": "default"}


def build() -> str:
    from rocketstudio.core.modules import Registry
    from rocketstudio.core import schema
    from rocketstudio.io import project_file
    d, ml = rocket()
    p = schema.new_project(TITLE)
    p.project.created_utc, p.project.description = CREATED, ABOUT
    mods = {"design": d, "motor_library": ml, "aero": {}, "environment": {"site": SITE, "rail": {"length_m": 1.2, "inclination_deg": 88.0, "heading_deg": 270.0}, "wind": {"levels": WIND}},
            "recovery": {}, "flight": {"failure": {"enabled": False}}}
    p.modules = {m: schema.ModuleData(inputs=mods[m]) for m in sorted(mods, key=Registry.default().sort_key)}
    return project_file.dumps(p)


def entry() -> dict:
    return {"id": ID, "file": f"{ID}.rocketstudio", "level": "model rocket", "difficulty": "intermediate", "tutorial": "tut-three-stage", "title": TITLE, "description": ABOUT,
            "motor": "Three example motors made up for this project", "modules": ["design", "motor_library", "aero", "recovery", "flight"], "third_party": [], "own_data": True, "task": "T23"}


def index_text() -> str:
    ix = json.loads((EX / "index.json").read_text(encoding="utf-8"))
    old = ix.get("examples") or []
    at = next((i for i, x in enumerate(old) if x.get("id") == ID), len(old))                 # its own place: T27's entries come after it
    ix["examples"] = old[:at] + [entry()] + [x for x in old[at:] if x.get("id") != ID]
    return json.dumps(ix, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    text, index, f = build(), index_text(), EX / f"{ID}.rocketstudio"
    if "--check" in argv:
        bad = [n for n, p, t in ((ID, f, text), ("index.json", EX / "index.json", index)) if not p.is_file() or p.read_text(encoding="utf-8") != t]
        print("t23 make_examples --check:", "OK" if not bad else f"differ: {bad}")
        return 1 if bad else 0
    f.write_text(text, encoding="utf-8", newline="\n")
    (EX / "index.json").write_text(index, encoding="utf-8", newline="\n")
    print(f"wrote {f.name} and its index entry")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
