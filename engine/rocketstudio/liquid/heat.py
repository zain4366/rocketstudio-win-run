"""LIQ-08, LIQ-14: heat to the wall and a one-dimensional check of a regenerative jacket. Screening.

Hot side  D. R. Bartz's pipe-flow law in its enthalpy form, properties at Eckert's reference enthalpy (the form NASA TM-107318, Appendix D, tests against the RL10):
              q = (h / cp)_r (H_aw - H_w)      (h / cp)_r = 0.026 G^0.8 D^-0.2 mu_r^0.2 Pr_r^-0.6 (Tg / Tr)^0.8
              H_r = 0.5 (H_w + H_g) + 0.18 (H_0 - H_g)      H_aw = H_g + Pr_r^(1/3) (H_0 - H_g)
          The gas is in equilibrium at each temperature and pressure (CEA), without liquid or solid species; its Prandtl number is the frozen one.
Wall      conduction through its thickness, conductivity at its mean temperature.
Cold side V. Gnielinski, 1976, at the bulk temperature. Above the critical pressure it is corrected as E. A. Krasnoshchekov and V. S. Protopopov (High Temperature 4(3), 1966, 375-382) do,
              Nu = Nu_b (rho_w / rho_b)^0.3 (cp_mean / cp_b)^0.4
          and a liquid below it by Gnielinski's (Pr_b / Pr_w)^0.11. Ribs and tube walls are fins. A roughness that is given raises the heat transfer (R. H. Norris, 1970); one that is not,
          or the curvature of the throat, gets no credit: the wall comes out hotter, not cooler.
The coolant marches from its inlet with real-fluid properties, friction and its own acceleration. A coolant that boils is flagged, not modelled. No radiation, no axial conduction.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Mapping, Sequence

import numpy as np
from scipy.interpolate import CubicSpline

from .library import Fluid, LiquidError, wall_conductivity

LABEL = "screening"
BARTZ = 0.026
GAS_T_MIN = 250.0
VAPOUR_ONLY = ("H2O(L)", "H2O(cr)", "C(gr)")      # a hot wall sees gas: liquid water or soot in the film is not counted
PRESSURES = (1.0, 0.85, 0.72, 0.6, 0.5, 0.4, *(float(x) for x in np.geomspace(0.28, 3e-4, 9)))    # levels of the gas table over the chamber pressure: close together around the throat
DYNAMIC_SHARE = 0.05
ROUGHNESS = 1.5e-6                                # m, drawn tubing (Moody, 1944): friction of a passage whose roughness nobody gave


class HotGas:
    """The gas of one chamber: tables of enthalpy, entropy and transport over temperature and pressure, and its isentropic expansion by area ratio."""

    def __init__(self, propellants: Mapping[str, Any], of: float, pc: float, tc: float, cstar: float, cstar_efficiency: float = 1.0, returned: float = 0.0):
        from ..propellants import sources
        from ..thermo.api import ThermoError, equilibrium
        ex = sources.expand(propellants)
        rows = [(r[0], r[1] * w / sum(x[1] for x in ex[role]), r[2]) for role, w in (("fuel", 1.0 / (1.0 + of)), ("oxidizer", of / (1.0 + of))) for r in ex[role]]
        self.pc, self.cstar, self.returned = pc, cstar, returned
        self.t0 = cstar_efficiency ** 2 * tc      # c* goes with the root of the temperature: a chamber that delivers less is cooler
        self.T = np.concatenate([np.linspace(GAS_T_MIN, 1600.0, 28), np.linspace(1650.0, 1.05 * max(tc, 1700.0), 32)])
        self.lnp = np.log(np.array(PRESSURES[::-1]) * pc)
        keys = ("h", "s", "mu", "Pr_fr", "rho_T")
        tab = {k: np.full((len(self.lnp), len(self.T)), np.nan) for k in keys}
        try:
            for i, lp in enumerate(self.lnp):
                for j, T in enumerate(self.T):
                    try:
                        s = equilibrium("TP", rows, float(math.exp(lp)), float(T), omit=VAPOUR_ONLY).state
                    except ThermoError as exc:
                        if exc.code != "NOT_CONVERGED":
                            raise
                        continue
                    tab["h"][i, j], tab["s"][i, j], tab["mu"][i, j], tab["Pr_fr"][i, j], tab["rho_T"][i, j] = s.h, s.s, s.mu, s.Pr_fr, s.rho * T
        except ThermoError as exc:
            raise LiquidError("NO_GAS_PROPERTIES", "the hot gas has no viscosity and Prandtl number without NASA CEA: no heat flux", why=exc.message, fix="use propellants CEA knows", field="cooling") from None
        for k in keys:                            # a point CEA did not settle is read from its neighbours
            for i in range(len(self.lnp)):
                ok = np.isfinite(tab[k][i])
                if ok.sum() < 0.8 * len(self.T):
                    raise LiquidError("NO_GAS_PROPERTIES", "the hot gas has no viscosity and Prandtl number at these conditions: no heat flux", field="cooling")
                tab[k][i] = np.interp(self.T, self.T[ok], tab[k][i][ok])
        # over the pressure a spline: straight lines between the levels put a second narrowest place into the expansion
        self._tab = CubicSpline(self.lnp, np.stack([tab[k] for k in keys], axis=1), axis=0)
        self._keys = keys
        self._expand()

    def with_returned(self, returned: float) -> "HotGas":
        """The same gas with `returned` J/kg brought back by a regenerative jacket."""
        g = object.__new__(HotGas)
        g.__dict__.update(self.__dict__, returned=returned)
        g._expand()
        return g

    def with_cstar(self, cstar: float) -> "HotGas":
        """The same gas in a chamber whose flow is set by another c* (a fuel film takes part of it): only the mass flux changes."""
        g = object.__new__(HotGas)
        g.__dict__.update(self.__dict__, cstar=cstar)
        return g

    def _slice(self, p: float) -> dict[str, np.ndarray]:
        v = self._tab(min(max(math.log(p), self.lnp[0]), self.lnp[-1]))
        return {k: v[i] for i, k in enumerate(self._keys)}

    def _expand(self) -> None:
        m = np.concatenate([np.linspace(0.0, 1.6, 161), np.linspace(1.65, 7.0, 108)])
        p = self.pc * (1.0 + 0.1 * m * m) ** -6.0
        p = p[p >= self.pc * PRESSURES[-1]]
        top = self._slice(self.pc)
        # a jacket hands its heat back with the propellant it warmed: the gas starts richer by that much per kilogram
        self.h0 = float(np.interp(self.t0, self.T, top["h"])) + self.returned
        s0 = float(np.interp(self.h0, top["h"], top["s"]))
        T, h, rho = [], [], []
        for x in p:
            t = self._slice(float(x))
            tt = float(np.interp(s0, t["s"], self.T))
            T.append(tt)
            h.append(float(np.interp(tt, self.T, t["h"])))
            rho.append(float(np.interp(tt, self.T, t["rho_T"])) / tt)
        u = np.sqrt(np.maximum(2.0 * (self.h0 - np.array(h)), 0.0))
        g = np.array(rho) * u
        k = int(np.argmax(g))
        gmax = float(g[k])
        if 0 < k < len(g) - 1:                    # the peak of a parabola through the three highest points
            a, b, c = g[k - 1], g[k], g[k + 1]
            gmax = float(b - 0.125 * (c - a) ** 2 / (a - 2.0 * b + c))
        eps = np.maximum(gmax / np.maximum(g, 1e-9 * gmax), 1.0)
        # signed root of (area ratio - 1): smooth through the throat
        z = np.sqrt(eps - 1.0) * np.where(np.arange(len(g)) < k, -1.0, 1.0)
        order = np.argsort(z)
        self._z, self._lp, self._t, self._h = z[order], np.log(p)[order], np.array(T)[order], np.array(h)[order]

    def at(self, area_ratio: float, supersonic: bool) -> dict[str, float]:
        """Static state of the core where the passage is `area_ratio` times the throat."""
        z = math.sqrt(max(area_ratio - 1.0, 0.0)) * (1.0 if supersonic else -1.0)
        p = math.exp(float(np.interp(z, self._z, self._lp)))
        return {"p_Pa": p, "T_K": float(np.interp(z, self._z, self._t)), "h": float(np.interp(z, self._z, self._h)), "G": self.pc / self.cstar / area_ratio, "table": self._slice(p)}

    def flux(self, core: Mapping[str, Any], d: float, Tw: float, eta: float = 0.0, h_film: float = 0.0) -> tuple[float, float, float]:
        """Heat flux at a wall of temperature Tw, the adiabatic-wall enthalpy, and (h / cp). `eta`, `h_film`: LIQ-15, a film of this effectiveness and enthalpy."""
        t = core["table"]
        hw, hg, over = self.enthalpy(core, Tw), core["h"], self.h0 - core["h"]
        hr = 0.5 * (hw + hg) + 0.18 * over
        Tr = float(np.interp(hr, t["h"], self.T))
        mu, pr = float(np.interp(Tr, self.T, t["mu"])), float(np.interp(Tr, self.T, t["Pr_fr"]))
        g = BARTZ * core["G"] ** 0.8 * d ** -0.2 * mu ** 0.2 * pr ** -0.6 * (core["T_K"] / Tr) ** 0.8
        haw = hg + pr ** (1.0 / 3.0) * over
        if eta > 0:
            haw -= eta * (self.h0 - h_film)
        return g * (haw - hw), haw, g

    def enthalpy(self, core: Mapping[str, Any], Tw: float) -> float:
        h = core["table"]["h"]
        if Tw >= self.T[0]:
            return float(np.interp(Tw, self.T, h))
        return float(h[0] + (h[1] - h[0]) / (self.T[1] - self.T[0]) * (Tw - self.T[0]))

    def wall_T(self, core: Mapping[str, Any], h: float) -> float:
        t = core["table"]["h"]
        if h < t[0]:
            return max(float(self.T[0] + (h - t[0]) * (self.T[1] - self.T[0]) / (t[1] - t[0])), 1.0)
        return float(np.interp(h, t, self.T))


def nusselt(re: float, pr: float) -> float:
    """Gnielinski, 1976, for 3000 < Re < 5e6; laminar 4.36 below 2300, a straight line between."""
    def turbulent(r: float) -> float:
        f = (0.79 * math.log(r) - 1.64) ** -2 / 8.0
        return f * (r - 1000.0) * pr / (1.0 + 12.7 * math.sqrt(f) * (pr ** (2.0 / 3.0) - 1.0))
    if re >= 4000.0:
        return turbulent(re)
    if re <= 2300.0:
        return 4.36
    return 4.36 + (turbulent(4000.0) - 4.36) * (re - 2300.0) / 1700.0


def rough_gain(re: float, pr: float, rel_roughness: float) -> float:
    """R. H. Norris, 1970: a rough wall raises the heat transfer by (f / f_smooth)^(0.68 Pr^0.215), up to f = 4 f_smooth."""
    if re < 4000.0 or rel_roughness <= 0:
        return 1.0
    ratio = min(max(friction(re, rel_roughness) / friction(re, 0.0), 1.0), 4.0)
    return ratio ** min(0.68 * pr ** 0.215, 1.0)


def friction(re: float, rel_roughness: float) -> float:
    """Darcy friction factor: laminar, else Haaland's form of Colebrook's equation."""
    if re < 2300.0:
        return 64.0 / max(re, 1.0)
    return (-1.8 * math.log10((rel_roughness / 3.7) ** 1.11 + 6.9 / re)) ** -2


class Coolant:
    """The coolant's side of one wall station: Gnielinski's Nusselt number at the bulk temperature, corrected for the wall's temperature. Above the critical pressure by the ratio of the
    densities and of the heat capacities (Krasnoshchekov and Protopopov); a liquid below it by Gnielinski's own ratio of the Prandtl numbers."""

    def __init__(self, fluid: Fluid, roughness: float | None = None):
        self.f, self.roughness = fluid, roughness or 0.0
        self.boiled = self.hot = False

    def h(self, bulk: Any, Twc: float, G: float, d: float) -> tuple[float, float]:
        re, pr = G * d / bulk.mu, bulk.cp * bulk.mu / bulk.k
        nu = nusselt(re, pr) * rough_gain(re, pr, self.roughness / d)
        T = min(Twc, self.f.T_max)
        if abs(T - bulk.T) > 0.5 and re > 2300.0:
            sat = self.f.T_sat(bulk.p) if bulk.p < self.f.p_crit else None
            if sat is not None and bulk.T < sat:
                w = self.f.tp(min(T, sat - 0.05), bulk.p, transport=True)      # still judged as a liquid; the result says that it would boil
                nu *= (pr / (w.cp * w.mu / w.k)) ** 0.11
            else:
                w = self.f.tp(T, bulk.p)
                nu *= (w.rho / bulk.rho) ** 0.3 * ((w.h - bulk.h) / (T - bulk.T) / bulk.cp) ** 0.4
        return nu * bulk.k / d, re


