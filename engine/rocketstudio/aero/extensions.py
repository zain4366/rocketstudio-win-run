"""AER-09, AER-10, AER-11: body lift at higher angles of attack, roll from a fin misalignment, weathercocking.

AER-09 (`high_alpha`): the body's normal force by Jorgensen's method (NASA TR R-474, 1977, eqs. 2.12 and 2.22): slender-body
theory for the potential part and the drag of a cylinder in the crossflow for the viscous part,

    C_N = (A_b / A_r) sin 2a cos(a/2) + eta C_dn (A_p / A_r) sin^2 a,      M_n = M sin a

part by part, the potential part at the part's slender-body centre of pressure and the crossflow part at its planform
centroid. eta (finite length) is Fig. 4 and eta C_dn from a crossflow Mach number of 0.45 up is Fig. 5, read by eye (about
+/- 5 %); below 0.3 it is 1.2 eta, linear between. Fins and tube fins keep the linear values of aero.barrowman, held beyond
20 degrees. The flight does not use these numbers; they are drawn beside the linear centre of pressure. ESTIMATE.

AER-10 (`misalignment`): every fin of every set turned by the same small angle in the sense that rolls the rocket (the worst
case of a tolerance); the roll rate at which the roll forcing equals the damping of aero.dynamics (Niskanen 3.66-3.73), and
the roll-pitch resonance (AER-08) judged with it.

AER-11 (`weathercock`): leaving the rail at speed v in a wind w across it, the air meets the rocket at atan(w / v) from its
axis, and a stable rocket turns into the wind by up to that angle (NASA Glenn, Beginner's Guide to Rockets, "Rocket Weather
Cocking").
"""

from __future__ import annotations

import math

from . import barrowman as bm
from . import drag as dg
from . import dynamics as dy
from . import geometry as geo
from . import stability as st

R474 = "Jorgensen, NASA TR R-474 (1977)"
ETA_LD = ((1.0, 0.53), (2.0, 0.57), (5.0, 0.62), (10.0, 0.68), (20.0, 0.76), (40.0, 0.82))
ETA_CDN = ((0.45, 1.00), (0.5, 1.10), (0.6, 1.21), (0.7, 1.32), (0.8, 1.54), (0.87, 1.59), (0.95, 1.51), (1.0, 1.52), (1.1, 1.64),
           (1.2, 1.60), (1.4, 1.51), (1.6, 1.46), (1.8, 1.42))
CDN_LOW = 1.2                          # circular cylinder in crossflow, subcritical
MN_LOW = 0.3
RESONANCE_BAND = 0.1                   # AER-08's own band


def eta_of(fineness: float) -> float:
    """AER-09: Fig. 4, linear in the logarithm of length / diameter, held at the ends."""
    x = max(fineness, 1e-6)
    if x <= ETA_LD[0][0]:
        return ETA_LD[0][1]
    for (a, fa), (b, fb) in zip(ETA_LD, ETA_LD[1:]):
        if x <= b:
            return fa + (fb - fa) * math.log(x / a) / math.log(b / a)
    return ETA_LD[-1][1]


def eta_cdn(mach_n: float, fineness: float) -> float:
    """AER-09: eta C_dn against the crossflow Mach number."""
    low = CDN_LOW * eta_of(fineness)
    if mach_n <= MN_LOW:
        return low
    m0, f0 = ETA_CDN[0]
    if mach_n <= m0:
        return low + (f0 - low) * (mach_n - MN_LOW) / (m0 - MN_LOW)
    for (a, fa), (b, fb) in zip(ETA_CDN, ETA_CDN[1:]):
        if mach_n <= b:
            return fa + (fb - fa) * (mach_n - a) / (b - a)
    return ETA_CDN[-1][1]


