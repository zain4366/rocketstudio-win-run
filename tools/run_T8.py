"""run_T8: solid motor measurements (T8). Called by tools/run_T8.ps1, one stage at a time.

Stages
  env        versions of the engine venv (scikit-fmm, PyYAML, NumPy, SciPy, NASA CEA) and PyPI's
             newest releases of the two new pins                        -> results/T8/env.json
  engine     every engine measurement verify_T8 reads                   -> results/T8/engine.json,
             the V-SOL cases in the golden harness                      -> results/T8/golden.json
  openmotor  our side of the dev-only openMotor cross-check, joined with what
             tools/t8/openmotor_run.py measured in the openMotor venv     -> results/T8/openmotor.json
  report     metrics (code hash) and a summary                          -> results/T8/metrics.json, summary.md

Every result file says where it was measured: "laptop" (engine) and "laptop-openmotor" (cross-
check) only when ROCKET_T8_SOURCE says so (run_T8.ps1 sets it); anything else, e.g. a cloud dry
run, is recorded under another name and never counts in verify_T8.

Usage:  python tools/run_T8.py <stage>
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T8"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests" / "fuzz"))

SOURCE = os.environ.get("ROCKET_T8_SOURCE", "cloud-dry-run")
OM_SOURCE = "laptop-openmotor" if SOURCE == "laptop" else f"{SOURCE}-openmotor"
FUZZ_N = 2000
CANCEL_N = 7
RIC_DIR = ENGINE / "tests" / "data" / "ric"
OM_MOTORS = ("bates_knsb.ric", "finocyl_apcp.ric", "moon_apcp.ric")


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _app_name() -> str:
    return json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]


def redact(obj, name: str | None = None):
    """Product name -> <APP_NAME> in result files (verify_T0 C4; same as run_T5 and run_T7)."""
    name = name or _app_name()
    if isinstance(obj, str):
        return obj.replace(name, "<APP_NAME>")
    if isinstance(obj, dict):
        return {k: redact(v, name) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v, name) for v in obj]
    return obj


def _clean(obj):
    """JSON-safe: non-finite floats become null."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(redact(_clean(obj)), indent=1, ensure_ascii=False, default=str, allow_nan=False) + "\n", encoding="utf-8")


