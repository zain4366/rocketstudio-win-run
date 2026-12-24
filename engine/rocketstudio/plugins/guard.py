"""FLT-16: what holds a plugin while it runs (ADR-025 decision 5). Not a sandbox: code written to do harm can get around it.

`arm()` adds an audit hook to this process for good (Python has no way to take one out): from then on every connection, name look-up,
new process and native library is refused, and so is every file written outside the plugin's own folder while a plugin's code runs. Each
refusal is logged. A process that was armed is thrown away after its flight; the app's own processes are never armed.

`Watch` limits the time of one call. A thread stops the process when a call runs over; `faulthandler`'s timer, which does not need the
interpreter's lock, does the same a moment later when the plugin holds that lock (a huge power, a loop inside a C function). What was running is
written into a small memory-mapped file, so the app can say which plugin it was even then.
"""

from __future__ import annotations

import faulthandler
import json
import mmap
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

NET = ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo", "socket.sendto", "socket.sendmsg",
       "socket.bind")
PROCESS = ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "os.startfile", "os.startfile/2", "pty.spawn",
           "_winapi.CreateProcess")
NATIVE = ("ctypes.dlopen", "ctypes.dlsym", "ctypes.dlsym/handle")
CHANGE = ("sqlite3.connect", "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.truncate", "os.link", "os.symlink", "os.chmod", "os.chown", "os.utime", "shutil.rmtree",
          "shutil.move", "shutil.copyfile", "shutil.copytree", "shutil.make_archive", "shutil.unpack_archive")
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
GRACE_S = 1.0                     # the timer outside the interpreter's lock, after the thread's
MARKER = "running.bin"
MARKER_BYTES = 512
EXIT = 86


class PluginBlocked(PermissionError):
    """Raised inside the plugin when it tries something the guard refuses."""


class Guard:
    """One per process. `inside` is true while a plugin's code runs on the main thread."""

    def __init__(self) -> None:
        self.armed = False
        self.inside = False
        self.output: str | None = None
        self.current = ""
        self.refused: list[dict] = []
        self._main = threading.get_ident()
        self._own: set[int] = set()                     # threads of the guard itself

    def arm(self) -> None:
        if self.armed:
            return
        self._main = threading.get_ident()
        self.armed = True
        sys.dont_write_bytecode = True
        sys.addaudithook(self._hook)

    # ------------------------------------------------------------------ the hook
    def _refuse(self, what: str, detail: Any) -> None:
        if len(self.refused) < 100:
            self.refused.append({"plugin": self.current, "what": what, "detail": str(detail)[:200]})
        raise PluginBlocked(f"a plugin may not {what} ({str(detail)[:120]})")

    def _plugin_code(self) -> bool:
        me = threading.get_ident()
        return me not in self._own and (self.inside or me != self._main)

    def _outside(self, path: Any) -> bool:
        if isinstance(path, int) or path is None:
            return False
        try:
            p = os.path.realpath(os.fsdecode(path))
        except (TypeError, ValueError):
            return True
        if p in (os.path.realpath(os.devnull), os.devnull):
            return False
        return not (self.output and (p == self.output or p.startswith(self.output + os.sep)))

    def _hook(self, event: str, args: tuple) -> None:
        if event in NET:
            self._refuse("connect to anything", f"{event} {args[1:] if event == 'socket.connect' else args}")
        if event in PROCESS:
            self._refuse("start a program", event)
        if event[:4] not in ("open", "os.r", "os.m", "os.t", "os.l", "os.s", "os.c", "os.u", "shut", "ctyp", "sqli"):
            return
        if not self._plugin_code():
            return
        if event in NATIVE:
            self._refuse("load native code", args[0] if args else event)
        if event == "open":
            path, mode, flags = (tuple(args) + (None, None, 0))[:3]
            writes = any(c in mode for c in "wax+") if isinstance(mode, str) else bool((flags or 0) & WRITE_FLAGS)
            if writes and self._outside(path):
                self._refuse("write outside its own folder", path)
        elif event in CHANGE:
            for a in args[:2] if event in ("os.rename", "os.link", "os.symlink", "shutil.move", "shutil.copyfile", "shutil.copytree") else args[:1]:
                if event in ("shutil.copyfile", "shutil.copytree") and a is args[0]:
                    continue                                                    # reading the source is allowed
                if self._outside(a):
                    self._refuse("change files outside its own folder", a)


GUARD = Guard()


class Watch:
    """The time limit of one call."""

    def __init__(self, limit_s: float, folder: Path, on_timeout: Callable[[str, str, float], None]):
        self.limit, self.on_timeout = float(limit_s), on_timeout
        self._what: tuple[str, str] | None = None
        self._until = 0.0
        self._stop = False
        self._file = open(folder / MARKER, "w+b")  # noqa: SIM115 - lives as long as the process
        self._file.write(b"\0" * MARKER_BYTES)
        self._file.flush()
        self._map = mmap.mmap(self._file.fileno(), MARKER_BYTES)
        self._err = _stream()
        self._thread = threading.Thread(target=self._run, daemon=True, name="plugin-watch")
        self._thread.start()
        while self._thread.ident is None:
            time.sleep(0.001)
        GUARD._own.add(self._thread.ident)

    def enter(self, plugin: str, hook: str) -> None:
        text = json.dumps({"plugin": plugin, "hook": hook, "since": time.time(), "limit_s": self.limit}).encode()[:MARKER_BYTES - 1]
        self._map[:MARKER_BYTES] = text + b"\0" * (MARKER_BYTES - len(text))
        self._until = time.monotonic() + self.limit
        self._what = (plugin, hook)
        faulthandler.dump_traceback_later(self.limit + GRACE_S, exit=True, file=self._err)

    def leave(self) -> None:
        faulthandler.cancel_dump_traceback_later()
        self._what = None
        self._map[0:1] = b"\0"

    def _run(self) -> None:
        while not self._stop:
            w = self._what
            if w is not None and time.monotonic() > self._until and self._what is w:
                self.on_timeout(w[0], w[1], self.limit)
            time.sleep(0.01)

    def close(self) -> None:
        self._stop = True
        self._thread.join(1.0)
        self._map.close()
        self._file.close()


def _stream():
    for s in (sys.stderr, sys.__stderr__):
        try:
            s.fileno()
            return s
        except (AttributeError, OSError, ValueError):
            continue
    return open(os.devnull, "w")  # noqa: SIM115


def running(folder: str | Path) -> dict | None:
    """What was running when a worker went away: {plugin, hook, since, limit_s}, or None if it was not in a plugin's call."""
    try:
        raw = (Path(folder) / MARKER).read_bytes().split(b"\0", 1)[0]
        d = json.loads(raw.decode("utf-8")) if raw else None
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("plugin") else None


def timeout_error(plugin: str, hook: str, limit_s: float) -> dict[str, str]:
    return {"code": "PLUGIN_TIMEOUT", "message": f"plugin {plugin} took more than {limit_s:g} s in one call of {hook}; the flight was stopped",
            "why": "a plugin that never returns would hold the flight for ever, so each call has a time limit",
            "fix": f"correct {plugin}, take it out of the flight, or raise the limit in Settings > Plugins", "field": "plugins"}
