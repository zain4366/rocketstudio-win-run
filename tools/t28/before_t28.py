"""verify_T28 Z1: what projects and engines gave before T28, as one hash each, so a change of any bit shows: solved solid motors, hybrid motors, liquid engines and nozzles, and for the ten examples the
input hashes of every module and the bytes a save writes.

`python tools/t28/before_t28.py write <commit>` takes that commit's engine (git archive, in a temporary folder) and stores its hashes in tools/t28/before.json. The measurement (tools/t28/parts.py)
hashes the same things again with today's code. The last bits of a sine differ between systems, so on another system than the one of before.json the old commit's hashes are taken there again, from the
repository's history or, where there is none (the public test repository), from the archive named in $ROCKET_BEFORE_ENGINE. Same method as tools/t27/before_t27.py."""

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
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model", "hybrid-n2o-htpb-blowdown", "hybrid-gox-htpb-regulated",
            "liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class")
SMALL = {"map_size": 256, "web_steps": 200}
FEEDS = ("constant", "n2o_blowdown", "gox_regulated", "n2o_pressurant")
ENGINES = ("pressure_fed", "gas_generator", "expander", "storable")
PARTS = ("engine/rocketstudio", "examples", "shared", "data")


def digest(value) -> str:
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def results() -> dict[str, dict[str, str]]:
    """Solved values and warnings. How long a solve took is not a result."""
    from rocketstudio.hybrid import golden
    from rocketstudio.hybrid import module as hybrid
    from rocketstudio.liquid import module as liquid
    from rocketstudio.nozzle import module as nozzle
    from rocketstudio.solid import checks
    from rocketstudio.solid import module as solid
    out, motor, engine = {}, None, None
    for name, m in checks.demo_motors().items():
        r = solid.solve(solid.SolidInputs.model_validate(copy.deepcopy(m)), {}, dict(SMALL), None)
        motor = motor or r.values
        out[f"solid: {name}"] = {"result": digest([r.values, r.warnings])}
    for feed in FEEDS:
        v, w, _ = hybrid.run_simulate(golden.demo_motor(feed), {}, None)
        v["solver"].pop("seconds")
        out[f"hybrid: {feed}"] = {"result": digest([v, w])}
    for name in ENGINES:
        r = liquid.solve(liquid.LiquidInputs.model_validate(liquid.default_inputs(name)), {}, {}, None)
        r.values["solver"].pop("seconds")
        engine = engine or r.values
        out[f"liquid: {name}"] = {"result": digest([r.values, r.warnings])}
    own = {"engine": {"source": None}, "geometry": {"throat_diameter_m": 0.02, "exit_diameter_m": 0.06, "half_angle_rad": 0.2618}, "gas": {"gamma": 1.2, "cstar_m_s": 1500.0, "pc_Pa": 4e6}}
    for contour in ("conical", "bell", "tic", "moc"):
        for name, inputs in (("solid motor", {}), ("liquid engine", {"engine": {"source": "liquid"}}), ("own geometry", own)):
            r = nozzle.solve(nozzle.NozzleInputs.model_validate({**copy.deepcopy(inputs), "contour": {"type": contour}}), {"solid": motor, "liquid": engine}, {}, None)
            out[f"nozzle: {contour}, {name}"] = {"result": digest([r.values, r.warnings])}
    return out


def hashes() -> dict[str, dict[str, str]]:
    from rocketstudio.core import state
    from rocketstudio.io import project_file
    out = results()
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
        tool = Path(tmp) / "tools" / "t28" / "before_t28.py"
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
        sys.exit("usage: before_t28.py write <commit> | print")
