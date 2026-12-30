"""run_T27: the measurements verify_T27 reads (results/T27/), in the cloud, on GitHub's Windows machines or on the laptop (PLAN 11.0 rule 3; ADR-030).

Stages (python tools/run_T27.py <stage>):
  env                 versions in the engine venv                                                      -> results/T27/env.json
  engine [part ...]   every measured part (tools/t27/parts.py), all or the ones named                    -> results/T27/engine.json, files/*.step, *.stl
  freecad PROGRAM     FreeCAD's own command line reads the STEP files that "engine" wrote                -> results/T27/freecad.json
  page [args ...]     the development sidecar and this machine's Chromium run tools/t27/e2e_T27.cjs       -> results/T27/ui.json, ui/*.png
  report              metrics.json with the code hash, summary.md with one row per check
In the installed app the page run is started by run_T6.ps1 -Stage e2e (run_T27.ps1, GitHub's machines).
The source written is $ROCKET_T27_SOURCE: "cloud", "github-windows" or "laptop" (run_T27.ps1); anything else never counts. Each part runs on its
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
OUT = ROOT / "results" / "T27"
LOGS = OUT / "logs"
FILES = OUT / "logs" / "files"          # the STEP and STL files between "engine" and "freecad": made again by every run, not kept in the repository
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t27"):
    sys.path.insert(0, str(_p))
SOURCE = os.environ.get("ROCKET_T27_SOURCE", "dev")
CODE = ("engine/rocketstudio/nozzle/*.py", "engine/rocketstudio/liquid/*.py", "engine/rocketstudio/io/*.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/design/mesh.py", "engine/rocketstudio/design/meshfiles.py", "engine/rocketstudio/design/scene3d.py",
        "engine/rocketstudio/examples.py", "engine/rocketstudio/reports/pictures.py", "engine/rocketstudio/help/*.py", "engine/rocketstudio/api/t9.py", "engine/rocketstudio/api/t26.py", "engine/rocketstudio/api/t27.py", "engine/rocketstudio/api/server.py", "engine/rocketstudio/api/session.py",
        "data/liquid/*.json", "data/nozzle/*.json", "data/help/*.json", "data/credibility/*.json", "engine/requirements.txt", "examples/*.rocketstudio", "examples/index.json", "app/ui/shell/js/pages/liquid*.js", "app/ui/shell/js/pages/nozzle*.js", "app/ui/shell/js/pages/sheet.js",
        "app/ui/shell/js/pages/drawing.js", "app/ui/shell/js/designer/view3d.js", "app/ui/shell/js/nav.js", "app/ui/shell/js/main.js", "app/ui/shell/css/*.css", "engine/tests/unit/test_t27_*.py", "engine/tests/unit/t27_helpers.py", "validation/cases/V-MOC-*/*", "tools/run_T27.py", "tools/t27/*")


def code_hash() -> str:
    """Hash of everything T27's measured numbers depend on (verify_T27 H1). POSIX path order, LF."""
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


def measure(name: str) -> tuple[str, dict, float, str]:
    """One part of parts.py, in a process of its own: (its name, what it measured, seconds, the traceback if it failed)."""
    import parts
    t = time.perf_counter()
    try:
        out, trace = dict(parts.PARTS)[name](), ""
    except Exception as exc:  # noqa: BLE001 - written down, the check then fails with it
        out, trace = {"error": f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:400]}, traceback.format_exc()
    return name, out, time.perf_counter() - t, trace


def stage_engine(only: list[str]) -> int:
    """All parts, or those named; as many at a time as there are processors, at most four. Those that measure time run alone, first."""
    import parts
    names = [n for n, _ in parts.PARTS]
    if unknown := [n for n in only if n not in names]:
        print(f"no such part: {', '.join(unknown)}\nparts: {' '.join(names)}")
        return 2
    eng, bad = (load("engine.json") if only else None) or {}, []
    if eng.get("source") != SOURCE:
        eng = {}
    eng.update(source=SOURCE, code_hash=code_hash(), date=time.strftime("%Y-%m-%dT%H:%M:%S"))
    todo = [n for n in names if not only or n in only]
    FILES.mkdir(parents=True, exist_ok=True)

    def keep(got: tuple[str, dict, float, str]) -> None:
        name, eng[name], seconds, trace = got
        err = LOGS / f"error_{name}.txt"
        err.unlink(missing_ok=True)
        if trace:
            bad.append(name)
            LOGS.mkdir(parents=True, exist_ok=True)
            err.write_text(trace.replace(str(Path.home()), "~"), encoding="utf-8")
        print(f"-- {name}: {seconds:.1f} s{' ERROR ' + eng[name]['error'] if trace else ''}", flush=True)
        save("engine.json", eng)
    for n in [n for n in todo if n in parts.ALONE]:
        with ProcessPoolExecutor(max_workers=1) as pool:
            keep(pool.submit(measure, n).result())
    with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1), max_tasks_per_child=1) as pool:
        for done in as_completed([pool.submit(measure, n) for n in todo if n not in parts.ALONE]):
            keep(done.result())
    print(f"engine: {len(todo) - len(bad)} parts measured{', failed: ' + ', '.join(bad) if bad else ''}")
    return 1 if bad else 0