def station(gas: HotGas, core: Mapping[str, Any], d_hot: float, cool: Coolant, bulk: Any, geom: Mapping[str, float], wall: Mapping[str, Any], thickness: float, eta: float = 0.0, h_film: float = 0.0,
            guess: float | None = None) -> dict[str, float]:
    """The wall temperature at which the gas gives what wall and coolant take. geom: G, d (coolant's mass flux and hydraulic diameter), hot_width, base_width, fin_height, fin_thickness of one passage."""
    def cold(Twg: float) -> tuple[float, float, float, float, float, float]:
        q, haw, _ = gas.flux(core, d_hot, Twg, eta, h_film)
        k = wall_conductivity(wall, Twg)
        k = wall_conductivity(wall, Twg - 0.5 * q * thickness / k)
        Twc = Twg - q * thickness / k
        hc, re = cool.h(bulk, min(max(Twc, coldest), hottest), geom["G"], geom["d"])   # a trial wall colder than the coolant has no film of its own
        width = geom["base_width"]
        if geom["fin_height"] > 0:
            m = math.sqrt(2.0 * hc / (wall_conductivity(wall, Twc) * geom["fin_thickness"]))
            width += 2.0 * math.tanh(m * geom["fin_height"]) / m
        return q - hc * (Twc - bulk.T) * width / geom["hot_width"], q, Twc, hc, re, haw
    haw = gas.flux(core, d_hot, bulk.T, eta, h_film)[1]
    coldest, hottest = sorted((bulk.T, gas.wall_T(core, haw)))
    a, b = coldest, hottest
    fa, fb = cold(a)[0], cold(b)[0]
    if fa * fb > 0:                               # both ends the same way: gas and coolant are as warm as each other
        x = a if abs(fa) < abs(fb) else b
        out = cold(x)
    else:
        x = guess if guess is not None and a < guess < b else 0.5 * (a + b)
        side = 0
        for _ in range(60):                       # false position (Illinois)
            out = cold(x)
            fx = out[0]
            if abs(fx) <= 1e-7 * max(abs(out[1]), 1.0) or b - a < 1e-7 * b:
                break
            if fx * fb > 0:
                b, fb = x, fx
                if side == 1:
                    fa *= 0.5
                side = 1
            else:
                a, fa = x, fx
                if side == -1:
                    fb *= 0.5
                side = -1
            x = (a * fb - b * fa) / (fb - fa)
    _, q, Twc, hc, re, haw = out
    if bulk.p < cool.f.p_crit:
        sat = cool.f.T_sat(bulk.p)
        cool.boiled = cool.boiled or bulk.T < sat < Twc
    cool.hot = cool.hot or 0.5 * (Twc + bulk.T) > cool.f.T_max
    return {"q_W_m2": q, "wall_hot_K": x, "wall_cold_K": Twc, "adiabatic_wall_K": gas.wall_T(core, haw), "h_coolant_W_m2K": hc, "reynolds": re}


