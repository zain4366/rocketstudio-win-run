"""verify_T32: version 1.0 (PLAN 11 T32 "Checks first"; PLAN 8.23; ADR-036): the high-contrast themes, the tour, the help, the examples and the release.

Run with the engine venv's Python (tools/verify_T32.ps1). Reads what tools/run_T32.py measured (results/T32/engine.json), the Windows build and its clean install (results/T32/sizes.json, clean.json, capture.json)
and the page run tools/t32/e2e_T32.cjs (results/T32/ui.json); runs the repository checks and the unit tests itself. Results measured in the cloud or on GitHub's own Windows machines count, as for T24 to T31;
the last line names the sources used.

Every threshold was written in the commit "T32: checks", before the code (ADR-036). Never loosened (PLAN 11.0 rule 4). C1 to C9 are the nine checks of UI_SPEC 11, in all four themes.

Checks
  C1  contrast of every colour token in four themes with five accents: text >= 4.5 and lines >= 3, in the high-contrast themes 7 and 4.5; also the colours of drawings, fluids and plots
  C2  the gallery and every tab of every page in four themes and three window sizes: nothing cut off, nothing sticking out of its card, no sideways scrolling; screenshots
  C3  what a user types with a unit: 30 cases and more with their exact SI value, typed into a field of the page too
  C4  every feature of the plan that is built has a test: PLAN 12 without the backlog, UI_SPEC's IDs too
  C5  keyboard only, in each theme: open an example, solve the motor, look at the rocket, fly it, save a PDF
  C6  a changed throat marks Flight, Monte Carlo and Structures as stale, in each theme; solving again clears it
  C7  speed: typing, page switch, 2-D and 3-D view with 200 parts, plots with 10 000 points, a landing scatter with 5 000, playback of a flow (UX-PF1)
  C8  no request to anywhere while every page is used; no packet of the installed app off the machine but the named exceptions
  C9  no other product's name in the interface but in About and in the names of file formats
  H1  high contrast on the pages themselves: every tab in four themes, words and lines as drawn
  H2  the grids stay behind: lines behind words, and the grid of a plot against its curves
  H3  every control has an edge that can be seen, the selected one more than a shade of grey, and the ring of the focused one is wide enough
  H4  Windows' own contrast themes: the app starts in its high-contrast theme, keeps the user's choice, and every control and state can still be told
  L1  panels (UI-08): the decision is written down; the width of the input column and the layout of each page come back after a restart and can be reset, also by keyboard
  G1  first-run tour (SH-11): offered once, never again after "No"; started again from Help and the command palette; ends with Esc and gives the focus back; blocks nothing
  G2  every step of the tour shows its target, beside it and not over it, in four themes and three window sizes
  G3  "Evaluate in 15 minutes": every step can be done and is recognised as done, the numbers it promises are the app's, and reading, doing and waiting fit in 15 minutes
  D1  a guide for every page and every tab, in the app's own words, with links that lead somewhere (HLP-01)
  D2  a methods page for everything that calculates: every method of data/credibility on one of them, every equation drawn and with its source, every page with its validity range (HLP-01)
  D3  F1 on every field of every tab explains that field (UX-HE1)
  D4  glossary: every term of the list
  D5  the search finds the guide of every page
  V1  a tutorial for every example; every step can be done in the app and every number in it is the app's (HLP-03)
  V2  the validation page lists every reference case of validation/cases with our error; nothing left open but the failures the owner accepted (HLP-03)
  E1  ten examples, each solved to its stored golden (SH-09, QA-01)
  N1  no feature number, task number or paragraph of the plan where a user reads
  F1  the small faults that v0.5.0 left for later are gone
  B1  comparison with other apps, updated for v1.0
  B2  version 1.0.0 everywhere, its release notes with every accepted failure
  S1  sizes of the Windows build (PLAN 8.14), no new Python package, the help and the examples are in it
  I1  clean install on Windows: installed without questions, first start, the ten examples solved in the installed app, removed again
  A1  every route in API_FEATURES answered as it should
  Z1  projects from before T32: saved bytes, input hashes and solved values equal the code before T32, bit for bit
  P1  page run: every T32 ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests; no bare "null" on a page
  P2  page switch < PAGE_SWITCH_MS on every tab of every page, first and later visits
  P3  keyboard: every control of every tab reached by Tab
  K1  no network module in the new engine code; the page code names no address
  Q1  PLAN rows frozen at T32; ADR-036; UI_SPEC rows; no product name in results/T32
  U1  T32 unit tests: 0 failed, 0 skipped
  Y1  results current: the code hash in results/T32/metrics.json equals the hash of the code now

Prints one line per check and "verify_T32: PASS" only if all pass.
"""

from __future__ import annotations

import ast
import json
import math
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T32"
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "engine")]

from verify_T28 import _fail, _num, _true, pytest_summary  # noqa: E402

# ---- thresholds (written in "T32: checks", before the code; ADR-036; never loosened, PLAN 11.0 rule 4)
THEMES, HIGH = ("dark", "light", "hc-dark", "hc-light"), ("hc-dark", "hc-light")
WINDOWS = ("1280x720", "1536x864", "1920x1080")
TEXT = {"dark": 4.5, "light": 4.5, "hc-dark": 7.0, "hc-light": 7.0}                     # UX-A1; the high-contrast themes: WCAG 2.2, 1.4.6 (enhanced)
LINE = {"dark": 3.0, "light": 3.0, "hc-dark": 4.5, "hc-light": 4.5}
EXTRA_LINES = ("dom-oxidizer", "dom-fuel", "dom-pressurant", "dom-structure", "dom-recovery", "dom-cg", "dom-cp", "lq-ox", "lq-fuel", "lq-hot", "lq-shaft", "drw-grain-line", "drw-case-line", "drw-axis", "drw-entity", "drw-entity-2", "drw-entity-3")
CONTRAST_SAMPLES_MIN = 40                                                                # words sampled in a theme on one tab or more
GRID_BEHIND_WORDS, PLOT_GRID = 1.5, (1.15, 2.5)                                          # contrast of the lines to their ground
FOCUS_PX = {"dark": 2.0, "light": 2.0, "hc-dark": 3.0, "hc-light": 3.0}
SELECTED = ("sidebar", "tab", "segment", "table_row", "settings_section", "menu_item")
SELECTED_RATIO = 3.0
GALLERY_SHOTS = len(THEMES) * len(WINDOWS)
# C3
TYPED_MIN, TYPED_IN_PAGE_MIN = 30, 10
# C5, C6 (UI_SPEC 11, 5 and 6)
WALK_STEPS = ("open_example", "solve_motor", "design", "flight", "pdf")
STALE = ("flight", "mc", "structures")
# C7 (UX-PF1, PLAN 8.11)
TYPING_MS, PAGE_SWITCH_MS, VIEW_FPS, PLOT_FPS, VIEW_PARTS, PLOT_POINTS, SCATTER_POINTS = 50.0, 150.0, 60.0, 30.0, 200, 10000, 5000
VIEW_WORK_MS = 4.0          # the page's own work for one picture of the 3-D view (PLAN 8.11, frozen at T24)
SOFTWARE_GPU = re.compile(r"swiftshader|basic render|llvmpipe|softpipe|\bwarp\b", re.I)          # names under which the processor draws in place of a graphics unit
LATER_VISITS_MIN = 5
# G2, G3 (SH-11)
TOUR_STEPS, TOUR_WORDS = (5, 9), 45
EVALUATE_MIN_STEPS, EVALUATE_S, WORDS_PER_MINUTE, ACTION_S = 8, 900.0, 180.0, 5.0       # reading speed of a careful reader of technical text; one click or key with finding its place
EVALUATE_PAGES = ("home", "designer", "motor-library", "flight", "structures", "monte-carlo", "reports", "help")
# D1 to D5
GUIDE_WORDS, TAB_WORDS, FIELD_TEXT, FIELDS_MIN = 80, 8, 30, 900
METHODS_PAGES = ("propellants", "solid", "hybrid", "liquid", "nozzle", "flowfield", "test-data", "motor-library", "designer", "aero", "structures", "flight", "logbook", "go-no-go", "monte-carlo", "optimize", "certification")
TERMS = ("c*", "Cf", "Isp", "Kn", "Expansion ratio", "Momentum ratio", "Stability margin", "Regression rate", "Oxidizer flux", "Blowdown", "Self-pressurisation", "Pressure drop", "Film cooling", "NPSH", "Burnback", "Web", "Port", "Inhibited face", "Erosive burning",
         "Neutral, progressive, regressive", "Delta-v", "Mach number", "Angle of attack", "Weathercocking", "Six degrees of freedom", "Atmosphere", "Drogue", "Main parachute", "Drift", "Fin flutter", "Recovery temperature", "Factor of safety", "Standard deviation",
         "Seed", "Confidence interval", "Sobol index", "Tare", "Calibration", "Provenance", "Golden", "Validated range", "Estimate", "CFL number", "Mesh", "Euler equations", "Expansion fan", "Level 1, 2, 3", "Range safety officer", "Thrust curve", "Propellant mass fraction")
