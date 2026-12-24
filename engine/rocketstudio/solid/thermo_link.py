"""Combustion properties for the solid motor (SOL-04), only through the PRP-06 fallback chain of
T7 (rocketstudio.propellants.sources): NASA CEA, then an embedded table, then a screening
estimate from reference values. Every motor result names the source used, and a table or
screening value makes the result an ESTIMATE (T7 carry-over, PLAN 8.13).

Two ways to name the propellant in the project:
  library_id   a solid of data/propellants/library.json (KNSB, KNDX, KNER, APCP generic) at its
               default or a given oxidizer/fuel mass ratio
  reference    performance values entered by the user or read from a file (.ric): chamber
               temperature, molar mass, gamma, optionally c*, at a stated pressure, with a
               source. These go to the chain as a reference-performance propellant, so they are
               answered by the screening tier and labelled as such.
Density, the burn-rate law and gas viscosity are separate inputs (thermo does not give them for
a cast grain; viscosity comes from NASA CEA when it answered and transport was computed).

The chain is asked at one chamber pressure and at the motor's own area ratio; the properties
are then held constant over the burn (stated on the result).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..core import credibility as cr
from ..propellants import library, sources

REF_ID = "motor-propellant"


class ThermoLinkError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


@dataclass
class Gas:
    """Combustion products at the evaluation pressure, as the ballistics uses them."""
    Tc: float                # K
    M: float                 # kg/mol
    gamma: float
    cstar: float             # m/s
    cf_vac: float            # ideal vacuum thrust coefficient at the motor's area ratio
    pe_over_pc: float
    eps: float
    pc_eval: float           # Pa
    mu: float | None         # Pa s (None: not available from this source)
    kind: str                # cea | table | screening
    label: str               # the source, as shown on the result
    method_id: str
    badge: str               # credibility badge of the thermo values
    warnings: list[str] = field(default_factory=list)
    input_sources: dict[str, str] = field(default_factory=dict)
    credibility: Any = None

    @property
    def R(self) -> float:
        from ..propellants.ideal import R_UNIVERSAL
        return R_UNIVERSAL / self.M

    def as_dict(self) -> dict[str, Any]:
        return {"Tc_K": self.Tc, "M_kg_mol": self.M, "gamma": self.gamma, "cstar_m_s": self.cstar,
                "Cf_vac_ideal": self.cf_vac, "pe_over_pc": self.pe_over_pc, "eps": self.eps,
                "pc_evaluated_Pa": self.pc_eval, "mu_Pa_s": self.mu, "source": self.label, "source_kind": self.kind,
                "method_id": self.method_id, "badge": self.badge, "through": "rocketstudio.propellants.sources"}


def _reference_doc(ref: Mapping[str, Any], name: str) -> dict:
    rec = {"id": REF_ID, "name": name or "Motor propellant (entered values)", "kind": "solid",
           "reference_performance": dict(ref), "source": ref.get("source")}
    try:
        clean = library.validate_propellant(rec)
    except library.LibraryError as exc:
        raise ThermoLinkError(exc.code, exc.message, exc.why, exc.fix,
                              "propellant.reference" + (("." + exc.field.split(".")[-1]) if exc.field else "")) from None
    return {"schema": library.SCHEMA, "ingredients": [], "propellants": [clean]}


def resolve(spec: Mapping[str, Any]) -> tuple[dict, float, dict | None, dict[str, str]]:
    """(propellants, of, custom library document, input sources) for the chain from the
    project's propellant block."""
    lib_id, ref = spec.get("library_id"), spec.get("reference")
    if (lib_id is None) == (ref is None):
        raise ThermoLinkError("PROPELLANT_SPEC", "give exactly one of propellant.library_id or propellant.reference",
                              field="propellant")
    if ref is not None:
        doc = _reference_doc(ref, str(spec.get("name") or ""))
        props = {"fuel": [{"name": library.REF_PREFIX + REF_ID, "fraction": 1.0, "T_K": None}], "oxidizer": []}
        src = {"combustion properties": "entered reference values: " + str(ref.get("source", ""))[:300]}
        return props, float(ref.get("of") or 0.0), doc, src
    rec = next((r for r in library.bundled()["library"].get("solids", []) if r["id"] == lib_id), None)
    custom = None
    if rec is None:
        custom = library._safe_custom()
        rec = next((r for r in custom.get("propellants", []) if r["id"] == lib_id and r.get("kind") == "solid"), None)
    if rec is None:
        raise ThermoLinkError("UNKNOWN_PROPELLANT", f"no solid propellant {lib_id!r} in the library",
                              fix="one of: " + ", ".join(r["id"] for r in library.bundled()["library"].get("solids", [])),
                              field="propellant.library_id")
    props = {"fuel": rec["fuel"], "oxidizer": rec.get("oxidizer", [])}
    of = float(spec["of"]) if spec.get("of") is not None else float(rec.get("of_default") or 0.0)
    src = {"propellant": f"data/propellants/library.json, {lib_id}: " + str(rec.get("source", ""))[:300],
           "of": "user input" if spec.get("of") is not None else "library default (a starting value, not data)"}
    return props, of, custom, src


def evaluate(spec: Mapping[str, Any], pc: float, eps: float, ambient_p: float = 101325.0,
             order: Sequence[str] | None = None) -> Gas:
    """One point through the fallback chain at the motor's area ratio."""
    props, of, custom, src = resolve(spec)
    try:
        ev = sources.evaluate(props, of, float(pc), eps=float(eps), ambient_p_Pa=float(ambient_p), sources=order,
                              custom=custom)
    except sources.SourceError as exc:
        raise ThermoLinkError(exc.code, exc.message, exc.why, exc.fix, "propellant") from None
    v = ev.values
    if ev.kind == "cea":
        from ..propellants.module import ThermoInputs, credibility_for
        ti = ThermoInputs.model_validate({"propellants": props, "of": of, "pc_Pa": float(pc), "eps": float(eps),
                                          "ambient_p_Pa": float(ambient_p)})
        rec = credibility_for(ti, float(v.get("eps") or eps))
    else:
        rec = sources.estimate_record(ev.method_id, ev.label, src)
    need = ("Tc_K", "M_kg_mol", "gamma", "cstar_m_s", "Cf_vac", "pe_Pa")
    missing = [k for k in need if v.get(k) is None]
    if missing:
        raise ThermoLinkError("THERMO_INCOMPLETE", "the thermochemistry source did not return " + ", ".join(missing),
                              why=ev.label, field="propellant")
    mu = v.get("mu_Pa_s")
    if spec.get("viscosity_Pa_s") is not None:
        mu = float(spec["viscosity_Pa_s"])
        src["viscosity"] = "user input"
    elif mu is not None:
        src["viscosity"] = "NASA CEA transport properties, chamber"
    return Gas(Tc=float(v["Tc_K"]), M=float(v["M_kg_mol"]), gamma=float(v["gamma"]), cstar=float(v["cstar_m_s"]),
               cf_vac=float(v["Cf_vac"]), pe_over_pc=float(v["pe_Pa"]) / float(pc), eps=float(v.get("eps") or eps),
               pc_eval=float(pc), mu=None if mu is None else float(mu), kind=ev.kind, label=ev.label, method_id=ev.method_id,
               badge=rec.badge, warnings=list(ev.warnings), input_sources=src, credibility=rec)


def is_estimate(gas: Gas) -> bool:
    return gas.kind != "cea" or gas.badge != cr.VERIFIED
