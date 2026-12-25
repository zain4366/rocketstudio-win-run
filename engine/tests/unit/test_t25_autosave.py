"""SH-08 (T25): the copy of unsaved work: when it is written, when it goes, which copies are offered, and what a kill leaves behind."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rocketstudio.api.session import ProjectSession, SessionError
from rocketstudio.core import autosave as A


def edited(n: int = 1) -> ProjectSession:
    s = ProjectSession()
    s.new("Test")
    for i in range(n):
        s.set_inputs("mc", {"runs": 100 + i})
    return s


def test_when_the_copy_is_written(tmp_path):
    s = ProjectSession()
    s.new("Test")
    a = A.Autosave(s, tmp_path)
    assert not a.tick(0.0) and a.offers() == [] and not a.path.exists()                 # nothing unsaved, no copy
    s.set_inputs("mc", {"runs": 100})
    assert not a.tick(1.0) and not a.tick(1.0 + A.QUIET_S - 0.1) and a.tick(1.0 + A.QUIET_S)
    assert not a.tick(60.0)                                                             # nothing new since
    t, wrote = 100.0, None                                                              # a change every second: never quiet, but written in time
    first = t
    while wrote is None and t < 300:
        s.set_inputs("mc", {"runs": int(t)})
        if a.tick(t):
            wrote = t
        t += 1.0
    assert wrote is not None and wrote - first <= A.MAX_WAIT_S + A.TICK_S < A.INTERVAL_S
    assert A.MAX_WAIT_S + 2 * A.TICK_S < A.INTERVAL_S == 60.0


def test_a_save_a_new_project_and_a_clean_exit_remove_it(tmp_path):
    for end in ("save", "new", "exit"):
        s = edited()
        a = A.Autosave(s, tmp_path)
        assert a.write() and a.path.exists()
        if end == "save":
            s.save(str(tmp_path / "x.rocketstudio"))
            a.tick(1.0)
        elif end == "new":
            s.new("Other")
            a.tick(1.0)
        else:
            a.close()
        assert not a.path.exists() and A.Autosave(ProjectSession(), tmp_path).offers() == []
        a.close()


CHILD = """
import sys, time
from rocketstudio.api.session import ProjectSession
from rocketstudio.core.autosave import Autosave
s = ProjectSession()
s.new("Kid \\u00e4")
s.set_inputs("mc", {"runs": 123})
s.path = sys.argv[2] or None
a = Autosave(s, sys.argv[1])
a.write()
print(a.id, flush=True)
time.sleep(60)
"""


@pytest.fixture()
def killed(tmp_path):
    """The id of a copy left by a process that was killed; `alive` before the kill is checked here."""
    mine = tmp_path / "mine.rocketstudio"
    p = subprocess.Popen([sys.executable, "-c", CHILD, str(tmp_path), str(mine)], stdout=subprocess.PIPE, text=True,
                         env=dict(os.environ, PYTHONPATH=str(Path(A.__file__).resolve().parents[2])))
    cid = p.stdout.readline().strip()
    here = A.Autosave(ProjectSession(), tmp_path)
    alive = here.offers()
    p.kill()
    p.wait()
    assert cid and alive == []                                                          # its window still ran: not offered
    return here, cid, mine


def test_a_killed_app_leaves_a_copy_that_opens(killed):
    a, cid, mine = killed
    o = a.offers()
    assert [x["id"] for x in o] == [cid] and o[0]["name"] == "Kid ä" and o[0]["path"] == str(mine) and o[0]["saved_utc"]
    st = a.open(cid)
    assert st["dirty"] and st["path"] == str(mine) and a.session.inputs_of("mc") == {"runs": 123}
    assert not mine.exists()                                                            # the user's file is written by Save, never by this
    assert a.offers() == [] and a.path.exists()                                         # the work is in this run's own copy now
    with pytest.raises(SessionError):
        a.open(cid)


def test_discard_and_names_that_are_no_copies(killed):
    a, cid, _ = killed
    for bad in ("nothing", "../" + cid, cid + "/..", ""):
        with pytest.raises(SessionError):
            a.discard(bad)
    a.discard(cid)
    assert a.offers() == [] and list(a.folder.glob(cid + "*")) == []


def test_a_damaged_copy_is_not_offered(killed):
    a, cid, _ = killed
    f = a.folder / (cid + A.EXT)
    data = f.read_bytes()
    for bad in (data[:-5], data[:40], b"", b"{}\n", data.replace(b"123", b"124"), b"\xff" * 50):
        f.write_bytes(bad)
        assert a.offers() == []
    f.write_bytes(data)
    assert len(a.offers()) == 1


def test_the_thread_writes_by_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "QUIET_S", 0.05)
    monkeypatch.setattr(A, "TICK_S", 0.02)
    s = edited()
    a = A.Autosave(s, tmp_path)
    a.start()
    t = time.monotonic()
    while not a.path.exists() and time.monotonic() - t < 10:
        time.sleep(0.02)
    assert a.path.exists() and a.status()["last_utc"] and a.status()["error"] is None
    a.close()


def test_a_full_disk_is_reported_and_harms_nothing(tmp_path, monkeypatch):
    s = edited()
    a = A.Autosave(s, tmp_path)
    monkeypatch.setattr(A.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    monkeypatch.setattr(A, "QUIET_S", 0.0)
    monkeypatch.setattr(A, "TICK_S", 0.02)
    a.start()
    t = time.monotonic()
    while a.error is None and time.monotonic() - t < 10:
        time.sleep(0.02)
    assert "No space" in a.error and s.dirty and not a.path.exists()
    a.close()
