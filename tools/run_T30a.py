"""run_T30a: the measurements verify_T30a reads (results/T30a/), in the cloud, on GitHub's Windows machines or on the laptop (PLAN 11.0 rule 3; ADR-035).

Stages (python tools/run_T30a.py <stage>):
  env                    versions in the engine venv                                                              -> results/T30a/env.json
  engine [part ...]      the parts of tools/t30a/parts.py, all or the ones named ("api", "flight:l1-generic-h text"), side by side, the ones that measure the pace alone at the end; what was measured
                         before with the same code on the same kind of machine is kept                            -> results/T30a/engine.json
                         $ROCKET_PYMAVLINK: a Python with pymavlink (a check only, never in the app); $ROCKET_PORT_PAIR: a com0com pair on Windows, the board's end first (tools/t30a/port_pair.ps1)
  capture                every page and a test in the loop-back with a packet capture (tools/t25/capture.py)      -> results/T30a/capture.json
  sizes FILE             the sizes of the Windows build, as tools/t30a/built.py wrote them                        -> results/T30a/sizes.json
  e2edata                projects with a finished test for the page run                                           -> results/T30a/logs/e2e_inputs.json
  page [args ...]        the development sidecar and this machine's Chromium run tools/t30a/e2e_T30a.cjs          -> results/T30a/ui.json, ui/*.png
  report                 metrics.json with the code hash, summary.md with one row per check
In the installed app the page run is started by run_T6.ps1 -Stage e2e (run_T30a.ps1, GitHub's machines).
The source written is $ROCKET_T30A_SOURCE: "cloud", "github-windows" or "laptop" (run_T30a.ps1); anything else never counts. Each part runs on its own: a failing part is
recorded with its error and the others still run.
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
OUT = ROOT / "results" / "T30a"
LOGS = OUT / "logs"
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t30a"):
    sys.path.insert(0, str(_p))
SOURCE = os.environ.get("ROCKET_T30A_SOURCE", "dev")
CODE = ("engine/rocketstudio/bench/*.py", "engine/rocketstudio/api/t30a.py", "engine/rocketstudio/api/t30.py", "engine/rocketstudio/api/worker.py", "engine/rocketstudio/api/engines.py", "engine/rocketstudio/api/server.py",
        "engine/rocketstudio/api/session.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/design/*.py", "engine/rocketstudio/aero/*.py", "engine/rocketstudio/flight/*.py", "engine/rocketstudio/recovery/*.py",
        "engine/rocketstudio/motors/*.py", "engine/rocketstudio/units/*.py", "engine/rocketstudio/help/*.py", "engine/rocketstudio/mcp/*.py", "data/help/*.json", "data/credibility/*.json", "engine/requirements.txt",
        "app/ui/shell/js/pages/bench*.js", "app/ui/shell/js/pages/flight_3d.js", "app/ui/shell/js/pages/flight_extras.js", "app/ui/shell/js/components/*.js", "app/ui/shell/js/nav.js", "app/ui/shell/js/main.js", "app/ui/shell/js/tour.js",
        "app/ui/shell/css/*.css", "app/sidecar/*.spec", "engine/tests/unit/test_t30a_*.py", "engine/tests/unit/t30a_helpers.py", "tools/run_T30a.py", "tools/t30a/*.py", "tools/t30a/*.cjs", "tools/t30a/before.json", "tools/t25/capture.py")


def code_hash() -> str:
    """Hash of everything T30a's measured numbers depend on (verify_T30a H1). POSIX path order, LF."""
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
    for d in ("numpy", "scipy", "pydantic", "pytest", "pyserial", "psutil", "rocketpy"):
        try:
            env[d] = version(d)
        except PackageNotFoundError:
            env[d] = None
    save("env.json", env)
    return 0


def measure(name: str) -> tuple[str, dict, float, str]:
    """One share of parts.py in a process of its own: (its name, what it measured, seconds, the traceback if it failed)."""
    import parts
    t = time.perf_counter()
    try:
        out, trace = dict(parts.PARTS)[name](), ""
    except Exception as exc:  # noqa: BLE001 - written down, the check then fails with it
        out, trace = {"error": f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:400]}, traceback.format_exc()
    return name, out, time.perf_counter() - t, trace


def _measured(names: list[str], at_a_time: int):
    if not names:
        return
    with ProcessPoolExecutor(max_workers=at_a_time, max_tasks_per_child=1) as pool:
        for done in as_completed([pool.submit(measure, n) for n in names]):
            yield done.result()


