"""About: licences and attributions (HLP-04; T18). Every distribution of the built sidecar, every vendored UI package, every font,
every bundled data set and every Rust crate linked into the shell, each with its full licence text, read from the licences folder
the installer ships (tools/packaging/collect_licences.py and collect_crate_licences.py write it; licences_index.json lists it).

Where the folder is: ROCKETSTUDIO_LICENSES_DIR; in the installed app <install>/licenses (the sidecar runs from <install>/sidecar);
in development build/T2/licenses (made by tools\\run_T2.ps1 -Stage sidecar). Nothing is fetched from anywhere.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from ..core.appinfo import REPO, app_ref

TEXT_MAX = 400_000          # a single text larger than this is cut (none is; a guard against a stray binary)


def licences_dir() -> Path:
    env = os.environ.get("ROCKETSTUDIO_LICENSES_DIR")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent.parent / "licenses"
    return REPO / "build" / "T2" / "licenses"


def _read(base: Path, rel: str) -> str:
    p = (base / rel).resolve()
    try:
        p.relative_to(base.resolve())
    except ValueError:
        return ""
    try:
        return p.read_text(encoding="utf-8", errors="replace")[:TEXT_MAX]
    except OSError:
        return ""


def entries() -> list[dict]:
    base = licences_dir()
    try:
        idx = json.loads((base / "licences_index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for e in idx.get("entries") or []:
        files = [f for f in e.get("files") or []]
        texts = [{"file": f, "text": _read(base, f)} for f in files]
        texts = [t for t in texts if t["text"].strip()]
        extra = [{"file": f, "text": _read(base, f)} for f in e.get("extra_files") or []]
        main = max(texts, key=lambda t: len(t["text"])) if texts else {"file": "", "text": ""}
        out.append({"name": e.get("name"), "version": e.get("version"), "kind": e.get("kind"), "licence": e.get("licence"),
                    "family": e.get("family") or "", "use": e.get("use") or "", "text_file": main["file"], "text": main["text"],
                    "extra_texts": [t for t in texts if t is not main] + [t for t in extra if t["text"].strip()],
                    "notices": [{"file": f, "text": _read(base, f)} for f in e.get("notices") or []],
                    "source_offer": e.get("source_offer") or "", "source_dir": e.get("source_dir") or ""})
    order = {"python": 0, "ui": 1, "font": 2, "data": 3, "rust": 4}
    return sorted(out, key=lambda x: (order.get(x["kind"], 9), str(x["name"]).lower()))


def own_licence() -> dict:
    base = licences_dir()
    text = _read(base, "LICENSE") or ((REPO / "LICENSE").read_text(encoding="utf-8") if (REPO / "LICENSE").is_file() else "")
    notice = _read(base, "NOTICE.md") or ((REPO / "NOTICE.md").read_text(encoding="utf-8") if (REPO / "NOTICE.md").is_file() else "")
    return {"text": text, "notice": notice}


def about() -> dict:
    from . import content
    a = content.about()
    es = entries()
    counts: dict[str, int] = {}
    for e in es:
        counts[e["kind"]] = counts.get(e["kind"], 0) + 1
    return {"app": app_ref(), "offline": a.get("offline"), "exceptions_intro": a.get("exceptions_intro"), "block_tip": a.get("block_tip"),
            "network_exceptions": a.get("network_exceptions"), "own": own_licence(), "entries": es, "counts": counts,
            "folder": str(licences_dir()), "folder_found": licences_dir().is_dir()}


def summary() -> dict:
    """About without the texts (the page lists entries and fetches a text when one is opened)."""
    a = about()
    a["entries"] = [{k: v for k, v in e.items() if k not in ("text", "extra_texts", "notices")} | {"chars": len(e["text"]),
                     "extra": [t["file"] for t in e["extra_texts"]], "notice_files": [n["file"] for n in e["notices"]]} for e in a["entries"]]
    a["own"] = {"chars": len(a["own"]["text"])}
    return a


def entry(name: str) -> dict | None:
    return next((e for e in entries() if str(e["name"]).lower() == str(name).lower()), None)
