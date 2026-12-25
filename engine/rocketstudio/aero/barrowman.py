"""AER-01, AER-06: extended Barrowman normal force coefficient slope (CN_alpha), normal force (CN) and
centre of pressure (CP) of every component and of the rocket, with compressibility corrections.

Method (Niskanen 2013 section 3.2, after Barrowman and Barrowman 1966):

Axially symmetric body parts (nose cones, transitions, body tubes), eq. 3.19 and 3.28:
    CN_alpha = 2 (A(l) - A(0)) / A_ref * sin(alpha) / alpha
    X_CP     = (l A(l) - V) / (A(l) - A(0))          from the part's front, V the solid volume
  The body normal force does not change with Mach (p. 22). Body lift (Galejs), eq. 3.26-3.27:
    CN = K A_plan / A_ref sin^2(alpha), K = 1.1, at the planform centroid; zero slope at alpha = 0.

Planar fins, one fin (alpha between the airflow and the fin):
  subsonic (M <= 0.9), eq. 3.40, beta = sqrt(1 - M^2) (Prandtl-Glauert):
    (CN_alpha)_1 = 2 pi s^2 / A_ref / (1 + sqrt(1 + (beta s^2 / (A_fin cos Gamma_c))^2))
  supersonic (M >= 1.5), Barrowman's FIN (NASA Goddard X-721-66-162, 1966; Niskanen's reference [20]) for a flat
  plate: Busemann's local pressure coefficient K1 eta + K2 eta^2 + K3 eta^3 at eta = +alpha below and -alpha
  above, both sides carry lift (the K2 terms cancel), halved in the area A_tip behind the Mach line from the
  tip's leading edge:
    (CN_alpha)_1 = 2 (A_fin - A_tip / 2) / A_ref (K1 + K3 alpha^2),  K1 = 2 / beta
  Niskanen's eqs. 3.45-3.49 count one side only, half of this (FR-T12-01, V-AERO-05; ADR-012 decision 15).
  transonic (0.9 < M < 1.5): cubic Hermite in M through both ends' values and slopes (ESTIMATE;
  Niskanen p. 19 interpolates this region).
  N fins of a set, eq. 3.52-3.54: (CN_alpha)_N = (CN_alpha)_1 * sum sin^2(theta - phi_k), which is N/2
  for N >= 3; times the fin-fin interference factor of N_tot parallel fins (1.000 up to 4, 0.948,
  0.913, 0.854, 0.810, 0.750 above 8); times the fin-body interference K_T(B) = 1 + r_t / (s + r_t)
  (eq. 3.55-3.56).
  CP on the mean aerodynamic chord, eq. 3.30-3.36: X_f = x_MAC,LE + k(M) c_MAC, k = 0.25 below
  Mach 0.5, (AR beta - 0.67) / (2 AR beta - 1) above Mach 2, a fifth-order polynomial between.

Tube fins: slender-body estimate of the fin section (tube_fin_rows), CP at the tubes' quarter chord
(rocketstudio's method, ESTIMATE; OpenRocket's own tube-fin method is not published).

The rocket's CN_alpha is the sum; its CP the CN_alpha-weighted mean (eq. 3.29). More than one fin set
is a sum of independent sets and is marked "approximate" (AER-01). Validity (AER-06): Barrowman
assumes small alpha and a slender body; alpha > 10 deg or L/D < 6 is warned (PLAN 8.6); transonic and
supersonic values carry ESTIMATE (PLAN 8.6, 8.13).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import geometry as geo

GAMMA = 1.4
BODY_LIFT_K = 1.1                   # Niskanen eq. 3.26
STALL_ANGLE = math.radians(20.0)    # fins' normal force stops growing (rocketstudio choice; warned above 10 deg)
M_SUB, M_SUP = 0.9, 1.5             # fin CN_alpha interpolation ends
VALID_ALPHA = math.radians(10.0)    # PLAN 8.6: warn at alpha > 10 deg
VALID_SLENDER = 6.0                 # PLAN 8.6: warn at L/D < 6
REGIMES = ((0.8, "subsonic"), (1.2, "transonic"), (math.inf, "supersonic"))   # PLAN 8.6, Niskanen Table 3.1
FIN_INTERFERENCE = {5: 0.948, 6: 0.913, 7: 0.854, 8: 0.810}                  # Niskanen eq. 3.54


def regime(mach: float) -> str:
    """AER-02: subsonic < 0.8 <= transonic <= 1.2 < supersonic (PLAN 8.6)."""
    for top, name in REGIMES:
        if mach < top or (name == "transonic" and mach <= top):
            return name
    return "supersonic"


def badge(mach: float, alpha: float = 0.0, slender: float = 99.0) -> str:
    """PLAN 8.13: VERIFIED inside the validated range (subsonic, alpha <= 10 deg, L/D >= 6), ESTIMATE in the
    transonic and supersonic regimes (no validation case), OUTSIDE VALIDATED RANGE otherwise."""
    if regime(mach) != "subsonic":
        return "ESTIMATE"
    if abs(alpha) > VALID_ALPHA or slender < VALID_SLENDER:
        return "OUTSIDE VALIDATED RANGE"
    return "VERIFIED"


def beta(mach: float) -> float:
    """Niskanen eq. 3.13 (bounded away from zero at Mach 1)."""
    return max(math.sqrt(abs(mach * mach - 1.0)), 1e-3)


def busemann_k(mach: float) -> tuple[float, float]:
    """K1 and K3 of Busemann's pressure coefficient (Barrowman, FIN, eqs. 2a and 2c; Niskanen eqs. 3.42 and 3.44, whose K3 lacks
    the term -12 M^2). K2 has the same sign on both sides of a flat fin and carries no lift."""
    b = beta(mach)
    g = GAMMA
    k1 = 2.0 / b
    k3 = ((g + 1) * mach ** 8 + (2 * g * g - 7 * g - 5) * mach ** 6 + 10 * (g + 1) * mach ** 4 - 12 * mach ** 2 + 8) / (6 * b ** 7)
    return k1, k3


def lifting_chords(f: geo.FinSet, mach: float) -> np.ndarray:
    """AER-01, AER-03: each strip's chord with the part behind the Mach line from the tip's leading edge counted half (Barrowman,
    FIN, pp. 5 and 13; exact in linear theory for a rectangular fin whose tip line meets the trailing edge)."""
    y, c, le = f.strips_y, f.strips_c, f.strips_xle
    on = np.flatnonzero(c > 0)
    if len(on) < 2:
        return c
    i, j = on[-2], on[-1]
    tip = le[j] + (le[j] - le[i]) * (f.span - y[j]) / (y[j] - y[i])          # the leading edge carried on to the tip
    behind = le + c - np.maximum(tip + beta(mach) * (f.span - y), le)
    return c - 0.5 * np.where(c > 0, np.maximum(behind, 0.0), 0.0)


def _fin_cna1_sub(f: geo.FinSet, mach: float, aref: float) -> float:
    b = math.sqrt(max(1.0 - mach * mach, 0.0))
    s2 = f.span * f.span
    if f.area <= 0 or aref <= 0:
        return 0.0
    return 2 * math.pi * s2 / aref / (1.0 + math.sqrt(1.0 + (b * s2 / (f.area * max(f.cos_gamma_c, 1e-6))) ** 2))


def _fin_cna1_sup(f: geo.FinSet, mach: float, aref: float, alpha: float) -> float:
    full = float(np.sum(f.strips_c))
    if aref <= 0 or full <= 0:
        return 0.0
    k1, k3 = busemann_k(mach)
    a = min(abs(alpha), STALL_ANGLE)
    return 2.0 * f.area / aref * (float(np.sum(lifting_chords(f, mach))) / full) * (k1 + k3 * a * a)


def fin_cna1(f: geo.FinSet, mach: float, aref: float, alpha: float = 0.0) -> float:
    """AER-01: normal force slope of one fin (per rad, on A_ref), compressibility included (see module text)."""
    if mach <= M_SUB:
        return _fin_cna1_sub(f, mach, aref)
    if mach >= M_SUP:
        return _fin_cna1_sup(f, mach, aref, alpha)
    h = 1e-4
    y0, y1 = _fin_cna1_sub(f, M_SUB, aref), _fin_cna1_sup(f, M_SUP, aref, alpha)
    d0 = (_fin_cna1_sub(f, M_SUB, aref) - _fin_cna1_sub(f, M_SUB - h, aref)) / h
    d1 = (_fin_cna1_sup(f, M_SUP + h, aref, alpha) - _fin_cna1_sup(f, M_SUP, aref, alpha)) / h
    return _hermite(mach, M_SUB, M_SUP, y0, y1, d0, d1)


def _hermite(x, x0, x1, y0, y1, d0, d1):
    w = x1 - x0
    t = (x - x0) / w
    return ((2 * t ** 3 - 3 * t ** 2 + 1) * y0 + (t ** 3 - 2 * t ** 2 + t) * w * d0
            + (-2 * t ** 3 + 3 * t ** 2) * y1 + (t ** 3 - t ** 2) * w * d1)


def _cp_f(ar: float, mach: float) -> float:
    """Niskanen eq. 3.35 (Mach > 2), the fraction of the MAC; the pole at AR beta = 0.5 is kept away from."""
    x = ar * beta(mach)
    if x <= 0.84:                        # below the quarter-chord crossing: quarter chord
        return 0.25
    return (x - 0.67) / (2 * x - 1)


_CP_POLY: dict = {}


def _cp_poly(ar: float):
    """Coefficients of p(M) = sum c_i (M - 0.5)^i, eq. 3.36: p(0.5) = 0.25, p'(0.5) = 0, p(2) = f(2),
    p'(2) = f'(2), p''(2) = p'''(2) = 0."""
    key = round(ar, 9)
    if key in _CP_POLY:
        return _CP_POLY[key]
    h = 1e-5
    f2 = _cp_f(ar, 2.0)
    df = (_cp_f(ar, 2.0 + h) - _cp_f(ar, 2.0 - h)) / (2 * h)
    u = 1.5
    A = np.array([[1, 0, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0], [1, u, u ** 2, u ** 3, u ** 4, u ** 5],
                  [0, 1, 2 * u, 3 * u ** 2, 4 * u ** 3, 5 * u ** 4], [0, 0, 2, 6 * u, 12 * u ** 2, 20 * u ** 3],
                  [0, 0, 0, 6, 24 * u, 60 * u ** 2]], dtype=float)
    c = np.linalg.solve(A, np.array([0.25, 0.0, f2, df, 0.0, 0.0]))
    _CP_POLY[key] = c.tolist()
    return _CP_POLY[key]


def fin_cp_fraction(ar: float, mach: float) -> float:
    """AER-01: CP position as a fraction of the MAC (Niskanen eqs. 3.34-3.36)."""
    if mach <= 0.5:
        return 0.25
    if mach >= 2.0:
        return _cp_f(ar, mach)
    c = _cp_poly(ar)
    u = mach - 0.5
    return sum(ci * u ** i for i, ci in enumerate(c))


def fin_fin_factor(n_tot: int) -> float:
    """Niskanen eq. 3.54: fin-fin interference of N_tot parallel fins."""
    if n_tot <= 4:
        return 1.0
    return FIN_INTERFERENCE.get(n_tot, 0.75)


def roll_angle_sum(angles: list, theta: float) -> float:
    """Niskanen eq. 3.52-3.53: sum of sin^2(theta - phi_k) over one set's fins; N/2 for N >= 3."""
    if len(angles) >= 3:
        return len(angles) / 2.0
    return sum(math.sin(theta - a) ** 2 for a in angles)


@dataclass
class Row:
    id: str
    name: str
    type: str
    cna: float                    # per rad, A_ref
    cp_x: float                   # m from the nose tip (all instances)
    cn: float                     # at alpha
    count: int = 1
    note: str = ""
    extra: dict = field(default_factory=dict)


def body_rows(m: geo.AeroModel, alpha: float) -> list:
    out = []
    aref = m.ref_area
    sinc = math.sin(alpha) / alpha if alpha > 1e-12 else 1.0
    for b in m.bodies:
        a0, a1 = math.pi * b.r_fore ** 2, math.pi * b.r_aft ** 2
        n = b.count
        x_mean = sum(i[0] for i in b.instances) / n if n else 0.0
        cna_pot = 2.0 * (a1 - a0) / aref * sinc if aref > 0 else 0.0
        cp_pot = (b.length * a1 - b.volume) / (a1 - a0) if abs(a1 - a0) > 1e-15 else b.length / 2.0
        lift_w = BODY_LIFT_K * b.planform_area / aref * math.sin(alpha) * sinc if aref > 0 else 0.0   # CN / alpha
        w = cna_pot + lift_w
        cp_local = (cna_pot * cp_pot + lift_w * b.planform_cx) / w if abs(w) > 1e-15 else (cp_pot if abs(a1 - a0) > 1e-15 else b.planform_cx)
        out.append(Row(b.id, b.name, b.type, n * w, x_mean + cp_local, n * w * alpha, n,
                       extra={"cna_potential": n * cna_pot, "cna_body_lift": n * lift_w, "cp_potential_x": x_mean + cp_pot}))
    return out


def fin_rows(m: geo.AeroModel, mach: float, alpha: float, theta: float) -> list:
    out = []
    aref = m.ref_area
    for f in m.fins:
        c1 = fin_cna1(f, mach, aref, alpha)
        per_set = []
        for k in range(f.sets):
            angles = [inst[3] for inst in f.instances[k * f.fin_count:(k + 1) * f.fin_count]]
            per_set.append(roll_angle_sum(angles, theta))
        cna = c1 * sum(per_set)
        cna *= fin_fin_factor(f.interference_count)
        tau = f.body_radius / (f.span + f.body_radius) if (f.span + f.body_radius) > 0 else 0.0
        kfb = 1.0 + tau
        cna *= kfb
        x = f.x_root + f.mac_lead + fin_cp_fraction(f.aspect_ratio, mach) * f.mac_length
        a_eff = min(abs(alpha), STALL_ANGLE)
        out.append(Row(f.id, f.name, f.type, cna, x, cna * a_eff, f.fin_count * f.sets,
                       extra={"cna_one_fin": c1, "k_fin_body": kfb, "n_tot": f.interference_count,
                              "fin_fin_factor": fin_fin_factor(f.interference_count), "mac_m": f.mac_length,
                              "mac_lead_m": f.mac_lead, "cp_fraction": fin_cp_fraction(f.aspect_ratio, mach)}))
    return out


def tube_fin_rows(m: geo.AeroModel, mach: float, alpha: float) -> list:
    """Tube fins (ESTIMATE): slender-body theory gives the normal force of a fin section as 2 q alpha times the
    growth of the cross-flow (apparent-mass) area over it (Barrowman's eq. 3.19 is its axisymmetric case).
    The N tubes around a body of radius r_b, each of outer radius r_t, are taken as filling the circle that
    circumscribes them, radius r_b + 2 r_t (exact for touching tubes, the 'automatic' radius), so
        CN_alpha = 2 pi ((r_b + 2 r_t)^2 - r_b^2) / A_ref * f_N,   f_N = min(1, N r_t / (pi (r_b + r_t)))
    with f_N the fraction of the tubes' circle that tubes occupy (1 when they touch). The CP is at the
    tubes' quarter chord. OpenRocket's own tube-fin method is not published; no tube-fin measurement is
    available to either; the result carries ESTIMATE."""
    out = []
    aref = m.ref_area
    for t in m.tube_fins:
        n = max(t.fin_count, 1)
        sets = max(len(t.instances) // n, 1)
        rb, rt = t.body_radius, t.outer_radius
        fill = min(1.0, n * rt / (math.pi * (rb + rt))) if (rb + rt) > 0 else 0.0
        cna_set = 2 * math.pi * ((rb + 2 * rt) ** 2 - rb * rb) / aref * fill if aref > 0 else 0.0
        cna = cna_set * sets
        x = t.instances[0][0] + 0.25 * t.length if t.instances else 0.0
        out.append(Row(t.id, t.name, "tube_fins", cna, x, cna * min(abs(alpha), STALL_ANGLE), len(t.instances),
                       note="tube fins: slender-body estimate (ESTIMATE)", extra={"fill": fill, "span_radius_m": rb + 2 * rt}))
    return out


def analyze(m: geo.AeroModel, mach: float = 0.3, alpha: float = 0.0, theta: float = 0.0) -> dict:
    """AER-01, AER-06: rows per component and the rocket's CN_alpha and CP at (Mach, alpha, roll angle theta)."""
    rows = body_rows(m, alpha) + fin_rows(m, mach, alpha, theta) + tube_fin_rows(m, mach, alpha)
    cna = sum(r.cna for r in rows)
    cp = sum(r.cna * r.cp_x for r in rows) / cna if abs(cna) > 1e-12 else float("nan")
    warnings = list(m.warnings)
    sets = len(m.fins) + len(m.tube_fins)
    if sets > 1:
        warnings.append({"code": "MULTIPLE_FIN_SETS", "message": f"{sets} fin sets summed as independent sets: approximate (AER-01)"})
    if abs(alpha) > VALID_ALPHA:
        warnings.append({"code": "ALPHA_ABOVE_10", "message": f"angle of attack {math.degrees(alpha):.1f} deg > 10 deg: Barrowman assumes small angles (AER-06)"})
    if 0 < m.fineness < VALID_SLENDER:
        warnings.append({"code": "NOT_SLENDER", "message": f"length/diameter {m.fineness:.2f} < 6: Barrowman assumes a slender body (AER-06)"})
    reg = regime(mach)
    if reg != "subsonic":
        warnings.append({"code": "ESTIMATE_" + reg.upper(), "message": f"Mach {mach:.2f} is {reg}: values are estimates (PLAN 8.6)"})
    if m.tube_fins:
        warnings.append({"code": "TUBE_FIN_ESTIMATE", "message": "tube fins: slender-body estimate, ESTIMATE (no published Barrowman method for tube fins)"})
    return {"mach": mach, "alpha_rad": alpha, "theta_rad": theta, "regime": reg, "badge": badge(mach, alpha, m.fineness),
            "cna": cna, "cp_x_m": cp, "cn": sum(r.cn for r in rows), "ref_length_m": m.ref_length, "ref_area_m2": m.ref_area,
            "rows": [r.__dict__ for r in rows], "approximate": sets > 1, "warnings": warnings}
