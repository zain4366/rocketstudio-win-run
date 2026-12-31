"""Hybrid sizing mode (HYB-01; ADR-019 decision 9): targets -> grain, throat, expansion ratio, and tank and injector for tank feeds.

Targets: average thrust, burn time, Pc at ignition; optional average O/F (default: the pair's library default) and grain OD. The
feed's own fixed choices stay as given (tank temperature, pressurant or regulator pressure, injector Cd). Steps:
  1. closed-form first guess: c* and the nozzle at the O/F and Pc (the CEA grid), expansion to ambient at ignition, total flow from
     the thrust, throat from Pc at ignition; port and length from the closed-form single-port regression so that the average O/F
     is met and the grain burns out at the burn time (OD given) or starts at a flux inside the law's tested range (OD not given);
     tank and injector from the oxidizer mass and the Dyer flow at ignition;
  2. damped fixed-point iterations of the full simulation until every target is within ITER_TOL (coarse step first, then the
     default step), each correction on the quantity that sets the target (throat -> Pc at ignition, oxidizer flow or injector
     area -> thrust, oxidizer mass or duration -> burn time, grain length -> O/F, port -> burn-out at the burn time);
  3. the proposal is simulated at the default step and compared with the targets (stored with it, as SOL-01 does).
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any, Mapping

from ..core.appinfo import data_dir
from ..propellants import ideal
from . import feeds as feeds_mod
from . import grid as grid_mod
from . import injector, n2o, regression

ITER_TOL = 0.003
MAX_COARSE, MAX_FINE = 25, 8
COARSE_DT = 0.004
GOX_GAMMA, GOX_R = feeds_mod.GAMMA_O2, feeds_mod.R_O2


class SizingError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def pair_default_of(pair: str) -> float:
    lib = json.loads((data_dir() / "propellants" / "library.json").read_text(encoding="utf-8"))
    for r in lib.get("hybrid_pairs") or []:
        if r["id"] == pair:
            return float(r["of_default"])
    raise SizingError("HYBRID_PAIR", f"no hybrid pair {pair!r} in the propellant library", field="propellant.pair")


def first_guess(d: Mapping[str, Any], grid_folder: Any = None) -> dict[str, Any]:
    sz = d["sizing"]
    pair = d["propellant"]["pair"]
    g = grid_mod.for_pair(pair, grid_folder)
    law = regression.resolve(d["regression"])
    F, tb, pc0 = float(sz["average_thrust_N"]), float(sz["burn_time_s"]), float(sz["pc_ignition_Pa"])
    of = float(sz.get("of_average") or pair_default_of(pair))
    pa = float(d.get("ambient_p_Pa", 101325.0))
    eta_c = float(d["propellant"].get("combustion_efficiency", 1.0))
    eta_n = float((d.get("nozzle") or {}).get("efficiency", 1.0))
    raw, _ = g.raw(of, pc0)
    g_noz = ideal.gamma_from_cf_vac(raw["Cf_vac"], g.eps_ref)
    if sz.get("eps"):                                # OPT-03 gives the area ratio; the page's sizing expands to the outside pressure
        nz = ideal.nozzle(g_noz, pc0, eps=float(sz["eps"]), pa=pa)
    else:
        nz = ideal.nozzle(g_noz, pc0, pe=max(pa, 1.0), pa=pa) if pa > 0 else ideal.nozzle(g_noz, pc0, eps=40.0, pa=0.0)
    eps = nz["eps"]
    cstar = eta_c * raw["cstar_m_s"]
    cf_amb = eta_n * nz["Cf_vac"] - pa / pc0 * eps
    mdot = F / (cf_amb * cstar)
    At = mdot * cstar / pc0
    Dt = math.sqrt(4.0 * At / math.pi)
    mox = mdot * of / (1.0 + of)
    rho = float(d["propellant"]["fuel_density_kg_m3"])
    od = sz.get("grain_od_m")
    if od:
        R_out = 0.5 * float(od)
        R0 = regression.closed_form_R0(law, R_out, mox, tb)
        if R0 is None or R0 <= 0:
            raise SizingError("GRAIN_OD_TOO_SMALL", f"a {float(od) * 1e3:.1f} mm grain cannot burn {tb:g} s at {mox:.3g} kg/s of oxidizer "
                              f"with law {law['id']}", fix="a bigger grain OD or a shorter burn", field="sizing.grain_od_m")
    else:
        g0 = float(sz.get("port_gox_kg_m2s") or 0.9 * law["gox_max_kg_m2s"])
        R0 = math.sqrt(mox / (math.pi * g0))
        R_out = regression.closed_form_radius(law, R0, mox, tb) * 1.04
    R_end = min(regression.closed_form_radius(law, R0, mox, tb), R_out)
    L = mox * tb / (of * rho * math.pi * (R_end ** 2 - R0 ** 2))
    feed = copy.deepcopy(d["feed"])
    kind = feed["kind"]
    cd = float(sz.get("injector_cd", 0.65))
    if kind == "constant":
        feed.update(mdot_kg_s=mox, duration_s=tb)
        feed.pop("oxidizer_mass_kg", None)
    elif kind == "n2o_blowdown":
        tk = feed["tank"]
        T0 = float(tk["temperature_K"])
        s = n2o.sat(T0)
        if s.p <= pc0 * 1.05:
            raise SizingError("TANK_PRESSURE_LOW", f"N2O at {T0:g} K ({s.p:.4g} Pa) cannot feed a {pc0:.4g} Pa chamber",
                              fix="a warmer tank or a lower chamber pressure", field="feed.tank.temperature_K")
        m_ox = mox * tb * 1.05
        ull = float(sz.get("fill_ullage", 0.10))
        V = _tank_volume(m_ox, s, ull)
        tk.update(volume_m3=V, n2o_mass_kg=m_ox)
        tk.pop("fill_fraction", None)
        inj = feed.setdefault("injector", {"cd": cd})
        inj.setdefault("cd", cd)
        inj["area_m2"] = injector.size_area(inj.get("model", "dyer"), T0, s.p, pc0, float(inj["cd"]), mox)
        for k in ("holes", "hole_diameter_m"):
            inj.pop(k, None)
    elif kind == "n2o_pressurant":
        tk, pr = feed["tank"], feed["pressurant"]
        T0 = float(tk["temperature_K"])
        s = n2o.sat(T0)
        p_t = float(pr["pressure_Pa"])
        m_ox = mox * tb
        ull = float(sz.get("fill_ullage", 0.10))
        V = _tank_volume(m_ox, s, ull)
        tk.update(volume_m3=V, n2o_mass_kg=m_ox)
        tk.pop("fill_fraction", None)
        inj = feed.setdefault("injector", {"cd": cd})
        inj.setdefault("cd", cd)
        inj["area_m2"] = injector.size_area(inj.get("model", "dyer"), T0, p_t, pc0, float(inj["cd"]), mox)
        for k in ("holes", "hole_diameter_m"):
            inj.pop(k, None)
    elif kind == "gox_regulated":
        reg = feed["regulator"]
        p_r, T_r = float(reg["pressure_Pa"]), float(reg.get("temperature_K") or 293.15)
        inj = feed.setdefault("injector", {"cd": cd})
        inj.setdefault("cd", cd)
        m1, _ = injector.gas(p_r, T_r, pc0, GOX_GAMMA, GOX_R, 1.0, float(inj["cd"]), 1.0)
        inj["area_m2"] = mox / m1
        for k in ("holes", "hole_diameter_m"):
            inj.pop(k, None)
        feed["duration_s"] = tb
        b = feed.get("bottle")
        if b:
            pb = float(b["pressure_Pa"])
            frac = 1.0 - (p_r / pb) ** (1.0 / GOX_GAMMA)
            if frac <= 0:
                raise SizingError("BOTTLE_PRESSURE_LOW", "the bottle pressure is below the regulated pressure", field="feed.bottle.pressure_Pa")
            mb = 1.05 * mox * tb / frac
            b["volume_m3"] = mb * GOX_R * float(b.get("temperature_K") or 293.15) / pb
    inputs = {k: copy.deepcopy(v) for k, v in d.items() if k not in ("sizing", "mode")}
    inputs.update(mode="simulate", feed=feed, grain={"port_diameter_m": 2 * R0, "outer_diameter_m": 2 * R_out, "length_m": L},
                  nozzle={"throat_diameter_m": Dt, "exit_diameter_m": Dt * math.sqrt(eps), "efficiency": eta_n})
    return {"inputs": inputs, "of_target": of, "of_given": sz.get("of_average") is not None, "od_given": bool(od),
            "design_point": {"cstar_m_s": cstar, "cf_amb": cf_amb, "eps": eps, "mdot_kg_s": mdot, "mdot_ox_kg_s": mox}}


def _tank_volume(m_ox: float, s: n2o.Sat, ullage: float) -> float:
    """Tank volume that holds m_ox of N2O at saturation with the given vapour (ullage) volume fraction."""
    # m = (1-u) V rho_l + u V rho_v
    return m_ox / ((1.0 - ullage) * s.rho_l + ullage * s.rho_v)


def _achieved(values: Mapping[str, Any]) -> dict[str, float]:
    n = values["nominal"]
    return {"average_thrust_N": n["average_thrust_N"], "burn_time_s": n["burn_time_s"], "pc_ignition_Pa": n["pc_ignition_Pa"],
            "of_average": n["of_average"], "grain_od_m": None}


def _scale_feed(inp: dict, k: float) -> None:
    """Scale the oxidizer flow by k (and what holds it)."""
    f = inp["feed"]
    if f["kind"] == "constant":
        f["mdot_kg_s"] *= k
    else:
        f["injector"]["area_m2"] *= k


def run(d: Mapping[str, Any], settings: Mapping[str, Any], ctx: Any = None, grid_folder: Any = None) -> tuple[dict, list[str], list]:
    from . import motor, results
    sz = d["sizing"]
    tg = {"average_thrust_N": float(sz["average_thrust_N"]), "burn_time_s": float(sz["burn_time_s"]),
          "pc_ignition_Pa": float(sz["pc_ignition_Pa"]), "of_average": sz.get("of_average"), "grain_od_m": sz.get("grain_od_m")}
    fg = first_guess(d, grid_folder)
    inp = fg["inputs"]
    of_t = fg["of_target"]
    dt_final = float((settings or {}).get("dt_s") or motor.SETTINGS["dt_s"])
    history = []
    last = None
    for it in range(MAX_COARSE + MAX_FINE):
        fine = it >= MAX_COARSE or (last is not None and last.get("coarse_ok"))
        dt = dt_final if fine else max(COARSE_DT, dt_final)
        st = dict(settings or {}, dt_s=dt)
        sim = motor.simulate(inp, st, ctx, grid_folder)
        vals, warns, cred = results.build(sim, inp)
        a = _achieved(vals)
        err = {"average_thrust_N": a["average_thrust_N"] / tg["average_thrust_N"] - 1.0,
               "burn_time_s": a["burn_time_s"] / tg["burn_time_s"] - 1.0,
               "pc_ignition_Pa": a["pc_ignition_Pa"] / tg["pc_ignition_Pa"] - 1.0,
               "of_average": (a["of_average"] / of_t - 1.0) if a["of_average"] else 0.0}
        worst = max(abs(v) for v in err.values())
        history.append({"iteration": it, "dt_s": dt, "errors": err})
        last = {"coarse_ok": worst <= ITER_TOL and not fine}
        if fine and worst <= ITER_TOL:
            break
        # corrections (damped)
        nom = vals["nominal"]
        kF = (tg["average_thrust_N"] / a["average_thrust_N"]) ** 0.9
        _scale_feed(inp, kF)
        kP = (tg["pc_ignition_Pa"] / a["pc_ignition_Pa"]) if a["pc_ignition_Pa"] else 1.0
        At_scale = kF / kP ** 0.9
        nzl = inp["nozzle"]
        nzl["throat_diameter_m"] *= math.sqrt(At_scale)
        nzl["exit_diameter_m"] *= math.sqrt(At_scale)
        kT = tg["burn_time_s"] / a["burn_time_s"]
        f = inp["feed"]
        if f["kind"] == "constant":
            f["duration_s"] = tg["burn_time_s"]
        elif f["kind"] in ("n2o_blowdown", "n2o_pressurant"):
            f["tank"]["n2o_mass_kg"] *= kT ** 0.9 * kF ** 0.5
            f["tank"]["volume_m3"] *= kT ** 0.9 * kF ** 0.5
        elif f["kind"] == "gox_regulated":
            f["duration_s"] = tg["burn_time_s"]
            if f.get("bottle"):
                f["bottle"]["volume_m3"] *= max(kT, 1.0) * kF
        if a["of_average"]:
            inp["grain"]["length_m"] *= (a["of_average"] / of_t) ** 0.9
        mox_avg = nom["oxidizer_used_kg"] / max(nom["burn_time_s"], 1e-9)
        law = regression.resolve(inp["regression"])
        if fg["od_given"]:
            R_out = 0.5 * inp["grain"]["outer_diameter_m"]
            R0 = regression.closed_form_R0(law, R_out * 0.999, mox_avg * kF, tg["burn_time_s"])
            if R0:
                inp["grain"]["port_diameter_m"] = 2 * R0
        else:
            R_end = 0.5 * nom["port_diameter_final_m"]
            inp["grain"]["outer_diameter_m"] = max(inp["grain"]["outer_diameter_m"], 2 * R_end * 1.04)
    # final values: the proposal's own simulation at the default step
    ach = _achieved(vals)
    ach["grain_od_m"] = inp["grain"]["outer_diameter_m"]
    if fg["od_given"]:
        inp["grain"]["outer_diameter_m"] = float(tg["grain_od_m"])
        ach["grain_od_m"] = float(tg["grain_od_m"])
    rel = {k: (abs(ach[k] / tg[k] - 1.0) if tg.get(k) and ach.get(k) else None) for k in ("average_thrust_N", "burn_time_s", "pc_ignition_Pa", "of_average")}
    proposal = {"grain": dict(inp["grain"]), "throat_diameter_m": inp["nozzle"]["throat_diameter_m"],
                "exit_diameter_m": inp["nozzle"]["exit_diameter_m"],
                "eps": (inp["nozzle"]["exit_diameter_m"] / inp["nozzle"]["throat_diameter_m"]) ** 2, "feed": copy.deepcopy(inp["feed"])}
    if inp["feed"]["kind"] in ("n2o_blowdown", "n2o_pressurant"):
        proposal["tank"] = dict(inp["feed"]["tank"])
    if inp["feed"]["kind"] != "constant":
        proposal["injector"] = dict(inp["feed"]["injector"])
        if proposal["injector"].get("area_m2"):
            proposal["injector"]["equivalent_diameter_m"] = math.sqrt(4.0 * proposal["injector"]["area_m2"] / math.pi)
    vals = dict(vals)
    vals["sizing"] = {"targets": tg, "of_target_used": of_t, "of_from": "given" if fg["of_given"] else "pair default (library)",
                      "achieved": ach, "rel": rel, "proposal": proposal, "simulate_inputs": inp, "iterations": history,
                      "converged": max(abs(v) for v in history[-1]["errors"].values()) <= ITER_TOL, "dt_s": history[-1]["dt_s"],
                      "design_point": fg["design_point"], "method": "closed-form first guess, then damped fixed-point iterations of the simulation"}
    if not vals["sizing"]["converged"]:
        warns = list(warns) + [f"sizing did not reach every target within {ITER_TOL:.1%} in {len(history)} simulations; see sizing.rel"]
    return vals, warns, cred
