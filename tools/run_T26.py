"""run_T26: the measurements verify_T26 reads (results/T26/), in the cloud, on GitHub's Windows machines or on the laptop (PLAN 11.0 rule 3; ADR-029).

Stages (python tools/run_T26.py <stage>):
  env                 versions in the engine venv                                                      -> results/T26/env.json
  engine [part ...]   every measured part (tools/t26/parts.py), all or the ones named                    -> results/T26/engine.json
  report              metrics.json with the code hash, summary.md with one row per check
There is no page run: the liquid pages are T27.
The source written is $ROCKET_T26_SOURCE: "cloud", "github-windows" or "laptop" (run_T26.ps1); anything else never counts. Each part runs on its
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
OUT = ROOT / "results" / "T26"
LOGS = OUT / "logs"
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t26"):
    sys.path.insert(0, str(_p))
SOURCE = os.environ.get("ROCKET_T26_SOURCE", "dev")
CODE = ("engine/rocketstudio/liquid/*.py", "engine/rocketstudio/thermo/*.py", "engine/rocketstudio/propellants/*.py", "engine/rocketstudio/nozzle/*.py", "engine/rocketstudio/hybrid/*.py",
        "engine/rocketstudio/core/*.py", "engine/rocketstudio/design/build.py", "engine/rocketstudio/io/*.py", "engine/rocketstudio/reports/full.py", "engine/rocketstudio/api/t26.py", "engine/rocketstudio/api/t24.py",
        "engine/rocketstudio/api/server.py", "engine/rocketstudio/api/session.py", "engine/rocketstudio/cli/*.py", "data/liquid/*.json", "data/propellants/*.json", "data/materials.json", "engine/requirements.txt",
        "examples/*.rocketstudio", "engine/tests/unit/test_t26_*.py", "engine/tests/unit/t26_helpers.py", "validation/cases/V-LIQ-*/*", "tools/run_T26.py", "tools/t26/*")


def code_hash() -> str:
    """Hash of everything T26's measured numbers depend on (verify_T26 H). POSIX path order, LF."""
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
    """All parts, or those named; as many at a time as there are processors, at most four."""
    import parts
    names = [n for n, _ in parts.PARTS]
    if unknown := [n for n in only if n not in names]:
        print(f"no such part: {', '.join(unknown)}\nparts: {' '.join(names)}")
        return 2
    eng, bad = (load("engine.json") if only else None) or {}, []
    if eng.get("source") != SOURCE:
        eng = {}
    eng.update(source=SOURCE, code_hash=code_hash(), date=time.strftime("%Y-%m-%dT%H:%M:%S"))
    with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        for done in as_completed([pool.submit(measure, n) for n in names if not only or n in only]):
            name, eng[name], seconds, trace = done.result()
            err = LOGS / f"error_{name}.txt"
            err.unlink(missing_ok=True)
            if trace:
                bad.append(name)
                LOGS.mkdir(parents=True, exist_ok=True)
                err.write_text(trace.replace(str(Path.home()), "~"), encoding="utf-8")
            print(f"-- {name}: {seconds:.1f} s{' ERROR ' + eng[name]['error'] if trace else ''}", flush=True)
            save("engine.json", eng)
    print(f"engine: {len(names if not only else only) - len(bad)} parts measured{', failed: ' + ', '.join(bad) if bad else ''}")
    return 1 if bad else 0


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items()}
    return f"[{len(v)} items]" if isinstance(v, list) and len(v) > 12 else [_slim(x) for x in v] if isinstance(v, list) else v


def stage_report(_: list[str]) -> int:
    eng = load("engine.json")
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "measured_with": {"engine": (eng or {}).get("code_hash")}, "engine": _slim(eng or {})}
    stale = [n for n, h in m["measured_with"].items() if h != m["code_hash"]]
    if stale:                                                # the hash on the report must be the one the numbers were measured with
        m["code_hash"] = f"stale: {', '.join(stale)} measured with other code"
    save("metrics.json", m)
    import verify_T26 as V
    lines = ["# T26 results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
    for label, fn in V.checks(eng, m):
        if label.startswith("U1"):
            continue                                         # the unit tests run in verify_T26 itself
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        lines.append(f"| {label} | {'PASS' if ok is True else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:]))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES or (len(argv) > 1 and argv[0] != "engine"):
        print("usage: run_T26.py env | engine [part ...] | report")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return STAGES[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
