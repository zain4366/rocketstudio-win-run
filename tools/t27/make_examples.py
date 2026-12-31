"""Build the SH-09 liquid engine example projects (T27): an oxygen/kerosene engine fed by pressure, and an engine of the class of the Apollo lunar module's ascent engine.

The first is our own design. The second takes thrust, chamber pressure, mixture ratio, area ratio, propellants and helium pressure from NASA's published numbers (validation case V-LIQ-01, whose source.md
lists the documents); lines, valves, injector pattern and burn time are ours. What the engine delivers is worked out by the app, not entered. Both hold a nozzle that starts as the engine's own.
The files hold inputs only (they solve when opened); the examples of earlier tasks and their index entries are kept as they are.

Usage: python tools/t27/make_examples.py            (writes examples/liquid-*.rocketstudio and their entries in examples/index.json)
       python tools/t27/make_examples.py --check    (exit 1 if the files on disk differ)
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))
EX = ROOT / "examples"
CREATED = "2026-12-30T00:00:00.000Z"
SP125 = "Injector, chamber length and efficiencies the app takes when nothing is entered: D. K. Huzel and D. H. Huang, Design of Liquid Propellant Rocket Engines, NASA SP-125, 1967"
LM = ["NASA Manned Spacecraft Center, Apollo Operations Handbook / LM-9 systems, Main Propulsion, MP-1 to MP-22 (thrust, chamber pressure, mixture ratio, area ratio, helium pressure)",
      "Apollo 16 Mission Report, Supplement 3: Ascent Propulsion System Final Flight Evaluation, MSC-07230 suppl. 3 (NASA NTRS 19740024141)",
      "C. E. Humphries and R. E. Taylor, Apollo Experience Report: Ascent Propulsion System, NASA TN D-7082, 1973 (NTRS 19730010173)"]
LBF, PSI = 4.4482216152605, 6894.757293168

EXAMPLES = [
    {"id": "liquid-lox-rp1-pressure-fed", "tutorial": "tut-liquid-lox-rp1", "difficulty": "intermediate", "motor": "LOX/RP-1 engine, solved by this app",
     "title": "Oxygen and kerosene engine, pressure-fed (5 kN)",
     "description": ("A small engine for the ground: liquid oxygen and kerosene pushed out of their tanks by helium, 5 kN in vacuum, a 15 degree cone that flows full at sea level. Follow the pressure from tank to chamber on "
                     "the Feed tab, change the target and watch the drawing, then save the nozzle as STEP. Our own design, sized with the app's default efficiencies (ESTIMATE); no strength or heat design stands behind it."),
     "sources": [SP125],
     "inputs": {"propellant": {"oxidizer": "LOX", "fuel": "RP-1"}, "operating": {"pc_Pa": 2.4e6, "of": 2.2, "eps": 4.0, "ambient_p_Pa": 101325.0}, "target": {"kind": "vacuum_thrust", "value": 5000.0},
                "chamber": {"nozzle": "conical"}, "injector": {"element": "doublet"},
                "feed": {"kind": "pressure_fed", "oxidizer": {"line_diameter_m": 0.018, "line_length_m": 1.2, "fittings_k": 2.0, "valve_id": "bv-3/4"}, "fuel": {"line_diameter_m": 0.012, "line_length_m": 0.6, "fittings_k": 2.0, "valve_id": "bv-1/2"}},
                "tanks": {"burn_time_s": 10.0}, "pressurant": {"mode": "regulated", "gas": "helium"}, "cooling": {"kind": "ablative"}}},
    {"id": "liquid-lm-ascent-class", "tutorial": "tut-liquid-lm", "difficulty": "advanced", "motor": "N2O4/Aerozine-50 engine, solved by this app",
     "title": "Lunar module ascent engine class",
     "description": ("The class of engine that brought Apollo's crews off the Moon: nitrogen tetroxide and Aerozine-50, 3,500 lb of thrust, 120 psia, area ratio 45.6, fed by helium. Only NASA's design point is entered; the app's own "
                     "estimate of impulse, flows, throat and exit can be compared with the published ones (V-LIQ-01: each within 3 %). Lines, valves, injector pattern and burn time are ours, not NASA's."),
     "sources": [*LM, SP125],
     "inputs": {"propellant": {"oxidizer": "NTO", "fuel": "Aerozine-50"}, "operating": {"pc_Pa": round(120.0 * PSI, 1), "of": 1.6, "eps": 45.6, "ambient_p_Pa": 0.0}, "target": {"kind": "vacuum_thrust", "value": round(3500.0 * LBF, 1)},
                "chamber": {"nozzle": "bell"}, "injector": {"element": "doublet"},
                "feed": {"kind": "pressure_fed", "oxidizer": {"line_diameter_m": 0.05, "line_length_m": 1.5, "fittings_k": 3.0, "valve_id": "bv-2"}, "fuel": {"line_diameter_m": 0.05, "line_length_m": 1.5, "fittings_k": 3.0, "valve_id": "bv-2"}},
                "tanks": {"burn_time_s": 448.0, "shape": "sphere"}, "pressurant": {"mode": "regulated", "gas": "helium", "bottle_Pa": round(3050.0 * PSI, -2)}, "cooling": {"kind": "ablative"}}},
]


def build() -> dict[str, str]:
    from rocketstudio.api.t9 import _for_engine
    from rocketstudio.core import schema
    from rocketstudio.io import project_file
    from rocketstudio.liquid.module import LiquidInputs
    from rocketstudio.nozzle.module import NozzleInputs
    out = {}
    for x in EXAMPLES:
        d = LiquidInputs.model_validate(x["inputs"]).model_dump(mode="json", exclude_none=True)
        p = schema.new_project(x["title"])
        p.project.created_utc = CREATED
        p.project.description = x["description"]
        p.modules["liquid"] = schema.ModuleData(inputs=d)
        p.modules["nozzle"] = schema.ModuleData(inputs=NozzleInputs.model_validate(_for_engine(d)).model_dump(mode="json"))
        out[x["id"]] = project_file.dumps(p)
    return out


def _corners(x: list[float], r: list[float], off: float) -> list[int]:
    """The points a line needs to stay within `off` of all of them (Douglas and Peucker)."""
    keep, todo = {0, len(x) - 1}, [(0, len(x) - 1)]
    while todo:
        a, b = todo.pop()
        dx, dr = x[b] - x[a], r[b] - r[a]
        far, i = max(((round(abs(dr * (x[k] - x[a]) - dx * (r[k] - r[a])) / math.hypot(dx, dr) / off, 6), -k) for k in range(a + 1, b)), default=(0.0, 0))
        i = -i                                                    # of two points equally far off the first one, whatever a computer's last digit says
        if far > 1.0:
            keep.add(i)
            todo += [(a, i), (i, b)]
    return sorted(keep)


def picture(inputs: dict) -> dict:
    """The engine's section for Home's card: an engine cannot be drawn from its inputs alone, so the drawing is made here, once. A card is small: only the
    points of the wall that move its line by more than a thousandth of the engine's length, 4 digits."""
    from rocketstudio.liquid import engine, module
    from rocketstudio.reports import pictures
    v = engine.solve(module.plain(module.LiquidInputs.model_validate(inputs)))
    c = v["contour"]
    keep = _corners(c["x_m"], c["r_m"], 1e-3 * (c["x_m"][-1] - c["x_m"][0]))
    pic = pictures.liquid({**v, "contour": {**c, "x_m": [c["x_m"][i] for i in keep], "r_m": [c["r_m"][i] for i in keep]}})

    def short(x):
        return float(f"{x:.4g}") if isinstance(x, float) else {k: short(y) for k, y in x.items()} if isinstance(x, dict) else [short(y) for y in x] if isinstance(x, (list, tuple)) else x
    return short(pic)


