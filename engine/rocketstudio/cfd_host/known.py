"""Flows with a known answer: what V-CFD-01 to 05 and tools/verify_T28.py hold the solver against. Each has a function that makes the case and one that measures a finished flow.

Shock tube: G. A. Sod, J. Comput. Phys. 27 (1978); its exact solution as in E. F. Toro, Riemann Solvers and Numerical Methods for Fluid Dynamics, 3rd ed., chapter 4. Oblique and normal shocks, flow
in a duct: NACA Report 1135. Couette flow with friction heat, flat plate (Blasius), pipe (Hagen-Poiseuille): H. Schlichting, K. Gersten, Boundary-Layer Theory."""

from __future__ import annotations

import math

import numpy as np

from . import flow as F
from . import mesh as M
from .gas import choked, mach_of_area, static

BLASIUS_CF = 0.664115


def block(x: np.ndarray, y: np.ndarray, sides: list[tuple[int, tuple]], g: float, W: np.ndarray, name: str, axi: bool = False, **kw) -> F.Case:
    """A case on one block without empty cells; sides: left, right, below, above."""
    nj, ni = x.shape[0] - 1, x.shape[1] - 1
    m = M.Mesh(x, y, np.zeros((nj, ni), bool), axi)
    I, J = M.codes(m.blank, 1, 2, 3, 4)
    W = np.broadcast_to(W, (nj, ni, 4))
    slots = [(k, tuple(float(v) for v in (*p, 0, 0, 0, 0)[:4])) for k, p in sides]
    return F.Case(m, g, slots, I, J, F.conserved(*(W[..., k] for k in range(4)), g), name=name, **kw)


