"""Job system for long solves in the sidecar (PLAN 9 Sidecar API).

A job runs a function `fn(ctx, **params)` on a worker thread. The JobContext gives it
`progress(fraction, message)`, `check_cancelled()` (raises JobCancelled once cancel was asked)
and `on_cancel(callback)` (e.g. kill an engine worker process for a hard stop). A job that stores
something calls `seal()` once it is stored: from then on a cancel is refused, as for a finished job,
so a job never says "cancelled" about a change that stays. Every state change and progress report is
an event with a per-manager increasing sequence number:

    queued -> started -> progress* -> done | failed | cancelled

`events(job_id, since=seq)` returns what a client has not seen yet (polling); listeners receive
events as they happen (the WebSocket route of PLAN 9 forwards them; the HTTP and WebSocket
routes are wired into the sidecar in T6, because rocketstudio/api is covered by verify_T2's
results hash and a change there needs the T2 packaging measurements re-run).
Errors use the sidecar's shape {code, message, why, fix, field}.
"""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

MAX_EVENTS_PER_JOB = 2000          # progress events beyond this are dropped (state events never)
TERMINAL = ("done", "failed", "cancelled")


class JobCancelled(Exception):
    """Raised inside a job by ctx.check_cancelled() after cancel was requested."""


class JobError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": "", "fix": "", "field": ""}


@dataclass
class Job:
    id: str
    kind: str
    state: str = "queued"
    progress: float = 0.0
    message: str = ""
    result: Any = None
    error: dict[str, str] | None = None
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    events: list[dict] = field(default_factory=list)
    cancel_requested: bool = False
    sealed: bool = False
    cancel_hooks: list[Callable[[], None]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "state": self.state, "progress": self.progress,
                "message": self.message, "result": self.result, "error": self.error,
                "created": self.created, "started": self.started, "finished": self.finished}


class JobContext:
    def __init__(self, manager: "JobManager", job: Job):
        self._m, self._job = manager, job

    @property
    def job_id(self) -> str:
        return self._job.id

    @property
    def cancelled(self) -> bool:
        return self._job.cancel_requested

    def check_cancelled(self) -> None:
        if self._job.cancel_requested:
            raise JobCancelled(self._job.id)

    def seal(self) -> None:
        """What the job stored now stays: a cancel that comes later is refused. One that came first raises JobCancelled here, and its
        hooks have run or are running, so the change can still be taken back (motors.library.commit)."""
        with self._m._lock:
            if self._job.cancel_requested:
                raise JobCancelled(self._job.id)
            self._job.sealed = True

    def progress(self, fraction: float, message: str = "") -> None:
        f = min(1.0, max(0.0, float(fraction)))
        self._m._progress(self._job, f, message)

    def on_cancel(self, callback: Callable[[], None]) -> None:
        with self._m._lock:
            self._job.cancel_hooks.append(callback)
            run_now = self._job.cancel_requested
        if run_now:
            callback()


def _error_dict(exc: BaseException) -> dict[str, str]:
    if hasattr(exc, "as_dict"):
        try:
            d = exc.as_dict()
            return {k: str(d.get(k) or "") for k in ("code", "message", "why", "fix", "field")}
        except Exception:  # noqa: BLE001
            pass
    last = traceback.format_exception_only(type(exc), exc)[-1].strip()
    return {"code": "JOB_EXCEPTION", "message": str(exc) or type(exc).__name__, "why": last,
            "fix": "", "field": ""}


class JobManager:
    def __init__(self, max_workers: int = 2):
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="job")
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._seq = 0
        self._listeners: list[Callable[[str, dict], None]] = []

    # ------------------------------------------------------------------ events
    def add_listener(self, fn: Callable[[str, dict], None]) -> None:
        with self._lock:
            self._listeners.append(fn)

    def _emit_locked(self, job: Job, etype: str, data: dict | None = None) -> dict:
        self._seq += 1
        ev = {"seq": self._seq, "job_id": job.id, "type": etype, "time": time.time(), "data": data or {}}
        if etype != "progress" or len(job.events) < MAX_EVENTS_PER_JOB:
            job.events.append(ev)
        self._cond.notify_all()
        return ev

    def _notify(self, job_id: str, ev: dict) -> None:
        for fn in list(self._listeners):
            try:
                fn(job_id, ev)
            except Exception:  # noqa: BLE001 - a broken listener must not break the job
                pass

    def _progress(self, job: Job, fraction: float, message: str) -> None:
        with self._lock:
            job.progress, job.message = fraction, message
            ev = self._emit_locked(job, "progress", {"fraction": fraction, "message": message})
        self._notify(job.id, ev)

    # ------------------------------------------------------------------ API
    def submit(self, kind: str, fn: Callable[..., Any], **params: Any) -> str:
        job = Job(id=uuid.uuid4().hex, kind=kind)
        with self._lock:
            self._jobs[job.id] = job
            ev = self._emit_locked(job, "queued", {"kind": kind})
        self._notify(job.id, ev)
        self._pool.submit(self._run, job, fn, params)
        return job.id

    def _run(self, job: Job, fn: Callable[..., Any], params: dict) -> None:
        with self._lock:
            if job.cancel_requested:
                return                                   # cancelled while queued (event already sent)
            job.state, job.started = "running", time.time()
            ev = self._emit_locked(job, "started")
        self._notify(job.id, ev)
        ctx = JobContext(self, job)
        result, err, state = None, None, "done"
        try:
            result = fn(ctx, **params)
        except JobCancelled:
            state = "cancelled"
        except BaseException as exc:  # noqa: BLE001 - every failure becomes a job error
            state, err = "failed", _error_dict(exc)
        with self._lock:                                 # the state, the end time and the event in one step: nobody sees one without the others
            if state == "done" and job.cancel_requested:
                state = "cancelled"
            if state == "done":
                job.result, job.progress = result, 1.0
            job.state, job.error, job.finished = state, err, time.time()
            ev = self._emit_locked(job, state, {"error": err} if err else {})
        self._notify(job.id, ev)

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise JobError("NO_SUCH_JOB", f"no job {job_id}")
        return job

    def cancel(self, job_id: str) -> bool:
        """Request cancel. True if the job was queued or running; False if it has finished or stored its change (seal)."""
        job = self.get(job_id)
        with self._lock:
            if job.state in TERMINAL or job.cancel_requested or job.sealed:
                return False
            job.cancel_requested = True
            hooks = list(job.cancel_hooks)
            queued = job.state == "queued"
            ev = None
            if queued:
                job.state, job.finished = "cancelled", time.time()
                ev = self._emit_locked(job, "cancelled", {"while": "queued"})
        if ev is not None:
            self._notify(job.id, ev)
        for h in hooks:
            try:
                h()
            except Exception:  # noqa: BLE001
                pass
        return True

    def events(self, job_id: str, since: int = 0) -> list[dict]:
        job = self.get(job_id)
        with self._lock:
            return [e for e in job.events if e["seq"] > since]

    def wait(self, job_id: str, timeout: float | None = None) -> Job:
        job = self.get(job_id)
        end = None if timeout is None else time.monotonic() + timeout
        with self._cond:
            while job.state not in TERMINAL:
                left = None if end is None else end - time.monotonic()
                if left is not None and left <= 0:
                    break
                self._cond.wait(left)
        return job

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [j.as_dict() for j in self._jobs.values()]

    def shutdown(self, wait: bool = True) -> None:
        with self._lock:
            ids = [j.id for j in self._jobs.values() if j.state not in TERMINAL]
        for jid in ids:
            self.cancel(jid)
        self._pool.shutdown(wait=wait)
