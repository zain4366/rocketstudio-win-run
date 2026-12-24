"""run_T6: UI foundation measurements (T6). Called by tools/run_T6.ps1, one stage at a time.

Stages (Python side)
  env      versions: Python, Node, Playwright, WebView2 runtime, GPU adapters -> results/T6/env.json
           (merges results/T6/logs/env_ps.json written by run_T6.ps1)
  report   results/T6/metrics.json + summary.md from results/T6/ui/e2e.json,
           results/T6/bench/bench.json, the offline capture and the contrast check; applies the
           pre-registered chart rule (tools/t6/chart_rule.py) and writes ADR-008's measured section
           (Status Accepted only for a WebView2 run on the Intel UHD 620 where the rule chose)
  hash     print the code hash (verify_T6 H1)

Usage: python tools/run_T6.py <stage>
"""

from __future__ import annotations

import hashlib
import json
import platform
import re
import sys
import time
from pathlib import Path

from measured_on import github_run

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T6"
LOGS = OUT / "logs"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "t6"))

HASH_GLOBS = ["app/ui/shell/**/*", "engine/rocketstudio/api/*.py", "app/src-tauri/src/*.rs",
              "app/sidecar/*", "tools/t6/*", "tools/run_T6.py", "tools/run_T6.ps1",
              "tools/contrast_check.py", "tools/packaging/probe_imports.py", "tools/offline_check.ps1",
              "shared/offline_exceptions.json"]


def code_hash() -> str:
    """Hash of everything T6's measured numbers depend on (verify_T6 H1). POSIX path order, LF.
    Test files under tools/t6 are left out (changing a test does not change a measurement)."""
    files = sorted({f for p in HASH_GLOBS for f in ROOT.glob(p)
                    if f.is_file() and "__pycache__" not in f.parts and not f.name.startswith("test_")},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def app_name() -> str:
    return json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]


def redact_results() -> list[str]:
    """The product name stays out of result files (verify_T0 C4); returns the files changed."""
    name, changed = app_name(), []
    for p in OUT.rglob("*.json"):
        t = p.read_text(encoding="utf-8", errors="replace")
        if name in t:
            p.write_text(t.replace(name, "<APP_NAME>"), encoding="utf-8")
            changed.append(p.relative_to(ROOT).as_posix())
    return changed


def stage_env() -> int:
    ps = {}
    try:
        ps = json.loads((LOGS / "env_ps.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        pass
    mods = {}
    for m in ("pydantic", "cea", "rocketpy", "numpy", "pytest"):
        try:
            mod = __import__(m)
            mods[m] = getattr(mod, "__version__", "?")
        except Exception as exc:  # noqa: BLE001
            mods[m] = f"not importable: {type(exc).__name__}"
    env = {"date": time.strftime("%Y-%m-%dT%H:%M:%S"), "python": sys.version.split()[0], "platform": platform.platform(),
           "packages": mods, "github_machine" if github_run() else "laptop": ps, "code_hash": code_hash()}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1)[:2000])
    return 0


def _fmt(x, nd=1):
    return "—" if not isinstance(x, (int, float)) else f"{x:.{nd}f}"


