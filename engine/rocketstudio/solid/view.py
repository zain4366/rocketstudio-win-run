"""What the Solid Motor page shows (UX-SM1 to SM6), built from the solver's result and the project
inputs. The page draws these; it computes no motor numbers itself (T8 carry-over). Nothing here
runs fast marching: previews come from the port function, burning fronts from the stored result.

  defaults()        example motor, the grain shapes with their fields, the burn-rate records
  cross_section()   live preview of one segment's port (UX-SM1)
  section()         motor section to scale, parts with their dimensions (UX-SM2)
  review()          KPIs, class card, peak-pressure card, curves, events, targets, labels (UX-SM3)
  burnback()        stored fronts with their time, burning area and Kn against web (UX-SM4)
  shares()          what each segment gives: propellant, impulse, Kn, pressure and thrust (UX-SM8)
  port_flow()       core Mach number, port-to-throat ratio and mass flux of each segment, with the
                    guidance alert against the project's limits (UX-SM9)
  drawings()        the DXF entity lists with a title block (UX-SM6)
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np

from ..core.appinfo import app_ref, utc_now
from . import burnback as bb
from . import bore, burnrate, export, fmm, grains

ESTIMATE = "ESTIMATE"
PREVIEW_MAP = 192

_L, _N = "length", "ratio"
SHAPES: list[dict[str, Any]] = [
    {"id": "bates", "label": "BATES", "note": "Hollow cylinder burning on the core and both ends.",
     "fields": [("core_diameter_m", "Core diameter", _L, 0.022)]},
    {"id": "tubular", "label": "Tubular", "note": "Hollow cylinder with inhibited ends: burns on the core only.",
     "fields": [("core_diameter_m", "Core diameter", _L, 0.03)]},
    {"id": "star", "label": "Star", "note": "Star-shaped port.",
     "fields": [("points", "Points", "count", 6), ("tip_radius_m", "Tip radius", _L, 0.022), ("valley_radius_m", "Valley radius", _L, 0.009)]},
    {"id": "finocyl", "label": "Finocyl", "note": "Round core with radial fins.",
     "fields": [("core_diameter_m", "Core diameter", _L, 0.02), ("fins", "Fins", "count", 6), ("fin_width_m", "Fin width", _L, 0.004),
                ("fin_length_m", "Fin length", _L, 0.012)]},
    {"id": "moon", "label": "Moon burner", "note": "Round core set off the axis.",
     "fields": [("core_diameter_m", "Core diameter", _L, 0.02), ("core_offset_m", "Core offset", _L, 0.015)]},
    {"id": "c_slot", "label": "C-slot", "note": "One slot from the wall towards the axis.",
     "fields": [("slot_width_m", "Slot width", _L, 0.006), ("slot_offset_m", "Slot offset", _L, 0.005)]},
    {"id": "slotted", "label": "Slotted", "note": "Radial slots, with or without a round core.",
     "fields": [("slots", "Slots", "count", 4), ("slot_width_m", "Slot width", _L, 0.005), ("slot_length_m", "Slot length", _L, 0.025),
                ("core_diameter_m", "Core diameter", _L, 0.0)]},
    {"id": "end_burner", "label": "End burner", "note": "Solid cylinder burning on its aft face only.", "fields": []},
    {"id": "rod_tube", "label": "Rod and tube", "note": "Tube with a central rod of propellant on a support.",
     "fields": [("core_diameter_m", "Tube bore", _L, 0.05), ("rod_diameter_m", "Rod diameter", _L, 0.03),
                ("support_diameter_m", "Rod support diameter", _L, 0.006)]},
    {"id": "custom", "label": "Custom (DXF)", "note": "Port outline imported from a DXF file.", "fields": []},
]


def _shape_rows() -> list[dict]:
    return [{"id": s["id"], "label": s["label"], "note": s["note"],
             "fields": [{"key": k, "label": lab, "quantity": q, "default": d} for k, lab, q, d in s["fields"]]} for s in SHAPES]


def default_motor() -> dict[str, Any]:
    """A small BATES motor on the library's KNSB record: a starting point, clearly an example."""
    seg = {"shape": "bates", "outer_diameter_m": 0.05, "length_m": 0.085, "core_diameter_m": 0.018, "inhibited": {}}
    return {"mode": "grain",
            "propellant": {"name": "KNSB", "library_id": "KNSB", "density_kg_m3": 1841.0, "burn_rate": {"library_id": "KNSB (Nakka)"}},
            "segments": [dict(seg), dict(seg)],
            "nozzle": {"throat_diameter_m": 0.0095, "exit_diameter_m": 0.024, "half_angle_rad": math.radians(15.0), "efficiency": 1.0},
            "ambient_p_Pa": 101325.0,
            "sizing": {"total_impulse_Ns": 600.0, "burn_time_s": 1.5, "max_pc_Pa": 6.0e6, "grain_od_m": 0.05}}


