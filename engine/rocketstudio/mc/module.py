"""MC-01, MC-02, MC-03, MC-05, MC-08 (T16): the Monte Carlo module (module id "mc"; project inputs = modules.mc.inputs through
McInputs; PLAN 8.9).

The Monte Carlo flies the project's flight N times with dispersed inputs. Each run is T15's flight (the same adapter, the same
engine and integrator settings, the same summary), so the nominal flight with no dispersion is a run, bit for bit; only the
dispersed quantities change (rocketstudio.mc.params: wind speed and direction per layer or as a scale, thrust, burn time, drag,
mass and CG, rail inclination and heading, fin cant, each parachute's Cd and delay). Runs: quick 100, default 500, full 1000;
seed 42 by default, per-run seed = hash(master seed, run index) (rocketstudio.mc.sampling).

Inputs (AsGiven: only what was given is stored, so a project without a Monte Carlo stays byte-identical):
  runs        number of runs (default 500)
  seed        master seed (default 42)
  workers     pool size (None: the physical cores' number). Not in the stale hash (hash_view): the runs are identical for any
              pool size, so changing it marks nothing Stale
  parameters  {parameter id: {on, dist, sd | half_range | values, weights, mode}}: only the settings that differ from the
              defaults (rocketstudio.mc.params.SPECS)

Results (values): the requested and finished runs (complete is False after a cancel: the finished runs are kept and a resume
flies the rest; a larger N reuses the runs already flown, since run i is the same in any N), every run's outputs and draws
(columns, by run index), the statistics table (MC-03), the landing ellipses (1, 2, 3 sigma and 95 %), histograms, the
convergence curves (MC-08), and the nominal track and failure-mode impact points for the landing map (FLT-17). The launch-field
check (MC-05), the 3-sigma apogee against the ceiling (FLT-18) and the +-1 sigma on the Flight cards (UX-C19) are evaluated when
the result is read (rocketstudio.mc.module.field_check and api/t16.py), so the field, the ceiling and the limits stale nothing.

Depends on flight and on the modules flight reads (design, motor configurations, aerodynamics, environment, recovery), so any
change upstream of the flight, or to the flight's inputs, marks it Stale (UX-X1).
"""

from __future__ import annotations

import copy
import math
import threading
import time
from typing import Any, Literal

from pydantic import ConfigDict, Field, field_validator, model_validator

from .. import plugins
from ..design.inputs import AsGiven
from . import params as P
from . import runner, stats

MODULE_ID = "mc"
PRESETS = {"quick": 100, "default": 500, "full": 1000}          # PLAN 8.9
RUNS_MIN, RUNS_MAX = 10, 10000
CARD_KEYS = {"apogee": "apogee_agl_m", "vmax": "max_speed_m_s", "accel": "max_acceleration_m_s2", "rail": "rail_exit_speed_m_s",
             "margin": "min_stability_margin_cal", "maxq": "max_q_Pa", "landing": "landing_distance_m", "descent": "main_descent_m_s",
             "time": "flight_time_s"}
STATS_KEYS = tuple(k for k in runner.OUT_KEYS if k != "landing_bearing_deg")
HIST_KEYS = ("apogee_agl_m", "max_mach", "rail_exit_speed_m_s", "landing_distance_m")
TRACK_MAX = 400


class ParamSetting(AsGiven):
    """One row of the stochastic-input table (MC-01); only what was given is stored."""
    model_config = ConfigDict(extra="forbid")
    on: bool = True
    dist: Literal["normal", "uniform", "custom"] = "normal"
    sd: float | None = Field(None, ge=0.0, le=1e4)
    half_range: float | None = Field(None, ge=0.0, le=1e4)
    values: list[float] | None = Field(None, max_length=P.CUSTOM_MAX)
    weights: list[float] | None = Field(None, max_length=P.CUSTOM_MAX)
    mode: Literal["scale", "per_layer"] | None = None

    @model_validator(mode="after")
    def _custom(self):
        if self.dist == "custom":
            if not self.values:
                raise ValueError("a custom distribution needs its values")
            if any(not math.isfinite(v) for v in self.values):
                raise ValueError("custom values must be finite numbers")
            if self.weights is not None:
                if len(self.weights) != len(self.values):
                    raise ValueError("give one weight per value")
                if any((not math.isfinite(w)) or w < 0 for w in self.weights) or sum(self.weights) <= 0:
                    raise ValueError("weights must be 0 or more and not all 0")
        return self


class Correlation(AsGiven):
    """MC-07 (T21): a rank (Spearman) correlation matrix over single-value inputs (rocketstudio.mc.design)."""
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(default_factory=list, max_length=24)
    matrix: list[list[float]] = Field(default_factory=list, max_length=24)


