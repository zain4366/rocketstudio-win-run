"""LIQ-01, LIQ-02, LIQ-07: the operating point and the engine's size from one target.

Ideal numbers come from the thermochemistry chain of T7 (NASA CEA, else the embedded table): c* and the vacuum thrust coefficient of a one-dimensional
expansion in equilibrium. The engine delivers them times two efficiencies:
    c* = eta_c c*_ideal          Cf_vac = eta_n Cf_vac,ideal          Cf = Cf_vac - (pa / pc) eps
    F = Cf pc At                 mdot = pc At / c*                    Isp = F / (mdot g0)
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from ..propellants import ideal
from .library import G0, LiquidError

TARGETS = ("vacuum_thrust", "mass_flow", "throat_diameter", "injector", "tank_pressure")
CSTAR_EFFICIENCY, NOZZLE_EFFICIENCY = 0.96, 0.95
EFFICIENCY_SOURCE = ("c* efficiency 0.96: between Huzel and Huang's 0.97 and the 0.963 of the Apollo ascent engine; nozzle efficiency 0.95 against equilibrium flow: the boundary-layer and kinetics "
                     "calculation of NASA TM-107318, Fig. 4.2.10, for the RL10")


class Combustion:
    """c*, the thrust coefficient and the exit state of one propellant pair at one area ratio, remembered per (pc, O/F)."""

    def __init__(self, propellants: Mapping[str, Any], eps: float | None = None, pe: float | None = None, model: str = "shifting", pc: float | None = None, of: float | None = None):
        self.propellants, self.model, self.eps = propellants, model, eps
        self._seen: dict[tuple[float, float], dict] = {}
        self.source, self.warnings, self.kind = "", [], ""
        if eps is None:                                            # the exit pressure is asked for at the design point: it fixes the area ratio
            v = self._evaluate(pc, of, None, pe)
            self.eps = float(v["eps"])

    def _evaluate(self, pc: float, of: float, eps: float | None, pe: float | None) -> dict:
        from ..propellants import sources
        from ..thermo.api import ThermoError
        try:
            ev = sources.evaluate(self.propellants, of, pc, eps=eps, pe_Pa=pe, model=self.model, ambient_p_Pa=0.0)
        except (ThermoError, sources.SourceError) as exc:
            if exc.code == "NAN_RESULT":              # CEA stops where a species freezes out of the expanding gas
                raise LiquidError("EXPANSION_NOT_SOLVED", f"NASA CEA finds no expansion to this exit at a mixture ratio of {of:.3g}", why="the gas is so cold there that part of it turns to liquid or ice", fix="a smaller area ratio, a mixture ratio nearer to the usual one, or the frozen model", field="operating.eps") from None
            raise LiquidError(exc.code, exc.message, why=getattr(exc, "why", ""), fix=getattr(exc, "fix", "") or "check the propellants, the mixture ratio and the chamber pressure", field="operating") from None
        self.source, self.kind = ev.label, ev.kind
        self.warnings = [w for w in ev.warnings if not w.startswith("method:")]
        return ev.values

    def at(self, pc: float, of: float) -> dict:
        key = (round(pc, 6), round(of, 12))
        if key not in self._seen:
            v = self._evaluate(pc, of, self.eps, None)
            ch, ex, th = (v["stations"][k] for k in ("chamber", "exit", "throat"))
            self._seen[key] = {"cstar_m_s": float(v["cstar_m_s"]), "cf_vac": float(v["Cf_vac"]), "tc_K": float(ch["T_K"]), "molar_mass_kg_mol": float(ch["M_kg_mol"]), "gamma": float(ch["gamma_s"]),
                               "pe_Pa": float(ex["p_Pa"]), "te_K": float(ex["T_K"]), "mach_exit": float(ex["mach"]), "gamma_exit": float(ex["gamma_s"]), "pt_Pa": float(th["p_Pa"]), "tt_K": float(th["T_K"]),
                               "sound_speed_m_s": math.sqrt(float(ch["gamma_s"]) * 8.314462618 / float(ch["M_kg_mol"]) * float(ch["T_K"])), "eps": self.eps}
        return self._seen[key]


class ConstantGas:
    """LIQ-01: an entered gas (temperature, molar mass, gamma) instead of a propellant pair: the constant-gamma nozzle of NASA SP-125."""

    kind, source, warnings = "entered", "entered gas, constant gamma", ()

    def __init__(self, tc_K: float, molar_mass_kg_mol: float, gamma: float, eps: float, cstar_m_s: float | None = None):
        self.T, self.M, self.g, self.eps, self._cstar = tc_K, molar_mass_kg_mol, gamma, eps, cstar_m_s

    def at(self, pc: float, of: float) -> dict:
        n = ideal.nozzle(self.g, pc, eps=self.eps)
        return {"cstar_m_s": self._cstar or ideal.cstar(self.T, self.M, self.g), "cf_vac": n["Cf_vac"], "tc_K": self.T, "molar_mass_kg_mol": self.M, "gamma": self.g, "pe_Pa": n["pe_Pa"],
                "te_K": n["Te_over_Tc"] * self.T, "mach_exit": n["Me"], "gamma_exit": self.g, "pt_Pa": n["pt_over_pc"] * pc, "tt_K": n["Tt_over_Tc"] * self.T,
                "sound_speed_m_s": math.sqrt(self.g * ideal.R_UNIVERSAL / self.M * self.T), "eps": self.eps}


def delivered(gas: Mapping[str, float], pc: float, eta_c: float, eta_n: float, pa: float, basis: str = "vacuum") -> dict[str, float]:
    """LIQ-07: what the engine delivers per unit of throat area and flow. `basis` says which thrust coefficient the nozzle efficiency was given for: the one in vacuum, or
    ("ambient", as in SP-125) the one at pa, whose loss is then the loss in vacuum too."""
    eps = gas["eps"]
    push = pa / pc * eps
    cstar = eta_c * gas["cstar_m_s"]
    cf_vac = eta_n * gas["cf_vac"] if basis == "vacuum" else eta_n * (gas["cf_vac"] - push) + push
    cf = cf_vac - push
    return {"cstar_m_s": cstar, "cf_vac": cf_vac, "cf": cf, "isp_vac_s": cstar * cf_vac / G0, "isp_s": cstar * cf / G0, "cstar_ideal_m_s": gas["cstar_m_s"], "cf_vac_ideal": gas["cf_vac"], "cf_ideal": gas["cf_vac"] - push,
            "isp_vac_ideal_s": gas["cstar_m_s"] * gas["cf_vac"] / G0, "isp_ideal_s": gas["cstar_m_s"] * (gas["cf_vac"] - push) / G0}


def expansion(pe: float, pa: float) -> str:
    """LIQ-07: how the jet leaves at ambient pressure pa."""
    return "overexpanded" if pe < pa else "underexpanded"


def size(target: str, value: float, d: Mapping[str, float], pc: float, of: float, oxidizer_flow: Any = None) -> dict[str, float]:
    """LIQ-02: throat, flows and thrust from one target. `oxidizer_flow(value)` answers for the two targets that name hardware: the oxidizer's flow through a given injector area, or
    from a given tank pressure through the given line."""
    if target not in TARGETS:
        raise LiquidError("BAD_TARGET", f"unknown sizing target {target!r}", fix="one of: " + ", ".join(TARGETS), field="target.kind")
    if not (isinstance(value, (int, float)) and math.isfinite(value) and value > 0):
        raise LiquidError("BAD_VALUE", "the sizing target must be a positive number", field="target.value")
    if target == "vacuum_thrust":
        at = value / (d["cf_vac"] * pc)
    elif target == "throat_diameter":
        at = 0.25 * math.pi * value * value
    else:
        mdot = value if target == "mass_flow" else oxidizer_flow(value) * (1.0 + of) / of
        at = mdot * d["cstar_m_s"] / pc
    mdot = pc * at / d["cstar_m_s"]
    return {"throat_area_m2": at, "throat_diameter_m": math.sqrt(4.0 * at / math.pi), "mdot_kg_s": mdot, "mdot_oxidizer_kg_s": mdot * of / (1.0 + of), "mdot_fuel_kg_s": mdot / (1.0 + of),
            "thrust_vac_N": d["cf_vac"] * pc * at, "thrust_N": d["cf"] * pc * at}
