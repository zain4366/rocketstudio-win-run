"""verify_T31: the Explorer, the launch replay, video and the playback of a sudden start (PLAN 11 T31 "Checks first"; PLAN 8.21; ADR-034).

Run with the engine venv's Python (tools/verify_T31.ps1). Reads what tools/run_T31.py measured (results/T31/engine.json), the sizes of the Windows build (results/T31/sizes.json), the page run
tools/t31/e2e_T31.cjs (results/T31/ui.json) and the videos that the page run saved, read by a decoder that shares nothing with the app (results/T31/videos.json, tools/t31/videos.py); runs the
repository checks and the unit tests itself. Results measured in the cloud or on GitHub's own Windows machines count, as for T24 to T30; the last line names the sources used.

Every threshold was written in the commit "T31: checks", before the engine code (ADR-034). Never loosened (PLAN 11.0 rule 4).

Checks
  R1  a design restored from the history equals the stored one byte for byte; one undo step gives back the bytes from before; the logbook and the like stay
  R2  a stored case run again gives the same numbers; identical inputs are not worked out again
  R3  every kind of run is in the history with its whole design, the versions and the result (EXP-01)
  R4  the runs table and the correlogram stay fast with thousands of runs
  R5  the numbers in the runs table and in the correlogram are those of the stored design and the stored result
  L1  the replay's state equals the flight's data at 10 sample times
  L2  between the stored samples the replay stays on the flight's own path
  L3  the replay is drawn to scale: the rocket, the path and the rail
  L4  the grain that burns in the replay is the motor's: burnt web of the motor's own result, volume left as the motor's result has it, in a library motor as the flight's propellant mass (FR-T31-01)
  L5  the clock: one second of replay lasts one second, at every speed
  F1  video: number of frames, duration, every frame's time and the size are exact
  F2  the decoded frames are the drawn ones
  F3  the PNG sequence: number, names and pictures
  F4  WebCodecs inside WebView2 on Windows writes MP4 (H.264) and WebM (RQ18)
  C1  sudden start: the kept frames are the solver's states at their times
  C2  playback speed of the kept frames and of the replay
  C3  canvases that nobody sees draw nothing, and idle ones at most 10 frames per second (PLAN A21)
  S1  sizes of the Windows build (PLAN 8.14); no new Python package; the video writer is in the build
  A1  every route in API_FEATURES answered as it should
  Z1  projects from before T31: saved bytes, input hashes and solved values equal the code before T31, bit for bit; a history from before T31 opens
  P1  page run: every T31 ID has >= 1 assertion and none failed; each named feature asserted; 0 console errors; 0 external requests; no bare "null" on a page
  P2  page switch < PAGE_SWITCH_MS on every tab, first and later visits
  P3  contrast as T18 in four themes on every tab
  P4  keyboard: every control of every tab reached by Tab
  P5  the smallest and the largest window of the plan: nothing cut off, no sideways scrolling
  K1  no network module in the new engine code; the page code names no address; the packed video writer is the published file and opens nothing
  Q1  PLAN rows frozen at T31, RQ18 answered; ADR-034; UI_SPEC rows; licence rows; no product name in results/T31
  U1  T31 unit tests: 0 failed, 0 skipped
  H1  results current: the code hash in results/T31/metrics.json equals the hash of the code now

Prints one line per check and "verify_T31: PASS" only if all pass.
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
OUT = ROOT / "results" / "T31"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from verify_T28 import _fail, _le, _num, _rel, _true, pytest_summary  # noqa: E402

# ---- thresholds (written in "T31: checks", before the engine code; ADR-034; never loosened, PLAN 11.0 rule 4)
OLD_EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model", "hybrid-n2o-htpb-blowdown", "hybrid-gox-htpb-regulated", "liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class")
OLD_RESULTS = ("solid", "aero", "flight", "liquid")
# R1 (PLAN 11 T31): every example, with other numbers in the project when the design comes back
KEPT = ("logbook", "build", "field_day", "simulations", "fly_day", "mode")           # what a restore leaves alone
# R2 (EXP-03)
RERUN_MODULES = ("thermo", "solid", "hybrid", "liquid", "nozzle", "design", "aero", "environment", "recovery", "flight", "structures", "mc")
CACHED_MODULES = ("solid", "aero", "flight")
# R3 (EXP-01)
RECORDED = ("thermo", "solid", "design", "aero", "flight", "mc", "opt", "cfd")
# R4
MANY_RUNS, LIST_MS, FIND_MS, PLOT_MS, PLOT_RUNS_MIN = 5000, 250.0, 250.0, 1000.0, 1000
# R5
VALUES_MIN = 200
# L1 (PLAN 11 T31)
SAMPLES = 10
REPLAYED = ("l1-generic-h", "knsb-dual-deploy", "three-stage-model")
STATE = ("altitude", "x_east", "y_north", "speed", "mach", "acceleration", "vz", "propellant_mass")
AXIS_RAD = 1e-9                                                                   # of the axis above the horizon against the flight's own attitude
# L2: 200 times between the samples, against the flight solver's own continuous solution
BETWEEN_TIMES, BETWEEN_HEIGHT, BETWEEN_AXIS_DEG = 200, 5e-4, 0.5                 # of the apogee; degrees
BETWEEN_FLIGHTS = ("l1-generic-h", "l2-generic-j", "l3-generic-m", "knsb-dual-deploy", "rocketpy-valetudo", "three-stage-model")
# L3
SCALE_TOL, SCALE_WHAT = 0.01, ("rocket", "path", "rail")
# L4
WEB_TOL, VOLUME_TOL, GRAIN_TIMES = 1e-9, 0.02, 10
# L5
CLOCK_TOL, SPEEDS = 0.03, (0.25, 0.5, 1, 2, 4, 8)
# F1, F2 (PLAN 11 T31): what | container | shape | camera
VIDEOS = (("replay", "mp4", "wide", "moving"), ("replay", "webm", "tall", "fixed"), ("burn", "mp4", "tall", "fixed"), ("burn", "webm", "wide", "moving"), ("flow", "mp4", "wide", "moving"), ("flow", "webm", "tall", "fixed"))
FRAMES_MIN = 60
TIME_UNIT = {"mp4": 1e-6, "webm": 0.5e-3 + 1e-6}                                  # WebM writes times in whole milliseconds; MP4 in a unit in which every frame's time is exact
PSNR_DB, PSNR_FRAMES_MIN = 30.0, 10
# F3
PNG_FRAMES_MIN = 24
# F4 (RQ18)
WEBVIEW_SOURCES = ("webview2", "github-windows-webview2")
CODECS = (("mp4", "avc"), ("webm", "vp9"))
# C1
FLOW_FRAMES_MIN, HALF, AGAIN = 24, 1.1e-3, 0.01                                   # rounding to 11 binary digits; a run that ends at a frame's time against that frame
# C2 (UI_SPEC 10)
PLAY_FPS, PLAY_WIDTH, PLAY_HEIGHT = 30.0, 1280, 640
# C3 (PLAN A21)
IDLE_FPS, CANVASES = 10.0, ("replay", "burnback", "flow")
# S1 (PLAN 8.14)
SIDECAR_MB, INSTALLER_MB = 700.0, 300.0
API_FEATURES = ("runs_listed", "runs_filtered", "runs_searched", "runs_sorted_and_paged", "empty_history_said", "run_details", "run_details_name_the_differences", "unknown_run_refused", "tag_added", "tag_removed", "bad_tag_refused", "tag_filter",
                "delete_runs", "delete_keeps_the_others", "csv", "columns_listed", "correlogram_points", "unknown_column_refused", "too_many_columns_refused", "restore_design", "restore_one_undo", "restore_brings_results_back", "restore_as_new_project",
                "restore_old_run_inputs_only", "restore_same_design_said", "rerun_same", "rerun_says_new_versions", "rerun_monte_carlo", "rerun_cfd_said", "monte_carlo_recorded", "optimiser_recorded", "failed_run_recorded", "old_history_opens",
                "replay_six_dof", "replay_three_dof", "replay_stages", "replay_air_brakes", "replay_no_flight_said", "replay_stale_said", "replay_grain_own_motor", "replay_grain_library_motor", "replay_parachutes",
                "video_saved", "video_too_large_refused", "video_wrong_type_refused", "sequence_saved", "sequence_wrong_name_refused", "frames_kept", "frames_of_another_result_refused", "frames_deleted_with_the_result", "search_finds")
# pages
PAGE_SWITCH_MS = 150.0             # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5                # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 40
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("explorer/Runs", "explorer/Correlogram", "flight/Replay", "solid/Burnback", "flowfield/Field")
WINDOWS = ("1280x720", "1536x864", "1920x1080")
T31_IDS = ("EXP-01", "EXP-02", "EXP-03", "UX-EX1", "UX-EX2", "FLT-12", "UX-F5", "RPT-03", "CFD-09", "UX-CF5", "UX-X2")
UI_FEATURES = ("runs_table", "runs_filter_module", "runs_filter_status", "runs_search", "runs_sort", "runs_more", "tag_add", "tag_filter", "tag_remove", "run_inspector", "inspector_differences", "restore", "restore_undo", "restore_other_project", "rerun",
               "delete_confirm", "delete", "csv", "empty_history", "correlogram", "correlogram_choose", "correlogram_brush", "correlogram_click_inspector", "correlogram_restore", "correlogram_colour", "correlogram_keyboard",
               "replay_opens", "play_pause", "space_plays", "space_leaves_controls_alone", "scrub", "speeds", "step_keys", "events_on_the_bar", "camera_ground", "camera_follow", "camera_onboard", "camera_cinematic", "motor_cut_open", "hud", "hud_units",
               "parachutes_drawn", "stages_drawn", "linked_plot", "own_grain_said", "drawn_grain_said", "no_flight_said", "stale_said", "drag_turns_camera", "reduced_motion_still",
               "record_dialog", "record_wide", "record_tall", "record_progress", "record_cancel", "record_png_sequence", "record_no_encoder_said", "burn_video", "burn_image_sequence", "flow_video", "flow_image_sequence", "flow_transient_player",
               "flow_scrub", "flow_frame_counter", "flow_time", "flow_steady_has_no_player", "flow_frames_after_reopen", "units", "help_opens")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx", "http.server", "socketserver")
NEW_CODE = ("explore/__init__.py", "explore/columns.py", "explore/restore.py", "explore/runs.py", "flight/replay.py", "cfd_host/frames.py", "api/t31.py")
NEW_JS = ("pages/explorer_runs.js", "pages/explorer_matrix.js", "pages/flight_replay.js", "replay/state.js", "replay/camera.js", "replay/draw.js", "replay/player.js", "video/record.js", "video/dialog.js", "cfd/frames.js")
UNIT_FILES_MIN = 6
VENDOR, VENDOR_LICENCE = "mediabunny", "MPL-2.0"
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
UI_SOURCES = ("webview2", "chrome-cloud", "chrome-github", "github-windows-webview2")
SIZE_SOURCES = ("laptop", "github-windows")
RUN_HINT = "tools/run_T31.py"
PLAN_ROWS = ("History of runs (EXP-01 to EXP-03)", "Launch replay (FLT-12)", "Video export (RPT-03)", "Playback of a sudden start (CFD-09)", "Pages (UX-EX1, UX-EX2, UX-F5, UX-CF5)")
UI_ROWS = ("UX-EX1", "UX-EX2", "UX-F5", "UX-CF5")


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
        return None, f"results/T31/{name}.json not measured yet ({RUN_HINT} {name})"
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


# ----------------------------------------------------------------------------- the history of runs

def r1(eng):
    p, why = need(eng, "restore")
    if p is None:
        return False, why
    rows, probs, n = p.get("rows") or [], [], 0
    for name in OLD_EXAMPLES:
        mine = [r for r in rows if r.get("project") == name]
        if not mine:
            probs.append(f"{name}: not measured")
        for r in mine:
            bad = [k for k in ("changed_before", "design_equal", "undone_bytes_equal") if r.get(k) is not True]
            if not (_num(r.get("stored_bytes")) > 0 and re.fullmatch(r"[0-9a-f]{64}", str(r.get("stored_sha256"))) and r.get("stored_sha256") == r.get("restored_sha256")):
                bad.append(f"{r.get('restored_bytes')} bytes for {r.get('stored_bytes')}")
            if r.get("undo_steps") != 1:
                bad.append(f"{r.get('undo_steps')} undo steps")
            bad += [f"{k} touched" for k in KEPT if (r.get("kept") or {}).get(k) is not True]
            if bad:
                probs.append(f"{name}, run of {r.get('module')}: {', '.join(map(str, bad))}")
            n += 1
    return _fail(probs) if probs else (True, f"{n} designs of {len(OLD_EXAMPLES)} projects restored: equal byte for byte, one step to undo, the bytes from before after it; {len(KEPT)} other parts of the project untouched")


def r2(eng):
    p, why = need(eng, "rerun")
    if p is None:
        return False, why
    rows, probs = {r.get("module"): r for r in p.get("rows") or []}, []
    probs += [f"{m}: {rows.get(m)}" for m in RERUN_MODULES if (rows.get(m) or {}).get("identical") is not True or (rows.get(m) or {}).get("new_run") is not True]
    cached = {r.get("module"): r for r in p.get("cached") or []}
    for m in CACHED_MODULES:
        r = cached.get(m) or {}
        if r.get("solver_calls") != 0 or r.get("same_values") is not True or r.get("rows_added") != 0:
            probs.append(f"{m} solved twice: {r}")
    return _fail(probs) if probs else (True, f"{len(RERUN_MODULES)} kinds of run repeated: every number the same; {len(CACHED_MODULES)} solved with the same inputs again: no solver ran")


def r3(eng):
    p, why = need(eng, "recorded")
    if p is None:
        return False, why
    rows, probs = {r.get("module"): r for r in p.get("rows") or []}, []
    for m in RECORDED:
        r = rows.get(m) or {}
        bad = [k for k in ("in_history", "design_complete", "versions", "inputs", "result", "key_results") if r.get(k) is not True]
        if bad:
            probs.append(f"{m}: without {', '.join(bad)}")
    return _fail(probs) if probs else (True, f"{len(RECORDED)} kinds of run in the history with the whole design, the versions, the inputs and the result")


def r4(eng):
    p, why = need(eng, "many")
    if p is None:
        return False, why
    probs = [f"{p.get('runs')} runs (>= {MANY_RUNS})"] if not _num(p.get("runs")) >= MANY_RUNS else []
    probs += [f"correlogram of {p.get('plotted_runs')} runs (>= {PLOT_RUNS_MIN})"] if not _num(p.get("plotted_runs")) >= PLOT_RUNS_MIN else []
    for k, top in (("list_ms", LIST_MS), ("find_ms", FIND_MS), ("plot_ms", PLOT_MS)):
        if not 0 < _num(p.get(k)) <= top:
            probs.append(f"{k} {p.get(k)} (<= {top:g})")
    return _fail(probs) if probs else (True, f"{p['runs']} runs: a page of the table {_num(p['list_ms']):.0f} ms (<= {LIST_MS:g}), a search {_num(p['find_ms']):.0f} ms (<= {FIND_MS:g}), "
                                             f"the correlogram of {p['plotted_runs']} runs {_num(p['plot_ms']):.0f} ms (<= {PLOT_MS:g})")


def r5(eng):
    p, why = need(eng, "values")
    if p is None:
        return False, why
    probs = [f"{k}: {p.get(k)} compared (>= {VALUES_MIN})" for k in ("table", "correlogram") if not _num(p.get(k)) >= VALUES_MIN]
    if p.get("wrong") != []:
        probs.append(f"differ: {str(p.get('wrong'))[:300]}")
    return _fail(probs) if probs else (True, f"{p['table']} numbers of the table and {p['correlogram']} points of the correlogram equal the stored ones exactly")


# ----------------------------------------------------------------------------- the replay

def l1(ui):
    p, why = need_ui(ui, "replay_state")
    if p is None:
        return False, why
    probs, n, worst = [], 0, 0.0
    for name in REPLAYED:
        rows = [r for r in p.get("rows") or [] if r.get("project") == name]
        if len({r.get("t") for r in rows}) < SAMPLES:
            probs.append(f"{name}: {len({r.get('t') for r in rows})} sample times (>= {SAMPLES})")
        for r in rows:
            shown, flight = r.get("shown") or {}, r.get("flight") or {}
            for k in STATE:
                if flight.get(k) is None or shown.get(k) != flight.get(k):
                    probs.append(f"{name}, t = {r.get('t')} s, {k}: {shown.get(k)} shown, {flight.get(k)} in the flight")
                n += 1
            if r.get("under_parachute") is not True:
                both = [abs(_num(x) - _num(flight.get("attitude"))) for x in (shown.get("attitude"), r.get("axis_drawn"))]           # the number and the drawing
                if not all(e <= AXIS_RAD for e in both):
                    probs.append(f"{name}, t = {r.get('t')} s: axis {shown.get('attitude')} rad above the horizon, drawn at {r.get('axis_drawn')}, {flight.get('attitude')} in the flight")
                else:
                    worst = max(worst, *both)
        if not any(r.get("under_parachute") is not True for r in rows):
            probs.append(f"{name}: no sample before the parachute")
    return _fail(probs) if probs else (True, f"{len(REPLAYED)} flights at {SAMPLES} sample times or more: {n} numbers equal bit for bit, the rocket's axis within {worst:.0e} rad (<= {AXIS_RAD:g})")


def l2(eng):
    p, why = need(eng, "between")
    if p is None:
        return False, why
    rows, probs, high, turn = {r.get("project"): r for r in p.get("rows") or []}, [], 0.0, 0.0
    for name in BETWEEN_FLIGHTS:
        r = rows.get(name) or {}
        a, b = _num(r.get("worst_position_m")) / _num(r.get("apogee_m")) if _num(r.get("apogee_m")) > 0 else math.nan, _num(r.get("worst_axis_deg"))
        if not _num(r.get("times")) >= BETWEEN_TIMES or not a <= BETWEEN_HEIGHT or not b <= BETWEEN_AXIS_DEG or r.get("same_flight") is not True:
            probs.append(f"{name}: {r}")
        else:
            high, turn = max(high, a), max(turn, b)
    return _fail(probs) if probs else (True, f"{len(BETWEEN_FLIGHTS)} flights at {BETWEEN_TIMES} times between the samples: position within {high * 100:.3f} % of the apogee (<= {BETWEEN_HEIGHT * 100:g} %), axis within {turn:.2f} deg (<= {BETWEEN_AXIS_DEG:g})")


def l3(ui):
    p, why = need_ui(ui, "replay_scale")
    if p is None:
        return False, why
    probs, worst = [], 0.0
    for w in SCALE_WHAT:
        rows = [r for r in p.get("rows") or [] if r.get("what") == w]
        if not rows:
            probs.append(f"{w}: not measured")
        for r in rows:
            e = _rel(r.get("drawn_px"), r.get("should_px"))
            if not _le(e, SCALE_TOL) or not _num(r.get("drawn_px")) >= 50:
                probs.append(f"{w}, {r.get('camera')}: {r.get('drawn_px')} px drawn, {r.get('should_px')} px to scale")
            else:
                worst = max(worst, abs(e))
    return _fail(probs) if probs else (True, f"{len(p['rows'])} lengths in the picture within {worst * 100:.2f} % of the true size at their distance (<= {SCALE_TOL * 100:g} %)")


def l4(eng):
    p, why = need(eng, "grain")
    if p is None:
        return False, why
    probs, web, vol, kinds = [], 0.0, 0.0, set()
    for r in p.get("rows") or []:
        kinds.add(r.get("kind"))
        a, b = _num(r.get("worst_web_rel")) if r.get("kind") == "own" else 0.0, _num(r.get("worst_volume_rel"))
        if not a <= WEB_TOL or not b <= VOLUME_TOL or not _num(r.get("times")) >= GRAIN_TIMES:
            probs.append(f"{r.get('project')} ({r.get('kind')}): burnt web off by {r.get('worst_web_rel')}, volume by {r.get('worst_volume_rel')} at {r.get('times')} times")
        else:
            web, vol = max(web, a), max(vol, b)
    if kinds != {"own", "library"}:
        probs.append(f"kinds of motor measured: {sorted(map(str, kinds))} (own and library)")
    return _fail(probs) if probs else (True, f"{len(p['rows'])} motors at {GRAIN_TIMES} times or more: burnt web within {web:.0e} of the motor's result (<= {WEB_TOL:g}), volume of the drawn grain within {vol * 100:.2f} % of the propellant left (<= {VOLUME_TOL * 100:g} %)")


def l5(ui):
    p, why = need_ui(ui, "clock")
    if p is None:
        return False, why
    rows, probs, worst = {r.get("speed"): r for r in p.get("rows") or []}, [], 0.0
    for s in SPEEDS:
        r = rows.get(s) or {}
        e = _rel(r.get("replay_s"), s * _num(r.get("clock_s")))
        if not _le(e, CLOCK_TOL) or not _num(r.get("clock_s")) >= 1.5:
            probs.append(f"{s}x: {r.get('replay_s')} s of flight in {r.get('clock_s')} s")
        else:
            worst = max(worst, abs(e))
    return _fail(probs) if probs else (True, f"{len(SPEEDS)} speeds: within {worst * 100:.1f} % of the clock (<= {CLOCK_TOL * 100:g} %)")


# ----------------------------------------------------------------------------- video

def _videos(vid):
    p, why = need(vid, "videos", "videos", UI_SOURCES)
    if p is None:
        return None, why
    rows, probs = {(r.get("what"), r.get("container"), r.get("shape"), r.get("camera")): r for r in p}, []
    probs += [f"{' '.join(v)}: not measured" for v in VIDEOS if v not in rows]
    return (None, "; ".join(probs)) if probs else (rows, "")


def f1(vid):
    rows, why = _videos(vid)
    if rows is None:
        return False, why
    probs, frames = [], 0
    for v in VIDEOS:
        r, name, unit = rows[v], " ".join(v), TIME_UNIT[v[1]]
        asked, fps = _num(r.get("asked_frames")), _num(r.get("fps"))
        if not asked >= FRAMES_MIN or asked != round(_num(r.get("asked_seconds")) * fps):
            probs.append(f"{name}: {r.get('asked_frames')} frames asked for {r.get('asked_seconds')} s at {r.get('fps')}")
        if r.get("frames") != r.get("asked_frames"):
            probs.append(f"{name}: {r.get('frames')} frames, asked for {r.get('asked_frames')}")
        if not _num(r.get("worst_time_error_s")) <= unit:
            probs.append(f"{name}: a frame is {r.get('worst_time_error_s')} s off its time (<= {unit:g})")
        if not abs(_num(r.get("duration_s")) - asked / fps if fps > 0 else math.nan) <= 2 * unit:
            probs.append(f"{name}: lasts {r.get('duration_s')} s, {r.get('asked_frames')} frames at {r.get('fps')} last {asked / fps if fps > 0 else '?'} s")
        w, h = _num(r.get("width")), _num(r.get("height"))
        if [r.get("width"), r.get("height")] != r.get("asked_size") or not ((w * 9 == h * 16) if v[2] == "wide" else (w * 16 == h * 9)):
            probs.append(f"{name}: {r.get('width')} x {r.get('height')}, asked for {r.get('asked_size')}")
        frames += int(_num(r.get("frames"))) if math.isfinite(_num(r.get("frames"))) else 0
    return _fail(probs) if probs else (True, f"{len(VIDEOS)} videos, {frames} frames: number, duration and size as asked; every frame at its own time ({', '.join(sorted({str(rows[v].get('codec')) for v in VIDEOS}))})")


def f2(vid):
    rows, why = _videos(vid)
    if rows is None:
        return False, why
    probs, low = [], math.inf
    for v in VIDEOS:
        r, name = rows[v], " ".join(v)
        got = r.get("compared") or []
        if len(got) < PSNR_FRAMES_MIN:
            probs.append(f"{name}: {len(got)} frames compared (>= {PSNR_FRAMES_MIN})")
        for q in got:
            if not _num(q.get("psnr_db")) >= PSNR_DB or q.get("best_match") is not True:
                probs.append(f"{name}, frame {q.get('frame')}: {q.get('psnr_db')} dB (>= {PSNR_DB:g}), nearest to its own picture: {q.get('best_match')}")
            else:
                low = min(low, _num(q["psnr_db"]))
    return _fail(probs) if probs else (True, f"{len(VIDEOS)} videos, {sum(len(rows[v]['compared']) for v in VIDEOS)} decoded frames against the drawn pictures: at least {low:.1f} dB (>= {PSNR_DB:g}), each nearest to its own picture")


def f3(vid):
    p, why = need(vid, "sequences", "videos", UI_SOURCES)
    if p is None:
        return False, why
    probs, n = [], 0
    for what in ("replay", "burn", "flow"):
        r = next((r for r in p if r.get("what") == what), None)
        if not r or not _num(r.get("asked_frames")) >= PNG_FRAMES_MIN or r.get("files") != r.get("asked_frames") or r.get("names_in_order") is not True or r.get("equal_to_drawn") is not True or r.get("sizes_right") is not True:
            probs.append(f"{what}: {r}")
        else:
            n += r["files"]
    return _fail(probs) if probs else (True, f"3 sequences, {n} PNG files: numbered in order, every picture equal to the drawn one, point for point")


def f4(wc):
    p, why = need(wc, "encoders", "webcodecs", WEBVIEW_SOURCES)
    if p is None:
        return False, why + " (RQ18: it has to be the app's own WebView2)"
    probs, text = [], []
    for container, family in CODECS:
        r = next((r for r in p if r.get("container") == container and str(r.get("codec", "")).startswith({"avc": "avc", "vp9": "vp"}[family])), None)
        if not r or r.get("encodes") is not True or r.get("frames") != r.get("asked_frames") or not _num(r.get("frames")) > 0:
            probs.append(f"{container} with {family}: {r}")
        else:
            text.append(f"{container} {r['codec']} at {_num(r.get('fps')):.0f} frames per second")
    return _fail(probs) if probs else (True, f"WebView2 {wc.get('webview2')}: {'; '.join(text)} ({wc['source']})")


# ----------------------------------------------------------------------------- the flow field in time; canvases

def c1(ui):
    p, why = need_ui(ui, "flow_frames")
    if p is None:
        return False, why
    probs, t = [], [_num(x) for x in p.get("times_s") or []]
    if len(t) < FLOW_FRAMES_MIN or any(not b > a for a, b in zip(t, t[1:])) or t[:1] != [0.0]:
        probs.append(f"{len(t)} frames (>= {FLOW_FRAMES_MIN}), times from {t[:1]} rising: {all(b > a for a, b in zip(t, t[1:]))}")
    if t and _num(p.get("end_s")) != t[-1]:
        probs.append(f"the last frame is at {t[-1]} s, the run ended at {p.get('end_s')} s")
    if not _num(p.get("last_against_result")) <= HALF:
        probs.append(f"last frame against the finished field {p.get('last_against_result')} (<= {HALF:g})")
    again = p.get("ended_at_frame") or []
    if len(again) < 2:
        probs.append(f"{len(again)} runs ended at a frame's time (>= 2)")
    probs += [f"frame {r.get('frame')}: {r.get('difference')} from a run that ends there (<= {AGAIN:g})" for r in again if not _num(r.get("difference")) <= AGAIN]
    return _fail(probs) if probs else (True, f"{len(t)} frames of a sudden start, 0 to {t[-1] * 1000:.3f} ms; the last is the finished field to {_num(p['last_against_result']):.0e} (<= {HALF:g}); "
                                             f"{len(again)} runs that end at a frame's time differ from it by {max(_num(r['difference']) for r in again) * 100:.2f} % at most (<= {AGAIN * 100:g} %)")


def c2(ui):
    p, why = need_ui(ui, "playback")
    if p is None:
        return False, why
    probs, text = [], []
    for what in ("flow", "replay"):
        r = p.get(what) or {}
        big = _num(r.get("width")) >= PLAY_WIDTH and _num(r.get("height")) >= PLAY_HEIGHT
        if not big or not _num(r.get("fps")) >= PLAY_FPS or not _num(r.get("seconds")) >= 2:
            probs.append(f"{what}: {r.get('fps')} frames per second at {r.get('width')} x {r.get('height')} over {r.get('seconds')} s (>= {PLAY_FPS:g} at {PLAY_WIDTH} x {PLAY_HEIGHT})")
        else:
            text.append(f"{what} {_num(r['fps']):.0f}")
    return _fail(probs) if probs else (True, f"frames per second at {PLAY_WIDTH} x {PLAY_HEIGHT} or more: {', '.join(text)} (>= {PLAY_FPS:g}; {p.get('renderer')})")


def c3(ui):
    p, why = need_ui(ui, "canvases")
    if p is None:
        return False, why
    probs, idle = [], 0.0
    for c in CANVASES:
        r = p.get(c) or {}
        if r.get("hidden_frames") != 0 or r.get("scrolled_away_frames") != 0 or not 0 <= _num(r.get("idle_fps")) <= IDLE_FPS or not _num(r.get("playing_frames")) > 0:
            probs.append(f"{c}: {r}")
        else:
            idle = max(idle, _num(r["idle_fps"]))
    return _fail(probs) if probs else (True, f"{len(CANVASES)} canvases: 0 frames on a hidden tab or scrolled out of sight, at most {idle:.1f} per second when idle (<= {IDLE_FPS:g})")


# ----------------------------------------------------------------------------- build, routes, old projects

def s1(sz):
    if not sz:
        return False, f"results/T31/sizes.json not measured yet (the Windows build; {RUN_HINT} sizes)"
    if sz.get("source") not in SIZE_SOURCES:
        return False, f"sizes.json from {sz.get('source')!r}, not one of {', '.join(SIZE_SOURCES)}"
    side, inst, probs = _num(sz.get("sidecar_bytes")) / 1e6, _num(sz.get("installer_bytes")) / 1e6, []
    if not 0 < side <= SIDECAR_MB or not 0 < inst <= INSTALLER_MB:
        probs.append(f"sidecar {side:.0f} MB (<= {SIDECAR_MB:g}), installer {inst:.0f} MB (<= {INSTALLER_MB:g})")
    probs += _true(sz, ("replay_in_build", "video_writer_in_build", "packages_as_before"), "build")
    return _fail(probs) if probs else (True, f"sidecar {side:.0f} MB (<= {SIDECAR_MB:g}), installer {inst:.0f} MB (<= {INSTALLER_MB:g}), no new Python package ({sz['source']})")


def a1(eng):
    p, why = need(eng, "api")
    if p is None:
        return False, why
    probs = _true(p, API_FEATURES, "api")
    return _fail(probs) if probs else (True, f"{len(API_FEATURES)} features answered as they should")


def z1(eng):
    p, why = need(eng, "unchanged")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append("the commit compared with is not recorded")
    for kind in OLD_RESULTS:
        if sum(str(r.get("case")).startswith(kind) and r.get("what") == "result" for r in rows) < 2:
            probs.append(f"{kind}: fewer than 2 solved results compared")
    for c in OLD_EXAMPLES:
        probs += [f"{c} {k}: not compared" for k in ("input_hash", "file") if not any(r.get("case") == c and r.get("what") == k for r in rows)]
    if not any(r.get("case") == "history" and r.get("what") == "result" for r in rows):
        probs.append("a history written by the code before T31: not opened")
    probs += [f"{r.get('case')} {r.get('what')}: differs" for r in rows if not r.get("before") or r.get("before") != r.get("now")]
    if probs:
        return _fail(probs)
    return True, f"{len(OLD_EXAMPLES)} projects, {sum(r.get('what') == 'result' for r in rows)} results and a history, {len(rows)} digests equal {p['before_commit'][:7]}"


# ----------------------------------------------------------------------------- the page run

def p1(ui):
    cov, why = need_ui(ui)
    if cov is None:
        return False, why
    probs, feat = [], ui.get("features") or {}
    for i in T31_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    probs += [f"feature {f}: {feat.get(f)}" for f in UI_FEATURES if feat.get(f) is not True]
    probs += [f"{ui.get(k)} {k.replace('_', ' ')}" for k in ("console_errors", "external_requests", "stray_words") if ui.get(k) != 0]
    return _fail(probs) if probs else (True, f"{len(T31_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests")


def p2(ui):
    sw, why = need_ui(ui, "page_switch")
    if sw is None:
        return False, why
    probs, worst = [], 0.0
    for key in NEW_TABS:
        r = sw.get(key) or {}
        times = [_num(r.get("first_ms")), *(_num(x) for x in r.get("later_ms") or [])]
        if len(times) < LATER_VISITS_MIN + 1:
            probs.append(f"{key}: {len(times) - 1} later visits (>= {LATER_VISITS_MIN})")
        elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in times):
            probs.append(f"{key}: {[round(x, 1) for x in times]} ms (< {PAGE_SWITCH_MS:g})")
        else:
            worst = max(worst, *times)
    return _fail(probs) if probs else (True, f"{len(NEW_TABS)} tabs, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms (< {PAGE_SWITCH_MS:g})")


def p3(ui):
    c, why = need_ui(ui, "contrast")
    if c is None:
        return False, why
    probs = []
    for th in THEMES:
        t = c.get(th) or {}
        if not _num(t.get("samples")) >= CONTRAST_SAMPLES_MIN:
            probs.append(f"{th}: {t.get('samples')} samples (>= {CONTRAST_SAMPLES_MIN})")
        if not _num(t.get("worst_text")) >= TEXT_CONTRAST:
            probs.append(f"{th}: text {t.get('worst_text')} ({t.get('worst_text_where')}) (>= {TEXT_CONTRAST})")
        if not _num(t.get("worst_line")) >= LINE_CONTRAST:
            probs.append(f"{th}: lines {t.get('worst_line')} ({t.get('worst_line_where')}) (>= {LINE_CONTRAST})")
        if missing := set(NEW_TABS) - set(t.get("tabs") or []):
            probs.append(f"{th}: not sampled on {sorted(missing)}")
    return _fail(probs) if probs else (True, f"{len(THEMES)} themes on {len(NEW_TABS)} tabs: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}")


def p4(ui):
    k, why = need_ui(ui, "keyboard")
    if k is None:
        return False, why
    probs, tabs = [], k.get("tabs") or {}
    for key in NEW_TABS:
        r = tabs.get(key) or {}
        if not (_num(r.get("focusable")) > 0 and r.get("reached") == r.get("focusable")):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab")
    return _fail(probs) if probs else (True, f"{len(NEW_TABS)} tabs: every control reached by Tab")


def p5(ui):
    w, why = need_ui(ui, "windows")
    if w is None:
        return False, why
    probs = []
    for size in WINDOWS:
        for key in NEW_TABS:
            r = (w.get(size) or {}).get(key)
            if not r:
                probs.append(f"{size} {key}: not looked at")
            elif r.get("sideways_px") != 0 or r.get("cut_off") != []:
                probs.append(f"{size} {key}: {r.get('sideways_px')} px sideways, cut off {str(r.get('cut_off'))[:100]}")
    return _fail(probs) if probs else (True, f"{len(NEW_TABS)} tabs in {len(WINDOWS)} window sizes: nothing cut off")


# ----------------------------------------------------------------------------- repository checks

def k1(root: Path = ROOT):
    probs, pkg, js = [], root / "engine" / "rocketstudio", root / "app" / "ui" / "shell" / "js"
    for rel in NEW_CODE:
        f = pkg / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else ([node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else [])
            probs += [f"{rel} imports {nm}" for nm in names if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES)]
    for rel in NEW_JS:
        f = js / rel
        if not f.is_file():
            probs.append(f"{rel} missing")
            continue
        probs += [f"{rel} names {m}" for m in re.findall(r"https?://[^\s\"'`)]+", f.read_text(encoding="utf-8")) if not m.startswith("http://www.w3.org/")]
    try:
        shell = root / "app" / "ui" / "shell"
        v = next(e for e in json.loads((shell / "vendor" / "manifest.json").read_text(encoding="utf-8")).get("packages") or [] if str(e.get("name")).lower() == VENDOR)
        if v.get("licence") != VENDOR_LICENCE or not v.get("version") or not re.fullmatch(r"[0-9a-f]{40}", str(v.get("commit"))):
            probs.append(f"{VENDOR}: licence {v.get('licence')}, version {v.get('version')}, commit {v.get('commit')}")
        for e in v.get("files") or []:
            if hashlib.sha256((shell / e["path"]).read_bytes()).hexdigest() != e.get("sha256"):
                probs.append(f"{e['path']} is not the published file")
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        probs.append(f"{VENDOR} is not in the vendor manifest ({type(exc).__name__}: {exc})")
    return _fail(probs) if probs else (True, f"{len(NEW_CODE)} engine files open no connection; {len(NEW_JS)} page files name no address; {VENDOR} is the published file")


def q1(root: Path = ROOT):
    probs = []
    plan, spec, lic, notice = ((root / f).read_text(encoding="utf-8") for f in ("PLAN.md", "UI_SPEC.md", "docs/licences.md", "NOTICE.md"))
    for row in PLAN_ROWS:
        if "frozen at T31" not in next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), ""):
            probs.append(f"PLAN row '{row}' is not frozen at T31")
    if not any(ln.startswith("| RQ18 ") and "Answered" in ln for ln in plan.splitlines()):
        probs.append("PLAN does not say that RQ18 is answered")
    probs += [f"UI_SPEC has no change row for {i}" for i in UI_ROWS if not any(i in ln and "T31" in ln for ln in spec.splitlines() if ln.startswith("|"))]
    if not list((root / "docs" / "adr").glob("ADR-034*.md")):
        probs.append("ADR-034 missing")
    for text, name in ((lic, "docs/licences.md"), (notice, "NOTICE.md")):
        if not any(VENDOR in ln.lower() and VENDOR_LICENCE in ln for ln in text.splitlines()):
            probs.append(f"{name} does not name {VENDOR} with {VENDOR_LICENCE}")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T31"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    return _fail(probs) if probs else (True, f"{len(PLAN_ROWS)} PLAN rows frozen at T31, RQ18 answered; {len(UI_ROWS)} UI_SPEC rows; ADR-034; licence rows of {VENDOR}")


def u1():
    tests = sorted(str(p) for p in (ROOT / "engine" / "tests" / "unit").glob("test_t31_*.py"))
    if len(tests) < UNIT_FILES_MIN:
        return False, f"only {len(tests)} T31 test files (>= {UNIT_FILES_MIN})"
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t31" / "test_verify_T31.py")],
                       capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=str(ROOT / "engine")), cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t31.txt").write_text((p.stdout + p.stderr).replace(str(Path.home()), "~"), encoding="utf-8")
    tail = pytest_summary(p.stdout)
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h1(m):
    if not m:
        return False, f"results/T31/metrics.json missing ({RUN_HINT} report)"
    from run_T31 import code_hash
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, sz, ui, vid, wc, m):
    return [
        ("R1 restored designs, byte for byte (EXP-02)", lambda: r1(eng)),
        ("R2 run again, and not worked out twice (EXP-03)", lambda: r2(eng)),
        ("R3 every kind of run recorded (EXP-01)", lambda: r3(eng)),
        ("R4 thousands of runs", lambda: r4(eng)),
        ("R5 numbers of the table and the correlogram", lambda: r5(eng)),
        ("L1 replay state against the flight's data (FLT-12)", lambda: l1(ui)),
        ("L2 between the samples", lambda: l2(eng)),
        ("L3 the replay to scale", lambda: l3(ui)),
        ("L4 the burning grain", lambda: l4(eng)),
        ("L5 the clock", lambda: l5(ui)),
        ("F1 frames and duration of the videos (RPT-03)", lambda: f1(vid)),
        ("F2 the videos show what was drawn", lambda: f2(vid)),
        ("F3 PNG sequences", lambda: f3(vid)),
        ("F4 WebCodecs in WebView2 (RQ18)", lambda: f4(wc)),
        ("C1 frames of a sudden start (CFD-09)", lambda: c1(ui)),
        ("C2 playback speed", lambda: c2(ui)),
        ("C3 canvases that rest (A21)", lambda: c3(ui)),
        ("S1 sizes of the build (PLAN 8.14)", lambda: s1(sz)),
        ("A1 API", lambda: a1(eng)),
        ("Z1 projects as before T31, bit for bit", lambda: z1(eng)),
        ("P1 page run: IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard", lambda: p4(ui)),
        ("P5 window sizes", lambda: p5(ui)),
        ("K1 nothing reaches out", k1),
        ("Q1 frozen rows, RQ18, ADR-034, licences", q1),
        ("U1 T31 unit tests", u1),
        ("H1 results current", lambda: h1(m)),
    ]


def main() -> int:
    eng, sz, ui, vid, wc, m = (load(f"{n}.json") for n in ("engine", "sizes", "ui", "videos", "webcodecs", "metrics"))
    failed = 0
    for label, fn in checks(eng, sz, ui, vid, wc, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        failed += ok is not True
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T31: FAIL ({failed} failed)" if failed else f"verify_T31: PASS (engine: {eng['source']}, build: {sz['source']}, page: {ui['source']}, WebCodecs: {wc['source']})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