class AutoStop(AsGiven):
    """MC-09 (T21; PLAN 8.9): stop when apogee and landing distance have settled; N stays the cap. The band is editable."""
    model_config = ConfigDict(extra="forbid")
    on: bool = True
    band: float = Field(0.005, ge=1e-6, le=0.2)


class MotorRow(AsGiven):
    model_config = ConfigDict(extra="forbid")
    on: bool | None = None
    sd: float | None = Field(None, ge=0.0, le=1e4)


class Propulsion(AsGiven):
    """MC-06 (T21): the motor rows from Test Data (TST-07, TST-08) and the grain temperature (SOL-11)."""
    model_config = ConfigDict(extra="forbid")
    on: bool = True
    rows: dict[str, MotorRow] | None = None


class Sensitivity(AsGiven):
    """MC-04 (T21): Sobol indices of the Monte Carlo's outputs; N base rows, N (k + 2) runs."""
    model_config = ConfigDict(extra="forbid")
    on: bool = True
    base_runs: int = Field(128, ge=16, le=4096)
    bootstrap: int = Field(1000, ge=100, le=10000)


class McInputs(AsGiven):
    """MC-01, MC-02: modules.mc.inputs. T21 adds sampling, correlation, auto_stop, propulsion and sensitivity (absent: T16's)."""
    model_config = ConfigDict(extra="forbid")
    runs: int = Field(PRESETS["default"], ge=RUNS_MIN, le=RUNS_MAX)
    seed: int = Field(42, ge=0, le=2**31 - 1)
    workers: int | None = Field(None, ge=1, le=64)
    parameters: dict[str, ParamSetting] | None = None
    sampling: Literal["random", "lhs"] | None = None            # MC-07 (T21); None = random (T16)
    correlation: Correlation | None = None                      # MC-07 (T21)
    auto_stop: AutoStop | None = None                           # MC-09 (T21)
    propulsion: Propulsion | None = None                        # MC-06 (T21)
    sensitivity: Sensitivity | None = None                      # MC-04 (T21)

    @field_validator("parameters")
    @classmethod
    def _ids(cls, v):
        if v is None:
            return v
        bad = [k for k in v if k not in P.SPECS]
        if bad:
            raise ValueError(f"unknown Monte Carlo parameters {bad}; one of {', '.join(P.IDS)}")
        for k, s in v.items():
            if s.mode is not None and P.SPECS[k]["items"] != "layers":
                raise ValueError(f"{k}: mode is for the wind parameters only")
        return v


def uses_motor_rows(inputs: Any) -> bool:
    """T21: the Monte Carlo reads Test Data and the solid motor's inputs only when its motor rows are on (MC-06)."""
    try:
        p = (inputs or {}).get("propulsion")
        return isinstance(p, dict) and p.get("on", True) is not False
    except AttributeError:
        return False


def hash_view(inputs: dict) -> dict:
    """The stale hash leaves the pool size out: the runs are bit-identical for every pool size (PLAN 8.9)."""
    if isinstance(inputs, dict) and "workers" in inputs:
        return {k: v for k, v in inputs.items() if k != "workers"}
    return inputs


# ----------------------------------------------------------------------------- the case

def nominal_of(design: dict, ml: dict | None, env: dict, flight_values: dict) -> dict:
    """What the table shows as each parameter's nominal value, and what the relative defaults are relative to."""
    from ..flight import project_adapter as pa
    cfg = ((flight_values or {}).get("configuration") or {}).get("id")
    link, mp, _ = pa.link_and_mass(design, ml, cfg)
    th = link["thrust"]
    imp = sum(0.5 * (float(th[i][1]) + float(th[i - 1][1])) * (float(th[i][0]) - float(th[i - 1][0])) for i in range(1, len(th)))
    from ..recovery.module import devices_of
    devs = devices_of(design, cfg, None)
    lv = env["wind"]["levels"]
    return {"structure_mass_kg": float(mp["structure"]["mass_kg"]), "length_m": float(mp["length_m"]),
            "wind_speed": [f"{x['speed_m_s']:.3g} m/s at {x['height_agl_m']:.4g} m" for x in lv] or ["calm"],
            "wind_direction": [f"{x['from_deg']:.4g} deg at {x['height_agl_m']:.4g} m" for x in lv] or ["calm"],
            "thrust_scale": f"{imp:.5g} N s", "burn_time": f"{float(th[-1][0]):.4g} s", "drag_scale": "aerodynamics' Cd(Mach)",
            "structure_mass": f"{float(mp['structure']['mass_kg']):.4g} kg", "structure_cg": f"{float(mp['structure']['cg_m'][0]):.4g} m",
            "rail_inclination": f"{float(env['rail']['inclination_deg']):.4g} deg", "rail_heading": f"{float(env['rail']['heading_deg']):.4g} deg",
            "fin_cant": "each fin set's cant",
            "chute_cd": [f"{d['name']}: Cd S {float(d['cda_m2']):.3g} m2" for d in devs] or ["no device"],
            "chute_delay": [f"{d['name']}: {float(d.get('delay_s') or 0.0):.3g} s" for d in devs] or ["no device"],
            "device_ids": [d["id"] for d in devs], "configuration": cfg}