def body_point(m: geo.AeroModel, mach: float, alpha: float) -> dict:
    """AER-09: the body's normal force and its moment about the nose tip (over q A_ref) at one angle (rad)."""
    ec = eta_cdn(mach * math.sin(alpha), m.fineness)
    pot, visc, moment, ab, ap = 0.0, 0.0, 0.0, 0.0, 0.0
    s2 = math.sin(2 * alpha) * math.cos(alpha / 2)
    for b in m.bodies:
        a0, a1 = math.pi * b.r_fore ** 2, math.pi * b.r_aft ** 2
        cp = (b.length * a1 - b.volume) / (a1 - a0) if abs(a1 - a0) > 1e-15 else 0.0
        for (x, _, _) in b.instances:
            p = (a1 - a0) / m.ref_area * s2
            v = ec * b.planform_area / m.ref_area * math.sin(alpha) ** 2
            pot, visc = pot + p, visc + v
            moment += p * (x + cp) + v * (x + b.planform_cx)
            ab, ap = ab + (a1 - a0), ap + b.planform_area
    return {"alpha_deg": math.degrees(alpha), "base_area_ratio": ab / m.ref_area, "planform_ratio": ap / m.ref_area, "eta_cdn": ec,
            "cn": pot + visc, "potential": pot, "viscous": visc, "moment": moment}


def high_alpha(m: geo.AeroModel, mach: float = 0.3, alpha_max_deg: float = 30.0, step_deg: float = 1.0) -> dict:
    """AER-09: CN and CP of the rocket against the angle of attack, the linear (Barrowman) ones beside them."""
    n = max(int(round(alpha_max_deg / step_deg)), 1)
    alphas = [alpha_max_deg * i / n for i in range(n + 1)]
    lin = bm.analyze(m, mach, 0.0)
    out = {"mach": mach, "alpha_deg": alphas, "cn": [], "cp_x_m": [], "cn_linear": [], "body": [], "fins_cn": [],
           "cp_linear_m": lin["cp_x_m"], "cna_linear": lin["cna"], "length_m": m.length, "ref_length_m": m.ref_length,
           "eta": eta_of(m.fineness), "fineness": m.fineness, "badge": "ESTIMATE",
           "method": f"body: {R474}, eqs. 2.12 and 2.22; fins: extended Barrowman, held beyond {math.degrees(bm.STALL_ANGLE):.0f} deg"}
    for a_deg in alphas:
        a = math.radians(a_deg)
        b = body_point(m, mach, a)
        fins = [r for r in bm.fin_rows(m, mach, a, 0.0) + bm.tube_fin_rows(m, mach, a)]
        fcn = sum(r.cn for r in fins)
        cn = b["cn"] + fcn
        out["cn"].append(cn)
        out["fins_cn"].append(fcn)
        out["cn_linear"].append(lin["cna"] * a)
        out["cp_x_m"].append((b.pop("moment") + sum(r.cn * r.cp_x for r in fins)) / cn if cn > 1e-9 else lin["cp_x_m"])
        out["body"].append(b)
    warns = []
    if m.fineness < bm.VALID_SLENDER:
        warns.append({"code": "NOT_SLENDER", "message": f"length / diameter {m.fineness:.1f} is below 6: the method assumes a slender body"})
    if mach > 0.8:
        warns.append({"code": "HIGH_MACH", "message": f"Mach {mach:g}: the fins' part is an interpolation or a correlation above Mach 0.8"})
    out["warnings"] = warns
    return out


def roll_rate_for(m: geo.AeroModel, mach: float, v0: float, angle: float) -> float:
    """AER-10: the roll rate (rad/s) at which the forcing of every fin set turned by `angle` (rad), beside its own cant,
    equals their damping. Zero without an angle."""
    dref, aref = m.ref_length, m.ref_area
    target = sum(dy.roll_forcing(f, mach, aref, dref, f.cant + math.copysign(angle, f.cant if f.cant else 1.0)) for f in m.fins)
    if target == 0.0 or v0 <= 0:
        return 0.0

    def damp(w):
        return sum(dy.roll_damping(f, mach, aref, dref, w, v0) for f in m.fins)
    sgn, want = (1.0 if target > 0 else -1.0), abs(target)
    if mach < 1.0:                                                      # damping is linear in the roll rate
        d1 = damp(1.0)
        return target / d1 if d1 > 0 else 0.0
    lo, hi = 0.0, 1.0
    while sgn * damp(sgn * hi) < want and hi < 1e6:
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if sgn * damp(sgn * mid) < want else (lo, mid)
    return sgn * 0.5 * (lo + hi)


