"""verify_T24: Designer 3-D and build outputs (PLAN 11 T24 "Checks first"; PLAN 8.6, 8.11; ADR-024).

Run with the engine venv's Python (tools/verify_T24.ps1). Reads what tools/run_T24.py measured (results/T24/engine.json) and the page run
tools/t24/e2e_T24.cjs (results/T24/ui.json); runs the repository checks and the unit tests itself.

Where the numbers may come from. The owner asked for T24's tests to run in the cloud or on GitHub Actions, so the sources in ENGINE_SOURCES
and UI_SOURCES count here, and the last line names the one used. Two checks cannot be done there and stay OPEN until their file exists:
  P2  a printed template is measured with a ruler (results/T24/print.json)
  G2  the 3-D view's frame rate on the laptop's own graphics (results/T24/laptop_fps.json)
An OPEN check is not a pass: the last line then reads "PASS, 2 checks open", never plain "PASS".

Every threshold below was written in the commit "T24: checks", before any engine code (ADR-024). Never loosened (PLAN 11.0 rule 4).

Checks
  R1  RockSim .rkt (DES-13): every example written and read back: mass, CG, CP and margin within CERT-05's tolerances
  R2  RASAero .CDX1 (DES-13): the same, in the lift-off state (the file holds the loaded weight and CG only)
  R3  fidelity report (DES-13): every field that differs after the round trip is named in the report; nothing is lost without a line
  R4  hostile files: every one refused with the reader's own error; >= FUZZ_MIN damaged files raise nothing else
  M1  meshes (DES-13): every part type watertight (each edge shared by exactly two triangles, once each way); volume within VOLUME_TOL of the
      closed form or the design's own volume; the STL and OBJ files read back by an independent reader give the same
  M2  the 3-D view and the 2-D view show the same rocket: bounding boxes equal within BOX_TOL_M
  F1  fin outlines (DES-13): the SVG's coordinates equal the design's within SVG_TOL_M; the DXF's within DXF_TOL_M
  P1  templates (STR-07): on every page of every PDF the scale bar and the outline are drawn at true size within PDF_TOL_MM; A4 and Letter
  P2  a printed template measured by hand: the 100 mm bar within PRINT_TOL_MM (needs the owner)
  D1  design aids (DES-11): fins sized for a margin give it within MARGIN_TOL_CAL, and a vehicle sized for an apogee reaches it within
      APOGEE_TOL, both recomputed by the live engine; a vehicle laid out around a motor holds it and passes the stability and rail-exit limits
  C1  clusters (DES-07): custom patterns, scale, rotation and radial position: mass, CG, inertia and motors equal the same tubes placed by hand
  B1  budgets (DES-14): subsystem totals equal the design's mass; margins equal the live numbers; iterations keep what was recorded
  B2  parts list (DES-15): totals equal the sum by hand per stage; the CSV reads back equal; the checklist's progress counts
  N1  notes, log, budgets, costs and colours mark no result as stale (DES-08, DES-14, DES-15, DES-16); a changed length does
  Z1  designs from before T24: mass, live numbers, 2-D scene and input hashes equal the code before T24, bit for bit
  A1  every route in API_FEATURES answered as it should
  P3  page run: every T24 ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests
  P4  page switch < PAGE_SWITCH_MS on every new tab, first and later visits
  P5  contrast as T18 in four themes on every new tab
  P6  keyboard: every control on the new tabs reachable by Tab; the 3-D view turns, moves and zooms from the keyboard
  G1  the 3-D view with >= FPS_COMPONENTS parts: the page's own work per frame <= FRAME_WORK_MS, <= DRAWS_MAX draw calls, <= TRIANGLES_MAX
      triangles; frames really differ
  G2  the same scene >= FPS_MIN frames per second on the laptop's UHD 620 (needs the laptop)
  K1  no network module in the new code; nothing fetched from outside
  Q2  PLAN rows frozen at T24; no product name in results/T24
  U1  T24 unit tests: 0 failed, 0 skipped
  H2  results current: the code hash in results/T24/metrics.json equals the hash of the code now

Prints one line per check and "verify_T24: PASS" only if all pass.
"""

