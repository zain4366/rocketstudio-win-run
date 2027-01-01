"""The signing step (verify_T32a S1; ADR-037 decision 26), measured with what ships: Tauri builds the real Windows program, its installer and its uninstaller on this Linux machine (x86_64-pc-windows-gnu,
makensis), calls tools/packaging/sign.py for each of them as it does on Windows, and a certificate made for this run and thrown away signs them. The engine is a stand-in (the packed one needs Windows).
The program, the engine and the uninstaller are then taken out of the
installer (7-Zip), because those are the ones a user gets, and looked at by sign.py's own reading and by osslsigncode, which also checks the certificate's chain.

Needs: mingw-w64, nsis, osslsigncode, openssl, 7zip, Rust with the target x86_64-pc-windows-gnu, and Tauri's command line (TAURI_CLI, else it is fetched into build/T32a)."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ("tools/packaging/sign.py", "tools/run_T2.ps1", "app/src-tauri/tauri.conf.json", "app/src-tauri/installer_hooks.nsh", "tools/t32a/signing.py")
WORK = ROOT / "build" / "T32a"
TARGET = "x86_64-pc-windows-gnu"
SIGN = ROOT / "tools" / "packaging" / "sign.py"


def _run(*argv, env=None, cwd=ROOT, **kw) -> subprocess.CompletedProcess:
    clean = {k: v for k, v in os.environ.items() if not k.startswith("ROCKETSTUDIO_SIGN_")}
    return subprocess.run([str(a) for a in argv], cwd=cwd, env={**clean, **(env or {})}, capture_output=True, text=True, errors="replace", **kw)


def tauri() -> str:
    if os.environ.get("TAURI_CLI"):
        return os.environ["TAURI_CLI"]
    cli = WORK / "node" / "node_modules" / ".bin" / "tauri"
    if not cli.exists():
        _run("npm", "install", "--prefix", WORK / "node", "--no-audit", "--no-fund", "--ignore-scripts", "@tauri-apps/cli@2.12.4", check=True)
    return str(cli)


def certificate(folder: Path, name: str, password: str) -> Path:
    """A self-made code-signing certificate for a day."""
    key, pem, pfx = folder / f"{name}.pem.key", folder / f"{name}.pem", folder / f"{name}.pfx"
    _run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", pem, "-days", "1", "-subj", f"/CN={name}", "-addext", "extendedKeyUsage=codeSigning", check=True)
    _run("openssl", "pkcs12", "-export", "-inkey", key, "-in", pem, "-out", pfx, "-passout", f"pass:{password}", check=True)
    return pfx


def build(folder: Path, env: dict) -> tuple[subprocess.CompletedProcess, dict[str, Path]]:
    """The installer, as tools/run_T2.ps1 builds it. Returns what was printed, the installer and what is inside it."""
    side = folder / "sidecar"
    side.mkdir(exist_ok=True)
    (folder / "e.c").write_text("int main(void){return 0;}\n", encoding="ascii")
    _run("x86_64-w64-mingw32-gcc", "-s", "-o", side / "rocketstudio-sidecar.exe", folder / "e.c", check=True)
    name = json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]
    was = json.loads((ROOT / "app" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))["bundle"]["resources"]
    (folder / "name.json").write_text(json.dumps({"productName": name, "bundle": {"resources": {**dict.fromkeys(was), f"{side}/": "sidecar/"}}}), encoding="utf-8")
    plan = _run(sys.executable, SIGN, "plan", folder / "sign.json", env=env)
    out = WORK / "target" / TARGET / "release"
    shutil.rmtree(out / "bundle", ignore_errors=True)
    r = _run(*tauri().split(), "build", "--target", TARGET, "--bundles", "nsis", "--config", folder / "name.json", "--config", folder / "sign.json", env={**env, "CARGO_TARGET_DIR": str(WORK / "target")}, cwd=ROOT / "app" / "src-tauri")
    r.stdout = plan.stdout + plan.stderr + r.stdout + r.stderr
    setup = next((out / "bundle" / "nsis").glob("*-setup.exe"), None)
    if setup is None:
        return r, {}
    inside = Path(tempfile.mkdtemp(dir=folder))
    _run("7z", "x", "-y", f"-o{inside}", setup, check=True)
    shutil.copy(setup, inside / "setup.exe")
    return r, {"program": inside / "rocketstudio.exe", "engine": inside / "sidecar" / "rocketstudio-sidecar.exe", "installer": inside / "setup.exe", "uninstaller": inside / "uninstall.exe"}


def measure() -> dict:
    sys.path.insert(0, str(SIGN.parent))
    import sign
    missing = [t for t in ("x86_64-w64-mingw32-gcc", "makensis", "osslsigncode", "openssl", "7z", "cargo") if not shutil.which(t)]
    if missing:
        raise SystemExit(f"not here: {', '.join(missing)}")
    WORK.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="t32a_sign_") as td:
        d = Path(td)
        password = secrets.token_hex(12)
        pfx = certificate(d, "T32a", password)
        env = {"ROCKETSTUDIO_SIGN_PFX": str(pfx), "ROCKETSTUDIO_SIGN_PASSWORD": password}
        r, got = build(d, env)
        if r.returncode:
            raise RuntimeError(r.stdout[-1500:])
        seen = {k: sign.look(f) for k, f in got.items()}
        chain = ["Signature verification: ok" in _run("osslsigncode", "verify", "-CAfile", d / "T32a.pem", f).stdout for f in got.values()]
        changed = d / "changed.exe"
        raw = bytearray(got["program"].read_bytes())
        raw[len(raw) // 3] ^= 1
        changed.write_bytes(raw)
        notices = not sign.look(changed)["intact"] and "ok" not in re.findall(r"Signature verification: (\w+)", _run("osslsigncode", "verify", "-CAfile", d / "T32a.pem", changed).stdout)
        bad, nothing = build(d, {**env, "ROCKETSTUDIO_SIGN_PASSWORD": "not this one"})
        none, without = build(d, {})
        logs = r.stdout + bad.stdout + none.stdout
        ours = _run(sys.executable, SIGN, "sign", got["program"], env={"ROCKETSTUDIO_SIGN_PFX": str(ROOT / "app" / "src-tauri" / "icons" / "icon.ico")})
        tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
        secret_files = [f for f in tracked if re.search(r"\.(pfx|p12|pvk|key|cer|crt|pem)$", f, re.I)]
        secret_text = subprocess.run(["git", "grep", "-l", "-E", r"BEGIN [A-Z ]*PRIVATE KEY"], cwd=ROOT, capture_output=True, text=True).stdout.split()
        return {"signs_all_three": len(seen) == 4 and all(s["signed"] and s["intact"] and s["by"] == "T32a" for s in seen.values()), "verifies_after": all(chain) and len(chain) == 4 and notices,
                "unsigned_said": none.returncode == 0 and "not signed" in none.stdout and len(without) == 4 and not any(sign.look(f)["signed"] for f in without.values()),
                "bad_certificate_stops": bad.returncode != 0 and "was not signed" in bad.stdout and not nothing,
                "no_secret_in_log": password not in logs and "not this one" not in logs, "no_secret_in_repo": not secret_files and not [f for f in secret_text if not f.endswith("signing.py")] and ours.returncode == 1 and "repository's folder" in ours.stderr,
                "files": [{"what": k, "bytes": f.stat().st_size, **seen[k]} for k, f in got.items()],
                "tool": _run("osslsigncode", "--version").stdout.splitlines()[0], "secret_files": secret_files + secret_text}
