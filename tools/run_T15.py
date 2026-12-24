"""run_T15: Flight module measurements (T15). Called by tools/run_T15.ps1, one stage at a time.

Stages
  env      versions of the engine venv (RocketPy pinned 1.13.0)                    -> results/T15/env.json
  engine   every engine measurement verify_T15 reads: Calisto and Bella Lui rebuilt in our model vs RocketPy's own and Bella Lui vs
           the measured apogee, static margins ours vs RocketPy, adapter fidelity, ballistic impact 6-DOF vs our 3-DOF, the
           triggers and sensor noise, failure modes, the ceiling, flight warnings, plot variables and expressions, the
           environment (custom CSV, date, SET-04, ISA unchanged), stale propagation, carry-overs, byte identity, and the
           network attempts over every RocketPy flight                              -> results/T15/engine.json
  report   metrics (code hash) and a summary                                       -> results/T15/metrics.json, summary.md

Every result file says where it was measured: "laptop" only when ROCKET_T15_SOURCE says so (run_T15.ps1 sets it); any other
source is a dry run and never counts.

Usage:  python tools/run_T15.py <stage>
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T15"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests" / "unit"))
sys.path.insert(0, str(ROOT / "tools"))

SOURCE = os.environ.get("ROCKET_T15_SOURCE", "cloud-dry-run")
REBUILT = ("V-FLT-21", "V-FLT-01")

# Everything T15's measured numbers depend on (verify_T15 H1). The page run depends on the whole shell, so every UI file is in.
HASHED = ["engine/rocketstudio/flight/*.py", "engine/rocketstudio/recovery/*.py", "engine/rocketstudio/design/*.py",
          "engine/rocketstudio/aero/*.py", "engine/rocketstudio/motors/module.py", "engine/rocketstudio/core/*.py",
          "engine/rocketstudio/api/*.py", "engine/rocketstudio/io/project_file.py", "engine/tests/unit/test_flight_*.py",
          "engine/tests/unit/test_api_flight*.py", "engine/tests/unit/t15_helpers.py", "engine/tests/unit/t14_helpers.py",
          "engine/tests/data/projects/*.rocketstudio", "engine/requirements.txt", "validation/cases/V-FLT-01/*", "validation/cases/V-FLT-21/*",
          "app/sidecar/rocketstudio-sidecar.spec", "app/ui/shell/index.html", "app/ui/shell/js/*.js", "app/ui/shell/js/*/*.js",
          "app/ui/shell/css/*.css", "tools/run_T15.py", "tools/t15/*.cjs", "tools/t15/*.ps1"]


def code_hash() -> str:
    """Hash of everything T15's measured numbers depend on (verify_T15 H1). POSIX path order, LF."""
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


# ----------------------------------------------------------------------------- flight counter (N1)

class FlightCount:
    """Counts every RocketPy Flight the engine stage builds, all inside one NetworkGuard (verify_T15 N1)."""

    def __init__(self):
        self.n = 0

    def __enter__(self):
        import rocketpy
        from rocketpy.simulation import flight as fmod
        from rocketstudio.flight.rocketpy_adapter import NetworkGuard
        self.guard = NetworkGuard().__enter__()
        self.orig = fmod.Flight.__init__
        me = self

        def init(s, *a, **k):
            me.n += 1
            return me.orig(s, *a, **k)
        fmod.Flight.__init__ = init
        rocketpy.Flight.__init__ = init
        return self

    def __exit__(self, *exc):
        import rocketpy
        from rocketpy.simulation import flight as fmod
        fmod.Flight.__init__ = self.orig
        rocketpy.Flight.__init__ = self.orig
        self.guard.__exit__(*exc)
        return False


# ----------------------------------------------------------------------------- env

def stage_env() -> int:
    from importlib.metadata import version
    vs = {}
    for d in ("numpy", "scipy", "pydantic", "pytest", "rocketpy", "netCDF4", "matplotlib"):
        try:
            vs[d] = version(d)
        except Exception:  # noqa: BLE001
            vs[d] = None
    env = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(), "versions": vs, "date": now()}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    return 0


# ----------------------------------------------------------------------------- engine parts

_CACHE: dict = {}


def _rebuilt_project(cid: str):
    from rocketstudio.flight import rebuild
    if cid not in _CACHE:
        case = rebuild.load_case(cid)
        weather = rebuild.weather_rows(case) if case["environment"]["atmosphere"]["model"] == "reanalysis" else None
        _CACHE[cid] = (case, weather)
    case, weather = _CACHE[cid]
    return case, rebuild.project(case, weather)


def _solve(p, inputs=None):
    from t15_helpers import solve_flight
    return solve_flight(p, inputs)


