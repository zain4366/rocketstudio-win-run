"""run_T14: Recovery and safety-check measurements (T14). Called by tools/run_T14.ps1, one stage at a time.

Stages
  env      versions of the engine venv                                             -> results/T14/env.json
  engine   every engine measurement verify_T14 reads: the worked examples (V-REC-01..03), layered drift vs the single-layer
           limit, deployment events, opening shock, cord, landing energy, charges and shear pins, every limit moving its
           verdict, byte identity, carry-overs (providers, dependencies, pipeline, .ork fields), stale propagation
                                                                                   -> results/T14/engine.json
  report   metrics (code hash) and a summary                                       -> results/T14/metrics.json, summary.md

Every result file says where it was measured: "laptop" only when ROCKET_T14_SOURCE says so (run_T14.ps1 sets it); any other
source is a dry run and never counts.

Usage:  python tools/run_T14.py <stage>
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import platform
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T14"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests" / "unit"))
sys.path.insert(0, str(ROOT / "tools"))

SOURCE = os.environ.get("ROCKET_T14_SOURCE", "cloud-dry-run")

# Everything T14's measured numbers depend on (verify_T14 H1). The page run depends on the whole shell, so every UI file is
# in; the engine side on recovery, the environment, the 3-DOF, design, aero, core, the routes and the session.
HASHED = ["engine/rocketstudio/recovery/*.py", "engine/rocketstudio/flight/environment.py", "engine/rocketstudio/flight/fast3dof.py",
          "engine/rocketstudio/flight/atmosphere.py", "engine/rocketstudio/design/*.py", "engine/rocketstudio/aero/*.py",
          "engine/rocketstudio/motors/module.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/api/*.py",
          "engine/rocketstudio/io/project_file.py", "engine/tests/unit/test_recovery_*.py", "engine/tests/unit/test_flight_environment*.py",
          "engine/tests/unit/test_api_recovery*.py", "engine/tests/unit/t14_helpers.py", "engine/tests/data/projects/*.rocketstudio",
          "data/recovery/*.json", "validation/cases/V-REC-*/*", "app/sidecar/rocketstudio-sidecar.spec", "app/ui/shell/index.html",
          "app/ui/shell/js/*.js", "app/ui/shell/js/*/*.js", "app/ui/shell/css/*.css", "tools/run_T14.py", "tools/t14/*.cjs", "tools/t14/*.ps1"]


def code_hash() -> str:
    """Hash of everything T14's measured numbers depend on (verify_T14 H1). POSIX path order, LF."""
    files = sorted({f for p in HASHED for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def jload(p: Path):
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_clean(v) for v in o]
    if hasattr(o, "item"):
        return _clean(o.item())
    return o


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(_clean(obj), indent=1, ensure_ascii=False, default=str, allow_nan=False) + "\n", encoding="utf-8")


def now() -> str:
    return __import__("datetime").datetime.now().isoformat(timespec="seconds")


def rel(a: float, b: float) -> float:
    return abs(a - b) / max(abs(b), 1e-300)


# ----------------------------------------------------------------------------- env

def stage_env() -> int:
    from importlib.metadata import version
    vs = {}
    for d in ("numpy", "scipy", "pydantic", "pytest"):
        try:
            vs[d] = version(d)
        except Exception:  # noqa: BLE001
            vs[d] = None
    env = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(), "versions": vs, "date": now()}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    return 0


# ----------------------------------------------------------------------------- engine parts

def m_worked() -> dict:
    from rocketstudio.recovery import cases
    rows = []
    for cid in ("V-REC-01", "V-REC-02", "V-REC-03"):
        rows += cases.run(cid)
    ex = cases.extras()
    return {"rows": rows, **ex}


