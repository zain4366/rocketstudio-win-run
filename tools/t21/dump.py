"""Dev tool for verify_T21 Z1 and D1: solve the same inputs with whichever `rocketstudio` is on PYTHONPATH (this tree, or the code
before T21 checked out as a git worktree) and print SHA-256 digests of the results as JSON. Uses only APIs that exist in both trees.

Usage: python dump.py solid <cases.json>      cases [{name, inputs, settings}] -> {name: sha256 of the canonical solid values}
       python dump.py mc <project.rocketstudio> -> {digest: runner.digest of the runs, stats: sha256 of the statistics}
"""

from __future__ import annotations

import hashlib
import json
import sys


def canon(x) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=True, default=str)


def solid(path: str) -> dict:
    from rocketstudio.solid import checks
    out = {}
    for c in json.loads(open(path, encoding="utf-8").read()):
        try:
            v = checks.solve(c["inputs"], c.get("settings") or {}).values
            out[c["name"]] = hashlib.sha256(canon(v).encode()).hexdigest()
        except Exception as exc:  # noqa: BLE001 - recorded, compared as text
            out[c["name"]] = f"error: {type(exc).__name__}: {exc}"[:300]
    return out


def mc(path: str) -> dict:
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.io import project_file
    from rocketstudio.mc import module as M
    from rocketstudio.mc import runner
    p = project_file.loads(open(path, encoding="utf-8").read())
    pipeline.solve(p, "mc", registry=Registry.default())
    r = p.results["mc"]
    if r.status != "solved":
        return {"error": str(r.error)[:300]}
    v = r.values
    stats = {k: v.get(k) for k in ("stats", "landing", "histograms", "convergence", "case_key", "runs_ok", "runs_done")}
    return {"digest": runner.digest(M.records_from_values(v)), "stats": hashlib.sha256(canon(stats).encode()).hexdigest(),
            "apogee_mean": (v["stats"].get("apogee_agl_m") or {}).get("mean"), "runs_ok": v.get("runs_ok")}


if __name__ == "__main__":
    kind, arg = sys.argv[1], sys.argv[2]
    print(json.dumps(solid(arg) if kind == "solid" else mc(arg)))
