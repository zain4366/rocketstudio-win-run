"""Offline help content (HLP-01, HLP-02, HLP-05, UX-HE1 core; T17): methods pages, glossary, bibliography, About.

Read from the bundled data/help/*.json (no network, no file outside the app). Every equation and every Show calculation names
references that the bibliography resolves to a source with chapter or section (HLP-05).
"""

from __future__ import annotations

import functools
import json
from pathlib import Path


def _dir() -> Path:
    from ..core.appinfo import data_dir
    d = data_dir() / "help"
    return d if d.is_dir() else Path(__file__).resolve().parents[3] / "data" / "help"


@functools.lru_cache(maxsize=None)
def _load(name: str) -> dict:
    return json.loads((_dir() / name).read_text(encoding="utf-8"))


def bibliography() -> dict[str, dict]:
    return dict(_load("references.json")["references"])


def ref_text(rid: str) -> str:
    r = bibliography().get(rid) or {}
    s = f"{r.get('source', rid)}, {r.get('section', '')}".strip(", ")
    return s + (f", p. {r['page']}" if r.get("page") else "")


def methods_pages() -> list[dict]:
    return list(_load("methods.json")["pages"])


def glossary() -> list[dict]:
    return sorted(_load("glossary.json")["terms"], key=lambda t: t["term"].lower())


def about() -> dict:
    from ..core.appinfo import app_ref
    d = dict(_load("about.json"))
    d["app"] = app_ref()
    return d


def calculations() -> list[dict]:
    """Every Show calculation the app can open (rocketstudio.help.calc), with its references."""
    from .calc import CALCS
    return [{"id": k, "title": v["title"], "refs": list(v["refs"])} for k, v in CALCS.items()]


def index() -> dict:
    """The help's table of contents and its search index (titles, glossary terms, methods text)."""
    pages = [{"id": f"methods/{p['module']}", "title": p["title"], "module": p["module"], "covers": p.get("covers") or []} for p in methods_pages()]
    words = []
    for p in methods_pages():
        txt = " ".join(str(b.get("text") or b.get("where") or "") for b in p["blocks"])
        words.append({"id": f"methods/{p['module']}", "title": p["title"], "text": txt})
    for t in glossary():
        words.append({"id": f"glossary/{t['term']}", "title": t["term"], "text": f"{t.get('name', '')} {t.get('text', '')}"})
    for g in _load("guide.json")["pages"]:                                         # T32: the guides, found by any word in them
        title = next((p["title"] for p in _load("search.json")["pages"] if p["id"] == g["page"]), g["page"])
        words.append({"id": f"guide/{g['page']}", "title": f"Guide: {title}", "text": " ".join([g["what"], *g["steps"], *g["tabs"], *g["tabs"].values(), g["read"], g["limits"]])})
    return {"methods": pages, "glossary_terms": len(glossary()), "references": len(bibliography()), "search": words}