from __future__ import annotations

import ast
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T24"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

# ---- thresholds (written in "T24: checks", before any engine code; ADR-024; never loosened, PLAN 11.0 rule 4)
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
STUDIES = ("clustered", "every-part", "ogive-secant", "elliptical-fins", "freeform-fins", "overrides", "pods")   # tools/t24/designs.py
# RASAero holds a nose, tubes, transitions, a boattail and trapezoidal fins only, so these studies have no counterpart in its format; what is
# left out of them is checked by R3 (every loss named) instead of R2
CDX1_CASES = EXAMPLES + ("overrides",)
MASS_TOL = 0.01                   # PLAN 8.6 CERT-05
CG_TOL_LEN = 0.005
CP_TOL_LEN = 0.01
MARGIN_TOL = 0.1
HOSTILE = ("doctype", "entity", "not_xml", "wrong_root", "empty", "no_parts", "too_deep", "too_many", "too_large", "not_finite")
FUZZ_MIN = 400
PART_TYPES = ("nose_cone", "body_tube", "transition", "inner_tube", "tube_coupler", "centering_ring", "bulkhead", "engine_block", "launch_lug",
              "rail_button", "add_on", "trapezoid_fins", "elliptical_fins", "freeform_fins", "tube_fins")
VOLUME_TOL = 0.005                # T24 prompt: OBJ/STL volume vs analytic <= 0.5 %
MESHES_MIN = 40
BOX_TOL_M = 1e-4
SVG_TOL_M = 1e-9                  # "exact": the last digit written is 1e-6 mm
DXF_TOL_M = 1e-9
FIN_FILES_MIN = 8
PDF_TOL_MM = 0.01
PDF_KINDS = ("fin", "nose", "wrap", "rings", "guide", "shroud")
PAPERS = ("A4", "Letter")
PRINT_TOL_MM = 0.5                # over the 100 mm bar, by ruler
MARGIN_TOL_CAL = 0.01
APOGEE_TOL = 0.01
AID_CASES_MIN = 4
BY_HAND_TOL = 1e-9
API_FEATURES = ("mesh", "mesh_unchanged_kept", "aids_layout", "aids_fins", "aids_vehicle", "apply_one_undo", "budget", "iterations", "bom", "bom_csv",
                "checklist", "log", "drawings", "export_rkt", "export_cdx1", "export_obj", "export_stl", "export_svg", "export_dxf", "export_pdf",
                "import_rkt", "import_cdx1", "bad_file_refused", "undo_restores")
PAGE_SWITCH_MS = 150.0            # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5               # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 200
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("designer/3D view", "designer/Design aids", "designer/Budgets", "designer/Parts & build", "designer/Export")
T24_IDS = ("UX-RD4", "DES-07", "DES-08", "DES-11", "DES-13", "DES-14", "DES-15", "DES-16", "STR-07")
UI_FEATURES = ("orbit_mouse", "pan_mouse", "zoom_wheel", "view_cube", "mode_wireframe", "mode_solid", "mode_realistic", "exploded_slider", "section_cut",
               "pick_selects_part", "appearance_live", "texture", "decal", "fin_sides", "cluster_editor", "radial_position", "aid_layout", "aid_fins",
               "aid_vehicle", "aid_one_undo", "budget_table", "margins_table", "iteration_recorded", "bom_costs", "bom_csv", "checklist_progress",
               "design_log", "part_notes", "export_rkt", "export_cdx1", "export_obj", "export_stl", "export_svg", "export_dxf", "export_pdf",
               "import_rkt", "import_cdx1", "fidelity_report", "template_preview", "units", "results_stay_current")
FPS_COMPONENTS = 200              # PLAN 8.11: 2-D and 3-D >= 60 fps with 200 components on UHD 620
FPS_MIN = 60.0
FRAME_WORK_MS = 4.0               # a quarter of a 60 Hz frame for the page; the rest is the graphics chip's
DRAWS_MAX = 700
TRIANGLES_MAX = 1_500_000
LAPTOP_GPU = "UHD"
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx")
NEW_CODE = ("design/mesh.py", "design/meshfiles.py", "design/interchange.py", "design/rocksim.py", "design/rasaero.py", "design/aids.py",
            "design/build.py", "design/drawings.py", "design/drawfiles.py", "api/t24.py")
