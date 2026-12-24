"""SOL-12 (T21; ADR-021 decision 9; V-SOL-12): nozzle throat erosion in the solid ballistics.

Input (solid inputs nozzle.throat_erosion; absent = no erosion, the solver before T21 line for line):
  material   the throat insert (graphite, phenolic, steel, aluminium, copper, ceramic, other): a label for the rate below; no
             built-in rate per material (none could be cited: enter yours, or fit it from a static fire, TST-08)
  model      "pressure"  openMotor's model: the throat surface recedes at c_e Pc, so d(D_t)/dt = 2 c_e Pc   (c_e in m/(s Pa))
             "constant"  a constant recession rate r: D_t(t) = D_t0 + 2 r t                                   (r in m/s)
  rate       c_e or r (0: no erosion)
  source     where the rate comes from (free text; TST-08 writes its record here)

Ballistics with an eroding throat (ballistics.py's model otherwise unchanged): the throat area A_t(t) = (pi/4) D_t(t)^2 sets Kn,
the quasi-steady pressure, the nozzle mass flow, the chamber's time constant and the thrust. The exit diameter stays, so the area
ratio eps = (D_e / D_t)^2 falls during the burn; the ideal vacuum thrust coefficient and pe/pc at eps follow the frozen-gamma
isentropic relations at the gas's gamma, scaled so that they equal the thermochemistry's values at the design ratio (the same
correction openMotor makes, which recomputes its ideal coefficient with the eroded throat). An area ratio below 1 is held at 1.
  ignition fill    LSODA on (p, w) with D_t(t) analytic (constant model) or on (p, w, D_t) (pressure model)
  quasi-steady     each web step's throat solved with the step's own duration and pressure (4 fixed-point passes; the constant
                   model's diameter is the analytic one at the step's end time)
  tail-off         the blow-down in tau/10 steps with the eroding throat
"""

from __future__ import annotations

import math
from typing import Any, Callable, Mapping

import numpy as np

MODELS = ("pressure", "constant")
MATERIALS = ("graphite", "phenolic", "steel", "aluminium", "copper", "ceramic", "other")
UNITS = {"pressure": "m/(s Pa)", "constant": "m/s"}
MARCH_PASSES = 4


def active(e: Mapping[str, Any] | None) -> bool:
    return bool(e) and e.get("model") in MODELS and float(e.get("rate") or 0.0) > 0.0


# ----------------------------------------------------------------------------- the nozzle at another area ratio

def mach_supersonic(eps: float, g: float) -> float:
    """Exit Mach number of the supersonic branch for area ratio eps (Newton on the area-Mach relation)."""
    if eps <= 1.0:
        return 1.0
    k = (g + 1.0) / (2.0 * (g - 1.0))

    def f(M):
        return (1.0 / M) * ((2.0 / (g + 1.0)) * (1.0 + 0.5 * (g - 1.0) * M * M)) ** k - eps
    M = 1.0 + math.sqrt(max(eps - 1.0, 0.0)) * 1.5 + 0.2
    for _ in range(100):
        h = 1e-7 * M
        d = (f(M + h) - f(M - h)) / (2 * h)
        step = f(M) / d
        M2 = M - step
        if M2 <= 1.0:
            M2 = 0.5 * (M + 1.0)
        if abs(M2 - M) < 1e-14 * M:
            M = M2
            break
        M = M2
    return M


def pe_over_pc_ideal(eps: float, g: float) -> float:
    M = mach_supersonic(eps, g)
    return (1.0 + 0.5 * (g - 1.0) * M * M) ** (-g / (g - 1.0))


def cf_vac_ideal(eps: float, g: float) -> float:
    pr = pe_over_pc_ideal(eps, g)
    mom = math.sqrt(2.0 * g * g / (g - 1.0) * (2.0 / (g + 1.0)) ** ((g + 1.0) / (g - 1.0)) * (1.0 - pr ** ((g - 1.0) / g)))
    return mom + pr * max(eps, 1.0)


