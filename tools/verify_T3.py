"""verify_T3: flight baseline checks (PLAN 11.0 rule 4; thresholds PLAN 8.7, proposed).

Run with the engine venv's Python (tools/verify_T3.ps1 does this). Reads the measurements
written by tools/run_T3.py into results/T3/ and runs the flight unit tests.

Checks
  F1  rocketpy pinned exactly in engine/requirements.txt, installed version equal to the pin,
      every package RocketPy requires (Requires-Dist) pinned exactly too, ADR-006 names the pin
  F2  flight unit tests: 0 failed, 0 skipped, with ROCKET_REQUIRE_ROCKETPY=1
  F3  analytic cases V-FLT-10 (vacuum vertical constant-thrust burn) and V-FLT-11 (drag-free
      coast), both engines: burnout altitude and speed, apogee altitude and time <= 0.1 %
  F4  wrapper fidelity (PLAN 8.7 "our pipeline vs RocketPy's own notebook for the same rocket"):
      V-FLT-01..03, our case files through our adapter vs the notebook's own code re-run with the
      pinned RocketPy: apogee, max speed, apogee time <= 0.5 %
  F5  same three flights vs the numbers RocketPy published (stored notebook outputs at the
      pinned tag): apogee, max speed, apogee time <= 0.5 %
  F6  measured flights: Bella Lui apogee error vs measured <= 2 % (PLAN 8.7 target);
      NDRT 2020 and Valetudo errors measured and reported
  F7  own 3-DOF vs RocketPy apogee <= 5 % for every rocket of the 10-rocket set; the set has
      10 rockets including subsonic (max Mach < 0.8), supersonic (> 1.2), short burn (<= 2 s)
      and long burn (>= 6 s) cases
  F8  own 3-DOF run time <= 100 ms per flight (median of repeats, worst rocket of the set)
  F9  RocketPy timing: one flight; 100 flights serial and with process pools of 2/4/6/8,
      pool results identical to serial; 1,000-flight extrapolation and scaling plot written
  F10 offline: no outbound connection attempted by RocketPy (in-process socket guard over every
      RocketPy flight of the run, 0 attempts) and the pktmon capture summary is present
  F11 results are current: metrics.json code hash equals the hash of the code and cases now

Prints one line per check and "verify_T3: PASS" only if all pass. A check that fails for a
physical reason stays FAIL; results/T3/failure_reports.md explains it and proposes a
measured threshold for G1 (thresholds are never loosened silently).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T3"
sys.path.insert(0, str(ROOT / "tools"))

ANALYTIC = 0.001          # 0.1 %   (T3 prompt item 4)
WRAPPER = 0.005           # 0.5 %   (PLAN 8.7 wrapper fidelity)
MEASURED_TARGET = 0.02    # 2 %     (PLAN 8.7 Bella Lui target)
SET_TOL = 0.05            # 5 %     (PLAN 8.7 own 3-DOF vs RocketPy)
FAST_MS = 100.0           # ms      (T3 prompt item 3)
POOLS = (2, 4, 6, 8)
N_FLIGHTS = 100
VALIDATION = ("V-FLT-01", "V-FLT-02", "V-FLT-03")
WRAP_QUANTITIES = ("apogee_agl_m", "max_speed_m_s", "apogee_time_s")
ANALYTIC_QUANTITIES = {"V-FLT-10": ("burnout_altitude_m", "burnout_speed_m_s"),
                       "V-FLT-11": ("apogee_altitude_m", "apogee_time_s")}


def load(name):
    p = OUT / name
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def fr_refs(check_id: str) -> str:
    p = OUT / "failure_reports.md"
    if not p.is_file():
        return ""
    ids = sorted(set(re.findall(r"### (FR-T3-\d+)[^\n]*\b" + re.escape(check_id) + r"\b",
                                p.read_text(encoding="utf-8"))))
    return f" [failure report: {', '.join(ids)}]" if ids else ""


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _pins() -> dict:
    pins = {}
    for ln in (ROOT / "engine/requirements.txt").read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._\-]*)(\[[^\]]*\])?==([0-9][^\s;#]*)", s)
        if m:
            pins.setdefault(_norm(m.group(1)), []).append(m.group(3))
    return pins


def f1(env):
    pins = _pins()
    rp = pins.get("rocketpy", [])
    if len(rp) != 1:
        return False, "engine/requirements.txt must contain exactly one 'rocketpy==<version>' line"
    pin = rp[0]
    if env is None:
        return False, "results/T3/env.json missing (run tools\\run_T3.ps1 -Stage env)"
    if env.get("rocketpy_version") != pin:
        return False, f"installed rocketpy {env.get('rocketpy_version')} != pin {pin}"
    reqs = env.get("rocketpy_requires") or []
    if not reqs:
        return False, "env.json has no rocketpy_requires list"
    unpinned = [r for r in reqs if _norm(r) not in pins]
    if unpinned:
        return False, "RocketPy requirements not pinned in engine/requirements.txt: " + ", ".join(unpinned)
    adr = ROOT / "docs/adr/ADR-006-rocketpy-pin.md"
    if not adr.is_file():
        return False, "docs/adr/ADR-006-rocketpy-pin.md missing"
    text = adr.read_text(encoding="utf-8")
    if f"rocketpy=={pin}" not in text or "RQ7" not in text:
        return False, f"ADR-006 must state 'rocketpy=={pin}' and record the RQ7 conventions"
    return True, f"rocketpy=={pin} installed; {len(reqs)} requirements pinned; ADR-006 records the pin"


def f2():
    import importlib.util
    if importlib.util.find_spec("rocketpy") is None:
        return False, "rocketpy not importable in this Python (run verify_T3.ps1, which uses D:\\rocket\\venv)"
    env = dict(os.environ, ROCKET_REQUIRE_ROCKETPY="1")
    tests = sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_flight_*.py"))
    if not tests:
        return False, "no engine/tests/unit/test_flight_*.py files"
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", *tests],
                       capture_output=True, text=True, env=env, cwd=str(ROOT))
    log = OUT / "logs"
    log.mkdir(parents=True, exist_ok=True)
    (log / "pytest.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["no output"])[-1]
    failed = re.search(r"(\d+) failed", tail)
    skipped = re.search(r"(\d+) skipped", tail)
    ok = p.returncode == 0 and not failed and not skipped
    return ok, f"pytest: {tail} (log results/T3/logs/pytest.txt)"


def f3(m):
    rows = (m or {}).get("analytic") or []
    need = {(cid, eng, q) for cid, qs in ANALYTIC_QUANTITIES.items()
            for eng in ("rocketpy", "fast3dof") for q in qs}
    have = {(r["id"], r["engine"], r["quantity"]) for r in rows}
    missing = sorted(need - have)
    if missing:
        return False, f"{len(missing)} of {len(need)} analytic values missing, e.g. {missing[0]}"
    bad = [f"{r['id']} {r['engine']} {r['quantity']}: {100 * r['rel_err']:.4f} %"
           for r in rows if (r["id"], r["engine"], r["quantity"]) in need and not abs(r["rel_err"]) <= ANALYTIC]
    worst = max(abs(r["rel_err"]) for r in rows if (r["id"], r["engine"], r["quantity"]) in need)
    if bad:
        return False, "over 0.1 %: " + "; ".join(bad)
    return True, f"{len(need)} values, worst {100 * worst:.5f} % <= 0.1 %"


def _wrap(m, ref_key, err_key, label):
    rows = (m or {}).get("wrapper") or []
    need = {(c, q) for c in VALIDATION for q in WRAP_QUANTITIES}
    have = {(r["id"], r["quantity"]): r for r in rows}
    missing = sorted(k for k in need if k not in have or have[k].get(ref_key) is None)
    if missing:
        return False, f"{len(missing)} of {len(need)} {label} values missing, e.g. {missing[0]}"
    bad, worst = [], 0.0
    for k in sorted(need):
        e = have[k][err_key]
        worst = max(worst, abs(e))
        if not abs(e) <= WRAPPER:
            bad.append(f"{k[0]} {k[1]}: ours {have[k]['ours']:.3f} vs {have[k][ref_key]:.3f} ({100 * e:+.3f} %)")
    if bad:
        return False, f"over 0.5 % vs {label}: " + "; ".join(bad)
    return True, f"3 flights x 3 quantities vs {label}, worst {100 * worst:.4f} % <= 0.5 %"


def f4(m):
    return _wrap(m, "notebook_rerun", "rel_vs_rerun", "notebook re-run")


def f5(m):
    return _wrap(m, "published", "rel_vs_published", "published outputs")


def f6(m):
    rows = (m or {}).get("measured") or []
    by = {r["id"]: r for r in rows if r["quantity"] == "apogee_agl_m"}
    missing = [c for c in VALIDATION if c not in by]
    if missing:
        return False, "measured apogee comparison missing for " + ", ".join(missing)
    bl = by["V-FLT-01"]
    ok = abs(bl["rel_err"]) <= MEASURED_TARGET
    rest = "; ".join(f"{r['name']} {100 * r['rel_err']:+.2f} %" for c, r in sorted(by.items()) if c != "V-FLT-01")
    return ok, (f"Bella Lui ours {bl['ours']:.2f} m vs measured {bl['measured']:.2f} m "
                f"({100 * bl['rel_err']:+.2f} %, target 2 %); reported: {rest}")


def f7(m):
    rows = (m or {}).get("set") or []
    if len(rows) != 10:
        return False, f"{len(rows)} of 10 rockets in the comparison set"
    comp = {
        "subsonic (Mach < 0.8)": any(r["max_mach"] < 0.8 for r in rows),
        "supersonic (Mach > 1.2)": any(r["max_mach"] > 1.2 for r in rows),
        "short burn (<= 2 s)": any(r["burn_time_s"] <= 2.0 for r in rows),
        "long burn (>= 6 s)": any(r["burn_time_s"] >= 6.0 for r in rows),
    }
    lacking = [k for k, v in comp.items() if not v]
    bad = [f"{r['name']} {100 * r['rel_err']:+.2f} %" for r in rows if not abs(r["rel_err"]) <= SET_TOL]
    worst = max(rows, key=lambda r: abs(r["rel_err"]))
    msgs = []
    if lacking:
        msgs.append("set lacks: " + ", ".join(lacking))
    if bad:
        msgs.append("over 5 %: " + "; ".join(bad))
    if msgs:
        return False, "; ".join(msgs)
    return True, f"10 rockets, worst {worst['name']} {100 * worst['rel_err']:+.2f} % <= 5 %"


def f8(m):
    rows = (m or {}).get("set") or []
    if len(rows) != 10 or any(r.get("t3dof_ms") is None for r in rows):
        return False, "3-DOF timing missing for the 10-rocket set"
    worst = max(rows, key=lambda r: r["t3dof_ms"])
    med = sorted(r["t3dof_ms"] for r in rows)[len(rows) // 2]
    ok = worst["t3dof_ms"] <= FAST_MS
    return ok, f"worst {worst['name']} {worst['t3dof_ms']:.1f} ms, median {med:.1f} ms vs {FAST_MS:.0f} ms"


def f9(m):
    t = (m or {}).get("timing")
    if not t:
        return False, "RocketPy timing not measured"
    msgs, ok = [], True
    if t.get("n_flights") != N_FLIGHTS or not t.get("one_flight_s") or not t.get("serial_s"):
        return False, "timing incomplete (one flight, 100 serial)"
    pools = t.get("pools") or {}
    for n in POOLS:
        p = pools.get(str(n))
        if not p:
            ok = False
            msgs.append(f"pool {n} missing")
        elif not p.get("identical"):
            ok = False
            msgs.append(f"pool {n} results differ from serial")
    if not t.get("extrapolated_1000_s"):
        ok = False
        msgs.append("1,000-flight extrapolation missing")
    figs = [OUT / "figures" / f"rocketpy_scaling.{ext}" for ext in ("png", "svg")]
    if not all(f.is_file() for f in figs):
        ok = False
        msgs.append("scaling plot (figures/rocketpy_scaling.png/.svg) missing")
    if ok:
        best = min(pools.values(), key=lambda p: p["s"])
        msgs.append(f"1 flight {t['one_flight_s']:.2f} s; 100 serial {t['serial_s']:.1f} s; "
                    f"best pool {best['workers']} workers {best['s']:.1f} s (x{best['speedup']:.2f}); identical")
    return ok, "; ".join(msgs)


def f10(m):
    o = (m or {}).get("offline")
    if not o:
        return False, "offline evidence missing"
    if not o.get("guard_flights"):
        return False, "socket guard covered no RocketPy flights"
    if o.get("guard_attempts") != 0:
        return False, f"{o.get('guard_attempts')} outbound connection attempts: {o.get('guard_examples')}"
    pk = OUT / "logs" / "offline" / "offline_check_app.json"
    if not pk.is_file():
        return False, (f"socket guard: 0 attempts over {o['guard_flights']} flights; "
                       "pktmon summary results/T3/logs/offline/offline_check_app.json missing")
    return True, f"socket guard: 0 attempts over {o['guard_flights']} RocketPy flights; pktmon capture recorded"


def f11(m):
    if not m:
        return False, "results/T3/metrics.json missing (run tools\\run_T3.ps1)"
    from run_T3 import code_hash
    now = code_hash()
    if m.get("code_hash") != now:
        return False, "metrics.json is stale: code, cases or data changed since the last run"
    return True, f"metrics match current code ({now[:12]})"


def main() -> int:
    m, env = load("metrics.json"), load("env.json")
    checks = [
        ("F1 rocketpy and its requirements pinned", lambda: f1(env)),
        ("F2 flight unit tests (real RocketPy)", f2),
        ("F3 analytic cases, both engines", lambda: f3(m)),
        ("F4 wrapper fidelity vs notebook re-run (PLAN 8.7)", lambda: f4(m)),
        ("F5 wrapper vs published RocketPy numbers", lambda: f5(m)),
        ("F6 measured flights (PLAN 8.7)", lambda: f6(m)),
        ("F7 own 3-DOF vs RocketPy, 10 rockets (PLAN 8.7)", lambda: f7(m)),
        ("F8 own 3-DOF run time", lambda: f8(m)),
        ("F9 RocketPy timing and process pools", lambda: f9(m)),
        ("F10 RocketPy offline", lambda: f10(m)),
        ("F11 results current", lambda: f11(m)),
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
    print(f"verify_T3: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
