"""DES-01, DES-10 (T13): the design module's input model (pydantic), the schema check at every boundary that
takes a design (the pipeline, the sidecar routes, the CLI; ADR-013 decision 6).

modules.design.inputs is the design JSON of model.py plus, from T13:
  quick   DES-10 quick mode {enabled, mass_kg, diameter_m, cd}: the flight inputs as "mass + diameter + Cd only"
          (RPL-style). With quick mode on, stability is n/a and the live apogee flies that mass, the area of
          that diameter and a constant Cd with the motors of the active configuration.
The import report of an .ork file (warnings, counts, unresolved_motors) may ride along with the design; it is
kept as data and never read by a solver.

The rocket tree itself is checked by model.normalize_design (types, nesting, ranges, finite numbers), whose
DesignError becomes a pydantic ValidationError naming the component and the field.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from . import model

RENAME = {"schema_version": "schema"}


class AsGiven(BaseModel):
    """Writes only the fields that were given, under their stored names (ADR-013 decision 6). The project file and
    the stale hashes dump inputs through the module's input model (io.project_file, core.state); with this, a
    module that gains a model keeps every file written before it byte-identical (SH-03) and every stored result
    current, while the model still checks every field and supplies defaults to the solver."""

    @model_serializer(mode="wrap")
    def _given(self, handler):
        full = handler(self)
        given = self.model_fields_set
        return {RENAME.get(k, k): v for k, v in full.items() if k in given}


class QuickMode(AsGiven):
    """DES-10: "mass + diameter + Cd only" (stability shows n/a in quick mode)."""
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    mass_kg: float = Field(1.0, gt=0, le=1e5, description="lift-off mass without motors (kg)")
    diameter_m: float = Field(0.054, gt=0, le=5.0, description="reference diameter (m)")
    cd: float = Field(0.5, gt=0, le=5.0, description="drag coefficient, constant over Mach")


class DesignInputs(AsGiven):
    """DES-01: modules.design.inputs (SI, x from the nose tip, positive aft)."""
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    schema_version: Literal[1] = Field(1, alias="schema")
    rocket: dict[str, Any]
    configurations: list[dict[str, Any]] = Field(default_factory=list, max_length=64)
    source: dict[str, Any] = Field(default_factory=dict)
    quick: QuickMode | None = None
    warnings: list[str] | None = None
    counts: dict[str, int] | None = None
    unresolved_motors: list[str] | None = None

    @model_validator(mode="after")
    def _tree(self):
        try:
            model.normalize_design({"rocket": self.rocket, "configurations": self.configurations, "source": self.source})
        except model.DesignError as exc:
            where = exc.as_dict()["field"]
            raise ValueError(f"{exc.message}" + (f" (at {where})" if where else "") + (f"; {exc.fix}" if exc.fix else "")) from None
        return self

    def design(self) -> dict:
        """The design dict (normalized) the engine functions take, with quick mode."""
        d = model.normalize_design({"rocket": self.rocket, "configurations": self.configurations, "source": self.source})
        if self.quick is not None:
            d["quick"] = {k: getattr(self.quick, k) for k in QuickMode.model_fields}
        return d


def validate(raw: Any) -> dict:
    """The normalized design of `raw` (a dict), or a DesignError naming what is wrong (routes and CLI)."""
    from pydantic import ValidationError
    try:
        return DesignInputs.model_validate(raw).design()
    except ValidationError as exc:
        e = exc.errors()[0]
        loc = ".".join(str(x) for x in e.get("loc", ()))
        raise model.DesignError("BAD_DESIGN", str(e.get("msg", "invalid design")).removeprefix("Value error, "), "", loc) from None


def quick_of(design: dict) -> dict | None:
    q = design.get("quick")
    return q if isinstance(q, dict) and q.get("enabled") else None
