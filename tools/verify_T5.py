"""verify_T5: core foundation checks (PLAN 11.0 rule 4; T5 "Checks first").

Run with the engine venv's Python (tools/verify_T5.ps1 does this). Runs the engine unit tests
once (JUnit XML), maps the T5 test files to the checks below, and reads what tools/run_T5.py
measured on the laptop (results/T5/).

Checks
  U1  unit-expression parser (UI_SPEC 11 check 3, SH-13): >= 30 cases with exact SI values in
      engine/tests/data/unit_parser_cases.json, every case passes (exact: the parsed float equals
      the correctly rounded exact value from NIST SP 811 definitions), bad inputs give their codes
  U2  conversion table (SET-01): every SET-01 quantity has SI and Imperial display units, every
      unit has a source, SI -> unit -> SI round trip within 2 ulp, per-quantity overrides
  F1  motor class (PLAN 8.2): every class A..O at its upper limit (inclusive) and just above it,
      fractional classes below A, doubling above O, designation "J 412" and label with impulse
  F2  formatting (UX-NF1, PLAN 8.2): significant figures per quantity equal the PLAN 8.2 table,
      formatted examples, scientific notation switch (|x| < 1e-3 or > 1e6), mm:ss for flights
  P1  project file (SH-03, SH-12, PLAN 8.12): 5 hand-written canonical projects: open -> save
      byte-identical to the file and save -> open -> save byte-identical; canonical layout;
      numbers round-trip exactly; bad files refused with codes; atomic save
  S1  stale propagation (UI_SPEC 11 check 6, engine side; SH-04, SH-06): changing the solid motor's
      throat marks solid, flight, Monte Carlo and structures Stale and nothing else; solving
      again clears it; reverting the edit restores Solved; states survive save -> open
  K1  run store and cache (EXP-01, EXP-03): the second identical solve is a cache hit that returns
      byte-identical values; full inputs, versions and results stored; re-run reproduces;
      a different engine version misses the cache
  J1  job system: job id, ordered progress events, cancel of running and queued jobs, error dict
  R1  credibility (HLP-07 data, PLAN 8.13): VERIFIED / ESTIMATE / OUTSIDE VALIDATED RANGE logic;
      data/credibility/methods.json regenerates exactly from results/T1/metrics.json
  C1  CLI and module registry (API-01): `python -m rocketstudio` commands, thermo module through
      the pipeline (fake CEA), golden-harness logic (discovery, comparison, planted drift)
  T1  engine unit tests: 0 failed, 0 skipped with ROCKET_REQUIRE_CEA=1 and ROCKET_REQUIRE_ROCKETPY=1
  G1  golden harness (QA-01), run live here so verify_all runs it before every merge: every case
      with a runner, at least the 15 V-THERMO cases, through `python -m rocketstudio golden run`,
      each within its frozen reference tolerance (PLAN 8.3, as written in the case files; KNSB
      frozen refused with its code); needs NASA CEA (laptop)
  G2  golden drift (QA-01): every case that ran has a golden file and reproduces every stored value
      within 1e-9 relative (PLAN 8.3 "frozen app vs development venv" identity tolerance, used as
      the regression tolerance); the 9 goldens taken from T1's laptop measurements
      (V-THERMO-10..15, 20, 21, 30) are among those compared
  K2  cache with real CEA, laptop: `python -m rocketstudio solve thermo` twice in fresh
      processes: second run a cache hit with identical values; `--no-cache` recomputation equal
  D1  dependencies (verify_T0 C2/C3 rule for new packages): every third-party package T5 imports
      (pydantic) is pinned in engine/requirements.txt and has a docs/licences.md row; on the
      laptop the installed version equals the pin (results/T5/env.json)
  H1  results current: results/T5/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T5: PASS" only if all pass.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T5"
LOGS = OUT / "logs"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

MIN_UNIT_CASES = 30            # UI_SPEC 11 check 3
MIN_PROJECTS = 5               # T5 prompt
GOLDEN_RTOL = 1e-9             # PLAN 8.3 identity tolerance, used for QA-01 drift
THERMO_CASES = 15              # V-THERMO-01..06, 10..15, 20, 21, 30
T1_SEEDED = ("V-THERMO-10", "V-THERMO-11", "V-THERMO-12", "V-THERMO-13", "V-THERMO-14",
             "V-THERMO-15", "V-THERMO-20", "V-THERMO-21", "V-THERMO-30")


def load(name):
    p = OUT / name
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


# ----------------------------------------------------------------------------- pytest

_JUNIT: dict | None = None


def junit() -> dict:
    """Run the engine unit tests once; return {file: [(name, outcome)]} and the summary line."""
    global _JUNIT
    if _JUNIT is not None:
        return _JUNIT
    LOGS.mkdir(parents=True, exist_ok=True)
    xml = LOGS / "pytest_T5.xml"
    env = dict(os.environ, ROCKET_REQUIRE_CEA="1", ROCKET_REQUIRE_ROCKETPY="1", PYTHONIOENCODING="utf-8")
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
                        f"--junitxml={xml}", str(ROOT / "engine" / "tests" / "unit")],
                       cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    (LOGS / "pytest.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    cases: dict[str, list[tuple[str, str]]] = {}
    if xml.is_file():
        for tc in ET.parse(xml).getroot().iter("testcase"):
            f = tc.get("classname", "").split(".")[-1]
            outcome = "passed"
            for child in tc:
                if child.tag in ("failure", "error"):
                    outcome = "failed"
                elif child.tag == "skipped":
                    outcome = "skipped"
            cases.setdefault(f, []).append((tc.get("name", ""), outcome))
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    _JUNIT = {"cases": cases, "tail": tail, "code": p.returncode}
    return _JUNIT


def from_tests(files: tuple[str, ...], prefix: str = "", min_passed: int = 1) -> tuple[bool, str]:
    j = junit()
    sel = [(n, o) for f in files for n, o in j["cases"].get(f, []) if n.startswith(prefix)]
    if not sel:
        return False, f"no tests found in {', '.join(files)} (prefix {prefix!r})"
    bad = [f"{n}: {o}" for n, o in sel if o != "passed"]
    npass = sum(o == "passed" for _, o in sel)
    ok = not bad and npass >= min_passed
    msg = f"{npass}/{len(sel)} tests passed"
    if bad:
        msg += "; " + "; ".join(bad[:6]) + (" ..." if len(bad) > 6 else "")
    return ok, msg


# ----------------------------------------------------------------------------- checks

def u1():
    cases = json.loads((ROOT / "engine/tests/data/unit_parser_cases.json").read_text(encoding="utf-8"))["cases"]
    n_exact = sum("expect" in c for c in cases)
    n_err = sum("error" in c for c in cases)
    ok, msg = from_tests(("test_units_parser",), "test_SH_13_", min_passed=len(cases) + 1)
    ok = ok and n_exact >= MIN_UNIT_CASES
    return ok, f"{n_exact} exact-value cases + {n_err} error cases (need >= {MIN_UNIT_CASES} exact); {msg}"


def u2():
    return from_tests(("test_units_parser",), "test_SET_01_", min_passed=4)


def f1():
    return from_tests(("test_units_format",), "test_PLAN_8_2_", min_passed=5)


def f2():
    return from_tests(("test_units_format",), "test_UX_NF1_", min_passed=20)


def p1():
    n = len(list((ROOT / "engine/tests/data/projects").glob("*.rocketstudio")))
    ok, msg = from_tests(("test_core_project_file",), "", min_passed=2 * MIN_PROJECTS + 5)
    j = junit()["cases"].get("test_core_project_file", [])
    ident = sum(o == "passed" for nm, o in j if nm.startswith("test_SH_03_open_save_byte_identical"))
    ok = ok and n >= MIN_PROJECTS and ident >= MIN_PROJECTS
    return ok, f"{ident}/{n} projects byte-identical (need >= {MIN_PROJECTS}); {msg}"


def s1():
    return from_tests(("test_core_stale",), "", min_passed=4)


def k1():
    return from_tests(("test_core_store",), "", min_passed=4)


def j1():
    return from_tests(("test_core_jobs",), "", min_passed=5)


def r1():
    ok, msg = from_tests(("test_core_credibility",), "", min_passed=6)
    p = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "make_credibility.py"), "--check"],
                       cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    gen = p.returncode == 0
    last = (p.stdout.strip().splitlines() or [p.stderr.strip()[-200:]])[-1]
    return ok and gen, f"{msg}; methods.json regenerates: {'yes' if gen else 'NO'} ({last})"


def c1():
    return from_tests(("test_cli", "test_propellants_module", "test_golden_harness"), "", min_passed=10)


def t1():
    j = junit()
    flat = [o for v in j["cases"].values() for _, o in v]
    nf, ns = flat.count("failed"), flat.count("skipped")
    ok = bool(flat) and nf == 0 and ns == 0 and j["code"] == 0
    return ok, f"{len(flat)} tests: {flat.count('passed')} passed, {nf} failed, {ns} skipped ({j['tail']}; log results/T5/logs/pytest.txt)"


_GOLD: dict | None = None


def live_golden() -> dict:
    """QA-01 in verify_all: run the golden harness now, through the CLI (no seeding)."""
    global _GOLD
    if _GOLD is not None:
        return _GOLD
    LOGS.mkdir(parents=True, exist_ok=True)
    out = LOGS / "golden_verify.json"
    if out.is_file():
        out.unlink()
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"), PYTHONIOENCODING="utf-8")
    p = subprocess.run([sys.executable, "-m", "rocketstudio", "golden", "run", "--out", str(out), "--json"],
                       cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (LOGS / "golden_verify.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    _GOLD = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {"cases": [], "error": p.stderr[-500:]}
    _GOLD["exit_code"] = p.returncode
    return _GOLD


def g1(m):
    g = live_golden()
    if not g.get("cases"):
        return False, f"golden run produced no report (exit {g.get('exit_code')}): {g.get('error', '')}"
    th = [c for c in g["cases"] if c["id"].startswith("V-THERMO-")]
    ran = [c for c in g["cases"] if c.get("ran")]
    ran_th = [c for c in th if c.get("ran")]
    bad = [f"{c['id']}: {c['reference']['summary']}" for c in ran if c["reference"]["status"] != "pass"]
    errs = [f"{c['id']}: {c['error']}" for c in g["cases"] if c.get("error")]
    ok = len(ran_th) >= THERMO_CASES and not bad and not errs and g.get("via_cli") is True
    worst = max((c["reference"].get("worst_ratio") or 0.0 for c in ran), default=0.0)
    norun = [c["id"] for c in g["cases"] if not c.get("runner")]
    msg = (f"{len(ran_th)}/{THERMO_CASES} V-THERMO cases ran via `python -m rocketstudio golden run`; "
           f"{len(ran) - len(bad)}/{len(ran)} cases within their reference tolerance, worst error/tolerance "
           f"{worst:.3f}; no runner yet: {len(norun)} (flight cases: verify_T3 until T15)")
    if bad or errs:
        msg += "; " + "; ".join((bad + errs)[:6])
    return ok, msg


def g2(m):
    g = live_golden()
    ran = [c for c in g.get("cases", []) if c.get("ran")]
    if not ran:
        return False, "no case ran"
    not_pass = [f"{c['id']}: golden {c['golden']['status']}"
                + (f" ({c['golden'].get('n_failures')} failures, e.g. {c['golden']['failures'][0]})"
                   if c["golden"].get("failures") else "") for c in ran if c["golden"]["status"] != "pass"]
    by = {c["id"]: c for c in ran}
    t1_missing = [i for i in T1_SEEDED if i not in by or "T1" not in str(by[i]["golden"].get("seeded_from"))]
    npts = sum(c["golden"].get("points", 0) for c in ran)
    nval = sum(c["golden"].get("values", 0) for c in ran)
    mx = max((c["golden"].get("max_rel") or 0.0 for c in ran), default=0.0)
    run_rep = load("golden.json")
    seeded = (run_rep or {}).get("summary", {}).get("seeded")
    ok = not not_pass and not t1_missing
    msg = (f"{len(ran)} cases, {npts} points, {nval} values compared with stored goldens; max rel drift "
           f"{mx:.3g} vs {GOLDEN_RTOL:g}; T1-measured goldens compared: {len(T1_SEEDED) - len(t1_missing)}/"
           f"{len(T1_SEEDED)}; seeded by run_T5: {', '.join(seeded) if seeded else 'none recorded'}")
    if t1_missing:
        msg += "; T1 goldens not compared: " + ", ".join(t1_missing)
    if not_pass:
        msg += "; " + "; ".join(not_pass[:5])
    return ok, msg


def k2(m):
    c = load("cli.json")
    if c is None:
        return False, "results/T5/cli.json missing (laptop)"
    ok = (c.get("first_exit") == 0 and c.get("second_exit") == 0 and c.get("second_cache_hit") is True
          and c.get("first_cache_hit") is False and c.get("values_identical") is True
          and c.get("no_cache_identical") is True and c.get("badge") is not None)
    return ok, (f"run 1 hit={c.get('first_cache_hit')} ({c.get('first_s', 0):.2f} s), run 2 hit="
                f"{c.get('second_cache_hit')} ({c.get('second_s', 0):.2f} s), values identical="
                f"{c.get('values_identical')}, --no-cache identical={c.get('no_cache_identical')}, "
                f"badge {c.get('badge')}")


T5_IMPORTS = ("pydantic",)     # third-party packages imported by units/, core/, io/, cli/, propellants/


def d1():
    req = (ROOT / "engine/requirements.txt").read_text(encoding="utf-8").lower()
    lic = (ROOT / "docs/licences.md").read_text(encoding="utf-8").lower()
    env = load("env.json")
    msgs, ok = [], True
    for pkg in T5_IMPORTS:
        pin = next((ln.split("==", 1)[1].strip() for ln in req.splitlines()
                    if ln.strip().startswith(pkg + "==")), None)
        row = f"| {pkg} |" in lic
        inst = ((env or {}).get("versions") or {}).get(pkg)
        good = pin is not None and row and inst == pin
        ok &= good
        msgs.append(f"{pkg} pin {pin}, licence row {'yes' if row else 'NO'}, installed "
                    f"{inst if env else 'unknown (laptop env.json missing)'}")
    # T5 code must not import anything else from outside the standard library and the engine
    import ast
    std = set(sys.stdlib_module_names) | {"rocketstudio"}
    extra = set()
    for sub in ("units", "core", "io", "cli", "propellants"):
        for f in (ROOT / "engine/rocketstudio" / sub).glob("*.py"):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module]
                for n in names:
                    top = n.split(".")[0]
                    if top not in std and top not in T5_IMPORTS:
                        extra.add(f"{f.name}: {n}")
    if extra:
        ok = False
        msgs.append("unexpected imports: " + ", ".join(sorted(extra)))
    return ok, "; ".join(msgs)


def h1(m):
    if m is None:
        return False, "results/T5/metrics.json missing"
    from run_T5 import code_hash
    now = code_hash()
    return m.get("code_hash") == now, f"hash {str(m.get('code_hash'))[:12]} vs code {now[:12]}"


def main() -> int:
    m = load("metrics.json")
    checks = [
        ("U1 unit parser cases (UI_SPEC 11.3)", u1),
        ("U2 conversion table (SET-01)", u2),
        ("F1 motor class (PLAN 8.2)", f1),
        ("F2 formatting (UX-NF1)", f2),
        ("P1 project file byte-identical (PLAN 8.12)", p1),
        ("S1 stale propagation (UI_SPEC 11.6)", s1),
        ("K1 run store + cache (EXP-01/03)", k1),
        ("J1 job system", j1),
        ("R1 credibility (PLAN 8.13)", r1),
        ("C1 CLI + registry + harness logic", c1),
        ("T1 unit tests (CEA + RocketPy required)", t1),
        ("G1 golden harness vs references", lambda: g1(m)),
        ("G2 golden drift (QA-01)", lambda: g2(m)),
        ("K2 cache with real CEA via CLI", lambda: k2(m)),
        ("D1 dependencies pinned + licensed", d1),
        ("H1 results current", lambda: h1(m)),
    ]
    ok_all = True
    for label, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= ok
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T5: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
