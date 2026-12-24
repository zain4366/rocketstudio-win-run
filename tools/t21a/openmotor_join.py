"""Our side of the openMotor cross-check (verify_T21a O1): the five .ric motors that tools/t8/openmotor_run.py ran in openMotor, solved here like
with like, as T8 and T21 do. openMotor has one propellant per motor; the check shows that motors read from its files still agree with it.
openMotor is GPL: it is run from its own checkout during development and nothing of it is in the app or in this repository."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "engine"))
RIC = ROOT / "engine" / "tests" / "data" / "ric"
REL = {"pc_max": "pc_max_Pa", "it": "it_Ns", "burn_time": "burn_time_s", "propellant_mass": "propellant_mass_kg"}      # as verify_T21a O1 names them
METHOD = ("divergence 0 in both, openMotor's fixed thrust factors as our nozzle efficiency, classic quasi-steady, openMotor's burnout threshold, map size and "
          "erosion coefficient from the file")


def join(raw: dict) -> dict:
    from rocketstudio.solid import checks, ric
    motors = []
    for om in raw["motors"]:
        r = ric.read((RIC / om["file"]).read_bytes(), om["file"])
        inp = r["inputs"]
        inp["nozzle"].update(half_angle_rad=0.0, efficiency=om["factors"]["delivered_factor"])
        settings = dict(r["settings"], transients=False)
        n = checks.solve(inp, settings).values["nominal"]
        ours = {"pc_max_Pa": n["pc_max_Pa"], "it_Ns": n["total_impulse_Ns"], "burn_time_s": n["burn_time_s"], "propellant_mass_kg": n["propellant_mass_kg"]}
        motors.append({"file": om["file"], "ours": ours, "openmotor": {k: om[k] for k in ours}, "rel": {name: ours[k] / om[k] - 1.0 for name, k in REL.items()}, "openmotor_errors": om["errors"], "settings": settings})
    return {"openmotor_commit": raw["openmotor_commit"], "openmotor_python": raw.get("python"), "method": METHOD, "motors": motors}
