"""Stored values of a hybrid burn (HYB-05; ADR-019 decision 10).

Layout follows the solid motor (`nominal.curves`, `nominal` summary, `hardware`) so the SOL-10 writers (rocketstudio.solid.export)
take a hybrid result unchanged (HYB-06, T20). The hybrid adds: `of_shift`, `peak_pc_instant`, `events`, `injector` (Dyer with SPI
and HEM), `tank`, `regression` (law, tested range, the span outside it), `thermo` (grid), `hazards` (HYB-09), `mass_balance`.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from ..core import credibility as cr
from ..solid.ballistics import motor_class
from . import hazards, n2o
from .motor import G0, N_BASE

CURVE_KEYS = ("t_s", "thrust_amb_N", "thrust_vac_N", "pc_Pa", "p_tank_Pa", "T_tank_K", "quality", "of", "regression_rate_m_s",
              "port_diameter_m", "mdot_ox_kg_s", "mdot_fuel_kg_s", "gox_kg_m2s", "cstar_m_s", "propellant_mass_kg",
              "m_oxidizer_kg", "injector_dp_Pa", "mdot_dyer_kg_s", "mdot_spi_kg_s", "mdot_hem_kg_s")
EFFECTS_LEFT_OUT = [
    "chamber filling and emptying transients (quasi-steady chamber; ignition is instantaneous)",
    "axial variation of regression rate and port diameter (one port-averaged flux)",
    "oxidizer enthalpy: the thermochemistry grid uses the library pair's N2O gas at 298.15 K; liquid injection lowers c* by about 1 %",
    "feed-line pressure loss, valve opening time and liquid inertia",
    "heat transfer between the tank fluid and its surroundings (the wall is adiabatic or a lumped heat capacity at the fluid temperature)",
    "thermal stratification in the tank (homogeneous equilibrium model)",
    "nozzle throat erosion and two-dimensional nozzle losses beyond the nozzle efficiency",
]

APART_LEFT_OUT = {                                                      # the same two lines for the tank with liquid and vapour apart
    EFFECTS_LEFT_OUT[4]: "heat from outside the tank's wall (the wall itself warms the liquid and the vapour)",
    EFFECTS_LEFT_OUT[5]: "layers of different temperature within the liquid and within the vapour, and the bubbles that lift the liquid as it boils",
}


def _apart(feed: Any) -> bool:
    return getattr(feed, "model_name", "") == "liquid_vapour_apart"


def _decimate(n: int, keep: set[int], max_points: int) -> list[int]:
    if n <= max_points:
        return list(range(n))
    stride = max(1, math.ceil(n / (max_points - len(keep) - 2)))
    idx = set(range(0, n, stride)) | keep | {n - 1}
    return sorted(idx)


def _level(r: Mapping[str, Any], V: float) -> float | None:
    """Liquid volume fraction of an N2O tank at one record (UX-HY3), from its liquid mass and the saturated liquid density."""
    ml, T = r.get("liquid_mass_kg"), r.get("T_tank_K")
    if ml is None or T is None:
        return None
    return min(ml / n2o.sat(T).rho_l / V, 1.0) if ml > 0.0 else 0.0


def _trapz(t: list[float], y: list[float]) -> float:
    return sum(0.5 * (y[i] + y[i + 1]) * (t[i + 1] - t[i]) for i in range(len(t) - 1))


def build(sim: Mapping[str, Any], d: Mapping[str, Any]) -> tuple[dict[str, Any], list[str], list[cr.CredibilityRecord]]:
    m, recs, events = sim["motor"], sim["records"], sim["events"]
    feed = m.feed
    t = [r["t_s"] for r in recs]
    tb = t[-1]
    warnings: list[str] = []
    # fuel remaining and propellant mass for the motor files
    fuel0 = m.rho_f * math.pi * (m.R_out ** 2 - m.R0 ** 2) * m.L
    ox0 = _ox_loaded(feed)
    ox_start = ox0 if ox0 is not None else recs[-1]["oxidizer_delivered_kg"]          # a regulated feed without a bottle: what the burn draws
    for r in recs:
        fuel_left = m.rho_f * math.pi * (m.R_out ** 2 - (0.5 * r["port_diameter_m"]) ** 2) * m.L
        ox_left = r["m_oxidizer_kg"] if r["m_oxidizer_kg"] is not None and math.isfinite(r["m_oxidizer_kg"]) \
            else max(ox_start - r["oxidizer_delivered_kg"], 0.0)
        r["propellant_mass_kg"] = max(fuel_left, 0.0) + max(ox_left, 0.0)
    thrust = [r["thrust_amb_N"] for r in recs]
    it = _trapz(t, thrust)
    it_vac = _trapz(t, [r["thrust_vac_N"] for r in recs])
    i_pk = max(range(len(recs)), key=lambda i: recs[i]["pc_Pa"])
    pk = recs[i_pk]
    y = sim["y_end"]
    fuel_used, ox_used = y[1], y[2]
    prop_used = fuel_used + ox_used
    ofs = [r["of"] for r in recs if r["mdot_fuel_kg_s"] > 0 and not r["flameout"]]
    pcs = [r["pc_Pa"] for r in recs]
    avg_thrust = it / tb if tb > 0 else 0.0
    keep = {i_pk} | {min(range(len(t)), key=lambda i: abs(t[i] - e["t_s"])) for e in events}
    idx = _decimate(len(recs), keep, int(m.s["max_points"]))
    curves = {k: [recs[i].get(k) for i in idx] for k in CURVE_KEYS}
    if feed.kind.startswith("n2o"):
        if _apart(feed):
            curves["T_vapour_K"] = [recs[i].get("T_vapour_K") for i in idx]
        curves["liquid_fraction"] = [_level(recs[i], feed.V) for i in idx]      # here the property table is already loaded
    nominal = {
        "curves": curves, "total_impulse_Ns": it, "total_impulse_vac_Ns": it_vac, "burn_time_s": tb, "average_thrust_N": avg_thrust,
        "peak_thrust_N": max(thrust), "pc_average_Pa": _trapz(t, pcs) / tb if tb > 0 else pcs[0], "pc_max_Pa": pk["pc_Pa"],
        "pc_ignition_Pa": recs[0]["pc_Pa"], "of_average": ox_used / fuel_used if fuel_used > 0 else None,
        "of_min": min(ofs) if ofs else None, "of_max": max(ofs) if ofs else None,
        "isp_s": it / (G0 * prop_used) if prop_used > 0 else None, "isp_vac_s": it_vac / (G0 * prop_used) if prop_used > 0 else None,
        "class": motor_class(it, avg_thrust), "oxidizer_used_kg": ox_used, "fuel_used_kg": fuel_used,
        "oxidizer_loaded_kg": ox0, "fuel_loaded_kg": fuel0, "oxidizer_residual_kg": (ox0 - ox_used) if ox0 is not None else None,
        "throat_area_m2": m.At, "exit_area_m2": m.Ae, "eps": m.eps, "port_diameter_initial_m": 2 * m.R0,
        "port_diameter_final_m": 2 * y[0], "web_remaining_m": m.R_out - y[0], "end_reason": sim["end_reason"],
        "liquid_runout_s": next((e["t_s"] for e in events if e["event"] == "liquid_runout"), None),
        "points_full": len(recs), "points_stored": len(idx),
    }
    peak = {"t_s": pk["t_s"], "pc_Pa": pk["pc_Pa"], "thrust_N": pk["thrust_amb_N"], "of": pk["of"], "p_tank_Pa": pk["p_tank_Pa"],
            "port_diameter_m": pk["port_diameter_m"], "mdot_ox_kg_s": pk["mdot_ox_kg_s"], "mdot_fuel_kg_s": pk["mdot_fuel_kg_s"],
            "gox_kg_m2s": pk["gox_kg_m2s"], "T_tank_K": pk["T_tank_K"]}
    of_shift = {"start": recs[0]["of"], "end": ofs[-1] if ofs else None, "min": nominal["of_min"], "max": nominal["of_max"],
                "average": nominal["of_average"], "at_peak_pc": pk["of"],
                "note": "O/F shifts because the port opens (Gox falls) while the fuel flow follows the burning surface"}
    # mass balance (V-HYB-02): oxidizer by trapezoid over every step vs the feed's own bookkeeping; fuel by port geometry vs the
    # integrated fuel flow; nozzle flow integral vs oxidizer + fuel
    ox_trap = _trapz(t, [r["mdot_ox_kg_s"] for r in recs])
    left = feed.mass(y[N_BASE:], tb)
    ox_book = (_ox_initial_mass(feed) - left) if math.isfinite(left) else ox_used
    fuel_geo = m.rho_f * math.pi * (y[0] ** 2 - m.R0 ** 2) * m.L
    mass_balance = {"oxidizer_feed_kg": ox_book, "oxidizer_trapezoid_kg": ox_trap, "ox_rel": abs(ox_book - ox_trap) / ox_book if ox_book else None,
                    "fuel_geometry_kg": fuel_geo, "fuel_integral_kg": fuel_used,
                    "fuel_rel": abs(fuel_geo - fuel_used) / fuel_geo if fuel_geo else None,
                    "nozzle_kg": y[3], "nozzle_rel": abs(y[3] - prop_used) / prop_used if prop_used else None,
                    "vapour_phase_included": bool(sim["phase"].get("vapour"))}
    # injector block (HYB-08): Dyer with SPI and HEM, at ignition and over the burn
    inj = None
    if getattr(feed, "two_phase", False):
        r0 = recs[0]
        inj = {"model": feed.model, "cd": feed.cd, "area_m2": feed.area, "models_shown": ["dyer", "spi", "hem"],
               "at_ignition": {"dyer_kg_s": r0["mdot_dyer_kg_s"], "spi_kg_s": r0["mdot_spi_kg_s"], "hem_kg_s": r0["mdot_hem_kg_s"],
                               "kappa": r0["kappa"], "dp_Pa": r0["injector_dp_Pa"], "upstream_Pa": r0["injector_upstream_Pa"]},
               "method": "Dyer NHNE (Dyer et al. 2007, Solomon 2011 form); SPI and HEM beside it; vapour phase: real-gas orifice"}
    elif feed.kind == "gox_regulated":
        inj = {"model": "compressible orifice (ideal-gas O2)", "cd": feed.cd, "area_m2": feed.area}
    tank = _tank_block(feed)
    tr = sim["tracker"]
    tw = tr.warning()
    if tw:
        warnings.append(tw)
    if m.law["oxidizer"] != getattr(feed, "oxidizer", m.pair.split("/")[0]):
        warnings.append(f"regression law {m.law['id']} was measured with {m.law['oxidizer']}; this motor's oxidizer is "
                        f"{getattr(feed, 'oxidizer', '?')}: the rate is an ESTIMATE")
    if m.pair.split("/")[0] != getattr(feed, "oxidizer", m.pair.split("/")[0]) and feed.kind != "constant":
        warnings.append(f"the propellant pair {m.pair} and the feed's oxidizer {feed.oxidizer} differ")
    if m.clamps:
        warnings.append("thermochemistry clamped at the grid edge for part of the burn (" + ", ".join(sorted(m.clamps)) + "): the values "
                        "there are the edge values")
    if any(r["backflow"] for r in recs):
        warnings.append("the chamber pressure reached the injector upstream pressure (backflow) during the burn")
    if feed.kind == "n2o_pressurant":
        warnings.append("pressurant-topped tank: the burn ends at liquid run-out (the gas phase after it is not modelled)")
    flags = hazards.evaluate(recs, feed.kind, d.get("hazard_limits"), getattr(feed, "m0", getattr(feed, "mn0", None)),
                             getattr(feed, "V", None), getattr(feed, "oxidizer", "N2O"))
    for f in flags:
        if f["raised"]:
            warnings.append(f"{f['id']} ({hazards.LABEL}): {f['condition']}; {f['detail']}")
    hw = _hardware(d, m, ox_start + fuel0)
    badge = cr.OUTSIDE if tr.outside else cr.VERIFIED
    law_ox = m.law["oxidizer"] == getattr(feed, "oxidizer", m.law["oxidizer"])
    if not law_ox:
        badge = cr.ESTIMATE
    creds = [
        cr.CredibilityRecord(method_id="hybrid.regression.single_port", badge=badge, validation_case="V-HYB-01",
                             reference=m.law["source"][:300], validated_range={"gox_kg_m2s": [m.law["gox_min_kg_m2s"], m.law["gox_max_kg_m2s"]]},
                             out_of_range=[tw] if tw else [], verification=["V-HYB-01", "V-HYB-02"],
                             input_sources={"law": m.law["id"] + (" (custom)" if m.law.get("custom") else " (data/regression_laws.json)")}),
        cr.CredibilityRecord(method_id="hybrid.thermo.grid", badge=cr.ESTIMATE, validation_case="V-HYB-07",
                             reference=f"NASA CEA grid {m.grid.summary().get('file')}", verification=["V-HYB-07"],
                             input_sources={"pair": m.pair}),
        cr.CredibilityRecord(method_id=f"hybrid.feed.{feed.kind}", badge=cr.ESTIMATE,
                             validation_case={"n2o_blowdown": "V-HYB-05"}.get(feed.kind),
                             verification=["V-HYB-02"], input_sources={"properties": n2o.backend_label()} if feed.kind.startswith("n2o") else {}),
    ]
    if getattr(feed, "two_phase", False):
        if _apart(feed):
            creds[-1] = cr.CredibilityRecord(method_id="hybrid.feed.n2o_blowdown_apart", badge=cr.ESTIMATE, validation_case="V-HYB-05",
                                             reference="Zilliac and Karabeyoglu 2005, AIAA 2005-3549, as written in Zimmerman et al. 2013, AIAA 2013-4045 (one published test)",
                                             verification=["V-HYB-02"], input_sources={"properties": n2o.backend_label()})
        creds.append(cr.CredibilityRecord(method_id="hybrid.injector.dyer", badge=cr.ESTIMATE, validation_case="V-HYB-04",
                                          reference="Waxman et al. 2013, AIAA 2013-3636 (one published injector)"))
    values = {
        "nominal": nominal, "peak_pc_instant": peak, "of_shift": of_shift, "events": events, "injector": inj, "tank": tank,
        "regression": {"law": {k: m.law[k] for k in ("id", "name", "oxidizer", "fuel", "a", "n", "units", "a_si", "gox_min_kg_m2s",
                                                    "gox_max_kg_m2s", "conditions", "source")}, "custom": bool(m.law.get("custom")),
                       "range_check": tr.as_dict(), "badge": badge},
        "thermo": dict(m.grid.summary(), pair=m.pair, combustion_efficiency=m.eta_c, nozzle_efficiency=m.eta_noz,
                       through="rocketstudio.hybrid.grid (NASA CEA, T1)"),
        "hazards": {"label": hazards.LABEL, "flags": flags, "limits": hazards.limits(d.get("hazard_limits"))},
        "mass_balance": mass_balance, "hardware": hw,
        "feed": {"kind": feed.kind, "oxidizer": getattr(feed, "oxidizer", None)},
        "effects_left_out": [APART_LEFT_OUT.get(e, e) if _apart(feed) else e for e in EFFECTS_LEFT_OUT],
        "methods": ["regression r = a Gox^n, one circular port (HYB-03)", "quasi-steady chamber, thermochemistry from the CEA grid (HYB-04)",
                    {"constant": "constant oxidizer flow",
                     "n2o_blowdown": "self-pressurising N2O tank, liquid and vapour apart, with vapour phase (HYB-02)" if _apart(feed) else "equilibrium self-pressurising N2O tank with vapour phase (HYB-02)",
                     "gox_regulated": "regulated GOX, compressible orifice", "n2o_pressurant": "pressurant-topped N2O tank"}[feed.kind],
                    "RK4, fixed step with event landing (PLAN 8.5)"],
        "solver": {"dt_s": m.s["dt_s"], "steps": len(recs) - 1, "seconds": sim["seconds"], "integrator": "RK4, fixed step, events landed"},
        "source": f"NASA CEA grid for {m.pair}; N2O properties: {n2o.backend_label()}" if feed.kind.startswith("n2o") else f"NASA CEA grid for {m.pair}",
    }
    return values, warnings, creds


def _ox_initial_mass(feed) -> float:
    k = feed.kind
    if k == "constant":
        return feed.mass0
    if k == "n2o_blowdown":
        return feed.m0
    if k == "n2o_pressurant":
        return feed.mn0
    return feed.mb0 if feed.Vb else math.nan


def _ox_loaded(feed) -> float | None:
    v = _ox_initial_mass(feed)
    return v if math.isfinite(v) else None


def _tank_block(feed) -> dict[str, Any] | None:
    k = feed.kind
    if k == "n2o_blowdown" and _apart(feed):
        return {"volume_m3": feed.V, "n2o_mass_kg": feed.m0, "temperature_K": feed.T0, "pressure_Pa": feed.p0, "quality": feed.x0,
                "liquid_volume_fraction": feed.liquid_fraction0, "wall_heat_capacity_J_K": feed.C_wall, "inner_diameter_m": feed.D, "height_m": feed.height,
                "evaporation_factor": feed.factor, "cd_vapour": feed.cd_vapour, "choice": feed.model_name,
                "model": "liquid and vapour apart: evaporation takes time, the liquid stays warmer than the vapour; then vapour with a discharge coefficient of its own"}
    if k == "n2o_blowdown":
        return {"volume_m3": feed.V, "n2o_mass_kg": feed.m0, "temperature_K": feed.T0, "pressure_Pa": feed.p0, "quality": feed.x0,
                "liquid_volume_fraction": feed.liquid_fraction0, "wall_heat_capacity_J_K": feed.C_wall,
                "model": "homogeneous equilibrium, saturated liquid drawn, then vapour"}
    if k == "n2o_pressurant":
        return {"volume_m3": feed.V, "n2o_mass_kg": feed.mn0, "temperature_K": feed.T, "pressure_Pa": feed.p_set,
                "vapour_pressure_Pa": feed.s.p, "liquid_volume_fraction": feed.liquid_fraction0, "pressurant_mode": feed.mode,
                "model": "liquid at the fill temperature, helium " + ("held at the set pressure" if feed.mode == "regulated" else "expanding isentropically")}
    if k == "gox_regulated":
        return {"regulated_pressure_Pa": feed.p_set, "bottle_volume_m3": feed.Vb, "bottle_pressure_Pa": getattr(feed, "pb0", None),
                "bottle_mass_kg": getattr(feed, "mb0", None)}
    return None


def _hardware(d: Mapping[str, Any], m, prop_mass: float) -> dict[str, Any]:
    hw = dict(d.get("hardware") or {})
    od = hw.get("outer_diameter_m") or 2.0 * m.R_out
    length = hw.get("length_m") or m.L
    dry = hw.get("dry_mass_kg")
    how = "entered" if dry is not None else "not given: the motor files carry the propellant mass only"
    return {"outer_diameter_m": float(od), "length_m": float(length), "dry_mass_kg": float(dry or 0.0), "dry_mass_from": how,
            "propellant_mass_kg": prop_mass, "loaded_mass_kg": float(dry or 0.0) + prop_mass,
            "designation": hw.get("designation") or "", "manufacturer": hw.get("manufacturer") or "",
            "length_from": "entered" if hw.get("length_m") else "grain length (tank and closures not included)"}
