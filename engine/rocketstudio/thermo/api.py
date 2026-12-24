"""Chemical equilibrium and rocket performance via NASA CEA, in SI (PRP-01, PRP-02, PRP-05).

Public functions
    equilibrium(problem, reactants, p, T=None, ...) -> EquilibriumResult   (TP or HP)
    rocket(propellants, of, pc, eps=None, pe=None, model="shifting", ambient_p=101325.0, ...)
        -> RocketResult (chamber, throat, exit; c*, Cf, Isp vac/ambient)

All inputs and outputs are SI (Pa, K, J/kg, kg/mol, Pa s, W/(m K), m/s); Isp is also given
in seconds with g0 = 9.80665 m/s^2. Every result carries `source` = "NASA CEA <version>".
Rocket problems use CEA's infinite-area combustor (IAC). Finite-area combustors are not
exposed in T1.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from . import units
from .ingredients import CustomReactant, IngredientError, library, resolve

# PLAN 8.3 bounds (inputs outside them give a warning, not an error)
PC_RANGE_PA = (0.1e6, 30.0e6)
OF_RANGE = (0.1, 20.0)
EPS_RANGE = (1.0, 200.0)
SUMMERFIELD_RATIO = 0.4     # pe/pa below which separation is likely (screening)
TRACE = 1.0e-12             # mole fractions below this are dropped from results
FROZEN_PRODUCT_FLOOR = 1.0e-10   # products kept for the frozen pass (T1 diag_frozen2)
FROZEN_CHAMBER_RTOL = 1.0e-6     # frozen pass must reproduce the shifting chamber state

MODELS = {"shifting": None, "frozen_chamber": 1, "frozen_throat": 2}


class ThermoError(RuntimeError):
    """Error with the sidecar error shape (PLAN 9): code, message, why, fix, field."""

    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why,
                "fix": self.fix, "field": self.field}


# --------------------------------------------------------------------------- CEA access

_CEA = None
_CEA_DATA_DIR: str | None = None


def _cea():
    """Import NASA CEA once and load its data from a known folder.

    cea's own init() searches the current working directory first, then CEA_DATA_DIR,
    then the packaged cea/data, so a stray thermo.lib in whatever folder the program was
    started from would silently replace NASA's data. We skip that automatic init and load
    ROCKETSTUDIO_CEA_DATA if set, else the packaged cea/data folder.
    """
    global _CEA, _CEA_DATA_DIR
    if _CEA is None:
        import os
        import sys
        from pathlib import Path

        already = "cea" in sys.modules
        os.environ.setdefault("CEA_SKIP_INIT", "1")
        try:
            import cea  # noqa: PLC0415  (imported lazily so units/ingredients work without it)
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise ThermoError("CEA_MISSING", "NASA CEA (pip package 'cea') is not installed",
                              why=str(exc), fix="run tools\\run_T1.ps1 -Stage venv") from None
        data = os.environ.get("ROCKETSTUDIO_CEA_DATA") or str(Path(cea.__file__).parent / "data")
        is_init = getattr(cea, "is_initialized", None)
        if callable(is_init) and is_init():
            _CEA_DATA_DIR = "initialised before rocketstudio.thermo (cea default search)" \
                if already else "initialised by cea import"
        elif hasattr(cea, "init"):
            if not (Path(data) / "thermo.lib").is_file():
                raise ThermoError("CEA_DATA_MISSING", f"thermo.lib not found in {data}",
                                  fix="reinstall cea or set ROCKETSTUDIO_CEA_DATA")
            cea.init(data)
            _CEA_DATA_DIR = data
        _CEA = cea
    return _CEA


def cea_data_dir() -> str | None:
    """Folder CEA's thermo.lib/trans.lib were loaded from (or how CEA was initialised)."""
    _cea()
    return _CEA_DATA_DIR


def cea_version() -> str:
    c = _cea()
    return str(getattr(c, "__version__", "unknown"))