def march(gas: HotGas, path: Sequence[Mapping[str, float]], fluid: Fluid, mdot: float, h_in: float, p_in: float, wall: Mapping[str, Any], thickness: float, throat_area: float, roughness: float | None = None,
          film: Callable[[float], tuple[float, float]] | None = None, cool: Coolant | None = None) -> dict[str, Any]:
    """Follow the coolant through a row of passages. `path`: stations in the order of the flow with x, r (hot wall), n, area, d, hot_width, base_width, fin_height, fin_thickness (per passage); `h_in`: total enthalpy."""
    cool = cool or Coolant(fluid, roughness)
    h0, p = h_in, p_in
    first = fluid.hp(h0, p)
    rho = first.rho
    liquid = p < fluid.p_crit and first.T < fluid.T_sat(p)
    rows, heat, guess = [], 0.0, None
    v = 0.0
    for a, b in zip(path, path[1:]):
        g = {k: 0.5 * (a[k] + b[k]) for k in ("x", "r", "n", "area", "d", "hot_width", "base_width", "fin_height", "fin_thickness")}
        ds = math.hypot(b["x"] - a["x"], b["r"] - a["r"])
        G = mdot / (g["n"] * g["area"])
        g["G"] = G
        rg = 0.5 * (a.get("gas_r", a["r"]) + b.get("gas_r", b["r"]))      # where an insert narrows the passage of the gas
        core = gas.at(math.pi * rg * rg / throat_area, g["x"] > 0)
        eta, h_film_T = film(g["x"]) if film else (0.0, 0.0)
        h_film = gas.enthalpy(core, h_film_T) if eta > 0 else 0.0
        area = g["n"] * g["hot_width"] * ds
        q_half, hs, dp = 0.0, h0, 0.0
        for it in range(2):                       # the middle of the cell, with half of its own heat and pressure drop
            v = G / rho
            hs = h0 + 0.5 * q_half / mdot - 0.5 * v * v
            pm = p - 0.5 * dp
            if pm <= 0.05 * p_in:
                raise LiquidError("JACKET_CHOKED", "the coolant loses all its pressure in the jacket", why=f"at x = {g['x'] * 1e3:.0f} mm it runs at {v:.0f} m/s", fix="use taller or wider passages, or a smaller cooled length", field="cooling.regenerative")
            if liquid and hs >= fluid.h_boil(pm):
                raise LiquidError("COOLANT_BOILS", f"{fluid.name} starts to boil in the jacket at x = {g['x'] * 1e3:.0f} mm", why=f"it takes up {(hs - h_in) / 1e3:.4g} kJ/kg until there and runs at {pm / 1e5:.4g} bar, below its critical pressure of {fluid.p_crit / 1e5:.4g} bar",
                                  fix="a higher chamber pressure, more coolant, a shorter cooled part (smaller area ratio), a shorter chamber or a fuel film", field="cooling.regenerative")
            if not liquid and pm < fluid.p_crit and fluid.h_boil(pm) < hs < fluid.h_dew(pm):
                raise LiquidError("COOLANT_TWO_PHASE", f"{fluid.name} falls below its critical pressure in the jacket and turns into a mixture of liquid and vapour", why=f"at x = {g['x'] * 1e3:.0f} mm it runs at {pm / 1e5:.4g} bar", fix="a higher chamber pressure, or taller or wider passages", field="cooling.regenerative")
            bulk = fluid.hp(hs, pm, transport=True)
            rho = bulk.rho
            v = G / rho
            s = station(gas, core, 2.0 * rg, cool, bulk, g, wall, thickness, eta, h_film, guess)
            guess = s["wall_hot_K"]
            q_half = s["q_W_m2"] * area
            re = G * g["d"] / bulk.mu
            fric = friction(re, (roughness or ROUGHNESS) / g["d"]) * ds / g["d"] * 0.5 * rho * v * v
            end = fluid.hp(h0 + q_half / mdot - 0.5 * v * v, max(p - fric, 0.05 * p_in))
            Gb = mdot / (b["n"] * b["area"])
            Ga = mdot / (a["n"] * a["area"])
            start_rho = rows[-1]["_rho_end"] if rows else fluid.hp(h0 - 0.5 * v * v, p).rho
            dp = fric + 0.5 * (Ga + Gb) * (Gb / end.rho - Ga / start_rho)
        h0, p, heat = h0 + q_half / mdot, p - dp, heat + q_half
        rows.append({"x_m": g["x"], "r_m": g["r"], "area_ratio": math.pi * rg * rg / throat_area, "gas_T_K": core["T_K"], "gas_p_Pa": core["p_Pa"], **s, "coolant_K": bulk.T, "coolant_Pa": pm, "coolant_velocity_m_s": v, "coolant_density_kg_m3": rho, "area_m2": area,
                     "film_effectiveness": eta, "_rho_end": end.rho})
        rho = end.rho
    for r in rows:
        del r["_rho_end"]
    out = fluid.hp(h0 - 0.5 * v * v, p)
    return {"rows": rows, "outlet": {"T_K": out.T, "p_Pa": p, "rho_kg_m3": out.rho, "h0_J_kg": h0, "cp_J_kgK": out.cp}, "heat_from_flux_W": sum(r["q_W_m2"] * r["area_m2"] for r in rows), "heat_into_coolant_W": mdot * (h0 - h_in),
            "pressure_drop_Pa": p_in - p, "returned_J_kg": gas.returned, "boiling": cool.boiled, "outside_properties": cool.hot}


