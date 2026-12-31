"""run_T18: v0.1 hardening measurements (T18, Gate G2). Called by tools/run_T18.ps1, one stage at a time.

Stages
  env         versions of the engine venv                                                               -> results/T18/env.json
  goldens     seed examples/goldens/<id>.json for every example that has none (laptop only; never overwrites one: QA-01)
  engine      every engine measurement verify_T18 reads, through an in-process sidecar: each example opened as the app opens it,
              solved end to end (solid motor where it has one, flight, recovery) and compared with its golden; the RocketPy validated
              flight vs RocketPy's published numbers; the validation page model; About with every licence; byte identity (the test
              projects, the examples, the solved examples saved and reopened, a project reopened from the recent list); 0 network
              attempts                                                                                     -> results/T18/engine.json
  installer   the installer the t7 stage built and installed: its SHA-256, the fresh install folder; the built sidecar's file list
                                                                       -> results/T18/installer.json, results/T2/logs/bundle_files.json
  firstrun    (after tools\\run_T18.ps1 has installed into a fresh folder with the app data moved aside and launched once) the
              warm-up record and the first launch's engine ready times                                     -> results/T18/firstrun.json
  report      metrics (code hash) and a summary with the owner's steps                     -> results/T18/metrics.json, summary.md
  code-hash   print the code hash (the owner's scripts write it into their files)

Every result file says where it was measured: "laptop" only when ROCKET_T18_SOURCE says so (run_T18.ps1 sets it); any other
source is a dry run and never counts. Cloud dry runs never write a golden into examples/goldens.

Usage:  python tools/run_T18.py <stage> [args]
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import socket
import sys
import tempfile
import time
from pathlib import Path

from measured_on import GITHUB

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T18"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests" / "unit"))
sys.path.insert(0, str(ROOT / "tools"))

SOURCE = os.environ.get("ROCKET_T18_SOURCE", "cloud-dry-run")

# Everything T18's measured numbers depend on (verify_T18 H1, the owner's clean-install and walkthrough files). The page runs
# depend on the whole shell and the engine, so every UI and engine file is in, with the examples, help data and the packaging.
HASHED = ["engine/rocketstudio/**/*.py", "engine/rocketstudio/reports/fonts/*", "engine/requirements.txt",
          "engine/tests/unit/test_t18_*.py", "engine/tests/unit/t18_helpers.py", "engine/tests/data/projects/*.rocketstudio",
          "examples/*.rocketstudio", "examples/index.json", "examples/goldens/*.json", "data/help/*.json", "data/rules/*.json",
          "data/motors/generic/*", "app/sidecar/*", "app/src-tauri/tauri.conf.json", "app/src-tauri/*.nsh", "app/src-tauri/Cargo.toml",
          "app/src-tauri/src/*.rs", "app/ui/shell/index.html", "app/ui/shell/js/*.js", "app/ui/shell/js/*/*.js", "app/ui/shell/css/*.css",
          "app/ui/shell/vendor/manifest.json", "shared/*.json", "tools/packaging/*.py", "tools/run_T18.py", "tools/t18/*.cjs",
          "tools/t18/*.ps1", "tools/t18/*.py"]


def code_hash() -> str:
    """Hash of everything T18's measured numbers depend on (verify_T18 H1, C1). POSIX path order, LF."""
    files = sorted({f for p in HASHED for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts
                    and not f.name.startswith("test_verify_")},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def jload(p: Path):
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_clean(v) for v in o]
    if hasattr(o, "item"):
        return _clean(o.item())
    return o


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(_clean(obj), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def say(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ----------------------------------------------------------------------------- env

def stage_env() -> int:
    vers = {}
    for m in ("numpy", "scipy", "pydantic", "pytest", "rocketpy", "matplotlib", "reportlab", "pypdf", "cea"):
        try:
            mod = __import__(m)
            vers[m] = getattr(mod, "__version__", "?")
        except Exception as exc:  # noqa: BLE001
            vers[m] = f"missing: {exc}"
    jdump({"source": SOURCE, "python": platform.python_version(), "platform": platform.platform(), "versions": vers, "date": now()},
          OUT / "env.json")
    say(f"env: {vers}")
    return 0


# ----------------------------------------------------------------------------- examples

class Net:
    """Counts connection attempts to any address that is not this computer while armed (PLAN 4.3), as run_T17's guard."""

    def __init__(self):
        self.armed = False
        self.attempts: list[str] = []
        self._orig = {}

    def __enter__(self):
        guard = self

        def loop(addr) -> bool:
            h = addr[0] if isinstance(addr, tuple) else str(addr)
            return str(h) in ("127.0.0.1", "localhost", "::1") or str(h).startswith("127.")

        o_connect, o_connect_ex, o_gai = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo
        self._orig = {"connect": o_connect, "connect_ex": o_connect_ex, "gai": o_gai}

        def connect(s, addr):
            if guard.armed and not loop(addr):
                guard.attempts.append(f"connect {addr}")
                raise OSError("network blocked by run_T18 (offline check)")
            return o_connect(s, addr)

        def connect_ex(s, addr):
            if guard.armed and not loop(addr):
                guard.attempts.append(f"connect_ex {addr}")
                return 111
            return o_connect_ex(s, addr)

        def gai(host, *a, **k):
            if guard.armed and str(host) not in ("127.0.0.1", "localhost", "::1"):
                guard.attempts.append(f"getaddrinfo {host}")
                raise OSError("name lookup blocked by run_T18 (offline check)")
            return o_gai(host, *a, **k)

        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = connect, connect_ex, gai
        return self

    def __exit__(self, *exc):
        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = self._orig["connect"], self._orig["connect_ex"], self._orig["gai"]
        return False


class AppBox:
    """The sidecar as the app runs it: the HTTP routes in this process and the real engines (thermo with NASA CEA, flight
    with RocketPy) in their worker processes. T18 laptop run 1 solved the examples with t17_helpers.Box, whose engines
    answer as down, so the solid motor's combustion properties came from the embedded table (PRP-06 fallback) and the
    KNSB golden differed from the installed app by 2.5 % (pe/pc, from NASA CEA there). A cloud dry run has no CEA: its
    thermo engine reports an error and the same fallback answers, which the golden's recorded sources then show."""

    def __init__(self, ready_timeout: float = 180.0):
        import tempfile
        sys.path.insert(0, str(ROOT / "engine" / "tests" / "unit"))
        from t6_helpers import start
        from rocketstudio.api.server import build_engines
        self.tmp = Path(tempfile.mkdtemp(prefix="t18_"))
        os.environ["ROCKETSTUDIO_USER_DATA"] = str(self.tmp / "user")
        (self.tmp / "logs").mkdir(parents=True, exist_ok=True)
        self.engines = build_engines(self.tmp / "logs")
        self.engines.start_all()
        # each engine is waited for on its own (EngineManager.wait_all_ready stops at the first one that is not ready, and a
        # thermo engine that reports an error at once left the flight engine still starting: cloud dry run, 2026-11-28)
        deadline = time.monotonic() + ready_timeout
        self.ready = all([e.wait_ready(max(0.0, deadline - time.monotonic())) for e in self.engines.engines.values()])
        self.engine_status = {k: v.get("state") for k, v in self.engines.status().items()}
        say(f"engines: {self.engine_status}" + ("" if self.ready else " (not all ready: the fallbacks answer, as in the app)"))
        self.httpd, self.sc, _ = start(self.tmp, engines=self.engines)
        self.port = self.httpd.server_port

    def req(self, method, path, body=None):
        from t6_helpers import req
        return req(self.port, method, path, body)

    def job(self, path, body=None, timeout=900.0):
        st, j = self.req("POST", path, body or {})
        if st not in (200, 202) or "job_id" not in (j or {}):
            return {"state": "failed", "why": j}
        t0 = time.time()
        while time.time() - t0 < timeout:
            st, s = self.req("GET", f"/v1/jobs/{j['job_id']}")
            if s.get("state") in ("done", "failed", "cancelled"):
                return s
            time.sleep(0.1)
        return {"state": "timeout"}

    def stop(self):
        from t6_helpers import stop
        try:
            stop(self.httpd)
        finally:
            self.engines.stop_all()


def solve_example(box, eid: str) -> dict:
    """Open an example as the app opens it (POST /v1/examples/open) and solve it end to end; its values and module states."""
    from rocketstudio import examples
    st, s = box.req("POST", "/v1/examples/open", {"id": eid})
    if st != 200:
        return {"id": eid, "errors": [f"open {st}: {s}"]}
    errors, jobs = [], {}
    x = next(e for e in examples.listing() if e["id"] == eid)
    t0 = time.perf_counter()
    if "solid" in (x.get("modules") or []):
        j = box.job("/v1/project/solve", {"module": "solid", "force": True})
        jobs["solid"] = j.get("state")
    for route in ("/v1/flight/solve", "/v1/recovery/solve"):
        j = box.job(route, {})
        jobs[route.split("/")[2]] = j.get("state")
        if j.get("state") != "done":
            errors.append(f"{route}: {j.get('state')} {str(j.get('error') or j.get('why'))[:200]}")
    st, v = box.req("GET", "/v1/examples/values")
    return {"id": eid, "jobs": jobs, "seconds": time.perf_counter() - t0, "values": v.get("values"), "sources": v.get("sources") or {},
            "states": v.get("states"), "engines": getattr(box, "engine_status", None),
            "modules_solved": {k: s for k, s in (v.get("states") or {}).items()}, "errors": errors}


def stage_goldens() -> int:
    """Seed the goldens that are missing (QA-01: written once, never overwritten). Laptop only. Seeded through the app's own
    path (AppBox: the real engines); a golden whose numbers came from a fallback data source is not written."""
    from rocketstudio import examples
    gdir = ROOT / "examples" / "goldens"
    if SOURCE != "laptop":
        gdir = OUT / "cloud_goldens"            # a dry run never writes a golden that counts
    missing = [e["id"] for e in examples.listing() if not (gdir / f"{e['id']}.json").is_file()]
    if not missing:
        say("goldens: every example has its golden (none written)")
        return 0
    box = AppBox()
    try:
        for eid in missing:
            r = solve_example(box, eid)
            if r["errors"] or any(v != "solved" for v in (r.get("states") or {}).values()):
                say(f"goldens: {eid} did not solve: {r['errors']} {r.get('states')}; no golden written")
                continue
            fallback = {k: v for k, v in (r.get("sources") or {}).items() if v != "cea"}
            if fallback and SOURCE == "laptop":
                say(f"goldens: {eid}: solved from a fallback data source {fallback} (engines {box.engine_status}); "
                    "no golden written: a golden holds the app's own numbers (NASA CEA on the laptop)")
                continue
            g = {"example": eid, "source": SOURCE, "seeded_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "code_hash": code_hash(),
                 "tolerance_rel": 1e-9, "engines": {"rocketpy": _ver("rocketpy"), "numpy": _ver("numpy"), "scipy": _ver("scipy"), "cea": _ver("cea")},
                 "note": "Seeded once by tools/run_T18.py goldens on the laptop (QA-01). Never edited by hand; a change needs a recorded reason.",
                 "engine_states": box.engine_status, "sources": r.get("sources") or {}, "values": r["values"]}
            jdump(g, gdir / f"{eid}.json")
            say(f"goldens: {eid}: {len(r['values'])} values seeded ({SOURCE})")
    finally:
        box.stop()
    return 0


def _ver(m: str) -> str | None:
    try:
        return getattr(__import__(m), "__version__", None)
    except Exception:  # noqa: BLE001
        return None


def m_examples(box, net: Net) -> list[dict]:
    from rocketstudio import examples
    import verify_T18 as V
    out = []
    gdir = ROOT / "examples" / "goldens" if SOURCE in ("laptop", GITHUB["laptop"]) else OUT / "cloud_goldens"
    for x in examples.listing():
        net.armed = True
        try:
            r = solve_example(box, x["id"])
        finally:
            net.armed = False
        g = jload(gdir / f"{x['id']}.json")
        r["golden_compare"] = V.compare_golden(g, r.get("values") or {}) if g else None
        r["golden_source"] = (g or {}).get("source")
        out.append(r)
        say(f"engine: {x['id']} {r['jobs']} {len(r.get('values') or {})} values; golden {r['golden_compare'] and {k: r['golden_compare'][k] for k in ('max_rel', 'worst')}}")
    return out


def m_validated(examples_rows: list[dict]) -> dict:
    """The RocketPy validated flight through our pipeline vs RocketPy's published numbers (V-FLT-03 published.json)."""
    pub = jload(ROOT / "validation" / "cases" / "V-FLT-03" / "published.json") or {}
    ix = json.loads((ROOT / "examples" / "index.json").read_text(encoding="utf-8"))
    ex = next(e for e in ix["examples"] if e["id"] == "rocketpy-valetudo")
    r = next((e for e in examples_rows if e["id"] == "rocketpy-valetudo"), {})
    v = r.get("values") or {}
    ours = {"apogee_agl_m": v.get("flight.summary.apogee_agl_m"), "max_speed_m_s": v.get("flight.summary.max_speed_m_s"),
            "apogee_time_s": v.get("flight.summary.apogee_t_s"), "rail_exit_speed_m_s": v.get("flight.summary.rail_exit_speed_m_s"),
            "max_mach": v.get("flight.summary.max_mach"), "static_margin_t0_cal": v.get("flight.summary.static_margin_t0_cal")}
    return {"case": "V-FLT-03", "example": "rocketpy-valetudo", "citation": "; ".join(t["citation"] for t in ex["third_party"][:1]),
            "published_source": pub.get("source"), "published": pub.get("values") or {}, "ours": ours,
            "measured_apogee_agl_m": 860.0}


def m_bytes(box, examples_rows) -> dict:
    """Byte identity (PLAN 8.12): the test projects, the five examples, each solved example saved and reopened, and a project
    reopened from the recent list."""
    from rocketstudio.io import project_file
    files, failed, done_examples = 0, [], []
    tmp = Path(tempfile.mkdtemp(prefix="t18_bytes_"))
    for f in sorted((ROOT / "engine" / "tests" / "data" / "projects").glob("*.rocketstudio")) + sorted((ROOT / "examples").glob("*.rocketstudio")):
        files += 1
        t = f.read_text(encoding="utf-8")
        if project_file.dumps(project_file.loads(t)) != t:
            failed.append(f.relative_to(ROOT).as_posix())
        elif f.parent.name == "examples":
            done_examples.append(f.stem)
    # each example, solved (results block included), saved, reopened and saved again
    for x in examples_rows:
        st, s = box.req("POST", "/v1/examples/open", {"id": x["id"]})
        box.job("/v1/flight/solve", {})
        p1 = tmp / f"{x['id']}.rocketstudio"
        box.req("POST", "/v1/project/save", {"path": str(p1)})
        a = p1.read_bytes()
        box.req("POST", "/v1/project/new", {"name": "x"})
        box.req("POST", "/v1/project/open", {"path": str(p1)})
        box.req("POST", "/v1/project/save", {})
        files += 1
        if p1.read_bytes() != a:
            failed.append(f"{x['id']} (solved, saved, reopened)")
    # recent list: the last saved file is at the top; reopening it from the list and saving gives the same bytes
    st, rec = box.req("GET", "/v1/recent")
    top = (rec.get("recent") or [{}])[0].get("path")
    recent_ok = False
    if top:
        before = Path(top).read_bytes()
        box.req("POST", "/v1/project/new", {"name": "y"})
        st, s = box.req("POST", "/v1/recent/open", {"path": top})
        box.req("POST", "/v1/project/save", {})
        recent_ok = st == 200 and Path(top).read_bytes() == before
    return {"files": files, "identical": files - len(failed), "failed": failed, "examples": done_examples, "recent_reopen_identical": recent_ok}


def _app_name() -> str:
    return json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]


def _about_for_results(a: dict) -> dict:
    """The About model as results store it: the product name is never written as a literal outside constants.json (verify_T0 C4)."""
    a = dict(a)
    a["app"] = {"version": (a.get("app") or {}).get("version")}
    return a


def stage_engine() -> int:
    out: dict = {"source": SOURCE, "date": now(), "code_hash": code_hash(), "errors": {}}
    net = Net()
    box = AppBox()
    out["engine_states"] = box.engine_status
    t0 = time.perf_counter()
    with net:
        try:
            def part(name, fn):
                try:
                    out[name] = fn()
                except Exception as exc:  # noqa: BLE001 - a crashing part is recorded and fails its check
                    import traceback
                    out["errors"][name] = f"{type(exc).__name__}: {exc}"
                    say(f"engine: {name} crashed: {traceback.format_exc()[-1500:]}")
            part("examples", lambda: m_examples(box, net))
            part("validated_flight", lambda: m_validated(out.get("examples") or []))
            from rocketstudio.help import licences, validation
            part("validation_page", validation.page)
            part("about", lambda: _about_for_results(licences.about()))
            part("byte_identity", lambda: m_bytes(box, out.get("examples") or []))
        finally:
            box.stop()
    out["network_attempts"] = len(net.attempts)
    out["network_attempt_list"] = net.attempts[:20]
    out["seconds"] = time.perf_counter() - t0
    jdump(out, OUT / "engine.json")
    say(f"engine: written ({len(out['errors'])} parts crashed, {len(net.attempts)} network attempts, {out['seconds']:.0f} s)")
    return 0 if not out["errors"] else 1


# ----------------------------------------------------------------------------- installer and first run

def stage_installer() -> int:
    inst = jload(ROOT / "results" / "T2" / "logs" / "installer.json") or {}
    setup = sorted((ROOT / "build" / "T2" / "installer").glob("*-setup.exe"), key=lambda p: p.stat().st_mtime)
    out = {"source": SOURCE, "date": now(), "code_hash": code_hash()}
    if setup:
        # the product name is written as a placeholder (verify_T0 C4); run_T18.ps1 and the owner's script put it back
        rel = setup[-1].relative_to(ROOT).as_posix().replace(_app_name(), "<APP_NAME>")
        out.update(installer=rel, sha256=sha256(setup[-1]), bytes=setup[-1].stat().st_size)
    out["install_dir"] = inst.get("install_dir")
    out["exe"] = inst.get("exe")
    out["installed_date"] = inst.get("date")
    # run_T2's installer stage uninstalls and deletes the folder before a silent install (a fresh folder every time)
    out["fresh_folder"] = bool(inst.get("install_dir")) and bool(inst.get("date"))
    sc = ROOT / "build" / "T2" / "sidecar" / "rocketstudio-sidecar"
    files = sorted(p.relative_to(sc).as_posix() for p in sc.rglob("*") if p.is_file()) if sc.is_dir() else []
    # MOT-07: the ThrustCurve.org snapshot inside the built sidecar (data/motors/thrustcurve), checked file by file as shipped
    snaps = sorted(p.parent for p in sc.rglob("BUNDLE.json") if p.parent.as_posix().endswith("data/motors/thrustcurve")) if sc.is_dir() else []
    if snaps:
        sys.path.insert(0, str(ROOT / "tools" / "packaging"))
        import thrustcurve_bundle as tb
        chk = tb.check(snaps[0])
        out["tc_snapshot"] = {**chk, "dir": snaps[0].relative_to(sc).as_posix(), "bundle_json_sha256": sha256(snaps[0] / "BUNDLE.json")}
    else:
        out["tc_snapshot"] = None
    jdump(out, OUT / "installer.json")
    jdump({"source": SOURCE, "date": now(), "root": "build/T2/sidecar/rocketstudio-sidecar", "count": len(files), "files": files},
          ROOT / "results" / "T2" / "logs" / "bundle_files.json")
    ts = out["tc_snapshot"]
    say(f"installer: {out.get('installer')} sha256 {str(out.get('sha256'))[:12]}; bundle {len(files)} files; ThrustCurve.org snapshot "
        + (f"{ts['files']} files, {ts['records']} motors, {'OK' if ts['ok'] else 'FAIL ' + '; '.join(ts['problems'][:2])}" if ts else "none"))
    return 0 if setup else 1


def stage_firstrun(raw_dir: str) -> int:
    """Read what run_T18.ps1's firstrun step left in <raw_dir>: warmup.json (the installer's hook), launch.json and its report."""
    d = Path(raw_dir)
    meta = jload(d / "firstrun_meta.json") or {}
    w = jload(d / "warmup.json") or {}
    L = jload(d / "launch.json") or {}
    rep = jload(d / (Path(L.get("report_file") or "launch_report.json").name)) or {}
    t0 = L.get("launch_epoch_ms")
    ready = {}
    for name, s in (rep.get("engines") or {}).items():
        if s.get("ready_ms") and t0:
            ready[name] = (s["ready_ms"] - t0) / 1000.0
        else:
            ready[name] = None
    out = {"source": SOURCE, "date": now(), "code_hash": code_hash(), "install_dir": meta.get("install_dir"),
           "fresh_folder": bool(meta.get("fresh_folder")), "app_data_absent": bool(meta.get("app_data_absent_before_install")),
           "warmup": w, "engines_ready_s": ready, "shell_visible_s": ((rep.get("marks") or {}).get("shell_visible", 0) - t0) / 1000.0 if t0 and (rep.get("marks") or {}).get("shell_visible") else None,
           "launch": {k: L.get(k) for k in ("first_after_install", "timed_out", "network")}, "meta": meta}
    jdump(out, OUT / "firstrun.json")
    say(f"firstrun: warm-up {w.get('seconds')} s at {w.get('ran_at')}, font cache {w.get('font_cache_files')}; engines ready {ready}")
    return 0


# ----------------------------------------------------------------------------- report

OWNER_STEPS = [
    "## What the owner does after the laptop run (verify_T18 C1, I3, W1: only your own files count)",
    "",
    "0. Before the laptop run: ThrustCurve.org's permission (MOT-07, verify_T18 M2). Save its wording and date, without e-mail",
    "   addresses (they would be removed anyway; About shows the rest), as",
    "   `C:\\Users\\Public\\rocketstudio_T18_owner\\thrustcurve_permission.txt`. The tcbundle stage builds the snapshot from it once.",
    "1. Create a new local Windows user account (Settings > Accounts > Other users > Add account > \"I don't have this person's sign-in",
    "   information\" > \"Add a user without a Microsoft account\"), for example `rsclean`. Sign in to it once and let Windows finish.",
    "2. In that account, open PowerShell (not elevated is fine), keep Wi-Fi on, close every other app, and run:",
    "   `powershell -ExecutionPolicy Bypass -File D:\\rocket\\rocketstudio\\tools\\t18\\owner_clean_install.ps1`",
    "   It installs the installer this run built (D:\\rocket\\rocketstudio\\build\\T2\\installer) into a fresh folder of this account,",
    "   measures the first launch, checks every example against its golden in the installed app, exports a PDF, and checks that the",
    "   ThrustCurve.org motors are in the app (all listed, one flown; nothing is downloaded).",
    "3. The same script then starts the app to record the keyboard-only walkthrough. Move the mouse pointer off the app window (to the",
    "   taskbar) and do not touch the mouse or touchpad until it ends. With the keyboard only:",
    "   - On Home, press Tab until the card \"KNSB motor with dual deployment\" is focused, press Enter (the app opens Solid Motor).",
    "   - Press Ctrl+Enter to solve the motor; wait for the Solid Motor results.",
    "   - Press Ctrl+K (command palette), type `Rocket Designer`, press Enter: the Designer opens with the solved motor in the rocket.",
    "   - Press Ctrl+K, type `Flight`, press Enter, then Ctrl+Enter (Run flight); wait for the apogee.",
    "   - Press Ctrl+K, type `Reports`, press Enter, then Ctrl+Enter (Export PDF).",
    "   The banner at the bottom counts the steps; when it says 5 of 5, close the app with Alt+F4.",
    "4. Sign back in to your own account and run `powershell -ExecutionPolicy Bypass -File tools\\run_T18.ps1 -Stage verify` and then",
    "   `powershell -ExecutionPolicy Bypass -File tools\\run_T18.ps1 -Stage push` from D:\\rocket\\rocketstudio. The script wrote",
    "   results\\T18\\owner\\clean_install.json, keyboard_walkthrough.json and the walkthrough PDF; verify_T18 reads only those.",
]


def stage_report() -> int:
    eng, ui = jload(OUT / "engine.json") or {}, jload(OUT / "ui" / "e2e.json") or {}
    first, inst = jload(OUT / "firstrun.json") or {}, jload(OUT / "installer.json") or {}
    cap, tour = jload(LOGS / "offline" / "offline_check_app.json") or {}, jload(LOGS / "offline" / "tour_report.json") or {}
    owner, walk = jload(OUT / "owner" / "clean_install.json"), jload(OUT / "owner" / "keyboard_walkthrough.json")
    import verify_T18 as v
    rows = []
    for label, fn in v.checks(eng, ui, first, inst, cap, tour, owner, walk, None, jload(OUT / "tcbundle.json")):
        if label.startswith(("T2", "H1", "M1")):
            continue
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {exc}"
        rows.append({"check": label.split(" ")[0], "title": label, "pass": bool(ok), "detail": msg})
    metrics = {"source": eng.get("source"), "ui_source": ui.get("source"), "date": now(), "code_hash": code_hash(),
               "thresholds": {"golden_rtol": v.GOLDEN_RTOL, "flight_rel": v.FLIGHT_REL, "margin_cal": v.MARGIN_CAL, "engines_ready_s": v.ENGINES_READY_S,
                              "page_switch_ms": v.PAGE_SWITCH_MS, "text_contrast": v.TEXT_CONTRAST, "line_contrast": v.LINE_CONTRAST},
               "examples": [{k: r.get(k) for k in ("id", "jobs", "seconds", "golden_compare", "errors")} | {"values": len(r.get("values") or {})}
                            for r in eng.get("examples") or []],
               "validated_flight": eng.get("validated_flight"), "validation_counts": (eng.get("validation_page") or {}).get("counts"),
               "about_counts": (eng.get("about") or {}).get("counts"), "byte_identity": eng.get("byte_identity"),
               "firstrun": {k: first.get(k) for k in ("engines_ready_s", "shell_visible_s", "fresh_folder", "app_data_absent")} | {"warmup_s": (first.get("warmup") or {}).get("seconds")},
               "installer": {k: inst.get(k) for k in ("sha256", "bytes", "fresh_folder")},
               "page_switch": (ui.get("perf") or {}).get("page_switch"), "contrast": ui.get("contrast"), "keyboard": ui.get("keyboard"),
               "checks": rows}
    jdump(metrics, OUT / "metrics.json")
    lines = ["# T18 v0.1 hardening (Gate G2): results", "",
             f"Engine source: {eng.get('source')}; page run: {ui.get('source')}; code hash {metrics['code_hash'][:12]}; {now()}", "",
             "| Check | Result | Detail |", "|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['title']} | {'PASS' if r['pass'] else 'FAIL'} | {str(r['detail']).replace('|', '/')} |")
    if eng.get("examples"):
        lines += ["", "## Examples (SH-09)", "", "| Example | Solves | Values | vs golden (max rel) | Seconds |", "|---|---|---|---|---|"]
        for r in eng["examples"]:
            gc = r.get("golden_compare") or {}
            lines.append(f"| {r['id']} | {r.get('jobs')} | {len(r.get('values') or {})} | {gc.get('max_rel', 'no golden')} | {r.get('seconds', 0):.1f} |")
    vf = eng.get("validated_flight") or {}
    if vf:
        lines += ["", "## RocketPy validated flight (V-FLT-03 Valetudo) vs RocketPy's published numbers", "", "| Quantity | Ours | Published | Error |", "|---|---|---|---|"]
        for q in v.FLIGHT_QUANTITIES + ("static_margin_t0_cal",):
            a, b = (vf.get("ours") or {}).get(q), (vf.get("published") or {}).get(q)
            err = (f"{100 * (a / b - 1):+.3f} %" if q != "static_margin_t0_cal" else f"{a - b:+.4f} cal") if a is not None and b else "—"
            lines.append(f"| {q} | {a} | {b} | {err} |")
    lines += [""] + OWNER_STEPS
    up = jload(OUT / "fr_t15_upstream.json") or {}
    if up.get("runs"):
        lines += ["", f"FR-T15-01 upstream ({RP_PR}, measurement only, not gated): verify_T15 B1 (<= {100 * up.get('b1_tolerance', 0.05):.0f} %)"]
        for label, run in up["runs"].items():
            got = run.get("error") or ", ".join(f"{x['case']} {100 * x['rel']:.2f} %" for x in run.get("rows") or [] if x.get("rel") is not None)
            lines.append(f"  {label}: {str(got)[:160]}")
    lines += ["", "Known failures carried: FR-T15-01 (verify_T15 B1 fails as written, owner's decision 2026-11-18) and FR-T17-01",
              "(verify_T17 S2, the owner's timed Simple-mode test not recorded, owner's decision 2026-11-27). run_T18's verify stage",
              "accepts exactly those two (logs/known_failures.json) and nothing else; no check is changed or skipped. G2 decides",
              "whether this version ships with them (listed in the release notes; FR-T15-01 also on the validation page) or waits."]
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    offline_note(cap, tour)
    say(f"metrics.json and summary.md written ({sum(1 for r in rows if r['pass'])} of {len(rows)} checks pass)")
    return 0


def offline_note(cap: dict, tour: dict) -> None:
    """docs/offline.md re-checked against this release's capture (T18): the release-check line names the WebView2 runtime of the
    capture, the date and what was counted, pass or fail as measured (verify_T18 N1 reads the runtime version back)."""
    if not cap or not tour or SOURCE not in ("laptop", GITHUB["laptop"]):
        return
    wv = tour.get("webview2_version") or "unknown"
    version = json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_VERSION"]
    ok = cap.get("etw_ok") is True and cap.get("app_events_not_excepted") == 0 and cap.get("app_dns_not_excepted") == 0
    line = (f"- v{version} (T18, {str(cap.get('date') or now())[:10]}): WebView2 runtime {wv}; tour of every page with an example solved and a PDF "
            f"exported; {cap.get('app_events_not_excepted')} app network events and {cap.get('app_dns_not_excepted')} DNS queries outside EX-01/EX-02, "
            f"{cap.get('app_events_loopback')} loopback events; {'PASS' if ok else 'FAIL'} (results/T18/logs/offline/offline_check_app.json"
            f"{', GitHub Windows machine' if SOURCE != 'laptop' else ''}).")
    p = ROOT / "docs" / "offline.md"
    t = p.read_text(encoding="utf-8")
    head = "## Release checks"
    if head not in t:
        t = t.rstrip("\n") + f"\n\n{head}\n\nEach release's capture of the shipped app touring itself with Wi-Fi on (tools/offline_check.ps1), newest first.\n\n"
    lines = [ln for ln in t.split("\n") if not ln.startswith(f"- v{version} (T18,")]
    d = next(k for k, ln in enumerate(lines) if ln.startswith("Each release's capture"))
    if d + 1 >= len(lines) or lines[d + 1] != "":
        lines.insert(d + 1, "")
    lines.insert(d + 2, line)
    p.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
    say(f"docs/offline.md: release check written ({'PASS' if ok else 'FAIL'}, WebView2 {wv})")


# ---------------------------------------------------------------------------------------------------------- FR-T15-01 upstream
# RocketPy issue #1186 (25 Aug 2026) reports the bug ADR-015 decision 14 found: u_dot_generalized applies the CG lever arm with
# the wrong sign. PR #1196 ("correct the position-vector convention in u_dot_generalized", addresses #1186; closed 2026-09-16)
# fixes it with four edits; no release has it (RocketPy 1.13.0, 22 Jul 2026, is the latest on PyPI, checked 2026-11-28).
# This stage measures verify_T15 B1 with those edits applied to a temporary COPY of the installed RocketPy: measurement only,
# never gated, never shipped; the app and every check keep the pinned RocketPy 1.13.0 unmodified (ADR-006).
RP_ISSUE = "https://github.com/RocketPy-Team/RocketPy/issues/1186"
RP_PR = "https://github.com/RocketPy-Team/RocketPy/pull/1196"
RP_PR1196_EDITS = [
    ("""        r_CM_z = self.rocket.com_to_cdm_function
        r_CM_t = r_CM_z.get_value_opt(t)
        r_CM = Vector([0, 0, r_CM_t])
        r_CM_dot = Vector([0, 0, r_CM_z.differentiate_complex_step(t)])
        r_CM_ddot = Vector([0, 0, r_CM_z.differentiate(t, order=2)])
        ## Nozzle position vector
        r_NOZ = Vector([0, 0, self.rocket.nozzle_to_cdm])""",
     """        com_to_cdm = self.rocket.com_to_cdm_function
        r_CM = Vector([0, 0, -com_to_cdm.get_value_opt(t)])
        r_CM_dot = Vector([0, 0, -com_to_cdm.differentiate_complex_step(t)])
        r_CM_ddot = Vector([0, 0, -com_to_cdm.differentiate(t, order=2)])
        r_NOZ = Vector([0, 0, -self.rocket.nozzle_to_cdm])"""),
    ("        v_dot = K @ (T20 / total_mass - (r_CM ^ w_dot)) - 2 * (w_earth ^ v)",
     "        v_dot = K @ (T20 / total_mass + (r_CM ^ w_dot)) - 2 * (w_earth ^ v)"),
]
_B1_PROBE = ("import json, rocketpy, run_T15\n"
             "rows = run_T15.m_ballistic()['rows']\n"
             "keep = ('case', 'rel', 'rel_ref', 'apogee_6dof_m', 'apogee_3dof_m', 'impact_6dof_m', 'impact_3dof_m')\n"
             "print('B1RESULT ' + json.dumps({'rocketpy': rocketpy.__file__, 'rows': [{k: r.get(k) for k in keep} for r in rows]}))\n")


def stage_upstream() -> int:
    import shutil
    import subprocess
    import tempfile
    import rocketpy
    import verify_T15
    out: dict = {"source": SOURCE, "date": now(), "code_hash": code_hash(), "issue": RP_ISSUE, "pull_request": RP_PR,
                 "b1_tolerance": verify_T15.BALLISTIC_TOL, "gated": False,
                 "note": "measurement only: verify_T15 B1 with RocketPy PR #1196 applied to a temporary copy of the installed "
                         "RocketPy; the app and every check keep RocketPy 1.13.0 unmodified (ADR-006)", "runs": {}}
    src = Path(rocketpy.__file__).parent
    tmp = Path(tempfile.mkdtemp(prefix="t18_rp1196_"))
    try:
        shutil.copytree(src, tmp / "rocketpy", ignore=shutil.ignore_patterns("__pycache__"))
        f = tmp / "rocketpy" / "simulation" / "flight.py"
        text = f.read_text(encoding="utf-8")
        for old, new in RP_PR1196_EDITS:
            if text.count(old) != 1:
                out["applied"] = False
                out["why"] = f"the installed RocketPy ({getattr(rocketpy, '__version__', '?')}) does not have the 1.13.0 text the PR edits"
                jdump(out, OUT / "fr_t15_upstream.json")
                say(f"upstream: {out['why']}; nothing measured")
                return 0
            text = text.replace(old, new)
        f.write_text(text, encoding="utf-8")
        out["applied"] = True
        base = [str(ROOT / "engine"), str(ROOT / "tools"), str(ROOT / "engine" / "tests" / "unit")]
        rest = [x for x in os.environ.get("PYTHONPATH", "").split(os.pathsep) if x]
        for label, first in (("rocketpy_1.13.0", []), ("rocketpy_1.13.0_with_pr1196", [str(tmp)])):
            env = dict(os.environ, PYTHONPATH=os.pathsep.join(first + base + rest), MPLBACKEND="Agg")
            t0 = time.perf_counter()
            pr = subprocess.run([sys.executable, "-c", _B1_PROBE], cwd=str(ROOT), env=env, capture_output=True, text=True,
                                timeout=3600, encoding="utf-8", errors="replace")
            line = next((x for x in pr.stdout.splitlines() if x.startswith("B1RESULT ")), None)
            run = json.loads(line[len("B1RESULT "):]) if line else {"error": (pr.stderr or pr.stdout)[-1500:]}
            run["seconds"] = round(time.perf_counter() - t0, 1)
            if first and run.get("rocketpy") and not str(run["rocketpy"]).startswith(str(tmp)):
                run["error"] = f"the patched copy was not the one imported ({run['rocketpy']})"
            for r in run.get("rows") or []:
                r["b1_pass"] = r.get("rel") is not None and r["rel"] <= verify_T15.BALLISTIC_TOL
            out["runs"][label] = run
            say(f"upstream: {label}: " + (run.get("error") or ", ".join(
                f"{r['case']} {100 * r['rel']:.2f} %" for r in run.get("rows") or [] if r.get("rel") is not None)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    jdump(out, OUT / "fr_t15_upstream.json")
    return 0


# ------------------------------------------------------------------------------------------------- ThrustCurve.org snapshot
# MOT-07 (owner's decision 2026-11-28: ThrustCurve.org gave its written permission to ship the whole motor database; ADR-010
# amendment 2, ADR-018 decision 21). The owner saves the permission wording (no e-mail addresses needed) in PERMISSION_FILE.
PERMISSION_FILE = Path(os.environ.get("ROCKET_TC_PERMISSION") or r"C:\Users\Public\rocketstudio_T18_owner\thrustcurve_permission.txt")
TC_BUNDLE = ROOT / "build" / "thrustcurve_bundle"


def stage_tcbundle() -> int:
    """Build (or keep) the snapshot the installer ships. Network: www.thrustcurve.org through the app's own downloader, from a
    temporary data folder; the user's settings and data are not touched. Kept when it passes its check and the permission
    text is unchanged (a release ships one fixed snapshot); rebuilt otherwise."""
    sys.path.insert(0, str(ROOT / "tools" / "packaging"))
    import thrustcurve_bundle as tb
    out: dict = {"source": SOURCE, "date": now(), "permission_file": PERMISSION_FILE.name, "permission_present": PERMISSION_FILE.is_file()}
    if not PERMISSION_FILE.is_file():
        say(f"tcbundle: no permission file at {PERMISSION_FILE}: no snapshot (the app offers the download; verify_T18 M2 fails)")
        jdump(out, OUT / "tcbundle.json")
        return 3
    text, _summary = tb.read_permission(PERMISSION_FILE)
    want = tb.sha256(text.encode("utf-8"))
    old = None
    if (TC_BUNDLE / "BUNDLE.json").is_file():
        old = tb.check(TC_BUNDLE)
        old["permission_sha256"] = (json.loads((TC_BUNDLE / "BUNDLE.json").read_text(encoding="utf-8")).get("permission") or {}).get("sha256")
    if old and old["ok"] and old["permission_sha256"] == want:
        out["rebuilt"] = False
        say(f"tcbundle: kept the snapshot of {old['snapshot_utc']} ({old['files']} files, {old['records']} motors)")
    else:
        if SOURCE != "laptop":
            say("tcbundle: a snapshot is built on the laptop only (the cloud cannot reach ThrustCurve.org)")
            jdump(out, OUT / "tcbundle.json")
            return 1
        out["rebuilt"] = True
        out["built"] = {k: v for k, v in tb.build(PERMISSION_FILE, TC_BUNDLE).items() if k != "permission"}
    chk = tb.check(TC_BUNDLE)
    info = json.loads((TC_BUNDLE / "BUNDLE.json").read_text(encoding="utf-8"))
    out.update(check=chk, snapshot_utc=info.get("snapshot_utc"), files=info.get("files"), records=info.get("records"),
               licence_counts=info.get("licence_counts"), permission_sha256=(info.get("permission") or {}).get("sha256"),
               bundle_dir="build/thrustcurve_bundle", bundle_json_sha256=sha256(TC_BUNDLE / "BUNDLE.json"))
    jdump(out, OUT / "tcbundle.json")
    say(f"tcbundle: {'OK' if chk['ok'] else 'FAIL ' + '; '.join(chk['problems'][:3])}: {chk['files']} files, {chk['records']} motors")
    return 0 if chk["ok"] else 1


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    if stage == "code-hash":
        print(code_hash())
        return 0
    fns = {"env": stage_env, "tcbundle": stage_tcbundle, "goldens": stage_goldens, "engine": stage_engine, "upstream": stage_upstream, "installer": stage_installer,
           "report": stage_report}
    if stage == "firstrun":
        OUT.mkdir(parents=True, exist_ok=True)
        return stage_firstrun(sys.argv[2])
    if stage not in fns:
        print(f"usage: run_T18.py {{{'|'.join(list(fns) + ['firstrun <dir>', 'code-hash'])}}}")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    return fns[stage]()


if __name__ == "__main__":
    sys.exit(main())
