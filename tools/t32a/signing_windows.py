"""The signing step with Windows' own signtool (ADR-037 decision 26): python tools/t32a/signing_windows.py, on a GitHub Windows machine.
A code-signing certificate for a day is made on this machine, used from a file and from the Windows store on a program of a kilobyte that does nothing, and taken away again. Writes
results/T32a/windows/signing.json. The Linux part (tools/t32a/signing.py) signs the real program and its installer; this one is about signtool, which Linux does not have."""

from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIGN = ROOT / "tools" / "packaging" / "sign.py"
NAME = "T32a test, one day"


def shell(script: str, **env) -> str:
    return subprocess.run(["powershell", "-NoProfile", "-Command", script], env={**os.environ, **env}, capture_output=True, text=True, check=True).stdout.strip()


def sign(*argv, **env) -> subprocess.CompletedProcess:
    clean = {k: v for k, v in os.environ.items() if not k.startswith("ROCKETSTUDIO_SIGN_")}
    return subprocess.run([sys.executable, str(SIGN), *map(str, argv)], env={**clean, **env}, capture_output=True, text=True, errors="replace", cwd=ROOT)


def main() -> int:
    sys.path.insert(0, str(SIGN.parent))
    import sign as S
    if os.name != "nt":
        print("only on Windows")
        return 2
    plain = base64.b64decode(json.loads((ROOT / "engine/tests/data/t32a/programs.json").read_text(encoding="utf-8"))["plain"])
    word, got, thumb = secrets.token_hex(12), {"signtool": Path(S._signtool() or "none").parent.parent.name}, ""
    with tempfile.TemporaryDirectory(prefix="t32a_sign_") as td:
        d = Path(td)
        pfx, a, b = d / "test.pfx", d / "file.exe", d / "store.exe"
        a.write_bytes(plain)
        b.write_bytes(plain)
        try:
            thumb = shell("$c = New-SelfSignedCertificate -Type CodeSigningCert -Subject ('CN=' + $env:T_NAME) -CertStoreLocation Cert:\\CurrentUser\\My -NotAfter (Get-Date).AddDays(1); "
                          "$null = Export-PfxCertificate -Cert $c -FilePath $env:T_PFX -Password (ConvertTo-SecureString $env:T_WORD -AsPlainText -Force); $c.Thumbprint", T_NAME=NAME, T_PFX=str(pfx), T_WORD=word)
            wrong = sign("sign", a, ROCKETSTUDIO_SIGN_PFX=str(pfx), ROCKETSTUDIO_SIGN_PASSWORD="not it")
            got["wrong_password_stops"] = wrong.returncode == 1 and a.read_bytes() == plain and "not it" not in wrong.stdout + wrong.stderr
            one = sign("sign", a, ROCKETSTUDIO_SIGN_PFX=str(pfx), ROCKETSTUDIO_SIGN_PASSWORD=word)
            two = sign("sign", b, ROCKETSTUDIO_SIGN_THUMBPRINT=thumb)
            got["said"] = [x.strip()[-300:] for x in (wrong.stderr, one.stdout + one.stderr, two.stdout + two.stderr)]
            for key, f, r in (("from_a_file", a, one), ("from_the_store", b, two)):
                s = S.look(f)
                got[key] = r.returncode == 0 and s["signed"] and s["intact"] and s["by"] == NAME
            got["password_never_shown"] = all(word not in r.stdout + r.stderr for r in (wrong, one, two))
            # Windows' own reading: the file is as signed, and only the maker is unknown to this machine
            got["windows_says"] = shell("(Get-AuthenticodeSignature $env:T_FILE).Status", T_FILE=str(a))
            x = bytearray(a.read_bytes())
            x[0x200] ^= 1
            a.write_bytes(x)
            got["changed_file_noticed"] = not S.look(a)["intact"] and shell("(Get-AuthenticodeSignature $env:T_FILE).Status", T_FILE=str(a)) == "HashMismatch"
        finally:
            if thumb:
                shell("Remove-Item ('Cert:\\CurrentUser\\My\\' + $env:T_THUMB)", T_THUMB=thumb)
    out = ROOT / "results" / "T32a" / "windows"
    out.mkdir(parents=True, exist_ok=True)
    (out / "signing.json").write_text(json.dumps(got, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(got, indent=1))
    return 0 if all(v is not False for v in got.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
