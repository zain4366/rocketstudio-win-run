"""T31 (EXP-02): the design that a run belongs to, as one document: the inputs of every module and the settings that change results.

What is a record or the state of the screen is not in it: the logbook, the build log, the field day, the simulations table, the day of the flight and the mode. A design that comes back from the
history does not touch them (ADR-034 decisions 2 and 3).
"""

from __future__ import annotations

from typing import Any

from .canonical import ordered_json
from .modules import Registry

SETTINGS = ("solver", "safety")


def take(project: Any, registry: Registry | None = None) -> dict:
    reg = registry or Registry.default()
    order = sorted(project.modules, key=reg.sort_key)
    return {"schema_version": project.schema_version, "settings": {k: getattr(project.settings, k) for k in SETTINGS}, "modules": {m: project.modules[m].inputs for m in order}}


def text(design: dict) -> str:
    """The design's text: what is compared byte for byte."""
    return ordered_json(design)


def is_of(project: Any, created_utc: str | None, name: str | None) -> bool:
    """Whether a run was made in this project: the same time of creation and the same name. The examples share a time of creation, so the time alone does not tell; after a new name the page asks once more, which harms nothing."""
    return created_utc is not None and created_utc == project.project.created_utc and name == project.project.name
