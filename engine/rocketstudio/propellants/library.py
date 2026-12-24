"""Propellant library (PRP-04, PRP-05, PRP-07): bundled records, extra and custom ingredients, the
user's shareable custom library file, and the performance-data-only guard.

Files
  data/propellants/library.json          liquids, hybrid pairs, solids (bundled, read-only)
  data/propellants/ingredients.json      T1 custom reactants (bytes tied to the T1 results hash)
  data/propellants/ingredients_ext.json  reactants added in T7, same record format
  <user data>/propellants_custom.json    the user's ingredients and propellants (PRP-05); the same
                                         schema, so the file can be given to someone else and
                                         imported by them

PRP-07: the app stores performance data only. `prp07_violations` is a whitelist: a record may hold
only the keys listed in ALLOWED_KEYS (identity, reactant names with mass fractions for the
equilibrium solver, mixture-ratio and pressure defaults, thermochemical and published performance
values, sources). Any other key is refused, and keys that name formulation or manufacturing
content (recipe, mixing, casting, curing, particle sizes, additives, steps ...) are refused with
that reason. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from ..core.appinfo import data_dir, user_data_dir

SCHEMA = "rocketstudio.propellant-library/1"
CUSTOM_FILE = "propellants_custom.json"
REF_PREFIX = "ref:"            # component name of a propellant known only by reference performance
KINDS = ("liquid", "hybrid", "solid")
MAX_FILE_BYTES = 2_000_000


class LibraryError(ValueError):
    """Library problem with the sidecar error shape (PLAN 9)."""

    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


# ------------------------------------------------------------------------------ PRP-07 guard

ALLOWED_KEYS = frozenset({
    # documents
    "schema", "description", "date", "conventions", "liquids", "hybrid_pairs", "solids", "liquid_defaults",
    "ingredients", "propellants", "methods", "pairs",
    # identity and provenance
    "id", "name", "aliases", "kind", "role", "phase", "status", "reason", "note", "source", "citation",
    "candidates", "defaults_note", "generated_by", "verified", "transcription", "applies_to", "left_out",
    "title", "method", "constants", "pair", "propellant_key", "model", "case_id",
    # reactants for the equilibrium solver
    "components", "oxidizer", "fuel", "fraction", "T_K", "formula", "dHf_kJ_per_mol", "dHf_kJ_per_kg",
    "density_kg_m3", "cea", "cea_database_equivalent",
    # operating-point defaults
    "of", "of_default", "of_range", "pc_Pa", "pc_default_Pa", "eps", "eps_default", "eps_ref",
    # performance values
    "published", "reference_performance", "Tc_K", "M_kg_mol", "gamma", "cstar_m_s", "Isp_vac_s", "Cf_vac",
    "axes", "values",
    # burn-rate laws (T8, SOL-04): measured coefficients by pressure range and temperature sensitivity
    "burn_rates", "propellant", "ranges", "p_min_Pa", "p_max_Pa", "a_m_s_Pa_n", "a_mm_s_MPa_n", "n", "sigma_p_per_K",
    "T_ref_K",
})
# children of these keys are data maps (element symbols, pair names, correlation constants, table
# arrays): their keys are not field names
DATA_MAPS = frozenset({"formula", "constants", "pairs", "values", "axes", "conventions"})
FORBIDDEN_TOKENS = frozenset({
    "formulation", "formulations", "recipe", "recipes", "mix", "mixing", "mixed", "cast", "casting", "cure",
    "curing", "cured", "curative", "press", "pressing", "grind", "grinding", "grindsize", "mill", "milling",
    "sieve", "sieving", "particle", "particlesize", "procedure", "procedures", "step", "steps", "instruction",
    "instructions", "preparation", "prepare", "manufacture", "manufacturing", "synthesis", "process",
    "processing", "additive", "additives", "catalyst", "catalysts", "modifier", "modifiers", "plasticizer",
    "plasticiser", "opacifier", "surfactant", "batch", "melt", "melting", "heating", "knead", "kneading",
    "degas", "degassing", "howto", "make", "making", "ingredientslist", "bom",
})


def _tokens(key: str) -> list[str]:
    parts = re.split(r"[^A-Za-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", str(key)))
    return [p.lower() for p in parts if p]


def _data_map_violations(v: Any, path: str, text_ok: bool) -> list[str]:
    """Inside a data map (element counts, pair defaults, correlation constants, table arrays) only
    numbers are allowed (short texts in `conventions`); keys are still checked for forbidden names."""
    out: list[str] = []
    if isinstance(v, Mapping):
        for k, vv in v.items():
            toks = _tokens(k)
            if any(t in FORBIDDEN_TOKENS for t in toks) or "".join(toks) in FORBIDDEN_TOKENS:
                out.append(f"{path}/{k}: formulation or manufacturing field; the app stores performance data only (PRP-07)")
            out.extend(_data_map_violations(vv, f"{path}/{k}", text_ok))
    elif isinstance(v, list):
        for i, vv in enumerate(v):
            out.extend(_data_map_violations(vv, f"{path}[{i}]", text_ok))
    elif isinstance(v, str):
        if not text_ok:
            out.append(f"{path}: text inside a numeric data map (PRP-07 whitelist)")
    elif v is not None and not isinstance(v, (int, float, bool)):
        out.append(f"{path}: unsupported value")
    return out


def prp07_violations(doc: Any, _path: str = "") -> list[str]:
    """Every key in `doc` that the performance-data-only rule does not allow ([] when clean)."""
    out: list[str] = []
    if isinstance(doc, Mapping):
        for k, v in doc.items():
            here = f"{_path}/{k}"
            toks = _tokens(k)
            bad = [t for t in toks if t in FORBIDDEN_TOKENS]
            if bad or "".join(toks) in FORBIDDEN_TOKENS:
                out.append(f"{here}: formulation or manufacturing field ('{bad[0] if bad else k}'); "
                           "the app stores performance data only (PRP-07)")
            elif k not in ALLOWED_KEYS:
                out.append(f"{here}: field not in the performance-data whitelist (PRP-07)")
            if k in DATA_MAPS and isinstance(v, (Mapping, list)):
                out.extend(_data_map_violations(v, here, text_ok=(k == "conventions")))
            else:
                out.extend(prp07_violations(v, here))
    elif isinstance(doc, list):
        for i, v in enumerate(doc):
            out.extend(prp07_violations(v, f"{_path}[{i}]"))
    return out


def _probe(i: int, extra: dict) -> dict:
    base = {"id": f"probe-{i:02d}", "name": "probe", "kind": "solid", "source": "planted probe record (PRP-07 test)",
            "oxidizer": [{"name": "KNO3", "fraction": 1.0, "T_K": 298.15}],
            "fuel": [{"name": "sorbitol", "fraction": 1.0, "T_K": 298.15}], "of_default": 1.857}
    base.update(extra)
    return base


# Records the guard must reject (verify_T7 L2, test_PRP_07_*): one planted field each.
PRP07_PROBES: tuple[dict, ...] = tuple(_probe(i, e) for i, e in enumerate([
    {"formulation": {"KNO3": 65, "sorbitol": 35}},
    {"recipe": "text"},
    {"mixing_procedure": "text"},
    {"casting": {"temperature_K": 400}},
    {"cure_time_h": 24},
    {"cure_temperature_K": 330},
    {"oxidizer_particle_size_um": 100},
    {"additives": [{"name": "x", "fraction": 0.01}]},
    {"burn_rate_catalyst": "x"},
    {"preparation_steps": ["a", "b"]},
    {"manufacturing": "text"},
    {"instructions": "text"},
    {"plasticizer_fraction": 0.05},
    {"pressing_pressure_Pa": 1.0e7},
    {"howToMake": "text"},
    {"fuel": [{"name": "sorbitol", "fraction": 1.0, "T_K": 298.15, "grind": "fine"}]},
    {"notes_on_melting": "text"},
    {"unlisted_field": 1},
]))


# ------------------------------------------------------------------------------ loading

def _read(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def _bundled(folder: str) -> dict:
    d = Path(folder)
    lib = _read(d / "library.json")
    v = prp07_violations(lib)
    if v:
        raise LibraryError("PRP07", "the bundled library holds a field that is not performance data", why=v[0])
    ing: dict[str, dict] = {}
    for name in ("ingredients.json", "ingredients_ext.json"):
        p = d / name
        if p.is_file():
            for rec in _read(p).get("ingredients", []):
                ing.setdefault(rec["id"], dict(rec, file=name))
    return {"library": lib, "ingredients": ing}


def bundled(folder: str | Path | None = None) -> dict:
    return _bundled(str(folder or data_dir() / "propellants"))


def custom_path(user_dir: str | Path | None = None) -> Path:
    return Path(user_dir or user_data_dir()) / CUSTOM_FILE


_custom_lock = threading.Lock()


def empty_custom() -> dict:
    return {"schema": SCHEMA, "description": "Custom propellants and ingredients (performance data only, PRP-07). "
            "This file can be shared and imported on another computer.", "ingredients": [], "propellants": []}


def load_custom(path: str | Path | None = None) -> dict:
    """The user's custom library ({} structure when the file does not exist). A file that fails
    the PRP-07 guard or does not parse raises LibraryError; nothing is dropped silently."""
    p = Path(path) if path else custom_path()
    if not p.is_file():
        return empty_custom()
    if p.stat().st_size > MAX_FILE_BYTES:
        raise LibraryError("LIBRARY_TOO_LARGE", f"{p.name} is larger than {MAX_FILE_BYTES // 1000} kB")
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LibraryError("LIBRARY_UNREADABLE", f"cannot read the custom library {p.name}", why=str(exc),
                           fix="repair or remove the file") from None
    return validate_custom_doc(doc)


def _num(x: Any, field: str, lo: float | None = None, hi: float | None = None, positive: bool = False) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or x != x or x in (float("inf"), float("-inf")):
        raise LibraryError("BAD_VALUE", f"{field} must be a finite number (SI)", field=field)
    v = float(x)
    if positive and not v > 0:
        raise LibraryError("BAD_VALUE", f"{field} must be greater than 0", field=field)
    if lo is not None and v < lo or hi is not None and v > hi:
        raise LibraryError("BAD_VALUE", f"{field} = {v:g} is outside {lo:g} to {hi:g}", field=field)
    return v


def _text(x: Any, field: str, min_len: int = 1, max_len: int = 2000) -> str:
    if not isinstance(x, str) or len(x.strip()) < min_len:
        raise LibraryError("MISSING_FIELD", f"{field} is required" + (f" (at least {min_len} characters)" if min_len > 1 else ""),
                           field=field)
    if len(x) > max_len:
        raise LibraryError("BAD_VALUE", f"{field} is longer than {max_len} characters", field=field)
    return x.strip()


ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./+()-]{0,47}$")
ELEMENT_RE = re.compile(r"^[A-Z][a-zA-Z]?$")


def validate_ingredient(rec: Mapping[str, Any]) -> dict:
    """PRP-05 custom ingredient: formula, enthalpy of formation, optional density, source."""
    if not isinstance(rec, Mapping):
        raise LibraryError("BAD_RECORD", "an ingredient must be an object")
    v = prp07_violations(dict(rec))
    if v:
        raise LibraryError("PRP07", "this field is not performance data and cannot be stored", why=v[0],
                           fix="remove it; only formula, enthalpy of formation, density and a source are stored",
                           field=v[0].split(":")[0].strip("/"))
    rid = _text(rec.get("id"), "id")
    if not ID_RE.match(rid) or rid.startswith(REF_PREFIX):
        raise LibraryError("BAD_ID", "id may hold letters, digits, space and _ . / + ( ) - (at most 48)", field="id")
    formula = rec.get("formula")
    if not isinstance(formula, Mapping) or not formula:
        raise LibraryError("MISSING_FIELD", "formula is required, e.g. {\"C\": 6, \"H\": 14, \"O\": 6}", field="formula")
    f = {}
    for el, n in formula.items():
        if not ELEMENT_RE.match(str(el)):
            raise LibraryError("BAD_VALUE", f"'{el}' is not an element symbol", field="formula")
        f[str(el)] = _num(n, f"formula.{el}", positive=True)
    out: dict[str, Any] = {"id": rid, "name": _text(rec.get("name") or rid, "name"), "phase": str(rec.get("phase") or "solid"),
                           "formula": f}
    if rec.get("dHf_kJ_per_mol") is not None:
        out["dHf_kJ_per_mol"] = _num(rec["dHf_kJ_per_mol"], "dHf_kJ_per_mol", -1e5, 1e5)
    elif rec.get("dHf_kJ_per_kg") is not None:
        out["dHf_kJ_per_kg"] = _num(rec["dHf_kJ_per_kg"], "dHf_kJ_per_kg", -1e6, 1e6)
    else:
        raise LibraryError("MISSING_FIELD", "enthalpy of formation is required (kJ/mol or kJ/kg)", field="dHf_kJ_per_mol")
    out["T_K"] = _num(rec.get("T_K", 298.15), "T_K", 1.0, 2000.0)
    if rec.get("density_kg_m3") is not None:
        out["density_kg_m3"] = _num(rec["density_kg_m3"], "density_kg_m3", 1.0, 30000.0)
    out["status"] = "verified"
    out["source"] = _text(rec.get("source"), "source", min_len=12)
    if rec.get("note"):
        out["note"] = _text(rec["note"], "note")
    return out


def _components(x: Any, field: str, allow_empty: bool = False) -> list[dict]:
    if x is None and allow_empty:
        return []
    if not isinstance(x, list) or (not x and not allow_empty):
        raise LibraryError("MISSING_FIELD", f"{field} needs at least one component", field=field)
    out = []
    for i, c in enumerate(x):
        if not isinstance(c, Mapping):
            raise LibraryError("BAD_RECORD", f"{field}[{i}] must be an object", field=field)
        d = {"name": _text(c.get("name"), f"{field}[{i}].name", max_len=64),
             "fraction": _num(c.get("fraction", 1.0), f"{field}[{i}].fraction", positive=True)}
        d["T_K"] = None if c.get("T_K") is None else _num(c["T_K"], f"{field}[{i}].T_K", 1.0, 2000.0)
        out.append(d)
    return out


def validate_propellant(rec: Mapping[str, Any]) -> dict:
    """PRP-05 custom propellant: an oxidizer/fuel pair of named reactants with a default mixture
    ratio, or a propellant known only by reference performance (Tc, M, gamma at a stated Pc)."""
    if not isinstance(rec, Mapping):
        raise LibraryError("BAD_RECORD", "a propellant must be an object")
    v = prp07_violations(dict(rec))
    if v:
        raise LibraryError("PRP07", "this field is not performance data and cannot be stored", why=v[0],
                           fix="remove it; reactant names, mass ratio, performance values and a source are stored",
                           field=v[0].split(":")[0].strip("/"))
    rid = _text(rec.get("id"), "id")
    if not ID_RE.match(rid) or rid.startswith(REF_PREFIX):
        raise LibraryError("BAD_ID", "id may hold letters, digits, space and _ . / + ( ) - (at most 48)", field="id")
    kind = rec.get("kind", "liquid")
    if kind not in KINDS:
        raise LibraryError("BAD_VALUE", "kind must be liquid, hybrid or solid", field="kind")
    out: dict[str, Any] = {"id": rid, "name": _text(rec.get("name") or rid, "name"), "kind": kind}
    ref = rec.get("reference_performance")
    if ref is not None:
        if not isinstance(ref, Mapping):
            raise LibraryError("BAD_RECORD", "reference_performance must be an object", field="reference_performance")
        r = {"Tc_K": _num(ref.get("Tc_K"), "reference_performance.Tc_K", 200.0, 6000.0),
             "M_kg_mol": _num(ref.get("M_kg_mol"), "reference_performance.M_kg_mol", 0.001, 0.2),
             "gamma": _num(ref.get("gamma"), "reference_performance.gamma", 1.01, 1.67),
             "pc_Pa": _num(ref.get("pc_Pa"), "reference_performance.pc_Pa", positive=True)}
        if ref.get("of") is not None:
            r["of"] = _num(ref["of"], "reference_performance.of", 0.0, 100.0)
        if ref.get("cstar_m_s") is not None:
            r["cstar_m_s"] = _num(ref["cstar_m_s"], "reference_performance.cstar_m_s", positive=True)
        r["source"] = _text(ref.get("source") or rec.get("source"), "reference_performance.source", min_len=12)
        out["reference_performance"] = r
    has_fuel = bool(rec.get("fuel"))
    if has_fuel:
        out["oxidizer"] = _components(rec.get("oxidizer"), "oxidizer", allow_empty=True)
        out["fuel"] = _components(rec.get("fuel"), "fuel")
        out["cea"] = True
    elif ref is None:
        raise LibraryError("MISSING_FIELD", "give the reactants (fuel, oxidizer) or reference performance values",
                           field="fuel")
    else:
        out["oxidizer"], out["fuel"], out["cea"] = [], [{"name": REF_PREFIX + rid, "fraction": 1.0, "T_K": None}], False
    of_default = rec.get("of_default", (ref or {}).get("of", 0.0) if not out["oxidizer"] else None)
    out["of_default"] = _num(of_default, "of_default", 0.0, 100.0)
    if rec.get("of_range") is not None:
        rng = rec["of_range"]
        if not isinstance(rng, list) or len(rng) != 2:
            raise LibraryError("BAD_VALUE", "of_range must be [low, high]", field="of_range")
        lo, hi = _num(rng[0], "of_range", 0.0, 100.0), _num(rng[1], "of_range", 0.0, 100.0)
        if not lo < hi:
            raise LibraryError("BAD_VALUE", "of_range low must be below high", field="of_range")
        out["of_range"] = [lo, hi]
    for k, lo_, hi_ in (("pc_default_Pa", 1e4, 1e8), ("eps_default", 1.0, 1000.0)):
        if rec.get(k) is not None:
            out[k] = _num(rec[k], k, lo_, hi_)
    out["source"] = _text(rec.get("source"), "source", min_len=12)
    if rec.get("note"):
        out["note"] = _text(rec["note"], "note")
    return out


def validate_custom_doc(doc: Any) -> dict:
    if not isinstance(doc, Mapping) or doc.get("schema") != SCHEMA:
        raise LibraryError("BAD_LIBRARY", f"not a propellant library file (schema {SCHEMA})",
                           fix="choose a file exported from the Library tab")
    v = prp07_violations(dict(doc))
    if v:
        raise LibraryError("PRP07", "the file holds a field that is not performance data; nothing was imported",
                           why=v[0], fix="remove formulation and manufacturing fields from the file")
    out = empty_custom()
    seen: set[str] = set()
    for rec in doc.get("ingredients") or []:
        r = validate_ingredient(rec)
        if r["id"] in seen:
            raise LibraryError("DUPLICATE_ID", f"ingredient id {r['id']} appears twice", field="id")
        seen.add(r["id"])
        out["ingredients"].append(r)
    seen = set()
    for rec in doc.get("propellants") or []:
        r = validate_propellant(rec)
        if r["id"] in seen:
            raise LibraryError("DUPLICATE_ID", f"propellant id {r['id']} appears twice", field="id")
        seen.add(r["id"])
        out["propellants"].append(r)
    return out


def dumps_custom(doc: Mapping[str, Any]) -> str:
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def save_custom(doc: Mapping[str, Any], path: str | Path | None = None) -> Path:
    p = Path(path) if path else custom_path()
    clean = validate_custom_doc(doc)
    with _custom_lock:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(dumps_custom(clean), encoding="utf-8", newline="\n")
        os.replace(tmp, p)
    return p


def _bundled_ids() -> set[str]:
    b = bundled()
    ids = set(b["ingredients"])
    for g in ("liquids", "hybrid_pairs", "solids"):
        ids.update(r["id"] for r in b["library"].get(g, []))
    return ids


def upsert_custom(kind: str, record: Mapping[str, Any], path: str | Path | None = None) -> dict:
    """Add or replace one custom ingredient or propellant; returns the stored record."""
    if kind not in ("ingredient", "propellant"):
        raise LibraryError("BAD_KIND", "kind must be ingredient or propellant", field="kind")
    rec = validate_ingredient(record) if kind == "ingredient" else validate_propellant(record)
    if rec["id"] in _bundled_ids():
        raise LibraryError("ID_TAKEN", f"'{rec['id']}' is the id of a bundled record", fix="choose another id", field="id")
    doc = load_custom(path)
    key = "ingredients" if kind == "ingredient" else "propellants"
    doc[key] = [r for r in doc[key] if r["id"] != rec["id"]] + [rec]
    save_custom(doc, path)
    return rec


def remove_custom(kind: str, rid: str, path: str | Path | None = None) -> bool:
    doc = load_custom(path)
    key = "ingredients" if kind == "ingredient" else "propellants"
    n = len(doc[key])
    doc[key] = [r for r in doc[key] if r["id"] != rid]
    if len(doc[key]) == n:
        return False
    save_custom(doc, path)
    return True


def import_custom(text: str, path: str | Path | None = None) -> dict:
    """Merge a shared library file into the user's (same id: the imported record replaces it)."""
    try:
        incoming = validate_custom_doc(json.loads(text))
    except ValueError as exc:
        if isinstance(exc, LibraryError):
            raise
        raise LibraryError("BAD_LIBRARY", "the file is not valid JSON", why=str(exc)) from None
    taken = _bundled_ids()
    clash = [r["id"] for k in ("ingredients", "propellants") for r in incoming[k] if r["id"] in taken]
    if clash:
        raise LibraryError("ID_TAKEN", f"the file uses ids of bundled records: {', '.join(clash[:5])}",
                           fix="rename them in the file")
    doc = load_custom(path)
    for key in ("ingredients", "propellants"):
        new_ids = {r["id"] for r in incoming[key]}
        doc[key] = [r for r in doc[key] if r["id"] not in new_ids] + incoming[key]
    save_custom(doc, path)
    return {"ingredients": len(incoming["ingredients"]), "propellants": len(incoming["propellants"])}