def _grid(xs: np.ndarray, ys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return np.meshgrid(xs, ys)


def _crossing(x, f, level: float, last: bool = True) -> float:
    """Where f passes a level, by straight lines between the points; the last such place, or the first."""
    d = np.asarray(f) - level
    hit = np.nonzero(d[:-1] * d[1:] <= 0)[0]
    if not len(hit):
        return math.nan
    i = int(hit[-1 if last else 0])
    return float(x[i] + (x[i + 1] - x[i]) * (d[i] / (d[i] - d[i + 1]) if d[i] != d[i + 1] else 0.0))


# ----------------------------------------------------------------------------- shock tube

def sod(d: dict) -> F.Case:
    n, g = int(d["cells"]), d["gamma"]
    x, y = _grid(np.linspace(0, 1, n + 1), np.array([0, 1, 2]) / n)
    xc = (np.arange(n) + 0.5) / n
    (rl, ul, pl), (rr, ur, pr) = d["left"], d["right"]
    W = np.stack([np.where(xc < 0.5, rl, rr), np.where(xc < 0.5, ul, ur), 0 * xc, np.where(xc < 0.5, pl, pr)], axis=-1)[None]
    return block(x, y, [(F.EXTRAP, ()), (F.EXTRAP, ()), (F.SLIP, ()), (F.SLIP, ())], g, W, "sod", t_end=d["time"])


def sod_exact(d: dict, x: np.ndarray) -> dict:
    """The exact solution (a rarefaction to the left, a shock to the right)."""
    g, t = d["gamma"], d["time"]
    (rl, ul, pl), (rr, ur, pr) = d["left"], d["right"]
    cl, cr = math.sqrt(g * pl / rl), math.sqrt(g * pr / rr)

    def f(p):
        a = 2 * cl / (g - 1) * ((p / pl) ** ((g - 1) / (2 * g)) - 1)
        b = (p - pr) * math.sqrt(2 / ((g + 1) * rr) / (p + (g - 1) / (g + 1) * pr))
        return a + b + ur - ul
    lo, hi = pr, pl
    for _ in range(200):
        p = 0.5 * (lo + hi)
        lo, hi = (p, hi) if f(p) < 0 else (lo, p)
    u = ul - 2 * cl / (g - 1) * ((p / pl) ** ((g - 1) / (2 * g)) - 1)
    rsl = rl * (p / pl) ** (1 / g)
    k = (g - 1) / (g + 1)
    rsr = rr * (p / pr + k) / (k * p / pr + 1)
    s = ur + cr * math.sqrt((g + 1) / (2 * g) * p / pr + (g - 1) / (2 * g))
    head, tail, contact, shock = 0.5 + (ul - cl) * t, 0.5 + (u - cl * (p / pl) ** ((g - 1) / (2 * g))) * t, 0.5 + u * t, 0.5 + s * t
    fan = rl * (2 / (g + 1) + k / cl * (ul - (x - 0.5) / t)) ** (2 / (g - 1))
    rho = np.where(x < head, rl, np.where(x < tail, fan, np.where(x < contact, rsl, np.where(x < shock, rsr, rr))))
    return {"rho": rho, "contact": contact, "shock": shock, "between": (rsl, rsr, rr)}


def measure_sod(d: dict, W: np.ndarray) -> dict:
    n = int(d["cells"])
    x, rho = (np.arange(n) + 0.5) / n, W[..., 0].mean(axis=0)
    e = sod_exact(d, x)
    a, b, c = e["between"]
    return {"shock_error_cells": (_crossing(x, rho, 0.5 * (b + c)) - e["shock"]) * n, "contact_error_cells": (_crossing(x, rho, 0.5 * (a + b)) - e["contact"]) * n, "density_l1": float(np.abs(rho - e["rho"]).mean())}


# ----------------------------------------------------------------------------- a duct with a throat: plane, gently curved

def _duct(d: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
    ae, ai = d["exit_area"], d["inlet_area"]
    n = int(d["cells"])
    k = 0.004
    x0, x1 = -math.sqrt((ai - 1) / k), math.sqrt((ae - 1) / k)
    xs = np.linspace(x0, x1, n + 1)
    return xs, 1 + k * xs * xs, 2 * k * xs, k, x1


def duct(d: dict, rows: int = 8) -> F.Case:
    """Choked flow through a duct; with `shock_at` (share of the divergent length) against the back pressure that puts a normal shock there."""
    g = d["gamma"]
    xs, h, _, k, x1 = _duct(d)
    y = np.outer(np.linspace(0, 1, rows + 1), h)
    x = np.broadcast_to(xs, y.shape).copy()
    xc, hc = 0.5 * (xs[1:] + xs[:-1]), 0.5 * (h[1:] + h[:-1])
    shock = "shock_at" in d
    mach = mach_of_area(hc, g, (xc > 0) & (not shock))
    p, rho, q = static(mach, g)
    ang = np.arctan(np.outer((np.arange(rows) + 0.5) / rows, 2 * k * xc))
    W = np.stack(np.broadcast_arrays(rho, q * np.cos(ang), q * np.sin(ang), p), axis=-1)
    out = (F.BACKPRESS, (back_pressure(1 + k * (d["shock_at"] * x1) ** 2, d["exit_area"], g),)) if shock else (F.EXTRAP, ())
    return block(x, y, [(F.TOTAL, (1, 1, 1, 0)), out, (F.SLIP, ()), (F.SLIP, ())], g, W, "normal_shock" if shock else "nozzle_q1d")


def normal_shock(m: float, g: float) -> tuple[float, float]:
    """(p2/p1, total pressure ratio)."""
    r = (g + 1) * m * m / ((g - 1) * m * m + 2)
    p = 1 + 2 * g / (g + 1) * (m * m - 1)
    return p, r ** (g / (g - 1)) * p ** (-1 / (g - 1))


def back_pressure(shock_area: float, exit_area: float, g: float) -> float:
    loss = normal_shock(float(mach_of_area(shock_area, g, True)), g)[1]
    return loss * static(float(mach_of_area(exit_area * loss, g, False)), g)[0]


def measure_duct(d: dict, W: np.ndarray, FI: np.ndarray) -> dict:
    g = d["gamma"]
    xs, h, _, k, x1 = _duct(d)
    mach = np.sqrt((W[..., 1] ** 2 + W[..., 2] ** 2) * W[..., 0] / (g * W[..., 3]))
    flow_in, out = FI[:, 0, 0].sum(), FI[:, -1, 0]
    r = {"gamma": g, "area_ratio": d["exit_area"], "exit_mach": float((mach[:, -1] * out).sum() / out.sum()), "cd": float(flow_in / choked(g)), "mass_balance": float(out.sum() / flow_in - 1)}
    if "shock_at" in d:
        xc, p = 0.5 * (xs[1:] + xs[:-1]), W[..., 3].mean(axis=0)
        at = d["shock_at"] * x1
        p1 = static(float(mach_of_area(1 + k * at * at, g, True)), g)[0]
        mid = 0.5 * p1 * (1 + normal_shock(float(mach_of_area(1 + k * at * at, g, True)), g)[0])
        i = next((i for i in range(len(xc) - 1) if xc[i] > 0 and p[i] < mid <= p[i + 1]), None)
        r.update(shock_x_m=float(xc[i] + (xc[i + 1] - xc[i]) * (mid - p[i]) / (p[i + 1] - p[i])) if i is not None else math.nan, exact_x_m=at, cell_m=float(xs[1] - xs[0]), divergent_length_m=x1)
    return r


# ----------------------------------------------------------------------------- wedge

def wedge(d: dict) -> F.Case:
    ni, nj = d["cells"]
    g, m, th = d["gamma"], d["mach"], math.radians(d["angle_deg"])
    xs = np.linspace(-0.5, 1.5, ni + 1)
    low = np.where(xs > 0, xs * math.tan(th), 0.0)
    s = np.linspace(0, 1, nj + 1)[:, None]
    y = low + (1.6 - low) * s
    W = np.array([1.0, m, 0.0, 1 / g])
    far = (F.FIXED, tuple(W))
    return block(np.broadcast_to(xs, y.shape).copy(), y, [far, (F.EXTRAP, ()), (F.SLIP, ()), far], g, W, "wedge")


def measure_wedge(d: dict, case: F.Case, W: np.ndarray) -> dict:
    _, r = wedge_exact(d["mach"], d["angle_deg"], d["gamma"])
    geo = M.geometry(case.mesh)
    p1, xs, ys, behind = 1 / d["gamma"], [], [], []
    for i in range(case.mesh.shape[1]):
        x, y, p = geo["cx"][:, i].mean(), geo["cy"][:, i], W[:, i, 3]
        if 0.3 <= x <= 1.3:
            at = _crossing(y, p, 0.5 * p1 * (1 + r))
            if math.isfinite(at):
                dy = (y[-1] - y[0]) / (len(y) - 1)
                xs.append(x)
                ys.append(at)
                behind.append(p[(y < at - 6 * dy) & (y > y[0] + 2 * dy)])
    return {"mach": d["mach"], "angle_deg": d["angle_deg"], "gamma": d["gamma"], "beta_deg": math.degrees(math.atan(np.polyfit(xs, ys, 1)[0])), "p2_p1": float(np.concatenate(behind).mean() / p1)}


def wedge_exact(m: float, angle_deg: float, g: float) -> tuple[float, float]:
    """Weak shock: (angle in degrees, p2/p1)."""
    th = math.radians(angle_deg)

    def f(b):
        return 2 / math.tan(b) * (m * m * math.sin(b) ** 2 - 1) / (m * m * (g + math.cos(2 * b)) + 2) - math.tan(th)
    lo = hi = math.asin(1 / m)
    while f(hi) < 0:
        lo, hi = hi, hi + 1e-3
    for _ in range(100):
        b = 0.5 * (lo + hi)
        lo, hi = (b, hi) if f(b) < 0 else (lo, b)
    return math.degrees(b), normal_shock(m * math.sin(b), g)[0]


# ----------------------------------------------------------------------------- the 15 degree cone of T4: its last column lies on a sphere round the cone's tip

def cone(d: dict) -> F.Case:
    ni, nj = d["cells"]
    g, a, b = d["gamma"], math.radians(15), math.radians(30)
    up, down, rin, re = 1.5, 1.0, 2.0, math.sqrt(d["area_ratio"])
    xu, ru = -up * math.sin(b), 1 + up * (1 - math.cos(b))
    xc0 = xu - (rin - ru) / math.tan(b)
    xd, rd = down * math.sin(a), 1 + down * (1 - math.cos(a))
    xe, tip = xd + (re - rd) / math.tan(a), xd - rd / math.tan(a)

    def wall(x):
        return np.select([x <= xc0, x <= xu, x <= 0, x <= xd], [rin, rin - (x - xc0) * math.tan(b), 1 + up - np.sqrt(np.maximum(0, up * up - x * x)), 1 + down - np.sqrt(np.maximum(0, down * down - x * x))],
                         rd + (x - xd) * math.tan(a))
    xw = np.linspace(xc0 - 1, xe, ni + 1)
    rw = wall(xw)
    w = np.clip(xw / 2, 0, 1)
    w = w * w * (3 - 2 * w)
    R, phi = np.hypot(xw - tip, rw), np.arctan2(rw, xw - tip)
    s = np.linspace(0, 1, nj + 1)[:, None]
    x, y = (1 - w) * xw + w * (tip + R * np.cos(s * phi)), (1 - w) * s * rw + w * R * np.sin(s * phi)
    y[0] = 0
    mid = 0.5 * (xw[1:] + xw[:-1])
    p, rho, q = static(mach_of_area(wall(mid) ** 2, g, mid > 0), g)
    ang = np.arctan((np.arange(nj)[:, None] + 0.5) / nj * np.diff(rw) / np.diff(xw))
    W = np.stack(np.broadcast_arrays(rho, q * np.cos(ang), q * np.sin(ang), p), axis=-1)
    return block(x, y, [(F.TOTAL, (1, 1, 1, 0)), (F.EXTRAP, ()), (F.SLIP, ()), (F.SLIP, ())], g, W, "conical15", axi=True)


def measure_cone(d: dict, case: F.Case, W: np.ndarray, FI: np.ndarray) -> dict:
    g, geo = d["gamma"], M.geometry(case.mesh)
    last, out = W[:, -1], FI[:, -1, 0]
    q = np.hypot(last[:, 1], last[:, 2])
    mach = q / np.sqrt(g * last[:, 3] / last[:, 0])
    return {"gamma": g, "cap_area_ratio": float(geo["SI"][:, -1].sum() * choked(g) / out.sum()), "cap_mach": float((mach * out).sum() / out.sum()), "divergence_factor": float((last[:, 1] * out).sum() / (q * out).sum()),
            "mass_balance": float(out.sum() / FI[:, 0, 0].sum() - 1)}


# ----------------------------------------------------------------------------- friction: Couette, flat plate, pipe

def couette(d: dict, exponent: float) -> F.Case:
    """Gas between a plate at rest and one that moves, both at one temperature: friction heats the gas between them. One column of cells: what flows in on the left flows out on the right."""
    g, m, n = d["gamma"], d["mach"], int(d["cells"])
    tw = 1 / g                                                # speed of sound 1 at the walls
    x, y = _grid(np.array([0.0, 0.25]), np.linspace(0, 1, n + 1))
    yc = (np.arange(n) + 0.5)[:, None] / n
    W = np.stack(np.broadcast_arrays(np.ones((n, 1)), m * yc, 0.0, tw), axis=-1)
    return block(x, y, [(F.EXTRAP, ()), (F.EXTRAP, ()), (F.WALL, (0, 0, tw)), (F.WALL, (m, 0, tw))], g, W, "couette", mu0=m / d["reynolds"] / tw ** exponent, mu_exponent=exponent, prandtl=d["prandtl"])


def couette_exact(d: dict, exponent: float, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(speed over the moving wall's, temperature over the walls') at the height y: the energy equation gives T(u), and constant shear gives y(u)."""
    s = np.linspace(0, 1, 20001)
    T = 1 + 0.5 * d["prandtl"] * (d["gamma"] - 1) * d["mach"] ** 2 * s * (1 - s)
    mu = T ** exponent
    h = np.concatenate([[0], np.cumsum(0.5 * (mu[1:] + mu[:-1]))])
    u = np.interp(y, h / h[-1], s)
    return u, np.interp(u, s, T)


def measure_couette(d: dict, exponent: float, W: np.ndarray) -> dict:
    n = int(d["cells"])
    y = (np.arange(n) + 0.5) / n
    u, T = couette_exact(d, exponent, y)
    a = W.mean(axis=1)
    return {"mach": d["mach"], "velocity_error": float(np.abs(a[:, 1] / d["mach"] - u).max()), "temperature_error": float(np.abs(a[:, 3] / a[:, 0] * d["gamma"] / T - 1).max())}


def plate(mach: float = 0.3, reynolds: float = 1e4, cells: tuple[int, int] = (96, 48), g: float = 1.4) -> F.Case:
    """Flow along a flat plate that starts at x = 0 and is one long; Reynolds number at its end."""
    ni, nj = cells
    ahead = ni // 4
    a = np.linspace(0, 1, ni - ahead + 1) ** 1.6
    b = -0.6 * np.linspace(0, 1, ahead + 1)[::-1] ** 1.6
    xs = np.concatenate([b[:-1], a])
    d = 5 / math.sqrt(reynolds)
    ys = M._stretched(d / 18, 1.0, 1.35 if nj < 40 else 1.14)
    x, y = _grid(xs, ys)
    p0 = (1 + 0.5 * (g - 1) * mach * mach) ** (g / (g - 1)) / g
    r0 = (1 + 0.5 * (g - 1) * mach * mach) ** (1 / (g - 1))
    W = np.array([1.0, mach, 0.0, 1 / g])
    c = block(x, y, [(F.TOTAL, (p0, r0, 1, 0)), (F.BACKPRESS, (1 / g,)), (F.SLIP, ()), (F.BACKPRESS, (1 / g, 0, 0.9)), (F.WALL, ())], g, W, "flat_plate", mu0=mach / reynolds * g ** 0.7, mu_exponent=0.7, prandtl=0.72)
    c.J[0, ahead:] = -5
    return c


def measure_plate(case: F.Case, W: np.ndarray, FJ_friction: np.ndarray, mach: float = 0.3, reynolds: float = 1e4, stations: tuple = (0.3, 0.5, 0.7, 0.85)) -> dict:
    m, geo = case.mesh, M.geometry(case.mesh)
    s, f = blasius()
    rows = []
    for at in stations:
        i = int(np.argmin(np.abs(geo["cx"][0] - at)))
        x = float(geo["cx"][0, i])
        tau = abs(FJ_friction[0, i, 1]) / geo["SJ"][0, i]
        edge = float(W[:, i, 1].max())
        rho = float(W[np.argmax(W[:, i, 1]), i, 0])
        re = rho * edge * x / (mach / reynolds)
        eta = geo["cy"][:, i] * math.sqrt(re) / x
        inside = eta < 8
        rows.append({"x": x, "re_x": re, "cf": float(tau / (0.5 * rho * edge * edge)), "profile_error": float(np.abs(W[inside, i, 1] / edge - np.interp(eta[inside], s, f)).max())})
    return {"rows": rows, "cells": m.cells}


def turbulent_plate(mach: float, reynolds: float, cells: tuple[int, int] = (64, 48), first: float = 4e-5, g: float = 1.4) -> F.Case:
    """Turbulent flow along a flat plate that starts at x = 0 and is one long, with no heat through it; Reynolds number at its end, height of the first cell. Supersonic: the whole flow comes in as it is given."""
    ni, nj = cells
    ahead = max(4, ni // 8)
    a = np.linspace(0, 1, ni - ahead + 1) ** 1.4
    b = -0.15 * np.linspace(0, 1, ahead + 1)[::-1] ** 1.4
    height = 0.12 if mach > 1 else 0.3
    ys, lo, hi = None, 1.0 + 1e-6, 2.0
    for _ in range(60):                                       # the growth that fills the height with this many cells
        q = 0.5 * (lo + hi)
        lo, hi = (q, hi) if first * (q ** nj - 1) / (q - 1) < height else (lo, q)
    ys = first * (hi ** np.arange(nj + 1) - 1) / (hi - 1)
    x, y = _grid(np.concatenate([b[:-1], a]), ys)
    k = 1 + 0.5 * (g - 1) * mach * mach
    nu = mach / reynolds
    xc, yc = np.maximum(0.25 * (x[1:, 1:] + x[1:, :-1] + x[:-1, 1:] + x[:-1, :-1]), 1e-9), 0.25 * (y[1:, 1:] + y[1:, :-1] + y[:-1, 1:] + y[:-1, :-1])
    plate = 0.25 * (x[1:, 1:] + x[1:, :-1] + x[:-1, 1:] + x[:-1, :-1]) > 0
    layer = np.where(plate, 0.16 * xc * (xc * reynolds) ** (-1 / 7), 1e-9)                                   # the first flow: a layer with the 1/7 profile; where the run ends does not depend on it
    u = mach * np.minimum(1, yc / layer) ** (1 / 7)
    W = np.stack(np.broadcast_arrays(1 / (1 + 0.5 * (g - 1) * 0.88 * (mach * mach - u * u)), u, 0.0, 1 / g), axis=-1)
    nu0 = 3 * nu + np.where(yc < layer, 0.41 * 0.04 * mach * yc * (1 - yc / layer), 0)
    here = (F.FIXED, (1.0, mach, 0.0, 1 / g))
    sides = [here, (F.EXTRAP, ()), (F.SLIP, ()), here] if mach > 1 else [(F.TOTAL, (k ** (g / (g - 1)) / g, k ** (1 / (g - 1)), 1, 0)), (F.BACKPRESS, (1 / g,)), (F.SLIP, ()), (F.BACKPRESS, (1 / g, 0, 0.9))]
    c = block(x, y, [*sides, (F.WALL, ())], g, W, "turbulent_plate", mu0=mach / reynolds * g ** 0.7, mu_exponent=0.7, prandtl=0.72, turbulent=True, nu0=nu0)
    c.J[0, ahead:] = -5
    return c


def van_driest_2(re_x: float, mach: float, g: float = 1.4, exponent: float = 0.7, recovery: float = 0.88) -> float:
    """Friction coefficient of a turbulent layer on a flat plate that takes no heat: E. R. van Driest's second theory (Aeronautical Engineering Review 15, 1956) in the form of E. J. Hopkins and M. Inouye,
    AIAA Journal 9(6), 1971, on the Karman-Schoenherr law: F_c c_f and F_x Re_x are those of a flow of constant density."""
    m = 0.5 * (g - 1) * mach * mach * recovery
    wall = 1 + m                                              # wall temperature over the edge's
    fc = m / math.asin(math.sqrt(m / wall)) ** 2 if m > 1e-9 else 1.0
    re = re_x * wall ** -exponent / fc
    cf = 0.003
    for _ in range(60):                                       # 0.242 / sqrt(C_F) = log10(Re C_F)
        cf = (0.242 / math.log10(re * cf)) ** 2
    return 0.242 * cf / (0.242 + 0.8686 * math.sqrt(cf)) / fc


def measure_turbulent_plate(case: F.Case, W: np.ndarray, mach: float, reynolds: float, stations: tuple = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9), at: float = 0.8) -> dict:
    """Friction at some places against van_driest_2, and the speed across the layer at one place against the law of the wall, u+ = ln(y+) / 0.41 + 5.0 (D. Coles, 1968), on van Driest's transformed speed."""
    from . import turbulence as T
    s = F.Solver(case)
    tau = s.turb.shear(W)[0]
    geo, g = s.geo64, case.gamma
    rows = []

    def column(i):
        k = int(np.argmax(W[:, i, 1]))
        edge = W[k if mach > 1 else -1, i] if mach <= 1 else W[int(np.argmin(np.abs(geo["cy"][:, i] - 0.05))), i]
        rho, u, p = float(edge[0]), float(edge[1]), float(edge[3])
        return rho, u, case.mu0 * (p / rho) ** case.mu_exponent, u / math.sqrt(g * p / rho)
    for want in stations:
        i = int(np.argmin(np.abs(geo["cx"][0] - want)))
        x = float(geo["cx"][0, i])
        rho, u, mu, me = column(i)
        rows.append({"x": x, "re_x": rho * u * x / mu, "ours": float(tau[i] / (0.5 * rho * u * u)), "van_driest_2": van_driest_2(rho * u * x / mu, me, g, case.mu_exponent), "mach": me})
    i = int(np.argmin(np.abs(geo["cx"][0] - at)))
    w = W[:, i]
    cp, r = g / (g - 1), case.prandtl ** (1 / 3)
    tw = float(w[0, 3] / w[0, 0] + r * w[0, 1] ** 2 / (2 * cp))
    rw, c = float(w[0, 3] / tw), math.sqrt(2 * cp * tw / r)
    ut = math.sqrt(tau[i] / rw)
    yp = geo["cy"][:, i] * rw * ut / (case.mu0 * tw ** case.mu_exponent)
    up = c * np.arcsin(np.minimum(w[:, 1] / c, 1)) / ut
    rho, u, mu, _ = column(i)
    layer = geo["cy"][int(np.argmax(w[:, 1] > 0.99 * u)), i]
    inside = (yp >= 30) & (geo["cy"][:, i] <= 0.15 * layer) & (np.arange(len(yp)) > 0)
    law = np.log(yp[inside]) / T.KAPPA + T.B_LOG
    return {"mach": mach, "reynolds": reynolds, "cells": case.mesh.cells, "cf": rows, "first_y_plus": float(yp[0]), "y_plus": yp[inside].tolist(), "u_plus": up[inside].tolist(), "law": law.tolist(),
            "law_worst_rel": float(np.abs(up[inside] / law - 1).max()) if inside.any() else None, "law_points": int(inside.sum()), "layer": float(layer)}


def blasius() -> tuple[np.ndarray, np.ndarray]:
    """(eta, u over the outer speed) of Blasius' equation 2 f''' + f f'' = 0 with eta = y sqrt(U / nu x)."""
    n, h = 4000, 12 / 4000
    y = np.array([0.0, 0.0, 0.332057336215196])
    out = [0.0]

    def d(q):
        return np.array([q[1], q[2], -0.5 * q[0] * q[2]])
    for _ in range(n):
        a = d(y)
        b = d(y + 0.5 * h * a)
        c = d(y + 0.5 * h * b)
        e = d(y + h * c)
        y = y + h / 6 * (a + 2 * b + 2 * c + e)
        out.append(y[1])
    return np.linspace(0, 12, n + 1), np.array(out)


def pipe(mach: float = 0.12, reynolds: float = 60.0, cells: tuple[int, int] = (80, 20), g: float = 1.4) -> F.Case:
    """Round pipe of radius 1, 16 long: the flow has its final profile long before the end. Reynolds number with the diameter."""
    ni, nj = cells
    x, y = _grid(np.linspace(0, 16, ni + 1), np.linspace(0, 1, nj + 1))
    mu = 2 * mach / reynolds
    drop = 8 * mu * mach * 16
    yc = (np.arange(nj)[:, None] + 0.5) / nj
    W = np.stack(np.broadcast_arrays(np.ones((nj, ni)), 2 * mach * (1 - yc * yc), 0.0, 1 / g), axis=-1)
    p0 = 1 / g + drop + 0.5 * mach * mach * 2
    return block(x, y, [(F.TOTAL, (p0, p0 * g, 1, 0)), (F.BACKPRESS, (1 / g,)), (F.SLIP, ()), (F.WALL, ())], g, W, "pipe", axi=True, mu0=mu * g ** 0.7, mu_exponent=0.7, prandtl=0.72)


def measure_pipe(case: F.Case, W: np.ndarray, FJ_friction: np.ndarray, at: float = 12.0) -> dict:
    geo = M.geometry(case.mesh)
    i = int(np.argmin(np.abs(geo["cx"][0] - at)))
    w, area, r = W[:, i], geo["SI"][:, i], geo["cy"][:, i]
    mean = float((w[:, 1] * area).sum() / area.sum())
    T = w[:, 3] / w[:, 0]
    mu = case.mu0 * float(T[-1]) ** case.mu_exponent
    tau = abs(FJ_friction[-1, i, 1]) / geo["SJ"][-1, i]
    return {"profile_error": float(np.abs(w[:, 1] / mean - 2 * (1 - r * r)).max() / 2), "wall_shear_error": float(tau / (4 * mu * mean) - 1), "mach": mean / math.sqrt(case.gamma * float(T.mean())), "reynolds": float(w[:, 0].mean() * mean * 2 / mu)}

