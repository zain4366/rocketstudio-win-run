"""N2O hazard flags (HYB-09; ADR-019 decision 8), labelled "guidance — not a safety analysis".

The flags are screening rules with stated, editable conditions; each names its condition and the instant or span where it holds.
They are not a hazard analysis: nothing here models N2O decomposition kinetics, contamination, adiabatic compression on filling,
material compatibility or a vent system.

  HYB09-NEAR-CRITICAL     tank temperature >= near_critical_K (305 K default; critical point 309.52 K)
  HYB09-TANK-MEOP         tank pressure above the given maximum expected operating pressure (only when one is given)
  HYB09-LOW-INJECTOR-DP   injector pressure drop below min_injector_dp_fraction (0.20) of Pc while liquid flows
  HYB09-VAPOUR-PHASE      vapour N2O flowing through the injector while the motor burns (after liquid run-out)
  HYB09-BACKFLOW          chamber pressure at or above the injector upstream pressure
  HYB09-FILL-ULLAGE       at max_storage_K (303.15 K default) the liquid would fill more than max_liquid_fraction (0.95) of the tank
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Mapping

LABEL = "guidance — not a safety analysis"
DEFAULTS = {"near_critical_K": 305.0, "meop_Pa": None, "min_injector_dp_fraction": 0.20, "max_storage_K": 303.15,
            "max_liquid_fraction": 0.95}
IDS = ("HYB09-NEAR-CRITICAL", "HYB09-TANK-MEOP", "HYB09-LOW-INJECTOR-DP", "HYB09-VAPOUR-PHASE", "HYB09-BACKFLOW", "HYB09-FILL-ULLAGE")


def limits(given: Mapping[str, Any] | None) -> dict[str, Any]:
    out = dict(DEFAULTS)
    for k, v in (given or {}).items():
        if k in out and v is not None:
            out[k] = v
    return out


def _spans(recs: list[dict], pred) -> list[list[float]]:
    spans, start, last = [], None, None
    for r in recs:
        on = bool(pred(r))
        if on and start is None:
            start = r["t_s"]
        if not on and start is not None:
            spans.append([start, last])
            start = None
        last = r["t_s"]
    if start is not None:
        spans.append([start, last])
    return spans


def _flag(fid: str, condition: str, spans: list[list[float]], detail: str) -> dict[str, Any]:
    return {"id": fid, "raised": bool(spans), "condition": condition, "spans_s": spans, "detail": detail if spans else "",
            "label": LABEL}


def fill_liquid_fraction(n2o_mass: float, volume: float, T: float) -> float | None:
    """Liquid volume fraction of a two-phase fill at temperature T (None: liquid-full or beyond the table)."""
    from . import n2o
    try:
        s = n2o.sat(T)
    except n2o.N2OError:
        return None
    v = volume / n2o_mass
    x = (v - 1.0 / s.rho_l) / (1.0 / s.rho_v - 1.0 / s.rho_l)
    if x <= 0:
        return 1.0
    return n2o_mass * (1.0 - x) / s.rho_l / volume


def evaluate(recs: list[dict], kind: str, lim: Mapping[str, Any], n2o_mass: float | None = None, volume: float | None = None,
             oxidizer: str = "N2O") -> list[dict[str, Any]]:
    """The six flags for one burn (records as rocketstudio.hybrid.motor produces them)."""
    L = limits(lim)
    is_n2o = oxidizer == "N2O" and kind in ("n2o_blowdown", "n2o_pressurant")
    out = []
    tc = float(L["near_critical_K"])
    sp = _spans(recs, lambda r: is_n2o and r.get("T_tank_K") is not None and r["T_tank_K"] >= tc)
    out.append(_flag("HYB09-NEAR-CRITICAL", f"tank temperature >= {tc:g} K (N2O critical point 309.52 K)", sp,
                     "liquid and vapour densities converge and the vapour pressure climbs steeply near the critical point"))
    meop = L["meop_Pa"]
    sp = _spans(recs, lambda r: meop is not None and r.get("p_tank_Pa") is not None and r["p_tank_Pa"] > float(meop))
    out.append(_flag("HYB09-TANK-MEOP", f"tank pressure above the MEOP {float(meop):.4g} Pa" if meop else "tank pressure above the MEOP (none given)",
                     sp, "the tank runs above its stated maximum expected operating pressure"))
    fr = float(L["min_injector_dp_fraction"])
    sp = _spans(recs, lambda r: r.get("regime") == "liquid" and r.get("injector_dp_Pa") is not None and not r.get("flameout")
                and r["injector_dp_Pa"] < fr * r["pc_Pa"])
    out.append(_flag("HYB09-LOW-INJECTOR-DP", f"injector pressure drop below {fr:.0%} of Pc while liquid flows", sp,
                     "weak isolation of the feed from the chamber: a known path to feed-coupled instability and flame back toward the injector"))
    sp = _spans(recs, lambda r: is_n2o and r.get("regime") == "vapour" and not r.get("flameout") and r.get("mdot_ox_kg_s", 0) > 0)
    out.append(_flag("HYB09-VAPOUR-PHASE", "vapour N2O flowing through the injector while the motor burns (after liquid run-out)", sp,
                     "vapour-phase N2O is the decomposition-sensitive phase; hot gas near a vapour-filled feed"))
    sp = _spans(recs, lambda r: bool(r.get("backflow")))
    out.append(_flag("HYB09-BACKFLOW", "chamber pressure at or above the injector upstream pressure", sp,
                     "no forward pressure drop: hot gas can enter the feed"))
    mx, ms = float(L["max_liquid_fraction"]), float(L["max_storage_K"])
    lf = fill_liquid_fraction(n2o_mass, volume, ms) if (is_n2o and n2o_mass and volume) else None
    sp = [[0.0, 0.0]] if lf is not None and lf > mx else []
    f = _flag("HYB09-FILL-ULLAGE", f"liquid above {mx:.0%} of the tank volume at the maximum storage temperature {ms:g} K", sp,
              f"at {ms:g} K the liquid would fill {lf:.1%} of the tank: hydraulic over-pressure if it warms further" if lf else "")
    f["liquid_fraction_at_storage"] = lf
    out.append(f)
    return out


def raised(flags: Iterable[Mapping[str, Any]]) -> list[str]:
    return [f["id"] for f in flags if f.get("raised")]
