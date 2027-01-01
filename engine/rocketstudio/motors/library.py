"""MOT-01, MOT-02, MOT-04: the local motor database.

Where the motors come from (origin)
  project      the open project's own engines (T32a: solid, hybrid, liquid), read from their results through
               rocketstudio.solid.export (eng_motor) and the result values; never recomputed; shown
               Solved or Stale as the project says (MOT-04)
  generic      three generic motors solved by our solid engine from inputs kept in the repository
               (data/motors/generic; "generic - not a real product"; rocketstudio.motors.generic)
  user         .eng / .rse files the user imported (copied into <data folder>/motors/user)
  thrustcurve  files downloaded by the Download button (<data folder>/cache/thrustcurve, ADR-010)
  thrustcurve_bundled  the ThrustCurve.org snapshot shipped in the installer (data/motors/thrustcurve,
               read-only) with ThrustCurve.org's written permission (owner's decision 2026-11-28,
               ADR-010 amendment 2, ADR-018 decision 21). Same keys as a download (tc:<simfile id>), each
               file's licence class kept; hidden as soon as the user has downloaded the database (fresher)

Files on disk (<data folder> = the user's data folder, core.appinfo.user_data_dir)
  motors/index.json         records of the user and ThrustCurve files (rebuilt by "re-index")
  motors/favourites.json    starred keys
  motors/user/<batch>/<sha16>.<ext>   imported files, unchanged (one folder per import job; files
                            imported before the batch folders, motors/user/<sha16>.<ext>, still read)
  cache/thrustcurve/...     see thrustcurve.py
  .trash/                   staging folders and replaced files waiting for the background delete
Writes go through `commit`: everything is prepared in a staging folder (the new index written there
too), then applied by renames only (`Swap`) under a lock, and a cancel that arrives during the apply
rolls it back by renames, so a cancelled job stores nothing and its "cancelled" never waits for disk
work (T10 carry-over; verify_T10 J1, P2). Once the change is in, a cancel is refused and the job ends
"done" (JobContext.seal): the staging folder with the backups is about to go, so nothing could be
taken back any more. Staging folders are moved to .trash at once and deleted
in the background (`discard`); T10 laptop round 1 measured a UI cancel of 432 ms while a 5,000-file
import's staging folder was deleted before the job could end.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable

from ..core.jobs import JobCancelled
from ..io import eng, rse
from ..io.errors import MotorFileError
from . import curve

INDEX_SCHEMA = "rocketstudio.motor_index/1"
MAX_IMPORT_FILES = 5000
MAX_FILE_BYTES = 1_000_000
COMPARE_MAX = 6                                         # MOT-03
LICENCES = {
    "PD": ("Public Domain", "anyone may do anything with the file", True),
    "free": ("Free Usage (GPL, Creative Commons, Apache or similar)", "may be shared under its licence", True),
    "other": ("Other (restricted, e.g. an explicit copyright)", "for your own use; do not redistribute", False),
    "unknown": ("Unknown (the contributor did not know the licence)", "for your own use; do not redistribute", False),
    "own": ("Your own file", "the licence is whatever you know of the file's source", False),
    "app": ("Made by this app (MIT, with the app)", "may be shared", True),
}
ORIGIN_LABEL = {"project": "This project's motor", "generic": "Generic motor (this app)", "user": "Imported file",
                "thrustcurve": "ThrustCurve.org download", "thrustcurve_bundled": "ThrustCurve.org (in the app)"}
BUNDLE_SCHEMA = "rocketstudio.thrustcurve_bundle/1"
BUNDLED = "thrustcurve_bundled"


class LibraryError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def licence_info(cls: str) -> dict[str, Any]:
    c = cls if cls in LICENCES else "unknown"
    name, use, share = LICENCES[c]
    return {"class": c, "name": name, "use": use, "may_share": share}


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def detect_format(name: str, data: bytes) -> str:
    n = name.lower()
    if n.endswith(".rse"):
        return "RockSim"
    if n.endswith(".eng"):
        return "RASP"
    return "RockSim" if data.lstrip()[:1] == b"<" else "RASP"


def parse_file(data: bytes, fmt: str) -> list[dict[str, Any]]:
    """Motors of a file, lenient (MOT-02); MotorFileError on anything malformed (QA-02)."""
    if not isinstance(data, (bytes, bytearray)):
        raise MotorFileError("BAD_FILE", "a motor file must be bytes")
    if len(data) > MAX_FILE_BYTES:
        raise MotorFileError("FILE_TOO_LARGE", f"the motor file is larger than {MAX_FILE_BYTES // 1000} kB")
    return rse.read(bytes(data)) if fmt == "RockSim" else eng.read(bytes(data), strict=False)


def make_record(m: dict[str, Any], *, key: str, origin: str, file: dict[str, Any] | None, licence: str,
                source: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """One library record from a parsed motor (SI). The numbers are the curve's (curve.stats)."""
    st = curve.stats(m["points"])
    rec = {"key": key, "origin": origin, "designation": str(m.get("designation") or "Motor")[:64],
           "manufacturer": str(m.get("manufacturer") or "")[:64], "diameter_m": m.get("diameter_m"), "length_m": m.get("length_m"),
           "total_mass_kg": m.get("total_mass_kg"), "propellant_mass_kg": m.get("propellant_mass_kg"),
           "delays": str(m.get("delays") or "")[:64], "delay_info": curve.parse_delays(m.get("delays") or ""),
           "type": str(m.get("type") or "")[:32], "propellant": str(m.get("propellant") or "")[:64],
           "stats": st, "points": [[float(t), float(f)] for t, f in m["points"]], "mini": curve.mini(m["points"]),
           "file": file, "licence": licence_info(licence), "source": source, "stated": m.get("stated") or {},
           "repairs": list(m.get("repairs") or []), "comments": list(m.get("comments") or [])[:20],
           "badge": None, "labels": [], "state": None}
    if extra:
        rec.update(extra)
    return rec