def stage_engine(only: list[str]) -> int:
    """All shares, or those named (a part names all its shares). What other code or another kind of machine measured before is not kept."""
    import parts
    names = [n for n, _ in parts.PARTS]
    todo = [n for n in names if not only or n in only or n.partition(":")[0] in only]
    if unknown := [q for q in only if q not in names and not any(n.partition(":")[0] == q for n in names)]:
        print(f"no such part: {', '.join(unknown)}\nparts: {', '.join(names)}")
        return 2
    now, bad, t0 = code_hash(), [], time.perf_counter()
    old = load("logs/shares.json") or {}
    shares = old.get("shares") or {} if old.get("code_hash") == now and old.get("source") == SOURCE else {}
    LOGS.mkdir(parents=True, exist_ok=True)
    alone = [n for n in todo if n in parts.ALONE]
    for some, together in (([n for n in todo if n not in alone], int(os.environ.get("ROCKET_T30A_AT_ONCE") or min(4, os.cpu_count() or 1))), (alone, 1)):
        for name, out, seconds, trace in _measured(some, together):
            shares[name] = out
            err = LOGS / f"error_{re.sub('[^a-z0-9_-]+', '_', name.lower())[:60]}.txt"
            err.unlink(missing_ok=True)
            if trace:
                bad.append(name)
                err.write_text(trace.replace(str(Path.home()), "~"), encoding="utf-8")
            wrong = list(out.get("wrong") or {})
            print(f"-- {name}: {seconds:.1f} s{' ERROR ' + out['error'] if trace else ''}{' WRONG ' + ', '.join(wrong) if wrong else ''}", flush=True)
            save("logs/shares.json", {"source": SOURCE, "code_hash": now, "shares": shares})
    save("engine.json", {"source": SOURCE, "code_hash": now, "date": time.strftime("%Y-%m-%dT%H:%M:%S"), **parts.join({n: shares[n] for n in names if n in shares})})
    print(f"engine.json: {len(todo) - len(bad)} of {len(todo)} shares measured in {time.perf_counter() - t0:.0f} s{', failed: ' + ', '.join(bad) if bad else ''}; {len(names) - len(shares)} not measured yet")
    return 1 if bad else 0


def stage_capture(argv: list[str]) -> int:
    sys.path.insert(0, str(ROOT / "tools" / "t25"))
    import capture
    return capture.main(argv, SOURCE, save, code_hash())


SIZES = ("sidecar_bytes", "installer_bytes", "added", "gone", "serial_network_modules", "bench_in_build", "ports_listed_in_build")


def stage_sizes(args: list[str]) -> int:
    """What tools/t30a/built.py found in the Windows build."""
    d = json.loads(Path(args[0]).read_text(encoding="utf-8-sig"))
    save("sizes.json", {"source": SOURCE, "code_hash": code_hash(), **{k: d[k] for k in SIZES}})
    return 0


def stage_e2edata(_: list[str]) -> int:
    """Projects with a solved flight and a kept test, for the parts of the page run that look at results: the switch times, the window sizes, the contrast and the keyboard."""
    import parts
    docs = parts.finished_projects()
    name = json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]          # may change; not in a result file (verify_T0 C4)
    save("logs/e2e_inputs.json", {"code_hash": code_hash(), **{k: text.replace(name, "the app") for k, text in docs.items()}})
    return 0


def stage_page(args: list[str]) -> int:
    """The page run against the development sidecar in this machine's own Chromium. The source is chrome-<source>, never the installed app's."""
    with tempfile.TemporaryDirectory(prefix="t30a_user_") as user:
        (Path(user) / "online_data.json").write_text('{"enabled": false, "by": "run_T30a"}', encoding="utf-8")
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
                r = subprocess.run(["node", str(ROOT / "tools" / "t30a" / "e2e_T30a.cjs"), "--url", url or "none", *([] if "--out" in args else ["--out", str(OUT)]), "--source", f"chrome-{SOURCE}", "--hash", code_hash(), *([] if "--inputs" in args else ["--inputs", str(LOGS / "e2e_inputs.json")]), *args], cwd=ROOT)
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
    eng, cap, sz, ui = (load(f"{n}.json") for n in ("engine", "capture", "sizes", "ui"))
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
         "measured_with": {"engine": (eng or {}).get("code_hash"), "capture": (cap or {}).get("code_hash"), "sizes": (sz or {}).get("code_hash"), "ui": (ui or {}).get("code_hash")},
         "engine": _slim(eng or {}), "capture": _slim(cap or {}), "sizes": sz or {}, "ui": {k: (ui or {}).get(k) for k in ("source", "console_errors", "external_requests", "stray_words", "page_switch", "while_running", "contrast", "keyboard", "scale")}}
    stale = [n for n, h in m["measured_with"].items() if h != m["code_hash"]]
    if stale:                                                # the hash on the report must be the one the numbers were measured with
        m["code_hash"] = f"stale: {', '.join(stale)} measured with other code"
    save("metrics.json", m)
    import verify_T30a as V
    lines = ["# T30a results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
    for label, fn in V.checks(eng, cap, sz, ui, m):
        if label.startswith("U1"):
            continue                                         # the unit tests run in verify_T30a itself
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        lines.append(f"| {label} | {'PASS' if ok is True else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:]))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "capture": stage_capture, "sizes": stage_sizes, "e2edata": stage_e2edata, "page": stage_page, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES or (len(argv) > 1 and argv[0] not in ("engine", "capture", "sizes", "page")):
        print("usage: run_T30a.py env | engine [part ...] | capture | sizes FILE | e2edata | page [args ...] | report")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return STAGES[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
