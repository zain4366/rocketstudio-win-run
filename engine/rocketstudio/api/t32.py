"""T32 routes (HLP-01, SH-11, UX-HE1), read-only:

  GET  /v1/help/guide               {pages: [{page, what, tabs, methods, tutorials}]}
  GET  /v1/help/guide?page=flight   the guide of one page; an unknown page is refused
  GET  /v1/help/fields              the dictionary behind F1 for fields without a text of their own
  GET  /v1/help/evaluate            the steps of the first-run tour and of "Evaluate in 15 minutes"

The answers to the tour are the preference `tour` (GET/PUT /v1/prefs, checked by help.guide.tour_ok).
"""

from __future__ import annotations

from typing import Any

ROUTES = ("/v1/help/guide", "/v1/help/fields", "/v1/help/evaluate")


def handle(handler: Any, method: str, path: str, q: dict) -> None:
    from ..help import guide as G
    if method != "GET":
        handler._err(405, "METHOD", f"use GET on {path}")
    elif path == "/v1/help/evaluate":
        handler._json(200, G.evaluate())
    elif path == "/v1/help/fields":
        handler._json(200, G.fields())
    elif not (page := (q.get("page") or [""])[0]):
        handler._json(200, G.index())
    elif (g := G.guide(page)) is None:
        handler._err(404, "NO_GUIDE", f"no guide for the page {page[:40]!r}")
    else:
        handler._json(200, g)
