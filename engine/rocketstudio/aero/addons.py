"""AER-13: drag of add-on parts on the body: camera shrouds, rail guides, raceways, brackets and fairings.

A small item standing in the body's turbulent boundary layer feels the mean dynamic pressure of the layer over its own
height, not the free stream's (NACA TM 1299: Tillmann, W., "Additional measurements of the drag of surface irregularities
in turbulent boundary layers", 1951):

    D = C_w q_mean f,        q_mean / q = (7/9) (h/delta)^(2/7)          for h <= delta   (1/7-power velocity profile)
                                        = 1 - (2/9) (delta/h)            for h >  delta

with f the item's own frontal area. The coefficients C_w are that report's (transcribed in validation/cases/V-AERO-03):
rail guides from its T-section mount, brackets from its plates (square plate 1.14, plates inclined to the flow), camera
shrouds from its hoods and solid wedges, raceways and fairings from its hoods. The report was measured at low speed. Above
Mach 0.5 bluff parts follow the stagnation pressure (Niskanen eq. 3.92), blunt bases the base pressure (eq. 3.94) and the
forebody gets the pressure drag of a cone of the ramp's angle mirrored at the wall (Niskanen App. B): an ESTIMATE.

Add-on parts give drag and mass only: no normal force and no shift of the centre of pressure.
"""

from __future__ import annotations

import math

KINDS = ("camera_shroud", "rail_guide", "raceway", "bracket", "fairing")
LABELS = {"camera_shroud": "Camera shroud", "rail_guide": "Rail guide", "raceway": "Raceway", "bracket": "Bracket",
          "fairing": "Fairing"}
SOURCE = "NACA TM 1299 (Tillmann 1951)"
MACH_MEASURED = 0.5                                # above this every add-on coefficient is an ESTIMATE

# share of the width x height rectangle that the frontal area fills, when no area is given (TM 1299 Figs. 4, 5)
FILL = {"camera_shroud": 1.0, "rail_guide": 500.0 / (25.0 * 41.0), "raceway": 800.0 / (17.0 * 68.0), "bracket": 1.0,
        "fairing": 800.0 / (17.0 * 68.0)}

PLATE_NORMAL = 1.14                                # square plate normal to the flow
# (angle deg, C_w), flow up the ramp and over the step (Fig. 13)
PLATE = ((1.4, 0.31), (3.1, 0.285), (3.9, 0.355), (6.2, 0.42), (8.7, 0.44), (90.0, PLATE_NORMAL))
WEDGE = ((1.4, 0.30), (2.85, 0.25), (5.7, 0.345), (9.0, 0.46), (90.0, PLATE_NORMAL))
# streamlined hoods (Figs. 5, 6): C_w against length / height at two ratios of height to layer thickness
HOOD_T_H = (6.0, 8.8, 11.8)
HOOD = ((17.0 / 77.3, (0.059, 0.039, 0.041)), (17.0 / 13.2, (0.044, 0.033, 0.034)))
# T-section suspension mount (Fig. 4)
T_SECTION = ((25.0 / 78.0, 0.85), (25.0 / 13.0, 1.03))
RANGE_H_DELTA = {"camera_shroud": (HOOD[0][0], HOOD[1][0]), "rail_guide": (T_SECTION[0][0], T_SECTION[1][0]),
                 "raceway": (HOOD[0][0], HOOD[1][0]), "fairing": (HOOD[0][0], HOOD[1][0])}


def _lin(table, x: float) -> float:
    if x <= table[0][0]:
        return table[0][1]
    for (a, fa), (b, fb) in zip(table, table[1:]):
        if x <= b:
            return fa + (fb - fa) * (x - a) / (b - a)
    return table[-1][1]


def _loglin(lo, hi, x: float) -> float:
    """Between two points (x, value) on a logarithmic x, held at the nearer one outside."""
    if x <= lo[0]:
        return lo[1]
    if x >= hi[0]:
        return hi[1]
    return lo[1] + (hi[1] - lo[1]) * math.log(x / lo[0]) / math.log(hi[0] / lo[0])


def qbar_ratio(h: float, delta: float) -> float:
    """AER-13: mean dynamic pressure over the height h of a 1/7-power layer of thickness delta / the free stream's."""
    if h <= 0:
        return 0.0
    if delta <= 0:
        return 1.0
    return (7.0 / 9.0) * (h / delta) ** (2.0 / 7.0) if h <= delta else 1.0 - (2.0 / 9.0) * delta / h


def hood_cw(length_over_height: float, h_over_delta: float) -> float:
    """AER-13: streamlined hood. Shorter than 6 heights: the slope of the first two points, down to 4 heights, then linear
    to the normal plate at zero length; longer than 11.8 heights: held (the extra length adds friction, see item_cw)."""
    v = [_loglin((HOOD[0][0], HOOD[0][1][k]), (HOOD[1][0], HOOD[1][1][k]), h_over_delta) for k in range(3)]
    t = length_over_height
    if t >= HOOD_T_H[0]:
        return _lin(tuple(zip(HOOD_T_H, v)), t)
    at4 = v[0] + (v[0] - v[1]) / (HOOD_T_H[1] - HOOD_T_H[0]) * (HOOD_T_H[0] - 4.0)
    if t >= 4.0:
        return _lin(((4.0, at4), (HOOD_T_H[0], v[0])), t)
    return PLATE_NORMAL + (at4 - PLATE_NORMAL) * max(t, 0.0) / 4.0


def ramp_angle_deg(height: float, nose_length: float) -> float:
    return math.degrees(math.atan2(height, nose_length)) if height > 0 else 0.0


