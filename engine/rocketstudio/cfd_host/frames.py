"""The pictures of a sudden start in time (T31; CFD-09, UX-CF5; ADR-034 decision 20): states of the gas at evenly spaced times, kept while the run goes on.

A set is one file, a zip beside the history of runs: `about.json` and one entry for each picture with density, axial velocity, radial velocity and pressure of every cell that holds gas. Each quantity is
divided by its largest size in that picture and rounded to a 16-bit number (11 binary digits: three decimal ones, one step in 1,000), its bytes sorted by place and compressed. The first picture is the gas
before the start, the last one the finished field. The solver is not touched for them: a picture's time is the time the solver had reached, the first step at or behind the wanted time.

A result names its set (`frames`: id, count, times); the id is the hash of the finished field, so a set belongs to one result. Sets go when their run is deleted from the history, and the oldest ones when all
together pass FOLDER_MAX. They are never part of a project file."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

from . import flow as F

MOST, LEAST = 240, 24                     # pictures of one start
BUDGET = 96 << 20                         # bytes of one set before they are compressed
FOLDER_MAX = 2 << 30                      # bytes of all sets together
FOLDER = "flow_frames"                    # beside the history of runs
LEFT_S = 6 * 3600                         # an unfinished set this old belongs to a run that is gone
OF = ("density", "axial velocity", "radial velocity", "pressure")


class FramesError(Exception):
    """A set that cannot be kept or read: code, message."""
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def count_for(cells: int) -> int:
    """How many pictures a start on this mesh gets."""
    return max(LEAST, min(MOST, BUDGET // (8 * max(1, cells))))


def wanted(t_end: float, cells: int) -> list[float]:
    """The times between the first picture (0) and the last one (t_end) that a run should keep, in the solver's units."""
    n = count_for(cells)
    return [t_end * k / (n - 1) for k in range(1, n - 1)]


def id_of(field: dict) -> str:
    """The name of a result's set: the hash of its finished field (post.encode)."""
    return hashlib.sha256(field["data"].encode("ascii")).hexdigest()[:32]


# ----------------------------------------------------------------------------- one picture as bytes

def squeeze(W: np.ndarray, gas: np.ndarray) -> tuple[bytes, list[float]]:
    """(bytes, the four sizes they are divided by) of a state W (density, velocities, pressure)."""
    a = np.ascontiguousarray(W[gas].T, dtype=float)
    size = np.abs(a).max(axis=1)
    size = np.where(size > 0, size, 1.0)
    b = (a / size[:, None] * 32768.0).astype("<f2")                        # up to 32768: the small end then reaches nine powers of ten below the largest
    return b.view(np.uint8).reshape(-1, 2).T.tobytes(), [float(s) / 32768.0 for s in size]


def spread(raw: bytes, size: list[float], gas: np.ndarray) -> np.ndarray:
    n = int(gas.sum())
    b = np.frombuffer(raw, dtype=np.uint8)
    if b.size != 8 * n:
        raise FramesError("BAD_FRAMES", "a stored picture does not belong to this mesh")
    a = b.reshape(2, 4 * n).T.copy().view("<f2").reshape(4, n).astype(float) * np.asarray(size)[:, None]
    out = np.ones(gas.shape + (4,))
    out[..., 1:3] = 0.0
    out[gas] = a.T
    return out


# ----------------------------------------------------------------------------- keeping a set while the run goes on