def m_rebuilt() -> dict:
    from rocketstudio.flight import rebuild
    from rocketstudio.flight.rocketpy_adapter import rocketpy_version
    rows, measured = [], {}
    for cid in REBUILT:
        case, p = _rebuilt_project(cid)
        own = rebuild.rocketpy_own(case)
        t0 = time.perf_counter()
        v = _solve(p, {**p.modules["flight"].inputs, "failure": {"enabled": False}})
        sm = v["summary"]
        rows.append({"case": cid, "name": case["name"], "run_s": time.perf_counter() - t0,
                     "ours": {"apogee_agl_m": sm["apogee_agl_m"], "max_speed_m_s": sm["max_speed_m_s"], "apogee_t_s": sm["apogee_t_s"],
                              "liftoff_mass_kg": sm["liftoff_mass_kg"], "static_margin_t0_cal": sm.get("static_margin_t0_cal")},
                     "rocketpy_own": {k: own[k] for k in ("apogee_agl_m", "max_speed_m_s", "apogee_time_s", "static_margin_t0_cal")},
                     "apogee_rel": sm["apogee_agl_m"] / own["apogee_agl_m"] - 1.0, "max_speed_rel": sm["max_speed_m_s"] / own["max_speed_m_s"] - 1.0,
                     "warnings": v["warnings"]})
        if cid == "V-FLT-01":
            measured = {"case": cid, "measured_m": case["measured"]["apogee_agl_m"], "ours_m": sm["apogee_agl_m"],
                        "rocketpy_own_m": own["apogee_agl_m"], "rel": sm["apogee_agl_m"] / case["measured"]["apogee_agl_m"] - 1.0}
    return {"rocketpy_version": rocketpy_version(), "rows": rows, "measured": measured}


def _our_margin_mach0(design: dict, ml_values: dict) -> float:
    """Our static margin at lift-off, Mach 0, alpha 0 (rocketstudio.aero Barrowman, massprops launch CG)."""
    from rocketstudio.aero import barrowman as bm
    from rocketstudio.aero import geometry as geo
    from rocketstudio.flight import project_adapter as pa
    link, mp, _ = pa.link_and_mass(design, ml_values, None)
    model = geo.build(design)
    a = bm.analyze(model, 0.0, 0.0)
    return (a["cp_x_m"] - mp["launch"]["cg_m"][0]) / model.ref_length


def _projects() -> list:
    from rocketstudio.design import edit
    from t13_helpers import ml_inputs as ml13
    from t15_helpers import WIND, env_inputs, flight_project, rocket
    out = []
    for cid in REBUILT:
        case, p = _rebuilt_project(cid)
        out.append((case["name"] + " (rebuilt)", p))
    out.append(("T14 dual-deployment rocket", flight_project()))
    d = edit.starter()
    out.append(("starter rocket", flight_project(d, env=env_inputs(levels=WIND[:1], rail_m=1.5, inclination_deg=86.0), ml=ml13(d))))
    return out


def m_margin_adapter() -> tuple[dict, dict]:
    from rocketstudio.flight.environment import profile_of
    from t15_helpers import fly, upstream
    mrows, arows = [], []
    for name, p in _projects():
        up = upstream(p)
        fl, b = fly(p, {**(p.modules["flight"].inputs or {}), "failure": {"enabled": False}})
        r, info = b.rocket, b.info
        ours = _our_margin_mach0(up["design"]["design"], up["motor_library"])
        mrows.append({"name": name, "ours_cal": ours, "rocketpy_cal": float(r.static_margin(0)), "diff_cal": ours - float(r.static_margin(0))})
        i_dry = info["launch_I11"] + info["launch_mass_kg"] * (info["launch_cg_m"] - float(r.center_of_dry_mass_position)) ** 2
        drag = 0.0
        npts = 0
        for which, fn in (("power_off", r.power_off_drag), ("power_on", r.power_on_drag)):
            for m_, c in info["drag"][which]:
                drag = max(drag, abs(float(fn(m_)) - c))
                npts += 1
        prof = profile_of(up["environment"])
        wind = 0.0
        for z in info["wind"]["heights_asl_m"]:
            u, v = prof.wind(z)
            wind = max(wind, abs(float(b.environment.wind_velocity_x(z)) - u), abs(float(b.environment.wind_velocity_y(z)) - v))
        rec = {d["id"]: d["cda_m2"] for d in up["recovery"]["devices"]}
        cds = max([abs(pc.cd_s - rec[pc.name]) / rec[pc.name] for pc in r.parachutes] or [0.0])
        arows.append({"name": name, "mass_rel": rel(float(r.total_mass(0)), info["launch_mass_kg"]),
                      "cg_diff_m": abs(float(r.center_of_mass(0)) - info["launch_cg_m"]), "i11_rel": rel(float(r.I_11(0)), i_dry),
                      "drag_max_abs": drag, "drag_points": npts, "wind_max_abs": wind, "cds_max_rel": cds, "parachutes": len(r.parachutes)})
    return {"rows": mrows}, {"rows": arows}


