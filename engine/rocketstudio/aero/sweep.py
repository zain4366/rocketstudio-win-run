"""AER-03: parameter sweep tool and CSV export, and the component analysis table (UX-AE1..AE3).

`table(model, mach, alpha, roll_rate)` is the component analysis at one condition (CN_alpha, CP, CD and
its parts, roll forcing and damping per fin set); `sweep(model, var, values, ...)` evaluates every
coefficient with one of Mach, alpha (deg) or roll rate (rad/s) varied and the others fixed;
`to_csv` / `from_csv` write and read the table with units in the column names (PLAN 9 "CSV").
"""

from __future__ import annotations

import csv
import io
import math

from . import barrowman as bm
from . import drag as dg
from . import dynamics as dy
from . import geometry as geo

COLUMNS = (("mach", "mach_1"), ("alpha_deg", "alpha_deg"), ("roll_rate", "roll_rate_rad_s"),
           ("cna", "cn_alpha_per_rad"), ("cp_x_m", "cp_m"), ("cn", "cn_1"), ("cd", "cd_1"), ("cd_friction", "cd_friction_1"),
           ("cd_pressure", "cd_pressure_1"), ("cd_base", "cd_base_1"), ("cd_power_on", "cd_power_on_1"),
           ("roll_forcing", "c_roll_forcing_1"), ("roll_damping", "c_roll_damping_1"), ("badge", "badge"))
VARS = {"mach": "mach", "alpha": "alpha_deg", "roll_rate": "roll_rate"}


def point(m: geo.AeroModel, mach: float, alpha_deg: float = 0.0, roll_rate: float = 0.0, air: dg.Air | None = None,
          motor_area: dict | None = None) -> dict:
    """Every coefficient at one condition (rocket totals)."""
    air = air or dg.isa(0.0)
    a = bm.analyze(m, mach, math.radians(alpha_deg))
    d_off = dg.build_up(m, mach, air)
    d_on = dg.build_up(m, mach, air, True, motor_area) if motor_area else d_off
    v0 = mach * air.speed_of_sound
    rf = sum(dy.roll_forcing(f, mach, m.ref_area, m.ref_length) for f in m.fins)
    rd = sum(dy.roll_damping(f, mach, m.ref_area, m.ref_length, roll_rate, v0) for f in m.fins)
    badge = a["badge"]
    return {"mach": mach, "alpha_deg": alpha_deg, "roll_rate": roll_rate, "cna": a["cna"], "cp_x_m": a["cp_x_m"],
            "cn": a["cn"], "cd": d_off["cd"], "cd_friction": d_off["friction_cd"], "cd_pressure": d_off["pressure_cd"],
            "cd_base": d_off["base_cd"], "cd_power_on": d_on["cd"], "roll_forcing": rf, "roll_damping": rd, "badge": badge}


def table(m: geo.AeroModel, mach: float = 0.3, alpha_deg: float = 0.0, roll_rate: float = 0.0, air: dg.Air | None = None,
          motor_area: dict | None = None) -> dict:
    """UX-AE1 / AER-03: component analysis at one condition."""
    air = air or dg.isa(0.0)
    a = bm.analyze(m, mach, math.radians(alpha_deg))
    d = dg.build_up(m, mach, air)
    v0 = mach * air.speed_of_sound
    by = {r["id"]: r for r in d["rows"]}
    fins = {f.id: f for f in m.fins}
    rows = []
    for r in a["rows"]:
        dr = by.get(r["id"], {})
        f = fins.get(r["id"])
        rows.append({"id": r["id"], "name": r["name"], "type": r["type"], "count": r["count"], "cna": r["cna"], "cp_x_m": r["cp_x"],
                     "cd": dr.get("total", 0.0), "cd_friction": dr.get("friction", 0.0), "cd_pressure": dr.get("pressure", 0.0),
                     "cd_base": dr.get("base", 0.0),
                     "roll_forcing": dy.roll_forcing(f, mach, m.ref_area, m.ref_length) if f else 0.0,
                     "roll_damping": dy.roll_damping(f, mach, m.ref_area, m.ref_length, roll_rate, v0) if f else 0.0,
                     "badge": a["badge"] if r["type"] != "tube_fins" else "ESTIMATE", "note": r.get("note", "")})
    for dr in d["rows"]:                                  # drag-only parts (lugs, buttons, add-ons)
        if dr["id"] not in {x["id"] for x in rows}:
            rows.append({"id": dr["id"], "name": dr["name"], "type": dr["type"], "count": 1, "cna": 0.0, "cp_x_m": None,
                         "cd": dr["total"], "cd_friction": dr["friction"], "cd_pressure": dr["pressure"], "cd_base": dr["base"],
                         "roll_forcing": 0.0, "roll_damping": 0.0, "badge": dr.get("badge", d["badge"]), "note": ". ".join(dr.get("notes") or [])})
    tot = point(m, mach, alpha_deg, roll_rate, air, motor_area)
    return {"rows": rows, "total": tot, "regime": a["regime"], "badge": a["badge"], "approximate": a["approximate"],
            "warnings": a["warnings"], "ref_length_m": m.ref_length, "ref_area_m2": m.ref_area, "reynolds": d["reynolds"]}


def sweep(m: geo.AeroModel, var: str, values, mach: float = 0.3, alpha_deg: float = 0.0, roll_rate: float = 0.0,
          air: dg.Air | None = None, motor_area: dict | None = None) -> list:
    """AER-03: every coefficient vs one of 'mach', 'alpha' (deg) or 'roll_rate' (rad/s)."""
    if var not in VARS:
        raise ValueError(f"sweep variable must be one of {', '.join(VARS)}")
    out = []
    for v in values:
        kw = {"mach": mach, "alpha_deg": alpha_deg, "roll_rate": roll_rate}
        kw[VARS[var]] = float(v)
        out.append(point(m, kw["mach"], kw["alpha_deg"], kw["roll_rate"], air, motor_area))
    return out


def to_csv(rows: list) -> str:
    """AER-03: CSV with units in the column names; numbers in shortest round-trip form."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([c for _, c in COLUMNS])
    for r in rows:
        w.writerow([repr(float(r[k])) if k != "badge" else r[k] for k, _ in COLUMNS])
    return buf.getvalue()


def from_csv(text: str) -> list:
    rd = csv.reader(io.StringIO(text))
    head = next(rd)
    keys = {c: k for k, c in COLUMNS}
    out = []
    for row in rd:
        out.append({keys[h]: (v if keys[h] == "badge" else float(v)) for h, v in zip(head, row)})
    return out
