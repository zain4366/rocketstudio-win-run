"""verify_T17: reports, fly day, Simple mode, design diff, help core (PLAN 11.0 rule 4; T17 "Checks first"; RPT-01 (solid motor,
flight, design review), RPT-06, CERT-01, CERT-07, EXP-04, UX-RP1..RP3, UX-CE1, UX-CE2, UX-FC1, UX-DF1, HLP-01 (v0.1 modules), HLP-02,
HLP-05, HLP-07 (UI), UX-HE1 (core); T16 carry-overs; PLAN 4.3, 8.2, 8.8, 8.11, 8.12, 8.14, C9 and the risk "wrong safety guidance
taken as authoritative").

Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Run with the engine venv's Python (tools/verify_T17.ps1). Reads what tools/run_T17.py measured (results/T17: engine.json and the
report PDFs it built, source "laptop"; ui/e2e.json and the PDFs the installed app exported, source "webview2"; the offline
capture of the page run; the owner's timed Simple-mode file, source "owner") and runs the code checks, the PDF analysis and the
unit tests itself. Cloud dry runs carry other source names and never count: every measured check accepts only laptop
measurements, and S2 accepts only the owner's own time file. Thresholds are written here before any T17 code and are never
loosened (PLAN 11.0 rule 4).

Reports (engine stage on the laptop builds every report kind from solved projects; this script reads the PDFs itself)
  E1  report engine (ADR-017): the ADR is Accepted and names the engine; the engine's package is pinned "name==version" in
      engine/requirements.txt, that version is the one installed on the laptop, docs/licences.md has its row with the same
      version, and the sidecar spec ships it (hidden imports) together with the report fonts and their licence; the built
      sidecar bundles it at that version (results/T2/logs/licences.json, the bundle's licence list); every report
      was built with 0 network connection attempts (counted in the build process) and needed no file outside the app
  R1  every number in each PDF comes from the solved results through the UI's formatter: for every report kind (solid motor,
      flight, design review, flight card, design diff) and every case, each number the report printed (its manifest: key,
      SI value, display kind, options, text, page) has text equal to the UI's formatter (rocketstudio.api.ui_routes
      units_format, the function behind POST /v1/units/format) given the same value, kind and options; the text extracted
      from the PDF here (pypdf) holds every manifest text on its page; and every number token in the extracted text lies inside
      a manifest text on that page (no number printed outside the formatter)
  R2  every number in each PDF equals the on-screen value (text extraction, every report kind): the installed app exported each
      report kind; every number token in that PDF's extracted text lies inside a number the report's preview showed on the
      screen for the same page, every preview number is in the PDF on its page, and every number that also stands on a module
      page (Flight, Rocket Designer, Aerodynamics, Structures & Recovery, Solid Motor, Flight Card, Design diff) has the same
      text there (>= 1 such number per kind)
  V1  vector plots, embedded fonts, light theme: no PDF holds a raster image; every report kind with a plot draws it as paths
      (>= PLOT_PATHS_MIN path operators on a plot page); every font in every PDF is embedded (FontFile/FontFile2/FontFile3);
      no page has a dark fill (luminance < 0.5) over >= 25 % of its area, and >= 95 % of text is shown in a dark ink
      (luminance < 0.5) on the light page
Fly day
  F1  flight card (RPT-06, UX-FC1): every required field (FC_REQUIRED) is on the card of every case, with a value, or flagged
      by its name with the reason, never blank without saying why; in the "missing" case the fields the case removed
      (FC_MISSING_CASE) are each flagged by name; every value and flag text is in the card's PDF; the sign-off boxes (flyer,
      RSO/LCO) are present
  C1  motor class vs certification level (CERT-01) at the L1/L2/L3 boundaries, both sides, for every organisation in the rules
      file: total impulse exactly at each class limit (160, 640, 5120, 40960 N s) and the next float above it; the verdicts
      equal the expected table (BOUNDARIES), computed here through rocketstudio.cert
  C2  rules and guidance (PLAN C9, risk table): data/rules/cert_rules.json has a date and a source on the file and on every
      rule; >= 2 organisations with levels L1, L2, L3; every certification answer carries the guidance label; a user's
      change to a level's class limits (editable limits) changes the verdict and is stored in the project only when set;
      the screen shows "Guidance only; check your organisation's current rules." (e2e)
Design diff
  D1  EXP-04: the diff of two projects lists every changed input (equal to an independent comparison of the two documents'
      inputs, computed here), every unchanged input is left out, and each KPI delta equals new - old (<= 1e-12 relative)
State and files
  X1  stale propagation: every report kind and the flight card read solved results; for every module a report quotes (all of
      them measured), a change to its inputs (or, for a module with no inputs of its own, to the design it reads) makes that
      report Stale and names that module in the PDF; undo makes it fresh again; T17's own inputs (card fields, report
      settings, certification level) make no module stale
  B1  old project files open and save byte-identical with T17's schema (engine/tests/data/projects plus the T13-T16 projects,
      >= 5 files); a project whose fly-day settings were set and reset is byte-identical; a project with fly-day settings
      round-trips
Simple mode (CERT-07)
  S1  end to end with no second copy of any calculation: the Simple-mode code (page and routes) calls the Designer, Aero,
      Recovery and Flight modules and holds no physics (static scan); in the installed app the wizard goes from a kit and from
      an .ork file through stability, motor and parachute to a flight card PDF, and every number it shows equals the module
      page's number for the same quantity
  S2  timed Simple-mode test by the owner <= 10 min: results/T17/simple_mode_timed_test.json written by
      tools/t17/record_simple_time.ps1 (source "owner"), on the code being verified (code hash), started from a kit or an .ork,
      with the exported flight card PDF kept beside it (its SHA-256 matches); no other file counts
Help (HLP-01, HLP-02, HLP-05, HLP-07, UX-HE1 core)
  K1  "Show calculation" on every KPI: in the installed app, every KPI card with a value on every page that has KPI cards
      opens Show calculation with a KaTeX-rendered formula (no KaTeX error), >= 1 input, a result whose text equals the card's,
      and a textbook reference; every calculation and every methods-page equation in the help data names a reference that the
      bibliography resolves to a source with chapter/section (and page where given)
  K2  help opens offline: the methods pages of every v0.1 module, the glossary (>= GLOSSARY_MIN terms, including KICKOFF's
      list) and About open in the installed app with KaTeX (>= 1 rendered equation per methods page, 0 KaTeX errors); About
      discloses every named network exception of shared/offline_exceptions.json (EX-01 and EX-02, host and process) with the
      same wording as docs/offline.md's table
  K3  KaTeX vendored (T6's V1 rules): the vendor manifest pins KaTeX KATEX_VERSION, every KaTeX file exists with its SHA-256,
      its licence file is beside it, docs/licences.md has the row with the same version and says Bundled, and no UI file
      loads anything from http(s)://
Carry-overs from T16
  M1  Flight page cards: on every card that shows +-1 sigma (and a delta), the sigma and the delta are written in the card's
      own unit (Max-Q in kPa in SI); >= 5 cards checked, max-Q among them
  Q1  run_T6.ps1 t2measure switches off every enabled physical adapter (Up or Disconnected) and stops before measuring if a
      default route is left; run_T17.ps1's verify stage accepts exactly the known failures FR-T15-01 (verify_T15 on B1 alone)
      and FR-T17-01 (verify_T17 on S2 alone; owner's decision 2026-11-27), verify_all on those two scripts alone, and writes
      results/T17/logs/known_failures.json
Page path, measured in the installed app on the laptop (source "webview2")
  P1  page switch < 150 ms (UX-PF1, PLAN 8.11) for each new page: first visit and >= 3 later visits
  U1  page run: every T17 ID has >= 1 assertion and none failed; 0 console errors; >= SHOTS_MIN screenshots on disk, Dark and
      Light (the owner approves them)
  N2  0 network packets (PLAN 4.3, 8.14, C7, 11.0 rule 7): tools/offline_check.ps1 -Task T17 with tools/t17/tour_T17.ps1 (the
      shipped app opens every new page and exports a PDF): 0 app network events and 0 DNS queries outside the named
      exceptions, loopback traffic seen, a default route up, the tour finished without errors
Code
  X2  no third-party branding in the new pages' UI strings and no address off this computer in their code
  T2  T17 unit tests (test_t17_*.py, tools/t17/test_verify_T17.py): 0 failed, 0 skipped
  H1  results current: results/T17/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T17: PASS" only if all pass.
"""