def source_tag() -> str:
    """'NASA CEA <version>' as required on every result (ADR-002)."""
    c = _cea()
    lib = getattr(c, "lib_version", None)
    libv = lib() if callable(lib) else None
    tag = f"NASA CEA {cea_version()}"
    if libv and str(libv) != cea_version():
        tag += f" (libcea {libv})"
    return tag


# ------------------------------------------------------------------------ result types

@dataclass
class StationState:
    """Gas state at one station, SI. `frozen` marks stations computed with frozen composition."""

    p: float                  # Pa
    T: float                  # K
    rho: float                # kg/m^3
    h: float                  # J/kg
    s: float                  # J/(kg K)
    M: float                  # kg/mol, CEA "M (1/n)": mixture mass per mole of gas
    MW: float                 # kg/mol, molecular weight including condensed species
    gamma_s: float            # isentropic exponent
    cp_eq: float              # J/(kg K)
    cp_fr: float
    cv_eq: float
    cv_fr: float
    mu: float                 # Pa s
    k_eq: float               # W/(m K)
    k_fr: float
    Pr_eq: float
    Pr_fr: float
    a: float                  # m/s, sonic velocity
    mach: float
    eps: float | None         # area ratio A/At (None at chamber / for equilibrium)
    frozen: bool
    mole_fractions: dict[str, float] = field(default_factory=dict)

    @property
    def cp(self) -> float:
        return self.cp_fr if self.frozen else self.cp_eq

    @property
    def k(self) -> float:
        return self.k_fr if self.frozen else self.k_eq

    @property
    def Pr(self) -> float:
        return self.Pr_fr if self.frozen else self.Pr_eq


@dataclass
class EquilibriumResult:
    """PRP-01 equilibrium (TP or HP) in SI."""

    problem: str
    state: StationState
    converged: bool
    source: str
    solve_time_s: float
    mass_fractions: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    # convenience aliases
    @property
    def T(self) -> float:
        return self.state.T

    @property
    def M(self) -> float:
        return self.state.M

    @property
    def gamma(self) -> float:
        return self.state.gamma_s


@dataclass
class RocketResult:
    """PRP-01 / PRP-02 rocket performance in SI.

    Headline chamber values (gamma, Cp, k, Pr) are the ones that govern the chosen nozzle
    model: frozen-composition values for "frozen_chamber", equilibrium values for "shifting"
    and "frozen_throat" (whose chamber-to-throat flow is in equilibrium). Both sets are
    always available on `chamber`. Frozen gamma = cp_fr / (cp_fr - R/M), the expression CEA
    uses at its frozen stations (rocket.f90), with condensed species in cp_fr.
    """

    model: str
    of: float
    pc: float                 # Pa
    ambient_p: float          # Pa
    chamber: StationState
    throat: StationState
    exit: StationState
    c_star: float             # m/s
    c_vac: float              # m/s, vacuum effective exhaust velocity
    c_e: float                # m/s, exit velocity (= CEA "Isp", ideal expansion to pe)
    Isp_vac: float            # s
    Isp_amb: float            # s, at ambient_p with this nozzle (pa*Ae term)
    Cf_vac: float
    Cf_amb: float
    eps: float                # Ae/At
    source: str
    solve_time_s: float
    warnings: list[str] = field(default_factory=list)

    @property
    def Tc(self) -> float:
        return self.chamber.T

    @property
    def M(self) -> float:
        return self.chamber.M

    @property
    def _frozen_headline(self) -> bool:
        return self.model == "frozen_chamber"

    @property
    def gamma_eq(self) -> float:
        """Chamber equilibrium isentropic exponent (CEA gamma_s at the chamber)."""
        return self.chamber.gamma_s

    @property
    def gamma_fr(self) -> float:
        """Chamber frozen isentropic exponent cp_fr / (cp_fr - R/M)."""
        r_spec = 8314.51 / (self.chamber.M * 1000.0)        # J/(kg K) per kg of mixture
        return self.chamber.cp_fr / (self.chamber.cp_fr - r_spec)

    @property
    def gamma(self) -> float:
        return self.gamma_fr if self._frozen_headline else self.gamma_eq

    @property
    def Cp(self) -> float:
        return self.chamber.cp_fr if self._frozen_headline else self.chamber.cp_eq

    @property
    def mu(self) -> float:
        return self.chamber.mu

    @property
    def k(self) -> float:
        return self.chamber.k_fr if self._frozen_headline else self.chamber.k_eq

    @property
    def Pr(self) -> float:
        return self.chamber.Pr_fr if self._frozen_headline else self.chamber.Pr_eq

    @property
    def pe(self) -> float:
        return self.exit.p

    @property
    def Me(self) -> float:
        return self.exit.mach

    @property
    def Te(self) -> float:
        return self.exit.T

    def summary(self) -> dict[str, float | str]:
        """Flat dict of the headline numbers (SI) for metrics and JSON."""
        return {
            "Tc_K": self.Tc, "M_kg_mol": self.M, "gamma": self.gamma, "gamma_eq": self.gamma_eq,
            "gamma_fr": self.gamma_fr, "Cp_J_kgK": self.Cp,
            "mu_Pa_s": self.mu, "k_W_mK": self.k, "Pr": self.Pr, "cstar_m_s": self.c_star,
            "Cf_vac": self.Cf_vac, "Cf_amb": self.Cf_amb, "Isp_vac_s": self.Isp_vac,
            "Isp_amb_s": self.Isp_amb, "pe_Pa": self.pe, "Me": self.Me, "Te_K": self.Te,
            "eps": self.eps, "source": self.source,
        }