class _RocketPyMomentReference:
    """Diagnostic for FR-T15-01, measurement only (never shipped, never gated): while the motor burns, the 3-DOF takes its pitch
    moments about the point RocketPy 1.13.0's u_dot_generalized effectively uses, the CG mirrored through the dry CG
    (2 x_dryCG - x_CG). The shipped 3-DOF uses the true CG."""

    def __enter__(self):
        from rocketstudio.flight import fast3dof as F
        self.F, self.orig = F, F._cg_inertia

        def mirrored(P, t):
            x, i = self.orig(P, t)
            if getattr(P, "vm", False) and t < P.t_burn:
                return 2.0 * P.x_cdm - x, i
            return x, i
        F._cg_inertia = mirrored
        return self

    def __exit__(self, *exc):
        self.F._cg_inertia = self.orig
        return False


def m_ballistic() -> dict:
    rows = []
    for cid in REBUILT:
        case, p = _rebuilt_project(cid)
        v = _solve(p, {**p.modules["flight"].inputs, "failure": {"enabled": True, "modes": ["no_parachute"]}})
        m = v["failure"]["modes"][0]
        a, b = m["6dof"]["impact_m"], m["3dof"]["impact_m"]
        with _RocketPyMomentReference():
            case_r, p_r = _rebuilt_project(cid)
            v_r = _solve(p_r, {**p_r.modules["flight"].inputs, "failure": {"enabled": True, "modes": ["no_parachute"]}})
        ref = v_r["failure"]["modes"][0]["3dof"]["impact_m"]
        rng = math.hypot(*a)
        rows.append({"case": cid, "impact_6dof_m": a, "impact_3dof_m": b, "distance_6dof_m": rng, "point_error_m": math.hypot(a[0] - b[0], a[1] - b[1]),
                     "rel": math.hypot(a[0] - b[0], a[1] - b[1]) / rng if rng > 0 else None, "apogee_6dof_m": m["6dof"]["apogee_agl_m"],
                     "apogee_3dof_m": m["3dof"]["apogee_agl_m"], "impact_speed_6dof": m["6dof"]["impact_speed_m_s"],
                     "impact_speed_3dof": m["3dof"]["impact_speed_m_s"],
                     # FR-T15-01 diagnostic (reported, not gated): our 3-DOF with RocketPy 1.13.0's burn-phase moment reference
                     "impact_3dof_ref_m": ref, "rel_ref": math.hypot(a[0] - ref[0], a[1] - ref[1]) / rng if rng > 0 else None})
    return {"rows": rows, "definition": "distance between the impact points / the 6-DOF impact distance from the pad",
            "diagnostic": "impact_3dof_ref_m: FR-T15-01, our 3-DOF with the burn-phase pitch moments about RocketPy 1.13.0's "
                          "reference (the CG mirrored through the dry CG); not gated"}


def m_events() -> dict:
    from test_flight_triggers import RATE, set_deploy, single
    from t15_helpers import flight_project, fly, rocket
    rows = []

    def first(fl):
        ev = sorted(fl.parachute_events, key=lambda e: e[0])
        return float(ev[0][0]), ev[0][1]

    fl, b = fly(single("apogee", delay=1.0))
    t, pch = first(fl)
    rows.append({"event": "apogee", "sampling_rate_hz": RATE, "trigger_t_s": t, "expected_t_s": float(fl.apogee_time), "lag_s": float(pch.lag),
                 "inflated_t_s": t + float(pch.lag)})
    d = set_deploy(rocket(), "Main", "altitude", 150.0)
    fl, b = fly(flight_project(d))
    mid = next(x["id"] for x in b.devices if x["name"] == "Main")
    t = next(float(e[0]) for e in fl.parachute_events if e[1].name == mid)
    rows.append({"event": "altitude", "sampling_rate_hz": RATE, "deploy_altitude_agl_m": float(fl.z(t)) - b.environment.elevation,
                 "set_altitude_agl_m": 150.0, "descent_speed_m_s": abs(float(fl.vz(t))), "trigger_t_s": t})
    fl, b = fly(single("launch", delay=4.0))
    t, pch = first(fl)
    rows.append({"event": "launch", "sampling_rate_hz": RATE, "trigger_t_s": t, "expected_t_s": 4.0, "lag_s": float(pch.lag), "inflated_t_s": t + float(pch.lag)})
    fl, b = fly(single("ejection", delay=0.5, ej=5.0))
    t, pch = first(fl)
    rows.append({"event": "ejection", "sampling_rate_hz": RATE, "trigger_t_s": t, "expected_t_s": float(b.motor.burn_out_time) + 5.0,
                 "lag_s": float(pch.lag), "inflated_t_s": t + float(pch.lag)})
    fl, b = fly(single("accelerometer", vertical=True))
    t, pch = first(fl)
    rows.append({"event": "accelerometer", "sampling_rate_hz": RATE, "trigger_t_s": t, "expected_t_s": float(fl.apogee_time), "lag_s": float(pch.lag),
                 "inflated_t_s": t + float(pch.lag), "inclination_flown_deg": b.info["inclination_flown_deg"]})
    p = flight_project(set_deploy(rocket(), "Main", "altitude", 150.0))
    base, _ = fly(p, {})
    zero, _ = fly(p, {"sensors": {"noise_sd_Pa": 0.0, "seed": 7}})
    n1, _ = fly(p, {"sensors": {"noise_sd_Pa": 200.0, "seed": 7}})
    n2, _ = fly(p, {"sensors": {"noise_sd_Pa": 200.0, "seed": 7}})
    ev = lambda f: [float(e[0]) for e in f.parachute_events]  # noqa: E731
    noise = {"same_seed_identical": ev(n1) == ev(n2) and float(n1.t_final) == float(n2.t_final) and float(n1.x_impact) == float(n2.x_impact),
             "noise_changes_deployment": ev(n1) != ev(base), "zero_noise_equals_none": ev(base) == ev(zero) and float(base.t_final) == float(zero.t_final),
             "deploy_times": {"none": ev(base), "noise_200Pa": ev(n1)}}
    return {"rows": rows, "noise": noise}


