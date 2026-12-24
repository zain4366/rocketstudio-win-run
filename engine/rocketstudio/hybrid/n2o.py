"""N2O properties for the hybrid motor (RQ14; HYB-02, HYB-08): CoolProp (Lemmon and Span 2006), pinned (ADR-019 decision 1).

The blowdown and the injector need saturation properties millions of times per burn, so the module builds a saturation table once
per process from CoolProp: p, rho_l, rho_v, h_l, h_v, s_l, s_v on a uniform 0.05 K grid from T_MIN to T_MAX, with cubic
interpolation between nodes (coefficients from a not-a-knot cubic spline through the nodes). `table_check()` compares the table
with CoolProp called directly at the mid-points (verify_T19 N1: <= 1e-4). Single-phase vapour states (the blowdown after liquid
run-out) are CoolProp calls (`vapour_state`).

Temperatures above T_MAX (308.5 K; critical point 309.52 K) are refused: the equilibrium tank model and the two-phase injector
models have no meaning at the critical point (N2O_NEAR_CRITICAL). Below T_MIN (183 K, just above the triple point 182.33 K) is refused too.
SI throughout: K, Pa, kg/m3, J/kg, J/(kg K).
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from typing import Any

FLUID = "NitrousOxide"
M_KG_MOL = 0.0440128             # CoolProp 8.0.0 NitrousOxide molar mass
T_MIN, T_MAX, DT_NODE = 183.0, 308.5, 0.05     # triple point 182.33 K; critical 309.52 K
T_CRIT = 309.52                  # Lemmon and Span 2006 (CoolProp's reducing state)
P_CRIT = 7.245e6
QUANTITIES = ("p", "rho_l", "rho_v", "h_l", "h_v", "s_l", "s_v")


class N2OError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def coolprop():
    """The CoolProp module, or N2O_PROPERTIES_MISSING (the spec stops a build without it, so only a broken venv gets here)."""
    try:
        import CoolProp.CoolProp as CP  # noqa: N813
        return CP
    except Exception as exc:  # noqa: BLE001
        raise N2OError("N2O_PROPERTIES_MISSING", "CoolProp is not available: the hybrid motor needs it for N2O properties",
                       why=f"{type(exc).__name__}: {exc}", fix="install the pinned CoolProp (engine/requirements.txt)") from None


def coolprop_version() -> str:
    try:
        import CoolProp
        return str(getattr(CoolProp, "__version__", "?"))
    except Exception:  # noqa: BLE001
        return "not installed"


def backend_label() -> str:
    return f"CoolProp {coolprop_version()} ({FLUID}, Lemmon and Span 2006)"


@dataclass(frozen=True)
class Sat:
    """Saturation state at T (both phases)."""
    T: float
    p: float
    rho_l: float
    rho_v: float
    h_l: float
    h_v: float
    s_l: float
    s_v: float

    @property
    def u_l(self) -> float:
        return self.h_l - self.p / self.rho_l

    @property
    def u_v(self) -> float:
        return self.h_v - self.p / self.rho_v


def _spline_coeffs(y: list[float], h: float) -> list[tuple[float, float, float, float]]:
    """Per-interval cubic coefficients (y0, b, c, d) of a not-a-knot cubic spline through equally spaced nodes."""
    from scipy.interpolate import CubicSpline
    import numpy as np
    x = np.arange(len(y)) * h
    cs = CubicSpline(x, np.asarray(y, dtype=float), bc_type="not-a-knot")
    c = cs.c          # shape (4, n-1): highest power first
    return [(float(c[3, i]), float(c[2, i]), float(c[1, i]), float(c[0, i])) for i in range(len(y) - 1)]


class SaturationTable:
    """Cubic interpolation of the saturation properties on a uniform temperature grid (built from CoolProp once)."""

    def __init__(self, source: Any | None = None, t_min: float = T_MIN, t_max: float = T_MAX, dt: float = DT_NODE):
        self.t_min, self.t_max, self.dt = t_min, t_max, dt
        n = int(round((t_max - t_min) / dt)) + 1
        self.nodes = [t_min + i * dt for i in range(n)]
        cols = {q: [] for q in QUANTITIES}
        fn = source or _direct
        for T in self.nodes:
            s = fn(T)
            for q in QUANTITIES:
                cols[q].append(getattr(s, q))
        self._lnp = _spline_coeffs([math.log(v) for v in cols["p"]], dt)
        self._c = {q: _spline_coeffs(cols[q], dt) for q in QUANTITIES if q != "p"}
        self.backend = backend_label()
        self._last: tuple[Sat, ...] = ()    # the last two states: a chamber solve asks for the tank's several times at one temperature
        # inverse: T on a uniform ln p grid (nodes found by Newton on the forward spline), for T_sat without iteration
        self.lp_min, self.lp_max = math.log(cols["p"][0]), math.log(cols["p"][-1])
        ni = 2 * n
        self.dlp = (self.lp_max - self.lp_min) / (ni - 1)
        Ts = [self._T_newton(math.exp(self.lp_min + k * self.dlp)) for k in range(ni)]
        self._inv = _spline_coeffs(Ts, self.dlp)

    def _locate(self, T: float) -> tuple[int, float]:
        if not (self.t_min <= T <= self.t_max):
            raise_range(T)
        x = (T - self.t_min) / self.dt
        i = min(int(x), len(self.nodes) - 2)
        return i, (x - i) * self.dt

    @staticmethod
    def _ev(c: tuple[float, float, float, float], u: float) -> float:
        return c[0] + u * (c[1] + u * (c[2] + u * c[3]))

    @staticmethod
    def _dev(c: tuple[float, float, float, float], u: float) -> float:
        return c[1] + u * (2.0 * c[2] + 3.0 * u * c[3])

    def sat(self, T: float) -> Sat:
        last = self._last
        for s in last:
            if s.T == T:
                return s
        i, u = self._locate(T)
        ev = self._ev
        c = self._c
        s = Sat(T, math.exp(ev(self._lnp[i], u)), ev(c["rho_l"][i], u), ev(c["rho_v"][i], u), ev(c["h_l"][i], u),
                ev(c["h_v"][i], u), ev(c["s_l"][i], u), ev(c["s_v"][i], u))
        self._last = (s, *last[:1])         # one assignment: safe when two solves share the table
        return s

    def p_sat(self, T: float) -> float:
        i, u = self._locate(T)
        return math.exp(self._ev(self._lnp[i], u))

    def T_sat(self, p: float) -> float:
        """Saturation temperature at pressure p: the inverse spline, then one Newton step on the forward spline."""
        lp = math.log(p)
        if not (self.lp_min <= lp <= self.lp_max):
            return self._T_newton(p)
        x = (lp - self.lp_min) / self.dlp
        k = min(int(x), len(self._inv) - 1)
        T = self._ev(self._inv[k], (x - k) * self.dlp)
        i, u = self._locate(min(max(T, self.t_min), self.t_max))
        return T - (self._ev(self._lnp[i], u) - lp) / self._dev(self._lnp[i], u)

    def _T_newton(self, p: float) -> float:
        """Saturation temperature at pressure p (Newton on ln p(T), bracketed)."""
        lp = math.log(p)
        lo, hi = self.t_min, self.t_max
        if not (self.p_sat(lo) <= p <= self.p_sat(hi)):
            raise N2OError("N2O_PRESSURE_RANGE", f"no saturation state at {p:.6g} Pa in {lo:g}-{hi:g} K",
                           fix=f"pressures {self.p_sat(lo):.4g} to {self.p_sat(hi):.4g} Pa", field="pressure")
        # first guess: Clausius-Clapeyron between the ends
        a = (math.log(self.p_sat(hi)) - math.log(self.p_sat(lo))) / (1.0 / lo - 1.0 / hi)
        T = 1.0 / (1.0 / lo - (lp - math.log(self.p_sat(lo))) / a)
        T = min(max(T, lo), hi)
        for _ in range(40):
            i, u = self._locate(T)
            f = self._ev(self._lnp[i], u) - lp
            d = self._dev(self._lnp[i], u)
            Tn = T - f / d
            Tn = min(max(Tn, lo), hi)
            if abs(Tn - T) < 1e-10:
                return Tn
            T = Tn
        return T


def raise_range(T: float) -> None:
    if T > T_MAX:
        raise N2OError("N2O_NEAR_CRITICAL", f"N2O at {T:.3f} K is too close to its critical point ({T_CRIT} K) for the tank and "
                       "injector models", why="liquid and vapour densities converge; the equilibrium tank model does not apply",
                       fix=f"keep the tank below {T_MAX} K (HYB-09 flags 305 K)", field="tank.temperature_K")
    raise N2OError("N2O_TOO_COLD", f"N2O at {T:.3f} K is below the property table ({T_MIN} K)", fix=f"use {T_MIN} K or warmer",
                   field="tank.temperature_K")


def _direct(T: float) -> Sat:
    """Saturation state straight from CoolProp."""
    CP = coolprop()
    f = FLUID
    g = CP.PropsSI
    return Sat(T, g("P", "T", T, "Q", 0, f), g("Dmass", "T", T, "Q", 0, f), g("Dmass", "T", T, "Q", 1, f),
               g("Hmass", "T", T, "Q", 0, f), g("Hmass", "T", T, "Q", 1, f), g("Smass", "T", T, "Q", 0, f), g("Smass", "T", T, "Q", 1, f))


def direct_sat(T: float) -> Sat:
    if not (T_MIN <= T <= T_MAX):
        raise_range(T)
    return _direct(T)


_TABLE: SaturationTable | None = None
_LOCK = threading.Lock()


def table() -> SaturationTable:
    global _TABLE
    with _LOCK:
        if _TABLE is None:
            _TABLE = SaturationTable()
        return _TABLE


def sat(T: float) -> Sat:
    return table().sat(T)


def table_check(points: int = 200) -> dict[str, Any]:
    """The table against CoolProp at interval mid-points spread over the range (verify_T19 N1)."""
    t = table()
    worst, at = 0.0, None
    n = len(t.nodes) - 1
    for k in range(points):
        i = int(k * (n - 1) / max(points - 1, 1))
        T = t.nodes[i] + 0.5 * t.dt
        a, b = t.sat(T), _direct(T)
        for q in QUANTITIES:
            va, vb = getattr(a, q), getattr(b, q)
            scale = abs(vb) if q not in ("h_l", "h_v", "s_l", "s_v") else (abs(b.h_v - b.h_l) if q[0] == "h" else abs(b.s_v - b.s_l))
            rel = abs(va - vb) / scale
            if rel > worst:
                worst, at = rel, (T, q)
    return {"points": points, "max_rel": worst, "at": at, "note": "enthalpy and entropy errors relative to h_lv and s_lv"}


# ------------------------------------------------------------------ two-phase tank state

@dataclass(frozen=True)
class TankState:
    T: float
    p: float
    x: float                # mass quality (vapour mass / total); 1.0 for single-phase vapour
    rho: float
    u: float
    h: float                # mixture enthalpy (outflow enthalpy after run-out)
    s: float
    liquid_mass_fraction: float
    phase: str              # two_phase | vapour
    sat: Sat | None


def _mix(s: Sat, v: float) -> tuple[float, float]:
    """Quality and specific internal energy of a two-phase mixture of specific volume v at saturation state s
    (linear in x; outside 0 <= x <= 1 the numbers are an extrapolation used only to bracket)."""
    x = (v - 1.0 / s.rho_l) / (1.0 / s.rho_v - 1.0 / s.rho_l)
    return x, s.u_l + x * (s.u_v - s.u_l)


def tank_state(m: float, U: float, V: float, C_wall: float = 0.0, T_guess: float | None = None) -> TankState:
    """Equilibrium state of m kg of N2O in a rigid volume V whose total internal energy is U = m u(T, v) + C_wall T
    (C_wall: lumped tank-wall heat capacity at the fluid temperature, J/K; 0 = adiabatic wall). Two-phase when the root lies at
    0 <= x <= 1; single-phase vapour (CoolProp) when it lies at x > 1; a liquid-full tank is refused (TANK_LIQUID_FULL)."""
    t = table()
    v = V / m

    def f(T: float) -> float:
        _, uf = _mix(t.sat(T), v)
        return m * uf + C_wall * T - U

    lo, hi = t.t_min, t.t_max
    flo, fhi = f(lo), f(hi)
    if flo > 0:
        raise_range(T_MIN - 1e-9)
    if fhi < 0:
        T_root = None
    else:
        # safeguarded secant from the guess, bisection fallback
        T = min(max(T_guess if T_guess else 0.5 * (lo + hi), lo + 1e-6), hi - 1e-6)
        fT = f(T)
        T1 = min(T + 0.01, hi) if fT < 0 else max(T - 0.01, lo)
        f1 = f(T1)
        for _ in range(60):
            if fT < 0:
                lo, flo = max(lo, T), fT
            else:
                hi, fhi = min(hi, T), fT
            if f1 != fT:
                Tn = T1 - f1 * (T1 - T) / (f1 - fT)
            else:
                Tn = 0.5 * (lo + hi)
            if not (lo < Tn < hi):
                Tn = 0.5 * (lo + hi)
            T, fT = T1, f1
            T1, f1 = Tn, f(Tn)
            if abs(T1 - T) < 1e-10 or hi - lo < 1e-10:
                break
        T_root = T1
    if T_root is not None:
        s = t.sat(T_root)
        x, uf = _mix(s, v)
        if x < 0.0:
            raise N2OError("TANK_LIQUID_FULL", f"the tank is full of liquid at {T_root:.2f} K (no vapour space)",
                           why="the fill leaves no ullage at this temperature; the pressure would rise without bound",
                           fix="load less N2O or start colder", field="tank")
        if x <= 1.0:
            h = s.h_l + x * (s.h_v - s.h_l)
            ss = s.s_l + x * (s.s_v - s.s_l)
            return TankState(T_root, s.p, x, 1.0 / v, uf, h, ss, 1.0 - x, "two_phase", s)
    # single-phase vapour: g(T) = T_coolprop(rho, (U - C T)/m) - T = 0 by secant
    rho = 1.0 / v
    T = T_guess or (T_root if T_root else T_MAX)

    def g(T: float) -> tuple[float, dict]:
        st = vapour_state(rho, (U - C_wall * T) / m)
        return st["T"] - T, st

    gT, st = g(T)
    if C_wall > 0.0:
        T1 = T + 0.05
        g1, st1 = g(T1)
        for _ in range(60):
            if g1 == gT:
                break
            Tn = T1 - g1 * (T1 - T) / (g1 - gT)
            T, gT, st = T1, g1, st1
            T1 = Tn
            g1, st1 = g(T1)
            if abs(T1 - T) < 1e-9:
                break
        T, st = T1, st1
    else:
        T = st["T"]
    q = st.get("quality", 1.0)
    x = 1.0 if not (0.0 <= q <= 1.0) else q
    return TankState(st["T"], st["p"], x, rho, st["u"], st["h"], st["s"], 0.0 if x >= 1.0 else 1.0 - x,
                     "vapour" if st.get("phase") == "vapour" else "two_phase", None)


def vapour_state(rho: float, u: float) -> dict[str, float]:
    """Single-phase (or two-phase) state from CoolProp at (rho, u): T, p, h, s, quality, cp, cv, Z, gamma."""
    CP = coolprop()
    st = CP.AbstractState("HEOS", FLUID)
    st.update(CP.DmassUmass_INPUTS, rho, u)
    q = st.Q()
    out = {"T": st.T(), "p": st.p(), "h": st.hmass(), "s": st.smass(), "rho": rho, "u": u, "quality": q}
    if 0.0 <= q <= 1.0 and q == q:
        out.update(phase="two_phase")
    else:
        cp, cv = st.cpmass(), st.cvmass()
        out.update(phase="vapour", cp=cp, cv=cv, gamma=cp / cv, Z=st.compressibility_factor())
    return out


def gas_gamma_Z(p: float, T: float) -> tuple[float, float]:
    """gamma = cp/cv and Z of N2O vapour at (p, T) from CoolProp (the vapour-phase injector, ADR-019 decision 3)."""
    CP = coolprop()
    st = CP.AbstractState("HEOS", FLUID)
    st.update(CP.PT_INPUTS, p, T)
    return st.cpmass() / st.cvmass(), st.compressibility_factor()
