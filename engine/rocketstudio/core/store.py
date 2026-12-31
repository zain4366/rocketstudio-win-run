"""EXP-01 (store) and EXP-03 (cache): local SQLite history of every solve.

Each run stores its full inputs (module inputs and the upstream values it used), the engine
versions, the solver settings, the values, warnings and credibility records (or the error), its
cache key and timestamps. A later solve with the same cache key (same effective input hash, same
upstream values, same engine versions, same settings) returns the stored values instead of
recomputing: the JSON text is stored with its key order and floats by repr, so a cache hit gives
back exactly the same numbers. Failed runs are recorded for the history but never served from the
cache. Local file only; nothing leaves the machine (ADR-003).

T31 (EXP-01 to EXP-03, ADR-034): beside each run stands the whole design it belongs to (rocketstudio.core.snapshot), stored in pieces by the hash of
their content, so runs of one rocket share what did not change; tags; and the short numbers that the Explorer lists, worked out once per run. These are
added tables: the schema number and the first tables stay, so older histories open here and this one opens in older versions.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import zlib
from pathlib import Path
from typing import Any

from .appinfo import user_data_dir, utc_now
from .canonical import ordered_json

STORE_SCHEMA = "1"

_DDL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    created_utc      TEXT NOT NULL,
    module           TEXT NOT NULL,
    kind             TEXT NOT NULL,
    status           TEXT NOT NULL,
    cache_key        TEXT NOT NULL,
    input_hash       TEXT NOT NULL,
    own_input_hash   TEXT NOT NULL,
    project_name     TEXT,
    inputs_json      TEXT NOT NULL,
    versions_json    TEXT NOT NULL,
    settings_json    TEXT NOT NULL,
    result_json      TEXT,
    warnings_json    TEXT,
    credibility_json TEXT,
    error_json       TEXT,
    started_utc      TEXT,
    finished_utc     TEXT,
    duration_s       REAL
);
CREATE INDEX IF NOT EXISTS runs_cache ON runs (cache_key, status);
CREATE INDEX IF NOT EXISTS runs_module ON runs (module, id);
CREATE TABLE IF NOT EXISTS pieces (hash TEXT PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS designs (hash TEXT PRIMARY KEY, parts_json TEXT NOT NULL, columns_version INTEGER, columns_json TEXT);
CREATE TABLE IF NOT EXISTS run_designs (run_id INTEGER PRIMARY KEY, design TEXT NOT NULL, project_key TEXT);
CREATE TABLE IF NOT EXISTS run_numbers (run_id INTEGER PRIMARY KEY, version INTEGER NOT NULL, numbers_json TEXT NOT NULL, words TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tags (run_id INTEGER NOT NULL, tag TEXT NOT NULL, PRIMARY KEY (run_id, tag));
CREATE INDEX IF NOT EXISTS run_designs_design ON run_designs (design);
CREATE INDEX IF NOT EXISTS tags_tag ON tags (tag);
"""

_JSON_COLS = {"inputs_json": "inputs", "versions_json": "versions", "settings_json": "settings",
              "result_json": "result", "warnings_json": "warnings", "credibility_json": "credibility",
              "error_json": "error"}


def default_path() -> Path:
    return user_data_dir() / "runs.sqlite"


class RunStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(_DDL)
            row = self._db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            if row is None:
                self._db.execute("INSERT INTO meta (key, value) VALUES ('schema_version', ?)", (STORE_SCHEMA,))
            elif row[0] != STORE_SCHEMA:
                raise RuntimeError(f"run store {self.path} has schema {row[0]}, this engine reads {STORE_SCHEMA}")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---------------------------------------------------------------- write
    def record(self, *, module: str, kind: str, status: str, cache_key: str, input_hash: str,
               own_input_hash: str, inputs: dict, versions: dict, settings: dict,
               values: dict | None = None, warnings: list | None = None, credibility: list | None = None,
               error: dict | None = None, started_utc: str = "", finished_utc: str = "",
               duration_s: float | None = None, project_name: str | None = None, design: dict | None = None, project_key: str | None = None) -> int:
        """EXP-01: append one run; returns its id. T31: `design` (rocketstudio.core.snapshot.take) is the whole design it belongs to, `project_key` tells its project from others of the same name."""
        row = (utc_now(), module, kind, status, cache_key, input_hash, own_input_hash, project_name,
               ordered_json(inputs), ordered_json(versions), ordered_json(settings),
               None if values is None else ordered_json(values),
               None if warnings is None else ordered_json(warnings),
               None if credibility is None else ordered_json(credibility),
               None if error is None else ordered_json(error),
               started_utc, finished_utc, duration_s)
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO runs (created_utc, module, kind, status, cache_key, input_hash, own_input_hash,"
                " project_name, inputs_json, versions_json, settings_json, result_json, warnings_json,"
                " credibility_json, error_json, started_utc, finished_utc, duration_s)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
            run_id = int(cur.lastrowid)
            if design is not None:
                self._keep_design(run_id, design, project_key)
            return run_id

    def _keep_design(self, run_id: int, design: dict, project_key: str | None) -> None:
        def piece(x: Any) -> str:
            raw = ordered_json(x).encode("utf-8")
            k = hashlib.sha256(raw).hexdigest()
            if self._db.execute("SELECT 1 FROM pieces WHERE hash=?", (k,)).fetchone() is None:
                self._db.execute("INSERT OR IGNORE INTO pieces (hash, data) VALUES (?,?)", (k, zlib.compress(raw, 6)))
            return k
        self._db.execute("BEGIN IMMEDIATE")
        try:
            parts = ordered_json({"schema_version": design["schema_version"], "settings": piece(design["settings"]), "modules": {m: piece(v) for m, v in design["modules"].items()}})
            k = hashlib.sha256(parts.encode("utf-8")).hexdigest()
            self._db.execute("INSERT OR IGNORE INTO designs (hash, parts_json) VALUES (?,?)", (k, parts))
            self._db.execute("INSERT OR REPLACE INTO run_designs (run_id, design, project_key) VALUES (?,?,?)", (run_id, k, project_key))
            self._db.execute("COMMIT")
        except BaseException:
            self._db.execute("ROLLBACK")
            raise

    # ----------------------------------------------------------------- read
    @staticmethod
    def _decode(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        for col, key in _JSON_COLS.items():
            raw = d.pop(col)
            d[key] = None if raw is None else json.loads(raw)
        return d

    def lookup(self, cache_key: str) -> dict[str, Any] | None:
        """EXP-03: latest solved run with this cache key."""
        with self._lock:
            row = self._db.execute("SELECT * FROM runs WHERE cache_key=? AND status='solved' "
                                   "ORDER BY id DESC LIMIT 1", (cache_key,)).fetchone()
        return None if row is None else self._decode(row)

    def get(self, run_id: int) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute("SELECT * FROM runs WHERE id=?", (int(run_id),)).fetchone()
        if row is None:
            raise KeyError(f"no run {run_id} in {self.path}")
        return self._decode(row)

    def list(self, module: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        q = ("SELECT id, created_utc, module, kind, status, input_hash, duration_s, project_name "
             "FROM runs")
        args: tuple = ()
        if module:
            q += " WHERE module=?"
            args = (module,)
        q += " ORDER BY id DESC LIMIT ?"
        with self._lock:
            rows = self._db.execute(q, args + (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    def count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM runs").fetchone()[0])

    # ------------------------------------------------------------------ T31: the Explorer
    def _all(self, sql: str, args: Any = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, tuple(args)).fetchall()

    def design_of(self, run_id: int) -> tuple[str, str | None] | None:
        """(hash of the design, key of the project) of a run; None for a run from before T31."""
        r = self._all("SELECT design, project_key FROM run_designs WHERE run_id=?", (int(run_id),))
        return (r[0]["design"], r[0]["project_key"]) if r else None

    def design(self, key: str) -> dict:
        """A stored design, its text exactly as it was."""
        rows = self._all("SELECT parts_json FROM designs WHERE hash=?", (key,))
        if not rows:
            raise KeyError(f"no design {key}")
        parts = json.loads(rows[0]["parts_json"])

        def piece(k: str) -> Any:
            return json.loads(zlib.decompress(self._all("SELECT data FROM pieces WHERE hash=?", (k,))[0]["data"]).decode("utf-8"))
        return {"schema_version": parts["schema_version"], "settings": piece(parts["settings"]), "modules": {m: piece(k) for m, k in parts["modules"].items()}}

    def designs_without_columns(self, version: int, keys: list[str]) -> list[str]:
        out: list[str] = []
        for part in _chunks(keys):
            out += [r["hash"] for r in self._all(f"SELECT hash FROM designs WHERE hash IN ({_marks(part)}) AND (columns_version IS NULL OR columns_version<>?)", [*part, version])]
        return out

    def put_columns(self, key: str, version: int, columns: dict) -> None:
        with self._lock:
            self._db.execute("UPDATE designs SET columns_version=?, columns_json=? WHERE hash=?", (version, ordered_json(columns), key))

    def columns(self, keys: list[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for part in _chunks(keys):
            out.update({r["hash"]: json.loads(r["columns_json"]) for r in self._all(f"SELECT hash, columns_json FROM designs WHERE hash IN ({_marks(part)}) AND columns_json IS NOT NULL", part)})
        return out

    def runs_without_numbers(self, version: int, limit: int) -> list[int]:
        return [r["id"] for r in self._all("SELECT id FROM runs LEFT JOIN run_numbers ON run_id=id WHERE run_id IS NULL OR version<>? ORDER BY id DESC LIMIT ?", (version, int(limit)))]

    def put_numbers(self, rows: list[tuple[int, int, dict, str]]) -> None:
        """(run id, version, numbers, words to search in) for several runs."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.executemany("INSERT OR REPLACE INTO run_numbers (run_id, version, numbers_json, words) VALUES (?,?,?,?)", [(i, v, ordered_json(n), w) for i, v, n, w in rows])
            self._db.execute("COMMIT")

    def list_ids(self, run_ids: list[int]) -> list[dict]:
        """Which of these runs there are, with their module and project."""
        out: list[dict] = []
        for part in _chunks([int(i) for i in run_ids]):
            out += [dict(r) for r in self._all(f"SELECT id, module, kind, status, project_name FROM runs WHERE id IN ({_marks(part)})", part)]
        return out

    def tags_of(self, run_ids: list[int]) -> dict[int, list[str]]:
        out: dict[int, list[str]] = {}
        for part in _chunks([int(i) for i in run_ids]):
            for r in self._all(f"SELECT run_id, tag FROM tags WHERE run_id IN ({_marks(part)}) ORDER BY tag COLLATE NOCASE", part):
                out.setdefault(r["run_id"], []).append(r["tag"])
        return out

    def tag(self, run_ids: list[int], add: list[str] = (), remove: list[str] = ()) -> None:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            for i in run_ids:
                self._db.executemany("INSERT OR IGNORE INTO tags (run_id, tag) VALUES (?,?)", [(int(i), t) for t in add])
                self._db.executemany("DELETE FROM tags WHERE run_id=? AND tag=?", [(int(i), t) for t in remove])
            self._db.execute("COMMIT")

    def delete(self, run_ids: list[int]) -> int:
        """Removes runs, and the designs and pieces that no other run uses."""
        ids = [int(i) for i in run_ids]
        n = 0
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for part in _chunks(ids):
                    n += self._db.execute(f"DELETE FROM runs WHERE id IN ({_marks(part)})", part).rowcount
                    for t in ("run_designs", "run_numbers", "tags"):
                        self._db.execute(f"DELETE FROM {t} WHERE run_id IN ({_marks(part)})", part)
                self._db.execute("DELETE FROM designs WHERE hash NOT IN (SELECT design FROM run_designs)")
                used = set()
                for r in self._db.execute("SELECT parts_json FROM designs").fetchall():
                    p = json.loads(r["parts_json"])
                    used |= {p["settings"], *p["modules"].values()}
                gone = [r["hash"] for r in self._db.execute("SELECT hash FROM pieces").fetchall() if r["hash"] not in used]
                for part in _chunks(gone):
                    self._db.execute(f"DELETE FROM pieces WHERE hash IN ({_marks(part)})", part)
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            try:
                self._db.execute("VACUUM")                             # gives the space back; a solve that is writing right now is no reason to fail
            except sqlite3.OperationalError:
                pass
        return n


def _chunks(x: list, n: int = 900):
    return [x[i:i + n] for i in range(0, len(x), n)]


def _marks(x: list) -> str:
    return ",".join("?" * len(x))
