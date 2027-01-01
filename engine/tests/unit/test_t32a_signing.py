"""The signing step and the Mac (T32a; ADR-037 decisions 26 and 27). Real tools are used by tools/t32a/signing.py and mac.py; here: what sign.py reads in a file, which certificates it refuses and that it
never shows a password, and how the engine finds its folders and ends with the app outside Windows. data/t32a/programs.json holds three programs of a kilobyte that do nothing: not signed, signed by a
certificate made for this test, and signed by one that ended in 2021 (their keys are deleted)."""

import base64
import json
import os
import plistlib
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "packaging"))

import sign  # noqa: E402

PROGRAMS = {k: base64.b64decode(v) for k, v in json.loads((ROOT / "engine" / "tests" / "data" / "t32a" / "programs.json").read_text(encoding="utf-8")).items()}
E = "ROCKETSTUDIO_SIGN_"


@pytest.fixture(autouse=True)
def no_certificate(monkeypatch):
    for k in [k for k in os.environ if k.startswith(E)]:
        monkeypatch.delenv(k)


def program(tmp_path, kind):
    f = tmp_path / f"{kind}.exe"
    f.write_bytes(PROGRAMS[kind])
    return f


def service(tmp_path, body):
    """A stand-in for a signing service's command."""
    f = tmp_path / "service.py"
    f.write_text("import sys, shutil\n" + body, encoding="utf-8")
    q = '"' if os.name == "nt" else ""
    return f"{q}{sys.executable}{q} {q}{f}{q} {{file}}"


def test_what_a_file_says_about_its_signature(tmp_path):
    assert sign.look(program(tmp_path, "plain")) == {"signed": False}
    s = sign.look(program(tmp_path, "signed"))
    assert (s["signed"], s["by"], s["intact"], s["expired"], s["stamped"]) == (True, "Test Signer", True, False, False) and s["until"].startswith("2126")
    assert sign.look(program(tmp_path, "ended"))["expired"] is True


@pytest.mark.parametrize("at", [0x40 + 8, 600, 1000])
def test_one_changed_byte_is_noticed(tmp_path, at):
    raw = bytearray(PROGRAMS["signed"])
    raw[at] ^= 1
    f = tmp_path / "changed.exe"
    f.write_bytes(raw)
    s = sign.look(f)
    assert s["signed"] and not s["intact"] and "CHANGED" in sign.words(f.name, s)
    assert sign.main(["check", str(f)]) == 1


@pytest.mark.parametrize("data", [b"", b"MZ", b"not a program at all" * 20, b"MZ" + b"\0" * 58 + b"\xff\xff\xff\x00" + b"\0" * 100])
def test_what_is_no_program_is_said(tmp_path, data):
    f = tmp_path / "x.exe"
    f.write_bytes(data)
    with pytest.raises(sign.SignError, match="x.exe is not a Windows program"):
        sign.look(f)


def test_a_damaged_signature_is_said(tmp_path):
    raw = bytearray(PROGRAMS["signed"])
    raw[1024 + 8:1024 + 40] = b"\xff" * 32
    f = tmp_path / "damaged.exe"
    f.write_bytes(raw)
    with pytest.raises(sign.SignError, match="cannot be read"):
        sign.look(f)


def test_without_a_certificate_nothing_is_signed_and_it_is_said(tmp_path, capsys):
    f, conf = program(tmp_path, "plain"), tmp_path / "sign.json"
    assert sign.main(["plan", str(conf)]) == 0 and json.loads(conf.read_text(encoding="utf-8")) == {}
    assert sign.main(["sign", str(f)]) == 0 and f.read_bytes() == PROGRAMS["plain"]
    assert capsys.readouterr().out.count("not signed") == 2


def test_with_a_certificate_tauri_is_told_to_call_this_step(tmp_path, monkeypatch):
    monkeypatch.setenv(E + "COMMAND", "service {file}")
    conf = tmp_path / "sign.json"
    assert sign.main(["plan", str(conf)]) == 0
    c = json.loads(conf.read_text(encoding="utf-8"))["bundle"]["windows"]["signCommand"]
    assert c["args"][0].endswith("sign.py") and c["args"][1:] == ["sign", "%1"] and "service" not in conf.read_text(encoding="utf-8")


@pytest.mark.parametrize("env,words", [
    ({"THUMBPRINT": "12 34"}, "not a thumbprint"), ({"COMMAND": "service"}, "has no {file}"), ({"PFX": "/nowhere/c.pfx"}, "is not there"), ({"PFX": str(ROOT / "shared" / "constants.json")}, "repository's folder"),
    ({"THUMBPRINT": "A" * 40, "COMMAND": "service {file}"}, "keep one"),
])
def test_a_certificate_that_cannot_be_used_stops_the_build(tmp_path, monkeypatch, capsys, env, words):
    for k, v in env.items():
        monkeypatch.setenv(E + k, v)
    f = program(tmp_path, "plain")
    assert sign.main(["sign", str(f)]) == 1 and sign.main(["plan", str(tmp_path / "p.json")]) == 1
    assert words in capsys.readouterr().err and f.read_bytes() == PROGRAMS["plain"]


@pytest.mark.parametrize("body,code,words", [
    ("shutil.copyfile(sys.argv[1].replace('plain', 'signed'), sys.argv[1])", 0, "signed by Test Signer"),
    ("sys.exit('the service is closed')", 1, "the service is closed"),
    ("pass", 1, "holds no signature"),                                                                                 # it says done and did nothing
    ("shutil.copyfile(sys.argv[1].replace('plain', 'ended'), sys.argv[1])", 1, "ended on 2021-01-01"),
])
def test_a_signing_service_is_believed_only_after_a_look(tmp_path, monkeypatch, capsys, body, code, words):
    f = program(tmp_path, "plain")
    program(tmp_path, "signed")
    program(tmp_path, "ended")
    monkeypatch.setenv(E + "COMMAND", service(tmp_path, body))
    assert sign.main(["sign", str(f)]) == code
    said = capsys.readouterr()
    assert words in said.out + said.err


