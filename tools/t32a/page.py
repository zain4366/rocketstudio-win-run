"""The page run of T32a (verify_T32a U2): python tools/t32a/page.py [--only section,section]; python tools/t32a/page.py --data FILE only writes the projects, for a run in the installed app
Solves the projects the run needs (kept in a temporary folder between runs with --keep DIR), starts the development sidecar with a data folder of its own and lets this machine's Chromium walk the pages
(tools/t32a/e2e_T32a.cjs). Writes results/T32a/ui.json and results/T32a/ui/*.png; with --only it writes to --out DIR instead, so that a part never stands for the whole."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:] = [str(ROOT / "engine"), str(ROOT / "tools"), *(p for p in sys.path if Path(p or ".").resolve() != Path(__file__).resolve().parent)]      # not this folder: its rocketpy.py would hide the library

# project -> (example, the modules the run needs solved), or a function that makes it
PROJECTS = {"solid": ("knsb-dual-deploy", ("solid",)), "flown": ("l1-generic-h", ("flight",)), "nitrous": ("hybrid-n2o-htpb-blowdown", ("hybrid",)),
            "hybrid": lambda: own("hybrid"), "liquid": lambda: own("liquid")}


def solved(example: str, modules: tuple[str, ...]) -> str:
    """An example project with the results of `modules`, as the app would save it."""
    from rocketstudio.core import pipeline
    from rocketstudio.io import project_file
    p = project_file.load(ROOT / "examples" / f"{example}.rocketstudio")
    for mid in modules:
        pipeline.solve(p, mid, store=None, use_cache=False)
        if p.results[mid].status != "solved":
            raise RuntimeError(f"{example}: {mid} {p.results[mid].error}")
    return project_file.dumps(p)


def own(which: str) -> str:
    """The example's engine, solved, in a rocket of its size that has no motor yet (the project of M1 to M3)."""
    from rocketstudio.io import project_file
    from t32a import own_engines
    p = own_engines.project(which)
    p.modules["motor_library"].inputs = {"motors": {}, "configurations": [], "active": None}
    return project_file.dumps(p)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--out", type=Path, default=ROOT / "results" / "T32a")
    ap.add_argument("--keep", type=Path)
    ap.add_argument("--data", type=Path)
    a = ap.parse_args(argv)
    if a.data:
        a.data.parent.mkdir(parents=True, exist_ok=True)
        a.data.write_text(json.dumps({"projects": {name: made() if callable(made) else solved(*made) for name, made in PROJECTS.items()}}), encoding="utf-8")
        return 0
    if a.only and a.out == ROOT / "results" / "T32a":
        a.out = Path(tempfile.gettempdir()) / "t32a_ui"
    (a.out / "ui").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="t32a_user_") as user:
        keep = a.keep or Path(user)
        keep.mkdir(parents=True, exist_ok=True)
        docs = {}
        for name, made in PROJECTS.items():
            f = keep / f"{name}.rocketstudio"
            if not f.is_file():
                f.write_text(made() if callable(made) else solved(*made), encoding="utf-8")
            docs[name] = f.read_text(encoding="utf-8")
        inputs, log = Path(user) / "inputs.json", Path(user) / "sidecar.log"
        inputs.write_text(json.dumps({"projects": docs}), encoding="utf-8")
        (Path(user) / "online_data.json").write_text('{"enabled": false, "by": "t32a"}', encoding="utf-8")
        env = {**os.environ, "ROCKETSTUDIO_USER_DATA": user, "ROCKETSTUDIO_EXPORT_DIR": str(Path(user) / "exports"), "PYTHONPATH": str(ROOT / "engine")}
        with open(log, "wb") as f:
            p = subprocess.Popen([sys.executable, "-u", "-m", "rocketstudio.api"], cwd=str(ROOT / "engine"), stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, env=env)
        try:
            url = None
            for _ in range(240):
                m = re.search(r"open (http://127\.0\.0\.1:\d+/auth\?token=\S+)", log.read_text(encoding="utf-8", errors="replace"))
                if m or p.poll() is not None:
                    url = m and m.group(1)
                    break
                time.sleep(0.25)
            r = subprocess.run(["node", str(ROOT / "tools" / "t32a" / "e2e_T32a.cjs"), "--url", url or "none", "--out", str(a.out), "--inputs", str(inputs), "--source", "chrome-cloud", *(["--only", a.only] if a.only else [])])
        finally:
            p.terminate()
            p.wait(30)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
