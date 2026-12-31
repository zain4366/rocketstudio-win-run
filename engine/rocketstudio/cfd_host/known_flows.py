"""Flows with a known answer for the port and the body (T29): what V-CFD-06 to 09 and tools/verify_T29.py hold the solver against. Each has a function that makes the case and one that measures it.

Corner   expansion of Prandtl and Meyer: NACA Report 1135 (1953). The Mach number behind it is the mean of the uniform flow between the wall and the fan (ADR-032 decision 16).
Cone     supersonic flow past a cone, equation of G. I. Taylor and J. W. Maccoll (NACA Report 1135), solved here from the shock down to the cone.
Culick   gas from the wall of a long round port: F. E. C. Culick, AIAA Journal 4(8), 1966, 1462-1464. With the speed w at the wall and lengths in port radii: u = pi w x cos(pi r^2 / 2),
         v = -w sin(pi r^2 / 2) / r, and on the axis p(0) - p(x) = pi^2 rho w^2 x^2 / 2.
Ogive    drag of a pointed nose on a cylinder: R. L. McCoy, MC DRAG, BRL Technical Report ARBRL-TR-02293 (1981), supersonic head drag."""

from __future__ import annotations

import math

import numpy as np

from . import body as B
from . import flow as F
from . import mesh as M
from .gas import static
from .known import _crossing, block, normal_shock


# ----------------------------------------------------------------------------- corner

def prandtl_meyer(m, g: float):
    k = math.sqrt((g + 1) / (g - 1))
    b = np.sqrt(np.asarray(m, float) ** 2 - 1)
    return k * np.arctan(b / k) - np.arctan(b)


def mach_of_angle(nu, g: float):
    """The Mach number of a Prandtl-Meyer angle in radians."""
    nu = np.asarray(nu, float)
    lo, hi = np.ones(nu.shape), np.full(nu.shape, 80.0)
    for _ in range(90):
        mid = 0.5 * (lo + hi)
        low = prandtl_meyer(mid, g) < nu
        lo, hi = np.where(low, mid, lo), np.where(low, hi, mid)
    return 0.5 * (lo + hi)


def corner(d: dict) -> F.Case:
    ni, nj = d["cells"]
    g, m, th = d["gamma"], d["mach"], math.radians(d["angle_deg"])
    xs = np.linspace(-0.25 * d["length"], d["length"], ni + 1)
    xs[int(np.argmin(np.abs(xs)))] = 0.0
    low = np.where(xs > 0, -xs * math.tan(th), 0.0)
    y = low + (d["height"] - low) * np.linspace(0, 1, nj + 1)[:, None]
    W = np.array([1.0, m, 0.0, 1 / g])
    return block(np.broadcast_to(xs, y.shape).copy(), y, [(F.FIXED, tuple(W)), (F.EXTRAP, ()), (F.SLIP, ()), (F.FIXED, tuple(W))], g, W, "corner")


def corner_exact(d: dict) -> tuple[float, float]:
    """(Mach number, pressure over the pressure ahead) behind the fan."""
    g = d["gamma"]
    m2 = float(mach_of_angle(prandtl_meyer(d["mach"], g) + math.radians(d["angle_deg"]), g))
    return m2, static(m2, g)[0] / static(d["mach"], g)[0]


def measure_corner(d: dict, case: F.Case, W: np.ndarray) -> dict:
    g, th, geo, L = d["gamma"], math.radians(d["angle_deg"]), M.geometry(case.mesh), d["length"]
    m2, _ = corner_exact(d)
    x, y = geo["cx"], geo["cy"]
    p1 = 1 / g
    here = (x[0] > 0.5 * L) & (x[0] < 0.95 * L)
    mach = np.sqrt((W[..., 1] ** 2 + W[..., 2] ** 2) * W[..., 0] / (g * W[..., 3]))
    edge = x * math.tan(math.asin(1 / m2) - th)                            # the last line of the fan
    dy = np.diff(case.mesh.y, axis=0)[:, 0].max() * 1.3
    uniform = (x > 0.5 * L) & (x < 0.95 * L) & (y < edge - 3 * dy) & (y > -x * math.tan(th) + 3 * dy)
    level = 0.25 * d["height"]                                             # through the fan, along a line parallel to the flow ahead
    xs = x[0]
    got = np.array([np.interp(level, y[:, i], W[:, i, 3]) for i in range(len(xs))]) / p1
    phi = np.where(xs > 0, np.arctan2(level, np.maximum(xs, 1e-12)), math.pi / 2)
    ms = np.linspace(d["mach"], m2, 4000)                                  # on a line of the fan: angle = Mach angle less the turn so far
    at = np.arcsin(1 / ms) - (prandtl_meyer(ms, g) - prandtl_meyer(d["mach"], g))
    exact = static(np.interp(-phi, -at, ms), g)[0] / static(d["mach"], g)[0]
    return {"mach": d["mach"], "angle_deg": d["angle_deg"], "gamma": g, "wall_p_ratio": float(W[0, here, 3].mean() / p1), "wall_mach": float(mach[uniform].mean()), "fan_error": float(np.abs(got - exact).mean())}