def code_hash() -> str:
    """Hash of everything T8's measured numbers depend on (verify_T8 H2). POSIX path order, LF."""
    pats = ["engine/rocketstudio/solid/*.py", "engine/rocketstudio/io/*.py", "engine/rocketstudio/propellants/*.py",
            "engine/rocketstudio/core/*.py", "engine/rocketstudio/api/*.py", "engine/rocketstudio/thermo/*.py",
            "engine/rocketstudio/cli/*.py", "engine/requirements.txt", "data/propellants/*.json", "data/propellants/tables/*.json",
            "data/credibility/*.json", "validation/cases/V-SOL-*/case.yaml", "engine/tests/golden/V-SOL-*.json",
            "engine/tests/data/ric/*.ric", "engine/tests/unit/test_solid_*.py", "engine/tests/unit/test_api_t8_*.py",
            "engine/tests/unit/t8_helpers.py", "engine/tests/fuzz/*.py", "app/ui/shell/js/pages/propellants.js",
            "tools/run_T8.py", "tools/t8/*.py"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _err(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:300]


def _part(name: str, fn, out: dict, errors: dict) -> None:
    """Run one measurement; a failure is recorded and the others still run (PLAN 11.0 rule 3)."""
    t = time.perf_counter()
    print(f"-- {name}", flush=True)
    try:
        out[name] = fn()
    except Exception as exc:  # noqa: BLE001
        import traceback
        errors[name] = _err(exc)
        (LOGS / f"error_{name}.txt").write_text(traceback.format_exc(), encoding="utf-8")
        print(f"   FAILED: {errors[name]}", flush=True)
    print(f"   {time.perf_counter() - t:.1f} s", flush=True)


# ----------------------------------------------------------------------------- env

def _version(dist: str) -> str | None:
    try:
        from importlib.metadata import version
        return version(dist)
    except Exception:  # noqa: BLE001
        return None


def stage_env() -> int:
    env = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(),
           "versions": {d: _version(d) for d in ("scikit-fmm", "PyYAML", "numpy", "scipy", "pydantic", "cea", "pytest")},
           "skfmm_importable": importlib.util.find_spec("skfmm") is not None}
    pins = {}
    for line in (ENGINE / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if "==" in line and not line.strip().startswith("#"):
            k, v = line.split("==", 1)
            pins[k.strip()] = v.strip()
    env["pins"] = {k: pins.get(k) for k in ("scikit-fmm", "PyYAML")}
    env["installed_matches_pin"] = {k: _version(k) == pins.get(k) for k in ("scikit-fmm", "PyYAML")}
    pypi = {}
    for d in ("scikit-fmm", "PyYAML"):
        p = subprocess.run([sys.executable, "-m", "pip", "index", "versions", d, "--disable-pip-version-check"],
                           capture_output=True, text=True)
        pypi[d] = (p.stdout.strip().splitlines() or [p.stderr.strip()[:200]])[0]
    env["pypi_latest"] = pypi
    if env["skfmm_importable"]:
        import numpy as np
        import skfmm
        x = np.linspace(-1, 1, 101)
        X, Y = np.meshgrid(x, x)
        d = skfmm.distance(np.hypot(X, Y) - 0.5, dx=float(x[1] - x[0]))     # a NumPy scalar is refused
        env["skfmm_smoke_max_err"] = float(np.abs(d - (np.hypot(X, Y) - 0.5)).max())
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    ok = env["skfmm_importable"] and all(env["installed_matches_pin"].values())
    return 0 if ok else 1


# ----------------------------------------------------------------------------- engine parts

def part_kn() -> dict:
    from rocketstudio.solid import burnback, checks, fmm
    cases = []
    for name, shape, seg in checks.KN_CASES:
        r = checks.kn_vs_analytic(seg, map_size=burnback.MAP_DEFAULT, backend="auto")
        cases.append({"name": name, "shape": shape, "path": r["path"], "points": r["points"], "web_fraction": r["web_fraction"],
                      "max_rel": r["max_rel"], "mean_rel": r["mean_rel"], "closure": r["closure"], "backend": r["backend"]})
    return {"map": burnback.MAP_DEFAULT, "backend": fmm.backend_label("auto"), "cases": cases}


def part_own_fmm() -> dict:
    from rocketstudio.solid import burnback, checks, fmm
    worst_a, worst_s = 0.0, 0.0
    for name, shape, seg in checks.KN_CASES:
        worst_a = max(worst_a, checks.kn_vs_analytic(seg, map_size=burnback.MAP_DEFAULT, backend="own")["max_rel"])
        worst_s = max(worst_s, checks.backend_agreement(seg, burnback.MAP_DEFAULT) if fmm.have_skfmm() else math.nan)
    return {"map": burnback.MAP_DEFAULT, "grains": len(checks.KN_CASES), "kn_max_rel_analytic": worst_a,
            "kn_max_rel_vs_skfmm": worst_s if fmm.have_skfmm() else None}


def part_convergence() -> dict:
    from rocketstudio.solid import burnback, checks
    m = checks.demo_motors()
    web = [checks.convergence_row(k, m[k], "web_steps", burnback.WEB_STEPS_DEFAULT, burnback.WEB_STEPS_FINE)
           for k in checks.CONVERGENCE_MOTORS]
    mp = [checks.convergence_row(k, m[k], "map_size", burnback.MAP_DEFAULT, burnback.MAP_FINE) for k in checks.CONVERGENCE_MOTORS]
    return {"web_steps": web, "map_size": mp}


def part_impulse() -> list:
    from rocketstudio.solid import checks
    m = checks.demo_motors()
    return [checks.impulse_row(k, m[k], tr) for k in checks.IMPULSE_MOTORS for tr in (False, True)]


def part_grains() -> dict:
    import numpy as np
    from rocketstudio.solid import burnback, checks, grains
    shapes = []
    for shape, seg in checks.SHAPE_EXAMPLES.items():
        try:
            burnback.clear_cache()
            t = burnback.segment_table(seg)
            shapes.append({"shape": shape, "path": t.cs.path, "web_m": t.web_burnout, "area_initial_m2": float(t.burning_area(0.0)),
                           "points": int(len(t.cs.w)) if t.cs.w is not None else burnback.WEB_STEPS_DEFAULT + 1,
                           "volume_rel": burnback.volume_check(t), "closure": t.cs.closure, "backend": t.cs.backend or None})
        except Exception as exc:  # noqa: BLE001
            shapes.append({"shape": shape, "error": _err(exc)})
    D, d, L = 0.075, 0.022, 0.1
    ring, port = 0.25 * math.pi * (D * D - d * d), math.pi * d * L
    inh = []
    for case, flags, want in (("none", {}, port + 2 * ring), ("forward", {"forward": True}, port + ring),
                              ("both", {"forward": True, "aft": True}, port), ("port", {"port": True}, 2 * ring)):
        t = burnback.segment_table({"shape": "bates", "outer_diameter_m": D, "length_m": L, "core_diameter_m": d, "inhibited": flags})
        inh.append({"case": case, "area_m2": float(t.burning_area(0.0)), "analytic_m2": want,
                    "rel": abs(float(t.burning_area(0.0)) - want) / want})
    # the same inhibited cases through the fast-marching map of a star grain: ends change the area by exactly the end faces
    star = checks.SHAPE_EXAMPLES["star"]
    a0 = float(burnback.segment_table(star).burning_area(0.0))
    a1 = float(burnback.segment_table(dict(star, inhibited={"forward": True})).burning_area(0.0))
    cs = burnback.segment_table(star).cs
    end = cs.grain_area - cs.port_area0
    inh.append({"case": "star, forward end", "area_m2": a1, "analytic_m2": a0 - end, "rel": abs(a1 - (a0 - end)) / (a0 - end)})
    _ = (np, grains)
    return {"shapes": shapes, "inhibited": inh}


def part_hand() -> list:
    from rocketstudio.solid import checks
    return checks.hand_calculations()


def part_ballistics() -> dict:
    import numpy as np
    from rocketstudio.solid import ballistics, burnback, checks, motor
    m = checks.demo_motors()["BATES x3"]
    out = checks.solve(m)
    n = out.values["nominal"]
    c = n["curves"]
    law = motor.make_law(m["propellant"])
    T = n["grain_temperature_K"]
    p = np.array(c["pc_Pa"], dtype=float)
    t = np.array(c["t_s"], dtype=float)
    marched = (t >= n["t_ignition_s"]) & (t <= n["t_web_burnout_s"]) & (np.array(c["burning_area_m2"], dtype=float) > 0)
    rates_ok = all(abs(r - law.rate(float(pp), T)) <= 1e-6 * max(r, 1e-300) for r, pp in zip(np.array(c["burn_rate_m_s"])[marched], p[marched]))
    in_data = all(law.in_data(float(pp)) for pp in p[marched])
    # thrust identity on the solver's own channels (the stored curves are rounded to 9 figures)
    mi = __import__("rocketstudio.solid.module", fromlist=["SolidInputs"]).SolidInputs.model_validate(m)
    d = mi.model_dump(mode="python")
    d["segments"] = [sg.geometry() for sg in mi.segments]
    s_ = motor.settings_in_force({})
    geo = burnback.motor_geometry(d["segments"], map_size=s_["map_size"], web_steps=s_["web_steps"])
    full = motor.simulate_all(d, geo, s_)["runs"]["nominal"].channels
    f_vac, f_amb = full["thrust_vac_N"], full["thrust_amb_N"]
    on = f_amb > 0
    pa_ae = n["ambient_p_Pa"] * n["exit_area_m2"]
    sep_over = checks.solve(dict(m, nozzle={"throat_diameter_m": 0.014, "exit_diameter_m": 0.014 * math.sqrt(40.0)})).values
    sep_ok = checks.solve(dict(m, nozzle={"throat_diameter_m": 0.014, "exit_diameter_m": 0.014 * math.sqrt(6.0)})).values
    _ = (ballistics, burnback)
    return {
        "motor": "BATES x3 (KNSB reference values, library burn-rate law)",
        "ignition": {"criterion": n["ignition"]["criterion"], "p_end_over_first_quasi_steady": n["ignition"]["p_end_over_first_quasi_steady"],
                     "t_ignition_s": n["t_ignition_s"]},
        "burn_end": dict(n["burn_end"], t_tailoff_s=n["t_tailoff_s"]),
        "ranges": {"ranges": n["burn_rate_ranges"], "ranges_used": n["burn_rate_ranges_used"],
                   "all_points_in_own_range": bool(rates_ok and in_data), "rates_match_law": rates_ok, "pressures_inside_data": in_data},
        "channels": sorted(c),
        "thrust": {"vac_minus_amb_rel": float(np.max(np.abs((f_vac[on] - f_amb[on]) - pa_ae)) / pa_ae)},
        "separation": {"overexpanded_flag": sep_over["nominal"]["separation"]["flag"], "adapted_flag": sep_ok["nominal"]["separation"]["flag"],
                       "overexpanded_pe_over_pa_min": sep_over["nominal"]["separation"]["pe_over_pa_min"]},
        "summary": {k: n[k] for k in ("total_impulse_Ns", "burn_time_s", "pc_max_Pa", "isp_s", "kn_initial", "kn_max",
                                      "port_to_throat_initial", "mass_flux_max_kg_m2s", "lstar_mean_m")},
    }


def part_erosive_temperature() -> tuple[dict, dict]:
    from rocketstudio.solid import checks, erosive
    m = checks.demo_motors()["BATES x3"]
    m["propellant"] = checks.demo_propellant(viscosity=8.0e-5)
    w = checks.solve(m).values["erosive"]
    w["formula_rel"] = abs((1 + erosive.K1 * (max(w["g_max"], erosive.G_THRESHOLD) ** 0.8 - erosive.G_THRESHOLD ** 0.8)) - w["max_ratio"]) / w["max_ratio"]
    wo = checks.solve(checks.demo_motors()["BATES x3"]).values["erosive"]
    # temperature: end burner, one burn-rate range, classic quasi-steady (neutral: the peak is the steady value)
    nm = {"propellant": {"reference": checks.DEMO_REFERENCE, "density_kg_m3": 1890.0,
                         "burn_rate": {"library_id": "KNSU (Nakka)", "sigma_p_per_K": checks.SIGMA_DEMO}},
          "segments": [checks.SHAPE_EXAMPLES["end_burner"]],
          "nozzle": {"throat_diameter_m": 0.0045, "exit_diameter_m": 0.0045 * math.sqrt(8)}}
    v = checks.solve(nm, {"transients": False}).values
    pk = v["temperature"]["peak_pc_Pa"]
    n = 0.319
    k = math.exp(checks.SIGMA_DEMO * v["temperature"]["delta_K"] / (1 - n))
    temp = {"T_nominal_K": v["temperature"]["T_nominal_K"], "delta_K": v["temperature"]["delta_K"], "peak_pc_Pa": pk,
            "sigma_p_per_K": checks.SIGMA_DEMO, "n": n, "expected_ratio": k,
            "hot_ratio_rel": abs(pk["hot"] / pk["nominal"] / k - 1), "cold_ratio_rel": abs(pk["nominal"] / pk["cold"] / k - 1),
            "case_check_uses": v["temperature"]["case_check_uses"],
            "note": "sigma_p 0.002 1/K is a demonstration value (no published value for KNSB); the check is of the model, not the data"}
    return {"with_viscosity": w, "without_viscosity": wo}, temp


def part_case() -> dict:
    from rocketstudio.solid import case, checks
    base = {"inner_diameter_m": 0.0762, "wall_thickness_m": 0.003, "yield_strength_Pa": 276e6, "ultimate_strength_Pa": 310e6,
            "material": "6061-T6 (strengths entered for the check)"}
    m = checks.demo_motors()["BATES x3"]
    m["case"] = dict(base, retention={"type": "bolts", "count": 8, "bolt_diameter_m": 0.006, "bolt_minor_diameter_m": 0.0048,
                                      "edge_distance_m": 0.012, "bolt_shear_strength_Pa": 480e6})
    v = checks.solve(m).values
    c = v["case"]
    p = c["design_pressure_Pa"]
    ring = case.check(dict(base, retention={"type": "snap_ring", "ring_thickness_m": 0.0015, "groove_depth_m": 0.001,
                                            "edge_distance_m": 0.01, "ring_shear_strength_Pa": 600e6}), p)["retention"]
    F = p * math.pi * 0.0762 ** 2 / 4
    hoop = p * 0.0381 / 0.003
    sy = 276e6
    states = {"above_target": case.check(dict(base, wall_thickness_m=0.003), sy / 2.5 * 0.003 / 0.0381)["state"],
              "between": case.check(base, sy / 1.75 * 0.003 / 0.0381)["state"],
              "below_warn": case.check(base, sy / 1.2 * 0.003 / 0.0381)["state"]}
    return {"hoop_rel": abs(c["hoop_stress_Pa"] - hoop) / hoop, "pressure_from": c["pressure_from"],
            "design_pressure_Pa": p, "hot_peak_Pa": v["hot"]["pc_max_Pa"], "sf_target": c["sf_target"], "sf_warn": c["sf_warn"],
            "safety_factor_yield": c["safety_factor_yield"], "states": states,
            "retention": {"bolts": c["retention"], "snap_ring": ring,
                          "force_rel": abs(c["retention"]["closure_force_N"] - F) / F}}


def part_sizing() -> dict:
    from rocketstudio.solid import checks
    t = {"total_impulse_Ns": 2000.0, "burn_time_s": 2.0, "max_pc_Pa": 6.0e6, "grain_od_m": 0.070}
    t0 = time.perf_counter()
    out = checks.solve({"mode": "sizing", "propellant": checks.demo_propellant(), "sizing": t})
    z = out.values["sizing"]
    return {"targets": t, "proposal": z["proposal"], "comparison": z["comparison"], "peak_checked_at": z["peak_checked_at"],
            "iterations": z["iterations"], "limits": z["limits"], "seconds": time.perf_counter() - t0, "warnings": out.warnings}


def part_files() -> dict:
    import xml.etree.ElementTree as ET

    from rocketstudio.io import dxf_min, eng
    from rocketstudio.solid import checks, export, module
    m = checks.demo_motors()["BATES x3"]
    m["hardware"] = {"dry_mass_kg": 1.1, "outer_diameter_m": 0.0822, "length_m": 0.34}
    mi = module.SolidInputs.model_validate(m)
    v = module.solve(mi, {}, {}, None).values
    inputs = {"segments": [s.geometry() for s in mi.segments], "nozzle": mi.nozzle.model_dump(mode="python")}
    text = export.to_eng(v)
    back = eng.read(text)[0]
    hw = v["hardware"]
    hdr_ok = (abs(back["diameter_m"] - hw["outer_diameter_m"]) < 1e-5 and abs(back["length_m"] - hw["length_m"]) < 1e-4
              and abs(back["propellant_mass_kg"] - hw["propellant_mass_kg"]) < 1e-4 and abs(back["total_mass_kg"] - hw["loaded_mass_kg"]) < 1e-4)
    root = ET.fromstring(export.to_rse(v))
    ms = [float(x.get("m")) for x in root.iter("eng-data")]
    ts = [float(x.get("t")) for x in root.iter("eng-data")]
    fs = [float(x.get("f")) for x in root.iter("eng-data")]
    it_rse = sum(0.5 * (fs[i] + fs[i + 1]) * (ts[i + 1] - ts[i]) for i in range(len(ts) - 1))
    csv = export.read_csv(export.to_csv(v))
    rt = max(abs((a or 0) - (b or 0)) / max(abs(b or 0), 1e-300) for k in csv for a, b in zip(csv[k], v["nominal"]["curves"][k]))
    dx = export.to_dxf(v, inputs)
    worst, n_ent = 0.0, 0
    for name, ents in (("section", export.section_entities(inputs)), ("port", export.port_entities(inputs))):
        doc = dxf_min.read(dx[name])
        lines = [e for e in ents if e[0] != "circle"]
        n_ent += len(ents)
        for e, got in zip(lines, doc["polylines"]):
            want = [[e[1], e[2]], [e[3], e[4]]] if e[0] == "line" else e[1]
            worst = max(worst, max(math.dist(a, b) for a, b in zip(want, got["points"])))
        for e, c in zip([e for e in ents if e[0] == "circle"], doc["circles"]):
            worst = max(worst, abs(c["radius"] - e[3]), math.dist(c["centre"], [e[1], e[2]]))
        if len(doc["polylines"]) != len(lines):
            worst = math.inf
    it = v["nominal"]["total_impulse_Ns"]
    return {"eng": {"roundtrip_identical": eng.write(back) == text, "header_fields_equal": hdr_ok, "points": len(back["points"]),
                    "last_thrust_zero": back["points"][-1][1] == 0.0, "has_masses_diameter_length": hdr_ok and back["total_mass_kg"] > back["propellant_mass_kg"],
                    "impulse_rel": abs(back["total_impulse_Ns"] - it) / it, "text_head": text.splitlines()[:6]},
            "rse": {"well_formed": root.find(".//engine") is not None, "impulse_rel": abs(it_rse - it) / it,
                    "mass_decreasing": all(a >= b for a, b in zip(ms, ms[1:])), "points": len(ts)},
            "csv": {"columns_si": all(k.endswith(("_s", "_m", "_Pa", "_N", "_m2", "_kg_s", "_kg_m2s", "_m3", "_kg", "_m_s")) or k in ("kn", "cf_amb", "port_to_throat", "port_mach") for k in csv),
                    "rows": len(csv["t_s"]), "roundtrip_rel": rt, "columns": sorted(csv)},
            "dxf": {"reread_max_m": worst, "entities": n_ent, "drawings": sorted(dx, reverse=True)}}


def part_ric() -> dict:
    from rocketstudio.solid import ric
    from rocketstudio.io.errors import MotorFileError
    from rocketstudio.solid import checks
    files = []
    for p in sorted(RIC_DIR.glob("*.ric")):
        if p.stem == "unsupported_conical":
            continue
        row = {"file": p.name, "imported": False, "simulated": False}
        try:
            r = ric.read(p.read_bytes(), p.name)
            row.update(imported=True, grain_types=r["meta"]["grain_types"], warnings=r["warnings"])
            v = checks.solve(r["inputs"], r["settings"]).values["nominal"]
            row.update(simulated=True, it_Ns=v["total_impulse_Ns"], pc_max_Pa=v["pc_max_Pa"], burn_time_s=v["burn_time_s"])
        except Exception as exc:  # noqa: BLE001
            row["error"] = _err(exc)
        files.append(row)
    un = {"refused": False}
    try:
        ric.read((RIC_DIR / "unsupported_conical.ric").read_bytes())
    except MotorFileError as exc:
        un = {"refused": True, "error_code": exc.code, "names_grain": "Conical" in exc.message, "message": exc.message}
    import fuzz_importers as fz
    tags = fz.yaml_tag_probes()
    return {"files": files, "unsupported": un, "python_tags_executed": tags["side_effects"] != 0 or tags["refused"] != tags["probes"]}


def part_fuzz() -> dict:
    import fuzz_importers as fz
    out = {k: fz.run(k, FUZZ_N, seed=8) for k in ("eng", "ric", "dxf")}
    out["yaml_tags"] = fz.yaml_tag_probes()
    return out


def part_thermo_source() -> dict:
    from rocketstudio.solid import checks
    base = checks.demo_motors()["BATES x3"]
    lib = {"library_id": "KNSB", "density_kg_m3": 1841.0, "burn_rate": {"library_id": "KNSB (Nakka)"}}
    cases = []
    for name, prop, order in (("library_cea", lib, ["cea"]), ("library_table", lib, ["table"]),
                              ("reference_values", base["propellant"], None)):
        row = {"name": name}
        try:
            out = checks.solve(dict(base, propellant=prop), {"thermo_sources": order} if order else {})
            v = out.values
            row.update(kind=v["source_kind"], label=v["source"], badge=v["badge"], thermo_badge=v["thermo"]["badge"],
                       through_chain=v["thermo"]["through"] == "rocketstudio.propellants.sources", burn_rate_source=v["burn_rate"]["source"],
                       credibility=[c.method_id + " " + c.badge for c in out.credibility])
        except Exception as exc:  # noqa: BLE001
            row["error"] = _err(exc)
        cases.append(row)
    return {"cases": cases}


def part_project() -> dict:
    import copy
    import tempfile

    from rocketstudio.core import pipeline, schema, state
    from rocketstudio.io import project_file
    from rocketstudio.solid import checks, project_link
    p = schema.new_project("t8-check")
    p.modules["solid"] = schema.ModuleData(inputs=copy.deepcopy(checks.demo_motors()["BATES x3"]))
    out = pipeline.solve(p, "solid")
    res = p.results.get("solid")
    li = project_link.loss_inputs(p)
    st = {"before": state.status(p, "solid")}
    p.modules["solid"].inputs["nozzle"]["throat_diameter_m"] = 0.015
    st["after_throat_change"] = state.status(p, "solid")
    p.modules["solid"].inputs["nozzle"]["throat_diameter_m"] = 0.014
    st["after_undo"] = state.status(p, "solid")
    # the page: the losses route takes the motor's values over the page's (test_api_t8_losses.py)
    env = dict(os.environ, PYTHONPATH=str(ENGINE))
    t = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(ENGINE / "tests/unit/test_api_t8_losses.py")],
                       capture_output=True, text=True, env=env, cwd=str(ROOT))
    page_js = (ROOT / "app/ui/shell/js/pages/propellants.js").read_text(encoding="utf-8")
    page_static = "/v1/propellants/loss-inputs" in page_js and "pageOwned(" in page_js
    cli = {}
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        proj = tdp / "m.rocketstudio"

        def run(name, *args):
            r = subprocess.run([sys.executable, "-m", "rocketstudio", *args], capture_output=True, text=True, env=env, cwd=td)
            cli[name] = {"exit_code": r.returncode, "tail": (r.stdout + r.stderr).strip().splitlines()[-1:] if r.returncode else []}
        run("import-ric", "solid", "import-ric", str(RIC_DIR / "bates_knsb.ric"), "--project", str(proj), "--out", str(tdp / "in.json"))
        run("solve", "solve", "solid", str(proj), "--no-store")
        run("export", "solid", "export", str(proj), "--out", str(tdp / "out"))
        run("simulate", "solid", "simulate", str(tdp / "in.json"))
        (tdp / "size.json").write_text(json.dumps({"propellant": checks.demo_propellant(), "sizing": {
            "total_impulse_Ns": 1500, "burn_time_s": 1.8, "max_pc_Pa": 6e6, "grain_od_m": 0.06}}))
        run("size", "solid", "size", str(tdp / "size.json"))
        (tdp / "bad.ric").write_text("data: !!python/object/apply:os.getcwd []\n")
        run("bad_file", "solid", "import-ric", str(tdp / "bad.ric"))
        exported = sorted(x.name for x in (tdp / "out").iterdir()) if (tdp / "out").is_dir() else []
        _ = project_file
    return {"pipeline_status": out[-1].status if out else None,
            "credibility_badge": res.values.get("badge") if res is not None and res.status == "solved" else None,
            "loss_inputs": li, "page_preferences_used": not (t.returncode == 0 and page_static),
            "page_check": {"api_test": "engine/tests/unit/test_api_t8_losses.py", "api_test_passed": t.returncode == 0,
                           "page_code_uses_project_values": page_static, "pytest_tail": t.stdout.strip().splitlines()[-1:],
                           "note": "the installed-app check of the page arrives with the Motor pages (T9)"},
            "stale": st, "cli": cli, "exported": exported}


