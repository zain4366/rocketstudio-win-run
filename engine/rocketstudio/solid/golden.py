"""QA-01 runners for the solid motor validation cases (V-SOL-*), used by `rocketstudio golden run`.

  solid_kn_analytic   V-SOL-01: burning area of BATES and rod-and-tube grains through the
                      fast-marching map against the closed form (PLAN 8.4: <= 0.5 %)
  solid_hand_calc     V-SOL-02: the three published hand calculations of R. Nakka (checks.py)
  solid_impulse       V-SOL-03: vacuum impulse = c* x Cf,vac x propellant mass (<= 0.5 %)
  solid_throat_erosion  V-SOL-12 (T21): throat erosion, zero / constant rate / TST-08 inversion (runner in erosion.py)
Golden values are taken only from results that do not depend on the fast-marching backend or
on the ODE integrator (closed-form geometry, classic quasi-steady march), so the stored numbers
are the same with scikit-fmm or without it; the map and the transient runs are checked against
their references with the case tolerance.
"""

from __future__ import annotations

from typing import Any

from ..core.golden import Case
from . import checks


def _ref(rows: list[tuple[str, float, float]]) -> dict[str, Any]:
    """rows: (name, relative error, tolerance)."""
    worst = max(rows, key=lambda r: r[1] / r[2])
    bad = [f"{n}: {e:.3%} > {t:.2%}" for n, e, t in rows if not e <= t]
    return {"status": "fail" if bad else "pass", "compared": len(rows), "worst_ratio": worst[1] / worst[2],
            "summary": "; ".join(bad[:3]) if bad else f"{len(rows)} values, worst {worst[0]} {worst[1]:.3%} of {worst[2]:.2%} allowed"}


def run_kn(case: Case, ctx: dict) -> dict:
    d = case.data
    rows, points = [], []
    for g in d["grains"]:
        r = checks.kn_vs_analytic(g["segment"], map_size=int(d["map_size"]))
        rows.append((g["name"], r["max_rel"], float(d["tolerance"]["burning_area_rel"])))
        idx = range(0, len(r["web"]), max(1, len(r["web"]) // 8))
        points.append({"key": g["name"], "values": {"web_m": [r["web"][i] for i in idx],
                                                    "burning_area_analytic_m2": [r["area_analytic"][i] for i in idx]}})
    return {"points": points, "reference": _ref(rows)}


def run_hand(case: Case, ctx: dict) -> dict:
    tol = float(case.data["tolerance"]["rel"])
    rows, points = [], []
    want = {e["id"]: e for e in case.data["examples"]}
    for e in checks.hand_calculations():
        pub = {r["quantity"]: r["published"] for r in want[e["id"]]["rows"]}
        vals = {}
        for r in e["rows"]:
            if r["quantity"] not in pub:
                continue
            rows.append((f"{e['id']} {r['quantity']}", abs(r["ours"] - pub[r["quantity"]]) / abs(pub[r["quantity"]]), tol))
            vals[r["quantity"]] = r["ours"]
        points.append({"key": e["id"], "values": vals})
    n_pub = sum(len(e["rows"]) for e in case.data["examples"])
    ref = _ref(rows)
    if len(rows) != n_pub:
        ref = {"status": "fail", "summary": f"{len(rows)} of {n_pub} published values compared", "compared": len(rows), "worst_ratio": 99.0}
    return {"points": points, "reference": ref}


def run_impulse(case: Case, ctx: dict) -> dict:
    tol = float(case.data["tolerance"]["rel"])
    motors = checks.demo_motors()
    rows, points = [], []
    for name in case.data["motors"]:
        for transients in (False, True):
            r = checks.impulse_row(name, motors[name], transients)
            rows.append((f"{name} transients {'on' if transients else 'off'}", r["rel"], tol))
            if not transients:
                points.append({"key": name, "values": {k: r[k] for k in ("it_vac_Ns", "cstar_m_s", "cf_vac", "m_prop_geometry_kg")}})
    return {"points": points, "reference": _ref(rows)}


def register_golden(register) -> None:
    register("solid_kn_analytic", run_kn)
    register("solid_hand_calc", run_hand)
    register("solid_impulse", run_impulse)
    from .erosion import golden_run as run_erosion                # T21 (SOL-12, TST-08)
    register("solid_throat_erosion", run_erosion)
