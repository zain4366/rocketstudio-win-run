"""AER-02, AER-07: zero-angle drag build-up vs Mach (Niskanen 2013 section 3.4 and Appendix B).

Every coefficient is on the rocket's reference area A_ref unless named "bullet" (on the part's own
area, Niskanen's CD subscript dot). Equation numbers are Niskanen 2013's.

Skin friction (3.4.2), Reynolds number on the rocket length L (eq. 3.12), fully turbulent:
  Cf = 1.48e-2 for R < 1e4; 1 / (1.50 ln R - 5.6)^2 (eq. 3.78); the roughness-limited value
  0.032 (Rs/L)^0.2 (eq. 3.80) above R_crit = 51 (Rs/L)^-1.039 (eq. 3.79), Rs from the part's finish
  (data/aero/roughness.json, Table 3.2). Compressibility: subsonic Cf (1 - 0.1 M^2) (3.82);
  supersonic turbulent Cf / (1 + 0.15 M^2)^0.58 (3.83), roughness-limited Cf / (1 + 0.18 M^2) (3.84),
  never below the turbulent value. Each part uses the larger of the turbulent and its own
  roughness-limited coefficient (eq. 3.81 as a maximum, continuous at R_crit).
  CD_friction = [(1 + 1/(2 f_B)) sum Cf_i A_wet,body,i + sum (1 + 2 t/c_MAC) Cf_j A_wet,fin,j] / A_ref (3.85).
Pressure (3.4.3, 3.4.4, Appendix B):
  nose cones and shoulders, Mach 0: 0.8 sin^2(phi), phi the joint angle at the aft end (3.86); above,
  conical noses Hoerner's supersonic value (B.4) from Mach 1.3, 1.0 sin(eps) at Mach 1 (B.6) with the
  slope of (B.5), a cubic between 1 and 1.3, and a M^b + CD0 below Mach 1 fitted to the Mach 1 value and
  slope (3.87); ogives the cone's value times 0.72 (k - 0.5)^2 + 0.82 (B.8); other shapes (ellipsoid,
  power, parabolic, Haack: Stoney's fineness-3 curves, B.3, are not published in the documentation)
  the ogive rule at its minimum, k = 0.5 (ESTIMATE). Shoulders: the same on A_aft - A_fore.
  boattails (3.88): base drag of the step times 1 (gamma < 1), (3 - gamma)/2 (1..3), 0 (> 3),
  gamma = l / (d1 - d2), on A_fore - A_aft.
  fins: leading edge (3.89) for rounded edges, the stagnation value (3.90, B.2) for square edges, times
  cos^2 of the leading-edge angle (3.91); trailing edge the base drag (square), half of it (rounded),
  0 (airfoil, bevelled) (3.92); on N t s (3.93). An airfoil is blunt only over its leading-edge radius
  (T32a, ADR-037): (3.89) acts on the height 2 r, r = 1.1019 (t/c)^2 c (NACA 4-digit, Abbott and von
  Doenhoff 1959), and its thickness adds the thin-section wave drag below; a bevelled plate, sharp at
  both edges, has the wave drag alone.
  Thin-section wave drag: K (t/c)^2 / sqrt(M^2 - 1) on the exposed fin area (Ackeret's linear theory 1925;
  DATCOM 4.1.5.1), K = 16/3 biconvex (used for airfoils), 2 c/b for a plate bevelled over the length b at
  both edges (4 for a double wedge, b = c/2); 1/sqrt(M^2 - 1) is held at cot(sweep) once the leading edge
  is subsonic and at its value for Mach 1.2 below that; faded in from Mach 0.9 to 1.1. ESTIMATE.
Base (3.4.5): 0.12 + 0.13 M^2 below Mach 1, 0.25/M above (3.94), on the area where the body steps down
  (or ends). Power on (AER-07): the area of the thrusting motors is removed from that base area
  (Niskanen p. 50-51): a base the size of the motor has no base drag while it burns.
Parasitic (3.4.6): launch lugs max(1.3 - 0.3 l/d, 1) CD_stag (3.95) on pi r_ext^2 - pi r_int^2 max(1 - l/d, 0)
  (3.96); rail buttons as lugs of the same frontal area with l = d (p. 52). CD_stag = 0.85 q_stag/q (B.1-B.2).
Tube fins: friction on the tubes' outer and inner surfaces; their leading-edge annulus at the stagnation
  value and the trailing-edge annulus at the base value (rocketstudio; ESTIMATE).
A part with a drag override contributes exactly its override (with its subtree when the override covers
  the subtree), as in the .ork file's meaning.
Mach above 0.8: ESTIMATE (PLAN 8.6).
"""

