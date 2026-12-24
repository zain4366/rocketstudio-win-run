"""UX-N2, NOZ-04: quasi-one-dimensional isentropic flow along the nozzle axis (constant gamma)
and thrust and specific impulse against altitude.

The isentropic relations are the ones in rocketstudio.propellants.ideal (one implementation).
Ambient pressure is the U.S. Standard Atmosphere 1976 at geometric altitude, from
rocketstudio.flight.atmosphere (checked in T3). Thrust(h) = F_vac - p_a(h) A_e (Sutton and
Biblarz, eq. 2-14); it assumes the nozzle flows full, which the separation screening questions.
"""

from __future__ import annotations

import math
from typing import Sequence

from ..flight import atmosphere
from ..propellants import ideal
from ..propellants.ideal import G0, area_ratio, pressure_ratio

__all__ = ["area_ratio", "pressure_ratio", "mach_from_area", "axis_profile", "ambient_pressure", "altitude_curve", "G0"]


def mach_from_area(a: float, g: float, supersonic: bool = True) -> float:
    """Mach number for an area ratio A/A* >= 1 on the chosen branch."""
    a = float(a)
    if not a >= 1.0:
        raise ValueError("area ratio must be >= 1")
    if a == 1.0:
        return 1.0
    if supersonic:
        return ideal.mach_from_area_ratio(a, g)
    lo, hi = 1e-9, 1.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if area_ratio(mid, g) > a:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-15:
            break
    return 0.5 * (lo + hi)


def axis_profile(c, gamma: float) -> dict:
    """Area ratio, Mach number and static-to-chamber pressure at every wall point of a contour."""
    rt = float(c.r[c.divergent_from])
    out = {"x_m": [], "area_ratio": [], "mach": [], "p_over_pc": []}
    for i, (x, r) in enumerate(zip(c.x.tolist(), c.r.tolist())):
        a = max(1.0, (r / rt) ** 2)
        m = 1.0 if i == c.divergent_from else mach_from_area(a, gamma, supersonic=i > c.divergent_from)
        out["x_m"].append(x)
        out["area_ratio"].append(a)
        out["mach"].append(m)
        out["p_over_pc"].append(pressure_ratio(m, gamma))
    return out


def ambient_pressure(altitude_m: float) -> float:
    """Pa at geometric altitude above sea level (U.S. Standard Atmosphere 1976)."""
    return float(atmosphere.isa_geopotential(atmosphere.geopotential(float(altitude_m)))[1])


def altitude_curve(*, thrust_vac: float, exit_area: float, mdot: float | None, altitudes: Sequence[float]) -> dict:
    out = {"altitude_m": [float(h) for h in altitudes], "pa_Pa": [], "thrust_N": [], "isp_s": []}
    for h in out["altitude_m"]:
        pa = ambient_pressure(h)
        f = max(0.0, thrust_vac - pa * exit_area)
        out["pa_Pa"].append(pa)
        out["thrust_N"].append(f)
        out["isp_s"].append(f / (mdot * G0) if mdot and mdot > 0 else None)
    return out