# ----------------------------------------------------------------------------- the jacket of an ordinary chamber

def channel(width: float, height: float, rib: float) -> dict[str, float]:
    """One milled channel: the rib between two channels is a fin heated at its root."""
    return {"area": width * height, "d": 2.0 * width * height / (width + height), "hot_width": width + rib, "base_width": width, "fin_height": height, "fin_thickness": rib}


def crowded(s: np.ndarray, throat: float, scale: float, start: float, end: float, stations: int) -> np.ndarray:
    """Stations along a wall of length s from `start` to `end`: four times as close at the throat, where the flux peaks, as far from it."""
    weight = 1.0 / (1.0 + ((s - throat) / scale) ** 2) * 3.0 + 1.0
    w = np.concatenate([[0.0], np.cumsum(0.5 * (weight[1:] + weight[:-1]) * np.diff(s))])
    return np.interp(np.linspace(np.interp(start, s, w), np.interp(end, s, w), stations + 1), w, s)


def channel_path(contour: Mapping[str, Sequence[float]], spec: Mapping[str, Any], x_from: float, x_to: float, wall: float, stations: int) -> list[dict[str, float]]:
    """Channels of one rib thickness along the wall; their width follows the circumference, their height is given at the injector, the throat and the nozzle end."""
    xs, rs = np.asarray(contour["x_m"]), np.asarray(contour["r_m"])
    fine = np.linspace(xs[0], xs[-1], 4001)
    rf = np.interp(fine, xs, rs)
    s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(fine), np.diff(rf)))])
    at = crowded(s, float(np.interp(0.0, fine, s)), float(rf.min()), float(np.interp(x_from, fine, s)), float(np.interp(x_to, fine, s)), int(stations))
    out = []
    ht = float(spec["height_m"])
    hi, he = float(spec.get("height_injector_m") or ht), float(spec.get("height_nozzle_m") or ht)
    lo, hi_x = min(x_from, x_to), max(x_from, x_to)
    for v in at:
        x = float(np.interp(v, s, fine))
        r = float(np.interp(x, fine, rf))
        pitch = 2.0 * math.pi * (r + wall) / spec["channels"]
        width = pitch - spec["rib_m"]
        if width <= 0.1e-3:
            raise LiquidError("CHANNELS_DO_NOT_FIT", f"{spec['channels']} channels with ribs of {spec['rib_m'] * 1e3:g} mm do not fit around a radius of {r * 1e3:.4g} mm", fix="fewer channels or thinner ribs", field="cooling.regenerative.channels")
        height = float(np.interp(x, [min(lo, -1e-9), 0.0, max(hi_x, 1e-9)], [hi, ht, he]))
        c = channel(width, height, spec["rib_m"])
        c["hot_width"] = 2.0 * math.pi * r / spec["channels"]
        out.append({"x": x, "r": r, "n": float(spec["channels"]), **c})
    return out


