"""The emptying N2O tank with liquid and vapour apart (HYB-02; ADR-037 decisions 18 to 20).

The equilibrium tank keeps liquid and vapour at one temperature, so the liquid boils as fast as the pressure asks. In a real tank evaporation takes time: the pressure first falls below the
liquid's vapour pressure, and the liquid stays warmer than the vapour. This feed follows that after Zilliac and Karabeyoglu (AIAA 2005-3549) as Zimmerman, Waxman, Cantwell and Zilliac write it
down (AIAA 2013-4045, eqs. 24 to 29, table 1):

    liquid and vapour     a mass and an energy each, one pressure, the vapour's from the real-gas equation of state at its own temperature
    their surface         at the saturation temperature of the tank pressure, without mass
    heat to the surface   natural convection, Nu = 0.15 Ra^(1/3), for the liquid multiplied by EVAPORATION_FACTOR
    evaporation           what of that heat the vapour does not take, over the enthalpy it costs
    condensation          vapour below its own saturation temperature gives the excess back as liquid
    tank wall             two parts, beside the liquid and beside the vapour, Nu = 0.021 Ra^(2/5); the part the liquid leaves joins the vapour's

EVAPORATION_FACTOR stands for boiling, waves and bubbles, which the correlation leaves out. It is empirical: the 2013 paper gives one value for each of six tests (240, 340, 530, 750, 1000 and
1300). We take the mean of five of them and leave out the sixth, 1300, because it was found on the very test our check compares with (V-HYB-05). Nothing here is fitted to that test.

After the liquid the tank holds one body of vapour (with mist where it is wet) and the wall, and the vapour flows with a discharge coefficient of its own (`cd_vapour`). A coefficient measured on
flashing liquid holds the flashing in it. For a gas through a square-edged hole Perry's Chemical Engineers' Handbook gives about 0.75 at the critical pressure ratio, rising to about 0.84 far
below it (J. A. Perry, Trans. ASME 71, 1949, p. 757).

State: [liquid kg, liquid J, vapour kg, vapour J, wall beside the liquid J, wall beside the vapour J]. Every exchange leaves one entry and enters another, so mass and energy are kept to the
rounding of the integrator. Left out: bubbles and the liquid they lift, heat from outside the wall, conduction along the wall, the tank's end caps.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from . import injector, n2o
from .feeds import BlowdownFeed, Delivery, FeedError, R_UNIVERSAL

MODEL = "liquid_vapour_apart"
G = 9.80665
EVAPORATION_FACTORS = {"Van Pelt": 2.4e2, "Prince, ground": 5.3e2, "Prince, flight": 1.0e3, "Zimmerman, slow": 3.4e2, "Zimmerman, fast": 7.5e2}   # AIAA 2013-4045, table 4, without the test of V-HYB-05
EVAPORATION_FACTOR = sum(EVAPORATION_FACTORS.values()) / len(EVAPORATION_FACTORS)
SURFACE_C, SURFACE_N = 0.15, 1.0 / 3.0          # AIAA 2013-4045, table 1: liquid to surface, surface to vapour
WALL_C, WALL_N = 0.021, 0.4                     # the same table: liquid and vapour to the wall
CD_VAPOUR = 0.84                                # Perry 1949
RUNOUT = 2e-3                                   # of the load: the last film counts as vapour
CONDENSE_S = 0.01                               # the time in which vapour colder than its saturation gives the excess back; the pressure does not depend on it (verify_T32a T2 halves the step)
FASTEST = 250.0                                 # 1/s: the last film cannot follow the surface faster than this, or the step would have to shrink with it


# ------------------------------------------------------------------------------- transport properties (CoolProp has none for N2O)

def liquid_viscosity(T: float) -> float:
    """Pa s. Perry's Chemical Engineers' Handbook, 8th ed., table 2-313 (210 to 283 K; carried on above)."""
    return math.exp(19.329 - 381.68 / T - 4.8618 * math.log(T))


def liquid_conductivity(T: float) -> float:
    """W/(m K). ESDU 91022 (up to 10 degC; held there above, where the formula turns)."""
    x = 1.0 - min(T, 283.15) / n2o.T_CRIT
    return 0.07235 * (1.0 + 1.5 * x ** (1.0 / 3.0) - 3.5 * x ** (2.0 / 3.0) + 4.5 * x)


def vapour_viscosity(T: float) -> float:
    """Pa s, thin gas. Perry's, table 2-312."""
    return 2.115e-6 * T ** 0.4642 / (1.0 + 305.7 / T)


def vapour_conductivity(T: float) -> float:
    """W/(m K), thin gas. Perry's, table 2-314."""
    return 0.001096 * T ** 0.667 / (1.0 + 540.0 / T)


