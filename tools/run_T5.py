"""run_T5: core foundation measurements (T5). Called by tools/run_T5.ps1, one stage at a time.

Stages (engine venv)
  env     versions of Python, pydantic (+ core), cea, rocketpy; pip freeze      -> results/T5/env.json
  golden  `python -m rocketstudio golden run --seed-missing` over validation/cases: every case
          with a runner (the 15 V-THERMO cases) against its reference and the stored golden
          values; golden files missing so far (RP-1311 cases) are seeded       -> results/T5/golden.json
  cli     `python -m rocketstudio solve thermo` on a copy of the LOX/RP-1 test project, twice in
          fresh processes with one run store (2nd = cache hit), once with --no-cache --force;
          status, runs list, runs rerun                                        -> results/T5/cli.json
  report  results/T5/metrics.json (with the code hash) and results/T5/summary_tables.md

Usage:  python tools/run_T5.py <stage>
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T5"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
P2 = ENGINE / "tests" / "data" / "projects" / "p2_thermo_inputs.rocketstudio"


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _app_name() -> str:
    return json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]


def redact(obj, name: str | None = None):
    """Replace the product name with <APP_NAME> in result files: verify_T0 C4 allows the literal only
    in shared/constants.json (PLAN 4.5), and provenance records carry it (T2 did the same)."""
    name = name or _app_name()
    if isinstance(obj, str):
        return obj.replace(name, "<APP_NAME>")
    if isinstance(obj, dict):
        return {k: redact(v, name) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v, name) for v in obj]
    return obj


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(redact(obj), indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def code_hash() -> str:
    """Hash of everything T5's measured numbers depend on (verify_T5 H1). POSIX path order, LF."""
    pats = ["engine/rocketstudio/units/*.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/io/*.py",
            "engine/rocketstudio/cli/*.py", "engine/rocketstudio/propellants/*.py", "engine/rocketstudio/__main__.py",
            "engine/rocketstudio/thermo/*.py", "engine/tests/data/*.json", "engine/tests/data/projects/*",
            "engine/tests/golden/*.json", "validation/cases/V-THERMO-*/case.yaml", "data/credibility/*.json",
            "data/propellants/ingredients.json", "results/T1/cantera_ref.json", "tools/run_T5.py",
            "tools/make_credibility.py", "tools/seed_golden_T1.py"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def cli(*args: str, timeout: float = 1800) -> tuple[subprocess.CompletedProcess, float]:
    env = dict(os.environ, PYTHONPATH=str(ENGINE), PYTHONIOENCODING="utf-8")
    t = time.perf_counter()
    p = subprocess.run([sys.executable, "-m", "rocketstudio", *args], cwd=str(ROOT), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return p, time.perf_counter() - t


# ------------------------------------------------------------------------------- stages

def stage_env() -> int:
    from importlib.metadata import PackageNotFoundError, version
    vers = {}
    for pkg in ("pydantic", "pydantic_core", "annotated-types", "typing_extensions", "typing-inspection",
                "cea", "rocketpy", "numpy", "scipy", "pytest"):
        try:
            vers[pkg] = version(pkg)
        except PackageNotFoundError:
            vers[pkg] = None
    pins = {}
    for ln in (ENGINE / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if "==" in ln and not ln.strip().startswith("#"):
            n, v = ln.split("==", 1)
            pins[n.strip().lower().replace("_", "-")] = v.strip()
    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze", "--all"], capture_output=True, text=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    (LOGS / "pip_freeze_engine.txt").write_text(freeze.stdout, encoding="utf-8")
    env = {"python": platform.python_version(), "platform": platform.platform(), "machine": platform.machine(),
           "cpu_count": os.cpu_count(), "versions": vers, "pins": pins,
           "date": time.strftime("%Y-%m-%d %H:%M:%S")}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    return 0


def stage_golden() -> int:
    p, dt = cli("golden", "run", "--seed-missing", "--out", str(OUT / "golden.json"))
    (LOGS / "golden_stdout.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    print(p.stdout + p.stderr)
    g = jload(OUT / "golden.json")
    if g is not None:
        g["wall_s"] = dt
        g["exit_code"] = p.returncode
        jdump(g, OUT / "golden.json")
    print(f"golden run: exit {p.returncode} in {dt:.1f} s")
    return p.returncode


def stage_cli() -> int:
    work = ROOT / "build" / "T5" / "cli"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    proj, db = work / "lox_rp1.rocketstudio", work / "runs.sqlite"

    def values() -> dict | None:
        d = jload(proj)
        r = (d or {}).get("results", {}).get("thermo")
        return r and r.get("values")

    def outcome(p) -> dict:
        try:
            return json.loads(p.stdout)["outcomes"][-1]
        except Exception:  # noqa: BLE001
            return {}

    canon = lambda v: json.dumps(v, sort_keys=True)  # noqa: E731
    shutil.copy(P2, proj)
    a, ta = cli("solve", "thermo", str(proj), "--store", str(db), "--json")
    va = values()
    doc_a = jload(proj)
    shutil.copy(P2, proj)
    b, tb = cli("solve", "thermo", str(proj), "--store", str(db), "--json")
    vb = values()
    c, tc = cli("solve", "thermo", str(proj), "--store", str(db), "--no-cache", "--force", "--json")
    vc = values()
    st, _ = cli("status", str(proj), "--json")
    rl, _ = cli("runs", "list", "--store", str(db), "--json")
    oa = outcome(a)
    rr, _ = cli("runs", "rerun", str(oa.get("run_id") or 0), "--store", str(db), "--json")
    shutil.copy(proj, OUT / "cli_project.rocketstudio")
    res = (doc_a or {}).get("results", {}).get("thermo", {})
    cred = (res.get("credibility") or [{}])[0]
    out = {
        "first_exit": a.returncode, "second_exit": b.returncode, "no_cache_exit": c.returncode,
        "first_s": ta, "second_s": tb, "no_cache_s": tc,
        "first_cache_hit": oa.get("cache_hit"), "second_cache_hit": outcome(b).get("cache_hit"),
        "no_cache_hit": outcome(c).get("cache_hit"),
        "values_identical": va is not None and vb is not None and canon(va) == canon(vb),
        "no_cache_identical": va is not None and vc is not None and canon(va) == canon(vc),
        "badge": cred.get("badge"), "validation_case": cred.get("validation_case"),
        "out_of_range": cred.get("out_of_range"),
        "status": json.loads(st.stdout or "{}") if st.returncode == 0 else st.stdout,
        "runs_listed": len(json.loads(rl.stdout or "[]")) if rl.returncode == 0 else None,
        "rerun": json.loads(rr.stdout or "{}") if rr.returncode in (0, 1) else rr.stdout + rr.stderr,
        "headline": {k: (va or {}).get(k) for k in ("Tc_K", "cstar_m_s", "Isp_vac_s", "Isp_amb_s", "eps", "source")},
        "provenance": res.get("provenance"),
        "stderr": [x.stderr[-2000:] for x in (a, b, c) if x.returncode != 0],
    }
    jdump(out, OUT / "cli.json")
    print(json.dumps({k: out[k] for k in ("first_exit", "second_exit", "first_cache_hit", "second_cache_hit",
                                          "values_identical", "no_cache_identical", "badge", "first_s",
                                          "second_s", "headline")}, indent=1))
    ok = (a.returncode == 0 and b.returncode == 0 and out["second_cache_hit"] is True
          and out["values_identical"] and out["no_cache_identical"])
    return 0 if ok else 1


def stage_report() -> int:
    env, g, c = jload(OUT / "env.json"), jload(OUT / "golden.json"), jload(OUT / "cli.json")
    for name, obj in (("env.json", env), ("golden.json", g), ("cli.json", c)):
        if obj is not None:
            jdump(obj, OUT / name)                       # redacted copies (verify_T0 C4)
    cases = json.loads((ENGINE / "tests" / "data" / "unit_parser_cases.json").read_text(encoding="utf-8"))["cases"]
    per_case = []
    for e in (g or {}).get("cases", []):
        ref, gold = e.get("reference") or {}, e.get("golden") or {}
        per_case.append({"id": e["id"], "kind": e["kind"], "ran": e["ran"], "error": e.get("error"),
                         "reference": ref.get("status"), "compared": ref.get("compared"),
                         "worst_ratio": ref.get("worst_ratio"), "reference_summary": ref.get("summary"),
                         "golden": gold.get("status"), "golden_points": gold.get("points"),
                         "golden_values": gold.get("values"), "golden_max_rel": gold.get("max_rel"),
                         "seconds": e.get("seconds")})
    m = {
        "task": "T5", "date": time.strftime("%Y-%m-%d"), "code_hash": code_hash(), "env": env,
        "unit_parser_cases": {"exact": sum("expect" in x for x in cases), "errors": sum("error" in x for x in cases)},
        "projects": len(list((ENGINE / "tests" / "data" / "projects").glob("*.rocketstudio"))),
        "golden": {"summary": (g or {}).get("summary"), "pass": (g or {}).get("pass"), "wall_s": (g or {}).get("wall_s"),
                   "cases": per_case},
        "cli": c,
        "thresholds": {"min_unit_cases": 30, "min_projects": 5, "golden_rtol": 1e-9,
                       "thermo_reference": "per case.yaml (PLAN 8.3, frozen at G1)"},
    }
    jdump(m, OUT / "metrics.json")
    lines = ["# T5 generated tables (tools/run_T5.py report)", "",
             "| Case | Kind | Reference | Worst error/tol | Golden | Points | Max drift | s |",
             "|---|---|---|---|---|---|---|---|"]
    for r in per_case:
        if not r["ran"]:
            lines.append(f"| {r['id']} | {r['kind']} | not run{(': ' + r['error']) if r['error'] else ''} | | | | | |")
            continue
        wr = "" if r["worst_ratio"] is None else f"{r['worst_ratio']:.3f}"
        md = "" if r["golden_max_rel"] is None else f"{r['golden_max_rel']:.2e}"
        lines.append(f"| {r['id']} | {r['kind']} | {r['reference']} | {wr} | {r['golden']} | "
                     f"{r['golden_points'] or ''} | {md} | {r['seconds']:.1f} |")
    if c:
        lines += ["", "| CLI run | exit | cache hit | s |", "|---|---|---|---|",
                  f"| 1st solve thermo | {c['first_exit']} | {c['first_cache_hit']} | {c['first_s']:.2f} |",
                  f"| 2nd solve thermo | {c['second_exit']} | {c['second_cache_hit']} | {c['second_s']:.2f} |",
                  f"| --no-cache --force | {c['no_cache_exit']} | {c['no_cache_hit']} | {c['no_cache_s']:.2f} |",
                  "", f"Values identical (hit vs computed): {c['values_identical']}; recomputed identical: "
                      f"{c['no_cache_identical']}; badge {c['badge']} ({c['validation_case']})"]
    (OUT / "summary_tables.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    leaks = [f.relative_to(ROOT).as_posix() for f in OUT.rglob("*.json")
             if _app_name() in f.read_text(encoding="utf-8", errors="replace")]
    if leaks:
        print("APP_NAME literal in result files (verify_T0 C4):", leaks)
        return 1
    return 0


STAGES = {"env": stage_env, "golden": stage_golden, "cli": stage_cli, "report": stage_report}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in STAGES:
        print(f"usage: python tools/run_T5.py {{{'|'.join(STAGES)}}}")
        sys.exit(2)
    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    sys.exit(STAGES[sys.argv[1]]())