def test_a_password_is_never_shown(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sign, "_command", lambda c, f, out, pw, stamp: [sys.executable, "-c", f"import sys; sys.exit('bad password {c['password']}')"])
    monkeypatch.setattr(sign.shutil, "which", lambda t: "x")
    monkeypatch.setattr(sign, "ROOT", ROOT / "shared")                                                                 # the folder of the tests can lie inside the repository
    (tmp_path / "c.pfx").write_bytes(b"x")
    monkeypatch.setenv(E + "PFX", str(tmp_path / "c.pfx"))
    monkeypatch.setenv(E + "PASSWORD", "open sesame")
    assert sign.main(["sign", str(program(tmp_path, "plain"))]) == 1
    said = capsys.readouterr()
    assert "sesame" not in said.out + said.err and "bad password ***" in said.err


def test_the_record_does_not_name_the_product(tmp_path):
    name = json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]
    f = tmp_path / f"{name}_setup.exe"
    f.write_bytes(PROGRAMS["signed"])
    assert sign.main(["check", str(f), "--record", str(tmp_path / "r.json")]) == 0
    text = (tmp_path / "r.json").read_text(encoding="utf-8")
    assert name not in text and json.loads(text)["files"]["<APP_NAME>_setup.exe"]["by"] == "Test Signer"


def test_the_windows_build_calls_the_step():
    ps = (ROOT / "tools" / "run_T2.ps1").read_text(encoding="utf-8")
    assert "sign.py'), 'plan', $signJson" in ps and "'--config', $signJson" in ps and "'check', $exe" in ps


# ----------------------------------------------------------------------------- the Mac

def test_the_macs_folders(monkeypatch, tmp_path):
    from rocketstudio.core import appinfo
    monkeypatch.delenv("ROCKETSTUDIO_USER_DATA", raising=False)
    home = Path.home()
    monkeypatch.setattr(appinfo.Path, "home", classmethod(lambda cls: home))                                            # on Windows a path cannot be made while os.name says "posix"
    monkeypatch.setattr(appinfo.os, "name", "posix")
    monkeypatch.setattr(appinfo.sys, "platform", "darwin")
    assert appinfo.standard_data_dir().parts[-3:] == ("Library", "Application Support", "rocketstudio")


def test_the_engine_sees_the_end_of_its_parent(monkeypatch):
    from rocketstudio.api import winproc
    who = {"ppid": 4242}
    ended = threading.Event()
    killed = []
    monkeypatch.setattr(winproc.os, "name", "posix")
    monkeypatch.setattr(winproc.os, "getppid", lambda: who["ppid"])
    monkeypatch.setattr(winproc.os, "getpgrp", os.getpid, raising=False)
    monkeypatch.setattr(winproc.os, "killpg", lambda g, s: killed.append(g), raising=False)
    monkeypatch.setattr(winproc.signal, "SIGKILL", 9, raising=False)

    monkeypatch.setattr(winproc.os, "_exit", lambda code: ended.set())
    monkeypatch.setattr(winproc, "PARENT_POLL_S", 0.01)
    assert winproc.watch_parent(0) is False and winproc.watch_parent(4242) is True
    time.sleep(0.1)
    assert not ended.is_set()
    who["ppid"] = 1                                                                                                    # the system takes the children of a process that ended, even before anyone waited for it
    assert ended.wait(3) and killed == [os.getpid()]


@pytest.mark.skipif(os.name == "nt", reason="Windows ends the engine with a Job Object (verify_T2 K7)")
def test_the_engine_ends_with_the_app_for_real(tmp_path):
    code = ("import os, subprocess, sys\np = subprocess.Popen([sys.executable, '-c', \"import sys, time; from rocketstudio.api import winproc; winproc.watch_parent(int(sys.argv[1])); print('up', flush=True); "
            "time.sleep(60)\", str(os.getpid())], process_group=0)\nprint(p.pid, flush=True)\np.wait()")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "engine")}
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=env)
    lines = [p.stdout.readline().strip(), p.stdout.readline().strip()]
    pid = int(next(x for x in lines if x != "up"))
    p.kill()
    p.wait()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5:
        try:
            if "Z" in Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]:
                break
        except OSError:
            break
        time.sleep(0.02)
    assert time.monotonic() - t0 < 4


def test_the_macs_settings():
    c = json.loads((ROOT / "app" / "src-tauri" / "tauri.macos.conf.json").read_text(encoding="utf-8"))["bundle"]
    assert set(c["targets"]) == {"app", "dmg"} and all((ROOT / "app" / "src-tauri" / i).is_file() for i in c["icon"])
    data = (ROOT / "app" / "src-tauri" / "icons" / "icon.icns").read_bytes()
    assert data[:4] == b"icns" and int.from_bytes(data[4:8], "big") == len(data) and data[16:24] == b"\x89PNG\r\n\x1a\n"
    assert plistlib.loads((ROOT / "app" / "src-tauri" / "Info.plist").read_bytes()) == {"NSAppTransportSecurity": {"NSAllowsLocalNetworking": True}}
    rust = (ROOT / "app" / "src-tauri" / "src" / "main.rs").read_text(encoding="utf-8")
    assert re.search(r'cfg\(not\(windows\)\)\]\nconst SIDECAR_EXE: &str = "rocketstudio-sidecar";', rust) and "process_group(0)" in rust