def part_cancel() -> dict:
    from rocketstudio.solid import checks
    return {"burnback": checks.cancel_samples("burnback", CANCEL_N, backend="auto"),
            "sizing": checks.cancel_samples("sizing", CANCEL_N)}


def part_golden() -> dict:
    from rocketstudio.core import golden
    # every V-SOL case on disk (verify_T8 A1 wants them all; T21 added V-SOL-12, whose golden run_T21's golden stage seeds first)
    ids = sorted(p.parent.name for p in (ROOT / "validation" / "cases").glob("V-SOL-*/case.yaml"))
    rep = golden.run(only=ids, log=lambda s: print("   " + s, flush=True))
    return {"source": SOURCE, "pass": rep["pass"],
            "cases": [{"id": c["id"], "reference": (c.get("reference") or {}).get("status"), "golden": (c.get("golden") or {}).get("status"),
                       "summary": (c.get("reference") or {}).get("summary"), "seconds": c.get("seconds")} for c in rep["cases"]]}


def stage_engine() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    from rocketstudio.solid import fmm
    t0 = time.perf_counter()
    out: dict = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(),
                 "fmm_backend": fmm.backend_label("auto"), "code_hash": code_hash()}
    errors: dict = {}
    _part("kn_analytic", part_kn, out, errors)
    _part("own_fmm", part_own_fmm, out, errors)
    _part("convergence", part_convergence, out, errors)
    _part("impulse", part_impulse, out, errors)
    _part("hand_calc", part_hand, out, errors)
    _part("grains", part_grains, out, errors)
    _part("ballistics", part_ballistics, out, errors)
    tmp: dict = {}
    _part("erosive_temperature", part_erosive_temperature, tmp, errors)
    if "erosive_temperature" in tmp:
        out["erosive"], out["temperature"] = tmp["erosive_temperature"]
    _part("case", part_case, out, errors)
    _part("sizing", part_sizing, out, errors)
    _part("files", part_files, out, errors)
    _part("ric", part_ric, out, errors)
    _part("fuzz", part_fuzz, out, errors)
    _part("thermo_source", part_thermo_source, out, errors)
    _part("project", part_project, out, errors)
    _part("cancel", part_cancel, out, errors)
    gold: dict = {}
    _part("golden", part_golden, gold, errors)
    out["errors"] = errors
    out["seconds"] = time.perf_counter() - t0
    jdump(out, OUT / "engine.json")
    if "golden" in gold:
        jdump(gold["golden"], OUT / "golden.json")
    print(f"engine: {len(errors)} parts failed ({', '.join(errors) or 'none'}); {out['seconds']:.0f} s")
    return 1 if errors else 0


