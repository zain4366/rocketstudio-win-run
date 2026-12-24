"""SOL-05: internal ballistics of a solid motor on the burnback tables.

Model (0-D chamber, one pressure, gas at the chamber temperature with constant properties)

  mass balance      V_c/(R T_c) dp/dt = (rho_p - rho_g) A_b r + mdot_igniter - mdot_nozzle
                    rho_g = p / (R T_c);  dV_c/dt = A_b r;  dw/dt = r(p, T_grain)
  nozzle flow       mdot = p A_t / (eta_c c*) when choked; the isentropic subsonic expression,
                    scaled to meet it at the critical pressure ratio, below that
  quasi-steady      p = (Kn rho a c*)^(1 / (1 - n)), Kn = A_b / A_t, with the burn-rate range
                    that contains its own pressure (burnrate.py)

Three phases when `transients` is on (default):
  1 ignition fill   the two equations above integrated from ambient pressure (LSODA) until the
                    pressure reaches `ignition_fraction` (0.90, PLAN 8.4) of the quasi-steady
                    value at the web regressed so far; all burning surfaces are alight from t = 0
  2 quasi-steady    marched in web steps. The pressure follows the quasi-steady value of each
                    step with the first-order lag of the chamber, p -> p_qs + (p - p_qs) exp(-dt
                    (1 - n) / tau), tau = V_c eta_c c* / (R T_c A_t) (the exact solution of the
                    mass balance linearised about p_qs over the step), so a fast change of burning
                    area (slivers, a segment burning out) is not followed faster than the chamber
                    can empty. The quasi-steady value includes the gas that fills the growing free
                    volume (rho_p - rho_g).
  3 tail-off        after the last web is consumed: isothermal blow-down p = p_bo exp(-t / tau)
The burn ends when ambient thrust falls below `burn_end_fraction` (0.02, PLAN 8.4) of its peak.

With `transients` off the solver gives the classic quasi-steady curve only: p = (Kn rho a
c*)^(1/(1-n)) from t = 0 to web burnout, gas storage neglected (the textbook hand calculation,
and what openMotor computes; used for those comparisons).

Thrust (SOL-05)
  F_vac = eta_n (lambda C_F,mom + (p_e/p_c) eps) A_t p_c,  lambda = (1 + cos alpha)/2,
  F_amb = F_vac - p_a A_e (never below zero), C_F,mom = C_F,vac,ideal - (p_e/p_c) eps.
  C_F,vac,ideal and p_e/p_c come from the thermochemistry source at the motor's area ratio.
  Separation flag: p_e < `separation_ratio` p_a (0.4, the Summerfield criterion; screening only,
  the thrust is not corrected. T9 adds the Summerfield and Schmucker screening on the Nozzle page).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from ..nozzle import separation
from .burnback import MotorGeometry
from .burnrate import BurnRateLaw
from .thermo_link import Gas

G0 = 9.80665
IGNITION_FRACTION = 0.90        # PLAN 8.4
BURN_END_FRACTION = 0.02        # PLAN 8.4
SEPARATION_RATIO = separation.SUMMERFIELD_RATIO     # Summerfield criterion (screening); one implementation, shared with the Nozzle page
IGNITION_T_MAX = 20.0           # s
TAIL_STEPS_PER_TAU = 10
FREE_VOLUME_FLOOR = 0.01
TAIL_STEPS_MAX = 2000
CANCEL_EVERY_RHS = 50           # ignition fill: cancel checked every this many right-hand-side calls
CLASS_BOUNDS = (("A", 2.5), ("B", 5.0), ("C", 10.0), ("D", 20.0), ("E", 40.0), ("F", 80.0), ("G", 160.0), ("H", 320.0),
                ("I", 640.0), ("J", 1280.0), ("K", 2560.0), ("L", 5120.0), ("M", 10240.0), ("N", 20480.0),
                ("O", 40960.0))                                                    # PLAN 8.2, upper limit inclusive
CHANNELS = ("t_s", "web_m", "pc_Pa", "kn", "burn_rate_m_s", "burning_area_m2", "thrust_amb_N", "thrust_vac_N", "cf_amb",
            "pe_Pa", "mdot_kg_s", "mass_flux_kg_m2s", "port_to_throat", "port_mach", "free_volume_m3", "propellant_mass_kg")


class BallisticsError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


@dataclass
class Nozzle:
    throat_diameter: float
    exit_diameter: float
    half_angle: float = math.radians(15.0)
    efficiency: float = 1.0

    @property
    def At(self) -> float:
        return 0.25 * math.pi * self.throat_diameter ** 2

    @property
    def Ae(self) -> float:
        return 0.25 * math.pi * self.exit_diameter ** 2

    @property
    def eps(self) -> float:
        return (self.exit_diameter / self.throat_diameter) ** 2

    @property
    def divergence(self) -> float:
        return 0.5 * (1.0 + math.cos(self.half_angle))


@dataclass
class Result:
    channels: dict[str, np.ndarray]
    summary: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


def motor_class(total_impulse: float, average_thrust: float) -> dict[str, Any]:
    """Letter and average thrust, e.g. "J 412" (PLAN 8.2). The letter is rocketstudio.units'
    motor_class, the one implementation of the class letter (T5; T10 carry-over); the code below
    answers only where that one refuses (no impulse, or beyond class Z)."""
    from ..units import UnitError, motor_class as class_letter
    try:
        letter = class_letter(total_impulse)
        return {"letter": letter, "designation": f"{letter} {average_thrust:.0f}", "total_impulse_Ns": total_impulse}
    except UnitError:
        pass
    letter = None
    for name, hi in CLASS_BOUNDS:
        if total_impulse <= hi:
            letter = name
            break
    if letter is None:                       # above O: each class doubles
        k = math.ceil(math.log2(total_impulse / CLASS_BOUNDS[-1][1]) - 1e-12)
        letter = chr(ord("O") + k) if ord("O") + k <= ord("Z") else f"O+{k}"
    sub = ""
    if total_impulse <= 0.3125:
        sub = "1/8"
    elif total_impulse <= 0.625:
        sub = "1/4"
    elif total_impulse <= 1.25:
        sub = "1/2"
    return {"letter": sub + letter, "designation": f"{sub}{letter} {average_thrust:.0f}", "total_impulse_Ns": total_impulse}


def _psi(x: float, g: float) -> float:
    return math.sqrt(max(x ** (2.0 / g) - x ** ((g + 1.0) / g), 0.0))


def nozzle_flow_factor(p: float, pa: float, g: float) -> float:
    """mdot / (p A_t / c*): 1 when choked, the isentropic subsonic ratio below critical."""
    if p <= pa:
        return 0.0
    crit = (2.0 / (g + 1.0)) ** (g / (g - 1.0))
    x = pa / p
    if x <= crit:
        return 1.0
    return _psi(x, g) / _psi(crit, g)


def port_mach(G: np.ndarray, p: np.ndarray, gas: Gas) -> np.ndarray:
    """Mach number in the port from mass flux G = p sqrt(gamma/(R T)) M (1 + (gamma-1)/2 M^2)^(-(gamma+1)/(2(gamma-1)))."""
    g = gas.gamma
    with np.errstate(divide="ignore", invalid="ignore"):
        y = np.where(p > 0, G / (p * math.sqrt(g / (gas.R * gas.Tc))), 0.0)
    y_max = (2.0 / (g + 1.0)) ** ((g + 1.0) / (2.0 * (g - 1.0)))
    y = np.clip(np.nan_to_num(y), 0.0, y_max)
    M = y.copy()
    for _ in range(40):
        M = y * (1.0 + 0.5 * (g - 1.0) * M * M) ** ((g + 1.0) / (2.0 * (g - 1.0)))
        M = np.minimum(M, 1.0)
    return M


def simulate(geo: MotorGeometry, law: BurnRateLaw, gas: Gas, rho_p: float, nozzle: Nozzle, *, ambient_p: float = 101325.0,
             grain_T: float | None = None, transients: bool = True, combustion_efficiency: float = 1.0,
             ignition_fraction: float = IGNITION_FRACTION, burn_end_fraction: float = BURN_END_FRACTION,
             separation_ratio: float = SEPARATION_RATIO, igniter_mass: float = 0.0, igniter_time: float = 0.05,
             cancel: Callable[[], None] | None = None, erosion: dict | None = None) -> Result:
    """Chamber pressure, thrust and the other SOL-05 channels against time for one grain
    temperature. All SI. `erosion` (SOL-12, T21): the nozzle's throat_erosion input; absent or a zero rate runs the code
    below unchanged, otherwise rocketstudio.solid.erosion solves the motor with an eroding throat."""
    if erosion:
        from . import erosion as _er
        if _er.active(erosion):
            return _er.simulate_eroding(geo, law, gas, rho_p, nozzle, erosion=erosion, ambient_p=ambient_p, grain_T=grain_T,
                                        transients=transients, combustion_efficiency=combustion_efficiency,
                                        ignition_fraction=ignition_fraction, burn_end_fraction=burn_end_fraction,
                                        separation_ratio=separation_ratio, igniter_mass=igniter_mass, igniter_time=igniter_time,
                                        cancel=cancel)
    At, Ae, eps = nozzle.At, nozzle.Ae, nozzle.eps
    pa = float(ambient_p)
    Tg = law.T_ref if grain_T is None else float(grain_T)
    fT = law.temperature_factor(Tg)
    cs = combustion_efficiency * gas.cstar
    RT = gas.R * gas.Tc
    g = gas.gamma
    cf_mom = gas.cf_vac - gas.pe_over_pc * eps
    cf_vac = nozzle.efficiency * (nozzle.divergence * cf_mom + gas.pe_over_pc * eps)
    crit = (2.0 / (g + 1.0)) ** (g / (g - 1.0))
    warnings: list[str] = list(law.notes)

    w_grid = geo.w
    Ab_grid = geo.burning_area
    Vc_grid = geo.free_volume()
    floor = FREE_VOLUME_FLOOR * geo.chamber_volume
    if np.any(Vc_grid < floor):
        Vc_grid = np.maximum(Vc_grid, floor)
        warnings.append(f"the grain fills the chamber at ignition: a free volume of {FREE_VOLUME_FLOOR:.0%} of the chamber "
                        "volume was assumed for the ignition transient (enter free_volume_m3 for the real head space)")

    def Ab_at(w: float) -> float:
        return float(np.interp(w, w_grid, Ab_grid))

    def Vc_at(w: float) -> float:
        return float(np.interp(w, w_grid, Vc_grid))

    flags = {"inconsistent": 0, "outside": 0, "used": set()}

    def p_qs(Ab: float, p_prev: float | None, storage: bool) -> float:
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

    def rate(p: float) -> float:
        return law.rate(p, Tg)

    def mdot_noz(p: float) -> float:
        return p * At / cs * nozzle_flow_factor(p, pa, g)

    t_list: list[float] = []
    w_list: list[float] = []
    p_list: list[float] = []
    t_ign = 0.0
    p_first_qs = p_qs(Ab_at(0.0), None, transients)
    if p_first_qs <= pa / crit:
        raise BallisticsError(
            "MOTOR_DOES_NOT_PRESSURISE", f"the quasi-steady chamber pressure at ignition is only {p_first_qs:.4g} Pa: the "
            "nozzle does not choke", why=f"initial Kn {Ab_at(0.0) / At:.1f} is too low for this propellant",
            fix="reduce the throat diameter or increase the burning area", field="nozzle.throat_diameter_m")

    if transients:
        from scipy.integrate import solve_ivp
        mdot_ign = igniter_mass / igniter_time if igniter_mass > 0 and igniter_time > 0 else 0.0
        calls = [0]

        def rhs(t, y):
            calls[0] += 1
            if cancel is not None and calls[0] % CANCEL_EVERY_RHS == 0:
                cancel()                                  # raised through solve_ivp: the fill stops here
            p, w = max(y[0], 1.0), min(max(y[1], 0.0), geo.web_end)
            r = rate(p)
            gen = (rho_p - p / RT) * Ab_at(w) * r + (mdot_ign if t < igniter_time else 0.0)
            return [RT / Vc_at(w) * (gen - mdot_noz(p)), r]

        def reached(t, y):
            return y[0] - ignition_fraction * p_qs(Ab_at(min(max(y[1], 0.0), geo.web_end)), y[0], True)
        reached.terminal = True
        reached.direction = 1.0
        sol = solve_ivp(rhs, (0.0, IGNITION_T_MAX), [pa, 0.0], method="LSODA", events=reached, rtol=1e-8, atol=[1.0, 1e-12],
                        max_step=0.05)
        if not sol.success or sol.t_events[0].size == 0:
            raise BallisticsError("IGNITION_NOT_REACHED", f"chamber pressure did not reach {ignition_fraction:.0%} of its "
                                  f"quasi-steady value within {IGNITION_T_MAX:g} s", fix="check the burn-rate law at low "
                                  "pressure and the throat diameter", field="propellant.burn_rate")
        keep = sol.t <= sol.t_events[0][0]
        t_list += sol.t[keep].tolist() + [float(sol.t_events[0][0])]
        p_list += sol.y[0][keep].tolist() + [float(sol.y_events[0][0][0])]
        w_list += sol.y[1][keep].tolist() + [float(sol.y_events[0][0][1])]
        t_ign = t_list[-1]
        flags["inconsistent"] = flags["outside"] = 0          # count the marched part only
        flags["used"] = set()
    else:
        t_list, w_list, p_list = [0.0], [0.0], [p_first_qs]

    # ---- phase 2: quasi-steady march in web steps
    t, w, p = t_list[-1], w_list[-1], p_list[-1]
    for k in np.flatnonzero(w_grid > w * (1.0 + 1e-15) if w > 0 else w_grid > 0.0):
        if cancel is not None and k % 64 == 0:
            cancel()
        w2 = float(w_grid[k])
        dw = w2 - w
        Ab2 = float(Ab_grid[k])
        target = p_qs(Ab2, p if p > 0 else None, transients)
        r1 = rate(p)
        if transients:
            tau = float(Vc_grid[k]) * cs / (RT * At)
            lam = (1.0 - law.exponent(max(target, p))) / tau
            dt = dw / r1 if r1 > 0 else 0.0
            p2 = target + (p - target) * math.exp(-lam * dt)
            for _ in range(3):
                rbar = 0.5 * (r1 + rate(p2))
                dt = dw / rbar if rbar > 0 else 0.0
                p2 = target + (p - target) * math.exp(-lam * dt)
        else:
            p2 = target
            rbar = 0.5 * (r1 + rate(p2))
            dt = dw / rbar if rbar > 0 else 0.0
        t, w, p = t + dt, w2, p2
        t_list.append(t)
        w_list.append(w)
        p_list.append(p)
    t_web_out = t

    # ---- phase 3: tail-off (isothermal blow-down of the burnt-out chamber)
    if transients and p > pa:
        tau = float(Vc_grid[-1]) * cs / (RT * At)
        p_bo = p
        peak_guess = max(p_list)
        for i in range(1, TAIL_STEPS_MAX + 1):
            tt = i * tau / TAIL_STEPS_PER_TAU
            pp = p_bo * math.exp(-tt / tau)
            t_list.append(t_web_out + tt)
            w_list.append(w)
            p_list.append(pp)
            f_amb = cf_vac * At * pp - pa * Ae
            if f_amb < 0.5 * burn_end_fraction * (cf_vac * At * peak_guess - pa * Ae) or pp <= pa / crit:
                break

    tt_ = np.asarray(t_list)
    ww = np.asarray(w_list)
    pp_ = np.asarray(p_list)
    f_vac = cf_vac * At * pp_
    f_amb = np.maximum(f_vac - pa * Ae, 0.0)
    if not transients:
        f_amb = np.where(pp_ > 0, f_amb, 0.0)
    peak = float(f_amb.max())
    if peak <= 0.0:
        raise BallisticsError("NO_THRUST", "the motor produces no thrust at this ambient pressure",
                              why=f"peak chamber pressure {pp_.max():.4g} Pa against ambient {pa:.4g} Pa at area ratio {eps:.3g}",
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
        tt_ = np.append(tt_[:j], tt_[j - 1] + s * (tt_[j] - tt_[j - 1]))
        ww = np.append(ww[:j], ww[j - 1] + s * (ww[j] - ww[j - 1]))
        pp_ = np.append(pp_[:j], pp_[j - 1] + s * (pp_[j] - pp_[j - 1]))
        f_vac = cf_vac * At * pp_
        f_amb = np.append(f_amb[:j], thr)
    n = len(tt_)

    Ab = np.interp(ww, w_grid, Ab_grid)
    Vc = np.interp(ww, w_grid, Vc_grid)
    Vp = np.interp(ww, w_grid, geo.volume)
    rr = np.array([rate(float(x)) for x in pp_])
    mdot = np.array([mdot_noz(float(x)) for x in pp_]) if transients else rho_p * Ab * rr
    seg_ab = np.array([np.interp(ww, w_grid, a) for a in geo.seg_burning_area])
    seg_ap = np.array([np.interp(ww, w_grid, a) for a in geo.seg_port_area])
    gen_cum = np.cumsum(seg_ab, axis=0) * rho_p * rr                       # mass flow leaving each segment's aft end
    with np.errstate(divide="ignore", invalid="ignore"):
        seg_flux = np.where(seg_ap > 0, gen_cum / seg_ap, np.nan)
    has_port = ~np.all(np.isnan(seg_flux), axis=0)
    flux = np.where(has_port, np.nanmax(np.where(np.isnan(seg_flux), -np.inf, seg_flux), axis=0), 0.0)
    aft_port = seg_ap[-1]
    port_throat = np.where(np.isnan(aft_port), np.nan, aft_port / At)
    with np.errstate(divide="ignore", invalid="ignore"):
        cf_amb = np.where(pp_ > 0, f_amb / (At * pp_), 0.0)
    ch = {"t_s": tt_, "web_m": ww, "pc_Pa": pp_, "kn": Ab / At, "burn_rate_m_s": rr, "burning_area_m2": Ab,
          "thrust_amb_N": f_amb, "thrust_vac_N": f_vac, "cf_amb": cf_amb, "pe_Pa": gas.pe_over_pc * pp_, "mdot_kg_s": mdot,
          "mass_flux_kg_m2s": flux, "port_to_throat": port_throat, "port_mach": port_mach(flux, pp_, gas),
          "free_volume_m3": Vc, "propellant_mass_kg": rho_p * Vp}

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
    after_ign = tt_ >= t_ign            # port flow is not quasi-steady while the chamber fills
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
    summary = {
        "grain_temperature_K": Tg, "transients": bool(transients),
        "burn_time_s": t_end, "t_ignition_s": t_ign, "t_web_burnout_s": float(min(t_web_out, t_end)),
        "t_tailoff_s": float(max(t_end - t_web_out, 0.0)),
        "total_impulse_Ns": it_amb, "total_impulse_vac_Ns": it_vac,
        "isp_s": it_amb / (m_prop * G0), "isp_vac_s": it_vac / (m_prop * G0),
        "average_thrust_N": avg_f, "peak_thrust_N": peak, "t_peak_thrust_s": float(tt_[i_peak]),
        "pc_max_Pa": float(pp_[j_pc]), "pc_average_Pa": integ(pp_) / t_end if t_end > 0 else 0.0,
        "peak_pressure_instant": {"t_s": float(tt_[j_pc]), "pc_Pa": float(pp_[j_pc]), "burn_rate_m_s": float(rr[j_pc]),
                                  "kn": float(Ab[j_pc] / At), "thrust_N": float(f_amb[j_pc])},
        "kn_initial": float(Ab_grid[0] / At), "kn_max": float(Ab_grid.max() / At),
        "first_quasi_steady_pc_Pa": float(p_first_qs),
        "ignition": {"criterion": ignition_fraction,
                     "p_end_over_first_quasi_steady": (float(np.interp(t_ign, tt_, pp_)) /
                                                       p_qs(Ab_at(float(np.interp(t_ign, tt_, ww))), None, True)) if transients else None},
        "burn_end": {"criterion": burn_end_fraction, "thrust_end_over_peak": float(f_amb[-1] / peak),
                     "thrust_before_end_over_peak": float(f_amb[-2] / peak) if n > 1 else None, "cut_fraction": cut_fraction},
        "propellant_mass_kg": m_prop, "mass_expelled_kg": m_out, "propellant_unburnt_kg": residual,
        "cstar_effective_m_s": cs, "cf_vac_delivered": cf_vac, "cf_vac_ideal": gas.cf_vac, "divergence_factor": nozzle.divergence,
        "nozzle_efficiency": nozzle.efficiency, "expansion_ratio": eps, "throat_area_m2": At, "exit_area_m2": Ae,
        "ambient_p_Pa": pa, "pe_over_pc": gas.pe_over_pc,
        "port_to_throat_initial": None if math.isnan(float(port_throat[0])) else float(port_throat[0]),
        "mass_flux_max_kg_m2s": float(np.nanmax(flux[after_ign])), "port_mach_max": float(ch["port_mach"][after_ign].max()),
        "lstar_initial_m": float(Vc_grid[0] / At), "lstar_final_m": float(Vc_grid[-1] / At),
        "lstar_mean_m": float(np.mean(Vc) / At),
        "volumetric_loading": float(geo.volume0 / geo.chamber_volume),
        "separation": {"criterion_pe_over_pa": separation_ratio, "flag": bool(sep.any()), "time_s": sep_time,
                       "pe_over_pa_min": float(pe[steady].min() / pa) if steady.any() and pa > 0 else None,
                       "pe_min_Pa": float(pe[steady].min()) if steady.any() else None},
        "burn_rate_ranges_used": len(flags["used"]), "burn_rate_ranges": len(law.ranges),
        "burn_rate_outside_data_steps": int(flags["outside"]), "burn_rate_inconsistent_steps": int(flags["inconsistent"]),
        "class": motor_class(it_amb, avg_f),
    }
    return Result(ch, summary, warnings)
