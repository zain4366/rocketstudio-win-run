"""run_T7: Propellants measurements (T7). Called by tools/run_T7.ps1, one stage at a time.

Stages (engine venv; the numbers count only when NASA CEA is importable on the laptop)
  env     versions of Python, pydantic, cea, numpy, pytest; CPU count          -> results/T7/env.json
  tables  tools/t7/make_tables.py --cea: embedded tables for every library record NASA CEA can
          solve (the T1 nodes are kept), then the table checks                 -> data/propellants/tables
  engine  library solve of every record at its default point (L3); O/F sweeps of LOX/RP-1 and
          LOX/LH2 at the SP-125 conditions with optimum, band and the T1 stored points (O1);
          KNSB and KNDX against their published tables (S1); the fallback chain with NASA CEA
          there, taken away, and with no table (F1); process pool against serial and the
          Isp(O/F, pc) map (W1); cancel timing of a running sweep job with NASA CEA workers (J1)
                                                                               -> results/T7/engine.json
  report  results/T7/metrics.json (with the code hash) and results/T7/summary.md

Every part of `engine` runs even if an earlier part failed; a part that failed is recorded with its
error, and verify_T7 then fails on it by name.

Usage:  python tools/run_T7.py <stage>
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
import tempfile
import time
import traceback
from pathlib import Path

from measured_on import GITHUB, github_run

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T7"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
DATA = ROOT / "data" / "propellants"
sys.path.insert(0, str(ENGINE))

ENGINE_SOURCE = "laptop-cea"
TABLE_ISP_RESOLUTION_S = 0.5          # SP-125 prints Isp to 1 s (verify_T7 O1 checks this value was used)
OPT_CASES = (("LOX/RP-1", "V-THERMO-20", (1.80, 3.20, 0.02)), ("LOX/LH2", "V-THERMO-21", (3.00, 6.00, 0.05)))
T1_QUANTITIES = ("Isp_amb_s", "Isp_vac_s", "cstar_m_s", "Tc_K", "gamma", "M_kg_mol")
CANCEL_RUNS = 5
LOX_RP1 = {"fuel": [{"name": "RP-1", "fraction": 1.0, "T_K": 298.15}],
           "oxidizer": [{"name": "O2(L)", "fraction": 1.0, "T_K": 90.17}]}
KNSB = {"fuel": [{"name": "sorbitol", "fraction": 1.0, "T_K": 298.15}],
        "oxidizer": [{"name": "KNO3", "fraction": 1.0, "T_K": 298.15}]}
VENDOR_SRC = "run_T7 probe record: reference values typed in for the screening tier (not a real propellant)"


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _app_name() -> str:
    return json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]


def redact(obj, name: str | None = None):
    """Product name -> <APP_NAME> in result files (verify_T0 C4; same as run_T5)."""
    name = name or _app_name()
    if isinstance(obj, str):
        return obj.replace(name, "<APP_NAME>")
    if isinstance(obj, dict):
        return {k: redact(v, name) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v, name) for v in obj]
    return obj


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(redact(obj), indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def code_hash() -> str:
    """Hash of everything T7's measured numbers depend on (verify_T7 H1). POSIX path order, LF."""
    pats = ["engine/rocketstudio/propellants/*.py", "engine/rocketstudio/thermo/*.py", "engine/rocketstudio/core/*.py",
            "engine/rocketstudio/api/*.py", "data/propellants/*.json", "data/propellants/tables/*.json",
            "data/credibility/*.json", "validation/cases/V-THERMO-2*/case.yaml", "engine/tests/golden/V-THERMO-2*.json",
            "app/ui/shell/index.html", "app/ui/shell/css/*.css", "app/ui/shell/js/*.js", "app/ui/shell/js/components/*.js",
            "app/ui/shell/js/pages/*.js", "app/ui/shell/vendor/manifest.json", "app/sidecar/*.spec",
            "tools/run_T7.py", "tools/t7/*.py", "tools/t7/*.cjs", "tools/t6/launch_T6.ps1"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def has_cea() -> bool:
    return importlib.util.find_spec("cea") is not None


def source_name() -> str:
    """Numbers count from the laptop with NASA CEA, or from a GitHub Windows machine under its own label (tools/measured_on.py); anything
    else is a named dry run."""
    if has_cea() and github_run():
        return GITHUB[ENGINE_SOURCE]
    return ENGINE_SOURCE if has_cea() and os.name == "nt" else ("cea-not-laptop" if has_cea() else "no-cea-dry-run")


def cea_only():
    """Tiers allowed for the measurements that must be NASA CEA (no fallback can stand in)."""
    return ("cea",) if has_cea() else None


def _err(exc: BaseException) -> str:
    return f"{getattr(exc, 'code', type(exc).__name__)}: {exc}"[:300]


# ----------------------------------------------------------------------------- env, tables

def stage_env() -> int:
    from importlib.metadata import PackageNotFoundError, version
    vers = {}
    for pkg in ("pydantic", "pydantic_core", "cea", "numpy", "pytest"):
        try:
            vers[pkg] = version(pkg)
        except PackageNotFoundError:
            vers[pkg] = None
    env = {"python": platform.python_version(), "platform": platform.platform(), "machine": platform.machine(),
           "cpu_count": os.cpu_count(), "versions": vers, "source": source_name(),
           "date": time.strftime("%Y-%m-%d %H:%M:%S")}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    return 0


def stage_tables() -> int:
    if not has_cea():
        print("tables: NASA CEA not importable here; the committed tables (T1 grid) are kept")
        return 0
    LOGS.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONPATH=str(ENGINE), PYTHONIOENCODING="utf-8")
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "t7" / "make_tables.py"), "--cea"], env=env, cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    (LOGS / "make_tables.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    print(p.stdout[-3000:], p.stderr[-2000:])
    if p.returncode != 0:
        return p.returncode
    from rocketstudio.propellants import tables
    bad = []
    for name, t in sorted(tables.tables().items()):
        try:
            tables.check(t, name)
        except Exception as exc:  # noqa: BLE001
            bad.append(f"{name}: {exc}")
    print(f"{len(tables.tables())} tables, {len(bad)} bad", *bad, sep="\n")
    return 1 if bad else 0


# ----------------------------------------------------------------------------- engine parts

def part_library() -> dict:
    from rocketstudio.propellants import library, sources
    lib = library.bundled()["library"]
    jobs = []
    for r in lib["hybrid_pairs"] + lib["solids"]:
        jobs.append((r["id"], r, {"fuel": r["fuel"], "oxidizer": r["oxidizer"]}, r["of_default"], r["pc_default_Pa"],
                     r["eps_default"]))
    comp = {x["id"]: x["components"] for x in lib["liquids"]}
    ld = lib["liquid_defaults"]
    for name, d in ld["pairs"].items():
        ox, fu = name.split("|")
        jobs.append((f"{ox}/{fu}", {"cea": True}, {"fuel": comp[fu], "oxidizer": comp[ox]}, d["of_default"],
                     ld["pc_default_Pa"], ld["eps_default"]))
    recs, used = [], set()
    for pid, r, props, of, pc, eps in jobs:
        row = {"id": pid, "cea": bool(r.get("cea")), "of": of, "pc_Pa": pc, "eps": eps}
        if not row["cea"]:
            row.update(status=r.get("status"), reason=r.get("reason"), solved=False)
            recs.append(row)
            continue
        t = time.perf_counter()
        try:
            ev = sources.evaluate(props, float(of), float(pc), eps=float(eps), sources=cea_only())
            v = ev.values
            row.update(solved=ev.kind == "cea", kind=ev.kind, source_tag=ev.label, Tc_K=v["Tc_K"],
                       cstar_m_s=v["cstar_m_s"], Isp_vac_s=v["Isp_vac_s"], warnings=len(ev.warnings))
            if ev.kind == "cea":
                used.update(c["name"] for role in props.values() for c in role)
        except Exception as exc:  # noqa: BLE001
            row.update(solved=False, error=_err(exc))
        row["seconds"] = round(time.perf_counter() - t, 4)
        recs.append(row)
        print(f"  {pid}: {row.get('source_tag') or row.get('error')}")
    liquids = {x["id"]: all(c["name"] in used for c in x["components"]) for x in lib["liquids"]}
    return {"records": recs, "liquids_solved_in_a_pair": liquids,
            "note": "liquids are solved as the default pairs of library.json liquid_defaults; GOX through GOX/HTPB"}


def _table_best(case: dict) -> dict:
    """The table's optimum row: the highest printed Isp; a tie in the printed (1 s) value is
    settled by the row's own unrounded c* x Ct / g0."""
    rows = [r for r in case["rows"] if r.get("Isp_amb_s") is not None]
    top = max(r["Isp_amb_s"] for r in rows)
    tied = [r for r in rows if r["Isp_amb_s"] == top]
    best = max(tied, key=lambda r: r["printed"]["cstar_ft_s"] * r["printed"]["Ct"])
    return {"of": best["of"], "isp_s": best["Isp_amb_s"], "tied_rows_of": [r["of"] for r in tied],
            "rows": [[r["of"], r["Isp_amb_s"]] for r in rows]}


def part_optimum() -> list[dict]:
    from rocketstudio.propellants import sweep
    out = []
    for pair, case_id, (lo, hi, step) in OPT_CASES:
        row: dict = {"pair": pair}
        try:
            case = jload(ROOT / "validation" / "cases" / case_id / "case.yaml")
            gold = jload(ENGINE / "tests" / "golden" / f"{case_id}.json")
            cea = case["cea"]
            best = _table_best(case)
            t1 = {float(p["key"].split("=")[1]): p["values"] for p in gold["points"]}
            n = int(round((hi - lo) / step))
            ofs = sorted({round(lo + step * i, 10) for i in range(n + 1)} | set(t1))
            spec = {"kind": "of", "propellants": cea["propellants"], "model": cea["model"], "pe_Pa": cea["pe_Pa"],
                    "ambient_p_Pa": cea["pe_Pa"], "of": ofs, "pc_Pa": [cea["pc_Pa"]], "objective": "Isp_amb_s"}
            t = time.perf_counter()
            res = sweep.run(spec, sweep.serial_runner(cea_only()))
            sec = time.perf_counter() - t
            ys = res["data"]["Isp_amb_s"][0]
            opt = res["optimum"][0]
            band_rel = TABLE_ISP_RESOLUTION_S / float(best["isp_s"])
            band = sweep.band(res["of"], ys, opt["value"], band_rel)
            worst, npts, per = 0.0, 0, []
            for of, vals in t1.items():
                i = res["of"].index(of)
                for q in T1_QUANTITIES:
                    ours = res["data"][q][0][i]
                    if ours is None:
                        worst = math.inf
                        continue
                    worst = max(worst, abs(ours - vals[q]) / abs(vals[q]))
                npts += 1
                per.append({"of": of, "Isp_amb_s": ys[i], "t1_Isp_amb_s": vals["Isp_amb_s"]})
            row.update(of_opt=opt["of"], isp_opt_s=opt["value"], refined=opt["refined"], at_edge=opt["at_edge"],
                       band=band, band_rel=band_rel, swept=[res["of"][0], res["of"][-1]], points=res["points"],
                       failed_points=len(res["failed"]), sources=res["sources"], seconds=round(sec, 3),
                       ref={"of": best["of"], "isp_s": best["isp_s"], "case_id": case_id,
                            "citation": f"{case['citation']['book']}, {case['citation']['table']}, p. {case['citation']['page']}",
                            "conditions": case["citation"]["conditions"], "tied_rows_of": best["tied_rows_of"],
                            "table_rows": best["rows"]},
                       t1_points={"n": npts, "max_rel": worst, "quantities": list(T1_QUANTITIES), "points": per,
                                  "from": f"engine/tests/golden/{case_id}.json (T1 laptop NASA CEA values)"},
                       curve={"of": res["of"], "Isp_amb_s": ys})
            print(f"  {pair}: optimum O/F {opt['of']:.3f}, Isp {opt['value']:.2f} s; band {band}; table {best['of']} / "
                  f"{best['isp_s']} s; {npts} T1 points max rel {worst:.2e}; {res['sources']}")
        except Exception as exc:  # noqa: BLE001
            row["error"] = _err(exc)
            print(f"  {pair}: {row['error']}")
        out.append(row)
    return out


def part_published_solids() -> list[dict]:
    from rocketstudio.propellants import library, sources
    out = []
    for r in library.bundled()["library"]["solids"]:
        pub = r.get("published")
        if not pub:
            continue
        row = {"id": r["id"], "ref": {"Tc_K": pub["Tc_K"], "cstar_m_s": pub["cstar_m_s"], "pc_Pa": pub["pc_Pa"],
                                      "of": pub["of"], "citation": pub["citation"]}}
        try:
            ev = sources.evaluate({"fuel": r["fuel"], "oxidizer": r["oxidizer"]}, float(pub["of"]), float(pub["pc_Pa"]),
                                  eps=float(r["eps_default"]), sources=cea_only())
            row.update(source_tag=ev.label, kind=ev.kind,
                       ours={"Tc_K": ev.values["Tc_K"], "cstar_m_s": ev.values["cstar_m_s"]},
                       rel={q: (ev.values[q] - pub[q]) / pub[q] for q in ("Tc_K", "cstar_m_s")})
            print(f"  {r['id']}: Tc {ev.values['Tc_K']:.1f} K vs {pub['Tc_K']}, c* {ev.values['cstar_m_s']:.1f} vs "
                  f"{pub['cstar_m_s']} m/s ({ev.label})")
        except Exception as exc:  # noqa: BLE001
            row["error"] = _err(exc)
            print(f"  {r['id']}: {row['error']}")
        out.append(row)
    return out


def _project(props, of, pc, eps=20.0, model="shifting"):
    from rocketstudio.core import schema
    p = schema.new_project("t7", created_utc="1970-01-01T00:00:00.000Z")
    p.modules["thermo"] = schema.ModuleData(inputs={"propellants": props, "of": of, "pc_Pa": pc, "eps": eps,
                                                    "pe_Pa": None, "model": model, "ambient_p_Pa": 101325.0,
                                                    "options": {}})
    return p


def _solve_case(name: str, props, of, pc, eps=20.0, model="shifting") -> dict:
    """One point through the real pipeline (module solve, credibility record): what the app stores."""
    from rocketstudio.core import pipeline
    from rocketstudio.propellants import sources
    p = _project(props, of, pc, eps, model)
    out = pipeline.solve(p, "thermo", store=None, use_cache=False)[-1]
    if out.status != "solved":
        e = out.error
        code = getattr(e, "code", None) or (e.get("code") if isinstance(e, dict) else None)
        msg = getattr(e, "message", None) or (e.get("message") if isinstance(e, dict) else str(e))
        return {"name": name, "kind": None, "error_code": code, "error": str(msg)[:300]}
    r = p.results["thermo"]
    c = r.credibility[0]
    return {"name": name, "kind": sources.source_kind(r.values), "label": str(r.values.get("source", "")),
            "badge": c.badge if c.badge == "ESTIMATE" else None, "badge_shown": c.badge, "method_id": c.method_id,
            "Isp_vac_s": r.values.get("Isp_vac_s"), "cstar_m_s": r.values.get("cstar_m_s"), "Tc_K": r.values.get("Tc_K"),
            "warnings": list(r.warnings)[:4]}


def stage_nocea() -> int:
    """Child process of `engine`: NASA CEA is made unimportable before anything loads it (what a
    machine without the package sees), then the same pipeline is asked. Prints JSON."""
    sys.modules["cea"] = None                      # `import cea` now raises ImportError
    user = tempfile.mkdtemp(prefix="rs_t7_nocea_")
    os.environ["ROCKETSTUDIO_USER_DATA"] = user
    from rocketstudio.propellants import library
    from rocketstudio.thermo import api
    cea_seen = None
    try:
        api._cea()
        cea_seen = "NASA CEA still loaded"
    except Exception as exc:  # noqa: BLE001
        cea_seen = getattr(exc, "code", type(exc).__name__)
    library.upsert_custom("propellant", {"id": "Probe X", "kind": "solid", "source": VENDOR_SRC,
                                         "reference_performance": {"Tc_K": 2900.0, "M_kg_mol": 0.0245, "gamma": 1.21,
                                                                   "pc_Pa": 6.9e6, "source": VENDOR_SRC}})
    probe = {"fuel": [{"name": "ref:Probe X", "fraction": 1.0, "T_K": None}], "oxidizer": []}
    cases = [_solve_case("cea_removed_table", LOX_RP1, 2.6, 7.0e6),
             _solve_case("no_table_screening", probe, 0.0, 5.0e6, eps=8.0)]
    # badge count over more fallback results: table points across the grid and screening points
    extra = [_solve_case(f"table {of} {pc:g}", LOX_RP1, of, pc) for of in (2.2, 2.6, 3.0) for pc in (2.0e6, 7.0e6, 1.5e7)]
    extra += [_solve_case(f"table KNSB {pc:g}", KNSB, 1.857, pc, eps=8.0) for pc in (2.0e6, 6.0e6)]
    extra += [_solve_case(f"screening {pc:g}", probe, 0.0, pc, eps=8.0) for pc in (2.0e6, 8.0e6)]
    est = [c for c in cases + extra if c.get("kind") in ("table", "screening")]
    out = {"cea_import": cea_seen, "cases": cases, "extra": extra,
           "estimate_badges": {"n": len(est), "with_estimate": sum(1 for c in est if c.get("badge_shown") == "ESTIMATE"),
                               "not_fallback": [c["name"] for c in cases + extra if c.get("kind") not in ("table", "screening")]}}
    print("T7_NOCEA_JSON " + json.dumps(out, default=str))
    return 0


def part_fallback() -> dict:
    cases = []
    try:
        cases.append(_solve_case("cea_available", LOX_RP1, 2.6, 7.0e6))
    except Exception as exc:  # noqa: BLE001
        cases.append({"name": "cea_available", "kind": None, "error": _err(exc)})
    try:
        cases.append(_solve_case("physics_refusal", KNSB, 1.857, 3.0e6, eps=8.0, model="frozen_chamber"))
    except Exception as exc:  # noqa: BLE001
        cases.append({"name": "physics_refusal", "kind": None, "error_code": getattr(exc, "code", None), "error": _err(exc)})
    env = dict(os.environ, PYTHONPATH=str(ENGINE), PYTHONIOENCODING="utf-8")
    p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "_nocea"], env=env, cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    LOGS.mkdir(parents=True, exist_ok=True)
    (LOGS / "nocea.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    line = next((ln for ln in p.stdout.splitlines() if ln.startswith("T7_NOCEA_JSON ")), None)
    if line is None:
        return {"cases": cases, "error": f"no-CEA child process failed (exit {p.returncode}): {p.stderr[-400:]}"}
    child = json.loads(line[len("T7_NOCEA_JSON "):])
    cases += child["cases"]
    for c in cases:
        print(f"  {c['name']}: {c.get('kind') or c.get('error_code')}: {str(c.get('label') or c.get('error'))[:110]} "
              f"[{c.get('badge_shown')}]")
    return {"cases": cases, "estimate_badges": child["estimate_badges"], "cea_import_in_child": child["cea_import"],
            "extra": child["extra"],
            "how": "cea_removed_table and no_table_screening ran in a child process where `import cea` fails "
                   "(sys.modules['cea'] = None before any import); every case went through core.pipeline.solve"}


def part_sweep() -> dict:
    from rocketstudio.propellants import sweep
    workers = max(2, min(4, os.cpu_count() or 2))
    spec = {"kind": "map", "propellants": LOX_RP1, "eps": 20.0, "of": {"min": 1.8, "max": 3.4, "n": 25},
            "pc_Pa": {"min": 1.0e6, "max": 2.0e7, "n": 16, "spacing": "log"}}
    t = time.perf_counter()
    a = sweep.run(spec, sweep.serial_runner(cea_only()))
    ts = time.perf_counter() - t
    t = time.perf_counter()
    b = sweep.run(spec, sweep.pool_runner(workers, cea_only()))
    tp = time.perf_counter() - t
    worst, compared = 0.0, 0
    for q in sweep.QUANTITIES:
        for ra, rb in zip(a["data"][q], b["data"][q]):
            for x, y in zip(ra, rb):
                if x is None or y is None:
                    if x is not y:
                        worst = math.inf
                    continue
                compared += 1
                worst = max(worst, abs(x - y) / max(abs(x), 1e-300))
    cells = [v for rowv in b["data"]["Isp_vac_s"] for v in rowv]
    finite = sum(1 for v in cells if isinstance(v, (int, float)) and math.isfinite(v))
    opt = [o for o in b["optimum"] if o]
    out = {"points": b["points"], "workers": workers, "pool_vs_serial_max_rel": worst, "values_compared": compared,
           "serial_s": ts, "pool_s": tp, "failed_points": len(a["failed"]) + len(b["failed"]),
           "failed_examples": (a["failed"] + b["failed"])[:3], "sources": b["sources"],
           "heat_map": {"cells": len(cells), "finite": finite, "of": [b["of"][0], b["of"][-1], len(b["of"])],
                        "pc_Pa": [b["pc_Pa"][0], b["pc_Pa"][-1], len(b["pc_Pa"])],
                        "isp_vac_min_s": min((v for v in cells if v is not None), default=None),
                        "isp_vac_max_s": max((v for v in cells if v is not None), default=None)},
           "optimum_of_by_pc": [[o["pc_Pa"], o["of"], o["value"], o["at_edge"]] for o in opt]}
    print(f"  {out['points']} points: serial {ts:.2f} s, {workers} processes {tp:.2f} s, max rel {worst:.2e}; "
          f"heat map {finite}/{len(cells)} finite; {b['sources']}")
    return out


def part_cancel() -> dict:
    """Cancel of a running sweep job in a real sidecar with real engine workers (NASA CEA on the
    laptop): time from the cancel request to the `cancelled` event on the WebSocket."""
    sys.path.insert(0, str(ENGINE / "tests" / "unit"))
    from rocketstudio.api import server
    from t6_helpers import WSClient, req, start, stop
    from t7_helpers import pid_alive
    tmp = Path(tempfile.mkdtemp(prefix="rs_t7_cancel_"))
    os.environ["ROCKETSTUDIO_USER_DATA"] = str(tmp / "user")
    (tmp / "logs").mkdir()
    em = server.build_engines(tmp / "logs", names=("thermo",))
    em.start_all()
    out: dict = {"cancel_ms": [], "progress_after_cancel": 0, "workers_alive_after": 0, "runs": []}
    httpd = None
    try:
        if not em.wait_all_ready(180.0):
            st = em.status()
            if (st.get("thermo") or {}).get("state") != "ready":
                return dict(out, error=f"thermo engine did not start: {json.dumps(st)[:300]}")
        httpd, sc, _ = start(tmp, engines=em)
        port = httpd.server_port
        spec = {"kind": "map", "propellants": LOX_RP1, "eps": 20.0, "of": {"min": 1.8, "max": 3.4, "n": 75},
                "pc_Pa": {"min": 1.0e6, "max": 2.0e7, "n": 80, "spacing": "log"}}
        for k in range(CANCEL_RUNS):
            ws = WSClient(port)
            ws.recv()
            st, body = req(port, "POST", "/v1/jobs", {"kind": "thermo.sweep", "params": {"spec": spec}})
            if st not in (200, 201, 202):
                out["runs"].append({"error": f"POST /v1/jobs {st}: {str(body)[:200]}"})
                break
            jid = body["job_id"]
            got = []
            end = time.monotonic() + 180
            while sum(1 for e in got if e["type"] == "progress") < 4 and time.monotonic() < end:
                m = ws.recv(timeout=180)
                if m and m.get("type") == "job" and m["event"]["job_id"] == jid:
                    got.append(m["event"])
                    if m["event"]["type"] in ("done", "failed", "cancelled"):
                        break
            n_before = len(got)
            pids = [p for p in [em.engines["thermo"].pid, *sc.sweep_pool.pids()] if p]
            t0 = time.perf_counter()
            st, res = req(port, "DELETE", f"/v1/jobs/{jid}")
            while got and got[-1]["type"] not in ("cancelled", "done", "failed"):
                m = ws.recv(timeout=30)
                if m and m.get("type") == "job" and m["event"]["job_id"] == jid:
                    got.append(m["event"])
            ms = (time.perf_counter() - t0) * 1000.0
            time.sleep(0.4)
            st2, evs = req(port, "GET", f"/v1/jobs/{jid}/events?since={got[-1]['seq']}")
            after = len((evs or {}).get("events") or [])
            ws.close()
            end = time.monotonic() + 5.0
            while any(pid_alive(p) for p in pids) and time.monotonic() < end:
                time.sleep(0.02)
            alive = sum(1 for p in pids if pid_alive(p))
            final = got[-1]["type"]
            run = {"cancel_ms": ms, "final_event": final, "events_before_cancel": n_before, "events_after_cancelled": after,
                   "worker_processes": len(pids), "alive_after": alive,
                   "progress_at_cancel": next((e.get("fraction", e.get("progress")) for e in reversed(got[:n_before])
                                               if e["type"] == "progress"), None)}
            out["runs"].append(run)
            if final == "cancelled":
                out["cancel_ms"].append(ms)
            out["progress_after_cancel"] += after
            out["workers_alive_after"] += alive
            print(f"  cancel {k + 1}: {ms:.1f} ms, final event {final}, {len(pids)} worker processes, {alive} alive after, "
                  f"{after} events after")
            if not em.engines["thermo"].wait_ready(180.0):
                out["error"] = "the thermo engine did not come back after a cancel"
                break
        # the next sweep still works
        st, body = req(port, "POST", "/v1/jobs", {"kind": "thermo.sweep", "params": {"spec": dict(
            spec, kind="of", of={"min": 2.0, "max": 3.0, "n": 21}, pc_Pa={"values": [7.0e6]})}})
        end = time.monotonic() + 120
        state = None
        while time.monotonic() < end:
            st, job = req(port, "GET", f"/v1/jobs/{body['job_id']}")
            state = job.get("state")
            if state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        out["sweep_after_cancels"] = state
    finally:
        if httpd is not None:
            stop(httpd)
        em.stop_all()
    return out


def stage_engine() -> int:
    eng: dict = {"source": source_name(), "date": time.strftime("%Y-%m-%d %H:%M:%S"), "cpu_count": os.cpu_count(),
                 "errors": {}}
    try:
        from rocketstudio import thermo
        eng["cea"] = thermo.source_tag() if has_cea() else None
    except Exception as exc:  # noqa: BLE001
        eng["cea"] = None
        eng["errors"]["cea"] = _err(exc)
    parts = (("library", part_library), ("optimum", part_optimum), ("published_solids", part_published_solids),
             ("fallback", part_fallback), ("sweep", part_sweep), ("cancel", part_cancel))
    for name, fn in parts:
        print(f"== {name} ==", flush=True)
        t = time.perf_counter()
        try:
            eng[name] = fn()
        except Exception as exc:  # noqa: BLE001 - one failed part must not lose the others (PLAN 11.0 rule 3)
            eng["errors"][name] = _err(exc)
            (LOGS).mkdir(parents=True, exist_ok=True)
            (LOGS / f"engine_{name}_traceback.txt").write_text(traceback.format_exc(), encoding="utf-8")
            print(f"  FAILED: {eng['errors'][name]}")
        eng.setdefault("seconds", {})[name] = round(time.perf_counter() - t, 2)
        jdump(eng, OUT / "engine.json")
    print(f"engine: source {eng['source']}; parts failed: {sorted(eng['errors']) or 'none'}")
    return 1 if eng["errors"] else 0


# ----------------------------------------------------------------------------- report

def _f(x, nd=1):
    return "n/a" if not isinstance(x, (int, float)) or not math.isfinite(x) else f"{x:.{nd}f}"


def stage_report() -> int:
    env, eng, e2e = jload(OUT / "env.json"), jload(OUT / "engine.json"), jload(OUT / "ui" / "e2e.json")
    eng = eng or {}
    m = {"code_hash": code_hash(), "date": time.strftime("%Y-%m-%d %H:%M:%S"), "env": env,
         "engine_source": eng.get("source"), "ui_source": (e2e or {}).get("source"),
         "engine_errors": eng.get("errors"),
         "library": {"records": len((eng.get("library") or {}).get("records") or []),
                     "solved": sum(1 for r in (eng.get("library") or {}).get("records") or [] if r.get("solved"))},
         "optimum": [{k: r.get(k) for k in ("pair", "of_opt", "isp_opt_s", "band", "at_edge", "error")}
                     | {"ref_of": (r.get("ref") or {}).get("of"), "ref_isp_s": (r.get("ref") or {}).get("isp_s"),
                        "t1_max_rel": (r.get("t1_points") or {}).get("max_rel")} for r in eng.get("optimum") or []],
         "published_solids": [{"id": r.get("id"), "ours": r.get("ours"), "rel": r.get("rel"), "error": r.get("error")}
                              for r in eng.get("published_solids") or []],
         "fallback": [{k: c.get(k) for k in ("name", "kind", "badge_shown", "error_code")}
                      for c in (eng.get("fallback") or {}).get("cases") or []],
         "sweep": {k: (eng.get("sweep") or {}).get(k) for k in ("points", "workers", "pool_vs_serial_max_rel", "serial_s",
                                                                 "pool_s", "failed_points")},
         "cancel_ms": (eng.get("cancel") or {}).get("cancel_ms"),
         "ui": None if not e2e else {"screenshots": len(e2e.get("screenshots") or []), "jobs": e2e.get("jobs"),
                                     "assertions": sum(len(v) for v in (e2e.get("coverage") or {}).values()),
                                     "failed": sum(1 for v in (e2e.get("coverage") or {}).values() for a in v if not a.get("ok"))}}
    jdump(m, OUT / "metrics.json")
    L = ["# T7 Propellants: measured", "",
         f"Engine numbers: source `{eng.get('source')}`, {eng.get('cea')}, {eng.get('date')}. UI numbers: source "
         f"`{(e2e or {}).get('source')}`. Only `laptop-cea` and `webview2` count, or the same from GitHub's Windows machines (verify_T7).", ""]
    if eng.get("errors"):
        L += ["Parts that failed: " + "; ".join(f"{k}: {v}" for k, v in eng["errors"].items()), ""]
    recs = (eng.get("library") or {}).get("records") or []
    if recs:
        L += ["## Library records at their default point (L3)", "",
              "| Record | O/F | pc (MPa) | Area ratio | Source | Tc (K) | c* (m/s) | Isp vac (s) |", "|---|---|---|---|---|---|---|---|"]
        for r in recs:
            src = r.get("source_tag") or (f"unavailable: {r.get('reason')}" if not r.get("cea") else f"ERROR {r.get('error')}")
            L.append(f"| {r['id']} | {_f(r.get('of'), 3)} | {_f((r.get('pc_Pa') or 0) / 1e6, 2)} | {_f(r.get('eps'), 0)} | {src} | "
                     f"{_f(r.get('Tc_K'), 0)} | {_f(r.get('cstar_m_s'), 0)} | {_f(r.get('Isp_vac_s'), 1)} |")
        L.append("")
    if eng.get("optimum"):
        L += ["## Optimum O/F against NASA SP-125 (O1; threshold 1.5 % on Isp, band from the table's 0.5 s resolution)", "",
              "| Pair | Our optimum O/F | Band | Table O/F | Our Isp (s) | Table Isp (s) | Difference | T1 points (max rel) |",
              "|---|---|---|---|---|---|---|---|"]
        for r in eng["optimum"]:
            if r.get("error"):
                L.append(f"| {r['pair']} | ERROR {r['error']} | | | | | | |")
                continue
            ref, t1 = r["ref"], r["t1_points"]
            L.append(f"| {r['pair']} | {_f(r['of_opt'], 3)} | {_f(r['band'][0], 2)} to {_f(r['band'][1], 2)} | {ref['of']} | "
                     f"{_f(r['isp_opt_s'], 2)} | {ref['isp_s']} | {(r['isp_opt_s'] - ref['isp_s']) / ref['isp_s']:+.2%} | "
                     f"{t1['n']} ({t1['max_rel']:.1e}) |")
        L.append("")
    if eng.get("published_solids"):
        L += ["## KNSB and KNDX against published tables (S1; threshold 1.5 %)", "",
              "| Propellant | Tc ours (K) | Tc published (K) | Difference | c* ours (m/s) | c* published (m/s) | Difference | Source |",
              "|---|---|---|---|---|---|---|---|"]
        for r in eng["published_solids"]:
            if r.get("error"):
                L.append(f"| {r['id']} | ERROR {r['error']} | | | | | | |")
                continue
            o, ref, rel = r["ours"], r["ref"], r["rel"]
            L.append(f"| {r['id']} | {_f(o['Tc_K'], 0)} | {ref['Tc_K']:g} | {rel['Tc_K']:+.2%} | {_f(o['cstar_m_s'], 0)} | "
                     f"{ref['cstar_m_s']:g} | {rel['cstar_m_s']:+.2%} | {ref['citation'].split(':')[0][:90]} |")
        L.append("")
    fb = eng.get("fallback") or {}
    if fb.get("cases"):
        L += ["## Fallback chain (F1)", "", "| Case | Answered by | Badge | Source named on the result |", "|---|---|---|---|"]
        for c in fb["cases"]:
            L.append(f"| {c['name']} | {c.get('kind') or 'error ' + str(c.get('error_code'))} | {c.get('badge_shown') or ''} | "
                     f"{str(c.get('label') or c.get('error') or '')[:120]} |")
        est = fb.get("estimate_badges") or {}
        L += ["", f"ESTIMATE badge on {est.get('with_estimate')} of {est.get('n')} table and screening results.", ""]
    s = eng.get("sweep") or {}
    if s:
        L += ["## Sweeps (W1, J1)", "",
              f"- {s.get('points')} points: serial {_f(s.get('serial_s'), 2)} s, {s.get('workers')} processes {_f(s.get('pool_s'), 2)} s; "
              f"largest relative difference {s.get('pool_vs_serial_max_rel'):.1e} (threshold 1e-12); {s.get('failed_points')} failed points",
              f"- heat map: {(s.get('heat_map') or {}).get('finite')} of {(s.get('heat_map') or {}).get('cells')} cells finite"]
    c = eng.get("cancel") or {}
    if c.get("cancel_ms"):
        L.append(f"- cancel of a running sweep job: {', '.join(_f(x, 0) for x in c['cancel_ms'])} ms (threshold 200 ms, worst counts); "
                 f"{c.get('progress_after_cancel')} events after cancel; {c.get('workers_alive_after')} worker processes left alive")
    if e2e:
        j = e2e.get("jobs") or {}
        L += ["", "## Page (P1, J1)", "",
              f"- {len(e2e.get('screenshots') or [])} screenshots; UI cancel {_f(j.get('cancel_ms'), 0)} ms; page switch during a sweep "
              f"{_f(j.get('page_switch_during_sweep_ms'), 0)} ms; {m['ui']['assertions']} assertions, {m['ui']['failed']} failed"]
    (OUT / "summary.md").write_text(redact("\n".join(L) + "\n"), encoding="utf-8")
    print("\n".join(L))
    return 0


STAGES = {"env": stage_env, "tables": stage_tables, "engine": stage_engine, "report": stage_report, "_nocea": stage_nocea}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in STAGES:
        print("usage: python tools/run_T7.py {env|tables|engine|report}")
        sys.exit(2)
    sys.exit(STAGES[sys.argv[1]]())
