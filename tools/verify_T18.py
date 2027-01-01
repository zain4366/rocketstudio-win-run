"""verify_T18: v0.1 hardening, Gate G2 (PLAN 11.0 rule 4; T18 "Checks first"; SH-09 (v0.1 examples), HLP-03, HLP-04, HOME-01..03
minimal, UX-H1..H4 minimal, UX-SE1 minimal, UX-PF1, UI-07, installer; T17 carry-overs; PLAN 4.3, 8.2, 8.6, 8.7, 8.11, 8.12, 8.14, 12).

Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Run with the engine venv's Python (tools/verify_T18.ps1). Reads what tools/run_T18.py and the page runs measured (results/T18:
engine.json, firstrun.json, installer.json, source "laptop"; ui/e2e.json from the installed app, source "webview2"; the offline
capture of the tour; the owner's own files under results/T18/owner, source "owner") and runs the code checks, the P1 matrix and
the unit tests itself. Cloud dry runs carry other source names and never count: every measured check accepts only laptop (or the
owner's) measurements, and the owner's checks accept only the files the owner's scripts wrote. Thresholds are written here before
any T18 code and are never loosened (PLAN 11.0 rule 4).

Examples (SH-09 v0.1, HLP-03)
  E1  the five v0.1 examples (EXAMPLES: KNSB dual deployment; generic L1, L2, L3; a RocketPy validated flight) are in
      examples/index.json with title, description, difficulty and tutorial, each file present and opening as a project; every
      file under examples/ is one of ours (index, README, the project files, the goldens); every motor an example flies is one
      of ours (a generic solved motor or the project's own solid motor); data that is not ours appears only in the validated
      flight, each such item cited with its source and licence (index.json "third_party"), and no third-party data file
      (thrust curve, drag table, weather file) is in examples/ or shipped by the sidecar spec
  E2  each example opens from Home and solves end to end in the installed app: Home lists all five, each opened from Home's
      examples list, every module the example holds solved (no error, no stale), 0 console errors
  E3  each example equals its stored golden (examples/goldens/<id>.json, seeded once on the laptop, source "laptop"): every
      value of the golden, within GOLDEN_RTOL relative (QA-01's identity tolerance), in the engine stage (development venv) and
      in the installed app (the page run reads the solved document); the same set of values (none missing, none new); and
      the same data sources (examples.sources: the solid motor's combustion properties from NASA CEA, the table or the
      screening estimate) in the golden, the engine stage and the installed app (added after T18 laptop run 1; tightens only)
  E4  the RocketPy validated flight (VALIDATED_CASE, a published RocketPy validation flight, cited) flown through our whole
      pipeline matches RocketPy's published numbers: apogee, maximum speed, apogee time, rail-exit speed and maximum Mach each
      within FLIGHT_REL (T3 F5 and T15 R1: 0.5 %), the static margin at lift-off within MARGIN_CAL (T15 M1: 0.1 cal)
  E5  tutorials (HLP-03): data/help/tutorials.json has one tutorial per example (same ids), each with >= TUTORIAL_STEPS_MIN steps,
      each step naming a page of the app; every control a step names exists in the UI code; Help lists them (page run)
Validation page (HLP-03)
  V1  the page model (GET /v1/help/validation, engine stage) lists every case folder of validation/cases, the CERT-05 .ork table
      (T11 mass and CG, T12 CP and margin, one row per file and configuration) and FR-T15-01 as a known failure; every row has a
      source, a quantity, a reference, our value, our error and its tolerance; each error and tolerance equals what this script
      reads itself from the results the verify scripts use (T5 golden run, T3, T12, T14, T11/T12 cert05, T15), to
      ERROR_REL_EQ; no row is passing with an error over its tolerance
  V2  the page in the installed app shows every row of the model, with the error text the model gives; the credibility
      popover's "Open validation page" lands on the case of the badge (>= LANDINGS_MIN badges, the case row in view and focused)
About (HLP-04)
  A1  About lists a full licence text for every distribution of the built sidecar (results/T2/logs/licences.json), every
      vendored UI package that ships (vendor/manifest.json), every font (UI and report fonts), every bundled data set
      (openrocket-database) and every Rust crate linked into the shell (results/T2/logs/crates.json); each matches its
      docs/licences.md row by name (a row per package or a family row) and each text is >= LICENCE_TEXT_MIN characters
  A2  simplekml: the LGPL-3.0 text, the GPL-3.0 text it refers to and the source offer are in About, and the sidecar spec ships
      simplekml as separately replaceable source (module_collection_mode "py"); openrocket-database: Apache-2.0 text and its
      notices (README, file headers kept); reportlab BSD text; KaTeX MIT; Inter and JetBrains Mono OFL-1.1
  A3  About keeps the EX-01/EX-02 disclosure word for word with docs/offline.md (T17 K2), and shows the licences in the
      installed app (page run: every entry of the model present on the page)
Home and Settings (HOME-01..03, UX-H1..H4, UX-SE1 minimal)
  H1  Home: engine version badges and "Offline ready", recent projects (a saved project appears, opening it from Home works)
      and the examples gallery (five cards with description and difficulty); Settings: units, theme, online data switch and
      safety limits each change the app and persist (page run)
Installer and first run (T2 finding 3, PLAN 8.11, 8.14)
  I1  the matplotlib font cache and the other first-run warm-up are built at install: tauri.conf.json names an NSIS hook whose
      post-install step runs the sidecar's --warmup with the app's own data folder; the sidecar has --warmup; on the laptop the
      fresh install wrote warmup.json (font cache present, every warm-up import done) before the first launch
  I2  every library the engine imports at run time is in the probe and the bundle: the third-party top-level modules imported
      anywhere in engine/rocketstudio are each in the probe's module list (results/T2/logs/probe_modules.json) and their
      distributions in the bundle's licence list; the spec stops the build when one is missing (tools/packaging/runtime_imports.py)
  I3  first engine ready after a fresh install <= ENGINES_READY_S (T2 K2): every engine ready within it on the first launch
      after a fresh install into a fresh folder with the app's data folder absent (laptop, run_T18 firstrun) and on the
      owner's clean account (owner file)
Clean install and walkthrough (the owner's files, or those of a GitHub Actions run on a fresh Windows machine that names its run:
owner's decision 2026-12-23, ADR-018 decision 24; every threshold and condition below is the same for both)
  C1  verify_all PASS from a clean install apart from FR-T15-01 and FR-T17-01: every earlier verify_T<n> of this run PASS
      (results/T18/logs), verify_T15 failing on B1 alone and verify_T17 on S2 alone; the page runs measured the app installed from the built installer into a fresh folder;
      and the owner's clean-account run (results/T18/owner/clean_install.json, tools/t18/owner_clean_install.ps1): the built
      installer (same SHA-256) installed into a fresh folder of a user with no app data, no development path in the app's
      environment, the frozen sidecar and the bundled UI in use, every example solved equal to its golden, a PDF exported
  W1  keyboard-only walkthrough with 0 pointer events: open an example -> solve motor -> design -> flight -> PDF, in that order,
      in the installed app: automated (page run, keyboard events only, the in-app recorder counts 0 pointer events) and by the
      owner (results/T18/owner/keyboard_walkthrough.json written by the in-app recorder, 0 pointer events, every step done, the
      PDF kept beside it with its SHA-256)
Page path (UX-PF1, UI-07; measured in the installed app, source "webview2")
  P1  page switch < PAGE_SWITCH_MS on every page of the sidebar (and Diagnostics): first visit and >= LATER_VISITS_MIN later visits
  K1  contrast in all four themes: tools/contrast_check.py PASS (every token pair, every accent), and on every page in each theme
      the rendered text has >= TEXT_CONTRAST:1 and input, button and table outlines >= LINE_CONTRAST:1 against the background
      actually behind them (>= CONTRAST_SAMPLES_MIN samples per theme)
  N1  full offline check (PLAN 4.3, 8.14; the WebView2 runtime may have changed): tools/offline_check.ps1 -Task T18 with
      tools/t18/tour_T18.ps1 (the shipped app tours every page, opens an example, solves it and exports a PDF): 0 app network
      events and 0 DNS queries outside the named exceptions (EX-01, EX-02), loopback seen, a default route up, the WebView2
      runtime version recorded, the tour finished without errors; docs/offline.md names the same runtime version
  U1  page run: every T18 ID and every P1 ID the earlier page runs did not cover has >= 1 assertion and none failed; 0 console
      errors; >= SHOTS_MIN screenshots on disk in all four themes (the owner approves them)
Coverage, files, release
  M1  every P1 ID of PLAN 12 scheduled up to T18 has a passing test or screenshot assertion (tools/t18/p1_matrix.py over PLAN 12,
      the e2e records of T5..T18 and the test and verify records of this run); none missing
  M2  MOT-07, the ThrustCurve.org motor database shipped in v0.1.0 with ThrustCurve.org's written permission (owner's decision
      2026-11-28; ADR-010 amendment 2, ADR-018 decision 21; added at that decision, tightens, loosens nothing):
      results/T18/tcbundle.json (laptop) built or kept a snapshot that passes tools/packaging/thrustcurve_bundle.py's check
      (every file's sha256 against ThrustCurve's manifest, index records = BUNDLE.json, licence classes PD/free/other/unknown
      only and summing to the files, the permission text hashed and free of e-mail addresses), with at least as many files
      as the laptop's own T10 download (results/T10/library.json: the whole database, not a part of it); the built sidecar
      holds that same snapshot (results/T18/installer.json tc_snapshot: its check passes, BUNDLE.json's sha256 equal); the
      build's licence list has the "ThrustCurve.org motor database" row "with ThrustCurve.org's written permission";
      the page run (webview2) has every MOT-07 assertion passing, its snapshot count equal to the build's, Online data off;
      and the owner's clean account (no download there) lists the snapshot in full and flies a motor from it, kept in the
      project as ThrustCurve data with its licence class
  B1  old project files open and save byte-identical (engine/tests/data/projects, the T13..T17 projects, the five examples:
      >= PROJECT_FILES_MIN files); a project opened from Home's recent list saves byte-identical
  R1  competitive check (KICKOFF Part F item 11) for v0.1: docs/competitive_v0.1.md has the L1/L2 flyer, L3 flyer and student
      team jobs (>= JOBS_MIN each), each with faster/equal/slower than OpenRocket and how it was measured; no "slower" for an
      L1/L2 job unless it records the owner's decision on it, with its date ("owner's decision (YYYY-MM-DD): ...")
  R2  release: CHANGELOG has a v0.1.0 section that lists every accepted known failure, FR-T15-01 and FR-T17-01 (or says it
      was cleared); APP_VERSION and the shell's
      versions (tauri.conf.json, Cargo.toml, Cargo.lock) are the same. A later version than 0.1.0 has a section of its own in the
      CHANGELOG, which lists every known failure accepted by then (RELEASE_FAILURES); ADR-018 Accepted
  Q1  carry-overs: run_T18's env stage refreshes the build venv (run_T2 -Stage venv); run_T6's t2measure fix kept; run_T18's
      verify stage accepts exactly FR-T15-01 (verify_T15 on B1 alone) and FR-T17-01 (verify_T17 on S2 alone; owner's decision
      2026-11-27), verify_all on those two scripts alone, and writes
      logs/known_failures.json; no check changed or skipped
  Q2  what T17 added is counted in the release (added at the T18 rebase onto main, 2026-11-27; tightens, loosens nothing):
      reportlab at the pin in engine/requirements.txt (5.0.1) in the built sidecar's licence list (results/T2/logs/licences.json)
      and in About with its full text; KaTeX at the vendored version (app/ui/shell/vendor/manifest.json, 0.19.1) in About with
      its full text; PROJECT_BODY = 64 MiB on /v1/diff, /v1/reports/preview and /v1/reports/export, and the page run exported
      a PDF through them; the PAPER_TOKENS --paper-* tokens in tokens.css's base :root and the report preview's text on that
      paper measured in all four themes (>= PAPER_SAMPLES_MIN texts each, every one >= TEXT_CONTRAST); run_T11.py's console
      output reconfigured with errors="replace" and run_T18 runs run_T11
  L1  the verify scripts accept only laptop measurements: every measured input of this script carries the laptop, webview2 or
      owner source (or github-actions for the two clean-install files, ADR-018 decision 24), and verify_T18's unit tests show that cloud sources fail every measured check
Code
  X1  no third-party branding in the new UI strings and no address off this computer in their code (PLAN 11.0 rule 7)
  T2  T18 unit tests (test_t18_*.py, tools/t18/test_verify_T18.py): 0 failed, 0 skipped
  H1  results current: results/T18/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T18: PASS" only if all pass.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from measured_on import counts  # noqa: E402

OUT = ROOT / "results" / "T18"

# ---- thresholds and fixed lists (T18 prompt, PLAN 8.6, 8.7, 8.11, 8.12, 8.14, 12; never loosened, PLAN 11.0 rule 4)
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo")
LATER_EXAMPLE_TASKS = ("T20", "T23", "T27")  # T20: the SH-09 hybrid examples (verify_T20 S1); T23: the three-stage one (verify_T23 X2); T27: the two engines (verify_T27 E1); their index entries carry "task"
DIFFICULTIES = ("beginner", "intermediate", "advanced")
VALIDATED_EXAMPLE = "rocketpy-valetudo"
VALIDATED_CASE = "V-FLT-03"
GOLDEN_RTOL = 1e-9                    # QA-01 / PLAN 8.3 "frozen app vs development venv" identity tolerance
GOLDEN_ABS_ZERO = 1e-12               # values this close to zero compare absolutely
GOLDEN_VALUES_MIN = 20                # a golden holds at least this many values
FLIGHT_REL = 0.005                    # T3 F5, T15 R1: published RocketPy numbers, 0.5 %
FLIGHT_QUANTITIES = ("apogee_agl_m", "max_speed_m_s", "apogee_time_s", "rail_exit_speed_m_s", "max_mach")
MARGIN_CAL = 0.1                      # T15 M1, PLAN 8.7: static margin within 0.1 cal
OWN_MOTOR_PREFIXES = ("generic:", "project:solid")
THIRD_PARTY_EXT = (".eng", ".rse", ".csv", ".nc", ".ork", ".rkt", ".ric")   # data files that must not sit in examples/ or ship
EXAMPLE_FILES_OK = re.compile(r"^(index\.json|README\.md|[a-z0-9-]+\.rocketstudio|goldens/[a-z0-9-]+\.json)$")
TUTORIAL_STEPS_MIN = 4
ERROR_REL_EQ = 1e-12                  # the page's error equals the verify result's (same number, read twice)
LANDINGS_MIN = 3
LICENCE_TEXT_MIN = 200                # characters of a licence text (a URL or a one-line name is not a text)
REQUIRED_TEXTS = {                    # (About entry, phrase its text must hold)
    "simplekml": ("GNU LESSER GENERAL PUBLIC LICENSE", "Version 3"),
    "simplekml:gpl": ("GNU GENERAL PUBLIC LICENSE", "Version 3"),
    "openrocket-database": ("Apache License", "Version 2.0"),
    "reportlab": ("Redistribution and use in source and binary forms",),
    "KaTeX": ("Permission is hereby granted, free of charge",),
    "Inter": ("SIL OPEN FONT LICENSE", "Version 1.1"),
    "JetBrains Mono": ("SIL OPEN FONT LICENSE", "Version 1.1"),
}
SOURCE_OFFER_PHRASES = ("source", "simplekml", "1.3.5")
ENGINES_READY_S = 8.0                 # T2 K2 / PLAN 8.11: engines ready <= 8 s
PAGE_SWITCH_MS = 150.0                # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 3
TEXT_CONTRAST = 4.5                   # UX-A1, UI-07, PLAN 8.11
LINE_CONTRAST = 3.0
THEMES = ("dark", "light", "hc-dark", "hc-light")
CONTRAST_SAMPLES_MIN = 200
PAPER_SAMPLES_MIN = 10                # Q2: report preview texts on the --paper-* tokens per theme (T17's preview has ~40)
PROJECT_BODY_MIB = 64                 # Q2: T17's limit for project bodies on the diff and report routes
PROJECT_BODY_ROUTES = ("/v1/diff", "/v1/reports/preview", "/v1/reports/export")
PAPER_TOKENS = ("--paper-bg", "--paper-ink", "--paper-muted", "--paper-rule", "--paper-rule-soft", "--paper-accent",
                "--paper-info-bg", "--paper-warn-ink", "--paper-warn-bg", "--paper-shadow")
SHOTS_MIN = 24
WALK_STEPS = ("open_example", "solve_motor", "design", "flight", "pdf")
PROJECT_FILES_MIN = 10
JOBS_MIN = 3
PERSONAS = ("L1/L2 flyer", "L3 flyer", "Student team")
VERDICTS = ("faster", "equal", "slower")
# FR-T15-01 (owner, 2026-11-18); FR-T17-01: verify_T17 S2 (the owner's timed Simple-mode test) not recorded, accepted by the
# owner (2026-11-27); S2 itself is unchanged. G2 decides whether v0.1.0 ships with them (ADR-018)
KNOWN_FAILURES = {"verify_T15": ["B1"], "verify_T17": ["S2"]}
RELEASE_FAILURES = ("FR-T15-01", "FR-T17-01", "FR-T19-02", "FR-T20-01")      # what the notes of a release after v0.1.0 must name (R2)
EARLIER = tuple(f"verify_T{n}" for n in (0, 1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17))
T18_IDS = ("SH-09", "HLP-03", "HLP-04", "HOME-01", "HOME-02", "HOME-03", "UX-H1", "UX-H2", "UX-H3", "UX-H4", "UX-SE1", "UX-PF1",
           "UI-07", "MOT-07")
TC_LICENCES = ("PD", "free", "other", "unknown")       # M2: ThrustCurve's per-file licence classes (ADR-010)
TC_ROW = "ThrustCurve.org motor database"
SOURCE = "laptop"
UI_SOURCE = "webview2"
OWNER_SOURCE = "owner"
CI_SOURCE = "github-actions"        # the clean install and walkthrough on a fresh GitHub machine (ADR-018 decision 24)
CLEAN_SOURCES = (OWNER_SOURCE, CI_SOURCE)
RUN_HINT = "laptop: tools\\run_T18.ps1 -Stage all"
OWNER_HINT = "the owner: tools\\t18\\owner_clean_install.ps1 on a clean user account (results/T18/summary.md)"
NEW_UI_FILES = ("app/ui/shell/js/pages/misc.js", "app/ui/shell/js/pages/help*.js", "app/ui/shell/js/pages/examples*.js",
                "app/ui/shell/js/walkthrough.js")
BRANDS = re.compile(r"\b(RPL|Engine Workbench|OpenRocket|ShockXRay|AltOS|Google Earth|OpenStreetMap|Mapbox)\b")
BRAND_OK = re.compile(r"\.ork|about|attribution|licen[cs]e|reference|refs?\b|bibliograph|source|validation|cited|RocketPy", re.I)
OFFBOX = re.compile(r"""["'`]\s*(?:https?|wss?)://(?!127\.0\.0\.1|localhost)""", re.I)
NUM_TOKEN = re.compile(r"[−+-]?\d[\d,]*(?:\.\d+)?(?:[eE][−+-]?\d+)?")


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def need(d, what: str, source: str | tuple = SOURCE, hint: str = RUN_HINT):
    sources = (source,) if isinstance(source, str) else source
    if not d:
        return False, f"{what} not measured yet ({hint})"
    if not any(counts(d, s) for s in sources):
        return False, f"{what} measured in {d.get('source')!r}, needs {' or '.join(map(repr, sources))}"
    if d.get("source") == CI_SOURCE and not (d.get("ci") or {}).get("run_id"):
        return False, f"{what} from {CI_SOURCE!r} does not name its run"
    return True, ""


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _fin(x) -> bool:
    return math.isfinite(_num(x))


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def _eng(eng, part: str):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return None, msg
    err = (eng.get("errors") or {}).get(part)
    if err:
        return None, f"{part} crashed in the engine stage: {err}"
    d = eng.get(part)
    if d is None:
        return None, f"engine.json has no {part!r}"
    return d, ""


