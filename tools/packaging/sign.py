"""The signing step of the Windows build (T32a, ADR-037 decision 26; docs/signing.md).

  python tools/packaging/sign.py plan OUT.json     what will sign, in words; writes the part of Tauri's settings that makes it sign the program, the installer and the uninstaller ({} when nothing will)
  python tools/packaging/sign.py sign FILE ...     signs each file and looks at it again; without a certificate it says "not signed" and changes nothing
  python tools/packaging/sign.py check FILE ...    who signed each file, and whether it is still the file that was signed [--record OUT.json]

The certificate is named by the environment of the build, never by a file of this repository. One of:
  ROCKETSTUDIO_SIGN_THUMBPRINT   a certificate in the Windows store, a hardware key's too (signtool)
  ROCKETSTUDIO_SIGN_COMMAND      a signing service's own command, with {file} where the file's name goes
  ROCKETSTUDIO_SIGN_PFX          a certificate file outside this repository, its password in ROCKETSTUDIO_SIGN_PASSWORD (signtool, elsewhere osslsigncode)
and with any of them but the command ROCKETSTUDIO_SIGN_TIMESTAMP, the address of the certificate seller's time stamp service: without it the signature ends with the certificate.
Exit codes: 0 done, or nothing to sign with; 1 a certificate is named and something is wrong with it; 2 usage."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E = "ROCKETSTUDIO_SIGN_"
NOT_SIGNED = "not signed: no certificate is named (docs/signing.md). Windows will warn when the installer is opened"


class SignError(Exception):
    pass


# ----------------------------------------------------------------------------- what is in a signed file

def _der(b: bytes, i: int) -> tuple[int, int, int]:
    """(tag, where its content starts, where it ends) of the DER element at i."""
    tag, n, j = b[i], b[i + 1], i + 2
    if n & 0x80:
        k = n & 0x7F
        n, j = int.from_bytes(b[j:j + k], "big"), j + k
    if j + n > len(b):
        raise ValueError("cut off")
    return tag, j, j + n


def _kids(b: bytes, i: int, end: int) -> list[tuple[int, int, int, int]]:
    """(tag, start of the element, start of its content, end) of everything between i and end."""
    out = []
    while i < end:
        tag, a, z = _der(b, i)
        out.append((tag, i, a, z))
        i = z
    return out


def _time(tag: int, s: str) -> datetime:
    if tag == 0x17:                                                                                                     # UTCTime: two digits for the year
        s = ("19" if int(s[:2]) >= 50 else "20") + s
    return datetime.strptime(s, "%Y%m%d%H%M%SZ").replace(tzinfo=timezone.utc)


def _name(b: bytes, a: int, z: int) -> str:
    """The common name of an X.501 name, else its organisation."""
    got = {}
    for _, _, sa, sz in _kids(b, a, z):
        for _, _, qa, qz in _kids(b, sa, sz):
            oid, val = _kids(b, qa, qz)[:2]
            raw = b[val[2]:val[3]]
            got[b[oid[2]:oid[3]]] = raw.decode("utf-16-be" if val[0] == 0x1E else "utf-8", "replace")
    return got.get(b"\x55\x04\x03") or got.get(b"\x55\x04\x0a") or "?"


def look(path: Path) -> dict:
    """{signed, by, until, intact, stamped} of a Windows program. `intact`: the file is the one that was signed (its Authenticode SHA-256 stands in the signature). Read here, not by the tool that signed."""
    data = path.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0] if data[:2] == b"MZ" and len(data) > 0x40 else 0
    if not pe or data[pe:pe + 4] != b"PE\0\0":
        raise SignError(f"{path.name} is not a Windows program")
    opt = pe + 24
    entry = opt + (112 if struct.unpack_from("<H", data, opt)[0] == 0x20B else 96) + 4 * 8
    at, size = struct.unpack_from("<II", data, entry)
    if not at or not size:
        return {"signed": False}
    h = hashlib.sha256()
    for a, z in ((0, opt + 64), (opt + 68, entry), (entry + 8, at)):                                                    # without the checksum, the place that names the signature, and the signature
        h.update(data[a:z])
    h.update(data[at + size:])
    b = data[at + 8:at + struct.unpack_from("<I", data, at)[0]]
    try:
        _, a, z = _der(b, 0)
        _, a, z = _der(b, _kids(b, a, z)[1][2])                                                                         # ContentInfo > [0] > SignedData
        parts = _kids(b, a, z)
        content = next(p for p in parts if p[0] == 0x30)
        certs = next(p for p in parts if p[0] == 0xA0)
        info = _kids(b, *_kids(b, parts[-1][2], parts[-1][3])[0][2:])
        serial = b[slice(*_kids(b, *info[1][2:])[1][2:])]
        who = None
        for c in _kids(b, certs[2], certs[3]):
            tbs = [k for k in _kids(b, *_kids(b, c[2], c[3])[0][2:]) if k[0] != 0xA0]                                   # serial, algorithm, issuer, validity, subject
            if b[slice(*tbs[0][2:])] == serial:
                until = _kids(b, *tbs[3][2:])[1]
                who = {"by": _name(b, *tbs[4][2:]), "until": _time(until[0], b[until[2]:until[3]].decode("ascii"))}
        if who is None:
            raise ValueError("no certificate of the signer")
    except (ValueError, IndexError, StopIteration) as exc:
        raise SignError(f"{path.name} holds a signature that cannot be read ({exc})") from None
    stamp = any(oid in b for oid in (bytes.fromhex("2b060104018237030301"), bytes.fromhex("2a864886f70d010906")))         # RFC 3161 token, or the older counter-signature
    return {"signed": True, "by": who["by"], "until": who["until"].strftime("%Y-%m-%d"), "expired": who["until"] < datetime.now(timezone.utc), "intact": h.digest() in b[content[2]:content[3]], "stamped": stamp}


# ----------------------------------------------------------------------------- what signs

def _signtool() -> str | None:
    if os.name != "nt":                                                                                                 # another program has that name on Linux
        return None
    found = shutil.which("signtool")
    if found:
        return found
    kits = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    hits = sorted(kits.glob("10.*/x64/signtool.exe"), key=lambda p: [int(x) for x in re.findall(r"\d+", p.parent.parent.name)])
    return str(hits[-1]) if hits else None


def certificate(env=os.environ) -> dict | None:
    """{kind, says, ...} of the certificate the environment names, None without one. Raises SignError when it cannot be used."""
    named = [k for k in ("THUMBPRINT", "COMMAND", "PFX") if (env.get(E + k) or "").strip()]
    if not named:
        return None
    if len(named) > 1:
        raise SignError(f"more than one certificate is named ({', '.join(E + k for k in named)}): keep one")
    kind, value = named[0], env[E + named[0]].strip()
    if kind == "COMMAND":
        if "{file}" not in value:
            raise SignError(f"{E}COMMAND has no {{file}}: it says where the file's name goes")
        return {"kind": kind, "command": value, "says": "a signing service's command"}
    if kind == "THUMBPRINT":
        if not re.fullmatch(r"[0-9A-Fa-f]{40}", value.replace(" ", "")):
            raise SignError(f"{E}THUMBPRINT is not a thumbprint: 40 digits and letters A to F, as the certificate's Details tab shows them")
        if not _signtool():
            raise SignError("signtool was not found: install the Windows SDK's signing tools")
        return {"kind": kind, "thumbprint": value.replace(" ", ""), "says": f"the certificate {value.replace(' ', '')[:8]}… of the Windows store"}
    p = Path(value).expanduser().resolve()
    if not p.is_file():
        raise SignError(f"the certificate file {p.name} is not there")
    if p.is_relative_to(ROOT):
        raise SignError(f"the certificate file {p.name} lies in the repository's folder: move it out, so that it can never be committed")
    if not (_signtool() or shutil.which("osslsigncode")):
        raise SignError("neither signtool nor osslsigncode was found")
    return {"kind": kind, "pfx": str(p), "password": env.get(E + "PASSWORD") or "", "says": f"the certificate file {p.name}"}


def _command(c: dict, f: Path, out: Path | None, pw: Path | None, stamp: str) -> list[str] | str:
    """The command line for one file. `out`: osslsigncode writes another file. On Windows a service's command is one line, which Windows takes apart by its own rules: a path in quotes stays one word."""
    if c["kind"] == "COMMAND":
        if os.name == "nt":
            return c["command"].replace('"{file}"', "{file}").replace("{file}", f'"{f}"')
        return [x.replace("{file}", str(f)) for x in shlex.split(c["command"])]
    tool = _signtool()
    if tool:
        who = ["/sha1", c["thumbprint"]] if c["kind"] == "THUMBPRINT" else ["/f", c["pfx"], *(["/p", c["password"]] if c["password"] else [])]
        return [tool, "sign", "/q", "/fd", "sha256", *who, *(["/tr", stamp, "/td", "sha256"] if stamp else []), str(f)]
    return ["osslsigncode", "sign", "-h", "sha256", "-pkcs12", c["pfx"], *(["-readpass", str(pw)] if pw else []), *(["-ts", stamp] if stamp else []), "-in", str(f), "-out", str(out)]


