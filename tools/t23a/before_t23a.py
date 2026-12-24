"""verify_T23a Z1: what the examples give without any of T23a's additions, as one hash each, so a change of any bit shows: the input hashes of every
module, the bytes a save writes, and the 3-DOF flight.

`python tools/t23a/before_t23a.py write <commit>` takes that commit's engine (git archive, in a temporary folder) and stores its hashes in
tools/t23a/before.json. The measurement (tools/t23a/parts.py) hashes the same things again with today's code. The last bits of a sine differ between
systems, so on another system than the one of before.json the old commit's hashes are taken there again, where the repository's history is at hand."""

from __future__ import annotations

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


def digest(value) -> str:
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def hashes(name: str) -> dict[str, str]:
    from rocketstudio.core import pipeline, state
    from rocketstudio.flight import environment, module as fm
    from rocketstudio.io import project_file
    p = project_file.load(ROOT / "examples" / f"{name}.rocketstudio")
    out = {"file": digest(project_file.dumps(p).encode("utf-8")), "input_hash": digest({m: state.own_hash(p, m) for m in sorted(p.modules)})}
    for m in ("aero", "motor_library") + (("environment",) if "environment" in p.modules else ()):
        pipeline.solve(p, m, use_cache=False)
    env = p.results["environment"].values if "environment" in p.results else environment.resolve({})
    raw = p.modules["flight"].inputs if "flight" in p.modules else {}
    r = fm.run_3dof(p.results["design"].values["design"], p.results["motor_library"].values, p.results["aero"].values, env, fm.FlightInputs.model_validate(raw), keep=False)
    out["flight_3dof"] = digest(r)
    return out


def system() -> str:
    return f"{platform.system()} {platform.machine()}"


def of_commit(commit: str) -> dict:
    """The same hashes from another commit's engine, in a process of its own."""
    full = subprocess.run(["git", "rev-parse", commit], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    raw = subprocess.run(["git", "archive", full, "engine/rocketstudio", "examples", "shared", "data"], cwd=ROOT, capture_output=True, check=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            tar.extractall(tmp, filter="data")
        tool = Path(tmp) / "tools" / "t23a" / "before_t23a.py"
        tool.parent.mkdir(parents=True)
        tool.write_bytes(Path(__file__).read_bytes())
        p = subprocess.run([sys.executable, str(tool), "print"], capture_output=True, text=True, cwd=tmp, env={**os.environ, "PYTHONPATH": str(Path(tmp) / "engine")})
        if p.returncode:
            raise RuntimeError(p.stderr[-800:])
    return {"commit": full, "system": system(), "cases": json.loads(p.stdout.strip().splitlines()[-1])}


if __name__ == "__main__":
    if sys.argv[1:] == ["print"]:
        print(json.dumps({n: hashes(n) for n in EXAMPLES}))
    elif len(sys.argv) == 3 and sys.argv[1] == "write":
        FILE.write_text(json.dumps(of_commit(sys.argv[2]), indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(FILE)
    else:
        sys.exit("usage: before_t23a.py write <commit> | print")