def rel_close(a, b, rtol: float = GOLDEN_RTOL, zero: float = GOLDEN_ABS_ZERO) -> bool:
    a, b = _num(a), _num(b)
    if not (math.isfinite(a) and math.isfinite(b)):
        return False
    if abs(a) <= zero and abs(b) <= zero:
        return True
    return abs(a - b) <= rtol * max(abs(a), abs(b))


def compare_golden(golden: dict, values: dict) -> dict:
    """Every golden value equal within GOLDEN_RTOL; the same key set (none missing, none new)."""
    g = (golden or {}).get("values") or {}
    v = values or {}
    missing = sorted(set(g) - set(v))
    new = sorted(set(v) - set(g))
    bad, worst, wkey = [], 0.0, None
    for k in sorted(set(g) & set(v)):
        a, b = _num(g[k]), _num(v[k])
        if not rel_close(a, b):
            bad.append(k)
        if math.isfinite(a) and math.isfinite(b) and max(abs(a), abs(b)) > GOLDEN_ABS_ZERO:
            r = abs(a - b) / max(abs(a), abs(b))
            if r > worst:
                worst, wkey = r, k
    return {"n": len(g), "missing": missing, "new": new, "bad": bad, "max_rel": worst, "worst": wkey}


# ----------------------------------------------------------------------------- examples

def _index(root: Path = ROOT):
    p = root / "examples" / "index.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _motor_keys(doc: dict) -> list[str]:
    ml = ((doc.get("modules") or {}).get("motor_library") or {}).get("inputs") or {}
    keys = []
    for c in ml.get("configurations") or []:
        for s in c.get("stages") or []:
            for m in s.get("mounts") or []:
                keys.append(str(m.get("motor")))
    return keys