TERMS_MIN = 100
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model", "hybrid-n2o-htpb-blowdown", "hybrid-gox-htpb-regulated", "liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class")
TUTORIAL_NUMBERS_MIN = 2                                                                 # numbers of the app that each tutorial names
GOLDEN_REL, GOLDEN_VALUES_MIN = 1e-9, 20                                                 # as verify_T18 E3 (QA-01)
ACCEPTED_FAILURES = ("FR-T15-01", "FR-T17-01", "FR-T19-02", "FR-T20-01")
FAULTS = ("start_a_rocket_first", "us_units_on_checks", "header_counts_checks", "largest_text", "offline_note_version")
# B1
JOBS_MIN, NEW_JOBS = {"L1/L2 flyer": 8, "L3 flyer": 7, "Student team": 9}, ("Multi-stage", "Hybrid", "Liquid", "replay", "Optimise")
VERDICTS = ("faster", "equal", "slower")
VERSION = "1.0.0"
# S1, I1 (PLAN 8.14, 8.11)
SIDECAR_MB, INSTALLER_MB, SHELL_S, PROCESSES_LEFT = 700.0, 300.0, 2.0, 0
API_FEATURES = ("guide_index", "guide_page", "unknown_guide_refused", "fields", "methods_new_pages", "search_finds_guides", "tutorials_ten", "evaluate_steps", "tour_seen_kept", "tour_setting_bad_refused", "validation_page", "examples_ten")
T32_IDS = ("UI-01", "UI-08", "SH-11", "HLP-01", "HLP-03", "SH-09", "UX-HE1", "UX-PF1", "UX-T1", "UX-T5", "UX-A1", "UX-A2")
UI_FEATURES = ("tour_offered", "tour_declined_stays_away", "tour_from_help", "tour_from_palette", "tour_by_keyboard", "tour_escape", "tour_focus_back", "tour_ends_offers_evaluate", "evaluate_opens", "evaluate_step_done_by_itself", "evaluate_goes_on_after_restart",
               "evaluate_finished", "evaluate_close_and_resume", "guide_opens", "guide_from_header", "guide_of_the_page", "guide_links", "guide_search", "f1_field", "f1_no_field", "f1_to_methods", "methods_hybrid", "methods_test_data", "tutorial_opens_example",
               "tutorial_step_goes_to_page", "layout_after_restart", "splitter_keys", "layout_reset", "contrast_theme_first_start", "contrast_theme_choice_kept", "plot_grid_soft", "example_badges")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx", "http.server", "socketserver")
NEW_CODE = ("help/guide.py", "api/t32.py")
NEW_JS = ("guided.js", "evaluate.js", "fieldhelp.js", "pages/help_guide.js")
OTHER_NAMES = ("RPL", "Engine Workbench", "OpenRocket", "ShockXRay")
UNIT_FILES_MIN = 4
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
UI_SOURCES = ("webview2", "chrome-cloud", "chrome-github", "github-windows-webview2")
WINDOWS_SOURCES = ("laptop", "github-windows")
RUN_HINT = "tools/run_T32.py"
PLAN_ROWS = ("High-contrast themes (UI-01)", "Panels (UI-08)", "Tour and evaluation (SH-11)", "Help (HLP-01, UX-HE1)", "Tutorials, validation page, examples (HLP-03, SH-09)", "Release v1.0")
UI_ROWS = ("UI-01", "UI-08", "SH-11", "UX-HE1")


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def need(doc, part: str, name: str = "engine", sources=ENGINE_SOURCES):
    if not doc:
        return None, f"results/T32/{name}.json not measured yet ({RUN_HINT} {name})"
    if doc.get("source") not in sources:
        return None, f"{name}.json measured in {doc.get('source')!r}, not one of {', '.join(sources)}"
    if doc.get("error"):
        return None, f"{name} failed: {str(doc['error'])[:200]}"
    p = doc.get(part)
    if not p:
        return None, f"{name}.json has no '{part}' ({RUN_HINT} {name})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui, part: str = "ids"):
    return need(ui, part, "ui", UI_SOURCES)


def data(rel: str, root: Path = ROOT):
    return json.loads((root / "data" / "help" / rel).read_text(encoding="utf-8"))


def nav_tabs(root: Path = ROOT) -> dict[str, list[str]]:
    """Every page of the sidebar with its tabs, read from nav.js."""
    t = (root / "app" / "ui" / "shell" / "js" / "nav.js").read_text(encoding="utf-8")
    listed = re.findall(r'"([a-z0-9-]+)"', " ".join(re.findall(r"items:\s*\[([^\]]*)\]", t)))
    body = t[t.index("export const PAGES"):t.index("const INFO")]
    out = {}
    for m in re.finditer(r'^  (?:"([a-z0-9-]+)"|([a-z0-9]+)):\s*\{(.*?)\n(?=  (?:"[a-z0-9-]+"|[a-z0-9]+):|  //|\};)', body, re.S | re.M):
        pid, tabs = m.group(1) or m.group(2), re.search(r"tabs:\s*\[(.*?)\]", m.group(3), re.S)
        out[pid] = re.findall(r'"([^"]+)"', tabs.group(1)) if tabs else []
    return {p: out.get(p, []) for p in listed}


def tab_keys(root: Path = ROOT) -> list[str]:
    return [f"{p}/{t}" for p, ts in nav_tabs(root).items() for t in (ts or [""])]


def words(text: str) -> int:
    return len(re.findall(r"[\w'°%*-]+", str(text)))


# ----------------------------------------------------------------------------- UI_SPEC 11, checks 1 to 9

def c1(css: Path | None = None):
    import contrast_check as K
    r = K.check(K.parse_tokens((css or K.CSS).read_text(encoding="utf-8")), text_min=TEXT, line_min=LINE, extra=EXTRA_LINES)
    probs = [f"missing: {', '.join(r['missing'][:6])}"] if r["missing"] else []
    probs += [f"{f['fg']} on {f['bg']} in {f['theme']}/{f['accent']}: {f['ratio']} (>= {f['min']})" for f in r["fails"]]
    if probs:
        return _fail(probs)
    return True, f"{r['pairs_gated']} pairs; lowest text {K.describe(r['lowest_text'])}, lowest line {K.describe(r['lowest_line'])}"


