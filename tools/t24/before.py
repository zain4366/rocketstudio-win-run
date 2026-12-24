"""verify_T24 Z1: the examples' mass, live numbers, 2-D scene and stale hash, as one hash each, so a change of any bit shows.

`python tools/t24/before.py write <commit>` takes that commit's engine (git archive, in a temporary folder) and stores its hashes in
tools/t24/before.json; the commit is the code T24 started from (T19 to T23). The measurement (tools/t24/parts.py) hashes the same things again
with today's code. Timings are left out: they are not a result. The last bits of a sine differ between systems, so on another system than the
one of before.json the measurement takes the old commit's hashes there again, where the repository's history is at hand."""

from __future__ import annotations

import hashlib
import io
import json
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
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=True, default=str).encode()).hexdigest()


def load(name: str):
    """(project, the design as the solvers read it, the motor configurations solved)."""
    from rocketstudio.design import inputs, mounts
    from rocketstudio.io import project_file
    p = project_file.load(ROOT / "examples" / f"{name}.rocketstudio")
    raw = p.modules["design"].inputs
    raw = raw if isinstance(raw, dict) else raw.model_dump(mode="json")
    ml = p.modules.get("motor_library")
    mi = None if ml is None else (ml.inputs if isinstance(ml.inputs, dict) else ml.inputs.model_dump(mode="json"))
    solid = None
    if "solid" in p.modules:                       # the example's own motor: its result comes from the project's solver, uncached
        from rocketstudio.core import pipeline
        pipeline.solve(p, "solid", use_cache=False)
        solid = p.results["solid"].values
    vals = mounts.solved_configurations(mi, solid) if mi and mi.get("configurations") else None
    return p, inputs.validate(raw), vals


def hashes(name: str) -> dict[str, str]:
    from rocketstudio.core import state
    from rocketstudio.design import live, massprops, model, mounts, scene
    proj, design, ml = load(name)
    motors = mounts.link(design, ml)["motors"] or None
    lv = {k: v for k, v in live.compute(model.clone(design), ml).items() if k != "timing_ms"}
    return {"mass": digest(massprops.compute(model.clone(design), motors)), "live": digest(lv),
            "scene": digest(scene.build(model.clone(design), motors)), "input_hash": state.own_hash(proj, "design")}


def system() -> str:
    return f"{platform.system()} {platform.machine()}"


def of_commit(commit: str) -> dict[str, dict[str, str]]:
    """The hashes with the engine of `commit`, computed on this computer."""
    tar = subprocess.run(["git", "archive", commit, "engine/rocketstudio", "examples", "data", "shared", "validation"], cwd=ROOT, capture_output=True, check=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(tar)) as t:
            t.extractall(tmp, filter="data")
        (Path(tmp) / "tools" / "t24").mkdir(parents=True)
        here = Path(tmp) / "tools" / "t24" / "before.py"
        here.write_bytes(Path(__file__).read_bytes())
        out = subprocess.run([sys.executable, str(here), "print"], cwd=tmp, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def main() -> int:
    a = sys.argv[1:]
    if a == ["print"]:
        print(json.dumps({n: hashes(n) for n in EXAMPLES}))
        return 0
    if len(a) != 2 or a[0] != "write":
        print(__doc__)
        return 2
    commit = subprocess.run(["git", "rev-parse", a[1]], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    FILE.write_text(json.dumps({"commit": commit, "system": system(), "cases": of_commit(commit)}, indent=1) + "\n", encoding="utf-8")
    print(FILE.read_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
