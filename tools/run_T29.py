"""run_T29: the measurements verify_T29 reads (results/T29/), in the cloud, on GitHub's Windows machines or on the laptop (PLAN 11.0 rule 3; ADR-032).

Stages (python tools/run_T29.py <stage>):
  env                 versions in the engine venv                                                                  -> results/T29/env.json
  engine [part ...]   every part without a graphics card (tools/t29/parts.py), all or the ones named               -> results/T29/engine.json
  flow [part ...]     flows on this machine's graphics card with the app's own kernels (tools/t29/flows.py): Dawn, the WebGPU of Chromium, found through $DAWN_NODE (npm package "webgpu")
                                                                                                                    -> results/T29/flow.json
  e2edata             projects with a finished port flow and a finished sweep for the page run                     -> results/T29/logs/e2e_inputs.json
  page [args ...]     the development sidecar and this machine's Chromium run tools/t29/e2e_T29.cjs                 -> results/T29/ui.json, ui/*.png
  report              metrics.json with the code hash, summary.md with one row per check
In the installed app the page run is started by run_T6.ps1 -Stage e2e (run_T29.ps1, GitHub's machines).
The source written is $ROCKET_T29_SOURCE: "cloud", "github-windows" or "laptop" (run_T29.ps1); anything else never counts. Each part runs on its
own: a failing part is recorded with its error and the others still run.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T29"
LOGS = OUT / "logs"
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t29"):
    sys.path.insert(0, str(_p))
SOURCE = os.environ.get("ROCKET_T29_SOURCE", "dev")
CODE = ("engine/rocketstudio/cfd_host/*.py", "engine/rocketstudio/aero/*.py", "engine/rocketstudio/api/t28.py", "engine/rocketstudio/api/t29.py", "engine/rocketstudio/api/t12.py", "engine/rocketstudio/api/t22.py", "engine/rocketstudio/api/server.py",
        "engine/rocketstudio/api/session.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/solid/*.py", "engine/rocketstudio/units/parse.py", "engine/rocketstudio/help/*.py", "engine/rocketstudio/reports/full.py", "data/help/*.json",
        "data/credibility/*.json", "engine/requirements.txt", "app/ui/shell/js/cfd/*", "app/ui/shell/js/pages/flowfield*.js", "app/ui/shell/js/pages/solid_portflow.js", "app/ui/shell/js/pages/aero*.js", "app/ui/shell/js/components/plot.js", "app/ui/shell/js/components/table.js",
        "app/ui/shell/js/nav.js", "app/ui/shell/js/main.js", "app/ui/shell/css/*.css", "engine/tests/unit/test_t29_*.py", "engine/tests/unit/t29_helpers.py", "validation/cases/V-CFD-*/*", "tools/run_T29.py", "tools/t29/*", "tools/t28/flows.py",
        "tools/t28/gpu.mjs", "tools/t28/parts.py")


def code_hash() -> str:
    """Hash of everything T29's measured numbers depend on (verify_T29 H1). POSIX path order, LF."""
    files = sorted({f for p in CODE for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts}, key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def load(rel: str):
    try:
        return json.loads((OUT / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save(rel: str, doc) -> None:
    (OUT / rel).parent.mkdir(parents=True, exist_ok=True)
    (OUT / rel).write_text(json.dumps(doc, indent=1, default=str, allow_nan=True) + "\n", encoding="utf-8")


def stage_env(_: list[str]) -> int:
    from importlib.metadata import PackageNotFoundError, version
    env = {"source": SOURCE, "python": sys.version.split()[0]}
    for d in ("numpy", "scipy", "pydantic", "pytest", "cea", "CoolProp"):
        try:
            env[d] = version(d)
        except PackageNotFoundError:
            env[d] = None
    save("env.json", env)
    return 0


def measure(which: str, name: str) -> tuple[str, dict, float, str]:
    """One part of parts.py or flows.py, in a process of its own: (its name, what it measured, seconds, the traceback if it failed)."""
    import importlib
    t = time.perf_counter()
    try:
        out, trace = dict(importlib.import_module(which).PARTS)[name](), ""
    except Exception as exc:  # noqa: BLE001 - written down, the check then fails with it
        out, trace = {"error": f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:400]}, traceback.format_exc()
    return name, out, time.perf_counter() - t, trace


ALONE = ("time_estimate",)          # measures how long things take: nothing else runs beside it


def _measured(which: str, names: list[str], at_a_time: int):
    with ProcessPoolExecutor(max_workers=at_a_time, max_tasks_per_child=1) as pool:
        for done in as_completed([pool.submit(measure, which, n) for n in names]):
            yield done.result()


def _parts(which: str, file: str, only: list[str], at_a_time: int) -> int:
    """All parts, or those named. What other code or another machine measured before is not kept."""
    import importlib
    names = [n for n, _ in importlib.import_module(which).PARTS]
    if unknown := [n for n in only if n not in names]:
        print(f"no such part: {', '.join(unknown)}\nparts: {' '.join(names)}")
        return 2
    now = code_hash()
    doc, bad = (load(file) if only else None) or {}, []
    if doc.get("source") != SOURCE or doc.get("code_hash") != now:
        doc = {}
    doc.update(source=SOURCE, code_hash=now, date=time.strftime("%Y-%m-%dT%H:%M:%S"))
    LOGS.mkdir(parents=True, exist_ok=True)
    todo = [n for n in names if not only or n in only]
    for some, together in (([n for n in todo if n not in ALONE], at_a_time), ([n for n in todo if n in ALONE], 1)):
        for name, doc[name], seconds, trace in _measured(which, some, together):
            err = LOGS / f"error_{name}.txt"
            err.unlink(missing_ok=True)
            if trace:
                bad.append(name)
                err.write_text(trace.replace(str(Path.home()), "~"), encoding="utf-8")
            if "adapter" in doc[name]:
                doc["adapter"] = doc[name]["adapter"]
            print(f"-- {name}: {seconds:.1f} s{' ERROR ' + doc[name]['error'] if trace else ''}", flush=True)
            save(file, doc)
    print(f"{file}: {len(only or names) - len(bad)} parts measured{', failed: ' + ', '.join(bad) if bad else ''}")
    return 1 if bad else 0


def stage_engine(only: list[str]) -> int:
    return _parts("parts", "engine.json", only, min(4, os.cpu_count() or 1))


def stage_flow(only: list[str]) -> int:
    """One at a time on a graphics card. A software adapter takes about two processors for each run, so two fit on four; $ROCKET_T29_AT_ONCE says otherwise."""
    return _parts("flows", "flow.json", only, int(os.environ.get("ROCKET_T29_AT_ONCE") or 1))


def stage_e2edata(_: list[str]) -> int:
    """Projects whose flow fields ran to their end on this machine's adapter, for the parts of the page run that look at finished fields."""
    import parts
    docs = parts.finished_projects()
    name = json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]          # may change; not in a result file (verify_T0 C4)
    save("logs/e2e_inputs.json", {"code_hash": code_hash(), **{k: text.replace(name, "the app") for k, text in docs.items()}})
    return 0


def stage_page(args: list[str]) -> int:
    """The page run against the development sidecar in this machine's own Chromium. The source is chrome-<source>, never the installed app's."""
    with tempfile.TemporaryDirectory(prefix="t29_user_") as user:
        (Path(user) / "online_data.json").write_text('{"enabled": false, "by": "run_T29"}', encoding="utf-8")
        LOGS.mkdir(parents=True, exist_ok=True)
        log = LOGS / f"sidecar_{os.getpid()}.log" if "--out" in args else LOGS / "sidecar.log"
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
                    time.sleep(0.5)
                r = subprocess.run(["node", str(ROOT / "tools" / "t29" / "e2e_T29.cjs"), "--url", url or "none", *([] if "--out" in args else ["--out", str(OUT)]), "--source", f"chrome-{SOURCE}", "--hash", code_hash(), *([] if "--inputs" in args else ["--inputs", str(LOGS / "e2e_inputs.json")]), *args], cwd=ROOT)
            finally:
                p.terminate()
                p.wait(30)
        log.write_text(re.sub(r"token=\S+", "token=...", log.read_text(encoding="utf-8", errors="replace")).replace(str(Path.home()), "~"), encoding="utf-8")
    return r.returncode


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items()}
    return f"[{len(v)} items]" if isinstance(v, list) and len(v) > 12 else [_slim(x) for x in v] if isinstance(v, list) else v


