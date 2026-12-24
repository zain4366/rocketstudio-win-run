"""verify_T21a Z1: what motors and projects give without any of T21a's additions, as one hash each, so a change of any bit shows: the solved values of
the solid motors (reference motors, grain shapes, imported .ric files, throat erosion, sizing), the input hashes of every module and the bytes a save
writes.

`python tools/t21a/before_t21a.py write <commit>` takes that commit's engine (git archive, in a temporary folder) and stores its hashes in
tools/t21a/before.json. The measurement (tools/t21a/parts.py) hashes the same things again with today's code. The last bits of a sine differ between
systems, so on another system than the one of before.json the old commit's hashes are taken there again, from the repository's history or, where there is
none (the public test repository), from the archive named in $ROCKET_BEFORE_ENGINE.

T21a adds one block to a motor's result (NEW_KEYS). It is left out of the hash; everything that was there before is in it."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import platform
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "engine"))
FILE = Path(__file__).with_name("before.json")
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
RIC = ("bates_knsb.ric", "finocyl_apcp.ric", "moon_apcp.ric", "star_apcp.ric", "bates_knsb_erosion.ric")
NEW_KEYS = ("by_segment",)
SMALL = {"map_size": 256, "web_steps": 200}
PARTS = ("engine/rocketstudio", "engine/tests/data/ric", "examples", "shared", "data")


def digest(value) -> str:
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def motors() -> dict[str, tuple[dict, dict]]:
    """name -> (inputs of the solid module, solver settings). Reference values only: no thermochemistry program is needed."""
    from rocketstudio.solid import checks, ric
    out = {}
    for name, m in checks.demo_motors().items():
        out[name] = (m, dict(SMALL))
        out[f"{name}, classic"] = (m, dict(SMALL, transients=False))
    base = checks.demo_motors()["BATES x3"]
    for model, rate in (("pressure", 1e-10), ("constant", 2e-4)):
        m = copy.deepcopy(base)
        m["nozzle"]["throat_erosion"] = {"material": "graphite", "model": model, "rate": rate, "source": "a test value"}
        out[f"BATES x3, throat erosion ({model})"] = (m, dict(SMALL))
    m = copy.deepcopy(base)
    m["propellant"] = checks.demo_propellant(viscosity=7e-5)
    m["case"] = {"inner_diameter_m": 0.076, "wall_thickness_m": 0.003, "material": "6061-T6", "yield_strength_Pa": 276e6, "ultimate_strength_Pa": 310e6}
    out["BATES x3, erosive screening and case"] = (m, dict(SMALL))
    m = {k: copy.deepcopy(base[k]) for k in ("propellant",)}
    m.update(mode="sizing", sizing={"total_impulse_Ns": 1500.0, "burn_time_s": 2.0, "max_pc_Pa": 6.0e6, "grain_od_m": 0.07})
    out["sizing"] = (m, dict(SMALL))
    for f in RIC:
        r = ric.read((ROOT / "engine" / "tests" / "data" / "ric" / f).read_bytes(), f)
        out[f] = (r["inputs"], dict(r.get("settings") or {}, **SMALL))
    return out


def hashes() -> dict[str, dict[str, str]]:
    from rocketstudio.core import state
    from rocketstudio.io import project_file
    from rocketstudio.solid import module
    out: dict[str, dict[str, str]] = {}
    for name, (inputs, settings) in motors().items():
        inp = module.SolidInputs.model_validate(copy.deepcopy(inputs))
        r = module.solve(inp, {}, settings, None)
        values = {k: v for k, v in r.values.items() if k not in NEW_KEYS}
        out[name] = {"solid": digest([values, r.warnings]), "inputs": digest(inp.model_dump(mode="json"))}
    for name in EXAMPLES:
        p = project_file.load(ROOT / "examples" / f"{name}.rocketstudio")
        out[name] = {"file": digest(project_file.dumps(p).encode("utf-8")), "input_hash": digest({m: state.own_hash(p, m) for m in sorted(p.modules)})}
    return out


def system() -> str:
    return f"{platform.system()} {platform.machine()}"


def of_commit(commit: str) -> dict:
    """The same hashes from another commit's engine, in a process of its own."""
    if given := os.environ.get("ROCKET_BEFORE_ENGINE"):
        raw, full = Path(given).read_bytes(), Path(given).with_suffix(".commit").read_text(encoding="utf-8").strip()
        if full != commit:
            raise RuntimeError(f"{given} is commit {full}, not {commit}")
    else:
        full = subprocess.run(["git", "rev-parse", commit], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        raw = subprocess.run(["git", "archive", full, *PARTS], cwd=ROOT, capture_output=True, check=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            tar.extractall(tmp, filter="data")
        tool = Path(tmp) / "tools" / "t21a" / "before_t21a.py"
        tool.parent.mkdir(parents=True)
        tool.write_bytes(Path(__file__).read_bytes())
        p = subprocess.run([sys.executable, str(tool), "print"], capture_output=True, text=True, cwd=tmp, env={**os.environ, "PYTHONPATH": str(Path(tmp) / "engine")})
        if p.returncode:
            raise RuntimeError(p.stderr[-800:])
    return {"commit": full, "system": system(), "cases": json.loads(p.stdout.strip().splitlines()[-1])}


if __name__ == "__main__":
    if sys.argv[1:] == ["print"]:
        print(json.dumps(hashes()))
    elif len(sys.argv) == 3 and sys.argv[1] == "write":
        FILE.write_text(json.dumps(of_commit(sys.argv[2]), indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(FILE)
    else:
        sys.exit("usage: before_t21a.py write <commit> | print")
