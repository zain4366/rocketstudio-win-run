"""run_T24: the measurements verify_T24 reads (results/T24/), in the cloud, on GitHub's Windows machines or on the laptop (PLAN 11.0 rule 3; ADR-024).

Stages (python tools/run_T24.py <stage>):
  env                 versions in the engine venv                                                      -> results/T24/env.json
  engine [part ...]   every measured engine part (tools/t24/parts.py), all or the ones named           -> results/T24/engine.json
  e2edata             what the page run is given: designs, a RockSim and a RASAero file made from other rockets -> build/T24_e2e, logs/e2e_inputs.json
  printed --mm X      the 100 mm bar of one template printed at 100 %, as measured with a ruler (verify_T24 P2)     -> results/T24/print.json
  report              metrics.json with the code hash, summary.md with one row per check
The page run is tools/t24/e2e_T24.cjs (results/T24/ui.json; with --fps the frame rate on this computer's screen, laptop_fps.json).
The source written is $ROCKET_T24_SOURCE: "cloud", "github-windows" or "laptop" (run_T24.ps1); anything else never counts. Each part runs on its
own: a failing part is recorded with its error and the others still run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T24"
LOGS = OUT / "logs"
E2E = ROOT / "build" / "T24_e2e"
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t24"):
    sys.path.insert(0, str(_p))
SOURCE = os.environ.get("ROCKET_T24_SOURCE", "dev")
CODE = ("engine/rocketstudio/design/*.py", "engine/rocketstudio/aero/*.py", "engine/rocketstudio/recovery/*.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/motors/*.py",
        "engine/rocketstudio/flight/fast3dof.py", "engine/rocketstudio/io/*.py", "engine/rocketstudio/reports/pdfdoc.py", "engine/rocketstudio/api/t13.py", "engine/rocketstudio/api/t24.py",
        "engine/rocketstudio/api/server.py", "engine/rocketstudio/api/session.py", "engine/rocketstudio/api/ui_routes.py", "engine/requirements.txt", "examples/*.rocketstudio",
        "engine/tests/unit/test_t24_*.py", "engine/tests/unit/t24_helpers.py", "tools/run_T24.py", "tools/t24/*",
        "app/ui/shell/js/pages/designer.js", "app/ui/shell/js/designer/*.js", "app/ui/shell/js/nav.js", "app/ui/shell/css/designer.css")


def code_hash() -> str:
    """Hash of everything T24's measured numbers depend on (verify_T24 H2). POSIX path order, LF."""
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
    for d in ("numpy", "scipy", "pydantic", "pytest", "pillow"):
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


def stage_e2edata(_: list[str]) -> int:
    """The page run draws these designs and imports these two files, which hold other rockets than the one on the page."""
    import designs
    from rocketstudio.design import live, model, mounts, rasaero, rocksim
    E2E.mkdir(parents=True, exist_ok=True)
    files = {}
    for key, mod, name, case in (("rkt", rocksim, "clustered.rkt", "clustered"), ("cdx1", rasaero, "l2.CDX1", "l2-generic-j")):
        d, ml = designs.case(case)
        x = mod.write(d) if key == "rkt" else mod.write(d, (mounts.link(d, ml)["motors"] if ml else None) or None)
        (E2E / name).write_bytes(x["data"])
        files[key] = {"path": f"build/T24_e2e/{name}", "from": case, "length_m": live.compute(model.clone(d), ml)["length_m"]}
    save("logs/e2e_inputs.json", {"code_hash": code_hash(), "example": "every-part", "motor": "generic:generic-h", "apogee_m": 700.0, "files": files,
                                  "designs": {"every-part": designs.study("every-part"), "big": designs.big()}})
    print(f"e2e inputs: two designs, {files['rkt']['path']} and {files['cdx1']['path']}")
    return 0


def stage_printed(argv: list[str]) -> int:
    a = argparse.ArgumentParser(prog="run_T24.py printed")
    a.add_argument("--mm", type=float, required=True, help="the length of the 100 mm bar on the paper, in millimetres")
    a.add_argument("--paper", default="A4", choices=("A4", "Letter"))
    a.add_argument("--note", default="")
    r = a.parse_args(argv)
    save("print.json", {"measured_mm": r.mm, "paper": r.paper, "note": r.note[:200], "date": time.strftime("%Y-%m-%dT%H:%M:%S")})
    print(f"print.json: the 100 mm bar measures {r.mm:g} mm")
    return 0


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items()}
    return f"[{len(v)} items]" if isinstance(v, list) and len(v) > 12 else [_slim(x) for x in v] if isinstance(v, list) else v


def stage_report(_: list[str]) -> int:
    eng, ui = load("engine.json"), load("ui.json")
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
         "measured_with": {"engine": (eng or {}).get("code_hash"), "ui": ((ui or {}).get("inputs") or {}).get("code_hash")},
         "engine": _slim(eng or {}), "ui": {k: (ui or {}).get(k) for k in ("source", "console_errors", "external_requests", "page_switch", "contrast", "view3d")}}
    stale = [n for n, h in m["measured_with"].items() if h != m["code_hash"]]
    if stale:                                                # the hash on the report must be the one the numbers were measured with
        m["code_hash"] = f"stale: {', '.join(stale)} measured with other code"
    save("metrics.json", m)
    import verify_T24 as V
    lines = ["# T24 results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
    for label, fn in V.checks(eng, ui, load("print.json"), load("laptop_fps.json"), m):
        if label.startswith("U1"):
            continue                                         # the unit tests run in verify_T24 itself
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        lines.append(f"| {label} | {'OPEN' if ok == V.OPEN else 'PASS' if ok else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:]))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "e2edata": stage_e2edata, "printed": stage_printed, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES or (len(argv) > 1 and argv[0] not in ("engine", "printed")):
        print("usage: run_T24.py env | engine [part ...] | e2edata | printed --mm X | report")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return STAGES[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