NEW_JS = ("designer/view3d.js", "designer/aids.js", "designer/budgets.js", "designer/parts.js", "designer/exports.js", "designer/cluster.js")
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
UI_SOURCES = ("webview2", "chrome-cloud", "github-windows-webview2")
RUN_HINT = "tools/run_T24.py all"
PLAN_ROWS = ("RockSim, RASAero exchange (DES-13)", "Meshes and drawings (DES-13, STR-07)", "Design aids (DES-11)", "3-D view (UX-RD4)")
OPEN = "open"


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    """x is a finite number with |x| <= tol (a missing number is not)."""
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def need(eng, part: str):
    if not eng:
        return None, f"results/T24/engine.json not measured yet ({RUN_HINT})"
    if eng.get("source") not in ENGINE_SOURCES:
        return None, f"engine.json measured in {eng.get('source')!r}, not one of {', '.join(ENGINE_SOURCES)}"
    p = eng.get(part)
    if not p:
        return None, f"engine.json has no '{part}' ({RUN_HINT})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, f"results/T24/ui.json not measured yet ({RUN_HINT})"
    if ui.get("source") not in UI_SOURCES:
        return None, f"ui.json from {ui.get('source')!r}, not one of {', '.join(UI_SOURCES)}"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


# ----------------------------------------------------------------------------- engine checks

def _roundtrip(eng, fmt: str, cases):
    p, why = need(eng, "roundtrip")
    if p is None:
        return False, why
    rows = {r.get("case"): r for r in p.get("rows") or [] if r.get("format") == fmt}
    probs, worst = [], {"mass": 0.0, "cg": 0.0, "cp": 0.0, "margin": 0.0}
    for c in cases:
        r = rows.get(c)
        if not r or r.get("error"):
            probs.append(f"{c}: {(r or {}).get('error') or 'not tried'}")
            continue
        for k, f, tol in (("mass", "mass_rel", MASS_TOL), ("cg", "cg_of_length", CG_TOL_LEN), ("cp", "cp_of_length", CP_TOL_LEN),
                          ("margin", "margin_cal", MARGIN_TOL)):
            if not _le(r.get(f), tol):
                probs.append(f"{c}: {k} off by {r.get(f)} (<= {tol})")
            else:
                worst[k] = max(worst[k], abs(_num(r[f])))
        if not _num(r.get("mass_kg")) > 0:
            probs.append(f"{c}: no mass")
    if probs:
        return _fail(probs)
    return True, (f"{len(cases)} designs: worst mass {worst['mass'] * 100:.3f} %, CG {worst['cg'] * 100:.3f} % and CP {worst['cp'] * 100:.3f} % of length, "
                  f"margin {worst['margin']:.3f} cal")


def r1(eng):
    return _roundtrip(eng, "rkt", EXAMPLES + STUDIES)


def r2(eng):
    return _roundtrip(eng, "CDX1", CDX1_CASES)


def r3(eng):
    p, why = need(eng, "fidelity")
    if p is None:
        return False, why
    rows, probs, lines = p.get("rows") or [], [], 0
    want = {(c, f) for c in EXAMPLES + STUDIES for f in ("rkt", "CDX1")}
    have = {(r.get("case"), r.get("format")) for r in rows}
    probs += [f"{c} {f}: no report" for c, f in sorted(want - have)]
    for r in rows:
        if r.get("silent"):
            probs.append(f"{r.get('case')} {r.get('format')}: changed without a line: {r['silent'][:3]}")
        lines += int(r.get("lines") or 0)
    if not lines:
        probs.append("no report has a line")
    planted = p.get("planted") or {}
    if planted.get("found") is not True:
        probs.append("a loss planted on purpose was not found by the comparison")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} reports, {lines} lines; every changed field named; a planted loss is found"