def _devices(kind: str) -> list[dict]:
    drogue = {"id": "d", "name": "Drogue", "kind": "parachute", "cda_m2": 0.8 * math.pi * 0.3 ** 2 / 4, "event": "apogee", "altitude_m": 0.0, "delay_s": 1.0}
    main = {"id": "m", "name": "Main", "kind": "parachute", "cda_m2": 0.8 * math.pi * 1.2 ** 2 / 4, "event": "altitude", "altitude_m": 200.0, "delay_s": 0.0}
    if kind == "single":
        return [dict(main, event="apogee", delay_s=0.5)]
    if kind == "dual":
        return [drogue, main]
    return [dict(drogue, event="launch", delay_s=25.0), main]


def m_drift() -> dict:
    """verify_T14 D1: a uniform table of 6 levels vs one level (equal), wind drift vs W x T (equal), a sheared table's layers."""
    from rocketstudio.flight.atmosphere import wind_uv
    from rocketstudio.flight.environment import Profile
    from rocketstudio.recovery import events
    start = {"t_s": 20.0, "x_m": 30.0, "y_m": -10.0, "z_asl_m": 1400.0, "vx": 12.0, "vy": 5.0, "vz": 0.0, "v_est": 0.0}
    elev = 200.0
    lv = lambda rows: [{"height_agl_m": h, "speed_m_s": s, "from_deg": f} for h, s, f in rows]  # noqa: E731
    out = []
    for kind, (W, F) in (("single", (7.0, 250.0)), ("dual", (11.0, 300.0)), ("timer", (4.5, 90.0))):
        hs = (0.0, 100.0, 300.0, 600.0, 900.0, 1500.0)
        one = Profile(lv([(0.0, W, F)]), elev)
        many = Profile(lv([(h, W, F) for h in hs]), elev)
        r1 = events.descend(start, 2.0, _devices(kind), 0.004, one, elev, [0.0])
        rn = events.descend(start, 2.0, _devices(kind), 0.004, many, elev, list(hs))
        u, v = wind_uv(W, F)
        uni = max(rel(rn["landing"]["x_m"], r1["landing"]["x_m"]), rel(rn["landing"]["y_m"], r1["landing"]["y_m"]),
                  rel(rn["descent_time_s"], r1["descent_time_s"]), rel(rn["wind_drift_m"][0], r1["wind_drift_m"][0]),
                  rel(rn["wind_drift_m"][1], r1["wind_drift_m"][1]))
        wt = 0.0
        for r in (r1, rn):
            T = r["descent_time_s"]
            wt = max(wt, rel(r["wind_drift_m"][0], u * T) if abs(u * T) > 1e-9 else abs(r["wind_drift_m"][0]),
                     rel(r["wind_drift_m"][1], v * T) if abs(v * T) > 1e-9 else abs(r["wind_drift_m"][1]))
        sh_rows = [(0.0, 3.0, 270.0), (100.0, 6.0, 260.0), (300.0, 9.0, 250.0), (600.0, 12.0, 240.0), (900.0, 14.0, 235.0), (1500.0, 15.0, 230.0)]
        sh = events.descend(start, 2.0, _devices(kind), 0.004, Profile(lv(sh_rows), elev), elev, [h for h, _, _ in sh_rows])
        s1 = events.descend(start, 2.0, _devices(kind), 0.004, Profile(lv(sh_rows[:1]), elev), elev, [0.0])
        tot = math.hypot(*sh["wind_drift_m"])
        lsum = [sum(L["drift_m"][0] for L in sh["layers"]), sum(L["drift_m"][1] for L in sh["layers"])]
        out.append({"name": f"{kind} deployment, wind {W:g} m/s from {F:g} deg", "deploy": "dual" if kind == "timer" else kind, "kind": kind,
                    "levels": len(hs), "uniform_vs_single_rel": uni, "wind_drift_vs_WT_rel": wt, "descent_time_s": r1["descent_time_s"],
                    "wind_drift_m": r1["wind_drift_m"],
                    "sheared": {"levels": len(sh_rows), "layers_sum_vs_total_rel": max(rel(lsum[0], sh["wind_drift_m"][0]), rel(lsum[1], sh["wind_drift_m"][1])),
                                "differs_from_single_rel": abs(tot - math.hypot(*s1["wind_drift_m"])) / max(math.hypot(*s1["wind_drift_m"]), 1e-9),
                                "layers": sh["layers"], "wind_drift_m": sh["wind_drift_m"]}})
    return {"cases": out}