def item_cw(kind: str, height: float, delta: float, length: float = 0.0, nose_length: float = 0.0, base_fraction: float = 1.0,
            angle_deg: float = 90.0) -> dict:
    """AER-13: the low-speed coefficient of one item on its own frontal area.

    Returns {"C_w" (on the mean dynamic pressure over the item), "q_ratio", "c_w" (on the free stream's), "streamlined",
    "blunt" (the two parts of C_w that scale differently with Mach), "bluff", "h_over_delta"}. base_fraction is the share of
    a camera shroud's frontal area that ends in a blunt base (0: faired back to the body, 1: cut off square)."""
    if kind not in KINDS:
        raise ValueError(f"add-on kind must be one of {', '.join(KINDS)}")
    hd = height / delta if delta > 0 else math.inf
    bluff = blunt = streamlined = 0.0
    if kind == "rail_guide":
        bluff = _loglin(T_SECTION[0], T_SECTION[1], hd)
    elif kind == "bracket":
        bluff = _lin(PLATE, angle_deg)
    elif kind == "camera_shroud":
        b = min(max(base_fraction, 0.0), 1.0)
        streamlined = (1.0 - b) * hood_cw(length / height if height > 0 else 0.0, hd)
        blunt = b * _lin(WEDGE, ramp_angle_deg(height, nose_length))
    else:
        streamlined = hood_cw(length / height if height > 0 else 0.0, hd)
    cw = bluff + blunt + streamlined
    q = qbar_ratio(height, delta)
    return {"C_w": cw, "q_ratio": q, "c_w": cw * q, "streamlined": streamlined, "blunt": blunt, "bluff": bluff,
            "h_over_delta": hd}


def forebody_wave(height: float, nose_length: float, mach: float) -> float:
    """AER-13: rise of the forebody pressure drag over its low-speed value, from the cone of the ramp's angle mirrored at
    the wall (Niskanen App. B through aero.drag.nose_pressure_cd); 0 at Mach 0. ESTIMATE."""
    from .drag import nose_pressure_cd
    if height <= 0:
        return 0.0
    f_n = max(nose_length, 1e-9) / (2.0 * height)
    phi = math.atan2(height, max(nose_length, 1e-9))
    return max(nose_pressure_cd("conical", 0.0, f_n, phi, mach) - nose_pressure_cd("conical", 0.0, f_n, phi, 0.0), 0.0)


def cd_area(kind: str, area: float, height: float, delta: float, mach: float, length: float = 0.0, nose_length: float = 0.0,
            base_fraction: float = 1.0, angle_deg: float = 90.0) -> tuple[float, dict]:
    """AER-13: drag area (m^2, on the free-stream dynamic pressure) of one item at a Mach number, and its coefficient."""
    from .drag import base_cd, stagnation_cd
    it = item_cw(kind, height, delta, length, nose_length, base_fraction, angle_deg)
    cw = (it["bluff"] * stagnation_cd(mach) / stagnation_cd(0.0) + it["blunt"] * base_cd(mach) / base_cd(0.0) + it["streamlined"])
    if kind in ("camera_shroud", "raceway", "fairing"):
        cw += forebody_wave(height, nose_length, mach)
    return cw * it["q_ratio"] * area, it


def frontal_area(kind: str, width: float, height: float, given: float = 0.0) -> float:
    """The item's own frontal area: the given one, or width x height x the fill of the tested section."""
    return given if given > 0 else width * height * FILL[kind]


def validity(kind: str, height: float, deltas: list, length: float, nose_length: float, base_fraction: float, angle_deg: float,
             mach: float) -> tuple[list, str]:
    """AER-13: the notes and the badge (PLAN 8.13) of one drag row: the source, then every input outside what was measured.
    An input outside the measured range or an interpolation across a gap in the data is an ESTIMATE."""
    out = [f"{LABELS[kind]}: coefficient from {SOURCE}, on the mean dynamic pressure of the boundary layer over its height"]
    rng = RANGE_H_DELTA.get(kind)
    hd = [height / d for d in deltas if d > 0]
    if rng and hd and (min(hd) < rng[0] * 0.999 or max(hd) > rng[1] * 1.001):
        out.append(f"height / boundary layer {min(hd):.2g} to {max(hd):.2g} is outside the measured {rng[0]:.2g} to {rng[1]:.2g}: "
                   "the nearest measured value is used, an ESTIMATE")
    if kind in ("raceway", "fairing") or (kind == "camera_shroud" and base_fraction < 1.0):
        t = length / height if height > 0 else 0.0
        if t < HOOD_T_H[0]:
            out.append(f"length / height {t:.1f} is below the measured {HOOD_T_H[0]:g} to {HOOD_T_H[-1]:g}: extrapolated toward a plate")
        elif t > HOOD_T_H[-1]:
            out.append(f"length / height {t:.1f} is above the measured {HOOD_T_H[-1]:g}: friction on the extra length is added")
    if kind == "bracket" and 8.7 < angle_deg < 90.0:
        out.append(f"plate angle {angle_deg:.0f} deg: interpolated between 8.7 deg and the normal plate")
    if kind == "camera_shroud" and base_fraction > 0.0:
        a = ramp_angle_deg(height, nose_length)
        if a > 9.0:
            out.append(f"front ramp {a:.0f} deg: interpolated between the measured 9 deg wedge and a normal plate")
    if mach > MACH_MEASURED:
        out.append(f"measured at low speed; above Mach {MACH_MEASURED:g} the scaling with Mach is an ESTIMATE")
    return out, "VERIFIED" if len(out) == 1 else "ESTIMATE"


def extra_friction_area(kind: str, height: float, length: float) -> float:
    """Wetted area (m^2) the item adds beyond the longest tested one (11.8 heights): its two sides."""
    if kind not in ("raceway", "fairing"):
        return 0.0
    return 2.0 * height * max(length - HOOD_T_H[-1] * height, 0.0)