def r4(eng):
    p, why = need(eng, "hostile")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    for f in ("rkt", "CDX1"):
        got = {r.get("id"): r for r in rows if r.get("format") == f}
        for h in HOSTILE:
            r = got.get(h)
            if not r or r.get("refused") is not True or not r.get("code"):
                probs.append(f"{f} {h}: {(r or {}).get('raised') or 'not refused'}")
        z = (p.get("fuzz") or {}).get(f) or {}
        if not _num(z.get("files")) >= FUZZ_MIN:
            probs.append(f"{f}: {z.get('files')} damaged files (>= {FUZZ_MIN})")
        if z.get("other_exceptions") != 0:
            probs.append(f"{f}: {z.get('other_exceptions')} damaged files raised something else ({z.get('first')})")
    if probs:
        return _fail(probs)
    return True, f"{len(HOSTILE)} hostile files refused in each format; {FUZZ_MIN}+ damaged files each, no other error"


def m1(eng):
    p, why = need(eng, "meshes")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    if len(rows) < MESHES_MIN:
        probs.append(f"{len(rows)} meshes (>= {MESHES_MIN})")
    missing = set(PART_TYPES) - {r.get("type") for r in rows}
    if missing:
        probs.append(f"no mesh of {sorted(missing)}")
    for r in rows:
        for k in ("open_edges", "wrong_edges"):
            if r.get(k) != 0:
                probs.append(f"{r.get('id')}: {r.get(k)} {k.replace('_', ' ')}")
        for k in ("volume_rel", "stl_volume_rel", "obj_volume_rel"):
            if not _le(r.get(k), VOLUME_TOL):
                probs.append(f"{r.get('id')}: {k} {r.get(k)} (<= {VOLUME_TOL})")
            else:
                worst = max(worst, abs(_num(r[k])))
        if r.get("stl_open_edges") != 0:
            probs.append(f"{r.get('id')}: STL has {r.get('stl_open_edges')} open edges")
    if (p.get("planted") or {}).get("found") is not True:
        probs.append("a mesh with a hole made on purpose passed the check")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} meshes of {len(PART_TYPES)} part types closed; volumes within {worst * 100:.3f} % (<= {VOLUME_TOL * 100:g} %), also read back"


def m2(eng):
    p, why = need(eng, "scene3d")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    missing = set(EXAMPLES + STUDIES) - {r.get("case") for r in rows}
    if missing:
        probs.append(f"not compared: {sorted(missing)}")
    probs += [f"{r.get('case')}: boxes differ by {r.get('max_difference_m')} m at {r.get('where')}" for r in rows if not _le(r.get("max_difference_m"), BOX_TOL_M)]
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} designs: 3-D and 2-D boxes equal within {max(_num(r['max_difference_m']) for r in rows) * 1000:.4f} mm"


def f1(eng):
    p, why = need(eng, "fin_files")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    for fmt, tol in (("svg", SVG_TOL_M), ("dxf", DXF_TOL_M)):
        rs = [r for r in rows if r.get("format") == fmt]
        if len(rs) < FIN_FILES_MIN:
            probs.append(f"{len(rs)} {fmt} files (>= {FIN_FILES_MIN})")
        for r in rs:
            if not _le(r.get("max_deviation_m"), tol) or r.get("points_equal") is not True:
                probs.append(f"{r.get('id')}.{fmt}: {r.get('max_deviation_m')} m off (<= {tol})")
            if fmt == "svg" and r.get("true_size") is not True:
                probs.append(f"{r.get('id')}.svg: its page size is not in millimetres")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} files: largest deviation {max(_num(r['max_deviation_m']) for r in rows):.1e} m"