def stage_report(_: list[str]) -> int:
    eng, fl, ui = load("engine.json"), load("flow.json"), load("ui.json")
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
         "measured_with": {"engine": (eng or {}).get("code_hash"), "flow": (fl or {}).get("code_hash"), "ui": (ui or {}).get("code_hash")},
         "engine": _slim(eng or {}), "flow": _slim(fl or {}), "ui": {k: (ui or {}).get(k) for k in ("source", "adapter", "console_errors", "external_requests", "stray_words", "page_switch", "while_running", "contrast", "scale", "picture")}}
    stale = [n for n, h in m["measured_with"].items() if h != m["code_hash"]]
    if stale:                                                # the hash on the report must be the one the numbers were measured with
        m["code_hash"] = f"stale: {', '.join(stale)} measured with other code"
    save("metrics.json", m)
    import verify_T29 as V
    lines = ["# T29 results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
    for label, fn in V.checks(eng, fl, ui, m):
        if label.startswith("U1"):
            continue                                         # the unit tests run in verify_T29 itself
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        lines.append(f"| {label} | {'PASS' if ok is True else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:]))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "flow": stage_flow, "e2edata": stage_e2edata, "page": stage_page, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES or (len(argv) > 1 and argv[0] not in ("engine", "flow", "page")):
        print("usage: run_T29.py env | engine [part ...] | flow [part ...] | e2edata | page [args ...] | report")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return STAGES[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
