"""FLT-01, verify_T15 R1/R2/M1/B1 (T15): a T3 flight case (validation/cases/V-FLT-xx, RocketPy's own rocket) rebuilt as a
project in our model, so that our whole pipeline (design -> massprops, aero, environment, recovery, project adapter) flies the
same rocket RocketPy flies from the case, and the two can be compared (PLAN 8.7 "wrapper fidelity").

The project (module inputs):
  design         a rocket with one stage: the case's nose cone (its kind as our shape), body tubes split at its tails,
                 the tails as transitions, its fin sets (absolute positions), its rail buttons (centred on the case's
                 positions), a motor mount whose aft end + overhang is the case's nozzle, its parachutes (Cd 1 on the
                 case's CdS, deploy from the case's trigger and lag), every structural part with no mass, and one mass
                 component that carries the case's mass "without motor": a solid cylinder at the case's CG whose radius and
                 length give the case's roll and pitch inertia (I33 = m r^2 / 2, I11 = m (3 r^2 + L^2) / 12). This is how a
                 team enters measured mass properties
  motor_library  one configuration with the case's thrust curve (read and cut at its burn time as RocketPy does) and its
                 masses (dry + propellant); its length is chosen so that our motor model's CG (half its length) is the
                 case's loaded motor CG (our motor model has no separate dry and propellant CG; ADR-015 decision 6)
  environment    site, date, gravity; ISA + the wind table (layered cases), or a custom table sampled from the case's
                 weather file through RocketPy every 10 m (reanalysis cases; netCDF4 on the laptop)
  flight         drag from the case (table or constant), the triggers' sampling rate
"""

from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any

import numpy as np

from . import cases as _cases

ZERO = {"name": "massless (rebuild)", "type": "bulk", "density": 0.0, "source": "rebuild"}
KIND_SHAPES = {"tangent": ("ogive", 1.0), "ogive": ("ogive", 1.0), "von karman": ("haack", 0.0), "vonkarman": ("haack", 0.0),
               "lvhaack": ("haack", 1.0 / 3.0), "conical": ("conical", 0.0), "elliptical": ("ellipsoid", 0.0), "parabolic": ("parabolic", 1.0)}
CASES_DIR = Path(__file__).resolve().parents[3] / "validation" / "cases"


def load_case(cid: str) -> dict:
    return _cases.load(CASES_DIR / cid)


def _motor_rows(case: dict) -> dict:
    m = case["motor"]
    t, F = _cases.read_thrust(case)
    prop = _cases.propellant_mass(case)
    dry = float(m["dry_mass_kg"])
    if m["kind"] == "solid":
        x_p = float(m["grains"]["cg_fwd_of_nozzle_m"])
        dia = 2.0 * float(m["grains"]["outer_radius_m"])
    else:
        x_p = float(m["chamber_cg_fwd_of_nozzle_m"])
        dia = 2.0 * float(m["chamber_radius_m"])
    x_d = float(m["dry_cg_fwd_of_nozzle_m"])
    cg = (dry * x_d + prop * x_p) / (dry + prop)
    return {"designation": case["id"] + " motor", "manufacturer": "case", "diameter_m": dia, "length_m": 2.0 * cg, "total_mass_kg": dry + prop,
            "propellant_mass_kg": prop, "delays": "", "points": [[float(a), float(b)] for a, b in zip(t, F)], "origin": "user",
            "licence": "unknown", "source": f"validation/cases/{case['id']}"}


