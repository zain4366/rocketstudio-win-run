"""SOL-14 (T21a; ADR-026; V-SOL-14): internal ballistics of a motor whose segments hold different propellants.

The model is ballistics.py's (0-D chamber, one pressure, quasi-steady march with the chamber's first-order lag, ignition fill, tail-off, thrust), with
these differences:

  web            every propellant regresses by its own law, so each has its own web w_k (segments of one propellant share it):
                 dw_k/dt = r_k(p, T_grain);  A_b = sum over segments of A_i(w_k)
  mass addition  m_i = rho_k A_i r_k from every segment; the chamber's balance uses their sum
  gas            the mixture of the streams of that instant, by mass flow y_k = m_k / sum m: ideal gases, no reaction between them, the mixing adiabatic.
                 R = sum y R_k,  c_p = sum y c_p,k,  T = sum y c_p,k T_k / c_p,  gamma = c_p / (c_p - R)
                 c* = (sum y q_k) c*_ideal(R, T, gamma), where q_k = (combustion efficiency x c* of the propellant's own thermochemistry) / its c*_ideal;
                 the vacuum thrust coefficient and p_e/p_c likewise: ideal at the mixture's gamma times the mass-averaged correction.
                 After the last web is gone the last mixture stays.
  quasi-steady   p A_t / c* = sum (rho_k - p/(R T)) A_k r_k(p), solved in every pressure interval in which each law keeps to one of its ranges. With
                 several solutions the one nearest the previous pressure is taken, with none the nearest range boundary (flagged): burnrate.py's rule
  march          each step ends where the first propellant reaches the next point of the web grid, so every burnout is hit exactly; the webs of the
                 others are carried along at their own mean rate over the step
  throat         an eroding throat (SOL-12) as in erosion.py

A motor of one propellant never comes here (motor.simulate_all sends it to ballistics.simulate, as before T21a). It could: told to keep the segments of
such a motor apart, this solver gives the same curves within 1e-9 (verify_T21a S1).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

import numpy as np

from ..core import credibility as cr
from ..nozzle import separation
from ..propellants.ideal import R_UNIVERSAL
from . import ballistics as B, erosion as E
from .burnback import MotorGeometry
from .burnrate import BurnRateLaw
from .thermo_link import Gas

SNAP = 1e-12                    # a web this close (relative) to a grid point is on it
NEWTON_MAX = 80
NEWTON_TOL = 2e-15
SECANT_MIN = 1e-7               # points closer than this give no slope between them
SECANT_TOL = 1e-8               # a secant step this small leaves an error of its square
STORAGE_PASSES = 6              # as ballistics.simulate
METHOD = ("Gas streams of the segments mixed by mass flow (ideal gases, adiabatic, no reaction between the streams); each propellant burns by its own law "
          "at the common chamber pressure")


@dataclass
class Stream:
    """One propellant of the motor."""
    law: BurnRateLaw
    gas: Gas
    density: float
    combustion_efficiency: float = 1.0
    key: str | None = None          # propellant_key of the project inputs; None: the motor's own propellant
    name: str = ""


@dataclass
class StackResult(B.Result):
    """A Result with what each propellant did: webs, rates and shares of the gas flow, [propellant, instant]."""
    webs: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))
    rates: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))
    shares: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))


# ----------------------------------------------------------------------------- the mixture

def ideal_cstar(RT: float, g: float) -> float:
    return math.sqrt(RT / g) * (0.5 * (g + 1.0)) ** ((g + 1.0) / (2.0 * (g - 1.0)))


class Mixture:
    """Properties of the mixed streams for mass fractions y (they add up to 1)."""

    def __init__(self, streams: Sequence[Stream], nozzle: B.Nozzle):
        self.nozzle = nozzle
        self.R = [s.gas.R for s in streams]
        self.T = [s.gas.Tc for s in streams]
        self.g = [s.gas.gamma for s in streams]
        self.cp = [g * R / (g - 1.0) for g, R in zip(self.g, self.R)]
        self.q = [s.combustion_efficiency * s.gas.cstar / ideal_cstar(R * T, g) for s, R, T, g in zip(streams, self.R, self.T, self.g)]
        e0 = max(nozzle.eps, 1.0)
        self.q_cf = [s.gas.cf_vac / E.cf_vac_ideal(e0, g) for s, g in zip(streams, self.g)]
        self.q_pe = [s.gas.pe_over_pc / E.pe_over_pc_ideal(e0, g) for s, g in zip(streams, self.g)]
        g0 = streams[0].gas
        kinds = {(s.gas.R, s.gas.Tc, s.gas.gamma, s.gas.cstar, s.gas.cf_vac, s.gas.pe_over_pc, s.combustion_efficiency) for s in streams}
        # every stream the same gas: its own values, not values worked out from them again
        self.one = (g0.R * g0.Tc, streams[0].combustion_efficiency * g0.cstar, g0.gamma) if len(kinds) == 1 else None
        self.at_design = (g0.pe_over_pc, g0.cf_vac)
        self._nozzle: dict[tuple, tuple[float, float, float]] = {}

    def flow(self, y: Sequence[float]) -> tuple[float, float, float]:
        """(R T, delivered c*, gamma)."""
        if self.one is not None:
            return self.one
        R = cp = cpT = q = 0.0
        for yk, Rk, Tk, ck, qk in zip(y, self.R, self.T, self.cp, self.q):
            R += yk * Rk
            cp += yk * ck
            cpT += yk * ck * Tk
            q += yk * qk
        RT, g = R * cpT / cp, cp / (cp - R)
        return RT, q * ideal_cstar(RT, g), g

    def temperature(self, y: Sequence[float]) -> tuple[float, float]:
        """(T, R)."""
        cp = sum(a * c for a, c in zip(y, self.cp))
        return sum(a * c * T for a, c, T in zip(y, self.cp, self.T)) / cp, sum(a * R for a, R in zip(y, self.R))

    def coefficients(self, y: Sequence[float], throat_diameter: float) -> tuple[float, float, float, float]:
        """(area ratio, p_e/p_c, ideal vacuum thrust coefficient, delivered one) at a throat diameter."""
        nz = self.nozzle
        eps = max((nz.exit_diameter / throat_diameter) ** 2, 1.0)
        g = self.flow(y)[2]
        q_cf, q_pe = (self.q_cf[0], self.q_pe[0]) if self.one else (sum(a * q for a, q in zip(y, self.q_cf)), sum(a * q for a, q in zip(y, self.q_pe)))
        key = (g, q_cf, q_pe, eps)
        c = self._nozzle.get(key)
        if c is None:
            if self.one and throat_diameter == nz.throat_diameter:
                pepc, cfv = self.at_design
            else:
                pepc, cfv = q_pe * E.pe_over_pc_ideal(eps, g), q_cf * E.cf_vac_ideal(eps, g)
            c = (pepc, cfv, nz.efficiency * (nz.divergence * (cfv - pepc * eps) + pepc * eps))
            if len(self._nozzle) < 100000:
                self._nozzle[key] = c
        return (eps, *c)


# ----------------------------------------------------------------------------- the quasi-steady pressure

class SteadyPressure:
    """p A_t / c* = sum (rho_k - p / (R T)) A_k r_k(p) for several laws at once."""

    def __init__(self, streams: Sequence[Stream], factors: Sequence[float], mix: Mixture):
        self.laws, self.mix = [s.law for s in streams], mix
        self.rho = [s.density for s in streams]
        inner = sorted({e for law in self.laws for i, r in enumerate(law.ranges) for e in ((r.p_min,) if i else ()) + ((r.p_max,) if i < len(law.ranges) - 1 else ())})
        edges = [0.0, *inner, math.inf]
        self.cells: list[dict[str, Any]] = []
        for lo, hi in zip(edges, edges[1:]):
            mid = max(2.0 * lo, 1.0) if math.isinf(hi) else 0.5 * (lo + hi)
            idx = [law.index(mid) for law in self.laws]
            if any(i > 0 and mid < law.ranges[i].p_min for i, law in zip(idx, self.laws)):
                continue                                   # between two ranges of a law: burnrate.steady_pressure finds no solution there either
            a = [law.ranges[i].a * f for i, law, f in zip(idx, self.laws, factors)]
            n = [law.ranges[i].n for i, law in zip(idx, self.laws)]
            self.cells.append({"lo": lo, "hi": hi, "idx": idx, "a": a, "n": n, "at_lo": self._rates(a, n, lo), "at_hi": self._rates(a, n, hi)})

    @staticmethod
    def _rates(a, n, p):
        return None if p <= 0.0 or math.isinf(p) else [ak * p ** nk for ak, nk in zip(a, n)]

    def _generated(self, rates, areas, At: float, gas_density: float) -> tuple[float, float]:
        """(c* x generated mass flow / A_t, that mass flow) for given burn rates; `gas_density` is what fills the burnt volume."""
        m, total, volume = [], 0.0, 0.0
        for rho, A, r in zip(self.rho, areas, rates):
            x = rho * A * r
            m.append(x)
            total += x
            volume += A * r
        cs = self.mix.flow([x / total for x in m])[1]
        kept = total if gas_density == 0.0 else max(total - gas_density * volume, 0.0)      # no propellant is lighter than the gas it makes
        return cs * kept / At, kept

    def _root(self, c, areas, At: float, gas_density: float, start: float) -> float:
        """The cell's formula solved for every pressure (inside the cell or not): f(u) = ln x(u) - u = 0 with u = ln p. Every exponent is below 1, so
        the solution is the only one. The first step is Newton's without the small change of the mixture's c*, the others use the slope between the
        last two points, which has it."""
        u, a, n = math.log(start), c["a"], c["n"]
        before: tuple[float, float] | None = None
        for _ in range(NEWTON_MAX):
            p = math.exp(u)
            rates = [ak * p ** nk for ak, nk in zip(a, n)]
            x, kept = self._generated(rates, areas, At, gas_density)
            if x <= 0.0:
                return 0.0
            f = math.log(x) - u
            secant = before is not None and abs(u - before[0]) > SECANT_MIN
            if secant:
                slope = (f - before[1]) / (u - before[0])
            else:
                slope = sum((rho - gas_density) * A * r * nk for rho, A, r, nk in zip(self.rho, areas, rates, n)) / kept - 1.0
            step = -f / slope
            before = (u, f)
            u += max(min(step, 5.0), -5.0)
            if abs(step) <= NEWTON_TOL * max(abs(u), 1.0) or (secant and abs(step) <= SECANT_TOL):
                break
        return math.exp(u)

    def _solve(self, areas, At: float, p_prev: float | None, gas_density: float) -> tuple[float, int, bool]:
        start = p_prev if p_prev is not None and p_prev > 0 else 3.0e6
        found: list[tuple[float, int]] = []
        for j, c in enumerate(self.cells):
            lo, hi = c["lo"], c["hi"]
            if c["at_lo"] is not None and self._generated(c["at_lo"], areas, At, gas_density)[0] < lo * (1.0 - 1e-13):
                continue
            if c["at_hi"] is not None and self._generated(c["at_hi"], areas, At, gas_density)[0] >= hi * (1.0 + 1e-13):
                continue
            p = self._root(c, areas, At, gas_density, min(max(start, lo or 1.0), hi))
            if lo <= p < hi:
                found.append((p, j))
        if found:
            if p_prev is not None and p_prev > 0 and len(found) > 1:
                p, j = min(found, key=lambda x: abs(math.log(max(x[0], 1e-300) / p_prev)))
            else:
                p, j = min(found)
            return p, j, True
        best = None
        for j, c in enumerate(self.cells):
            p = self._root(c, areas, At, gas_density, start)
            bound = c["lo"] if p < c["lo"] else c["hi"]
            miss = abs(math.log(max(p, 1e-300) / bound)) if 0.0 < bound < math.inf else math.inf
            if best is None or miss < best[0]:
                best = (miss, bound, j)
        return best[1], best[2], False

    def solve(self, areas: Sequence[float], At: float, p_prev: float | None, storage: bool) -> tuple[float, int, bool]:
        """(pressure, cell index, consistent). 0 when nothing burns. The gas that fills the burnt volume is taken off in as many passes as the
        single-propellant solver uses."""
        if not sum(areas) > 0.0:
            return 0.0, 0, True
        p, j, ok = self._solve(areas, At, p_prev, 0.0)
        for _ in range(STORAGE_PASSES if storage else 0):
            m = [rho * A * a * p ** n for rho, A, a, n in zip(self.rho, areas, self.cells[j]["a"], self.cells[j]["n"])]
            total = sum(m)
            RT = self.mix.flow([x / total for x in m])[0]
            last = p
            p, j, ok = self._solve(areas, At, p, p / RT)
            if abs(p - last) <= 1e-14 * p:
                break
        return p, j, ok


# ----------------------------------------------------------------------------- the solver

def _port_mach(G: np.ndarray, p: np.ndarray, RT: np.ndarray, g: np.ndarray) -> np.ndarray:
    """ballistics.port_mach for a gas that changes along the burn (the summary's port_mach_max; the pages show bore.py's core Mach)."""
    with np.errstate(divide="ignore", invalid="ignore"):
        y = np.where(p > 0, G / (p * np.sqrt(g / RT)), 0.0)
    y = np.clip(np.nan_to_num(y), 0.0, (2.0 / (g + 1.0)) ** ((g + 1.0) / (2.0 * (g - 1.0))))
    M = y.copy()
    for _ in range(40):
        M = np.minimum(y * (1.0 + 0.5 * (g - 1.0) * M * M) ** ((g + 1.0) / (2.0 * (g - 1.0))), 1.0)
    return M


def simulate(geo: MotorGeometry, streams: Sequence[Stream], of_segment: Sequence[int], nozzle: B.Nozzle, *, ambient_p: float = 101325.0,
             grain_T: float | None = None, transients: bool = True, ignition_fraction: float = B.IGNITION_FRACTION,
             burn_end_fraction: float = B.BURN_END_FRACTION, separation_ratio: float = B.SEPARATION_RATIO, igniter_mass: float = 0.0,
             igniter_time: float = 0.05, cancel: Callable[[], None] | None = None, erosion: Mapping[str, Any] | None = None) -> StackResult:
    """ballistics.simulate for several propellants. `of_segment[i]` is the stream of segment i. Same channels and summary, plus the streams' webs,
    rates and shares."""
    N = range(len(streams))
    if len(of_segment) != len(geo.segments) or set(of_segment) != set(N):
        raise ValueError("every segment needs a stream and every stream a segment")
    eroding = E.active(erosion)
    model, e_rate = (str(erosion["model"]), float(erosion["rate"])) if eroding else ("", 0.0)
    mix = Mixture(streams, nozzle)
    pa, Ae, d0 = float(ambient_p), nozzle.Ae, float(nozzle.throat_diameter)
    laws = [s.law for s in streams]
    Tg = [law.T_ref if grain_T is None else float(grain_T) for law in laws]
    fT = [law.temperature_factor(T) for law, T in zip(laws, Tg)]
    rho = [float(s.density) for s in streams]
    warnings: list[str] = []
    for law in laws:
        warnings += [n for n in law.notes if n not in warnings]

    grid = geo.w
    segs = [[i for i, k in enumerate(of_segment) if k == n] for n in N]
    A_grid = [geo.seg_burning_area[ii].sum(axis=0) for ii in segs]
    V_grid = [np.sum([geo.segments[i].volume(grid) for i in ii], axis=0) for ii in segs]
    end = [max(geo.segments[i].web_burnout for i in ii) for ii in segs]
    last = [int(np.searchsorted(grid, e * (1.0 + 1e-15), side="right")) - 1 for e in end]
    empty = float((geo.free_volume() + geo.volume)[0])            # the chamber without its propellant
    floor = B.FREE_VOLUME_FLOOR * geo.chamber_volume
    if empty - geo.volume0 < floor:
        warnings.append(f"the grain fills the chamber at ignition: a free volume of {B.FREE_VOLUME_FLOOR:.0%} of the chamber "
                        "volume was assumed for the ignition transient (enter free_volume_m3 for the real head space)")

    def areas_at(w: Sequence[float]) -> list[float]:
        return [float(np.interp(x, grid, a)) for x, a in zip(w, A_grid)]

    def Vc_at(w: Sequence[float]) -> float:
        return max(empty - sum(float(np.interp(x, grid, v)) for x, v in zip(w, V_grid)), floor)

    def area(d: float) -> float:
        return 0.25 * math.pi * d * d

    def d_const(t: float) -> float:
        return d0 + 2.0 * e_rate * t

    def rates_at(p: float) -> list[float]:
        return [law.rate(p, T) for law, T in zip(laws, Tg)]

    charge = [r * float(v[0]) for r, v in zip(rho, V_grid)]
    held = [m / sum(charge) for m in charge]

    def fractions(areas: Sequence[float], rates: Sequence[float], before: Sequence[float]) -> list[float]:
        """Mass fractions of the gas made now (those of the last instant when nothing burns)."""
        m = [r * A * x for r, A, x in zip(rho, areas, rates)]
        total = sum(m)
        return [x / total for x in m] if total > 0.0 else list(before)

    steady = SteadyPressure(streams, fT, mix)
    signature = [tuple(law.ranges) for law in laws]
    flags: dict[str, Any] = {"inconsistent": 0, "outside": 0, "used": set()}

    def p_qs(areas: Sequence[float], At: float, p_prev: float | None, storage: bool, count: bool = True) -> float:
        p, j, ok = steady.solve(areas, At, p_prev, storage)
        if count and sum(areas) > 0.0:
            flags["used"].update((s, i) for s, i in zip(signature, steady.cells[j]["idx"]))
            flags["inconsistent"] += int(not ok)
            flags["outside"] += int(any(A > 0.0 and not law.in_data(p) for A, law in zip(areas, laws)))
        return p

    def mdot_noz(p: float, At: float, cs: float, g: float) -> float:
        return p * At / cs * B.nozzle_flow_factor(p, pa, g)

    def critical(g: float) -> float:
        return (2.0 / (g + 1.0)) ** (g / (g - 1.0))

    t_list: list[float] = []
    p_list: list[float] = []
    d_list: list[float] = []
    w_list: list[list[float]] = []
    zero = [0.0 for _ in N]
    At0 = area(d0)
    areas0 = areas_at(zero)
    p_first_qs = p_qs(areas0, At0, None, transients)
    y0 = fractions(areas0, rates_at(p_first_qs), held)
    if p_first_qs <= pa / critical(mix.flow(y0)[2]):
        raise B.BallisticsError(
            "MOTOR_DOES_NOT_PRESSURISE", f"the quasi-steady chamber pressure at ignition is only {p_first_qs:.4g} Pa: the "
            "nozzle does not choke", why=f"initial Kn {sum(areas0) / At0:.1f} is too low for these propellants",
            fix="reduce the throat diameter or increase the burning area", field="nozzle.throat_diameter_m")

    # ---- phase 1: ignition fill on (p, w_1 ... w_n[, D_t])
    t_ign = 0.0
    if transients:
        from scipy.integrate import solve_ivp
        mdot_ign = igniter_mass / igniter_time if igniter_mass > 0 and igniter_time > 0 else 0.0
        calls = [0]
        grows = eroding and model == "pressure"

        def split(t: float, x) -> tuple[list[float], float]:
            w = [min(max(x[1 + k], 0.0), end[k]) for k in N]
            return w, area(x[-1]) if grows else area(d_const(t)) if eroding else At0

        def rhs(t, x):
            calls[0] += 1
            if cancel is not None and calls[0] % B.CANCEL_EVERY_RHS == 0:
                cancel()
            p = max(x[0], 1.0)
            w, At = split(t, x)
            A, r = areas_at(w), rates_at(p)
            RT, cs, g = mix.flow(fractions(A, r, y0))
            gen = sum((rk - p / RT) * Ak * x_ for rk, Ak, x_ in zip(rho, A, r)) + (mdot_ign if t < igniter_time else 0.0)
            return [RT / Vc_at(w) * (gen - mdot_noz(p, At, cs, g)), *r, *([2.0 * e_rate * p] if grows else [])]

        def reached(t, x):
            w, At = split(t, x)
            return x[0] - ignition_fraction * p_qs(areas_at(w), At, x[0], True)
        reached.terminal = True
        reached.direction = 1.0
        x0 = [pa, *zero, *([d0] if grows else [])]
        atol = [1.0, *(1e-12 for _ in N), *([1e-12] if grows else [])]
        sol = solve_ivp(rhs, (0.0, B.IGNITION_T_MAX), x0, method="LSODA", events=reached, rtol=1e-8, atol=atol, max_step=0.05)
        if not sol.success or sol.t_events[0].size == 0:
            raise B.BallisticsError("IGNITION_NOT_REACHED", f"chamber pressure did not reach {ignition_fraction:.0%} of its "
                                    f"quasi-steady value within {B.IGNITION_T_MAX:g} s", fix="check the burn-rate laws at low "
                                    "pressure and the throat diameter", field="propellant.burn_rate")
        t_ign = float(sol.t_events[0][0])
        x_end = sol.y_events[0][0]
        for t, x in [*((float(t), sol.y[:, i]) for i, t in enumerate(sol.t) if t <= t_ign), (t_ign, x_end)]:
            t_list.append(t)
            p_list.append(float(x[0]))
            w_list.append([float(x[1 + k]) for k in N])
            d_list.append(float(x[-1]) if grows else d_const(t) if eroding else d0)
        flags.update(inconsistent=0, outside=0, used=set())
    else:
        t_list, p_list, w_list, d_list = [0.0], [p_first_qs], [list(zero)], [d0]

    # ---- phase 2: quasi-steady march; a step ends where the first propellant reaches its next grid point
    t, p, w, d = t_list[-1], p_list[-1], list(w_list[-1]), d_list[-1]
    nxt = [int(np.searchsorted(grid, x * (1.0 + 1e-15) if x > 0 else 0.0, side="right")) for x in w]
    y = fractions(areas_at(w), rates_at(p), y0)
    steps = 0
    while any(nxt[k] <= last[k] for k in N):
        steps += 1
        if cancel is not None and steps % 64 == 0:
            cancel()
        live = [k for k in N if nxt[k] <= last[k]]
        goal = [float(grid[nxt[k]]) if k in live else w[k] for k in N]
        r1 = rates_at(p)

        def reach(mean: Sequence[float]) -> tuple[float, list[float]]:
            """Time until the first live propellant reaches its grid point, and every web then."""
            times = {k: (goal[k] - w[k]) / mean[k] if mean[k] > 0 else 0.0 for k in live}
            first = min(times, key=times.get)
            dt_ = times[first]
            w_ = list(w)
            for k in live:
                x = w[k] + mean[k] * dt_
                w_[k] = goal[k] if k == first or x >= goal[k] * (1.0 - SNAP) else x
            return dt_, w_

        dt, w2 = reach(r1)
        p2, d2 = p, (d_const(t + dt) if model == "constant" else d + 2.0 * e_rate * p * dt) if eroding else d0
        for _ in range(E.MARCH_PASSES if eroding else 1):
            At2 = area(d2)
            for i in range(4):
                if i:
                    dt, w2 = reach([0.5 * (a + b) for a, b in zip(r1, rates_at(p2))])
                A2 = areas_at(w2)
                target = p_qs(A2, At2, p if p > 0 else None, transients, count=i == 0)
                if transients:
                    p_ref = max(target, p)
                    y2 = fractions(A2, rates_at(p_ref), y)
                    RT, cs, _g = mix.flow(y2)
                    n = sum(a * law.exponent(p_ref) for a, law in zip(y2, laws))
                    lam = (1.0 - n) * RT * At2 / (Vc_at(w2) * cs)
                    p2 = target + (p - target) * math.exp(-lam * dt)
                else:
                    p2 = target
            if eroding:
                d2 = d_const(t + dt) if model == "constant" else d + e_rate * (p + p2) * dt
        t, w, p, d = t + dt, w2, p2, d2
        y = fractions(areas_at(w), rates_at(p) if p > 0 else r1, y)
        for k in live:
            nxt[k] += int(w[k] >= goal[k])
        t_list.append(t)
        w_list.append(list(w))
        p_list.append(p)
        d_list.append(d)
    t_web_out = t
    y_end = y
    RT_e, cs_e, g_e = mix.flow(y_end)

    # ---- phase 3: tail-off with the last mixture
    if transients and p > pa:
        p_bo, peak_guess, Vb = p, max(p_list), Vc_at(w)
        cf0 = mix.coefficients(y_end, d0)[3]
        stop = 0.5 * burn_end_fraction * (cf0 * At0 * peak_guess - pa * Ae)
        tt, pp, dd = t_web_out, p_bo, d
        for i in range(1, B.TAIL_STEPS_MAX + 1):
            tau = Vb * cs_e / (RT_e * area(dd))
            if eroding:
                h = tau / B.TAIL_STEPS_PER_TAU
                d_mid = d_const(tt + 0.5 * h) if model == "constant" else dd + e_rate * pp * h
                p_new = pp * math.exp(-h * RT_e * area(d_mid) / (Vb * cs_e))
                dd = d_const(tt + h) if model == "constant" else dd + e_rate * (pp + p_new) * h
                tt, pp = tt + h, p_new
            else:
                h = i * tau / B.TAIL_STEPS_PER_TAU
                tt, pp = t_web_out + h, p_bo * math.exp(-h / tau)
            t_list.append(tt)
            w_list.append(list(w))
            p_list.append(pp)
            d_list.append(dd)
            if mix.coefficients(y_end, dd)[3] * area(dd) * pp - pa * Ae < stop or pp <= pa / critical(g_e):
                break
    return _assemble(geo, streams, of_segment, nozzle, mix, erosion if eroding else None, dict(
        t=np.asarray(t_list), p=np.asarray(p_list), w=np.asarray(w_list).T, d=np.asarray(d_list), t_ign=t_ign, t_web_out=t_web_out, held=held, Tg=Tg, pa=pa,
        p_first_qs=p_first_qs, A_grid=A_grid, V_grid=V_grid, empty=empty, floor=floor, transients=transients, ignition_fraction=ignition_fraction,
        burn_end_fraction=burn_end_fraction, separation_ratio=separation_ratio, flags=flags, warnings=warnings, p_qs=p_qs, areas_at=areas_at, rates_at=rates_at,
        mdot_noz=mdot_noz, critical=critical, grain_T=grain_T))


def _assemble(geo: MotorGeometry, streams: Sequence[Stream], of_segment: Sequence[int], nozzle: B.Nozzle, mix: Mixture, erosion: Mapping[str, Any] | None,
              h: dict[str, Any]) -> StackResult:
    """Thrust, the burn's end, the channels and the summary from the marched history (the same steps as ballistics.simulate)."""
    N = range(len(streams))
    tt, pp, ww, dd, pa, Ae, d0 = h["t"], h["p"], h["w"], h["d"], h["pa"], nozzle.Ae, float(nozzle.throat_diameter)
    rho = np.array([s.density for s in streams])
    grid, warnings, flags, transients, burn_end = geo.w, h["warnings"], h["flags"], h["transients"], h["burn_end_fraction"]

    def history(ww_: np.ndarray, pp_: np.ndarray, dd_: np.ndarray) -> dict[str, np.ndarray]:
        A = np.array([np.interp(ww_[k], grid, h["A_grid"][k]) for k in N])
        r = np.array([h["rates_at"](float(x)) for x in pp_]).T
        m = rho[:, None] * A * r
        total = m.sum(axis=0)
        y = np.empty_like(m)
        now = np.array(h["held"])
        for i in range(m.shape[1]):
            if total[i] > 0.0:
                now = m[:, i] / total[i]
            y[:, i] = now
        flow = np.array([mix.flow(y[:, i]) for i in range(y.shape[1])])
        nz = np.array([mix.coefficients(y[:, i], float(dd_[i])) for i in range(y.shape[1])])
        return {"A": A, "r": r, "m": m, "y": y, "RT": flow[:, 0], "cs": flow[:, 1], "g": flow[:, 2], "eps": nz[:, 0], "pepc": nz[:, 1], "cf": nz[:, 3],
                "At": 0.25 * math.pi * dd_ * dd_}

    H = history(ww, pp, dd)
    f_vac = H["cf"] * H["At"] * pp
    f_amb = np.maximum(f_vac - pa * Ae, 0.0)
    if not transients:
        f_amb = np.where(pp > 0, f_amb, 0.0)
    peak = float(f_amb.max())
    if peak <= 0.0:
        raise B.BallisticsError("NO_THRUST", "the motor produces no thrust at this ambient pressure",
                                why=f"peak chamber pressure {pp.max():.4g} Pa against ambient {pa:.4g} Pa at area ratio {nozzle.eps:.3g}",
                                fix="check Kn, the throat and the expansion ratio", field="nozzle")
    i_peak = int(f_amb.argmax())
    thr = burn_end * peak
    below = np.flatnonzero((f_amb < thr) & (np.arange(len(f_amb)) > i_peak))
    cut_fraction = None
    if below.size:
        j = int(below[0])
        f1, f2 = f_amb[j - 1], f_amb[j]
        s = (f1 - thr) / (f1 - f2) if f1 != f2 else 1.0
        cut_fraction = float(s)

        def cut(a):
            return np.append(a[..., :j], a[..., j - 1:j] + s * (a[..., j:j + 1] - a[..., j - 1:j]), axis=-1)
        tt, ww, pp, dd = cut(tt), cut(ww), cut(pp), cut(dd)
        if erosion and erosion["model"] == "constant":
            dd = d0 + 2.0 * float(erosion["rate"]) * tt
        H = history(ww, pp, dd)
        f_vac = H["cf"] * H["At"] * pp
        f_amb = np.append(f_amb[:j], thr)
    n = len(tt)

    At = H["At"]
    Ab = H["A"].sum(axis=0)
    Vol = np.array([np.interp(ww[k], grid, h["V_grid"][k]) for k in N])
    Vc = np.maximum(h["empty"] - Vol.sum(axis=0), h["floor"])
    weight = np.where(Ab > 0, H["A"], H["y"])
    r_mean = (weight * H["r"]).sum(axis=0) / weight.sum(axis=0)
    mdot = (np.array([h["mdot_noz"](float(x), float(a), float(c), float(g)) for x, a, c, g in zip(pp, At, H["cs"], H["g"])]) if transients
            else H["m"].sum(axis=0))
    k_of = np.asarray(of_segment)
    seg_w = ww[k_of]
    seg_ab = np.array([np.interp(x, grid, a) for x, a in zip(seg_w, geo.seg_burning_area)])
    seg_ap = np.array([np.interp(x, grid, a) for x, a in zip(seg_w, geo.seg_port_area)])
    seg_m = seg_ab * rho[k_of][:, None] * H["r"][k_of]
    cum = np.cumsum(seg_m, axis=0)                                       # mass flow leaving each segment's aft end
    with np.errstate(divide="ignore", invalid="ignore"):
        seg_flux = np.where(seg_ap > 0, cum / seg_ap, np.nan)
    has_port = ~np.all(np.isnan(seg_flux), axis=0)
    flux = np.where(has_port, np.nanmax(np.where(np.isnan(seg_flux), -np.inf, seg_flux), axis=0), 0.0)
    mach = np.zeros(n)
    for i in range(len(k_of)):                                          # the gas made up to that station (all of it from one propellant: its own)
        if np.all(np.isnan(seg_flux[i])):
            continue
        RT, _, g = local_gas(mix, seg_m[: i + 1], k_of[: i + 1], len(streams), H["y"])
        mach = np.maximum(mach, _port_mach(np.nan_to_num(seg_flux[i]), pp, RT, g))
    aft_port = seg_ap[-1]
    port_throat = np.where(np.isnan(aft_port), np.nan, aft_port / At)
    with np.errstate(divide="ignore", invalid="ignore"):
        cf_amb = np.where(pp > 0, f_amb / (At * pp), 0.0)
    ch = {"t_s": tt, "web_m": ww.max(axis=0), "pc_Pa": pp, "kn": Ab / At, "burn_rate_m_s": r_mean, "burning_area_m2": Ab, "thrust_amb_N": f_amb,
          "thrust_vac_N": f_vac, "cf_amb": cf_amb, "pe_Pa": H["pepc"] * pp, "mdot_kg_s": mdot, "mass_flux_kg_m2s": flux, "port_to_throat": port_throat,
          "port_mach": mach, "free_volume_m3": Vc, "propellant_mass_kg": (rho[:, None] * Vol).sum(axis=0)}
    if erosion:
        ch.update(throat_diameter_m=dd, throat_area_m2=At)

    def integ(v: np.ndarray) -> float:
        return float(np.sum(0.5 * (v[1:] + v[:-1]) * np.diff(tt)))

    it_amb, it_vac = integ(f_amb), integ(f_vac)
    V0 = np.array([sum(geo.segments[i].volume0 for i in range(len(k_of)) if k_of[i] == k) for k in N])
    m_prop = float((rho * V0).sum())
    t_end, t_ign, t_web_out = float(tt[-1]), h["t_ign"], h["t_web_out"]
    j_pc = int(pp.argmax())
    crit = np.array([h["critical"](float(g)) for g in H["g"]])
    steady = (tt >= t_ign) & (tt <= t_web_out) & (pp > pa / crit) & (Ab > 0)
    pe = ch["pe_Pa"]
    sep = steady & separation.summerfield_separates(pe, pa, h["separation_ratio"])
    sep_time = float(np.sum(np.diff(tt) * (sep[1:] & sep[:-1])))
    avg_f = it_amb / t_end if t_end > 0 else 0.0
    after_ign = tt >= t_ign
    residual = float(ch["propellant_mass_kg"][-1])
    if flags["inconsistent"]:
        warnings.append(f"burn-rate law: at {flags['inconsistent']} web steps no pressure range contained its own "
                        "quasi-steady pressure (the law is not continuous across a range boundary); the boundary was used")
    if flags["outside"]:
        warnings.append("chamber pressure left the pressure ranges of the burn-rate law; the nearest range was extrapolated")
    if sep.any():
        warnings.append(f"nozzle may separate: exit pressure fell below {h['separation_ratio']:g} x ambient for {sep_time:.3g} s "
                        f"(lowest {float(pe[steady].min()) / pa:.2f} x ambient); the thrust is not corrected for it")
    if residual > 0.005 * m_prop:
        warnings.append(f"{residual / m_prop:.1%} of the propellant (slivers) is still unburnt when thrust falls below "
                        f"{burn_end:.0%} of peak")
    if erosion and float(dd[-1]) >= nozzle.exit_diameter:
        warnings.append("the eroded throat reaches the exit diameter: the area ratio is held at 1 (sonic exit)")
    p_first = None
    if transients:
        at = [float(np.interp(t_ign, tt, ww[k])) for k in N]
        d_ign = float(np.interp(t_ign, tt, dd)) if erosion else d0
        p_first = float(np.interp(t_ign, tt, pp)) / h["p_qs"](h["areas_at"](at), 0.25 * math.pi * d_ign * d_ign, None, True)
    whole = [float(x) for x in rho * V0 / m_prop]                        # the whole charge, mixed by mass
    eps0, pepc0, cfi0, cfd0 = mix.coefficients(whole, d0)
    At0 = 0.25 * math.pi * d0 * d0
    A00 = float(sum(a[0] for a in h["A_grid"]))
    laws = {tuple(s.law.ranges) for s in streams}
    summary = {
        "grain_temperature_K": h["Tg"][0], "transients": bool(transients),
        "burn_time_s": t_end, "t_ignition_s": t_ign, "t_web_burnout_s": float(min(t_web_out, t_end)),
        "t_tailoff_s": float(max(t_end - t_web_out, 0.0)),
        "total_impulse_Ns": it_amb, "total_impulse_vac_Ns": it_vac,
        "isp_s": it_amb / (m_prop * B.G0), "isp_vac_s": it_vac / (m_prop * B.G0),
        "average_thrust_N": avg_f, "peak_thrust_N": peak, "t_peak_thrust_s": float(tt[i_peak]),
        "pc_max_Pa": float(pp[j_pc]), "pc_average_Pa": integ(pp) / t_end if t_end > 0 else 0.0,
        "peak_pressure_instant": {"t_s": float(tt[j_pc]), "pc_Pa": float(pp[j_pc]), "burn_rate_m_s": float(r_mean[j_pc]),
                                  "kn": float(Ab[j_pc] / At[j_pc]), "thrust_N": float(f_amb[j_pc])},
        "kn_initial": A00 / At0, "kn_max": float((Ab / At).max()),
        "first_quasi_steady_pc_Pa": float(h["p_first_qs"]),
        "ignition": {"criterion": h["ignition_fraction"], "p_end_over_first_quasi_steady": p_first},
        "burn_end": {"criterion": burn_end, "thrust_end_over_peak": float(f_amb[-1] / peak),
                     "thrust_before_end_over_peak": float(f_amb[-2] / peak) if n > 1 else None, "cut_fraction": cut_fraction},
        "propellant_mass_kg": m_prop, "mass_expelled_kg": integ(mdot), "propellant_unburnt_kg": residual,
        "cstar_effective_m_s": mix.flow(whole)[1], "cf_vac_delivered": cfd0, "cf_vac_ideal": cfi0, "divergence_factor": nozzle.divergence,
        "nozzle_efficiency": nozzle.efficiency, "expansion_ratio": eps0, "throat_area_m2": At0, "exit_area_m2": Ae,
        "ambient_p_Pa": pa, "pe_over_pc": pepc0,
        "port_to_throat_initial": None if math.isnan(float(port_throat[0])) else float(port_throat[0]),
        "mass_flux_max_kg_m2s": float(np.nanmax(flux[after_ign])), "port_mach_max": float(mach[after_ign].max()),
        "lstar_initial_m": float(Vc[0] / At0), "lstar_final_m": max(h["empty"] - float(sum(v[-1] for v in h["V_grid"])), h["floor"]) / float(At[-1]), "lstar_mean_m": float(np.mean(Vc / At)),
        "volumetric_loading": float(geo.volume0 / geo.chamber_volume),
        "separation": {"criterion_pe_over_pa": h["separation_ratio"], "flag": bool(sep.any()), "time_s": sep_time,
                       "pe_over_pa_min": float(pe[steady].min() / pa) if steady.any() and pa > 0 else None,
                       "pe_min_Pa": float(pe[steady].min()) if steady.any() else None},
        "burn_rate_ranges_used": len(flags["used"]), "burn_rate_ranges": sum(len(x) for x in laws),
        "burn_rate_outside_data_steps": int(flags["outside"]), "burn_rate_inconsistent_steps": int(flags["inconsistent"]),
        "class": B.motor_class(it_amb, avg_f),
    }
    if erosion:
        d_end, e_model, e_rate = float(dd[-1]), str(erosion["model"]), float(erosion["rate"])
        summary["throat_erosion"] = {
            "model": e_model, "rate": e_rate, "unit": E.UNITS[e_model], "material": erosion.get("material") or "other", "source": erosion.get("source") or "",
            "throat_diameter_initial_m": d0, "throat_diameter_final_m": d_end, "throat_growth_m": d_end - d0,
            "throat_diameter_mean_m": float(integ(dd) / t_end) if t_end > 0 else d0, "area_growth_fraction": (d_end * d_end) / (d0 * d0) - 1.0,
            "expansion_ratio_final": max((nozzle.exit_diameter / d_end) ** 2, 1.0),
            "method": "SOL-12 (V-SOL-12): " + ("d(D_t)/dt = 2 c_e Pc (openMotor's model)" if e_model == "pressure" else "D_t = D_t0 + 2 r t (constant recession)")}
    return StackResult(ch, summary, warnings, webs=ww, rates=H["r"], shares=H["y"])


