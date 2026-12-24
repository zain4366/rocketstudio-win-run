"""Custom reactant library (PRP-05, RQ3): data/propellants/ingredients.json -> CEA reactants.

A propellant component is named either by a NASA CEA database species (for example
"RP-1", "O2(L)", "KNO3(a)") or by an ingredient id from ingredients.json (for example
"HTPB", "sorbitol"), or given inline as a dict with formula and enthalpy.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

# IUPAC 2013 conventional atomic weights (g/mol), only used to convert a kJ/kg enthalpy
# to kJ/mol before handing it to CEA (CEA recomputes the formula weight itself).
ATOMIC_WEIGHT = {
    "H": 1.008, "C": 12.011, "N": 14.007, "O": 15.999, "K": 39.0983,
    "Al": 26.9815385, "AL": 26.9815385, "Cl": 35.45, "CL": 35.45, "S": 32.06,
    "F": 18.998403163, "Li": 6.94, "LI": 6.94, "Na": 22.98976928, "Mg": 24.305,
    "Be": 9.0121831, "BE": 9.0121831,
}

CUSTOM_PREFIX = "RS-"   # custom reactant names must never collide with CEA database names
T_MATCH_K = 0.01        # requested temperature must equal the stored T_K within this


class IngredientError(ValueError):
    """Raised for unknown, unresolved or misused ingredients."""


def data_dir() -> Path:
    """Folder holding data/ (repo root in development; overridable for the frozen sidecar)."""
    env = os.environ.get("ROCKETSTUDIO_DATA")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3] / "data"


@dataclass(frozen=True)
class CustomReactant:
    """A reactant defined by formula + enthalpy, independent of the CEA database."""

    name: str                       # CEA-facing name, always CUSTOM_PREFIX + id
    formula: tuple[tuple[str, float], ...]
    h_kJ_per_mol: float             # enthalpy of one formula unit at T_K
    T_K: float
    source: str

    @property
    def formula_dict(self) -> dict[str, float]:
        return dict(self.formula)

    def formula_weight(self) -> float:
        try:
            return sum(n * ATOMIC_WEIGHT[e] for e, n in self.formula)
        except KeyError as exc:
            raise IngredientError(f"no atomic weight for element {exc} in {self.name}") from None


def formula_weight(formula: Mapping[str, float]) -> float:
    return sum(float(n) * ATOMIC_WEIGHT[e] for e, n in formula.items())


@lru_cache(maxsize=None)
def _load(path: str) -> dict[str, dict[str, Any]]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for rec in doc["ingredients"]:
        if rec["id"] in out:
            raise IngredientError(f"duplicate ingredient id {rec['id']}")
        out[rec["id"]] = rec
    return out


def library(path: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """All ingredient records keyed by id (unresolved ones included, for display)."""
    p = Path(path) if path else data_dir() / "propellants" / "ingredients.json"
    return _load(str(p))


def custom_from_record(rec: Mapping[str, Any]) -> CustomReactant:
    """Build a CustomReactant from a library record or an inline definition.

    Inline form: {"id": "MyBinder", "formula": {...}, "dHf_kJ_per_mol": x or
    "dHf_kJ_per_kg": x, "T_K": 298.15, "source": "..."}.
    """
    if rec.get("status") == "unresolved":
        raise IngredientError(
            f"ingredient {rec['id']} is unresolved (sources disagree); set dHf_kJ_per_mol "
            "in data/propellants/ingredients.json before using it")
    formula = {str(k): float(v) for k, v in rec["formula"].items()}
    if rec.get("dHf_kJ_per_mol") is not None:
        h = float(rec["dHf_kJ_per_mol"])
    elif rec.get("dHf_kJ_per_kg") is not None:
        h = float(rec["dHf_kJ_per_kg"]) * formula_weight(formula) / 1000.0
    else:
        raise IngredientError(f"ingredient {rec['id']} has no enthalpy of formation")
    if not rec.get("source"):
        raise IngredientError(f"ingredient {rec['id']} has no source (PLAN 9: every record)")
    return CustomReactant(
        name=CUSTOM_PREFIX + str(rec["id"]),
        formula=tuple(sorted(formula.items())),
        h_kJ_per_mol=h,
        T_K=float(rec.get("T_K", 298.15)),
        source=str(rec["source"]),
    )


def resolve(component: str | Mapping[str, Any], T_K: float | None,
            lib: Mapping[str, Mapping[str, Any]] | None = None) -> tuple[Any, float | None]:
    """Return (CEA-facing reactant spec, temperature) for one component.

    The spec is a CEA database name (str) or a CustomReactant. Database reactants keep
    the requested temperature (None = CEA's default for that species).
    """
    lib = library() if lib is None else lib
    if isinstance(component, Mapping):
        cr = custom_from_record(component)
    elif component in lib:
        cr = custom_from_record(lib[component])
    else:
        return str(component), T_K
    if T_K is not None and abs(T_K - cr.T_K) > T_MATCH_K:
        raise IngredientError(
            f"{cr.name}: enthalpy is stored at {cr.T_K} K only; requested {T_K} K "
            "(no heat capacity is stored, so other temperatures are not supported)")
    return cr, cr.T_K
