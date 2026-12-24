"""AER-05, AER-06, AER-07, AER-08: static stability through the burn and at the wind-induced angle of
attack, the motor exit areas that cancel base drag while thrusting, and dynamic stability along a burn.

Through the burn (AER-05): the propellant burns in place, so at the burnt fraction f (by impulse when a
thrust curve is given, else by time) the motor weighs m_b + (1 - f) m_p with its propellant centroid
c_p = (m_l c_l - m_b c_b) / m_p fixed; f = 0 gives the launch CG, f = 1 the burnout CG exactly. The CP comes
from barrowman.analyze at the Mach of each instant (given, or from a trajectory).

Wind-induced angle of attack (AER-05): alpha_w = atan(w / v), w the crosswind and v the rocket's speed
(rail exit by default, the usual stability check); CN_alpha and CP at alpha_w include body lift
(Niskanen eq. 3.26), so the CP moves forward and the margin there is shown beside the alpha = 0 margin.
"""

from __future__ import annotations

import math

import numpy as np

from ..design import massprops as mp
from ..design.model import clone, walk
from . import barrowman as bm
from . import drag as dg
from . import dynamics as dy
from . import geometry as geo


def burnt_fraction(t: float, burn_time: float, thrust_t=None, thrust_n=None) -> float:
    """Fraction of the propellant burnt at t: by delivered impulse on a piecewise-linear curve, else by time."""
    if thrust_t is not None and thrust_n is not None and len(thrust_t) >= 2:
        tt, ff = np.asarray(thrust_t, float), np.asarray(thrust_n, float)
        imp = np.concatenate([[0.0], np.cumsum(0.5 * (ff[1:] + ff[:-1]) * np.diff(tt))])
        tot = imp[-1]
        if tot <= 0:
            return 0.0
        return float(np.interp(min(max(t, tt[0]), tt[-1]), tt, imp) / tot)
    if burn_time <= 0:
        return 1.0
    return min(max(t / burn_time, 0.0), 1.0)


def motors_at(motors: dict, f: float) -> dict:
    """Motor data (mp.compute's format) with the launch fields replaced by the state at burnt fraction f."""
    out = {}
    for k, m in motors.items():
        ml, mb = m["launch_mass_kg"], m["burnout_mass_kg"]
        cl, cb = m["launch_cg_m"], m["burnout_cg_m"]
        mprop = ml - mb
        cp = (ml * cl - mb * cb) / mprop if mprop > 1e-12 else cb
        mr = (1.0 - f) * mprop
        mt = mb + mr
        cg = (mb * cb + mr * cp) / mt if mt > 0 else cb
        out[k] = {**m, "launch_mass_kg": mt, "launch_cg_m": cg}
    return out


def mass_state(design: dict, motors: dict | None, active_stages=None, f: float = 0.0) -> dict:
    """Rigid body (mass, CG, pitch inertia) of the configuration with the motors at burnt fraction f."""
    s = mp.structure(clone(design), active_stages)
    body = s["body"]
    if motors:
        mb_, _ = mp.motors_body(design, s["places"], motors_at(motors, f), "launch", s["inactive"])
        body = body + mb_
    t = mp.tensor_report(body)
    return {"mass_kg": t["mass_kg"], "cg_x_m": t["cg_m"][0], "pitch_inertia_kg_m2": t["iyy"]}


def margin(cp_x: float, cg_x: float, ref_length: float) -> float:
    """Static margin in calibers (positive = CP aft of the CG)."""
    return (cp_x - cg_x) / ref_length if ref_length > 0 else float("nan")


def through_burn(design: dict, motors: dict, active_stages=None, burn_time: float = 1.0, mach=0.3,
                 thrust_t=None, thrust_n=None, samples: int = 41, model: geo.AeroModel | None = None) -> dict:
    """AER-05: margin vs time from ignition to burnout. `mach` a number or a callable mach(t)."""
    m = model or geo.build(design, active_stages)
    s = mp.structure(clone(design), active_stages)
    rows = []
    for i in range(samples):
        t = burn_time * i / (samples - 1)
        f = burnt_fraction(t, burn_time, thrust_t, thrust_n)
        mb_, _ = mp.motors_body(design, s["places"], motors_at(motors, f), "launch", s["inactive"]) if motors else (mp.Rigid(), [])
        b = s["body"] + mb_
        mach_t = mach(t) if callable(mach) else float(mach)
        a = bm.analyze(m, mach_t, 0.0)
        rows.append({"t_s": t, "burnt_fraction": f, "mach": mach_t, "mass_kg": b.m, "cg_x_m": float(b.c[0]),
                     "cp_x_m": a["cp_x_m"], "cna": a["cna"], "margin_cal": margin(a["cp_x_m"], float(b.c[0]), m.ref_length),
                     "pitch_inertia_kg_m2": float(mp.tensor_report(b)["iyy"]), "badge": a["badge"]})
    worst = min(rows, key=lambda r: r["margin_cal"]) if rows else None
    return {"rows": rows, "min_margin_cal": worst["margin_cal"] if worst else float("nan"),
            "min_margin_t_s": worst["t_s"] if worst else float("nan"), "ref_length_m": m.ref_length}


