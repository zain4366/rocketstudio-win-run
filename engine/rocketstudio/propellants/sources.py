"""PRP-06: the fallback chain. One rocket point from the first source that can answer:

    1. NASA CEA                the equilibrium solver (rocketstudio.thermo); VERIFIED inside the
                               validated range of its cases, as before
    2. embedded table          NASA CEA values stored on a grid (rocketstudio.propellants.tables),
                               interpolated; ESTIMATE
    3. screening estimate      ideal constant-gamma rocket from the reference performance of the
                               propellant record (Tc, M, gamma); ESTIMATE

Every result names the source that produced it (values["source"], and values["source_kind"]
for the two fallback tiers; a NASA CEA result is unchanged from T1/T5).

A fallback is used only when a propellant is outside the database or the solver itself is not
there: NASA CEA is not installed or not allowed in this process (CEA_MISSING, CEA_DATA_MISSING), or
the propellant is defined by reference performance only ("ref:<id>"). A refusal on physical
grounds (frozen flow with condensed products, no convergence, bad inputs) stays an error: a
different model is never substituted silently. An unresolved ingredient (sources disagree, e.g.
PMMA) also stays an error.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..core import credibility as cr
from . import ideal, library, tables

DEFAULT_SOURCES = ("cea", "table", "screening")
FALLBACK_CODES = frozenset({"CEA_MISSING", "CEA_DATA_MISSING"})
TABLE_METHOD = "thermo.table.interpolated"
SCREENING_METHOD = "thermo.screening.ideal"
SOURCE_SETTING = "thermo_sources"          # solver setting: which tiers may be used, in order


class SourceError(RuntimeError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


@dataclass
class Evaluation:
    kind: str                         # cea | table | screening
    values: dict[str, Any]
    warnings: list[str]
    label: str                        # the source, as shown on the result
    method_id: str
    tried: list[str] = field(default_factory=list)      # why earlier tiers did not answer
    eps: float = 0.0


def _plain(propellants: Any) -> dict[str, list[dict]]:
    """{"fuel": [{"name", "fraction", "T_K"}], "oxidizer": [...]} from the project or case form."""
    if hasattr(propellants, "model_dump"):
        propellants = propellants.model_dump(mode="python")
    out: dict[str, list[dict]] = {}
    for role in ("fuel", "oxidizer"):
        out[role] = [{"name": n, "fraction": f, "T_K": t} for n, f, t in cr._components(propellants.get(role))]
    return out


def is_reference(propellants: Mapping[str, Any]) -> str | None:
    """The 'ref:<id>' name when the propellant is defined by reference performance only."""
    names = [c["name"] for role in ("fuel", "oxidizer") for c in propellants.get(role, [])]
    refs = [n for n in names if n.startswith(library.REF_PREFIX)]
    if refs and len(names) > 1:
        raise SourceError("BAD_PROPELLANT", "a reference-performance propellant cannot be mixed with other reactants",
                          field="propellants")
    return refs[0] if refs else None


def expand(propellants: Any, custom: Mapping[str, Any] | None = None) -> dict[str, list]:
    """Propellants in the form rocketstudio.thermo takes: [[name-or-inline-definition, fraction, T]].
    Ingredients that thermo's own ingredients.json does not hold (T7 and user ingredients) are
    passed inline with formula and enthalpy; an unresolved ingredient is refused here."""
    p = _plain(propellants)
    ing = library.all_ingredients(custom)
    out: dict[str, list] = {}
    for role, comps in p.items():
        rows = []
        for c in comps:
            rec = ing.get(c["name"])
            if rec is not None and rec.get("status") == "unresolved":
                raise SourceError("INGREDIENT_UNRESOLVED", f"{c['name']} has no agreed enthalpy of formation",
                                  why=str(rec.get("source", "")),
                                  fix="set dHf_kJ_per_mol with a primary source (custom ingredient) before using it",
                                  field="propellants")
            inline = library.inline_reactant(c["name"], custom)
            rows.append([inline if inline is not None else c["name"], c["fraction"], c["T_K"]])
        out[role] = rows
    return out


def cea_point(propellants: Any, of: float, pc: float, eps: float | None = None, pe: float | None = None,
              model: str = "shifting", ambient_p: float = 101325.0, options: Mapping[str, Any] | None = None,
              custom: Mapping[str, Any] | None = None):
    """NASA CEA rocket point (rocketstudio.thermo.rocket) with T7 and user ingredients resolved."""
    from .. import thermo
    o = dict(options or {})
    return thermo.rocket(expand(propellants, custom), of, pc, eps=eps, pe=pe, model=model, ambient_p=ambient_p,
                         only=o.get("only"), omit=o.get("omit"), insert=o.get("insert"),
                         ions=bool(o.get("ions", False)), transport=bool(o.get("transport", True)))


def _reference_for(propellants: Mapping[str, Any], custom: Mapping[str, Any] | None) -> dict | None:
    ref_name = is_reference(propellants)
    if ref_name:
        return library.find_reference(ref_name, custom)
    key = cr.propellant_key(propellants)
    for r in library.records(custom):
        if r.get("reference_performance") and r.get("fuel"):
            if cr.propellant_key({"fuel": r["fuel"], "oxidizer": r.get("oxidizer", [])}) == key:
                return dict(r["reference_performance"], id=r["id"])
    return None


def _screening(ref: dict, of: float, pc: float, eps, pe, ambient_p: float) -> tuple[dict, list[str]]:
    g, Tc, M = float(ref["gamma"]), float(ref["Tc_K"]), float(ref["M_kg_mol"])
    cstar = float(ref["cstar_m_s"]) if ref.get("cstar_m_s") else ideal.cstar(Tc, M, g)
    nz = ideal.nozzle(g, pc, eps=eps, pe=pe, pa=ambient_p)
    values = tables.assemble(Tc=Tc, M=M, gamma=g, gamma_nozzle=g, cstar=cstar, pc=pc, nz=nz)
    warn = [f"screening estimate: chamber temperature, molar mass and gamma are the reference values at "
            f"{float(ref['pc_Pa']):.4g} Pa; their change with chamber pressure is not modelled"]
    if ref.get("of") is not None and abs(float(ref["of"]) - of) > 1e-9 * max(1.0, abs(of)):
        warn.append(f"screening estimate: the reference values are for O/F {float(ref['of']):g}; "
                    f"mixture-ratio dependence is not modelled (asked O/F {of:g})")
    return values, warn


def evaluate(propellants: Any, of: float, pc_Pa: float, eps: float | None = None, pe_Pa: float | None = None,
             model: str = "shifting", ambient_p_Pa: float = 101325.0, options: Mapping[str, Any] | None = None,
             sources: Sequence[str] | None = None, custom: Mapping[str, Any] | None = None) -> Evaluation:
    """One rocket point through the fallback chain (see the module text)."""
    from ..thermo.api import ThermoError
    from .module import result_values
    order = tuple(sources) if sources else DEFAULT_SOURCES
    bad = [s for s in order if s not in DEFAULT_SOURCES]
    if bad:
        raise SourceError("BAD_SOURCES", f"unknown data source {bad[0]!r}", fix="cea, table, screening",
                          field=SOURCE_SETTING)
    if (eps is None) == (pe_Pa is None):
        raise SourceError("EXIT_SPEC", "give exactly one of eps or pe_Pa", field="eps")
    plain = _plain(propellants)
    ref_name = is_reference(plain)
    tried: list[str] = []
    for src in order:
        if src == "cea":
            if ref_name:
                tried.append("NASA CEA: the propellant is defined by reference performance only (no formula)")
                continue
            try:
                r = cea_point(plain, of, pc_Pa, eps=eps, pe=pe_Pa, model=model, ambient_p=ambient_p_Pa,
                              options=options, custom=custom)
            except ThermoError as exc:
                if exc.code in FALLBACK_CODES:
                    tried.append(f"NASA CEA: {exc.message}")
                    continue
                raise
            return Evaluation("cea", result_values(r), list(r.warnings), str(r.source),
                              f"thermo.cea.rocket.{model}", tried, float(r.eps))
        if src == "table":
            if ref_name:
                tried.append("embedded table: none for a reference-performance propellant")
                continue
            if model != "shifting":
                tried.append(f"embedded table: tables hold shifting-equilibrium values only (asked {model})")
                continue
            o = dict(options or {})
            if o.get("only") or o.get("omit") or o.get("insert") or o.get("ions"):
                tried.append("embedded table: tables are for the default species options")
                continue
            t = tables.find(cr.propellant_key(plain), model)
            if t is None:
                tried.append("embedded table: no table for these reactants and temperatures")
                continue
            if not tables.covers(t, of, pc_Pa):
                a = t["axes"]
                tried.append(f"embedded table: O/F {of:g}, pc {pc_Pa:.4g} Pa is outside the table "
                             f"(O/F {a['of'][0]:g} to {a['of'][-1]:g}, pc {a['pc_Pa'][0]:.3g} to {a['pc_Pa'][-1]:.3g} Pa)")
                continue
            values = tables.point(t, of, pc_Pa, eps=eps, pe=pe_Pa, ambient_p=ambient_p_Pa)
            label = f"Embedded table ({t['pair']}): {t['source']}"
            values.update(source=label, source_kind="table",
                          source_detail="interpolated in O/F and ln(pc); nozzle by constant-gamma relations matched "
                                        f"to the table at area ratio {float(t['eps_ref']):g}")
            warn = ["embedded table used instead of NASA CEA: transport properties and species are not available",
                    *(f"not used: {x}" for x in tried)]
            return Evaluation("table", values, warn, label, TABLE_METHOD, tried, float(values["eps"]))
        if src == "screening":
            ref = _reference_for(plain, custom)
            if ref is None:
                tried.append("screening estimate: the propellant record has no reference performance (Tc, M, gamma)")
                continue
            values, warn = _screening(ref, of, pc_Pa, eps, pe_Pa, ambient_p_Pa)
            label = f"Screening estimate (ideal constant-gamma rocket) from reference values: {ref['source']}"
            values.update(source=label, source_kind="screening",
                          source_detail="c* and thrust coefficient from the ideal relations with the reference "
                                        "chamber temperature, molar mass and gamma")
            warn += ["screening estimate used: transport properties and species are not available",
                     *(f"not used: {x}" for x in tried)]
            return Evaluation("screening", values, warn, label, SCREENING_METHOD, tried, float(values["eps"]))
    raise SourceError("NO_DATA_SOURCE", "no data source can answer for this propellant and these conditions",
                      why="; ".join(tried) or "no source allowed",
                      fix="start the thermochemistry engine, stay inside an embedded table, or give the propellant "
                          "reference performance values", field="propellants")


def source_kind(values: Mapping[str, Any]) -> str:
    """cea | table | screening for stored result values (a NASA CEA result carries no source_kind)."""
    return str(values.get("source_kind") or "cea")


def estimate_record(method_id: str, label: str, input_sources: Mapping[str, str]) -> cr.CredibilityRecord:
    m = cr.load_methods().get(method_id)
    if m is None or m.kind != "estimate":
        m = cr.MethodRecord(method_id=method_id, title=method_id, module="thermo", kind="estimate", reference=label)
    rec = cr.evaluate(m, {}, input_sources)
    return rec.model_copy(update={"reference": label})
