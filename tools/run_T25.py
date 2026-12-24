"""run_T25: the measurements verify_T25 reads (results/T25/), in the cloud, on GitHub's Windows machines or on the laptop (PLAN 11.0 rule 3; ADR-025).

Stages (python tools/run_T25.py <stage>):
  env                 versions in the engine venv                                                      -> results/T25/env.json
  engine [part ...]   every measured engine part (tools/t25/parts.py), all or the ones named           -> results/T25/engine.json
  e2edata             what the page run is given: the copy a killed app left behind, a rocket, a static fire -> logs/e2e_inputs.json
  capture             every page, a plugin that tries to connect and the agent server, with a packet capture (tools/t25/capture.py) -> results/T25/capture.json
  report              metrics.json with the code hash, summary.md with one row per check
The page run is tools/t25/e2e_T25.cjs (results/T25/ui.json).
The source written is $ROCKET_T25_SOURCE: "cloud", "github-windows" or "laptop" (run_T25.ps1); anything else never counts. Each part runs on its
own: a failing part is recorded with its error and the others still run.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T25"
LOGS = OUT / "logs"
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t25", ROOT / "engine" / "tests" / "unit"):
    sys.path.insert(0, str(_p))
os.environ["PYTHONPATH"] = str(ROOT / "engine")          # the workers the engine starts find the package as the app's do
SOURCE = os.environ.get("ROCKET_T25_SOURCE", "dev")
EXAMPLE = "knsb-dual-deploy"
CODE = ("engine/rocketstudio/**/*.py", "engine/requirements*.txt", "data/plugins/*.py", "data/rules/*.json", "data/help/search.json", "examples/*.rocketstudio", "docs/notebooks/*.ipynb", "docs/plugins.md",
        "engine/tests/unit/test_t25_*.py", "engine/tests/unit/t25_helpers.py", "tools/run_T25.py", "tools/t25/*",
        "app/ui/shell/index.html", "app/ui/shell/js/**/*.js", "app/ui/shell/css/*.css")


def code_hash() -> str:
    """Hash of everything T25's measured numbers depend on (verify_T25 H2). POSIX path order, LF."""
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
    for d in ("numpy", "scipy", "pydantic", "pytest", "reportlab", "rocketpy", "pandas", "matplotlib"):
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
    """The copy of an app that was killed: a process of its own opens the example, changes the rail, writes the copy and dies without a goodbye."""
    from types import SimpleNamespace

    import parts
    rail, name = 3.125, "Work before the crash"
    code = ("import os, sys\nsys.path.insert(0, sys.argv[1])\nfrom rocketstudio.api.session import ProjectSession\nfrom rocketstudio.core.autosave import Autosave\n"
            "s = ProjectSession()\ns.open_text(open(sys.argv[2], encoding='utf-8').read(), 'x.rocketstudio')\ns.path = None\ns.project.project.name = sys.argv[4]\n"
            "env = dict(s.inputs_of('environment'))\nenv['rail'] = {**env['rail'], 'length_m': float(sys.argv[5])}\ns.set_inputs('environment', inputs=env)\n"
            "a = Autosave(s, sys.argv[3])\nassert a.write()\nos._exit(9)\n")
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([sys.executable, "-c", code, str(ROOT / "engine"), str(ROOT / "examples" / f"{EXAMPLE}.rocketstudio"), tmp, name, repr(rail)], capture_output=True, text=True, timeout=120)
        files = [{"name": f.name, "base64": base64.b64encode(f.read_bytes()).decode("ascii")} for f in sorted((Path(tmp) / "autosave").glob("*"))]
        if r.returncode != 9 or not any(f["name"].endswith(".copy") for f in files):
            print(r.stderr[-1500:])
            return 1
    from rocketstudio.io import project_file
    design = project_file.loads((ROOT / "examples" / f"{EXAMPLE}.rocketstudio").read_text(encoding="utf-8")).modules["design"].inputs
    with parts.app() as box:
        import t25_helpers as H
        H.open_example(box, EXAMPLE)
        H.solve_every(box)
        text = H.static_fire(SimpleNamespace(sc=box.sc, req=box.req))
        mapping = box.req("POST", "/v1/testdata/sniff", {"text": text})[1]["proposed_mapping"]
    save("logs/e2e_inputs.json", {"code_hash": code_hash(), "example": EXAMPLE, "recovery": {"name": name, "rail_length_m": rail, "files": files}, "design": json.loads(json.dumps(design, default=str)),
                                  "static_fire": {"text": text, "name": "Static fire 1", "mapping": mapping, "motor": {"throat_diameter_m": 0.0118, "propellant_mass_kg": 0.7287}}})
    print(f"e2e inputs: a copy of a killed app ({len(files)} files), one rocket, one static fire")
    return 0


def stage_capture(argv: list[str]) -> int:
    import capture
    return capture.main(argv, SOURCE, save, code_hash())


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items()}
    return f"[{len(v)} items]" if isinstance(v, list) and len(v) > 12 else [_slim(x) for x in v] if isinstance(v, list) else v


def stage_report(_: list[str]) -> int:
    eng, ui, cap = load("engine.json"), load("ui.json"), load("capture.json")
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
         "measured_with": {"engine": (eng or {}).get("code_hash"), "ui": ((ui or {}).get("inputs") or {}).get("code_hash"), "capture": (cap or {}).get("code_hash")},
         "engine": _slim(eng or {}), "ui": {k: (ui or {}).get(k) for k in ("source", "console_errors", "external_requests", "stray_words", "page_switch", "contrast")}, "capture": _slim(cap or {})}
    stale = [n for n, h in m["measured_with"].items() if h != m["code_hash"]]
    if stale:                                                # the hash on the report must be the one the numbers were measured with
        m["code_hash"] = f"stale: {', '.join(stale)} measured with other code"
    save("metrics.json", m)
    import verify_T25 as V
    lines = ["# T25 results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
    for label, fn in V.checks(eng, ui, cap, m):
        if label.startswith("U1"):
            continue                                         # the unit tests run in verify_T25 itself
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        lines.append(f"| {label} | {'OPEN' if ok == V.OPEN else 'PASS' if ok else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:]))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "e2edata": stage_e2edata, "capture": stage_capture, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES or (len(argv) > 1 and argv[0] not in ("engine", "capture")):
        print("usage: run_T25.py env | engine [part ...] | e2edata | capture [options] | report")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return STAGES[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
