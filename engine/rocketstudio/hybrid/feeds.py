"""Oxidizer feeds of the hybrid motor (HYB-02; ADR-019 decision 2).

Each feed owns part of the integrator's state vector and answers, for a chamber pressure Pc, the oxidizer flow it delivers.
  constant        a given oxidizer flow for a given duration or oxidizer mass; no state
  n2o_blowdown    self-pressurising N2O: state (m, U) of the tank fluid (+ lumped wall heat capacity); saturated liquid drawn until
                  the liquid runs out (event "liquid_runout"), then the tank mixture/vapour through a real-gas orifice
  gox_regulated   oxygen (ideal gas) at a regulated pressure through a compressible orifice; optional supply bottle (isentropic
                  blowdown, state m_bottle) that takes over below the set pressure (event "regulator_dropout")
  n2o_pressurant  liquid N2O under helium: state m_n2o (total N2O in the tank) and, regulated with a bottle, m_bottle; liquid at
                  its fill temperature, ullage N2O vapour saturated at that temperature (Dalton), helium isentropic (blowdown) or
                  held at the set pressure (regulated); subcooled liquid into the injector; the burn ends at liquid run-out
Every feed reports the tank/supply state for the output and the hazard flags.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

from . import injector, n2o

R_UNIVERSAL = 8.314462618
R_O2, GAMMA_O2 = R_UNIVERSAL / 0.0319988, 1.4
R_HE, GAMMA_HE = R_UNIVERSAL / 0.004002602, 5.0 / 3.0
LIQUID_EPS_KG = 1e-9


class FeedError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


@dataclass
class Delivery:
    mdot: float                       # oxidizer flow, kg/s
    p_up: float                       # injector upstream pressure, Pa (None-like: 0 for constant flow)
    flow: Any = None                  # injector.Flow for two-phase N2O
    regime: str = ""                  # liquid | vapour | gas | constant
    h_out: float = 0.0                # specific enthalpy leaving the tank (energy balance)
    extra: dict = field(default_factory=dict)


def _area(inj: Mapping[str, Any]) -> float:
    if inj.get("area_m2"):
        return float(inj["area_m2"])
    return int(inj.get("holes") or 1) * math.pi * float(inj["hole_diameter_m"]) ** 2 / 4.0


# ------------------------------------------------------------------------------- constant

class ConstantFeed:
    kind = "constant"
    two_phase = False

    def __init__(self, d: Mapping[str, Any]):
        self.mdot = float(d["mdot_kg_s"])
        if d.get("duration_s"):
            self.duration = float(d["duration_s"])
        elif d.get("oxidizer_mass_kg"):
            self.duration = float(d["oxidizer_mass_kg"]) / self.mdot
        else:
            raise FeedError("FEED_SPEC", "constant feed: give duration_s or oxidizer_mass_kg", field="feed")
        self.oxidizer = str(d.get("oxidizer") or "N2O")
        self.mass0 = self.mdot * self.duration

    def init(self) -> list[float]:
        return []

    def upstream_max(self, y: list[float], phase: Mapping[str, Any] | None = None) -> float:
        return math.inf

    def deliver(self, y: list[float], pc: float, t: float, phase: dict) -> Delivery:
        return Delivery(self.mdot, 0.0, None, "constant")

    def derivs(self, y: list[float], d: Delivery) -> list[float]:
        return []

    def events(self, y: list[float], phase: dict) -> dict[str, float]:
        return {}

    def end_time(self) -> float | None:
        return self.duration

    def state(self, y: list[float], phase: dict, t: float) -> dict[str, Any]:
        return {"p_tank_Pa": None, "T_tank_K": None, "quality": None, "m_oxidizer_kg": max(self.mass0 - self.mdot * t, 0.0)}

    def mass(self, y: list[float], t: float) -> float:
        return max(self.mass0 - self.mdot * t, 0.0)


# ------------------------------------------------------------------------------- N2O blowdown

class BlowdownFeed:
    kind = "n2o_blowdown"
    two_phase = True
    oxidizer = "N2O"

    def __init__(self, d: Mapping[str, Any]):
        tk, inj = d["tank"], d["injector"]
        self.V = float(tk["volume_m3"])
        T0 = float(tk["temperature_K"])
        s = n2o.sat(T0)
        if tk.get("n2o_mass_kg"):
            m0 = float(tk["n2o_mass_kg"])
        elif tk.get("fill_fraction") is not None:
            # liquid volume fraction at T0
            fl = float(tk["fill_fraction"])
            m0 = fl * self.V * s.rho_l + (1.0 - fl) * self.V * s.rho_v
        else:
            raise FeedError("FEED_SPEC", "n2o_blowdown: give tank.n2o_mass_kg or tank.fill_fraction", field="feed.tank")
        v = self.V / m0
        x = (v - 1.0 / s.rho_l) / (1.0 / s.rho_v - 1.0 / s.rho_l)
        if x < 0:
            raise FeedError("TANK_LIQUID_FULL", f"{m0:.4g} kg of N2O does not fit as liquid and vapour in {self.V:.4g} m3 at {T0:.2f} K",
                            fix="load less N2O or use a bigger tank", field="feed.tank")
        if x >= 1:
            raise FeedError("TANK_NO_LIQUID", f"{m0:.4g} kg of N2O in {self.V:.4g} m3 at {T0:.2f} K is all vapour", field="feed.tank")
        wall = tk.get("wall") or {}
        self.C_wall = float(wall.get("mass_kg") or 0.0) * float(wall.get("cp_J_kgK") or 0.0)
        self.m0, self.T0, self.x0 = m0, T0, x
        self.U0 = m0 * (s.u_l + x * (s.u_v - s.u_l)) + self.C_wall * T0
        self.p0 = s.p
        self.cd, self.area = float(inj["cd"]), _area(inj)
        self.model = str(inj.get("model") or "dyer")
        self.liquid_fraction0 = m0 * (1.0 - x) / s.rho_l / self.V
        self._T_last = T0
        self._memo = None
        self._crit = None

    def init(self) -> list[float]:
        return [self.m0, self.U0]

    def tank(self, y: list[float]) -> n2o.TankState:
        key = (y[0], y[1])
        if self._memo is not None and self._memo[0] == key:
            return self._memo[1]
        st = n2o.tank_state(y[0], y[1], self.V, self.C_wall, self._T_last)
        self._T_last = st.T
        self._memo = (key, st)
        return st

    def upstream_max(self, y: list[float], phase: Mapping[str, Any] | None = None) -> float:
        st = self.tank(y)
        return st.sat.p if st.sat is not None else st.p

    def deliver(self, y: list[float], pc: float, t: float, phase: dict) -> Delivery:
        st = self.tank(y)
        if not phase.get("vapour"):
            # saturated liquid at the tank temperature; a stage that overshoots the run-out (vapour state) is continued as
            # saturated liquid at its temperature so the event can be landed on (the overshoot is never accepted)
            ss = st.sat if st.sat is not None else n2o.sat(st.T)
            m, f = injector.mdot(self.model, st.T, ss.p, pc, self.cd, self.area)
            return Delivery(m, ss.p, f, "liquid", ss.h_l, {"tank": st})
        # vapour phase: the tank mixture through the orifice
        if st.phase == "two_phase" and st.x < 1.0 - 1e-12:
            # wet vapour (mist after run-out): homogeneous expansion of the mixture (HEM from a saturated state at x)
            key = (st.h, st.s, st.p)
            if self._crit is None or self._crit[0] != key:
                self._crit = (key, injector._critical(st.h, st.s, st.p))
            pcrit, Gc = self._crit[1]
            G = Gc if pc <= pcrit else injector._hem_flux_at(st.h, st.s, pc)
            return Delivery(self.cd * self.area * G, st.p, None, "vapour", st.h, {"tank": st})
        key = ("gas", y[0], y[1])
        if self._crit is None or self._crit[0] != key:
            vs = n2o.vapour_state(y[0] / self.V, (y[1] - self.C_wall * st.T) / y[0])
            self._crit = (key, (vs.get("gamma", 1.3), vs.get("Z", 0.8)))
        g, Z = self._crit[1]
        R = R_UNIVERSAL / n2o.M_KG_MOL
        m, _ = injector.gas(st.p, st.T, pc, g, R, Z, self.cd, self.area)
        return Delivery(m, st.p, None, "vapour", st.h, {"tank": st, "gamma": g, "Z": Z})

    def derivs(self, y: list[float], d: Delivery) -> list[float]:
        return [-d.mdot, -d.mdot * d.h_out]

    def events(self, y: list[float], phase: dict) -> dict[str, float]:
        if phase.get("vapour"):
            return {}
        st = self.tank(y)
        return {"liquid_runout": y[0] * (1.0 - st.x) if st.phase == "two_phase" else -1.0}

    def end_time(self) -> float | None:
        return None

    def state(self, y: list[float], phase: dict, t: float) -> dict[str, Any]:
        st = self.tank(y)
        return {"p_tank_Pa": st.p, "T_tank_K": st.T, "quality": st.x, "m_oxidizer_kg": y[0],
                "liquid_mass_kg": y[0] * (1.0 - st.x) if st.phase == "two_phase" else 0.0, "tank_phase": st.phase}

    def mass(self, y: list[float], t: float) -> float:
        return y[0]


# ------------------------------------------------------------------------------- regulated GOX

class GoxFeed:
    kind = "gox_regulated"
    two_phase = False
    oxidizer = "GOX"

    def __init__(self, d: Mapping[str, Any]):
        reg, inj = d["regulator"], d["injector"]
        self.p_set = float(reg["pressure_Pa"])
        self.T_reg = float(reg.get("temperature_K") or 293.15)
        self.dp_min = float(reg.get("dropout_dp_Pa") or 0.0)
        self.cd, self.area = float(inj["cd"]), _area(inj)
        b = d.get("bottle")
        self.duration = float(d["duration_s"]) if d.get("duration_s") else None
        if b:
            self.Vb, self.pb0, self.Tb0 = float(b["volume_m3"]), float(b["pressure_Pa"]), float(b.get("temperature_K") or 293.15)
            self.mb0 = self.pb0 * self.Vb / (R_O2 * self.Tb0)
        else:
            self.Vb = None
            if self.duration is None:
                raise FeedError("FEED_SPEC", "gox_regulated: give duration_s or a supply bottle", field="feed")

    def init(self) -> list[float]:
        return [self.mb0] if self.Vb else []

    def _bottle(self, y: list[float]) -> tuple[float, float]:
        r = max(y[0], 0.0) / self.mb0
        return self.pb0 * r ** GAMMA_O2, self.Tb0 * r ** (GAMMA_O2 - 1.0)

    def _up(self, y: list[float], phase: dict) -> tuple[float, float]:
        if self.Vb and phase.get("dropout"):
            return self._bottle(y)
        return self.p_set, self.T_reg

    def upstream_max(self, y: list[float], phase: Mapping[str, Any] | None = None) -> float:
        return self._up(y, {"dropout": self.Vb is not None and self._bottle(y)[0] < self.p_set + self.dp_min})[0]

    def deliver(self, y: list[float], pc: float, t: float, phase: dict) -> Delivery:
        p, T = self._up(y, phase)
        m, choked = injector.gas(p, T, pc, GAMMA_O2, R_O2, 1.0, self.cd, self.area)
        return Delivery(m, p, None, "gas", 0.0, {"choked": choked, "T_up_K": T})

    def derivs(self, y: list[float], d: Delivery) -> list[float]:
        return [-d.mdot] if self.Vb else []

    def events(self, y: list[float], phase: dict) -> dict[str, float]:
        if not self.Vb or phase.get("dropout"):
            return {}
        return {"regulator_dropout": self._bottle(y)[0] - (self.p_set + self.dp_min)}

    def end_time(self) -> float | None:
        return self.duration

    def state(self, y: list[float], phase: dict, t: float) -> dict[str, Any]:
        p, T = self._up(y, phase)
        out = {"p_tank_Pa": p, "T_tank_K": T, "quality": None, "m_oxidizer_kg": y[0] if self.Vb else None}
        if self.Vb:
            out["p_bottle_Pa"] = self._bottle(y)[0]
        return out

    def mass(self, y: list[float], t: float) -> float:
        return y[0] if self.Vb else math.nan


# ------------------------------------------------------------------------------- pressurant-topped N2O

class PressurantFeed:
    kind = "n2o_pressurant"
    two_phase = True
    oxidizer = "N2O"

    def __init__(self, d: Mapping[str, Any]):
        tk, inj, pr = d["tank"], d["injector"], d["pressurant"]
        self.V = float(tk["volume_m3"])
        self.T = float(tk["temperature_K"])
        s = n2o.sat(self.T)
        self.s = s
        if tk.get("n2o_mass_kg"):
            mn = float(tk["n2o_mass_kg"])
        elif tk.get("fill_fraction") is not None:
            fl = float(tk["fill_fraction"])
            mn = fl * self.V * s.rho_l + (1.0 - fl) * self.V * s.rho_v
        else:
            raise FeedError("FEED_SPEC", "n2o_pressurant: give tank.n2o_mass_kg or tank.fill_fraction", field="feed.tank")
        self.mn0 = mn
        ml, Vu = self._split(mn)
        if Vu <= 0:
            raise FeedError("TANK_LIQUID_FULL", "no ullage for the pressurant", field="feed.tank")
        self.mode = str(pr.get("mode") or "regulated")
        self.p_set = float(pr["pressure_Pa"])               # tank pressure (regulated) or initial tank pressure (blowdown)
        if self.p_set <= s.p:
            raise FeedError("PRESSURANT_BELOW_VAPOUR", f"tank pressure {self.p_set:.4g} Pa is not above the N2O vapour pressure "
                            f"{s.p:.4g} Pa at {self.T:.2f} K", fix="raise the pressurant pressure", field="feed.pressurant.pressure_Pa")
        self.T_he = float(pr.get("temperature_K") or self.T)
        self.Vu0, self.pHe0 = Vu, self.p_set - s.p
        b = pr.get("bottle")
        if self.mode == "regulated" and b:
            self.Vb, self.pb0, self.Tb0 = float(b["volume_m3"]), float(b["pressure_Pa"]), float(b.get("temperature_K") or 293.15)
            self.mb0 = self.pb0 * self.Vb / (R_HE * self.Tb0)
        else:
            self.Vb = None
        self.cd, self.area = float(inj["cd"]), _area(inj)
        self.model = str(inj.get("model") or "dyer")
        self.liquid_fraction0 = ml / s.rho_l / self.V

    def _split(self, mn: float) -> tuple[float, float]:
        s = self.s
        ml = (mn - s.rho_v * self.V) / (1.0 - s.rho_v / s.rho_l)
        return ml, self.V - ml / s.rho_l

    def init(self) -> list[float]:
        return [self.mn0] + ([self.mb0] if self.Vb else [])

    def _bottle(self, mb: float) -> float:
        return self.pb0 * (max(mb, 0.0) / self.mb0) ** GAMMA_HE

    def p_tank(self, y: list[float], phase: dict) -> float:
        ml, Vu = self._split(y[0])
        if self.mode == "regulated" and not phase.get("dropout"):
            return self.p_set
        if self.mode == "regulated":
            # bottle isolated at dropout: the ullage helium expands from the dropout state
            Vd, pd = phase["dropout_state"]
            return pd * (Vd / Vu) ** GAMMA_HE + self.s.p
        return self.pHe0 * (self.Vu0 / Vu) ** GAMMA_HE + self.s.p

    def upstream_max(self, y: list[float], phase: Mapping[str, Any] | None = None) -> float:
        return self.p_tank(y, {"dropout": False} if self.mode != "regulated" else {"dropout": False})

    def deliver(self, y: list[float], pc: float, t: float, phase: dict) -> Delivery:
        p = self.p_tank(y, phase)
        m, f = injector.mdot(self.model, self.T, p, pc, self.cd, self.area)
        return Delivery(m, p, f, "liquid", self.s.h_l, {"p_tank": p, "dropout": bool(phase.get("dropout"))})

    def derivs(self, y: list[float], d: Delivery) -> list[float]:
        out = [-d.mdot]
        if self.Vb:
            # helium into the ullage to hold the set pressure: d(m_He)/dt = p_He/(R T) dVu/dt; none after the drop-out, when the
            # bottle is isolated and the ullage helium expands on its own (p_tank)
            if d.extra.get("dropout"):
                return out + [0.0]
            s = self.s
            dml = -d.mdot / (1.0 - s.rho_v / s.rho_l)
            dVu = -dml / s.rho_l
            out.append(-(self.p_set - s.p) / (R_HE * self.T_he) * dVu)
        return out

    def events(self, y: list[float], phase: dict) -> dict[str, float]:
        ml, _ = self._split(y[0])
        ev = {"liquid_runout": ml}
        if self.Vb and not phase.get("dropout"):
            ev["regulator_dropout"] = self._bottle(y[1]) - self.p_set
        return ev

    def end_time(self) -> float | None:
        return None

    def state(self, y: list[float], phase: dict, t: float) -> dict[str, Any]:
        ml, Vu = self._split(y[0])
        out = {"p_tank_Pa": self.p_tank(y, phase), "T_tank_K": self.T, "quality": None, "m_oxidizer_kg": y[0],
               "liquid_mass_kg": max(ml, 0.0), "ullage_m3": Vu}
        if self.Vb:
            out["p_bottle_Pa"] = self._bottle(y[1])
        return out

    def mass(self, y: list[float], t: float) -> float:
        return y[0]


def make(d: Mapping[str, Any]):
    kind = d.get("kind")
    cls = {"constant": ConstantFeed, "n2o_blowdown": BlowdownFeed, "gox_regulated": GoxFeed, "n2o_pressurant": PressurantFeed}.get(kind)
    if cls is None:
        raise FeedError("FEED_KIND", f"unknown feed {kind!r}", fix="constant, n2o_blowdown, gox_regulated or n2o_pressurant", field="feed.kind")
    if kind == "n2o_blowdown" and (d.get("tank") or {}).get("model") == "liquid_vapour_apart":
        from .apart import ApartFeed
        return ApartFeed(d)
    return cls(d)