def design_of(case: dict) -> dict:
    """The case's rocket as our design (see the module docstring)."""
    from ..design.model import component, normalize_design
    r, m = case["rocket"], case["motor"]
    R = float(r["radius_m"])
    nose = r.get("nose") or {"length_m": 0.0, "kind": "conical"}
    shape, k = KIND_SHAPES.get(str(nose["kind"]).lower(), ("ogive", 1.0))
    parts = [component("nose_cone", "Nose", length_m=float(nose["length_m"]), shape=shape, shape_param=k, aft_radius_m=R, thickness_m=0.001,
                       material=ZERO)]
    x, rad = float(nose["length_m"]), R
    noz = float(m["nozzle_m"])
    ends = [f["le_root_m"] + f["root_chord_m"] for f in r.get("fins", [])] + [t["top_m"] + t["length_m"] for t in r.get("tails", []) or []]
    L_end = max(ends + [x + 0.01])
    segs = []
    for t in sorted(r.get("tails", []) or [], key=lambda t: t["top_m"]):
        segs.append(("tube", x, t["top_m"], rad))
        segs.append(("tail", t["top_m"], t["top_m"] + t["length_m"], (t["top_radius_m"], t["bottom_radius_m"])))
        x, rad = t["top_m"] + t["length_m"], t["bottom_radius_m"]
    if x < L_end - 1e-9:
        segs.append(("tube", x, L_end, rad))
    last_tube = max((i for i, s in enumerate(segs) if s[0] == "tube"), default=None)
    mot = _motor_rows(case)
    for i, (kind, a, b, rr) in enumerate(segs):
        if b - a <= 1e-12:
            continue
        if kind == "tail":
            parts.append(component("transition", "Tail", length_m=b - a, shape="conical", fore_radius_m=rr[0], aft_radius_m=rr[1], thickness_m=0.001,
                                   material=ZERO))
            continue
        kids = []
        for j, f in enumerate(r.get("fins", [])):
            if a - 1e-9 <= f["le_root_m"] < b - 1e-9:
                sweep = (f["span_m"] * math.tan(math.radians(f["sweep_deg"])) if f.get("sweep_deg") is not None else f["root_chord_m"] - f["tip_chord_m"])
                kids.append(component("trapezoid_fins", f"Fins {j + 1}", fin_count=int(f["n"]), root_chord_m=f["root_chord_m"], tip_chord_m=f["tip_chord_m"],
                                      sweep_m=float(sweep), span_m=f["span_m"], thickness_m=0.0, cant_rad=math.radians(float(f.get("cant_deg") or 0.0)),
                                      material=ZERO, position={"method": "absolute", "offset": f["le_root_m"]}))
        if i == last_tube:
            mount_len = min(mot["length_m"], b - a)
            kids.append(component("inner_tube", "Motor mount", length_m=mount_len, outer_radius_m=min(mot["diameter_m"] / 2.0 + 0.001, rr * 0.99),
                                  thickness_m=0.0005, material=ZERO, position={"method": "bottom", "offset": 0.0},
                                  motor_mount={"overhang_m": noz - b, "ignition_event": "automatic", "ignition_delay_s": 0.0, "motors": {}}))
            rb = r.get("rail_buttons")
            if rb:
                for nm, xb in (("Upper button", rb["upper_m"]), ("Lower button", rb["lower_m"])):
                    kids.append(component("rail_button", nm, material=ZERO, angle_offset_rad=math.radians(float(rb.get("angle_deg", 45.0))),
                                          position={"method": "absolute", "offset": float(xb) - 0.0097 / 2.0}))
            for p in r.get("parachutes", []) or []:
                cds = float(p["cd_s_m2"])
                trig = p["trigger"]
                dep = ({"event": "apogee", "altitude_m": 0.0, "delay_s": float(p.get("lag_s", 0.0))} if trig == "apogee"
                       else {"event": "altitude", "altitude_m": float(trig), "delay_s": float(p.get("lag_s", 0.0))})
                kids.append(component("parachute", p["name"], diameter_m=math.sqrt(4.0 * cds / math.pi), cd=1.0, cd_auto=False, material=ZERO,
                                      line_material=ZERO, line_count=0, deploy=dep, position={"method": "top", "offset": 0.01}))
            mk, xcg = float(r["mass_kg"]), float(r["cg_m"])
            i11, i33 = float(r["inertia_kg_m2"][0]), float(r["inertia_kg_m2"][2])
            rp = math.sqrt(2.0 * i33 / mk)
            lp = math.sqrt(max(12.0 * i11 / mk - 3.0 * rp * rp, 1e-6))
            kids.append(component("mass_component", "Measured mass (rocket without motor)", mass_kg=mk, packed_length_m=lp, packed_radius_m=rp,
                                  position={"method": "absolute", "offset": xcg - lp / 2.0}))
        parts.append(component("body_tube", f"Body {i + 1}", length_m=b - a, outer_radius_m=rr, thickness_m=0.001, material=ZERO, children=kids))
    st = component("stage", "Stage", children=parts)
    return normalize_design({"schema": 1, "rocket": component("rocket", case.get("name", case["id"]), children=[st]), "configurations": [],
                             "source": {"kind": "rebuild", "case": case["id"]}})


def mount_id(design: dict) -> str:
    from ..design import mounts
    return mounts.mount_components(design)[0]["id"]