# ------------------------------------------------------------------ input normalisation

@dataclass(frozen=True)
class Component:
    """One reactant: CEA database name, ingredients.json id, or inline custom dict."""

    name: Any
    fraction: float = 1.0          # mass (or mole) fraction within its role
    T: float | None = None         # K; None = CEA database default / ingredient T_K


def _as_component(x: Any) -> Component:
    if isinstance(x, Component):
        return x
    if isinstance(x, str):
        return Component(x)
    if isinstance(x, Mapping):
        if "formula" in x:                       # inline custom reactant
            return Component(_freeze(x), float(x.get("fraction", 1.0)), x.get("T"))
        return Component(x["name"], float(x.get("fraction", x.get("amount", 1.0))), x.get("T"))
    if isinstance(x, (tuple, list)):
        name = x[0]
        frac = float(x[1]) if len(x) > 1 else 1.0
        T = None if len(x) < 3 or x[2] is None else float(x[2])
        return Component(_freeze(name) if isinstance(name, Mapping) else name, frac, T)
    raise ThermoError("BAD_REACTANT", f"cannot read reactant {x!r}", field="reactants")


def _freeze(d: Mapping[str, Any]):
    """Hashable form of an inline custom reactant (for solver caching)."""
    return tuple(sorted((k, _freeze(v) if isinstance(v, Mapping) else v) for k, v in d.items()))


def _thaw(x):
    if isinstance(x, tuple) and x and all(isinstance(i, tuple) and len(i) == 2 for i in x):
        return {k: _thaw(v) for k, v in x}
    return x


def _resolve(comp: Component, lib) -> tuple[Any, float | None]:
    name = comp.name
    if isinstance(name, tuple):
        name = _thaw(name)
    try:
        return resolve(name, comp.T, lib)
    except IngredientError as exc:
        raise ThermoError("BAD_INGREDIENT", str(exc), field="reactants") from None


# --------------------------------------------------------------------- solver caching

_REACTANT_CACHE: dict[Any, Any] = {}
_SOLVER_CACHE: dict[Any, tuple[Any, Any, Any, Any]] = {}
_SOLVER_CACHE_MAX = 64


