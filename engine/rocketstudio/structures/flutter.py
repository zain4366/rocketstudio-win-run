"""STR-02: fin flutter screening along the trajectory.

Martin, D. J., "Summary of flutter experiences as a guide to the preliminary design of lifting surfaces on missiles", NACA TN
4197 (1958), eq. 16, with the fin's own chordwise centre of mass instead of the report's fixed quarter chord:

    (V_f / a)^2 = G / [ DN A^3 / ((t/c)^3 (A + 2)) (lambda + 1) / 2 (p / p0) ],     DN = 24 epsilon kappa p0 / pi

G the shear modulus of a solid fin, a the speed of sound, p the air pressure, A = b^2 / S the aspect ratio of one exposed fin
(b its span from the body), lambda = tip / root chord, t / c the thickness over the root chord, epsilon c the distance of the
centre of mass behind the quarter chord. With epsilon = 0.25 the constant is the report's 39.3 psi (eq. 18). The worked
example of V-STR-01 (Apogee Components, Peak of Flight 615, 2023) uses the same form.

A screening formula: a uniform, solid, unswept-equivalent plate clamped at the root, up to about Mach 1.5. Elliptical and
freeform fins are flown through the formula as the trapezoid of the same root chord, span and area.
"""

from __future__ import annotations

import math

KAPPA = 1.4
P0 = 101325.0
MARGIN_WARN = 0.25                     # guidance of the worked example's author: below 25 % is poor
MARGIN_FAIL = 0.20                     # and below 20 % unsafe
MACH_VALID = 1.5


def centroid_x(root: float, tip: float, sweep: float) -> float:
    """Chordwise centre of area of a trapezoidal fin behind the root's leading edge."""
    return (2 * tip * sweep + tip ** 2 + sweep * root + tip * root + root ** 2) / (3 * (tip + root))


def epsilon(cx: float, root: float) -> float:
    return cx / root - 0.25


def denominator_constant(eps: float, p0: float = P0) -> float:
    """DN = 24 epsilon kappa p0 / pi (TN 4197; 39.3 psi at epsilon 0.25 and 14.696 psi)."""
    return 24.0 * eps * KAPPA * p0 / math.pi


def speed(shear_modulus: float, sound: float, pressure: float, aspect: float, taper: float, t_c: float, eps: float) -> float:
    """STR-02: the flutter speed (m/s), TN 4197 eq. 16. No flutter for a centre of mass at or ahead of the quarter chord."""
    if eps <= 0 or aspect <= 0 or pressure <= 0:
        return math.inf
    d = denominator_constant(eps, pressure) * aspect ** 3 / (t_c ** 3 * (aspect + 2.0)) * (taper + 1.0) / 2.0
    return sound * math.sqrt(shear_modulus / d) if d > 0 else math.inf


def verdict(margin: float, warn: float = MARGIN_WARN, fail: float = MARGIN_FAIL) -> str:
    """STR-02: pass at or above `warn`, fail below `fail`."""
    return "pass" if margin >= warn else ("warn" if margin >= fail else "fail")


def fin_shape(c: dict) -> dict:
    """The formula's inputs from a fin component of the design (trapezoidal, elliptical or freeform)."""
    from ..design.massprops import fin_planform
    pf = fin_planform(c)
    root, span, area = float(pf.root_chord), float(pf.span), float(pf.area)
    if root <= 0 or span <= 0 or area <= 0:
        return {"ok": False}
    if c["type"] == "trapezoid_fins":
        tip, cx = float(c["tip_chord_m"]), centroid_x(root, float(c["tip_chord_m"]), float(c["sweep_m"]))
        note = ""
    else:
        tip = max(2.0 * area / span - root, 0.0)
        cx = float(pf.cx)
        note = "taken as the trapezoid of the same root chord, span and area"
    return {"ok": True, "root_chord_m": root, "tip_chord_m": tip, "span_m": span, "area_m2": area, "aspect_ratio": span ** 2 / area,
            "taper_ratio": tip / root, "thickness_m": float(c["thickness_m"]), "thickness_ratio": float(c["thickness_m"]) / root,
            "cx_m": cx, "epsilon": epsilon(cx, root), "note": note}


def along(shape: dict, shear_modulus: float, t, airspeed, sound, pressure, warn: float = MARGIN_WARN, fail: float = MARGIN_FAIL) -> dict:
    """STR-02, UX-SR2: flutter speed against the flight's airspeed at every trajectory point; margin = V_f / V - 1."""
    pts, best = [], None
    for ti, v, a, p in zip(t, airspeed, sound, pressure):
        vf = speed(shear_modulus, a, p, shape["aspect_ratio"], shape["taper_ratio"], shape["thickness_ratio"], shape["epsilon"])
        pts.append({"t_s": ti, "speed_of_sound_m_s": a, "pressure_Pa": p, "airspeed_m_s": v, "flutter_m_s": vf if math.isfinite(vf) else None})
        if v > 0 and math.isfinite(vf):
            m = vf / v - 1.0
            if best is None or m < best[0]:
                best = (m, ti, v, vf, a)
    if best is None:
        return {"points": pts, "min_margin": None, "verdict": "pass" if pts else None, "worst": None}
    return {"points": pts, "min_margin": best[0], "verdict": verdict(best[0], warn, fail),
            "worst": {"t_s": best[1], "airspeed_m_s": best[2], "flutter_m_s": best[3], "mach": best[2] / best[4]}}