def _compute(design, ml=None, env=None, rec=None):
    from t14_helpers import compute
    return compute(design, ml, env, rec)


def m_events() -> dict:
    """verify_T14 E1: every event kind on its definition; dual and single; the .ork deploy fields."""
    import numpy as np
    from rocketstudio.flight.fast3dof import simulate
    from rocketstudio.recovery import module as rm
    from t14_helpers import env_inputs, ml_inputs, rocket
    rows = []
    r = _compute(rocket(dual=True, drogue_event="apogee", drogue_delay_s=1.5))
    ev = {e["name"]: e for e in r["events"]["devices"]}
    rows.append({"event": "apogee", "delay_s": 1.5, "t_s": ev["Drogue"]["t_s"], "expected_t_s": r["ascent"]["apogee_time_s"] + 1.5,
                 "err_s": abs(ev["Drogue"]["t_s"] - r["ascent"]["apogee_time_s"] - 1.5)})
    rows.append({"event": "altitude", "set_m": 150.0, "altitude_agl_m": ev["Main"]["altitude_agl_m"], "err_m": abs(ev["Main"]["altitude_agl_m"] - 150.0)})
    r = _compute(rocket(dual=True, drogue_event="launch", drogue_delay_s=15.0))
    ev = {e["name"]: e for e in r["events"]["devices"]}
    rows.append({"event": "launch", "label": "timer after lift-off", "delay_s": 15.0, "t_s": ev["Drogue"]["t_s"], "err_s": abs(ev["Drogue"]["t_s"] - 15.0)})
    d = rocket(dual=True, drogue_event="ejection")
    r = _compute(d, ml_inputs(d, delay=4.0))
    ev = {e["name"]: e for e in r["events"]["devices"]}
    rows.append({"event": "ejection", "motor_delay_s": 4.0, "t_s": ev["Drogue"]["t_s"], "expected_t_s": r["ascent"]["burnout_time_s"] + 4.0,
                 "err_s": abs(ev["Drogue"]["t_s"] - r["ascent"]["burnout_time_s"] - 4.0)})
    d = rocket(dual=True, drogue_event="accelerometer")
    r = _compute(d)
    ev = {e["name"]: e for e in r["events"]["devices"]}
    acc = {"event": "accelerometer", "vertical_t_s": ev["Drogue"]["t_s"], "apogee_t_s": r["ascent"]["apogee_time_s"],
           "vertical_err_s": abs(ev["Drogue"]["t_s"] - r["ascent"]["apogee_time_s"])}
    cap = rm.capture_ascent_input(True)
    rt = _compute(d, env=env_inputs(inclination_deg=75.0))
    fin = cap["ascent_input"]
    rm.capture_ascent_input(False)
    tr = simulate(fin, keep_trajectory=True).trajectory
    t, z, V = np.asarray(tr["t_s"]), np.asarray(tr["z_m"]), np.asarray(tr["speed_m_s"])
    # independent: sin(gamma) from central differences, the integral by the trapezoid rule (numpy's own)
    dz = np.gradient(z, t)
    sg = np.where(V > 1e-9, np.clip(dz / np.maximum(V, 1e-9), -1.0, 1.0), 1.0)
    integral = float(np.trapezoid(1.0 - sg, t)) if hasattr(np, "trapezoid") else float(np.trapz(1.0 - sg, t))
    v_ind = float(V[-1]) - 9.80665 * integral
    evt = {e["name"]: e for e in rt["events"]["devices"]}
    ve = rt["ascent"]["accel_v_est_apogee_m_s"]
    after = evt["Drogue"]["t_s"] > rt["ascent"]["apogee_time_s"]
    acc.update(tilted_inclination_deg=75.0, tilted_v_est_apogee_m_s=ve, tilted_v_est_independent_m_s=v_ind, tilted_v_est_err_m_s=abs(ve - v_ind),
               tilted_t_s=evt["Drogue"]["t_s"], tilted_apogee_t_s=rt["ascent"]["apogee_time_s"], tilted_after_apogee=after,
               tilted_side_consistent=(after == (ve > 0)))
    rows.append(acc)
    dual = _compute(rocket(dual=True, main_altitude_m=150.0))
    ev = {e["name"]: e for e in dual["events"]["devices"]}
    single = _compute(rocket(dual=False))
    evs = {e["name"]: e for e in single["events"]["devices"]}
    # .ork: the test file's parachute deploys at apogee + 1.5 s, and at 150 m in configuration c2
    from rocketstudio.design import ork
    from test_design_ork_presets import ork_bytes
    od = ork.import_ork(ork_bytes(), "t14.ork")
    design = {k: od[k] for k in ("schema", "rocket", "configurations", "source")}
    devs_c2 = rm.devices_of(design, "c2", None)
    devs_x = rm.devices_of(design, "zz", None)
    reaches = bool(devs_c2) and devs_c2[0]["event"] == "altitude" and devs_c2[0]["altitude_m"] == 150.0 and devs_x[0]["event"] == "apogee" \
        and devs_x[0]["delay_s"] == 1.5
    ork_flight = None
    try:
        from t14_helpers import ml_inputs as mli
        ro = _compute(design, mli(design))
        e0 = ro["events"]["devices"][0]
        ork_flight = {"t_s": e0["t_s"], "apogee_t_s": ro["ascent"]["apogee_time_s"], "err_s": abs(e0["t_s"] - ro["ascent"]["apogee_time_s"] - 1.5)}
        reaches = reaches and ork_flight["err_s"] <= 1e-6
    except Exception as exc:  # noqa: BLE001 - reported; the mapping check above still decides
        ork_flight = {"error": f"{type(exc).__name__}: {exc}"}
    return {"rows": rows,
            "dual": {"drogue_at_apogee": abs(ev["Drogue"]["t_s"] - dual["ascent"]["apogee_time_s"]) <= 1e-6,
                     "main_at_altitude": abs(ev["Main"]["altitude_agl_m"] - 150.0) <= 1e-6, "deployment": dual["deployment"],
                     "timeline": dual["events"]["timeline"]},
            "single": {"chute_at_apogee": abs(evs["Main"]["t_s"] - single["ascent"]["apogee_time_s"]) <= 1e-6, "deployment": single["deployment"]},
            "ork": {"devices": len(devs_c2), "reaches_events": reaches, "c2": devs_c2, "other": devs_x, "flight": ork_flight}}


