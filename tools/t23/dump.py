"""Development only (verify_T23 Z1): the same ordinary flights with whichever tree's engine is named, one SHA-256 per flight, as JSON on the last line.

    python dump.py <tree root> <folder of the test helpers> <folder of the examples>

Uses only what exists before and after T23. Component ids are random in a new design, so they are renamed in order of appearance."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root / "engine"), sys.argv[2]]

import rocketstudio  # noqa: E402

if not Path(rocketstudio.__file__).resolve().is_relative_to(root):
    raise SystemExit(f"the wrong engine was loaded: {rocketstudio.__file__}")
from t15_helpers import flight_project, solve_flight  # noqa: E402

KEYS = ("summary", "events", "deployments", "series", "landing", "apogee_m", "measures")
OFF = {"failure": {"enabled": False}}


def digest(v: dict) -> str:
    k = {a: v[a] for a in KEYS}
    k["failure"] = [{e: {a: b for a, b in (m.get(e) or {}).items() if a != "run_s"} for e in ("6dof", "3dof")} for m in ((v.get("failure") or {}).get("modes") or [])]
    seen: dict[str, str] = {}
    text = re.sub(r"\b[0-9a-f]{8}(-[0-9a-f-]{4,27})?\b|\bc_[0-9a-z]+\b", lambda m: seen.setdefault(m.group(0), f"id{len(seen)}"), json.dumps(k, sort_keys=True))
    return hashlib.sha256(text.encode()).hexdigest()


def example(name: str, eng: str):
    from rocketstudio.io import project_file
    p = project_file.loads((Path(sys.argv[3]) / f"{name}.rocketstudio").read_text(encoding="utf-8"))
    p.modules["flight"].inputs = {**(p.modules["flight"].inputs or {}), **OFF, "engine": eng}
    return p


out = {}
for engine in ("6dof", "3dof"):
    out[f"dual_deploy {engine}"] = digest(solve_flight(flight_project(flight={"engine": engine})))
    out[f"constant_drag {engine}"] = digest(solve_flight(flight_project(flight={**OFF, "engine": engine, "drag": {"source": "constant", "cd": 0.6}})))
    for ex in ("l1-generic-h", "l2-generic-j"):
        out[f"{ex} {engine}"] = digest(solve_flight(example(ex, engine)))
print(json.dumps(out))