def channel_defaults(dt: float, spec: Mapping[str, Any] | None, wall: float, coolant: Fluid | None = None, mdot: float | None = None, T_in: float | None = None, p: float | None = None) -> dict[str, Any]:
    """A starting point for a milled liner, not a design: ribs as wide as the channels at the throat (a hundredth of its diameter, 1 mm at least), and so high that the warmed coolant's dynamic pressure there
    is a twentieth of its pressure (at most eight times as high as wide)."""
    s = dict(spec or {})
    s["rib_m"] = float(s.get("rib_m") or max(1.0e-3, 0.01 * dt))
    around = math.pi * (dt + 2.0 * wall)
    s["channels"] = int(s.get("channels") or max(8, round(around / (2.0 * s["rib_m"]))))
    if not s.get("height_m"):
        width = max(around / s["channels"] - s["rib_m"], 0.1e-3)
        s["height_from"] = "own starting value"
        area = mdot / math.sqrt(2.0 * DYNAMIC_SHARE * p * coolant.tp(T_in + 50.0, max(p, 1.2 * coolant.p_crit)).rho)
        s["height_m"] = min(max(area / (s["channels"] * width), 0.5e-3), 8.0 * width)
    s["height_m"] = float(s["height_m"])
    return s


def regenerative(gas: HotGas, contour: Mapping[str, Sequence[float]], throat_area: float, wall: Mapping[str, Any], coolant: Fluid, mdot: float, T_in: float, mdot_gas: float, *, p_out: float | None = None, p_in: float | None = None,
                 spec: Mapping[str, Any] | None = None, stations: int = 100, film: Callable[[float], tuple[float, float]] | None = None, p_start: float | None = None) -> dict[str, Any]:
    """LIQ-14: the jacket of a chamber. Give the pressure it must leave behind (`p_out`, the injector's) or the one it starts with. `p_start`: a first guess of the inlet pressure."""
    dt = math.sqrt(4.0 * throat_area / math.pi)
    t = float((spec or {}).get("wall_m") or 1.0e-3)
    s = channel_defaults(dt, spec, t, coolant, mdot, T_in, p_out or p_in)
    xs, rs = np.asarray(contour["x_m"]), np.asarray(contour["r_m"])
    eps_end = (rs[-1] / (0.5 * dt)) ** 2
    to = min(float(s.get("to_area_ratio") or min(eps_end, 8.0)), eps_end)
    down = xs >= 0
    x_end = float(np.interp(0.5 * dt * math.sqrt(to), rs[down], xs[down]))
    ends = (x_end, float(xs[0])) if (s.get("direction") or "counterflow") == "counterflow" else (float(xs[0]), x_end)
    path = channel_path(contour, s, *ends, t, stations)
    rough = float(s["roughness_m"]) if s.get("roughness_m") else None

    def run(p: float) -> dict[str, Any]:
        first = coolant.tp(T_in, p)
        v = mdot / (path[0]["n"] * path[0]["area"]) / first.rho
        return march(gas, path, coolant, mdot, first.h + 0.5 * v * v, p, wall, t, throat_area, rough, film)
    p, r, last = p_in or p_start or 1.3 * p_out, None, None
    for _ in range(40):                           # the inlet pressure that leaves p_out behind, and the heat the coolant brings back to the chamber
        try:
            r = run(p)
        except LiquidError as exc:                # too low a trial pressure: a jacket that leaves p_out behind may be neither choked nor below the critical pressure
            retry = exc.code in ("JACKET_CHOKED", "FLUID_STATE") or exc.code == "COOLANT_TWO_PHASE" and p_out is not None and p_out >= coolant.p_crit
            if not retry or p_in is not None or p > 20.0 * p_out:
                raise
            p, last = 1.5 * p, None
            continue
        back = r["heat_into_coolant_W"] / mdot_gas
        miss = 0.0 if p_in is not None else r["outlet"]["p_Pa"] - p_out
        if abs(miss) <= 1e-7 * p and abs(back - gas.returned) <= 1e-6 * back:
            break
        slope = 1.0 + r["pressure_drop_Pa"] / p if last is None or p == last[0] else (miss - last[1]) / (p - last[0])
        last = (p, miss)
        p = max(p - miss / min(max(slope, 0.8), 4.0), 0.5 * (p + p_out) if p_out else 0.0)
        gas = gas.with_returned(back)
    else:
        raise LiquidError("JACKET_NOT_SETTLED", "no inlet pressure of the jacket was found that leaves the wanted pressure behind", fix="use taller or wider passages", field="cooling.regenerative")
    rows = r["rows"]
    hot = max(rows, key=lambda x: x["wall_hot_K"])
    peak = max(rows, key=lambda x: x["q_W_m2"])
    warnings = []
    if hot["wall_hot_K"] > wall["service_K"]:
        warnings.append(f"The wall reaches {hot['wall_hot_K']:.0f} K at x = {hot['x_m'] * 1e3:.0f} mm; {wall.get('name') or wall['id']} is good to {wall['service_K']:.0f} K.")
    if r["boiling"]:
        warnings.append("The coolant is below its critical pressure and its wall is above the boiling point: boiling is not modelled, the real wall may be much hotter or cooler.")
    if r["outside_properties"]:
        warnings.append("The coolant's film is hotter than its property data: the numbers there are an extrapolation.")
    return {**r, "inlet": {"T_K": T_in, "p_Pa": p}, "coolant_rise_K": r["outlet"]["T_K"] - T_in, "wall_max_K": hot["wall_hot_K"], "wall_max_x_m": hot["x_m"], "flux_max_W_m2": peak["q_W_m2"], "flux_max_x_m": peak["x_m"], "geometry": {**s, "wall_m": t, "width_throat_m": min(c["base_width"] for c in path),
            "x_from_m": ends[0], "x_to_m": ends[1], "to_area_ratio": to}, "material": wall["id"], "service_K": wall["service_K"], "stations": stations, "warnings": warnings, "label": LABEL}