def m_opening_ke() -> tuple[dict, dict]:
    from rocketstudio.recovery import limits, opening, safety
    from t14_helpers import rocket
    r = _compute(rocket(dual=True))
    worst = 0.0
    for o in r["opening"]:
        if o["kind"] == "parachute":
            worst = max(worst, rel(o["fill_time_s"], o["fill_n"] * o["diameter_m"] / o["speed_m_s"]))
    from t14_helpers import env_inputs
    single = _compute(rocket(dual=False), env=env_inputs(inclination_deg=80.0))     # tilted: it deploys at the apogee's horizontal speed
    v = single["measures"]["main_deploy_m_s"]
    below = next(c for c in safety.evaluate(single["measures"], limits.resolve({"main_deploy_speed": {"max_m_s": v * 1.01}})) if c["id"] == "main_deploy_speed")
    above = next(c for c in safety.evaluate(single["measures"], limits.resolve({"main_deploy_speed": {"max_m_s": v * 0.99}})) if c["id"] == "main_deploy_speed")
    e = 0.5 * single["descent_mass_kg"] * v * v
    fb, eps, k = 4000.0, 0.15, 2.0
    lmin = opening.cord_min_length(e, fb, eps, k)
    cord = {"energy_J": e, "breaking_N": fb, "elongation": eps, "factor": k, "min_length_m": lmin,
            "peak_at_min_N": opening.cord_peak_force(e, fb, eps, lmin), "allowed_N": fb / k,
            "min_length_holds": abs(opening.cord_peak_force(e, fb, eps, lmin) - fb / k) <= 1e-9 * fb,
            "shorter_fails": opening.cord_peak_force(e, fb, eps, 0.9 * lmin) > fb / k}
    parts = r["landing"]["parts"]
    ke = {"parts": len(parts), "mass_sum_rel": rel(sum(p["mass_kg"] for p in parts), r["descent_mass_kg"]), "rows": parts,
          "vertical_m_s": r["landing"]["vertical_m_s"]}
    return ({"fill_time_rel": worst, "rows": r["opening"], "zipper": {"deploy_m_s": v, "below": below["verdict"] == "warn", "above": above["verdict"] == "warn",
                                                                      "why_above": above["why"]}, "cord": cord}, ke)