from __future__ import annotations

import functools

import math
from dataclasses import dataclass

from . import addons
from . import barrowman as bm
from . import geometry as geo

GAMMA = 1.4
R_AIR = 287.053          # J/(kg K), PLAN 8.1
LOW_RE = 1.0e4


# ----------------------------------------------------------------------------- atmosphere

@dataclass
class Air:
    temperature_K: float = 288.15
    pressure_Pa: float = 101325.0

    @property
    def density(self) -> float:
        return self.pressure_Pa / (R_AIR * self.temperature_K)

    @property
    def speed_of_sound(self) -> float:
        return math.sqrt(GAMMA * R_AIR * self.temperature_K)

    @property
    def viscosity(self) -> float:
        """Dynamic viscosity, Sutherland's law as in the US Standard Atmosphere 1976."""
        T = self.temperature_K
        return 1.458e-6 * T ** 1.5 / (T + 110.4)

    @property
    def kinematic_viscosity(self) -> float:
        return self.viscosity / self.density


def isa(altitude_m: float = 0.0) -> Air:
    """US Standard Atmosphere 1976 troposphere and lower stratosphere (PLAN 8.1)."""
    h = max(min(altitude_m, 20000.0), -500.0)
    if h <= 11000.0:
        T = 288.15 - 0.0065 * h
        p = 101325.0 * (T / 288.15) ** (9.80665 / (0.0065 * R_AIR))
    else:
        T = 216.65
        p = 22632.06 * math.exp(-9.80665 * (h - 11000.0) / (R_AIR * T))
    return Air(T, p)


# ----------------------------------------------------------------------------- closed forms

def cf_turbulent(re: float) -> float:
    """Niskanen eqs. 3.78, 3.81 (smooth turbulent; constant below R = 1e4)."""
    if re < LOW_RE:
        return 1.48e-2
    return 1.0 / (1.50 * math.log(re) - 5.6) ** 2


def cf_rough(rs: float, length: float) -> float:
    """Niskanen eq. 3.80 (roughness-limited)."""
    if rs <= 0 or length <= 0:
        return 0.0
    return 0.032 * (rs / length) ** 0.2


def re_critical(rs: float, length: float) -> float:
    """Niskanen eq. 3.79."""
    if rs <= 0 or length <= 0:
        return math.inf
    return 51.0 * (rs / length) ** -1.039


def _cf_sub(cf_turb: float, cf_r: float, mach: float) -> float:
    return max(cf_turb, cf_r) * (1.0 - 0.1 * mach * mach)                     # eq. 3.82


def _cf_sup(cf_turb: float, cf_r: float, mach: float) -> float:
    t = cf_turb / (1.0 + 0.15 * mach * mach) ** 0.58                          # eq. 3.83
    r = cf_r / (1.0 + 0.18 * mach * mach)                                     # eq. 3.84
    return max(t, r)


CF_BLEND = (0.9, 1.1)    # transonic blend of the subsonic and supersonic corrections (ESTIMATE region)


def cf_compressible(cf_turb: float, cf_r: float, mach: float) -> float:
    """Niskanen eqs. 3.82-3.84 and the rule after them (the larger of the corrected turbulent and
    roughness-limited values). The two corrections disagree by a few percent at Mach 1, so between Mach 0.9
    and 1.1 they are blended with a smoothstep (Niskanen p. 19: the transonic region is interpolated)."""
    lo, hi = CF_BLEND
    if mach <= lo:
        return _cf_sub(cf_turb, cf_r, mach)
    if mach >= hi:
        return _cf_sup(cf_turb, cf_r, mach)
    u = (mach - lo) / (hi - lo)
    w = u * u * (3 - 2 * u)
    return (1 - w) * _cf_sub(cf_turb, cf_r, mach) + w * _cf_sup(cf_turb, cf_r, mach)