def bartz(gas: HotGas, contour: Mapping[str, Sequence[float]], throat_area: float, wall_T: float, film: Callable[[float], tuple[float, float]] | None = None, stations: int = 120) -> dict[str, Any]:
    """LIQ-08: heat flux along the contour into a wall held at one temperature."""
    xs, rs = np.asarray(contour["x_m"]), np.asarray(contour["r_m"])
    grid = np.unique(np.concatenate([np.linspace(xs[0], xs[-1], stations), [0.0]]))
    rows = []
    for x in grid:
        r = float(np.interp(x, xs, rs))
        core = gas.at(math.pi * r * r / throat_area, x > 0)
        eta, T_film = film(float(x)) if film else (0.0, 0.0)
        q, haw, g = gas.flux(core, 2.0 * r, wall_T, eta, gas.enthalpy(core, T_film) if eta > 0 else 0.0)
        rows.append({"x_m": float(x), "r_m": r, "q_W_m2": q, "adiabatic_wall_K": gas.wall_T(core, haw), "gas_T_K": core["T_K"], "gas_p_Pa": core["p_Pa"], "film_effectiveness": eta})
    load = 0.0
    for a, b in zip(rows, rows[1:]):
        load += 0.5 * (a["q_W_m2"] + b["q_W_m2"]) * math.pi * (a["r_m"] + b["r_m"]) * math.hypot(b["x_m"] - a["x_m"], b["r_m"] - a["r_m"])
    peak = max(rows, key=lambda r: r["q_W_m2"])
    return {"wall_K": wall_T, "rows": rows, "flux_max_W_m2": peak["q_W_m2"], "flux_max_x_m": peak["x_m"], "heat_load_W": load, "label": LABEL}


