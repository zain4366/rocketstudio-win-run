"""SH-03 / SH-12: read and write project files (PLAN 8.12).

Canonical form, written by `dumps`:
  * UTF-8, LF line endings, final newline, no BOM; 2-space indent; non-ASCII kept as UTF-8;
  * schema key order (the pydantic model order of core/schema.py; module inputs in the order of
    the module's input model when it has one and the inputs validate, otherwise as given);
  * `modules` and `results` ordered by the pipeline (core/modules.py), unknown ids last by name;
  * numbers by Python's float repr (shortest text that round-trips exactly); NaN/Infinity refused;
  * cached results in the separate top-level `results` block.
Save -> open -> save is byte-identical, and saving never fails because an input is invalid (the
inputs are then written as given). `save` writes a temporary file and replaces the target, so an
error never leaves a half-written project.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..core.modules import Registry
from ..core.schema import SCHEMA_VERSION, Project


class ProjectFileError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


def _ordered(d: dict, reg: Registry) -> dict:
    return {k: d[k] for k in sorted(d, key=reg.sort_key)}


def to_document(project: Project, registry: Registry | None = None) -> dict[str, Any]:
    """The project as plain JSON-able data in canonical order."""
    reg = registry or Registry.default()
    doc = project.model_dump(mode="python")
    mods = doc["modules"]
    for mid, md in mods.items():
        spec = reg.get(mid) if mid in reg else None
        if spec is not None and spec.input_model is not None:
            try:
                md["inputs"] = spec.input_model.model_validate(md["inputs"]).model_dump(mode="python")
            except ValidationError:
                pass                            # keep what the user typed; the solve reports it
    doc["modules"] = _ordered(mods, reg)
    doc["results"] = _ordered(doc["results"], reg)
    return doc


def dumps(project: Project, registry: Registry | None = None) -> str:
    try:
        return json.dumps(to_document(project, registry), indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    except ValueError as exc:
        raise ProjectFileError("NON_FINITE", "the project contains NaN or an infinite number",
                               why=str(exc), fix="replace the value with a finite number") from None


def _no_dupes(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ProjectFileError("BAD_JSON", f"duplicate key '{k}' in the project file")
        d[k] = v
    return d


def _no_constant(name):
    raise ProjectFileError("BAD_JSON", f"'{name}' is not allowed in a project file (JSON has no NaN/Infinity)")


def loads(text: str) -> Project:
    try:
        doc = json.loads(text, object_pairs_hook=_no_dupes, parse_constant=_no_constant)
    except ProjectFileError:
        raise
    except ValueError as exc:
        raise ProjectFileError("BAD_JSON", "the file is not valid JSON", why=str(exc),
                               fix="restore it from a backup or version control") from None
    if not isinstance(doc, dict):
        raise ProjectFileError("BAD_SCHEMA", "a project file must contain a JSON object")
    if "schema_version" not in doc:
        raise ProjectFileError("NO_SCHEMA_VERSION", "the file has no schema_version; it is not a project file")
    sv = doc["schema_version"]
    if not isinstance(sv, int) or isinstance(sv, bool) or sv < 1:
        raise ProjectFileError("BAD_SCHEMA", f"schema_version must be a positive integer, got {sv!r}")
    if sv > SCHEMA_VERSION:
        raise ProjectFileError("NEWER_SCHEMA", f"the file uses schema {sv}; this version reads {SCHEMA_VERSION}",
                               fix="open it with a newer version of the app")
    try:
        return Project.model_validate(doc)
    except ValidationError as exc:
        e = exc.errors()[0]
        loc = ".".join(str(x) for x in e.get("loc", ()))
        raise ProjectFileError("BAD_SCHEMA", f"{loc}: {e.get('msg')}", why=f"{exc.error_count()} problem(s)",
                               field=loc) from None


def load(path: str | Path) -> Project:
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise ProjectFileError("CANNOT_READ", f"cannot read {p}", why=str(exc)) from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ProjectFileError("BAD_ENCODING", "the project file is not UTF-8", why=str(exc)) from None
    return loads(text)


def save(project: Project, path: str | Path, registry: Registry | None = None) -> Path:
    """Write the canonical text atomically (temporary file + replace)."""
    p = Path(path)
    text = dumps(project, registry)                       # errors here leave nothing behind
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return p
