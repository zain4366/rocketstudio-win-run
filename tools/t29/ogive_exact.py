"""Pressure drag of a pointed nose in a supersonic stream by a method of its own: the steady equations marched along the nose between the body and the shock, the shock fitted (MacCormack's scheme, second
order in both directions). It shares nothing with the app's flow solver but the formulas of NACA Report 1135, needs no far boundary, and takes seconds. Used to see how far McCoy's fit and the app's flow are
from the answer of the equations (results/T29/failure_reports.md).

`python tools/t29/ogive_exact.py` prints a cone against Taylor and Maccoll and the five ogives of verify_T29 S5 at two resolutions. Lengths in body radii, density and speed of sound ahead are 1."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from rocketstudio.cfd_host import known_flows as K  # noqa: E402
from rocketstudio.cfd_host.gas import static  # noqa: E402

G = 1.4


def nose(shape: str, length: float):
    """(radius, slope) of a cone or a tangent ogive as functions of x."""
    if shape == "cone":
        return (lambda x: x / length), (lambda x: 1 / length)
    arc = 0.5 * (1 + length * length)
    return (lambda x: math.sqrt(arc * arc - (length - x) ** 2) + 1 - arc), (lambda x: (length - x) / math.sqrt(arc * arc - (length - x) ** 2))


def behind(mach: float, angle: float) -> tuple[float, float, float, float]:
    """(rho, u, v, p) behind an oblique shock."""
    mn2 = (mach * math.sin(angle)) ** 2
    r, p = (G + 1) * mn2 / ((G - 1) * mn2 + 2), (1 + 2 * G / (G + 1) * (mn2 - 1)) / G
    along, across = mach * math.cos(angle), mach * math.sin(angle) / r
    return r, along * math.cos(angle) + across * math.sin(angle), along * math.sin(angle) - across * math.cos(angle), p


def flux(rho, u, v, p):
    return np.array([rho * u, rho * u * u + p, rho * u * v])


def state(E, H: float):
    """Back from the flux along x; the total enthalpy H is the same everywhere."""
    v, k = E[2] / E[0], G / (G - 1)
    a, b, c = 0.5 - k, k * E[1] / E[0], 0.5 * v * v - H
    u = (-b - np.sqrt(b * b - 4 * a * c)) / (2 * a)
    return E[0] / u, u, v, E[1] - E[0] * u


def conical(mach: float, beta: float, x: float, r: np.ndarray, H: float):
    """The flow of the cone that touches the tip, at a station x close to it: (rho, u, v, p) at the radii r, and the entropy."""
    rho, u, v, p = behind(mach, beta)
    y = np.array([u * math.cos(beta) + v * math.sin(beta), -u * math.sin(beta) + v * math.cos(beta)])
    entropy, n = p / rho ** G, 2000
    h, t, ts, ys = -(beta - math.atan(r[0] / x)) / n, beta, [beta], [y]

    def slope(t, y):
        a2 = 0.5 * (G - 1) * (2 * H - y[0] ** 2 - y[1] ** 2)
        return np.array([y[1], (y[1] ** 2 * y[0] - a2 * (2 * y[0] + y[1] / math.tan(t))) / (a2 - y[1] ** 2)])
    for _ in range(n):
        k1 = slope(t, y)
        k2 = slope(t + h / 2, y + h / 2 * k1)
        k3 = slope(t + h / 2, y + h / 2 * k2)
        k4 = slope(t + h, y + h * k3)
        y, t = y + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4), t + h
        ts.append(t)
        ys.append(y)
    ts, ys, a = np.array(ts)[::-1], np.array(ys)[::-1], np.arctan(r / x)
    vr, vt = np.interp(a, ts, ys[:, 0]), np.interp(a, ts, ys[:, 1])
    u, v = vr * np.cos(a) - vt * np.sin(a), vr * np.sin(a) + vt * np.cos(a)
    a2 = 0.5 * (G - 1) * (2 * H - u * u - v * v)
    rho = (a2 / (G * entropy)) ** (1 / (G - 1))
    return (rho, u, v, rho * a2 / G), entropy


def drag(calibres: float, mach: float, shape: str = "ogive", n: int = 120, cfl: float = 0.7) -> float:
    """Pressure drag coefficient on the area of the cylinder behind the nose; n points between body and shock."""
    end = 2 * calibres
    radius, slope = nose(shape, end)
    beta = math.radians(K.cone_exact(mach, math.degrees(math.atan(slope(0.0))), G)[1])
    H = 1 / (G - 1) + 0.5 * mach * mach
    x = 1e-3 * end
    b, s, turn, eta = radius(x), x * math.tan(beta), math.tan(beta), np.linspace(0, 1, n + 1)
    (rho, u, v, p), entropy = conical(mach, beta, x, b + eta * (s - b), H)
    force = math.pi * (p[0] - 1 / G) * b * b

    def step(E, F, S, x, b, s, turn, forward: bool):
        """dE/dx on the lines eta = const; differences towards the shock or towards the body."""
        d, dE, dF = s - b, np.empty_like(E), np.empty_like(E)
        at, edge, near = (np.s_[:, :-1], -1, -2) if forward else (np.s_[:, 1:], 0, 1)
        dE[at], dF[at] = (E[:, 1:] - E[:, :-1]) * n, (F[:, 1:] - F[:, :-1]) * n
        dE[:, edge], dF[:, edge] = dE[:, near], dF[:, near]
        return (slope(x) + eta * (turn - slope(x))) / d * dE - dF / d - S / (b + eta * d)

    def parts(rho, u, v, p):
        return flux(rho, u, v, p), np.array([rho * v, rho * u * v, rho * v * v + p]), np.array([rho * v, rho * u * v, rho * v * v])

    def edges(W, x):
        """The body turned to its slope by a simple wave on the entropy of the tip's shock; the shock's angle from the pressure behind it."""
        rho, u, v, p = (w.copy() for w in W)
        wall = math.atan(slope(min(x, end)))
        m = math.sqrt((u[0] ** 2 + v[0] ** 2) * rho[0] / (G * p[0]))
        m2 = float(K.mach_of_angle(float(K.prandtl_meyer(m, G)) + math.atan2(v[0], u[0]) - wall, G))
        p0 = p[0] / static(m, G)[0] * static(m2, G)[0]
        r0 = (p0 / entropy) ** (1 / G)
        q = math.sqrt(2 * (H - G / (G - 1) * p0 / r0))
        rho[0], u[0], v[0], p[0] = r0, q * math.cos(wall), q * math.sin(wall), p0
        angle = math.asin(min(1.0, math.sqrt(max(1 + (G + 1) / (2 * G) * (p[-1] * G - 1), 1 + 1e-9)) / mach))
        rho[-1], u[-1], v[-1], p[-1] = behind(mach, angle)
        return (rho, u, v, p), math.tan(angle)
    while x < end - 1e-12:
        wave, way = np.arcsin(1 / np.sqrt((u * u + v * v) * rho / (G * p))), np.arctan2(v, u)
        line = slope(x) + eta * (turn - slope(x))
        fastest = np.maximum(np.abs(np.tan(way + wave) - line), np.abs(np.tan(way - wave) - line)).max()
        dx = min(cfl * (s - b) / n / fastest, end - x, 0.02 * end)
        E, F, S = parts(rho, u, v, p)
        guess = E + dx * step(E, F, S, x, b, s, turn, True)
        x2 = x + dx
        b2 = radius(min(x2, end))
        W, turn2 = edges(state(guess, H), x2)
        _, F2, S2 = parts(*W)
        new = 0.5 * (E + guess + dx * step(parts(*W)[0], F2, S2, x2, b2, s + dx * turn, turn2, False))
        s += 0.5 * dx * (turn + turn2)
        before = p[0]
        (rho, u, v, p), turn = edges(state(new, H), x2)
        force += math.pi * (0.5 * (before + p[0]) - 1 / G) * (b2 * b2 - b * b)
        x, b = x2, b2
    return force / (0.5 * mach * mach * math.pi)


if __name__ == "__main__":
    from verify_T29 import OGIVES, head_drag, taylor_maccoll
    for cal, m in ((3.0, 2.0), (2.8356, 3.0)):
        exact = (taylor_maccoll(m, math.degrees(math.atan(0.5 / cal)), G)[0] - 1) / (0.5 * G * m * m)
        print(f"cone of {cal:g} calibres, Mach {m:g}: {drag(cal, m, 'cone', 80):.5f}, Taylor and Maccoll {exact:.5f}")
    for cal, m in OGIVES:
        a, b, fit = drag(cal, m, n=60), drag(cal, m), head_drag(cal, m)
        print(f"ogive of {cal:g} calibres, Mach {m:g}: {a:.5f} with 60 points, {b:.5f} with 120; McCoy {fit:.5f}, the exact answer is {100 * (b / fit - 1):+.1f} % from it")