def entries() -> list[dict]:
    return [{"id": x["id"], "file": f"{x['id']}.rocketstudio", "level": "motor only", "difficulty": x["difficulty"], "tutorial": x["tutorial"], "title": x["title"], "description": x["description"], "motor": x["motor"],
             "modules": ["liquid", "nozzle"], "third_party": [], "own_data": True, "task": "T27", "sources": x["sources"], "drawing": picture(x["inputs"])} for x in EXAMPLES]


def index_text() -> str:
    ix = json.loads((EX / "index.json").read_text(encoding="utf-8"))
    ours = {x["id"] for x in EXAMPLES}
    ix["examples"] = [x for x in ix.get("examples") or [] if x.get("id") not in ours] + entries()
    return json.dumps(ix, indent=1, ensure_ascii=False) + "\n"                     # as the scripts of T18, T20 and T23 write it


def main(argv: list[str]) -> int:
    files, index = build(), index_text()
    if "--check" in argv:
        bad = [k for k, t in files.items() if not (EX / f"{k}.rocketstudio").is_file() or (EX / f"{k}.rocketstudio").read_text(encoding="utf-8") != t]
        if (EX / "index.json").read_text(encoding="utf-8") != index:
            bad.append("index.json")
        print("t27 make_examples --check:", "OK" if not bad else f"differ: {bad}")
        return 1 if bad else 0
    for k, t in files.items():
        (EX / f"{k}.rocketstudio").write_text(t, encoding="utf-8", newline="\n")
    (EX / "index.json").write_text(index, encoding="utf-8", newline="\n")
    print(f"wrote {len(files)} liquid engine examples and their index entries")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
