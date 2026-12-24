"""verify_T13: Rocket Designer page (PLAN 11.0 rule 4; T13 "Checks first"; UX-RD1, RD2, RD3, RD6, RD7, RD8,
DES-08 (2-D views), DES-09, DES-10, QA-04, UX-NW1, CERT-07 (Simple-mode path start); PLAN 8.7, 8.11, 8.12;
UI_SPEC 10, 11; carry-overs from ADR-011 decision 8).

Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Run with the engine venv's Python (tools/verify_T13.ps1). Reads what tools/run_T13.py measured (results/T13:
engine.json and bundle.json from source "laptop", ui/e2e.json from the installed app, source "webview2") and runs
the code checks and unit tests itself. Cloud dry runs carry other source names and never count. Thresholds are
PLAN's, written here before any T13 code, and never loosened (PLAN 11.0 rule 4).

Page path, measured in the installed app on the laptop (T13 "Checks first", QA-04, UX-PF1)
  Q1  QA-04 live-edit budget (PLAN 8.7 "Live apogee budget <= 200 ms", KICKOFF QA-04): the whole page path,
      edit -> numbers on screen. (a) dragging a fin in the 2-D view: >= 30 drag steps, the time from each step's
      input event to the first paint that shows stability margin AND apogee computed from that step's geometry or
      a newer one is <= 200 ms for every step (worst, not median); (b) changing a mass (typed mass override): >= 10
      edits, same rule; in both, margin and apogee changed during the run, and the numbers shown at the end equal
      the sidecar's live numbers for the final geometry, recomputed without cache (<= 1e-9 relative)
  P1  2-D view >= 60 fps with 200 components on the UHD 620 (PLAN 8.11, UI_SPEC 10): a rocket of >= 200
      components; >= 3 runs of >= 3 s each of continuous pan / zoom / rotate; every frame redraws the whole view
      (outlines, rulers, CG/CP markers, hover) and then reads one pixel back, which makes the GPU finish the frame
      before the next one starts (render throughput, not the display's refresh rate); worst run >= 60 frames per
      second; the renderer is the Intel UHD 620; consecutive frames differ
  S1  page switch < 150 ms (UX-PF1, T6 P1) for the Rocket Designer: first visit and every later visit
  R1  undo/redo for every edit, 100 steps (UX-X4, PLAN 8.12 "Undo 100 steps"): from a saved project file A, the
      page makes 100 edits of mixed kinds (add, delete, move between parents, reorder, duplicate, paste, field
      edits, a fin drag, hide, lock, quick mode), saved as B (differs from A); 100 undos, saved as C; 100 redos,
      saved as D: C equals A and D equals B byte for byte. The engine does the same through the session
      (engine.json undo_file) and a drag of many steps is one undo step
  K1  keyboard only: build a 4-component rocket (nose cone, body tube, fin set, parachute) from a new project
      with no pointer event at all (the page counts trusted pointer and mouse events: 0); the design holds the four
      components, fins and parachute inside the body tube, and the mass and stability numbers are shown
  U1  Designer page run (UX-RD1, RD2, RD3, RD6, RD7, RD8, UX-NW1, DES-08, DES-09, DES-10, CERT-07): every ID has
      at least one assertion and none failed; 0 console errors; >= 8 screenshots on disk (Dark and Light at the
      UI_SPEC sizes; the owner approves them)
Engine (source "laptop"; the same code runs in the cloud as a dry run)
  L1  live numbers (DES-09, DES-10): for >= 3 rockets (one with >= 200 components, one with motors from the
      project's motor configuration), the live service's mass, CG, CP, CN_alpha, margin in calibers and in % of
      length equal rocketstudio.design.massprops.compute and rocketstudio.aero.module.analyze called directly
      (<= 1e-12 relative), and its apogee equals rocketstudio.flight.fast3dof.simulate with attitude "velocity" on
      the inputs the service documents (<= 1e-12); quick mode (mass + diameter + Cd): stability is "n/a" (None) and
      the apogee equals the 3-DOF with that mass, area and a constant Cd (<= 1e-12)
  V1  2-D side and back views to scale (DES-08): every outline the scene builder gives agrees with the model:
      overall length, body stations and radii, fin root, tip, sweep and span, back-view radii (<= 1e-9 m)
  E1  edit commands (UX-RD1, RD2, UX-X4): every command kind (add, delete, move, reorder, duplicate, paste, set,
      set on a multi-selection, hide, lock) applied then undone gives the original design; a refused edit (a part
      where it cannot sit, a locked part) changes nothing and says why; a drag of >= 30 steps is 1 undo step; every
      palette button that is disabled for a selection has a reason
  M1  carry-overs (ADR-011 decision 8): rocketstudio.design.module and rocketstudio.aero.module in
      core.modules.PROVIDERS, each with a pydantic input model; the pipeline solves "design" and "aero" for a
      project; CLI `rocketstudio design import` and `design mass` run (exit 0, mass equal to the engine's); the
      sidecar answers /v1/design/*; a motor-configuration mount named by a component id is that mount's motor
      (an unknown name is warned); .ork motors are resolved against the T10 motor library
  B1  sidecar bundle (ADR-011 decision 8): the spec ships data/parts and data/materials.json, and the built
      sidecar on the laptop holds the parts snapshot (every file of its manifest, SHA-256 equal), its LICENSE
      (Apache-2.0) and SNAPSHOT.md, and data/materials.json equal to the repository's
Code
  X1  no third-party branding in the Designer's UI strings (UI_SPEC 11 check 9) and no address off this computer
      in its code (PLAN 11.0 rule 7)
  T2  T13 unit tests (test_design_edit*.py, test_design_live*.py, test_design_scene*.py, test_api_design*.py,
      tools/t13/test_verify_T13.py): 0 failed, 0 skipped
  H1  results current: results/T13/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T13: PASS" only if all pass.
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
OUT = ROOT / "results" / "T13"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (T13 prompt, PLAN 8.7, 8.11, 8.12, UI_SPEC 10; never loosened, PLAN 11.0 rule 4)
LIVE_MS = 200.0                 # PLAN 8.7 live apogee budget, QA-04
DRAG_STEPS_MIN = 30
MASS_EDITS_MIN = 10
SHOWN_TOL = 1e-9                # numbers on screen vs the sidecar's live numbers (relative)
FPS_MIN = 60.0                  # PLAN 8.11, UI_SPEC 10
FPS_RUNS_MIN = 3
FPS_RUN_S = 3.0
VIEW_COMPONENTS = 200
PAGE_SWITCH_MS = 150.0          # UX-PF1
UNDO_STEPS = 100                # PLAN 8.12, UX-X4
KEYBOARD_TYPES = ("nose_cone", "body_tube", "trapezoid_fins", "parachute")
LIVE_TOL = 1e-12                # live service vs the engine functions called directly (relative)
LIVE_CASES_MIN = 3
SCENE_TOL = 1e-9                # m
UX_IDS = ("UX-RD1", "UX-RD2", "UX-RD3", "UX-RD6", "UX-RD7", "UX-RD8", "UX-NW1", "DES-08", "DES-09", "DES-10", "CERT-07")
SHOTS_MIN = 8
EDIT_KINDS = ("add", "delete", "move", "reorder", "duplicate", "paste", "set", "set_multi", "hide", "lock")
PROVIDERS_NEEDED = ("rocketstudio.design.module", "rocketstudio.aero.module")
SPEC_DATA = ("parts", "materials.json")
SOURCE = "laptop"
UI_SOURCE = "webview2"          # the page run in the installed app over CDP (tools/t6/launch_T6.ps1), as T9, T10, T12
RUN_HINT = "laptop: tools\\run_T13.ps1 -Stage all"
SPEC = ROOT / "app" / "sidecar" / "rocketstudio-sidecar.spec"
PAGE_FILES = ("app/ui/shell/js/pages/designer*.js", "app/ui/shell/js/pages/wizard*.js", "app/ui/shell/js/designer/*.js")
BRANDS = re.compile(r"\b(RPL|Engine Workbench|OpenRocket|ShockXRay)\b")
OFFBOX = re.compile(r"""["'`]\s*(?:https?|wss?)://(?!127\.0\.0\.1|localhost)""", re.I)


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


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