def build_case(upstream: dict, inputs: McInputs) -> dict:
    """MC-02: everything a run needs (rocketstudio.mc.runner), from the solved upstream modules."""
    from ..core.modules import ModuleError
    fv = upstream.get("flight") or {}
    if not isinstance(fv.get("flown_inputs"), dict):
        raise ModuleError("FLIGHT_BEFORE_T16", "the flight result does not say which inputs it was flown with",
                          "it was solved before the Monte Carlo existed", "run the flight again", "flight")
    design = (upstream.get("design") or {}).get("design")
    if not isinstance(design, dict):
        raise ModuleError("NO_DESIGN_RESULT", "the design result carries no rocket", fix="solve the design again", field="design")
    env = {k: v for k, v in (upstream.get("environment") or {}).items() if k != "profile"}
    ml, aero = upstream.get("motor_library"), upstream.get("aero")
    nom = nominal_of(design, ml, env, fv)
    finp = copy.deepcopy(fv["flown_inputs"])
    finp["failure"] = {**(finp.get("failure") or {}), "enabled": False}
    rows = P.resolve({k: v.model_dump(mode="python") for k, v in (inputs.parameters or {}).items()}, nom)
    case = {"version": 1, "seed": int(inputs.seed), "engine": finp.get("engine", "6dof"), "rows": rows, "design": design, "ml": ml,
            "aero": aero, "env": env, "flight_inputs": finp, "device_ids": nom["device_ids"], "n_layers": len(env["wind"]["levels"])}
    _t21_case(case, upstream, inputs)
    return runner._plain(case)


def _t21_case(case: dict, upstream: dict, inputs: McInputs) -> None:
    """T21 (MC-06, MC-07): motor rows, the motor block, the design (Latin hypercube, correlation). Nothing is added for a
    Monte Carlo with T16's settings, so its case, key and runs stay T16's (verify_T21 D1)."""
    from ..core.modules import ModuleError
    from . import design as D
    from . import propulsion as PR
    motor_corr = None
    if inputs.propulsion is not None and inputs.propulsion.on:
        ins = (upstream.get("_inputs") or {}).get("solid")
        given = inputs.propulsion.model_dump(mode="python")
        mrows, motor_corr, notes = PR.rows(upstream.get("test_data"), ins, upstream.get("solid"), given)
        case["motor_notes"] = notes
        if mrows:
            case["rows"] = case["rows"] + mrows
            if any(r["on"] for r in mrows):
                blk = PR.case_block(ins, upstream.get("solid") or {})
                rr = next((r for r in mrows if r["id"] == "motor_rate"), None)
                if rr is not None:
                    blk["x_ref_Pa"] = rr["x_ref_Pa"]
                case["propulsion"] = blk
    if motor_corr and case.get("propulsion"):
        on = {r["id"]: r for r in case["rows"] if r["id"].startswith("motor_") and r.get("on")}
        ids = [i for i in motor_corr["ids"] if i in on]
        if len(ids) >= 2:
            idx = [motor_corr["ids"].index(i) for i in ids]
            import numpy as np
            Pm = np.asarray(motor_corr["pearson"], dtype=float)[np.ix_(idx, idx)]
            case["motor_block"] = {"ids": ids, "pearson": Pm.tolist(), "L": D._sqrt_psd(Pm).tolist(), "sd": [float(on[i]["sd"]) for i in ids],
                                   "lo": [on[i].get("min_delta") for i in ids], "hi": [on[i].get("max_delta") for i in ids],
                                   "from": motor_corr.get("from")}
    user_corr = inputs.correlation.model_dump(mode="python") if inputs.correlation is not None and inputs.correlation.ids else None
    corr = user_corr
    cols = D.columns(case["rows"], case["n_layers"], case["device_ids"])
    try:
        D.check_block(corr, (case.get("motor_block") or {}).get("ids"))
        D.validate(corr, cols)
    except D.DesignError as exc:
        raise ModuleError(exc.code, exc.message, exc.why, exc.fix, "correlation") from None
    samp = inputs.sampling or "random"
    if samp == "lhs" or corr:
        spec = {"kind": "matrix", "N": int(inputs.runs), "sampling": samp, "correlation": corr}
        spec["key"] = runner.case_key({"rows": case["rows"], "seed": case["seed"], "n_layers": case["n_layers"],
                                       "device_ids": case["device_ids"], "mc_design": spec, "motor_block": case.get("motor_block")})
        case["mc_design"] = spec