class Throat:
    """The nozzle's coefficients against the throat diameter (scaled to the gas's values at the design diameter)."""

    def __init__(self, nozzle, gas):
        self.nozzle, self.gas = nozzle, gas
        self.d0, self.de = float(nozzle.throat_diameter), float(nozzle.exit_diameter)
        g = gas.gamma
        e0 = max(self.de * self.de / (self.d0 * self.d0), 1.0)
        self.k_cf = gas.cf_vac / cf_vac_ideal(e0, g)
        self.k_pe = gas.pe_over_pc / pe_over_pc_ideal(e0, g)
        self._memo: dict[float, tuple[float, float, float]] = {}

    def area(self, d: float) -> float:
        return 0.25 * math.pi * d * d

    def eps(self, d: float) -> float:
        return max(self.de * self.de / (d * d), 1.0)

    def coeffs(self, d: float) -> tuple[float, float, float]:
        """(eps, pe/pc, delivered vacuum thrust coefficient) at throat diameter d."""
        c = self._memo.get(d)
        if c is None:
            g = self.gas.gamma
            e = self.eps(d)
            if d == self.d0:
                pepc, cfv = self.gas.pe_over_pc, self.gas.cf_vac
            else:
                pepc, cfv = self.k_pe * pe_over_pc_ideal(e, g), self.k_cf * cf_vac_ideal(e, g)
            mom = cfv - pepc * e
            delivered = self.nozzle.efficiency * (self.nozzle.divergence * mom + pepc * e)
            c = (e, pepc, delivered)
            if len(self._memo) < 100000:
                self._memo[d] = c
        return c


# ----------------------------------------------------------------------------- the solver

