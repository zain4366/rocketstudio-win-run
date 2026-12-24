"""verify_T6: UI foundation checks (PLAN 11.0 rule 4; T6 "Checks first"; UI_SPEC 11; PLAN 8.11).

Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Run with the engine venv's Python (tools/verify_T6.ps1). Reads what tools/run_T6.py measured on
the laptop (results/T6/), and runs the live checks (contrast, pins, branding, API tests) itself.
Measurements from the cloud workspace (headless Chrome against the development sidecar) are
recorded with source "chrome-cloud" and never count: S1, K1, O1, P1, C1, J1 (UI part), X1 and U1
need source "webview2" (the installed app, Playwright over CDP on the laptop).

Checks
  A1  contrast (UI_SPEC 11.1, UX-A1, UI-07): tools/contrast_check.py over app/ui/shell/css/tokens.css,
      4 themes x 5 accents: every text pair >= 4.5:1, every line/border pair >= 3:1 (pairs and the
      two WCAG exemptions are listed in that script)
  S1  gallery screenshots (UI_SPEC 11.2, UX-S8): for each theme (dark, light, hc-dark, hc-light)
      at 1280x720, 1536x864 and 1920x1080 a PNG in results/T6/ui/ whose width equals the viewport;
      in that render every component UX-C1..C19 is present and visible, 0 console/page errors,
      no horizontal overflow, the sidebar is 64 px below 1440 px width and 240 px at or above it,
      and KPI numbers keep their font size at every width (rows wrap instead)
  K1  keyboard walkthrough of the gallery (UI_SPEC 11.5 applied to the gallery; UX-P5, UX-A2):
      Tab reaches every focusable control of the gallery; every focused control shows a focus
      indicator >= 2 px; 0 tab-order violations against the visual order; every scripted
      keyboard task passes (>= 15 tasks); no mouse input was used
  O1  offline (UI_SPEC 11.8, ADR-003): (a) 0 requests to any origin other than the sidecar's while
      every page and the gallery are used; (b) ETW capture with Wi-Fi on during the T6 tour:
      0 app network events off the machine, 0 app DNS queries, loopback control seen; the tour is
      the app as shipped (no remote-debugging port) driving itself through >= 20 pages for
      >= 100 s with 0 external resources (results/T6/logs/offline/tour_report.json)
  P1  page switch (UX-PF1, PLAN 8.11): 3 rounds over every page in Full mode, every switch
      (navigation to the second animation frame after the new page is shown) < 150 ms
  C1  chart library (A8, RQ10, ADR-008): benchmark in WebView2 on the Intel UHD 620, 4 linked
      plots x 10,000 points, 3 runs per library; the line-plot library chosen by the
      pre-registered rule (tools/t6/chart_rule.py) reaches >= 30 fps pan/zoom and >= 30 fps linked
      hover (worst run); ADR-008 is Accepted and names the rule's choices; the plot component
      (UX-C10) is built on the chosen line-plot library
  J1  job routes (PLAN 9 Sidecar API): API tests (test_api_t6_jobs.py) pass: POST /v1/jobs returns a
      job id, WebSocket events arrive in strictly increasing order queued -> started -> progress*
      -> done, DELETE /v1/jobs/<id> stops a running job (cancelled event, no progress event after
      it), a project solve runs through the thermo worker; and in WebView2 the gallery's demo job
      showed its progress events in order and Cancel stopped it
  X1  stale state, UI side (UI_SPEC 11.6): after changing the solid motor's throat diameter in a
      number input (UX-C1), the sidebar dots of Solid Motor, Flight, Monte Carlo and Structures &
      Recovery read "stale" (class and aria-label), Rocket Designer and Aerodynamics stay solved,
      the results area shows a Stale badge and the primary button reads "Solve again"; Undo
      restores Solved
  V1  vendored files (verify_T0 C2/C3 rule for new packages): every file in
      app/ui/shell/vendor/manifest.json exists with its SHA-256; every package has a licence file
      beside it and a docs/licences.md row with the same version; no UI file loads anything from
      http(s):// (no CDNs)
  B1  branding (UI_SPEC 11.9): "RPL", "Engine Workbench", "OpenRocket", "ShockXRay" do not appear in
      UI files outside the allowlist (About/attribution, ".ork" import-format names)
  U1  coverage (UI_SPEC 11.4): every UX ID T6 implements has at least one passing assertion in the
      WebView2 e2e run
  T1  sidecar API unit tests (test_api_*.py, includes T6's): 0 failed, 0 skipped (ROCKET_REQUIRE_CEA=1)
  H1  results current: results/T6/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T6: PASS" only if all pass.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T6"
UI = ROOT / "app" / "ui" / "shell"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "t6"))

from measured_on import counts  # noqa: E402

THEMES = ("dark", "light", "hc-dark", "hc-light")
SIZES = ((1280, 720), (1536, 864), (1920, 1080))
COLLAPSE_BELOW = 1440          # UX-S8
SIDEBAR_COLLAPSED = 64
SIDEBAR_EXPANDED = 240
COMPONENTS = tuple(f"UX-C{i}" for i in range(1, 20))
FOCUS_MIN_PX = 2.0             # UX-A2
KEYBOARD_TASKS_MIN = 15
PAGE_SWITCH_MS = 150.0         # UX-PF1, PLAN 8.11
PAGE_ROUNDS = 3
FPS_MIN = 30.0                 # UX-PF1
REQUIRED_SOURCE = "webview2"
STALE_EXPECT = {"solid": "stale", "flight": "stale", "mc": "stale", "structures": "stale",
                "design": "solved", "aero": "solved"}
BRANDS = ("RPL", "Engine Workbench", "OpenRocket", "ShockXRay")
# UX IDs built in T6 (T6 prompt: UI_SPEC 2-4 and 6-9)
T6_IDS = (*(f"UX-P{i}" for i in range(1, 7)), *(f"UX-T{i}" for i in range(1, 9)),
          *(f"UX-S{i}" for i in range(1, 10)), *COMPONENTS, *(f"UX-X{i}" for i in range(1, 8)),
          "UX-K1", *(f"UX-A{i}" for i in range(1, 5)))


def load(rel: str):
    p = OUT / rel
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def load_bom(rel: str):
    """offline_check.ps1 (Windows PowerShell 5.1) may write a byte-order mark."""
    p = OUT / rel
    return json.loads(p.read_text(encoding="utf-8-sig")) if p.is_file() else None


def from_laptop(d: dict | None, what: str) -> tuple[bool, str]:
    if not d:
        return False, f"{what} not measured yet (laptop: tools\\run_T6.ps1 -Stage all)"
    if not counts(d, REQUIRED_SOURCE):
        return False, f"{what} measured in {d.get('source')!r}, needs {REQUIRED_SOURCE!r} (the installed app)"
    return True, ""


def rel(p: Path) -> str:
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return p.relative_to(UI.parent).as_posix()


def png_size(p: Path) -> tuple[int, int] | None:
    try:
        with open(p, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


# ----------------------------------------------------------------------------- checks

def a1():
    import contrast_check
    css = UI / "css" / "tokens.css"
    if not css.is_file():
        return False, "app/ui/shell/css/tokens.css missing"
    res = contrast_check.check(contrast_check.parse_tokens(css.read_text(encoding="utf-8")))
    msg = (f"{res['pairs_gated']} pairs; lowest text {contrast_check.describe(res['lowest_text'])} vs 4.5; "
           f"lowest line {contrast_check.describe(res['lowest_line'])} vs 3.0")
    if res["missing"]:
        return False, msg + f"; missing: {', '.join(res['missing'][:5])}"
    if res["fails"]:
        return False, msg + f"; {len(res['fails'])} pairs below threshold"
    return res["pass"], msg


def s1(e2e):
    ok, why = from_laptop(e2e, "gallery screenshots")
    if not ok:
        return False, why
    shots = {(s.get("theme"), s.get("w"), s.get("h")): s for s in e2e.get("screenshots", [])}
    bad = []
    for th in THEMES:
        for w, h in SIZES:
            s = shots.get((th, w, h))
            if not s:
                bad.append(f"{th} {w}x{h}: missing")
                continue
            f = OUT / "ui" / str(s.get("file", ""))
            dim = png_size(f)
            if not dim or dim[0] != w * int(s.get("dpr", 1)):
                bad.append(f"{th} {w}x{h}: PNG {f.name} {dim}")
            vis = s.get("components_visible") or {}
            miss = [c for c in COMPONENTS if not vis.get(c)]
            if miss:
                bad.append(f"{th} {w}x{h}: not visible {','.join(miss)}")
            if s.get("console_errors"):
                bad.append(f"{th} {w}x{h}: {len(s['console_errors'])} console errors")
            if s.get("overflow_x"):
                bad.append(f"{th} {w}x{h}: horizontal overflow")
            want = SIDEBAR_COLLAPSED if w < COLLAPSE_BELOW else SIDEBAR_EXPANDED
            if s.get("sidebar_px") != want:
                bad.append(f"{th} {w}x{h}: sidebar {s.get('sidebar_px')} px vs {want}")
    kpi = {s.get("kpi_font_px") for s in e2e.get("screenshots", [])}
    if len(kpi) != 1 or None in kpi:
        bad.append(f"KPI font sizes differ across widths: {sorted(map(str, kpi))}")
    if bad:
        return False, f"{len(bad)} problems: " + "; ".join(bad[:6])
    return True, f"{len(THEMES) * len(SIZES)} screenshots, C1-C19 visible in all, 0 errors, no overflow, KPI {kpi.pop()} px"


def k1(e2e):
    ok, why = from_laptop(e2e, "keyboard walkthrough")
    if not ok:
        return False, why
    k = e2e.get("keyboard") or {}
    steps = k.get("steps") or []
    failed = [s["name"] for s in steps if not s.get("ok")]
    probs = []
    if k.get("reached", 0) < k.get("focusables", 1) or not k.get("focusables"):
        probs.append(f"reached {k.get('reached')} of {k.get('focusables')} focusables")
    if k.get("no_ring"):
        probs.append(f"{len(k['no_ring'])} without a >= {FOCUS_MIN_PX:g} px focus indicator")
    if k.get("order_violations"):
        probs.append(f"{len(k['order_violations'])} tab-order violations")
    if len(steps) < KEYBOARD_TASKS_MIN:
        probs.append(f"{len(steps)} keyboard tasks vs >= {KEYBOARD_TASKS_MIN}")
    if failed:
        probs.append("failed: " + ", ".join(failed[:6]))
    if k.get("mouse_used") is not False:
        probs.append("mouse use not excluded")
    if probs:
        return False, "; ".join(probs)
    return True, (f"{k['reached']}/{k['focusables']} focusables, rings >= 2 px, 0 order violations, "
                  f"{len(steps)} tasks passed, no mouse")


TOUR_MIN_PAGES = 20
TOUR_MIN_S = 100.0


def o1(e2e, off, tour=None):
    ok, why = from_laptop(e2e, "in-page request log")
    if not ok:
        return False, why
    rq = e2e.get("requests") or {}
    probs = []
    if rq.get("external"):
        probs.append(f"{len(rq['external'])} requests off the sidecar origin, e.g. {rq['external'][0]}")
    if not rq.get("total"):
        probs.append("request log empty (positive control)")
    if not rq.get("pages_visited"):
        probs.append("no pages visited")
    if not off:
        probs.append("ETW capture missing (results/T6/logs/offline/offline_check_app.json)")
    else:
        # field names as tools/offline_check.ps1 writes them (same capture as verify_T2 K5b); the
        # capture only proves something with Wi-Fi on (a default route), as in T2
        # named platform exceptions (shared/offline_exceptions.json, ADR-003 amendment 1, FR-T6-01 C)
        # are counted by offline_check.ps1 and reported; everything else must be 0
        ext = off.get("app_events_not_excepted", off.get("app_events_non_loopback", 1))
        dns = off.get("app_dns_not_excepted", off.get("app_dns_queries_non_local", 1))
        if ext != 0 or dns != 0:
            probs.append(f"capture: {ext} external events, {dns} DNS queries outside the named exceptions")
        if not off.get("app_events_loopback"):
            probs.append("capture saw no loopback traffic (positive control)")
        if not (off.get("network") or {}).get("default_routes"):
            probs.append("capture ran without a default route (Wi-Fi must be on)")
    # the capture covers the app as shipped touring itself (tools/t6/tour_T6.ps1, js/tour.js)
    t = (tour or {}).get("tour") or {}
    if not tour:
        probs.append("tour report missing (results/T6/logs/offline/tour_report.json)")
    elif (t.get("pages_visited", 0) < TOUR_MIN_PAGES or (t.get("duration_s") or 0) < TOUR_MIN_S
          or t.get("external")):
        probs.append(f"tour: {t.get('pages_visited')} pages, {t.get('duration_s')} s, external {len(t.get('external') or [])} "
                     f"(need >= {TOUR_MIN_PAGES} pages, >= {TOUR_MIN_S:g} s, 0 external)")
    if probs:
        return False, "; ".join(probs)
    return True, (f"in-page {rq['total']} requests over {rq['pages_visited']} pages, 0 external; capture during a "
                  f"{t['duration_s']:.0f} s self-tour of {t['pages_visited']} pages: 0 events, 0 DNS"
                  + (f" outside the named exceptions ({off.get('app_events_excepted', 0)} events + "
                     f"{off.get('app_dns_excepted', 0)} DNS excepted: "
                     f"{', '.join(x.get('id', '?') for x in off.get('exceptions_applied') or [])})"
                     if (off.get("app_events_excepted") or off.get("app_dns_excepted")) else "")
                  + f", {off['app_events_loopback']} loopback (control), Wi-Fi on")


def p1(e2e):
    ok, why = from_laptop(e2e, "page switch")
    if not ok:
        return False, why
    ps = e2e.get("page_switch") or {}
    samples = [x for x in ps.get("samples_ms", []) if isinstance(x, (int, float))]
    if ps.get("rounds", 0) < PAGE_ROUNDS or not samples or ps.get("pages", 0) < 2:
        return False, f"not enough samples ({len(samples)}, rounds {ps.get('rounds')})"
    mx = max(samples)
    med = sorted(samples)[len(samples) // 2]
    return mx < PAGE_SWITCH_MS, (f"{len(samples)} switches over {ps['pages']} pages: max {mx:.1f} ms, "
                                 f"median {med:.1f} ms vs < {PAGE_SWITCH_MS:g} ms")


def c1(bench):
    import chart_rule
    ok, why = from_laptop(bench, "chart benchmark")
    if not ok:
        return False, why
    gpu = str(bench.get("gpu_renderer", ""))
    probs = []
    if "uhd" not in gpu.lower():
        probs.append(f"renderer {gpu!r} is not the Intel UHD 620")
    dec = chart_rule.decide(bench)
    line = dec["line"]["chosen"]
    row = next((r for r in dec["line"]["rows"] if r["lib"] == line), None)
    if line is None:
        probs.append("no line-plot library meets 30 fps (failure report needed)")
    adr = next(iter(sorted((ROOT / "docs" / "adr").glob("ADR-008-*.md"))), None)
    if adr is None:
        probs.append("ADR-008 missing")
    else:
        t = adr.read_text(encoding="utf-8")
        if not re.search(r"^Status:\s*Accepted", t, re.M):
            probs.append("ADR-008 not Accepted")
        m1 = re.search(r"^Line plots:\s*(\w+)", t, re.M)
        m2 = re.search(r"^Field plots:\s*(\w+)", t, re.M)
        if not m1 or m1.group(1).lower() != str(line).lower():
            probs.append(f"ADR-008 line choice {m1.group(1) if m1 else None} != rule {line}")
        if not m2 or m2.group(1).lower() != str(dec["field"]["chosen"]).lower():
            probs.append(f"ADR-008 field choice {m2.group(1) if m2 else None} != rule {dec['field']['chosen']}")
    plot = UI / "js" / "components" / "plot.js"
    src = plot.read_text(encoding="utf-8") if plot.is_file() else ""
    if line and f"vendor/{line}/" not in src.lower():
        probs.append(f"plot component does not load vendor/{line}/")
    if probs:
        return False, "; ".join(probs)
    return True, (f"{gpu}: {line} {row['panzoom_fps_worst']:.0f} fps pan/zoom, {row['hover_fps_worst']:.0f} fps "
                  f"linked hover (worst of 3) vs >= {FPS_MIN:g}; fields: {dec['field']['chosen']}")


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, ROCKET_REQUIRE_CEA="1", PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8",
                       errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail


def j1(e2e):
    import importlib.util
    if importlib.util.find_spec("cea") is None:
        return False, "cea not importable in this Python (verify_T6.ps1 uses D:\\rocket\\venv)"
    tests = [str(ROOT / "engine/tests/unit/test_api_t6_jobs.py")]
    code, tail = _pytest(tests, "jobs")
    if code != 0 or not _no_skips(tail):
        return False, f"job route tests: {tail}"
    ok, why = from_laptop(e2e, "UI job run")
    if not ok:
        return False, f"API tests {tail}; {why}"
    j = e2e.get("jobs") or {}
    if not (j.get("events_in_order") and j.get("cancel_ok") and j.get("progress_after_cancel") == 0
            and j.get("progress_events", 0) >= 2):
        return False, f"API tests {tail}; UI job: {json.dumps(j)[:200]}"
    return True, (f"API tests {tail}; UI: {j['progress_events']} progress events in order, "
                  f"cancel stopped the job in {j.get('cancel_ms', float('nan')):.0f} ms")


def x1(e2e):
    ok, why = from_laptop(e2e, "stale UI test")
    if not ok:
        return False, why
    st = e2e.get("stale") or {}
    after, undo = st.get("after") or {}, st.get("after_undo") or {}
    probs = [f"{m} {after.get(m)} (want {v})" for m, v in STALE_EXPECT.items() if after.get(m) != v]
    probs += [f"after undo {m} {undo.get(m)}" for m in STALE_EXPECT if undo.get(m) != "solved"]
    if not st.get("aria_ok"):
        probs.append("aria-labels did not name module and state")
    if not st.get("badge_shown"):
        probs.append("no Stale badge in the results area")
    if st.get("primary_text") != "Solve again":
        probs.append(f"primary button {st.get('primary_text')!r}")
    if not st.get("edited_by_input"):
        probs.append("the edit did not go through the number input")
    if probs:
        return False, "; ".join(probs)
    return True, "throat edit -> solid, flight, MC, structures stale; designer, aero solved; badge, Solve again; undo -> solved"


def v1():
    man_p = UI / "vendor" / "manifest.json"
    if not man_p.is_file():
        return False, "app/ui/shell/vendor/manifest.json missing"
    man = json.loads(man_p.read_text(encoding="utf-8"))
    lic = (ROOT / "docs" / "licences.md").read_text(encoding="utf-8")
    probs, nfiles = [], 0
    for pkg in man.get("packages", []):
        name, ver = pkg.get("name"), str(pkg.get("version", ""))
        row = next((ln for ln in lic.splitlines() if ln.startswith("|") and name and
                    ln.split("|")[1].strip().lower().startswith(name.lower())), None)
        if row is None or ver.lstrip("v") not in row:
            probs.append(f"{name} {ver}: no docs/licences.md row with this version")
        if not pkg.get("licence_file") or not (UI / pkg["licence_file"]).is_file():
            probs.append(f"{name}: licence file missing")
        for f in pkg.get("files", []):
            nfiles += 1
            p = UI / f["path"]
            if not p.is_file():
                probs.append(f"{f['path']} missing")
            elif hashlib.sha256(p.read_bytes()).hexdigest() != f.get("sha256"):
                probs.append(f"{f['path']} sha256 differs from the pin")
    ext = []
    for p in UI.rglob("*"):
        if p.suffix.lower() not in (".html", ".js", ".mjs", ".css") or "vendor" in p.relative_to(UI).parts:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"""(?:src|href)\s*=\s*["']https?://|url\(\s*["']?https?://|import[^;]*["']https?://|fetch\(\s*["']https?://""", text):
            ext.append(f"{rel(p)}:{text[:m.start()].count(chr(10)) + 1}")
    if ext:
        probs.append("external URLs loaded: " + ", ".join(ext[:5]))
    if probs:
        return False, "; ".join(probs[:6])
    return True, f"{len(man['packages'])} packages, {nfiles} files match their SHA-256 pins, licences present, 0 external URLs"