def _cea_reactant(spec: Any):
    c = _cea()
    if isinstance(spec, CustomReactant):
        r = _REACTANT_CACHE.get(spec)
        if r is None:
            r = c.Reactant(spec.name, formula=spec.formula_dict, enthalpy=spec.h_kJ_per_mol,
                           enthalpy_units="kJ/mol", temperature=spec.T_K)
            _REACTANT_CACHE[spec] = r
        return r
    return spec


def _default_T(spec: Any) -> float:
    """Temperature for a database reactant given without one: its single allowed T, else 298.15."""
    c = _cea()
    try:
        lo, hi = c.Reactant(str(spec)).get_valid_temperature_range()
    except Exception:  # noqa: BLE001 - unknown name: CEA reports it when the mixture is built
        return 298.15
    if abs(hi - lo) < 1e-9:
        return float(lo)
    return min(max(298.15, float(lo)), float(hi))


def _solvers(kind: str, specs: tuple, only, omit, insert, ions: bool, transport: bool):
    key = (kind, specs, only, omit, insert, ions, transport)
    hit = _SOLVER_CACHE.get(key)
    if hit is not None:
        return hit
    c = _cea()
    reac_list = [_cea_reactant(s) for s in specs]
    reac = c.Mixture(reac_list, ions=ions)    # reactant and product element lists must match
    if only:
        prod = c.Mixture(list(only), ions=ions)
    else:
        prod = c.Mixture(reac_list, products_from_reactants=True, omit=list(omit or ()), ions=ions)
    if kind == "rocket":
        solver = c.RocketSolver(prod, reactants=reac, transport=transport, ions=ions,
                                insert=list(insert or ()))
        soln = c.RocketSolution(solver)
    else:
        solver = c.EqSolver(prod, reactants=reac, transport=transport, ions=ions,
                            insert=list(insert or ()))
        soln = c.EqSolution(solver)
    if len(_SOLVER_CACHE) >= _SOLVER_CACHE_MAX:
        _SOLVER_CACHE.pop(next(iter(_SOLVER_CACHE)))
    _SOLVER_CACHE[key] = (reac, prod, solver, soln)
    return reac, prod, solver, soln


def clear_cache() -> None:
    _SOLVER_CACHE.clear()
    _REACTANT_CACHE.clear()


# ------------------------------------------------------------------- state extraction

def _arr(x, i):
    try:
        return float(x[i])
    except TypeError:
        return float(x)


def _k_from_pr(mu, cp, pr, k_raw):
    """Conductivity in W/(m K) from CEA's own Prandtl number (k = mu cp / Pr).

    CEA's Python docstrings give conductivity as uW/(cm K) while its printed tables use
    mW/(cm K); deriving k from Pr makes the result independent of that ambiguity. The raw
    value is kept only as a fallback when Pr is not available.
    """
    if pr > 0 and mu > 0 and cp > 0:          # False for NaN as well
        return mu * cp / pr
    return units.uw_cm_k_to_w_m_k(k_raw)


def _state(sol, i: int | None, frozen: bool, eps: float | None, mach: float | None,
           a: float | None, transport: bool = True) -> StationState:
    g = (lambda name: _arr(getattr(sol, name), i)) if i is not None else \
        (lambda name: float(getattr(sol, name)))

    def gt(name):
        """Transport property, NaN when transport is off or CEA does not provide it."""
        if not transport:
            return float("nan")
        try:
            return g(name)
        except Exception:  # noqa: BLE001
            return float("nan")

    mu = units.mp_to_pa_s(gt("viscosity"))
    cp_eq = units.kj_to_j(g("cp_eq"))
    cp_fr = units.kj_to_j(g("cp_fr"))
    pr_eq, pr_fr = gt("Pr_eq"), gt("Pr_fr")
    M = units.kmol_to_mol_mass(g("M"))
    T = g("T")
    gamma = g("gamma_s")
    if a is None:
        # CEA definition of reported sound speed: sqrt(R T gamma_s / M)
        a = math.sqrt(8314.51 * T * gamma / g("M")) if gamma > 0 else float("nan")
    xs = {}
    for name, v in sol.mole_fractions.items():
        x = _arr(v, i) if i is not None else float(v)
        if x > TRACE:
            xs[name] = x
    return StationState(
        p=units.bar_to_pa(g("P")), T=T, rho=g("density"), h=units.kj_to_j(g("enthalpy")),
        s=units.kj_to_j(g("entropy")), M=M, MW=units.kmol_to_mol_mass(g("MW")), gamma_s=gamma,
        cp_eq=cp_eq, cp_fr=cp_fr, cv_eq=units.kj_to_j(g("cv_eq")), cv_fr=units.kj_to_j(g("cv_fr")),
        mu=mu, k_eq=_k_from_pr(mu, cp_eq, pr_eq, gt("conductivity_eq")),
        k_fr=_k_from_pr(mu, cp_fr, pr_fr, gt("conductivity_fr")), Pr_eq=pr_eq, Pr_fr=pr_fr,
        a=a, mach=0.0 if mach is None else mach, eps=eps, frozen=frozen, mole_fractions=xs,
    )