def stagnation_cd(mach: float) -> float:
    """Niskanen eqs. B.1-B.2: blunt-cylinder pressure drag 0.85 q_stag / q."""
    if mach < 1.0:
        q = 1.0 + mach * mach / 4.0 + mach ** 4 / 40.0
    else:
        q = 1.84 - 0.76 / mach ** 2 + 0.166 / mach ** 4 + 0.035 / mach ** 6
    return 0.85 * q


def base_cd(mach: float) -> float:
    """Niskanen eq. 3.94."""
    return 0.12 + 0.13 * mach * mach if mach < 1.0 else 0.25 / mach


def fin_le_cd(mach: float) -> float:
    """Niskanen eq. 3.89: rounded leading edge, flow perpendicular to it."""
    if mach < 0.9:
        return (1.0 - mach * mach) ** -0.417 - 1.0
    if mach < 1.0:
        return 1.0 - 1.785 * (mach - 0.9)
    return 1.214 - 0.502 / mach ** 2 + 0.1095 / mach ** 4


def boattail_factor(gamma: float) -> float:
    """Niskanen eq. 3.88: 1 below 1, (3 - gamma)/2 between 1 and 3, 0 above."""
    if gamma < 1.0:
        return 1.0
    if gamma > 3.0:
        return 0.0
    return (3.0 - gamma) / 2.0


def lug_cd(length: float, diameter: float, mach: float) -> float:
    """Niskanen eq. 3.95 (on the area of eq. 3.96)."""
    ld = length / diameter if diameter > 0 else 0.0
    return max(1.3 - 0.3 * ld, 1.0) * stagnation_cd(mach)


def lug_area(r_ext: float, r_int: float, length: float) -> float:
    """Niskanen eq. 3.96."""
    d = 2 * r_ext
    return math.pi * r_ext ** 2 - math.pi * r_int ** 2 * max(1.0 - length / d, 0.0) if d > 0 else 0.0


# rail buttons: circular cylinders in cross flow inside the body's boundary layer -------------------------

# Circular cylinder in cross flow, drag coefficient on its profile area against Mach: Gowen, F. E. and Perkins,
# E. W., "Drag of circular cylinders for a wide range of Reynolds numbers and Mach numbers", NACA TN 2960
# (1953), Fig. 7 (values as tabulated from that figure in OpenRocket 24.12, RailButtonCalc; checked against the
# figure's shape: 1.2 subsonic, 2.1 peak near Mach 1, 1.33 supersonic). Constant beyond the last point.
CYL_MACH = (0.0, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.6, 2.0, 2.8)
CYL_CD = (1.2, 1.22, 1.25, 1.3, 1.4, 1.5, 1.6, 2.1, 1.5, 1.45, 1.33)
BL_EXPONENT = 7.0                 # u/U = (y/delta)^(1/7): turbulent flat-plate profile (Schlichting, ch. 21)


def cylinder_cd(mach: float) -> float:
    """AER-02: NACA TN 2960 Fig. 7, linear between the tabulated points."""
    m = max(mach, 0.0)
    if m >= CYL_MACH[-1]:
        return CYL_CD[-1]
    for k in range(len(CYL_MACH) - 1):
        if m <= CYL_MACH[k + 1]:
            t = (m - CYL_MACH[k]) / (CYL_MACH[k + 1] - CYL_MACH[k])
            return CYL_CD[k] + t * (CYL_CD[k + 1] - CYL_CD[k])
    return CYL_CD[-1]


def boundary_layer_thickness(x: float, re_x: float) -> float:
    """Turbulent flat-plate boundary layer from the nose tip: delta = 0.37 x Re_x^-0.2 (Prandtl; Schlichting)."""
    return 0.37 * x * re_x ** -0.2 if x > 0 and re_x > 0 else 0.0


@functools.lru_cache(maxsize=65536)
def _cd_u8(mach: float, u0: float, u1: float) -> float:
    """Exact 7 * integral of Cd(M u) u^8 du from u0 to u1 (Cd piecewise linear in Mach).
    Memoised (T13): a pure function of three floats, so a cached value is the same double; a rocket's rail buttons
    give the same arguments on every edit that does not move them (the Designer's live numbers, QA-04)."""
    if u1 <= u0:
        return 0.0
    cuts = sorted({u0, u1, *(mk / mach for mk in CYL_MACH if mach > 0 and u0 < mk / mach < u1)})
    tot = 0.0
    for a, b in zip(cuts, cuts[1:]):
        um = 0.5 * (a + b) * mach
        k = next((i for i in range(len(CYL_MACH) - 1) if um <= CYL_MACH[i + 1]), None)
        if k is None:
            c0, c1 = CYL_CD[-1], 0.0
        else:
            c1 = (CYL_CD[k + 1] - CYL_CD[k]) / (CYL_MACH[k + 1] - CYL_MACH[k])
            c0 = CYL_CD[k] - c1 * CYL_MACH[k]
        tot += 7.0 * (c0 * (b ** 9 - a ** 9) / 9.0 + c1 * mach * (b ** 10 - a ** 10) / 10.0)
    return tot


