"""LIQ-15: film cooling, after R. L. Ewen and H. M. Evensen, NASA SP-8124, 1977, Appendices A and B. Screening.

A film of fuel along the wall evaporates first (above its critical pressure: warms to its critical temperature), over the length
    L = Wc / V      V = pi D G St B      B = (H0 - H(Tf)) / (Hc,vapour - Hc)
(no droplets torn off: the longest it can be). Then the core mixes into it. Entrained flow and effectiveness:
    WE / Wc = (1 - f) / f [2 psi - psi^2]      psi = psi_r x_eff / r_i      x_eff = integral of (r_i / r) psi_m dx
    eta = 1 below WE / Wc = 0.06, else 1 / (theta (1 + WE / Wc))      theta = 0.758 above 1.4, a straight line to 1 / 1.06 at 0.06
The wall then sees H_aw - eta (H0 - H(Tf)). The film's heat capacity is taken as the gas's: with hydrogen or fuel vapour the real wall is cooler.
What it costs: two streams that never mix, the film as vapour at Tf. That is the greatest loss it can cause.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import numpy as np

from ..propellants import ideal
from .library import G0, R_U, Fluid, LiquidError, record

LABEL = "screening"
MULTIPLIER_START, MULTIPLIER_THROAT = 3.5, 1.75          # psi_m: 3 to 4 at the injection, falling to 1.75 at the throat (SP-8124, 3.5)
LOW, HIGH, THETA = 0.06, 1.4, 0.758


def effectiveness(entrainment: float, distance: float, radius: float, fraction: float) -> float:
    """Film effectiveness for an entrainment fraction, an effective distance, the injection radius and the film's share of the whole flow."""
    psi = min(entrainment * distance / radius, 1.0)
    ratio = (1.0 - fraction) / fraction * (2.0 * psi - psi * psi)
    if ratio < LOW:
        return 1.0
    top = 1.0 / (1.0 + LOW)
    theta = THETA if ratio > HIGH else top + (THETA - top) * (ratio - LOW) / (HIGH - LOW)
    return min(1.0, 1.0 / (theta * (1.0 + ratio)))


def vapour(fluid: Fluid, pc: float, T_in: float) -> dict[str, float]:
    """The film once it is no longer a liquid: temperature, heat taken up to there, density, viscosity, and the ideal gas it expands as."""
    sat = fluid.T_sat(pc)
    T = max(T_in, sat if sat is not None else fluid.T_crit)
    liquid = T_in < T
    s = fluid.tp(T * (1.0 + 1e-4) if sat is not None or T_in < T else T, pc, transport=True)
    M, cp0 = fluid.ideal_gas(T)
    return {"T_K": T, "heat_J_kg": s.h - fluid.tp(T_in, pc).h if liquid else 0.0, "rho_kg_m3": s.rho, "mu_Pa_s": s.mu, "molar_mass_kg_mol": M, "gamma": cp0 / (cp0 - R_U / M), "was_liquid": liquid}


def film_fluid(fuel: str) -> Fluid:
    name = record(fuel).get("fluid")
    if not name:
        raise LiquidError("FILM_PROPERTIES_MISSING", f"film cooling needs the heat of evaporation, density and viscosity of {fuel}: the app has no published data for it", fix="use a fuel with fluid data (hydrogen, methane, kerosene, ethanol), or no film", field="cooling.film")
    return Fluid(name)