# ----------------------------------------------------------------------------- runs <-> values

def records_from_values(values: dict | None) -> dict[int, dict]:
    """The runs a stored result holds, by index (resume and extend)."""
    if not values or "runs" not in values:
        return {}
    R = values["runs"]
    out = {}
    for j, i in enumerate(R["index"]):
        ok = bool(R["ok"][j])
        out[int(i)] = {"index": int(i), "ok": ok, "run_s": R["run_s"][j], "error": R["error"][j], "redraws": R["redraws"][j],
                       "sensor_seed": R["sensor_seed"][j], "attempts": R["attempts"][j],
                       "out": {k: R["out"][k][j] for k in R["out"]} if ok else None,
                       "sample": {k: R["sample"][k][j] for k in R["sample"]} if R["sample"] else None}
        if out[int(i)]["sample"] is not None:
            out[int(i)]["sample"] = {k: v for k, v in out[int(i)]["sample"].items() if v is not None}
    return out


def _columns(records: dict[int, dict]) -> dict:
    idx = sorted(records)
    keys = sorted({k for r in records.values() for k in (r.get("sample") or {})})
    return {"index": idx, "ok": [bool(records[i].get("ok")) for i in idx], "run_s": [records[i].get("run_s") for i in idx],
            "error": [records[i].get("error") if not records[i].get("ok") else None for i in idx],
            "redraws": [int(records[i].get("redraws") or 0) for i in idx], "sensor_seed": [records[i].get("sensor_seed") for i in idx],
            "attempts": [int(records[i].get("attempts") or 0) for i in idx],
            "out": {k: [((records[i].get("out") or {}).get(k) if records[i].get("ok") else None) for i in idx] for k in runner.OUT_KEYS},
            "sample": {k: [(records[i].get("sample") or {}).get(k) for i in idx] for k in keys}}


def _nominal_map(fv: dict) -> dict:
    s = (fv.get("series") or {})
    V = s.get("vars") or {}
    xs, ys = V.get("x_east") or [], V.get("y_north") or []
    n = len(xs)
    step = max(1, math.ceil(n / TRACK_MAX)) if n else 1
    track = [[xs[i], ys[i]] for i in range(0, n, step) if xs[i] is not None and ys[i] is not None]
    if n and (n - 1) % step and xs[-1] is not None and ys[-1] is not None:
        track.append([xs[-1], ys[-1]])
    fm = []
    for m in ((fv.get("failure") or {}).get("modes") or []):
        if m.get("applies") is False:
            continue
        fm.append({"id": m.get("id"), "title": m.get("title"), "impact_6dof_m": (m.get("6dof") or {}).get("impact_m"),
                   "impact_3dof_m": (m.get("3dof") or {}).get("impact_m"), "speed_6dof_m_s": (m.get("6dof") or {}).get("impact_speed_m_s")})
    land = fv.get("landing") or {}
    return {"track": track, "landing_m": [land.get("x_m"), land.get("y_m")], "apogee_m": fv.get("apogee_m"), "failure": fm,
            "summary": {k: (fv.get("summary") or {}).get(k) for k in runner.OUT_KEYS}}


def method(engine: str, rocketpy_version: str | None) -> dict:
    from ..flight import module as fm
    m6 = fm.METHOD_6DOF
    return {"name": "Monte Carlo: every run is the project's flight (T15) with dispersed inputs",
            "engine": (f"RocketPy 6-DOF ({rocketpy_version or '1.14.0'})" if engine == "6dof" else "our 3-DOF (fast estimate)"),
            "sampling": "independent draws, one stream per run and parameter (PCG64); per-run seed = hash(master seed, run index)",
            "statistics": "sample mean and standard deviation (n - 1), linear percentiles; ellipses of Mahalanobis radius 1, 2, 3 "
                          "and 2.4477 from the landing points' own mean and covariance (2-D Gaussian: 39.35, 86.47, 98.89, 95 %)",
            "effects_left_out": [x for x in m6["effects_left_out"] if "dispersion" not in x],
            "known_issues": list(m6["known_issues"]) if engine == "6dof" else []}


