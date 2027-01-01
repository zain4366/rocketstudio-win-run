"""SH-08 (T25, ADR-025 decision 9): a copy of the open project in the app's own folder while it has unsaved changes, and the offer of a copy
that an earlier run left behind.

The copy never touches the user's file. It is written QUIET_S after the last change, and MAX_WAIT_S after the first unsaved one at the latest,
so nothing older than 60 s is lost however the app ends. A save, a new project, an opened one and a clean exit remove it. Each run of the app
holds an operating-system lock on its own `.lock` file, which the system lets go of when the process ends in any way: a copy whose lock is held
belongs to a window that still runs and is not offered.

One copy is one file: a line of JSON (name, path, times, the SHA-256 of the rest), then the project document as it would be saved.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from .appinfo import utc_now

log = logging.getLogger("rocketstudio.core.autosave")

INTERVAL_S = 60.0                 # what the app promises (PLAN 8.12)
MAX_WAIT_S = 50.0                 # the first unsaved change is written after this long; the rest is room for a slow write
QUIET_S = 8.0
TICK_S = 1.0
FOLDER = "autosave"
EXT = ".copy"
KEEP_DAYS = 60
OFFERS_MAX = 10


def _lock(f: Any) -> bool:
    """Take the lock of an open file without waiting; False when another process holds it."""
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def pack(meta: dict, text: str) -> bytes:
    body = text.encode("utf-8")
    return json.dumps({**meta, "sha256": hashlib.sha256(body).hexdigest()}, ensure_ascii=False).encode("utf-8") + b"\n" + body


def unpack(data: bytes) -> tuple[dict, str]:
    """(meta, document); ValueError when the copy is not whole."""
    head, sep, body = data.partition(b"\n")
    meta = json.loads(head.decode("utf-8"))
    if not sep or not isinstance(meta, dict) or meta.get("sha256") != hashlib.sha256(body).hexdigest():
        raise ValueError("the copy is damaged")
    return meta, body.decode("utf-8")


class Autosave:
    def __init__(self, session: Any, user_dir: str | Path | None):
        self.session = session
        self.folder = Path(user_dir) / FOLDER if user_dir else None
        self.id = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(4)}"
        self.last_utc: str | None = None
        self.error: str | None = None
        self._lockfile: Any = None
        self._seen = self._saved = None                      # the revision last looked at, and the one in the copy
        self._first = self._last = 0.0
        self._mutex = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ this run's copy
    @property
    def path(self) -> Path | None:
        return self.folder / (self.id + EXT) if self.folder else None

    def start(self) -> None:
        if self.folder is None or self._thread is not None:
            return
        self.tidy()
        self._thread = threading.Thread(target=self._run, daemon=True, name="autosave")
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(TICK_S):
            try:
                self.tick(time.monotonic())
            except Exception as exc:  # noqa: BLE001 - the copy is a safety net; it must never take the app down
                if self.error != str(exc):
                    log.exception("autosave failed")
                self.error = str(exc)

    def tick(self, now: float) -> bool:
        """One look at the project; True when a copy was written."""
        if self.session.project is None or self.folder is None:
            return False
        rev, dirty = self.session.revision, self.session.dirty
        if not dirty:
            if self._saved is not None:
                self.clear()
            self._seen, self._first = rev, 0.0
            return False
        if rev == self._saved:
            return False
        if rev != self._seen:
            self._seen, self._last = rev, now
        if not self._first:
            self._first = now
        if now - self._first < MAX_WAIT_S and now - self._last < QUIET_S:
            return False
        return self.write()

    def write(self) -> bool:
        """Write the copy now (also asked for by the page when the window closes)."""
        if self.folder is None:
            return False
        with self._mutex:
            with self.session._lock:                         # one state: the text, its revision and its path belong together
                if self.session.project is None or not self.session.dirty:
                    return False
                rev, text, path, name = self.session.revision, self.session.document(), self.session.path, self.session.project.project.name
            self.folder.mkdir(parents=True, exist_ok=True)
            if self._lockfile is None:
                self._lockfile = open(self.folder / (self.id + ".lock"), "a+b")  # noqa: SIM115 - held until the process ends
                _lock(self._lockfile)
            now = utc_now()
            tmp = self.path.with_suffix(".tmp")
            with open(tmp, "wb") as f:
                f.write(pack({"name": name, "path": path, "saved_utc": now}, text))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            self._saved, self._first, self.last_utc, self.error = rev, 0.0, now, None
        return True

    def clear(self) -> None:
        with self._mutex:
            self._saved, self.last_utc = None, None
            if self.path is not None:
                with contextlib.suppress(OSError):
                    self.path.unlink()

    def close(self) -> None:
        """A clean exit: nothing is left behind."""
        self._stop.set()
        self.clear()
        with self._mutex:
            if self._lockfile is not None:
                self._lockfile.close()
                self._lockfile = None
                with contextlib.suppress(OSError):
                    (self.folder / (self.id + ".lock")).unlink()

    # ------------------------------------------------------------------ copies of earlier runs
    def _running(self, cid: str) -> bool:
        p = self.folder / (cid + ".lock")
        if not p.is_file():
            return False
        try:
            with open(p, "a+b") as f:
                return not _lock(f)                          # closing the file lets go of it again
        except OSError:
            return True

    def _read(self, cid: str) -> tuple[dict, str]:
        return unpack((self.folder / (cid + EXT)).read_bytes())

    def offers(self) -> list[dict]:
        """The copies that earlier runs left behind, newest first. A damaged one is not offered."""
        if self.folder is None or not self.folder.is_dir():
            return []
        out = []
        for p in sorted(self.folder.glob("*" + EXT), key=lambda q: q.name, reverse=True):
            cid = p.name[:-len(EXT)]
            if cid == self.id or self._running(cid):
                continue
            try:
                if time.time() - p.stat().st_mtime > KEEP_DAYS * 86400:
                    self._remove(cid)
                    continue
                meta, _ = self._read(cid)
            except (OSError, ValueError):
                continue
            path = meta.get("path")
            out.append({"id": cid, "name": str(meta.get("name") or ""), "path": path, "saved_utc": meta.get("saved_utc"),
                        "file_newer": self._newer(path, p)})
        return out[:OFFERS_MAX]

    @staticmethod
    def _newer(path: Any, copy: Path) -> bool:
        """The user's own file was written after the copy."""
        try:
            return bool(path) and Path(path).stat().st_mtime > copy.stat().st_mtime
        except OSError:
            return False

    def _remove(self, cid: str) -> None:
        for ext in (EXT, ".lock", ".tmp"):
            with contextlib.suppress(OSError):
                (self.folder / (cid + ext)).unlink()

    def tidy(self) -> None:
        """Lock files of earlier runs that left no copy (T32): Windows ends the engine together with the window, so a run cannot always take its own away."""
        for p in self.folder.glob("*.lock"):
            cid = p.name[:-len(".lock")]
            if cid != self.id and not (self.folder / (cid + EXT)).exists() and not self._running(cid):
                self._remove(cid)

    def _known(self, cid: str) -> None:
        if cid not in {o["id"] for o in self.offers()}:
            from ..api.session import SessionError
            raise SessionError("NO_COPY", "that copy is not there any more", field="id", status=404)

    def open(self, cid: str) -> dict:
        """Open the copy as the project it was: unsaved, with the file it belongs to. The old copy goes once this run has its own."""
        self._known(cid)
        meta, text = self._read(cid)
        s = self.session
        with s._lock:
            s.open_text(text)
            s.path = str(meta["path"]) if meta.get("path") else None
            s.dirty = True
            s.revision += 1
        if self.write():
            self._remove(cid)
        return s.status()

    def discard(self, cid: str) -> None:
        self._known(cid)
        self._remove(cid)

    def status(self) -> dict:
        return {"on": self.folder is not None, "interval_s": INTERVAL_S, "last_utc": self.last_utc, "error": self.error}
