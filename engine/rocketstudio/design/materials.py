"""DES-04 (T13): the materials list the Rocket Designer's Material tab offers (data/materials.json, every record
with its source; built by tools/t11/make_materials.py). Read through core.appinfo.data_dir(), so the installed
sidecar finds the bundled copy (ADR-011 decision 8; verify_T13 B1)."""

from __future__ import annotations

import functools
import json
from typing import Any


@functools.lru_cache(maxsize=1)
def records() -> tuple[dict[str, Any], ...]:
    from ..core.appinfo import data_dir
    d = json.loads((data_dir() / "materials.json").read_text(encoding="utf-8"))
    return tuple(r for r in d.get("records") or [] if isinstance(r, dict) and r.get("name") and r.get("type") in ("bulk", "surface", "line"))


def by_name(name: str) -> dict[str, Any]:
    """The material record called `name` as a component stores it {name, type, density, source}."""
    for r in records():
        if r["name"] == name:
            return {"name": r["name"], "type": r["type"], "density": float(r["density"]), "source": r.get("source", "")}
    raise KeyError(name)


def search(text: str = "", kind: str | None = None, limit: int = 400) -> list[dict[str, Any]]:
    t = (text or "").strip().lower()
    out = [r for r in records() if (kind is None or r["type"] == kind) and (not t or t in r["name"].lower())]
    return [{"name": r["name"], "type": r["type"], "density": r["density"], "group": r.get("group", ""), "source": r.get("source", "")}
            for r in out[:limit]]