def m_pins() -> dict:
    from rocketstudio.recovery import charge, shearpins
    from t14_helpers import rocket
    d = rocket(dual=True)
    base = _compute(d)
    rec = {"joints": {j["tube_id"]: {"charge": {"pressure_Pa": 300000.0}} for j in base["joints"]}}
    r = _compute(d, rec=rec)
    rows = []
    for j in r["joints"]:
        p = j["pins"]
        rows.append({"name": j["name"], "feasible": p.get("feasible"), "count": p.get("count"), "n_min": p.get("n_min"), "n_max": p.get("n_max"),
                     "hold_margin": p.get("hold_margin"), "sep_margin": p.get("sep_margin"), "hold_factor": p.get("hold_factor"),
                     "sep_factor": p.get("sep_factor"), "hold_load_N": j["hold_load_N"], "eject_force_N": j["charge"]["force_N"],
                     "bp_g": j["charge"]["bp_g"], "label": j["charge"]["label"]})
    fmin, fmax = shearpins.env_factors()
    bad = shearpins.size_joint(900.0, 800.0, shearpins.load_pins()[0]["single_shear_N"], fmin, fmax)
    labels = {x["label"] for x in rows}
    return {"label": charge.LABEL if labels == {charge.LABEL} else sorted(labels), "joints": rows,
            "infeasible": {"flagged": bad["feasible"] is False and bool(bad["why"]), "count": bad["count"], "why": bad["why"]},
            "feasible_joints": sum(1 for x in rows if x["feasible"])}


FLIPS = {"stability": ("min_cal", "max_cal"), "rail_exit": ("min_m_s",), "thrust_weight": ("min",), "max_mach": ("warn_above", "ceiling"),
         "max_q": ("max_Pa",), "main_descent": ("min_m_s", "max_m_s"), "drogue_descent": ("min_m_s", "max_m_s"), "landing_ke": ("max_J",),
         "main_deploy_speed": ("max_m_s",), "altitude_ceiling": ("max_m",), "motor_class": ("max_class",)}


