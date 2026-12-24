"""STR-01, STR-02, STR-10, AER-12: stiffness, strength and service temperature of the parts' materials.

data/structures/materials.json holds every value with its source; a property nobody could source is null there. The project may
hold its own values per material (modules.structures.inputs.materials), which win. A missing value gives no verdict: the page
says which property is missing and offers the field to enter it.
"""

from __future__ import annotations

import functools
import json
from typing import Any

PROPERTIES = ("E_Pa", "G_Pa", "poisson", "tension_Pa", "compression_Pa", "shear_Pa", "service_K")
LABELS = {"E_Pa": "Young's modulus", "G_Pa": "shear modulus", "poisson": "Poisson's ratio", "tension_Pa": "tensile strength",
          "compression_Pa": "compressive strength", "shear_Pa": "shear strength", "service_K": "service temperature"}
POISSON_ASSUMED = 0.30


@functools.lru_cache(maxsize=1)
def _doc() -> dict[str, Any]:
    from ..core.appinfo import data_dir
    return json.loads((data_dir() / "structures" / "materials.json").read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=1)
def _index() -> dict[str, dict]:
    out = {}
    for m in _doc()["materials"]:
        for n in (m["name"], *m.get("also", ())):
            out[n] = m
    return out


def sources() -> dict[str, dict]:
    return _doc()["sources"]


def lookup(name: str, own: dict | None = None) -> dict:
    """The properties of the material called `name`: {property: {value, source, note} or None}, with the project's own values
    first. own: {name: {property: value}}."""
    rec = _index().get(name)
    mine = (own or {}).get(name) or {}
    out = {"name": name, "note": (rec or {}).get("note", "") if rec else "not in the strength table: enter your own values",
           "listed": rec is not None}
    for p in PROPERTIES:
        if mine.get(p) is not None:
            out[p] = {"value": float(mine[p]), "source": "yours", "note": "entered in this project"}
        else:
            e = rec.get(p) if rec else None
            out[p] = dict(e) if e else None
    return out


def value(mat: dict, prop: str) -> float | None:
    e = mat.get(prop)
    return float(e["value"]) if e else None


def missing(mat: dict, prop: str) -> str:
    """What the page says when a verdict needs a property nobody has given."""
    if not mat["name"]:
        return "no material chosen: choose one in the Rocket Designer"
    return f"no {LABELS[prop]} known for {mat['name']}: enter your own value"