def defaults() -> dict[str, Any]:
    laws = []
    for lid, rec in sorted(burnrate.library().items()):
        rs = rec.get("ranges") or []
        laws.append({"id": lid, "name": rec.get("name", lid), "available": rec.get("status") != "unavailable",
                     "reason": rec.get("reason", ""), "source": rec.get("source", ""), "ranges": len(rs),
                     "unverified_ranges": sum(1 for r in rs if not r.get("verified")),
                     "sigma_p_per_K": rec.get("sigma_p_per_K"), "note": rec.get("note", "")})
    return {"inputs": default_motor(), "shapes": _shape_rows(), "burn_rates": laws,
            "note": "Example values to start from; replace them with your motor."}


# ----------------------------------------------------------------------------- previews

def _err(exc: Exception) -> dict[str, str]:
    f = getattr(exc, "as_dict", None)
    return f() if callable(f) else {"code": "BAD_VALUE", "message": str(exc), "why": "", "fix": "", "field": ""}


def _flat(lines) -> list[dict]:
    return [{"p": [round(v, 7) for pt in ln for v in pt]} for ln in lines]


def cross_section(seg: Mapping[str, Any]) -> dict[str, Any]:
    """Initial port of one segment for the live preview: circles and polylines in metres."""
    out: dict[str, Any] = {"shape": seg.get("shape"), "outer_radius_m": None, "outline": [], "inert": [], "note": "", "error": None,
                           "inhibited": {"forward": False, "aft": False, "port": False}, "web_m": None}
    try:
        od = float(seg.get("outer_diameter_m") or 0.0)
        out["outer_radius_m"] = 0.5 * od if od > 0 else None
        s = grains.validate(seg)
    except Exception as exc:  # noqa: BLE001 - shown next to the field
        out["error"] = _err(exc)
        return out
    out["inhibited"] = dict(s["inhibited"])
    if s["shape"] == "end_burner":
        out["note"] = "End burner: no port; the aft end face burns back along the axis."
        out["web_m"] = s["length_m"]
        return out
    circ, lines = grains.circles(s), grains.outline(s)
    if s["shape"] == "rod_tube" and s["support_diameter_m"] > 0:
        circ = circ[:2]
        out["inert"] = [{"c": [0.0, 0.0, 0.5 * s["support_diameter_m"]]}]
    if not circ and not lines:
        lines = bb.port_outline(s, PREVIEW_MAP)
        out["note"] = f"Outline traced on a {PREVIEW_MAP} x {PREVIEW_MAP} preview map; the solver uses its own map."
    out["outline"] = [{"c": [float(c[0]), float(c[1]), float(c[2])]} for c in circ] + _flat(lines)
    w = grains.web_2d(s)
    out["web_m"] = w
    return out


def _dim(value, quantity="length") -> dict:
    return {"value": value, "quantity": quantity}


class _Names(dict):
    def __missing__(self, key):
        return f"{key} (not in the motor's list)"


def propellant_names(inputs: Mapping[str, Any]) -> dict[str | None, str]:
    """{propellant_key: name} of a motor that lists other propellants (SOL-14); {} for any other."""
    more = inputs.get("more_propellants") or []
    if not more:
        return {}
    from .motor import propellant_name
    return _Names({None: propellant_name(inputs.get("propellant") or {}), **{p.get("key"): propellant_name(p) for p in more}})