from __future__ import annotations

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

OUT = ROOT / "results" / "T17"

# ---- thresholds and fixed lists (T17 prompt, PLAN 8.2, 8.8, 8.11, 8.12, 8.14, C9; never loosened, PLAN 11.0 rule 4)
REPORT_KINDS = ("solid_motor", "flight", "design_review", "flight_card", "design_diff")
PLOT_KINDS = ("solid_motor", "flight", "design_review", "design_diff")       # kinds that carry at least one plot
PLOT_PATHS_MIN = 40                   # path-construction operators on a page that holds a plot (axes, ticks, grid, curve)
DARK_LUMA = 0.5                       # fill darker than this is "dark"
DARK_FILL_AREA = 0.25                 # no dark fill over >= 25 % of a page
DARK_TEXT_SHARE = 0.95                # >= 95 % of shown text in dark ink
SCREEN_REFS_MIN = 1                   # numbers per report kind also checked against a module page
FC_REQUIRED = {                       # RPT-06 and UI_SPEC 5.20 FC1: what the club card needs
    "flyer": "Flyer", "certification": "Certification level and number", "date": "Date", "rocket": "Rocket",
    "motor": "Motor", "motor_class": "Motor class", "total_impulse": "Total impulse", "liftoff_mass": "Mass at lift-off",
    "cg": "CG", "cp": "CP", "stability": "Stability margin", "apogee": "Predicted apogee", "max_speed": "Maximum speed",
    "rail_exit": "Rail-exit speed", "recovery": "Recovery setup", "deployment": "Deployment events and altitudes",
    "launch_site": "Launch site", "rail": "Launch rail", "wind": "Wind", "safety_checks": "Safety-check results",
    "signoff_flyer": "Flyer signature", "signoff_rso": "RSO/LCO signature",
}
FC_SIGNOFF = ("signoff_flyer", "signoff_rso")
FC_MISSING_CASE = ("flyer", "certification", "launch_site", "recovery", "deployment", "apogee", "max_speed", "rail_exit")
CLASS_LIMITS_NS = {"G": 160.0, "I": 640.0, "L": 5120.0, "O": 40960.0}      # PLAN 8.2: inclusive upper limits
# (level, impulse key, side) -> verdict. side "at" = exactly the limit, "above" = next float above it.
BOUNDARIES = {
    ("L1", "G", "at"): "below", ("L1", "G", "above"): "pass", ("L1", "I", "at"): "pass", ("L1", "I", "above"): "above",
    ("L2", "I", "at"): "below", ("L2", "I", "above"): "pass", ("L2", "L", "at"): "pass", ("L2", "L", "above"): "above",
    ("L3", "L", "at"): "below", ("L3", "L", "above"): "pass", ("L3", "O", "at"): "pass", ("L3", "O", "above"): "above",
}
CERT_LEVELS = ("L1", "L2", "L3")
ORGS_MIN = 2
GUIDANCE_TEXT = "Guidance only; check your organisation's current rules."
DIFF_REL = 1e-12
STALE_KINDS = REPORT_KINDS
OWN_INPUTS = ("card_fields", "report_settings", "cert_level")
PROJECT_FILES_MIN = 5
SIMPLE_MAX_S = 600.0                  # T17 prompt / CERT-07: <= 10 min
SIMPLE_STARTS = ("kit", "ork")
SIMPLE_STEPS = ("rocket", "stability", "motor", "parachute", "flight_card")
SIMPLE_MODULES = ("design", "aero", "recovery", "flight")
GLOSSARY_MIN = 25
GLOSSARY_REQUIRED = ("c*", "Cf", "Isp", "Kn", "expansion ratio", "momentum ratio", "stability margin")    # KICKOFF HLP-01
V01_MODULES = ("propellants", "solid", "nozzle", "motor-library", "designer", "aero", "structures", "flight", "monte-carlo")
KPI_PAGES = ("propellants", "solid", "nozzle", "motor-library", "designer", "aero", "structures", "flight", "monte-carlo",
             "flight-card", "certification")
KATEX_VERSION = "0.19.1"
SIGMA_CARDS_MIN = 5
NEW_PAGES = ("reports", "certification", "flight-card", "simple", "explorer", "help")
PAGE_SWITCH_MS = 150.0                # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 3
SHOTS_MIN = 16
UX_IDS = ("RPT-01", "RPT-06", "CERT-01", "CERT-07", "EXP-04", "UX-RP1", "UX-RP2", "UX-RP3", "UX-CE1", "UX-CE2", "UX-FC1",
          "UX-DF1", "HLP-01", "HLP-02", "HLP-05", "HLP-07", "UX-HE1", "UX-C19")
# FR-T15-01 (owner, 2026-11-18); FR-T17-01: S2 not recorded, accepted by the owner (2026-11-27); S2 itself is unchanged
KNOWN_FAILURES = {"verify_T15": ["B1"], "verify_T17": ["S2"]}
SOURCE = "laptop"
UI_SOURCE = "webview2"
OWNER_SOURCE = "owner"
RUN_HINT = "laptop: tools\\run_T17.ps1 -Stage all"
PAGE_FILES = ("app/ui/shell/js/pages/reports*.js", "app/ui/shell/js/pages/flyday*.js", "app/ui/shell/js/pages/simple*.js",
              "app/ui/shell/js/pages/explorer*.js", "app/ui/shell/js/pages/help*.js")
SIMPLE_FILES = ("app/ui/shell/js/pages/simple*.js", "engine/rocketstudio/api/t17_simple.py")
BRANDS = re.compile(r"\b(RPL|Engine Workbench|OpenRocket|RocketPy|ShockXRay|AltOS|Google Earth|OpenStreetMap|Mapbox)\b")
BRAND_OK = re.compile(r"\.ork|about|attribution|licen[cs]e|reference|refs?\b|bibliograph|source:", re.I)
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


def need(d, what: str, source: str = SOURCE):
    if not d:
        return False, f"{what} not measured yet ({RUN_HINT})"
    if not counts(d, source):
        return False, f"{what} measured in {d.get('source')!r}, needs {source!r}"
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
    if not d:
        return None, f"engine.json has no {part!r}"
    return d, ""


def norm_text(s: str) -> str:
    """Extracted PDF text and DOM text compared on one footing: NBSP and thin spaces are spaces, runs of white space are one."""
    s = (s or "").replace(" ", " ").replace(" ", " ").replace(" ", " ")
    return re.sub(r"\s+", " ", s)


def covered(text: str, pieces: list[str]) -> list[str]:
    """Number tokens of `text` that do not lie inside an occurrence of one of `pieces` (empty list = all covered)."""
    t = norm_text(text)
    mask = [False] * len(t)
    for p in sorted({norm_text(x) for x in pieces if x}, key=len, reverse=True):
        start = 0
        while True:
            i = t.find(p, start)
            if i < 0:
                break
            for k in range(i, i + len(p)):
                mask[k] = True
            start = i + 1
    out = []
    for m in NUM_TOKEN.finditer(t):
        if not all(mask[m.start():m.end()]):
            out.append(m.group(0))
    return out


# ----------------------------------------------------------------------------- PDF analysis (pypdf, independent of the writer)

def pdf_pages_text(path: Path) -> list[str]:
    from pypdf import PdfReader
    r = PdfReader(str(path))
    return [norm_text(p.extract_text() or "") for p in r.pages]


