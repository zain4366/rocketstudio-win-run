"""MC-06 (T21; ADR-021 decisions 6-8): propulsion uncertainty in the Monte Carlo.

Motor rows. When the project has them, these join the stochastic-input table (Monte Carlo inputs `propulsion.on`):
  motor_rate, motor_n             the burn rate at the test's mean pressure (relative change) and the exponent n, from the TST-07 a
                                  and n records of a solid calibration and their covariance (the parametrisation the fit itself
                                  uses: r_ref = a X_ref^n and n are nearly independent, a and n are not)
  motor_eta_cstar, motor_eta_cf   c* and Cf efficiencies (TST-07)
  motor_erosion                   the throat erosion coefficient (TST-08; only when the motor's throat erodes with the pressure model)
  motor_grain_temperature         the grain temperature (SOL-11; only with a temperature sensitivity of burn rate): normal around the
                                  motor's nominal, sd = delta_K / 2 by default (the hot/cold pair spans +/-2 sd)
Each row is a "delta" row (an amount added to the motor's own value), normal with sd = the record's standard error, kept inside
the physical range by a truncated draw (min_delta / max_delta). The rate row is relative: a run's law is a x (1 + d_rate) x
X_ref^(-d_n) with n + d_n on every pressure range of the motor's law (on the calibrated single-range law: the rate at X_ref
changes by d_rate, n by d_n). Rows from one calibration carry its correlation (TST-07, transformed to (ln r_ref, n, ...) by the
delta method), turned into the rank correlation of the design ((6/pi) asin(r/2)).
A motor whose segments hold several propellants (SOL-14, T21a) gets the same draw for each of them.

A run with motor draws re-solves the project's solid motor (the ballistics only: the burnback tables and the combustion properties
of the nominal solve are reused, cached per process; the propellant mass does not change) and flies every configuration mount of
the project motor with that curve, built exactly as the Motor Library builds it. With every draw at 0 the re-solve gives the stored
nominal curve (test_t21_propulsion).

Variance split by source (decision 7): least squares of an output on every draw of the runs (a linear and a quadratic term each);
a source's share = Cov(y_hat_source, y) / Var(y); "other" (interactions, what the draws cannot explain) = 1 - R^2. The shares sum to 1.
Linearised estimate (decision 8): central differences of an output, step = each row's sd, every other draw neutral;
sigma^2 = g' Sigma g.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import math
from typing import Any

import numpy as np

ROW_IDS = ("motor_rate", "motor_n", "motor_eta_cstar", "motor_eta_cf", "motor_erosion", "motor_grain_temperature")
RECORD_TO_ROW = {"a": "motor_rate", "n": "motor_n", "eta_cstar": "motor_eta_cstar", "eta_cf": "motor_eta_cf", "erosion_coeff": "motor_erosion"}
LABELS = {"motor_rate": ("Burn rate at the test's mean pressure", "1 (relative)"), "motor_n": ("Burn-rate exponent n", "1"),
          "motor_eta_cstar": ("c* efficiency", "1"), "motor_eta_cf": ("Cf (nozzle) efficiency", "1"),
          "motor_erosion": ("Throat erosion coefficient", "m/(s Pa)"), "motor_grain_temperature": ("Grain temperature", "K")}
SOURCES = {
    "motor": ("thrust_scale", "burn_time") + ROW_IDS,
    "rocket": ("drag_scale", "structure_mass", "structure_cg", "fin_cant"),
    "launch": ("rail_inclination", "rail_heading"),
    "weather": ("wind_speed", "wind_direction"),
    "recovery": ("chute_cd", "chute_delay"),
}
SOURCE_ORDER = ("motor", "rocket", "launch", "weather", "recovery", "other")
FAR_SD = 2.0
SPLIT_OUTPUTS = ("apogee_agl_m", "landing_distance_m", "max_speed_m_s", "max_mach", "rail_exit_speed_m_s", "flight_time_s")


def source_of(pid: str) -> str:
    for s, ids in SOURCES.items():
        if pid in ids:
            return s
    return "other"


# ----------------------------------------------------------------------------- the motor rows

def motor_nominal(solid_inputs: dict) -> dict[str, float | None]:
    prop, nz = solid_inputs.get("propellant") or {}, solid_inputs.get("nozzle") or {}
    br = prop.get("burn_rate") or {}
    rng = br.get("ranges") or []
    te = nz.get("throat_erosion") or {}
    gt = solid_inputs.get("grain_temperature") or {}
    if any(g.get("propellant_key") for g in solid_inputs.get("segments") or []):         # SOL-14 (T21a): several laws, no single a and n
        rng = []
    return {"motor_a": float(rng[0]["a_m_s_Pa_n"]) if len(rng) == 1 else None, "motor_n": float(rng[0]["n"]) if len(rng) == 1 else None,
            "motor_eta_cstar": float(prop.get("combustion_efficiency", 1.0)), "motor_eta_cf": float(nz.get("efficiency", 1.0)),
            "motor_erosion": float(te.get("rate") or 0.0) if te.get("model") == "pressure" else None,
            "motor_grain_temperature": float(gt.get("nominal_K", 293.0)), "grain_delta_K": float(gt.get("delta_K", 25.0))}


def rows(test_data: dict | None, solid_inputs: dict | None, solid_values: dict | None, given: dict | None) -> tuple[list[dict], dict | None, list[str]]:
    """(motor rows, their correlation {ids, matrix} or None, notes). Rows that cannot apply are returned with on False and the reason."""
    notes: list[str] = []
    if not solid_inputs or solid_inputs.get("mode") == "sizing":
        return [], None, ["no solid motor in grain mode: the motor rows need the project's solid motor"]
    nom = motor_nominal(solid_inputs)
    g = (given or {}).get("rows") or {}
    recs = [r for r in ((test_data or {}).get("uncertainty") or []) if r.get("target") == "solid" and r.get("id") in RECORD_TO_ROW]
    cal = (test_data or {}).get("calibration") or {}
    cm = cal.get("correlation") or {}
    names = list(cm.get("names") or [])
    C = np.asarray(cm.get("matrix") or [[1.0]], dtype=float)
    by = {r["id"]: r for r in recs}
    xref = cal.get("x_ref")
    rate_sd, rate_corr = None, {}
    if "a" in by and "n" in by and xref and "a" in names and "n" in names:
        # delta method: ln r_ref = ln a + n ln X_ref; its sd and its correlation with every other calibrated parameter
        lx = math.log(float(xref))
        sa, sn, a0 = float(by["a"]["std_error"]), float(by["n"]["std_error"]), float(by["a"]["value"])
        ia, i_n = names.index("a"), names.index("n")
        grad = np.zeros(len(names))
        grad[ia], grad[i_n] = 1.0 / a0, lx
        sds = np.array([float(by[nm]["std_error"]) if nm in by else 0.0 for nm in names])
        cov = C * np.outer(sds, sds)
        var = float(grad @ cov @ grad)
        rate_sd = math.sqrt(max(var, 0.0))
        for j, nm in enumerate(names):
            if nm != "a" and sds[j] > 0 and rate_sd > 0:
                rate_corr[nm] = float((grad @ cov[:, j]) / (rate_sd * sds[j]))
        del sa, sn
    out: list[dict] = []
    for r in recs:
        rid = RECORD_TO_ROW[r["id"]]
        lab, unit = LABELS[rid]
        why = None
        if rid == "motor_erosion" and nom["motor_erosion"] is None:
            why = "the motor's throat does not erode with the pressure model: apply the TST-08 fit to the motor first"
        base = float(r["value"])
        cur = nom.get(rid)
        if rid == "motor_rate":
            if rate_sd is None:
                continue                                   # a without n (or no reference pressure): not propagated
            base, cur = 0.0, 0.0
        lo, hi = {"motor_rate": (-0.9, None), "motor_n": (-(cur if cur is not None else base), 1.0 - (cur if cur is not None else base)),
                  "motor_eta_cstar": (-nom["motor_eta_cstar"], 1.05 - nom["motor_eta_cstar"]),
                  "motor_eta_cf": (-nom["motor_eta_cf"], 1.0 - nom["motor_eta_cf"]),
                  "motor_erosion": (-(nom["motor_erosion"] or 0.0), None)}[rid]
        row = {"id": rid, "label": lab, "kind": "delta", "unit": unit, "items": None, "help": f"{lab}: the motor's value plus a draw "
               f"with the calibration's standard error ({r.get('source')})", "nominal": cur if cur is not None else base,
               "on": why is None, "dist": "normal", "sd": float(rate_sd if rid == "motor_rate" else r["std_error"]), "min_delta": lo, "max_delta": hi,
               "from": "test_data", "record_value": base, "record": {k: r.get(k) for k in ("value", "std_error", "ci_low", "ci_high", "level",
                                                                                            "unit", "source", "method")}}
        if why:
            row["why_off"] = why
        if rid == "motor_rate":
            row["x_ref_Pa"] = float(xref)
            row["record_sd"] = float(rate_sd)
            row["help"] = (f"the burn rate at {float(xref) / 1e6:.3g} MPa (the test's mean pressure) times (1 + the draw); sd from the "
                           f"calibrated a and n and their correlation ({r.get('source')})")
        if rid in ("motor_rate", "motor_n") and nom.get("motor_n") is None:
            row["note"] = "applied to every pressure range of the motor's law (the rate as a factor, n as a shift)"
        out.append(row)
    law = (solid_values or {}).get("burn_rate") or {}
    if law.get("sigma_p_per_K") is not None or ((solid_values or {}).get("temperature") or {}).get("sigma_p_per_K") is not None:
        dK = nom["grain_delta_K"]
        out.append({"id": "motor_grain_temperature", "label": "Grain temperature", "kind": "delta", "unit": "K", "items": None,
                    "help": "the grain's temperature at launch (SOL-11): normal around the motor's nominal, sd = delta_K / 2 by default",
                    "nominal": nom["motor_grain_temperature"], "on": True, "dist": "normal", "sd": dK / 2.0,
                    "min_delta": -(nom["motor_grain_temperature"] - 1.0), "max_delta": None, "from": "grain_temperature",
                    "sd_rule": f"delta_K / 2 = {dK / 2.0:g} K"})
    else:
        notes.append("grain temperature not dispersed: the propellant has no temperature sensitivity of burn rate (sigma_p)")
    for row in out:
        s = g.get(row["id"]) or {}
        if "on" in s and row.get("why_off") is None:
            row["on"] = bool(s["on"])
        if s.get("sd") is not None:
            row["sd"] = float(s["sd"])
    notes += _row_notes(out, nom, by, xref)
    corr = None
    use = [n for n in names if n in RECORD_TO_ROW and RECORD_TO_ROW[n] in {r["id"] for r in out if r["on"] and r["from"] == "test_data"}]
    if len(use) >= 2:
        idx = [names.index(n) for n in use]
        sub = C[np.ix_(idx, idx)].copy()
        if "a" in use:                                     # the rate row's correlations replace a's
            ia = use.index("a")
            for j, nm in enumerate(use):
                if nm != "a":
                    sub[ia, j] = sub[j, ia] = rate_corr.get(nm, 0.0)
        spear = (6.0 / math.pi) * np.arcsin(np.clip(sub, -1.0, 1.0) / 2.0)
        np.fill_diagonal(spear, 1.0)
        corr = {"ids": [RECORD_TO_ROW[n] for n in use], "matrix": spear.tolist(), "pearson": sub.tolist(),
                "from": "the calibration's parameter correlation (TST-07), as rank correlation (6/pi) asin(r/2)"}
    return out, corr, notes


def _row_notes(rows_: list[dict], nom: dict, by: dict, xref: Any) -> list[str]:
    """What a reader must know about the rows that are on: a motor that is not the calibrated one (its values more than FAR_SD
    standard errors from the records'), and a physical limit that cuts a row's draws (within FAR_SD sd of the motor's value)."""
    far, cut = [], []
    for r in rows_:
        if not r["on"] or not r["sd"] > 0:
            continue
        if r["from"] == "test_data":
            se = float(r["record"]["std_error"]) if r["id"] != "motor_rate" else float(r["record_sd"])
            if r["id"] != "motor_rate":
                d = abs(float(r["nominal"]) - float(r["record_value"]))
            elif nom["motor_a"] is not None and xref:
                here = nom["motor_a"] * float(xref) ** nom["motor_n"]
                d = abs(here / (float(by["a"]["value"]) * float(xref) ** float(by["n"]["value"])) - 1.0)
            else:
                d = 0.0                                    # a law of several ranges has no single rate to compare
            if d > FAR_SD * se:
                far.append(r["label"])
        for b in (r.get("min_delta"), r.get("max_delta")):
            if b is not None and abs(float(b)) < FAR_SD * float(r["sd"]):
                cut.append(r["label"])
    out = []
    if far:
        out.append(f"the motor is not the calibrated one ({'; '.join(far)}: more than {FAR_SD:g} standard errors apart): the draws are "
                   "centred on the motor's own values; apply the calibration on the Test Data page to centre them on the test")
    if cut:
        out.append(f"a physical limit cuts the draws of {'; '.join(cut)} (within {FAR_SD:g} sd of the motor's value): the spread is "
                   "one-sided and its mean is off the motor's value")
    return out


def merge_corr(user: dict | None, motor: dict | None) -> dict | None:
    """One correlation input for the design: the user's matrix and the calibration's block (disjoint inputs; zeros between)."""
    if not motor:
        return user
    if not user or not user.get("ids"):
        return {"ids": list(motor["ids"]), "matrix": [list(r) for r in motor["matrix"]]}
    ids = list(user["ids"]) + [i for i in motor["ids"] if i not in user["ids"]]
    n = len(ids)
    M = np.eye(n)
    U = np.asarray(user["matrix"], dtype=float)
    for i, a in enumerate(user["ids"]):
        for j, b in enumerate(user["ids"]):
            M[ids.index(a), ids.index(b)] = U[i, j]
    W = np.asarray(motor["matrix"], dtype=float)
    for i, a in enumerate(motor["ids"]):
        for j, b in enumerate(motor["ids"]):
            if a not in user["ids"] or b not in user["ids"]:
                M[ids.index(a), ids.index(b)] = W[i, j]
    return {"ids": ids, "matrix": M.tolist()}


def case_block(solid_inputs: dict, solid_values: dict) -> dict:
    """What a worker needs to re-solve the motor: the inputs, the settings in force (from the stored result), the gas."""
    geo = solid_values.get("geometry") or {}
    nom = solid_values.get("nominal") or {}
    contours = (geo.get("contours") or {}).get("levels")
    settings = {"map_size": geo.get("map_size"), "web_steps": geo.get("web_steps"), "fmm_backend": geo.get("fmm_backend") or "auto",
                "transients": bool(nom.get("transients", True)), "ignition_fraction": (nom.get("ignition") or {}).get("criterion"),
                "burn_end_fraction": (nom.get("burn_end") or {}).get("criterion"),
                "separation_ratio": (nom.get("separation") or {}).get("criterion_pe_over_pa")}
    if contours:
        settings["contour_levels"] = contours
    out = {"kind": "solid", "inputs": solid_inputs, "settings": {k: v for k, v in settings.items() if v is not None},
           "thermo": solid_values.get("thermo")}
    by = solid_values.get("by_segment") or {}
    if by.get("mixed"):
        out["thermo_by_propellant"] = [p["thermo"] for p in by["propellants"]]       # SOL-14 (T21a)
    return out


# ----------------------------------------------------------------------------- a run's motor

_GEO: dict[str, Any] = {}


def _gas(th: dict):
    from ..solid.thermo_link import Gas
    return Gas(Tc=float(th["Tc_K"]), M=float(th["M_kg_mol"]), gamma=float(th["gamma"]), cstar=float(th["cstar_m_s"]),
               cf_vac=float(th["Cf_vac_ideal"]), pe_over_pc=float(th["pe_over_pc"]), eps=float(th["eps"]), pc_eval=float(th["pc_evaluated_Pa"]),
               mu=th.get("mu_Pa_s"), kind=str(th.get("source_kind") or ""), label=str(th.get("source") or ""),
               method_id=str(th.get("method_id") or ""), badge=str(th.get("badge") or ""))


def _geometry(d: dict, s: dict):
    from ..solid import burnback
    key = hashlib.sha256(json.dumps([d["segments"], s["map_size"], s["web_steps"], s["fmm_backend"], d.get("free_volume_m3", 0.0),
                                     s["contour_levels"]], sort_keys=True, default=str).encode()).hexdigest()
    g = _GEO.get(key)
    if g is None:
        g = burnback.motor_geometry(d["segments"], map_size=s["map_size"], web_steps=s["web_steps"], backend=s["fmm_backend"],
                                    free_volume=float(d.get("free_volume_m3", 0.0)), contour_levels=s["contour_levels"])
        while len(_GEO) >= 2:
            _GEO.pop(next(iter(_GEO)))
        _GEO[key] = g
    return g


def solved_curve(block: dict, draws: dict) -> list[list[float]]:
    """The project motor's thrust curve (as stored: solid.motor._curves) with this run's motor draws."""
    from ..solid import ballistics, motor as M, stack
    from ..solid import module as smod
    inp = smod.SolidInputs.model_validate(block["inputs"])
    d = inp.model_dump(mode="python")
    d["segments"] = [seg.geometry() for seg in inp.segments]
    s = M.settings_in_force(block.get("settings"))
    geo = _geometry(d, s)
    props, of_segment = M.propellant_groups(d)
    prop = props[0]
    laws = [M.make_law(p) for p in props]
    dr, dn = draws.get("motor_rate"), draws.get("motor_n")
    if dr is not None or dn is not None:
        sh = float(dn) if dn is not None else 0.0
        xref = float(block.get("x_ref_Pa") or 1.0)
        k = (1.0 + (float(dr) if dr is not None else 0.0)) * (xref ** (-sh) if sh else 1.0)
        laws = [dataclasses.replace(law, ranges=tuple(dataclasses.replace(r, a=r.a * k, n=r.n + sh) for r in law.ranges)) for law in laws]
    law = laws[0]
    eta_c = float(prop.get("combustion_efficiency", 1.0)) + float(draws.get("motor_eta_cstar") or 0.0)
    nz = dict(d["nozzle"])
    nz["efficiency"] = float(nz.get("efficiency", 1.0)) + float(draws.get("motor_eta_cf") or 0.0)
    nozzle = M.make_nozzle(nz)
    gas = _gas(block["thermo"])
    gt = d.get("grain_temperature") or {}
    T = float(gt.get("nominal_K", 293.0)) + float(draws.get("motor_grain_temperature") or 0.0)
    ign = d.get("igniter") or {}
    kw = dict(ambient_p=float(d.get("ambient_p_Pa", 101325.0)), transients=bool(s["transients"]), combustion_efficiency=eta_c,
              ignition_fraction=float(s["ignition_fraction"]), burn_end_fraction=float(s["burn_end_fraction"]),
              separation_ratio=float(s["separation_ratio"]), igniter_mass=float(ign.get("mass_kg", 0.0)),
              igniter_time=float(ign.get("burn_time_s", 0.05)))
    te = nz.get("throat_erosion")
    if te:
        te = dict(te)
        if draws.get("motor_erosion") is not None and te.get("model") == "pressure":
            te["rate"] = float(te.get("rate") or 0.0) + float(draws["motor_erosion"])
        kw["erosion"] = te
    if len(props) > 1:                                             # SOL-14 (T21a): one draw for every propellant
        kw.pop("combustion_efficiency")
        streams = [stack.Stream(x, _gas(th), float(p["density_kg_m3"]), float(p.get("combustion_efficiency", 1.0)) + float(draws.get("motor_eta_cstar") or 0.0), p.get("key"))
                   for p, x, th in zip(props, laws, block["thermo_by_propellant"])]
        res = stack.simulate(geo, streams, of_segment, nozzle, grain_T=T, **kw)
    else:
        res = ballistics.simulate(geo, law, gas, float(prop["density_kg_m3"]), nozzle, grain_T=T, **kw)
    cur = M._curves(res, ("t_s", "thrust_amb_N"))
    return [[float(t), float(f)] for t, f in zip(cur["t_s"], cur["thrust_amb_N"])]


def ml_with(ml: dict, points: list) -> dict:
    """The motor configurations with every mount of the project's solid motor flying `points` (as the Motor Library builds them)."""
    from ..motors import curve
    from ..motors.module import PROJECT_SOLID
    out = copy.deepcopy(ml)
    for c in out.get("configurations") or []:
        for st in c.get("stages") or []:
            for m in st.get("mounts") or []:
                if m.get("motor") == PROJECT_SOLID:
                    m["thrust_curve"] = curve.scaled(curve.full(points), int(m.get("count") or 1))
    return out


def ml_for(case: dict, s: dict) -> dict | None:
    """The run's motor configurations: the case's own (None: unchanged) unless the run has motor draws."""
    blk = case.get("propulsion")
    if not blk:
        return None
    draws = {k: v for k, v in s.items() if k in ROW_IDS}
    if not draws:
        return None
    return ml_with(case["ml"], solved_curve(blk, draws))


# ----------------------------------------------------------------------------- the split by source and the linearised estimate

def _design(records: list[dict]) -> tuple[list[str], np.ndarray]:
    cols: list[str] = []
    for r in records:
        for k, v in (r.get("sample") or {}).items():
            if isinstance(v, list):
                cols += [f"{k}[{i}]" for i in range(len(v)) if f"{k}[{i}]" not in cols]
            elif isinstance(v, dict):
                cols += [f"{k}[{i}]" for i in sorted(v) if f"{k}[{i}]" not in cols]
            elif k not in cols:
                cols.append(k)
    X = np.full((len(records), len(cols)), np.nan)
    for j, r in enumerate(records):
        for k, v in (r.get("sample") or {}).items():
            if isinstance(v, list):
                for i, x in enumerate(v):
                    X[j, cols.index(f"{k}[{i}]")] = x
            elif isinstance(v, dict):
                for i, x in v.items():
                    X[j, cols.index(f"{k}[{i}]")] = x
            elif v is not None:
                X[j, cols.index(k)] = v
    return cols, X


def split(records: list[dict], outputs=SPLIT_OUTPUTS) -> dict[str, Any]:
    """MC-06: the variance of each output split by source (decision 7). Only successful runs."""
    ok = [r for r in records if r.get("ok") and r.get("sample")]
    if len(ok) < 10:
        return {}
    cols, X = _design(ok)
    keep = ~np.any(np.isnan(X), axis=0) & (np.nanstd(X, axis=0) > 0)
    cols = [c for c, k in zip(cols, keep) if k]
    X = X[:, keep]
    out: dict[str, Any] = {}
    for o in outputs:
        y = np.array([(r.get("out") or {}).get(o) for r in ok], dtype=float)
        m = np.isfinite(y)
        if m.sum() < max(100, 10 * 2 * len(cols)) or not np.std(y[m]) > 0:      # enough runs per regressor (no overfit)
            continue
        Xm, ym = X[m], y[m]
        mu, sd = Xm.mean(axis=0), Xm.std(axis=0)
        Z = (Xm - mu) / sd
        F = np.column_stack([np.ones(len(ym))] + [Z[:, i] for i in range(Z.shape[1])] + [Z[:, i] ** 2 - 1.0 for i in range(Z.shape[1])])
        beta, *_ = np.linalg.lstsq(F, ym, rcond=None)
        yc = ym - ym.mean()
        vy = float(np.mean(yc * yc))
        shares = {s: 0.0 for s in SOURCE_ORDER}
        pcol = len(cols)
        for i, c in enumerate(cols):
            pid = c.split("[")[0]
            part = beta[1 + i] * Z[:, i] + beta[1 + pcol + i] * (Z[:, i] ** 2 - 1.0)
            shares[source_of(pid)] += float(np.mean((part - part.mean()) * yc)) / vy
        fit = F @ beta
        resid = ym - fit
        shares["other"] += float(np.mean(resid * yc)) / vy                   # = 1 - R^2
        sdy = math.sqrt(float(np.var(ym, ddof=1)))
        out[o] = {"mean": float(ym.mean()), "sd": sdy, "n": int(m.sum()), "shares": shares,
                  "sd_from": {s: sdy * math.sqrt(max(v, 0.0)) for s, v in shares.items()},
                  "method": "least squares on every draw (linear and quadratic terms); share = Cov(y_hat_source, y) / Var(y); "
                            "other = 1 - R^2 (ADR-021 decision 7)"}
    return out


def split_text(label: str, unit: str, block: dict, source: str = "motor", digits: int = 4) -> str:
    def g(x):
        return f"{x:,.{max(digits - 1 - int(math.floor(math.log10(abs(x)))) if x else 0, 0)}f}" if x else "0"
    return (f"{label} {g(block['mean'])} ± {g(block['sd'])} {unit}, of which ± {g(block['sd_from'][source])} {unit} from the "
            f"{source}")


def linear_plan(rows_on: list[dict]) -> list[dict]:
    """The explicit draws of the linearised estimate: all neutral, then each row at -sd and +sd."""
    neutral = {r["id"]: (1.0 if r["kind"] == "scale" else 0.0) for r in rows_on}
    plan = [dict(neutral)]
    for r in rows_on:
        h = float(r["sd"])
        for sgn in (-1.0, 1.0):
            s = dict(neutral)
            s[r["id"]] = neutral[r["id"]] + sgn * h
            plan.append(s)
    return plan


def linearised(rows_on: list[dict], outs: list[dict], output: str, pearson: dict | None = None) -> dict[str, Any]:
    """sigma of `output` from the explicit runs of linear_plan (g' Sigma g)."""
    k = len(rows_on)
    y = [((o.get("out") or {}).get(output) if o.get("ok") else None) for o in outs]
    if any(v is None for v in y[:1 + 2 * k]):
        return {"sigma": None, "why": "a run of the linearised estimate failed"}
    g = np.array([(y[2 + 2 * i] - y[1 + 2 * i]) / (2.0 * float(r["sd"])) for i, r in enumerate(rows_on)])
    sd = np.array([float(r["sd"]) for r in rows_on])
    C = np.eye(k)
    if pearson:
        ids = [r["id"] for r in rows_on]
        for a, ia in enumerate(pearson["ids"]):
            for b, ib in enumerate(pearson["ids"]):
                if ia in ids and ib in ids:
                    C[ids.index(ia), ids.index(ib)] = float(pearson["matrix"][a][b])
    S = np.outer(sd, sd) * C
    var = float(g @ S @ g)
    return {"sigma": math.sqrt(max(var, 0.0)), "gradient": g.tolist(), "nominal": y[0], "rows": [r["id"] for r in rows_on],
            "method": "central differences, step = each row's sd; sigma^2 = g' Sigma g (ADR-021 decision 8)"}