def simulate_eroding(geo, law, gas, rho_p: float, nozzle, *, erosion: Mapping[str, Any], ambient_p: float = 101325.0,
                     grain_T: float | None = None, transients: bool = True, combustion_efficiency: float = 1.0,
                     ignition_fraction: float, burn_end_fraction: float, separation_ratio: float, igniter_mass: float = 0.0,
                     igniter_time: float = 0.05, cancel: Callable[[], None] | None = None):
    """ballistics.simulate with an eroding throat (see the module text). Same channels and summary, plus throat_diameter_m and
    throat_area_m2 channels and the summary's throat_erosion block."""
    from ..nozzle import separation
    from . import ballistics as B
    model, rate = str(erosion["model"]), float(erosion["rate"])
    th = Throat(nozzle, gas)
    d0, Ae = th.d0, nozzle.Ae
    pa = float(ambient_p)
    Tg = law.T_ref if grain_T is None else float(grain_T)
    fT = law.temperature_factor(Tg)
    cs = combustion_efficiency * gas.cstar
    RT = gas.R * gas.Tc
    g = gas.gamma
    crit = (2.0 / (g + 1.0)) ** (g / (g - 1.0))
    warnings: list[str] = list(law.notes)
    w_grid, Ab_grid = geo.w, geo.burning_area
    Vc_grid = geo.free_volume()
    floor = B.FREE_VOLUME_FLOOR * geo.chamber_volume
    if np.any(Vc_grid < floor):
        Vc_grid = np.maximum(Vc_grid, floor)
        warnings.append(f"the grain fills the chamber at ignition: a free volume of {B.FREE_VOLUME_FLOOR:.0%} of the chamber "
                        "volume was assumed for the ignition transient (enter free_volume_m3 for the real head space)")

    def d_const(t: float) -> float:
        return d0 + 2.0 * rate * t

    def Ab_at(w: float) -> float:
        return float(np.interp(w, w_grid, Ab_grid))

    def Vc_at(w: float) -> float:
        return float(np.interp(w, w_grid, Vc_grid))

    flags = {"inconsistent": 0, "outside": 0, "used": set()}

    def p_qs(Ab: float, At: float, p_prev: float | None, storage: bool) -> float:
        kn = Ab / At
        if kn <= 0.0:
            return 0.0
        p, i, ok = law.steady_pressure(kn * rho_p * cs * fT, p_prev)
        if storage:
            for _ in range(6):
                p, i, ok = law.steady_pressure(kn * max(rho_p - p / RT, 0.0) * cs * fT, p)
        flags["used"].add(i)
        flags["inconsistent"] += int(not ok)
        flags["outside"] += int(not law.in_data(p))
        return p

    def rate_b(p: float) -> float:
        return law.rate(p, Tg)

    def mdot_noz(p: float, At: float) -> float:
        return p * At / cs * B.nozzle_flow_factor(p, pa, g)

    t_list: list[float] = []
    w_list: list[float] = []
    p_list: list[float] = []
    d_list: list[float] = []
    t_ign = 0.0
    At0 = th.area(d0)
    p_first_qs = p_qs(Ab_at(0.0), At0, None, transients)
    if p_first_qs <= pa / crit:
        raise B.BallisticsError(
            "MOTOR_DOES_NOT_PRESSURISE", f"the quasi-steady chamber pressure at ignition is only {p_first_qs:.4g} Pa: the "
            "nozzle does not choke", why=f"initial Kn {Ab_at(0.0) / At0:.1f} is too low for this propellant",
            fix="reduce the throat diameter or increase the burning area", field="nozzle.throat_diameter_m")

    if transients:
        from scipy.integrate import solve_ivp
        mdot_ign = igniter_mass / igniter_time if igniter_mass > 0 and igniter_time > 0 else 0.0
        calls = [0]
        three = model == "pressure"

        def dia(t, y):
            return y[2] if three else d_const(t)

        def rhs(t, y):
            calls[0] += 1
            if cancel is not None and calls[0] % B.CANCEL_EVERY_RHS == 0:
                cancel()
            p, w = max(y[0], 1.0), min(max(y[1], 0.0), geo.web_end)
            At = th.area(dia(t, y))
            r = rate_b(p)
            gen = (rho_p - p / RT) * Ab_at(w) * r + (mdot_ign if t < igniter_time else 0.0)
            out = [RT / Vc_at(w) * (gen - mdot_noz(p, At)), r]
            if three:
                out.append(2.0 * rate * p)
            return out

        def reached(t, y):
            return y[0] - ignition_fraction * p_qs(Ab_at(min(max(y[1], 0.0), geo.web_end)), th.area(dia(t, y)), y[0], True)
        reached.terminal = True
        reached.direction = 1.0
        y0 = [pa, 0.0] + ([d0] if three else [])
        atol = [1.0, 1e-12] + ([1e-12] if three else [])
        sol = solve_ivp(rhs, (0.0, B.IGNITION_T_MAX), y0, method="LSODA", events=reached, rtol=1e-8, atol=atol, max_step=0.05)
        if not sol.success or sol.t_events[0].size == 0:
            raise B.BallisticsError("IGNITION_NOT_REACHED", f"chamber pressure did not reach {ignition_fraction:.0%} of its "
                                    f"quasi-steady value within {B.IGNITION_T_MAX:g} s", fix="check the burn-rate law at low "
                                    "pressure and the throat diameter", field="propellant.burn_rate")
        keep = sol.t <= sol.t_events[0][0]
        te = float(sol.t_events[0][0])
        t_list += sol.t[keep].tolist() + [te]
        p_list += sol.y[0][keep].tolist() + [float(sol.y_events[0][0][0])]
        w_list += sol.y[1][keep].tolist() + [float(sol.y_events[0][0][1])]
        if three:
            d_list += sol.y[2][keep].tolist() + [float(sol.y_events[0][0][2])]
        else:
            d_list += [d_const(t) for t in t_list]
        t_ign = t_list[-1]
        flags["inconsistent"] = flags["outside"] = 0
        flags["used"] = set()
    else:
        t_list, w_list, p_list, d_list = [0.0], [0.0], [p_first_qs], [d0]

    # ---- quasi-steady march in web steps, the throat solved per step
    t, w, p, d = t_list[-1], w_list[-1], p_list[-1], d_list[-1]
    for k in np.flatnonzero(w_grid > w * (1.0 + 1e-15) if w > 0 else w_grid > 0.0):
        if cancel is not None and k % 64 == 0:
            cancel()
        w2 = float(w_grid[k])
        dw = w2 - w
        Ab2 = float(Ab_grid[k])
        r1 = rate_b(p)
        dt = dw / r1 if r1 > 0 else 0.0
        d2 = d_const(t + dt) if model == "constant" else d + 2.0 * rate * p * dt
        p2 = p
        for _ in range(MARCH_PASSES):
            At2 = th.area(d2)
            target = p_qs(Ab2, At2, p if p > 0 else None, transients)
            if transients:
                tau = float(Vc_grid[k]) * cs / (RT * At2)
                lam = (1.0 - law.exponent(max(target, p))) / tau
                p2 = target + (p - target) * math.exp(-lam * dt)
                for _ in range(3):
                    rbar = 0.5 * (r1 + rate_b(p2))
                    dt = dw / rbar if rbar > 0 else 0.0
                    p2 = target + (p - target) * math.exp(-lam * dt)
            else:
                p2 = target
                rbar = 0.5 * (r1 + rate_b(p2))
                dt = dw / rbar if rbar > 0 else 0.0
            d2 = d_const(t + dt) if model == "constant" else d + rate * (p + p2) * dt
        t, w, p, d = t + dt, w2, p2, d2
        t_list.append(t)
        w_list.append(w)
        p_list.append(p)
        d_list.append(d)
    t_web_out = t

    # ---- tail-off with the eroding throat
    if transients and p > pa:
        p_bo = p
        peak_guess = max(p_list)
        Vb = float(Vc_grid[-1])
        tt, pp, dd = t_web_out, p_bo, d
        for i in range(1, B.TAIL_STEPS_MAX + 1):
            tau = Vb * cs / (RT * th.area(dd))
            h = tau / B.TAIL_STEPS_PER_TAU
            if model == "constant":
                d_mid = d_const(tt + 0.5 * h)
            else:
                d_mid = dd + rate * pp * h               # midpoint estimate (dD/dt = 2 c p over half a step)
            tau_m = Vb * cs / (RT * th.area(d_mid))
            p_new = pp * math.exp(-h / tau_m)
            dd = d_const(tt + h) if model == "constant" else dd + rate * (pp + p_new) * h
            tt, pp = tt + h, p_new
            t_list.append(tt)
            w_list.append(w)
            p_list.append(pp)
            d_list.append(dd)
            e, pepc, cfv = th.coeffs(dd)
            f_amb = cfv * th.area(dd) * pp - pa * Ae
            e0, _, cf0 = th.coeffs(d0)
            if f_amb < 0.5 * burn_end_fraction * (cf0 * At0 * peak_guess - pa * Ae) or pp <= pa / crit:
                break

    tt_ = np.asarray(t_list)
    ww = np.asarray(w_list)
    pp_ = np.asarray(p_list)
    dd_ = np.asarray(d_list)
    if model == "constant":
        dd_ = d0 + 2.0 * rate * tt_
    co = [th.coeffs(float(x)) for x in dd_]
    eps_t = np.array([c[0] for c in co])
    pepc_t = np.array([c[1] for c in co])
    cfv_t = np.array([c[2] for c in co])
    At_t = 0.25 * math.pi * dd_ * dd_
    f_vac = cfv_t * At_t * pp_
    f_amb = np.maximum(f_vac - pa * Ae, 0.0)
    if not transients:
        f_amb = np.where(pp_ > 0, f_amb, 0.0)
    peak = float(f_amb.max())
    if peak <= 0.0:
        raise B.BallisticsError("NO_THRUST", "the motor produces no thrust at this ambient pressure",
                                why=f"peak chamber pressure {pp_.max():.4g} Pa against ambient {pa:.4g} Pa",
                                fix="check Kn, the throat and the expansion ratio", field="nozzle")
    i_peak = int(f_amb.argmax())
    thr = burn_end_fraction * peak
    below = np.flatnonzero((f_amb < thr) & (np.arange(len(f_amb)) > i_peak))
    cut_fraction = None
    if below.size:
        j = int(below[0])
        f1, f2 = f_amb[j - 1], f_amb[j]
        s = (f1 - thr) / (f1 - f2) if f1 != f2 else 1.0
        cut_fraction = float(s)

        def cut(a):
            return np.append(a[:j], a[j - 1] + s * (a[j] - a[j - 1]))
        tt_, ww, pp_ = cut(tt_), cut(ww), cut(pp_)
        dd_ = (d0 + 2.0 * rate * tt_) if model == "constant" else cut(dd_)
        co = [th.coeffs(float(x)) for x in dd_]
        eps_t = np.array([c[0] for c in co])
        pepc_t = np.array([c[1] for c in co])
        cfv_t = np.array([c[2] for c in co])
        At_t = 0.25 * math.pi * dd_ * dd_
        f_vac = cfv_t * At_t * pp_
        f_amb = np.append(f_amb[:j], thr)
    n = len(tt_)

    Ab = np.interp(ww, w_grid, Ab_grid)
    Vc = np.interp(ww, w_grid, Vc_grid)
    Vp = np.interp(ww, w_grid, geo.volume)
    rr = np.array([rate_b(float(x)) for x in pp_])
    mdot = (np.array([mdot_noz(float(x), float(a)) for x, a in zip(pp_, At_t)]) if transients else rho_p * Ab * rr)
    seg_ab = np.array([np.interp(ww, w_grid, a) for a in geo.seg_burning_area])
    seg_ap = np.array([np.interp(ww, w_grid, a) for a in geo.seg_port_area])
    gen_cum = np.cumsum(seg_ab, axis=0) * rho_p * rr
    with np.errstate(divide="ignore", invalid="ignore"):
        seg_flux = np.where(seg_ap > 0, gen_cum / seg_ap, np.nan)
    has_port = ~np.all(np.isnan(seg_flux), axis=0)
    flux = np.where(has_port, np.nanmax(np.where(np.isnan(seg_flux), -np.inf, seg_flux), axis=0), 0.0)
    aft_port = seg_ap[-1]
    port_throat = np.where(np.isnan(aft_port), np.nan, aft_port / At_t)
    with np.errstate(divide="ignore", invalid="ignore"):
        cf_amb = np.where(pp_ > 0, f_amb / (At_t * pp_), 0.0)
    ch = {"t_s": tt_, "web_m": ww, "pc_Pa": pp_, "kn": Ab / At_t, "burn_rate_m_s": rr, "burning_area_m2": Ab,
          "thrust_amb_N": f_amb, "thrust_vac_N": f_vac, "cf_amb": cf_amb, "pe_Pa": pepc_t * pp_, "mdot_kg_s": mdot,
          "mass_flux_kg_m2s": flux, "port_to_throat": port_throat, "port_mach": B.port_mach(flux, pp_, gas),
          "free_volume_m3": Vc, "propellant_mass_kg": rho_p * Vp, "throat_diameter_m": dd_, "throat_area_m2": At_t}

    def integ(y: np.ndarray) -> float:
        return float(np.sum(0.5 * (y[1:] + y[:-1]) * np.diff(tt_)))

    it_amb, it_vac = integ(f_amb), integ(f_vac)
    m_prop = rho_p * geo.volume0
    m_out = integ(mdot)
    t_end = float(tt_[-1])
    j_pc = int(pp_.argmax())
    steady = (tt_ >= t_ign) & (tt_ <= t_web_out) & (pp_ > pa / crit) & (Ab > 0)
    pe = ch["pe_Pa"]
    sep = steady & separation.summerfield_separates(pe, pa, separation_ratio)
    sep_time = float(np.sum(np.diff(tt_) * (sep[1:] & sep[:-1])))
    avg_f = it_amb / t_end if t_end > 0 else 0.0
    after_ign = tt_ >= t_ign
    residual = float(rho_p * Vp[-1])
    if flags["inconsistent"]:
        warnings.append(f"burn-rate law: at {flags['inconsistent']} web steps no pressure range contained its own "
                        "quasi-steady pressure (the law is not continuous across a range boundary); the boundary was used")
    if flags["outside"]:
        warnings.append("chamber pressure left the pressure ranges of the burn-rate law; the nearest range was extrapolated")
    if sep.any():
        warnings.append(f"nozzle may separate: exit pressure fell below {separation_ratio:g} x ambient for {sep_time:.3g} s "
                        f"(lowest {float(pe[steady].min()) / pa:.2f} x ambient); the thrust is not corrected for it")
    if residual > 0.005 * m_prop:
        warnings.append(f"{residual / m_prop:.1%} of the propellant (slivers) is still unburnt when thrust falls below "
                        f"{burn_end_fraction:.0%} of peak")
    d_end = float(dd_[-1])
    if d_end >= th.de:
        warnings.append("the eroded throat reaches the exit diameter: the area ratio is held at 1 (sonic exit)")
    kn_t = Ab / At_t
    g_mean = float(integ(dd_) / t_end) if t_end > 0 else d0
    eps0 = th.eps(d0)
    summary = {
        "grain_temperature_K": Tg, "transients": bool(transients),
        "burn_time_s": t_end, "t_ignition_s": t_ign, "t_web_burnout_s": float(min(t_web_out, t_end)),
        "t_tailoff_s": float(max(t_end - t_web_out, 0.0)),
        "total_impulse_Ns": it_amb, "total_impulse_vac_Ns": it_vac,
        "isp_s": it_amb / (m_prop * B.G0), "isp_vac_s": it_vac / (m_prop * B.G0),
        "average_thrust_N": avg_f, "peak_thrust_N": peak, "t_peak_thrust_s": float(tt_[i_peak]),
        "pc_max_Pa": float(pp_[j_pc]), "pc_average_Pa": integ(pp_) / t_end if t_end > 0 else 0.0,
        "peak_pressure_instant": {"t_s": float(tt_[j_pc]), "pc_Pa": float(pp_[j_pc]), "burn_rate_m_s": float(rr[j_pc]),
                                  "kn": float(kn_t[j_pc]), "thrust_N": float(f_amb[j_pc])},
        "kn_initial": float(Ab_grid[0] / At0), "kn_max": float(np.max(kn_t)),
        "first_quasi_steady_pc_Pa": float(p_first_qs),
        "ignition": {"criterion": ignition_fraction,
                     "p_end_over_first_quasi_steady": (float(np.interp(t_ign, tt_, pp_)) /
                                                       p_qs(Ab_at(float(np.interp(t_ign, tt_, ww))), th.area(float(np.interp(t_ign, tt_, dd_))), None, True)) if transients else None},
        "burn_end": {"criterion": burn_end_fraction, "thrust_end_over_peak": float(f_amb[-1] / peak),
                     "thrust_before_end_over_peak": float(f_amb[-2] / peak) if n > 1 else None, "cut_fraction": cut_fraction},
        "propellant_mass_kg": m_prop, "mass_expelled_kg": m_out, "propellant_unburnt_kg": residual,
        "cstar_effective_m_s": cs, "cf_vac_delivered": float(th.coeffs(d0)[2]), "cf_vac_ideal": gas.cf_vac,
        "divergence_factor": nozzle.divergence, "nozzle_efficiency": nozzle.efficiency, "expansion_ratio": eps0,
        "throat_area_m2": At0, "exit_area_m2": Ae, "ambient_p_Pa": pa, "pe_over_pc": gas.pe_over_pc,
        "port_to_throat_initial": None if math.isnan(float(port_throat[0])) else float(port_throat[0]),
        "mass_flux_max_kg_m2s": float(np.nanmax(flux[after_ign])), "port_mach_max": float(ch["port_mach"][after_ign].max()),
        "lstar_initial_m": float(Vc_grid[0] / At0), "lstar_final_m": float(Vc_grid[-1] / At_t[-1]),
        "lstar_mean_m": float(np.mean(Vc / At_t)),
        "volumetric_loading": float(geo.volume0 / geo.chamber_volume),
        "separation": {"criterion_pe_over_pa": separation_ratio, "flag": bool(sep.any()), "time_s": sep_time,
                       "pe_over_pa_min": float(pe[steady].min() / pa) if steady.any() and pa > 0 else None,
                       "pe_min_Pa": float(pe[steady].min()) if steady.any() else None},
        "burn_rate_ranges_used": len(flags["used"]), "burn_rate_ranges": len(law.ranges),
        "burn_rate_outside_data_steps": int(flags["outside"]), "burn_rate_inconsistent_steps": int(flags["inconsistent"]),
        "class": B.motor_class(it_amb, avg_f),
        "throat_erosion": {"model": model, "rate": rate, "unit": UNITS[model], "material": erosion.get("material") or "other",
                           "source": erosion.get("source") or "", "throat_diameter_initial_m": d0, "throat_diameter_final_m": d_end,
                           "throat_growth_m": d_end - d0, "throat_diameter_mean_m": g_mean,
                           "area_growth_fraction": (d_end * d_end) / (d0 * d0) - 1.0, "expansion_ratio_final": th.eps(d_end),
                           "method": "SOL-12 (V-SOL-12): " + ("d(D_t)/dt = 2 c_e Pc (openMotor's model)" if model == "pressure"
                                                              else "D_t = D_t0 + 2 r t (constant recession)")},
    }
    from .ballistics import Result
    return Result(ch, summary, warnings)