def stage_freecad(args: list[str]) -> int:
    """FreeCAD's command line runs tools/t27/freecad_read.py on every STEP file; what it says goes to freecad.json."""
    if len(args) != 1:
        print("usage: run_T27.py freecad PROGRAM   (freecadcmd, or FreeCADCmd.exe)")
        return 2
    out = LOGS / "freecad_raw.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    env = {**os.environ, "T27_STEP_DIR": str(FILES), "T27_STEP_OUT": str(out)}
    p = subprocess.run([args[0], str(ROOT / "tools" / "t27" / "freecad_read.py")], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=1200, stdin=subprocess.DEVNULL)
    if not out.is_file():
        print(p.stdout[-1500:], p.stderr[-1500:])
        return 1
    got = json.loads(out.read_text(encoding="utf-8"))
    save("freecad.json", {"source": SOURCE, "code_hash": (load("engine.json") or {}).get("code_hash"), "date": time.strftime("%Y-%m-%dT%H:%M:%S"), **got})
    bad = [k for k, v in got["solids"].items() if v.get("error") or v.get("solids") != 1]
    print(f"{got['opened_with']}: {len(got['solids'])} STEP files read{', not one solid: ' + ', '.join(bad) if bad else ''}")
    return 1 if bad else 0


def stage_page(args: list[str]) -> int:
    """The page run against the development sidecar in this machine's own Chromium. The source is chrome-<source>, never the installed app's."""
    with tempfile.TemporaryDirectory(prefix="t27_user_") as user:
        (Path(user) / "online_data.json").write_text('{"enabled": false, "by": "run_T27"}', encoding="utf-8")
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
                r = subprocess.run(["node", str(ROOT / "tools" / "t27" / "e2e_T27.cjs"), "--url", url or "none", *([] if "--out" in args else ["--out", str(OUT)]), "--source", f"chrome-{SOURCE}", "--hash", code_hash(), *args], cwd=ROOT)
            finally:
                p.terminate()
                p.wait(30)
        log.write_text(re.sub(r"token=\S+", "token=...", log.read_text(encoding="utf-8", errors="replace")).replace(str(Path.home()), "~"), encoding="utf-8")
    return r.returncode


def stage_e2edata(_: list[str]) -> int:
    """The page run needs no made-up project: it starts engines of the app's own. Only the code it belongs to is written down for the installed app's run."""
    save("logs/e2e_inputs.json", {"code_hash": code_hash()})
    return 0


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items()}
    return f"[{len(v)} items]" if isinstance(v, list) and len(v) > 12 else [_slim(x) for x in v] if isinstance(v, list) else v


def stage_report(_: list[str]) -> int:
    eng, fc, ui = load("engine.json"), load("freecad.json"), load("ui.json")
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
         "measured_with": {"engine": (eng or {}).get("code_hash"), "freecad": (fc or {}).get("code_hash"), "ui": (ui or {}).get("code_hash")},
         "engine": _slim(eng or {}), "freecad": fc, "ui": {k: (ui or {}).get(k) for k in ("source", "console_errors", "external_requests", "stray_words", "page_switch", "contrast", "scale")}}
    stale = [n for n, h in m["measured_with"].items() if h != m["code_hash"]]
    if stale:                                                # the hash on the report must be the one the numbers were measured with
        m["code_hash"] = f"stale: {', '.join(stale)} measured with other code"
    save("metrics.json", m)
    import verify_T27 as V
    lines = ["# T27 results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
    for label, fn in V.checks(eng, fc, ui, m):
        if label.startswith("U1"):
            continue                                         # the unit tests run in verify_T27 itself
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        lines.append(f"| {label} | {'PASS' if ok is True else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:]))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "freecad": stage_freecad, "page": stage_page, "e2edata": stage_e2edata, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES or (len(argv) > 1 and argv[0] not in ("engine", "freecad", "page")):
        print("usage: run_T27.py env | engine [part ...] | freecad PROGRAM | page [args ...] | e2edata | report")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return STAGES[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