def assemble(case: dict, records: dict[int, dict], n: int, *, cancelled: bool = False, wall_s: float | None = None,
             workers: int | None = None, lost: list | None = None, fv: dict | None = None, rocketpy_version: str | None = None) -> dict:
    """MC-03, MC-08: the result values from the runs (by index; runs >= n are not counted)."""
    rec = {i: r for i, r in records.items() if i < n}
    ok = [rec[i] for i in sorted(rec) if rec[i].get("ok")]
    col = _columns(rec)
    st = {k: stats.table([(r["out"] or {}).get(k) for r in ok]) for k in STATS_KEYS}
    xy = [[r["out"]["landing_x_m"], r["out"]["landing_y_m"]] for r in ok
          if r["out"].get("landing_x_m") is not None and r["out"].get("landing_y_m") is not None]
    hist = {k: stats.histogram([(r["out"] or {}).get(k) for r in ok]) for k in HIST_KEYS}
    conv = stats.convergence([r["out"].get("apogee_agl_m") for r in ok], [r["out"].get("landing_distance_m") for r in ok])
    failed = [{"index": i, "error": rec[i].get("error")} for i in sorted(rec) if not rec[i].get("ok")]
    warns = []
    if failed:
        warns.append(f"{len(failed)} of {len(rec)} runs failed (their numbers are left out of the statistics): "
                     + "; ".join(f"run {f['index']}: {f['error']}" for f in failed[:3]))
    if len(rec) < n:
        warns.append(f"{len(rec)} of {n} runs flown" + (" (cancelled: resume to fly the rest)" if cancelled else ""))
    if not case["env"]["wind"]["levels"] and any(r.get("on") and r["id"].startswith("wind") for r in case["rows"]):
        warns.append("the wind table is calm: the wind dispersion has nothing to scale or turn (add the site's wind)")
    red = sum(int(r.get("redraws") or 0) for r in rec.values())
    if red:
        warns.append(f"{red} draws gave an impossible factor (0 or below) and were drawn again (truncated distributions)")
    if case.get("engine") == "3dof":
        warns.append("the flight engine is our 3-DOF (fast estimate): set the 6-DOF engine on the Flight page for the full model")
    ell = stats.ellipses(xy) if len(xy) >= 3 else None
    times = [float(r.get("run_s") or 0.0) for r in ok]
    rows = []
    for r in case["rows"]:
        rows.append({**r, "spread": P.spread_text(r)})
    return {
        "runs_requested": int(n), "runs_done": len(rec), "runs_ok": len(ok), "complete": len(rec) >= n and not cancelled,
        "cancelled": bool(cancelled), "seed": int(case["seed"]), "case_key": runner.case_key(case), "engine": case.get("engine", "6dof"),
        "parameters": rows, "runs": col, "stats": st, "landing": ell, "histograms": hist, "convergence": conv,
        "failed": failed, "nominal": _nominal_map(fv or {}), "method": method(case.get("engine", "6dof"), rocketpy_version),
        "timing": {"wall_s": wall_s, "workers": workers, "per_run_median_s": (sorted(times)[len(times) // 2] if times else None),
                   "lost": list(lost or [])},
        "network": {"attempts": sum(int(r.get("attempts") or 0) for r in rec.values()), "flights": len(rec)},
        "warnings": warns,
    }


# ----------------------------------------------------------------------------- read-time checks (MC-05, FLT-18, UX-C19)

def field_check(values: dict | None, field: list | None, require: str = "3sigma") -> dict:
    """MC-05: which ellipses fit in the launch field (a polygon of metres East and North of the pad), the verdict for the
    required one (pass when it fits, warn when it does not), and the share of the runs that landed inside."""
    if not field:
        return {"verdict": "na", "why": "no launch field drawn: draw its boundary on the landing map", "require": require}
    ok, why = stats.simple_polygon(field)
    if not ok:
        return {"verdict": "na", "why": f"the field boundary is not a simple polygon: {why}", "require": require}
    ell = (values or {}).get("landing")
    if not ell or ell.get("degenerate") or not ell.get("ellipses"):
        return {"verdict": "na", "why": "no landing ellipses yet: run the Monte Carlo", "require": require}
    rows = []
    for e in ell["ellipses"]:
        f = stats.field_fit(field, ell["mean"], ell["cov"], e["r"])
        rows.append({"key": e["key"], "label": e["label"], **f})
    req = next((r for r in rows if r["key"] == require), rows[-2])
    R = (values or {}).get("runs") or {}
    xs, ys = (R.get("out") or {}).get("landing_x_m") or [], (R.get("out") or {}).get("landing_y_m") or []
    pts = [[x, y] for x, y in zip(xs, ys) if x is not None and y is not None]
    inside = stats.inside_mask(pts, field) if pts else []
    n_in = int(sum(bool(b) for b in inside))
    lab = req["label"]
    verdict = "pass" if req["fits"] else "warn"
    why = (f"the {lab} ellipse fits inside the field ({req['margin_m']:.0f} m to the nearest edge)" if req["fits"]
           else f"the {lab} ellipse does not fit inside the field (it crosses the boundary by {-req['margin_m']:.0f} m)")
    return {"verdict": verdict, "why": why, "require": require, "ellipses": rows, "landed_inside": n_in, "landed": len(pts),
            "landed_inside_share": (n_in / len(pts)) if pts else None}


def three_sigma_apogee(values: dict | None) -> float | None:
    """FLT-18: the Monte Carlo 3-sigma apogee, mean + 3 sd of the runs' apogees (PLAN 8.8 "checked against nominal and Monte
    Carlo 3-sigma apogee")."""
    t = ((values or {}).get("stats") or {}).get("apogee_agl_m") or {}
    if t.get("mean") is None or t.get("sd") is None:
        return None
    return float(t["mean"]) + 3.0 * float(t["sd"])


def card_sigmas(values: dict | None) -> dict:
    """UX-C19: for each Flight summary card, the Monte Carlo sd and the runs' values (for the hover histogram)."""
    out = {}
    if not values or "stats" not in values:
        return out
    R = values.get("runs") or {}
    for card, k in CARD_KEYS.items():
        t = values["stats"].get(k) or {}
        if t.get("sd") is None:
            continue
        samples = [v for v, ok in zip((R.get("out") or {}).get(k) or [], R.get("ok") or []) if ok and v is not None]
        out[card] = {"key": k, "sigma": t["sd"], "mean": t["mean"], "n": t["n"], "samples": samples}
    return out


# ----------------------------------------------------------------------------- solve

def solve(inputs: Any, upstream: dict, settings: dict, ctx: Any):
    """MC-01..MC-03, MC-08 through the pipeline. The runs fly on ctx.mc_runner (the sidecar's warm pool, or a tool's pool)
    when the context has one, else here, one after another. ctx.mc_previous: runs of an earlier result of the same case
    (resume, extend); ctx.mc_cancel: an Event that stops the Monte Carlo and keeps what it has flown.
    T21: the auto-stop (MC-09) watches the runs in index order and drains the pool at the stop; the variance split by source
    (MC-06); the sensitivity runs (MC-04) after the Monte Carlo's own."""
    from ..core.modules import SolverOutput
    from . import autostop
    inp = inputs if isinstance(inputs, McInputs) else McInputs.model_validate(inputs or {})
    case = build_case(upstream, inp)
    flying = (case["flight_inputs"] or {}).get("plugins") or []               # T32a (FLT-16)
    if flying and getattr(ctx, "mc_runner", None) is None:                 # the runs fly in this process: only if it may run plugins
        from ..flight.module import PluginRef
        from ..plugins.host import ready
        ready([PluginRef.model_validate(r) for r in flying])
    key = runner.case_key(case)
    prev = getattr(ctx, "mc_previous", None) or {}
    n = int(inp.runs)
    records = {i: r for i, r in prev.items() if i < n} if getattr(ctx, "mc_previous_key", None) == key else {}
    cancel = getattr(ctx, "mc_cancel", None) or threading.Event()
    lock = threading.Lock()
    t0 = time.perf_counter()
    reused = len(records)
    cfg = autostop.settings(inp.auto_stop.model_dump(mode="python") if inp.auto_stop is not None else None)
    watch = autostop.Watch(cfg) if cfg else None
    drain = runner.drain_event(key) if cfg else None
    if watch is not None:
        for i in sorted(records):
            if watch.feed(records[i]):
                break
        if watch.stop:
            drain.set()
    todo = [i for i in range(n) if i not in records and not (watch is not None and watch.stop and i >= watch.stop[1])]

    def on_result(r: dict) -> None:
        with lock:
            if watch is not None and watch.stop and int(r["index"]) >= watch.stop[1]:
                return                                          # flown after the stop: not kept (MC-09)
            records[int(r["index"])] = r
            k = len(records)
            if watch is not None and not watch.stop and watch.feed(r):
                drain.set()
        cb = getattr(ctx, "mc_on_result", None)
        if cb:
            cb(r, k, n)
        if ctx is not None and hasattr(ctx, "progress"):
            el = time.perf_counter() - t0
            done_now = k - reused
            eta = el / done_now * (n - k) if done_now > 0 else None
            ctx.progress(min(k / n, 0.999) if inp.sensitivity is not None and inp.sensitivity.on else k / n,
                         f"{k} of {n} runs" + (f" · about {eta / 60:.1f} min left" if eta and eta >= 60 else
                                               f" · about {eta:.0f} s left" if eta is not None else ""))
        if ctx is not None and getattr(ctx, "cancelled", False):
            cancel.set()

    run = getattr(ctx, "mc_runner", None)
    st: dict = {}
    try:
        if todo:
            if run is not None:
                st = run(case, todo, on_result, cancel) or {}
            else:
                runner.run_serial(case, todo, on_result, cancel)
    finally:
        if drain is not None:
            runner.drain_done(key)
    stop = watch.stop if watch is not None else None
    n_kept = stop[1] if stop else n
    if stop:
        records = {i: r for i, r in records.items() if i < n_kept}
    workers = getattr(ctx, "mc_workers", None) if run is not None else 0
    from ..flight.module import engines as _fe
    v = assemble(case, records, n_kept, cancelled=cancel.is_set() and len(records) < n_kept, wall_s=time.perf_counter() - t0,
                 workers=workers, lost=st.get("lost"), fv=upstream.get("flight"), rocketpy_version=_fe().get("rocketpy"))
    v["timing"]["reused_runs"] = reused
    v["timing"]["watchdog_stops"] = int(st.get("watchdog") or 0)
    if flying:                                                             # the mark lives in the result, as in the flight's
        v["plugins"] = [{"name": p["name"], "sha256": p["sha256"], "mark": plugins.mark(p)} for p in flying]
        v["warnings"] += plugins.marks_of(v)
    _t21_values(v, case, inp, records, n, cfg, stop)
    if inp.sensitivity is not None and inp.sensitivity.on and not cancel.is_set():
        v["sensitivity"] = sensitivity_run(case, inp, ctx, cancel, (getattr(ctx, "mc_previous_values", None) or {}).get("sensitivity"))
        if v["sensitivity"].get("warnings"):
            v["warnings"] += v["sensitivity"]["warnings"]
    return SolverOutput(values=v, warnings=list(v["warnings"]))


def _t21_values(v: dict, case: dict, inp: McInputs, records: dict, cap: int, cfg: dict | None, stop) -> None:
    """T21 additions to the result (absent for a T16 Monte Carlo: verify_T21 D1)."""
    from . import autostop
    from . import propulsion as PR
    if cfg is not None:
        v["runs_requested"] = int(cap)
        v["autostop"] = autostop.mark(cfg, stop, cap)
        v["convergence"]["stop"] = {"k": stop[0], "runs": stop[1]} if stop else None
        v["complete"] = bool(stop) or v["complete"]
        if stop:
            v["warnings"] = [w for w in v["warnings"] if not w.endswith("runs flown") and " runs flown" not in w]
            v["warnings"].append(f"auto-stop: apogee and landing distance settled after {stop[0]} runs (band "
                                 f"{cfg['band'] * 100:g} %, run {stop[1]} of the cap {cap})")
    if case.get("mc_design"):
        d = case["mc_design"]
        v["mc_design"] = {"sampling": d.get("sampling", "random"), "correlation": d.get("correlation"), "N": d.get("N")}
        if d.get("sampling") == "lhs":
            v["method"]["sampling"] = ("Latin hypercube: one sample in each of N equal-probability strata of every input (ADR-021 "
                                       "decision 2)")
            if stop:
                v["warnings"].append("the Latin hypercube was built for the cap N; stopped early, the runs kept are not stratified")
        if d.get("correlation"):
            v["method"]["correlation"] = ("Iman-Conover rank correlation (van der Waerden scores, Cholesky correction); the marginals "
                                          "are unchanged (ADR-021 decision 3)")
    if case.get("motor_notes") is not None:
        v["motor_rows"] = {"rows": [r for r in case["rows"] if r["id"].startswith("motor_")], "notes": case["motor_notes"],
                           "block": {k: (case.get("motor_block") or {}).get(k) for k in ("ids", "pearson", "from")} if case.get("motor_block") else None}
        v["warnings"] += [f"motor rows: {x}" for x in case["motor_notes"]]
    ok = [records[i] for i in sorted(records) if records[i].get("ok")]
    sp = PR.split(ok)
    if sp:
        for o, b in sp.items():
            lab, unit = OUT_TEXT.get(o, (o, ""))
            b["text"] = PR.split_text(lab, unit, b, "motor")
        v["split"] = sp


OUT_TEXT = {"apogee_agl_m": ("apogee", "m"), "landing_distance_m": ("landing distance", "m"), "max_speed_m_s": ("max speed", "m/s"),
            "max_mach": ("max Mach", ""), "rail_exit_speed_m_s": ("rail-exit speed", "m/s"), "flight_time_s": ("flight time", "s")}
SENS_OUTPUTS = ("apogee_agl_m", "landing_distance_m", "max_speed_m_s", "max_mach", "rail_exit_speed_m_s", "min_stability_margin_cal",
                "flight_time_s", "impact_speed_m_s")


def sensitivity_case(case: dict, inp: McInputs) -> tuple[dict, list[list[str]]]:
    """The Sobol design's case (MC-04): the Monte Carlo's own case with design "sobol" (groups: rocketstudio.mc.design.groups)."""
    from . import design as D
    corr = (case.get("mc_design") or {}).get("correlation")
    cols = D.columns(case["rows"], case["n_layers"], case["device_ids"])
    from . import propulsion as PR
    mb = case.get("motor_block")
    groups = D.groups(cols, PR.merge_corr(corr, {"ids": mb["ids"], "matrix": mb["pearson"]} if mb else None))
    nb = int(inp.sensitivity.base_runs)
    c = {k: v for k, v in case.items() if k != "mc_design"}
    spec = {"kind": "sobol", "N": nb, "groups": groups, "correlation": corr}
    spec["key"] = runner.case_key({"rows": case["rows"], "seed": case["seed"], "n_layers": case["n_layers"],
                                   "device_ids": case["device_ids"], "mc_design": spec, "motor_block": mb})
    c["mc_design"] = spec
    return c, groups


def sensitivity_run(case: dict, inp: McInputs, ctx: Any, cancel: threading.Event, prev: dict | None) -> dict:
    """MC-04: fly the Sobol design and estimate the indices of every output (UX-MC4's tornado, table and scatter)."""
    from . import design as D
    from . import sobol
    sc, groups = sensitivity_case(case, inp)
    nb = int(inp.sensitivity.base_runs)
    names = ["+".join(g) for g in groups]
    total = nb * (len(groups) + 2)
    skey = runner.case_key(sc)
    recs: dict[int, dict] = {}
    if prev and prev.get("key") == skey:
        R = prev.get("runs") or {}
        for j, i in enumerate(R.get("index") or []):
            recs[int(i)] = {"index": int(i), "ok": bool(R["ok"][j]), "out": {o: R["out"][o][j] for o in R.get("out") or {}}}
    todo = [i for i in range(total) if i not in recs]
    lock = threading.Lock()
    t0 = time.perf_counter()

    def on_result(r: dict) -> None:
        with lock:
            recs[int(r["index"])] = {"index": int(r["index"]), "ok": bool(r.get("ok")),
                                     "out": {o: (r.get("out") or {}).get(o) for o in SENS_OUTPUTS} if r.get("ok") else {}}
            k = len(recs)
        if ctx is not None and hasattr(ctx, "progress"):
            el = time.perf_counter() - t0
            ctx.progress(min(0.999, k / total), f"sensitivity: {k} of {total} runs" + (f" · about {el / max(k - (total - len(todo)), 1) * (total - k):.0f} s left" if k < total else ""))
        if ctx is not None and getattr(ctx, "cancelled", False):
            cancel.set()

    run = getattr(ctx, "mc_runner", None)
    if todo:
        if run is not None:
            run(sc, todo, on_result, cancel)
        else:
            runner.run_serial(sc, todo, on_result, cancel)
    warns = []
    if len(recs) < total:
        warns.append(f"sensitivity: {len(recs)} of {total} runs flown (cancelled); the indices use the complete base rows only")
    outs = sobol.from_runs(recs, nb, names, SENS_OUTPUTS, bootstrap=int(inp.sensitivity.bootstrap), seed=int(case["seed"]))
    failed = sum(1 for r in recs.values() if not r["ok"])
    if failed:
        warns.append(f"sensitivity: {failed} of {len(recs)} runs failed; their base rows are left out")
    cols, VA, _ = D.cached("sa|" + sc["mc_design"]["key"], lambda: D.matrix(sc["rows"], int(sc["seed"]), nb, sc["n_layers"],
                                                                          sc["device_ids"], corr=sc["mc_design"]["correlation"], tag="sobol-A|",
                                                                          block=sc.get("motor_block")))
    scatter_x = {D.col_key(p, it): [float(x) for x in VA[:, c]] for c, (p, it, _) in enumerate(cols)}
    idx = sorted(recs)
    runs = {"index": idx, "ok": [recs[i]["ok"] for i in idx], "out": {o: [recs[i]["out"].get(o) for i in idx] for o in SENS_OUTPUTS}}
    dropped = max((b.get("dropped") or 0) for b in outs.values()) if outs else nb
    import hashlib
    import json as _json
    dig = hashlib.sha256(_json.dumps([runs, outs], sort_keys=True, separators=(",", ":"), allow_nan=True).encode()).hexdigest()
    return {"key": skey, "N": nb, "runs_total": total, "runs_done": len(recs), "groups": groups, "inputs": names,
            "outputs": outs, "level": sobol.LEVEL, "bootstrap": int(inp.sensitivity.bootstrap), "dropped": int(dropped),
            "estimators": sobol.ESTIMATORS, "scatter": {"x": scatter_x, "columns": [{"key": D.col_key(p, it), "input": p,
                                                                                         "group": next(nm for g, nm in zip(groups, names) if p in g)}
                                                                                        for p, it, _ in cols]},
            "runs": runs, "digest": dig, "warnings": warns,
            "method": "Sobol indices (Saltelli 2010 first order, Jansen 1999 total) from N (k + 2) flights of the Monte Carlo's "
                      "inputs; inputs joined by a correlation form one group; 95 % percentile bootstrap intervals (ADR-021 decision 1)"}


def engines() -> dict[str, str]:
    from ..flight.module import engines as fe
    return fe()


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, McInputs, engines, task="T16", hash_view=hash_view)