def summary(rec: dict[str, Any], favourites: set[str]) -> dict[str, Any]:
    st = rec["stats"]
    return {"key": rec["key"], "origin": rec["origin"], "origin_label": ORIGIN_LABEL.get(rec["origin"], rec["origin"]),
            "designation": rec["designation"], "manufacturer": rec["manufacturer"], "class": st.get("class"),
            "class_designation": st.get("designation"), "diameter_m": rec["diameter_m"], "length_m": rec["length_m"],
            "total_impulse_Ns": st["total_impulse_Ns"], "average_thrust_N": st["average_thrust_N"], "burn_time_s": st["burn_time_s"],
            "peak_thrust_N": st["peak_thrust_N"], "propellant": rec.get("propellant", ""), "type": rec.get("type", ""),
            "mini": rec["mini"], "favourite": rec["key"] in favourites, "licence": rec["licence"]["class"],
            "badge": rec.get("badge"), "labels": rec.get("labels") or [], "state": rec.get("state")}


# ------------------------------------------------------------------------------ commit protocol

def commit(ctx: Any, apply: Callable[[], Any], rollback: Callable[[], None]) -> Any:
    """Apply a prepared change unless the job was cancelled. A cancel that arrives during the apply rolls it back: the function
    waits for the rollback and the job ends "cancelled" with nothing stored. A cancel that arrives later is refused (ctx.seal) and the
    job ends "done" with the change in. A rollback that fails is an error of its own, never a "cancelled"."""
    lock = threading.Lock()
    st: dict[str, Any] = {"cancel": False, "committed": False, "error": None}
    rolled = threading.Event()

    def hook() -> None:
        try:
            with lock:
                st["cancel"] = True
                if st["committed"]:
                    rollback()
                    st["committed"] = False
        except Exception as exc:  # noqa: BLE001 - told by the job itself, below
            st["error"] = exc
        finally:
            rolled.set()

    if ctx is not None:
        ctx.on_cancel(hook)
    with lock:
        if st["cancel"] or (ctx is not None and ctx.cancelled):
            raise JobCancelled(getattr(ctx, "job_id", ""))
        out = apply()
        st["committed"] = True
    if ctx is not None:
        try:
            ctx.seal()
        except JobCancelled:
            if not rolled.wait(60) or st["error"] is not None:
                raise LibraryError("ROLLBACK_FAILED", "the job was cancelled while it stored its motors, and they could not be taken out again",
                                   why=str(st["error"] or "the rollback did not end within 60 s")[:200],
                                   fix="look at the imported motors and remove those you do not want, or re-index the library", status=500) from None
            raise
    return out