# ----------------------------------------------------------------------------- QA-01 golden runner (V-SOL-12)

def _solve_demo(inputs: Mapping[str, Any], erosion: Mapping[str, Any] | None, settings: Mapping[str, Any] | None = None):
    """The demo motor (solid.checks: KNSB by entered reference values, no thermochemistry engine) solved with the throat erosion
    given (None: the input absent)."""
    import copy

    from . import burnback, motor as SM
    from .module import SolidInputs
    raw = copy.deepcopy(dict(inputs))
    if erosion is not None:
        raw["nozzle"] = dict(raw["nozzle"], throat_erosion=dict(erosion))
    inp = SolidInputs.model_validate(raw)
    d = inp.model_dump(mode="python")
    d["segments"] = [s.geometry() for s in inp.segments]
    s = SM.settings_in_force(dict(settings or {}))
    geo = burnback.motor_geometry(d["segments"], map_size=s["map_size"], web_steps=s["web_steps"], backend=s["fmm_backend"],
                                  free_volume=float(d.get("free_volume_m3", 0.0)), contour_levels=s["contour_levels"])
    return SM.simulate_all(d, geo, s)["runs"]["nominal"], d


def _same(a, b) -> bool:
    """Bit-for-bit equality of two Results (every channel, every summary value)."""
    if set(a.channels) != set(b.channels):
        return False
    for k in a.channels:
        x, y = np.asarray(a.channels[k]), np.asarray(b.channels[k])
        if x.shape != y.shape or not np.array_equal(x, y, equal_nan=True):
            return False
    import json
    return json.dumps(a.summary, sort_keys=True, default=str) == json.dumps(b.summary, sort_keys=True, default=str)