def _luma(rgb) -> float:
    r, g, b = (max(0.0, min(1.0, float(x))) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def pdf_analysis(path: Path) -> dict:
    """Fonts (embedded?), raster images, path operators per page, dark fills and text ink, read from the file itself."""
    from pypdf import PdfReader
    from pypdf.generic import ContentStream
    r = PdfReader(str(path))
    fonts, images, pages = {}, 0, []

    def font_embedded(f) -> bool:
        f = f.get_object()
        if f.get("/Subtype") == "/Type0":
            return all(font_embedded(d) for d in f["/DescendantFonts"])
        if f.get("/Subtype") == "/Type3":
            return True
        fd = f.get("/FontDescriptor")
        if fd is None:
            return False
        fd = fd.get_object()
        return any(k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3"))

    def walk_resources(res, seen):
        nonlocal images
        if res is None:
            return
        res = res.get_object()
        for name, f in (res.get("/Font") or {}).items():
            fo = f.get_object()
            fonts[str(fo.get("/BaseFont", name))] = font_embedded(fo)
        for name, x in (res.get("/XObject") or {}).items():
            xo = x.get_object()
            if id(xo) in seen:
                continue
            seen.add(id(xo))
            if xo.get("/Subtype") == "/Image":
                images += 1
            elif xo.get("/Subtype") == "/Form":
                walk_resources(xo.get("/Resources"), seen)

    for page in r.pages:
        walk_resources(page.get("/Resources"), set())
        box = page.mediabox
        area = float(box.width) * float(box.height)
        paths, dark_area, text_dark, text_all = 0, 0.0, 0, 0
        fill = [(0.0, 0.0, 0.0)]
        rects: list[float] = []
        contents = page.get_contents()
        if contents is not None:
            for operands, op in ContentStream(contents, r).operations:
                op = op.decode("latin-1") if isinstance(op, bytes) else str(op)
                if op == "q":
                    fill.append(fill[-1])
                elif op == "Q" and len(fill) > 1:
                    fill.pop()
                elif op == "rg" and len(operands) == 3:
                    fill[-1] = tuple(float(x) for x in operands)
                elif op == "g" and len(operands) == 1:
                    fill[-1] = (float(operands[0]),) * 3
                elif op == "k" and len(operands) == 4:
                    c, m, y, kk = (float(x) for x in operands)
                    fill[-1] = ((1 - c) * (1 - kk), (1 - m) * (1 - kk), (1 - y) * (1 - kk))
                elif op in ("m", "l", "c", "v", "y", "re", "h"):
                    paths += 1
                    if op == "re" and len(operands) == 4:
                        rects.append(abs(float(operands[2]) * float(operands[3])))
                elif op in ("f", "F", "f*", "B", "B*", "b", "b*"):
                    if rects and _luma(fill[-1]) < DARK_LUMA:
                        dark_area += sum(rects)
                    rects = []
                elif op in ("S", "s", "n"):
                    rects = []
                elif op in ("Tj", "TJ", "'", '"'):
                    text_all += 1
                    if _luma(fill[-1]) < DARK_LUMA:
                        text_dark += 1
        pages.append({"paths": paths, "dark_fill_share": dark_area / area if area else 0.0, "text_ops": text_all,
                      "text_dark": text_dark})
    return {"fonts": fonts, "images": images, "pages": pages}


# ----------------------------------------------------------------------------- reports

def _reports(eng):
    rep, msg = _eng(eng, "reports")
    if rep is None:
        return None, msg
    if not isinstance(rep, list):
        return None, "engine.json reports is not a list"
    return rep, ""


def e1(eng, root: Path = ROOT, licences: Path | None = None):
    probs = []
    adr = sorted((root / "docs" / "adr").glob("ADR-017-*.md"))
    engine_name = None
    if not adr:
        probs.append("docs/adr/ADR-017-*.md missing")
    else:
        t = adr[0].read_text(encoding="utf-8")
        if not re.search(r"^Status:\s*Accepted", t, re.M):
            probs.append("ADR-017 is not Accepted")
        m = re.search(r"^Decision:\s*(\S+)", t, re.M)
        engine_name = m.group(1).strip().lower() if m else None
        if engine_name not in ("reportlab",) and not (engine_name or "").startswith("html"):
            probs.append(f"ADR-017 names no engine on a 'Decision:' line ({engine_name!r})")
    pkg = "reportlab" if engine_name == "reportlab" else engine_name
    req = (root / "engine" / "requirements.txt").read_text(encoding="utf-8")
    pin = re.search(rf"^{re.escape(pkg or '-')}==(\S+)", req, re.M | re.I) if pkg else None
    if not pin:
        probs.append(f"{pkg} not pinned name==version in engine/requirements.txt")
    lic = (root / "docs" / "licences.md").read_text(encoding="utf-8")
    if pin and not any(ln.lower().startswith(f"| {pkg}") and pin.group(1) in ln and "Bundled" in ln for ln in lic.splitlines()):
        probs.append(f"docs/licences.md has no Bundled {pkg} row with version {pin.group(1)}")
    spec = (root / "app" / "sidecar" / "rocketstudio-sidecar.spec").read_text(encoding="utf-8")
    if pkg and pkg not in spec:
        probs.append(f"the sidecar spec does not ship {pkg}")
    if "reports/fonts" not in spec.replace("\\", "/"):
        probs.append("the sidecar spec does not ship the report fonts (rocketstudio/reports/fonts)")
    # the built sidecar holds it: the bundle's licence list (tools/packaging/collect_licences.py over the probe's modules, T2's
    # sidecar stage) names it at the pinned version (T17 laptop run 1 froze a sidecar from a build venv without it)
    lp = licences or root / "results" / "T2" / "logs" / "licences.json"
    try:
        lj = json.loads(lp.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        lj = {}
    rows = {str(r.get("name", "")).lower(): str(r.get("version", "")) for r in lj.get("rows") or []}
    if pkg and pin and rows.get(pkg) != pin.group(1):
        probs.append(f"the built sidecar does not bundle {pkg} {pin.group(1)} (results/T2/logs/licences.json: {rows.get(pkg)!r})")
    fonts = root / "engine" / "rocketstudio" / "reports" / "fonts"
    if not any(fonts.glob("*.ttf")) or not any(fonts.glob("OFL*.txt")):
        probs.append("report fonts or their OFL licence missing in engine/rocketstudio/reports/fonts")
    rep, msg = _reports(eng)
    if rep is None:
        probs.append(msg)
    else:
        envv = (eng.get("env") or {}).get(pkg or "")
        if pin and envv != pin.group(1):
            probs.append(f"{pkg} installed {envv!r}, pinned {pin.group(1)}")
        att = sum(int(_num(x.get("net_attempts")) if _fin(x.get("net_attempts")) else 1) for x in rep)
        if att != 0:
            probs.append(f"{att} network attempts while building reports")
        if any(x.get("outside_files") for x in rep):
            probs.append("a report read a file outside the app: " + str([x["outside_files"] for x in rep if x.get("outside_files")][:1]))
    if probs:
        return _fail(probs)
    return True, f"{pkg} {pin.group(1)} (ADR-017 Accepted), pinned, licensed, shipped with its fonts; {len(rep)} builds, 0 network attempts"


def formatter_texts(items: list[dict]) -> list[str | None]:
    """The UI's formatter (POST /v1/units/format) on the manifest items; None where it refused the item."""
    sys.path.insert(0, str(ROOT / "engine"))
    from rocketstudio.api.ui_routes import units_format
    out = []
    for it in items:
        q = {k: v for k, v in (it.get("format") or {}).items()}
        system = q.pop("system", "SI")
        overrides = q.pop("overrides", None)
        sci = q.pop("sci", True)
        r = units_format({"items": [q], "system": system, "overrides": overrides, "sci": sci})["items"][0]
        out.append(None if "error" in r else r.get("text"))
    return out


def r1(eng, out: Path = OUT):
    rep, msg = _reports(eng)
    if rep is None:
        return False, msg
    probs, n_items, kinds = [], 0, set()
    for b in rep:
        kind, case = b.get("kind"), b.get("case")
        kinds.add(kind)
        man = b.get("manifest") or []
        pdf = out / str(b.get("pdf") or "")
        if not man:
            probs.append(f"{kind}/{case}: empty manifest")
            continue
        if not pdf.is_file():
            probs.append(f"{kind}/{case}: {b.get('pdf')} missing")
            continue
        n_items += len(man)
        quant = [m for m in man if m.get("format")]
        texts = formatter_texts(quant)
        for m, t in zip(quant, texts):
            if t is None or norm_text(t) != norm_text(m.get("text")):
                probs.append(f"{kind}/{case} {m.get('key')}: printed {m.get('text')!r}, formatter {t!r}")
        pages = pdf_pages_text(pdf)
        by_page: dict[int, list[str]] = {}
        for m in man:
            pg = int(_num(m.get("page"))) if _fin(m.get("page")) else 0
            by_page.setdefault(pg, []).append(str(m.get("text") or ""))
            if not (1 <= pg <= len(pages)) or norm_text(m.get("text")) not in pages[pg - 1]:
                probs.append(f"{kind}/{case} {m.get('key')}: {m.get('text')!r} not found on page {pg}")
        for i, t in enumerate(pages, 1):
            loose = covered(t, by_page.get(i, []))
            if loose:
                probs.append(f"{kind}/{case} page {i}: numbers outside the manifest {loose[:4]}")
    missing = [k for k in REPORT_KINDS if k not in kinds]
    if missing:
        probs.append("report kinds not built: " + ", ".join(missing))
    if probs:
        return _fail(probs)
    return True, f"{len(rep)} PDFs of {len(kinds)} kinds; {n_items} printed numbers, each = the UI formatter's text and found on its page; 0 numbers outside the manifest"


def r2(ui, out: Path = OUT):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    reps = ui.get("reports") or {}
    probs, n = [], 0
    for kind in REPORT_KINDS:
        r = reps.get(kind)
        if not r:
            probs.append(f"{kind}: not exported from the app")
            continue
        pdf = out / "ui" / str(r.get("pdf") or "")
        if not pdf.is_file():
            probs.append(f"{kind}: {r.get('pdf')} missing")
            continue
        pages = pdf_pages_text(pdf)
        prev = r.get("preview") or []                      # [{page, text}]
        if not prev:
            probs.append(f"{kind}: the preview showed no numbers")
            continue
        by_page: dict[int, list[str]] = {}
        for p in prev:
            pg = int(_num(p.get("page"))) if _fin(p.get("page")) else 0
            by_page.setdefault(pg, []).append(str(p.get("text") or ""))
            if not (1 <= pg <= len(pages)) or norm_text(p.get("text")) not in pages[pg - 1]:
                probs.append(f"{kind}: preview {p.get('text')!r} not in the PDF's page {pg}")
        for i, t in enumerate(pages, 1):
            loose = covered(t, by_page.get(i, []))
            if loose:
                probs.append(f"{kind} page {i}: PDF numbers not on screen {loose[:4]}")
        refs = r.get("screen_refs") or []
        good = [x for x in refs if norm_text(x.get("screen")) == norm_text(x.get("pdf")) and x.get("screen")]
        bad = [x for x in refs if x not in good]
        if bad:
            probs.append(f"{kind}: module page vs PDF differ: " + ", ".join(f"{x.get('key')} {x.get('screen')!r} vs {x.get('pdf')!r}" for x in bad[:2]))
        if len(good) < SCREEN_REFS_MIN:
            probs.append(f"{kind}: {len(good)} numbers checked against a module page (>= {SCREEN_REFS_MIN})")
        n += len(prev)
    if probs:
        return _fail(probs)
    return True, f"{len(REPORT_KINDS)} kinds exported from the app; {n} numbers, PDF = preview page by page; module-page numbers equal"


def v1(eng, out: Path = OUT):
    rep, msg = _reports(eng)
    if rep is None:
        return False, msg
    probs, n_fonts = [], 0
    plot_kinds_ok = set()
    for b in rep:
        pdf = out / str(b.get("pdf") or "")
        if not pdf.is_file():
            probs.append(f"{b.get('kind')}/{b.get('case')}: PDF missing")
            continue
        a = pdf_analysis(pdf)
        n_fonts += len(a["fonts"])
        if a["images"]:
            probs.append(f"{b.get('kind')}/{b.get('case')}: {a['images']} raster images")
        bad = [f for f, emb in a["fonts"].items() if not emb]
        if bad:
            probs.append(f"{b.get('kind')}/{b.get('case')}: fonts not embedded {bad[:3]}")
        if not a["fonts"]:
            probs.append(f"{b.get('kind')}/{b.get('case')}: no fonts")
        for i, pg in enumerate(a["pages"], 1):
            if pg["dark_fill_share"] >= DARK_FILL_AREA:
                probs.append(f"{b.get('kind')}/{b.get('case')} page {i}: dark fill over {100 * pg['dark_fill_share']:.0f} % of the page")
        tall = sum(p["text_ops"] for p in a["pages"])
        tdark = sum(p["text_dark"] for p in a["pages"])
        if not tall or tdark / tall < DARK_TEXT_SHARE:
            probs.append(f"{b.get('kind')}/{b.get('case')}: {tdark} of {tall} text runs in dark ink (>= {DARK_TEXT_SHARE:.0%})")
        plot_pages = [int(_num(x)) for x in b.get("plot_pages") or [] if _fin(x)]
        if b.get("kind") in PLOT_KINDS:
            if not plot_pages:
                probs.append(f"{b.get('kind')}/{b.get('case')}: no plot page recorded")
            elif all(1 <= p <= len(a["pages"]) and a["pages"][p - 1]["paths"] >= PLOT_PATHS_MIN for p in plot_pages):
                plot_kinds_ok.add(b.get("kind"))
            else:
                probs.append(f"{b.get('kind')}/{b.get('case')}: plot pages {plot_pages} hold fewer than {PLOT_PATHS_MIN} path operators")
    miss = [k for k in PLOT_KINDS if k not in plot_kinds_ok]
    if miss and not probs:
        probs.append("no vector plot found for " + ", ".join(miss))
    if probs:
        return _fail(probs)
    return True, f"{len(rep)} PDFs: 0 raster images, {n_fonts} font uses all embedded, plots drawn as paths, light pages with dark ink"


# ----------------------------------------------------------------------------- fly day

def f1(eng, out: Path = OUT):
    fc, msg = _eng(eng, "flight_card")
    if fc is None:
        return False, msg
    cases = {c.get("case"): c for c in fc.get("cases") or []}
    probs = []
    for need_case in ("complete", "missing"):
        if need_case not in cases:
            probs.append(f"no {need_case!r} case")
    for name, c in cases.items():
        fields = {f.get("id"): f for f in c.get("fields") or []}
        pdf = out / str(c.get("pdf") or "")
        text = " ".join(pdf_pages_text(pdf)) if pdf.is_file() else ""
        if not text:
            probs.append(f"{name}: card PDF {c.get('pdf')} missing")
        for fid, label in FC_REQUIRED.items():
            f = fields.get(fid)
            if not f:
                probs.append(f"{name}: {label} not on the card")
                continue
            st = f.get("status")
            if fid in FC_SIGNOFF:
                if st != "signoff" or not (f.get("label") and norm_text(f["label"]) in text):
                    probs.append(f"{name}: sign-off box {label} missing")
                continue
            if st == "ok":
                if not str(f.get("text") or "").strip():
                    probs.append(f"{name}: {label} blank")
                elif text and norm_text(f["text"]) not in text:
                    probs.append(f"{name}: {label} {f['text']!r} not in the PDF")
            elif st == "missing":
                flag = str(f.get("flag") or "")
                if not flag.strip() or norm_text(str(f.get("label") or label)).lower() not in norm_text(flag).lower():
                    probs.append(f"{name}: {label} missing without being flagged by name ({flag!r})")
                elif text and norm_text(flag) not in text:
                    probs.append(f"{name}: the flag for {label} is not in the PDF")
            else:
                probs.append(f"{name}: {label} status {st!r}")
    miss = cases.get("missing") or {}
    mf = {f.get("id"): f for f in miss.get("fields") or []}
    not_flagged = [i for i in FC_MISSING_CASE if (mf.get(i) or {}).get("status") != "missing"]
    if miss and not_flagged:
        probs.append("missing case: not flagged " + ", ".join(FC_REQUIRED[i] for i in not_flagged))
    comp = cases.get("complete") or {}
    not_ok = [f.get("id") for f in comp.get("fields") or [] if f.get("status") not in ("ok", "signoff")]
    if comp and not_ok:
        probs.append("complete case: fields not filled " + ", ".join(not_ok[:5]))
    if probs:
        return _fail(probs)
    return True, (f"{len(FC_REQUIRED)} required fields on every card; complete case all filled; missing case flags "
                  f"{len(FC_MISSING_CASE)} fields by name; every text in the PDF; sign-off boxes present")


def next_up(x: float) -> float:
    return math.nextafter(x, math.inf)


def c1(root: Path = ROOT):
    sys.path.insert(0, str(root / "engine"))
    try:
        from rocketstudio import cert
    except Exception as exc:  # noqa: BLE001
        return False, f"rocketstudio.cert not importable: {type(exc).__name__}: {exc}"
    rules = cert.load_rules()
    orgs = [o.get("id") for o in rules.get("organisations") or []]
    if len(orgs) < ORGS_MIN:
        return False, f"{len(orgs)} organisations in the rules file (>= {ORGS_MIN})"
    probs, n = [], 0
    for org in orgs:
        for (level, cls, side), want in BOUNDARIES.items():
            imp = CLASS_LIMITS_NS[cls] if side == "at" else next_up(CLASS_LIMITS_NS[cls])
            res = cert.check_motor(imp, org, level)
            n += 1
            if res.get("verdict") != want:
                probs.append(f"{org} {level} at {imp!r} N s (class {res.get('motor_class')}): {res.get('verdict')!r}, want {want!r}")
            if res.get("guidance") != GUIDANCE_TEXT:
                probs.append(f"{org} {level}: guidance label {res.get('guidance')!r}")
    if probs:
        return _fail(probs)
    return True, f"{n} boundary cases ({len(orgs)} organisations x L1/L2/L3 x both sides of 160, 640, 5120, 40960 N s) as expected"


def c2(eng, ui, root: Path = ROOT):
    probs = []
    p = root / "data" / "rules" / "cert_rules.json"
    try:
        rules = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"data/rules/cert_rules.json unreadable: {exc}"
    date_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    if not (isinstance(rules.get("date"), str) and date_re.match(rules["date"])):
        probs.append(f"rules file date {rules.get('date')!r}")
    if not str(rules.get("source") or "").strip():
        probs.append("rules file has no source")
    orgs = rules.get("organisations") or []
    if len(orgs) < ORGS_MIN:
        probs.append(f"{len(orgs)} organisations (>= {ORGS_MIN})")
    n_rules = 0
    for o in orgs:
        lv = {x.get("level"): x for x in o.get("levels") or []}
        for L in CERT_LEVELS:
            if L not in lv:
                probs.append(f"{o.get('id')}: no {L}")
        for x in o.get("levels") or []:
            for r in [x] + list(x.get("requirements") or []):
                n_rules += 1
                if not (isinstance(r.get("date"), str) and date_re.match(r["date"])):
                    probs.append(f"{o.get('id')} {x.get('level')} {r.get('id', 'level')}: date {r.get('date')!r}")
                if not str(r.get("source") or "").strip():
                    probs.append(f"{o.get('id')} {x.get('level')} {r.get('id', 'level')}: no source")
    cert = (eng or {}).get("cert") if counts(eng, SOURCE) else None
    if not cert:
        probs.append(f"editable limits not measured ({RUN_HINT})")
    else:
        if cert.get("override_changes_verdict") is not True:
            probs.append("a changed level limit does not change the verdict")
        if cert.get("stored_only_when_set") is not True:
            probs.append("certification limits written to the project when not set")
        if cert.get("guidance_on_every_answer") is not True:
            probs.append("an answer without the guidance label")
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        probs.append(msg)
    elif (ui.get("cert") or {}).get("banner") != GUIDANCE_TEXT:
        probs.append(f"Certification page banner {(ui.get('cert') or {}).get('banner')!r}")
    if probs:
        return _fail(probs)
    return True, (f"rules dated {rules['date']} with a source; {len(orgs)} organisations, {n_rules} rules each dated and sourced; "
                  "editable limits move the verdict and are stored only when set; guidance on every answer and on the page")


# ----------------------------------------------------------------------------- design diff

def flat_inputs(doc: dict) -> dict[str, object]:
    """Every input leaf of a project document, keyed by module and path (lists by index); independent of the app's diff."""
    out: dict[str, object] = {}

    def walk(x, p):
        if isinstance(x, dict):
            for k in sorted(x):
                walk(x[k], f"{p}.{k}" if p else str(k))
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{p}[{i}]")
        else:
            out[p] = x

    for m, d in sorted((doc.get("modules") or {}).items()):
        walk((d or {}).get("inputs") or {}, m)
    return out


def d1(eng):
    d, msg = _eng(eng, "diff")
    if d is None:
        return False, msg
    probs, n_cases, n_changes, n_kpi = [], 0, 0, 0
    for c in d.get("cases") or []:
        n_cases += 1
        a, b = c.get("doc_a") or {}, c.get("doc_b") or {}
        fa, fb = flat_inputs(a), flat_inputs(b)
        want = {k for k in set(fa) | set(fb) if fa.get(k, "<absent>") != fb.get(k, "<absent>")}
        got = {x.get("path") for x in c.get("changed") or []}
        if want != got:
            probs.append(f"{c.get('name')}: changed inputs differ: missing {sorted(want - got)[:3]}, extra {sorted(got - want)[:3]}")
        n_changes += len(got)
        for k in c.get("kpis") or []:
            old, new, dl = _num(k.get("old")), _num(k.get("new")), _num(k.get("delta"))
            if math.isfinite(old) and math.isfinite(new):
                n_kpi += 1
                exp = new - old
                if not (math.isfinite(dl) and abs(dl - exp) <= DIFF_REL * max(abs(exp), abs(old), abs(new), 1e-300)):
                    probs.append(f"{c.get('name')} {k.get('id')}: delta {k.get('delta')} vs {exp}")
        if not c.get("kpis"):
            probs.append(f"{c.get('name')}: no KPI deltas")
    if n_cases < 2:
        probs.append(f"{n_cases} diff cases (>= 2: two projects, two versions of one)")
    if probs:
        return _fail(probs)
    return True, f"{n_cases} cases: {n_changes} changed inputs = independent comparison; {n_kpi} KPI deltas = new - old"


# ----------------------------------------------------------------------------- state and files

def x1(eng):
    s, msg = _eng(eng, "stale")
    if s is None:
        return False, msg
    probs, n = [], 0
    rep = s.get("reports") or {}
    for kind in STALE_KINDS:
        k = rep.get(kind) or {}
        if not k:
            probs.append(f"{kind}: not measured")
            continue
        for mod, r in k.items():
            n += 1
            if r.get("stale") is not True or r.get("named") is not True:
                probs.append(f"{kind}: {mod} changed -> stale {r.get('stale')}, named {r.get('named')}")
            if r.get("restored") is not True:
                probs.append(f"{kind}: {mod} undo did not make it fresh")
        quoted = (s.get("quoted") or {}).get(kind)
        if not isinstance(quoted, list) or set(quoted) != set(k):
            probs.append(f"{kind}: quotes {quoted}, measured {sorted(k)}")
    own = s.get("own_inputs") or {}
    for o in OWN_INPUTS:
        if (own.get(o) or {}).get("stale_modules") != []:
            probs.append(f"{o} made {(own.get(o) or {}).get('stale_modules')} stale")
    if probs:
        return _fail(probs)
    return True, f"{n} (report, module) pairs: Stale with the module named, fresh after undo; T17's own inputs stale nothing"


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
    if b.get("flyday_reset_identical") is not True:
        probs.append("fly-day settings set and reset: not byte-identical")
    if b.get("flyday_roundtrip") is not True:
        probs.append("a project with fly-day settings does not round-trip")
    if probs:
        return _fail(probs)
    return True, f"{b.get('files')} files byte-identical; fly-day settings reset -> identical; with them -> round-trip"


# ----------------------------------------------------------------------------- Simple mode

def simple_static(root: Path = ROOT) -> list[str]:
    """No second copy of a calculation: the Simple-mode files hold no physics. Python: no math/numpy calls and no float
    literal other than 0, 0.5, 1 and 2. JS: no Math.* calls besides min/max/round/abs/floor/ceil and no '**' (so no
    Math.sqrt/pow/exp/log/PI). The e2e part proves the numbers come from the module pages' own results."""
    probs = []
    files = sorted({f for p in SIMPLE_FILES for f in root.glob(p) if f.is_file()})
    if not any(f.suffix == ".js" for f in files):
        probs.append("no Simple-mode page file (app/ui/shell/js/pages/simple*.js)")
    for f in files:
        rel = f.relative_to(root).as_posix()
        t = f.read_text(encoding="utf-8")
        if f.suffix == ".py":
            import ast
            tree = ast.parse(t)
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("math", "np", "numpy"):
                    probs.append(f"{rel}:{node.lineno} {node.value.id}.{node.attr}")
                if isinstance(node, ast.Constant) and isinstance(node.value, float) and node.value not in (0.0, 0.5, 1.0, 2.0):
                    probs.append(f"{rel}:{node.lineno} literal {node.value}")
        else:
            for i, line in enumerate(t.splitlines(), 1):
                s = line.strip()
                if s.startswith("//") or s.startswith("*"):
                    continue
                if re.search(r"Math\.(?!min\b|max\b|round\b|abs\b|floor\b|ceil\b)\w+|\*\*", line):
                    probs.append(f"{rel}:{i} computes ({s[:50]})")
    return probs


def s1(ui, root: Path = ROOT):
    probs = simple_static(root)
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return _fail(probs + [msg])
    sm = ui.get("simple") or {}
    for start in SIMPLE_STARTS:
        r = sm.get(start) or {}
        steps = r.get("steps") or []
        if [s.get("id") for s in steps] != list(SIMPLE_STEPS):
            probs.append(f"from {start}: steps {[s.get('id') for s in steps]}")
        for s in steps:
            if s.get("ok") is not True:
                probs.append(f"from {start}: step {s.get('id')} failed ({s.get('why')})")
            for x in s.get("numbers") or []:
                if not x.get("module_page") or norm_text(x.get("wizard")) != norm_text(x.get("module_page")):
                    probs.append(f"from {start} {s.get('id')}: {x.get('key')} wizard {x.get('wizard')!r} vs page {x.get('module_page')!r}")
        if not r.get("flight_card_pdf"):
            probs.append(f"from {start}: no flight card PDF")
        mods = set(r.get("modules_solved") or [])
        if not set(SIMPLE_MODULES) <= mods:
            probs.append(f"from {start}: modules solved {sorted(mods)} (needs {', '.join(SIMPLE_MODULES)})")
        if not sum(len(s.get("numbers") or []) for s in steps) >= len(SIMPLE_STEPS) - 1:
            probs.append(f"from {start}: too few numbers compared with the module pages")
    if probs:
        return _fail(probs)
    return True, "kit and .ork paths reach a flight card PDF through the Designer, Aero, Recovery and Flight modules; wizard numbers = module pages; no physics in the Simple-mode code"


def s2(timed, root: Path = ROOT, out: Path = OUT):
    if not timed:
        return False, ("owner's timed test not recorded: after the laptop run, time yourself in the installed app and run "
                       "tools\\t17\\record_simple_time.ps1 (see results/T17/summary.md)")
    probs = []
    if timed.get("source") != OWNER_SOURCE or timed.get("recorded_by") != OWNER_SOURCE:
        probs.append(f"time file source {timed.get('source')!r} / {timed.get('recorded_by')!r}, needs the owner's")
    tot = _num(timed.get("total_s"))
    mm, ss = _num(timed.get("minutes")), _num(timed.get("seconds"))
    if not (math.isfinite(tot) and math.isfinite(mm) and math.isfinite(ss) and abs(tot - (60 * mm + ss)) < 1e-9):
        probs.append(f"time {timed.get('minutes')} min {timed.get('seconds')} s vs total {timed.get('total_s')}")
    elif not tot <= SIMPLE_MAX_S:
        probs.append(f"{tot:.0f} s (<= {SIMPLE_MAX_S:.0f} s)")
    if timed.get("start") not in SIMPLE_STARTS:
        probs.append(f"started from {timed.get('start')!r} (kit or ork)")
    try:
        from run_T17 import code_hash
        if timed.get("code_hash") != code_hash():
            probs.append("recorded on other code than the code now (run the timed test again on this build)")
    except Exception as exc:  # noqa: BLE001
        probs.append(f"code hash unreadable: {exc}")
    pdf = (timed.get("pdf") or {})
    pp = out / str(pdf.get("file") or "")
    if not pp.is_file():
        probs.append("the exported flight card PDF is not kept beside the time file")
    elif hashlib.sha256(pp.read_bytes()).hexdigest() != pdf.get("sha256"):
        probs.append("the kept flight card PDF does not match its SHA-256")
    elif "Flight card" not in " ".join(pdf_pages_text(pp)):
        probs.append("the kept PDF is not a flight card")
    if probs:
        return _fail(probs)
    return True, f"owner: {int(mm)} min {int(ss)} s from {timed['start']} to the flight card PDF (<= 10 min), on this code"


# ----------------------------------------------------------------------------- help

def help_static(root: Path = ROOT) -> list[str]:
    probs = []
    sys.path.insert(0, str(root / "engine"))
    try:
        from rocketstudio.help import content
    except Exception as exc:  # noqa: BLE001
        return [f"rocketstudio.help not importable: {type(exc).__name__}: {exc}"]
    bib = content.bibliography()
    for rid, r in bib.items():
        if not str(r.get("source") or "").strip() or not str(r.get("section") or "").strip():
            probs.append(f"reference {rid}: needs source and chapter/section")
    for c in content.calculations():
        refs = c.get("refs") or []
        if not refs or any(x not in bib for x in refs):
            probs.append(f"calculation {c.get('id')}: references {refs} not in the bibliography")
    pages = {p.get("module"): p for p in content.methods_pages()}
    for m in V01_MODULES:
        p = pages.get(m)
        if not p:
            probs.append(f"no methods page for {m}")
            continue
        eqs = [b for b in p.get("blocks") or [] if b.get("type") == "equation"]
        if not eqs:
            probs.append(f"methods page {m}: no equation")
        for e in eqs:
            if not e.get("refs") or any(x not in bib for x in e["refs"]):
                probs.append(f"methods page {m}: equation {e.get('tex', '')[:30]!r} without a resolved reference")
    terms = [t.get("term") for t in content.glossary()]
    if len(terms) < GLOSSARY_MIN:
        probs.append(f"{len(terms)} glossary terms (>= {GLOSSARY_MIN})")
    low = {str(t).lower() for t in terms}
    miss = [t for t in GLOSSARY_REQUIRED if t.lower() not in low]
    if miss:
        probs.append("glossary lacks " + ", ".join(miss))
    return probs


def about_static(root: Path = ROOT) -> list[str]:
    probs = []
    try:
        from rocketstudio.help import content
        about = content.about()
    except Exception as exc:  # noqa: BLE001
        return [f"About not readable: {exc}"]
    exc_file = json.loads((root / "shared" / "offline_exceptions.json").read_text(encoding="utf-8"))
    md = (root / "docs" / "offline.md").read_text(encoding="utf-8")
    shown = {e.get("id"): e for e in about.get("network_exceptions") or []}
    for e in exc_file.get("exceptions") or []:
        a = shown.get(e["id"])
        if not a:
            probs.append(f"About does not disclose {e['id']}")
            continue
        if e["host"] not in str(a.get("what")) or e["process"] not in str(a.get("process", "")) + str(a.get("what")):
            probs.append(f"About {e['id']}: host or process missing")
        row = next((ln for ln in md.splitlines() if ln.startswith(f"| {e['id']} |")), None)
        cells = [c.strip() for c in row.strip().strip("|").split("|")] if row else []
        if len(cells) < 4 or [norm_text(a.get("what")), norm_text(a.get("why")), norm_text(a.get("decided"))] != \
                [norm_text(cells[1]), norm_text(cells[2]), norm_text(cells[3])]:
            probs.append(f"About {e['id']}: wording differs from docs/offline.md")
    return probs


def k1(ui, root: Path = ROOT):
    probs = help_static(root)
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return _fail(probs + [msg])
    kc = ui.get("kpi_calc") or {}
    n = 0
    for page in KPI_PAGES:
        p = kc.get(page)
        if not p:
            probs.append(f"{page}: KPI cards not checked")
            continue
        cards = p.get("cards") or []
        if not cards:
            probs.append(f"{page}: no KPI card with a value")
        for c in cards:
            n += 1
            why = []
            if not c.get("has_button"):
                why.append("no Show calculation")
            if not c.get("katex") or c.get("katex_errors"):
                why.append(f"formula KaTeX {c.get('katex')}/{c.get('katex_errors')} errors")
            if not _num(c.get("inputs")) >= 1:
                why.append("no input")
            if not c.get("result") or norm_text(c.get("result")) != norm_text(c.get("card")):
                why.append(f"result {c.get('result')!r} vs card {c.get('card')!r}")
            if not str(c.get("reference") or "").strip():
                why.append("no reference")
            if why:
                probs.append(f"{page} {c.get('id')}: " + ", ".join(why))
    if probs:
        return _fail(probs)
    return True, f"{n} KPI cards on {len(KPI_PAGES)} pages: Show calculation with KaTeX formula, inputs, the card's result and a textbook reference"


def k2(ui, root: Path = ROOT):
    probs = about_static(root)
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return _fail(probs + [msg])
    hp = ui.get("help") or {}
    opened = {p.get("module"): p for p in hp.get("methods") or []}
    for m in V01_MODULES:
        p = opened.get(m)
        if not p:
            probs.append(f"methods page {m} not opened")
        elif not _num(p.get("katex")) >= 1 or p.get("katex_errors"):
            probs.append(f"methods page {m}: {p.get('katex')} equations, {p.get('katex_errors')} KaTeX errors")
    g = hp.get("glossary") or {}
    if not _num(g.get("terms")) >= GLOSSARY_MIN:
        probs.append(f"glossary showed {g.get('terms')} terms (>= {GLOSSARY_MIN})")
    ab = hp.get("about") or {}
    for e in json.loads((root / "shared" / "offline_exceptions.json").read_text(encoding="utf-8")).get("exceptions") or []:
        if e["id"] not in (ab.get("exceptions_shown") or []):
            probs.append(f"About page did not show {e['id']}")
    if hp.get("offline") is not True:
        probs.append("help opened with a request off the computer")
    if probs:
        return _fail(probs)
    return True, (f"{len(V01_MODULES)} methods pages with KaTeX, glossary {int(_num(g.get('terms')))} terms, About discloses "
                  "EX-01 and EX-02 as docs/offline.md says; all offline")


def k3(root: Path = ROOT):
    ui = root / "app" / "ui" / "shell"
    try:
        man = json.loads((ui / "vendor" / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"vendor manifest unreadable: {exc}"
    pkg = next((p for p in man.get("packages") or [] if str(p.get("name")).lower() == "katex"), None)
    if not pkg:
        return False, "KaTeX not in app/ui/shell/vendor/manifest.json"
    probs = []
    if str(pkg.get("version")).lstrip("v") != KATEX_VERSION:
        probs.append(f"KaTeX {pkg.get('version')} (pinned {KATEX_VERSION})")
    if not pkg.get("commit") or not pkg.get("tag"):
        probs.append("KaTeX tag or commit missing in the manifest")
    if not pkg.get("licence_file") or not (ui / pkg["licence_file"]).is_file():
        probs.append("KaTeX licence file missing")
    files = pkg.get("files") or []
    if not any(f["path"].endswith("katex.min.js") for f in files) or not any(f["path"].endswith(".woff2") for f in files):
        probs.append("KaTeX script or fonts not pinned")
    for f in files:
        p = ui / f["path"]
        if not p.is_file():
            probs.append(f"{f['path']} missing")
        elif hashlib.sha256(p.read_bytes()).hexdigest() != f.get("sha256"):
            probs.append(f"{f['path']} sha256 differs from the pin")
    lic = (root / "docs" / "licences.md").read_text(encoding="utf-8")
    row = next((ln for ln in lic.splitlines() if ln.startswith("| KaTeX")), "")
    if KATEX_VERSION not in row or "Bundled" not in row:
        probs.append("docs/licences.md KaTeX row lacks the version or 'Bundled'")
    ext = []
    for p in ui.rglob("*"):
        if p.suffix.lower() not in (".html", ".js", ".mjs", ".css") or "vendor" in p.relative_to(ui).parts:
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        if re.search(r"""(?:src|href)\s*=\s*["']https?://|url\(\s*["']?https?://|import[^;]*["']https?://|fetch\(\s*["']https?://""", t):
            ext.append(p.name)
    if ext:
        probs.append("external URLs loaded: " + ", ".join(ext[:4]))
    if probs:
        return _fail(probs)
    return True, f"KaTeX {KATEX_VERSION}: {len(files)} files match their SHA-256 pins, licence beside them, licences.md row, 0 external URLs"


# ----------------------------------------------------------------------------- carry-overs

def unit_of(text: str) -> str:
    """The unit part of a formatted number ("12.5 kPa" -> "kPa", "+3.1 kPa" -> "kPa", "1.42 cal" -> "cal", "0.62" -> "")."""
    t = norm_text(text).strip()
    m = re.match(r"^[−+\-±]?\s*[\d.,]+(?:e[−+\-]?\d+)?\s*(.*)$", t)
    return (m.group(1) if m else t).strip()


def m1(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    cards = (ui.get("sigma_units") or {}).get("cards") or []
    probs = []
    for c in cards:
        u = unit_of(c.get("value"))
        if c.get("sigma") is not None and unit_of(c.get("sigma")) != u:
            probs.append(f"{c.get('id')}: value {c.get('value')!r}, sigma {c.get('sigma')!r}")
        if c.get("delta") and unit_of(c.get("delta")) != u:
            probs.append(f"{c.get('id')}: value {c.get('value')!r}, delta {c.get('delta')!r}")
    with_sigma = [c for c in cards if c.get("sigma")]
    if len(with_sigma) < SIGMA_CARDS_MIN:
        probs.append(f"{len(with_sigma)} cards with +-1 sigma checked (>= {SIGMA_CARDS_MIN})")
    if not any("max_q" in str(c.get("id")) and c.get("sigma") for c in cards):
        probs.append("the Max-Q card was not checked")
    if probs:
        return _fail(probs)
    mq = next(c for c in cards if "max_q" in str(c.get("id")))
    return True, f"{len(with_sigma)} cards: sigma and delta in the card's unit (Max-Q {mq.get('value')} ± {mq.get('sigma')})"


def q1(root: Path = ROOT):
    probs = []
    t6 = (root / "tools" / "run_T6.ps1").read_text(encoding="utf-8")
    m = re.search(r"function Stage-T2Measure \{(.*?)\n\}\n", t6, re.S)
    body = m.group(1) if m else ""
    if not re.search(r"Get-NetAdapter -Physical[^\n]*Status -in @\('Up', 'Disconnected'\)", body):
        probs.append("run_T6.ps1 t2measure no longer switches off every enabled physical adapter (Up or Disconnected)")
    if not re.search(r"if \(\$left -gt 0\)\s*\{.{0,400}?Fail", body, re.S):
        probs.append("run_T6.ps1 t2measure does not stop when a default route is left")
    p17 = root / "tools" / "run_T17.ps1"
    t17 = p17.read_text(encoding="utf-8") if p17.is_file() else ""
    km = re.search(r"\$KnownFailures\s*=\s*@\{([^}]*)\}", t17)
    pairs = dict(re.findall(r"'(verify_T\d+)'\s*=\s*@\(([^)]*)\)", km.group(1))) if km else {}
    got = {k: sorted(re.findall(r"'(\w+)'", v)) for k, v in pairs.items()}
    if got != KNOWN_FAILURES:
        probs.append(f"run_T17.ps1 known failures {got} (must be exactly {KNOWN_FAILURES})")
    if "known_failures.json" not in t17:
        probs.append("run_T17.ps1 does not write logs/known_failures.json")
    if probs:
        return _fail(probs)
    return True, "t2measure switches off every enabled adapter and stops on a default route; run_T17 accepts only FR-T15-01 (verify_T15 B1) and FR-T17-01 (verify_T17 S2)"


# ----------------------------------------------------------------------------- page path

def p1(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    ps = (ui.get("perf") or {}).get("page_switch") or {}
    probs, worst = [], 0.0
    for page in NEW_PAGES:
        d = ps.get(page) or {}
        first, rest = _num(d.get("first_ms")), [_num(x) for x in d.get("later_ms") or []]
        if not (math.isfinite(first) and first < PAGE_SWITCH_MS):
            probs.append(f"{page}: first visit {first:.1f} ms (< {PAGE_SWITCH_MS:g})")
        if len(rest) < LATER_VISITS_MIN:
            probs.append(f"{page}: {len(rest)} later visits (>= {LATER_VISITS_MIN})")
        elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in rest):
            probs.append(f"{page}: later worst {max(rest):.1f} ms (< {PAGE_SWITCH_MS:g})")
        worst = max([worst, first] + [x for x in rest if math.isfinite(x)]) if math.isfinite(first) else worst
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_PAGES)} new pages, first and later visits worst {worst:.1f} ms vs < {PAGE_SWITCH_MS:g} ms"


def u1(ui, out: Path = OUT):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    cov = ui.get("coverage") or {}
    probs = []
    for i in UX_IDS:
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
    if not {"dark", "light"} <= themes:
        probs.append(f"screenshot themes {sorted(t for t in themes if t)}")
    if probs:
        return _fail(probs)
    return True, f"{len(UX_IDS)} IDs, {sum(len(cov[i]) for i in UX_IDS)} assertions, 0 failed; 0 console errors; {len(shots)} screenshots"


def n2(cap, tour):
    probs = []
    if not cap:
        return False, f"capture of the page run not made ({RUN_HINT})"
    if cap.get("task") != "T17" or cap.get("mode") != "app":
        probs.append(f"capture {cap.get('task')}/{cap.get('mode')}, not T17/app")
    if cap.get("etw_ok") is not True:
        probs.append("ETW capture did not run")
    if _num(cap.get("app_events_not_excepted")) != 0 or _num(cap.get("app_dns_not_excepted")) != 0:
        probs.append(f"{cap.get('app_events_not_excepted')} app network events and {cap.get('app_dns_not_excepted')} DNS queries outside "
                     "the named exceptions: " + str([a.get("address") for a in cap.get("app_remote_addresses") or []][:3]))
    if not _num(cap.get("app_events_loopback")) > 0:
        probs.append("no loopback traffic seen (attribution unproven)")
    if not _num((cap.get("network") or {}).get("default_routes")) >= 1:
        probs.append("no default route during the capture (Wi-Fi off proves little)")
    t = (tour or {}).get("tour") or {}
    miss = [p for p in NEW_PAGES if p not in (t.get("pages") or [])]
    if miss:
        probs.append("the tour did not open " + ", ".join(miss))
    if not _num(t.get("pdf_exported")) >= 1:
        probs.append("the tour exported no PDF")
    if t.get("errors"):
        probs.append(f"tour errors: {t['errors'][:2]}")
    if probs:
        return _fail(probs)
    return True, (f"0 app network events, 0 DNS queries outside the exceptions; {cap.get('app_events_loopback')} loopback events; "
                  f"{len(NEW_PAGES)} new pages and {int(_num(t.get('pdf_exported')))} PDF exports in the run")


# ----------------------------------------------------------------------------- code

def page_files(root: Path = ROOT) -> list[Path]:
    return sorted({f for p in PAGE_FILES for f in root.glob(p) if f.is_file()})


def x2(root: Path = ROOT):
    files = page_files(root)
    if not files:
        return False, "no T17 page files"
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
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail


def t2():
    unit = ROOT / "engine/tests/unit"
    tests = sorted(str(p) for p in unit.glob("test_t17_*.py"))
    if len(tests) < 5:
        return False, f"only {len(tests)} T17 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t17/test_verify_T17.py")], "t17")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T17 import code_hash
    if not m:
        return False, f"results/T17/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def checks(eng, ui, cap, tour, timed, m):
    return [
        ("E1 report engine: ADR-017, pinned, licensed, shipped, offline build", lambda: e1(eng)),
        ("R1 every PDF number = the UI formatter's text, on its page (text extraction)", lambda: r1(eng)),
        ("R2 every PDF number = the on-screen value, every report kind (text extraction)", lambda: r2(ui)),
        ("V1 vector plots, embedded fonts, light theme", lambda: v1(eng)),
        ("F1 flight card: every required field present or flagged by name", lambda: f1(eng)),
        ("C1 motor class vs certification level at the L1/L2/L3 boundaries", c1),
        ("C2 rules file dated and sourced; guidance labels; editable limits", lambda: c2(eng, ui)),
        ("D1 design diff: changed inputs and KPI deltas", lambda: d1(eng)),
        ("X1 stale propagation to reports and the flight card", lambda: x1(eng)),
        ("B1 old project files open and save byte-identical", lambda: b1(eng)),
        ("S1 Simple mode end to end, no second copy of a calculation", lambda: s1(ui)),
        ("S2 timed Simple-mode test by the owner <= 10 min", lambda: s2(timed)),
        ("K1 Show calculation on every KPI, with KaTeX and a textbook reference", lambda: k1(ui)),
        ("K2 help pages open offline; About discloses EX-01 and EX-02", lambda: k2(ui)),
        ("K3 KaTeX pinned and licensed", k3),
        ("M1 Flight cards: sigma and delta in the card's unit (Max-Q)", lambda: m1(ui)),
        ("Q1 carry-overs: t2measure adapters; known failures FR-T15-01 and FR-T17-01 only", q1),
        ("P1 page switch < 150 ms for each new page", lambda: p1(ui)),
        ("U1 page run (T17 IDs)", lambda: u1(ui)),
        ("N2 0 network packets in the page run with a PDF export", lambda: n2(cap, tour)),
        ("X2 no third-party branding, no off-box address in the new pages", x2),
        ("T2 T17 unit tests", t2),
        ("H1 results current", lambda: h1(m)),
    ]


def main() -> int:
    eng, ui, m = load("engine.json"), load("ui/e2e.json"), load("metrics.json")
    cap, tour = load("logs/offline/offline_check_app.json"), load("logs/offline/tour_report.json")
    timed = load("simple_mode_timed_test.json")
    ok_all = True
    for label, fn in checks(eng, ui, cap, tour, timed, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T17: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
