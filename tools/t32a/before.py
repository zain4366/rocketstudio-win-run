"""What the code before T32a gave, as one hash per result, so a change of any bit shows (verify_T32a D4, P4, T3, F4, Z1).

`python tools/t32a/before.py <folder of the old code>` runs every part's `digests()` with that folder's engine and writes tools/t32a/before.json; the folder is a checkout of the commit
before T32a (git worktree add <folder> a2701f26). The parts then hash the same things with today's code. One machine and one Python for both: the last bits of a sine differ between systems.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILE = Path(__file__).with_name("before.json")
PARTS = ("drag", "tank", "plugins", "turbulence", "unchanged")


def main(old: str, names: list[str]) -> int:
    commit = subprocess.run(["git", "-C", old, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    out = json.loads(FILE.read_text(encoding="utf-8")) if FILE.is_file() else {}
    out["commit"] = commit
    for n in names or PARTS:
        if not (Path(__file__).with_name(f"{n}.py")).is_file():
            continue
        code = f"import sys, json; sys.path[:0] = [{str(ROOT / 'tools')!r}]; import importlib; m = importlib.import_module('t32a.{n}'); print('DIGESTS ' + json.dumps(m.digests()))"
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(Path(old) / "engine"), str(Path(old) / "tools"), str(Path(old) / "engine" / "tests" / "unit")]), MPLBACKEND="Agg")
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=old, encoding="utf-8", errors="replace")
        line = next((ln for ln in p.stdout.splitlines() if ln.startswith("DIGESTS ")), None)
        if line is None:
            print(p.stdout[-2000:], p.stderr[-4000:])
            return 1
        out[n] = json.loads(line[8:])
        print(f"{n}: {len(out[n])} digests of {commit[:7]}")
    FILE.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