def pdf1(eng):
    p, why = need(eng, "templates")
    if p is None:
        return False, why
    rows, probs, pages = p.get("rows") or [], [], 0
    for k in PDF_KINDS:
        for paper in PAPERS:
            if not any(r.get("kind") == k and r.get("paper") == paper for r in rows):
                probs.append(f"{k} on {paper}: not drawn")
    for r in rows:
        n = f"{r.get('id')} {r.get('paper')}"
        pages += int(r.get("pages") or 0)
        if r.get("bars") != r.get("pages") or not r.get("pages"):
            probs.append(f"{n}: {r.get('bars')} scale bars on {r.get('pages')} pages")
        for f in ("bar_error_mm", "outline_error_mm"):
            if not _le(r.get(f), PDF_TOL_MM):
                probs.append(f"{n}: {f} {r.get(f)} (<= {PDF_TOL_MM})")
        if r.get("covered") is not True:
            probs.append(f"{n}: a part of the drawing is on no page")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} PDFs, {pages} pages: bar and outline at true size within {PDF_TOL_MM} mm, nothing cut off"


def p2(doc):
    if doc is None:
        return OPEN, "print one template at 100 %, measure its 100 mm bar, then run: run_T24.py printed --mm <what the ruler says>"
    v = _num(doc.get("measured_mm"))
    ok = math.isfinite(v) and abs(v - 100.0) <= PRINT_TOL_MM
    return ok, f"the 100 mm bar measures {doc.get('measured_mm')} mm (within {PRINT_TOL_MM} mm)"


def d1(eng):
    p, why = need(eng, "aids")
    if p is None:
        return False, why
    probs = []
    for k in ("fins", "vehicle", "layout"):
        if len(p.get(k) or []) < AID_CASES_MIN:
            probs.append(f"{k}: {len(p.get(k) or [])} cases (>= {AID_CASES_MIN})")
    wm = wa = 0.0
    for r in p.get("fins") or []:
        e = abs(_num(r.get("margin_cal")) - _num(r.get("target_cal")))
        if not _le(e, MARGIN_TOL_CAL):
            probs.append(f"fins {r.get('id')}: margin {r.get('margin_cal')} for {r.get('target_cal')} cal")
        else:
            wm = max(wm, e)
    for r in p.get("vehicle") or []:
        e = abs(_num(r.get("apogee_m")) / _num(r.get("target_m")) - 1.0) if _num(r.get("target_m")) else math.nan
        if not _le(e, APOGEE_TOL):
            probs.append(f"vehicle {r.get('id')}: {r.get('apogee_m')} m for {r.get('target_m')} m")
        else:
            wa = max(wa, e)
    for r in (p.get("layout") or []) + (p.get("vehicle") or []):
        for f in ("motor_fits", "stable", "rail_exit_ok"):
            if r.get(f) is not True:
                probs.append(f"{r.get('id')}: {f} {r.get(f)}")
    im = p.get("impossible") or {}
    if im.get("refused") is not True or not im.get("message"):
        probs.append("an impossible target was not refused with a reason")
    if probs:
        return _fail(probs)
    return True, f"margin within {wm:.4f} cal, apogee within {wa * 100:.2f} %; every vehicle holds its motor, stable, fast enough off the rail"


def c1(eng):
    p, why = need(eng, "clusters")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if not {"custom", "scaled", "rotated", "radial"} <= {f for r in rows for f in r.get("features") or []}:
        probs.append("custom, scaled, rotated and radial clusters are not all tried")
    for r in rows:
        for k in ("mass_rel", "cg_rel", "inertia_rel", "motors_rel"):
            if not _le(r.get(k), BY_HAND_TOL):
                probs.append(f"{r.get('id')}: {k} {r.get(k)}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} clusters equal the same tubes placed by hand"


def b1(eng):
    p, why = need(eng, "budgets")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if {r.get("case") for r in rows} != set(EXAMPLES):
        probs.append("not every example has a budget")
    for r in rows:
        for k in ("mass_rel", "impulse_rel", "margins_rel"):
            if not _le(r.get(k), BY_HAND_TOL):
                probs.append(f"{r.get('case')}: {k} {r.get(k)}")
        if r.get("unassigned_parts") != 0:
            probs.append(f"{r.get('case')}: {r.get('unassigned_parts')} parts in no subsystem")
    if (p.get("iterations") or {}).get("kept") is not True:
        probs.append("recorded iterations change with the design")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} budgets add up to the design's mass and impulse; margins as the live numbers; iterations kept"