# ----------------------------------------------------------------------------- a jacket of brazed tubes (validation: RL10A-3-3A)

def tube(width: float, height: float, wall: float, exposed: float = 1.0) -> dict[str, float]:
    """One tube of a tube-wall chamber: a passage with two half-round ends. `exposed`: the crown the gas sees over the tube's width. Neighbours share their side walls, which act as fins. `height`: of the passage."""
    w = width - 2.0 * wall
    h = max(height, w)
    area = w * (h - w) + 0.25 * math.pi * w * w
    wet = 2.0 * (h - w) + math.pi * w
    base = min(exposed * w, wet)
    return {"area": area, "d": 4.0 * area / wet, "hot_width": exposed * width, "base_width": base, "fin_height": 0.5 * (wet - base), "fin_thickness": 2.0 * wall}


def tube_path(profile: Sequence[Sequence[float]], wall: float, count: Callable[[float], float], tubes: int, reverse: bool, stations: int, exposed: float = 1.0, height_factor: float = 1.0) -> list[dict[str, float]]:
    """`profile`: rows of x, inner and outer radius of the tubes, m. `count(x)`: tubes that share the circumference at x; the hot wall is the inner radius."""
    x, ri, ro = (np.array([r[i] for r in profile]) for i in range(3))
    fine = np.linspace(x[0], x[-1], 4001)
    grid = crowded(fine, 0.0, float(ri.min()), float(x[0]), float(x[-1]), stations)
    out = []
    for v in (grid[::-1] if reverse else grid):
        r = float(np.interp(v, x, ri))
        out.append({"x": float(v), "r": r, "n": float(tubes), **tube(2.0 * math.pi * r / count(float(v)), height_factor * (float(np.interp(v, x, ro)) - r - 2.0 * wall), wall, exposed)})
    return out


def tube_totals(paths: Sequence[Sequence[Mapping[str, float]]]) -> tuple[float, float]:
    """Hot surface and coolant volume of rows of tubes."""
    area = volume = 0.0
    for path in paths:
        for a, b in zip(path, path[1:]):
            ds = math.hypot(b["x"] - a["x"], b["r"] - a["r"]) * a["n"]
            area += 0.5 * (a["hot_width"] + b["hot_width"]) * ds
            volume += 0.5 * (a["area"] + b["area"]) * ds
    return area, volume