def protrusion_cd_area(parts: list, delta: float, mach: float) -> float:
    """AER-02: drag area (m^2, on the free-stream dynamic pressure) of a cylinder standing out of the body,
    given as [(y0, y1, width)] from the body surface: sum of width * integral of Cd(M_local) (u/U)^2 dy, with
    the 1/7-power velocity profile inside the boundary layer (Hoerner, Fluid-Dynamic Drag, ch. 8: a
    protuberance feels the dynamic pressure of the layer it stands in)."""
    tot = 0.0
    cd_out = cylinder_cd(mach)
    for y0, y1, w in parts:
        if y1 <= y0 or w <= 0:
            continue
        if delta > 0:
            a, b = min(y0, delta), min(y1, delta)
            if b > a:
                tot += w * delta * _cd_u8(mach, (a / delta) ** (1 / BL_EXPONENT), (b / delta) ** (1 / BL_EXPONENT))
        a, b = max(y0, delta), max(y1, delta)
        tot += w * cd_out * (b - a)
    return tot


def rail_button_parts(p) -> list:
    """Base, waist (inner diameter) and flange of a rail button, from the body surface outward."""
    h = p.length
    hb = min(max(p.base_height, 0.0), h)
    hf = min(max(p.flange_height, 0.0), h - hb)
    d_out, d_in = 2 * p.outer_radius, 2 * p.inner_radius if p.inner_radius > 0 else 2 * p.outer_radius
    return [(0.0, hb, d_out), (hb, h - hf, d_in), (h - hf, h, d_out)]


# nose pressure drag ---------------------------------------------------------------

def _cone_sup(f_n: float, mach: float) -> float:
    """B.4 (Mach >= 1.3)."""
    return 2.1 / (1 + 4 * f_n * f_n) + 0.5 / math.sqrt((1 + 4 * f_n * f_n) * (mach * mach - 1))


def _cone_m1(f_n: float) -> tuple[float, float]:
    """B.6 value and B.5 slope at Mach 1."""
    eps = math.atan(1.0 / (2 * f_n)) if f_n > 0 else math.pi / 2
    cd1 = 1.0 * math.sin(eps)
    return cd1, 4.0 / (GAMMA + 1) * (1 - 0.5 * cd1)


def _cone_transonic(f_n: float, mach: float) -> float:
    """Cubic between Mach 1 (B.6, B.5) and 1.3 (B.4 value and slope)."""
    y0, d0 = _cone_m1(f_n)
    y1 = _cone_sup(f_n, 1.3)
    h = 1e-6
    d1 = (_cone_sup(f_n, 1.3 + h) - _cone_sup(f_n, 1.3 - h)) / (2 * h)
    return bm._hermite(mach, 1.0, 1.3, y0, y1, d0, d1)


def _subsonic_fit(cd0: float, cd1: float, slope1: float, mach: float) -> float:
    """Niskanen eq. 3.87: a M^b + CD0 with a, b from the Mach 1 value and slope (non-decreasing, zero
    slope at Mach 0); constant CD0 when the Mach 1 value is not above it."""
    a = cd1 - cd0
    if a <= 1e-12 or slope1 <= 0:
        return cd0
    b = max(slope1 / a, 1.0)
    return a * mach ** b + cd0


def shape_factor(shape: str, k: float) -> float:
    """B.8 for ogives (k the ogive parameter); its minimum 0.82 for the shapes without published curves."""
    if shape == "ogive":
        return 0.72 * (k - 0.5) ** 2 + 0.82
    if shape == "conical":
        return 1.0
    return 0.82


