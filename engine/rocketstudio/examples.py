"""Example projects (SH-09, v0.1; HLP-03 tutorials) and the values their goldens hold (T18).

The five v0.1 examples live in examples/ (bundled as examples/ by the sidecar spec): index.json lists them (title, description,
difficulty, certification level, tutorial, the data that is not ours with its source and licence), each <id>.rocketstudio is a
project with inputs only (it solves when opened), and examples/goldens/<id>.json holds the solved values seeded once on the
laptop (QA-01 style: never edited by hand). `values(document)` is the one function that turns a solved project into the values a
golden holds, used by the engine stage, the sidecar route the page run reads and the owner's clean-install run alike.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from .core.appinfo import _bundle

# timing and counters that are not results (they differ between two identical solves)
NOT_RESULTS = re.compile(r"(^|\.)(run_s|seconds|elapsed_s|duration_s|wall_s|solve_s|started_utc|finished_utc|attempts)$")
MAX_LIST = 0          # lists are left out (series); every scalar of every module's values is kept


def examples_dir() -> Path:
    return _bundle() / "examples"


def index() -> dict:
    p = examples_dir() / "index.json"
    return json.loads(p.read_text(encoding="utf-8"))


def listing() -> list[dict]:
    out = []
    for x in index().get("examples") or []:
        out.append({k: x.get(k) for k in ("id", "title", "description", "difficulty", "level", "tutorial", "modules", "third_party",
                                          "motor", "picture")})
    return out


def text_of(eid: str) -> tuple[str, str]:
    """(file name, project text) of an example; KeyError when there is no such example."""
    x = next((e for e in index().get("examples") or [] if e.get("id") == eid), None)
    if x is None:
        raise KeyError(eid)
    p = examples_dir() / str(x["file"])
    return p.name, p.read_text(encoding="utf-8")


def golden(eid: str) -> dict | None:
    p = examples_dir() / "goldens" / f"{eid}.json"
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _flat(o: Any, path: str, out: dict[str, float]) -> None:
    if isinstance(o, dict):
        for k in sorted(o):
            _flat(o[k], f"{path}.{k}" if path else str(k), out)
    elif isinstance(o, bool) or o is None or isinstance(o, (list, tuple, str)):
        return
    elif isinstance(o, (int, float)):
        x = float(o)
        if math.isfinite(x) and not NOT_RESULTS.search(path):
            out[path] = x


def values(document: dict | str) -> dict[str, float]:
    """Every finite scalar of every solved module's values (series and texts left out, timings left out)."""
    d = json.loads(document) if isinstance(document, str) else document
    out: dict[str, float] = {}
    for mod in sorted((d.get("results") or {})):
        r = d["results"][mod] or {}
        if r.get("status") == "solved":
            _flat(r.get("values"), mod, out)
    return out


def sources(document: dict | str) -> dict[str, str]:
    """Where each solved module's data-source-dependent numbers came from: every ``source_kind`` text in the solved values
    (the solid motor's combustion properties: "cea", "table" or "screening", PRP-06). A golden records these so that it
    is known to come from the app's own path (T18 laptop run 1: the KNSB golden was seeded by an engine stage without the
    thermochemistry engine, from the embedded table, and the installed app, with NASA CEA, differed by 2.5 %)."""
    d = json.loads(document) if isinstance(document, str) else document
    out: dict[str, str] = {}

    def walk(o: Any, path: str) -> None:
        if isinstance(o, dict):
            for k in sorted(o):
                p = f"{path}.{k}" if path else str(k)
                if k == "source_kind" and isinstance(o[k], str):
                    out[p] = o[k]
                else:
                    walk(o[k], p)

    for mod in sorted((d.get("results") or {})):
        res = d["results"][mod] or {}
        if res.get("status") == "solved":
            walk(res.get("values"), mod)
    return out


def states(document: dict | str) -> dict[str, str]:
    """Solve state of every module that has inputs in the project (what "solved end to end" means for an example)."""
    d = json.loads(document) if isinstance(document, str) else document
    res = d.get("results") or {}
    return {m: (res.get(m) or {}).get("status") or "unsolved" for m in sorted(d.get("modules") or {})}