def c2(ui, root: Path = ROOT):
    p, why = need_ui(ui, "tabs")
    if p is None:
        return False, why
    keys, probs, n = tab_keys(root), [], 0
    for th in THEMES:
        for w in WINDOWS:
            got = p.get(f"{th}|{w}") or {}
            missing = [k for k in keys if k not in got]
            if missing:
                probs.append(f"{th} {w}: {len(missing)} tabs not looked at ({', '.join(missing[:3])})")
            for k, r in got.items():
                n += 1
                if r.get("cut") != []:
                    probs.append(f"{th} {w} {k}: {str((r.get('cut') or ['not measured'])[0])[:120]}")
    shots = ui.get("gallery_shots") or []
    if len(set(shots)) < GALLERY_SHOTS:
        probs.append(f"{len(set(shots))} screenshots of the gallery (>= {GALLERY_SHOTS})")
    return _fail(probs) if probs else (True, f"{len(keys)} tabs x {len(THEMES)} themes x {len(WINDOWS)} window sizes: {n} views with nothing cut off, nothing out of its card and no sideways scrolling; {len(set(shots))} screenshots of the gallery")


def c3(eng, ui):
    p, why = need(eng, "typed")
    q, why2 = need_ui(ui, "typed")
    if p is None or q is None:
        return False, why or why2
    probs = [f"{p.get('cases')} cases (>= {TYPED_MIN})"] if not _num(p.get("cases")) >= TYPED_MIN else []
    probs += [f"wrong: {str(p.get('wrong'))[:200]}"] if p.get("wrong") != [] else []
    probs += [f"{q.get('cases')} cases in the page (>= {TYPED_IN_PAGE_MIN})"] if not _num(q.get("cases")) >= TYPED_IN_PAGE_MIN else []
    probs += [f"wrong in the page: {str(q.get('wrong'))[:200]}"] if q.get("wrong") != [] else []
    return _fail(probs) if probs else (True, f"{p['cases']} typed values exact in SI, {p.get('refused')} of them refused with a reason; {q['cases']} typed into a field of the page")


def c4(eng):
    p, why = need(eng, "coverage")
    if p is None:
        return False, why
    probs = [f"{len(p['missing'])} without a test: {', '.join(p['missing'][:12])}"] if p.get("missing") else []
    probs += [f"{p.get('ids')} IDs read from the plan (>= 280)"] if not _num(p.get("ids")) >= 280 else []
    return _fail(probs) if probs else (True, f"{p['ids']} built features of PLAN 12, each with a passing test or page assertion; {len(p.get('backlog') or [])} in the backlog")


def c5(ui):
    p, why = need_ui(ui, "walk")
    if p is None:
        return False, why
    probs, keys = [], []
    for th in THEMES:
        r = p.get(th) or {}
        if r.get("pointer_events") != 0 or list(r.get("steps_done") or []) != list(WALK_STEPS) or r.get("pdf_exported") is not True:
            probs.append(f"{th}: {str(r)[:200]}")
        else:
            keys.append(_num(r.get("key_events")))
    return _fail(probs) if probs else (True, f"{' -> '.join(WALK_STEPS)} in {len(THEMES)} themes with the keyboard only, 0 pointer events, {min(keys):.0f} to {max(keys):.0f} keys")


def c6(ui):
    p, why = need_ui(ui, "stale")
    if p is None:
        return False, why
    probs = []
    for th in THEMES:
        r = p.get(th) or {}
        probs += [f"{th}: {m} not stale after the throat changed" for m in STALE if (r.get("after_change") or {}).get(m) != "stale"]
        probs += [f"{th}: {m} {(r.get('after_solve') or {}).get(m)} after solving again" for m in STALE if (r.get("after_solve") or {}).get(m) != "solved"]
        if r.get("words_shown") is not True:
            probs.append(f"{th}: the page does not say it in words")
    return _fail(probs) if probs else (True, f"{', '.join(STALE)} stale after a changed throat, solved again after Solve, said in words, in {len(THEMES)} themes")


def rate_3d(here: dict, renderer: str, root: Path = ROOT) -> tuple[bool, str]:
    """60 pictures a second of the 3-D view with 200 parts. PLAN 8.11 names the laptop's UHD 620 for it, and T24 judged it so (its G1 and G2): the rate where there is a graphics unit, the work of a picture anywhere.
    A page run whose pictures were drawn by the processor therefore needs a rate measured on that unit (run_T32.ps1 -Stage fps, or T24's own) with at least as much to draw in every picture as here."""
    parts, fps = _num(here.get("parts")), _num(here.get("fps"))
    if not parts >= VIEW_PARTS:
        return False, f"view_3d: {here.get('parts')} parts (>= {VIEW_PARTS})"
    if not SOFTWARE_GPU.search(renderer or ""):
        return (True, f"{fps:.0f}") if fps >= VIEW_FPS else (False, f"view_3d: {here.get('fps')} per second with {here.get('parts')} parts (>= {VIEW_FPS:g} with {VIEW_PARTS})")
    ours, there, there_scene = load("laptop_speed.json", root / "results" / "T32"), None, None
    if ours and (ours.get("view_3d") or {}).get("fps"):
        there, there_scene, task = {**ours["view_3d"], "renderer": ours.get("renderer")}, ours["view_3d"], "T32"
    else:
        t24 = load("laptop_fps.json", root / "results" / "T24") or {}
        there, there_scene, task = {**t24, "parts": t24.get("components")}, (load("ui.json", root / "results" / "T24") or {}).get("view3d") or {}, "T24"
    if SOFTWARE_GPU.search(str(there.get("renderer"))) or "UHD Graphics 620" not in str(there.get("renderer")) or not _num(there.get("fps")) >= VIEW_FPS or not _num(there.get("parts")) >= VIEW_PARTS:
        return False, f"view_3d: drawn here by the processor ({fps:.0f} per second), and no rate of {VIEW_FPS:g} with {VIEW_PARTS} parts from the laptop's graphics unit ({there.get('fps')} with {there.get('parts')}, {there.get('renderer')})"
    more = [f"{k} {here.get(k)} (there {there_scene.get(k)})" for k in ("draw_calls", "triangles") if not 0 < _num(here.get(k)) <= _num(there_scene.get(k))]
    if more or not _num(here.get("work_ms")) <= VIEW_WORK_MS or here.get("frames_differ") is not True:
        return False, f"view_3d: the picture is heavier than the one measured on the laptop: {', '.join(more) or here}; page work {here.get('work_ms')} ms (<= {VIEW_WORK_MS:g})"
    return True, f"{_num(there['fps']):.0f} on the laptop's UHD 620 ({task}; the same picture or less here: {here['draw_calls']} draw calls, {here['triangles']} triangles; {fps:.0f} when the processor draws it)"


def c7(ui, root: Path = ROOT):
    p, why = need_ui(ui, "speed")
    if p is None:
        return False, why
    probs = []
    typing = [_num(x) for x in p.get("typing_ms") or []]
    if len(typing) < 10 or not max(typing) < TYPING_MS:
        probs.append(f"typing: {len(typing)} keys, slowest {max(typing, default=math.nan):.0f} ms (< {TYPING_MS:g})")
    fine, said = rate_3d(p.get("view_3d") or {}, str(p.get("renderer")), root)
    if not fine:
        probs.append(said)
    for k, need_fps, count, least in (("view_2d", VIEW_FPS, "parts", VIEW_PARTS), ("plot", PLOT_FPS, "points", PLOT_POINTS), ("scatter", PLOT_FPS, "points", SCATTER_POINTS), ("flow", PLOT_FPS, "width", 1280)):
        r = p.get(k) or {}
        if not _num(r.get("fps")) >= need_fps or not _num(r.get(count)) >= least:
            probs.append(f"{k}: {r.get('fps')} per second with {r.get(count)} {count} (>= {need_fps:g} with {least})")
    ok, msg = p2(ui, root)
    if not ok:
        probs.append(f"page switch: {msg}")
    return _fail(probs) if probs else (True, f"typing {max(typing):.0f} ms (< {TYPING_MS:g}); 2-D {p['view_2d']['fps']:.0f}, 3-D {said} per second with {VIEW_PARTS} parts and more (>= {VIEW_FPS:g}); plot of {p['plot']['points']} points {p['plot']['fps']:.0f}, "
                                             f"scatter of {p['scatter']['points']} {p['scatter']['fps']:.0f}, flow {p['flow']['fps']:.0f} per second (>= {PLOT_FPS:g}); {p.get('renderer')}")