def nose_pressure_cd(shape: str, k: float, f_n: float, joint_angle: float, mach: float) -> float:
    """AER-02: pressure drag of a nose cone (on its base area): 3.86-3.87, B.2-B.8 (module text)."""
    cd0 = 0.8 * math.sin(joint_angle) ** 2
    if f_n <= 1e-6:
        return stagnation_cd(mach)
    fac = shape_factor(shape, k)
    if mach >= 1.3:
        return fac * _cone_sup(f_n, mach)
    if mach >= 1.0:
        return fac * _cone_transonic(f_n, mach)
    cd1, s1 = _cone_m1(f_n)
    return _subsonic_fit(cd0, fac * cd1, fac * s1, mach)


def _slope_end(part: geo.BodyPart) -> float:
    """|dr/dx| of the outer profile at the part's aft end."""
    L = part.length
    if L <= 0 or part.radius_fn is None:
        return 0.0
    h = L * 1e-4
    import numpy as np
    r = np.asarray(part.radius_fn(np.array([L - h, L])), dtype=float)
    return abs(float(r[1] - r[0]) / h)


NACA_LE_RADIUS = 1.1019       # r / c = 1.1019 (t/c)^2, NACA 4-digit
K_BICONVEX = 16.0 / 3.0
WAVE_FADE = (0.9, 1.1)       # Mach numbers between which the wave drag grows from nothing
WAVE_MACH_MIN = 1.2          # linear theory has no finite value at Mach 1


def wave_cd(t_c: float, k: float, mach: float, sweep_rad: float = 0.0) -> float:
    """AER-02 (T32a): wave drag of a thin section at no angle of attack, on its planform area (see the module text)."""
    lo, hi = WAVE_FADE
    if mach <= lo:
        return 0.0
    u = min((mach - lo) / (hi - lo), 1.0)
    b = 1.0 / math.sqrt(max(mach, WAVE_MACH_MIN) ** 2 - 1.0)
    tan = abs(math.tan(sweep_rad))
    if tan * b > 1.0:
        b = 1.0 / tan
    return u * u * (3 - 2 * u) * k * t_c * t_c * b


def bevel_k(chord: float, bevel: float) -> float:
    """K of a flat plate bevelled over `bevel` at the leading and the trailing edge: 2 c/b, at least a double wedge's 4."""
    b = min(max(bevel, 1e-9), chord / 2.0)
    return 2.0 * chord / b if chord > 0 else 0.0


def _fin_pressure(f, mach: float) -> float:
    """Pressure drag of one airfoil or bevelled fin as CD times its area (m^2)."""
    c = f.mac_length
    if c <= 0:
        return 0.0
    t_c = f.thickness / c
    if f.cross_section == "bevelled":
        return wave_cd(t_c, bevel_k(c, f.bevel), mach, f.gamma_le) * f.area
    blunt = min(2.0 * NACA_LE_RADIUS * t_c * t_c * c, f.thickness)
    return fin_le_cd(mach) * math.cos(f.gamma_le) ** 2 * blunt * f.span + wave_cd(t_c, K_BICONVEX, mach, f.gamma_le) * f.area


# ----------------------------------------------------------------------------- build-up

def _next_fore(model: geo.AeroModel) -> dict:
    """For every body part instance: the fore radius of the body part that follows it (0 if none)."""
    ends = {}
    starts = {}
    for b in model.bodies:
        for (x, y, z) in b.instances:
            starts.setdefault((round(x, 9), round(y, 6), round(z, 6)), []).append(b.r_fore)
    for b in model.bodies:
        out = []
        for (x, y, z) in b.instances:
            nxt = starts.get((round(x + b.length, 9), round(y, 6), round(z, 6)), [])
            out.append(max(nxt) if nxt else 0.0)
        ends[b.id] = out
    return ends


def build_up(model: geo.AeroModel, mach: float, air: Air | None = None, power_on: bool = False,
             motor_area: dict | None = None) -> dict:
    """AER-02, AER-07: CD at zero angle of attack, total and per component (on A_ref).

    `motor_area` maps a body part id to the exit area (m^2) of the motors thrusting into its base while
    the motor burns (power on); see stability.motor_base_areas."""
    return _finish(_core(model, mach, air), power_on, motor_area or {})


