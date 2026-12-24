"""verify_T24a Z1: what a project from before T24a holds and gives, as one hash each, by the code T24a started from and by today's.

`python tools/t25/engine_before.py hashes ENGINE_DIR` prints the hashes with that folder's rocketstudio package: per example the file written again
unchanged, the input hash of every module, the recovery, and the flight (its summary, events and every curve, solved from nothing).
of_commit() does it for COMMIT, taken from the repository's history or, where there is none (the public test repository), from the archive
named in $ROCKET_BEFORE_ENGINE. Both runs are on the machine that measures: the last bits of a sine differ between systems."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "3482f7a7"                               # main with T25 and the T12 correction, which T24a stands on
PARTS = ("engine", "shared", "data", "examples")
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=True, default=str).encode()).hexdigest()


def hashes() -> dict[str, dict[str, str]]:
    from rocketstudio.core import pipeline, state
    from rocketstudio.io import project_file
    out = {}
    for name in EXAMPLES:
        text = (ROOT / "examples" / f"{name}.rocketstudio").read_text(encoding="utf-8")
        p = project_file.loads(text)
        row = {"file": digest(project_file.dumps(p)), "input_hashes": digest({m: state.own_hash(p, m) for m in sorted(p.modules)})}
        last = pipeline.solve(p, "flight", store=None, use_cache=False)[-1]
        if last.status != "solved":
            raise RuntimeError(f"{name}: {last.error}")
        v = p.results["flight"].values
        row["recovery"] = digest(p.results["recovery"].values)
        row["flight"] = digest({k: v[k] for k in ("summary", "events", "series", "deployments") if k in v})
        out[name] = row
    return out


def run(engine: Path) -> dict:
    env = {**os.environ, "PYTHONPATH": str(engine), "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "hashes", str(engine)], capture_output=True, text=True, encoding="utf-8", env=env, cwd=engine)
    if r.returncode:
        raise RuntimeError(f"the hashes of {engine.parent.name} failed: {r.stderr[-600:]}")
    return json.loads(r.stdout.splitlines()[-1])


def of_commit() -> tuple[str, dict]:
    """(the full commit name, its hashes)."""
    given = os.environ.get("ROCKET_BEFORE_ENGINE")
    with tempfile.TemporaryDirectory(prefix="t24a_before_") as tmp:
        if given:
            data, name = Path(given).read_bytes(), Path(given).with_suffix(".commit").read_text(encoding="utf-8").strip()
        else:
            name = subprocess.run(["git", "-C", str(ROOT), "rev-parse", COMMIT], capture_output=True, text=True, check=True).stdout.strip()
            data = subprocess.run(["git", "-C", str(ROOT), "archive", name, *PARTS], capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            t.extractall(tmp, filter="data")
        return name, run(Path(tmp) / "engine")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "hashes":
        sys.exit("usage: engine_before.py hashes ENGINE_DIR")
    sys.path.insert(0, sys.argv[2])
    print(json.dumps(hashes()))
