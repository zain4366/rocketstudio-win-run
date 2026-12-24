"""Post-processing of T4 solver dumps into the numbers verify_T4 checks (NumPy).

A dump (from the GPU page or from euler_ref.py, merged with the exported case) holds: name, ni, nj,
gamma, mode, x/y nodes, U (conservative, cell order c = j*ni + i), FI_in/FI_out (S-weighted
numerical fluxes on the first and last i-faces), meta, res_hist [[iter, res]], res_max5.
"""

from __future__ import annotations

import math

import numpy as np

from analytic import (back_pressure_for_shock, lambda_conical, mach_from_area, mass_flux_star,
                      oblique_shock, p_over_p0, sod_exact)


def _arr(d, k, shape):
    return np.asarray(d[k], dtype=np.float64).reshape(shape)


def fields(d):
    ni, nj, g = d["ni"], d["nj"], d["gamma"]
    U = _arr(d, "U", (nj, ni, 4))
    rho = U[..., 0]
    u, v = U[..., 1] / rho, U[..., 2] / rho
    p = (g - 1) * (U[..., 3] - 0.5 * rho * (u * u + v * v))
    X = _arr(d, "x", (nj + 1, ni + 1))
    Y = _arr(d, "y", (nj + 1, ni + 1))
    xc = 0.25 * (X[:-1, :-1] + X[:-1, 1:] + X[1:, :-1] + X[1:, 1:])
    yc = 0.25 * (Y[:-1, :-1] + Y[:-1, 1:] + Y[1:, :-1] + Y[1:, 1:])
    c = np.sqrt(g * p / rho)
    return {"rho": rho, "u": u, "v": v, "p": p, "c": c, "M": np.hypot(u, v) / c, "X": X, "Y": Y, "xc": xc, "yc": yc}


def res_drop(d):
    """Best residual drop reached (orders below the max of the first 5 iterations) and the iteration
    count of the run. Entries of res_hist are [iteration, residual(, ms)]."""
    h = d.get("res_hist") or []
    if not h or not d.get("res_max5"):
        return None, None
    rmin = min(e[1] for e in h)
    return math.log10(d["res_max5"] / max(rmin, 1e-300)), int(h[-1][0])


def _crossing(x, f, level, from_right=True):
    """x where f crosses level (linear interpolation); scans from the right (or left)."""
    idx = range(len(f) - 2, -1, -1) if from_right else range(len(f) - 1)
    for i in idx:
        a, b = f[i] - level, f[i + 1] - level
        if a == 0:
            return x[i]
        if a * b < 0:
            return x[i] + (x[i + 1] - x[i]) * a / (a - b)
    return float("nan")


def exit_faces(d, F, i_face):
    """Geometry of i-face column i_face: unit normals and S (per radian if axisymmetric)."""
    X, Y = F["X"], F["Y"]
    dx = X[1:, i_face] - X[:-1, i_face]
    dy = Y[1:, i_face] - Y[:-1, i_face]
    L = np.hypot(dx, dy)
    S = L * (0.5 * (Y[1:, i_face] + Y[:-1, i_face]) if d["mode"] == "axi" else 1.0)
    return dy / L, -dx / L, S


def sod(d):
    F = fields(d)
    meta = d["meta"]
    dx = meta["dx"]
    x = F["xc"][0]
    rho = F["rho"].mean(axis=0)
    ex = sod_exact(x, t=0.2, x0=meta["x0"])
    rex = np.array([s[0] for s in ex["profile"]])
    xs = _crossing(x, rho, 0.5 * (ex["rho_starR"] + 0.125))
    xcn = _crossing(x, rho, 0.5 * (ex["rho_starL"] + ex["rho_starR"]))
    return {"n": d["ni"], "x_shock": xs, "x_shock_ref": ex["x_shock"], "shock_err_cells": abs(xs - ex["x_shock"]) / dx,
            "x_contact": xcn, "x_contact_ref": ex["x_contact"], "contact_err_cells": abs(xcn - ex["x_contact"]) / dx,
            "l1_rho": float(np.sum(np.abs(rho - rex)) * dx), "x": x.tolist(), "rho": rho.tolist(), "rho_exact": rex.tolist()}