class _Liquid:
    """Saturated liquid on a 0.25 K grid: what the convection needs (built once, 130 KB)."""
    _one: "_Liquid | None" = None

    def __init__(self):
        CP = n2o.coolprop()
        st = CP.AbstractState("HEOS", n2o.FLUID)
        self.t0, self.dt = n2o.T_MIN, 0.25
        self.rows = []
        for i in range(int((n2o.T_MAX - n2o.T_MIN) / self.dt) + 1):
            T = self.t0 + i * self.dt
            st.update(CP.QT_INPUTS, 0.0, T)
            rho, cp = st.rhomass(), st.first_saturation_deriv(CP.iHmass, CP.iT)
            beta = -st.first_partial_deriv(CP.iDmass, CP.iT, CP.iP) / rho
            mu, k = liquid_viscosity(T), liquid_conductivity(T)
            buoy = G * beta * rho * rho * st.cpmass() / (mu * k)            # Ra / (dT L^3)
            self.rows.append((SURFACE_C * k * buoy ** SURFACE_N, WALL_C * k * buoy ** WALL_N, cp))

    @classmethod
    def at(cls, T: float) -> tuple[float, float, float]:
        """(surface coefficient / dT^(1/3), wall coefficient / (dT^0.4 L^0.2), heat capacity along saturation)"""
        if cls._one is None:
            cls._one = cls()
        s = cls._one
        x = min(max((T - s.t0) / s.dt, 0.0), len(s.rows) - 1.000001)
        i = int(x)
        a, b, w = s.rows[i], s.rows[i + 1], x - i
        return a[0] + w * (b[0] - a[0]), a[1] + w * (b[1] - a[1]), a[2] + w * (b[2] - a[2])


class _Gas:
    """The vapour at a density and an energy, also where it is colder than its saturation (the equation of state carried on)."""

    def __init__(self):
        CP = n2o.coolprop()
        self.CP = CP
        self.st = CP.AbstractState("HEOS", n2o.FLUID)
        self.st.specify_phase(CP.iphase_gas)
        self.T = None

    def at(self, rho: float, u: float, guess: float) -> Any:
        st, CP = self.st, self.CP
        T = self.T or guess
        if not rho > 0.0:
            raise FeedError("TANK_STATE", "the tank has no room left for vapour", fix="load less N2O, use a bigger tank or a smaller step", field="feed.tank")
        for _ in range(40):
            st.update(CP.DmassT_INPUTS, rho, T)
            d = (u - st.umass()) / st.cvmass()
            T += min(max(d, -15.0), 15.0)
            if abs(d) < 1e-9:
                break
        if not 120.0 < T < 1200.0:
            raise FeedError("TANK_STATE", f"the vapour left the range of the properties ({T:.0f} K)", field="feed.tank")
        st.update(CP.DmassT_INPUTS, rho, T)
        self.T = T
        return st


