"""run_T31: the measurements verify_T31 reads (results/T31/), in the cloud, on GitHub's Windows machines or on the laptop (PLAN 11.0 rule 3; ADR-034).

Stages (python tools/run_T31.py <stage>):
  env                    versions in the engine venv                                                              -> results/T31/env.json
  engine [part ...]      the parts of tools/t31/parts.py, all or the ones named ("api", "restore:l1-generic-h"), side by side; what was measured before with the same code
                         on the same kind of machine is kept                                                      -> results/T31/engine.json
  sizes FILE             the sizes of the Windows build, as tools/t31/built.py wrote them                         -> results/T31/sizes.json
  page [group ...]       development sidecars and this machine's Chromium run tools/t31/e2e_T31.cjs: the groups of its sections side by side, each with a sidecar of its own, the one that
                         takes times after them and alone; the groups not named are kept when the code is the same -> results/T31/ui.json, ui/*.png, video/*
  e2edata                the code hash that a page run in the installed app writes on its answers                  -> results/T31/logs/e2e_inputs.json
  join [FOLDER]          the groups of the page run (logs/ui_<group>.json) put together                            -> results/T31/ui.json
  videos [FOLDER]        the videos and pictures that the page run saved, read by PyAV (tools/t31/videos.py)       -> results/T31/videos.json
  webcodecs [FOLDER]     what the web view of that page run encoded (RQ18; counts for the installed app's only)    -> results/T31/webcodecs.json
                         FOLDER "installed": the run in the installed app on GitHub's machines, which have no graphics card; it stands beside the one that verify_T31 judges
  report                 metrics.json with the code hash, summary.md with one row per check
In the installed app the page run is started by run_T6.ps1 -Stage e2e, one group at a time (run_T31.ps1, GitHub's machines).
The source written is $ROCKET_T31_SOURCE: "cloud", "github-windows" or "laptop" (run_T31.ps1); anything else never counts. Each part runs on its own: a failing part is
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
OUT = ROOT / "results" / "T31"
LOGS = OUT / "logs"
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t31"):
    sys.path.insert(0, str(_p))
SOURCE = os.environ.get("ROCKET_T31_SOURCE", "dev")
CODE = ("engine/rocketstudio/explore/*.py", "engine/rocketstudio/flight/*.py", "engine/rocketstudio/cfd_host/*.py", "engine/rocketstudio/api/t31*.py", "engine/rocketstudio/api/t28.py", "engine/rocketstudio/api/worker.py", "engine/rocketstudio/api/engines.py",
        "engine/rocketstudio/api/server.py", "engine/rocketstudio/api/ui_routes.py", "engine/rocketstudio/api/session.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/solid/*.py", "engine/rocketstudio/hybrid/*.py", "engine/rocketstudio/liquid/*.py",
        "engine/rocketstudio/design/*.py", "engine/rocketstudio/aero/*.py", "engine/rocketstudio/recovery/*.py", "engine/rocketstudio/motors/*.py", "engine/rocketstudio/mc/*.py", "engine/rocketstudio/opt/*.py", "engine/rocketstudio/units/*.py",
        "engine/rocketstudio/help/*.py", "data/help/*.json", "engine/requirements.txt", "app/ui/shell/js/replay/*.js", "app/ui/shell/js/video/*.js", "app/ui/shell/js/cfd/*.js", "app/ui/shell/js/cfd/*.wgsl", "app/ui/shell/js/pages/explorer*.js",
        "app/ui/shell/js/pages/flight*.js", "app/ui/shell/js/pages/solid_burnback.js", "app/ui/shell/js/pages/flowfield*.js", "app/ui/shell/js/components/*.js", "app/ui/shell/js/designer/view3d.js", "app/ui/shell/js/*.js", "app/ui/shell/css/*.css",
        "app/ui/shell/vendor/manifest.json", "engine/tests/unit/test_t31_*.py", "engine/tests/unit/t31_helpers.py", "tools/run_T31.py", "tools/t31/*.py", "tools/t31/*.mjs", "tools/t31/*.cjs", "tools/t31/before.json", "tools/t31/history_before.sqlite")


def code_hash() -> str:
    """Hash of everything T31's measured numbers depend on (verify_T31 H1). POSIX path order, LF."""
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
    for d in ("numpy", "scipy", "pydantic", "pytest", "rocketpy", "av"):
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
    for some, together in (([n for n in todo if n not in alone], int(os.environ.get("ROCKET_T31_AT_ONCE") or min(4, os.cpu_count() or 1))), (alone, 1)):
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


