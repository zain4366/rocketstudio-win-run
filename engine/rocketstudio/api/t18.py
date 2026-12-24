"""Sidecar side of T18 (v0.1 hardening): examples (SH-09), recent projects (HOME-02 / UX-H4 minimal), the validation page and
tutorials (HLP-03), About with every licence (HLP-04), and the keyboard-walkthrough recorder (T18 check W1).

Routes (errors {code, message, why, fix, field}):
  GET  /v1/examples                 the v0.1 examples (title, description, difficulty, level, tutorial, data that is not ours)
  POST /v1/examples/open {id}       open an example as a new, unsaved project (inputs only: it solves when you press Solve)
  GET  /v1/examples/values          the open project's solved values (what a golden holds), their data sources and each module's state
  GET  /v1/recent                   recent projects (path, name, time), newest first, files that still exist
  POST /v1/recent/open {path}       open one of them (a path not in the list is refused)
  GET  /v1/help/validation          the validation page model (rocketstudio.help.validation)
  GET  /v1/help/tutorials           the tutorials (data/help/tutorials.json)
  GET  /v1/help/licences            About: every licence entry without its text; ?name=<entry> gives one entry with its texts
  POST /v1/walkthrough/report       the in-app walkthrough recorder's record, written to ROCKETSTUDIO_WALKTHROUGH (only when the
                                    app was started with it: the owner's script and the page run's recorder)
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .ui_routes import RouteError

RECENT_MAX = 10


def _examples() -> dict:
    from .. import examples
    try:
        return {"examples": examples.listing()}
    except (OSError, ValueError) as exc:
        raise RouteError("NO_EXAMPLES", "the examples are not readable", str(exc), "reinstall the app", status=500) from None


def _open_example(sc: Any, body: dict) -> dict:
    from .. import examples
    eid = str(body.get("id") or "")
    try:
        name, text = examples.text_of(eid)
    except KeyError:
        raise RouteError("NO_EXAMPLE", f"no example {eid[:40]!r}", field="id", status=404) from None
    st = sc.session.open_text(text, name)
    st["example"] = eid
    return st


def _values(sc: Any) -> dict:
    from .. import examples
    doc = json.loads(sc.session.document())
    st = sc.session.status().get("modules") or {}
    states = {m: (st.get(m) or {}).get("status") or "unsolved" for m in sorted(doc.get("modules") or {})}
    return {"values": examples.values(doc), "sources": examples.sources(doc), "states": states,
            "name": (doc.get("project") or {}).get("name")}


# ----------------------------------------------------------------------------- recent projects

def remember(sc: Any, path: str | None, name: str | None) -> None:
    """Put a project file at the top of the recent list (after an open from a path or a save to a path)."""
    if not path:
        return
    p = str(Path(path).resolve())
    lst = [r for r in (sc.prefs.get().get("recent") or []) if isinstance(r, dict) and r.get("path") != p]
    lst.insert(0, {"path": p, "name": str(name or Path(p).stem)[:200], "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    try:
        sc.prefs.update({"recent": lst[:RECENT_MAX]})
    except Exception:  # noqa: BLE001 - the recent list is a convenience; never fail an open or a save on it
        pass


def recent(sc: Any) -> dict:
    out = []
    for r in sc.prefs.get().get("recent") or []:
        if isinstance(r, dict) and r.get("path"):
            out.append(dict(r, exists=Path(r["path"]).is_file()))
    return {"recent": out}


def _open_recent(sc: Any, body: dict) -> dict:
    path = str(body.get("path") or "")
    known = {r.get("path") for r in sc.prefs.get().get("recent") or [] if isinstance(r, dict)}
    if path not in known:
        raise RouteError("NOT_RECENT", "that file is not in the recent list", fix="open it with Open…", field="path", status=404)
    st = sc.session.open_path(path)
    remember(sc, path, st.get("name"))
    return st


# ----------------------------------------------------------------------------- help: validation, tutorials, licences

def _validation(sc: Any) -> dict:
    from ..help import validation
    return validation.page()


def _tutorials(sc: Any) -> dict:
    from ..core.appinfo import data_dir
    p = data_dir() / "help" / "tutorials.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RouteError("NO_TUTORIALS", "the tutorials are not readable", str(exc), status=500) from None


def _licences(sc: Any, q: dict) -> dict:
    from ..help import licences
    name = (q.get("name") or [""])[0]
    if name:
        e = licences.entry(name)
        if e is None:
            raise RouteError("NOT_FOUND", f"no licence entry {name[:60]!r}", field="name", status=404)
        return e
    if (q.get("full") or [""])[0] == "1":
        return licences.about()
    return licences.summary()


# ----------------------------------------------------------------------------- walkthrough recorder

def _walkthrough(sc: Any, body: dict) -> dict:
    target = os.environ.get("ROCKETSTUDIO_WALKTHROUGH")
    if not target:
        raise RouteError("NOT_RECORDING", "this app was not started to record a walkthrough", status=409)
    rec = {k: body.get(k) for k in ("pointer_events", "key_events", "steps_done", "events", "pages", "pdf", "pdf_path", "started_ms",
                                    "ended_ms", "pointer_detail")}
    p = Path(target)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    return {"written": str(p)}


GET = {"/v1/examples": lambda sc, q: _examples(), "/v1/examples/values": lambda sc, q: _values(sc), "/v1/recent": lambda sc, q: recent(sc),
       "/v1/help/validation": lambda sc, q: _validation(sc), "/v1/help/tutorials": lambda sc, q: _tutorials(sc),
       "/v1/help/licences": _licences}
POST = {"/v1/examples/open": _open_example, "/v1/recent/open": _open_recent, "/v1/walkthrough/report": _walkthrough}
PATHS = set(GET) | set(POST)


def handle(handler: Any, method: str, path: str, q: dict) -> bool:
    if path not in PATHS:
        return False
    sc = handler.sc
    if method == "GET" and path in GET:
        handler._json(200, GET[path](sc, q))
        return True
    if method == "POST" and path in POST:
        handler._json(200, POST[path](sc, handler._body()))
        return True
    handler._err(405, "METHOD", f"{method} not allowed on {path}")
    return True
