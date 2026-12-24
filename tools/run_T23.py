"""run_T23: the measurements verify_T23 reads (results/T23/), on the laptop (PLAN 11.0 rule 3; ADR-023).

Stages (python tools/run_T23.py <stage>):
  env                 versions in the engine venv                                                      -> results/T23/env.json
  golden              the three-stage example's golden, seeded once on the laptop (QA-01)              -> examples/goldens/three-stage-model.json
  engine [part ...]   every measured engine part (tools/t23/parts.py), all or the ones named           -> results/T23/engine.json
  online [name ...]   the five download buttons, pressed once each with the internet on, and what other people's libraries read in the
                      same bytes (tools/t23/online.py); hrrr gfs era5 sounding terrain                 -> results/T23/online.json
  e2edata             what the page run is given (an altimeter log, the same one without its header)   -> build/T23_e2e, logs/e2e_inputs.json
  report              metrics.json with the code hash, summary.md with one row per check
The page run is tools/t23/e2e_T23.cjs (results/T23/ui.json), the capture tools/t23/tour_T23.ps1. tools/t23/fetch_dev.py must have run once.
The source written is $ROCKET_T23_SOURCE ("laptop" from run_T23.ps1); anything else never counts (verify_T23 T1). Each part runs on its own: a
failing part is recorded with its error and the others still run.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T23"
LOGS = OUT / "logs"
E2E = ROOT / "build" / "T23_e2e"
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t23"):
    sys.path.insert(0, str(_p))
SOURCE = os.environ.get("ROCKET_T23_SOURCE", "dev")
CODE = ("engine/rocketstudio/flight/*.py", "engine/rocketstudio/weather/*.py", "engine/rocketstudio/net/*.py", "engine/rocketstudio/design/*.py",
        "engine/rocketstudio/aero/*.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/motors/*.py", "engine/rocketstudio/recovery/*.py",
        "engine/rocketstudio/api/t10.py", "engine/rocketstudio/api/t13.py", "engine/rocketstudio/api/t15.py", "engine/rocketstudio/api/t23.py",
        "engine/rocketstudio/api/server.py", "engine/rocketstudio/api/session.py", "engine/rocketstudio/api/worker.py", "engine/requirements.txt",
        "data/flight/*", "examples/index.json", "examples/l1-generic-h.rocketstudio", "examples/l2-generic-j.rocketstudio",
        "examples/three-stage-model.rocketstudio", "validation/cases/V-FLT-30/*", "validation/flight_ext/**/*", "engine/tests/unit/test_t23_*.py",
        "engine/tests/unit/t23_helpers.py", "engine/tests/unit/t15_helpers.py", "engine/tests/unit/t14_helpers.py", "tools/run_T23.py", "tools/t23/*",
        "app/ui/shell/js/pages/flight*.js", "app/ui/shell/js/pages/designer.js", "app/ui/shell/js/designer/*.js", "app/ui/shell/js/nav.js",
        "app/ui/shell/js/tour.js", "app/ui/shell/css/components.css")


def code_hash() -> str:
    """Hash of everything T23's measured numbers depend on (verify_T23 H2). POSIX path order, LF."""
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


def _start(rel: str, source: str, keep: bool) -> dict:
    """The file to write into: a fresh one, or the one that is there when only some parts are measured again on the same computer."""
    doc = (load(rel) if keep else None) or {}
    if doc.get("source") != source:
        doc = {}
    doc.update(source=source, code_hash=code_hash(), date=time.strftime("%Y-%m-%dT%H:%M:%S"))
    return doc


def stage_env(_: list[str]) -> int:
    from importlib.metadata import PackageNotFoundError, version
    env = {"source": SOURCE, "python": sys.version.split()[0]}
    for d in ("rocketpy", "numpy", "scipy", "pydantic", "netCDF4", "pillow"):
        try:
            env[d] = version(d)
        except PackageNotFoundError:
            env[d] = None
    save("env.json", env)
    return 0


def stage_golden(_: list[str]) -> int:
    import parts
    try:
        return parts.seed_golden()
    finally:
        parts.close()


