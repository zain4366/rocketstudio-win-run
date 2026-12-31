"""Runners of the optimiser's published cases (T30; PLAN 8.20).

  opt_problems   V-OPT-01: three constrained problems of Hock and Schittkowski, by both methods of rocketstudio.opt.optimise.search
  opt_best_of    V-OPT-02: the best mixture ratio of three propellant pairs against Rocketdyne's table in NASA SP-125, by the search and the
                 thermochemistry of OPT-03
"""

from __future__ import annotations

import math
from typing import Any, Callable

from .optimise import Goal, Limit, PointError, search

G0 = 9.80665


def _hs35(x):
    a, b, c = x
    return {"f": 9 - 8 * a - 6 * b - 4 * c + 2 * a * a + 2 * b * b + c * c + 2 * a * b + 2 * a * c, "g": a + b + 2 * c}, {"f": [-8 + 4 * a + 2 * b + 2 * c, -6 + 4 * b + 2 * a, -4 + 2 * c + 2 * a], "g": [1.0, 1.0, 2.0]}


def _hs43(x):
    a, b, c, d = x
    v = {"f": a * a + b * b + 2 * c * c + d * d - 5 * a - 5 * b - 21 * c + 7 * d, "g1": a * a + b * b + c * c + d * d + a - b + c - d, "g2": a * a + 2 * b * b + c * c + 2 * d * d - a - d, "g3": 2 * a * a + b * b + c * c + 2 * a - b - d}
    return v, {"f": [2 * a - 5, 2 * b - 5, 4 * c - 21, 2 * d + 7], "g1": [2 * a + 1, 2 * b - 1, 2 * c + 1, 2 * d - 1], "g2": [2 * a - 1, 4 * b, 2 * c, 4 * d - 1], "g3": [4 * a + 2, 2 * b - 1, 2 * c, -1.0]}


def _hs71(x):
    a, b, c, d = x
    return {"f": a * d * (a + b + c) + c, "g": a * b * c * d, "h": a * a + b * b + c * c + d * d}, {"f": [d * (2 * a + b + c), a * d, a * d + 1, a * (a + b + c)], "g": [b * c * d, a * c * d, a * b * d, a * b * c], "h": [2 * a, 2 * b, 2 * c, 2 * d]}


# the problems as Hock and Schittkowski state them; the ranges of the case file hold every variable's own bounds
PROBLEMS: dict[str, tuple[Callable, list[Limit]]] = {
    "HS35": (_hs35, [Limit("g", max=3.0)]),
    "HS43": (_hs43, [Limit("g1", max=8.0), Limit("g2", max=10.0), Limit("g3", max=5.0)]),
    "HS71": (_hs71, [Limit("g", min=25.0), Limit("h", min=40.0, max=40.0)]),
}


def solve_problem(p: dict, method: str) -> dict:
    both, limits = PROBLEMS[p["name"]]
    out = search(lambda x: both(x)[0], p["start"], p["min"], p["max"], Goal("f", "min"), limits, method, both, 2000, step_last=1e-6)
    b = out.best
    return {"optimum": float(b.values["f"]), "missed": b.missed, "points": out.flights}


def run_problems(case: Any, ctx: dict) -> dict:
    d, tol = case.data["data"], case.data["tolerance"]
    pts, bad, worst = [], [], (0.0, "")
    for p in d["problems"]:
        for method in ("gradient", "derivative_free"):
            o = solve_problem(p, method)
            e = abs(o["optimum"] - p["optimum"]) / max(abs(p["optimum"]), 1.0)
            pts.append({"key": f"{p['name']} {method}", "values": {"optimum": o["optimum"]}})
            name = f"{p['name']} {method.replace('_', ' ')}"
            if not (e <= tol[method] and o["missed"] <= 1e-4):
                bad.append(f"{name}: {o['optimum']:.7g} for {p['optimum']:.7g}, limits missed by {o['missed']:.1e}")
            worst = max(worst, (e / tol[method], f"{name} {e:.1e} of {tol[method]:g} allowed"))
    return {"points": pts, "golden_rtol": 1e-5, "reference": {"status": "fail" if bad else "pass", "compared": len(pts), "worst_ratio": worst[0], "summary": "; ".join(bad[:3]) if bad else f"{len(pts)} optima, worst {worst[1]}"}}


def best_of(fuel: str, pc: float, of: float, eps: float | None = None, pe: float | None = None) -> dict:
    """The mixture ratio of liquid oxygen with this fuel that gives the highest exhaust velocity: in vacuum at an area ratio, or at an ambient pressure equal to the exit pressure."""
    from ..propellants import sources
    from ..thermo.api import ThermoError
    props = {"fuel": [{"name": fuel, "fraction": 1.0, "T_K": {"H2(L)": 20.27, "CH4(L)": 111.643, "RP-1": 298.15}[fuel]}], "oxidizer": [{"name": "O2(L)", "fraction": 1.0, "T_K": 90.17}]}

    def fly(x):
        try:
            v = sources.evaluate(props, x[0], pc, eps=eps, pe_Pa=pe, ambient_p_Pa=pe or 0.0).values
        except (ThermoError, sources.SourceError) as exc:
            raise PointError(str(exc)) from None
        return {"v": G0 * (v["Isp_amb_s"] if pe else v["Isp_vac_s"])}
    out = search(fly, [of], [0.5 * of], [1.6 * of], Goal("v"))
    return {"of": out.best.x[0], "exhaust_velocity_m_s": out.best.values["v"]}


def run_best_of(case: Any, ctx: dict) -> dict:
    d, tol = case.data["data"], case.data["tolerance"]
    pts, bad, worst = [], [], (0.0, "")
    for r in d["rows"]:
        name = f"{r['fuel']} " + ("vacuum" if r.get("eps") else "1 atm")
        o = best_of(r["fuel"], d["pc_Pa"], 0.8 * r["of"], r.get("eps"), r.get("pe_Pa"))
        pts.append({"key": name, "values": o})
        for k, t in (("of", tol["of"]), ("exhaust_velocity_m_s", tol["exhaust_velocity"])):
            e = abs(o[k] / r[k] - 1.0) if math.isfinite(o[k]) else math.inf
            if not e <= t:
                bad.append(f"{name} {k}: {o[k]:.5g} for {r[k]:.5g}")
            worst = max(worst, (e / t, f"{name} {k} {e:.3%} of {t:.1%} allowed"))
    return {"points": pts, "golden_rtol": 1e-3, "reference": {"status": "fail" if bad else "pass", "compared": 2 * len(pts), "worst_ratio": worst[0], "summary": "; ".join(bad[:3]) if bad else f"{2 * len(pts)} values, worst {worst[1]}"}}


def register_golden(register: Callable) -> None:
    register("opt_problems", run_problems)
    register("opt_best_of", run_best_of)