ALLOW_BRAND = re.compile(r"\.ork|about|attribution|licen[cs]e", re.I)


def b1():
    hits = []
    for p in UI.rglob("*"):
        if p.suffix.lower() not in (".html", ".js", ".mjs", ".css", ".json") or "vendor" in p.relative_to(UI).parts:
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for b in BRANDS:
                if re.search(rf"\b{re.escape(b)}\b", line) and not ALLOW_BRAND.search(line):
                    hits.append(f"{rel(p)}:{n} {b}")
    return (not hits), ("0 hits" if not hits else f"{len(hits)} hits: " + ", ".join(hits[:5]))


def u1(e2e):
    ok, why = from_laptop(e2e, "coverage")
    if not ok:
        return False, why
    cov = e2e.get("coverage") or {}
    missing = [i for i in T6_IDS if not any(a.get("ok") for a in cov.get(i, []))]
    if missing:
        return False, f"{len(missing)} of {len(T6_IDS)} IDs without a passing assertion: " + ", ".join(missing[:12])
    return True, f"{len(T6_IDS)} UX IDs, each with >= 1 passing e2e assertion"


def t1():
    import importlib.util
    if importlib.util.find_spec("cea") is None:
        return False, "cea not importable in this Python (verify_T6.ps1 uses D:\\rocket\\venv)"
    tests = sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_api_*.py"))
    code, tail = _pytest(tests, "api")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T6 import code_hash
    if not m:
        return False, "results/T6/metrics.json missing (tools\\run_T6.ps1 -Stage all)"
    now = code_hash()
    return m.get("code_hash") == now, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}"
                                        + ("" if m.get("code_hash") == now else
                                           " (stale: re-run tools\\run_T6.ps1 -Stage all)"))


