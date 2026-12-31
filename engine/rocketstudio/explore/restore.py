"""T31 (EXP-02; ADR-034 decisions 3 to 5): a stored design back into the open project, with the results that the history still has for it.

The design comes back as one step to undo, its text byte for byte the stored one. A run from before T31 has no whole design: only its own module's inputs can come back. What the history has no result
for stays unsolved or stale; nothing is solved here.
"""

from __future__ import annotations

from typing import Any

from ..core import pipeline, snapshot, state
from ..core.modules import Registry
from ..io import project_file
from . import columns


class RestoreError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", status: int = 409):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status


def stored(store: Any, run_id: int) -> tuple[dict | None, str | None]:
    """The design of a run and the key of its project, or (None, None) for a run from before T31."""
    kept = store.design_of(run_id)
    return (store.design(kept[0]), kept[1]) if kept else (None, None)


def _readable(design: dict, name: str, created: str = "") -> Any:
    try:
        return project_file.loads(columns.document(design, name, created))
    except project_file.ProjectFileError as exc:
        raise RestoreError(exc.code, exc.message, getattr(exc, "why", ""), getattr(exc, "fix", ""), status=422) from None


def _with_results(project: Any, store: Any, before: dict) -> dict:
    """The results that fit the project's inputs: those it had and those of the history. A result of before that no longer fits stays where the history has none: the page shows it as out of date."""
    reg = Registry.default()
    project.results = {m: r for m, r in before.items() if m in project.modules}
    pipeline.bring_back(project, store, reg)
    return dict(project.results)


def put_back(session: Any, store: Any, run_id: int, into: str = "project") -> dict:
    """into: "project" (the open one, one undo step) or "new" (a new, unsaved project named after the run's)."""
    try:
        run = next(iter(store.list_ids([run_id])))
    except StopIteration:
        raise RestoreError("NO_RUN", f"the history has no run {run_id}", "it may have been deleted", field="run_id", status=404) from None
    design, key = stored(store, run_id)
    if into == "new":
        if design is None:
            raise RestoreError("NO_DESIGN", "this run was made before designs were kept with runs", "the history holds only its own module's inputs", "put them into the open project instead", "into")
        fresh = _readable(design, run["project_name"] or "Untitled")
        fresh.results = _with_results(fresh, store, {})
        session.open_text(project_file.dumps(fresh))
        return {"into": "new", "changed": True, "whole": True, "module": run["module"], "states": session.status()["modules"]}
    now = session.document_copy()
    revision = session.revision
    whole = design is not None
    if design is None:                                                    # only this module's inputs, the rest of the open design as it is
        inputs = store.get(run_id)["inputs"]["inputs"]
        design = snapshot.take(now)
        design["modules"] = {**design["modules"], run["module"]: inputs}
    project = _readable(design, now.project.name, now.project.created_utc)
    was = {m: v for m, v in state.statuses(now).items() if v == "solved"}
    results = _with_results(project, store, dict(now.results))
    changed = session.put_design(snapshot.take(project), results, expect=revision)
    after = state.statuses(project)
    return {"into": "project", "changed": changed, "whole": whole, "module": run["module"], "brought_back": sorted(m for m, v in after.items() if v == "solved" and (m not in was or results.get(m) is not now.results.get(m))),
            "to_solve": sorted(m for m, v in after.items() if v in ("unsolved", "stale") and m in Registry.default() and Registry.default().get(m).solver is not None), "same_project": key is not None and key == now.project.created_utc}
