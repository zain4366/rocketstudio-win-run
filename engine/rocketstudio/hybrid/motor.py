"""Hybrid motor simulation (HYB-02..05, HYB-08, HYB-09; ADR-019 decisions 5, 7, 10).

State y = [R (port radius), fuel burned, oxidizer delivered, nozzle flow integral, feed state ...], integrated by classical RK4 at a
fixed step (1 ms default, PLAN 8.5) with event landing (liquid run-out, regulator drop-out, web burn-out, valve close): when an
event function changes sign over a step, the step is bisected until the event instant is found to 1e-7 s, the motor takes that
partial step and switches phase. At every stage the chamber is quasi-steady:
    mdot_ox(Pc) + mdot_f = Pc At / (eta_c* c*(O/F, Pc)),   mdot_f = rho_f 2 pi R L a Gox^n,  Gox = mdot_ox / (pi R^2)
solved for Pc by Brent's method in a bracket around the previous value. The burn ends at thrust below 2 % of peak (as PLAN 8.4),
when the oxidizer is exhausted, the web burns out, the valve closes, or no chamber pressure can be choked (flame-out).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from . import feeds as feeds_mod
from . import grid as grid_mod
from . import injector, regression

G0 = 9.80665
SETTINGS = {"dt_s": 0.001, "burn_end_fraction": 0.02, "t_max_s": 600.0, "max_points": 2000, "event_tol_s": 1e-7}
N_BASE = 4                       # R, fuel burned, oxidizer delivered, nozzle flow integral


class MotorError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def settings_in_force(settings: Mapping[str, Any] | None) -> dict[str, Any]:
    s = dict(SETTINGS)
    for k, v in (settings or {}).items():
        if k in s and v is not None:
            s[k] = v
    if not (1e-5 <= float(s["dt_s"]) <= 0.01):
        raise MotorError("BAD_SETTING", "dt_s must be between 1e-5 and 0.01 s", field="dt_s")
    if not (0.001 <= float(s["burn_end_fraction"]) <= 0.5):
        raise MotorError("BAD_SETTING", "burn_end_fraction must be between 0.001 and 0.5", field="burn_end_fraction")
    return s


@dataclass
class Aux:
    pc: float
    mdot_ox: float
    mdot_f: float
    of: float
    gox: float
    r: float
    cstar: float
    mdot_noz: float
    delivery: Any
    note: str = ""
    backflow: bool = False
    flameout: bool = False


class Motor:
    def __init__(self, d: Mapping[str, Any], settings: Mapping[str, Any] | None = None, grid_folder: Any = None):
        self.s = settings_in_force(settings)
        self.d = d
        self.feed = feeds_mod.make(d["feed"])
        self.law = regression.resolve(d["regression"])
        self.pair = d["propellant"]["pair"]
        self.grid = grid_mod.for_pair(self.pair, grid_folder)
        g = d["grain"]
        self.rho_f = float(d["propellant"]["fuel_density_kg_m3"])
        self.L = float(g["length_m"])
        self.R0 = 0.5 * float(g["port_diameter_m"])
        self.R_out = 0.5 * float(g["outer_diameter_m"])
        if not self.R_out > self.R0:
            raise MotorError("GRAIN_GEOMETRY", "the grain outer diameter must exceed the port diameter", field="grain.outer_diameter_m")
        nz = d["nozzle"]
        self.Dt = float(nz["throat_diameter_m"])
        self.At = math.pi * self.Dt ** 2 / 4.0
        self.De = float(nz["exit_diameter_m"])
        self.Ae = math.pi * self.De ** 2 / 4.0
        self.eps = self.Ae / self.At
        if self.eps < 1.0:
            raise MotorError("NOZZLE_GEOMETRY", "exit diameter smaller than the throat", field="nozzle.exit_diameter_m")
        self.eta_noz = float(nz.get("efficiency", 1.0))
        self.eta_c = float(d["propellant"].get("combustion_efficiency", 1.0))
        self.pa = float(d.get("ambient_p_Pa", 101325.0))
        self.grid.at_eps(self.eps)          # build the nozzle table once
        self.warnings: list[str] = []
        self.clamps: set[str] = set()

    # ----------------------------------------------------------------------- chamber
    def _cstar(self, of: float, pc: float) -> float:
        return self.grid.cstar(of, pc)

    def _fuel(self, R: float, mo: float) -> tuple[float, float, float]:
        gox = mo / (math.pi * R * R)
        r = regression.rate(self.law, gox)
        return self.rho_f * 2.0 * math.pi * R * self.L * r, gox, r

    def chamber(self, t: float, y: list[float], phase: dict, guess: float | None) -> Aux:
        R = y[0]
        yf = y[N_BASE:]
        feed = self.feed

        def F(pc: float):
            dl = feed.deliver(yf, pc, t, phase)
            mf, gox, r = self._fuel(R, dl.mdot)
            of = dl.mdot / mf if mf > 0 else 1e9
            cs = self.eta_c * self._cstar(of, pc)
            return dl.mdot + mf - pc * self.At / cs, dl, mf, of, gox, r, cs

        lo = max(self.pa * 1.0001, 1.0e3)
        hi = min(feed.upstream_max(yf, phase) * (1.0 - 1e-9), 50.0e6)
        if not hi > lo:
            dl = feed.deliver(yf, lo, t, phase)
            return Aux(lo, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, dl, flameout=True)
        f_lo = F(lo)
        if f_lo[0] <= 0.0:
            return Aux(lo, f_lo[1].mdot, f_lo[2], f_lo[3], f_lo[4], f_lo[5], f_lo[6], lo * self.At / f_lo[6], f_lo[1], flameout=True)
        f_hi = F(hi)
        if f_hi[0] >= 0.0:
            _, dl, mf, of, gox, r, cs = f_hi
            return Aux(hi, dl.mdot, mf, of, gox, r, cs, hi * self.At / cs, dl, backflow=True)
        # secant from the previous value (Pc moves little per step); Brent in a bracket when it does not converge cleanly
        if guess and lo < guess < hi:
            x0, x1 = guess, guess * (1.0 + 1e-4)
            F0, F1 = F(x0), F(min(x1, hi))
            for _ in range(8):
                if F1[0] == F0[0]:
                    break
                x2 = x1 - F1[0] * (x1 - x0) / (F1[0] - F0[0])
                if not (lo < x2 < hi):
                    break
                x0, F0, x1 = x1, F1, x2
                F1 = F(x1)
                if abs(x1 - x0) <= 1e-12 * x1:
                    _, dl, mf, of, gox, r, cs = F1
                    return Aux(x1, dl.mdot, mf, of, gox, r, cs, x1 * self.At / cs, dl)
        # bracket around the guess, then Brent
        a, fa, b, fb = lo, f_lo, hi, f_hi
        if guess and lo < guess < hi:
            for delta in (0.002, 0.02, 0.2):
                ga, gb = max(lo, guess * (1 - delta)), min(hi, guess * (1 + delta))
                Fa, Fb = F(ga), F(gb)
                if Fa[0] > 0.0 > Fb[0]:
                    a, fa, b, fb = ga, Fa, gb, Fb
                    break
        best = _brent(lambda p: F(p), a, fa, b, fb)
        _, dl, mf, of, gox, r, cs = best[1]
        pc = best[0]
        return Aux(pc, dl.mdot, mf, of, gox, r, cs, pc * self.At / cs, dl)

    # ----------------------------------------------------------------------- derivatives
    def deriv(self, t: float, y: list[float], phase: dict, guess: float | None) -> tuple[list[float], Aux]:
        ax = self.chamber(t, y, phase, guess)
        if ax.flameout:
            dl = ax.delivery
            base = [0.0, 0.0, dl.mdot if dl else 0.0, 0.0]
            fd = self.feed.derivs(y[N_BASE:], dl) if dl else [0.0] * (len(y) - N_BASE)
            return base + fd, ax
        base = [ax.r, ax.mdot_f, ax.mdot_ox, ax.mdot_noz]
        return base + self.feed.derivs(y[N_BASE:], ax.delivery), ax

    def step(self, t: float, y: list[float], h: float, phase: dict, k1: tuple[list[float], Aux]) -> list[float]:
        d1, a1 = k1
        g = a1.pc
        y2 = [yi + 0.5 * h * di for yi, di in zip(y, d1)]
        d2, a2 = self.deriv(t + 0.5 * h, y2, phase, g)
        y3 = [yi + 0.5 * h * di for yi, di in zip(y, d2)]
        d3, a3 = self.deriv(t + 0.5 * h, y3, phase, a2.pc)
        y4 = [yi + h * di for yi, di in zip(y, d3)]
        d4, _ = self.deriv(t + h, y4, phase, a3.pc)
        return [yi + h / 6.0 * (p + 2.0 * q + 2.0 * r + s) for yi, p, q, r, s in zip(y, d1, d2, d3, d4)]

    def event_values(self, y: list[float], phase: dict) -> dict[str, float]:
        ev = {"web_burnout": self.R_out - y[0]}
        ev.update(self.feed.events(y[N_BASE:], phase))
        return ev


def _brent(f: Callable, a: float, fa: tuple, b: float, fb: tuple, rtol: float = 1e-12, itmax: int = 100):
    """Brent's root finder on f(x)[0]; returns (x, f(x)) of the best point."""
    A, FA, B, FB = a, fa, b, fb
    if abs(FA[0]) < abs(FB[0]):
        A, FA, B, FB = B, FB, A, FA
    C, FC = A, FA
    mflag = True
    D = 0.0
    for _ in range(itmax):
        fa0, fb0, fc0 = FA[0], FB[0], FC[0]
        if fb0 == 0.0 or abs(B - A) <= rtol * abs(B):
            return B, FB
        if fa0 != fc0 and fb0 != fc0:
            s = (A * fb0 * fc0 / ((fa0 - fb0) * (fa0 - fc0)) + B * fa0 * fc0 / ((fb0 - fa0) * (fb0 - fc0))
                 + C * fa0 * fb0 / ((fc0 - fa0) * (fc0 - fb0)))
        else:
            s = B - fb0 * (B - A) / (fb0 - fa0)
        cond = (not ((3 * A + B) / 4 < s < B or B < s < (3 * A + B) / 4)) or \
               (mflag and abs(s - B) >= abs(B - C) / 2) or (not mflag and abs(s - B) >= abs(C - D) / 2)
        if cond:
            s = 0.5 * (A + B)
            mflag = True
        else:
            mflag = False
        FS = f(s)
        D, C, FC = C, B, FB
        if fa0 * FS[0] < 0:
            B, FB = s, FS
        else:
            A, FA = s, FS
        if abs(FA[0]) < abs(FB[0]):
            A, FA, B, FB = B, FB, A, FA
    return B, FB


