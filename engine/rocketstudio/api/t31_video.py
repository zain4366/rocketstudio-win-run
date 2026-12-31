"""RPT-03 (T31, ADR-034 decisions 16 to 19): saves the videos and picture sequences that the page has drawn and encoded, in the folder of every other export.

  POST /v1/video/save?name=       body: the MP4 or WebM file: {path, bytes}
  POST /v1/video/sequence         {name, frames}: a new folder for that many pictures: {id, path}
  POST /v1/video/frame?id=&index= body: one PNG; index counts from 0: {file, left}
  POST /v1/video/end              {id, keep}: {path, files}; keep false (cancelled) removes the folder this sequence made
"""

from __future__ import annotations

import os
import secrets
import shutil
from pathlib import Path
from typing import Any

from .ui_routes import SAFE, RouteError, default_export_dir

VIDEO_MAX = 1 << 30                                # 1 GiB: two minutes at 1080p60 are about a fifth of it
FRAME_MAX = 32 << 20
FRAMES_MAX = 36000                                 # ten minutes at 60 per second
CHUNK = 1 << 20
KINDS = {".mp4": ("an MP4 file", lambda b: b[4:8] == b"ftyp"), ".webm": ("a WebM file", lambda b: b[:4] == b"\x1a\x45\xdf\xa3")}
PNG = b"\x89PNG\r\n\x1a\n"


def _folder(sc: Any) -> Path:
    f = Path(sc.export_dir or default_export_dir(getattr(sc, "user_dir", None)))
    f.mkdir(parents=True, exist_ok=True)
    return f


def _name(raw: str, field: str = "name") -> str:
    name = SAFE.sub("_", Path(str(raw or "").replace("\\", "/")).name).strip(" .")
    if not name:
        raise RouteError("BAD_FILENAME", "the name is empty", field=field)
    return name[:120]


def _free(folder: Path, stem: str, ext: str) -> Path:
    p, k = folder / f"{stem}{ext}", 0
    while p.exists():
        k += 1
        p = folder / f"{stem} ({k}){ext}"
    return p


def _length(handler: Any, limit: int, what: str) -> int:
    try:
        n = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        n = -1
    if n > limit:
        handler.close_connection = True
        raise RouteError("BODY_TOO_LARGE", f"{what} is larger than {limit >> 20} MiB", fix="make it shorter or smaller, or save pictures", status=413)
    if n <= 0:
        handler.close_connection = True
        raise RouteError("BAD_LENGTH", f"{what} is empty")
    return n


def save(handler: Any, q: dict) -> dict:
    sc = handler.sc
    n = _length(handler, VIDEO_MAX, "the video")
    stem, ext = os.path.splitext(_name(q.get("name", "")))
    kind = KINDS.get(ext.lower())
    first = handler.rfile.read(min(n, CHUNK))
    if kind is None or not kind[1](first):
        handler.close_connection = True                                    # the rest of the body is not read
        raise RouteError("NOT_A_VIDEO", f"this is not {kind[0]}" if kind else f"cannot save {ext or 'a file without an extension'} as a video", fix="use .mp4 or .webm", field="name")
    folder = _folder(sc)
    part = folder / f".{secrets.token_hex(6)}.part"
    got = len(first)
    try:
        with open(part, "wb") as f:
            f.write(first)
            while got < n:
                b = handler.rfile.read(min(CHUNK, n - got))
                if not b:
                    break
                f.write(b)
                got += len(b)
        if got != n:
            raise RouteError("BAD_LENGTH", "the video ended early")
        p = _free(folder, stem or "video", ext.lower())
        os.replace(part, p)
    finally:
        part.unlink(missing_ok=True)
    return {"path": str(p), "bytes": n}


# ----------------------------------------------------------------------------- picture sequences

def _open(sc: Any) -> dict:
    if not hasattr(sc, "video_sequences"):
        sc.video_sequences = {}
    return sc.video_sequences


def sequence(sc: Any, body: dict) -> dict:
    stem, frames = _name(body.get("name", "")), body.get("frames")
    if isinstance(frames, bool) or not isinstance(frames, int) or not 1 <= frames <= FRAMES_MAX:
        raise RouteError("BAD_FRAMES", f"a sequence has 1 to {FRAMES_MAX} pictures", field="frames")
    folder = _free(_folder(sc), f"{stem} pictures", "")
    folder.mkdir()
    key = secrets.token_hex(8)
    _open(sc)[key] = {"folder": folder, "stem": stem, "frames": frames, "digits": max(4, len(str(frames))), "got": set()}
    return {"id": key, "path": str(folder), "frames": frames}


def _of(sc: Any, key: Any) -> dict:
    s = _open(sc).get(str(key or ""))
    if s is None:
        raise RouteError("UNKNOWN_SEQUENCE", "there is no such picture sequence", field="id", status=404)
    return s


def frame(handler: Any, q: dict) -> dict:
    n = _length(handler, FRAME_MAX, "the picture")
    raw = handler.rfile.read(n)
    s = _of(handler.sc, q.get("id"))
    try:
        k = int(q.get("index", ""))
    except ValueError:
        k = -1
    if not 0 <= k < s["frames"]:
        raise RouteError("BAD_FRAME", f"the picture's number is not in 0 to {s['frames'] - 1}", field="index")
    if len(raw) != n or not raw.startswith(PNG):
        raise RouteError("NOT_A_PNG", "the picture is not a PNG", field="frame")
    p = s["folder"] / f"{s['stem']}_{k + 1:0{s['digits']}d}.png"
    p.write_bytes(raw)
    s["got"].add(k)
    return {"file": p.name, "left": s["frames"] - len(s["got"])}


def end(sc: Any, body: dict) -> dict:
    s = _of(sc, body.get("id"))
    del _open(sc)[str(body["id"])]
    if body.get("keep", True) is not True:
        shutil.rmtree(s["folder"], ignore_errors=True)                      # made by this sequence, seconds ago, and holds only its pictures
        return {"path": None, "files": 0}
    return {"path": str(s["folder"]), "files": len(s["got"]), "missing": sorted(set(range(s["frames"])) - s["got"])[:20]}


POST = {"/v1/video/sequence": sequence, "/v1/video/end": end}
RAW = {"/v1/video/save": save, "/v1/video/frame": frame}
