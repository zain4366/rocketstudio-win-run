"""EXP-01 (store) and EXP-03 (cache): local SQLite history of every solve.

Each run stores its full inputs (module inputs and the upstream values it used), the engine
versions, the solver settings, the values, warnings and credibility records (or the error), its
cache key and timestamps. A later solve with the same cache key (same effective input hash, same
upstream values, same engine versions, same settings) returns the stored values instead of
recomputing: the JSON text is stored with its key order and floats by repr, so a cache hit gives
back exactly the same numbers. Failed runs are recorded for the history but never served from the
cache. Local file only; nothing leaves the machine (ADR-003).
"""

from __future__ import annotations

import json
import sqlite3
import threading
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
               duration_s: float | None = None, project_name: str | None = None) -> int:
        """EXP-01: append one run; returns its id."""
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
            return int(cur.lastrowid)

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