def golden_run(case, ctx: dict) -> dict:
    """QA-01 runner for V-SOL-12 (kind "solid_throat_erosion"; SOL-12, TST-08). On solid.checks' BATES demo motor (KNSB by entered
    reference values; no thermochemistry engine, classic quasi-steady march, so the golden values do not depend on the backend):
      zero      rate 0 gives the motor without the input, bit for bit (case tolerance "zero_erosion")
      constant  a constant recession rate: the throat area channel against (pi/4)(D_t0 + 2 r t)^2 (constant_rate_area_rel)
      inverse   TST-08's fit on the noise-free trace of a motor solved with a known pressure coefficient recovers it
                (tst08_synthetic.noise_free_rel)
    The openMotor cross-check and the seeded coverage are verify_T21's (O1, F1); golden points: the eroding motor's summary."""
    from . import checks
    from ..testdata import erosion as TE, process
    tol = case.data["tolerance"]
    motor = checks.demo_motors()["BATES x3"]
    st = {"transients": False}
    base, d = _solve_demo(motor, None, st)
    zero, _ = _solve_demo(motor, {"material": "graphite", "model": "pressure", "rate": 0.0, "source": "V-SOL-12"}, st)
    rate_c = 2e-4
    con, _ = _solve_demo(motor, {"material": "graphite", "model": "constant", "rate": rate_c, "source": "V-SOL-12"}, st)
    d0 = float(d["nozzle"]["throat_diameter_m"])
    t = np.asarray(con.channels["t_s"], float)
    ana = 0.25 * math.pi * (d0 + 2.0 * rate_c * t) ** 2
    area_rel = float(np.max(np.abs(np.asarray(con.channels["throat_area_m2"], float) - ana) / ana))
    coeff = 1e-10
    syn = TE.synthetic(motor, coeff, settings=st)
    rec, pre, post = TE.noisy_record(syn, noise_rel=0.0, diameter_sd_m=0.0, seed=0)
    pr = process.prepare(rec, {"filter": {"mode": "none"}, "despike": False, "tare": {"mode": "none"},
                               "burn": {"channel": "pc", "start_s": float(syn["t_s"][0]), "end_s": float(syn["t_s"][-1])}})
    inv = TE.fit(pr, pre, post, 1e-12, 0.0)["value"]
    inv_rel = abs(inv - coeff) / coeff
    rows = [("constant-rate area", area_rel, float(tol["constant_rate_area_rel"])),
            ("noise-free inversion", inv_rel, float(tol["tst08_synthetic"]["noise_free_rel"]))]
    bad = [f"{n}: {e:.3g} > {t_:.3g}" for n, e, t_ in rows if not e <= t_]
    identical = _same(base, zero)
    if not identical:
        bad.insert(0, "rate 0 differs from the motor without the input")
    worst = max(rows, key=lambda r: r[1] / r[2])
    ref = {"status": "fail" if bad else "pass", "compared": len(rows) + 1, "worst_ratio": worst[1] / worst[2],
           "summary": "; ".join(bad[:3]) if bad else (f"rate 0 bit for bit; constant-rate area {area_rel:.2g} (<= {rows[0][2]:g}); "
                                                      f"noise-free inversion {inv_rel:.2g} (<= {rows[1][2]:g})")}
    pres, _ = _solve_demo(motor, {"material": "graphite", "model": "pressure", "rate": coeff, "source": "V-SOL-12"}, st)
    points = []
    for key, r in (("BATES x3 pressure 1e-10", pres), ("BATES x3 constant 2e-4", con)):
        s = r.summary
        points.append({"key": key, "values": {"pc_max_Pa": s["pc_max_Pa"], "total_impulse_Ns": s["total_impulse_Ns"],
                                              "burn_time_s": s["burn_time_s"],
                                              "throat_diameter_final_m": s["throat_erosion"]["throat_diameter_final_m"],
                                              "expansion_ratio_final": s["throat_erosion"]["expansion_ratio_final"]}})
    points.append({"key": "inverse", "values": {"coeff_fitted_m_s_Pa": inv, "integral_Pa_s": float(np.trapezoid(syn["pc_Pa"], syn["t_s"]))}})
    return {"points": points, "reference": ref}