def sign(f: Path, c: dict) -> dict:
    """Sign one file and look at it again. What the tool prints is shown without the password."""
    stamp = (os.environ.get(E + "TIMESTAMP") or "").strip()
    hide = lambda s: s.replace(c["password"], "***") if c.get("password") else s  # noqa: E731
    with tempfile.TemporaryDirectory(prefix="sign_") as td:
        out, pw = None, None
        if c["kind"] == "PFX" and not _signtool():
            out = Path(td) / "signed.exe"
            if c["password"]:
                pw = Path(td) / "p"
                pw.touch(0o600)
                pw.write_text(c["password"], encoding="utf-8")
        r = subprocess.run(_command(c, f, out, pw, stamp), capture_output=True, text=True, errors="replace")
        if r.returncode:
            raise SignError(f"{f.name} was not signed: " + (hide((r.stderr + r.stdout).strip())[-400:] or f"the tool answered {r.returncode}"))
        if out:
            os.chmod(out, f.stat().st_mode)
            shutil.copyfile(out, f)
    now = look(f)
    if not now["signed"] or not now["intact"]:
        raise SignError(f"{f.name} was not signed: the tool said it was, but the file {'changed' if now['signed'] else 'holds no signature'}")
    if now["expired"]:
        raise SignError(f"{f.name} was signed with a certificate that ended on {now['until']}")
    return now