# ----------------------------------------------------------------------------- cone and ogive on a cylinder

def cone_exact(m: float, half_angle_deg: float, g: float) -> tuple[float, float]:
    """(pressure on the cone over the pressure ahead, angle of the shock in degrees)."""
    want = math.radians(half_angle_deg)

    def down(beta: float) -> tuple[float, float]:
        """(angle of the cone this shock belongs to, pressure on it)."""
        mn = m * math.sin(beta)
        if mn <= 1:
            return 0.0, 1.0
        turn = math.atan(2 / math.tan(beta) * (mn * mn - 1) / (m * m * (g + math.cos(2 * beta)) + 2))
        p2, _ = normal_shock(mn, g)
        m2 = math.sqrt((1 + 0.5 * (g - 1) * mn * mn) / (g * mn * mn - 0.5 * (g - 1))) / math.sin(beta - turn)
        v = (2 / ((g - 1) * m2 * m2) + 1) ** -0.5
        y, h, t = np.array([v * math.cos(beta - turn), -v * math.sin(beta - turn)]), -beta / 2000, beta

        def slope(t, y):
            a = 0.5 * (g - 1) * (1 - y[0] ** 2 - y[1] ** 2)
            return np.array([y[1], (y[1] ** 2 * y[0] - a * (2 * y[0] + y[1] / math.tan(t))) / (a - y[1] ** 2)])
        while t + h > 1e-4:
            k1 = slope(t, y)
            k2 = slope(t + h / 2, y + h / 2 * k1)
            k3 = slope(t + h / 2, y + h / 2 * k2)
            k4 = slope(t + h, y + h * k3)
            new = y + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
            if new[1] >= 0:
                break
            y, t = new, t + h
        s = -y[1] / (new[1] - y[1])
        vc = y[0] + s * (new[0] - y[0])
        mc = math.sqrt(2 / (g - 1) * vc * vc / (1 - vc * vc))
        return t + s * h, p2 * static(mc, g)[0] / static(m2, g)[0]
    lo, hi = math.asin(1 / m), math.radians(75)
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if down(mid)[0] < want else (lo, mid)
    return down(hi)[1], math.degrees(hi)


def cone(d: dict) -> tuple[F.Case, B.Outline]:
    o = B.simple("cone", 0.5 / math.tan(math.radians(d["half_angle_deg"])), 1.0)
    return B.on_mesh(B.body_mesh(o, int(d["cells"]), [d["mach"]]), B.air(0), d["mach"], name="cone"), o


def measure_cone(d: dict, case: F.Case, W: np.ndarray) -> dict:
    g, geo = d["gamma"], M.geometry(case.mesh)
    long = 1 / math.tan(math.radians(d["half_angle_deg"]))                 # of the cone, in body radii
    _, beta = cone_exact(d["mach"], d["half_angle_deg"], g)
    level = 0.5 * (1 + normal_shock(d["mach"] * math.sin(math.radians(beta)), g)[0])
    xs, ys, skin = [], [], []
    for i in range(case.mesh.shape[1]):
        x = float(geo["cx"][0, i])
        if 0.4 * long <= x <= 0.9 * long:
            skin.append(W[0, i, 3])
            at = _crossing(geo["cy"][:, i], W[:, i, 3], level)
            if math.isfinite(at):
                xs.append(x)
                ys.append(at)
    return {"mach": d["mach"], "half_angle_deg": d["half_angle_deg"], "gamma": g, "surface_p_ratio": float(np.mean(skin)), "shock_angle_deg": math.degrees(math.atan(np.polyfit(xs, ys, 1)[0]))}


