"""SH-03 / SH-12: project file schema v1 (pydantic).

Top level, in this order (PLAN 8.12; the writer keeps schema order):
    schema_version  1
    project         name, created_utc, description
    settings        mode ("full" | "simple", amendment A3: remembered per project),
                    solver (per-module solver setting overrides, SET-03),
                    safety (SET-09 limits changed from PLAN 8.8, T14; only when set)
    modules         {module id: {"inputs": {...}}}: inputs only, SI, git-diffable
    results         {module id: ResultRecord}: cached results, kept apart from the design (SH-12)

A ResultRecord holds the input hash it was computed from (the stale graph compares it with the
current inputs; core/state.py), the hashes of the upstream modules it used, the values, warnings,
error, credibility records (HLP-07) and provenance (app and engine versions, settings, timestamps,
cache key). There is deliberately no "modified" timestamp: saving unchanged content must give
the same bytes (save -> open -> save byte-identical).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer

from .appinfo import utc_now
from .credibility import CredibilityRecord

SCHEMA_VERSION = 1


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectMeta(_M):
    name: str
    created_utc: str
    description: str = ""


class ProjectSettings(_M):
    mode: Literal["full", "simple"] = "full"
    solver: dict[str, Any] = Field(default_factory=dict)
    # SET-09 (T14): the safety-check limits changed from their PLAN 8.8 defaults, {check id: {field: value}}
    # (rocketstudio.recovery.limits). Written only when set, so every file saved before T14 stays byte-identical.
    safety: dict[str, dict[str, Any]] | None = None
    # T17 (RPT-06, CERT-01, UX-RP1): fly-day settings: the flight card's flyer fields and hand overrides, the certification
    # organisation, level and edited class limits, the report builder's choices. Not module inputs (they stale nothing) and
    # written only when set, so every file saved before T17 stays byte-identical.
    fly_day: dict[str, Any] | None = None
    # T23 (FLT-14, FLT-13): the Flight page's simulation table: its rows, what each gave when it was last run, and imported altimeter logs
    # (rocketstudio.flight.simtable). Not module inputs (they stale nothing) and written only when set, as the two above.
    simulations: dict[str, Any] | None = None
    # T24 (DES-14, DES-15, DES-16): the Designer's budgets, costs, build checklist, design log and recorded iterations (rocketstudio.design.build).
    # Not module inputs (they stale nothing) and written only when set, as the three above.
    build: dict[str, Any] | None = None
    # T23a (FLT-23, FLT-24): the rocket's logbook (flights of record with their kept predictions and photos, dated drag corrections;
    # rocketstudio.flight.logbook) and what the go/no-go page was set to (rocketstudio.flight.fieldday). As the four above.
    logbook: dict[str, Any] | None = None
    field_day: dict[str, Any] | None = None
    # T30a (FLT-25): the flight computer bench: its settings and the tests that were kept (rocketstudio.bench.settings). As the five above.
    bench: dict[str, Any] | None = None

    @model_serializer(mode="wrap")
    def _omit_unset(self, handler):
        d = handler(self)
        if d.get("safety") is None:
            d.pop("safety", None)
        if d.get("fly_day") is None:
            d.pop("fly_day", None)
        if d.get("simulations") is None:
            d.pop("simulations", None)
        if d.get("build") is None:
            d.pop("build", None)
        for k in ("logbook", "field_day", "bench"):
            if d.get(k) is None:
                d.pop(k, None)
        return d


class ModuleData(_M):
    inputs: dict[str, Any] = Field(default_factory=dict)


class ErrorInfo(_M):
    code: str
    message: str
    why: str = ""
    fix: str = ""
    field: str = ""


class AppRef(_M):
    name: str
    version: str


class CacheInfo(_M):
    hit: bool
    key: str
    run_id: int | None = None


class Provenance(_M):
    app: AppRef
    engines: dict[str, str]
    settings: dict[str, Any] = Field(default_factory=dict)
    started_utc: str
    finished_utc: str
    duration_s: float
    cache: CacheInfo


class ResultRecord(_M):
    status: Literal["solved", "failed"]
    input_hash: str                     # effective: own inputs + upstream effective hashes
    own_input_hash: str                 # this module's inputs only (for "inputs changed")
    upstream: dict[str, str] = Field(default_factory=dict)
    values: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: ErrorInfo | None = None
    credibility: list[CredibilityRecord] = Field(default_factory=list)
    provenance: Provenance


class Project(_M):
    schema_version: int = SCHEMA_VERSION
    project: ProjectMeta
    settings: ProjectSettings = Field(default_factory=ProjectSettings)
    modules: dict[str, ModuleData] = Field(default_factory=dict)
    results: dict[str, ResultRecord] = Field(default_factory=dict)


def new_project(name: str = "Untitled", created_utc: str | None = None, description: str = "") -> Project:
    """An empty schema-v1 project."""
    return Project(project=ProjectMeta(name=name, created_utc=created_utc or utc_now(),
                                       description=description))