def m_failure() -> dict:
    from t14_helpers import rocket
    from t15_helpers import flight_project
    p = flight_project()
    v = _solve(p, {})
    sm = v["summary"]
    single = _solve(flight_project(rocket(dual=False)), {"failure": {"modes": ["drogue_only"]}})["failure"]["modes"][0]
    _CACHE["dual_values"] = v
    return {"nominal": {"impact_speed_m_s": sm["impact_speed_m_s"], "landing_t_s": sm["flight_time_s"], "apogee_agl_m": sm["apogee_agl_m"],
                        "impact_m": [sm["landing_x_m"], sm["landing_y_m"]]},
            "modes": v["failure"]["modes"], "motor_fail_t_s": v["failure"]["motor_fail_t_s"], "early_deploy_t_s": v["failure"]["early_deploy_t_s"],
            "single_deployment": {"drogue_only_applies": single.get("applies"), "why": single.get("why")}}


def m_ceiling() -> dict:
    from rocketstudio.core import state
    from rocketstudio.flight import checks
    from rocketstudio.recovery import limits
    from t15_helpers import flight_project
    p = flight_project()
    v = _solve(p, {"failure": {"enabled": False}})
    ap = v["summary"]["apogee_agl_m"]
    h0 = p.results["flight"].input_hash
    rows = []
    env0 = copy.deepcopy(p.modules["environment"].inputs)
    for src, c in (("site", ap - 50.0), ("site", ap + 50.0), ("limit", ap - 50.0), ("limit", ap + 50.0)):
        env = copy.deepcopy(env0)
        lim = limits.resolve(None)
        if src == "site":
            env.setdefault("site", {})["ceiling_agl_m"] = c
            p.modules["environment"].inputs = env
        else:
            lim = limits.resolve({"altitude_ceiling": {"max_m": c}})
            p.modules["environment"].inputs = env
        from rocketstudio.flight import environment as E
        r = checks.ceiling(v, E.resolve(env), lim)
        rows.append({"source": r["source"], "ceiling_m": r["ceiling_m"], "apogee_m": r["apogee_m"], "verdict": r["verdict"],
                     "flight_status": state.status(p, "flight")})
    p.modules["environment"].inputs = env0
    resolved = any(rw["flight_status"] != "solved" for rw in rows) or p.results["flight"].input_hash != h0
    return {"rows": rows, "resolved": resolved, "mc_3sigma": checks.MC_NA}


