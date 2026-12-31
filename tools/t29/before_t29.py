"""verify_T29 Z1: what projects and engines gave before T29, as one hash each, so a change of any bit shows: solved solid motors, the aerodynamics and the flights of examples, flow fields of nozzles,
and for the ten examples the input hashes of every module and the bytes a save writes.

`python tools/t29/before_t29.py write <commit>` takes that commit's engine (git archive, in a temporary folder) and stores its hashes in tools/t29/before.json. The measurement (tools/t29/parts.py)
hashes the same things again with today's code. The last bits of a sine differ between systems, so on another system than the one of before.json the old commit's hashes are taken there again, from the
repository's history or, where there is none (the public test repository), from the archive named in $ROCKET_BEFORE_ENGINE. Same method as tools/t28/before_t28.py."""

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
FLOWN = ("l1-generic-h", "l2-generic-j", "l3-generic-m")
SMALL = {"map_size": 256, "web_steps": 200}
FLOWS = (("nozzle and plume", {}), ("nozzle alone, laminar", {"domain": "nozzle", "model": "laminar"}), ("sudden start", {"start": "sudden", "t_end_s": 2e-5}))
PARTS = ("engine/rocketstudio", "examples", "shared", "data")
TIMES = ("seconds", "ms_per_iteration", "solve_s", "wall_s", "elapsed_s", "runtime_s", "run_s")         # how long a solve took is not a result


def digest(value) -> str:
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def untimed(v):
    if isinstance(v, dict):
        return {k: untimed(x) for k, x in v.items() if k not in TIMES}
    return [untimed(x) for x in v] if isinstance(v, (list, tuple)) else v


def results() -> dict[str, dict[str, str]]:
    """Solved values and warnings."""
    from rocketstudio.cfd_host import module as cfd
    from rocketstudio.core import pipeline
    from rocketstudio.io import project_file
    from rocketstudio.nozzle import module as nozzle
    from rocketstudio.solid import checks
    from rocketstudio.solid import module as solid
    out = {}
    for name, m in checks.demo_motors().items():
        r = solid.solve(solid.SolidInputs.model_validate(copy.deepcopy(m)), {}, dict(SMALL), None)
        out[f"solid: {name}"] = {"result": digest([r.values, r.warnings])}
    own = {"engine": {"source": None}, "geometry": {"throat_diameter_m": 0.02, "exit_diameter_m": 0.06, "half_angle_rad": 0.2618}, "gas": {"gamma": 1.2, "cstar_m_s": 1500.0, "pc_Pa": 4e6}, "contour": {"type": "conical"}}
    upstream = {"nozzle": nozzle.solve(nozzle.NozzleInputs.model_validate(own), {}, {}, None).values}
    for name, changes in FLOWS:
        i = cfd.CfdInputs(**{"mesh": "custom", "cells": 2000, "max_iterations": 100, **changes})
        r = cfd.solve(i, upstream, {}, None)
        out[f"cfd: {name}"] = {"result": digest([untimed(r.values), r.warnings])}
    for name in FLOWN:
        p = project_file.load(ROOT / "examples" / f"{name}.rocketstudio")
        for mid in ("aero", "flight"):
            pipeline.solve(p, mid)
            r = p.results[mid]
            if r.status != "solved":
                raise RuntimeError(f"{name}: {mid} {r.status} {r.error}")
            out[f"{mid}: {name}"] = {"result": digest([untimed(r.values), r.warnings])}
    return out


def hashes() -> dict[str, dict[str, str]]:
    from rocketstudio.core import state
    from rocketstudio.io import project_file
    out = results()
    for name in EXAMPLES:
        p = project_file.load(ROOT / "examples" / f"{name}.rocketstudio")
        out[name] = {"file": digest(project_file.dumps(p).encode("utf-8")), "input_hash": digest({m: state.own_hash(p, m) for m in sorted(p.modules)})}
    p = project_file.load(ROOT / "examples" / f"{FLOWN[0]}.rocketstudio")        # a project with a flow field of T28 in it
    from rocketstudio.cfd_host import module as cfd
    p.modules["cfd"] = type(p.modules["design"])(inputs=cfd.default_inputs())
    out["project with a nozzle flow"] = {"file": digest(project_file.dumps(p).encode("utf-8")), "input_hash": digest(state.own_hash(p, "cfd"))}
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
        tool = Path(tmp) / "tools" / "t29" / "before_t29.py"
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
        sys.exit("usage: before_t29.py write <commit> | print")