def sod_vs_ref(d, ref):
    a = fields(d)["rho"].mean(axis=0)
    b = np.asarray(ref["U"], dtype=np.float64).reshape(d["nj"], d["ni"], 4)[..., 0].mean(axis=0)
    diff = np.abs(a - b)
    return {"f64_linf": float(diff.max()), "f64_l1": float(diff.sum() * d["meta"]["dx"])}


def nozzle_q1d(d):
    F = fields(d)
    g, ni, meta = d["gamma"], d["ni"], d["meta"]
    nx, ny, S = exit_faces(d, F, ni)
    r, u, v, M = F["rho"][:, -1], F["u"][:, -1], F["v"][:, -1], F["M"][:, -1]
    mf = r * (u * nx + v * ny) * S
    Me = float(np.sum(mf * M) / np.sum(mf))
    Me_ref = mach_from_area(meta["Ae"] / meta["Astar"], g, True)
    FI_in = np.asarray(d["FI_in"]).reshape(-1, 4)[:, 0].sum()
    FI_out = np.asarray(d["FI_out"]).reshape(-1, 4)[:, 0].sum()
    mdot_ideal = mass_flux_star(meta["p0"], meta["rho0"], g) * meta["Astar"]
    drop, it = res_drop(d)
    return {"mach_exit": Me, "mach_exit_ref": Me_ref, "mach_rel_err": Me / Me_ref - 1, "cd": FI_in / mdot_ideal,
            "mass_balance": FI_out / FI_in - 1, "res_drop_orders": drop, "iters": it}


def nozzle_shock(d):
    F = fields(d)
    g, meta = d["gamma"], d["meta"]
    x = F["xc"].mean(axis=0)
    # cross-section average pressure, weighted by cell height
    h = np.diff(F["Y"], axis=0)
    hc = 0.5 * (h[:, :-1] + h[:, 1:])
    pbar = np.sum(F["p"] * hc, axis=0) / np.sum(hc, axis=0)
    bp = back_pressure_for_shock(meta["As"], meta["Ae"], g, meta["p0"])
    p1 = meta["p0"] * p_over_p0(bp["M1"], g)
    pm = 0.5 * (p1 + p1 * bp["p2_p1"])
    # the shock is where the section pressure RISES through the midpoint (the expansion upstream
    # crosses the same level falling, so a plain level crossing would find the wrong place)
    xs = float("nan")
    for i in range(len(x) - 1):
        if x[i] > 0 and pbar[i] < pm <= pbar[i + 1]:
            xs = x[i] + (x[i + 1] - x[i]) * (pm - pbar[i]) / (pbar[i + 1] - pbar[i])
            break
    drop, it = res_drop(d)
    FI_in = np.asarray(d["FI_in"]).reshape(-1, 4)[:, 0].sum()
    FI_out = np.asarray(d["FI_out"]).reshape(-1, 4)[:, 0].sum()
    return {"x_shock": xs, "mass_balance": FI_out / FI_in - 1, "x_shock_ref": math.sqrt((meta["As"] - 1) / meta["a"]), "dx": meta["dx"],
            "l_div": meta["l_div"], "pb": meta["pb"], "res_drop_orders": drop, "iters": it,
            "x": x.tolist(), "p_mean": pbar.tolist()}


def exit_block(d):
    """Exit i-line nodes and last-column states: from the dump's 'exit' block (GPU dumps carry it for
    every preset) or from full fields."""
    if d.get("exit"):
        e = d["exit"]
        return np.asarray(e["x"], float), np.asarray(e["y"], float), np.asarray(e["U"], float).reshape(-1, 4)
    ni, nj = d["ni"], d["nj"]
    X = _arr(d, "x", (nj + 1, ni + 1))
    Y = _arr(d, "y", (nj + 1, ni + 1))
    U = _arr(d, "U", (nj, ni, 4))
    return X[:, -1], Y[:, -1], U[:, -1]


