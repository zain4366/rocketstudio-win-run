"""NOZ-01: wall angles of the parabolic bell approximation from the published table
(data/nozzle/rao_angles.json: Sutton and Biblarz, Table 3-4)."""

from __future__ import annotations

import json
import math
from functools import lru_cache

from ..core.appinfo import data_dir


@lru_cache(maxsize=2)
def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def table() -> dict:
    return _load(str(data_dir() / "nozzle" / "rao_angles.json"))


def angles(eps: float, fraction: float) -> dict:
    """theta_n, theta_e (rad) and the correction factor for an area ratio and a length fraction.
    Inside the tabulated range: bilinear in ln(eps) and fraction. Outside: the nearest tabulated
    value, inside = False and no correction factor."""
    t = table()
    es, fs = [float(e) for e in t["area_ratios"]], [float(f) for f in t["length_fractions"]]
    node = {(float(r["fraction"]), float(r["eps"])): r for r in t["rows"]}
    tol = 1e-9                                           # float noise of a computed area ratio only
    inside = es[0] * (1 - tol) <= eps <= es[-1] * (1 + tol) and fs[0] - tol <= fraction <= fs[-1] + tol
    e = min(max(float(eps), es[0]), es[-1])
    f = min(max(float(fraction), fs[0]), fs[-1])
    i = max(k for k in range(len(es) - 1) if es[k] <= e)
    j = max(k for k in range(len(fs) - 1) if fs[k] <= f)
    u = (math.log(e) - math.log(es[i])) / (math.log(es[i + 1]) - math.log(es[i]))
    v = (f - fs[j]) / (fs[j + 1] - fs[j])

    def val(key: str) -> float:
        a, b = node[(fs[j], es[i])][key], node[(fs[j], es[i + 1])][key]
        c, d = node[(fs[j + 1], es[i])][key], node[(fs[j + 1], es[i + 1])][key]
        return (1 - v) * ((1 - u) * a + u * b) + v * ((1 - u) * c + u * d)

    on_node = inside and min(u, 1 - u) < 1e-9 and min(abs(v), abs(1 - v)) < 1e-9
    how = "table value" if on_node else "interpolated" if inside else (
        f"nearest tabulated value (area ratio {e:g}, {f:.0%} length); the table covers area ratios {es[0]:g} to {es[-1]:g} "
        f"and {fs[0]:.0%} to {fs[-1]:.0%} length")
    return {"theta_n_rad": math.radians(val("theta_n_deg")), "theta_e_rad": math.radians(val("theta_e_deg")),
            "lambda": val("lambda") if inside else None, "inside": inside, "how": how, "source": t["source"],
            "verified": bool(t.get("verified")), "note": t.get("note", "")}