def update_adr(bench: dict | None, dec: dict | None) -> str:
    """ADR-008: measured section always; Status Accepted + choices only for a WebView2 run on the
    Intel UHD 620 where the pre-registered rule chose a line-plot library."""
    adr = next(iter(sorted((ROOT / "docs" / "adr").glob("ADR-008-*.md"))), None)
    if adr is None:
        return "ADR-008 missing"
    t = adr.read_text(encoding="utf-8")
    if not bench or not dec:
        sec = "Not measured yet. Laptop: `tools\\run_T6.ps1 -Stage all`."
        status = None
    else:
        renderer = str(bench.get("gpu_renderer", ""))
        valid = bench.get("source") == "webview2" and "uhd" in renderer.lower()
        rows = ["| Library | Version | Bundle (bytes) | Runs | Pan/zoom fps (worst) | Linked hover fps (worst) | Eligible | Error |",
                "|---|---|---|---|---|---|---|---|"]
        for r in dec["line"]["rows"]:
            rows.append(f"| {r['lib']} | {r['version']} | {r['bundle_bytes']} | {r['runs']} | {_fmt(r['panzoom_fps_worst'])} | "
                        f"{_fmt(r['hover_fps_worst'])} | {'yes' if r['eligible'] else 'no'} | {r['error'] or ''} |")
        frows = ["| Library | Capable (histogram, heat map, contour) | Median total render (ms) | Runs | Notes |", "|---|---|---|---|---|"]
        for r in dec["field"]["rows"]:
            frows.append(f"| {r['lib']} | {'yes' if r['capable'] else 'no'} | {_fmt(r['median_total_ms'], 0)} | {r['runs']} | {r['notes'] or ''} |")
        sec = "\n".join([
            f"Measured {bench.get('date', '?')} in {bench.get('source')} on `{renderer}`, viewport {bench.get('viewport')}, "
            f"device pixel ratio {bench.get('dpr')}; {bench.get('plots')} linked plots x {bench.get('points')} points, {bench.get('runs')} runs.",
            "", "Line plots (rule: worst-of-3 pan/zoom and linked hover >= 30 fps; smallest bundle wins):", "", *rows, "",
            f"Chosen: **{dec['line']['chosen']}**.", "", "Field plots (rule: built-in histogram + heat map + contour; fastest median, within 20 % the smaller bundle):",
            "", *frows, "", f"Chosen: **{dec['field']['chosen']}**.",
            "" if valid else "\nNot valid for the decision: the run must be WebView2 on the Intel UHD 620; Status stays Proposed."])
        status = valid and dec["line"]["chosen"] and dec["field"]["chosen"]
    t = re.sub(r"<!-- measured:start -->.*?<!-- measured:end -->", lambda m: f"<!-- measured:start -->\n{sec}\n<!-- measured:end -->", t, flags=re.S)
    if status:
        t = re.sub(r"^Status:.*$", f"Status: Accepted (pre-registered rule applied by tools/run_T6.py report to the WebView2 benchmark, "
                   f"{time.strftime('%Y-%m-%d')})", t, count=1, flags=re.M)
        t = re.sub(r"^Line plots:.*$", f"Line plots: {dec['line']['chosen']}", t, count=1, flags=re.M)
        t = re.sub(r"^Field plots:.*$", f"Field plots: {dec['field']['chosen']}", t, count=1, flags=re.M)
    adr.write_text(t, encoding="utf-8")
    return "accepted" if status else "measured section only"