def stage_sizes(args: list[str]) -> int:
    """{sidecar_bytes, installer_bytes, replay_in_build, video_writer_in_build, packages_as_before} of the Windows build."""
    d = json.loads(Path(args[0]).read_text(encoding="utf-8-sig"))
    save("sizes.json", {"source": SOURCE, "code_hash": code_hash(), **{k: d[k] for k in ("sidecar_bytes", "installer_bytes", "replay_in_build", "video_writer_in_build", "packages_as_before")}})
    return 0


# the sections of the page run, in groups that share nothing; "times" holds what is measured against the clock and runs alone
GROUPS = {"explorer": "empty,runs,inspector", "matrix": "correlogram", "replay": "replay,cameras", "state": "state,said", "video": "video,cancel,burn,noencoder", "flow": "flow", "flowvideo": "flowvideo", "look": "windows,contrast,keyboard", "times": "switch,clock,playback,canvases"}


def _page(group: str) -> int:
    """One group in this machine's own Chromium, against a development sidecar with a data folder of its own. The source is chrome-<source>, never the installed app's."""
    with tempfile.TemporaryDirectory(prefix="t31_user_", ignore_cleanup_errors=True) as user:
        (Path(user) / "online_data.json").write_text('{"enabled": false, "by": "run_T31"}', encoding="utf-8")
        LOGS.mkdir(parents=True, exist_ok=True)
        log, env = LOGS / f"sidecar_{group}.log", {**os.environ, "ROCKETSTUDIO_USER_DATA": user, "ROCKETSTUDIO_EXPORT_DIR": str(Path(user) / "exports"), "PYTHONPATH": str(ROOT / "engine")}
        with open(log, "wb") as f, open(LOGS / f"e2e_{group}.txt", "wb") as said:
            p = subprocess.Popen([sys.executable, "-u", "-m", "rocketstudio.api"], cwd=str(ROOT / "engine"), stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, env=env)
            try:
                url = None
                for _ in range(240):
                    m = re.search(r"open (http://127\.0\.0\.1:\d+/auth\?token=\S+)", log.read_text(encoding="utf-8", errors="replace"))
                    if m or p.poll() is not None:
                        url = m and m.group(1)
                        break
                    time.sleep(0.5)
                r = subprocess.run(["node", str(ROOT / "tools" / "t31" / "e2e_T31.cjs"), "--url", url or "none", "--out", str(OUT), "--ui", f"logs/ui_{group}.json", "--source", f"chrome-{SOURCE}", "--hash", code_hash(), "--only", os.environ.get("ROCKET_T31_ONLY") or GROUPS[group]],
                                   cwd=str(ROOT), stdout=said, stderr=subprocess.STDOUT)
            finally:
                p.terminate()
                p.wait(30)
        log.write_text(re.sub(r"token=\S+", "token=...", log.read_text(encoding="utf-8", errors="replace")).replace(str(Path.home()), "~"), encoding="utf-8")
    return r.returncode


def _join(a, b):
    """Two groups' answers as one: lists after each other, numbers added, a feature that failed once has failed."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a and b
    if isinstance(a, dict) and isinstance(b, dict):
        return {k: _join(a[k], b[k]) if k in a and k in b else a.get(k, b.get(k)) for k in [*a, *(k for k in b if k not in a)]}
    if isinstance(a, list) and isinstance(b, list):
        return a + b
    return a + b if isinstance(a, (int, float)) and isinstance(b, (int, float)) else a


def join_pages(now: str, where: str = "") -> dict:
    """ui.json out of the groups that this code ran; a group that is missing or stopped is named. `where`: a folder of results/T31 with the groups of another machine."""
    parts = {g: load(f"{where}logs/ui_{g}.json") for g in GROUPS}
    good = {g: d for g, d in parts.items() if d and not d.get("error") and d.get("code_hash") == now}
    ui: dict = {}
    for d in good.values():
        ui = _join(ui, {k: v for k, v in d.items() if k != "ci"}) if ui else d                  # GitHub's machines of one run are of one kind: the first one's name stays
    return {**ui, "code_hash": now, "groups": list(good), **({"missing": [g for g in GROUPS if g not in good]} if len(good) < len(GROUPS) else {})} if ui else {"error": "no group of the page run finished"}


def stage_page(args: list[str]) -> int:
    from concurrent.futures import ThreadPoolExecutor
    if unknown := [g for g in args if g not in GROUPS]:
        print(f"no such group: {', '.join(unknown)}\ngroups: {', '.join(GROUPS)}")
        return 2
    todo, t0 = [g for g in GROUPS if not args or g in args], time.perf_counter()
    with ThreadPoolExecutor(int(os.environ.get("ROCKET_T31_AT_ONCE") or min(3, os.cpu_count() or 1))) as pool:
        codes = dict(zip([g for g in todo if g != "times"], pool.map(_page, [g for g in todo if g != "times"])))
    if "times" in todo:
        codes["times"] = _page("times")
    ui = join_pages(code_hash())
    save("ui.json", ui)
    failed = [f"{i}: {x['name']}" for i, a in (ui.get("ids") or {}).items() for x in a if not x["ok"]]
    print(f"page: {', '.join(todo)} in {time.perf_counter() - t0:.0f} s; {sum(len(a) for a in (ui.get('ids') or {}).values())} assertions, {len(failed)} failed{''.join(chr(10) + '  failed: ' + f for f in failed)}")
    return max(codes.values(), default=0)


def stage_e2edata(_: list[str]) -> int:
    save("logs/e2e_inputs.json", {"code_hash": code_hash()})
    return 0


def _where(args: list[str]) -> str:
    """"installed": what GitHub's machines answered in the installed app stands in results/T31/installed, beside the run that verify_T31 judges."""
    return f"{args[0].strip('/')}/" if args else ""


