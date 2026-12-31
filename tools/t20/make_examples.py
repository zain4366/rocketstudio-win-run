"""Build the SH-09 hybrid example projects (T20): an N2O blowdown / HTPB motor and a regulated GOX / HTPB motor.

Our own designs: T19's demo motors (rocketstudio.hybrid.golden.demo_motor) with hardware masses and a name. The only published
data they use is what the app ships and cites: the regression law (data/regression_laws.json, Zilliac and Karabeyoglu 2006,
Table 2) and the N2O properties (CoolProp, Lemmon and Span 2006); index.json names both. Nothing is copied from anyone's motor.
The files hold inputs only (they solve when opened); T18's five examples and their index entries are kept as they are.

Usage: python tools/t20/make_examples.py            (writes examples/hybrid-*.rocketstudio and their entries in examples/index.json)
       python tools/t20/make_examples.py --check    (exit 1 if the files on disk differ)
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))
EX = ROOT / "examples"
CREATED = "2026-11-27T00:00:00.000Z"
LAW_SOURCE = ("Zilliac, G. and Karabeyoglu, M. A., 'Hybrid rocket fuel regression rate data and modeling', AIAA 2006-4504, Table 2 "
              "(law ZK06-02, GOX/HTPB), as shipped in data/regression_laws.json (V-HYB-06)")
N2O_SOURCE = ("N2O properties: CoolProp 8.0.0 (Lemmon, E. W. and Span, R., J. Chem. Eng. Data 51(3), 785-850, 2006), checked against "
              "the NIST Chemistry WebBook (V-HYB-03)")
THERMO = {"N2O/HTPB": {"propellants": {"fuel": [{"name": "HTPB", "fraction": 1.0, "T_K": 298.15}],
                                       "oxidizer": [{"name": "N2O", "fraction": 1.0, "T_K": 298.15}]}, "of": 6.0, "pc_Pa": 3e6, "eps": 5.0},
          "GOX/HTPB": {"propellants": {"fuel": [{"name": "HTPB", "fraction": 1.0, "T_K": 298.15}],
                                       "oxidizer": [{"name": "O2", "fraction": 1.0, "T_K": 298.15}]}, "of": 2.2, "pc_Pa": 3e6, "eps": 5.0}}

EXAMPLES = [
    {"id": "hybrid-n2o-htpb-blowdown", "feed": "n2o_blowdown", "pair": "N2O/HTPB",
     "title": "N2O blowdown hybrid (HTPB grain)",
     "description": ("A self-pressurising nitrous oxide tank feeding a 90 mm HTPB grain through a 12-hole injector (Dyer model, SPI and "
                     "HEM beside it). Watch the tank pressure fall, the liquid run out and the vapour phase that follows, the O/F shift "
                     "and the N2O hazard flags. The library has no N2O/HTPB regression law yet: the app uses a GOX/HTPB law and says so "
                     "(ESTIMATE)."),
     "hardware": {"dry_mass_kg": 6.5, "outer_diameter_m": 0.11, "length_m": 1.6, "designation": "", "manufacturer": ""}},
    {"id": "hybrid-gox-htpb-regulated", "feed": "gox_regulated", "pair": "GOX/HTPB",
     "title": "Regulated GOX hybrid (HTPB grain)",
     "description": ("Gaseous oxygen from a 20 L bottle through a regulator at 6 MPa into a 90 mm HTPB grain: the classic lab hybrid. "
                     "The regression law was measured with GOX on HTPB, so the regression result is checked against its tested flux "
                     "range (OUTSIDE VALIDATED RANGE if the run leaves it)."),
     "hardware": {"dry_mass_kg": 9.0, "outer_diameter_m": 0.12, "length_m": 1.4, "designation": "", "manufacturer": ""}},
]


def build() -> dict[str, str]:
    from rocketstudio.core import schema
    from rocketstudio.hybrid import golden
    from rocketstudio.hybrid.module import HybridInputs
    from rocketstudio.io import project_file
    out = {}
    for x in EXAMPLES:
        d = golden.demo_motor(x["feed"])
        d["hardware"] = dict(x["hardware"])
        HybridInputs.model_validate(d)
        p = schema.new_project(x["title"])
        p.project.created_utc = CREATED
        p.project.description = x["description"]
        p.modules["thermo"] = schema.ModuleData(inputs=copy.deepcopy(THERMO[x["pair"]]))
        p.modules["hybrid"] = schema.ModuleData(inputs=d)
        out[x["id"]] = project_file.dumps(p)
    return out


TUTORIAL = {"hybrid-n2o-htpb-blowdown": "tut-hybrid-blowdown", "hybrid-gox-htpb-regulated": "tut-hybrid-gox"}               # written in T32 (HLP-03)


def entries() -> list[dict]:
    return [{"id": x["id"], "file": f"{x['id']}.rocketstudio", "level": "motor only", "difficulty": "intermediate", "tutorial": TUTORIAL[x["id"]],
             "title": x["title"], "description": x["description"], "motor": f"{x['pair']} hybrid, solved by this app",
             "modules": ["thermo", "hybrid"], "third_party": [], "feed": x["feed"], "own_data": True, "task": "T20",
             "sources": [LAW_SOURCE] + ([N2O_SOURCE] if x["feed"].startswith("n2o") else [])} for x in EXAMPLES]


def index_text() -> str:
    ix = json.loads((EX / "index.json").read_text(encoding="utf-8"))
    old, ours = ix.get("examples") or [], {x["id"] for x in EXAMPLES}
    at = next((i for i, x in enumerate(old) if x.get("id") in ours), len(old))               # their own place: later tasks' entries come after them
    ix["examples"] = [x for x in old[:at] if x.get("id") not in ours] + entries() + [x for x in old[at:] if x.get("id") not in ours]
    return json.dumps(ix, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    files = build()
    index = index_text()
    if "--check" in argv:
        bad = [k for k, t in files.items() if not (EX / f"{k}.rocketstudio").is_file() or (EX / f"{k}.rocketstudio").read_text(encoding="utf-8") != t]
        if (EX / "index.json").read_text(encoding="utf-8") != index:
            bad.append("index.json")
        print("t20 make_examples --check:", "OK" if not bad else f"differ: {bad}")
        return 1 if bad else 0
    for k, t in files.items():
        (EX / f"{k}.rocketstudio").write_text(t, encoding="utf-8", newline="\n")
    (EX / "index.json").write_text(index, encoding="utf-8", newline="\n")
    print(f"wrote {len(files)} hybrid examples and their index entries to {EX}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
