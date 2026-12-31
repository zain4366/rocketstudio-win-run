"""QA-01 runners for the flow solver's validation cases (V-CFD-*), with the 64-bit solver of this folder. tools/run_T28.py and tools/run_T29.py put the same flows through the graphics card's kernels.

  cfd_sod           V-CFD-01  shock tube
  cfd_wedge         V-CFD-02  oblique shock
  cfd_couette       V-CFD-03  friction and heat between two plates
  cfd_normal_shock  V-CFD-04  normal shock in a duct
  cfd_quasi_1d      V-CFD-05  duct with a throat against one-dimensional flow
  cfd_corner        V-CFD-06  expansion round a corner (T29)
  cfd_cone          V-CFD-07  cone on a cylinder in a supersonic stream (T29)
  cfd_culick        V-CFD-08  gas from the wall of a long round port (T29)
  cfd_ogive         V-CFD-09  drag of an ogive nose on a cylinder (T29)
"""

from __future__ import annotations

import math
from typing import Any, Callable

from . import flow as F
from . import known, known_flows
from .gas import mach_of_area

ITERATIONS = {"wedge": 900, "couette": 4000, "normal_shock": 7000, "nozzle_q1d": 4000, "corner": 1200, "cone": 1000, "culick": 8000, "ogive": 1000}


def settled(case: F.Case):
    """(rho, u, v, p of every cell, fluxes through the i faces) at the end of the transient, or after a fixed number of iterations."""
    s = F.Solver(case)
    while not s.done if case.unsteady else s.iterations < ITERATIONS[case.name]:
        s.step()
    return F.primitive(s.U, case.gamma), s.residual(s.U)[1]


def _judge(points: list[dict], rows: list[tuple[str, float, float]]) -> dict[str, Any]:
    """rows: (name, how far off, how far it may be off)."""
    ratio, name = max((abs(off) / tol if math.isfinite(off) else math.inf, n) for n, off, tol in rows)
    return {"points": points, "reference": {"status": "pass" if ratio <= 1 else "fail", "worst_ratio": ratio, "summary": f"{len(rows)} values, worst {name} at {ratio:.2f} of its tolerance"}}


