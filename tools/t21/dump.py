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


LATER_BLOCKS = ("by_segment",)       # whole blocks a later task added to a motor's result: T21a (SOL-14, SOL-15)


def without_later_blocks(values: dict) -> dict:
    """A solved motor without the blocks that did not exist before T21. Everything the code before T21 gave stays: every number and every text."""
    return {k: v for k, v in values.items() if k not in LATER_BLOCKS}


def solid(path: str) -> dict:
    from rocketstudio.solid import checks
    out = {}
    for c in json.loads(open(path, encoding="utf-8").read()):
        try:
            v = checks.solve(c["inputs"], c.get("settings") or {}).values
            out[c["name"]] = hashlib.sha256(canon(without_later_blocks(v)).encode()).hexdigest()
        except Exception as exc:  # noqa: BLE001 - recorded, compared as text
            out[c["name"]] = f"error: {type(exc).__name__}: {exc}"[:300]
    return out


def without_notes(case: dict) -> dict:
    """The Monte Carlo case without the sentences in which the aero result lists the effects its method leaves out (aero.method.effects_left_out).
    They are text for the user, no run reads them, and a later task may reword one (T22 did, AER-09). Every number and every other text stays."""
    aero = case.get("aero")
    if not isinstance(aero, dict) or not isinstance(aero.get("method"), dict):
        return case
    return {**case, "aero": {**aero, "method": {k: v for k, v in aero["method"].items() if k != "effects_left_out"}}}


def mc(path: str) -> dict:
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.io import project_file
    from rocketstudio.mc import module as M
    from rocketstudio.mc import runner
    plain, key_of = {}, runner.case_key          # the case's own fingerprint -> the fingerprint compared here

    def case_key(case: dict) -> str:
        key = key_of(case)
        plain[key] = key_of(without_notes(case))
        return key
    runner.case_key = case_key
    p = project_file.loads(open(path, encoding="utf-8").read())
    pipeline.solve(p, "mc", registry=Registry.default())
    r = p.results["mc"]
    if r.status != "solved":
        return {"error": str(r.error)[:300]}
    v = r.values
    stats = {k: v.get(k) for k in ("stats", "landing", "histograms", "convergence", "runs_ok", "runs_done")}
    stats["case_key"] = plain[v["case_key"]]
    return {"digest": runner.digest(M.records_from_values(v)), "stats": hashlib.sha256(canon(stats).encode()).hexdigest(),
            "apogee_mean": (v["stats"].get("apogee_agl_m") or {}).get("mean"), "runs_ok": v.get("runs_ok")}


if __name__ == "__main__":
    kind, arg = sys.argv[1], sys.argv[2]
    print(json.dumps(solid(arg) if kind == "solid" else mc(arg)))