def c8(ui, cap):
    p, why = need_ui(ui, "ids")
    q, why2 = need(cap, "pages", "capture", ENGINE_SOURCES)
    if p is None or q is None:
        return False, why or why2
    probs = [f"{ui.get('external_requests')} requests of the page to somewhere else: {str(ui.get('external_urls'))[:150]}"] if ui.get("external_requests") != 0 else []
    if cap.get("control_packet_seen") is not True or cap.get("packets_off_machine") != 0:
        probs.append(f"capture: control packet seen {cap.get('control_packet_seen')}, {cap.get('packets_off_machine')} packets off the machine")
    if not _num(q) >= len(nav_tabs()):
        probs.append(f"the tour of the capture showed {q} pages (>= {len(nav_tabs())})")
    return _fail(probs) if probs else (True, f"0 requests in the page run; {q} pages of the app under a packet capture ({cap['source']}): 0 packets off the machine, {cap.get('named_exceptions') or 0} of the named exceptions")


def c9(root: Path = ROOT):
    """UI strings: the code of the pages without comments, and what the help says. Allowed: About, the names of file formats and of a source or program that a text compares with."""
    ui = root / "app" / "ui" / "shell"
    probs, n = [], 0
    for f in [*sorted((ui / "js").rglob("*.js")), ui / "index.html"]:
        raw = re.sub(r"/\*.*?\*/|<!--.*?-->|^\s*//.*$|(?<=[;{}),\s])//\s.*$", "", f.read_text(encoding="utf-8"), flags=re.S | re.M)
        n += 1
        for name in OTHER_NAMES:
            for m in re.finditer(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", raw):
                near = raw[max(0, m.start() - 60):m.end() + 60].replace("\n", " ")
                if name == "OpenRocket" and re.search(r"OpenRocket('s)?( file| \.or|\s*\(\.ork\)| 2\d\.\d| preset| component| example| design| technical| documentation| database)|\.ork|import|openrocket-database", near, re.I):
                    continue
                probs.append(f"{f.relative_to(ui).as_posix()}: ...{near.strip()[:110]}...")
    return _fail(probs) if probs else (True, f"{n} files of the interface without another product's name, but for file formats and imports")


# ----------------------------------------------------------------------------- UI-01: the high-contrast themes; UI-08

def h1(ui, root: Path = ROOT):
    p, why = need_ui(ui, "contrast")
    if p is None:
        return False, why
    probs, text = [], []
    for th in THEMES:
        got = p.get(th) or {}
        missing = [k for k in tab_keys(root) if k not in got]
        if missing:
            probs.append(f"{th}: {len(missing)} tabs not measured ({', '.join(missing[:3])})")
        if not max([_num(r.get("samples")) for r in got.values()] or [0]) >= CONTRAST_SAMPLES_MIN:
            probs.append(f"{th}: too few words sampled")
        for k, r in got.items():
            if _num(r.get("samples")) > 0 and not _num(r.get("worst_text")) >= TEXT[th]:
                probs.append(f"{th} {k}: text {r.get('worst_text')} at {str(r.get('worst_text_where'))[:60]} (>= {TEXT[th]:g})")
            if r.get("worst_line") is not None and not _num(r.get("worst_line")) >= LINE[th]:
                probs.append(f"{th} {k}: line {r.get('worst_line')} at {str(r.get('worst_line_where'))[:60]} (>= {LINE[th]:g})")
        if got:
            text.append(f"{th} {min(_num(r.get('worst_text')) for r in got.values() if _num(r.get('samples')) > 0):.1f}/{min([_num(r['worst_line']) for r in got.values() if r.get('worst_line') is not None] or [math.nan]):.1f}")
    return _fail(probs) if probs else (True, f"{len(tab_keys(root))} tabs, lowest text/line: {', '.join(text)}")


def h2(ui):
    p, why = need_ui(ui, "grids")
    if p is None:
        return False, why
    probs, hi = [], 0.0
    for th in THEMES:
        r = p.get(th) or {}
        behind, grid, curve = _num(r.get("behind_words")), _num(r.get("plot_grid")), _num(r.get("weakest_curve"))
        if not behind <= GRID_BEHIND_WORDS:
            probs.append(f"{th}: lines behind words {r.get('behind_words')} (<= {GRID_BEHIND_WORDS:g})")
        if not PLOT_GRID[0] <= grid <= PLOT_GRID[1]:
            probs.append(f"{th}: grid of a plot {r.get('plot_grid')} ({PLOT_GRID[0]:g} to {PLOT_GRID[1]:g})")
        if not curve >= LINE[th] or not curve > grid:
            probs.append(f"{th}: weakest curve {r.get('weakest_curve')} (>= {LINE[th]:g} and above the grid)")
        hi = max(hi, behind)
    return _fail(probs) if probs else (True, f"lines behind words at most {hi:.2f} (<= {GRID_BEHIND_WORDS:g}); plot grids {', '.join(f'{_num(p[t]['plot_grid']):.2f}' for t in THEMES)} with every curve above {min(_num(p[t]['weakest_curve']) for t in THEMES):.1f}")


def h3(ui, root: Path = ROOT):
    p, why = need_ui(ui, "controls")
    if p is None:
        return False, why
    probs, n = [], 0
    for th in THEMES:
        r = p.get(th) or {}
        if not _num(r.get("edges")) >= FIELDS_MIN or r.get("weak") != []:
            probs.append(f"{th}: {r.get('edges')} edges measured, weak: {str(r.get('weak'))[:160]}")
        for what in SELECTED:
            q = (r.get("selected") or {}).get(what) or {}
            if not _num(q.get("ratio")) >= SELECTED_RATIO:
                probs.append(f"{th}: selected {what} stands out by {q.get('ratio')} (>= {SELECTED_RATIO:g})")
        f = r.get("focus") or {}
        if not _num(f.get("kinds")) >= 6 or not _num(f.get("thinnest_px")) >= FOCUS_PX[th] or not _num(f.get("weakest")) >= LINE[th]:
            probs.append(f"{th}: focus ring {f} (>= {FOCUS_PX[th]:g} px, contrast >= {LINE[th]:g}, 6 kinds of control)")
        n += int(_num(r.get("edges"))) if math.isfinite(_num(r.get("edges"))) else 0
    return _fail(probs) if probs else (True, f"{n} edges of controls >= 3 (4.5 in high contrast); {len(SELECTED)} kinds of selection told by a mark >= {SELECTED_RATIO:g}; focus ring 2 px, 3 px in high contrast")


def h4(ui, root: Path = ROOT):
    p, why = need_ui(ui, "windows_contrast")
    if p is None:
        return False, why
    probs = _true(p, ("starts_dark", "starts_light", "choice_kept", "more_contrast_starts"), "Windows contrast theme") or []
    missing = [k for k in tab_keys(root) if k not in (p.get("tabs") or {})]
    if missing:
        probs.append(f"{len(missing)} tabs not looked at ({', '.join(missing[:3])})")
    probs += [f"{k}: {str(r)[:150]}" for k, r in (p.get("tabs") or {}).items() if r.get("weak") != [] or r.get("cut") != []]
    probs += [f"selected {w}: {(p.get('selected') or {}).get(w)}" for w in SELECTED if (p.get("selected") or {}).get(w) is not True]
    probs += [f"state {s} cannot be told" for s in ("solved", "stale", "failed") if (p.get("states") or {}).get(s) is not True]
    return _fail(probs) if probs else (True, f"with a Windows contrast theme the app starts in high contrast (dark and light), a theme chosen by the user stays; {len(p['tabs'])} tabs with every edge, selection and state to be seen")


def l1(ui, root: Path = ROOT):
    p, why = need_ui(ui, "layout")
    if p is None:
        return False, why
    probs = [k for k in ("width_after_restart", "preset_after_restart", "each_page_its_own", "reset", "keyboard") if p.get(k) is not True]
    probs = [f"not shown: {', '.join(probs)}"] if probs else []
    adr = next(iter((root / "docs" / "adr").glob("ADR-036-*.md")), None)
    if not adr or "UI-08" not in adr.read_text(encoding="utf-8"):
        probs.append("ADR-036 does not decide UI-08")
    return _fail(probs) if probs else (True, "the width of the input column and the layout of each page come back after a restart, each page its own; reset; by keyboard; decision in ADR-036")


# ----------------------------------------------------------------------------- SH-11: the tour and the evaluation

def g1(ui):
    p, why = need_ui(ui, "tour")
    if p is None:
        return False, why
    keys = ("offered_on_first_start", "app_usable_while_offered", "not_offered_again", "from_help", "from_palette", "escape_ends", "focus_back", "by_keyboard", "remembered_when_done", "not_on_a_later_version_start")
    probs = [k for k in keys if p.get(k) is not True]
    return (False, f"not shown: {', '.join(probs)}") if probs else (True, f"{len(keys)} facts: offered once and never in the way, started again from Help and the command palette, by keyboard, Esc ends it and the focus goes back")


def g2(ui, root: Path = ROOT):
    p, why = need_ui(ui, "tour_steps")
    if p is None:
        return False, why
    steps, probs, n = data("evaluate.json", root)["tour"], [], 0
    if not TOUR_STEPS[0] <= len(steps) <= TOUR_STEPS[1]:
        probs.append(f"{len(steps)} steps ({TOUR_STEPS[0]} to {TOUR_STEPS[1]})")
    probs += [f"step {s['id']}: {words(s['text'])} words (<= {TOUR_WORDS})" for s in steps if words(s["text"]) > TOUR_WORDS]
    for th in THEMES:
        for w in WINDOWS:
            got = p.get(f"{th}|{w}") or {}
            for s in steps:
                r = got.get(s["id"]) or {}
                bad = [k for k in ("target_shown", "card_beside", "card_whole", "card_readable") if r.get(k) is not True]
                n += 1
                if bad:
                    probs.append(f"{th} {w}, step {s['id']}: {', '.join(bad)}")
    return _fail(probs) if probs else (True, f"{len(steps)} steps x {len(THEMES)} themes x {len(WINDOWS)} window sizes: {n} views, the target in sight, the card beside it and whole")


def g3(eng, ui, root: Path = ROOT):
    p, why = need_ui(ui, "evaluate")
    q, why2 = need(eng, "promised")
    if p is None or q is None:
        return False, why or why2
    steps, probs = data("evaluate.json", root)["evaluate"], []
    if len(steps) < EVALUATE_MIN_STEPS:
        probs.append(f"{len(steps)} steps (>= {EVALUATE_MIN_STEPS})")
    if gone := [x for x in EVALUATE_PAGES if x not in {s["page"] for s in steps}]:
        probs.append(f"pages without a step: {', '.join(gone)}")
    rows, waited = {r.get("id"): r for r in p.get("steps") or []}, 0.0
    for s in steps:
        r = rows.get(s["id"]) or {}
        if r.get("open_before") is not True or r.get("done_by_itself") is not True:
            probs.append(f"step {s['id']}: {r}")
        waited += _num(r.get("waited_s"))
    read = sum(words(s["title"]) + words(s["text"]) + words(s.get("check", "")) for s in steps) / WORDS_PER_MINUTE * 60
    act = sum(_num(s.get("actions")) for s in steps) * ACTION_S
    total = read + act + waited
    if not total <= EVALUATE_S:
        probs.append(f"{total:.0f} s: reading {read:.0f}, doing {act:.0f}, waiting {waited:.0f} (<= {EVALUATE_S:g})")
    probs += [f"{r.get('step')}: says {r.get('says')}, the app gives {r.get('gives')}" for r in q.get("rows") or [] if r.get("ok") is not True]
    if not _num(len(q.get("rows") or [])) >= 5:
        probs.append(f"{len(q.get('rows') or [])} promised numbers checked (>= 5)")
    return _fail(probs) if probs else (True, f"{len(steps)} steps, each recognised when done; {len(q['rows'])} promised numbers are the app's; {total / 60:.1f} minutes (reading {read:.0f} s, doing {act:.0f} s, waiting {waited:.0f} s; <= {EVALUATE_S / 60:g})")


# ----------------------------------------------------------------------------- HLP-01: guide, methods, F1, glossary, search

def d1(eng, ui, root: Path = ROOT):
    p, why = need_ui(ui, "guide")
    if p is None:
        return False, why
    guide, nav, probs, total = {g["page"]: g for g in data("guide.json", root)["pages"]}, nav_tabs(root), [], 0
    methods, tuts = {m["module"] for m in data("methods.json", root)["pages"]}, {t["id"] for t in data("tutorials.json", root)["tutorials"]}
    for pid, tabs in nav.items():
        g = guide.get(pid)
        if not g:
            probs.append(f"{pid}: no guide")
            continue
        text = " ".join([g.get("what", ""), g.get("read", ""), g.get("limits", ""), *g.get("steps", []), *(g.get("tabs") or {}).values()])
        total += words(text)
        if words(text) < GUIDE_WORDS or not g.get("what") or not g.get("steps"):
            probs.append(f"{pid}: {words(text)} words (>= {GUIDE_WORDS}), what it is for {bool(g.get('what'))}, steps {len(g.get('steps', []))}")
        if set(g.get("tabs") or {}) != set(tabs):
            probs.append(f"{pid}: tabs in the guide and not in the app or the other way round: {sorted(set(g.get('tabs') or {}) ^ set(tabs))}")
        probs += [f"{pid}, {t}: {words(x)} words (>= {TAB_WORDS})" for t, x in (g.get("tabs") or {}).items() if words(x) < TAB_WORDS]
        probs += [f"{pid}: link to {x}" for x in [*(g.get("methods") or [])] if x not in methods] + [f"{pid}: link to {x}" for x in (g.get("tutorials") or []) if x not in tuts]
        if (p.get(pid) or {}).get("shown") is not True or (p.get(pid) or {}).get("dead_links") != []:
            probs.append(f"{pid} in the app: {p.get(pid)}")
    return _fail(probs) if probs else (True, f"{len(nav)} pages with {sum(len(t) for t in nav.values())} tabs, {total} words; every link leads somewhere in the app")


def d2(ui, root: Path = ROOT):
    p, why = need_ui(ui, "methods")
    if p is None:
        return False, why
    pages, refs = {m["module"]: m for m in data("methods.json", root)["pages"]}, data("references.json", root)["references"]
    known = {m["method_id"] for m in json.loads((root / "data" / "credibility" / "methods.json").read_text(encoding="utf-8"))["methods"]}
    probs = [f"no methods page: {', '.join(m for m in METHODS_PAGES if m not in pages)}"] if set(METHODS_PAGES) - set(pages) else []
    covered, eq = set(), 0
    for m, g in pages.items():
        covered |= set(g.get("covers") or [])
        blocks = g["blocks"]
        if not any(b["type"] == "range" for b in blocks) or not any(b["type"] == "equation" for b in blocks):
            probs.append(f"{m}: no equation or no validity range")
        for b in blocks:
            if b["type"] == "equation":
                eq += 1
                if not b.get("refs") or any(r not in refs for r in b["refs"]):
                    probs.append(f"{m}: {b['tex'][:40]} without a source")
        r = p.get(m) or {}
        if r.get("drawn") != sum(b["type"] == "equation" for b in blocks) or r.get("errors") != 0:
            probs.append(f"{m} in the app: {r}")
    probs += [f"method on no page: {x}" for x in sorted(known - covered)] + [f"page names an unknown method: {x}" for x in sorted(covered - known)]
    return _fail(probs) if probs else (True, f"{len(pages)} methods pages, {eq} equations drawn and each with its source; {len(known)} methods of the app each on a page; every page with its validity range")


def d3(ui, root: Path = ROOT):
    p, why = need_ui(ui, "f1")
    if p is None:
        return False, why
    missing, probs, n = [k for k in tab_keys(root) if k not in p], [], 0
    if missing:
        probs.append(f"{len(missing)} tabs not asked ({', '.join(missing[:3])})")
    for k, r in p.items():
        if math.isfinite(_num(r.get("fields"))):
            n += int(r["fields"])
        else:
            probs.append(f"{k}: fields not counted")
        probs += [f"{k}: {x}" for x in r.get("without") or []]
    if n < FIELDS_MIN:
        probs.append(f"{n} fields asked (>= {FIELDS_MIN})")
    if ui.get("f1_text_min") != FIELD_TEXT:
        probs.append(f"asked for {ui.get('f1_text_min')} characters, not {FIELD_TEXT}")
    return _fail(probs) if probs else (True, f"{n} fields on {len(p)} tabs: F1 explains every one in {FIELD_TEXT} characters or more")


def d4(root: Path = ROOT):
    g = data("glossary.json", root)["terms"]
    names, probs = {t["term"].lower() for t in g}, []
    if gone := [t for t in TERMS if t.lower() not in names]:
        probs.append(f"missing: {', '.join(gone)}")
    if len(names) < TERMS_MIN:
        probs.append(f"{len(names)} terms (>= {TERMS_MIN})")
    probs += [f"{t['term']}: {words(t['text'])} words" for t in g if words(t["text"]) < 6]
    return _fail(probs) if probs else (True, f"{len(names)} terms, the {len(TERMS)} of the list among them")


def d5(eng, root: Path = ROOT):
    p, why = need(eng, "search")
    if p is None:
        return False, why
    probs = [f"{x} not found by its title" for x in nav_tabs(root) if (p.get("guides") or {}).get(x) is not True] + [f"{x}: not found" for x, ok in (p.get("words") or {}).items() if ok is not True]
    return _fail(probs) if probs else (True, f"the guide of every page found by its title, and by {len(p.get('words') or {})} words a user might type")


# ----------------------------------------------------------------------------- HLP-03, SH-09

def v1(eng, ui, root: Path = ROOT):
    p, why = need_ui(ui, "tutorials")
    q, why2 = need(eng, "tutorial_numbers")
    if p is None or q is None:
        return False, why or why2
    tuts, probs, steps, numbers = {t["example"]: t for t in data("tutorials.json", root)["tutorials"]}, [], 0, 0
    index = {e["id"]: e for e in json.loads((root / "examples" / "index.json").read_text(encoding="utf-8"))["examples"]}
    for x in EXAMPLES:
        t = tuts.get(x)
        if not t or (index.get(x) or {}).get("tutorial") != t["id"]:
            probs.append(f"{x}: no tutorial, or the example does not name it")
            continue
        r = p.get(t["id"]) or {}
        steps += len(t["steps"])
        if r.get("steps") != len(t["steps"]) or r.get("wrong") != []:
            probs.append(f"{t['id']} in the app: {str(r)[:160]}")
        rows = [y for y in q.get("rows") or [] if y.get("tutorial") == t["id"]]
        numbers += len(rows)
        if len(rows) < TUTORIAL_NUMBERS_MIN:
            probs.append(f"{t['id']}: {len(rows)} numbers (>= {TUTORIAL_NUMBERS_MIN})")
        probs += [f"{t['id']}: says {y.get('says')}, the app gives {y.get('gives')}" for y in rows if y.get("ok") is not True]
    return _fail(probs) if probs else (True, f"{len(EXAMPLES)} tutorials, {steps} steps done in the app, {numbers} numbers in them equal to the solved example")


def v2(eng, root: Path = ROOT):
    p, why = need(eng, "validation_page")
    if p is None:
        return False, why
    folders = {f.name for f in (root / "validation" / "cases").iterdir() if f.is_dir()}
    probs = [f"not on the page: {', '.join(sorted(folders - set(p.get('cases') or []))[:8])}"] if folders - set(p.get("cases") or []) else []
    probs += [f"{p.get('placeholders')[:4]} on the page"] if p.get("placeholders") != [] else []
    probs += [f"{k}: {str(v)[:160]}" for k, v in (("without a source", p.get("without_source")), ("without an error", p.get("without_error")), ("failed", p.get("failed")), ("not measured", p.get("not_measured"))) if v != []]
    if set(p.get("known_failures") or []) - set(ACCEPTED_FAILURES):
        probs.append(f"known failures the owner did not accept: {sorted(set(p['known_failures']) - set(ACCEPTED_FAILURES))}")
    return _fail(probs) if probs else (True, f"{len(folders)} reference cases of the repository all on the page, {p.get('rows')} compared values with source, error and tolerance; accepted failures {', '.join(p.get('known_failures') or []) or 'none'}")


def e1(eng):
    p, why = need(eng, "goldens")
    if p is None:
        return False, why
    rows, probs, n, worst = {r.get("example"): r for r in p.get("rows") or []}, [], 0, 0.0
    for x in EXAMPLES:
        r = rows.get(x) or {}
        if not _num(r.get("values")) >= GOLDEN_VALUES_MIN or not _num(r.get("worst_rel")) <= GOLDEN_REL or r.get("missing") != [] or r.get("new") != [] or r.get("not_solved") != []:
            probs.append(f"{x}: {str(r)[:220]}")
        else:
            n, worst = n + int(r["values"]), max(worst, _num(r["worst_rel"]))
    return _fail(probs) if probs else (True, f"{len(EXAMPLES)} examples solved, {n} values equal to their goldens within {worst:.0e} (<= {GOLDEN_REL:g})")


# ----------------------------------------------------------------------------- words, small faults, release

def n1(ui, root: Path = ROOT):
    p, why = need_ui(ui, "numbers")
    if p is None:
        return False, why
    missing = [k for k in tab_keys(root) if k not in p]
    probs = [f"{len(missing)} tabs not read"] if missing else []
    probs += [f"{k}: {str(v[0])[:120]}" for k, v in p.items() if v]
    return _fail(probs) if probs else (True, f"{len(p)} tabs read: no feature number, task or paragraph of the plan in their words (the validation page's case and failure numbers and About's exceptions are names of things)")


def f1(ui):
    p, why = need_ui(ui, "faults")
    if p is None:
        return False, why
    bad = [f"{k}: {(p.get(k) or {}).get('found')}" for k in FAULTS if (p.get(k) or {}).get("gone") is not True]
    return _fail(bad) if bad else (True, f"{len(FAULTS)} small faults of v0.5.0 gone: {', '.join(FAULTS)}")


def b1(root: Path = ROOT):
    f = root / "docs" / "competitive_v1.0.md"
    if not f.is_file():
        return False, "docs/competitive_v1.0.md missing"
    rows = [c for c in ([x.strip() for x in ln.strip().strip("|").split("|")] for ln in f.read_text(encoding="utf-8").splitlines() if ln.startswith("|")) if c and c[0] in JOBS_MIN]
    probs = [f"{who}: {sum(r[0] == who for r in rows)} jobs (>= {n})" for who, n in JOBS_MIN.items() if sum(r[0] == who for r in rows) < n]
    for r in rows:
        if len(r) < 5 or (r[2].lower().split() or [""])[0] not in VERDICTS or len(r[3]) < 20:
            probs.append(f"row {r[:3]}: persona | job | verdict | how measured | notes")
        elif r[2].lower().startswith("slower") and not re.search(r"\d{4}-\d{2}-\d{2}", r[4]):
            probs.append(f"slower without a dated decision or reason: {r[1][:60]}")
    probs += [f"nothing about {w}" for w in NEW_JOBS if not any(w.lower() in " ".join(r).lower() for r in rows)]
    old = {re.sub(r"\W+", " ", ln.split("|")[2]).strip().lower() for ln in (root / "docs" / "competitive_v0.1.md").read_text(encoding="utf-8").splitlines() if ln.startswith("|") and ln.split("|")[1].strip() in JOBS_MIN}
    gone = [j for j in old if j not in {re.sub(r"\W+", " ", r[1]).strip().lower() for r in rows}]
    probs += [f"a job of the v0.1 table is not judged again: {gone[0]}"] if gone else []
    v = {k: sum(r[2].lower().startswith(k) for r in rows) for k in VERDICTS}
    return _fail(probs) if probs else (True, f"{len(rows)} jobs ({', '.join(f'{n} {k}' for k, n in v.items())}), every job of the v0.1 table judged again")


def b2(root: Path = ROOT):
    c = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8"))
    cargo = re.search(r'^version\s*=\s*"([^"]+)"', (root / "app/src-tauri/Cargo.toml").read_text(encoding="utf-8"), re.M)
    lock = re.search(r'^name = "' + re.escape(str(c.get("PACKAGE_NAME"))) + r'"\r?\nversion = "([^"]+)"', (root / "app/src-tauri/Cargo.lock").read_text(encoding="utf-8"), re.M)
    got = {"constants.json": c.get("APP_VERSION"), "tauri.conf.json": json.loads((root / "app/src-tauri/tauri.conf.json").read_text(encoding="utf-8")).get("version"), "Cargo.toml": cargo and cargo.group(1), "Cargo.lock": lock and lock.group(1)}
    probs = [f"{k} says {v}, not {VERSION}" for k, v in got.items() if v != VERSION]
    notes = re.search(rf"^## v{re.escape(VERSION)}\b.*?(?=^## |\Z)", (root / "CHANGELOG.md").read_text(encoding="utf-8"), re.S | re.M)
    probs += ["CHANGELOG has no v1.0.0 section"] if not notes else [f"the v1.0.0 notes do not name {x}" for x in ACCEPTED_FAILURES if x not in notes.group(0)]
    return _fail(probs) if probs else (True, f"version {VERSION} in {len(got)} files; the notes name {', '.join(ACCEPTED_FAILURES)}")


def s1(sz):
    if not sz:
        return False, f"results/T32/sizes.json not measured yet (the Windows build; {RUN_HINT} sizes)"
    if sz.get("source") not in WINDOWS_SOURCES:
        return False, f"sizes.json from {sz.get('source')!r}, not one of {', '.join(WINDOWS_SOURCES)}"
    side, inst, probs = _num(sz.get("sidecar_bytes")) / 1e6, _num(sz.get("installer_bytes")) / 1e6, []
    if not 0 < side <= SIDECAR_MB or not 0 < inst <= INSTALLER_MB:
        probs.append(f"sidecar {side:.0f} MB (<= {SIDECAR_MB:g}), installer {inst:.0f} MB (<= {INSTALLER_MB:g})")
    probs += [f"{k}: {sz.get(k)}" for k in ("help_in_build", "examples_in_build", "packages_as_before") if sz.get(k) is not True]
    return _fail(probs) if probs else (True, f"sidecar {side:.0f} MB (<= {SIDECAR_MB:g}), installer {inst:.0f} MB (<= {INSTALLER_MB:g}); help and examples in it; no new Python package ({sz['source']})")


def i1(cl):
    p, why = need(cl, "steps", "clean", WINDOWS_SOURCES)
    if p is None:
        return False, why
    probs = [f"{k}: {p.get(k)}" for k in ("installed_silently", "started", "version_shown", "tour_offered", "removed") if p.get(k) is not True]
    if not 0 < _num(p.get("shell_visible_s")) <= SHELL_S and not 0 < _num(p.get("shell_visible_again_s")) <= SHELL_S:
        probs.append(f"window after {p.get('shell_visible_s')} s, later {p.get('shell_visible_again_s')} s (<= {SHELL_S:g})")
    solved = {r.get("example"): r for r in p.get("examples") or []}
    probs += [f"{x}: {solved.get(x)}" for x in EXAMPLES if (solved.get(x) or {}).get("equal_to_golden") is not True]
    if p.get("processes_left") != PROCESSES_LEFT or p.get("files_left") != []:
        probs.append(f"{p.get('processes_left')} processes and {str(p.get('files_left'))[:120]} left after removing it")
    return _fail(probs) if probs else (True, f"installed without a question, version {VERSION} and the tour shown at the first start, {len(EXAMPLES)} examples solved in the installed app to their goldens, removed without a trace ({cl['source']})")


# ----------------------------------------------------------------------------- routes, old projects, pages, repository

def a1(eng):
    p, why = need(eng, "api")
    if p is None:
        return False, why
    bad = [f"{k}: {(p.get('wrong') or {}).get(k, 'not asked')}" for k in API_FEATURES if (p.get("features") or {}).get(k) is not True]
    return _fail(bad) if bad else (True, f"{len(API_FEATURES)} routes and answers as they should be")


def z1(eng):
    p, why = need(eng, "unchanged")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    probs += [f"{r.get('case')}: {', '.join(r.get('differs') or ['?'])}" for r in rows if r.get("equal") is not True]
    if len(rows) < 30:
        probs.append(f"{len(rows)} cases compared (>= 30)")
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append("the commit before T32 is not named")
    return _fail(probs) if probs else (True, f"{len(rows)} cases equal the code before T32 ({p['before_commit'][:8]}) bit for bit")


def p1(ui):
    p, why = need_ui(ui)
    if p is None:
        return False, why
    probs, n = [], 0
    for x in T32_IDS:
        a = p.get(x) or []
        n += len(a)
        if not a:
            probs.append(f"{x}: no assertion")
        probs += [f"{x}: {q.get('name')}" for q in a if q.get("ok") is not True]
    f = ui.get("features") or {}
    probs += [f"feature {k}: {f.get(k)}" for k in UI_FEATURES if f.get(k) is not True]
    for k in ("console_errors", "stray_words"):
        if ui.get(k) != []:
            probs.append(f"{k}: {str(ui.get(k))[:160]}")
    if ui.get("external_requests") != 0:
        probs.append(f"external requests: {ui.get('external_requests')}")
    return _fail(probs) if probs else (True, f"{n} assertions for {len(T32_IDS)} IDs, {len(UI_FEATURES)} features, 0 failed, 0 console errors, 0 external requests ({ui['source']})")


def p2(ui, root: Path = ROOT):
    p, why = need_ui(ui, "page_switch")
    if p is None:
        return False, why
    probs, worst, where = [], 0.0, ""
    for k in tab_keys(root):
        r = p.get(k) or {}
        later = [_num(x) for x in r.get("later_ms") or []]
        top = max([_num(r.get("first_ms")), *later], default=math.nan)
        if len(later) < LATER_VISITS_MIN or not top < PAGE_SWITCH_MS:
            probs.append(f"{k}: first {r.get('first_ms')} ms, later {[round(x) for x in later if math.isfinite(x)]}")
        elif top > worst:
            worst, where = top, k
    return _fail(probs) if probs else (True, f"{len(tab_keys(root))} tabs, first and {LATER_VISITS_MIN} later visits or more: slowest {worst:.0f} ms ({where}; < {PAGE_SWITCH_MS:g})")


def p3(ui, root: Path = ROOT):
    p, why = need_ui(ui, "keyboard")
    if p is None:
        return False, why
    tabs, probs, n = p.get("tabs") or {}, [], 0
    for k in tab_keys(root):
        r = tabs.get(k) or {}
        if not _num(r.get("focusable")) > 0 or r.get("reached") != r.get("focusable"):
            probs.append(f"{k}: {r.get('reached')} of {r.get('focusable')} reached; missed {str(r.get('missed'))[:100]}")
        else:
            n += r["focusable"]
    return _fail(probs) if probs else (True, f"{len(tab_keys(root))} tabs, {n} controls, every one reached by Tab")


def k1(root: Path = ROOT):
    probs = []
    for rel in NEW_CODE:
        f = root / "engine" / "rocketstudio" / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) and not n.level else []
            probs += [f"{rel} imports {x}" for x in names if any(x == m or x.startswith(m + ".") for m in NET_MODULES)]
    for rel in NEW_JS:
        f = root / "app" / "ui" / "shell" / "js" / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
        elif m := re.search(r"https?://(?!127\.0\.0\.1|www\.w3\.org)[^\s\"'`]+", f.read_text(encoding="utf-8")):
            probs.append(f"{rel} names {m.group(0)}")
    return _fail(probs) if probs else (True, f"{len(NEW_CODE)} engine files without a network module, {len(NEW_JS)} page files without an address")


