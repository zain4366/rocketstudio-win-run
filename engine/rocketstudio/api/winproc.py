"""How the sidecar ends with the app (ADR-007; macOS: ADR-037). Standard library only.

The shell (Rust) puts the sidecar into a Job Object with KILL_ON_JOB_CLOSE, so Windows kills the
sidecar and its engine workers when the shell exits for any reason. These helpers let the
sidecar (1) wait until it is inside a job before it starts workers, so no worker can escape the
job, and (2) exit if the shell vanished but the job somehow did not kill it. The fallback waits
PARENT_GRACE_S first so that verify_T2 K7 (no process left 3 s after the shell is killed)
measures the Job Object, not this fallback.

macOS (and Linux) have no Job Object. The shell starts the sidecar as the leader of a process group of its own, the engine workers
belong to that group, and the sidecar looks four times a second whether the shell still lives. When it is gone, however it ended,
the whole group is killed, as Windows does it.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time

log = logging.getLogger("rocketstudio.api.winproc")
PARENT_GRACE_S = 10.0
PARENT_POLL_S = 0.25
SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF


def _k32():
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    k32.IsProcessInJob.restype = wintypes.BOOL
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    return k32, ctypes, wintypes


def in_job() -> bool | None:
    """True if this process is in any Job Object; None where that cannot be asked."""
    if os.name != "nt":
        return None
    try:
        k32, ctypes, wintypes = _k32()
        res = wintypes.BOOL()
        if not k32.IsProcessInJob(k32.GetCurrentProcess(), None, ctypes.byref(res)):
            return None
        return bool(res.value)
    except Exception:  # noqa: BLE001
        return None


def wait_in_job(timeout: float = 3.0) -> bool | None:
    """Poll until the shell has assigned us to its job (it does so right after spawning us)."""
    deadline = time.monotonic() + timeout
    state = in_job()
    while state is False and time.monotonic() < deadline:
        time.sleep(0.02)
        state = in_job()
    return state


def _gone(pid: int, ours: bool) -> bool:
    """A parent that ended hands its children on, so getppid names another process at once; a process that never was our parent is asked for."""
    if ours:
        return os.getppid() != pid
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        pass
    return False


def _watch_posix(pid: int, ours: bool) -> None:
    while not _gone(pid, ours):
        time.sleep(PARENT_POLL_S)
    log.warning("shell process %d ended; sidecar and workers end", pid)
    if os.getpgrp() == os.getpid():                          # never the group of whoever started us by hand
        os.killpg(os.getpgrp(), signal.SIGKILL)
    os._exit(0)


def watch_parent(pid: int) -> bool:
    """End this process when process `pid` ends: on Windows after PARENT_GRACE_S (fallback only; the Job Object comes first), elsewhere at once and with every worker."""
    if pid <= 0:
        return False
    if os.name != "nt":
        threading.Thread(target=_watch_posix, args=(pid, os.getppid() == pid), daemon=True, name="parent-watch").start()
        return True
    try:
        k32, _, _ = _k32()
        h = k32.OpenProcess(SYNCHRONIZE, False, pid)
    except Exception:  # noqa: BLE001
        return False
    if not h:
        return False

    def run():
        k32.WaitForSingleObject(h, INFINITE)
        log.warning("shell process %d ended; sidecar exits in %.0f s unless the job killed it", pid,
                    PARENT_GRACE_S)
        time.sleep(PARENT_GRACE_S)
        os._exit(0)

    threading.Thread(target=run, daemon=True, name="parent-watch").start()
    return True
