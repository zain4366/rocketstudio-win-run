"""run_T19: the measurements verify_T19 reads (results/T19/), on the laptop (PLAN 11.0 rule 3; T19).

Stages (python tools/run_T19.py <stage>):
  env      versions in the engine venv and the build venv                                  -> results/T19/env.json
  engine   every measured part of verify_T19 (R1 M1 N1 D1 S1 B1 V1 W1 G1 C1 H1 Z1 O1 P1)   -> results/T19/engine.json
  golden   the V-HYB cases in the golden harness (missing goldens seeded once)             -> results/T19/golden.json
  report   metrics.json with the code hash, summary.md with one row per check
The source written is $ROCKET_T19_SOURCE ("laptop" from run_T19.ps1); anything else never counts (verify_T19 T1).
Each part runs on its own: a failing part is recorded with its error and the others still run.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T19"
LOGS = OUT / "logs"
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "tools"))
SOURCE = os.environ.get("ROCKET_T19_SOURCE", "dev")


def code_hash() -> str:
    """Hash of everything T19's measured numbers depend on (verify_T19 H2). POSIX path order, LF."""
    pats = ["engine/rocketstudio/hybrid/*.py", "engine/rocketstudio/api/t19.py", "engine/rocketstudio/core/*.py",
            "engine/rocketstudio/propellants/*.py", "engine/rocketstudio/thermo/*.py", "engine/rocketstudio/solid/export.py",
            "engine/rocketstudio/solid/ballistics.py", "engine/rocketstudio/io/*.py", "engine/rocketstudio/cli/*.py",
            "engine/requirements.txt", "data/regression_laws.json", "data/hybrid/grids/*.json", "data/propellants/*.json",
            "validation/cases/V-HYB-*/case.yaml", "engine/tests/unit/test_hybrid_*.py", "engine/tests/unit/t19_helpers.py",
            "tools/run_T19.py", "tools/t19/*.py"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _err(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:400]


def _part(name: str, fn, out: dict) -> None:
    t = time.perf_counter()
    print(f"-- {name}", flush=True)
    try:
        out[name] = fn()
    except Exception as exc:  # noqa: BLE001
        out[name] = {"error": _err(exc)}
        (LOGS / f"error_{name}.txt").write_text(traceback.format_exc(), encoding="utf-8")
    out.setdefault("_seconds", {})[name] = round(time.perf_counter() - t, 2)
    print(f"   {name}: {'ERROR ' + out[name]['error'] if isinstance(out[name], dict) and out[name].get('error') else 'ok'} "
          f"({out['_seconds'][name]} s)", flush=True)


def _case(cid: str) -> dict:
    return json.loads((ROOT / "validation" / "cases" / cid / "case.yaml").read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------- parts

def p_regression() -> dict:
    from rocketstudio.hybrid import golden
    c = _case("V-HYB-01")
    return {"cases": [golden.closed_form_case(x, float(c["dt_s"])) for x in c["cases"]]}


def p_mass() -> dict:
    from rocketstudio.hybrid import golden
    runs = []
    for f in golden.DEMO_FEEDS:
        r = golden.mass_run(f, 0.001)
        r.pop("values")
        runs.append(r)
    return {"runs": runs}


def p_n2o() -> dict:
    from rocketstudio.hybrid import golden, n2o
    c = _case("V-HYB-03")
    pts = golden.n2o_points(c)
    tc = n2o.table_check(400)
    return {"backend": f"CoolProp {n2o.coolprop_version()}", "points": pts, "table_vs_direct_max_rel": tc["max_rel"], "table_check": tc}


def p_dyer() -> dict:
    from rocketstudio.hybrid import golden
    c = _case("V-HYB-04")
    if c.get("reference_status") != "digitised":
        return {"error": f"reference not digitised: {c.get('reference_status')}"}
    pts = golden.dyer_points(c)
    return {"case": "V-HYB-04", "cd": c["injector"]["cd"], "cd_from": c["injector"].get("cd_from"), "points": pts,
            "upstream": c["upstream"]}


def p_alongside() -> dict:
    from rocketstudio.hybrid import injector, module, golden, n2o
    pts = []
    A = math.pi * 0.0015 ** 2 / 4
    for T in (260.0, 275.0, 290.0, 300.0):
        pv = n2o.sat(T).p
        for P1 in (pv, pv + 1.0e6):
            for frac in (0.3, 0.6, 0.9):
                f = injector.two_phase(T, P1, frac * pv, 0.7, A)
                pts.append({"name": f"T {T} P1 {P1:.4g} P2 {frac:.1f} Pv", "dyer_kg_s": f.dyer, "spi_kg_s": f.spi, "hem_kg_s": f.hem})
    v, _, _ = module.run_simulate(golden.demo_motor("n2o_blowdown"), {"dt_s": 0.001})
    ig = (v.get("injector") or {}).get("at_ignition") or {}
    cur = v["nominal"]["curves"]
    has = all(k in cur for k in ("mdot_dyer_kg_s", "mdot_spi_kg_s", "mdot_hem_kg_s")) and all(ig.get(k) for k in ("dyer_kg_s", "spi_kg_s", "hem_kg_s"))
    return {"points": pts, "result_has_all_three": bool(has), "models_shown": (v.get("injector") or {}).get("models_shown")}


def p_blowdown() -> dict:
    from rocketstudio.hybrid import golden
    c = _case("V-HYB-05")
    if c.get("reference_status") != "digitised":
        return {"error": f"reference not digitised: {c.get('reference_status')}"}
    return golden.blowdown_compare(c, 0.001)


def p_vapour() -> dict:
    from rocketstudio.hybrid import golden, module
    v, _, _ = module.run_simulate(golden.demo_motor("n2o_blowdown"), {"dt_s": 0.001})
    n = v["nominal"]
    ro = n["liquid_runout_s"]
    cur = n["curves"]
    idx = [i for i, t in enumerate(cur["t_s"]) if ro is not None and t > ro]
    p = [cur["p_tank_Pa"][i] for i in idx]
    q_at = [cur["quality"][i] for i, t in enumerate(cur["t_s"]) if ro is not None and abs(t - ro) < 1e-9]
    return {"runout_s": ro, "vapour_points": len(idx), "p_monotonic_decreasing": bool(p) and all(b <= a for a, b in zip(p, p[1:])),
            "quality_end": q_at[0] if q_at else None, "quality_at": "the liquid run-out instant", "end_s": n["burn_time_s"],
            "quality_after_runout_min": min((cur["quality"][i] for i in idx), default=None)}


def p_flux() -> dict:
    from rocketstudio.hybrid import golden, module
    d = golden.demo_motor("constant")
    d["regression"] = {"law_id": "IKN21-HDPE"}
    v, w, _ = module.run_simulate(d, {"dt_s": 0.001})
    rc = v["regression"]["range_check"]
    out = {"warned": any("leaves the tested range" in x for x in w), "law": rc["law"], "range_kg_m2s": rc["range_kg_m2s"],
           "span_s": rc["outside_spans_s"], "badge": v["regression"]["badge"], "gox_run_kg_m2s": rc["gox_run_kg_m2s"]}
    d2 = golden.demo_motor("constant")
    d2["regression"] = {"law_id": "IKN21-HDPE"}
    # oxidizer flow and port chosen so Gox stays inside 40-240 kg/m2s for the whole burn
    d2["feed"]["mdot_kg_s"] = 0.25
    d2["grain"]["port_diameter_m"] = 0.045
    d2["grain"]["outer_diameter_m"] = 0.07
    d2["nozzle"]["throat_diameter_m"] = 0.012
    d2["nozzle"]["exit_diameter_m"] = 0.03
    v2, w2, _ = module.run_simulate(d2, {"dt_s": 0.001})
    rc2 = v2["regression"]["range_check"]
    inside = {"warned": any("leaves the tested range" in x for x in w2), "badge": v2["regression"]["badge"], "gox_run_kg_m2s": rc2["gox_run_kg_m2s"]}
    return {"outside": out, "inside": inside}


def p_grid() -> dict:
    from rocketstudio.hybrid import golden, grid
    shipped = grid.shipped()
    return {"shipped": shipped, "pairs": [golden.grid_compare(p) for p in shipped]}


def p_dt() -> dict:
    from rocketstudio.hybrid import golden, module
    runs = []
    for f in golden.DEMO_FEEDS:
        r = {"feed": f, "coarse_dt_s": 0.001, "fine_dt_s": 0.00025}
        for tag, dt in (("coarse", 0.001), ("fine", 0.00025)):
            v, _, _ = module.run_simulate(golden.demo_motor(f), {"dt_s": dt})
            n = v["nominal"]
            r[f"it_{tag}"], r[f"pc_max_{tag}"], r[f"tb_{tag}"] = n["total_impulse_Ns"], n["pc_max_Pa"], n["burn_time_s"]
            r[f"seconds_{tag}"] = v["solver"]["seconds"]
        runs.append(r)
    return {"runs": runs}


def p_hazards() -> dict:
    from rocketstudio.hybrid import hazards, n2o

    def recs(**kw):
        base = {"t_s": 0.0, "T_tank_K": 290.0, "p_tank_Pa": 5e6, "regime": "liquid", "injector_dp_Pa": 1.5e6, "pc_Pa": 3e6,
                "flameout": False, "backflow": False, "mdot_ox_kg_s": 1.0}
        a = dict(base, **kw)
        return [a, dict(a, t_s=1.0)]

    def raised(rs, fid, lim=None, m=None, V=None):
        return fid in [f["id"] for f in hazards.evaluate(rs, "n2o_blowdown", lim, m, V, "N2O") if f["raised"]]

    s = n2o.sat(303.15)
    V = 0.01
    m_hi, m_lo = 0.951 * V * s.rho_l + 0.049 * V * s.rho_v, 0.949 * V * s.rho_l + 0.051 * V * s.rho_v
    tests = [("HYB09-NEAR-CRITICAL", recs(T_tank_K=305.01), recs(T_tank_K=304.99), None, None, None, "T 305.01 K", "T 304.99 K"),
             ("HYB09-TANK-MEOP", recs(p_tank_Pa=6.01e6), recs(p_tank_Pa=5.99e6), {"meop_Pa": 6e6}, None, None, "6.01 MPa vs MEOP 6 MPa", "5.99 MPa"),
             ("HYB09-LOW-INJECTOR-DP", recs(injector_dp_Pa=0.199 * 3e6), recs(injector_dp_Pa=0.201 * 3e6), None, None, None,
              "dP 19.9 % of Pc", "dP 20.1 % of Pc"),
             ("HYB09-VAPOUR-PHASE", recs(regime="vapour"), recs(regime="liquid"), None, None, None, "vapour regime", "liquid regime"),
             ("HYB09-BACKFLOW", recs(backflow=True), recs(backflow=False), None, None, None, "Pc >= upstream", "Pc < upstream"),
             ("HYB09-FILL-ULLAGE", recs(), recs(), None, (m_hi, V), (m_lo, V), "95.1 % liquid at 303.15 K", "94.9 % liquid")]
    flags = []
    for fid, r_on, r_off, lim, mv_on, mv_off, at_on, at_off in tests:
        on = raised(r_on, fid, lim, *(mv_on or (None, None)))
        off = not raised(r_off, fid, lim, *(mv_off or (None, None)))
        f = next(x for x in hazards.evaluate(r_on, "n2o_blowdown", lim, *(mv_on or (None, None)), "N2O") if x["id"] == fid)
        flags.append({"id": fid, "raised": on, "cleared": off, "raised_at": at_on, "cleared_at": at_off, "condition": f["condition"],
                      "label": f["label"]})
    return {"flags": flags}


def p_sizing() -> dict:
    from rocketstudio.hybrid import golden, sizing
    runs = []
    for f, tg in golden.SIZING_TARGETS.items():
        d = golden.demo_motor(f)
        d.update(mode="sizing", sizing=dict(tg))
        v, w, _ = sizing.run(d, {"dt_s": 0.001})
        s = v["sizing"]
        runs.append({"feed": f, "dt_s": s["dt_s"], "targets": s["targets"], "achieved": s["achieved"], "rel": s["rel"],
                     "proposal": s["proposal"], "iterations": len(s["iterations"]), "converged": s["converged"]})
    return {"runs": runs}


def p_outputs() -> dict:
    from rocketstudio.hybrid import golden, module
    from rocketstudio.solid import export
    v, w, _ = module.run_simulate(golden.demo_motor("n2o_blowdown"), {"dt_s": 0.001})
    eng = export.to_eng(v)
    return {"series": list(v["nominal"]["curves"]), "summary": [k for k in v["nominal"] if k != "curves"],
            "peak_pc_instant": list(v["peak_pc_instant"]), "hardware": list(v["hardware"]), "of_shift": v["of_shift"],
            "warnings_list": isinstance(w, list), "export_roundtrip_eng": eng.count("\n") > 5, "eng_lines": eng.count("\n")}


def p_pipeline() -> dict:
    import tempfile
    from rocketstudio.core import modules, pipeline, schema, state
    from rocketstudio.hybrid import golden
    from rocketstudio.io import project_file
    p = schema.new_project("t19")
    p.modules["thermo"] = schema.ModuleData(inputs={"propellants": {"fuel": [{"name": "HTPB", "fraction": 1.0, "T_K": 298.15}],
                                                                    "oxidizer": [{"name": "N2O", "fraction": 1.0, "T_K": 298.15}]},
                                                    "of": 6.0, "pc_Pa": 3e6, "eps": 8.0})
    p.modules["hybrid"] = schema.ModuleData(inputs=golden.demo_motor("constant"))
    out = pipeline.solve(p, "hybrid", upstream=False)
    res = {"pipeline_solved": out[-1].status == "solved"}
    p.modules["hybrid"].inputs["nozzle"]["throat_diameter_m"] *= 1.01
    res["stale_on_throat"] = state.status(p, "hybrid") == "stale"
    p.modules["hybrid"].inputs["nozzle"]["throat_diameter_m"] /= 1.01
    p.modules["thermo"].inputs["of"] = 6.5
    res["stale_on_thermo"] = state.status(p, "hybrid") == "stale"
    q = schema.new_project("t19f")
    q.modules["flight"] = schema.ModuleData(inputs={"motor": {"source": "hybrid"}})
    res["flight_depends"] = "hybrid" in modules.Registry.default().deps_of(q, "flight")
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "h.rocketstudio"
        pp = schema.new_project("t19cli")
        pp.modules["hybrid"] = schema.ModuleData(inputs=golden.demo_motor("constant"))
        f.write_text(project_file.dumps(pp), encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "rocketstudio", "solve", "hybrid", str(f), "--json", "--no-store"], cwd=str(ROOT),
                           env=dict(os.environ, PYTHONPATH=str(ROOT / "engine")), capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        res["cli_solved"] = r.returncode == 0
        res["cli_tail"] = (r.stdout + r.stderr)[-300:]
    res["routes"] = _routes()
    return res


def _routes() -> dict:
    sys.path.insert(0, str(ROOT / "engine" / "tests" / "unit"))
    import tempfile
    from t6_helpers import req, start, stop
    from t7_helpers import DownEngines
    from rocketstudio.hybrid import golden
    out = {}
    with tempfile.TemporaryDirectory() as td:
        os.environ["ROCKETSTUDIO_USER_DATA"] = str(Path(td) / "user")
        httpd, sc, _ = start(Path(td), engines=DownEngines())
        try:
            port = httpd.server_port
            req(port, "POST", "/v1/project/new", {"name": "t19"})
            for path in ("/v1/hybrid/defaults", "/v1/hybrid/laws", "/v1/hybrid/review"):
                out[f"GET {path}"] = req(port, "GET", path)[0]
            out["POST /v1/hybrid/law_curve"] = req(port, "POST", "/v1/hybrid/law_curve", {"law_id": "ZK06-01"})[0]
            out["POST /v1/hybrid/injector"] = req(port, "POST", "/v1/hybrid/injector", {"T1_K": 280.0, "P1_Pa": 4.955e6, "P2_Pa": 2.5e6,
                                                                                       "cd": 0.77, "holes": 1, "hole_diameter_m": 0.0015})[0]
            out["POST /v1/hybrid/inputs"] = req(port, "POST", "/v1/hybrid/inputs", {"inputs": golden.demo_motor("constant")})[0]
        finally:
            stop(httpd)
    return out


def stage_engine() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    from rocketstudio.hybrid import n2o
    eng: dict = {"source": SOURCE, "code_hash": code_hash(), "properties": n2o.backend_label()}
    env = load("env.json") or {}
    eng["env"] = {"CoolProp": env.get("CoolProp"), "CoolProp_build_venv": env.get("CoolProp_build_venv"), "cea": env.get("cea")}
    for name, fn in (("n2o_properties", p_n2o), ("regression_closed_form", p_regression), ("mass_conservation", p_mass),
                     ("dyer", p_dyer), ("injector_alongside", p_alongside), ("blowdown", p_blowdown), ("vapour_phase", p_vapour),
                     ("flux_warning", p_flux), ("grid", p_grid), ("dt_convergence", p_dt), ("hazards", p_hazards),
                     ("sizing", p_sizing), ("outputs", p_outputs), ("pipeline", p_pipeline)):
        _part(name, fn, eng)
        (OUT / "engine.json").write_text(json.dumps(eng, indent=1, default=str, allow_nan=True) + "\n", encoding="utf-8")
    return 0


def stage_env() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    from importlib.metadata import version
    env = {"source": SOURCE, "python": sys.version.split()[0]}
    for d in ("CoolProp", "cea", "numpy", "scipy", "pydantic"):
        try:
            env[d] = version(d)
        except Exception:  # noqa: BLE001
            env[d] = None
    bpy = os.environ.get("ROCKET_BUILD_PYTHON")
    if bpy and Path(bpy).is_file():
        r = subprocess.run([bpy, "-c", "from importlib.metadata import version; print(version('CoolProp'))"], capture_output=True, text=True)
        env["CoolProp_build_venv"] = r.stdout.strip() or None
        env["build_venv_error"] = r.stderr.strip()[-300:] or None
    (OUT / "env.json").write_text(json.dumps(env, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(env))
    return 0


def stage_golden() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    out = LOGS / "golden_run.json"
    r = subprocess.run([sys.executable, "-m", "rocketstudio", "golden", "run", "--only", *[f"V-HYB-0{i}" for i in range(1, 8)], "--seed-missing", "--out", str(out), "--json"],
                       cwd=str(ROOT), env=dict(os.environ, PYTHONPATH=str(ROOT / "engine")), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    (LOGS / "golden_run.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
    try:
        g = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        g = {"cases": [], "error": (r.stdout + r.stderr)[-600:]}
    cases = [c for c in g.get("cases") or [] if str(c.get("id", "")).startswith("V-HYB-")]
    (OUT / "golden.json").write_text(json.dumps({"source": SOURCE, "exit_code": r.returncode, "cases": cases,
                                                 "error": g.get("error")}, indent=1, default=str) + "\n", encoding="utf-8")
    print(f"golden: {len(cases)} V-HYB cases, exit {r.returncode}")
    return 0


def load(rel: str):
    p = OUT / rel
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def stage_report() -> int:
    import verify_T19 as V
    eng, gold = load("engine.json"), load("golden.json")
    m = {"source": SOURCE, "code_hash": code_hash(), "thresholds": {k: getattr(V, k) for k in dir(V) if k.isupper()
                                                                     and isinstance(getattr(V, k), (int, float)) and not isinstance(getattr(V, k), bool)}}
    (OUT / "metrics.json").write_text(json.dumps(m, indent=1, default=str) + "\n", encoding="utf-8")
    rows = []
    for label, fn in V.checks(eng, gold, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"check crashed: {exc}"
        rows.append((label, ok, msg))
    m["checks"] = [{"check": a, "pass": b, "detail": c} for a, b, c in rows]
    (OUT / "metrics.json").write_text(json.dumps(m, indent=1, default=str) + "\n", encoding="utf-8")
    lines = ["# T19 hybrid motor engine: results", "", f"Source: {SOURCE} (only 'laptop' counts). Code hash {m['code_hash'][:12]}.", "",
             "| Check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {a} | {'PASS' if b else 'FAIL'} | {str(c).replace('|', '/')[:300]} |" for a, b, c in rows]
    lines += ["", "Thresholds: PLAN 8.5 (frozen at T19), tools/verify_T19.py, ADR-019. Known failures carried by the verify stage: "
              "FR-T15-01 (verify_T15 B1), FR-T17-01 (verify_T17 S2) and FR-T19-02 (verify_T19 A1, B1); no check is changed or skipped."]
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "golden": stage_golden, "report": stage_report}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in STAGES:
        print("usage: run_T19.py " + "|".join(STAGES))
        sys.exit(2)
    sys.exit(STAGES[sys.argv[1]]())
