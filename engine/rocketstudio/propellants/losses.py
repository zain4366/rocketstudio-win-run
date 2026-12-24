"""PRP-08: delivered-performance loss build-up. Instead of one efficiency factor, five separate
losses, each with its method and citation (data/propellants/loss_methods.json):

    divergence       conical-nozzle factor (1 + cos a)/2 on the exit momentum (analytic)
    boundary layer   Solid Performance Program correlation (ESTIMATE)
    kinetic          one third of the frozen-to-shifting gap at 200 psia, ~ 1/Pc (ESTIMATE)
    two-phase        Solid Performance Program particle correlation (ESTIMATE)
    erosion          thrust-coefficient change as the throat opens at constant exit area (analytic)

Each loss is a fraction of the ideal vacuum specific impulse; the fractions are summed
(Landsbaum, Salinas & Leary 1980). Every loss can instead be a user value or switched off. The
delivered result has no validation case, so it is always an ESTIMATE (PLAN 8.13).
Used by the Propellants page in T7 and by the liquid, solid and hybrid modules later, which pass
their own geometry. SI in, SI out; the correlations' psia/inch units stay inside this file.
Standard library only.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from ..core.appinfo import data_dir
from . import ideal

ORDER = ("divergence", "boundary_layer", "kinetic", "two_phase", "erosion")
METHOD_ID = "propellants.losses.buildup"
PSI = 6894.757293168            # Pa
INCH = 0.0254                   # m
MODES = {"divergence": ("conical", "user", "off"), "boundary_layer": ("correlation", "user", "off"),
         "kinetic": ("correlation", "user", "off"), "two_phase": ("correlation", "user", "off"),
         "erosion": ("analytic", "user", "off")}
DEFAULTS: dict[str, dict[str, Any]] = {
    "divergence": {"mode": "conical", "half_angle_rad": math.radians(15.0)},
    "boundary_layer": {"mode": "correlation", "throat_diameter_m": 0.025, "time_s": 1.0, "nozzle": "ordinary"},
    "kinetic": {"mode": "correlation", "isp_frozen_s": None},
    "two_phase": {"mode": "correlation", "condensed_mol_per_100g": 0.0, "particle_um": None, "lstar_m": 1.0,
                  "throat_diameter_m": 0.025},
    "erosion": {"mode": "analytic", "throat_diameter_m": 0.025, "throat_diameter_mean_m": 0.025},
}
LEFT_OUT = ["combustion (c*) efficiency", "nozzle submergence", "heat loss to the chamber wall",
            "flow separation at low exit pressure", "chamber-pressure change during the burn"]


class LossError(ValueError):
    def __init__(self, code: str, message: str, field: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.field, self.fix = code, message, field, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": "", "fix": self.fix, "field": self.field}


@lru_cache(maxsize=2)
def _methods(path: str) -> dict[str, dict]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    return {m["id"]: m for m in doc["methods"]}


def methods(path: str | Path | None = None) -> dict[str, dict]:
    return _methods(str(path or data_dir() / "propellants" / "loss_methods.json"))


def _f(d: Mapping[str, Any], key: str, field: str, lo: float | None = None, hi: float | None = None,
       none_ok: bool = False) -> float | None:
    v = d.get(key)
    if v is None and none_ok:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise LossError("BAD_VALUE", f"{field}.{key} must be a finite number (SI)", field=f"{field}.{key}")
    if lo is not None and v < lo or hi is not None and v > hi:
        raise LossError("BAD_VALUE", f"{field}.{key} = {v:g} is outside {lo:g} to {hi:g}", field=f"{field}.{key}")
    return float(v)


def condensed_mol_per_100g(chamber: Mapping[str, Any] | None) -> float | None:
    """Condensed products in mol per 100 g of mixture from a NASA CEA chamber station: mole
    fractions of condensed species (names with a phase in brackets) over the molecular weight that
    includes them. None when the station has no species (table or screening result)."""
    if not chamber or not chamber.get("mole_fractions") or not chamber.get("MW_kg_mol"):
        return None
    x = sum(v for k, v in chamber["mole_fractions"].items() if "(" in k)
    return 0.1 * x / float(chamber["MW_kg_mol"])


def _row(lid: str, kind: str, fraction: float, isp: float, inputs: dict, m: dict, note: str = "") -> dict:
    label = "ESTIMATE" if kind == "correlation" else ("user value" if kind == "user" else "analytic")
    return {"id": lid, "title": m["title"], "kind": kind, "label": label, "method": m["method"],
            "citation": m["source"], "verified": bool(m.get("verified")), "transcription": m.get("transcription", ""),
            "applies_to": m.get("applies_to", ""), "fraction": fraction, "dIsp_s": fraction * isp,
            "inputs": inputs, "note": note}


def _user(lid: str, cfg: Mapping[str, Any], isp: float, m: dict) -> dict:
    if cfg.get("mode") == "off":
        return _row(lid, "user", 0.0, isp, {"mode": "off"}, dict(m, method="Not applied (switched off by the user); " + m["method"]))
    v = _f(cfg, "value", lid, 0.0, 0.5)
    return _row(lid, "user", v, isp, {"mode": "user", "value": v},
                dict(m, method="User value (fraction of ideal vacuum Isp) in place of: " + m["method"]))


def build_up(ideal_values: Mapping[str, Any], inputs: Mapping[str, Any] | None = None) -> dict:
    """Loss rows and the delivered Isp for one ideal rocket point.

    ideal_values: Isp_vac_s, c_e_m_s, c_vac_m_s, cstar_m_s, eps, gamma, pc_Pa, ambient_p_Pa (result
    values of the thermo module plus the chamber and ambient pressures).
    inputs: per loss {"mode": ..., ...} (see DEFAULTS); anything left out takes its default.
    """
    ms = methods()
    try:
        isp = float(ideal_values["Isp_vac_s"])
        c_e, c_vac = float(ideal_values["c_e_m_s"]), float(ideal_values["c_vac_m_s"])
        cstar, eps = float(ideal_values["cstar_m_s"]), float(ideal_values["eps"])
        gamma, pc = float(ideal_values["gamma"]), float(ideal_values["pc_Pa"])
        pa = float(ideal_values.get("ambient_p_Pa", 101325.0))
    except (KeyError, TypeError, ValueError):
        raise LossError("NO_IDEAL_POINT", "the loss build-up needs a solved ideal point", fix="solve the point first") from None
    cfg = {k: {**DEFAULTS[k], **dict((inputs or {}).get(k) or {})} for k in ORDER}
    for k in ORDER:
        if cfg[k]["mode"] not in MODES[k]:
            raise LossError("BAD_MODE", f"{k}.mode must be one of {', '.join(MODES[k])}", field=f"{k}.mode")
    pc_psi = pc / PSI
    rows, warnings = [], []

    # divergence (analytic): lambda on the exit momentum only
    c = cfg["divergence"]
    if c["mode"] == "conical":
        a = _f(c, "half_angle_rad", "divergence", 0.0, math.radians(45.0))
        lam = (1.0 + math.cos(a)) / 2.0
        r = _row("divergence", "analytic", (1.0 - lam) * c_e / c_vac, isp, {"mode": "conical", "half_angle_rad": a}, ms["divergence"])
        r["factor"] = lam
    else:
        r = _user("divergence", c, isp, ms["divergence"])
    rows.append(r)

    # boundary layer (correlation)
    c = cfg["boundary_layer"]
    if c["mode"] == "correlation":
        k = ms["boundary_layer"]["constants"]
        dt = _f(c, "throat_diameter_m", "boundary_layer", 1e-4, 10.0)
        t = _f(c, "time_s", "boundary_layer", 0.0, 1e4)
        steel = c.get("nozzle") == "steel"
        c1, c2 = (k["C1_steel"], k["C2_steel"]) if steel else (k["C1"], k["C2"])
        x = pc_psi ** 0.8 / (dt / INCH) ** 0.2
        pct = c1 * x * (1.0 + 2.0 * math.exp(-c2 * x * t)) * (1.0 + k["eps_slope"] * (eps - k["eps_ref"]))
        r = _row("boundary_layer", "correlation", max(0.0, pct / 100.0), isp,
                 {"mode": "correlation", "throat_diameter_m": dt, "time_s": t, "nozzle": "steel" if steel else "ordinary",
                  "pc_Pa": pc, "eps": eps}, ms["boundary_layer"])
    else:
        r = _user("boundary_layer", c, isp, ms["boundary_layer"])
    rows.append(r)

    # kinetic (correlation): needs the frozen ideal Isp
    c = cfg["kinetic"]
    if c["mode"] == "correlation":
        k = ms["kinetic"]["constants"]
        fr = _f(c, "isp_frozen_s", "kinetic", 1.0, 1000.0, none_ok=True)
        if fr is None:
            r = _row("kinetic", "correlation", 0.0, isp, {"mode": "correlation", "isp_frozen_s": None, "pc_Pa": pc}, ms["kinetic"],
                     note="frozen Isp not given: loss taken as 0. Enter the frozen-flow Isp (it is filled in "
                          "automatically when the frozen model can be solved)")
            warnings.append("kinetic loss not included: no frozen-flow Isp for this point")
        else:
            gap = max(0.0, 1.0 - fr / isp)
            r = _row("kinetic", "correlation", k["fraction_of_gap"] * gap * k["p_ref_psia"] / pc_psi, isp,
                     {"mode": "correlation", "isp_frozen_s": fr, "pc_Pa": pc}, ms["kinetic"])
    else:
        r = _user("kinetic", c, isp, ms["kinetic"])
    rows.append(r)

    # two-phase (correlation)
    c = cfg["two_phase"]
    if c["mode"] == "correlation":
        k = ms["two_phase"]["constants"]
        xi = _f(c, "condensed_mol_per_100g", "two_phase", 0.0, 5.0)
        dt_in = _f(c, "throat_diameter_m", "two_phase", 1e-4, 10.0) / INCH
        lstar_in = _f(c, "lstar_m", "two_phase", 0.0, 1e3) / INCH
        dp = _f(c, "particle_um", "two_phase", 0.01, 1000.0, none_ok=True)
        dp_from = "user"
        if xi <= 0.0:
            frac, dp = 0.0, dp
            note = "no condensed products: loss is 0"
        else:
            if dp is None:
                kd = k["Dp"]
                dp = (kd["k"] * pc_psi ** (1.0 / 3.0) * xi ** (1.0 / 3.0) * (1.0 - math.exp(-kd["Lstar_coeff"] * lstar_in))
                      * (1.0 + kd["Dt_coeff"] * dt_in))
                dp_from = "correlation"
            high = xi >= k["xi_split"]
            c4 = k["C4_high"] if high else k["C4_low"]
            rws = k["rows"]
            if dt_in < rws[0]["Dt_max_in"]:
                rw = rws[0]
            elif dt_in <= rws[1]["Dt_max_in"]:
                rw = rws[1]
            elif dp < rws[2]["Dp_max_um"]:
                rw = rws[2]
            elif dp <= rws[3]["Dp_max_um"]:
                rw = rws[3]
            else:
                rw = rws[4]
            c3 = rw["C3_high"] if high else rw["C3_low"]
            pct = c3 * xi ** c4 * dp ** rw["C5"] / (pc_psi ** 0.15 * eps ** 0.08 * dt_in ** rw["C6"])
            frac = max(0.0, min(0.5, pct / 100.0))
            note = f"particle diameter {dp:.3g} um ({dp_from})"
        r = _row("two_phase", "correlation", frac, isp,
                 {"mode": "correlation", "condensed_mol_per_100g": xi, "particle_um": dp, "particle_from": dp_from,
                  "lstar_m": lstar_in * INCH, "throat_diameter_m": dt_in * INCH, "pc_Pa": pc, "eps": eps}, ms["two_phase"], note)
    else:
        r = _user("two_phase", c, isp, ms["two_phase"])
    rows.append(r)

    # erosion (analytic): area ratio falls as the throat opens at constant exit area
    c = cfg["erosion"]
    if c["mode"] == "analytic":
        d0 = _f(c, "throat_diameter_m", "erosion", 1e-4, 10.0)
        dm = _f(c, "throat_diameter_mean_m", "erosion", 1e-4, 10.0)
        if dm < d0:
            raise LossError("BAD_VALUE", "the mean throat diameter cannot be below the initial one", field="erosion.throat_diameter_mean_m")
        eps_mean = max(1.0, eps * (d0 / dm) ** 2)
        g = min(max(gamma, ideal.GAMMA_MIN), ideal.GAMMA_MAX)
        frac = max(0.0, 1.0 - ideal.cf_vac(eps_mean, g) / ideal.cf_vac(eps, g)) if dm > d0 else 0.0
        r = _row("erosion", "analytic", frac, isp,
                 {"mode": "analytic", "throat_diameter_m": d0, "throat_diameter_mean_m": dm, "eps": eps, "eps_mean": eps_mean,
                  "gamma": g}, ms["erosion"])
    else:
        r = _user("erosion", c, isp, ms["erosion"])
    rows.append(r)

    total = sum(r["fraction"] for r in rows)
    if total >= 1.0:
        raise LossError("LOSSES_TOO_LARGE", "the losses add up to more than the ideal impulse", fix="check the loss inputs")
    isp_del = isp * (1.0 - total)
    press = pa * eps * cstar / (pc * ideal.G0)               # pressure-thrust term at ambient, s
    press_sl = 101325.0 * eps * cstar / (pc * ideal.G0)
    return {
        "rows": rows, "total_fraction": total,
        "ideal": {"Isp_vac_s": isp, "Isp_amb_s": isp - press, "Isp_sl_s": isp - press_sl},
        "delivered": {"Isp_vac_s": isp_del, "Isp_amb_s": isp_del - press, "Isp_sl_s": isp_del - press_sl},
        "efficiency": 1.0 - total, "badge": "ESTIMATE", "method_id": METHOD_ID,
        "basis": "each loss is a fraction of the ideal vacuum specific impulse; fractions are summed",
        "left_out": LEFT_OUT, "warnings": warnings,
    }


def demo_build_up() -> dict:
    """A fixed case for checks and the help page: ideal constant-gamma point (gamma 1.2, 3000 K,
    25 g/mol, 6.9 MPa, area ratio 10) with every loss active."""
    g, pc, eps = 1.2, 6.9e6, 10.0
    nz = ideal.nozzle(g, pc, eps=eps, pa=101325.0)
    cs = ideal.cstar(3000.0, 0.025, g)
    vals = {"Isp_vac_s": nz["Cf_vac"] * cs / ideal.G0, "c_e_m_s": nz["Cf_mom"] * cs, "c_vac_m_s": nz["Cf_vac"] * cs,
            "cstar_m_s": cs, "eps": eps, "gamma": g, "pc_Pa": pc, "ambient_p_Pa": 101325.0}
    return build_up(vals, {
        "kinetic": {"isp_frozen_s": vals["Isp_vac_s"] * 0.97},
        "two_phase": {"condensed_mol_per_100g": 0.3, "lstar_m": 5.0, "throat_diameter_m": 0.05},
        "boundary_layer": {"throat_diameter_m": 0.05, "time_s": 2.0},
        "erosion": {"throat_diameter_m": 0.05, "throat_diameter_mean_m": 0.0515},
    })
