"""verify_T2: packaging spike checks (PLAN 11.0 rule 4; thresholds from the T2 prompt, proposed,
frozen at G1).

Run with the engine venv's Python (tools/verify_T2.ps1 does this). Reads results/T2/metrics.json,
which tools/run_T2.py report builds from the laptop logs, and runs the sidecar API unit tests.

Checks
  K1  time to shell visible <= 2.0 s on every measured launch except the first launch after
      install (that one is reported separately: it includes Windows scanning the new files).
      Measured from the moment the launcher starts the installed exe to the UI's first paint.
  K2  time to each engine ready (thermo = CEA, flight = RocketPy) <= 8.0 s on the same launches
  K3  sidecar onedir folder <= 700 MB (decimal, 1 MB = 1e6 bytes)
  K4  NSIS installer <= 300 MB (decimal)
  K5  offline proof, both parts:
      (a) a launch with no default route (Wi-Fi off) in which both buttons return results
      (b) packet capture with Wi-Fi on (tools/offline_check.ps1): 0 non-loopback network events
          and 0 non-local DNS queries attributed to the app's processes, and the capture saw the
          app's own loopback traffic (positive control: a zero from a blind capture proves nothing)
  K6  CEA in the frozen app equals T1's smoke_lox_rp1 (results/T1/env.json; LOX/RP-1, O/F 2.6,
      7 MPa, eps 20, shifting) to <= 1e-9 relative on every numeric value; same source tag;
      CEA data loaded from the installed app's own folder
  K7  Job Object: the sidecar ran inside the shell's job, and 0 sidecar or worker processes are
      left 3 s after the shell is killed, on every launch
  K8  bundle contents: the installed sidecar holds the cea 3.3.4 files ADR-002 lists
  K9  sidecar API unit tests: 0 failed, 0 skipped (ROCKET_REQUIRE_CEA=1)
  K10 results current: metrics.json code hash equals the hash of the code now

Also printed (no threshold in PLAN; measured only): installed size, RAM after both runs.
Prints one line per check and "verify_T2: PASS" only if all pass.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T2"
sys.path.insert(0, str(ROOT / "tools"))

SHELL_S = 2.0
ENGINE_S = 8.0
SIDECAR_MB = 700.0
INSTALLER_MB = 300.0
CEA_REL = 1.0e-9
ORPHAN_WAIT_S = 3.0
ENGINES = ("thermo", "flight")
MB = 1.0e6

# ADR-002 Consequences: files the onedir sidecar must hold (paths relative to the sidecar's
# _internal folder; the delvewheel copy carries a content hash in its name).
REQUIRED_FILES = [
    r"cea/data/thermo\.lib",
    r"cea/data/trans\.lib",
    r"cea/lib/libcea\.cp312-win_amd64\.pyd",
    r"cea/lib/cea_bindc\.dll",
    r"cea\.libs/cea_bindc-[0-9a-f]+\.dll",
]


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def fr_refs(check_id: str) -> str:
    p = OUT / "failure_reports.md"
    if not p.is_file():
        return ""
    ids = sorted(set(re.findall(r"### (FR-T2-\d+)[^\n]*\b" + re.escape(check_id) + r"\b",
                                p.read_text(encoding="utf-8"))))
    return f" [failure report: {', '.join(ids)}]" if ids else ""


def measured_launches(m):
    """Launches that count for K1/K2: every launch except the first one after install."""
    ls = (m or {}).get("launches") or []
    return [x for x in ls if not x.get("first_after_install")], ls


def k1(m):
    use, all_ = measured_launches(m)
    if len(use) < 3:
        return False, f"{len(use)} measured launches (need >= 3 besides the first after install)"
    vals = [x.get("shell_visible_s") for x in use]
    if any(v is None or not math.isfinite(v) for v in vals):
        return False, "a launch has no shell_visible time"
    worst = max(vals)
    first = [x.get("shell_visible_s") for x in all_ if x.get("first_after_install")]
    extra = f"; first launch after install {first[0]:.2f} s (reported, no threshold)" if first and first[0] else ""
    return worst <= SHELL_S, (f"max {worst:.2f} s over {len(use)} launches "
                              f"(median {sorted(vals)[len(vals) // 2]:.2f} s) vs {SHELL_S:.1f} s{extra}")


def k2(m):
    use, _ = measured_launches(m)
    if len(use) < 3:
        return False, f"{len(use)} measured launches (need >= 3)"
    msgs, ok = [], True
    for e in ENGINES:
        vals = []
        for x in use:
            eng = (x.get("engines") or {}).get(e) or {}
            if eng.get("state") != "ready" or eng.get("ready_s") is None:
                ok = False
                msgs.append(f"{e}: not ready in run {x.get('run')} ({eng.get('state')})")
                break
            vals.append(eng["ready_s"])
        else:
            w = max(vals)
            ok &= w <= ENGINE_S
            msgs.append(f"{e} max {w:.2f} s")
    return ok, "; ".join(msgs) + f" vs {ENGINE_S:.0f} s"


def k3(m):
    s = (m or {}).get("sizes") or {}
    b = s.get("sidecar_dir_bytes")
    if not b:
        return False, "sidecar folder size not measured (run -Stage sidecar, then -Stage report)"
    return b / MB <= SIDECAR_MB, (f"{b / MB:.0f} MB ({b / 2**20:.0f} MiB, {s.get('sidecar_files')} files) "
                                  f"vs {SIDECAR_MB:.0f} MB")


def k4(m):
    s = (m or {}).get("sizes") or {}
    b = s.get("installer_bytes")
    if not b:
        return False, "installer size not measured (run -Stage installer, then -Stage report)"
    return b / MB <= INSTALLER_MB, f"{b / MB:.0f} MB ({s.get('installer_name')}) vs {INSTALLER_MB:.0f} MB"


def k5(m):
    _, all_ = measured_launches(m)
    off = [x for x in all_ if (x.get("network") or {}).get("default_routes") == 0]
    ok_a = any(((x.get("ui_results") or {}).get("thermo") or {}).get("ok")
               and ((x.get("ui_results") or {}).get("flight") or {}).get("ok") for x in off)
    a = (f"(a) {len(off)} launches with no default route, both buttons OK: {'yes' if ok_a else 'no'}"
         if off else "(a) no launch measured with Wi-Fi off (no default route)")
    cap = (m or {}).get("offline_capture")
    if not cap:
        return False, a + "; (b) no capture (run -Stage offline from an elevated PowerShell, Wi-Fi on)"
    if cap.get("network", {}).get("default_routes", 0) == 0:
        b_ok, b = False, "(b) capture ran without a default route; it must run with Wi-Fi on"
    elif not cap.get("app_events_loopback"):
        b_ok, b = False, "(b) capture saw none of the app's loopback traffic, so it cannot attribute"
    else:
        # Named platform exceptions (shared/offline_exceptions.json, ADR-003 amendment 1, FR-T6-01 C)
        # are counted by offline_check.ps1 and reported here; everything else must be 0.
        ext, dns = cap.get("app_events_non_loopback"), cap.get("app_dns_queries_non_local")
        ex_e, ex_d = cap.get("app_events_excepted") or 0, cap.get("app_dns_excepted") or 0
        left_e = cap.get("app_events_not_excepted", ext)
        left_d = cap.get("app_dns_not_excepted", dns)
        b_ok = left_e == 0 and left_d == 0
        exc = (f", named exceptions {ex_e} events + {ex_d} DNS "
               f"({', '.join(x.get('id', '?') for x in cap.get('exceptions_applied') or [])})" if (ex_e or ex_d) else "")
        b = (f"(b) app non-loopback events {left_e}, non-local DNS queries {left_d} vs 0{exc} "
             f"(control: {cap.get('app_events_loopback')} app loopback events; "
             f"whole machine {cap.get('packets_non_loopback')} non-loopback packets, not the app's)")
    return bool(off) and ok_a and b_ok, a + "; " + b


def _rel(a, b):
    if not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        return math.inf
    if not (math.isfinite(a) and math.isfinite(b)):
        return math.inf
    return abs(a - b) / abs(b) if b != 0 else abs(a - b)


def k6(m):
    env = load(ROOT / "results" / "T1" / "env.json")
    if not env or "smoke_lox_rp1" not in env:
        return False, "results/T1/env.json has no smoke_lox_rp1 reference"
    ref = env["smoke_lox_rp1"]
    c = (m or {}).get("cea_reference") or {}
    got = c.get("frozen")
    if not got:
        return False, "no CEA result from the frozen app (run -Stage measure, then -Stage report)"
    keys = [k for k, v in ref.items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    errs = {k: _rel(got.get(k), ref[k]) for k in keys}
    worst_k = max(errs, key=errs.get)
    worst = errs[worst_k]
    same_tag = got.get("source") == ref.get("source")
    in_app = bool(c.get("data_dir_in_install"))
    ok = worst <= CEA_REL and same_tag and in_app
    msg = (f"{len(keys)} values, max rel {worst:.1e} ({worst_k}) vs {CEA_REL:.0e}; "
           f"source {'same' if same_tag else 'DIFFERENT: ' + str(got.get('source'))}; "
           f"data dir {'inside the app' if in_app else 'NOT inside the app: ' + str(c.get('data_dir'))}")
    btn = (m or {}).get("cea_button") or {}
    if btn.get("max_rel") is not None:
        msg += f"; button result (cached solver) max rel {btn['max_rel']:.1e} (reported)"
    return ok, msg


def k7(m):
    _, all_ = measured_launches(m)
    if not all_:
        return False, "no launches measured"
    not_in = [x.get("run") for x in all_ if x.get("in_job") is not True]
    orph = [(x.get("run"), x.get("orphans_after_kill")) for x in all_ if x.get("orphans_after_kill") != 0]
    ok = not not_in and not orph
    msg = f"{len(all_)} launches; sidecar in job: {'all' if not not_in else 'not in runs ' + str(not_in)}; "
    msg += f"orphans {ORPHAN_WAIT_S:.0f} s after kill: {'0 in every run' if not orph else orph}"
    return ok, msg


def k8(m):
    files = ((m or {}).get("bundle_files") or {}).get("installed")
    if not files:
        return False, "installed sidecar file list not recorded (run -Stage installer, then -Stage report)"
    missing = [p for p in REQUIRED_FILES if not any(re.fullmatch(p, f) for f in files)]
    return not missing, (f"all {len(REQUIRED_FILES)} cea files present" if not missing
                         else "missing: " + ", ".join(missing))


def k9():
    import importlib.util
    if importlib.util.find_spec("cea") is None:
        return False, "cea not importable in this Python (verify_T2.ps1 uses D:\\rocket\\venv)"
    env = dict(os.environ, ROCKET_REQUIRE_CEA="1")
    tests = sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_api_*.py"))
    if not tests:
        return False, "no engine/tests/unit/test_api_*.py found"
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", *tests],
                       capture_output=True, text=True, env=env, cwd=str(ROOT))
    log = OUT / "logs"
    log.mkdir(parents=True, exist_ok=True)
    (log / "pytest.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["no output"])[-1]
    failed = re.search(r"(\d+) (failed|error)", tail)
    skipped = re.search(r"(\d+) skipped", tail)
    ok = p.returncode == 0 and not failed and not skipped
    return ok, f"pytest: {tail} (log results/T2/logs/pytest.txt)"


def k10(m):
    if not m:
        return False, "results/T2/metrics.json missing (run tools\\run_T2.ps1 stages, then -Stage report)"
    from run_T2 import code_hash
    now = code_hash()
    if m.get("code_hash") != now:
        return False, "metrics.json is stale: sidecar, shell, UI or packaging changed since the last build"
    return True, f"metrics match current code ({now[:12]})"


def info(m):
    s = (m or {}).get("sizes") or {}
    r = (m or {}).get("ram_after_both_runs") or {}
    parts = []
    if s.get("installed_dir_bytes"):
        parts.append(f"installed size {s['installed_dir_bytes'] / MB:.0f} MB")
    if r:
        parts.append(f"RAM after both runs: shell+sidecar+workers {r.get('app_working_set_bytes', 0) / MB:.0f} MB, "
                     f"with WebView2 {r.get('total_working_set_bytes', 0) / MB:.0f} MB (working set)")
    return "; ".join(parts) or "not measured yet"


def main() -> int:
    m = load(OUT / "metrics.json")
    checks = [
        ("K1 time to shell visible", lambda: k1(m)),
        ("K2 time to each engine ready", lambda: k2(m)),
        ("K3 sidecar folder size", lambda: k3(m)),
        ("K4 installer size", lambda: k4(m)),
        ("K5 offline proof", lambda: k5(m)),
        ("K6 CEA frozen equals T1", lambda: k6(m)),
        ("K7 Job Object kill", lambda: k7(m)),
        ("K8 bundled cea files", lambda: k8(m)),
        ("K9 sidecar API unit tests", k9),
        ("K10 results current", lambda: k10(m)),
    ]
    all_ok = True
    for label, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"{type(exc).__name__}: {exc}"
        all_ok &= bool(ok)
        cid = label.split()[0]
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}{'' if ok else fr_refs(cid)}")
    print(f"[INFO] {info(m)}")
    print(f"verify_T2: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
