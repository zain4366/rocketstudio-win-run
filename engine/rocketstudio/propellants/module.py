"""The thermo module of the project pipeline (PRP-01, PRP-02 through SH-06 / API-01).

Wraps rocketstudio.thermo (T1; NASA CEA) for `python -m rocketstudio solve thermo <project>` and
the sidecar: an input model (schema order of the project file), the solver, engine versions for
provenance and the cache key, and the credibility record (HLP-07, PLAN 8.13). rocketstudio.thermo
itself is unchanged (its files are covered by the T1 and T2 results hashes).

T7: the solver goes through the PRP-06 fallback chain (rocketstudio.propellants.sources): NASA CEA,
then an embedded table, then a screening estimate, and the result names the source used. A NASA CEA
result is exactly what it was in T5; a fallback result has the same keys (what its source cannot
give is null) plus source_kind and source_detail, and is always an ESTIMATE (PLAN 8.13). The
solver setting "thermo_sources" lists the tiers that may be used, in order (the sidecar leaves
"cea" out when it solves in its own process, because NASA CEA only ever runs in an engine worker).

Values (SI) written to results.thermo.values:
  the RocketResult.summary() keys (Tc_K, M_kg_mol, gamma, ..., Isp_vac_s, Isp_amb_s, eps, source),
  c_e_m_s, c_vac_m_s, and stations.{chamber, throat, exit} with the full state and the species
  mole fractions above 5e-6. A property CEA did not compute (transport off) is null.
"""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..core import credibility as cr
from ..core.modules import SolverOutput

MOLE_FRACTION_FLOOR = 5e-6          # CEA's own print threshold (trace = 5e-6)
MODULE_ID = "thermo"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Component(_M):
    name: str = Field(min_length=1)          # NASA CEA species or data/propellants ingredient id
    fraction: float = Field(1.0, gt=0)      # mass fraction within its role
    T_K: float | None = Field(None, gt=0)   # reactant temperature; None = CEA default


class Propellants(_M):
    fuel: list[Component] = Field(min_length=1)
    oxidizer: list[Component] = Field(default_factory=list)


class ThermoOptions(_M):
    only: list[str] | None = None            # restrict products (CEA 'only')
    omit: list[str] | None = None
    insert: list[str] | None = None          # condensed species to start with (CEA 'insert')
    ions: bool = False
    transport: bool = True


class ThermoInputs(_M):
    """Inputs of one rocket point (PRP-01/02). Give exactly one of eps or pe_Pa."""

    propellants: Propellants
    of: float = Field(ge=0)
    pc_Pa: float = Field(gt=0)
    eps: float | None = None
    pe_Pa: float | None = None
    model: Literal["shifting", "frozen_chamber", "frozen_throat"] = "shifting"
    ambient_p_Pa: float = Field(101325.0, ge=0)
    options: ThermoOptions = Field(default_factory=ThermoOptions)

    @model_validator(mode="after")
    def _one_exit(self):
        if (self.eps is None) == (self.pe_Pa is None):
            raise ValueError("give exactly one of eps or pe_Pa")
        return self


def _num(x: Any) -> Any:
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def station_dict(st: Any) -> dict[str, Any]:
    """StationState (rocketstudio.thermo) -> JSON-able dict in SI; non-finite -> null."""
    d = {
        "p_Pa": st.p, "T_K": st.T, "rho_kg_m3": st.rho, "h_J_kg": st.h, "s_J_kgK": st.s,
        "M_kg_mol": st.M, "MW_kg_mol": st.MW, "gamma_s": st.gamma_s,
        "cp_eq_J_kgK": st.cp_eq, "cp_fr_J_kgK": st.cp_fr, "cv_eq_J_kgK": st.cv_eq, "cv_fr_J_kgK": st.cv_fr,
        "mu_Pa_s": st.mu, "k_eq_W_mK": st.k_eq, "k_fr_W_mK": st.k_fr, "Pr_eq": st.Pr_eq, "Pr_fr": st.Pr_fr,
        "a_m_s": st.a, "mach": st.mach, "eps": st.eps, "frozen": bool(st.frozen),
        "mole_fractions": {k: v for k, v in st.mole_fractions.items() if v >= MOLE_FRACTION_FLOOR},
    }
    return {k: _num(v) for k, v in d.items()}