def conical(d):
    g, meta = d["gamma"], d["meta"]
    xe, ye, Ue = exit_block(d)
    dx, dy = np.diff(xe), np.diff(ye)
    L = np.hypot(dx, dy)
    nx, ny = dy / L, -dx / L
    S = L * 0.5 * (ye[1:] + ye[:-1])
    r = Ue[:, 0]
    u, v = Ue[:, 1] / r, Ue[:, 2] / r
    p = (g - 1) * (Ue[:, 3] - 0.5 * r * (u * u + v * v))
    q = np.hypot(u, v)
    M = q / np.sqrt(g * p / r)
    mf = r * (u * nx + v * ny) * S
    lam = float(np.sum(mf * u) / np.sum(mf * q))
    lam_ref = lambda_conical(meta["alpha_deg"])
    FI_in = np.asarray(d["FI_in"]).reshape(-1, 4)[:, 0].sum()
    FI_out = np.asarray(d["FI_out"]).reshape(-1, 4)[:, 0].sum()
    gstar = mass_flux_star(meta["p0"], meta["rho0"], g)
    a_star_eff = FI_out / gstar
    a_cap = float(np.sum(S))
    Me = float(np.sum(mf * M) / np.sum(mf))
    Me_ref = mach_from_area(a_cap / a_star_eff, g, True)
    drop, it = res_drop(d)
    a_t = 0.5 * meta["rt"] ** 2  # throat area per radian
    return {"preset": meta.get("preset") or d.get("preset"), "cells": d["ni"] * d["nj"], "mach_exit": Me, "mach_ref": Me_ref,
            "mach_rel_err": Me / Me_ref - 1, "lambda": lam, "lambda_ref": lam_ref, "lambda_rel_err": lam / lam_ref - 1,
            "cap_over_throat_area": a_cap / a_t, "a_star_eff_over_throat": a_star_eff / a_t, "cd": FI_in / (gstar * a_t),
            "mass_balance": FI_out / FI_in - 1, "mach_exit_min": float(M.min()), "mach_exit_max": float(M.max()),
            "res_drop_orders": drop, "iters": it}


def wedge(d):
    F = fields(d)
    g, meta, nj = d["gamma"], d["meta"], d["nj"]
    ref = oblique_shock(meta["M"], meta["theta_deg"], g)
    p1 = meta["p1"]
    pm = 0.5 * (p1 + p1 * ref["p2_p1"])
    xs, ys, p2s, areas = [], [], [], []
    for i in range(d["ni"]):
        x = F["xc"][0, i]
        if not (0.3 <= x <= 1.3):
            continue
        y = F["yc"][:, i]
        p = F["p"][:, i]
        y_s = _crossing(y, p, pm, from_right=True)  # scan down from the top
        if not math.isfinite(y_s):
            continue
        xs.append(F["xc"][:, i].mean())
        ys.append(y_s)
        dy = (y[-1] - y[0]) / (nj - 1)
        sel = (y < y_s - 6 * dy) & (y > y[0] + 2 * dy)
        p2s.append(p[sel])
    b, a = np.polyfit(np.array(xs), np.array(ys), 1)
    p2 = float(np.mean(np.concatenate(p2s)))
    drop, it = res_drop(d)
    return {"beta_deg": math.degrees(math.atan(b)), "beta_ref_deg": ref["beta_deg"], "shock_intercept": float(a),
            "p_ratio": p2 / p1, "p_ratio_ref": ref["p2_p1"], "n_columns": len(xs), "res_drop_orders": drop, "iters": it}


POST = {"sod": sod, "nozzle_q1d": nozzle_q1d, "nozzle_shock": nozzle_shock, "conical15": conical, "wedge": wedge}