def local_gas(mix: Mixture, seg_m: np.ndarray, k_of: np.ndarray, count: int, y_all: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(R T, delivered c*, gamma) against time of the gas that these segments made (`seg_m` [segment, instant]). Where they make none: the motor's
    mixture of that instant."""
    m = np.zeros((count, seg_m.shape[1]))
    np.add.at(m, k_of, seg_m)
    total = m.sum(axis=0)
    y = np.where(total > 0, m / np.where(total > 0, total, 1.0), y_all)
    out = np.array([mix.flow(y[:, i]) for i in range(y.shape[1])])
    return out[:, 0], out[:, 1], out[:, 2]


def charge(geo: MotorGeometry, streams: Sequence[Stream], of_segment: Sequence[int]) -> list[float]:
    """Mass of each propellant in the grain."""
    return [s.density * sum(t.volume0 for t, j in zip(geo.segments, of_segment) if j == k) for k, s in enumerate(streams)]


def mean_gas(streams: Sequence[Stream], masses: Sequence[float], nozzle: B.Nozzle) -> Gas:
    """One Gas for the whole charge (mixed by propellant mass): what the pages and modules that read one motor gas get for a mixed motor."""
    total = float(sum(masses))
    y = [float(m) / total for m in masses]
    mix = Mixture(streams, nozzle)
    T, R = mix.temperature(y)
    _, pepc, cfi, _ = mix.coefficients(y, float(nozzle.throat_diameter))
    g = mix.flow(y)[2]
    cs = sum(a * s.gas.cstar / ideal_cstar(s.gas.R * s.gas.Tc, s.gas.gamma) for a, s in zip(y, streams)) * ideal_cstar(R * T, g)
    mus = [s.gas.mu for s in streams]
    labels = "; ".join(f"{s.name or s.key or 'motor propellant'}: {s.gas.label}" for s in streams)
    return Gas(Tc=T, M=R_UNIVERSAL / R, gamma=g, cstar=cs, cf_vac=cfi, pe_over_pc=pepc, eps=streams[0].gas.eps, pc_eval=streams[0].gas.pc_eval,
               mu=None if any(m is None for m in mus) else float(sum(a * m for a, m in zip(y, mus))), kind="mixture",
               label=f"{len(streams)} propellants mixed by mass ({labels})", method_id="solid.stack.mixture", badge=cr.ESTIMATE,
               warnings=[x for s in streams for x in s.gas.warnings])