def alpha_wind(speed: float, crosswind: float) -> float:
    """AER-05: angle of attack from a crosswind w at speed v: atan(w / v)."""
    return math.atan2(abs(crosswind), speed) if speed > 0 or crosswind else 0.0


def at_wind(m: geo.AeroModel, cg_x: float, speed: float, crosswind: float, mach: float | None = None,
            air: dg.Air | None = None) -> dict:
    """AER-05: CN_alpha, CP and margin at the wind-induced angle of attack (body lift included)."""
    air = air or dg.isa(0.0)
    mach = speed / air.speed_of_sound if mach is None else mach
    a = alpha_wind(speed, crosswind)
    r0 = bm.analyze(m, mach, 0.0)
    r = bm.analyze(m, mach, a)
    return {"alpha_rad": a, "alpha_deg": math.degrees(a), "speed_m_s": speed, "crosswind_m_s": crosswind, "mach": mach,
            "cna": r["cna"], "cp_x_m": r["cp_x_m"], "margin_cal": margin(r["cp_x_m"], cg_x, m.ref_length),
            "cna_alpha0": r0["cna"], "cp_x_alpha0_m": r0["cp_x_m"], "margin_alpha0_cal": margin(r0["cp_x_m"], cg_x, m.ref_length),
            "badge": r["badge"], "warnings": r["warnings"]}


def motor_base_areas(design: dict, model: geo.AeroModel, motors: dict | None) -> dict:
    """AER-07: for each body part, the exit area of the motors that thrust into its base (motor diameter,
    else the mount's outer diameter), for power-on base drag."""
    if not motors:
        return {}
    d = clone(design)
    mp.resolve_auto(d["rocket"])
    places = mp.place(d["rocket"])
    out: dict = {}
    for c, _ in walk(d["rocket"]):
        mm = c.get("motor_mount")
        if not mm or c["id"] not in motors or c["id"] not in places:
            continue
        mot = motors[c["id"]]
        r = mot.get("diameter_m", 2 * c.get("outer_radius_m", 0.0)) / 2.0
        pl = places[c["id"]]
        for (x, y, z, _) in pl.instances:
            x_aft = x + pl.length + mm["overhang_m"]
            best, dist = None, math.inf
            for b in model.bodies:
                for (bx, by, bz) in b.instances:
                    dd = abs(bx + b.length - x_aft) + abs(by - y) * 0 + abs(bz - z) * 0
                    if dd < dist and (bx <= x_aft + 1e-6):
                        best, dist = b.id, dd
            if best is not None:
                out[best] = out.get(best, 0.0) + math.pi * r * r
    return out


def dynamic_along(t, mach, speed, rho, x_cg, inertia, model: geo.AeroModel, roll_rate=None, mdot=None, x_nozzle=None) -> dict:
    """AER-08: natural frequency and damping ratio along a time history; roll-pitch resonance warnings."""
    rows, wn = [], []
    for i, ti in enumerate(t):
        a = bm.analyze(model, float(mach[i]), 0.0)
        c1, c2 = dy.moment_coefficients(a["rows"], a["cna"], a["cp_x_m"], float(x_cg[i]), float(rho[i]), float(speed[i]),
                                        model.ref_area, float(mdot[i]) if mdot is not None else 0.0, x_nozzle)
        w = dy.natural_frequency(c1, float(inertia[i]))
        wn.append(w)
        rows.append({"t_s": float(ti), "c1": c1, "c2": c2, "omega_n_rad_s": w, "f_n_hz": w / (2 * math.pi),
                     "damping_ratio": dy.damping_ratio(c1, c2, float(inertia[i])), "badge": a["badge"]})
    warns = dy.resonance_warnings(list(t), list(roll_rate), wn) if roll_rate is not None else []
    return {"rows": rows, "warnings": warns}
