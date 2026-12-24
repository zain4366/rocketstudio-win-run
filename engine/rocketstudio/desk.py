"""A project open without a window (T25): what the command line's reports, a notebook and an AI agent's session work on.

The same session, preferences and solve pipeline as the app's, in this process, with no HTTP between (PLAN 9: the command line never goes
through the server). A desk holds its own copy of the project: nothing it does reaches the project open in the app.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


class Desk:
    """What the report builders and the page states read: .session, .prefs, .user_dir, .engines."""

    def __init__(self, text: str | None = None, name: str = "", user_dir: str | Path | None = None, prefs: Any = None):
        from .api.session import ProjectSession
        from .api.ui_routes import Prefs
        self.session = ProjectSession()
        self.user_dir = Path(user_dir) if user_dir else None
        self.prefs = prefs if prefs is not None else Prefs(self.user_dir)
        self.engines = None
        if text is not None:
            self.session.open_text(text, name)

    def solve(self, module: str = "all", use_cache: bool = False, force: bool = False, progress: Any = None) -> list[dict]:
        """Solve one module (what it stands on first) or, with "all", every module that needs it; the outcomes, a failure among them."""
        from .core import pipeline
        from .io import project_file
        proj = self.session.document_copy()
        if module == "all":
            outs = pipeline.solve_all(proj, store=None, use_cache=use_cache)
        else:
            self.session.check_solvable(module)
            outs = pipeline.solve(proj, module, store=None, use_cache=use_cache, force=force, ctx=progress)
        self.session.merge_solved(project_file.dumps(proj), [o.module for o in outs])
        return [o.as_dict() for o in outs]

    def report(self, kind: str, options: dict | None = None) -> dict:
        from . import reports
        return reports.build(kind, self, options or {})
