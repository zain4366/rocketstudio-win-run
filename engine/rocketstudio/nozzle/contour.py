"""NOZ-01, NOZ-02: nozzle wall contours, SI. x = 0 at the throat plane, x < 0 upstream.

Convergent: straight cone at the convergent half angle, then a circular arc of radius Ru (default
1.5 rt) into the throat. Divergent: a circular arc of radius Rd (default 0.382 rt), then either
  conical  a cone tangent to the arc at the half angle a; length
           [rt (sqrt(eps) - 1) + Rd (sec a - 1)] / tan a; correction factor (1 + cos a) / 2
           (Sutton and Biblarz, Rocket Propulsion Elements, eq. 3-34)
  bell     the parabolic approximation of G. V. R. Rao (ARS Journal 30(6), 1960): a quadratic
           Bezier curve from the inflection point N on the arc (wall angle theta_n) to the exit E
           (wall angle theta_e), whose control point is where the two tangents cross. The length
           from the throat to the exit is a fraction of the 15 degree cone (re - rt) / tan 15 deg,
           the convention of Sutton and Biblarz, Table 3-4. The angles come from that table
           (rao.angles) unless they are entered.
  tic, moc truncated ideal contour and minimum-length nozzle by the method of characteristics
           (T27, nozzle/moc.py). Both need the gas: `gamma`. A TIC is as long as `tic_fraction` of
           the 15 degree cone, or has the design Mach number `tic_design_mach` and the length that
           follows; the minimum-length nozzle has a sharp corner at the throat and nothing to choose.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

import numpy as np

from . import rao

TYPES = ("conical", "bell", "tic", "moc")
BY_CHARACTERISTICS = ("tic", "moc")      # these two need the ratio of specific heats of the gas
TIC_FRACTION, TIC_FRACTION_MIN, TIC_FRACTION_MAX = 1.0, 0.4, 4.0
UPSTREAM_RATIO, DOWNSTREAM_RATIO = 1.5, 0.382
CONVERGENT_HALF_ANGLE = math.radians(45.0)
INLET_RATIO = 3.0                    # inlet diameter / throat diameter when none is given
REF_CONE = math.radians(15.0)
POINTS_DEFAULT, POINTS_MIN, POINTS_MAX = 240, 20, 4000
ARC_STEP = math.radians(1.0)


class NozzleError(Exception):
    def __init__(self, code: str, message: str, *, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


@dataclass
class Contour:
    type: str
    x: np.ndarray
    r: np.ndarray
    angle: np.ndarray                 # wall angle, rad (negative in the convergent)
    stations: dict[str, dict]
    dims: dict[str, Any]
    divergence: dict[str, Any]
    angles_from: str = ""
    in_table_range: bool = True
    warnings: list[str] = field(default_factory=list)
    divergent_from: int = 0           # index of the throat point
    pieces: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = field(default_factory=list, repr=False)

    def joints(self) -> dict[str, float]:
        """Largest gap in position (m) and in slope (rad) between neighbouring pieces of the wall."""
        pos = slope = 0.0
        for a, b in zip(self.pieces, self.pieces[1:]):
            pos = max(pos, math.hypot(a[0][-1] - b[0][0], a[1][-1] - b[1][0]))
            slope = max(slope, abs(a[2][-1] - b[2][0]))
        return {"position_m": pos, "slope_rad": slope}


def _f(g: Mapping[str, Any], key: str, lo: float, hi: float, default: float | None = None, *, incl: bool = False) -> float:
    v = g.get(key)
    if v is None:
        if default is None:
            raise NozzleError("MISSING_FIELD", f"{key} is required", field=key)
        return float(default)
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise NozzleError("BAD_VALUE", f"{key} must be a number", field=key) from None
    ok = math.isfinite(v) and (lo <= v <= hi if incl else lo < v < hi)
    if not ok:
        raise NozzleError("BAD_VALUE", f"{key} = {v:g} is outside {lo:g} to {hi:g}", fix=f"enter a value between {lo:g} and {hi:g}",
                          field=key)
    return v


def _arc(n_step: float, a0: float, a1: float):
    n = max(2, int(math.ceil(abs(a1 - a0) / n_step)) + 1)
    return np.linspace(a0, a1, n)


def build(g: Mapping[str, Any]) -> Contour:
    kind = g.get("type", "conical")
    if kind not in TYPES:
        raise NozzleError("UNKNOWN_TYPE", f"unknown contour type {kind!r}", fix="one of: " + ", ".join(TYPES), field="type")
    rt = 0.5 * _f(g, "throat_diameter_m", 0.0, 10.0)
    re = 0.5 * _f(g, "exit_diameter_m", 0.0, 100.0)
    ku = _f(g, "upstream_radius_ratio", 0.1, 10.0, UPSTREAM_RATIO, incl=True)
    kd = _f(g, "downstream_radius_ratio", 0.05, 10.0, DOWNSTREAM_RATIO, incl=True)
    beta = _f(g, "convergent_half_angle_rad", math.radians(5.0), math.radians(80.0), CONVERGENT_HALF_ANGLE, incl=True)
    r_in = 0.5 * _f(g, "inlet_diameter_m", 0.0, 100.0, INLET_RATIO * 2.0 * rt)
    n_pts = g.get("points", POINTS_DEFAULT)
    if isinstance(n_pts, bool) or not isinstance(n_pts, int) or not POINTS_MIN <= n_pts <= POINTS_MAX:
        raise NozzleError("BAD_VALUE", f"points must be a whole number from {POINTS_MIN} to {POINTS_MAX}", field="points")
    if r_in <= rt:
        raise NozzleError("BAD_VALUE", "the inlet diameter must be larger than the throat diameter", field="inlet_diameter_m")
    ru, rd = ku * rt, kd * rt
    eps = (re / rt) ** 2
    warnings: list[str] = []

    # ---- convergent: cone, then the upstream arc (angle phi from the throat, 0..beta)
    phi_in = math.acos(max(-1.0, 1.0 - (r_in - rt) / ru)) if r_in < rt + ru * (1.0 - math.cos(beta)) else beta
    pieces = []
    xa, ra = -ru * math.sin(phi_in), rt + ru * (1.0 - math.cos(phi_in))
    if phi_in >= beta and r_in > ra:
        x0 = xa - (r_in - ra) / math.tan(beta)
        s = np.linspace(0.0, 1.0, 12)
        pieces.append((x0 + s * (xa - x0), r_in + s * (ra - r_in), np.full(s.size, -beta)))
    else:
        x0 = xa
    ph = _arc(ARC_STEP, phi_in, 0.0)
    pieces.append((-ru * np.sin(ph), rt + ru * (1.0 - np.cos(ph)), -ph))

    # ---- divergent
    ref_len = (re - rt) / math.tan(REF_CONE)
    dims: dict[str, Any] = {"throat_diameter_m": 2.0 * rt, "exit_diameter_m": 2.0 * re, "area_ratio": eps,
                            "upstream_radius_m": ru, "downstream_radius_m": rd, "inlet_diameter_m": 2.0 * r_in,
                            "convergent_half_angle_rad": beta, "reference_cone_length_m": ref_len}
    stations: dict[str, dict] = {"inlet": {"x_m": float(x0), "r_m": r_in, "angle_rad": -min(phi_in, beta)},
                                 "throat": {"x_m": 0.0, "r_m": rt, "angle_rad": 0.0}}
    angles_from, in_range = "", True
    if kind == "conical":
        a = _f(g, "half_angle_rad", 0.0, math.radians(45.0))
        r_arc = rt + rd * (1.0 - math.cos(a))
        if re <= r_arc:
            raise NozzleError("BAD_VALUE", "the exit diameter is too small for a divergent cone after the throat arc",
                              why=f"the throat arc alone ends at a diameter of {2e3 * r_arc:.3f} mm",
                              fix="enter a larger exit diameter or a smaller downstream radius", field="exit_diameter_m")
        ph = _arc(ARC_STEP, 0.0, a)
        pieces.append((rd * np.sin(ph), rt + rd * (1.0 - np.cos(ph)), ph))
        xs, length = rd * math.sin(a), rd * math.sin(a) + (re - r_arc) / math.tan(a)
        s = np.linspace(0.0, 1.0, n_pts)
        pieces.append((xs + s * (length - xs), r_arc + s * (re - r_arc), np.full(n_pts, a)))
        stations["cone_start"] = {"x_m": xs, "r_m": r_arc, "angle_rad": a}
        stations["exit"] = {"x_m": length, "r_m": re, "angle_rad": a}
        dims.update(half_angle_rad=a, length_m=length, length_fraction=length / ref_len if ref_len > 0 else None)
        div = {"factor": 0.5 * (1.0 + math.cos(a)), "basis": "(1 + cos a) / 2 for a cone of half angle a (Sutton and Biblarz, eq. 3-34)"}
    elif kind in BY_CHARACTERISTICS:
        angles_from, div = _by_characteristics(kind, g, rt, re, rd, kd, ref_len, n_pts, pieces, stations, dims, warnings)
    else:
        frac = _f(g, "bell_fraction", 0.5, 1.2, 0.8, incl=True)
        if re <= rt:
            raise NozzleError("BAD_VALUE", "the exit diameter must be larger than the throat diameter", why="the part behind the throat widens towards the exit", fix="enter a larger exit diameter or a smaller throat", field="exit_diameter_m")
        tab = rao.angles(eps, frac)
        tn_in, te_in = g.get("theta_n_rad"), g.get("theta_e_rad")
        if tn_in is not None or te_in is not None:
            tn = _f(g, "theta_n_rad", 0.0, math.radians(60.0))
            te = _f(g, "theta_e_rad", 0.0, math.radians(45.0))
            angles_from, lam = "entered", None
            in_range = tab["inside"]
            div_basis = "not tabulated for entered angles; read it from Sutton and Biblarz, Figure 3-13"
        else:
            tn, te, lam, in_range = tab["theta_n_rad"], tab["theta_e_rad"], tab["lambda"], tab["inside"]
            angles_from = f"{tab['source']}: {tab['how']}"
            div_basis = ("interpolated in Sutton and Biblarz, Table 3-4" if in_range
                         else "not tabulated at this area ratio and length; read it from Sutton and Biblarz, Figure 3-13")
            if not in_range:
                warnings.append(f"Bell angles: this nozzle (area ratio {eps:.3g}, {frac:.0%} length) is outside the published table "
                                f"(Sutton and Biblarz, Table 3-4: area ratios 10 to 50, 60 % to 80 % length). The {tab['how'].split(';')[0]} "
                                "is used. Read the inflection and exit angles from the Rao chart and enter them to replace it.")
        length = frac * ref_len
        xn, rn = rd * math.sin(tn), rt + rd * (1.0 - math.cos(tn))
        m1, m2 = math.tan(tn), math.tan(te)
        xq = ((re - m2 * length) - (rn - m1 * xn)) / (m1 - m2) if m1 > m2 else math.nan
        if not (m1 > m2 and xn < xq < length):
            raise NozzleError("BELL_INFEASIBLE", "these angles cannot form a parabola of this length",
                              why=(f"the mean wall slope from the inflection point to the exit is "
                                   f"{math.degrees(math.atan2(re - rn, length - xn)):.1f} deg; it must lie between the exit angle "
                                   f"{math.degrees(te):.1f} deg and the inflection angle {math.degrees(tn):.1f} deg"),
                              fix="change the length fraction or the two angles", field="theta_n_rad")
        rq = m1 * xq + (rn - m1 * xn)
        ph = _arc(ARC_STEP, 0.0, tn)
        pieces.append((rd * np.sin(ph), rt + rd * (1.0 - np.cos(ph)), ph))
        t = np.linspace(0.0, 1.0, n_pts)
        bx = (1 - t) ** 2 * xn + 2 * (1 - t) * t * xq + t ** 2 * length
        br = (1 - t) ** 2 * rn + 2 * (1 - t) * t * rq + t ** 2 * re
        ang = np.arctan2((1 - t) * (rq - rn) + t * (re - rq), (1 - t) * (xq - xn) + t * (length - xq))
        pieces.append((bx, br, ang))
        stations["inflection"] = {"x_m": xn, "r_m": rn, "angle_rad": tn}
        stations["exit"] = {"x_m": length, "r_m": re, "angle_rad": te}
        dims.update(length_m=length, length_fraction=frac, theta_n_rad=tn, theta_e_rad=te)
        div = {"factor": lam, "basis": div_basis}

    xs_, rs_, as_ = [pieces[0][0]], [pieces[0][1]], [pieces[0][2]]
    for px, pr, pa in pieces[1:]:
        xs_.append(px[1:]); rs_.append(pr[1:]); as_.append(pa[1:])
    x, r, ang = np.concatenate(xs_), np.concatenate(rs_), np.concatenate(as_)
    k = int(np.argmin(np.abs(x)))
    x[k], r[k], ang[k] = 0.0, rt, 0.0
    dims["convergent_length_m"] = float(-x[0])
    dims["total_length_m"] = float(dims["length_m"] - x[0])
    return Contour(type=kind, x=x, r=r, angle=ang, stations=stations, dims=dims, divergence=div, angles_from=angles_from,
                   in_table_range=in_range, warnings=warnings, divergent_from=k, pieces=pieces)


def _by_characteristics(kind: str, g: Mapping[str, Any], rt: float, re: float, rd: float, kd: float, ref_len: float, n_pts: int, pieces: list, stations: dict, dims: dict,
                        warnings: list) -> tuple[str, dict[str, Any]]:
    """The divergent wall of a truncated ideal contour or a minimum-length nozzle; fills pieces, stations and dims."""
    from ..propellants import ideal
    from . import moc
    name = "a truncated ideal contour" if kind == "tic" else "a minimum-length nozzle"
    if g.get("gamma") is None:
        raise NozzleError("GAS_NEEDED", f"{name} depends on the gas: its ratio of specific heats is not known", why="the wall is made from the waves in the flow, which differ from gas to gas",
                          fix="solve the engine first, or enter the gas on the Nozzle page", field="type")
    gamma = _f(g, "gamma", ideal.GAMMA_MIN, ideal.GAMMA_MAX)
    if re <= rt:
        raise NozzleError("BAD_VALUE", "the exit diameter must be larger than the throat diameter", why="the part behind the throat widens towards the exit", fix="enter a larger exit diameter or a smaller throat", field="exit_diameter_m")
    rr = re / rt
    mach_in = g.get("tic_design_mach") if kind == "tic" else None
    try:
        if kind == "moc":
            wall = moc.minimum_length(gamma, rr)
            length = wall.length
        else:
            frac = _f(g, "tic_fraction", TIC_FRACTION_MIN, TIC_FRACTION_MAX, TIC_FRACTION, incl=True)
            cut = moc.truncated(gamma, rr, None if mach_in is not None else frac * ref_len / rt, kd, None if mach_in is None else _f(g, "tic_design_mach", 1.0, moc.MACH_MAX, incl=True))
            wall, length = cut.wall, cut.length
    except moc.OutOfReach as exc:
        limit = exc.length * rt / ref_len
        if exc.side == "low":
            raise NozzleError("TIC_MACH_TOO_LOW", exc.args[0], fix=f"enter a design Mach number above {exc.mach:.3g}", field="tic_design_mach") from None
        raise NozzleError("TIC_TOO_SHORT" if exc.side == "short" else "TIC_TOO_LONG", exc.args[0],
                          why=f"for this area ratio and gas the length lies {'above' if exc.side == 'short' else 'below'} {100 * limit:.4g} % of the 15 degree cone",
                          fix=f"enter a length {'above' if exc.side == 'short' else 'below'} {100 * limit:.4g} %, or change the exit diameter", field="tic_fraction") from None
    except moc.FlowError as exc:
        raise NozzleError("NO_WALL", f"{name} could not be made: {exc}", fix="choose a bell or a cone, or change the exit diameter", field="type") from None
    if kind == "tic":
        ph = _arc(ARC_STEP, 0.0, wall.throat_angle)
        pieces.append((rd * np.sin(ph), rt + rd * (1.0 - np.cos(ph)), ph))
    x0 = float(wall.turn[0, 0])
    s = np.linspace(0.0, 1.0, n_pts)
    w = wall.sample(x0 + (length - x0) * (0.35 * s + 0.65 * s * s))           # closer together near the throat, where the wall bends most
    x, r, th = w[:, 0] * rt, w[:, 1] * rt, w[:, 2]
    x[0], r[0] = pieces[-1][0][-1] if kind == "tic" else 0.0, pieces[-1][1][-1] if kind == "tic" else rt
    x[-1], r[-1] = length * rt, re
    th[0] = wall.throat_angle
    pieces.append((x, r, th))
    xm, tm = wall.steepest
    if xm >= length:                                                          # cut off before the wall begins to turn back
        xm, tm = length, float(th[-1])
        warnings.append(f"This contour is so short that its wall never turns back towards the axis: the flow leaves at {math.degrees(tm):.0f} degrees. Enter a greater length.")
    if kind == "tic":
        stations["inflection"] = {"x_m": float(x[0]), "r_m": float(r[0]), "angle_rad": wall.throat_angle}
    else:
        dims["downstream_radius_m"] = 0.0
        stations["corner"] = {"x_m": 0.0, "r_m": rt, "angle_rad": wall.throat_angle}
    stations["steepest"] = {"x_m": xm * rt, "r_m": float(wall.sample(xm)[0, 1]) * rt, "angle_rad": tm}
    stations["exit"] = {"x_m": length * rt, "r_m": re, "angle_rad": float(th[-1])}
    one = ideal.nozzle(gamma, 1.0, eps=rr * rr)
    cf = wall.thrust(length)
    lam = (cf - one["pe_Pa"] * rr * rr) / one["Cf_mom"]
    dims.update(length_m=length * rt, length_fraction=length * rt / ref_len, theta_n_rad=wall.throat_angle, theta_e_rad=float(th[-1]), steepest_angle_rad=tm, design_mach=wall.design_mach,
                exit_wall_mach=float(w[-1, 3]), ideal_length_m=wall.length * rt, cf_vac=cf, gamma=gamma)
    if mach_in is not None:
        warnings.append(f"This wall's length follows from the design Mach number {wall.design_mach:.3g}; the length percentage is not used.")
    return (f"method of characteristics, gamma {gamma:.4g}, design Mach number {wall.design_mach:.3g}",
            {"factor": lam, "basis": "from the pressure on the wall in the same calculation: constant gamma, no friction"})


def measured_angles(c: Contour) -> dict[str, float]:
    """Wall angles measured on the stored points of the last piece (3-point one-sided differences,
    exact for the parabola): at its start (inflection point or cone start) and at the exit."""
    x, r = c.pieces[-1][0], c.pieces[-1][1]
    a0 = math.atan2(-3 * r[0] + 4 * r[1] - r[2], -3 * x[0] + 4 * x[1] - x[2])
    a1 = math.atan2(3 * r[-1] - 4 * r[-2] + r[-3], 3 * x[-1] - 4 * x[-2] + x[-3])
    return {"theta_n_rad": a0, "theta_e_rad": a1}