def _range_warnings(pc: float | None = None, of: float | None = None,
                    eps: float | None = None) -> list[str]:
    w = []
    if pc is not None and not (PC_RANGE_PA[0] <= pc <= PC_RANGE_PA[1]):
        w.append(f"chamber pressure {pc:.4g} Pa is outside the PLAN 8.3 range "
                 f"{PC_RANGE_PA[0]:.3g}-{PC_RANGE_PA[1]:.3g} Pa")
    if of is not None and not (OF_RANGE[0] <= of <= OF_RANGE[1]):
        w.append(f"O/F {of:.4g} is outside the PLAN 8.3 range {OF_RANGE[0]}-{OF_RANGE[1]}")
    if eps is not None and not (EPS_RANGE[0] <= eps <= EPS_RANGE[1]):
        w.append(f"area ratio {eps:.4g} is outside the PLAN 8.3 range {EPS_RANGE[0]}-{EPS_RANGE[1]}")
    return w


# ----------------------------------------------------------------------- equilibrium

def equilibrium(problem: str, reactants: Sequence[Any], p: float, T: float | None = None, *,
                basis: str = "mass", only: Sequence[str] | None = None,
                omit: Sequence[str] | None = None, insert: Sequence[str] | None = None,
                ions: bool = False, transport: bool = True) -> EquilibriumResult:
    """PRP-01: equilibrium at assigned (T, p) ["TP"] or (reactant enthalpy, p) ["HP"].

    reactants: components as (name, amount, T_reactant) tuples, dicts or Component; amount is
    a mass fraction (basis="mass") or moles (basis="moles"). p in Pa, T in K (TP only).
    """
    problem = problem.upper()
    if problem not in ("TP", "HP"):
        raise ThermoError("BAD_PROBLEM", f"problem must be TP or HP, got {problem}", field="problem")
    if problem == "TP" and T is None:
        raise ThermoError("MISSING_T", "TP problem needs T", field="T")
    if not (p > 0):
        raise ThermoError("BAD_P", "pressure must be > 0 Pa", field="p")
    c = _cea()
    import numpy as np  # noqa: PLC0415

    lib = library()
    comps = [_as_component(r) for r in reactants]
    resolved = [_resolve(cp, lib) for cp in comps]
    specs = tuple(s for s, _ in resolved)
    if len(set(specs)) != len(specs):
        raise ThermoError("DUPLICATE_REACTANT", "a reactant appears twice", field="reactants")
    t0 = time.perf_counter()
    reac, _prod, solver, soln = _solvers("eq", specs, tuple(only or ()), tuple(omit or ()),
                                         tuple(insert or ()), ions, transport)
    amounts = np.array([cp.fraction for cp in comps], dtype=np.float64)
    if basis == "moles":
        w = np.asarray(reac.moles_to_weights(amounts), dtype=np.float64)
    elif basis == "mass":
        w = amounts
    else:
        raise ThermoError("BAD_BASIS", "basis must be 'mass' or 'moles'", field="basis")
    w = w / w.sum()
    p_bar = units.pa_to_bar(p)
    if problem == "TP":
        solver.solve(soln, c.TP, float(T), p_bar, w)
    else:
        T_reac = np.array([t if t is not None else _default_T(s) for s, t in resolved],
                          dtype=np.float64)
        h0 = reac.calc_property(c.ENTHALPY, w, T_reac)          # J/kg
        solver.solve(soln, c.HP, h0 / c.R, p_bar, w)
    dt = time.perf_counter() - t0
    if not soln.converged:
        raise ThermoError("NOT_CONVERGED", f"CEA {problem} equilibrium did not converge",
                          why=f"last_error={getattr(soln, 'last_error', '?')}",
                          fix="check reactant temperatures and pressure")
    st = _state(soln, None, frozen=False, eps=None, mach=None, a=None, transport=transport)
    mf = {k: float(v) for k, v in soln.mass_fractions.items() if float(v) > TRACE}
    return EquilibriumResult(problem=problem, state=st, converged=True, source=source_tag(),
                             solve_time_s=dt, mass_fractions=mf,
                             warnings=_range_warnings(pc=None))


