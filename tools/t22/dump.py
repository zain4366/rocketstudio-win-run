"""Dev tool for verify_T22 D1: solve a project's flight with whichever `rocketstudio` is on PYTHONPATH (this tree, or the code before T22
checked out as a git worktree) and print SHA-256 digests of the design, aerodynamics and flight results as JSON. Uses only APIs that
exist in both trees. Everything a result holds goes into its digest except the run time and the methods' "effects_left_out" texts (T22
corrected one that announced T22's own work).

Usage: python dump.py <project.rocketstudio>   -> {"design": sha256, "aero": sha256, "flight": sha256, "apogee_m": ...}
"""

from __future__ import annotations

import hashlib
import json
import sys


def canon(x) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=True, default=str)


def clean(x):
    """Without the run time (it differs between two runs of the same code) and the list of effects a method leaves out (text)."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items() if k not in ("run_s", "effects_left_out")}
    return [clean(v) for v in x] if isinstance(x, list) else x


def main(path: str) -> dict:
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.io import project_file
    p = project_file.loads(open(path, encoding="utf-8").read())
    out = pipeline.solve(p, "flight", registry=Registry.default())
    bad = [f"{o.module}: {o.error}" for o in out if o.status == "failed"]
    if bad:
        return {k: f"error: {bad[0]}"[:300] for k in ("design", "aero", "flight")}
    r = {k: hashlib.sha256(canon(clean(p.results[k].values)).encode()).hexdigest() for k in ("design", "aero", "flight")}
    r["apogee_m"] = (p.results["flight"].values.get("summary") or {}).get("apogee_agl_m")
    return r


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1])))
