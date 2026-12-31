"""T31, verify_T31 F1 to F3: the videos and numbered pictures that the page run saved, read by a decoder that shares nothing with the app: PyAV with FFmpeg's libraries (a tool of the tests, never shipped).

read(ui, folder) -> {"videos": [...], "sequences": [...]}. `ui` is ui.json: what was asked for, and the names of some of the pictures as the page had drawn them; `folder` holds the files (results/T31/video).
A frame counts as "nearest to its own picture" when no other of the kept pictures (its neighbours are among them) is nearer to it.

python videos.py [ui.json] prints one line per file.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

CODEC = {"h264": "avc1", "vp9": "vp09", "vp8": "vp8"}


def picture(path: Path) -> np.ndarray:
    with av.open(str(path)) as f:
        return next(f.decode(video=0)).to_ndarray(format="rgb24")


def psnr(a: np.ndarray, b: np.ndarray) -> float:
    d = float(np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2))
    return 99.0 if d == 0 else float(10 * np.log10(255.0 ** 2 / d))


def video(v: dict, folder: Path) -> dict:
    """What the file holds: every frame is decoded; its time is the file's own."""
    drawn = {int(i): picture(folder / name) for i, name in v["drawn"].items()}
    times, compared, size, tick = [], [], None, None
    with av.open(str(folder / v["file"])) as f:
        s = f.streams.video[0]
        name, tick = s.codec_context.name, float(s.time_base)
        for k, frame in enumerate(f.decode(s)):
            times.append(float(frame.pts * s.time_base))
            size = [frame.width, frame.height]
            if k in drawn:
                img = frame.to_ndarray(format="rgb24")
                q = {i: psnr(img, d) for i, d in drawn.items() if d.shape == img.shape}
                compared.append({"frame": k, "psnr_db": round(q[k], 3) if k in q else None, "best_match": bool(q) and k in q and q[k] >= max(q.values())})
        # how long it lasts: what the container says; Matroska has no other place for it
        lasts = float(s.duration * s.time_base) if s.duration else float(Fraction(f.duration, av.time_base)) if f.duration else None
    asked = [k / v["fps"] for k in range(len(times))]
    return {**{k: v[k] for k in ("what", "container", "shape", "camera", "fps", "asked_seconds", "asked_frames", "asked_size", "bytes")}, "codec": v["codec"], "codec_read": CODEC.get(name, name), "frames": len(times), "duration_s": lasts, "time_base_s": tick,
            "worst_time_error_s": max((abs(a - b) for a, b in zip(times, asked)), default=None), "width": size and size[0], "height": size and size[1], "compared": compared}


def sequence(s: dict, folder: Path) -> dict:
    here = sorted(p.name for p in (folder / s["folder"]).iterdir())
    number = [int(re.findall(r"\d+", n)[-1]) for n in here]
    got = [picture(folder / s["folder"] / n) for n in here]
    return {"what": s["what"], "asked_frames": s["asked_frames"], "files": len(here), "names_in_order": number == list(range(number[0], number[0] + len(here))) and len({len(n) for n in here}) == 1 if here else False,
            "equal_to_drawn": [hashlib.sha256(g.tobytes()).hexdigest() for g in got] == s["sums"], "sizes_right": all([g.shape[1], g.shape[0]] == s["size"] for g in got), "first": here[:1]}


def read(ui: dict, folder: Path) -> dict:
    with ThreadPoolExecutor(4) as pool:
        return {"reader": f"PyAV {av.__version__}", "videos": list(pool.map(lambda v: video(v, folder), ui.get("videos") or [])), "sequences": list(pool.map(lambda s: sequence(s, folder), ui.get("sequences") or []))}


if __name__ == "__main__":
    at = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "results" / "T31" / "ui.json")
    out = read(json.loads(at.read_text(encoding="utf-8")), at.parent / "video")
    for v in out["videos"]:
        low = min((c["psnr_db"] for c in v["compared"]), default=None)
        print(f"{v['what']} {v['container']} {v['shape']} {v['codec']} ({v['codec_read']}): {v['frames']} of {v['asked_frames']} frames, {v['duration_s']} s, worst time {v['worst_time_error_s']:.2e} s, {v['width']} x {v['height']}, "
              f"{len(v['compared'])} compared, lowest {low} dB, each nearest to its own: {all(c['best_match'] for c in v['compared'])}")
    for s in out["sequences"]:
        print(s)