# --------------------------------------------------------------------------- run

def simulate(d: Mapping[str, Any], settings: Mapping[str, Any] | None = None, ctx: Any = None, grid_folder: Any = None) -> dict[str, Any]:
    """One burn: the full-resolution records and the events (rocketstudio.hybrid.results turns them into the stored values)."""
    t_start = time.perf_counter()
    m = Motor(d, settings, grid_folder)
    s = m.s
    dt = float(s["dt_s"])
    cancel = getattr(ctx, "check_cancelled", None) if ctx is not None else None
    progress = getattr(ctx, "progress", None) if ctx is not None else None
    y = [m.R0, 0.0, 0.0, 0.0] + m.feed.init()
    t = 0.0
    phase: dict[str, Any] = {}
    events: list[dict[str, Any]] = []
    rec: list[dict[str, Any]] = []
    tracker = regression.RangeTracker(m.law)
    t_end_fixed = m.feed.end_time()
    k1 = m.deriv(t, y, phase, None)
    if k1[1].flameout:
        raise MotorError("NO_IGNITION", "the chamber cannot be choked at ignition: the oxidizer flow is too small for the throat",
                         why=f"at ambient pressure the total flow {k1[1].mdot_ox + k1[1].mdot_f:.4g} kg/s is less than the throat passes",
                         fix="make the throat smaller or the oxidizer flow larger", field="nozzle.throat_diameter_m")
    if k1[1].backflow:
        raise MotorError("BACKFLOW_AT_IGNITION", "the chamber pressure would reach the injector upstream pressure at ignition",
                         fix="make the throat bigger or the injector smaller, or raise the tank pressure", field="nozzle.throat_diameter_m")
    peak_thrust = 0.0
    end_reason = None
    n = 0
    t_max = float(s["t_max_s"])
    while True:
        rec.append(_record(m, t, y, phase, k1[1]))
        tracker.add(t, k1[1].gox)
        f_now = rec[-1]["thrust_amb_N"]
        peak_thrust = max(peak_thrust, f_now)
        if end_reason:
            break
        if n > 0 and f_now < float(s["burn_end_fraction"]) * peak_thrust:
            end_reason = "thrust below the burn-end fraction of peak"
            break
        if k1[1].flameout:
            end_reason = "flame-out: no chamber pressure can be choked"
            break
        if t >= t_max:
            end_reason = f"time limit {t_max:g} s"
            break
        h = dt
        if t_end_fixed is not None and t + h >= t_end_fixed - 1e-12:
            h = t_end_fixed - t
        if h <= 1e-12:
            end_reason = "valve closed (feed duration)"
            break
        y_new = m.step(t, y, h, phase, k1)
        ev0, ev1 = m.event_values(y, phase), m.event_values(y_new, phase)
        crossed = [k for k in ev1 if ev0.get(k, 1.0) > 0.0 and ev1[k] <= 0.0]
        if crossed:
            # land on the earliest event
            lo_h, hi_h = 0.0, h
            first = crossed[0]
            while hi_h - lo_h > float(s["event_tol_s"]):
                mid = 0.5 * (lo_h + hi_h)
                ym = m.step(t, y, mid, phase, k1)
                evm = m.event_values(ym, phase)
                hit = [k for k in crossed if evm[k] <= 0.0]
                if hit:
                    hi_h, first = mid, hit[0]
                else:
                    lo_h = mid
            h = hi_h
            y_new = m.step(t, y, h, phase, k1)
            t = t + h
            y = y_new
            events.append({"event": first, "t_s": t})
            if first == "liquid_runout":
                if m.feed.kind == "n2o_blowdown":
                    phase["vapour"] = True
                    phase["runout_t"] = t
                else:
                    end_reason = "liquid run-out (pressurant-topped tank)"
            elif first == "web_burnout":
                end_reason = "web burn-out"
            elif first == "regulator_dropout":
                phase["dropout"] = True
                if m.feed.kind == "n2o_pressurant":
                    ml, Vu = m.feed._split(y[N_BASE])
                    phase["dropout_state"] = (Vu, m.feed.p_set - m.feed.s.p)
        else:
            t, y = t + h, y_new
            if t_end_fixed is not None and abs(t - t_end_fixed) <= 1e-12:
                events.append({"event": "valve_close", "t_s": t})
                end_reason = "valve closed (feed duration)"
        k1 = m.deriv(t, y, phase, k1[1].pc)
        n += 1
        if cancel and n % 200 == 0:
            cancel()
        if progress and n % 500 == 0:
            progress(min(0.99, t / max(t_end_fixed or 10.0, 1e-3)), f"t = {t:.3f} s")
    tracker.close()
    return {"motor": m, "records": rec, "events": events, "end_reason": end_reason, "tracker": tracker, "y_end": y,
            "phase": phase, "seconds": time.perf_counter() - t_start}