class ApartFeed(BlowdownFeed):
    """Liquid and vapour of one N2O tank with temperatures of their own."""
    model_name = MODEL

    def __init__(self, d: Mapping[str, Any]):
        super().__init__(d)
        tk, inj = d["tank"], d["injector"]
        if not tk.get("inner_diameter_m"):
            raise FeedError("TANK_DIAMETER", "liquid and vapour apart need the tank's inner diameter: the liquid's surface sets how fast it evaporates",
                            fix="give tank.inner_diameter_m, or choose the equilibrium tank", field="feed.tank.inner_diameter_m")
        self.D = float(tk["inner_diameter_m"])
        self.A = math.pi * self.D ** 2 / 4.0
        self.height = self.V / self.A
        self.factor = EVAPORATION_FACTOR
        self.cd_vapour = float(inj.get("cd_vapour") or CD_VAPOUR)
        s = n2o.sat(self.T0)
        self.ml0, self.mv0 = self.m0 * (1.0 - self.x0), self.m0 * self.x0
        f = self.ml0 / s.rho_l / self.V
        self.y0 = [self.ml0, self.ml0 * s.u_l, self.mv0, self.mv0 * s.u_v, self.C_wall * f * self.T0, self.C_wall * (1.0 - f) * self.T0]
        self.gas = _Gas()
        self._Tl = self.T0
        self._seen: dict = {}

    def init(self) -> list[float]:
        return list(self.y0)

    # --------------------------------------------------------------------------- the two bodies
    def _liquid_T(self, u: float) -> float:
        """Temperature of liquid of this energy (the saturated liquid's; the few bar it is above its vapour pressure or below do not show)."""
        t = n2o.table()
        T = self._Tl
        for _ in range(30):
            a, b = t.sat(T), t.sat(min(T + 0.02, t.t_max))
            c = (b.u_l - a.u_l) / 0.02 if T + 0.02 <= t.t_max else 3000.0
            d = (u - a.u_l) / c
            T = min(max(T + min(max(d, -5.0), 5.0), t.t_min), t.t_max - 0.02)
            if abs(d) < 1e-10:
                break
        self._Tl = T
        return T

    def both(self, y: list[float]) -> dict[str, Any]:
        """What the tank holds while there is liquid: temperatures, pressure and the heat and mass on their way."""
        key = tuple(y)
        if self._seen.get("key") == key:
            return self._seen
        ml = max(y[0], 0.25 * RUNOUT * self.m0)                     # a stage past the run-out is thrown away; it only has to be finite
        Tl = self._liquid_T(y[1] / ml) if y[0] > 0.25 * RUNOUT * self.m0 else self._Tl
        t = n2o.table()
        sl, sm, sp = t.sat(Tl), t.sat(Tl - 0.01), t.sat(Tl + 0.01)
        Vl = ml / sl.rho_l
        Vv = self.V - Vl
        g = self.gas.at(y[2] / Vv, y[3] / y[2], Tl)
        p, Tv = g.p(), g.T()
        pmin, pmax = t.p_sat(t.t_min), t.p_sat(t.t_max)
        ss = t.sat(t.T_sat(min(max(p, pmin), pmax)))                # the surface
        # heat from the liquid to the surface and from the surface to the vapour
        hs, hw, _ = _Liquid.at(0.5 * (Tl + ss.T))
        dT = Tl - ss.T
        K = hs * abs(dT) ** SURFACE_N * self.A * (self.factor if dT > 0 else 1.0)
        cu = (sp.u_l - sm.u_l) / 0.02
        K = K / (1.0 + K / (FASTEST * ml * cu))
        q_surface = K * dT
        cp, beta = g.cpmass(), max(g.isobaric_expansion_coefficient(), 0.0)
        mu, k = vapour_viscosity(Tv), vapour_conductivity(Tv)
        buoy = G * beta * (y[2] / Vv) ** 2 * cp / (mu * k)
        q_vapour = SURFACE_C * k * buoy ** SURFACE_N * abs(ss.T - Tv) ** SURFACE_N * (ss.T - Tv) * self.A
        h_l = sl.u_l + p / sl.rho_l
        evaporated = (q_surface - q_vapour) / (ss.h_v - h_l)
        # vapour below its saturation temperature
        pv = t.p_sat(min(max(Tv, t.t_min), t.t_max))
        condensed = y[2] * (1.0 - pv / p) / CONDENSE_S if p > pv else 0.0
        h_c = t.sat(min(max(Tv, t.t_min), t.t_max)).h_l
        # the wall
        level = min(Vl / self.V, 1.0)
        q_wl = q_wv = 0.0
        Twl = Twv = None
        if self.C_wall > 0.0:
            Twl, Twv = y[4] / (self.C_wall * level), y[5] / (self.C_wall * (1.0 - level))
            Hl, Hv = level * self.height, (1.0 - level) * self.height
            q_wl = hw * abs(Twl - Tl) ** WALL_N * Hl ** 0.2 * (Twl - Tl) * math.pi * self.D * Hl
            q_wv = self._vapour_wall(buoy, k, Twv - Tv, Hv)
        self._seen = {"key": key, "ml": ml, "Tl": Tl, "Tv": Tv, "p": p, "sl": sl, "cu": cu, "drho": (sp.rho_l - sm.rho_l) / 0.02, "h_l": h_l, "u_v": y[3] / y[2],
                      "q_surface": q_surface, "q_vapour": q_vapour, "evaporated": evaporated, "h_e": ss.h_v, "condensed": condensed, "h_c": h_c,
                      "q_wl": q_wl, "q_wv": q_wv, "Twl": Twl, "Twv": Twv, "level": level, "T_surface": ss.T}
        return self._seen

    def _vapour_wall(self, buoy: float, k: float, dT: float, H: float) -> float:
        return WALL_C * k * (buoy * abs(dT)) ** WALL_N * H ** 0.2 * dT * math.pi * self.D * H

    def one(self, y: list[float]) -> dict[str, Any]:
        """What the tank holds after the liquid: one body of vapour, wet or dry, and the wall."""
        key = ("one", *y)
        if self._seen.get("key") == key:
            return self._seen
        m, U = y[0] + y[2], y[1] + y[3]
        st = n2o.tank_state(m, U, self.V, 0.0, self._T_last)
        self._T_last = st.T
        q_wv, Tw = 0.0, None
        g = None
        if st.phase != "two_phase" or st.x >= 1.0 - 1e-12:
            g = self.gas.at(m / self.V, U / m, st.T)
        if self.C_wall > 0.0:
            Tw = (y[4] + y[5]) / self.C_wall
            if g is not None:
                rho, cp, beta = m / self.V, g.cpmass(), g.isobaric_expansion_coefficient()
            else:                                                   # mist: the vapour it floats in
                s = n2o.sat(st.T)
                v = self.gas.at(s.rho_v, s.u_v, st.T)
                rho, cp, beta = s.rho_v, v.cpmass(), v.isobaric_expansion_coefficient()
            mu, k = vapour_viscosity(st.T), vapour_conductivity(st.T)
            q_wv = self._vapour_wall(G * beta * rho * rho * cp / (mu * k), k, Tw - st.T, self.height)
        self._seen = {"key": key, "st": st, "q_wv": q_wv, "Twv": Tw, "gamma": g.cpmass() / g.cvmass() if g is not None else None, "Z": g.compressibility_factor() if g is not None else None}
        return self._seen

    # --------------------------------------------------------------------------- what the motor asks
    def pressure(self, y: list[float], phase: Mapping[str, Any]) -> float:
        return self.one(y)["st"].p if phase.get("vapour") else self.both(y)["p"]

    def upstream_max(self, y: list[float], phase: Mapping[str, Any] | None = None) -> float:
        return self.pressure(y, phase or {})

    def deliver(self, y: list[float], pc: float, t: float, phase: dict) -> Delivery:
        if not phase.get("vapour"):
            b = self.both(y)
            m, f = injector.mdot(self.model, b["Tl"], b["p"], pc, self.cd, self.area, flashing=True)
            return Delivery(m, b["p"], f, "liquid", b["h_l"], {"both": b})
        o = self.one(y)
        st = o["st"]
        if o["gamma"] is None:
            key = (st.h, st.s, st.p)
            if self._crit is None or self._crit[0] != key:
                self._crit = (key, injector._critical(st.h, st.s, st.p))
            pcrit, Gc = self._crit[1]
            flux = Gc if pc <= pcrit else injector._hem_flux_at(st.h, st.s, pc)
            return Delivery(self.cd_vapour * self.area * flux if pc < st.p else 0.0, st.p, None, "vapour", st.h, {"one": o})
        m, _ = injector.gas(st.p, st.T, pc, o["gamma"], R_UNIVERSAL / n2o.M_KG_MOL, o["Z"], self.cd_vapour, self.area)
        return Delivery(m, st.p, None, "vapour", st.h, {"one": o, "gamma": o["gamma"], "Z": o["Z"]})

    def derivs(self, y: list[float], d: Delivery) -> list[float]:
        o = d.extra.get("one")
        if o is not None:
            return [0.0, 0.0, -d.mdot, -d.mdot * d.h_out + o["q_wv"], 0.0, -o["q_wv"]]
        b = d.extra["both"]
        sl, p, ml = b["sl"], b["p"], b["ml"]
        e, c = b["evaporated"], b["condensed"]
        dml = -d.mdot - e + c
        # the liquid's energy without the work of its surface, which needs the volume's rate: both follow from its temperature's rate
        El = -d.mdot * b["h_l"] - b["q_surface"] - e * b["h_l"] + c * b["h_c"] + b["q_wl"]
        swell = -ml * b["drho"] / sl.rho_l ** 2
        dT = (El - sl.u_l * dml - p * dml / sl.rho_l) / (ml * b["cu"] + p * swell)
        dVl = dml / sl.rho_l + swell * dT
        wall = 0.0
        if self.C_wall > 0.0:
            wall = self.C_wall * dVl / self.V * (b["Twl"] if dVl < 0 else b["Twv"])
        return [dml, El - p * dVl, e - c, b["q_vapour"] + e * b["h_e"] - c * b["h_c"] + b["q_wv"] + p * dVl, -b["q_wl"] + wall, -b["q_wv"] - wall]

    def events(self, y: list[float], phase: dict) -> dict[str, float]:
        return {} if phase.get("vapour") else {"liquid_runout": y[0] - RUNOUT * self.m0}

    def state(self, y: list[float], phase: dict, t: float) -> dict[str, Any]:
        m = y[0] + y[2]
        if phase.get("vapour"):
            st = self.one(y)["st"]
            return {"p_tank_Pa": st.p, "T_tank_K": st.T, "T_vapour_K": st.T, "quality": st.x, "m_oxidizer_kg": m, "liquid_mass_kg": 0.0, "tank_phase": st.phase}
        b = self.both(y)
        return {"p_tank_Pa": b["p"], "T_tank_K": b["Tl"], "T_vapour_K": b["Tv"], "quality": y[2] / m, "m_oxidizer_kg": m, "liquid_mass_kg": y[0], "tank_phase": "two_phase"}

    def mass(self, y: list[float], t: float) -> float:
        return y[0] + y[2]

    def energy(self, y: list[float]) -> float:
        """J, fluid and wall."""
        return y[1] + y[3] + y[4] + y[5]
