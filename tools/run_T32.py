"""run_T32: the measurements verify_T32 reads (results/T32/), in the cloud, on GitHub's Windows machines or on the laptop (PLAN 11.0 rule 3; ADR-036).

Stages (python tools/run_T32.py <stage>):
  env                    versions in the engine venv                                                              -> results/T32/env.json
  engine [part ...]      the parts of tools/t32/parts.py, all or the ones named; the light ones side by side, the heavy ones alone; what the same code gave on the same kind of
                         machine before is kept                                                                   -> results/T32/engine.json
  coverage               the part that reads the plan and the records of every task, added to an engine.json of the same code from any machine: the public test repository
                         has neither, and nothing in it depends on the computer                                  -> results/T32/engine.json
  sizes FILE             the Windows build as tools/t32/built.py measured it                                      -> results/T32/sizes.json
  clean FILE             the clean install as tools/t32/clean_install.ps1 wrote it                                -> results/T32/clean.json
  capture                every page of the app with a packet capture (tools/t32/capture.py)                       -> results/T32/capture.json
  e2edata                the project with something on every page (tools/t32/filled.py), kept for this code        -> build/t32/e2e_inputs.json
  page [share ...]       tools/t32/e2e_T32.cjs in this machine's Chromium, each share against a sidecar of its own: a to d side by side, then e (how fast it is) alone; joined when all five
                         are there                                                                                 -> results/T32/parts/ui_*.json, ui.json, ui/*.png
  join FILE...           the shares of a page run that was split over several browsers                            -> results/T32/ui.json
  laptop_speed           the last part of the page run on the laptop: how fast it is with its graphics unit      -> results/T32/laptop_speed.json
  report                 metrics.json with the code hash, summary.md with one row per check
In the installed app the page run is started by run_T6.ps1 -Stage e2e (run_T32.ps1, GitHub's machines).
The source written is $ROCKET_T32_SOURCE: "cloud", "github-windows" or "laptop" (run_T32.ps1); anything else never counts. A part that fails is written down with its error and the others still run.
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
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T32"
LOGS = OUT / "logs"
INPUTS = ROOT / "build" / "t32" / "e2e_inputs.json"            # a work file of 4 MB, not a result
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t32"):
    sys.path.insert(0, str(_p))
SOURCE = os.environ.get("ROCKET_T32_SOURCE", "dev")
# everything the app is made of, for this is the release: the engine, its data, the page and the shell; and what measures it
CODE = ("engine/rocketstudio/**/*.py", "engine/requirements.txt", "data/**/*.json", "examples/*.json", "examples/*.rocketstudio", "examples/goldens/*.json", "shared/*.json", "app/ui/shell/index.html", "app/ui/shell/js/**/*.js", "app/ui/shell/css/*.css",
        "app/src-tauri/src/*.rs", "app/src-tauri/tauri.conf.json", "app/src-tauri/Cargo.toml", "engine/tests/unit/test_t32_*.py", "tools/run_T32.py", "tools/contrast_check.py", "tools/t32/*.py", "tools/t32/*.js", "tools/t32/*.cjs", "tools/t32/*.ps1", "tools/t32/before.json")


def code_hash() -> str:
    """Hash of everything T32's measured numbers depend on (verify_T32 Y1). POSIX path order, LF."""
    files = sorted({f for p in CODE for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts}, key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def load(rel: str):
    try:
        return json.loads((OUT / rel).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def save(rel: str, doc) -> None:
    (OUT / rel).parent.mkdir(parents=True, exist_ok=True)
    (OUT / rel).write_text(json.dumps(doc, indent=1, default=str, allow_nan=True) + "\n", encoding="utf-8")


def head(**more) -> dict:
    return {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"), **more}


def stage_env(_: list[str]) -> int:
    from importlib.metadata import PackageNotFoundError, version
    env = {"source": SOURCE, "python": sys.version.split()[0]}
    for d in ("numpy", "scipy", "pydantic", "pytest", "cea", "CoolProp", "rocketpy"):
        try:
            env[d] = version(d)
        except PackageNotFoundError:
            env[d] = None
    save("env.json", env)
    return 0


def measure(name: str) -> tuple[str, dict, float, str]:
    """One part in a process of its own: (its name, what it measured, seconds, the traceback if it failed)."""
    import parts
    t = time.perf_counter()
    try:
        out, trace = parts.PARTS[name](), ""
    except Exception as exc:  # noqa: BLE001 - written down, the check then fails with it
        out, trace = {"error": f"{type(exc).__name__}: {exc}"[:400]}, traceback.format_exc()
    return name, out, time.perf_counter() - t, trace


HEAVY = ("examples", "promised", "unchanged")          # each of them uses every core by itself


def stage_engine(only: list[str]) -> int:
    import parts
    if unknown := [n for n in only if n not in parts.PARTS]:
        print(f"no such part: {', '.join(unknown)}\nparts: {', '.join(parts.PARTS)}")
        return 2
    todo, now, bad, t0 = [n for n in parts.PARTS if (n in only if only else n != "coverage" or (ROOT / "PLAN.md").is_file())], code_hash(), [], time.perf_counter()
    old = load("parts/shares.json") or {}
    shares = old.get("shares") or {} if old.get("code_hash") == now and old.get("source") == SOURCE else {}
    LOGS.mkdir(parents=True, exist_ok=True)
    for some, together in (([n for n in todo if n not in HEAVY], min(4, os.cpu_count() or 1)), ([n for n in todo if n in HEAVY], 1)):
        if not some:
            continue
        with ProcessPoolExecutor(max_workers=together, max_tasks_per_child=1) as pool:
            for f in as_completed([pool.submit(measure, n) for n in some]):
                name, out, seconds, trace = f.result()
                shares[name] = out
                err = LOGS / f"error_{name}.txt"
                err.unlink(missing_ok=True)
                if trace:
                    bad.append(name)
                    err.write_text(trace.replace(str(Path.home()), "~"), encoding="utf-8")
                print(f"-- {name}: {seconds:.1f} s{' ERROR ' + out['error'] if trace else ''}", flush=True)
                save("parts/shares.json", {"source": SOURCE, "code_hash": now, "shares": shares})
    ex = shares.get("examples") or {}          # one share, two parts
    save("engine.json", {**head(), **{k: v for k, v in shares.items() if k != "examples"}, **({"goldens": ex, "tutorial_numbers": ex} if ex.get("error") else ex)})
    print(f"engine.json: {len(todo) - len(bad)} of {len(todo)} parts measured in {time.perf_counter() - t0:.0f} s{', failed: ' + ', '.join(bad) if bad else ''}; {len(parts.PARTS) - len(shares)} not measured yet")
    return 1 if bad else 0


def stage_coverage(_: list[str]) -> int:
    import parts
    eng = load("engine.json") or {}
    if eng.get("code_hash") != code_hash():
        print("engine.json is not of this code")
        return 1
    save("engine.json", {**eng, "coverage": {**parts.coverage(), "read_in": SOURCE}})
    return 0


def _take(name: str, keys: tuple[str, ...]):
    def stage(args: list[str]) -> int:
        d = json.loads(Path(args[0]).read_text(encoding="utf-8-sig"))
        save(f"{name}.json", {**head(), **{k: d.get(k) for k in keys}})
        return 0
    return stage


def stage_capture(_: list[str]) -> int:
    import capture
    d = capture.run(LOGS)
    keep = ("method", "control_packet_seen", "packets_off_machine", "named_exceptions", "first", "packets_seen", "pages", "seconds", "plugin_tried_to_connect", "mcp_server_on", "reports_written", "tour_errors", "external_requests_of_the_page", "error")
    save("capture.json", {**head(), **{k: d.get(k) for k in keep if k in d}})
    print(json.dumps({k: d.get(k) for k in keep if k in d}, indent=1)[:1800])
    return 1 if d.get("error") or d.get("tour_errors") else 0


def stage_e2edata(_: list[str]) -> int:
    now, f = code_hash(), INPUTS
    if (load(INPUTS) or {}).get("code_hash") == now:
        print(f"{f.name}: made before with this code")
        return 0
    import filled
    t = time.perf_counter()
    save(INPUTS, {"code_hash": now, "all": filled.filled(), "big": filled.big()})
    print(f"{f.name}: {f.stat().st_size / 1e6:.1f} MB in {time.perf_counter() - t:.0f} s")
    return 0


SHARES = ("a", "b", "c", "d", "e")


def _share(name: str, more: list[str]) -> int:
    """One share against a development sidecar with an empty user folder of its own. The source is chrome-<source>, never the installed app's."""
    with tempfile.TemporaryDirectory(prefix=f"t32_user_{name}_", ignore_cleanup_errors=True) as user:
        (Path(user) / "online_data.json").write_text('{"enabled": false, "by": "run_T32"}', encoding="utf-8")
        cmd = ["node", str(ROOT / "tools" / "t32" / "e2e_T32.cjs"), "--serve", sys.executable, "--user", user, "--out", str(OUT), "--share", name, "--source", f"chrome-{SOURCE}", "--hash", code_hash(), *more]
        with (LOGS / f"e2e_{name}.log").open("w", encoding="utf-8") as f:
            r = subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
    print("".join(line for line in (LOGS / f"e2e_{name}.log").read_text(encoding="utf-8").splitlines(keepends=True) if any(w in line for w in ("FAILED", "FEATURE", "stopped", "could not", "e2e_T32", "console:", "stray:"))), end="", flush=True)
    return r.returncode


def stage_page(args: list[str]) -> int:
    names = [x for x in args if x in SHARES] or list(SHARES)
    more = [x for x in args if x not in SHARES]
    LOGS.mkdir(parents=True, exist_ok=True)
    if bad := stage_e2edata([]):
        return bad
    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(lambda n: _share(n, more), [n for n in names if n != "e"]))
    codes += [_share("e", more)] if "e" in names else []           # how fast something is, is measured with nothing beside it
    files = [OUT / "parts" / f"ui_{n}.json" for n in SHARES]
    now = code_hash()
    if not more and all((load(f"parts/{f.name}") or {}).get("code_hash") == now for f in files):
        codes.append(stage_join([str(f) for f in files]))
    return max(codes)


def stage_laptop_speed(_: list[str]) -> int:
    d = load("parts/ui_e.json") or {}
    if not d.get("speed") or "webview2" not in str(d.get("source")):
        print("no part e of a page run in the installed app")
        return 1
    save("laptop_speed.json", {**head(), "measured_with": d["code_hash"], **d["speed"]})
    print(json.dumps({k: d["speed"].get(k) for k in ("renderer", "view_2d", "view_3d", "plot", "scatter", "flow")}, indent=1))
    return 0


def merge(a, b):
    """Two shares of a page run: tables are put together, lists joined, the worse of two counts kept."""
    if isinstance(a, dict) and isinstance(b, dict):
        return {k: merge(a[k], b[k]) if k in a and k in b else a.get(k, b.get(k)) for k in {**a, **b}}
    if isinstance(a, list) and isinstance(b, list):
        return a + [x for x in b if x not in a]
    if isinstance(a, bool) and isinstance(b, bool):
        return a and b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return max(a, b)
    return b if a is None else a


def stage_join(files: list[str]) -> int:
    docs = [json.loads(Path(f).read_text(encoding="utf-8")) for f in files]
    if len({(d["source"], d["code_hash"]) for d in docs}) != 1:
        print("the shares are not of the same code and place")
        return 1
    out = docs[0]
    for d in docs[1:]:
        out = {**merge(out, d), **{k: out[k] for k in ("source", "code_hash", "date")}}
    save("ui.json", out)
    return 0


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items()}
    return f"[{len(v)} items]" if isinstance(v, list) and len(v) > 12 else [_slim(x) for x in v] if isinstance(v, list) else v


RECORDS = ("engine", "sizes", "clean", "capture", "ui")


def stage_report(_: list[str]) -> int:
    docs = {n: load(f"{n}.json") for n in RECORDS}
    m = {**head(), "measured_with": {n: (d or {}).get("code_hash") for n, d in docs.items()}, "sources": {n: (d or {}).get("source") for n, d in docs.items()}, "engine": _slim(docs["engine"] or {}), "sizes": docs["sizes"] or {}, "clean": _slim(docs["clean"] or {}), "capture": docs["capture"] or {},
         "ui": {k: (docs["ui"] or {}).get(k) for k in ("source", "console_errors", "external_requests", "stray_words", "speed", "evaluate", "layout", "windows_contrast", "grids")}}
    stale = [n for n, h in m["measured_with"].items() if h != m["code_hash"]]
    if stale:                                                # the hash on the report must be the one the numbers were measured with
        m["code_hash"] = f"stale: {', '.join(stale)} measured with other code"
    save("metrics.json", m)
    import verify_T32 as V
    lines = ["# T32 results", "", f"Source: {', '.join(f'{n} {s}' for n, s in m['sources'].items())} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
    for label, fn in V.checks(*(docs[n] for n in ("engine", "sizes", "clean", "capture", "ui")), m):
        if label.startswith("U1"):
            continue                                         # the unit tests run in verify_T32 itself
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        lines.append(f"| {label} | {'PASS' if ok is True else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:]))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "coverage": stage_coverage, "sizes": _take("sizes", ("sidecar_bytes", "installer_bytes", "help_in_build", "examples_in_build", "version_in_build", "packages_as_before", "added", "gone", "left_out")),
          "clean": _take("clean", ("windows", "installer_sha256", "steps", "log")), "capture": stage_capture, "e2edata": stage_e2edata, "page": stage_page, "join": stage_join, "laptop_speed": stage_laptop_speed, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES or (len(argv) > 1 and argv[0] not in ("engine", "sizes", "clean", "page", "join")):
        print("usage: run_T32.py env | engine [part ...] | coverage | sizes FILE | clean FILE | capture | e2edata | page [share ...] [args ...] | join FILE... | laptop_speed | report")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return STAGES[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
