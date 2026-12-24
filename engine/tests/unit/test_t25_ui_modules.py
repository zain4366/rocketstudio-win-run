"""UI-01 (T25): every name that a page's script takes from another one is there. A missing name leaves the page empty, and only when it is opened:
the hidden gallery page lost its palette that way."""

from __future__ import annotations

import re
from pathlib import Path

JS = Path(__file__).resolve().parents[3] / "app" / "ui" / "shell" / "js"
FROM = re.compile(r"""^\s*(?:import|export)\s+(?:[\w$]+\s*,\s*)?\{([^}]*)\}\s*from\s*["'](\.[^"']+)["']""", re.M)
WHOLE = re.compile(r"""(?:^\s*import\s+(?:\*\s+as\s+[\w$]+\s+from\s+)?|\bimport\()["'](\.[^"']+)["']""", re.M)
LISTED = re.compile(r"^\s*export\s*\{([^}]*)\}", re.M)
MADE = re.compile(r"^\s*export\s+(?:default\s+)?(?:async\s+)?(?:function\s*\*?|const|let|var|class)\s+([\w$]+)", re.M)


def names(block: str, side: int) -> list[str]:
    """`a, b as c`: the names before (0) or after (-1) `as`."""
    rows = re.sub(r"//.*|/\*.*?\*/", "", block).split(",")
    return [re.split(r"\s+as\s+", r.strip())[side] for r in rows if r.strip()]


def test_every_imported_name_is_exported():
    files = sorted(JS.rglob("*.js"))
    text = {f.resolve(): f.read_text(encoding="utf-8") for f in [*files, JS.parent / "vendor" / "lucide" / "icons.js"]}
    exports = {f: set(MADE.findall(t)) | {n for b in LISTED.findall(t) for n in names(b, -1)} for f, t in text.items()}
    lost, seen = [], 0
    for f, t in text.items():
        for block, rel in FROM.findall(t):
            to = (f.parent / rel).resolve()
            seen += 1
            have = exports.get(to)
            lost += [f"{f.name}: {rel}"] if have is None else [f"{f.name}: {n} of {rel}" for n in names(block, 0) if n not in have]
        lost += [f"{f.name}: {rel}" for rel in WHOLE.findall(t) if not (f.parent / rel).resolve().is_file()]
    assert lost == []
    assert len(files) > 60 and seen > 300
