"""The four starting engines in the packaged program: python tools/t26/packaged.py <sidecar program> [arguments ...]

T26 has no page yet, so no page run would notice an installer without the liquid library, CoolProp or a module. This starts the program as the shell does, solves each starting
engine through its own project routes and compares every number with a solve of the same source on the same machine. -> results/T26/packaged.json; exit 1 on a difference above 1e-9."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "engine", ROOT / "tools"):
    sys.path.insert(0, str(p))
TOL = 1e-9


def numbers(v, at=""):
    if isinstance(v, dict):
        for k, x in v.items():
            if k != "solver":
                yield from numbers(x, f"{at}.{k}" if at else str(k))
    elif isinstance(v, (list, tuple)):
        for i, x in enumerate(v):
            yield from numbers(x, f"{at}[{i}]")
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        yield at, float(v)


def compare(a: dict, b: dict) -> tuple[int, float, str]:
    """How many numbers, the greatest difference (relative, or absolute below one millionth of the largest of its kind) and where. Not the same numbers: infinite."""
    x, y = dict(numbers(a)), dict(numbers(b))
    if x.keys() != y.keys() or not x:
        return len(x), math.inf, ", ".join(sorted(x.keys() ^ y.keys())[:3])
    top: dict[str, float] = {}
    for k, v in x.items():
        kind = re.sub(r"\[\d+\]", "", k)
        top[kind] = max(top.get(kind, 0.0), abs(v))
    worst, where = 0.0, ""
    for k, v in x.items():
        d = abs(v - y[k]) / max(abs(v), 1e-6 * top[re.sub(r"\[\d+\]", "", k)], 1e-300)
        if d > worst:
            worst, where = d, k
    return len(x), worst, where


def main(argv: list[str]) -> int:
    from run_T26 import SOURCE, code_hash, save
    from rocketstudio.liquid import engine, module
    token, out = "p" * 64, {"source": SOURCE, "code_hash": code_hash(), "program": Path(argv[0]).name, "engines": {}}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        env = {**os.environ, "ROCKETSTUDIO_TOKEN": token, "ROCKETSTUDIO_USER_DATA": str(Path(tmp) / "user"), "ROCKETSTUDIO_LOG_DIR": str(Path(tmp) / "logs")}
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", env=env, cwd=tmp)
        try:
            line = next((ln for ln in proc.stdout if ln.startswith("ROCKETSTUDIO_READY ")), None)
            if line is None:
                print("the program ended without starting")
                return 1
            port = json.loads(line.split(" ", 1)[1])["port"]
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def call(path: str, body=None):
                r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(), headers={"X-RS-Token": token, "Content-Type": "application/json"})
                with opener.open(r, timeout=120) as f:
                    return json.loads(f.read())
            call("/v1/project/new", {"name": "packaged"})
            for p in call("/v1/liquid/options")["presets"]:
                d = call(f"/v1/liquid/defaults?preset={p['id']}")["inputs"]
                call("/v1/liquid/inputs", {"inputs": d})
                t = time.perf_counter()
                job = call("/v1/project/solve", {"module": "liquid"})["job_id"]
                while (j := call(f"/v1/jobs/{job}"))["state"] in ("queued", "running"):
                    time.sleep(0.1)
                v = call("/v1/liquid/view")
                n, worst, where = compare({k: x for k, x in engine.solve(module.plain(module.LiquidInputs.model_validate(d))).items() if k != "_known"}, v["values"]) if v["status"] == "solved" else (0, math.inf, str(v.get("error"))[:300])
                out["engines"][p["id"]] = {"status": v["status"], "job": j["state"], "seconds": time.perf_counter() - t, "numbers": n, "difference": worst if math.isfinite(worst) else None, "at": where, "drawn": bool((v["picture"] or {}).get("shapes"))}
                print(p["id"], out["engines"][p["id"]], flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
    out["ok"] = len(out["engines"]) == 4 and all(e["status"] == "solved" and e["drawn"] and e["difference"] is not None and e["difference"] <= TOL for e in out["engines"].values())
    save("packaged.json", out)
    print("packaged: " + ("every number equal" if out["ok"] else "NOT equal"))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