class FilmGas:
    """LIQ-15: a combustion gas whose fuel partly runs along the wall. The film's share is of the whole flow; the core burns with the rest of the fuel."""

    def __init__(self, gas: Any, fraction: float, fluid: Fluid, T_in: float):
        self.gas, self.f, self.fluid, self.T_in = gas, fraction, fluid, T_in

    def __getattr__(self, name: str) -> Any:
        return getattr(self.gas, name)

    def core_of(self, of: float) -> float:
        fuel = 1.0 / (1.0 + of) - self.f
        if fuel <= 0.2 / (1.0 + of):
            raise LiquidError("FILM_TOO_LARGE", f"a film of {self.f * 100:.3g} % of the flow leaves the core less than a fifth of the fuel", why=f"at a mixture ratio of {of:.3g} the fuel is {100 / (1 + of):.3g} % of the flow", fix="a thinner film, or a richer mixture", field="cooling.film.fraction")
        return of / (1.0 + of) / fuel

    def at(self, pc: float, of: float) -> dict:
        core = self.gas.at(pc, self.core_of(of))
        v = vapour(self.fluid, pc, self.T_in)
        cs = ideal.cstar(v["T_K"], v["molar_mass_kg_mol"], v["gamma"])
        cf = ideal.nozzle(v["gamma"], pc, eps=core["eps"])["Cf_vac"]
        c = (1.0 - self.f) * core["cstar_m_s"] + self.f * cs
        push = (1.0 - self.f) * core["cstar_m_s"] * core["cf_vac"] + self.f * cs * cf
        return {**core, "cstar_m_s": c, "cf_vac": push / c, "film_isp_vac_s": cs * cf / G0, "core_of": self.core_of(of)}


class Film:
    """The film along one chamber wall: call it with x for (effectiveness, temperature)."""

    def __init__(self, gas: Any, contour: Mapping[str, Sequence[float]], throat_area: float, mdot: float, fraction: float, fluid: Fluid, T_in: float, x: float | None = None, entrainment: float | None = None):
        xs, rs = np.asarray(contour["x_m"]), np.asarray(contour["r_m"])
        self.x0 = float(xs[0]) if x is None else float(x)
        if not xs[0] <= self.x0 < 0:
            raise LiquidError("BAD_VALUE", "the film is injected between the injector and the throat", field="cooling.film.x_m")
        self.fraction, self.r_i = fraction, float(np.interp(self.x0, xs, rs))
        v = vapour(fluid, gas.pc, T_in)
        self.T = v["T_K"]
        wc = fraction * mdot
        core = gas.at(math.pi * self.r_i ** 2 / throat_area, False)
        rho_e = float(np.interp(core["T_K"], gas.T, core["table"]["rho_T"])) / core["T_K"]
        if entrainment is None:                   # equal velocities, as SP-8124 recommends for the injection
            entrainment = 0.1 / ((v["rho_kg_m3"] / rho_e) ** 0.15 * (wc / (2.0 * math.pi * self.r_i * v["mu_Pa_s"])) ** 0.25)
        self.entrainment = float(entrainment)
        self.liquid_length = 0.0
        if v["was_liquid"]:
            _, _, g = gas.flux(core, 2.0 * self.r_i, self.T)
            b = (gas.h0 - gas.enthalpy(core, self.T)) / v["heat_J_kg"]
            self.liquid_length = wc / (2.0 * math.pi * self.r_i * g * b)
        grid = np.linspace(self.x0, xs[-1], 2001)
        r = np.interp(grid, xs, rs)
        s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(grid), np.diff(r)))])
        share = np.clip((grid - self.x0) / -self.x0, 0.0, 1.0)
        rate = self.r_i / r * (MULTIPLIER_START + (MULTIPLIER_THROAT - MULTIPLIER_START) * share)
        rate = np.where(s >= self.liquid_length, rate, 0.0)
        self._x = grid
        self._d = np.concatenate([[0.0], np.cumsum(0.5 * (rate[1:] + rate[:-1]) * np.diff(s))])
        self.liquid_to_x = float(np.interp(self.liquid_length, s, grid))

    def distance(self, x: float) -> float:
        return float(np.interp(x, self._x, self._d))

    def __call__(self, x: float) -> tuple[float, float]:
        if x < self.x0:
            return 0.0, self.T
        return effectiveness(self.entrainment, self.distance(x), self.r_i, self.fraction), self.T

    def as_dict(self) -> dict[str, Any]:
        return {"fraction": self.fraction, "x_m": self.x0, "injection_radius_m": self.r_i, "entrainment_fraction": self.entrainment, "film_K": self.T, "liquid_length_m": self.liquid_length, "liquid_to_x_m": self.liquid_to_x, "throat_effectiveness": self(0.0)[0], "label": LABEL}