def m_limits() -> dict:
    """verify_T14 L1: each limit field moved across the measured value changes the verdict; moved back, it is restored."""
    from rocketstudio.design import live, mounts
    from rocketstudio.recovery import limits, safety
    from t14_helpers import ml_inputs, rocket
    d = rocket(dual=True)
    r = _compute(d)
    m = r["measures"]
    base_stored = {"motor_class": {"level": "L1"}}

    def verdict(stored, cid):
        return next(c for c in safety.evaluate(m, limits.resolve(stored)) if c["id"] == cid)["verdict"]

    val = {"stability": m["margin_cal"], "rail_exit": m["rail_exit_m_s"], "thrust_weight": m["thrust_weight"], "max_mach": m["max_mach"],
           "max_q": m["max_q_Pa"], "main_descent": m["main_descent_m_s"], "drogue_descent": m["drogue_descent_m_s"],
           "landing_ke": max(m["landing_ke_J"]), "main_deploy_speed": m["main_deploy_m_s"], "altitude_ceiling": m["apogee_m"]}
    out = {}
    for cid, fields in FLIPS.items():
        out[cid] = {}
        for f in fields:
            before = verdict(base_stored, cid)
            x = val.get(cid)
            if cid == "motor_class":
                patch = {"max_class": "G"}
            elif f in ("min_cal", "min_m_s", "min"):
                hi = limits.DEFAULTS[cid].get(f.replace("min", "max"))
                newv = x - 0.05 * abs(x) if before == "warn" else x + 0.05 * abs(x)
                patch = {f: newv}
                if hi is not None and newv >= hi:
                    patch[f.replace("min", "max")] = newv * 2
            elif f in ("max_cal", "max_m_s") and f.replace("max", "min") in limits.DEFAULTS[cid]:
                lo_key = f.replace("max", "min")
                newv = x + 0.05 * abs(x) if before == "warn" else x - 0.05 * abs(x)
                patch = {f: newv}
                if newv <= limits.DEFAULTS[cid][lo_key]:
                    patch[lo_key] = newv / 2
            else:                                              # at-most limits: warn_above, ceiling, max_Pa, max_J, max_m, max_m_s
                patch = {f: x * 0.95}
            stored = copy.deepcopy(base_stored)
            stored.setdefault(cid, {}).update(patch)
            after = verdict(stored, cid)
            restored = verdict(base_stored, cid)
            out[cid][f] = {"value": x, "patch": patch, "before": before, "after": after, "restored_to": restored,
                           "flipped": after != before, "restored": restored == before}
    # the Rocket Designer's stability bar follows the same limit
    ml = mounts.solved_configurations(ml_inputs(d))
    L0 = live.compute(d, ml)
    g = limits.stability_guide(limits.resolve({"stability": {"min_cal": L0["margin_cal"] + 0.3, "max_cal": L0["margin_cal"] + 2.0}}))
    L1 = live.compute(d, ml, guide=g)
    L2 = live.compute(d, ml, guide=limits.stability_guide(limits.resolve(None)))
    follows = L1["guide"] == g and L1["stability_status"] == "amber" and L2["stability_status"] == L0["stability_status"] and L0["stability_status"] != "amber"
    # stored only when set: equal-to-default changes store nothing and an untouched project saves byte-identical
    only = limits.merge(None, {c: {k: v for k, v in dd.items() if k != "by_level"} for c, dd in limits.DEFAULTS.items()}) is None
    return {"checks": out, "designer_follows": follows, "designer": {"default": L0["stability_status"], "raised": L1["stability_status"], "guide": g},
            "stored_only_when_set": only, "guidance_label": safety.GUIDANCE, "measures": m}


def m_bytes() -> dict:
    from rocketstudio.core.modules import Registry
    from rocketstudio.io import project_file
    from rocketstudio.recovery import limits
    from t14_helpers import project, rocket
    reg = Registry.default()
    files = sorted((ENGINE / "tests" / "data" / "projects").glob("*.rocketstudio"))
    failed, n = [], 0
    for f in files:
        raw = f.read_bytes()
        n += 1
        if project_file.dumps(project_file.loads(raw.decode("utf-8")), reg).encode("utf-8") != raw:
            failed.append(f.name)
    p = project(rocket())
    text = project_file.dumps(p, reg)
    n += 1
    if project_file.dumps(project_file.loads(text), reg) != text:
        failed.append("t14 project")
    p.settings.safety = limits.merge(p.settings.safety, {"landing_ke": {"max_J": 75.0}, "rail_exit": {"enabled": False}})
    changed = project_file.dumps(p, reg)
    p.settings.safety = limits.merge(p.settings.safety, {"landing_ke": {"max_J": 102.0}, "rail_exit": {"enabled": True}})
    reset_ok = p.settings.safety is None and project_file.dumps(p, reg) == text and changed != text and '"safety"' in changed
    return {"files": n, "identical": n - len(failed), "failed": failed, "limits_reset_identical": reset_ok}


