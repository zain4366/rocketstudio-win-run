"""verify_T1: thermochemistry checks (PLAN 11.0 rule 4; thresholds PLAN 8.3, proposed).

Run with the engine venv's Python (tools/verify_T1.ps1 does this). Reads the measurements
written by tools/run_T1.py into results/T1/ and runs the unit tests.

Checks
  V1  cea pinned exactly in engine/requirements.txt; installed version and source tag match
  V2  unit tests: 0 failed, 0 skipped, with ROCKET_REQUIRE_CEA=1 (real CEA must be present)
  V3  wrapper vs NASA CEA RP-1311 outputs, V-THERMO-01..06: every value within 0.05 %
  V4  CEA vs independent Cantera, V-THERMO-10..15, every pair x model x point:
      Tc <= 0.5 %, M <= 0.5 %, gamma <= 1 %, c* <= 0.5 %, Isp_vac <= 1 %   (PLAN 8.3)
  V5  published tables V-THERMO-20..21 within 1.5 %, with verified values and page (PLAN 8.3)
  V6  custom KNO3 vs CEA database KNO3(a), V-THERMO-30, within 1e-4 (RQ3)
  V7  median solve time <= 50 ms per point (PLAN 8.3)
  V8  400-point sweep timed serially and with a 4-process pool; pool results identical
  V9  every ingredient has a source; unresolved ones are refused by the loader
  V10 results are current: metrics.json code hash equals the hash of the code and cases now

Prints one line per check and "verify_T1: PASS" only if all pass. A check that fails for a
physical reason stays FAIL; the failure report in results/T1/failure_reports.md explains it
and proposes a measured threshold for G1 (thresholds are never loosened silently).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T1"
sys.path.insert(0, str(ROOT / "tools"))

PLAN = {"Tc_K": 0.005, "M_kg_mol": 0.005, "gamma_s": 0.01, "cstar_m_s": 0.005, "Isp_vac_s": 0.01}
PUBLISHED = 0.015
WRAPPER = 5.0e-4
CUSTOM = 1.0e-4
SOLVE_MS = 50.0


def load(name):
    p = OUT / name
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def fr_refs(check_id: str) -> str:
    p = OUT / "failure_reports.md"
    if not p.is_file():
        return ""
    ids = sorted(set(re.findall(r"### (FR-T1-\d+)[^\n]*\b" + re.escape(check_id) + r"\b",
                                p.read_text(encoding="utf-8"))))
    return f" [failure report: {', '.join(ids)}]" if ids else ""


def v1(m, env):
    req = (ROOT / "engine/requirements.txt").read_text(encoding="utf-8")
    pins = re.findall(r"^cea==([0-9][^\s#;]*)\s*$", req, flags=re.M)
    if len(pins) != 1:
        return False, "engine/requirements.txt must contain exactly one 'cea==<version>' line"
    pin = pins[0]
    if env is None:
        return False, "results/T1/env.json missing (run -Stage env)"
    if env.get("cea_version") != pin:
        return False, f"installed cea {env.get('cea_version')} != pin {pin}"
    tag = (m or {}).get("source_tag", "")
    if not tag.startswith(f"NASA CEA {pin}"):
        return False, f"source tag {tag!r} does not start with 'NASA CEA {pin}'"
    return True, f"cea=={pin} installed; results tagged '{tag}'"


def v2():
    import importlib.util
    if importlib.util.find_spec("cea") is None:
        return False, "cea not importable in this Python (run verify_T1.ps1, which uses D:\\rocket\\venv)"
    env = dict(os.environ, ROCKET_REQUIRE_CEA="1")
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", str(ROOT / "engine/tests/unit")],
                       capture_output=True, text=True, env=env, cwd=str(ROOT))
    log = OUT / "logs"
    log.mkdir(parents=True, exist_ok=True)
    (log / "pytest.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["no output"])[-1]
    failed = re.search(r"(\d+) failed", tail)
    skipped = re.search(r"(\d+) skipped", tail)
    ok = p.returncode == 0 and not failed and not skipped
    return ok, f"pytest: {tail} (log results/T1/logs/pytest.txt)"


def v3(m):
    cs = (m or {}).get("wrapper_rp1311") or []
    if len(cs) != 6:
        return False, f"{len(cs)} of 6 RP-1311 cases measured"
    bad = [f"{c['id']} ({c['failed']} over, max {c['max_rel']:.2e}, errors {len(c['errors'])})"
           for c in cs if not c["pass"]]
    worst = max(c["max_rel"] or 0 for c in cs)
    if bad:
        return False, "over 0.05 %: " + "; ".join(bad)
    return True, f"6 cases, {sum(c['compared'] for c in cs)} values, max rel error {worst:.2e} <= {WRAPPER:.0e}"


def v4(m):
    rows = (m or {}).get("cantera_error_table") or []
    if not rows:
        return False, "no Cantera comparison (run -Stage cantera in the dev venv, then -Stage report)"
    pairs = {r["pair"] for r in rows}
    if len(pairs) != 6:
        return False, f"{len(pairs)} of 6 propellant pairs compared"
    bad = []
    for r in rows:
        if r["tol"] > PLAN[r["quantity"]] + 1e-15:
            bad.append(f"{r['pair']} {r['label']}: case tolerance {r['tol']} looser than PLAN 8.3")
        elif r.get("scope"):
            if not r["pass"]:
                bad.append(f"{r['pair']} {r['model']} {r['label']}: expected refusal, got {r['scope']}")
        elif not r["pass"]:
            what = f"max {100 * r['max_rel']:.3f} % > {100 * r['tol']:.1f} %" if r["max_rel"] is not None \
                else "no result"
            if r["missing"]:
                what += f", {len(r['missing'])} points missing"
            bad.append(f"{r['pair']} {r['model']} {r['label']}: {what}")
    n = sum(r["n"] for r in rows if r["quantity"] == "Tc_K")
    scoped = sorted({f"{r['pair']} {r['model']}" for r in rows if r.get("scope")})
    if bad:
        return False, f"{len(bad)} of {len(rows)} rows fail: " + "; ".join(bad[:12]) + \
            (" ..." if len(bad) > 12 else "")
    extra = f"; refused as specified (FR-T1-02 A): {', '.join(scoped)}" if scoped else ""
    return True, f"{n} points within PLAN 8.3 across 6 pairs and 2 models{extra}"


def v5(m):
    pubs = (m or {}).get("published") or []
    if len(pubs) != 2:
        return False, f"{len(pubs)} of 2 published cases measured"
    msgs, ok = [], True
    for p in pubs:
        case = json.loads((ROOT / "validation/cases" / p["id"] / "case.yaml").read_text(encoding="utf-8"))
        cit = case["citation"]
        if case["tolerance"] > PUBLISHED + 1e-15:
            ok = False
            msgs.append(f"{p['id']}: case tolerance looser than PLAN 8.3")
        elif not cit.get("verified") or not cit.get("page"):
            ok = False
            msgs.append(f"{p['id']} {p['pair']}: pending transcription")
        elif p["status"] != "pass":
            ok = False
            msgs.append(f"{p['id']} {p['pair']}: max {100 * p['max_rel']:.2f} % > {100 * PUBLISHED:.1f} %")
        else:
            msgs.append(f"{p['id']} {p['pair']} ({p['citation']}, {len(p['rows'])} rows): "
                        f"max {100 * p['max_rel']:.2f} % <= {100 * PUBLISHED:.1f} %")
    return ok, "; ".join(msgs)


def v6(m):
    cs = (m or {}).get("custom_vs_database") or []
    if len(cs) < 2:
        return False, "V-THERMO-30 not measured"
    worst = max(c["max_rel"] for c in cs)
    return worst <= CUSTOM, f"max rel difference {worst:.2e} vs {CUSTOM:.0e}"


def v7(m):
    t = (m or {}).get("timing")
    if not t:
        return False, "timing not measured"
    med = t["per_point_ms"]["median"]
    return med <= SOLVE_MS, f"median {med:.2f} ms/point (p95 {t['per_point_ms']['p95']:.2f}) vs {SOLVE_MS:.0f} ms"


def v8(m):
    t = (m or {}).get("timing")
    if not t:
        return False, "timing not measured"
    ok = t["points"] == 400 and t.get("pool4") and t["pool4"]["identical_results"]
    return bool(ok), (f"400 points: serial {t['serial_s']:.2f} s, 4 processes {t['pool4']['sweep_s']:.2f} s "
                      f"(x{t['pool4']['speedup_vs_serial']:.2f}), identical {t['pool4']['identical_results']}")


def v9():
    sys.path.insert(0, str(ROOT / "engine"))
    from rocketstudio.thermo import ingredients
    lib = ingredients.library()
    bad = [k for k, r in lib.items() if not str(r.get("source", "")).strip()]
    unresolved = [k for k, r in lib.items() if r.get("status") == "unresolved"]
    for k in unresolved:
        try:
            ingredients.custom_from_record(lib[k])
            bad.append(f"{k} (unresolved but loads)")
        except ingredients.IngredientError:
            pass
    if bad:
        return False, "problems: " + ", ".join(bad)
    return True, f"{len(lib)} ingredients with sources; unresolved and refused: {unresolved or 'none'}"


def v10(m):
    if not m:
        return False, "results/T1/metrics.json missing (run tools\\run_T1.ps1)"
    from run_T1 import code_hash
    now = code_hash()
    if m.get("code_hash") != now:
        return False, "metrics.json is stale: code, cases or data changed since the last run"
    return True, f"metrics match current code ({now[:12]})"


def main() -> int:
    m, env = load("metrics.json"), load("env.json")
    checks = [
        ("V1 cea pinned and tagged", lambda: v1(m, env)),
        ("V2 unit tests (real CEA)", v2),
        ("V3 wrapper vs RP-1311 outputs", lambda: v3(m)),
        ("V4 CEA vs Cantera (PLAN 8.3)", lambda: v4(m)),
        ("V5 published tables (PLAN 8.3)", lambda: v5(m)),
        ("V6 custom vs database KNO3", lambda: v6(m)),
        ("V7 solve time per point", lambda: v7(m)),
        ("V8 400-point sweep timing", lambda: v8(m)),
        ("V9 ingredient sources", v9),
        ("V10 results current", lambda: v10(m)),
    ]
    all_ok = True
    for label, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"{type(exc).__name__}: {exc}"
        all_ok &= ok
        cid = label.split()[0]
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}{'' if ok else fr_refs(cid)}")
    print(f"verify_T1: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
