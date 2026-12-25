"""Engine worker processes for the sidecar (ADR-002 finding 6, ADR-007).

Each engine (thermo = NASA CEA, flight = RocketPy) runs in its own child process: the same
executable started with `--worker <name>`. The sidecar's HTTP process never imports them, so

* the shell appears before NumPy/SciPy/CEA/RocketPy finish importing (amendment A2): each
  engine reports "ready" on its own and the UI fills in its status dot;
* CEA killing its process on bad input (T1: exit 0xC0000005) costs one request, not the app:
  the request fails with ENGINE_CRASHED and the engine restarts itself.

Protocol: one JSON object per line, prefixed with PROTO so that anything else a native
library writes to the pipe is logged and ignored. Worker -> sidecar: {"type": "hello"},
{"type": "ready", "info": {...}}, {"type": "fatal", "error": {...}}, or a response
{"id": n, "ok": true, "result": ...} / {"id": n, "ok": false, "error": {...}}.
Sidecar -> worker: {"id": n, "op": "<name>", "args": {...}}. One request at a time per engine.
While a request runs the worker may send {"id": n, "type": "progress", "fraction", "message"}
(T6: job progress for long operations such as a pipeline solve). interrupt() is the hard stop
behind a job's Cancel: the worker is killed and a fresh one started, without counting as a crash.
Standard library only.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

PROTO = "@@RS@@ "
CREATE_NO_WINDOW = 0x08000000
log = logging.getLogger("rocketstudio.api.engines")


def now_ms() -> float:
    return time.time() * 1000.0


class EngineError(Exception):
    """Error with the sidecar error shape (PLAN 9): code, message, why, fix, field."""

    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why,
                "fix": self.fix, "field": self.field}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "EngineError":
        return cls(str(d.get("code") or "ENGINE_ERROR"), str(d.get("message") or "engine error"),
                   str(d.get("why") or ""), str(d.get("fix") or ""), str(d.get("field") or ""))


def _exit_text(code: int | None) -> str:
    if code is None:
        return "still running"
    if code < 0:
        code &= 0xFFFFFFFF
    return f"{code} (0x{code:08X})" if code > 0xFFFF else str(code)


class EngineProcess:
    """One engine worker: start, warm up in the background, serve requests, restart on failure."""

    def __init__(self, name: str, argv: Sequence[str], env: Mapping[str, str] | None = None,
                 cwd: str | Path | None = None, log_path: str | Path | None = None,
                 ready_timeout: float = 120.0, default_timeout: float = 120.0,
                 max_restarts: int = 5):
        self.name = name
        self.argv = list(argv)
        self.env = dict(env) if env is not None else None
        self.cwd = str(cwd) if cwd else None
        self.log_path = Path(log_path) if log_path else None
        self.ready_timeout = ready_timeout
        self.default_timeout = default_timeout
        self.max_restarts = max_restarts
        self._req_lock = threading.Lock()
        self._cond = threading.Condition()
        self._proc: subprocess.Popen | None = None
        self._q: queue.Queue | None = None
        self._gen = 0
        self._seq = 0
        self.state = "stopped"
        self.spawned_ms: float | None = None
        self.ready_ms: float | None = None
        self.info: dict[str, Any] = {}
        self.error: dict[str, str] | None = None
        self.restarts = 0
        self.pid: int | None = None

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        with self._cond:
            self._spawn_locked()

    def _spawn_locked(self) -> None:
        self._gen += 1
        gen = self._gen
        self.state, self.ready_ms, self.info, self.error = "starting", None, {}, None
        self.spawned_ms = now_ms()
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            err = open(self.log_path, "ab")  # noqa: SIM115 - handed to the child process
        else:
            err = subprocess.DEVNULL
        flags = CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            proc = subprocess.Popen(self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=err, env=self.env, cwd=self.cwd, bufsize=0,
                                    creationflags=flags)
        except OSError as exc:
            self.state = "error"
            self.error = EngineError("SPAWN_FAILED", f"{self.name} engine could not start",
                                     why=str(exc), fix="reinstall the app").as_dict()
            self._cond.notify_all()
            return
        finally:
            if err is not subprocess.DEVNULL:
                err.close()
        self._proc, self.pid = proc, proc.pid
        q: queue.Queue = queue.Queue()
        self._q = q
        threading.Thread(target=self._reader, args=(proc, q), daemon=True,
                         name=f"{self.name}-reader").start()
        threading.Thread(target=self._await_ready, args=(gen, proc, q), daemon=True,
                         name=f"{self.name}-warmup").start()

    def _stray(self, text: str) -> None:
        if self.log_path:
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(f"[stdout, not protocol] {text}\n")
            except OSError:
                pass

    def _reader(self, proc: subprocess.Popen, q: queue.Queue) -> None:
        assert proc.stdout is not None
        for raw in iter(proc.stdout.readline, b""):
            text = raw.decode("utf-8", "replace").rstrip("\r\n")
            if text.startswith(PROTO):
                try:
                    q.put(json.loads(text[len(PROTO):]))
                except ValueError:
                    self._stray(text)
            elif text:
                self._stray(text)
        q.put({"type": "eof"})

    def _await_ready(self, gen: int, proc: subprocess.Popen, q: queue.Queue) -> None:
        deadline = time.monotonic() + self.ready_timeout
        while True:
            try:
                msg = q.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                msg = {"type": "timeout"}
            kind = msg.get("type")
            if kind == "hello":
                continue
            code = self._wait(proc, 5) if kind == "eof" else None
            with self._cond:
                if gen != self._gen:
                    return
                if kind == "ready":
                    self.state, self.ready_ms, self.info = "ready", now_ms(), msg.get("info") or {}
                    self._cond.notify_all()
                    log.info("%s ready in %.2f s", self.name, (self.ready_ms - self.spawned_ms) / 1000)
                    return
                if kind == "fatal":
                    self.error = msg.get("error") or {}
                elif kind == "eof":
                    self.error = self.error or EngineError(
                        "WARMUP_CRASHED", f"{self.name} engine stopped while starting",
                        why=f"exit code {_exit_text(code)}", fix="see the engine log").as_dict()
                elif kind == "timeout":
                    self.error = EngineError(
                        "WARMUP_TIMEOUT", f"{self.name} engine did not start in "
                        f"{self.ready_timeout:.0f} s", fix="see the engine log").as_dict()
                else:
                    continue
                self.state = "error"
                self._cond.notify_all()
            self._kill(proc)
            return

    @staticmethod
    def _wait(proc: subprocess.Popen, timeout: float) -> int | None:
        try:
            return proc.wait(timeout)
        except subprocess.TimeoutExpired:
            return None

    @staticmethod
    def _kill(proc: subprocess.Popen | None) -> None:
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            pass

    def _restart(self, proc: subprocess.Popen | None) -> None:
        self._kill(proc)
        with self._cond:
            if proc is not self._proc or self.state == "stopped":
                return
            self.restarts += 1
            if self.restarts > self.max_restarts:
                self.state = "error"
                self.error = EngineError("TOO_MANY_RESTARTS", f"{self.name} engine failed "
                                         f"{self.restarts} times", fix="restart the app").as_dict()
                self._cond.notify_all()
                return
            self._spawn_locked()

    def interrupt(self) -> None:
        """Cancel the running request (T6 job cancel): start a fresh worker, kill the old one.
        The request that was running ends with ENGINE_CRASHED; restarts are not counted."""
        with self._cond:
            old = self._proc
            if old is None or self.state == "stopped":
                return
            self._spawn_locked()
        log.info("%s engine interrupted (job cancelled)", self.name)
        self._kill(old)

    def wait_ready(self, timeout: float | None = None) -> bool:
        with self._cond:
            self._cond.wait_for(lambda: self.state in ("ready", "error", "stopped"),
                                timeout if timeout is not None else self.ready_timeout)
            return self.state == "ready"

    def stop(self) -> None:
        with self._cond:
            self._gen += 1
            self.state = "stopped"
            proc, self._proc = self._proc, None
            self._cond.notify_all()
        self._kill(proc)

    # ------------------------------------------------------------------ requests
    def request(self, op: str, args: Mapping[str, Any] | None = None,
                timeout: float | None = None,
                on_progress: Callable[[dict], None] | None = None) -> Any:
        timeout = self.default_timeout if timeout is None else timeout
        with self._req_lock:
            if not self.wait_ready(self.ready_timeout):
                err = self.error or {}
                raise EngineError("ENGINE_UNAVAILABLE", f"{self.name} engine is not available",
                                  why=str(err.get("message", self.state)),
                                  fix=str(err.get("fix") or "restart the app"))
            with self._cond:
                proc, q = self._proc, self._q
            if proc is None or q is None or proc.stdin is None:             # T25: stopped a moment ago, by a cancelled flight with plugins
                raise EngineError("ENGINE_UNAVAILABLE", f"{self.name} engine is not available", why=self.state, fix="restart the app")
            self._seq += 1
            rid = self._seq
            line = PROTO + json.dumps({"id": rid, "op": op, "args": dict(args or {})}) + "\n"
            try:
                proc.stdin.write(line.encode("utf-8"))
                proc.stdin.flush()
            except (OSError, ValueError):                       # ValueError: a cancel closed the pipe between taking the worker and writing to it
                code = self._wait(proc, 2)
                self._restart(proc)
                raise EngineError("ENGINE_CRASHED", f"{self.name} engine stopped unexpectedly",
                                  why=f"exit code {_exit_text(code)}",
                                  fix="check the inputs; the engine was restarted") from None
            deadline = time.monotonic() + timeout
            while True:
                try:
                    msg = q.get(timeout=max(0.0, deadline - time.monotonic()))
                except queue.Empty:
                    self._restart(proc)
                    raise EngineError("ENGINE_TIMEOUT", f"{self.name} engine did not answer in "
                                      f"{timeout:.0f} s", why=f"operation {op}",
                                      fix="the engine was restarted; try a smaller problem") from None
                if msg.get("type") == "eof":
                    code = self._wait(proc, 5)
                    self._restart(proc)
                    raise EngineError("ENGINE_CRASHED", f"{self.name} engine stopped unexpectedly",
                                      why=f"exit code {_exit_text(code)} during {op}",
                                      fix="check the inputs; the engine was restarted")
                if msg.get("id") != rid:
                    continue
                if msg.get("type") == "progress":
                    if on_progress is not None:
                        try:
                            on_progress(msg)
                        except Exception:  # noqa: BLE001 - a progress callback never breaks a request
                            log.exception("progress callback failed")
                    continue
                if msg.get("ok"):
                    return msg.get("result")
                raise EngineError.from_dict(msg.get("error") or {})

    def status(self) -> dict[str, Any]:
        with self._cond:
            s = {"state": self.state, "spawned_ms": self.spawned_ms, "ready_ms": self.ready_ms,
                 "info": dict(self.info), "error": self.error, "pid": self.pid,
                 "restarts": self.restarts}
        if s["ready_ms"] and s["spawned_ms"]:
            s["ready_after_spawn_s"] = (s["ready_ms"] - s["spawned_ms"]) / 1000.0
        return s


class EngineManager:
    """The sidecar's engines by label ("thermo", "flight")."""

    def __init__(self, engines: Mapping[str, EngineProcess]):
        self.engines = dict(engines)

    def start_all(self) -> None:
        for e in self.engines.values():
            e.start()

    def wait_all_ready(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        return all(e.wait_ready(max(0.0, deadline - time.monotonic())) for e in self.engines.values())

    def status(self) -> dict[str, dict[str, Any]]:
        return {k: e.status() for k, e in self.engines.items()}

    def request(self, name: str, op: str, args: Mapping[str, Any] | None = None,
                timeout: float | None = None, on_progress: Callable[[dict], None] | None = None) -> Any:
        e = self.engines.get(name)
        if e is None:
            raise EngineError("UNKNOWN_ENGINE", f"no engine named {name!r}", field="engine")
        return e.request(op, args, timeout, on_progress)

    def interrupt(self, name: str) -> None:
        e = self.engines.get(name)
        if e is not None:
            e.interrupt()

    def stop_all(self) -> None:
        for e in self.engines.values():
            e.stop()
