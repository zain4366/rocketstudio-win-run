"""T32a Z1: projects from before T32a. The file that is saved, the hash of every module's inputs (own, and with everything above it: that is what decides "outdated"), and the results of the engines that T32a did
not mean to change: solid, hybrid and liquid engines, and the files they are exported to. Flights are not here: RocketPy 1.14 and the quick model moved them, and V-FLT says by how much."""

from __future__ import annotations

import hashlib
import json
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ("engine/rocketstudio/core/*.py", "engine/rocketstudio/design/model.py", "engine/rocketstudio/solid/*.py", "engine/rocketstudio/hybrid/*.py", "engine/rocketstudio/liquid/*.py",
         "engine/rocketstudio/flight/module.py", "engine/rocketstudio/mc/module.py", "engine/rocketstudio/motors/*.py", "examples/*.rocketstudio")
ENGINES = {"knsb-dual-deploy": "solid", "hybrid-n2o-htpb-blowdown": "hybrid", "hybrid-gox-htpb-regulated": "hybrid", "liquid-lox-rp1-pressure-fed": "liquid", "liquid-lm-ascent-class": "liquid"}
TIMES = ("seconds", "ms_per_iteration", "solve_s", "wall_s", "elapsed_s", "runtime_s", "run_s")         # how long a solve took is not a result


def digest(v) -> str:
    return hashlib.sha256(v if isinstance(v, bytes) else json.dumps(v, sort_keys=True, default=str).encode()).hexdigest()


def untimed(v):
    """Without the run's own clock, and without what T32a found out about the burn-rate tables (N1): the flag of each range and the note that some were not compared with their source."""
    if isinstance(v, dict):
        return {k: untimed(x) for k, x in v.items() if k not in TIMES and k != "verified"}
    return [untimed(x) for x in v if not (isinstance(x, str) and "not yet checked against the source table" in x)] if isinstance(v, (list, tuple)) else v


def digests() -> dict[str, str]:
    from rocketstudio.core import pipeline, state
    from rocketstudio.io import project_file
    out = {}
    for f in sorted((ROOT / "examples").glob("*.rocketstudio")):
        n, p = f.stem, project_file.load(f)
        out[f"{n}: the file as it is saved"] = digest(project_file.dumps(p).encode("utf-8"))
        out[f"{n}: the inputs of its {len(p.modules)} modules"] = digest({m: [state.own_hash(p, m), state.effective_hash(p, m)] for m in sorted(p.modules)})
        if n in ENGINES:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                pipeline.solve(p, ENGINES[n])
            r = p.results[ENGINES[n]]
            assert r.status == "solved", (n, r.error)
            out[f"{n}: the {ENGINES[n]} motor's results"] = digest(untimed([r.values, r.warnings]))
    from rocketstudio.solid import checks
    for n, d in checks.demo_motors().items():                    # one of each grain shape, the motors of T8 to T30's comparisons
        o = checks.solve(d)
        out[f"{n}: results of this solid motor"] = digest(untimed([o.values, o.warnings]))
    return out


def measure() -> dict:
    from t32a.common import unchanged
    return {"before_commit": json.loads(Path(__file__).with_name("before.json").read_text(encoding="utf-8"))["commit"], "rows": unchanged("unchanged", digests())}