# ------------------------------------------------------------------------------ lookups

def all_ingredients(custom: Mapping[str, Any] | None = None) -> dict[str, dict]:
    """Ingredient records by id: bundled (T1 file first), then the user's."""
    out = dict(bundled()["ingredients"])
    for rec in (custom if custom is not None else _safe_custom()).get("ingredients", []):
        out.setdefault(rec["id"], dict(rec, file=CUSTOM_FILE))
    return out


def _safe_custom() -> dict:
    try:
        return load_custom()
    except LibraryError:
        return empty_custom()


def inline_reactant(name: str, custom: Mapping[str, Any] | None = None) -> dict | None:
    """Inline custom-reactant definition for rocketstudio.thermo of an ingredient that thermo's own
    ingredients.json does not hold (T7 and user ingredients); None for every other name."""
    b = bundled()["ingredients"]
    rec = b.get(name)
    if rec is not None and rec.get("file") == "ingredients.json":
        return None                                     # thermo resolves it itself
    if rec is None:
        rec = next((r for r in (custom if custom is not None else _safe_custom()).get("ingredients", [])
                    if r["id"] == name), None)
    if rec is None:
        return None
    d = {"id": rec["id"], "formula": dict(rec["formula"]), "T_K": float(rec.get("T_K", 298.15)),
         "source": str(rec["source"]), "status": rec.get("status", "verified")}
    for k in ("dHf_kJ_per_mol", "dHf_kJ_per_kg"):
        if rec.get(k) is not None:
            d[k] = float(rec[k])
    return d