# ----------------------------------------------------------------------------- page path (installed app)

def _live_run(r: dict, label: str, steps_min: int) -> tuple[list[str], float]:
    probs = []
    lat = [_num(x) for x in (r or {}).get("latencies_ms") or []]
    if len(lat) < steps_min:
        probs.append(f"{label}: {len(lat)} steps measured (>= {steps_min})")
        return probs, math.nan
    if not all(math.isfinite(x) for x in lat):
        probs.append(f"{label}: a step never showed its numbers")
        return probs, math.nan
    worst = max(lat)
    if worst > LIVE_MS:
        probs.append(f"{label}: worst {worst:.1f} ms > {LIVE_MS:g} ms")
    for k in ("margin_changed", "apogee_changed"):
        if r.get(k) is not True:
            probs.append(f"{label}: {k.split('_')[0]} did not change on screen")
    for k in ("margin_rel_err", "apogee_rel_err"):
        if not _le(r.get(k), SHOWN_TOL):
            probs.append(f"{label}: final {k.split('_')[0]} on screen vs the sidecar {r.get(k)} (> {SHOWN_TOL:g})")
    return probs, worst


def q1(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    live = (ui.get("perf") or {}).get("live") or {}
    p1, w1 = _live_run(live.get("fin_drag"), "fin drag", DRAG_STEPS_MIN)
    p2, w2 = _live_run(live.get("mass_edit"), "mass edit", MASS_EDITS_MIN)
    if p1 or p2:
        return _fail(p1 + p2)
    eng = live.get("engine_ms_worst")
    extra = f"; sidecar compute worst {_num(eng):.1f} ms" if eng is not None else ""
    return True, (f"fin drag worst {w1:.1f} ms over {len(live['fin_drag']['latencies_ms'])} steps, mass edit worst {w2:.1f} ms over "
                  f"{len(live['mass_edit']['latencies_ms'])} edits vs <= {LIVE_MS:g} ms; final numbers equal the sidecar's{extra}")


def p1(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    v = (ui.get("perf") or {}).get("view") or {}
    runs = [r for r in v.get("runs") or [] if isinstance(r, dict)]
    good = [r for r in runs if _num(r.get("seconds")) >= FPS_RUN_S]
    probs = []
    if len(good) < FPS_RUNS_MIN:
        probs.append(f"{len(good)} runs of >= {FPS_RUN_S:g} s (need >= {FPS_RUNS_MIN})")
    else:
        worst = min(_num(r.get("fps")) for r in good)
        if not worst >= FPS_MIN:
            probs.append(f"worst {worst:.1f} fps < {FPS_MIN:g}")
    if not _num(v.get("components")) >= VIEW_COMPONENTS:
        probs.append(f"{v.get('components')} components in the view (>= {VIEW_COMPONENTS})")
    gpu = str(v.get("gpu_renderer", ""))
    if "uhd" not in gpu.lower():
        probs.append(f"renderer {gpu!r} is not the Intel UHD 620")
    if v.get("frames_differ") is not True:
        probs.append("consecutive frames did not differ (nothing was redrawn)")
    if v.get("readback_each_frame") is not True:
        probs.append("frames were not read back (throughput not measured as defined)")
    if probs:
        return _fail(probs)
    raf = v.get("raf_fps")
    return True, (f"{gpu}: worst {min(_num(r['fps']) for r in good):.0f} fps of {len(good)} runs, {int(_num(v['components']))} "
                  f"components vs >= {FPS_MIN:g}" + (f"; display-paced {_num(raf):.0f} fps" if raf is not None else ""))


def s1(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    ps = (ui.get("perf") or {}).get("page_switch") or {}
    first, rest = _num(ps.get("first_ms")), [_num(x) for x in ps.get("later_ms") or []]
    probs = []
    if not (math.isfinite(first) and first < PAGE_SWITCH_MS):
        probs.append(f"first visit {first:.1f} ms (< {PAGE_SWITCH_MS:g})")
    if len(rest) < 3:
        probs.append(f"{len(rest)} later visits measured (>= 3)")
    elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in rest):
        probs.append(f"later visits worst {max(rest):.1f} ms (< {PAGE_SWITCH_MS:g})")
    if probs:
        return _fail(probs)
    return True, f"first visit {first:.1f} ms, later worst {max(rest):.1f} ms vs < {PAGE_SWITCH_MS:g} ms"


def r1(ui, eng):
    probs = []
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        probs.append(msg)
    else:
        u = ui.get("undo") or {}
        if int(_num(u.get("steps")) if math.isfinite(_num(u.get("steps"))) else 0) < UNDO_STEPS:
            probs.append(f"page: {u.get('steps')} edits (>= {UNDO_STEPS})")
        kinds = set(u.get("kinds") or [])
        miss = [k for k in ("add", "delete", "move", "reorder", "duplicate", "paste", "set", "drag", "hide", "lock", "quick") if k not in kinds]
        if miss:
            probs.append(f"page: edit kinds not exercised: {', '.join(miss)}")
        if u.get("b_differs") is not True:
            probs.append("page: the edited file equals the original (no edit reached the file)")
        if u.get("a_equals_c") is not True:
            probs.append(f"page: after {UNDO_STEPS} undos the file differs from the original")
        if u.get("b_equals_d") is not True:
            probs.append(f"page: after {UNDO_STEPS} redos the file differs from the edited one")
    ok, msg = need(eng, "engine.json")
    if not ok:
        probs.append(msg)
    else:
        f = eng.get("undo_file") or {}
        if not _num(f.get("steps")) >= UNDO_STEPS:
            probs.append(f"engine: {f.get('steps')} edits (>= {UNDO_STEPS})")
        for k, what in (("b_differs", "edited file equals the original"), ("a_equals_c", "undo file differs"), ("b_equals_d", "redo file differs")):
            if f.get(k) is not True:
                probs.append(f"engine: {what}")
    if probs:
        return _fail(probs)
    return True, f"page and engine: {UNDO_STEPS} edits, undo -> original and redo -> edited, byte for byte"


def k1(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    k = ui.get("keyboard") or {}
    probs = []
    if k.get("pointer_events") != 0:
        probs.append(f"{k.get('pointer_events')} pointer or mouse events (keyboard only: 0)")
    types = list(k.get("types") or [])
    for t in KEYBOARD_TYPES:
        if t not in types:
            probs.append(f"no {t} built")
    inside = k.get("inside_body_tube") or []
    for t in ("trapezoid_fins", "parachute"):
        if t not in inside:
            probs.append(f"{t} is not inside the body tube")
    if k.get("numbers_shown") is not True:
        probs.append("mass and stability not shown")
    if probs:
        return _fail(probs)
    return True, f"{len(types)} components ({', '.join(types)}) with 0 pointer events; numbers shown"


def u1(ui):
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
    shots = [s for s in ui.get("screenshots") or [] if (OUT / "ui" / str(s.get("file"))).is_file()]
    if len(shots) < SHOTS_MIN:
        probs.append(f"{len(shots)} screenshots on disk (>= {SHOTS_MIN})")
    if probs:
        return _fail(probs)
    return True, f"{len(UX_IDS)} IDs, {sum(len(cov[i]) for i in UX_IDS)} assertions, 0 failed; 0 console errors; {len(shots)} screenshots"


# ----------------------------------------------------------------------------- engine

def l1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    live = eng.get("live") or {}
    cases = [c for c in live.get("cases") or [] if isinstance(c, dict)]
    probs = []
    if len(cases) < LIVE_CASES_MIN:
        probs.append(f"{len(cases)} rockets (>= {LIVE_CASES_MIN})")
    if not any(_num(c.get("components")) >= VIEW_COMPONENTS for c in cases):
        probs.append(f"no rocket with >= {VIEW_COMPONENTS} components")
    if not any(c.get("with_motors") is True for c in cases):
        probs.append("no rocket flown with the project's motor configuration")
    keys = ("mass_kg", "cg_x_m", "cp_x_m", "cna", "margin_cal", "margin_pct_length", "apogee_m")
    for c in cases:
        errs = c.get("rel_err") or {}
        for k in keys:
            if not _le(errs.get(k), LIVE_TOL):
                probs.append(f"{c.get('name')}: {k} live vs engine {errs.get(k)} (> {LIVE_TOL:g})")
        if c.get("attitude") != "velocity":
            probs.append(f"{c.get('name')}: apogee attitude {c.get('attitude')!r} (live uses 'velocity', ADR-012 decision 10)")
    q = live.get("quick") or {}
    if "stability" not in q or q.get("stability") is not None:
        probs.append(f"quick mode stability {q.get('stability', 'missing')!r} (n/a: None)")
    if not _le(q.get("apogee_rel_err"), LIVE_TOL):
        probs.append(f"quick mode apogee vs the 3-DOF {q.get('apogee_rel_err')} (> {LIVE_TOL:g})")
    if probs:
        return _fail(probs)
    ms = [_num(c.get("ms")) for c in cases if math.isfinite(_num(c.get("ms")))]
    return True, (f"{len(cases)} rockets, every number equal (<= {LIVE_TOL:g}); quick mode n/a and apogee equal"
                  + (f"; engine time worst {max(ms):.1f} ms" if ms else ""))


def v1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    cases = [c for c in (eng.get("scene") or {}).get("cases") or [] if isinstance(c, dict)]
    probs = []
    if not cases:
        probs.append("no scene measured")
    for c in cases:
        if not _num(c.get("checked")) > 0:
            probs.append(f"{c.get('name')}: nothing compared")
        if not _le(c.get("max_err_m"), SCENE_TOL):
            probs.append(f"{c.get('name')}: outline vs model {c.get('max_err_m')} m (> {SCENE_TOL:g})")
        for v in ("side", "back"):
            if not _num((c.get("items") or {}).get(v)) > 0:
                probs.append(f"{c.get('name')}: no {v}-view items")
    if probs:
        return _fail(probs)
    return True, (f"{len(cases)} rockets, {sum(int(_num(c['checked'])) for c in cases)} dimensions, worst "
                  f"{max(_num(c['max_err_m']) for c in cases):.1e} m vs {SCENE_TOL:g} m")


def e1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    e = eng.get("edits") or {}
    probs = []
    done = set(e.get("roundtrip_ok") or [])
    miss = [k for k in EDIT_KINDS if k not in done]
    if miss:
        probs.append(f"kinds not round-tripped: {', '.join(miss)}")
    if e.get("roundtrip_failures"):
        probs.append(f"round trip failed: {', '.join(map(str, e['roundtrip_failures']))[:120]}")
    if e.get("refusals_ok") is not True:
        probs.append("a refused edit changed the design or gave no reason")
    if e.get("locked_refused") is not True:
        probs.append("a locked part was edited")
    if _num(e.get("drag_steps")) < DRAG_STEPS_MIN or e.get("drag_undo_steps") != 1:
        probs.append(f"a drag of {e.get('drag_steps')} steps took {e.get('drag_undo_steps')} undo steps (1)")
    pal = e.get("palette") or {}
    if not _num(pal.get("checked")) > 0:
        probs.append("palette not checked")
    if pal.get("disabled_without_reason"):
        probs.append(f"disabled without a reason: {', '.join(pal['disabled_without_reason'])[:120]}")
    if probs:
        return _fail(probs)
    return True, (f"{len(done)} kinds round-trip; refusals keep the design and say why; drag of {e['drag_steps']} steps = 1 undo "
                  f"step; {pal['checked']} palette states, every disabled one with a reason")


def m1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    c = eng.get("carry") or {}
    probs = []
    prov = c.get("providers") or {}
    for p in PROVIDERS_NEEDED:
        if not (prov.get(p) or {}).get("input_model_is_pydantic"):
            probs.append(f"{p}: not a provider with a pydantic input model")
    if sorted(c.get("pipeline_solved") or []) != ["aero", "design"]:
        probs.append(f"pipeline solved {c.get('pipeline_solved')} (design and aero)")
    cli = c.get("cli") or {}
    if cli.get("import_rc") != 0 or cli.get("mass_rc") != 0:
        probs.append(f"CLI design import rc {cli.get('import_rc')}, mass rc {cli.get('mass_rc')}")
    if not _le(cli.get("mass_rel_err"), LIVE_TOL):
        probs.append(f"CLI mass vs engine {cli.get('mass_rel_err')}")
    routes = set(c.get("routes_ok") or [])
    for r in ("/v1/design/state", "/v1/design/edit", "/v1/design/live", "/v1/design/scene", "/v1/design/import"):
        if r not in routes:
            probs.append(f"route {r} not answered")
    ml = c.get("mount_link") or {}
    if ml.get("linked") is not True or ml.get("unknown_warned") is not True:
        probs.append(f"mount link {ml}")
    om = c.get("ork_motors") or {}
    if not _num(om.get("expected")) > 0 or om.get("resolved") != om.get("expected"):
        probs.append(f".ork motors resolved {om.get('resolved')} of {om.get('expected')}")
    if probs:
        return _fail(probs)
    return True, (f"design and aero providers (pydantic), pipeline solves both, CLI import and mass, {len(routes)} routes, "
                  f"mounts linked, {om['resolved']} .ork motors resolved")


def spec_ships(spec: Path = SPEC) -> list[str]:
    txt = spec.read_text(encoding="utf-8") if spec.is_file() else ""
    return [d for d in SPEC_DATA if not re.search(r'"data"\s*/\s*"' + re.escape(d) + '"', txt)]


def b1(bundle, spec: Path = SPEC):
    probs = [f"the sidecar spec does not ship data/{d}" for d in spec_ships(spec)]
    ok, msg = need(bundle, "bundle.json")
    if not ok:
        probs.append(msg)
    else:
        if not _num(bundle.get("snapshot_files")) > 0:
            probs.append("no parts snapshot file in the built sidecar")
        if bundle.get("snapshot_missing") or bundle.get("snapshot_mismatch"):
            probs.append(f"snapshot files missing {len(bundle.get('snapshot_missing') or [])}, differing "
                         f"{len(bundle.get('snapshot_mismatch') or [])}")
        if bundle.get("licence_apache") is not True:
            probs.append("the built sidecar has no Apache-2.0 LICENSE with the parts snapshot")
        if bundle.get("snapshot_md") is not True:
            probs.append("SNAPSHOT.md missing from the built sidecar")
        if bundle.get("materials_equal") is not True:
            probs.append("data/materials.json in the built sidecar differs from the repository's (or is missing)")
    if probs:
        return _fail(probs)
    return True, f"spec ships parts and materials; built sidecar holds {bundle['snapshot_files']} snapshot files, LICENSE, SNAPSHOT.md, materials.json"


# ----------------------------------------------------------------------------- code

def page_files(root: Path = ROOT) -> list[Path]:
    return sorted({f for p in PAGE_FILES for f in root.glob(p) if f.is_file()})


def x1(root: Path = ROOT):
    files = page_files(root)
    if not files:
        return False, "no Designer page files"
    probs = []
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            s = line.strip()
            if s.startswith("//") or s.startswith("*"):
                continue
            if BRANDS.search(line) and ".ork" not in line:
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
    tests = sorted(str(p) for pat in ("test_design_edit*.py", "test_design_live*.py", "test_design_scene*.py", "test_api_design*.py")
                   for p in unit.glob(pat))
    if len(tests) < 4:
        return False, f"only {len(tests)} T13 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t13/test_verify_T13.py")], "t13")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T13 import code_hash
    if not m:
        return False, f"results/T13/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def main() -> int:
    eng, ui, bundle, m = load("engine.json"), load("ui/e2e.json"), load("bundle.json"), load("metrics.json")
    checks = [
        ("Q1 QA-04 live margin and apogee on screen <= 200 ms (fin drag, mass edit)", lambda: q1(ui)),
        ("P1 2-D view >= 60 fps with 200 components on the UHD 620", lambda: p1(ui)),
        ("S1 page switch to the Rocket Designer < 150 ms", lambda: s1(ui)),
        ("R1 undo/redo 100 steps byte for byte (page and engine)", lambda: r1(ui, eng)),
        ("K1 keyboard only: a 4-component rocket", lambda: k1(ui)),
        ("U1 Rocket Designer page (UX-RD1-3, RD6-8, NW1, DES-08-10, CERT-07)", lambda: u1(ui)),
        ("L1 live numbers equal the engine's; quick mode", lambda: l1(eng)),
        ("V1 2-D side and back views to scale", lambda: v1(eng)),
        ("E1 edit commands, refusals, drag coalescing, palette reasons", lambda: e1(eng)),
        ("M1 carry-overs: providers, pipeline, CLI, routes, mounts, .ork motors", lambda: m1(eng)),
        ("B1 sidecar bundle: parts snapshot with licence, materials", lambda: b1(bundle)),
        ("X1 no third-party branding, no off-box address in the page", x1),
        ("T2 T13 unit tests", t2),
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
    print(f"verify_T13: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