def main() -> int:
    e2e, bench = load("ui/e2e.json"), load("bench/bench.json")
    off, m = load_bom("logs/offline/offline_check_app.json"), load("metrics.json")
    tour = load("logs/offline/tour_report.json")
    checks = [
        ("A1 contrast, 4 themes x 5 accents (UI_SPEC 11.1)", a1),
        ("S1 gallery screenshots (UI_SPEC 11.2)", lambda: s1(e2e)),
        ("K1 keyboard walkthrough of the gallery (UI_SPEC 11.5)", lambda: k1(e2e)),
        ("O1 offline (UI_SPEC 11.8)", lambda: o1(e2e, off, tour)),
        ("P1 page switch < 150 ms (UX-PF1)", lambda: p1(e2e)),
        ("C1 chart library benchmark (A8, ADR-008)", lambda: c1(bench)),
        ("J1 job routes: order + cancel (PLAN 9)", lambda: j1(e2e)),
        ("X1 stale badge after an input change (UI_SPEC 11.6)", lambda: x1(e2e)),
        ("V1 vendored files pinned + licensed", v1),
        ("B1 no third-party branding (UI_SPEC 11.9)", b1),
        ("U1 UX ID coverage (UI_SPEC 11.4)", lambda: u1(e2e)),
        ("T1 sidecar API tests (CEA required)", t1),
        ("H1 results current", lambda: h1(m)),
    ]
    ok_all = True
    for label, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T6: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