def m_carry() -> dict:
    from pydantic import BaseModel
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import PROVIDERS, Registry
    from rocketstudio.design import ork
    from t14_helpers import project, rocket
    reg = Registry.default()
    prov = {}
    for mod, mid in (("rocketstudio.recovery.module", "recovery"), ("rocketstudio.flight.environment", "environment")):
        spec = reg.get(mid)
        prov[mod] = {"in_providers": mod in PROVIDERS, "module": mid, "has_solver": spec.solver is not None,
                     "input_model": getattr(spec.input_model, "__name__", None),
                     "input_model_is_pydantic": mod in PROVIDERS and isinstance(spec.input_model, type) and issubclass(spec.input_model, BaseModel)}
    p = project(rocket())
    t0 = time.perf_counter()
    out = pipeline.solve(p, "recovery", registry=reg)
    ms = (time.perf_counter() - t0) * 1000
    solved = sorted(o.module for o in out if o.status == "solved")
    paths = {q: ork.status("parachute", q)[0] for q in ("deployevent", "deployaltitude", "deploydelay", "deploymentconfiguration")}
    return {"providers": prov, "recovery_deps": list(reg.get("recovery").depends_on), "flight_deps": list(reg.get("flight").depends_on),
            "pipeline_solved": solved, "pipeline_ms": ms, "ork_paths": paths,
            "streamer_paths": {q: ork.status("streamer", q)[0] for q in paths}}


def m_stale() -> dict:
    from rocketstudio.core import pipeline, state
    from rocketstudio.core.modules import Registry, SolverOutput
    from t14_helpers import env_inputs, project, rocket
    base = Registry.default()
    reg = Registry()
    for mid in base.order:
        reg._specs[mid] = base.get(mid)
    reg.register_solver("flight", lambda i, up, s, c: SolverOutput(values={"up": sorted(up)}), None, None)
    p = project(rocket(), flight=True)
    pipeline.solve(p, "flight", registry=reg)
    res = {}

    def trial(name, mutate, undo, flight=True):
        mutate(p)
        ok = state.status(p, "recovery", reg) == "stale" or name == "recovery_to_flight"
        ok = ok and (state.status(p, "flight", reg) == "stale" if flight else True)
        undo(p)
        back = state.status(p, "recovery", reg) == "solved" and state.status(p, "flight", reg) == "solved"
        res[name] = ok
        res.setdefault("undo_each", {})[name] = back

    des = copy.deepcopy(p.modules["design"].inputs)

    def m_design(pp):
        dd = copy.deepcopy(des)
        tube = next(c for c in dd["rocket"]["children"][0]["children"] if c["type"] == "body_tube")
        tube["length_m"] *= 1.1
        pp.modules["design"].inputs = dd

    trial("design", m_design, lambda pp: setattr(pp.modules["design"], "inputs", copy.deepcopy(des)))
    ml = copy.deepcopy(p.modules["motor_library"].inputs)

    def m_motor(pp):
        mm = copy.deepcopy(ml)
        mm["configurations"][0]["stages"][0]["mounts"][0]["ejection_delay"] = 9.0
        pp.modules["motor_library"].inputs = mm

    trial("motor", m_motor, lambda pp: setattr(pp.modules["motor_library"], "inputs", copy.deepcopy(ml)))
    env = copy.deepcopy(p.modules["environment"].inputs)
    trial("environment", lambda pp: setattr(pp.modules["environment"], "inputs", env_inputs(levels=[(0.0, 5.0, 270.0)])),
          lambda pp: setattr(pp.modules["environment"], "inputs", copy.deepcopy(env)))
    rec = copy.deepcopy(p.modules["recovery"].inputs)

    def m_rec(pp):
        pp.modules["recovery"].inputs = {"fill_n": 2.5}

    before = state.status(p, "recovery", reg)
    m_rec(p)
    res["recovery_to_flight"] = state.status(p, "flight", reg) == "stale" and state.status(p, "recovery", reg) == "stale"
    p.modules["recovery"].inputs = copy.deepcopy(rec)
    res.setdefault("undo_each", {})["recovery_to_flight"] = state.status(p, "flight", reg) == "solved" and before == "solved"
    res["undo_restores"] = all(res["undo_each"].values())
    return res


