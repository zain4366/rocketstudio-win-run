"""The liquid engine's data (data/liquid/library.json) and the properties of its fluids (LIQ-04, LIQ-05, LIQ-10, LIQ-14; ADR-029).

Pure fluids come from CoolProp (oxygen, para-hydrogen, methane, ethanol, nitrous oxide; n-dodecane stands for kerosene as a coolant). Propellants
CoolProp does not have (the hydrazines, nitrogen tetroxide, peroxide, isopropanol) carry a published density and vapour pressure: enough for tanks,
injector and pumps, not for a coolant.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Mapping

from ..core.appinfo import data_dir

G0 = 9.80665
R_U = 8.314462618


class LiquidError(Exception):
    """A problem with the sidecar's error shape (PLAN 9)."""

    def __init__(self, code: str, message: str, *, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


@lru_cache(maxsize=2)
def _read(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def data() -> dict:
    return _read(str(data_dir() / "liquid" / "library.json"))


def source(key: str) -> str:
    return data()["sources"].get(key, key)


def _by_id(rows: list[dict], rid: str, what: str, field: str) -> dict:
    for r in rows:
        if r["id"] == rid:
            return r
    raise LiquidError("UNKNOWN_" + what.upper().replace(" ", "_"), f"unknown {what} {rid!r}", fix="one of: " + ", ".join(r["id"] for r in rows), field=field)


def record(pid: str, field: str = "propellant") -> dict:
    return _by_id(data()["propellants"], pid, "propellant", field)


def valve(vid: str, field: str = "feed") -> dict:
    """LIQ-10: a valve of the Cv library."""
    return _by_id(data()["valves"], vid, "valve", field)


def pressurant(gid: str) -> dict:
    return _by_id(data()["pressurants"], gid, "pressurant", "pressurant.gas")


def wall(mid: str) -> dict:
    return _by_id(data()["wall_materials"], mid, "wall material", "cooling.material")


def _interp(x: float, xs: list, ys: list) -> float:
    if x <= xs[0]:
        return float(ys[0])
    for a, b, ya, yb in zip(xs, xs[1:], ys, ys[1:]):
        if x <= b:
            return ya + (yb - ya) * (x - a) / (b - a)
    return float(ys[-1])


def wall_conductivity(m: Mapping[str, Any], T: float) -> float:
    """Thermal conductivity of a wall material, W/(m K); the ends of its table hold outside it."""
    if m.get("k_poly"):
        lo, hi = m["k_range_K"]
        t = min(max(T, lo), hi)
        out = 0.0
        for c in m["k_poly"]:
            out = out * t + c
        return out
    return _interp(T, m["k_T_K"], m["k_W_mK"])


def propellants(oxidizer: str, fuel: str, oxidizer_T: float | None = None, fuel_T: float | None = None) -> dict[str, list]:
    """The pair as the thermochemistry takes it, from the propellant library (PRP-04)."""
    from ..propellants import library as plib
    rec = {r["id"]: r for r in plib.bundled()["library"]["liquids"]}
    out = {}
    for role, pid in (("fuel", fuel), ("oxidizer", oxidizer)):
        if pid not in rec or rec[pid]["role"] != role:
            raise LiquidError("UNKNOWN_PROPELLANT", f"{pid!r} is not a {role} of the library", fix="one of: " + ", ".join(i for i, r in rec.items() if r["role"] == role), field=f"propellant.{role}")
        out[role] = [{"name": c["name"], "fraction": c["fraction"], "T_K": c["T_K"]} for c in rec[pid]["components"]]
    return out


# ----------------------------------------------------------------------------- fluid properties

def _cp():
    try:
        import CoolProp.CoolProp as CP  # noqa: N813
        return CP
    except Exception as exc:  # noqa: BLE001
        raise LiquidError("PROPERTIES_MISSING", "CoolProp is not available: the liquid engine needs it for the properties of its fluids", why=f"{type(exc).__name__}: {exc}",
                          fix="install the pinned CoolProp (engine/requirements.txt)") from None


@dataclass(frozen=True)
class State:
    T: float
    p: float
    rho: float
    h: float
    s: float
    cp: float
    mu: float | None = None
    k: float | None = None


class Fluid:
    """One pure fluid of CoolProp. A low-level state object: a march through a jacket asks a thousand times."""

    def __init__(self, name: str):
        cp = _cp()
        self.name, self._cp = name, cp
        self._s = cp.AbstractState("HEOS", name)
        self.p_crit, self.T_crit, self.T_min, self.T_max = self._s.p_critical(), self._s.T_critical(), self._s.Tmin(), self._s.Tmax()

    def _out(self, transport: bool) -> State:
        s = self._s
        mu = k = None
        if transport:
            try:
                mu, k = s.viscosity(), s.conductivity()
            except ValueError as exc:
                raise LiquidError("NO_TRANSPORT_DATA", f"no viscosity or conductivity data for {self.name}", why=str(exc)[:160], fix="choose another coolant", field="cooling.coolant") from None
        return State(s.T(), s.p(), s.rhomass(), s.hmass(), s.smass(), s.cpmass(), mu, k)

    def _update(self, pair: int, a: float, b: float, what: str) -> None:
        try:
            self._s.update(pair, a, b)
        except ValueError as exc:
            if "Tmelt" in str(exc):
                raise LiquidError("FLUID_STATE", f"{self.name} would freeze: no liquid at {what}", why="at a high pressure it melts at a higher temperature", fix="a lower chamber pressure, or a propellant stored warmer", field="operating.pc_Pa") from None
            raise LiquidError("FLUID_STATE", f"{self.name}: the property data end before {what}", why=f"they reach {self.T_max:.0f} K and {self._s.pmax() / 1e5:.0f} bar", fix="a lower chamber pressure, more coolant or wider passages", field="operating.pc_Pa") from None

    def tp(self, T: float, p: float, transport: bool = False) -> State:
        self._update(self._cp.PT_INPUTS, p, T, f"{T:.4g} K and {p / 1e5:.4g} bar")
        return self._out(transport)

    def hp(self, h: float, p: float, transport: bool = False) -> State:
        self._update(self._cp.HmassP_INPUTS, h, p, f"an enthalpy of {h / 1e3:.5g} kJ/kg and {p / 1e5:.4g} bar")
        return self._out(transport)

    def ps(self, p: float, s: float) -> State:
        self._update(self._cp.PSmass_INPUTS, p, s, f"{p / 1e5:.4g} bar and an entropy of {s:.5g} J/(kg K)")
        return self._out(False)

    def T_of_density(self, rho: float, p: float) -> float:
        self._update(self._cp.DmassP_INPUTS, rho, p, f"{rho:.5g} kg/m3 and {p / 1e5:.4g} bar")
        return self._s.T()

    def liquid(self, T: float) -> tuple[float, float]:
        """Density and vapour pressure of the saturated liquid."""
        self._update(self._cp.QT_INPUTS, 0.0, T, f"saturation at {T:.4g} K")
        return self._s.rhomass(), self._s.p()

    def ideal_gas(self, T: float) -> tuple[float, float]:
        """Molar mass, and heat capacity of the thin gas, J/(kg K)."""
        self._update(self._cp.DmassT_INPUTS, 1e-4, T, f"thin gas at {T:.4g} K")
        return self._s.molar_mass(), self._s.cp0mass()

    def sound_speed(self, T: float, p: float) -> float:
        self._update(self._cp.PT_INPUTS, p, T, f"{T:.4g} K and {p / 1e5:.4g} bar")
        return self._s.speed_sound()

    def h_boil(self, p: float) -> float:
        """Enthalpy at which the liquid starts to boil; infinite above the critical pressure."""
        if p >= self.p_crit:
            return math.inf
        self._update(self._cp.PQ_INPUTS, p, 0.0, f"saturation at {p:.4g} Pa")
        return self._s.hmass()

    def h_dew(self, p: float) -> float:
        self._update(self._cp.PQ_INPUTS, p, 1.0, f"saturation at {p:.4g} Pa")
        return self._s.hmass()

    def T_sat(self, p: float) -> float | None:
        if p >= self.p_crit:
            return None
        self._update(self._cp.PQ_INPUTS, p, 0.0, f"saturation at {p:.4g} Pa")
        return self._s.T()


def fluid(pid: str) -> Fluid | None:
    f = record(pid).get("fluid")
    return Fluid(f) if f else None


def pump_fluid(pid: str) -> Fluid | None:
    """The real fluid for a pump's head; none where the record's fluid only stands in for a mixture (kerosene) or there is none."""
    r = record(pid)
    return Fluid(r["fluid"]) if r.get("fluid") and not r.get("coolant_note") else None


def feed_state(pid: str, T: float | None = None, density: float | None = None, p: float | None = None) -> dict[str, Any]:
    """Density, vapour pressure and temperature of a propellant as it leaves its tank. An entered density wins; p matters for gases only."""
    r = record(pid)
    T = float(T if T is not None else r["T_K"])
    pv, rho, src = r.get("vapor_pressure_Pa"), r.get("density_kg_m3"), source(r["source"])
    if r.get("fluid"):
        f = Fluid(r["fluid"])
        if r["phase"] == "gas":
            rho, pv = f.tp(T, p or 101325.0).rho, None
        else:
            if T >= f.T_crit:
                raise LiquidError("TOO_WARM", f"{pid} at {T:.4g} K is above its critical temperature ({f.T_crit:.4g} K): there is no liquid to feed", field="propellant")
            rho_sat, pv = f.liquid(T)
            rho = rho if rho is not None else rho_sat if p is None or p <= pv else f.tp(T, p).rho
    if density is not None:
        rho, src = float(density), "entered"
    return {"id": pid, "T_K": T, "density_kg_m3": float(rho), "vapor_pressure_Pa": pv, "phase": r["phase"], "source": src}


def drive_gas_kerosene(T: float) -> dict[str, float]:
    """LIQ-17: fuel-rich kerosene-oxygen gas of NASA SP-8110, Table III, between its temperatures."""
    d = data()["drive_gas_kerosene"]
    out = {k: _interp(T, d["T_K"], d[k]) for k in ("gamma", "cp_J_kgK", "gas_constant_J_kgK")}
    return {"gamma": out["gamma"], "cp_J_kgK": out["cp_J_kgK"], "R_J_kgK": out["gas_constant_J_kgK"], "inside_table": d["T_K"][0] <= T <= d["T_K"][-1]}


def finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
