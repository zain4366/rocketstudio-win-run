"""The Mac app (T32a, ADR-037 decision 27): python tools/packaging/build_mac.py engine app check [--tauri PATH]

  engine   the list of imports, the frozen engine (PyInstaller, app/sidecar/rocketstudio-sidecar.spec), its self-check from another folder, the licence texts: the steps of tools/run_T2.ps1 "sidecar"
  app      the .app and the .dmg for this Mac's processor (Tauri, app/src-tauri/tauri.macos.conf.json), signed for this computer only unless APPLE_SIGNING_IDENTITY names a Developer ID
  check    the built app on this Mac: its signature, the engine inside it, a start until the page is shown, and no process left after the app is killed

Run it on a Mac with Python 3.12, engine/requirements.txt and tools/packaging/requirements-t2.txt installed, Rust, and the Tauri command line (npm install @tauri-apps/cli@2). "engine" works on
Linux too: that is how the cloud tests it. Everything goes to build/T2 and, for the records, results/T32a/mac."""

from __future__ import annotations

import argparse
import json
import os
import platform
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build" / "T2"
TAURI = ROOT / "app" / "src-tauri"
ENGINE = BUILD / "sidecar" / "rocketstudio-sidecar" / "rocketstudio-sidecar"
OUT = ROOT / "results" / "T32a" / "mac"
TARGET = {"arm64": "aarch64-apple-darwin", "x86_64": "x86_64-apple-darwin"}.get(platform.machine(), "") if sys.platform == "darwin" else "x86_64-unknown-linux-gnu"


def run(*argv, cwd: Path = ROOT, env: dict | None = None, **kw) -> subprocess.CompletedProcess:
    print("==", " ".join(str(a) for a in argv), flush=True)
    return subprocess.run([str(a) for a in argv], cwd=cwd, env={**os.environ, **(env or {})}, check=True, **kw)


def name() -> str:
    return json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]


def record(what: str, d: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{what}.json").write_text(json.dumps({"machine": platform.machine(), "system": platform.platform(), **d}, indent=1) + "\n", encoding="utf-8")
    print(f"{what}: {json.dumps(d)[:600]}", flush=True)


def engine() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    probe = BUILD / "probe_modules.json"
    run(sys.executable, "-u", "tools/packaging/probe_imports.py", probe)
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", "--distpath", BUILD / "sidecar", "--workpath", BUILD / "pyi-work", "app/sidecar/rocketstudio-sidecar.spec",
        env={"RS_PROBE_JSON": str(probe)})
    with tempfile.TemporaryDirectory() as td:                                                                           # an unrelated folder: nothing may depend on where it is started
        run(ENGINE, "--selfcheck", Path(td) / "selfcheck.json", cwd=Path(td), env={"ROCKETSTUDIO_LOG_DIR": td, "ROCKETSTUDIO_USER_DATA": td})
        said = json.loads((Path(td) / "selfcheck.json").read_text(encoding="utf-8"))
    logs = BUILD / "logs"
    logs.mkdir(exist_ok=True)
    run(sys.executable, "tools/packaging/collect_licences.py", probe, BUILD / "licenses", logs / "licences.json")
    meta = subprocess.run(["cargo", "metadata", "--format-version", "1", "--filter-platform", TARGET, "--locked", "--manifest-path", str(TAURI / "Cargo.toml")], check=True, capture_output=True).stdout
    (BUILD / "cargo_metadata.json").write_bytes(meta)
    run(sys.executable, "tools/packaging/collect_crate_licences.py", BUILD / "cargo_metadata.json", BUILD / "licenses", logs / "crates.json")
    record("engine", {"selfcheck": said.get("ok", said.get("status")), "files": sum(1 for f in ENGINE.parent.rglob("*") if f.is_file()), "bytes": sum(f.stat().st_size for f in ENGINE.parent.rglob("*") if f.is_file())})


def app(tauri: str) -> None:
    if sys.platform != "darwin":
        raise SystemExit("the .app and the .dmg are built on a Mac")
    conf = BUILD / "tauri.name.json"
    conf.write_text(json.dumps({"productName": name()}), encoding="utf-8")
    run(*tauri.split(), "build", "--target", TARGET, "--config", conf, cwd=TAURI)
    made = {f.name.replace(name(), "<APP_NAME>"): f.stat().st_size for f in bundle().glob("dmg/*.dmg")}
    record("app", {"target": TARGET, "dmg": made, "signed_with": "a Developer ID" if os.environ.get("APPLE_SIGNING_IDENTITY") else "this computer's own signature: other Macs ask before they open it"})
    if not made:
        raise SystemExit("no .dmg was made")


def bundle() -> Path:
    return TAURI / "target" / TARGET / "release" / "bundle"


def processes(group: int) -> list[int]:
    out = subprocess.run(["ps", "-A", "-o", "pid=,pgid=,stat="], capture_output=True, text=True, check=True).stdout
    return [int(p) for p, g, s in (ln.split()[:3] for ln in out.splitlines()) if int(g) == group and not s.startswith("Z")]


def check() -> None:
    the_app = next(bundle().glob("macos/*.app"))
    signed = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(the_app)], capture_output=True, text=True)
    exe = next(f for f in (the_app / "Contents" / "MacOS").iterdir() if f.is_file())
    inside = the_app / "Contents" / "Resources" / "sidecar" / "rocketstudio-sidecar"
    logs = Path.home() / "Library" / "Application Support" / json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))["identifier"] / "logs"
    (logs / "shell_timing.json").unlink(missing_ok=True)
    t0 = time.time()
    p = subprocess.Popen([str(exe)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    timing, engine_pid = {}, 0
    while time.time() - t0 < 90 and "navigate_ms" not in timing and "error" not in timing:
        time.sleep(0.5)
        try:
            timing = json.loads((logs / "shell_timing.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            timing = {}
    time.sleep(10)                                                                                                      # the workers start after the page is shown
    for ln in subprocess.run(["ps", "-A", "-o", "pid=,ppid=,command="], capture_output=True, text=True, check=True).stdout.splitlines():
        pid, ppid, cmd = ln.split(None, 2)
        if int(ppid) == p.pid and "rocketstudio-sidecar" in cmd:
            engine_pid = int(pid)
    before = processes(engine_pid) if engine_pid else []
    os.kill(p.pid, signal.SIGKILL)
    p.wait(10)
    time.sleep(3)
    left = processes(engine_pid) if engine_pid else []
    record("check", {"signature_holds": signed.returncode == 0, "engine_in_the_app": inside.is_file(), "page_shown": "navigate_ms" in timing, "error": timing.get("error"), "start_ms": timing.get("navigate_ms", 0) - timing.get("t0_ms", 0),
                     "engine_processes": len(before), "left_after_kill": len(left)})
    if signed.returncode or not before or left or "navigate_ms" not in timing:
        raise SystemExit("the Mac app failed its check")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", nargs="+", choices=("engine", "app", "check"))
    ap.add_argument("--tauri", default=os.environ.get("TAURI_CLI", "npx tauri"))
    a = ap.parse_args(argv)
    for s in a.stage:
        {"engine": engine, "app": lambda: app(a.tauri), "check": check}[s]()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