def stage_engine(only: list[str]) -> int:
    import parts
    names = [n for n, _ in parts.PARTS]
    if unknown := [n for n in only if n not in names]:
        print(f"no such part: {', '.join(unknown)}\nparts: {' '.join(names)}")
        return 2
    eng, bad = _start("engine.json", SOURCE, bool(only)), []
    try:
        for name, fn in parts.PARTS:
            if only and name not in only:
                continue
            t = time.perf_counter()
            print(f"-- {name}", flush=True)
            err = LOGS / f"error_{name}.txt"
            err.unlink(missing_ok=True)
            try:
                eng[name] = fn()
            except Exception as exc:  # noqa: BLE001 - written down, the check then fails with it
                eng[name] = {"error": f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:400]}
                bad.append(name)
                LOGS.mkdir(parents=True, exist_ok=True)
                err.write_text(traceback.format_exc().replace(str(Path.home()), "~"), encoding="utf-8")
            print(f"   {time.perf_counter() - t:.1f} s{' ERROR ' + eng[name]['error'] if name in bad else ''}", flush=True)
            save("engine.json", eng)
    finally:
        parts.close()
    print(f"engine: {len(names if not only else only) - len(bad)} parts measured{', failed: ' + ', '.join(bad) if bad else ''}")
    return 1 if bad else 0


def stage_online(only: list[str]) -> int:
    import online
    import parts
    names = [a[0] for a in online.ASK]
    if unknown := [n for n in only if n not in names]:
        print(f"no such download: {', '.join(unknown)}\ndownloads: {' '.join(names)}")
        return 2
    doc = _start("online.json", f"{SOURCE}-online", bool(only))

    def keep(key: str, value) -> None:
        doc[key] = {**(doc.get(key) or {}), **value} if key == "requests" else value
        save("online.json", doc)
    try:
        online.run(keep, only or None)
    finally:
        parts.close()
    return 1 if any((doc.get(n) or {"error": 1}).get("error") for n in (only or names)) else 0


def stage_e2edata(_: list[str]) -> int:
    """The page run imports a real altimeter log as its maker's program wrote it, and the same file without its header, whose columns have to
    be named by hand. The log is one of those that may be copied (validation/flight_ext/logs)."""
    import fetch_logs
    import log_variants
    from rocketstudio.flight import logs
    E2E.mkdir(parents=True, exist_ok=True)
    for s in fetch_logs.sources():
        if not s["in_repository"] or not log_variants.by_hand(s):
            continue
        raw = fetch_logs.load(s, None)
        bare = log_variants.variant(s, raw, "no_header")
        try:
            logs.read(bare)
        except logs.LogError as exc:
            if exc.code != "NEEDS_MAPPING":
                continue
        else:
            continue                                         # recognised without its header: nothing to do by hand
        whole = logs.read(raw)
        (E2E / "log.csv").write_bytes(raw)
        (E2E / "log_no_header.csv").write_bytes(bare)
        save("logs/e2e_inputs.json", {"code_hash": code_hash(), "log_id": s["id"], "maker": whole.maker, "max_height_m": whole.summary()["max_height_m"],
                                      "rows": whole.rows_read, "log": "build/T23_e2e/log.csv", "no_header": "build/T23_e2e/log_no_header.csv",
                                      "mapping": log_variants.by_hand(s), "example": "three-stage-model", "note": f"a real altimeter log, {s.get('licence', '')}"})
        print(f"e2e inputs: {s['id']} ({whole.maker}), with and without its header")
        return 0
    print("e2e inputs: no log in the repository needs its columns named by hand")
    return 1


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items() if k not in ("levels", "summary", "warnings")}
    return f"[{len(v)} items]" if isinstance(v, list) and len(v) > 12 else [_slim(x) for x in v] if isinstance(v, list) else v


def stage_report(_: list[str]) -> int:
    eng, online, ui = load("engine.json"), load("online.json"), load("ui.json")
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
         "measured_with": {n: (d or {}).get("code_hash") for n, d in (("engine", eng), ("online", online))},
         "engine": _slim(eng or {}), "online": _slim(online or {}), "ui": {k: (ui or {}).get(k) for k in ("source", "console_errors", "external_requests", "page_switch", "contrast")}}
    stale = [n for n, h in m["measured_with"].items() if h != m["code_hash"]]
    if stale:                                                # the hash on the report must be the one the numbers were measured with
        m["code_hash"] = f"stale: {', '.join(stale)} measured with other code"
    save("metrics.json", m)
    import verify_T23 as V
    lines = ["# T23 results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
    for label, fn in V.checks(eng, online, ui, load("logs/offline/offline_check_app.json"), load("logs/offline/tour_report.json"), m):
        if label.startswith("U1"):
            continue                                         # the unit tests run in verify_T23 itself
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        lines.append(f"| {label} | {'PASS' if ok else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:]))
    return 0


STAGES = {"env": stage_env, "golden": stage_golden, "engine": stage_engine, "online": stage_online, "e2edata": stage_e2edata, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES or (len(argv) > 1 and argv[0] not in ("engine", "online")):
        print("usage: run_T23.py env | golden | engine [part ...] | online [name ...] | e2edata | report")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return STAGES[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
