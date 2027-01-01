"""What can be known about the Mac app without a Mac (verify_T32a X1; ADR-037 decision 27): the shell is compiled for both processors (cargo check, with clang for the one Objective-C file; nothing is linked), the
settings of the bundle and its icon are read back, the engine uses the Mac's folders, the engine and its workers end when the app is killed (the code that macOS runs; here on Linux, which has no Job Object
either), and the recipe for a real Mac is complete. The build itself needs a Mac: tools/ci/public/mac-build.yml.

Needs: clang, llvm-ar, Rust with the targets aarch64-apple-darwin and x86_64-apple-darwin."""

from __future__ import annotations

import json
import os
import plistlib
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "app" / "src-tauri"
FILES = ("app/src-tauri/src/main.rs", "app/src-tauri/Cargo.lock", "app/src-tauri/tauri.conf.json", "app/src-tauri/tauri.macos.conf.json", "app/src-tauri/Info.plist", "app/sidecar/rocketstudio-sidecar.spec",
         "engine/rocketstudio/api/winproc.py", "engine/rocketstudio/core/appinfo.py", "tools/packaging/build_mac.py", "tools/ci/public/mac-build.yml", "tools/t32a/mac.py")
TARGETS = ("aarch64-apple-darwin", "x86_64-apple-darwin")
STAND_IN = """
import os, subprocess, sys
p = subprocess.Popen([sys.executable, "-u", "-m", "rocketstudio.api"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, process_group=0, env={**os.environ, "ROCKETSTUDIO_PARENT_PID": str(os.getpid())})
print(p.pid, flush=True)
for ln in p.stdout:
    print(ln.decode().strip(), flush=True)
"""


def compiled(target: str) -> str:
    u = target.replace("-", "_")
    env = {**os.environ, f"CC_{u}": "clang", f"AR_{u}": "llvm-ar", "CARGO_TARGET_DIR": str(ROOT / "build" / "T32a" / "target"), "TAURI_CONFIG": '{"bundle":{"resources":null}}'}       # the packed engine is not here
    r = subprocess.run(["cargo", "check", "--locked", "--manifest-path", str(SHELL / "Cargo.toml"), "--target", target], env=env, capture_output=True, text=True)
    warned = re.findall(r"^warning: (?!build failed).*", r.stderr, re.M)
    return "ok" if r.returncode == 0 and not warned else (warned or [r.stderr[-600:]])[0]


def bundle_config() -> tuple[bool, dict]:
    from PIL import Image
    c = json.loads((SHELL / "tauri.macos.conf.json").read_text(encoding="utf-8"))["bundle"]
    icns = next(SHELL / i for i in c["icon"] if i.endswith(".icns"))
    im = Image.open(icns)
    sizes = {n * s for n, _, s in im.info["sizes"]}
    im.load()
    local = plistlib.loads((SHELL / "Info.plist").read_bytes())["NSAppTransportSecurity"]
    got = {"targets": c["targets"], "icon_px": sorted(sizes), "macos": c["macOS"]["minimumSystemVersion"], "signed_with": c["macOS"]["signingIdentity"], "http": local}
    return {"app", "dmg"} == set(c["targets"]) and {16, 32, 128, 256, 512, 1024} <= sizes and all((SHELL / i).is_file() for i in c["icon"]) and got["macos"] == "15.0" and local == {"NSAllowsLocalNetworking": True}, got


def engine_paths() -> tuple[bool, dict]:
    code = ("import sys, json, os; from pathlib import Path; sys.platform = 'darwin'; [os.environ.pop(k, None) for k in ('ROCKETSTUDIO_USER_DATA', 'ROCKETSTUDIO_USER_DATA_NOW')]; "
            "from rocketstudio.core import appinfo; from rocketstudio.mc import runner; print(json.dumps([str(appinfo.standard_data_dir().relative_to(Path.home())), runner.physical_cores()]))")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "engine", capture_output=True, text=True)
    folder, cores = json.loads(r.stdout) if r.returncode == 0 else (r.stderr[-300:], 0)
    rust, spec = (SHELL / "src" / "main.rs").read_text(encoding="utf-8"), (ROOT / "app" / "sidecar" / "rocketstudio-sidecar.spec").read_text(encoding="utf-8")
    ok = folder == "Library/Application Support/rocketstudio" and cores >= 1 and 'const SIDECAR_EXE: &str = "rocketstudio-sidecar";' in rust and '"*.dylib"' in spec and "list_ports_osx" in spec
    return ok, {"folder": folder, "cores": cores}


def _group(pgid: int) -> int:
    out = subprocess.run(["ps", "-A", "-o", "pgid=,stat="], capture_output=True, text=True, check=True).stdout
    return sum(1 for g, s in (ln.split()[:2] for ln in out.splitlines()) if int(g) == pgid and not s.startswith("Z"))


def ends_with_app() -> tuple[bool, dict]:
    with tempfile.TemporaryDirectory(prefix="t32a_mac_") as td:
        env = {**os.environ, "ROCKETSTUDIO_USER_DATA": td, "ROCKETSTUDIO_LOG_DIR": td}
        p = subprocess.Popen([sys.executable, "-c", STAND_IN], cwd=ROOT / "engine", stdout=subprocess.PIPE, text=True, env=env)
        pid = int(p.stdout.readline())
        while "ROCKETSTUDIO_READY" not in p.stdout.readline():
            pass
        t0 = time.monotonic()
        while _group(pid) < 3 and time.monotonic() - t0 < 30:                                                            # the engine and its two workers
            time.sleep(0.1)
        before = _group(pid)
        os.kill(p.pid, signal.SIGKILL)                                                                                  # not waited for: the watch must not need it
        t0 = time.monotonic()
        while _group(pid) and time.monotonic() - t0 < 10:
            time.sleep(0.02)
        left, took = _group(pid), time.monotonic() - t0
        p.wait()
        if left:
            os.killpg(pid, signal.SIGKILL)
    return before >= 3 and left == 0 and took < 3, {"processes": before, "left": left, "seconds": round(took, 2)}


def workflow() -> tuple[bool, dict]:
    import yaml
    w = yaml.safe_load((ROOT / "tools" / "ci" / "public" / "mac-build.yml").read_text(encoding="utf-8"))
    job = w["jobs"]["mac"]
    runs = "\n".join(s.get("run", "") for s in job["steps"])
    bash = [subprocess.run(["bash", "-n"], input=re.sub(r"\$\{\{[^}]*\}\}", "x", s["run"]), text=True, capture_output=True).returncode for s in job["steps"] if "run" in s]
    on = (w.get("on") or w.get(True))["push"]["branches"]                                                               # YAML 1.1 reads the word "on" as true
    got = {"runners": [m["runner"] for m in job["strategy"]["matrix"]["include"]], "branches": on, "steps": [s.get("name") or s.get("uses") for s in job["steps"]]}
    return all(f"build_mac.py {s}" in runs for s in ("engine", "app", "check")) and not any(bash) and got["runners"] == ["macos-15", "macos-15-intel"] and "secrets." not in runs, got


def measure() -> dict:
    out: dict = {"check": {t: compiled(t) for t in TARGETS}}
    for k, f in (("bundle_config", bundle_config), ("engine_paths", engine_paths), ("engine_ends_with_app", ends_with_app), ("workflow_ready", workflow)):
        out[k], out[f"{k}_found"] = f()
    return out