def q1(root: Path = ROOT):
    plan, spec, probs = (root / "PLAN.md").read_text(encoding="utf-8"), (root / "UI_SPEC.md").read_text(encoding="utf-8"), []
    sec = re.search(r"^### 8\.23 .*?(?=^### |^---$)", plan, re.S | re.M)
    probs += ["PLAN 8.23 missing"] if not sec else [f"PLAN 8.23 without the row {r}" for r in PLAN_ROWS if not re.search(rf"^\| {re.escape(r)} \|.*frozen at T32", sec.group(0), re.M)]
    adr = next(iter((root / "docs" / "adr").glob("ADR-036-*.md")), None)
    if not adr or not re.search(r"^Status: ", adr.read_text(encoding="utf-8")[:600], re.M) or "UI-08" not in adr.read_text(encoding="utf-8"):
        probs.append("ADR-036 missing, without a status or without the decision on UI-08")
    tail = spec[spec.rindex("## 13"):]
    probs += [f"UI_SPEC has no row for {r} with T32" for r in UI_ROWS if not re.search(rf"^\|.*T32.*{re.escape(r)}|^\|.*{re.escape(r)}.*T32", tail, re.M)]
    name = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]
    probs += [f"{f.name} writes the product's name" for f in (root / "results" / "T32").rglob("*") if f.is_file() and f.suffix in (".json", ".md", ".txt", ".log") and name in f.read_text(encoding="utf-8", errors="replace")]
    return _fail(probs) if probs else (True, f"{len(PLAN_ROWS)} rows of PLAN 8.23 frozen; ADR-036; {len(UI_ROWS)} rows in UI_SPEC")