def e1(root: Path = ROOT):
    probs = []
    ix = _index(root)
    if not ix:
        return False, "examples/index.json missing or not JSON"
    items = {x.get("id"): x for x in ix.get("examples") or []}
    later = {k for k, x in items.items() if k not in EXAMPLES and x.get("task") in LATER_EXAMPLE_TASKS}
    if tuple(sorted(set(items) - later)) != tuple(sorted(EXAMPLES)):
        probs.append(f"examples {sorted(items)} (must be exactly {sorted(EXAMPLES)}, plus later tasks' own examples)")
    for f in sorted((root / "examples").rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            rel = f.relative_to(root / "examples").as_posix()
            if not EXAMPLE_FILES_OK.match(rel):
                probs.append(f"examples/{rel} is not one of ours (index, README, project, golden)")
            if f.suffix.lower() in THIRD_PARTY_EXT:
                probs.append(f"examples/{rel}: a data file of a third-party kind")
    sys.path.insert(0, str(root / "engine"))
    from rocketstudio.io import project_file
    for eid in EXAMPLES:
        x = items.get(eid) or {}
        for k in ("title", "description", "difficulty", "tutorial", "file", "level"):
            if not x.get(k):
                probs.append(f"{eid}: no {k}")
        if x.get("difficulty") and x["difficulty"] not in DIFFICULTIES:
            probs.append(f"{eid}: difficulty {x['difficulty']!r}")
        p = root / "examples" / str(x.get("file") or f"{eid}.rocketstudio")
        if not p.is_file():
            probs.append(f"{eid}: {p.name} missing")
            continue
        try:
            text = p.read_text(encoding="utf-8")
            project_file.loads(text)
            doc = json.loads(text)
        except Exception as exc:  # noqa: BLE001
            probs.append(f"{eid}: does not open ({type(exc).__name__}: {str(exc)[:80]})")
            continue
        if doc.get("results"):
            probs.append(f"{eid}: ships with stored results (it must solve when opened; the golden is separate)")
        keys = _motor_keys(doc)
        if not keys:
            probs.append(f"{eid}: no motor configuration")
        tp = x.get("third_party") or []
        for k in keys:
            if not k.startswith(OWN_MOTOR_PREFIXES):
                if eid != VALIDATED_EXAMPLE:
                    probs.append(f"{eid}: motor {k!r} is not ours")
                elif not any(t.get("what") == "thrust curve" for t in tp):
                    probs.append(f"{eid}: motor {k!r} not cited in index.json third_party")
        if tp and eid != VALIDATED_EXAMPLE:
            probs.append(f"{eid}: third-party data (only the validated flight may carry any)")
        for t in tp:
            if not (t.get("what") and t.get("source") and t.get("licence") and t.get("citation")):
                probs.append(f"{eid}: third-party item without what/source/licence/citation: {t}")
    spec = (root / "app" / "sidecar" / "rocketstudio-sidecar.spec").read_text(encoding="utf-8")
    globs = re.findall(r"""\(\s*ROOT\s*/\s*"validation"\s*/\s*"cases"\s*\)\.r?glob\(\s*["']([^"']+)["']""", spec)
    if any(g != "*/case.yaml" for g in globs) or re.search(r"""\(str\(ROOT\s*/\s*"validation"[^)]*\),""", spec):
        probs.append(f"the spec ships validation data beyond each case's case.yaml and source.md ({globs})")
    if re.search(r"""["'][^"']*\.(eng|rse|nc|csv)["']""", spec):
        probs.append("the sidecar spec names a thrust-curve, drag-table or weather file")
    bf = load("logs/bundle_files.json", root / "results" / "T2") or {}
    bad = [f for f in bf.get("files") or [] if f.replace("\\", "/").split("/")[-1].lower().endswith(THIRD_PARTY_EXT)
           and re.search(r"(^|/)(validation|examples)/", f.replace("\\", "/"))]
    if bad:
        probs.append(f"the built sidecar holds third-party data files: {bad[:3]}")
    if probs:
        return _fail(probs)
    return True, f"{len(EXAMPLES)} examples, ours only (the validated flight's data cited: {VALIDATED_CASE}); no third-party data file in examples/ or the spec"


def e2(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    ex = ui.get("examples") or {}
    probs = []
    listed = set((ui.get("home") or {}).get("examples_listed") or [])
    if not set(EXAMPLES) <= listed:
        probs.append(f"Home lists {sorted(listed)}")
    for eid in EXAMPLES:
        r = ex.get(eid) or {}
        if r.get("opened_from") != "home":
            probs.append(f"{eid}: not opened from Home ({r.get('opened_from')})")
        mods = r.get("modules") or {}
        if not mods:
            probs.append(f"{eid}: no module states")
        bad = {k: v for k, v in mods.items() if v != "solved"}
        if bad:
            probs.append(f"{eid}: not solved {bad}")
        if r.get("errors"):
            probs.append(f"{eid}: errors {r['errors'][:2]}")
    if ui.get("console_errors") != 0:
        probs.append(f"{ui.get('console_errors')} console errors")
    if probs:
        return _fail(probs)
    return True, f"Home lists the {len(EXAMPLES)} examples; each opened from Home and solved end to end in the installed app"


def e3(eng, ui, root: Path = ROOT):
    probs = []
    ex, msg = _eng(eng, "examples")
    if ex is None:
        return False, msg
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    worst = 0.0
    for eid in EXAMPLES:
        g = load(f"goldens/{eid}.json", root / "examples")
        if not g:
            probs.append(f"{eid}: examples/goldens/{eid}.json missing ({RUN_HINT} seeds it once)")
            continue
        if not counts(g, SOURCE):          # the laptop, or a named run on GitHub's Windows machines, which gives the laptop's bits (ADR-018; ADR-037 decision 30)
            probs.append(f"{eid}: golden seeded in {g.get('source')!r}, needs {SOURCE!r}")
        if len(g.get("values") or {}) < GOLDEN_VALUES_MIN:
            probs.append(f"{eid}: golden holds {len(g.get('values') or {})} values (>= {GOLDEN_VALUES_MIN})")
        er = next((x for x in ex if x.get("id") == eid), None)
        ur = (ui.get("examples") or {}).get(eid) or {}
        gsrc = g.get("sources") or {}
        for where, vals, srcs in (("engine stage", (er or {}).get("values"), (er or {}).get("sources")),
                                  ("installed app", ur.get("values"), ur.get("sources"))):
            if not vals:
                probs.append(f"{eid}: no values from the {where}")
                continue
            # the golden, the engine stage and the installed app took their numbers from the same data sources (T18 laptop
            # run 1: the KNSB golden came from the embedded table, the installed app from NASA CEA)
            if srcs is None:
                probs.append(f"{eid} ({where}): no data sources recorded ({RUN_HINT})")
            elif dict(srcs) != dict(gsrc):
                probs.append(f"{eid} ({where}): data sources {dict(srcs)} vs the golden's {dict(gsrc)}")
            c = compare_golden(g, vals)
            worst = max(worst, c["max_rel"])
            if c["missing"] or c["new"] or c["bad"]:
                probs.append(f"{eid} ({where}): {len(c['bad'])} differ (worst {c['worst']} {c['max_rel']:.2e}), "
                             f"{len(c['missing'])} missing, {len(c['new'])} new")
    if probs:
        return _fail(probs)
    return True, f"{len(EXAMPLES)} examples = their goldens in the engine stage and the installed app (worst {worst:.1e} vs {GOLDEN_RTOL:g})"


def e4(eng):
    v, msg = _eng(eng, "validated_flight")
    if v is None:
        return False, msg
    probs = []
    if v.get("case") != VALIDATED_CASE or v.get("example") != VALIDATED_EXAMPLE:
        probs.append(f"case {v.get('case')}/{v.get('example')}, not {VALIDATED_CASE}/{VALIDATED_EXAMPLE}")
    if not v.get("citation"):
        probs.append("no citation")
    ours, pub = v.get("ours") or {}, v.get("published") or {}
    rows = []
    for q in FLIGHT_QUANTITIES:
        a, b = _num(ours.get(q)), _num(pub.get(q))
        if not (math.isfinite(a) and math.isfinite(b) and b != 0):
            probs.append(f"{q}: ours {ours.get(q)} published {pub.get(q)}")
            continue
        r = a / b - 1.0
        rows.append(f"{q} {100 * r:+.3f} %")
        if abs(r) > FLIGHT_REL:
            probs.append(f"{q}: {100 * r:+.3f} % (<= {100 * FLIGHT_REL:g} %)")
    dm = _num(ours.get("static_margin_t0_cal")) - _num(pub.get("static_margin_t0_cal"))
    if not (math.isfinite(dm) and abs(dm) <= MARGIN_CAL):
        probs.append(f"static margin {dm:+.4f} cal (<= {MARGIN_CAL} cal)")
    if probs:
        return _fail(probs)
    return True, f"{VALIDATED_CASE} through our pipeline vs RocketPy's published numbers: " + ", ".join(rows) + f"; margin {dm:+.4f} cal"


def _ui_ids(root: Path) -> set[str]:
    ids = set()
    for f in root.glob("app/ui/shell/js/**/*.js"):
        t = f.read_text(encoding="utf-8")
        ids.update(re.findall(r"""id:\s*["'`]([A-Za-z0-9_-]+)["'`]""", t))
        ids.update(re.findall(r"""h\(["'`][a-z0-9]+#([A-Za-z0-9_-]+)""", t))
        ids.update(re.findall(r"""\.id\s*=\s*["'`]([A-Za-z0-9_-]+)["'`]""", t))
    return ids


def _nav_pages(root: Path) -> set[str]:
    t = (root / "app" / "ui" / "shell" / "js" / "nav.js").read_text(encoding="utf-8")
    m = re.search(r"export const PAGES = \{(.*?)\n\};", t, re.S)
    return set(re.findall(r"""^\s*"?([a-z-]+)"?:\s*\{""", m.group(1), re.M)) if m else set()


def e5(ui, root: Path = ROOT):
    probs = []
    try:
        tut = json.loads((root / "data" / "help" / "tutorials.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, "data/help/tutorials.json missing or not JSON"
    ix = _index(root) or {}
    want = {x.get("id"): x.get("tutorial") for x in ix.get("examples") or []}
    by = {t.get("id"): t for t in tut.get("tutorials") or []}
    pages, ids = _nav_pages(root), _ui_ids(root)
    n_steps = 0
    for eid in EXAMPLES:
        t = by.get(want.get(eid))
        if not t:
            probs.append(f"{eid}: no tutorial {want.get(eid)!r}")
            continue
        if t.get("example") != eid:
            probs.append(f"tutorial {t.get('id')}: example {t.get('example')!r}, not {eid}")
        steps = t.get("steps") or []
        n_steps += len(steps)
        if len(steps) < TUTORIAL_STEPS_MIN:
            probs.append(f"{t.get('id')}: {len(steps)} steps (>= {TUTORIAL_STEPS_MIN})")
        for i, s in enumerate(steps, 1):
            if not s.get("text"):
                probs.append(f"{t.get('id')} step {i}: no text")
            if s.get("page") not in pages:
                probs.append(f"{t.get('id')} step {i}: page {s.get('page')!r} is not a page of the app")
            for c in s.get("controls") or []:
                if c not in ids:
                    probs.append(f"{t.get('id')} step {i}: control #{c} not found in the UI code")
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        probs.append(msg)
    else:
        listed = set((ui.get("help") or {}).get("tutorials_listed") or [])
        if not {want.get(e) for e in EXAMPLES} <= listed:
            probs.append(f"Help lists tutorials {sorted(listed)}")
    if probs:
        return _fail(probs)
    return True, f"{len(EXAMPLES)} tutorials, {n_steps} steps, every page and control found; Help lists them"


# ----------------------------------------------------------------------------- validation page (independent extraction)

def _thresholds(mod: str) -> dict:
    """Constants of an earlier verify script (its own thresholds, read by import, never copied)."""
    sys.path.insert(0, str(ROOT / "tools"))
    m = __import__(mod)
    return {k: getattr(m, k) for k in dir(m) if k.isupper() and isinstance(getattr(m, k), (int, float))}


def expected_rows(root: Path = ROOT) -> dict[str, dict]:
    """Rows the page must show, read here from the result files the verify scripts read: key -> {error, tolerance, status}."""
    rows: dict[str, dict] = {}
    gv = load("logs/golden_verify.json", root / "results" / "T5") or {}
    for c in gv.get("cases") or []:
        ref = c.get("reference") or {}
        if not c.get("ran"):
            continue
        tol_ratio = _num(ref.get("worst_ratio"))
        rows[f"{c['id']}"] = {"error_ratio": tol_ratio, "status": "pass" if ref.get("status") == "pass" else "fail"}
    t3 = load("metrics.json", root / "results" / "T3") or {}
    th = t3.get("thresholds") or {}
    for r in t3.get("analytic") or []:
        rows[f"{r['id']}|{r.get('engine')}|{r['quantity']}"] = {"error": abs(_num(r.get("rel_err"))), "tolerance": _num(th.get("analytic_rel"))}
    for r in t3.get("wrapper") or []:
        rows[f"{r['id']}|published|{r['quantity']}"] = {"error": abs(_num(r.get("rel_vs_published"))), "tolerance": _num(th.get("wrapper_rel"))}
    for r in t3.get("measured") or []:
        tol = _num(th.get("bella_lui_measured_rel")) if r["id"] == "V-FLT-01" else None
        rows[f"{r['id']}|measured|{r['quantity']}"] = {"error": abs(_num(r.get("rel_err"))), "tolerance": tol}
    for r in t3.get("set") or []:
        rows[f"{r['id']}|3dof"] = {"error": abs(_num(r.get("rel_err"))), "tolerance": _num(th.get("set_rel"))}
    t12 = load("engine.json", root / "results" / "T12") or {}
    tir = _thresholds("verify_T12").get("TIR33_TOL")
    for r in ((t12.get("barrowman_example") or {}).get("rows") or []):
        rows[f"V-AERO-01|{r['example']}"] = {"error": abs(_num(r.get("err_rel_length"))), "tolerance": tir}
    lift = getattr(__import__("verify_T12"), "FIN_LIFT_TOL", {})
    for r in ((t12.get("fin_lift") or {}).get("rows") or []):
        rows[f"V-AERO-05|{r['kind']}|{r['name']}|{r['mach']}"] = {"error": abs(_num(r.get("rel"))), "tolerance": lift.get(r["kind"]) if r.get("judged") else None}
    t14 = load("engine.json", root / "results" / "T14") or {}
    for r in ((t14.get("worked") or {}).get("rows") or []):
        key = f"{r['case']}|{r['example']}|{r['quantity']}"
        if r.get("check") == "bracket":
            rows[key] = {"bracket": [_num(r.get("lo")), _num(r.get("hi"))], "ours": _num(r.get("ours"))}
        else:
            rows[key] = {"error": abs(_num(r.get("rel_err"))), "tolerance": 0.005}
    c11 = load("cert05.json", root / "results" / "T11") or {}
    t11 = _thresholds("verify_T11")
    for r in c11.get("rows") or []:
        for part in ("structure", "launch"):
            d = r.get(part) or {}
            base = f"CERT-05|{r.get('file')}|{part}"
            rows[f"{base}|mass"] = {"error": abs(_num(d.get("mass_rel"))), "tolerance": t11.get("MASS_TOL")}
            rows[f"{base}|cg"] = {"error": abs(_num(d.get("cg_rel_length"))), "tolerance": t11.get("CG_TOL")}
    c12 = load("cert05.json", root / "results" / "T12") or {}
    t12c = _thresholds("verify_T12")
    for r in c12.get("rows") or []:
        base = f"CERT-05|{r.get('file')}|{r.get('config_name') or r.get('config')}"
        rows[f"{base}|cp"] = {"error": abs(_num(r.get("cp_rel_length"))), "tolerance": t12c.get("CP_TOL")}
        rows[f"{base}|margin"] = {"error": abs(_num(r.get("margin_diff_cal"))), "tolerance": t12c.get("MARGIN_TOL")}
    for r in ballistic_now(root):
        tol = _thresholds("verify_T15").get("BALLISTIC_TOL")
        rows[f"FR-T15-01|{r.get('case')}"] = {"error": abs(_num(r.get("rel"))), "tolerance": tol, "status": "pass" if abs(_num(r.get("rel"))) <= tol else "known failure"}
    return rows


def ballistic_now(root: Path) -> list:
    """verify_T15 B1's two rockets as last measured: T32a flew them again with RocketPy 1.14.0 (its R1), which closed FR-T15-01; before that, T15's own."""
    t32a = ((load("engine.json", root / "results" / "T32a") or {}).get("rocketpy") or {}).get("ballistic")
    return t32a or ((load("engine.json", root / "results" / "T15") or {}).get("ballistic") or {}).get("rows") or []


def v1(eng, root: Path = ROOT):
    page, msg = _eng(eng, "validation_page")
    if page is None:
        return False, msg
    probs = []
    rows = page.get("rows") or []
    by = {r.get("key"): r for r in rows}
    cases = sorted(p.name for p in (root / "validation" / "cases").iterdir() if (p / "case.yaml").is_file())
    shown_cases = {r.get("case") for r in rows}
    miss = [c for c in cases if c not in shown_cases]
    if miss:
        probs.append(f"cases not on the page: {miss[:6]}")
    if not any(str(k).startswith("CERT-05|") for k in by):
        probs.append("no CERT-05 .ork rows")
    fr = [r for r in rows if r.get("case") == "FR-T15-01"]
    if not fr:
        probs.append("FR-T15-01: the two rockets without a parachute are not on the page")
    for r in rows:
        for k in ("source", "quantity", "reference", "ours", "status"):
            if r.get(k) in (None, ""):
                probs.append(f"{r.get('key')}: no {k}")
        if r.get("status") == "pass" and _fin(r.get("error")) and _fin(r.get("tolerance")) and _num(r["error"]) > _num(r["tolerance"]):
            probs.append(f"{r.get('key')}: pass with error {r['error']} over {r['tolerance']}")
    exp = expected_rows(root)
    n = 0
    for k, e in exp.items():
        r = by.get(k)
        if r is None:
            probs.append(f"row {k} missing")
            continue
        n += 1
        for f in ("error", "tolerance", "error_ratio"):
            if f in e and e[f] is not None:
                if not _fin(e[f]) and r.get(f) is None:
                    continue                            # no number in the result file, none on the page
                if not rel_close(r.get(f), e[f], ERROR_REL_EQ, 1e-300):
                    probs.append(f"{k}: {f} {r.get(f)} vs verify results {e[f]}")
        if "bracket" in e:
            if [_num(x) for x in r.get("bracket") or []] != e["bracket"] or not rel_close(r.get("ours"), e["ours"], ERROR_REL_EQ, 1e-300):
                probs.append(f"{k}: bracket/ours differ from the verify results")
        if e.get("status") and r.get("status") != e["status"]:
            probs.append(f"{k}: status {r.get('status')} vs {e['status']}")
    if probs:
        return _fail(probs)
    return True, f"{len(cases)} cases, {len(rows)} rows (CERT-05 .ork table, FR-T15-01 {fr[0].get('status')}); {n} errors/tolerances = the verify results"


def v2(eng, ui):
    page, msg = _eng(eng, "validation_page")
    if page is None:
        return False, msg
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    v = ui.get("validation") or {}
    probs = []
    shown = {r.get("key"): r for r in v.get("rows") or []}
    for r in page.get("rows") or []:
        s = shown.get(r.get("key"))
        if s is None:
            probs.append(f"{r.get('key')} not on the page")
        elif (r.get("error_text") or "") and r.get("error_text") not in (s.get("text") or ""):
            probs.append(f"{r.get('key')}: page shows {s.get('text')!r:.80}, model error {r.get('error_text')!r}")
    lands = v.get("landings") or []
    good = [x for x in lands if x.get("landed") and x.get("case") and x.get("focused_case") == x.get("case")]
    if len(good) < LANDINGS_MIN:
        probs.append(f"{len(good)} credibility badges landed on their case (>= {LANDINGS_MIN}): {lands[:2]}")
    if probs:
        return _fail(probs)
    return True, f"{len(page.get('rows') or [])} rows on the page with the model's errors; {len(good)} badges landed on their case"


# ----------------------------------------------------------------------------- About

def _licences_md(root: Path) -> str:
    return (root / "docs" / "licences.md").read_text(encoding="utf-8").lower()


def _norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def a1(eng, root: Path = ROOT):
    ab, msg = _eng(eng, "about")
    if ab is None:
        return False, msg
    probs = []
    entries = {_norm_name(e.get("name")): e for e in ab.get("entries") or []}
    md = _licences_md(root)
    md_norm = _norm_name(md)
    need_names: list[tuple[str, str]] = []
    lj = load("logs/licences.json", root / "results" / "T2") or {}
    for r in lj.get("rows") or []:
        need_names.append(("python", r.get("name")))
    vm = json.loads((root / "app" / "ui" / "shell" / "vendor" / "manifest.json").read_text(encoding="utf-8"))
    for p in vm.get("packages") or []:
        if "not in the installer" not in str(p.get("use", "")) and "benchmark" not in str(p.get("use", "")):
            need_names.append(("ui", p.get("name")))
    need_names += [("font", "Inter"), ("font", "JetBrains Mono"), ("data", "openrocket-database")]
    cj = load("logs/crates.json", root / "results" / "T2") or {}
    if not cj.get("crates"):
        probs.append(f"results/T2/logs/crates.json has no crates (the Rust side of the shell; {RUN_HINT})")
    for c in cj.get("crates") or []:
        need_names.append(("rust", c.get("name")))
    if not lj.get("rows"):
        probs.append("results/T2/logs/licences.json has no rows")
    for kind, name in need_names:
        e = entries.get(_norm_name(name))
        if not e:
            probs.append(f"About has no {kind} entry {name!r}")
            continue
        if len(e.get("text") or "") < LICENCE_TEXT_MIN:
            probs.append(f"{name}: licence text {len(e.get('text') or '')} characters (>= {LICENCE_TEXT_MIN})")
        fam = _norm_name(e.get("family") or "")
        if kind in ("python", "ui", "font", "data") and _norm_name(name) not in md_norm and (not fam or fam not in md_norm):
            probs.append(f"{name}: no docs/licences.md row (by name or family)")
    if probs:
        return _fail(probs)
    counts = {}
    for k, _ in need_names:
        counts[k] = counts.get(k, 0) + 1
    return True, "About: a full licence text for " + ", ".join(f"{v} {k}" for k, v in counts.items()) + "; every one in docs/licences.md"


def a2(eng, root: Path = ROOT):
    ab, msg = _eng(eng, "about")
    if ab is None:
        return False, msg
    probs = []
    entries = {_norm_name(e.get("name")): e for e in ab.get("entries") or []}
    for key, phrases in REQUIRED_TEXTS.items():
        name, _, part = key.partition(":")
        e = entries.get(_norm_name(name)) or {}
        texts = [e.get("text") or ""] + [x.get("text") or "" for x in e.get("extra_texts") or []]
        hit = [t for t in texts if all(p.lower() in t.lower() for p in phrases)]
        if not hit:
            probs.append(f"{name}{' (' + part + ')' if part else ''}: no text holding {phrases}")
    sk = entries.get("simplekml") or {}
    offer = (sk.get("source_offer") or "").lower()
    if not all(p.lower() in offer for p in SOURCE_OFFER_PHRASES):
        probs.append(f"simplekml source offer missing or incomplete: {offer[:80]!r}")
    od = entries.get(_norm_name("openrocket-database")) or {}
    if not od.get("notices"):
        probs.append("openrocket-database: no notices (README / file headers)")
    spec = (root / "app" / "sidecar" / "rocketstudio-sidecar.spec").read_text(encoding="utf-8")
    if not re.search(r"module_collection_mode\s*=\s*\{[^}]*['\"]simplekml['\"]\s*:\s*['\"]py['\"]", spec):
        probs.append("the spec does not ship simplekml as replaceable source (module_collection_mode 'py')")
    if probs:
        return _fail(probs)
    return True, "simplekml LGPL-3.0 + GPL-3.0 texts and source offer (shipped as replaceable source); openrocket-database Apache-2.0 with notices; reportlab, KaTeX, Inter, JetBrains Mono"


def a3(eng, ui, root: Path = ROOT):
    ab, msg = _eng(eng, "about")
    if ab is None:
        return False, msg
    probs = []
    sys.path.insert(0, str(ROOT / "tools"))
    sys.path.insert(0, str(ROOT / "engine"))
    from verify_T17 import about_static     # the T17 K2 rule (About vs docs/offline.md, word for word), reused, not copied
    probs += about_static(root)
    if ab.get("network_exceptions") != __import__("rocketstudio.help.content", fromlist=["about"]).about().get("network_exceptions"):
        probs.append("the About model's network exceptions are not the help's About (T17)")
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        probs.append(msg)
    else:
        shown = set(_norm_name(x) for x in (ui.get("about") or {}).get("entries_shown") or [])
        miss = [e.get("name") for e in ab.get("entries") or [] if _norm_name(e.get("name")) not in shown]
        if miss:
            probs.append(f"About in the app misses {miss[:4]}")
        if not (ui.get("about") or {}).get("exceptions_shown"):
            probs.append("the installed app's About shows no EX-01/EX-02 table")
    if probs:
        return _fail(probs)
    return True, f"EX-01/EX-02 disclosure = docs/offline.md; {len(ab.get('entries') or [])} licence entries shown in the installed app"


# ----------------------------------------------------------------------------- Home and Settings

def h1(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    hm, st = ui.get("home") or {}, ui.get("settings") or {}
    probs = []
    if not hm.get("engine_badges") or not hm.get("offline_ready"):
        probs.append(f"Home badges {hm.get('engine_badges')} offline {hm.get('offline_ready')}")
    if not hm.get("recent_listed_saved") or not hm.get("recent_opened"):
        probs.append(f"recent projects: listed {hm.get('recent_listed_saved')}, opened {hm.get('recent_opened')}")
    cards = hm.get("example_cards") or []
    if len([c for c in cards if c.get("description") and c.get("difficulty")]) < len(EXAMPLES):
        probs.append(f"{len(cards)} example cards with description and difficulty (>= {len(EXAMPLES)})")
    for k in ("units", "theme", "online_data", "safety_limits"):
        r = st.get(k) or {}
        if not (r.get("changed") and r.get("persisted")):
            probs.append(f"Settings {k}: changed {r.get('changed')}, persisted {r.get('persisted')}")
    if probs:
        return _fail(probs)
    return True, f"Home: engine badges, Offline ready, recent projects, {len(cards)} example cards; Settings: units, theme, online data, safety limits"


# ----------------------------------------------------------------------------- installer and first run

def runtime_imports(root: Path = ROOT) -> set[str]:
    """Third-party top-level modules imported anywhere in engine/rocketstudio (lazy imports included)."""
    std = set(sys.stdlib_module_names)
    out: set[str] = set()
    for f in (root / "engine" / "rocketstudio").rglob("*.py"):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for n in ast.walk(tree):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                    ([n.module] if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module else [])
            for nm in names:
                top = nm.split(".")[0]
                if top not in std and top != "rocketstudio":
                    out.add(top)
    return out


def i1(first, root: Path = ROOT):
    probs = []
    conf = json.loads((root / "app" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    nsis = (((conf.get("bundle") or {}).get("windows") or {}).get("nsis") or {})
    hook = nsis.get("installerHooks")
    ht = ""
    if not hook:
        probs.append("tauri.conf.json bundle.windows.nsis.installerHooks not set")
    else:
        hp = (root / "app" / "src-tauri" / hook).resolve()
        ht = hp.read_text(encoding="utf-8") if hp.is_file() else ""
        if not re.search(r"!macro\s+NSIS_HOOK_POSTINSTALL(.*?)!macroend", ht, re.S):
            probs.append(f"{hook}: no NSIS_HOOK_POSTINSTALL")
        elif "--warmup" not in ht or conf.get("identifier", "#") not in ht:
            probs.append(f"{hook}: the post-install step does not run --warmup with the app's data folder ({conf.get('identifier')})")
    main = (root / "engine" / "rocketstudio" / "api" / "main.py").read_text(encoding="utf-8")
    if "--warmup" not in main:
        probs.append("the sidecar has no --warmup")
    ok, msg = need(first, "firstrun.json")
    if not ok:
        probs.append(msg)
    else:
        w = first.get("warmup") or {}
        if w.get("ran_at") != "install":
            probs.append(f"warm-up ran at {w.get('ran_at')!r}, not at install")
        if not w.get("font_cache_files"):
            probs.append("no matplotlib font cache after install")
        if w.get("failed"):
            probs.append(f"warm-up imports failed: {w['failed'][:3]}")
        if not (_fin(w.get("seconds")) and _num(w.get("seconds")) > 0):
            probs.append("warm-up time not recorded")
    if probs:
        return _fail(probs)
    return True, f"NSIS post-install runs --warmup; font cache built at install ({len(first['warmup']['font_cache_files'])} files, {_num(first['warmup']['seconds']):.1f} s)"


def i2(root: Path = ROOT):
    probs = []
    want = runtime_imports(root)
    probe = load("logs/probe_modules.json", root / "results" / "T2") or {}
    mods = {m.split(".")[0] for m in probe.get("modules") or []}
    if not mods:
        probs.append(f"results/T2/logs/probe_modules.json missing ({RUN_HINT})")
    miss = sorted(want - mods)
    if mods and miss:
        probs.append(f"imported by the engine but not in the probe: {miss}")
    lj = load("logs/licences.json", root / "results" / "T2") or {}
    bundled = {m for r in lj.get("rows") or [] for m in r.get("modules") or []}
    missb = sorted(m for m in want if m not in bundled)
    if lj and missb:
        probs.append(f"no bundled distribution for: {missb}")
    rt = root / "tools" / "packaging" / "runtime_imports.py"
    spec = (root / "app" / "sidecar" / "rocketstudio-sidecar.spec").read_text(encoding="utf-8")
    if not rt.is_file() or "runtime_imports" not in spec or not re.search(r"raise SystemExit\([^)]*runtime", spec):
        probs.append("the spec does not stop the build on a runtime import missing from the probe (tools/packaging/runtime_imports.py)")
    chk = load("logs/spec_runtime_imports.json", root / "results" / "T2") or {}
    if chk.get("missing") or not chk.get("checked"):
        probs.append(f"the build's runtime-import check: {chk or 'not recorded'}")
    if probs:
        return _fail(probs)
    return True, f"{len(want)} runtime imports ({', '.join(sorted(want))}) all in the probe and the bundle; the spec stops on a missing one"


def i3(first, owner):
    probs, got = [], []
    ok, msg = need(first, "firstrun.json")
    if not ok:
        probs.append(msg)
    else:
        if not (first.get("fresh_folder") and first.get("app_data_absent")):
            probs.append(f"not a fresh install (fresh folder {first.get('fresh_folder')}, app data absent {first.get('app_data_absent')})")
        r = first.get("engines_ready_s") or {}
        if not r:
            probs.append("no engine ready times")
        for k, v in r.items():
            got.append(f"{k} {_num(v):.2f} s")
            if not (_fin(v) and _num(v) <= ENGINES_READY_S):
                probs.append(f"laptop first launch: {k} ready {v} s (<= {ENGINES_READY_S:g})")
    ok, msg = need(owner, "owner/clean_install.json", CLEAN_SOURCES, OWNER_HINT)
    if not ok:
        probs.append(msg)
    else:
        r = owner.get("engines_ready_s") or {}
        if not r:
            probs.append("owner: no engine ready times")
        for k, v in r.items():
            got.append(f"owner {k} {_num(v):.2f} s")
            if not (_fin(v) and _num(v) <= ENGINES_READY_S):
                probs.append(f"owner's clean account first launch: {k} ready {v} s (<= {ENGINES_READY_S:g})")
    if probs:
        return _fail(probs)
    return True, "first launch after a fresh install: " + ", ".join(got) + f" (<= {ENGINES_READY_S:g} s)"


# ----------------------------------------------------------------------------- clean install, walkthrough

def _verify_final(log: Path) -> tuple[str | None, set[str]]:
    if not log.is_file():
        return None, set()
    final, failed = None, set()
    for ln in log.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\[FAIL\]\s+(\S+)", ln)
        if m:
            failed.add(m.group(1))
        m2 = re.match(r"^verify_T\d+: (PASS|FAIL)", ln.strip())
        if m2:
            final = m2.group(1)
    return final, failed


def c1(owner, inst, root: Path = ROOT, logs: Path | None = None):
    logs = logs or OUT / "logs"
    probs = []
    for v in EARLIER:
        if not (root / "tools" / f"{v}.py").is_file():
            continue
        final, failed = _verify_final(logs / f"{v}.log")
        if final is None:
            probs.append(f"{v}: not run in this run's verify stage ({RUN_HINT})")
        elif final == "FAIL" and not (v in KNOWN_FAILURES and failed and failed == set(KNOWN_FAILURES[v])):
            probs.append(f"{v}: FAIL on {sorted(failed)}")
    ok, msg = need(inst, "installer.json")
    if not ok:
        probs.append(msg)
    elif not (inst.get("fresh_folder") and inst.get("sha256")):
        probs.append("the page runs' install was not into a fresh folder from the built installer")
    ok, msg = need(owner, "owner/clean_install.json", CLEAN_SOURCES, OWNER_HINT)
    if not ok:
        probs.append(msg)
    else:
        if inst and owner.get("installer_sha256") != inst.get("sha256"):
            probs.append("the owner installed another installer than the one built (SHA-256 differs)")
        if not owner.get("app_data_absent_before") or not owner.get("fresh_folder"):
            probs.append("owner: not a clean account / fresh folder")
        if owner.get("dev_paths_in_env"):
            probs.append(f"owner: development paths in the app's environment {owner['dev_paths_in_env'][:2]}")
        if not (owner.get("sidecar_frozen") and owner.get("ui_bundled")):
            probs.append("owner: the app did not run its frozen sidecar and bundled UI")
        ex = owner.get("examples") or {}
        bad = [e for e in EXAMPLES if not (ex.get(e) or {}).get("equal_golden")]
        if bad:
            probs.append(f"owner: examples not equal to their goldens: {bad}")
        if not owner.get("pdf_sha256"):
            probs.append("owner: no PDF exported")
        from run_T18 import code_hash
        if owner.get("code_hash") != code_hash():
            probs.append("owner: the clean-install run is for other code (code hash)")
    if probs:
        return _fail(probs)
    return True, f"every earlier verify PASS in this run apart from FR-T15-01 and FR-T17-01; clean machine or account ({owner.get('source')}): built installer, fresh folder, no dev path, {len(EXAMPLES)} examples = goldens, PDF"


def w1(ui, walk):
    probs = []
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        probs.append(msg)
    else:
        k = ui.get("keyboard") or {}
        if k.get("pointer_events") != 0:
            probs.append(f"automated walkthrough: {k.get('pointer_events')} pointer events")
        if list(k.get("steps_done") or []) != list(WALK_STEPS):
            probs.append(f"automated walkthrough steps {k.get('steps_done')}")
        if not k.get("pdf_exported"):
            probs.append("automated walkthrough exported no PDF")
    ok, msg = need(walk, "owner/keyboard_walkthrough.json", CLEAN_SOURCES, OWNER_HINT)
    if not ok:
        probs.append(msg)
    else:
        if walk.get("pointer_events") != 0:
            probs.append(f"owner walkthrough: {walk.get('pointer_events')} pointer events")
        if list(walk.get("steps_done") or []) != list(WALK_STEPS):
            probs.append(f"owner walkthrough steps {walk.get('steps_done')}")
        pdf = OUT / "owner" / str(walk.get("pdf") or "-")
        if not pdf.is_file() or hashlib.sha256(pdf.read_bytes()).hexdigest() != walk.get("pdf_sha256"):
            probs.append("owner walkthrough: the PDF is not kept beside the record (or its SHA-256 differs)")
    if probs:
        return _fail(probs)
    return True, f"keyboard only, 0 pointer events, {' -> '.join(WALK_STEPS)}: automated ({ui.get('source')}), and on a clean machine or account ({walk.get('source')})"


# ----------------------------------------------------------------------------- page path

def all_pages(root: Path = ROOT) -> list[str]:
    t = (root / "app" / "ui" / "shell" / "js" / "nav.js").read_text(encoding="utf-8")
    m = re.search(r"export const GROUPS = \[(.*?)\n\];", t, re.S)
    pages = re.findall(r'"([a-z-]+)"', " ".join(re.findall(r"items: \[([^\]]*)\]", m.group(1)))) if m else []
    return pages + ["diagnostics"]


def p1(ui, root: Path = ROOT):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    ps = (ui.get("perf") or {}).get("page_switch") or {}
    probs, worst = [], 0.0
    pages = all_pages(root)
    for page in pages:
        d = ps.get(page) or {}
        first, rest = _num(d.get("first_ms")), [_num(x) for x in d.get("later_ms") or []]
        if not (math.isfinite(first) and first < PAGE_SWITCH_MS):
            probs.append(f"{page}: first visit {first:.1f} ms (< {PAGE_SWITCH_MS:g})")
        if len(rest) < LATER_VISITS_MIN:
            probs.append(f"{page}: {len(rest)} later visits (>= {LATER_VISITS_MIN})")
        elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in rest):
            probs.append(f"{page}: later worst {max(rest):.1f} ms (< {PAGE_SWITCH_MS:g})")
        if math.isfinite(first):
            worst = max([worst, first] + [x for x in rest if math.isfinite(x)])
    if probs:
        return _fail(probs)
    return True, f"{len(pages)} pages, first and later visits worst {worst:.1f} ms vs < {PAGE_SWITCH_MS:g} ms"


def k1(ui, root: Path = ROOT):
    probs = []
    p = subprocess.run([sys.executable, str(root / "tools" / "contrast_check.py")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=str(root))
    if p.returncode != 0 or "contrast_check: PASS" not in p.stdout:
        probs.append("tools/contrast_check.py: " + (p.stdout.strip().splitlines() or ["no output"])[-1])
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        probs.append(msg)
        return _fail(probs)
    c = ui.get("contrast") or {}
    worst = {}
    for th in THEMES:
        d = c.get(th) or {}
        n = int(_num(d.get("samples"))) if _fin(d.get("samples")) else 0
        if n < CONTRAST_SAMPLES_MIN:
            probs.append(f"{th}: {n} rendered samples (>= {CONTRAST_SAMPLES_MIN})")
        miss = [pg for pg in all_pages(root) if pg not in (d.get("pages") or [])]
        if miss:
            probs.append(f"{th}: pages not sampled {miss[:4]}")
        wt, wl = _num(d.get("worst_text")), _num(d.get("worst_line"))
        if not (math.isfinite(wt) and wt >= TEXT_CONTRAST):
            probs.append(f"{th}: text {wt:.2f}:1 ({(d.get('worst_text_where') or '')[:70]})")
        if not (math.isfinite(wl) and wl >= LINE_CONTRAST):
            probs.append(f"{th}: outline {wl:.2f}:1 ({(d.get('worst_line_where') or '')[:70]})")
        worst[th] = (wt, wl)
    if probs:
        return _fail(probs)
    return True, "tokens PASS; rendered worst text/outline " + ", ".join(f"{k} {a:.2f}/{b:.2f}" for k, (a, b) in worst.items())


def n1(cap, tour, root: Path = ROOT):
    probs = []
    if not cap:
        return False, f"capture of the tour not made ({RUN_HINT})"
    if cap.get("task") != "T18" or cap.get("mode") != "app":
        probs.append(f"capture {cap.get('task')}/{cap.get('mode')}, not T18/app")
    if cap.get("etw_ok") is not True:
        probs.append("ETW capture did not run")
    if _num(cap.get("app_events_not_excepted")) != 0 or _num(cap.get("app_dns_not_excepted")) != 0:
        probs.append(f"{cap.get('app_events_not_excepted')} app network events and {cap.get('app_dns_not_excepted')} DNS queries outside "
                     "the named exceptions: " + str([a.get("address") for a in cap.get("app_remote_addresses") or []][:3]))
    if not _num(cap.get("app_events_loopback")) > 0:
        probs.append("no loopback traffic seen (attribution unproven)")
    if not _num((cap.get("network") or {}).get("default_routes")) >= 1:
        probs.append("no default route during the capture")
    t = (tour or {}).get("tour") or {}
    miss = [p for p in all_pages(root) if p not in (t.get("pages") or [])]
    if miss:
        probs.append("the tour did not open " + ", ".join(miss[:5]))
    for k in ("example_opened", "solved", "pdf_exported", "walkthrough"):
        if not t.get(k):
            probs.append(f"the tour: {k} not done")
    if t.get("errors"):
        probs.append(f"tour errors: {t['errors'][:2]}")
    wv = (tour or {}).get("webview2_version") or cap.get("webview2_version")
    if not wv:
        probs.append("WebView2 runtime version not recorded")
    elif wv not in (root / "docs" / "offline.md").read_text(encoding="utf-8"):
        probs.append(f"docs/offline.md does not name the WebView2 runtime {wv} of this capture")
    if probs:
        return _fail(probs)
    return True, (f"0 app network events, 0 DNS outside EX-01/EX-02; {cap.get('app_events_loopback')} loopback; every page, example "
                  f"solved, walkthrough and PDF in the tour; WebView2 {wv}")


def u1(ui, out: Path = OUT, extra_ids: tuple[str, ...] = ()):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    cov = ui.get("coverage") or {}
    probs = []
    for i in tuple(T18_IDS) + tuple(extra_ids):
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(not x.get("ok") for x in a):
            probs.append(f"{i}: " + "; ".join(str(x.get("name"))[:60] for x in a if not x.get("ok"))[:120])
    if ui.get("console_errors") != 0:
        probs.append(f"{ui.get('console_errors')} console errors")
    shots = [s for s in ui.get("screenshots") or [] if (out / "ui" / str(s.get("file"))).is_file()]
    if len(shots) < SHOTS_MIN:
        probs.append(f"{len(shots)} screenshots on disk (>= {SHOTS_MIN})")
    themes = {s.get("theme") for s in shots}
    if not set(THEMES) <= themes:
        probs.append(f"screenshot themes {sorted(t for t in themes if t)}")
    if probs:
        return _fail(probs)
    n = len(T18_IDS) + len(extra_ids)
    return True, f"{n} IDs, {sum(len(cov.get(i) or []) for i in tuple(T18_IDS) + tuple(extra_ids))} assertions, 0 failed; 0 console errors; {len(shots)} screenshots"


# ----------------------------------------------------------------------------- coverage, files, release

def m1(root: Path = ROOT, logs: Path | None = None):
    sys.path.insert(0, str(root / "tools" / "t18"))
    import p1_matrix
    m = p1_matrix.matrix(root, logs)
    (OUT).mkdir(parents=True, exist_ok=True)
    (OUT / "p1_matrix.json").write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
    if m["missing"]:
        return False, f"{len(m['missing'])} of {m['p1_ids']} P1 IDs without a passing test or screenshot assertion: {' '.join(m['missing'][:12])}"
    return True, f"{m['p1_ids']} P1 IDs (PLAN 12, scheduled <= T18), each with a passing test or assertion (results/T18/p1_matrix.json)"


def m2(tcb, inst, ui, owner, root: Path = ROOT):
    probs, got = [], []
    ok, msg = need(tcb, "tcbundle.json")
    if not ok:
        probs.append(msg + " (the owner's permission file: results/T18/summary.md)")
        tcb = None
    else:
        chk = tcb.get("check") or {}
        if not chk.get("ok"):
            probs.append(f"the snapshot fails its check: {chk.get('problems') or 'not checked'}")
        t10 = load("library.json", root / "results" / "T10") or {}
        floor = (t10.get("download_report") or {}).get("files") if counts(t10, SOURCE) else None
        files = _num(tcb.get("files"))
        if not floor:
            probs.append("results/T10/library.json has no laptop download to compare the snapshot with")
        elif not files >= floor:
            probs.append(f"the snapshot has {tcb.get('files')} files, fewer than the laptop's T10 download ({floor}): not the whole database")
        lc = tcb.get("licence_counts") or {}
        if not lc or not set(lc) <= set(TC_LICENCES) or sum(int(v) for v in lc.values()) != tcb.get("files"):
            probs.append(f"licence classes {lc} do not cover the {tcb.get('files')} files with {'/'.join(TC_LICENCES)}")
        if not tcb.get("permission_sha256") or not tcb.get("bundle_json_sha256"):
            probs.append("tcbundle.json records no permission or BUNDLE.json hash")
        got.append(f"{tcb.get('files')} files, {tcb.get('records')} motors ({str(tcb.get('snapshot_utc'))[:10]}; T10 download {floor})")
    ok, msg = need(inst, "installer.json")
    if not ok:
        probs.append(msg)
    else:
        ts = inst.get("tc_snapshot")
        if not ts:
            probs.append("the built sidecar holds no data/motors/thrustcurve snapshot")
        else:
            if not ts.get("ok"):
                probs.append(f"the shipped snapshot fails its check: {(ts.get('problems') or [])[:2]}")
            if tcb and ts.get("bundle_json_sha256") != tcb.get("bundle_json_sha256"):
                probs.append("the shipped snapshot is not the one the tcbundle stage built")
    lj = load("logs/licences.json", root / "results" / "T2") or {}
    row = next((r for r in lj.get("ui_fonts_data") or [] if r.get("name") == TC_ROW), None)
    if not row or "written permission" not in str(row.get("licence")) or not row.get("files"):
        probs.append(f"results/T2/logs/licences.json has no {TC_ROW!r} row with ThrustCurve.org's written permission")
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        probs.append(msg)
    else:
        a = (ui.get("coverage") or {}).get("MOT-07") or []
        b = ui.get("bundled_motors") or {}
        if len(a) < 4 or any(not x.get("ok") for x in a):
            probs.append("page run: " + ("; ".join(str(x.get("name"))[:70] for x in a if not x.get("ok")) or f"{len(a)} MOT-07 assertions"))
        if tcb and (b.get("snapshot") or {}).get("records") != tcb.get("records"):
            probs.append(f"page run: the app shows {(b.get('snapshot') or {}).get('records')} motors in its snapshot, the build {tcb.get('records')}")
        got.append(f"page run: {b.get('state')}")
    ok, msg = need(owner, "owner/clean_install.json", CLEAN_SOURCES, OWNER_HINT)
    if not ok:
        probs.append(msg)
    else:
        b = owner.get("bundled_motors") or {}
        if b.get("state") != "shown" or b.get("ok") is not True:
            probs.append(f"owner's clean account: snapshot {b.get('state')!r}, ok {b.get('ok')} ({(b.get('errors') or [])[:2]})")
        elif tcb and b.get("listed") != tcb.get("records"):
            probs.append(f"owner's clean account lists {b.get('listed')} snapshot motors, the build has {tcb.get('records')}")
        else:
            f = b.get("flight") or {}
            got.append(f"clean account: {b.get('listed')} listed, {(b.get('motor') or {}).get('designation')} flown to {_num(f.get('apogee_agl_m')):.0f} m")
    if probs:
        return _fail(probs)
    return True, "ThrustCurve.org snapshot shipped with permission: " + "; ".join(got)


def b1(eng):
    b, msg = _eng(eng, "byte_identity")
    if b is None:
        return False, msg
    probs = []
    if not _num(b.get("files")) >= PROJECT_FILES_MIN:
        probs.append(f"{b.get('files')} files round-tripped (>= {PROJECT_FILES_MIN})")
    if b.get("failed"):
        probs.append(f"not byte-identical: {b['failed'][:3]}")
    if b.get("identical") != b.get("files"):
        probs.append(f"{b.get('identical')} of {b.get('files')} identical")
    if not all(e in (b.get("examples") or []) for e in EXAMPLES):
        probs.append(f"examples round-tripped {b.get('examples')}")
    if b.get("recent_reopen_identical") is not True:
        probs.append("a project reopened from the recent list does not save byte-identical")
    if probs:
        return _fail(probs)
    return True, f"{b.get('files')} files byte-identical (the examples among them); recent-list reopen -> identical"


def r1(root: Path = ROOT):
    p = root / "docs" / "competitive_v0.1.md"
    if not p.is_file():
        return False, "docs/competitive_v0.1.md missing"
    rows = []
    for ln in p.read_text(encoding="utf-8").splitlines():
        if ln.startswith("|") and not set(ln.replace("|", "").strip()) <= set("-: "):
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if cells and cells[0] in PERSONAS:
                rows.append(cells)
    probs = []
    for per in PERSONAS:
        n = len([r for r in rows if r[0] == per])
        if n < JOBS_MIN:
            probs.append(f"{per}: {n} jobs (>= {JOBS_MIN})")
    for r in rows:
        if len(r) < 5:
            probs.append(f"row {r[:2]}: needs persona | job | verdict | how measured | notes")
            continue
        verdict = r[2].lower().split()[0] if r[2] else ""
        if verdict not in VERDICTS:
            probs.append(f"{r[1][:40]}: verdict {r[2]!r}")
        if len(r[3]) < 20:
            probs.append(f"{r[1][:40]}: how it was measured is not said")
        # only a decision already taken counts: "owner's decision (YYYY-MM-DD): ..." or "decided by the owner YYYY-MM-DD"
        if r[0] == "L1/L2 flyer" and verdict == "slower" and not re.search(r"owner'?s decision \(\d{4}-\d{2}-\d{2}\)|decided by the owner,? \d{4}-\d{2}-\d{2}", r[4], re.I):
            probs.append(f"L1/L2 job slower without the owner's decision: {r[1][:50]}")
    if probs:
        return _fail(probs)
    v = {k: len([r for r in rows if r[2].lower().startswith(k)]) for k in VERDICTS}
    return True, f"{len(rows)} jobs ({', '.join(f'{n} {k}' for k, n in v.items())}); no unexplained slower L1/L2 job"


def r2(root: Path = ROOT):
    probs = []
    ch = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(r"^## \[?v?0\.1\.0\]?.*?(?=^## |\Z)", ch, re.S | re.M)
    if not m:
        probs.append("CHANGELOG has no v0.1.0 section")
    else:
        for fr in ("FR-T15-01", "FR-T17-01"):
            if fr not in m.group(0):
                probs.append(f"the v0.1.0 notes do not list {fr} (known failure or cleared)")
    c = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8"))
    t = json.loads((root / "app" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    cargo = (root / "app" / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8")
    cv = re.search(r'^version\s*=\s*"([^"]+)"', cargo, re.M)
    lock = (root / "app" / "src-tauri" / "Cargo.lock").read_text(encoding="utf-8")
    lv = re.search(r'^name = "' + re.escape(str(c.get("PACKAGE_NAME"))) + r'"\r?\nversion = "([^"]+)"', lock, re.M)
    ver = str(c.get("APP_VERSION"))
    if {ver, t.get("version"), cv.group(1) if cv else None, lv.group(1) if lv else None} != {ver} or not re.fullmatch(r"\d+\.\d+\.\d+", ver):
        probs.append(f"versions differ: constants {ver}, tauri {t.get('version')}, Cargo.toml {cv.group(1) if cv else None}, Cargo.lock {lv.group(1) if lv else None}")
    elif ver not in ("0.1.0", "0.0.0"):
        own = re.search(rf"^## v{re.escape(ver)}\b.*?(?=^## |\Z)", ch, re.S | re.M)
        missing = [fr for fr in RELEASE_FAILURES if not own or fr not in own.group(0)]
        if missing:
            probs.append(f"CHANGELOG has no v{ver} section" if not own else f"the v{ver} notes do not list {', '.join(missing)} (known failure or cleared)")
    adr = sorted((root / "docs" / "adr").glob("ADR-018-*.md"))
    if not adr or not re.search(r"^Status:\s*Accepted", adr[0].read_text(encoding="utf-8"), re.M):
        probs.append("ADR-018 missing or not Accepted")
    if probs:
        return _fail(probs)
    return True, f"CHANGELOG v0.1.0 lists FR-T15-01 and FR-T17-01{'' if ver in ('0.1.0', '0.0.0') else f', v{ver} ' + ', '.join(RELEASE_FAILURES)}; versions agree ({c.get('APP_VERSION')}); ADR-018 Accepted"


def q1(root: Path = ROOT):
    probs = []
    t6 = (root / "tools" / "run_T6.ps1").read_text(encoding="utf-8")
    m = re.search(r"function Stage-T2Measure \{(.*?)\n\}\n", t6, re.S)
    body = m.group(1) if m else ""
    if not re.search(r"Get-NetAdapter -Physical[^\n]*Status -in @\('Up', 'Disconnected'\)", body):
        probs.append("run_T6.ps1 t2measure no longer switches off every enabled physical adapter (Up or Disconnected)")
    if not re.search(r"if \(\$left -gt 0\)\s*\{.{0,400}?Fail", body, re.S):
        probs.append("run_T6.ps1 t2measure does not stop when a default route is left")
    p18 = root / "tools" / "run_T18.ps1"
    t18 = p18.read_text(encoding="utf-8") if p18.is_file() else ""
    km = re.search(r"\$KnownFailures\s*=\s*@\{([^}]*)\}", t18)
    pairs = dict(re.findall(r"'(verify_T\d+)'\s*=\s*@\(([^)]*)\)", km.group(1))) if km else {}
    got = {k: sorted(re.findall(r"'(\w+)'", v)) for k, v in pairs.items()}
    if got != KNOWN_FAILURES:
        probs.append(f"run_T18.ps1 known failures {got} (must be exactly {KNOWN_FAILURES})")
    if "known_failures.json" not in t18:
        probs.append("run_T18.ps1 does not write logs/known_failures.json")
    env = re.search(r"function Stage-Env \{(.*?)\n\}\n", t18, re.S)
    if not env or not re.search(r"run_T2\.ps1'\s*@\('-Stage',\s*'venv'\)", env.group(1)):
        probs.append("run_T18.ps1's env stage does not refresh the build venv (run_T2 -Stage venv)")
    if probs:
        return _fail(probs)
    return True, "env stage refreshes the build venv; t2measure fix kept; run_T18 accepts only FR-T15-01 (verify_T15 B1) and FR-T17-01 (verify_T17 S2)"


def q2(eng, ui, root: Path = ROOT, licences: Path | None = None):
    """What T17 added is counted in the release (see the module docstring, Q2)."""
    probs = []
    # reportlab: the pin, the built sidecar's licence list and About
    req = (root / "engine" / "requirements.txt").read_text(encoding="utf-8")
    pin = re.search(r"^reportlab==(\S+)", req, re.M | re.I)
    rl = pin.group(1) if pin else None
    if not rl:
        probs.append("engine/requirements.txt pins no reportlab")
    lp = licences or root / "results" / "T2" / "logs" / "licences.json"
    try:
        lj = json.loads(lp.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        lj = {}
    rows = {str(r_.get("name", "")).lower(): str(r_.get("version", "")) for r_ in lj.get("rows") or []}
    if rl and rows.get("reportlab") != rl:
        probs.append(f"the built sidecar's licence list has reportlab {rows.get('reportlab')!r}, not {rl} ({RUN_HINT})")
    # KaTeX: the vendored version
    try:
        man = json.loads((root / "app" / "ui" / "shell" / "vendor" / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        man = {}
    kx = next((str(x.get("version")) for x in man.get("packages") or [] if str(x.get("name", "")).lower() == "katex"), None)
    if not kx:
        probs.append("KaTeX is not in app/ui/shell/vendor/manifest.json")
    ok, msg = need(eng, "engine.json")
    if not ok:
        probs.append(msg)
    else:
        ents = {str(e.get("name", "")).lower(): e for e in ((eng.get("about") or {}).get("entries") or [])}
        for name, ver in (("reportlab", rl), ("katex", kx)):
            e = ents.get(name)
            if not e:
                probs.append(f"About has no {name} entry")
            elif ver and str(e.get("version")) != ver:
                probs.append(f"About lists {name} {e.get('version')}, not {ver}")
            elif len(str(e.get("text") or "")) < 200:
                probs.append(f"About has no full licence text for {name}")
    # PROJECT_BODY on the diff and report routes, and a PDF exported through them in the page run
    srv = (root / "engine" / "rocketstudio" / "api" / "server.py").read_text(encoding="utf-8")
    m = re.search(r"^PROJECT_BODY\s*=\s*(\d+)\s*<<\s*20", srv, re.M)
    if not m or int(m.group(1)) != PROJECT_BODY_MIB:
        probs.append(f"server.py PROJECT_BODY is not {PROJECT_BODY_MIB} MiB")
    mr = re.search(r"^PROJECT_BODY_ROUTES\s*=\s*\(([^)]*)\)", srv, re.M)
    routes = set(re.findall(r'"([^"]+)"', mr.group(1))) if mr else set()
    if not set(PROJECT_BODY_ROUTES) <= routes:
        probs.append(f"PROJECT_BODY does not cover {sorted(set(PROJECT_BODY_ROUTES) - routes)}")
    if "PROJECT_BODY_ROUTES else MAX_BODY" not in srv:
        probs.append("server.py no longer applies PROJECT_BODY to those routes")
    # the --paper-* tokens and the report preview's text on them, measured in every theme
    tok = (root / "app" / "ui" / "shell" / "css" / "tokens.css").read_text(encoding="utf-8")
    base = re.search(r"^:root\s*\{(.*?)^\}", tok, re.S | re.M)
    missing = [t for t in PAPER_TOKENS if not (base and re.search(re.escape(t) + r"\s*:", base.group(1)))]
    if missing:
        probs.append(f"tokens.css base :root lacks {missing}")
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        probs.append(msg)
    else:
        if not ((ui.get("keyboard") or {}).get("pdf_exported")):
            probs.append("the page run exported no PDF through the report routes")
        for th in THEMES:
            c = (ui.get("contrast") or {}).get(th) or {}
            n = c.get("paper_samples")
            w = _num(c.get("worst_paper"))
            if not isinstance(n, int) or n < PAPER_SAMPLES_MIN:
                probs.append(f"{th}: {n} report-preview texts on the paper tokens measured (>= {PAPER_SAMPLES_MIN})")
            elif not (w >= TEXT_CONTRAST):
                probs.append(f"{th}: report preview text {w:.2f}:1 on the paper (>= {TEXT_CONTRAST})")
    # run_T11.py's console fix (T17 laptop run 2) and run_T18 runs run_T11
    r11 = (root / "tools" / "run_T11.py").read_text(encoding="utf-8")
    if not re.search(r"\.reconfigure\(errors=\"replace\"\)", r11):
        probs.append("run_T11.py no longer reconfigures its console output with errors=\"replace\"")
    p18 = root / "tools" / "run_T18.ps1"
    if "tools\\run_T11.ps1" not in (p18.read_text(encoding="utf-8") if p18.is_file() else ""):
        probs.append("run_T18.ps1 does not run run_T11")
    if probs:
        return _fail(probs)
    wp = min(_num(((ui.get("contrast") or {}).get(t) or {}).get("worst_paper")) for t in THEMES)
    return True, (f"reportlab {rl} bundled and in About; KaTeX {kx} in About; PROJECT_BODY {PROJECT_BODY_MIB} MiB on "
                  f"{len(PROJECT_BODY_ROUTES)} routes, PDF exported; {len(PAPER_TOKENS)} paper tokens, preview text worst {wp:.2f}:1; "
                  "run_T11 console fix kept")


def l1(eng, ui, first, inst, owner, walk, tcb=None):
    probs = []
    if tcb and tcb.get("source") != SOURCE:
        probs.append(f"tcbundle.json from {tcb.get('source')!r} (only {SOURCE!r} counts)")
    for what, d, src in (("engine.json", eng, SOURCE), ("ui/e2e.json", ui, UI_SOURCE), ("firstrun.json", first, SOURCE),
                         ("installer.json", inst, SOURCE), ("owner/clean_install.json", owner, CLEAN_SOURCES),
                         ("owner/keyboard_walkthrough.json", walk, CLEAN_SOURCES)):
        ok, msg = need(d, what, src) if d else (True, "")
        if not ok:
            probs.append(msg)
        if not d:
            probs.append(f"{what} not measured")
    for eid in EXAMPLES:
        g = load(f"goldens/{eid}.json", ROOT / "examples")
        if g and not counts(g, SOURCE):
            probs.append(f"golden {eid} from {g.get('source')!r}")
    if probs:
        return _fail(probs)
    return True, f"every measured input from the laptop or GitHub's Windows machine: {eng.get('source')}, {ui.get('source')}, {first.get('source')}, clean install {owner.get('source')}"


# ----------------------------------------------------------------------------- code

def new_ui_files(root: Path = ROOT) -> list[Path]:
    return sorted({f for p in NEW_UI_FILES for f in root.glob(p) if f.is_file()})


def x1(root: Path = ROOT):
    files = new_ui_files(root)
    if not files:
        return False, "no T18 UI files"
    probs = []
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            s = line.strip()
            if s.startswith("//") or s.startswith("*"):
                continue
            if BRANDS.search(line) and not BRAND_OK.search(line):
                probs.append(f"{f.relative_to(root).as_posix()}:{i} names a third-party product")
            if OFFBOX.search(line):
                probs.append(f"{f.relative_to(root).as_posix()}:{i} has an address off this computer")
    if probs:
        return _fail(probs)
    return True, f"{len(files)} files: no third-party branding in UI strings, no address off this computer"


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    xml = OUT / "logs" / "junit_t18.xml"
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", f"--junitxml={xml}", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail


def t2():
    tests = sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_t18_*.py"))
    if len(tests) < 4:
        return False, f"only {len(tests)} T18 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t18/test_verify_T18.py")], "t18")
    return code == 0 and _no_skips(tail), tail


def h1_current(m):
    from run_T18 import code_hash
    if not m:
        return False, f"results/T18/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def checks(eng, ui, first, inst, cap, tour, owner, walk, m, tcb=None):
    return [
        ("E1 five v0.1 examples, our own data only (validated flight cited)", e1),
        ("E2 each example opens from Home and solves end to end", lambda: e2(ui)),
        ("E3 each example equals its stored golden", lambda: e3(eng, ui)),
        ("E4 RocketPy validated flight vs its published numbers", lambda: e4(eng)),
        ("E5 a tutorial per example (HLP-03)", lambda: e5(ui)),
        ("V1 validation page: every case, error = the verify results", lambda: v1(eng)),
        ("V2 validation page in the app; credibility link lands on the case", lambda: v2(eng, ui)),
        ("A1 About: a full licence text for every bundled library, package, font, data set and crate", lambda: a1(eng)),
        ("A2 simplekml LGPL + source offer; openrocket-database Apache-2.0 notices", lambda: a2(eng)),
        ("A3 About keeps EX-01/EX-02; shown in the installed app", lambda: a3(eng, ui)),
        ("H1 Home (recent, examples, badges) and Settings (units, theme, online data, safety limits)", lambda: h1(ui)),
        ("I1 font cache and warm-up built at install", lambda: i1(first)),
        ("I2 every runtime import in the probe and the bundle; the spec stops on a missing one", i2),
        ("I3 first engine ready after a fresh install <= 8 s", lambda: i3(first, owner)),
        ("C1 verify_all PASS from a clean install apart from FR-T15-01 and FR-T17-01", lambda: c1(owner, inst)),
        ("W1 keyboard-only walkthrough, 0 pointer events", lambda: w1(ui, walk)),
        ("P1 page switch < 150 ms on every page", lambda: p1(ui)),
        ("K1 contrast >= 4.5:1 text, >= 3:1 lines, all four themes", lambda: k1(ui)),
        ("N1 full offline check: 0 packets outside EX-01/EX-02", lambda: n1(cap, tour)),
        ("U1 page run (T18 IDs and the P1 sweep)", lambda: u1(ui, extra_ids=tuple((ui or {}).get("p1_sweep_ids") or ()))),
        ("M1 every P1 ID up to T18 has a passing test or assertion", m1),
        ("M2 the ThrustCurve.org database shipped with ThrustCurve.org's permission (MOT-07)", lambda: m2(tcb, inst, ui, owner)),
        ("B1 old project files open and save byte-identical", lambda: b1(eng)),
        ("R1 competitive check table vs OpenRocket", r1),
        ("R2 release notes v0.1.0, versions, ADR-018", r2),
        ("Q1 carry-overs: build venv refresh, t2measure, FR-T15-01 and FR-T17-01 only", q1),
        ("Q2 T17's additions counted: reportlab, KaTeX, PROJECT_BODY, paper tokens, run_T11", lambda: q2(eng, ui)),
        ("L1 verify accepts only laptop measurements", lambda: l1(eng, ui, first, inst, owner, walk, tcb)),
        ("X1 no third-party branding, no off-box address in the new UI", x1),
        ("T2 T18 unit tests", t2),
        ("H1 results current", lambda: h1_current(m)),
    ]


def main() -> int:
    eng, ui, m = load("engine.json"), load("ui/e2e.json"), load("metrics.json")
    first, inst = load("firstrun.json"), load("installer.json")
    cap, tour = load("logs/offline/offline_check_app.json"), load("logs/offline/tour_report.json")
    owner, walk = load("owner/clean_install.json"), load("owner/keyboard_walkthrough.json")
    tcb = load("tcbundle.json")
    ok_all = True
    for label, fn in checks(eng, ui, first, inst, cap, tour, owner, walk, m, tcb):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T18: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