def b2(eng):
    p, why = need(eng, "bom")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if len(rows) < len(EXAMPLES):
        probs.append(f"{len(rows)} parts lists (>= {len(EXAMPLES)})")
    for r in rows:
        for k in ("total_rel", "stages_rel", "mass_rel"):
            if not _le(r.get(k), BY_HAND_TOL):
                probs.append(f"{r.get('case')}: {k} {r.get(k)}")
        for k in ("csv_equal", "every_part_listed"):
            if r.get(k) is not True:
                probs.append(f"{r.get('case')}: {k} {r.get(k)}")
    if (p.get("checklist") or {}).get("counts") is not True:
        probs.append("the checklist's progress is not the count of done steps")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} parts lists: totals per stage by hand; CSV equal; checklist counts"


def n1(eng):
    p, why = need(eng, "stale")
    if p is None:
        return False, why
    by, probs = {r.get("edit"): r.get("stays") for r in p.get("rows") or []}, []
    for e in ("colour", "texture", "decal", "note", "hide", "lock", "log", "budget", "cost", "checklist", "iteration"):
        if by.get(e) is not True:
            probs.append(f"{e}: results {'went stale' if e in by else 'not tried'}")
    if by.get("length") is not False:
        probs.append("a changed length left the results current")
    if probs:
        return _fail(probs)
    return True, "11 kinds of edit leave results current; a changed length does not"