def head_drag(calibres: float, m: float, ogive: bool = True) -> float:
    """McCoy's drag coefficient of a pointed nose, base not counted; ogive: a tangent ogive, else a cone."""
    t, b, k = 1 / calibres, m * m - 1, float(ogive)
    return ((0.7156 - 0.5313 * k + 0.5950 * k * k) - (0.0796 + 0.0779 * k) * t * t) * (t * math.sqrt(b)) ** ((1.587 + 0.049 * k) + (0.1122 + 0.1658 * k) * t) / b


BODY_BEHIND = 6.0                                            # calibres of cylinder behind the nose


def ogive(d: dict) -> tuple[F.Case, B.Outline]:
    o = B.simple("ogive", d["calibres"], BODY_BEHIND)
    return B.on_mesh(B.body_mesh(o, int(d["cells"]), [d["mach"]]), B.air(0), d["mach"], name="ogive"), o


def measure_ogive(d: dict, case: F.Case, W: np.ndarray, o: B.Outline) -> dict:
    f = B.BodyFlow(case, W, B.air(0))
    f.shape = o
    return {"calibres": d["calibres"], "mach": d["mach"], "gamma": B.GAMMA, "cd": f.drag()["cd"]}


# ----------------------------------------------------------------------------- gas from the wall of a round port

def culick(d: dict) -> F.Case:
    ni, nj = d["cells"]
    g, L, w = d["gamma"], d["length_over_radius"], d["injection_mach"] * math.sqrt(d["gamma"])
    xs, ys = np.linspace(0, L, ni + 1), np.linspace(0, 1, nj + 1)
    x, y = np.meshgrid(xs, ys)
    xc, r = 0.5 * (xs[1:] + xs[:-1]), 0.5 * (ys[1:] + ys[:-1])[:, None]
    s = 0.5 * math.pi * r * r
    p = 1 + 0.5 * (math.pi * w) ** 2 * (L * L - xc * xc)
    W = np.stack(np.broadcast_arrays(p, math.pi * w * xc * np.cos(s), -w * np.sin(s) / r, p), axis=-1)
    return block(x, y, [(F.SLIP, ()), (F.BACKPRESS, (1.0, 1.0, 0.0, 0.0)), (F.SLIP, ()), (F.INJECT, (float(np.float32(w)), 1.0))], g, W, "culick", axi=True)


def measure_culick(d: dict, case: F.Case, W: np.ndarray) -> dict:
    """At five sixths of the length: the largest error of the speed along the port over the speed on the axis, of the speed inwards over its largest value, and the error of the pressure drop from the closed end."""
    g, w, geo = d["gamma"], d["injection_mach"] * math.sqrt(d["gamma"]), M.geometry(case.mesh)
    i = int(np.argmin(np.abs(geo["cx"][0] - d["length_over_radius"] * 5 / 6)))
    x, r = float(geo["cx"][0, i]), geo["cy"][:, i]
    rho = float(W[:, i, 0].mean())
    v = w / rho                                                            # the given mass flow at this station's density
    # the mass made ahead of the station at the density of each place: u scales with the mean of w / rho
    made = float((w / W[-1, :i + 1, 0]).mean())
    s = 0.5 * math.pi * r * r
    u_exact, v_exact = math.pi * made * x * np.cos(s), -v * np.sin(s) / r
    drop = float(W[0, 0, 3] - W[0, i, 3])
    x0 = float(geo["cx"][0, 0])
    exact = 0.5 * (math.pi * made) ** 2 * rho * (x * x - x0 * x0)
    c = math.sqrt(g * W[0, i, 3] / W[0, i, 0])
    return {"axial_error": float(np.abs(W[:, i, 1] - u_exact).max() / u_exact.max()), "radial_error": float(np.abs(W[:, i, 2] - v_exact).max() / np.abs(v_exact).max()), "pressure_drop_error": drop / exact - 1,
            "length_over_radius": d["length_over_radius"], "centre_mach": float(W[0, -1, 1] / c), "station_over_radius": x}
