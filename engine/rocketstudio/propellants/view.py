"""What the Propellants page shows for one solved point (UI_SPEC 5.2 UX-PR2, UX-PR4): headline
numbers, the chamber/throat/exit table, species mole fractions and the data source used. The UI
only lays this out; every derived number (sea-level Isp, species order) is computed here.
Standard library only.
"""

from __future__ import annotations

from typing import Any, Mapping

from . import ideal, losses

SEA_LEVEL_PA = 101325.0
TOP_SPECIES = 15
STATION_ROWS = (("p_Pa", "Pressure", "pressure"), ("T_K", "Temperature", "temperature"),
                ("rho_kg_m3", "Density", "density"), ("M_kg_mol", "Molar mass", "molar_mass"),
                ("gamma_s", "Isentropic exponent", "ratio"), ("cp_J_kgK", "Specific heat cp", "number:J/(kg·K)"),
                ("a_m_s", "Sound speed", "speed"), ("mach", "Mach number", "mach"), ("eps", "Area ratio", "ratio"),
                ("mu_Pa_s", "Viscosity", "number:Pa·s"), ("k_W_mK", "Conductivity", "number:W/(m·K)"),
                ("Pr", "Prandtl number", "ratio"))
SOURCE_NAMES = {"cea": "NASA CEA", "table": "Embedded table", "screening": "Screening estimate"}


def isp_sea_level(values: Mapping[str, Any], pc: float) -> float | None:
    try:
        return (float(values["c_vac_m_s"]) - SEA_LEVEL_PA * float(values["eps"]) * float(values["cstar_m_s"]) / pc) / ideal.G0
    except (KeyError, TypeError, ValueError):
        return None


def _station_value(st: Mapping[str, Any], key: str) -> Any:
    frozen = bool(st.get("frozen"))
    if key == "cp_J_kgK":
        return st.get("cp_fr_J_kgK" if frozen else "cp_eq_J_kgK")
    if key == "k_W_mK":
        return st.get("k_fr_W_mK" if frozen else "k_eq_W_mK")
    if key == "Pr":
        return st.get("Pr_fr" if frozen else "Pr_eq")
    return st.get(key)


def point_view(values: Mapping[str, Any] | None, inputs: Mapping[str, Any] | None,
               credibility: list | None = None, warnings: list | None = None) -> dict:
    """View model of a solved thermo result ({} parts are empty when there is no result)."""
    if not values:
        return {"kpis": [], "stations": None, "species": [], "source": None, "losses_hint": {}}
    pc = float((inputs or {}).get("pc_Pa") or values["stations"]["chamber"]["p_Pa"])
    kind = str(values.get("source_kind") or "cea")
    cred = (credibility or [None])[0]
    badge = (cred or {}).get("badge") if isinstance(cred, Mapping) else None
    sl = isp_sea_level(values, pc)
    kpis = [
        {"id": "cstar", "label": "c*", "value": values.get("cstar_m_s"), "kind": "cstar"},
        {"id": "Tc", "label": "Chamber temperature", "value": values.get("Tc_K"), "kind": "temperature"},
        {"id": "Isp_vac", "label": "Isp vacuum", "value": values.get("Isp_vac_s"), "kind": "isp"},
        {"id": "Isp_sl", "label": "Isp sea level", "value": sl, "kind": "isp"},
        {"id": "gamma", "label": "γ", "value": values.get("gamma"), "kind": "ratio"},
        {"id": "M", "label": "Molar mass", "value": values.get("M_kg_mol"), "kind": "molar_mass"},
    ]
    st = values.get("stations") or {}
    cols = [st.get("chamber") or {}, st.get("throat") or {}, st.get("exit") or {}]
    rows = [{"key": key, "label": label, "kind": k.split(":")[0], "unit": k.split(":")[1] if ":" in k else None,
             "values": [_station_value(c, key) for c in cols]} for key, label, k in STATION_ROWS]
    names: dict[str, list] = {}
    for i, c in enumerate(cols):
        for sp, x in (c.get("mole_fractions") or {}).items():
            names.setdefault(sp, [0.0, 0.0, 0.0])[i] = x
    species = sorted(({"name": n.lstrip("*"), "chamber": v[0], "throat": v[1], "exit": v[2], "max": max(v)}
                      for n, v in names.items()), key=lambda r: -r["max"])
    for i, s in enumerate(species):
        s["trace"] = i >= TOP_SPECIES
    return {
        "kpis": kpis,
        "stations": {"columns": ["Chamber", "Throat", "Exit"], "rows": rows,
                     "frozen": [bool(c.get("frozen")) for c in cols]},
        "species": species, "species_top": TOP_SPECIES,
        "source": {"kind": kind, "name": SOURCE_NAMES.get(kind, kind), "label": str(values.get("source", "")),
                   "detail": str(values.get("source_detail", "")), "badge": badge},
        "performance": {"Cf_vac": values.get("Cf_vac"), "Cf_amb": values.get("Cf_amb"), "Isp_amb_s": values.get("Isp_amb_s"),
                        "pe_Pa": values.get("pe_Pa"), "Me": values.get("Me"), "Te_K": values.get("Te_K"), "eps": values.get("eps")},
        "losses_hint": {"condensed_mol_per_100g": losses.condensed_mol_per_100g(st.get("chamber"))},
        "warnings": list(warnings or []),
    }


def ideal_for_losses(values: Mapping[str, Any], inputs: Mapping[str, Any]) -> dict:
    """The ideal point the loss build-up starts from (rocketstudio.propellants.losses.build_up)."""
    return {"Isp_vac_s": values["Isp_vac_s"], "c_e_m_s": values["c_e_m_s"], "c_vac_m_s": values["c_vac_m_s"],
            "cstar_m_s": values["cstar_m_s"], "eps": values["eps"], "gamma": values["gamma"],
            "pc_Pa": float(inputs["pc_Pa"]), "ambient_p_Pa": float(inputs.get("ambient_p_Pa", SEA_LEVEL_PA))}
