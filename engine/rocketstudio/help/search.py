"""One search index (A16, SH-07, UX-SE1; T25): the command palette (Ctrl+K) and the search box of Settings ask the same question here.

Seven kinds of thing: actions, pages (with their tabs), settings, the parts of the open rocket, glossary terms, the features by their ID or
name, and the guide of each page. An entry says where it leads ("go"); the page does the going. `find` ranks: the start of the title before the start of a word in it,
before the words it is also known by, before letters somewhere inside; every word typed must be found.
"""

from __future__ import annotations

import re
from typing import Any

from . import content

KINDS = ("action", "page", "setting", "component", "term", "feature", "guide")
ORDER = {k: i for i, k in enumerate(KINDS)}


def _parts(session: Any) -> list[dict]:
    from ..design import model
    try:
        rocket = (session.inputs_of("design") or {}).get("rocket") if session is not None else None
        return [c for c, _ in model.walk(rocket)] if rocket else []
    except Exception:  # noqa: BLE001 - a rocket that cannot be read has no parts to find
        return []


def index(session: Any = None) -> list[dict]:
    """[{kind, id, title, hint, words, go}]."""
    d = content._load("search.json")
    out = [{"kind": "action", "id": a["id"], "title": a["title"], "hint": a["keys"], "words": a["words"], "go": {"action": a["id"]}} for a in d["actions"]]
    titles = {p["id"]: p["title"] for p in d["pages"]}
    for p in d["pages"]:
        out.append({"kind": "page", "id": p["id"], "title": p["title"], "hint": "Page", "words": p["words"], "go": {"page": p["id"]}})
        out += [{"kind": "page", "id": f"{p['id']}/{t}", "title": t, "hint": p["title"], "words": p["title"], "go": {"page": p["id"], "tab": t}} for t in p["tabs"]]
    out += [{"kind": "setting", "id": s["id"], "title": s["title"], "hint": f"Settings, {s['section']}", "words": f"{s['words']} {s['section']}", "go": {"page": "settings", "tab": s["section"], "setting": s["id"]}}
            for s in d["settings"]]
    for c in _parts(session):
        kind = c["type"].replace("_", " ")
        out.append({"kind": "component", "id": c["id"], "title": c["name"], "hint": kind.capitalize(), "words": f"{kind} part component", "go": {"page": "designer", "tab": "Side view", "component": c["id"]}})
    out += [{"kind": "term", "id": t["term"], "title": t["term"], "hint": t.get("name") or "Glossary", "words": f"{t.get('name') or ''} glossary meaning", "go": {"page": "help", "tab": "Glossary", "term": t["term"]}}
            for t in content.glossary()]
    out += [{"kind": "feature", "id": f["id"], "title": f["title"], "hint": f["id"], "words": f"{f['id']} {titles.get(f['page'], '')} {f.get('words', '')}", "go": {"page": f["page"], **({"tab": f["tab"]} if f.get("tab") else {})}}
            for f in d["features"]]
    out += [{"kind": "guide", "id": f"guide/{g['page']}", "title": f"Guide: {titles[g['page']]}", "hint": "Help", "words": f"{titles[g['page']]} guide help how to use {' '.join(g['tabs'])}", "go": {"guide": g["page"]}}
            for g in content._load("guide.json")["pages"] if g["page"] in titles]                                        # T32 (HLP-01)
    return out


def _fold(s: str) -> str:
    return s.lower().replace("*", "").replace("colour", "color").replace("centre", "center")


def _score(word: str, title: str, words: str) -> int | None:
    """Smaller is better; None: not there."""
    if title.startswith(word):
        return 0
    if re.search(rf"(?:^|[^a-z0-9]){re.escape(word)}", title):
        return 1
    if re.search(rf"(?:^|[^a-z0-9]){re.escape(word)}", words):
        return 3
    if len(word) > 2 and word in title:
        return 4
    return 6 if len(word) > 3 and word in words else None


def find(q: str, session: Any = None, kinds: tuple[str, ...] | None = None, limit: int = 40, entries: list[dict] | None = None) -> list[dict]:
    """The best matches; with nothing typed, the actions and the pages in their order."""
    all_ = [e for e in (entries if entries is not None else index(session)) if kinds is None or e["kind"] in kinds]
    full = _fold(" ".join(str(q).split()))[:100]
    if not full:
        return [e for e in all_ if kinds is not None or e["kind"] == "action" or (e["kind"] == "page" and "tab" not in e["go"])][:limit]
    ranked = []
    for i, e in enumerate(all_):
        title, words = _fold(e["title"]), _fold(f"{e['words']} {e['hint']}")
        if e["kind"] in ("feature", "term") and _fold(e["id"]) == full or title == full:
            ranked.append(((-10, ORDER[e["kind"]], i), e))
            continue
        s = [_score(w, title, words) for w in full.split()]
        if None in s:
            continue
        whole = 0 if title.startswith(full) else 1 if full in title else 2
        ranked.append(((sum(s) + whole, ORDER[e["kind"]], len(title), i), e))
    ranked.sort(key=lambda x: x[0])
    return [e for _, e in ranked[:limit]]
