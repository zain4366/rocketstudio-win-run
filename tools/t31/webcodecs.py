"""RQ18: does the installed app's own web view write MP4 (H.264) and WebM here? `read(ui, videos)` puts together what the page run was told by the web view and what PyAV then found in the files it saved
(verify_T31 F4). Called by `run_T31.py webcodecs`; a run in another browser does not answer the question, and verify_T31 refuses its source."""

from __future__ import annotations


def read(ui: dict, videos: dict) -> dict:
    """{webview2, encoders: [{container, codec, encodes, frames, asked_frames, fps}]}: one row per video that the page made. `frames` were decoded from the file, not counted by the page."""
    seconds = {(v["what"], v["container"]): v.get("seconds_taken") for v in ui.get("videos") or []}
    rows = []
    for v in videos.get("videos") or []:
        s = seconds.get((v["what"], v["container"]))
        rows.append({"what": v["what"], "container": v["container"], "codec": v["codec"], "read_as": v["codec_read"], "encodes": v["frames"] > 0, "frames": v["frames"], "asked_frames": v["asked_frames"],
                     "size": [v["width"], v["height"]], "fps": round(v["asked_frames"] / s, 1) if s else None})
    return {"webview2": ui.get("webview"), "told": ui.get("encoders"), "encoders": rows}
