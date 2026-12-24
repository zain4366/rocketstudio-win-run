"""run_T1: thermochemistry measurements (T1). Called by tools/run_T1.ps1, one stage at a time.

Stages (engine venv unless noted)
  env       versions, cea package files (RQ1 evidence)          -> results/T1/env.json
  rp1311    V-THERMO-01..06 wrapper vs CEA legacy outputs       -> results/T1/rp1311.json
  grid      CEA on the V-THERMO-10..15 grids, 20..21, 30        -> results/T1/cea_grid.json
  timing    ms per point; 400-point sweep serial and 4 processes -> results/T1/timing.json
  report    compare with results/T1/cantera_ref.json (made by the dev venv) and write
            results/T1/metrics.json and the generated tables in results/T1/summary.md

Usage:  python tools/run_T1.py <stage>
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
CASES = ROOT / "validation" / "cases"
OUT = ROOT / "results" / "T1"
OUT.mkdir(parents=True, exist_ok=True)

G0 = 9.80665


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def jdump(obj, p: Path):
    p.write_text(json.dumps(obj, indent=1, default=float) + "\n", encoding="utf-8")


def rel(a, b):
    """Relative error; NaN or infinite values count as an infinite error (never a pass)."""
    if a is None or b is None:
        return None
    if not (math.isfinite(a) and math.isfinite(b)):
        return math.inf
    if b == 0:
        return abs(a - b)
    return abs(a - b) / abs(b)


def code_hash() -> str:
    """Hash of everything the measured numbers depend on (verify_T1 check V10)."""
    h = hashlib.sha256()
    files = sorted((ROOT / "engine" / "rocketstudio" / "thermo").glob("*.py"))
    files += sorted(CASES.glob("V-THERMO-*/case.yaml"))
    files += [ROOT / "data" / "propellants" / "ingredients.json", ROOT / "tools" / "run_T1.py",
              ROOT / "tools" / "thermo_ref" / "cantera_ref.py"]
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    # Only the pins T1's numbers depend on (T3, 2026-11-09): hashing the whole requirements file made
    # T1's results look stale whenever another task added an unrelated pin (T3's rocketpy pins).
    h.update(b"engine/requirements.txt pins: " + "\n".join(_t1_pins()).encode())
    return h.hexdigest()


T1_PINNED = ("cea", "numpy", "scipy")


def _t1_pins() -> list[str]:
    import re
    out = []
    for ln in (ROOT / "engine" / "requirements.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9._\-]*)\s*==\s*(\S+)", ln)
        if m and re.sub(r"[-_.]+", "-", m.group(1)).lower() in T1_PINNED:
            out.append(f"{m.group(1).lower()}=={m.group(2)}")
    return sorted(out)


# ------------------------------------------------------------------------------- env

def stage_env():
    import numpy

    from rocketstudio import thermo
    thermo.cea_version()          # first import of cea goes through the wrapper (explicit data dir)
    import cea

    pkg = Path(cea.__file__).parent
    files = sorted(p.relative_to(pkg).as_posix() for p in pkg.rglob("*") if p.is_file())
    native = [f for f in files if f.lower().endswith((".dll", ".pyd", ".so", ".dylib"))]
    data = [f for f in files if f.lower().endswith((".inp", ".lib", ".bin", ".dat"))]
    libs_dir = pkg.parent / "cea.libs"
    extra = sorted(p.name for p in libs_dir.iterdir()) if libs_dir.is_dir() else []
    req = (ROOT / "engine" / "requirements.txt").read_text(encoding="utf-8")
    pin = next((ln.split("==", 1)[1].strip() for ln in req.splitlines()
                if ln.strip().lower().startswith("cea==")), None)
    env = {
        "python": sys.version.split()[0], "platform": platform.platform(),
        "machine": platform.machine(), "processor": platform.processor(),
        "cpu_count": os.cpu_count(), "numpy": numpy.__version__,
        "cea_version": getattr(cea, "__version__", None),
        "cea_lib_version": cea.lib_version() if hasattr(cea, "lib_version") else None,
        "cea_pin": pin, "cea_package_dir": str(pkg), "cea_native_files": native,
        "cea_data_files": data, "cea_libs_dir_files": extra, "cea_file_count": len(files),
        "cea_data_dir_used": thermo.cea_data_dir(),
    }
    r = thermo.rocket({"fuel": [["RP-1", 1, 298.15]], "oxidizer": [["O2(L)", 1, 90.17]]},
                      of=2.6, pc=7.0e6, eps=20.0)
    env["smoke_lox_rp1"] = r.summary()
    jdump(env, OUT / "env.json")
    print(json.dumps({k: env[k] for k in ("python", "cea_version", "cea_pin", "cea_native_files",
                                           "cea_data_files", "cea_libs_dir_files",
                                           "cea_data_dir_used")}, indent=1))
    print(f"smoke LOX/RP-1 O/F 2.6, 7 MPa, eps 20: Tc {r.Tc:.1f} K, c* {r.c_star:.1f} m/s, "
          f"Isp_vac {r.Isp_vac:.2f} s, source {r.source}")


# --------------------------------------------------------------------------- rp1311

def _station_compare(ours, ref, col, out, tag, tol, excl_cp):
    """Compare one StationState with column `col` of a reference table."""
    rows = ref["rows"]
    pairs = [("p_Pa", ours.p), ("T_K", ours.T), ("rho_kg_m3", ours.rho), ("h_J_kg", ours.h),
             ("s_J_kgK", ours.s), ("M_kg_mol", ours.M), ("MW_kg_mol", ours.MW),
             ("a_m_s", ours.a), ("mach", ours.mach)]
    if not excl_cp:
        pairs += [("gamma_s", ours.gamma_s), ("cp_J_kgK", ours.cp)]
    for key, val in pairs:
        if key in rows and col < len(rows[key]) and rows[key][col] is not None:
            r = rows[key][col]
            e = rel(val, r) if not (key == "mach" and r == 0) else abs(val - r)
            out.append({"where": f"{tag}:{key}", "ours": val, "ref": r, "rel": e, "tol": tol["thermo"]})
    tpairs = [("mu_Pa_s", ours.mu), ("k_W_mK_eq", ours.k_eq), ("k_W_mK_fr", ours.k_fr),
              ("Pr_eq", ours.Pr_eq), ("Pr_fr", ours.Pr_fr)]
    for key, val in tpairs:
        if key in rows and col < len(rows[key]) and rows[key][col] is not None:
            r = rows[key][col]
            out.append({"where": f"{tag}:{key}", "ours": val, "ref": r, "rel": rel(val, r),
                        "tol": tol["transport"]})
    fr = ref.get("fractions") or {}
    if ref.get("frac_mode") == "mole":
        for sp, vals in fr.items():
            if col < len(vals) and vals[col] >= tol["mole_fraction_floor"]:
                x = ours.mole_fractions.get(sp, ours.mole_fractions.get("*" + sp, 0.0))
                out.append({"where": f"{tag}:X[{sp}]", "ours": x, "ref": vals[col],
                            "rel": rel(x, vals[col]), "tol": tol["mole_fraction"]})


def stage_rp1311():
    from rocketstudio import thermo

    results = {"cases": []}
    for cid in [f"V-THERMO-0{i}" for i in range(1, 7)]:
        case = jload(CASES / cid / "case.yaml")
        ref_all = jload(CASES / cid / "reference.json")
        tol = case["tolerance"]
        items: list[dict] = []
        errors: list[str] = []
        t0 = time.perf_counter()
        inp = case["inputs"]
        if case["kind"] == "rp1311_rocket":
            ref = ref_all["tables"][case["reference_table"]]
            rows = ref["rows"]
            pc = rows["p_Pa"][0]
            of = ref["of"] if inp.get("of_from_reference") else inp["of"]
            excl = set()
            if case.get("exclude", {}).get("rule") == "cp_zero":
                excl = {i for i, v in enumerate(rows.get("cp_J_kgK", [])) if v == 0}
            first = True
            for col in case["columns"]:
                if "skip" in col:
                    continue
                c = col["col"]
                kw = dict(only=inp.get("only"), insert=inp.get("insert"), ions=inp.get("ions", False),
                          transport=inp.get("transport", True))
                try:
                    if "eps" in col:
                        r = thermo.rocket(inp["propellants"], of, pc, eps=col["eps"], model=case["model"],
                                          ambient_p=0.0, **kw)
                    else:
                        r = thermo.rocket(inp["propellants"], of, pc, pe=pc / col["pe_ratio"],
                                          model=case["model"], ambient_p=0.0, **kw)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"col {c}: {type(exc).__name__}: {exc}")
                    continue
                if first:
                    _station_compare(r.chamber, ref, 0, items, "chamber", tol, 0 in excl)
                    _station_compare(r.throat, ref, 1, items, "throat", tol, 1 in excl)
                    first = False
                _station_compare(r.exit, ref, c, items, f"col{c}", tol, c in excl)
                perf = [("eps", r.eps), ("cstar_m_s", r.c_star), ("Cf", r.c_e / r.c_star),
                        ("c_vac_m_s", r.c_vac), ("c_e_m_s", r.c_e)]
                for key, val in perf:
                    rv = rows.get(key, [None] * (c + 1))[c]
                    if rv is not None:
                        items.append({"where": f"col{c}:{key}", "ours": val, "ref": rv,
                                      "rel": rel(val, rv), "tol": tol["thermo"]})
                if not r.source.startswith("NASA CEA "):
                    errors.append(f"col {c}: bad source tag {r.source!r}")
        else:
            ref = ref_all["tables"]["equilibrium"]
            rows = ref["rows"]
            n = len(rows["T_K"])
            for c in range(n):
                p = rows["p_Pa"][c]
                T = rows["T_K"][c] if inp.get("T_from_reference") else None
                try:
                    r = thermo.equilibrium(case["problem"], inp["reactants"], p, T, basis=inp["basis"],
                                           omit=inp.get("omit"), transport=inp.get("transport", True))
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"col {c}: {type(exc).__name__}: {exc}")
                    continue
                _station_compare(r.state, ref, c, items, f"col{c}", tol, False)
        worst = sorted([i for i in items if i["rel"] is not None], key=lambda i: -i["rel"] / i["tol"])
        fails = [i for i in items if i["rel"] is not None and i["rel"] > i["tol"]]
        results["cases"].append({
            "id": cid, "title": case["title"], "compared": len(items), "failed": len(fails),
            "errors": errors, "max_rel": max((i["rel"] for i in items if i["rel"] is not None), default=None),
            "worst": worst[:8], "fails": fails[:40], "pass": not fails and not errors and len(items) > 0,
            "seconds": time.perf_counter() - t0,
        })
        print(f"{cid}: {len(items)} values, {len(fails)} over tolerance, {len(errors)} errors, "
              f"max rel {results['cases'][-1]['max_rel']}")
        for e in errors:
            print("   ERROR", e)
        for w in worst[:3]:
            print(f"   worst {w['where']}: ours {w['ours']:.8g} ref {w['ref']:.8g} rel {w['rel']:.2e}")
    jdump(results, OUT / "rp1311.json")


# ----------------------------------------------------------------------------- grid

def _point(thermo, prop, of, pc, eps=None, pe=None, model="shifting", ambient_p=0.0):
    r = thermo.rocket(prop, of, pc, eps=eps, pe=pe, model=model, ambient_p=ambient_p)
    d = r.summary()
    d.update({"of": of, "pc_Pa": pc, "model": model, "c_e_m_s": r.c_e, "c_vac_m_s": r.c_vac,
              "solve_ms": r.solve_time_s * 1e3, "warnings": r.warnings,
              "condensed_chamber": {k: v for k, v in r.chamber.mole_fractions.items()
                                    if "(" in k and v > 1e-6}})
    return d


def stage_grid():
    from rocketstudio import thermo

    out = {"cantera_cases": [], "published": [], "custom_vs_db": []}
    for case_dir in sorted(CASES.glob("V-THERMO-1*")):
        case = jload(case_dir / "case.yaml")
        if case["kind"] != "cantera_rocket":
            continue
        pts = []
        for of in case["grid"]["of"]:
            for pc in case["grid"]["pc_Pa"]:
                for model in case["grid"]["models"]:
                    try:
                        d = _point(thermo, case["cea"]["propellants"], of, pc, eps=case["grid"]["eps"],
                                   model=model)
                        d["ok"] = True
                    except Exception as exc:  # noqa: BLE001
                        d = {"of": of, "pc_Pa": pc, "model": model, "ok": False,
                             "error": f"{type(exc).__name__}: {exc}", "code": getattr(exc, "code", None)}
                    pts.append(d)
        out["cantera_cases"].append({"id": case["id"], "pair": case["pair"], "points": pts})
        print(f"{case['id']} {case['pair']}: {sum(p['ok'] for p in pts)}/{len(pts)} CEA points ok")

    for cid in ("V-THERMO-20", "V-THERMO-21"):
        case = jload(CASES / cid / "case.yaml")
        c = case["cea"]
        pts = []
        for row in case["rows"]:
            d = _point(thermo, c["propellants"], row["of"], c["pc_Pa"], pe=c["pe_Pa"], model=c["model"],
                       ambient_p=c["pe_Pa"])
            pts.append(d)
            print(f"{cid} {case['pair']} O/F {row['of']}: Tc {d['Tc_K']:.1f} K (table {row['Tc_K']:.1f}), "
                  f"c* {d['cstar_m_s']:.1f} m/s (table {row['cstar_m_s']:.1f}), Isp {d['Isp_amb_s']:.2f} s "
                  f"(table {row['Isp_amb_s']}), M {d['M_kg_mol'] * 1e3:.3f} g/mol", flush=True)
        out["published"].append({"id": cid, "pair": case["pair"], "points": pts})

    case = jload(CASES / "V-THERMO-30" / "case.yaml")
    for model in case["models"]:
        outcome = []
        for which in ("custom", "database"):
            try:
                outcome.append(_point(thermo, case[which], case["of"], case["pc_Pa"], eps=case["eps"],
                                      model=model))
            except thermo.ThermoError as exc:
                outcome.append(exc)
        a, b = outcome
        if isinstance(a, Exception) or isinstance(b, Exception):
            same = (isinstance(a, thermo.ThermoError) and isinstance(b, thermo.ThermoError)
                    and a.code == b.code)
            out["custom_vs_db"].append({
                "model": model, "same_error": same,
                "custom_error": getattr(a, "code", None), "database_error": getattr(b, "code", None),
                "rel": {q: (0.0 if same else math.inf) for q in case["quantities"]},
                "note": "both reactant definitions stop with the same error code" if same
                        else "only one of the two definitions failed"})
            print(f"V-THERMO-30 {model}: custom {getattr(a, 'code', 'ok')}, database "
                  f"{getattr(b, 'code', 'ok')} -> {'identical outcome' if same else 'MISMATCH'}")
            continue
        diffs = {q: rel(a[q], b[q]) for q in case["quantities"]}
        out["custom_vs_db"].append({"model": model, "custom": a, "database": b, "rel": diffs})
        print(f"V-THERMO-30 {model}: max rel diff custom vs KNO3(a) {max(diffs.values()):.2e}")
    jdump(out, OUT / "cea_grid.json")


# --------------------------------------------------------------------------- timing

SWEEP_PROP = {"fuel": [["RP-1", 1.0, 298.15]], "oxidizer": [["O2(L)", 1.0, 90.17]]}


def sweep_points():
    ofs = [1.8 + 1.6 * i / 39 for i in range(40)]
    pcs = [1.0e6 + 19.0e6 * j / 9 for j in range(10)]
    return [(of, pc) for of in ofs for pc in pcs]


def _work(args):
    from rocketstudio import thermo
    of, pc = args
    t = time.perf_counter()
    r = thermo.rocket(SWEEP_PROP, of, pc, eps=20.0)
    return (time.perf_counter() - t) * 1e3, r.Isp_vac


def stage_timing():
    import multiprocessing as mp

    from rocketstudio import thermo

    pts = sweep_points()
    t = time.perf_counter()
    thermo.rocket(SWEEP_PROP, 2.6, 7e6, eps=20.0)
    cold_ms = (time.perf_counter() - t) * 1e3

    t = time.perf_counter()
    serial = [_work(p) for p in pts]
    serial_s = time.perf_counter() - t
    per = [s[0] for s in serial]

    ctx = mp.get_context("spawn")
    t = time.perf_counter()
    with ctx.Pool(4) as pool:
        t_ready = time.perf_counter()
        pool.map(_work, pts[:4], chunksize=1)          # warm each worker (imports, CEA init)
        t_warm = time.perf_counter()
        par = pool.map(_work, pts, chunksize=25)
        t_done = time.perf_counter()
    same = all(abs(a[1] - b[1]) <= 1e-12 * abs(b[1]) for a, b in zip(par, serial))
    res = {
        "case": "LOX/RP-1, O/F 1.8-3.4 (40) x pc 1-20 MPa (10), eps 20, shifting, transport on",
        "points": len(pts), "first_call_ms": cold_ms,
        "per_point_ms": {"median": statistics.median(per), "p95": sorted(per)[int(0.95 * len(per)) - 1],
                         "max": max(per), "min": min(per)},
        "serial_s": serial_s,
        "pool4": {"total_incl_start_s": t_done - t, "start_s": t_ready - t, "warm_s": t_warm - t_ready,
                  "sweep_s": t_done - t_warm, "speedup_vs_serial": serial_s / (t_done - t_warm),
                  "identical_results": same},
        "cpu_count": os.cpu_count(),
    }
    jdump(res, OUT / "timing.json")
    print(json.dumps(res, indent=1))


# --------------------------------------------------------------------------- report

QUANT = [("Tc_K", "Tc"), ("M_kg_mol", "M"), ("gamma_s", "gamma"), ("cstar_m_s", "c*"),
         ("Isp_vac_s", "Isp_vac")]
CEA_KEY = {"Tc_K": "Tc_K", "M_kg_mol": "M_kg_mol", "gamma_s": "gamma", "cstar_m_s": "cstar_m_s",
           "Isp_vac_s": "Isp_vac_s"}


def stage_report():
    env = jload(OUT / "env.json")
    rp = jload(OUT / "rp1311.json")
    grid = jload(OUT / "cea_grid.json")
    timing = jload(OUT / "timing.json")
    cref_path = OUT / "cantera_ref.json"
    cref = jload(cref_path) if cref_path.is_file() else None

    errtab = []          # one row per pair x model x quantity
    point_rows = []
    if cref:
        cmap = {c["case"]: c for c in cref["cases"]}
        for gc in grid["cantera_cases"]:
            case = jload(CASES / gc["id"] / "case.yaml")
            tol = case["tolerance"]
            cc = cmap.get(gc["id"])
            for model in case["grid"]["models"]:
                rule = (case.get("scope") or {}).get(model)
                if rule and rule["rule"] == "refused":
                    pts = [p for p in gc["points"] if p["model"] == model]
                    refused = [p for p in pts if not p.get("ok") and p.get("code") == rule["expected_code"]]
                    ok = len(pts) > 0 and len(refused) == len(pts)
                    for q, label in QUANT:
                        errtab.append({"id": gc["id"], "pair": gc["pair"], "model": model, "quantity": q,
                                       "label": label, "n": 0, "missing": [], "max_rel": None,
                                       "mean_rel": None, "tol": tol[q], "pass": ok,
                                       "scope": f"refused at {len(refused)}/{len(pts)} points "
                                                f"with {rule['expected_code']} ({rule['decision'][:9]})"})
                    continue
                for q, label in QUANT:
                    errs, bad = [], []
                    for p in gc["points"]:
                        if p["model"] != model:
                            continue
                        rp_ = next((x for x in (cc or {}).get("points", []) if x["model"] == model
                                    and abs(x["of"] - p["of"]) < 1e-9 and abs(x["pc_Pa"] - p["pc_Pa"]) < 1e-3), None)
                        if not p.get("ok") or rp_ is None or not rp_.get("ok"):
                            bad.append({"of": p["of"], "pc_Pa": p["pc_Pa"],
                                        "why": p.get("error") or (rp_ or {}).get("error") or "missing"})
                            continue
                        e = rel(p[CEA_KEY[q]], rp_[q])
                        errs.append(e)
                        if q == "Tc_K":
                            point_rows.append({"id": gc["id"], "pair": gc["pair"], "model": model,
                                               "of": p["of"], "pc_MPa": p["pc_Pa"] / 1e6,
                                               **{f"{k}_rel": rel(p[CEA_KEY[k]], rp_[k]) for k, _ in QUANT},
                                               "cea_condensed": p.get("condensed_chamber"),
                                               "cantera_multiphase": rp_.get("multiphase")})
                    mx = max(errs) if errs else None
                    errtab.append({"id": gc["id"], "pair": gc["pair"], "model": model, "quantity": q,
                                   "label": label, "n": len(errs), "missing": bad,
                                   "max_rel": mx, "mean_rel": statistics.mean(errs) if errs else None,
                                   "tol": tol[q],
                                   "pass": bool(errs) and not bad and mx <= tol[q]})

    published = []
    PUBQ = ("Tc_K", "M_kg_mol", "cstar_m_s", "Cf_amb", "Isp_amb_s")
    for pub in grid["published"]:
        case = jload(CASES / pub["id"] / "case.yaml")
        ver = bool(case["citation"].get("verified")) and bool(case["citation"].get("page"))
        rows = []
        for ref, ours in zip(case["rows"], pub["points"]):
            vals = {q: {"ours": ours.get(q), "ref": ref.get(q),
                        "rel": rel(ours.get(q), ref.get(q)) if ref.get(q) is not None else None}
                    for q in PUBQ}
            rows.append({"of": ref["of"], "values": vals})
        worst = max((v["rel"] for r in rows for v in r["values"].values() if v["rel"] is not None),
                    default=None)
        ok = ver and worst is not None and worst <= case["tolerance"]
        published.append({"id": pub["id"], "pair": pub["pair"], "verified": ver, "rows": rows,
                          "max_rel": worst, "tol": case["tolerance"],
                          "citation": f"{case['citation']['table'].split(',')[0]}, p. {case['citation']['page']}",
                          "status": "pass" if ok else ("pending transcription" if not ver else "fail")})

    c30 = jload(CASES / "V-THERMO-30" / "case.yaml")
    cvd = [{"model": x["model"], "max_rel": max(x["rel"].values()), "tol": c30["tolerance"],
            "pass": max(x["rel"].values()) <= c30["tolerance"],
            "outcome": ("both stop: " + x["custom_error"]) if x.get("same_error") else
                       ("mismatch" if "same_error" in x else "compared")} for x in grid["custom_vs_db"]]

    metrics = {
        "task": "T1", "date": time.strftime("%Y-%m-%d"), "code_hash": code_hash(),
        "env": {k: env[k] for k in ("python", "platform", "cpu_count", "numpy", "cea_version",
                                   "cea_lib_version", "cea_pin", "cea_native_files",
                                   "cea_data_files", "cea_libs_dir_files")},
        "source_tag": env["smoke_lox_rp1"]["source"],
        "cantera_version": cref["cantera_version"] if cref else None,
        "wrapper_rp1311": [{k: c[k] for k in ("id", "title", "compared", "failed", "max_rel", "pass",
                                               "errors")} for c in rp["cases"]],
        "cantera_error_table": errtab,
        "cantera_points": point_rows,
        "published": published,
        "custom_vs_database": cvd,
        "timing": timing,
        "thresholds": {"plan_8_3_cantera": {"Tc": 0.005, "M": 0.005, "gamma": 0.01, "cstar": 0.005,
                                            "Isp": 0.01},
                       "plan_8_3_published": 0.015, "plan_8_3_solve_ms": 50.0,
                       "t1_wrapper": 5e-4, "t1_custom_vs_db": 1e-4},
    }
    jdump(metrics, OUT / "metrics.json")
    write_tables(metrics)
    print(f"metrics.json written; cantera reference {'present' if cref else 'MISSING (run -Stage cantera)'}")


def _pct(x):
    return "n/a" if x is None else f"{100 * x:.3f} %"


def write_tables(m):
    """Regenerate the block between the GENERATED markers in summary.md."""
    L = ["<!-- GENERATED by tools/run_T1.py report: do not edit by hand -->", ""]
    e = m["env"]
    L += [f"Measured on: Python {e['python']}, {e['platform']}, {e['cpu_count']} logical CPUs; "
          f"cea {e['cea_version']} (pin {e['cea_pin']}), numpy {e['numpy']}; "
          f"Cantera {m['cantera_version']} (dev venv). Source tag on results: `{m['source_tag']}`.", ""]
    L += ["### Wrapper vs NASA CEA RP-1311 outputs (V-THERMO-01..06)", "",
          "| Case | Values compared | Over tolerance | Max rel. error | Tolerance | Result |",
          "|---|---|---|---|---|---|"]
    for c in m["wrapper_rp1311"]:
        L.append(f"| {c['id']} {c['title']} | {c['compared']} | {c['failed']} | {_pct(c['max_rel'])} | "
                 f"0.05 % | {'PASS' if c['pass'] else 'FAIL'} |")
    L += ["", "### CEA vs Cantera, max relative error over 9 points (3 O/F x 3 pc) per pair (V-THERMO-10..15)", "",
          "| Pair | Model | Tc | M | gamma | c* | Isp_vac | Result |", "|---|---|---|---|---|---|---|---|"]
    rows = {}
    for r in m["cantera_error_table"]:
        rows.setdefault((r["pair"], r["model"]), {})[r["label"]] = r
    for (pair, model), d in rows.items():
        cells = []
        for lab in ("Tc", "M", "gamma", "c*", "Isp_vac"):
            r = d.get(lab)
            mark = "" if r and r["pass"] else " ✗"
            cells.append(_pct(r["max_rel"] if r else None) + mark)
        ok = all(r["pass"] for r in d.values())
        scope = next((r["scope"] for r in d.values() if r.get("scope")), None)
        if scope:
            L.append(f"| {pair} | {model} | " + " | ".join(["refused"] * 5) +
                     f" | {'PASS' if ok else 'FAIL'} ({scope}) |")
            continue
        L.append(f"| {pair} | {model} | " + " | ".join(cells) + f" | {'PASS' if ok else 'FAIL'} |")
    L += ["", "Tolerances (PLAN 8.3, proposed): Tc 0.5 %, M 0.5 %, gamma 1 %, c* 0.5 %, Isp 1 %. ✗ = over tolerance.", ""]
    L += ["### Published table: NASA SP-125 (Huzel & Huang 1967), Tables 1-9/1-10 p. 27 (V-THERMO-20..21)", "",
          "1000 psia, expanded to 14.7 psia, shifting. Relative error of our CEA result vs the printed value.", "",
          "| Pair | O/F | Tc | M | c* | Cf | Isp | Result |", "|---|---|---|---|---|---|---|---|"]
    for p in m["published"]:
        for r in p["rows"]:
            cells = []
            for q in ("Tc_K", "M_kg_mol", "cstar_m_s", "Cf_amb", "Isp_amb_s"):
                v = r["values"][q]
                cells.append("n/a" if v["rel"] is None else _pct(v["rel"]) + (" ✗" if v["rel"] > p["tol"] else ""))
            ok = all(v["rel"] is None or v["rel"] <= p["tol"] for v in r["values"].values())
            L.append(f"| {p['pair']} | {r['of']:.2f} | " + " | ".join(cells) + f" | {'PASS' if ok and p['verified'] else 'FAIL'} |")
    L += ["", "Tolerance (PLAN 8.3, proposed): 1.5 %. n/a = value not used (see case.yaml).", ""]
    L += ["", "### Custom reactant vs database (V-THERMO-30, RQ3)", "",
          "| Model | Max rel. difference | Tolerance | Outcome | Result |", "|---|---|---|---|---|"]
    for c in m["custom_vs_database"]:
        L.append(f"| {c['model']} | {c['max_rel']:.2e} | {c['tol']:.0e} | {c.get('outcome', '')} | "
                 f"{'PASS' if c['pass'] else 'FAIL'} |")
    t = m["timing"]
    L += ["", "### Timing", "",
          "| Measure | Value |", "|---|---|",
          f"| First call (builds the solver) | {t['first_call_ms']:.1f} ms |",
          f"| Per point, median / p95 / max | {t['per_point_ms']['median']:.2f} / {t['per_point_ms']['p95']:.2f} / {t['per_point_ms']['max']:.2f} ms |",
          f"| 400-point sweep, serial | {t['serial_s']:.2f} s |",
          f"| 400-point sweep, 4 processes (warm pool) | {t['pool4']['sweep_s']:.2f} s (x{t['pool4']['speedup_vs_serial']:.2f}) |",
          f"| 4-process pool start + warm-up | {t['pool4']['start_s'] + t['pool4']['warm_s']:.2f} s |",
          f"| Pool results identical to serial | {t['pool4']['identical_results']} |", "",
          "<!-- END GENERATED -->"]
    block = "\n".join(L)
    sp = OUT / "summary.md"
    text = sp.read_text(encoding="utf-8") if sp.is_file() else ""
    a, b = "<!-- GENERATED", "<!-- END GENERATED -->"
    if a in text and b in text:
        text = text[:text.index(a)] + block + text[text.index(b) + len(b):]
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    sp.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- frozen diagnostics

def stage_diag_frozen():
    """Why does frozen_chamber fail? Try four ways of asking CEA for the same frozen point."""
    import numpy as np

    from rocketstudio.thermo import api

    c = api._cea()
    cases = [("LOX/RP-1", {"fuel": [["RP-1", 1, 298.15]], "oxidizer": [["O2(L)", 1, 90.17]]}, 2.6, 7.0e6, 20.0),
             ("N2O/HTPB", {"fuel": [["HTPB", 1, 298.15]], "oxidizer": [["N2O", 1, 298.15]]}, 7.0, 3.0e6, 8.0),
             ("LOX/LH2", {"fuel": [["H2(L)", 1, 20.27]], "oxidizer": [["O2(L)", 1, 90.17]]}, 6.0, 7.0e6, 20.0),
             ("KNSB", {"fuel": [["sorbitol", 1, 298.15]], "oxidizer": [["KNO3", 1, 298.15]]}, 65 / 35, 3.0e6, 8.0)]
    rows = []
    for name, prop, of, pc, eps in cases:
        shift = api.rocket(prop, of, pc, eps=eps)
        fuels, oxids = api._normalise_propellants(prop)
        comps = fuels + oxids
        res = [api._resolve(x, api.library()) for x in comps]
        specs = tuple(sp for sp, _ in res)
        reac, prod, solver, soln = api._solvers("rocket", specs, (), (), (), False, True)
        fw = np.array([1.0, 0.0]); ow = np.array([0.0, 1.0])
        w = np.asarray(reac.of_ratio_to_weights(ow, fw, of), dtype=float)
        T = np.array([t if t is not None else api._default_T(sp) for sp, t in res], dtype=float)
        hc = float(reac.calc_property(c.ENTHALPY, w, T) / c.R)
        pcb = pc / 1e5
        ladder = list(np.geomspace(1.5, eps, 8))
        variants = {
            "supar=[eps]": dict(supar=[eps]),
            "supar=8-step ladder": dict(supar=ladder),
            "pi_p=[pc/pe_shifting]": dict(pi_p=[pc / shift.pe]),
            "pi_p=8-step ladder": dict(pi_p=list(np.geomspace(2.0, pc / shift.pe, 8))),
        }
        for vname, kw in variants.items():
            for nfz in (1, 2):
                sol = c.RocketSolution(solver)
                t0 = time.perf_counter()
                try:
                    solver.solve(sol, w, pcb, iac=True, hc=hc, n_frz=nfz, **kw)
                    n = sol.num_pts
                    last = n - 1
                    row = {"pair": name, "variant": vname, "n_frz": nfz, "converged": bool(sol.converged),
                           "num_pts": int(n), "eps_last": float(sol.ae_at[last]) if n > 2 else None,
                           "T_last": float(sol.T[last]) if n else None,
                           "Isp_vac_s_last": float(sol.Isp_vacuum[last]) / G0 if n > 1 else None,
                           "ms": (time.perf_counter() - t0) * 1e3}
                except Exception as exc:  # noqa: BLE001
                    row = {"pair": name, "variant": vname, "n_frz": nfz, "error": f"{type(exc).__name__}: {exc}"}
                rows.append(row)
                print(json.dumps(row))
        print(f"   {name}: shifting Isp_vac {shift.Isp_vac:.2f} s, Te {shift.Te:.0f} K, pe {shift.pe:.0f} Pa", flush=True)
    jdump({"rows": rows}, OUT / "diag_frozen.json")


def stage_diag_frozen2():
    """Frozen flow with a reduced product list ('only' = species present at the chamber) or trace."""
    import numpy as np

    from rocketstudio.thermo import api

    c = api._cea()
    cases = [("LOX/RP-1", {"fuel": [["RP-1", 1, 298.15]], "oxidizer": [["O2(L)", 1, 90.17]]}, 2.6, 7.0e6, 20.0),
             ("N2O/HTPB", {"fuel": [["HTPB", 1, 298.15]], "oxidizer": [["N2O", 1, 298.15]]}, 7.0, 3.0e6, 8.0),
             ("LOX/CH4", {"fuel": [["CH4(L)", 1, 111.643]], "oxidizer": [["O2(L)", 1, 90.17]]}, 3.4, 7.0e6, 20.0),
             ("LOX/LH2", {"fuel": [["H2(L)", 1, 20.27]], "oxidizer": [["O2(L)", 1, 90.17]]}, 6.0, 7.0e6, 20.0)]
    rows = []
    for name, prop, of, pc, eps in cases:
        shift = api.rocket(prop, of, pc, eps=eps)
        fuels, oxids = api._normalise_propellants(prop)
        res = [api._resolve(x, api.library()) for x in fuels + oxids]
        specs = tuple(sp for sp, _ in res)
        reac_list = [api._cea_reactant(sp) for sp in specs]
        reac = c.Mixture(reac_list)
        w = np.asarray(reac.of_ratio_to_weights(np.array([0.0, 1.0]), np.array([1.0, 0.0]), of), dtype=float)
        T = np.array([t if t is not None else api._default_T(sp) for sp, t in res], dtype=float)
        hc = float(reac.calc_property(c.ENTHALPY, w, T) / c.R)
        allx = {}
        for st in (shift.chamber, shift.throat, shift.exit):
            for k, v in st.mole_fractions.items():
                allx[k] = max(allx.get(k, 0.0), v)
        for thr in (1e-6, 1e-10):
            only = sorted(k for k, v in allx.items() if v > thr)
            prod = c.Mixture(only)
            solver = c.RocketSolver(prod, reactants=reac, transport=True)
            for vname, kw in (("supar", dict(supar=[eps])), ("pi_p", dict(pi_p=[pc / shift.pe]))):
                for nfz in (None, 1, 2):
                    sol = c.RocketSolution(solver)
                    kk = dict(kw)
                    if nfz:
                        kk["n_frz"] = nfz
                    try:
                        solver.solve(sol, w, pc / 1e5, iac=True, hc=hc, **kk)
                        n = sol.num_pts
                        row = {"pair": name, "only_threshold": thr, "n_species": len(only), "variant": vname,
                               "n_frz": nfz, "converged": bool(sol.converged), "num_pts": int(n),
                               "Tc": float(sol.T[0]), "eps": float(sol.ae_at[n - 1]),
                               "T_exit": float(sol.T[n - 1]), "Isp_vac_s": float(sol.Isp_vacuum[n - 1]) / G0}
                    except Exception as exc:  # noqa: BLE001
                        row = {"pair": name, "only_threshold": thr, "variant": vname, "n_frz": nfz,
                               "error": f"{type(exc).__name__}: {exc}"}
                    rows.append(row)
                    print(json.dumps(row), flush=True)
        for tr in (1e-10,):
            prod = c.Mixture(reac_list, products_from_reactants=True)
            solver = c.RocketSolver(prod, reactants=reac, transport=True, trace=tr)
            for nfz in (1, 2):
                sol = c.RocketSolution(solver)
                try:
                    solver.solve(sol, w, pc / 1e5, iac=True, hc=hc, supar=[eps], n_frz=nfz)
                    n = sol.num_pts
                    row = {"pair": name, "trace": tr, "variant": "supar", "n_frz": nfz,
                           "converged": bool(sol.converged), "num_pts": int(n), "Tc": float(sol.T[0]),
                           "eps": float(sol.ae_at[n - 1]), "T_exit": float(sol.T[n - 1]),
                           "Isp_vac_s": float(sol.Isp_vacuum[n - 1]) / G0}
                except Exception as exc:  # noqa: BLE001
                    row = {"pair": name, "trace": tr, "n_frz": nfz, "error": f"{type(exc).__name__}: {exc}"}
                rows.append(row)
                print(json.dumps(row), flush=True)
        print(f"   {name}: full-list shifting Tc {shift.Tc:.2f} K, Isp_vac {shift.Isp_vac:.3f} s", flush=True)
    jdump({"rows": rows}, OUT / "diag_frozen2.json")


STAGES = {"env": stage_env, "rp1311": stage_rp1311, "grid": stage_grid, "timing": stage_timing,
          "report": stage_report, "diag_frozen": stage_diag_frozen,
          "diag_frozen2": stage_diag_frozen2}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in STAGES:
        print(f"usage: run_T1.py {{{'|'.join(STAGES)}}}")
        sys.exit(2)
    STAGES[sys.argv[1]]()