def weather_rows(case: dict, top_agl_m: float = 1500.0, dz: float = 10.0) -> dict:
    """A reanalysis case's weather as our custom atmosphere (rows) and wind table, sampled through RocketPy's own Environment
    for the case (rocketpy_adapter.build_environment; netCDF4) every dz metres from the ground to top_agl_m."""
    from .rocketpy_adapter import build_environment
    env = build_environment(case)
    elev = float(case["environment"]["elevation_m"])
    hs = np.arange(0.0, top_agl_m + dz, dz)
    rows, wind = [], []
    from .atmosphere import wind_from
    for h in hs:
        z = elev + float(h)
        rows.append({"altitude_asl_m": z, "pressure_Pa": float(env.pressure(z)), "temperature_K": float(env.temperature(z))})
        s, f = wind_from(float(env.wind_velocity_x(z)), float(env.wind_velocity_y(z)))
        wind.append({"height_agl_m": float(h), "speed_m_s": float(s), "from_deg": float(f)})
    return {"rows": rows, "wind_levels": wind}


def project_inputs(case: dict, weather: dict | None = None) -> dict:
    """Module inputs of the rebuilt project: design, motor_library, aero, environment, recovery, flight."""
    d = design_of(case)
    e, la = case["environment"], case["launch"]
    env: dict[str, Any] = {"site": {"elevation_m": float(e["elevation_m"]), "latitude_deg": float(e["latitude_deg"]), "longitude_deg": float(e["longitude_deg"])},
                           "rail": {"length_m": float(la["rail_length_m"]), "inclination_deg": float(la["inclination_deg"]), "heading_deg": float(la["heading_deg"])}}
    if e.get("gravity_m_s2") is not None:
        env["site"]["gravity_m_s2"] = float(e["gravity_m_s2"])
    if e.get("date_utc"):
        y, mo, dd, hh = e["date_utc"]
        env["site"]["date_utc"] = f"{y:04d}-{mo:02d}-{dd:02d}T{hh:02d}:00"
    atm = e["atmosphere"]
    if atm["model"] == "layered":
        env["wind"] = {"levels": [{"height_agl_m": float(x["z_m"]), "speed_m_s": float(x["wind_speed_m_s"]), "from_deg": float(x["wind_from_deg"]) % 360.0}
                                  for x in atm["levels"]]}
    elif atm["model"] == "reanalysis":
        w = weather if weather is not None else weather_rows(case)
        env["atmosphere"] = {"model": "custom", "rows": w["rows"], "source": f"{case['id']}: {atm['file']} sampled every 10 m"}
        env["wind"] = {"levels": w["wind_levels"]}
    mot = _motor_rows(case)
    ml = {"motors": {"case": mot}, "configurations": [{"id": "c1", "name": case["name"], "stages": [{"name": "Stage 1", "mounts": [
        {"motor": "case", "count": 1, "name": mount_id(d)}]}]}], "active": "c1"}
    off_m, off_c = _cases.read_drag(case, "power_off")
    on_m, on_c = _cases.read_drag(case, "power_on")
    dr = case["rocket"]["drag"]
    if "constant" in dr["power_off"] and "constant" in dr["power_on"] and dr["power_off"]["constant"] == dr["power_on"]["constant"]:
        drag = {"source": "constant", "cd": float(dr["power_off"]["constant"])}
    else:
        drag = {"source": "table", "power_off": [[float(a), float(b)] for a, b in zip(off_m, off_c)],
                "power_on": [[float(a), float(b)] for a, b in zip(on_m, on_c)]}
    rates = {float(p.get("sampling_rate_hz", 100)) for p in case["rocket"].get("parachutes", []) or []}
    flight = {"drag": drag}
    if rates:
        flight["sensors"] = {"sampling_rate_hz": max(rates)}
    return {"design": d, "motor_library": ml, "aero": {}, "environment": env, "recovery": {}, "flight": flight}


def project(case: dict, weather: dict | None = None):
    from ..core.schema import ModuleData, new_project
    p = new_project(case["id"] + " rebuilt", created_utc="2026-11-18T00:00:00.000Z")
    for k, v in project_inputs(case, weather).items():
        p.modules[k] = ModuleData(inputs=copy.deepcopy(v))
    return p


def rocketpy_own(case: dict) -> dict:
    """RocketPy's own result for the case (T3's case adapter: RocketPy's objects built straight from the case)."""
    from .rocketpy_adapter import run
    return run(case)