def run_sod(case, ctx) -> dict:
    d, t = case.data["data"], case.data["tolerance"]
    W, _ = settled(known.sod(d))
    m = known.measure_sod(d, W)
    exact = known.sod_exact(d, 0.0)
    values = {"shock_x": exact["shock"] + m["shock_error_cells"] / d["cells"], "contact_x": exact["contact"] + m["contact_error_cells"] / d["cells"], "density_mid": float(W[0, d["cells"] // 2, 0])}
    return _judge([{"key": "end", "values": values}], [("shock (cells)", m["shock_error_cells"], t["shock_cells"]), ("contact (cells)", m["contact_error_cells"], t["contact_cells"]), ("density", m["density_l1"], t["density_l1"])])


def run_wedge(case, ctx) -> dict:
    d, t = case.data["data"], case.data["tolerance"]
    c = known.wedge(d)
    m = known.measure_wedge(d, c, settled(c)[0])
    beta, ratio = known.wedge_exact(d["mach"], d["angle_deg"], d["gamma"])
    return _judge([{"key": "shock", "values": {k: m[k] for k in ("beta_deg", "p2_p1")}}], [("shock angle", m["beta_deg"] - beta, t["beta_deg"]), ("pressure ratio", m["p2_p1"] / ratio - 1, t["p_ratio"])])


def run_couette(case, ctx) -> dict:
    d, t = case.data["data"], case.data["tolerance"]
    points, rows = [], []
    for w in d["exponents"]:
        W, _ = settled(known.couette(d, w))
        m = known.measure_couette(d, w, W)
        rows += [(f"speed, exponent {w:g}", m["velocity_error"], t["velocity"]), (f"temperature, exponent {w:g}", m["temperature_error"], t["temperature"])]
        mid = W[W.shape[0] // 2, 0]
        points.append({"key": f"exponent {w:g}", "values": {"speed_mid": float(mid[1]), "temperature_mid": float(mid[3] / mid[0])}})
    return _judge(points, rows)


def run_normal_shock(case, ctx) -> dict:
    d, t = case.data["data"], case.data["tolerance"]
    m = known.measure_duct(d, *settled(known.duct(d)))
    return _judge([{"key": "shock", "values": {k: m[k] for k in ("shock_x_m", "exit_mach", "cd")}}], [("position of the shock", m["shock_x_m"] - m["exact_x_m"], max(t["cells"] * m["cell_m"], t["length"] * m["divergent_length_m"]))])


def run_quasi_1d(case, ctx) -> dict:
    d, t = case.data["data"], case.data["tolerance"]
    m = known.measure_duct(d, *settled(known.duct(d)))
    rows = [("exit Mach number", m["exit_mach"] / float(mach_of_area(d["exit_area"], d["gamma"], True)) - 1, t["mach"]), ("flow", m["cd"] - 1, t["cd"]), ("mass balance", m["mass_balance"], t["mass_balance"])]
    return _judge([{"key": "exit", "values": {k: m[k] for k in ("exit_mach", "cd")}}], rows)


def run_corner(case, ctx) -> dict:
    d, t = case.data["data"], case.data["tolerance"]
    c = known_flows.corner(d)
    m = known_flows.measure_corner(d, c, settled(c)[0])
    mach, ratio = known_flows.corner_exact(d)
    return _judge([{"key": "fan", "values": {k: m[k] for k in ("wall_p_ratio", "wall_mach")}}], [("pressure on the wall", m["wall_p_ratio"] / ratio - 1, t["p_ratio"]), ("Mach number", m["wall_mach"] / mach - 1, t["mach"]), ("fan", m["fan_error"], t["fan"])])


def run_cone(case, ctx) -> dict:
    d, t = case.data["data"], case.data["tolerance"]
    c, _ = known_flows.cone(d)
    m = known_flows.measure_cone(d, c, settled(c)[0])
    ratio, beta = known_flows.cone_exact(d["mach"], d["half_angle_deg"], d["gamma"])
    return _judge([{"key": "cone", "values": {k: m[k] for k in ("surface_p_ratio", "shock_angle_deg")}}], [("pressure on the cone", m["surface_p_ratio"] / ratio - 1, t["p_ratio"]), ("shock angle", m["shock_angle_deg"] - beta, t["shock_deg"])])


def run_culick(case, ctx) -> dict:
    d, t = case.data["data"], case.data["tolerance"]
    c = known_flows.culick(d)
    m = known_flows.measure_culick(d, c, settled(c)[0])
    return _judge([{"key": "port", "values": {"centre_mach": m["centre_mach"]}}], [("speed along the port", m["axial_error"], t["axial"]), ("speed from the wall", m["radial_error"], t["radial"]), ("pressure drop", m["pressure_drop_error"], t["pressure_drop"])])


def run_ogive(case, ctx) -> dict:
    d, t = case.data["data"], case.data["tolerance"]
    c, o = known_flows.ogive(d)
    m = known_flows.measure_ogive(d, c, settled(c)[0], o)
    return _judge([{"key": "ogive", "values": {"cd": m["cd"]}}], [("drag of the nose", m["cd"] / known_flows.head_drag(d["calibres"], d["mach"]) - 1, t["cd"])])


def register_golden(register: Callable) -> None:
    for kind, runner in (("cfd_sod", run_sod), ("cfd_wedge", run_wedge), ("cfd_couette", run_couette), ("cfd_normal_shock", run_normal_shock), ("cfd_quasi_1d", run_quasi_1d),
                         ("cfd_corner", run_corner), ("cfd_cone", run_cone), ("cfd_culick", run_culick), ("cfd_ogive", run_ogive)):
        register(kind, runner)
