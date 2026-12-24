"""SET-05 (T25, ADR-025 decision 16): where the user's data lives, and moving it.

A move copies everything to the new place and writes the small file POINTER in the standard folder; from the next start the app uses the new
place (appinfo.user_data_dir). The running app stays with the folder it started with, so `settle` copies once more, at that next start, the
files that changed in between. Nothing is ever deleted: the old files stay until the user removes them.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from .appinfo import POINTER, standard_data_dir, utc_now
from .settings_file import SettingsError

SKIP_DIRS = ("autosave", "mplconfig", "logs")
SKIP_FILES = (POINTER,)
SKIP_ENDS = (".tmp", ".lock", "-wal", "-shm", "-journal")
LIBRARIES = (("motors", "Your motors", "motors"), ("propellants", "Your propellants", "propellants_custom.json"), ("sites", "Launch sites", "launch_sites.json"),
             ("cache", "Downloaded data", "cache"), ("runs", "Results of every run", "runs.sqlite"), ("plugins", "Plugins", "plugins"), ("exports", "Exported files", "exports"))


def _files(folder: Path) -> list[Path]:
    out = []
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        out += [Path(root) / n for n in names if n not in SKIP_FILES and not n.endswith(SKIP_ENDS)]
    return out


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    if src.suffix == ".sqlite":                                      # in use while the app runs: the database's own backup gives a whole copy
        tmp.unlink(missing_ok=True)
        a, b = sqlite3.connect(str(src)), sqlite3.connect(str(tmp))
        try:
            a.backup(b)
        finally:
            a.close()
            b.close()
        shutil.copystat(src, tmp)
    else:
        shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _copy_all(src: Path, dst: Path, only_newer: bool) -> int:
    n = 0
    for f in _files(src):
        to = dst / f.relative_to(src)
        try:
            if only_newer and to.is_file() and to.stat().st_mtime >= f.stat().st_mtime - 0.001:
                continue
            _copy(f, to)
            n += 1
        except FileNotFoundError:                                    # a cache entry that went away meanwhile
            continue
    return n


def _pointer(base: Path) -> dict:
    try:
        d = json.loads((base / POINTER).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_pointer(base: Path, d: dict) -> None:
    base.mkdir(parents=True, exist_ok=True)
    tmp = base / (POINTER + ".tmp")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    os.replace(tmp, base / POINTER)


def move(current: str | Path, target: Any, base: Path | None = None) -> dict:
    """Copy the data to `target` and use it from the next start on. {folder, copied, restart}."""
    current, base = Path(current).resolve(), (base or standard_data_dir()).resolve()
    if not isinstance(target, str) or not target.strip():
        raise SettingsError("NO_FOLDER", "give a folder", field_="folder")
    to = Path(target.strip())
    if not to.is_absolute():
        raise SettingsError("FOLDER_NOT_FULL", "give the folder's full path", "", "for example D:\\Rockets\\Data", "folder")
    to = to.resolve()
    if to == current:
        raise SettingsError("SAME_FOLDER", "the data is already there", field_="folder")
    if current in to.parents or to in current.parents:
        raise SettingsError("FOLDER_INSIDE", "that folder lies inside the current one, or around it", "the copy would contain itself", "choose a folder of its own", "folder")
    try:
        to.mkdir(parents=True, exist_ok=True)
        if to != base and any(p.name not in SKIP_FILES for p in to.iterdir()):
            raise SettingsError("FOLDER_NOT_EMPTY", "that folder has files in it", "the app must not mix its files with yours", "choose an empty folder", "folder")
        n = _copy_all(current, to, only_newer=to == base)
        _write_pointer(base, {"folder": str(to), "from": str(current), "copied_utc": utc_now(), "settled": False})
    except OSError as exc:
        raise SettingsError("FOLDER_FAILED", "the data could not be copied there", str(exc), "choose another folder; nothing was changed", "folder") from None
    return {"folder": str(to), "copied": n, "restart": True}


def settle(base: Path | None = None) -> int:
    """At start, before anything is read: the files that changed between a move and the end of that run follow."""
    base = base or standard_data_dir()
    d = _pointer(base)
    if d.get("settled") is not False:
        return 0
    try:
        src, dst = Path(str(d["from"])), Path(str(d["folder"]))
        if not (src.is_dir() and dst.is_dir()):
            return 0
        n = _copy_all(src, dst, only_newer=True)
        if dst.resolve() == base.resolve():
            (base / POINTER).unlink(missing_ok=True)                 # back in the standard folder: nothing to point at
        else:
            _write_pointer(base, {**d, "settled": True})
        return n
    except (OSError, KeyError, sqlite3.Error):
        return 0


def listing(current: str | Path | None) -> dict:
    """The data folder and what lies in it, for the Settings page."""
    if current is None:
        return {"folder": None, "standard": None, "moved_to": None, "libraries": []}
    cur, base = Path(current), standard_data_dir()
    nxt = _pointer(base).get("folder")
    rows = []
    for lid, title, rel in LIBRARIES:
        p = cur / rel
        size = n = 0
        for f in (_files(p) if p.is_dir() else [p] if p.is_file() else []):
            try:
                size += f.stat().st_size
                n += 1
            except OSError:
                continue
        rows.append({"id": lid, "title": title, "path": str(p), "exists": p.exists(), "files": n, "bytes": size})
    return {"folder": str(cur), "standard": str(base), "moved_to": nxt if nxt and Path(nxt) != cur else None, "libraries": rows}
