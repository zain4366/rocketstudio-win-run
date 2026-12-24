"""Golden-harness runners of the nozzle cases V-NOZ-01..03 (QA-01)."""

from __future__ import annotations

import math
from typing import Any

from ..core.golden import Case
from . import contour, flow

RT = 0.01


def _ref(rows: list[tuple[str, float, float]], note: str = "") -> dict[str, Any]:
    worst = max(rows, key=lambda r: r[1] / r[2])
    bad = [f"{n}: {e:.3%} > {t:.2%}" for n, e, t in rows if not e <= t]
    return {"status": "fail" if bad else "pass", "compared": len(rows), "worst_ratio": worst[1] / worst[2],
            "summary": "; ".join(bad[:3]) if bad else f"{len(rows)} values, worst {worst[0]} {worst[1]:.3%} of {worst[2]:.2%} allowed{note}"}


def run_isentropic(case: Case, ctx: dict) -> dict:
    g, tol = float(case.data["gamma"]), float(case.data["tolerance"]["rel"])
    rows, vals = [], {}
    for r in case.data["rows"]:
        m = float(r["mach"])
        ours = flow.area_ratio(m, g) if r["quantity"] == "area" else flow.pressure_ratio(m, g)
        rows.append((f"{r['quantity']} at M {m:g}", abs(ours - r["printed"]) / r["printed"], tol))
        vals[f"{r['quantity']}_M{m:g}"] = ours
        if r["quantity"] == "area":
            rows.append((f"inverse at M {m:g}", abs(flow.mach_from_area(ours, g) - m) / m, float(case.data["tolerance"]["inverse_rel"])))
    return {"points": [{"key": f"gamma {g:g}", "values": vals}], "reference": _ref(rows)}


def rao_rows(rows_in, points: int = 600) -> list[dict]:
    out = []
    for r in rows_in:
        c = contour.build({"type": "bell", "throat_diameter_m": 2 * RT, "exit_diameter_m": 2 * RT * math.sqrt(float(r["eps"])),
                           "bell_fraction": float(r["fraction"]), "points": points})
        m = contour.measured_angles(c)
        out.append({"fraction": float(r["fraction"]), "eps": r["eps"], "length_over_rt": c.dims["length_m"] / RT,
                    "theta_n_deg": math.degrees(m["theta_n_rad"]), "theta_e_deg": math.degrees(m["theta_e_rad"]),
                    "lambda": c.divergence["factor"], "angles_measured_on": "contour", "joints": c.joints()})
    return out


def run_rao(case: Case, ctx: dict) -> dict:
    tol = float(case.data["tolerance"]["rel"])
    skip = {(n["fraction"], n["eps"], n["quantity"]) for n in case.data.get("not_counted", [])}
    rows, points = [], []
    for want, got in zip(case.data["rows"], rao_rows(case.data["rows"])):
        for q in ("length_over_rt", "theta_n_deg", "theta_e_deg"):
            if (want["fraction"], want["eps"], q) in skip:
                continue
            rows.append((f"{want['fraction']:.0%} eps {want['eps']} {q}", abs(got[q] - want[q]) / want[q], tol))
        points.append({"key": f"{want['fraction']:.0%} eps {want['eps']}", "values": {k: got[k] for k in ("length_over_rt", "theta_n_deg", "theta_e_deg")}})
    for eps, L in case.data["cone_length_over_rt"].items():
        ours = (math.sqrt(float(eps)) - 1.0) / math.tan(contour.REF_CONE)
        rows.append((f"15 deg cone eps {eps}", abs(ours - L) / L, tol))
    note = "".join(f"; not counted: {n['quantity']} {n['fraction']:.0%} eps {n['eps']} printed {n['printed']}" for n in case.data.get("not_counted", []))
    return {"points": points, "reference": _ref(rows, note)}


def run_altitude(case: Case, ctx: dict) -> dict:
    d = case.data
    tol = float(d["tolerance"]["rel"])
    alts = [float(p["altitude_m"]) for p in d["pressures"]]
    c = flow.altitude_curve(thrust_vac=float(d["thrust_vac_N"]), exit_area=float(d["exit_area_m2"]), mdot=float(d["mdot_kg_s"]), altitudes=alts)
    rows = []
    for p, pa, f, isp in zip(d["pressures"], c["pa_Pa"], c["thrust_N"], c["isp_s"]):
        rows.append((f"pressure at {p['altitude_m']} m", abs(pa - p["pa_Pa"]) / p["pa_Pa"], tol))
        want = d["thrust_vac_N"] - p["pa_Pa"] * d["exit_area_m2"]
        rows.append((f"thrust at {p['altitude_m']} m", abs(f - want) / want, tol))
        rows.append((f"Isp at {p['altitude_m']} m", abs(isp - f / (d["mdot_kg_s"] * flow.G0)) / isp, 1e-12))
    cone = contour.build({"type": "conical", "throat_diameter_m": 2 * RT, "exit_diameter_m": 6 * RT, "half_angle_rad": math.radians(15.0)})
    rows.append(("lambda 15 deg", abs(cone.divergence["factor"] - d["cone_lambda_15deg"]) / d["cone_lambda_15deg"], float(d["tolerance"]["lambda_rel"])))
    return {"points": [{"key": "curve", "values": {"pa_Pa": c["pa_Pa"], "thrust_N": c["thrust_N"], "isp_s": c["isp_s"],
                                                  "lambda_15deg": cone.divergence["factor"]}}], "reference": _ref(rows)}


def register_golden(register) -> None:
    register("nozzle_isentropic", run_isentropic)
    register("nozzle_rao_table", run_rao)
    register("nozzle_altitude", run_altitude)
