"""The Mac app's results and pages (ADR-037 decision 27): python tools/t32a/mac_pages.py examples|pages [--engine FILE] [--browser webkit]

  examples  the ten example projects solved on this machine and compared with their stored results, which are made on Windows: the largest relative difference of each   -> results/T32a/mac/examples.json
  pages     every tab of the app in WebKit, the web engine a Mac app shows its pages in, with the engine that is inside the built app (--engine, else the sources')        -> results/T32a/mac/pages.json
Needs for "pages": Node with playwright-core and its WebKit (npx playwright-core install webkit). On Linux it runs with --browser chromium, to test this script."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:] = [str(ROOT / "engine"), str(ROOT / "tools"), *(p for p in sys.path if Path(p or ".").resolve() != Path(__file__).resolve().parent)]      # not this folder: its rocketpy.py would hide the library
OUT = ROOT / "results" / "T32a" / "mac"
SAME = 1e-3          # processors and maths libraries round differently, and a flight's steps can fall elsewhere: Linux differs from the stored results by up to 1.2e-4, so a Mac may by 0.1 %
WHEN = ("_max_", "max_")          # "when was the highest ..." is the time of one of the flight's steps, and a step can fall elsewhere: reported, not judged


def compare(stored: dict, got: dict) -> dict:
    worst = {"judged": (0.0, None), "times": (0.0, None)}
    for k in sorted(set(stored) & set(got)):
        a, b = stored[k], got[k]
        if a == b:
            continue
        number = all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (a, b))
        d = abs(a - b) / max(abs(a), abs(b), 1e-9) if number else 1.0
        name = k.rsplit(".", 1)[-1]
        what = "times" if name.endswith("_t_s") and name.startswith(WHEN) else "judged"
        worst[what] = max(worst[what], (d, k), key=lambda x: x[0])
    return worst


def flat(d, at: str = "") -> dict:
    """{"flight.summary.apogee_agl_m": 755.1, ...}"""
    if isinstance(d, (dict, list)):
        return {k: v for n, x in (d.items() if isinstance(d, dict) else enumerate(d)) for k, v in flat(x, f"{at}.{n}" if at else str(n)).items()}
    return {at: d}


def examples() -> int:
    from t32 import goldens as G
    rows, bad = [], []
    for eid, r in sorted(G.all_solved().items()):
        stored, got = flat(json.loads((G.GDIR / f"{eid}.json").read_text(encoding="utf-8"))["values"]), flat(r["values"])
        w, left = compare(stored, got), sorted(set(stored) ^ set(got)) + [m for m, s in r["states"].items() if s != "solved"] + r["errors"]
        rows.append({"example": eid, "values": len(stored), "worst_rel": w["judged"][0], "worst": w["judged"][1], "time_of_a_maximum_rel": w["times"][0], "time_of_a_maximum": w["times"][1], "wrong": left, "seconds": r["seconds"]})
        if left or w["judged"][0] > SAME:
            bad.append(eid)
        print(eid, {k: v for k, v in rows[-1].items() if k != "example"})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "examples.json").write_text(json.dumps({"machine": platform.machine(), "system": platform.platform(), "limit_rel": SAME, "not_the_same": bad, "rows": rows}, indent=1) + "\n", encoding="utf-8")
    print("not the same:", bad or "none")
    return 1 if bad else 0


def pages(engine: str | None, browser: str) -> int:
    subprocess.run([sys.executable, "tools/run_T32.py", "e2edata"], cwd=ROOT, check=True)
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="t32a_mac_", ignore_cleanup_errors=True) as user:
        (Path(user) / "online_data.json").write_text('{"enabled": false, "by": "t32a"}', encoding="utf-8")
        env = {**os.environ, "ROCKETSTUDIO_USER_DATA": user, "ROCKETSTUDIO_EXPORT_DIR": str(Path(user) / "exports")}
        argv, cwd = ([str(Path(engine).resolve())], user) if engine else ([sys.executable, "-u", "-m", "rocketstudio.api"], str(ROOT / "engine"))
        log = Path(user) / "engine.log"
        with open(log, "wb") as f:
            p = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, env=env if engine else {**env, "PYTHONPATH": str(ROOT / "engine")})
        try:
            url = None
            for _ in range(480):
                m = re.search(r"open (http://127\.0\.0\.1:\d+/auth\?token=\S+)", log.read_text(encoding="utf-8", errors="replace"))
                if m or p.poll() is not None:
                    url = m and m.group(1)
                    break
                time.sleep(0.25)
            if not url:
                print(f"the engine did not start: {log.read_text(encoding='utf-8', errors='replace')[-800:]}")
                return 2
            return subprocess.run(["node", str(ROOT / "tools/t32a/mac_pages.cjs"), "--url", url, "--inputs", str(ROOT / "build/t32/e2e_inputs.json"), "--out", str(OUT), "--browser", browser], timeout=1500).returncode
        finally:
            p.terminate()
            p.wait(30)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("examples", "pages"))
    ap.add_argument("--engine")
    ap.add_argument("--browser", default="webkit")
    a = ap.parse_args(argv)
    return examples() if a.what == "examples" else pages(a.engine, a.browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