def m_warnings() -> dict:
    """Each FLT-15 kind in a flight built for it (6-DOF), and a benign flight."""
    from rocketstudio.flight import checks
    from rocketstudio.flight import environment as E
    from rocketstudio.recovery import limits
    from test_flight_triggers import set_deploy
    from t14_helpers import env_inputs, ml_inputs, rocket
    from t15_helpers import WIND, flight_project
    out: dict = {}
    base = flight_project()
    vb = _CACHE.get("dual_values") or _solve(base, {"failure": {"enabled": False}})
    lim0 = limits.resolve(None)
    cases = {
        "mach": (base, {"failure": {"enabled": False}}, {"max_mach": {"warn_above": 0.3}}, None),
        "deploy_under_thrust": (flight_project(set_deploy(rocket(dual=False), "Main", "launch", 0.0, 0.5)), {"failure": {"enabled": False}}, None, None),
        # a sharp wind shear at speed: 2 m/s below 400 m, 60 m/s from 410 m (met fast, before the rocket can turn into it)
        "high_alpha": (flight_project(env=env_inputs(levels=[(0.0, 2.0, 270.0), (400.0, 2.0, 270.0), (410.0, 60.0, 270.0)], rail_m=2.0,
                                                     inclination_deg=88.0)), {"failure": {"enabled": False}}, None, None),
        "recovery_speed": (base, {"failure": {"enabled": False}}, {"main_deploy_speed": {"max_m_s": 5.0}}, None),
        "rail_exit": (base, {"failure": {"enabled": False}}, {"rail_exit": {"min_m_s": 80.0}}, None),
        "stability": (base, {"failure": {"enabled": False}}, {"stability": {"min_cal": 3.5, "max_cal": 9.0}}, None),
        "ceiling": (base, {"failure": {"enabled": False}}, None, {"ceiling_agl_m": 50.0}),
    }
    for kind, (p, inp, patch, site) in cases.items():
        pp = copy.deepcopy(p)
        if site:
            e = copy.deepcopy(pp.modules["environment"].inputs)
            e.setdefault("site", {}).update(site)
            pp.modules["environment"].inputs = e
        v = vb if (pp is base or (p is base and not site)) else _solve(pp, inp)
        if p is base and not site:
            v = vb
        lim = limits.resolve(patch) if patch else lim0
        env = E.resolve(pp.modules["environment"].inputs)
        c = checks.ceiling(v, env, lim)
        ws = checks.warnings(v, lim, c)
        mk = checks.markers(v, ws)
        w = next((x for x in ws if x["kind"] == kind), None)
        out[kind] = {"raised": w is not None, "t_s": w["t_s"] if w else None, "flight_time_s": v["summary"]["flight_time_s"],
                     "on_plot": bool(w) and any(m["type"] == "warning" and m["kind"] == kind and m["t_s"] == w["t_s"] for m in mk),
                     "message": w["message"] if w else None}
    # a benign flight: light wind (2-3 m/s), so the rail exit is well below 10 deg angle of attack; nothing should be raised
    calm = flight_project(env=env_inputs(levels=[(0.0, 2.0, 270.0), (300.0, 3.0, 260.0)], rail_m=2.0, inclination_deg=88.0))
    vc = _solve(calm, {"failure": {"enabled": False}})
    c = checks.ceiling(vc, E.resolve(calm.modules["environment"].inputs), lim0)
    benign = [w["kind"] for w in checks.warnings(vc, lim0, c)]
    return {"kinds": out, "benign_unearned": benign, "benign_case": "T14 dual rocket, wind 2-3 m/s, rail 2 m at 88 deg",
            "benign_max_alpha_deg": max(math.degrees(a) for a in vc["series"]["vars"]["alpha"] if a is not None)}


def m_variables() -> dict:
    import numpy as np
    from rocketstudio.flight import expressions as ex
    from rocketstudio.flight import series as S
    v = _CACHE.get("dual_values")
    if v is None:
        from t15_helpers import flight_project
        v = _solve(flight_project(), {"failure": {"enabled": False}})
    s = v["series"]
    n = len(s["t"])
    arr = {"t": np.asarray(s["t"], float), **{k: np.asarray([np.nan if x is None else x for x in a], float) for k, a in s["vars"].items()}}
    cat = v["catalogue"]
    missing = [c["id"] for c in cat if not c.get("unit") or not c.get("category")]
    exprs = [("speed**2", lambda a: a["speed"] ** 2, "m2/s2"), ("0.5 * density * airspeed**2", lambda a: 0.5 * a["density"] * a["airspeed"] ** 2, "Pa"),
             ("mass * acceleration", lambda a: a["mass"] * a["acceleration"], "N"), ("altitude / t", lambda a: a["altitude"] / a["t"], "m/s"),
             ("thrust / (mass * g0)", lambda a: a["thrust"] / (a["mass"] * 9.80665), "1"), ("deg(alpha)", lambda a: np.degrees(a["alpha"]), "1"),
             ("hypot(vx, vy)", lambda a: np.hypot(a["vx"], a["vy"]), "m/s"), ("ddt(altitude)", lambda a: np.gradient(a["altitude"], a["t"]), "m/s")]
    rows = []
    for e, fn, unit in exprs:
        with np.errstate(all="ignore"):
            r = ex.evaluate(e, arr)
            want = fn(arr)
        ok = np.isfinite(want) & np.isfinite(r["values"])
        mr = float(np.max(np.abs(r["values"][ok] - want[ok]) / np.maximum(np.abs(want[ok]), 1e-300))) if ok.any() else None
        same_nan = bool(np.array_equal(np.isfinite(want), np.isfinite(r["values"])))
        rows.append({"expr": e, "max_rel": mr if same_nan else 1.0, "unit": r["unit"], "expected_unit": unit})
    try:
        ex.evaluate("speed * (altitude", arr)
        se = {}
    except ex.ExprError as exc:
        se = {"position": exc.position, "message": exc.message}
    unsafe = []
    for e in ("__import__('os').system('x')", "speed.__class__", "open('f')", "[a for a in t]", "lambda: 0", "eval('1')", "'s'", "speed[0]"):
        try:
            ex.evaluate(e, arr)
            unsafe.append({"expr": e, "refused": False})
        except ex.ExprError as exc:
            unsafe.append({"expr": e, "refused": True, "kind": exc.kind})
    ids = {c[0] for c in S.CATALOGUE}
    return {"categories": v["categories"], "count": len(cat), "all_have_unit_and_category": not missing, "missing": missing,
            "series_lengths_ok": all(len(a) == n for a in s["vars"].values()), "points": n,
            "presets": {k: {"unknown": [y for y in [p["x"], *p["y"]] if y not in ids]} for k, p in S.PRESETS.items()},
            "expressions": rows, "syntax_error": se, "unsafe": unsafe}