def z1(eng):
    p, why = need(eng, "unchanged")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append("the commit compared with is not recorded")
    for c in EXAMPLES:
        for k in ("mass", "live", "scene", "input_hash"):
            r = next((x for x in rows if x.get("case") == c and x.get("what") == k), None)
            if not r or not r.get("before") or r.get("before") != r.get("now"):
                probs.append(f"{c} {k}: {'differs' if r else 'not compared'}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} digests equal {p['before_commit'][:7]}"


def a1(eng):
    p, why = need(eng, "api")
    if p is None:
        return False, why
    probs = [f"{f}: {p.get(f)}" for f in API_FEATURES if p.get(f) is not True]
    if probs:
        return _fail(probs)
    return True, f"{len(API_FEATURES)} features answered"


# ----------------------------------------------------------------------------- page checks

def p3(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, cov, feat = [], u.get("ids") or {}, u.get("features") or {}
    for i in T24_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    probs += [f"feature {f}: {feat.get(f)}" for f in UI_FEATURES if feat.get(f) is not True]
    for k in ("console_errors", "external_requests"):
        if u.get(k) != 0:
            probs.append(f"{u.get(k)} {k.replace('_', ' ')}")
    if probs:
        return _fail(probs)
    return True, f"{len(T24_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


def p4(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    sw, probs, worst = u.get("page_switch") or {}, [], 0.0
    for key in NEW_TABS:
        r = sw.get(key) or {}
        first, rest = _num(r.get("first_ms")), [_num(x) for x in r.get("later_ms") or []]
        if not (math.isfinite(first) and first < PAGE_SWITCH_MS):
            probs.append(f"{key}: first visit {r.get('first_ms')} ms (< {PAGE_SWITCH_MS:g})")
        if len(rest) < LATER_VISITS_MIN:
            probs.append(f"{key}: {len(rest)} later visits (>= {LATER_VISITS_MIN})")
        elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in rest):
            probs.append(f"{key}: later worst {max(rest):.1f} ms (< {PAGE_SWITCH_MS:g})")
        else:
            worst = max(worst, first, *rest)
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} tabs, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms (< {PAGE_SWITCH_MS:g})"


def p5(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs, c = [], u.get("contrast") or {}
    for th in THEMES:
        t = c.get(th) or {}
        if not _num(t.get("samples")) >= CONTRAST_SAMPLES_MIN:
            probs.append(f"{th}: {t.get('samples')} samples (>= {CONTRAST_SAMPLES_MIN})")
        if not _num(t.get("worst_text")) >= TEXT_CONTRAST:
            probs.append(f"{th}: text {t.get('worst_text')} ({t.get('worst_text_where')}) (>= {TEXT_CONTRAST})")
        if not _num(t.get("worst_line")) >= LINE_CONTRAST:
            probs.append(f"{th}: lines {t.get('worst_line')} ({t.get('worst_line_where')}) (>= {LINE_CONTRAST})")
        missing = set(NEW_TABS) - set(t.get("tabs") or [])
        if missing:
            probs.append(f"{th}: not sampled on {sorted(missing)}")
    if probs:
        return _fail(probs)
    return True, f"{len(THEMES)} themes on every new tab: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}"


def p6(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    k, probs = u.get("keyboard") or {}, []
    for key in NEW_TABS:
        r = (k.get("tabs") or {}).get(key)
        if not r:
            probs.append(f"{key}: not walked")
        elif not (_num(r.get("focusable")) > 0 and r.get("reached") == r.get("focusable")):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab")
    for f in ("view3d_turns", "view3d_moves", "view3d_zooms", "view3d_home"):
        if k.get(f) is not True:
            probs.append(f"{f}: {k.get(f)}")
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} tabs: every control reached by Tab; the 3-D view turns, moves and zooms from the keyboard"


def g1(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    b, probs = u.get("view3d") or {}, []
    if not _num(b.get("components")) >= FPS_COMPONENTS:
        probs.append(f"{b.get('components')} parts (>= {FPS_COMPONENTS})")
    if not (_num(b.get("work_ms")) > 0 and _le(b.get("work_ms"), FRAME_WORK_MS)):
        probs.append(f"{b.get('work_ms')} ms of work per frame (<= {FRAME_WORK_MS})")
    if not 0 < _num(b.get("draw_calls")) <= DRAWS_MAX:
        probs.append(f"{b.get('draw_calls')} draw calls (<= {DRAWS_MAX})")
    if not 0 < _num(b.get("triangles")) <= TRIANGLES_MAX:
        probs.append(f"{b.get('triangles')} triangles (<= {TRIANGLES_MAX})")
    if b.get("frames_differ") is not True:
        probs.append("the frames do not differ (nothing was drawn)")
    if probs:
        return _fail(probs)
    return True, (f"{b['components']} parts: {_num(b['work_ms']):.2f} ms of page work per frame (<= {FRAME_WORK_MS}), {b['draw_calls']} draw calls, "
                  f"{b['triangles']} triangles")


def g2(doc):
    if doc is None:
        return OPEN, "on the laptop, open the 3D view's frame-rate test (run_T24.ps1 -Stage laptopfps)"
    probs = []
    if LAPTOP_GPU not in str(doc.get("renderer")):
        probs.append(f"measured on {doc.get('renderer')!r}, not the laptop's {LAPTOP_GPU} graphics")
    if not _num(doc.get("components")) >= FPS_COMPONENTS:
        probs.append(f"{doc.get('components')} parts (>= {FPS_COMPONENTS})")
    if not _num(doc.get("fps")) >= FPS_MIN:
        probs.append(f"{doc.get('fps')} frames per second (>= {FPS_MIN:g})")
    if probs:
        return _fail(probs)
    return True, f"{_num(doc['fps']):.0f} frames per second with {doc['components']} parts on {doc['renderer']}"


# ----------------------------------------------------------------------------- repository checks

def k1(root: Path = ROOT):
    probs, pkg, js = [], root / "engine" / "rocketstudio", root / "app" / "ui" / "shell" / "js"
    for rel in NEW_CODE:
        f = pkg / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else [])
            probs += [f"{rel} imports {nm}" for nm in names if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES)]
    for rel in NEW_JS:
        f = js / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        for m in re.findall(r"https?://[^\s\"'`)]+", f.read_text(encoding="utf-8")):
            if not m.startswith("http://www.w3.org/"):                     # an XML namespace is a name, not an address
                probs.append(f"{rel} names {m}")
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_CODE)} engine files import no network module; {len(NEW_JS)} page files name no address"