def write_atomic(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


def retry_replace(src: Path, dst: Path, attempts: int = 40, wait_s: float = 0.025) -> None:
    """os.replace, retried for about a second on PermissionError: on Windows a rename fails while
    another program (an antivirus scan, the search indexer) has a file open for a moment."""
    for k in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if k == attempts - 1:
                raise
            time.sleep(wait_s)


def write_index_file(path: Path, recs: list[dict], ctx: Any = None) -> Path:
    """The index text of `recs` (byte-identical to Library.index_text), written record by record
    so a cancel is seen within a few hundred records."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write('{"records":[')
        for k, r in enumerate(recs):
            if k:
                fh.write(",")
            fh.write(json.dumps(r, separators=(",", ":"), sort_keys=True))
            if ctx is not None and k % 200 == 199:
                ctx.check_cancelled()
        fh.write('],"schema":' + json.dumps(INDEX_SCHEMA) + "}")
    return path


class Swap:
    """Files and folders of the library replaced by renames only. Everything new is prepared in the
    job's staging folder first; `apply` and `rollback` then take a few renames whatever the number of
    files, so the commit and a cancel that undoes it are quick (UX-ML1, verify_T10 J1 and P2)."""

    def __init__(self, lib: "Library", stage: Path):
        self.lib, self.stage, self.bk = lib, stage, stage / ".backup"
        self.items: list[tuple[Path, Path, Path | None, str]] = []
        self.done: list[int] = []

    def file(self, target: Path, new: Path) -> None:
        """Replace one file. The old one is kept as a hard link (else a copy) for the rollback."""
        self.bk.mkdir(parents=True, exist_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        bk = None
        if target.is_file():
            bk = self.bk / f"{len(self.items)}-{target.name}"
            try:
                os.link(target, bk)
            except OSError:
                shutil.copy2(target, bk)
        self.items.append((target, new, bk, "file"))

    def folder(self, target: Path, new: Path) -> None:
        """Put the folder `new` in place of `target` (the old folder, if any, goes to the backup)."""
        self.bk.mkdir(parents=True, exist_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        new.mkdir(parents=True, exist_ok=True)
        bk = self.bk / f"{len(self.items)}-{target.name}" if target.exists() else None
        self.items.append((target, new, bk, "dir"))

    def apply(self) -> None:
        for i, (target, new, bk, kind) in enumerate(self.items):
            moved_old = False
            try:
                if kind == "dir" and bk is not None:
                    retry_replace(target, bk)
                    moved_old = True
                retry_replace(new, target)
            except OSError as exc:
                if moved_old and not target.exists():
                    retry_replace(bk, target)
                self.rollback()
                raise LibraryError("STORE_FAILED", "the library could not store the change; nothing was changed",
                                   why=str(exc)[:200], fix="close programs that hold files of the app's data folder open and try again",
                                   status=500) from None
            self.done.append(i)
        self.lib._cache = None

    def rollback(self) -> None:
        for i in reversed(self.done):
            target, new, bk, kind = self.items[i]
            if kind == "dir":
                retry_replace(target, new)
                if bk is not None:
                    retry_replace(bk, target)
            elif bk is not None:
                retry_replace(bk, target)
            else:
                target.unlink(missing_ok=True)
        self.done.clear()
        self.lib._cache = None


class Progress:
    """Job progress at most every `gap_s` (always the first and anything at or past 0.9): a 5,000-file
    import used to send 500 progress events, and every one is drawn by the UI (T10 round 3: page switches
    during the import 131-184 ms on the UHD 620, UX-PF1 asks < 150 ms). Cancel checks are not throttled."""

    def __init__(self, ctx: Any, gap_s: float = 0.1):
        self.ctx, self.gap_s, self.last = ctx, gap_s, -1.0

    def __call__(self, fraction: float, message: str) -> None:
        if self.ctx is None:
            return
        now = time.monotonic()
        if self.last < 0 or fraction >= 0.9 or now - self.last >= self.gap_s:
            self.last = now
            self.ctx.progress(fraction, message)


class _Reaper:
    """One background thread that deletes discarded folders (Library.discard)."""

    def __init__(self) -> None:
        self.cv = threading.Condition()
        self.queue: list[Path] = []
        self.busy = False
        self.thread: threading.Thread | None = None

    def put(self, p: Path) -> None:
        with self.cv:
            self.queue.append(p)
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._run, daemon=True, name="motor-library-reaper")
                self.thread.start()
            self.cv.notify_all()

    def _run(self) -> None:
        while True:
            with self.cv:
                if not self.queue:
                    self.busy = False
                    self.cv.notify_all()
                    if not self.cv.wait(30.0) and not self.queue:
                        self.thread = None
                        return
                    continue
                p = self.queue.pop(0)
                self.busy = True
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass

    def wait(self, timeout: float = 30.0) -> bool:
        end = time.monotonic() + timeout
        with self.cv:
            while self.queue or self.busy:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.cv.wait(left)
        return True


REAPER = _Reaper()


class Library:
    """The local motor database of one user data folder (None: in memory, nothing stored)."""

    def __init__(self, user_dir: str | Path | None, bundle_dir: str | Path | None = None):
        from ..core.appinfo import data_dir
        self.root = Path(user_dir) if user_dir else None
        self.bundle = Path(bundle_dir) if bundle_dir else data_dir() / "motors"      # bundled (sidecar spec: data/motors)
        self.write_lock = threading.RLock()
        self._cache: tuple[float, list[dict]] | None = None
        self._generic: list[dict] | None = None
        self._bundled: list[dict] | None = None
        self._mem_index: list[dict] = []
        self._mem_fav: set[str] = set()
        if self.trash_dir is not None and self.trash_dir.is_dir():           # left by an earlier run
            for p in self.trash_dir.iterdir():
                REAPER.put(p)

    # -------------------------------------------------------------- paths
    @property
    def motors_dir(self) -> Path | None:
        return self.root / "motors" if self.root else None

    @property
    def index_path(self) -> Path | None:
        return self.motors_dir / "index.json" if self.root else None

    @property
    def tc_dir(self) -> Path | None:
        return self.root / "cache" / "thrustcurve" if self.root else None

    @property
    def bundled_tc_dir(self) -> Path:
        """The ThrustCurve.org snapshot shipped with the app (read-only; may be absent)."""
        return self.bundle / "thrustcurve"

    @property
    def trash_dir(self) -> Path | None:
        return self.root / ".trash" if self.root else None

    def discard(self, p: Path | None) -> None:
        """Take a staging folder (or replaced files) out of the library at once (one rename into
        .trash) and delete it in the background, so the end of a job never waits for the delete."""
        if p is None or not p.exists():
            return
        dest = p
        if self.trash_dir is not None:
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            cand = self.trash_dir / f"{p.name}-{uuid.uuid4().hex[:8]}"
            try:
                retry_replace(p, cand, attempts=8)
                dest = cand
            except OSError:
                dest = p
        REAPER.put(dest)

    def staging(self, tag: str) -> Path:
        base = (self.motors_dir if self.root else Path(os.environ.get("TEMP", "/tmp")) / "rs_motors")
        p = base / f".staging-{tag}-{uuid.uuid4().hex[:8]}"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def staging_left(self) -> int:
        n = 0
        for d in (self.motors_dir, self.tc_dir):
            if d and d.is_dir():
                n += sum(1 for p in d.iterdir() if p.name.startswith(".staging-"))
        return n

    # -------------------------------------------------------------- index
    def stored(self) -> list[dict]:
        """Records of user and ThrustCurve files (the index)."""
        p = self.index_path
        if p is None:
            return list(self._mem_index)
        try:
            mt = p.stat().st_mtime_ns
        except OSError:
            return []
        if self._cache and self._cache[0] == mt:
            return self._cache[1]
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            recs = [r for r in doc.get("records") or [] if isinstance(r, dict) and r.get("key")]
        except (OSError, ValueError, AttributeError):
            recs = []
        self._cache = (mt, recs)
        return recs

    def index_text(self, recs: list[dict]) -> str:
        return json.dumps({"schema": INDEX_SCHEMA, "records": recs}, indent=None, separators=(",", ":"), sort_keys=True)

    def state_hash(self) -> str:
        """Hash of everything the library stores (verify_T10 J1: unchanged after a cancel)."""
        h = hashlib.sha256()
        for d in (self.motors_dir, self.tc_dir):
            if not d or not d.is_dir():
                continue
            for f in sorted(d.rglob("*")):
                if f.is_file() and ".staging-" not in f.as_posix():
                    h.update(f.relative_to(self.root).as_posix().encode())
                    h.update(f.read_bytes())
        return h.hexdigest()

    def prepare_index(self, swap: Swap, recs: list[dict], ctx: Any = None) -> None:
        """Write the new index into the swap's staging folder and register it."""
        new = write_index_file(swap.stage / "index.new.json", recs, ctx)
        swap.file(self.index_path, new)

    def _set_index(self, recs: list[dict]) -> None:
        if self.index_path is None:
            self._mem_index = list(recs)
            return
        write_atomic(self.index_path, self.index_text(recs))
        self._cache = None

    # -------------------------------------------------------------- favourites
    def favourites(self) -> set[str]:
        if not self.motors_dir:
            return set(self._mem_fav)
        try:
            return {str(k) for k in json.loads((self.motors_dir / "favourites.json").read_text(encoding="utf-8"))}
        except (OSError, ValueError, TypeError):
            return set()

    def set_favourite(self, key: str, on: bool) -> list[str]:
        with self.write_lock:
            fav = self.favourites()
            (fav.add if on else fav.discard)(str(key))
            if not self.motors_dir:
                self._mem_fav = fav
            else:
                write_atomic(self.motors_dir / "favourites.json", json.dumps(sorted(fav)))
            return sorted(fav)

    # -------------------------------------------------------------- all records
    def generic(self) -> list[dict]:
        if self._generic is None:
            from .generic import records
            self._generic = records(self.bundle)
        return self._generic

    def bundle_info(self) -> dict | None:
        """BUNDLE.json of the shipped ThrustCurve.org snapshot (None: no snapshot in this build)."""
        try:
            doc = json.loads((self.bundled_tc_dir / "BUNDLE.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return doc if isinstance(doc, dict) and doc.get("schema") == BUNDLE_SCHEMA else None

    def bundled(self) -> list[dict]:
        """Records of the shipped snapshot (index.json, prebuilt at build time; read once)."""
        if self._bundled is None:
            recs: list[dict] = []
            info = self.bundle_info()
            if info is not None:
                try:
                    doc = json.loads((self.bundled_tc_dir / "index.json").read_text(encoding="utf-8"))
                    for r in doc.get("records") or []:
                        if isinstance(r, dict) and r.get("key") and r.get("origin") == "thrustcurve":
                            r = dict(r, origin=BUNDLED, labels=list(r.get("labels") or []) + ["in the app"])
                            r["source"] = dict(r.get("source") or {}, bundled=True, snapshot_utc=info.get("snapshot_utc"))
                            recs.append(r)
                except (OSError, ValueError, AttributeError):
                    recs = []
            self._bundled = recs
        return self._bundled

    def records(self, project: dict | list[dict] | None = None) -> list[dict]:
        """`project`: the open project's own engine, or engines."""
        out = [project] if isinstance(project, dict) else list(project or [])
        out += self.generic()
        stored = self.stored()
        out += stored
        # the shipped snapshot fills in until the user downloads the database (a download is the fresher, complete list)
        if not any(r.get("origin") == "thrustcurve" for r in stored):
            have = {r["key"] for r in stored}
            out += [r for r in self.bundled() if r["key"] not in have]
        return out

    def get(self, key: str, project: dict | list[dict] | None = None) -> dict:
        for r in self.records(project):
            if r["key"] == key:
                rec = dict(r)
                rec["favourite"] = key in self.favourites()
                return rec
        raise LibraryError("NO_MOTOR", f"no motor {str(key)[:60]!r} in the library", status=404, field="key")

    # -------------------------------------------------------------- query (UX-ML1, UX-ML2)
    def query(self, filters: dict | None = None, project: dict | list[dict] | None = None) -> dict[str, Any]:
        f = dict(filters or {})
        fav = self.favourites()
        recs = self.records(project)
        facets = _facets(recs)
        sel = [r for r in recs if _match(r, f, fav)]
        key = str(f.get("sort") or "class")
        rev = bool(f.get("descending"))
        sel.sort(key=_sorter(key), reverse=rev)
        lim = max(1, min(int(f.get("limit") or 500), 5000))
        off = max(0, int(f.get("offset") or 0))                  # the page fetches the next rows with "Show more"
        return {"total": len(recs), "matches": len(sel), "offset": off,
                "records": [summary(r, fav) for r in sel[off:off + lim]], "facets": facets}

    def compare(self, keys: list[str], project: dict | list[dict] | None = None) -> dict[str, Any]:
        """MOT-03: overlay of up to 6 motors on one time base."""
        if not isinstance(keys, list) or not keys:
            raise LibraryError("NO_MOTORS", "give 1 to 6 motor keys to compare", field="keys")
        if len(keys) > COMPARE_MAX:
            raise LibraryError("TOO_MANY", f"the compare tray holds {COMPARE_MAX} motors", fix="remove one first",
                               field="keys", status=409)
        recs = [self.get(k, project) for k in keys]
        grid = curve.on_grid([r["points"] for r in recs])
        return {"t_s": grid["t_s"], "series": [{"key": r["key"], "label": f"{r['designation']} ({r['stats'].get('designation') or '?'})",
                                                 "designation": r["designation"], "thrust_N": y, "stats": r["stats"]}
                                                for r, y in zip(recs, grid["thrust_N"])]}

    # -------------------------------------------------------------- import (job motors.import)
    def import_files(self, items: list[dict], ctx: Any = None) -> dict[str, Any]:
        """MOT-02: import .eng/.rse files ({name, data: bytes}). All or nothing per job: the files go
        into one new batch folder (motors/user/<batch>) and the index is replaced, both by renames."""
        if not isinstance(items, list) or not items:
            raise LibraryError("NO_FILES", "no files to import", field="files")
        if len(items) > MAX_IMPORT_FILES:
            raise LibraryError("TOO_MANY", f"at most {MAX_IMPORT_FILES} files at once", field="files")
        with self.write_lock:
            stage = self.staging("import")
            try:
                have = {r["file"]["sha256"] for r in self.stored() if r.get("file")}
                batch = f"b{time.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8]}"
                files_dir = stage / "files"
                files_dir.mkdir(parents=True, exist_ok=True)
                new_recs, new_files, errors, dup = [], [], [], 0
                prog = Progress(ctx)
                for k, it in enumerate(items):
                    if ctx is not None:
                        ctx.check_cancelled()
                        if k % 10 == 0:
                            prog(0.85 * k / len(items), f"reading {k + 1} of {len(items)}")
                    name = Path(str(it.get("name") or "motor")).name[:120]
                    data = it.get("data")
                    try:
                        fmt = detect_format(name, data if isinstance(data, (bytes, bytearray)) else b"")
                        motors = parse_file(data, fmt)
                    except MotorFileError as exc:
                        errors.append({"name": name, **exc.as_dict()})
                        continue
                    h = sha256(bytes(data))
                    if h in have:
                        dup += 1
                        continue
                    have.add(h)
                    ext = ".rse" if fmt == "RockSim" else ".eng"
                    fname = f"{h[:16]}{ext}"
                    for j, m in enumerate(motors):
                        new_recs.append(make_record(m, key=f"user:{h[:16]}:{j}", origin="user",
                                                    file={"name": name, "stored": f"{batch}/{fname}" if self.root else fname,
                                                          "format": fmt, "sha256": h, "size": len(data)},
                                                    licence="own", source={"kind": "import", "text": f"imported file {name}"}))
                    if self.root:
                        (files_dir / fname).write_bytes(bytes(data))
                    new_files.append(fname)
                if ctx is not None:
                    ctx.check_cancelled()
                    ctx.progress(0.9, "storing")
                out = {"added": len(new_recs), "files": len(new_files), "duplicates": dup, "errors": errors[:200],
                       "error_count": len(errors), "keys": [r["key"] for r in new_recs][:500]}
                if not new_recs:
                    return out
                old = self.stored()
                if self.index_path is None:
                    def apply() -> None:
                        self._mem_index = old + new_recs

                    def rollback() -> None:
                        self._mem_index = list(old)
                    commit(ctx, apply, rollback)
                    return out
                sw = Swap(self, stage)
                sw.folder(self.motors_dir / "user" / batch, files_dir)
                self.prepare_index(sw, old + new_recs, ctx)
                if ctx is not None:
                    ctx.check_cancelled()
                commit(ctx, sw.apply, sw.rollback)
                return out
            finally:
                self.discard(stage)

    def user_file(self, stored: str) -> Path | None:
        """Path of an imported file from its record's file.stored (batch/<name> or <name>)."""
        if not self.motors_dir or not stored:
            return None
        rel = Path(str(stored))
        if rel.is_absolute() or ".." in rel.parts:
            return None
        return self.motors_dir / "user" / rel

    def remove(self, key: str | list[str]) -> dict[str, Any]:
        """Remove imported motors (their files too, when no other record uses them). One key or a
        list (one index write for the whole list)."""
        keys = [str(k) for k in key] if isinstance(key, list) else [str(key)]
        if not keys or len(keys) > MAX_IMPORT_FILES:
            raise LibraryError("NO_MOTORS", f"give 1 to {MAX_IMPORT_FILES} motor keys to remove", field="key")
        with self.write_lock:
            recs = self.stored()
            by_key = {r["key"]: r for r in recs}
            for k in keys:
                r = by_key.get(k)
                if r is None or r["origin"] != "user":
                    raise LibraryError("NOT_REMOVABLE", "only imported motors can be removed here",
                                       fix="downloaded files are removed with 'Remove downloaded files' in Settings > Online data", field="key")
            gone = set(keys)
            keep = [r for r in recs if r["key"] not in gone]
            self._set_index(keep)
            used = {(r.get("file") or {}).get("stored") for r in keep}
            for k in keys:
                fn = (by_key[k].get("file") or {}).get("stored")
                p = self.user_file(fn) if fn not in used else None
                if p is not None:
                    p.unlink(missing_ok=True)
                    if p.parent != self.motors_dir / "user":
                        try:
                            p.parent.rmdir()                        # an emptied batch folder
                        except OSError:
                            pass
            return {"removed": keys[0] if len(keys) == 1 and not isinstance(key, list) else keys}

    # -------------------------------------------------------------- re-index (job motors.reindex)
    def reindex(self, ctx: Any = None) -> dict[str, Any]:
        """Rebuild the index from the stored files: imported ones and the ThrustCurve cache."""
        from . import thrustcurve
        with self.write_lock:
            recs: list[dict] = []
            errors: list[dict] = []
            old = {r["key"]: r for r in self.stored()}
            udir = self.motors_dir / "user" if self.motors_dir else None
            files = sorted(p for p in udir.rglob("*") if p.is_file()) if udir and udir.is_dir() else []
            man = thrustcurve.read_manifest(self.tc_dir)
            entries = list((man or {}).get("files") or [])
            total = max(1, len(files) + len(entries))
            prog = Progress(ctx)
            for k, p in enumerate(files):
                if ctx is not None:
                    ctx.check_cancelled()
                    if k % 10 == 0:
                        prog(0.85 * k / total, f"re-reading {k + 1} of {total}")
                data = p.read_bytes()
                h = sha256(data)
                fmt = "RockSim" if p.suffix.lower() == ".rse" else "RASP"
                stored = p.relative_to(udir).as_posix()
                try:
                    motors = parse_file(data, fmt)
                except MotorFileError as exc:
                    errors.append({"name": stored, **exc.as_dict()})
                    continue
                for j, m in enumerate(motors):
                    key = f"user:{h[:16]}:{j}"
                    name = ((old.get(key) or {}).get("file") or {}).get("name") or p.name
                    recs.append(make_record(m, key=key, origin="user", file={"name": name, "stored": stored, "format": fmt, "sha256": h,
                                                                             "size": len(data)},
                                            licence="own", source={"kind": "import", "text": f"imported file {name}"}))
            for k, e in enumerate(entries):
                if ctx is not None:
                    ctx.check_cancelled()
                    if k % 25 == 0:
                        prog(0.85 * (len(files) + k) / total, f"re-reading {len(files) + k + 1} of {total}")
                r = thrustcurve.record_for(self.tc_dir, e)
                if isinstance(r, dict):
                    recs.extend(r["records"])
                    if r.get("error"):
                        errors.append(r["error"])
            if ctx is not None:
                ctx.check_cancelled()
                ctx.progress(0.9, "storing the index")
            out = {"records": len(recs), "errors": errors[:200], "error_count": len(errors)}
            if self.index_path is None:
                old_mem = list(self._mem_index)

                def apply() -> None:
                    self._mem_index = list(recs)

                def rollback() -> None:
                    self._mem_index = old_mem
                commit(ctx, apply, rollback)
                return out
            stage = self.staging("reindex")
            try:
                sw = Swap(self, stage)
                self.prepare_index(sw, recs, ctx)
                if ctx is not None:
                    ctx.check_cancelled()
                commit(ctx, sw.apply, sw.rollback)
                return out
            finally:
                self.discard(stage)


# ------------------------------------------------------------------------------ filters

def _letter_rank(c: str | None) -> float:
    if not c:
        return -1
    if c.startswith("1/"):
        return {"1/8A": -0.75, "1/4A": -0.5, "1/2A": -0.25}.get(c, -1)
    return ord(c[0]) - ord("A")


def _sorter(key: str) -> Callable[[dict], Any]:
    if key == "impulse":
        return lambda r: r["stats"]["total_impulse_Ns"]
    if key == "thrust":
        return lambda r: r["stats"]["average_thrust_N"]
    if key == "burn":
        return lambda r: r["stats"]["burn_time_s"]
    if key == "diameter":
        return lambda r: (r.get("diameter_m") or 0.0, r["stats"]["total_impulse_Ns"])
    if key == "name":
        return lambda r: (r["designation"].lower(), r["manufacturer"].lower())
    return lambda r: ({"project": 0, "generic": 1}.get(r["origin"], 2) if key == "origin" else 0,
                      _letter_rank(r["stats"].get("class")), r["stats"]["total_impulse_Ns"])


def _in(v: Any, lo: Any, hi: Any) -> bool:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return lo is None and hi is None
    return (lo is None or x >= float(lo)) and (hi is None or x <= float(hi))


def _match(r: dict, f: dict, fav: set[str]) -> bool:
    st = r["stats"]
    dias = f.get("diameters_mm")
    if dias:
        d = (r.get("diameter_m") or 0.0) * 1000.0
        if not any(abs(d - float(x)) <= 0.6 for x in dias):
            return False
    lo, hi = f.get("class_min"), f.get("class_max")
    if lo or hi:
        rank = _letter_rank(st.get("class"))
        if lo and rank < _letter_rank(lo):
            return False
        if hi and rank > _letter_rank(hi):
            return False
    for name, field in (("manufacturers", "manufacturer"), ("propellants", "propellant"), ("origins", "origin"), ("types", "type")):
        want = f.get(name)
        if want and r.get(field) not in want:
            return False
    if f.get("mine") and r["origin"] not in ("project", "generic"):
        return False
    if f.get("favourites") and r["key"] not in fav:
        return False
    if not _in(st["burn_time_s"], f.get("burn_min_s"), f.get("burn_max_s")):
        return False
    if not _in(st["total_impulse_Ns"], f.get("impulse_min_Ns"), f.get("impulse_max_Ns")):
        return False
    if not _in(st["average_thrust_N"], f.get("thrust_min_N"), f.get("thrust_max_N")):
        return False
    text = str(f.get("text") or "").strip().lower()
    if text and text not in f"{r['designation']} {r['manufacturer']} {st.get('designation') or ''} {r.get('propellant', '')}".lower():
        return False
    return True


def _facets(recs: Iterable[dict]) -> dict[str, Any]:
    dia: dict[str, int] = {}
    cls: dict[str, int] = {}
    man: dict[str, int] = {}
    prop: dict[str, int] = {}
    org: dict[str, int] = {}
    burn = [None, None]
    for r in recs:
        d = r.get("diameter_m")
        if d:
            k = f"{d * 1000.0:.0f}"
            dia[k] = dia.get(k, 0) + 1
        c = r["stats"].get("class")
        if c:
            cls[c] = cls.get(c, 0) + 1
        if r["manufacturer"]:
            man[r["manufacturer"]] = man.get(r["manufacturer"], 0) + 1
        if r.get("propellant"):
            prop[r["propellant"]] = prop.get(r["propellant"], 0) + 1
        org[r["origin"]] = org.get(r["origin"], 0) + 1
        b = r["stats"]["burn_time_s"]
        burn = [b if burn[0] is None else min(burn[0], b), b if burn[1] is None else max(burn[1], b)]
    return {"diameters_mm": dict(sorted(dia.items(), key=lambda kv: float(kv[0]))),
            "classes": dict(sorted(cls.items(), key=lambda kv: _letter_rank(kv[0]))), "manufacturers": dict(sorted(man.items())),
            "propellants": dict(sorted(prop.items())), "origins": org, "burn_time_s": burn}
