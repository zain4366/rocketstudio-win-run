"""Injector mass flow (HYB-08; ADR-019 decision 3): Dyer NHNE with SPI and HEM beside it, and a compressible orifice for gas.

Two-phase N2O (liquid upstream at T1, P1 >= Pv(T1)):
  SPI   mdot = Cd A sqrt(2 rho_l (P1 - P2))                                   single-phase incompressible
  HEM   mdot = Cd A rho_2 sqrt(2 (h1 - h2))                                   isentropic, homogeneous, in equilibrium,
        state 2 at the downstream pressure on the isentrope s1 = s_l(T1); h1 = h_l(T1) + (P1 - Pv)/rho_l (subcooling);
        choked: the flux is the maximum over downstream pressures between P2 and Pv
  Dyer  mdot = Cd A [kappa/(1+kappa) sqrt(2 rho_l (P1 - P2)) + 1/(1+kappa) G_HEM], kappa = sqrt((P1 - P2)/(Pv - P2))
        (Dyer et al. 2007 in the form corrected by Solomon 2011: Cd A once, not on each term), evaluated at max(P2, Pcrit):
        the flow chokes below HEM's critical pressure (FR-T19-01 decision A, ADR-019; Waxman et al. 2013 Fig. 11)
  P2 >= Pv: no flashing in the orifice; all three are SPI.
Gas (the N2O vapour phase after liquid run-out; regulated GOX): isentropic orifice of an ideal gas with the upstream gamma and
compressibility Z (choked when P2/P1 is below the critical ratio).

Units SI. Every function returns mass flow in kg/s; `two_phase` returns all three models.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from . import n2o

GOLDEN = (math.sqrt(5.0) - 1.0) / 2.0


class InjectorError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


@dataclass(frozen=True)
class Flow:
    dyer: float
    spi: float
    hem: float
    kappa: float | None
    choked_hem: bool
    p_crit_hem: float | None
    regime: str            # "single_phase" (P2 >= Pv) or "two_phase"

    def as_dict(self) -> dict[str, Any]:
        return {"dyer_kg_s": self.dyer, "spi_kg_s": self.spi, "hem_kg_s": self.hem, "kappa": self.kappa,
                "hem_choked": self.choked_hem, "hem_critical_pressure_Pa": self.p_crit_hem, "regime": self.regime}


def _hem_flux_at(h1: float, s1: float, P: float) -> float:
    """HEM mass flux (kg/m2s) on the isentrope s1 to pressure P inside the dome."""
    t = n2o.table()
    T2 = t.T_sat(P)
    s = t.sat(T2)
    x2 = (s1 - s.s_l) / (s.s_v - s.s_l)
    x2 = min(max(x2, 0.0), 1.0)
    h2 = s.h_l + x2 * (s.h_v - s.h_l)
    rho2 = 1.0 / (1.0 / s.rho_l + x2 * (1.0 / s.rho_v - 1.0 / s.rho_l))
    dh = h1 - h2
    return rho2 * math.sqrt(2.0 * dh) if dh > 0 else 0.0


def p_floor() -> float:
    """Lowest downstream pressure the saturation table covers (its coldest node, about 0.09 MPa at 183 K)."""
    t = n2o.table()
    return t.p_sat(t.t_min) * (1.0 + 1e-9)


def _critical(h1: float, s1: float, p_hi: float) -> tuple[float, float]:
    """Pressure and value of the maximum HEM flux between the table floor and p_hi (golden section; unimodal in P)."""
    a, b = p_floor(), p_hi
    if b <= a:
        return b, _hem_flux_at(h1, s1, b)
    c = b - GOLDEN * (b - a)
    d = a + GOLDEN * (b - a)
    fc, fd = _hem_flux_at(h1, s1, c), _hem_flux_at(h1, s1, d)
    for _ in range(60):
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - GOLDEN * (b - a)
            fc = _hem_flux_at(h1, s1, c)
        else:
            a, c, fc = c, d, fd
            d = a + GOLDEN * (b - a)
            fd = _hem_flux_at(h1, s1, d)
        if b - a < 1.0:
            break
    p = 0.5 * (a + b)
    return p, _hem_flux_at(h1, s1, p)


class _CritTable:
    """HEM critical pressure of saturated liquid (P1 = Pv) against T1 on a 0.25 K grid, cubic between nodes (built once)."""

    def __init__(self):
        t = n2o.table()
        self.t0, self.dt = t.t_min, 0.25
        n = int((t.t_max - t.t_min) / self.dt) + 1
        ys = []
        for i in range(n):
            s = t.sat(self.t0 + i * self.dt)
            ys.append(_critical(s.h_l, s.s_l, s.p)[0] / s.p)        # critical pressure ratio Pcrit/Pv
        self.c = n2o._spline_coeffs(ys, self.dt)
        self.n = n

    def ratio(self, T: float) -> float:
        x = (T - self.t0) / self.dt
        i = min(max(int(x), 0), self.n - 2)
        return n2o.SaturationTable._ev(self.c[i], (x - i) * self.dt)


_CRIT: _CritTable | None = None


def _crit_sat(T1: float) -> float:
    global _CRIT
    if _CRIT is None:
        _CRIT = _CritTable()
    return _CRIT.ratio(T1) * n2o.sat(T1).p


@lru_cache(maxsize=65536)
def _critical_subcooled(T1_mK: int, P1_kPa: int) -> float:
    T1, P1 = T1_mK * 1e-3, P1_kPa * 1e3
    s = n2o.sat(T1)
    h1 = s.h_l + max(P1 - s.p, 0.0) / s.rho_l
    return _critical(h1, s.s_l, s.p)[0]


def hem_flux(T1: float, P1: float, P2: float) -> tuple[float, bool, float]:
    """(flux kg/m2s, choked, critical pressure) for liquid at T1 and P1 (>= Pv) flowing to P2 < Pv. The critical pressure comes
    from a table (saturated upstream) or a cache rounded to 1 mK and 1 kPa (subcooled); the flux at it is evaluated exactly, and the
    flux has zero slope there, so the rounding does not show."""
    s = n2o.sat(T1)
    pv = s.p
    h1 = s.h_l + max(P1 - pv, 0.0) / s.rho_l
    pc_ = _crit_sat(T1) if P1 - pv <= 1e-6 * pv else _critical_subcooled(int(round(T1 * 1e3)), int(round(P1 * 1e-3)))
    if P2 <= pc_:
        return _hem_flux_at(h1, s.s_l, pc_), True, pc_
    return _hem_flux_at(h1, s.s_l, P2), False, pc_


@lru_cache(maxsize=4096)
def _flashing(T1: float, P1: float) -> tuple[float, float, float, float]:
    """(enthalpy, entropy, critical pressure, flux at it) of liquid that is warmer than its boiling point at P1, once it has boiled to equilibrium at P1 without work or heat. From there the
    homogeneous expansion starts, so no flow is left where the pressures meet."""
    t = n2o.table()
    h1 = t.sat(T1).h_l
    s = t.sat(t.T_sat(P1))
    x = (h1 - s.h_l) / (s.h_v - s.h_l)
    s1 = s.s_l + x * (s.s_v - s.s_l)
    p, G = _critical(h1, s1, P1)
    return h1, s1, p, G


def _superheated(s: Any, P1: float, P2: float, ca: float) -> Flow:
    """Dyer, SPI and HEM for liquid above its boiling point at P1 (a tank whose liquid boils more slowly than it empties): the same blend, kappa = sqrt((P1 - P2) / (Pv - P2)) < 1."""
    if P2 >= P1:
        return Flow(0.0, 0.0, 0.0, None, False, None, "no_flow")
    h1, s1, pcr, G_crit = _flashing(s.T, P1)
    P2f = max(P2, p_floor())
    choked = P2f <= pcr
    hem = ca * (G_crit if choked else _hem_flux_at(h1, s1, P2f))
    p2e = max(P2, pcr)
    kappa = math.sqrt((P1 - p2e) / (s.p - p2e))
    dyer = kappa / (1.0 + kappa) * ca * math.sqrt(2.0 * s.rho_l * (P1 - p2e)) + 1.0 / (1.0 + kappa) * hem
    return Flow(dyer, ca * math.sqrt(2.0 * s.rho_l * (P1 - P2)), hem, kappa, choked, pcr, "two_phase")


def two_phase(T1: float, P1: float, P2: float, cd: float, area: float, flashing: bool = False) -> Flow:
    """Dyer, SPI and HEM for liquid N2O at T1 (K) and P1 (Pa) into P2 (Pa). `flashing`: the liquid may stand below its vapour pressure (the tank model with liquid and vapour apart)."""
    if not (cd > 0 and area > 0):
        raise InjectorError("INJECTOR_GEOMETRY", "injector Cd and area must be positive", field="injector")
    s = n2o.sat(T1)
    pv = s.p
    if flashing and P1 < pv:
        return _superheated(s, P1, P2, cd * area)
    if P1 < pv * (1.0 - 1e-9):
        raise InjectorError("INJECTOR_UPSTREAM_FLASHING", f"upstream pressure {P1:.6g} Pa is below the vapour pressure {pv:.6g} Pa "
                            f"at {T1:.2f} K: the liquid boils before the injector", fix="raise the tank pressure or lower the line loss",
                            field="injector")
    P1 = max(P1, pv)
    dp = P1 - P2
    if dp <= 0:
        return Flow(0.0, 0.0, 0.0, None, False, None, "no_flow")
    ca = cd * area
    spi = ca * math.sqrt(2.0 * s.rho_l * dp)
    if P2 >= pv:
        return Flow(spi, spi, spi, None, False, None, "single_phase")
    G, choked, pcr = hem_flux(T1, P1, max(P2, p_floor()))
    hem = ca * G
    # FR-T19-01 decision A (ADR-019): the Dyer flow chokes. Below the critical pressure the flow no longer rises with the pressure
    # drop: Dyer is evaluated at max(P2, Pcrit) (Pcrit = HEM's critical pressure; Pv for subcooled liquid, where it is SPI to Pv).
    # SPI and HEM are shown at the actual P2 beside it.
    p2e = max(P2, pcr)
    if p2e >= pv * (1.0 - 1e-12):
        kappa = math.inf
        dyer = ca * math.sqrt(2.0 * s.rho_l * max(P1 - p2e, 0.0))
    else:
        spi_e = ca * math.sqrt(2.0 * s.rho_l * (P1 - p2e))
        kappa = math.sqrt((P1 - p2e) / (pv - p2e))
        dyer = kappa / (1.0 + kappa) * spi_e + 1.0 / (1.0 + kappa) * hem
    return Flow(dyer, spi, hem, kappa if math.isfinite(kappa) else None, choked, pcr, "two_phase")


def mdot(model: str, T1: float, P1: float, P2: float, cd: float, area: float, flashing: bool = False) -> tuple[float, Flow]:
    f = two_phase(T1, P1, P2, cd, area, flashing)
    return {"dyer": f.dyer, "spi": f.spi, "hem": f.hem}[model], f


def gas(p1: float, T1: float, p2: float, gamma: float, R: float, Z: float, cd: float, area: float) -> tuple[float, bool]:
    """Isentropic orifice flow of a gas (kg/s, choked?)."""
    if p2 >= p1:
        return 0.0, False
    g = gamma
    r = p2 / p1
    r_crit = (2.0 / (g + 1.0)) ** (g / (g - 1.0))
    base = cd * area * p1 / math.sqrt(Z * R * T1)
    if r <= r_crit:
        return base * math.sqrt(g) * (2.0 / (g + 1.0)) ** ((g + 1.0) / (2.0 * (g - 1.0))), True
    return base * math.sqrt(2.0 * g / (g - 1.0) * (r ** (2.0 / g) - r ** ((g + 1.0) / g))), False


def dyer_kappa(P1: float, P2: float, pv: float) -> float | None:
    return math.sqrt((P1 - P2) / (pv - P2)) if P2 < pv and P1 > P2 else None


def size_area(model: str, T1: float, P1: float, P2: float, cd: float, mdot_target: float) -> float:
    """Hole area that passes mdot_target at these conditions (flow is proportional to Cd A in every model)."""
    m1, _ = mdot(model, T1, P1, P2, cd, 1.0)
    if m1 <= 0:
        raise InjectorError("INJECTOR_NO_FLOW", "no flow at these pressures: the injector cannot be sized", field="injector")
    return mdot_target / m1