def section(inputs: Mapping[str, Any], values: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Longitudinal section to scale: case, segments (with inhibited faces) and nozzle as parts
    with the dimensions shown on hover. x from the forward end, r radial, metres."""
    parts: list[dict] = []
    x, rmax, errors = 0.0, 0.0, []
    names = propellant_names(inputs)
    keys = {k: i for i, k in enumerate(names)}
    for i, seg in enumerate(inputs.get("segments") or []):
        try:
            s = grains.validate(seg)
        except Exception as exc:  # noqa: BLE001
            errors.append(dict(_err(exc), segment=i))
            continue
        R, L = 0.5 * s["outer_diameter_m"], s["length_m"]
        rmax = max(rmax, R)
        inner: list[float] = []
        if s["shape"] in ("bates", "tubular", "finocyl", "moon") or (s["shape"] == "slotted" and s["core_diameter_m"] > 0):
            inner = [0.5 * s["core_diameter_m"]]
        elif s["shape"] == "rod_tube":
            inner = [0.5 * s["core_diameter_m"], 0.5 * s["rod_diameter_m"]]
        elif s["shape"] == "star":
            inner = [s["valley_radius_m"]]
        dims = {"Outer diameter": _dim(s["outer_diameter_m"]), "Length": _dim(L)}
        for sh in SHAPES:
            if sh["id"] == s["shape"]:
                for k, lab, q, _d in sh["fields"]:
                    dims[lab] = _dim(s.get(k), q)
        row = (values or {}).get("geometry", {}).get("segments", [])
        if i < len(row):
            dims["Web"] = _dim(row[i]["web_m"])
        if names:                                                # SOL-14 (T21a): only a motor that lists other propellants
            dims["Propellant"] = {"text": names[seg.get("propellant_key")]}
        parts.append({"kind": "segment", "index": i, "label": f"Segment {i + 1}: {next(sh['label'] for sh in SHAPES if sh['id'] == s['shape'])}",
                      "shape": s["shape"], "x0_m": x, "x1_m": x + L, "r_m": R, "inner_r_m": inner,
                      "offset_m": s.get("core_offset_m", 0.0) if s["shape"] == "moon" else 0.0, "inhibited": dict(s["inhibited"]),
                      "dimensions": dims, **({"propellant": names[seg.get("propellant_key")], "propellant_index": keys.get(seg.get("propellant_key"), 0)} if names else {})})
        x += L
    grain_len = x
    case = inputs.get("case")
    if case:
        ri, t = 0.5 * float(case["inner_diameter_m"]), float(case["wall_thickness_m"])
        rmax = max(rmax, ri + t)
        parts.insert(0, {"kind": "case", "label": f"Case{': ' + case['material'] if case.get('material') else ''}", "x0_m": 0.0, "x1_m": grain_len,
                         "r_inner_m": ri, "r_outer_m": ri + t,
                         "dimensions": {"Inner diameter": _dim(2 * ri), "Wall thickness": _dim(t), "Length shown": _dim(grain_len)}})
    nz = inputs.get("nozzle")
    length = grain_len
    if nz and nz.get("throat_diameter_m") and nz.get("exit_diameter_m"):
        rt, re_ = 0.5 * float(nz["throat_diameter_m"]), 0.5 * float(nz["exit_diameter_m"])
        a = float(nz.get("half_angle_rad", math.radians(15.0)))
        r_in = max((p["r_m"] for p in parts if p["kind"] == "segment"), default=max(2.0 * rt, re_))
        conv = max(r_in - rt, 0.0)
        div = (re_ - rt) / math.tan(a) if a > 1e-6 else 0.0
        wall = [[grain_len, r_in], [grain_len + conv, rt], [grain_len + conv + div, re_]]
        parts.append({"kind": "nozzle", "label": "Nozzle", "wall": wall, "x_throat_m": grain_len + conv,
                      "dimensions": {"Throat diameter": _dim(2 * rt), "Exit diameter": _dim(2 * re_), "Half angle": _dim(a, "angle"),
                                     "Expansion ratio": _dim((re_ / rt) ** 2, "ratio")},
                      "note": "Drawn with a 45 degree convergent; the Nozzle page holds the contour."})
        length = grain_len + conv + div
        rmax = max(rmax, re_)
    return {"parts": parts, "length_m": length, "grain_length_m": grain_len, "radius_m": rmax, "errors": errors}


# ----------------------------------------------------------------------------- review

def _cred_for(cred: list[Mapping[str, Any]], method_id: str, reference: str) -> dict:
    for c in cred or []:
        if c.get("method_id") == method_id:
            return dict(c)
    return {"method_id": method_id, "badge": ESTIMATE, "validation_case": None, "reference": reference, "error": {}, "tolerance": {},
            "validated_range": {}, "out_of_range": [], "verification": [], "input_sources": {}}


def unverified_items(values: Mapping[str, Any], cred: list[Mapping[str, Any]]) -> list[dict]:
    """Things in this result whose numbers or formulas have not been checked against their source
    (verified: false in the data, T8 open issues). Shown with a badge, never as verified."""
    out = []
    by = values.get("by_segment") or {}
    laws = [p["burn_rate"] for p in by["propellants"]] if by.get("mixed") else [values.get("burn_rate") or {}]
    seen: set[str] = set()
    for br in laws:
        ranges = br.get("ranges") or []
        bad = [r for r in ranges if r.get("verified") is False]
        if not bad or str(br.get("id")) in seen:
            continue
        seen.add(str(br.get("id")))
        c = _cred_for(cred, "solid.ballistics.quasi_steady", str(br.get("source", ""))[:300])
        c["input_sources"] = dict(c.get("input_sources") or {}, **{"burn rate": f"{br.get('id')}: {str(br.get('source', ''))[:240]}"})
        out.append({"item": "burn-rate ranges", "title": "Burn-rate ranges not checked at source", "verified": False, "shown_as_verified": False,
                    "note": f"{len(bad)} of {len(ranges)} pressure ranges of the record {br.get('id')} were written from memory of the "
                            "source table and have not been compared with it. Compare them with the source before relying on the result.",
                    "credibility": c})
    er = values.get("erosive") or {}
    if er.get("status") == "screened":
        out.append({"item": "erosive screening", "title": "Erosive screening formula not checked at source", "verified": False,
                    "shown_as_verified": False,
                    "note": "The Mukunda and Paul correlation was written from memory of the paper and has not been compared with it. "
                            "It is a screening value; chamber pressure is not corrected for it.",
                    "credibility": _cred_for(cred, "solid.erosive.mukunda_paul", str(er.get("method", ""))[:300])})
    ret = (values.get("case") or {}).get("retention")
    if ret:
        out.append({"item": "retention screening", "title": "Retention formulas not checked at source", "verified": False,
                    "shown_as_verified": False,
                    "note": "The bolt and snap-ring formulas were written from memory of Shigley's Mechanical Engineering Design and have "
                            "not been compared with the text. Hand formulas without stress concentration.",
                    "credibility": _cred_for(cred, "solid.case.retention", "Budynas and Nisbett, Shigley's Mechanical Engineering Design")})
    return out


TARGET_LABELS = {"total_impulse_Ns": ("Total impulse", "impulse"), "burn_time_s": ("Burn time", "time"),
                 "max_pc_Pa": ("Peak chamber pressure", "pressure"), "grain_od_m": ("Grain outer diameter", "length")}


def _targets(values: Mapping[str, Any]) -> list[dict] | None:
    sz = values.get("sizing")
    if not sz:
        return None
    rows = []
    for c in sz["comparison"]:
        dev = abs(c["deviation"])
        state = "met" if c["met"] else ("close" if dev <= 0.10 and c["target"] != "max_pc_Pa" else "missed")
        lab, q = TARGET_LABELS.get(c["target"], (c["target"], "ratio"))
        rows.append({"target": c["target"], "label": lab, "quantity": q, "asked": c["asked"], "result": c["result"],
                     "deviation": c["deviation"], "state": state, "note": c.get("note", "")})
    return rows


def _names_of(values: Mapping[str, Any]) -> list[str]:
    """Name of every propellant of the result, told apart when two carry the same one."""
    names = [p["name"] for p in values["by_segment"]["propellants"]]
    return [f"{n} ({p['key'] or 'first'})" if names.count(n) > 1 else n for n, p in zip(names, values["by_segment"]["propellants"])]


def shares(values: Mapping[str, Any]) -> dict[str, Any] | None:
    """UX-SM8 (SOL-14): the Review tab's table and curves by segment. None for a result made before T21a."""
    by = values.get("by_segment")
    if not by:
        return None
    names, c = _names_of(values), by["curves"]
    m0 = sum(r["propellant_mass_kg"] for r in by["segments"])
    rows = [{"segment": r["segment"], "shape": g["shape"], "propellant": names[r["propellant"]], "propellant_index": r["propellant"],
             "propellant_mass_kg": r["propellant_mass_kg"], "mass_fraction": r["propellant_mass_kg"] / m0, "total_impulse_Ns": r["total_impulse_Ns"],
             "impulse_fraction": r["impulse_fraction"], "t_burnout_s": r["t_burnout_s"], "kn_initial": r["kn_initial"], "kn_max": r["kn_max"],
             "core_mach_max": (r["core"] or {}).get("mach_max"), "unburnt_kg": r["unburnt_kg"]}
            for r, g in zip(by["segments"], values["geometry"]["segments"])]
    share = [np.asarray(s, dtype=float) for s in c["share"]]
    pc, f = np.asarray(c["pc_Pa"], dtype=float), np.asarray(c["thrust_amb_N"], dtype=float)
    props = []
    for k, p in enumerate(by["propellants"]):
        mine = [r for r in rows if r["propellant_index"] == k]
        props.append({"name": names[k], "key": p["key"], "segments": p["segments"], "density_kg_m3": p["density_kg_m3"], "propellant_mass_kg": p["propellant_mass_kg"],
                      "impulse_fraction": sum(r["impulse_fraction"] for r in mine),
                      "thermo_source": (p.get("thermo") or values["thermo"])["source"], "badge": (p.get("thermo") or values["thermo"])["badge"]})
    return {"mixed": by["mixed"], "segments": rows, "propellants": props,
            "curves": {"t_s": c["t_s"], "kn": c["kn"], "pc_Pa": [(s * pc).tolist() for s in share], "thrust_amb_N": [(s * f).tolist() for s in share]},
            "method": by["methods"]["shares"], "mixture": by["methods"].get("mixture")}


def port_flow(values: Mapping[str, Any] | None, status: str, limit: Mapping[str, Any]) -> dict[str, Any]:
    """UX-SM9 (SOL-15): the flow down the bore, from the stored result; `limit`: the project's core_mach limits (recovery/limits.resolve_solid)."""
    out: dict[str, Any] = {"status": status, "stale": status == "stale", "solved": bool(values), "segments": [], "curves": None, "alert": None, "badge": None,
                           "thermo_source": None, "method": "", "burn_time_s": None, "t_ignition_s": None, "t_web_burnout_s": None}
    if not values:
        return out
    by, n = values.get("by_segment"), values["nominal"]
    out.update(alert=bore.alert(by, limit), badge=values.get("badge", ESTIMATE), thermo_source=values.get("source"), burn_time_s=n["burn_time_s"],
               t_ignition_s=n["t_ignition_s"], t_web_burnout_s=n["t_web_burnout_s"])
    if not by:
        return out
    names = _names_of(values)
    level = {a["segment"]: a for a in out["alert"]["segments"]}
    for r, g in zip(by["segments"], values["geometry"]["segments"]):
        a = level.get(r["segment"], {})
        out["segments"].append(dict(segment=r["segment"], shape=g["shape"], propellant=names[r["propellant"]], length_m=g["length_m"], core=r["core"],
                                    level=a.get("level", "na"), above=a.get("above", [])))
    out["curves"] = {k: by["curves"][k] for k in ("t_s", "core_mach", "port_to_throat", "mass_flux_kg_m2s")}
    out["method"] = by["methods"]["mach"]
    return out


def review(values: Mapping[str, Any] | None, inputs: Mapping[str, Any] | None, credibility: list[Mapping[str, Any]],
           warnings: list[str], status: str, core_limit: Mapping[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"status": status, "stale": status == "stale", "mode": (inputs or {}).get("mode"), "badge": None,
                           "thermo_source": None, "kpis": [], "class": None, "peak": None, "curves": None, "events": [], "targets": None,
                           "warnings": list(warnings or []), "unverified": [], "credibility": list(credibility or []), "case": None,
                           "erosive": None, "temperature": None, "proposal": None, "separation": None, "notes": [], "by_segment": None, "core_mach": None}
    if not values:
        return out
    n = values["nominal"]
    c = n["curves"]
    out.update(badge=values.get("badge", ESTIMATE), thermo_source=values.get("source"), mode=values.get("mode"),
               thermo_note=values.get("thermo_note"), source_kind=values.get("source_kind"))
    out["kpis"] = [
        {"id": "total_impulse", "label": "Total impulse", "value": n["total_impulse_Ns"], "kind": "impulse"},
        {"id": "average_thrust", "label": "Average thrust", "value": n["average_thrust_N"], "kind": "thrust"},
        {"id": "burn_time", "label": "Burn time", "value": n["burn_time_s"], "kind": "time"},
        {"id": "pc_max", "label": "Peak chamber pressure", "value": n["pc_max_Pa"], "kind": "pressure"},
        {"id": "isp", "label": "Specific impulse", "value": n["isp_s"], "kind": "isp"},
        {"id": "propellant_mass", "label": "Propellant mass", "value": n["propellant_mass_kg"], "kind": "mass"},
    ]
    out["class"] = dict(n["class"], average_thrust_N=n["average_thrust_N"],
                        note="Letter from total impulse, number is the average thrust in newtons.")
    pk = n["peak_pressure_instant"]
    out["peak"] = {"t_s": pk["t_s"], "pc_Pa": pk["pc_Pa"], "burn_rate_m_s": pk["burn_rate_m_s"], "kn": pk["kn"], "thrust_N": pk["thrust_N"],
                   "kn_initial": n["kn_initial"], "kn_max": n["kn_max"], "port_to_throat_initial": n["port_to_throat_initial"],
                   "mass_flux_max_kg_m2s": n["mass_flux_max_kg_m2s"]}
    out["events"] = [{"id": "ignition_end", "label": "Ignition ends", "t_s": n["t_ignition_s"]},
                     {"id": "peak_pressure", "label": "Peak pressure", "t_s": pk["t_s"]},
                     {"id": "web_burnout", "label": "Web burnout, tail-off starts", "t_s": n["t_web_burnout_s"]}]
    curves = {k: c[k] for k in ("t_s", "thrust_amb_N", "thrust_vac_N", "pc_Pa", "kn", "web_m")}
    # Hot and cold runs on the nominal time base, so the page can draw them on one axis without
    # computing anything; past their own end they hold their last value (ambient, no thrust).
    tn = np.asarray(c["t_s"], dtype=float)
    for name in ("hot", "cold"):
        if values.get(name):
            hc = values[name]["curves"]
            th = np.asarray(hc["t_s"], dtype=float)
            curves[name] = {"t_s": hc["t_s"], "pc_Pa": hc["pc_Pa"], "thrust_amb_N": hc["thrust_amb_N"],
                            "on_nominal_t": {"pc_Pa": np.interp(tn, th, np.asarray(hc["pc_Pa"], dtype=float)).tolist(),
                                             "thrust_amb_N": np.interp(tn, th, np.asarray(hc["thrust_amb_N"], dtype=float)).tolist(),
                                             "beyond_end": bool(th[-1] > tn[-1] + 1e-12),
                                             "end_s": float(th[-1])},
                            "grain_temperature_K": values[name].get("grain_temperature_K")}
    out["curves"] = curves
    out["targets"] = _targets(values)
    if values.get("sizing"):
        sz = values["sizing"]
        out["proposal"] = {"segments": sz["proposal"].get("segments"), "throat_diameter_m": sz["proposal"].get("throat_diameter_m"),
                           "exit_diameter_m": sz["proposal"].get("exit_diameter_m"), "core_diameter_m": sz["proposal"].get("core_diameter_m"),
                           "segment_length_m": sz["proposal"].get("segment_length_m"), "all_met": sz["all_met"], "limits": sz["limits"],
                           "grain_type": sz["grain_type"], "method": sz["method"]}
    out["unverified"] = unverified_items(values, credibility)
    out["case"], out["erosive"], out["temperature"] = values.get("case"), values.get("erosive"), values.get("temperature")
    out["separation"] = n.get("separation")
    out["by_segment"] = shares(values)                                    # SOL-14 (T21a)
    if core_limit is not None:
        out["core_mach"] = bore.alert(values.get("by_segment"), core_limit)      # SOL-15 (T21a), against the limits in force now
    out["summary"] = {k: n[k] for k in ("isp_vac_s", "total_impulse_vac_Ns", "peak_thrust_N", "pc_average_Pa", "cstar_effective_m_s",
                                         "cf_vac_delivered", "expansion_ratio", "volumetric_loading", "lstar_mean_m", "port_mach_max",
                                         "propellant_unburnt_kg", "t_ignition_s", "t_tailoff_s")}
    return out


# ----------------------------------------------------------------------------- burnback

def burnback(values: Mapping[str, Any] | None, status: str = "solved") -> dict[str, Any]:
    """Stored fronts with the time each was reached (from the nominal web history), and the
    burning area and Kn against web. No fast marching: `fmm_calls` is the number this call made."""
    before = fmm.CALLS
    out: dict[str, Any] = {"status": status, "stale": status == "stale", "sets": [], "segments": [], "plots": None, "badge": None,
                           "thermo_source": None, "burn_time_s": None, "web_end_m": None, "fmm_calls": 0, "note": ""}
    if not values:
        return out
    geo, nom = values["geometry"], values["nominal"]
    t, w = np.asarray(nom["curves"]["t_s"], dtype=float), np.asarray(nom["curves"]["web_m"], dtype=float)
    w_mono = np.maximum.accumulate(w)
    t_burnout = float(nom["t_web_burnout_s"])

    def add(s: Mapping[str, Any], time_of, **more: Any) -> None:
        levels = []
        for web, front in zip(s["web_m"], s["fronts"]):
            levels.append({"web_m": web, "t_s": min(time_of(web), float(nom["burn_time_s"])), "lines": front})
        levels[0]["t_s"] = 0.0
        out["sets"].append({"shape": s["shape"], "method": s["method"], "map_size": s.get("map_size"), "backend": s.get("backend"),
                            "outer_radius_m": s["outer_radius_m"], "inert_radius_m": s.get("inert_radius_m", 0.0), "levels": levels, **more})
    sets = (geo.get("contours") or {}).get("sets", [])
    by = values.get("by_segment") or {}
    if by.get("mixed"):
        return _burnback_mixed(values, out, sets, add, before)
    for s in sets:
        add(s, lambda web: float(np.interp(web, w_mono, t)) if web < w_mono[-1] else t_burnout)
    out["segments"] = [{"index": i, "shape": r["shape"], "contour_set": r.get("contour_set"), "web_m": r["web_m"], "length_m": r["length_m"],
                        "burnback": r["burnback"]} for i, r in enumerate(geo["segments"])]
    out["plots"] = dict(geo["burnback"])
    out["plots"]["t_of_web_s"] = [float(np.interp(x, w_mono, t)) if x is not None else None for x in geo["burnback"]["web_m"]]
    out.update(badge=values.get("badge", ESTIMATE), thermo_source=values.get("source"), burn_time_s=nom["burn_time_s"],
               web_end_m=geo["web_end_m"], levels=(geo.get("contours") or {}).get("levels"), map_size=geo.get("map_size"),
               web_steps=geo.get("web_steps"),
               note=f"Fronts stored by the solver at {(geo.get('contours') or {}).get('levels')} equal web steps; "
                    f"the plots use all {geo.get('web_steps')} web steps.")
    out["fmm_calls"] = fmm.CALLS - before
    return out


def _burnback_mixed(values: Mapping[str, Any], out: dict[str, Any], sets: list, add, before: int) -> dict[str, Any]:
    """SOL-14 (T21a): the same cross-section burns through sooner in a faster propellant, so every pair of cross-section and propellant is a set of
    fronts with its own times."""
    geo, nom, by = values["geometry"], values["nominal"], values["by_segment"]
    names, t = _names_of(values), np.asarray(by["curves"]["t_s"], dtype=float)
    pairs: dict[tuple, int] = {}

    def clock(k: int):
        w = np.maximum.accumulate(np.asarray(by["curves"]["web_m"][k], dtype=float))
        last = int(np.searchsorted(w, w[-1] * (1.0 - 1e-6)))              # the instant its web stops growing
        return lambda web: float(np.interp(web, w[: last + 1], t[: last + 1]))
    for i, (r, seg) in enumerate(zip(geo["segments"], by["segments"])):
        pair = (r.get("contour_set"), seg["propellant"])
        if pair[0] is not None and pair not in pairs:
            pairs[pair] = len(out["sets"])
            add(sets[pair[0]], clock(pair[1]), propellant=names[pair[1]])
        out["segments"].append({"index": i, "shape": r["shape"], "contour_set": pairs.get(pair), "web_m": r["web_m"], "length_m": r["length_m"],
                                "burnback": r["burnback"], "propellant": names[seg["propellant"]], "t_burnout_s": seg["t_burnout_s"]})
    g = dict(geo["burnback"])
    out["plots"] = {k: g[k] for k in ("web_m", "burning_area_m2", "kn")}
    out["plots"]["t_of_web_s"] = g["t_s"]
    levels = (geo.get("contours") or {}).get("levels")
    out.update(mixed=True, badge=values.get("badge", ESTIMATE), thermo_source=values.get("source"), burn_time_s=nom["burn_time_s"], web_end_m=geo["web_end_m"],
               levels=levels, map_size=geo.get("map_size"), web_steps=geo.get("web_steps"),
               note=f"Fronts stored by the solver at {levels} equal web steps, with the time each propellant reached them. The plots follow {g['from']}.")
    out["fmm_calls"] = fmm.CALLS - before
    return out


# ----------------------------------------------------------------------------- drawings

def _points(entities) -> int:
    return sum(len(e[1]) if e[0] == "polyline" else 2 if e[0] == "line" else 1 for e in entities)


def _bounds(entities) -> list[float]:
    xs, ys = [], []
    for e in entities:
        if e[0] == "polyline":
            xs += [p[0] for p in e[1]]
            ys += [p[1] for p in e[1]]
        elif e[0] == "line":
            xs += [e[1], e[3]]
            ys += [e[2], e[4]]
        elif e[0] == "circle":
            xs += [e[1] - e[3], e[1] + e[3]]
            ys += [e[2] - e[3], e[2] + e[3]]
    return [min(xs), min(ys), max(xs), max(ys)] if xs else [0.0, 0.0, 0.0, 0.0]


def title_block(project_name: str, drawing: str, status: str, revision: int | str = 1) -> dict[str, str]:
    a = app_ref()
    return {"project": project_name or "Untitled", "drawing": drawing, "scale": "1:1 in the file (shown to fit)", "units": "mm",
            "date": utc_now()[:10], "revision": str(revision), "state": "Stale: inputs changed since the last solve" if status == "stale" else
            "Solved" if status == "solved" else "Not solved", "app": f"{a['name']} {a['version']}", "badge": ESTIMATE}


def entity_rows(entities) -> list[list]:
    """Entity tuples as JSON rows: ["line", x1, y1, x2, y2, layer], ["circle", x, y, r, layer],
    ["polyline", [[x, y], ...], closed, layer]. Metres."""
    return [list(e) for e in entities]


def drawings(inputs: Mapping[str, Any], values: Mapping[str, Any] | None, project_name: str, status: str,
             revision: int | str = 1) -> dict[str, Any]:
    out = []
    for did, title, ents in (("section", "Motor section", export.section_entities(inputs)),
                             ("port", "Port cross-sections", export.port_entities(inputs))):
        out.append({"id": did, "title": title, "entities": entity_rows(ents), "bounds_m": _bounds(ents), "points": _points(ents),
                    "layers": sorted({str(e[-1]) for e in ents}), "title_block": title_block(project_name, title, status, revision),
                    "export_kind": f"dxf_{did}"})
    return {"drawings": out, "status": status, "stale": status == "stale", "can_export": bool(values) and status == "solved",
            "files": [{"kind": "eng", "label": "RASP engine file (.eng)"}, {"kind": "rse", "label": "RockSim engine file (.rse)"},
                      {"kind": "csv", "label": "Curves, SI columns (.csv)"}]}