def stage_join(args: list[str]) -> int:
    ui = join_pages(code_hash(), _where(args))
    save(f"{_where(args)}ui.json", ui)
    print(f"{_where(args)}ui.json: {ui.get('source')}, {len(ui.get('groups') or [])} of {len(GROUPS)} groups{'; missing: ' + ', '.join(ui['missing']) if ui.get('missing') else ''}")
    return 1 if ui.get("error") or ui.get("missing") else 0


def stage_webcodecs(args: list[str]) -> int:
    import webcodecs
    ui, vid = load(f"{_where(args)}ui.json") or {}, load(f"{_where(args)}videos.json") or {}
    save("webcodecs.json", {"source": ui.get("source"), "code_hash": ui.get("code_hash"), **({"ci": ui["ci"]} if ui.get("ci") else {}), **webcodecs.read(ui, vid)})
    return 0


def stage_videos(args: list[str]) -> int:
    import videos
    ui = load(f"{_where(args)}ui.json") or {}
    save(f"{_where(args)}videos.json", {"source": ui.get("source"), "code_hash": ui.get("code_hash"), **videos.read(ui, OUT / _where(args) / "video")})
    return 0


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items()}
    return f"[{len(v)} items]" if isinstance(v, list) and len(v) > 12 else [_slim(x) for x in v] if isinstance(v, list) else v


def stage_report(_: list[str]) -> int:
    eng, sz, ui, vid, wc = (load(f"{n}.json") for n in ("engine", "sizes", "ui", "videos", "webcodecs"))
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "measured_with": {n: (d or {}).get("code_hash") for n, d in (("engine", eng), ("sizes", sz), ("ui", ui), ("videos", vid), ("webcodecs", wc))},
         "engine": _slim(eng or {}), "sizes": sz or {}, "ui": {k: _slim((ui or {}).get(k)) for k in ("source", "console_errors", "external_requests", "stray_words", "page_switch", "contrast", "keyboard", "replay_scale", "clock", "playback", "canvases", "flow_frames")},
         "videos": _slim(vid or {}), "webcodecs": wc or {}}
    stale = [n for n, h in m["measured_with"].items() if h != m["code_hash"]]
    if stale:                                                # the hash on the report must be the one the numbers were measured with
        m["code_hash"] = f"stale: {', '.join(stale)} measured with other code"
    save("metrics.json", m)
    import verify_T31 as V
    def rows(ui, vid):
        out = {}
        for label, fn in V.checks(eng, sz, ui, vid, wc, m):
            if label.startswith("U1"):
                continue                                     # the unit tests run in verify_T31 itself
            try:
                ok, msg = fn()
            except Exception as exc:  # noqa: BLE001
                ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
            out[label] = f"{'PASS' if ok is True else 'FAIL'}: {str(msg).replace('|', '/')[:300]}"
        return out
    judged = rows(ui, vid)
    lines = ["# T31 results", "", f"Source: {SOURCE} · page {(ui or {}).get('source')} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|", *(f"| {k} | {v} |" for k, v in judged.items())]
    if there := load("installed/ui.json"):                   # the same page run in the installed app, on a machine without a graphics card
        other = rows(there, load("installed/videos.json"))
        lines += ["", f"The same page run in the installed app: {there.get('source')}, {there.get('webview')}, code {str(there.get('code_hash'))[:12]}", "", "| Check | Result |", "|---|---|", *(f"| {k} | {v} |" for k, v in other.items() if v != judged[k])]
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[6:]))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "sizes": stage_sizes, "page": stage_page, "e2edata": stage_e2edata, "join": stage_join, "videos": stage_videos, "webcodecs": stage_webcodecs, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES or (len(argv) > 1 and argv[0] not in ("engine", "sizes", "page", "join", "videos", "webcodecs")):
        print("usage: run_T31.py env | engine [part ...] | sizes FILE | page [group ...] | e2edata | join [FOLDER] | videos [FOLDER] | webcodecs [FOLDER] | report")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return STAGES[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