# ----------------------------------------------------------------------------- openMotor (our side)

def stage_openmotor() -> int:
    """Join openMotor's numbers (tools/t8/openmotor_run.py, logs/openmotor_raw.json) with ours for
    the same motors, compared like with like: divergence 0 in both, openMotor's fixed thrust
    factors applied to ours as nozzle efficiency, classic quasi-steady (openMotor has no ignition
    or tail-off transient), openMotor's burnout thrust threshold and map size."""
    from rocketstudio.solid import ric
    from rocketstudio.solid import checks
    raw = jload(LOGS / "openmotor_raw.json")
    if not raw:
        print("logs/openmotor_raw.json missing: run tools/t8/openmotor_run.py in the openMotor venv first (run_T8.ps1 -Stage openmotor)")
        return 1
    motors = []
    for om in raw["motors"]:
        r = ric.read((RIC_DIR / om["file"]).read_bytes(), om["file"])
        inp = r["inputs"]
        inp["nozzle"]["half_angle_rad"] = 0.0
        inp["nozzle"]["efficiency"] = om["factors"]["delivered_factor"]
        settings = dict(r["settings"], transients=False)
        v = checks.solve(inp, settings).values["nominal"]
        ours = {"pc_max_Pa": v["pc_max_Pa"], "it_Ns": v["total_impulse_Ns"], "burn_time_s": v["burn_time_s"],
                "propellant_mass_kg": v["propellant_mass_kg"], "isp_s": v["isp_s"]}
        rel = {k: abs(ours[k] - om[k]) / abs(om[k]) for k in ("pc_max_Pa", "it_Ns", "burn_time_s", "propellant_mass_kg")}
        motors.append({"name": om["file"], "ours": ours, "openmotor": {k: om[k] for k in ("pc_max_Pa", "it_Ns", "burn_time_s", "propellant_mass_kg", "isp_s")},
                       "rel": rel, "openmotor_errors": om["errors"], "factors": om["factors"], "settings": settings})
        print(f"{om['file']}: Pc,max {rel['pc_max_Pa']:.2%}, It {rel['it_Ns']:.2%}, burn time {rel['burn_time_s']:.2%}, "
              f"propellant mass {rel['propellant_mass_kg']:.3%}")
    doc = {"source": OM_SOURCE, "openmotor_commit": raw["openmotor_commit"], "openmotor_python": raw.get("python"), "bundled": False,
           "method": stage_openmotor.__doc__.split("\n\n")[0].replace("\n    ", " "), "motors": motors}
    jdump(doc, OUT / "openmotor.json")
    return 0