def q2(root: Path = ROOT):
    probs = []
    plan = (root / "PLAN.md").read_text(encoding="utf-8")
    for row in PLAN_ROWS:
        line = next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), "")
        if "frozen at T24" not in line:
            probs.append(f"PLAN row '{row}' is not frozen at T24")
    if not list((root / "docs" / "adr").glob("ADR-024*.md")):
        probs.append("ADR-024 missing")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T24"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    if probs:
        return _fail(probs)
    return True, f"{len(PLAN_ROWS)} PLAN rows frozen at T24; ADR-024 present"


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t24_*.py"))
    if len(tests) < 6:
        return False, f"only {len(tests)} T24 test files"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t24" / "test_verify_T24.py")],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t24.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h2(m):
    from run_T24 import code_hash
    if not m:
        return False, f"results/T24/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, ui, printed, fps, m):
    return [
        ("R1 RockSim round trip (DES-13, CERT-05)", lambda: r1(eng)),
        ("R2 RASAero round trip (DES-13, CERT-05)", lambda: r2(eng)),
        ("R3 fidelity reports name every loss (DES-13)", lambda: r3(eng)),
        ("R4 hostile and damaged files refused (QA-02)", lambda: r4(eng)),
        ("M1 meshes closed, volumes right (DES-13)", lambda: m1(eng)),
        ("M2 3-D and 2-D views show the same rocket (DES-08)", lambda: m2(eng)),
        ("F1 fin outlines in SVG and DXF (DES-13, STR-07)", lambda: f1(eng)),
        ("P1 templates at true size (STR-07)", lambda: pdf1(eng)),
        ("P2 printed template measured by hand (STR-07)", lambda: p2(printed)),
        ("D1 design aids (DES-11)", lambda: d1(eng)),
        ("C1 clusters (DES-07)", lambda: c1(eng)),
        ("B1 budgets (DES-14)", lambda: b1(eng)),
        ("B2 parts list (DES-15)", lambda: b2(eng)),
        ("N1 notes, costs and colours stale nothing", lambda: n1(eng)),
        ("Z1 designs as before T24, bit for bit", lambda: z1(eng)),
        ("A1 API", lambda: a1(eng)),
        ("P3 page run: T24 IDs and features, 0 console errors", lambda: p3(ui)),
        ("P4 page switch < 150 ms on every new tab", lambda: p4(ui)),
        ("P5 contrast in four themes", lambda: p5(ui)),
        ("P6 keyboard reachable", lambda: p6(ui)),
        ("G1 3-D view, work per frame with 200 parts (UX-RD4)", lambda: g1(ui)),
        ("G2 3-D view, frame rate on the laptop (UX-RD4)", lambda: g2(fps)),
        ("K1 nothing reaches out", k1),
        ("Q2 frozen rows, ADR-024", q2),
        ("U1 T24 unit tests", u1),
        ("H2 results current", lambda: h2(m)),
    ]


def verdict(rows: list[tuple[str, object, str]], eng, ui) -> tuple[str, int]:
    """The last line and the exit code: 1 as soon as one check failed; an open check is counted, never called a pass."""
    failed, waiting = [r[0] for r in rows if r[1] is not True and r[1] is not OPEN], [r[0].split()[0] for r in rows if r[1] is OPEN]
    where = f" (engine: {(eng or {}).get('source')}, page: {(ui or {}).get('source')})"
    if failed:
        return f"verify_T24: FAIL ({len(failed)} failed)", 1
    if waiting:
        return f"verify_T24: PASS, {len(waiting)} checks open: {', '.join(waiting)}{where}", 0
    return f"verify_T24: PASS{where}", 0


def main() -> int:
    eng, ui, m = load("engine.json"), load("ui.json"), load("metrics.json")
    rows = []
    for label, fn in checks(eng, ui, load("print.json"), load("laptop_fps.json"), m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        rows.append((label, ok, msg))
        print(f"[{'PASS' if ok is True else 'OPEN' if ok is OPEN else 'FAIL'}] {label}: {msg}", flush=True)
    text, code = verdict(rows, eng, ui)
    print(text)
    return code


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