class Keeper:
    """Writes the set of one run. `add` takes conserved quantities as the solvers have them; `finish` names the set and closes it; `drop` leaves nothing."""

    def __init__(self, folder: str | Path, case: F.Case):
        self.folder, self.case, self.gas = Path(folder), case, ~case.mesh.blank
        self.folder.mkdir(parents=True, exist_ok=True)
        _sweep(self.folder)
        self.part = self.folder / f".{os.getpid()}-{os.urandom(6).hex()}.part"
        self.zip: zipfile.ZipFile | None = zipfile.ZipFile(self.part, "w", zipfile.ZIP_DEFLATED, compresslevel=1)
        self.wanted = wanted(case.t_end, case.mesh.cells)
        self.next, self.rows, self.failed = 0, [], ""
        self.mutex = threading.Lock()
        self._put(F.primitive(np.asarray(case.U0, float), case.gamma), 0.0, 0)

    def due(self, t: float) -> bool:
        """Whether the state at this time is one to keep; the wanted times it passes are then done."""
        if self.next >= len(self.wanted) or t < self.wanted[self.next]:
            return False
        while self.next < len(self.wanted) and self.wanted[self.next] <= t:
            self.next += 1
        return True

    def _put(self, W: np.ndarray, t: float, iteration: int) -> None:
        raw, size = squeeze(W, self.gas)
        assert self.zip is not None
        name = f"{len(self.rows):04d}"
        self.zip.writestr(name, raw)
        self.rows.append({"t": t, "iteration": iteration, "size": size, "name": name})

    def add(self, U: np.ndarray, t: float, iteration: int) -> int:
        """Keeps one state (conserved quantities, the solver's time); the number of pictures so far."""
        W = F.primitive(np.asarray(U, float).reshape(self.case.U0.shape), self.case.gamma)
        if not np.isfinite(W[self.gas]).all():
            raise FramesError("BAD_FRAME", "the picture holds numbers that are not finite")
        with self.mutex:
            if self.zip is None:
                raise FramesError("CLOSED", "this run has ended")
            if not self.rows[-1]["t"] < t or not t <= self.case.t_end * (1 + 1e-6) or not iteration > self.rows[-1]["iteration"]:
                raise FramesError("BAD_FRAME", "a picture has to be later than the one before it, and not after the end")
            if len(self.rows) >= MOST:
                raise FramesError("BAD_FRAME", f"a start has {MOST} pictures at most")
            self._put(W, float(t), int(iteration))
            return len(self.rows)

    def offer(self, U: np.ndarray, t: float, iteration: int) -> None:
        """As add, for the engine's own solver: a disk that is full ends the set, not the run."""
        try:
            if not self.failed and self.due(t):
                self.add(U, t, iteration)
        except (FramesError, OSError) as exc:
            self.failed = str(exc)
            self.drop()

    def finish(self, field: dict, W: np.ndarray, t: float, iteration: int) -> dict[str, Any] | None:
        """The finished field as the last picture, and the set's name into the folder. What the result says about it; None when there is nothing between the first and the last picture."""
        with self.mutex:
            if self.zip is None:
                return None
            while len(self.rows) > 1 and self.rows[-1]["t"] >= t:                 # kept a moment before the run was stopped
                self.rows.pop()
            if len(self.rows) < 2:
                self._close()
                return None
            n, key, unit = len(self.rows), id_of(field), self.case.meta["scale"]["time_s"]
            raw, size = squeeze(W, self.gas)
            self.zip.writestr("last", raw)
            rows = [*self.rows, {"t": float(t), "iteration": int(iteration), "size": size, "name": "last"}]
            about = {"format": 1, "id": key, "cells": int(self.gas.sum()), "rows": self.gas.shape[0], "columns": self.gas.shape[1], "of": list(OF), "encoding": "float16 times size, bytes sorted by place",
                     "times_s": [r["t"] * unit for r in rows], "iterations": [r["iteration"] for r in rows], "sizes": [r["size"] for r in rows], "names": [r["name"] for r in rows]}
            self.zip.writestr("about.json", json.dumps(about))
            self.zip.close()
            self.zip = None
            os.replace(self.part, self.folder / f"{key}.zip")
        make_room(self.folder, keep=key)
        return {"id": key, "count": n + 1, "times_s": about["times_s"], "iterations": about["iterations"]}

    def _close(self) -> None:
        if self.zip is not None:
            try:
                self.zip.close()
            except (OSError, ValueError):
                pass
            self.zip = None
        self.part.unlink(missing_ok=True)

    def drop(self) -> None:
        with self.mutex:
            self._close()


def _sweep(folder: Path) -> None:
    """Unfinished sets of runs that are long gone (the app was closed, or the machine went off)."""
    for p in folder.glob(".*.part"):
        try:
            if time.time() - p.stat().st_mtime > LEFT_S:
                p.unlink()
        except OSError:
            pass


def make_room(folder: Path, keep: str = "", limit: int = FOLDER_MAX) -> list[str]:
    """Removes the oldest sets until all together are within the limit; the ids of those removed."""
    rows, gone = [], []
    for p in folder.glob("*.zip"):
        try:
            s = p.stat()
            rows.append((s.st_mtime, s.st_size, p))
        except OSError:
            pass
    total = sum(r[1] for r in rows)
    for _, size, p in sorted(rows, key=lambda r: r[0]):
        if total <= limit:
            break
        if p.stem == keep:
            continue
        try:
            p.unlink()
        except OSError:
            continue
        total -= size
        gone.append(p.stem)
    return gone


# ----------------------------------------------------------------------------- reading a set

def path_of(folder: str | Path, key: str) -> Path:
    if not (isinstance(key, str) and len(key) == 32 and all(c in "0123456789abcdef" for c in key)):
        raise FramesError("BAD_ID", "this is no name of a set of pictures")
    return Path(folder) / f"{key}.zip"


class Frames:
    """A stored set, open while it is read (`with`): an open file could not be deleted on Windows. W(k): the state of picture k as post.Flow has it."""

    def __init__(self, folder: str | Path, key: str):
        self.path = path_of(folder, key)
        try:
            self.zip = zipfile.ZipFile(self.path)
        except FileNotFoundError:
            raise FramesError("NO_FRAMES", "the pictures of this start are not on this computer") from None
        except (OSError, zipfile.BadZipFile) as exc:
            raise FramesError("BAD_FRAMES", f"the pictures of this start cannot be read ({exc.__class__.__name__})") from None
        try:
            self.about = json.loads(self.zip.read("about.json"))
        except (OSError, zipfile.BadZipFile, KeyError, ValueError) as exc:
            self.zip.close()
            raise FramesError("BAD_FRAMES", f"the pictures of this start cannot be read ({exc.__class__.__name__})") from None
        if self.about.get("format") != 1 or self.about.get("id") != key:
            self.zip.close()
            raise FramesError("BAD_FRAMES", "the pictures of this start cannot be read (another format)")
        self.count = len(self.about["names"])

    def W(self, k: int, gas: np.ndarray) -> np.ndarray:
        if not 0 <= k < self.count:
            raise FramesError("BAD_FRAME", f"the pictures are numbered 0 to {self.count - 1}")
        try:
            raw = self.zip.read(self.about["names"][k])
        except (OSError, zipfile.BadZipFile, KeyError) as exc:
            raise FramesError("BAD_FRAMES", f"picture {k} cannot be read ({exc.__class__.__name__})") from None
        return spread(raw, self.about["sizes"][k], gas)

    def close(self) -> None:
        self.zip.close()

    def __enter__(self) -> Frames:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def remove(folder: str | Path, keys: list[str]) -> int:
    n = 0
    for k in keys:
        try:
            p = path_of(folder, k)
            if p.is_file():
                p.unlink()
                n += 1
        except (FramesError, OSError):
            pass
    return n