# ----------------------------------------------------------------------------- report

def _f(x, nd=2):
    return "-" if x is None else f"{x:.{nd}f}"


def stage_report() -> int:
    eng, om, gold = jload(OUT / "engine.json") or {}, jload(OUT / "openmotor.json") or {}, jload(OUT / "golden.json") or {}
    h = code_hash()
    m = {"task": "T8", "source": SOURCE, "code_hash": h, "engine_code_hash": eng.get("code_hash"),
         "engine_current": eng.get("code_hash") == h, "engine_errors": eng.get("errors"), "golden_pass": gold.get("pass"),
         "openmotor_source": om.get("source"), "date": time.strftime("%Y-%m-%dT%H:%M:%S")}
    jdump(m, OUT / "metrics.json")
    lines = [f"# T8 results ({SOURCE}, {m['date']})", "", f"code hash {h[:12]}; engine.json current: {m['engine_current']}", ""]
    if eng.get("kn_analytic"):
        lines.append("## Kn vs analytic (512^2, " + str(eng["kn_analytic"]["backend"]) + ")")
        lines += [f"- {c['name']}: max {c['max_rel']:.3%}" for c in eng["kn_analytic"]["cases"]]
    if eng.get("hand_calc"):
        lines.append("## Published hand calculations")
        lines += [f"- {e['id']} {r['quantity']}: ours {r['ours']:.5g}, published {r['published']:g} ({r['rel']:.2%})"
                  for e in eng["hand_calc"] for r in e["rows"]]
    if om.get("motors"):
        lines.append(f"## openMotor {str(om.get('openmotor_commit'))[:7]} (dev-only)")
        lines += [f"- {x['name']}: Pc,max {x['rel']['pc_max_Pa']:.2%}, It {x['rel']['it_Ns']:.2%}, burn time {x['rel']['burn_time_s']:.2%}"
                  for x in om["motors"]]
    if eng.get("cancel"):
        lines.append("## Cancel")
        lines += [f"- {k}: worst {_f(max(v['cancel_ms'] or [math.nan]), 0)} ms of {len(v['cancel_ms'])}" for k, v in eng["cancel"].items()]
    if eng.get("errors"):
        lines += ["## Failed parts"] + [f"- {k}: {v}" for k, v in eng["errors"].items()]
    (OUT / "summary.md").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
    print("\n".join(lines))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "openmotor": stage_openmotor, "report": stage_report}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in STAGES:
        print(__doc__)
        sys.exit(2)
    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    sys.exit(STAGES[sys.argv[1]]())