def stage_report() -> int:
    import chart_rule
    import contrast_check
    import verify_T6 as v
    leaks = redact_results()
    e2e, bench = jload(OUT / "ui" / "e2e.json"), jload(OUT / "bench" / "bench.json")
    off = None
    try:
        off = json.loads((LOGS / "offline" / "offline_check_app.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        pass
    con = contrast_check.check(contrast_check.parse_tokens((ROOT / "app/ui/shell/css/tokens.css").read_text(encoding="utf-8")))
    dec = chart_rule.decide(bench) if bench else None
    adr_state = update_adr(bench, dec)
    m: dict = {"task": "T6", "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "code_hash": code_hash(),
               "redacted_files": leaks, "adr_008": adr_state}
    m["contrast"] = {"pairs_gated": con["pairs_gated"], "lowest_text": con["lowest_text"], "lowest_line": con["lowest_line"],
                     "fails": len(con["fails"]), "threshold_text": 4.5, "threshold_line": 3.0}
    if e2e:
        ps = e2e.get("page_switch") or {}
        smp = sorted(x for x in ps.get("samples_ms", []) if isinstance(x, (int, float)))
        m["e2e"] = {"source": e2e.get("source"), "screenshots": len(e2e.get("screenshots", [])),
                    "console_errors_total": e2e.get("console_errors_total"),
                    "keyboard": {k: (len(x) if isinstance(x, list) else x) for k, x in (e2e.get("keyboard") or {}).items() if k != "steps"},
                    "keyboard_tasks": [[t["name"], t["ok"]] for t in (e2e.get("keyboard") or {}).get("steps", [])],
                    "page_switch_ms": {"n": len(smp), "max": smp[-1] if smp else None, "median": smp[len(smp) // 2] if smp else None,
                                       "threshold": 150.0},
                    "jobs": e2e.get("jobs"), "stale": e2e.get("stale"), "requests": {k: (len(x) if isinstance(x, list) else x) for k, x in (e2e.get("requests") or {}).items()},
                    "coverage_missing": e2e.get("coverage_missing")}
    if off:
        m["offline_capture"] = {k: off.get(k) for k in ("date", "network", "app_events_loopback", "app_events_non_loopback",
                                                       "app_dns_queries_non_local", "app_events_excepted", "app_dns_excepted",
                                                       "app_events_not_excepted", "app_dns_not_excepted", "exceptions_applied",
                                                       "packets_non_loopback", "tour_exit")}
    if dec:
        m["chart_decision"] = dec
        m["bench_env"] = {k: bench.get(k) for k in ("source", "gpu_renderer", "viewport", "dpr", "date", "user_agent")}
    env = jload(OUT / "env.json")
    if env:
        m["env"] = {k: env.get(k) for k in ("python", "packages", "laptop", "github_machine") if k in env}
    # check table (the cheap checks; J1/T1 run pytest in verify_T6, H1 compares this hash)
    rows = []
    for label, fn in (("A1 contrast", v.a1), ("S1 screenshots", lambda: v.s1(e2e)), ("K1 keyboard", lambda: v.k1(e2e)),
                      ("O1 offline", lambda: v.o1(e2e, off, jload(LOGS / "offline" / "tour_report.json"))), ("P1 page switch", lambda: v.p1(e2e)), ("C1 chart library", lambda: v.c1(bench)),
                      ("X1 stale", lambda: v.x1(e2e)), ("V1 vendored files", v.v1), ("B1 branding", v.b1), ("U1 coverage", lambda: v.u1(e2e))):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"crashed: {exc}"
        rows.append((label, ok, msg))
    m["checks_at_report"] = {r[0]: {"pass": bool(r[1]), "detail": r[2]} for r in rows}
    jdump(m, OUT / "metrics.json")
    lines = ["# T6 UI foundation: results", "", f"Generated {m['date']} by `tools/run_T6.py report` · code hash `{m['code_hash'][:12]}`", "",
             "| Check | Result | Measured |", "|---|---|---|"]
    lines += [f"| {lab} | {'PASS' if ok else 'FAIL'} | {str(msg).replace('|', '/')} |" for lab, ok, msg in rows]
    lines += ["| J1 job routes, T1 API tests, H1 | see `logs/verify_T6.txt` | pytest with CEA runs in verify_T6 |", "",
              f"ADR-008: {adr_state}.", "", "Screenshots for approval: `results/T6/ui/gallery_<theme>_<w>x<h>.png` (full page) and `page_*.png`."]
    if e2e and e2e.get("keyboard", {}).get("steps"):
        lines += ["", "## Keyboard tasks", "", "| Task | Result |", "|---|---|"]
        lines += [f"| {t['name']} | {'ok' if t['ok'] else 'FAIL'} |" for t in e2e["keyboard"]["steps"]]
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for lab, ok, msg in rows:
        print(f"[{'PASS' if ok else 'FAIL'}] {lab}: {msg}")
    print(f"ADR-008: {adr_state}; metrics.json written ({m['code_hash'][:12]})")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    stage = sys.argv[1]
    if stage == "hash":
        print(code_hash())
        return 0
    if stage == "env":
        return stage_env()
    if stage == "report":
        return stage_report()
    print(f"unknown stage {stage}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