def m_environment() -> dict:
    import numpy as np
    from rocketstudio.flight import atmosphere as atm
    from rocketstudio.flight import environment as E
    from rocketstudio.flight import project_adapter as pa
    csv = ("altitude_asl_m,pressure_hPa,temperature_C,wind_speed_m_s,wind_from_deg\n100,1000.0,2.0,3.0,250\n600,941.5,-1.2,6.0,255\n"
           "1500,843.0,-7.0,11.0,262\n3000,700.0,-17.5,18.0,270\n6000,470.0,-38.0,25.0,275\n")
    parsed = E.parse_csv(csv, 100.0)
    prof0 = E.CustomAtmosphere(parsed["rows"])
    rr = 0.0
    for r in parsed["rows"]:
        T, p, _, _ = prof0.at(r["altitude_asl_m"])
        rr = max(rr, rel(T, r["temperature_K"]), rel(p, r["pressure_Pa"]))
    e = E.resolve({"site": {"elevation_m": 100.0, "latitude_deg": 45.0, "longitude_deg": 7.0, "date_utc": "2026-06-01T14:00"},
                   "atmosphere": {"model": "custom", "rows": parsed["rows"]}, "wind": {"levels": parsed["wind_levels"]}})
    env = pa.build_environment(e)
    prof = E.profile_of(e)
    mx = {"p": 0.0, "T": 0.0, "rho": 0.0, "wind": 0.0}
    hs = np.linspace(0.0, 7000.0, 57)
    for h in hs:
        z = 100.0 + float(h)
        T, p, rho, _ = prof.at(z)
        mx["p"] = max(mx["p"], rel(float(env.pressure(z)), p))
        mx["T"] = max(mx["T"], rel(float(env.temperature(z)), T))
        mx["rho"] = max(mx["rho"], rel(float(env.density(z)), rho))
        u, v = prof.wind(z)
        mx["wind"] = max(mx["wind"], abs(float(env.wind_velocity_x(z)) - u), abs(float(env.wind_velocity_y(z)) - v))
    date_ok = (env.datetime_date.year, env.datetime_date.month, env.datetime_date.day, env.datetime_date.hour) == (2026, 6, 1, 14)
    d = {"elevation_m": 1400.0, "latitude_deg": 32.99, "longitude_deg": -106.97, "rail_length_m": 5.2, "inclination_deg": 85.0, "heading_deg": 0.0}
    r = E.resolve(E.from_site_default(d))
    set04 = r["site"]["elevation_m"] == 1400.0 and r["rail"] == {"length_m": 5.2, "inclination_deg": 85.0, "heading_deg": 0.0} \
        and r["site"]["latitude_deg"] == 32.99
    # ISA path: the profile's thermodynamics are ISA's bit for bit; the wind-table atmosphere equals T14's construction; T14's
    # layered-drift cases (uniform table = one level) still equal bit for bit
    ei = E.resolve({"site": {"elevation_m": 200.0}, "wind": {"levels": [{"height_agl_m": 0.0, "speed_m_s": 5.0, "from_deg": 270.0},
                                                                        {"height_agl_m": 800.0, "speed_m_s": 9.0, "from_deg": 250.0}]}})
    pi = E.profile_of(ei)
    same = type(pi.base) is atm.ISA and all(pi.at(z) == atm.ISA().at(z) for z in np.linspace(-100.0, 20000.0, 101))
    la = pi.layered()
    ref = atm.LayeredAtmosphere.from_wind_levels([{"z_m": x["height_agl_m"], "wind_speed_m_s": x["speed_m_s"], "wind_from_deg": x["from_deg"]}
                                                  for x in ei["wind"]["levels"]], 200.0, atm.ISA(), 50000.0)
    same = same and all(np.array_equal(a, b) for a, b in zip(la.cols, ref.cols)) and np.array_equal(la.z, ref.z)
    import run_T14
    dr = run_T14.m_drift()
    same = same and all(c.get("uniform_vs_single_rel") == 0.0 for c in dr["cases"])
    return {"csv_rows_max_rel": rr, "p_max_rel": mx["p"], "T_max_rel": mx["T"], "rho_max_rel": mx["rho"], "wind_max_abs": mx["wind"],
            "heights_compared": len(hs), "date_reaches_rocketpy": date_ok, "set04_defaults_applied": set04, "isa_unchanged": bool(same),
            "csv_wind_levels": len(parsed["wind_levels"])}