def u1(root: Path = ROOT):
    files = sorted((root / "engine" / "tests" / "unit").glob("test_t32_*.py"))
    if len(files) < UNIT_FILES_MIN:
        return False, f"{len(files)} files of unit tests (>= {UNIT_FILES_MIN})"
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *map(str, files)], cwd=root, capture_output=True, text=True)
    last = pytest_summary(p.stdout + p.stderr)
    ok = p.returncode == 0 and " passed" in last and not re.search(r"\b[1-9]\d* (failed|errors?|skipped)\b", last)
    return ok, f"{len(files)} files: {last}"


def y1(m):
    from run_T32 import code_hash
    now = code_hash()
    if not m or m.get("code_hash") != now:
        return False, f"metrics.json was made with {str((m or {}).get('code_hash'))[:60]}, the code is {now[:12]} ({RUN_HINT} report)"
    return True, f"measured with the code as it is ({now[:12]})"


def checks(eng, sz, cl, cap, ui, m):
    return [("C1 contrast of the tokens", c1), ("C2 every tab, theme and window size", lambda: c2(ui)), ("C3 typed units", lambda: c3(eng, ui)), ("C4 every built feature has a test", lambda: c4(eng)), ("C5 keyboard only", lambda: c5(ui)),
            ("C6 stale results", lambda: c6(ui)), ("C7 speed", lambda: c7(ui)), ("C8 offline", lambda: c8(ui, cap)), ("C9 no other product's name", c9),
            ("H1 contrast on the pages", lambda: h1(ui)), ("H2 grids stay behind", lambda: h2(ui)), ("H3 edges, selection, focus", lambda: h3(ui)), ("H4 Windows contrast themes", lambda: h4(ui)), ("L1 panels", lambda: l1(ui)),
            ("G1 first-run tour", lambda: g1(ui)), ("G2 steps of the tour", lambda: g2(ui)), ("G3 evaluate in 15 minutes", lambda: g3(eng, ui)),
            ("D1 guide", lambda: d1(eng, ui)), ("D2 methods pages", lambda: d2(ui)), ("D3 F1 on a field", lambda: d3(ui)), ("D4 glossary", d4), ("D5 search", lambda: d5(eng)),
            ("V1 tutorials", lambda: v1(eng, ui)), ("V2 validation page", lambda: v2(eng)), ("E1 examples", lambda: e1(eng)),
            ("N1 no internal numbers", lambda: n1(ui)), ("F1 small faults of v0.5.0", lambda: f1(ui)), ("B1 comparison", b1), ("B2 version and notes", b2),
            ("S1 Windows build", lambda: s1(sz)), ("I1 clean install", lambda: i1(cl)), ("A1 routes", lambda: a1(eng)), ("Z1 old projects", lambda: z1(eng)),
            ("P1 page run", lambda: p1(ui)), ("P2 page switch", lambda: p2(ui)), ("P3 keyboard", lambda: p3(ui)), ("K1 no network", k1), ("Q1 papers", q1), ("U1 unit tests", u1), ("Y1 results current", lambda: y1(m))]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    eng, sz, cl, cap, ui, m = (load(f"{n}.json") for n in ("engine", "sizes", "clean", "capture", "ui", "metrics"))
    bad = []
    for label, fn in checks(eng, sz, cl, cap, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashed check is a failed check
            ok, msg = False, f"crashed: {type(exc).__name__}: {exc}"
        if ok is not True:
            bad.append(label.split()[0])
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}")
    print("sources: " + ", ".join(f"{n} {(d or {}).get('source')}" for n, d in (("engine", eng), ("sizes", sz), ("clean install", cl), ("capture", cap), ("pages", ui))))
    print(f"verify_T32: {'PASS' if not bad else 'FAIL (' + ', '.join(bad) + ')'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
