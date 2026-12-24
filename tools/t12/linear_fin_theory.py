"""Independent references for V-AERO-05: a thin flat fin's lift slope at supersonic speed (dev-only, nothing in the app uses it).

`fin_slope`     linear supersonic theory of one fin on a reflection plane (two fins joined at their roots, no body). The potential
                obeys beta^2 phi_xx = phi_yy + phi_zz, a wave equation in the stream direction, marched here by the leapfrog scheme.
                On the fin phi_z = -1 (unit angle of attack), beside and ahead of it phi = 0, in the wake phi keeps its trailing-edge
                value. The slope is 4 / A times the integral of phi along the trailing edge.
`shock_expansion`  the exact flat plate in two dimensions: oblique shock on the lower side, Prandtl-Meyer expansion on the upper side
                (NACA Report 1135), normal force / alpha.

It shares no formula with rocketstudio.aero.barrowman. Run it to print the values beside the closed forms.
"""

from __future__ import annotations

import math

import numpy as np

GAMMA = 1.4


def fin_slope(root_chord: float, tip_chord: float, span: float, sweep: float, mach: float, n: int = 160) -> float:
    """Normal force slope per radian on the fin's own area, by linear theory. The marching is first order in the cell size (the fin's
    edges fall between cells), so two runs with n and 2 n cells along the span are extrapolated to none."""
    return 2.0 * _march(root_chord, tip_chord, span, sweep, mach, 2 * n) - _march(root_chord, tip_chord, span, sweep, mach, n)


def _march(root_chord: float, tip_chord: float, span: float, sweep: float, mach: float, n: int) -> float:
    b = math.sqrt(mach * mach - 1.0)
    h = span / n
    x0, x1 = min(0.0, sweep), max(root_chord, sweep + tip_chord)
    reach = (x1 - x0) / b                                   # what a disturbance travels sideways in the fin's length
    pad = int(math.ceil(reach / 2.0 / h)) + 3               # far enough that no wave comes back from the outer edges
    ny, nz = n + pad, pad
    y = (np.arange(ny) + 0.5) * h
    on = y < span
    ys = np.minimum(y, span)
    le = sweep * ys / span
    te = le + root_chord + (tip_chord - root_chord) * ys / span
    steps = int(math.ceil(reach / (0.7 * h)))
    d = reach / steps
    c2 = (d / h) ** 2
    phi, old = np.zeros((ny, nz)), np.zeros((ny, nz))
    for k in range(steps + 1):
        x = x0 + k * d * b
        wing, wake = on & (x >= le) & (x <= te), on & (x > te)
        g = np.zeros((ny + 2, nz + 2))
        g[1:-1, 1:-1] = phi
        g[0, 1:-1] = phi[0]                                 # the reflection plane at the root
        g[1:-1, 0] = phi[:, 1] + 2.0 * h                    # unit downwash on the fin
        new = 2.0 * phi - old + c2 * (g[2:, 1:-1] + g[:-2, 1:-1] + g[1:-1, 2:] + g[1:-1, :-2] - 4.0 * phi)
        new[:, 0] = np.where(wing, new[:, 0], np.where(wake, phi[:, 0], 0.0))
        old, phi = phi, new
    area = float(np.sum((te - le)[on]) * h)
    return 4.0 * float(np.sum(phi[on, 0]) * h) / area


def _prandtl_meyer(m: float) -> float:
    b, r = math.sqrt(m * m - 1.0), math.sqrt((GAMMA + 1) / (GAMMA - 1))
    return r * math.atan(b / r) - math.atan(b)


def _bisect(f, a: float, b: float) -> float:
    fa = f(a)
    for _ in range(200):
        m = 0.5 * (a + b)
        fm = f(m)
        if (fm > 0) == (fa > 0):
            a, fa = m, fm
        else:
            b = m
    return 0.5 * (a + b)


def shock_expansion(mach: float, alpha: float) -> float:
    """Normal force / alpha (per radian) of a flat plate in two dimensions, exact for an attached shock."""
    q = GAMMA * mach * mach / 2.0
    m2 = _bisect(lambda m: _prandtl_meyer(m) - _prandtl_meyer(mach) - alpha, mach, 50.0)
    k = (GAMMA - 1) / 2.0
    upper = (((1 + k * mach * mach) / (1 + k * m2 * m2)) ** (GAMMA / (GAMMA - 1)) - 1.0) / q

    def turn(s):
        n2 = (mach * math.sin(s)) ** 2
        return math.atan(2.0 / math.tan(s) * (n2 - 1.0) / (mach * mach * (GAMMA + math.cos(2 * s)) + 2.0)) - alpha
    mu = math.asin(1.0 / mach)
    grid = [mu + (math.pi / 2 - mu) * i / 2000.0 for i in range(2001)]
    i = next((i for i in range(2000) if turn(grid[i]) < 0.0 <= turn(grid[i + 1])), None)      # the weak shock is the first root
    if i is None:
        raise ValueError(f"the shock is detached at Mach {mach}, {math.degrees(alpha):.1f} deg")
    s = _bisect(turn, grid[i], grid[i + 1])
    lower = 2.0 * GAMMA / (GAMMA + 1) * ((mach * math.sin(s)) ** 2 - 1.0) / q
    return (lower - upper) / alpha


if __name__ == "__main__":
    for M in (1.5, 2.0, 3.0):
        b = math.sqrt(M * M - 1.0)
        for ar in (2.0, 3.0, 4.0):
            print(f"Mach {M}: rectangular, aspect ratio {ar}: {fin_slope(1.0, 1.0, ar / 2, 0.0, M):.4f} per rad, "
                  f"closed form {4 / b * (1 - 1 / (2 * ar * b)):.4f}")
        print(f"Mach {M}: triangular, 45 deg: {fin_slope(1.0, 0.0, 1.0, 1.0, M):.4f}, closed form {4 / b:.4f}")
        print(f"Mach {M}: flat plate at 5 deg: {shock_expansion(M, math.radians(5)):.4f}, linear {4 / b:.4f}")
    print(f"NACA RM A8E05 wing U-2, Mach 1.53: {math.radians(fin_slope(2.0, 1.0, 3.0, 0.5, 1.53)):.4f} per degree; "
          "printed theory 0.0562, measured 0.0560")