def records(custom: Mapping[str, Any] | None = None) -> list[dict]:
    """Every selectable pair record (hybrid pairs, solids, custom propellants) with its kind."""
    lib = bundled()["library"]
    out = [dict(r, kind="hybrid", bundled=True) for r in lib.get("hybrid_pairs", [])]
    out += [dict(r, kind="solid", bundled=True) for r in lib.get("solids", [])]
    out += [dict(r, bundled=False) for r in (custom if custom is not None else _safe_custom()).get("propellants", [])]
    return out


def find_reference(name: str, custom: Mapping[str, Any] | None = None) -> dict | None:
    """Reference performance of a propellant named by a 'ref:<id>' component, with its source."""
    if not name.startswith(REF_PREFIX):
        return None
    rid = name[len(REF_PREFIX):]
    for r in records(custom):
        if r["id"] == rid and r.get("reference_performance"):
            return dict(r["reference_performance"], id=rid)
    return None


def catalogue(custom: Mapping[str, Any] | None = None) -> dict:
    """The library as the UI shows it (UX-PR1 pickers, UX-PR4 list and inspector)."""
    lib = bundled()["library"]
    cust = custom if custom is not None else _safe_custom()
    ing = all_ingredients(cust)
    return {
        "schema": SCHEMA, "date": lib.get("date"),
        "liquids": lib.get("liquids", []), "hybrid_pairs": lib.get("hybrid_pairs", []), "solids": lib.get("solids", []),
        "liquid_defaults": lib.get("liquid_defaults", {}),
        "ingredients": [dict(r) for r in ing.values()],
        "custom": {"ingredients": cust.get("ingredients", []), "propellants": cust.get("propellants", [])},
        "rule": "Performance data only: no formulations, mixing, casting or manufacturing steps are stored (PRP-07).",
    }