# --------------------------------------------------------------------------- rocket

def _normalise_propellants(propellants: Any) -> tuple[list[Component], list[Component]]:
    """Accept {"fuel": [...], "oxidizer": [...]} or a (fuel, oxidizer) pair of lists/names."""
    if isinstance(propellants, Mapping):
        fu = propellants.get("fuel", [])
        ox = propellants.get("oxidizer", propellants.get("oxidant", []))
    else:
        fu, ox = propellants
    fu = [fu] if isinstance(fu, (str, Component)) or isinstance(fu, Mapping) else list(fu)
    ox = [ox] if isinstance(ox, (str, Component)) or isinstance(ox, Mapping) else list(ox)
    fuels = [_as_component(x) for x in fu]
    oxids = [_as_component(x) for x in ox]
    if not fuels:
        raise ThermoError("NO_FUEL", "at least one fuel component is required", field="propellants")
    return fuels, oxids


def rocket(propellants: Any, of: float, pc: float, eps: float | None = None,
           pe: float | None = None, model: str = "shifting", ambient_p: float = 101325.0, *,
           only: Sequence[str] | None = None, omit: Sequence[str] | None = None,
           insert: Sequence[str] | None = None, ions: bool = False,
           transport: bool = True) -> RocketResult:
    """PRP-01/PRP-02: rocket performance, infinite-area combustor, one exit station.

    propellants: {"fuel": [components], "oxidizer": [components]}; component fractions are
    mass fractions within fuel or oxidizer. of = oxidizer/fuel mass ratio. pc, pe, ambient_p
    in Pa. Give exactly one of eps (supersonic Ae/At >= 1) or pe (< pc).
    model: "shifting" (equilibrium expansion), "frozen_chamber", "frozen_throat".
    """
    if model not in MODELS:
        raise ThermoError("BAD_MODEL", f"model must be one of {sorted(MODELS)}", field="model")
    if (eps is None) == (pe is None):
        raise ThermoError("EXIT_SPEC", "give exactly one of eps or pe", field="eps")
    if eps is not None and eps < 1.0:
        raise ThermoError("BAD_EPS", "eps must be >= 1 (supersonic exit)", field="eps")
    if pe is not None and not (0 < pe < pc):
        raise ThermoError("BAD_PE", "pe must satisfy 0 < pe < pc", field="pe")
    if not (pc > 0) or not (of >= 0) or ambient_p < 0:
        raise ThermoError("BAD_INPUT", "pc > 0, of >= 0, ambient_p >= 0 required", field="pc")
    c = _cea()
    import numpy as np  # noqa: PLC0415

    lib = library()
    fuels, oxids = _normalise_propellants(propellants)
    comps = fuels + oxids
    resolved = [_resolve(cp, lib) for cp in comps]
    specs = tuple(s for s, _ in resolved)
    if len(set(specs)) != len(specs):
        raise ThermoError("DUPLICATE_REACTANT", "a reactant appears twice", field="propellants")

    t0 = time.perf_counter()
    reac, _prod, solver, soln = _solvers("rocket", specs, tuple(only or ()), tuple(omit or ()),
                                         tuple(insert or ()), ions, transport)
    nf = len(fuels)
    fw = np.zeros(len(comps)); ow = np.zeros(len(comps))
    ftot = sum(x.fraction for x in fuels)
    for j, x in enumerate(fuels):
        fw[j] = x.fraction / ftot
    if oxids:
        otot = sum(x.fraction for x in oxids)
        for j, x in enumerate(oxids):
            ow[nf + j] = x.fraction / otot
        w = np.asarray(reac.of_ratio_to_weights(ow, fw, float(of)), dtype=np.float64)
    else:
        w = fw
    T_reac = np.array([t if t is not None else _default_T(s) for s, t in resolved],
                      dtype=np.float64)
    h0 = reac.calc_property(c.ENTHALPY, w, T_reac)            # J/kg
    kw: dict[str, Any] = {"iac": True, "hc": float(h0 / c.R)}
    if eps is not None:
        kw["supar"] = [float(eps)]
    else:
        kw["pi_p"] = [float(pc / pe)]
    pc_bar = units.pa_to_bar(pc)
    frozen_note = None
    shift_ref = None
    condensed_at_freeze: list[str] = []
    if MODELS[model] is not None and not only:
        # Frozen flow in two passes (T1 finding, ADR-002): CEA 3.3.4's frozen expansion does
        # not converge, or returns NaN area ratio and Isp, when the product list is CEA's
        # full list of a few hundred species. Restricting it to the species present in the
        # shifting solution (as RP-1311 Example 12 does) converges and leaves the chamber
        # state unchanged to < 1e-6 (measured T1, results/T1/diag_frozen2.json).
        solver.solve(soln, w, pc_bar, **kw)
        if not soln.converged:
            raise ThermoError("NOT_CONVERGED", "CEA shifting pass of a frozen problem did not converge",
                              why=f"last_error={getattr(soln, 'last_error', '?')}")
        # Only stations up to the freeze point: after it the composition is fixed. Taking
        # species from downstream stations put solid K2CO3 next to liquid K2CO3 in the list,
        # which CEA then treats as independent species and the chamber state changed by 3.9 %
        # (T1, KNSB). The guards below catch any such change.
        n_frz = MODELS[model]
        present = set()
        for name, v in soln.mole_fractions.items():
            if max(_arr(v, i) for i in range(n_frz)) > FROZEN_PRODUCT_FLOOR:
                present.add(name)
        shift_ref = (_arr(soln.T, 0), _arr(soln.M, 0), _arr(soln.Isp_vacuum, 2))
        condensed_at_freeze = sorted(n for n in present if "(" in n)
        frozen_note = (f"frozen pass used the {len(present)} product species above "
                       f"{FROZEN_PRODUCT_FLOOR:g} mole fraction up to the freeze point")
        reac, _prod, solver, soln = _solvers("rocket", specs, tuple(sorted(present)), (),
                                             tuple(insert or ()), ions, transport)
    if MODELS[model] is not None:
        kw["n_frz"] = MODELS[model]
    solver.solve(soln, w, pc_bar, **kw)
    dt = time.perf_counter() - t0
    if not soln.converged:
        condensed = [k for k, v in soln.mole_fractions.items()
                     if "(" in k and _arr(v, 0) > FROZEN_PRODUCT_FLOOR]
        if MODELS[model] is not None and condensed:
            raise ThermoError(
                "FROZEN_CONDENSED_RANGE",
                "frozen expansion stopped: a condensed product left its data range",
                why=f"condensed products frozen at {model.split('_')[1]}: {condensed}; CEA stops "
                    "when the frozen temperature is more than 50 K outside a condensed "
                    "species' fitted range",
                fix="use the shifting model for propellants with condensed products", field="model")
        raise ThermoError("NOT_CONVERGED", "CEA rocket problem did not converge",
                          why=f"last_error={getattr(soln, 'last_error', '?')}",
                          fix="check O/F, pressures and reactant temperatures")
    if soln.num_pts < 3:
        raise ThermoError("NO_EXIT", f"CEA returned {soln.num_pts} stations, expected 3")

    eps_arr, mach, a = soln.ae_at, soln.Mach, soln.sonic_velocity
    frz = MODELS[model]
    st = []
    for i in range(3):
        frozen = frz is not None and i >= frz     # station 0 chamber, 1 throat, 2 exit
        st.append(_state(soln, i, frozen, None if i == 0 else _arr(eps_arr, i),
                         _arr(mach, i), _arr(a, i), transport=transport))
    ch, th, ex = st
    cstar = _arr(soln.c_star, 2)
    c_vac = _arr(soln.Isp_vacuum, 2)
    c_e = _arr(soln.Isp, 2)
    e = ex.eps
    c_amb = c_vac - ambient_p * e * cstar / pc
    if shift_ref is not None:
        T0, M0, cvac0 = shift_ref
        if abs(ch.T - T0) > FROZEN_CHAMBER_RTOL * T0 or abs(ch.M * 1000 - M0) > FROZEN_CHAMBER_RTOL * M0:
            if condensed_at_freeze:
                raise ThermoError(
                    "FROZEN_CONDENSED_UNSUPPORTED",
                    "frozen flow is not available for propellants with condensed products",
                    why=f"condensed products {condensed_at_freeze} at the freeze point: CEA's frozen "
                        "expansion either leaves their data range or, with a restricted species list, "
                        "changes the chamber state (T1, FR-T1-02); physically the frozen liquid would "
                        "be far below its melting point",
                    fix="use the shifting model", field="model")
            raise ThermoError("FROZEN_CHAMBER_MISMATCH",
                              "frozen pass changed the chamber state; result discarded",
                              why=f"chamber T {ch.T:.6g} K vs {T0:.6g} K, M {ch.M * 1000:.6g} vs "
                                  f"{M0:.6g} g/mol (shifting pass)")
        if c_vac > cvac0 * (1.0 + FROZEN_CHAMBER_RTOL):
            raise ThermoError("FROZEN_UNPHYSICAL",
                              "frozen vacuum Isp exceeds shifting-equilibrium Isp; result discarded",
                              why=f"frozen {c_vac / units.G0:.6g} s > shifting {cvac0 / units.G0:.6g} s")
    if not all(math.isfinite(x) for x in (cstar, c_vac, c_e, e)):
        raise ThermoError("NAN_RESULT", "CEA returned a non-finite performance value",
                          why=f"c*={cstar}, c_vac={c_vac}, c_e={c_e}, eps={e}")
    warn = _range_warnings(pc=pc, of=of if oxids else None, eps=e)
    if frozen_note:
        warn.append("method: " + frozen_note)
    if ambient_p > 0 and ex.p < SUMMERFIELD_RATIO * ambient_p:
        warn.append(f"exit pressure {ex.p:.4g} Pa is below {SUMMERFIELD_RATIO:.0%} of ambient: "
                    "flow separation likely (Summerfield criterion, screening only)")
    return RocketResult(
        model=model, of=float(of), pc=float(pc), ambient_p=float(ambient_p),
        chamber=ch, throat=th, exit=ex, c_star=cstar, c_vac=c_vac, c_e=c_e,
        Isp_vac=units.isp_s_from_m_s(c_vac), Isp_amb=units.isp_s_from_m_s(c_amb),
        Cf_vac=c_vac / cstar, Cf_amb=c_amb / cstar, eps=e, source=source_tag(),
        solve_time_s=dt, warnings=warn)