def _record(m: Motor, t: float, y: list[float], phase: dict, ax: Aux) -> dict[str, Any]:
    th = m.grid.point(ax.of if ax.of > 0 else m.grid.of[0], ax.pc, m.eps)
    if th.clamped:
        m.clamps.add(th.clamped.split(" outside")[0].split(" ")[0])
    cf_vac = m.eta_noz * th.cf_vac
    f_vac = 0.0 if ax.flameout else cf_vac * ax.pc * m.At
    f_amb = max(f_vac - m.pa * m.Ae, 0.0) if not ax.flameout else 0.0
    st = m.feed.state(y[N_BASE:], phase, t)
    dl = ax.delivery
    fl = getattr(dl, "flow", None)
    r = {"t_s": t, "thrust_amb_N": f_amb, "thrust_vac_N": f_vac, "pc_Pa": ax.pc, "p_tank_Pa": st.get("p_tank_Pa"),
         "T_tank_K": st.get("T_tank_K"), "quality": st.get("quality"), "mdot_ox_kg_s": ax.mdot_ox, "mdot_fuel_kg_s": ax.mdot_f,
         "of": ax.of, "regression_rate_m_s": ax.r, "port_diameter_m": 2.0 * y[0], "gox_kg_m2s": ax.gox,
         "cstar_m_s": ax.cstar, "Tc_K": th.Tc, "gamma": th.gamma, "cf_vac": cf_vac, "pe_Pa": th.pe_over_pc * ax.pc,
         "m_oxidizer_kg": st.get("m_oxidizer_kg"), "fuel_burned_kg": y[1], "oxidizer_delivered_kg": y[2],
         "nozzle_flow_kg": y[3], "injector_dp_Pa": (dl.p_up - ax.pc) if dl and dl.p_up else None,
         "injector_upstream_Pa": dl.p_up if dl and dl.p_up else None, "regime": getattr(dl, "regime", ""),
         "mdot_dyer_kg_s": fl.dyer if fl else None, "mdot_spi_kg_s": fl.spi if fl else None, "mdot_hem_kg_s": fl.hem if fl else None,
         "kappa": fl.kappa if fl else None, "backflow": ax.backflow, "flameout": ax.flameout, "grid_clamp": th.clamped,
         "liquid_mass_kg": st.get("liquid_mass_kg"), "p_bottle_Pa": st.get("p_bottle_Pa")}
    if "T_vapour_K" in st:
        r["T_vapour_K"] = st["T_vapour_K"]
    return r