def words(name: str, s: dict) -> str:
    if not s["signed"]:
        return f"{name}: not signed"
    return f"{name}: signed by {s['by']} (until {s['until']}), {'with' if s['stamped'] else 'without'} a time stamp" + ("" if s["intact"] else "; THE FILE WAS CHANGED AFTER IT WAS SIGNED")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="sign.py")
    ap.add_argument("do", choices=("plan", "sign", "check"))
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--record", type=Path)
    a = ap.parse_args(argv)
    try:
        if a.do == "check":
            got = {f.name: look(f) for f in a.files}
            for n, s in got.items():
                print(words(n, s))
            if a.record:
                a.record.parent.mkdir(parents=True, exist_ok=True)
                app = json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]                   # never in a result file (verify_T0 C4)
                a.record.write_text(json.dumps({"signed": all(s["signed"] for s in got.values()), "files": {n.replace(app, "<APP_NAME>"): s for n, s in got.items()}}, indent=1) + "\n", encoding="utf-8")
            return 0 if all(s.get("intact", True) for s in got.values()) else 1
        c = certificate()
        if a.do == "plan":
            conf = {} if c is None else {"bundle": {"windows": {"signCommand": {"cmd": sys.executable, "args": [str(Path(__file__).resolve()), "sign", "%1"]}}}}
            a.files[0].parent.mkdir(parents=True, exist_ok=True)
            a.files[0].write_text(json.dumps(conf) + "\n", encoding="utf-8")
            print(NOT_SIGNED if c is None else f"signed with {c['says']}" + ("" if c["kind"] == "COMMAND" or os.environ.get(E + "TIMESTAMP") else f"; {E}TIMESTAMP is not set, so the signature ends with the certificate"))
            return 0
        if c is None:
            print(NOT_SIGNED)
            return 0
        for f in a.files:
            print(words(f.name, sign(f, c)))
        return 0
    except (SignError, OSError) as exc:
        print(f"sign.py: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