def build_up_pair(model: geo.AeroModel, mach: float, air: Air | None = None, motor_area: dict | None = None):
    """build_up power off and power on from one pass over the parts (T13: only the bodies' base areas differ;
    each result is the one build_up gives, bit for bit, ADR-013 decision 20)."""
    core = _core(model, mach, air)
    return _finish(core, False, {}), _finish(core, True, motor_area or {})


def _core(model: geo.AeroModel, mach: float, air: Air | None):
    """Every per-part drag term at one Mach except the bodies' base drag (which depends on the power state)."""
    air = air or isa(0.0)
    aref = model.ref_area
    L = model.length
    v = mach * air.speed_of_sound
    re = v * L / air.kinematic_viscosity if L > 0 else 0.0
    cf_t = cf_turbulent(re)
    fb = model.fineness
    body_k = 1.0 + 1.0 / (2.0 * fb) if fb > 0 else 1.0
    rows = []
    nxt = _next_fore(model)
    cdb = base_cd(mach)
    stag = stagnation_cd(mach)

    def cfc(rs):
        return cf_compressible(cf_t, cf_rough(rs, L), mach)

    for b in model.bodies:
        n = b.count
        fr = cfc(b.roughness_m) * b.wetted_area * n * body_k / aref
        pr = 0.0
        a0, a1 = math.pi * b.r_fore ** 2, math.pi * b.r_aft ** 2
        if a1 > a0 + 1e-15:                                     # nose cone or shoulder
            dr = b.r_aft - b.r_fore
            f_n = b.length / (2 * dr) if dr > 0 else 0.0
            phi = math.atan(_slope_end(b))
            pr = nose_pressure_cd(b.shape if b.type != "body_tube" else "conical", b.shape_param, f_n, phi, mach) * (a1 - a0) * n / aref
        elif a0 > a1 + 1e-15:                                   # boattail
            g = b.length / (2 * (b.r_fore - b.r_aft))
            pr = cdb * boattail_factor(g) * (a0 - a1) * n / aref
        base_area = sum(max(a1 - math.pi * rn ** 2, 0.0) for rn in nxt[b.id])
        rows.append({"id": b.id, "name": b.name, "type": b.type, "friction": fr, "pressure": pr, "base": None,
                     "override": b.cd_override, "_base_area": base_area})
    for f in model.fins:
        nfin = f.fin_count * f.sets
        thick = 1.0 + 2.0 * f.thickness / f.mac_length if f.mac_length > 0 else 1.0
        fr = cfc(f.roughness_m) * 2.0 * f.area * nfin * thick / aref
        if f.cross_section in ("square", "rounded"):           # this order of the products since T12: the same bits (ADR-037 decision 4)
            cos2 = math.cos(f.gamma_le) ** 2
            le, te = (stag, cdb) if f.cross_section == "square" else (fin_le_cd(mach), cdb / 2.0)
            pr = (le * cos2 + te) * nfin * f.thickness * f.span / aref
        else:
            pr = _fin_pressure(f, mach) * nfin / aref
        rows.append({"id": f.id, "name": f.name, "type": f.type, "friction": fr, "pressure": pr, "base": 0.0,
                     "override": f.cd_override})
    for t in model.tube_fins:
        n = len(t.instances)
        wet = 2 * math.pi * (t.outer_radius + t.inner_radius) * t.length * n
        fr = cfc(t.roughness_m) * wet / aref
        ann = math.pi * (t.outer_radius ** 2 - t.inner_radius ** 2) * n
        rows.append({"id": t.id, "name": t.name, "type": "tube_fins", "friction": fr, "pressure": stag * ann / aref,
                     "base": cdb * ann / aref, "override": t.cd_override})
    for p in model.protuberances:
        n = len(p.instances)
        if p.type == "add_on":
            rows.append(_addon_row(p, model, mach, v, air, aref, cfc))
            continue
        fr = cfc(p.roughness_m) * p.wetted_area * n / aref
        if p.type == "launch_lug":
            pr = lug_cd(p.length, 2 * p.outer_radius, mach) * lug_area(p.outer_radius, p.inner_radius, p.length) * n / aref
        else:
            # a cylinder in cross flow (its total drag: no separate friction), in the boundary layer at its station
            fr = 0.0
            parts = rail_button_parts(p)
            pr = 0.0
            for inst in p.instances:
                x = max(inst[0] - model.x_front, 0.0)
                pr += protrusion_cd_area(parts, boundary_layer_thickness(x, v * x / air.kinematic_viscosity), mach)
            pr /= aref
        rows.append({"id": p.id, "name": p.name, "type": p.type, "friction": fr, "pressure": pr, "base": 0.0,
                     "override": p.cd_override})
    return {"mach": mach, "rows": rows, "cdb": cdb, "aref": aref, "reynolds": re, "cf_turbulent": cf_t, "fineness": fb}


