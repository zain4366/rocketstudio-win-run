"""verify_T32 Z1: what the engines and the project files gave before T32, as one hash each, so a change of any bit shows: every module of the ten examples solved, the demo motors, and each example's input hashes and saved bytes.
T32 finishes the app around the engines and must not change a number.

`python tools/t32/before_t32.py write <commit>` takes that commit's engine (git archive, in a temporary folder) and stores its hashes in tools/t32/before.json. The measurement (tools/t32/parts.py) hashes the same things again
with today's code. The last bits of a sine differ between systems, so on another system than the one of before.json the old commit's hashes are taken there again, from the repository's history or, where there is none (the
public test repository), from the archive named in $ROCKET_BEFORE_ENGINE. Same method as tools/t31/before_t31.py; the examples are solved in processes of their own, side by side."""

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
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "engine"))
FILE = Path(__file__).with_name("before.json")
EXAMPLES = ("hybrid-n2o-htpb-blowdown", "hybrid-gox-htpb-regulated", "liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class", "rocketpy-valetudo", "three-stage-model", "l3-generic-m", "l2-generic-j", "l1-generic-h", "knsb-dual-deploy")
SMALL = {"map_size": 256, "web_steps": 200}
PARTS = ("engine/rocketstudio", "examples", "shared", "data")
TIMES = ("seconds", "ms_per_iteration", "solve_s", "wall_s", "elapsed_s", "runtime_s", "run_s")         # how long a solve took is not a result
WORKERS = min(4, os.cpu_count() or 1)


def digest(value) -> str:
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def untimed(v):
    if isinstance(v, dict):
        return {k: untimed(x) for k, x in v.items() if k not in TIMES}
    return [untimed(x) for x in v] if isinstance(v, (list, tuple)) else v


def one_example(name: str) -> dict[str, str]:
    from rocketstudio.core import pipeline, state
    from rocketstudio.io import project_file
    p = project_file.load(ROOT / "examples" / f"{name}.rocketstudio")
    out = {f"{name}: file": digest(project_file.dumps(p).encode("utf-8")), f"{name}: inputs": digest({m: state.own_hash(p, m) for m in sorted(p.modules)})}
    for m in sorted(p.modules):
        pipeline.solve(p, m)
        r = p.results[m]
        out[f"{name}: {m}"] = digest([r.status, untimed(r.values), r.warnings])
    return out


def demo_motors(_: str = "") -> dict[str, str]:
    from rocketstudio.solid import checks
    from rocketstudio.solid import module as solid
    out = {}
    for name, m in checks.demo_motors().items():
        r = solid.solve(solid.SolidInputs.model_validate(copy.deepcopy(m)), {}, dict(SMALL), None)
        out[f"solid: {name}"] = digest([r.values, r.warnings])
    return out


def hashes() -> dict[str, str]:
    out: dict[str, str] = {}
    with ProcessPoolExecutor(WORKERS) as pool:
        for f in [*(pool.submit(one_example, x) for x in EXAMPLES[:4]), pool.submit(demo_motors), *(pool.submit(one_example, x) for x in EXAMPLES[4:])]:
            out |= f.result()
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
        tool = Path(tmp) / "tools" / "t32" / "before_t32.py"
        tool.parent.mkdir(parents=True)
        tool.write_bytes(Path(__file__).read_bytes())
        p = subprocess.run([sys.executable, str(tool), "print"], capture_output=True, text=True, cwd=tmp, env={**os.environ, "PYTHONPATH": str(Path(tmp) / "engine")})
        if p.returncode:
            raise RuntimeError(p.stderr[-800:])
    return {"commit": full, "system": system(), "cases": json.loads(p.stdout.strip().splitlines()[-1])}


def unchanged() -> dict:
    """verify_T32 Z1: every case of the old engine against today's code, on this computer."""
    old = json.loads(FILE.read_text(encoding="utf-8"))
    if old["system"] != system():
        old = of_commit(old["commit"])
    now = hashes()
    rows = [{"case": k, "equal": now.get(k) == v, "differs": [] if now.get(k) == v else ["value" if k in now else "gone"]} for k, v in sorted(old["cases"].items())]
    return {"before_commit": old["commit"], "rows": rows}


if __name__ == "__main__":
    if sys.argv[1:] == ["print"]:
        print(json.dumps(hashes()))
    elif sys.argv[1:] == ["compare"]:
        r = unchanged()
        print(len(r["rows"]), "cases;", [x["case"] for x in r["rows"] if not x["equal"]] or "all equal")
    elif len(sys.argv) == 3 and sys.argv[1] == "write":
        FILE.write_text(json.dumps(of_commit(sys.argv[2]), indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(FILE)
    else:
        sys.exit(__doc__)
