"""Own fast 3-DOF ascent model for live apogee (FLT-01 fast path, QA-04; PLAN 8.7, T3).

Point mass, ascent from ignition to apogee. Methods and effects left out are listed in
`METHOD` and shown with every result (SH-05).

Model
* Mass: m(t) = m_dry + m_prop (1 - I(t)/I_total), with I(t) the impulse delivered so far,
  integrated exactly on the piecewise-linear thrust curve. Mass flow is therefore
  proportional to thrust, the same model RocketPy uses (Motor.total_mass_flow_rate).
* Rail: 1-D motion along the rail (unit vector from inclination and heading) until the
  distance travelled exceeds the effective rail length (zero length = launch pad); along-rail acceleration
  (F - D)/m - g r_z, clamped at zero, drag from the full air-relative speed (RocketPy
  Flight.udot_rail1).
* Free flight: drag D = 1/2 rho V^2 A Cd(Mach) acts against the air-relative velocity, power-on
  Cd while thrust > 0, power-off after burnout. Thrust direction (`attitude`):
  - "velocity" (default): along the inertial velocity (gravity turn). Wind drifts the rocket
    through drag but does not turn it.
  - "airflow": along the air-relative velocity (zero angle of attack, instant weathercocking).
  T3 measured both against RocketPy 6-DOF on the three validation flights before the rest of
  the 10-rocket set was built: "airflow" was -26 % on NDRT 2020 (high pitch inertia, 23 deg angle
  of attack at rail exit in RocketPy), "velocity" within 2 % on all three (results/T3/summary.md).
  A real rocket turns partly into the wind; neither limit models the pitch dynamics.
  - "pitch" (T12): the pitch (weathercocking) term. The body axis e and its angular velocity w are
    integrated with the translation: thrust acts along e; each lifting surface i (CN_alpha_i at x_i
    from the nose, from rocketstudio.aero, so that sum CN_alpha_i (x_i - x_CG) = CN_alpha times the
    static margin) feels the air velocity at its own station, v_rel + w x r_i, and gives the normal
    force F_i = -1/2 rho A_ref CN_alpha_i |v_rel| v_perp,i (small-angle Barrowman lift, v_perp the
    part normal to e); the moments sum r_i x F_i about the CG turn e into the relative wind (restoring)
    and damp w (the surfaces' rotation term), I_pitch dw/dt = M with the CG and pitch inertia given
    against time. On the rail e is the rail direction and w = 0. With no wind and a vertical rail
    v_perp = 0 throughout and the flight equals the gravity turn (verify_T12 G1).
    Rail exit (T32a): with the place of the lower rail button given, the rocket turns about that button from the moment the upper one
    leaves the rail until the lower one does (RocketPy 1.14's tip-off phase). The button pushes with the force normal to the rail that
    keeps it in the rail: two conditions, two unknowns, solved in closed form (_hold_button); roll is not modelled.
    Drag (T32a): along the body axis, in proportion to the air's speed along it, as Cd at zero angle of attack and Barrowman's force
    normal to the body are defined (RocketPy takes them the same way); until then it was laid along the wind, which counted its
    sideways part twice.
    Past apogee (T32a): `turn_over` flies on with the same equations until the nose points along the path, for a rocket without an
    open parachute; a point mass keeps the sideways speed that the turning rocket loses broadside.
* Atmosphere and wind: any `atmosphere` object (ISA, layered wind, sampled profiles), read
  from a uniform altitude table; gravity constant or tabulated against altitude ASL.
* Integration: classical RK4, 5 ms during the burn and 20 ms after (PLAN 8.7); steps land
  exactly on thrust-curve knots and on burnout; rail exit and apogee are located inside a
  step (cubic Hermite root) and reached with a fractional RK4 step.

Coordinates (ADR-006, same as RocketPy): x East, y North, z altitude above sea level; origin
of x, y at the rail; heading clockwise from North; inclination from horizontal; t = 0 at
ignition.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

from . import atmosphere as _atm

METHOD = {
    "name": "own fast 3-DOF (rocketstudio.flight.fast3dof)",
    "integrator": "RK4, dt 5 ms burn / 20 ms coast, events located by Hermite root",
    "effects_included": ["thrust curve", "mass flow proportional to thrust", "launch rail",
                         "Cd(Mach) power on/off", "layered wind", "ISA 1976 or tabulated atmosphere",
                         "gravity constant or by altitude"],
    "effects_left_out": ["pitch dynamics unless attitude 'pitch' (T12): weathercocking ignored (attitude "
                         "'velocity', default) or instant (attitude 'airflow')",
                         "lift and normal forces unless attitude 'pitch'", "roll", "Earth rotation (Coriolis)",
                         "thrust misalignment",
                         "nozzle pressure thrust", "descent and recovery"],
}

DT_BURN = 0.005
DT_COAST = 0.020


@dataclass
class Fast3DofInput:
    dry_mass_kg: float                     # everything except propellant (rocket + motor case)
    propellant_mass_kg: float
    thrust_time_s: Sequence[float]         # piecewise-linear thrust curve from ignition (t = 0)
    thrust_N: Sequence[float]
    reference_area_m2: float
    cd_mach: Sequence[float]               # Mach grid for both Cd curves
    cd_power_off: Sequence[float]
    cd_power_on: Sequence[float]
    rail_length_m: float                   # effective length travelled while constrained
    inclination_deg: float                 # from horizontal; 90 = vertical
    heading_deg: float                     # clockwise from North
    elevation_m: float = 0.0               # launch site altitude ASL
    gravity_m_s2: float | tuple = _atm.G0  # constant, or (z_asl array, g array)
    atmosphere: object = field(default_factory=_atm.ISA)
    dt_burn_s: float = DT_BURN
    dt_coast_s: float = DT_COAST
    t_max_s: float = 600.0
    table_dz_m: float = 5.0
    table_top_agl_m: float | None = None   # default: estimated from total impulse
    attitude: str = "velocity"             # "velocity" (gravity turn), "airflow" (zero AoA) or "pitch" (T12)
    pitch_surfaces: Sequence | None = None # "pitch": [(x_cp_i from the nose tip (m), CN_alpha_i per rad on A_ref)]
    cg_time_s: Sequence[float] | None = None          # "pitch": CG from the nose tip vs time (held at the ends)
    cg_x_m: Sequence[float] | None = None
    pitch_inertia_time_s: Sequence[float] | None = None   # "pitch": transverse inertia about the CG vs time
    pitch_inertia_kg_m2: Sequence[float] | None = None
    # "pitch", variable-mass terms (T15, ADR-015 decision 14): with the dry centre of mass (rocket + empty motors) and the
    # nozzle exit given (x from the nose tip, m), the pitch equation gains RocketPy's variable-mass terms
    # (Flight.u_dot_generalized): jet damping, the inertia's rate of change and the jet's Coriolis moment
    pitch_dry_cg_x_m: float | None = None
    pitch_nozzle_x_m: float | None = None
    pitch_nozzle_radius_m: float = 0.0
    # "pitch", rail exit (T32a): the lower button's place (from the nose tip) and the length travelled when it leaves the rail;
    # None, or a length not above rail_length_m: the rocket is free when the upper button leaves
    rail_button_x_m: float | None = None
    rail_length_lower_m: float | None = None


@dataclass
class Fast3DofResult:
    apogee_asl_m: float
    apogee_agl_m: float
    apogee_time_s: float
    apogee_x_m: float
    apogee_y_m: float
    max_speed_m_s: float
    max_mach: float
    burnout_time_s: float
    burnout_altitude_agl_m: float
    burnout_speed_m_s: float
    rail_exit_time_s: float
    rail_exit_speed_m_s: float
    steps: int
    method: dict = field(default_factory=lambda: dict(METHOD))
    trajectory: dict | None = None
    apogee_velocity_m_s: tuple | None = None   # T15: (vx, vy, vz) at apogee, inertial (the descent starts from it)
    free_time_s: float | None = None           # T32a, "pitch": the lower button leaves the rail, and how fast the rocket turns then
    free_pitch_rate_rad_s: float | None = None
    end: tuple | None = None                   # "pitch": (prepared input, time, state) at apogee, for turn_over


# ----------------------------------------------------------------------------- preparation

class _Prepared:
    """Everything the integrator needs, as plain Python floats and lists."""

    def __init__(self, inp: Fast3DofInput):
        t = [float(v) for v in inp.thrust_time_s]
        f = [float(v) for v in inp.thrust_N]
        if len(t) != len(f) or len(t) < 2 or any(b <= a for a, b in zip(t, t[1:])):
            raise ValueError("thrust curve needs >= 2 points with strictly increasing time")
        if t[0] > 0.0:
            t, f = [0.0] + t, [0.0] + f
        if t[0] < 0.0:
            raise ValueError("thrust curve must start at t >= 0 (t = 0 is ignition)")
        self.tk, self.fk = t, f
        self.t_burn = t[-1]
        # cumulative impulse at knots (exact for piecewise-linear thrust)
        ik = [0.0]
        for i in range(len(t) - 1):
            ik.append(ik[-1] + 0.5 * (f[i] + f[i + 1]) * (t[i + 1] - t[i]))
        self.ik = ik
        self.i_total = ik[-1]
        self.m_dry = float(inp.dry_mass_kg)
        self.m_prop = float(inp.propellant_mass_kg)
        self.area = float(inp.reference_area_m2)
        self.cm = [float(v) for v in inp.cd_mach]
        self.cd_off = [float(v) for v in inp.cd_power_off]
        self.cd_on = [float(v) for v in inp.cd_power_on]
        if not (len(self.cm) == len(self.cd_off) == len(self.cd_on)) or len(self.cm) < 1:
            raise ValueError("cd_mach, cd_power_off and cd_power_on must have equal length")
        inc, hd = math.radians(inp.inclination_deg), math.radians(inp.heading_deg)
        self.rail = (math.cos(inc) * math.sin(hd), math.cos(inc) * math.cos(hd), math.sin(inc))
        self.rail_len = max(0.0, float(inp.rail_length_m))
        self.elev = float(inp.elevation_m)
        top = inp.table_top_agl_m
        if top is None:
            # generous bound: drag-free vertical apogee with the whole impulse on the dry mass
            v_ideal = self.i_total / max(self.m_dry, 1e-9)
            top = min(max(1000.0, 1.5 * v_ideal ** 2 / (2 * _atm.G0)), 150000.0)
        self.tab = inp.atmosphere.table(self.elev - 100.0, self.elev + top, inp.table_dz_m)
        self.z0, self.inv_dz, self.nmax = self.tab.z0, 1.0 / self.tab.dz, self.tab.n - 2
        g = inp.gravity_m_s2
        if isinstance(g, (int, float)):
            self.g_const, self.g_l = float(g), None
        else:
            zg, gg = (np.asarray(a, dtype=float) for a in g)
            zz = self.tab.z0 + self.tab.dz * np.arange(self.tab.n)
            self.g_const, self.g_l = None, np.interp(zz, zg, gg).tolist()
        self.dt_burn, self.dt_coast, self.t_max = inp.dt_burn_s, inp.dt_coast_s, inp.t_max_s
        if inp.attitude not in ("velocity", "airflow", "pitch"):
            raise ValueError("attitude must be 'velocity', 'airflow' or 'pitch'")
        self.along_velocity = inp.attitude == "velocity"
        self.pitch = inp.attitude == "pitch"
        if self.pitch:
            surf = [(float(x), float(c)) for x, c in (inp.pitch_surfaces or [])]
            if not surf or inp.cg_x_m is None or inp.pitch_inertia_kg_m2 is None:
                raise ValueError("attitude 'pitch' needs pitch_surfaces, cg_time_s/cg_x_m and the pitch inertia")
            self.surf_x = [x for x, _ in surf]
            self.surf_c = [c for _, c in surf]
            self.cg_t = [float(v) for v in (inp.cg_time_s or [0.0])]
            self.cg_x = [float(v) for v in inp.cg_x_m]
            self.ip_t = [float(v) for v in (inp.pitch_inertia_time_s or [0.0])]
            self.ip = [float(v) for v in inp.pitch_inertia_kg_m2]
            if len(self.cg_t) != len(self.cg_x) or len(self.ip_t) != len(self.ip) or min(self.ip) <= 0:
                raise ValueError("pitch: CG and inertia tables need equal lengths and a positive inertia")
            self.cna_total = sum(self.surf_c)
            self.s0 = self.cna_total                                        # surface moments (_deriv_pitch)
            self.s1 = sum(c * x for x, c in zip(self.surf_x, self.surf_c))
            self.s2 = sum(c * x * x for x, c in zip(self.surf_x, self.surf_c))
            self.vm = inp.pitch_dry_cg_x_m is not None and inp.pitch_nozzle_x_m is not None
            if self.vm:
                self.x_cdm = float(inp.pitch_dry_cg_x_m)
                self.x_noz = float(inp.pitch_nozzle_x_m)
                self.r_noz = float(inp.pitch_nozzle_radius_m or 0.0)
            # T32a: as RocketPy 1.14, only where the lower button stays longer and the upper one was on the rail at all
            self.tip = inp.rail_button_x_m is not None and inp.rail_length_lower_m is not None and float(inp.rail_length_lower_m) > self.rail_len > 0.0
            if self.tip:
                self.x_low, self.rail_len2 = float(inp.rail_button_x_m), float(inp.rail_length_lower_m)

    # thrust and mass at time t (segment index found by bisection on the knots)
    def thrust_mass(self, t: float, burning: bool | None = None):
        """Thrust and mass at t. Inside a burn step (`burning` True) the curve is evaluated as
        its left limit up to and including burnout, so the last RK4 stage of the burn sees the
        end-of-curve thrust; in coast steps thrust is zero."""
        if burning is None:
            burning = t < self.t_burn
        if not burning or self.t_burn <= 0.0:
            return 0.0, self.m_dry
        tk = self.tk
        if t > self.t_burn:
            t = self.t_burn
        i = bisect_right(tk, t) - 1
        if i < 0:
            i = 0
        elif i >= len(tk) - 1:
            i = len(tk) - 2
        dt = t - tk[i]
        slope = (self.fk[i + 1] - self.fk[i]) / (tk[i + 1] - tk[i])
        f = self.fk[i] + slope * dt
        imp = self.ik[i] + self.fk[i] * dt + 0.5 * slope * dt * dt
        m = self.m_dry + (self.m_prop * (1.0 - imp / self.i_total) if self.i_total > 0 else 0.0)
        return f, m

    def cd(self, mach: float, on: bool) -> float:
        cm = self.cm
        tab = self.cd_on if on else self.cd_off
        if mach <= cm[0]:
            return tab[0]
        if mach >= cm[-1]:
            return tab[-1]
        i = bisect_right(cm, mach) - 1
        w = (mach - cm[i]) / (cm[i + 1] - cm[i])
        return tab[i] + w * (tab[i + 1] - tab[i])


# ----------------------------------------------------------------------------- scalar path

def _deriv(P: _Prepared, f, m, x, y, z, vx, vy, vz, on_rail, burning):
    """Accelerations (ax, ay, az) plus Mach, for the scalar path; thrust f and mass m given."""
    # atmosphere: uniform table, linear interpolation, clamped at the ends
    s = (z - P.z0) * P.inv_dz
    k = int(s)
    if k < 0:
        k, w = 0, 0.0
    elif k > P.nmax:
        k, w = P.nmax, 1.0
    else:
        w = s - k
    T = P.tab
    rho = T.rho_l[k] + w * (T.rho_l[k + 1] - T.rho_l[k])
    a = T.a_l[k] + w * (T.a_l[k + 1] - T.a_l[k])
    wu = T.u_l[k] + w * (T.u_l[k + 1] - T.u_l[k])
    wv = T.v_l[k] + w * (T.v_l[k + 1] - T.v_l[k])
    g = P.g_const if P.g_l is None else P.g_l[k] + w * (P.g_l[k + 1] - P.g_l[k])
    rx, ry, rz = vx - wu, vy - wv, vz
    vrel = math.sqrt(rx * rx + ry * ry + rz * rz)
    mach = vrel / a
    drag = 0.5 * rho * vrel * vrel * P.area * P.cd(mach, burning)
    if on_rail:
        ux, uy, uz = P.rail
        acc = (f - drag) / m - g * uz
        if acc < 0.0:
            acc = 0.0
        return acc * ux, acc * uy, acc * uz, mach
    if P.along_velocity:
        vin = math.sqrt(vx * vx + vy * vy + vz * vz)
        if vin > 1e-9 and vrel > 1e-9:
            kt, kd = f / (m * vin), drag / (m * vrel)
            return kt * vx - kd * rx, kt * vy - kd * ry, kt * vz - kd * rz - g, mach
    elif vrel > 1e-9:
        k_ = (f - drag) / (m * vrel)
        return k_ * rx, k_ * ry, k_ * rz - g, mach
    ux, uy, uz = P.rail                      # at rest relative to the air: thrust along the rail
    return f / m * ux, f / m * uy, f / m * uz - g, mach


def _rk4(P, t, s, h, on_rail, burning):
    x, y, z, vx, vy, vz = s
    h2 = 0.5 * h
    f1, m1_ = P.thrust_mass(t, burning)          # stages 2 and 3 share t + h/2: one lookup each
    f2, m2_ = P.thrust_mass(t + h2, burning)
    f4, m4_ = P.thrust_mass(t + h, burning)
    a1x, a1y, a1z, m1 = _deriv(P, f1, m1_, x, y, z, vx, vy, vz, on_rail, burning)
    a2x, a2y, a2z, _ = _deriv(P, f2, m2_, x + h2 * vx, y + h2 * vy, z + h2 * vz,
                              vx + h2 * a1x, vy + h2 * a1y, vz + h2 * a1z, on_rail, burning)
    v2x, v2y, v2z = vx + h2 * a1x, vy + h2 * a1y, vz + h2 * a1z
    a3x, a3y, a3z, _ = _deriv(P, f2, m2_, x + h2 * v2x, y + h2 * v2y, z + h2 * v2z,
                              vx + h2 * a2x, vy + h2 * a2y, vz + h2 * a2z, on_rail, burning)
    v3x, v3y, v3z = vx + h2 * a2x, vy + h2 * a2y, vz + h2 * a2z
    v4x, v4y, v4z = vx + h * a3x, vy + h * a3y, vz + h * a3z
    a4x, a4y, a4z, _ = _deriv(P, f4, m4_, x + h * v3x, y + h * v3y, z + h * v3z, v4x, v4y, v4z, on_rail, burning)
    h6 = h / 6.0
    return (x + h6 * (vx + 2 * v2x + 2 * v3x + v4x),
            y + h6 * (vy + 2 * v2y + 2 * v3y + v4y),
            z + h6 * (vz + 2 * v2z + 2 * v3z + v4z),
            vx + h6 * (a1x + 2 * a2x + 2 * a3x + a4x),
            vy + h6 * (a1y + 2 * a2y + 2 * a3y + a4y),
            vz + h6 * (a1z + 2 * a2z + 2 * a3z + a4z)), (a1x, a1y, a1z), m1


def _hold(ts, ys, t):
    """Piecewise-linear table lookup, held at the ends."""
    if t <= ts[0]:
        return ys[0]
    if t >= ts[-1]:
        return ys[-1]
    i = bisect_right(ts, t) - 1
    return ys[i] + (ys[i + 1] - ys[i]) * (t - ts[i]) / (ts[i + 1] - ts[i])


def _slope(ts, ys, t):
    """Derivative of the piecewise-linear table (zero where it is held)."""
    if len(ts) < 2 or t < ts[0] or t >= ts[-1]:
        return 0.0
    i = min(bisect_right(ts, t) - 1, len(ts) - 2)
    return (ys[i + 1] - ys[i]) / (ts[i + 1] - ts[i])


def _vm_damping(P: _Prepared, t, f, m, burning) -> float:
    """RocketPy's variable-mass pitch terms (Flight.u_dot_generalized) for a body without roll, as one coefficient D:
    I_CG dw/dt = M_aero + D w, with every moment arm from the dry centre of mass (CDM), as RocketPy writes them:
        D = mdot S11 - dI_cdm/dt - tau z,   tau = 2 mdot (z_n - z) - 2 m dz/dt,   S11 = r_n^2 / 4 + z_n^2 / 4,
    z the CG and z_n the nozzle exit from the CDM, I_cdm = I_CG + m z^2 (RocketPy's tensor about the CDM), mdot < 0 the mass
    rate (the propellant burns with the impulse delivered). RocketPy 1.13 had the signs of z and z_n turned round; D has only their products. After burnout every term is zero."""
    if not burning or P.i_total <= 0.0:
        return 0.0
    mdot = -P.m_prop * f / P.i_total
    z = _hold(P.cg_t, P.cg_x, t) - P.x_cdm
    zd = _slope(P.cg_t, P.cg_x, t)
    zn = P.x_noz - P.x_cdm
    idot_cg = _slope(P.ip_t, P.ip, t)
    idot = idot_cg + mdot * z * z + 2.0 * m * z * zd
    s11 = 0.25 * P.r_noz * P.r_noz + 0.25 * zn * zn
    tau = 2.0 * mdot * (zn - z) - 2.0 * m * zd
    return mdot * s11 - idot - tau * z


def _air(P: _Prepared, z):
    s = (z - P.z0) * P.inv_dz
    k = int(s)
    if k < 0:
        k, w = 0, 0.0
    elif k > P.nmax:
        k, w = P.nmax, 1.0
    else:
        w = s - k
    T = P.tab
    rho = T.rho_l[k] + w * (T.rho_l[k + 1] - T.rho_l[k])
    a = T.a_l[k] + w * (T.a_l[k + 1] - T.a_l[k])
    wu = T.u_l[k] + w * (T.u_l[k + 1] - T.u_l[k])
    wv = T.v_l[k] + w * (T.v_l[k + 1] - T.v_l[k])
    g = P.g_const if P.g_l is None else P.g_l[k] + w * (P.g_l[k + 1] - P.g_l[k])
    return rho, a, wu, wv, g


def _hold_button(P: _Prepared, m, xcg, inertia, S, d):
    """T32a: the derivatives `d` of the free rocket with the force of the lower rail button added. The button sits at b e from the CG
    (b = x_CG - x_button); its acceleration normal to the rail is zero. A force N normal to the rail adds N / m to the CG's
    acceleration and b (e x N) / I to the angular one, so the button gains N / m + b^2 / I (N - (N.e) e)."""
    ux, uy, uz = P.rail
    ex, ey, ez, wx, wy, wz = S[6:12]
    b = xcg - P.x_low
    ax, ay, az, hx, hy, hz = d[3], d[4], d[5], d[9], d[10], d[11]
    w2 = wx * wx + wy * wy + wz * wz                         # w x (w x b e) = -b w^2 e for w normal to e
    bx = ax + b * (hy * ez - hz * ey) - b * w2 * ex
    by = ay + b * (hz * ex - hx * ez) - b * w2 * ey
    bz = az + b * (hx * ey - hy * ex) - b * w2 * ez
    # two directions normal to the rail
    if abs(ux) < 0.9:
        px, py, pz = 0.0, uz, -uy
    else:
        px, py, pz = -uz, 0.0, ux
    n = math.sqrt(px * px + py * py + pz * pz)
    px, py, pz = px / n, py / n, pz / n
    qx, qy, qz = uy * pz - uz * py, uz * px - ux * pz, ux * py - uy * px
    c, j = 1.0 / m, b * b / inertia
    pe, qe = px * ex + py * ey + pz * ez, qx * ex + qy * ey + qz * ez
    a11, a12, a22 = c + j * (1.0 - pe * pe), -j * pe * qe, c + j * (1.0 - qe * qe)
    r1, r2 = -(bx * px + by * py + bz * pz), -(bx * qx + by * qy + bz * qz)
    det = a11 * a22 - a12 * a12
    n1, n2 = (r1 * a22 - r2 * a12) / det, (r2 * a11 - r1 * a12) / det
    fx, fy, fz = n1 * px + n2 * qx, n1 * py + n2 * qy, n1 * pz + n2 * qz
    k = b / inertia
    return (d[0], d[1], d[2], ax + c * fx, ay + c * fy, az + c * fz, d[6], d[7], d[8],
            hx + k * (ey * fz - ez * fy), hy + k * (ez * fx - ex * fz), hz + k * (ex * fy - ey * fx))


def _deriv_pitch(P: _Prepared, f, m, xcg, inertia, S, on_rail, burning, damp=0.0):
    """T12 pitch term: derivatives of the 12-state (position, velocity, body axis e, angular velocity w).

    With F_i = -k CN_alpha_i (v_perp + d_i (w x e)) at stations d_i = x_CG - x_i along e (w x e is normal to
    e, so the rotation term needs no projection) the sums reduce exactly to three surface moments
    C0 = sum c_i, C1 = sum c_i d_i, C2 = sum c_i d_i^2:
        F = -k (C0 v_perp + C1 (w x e)),   M = sum d_i e x F_i = -k (C1 e x v_perp + C2 w)
    (e x (w x e) = w for w normal to e), k = 1/2 rho A_ref |v_rel|."""
    x, y, z, vx, vy, vz, ex, ey, ez, wx, wy, wz = S
    s_ = (z - P.z0) * P.inv_dz                                # atmosphere table (as _deriv)
    kk = int(s_)
    if kk < 0:
        kk, w = 0, 0.0
    elif kk > P.nmax:
        kk, w = P.nmax, 1.0
    else:
        w = s_ - kk
    T = P.tab
    rho = T.rho_l[kk] + w * (T.rho_l[kk + 1] - T.rho_l[kk])
    a = T.a_l[kk] + w * (T.a_l[kk + 1] - T.a_l[kk])
    rx = vx - (T.u_l[kk] + w * (T.u_l[kk + 1] - T.u_l[kk]))
    ry = vy - (T.v_l[kk] + w * (T.v_l[kk + 1] - T.v_l[kk]))
    rz = vz
    g = P.g_const if P.g_l is None else P.g_l[kk] + w * (P.g_l[kk + 1] - P.g_l[kk])
    vrel = math.sqrt(rx * rx + ry * ry + rz * rz)
    mach = vrel / a
    drag = 0.5 * rho * vrel * vrel * P.area * P.cd(mach, burning)
    if on_rail:
        ux, uy, uz = P.rail
        acc = (f - drag) / m - g * uz
        if acc < 0.0:
            acc = 0.0
        return vx, vy, vz, acc * ux, acc * uy, acc * uz, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    kd = drag / (m * vrel) if vrel > 1e-9 else 0.0
    c0 = P.s0
    c1 = c0 * xcg - P.s1
    c2 = c0 * xcg * xcg - 2.0 * xcg * P.s1 + P.s2
    k = 0.5 * rho * P.area * vrel
    dot = rx * ex + ry * ey + rz * ez
    px, py, pz = rx - dot * ex, ry - dot * ey, rz - dot * ez                    # v_perp
    wex, wey, wez = wy * ez - wz * ey, wz * ex - wx * ez, wx * ey - wy * ex     # w x e
    km, ki = k / m, k / inertia
    fm = f / m
    return (vx, vy, vz,
            (fm - kd * dot) * ex - km * (c0 * px + c1 * wex),
            (fm - kd * dot) * ey - km * (c0 * py + c1 * wey),
            (fm - kd * dot) * ez - g - km * (c0 * pz + c1 * wez),
            wex, wey, wez,
            -ki * (c1 * (ey * pz - ez * py) + c2 * wx) + damp * wx / inertia,
            -ki * (c1 * (ez * px - ex * pz) + c2 * wy) + damp * wy / inertia,
            -ki * (c1 * (ex * py - ey * px) + c2 * wz) + damp * wz / inertia)


def _cg_inertia(P: _Prepared, t):
    if t >= P.cg_t[-1] and t >= P.ip_t[-1]:
        return P.cg_x[-1], P.ip[-1]
    return _hold(P.cg_t, P.cg_x, t), _hold(P.ip_t, P.ip, t)


def _deriv_tip(P: _Prepared, f, m, xcg, inertia, S, on_rail, burning, damp=0.0):
    return _hold_button(P, m, xcg, inertia, S, _deriv_pitch(P, f, m, xcg, inertia, S, False, burning, damp))


def _rk4_pitch(P, t, S, h, on_rail, burning, tip=False):
    h2 = 0.5 * h
    f1, m1 = P.thrust_mass(t, burning)
    f2, m2 = P.thrust_mass(t + h2, burning)
    f4, m4 = P.thrust_mass(t + h, burning)
    c1_, i1 = _cg_inertia(P, t)
    c2_, i2 = _cg_inertia(P, t + h2)
    c4_, i4 = _cg_inertia(P, t + h)
    if P.vm and not on_rail:
        d1, d2, d4 = (_vm_damping(P, tt, ff, mm, burning) for tt, ff, mm in ((t, f1, m1), (t + h2, f2, m2), (t + h, f4, m4)))
    else:
        d1 = d2 = d4 = 0.0
    D = _deriv_tip if tip else _deriv_pitch
    k1 = D(P, f1, m1, c1_, i1, S, on_rail, burning, d1)
    k2 = D(P, f2, m2, c2_, i2, [s + h2 * d for s, d in zip(S, k1)], on_rail, burning, d2)
    k3 = D(P, f2, m2, c2_, i2, [s + h2 * d for s, d in zip(S, k2)], on_rail, burning, d2)
    k4 = D(P, f4, m4, c4_, i4, [s + h * d for s, d in zip(S, k3)], on_rail, burning, d4)
    h6 = h / 6.0
    out = [s + h6 * (a + 2 * b + 2 * c + d) for s, a, b, c, d in zip(S, k1, k2, k3, k4)]
    ex, ey, ez = out[6], out[7], out[8]
    n = math.sqrt(ex * ex + ey * ey + ez * ez)
    ex, ey, ez = ex / n, ey / n, ez / n
    wx, wy, wz = out[9], out[10], out[11]
    wd = wx * ex + wy * ey + wz * ez                         # no roll: keep w normal to e
    out[6:12] = [ex, ey, ez, wx - wd * ex, wy - wd * ey, wz - wd * ez]
    s_ = (S[2] - P.z0) * P.inv_dz                            # Mach at the step start (as _rk4 returns it)
    kk = min(max(int(s_), 0), P.nmax)
    T = P.tab
    vr = math.sqrt((S[3] - T.u_l[kk]) ** 2 + (S[4] - T.v_l[kk]) ** 2 + S[5] ** 2)
    return tuple(out), vr / T.a_l[kk]


def _omega_est(P: _Prepared, t, S) -> float:
    """Pitch natural frequency estimate (rad/s) for the sub-step size."""
    rho, a, wu, wv, g = _air(P, S[2])
    v2 = (S[3] - wu) ** 2 + (S[4] - wv) ** 2 + S[5] ** 2
    xcg = _hold(P.cg_t, P.cg_x, t)
    c1 = 0.5 * rho * v2 * P.area * abs(P.s0 * xcg - P.s1)
    c2 = 0.5 * rho * math.sqrt(v2) * P.area * abs(P.s0 * xcg * xcg - 2.0 * xcg * P.s1 + P.s2)
    inertia = _hold(P.ip_t, P.ip, t)
    return math.sqrt(c1 / inertia) + c2 / inertia


def _step_pitch(P, t, S, h, on_rail, burning, cache=None, tip=False):
    """One scheduled step, split so that each RK4 sub-step resolves the pitch motion (h * omega <= 0.5);
    the frequency estimate is refreshed every 10 steps (it changes slowly)."""
    if on_rail:
        return _rk4_pitch(P, t, S, h, True, burning)
    if cache is None or cache[1] <= 0:
        om = _omega_est(P, t, S)
        if cache is not None:
            cache[0], cache[1] = om, 10
    else:
        om = cache[0]
        cache[1] -= 1
    n = max(1, math.ceil(h * om / 0.5))
    if n == 1:
        return _rk4_pitch(P, t, S, h, False, burning, tip)
    hs = h / n
    mach = 0.0
    for i in range(n):
        S, mach_i = _rk4_pitch(P, t + i * hs, S, hs, False, burning, tip)
        mach = mach_i if i == 0 else mach
    return S, mach


def _simulate_pitch(inp: Fast3DofInput, P: _Prepared, keep_trajectory: bool) -> "Fast3DofResult":
    """FLT-01 with the T12 pitch term (see module text): same schedule, events and outputs as simulate."""
    t = 0.0
    ux, uy, uz = P.rail
    S = (0.0, 0.0, P.elev, 0.0, 0.0, 0.0, ux, uy, uz, 0.0, 0.0, 0.0)
    on_rail, tip = True, False                               # tip: only the lower button is on the rail (T32a)
    rail_exit_t = rail_exit_v = free_t = free_w = None
    bo = None
    vmax = mmax = 0.0
    steps = 0
    max_alpha = 0.0
    om_cache = [0.0, 0]
    traj = {"t_s": [t], "z_m": [S[2]], "speed_m_s": [0.0], "mass_kg": [P.thrust_mass(0.0)[1]], "alpha_deg": [0.0],
            "x_m": [S[0]], "y_m": [S[1]], "vz_m_s": [S[5]]} if keep_trajectory else None
    if P.t_burn <= 0.0:
        bo = (0.0, 0.0, 0.0)
    while t < P.t_max:
        t1, burning = _schedule_next(P, t)
        h = t1 - t
        S1, mach0 = _step_pitch(P, t, S, h, on_rail, burning, om_cache, tip)
        steps += 1
        ta, Sa = t, S
        if on_rail:
            dist0 = S[0] * ux + S[1] * uy + (S[2] - P.elev) * uz
            dist1 = S1[0] * ux + S1[1] * uy + (S1[2] - P.elev) * uz
            if dist1 > P.rail_len:
                v0 = S[3] * ux + S[4] * uy + S[5] * uz
                v1 = S1[3] * ux + S1[4] * uy + S1[5] * uz
                th = _hermite_root(dist0, v0, dist1, v1, h, P.rail_len) if dist1 > dist0 else 1.0
                s_ex, _ = _rk4_pitch(P, t, S, th * h, True, burning)
                t_ex = t + th * h
                rail_exit_t = t_ex
                rail_exit_v = math.sqrt(s_ex[3] ** 2 + s_ex[4] ** 2 + s_ex[5] ** 2)
                on_rail, tip = False, P.tip
                rest = h - th * h
                S1 = _step_pitch(P, t_ex, s_ex, rest, False, burning, None, tip)[0] if rest > 1e-15 else s_ex
                ta, Sa = t_ex, s_ex
        if tip and t1 > ta:
            dist0 = Sa[0] * ux + Sa[1] * uy + (Sa[2] - P.elev) * uz
            dist1 = S1[0] * ux + S1[1] * uy + (S1[2] - P.elev) * uz
            if dist1 > P.rail_len2:
                hh = t1 - ta
                th = _hermite_root(dist0, Sa[3] * ux + Sa[4] * uy + Sa[5] * uz, dist1, S1[3] * ux + S1[4] * uy + S1[5] * uz, hh, P.rail_len2)
                s_ex = _step_pitch(P, ta, Sa, th * hh, False, burning, None, True)[0]
                free_t, free_w = ta + th * hh, math.sqrt(s_ex[9] ** 2 + s_ex[10] ** 2 + s_ex[11] ** 2)
                tip = False
                rest = hh - th * hh
                S1 = _step_pitch(P, free_t, s_ex, rest, False, burning)[0] if rest > 1e-15 else s_ex
        sp1 = math.sqrt(S1[3] ** 2 + S1[4] ** 2 + S1[5] ** 2)
        if bo is None and burning and t1 >= P.t_burn:
            bo = (P.t_burn, S1[2] - P.elev, sp1)
        if not on_rail and burning:                          # angle of attack while thrusting (reported)
            rho, a, wu, wv, g = _air(P, S1[2])
            rx, ry, rz = S1[3] - wu, S1[4] - wv, S1[5]
            vr = math.sqrt(rx * rx + ry * ry + rz * rz)
            if vr > 1e-6:
                c = max(-1.0, min(1.0, (rx * S1[6] + ry * S1[7] + rz * S1[8]) / vr))
                max_alpha = max(max_alpha, math.degrees(math.acos(c)))
        if not on_rail and S[5] > 0.0 and S1[5] <= 0.0:
            th = _hermite_peak(S[2], S[5], S1[2], S1[5], h)
            s_ap, _ = _step_pitch(P, t, S, th * h, False, burning)
            t_ap = t + th * h
            vmax = max(vmax, sp1)
            mmax = max(mmax, mach0)
            if traj is not None:
                for kk, vv in (("t_s", t_ap), ("z_m", s_ap[2]), ("mass_kg", P.thrust_mass(t_ap)[1]),
                               ("speed_m_s", math.sqrt(s_ap[3] ** 2 + s_ap[4] ** 2 + s_ap[5] ** 2)), ("alpha_deg", traj["alpha_deg"][-1]),
                               ("x_m", s_ap[0]), ("y_m", s_ap[1]), ("vz_m_s", s_ap[5])):
                    traj[kk].append(vv)
                traj = {k: np.asarray(v) for k, v in traj.items()}
            res = Fast3DofResult(
                apogee_asl_m=s_ap[2], apogee_agl_m=s_ap[2] - P.elev, apogee_time_s=t_ap,
                apogee_x_m=s_ap[0], apogee_y_m=s_ap[1], max_speed_m_s=vmax, max_mach=mmax,
                burnout_time_s=bo[0] if bo else float("nan"),
                burnout_altitude_agl_m=bo[1] if bo else float("nan"),
                burnout_speed_m_s=bo[2] if bo else float("nan"),
                rail_exit_time_s=rail_exit_t if rail_exit_t is not None else float("nan"),
                rail_exit_speed_m_s=rail_exit_v if rail_exit_v is not None else float("nan"),
                steps=steps, trajectory=traj)
            res.method = dict(METHOD, attitude="pitch", max_angle_of_attack_deg=max_alpha)
            res.apogee_velocity_m_s = (float(s_ap[3]), float(s_ap[4]), float(s_ap[5]))
            res.end = (P, t_ap, s_ap)
            res.free_time_s, res.free_pitch_rate_rad_s = (free_t, free_w) if free_t is not None else (res.rail_exit_time_s, 0.0)
            return res
        if sp1 > vmax:
            vmax = sp1
        if mach0 > mmax:
            mmax = mach0
        t, S = t1, S1
        if traj is not None:
            traj["t_s"].append(t)
            traj["z_m"].append(S[2])
            traj["speed_m_s"].append(sp1)
            traj["mass_kg"].append(P.thrust_mass(t)[1])
            traj["alpha_deg"].append(max_alpha)
            traj["x_m"].append(S[0])
            traj["y_m"].append(S[1])
            traj["vz_m_s"].append(S[5])
        if on_rail and t > P.t_burn and S[5] <= 0.0:
            raise RuntimeError("rocket did not leave the rail (thrust-to-weight too low)")
    raise RuntimeError(f"no apogee before t_max = {P.t_max} s")


TURNED_RAD = math.radians(2.0)                                # what is left of the swing when the point mass takes over
TURN_MAX_S = 60.0


def turn_over(res: Fast3DofResult, floor_asl_m: float) -> dict:
    """T32a: from apogee until the rocket points along its path again (the swing about it below TURNED_RAD), at the latest at
    `floor_asl_m` or after TURN_MAX_S. Lists t_s, x_m, y_m, z_m and the speeds vx, vy, vz; the first point is apogee."""
    P, t, S = res.end
    out = {"t_s": [t], "x_m": [S[0]], "y_m": [S[1]], "z_m": [S[2]], "vx": [S[3]], "vy": [S[4]], "vz": [S[5]]}
    t_end = t + TURN_MAX_S
    while t < t_end:
        S1, _ = _step_pitch(P, t, S, P.dt_coast, False, False)
        if S1[2] <= floor_asl_m:
            break
        t, S = t + P.dt_coast, S1
        for k, v in (("t_s", t), ("x_m", S[0]), ("y_m", S[1]), ("z_m", S[2]), ("vx", S[3]), ("vy", S[4]), ("vz", S[5])):
            out[k].append(v)
        rho, a, wu, wv, g = _air(P, S[2])
        rx, ry, rz = S[3] - wu, S[4] - wv, S[5]
        vr = math.sqrt(rx * rx + ry * ry + rz * rz)
        if S[5] < 0.0 and vr > 1e-6:
            c = max(-1.0, min(1.0, (rx * S[6] + ry * S[7] + rz * S[8]) / vr))
            swing = (S[9] ** 2 + S[10] ** 2 + S[11] ** 2) / max(_omega_est(P, t, S), 1e-9) ** 2
            if math.acos(c) ** 2 + swing < TURNED_RAD ** 2:
                break
    return out


def _hermite_root(p0, d0, p1, d1, h, target):
    """theta in (0, 1] where the cubic Hermite through (p0, d0), (p1, d1) over a step h reaches target."""
    lo, hi = 0.0, 1.0
    for _ in range(60):
        th = 0.5 * (lo + hi)
        h00 = 2 * th ** 3 - 3 * th ** 2 + 1
        h10 = th ** 3 - 2 * th ** 2 + th
        h01 = -2 * th ** 3 + 3 * th ** 2
        h11 = th ** 3 - th ** 2
        p = h00 * p0 + h10 * h * d0 + h01 * p1 + h11 * h * d1
        if (p - target) * (p1 - target) > 0:
            hi = th
        else:
            lo = th
    return 0.5 * (lo + hi)


def _hermite_peak(p0, d0, p1, d1, h):
    """theta in [0, 1] where the derivative of the cubic Hermite crosses zero (d0 > 0 >= d1)."""
    lo, hi = 0.0, 1.0
    for _ in range(60):
        th = 0.5 * (lo + hi)
        dp = ((6 * th ** 2 - 6 * th) * p0 + (3 * th ** 2 - 4 * th + 1) * h * d0
              + (-6 * th ** 2 + 6 * th) * p1 + (3 * th ** 2 - 2 * th) * h * d1)
        if dp > 0:
            lo = th
        else:
            hi = th
    return 0.5 * (lo + hi)


def _schedule_next(P, t):
    """(end time, burning) of the step from t: 5 ms in the burn, landing exactly on thrust knots
    and burnout (end time snapped to the knot value, so no rounding drift), 20 ms after."""
    if t < P.t_burn:
        i = bisect_right(P.tk, t)
        nxt = P.tk[i] if i < len(P.tk) else P.t_burn
        return (nxt if nxt - t <= P.dt_burn * (1 + 1e-9) else t + P.dt_burn), True
    return t + P.dt_coast, False


def simulate(inp: Fast3DofInput, keep_trajectory: bool = False) -> Fast3DofResult:
    """FLT-01 / QA-04: integrate one ascent from ignition to apogee (see module docstring)."""
    P = _Prepared(inp)
    if P.pitch:
        return _simulate_pitch(inp, P, keep_trajectory)
    t = 0.0
    s = (0.0, 0.0, P.elev, 0.0, 0.0, 0.0)
    on_rail = True            # held on the rail (or pad, for zero length) until it has moved past it
    rail_exit_t = rail_exit_v = None
    bo = None
    vmax = mmax = 0.0
    steps = 0
    traj = {"t_s": [t], "z_m": [s[2]], "speed_m_s": [0.0], "mass_kg": [P.thrust_mass(0.0)[1]], "x_m": [s[0]], "y_m": [s[1]],
            "vz_m_s": [s[5]]} if keep_trajectory else None
    if P.t_burn <= 0.0:
        bo = (0.0, 0.0, 0.0)
    while t < P.t_max:
        t1, burning = _schedule_next(P, t)
        h = t1 - t
        s1, _, mach0 = _rk4(P, t, s, h, on_rail, burning)
        steps += 1
        if on_rail:
            ux, uy, uz = P.rail
            dist0 = (s[0] * ux + s[1] * uy + (s[2] - P.elev) * uz)
            dist1 = (s1[0] * ux + s1[1] * uy + (s1[2] - P.elev) * uz)
            if dist1 > P.rail_len:
                v0 = s[3] * ux + s[4] * uy + s[5] * uz
                v1 = s1[3] * ux + s1[4] * uy + s1[5] * uz
                th = _hermite_root(dist0, v0, dist1, v1, h, P.rail_len) if dist1 > dist0 else 1.0
                s_ex, _, _ = _rk4(P, t, s, th * h, True, burning)
                t_ex = t + th * h
                rail_exit_t = t_ex
                rail_exit_v = math.sqrt(s_ex[3] ** 2 + s_ex[4] ** 2 + s_ex[5] ** 2)
                on_rail = False
                # finish the step off the rail so the schedule stays on its grid
                rest = h - th * h
                s1 = _rk4(P, t_ex, s_ex, rest, False, burning)[0] if rest > 1e-15 else s_ex
        sp1 = math.sqrt(s1[3] ** 2 + s1[4] ** 2 + s1[5] ** 2)
        if bo is None and burning and t1 >= P.t_burn:
            bo = (P.t_burn, s1[2] - P.elev, sp1)
        # apogee: vertical speed changes sign after leaving the rail
        if not on_rail and s[5] > 0.0 and s1[5] <= 0.0:
            th = _hermite_peak(s[2], s[5], s1[2], s1[5], h)
            s_ap, _, _ = _rk4(P, t, s, th * h, False, burning)
            t_ap = t + th * h
            vmax = max(vmax, sp1)
            mmax = max(mmax, mach0)
            if traj is not None:
                for kk, vv in (("t_s", t_ap), ("z_m", s_ap[2]), ("mass_kg", P.thrust_mass(t_ap)[1]),
                               ("speed_m_s", math.sqrt(s_ap[3] ** 2 + s_ap[4] ** 2 + s_ap[5] ** 2)), ("x_m", s_ap[0]),
                               ("y_m", s_ap[1]), ("vz_m_s", s_ap[5])):
                    traj[kk].append(vv)
                traj = {k: np.asarray(v) for k, v in traj.items()}
            return Fast3DofResult(apogee_velocity_m_s=(float(s_ap[3]), float(s_ap[4]), float(s_ap[5])),
                apogee_asl_m=s_ap[2], apogee_agl_m=s_ap[2] - P.elev, apogee_time_s=t_ap,
                apogee_x_m=s_ap[0], apogee_y_m=s_ap[1], max_speed_m_s=vmax, max_mach=mmax,
                burnout_time_s=bo[0] if bo else float("nan"),
                burnout_altitude_agl_m=bo[1] if bo else float("nan"),
                burnout_speed_m_s=bo[2] if bo else float("nan"),
                rail_exit_time_s=rail_exit_t if rail_exit_t is not None else float("nan"),
                rail_exit_speed_m_s=rail_exit_v if rail_exit_v is not None else float("nan"),
                steps=steps, trajectory=traj)
        if sp1 > vmax:
            vmax = sp1
        if mach0 > mmax:
            mmax = mach0
        t, s = t1, s1
        if traj is not None:
            traj["t_s"].append(t)
            traj["z_m"].append(s[2])
            traj["speed_m_s"].append(sp1)
            traj["mass_kg"].append(P.thrust_mass(t)[1])
            traj["x_m"].append(s[0])
            traj["y_m"].append(s[1])
            traj["vz_m_s"].append(s[5])
        if on_rail and t > P.t_burn and s[5] <= 0.0:
            raise RuntimeError("rocket did not leave the rail (thrust-to-weight too low)")
    raise RuntimeError(f"no apogee before t_max = {P.t_max} s")


# ----------------------------------------------------------------------------- batch path

def simulate_batch(inputs: Sequence[Fast3DofInput]) -> list[Fast3DofResult]:
    """FLT-01 vectorised: many flights advanced together with numpy arrays (Monte Carlo, T16).

    The flights share one step schedule: 5 ms steps landing on the union of all thrust knots
    until the last burnout, then 20 ms. Each flight keeps its own thrust curve, propellant,
    Cd curves, rail, launch angles, elevation, gravity and atmosphere: thrust and Cd curves are
    re-expressed on the union of knots (exact for piecewise-linear curves) and atmosphere
    tables are stacked, so every lookup is an array operation. Rail exit and apogee are
    refined per flight with the scalar step, exactly as `simulate` does. Results equal
    `simulate` when the flights' schedules coincide (same thrust knots)."""
    Ps = [_Prepared(i) for i in inputs]
    if any(P.pitch for P in Ps):
        raise ValueError("attitude 'pitch' is flown one at a time (simulate); the batch path has no pitch term")
    n = len(Ps)
    if n == 0:
        return []
    if any(P.dt_burn != Ps[0].dt_burn or P.dt_coast != Ps[0].dt_coast for P in Ps):
        raise ValueError("all flights in a batch must use the same step sizes")
    dt_b, dt_c = Ps[0].dt_burn, Ps[0].dt_coast
    knots = sorted({k for P in Ps for k in P.tk})
    K = np.array(knots)
    tb = np.array([P.t_burn for P in Ps])
    t_last_burn = float(tb.max())
    # thrust and cumulative impulse on the union knots
    FK = np.array([np.interp(K, P.tk, P.fk, right=0.0) for P in Ps])         # (n, nk)
    for j, P in enumerate(Ps):                                                 # zero after burnout
        FK[j, K > P.t_burn] = 0.0
    IK = np.concatenate([np.zeros((n, 1)), np.cumsum(0.5 * (FK[:, 1:] + FK[:, :-1]) * np.diff(K), axis=1)], 1)
    SLOPE = np.diff(FK, axis=1) / np.diff(K)
    itot = np.array([P.i_total for P in Ps])
    mdry = np.array([P.m_dry for P in Ps])
    mprop = np.array([P.m_prop for P in Ps])
    # Cd on the union Mach grid
    M = np.array(sorted({m for P in Ps for m in P.cm}))
    CD_ON = np.array([np.interp(M, P.cm, P.cd_on) for P in Ps])
    CD_OFF = np.array([np.interp(M, P.cm, P.cd_off) for P in Ps])
    # stacked atmosphere tables (padded with their last value)
    L = max(P.tab.n for P in Ps)
    pad = lambda a: np.concatenate([a, np.full(L - len(a), a[-1])])  # noqa: E731
    RHO = np.array([pad(P.tab.rho) for P in Ps]); A = np.array([pad(P.tab.a) for P in Ps])
    WU = np.array([pad(P.tab.u) for P in Ps]); WV = np.array([pad(P.tab.v) for P in Ps])
    GT = np.array([pad(np.asarray(P.g_l)) if P.g_l is not None else np.full(L, P.g_const) for P in Ps])
    Z0 = np.array([P.z0 for P in Ps]); INVDZ = np.array([P.inv_dz for P in Ps])
    NMAX = np.array([P.nmax for P in Ps])
    rows = np.arange(n)
    rail = np.array([P.rail for P in Ps])
    area = np.array([P.area for P in Ps])
    elev = np.array([P.elev for P in Ps])
    along_v = np.array([P.along_velocity for P in Ps])

    def thrust_mass(t, burning):
        i = min(max(int(np.searchsorted(K, min(t, K[-1]), side="right")) - 1, 0), len(K) - 2)
        tt = np.minimum(t, tb)
        dt = tt - K[i]
        f = FK[:, i] + SLOPE[:, i] * dt
        imp = IK[:, i] + FK[:, i] * dt + 0.5 * SLOPE[:, i] * dt * dt
        frac = np.divide(imp, itot, out=np.ones(n), where=itot > 0)
        m = mdry + mprop * (1.0 - frac)
        return np.where(burning, f, 0.0), np.where(burning, m, mdry)

    def lookup(TAB, k, w):
        return TAB[rows, k] + w * (TAB[rows, k + 1] - TAB[rows, k])

    def deriv(t, X, rail_mask, burning):
        f, m = thrust_mass(t, burning)
        s_ = (X[:, 2] - Z0) * INVDZ
        k = np.floor(s_).astype(int)
        w = s_ - k
        lo, hi = k < 0, k > NMAX
        k = np.where(lo, 0, np.where(hi, NMAX, k))
        w = np.where(lo, 0.0, np.where(hi, 1.0, w))
        rho, a, wu, wv, g = (lookup(T_, k, w) for T_ in (RHO, A, WU, WV, GT))
        rx, ry, rz = X[:, 3] - wu, X[:, 4] - wv, X[:, 5]
        vrel = np.sqrt(rx * rx + ry * ry + rz * rz)
        mach = vrel / a
        mi = np.clip(np.searchsorted(M, mach, side="right") - 1, 0, max(len(M) - 2, 0))
        if len(M) > 1:
            wm = np.clip((mach - M[mi]) / (M[mi + 1] - M[mi]), 0.0, 1.0)
            cd = np.where(burning, lookup(CD_ON, mi, wm), lookup(CD_OFF, mi, wm))
        else:
            cd = np.where(burning, CD_ON[:, 0], CD_OFF[:, 0])
        drag = 0.5 * rho * vrel * vrel * area * cd
        acc_r = np.maximum((f - drag) / m - g * rail[:, 2], 0.0)
        safe = np.where(vrel > 1e-9, vrel, 1.0)
        k_ = (f - drag) / (m * safe)
        air = np.stack([k_ * rx, k_ * ry, k_ * rz - g], axis=1)
        vin = np.sqrt(X[:, 3] ** 2 + X[:, 4] ** 2 + X[:, 5] ** 2)
        kt = f / (m * np.where(vin > 1e-9, vin, 1.0))
        kd = drag / (m * safe)
        vel = np.stack([kt * X[:, 3] - kd * rx, kt * X[:, 4] - kd * ry, kt * X[:, 5] - kd * rz - g], axis=1)
        still = np.stack([f / m * rail[:, 0], f / m * rail[:, 1], f / m * rail[:, 2] - g], axis=1)
        free = np.where((along_v & (vin > 1e-9) & (vrel > 1e-9))[:, None], vel,
                        np.where((~along_v & (vrel > 1e-9))[:, None], air, still))
        return np.where(rail_mask[:, None], acc_r[:, None] * rail, free), mach

    def rk4(t, X, h, rail_mask, burning):
        V = X[:, 3:]
        A1, m1 = deriv(t, X, rail_mask, burning)
        V2 = V + 0.5 * h * A1
        A2, _ = deriv(t + 0.5 * h, np.hstack([X[:, :3] + 0.5 * h * V, V2]), rail_mask, burning)
        V3 = V + 0.5 * h * A2
        A3, _ = deriv(t + 0.5 * h, np.hstack([X[:, :3] + 0.5 * h * V2, V3]), rail_mask, burning)
        V4 = V + h * A3
        A4, _ = deriv(t + h, np.hstack([X[:, :3] + h * V3, V4]), rail_mask, burning)
        h6 = h / 6.0
        return np.hstack([X[:, :3] + h6 * (V + 2 * V2 + 2 * V3 + V4),
                          V + h6 * (A1 + 2 * A2 + 2 * A3 + A4)]), m1

    S = np.zeros((n, 6))
    S[:, 2] = elev
    on_rail = np.ones(n, bool)
    done = np.zeros(n, bool)
    out = [dict(rail_exit_t=None, rail_exit_v=None, bo=None) for _ in Ps]
    rail_len = np.array([P.rail_len for P in Ps])
    steps = np.zeros(n, int)
    vmax = np.zeros(n)
    mmax = np.zeros(n)
    bo_set = np.zeros(n, bool)
    t = 0.0
    t_max = min(P.t_max for P in Ps)
    while t < t_max and not done.all():
        if t < t_last_burn:
            i = bisect_right(knots, t)
            nxt = knots[i] if i < len(knots) else t_last_burn
            t1 = nxt if nxt - t <= dt_b * (1 + 1e-9) else t + dt_b
        else:
            t1 = t + dt_c
        h = t1 - t
        burning = t < tb
        X1, mach0 = rk4(t, S, h, on_rail, burning)
        active = ~done
        steps[active] += 1
        # rail exits (vectorised test, per-flight refinement)
        d1 = (X1[:, 0] * rail[:, 0] + X1[:, 1] * rail[:, 1] + (X1[:, 2] - elev) * rail[:, 2])
        for j in np.nonzero(active & on_rail & (d1 > rail_len))[0]:
            P, o = Ps[j], out[j]
            bj = bool(burning[j])
            ux, uy, uz = P.rail
            d0 = S[j, 0] * ux + S[j, 1] * uy + (S[j, 2] - P.elev) * uz
            v0 = S[j, 3] * ux + S[j, 4] * uy + S[j, 5] * uz
            v1 = X1[j, 3] * ux + X1[j, 4] * uy + X1[j, 5] * uz
            th = _hermite_root(d0, v0, float(d1[j]), v1, h, P.rail_len) if d1[j] > d0 else 1.0
            s_ex, _, _ = _rk4(P, t, tuple(float(v) for v in S[j]), th * h, True, bj)
            o["rail_exit_t"] = t + th * h
            o["rail_exit_v"] = math.sqrt(s_ex[3] ** 2 + s_ex[4] ** 2 + s_ex[5] ** 2)
            rest = h - th * h
            X1[j] = _rk4(P, t + th * h, s_ex, rest, False, bj)[0] if rest > 1e-15 else s_ex
            on_rail[j] = False
        sp1 = np.sqrt(X1[:, 3] ** 2 + X1[:, 4] ** 2 + X1[:, 5] ** 2)
        for j in np.nonzero(active & burning & (t1 >= tb) & ~bo_set)[0]:
            out[j]["bo"] = (Ps[j].t_burn, float(X1[j, 2] - Ps[j].elev), float(sp1[j]))
            bo_set[j] = True
        vmax = np.where(active, np.maximum(vmax, sp1), vmax)
        mmax = np.where(active, np.maximum(mmax, mach0), mmax)
        for j in np.nonzero(active & ~on_rail & (S[:, 5] > 0.0) & (X1[:, 5] <= 0.0))[0]:
            th = _hermite_peak(S[j, 2], S[j, 5], X1[j, 2], X1[j, 5], h)
            s_ap, _, _ = _rk4(Ps[j], t, tuple(float(v) for v in S[j]), th * h, False, bool(burning[j]))
            out[j]["apogee"] = (t + th * h, s_ap)
            done[j] = True
        S = np.where(done[:, None], S, X1)
        t = t1
    results = []
    for j, (P, o) in enumerate(zip(Ps, out)):
        if "apogee" not in o:
            raise RuntimeError(f"no apogee before t_max = {t_max} s")
        t_ap, s_ap = o["apogee"]
        bo = o["bo"] or (float("nan"),) * 3
        results.append(Fast3DofResult(
            apogee_asl_m=s_ap[2], apogee_agl_m=s_ap[2] - P.elev, apogee_time_s=t_ap,
            apogee_x_m=s_ap[0], apogee_y_m=s_ap[1], max_speed_m_s=float(vmax[j]), max_mach=float(mmax[j]),
            burnout_time_s=bo[0], burnout_altitude_agl_m=bo[1], burnout_speed_m_s=bo[2],
            rail_exit_time_s=o["rail_exit_t"], rail_exit_speed_m_s=o["rail_exit_v"], steps=int(steps[j])))
    return results
