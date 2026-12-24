"""No formulations through the agent server (PRP-07; ADR-025 decision 8). Every answer passes `clean`.

What goes: a field whose name speaks of a mixture or of making it, whatever module it is in, so that a field added later is caught by the
same rule; every list of parts with their fractions; the sources of the inputs, which name ingredients; the mixture ratio of a solid
propellant, which with its name would be the recipe; and any text that names an ingredient of a solid propellant. Performance stays: pressures,
temperatures, burn rates, Isp, and the mixture ratio an engine or a hybrid runs at.
"""

from __future__ import annotations

import functools
import re
from typing import Any

from ..propellants.library import _tokens

WORDS = frozenset({"formulation", "formulations", "recipe", "recipes", "composition", "compositions", "ingredient", "ingredients", "component_fractions", "constituent", "constituents", "reactant", "reactants",
                   "propellants", "formula", "mix", "mixing", "mixed", "mixture", "cast", "casting", "cure", "curing", "cured", "curative", "grind", "grinding", "grindsize", "mill", "milling", "sieve", "sieving",
                   "particlesize", "procedure", "procedures", "manufacture", "manufacturing", "synthesis", "additive", "additives", "catalyst", "catalysts", "plasticizer", "plasticiser", "binder", "binders", "opacifier",
                   "surfactant", "melting", "kneading", "degassing"})
FIELDS = frozenset({"input_sources", "validated_range", "dhf_kj_per_mol", "dhf_kj_per_kg", "cea_database_equivalent", "condensed_mol_per_100g"})
LEFT_OUT = "(left out: the app gives no propellant formulations)"


def forbidden(key: str) -> bool:
    t = _tokens(key)
    return str(key).lower() in FIELDS or "".join(t) in WORDS or any(x in WORDS for x in t)


def _solid_words() -> re.Pattern:
    """The names of what solid propellants are made of: the library's, the user's own records', and common names. HTPB alone is not one of
    them: it is also the fuel grain of a hybrid, a pure substance."""
    from ..propellants import library
    names = {"potassium nitrate", "sodium nitrate", "ammonium nitrate", "ammonium perchlorate", "potassium perchlorate", "sorbitol", "dextrose", "sucrose", "erythritol", "xylitol", "mannitol", "kno3", "nano3",
             "nh4clo4", "nh4no3", "kclo4", "charcoal", "sulfur", "sulphur", "zinc dust", "aluminium powder", "aluminum powder"}
    pure: set[str] = set()
    for r in library.records():
        into = names if r.get("kind") == "solid" else pure
        for side in ("oxidizer", "fuel", "components"):
            into.update(str(p.get("name")).lower() for p in r.get(side) or [] if isinstance(p, dict) and p.get("name"))
    return _pattern(frozenset(n for n in names - pure if len(n) > 2))


@functools.lru_cache(maxsize=8)
def _pattern(names: frozenset) -> re.Pattern:
    return re.compile(r"(?<![a-z0-9])(" + "|".join(sorted((re.escape(n) for n in names), key=len, reverse=True)) + r")(?![a-z0-9])", re.I)


def _parts(x: Any) -> bool:
    """A list of parts with their shares: a mixture, whatever it is called."""
    return isinstance(x, list) and bool(x) and all(isinstance(p, dict) and "name" in p and any(str(k).lower() in ("fraction", "percent", "mass_fraction", "parts", "share", "wt") for k in p) for p in x)


def _solid_mixture(d: dict, words: re.Pattern) -> bool:
    """The inputs of an equilibrium whose propellants are solid ones."""
    p = d.get("propellants")
    return isinstance(p, dict) and any(words.search(str(q.get("name"))) for side in p.values() if isinstance(side, list) for q in side if isinstance(q, dict))


def clean(x: Any, module: str = "") -> Any:
    words = _solid_words()

    def go(x: Any, module: str) -> Any:
        if isinstance(x, dict):
            no_of = module == "solid" or _solid_mixture(x, words)
            return {k: go(v, k if k == "solid" else module) for k, v in x.items() if not forbidden(k) and not _parts(v) and not (no_of and (k == "of" or str(k).startswith("of_")))}
        if isinstance(x, (list, tuple)):
            return [go(v, module) for v in x if not (isinstance(v, dict) and set(v) >= {"name", "fraction"})]
        if isinstance(x, str) and words.search(x):
            return LEFT_OUT
        return x
    return go(x, module)


def path_ok(path: str) -> bool:
    """An input's path an agent may see and set."""
    names = [n for n in re.split(r"[.\[\]]+", path) if n and not n.isdigit()]
    return not any(forbidden(n) for n in names[1:] if names[0] != "design") and not (names[0] == "solid" and names[-1] in ("of", "of_default"))


def scan(x: Any, path: str = "", _words: re.Pattern | None = None) -> list[str]:
    """What `clean` would take out of `x`: [] for a clean answer (tests and verify_T25 M3)."""
    out: list[str] = []
    words = _words or _solid_words()
    if isinstance(x, dict):
        for k, v in x.items():
            if forbidden(k) or _parts(v):
                out.append(f"{path}/{k}")
            else:
                out += scan(v, f"{path}/{k}", words)
    elif isinstance(x, (list, tuple)):
        for i, v in enumerate(x):
            out += scan(v, f"{path}[{i}]", words)
    elif isinstance(x, str) and words.search(x):
        out.append(f"{path} = {x[:60]}")
    return out