def _addon_row(p, model: geo.AeroModel, mach: float, v: float, air: Air, aref: float, cfc) -> dict:
    """AER-13: the drag row of one add-on part (every instance in the boundary layer at its own station), with the notes on
    what its coefficient is valid for."""
    a = p.addon
    shape = {"length": p.length, "nose_length": a["nose_length"], "base_fraction": a["base_fraction"], "angle_deg": a["angle_deg"]}
    pr, deltas = 0.0, []
    for inst in p.instances:
        x = max(inst[0] - model.x_front, 0.0)
        dl = boundary_layer_thickness(x, v * x / air.kinematic_viscosity)
        deltas.append(dl)
        pr += addons.cd_area(a["kind"], p.frontal_area, a["height"], dl, mach, **shape)[0]
    fr = cfc(p.roughness_m) * addons.extra_friction_area(a["kind"], a["height"], p.length) * len(p.instances) / aref
    notes, badge = addons.validity(a["kind"], a["height"], deltas, p.length, a["nose_length"], a["base_fraction"], a["angle_deg"], mach)
    return {"id": p.id, "name": p.name, "type": p.type, "kind": a["kind"], "friction": fr, "pressure": pr / aref, "base": 0.0,
            "override": p.cd_override, "badge": badge, "notes": notes}


def _finish(core: dict, power_on: bool, motor_area: dict) -> dict:
    """The bodies' base drag for the power state, then the totals (the order of every sum as before T13)."""
    mach, cdb, aref = core["mach"], core["cdb"], core["aref"]
    rows = []
    for r0 in core["rows"]:
        r = dict(r0)
        if "_base_area" in r:
            base_area = r.pop("_base_area")
            if power_on and r["id"] in motor_area:
                base_area = max(base_area - motor_area[r["id"]], 0.0)
            r["base"] = cdb * base_area / aref
        rows.append(r)
    for r in rows:
        r["total"] = r["friction"] + r["pressure"] + r["base"]
        if r["override"] is not None:
            r["friction"], r["pressure"], r["base"], r["total"] = 0.0, 0.0, 0.0, float(r["override"])
            r["overridden"] = True
    tot = {k: sum(r[k] for r in rows) for k in ("friction", "pressure", "base", "total")}
    return {"mach": mach, "power_on": power_on, "cd": tot["total"], "friction_cd": tot["friction"], "pressure_cd": tot["pressure"],
            "base_cd": tot["base"], "reynolds": core["reynolds"], "cf_turbulent": core["cf_turbulent"], "fineness": core["fineness"],
            "rows": rows, "regime": bm.regime(mach),
            "badge": "ESTIMATE" if mach >= 0.8 or any(r.get("badge") == "ESTIMATE" and r["override"] is None for r in rows) else "VERIFIED",
            "ref_area_m2": aref}


def curve(model: geo.AeroModel, machs, air: Air | None = None, power_on: bool = False, motor_area: dict | None = None) -> dict:
    """AER-02: total and component CD over a Mach list (both power states when asked by the caller)."""
    return _curve_of([build_up(model, float(m), air, power_on, motor_area) for m in machs], power_on)


def curve_pair(model: geo.AeroModel, machs, air: Air | None = None, motor_area: dict | None = None):
    """curve power off and power on in one pass (T13 live numbers); each equals curve's result bit for bit."""
    pairs = [build_up_pair(model, float(m), air, motor_area) for m in machs]
    return _curve_of([a for a, _ in pairs], False), _curve_of([b for _, b in pairs], True)


def _curve_of(pts: list, power_on: bool) -> dict:
    return {"mach": [p["mach"] for p in pts], "cd": [p["cd"] for p in pts], "friction": [p["friction_cd"] for p in pts],
            "pressure": [p["pressure_cd"] for p in pts], "base": [p["base_cd"] for p in pts],
            "badge": [p["badge"] for p in pts], "power_on": power_on}