def misalignment(design: dict, motors: dict | None = None, stages=None, angle_deg: float = 0.5, speeds=None,
                 altitude_m: float = 0.0) -> dict:
    """AER-10, AER-08: roll rate against speed for a fin misalignment, and where it meets the pitch natural frequency."""
    m = geo.build(design, stages)
    air = dg.isa(altitude_m)
    speeds = [float(v) for v in (speeds or [20.0 * i for i in range(1, 16)])]
    masses = {"launch": st.mass_state(design, motors, stages, 0.0)}
    if motors:
        masses["burnout"] = st.mass_state(design, motors, stages, 1.0)
    rows, crossings = [], []
    for v in speeds:
        mach = v / air.speed_of_sound
        a0 = bm.analyze(m, mach, 0.0)
        row = {"speed_m_s": v, "mach": mach, "roll_rate_rad_s": roll_rate_for(m, mach, v, math.radians(angle_deg)),
               "own_cant_rad_s": roll_rate_for(m, mach, v, 0.0)}
        for k, ms in masses.items():
            c1, _ = dy.moment_coefficients(a0["rows"], a0["cna"], a0["cp_x_m"], ms["cg_x_m"], air.density, v, m.ref_area)
            wn = dy.natural_frequency(c1, ms["pitch_inertia_kg_m2"])
            row[f"pitch_{k}_rad_s"] = wn
            if wn > 0 and abs(abs(row["roll_rate_rad_s"]) - wn) / wn < RESONANCE_BAND:
                crossings.append({"speed_m_s": v, "at": k, "roll_rate_rad_s": row["roll_rate_rad_s"], "pitch_rad_s": wn})
        rows.append(row)
    warns = [{"code": "ROLL_PITCH_RESONANCE", "message": f"at {c['speed_m_s']:.0f} m/s ({c['at']} mass) the roll rate {abs(c['roll_rate_rad_s']):.1f} rad/s is "
              f"within 10 % of the pitch natural frequency {c['pitch_rad_s']:.1f} rad/s (AER-08)"} for c in crossings[:3]]
    if not m.fins:
        warns.append({"code": "NO_FINS", "message": "the rocket has no flat fins: a misalignment gives no roll"})
    return {"angle_deg": angle_deg, "rows": rows, "resonance": {"judged": True, "band": RESONANCE_BAND, "crossings": crossings},
            "assumption": "every fin turned by the angle in the same sense (the worst case of the tolerance); one fin of n gives 1/n of it",
            "badge": "ESTIMATE", "warnings": warns}


def weathercock_angle(wind: float, speed: float) -> float:
    """AER-11: atan(wind / speed) in radians (a quarter turn at rest in a wind, 0 in still air)."""
    return math.atan2(wind, speed)


def weathercock(speeds, winds, exit_speed: float | None = None, wind: float | None = None) -> dict:
    """AER-11: the angle for every rail-exit speed and wind, and at the project's own (when known)."""
    rows = [{"wind_m_s": float(w), "speed_m_s": float(v), "angle_deg": math.degrees(weathercock_angle(float(w), float(v)))}
            for w in winds for v in speeds]
    own = None
    if exit_speed is not None and wind is not None and exit_speed > 0:
        own = {"wind_m_s": float(wind), "speed_m_s": float(exit_speed), "angle_deg": math.degrees(weathercock_angle(wind, exit_speed))}
    return {"rows": rows, "speeds_m_s": [float(v) for v in speeds], "winds_m_s": [float(w) for w in winds], "own": own, "badge": "ESTIMATE",
            "assumption": "the wind blows straight across the rail; the turn takes time and a smaller stability margin turns the rocket less"}
