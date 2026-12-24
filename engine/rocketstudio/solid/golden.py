"""QA-01 runners for the solid motor validation cases (V-SOL-*), used by `rocketstudio golden run`.

  solid_kn_analytic   V-SOL-01: burning area of BATES and rod-and-tube grains through the
                      fast-marching map against the closed form (PLAN 8.4: <= 0.5 %)
  solid_hand_calc     V-SOL-02: the three published hand calculations of R. Nakka (checks.py)
  solid_impulse       V-SOL-03: vacuum impulse = c* x Cf,vac x propellant mass (<= 0.5 %)
  solid_throat_erosion  V-SOL-12 (T21): throat erosion, zero / constant rate / TST-08 inversion (runner in erosion.py)
  solid_segment_stack   V-SOL-14 (T21a): segments of different propellants against the segment-sum solution of
                      tools/t21a/segment_sum.py (<= 0.5 %)
  solid_core_mach     V-SOL-15 (T21a): core Mach number against hand calculations and the pairs printed with
                      the guidance limits (<= 0.1 %)
Golden values are taken only from results that do not depend on the fast-marching backend or
on the ODE integrator (closed-form geometry, classic quasi-steady march), so the stored numbers
are the same with scikit-fmm or without it; the map and the transient runs are checked against
their references with the case tolerance.
"""

from __future__ import annotations

import math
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


def run_stack(case: Case, ctx: dict) -> dict:
    from . import module
    tol = float(case.data["tolerance"]["rel"])
    rows, points = [], []
    for m in case.data["motors"]:
        v = module.solve(module.SolidInputs.model_validate(m["inputs"]), {}, dict(case.data["settings"]), None).values
        n, want = v["nominal"], m["expected"]
        got = {k: n[k] for k in ("pc_max_Pa", "total_impulse_vac_Ns", "burn_time_s")}
        rows += [(f"{m['name']} {k}", abs(got[k] / want[k] - 1.0), tol) for k in got]
        ends = [r["t_burnout_s"] for r in v["by_segment"]["segments"]]
        rows += [(f"{m['name']} burnout of segment {i + 1}", math.inf if a is None else abs(a / b - 1.0), tol) for i, (a, b) in enumerate(zip(ends, want["burnout_s"], strict=True))]
        points.append({"key": m["name"], "values": dict(got, burnout_s=ends, impulse_fraction=[r["impulse_fraction"] for r in v["by_segment"]["segments"]])})
    return {"points": points, "reference": _ref(rows)}


def run_core_mach(case: Case, ctx: dict) -> dict:
    from . import bore, module
    d, tol = case.data, float(case.data["tolerance"]["mach_rel"])
    rows, points = [], []
    for h in d["hand"]:
        got = float(bore.core_mach(h["area_ratio"], h["gamma"]))
        rows.append((f"Mach {h['mach']} at gamma {h['gamma']}", abs(got / h["mach"] - 1.0), tol))
        points.append({"key": f"hand gamma {h['gamma']} Mach {h['mach']}", "values": {"mach": got}})
    half = 0.5 * 10.0 ** -int(d["tolerance"]["printed_digits"])
    for h in d["printed"]:
        rows.append((f"printed area ratio at Mach {h['mach']}", abs(float(bore.area_ratio(h["mach"], h["gamma"])) - h["area_ratio"]) / h["area_ratio"], half / h["area_ratio"]))
    m = d["motor"]
    seg = {"shape": "bates", "outer_diameter_m": 0.05, "length_m": 0.085, "core_diameter_m": m["core_diameter_m"]}
    src = "V-SOL-15: made-up performance values"
    v = module.solve(module.SolidInputs.model_validate({
        "propellant": {"density_kg_m3": 1840.0, "reference": {"Tc_K": 1600.0, "M_kg_mol": 0.04, "gamma": m["gamma"], "source": src},
                       "burn_rate": {"ranges": [{"p_min_Pa": 0.0, "p_max_Pa": 5e7, "a_m_s_Pa_n": 3e-5, "n": 0.35}], "source": src}},
        "segments": [seg] * 3, "nozzle": {"throat_diameter_m": m["throat_diameter_m"], "exit_diameter_m": 0.024}}), {}, {"transients": False}, None).values
    first = [r["core"]["mach_at_ignition"] for r in v["by_segment"]["segments"]]
    rows += [(f"segment {k + 1} of the motor", abs(float(bore.area_ratio(M, m["gamma"])) / a - 1.0), tol) for k, (M, a) in enumerate(zip(first, m["area_ratios"], strict=True))]
    points.append({"key": "three BATES segments", "values": {"mach_at_ignition": first}})
    return {"points": points, "reference": _ref(rows)}


def register_golden(register) -> None:
    register("solid_segment_stack", run_stack)                    # T21a (SOL-14)
    register("solid_core_mach", run_core_mach)                    # T21a (SOL-15)
    register("solid_kn_analytic", run_kn)
    register("solid_hand_calc", run_hand)
    register("solid_impulse", run_impulse)
    from .erosion import golden_run as run_erosion                # T21 (SOL-12, TST-08)
    register("solid_throat_erosion", run_erosion)
