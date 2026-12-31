"""The user guide of every page (HLP-01), the words F1 shows for a field (UX-HE1), the tour and "Evaluate in 15 minutes" (SH-11); T32, ADR-036.

All of it is text in data/help (guide.json, fields.json, evaluate.json): no network, no file outside the app. The numbers that the evaluation
promises are checked against the solved example (tools/t32/parts.py); this module only adds what the page needs to tell that a step is done.
"""

from __future__ import annotations

import functools
import json
import re
from typing import Any

from .. import examples
from .content import _load

ANSWERS = ("tour", "evaluate", "no")                  # what the user did with the offer on Home
STEP = re.compile(r"[a-z_]{1,30}")
MAX_STEPS = 40


def pages() -> list[dict]:
    return list(_load("guide.json")["pages"])


def index() -> dict:
    """Each page's guide in one line; the text itself comes with guide()."""
    return {"pages": [{"page": p["page"], "what": p["what"], "tabs": list(p.get("tabs") or {}), "methods": p.get("methods") or [], "tutorials": p.get("tutorials") or []} for p in pages()]}


def guide(page: str) -> dict | None:
    from .content import methods_pages
    g = next((p for p in pages() if p["page"] == page), None)
    if g is None:
        return None
    titles, tut = {m["module"]: m["title"] for m in methods_pages()}, {t["id"]: t["title"] for t in _load("tutorials.json")["tutorials"]}
    return {**g, "methods": [{"module": m, "title": titles[m]} for m in g.get("methods") or []], "tutorials": [{"id": t, "title": tut[t]} for t in g.get("tutorials") or []]}


def fields() -> dict:
    return _load("fields.json")


@functools.lru_cache(maxsize=1)
def evaluate() -> dict:
    """The steps of the tour and of the evaluation, with the names of the example's fins and motor that its steps look for."""
    d = _load("evaluate.json")
    entry = next(e for e in examples.index()["examples"] if e["id"] == d["example"])
    mods = json.loads(examples.text_of(d["example"])[1])["modules"]

    def fins(c: dict) -> dict | None:
        return c if c.get("type") == "trapezoid_fins" else next((f for x in c.get("children") or [] if (f := fins(x))), None)
    f = fins(mods["design"]["inputs"]["rocket"]) or {}
    return {"tour": d["tour"], "evaluate": [{k: v for k, v in s.items() if k != "numbers"} for s in d["evaluate"]], "example": d["example"], "example_title": entry["title"],
            "fins": {"id": f.get("id"), "span_m": f.get("span_m")}, "motor": {"key": next(iter(mods["motor_library"]["inputs"]["motors"]))}}


def tour_ok(v: Any) -> bool:
    """The preference `tour`: what the user answered, which steps of the evaluation are done, whether its strip is open."""
    if not isinstance(v, dict) or set(v) - {"answer", "done", "open"}:
        return False
    done = v.get("done", [])
    return (v.get("answer") in (None, *ANSWERS) and isinstance(v.get("open", False), bool) and isinstance(done, list) and len(done) <= MAX_STEPS
            and all(isinstance(x, str) and STEP.fullmatch(x) for x in done) and len(set(done)) == len(done))
