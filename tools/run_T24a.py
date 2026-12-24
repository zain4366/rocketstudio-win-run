"""run_T24a: the measurements verify_T24a reads (results/T24a/), in the cloud, on GitHub's Windows machines or on the laptop (PLAN 11.0 rule 3; ADR-028).

Stages (python tools/run_T24a.py <stage>):
  env                 versions in the engine venv                                                      -> results/T24a/env.json
  engine [part ...]   every measured engine part (tools/t24a/parts.py), all or the ones named           -> results/T24a/engine.json
  e2edata             what the page run is given: a Challenge rocket without its eggs                    -> logs/e2e_inputs.json
  report              metrics.json with the code hash, summary.md with one row per check
The page run is tools/t24a/e2e_T24a.cjs (results/T24a/ui.json).
The source written is $ROCKET_T24A_SOURCE: "cloud", "github-windows" or "laptop" (run_T24a.ps1); anything else never counts. Each part runs on its
own: a failing part is recorded with its error and the others still run.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T24a"
LOGS = OUT / "logs"
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t24a", ROOT / "engine" / "tests" / "unit"):
    sys.path.insert(0, str(_p))
os.environ["PYTHONPATH"] = str(ROOT / "engine")          # the workers the engine starts find the package as the app's do
SOURCE = os.environ.get("ROCKET_T24A_SOURCE", "dev")
EXAMPLE = "knsb-dual-deploy"
CODE = ("engine/rocketstudio/**/*.py", "engine/requirements*.txt", "data/rules/*.json", "data/recovery/*.json", "data/help/*.json", "examples/*.rocketstudio",
        "engine/tests/unit/test_t24a_*.py", "engine/tests/unit/t24a_helpers.py", "tools/run_T24a.py", "tools/t24a/*",
        "app/ui/shell/index.html", "app/ui/shell/js/**/*.js", "app/ui/shell/css/*.css")


def code_hash() -> str:
    """Hash of everything T24a's measured numbers depend on (verify_T24a H1). POSIX path order, LF."""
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
    """Written without this computer's user folder in it: results are public."""
    (OUT / rel).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, indent=1, default=str, allow_nan=True)
    for home in {str(Path.home()), str(Path.home()).replace("\\", "\\\\"), Path.home().as_posix()}:
        if len(home) > 3:
            text = text.replace(home, "~")
    (OUT / rel).write_text(text + "\n", encoding="utf-8")


def stage_env(_: list[str]) -> int:
    from importlib.metadata import PackageNotFoundError, version
    env = {"source": SOURCE, "python": sys.version.split()[0]}
    for d in ("numpy", "scipy", "pydantic", "pytest", "reportlab", "rocketpy"):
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


def stage_e2edata(_: list[str]) -> int:
    """A rocket that follows the Challenge's rules but for its eggs, with a small Monte Carlo; the page run opens it, adds the eggs and solves."""
    import t24a_helpers as H
    from rocketstudio.io import project_file
    p = H.project(H.rocket(eggs=False), runs=60)
    p.project.name = "Challenge rocket"
    save("logs/e2e_inputs.json", {"code_hash": code_hash(), "example": EXAMPLE, "challenge": project_file.dumps(p)})
    print("e2e inputs: one Challenge rocket without its eggs")
    return 0


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items()}
    return f"[{len(v)} items]" if isinstance(v, list) and len(v) > 12 else [_slim(x) for x in v] if isinstance(v, list) else v


def stage_report(_: list[str]) -> int:
    eng, ui = load("engine.json"), load("ui.json")
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
         "measured_with": {"engine": (eng or {}).get("code_hash"), "ui": ((ui or {}).get("inputs") or {}).get("code_hash")},
         "engine": _slim(eng or {}), "ui": {k: (ui or {}).get(k) for k in ("source", "console_errors", "external_requests", "stray_words", "page_switch", "contrast")}}
    stale = [n for n, h in m["measured_with"].items() if h != m["code_hash"]]
    if stale:                                                # the hash on the report must be the one the numbers were measured with
        m["code_hash"] = f"stale: {', '.join(stale)} measured with other code"
    save("metrics.json", m)
    import verify_T24a as V
    lines = ["# T24a results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
    for label, fn in V.checks(eng, ui, m):
        if label.startswith("U1"):
            continue                                         # the unit tests run in verify_T24a itself
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        lines.append(f"| {label} | {'OPEN' if ok == V.OPEN else 'PASS' if ok else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:]))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "e2edata": stage_e2edata, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES or (len(argv) > 1 and argv[0] != "engine"):
        print("usage: run_T24a.py env | engine [part ...] | e2edata | report")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return STAGES[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