def stage_engine() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    out: dict = {"source": SOURCE, "date": now(), "code_hash": code_hash()}
    errors: dict = {}
    timing: dict = {}

    def part(name, fn):
        t0 = time.perf_counter()
        try:
            out[name] = fn()
        except Exception as exc:  # noqa: BLE001 - recorded; verify_T14 fails the check that needs it
            import traceback
            errors[name] = f"{type(exc).__name__}: {exc}"
            (LOGS / f"engine_{name}_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        timing[name] = round(time.perf_counter() - t0, 3)

    part("worked", m_worked)
    part("drift", m_drift)
    part("events", m_events)

    def oke():
        o, k = m_opening_ke()
        out["ke"] = k
        return o

    part("opening", oke)
    part("pins", m_pins)
    part("limits", m_limits)
    part("byte_identity", m_bytes)
    part("carry", m_carry)
    part("stale", m_stale)
    out["errors"], out["timing_s"] = errors, timing
    jdump(out, OUT / "engine.json")
    print(f"engine: {len(errors)} errors {list(errors)}; timing {timing}")
    return 0 if not errors else 1


# ----------------------------------------------------------------------------- report

def stage_report() -> int:
    eng, ui = jload(OUT / "engine.json") or {}, jload(OUT / "ui" / "e2e.json") or {}
    cap, tour = jload(LOGS / "offline" / "offline_check_app.json") or {}, jload(LOGS / "offline" / "tour_report.json") or {}
    import verify_T14 as v
    checks = [("W1", lambda: v.w1(eng)), ("D1", lambda: v.d1(eng)), ("E1", lambda: v.e1(eng)), ("O1", lambda: v.o1(eng)), ("C1", lambda: v.c1(eng)),
              ("L1", lambda: v.l1(eng)), ("B1", lambda: v.b1(eng)), ("M1", lambda: v.m1(eng)), ("S1", lambda: v.s1_stale(eng)),
              ("P1", lambda: v.p1(ui)), ("U1", lambda: v.u1(ui)), ("N1", lambda: v.n1(cap, tour)), ("X1", v.x1)]
    rows = []
    for name, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {exc}"
        rows.append({"check": name, "pass": bool(ok), "detail": msg})
    worked = [r for r in (eng.get("worked") or {}).get("rows") or []]
    metrics = {"source": eng.get("source"), "ui_source": ui.get("source"), "date": now(), "code_hash": code_hash(),
               "thresholds": {"worked_rel": v.WORKED_TOL, "equal_rel": v.EQUAL_TOL, "page_switch_ms": v.PAGE_SWITCH_MS},
               "worked": [{k: r.get(k) for k in ("case", "example", "page", "quantity", "check", "ours", "printed", "rel_err", "lo", "hi")} for r in worked],
               "drift": [{k: c.get(k) for k in ("name", "uniform_vs_single_rel", "wind_drift_vs_WT_rel")} for c in (eng.get("drift") or {}).get("cases") or []],
               "page_switch": (ui.get("perf") or {}).get("page_switch"), "checks": rows}
    jdump(metrics, OUT / "metrics.json")
    lines = ["# T14 Recovery and safety checks: results", "", f"Engine source: {eng.get('source')}; page run: {ui.get('source')}; "
             f"code hash {metrics['code_hash'][:12]}; {now()}", "", "| Check | Result | Detail |", "|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['check']} | {'PASS' if r['pass'] else 'FAIL'} | {str(r['detail']).replace('|', '/')} |")
    lines += ["", "## Worked examples (validation/cases/V-REC-01..03)", "", "| Case | Example | Page | Quantity | Ours | Printed | Error / bracket |",
              "|---|---|---|---|---|---|---|"]
    for r in worked:
        err = f"{r['rel_err'] * 100:+.3f} %" if r.get("check") == "tolerance" else f"[{r.get('lo'):.5g}, {r.get('hi'):.5g}] (printed to < 3 figures)"
        lines.append(f"| {r['case']} | {r['example']} | {r.get('page')} | {r['quantity']} | {r.get('ours'):.6g} | {r['printed']:g} | {err} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = {"env": stage_env, "engine": stage_engine, "report": stage_report}.get(stage)
    if fn is None:
        print("usage: run_T14.py env|engine|report")
        return 2
    return fn()


if __name__ == "__main__":
    sys.exit(main())