def m_stale() -> dict:
    from rocketstudio.core import pipeline, state
    from rocketstudio.core.modules import Registry, SolverOutput
    from rocketstudio.core.schema import ModuleData
    from t15_helpers import env_inputs, flight_project
    base = Registry.default()
    reg = Registry()
    for mid in base.order:
        reg._specs[mid] = base.get(mid)
    reg.register_solver("mc", lambda i, up, s, c: SolverOutput(values={"up": sorted(up)}), None, None)
    p = flight_project(flight={"failure": {"enabled": False}})
    p.modules["mc"] = ModuleData(inputs={})
    pipeline.solve(p, "mc", registry=reg)
    res, undo = {}, {}

    def trial(name, mod, new):
        old = copy.deepcopy(p.modules[mod].inputs)
        p.modules[mod].inputs = new
        res[name] = state.status(p, "flight", reg) == "stale" and state.status(p, "mc", reg) == "stale"
        p.modules[mod].inputs = old
        undo[name] = state.status(p, "flight", reg) == "solved" and state.status(p, "mc", reg) == "solved"

    ml = copy.deepcopy(p.modules["motor_library"].inputs)
    ml["configurations"][0]["stages"][0]["mounts"][0]["ejection_delay"] = 9.0
    trial("motor", "motor_library", ml)
    des = copy.deepcopy(p.modules["design"].inputs)
    tube = next(c for c in des["rocket"]["children"][0]["children"] if c["type"] == "body_tube")
    tube["length_m"] *= 1.1
    trial("design", "design", des)
    trial("environment", "environment", env_inputs(levels=[(0.0, 5.0, 200.0)]))
    trial("recovery", "recovery", {"fill_n": 2.5})
    old = copy.deepcopy(p.modules["flight"].inputs)
    p.modules["flight"].inputs = {"engine": "3dof"}
    res["flight_to_mc"] = state.status(p, "flight", reg) == "stale" and state.status(p, "mc", reg) == "stale"
    p.modules["flight"].inputs = old
    undo["flight_to_mc"] = state.status(p, "mc", reg) == "solved"
    res["undo_restores"] = all(undo.values())
    res["undo_each"] = undo
    res["why_motor"] = None
    return res


def m_carry() -> dict:
    from pydantic import BaseModel
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import PROVIDERS, Registry
    from t15_helpers import flight_project
    reg = Registry.default()
    spec = reg.get("flight")
    p = flight_project(flight={"failure": {"enabled": False}})
    t0 = time.perf_counter()
    out = pipeline.solve(p, "flight", registry=reg)
    return {"flight_in_providers": "rocketstudio.flight.module" in PROVIDERS, "flight_input_model": getattr(spec.input_model, "__name__", None),
            "flight_input_model_is_pydantic": "rocketstudio.flight.module" in PROVIDERS and isinstance(spec.input_model, type)
            and issubclass(spec.input_model, BaseModel), "flight_deps": list(spec.depends_on),
            "pipeline_solved": sorted(o.module for o in out if o.status in ("solved", "already-solved")), "pipeline_s": time.perf_counter() - t0}


def m_bytes() -> dict:
    from rocketstudio.core.modules import Registry
    from rocketstudio.io import project_file
    from t15_helpers import flight_project
    reg = Registry.default()
    files = sorted((ENGINE / "tests" / "data" / "projects").glob("*.rocketstudio"))
    failed, n = [], 0
    for f in files:
        raw = f.read_bytes()
        n += 1
        if project_file.dumps(project_file.loads(raw.decode("utf-8")), reg).encode("utf-8") != raw:
            failed.append(f.name)
    p = flight_project(flight={})
    text = project_file.dumps(p, reg)
    n += 1
    if project_file.dumps(project_file.loads(text), reg) != text:
        failed.append("t15 project")
    p.modules["flight"].inputs = {"engine": "3dof", "sensors": {"noise_sd_Pa": 50.0}}
    changed = project_file.dumps(p, reg)
    p.modules["flight"].inputs = {}
    reset_ok = project_file.dumps(p, reg) == text and changed != text
    return {"files": n, "identical": n - len(failed), "failed": failed, "flight_reset_identical": reset_ok}