def result_values(r: Any) -> dict[str, Any]:
    v = {k: _num(x) for k, x in r.summary().items()}
    v["c_e_m_s"] = _num(r.c_e)
    v["c_vac_m_s"] = _num(r.c_vac)
    v["stations"] = {"chamber": station_dict(r.chamber), "throat": station_dict(r.throat),
                     "exit": station_dict(r.exit)}
    return v


def _cea_props(inputs: ThermoInputs) -> dict[str, list]:
    return {role: [[c.name, c.fraction, c.T_K] for c in getattr(inputs.propellants, role)]
            for role in ("fuel", "oxidizer")}


def input_sources(inputs: ThermoInputs) -> dict[str, str]:
    """Input pedigree (HLP-07): where every input came from."""
    from . import library
    ing = library.all_ingredients()
    src: dict[str, str] = {}
    for role in ("fuel", "oxidizer"):
        for c in getattr(inputs.propellants, role):
            rec = ing.get(c.name)
            if rec is not None:
                s = str(rec.get("source", ""))
                src[f"{role} {c.name}"] = (f"data/propellants/{rec.get('file', 'ingredients.json')}: "
                                           + (s[:300] + ("..." if len(s) > 300 else "")))
            elif c.name.startswith(library.REF_PREFIX):
                ref = library.find_reference(c.name) or {}
                src[f"{role} {c.name}"] = "reference performance of the propellant record: " + str(ref.get("source", "?"))[:300]
            else:
                src[f"{role} {c.name}"] = ("NASA CEA database species (thermo.lib from NASA/TP-2002-211556, "
                                           "as shipped with the pinned cea package)")
    for k in ("of", "pc_Pa", "eps", "pe_Pa", "ambient_p_Pa"):
        if getattr(inputs, k) is not None:
            src[k] = "user input"
    return src


def credibility_for(inputs: ThermoInputs, eps_result: float) -> cr.CredibilityRecord:
    o = inputs.options
    default_species = not (o.only or o.omit or o.insert or o.ions)
    evaluated = {
        "propellants": cr.propellant_key(inputs.propellants),
        "of": inputs.of, "pc_Pa": inputs.pc_Pa,
        "eps": inputs.eps if inputs.eps is not None else eps_result,
        "species_options": "default" if default_species else "custom",
    }
    method_id = f"thermo.cea.rocket.{inputs.model}"
    m = cr.load_methods().get(method_id)
    if m is None:
        m = cr.MethodRecord(method_id=method_id, title=method_id, module=MODULE_ID, kind="estimate",
                            reference="NASA CEA (no method record)")
    return cr.evaluate(m, evaluated, input_sources(inputs))


def solve(inputs: ThermoInputs, upstream: dict, settings: dict, ctx: Any) -> SolverOutput:
    """PRP-01/PRP-02 rocket point through the PRP-06 chain: NASA CEA (rocketstudio.thermo.rocket),
    else an embedded table, else a screening estimate; the result names its source."""
    from . import sources
    order = (settings or {}).get(sources.SOURCE_SETTING)
    ev = sources.evaluate(inputs.propellants, inputs.of, inputs.pc_Pa, eps=inputs.eps, pe_Pa=inputs.pe_Pa,
                          model=inputs.model, ambient_p_Pa=inputs.ambient_p_Pa,
                          options=inputs.options.model_dump(mode="python"), sources=order)
    if ev.kind == "cea":
        cred = credibility_for(inputs, ev.eps)
    else:
        cred = sources.estimate_record(ev.method_id, ev.label, input_sources(inputs))
    return SolverOutput(values=ev.values, warnings=list(ev.warnings), credibility=[cred])


def engines() -> dict[str, str]:
    """NASA CEA's version for provenance and the cache key, without loading CEA when it is not
    loaded yet (the sidecar's own process never imports it; ADR-002 finding 6)."""
    from ..thermo import api
    if api._CEA is not None:
        return {"NASA CEA": api.cea_version()}
    try:
        from importlib.metadata import version
        return {"NASA CEA": str(version("cea"))}
    except Exception:  # noqa: BLE001 - not installed: the fallback tiers answer and say so
        return {"NASA CEA": "not installed"}


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, ThermoInputs, engines, task="T5")