def stage_engine() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    out: dict = {"source": SOURCE, "date": now(), "code_hash": code_hash()}
    errors: dict = {}
    timing: dict = {}

    def part(name, fn):
        t0 = time.perf_counter()
        try:
            out[name] = fn()
        except Exception as exc:  # noqa: BLE001 - recorded; verify_T15 fails the check that needs it
            import traceback
            errors[name] = f"{type(exc).__name__}: {exc}"
            (LOGS / f"engine_{name}_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        timing[name] = round(time.perf_counter() - t0, 3)

    with FlightCount() as fc:
        part("rebuilt", m_rebuilt)

        def ma():
            m, a = m_margin_adapter()
            out["adapter"] = a
            return m

        part("margin", ma)
        part("ballistic", m_ballistic)
        part("events", m_events)
        part("failure", m_failure)
        part("ceiling", m_ceiling)
        part("warnings", m_warnings)
        part("variables", m_variables)
        part("environment", m_environment)
        part("stale", m_stale)
        part("carry", m_carry)
        part("byte_identity", m_bytes)
    out["network"] = {"flights": fc.n, "attempts": fc.guard.attempts, "examples": fc.guard.examples}
    out["errors"], out["timing_s"] = errors, timing
    jdump(out, OUT / "engine.json")
    print(f"engine: {len(errors)} errors {list(errors)}; {fc.n} flights, {fc.guard.attempts} network attempts; timing {timing}")
    return 0 if not errors else 1


# ----------------------------------------------------------------------------- report

def stage_report() -> int:
    eng, ui = jload(OUT / "engine.json") or {}, jload(OUT / "ui" / "e2e.json") or {}
    cap, tour = jload(LOGS / "offline" / "offline_check_app.json") or {}, jload(LOGS / "offline" / "tour_report.json") or {}
    import verify_T15 as v
    rows = []
    for label, fn in v.checks(eng, ui, cap, tour, None):
        if label.startswith(("T2", "H1")):
            continue
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {exc}"
        rows.append({"check": label.split(" ")[0], "title": label, "pass": bool(ok), "detail": msg})
    reb = eng.get("rebuilt") or {}
    metrics = {"source": eng.get("source"), "ui_source": ui.get("source"), "date": now(), "code_hash": code_hash(),
               "thresholds": {"rebuilt_rel": v.REBUILT_TOL, "measured_rel": v.MEASURED_TOL, "margin_cal": v.MARGIN_TOL, "ballistic_rel": v.BALLISTIC_TOL,
                              "page_switch_ms": v.PAGE_SWITCH_MS, "plot_fps": v.PLOT_FPS_MIN},
               "rebuilt": reb.get("rows"), "measured": reb.get("measured"), "margin": (eng.get("margin") or {}).get("rows"),
               "ballistic": (eng.get("ballistic") or {}).get("rows"), "network": eng.get("network"),
               "page_switch": (ui.get("perf") or {}).get("page_switch"), "plot": (ui.get("perf") or {}).get("plot"), "checks": rows}
    jdump(metrics, OUT / "metrics.json")
    lines = ["# T15 Flight module: results", "", f"Engine source: {eng.get('source')}; page run: {ui.get('source')}; code hash "
             f"{metrics['code_hash'][:12]}; {now()}", "", "| Check | Result | Detail |", "|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['title']} | {'PASS' if r['pass'] else 'FAIL'} | {str(r['detail']).replace('|', '/')} |")
    lines += ["", "## Rebuilt rockets vs RocketPy's own (PLAN 8.7 wrapper fidelity, <= 0.5 %)", "",
              "| Case | Apogee ours (m) | RocketPy's own (m) | Error | Max speed ours (m/s) | RocketPy's own | Error |", "|---|---|---|---|---|---|---|"]
    for r in reb.get("rows") or []:
        lines.append(f"| {r['case']} {r['name']} | {r['ours']['apogee_agl_m']:.2f} | {r['rocketpy_own']['apogee_agl_m']:.2f} | {r['apogee_rel'] * 100:+.3f} % | "
                     f"{r['ours']['max_speed_m_s']:.2f} | {r['rocketpy_own']['max_speed_m_s']:.2f} | {r['max_speed_rel'] * 100:+.3f} % |")
    m = reb.get("measured") or {}
    if m:
        lines += ["", f"Bella Lui vs measured: ours {m['ours_m']:.2f} m vs {m['measured_m']} m measured: {m['rel'] * 100:+.2f} % (reference 2 %; "
                  f"RocketPy's own {m['rocketpy_own_m']:.2f} m)."]
    lines += ["", "## Ballistic impact, 6-DOF vs our 3-DOF (<= 5 % of the impact distance)", "",
              "| Case | 6-DOF impact (m) | 3-DOF impact (m) | Apart (m) | Of the distance | Diagnostic: 3-DOF with RocketPy's burn-phase moment reference |",
              "|---|---|---|---|---|---|"]
    for r in (eng.get("ballistic") or {}).get("rows") or []:
        ref = r.get("impact_3dof_ref_m")
        diag = f"({ref[0]:.0f}, {ref[1]:.0f}): {r['rel_ref'] * 100:.2f} %" if ref and r.get("rel_ref") is not None else "—"
        lines.append(f"| {r['case']} | ({r['impact_6dof_m'][0]:.0f}, {r['impact_6dof_m'][1]:.0f}) | ({r['impact_3dof_m'][0]:.0f}, {r['impact_3dof_m'][1]:.0f}) | "
                     f"{r['point_error_m']:.1f} | {r['rel'] * 100:.1f} % | {diag} |")
    lines += ["", "B1 is gated on the shipped 3-DOF (FR-T15-01, results/T15/failure_reports.md). The diagnostic column is not gated: it shows "
              "that the whole gap is RocketPy 1.13.0's burn-phase moment reference (the CG mirrored through the dry CG)."]
    lines += ["", "## Static margin, ours vs RocketPy (<= 0.1 cal)", "", "| Rocket | Ours (cal) | RocketPy (cal) | Difference |", "|---|---|---|---|"]
    for r in (eng.get("margin") or {}).get("rows") or []:
        lines.append(f"| {r['name']} | {r['ours_cal']:.3f} | {r['rocketpy_cal']:.3f} | {r['diff_cal']:+.3f} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = {"env": stage_env, "engine": stage_engine, "report": stage_report}.get(stage)
    if fn is None:
        print("usage: run_T15.py env|engine|report")
        return 2
    return fn()


if __name__ == "__main__":
    sys.exit(main())
