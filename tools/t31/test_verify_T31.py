"""Negative and positive tests of verify_T31 (T31 "Checks first"): every measured check passes data that meets its threshold, refuses data that misses it by a little,
refuses a missing part and a source nobody named. Made-up inputs only."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T31 as V  # noqa: E402

HASH = "c" * 64


@pytest.fixture(scope="module")
def engine() -> dict:
    unchanged = [{"case": f"{k}: {i}", "what": "result", "before": "a", "now": "a"} for k in V.OLD_RESULTS for i in range(2)] + [{"case": c, "what": w, "before": "b", "now": "b"} for c in V.OLD_EXAMPLES for w in ("input_hash", "file")]
    unchanged.append({"case": "history", "what": "result", "before": "h", "now": "h"})
    return {"source": "cloud", "code_hash": HASH,
            "restore": {"rows": [{"project": p, "module": "design", "changed_before": True, "design_equal": True, "undone_bytes_equal": True, "stored_bytes": 900, "restored_bytes": 900, "stored_sha256": HASH, "restored_sha256": HASH,
                                  "undo_steps": 1, "kept": {k: True for k in V.KEPT}} for p in V.OLD_EXAMPLES]},
            "rerun": {"rows": [{"module": m, "identical": True, "new_run": True} for m in V.RERUN_MODULES], "cached": [{"module": m, "solver_calls": 0, "same_values": True, "rows_added": 0} for m in V.CACHED_MODULES]},
            "recorded": {"rows": [{"module": m, "in_history": True, "design_complete": True, "versions": True, "inputs": True, "result": True, "key_results": True} for m in V.RECORDED]},
            "many": {"runs": 5000, "plotted_runs": 1000, "list_ms": 249.0, "find_ms": 249.0, "plot_ms": 999.0},
            "values": {"table": 200, "correlogram": 200, "wrong": []},
            "between": {"rows": [{"project": p, "times": 200, "worst_position_m": 0.49, "apogee_m": 1000.0, "worst_axis_deg": 0.49, "same_flight": True} for p in V.BETWEEN_FLIGHTS]},
            "grain": {"rows": [{"project": "a", "kind": "own", "times": 10, "worst_web_rel": 0.9e-9, "worst_volume_rel": 0.019}, {"project": "b", "kind": "library", "times": 10, "worst_web_rel": None, "worst_volume_rel": 0.019}]},
            "api": {f: True for f in V.API_FEATURES}, "unchanged": {"before_commit": "a" * 40, "rows": unchanged}}


@pytest.fixture(scope="module")
def page() -> dict:
    flight = {**{k: 1.25 for k in V.STATE}, "attitude": 1.4}
    states = [{"project": p, "t": float(i), "under_parachute": i > 6, "axis_drawn": 1.4 - (0.9e-9 if i <= 6 else 1.0), "shown": {**flight, "attitude": 1.4 + (0.9e-9 if i <= 6 else 1.0)}, "flight": dict(flight)} for p in V.REPLAYED for i in range(V.SAMPLES)]
    return {"source": "chrome-cloud", "ids": {i: [{"name": "n", "ok": True}] for i in V.T31_IDS}, "features": {f: True for f in V.UI_FEATURES}, "console_errors": 0, "external_requests": 0, "stray_words": 0,
            "replay_state": {"rows": states}, "replay_scale": {"rows": [{"what": w, "camera": "follow", "drawn_px": 100.9, "should_px": 100.0} for w in V.SCALE_WHAT]},
            "clock": {"rows": [{"speed": s, "replay_s": 2.0 * s * 1.029, "clock_s": 2.0} for s in V.SPEEDS]},
            "flow_frames": {"times_s": [i * 1e-5 for i in range(V.FLOW_FRAMES_MIN)], "end_s": (V.FLOW_FRAMES_MIN - 1) * 1e-5, "last_against_result": 1.0e-3, "ended_at_frame": [{"frame": 8, "difference": 0.009}, {"frame": 16, "difference": 0.009}]},
            "playback": {"renderer": "r", **{w: {"fps": 30.5, "width": 1280, "height": 640, "seconds": 3.0} for w in ("flow", "replay")}},
            "canvases": {c: {"playing_frames": 50, "hidden_frames": 0, "scrolled_away_frames": 0, "idle_fps": 9.9} for c in V.CANVASES},
            "page_switch": {k: {"first_ms": 80.0, "later_ms": [30.0] * V.LATER_VISITS_MIN} for k in V.NEW_TABS},
            "contrast": {t: {"samples": 200, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for t in V.THEMES}, "keyboard": {"tabs": {k: {"focusable": 9, "reached": 9} for k in V.NEW_TABS}},
            "windows": {s: {k: {"sideways_px": 0, "cut_off": []} for k in V.NEW_TABS} for s in V.WINDOWS}}


@pytest.fixture(scope="module")
def videos() -> dict:
    rows = []
    for what, box, shape, camera in V.VIDEOS:
        size = [1280, 720] if shape == "wide" else [720, 1280]
        rows.append({"what": what, "container": box, "shape": shape, "camera": camera, "codec": "vp9", "fps": 30, "asked_seconds": 3.0, "asked_frames": 90, "frames": 90, "duration_s": 3.0, "worst_time_error_s": 0.0 if box == "mp4" else 0.0005,
                     "width": size[0], "height": size[1], "asked_size": size, "compared": [{"frame": 9 * i, "psnr_db": 30.1, "best_match": True} for i in range(V.PSNR_FRAMES_MIN)]})
    return {"source": "chrome-cloud", "videos": rows, "sequences": [{"what": w, "asked_frames": 24, "files": 24, "names_in_order": True, "equal_to_drawn": True, "sizes_right": True} for w in ("replay", "burn", "flow")]}


@pytest.fixture(scope="module")
def webcodecs() -> dict:
    return {"source": "github-windows-webview2", "webview2": "1.2", "encoders": [{"container": "mp4", "codec": "avc1.640028", "encodes": True, "frames": 30, "asked_frames": 30, "fps": 100.0},
                                                                               {"container": "webm", "codec": "vp09.00.40.08", "encodes": True, "frames": 30, "asked_frames": 30, "fps": 100.0}]}


SIZES = {"source": "github-windows", "sidecar_bytes": 699e6, "installer_bytes": 299e6, "replay_in_build": True, "video_writer_in_build": True, "packages_as_before": True}


def edited(doc: dict, *steps) -> dict:
    """A copy with one value changed; steps: keys down to it, then the value."""
    d = copy.deepcopy(doc)
    at = d
    for k in steps[:-2]:
        at = at[k]
    at[steps[-2]] = steps[-1]
    return d


ENGINE_BAD = [(V.r1, ("restore", "rows", 0, "restored_sha256", "d" * 64)), (V.r1, ("restore", "rows", 0, "undone_bytes_equal", False)), (V.r1, ("restore", "rows", 0, "changed_before", False)), (V.r1, ("restore", "rows", 0, "undo_steps", 2)),
              (V.r1, ("restore", "rows", 0, "kept", "logbook", False)), (V.r1, ("restore", "rows", 0, "project", "x")), (V.r2, ("rerun", "rows", 3, "identical", False)), (V.r2, ("rerun", "cached", 0, "solver_calls", 1)),
              (V.r2, ("rerun", "cached", 0, "rows_added", 1)), (V.r3, ("recorded", "rows", 5, "design_complete", False)), (V.r3, ("recorded", "rows", 5, "module", "x")), (V.r4, ("many", "runs", 4999)), (V.r4, ("many", "list_ms", 251.0)),
              (V.r4, ("many", "find_ms", 251.0)), (V.r4, ("many", "plot_ms", 1001.0)), (V.r4, ("many", "plotted_runs", 999)), (V.r5, ("values", "wrong", ["a"])), (V.r5, ("values", "table", 199)), (V.l2, ("between", "rows", 0, "worst_position_m", 0.51)),
              (V.l2, ("between", "rows", 0, "worst_axis_deg", 0.51)), (V.l2, ("between", "rows", 0, "same_flight", False)), (V.l2, ("between", "rows", 0, "times", 199)), (V.l4, ("grain", "rows", 0, "worst_web_rel", 1.1e-9)),
              (V.l4, ("grain", "rows", 1, "worst_volume_rel", 0.021)), (V.l4, ("grain", "rows", 1, "kind", "own")), (V.a1, ("api", V.API_FEATURES[0], False)), (V.z1, ("unchanged", "rows", 0, "now", "z")), (V.z1, ("unchanged", "rows", -1, "case", "x"))]
PAGE_BAD = [(V.l1, ("replay_state", "rows", 0, "shown", "altitude", 1.25 * (1 + 3e-16))), (V.l1, ("replay_state", "rows", 0, "shown", "attitude", 1.4 + 1.1e-9)), (V.l1, ("replay_state", "rows", 0, "axis_drawn", 1.4 + 1.1e-9)), (V.l1, ("replay_state", "rows", 0, "axis_drawn", None)), (V.l1, ("replay_state", "rows", 0, "t", 1.0)), (V.l1, ("replay_state", "rows", 0, "flight", "mach", None)),
            (V.l3, ("replay_scale", "rows", 0, "drawn_px", 101.1)), (V.l3, ("replay_scale", "rows", 2, "what", "x")), (V.l5, ("clock", "rows", 0, "replay_s", 0.5 * 1.031)), (V.l5, ("clock", "rows", 5, "speed", 7)), (V.c1, ("flow_frames", "last_against_result", 1.2e-3)),
            (V.c1, ("flow_frames", "ended_at_frame", 0, "difference", 0.011)), (V.c1, ("flow_frames", "end_s", 1.0)), (V.c1, ("flow_frames", "times_s", [0.0, 1.0])), (V.c2, ("playback", "flow", "fps", 29.9)), (V.c2, ("playback", "flow", "width", 1279)),
            (V.c3, ("canvases", "replay", "hidden_frames", 1)), (V.c3, ("canvases", "flow", "scrolled_away_frames", 1)), (V.c3, ("canvases", "flow", "idle_fps", 10.1)), (V.c3, ("canvases", "burnback", "playing_frames", 0)), (V.p1, ("ids", "UX-F5", [])),
            (V.p1, ("ids", "UX-F5", [{"name": "n", "ok": False}])), (V.p1, ("features", "scrub", False)), (V.p1, ("console_errors", 1)), (V.p1, ("external_requests", None)), (V.p2, ("page_switch", "flight/Replay", "first_ms", 150.0)),
            (V.p2, ("page_switch", "flight/Replay", "later_ms", [30.0] * 4)), (V.p3, ("contrast", "dark", "worst_text", 4.49)), (V.p3, ("contrast", "light", "worst_line", 2.99)), (V.p3, ("contrast", "light", "tabs", [])),
            (V.p4, ("keyboard", "tabs", "explorer/Runs", "reached", 8)), (V.p5, ("windows", "1280x720", "explorer/Runs", "sideways_px", 1)), (V.p5, ("windows", "1280x720", "explorer/Runs", "cut_off", ["x"]))]
VIDEO_BAD = [(V.f1, ("videos", 0, "frames", 89)), (V.f1, ("videos", 0, "duration_s", 3.0001)), (V.f1, ("videos", 1, "duration_s", 3.0021)), (V.f1, ("videos", 0, "worst_time_error_s", 1e-4)), (V.f1, ("videos", 1, "worst_time_error_s", 0.0006)), (V.f1, ("videos", 0, "width", 1278)),
             (V.f1, ("videos", 0, "asked_frames", 91)), (V.f1, ("videos", 0, "camera", "x")), (V.f2, ("videos", 0, "compared", 0, "psnr_db", 29.9)), (V.f2, ("videos", 0, "compared", 0, "best_match", False)), (V.f2, ("videos", 0, "compared", [])),
             (V.f3, ("sequences", 0, "files", 23)), (V.f3, ("sequences", 0, "equal_to_drawn", False)), (V.f3, ("sequences", 0, "what", "x"))]
CODEC_BAD = [(V.f4, ("encoders", 0, "encodes", False)), (V.f4, ("encoders", 1, "frames", 29)), (V.f4, ("encoders", 0, "codec", "vp09")), (V.f4, ("source", "chrome-cloud"))]


def test_what_meets_the_limits_passes(engine, page, videos, webcodecs):
    for fn in dict.fromkeys(f for f, _ in ENGINE_BAD):
        assert fn(engine)[0] is True, (fn.__name__, fn(engine)[1])
    for fn in dict.fromkeys(f for f, _ in PAGE_BAD):
        assert fn(page)[0] is True, (fn.__name__, fn(page)[1])
    for fn in dict.fromkeys(f for f, _ in VIDEO_BAD):
        assert fn(videos)[0] is True, (fn.__name__, fn(videos)[1])
    assert V.f4(webcodecs)[0] is True, V.f4(webcodecs)[1]
    assert V.s1(SIZES)[0] is True


@pytest.mark.parametrize("fn,steps", ENGINE_BAD)
def test_engine_misses(engine, fn, steps):
    assert fn(edited(engine, *steps))[0] is False


@pytest.mark.parametrize("fn,steps", PAGE_BAD)
def test_page_misses(page, fn, steps):
    assert fn(edited(page, *steps))[0] is False


@pytest.mark.parametrize("fn,steps", VIDEO_BAD)
def test_video_misses(videos, fn, steps):
    assert fn(edited(videos, *steps))[0] is False


@pytest.mark.parametrize("fn,steps", CODEC_BAD)
def test_codec_misses(webcodecs, fn, steps):
    assert fn(edited(webcodecs, *steps))[0] is False


@pytest.mark.parametrize("key,bad", [("sidecar_bytes", 701e6), ("installer_bytes", 301e6), ("replay_in_build", None), ("video_writer_in_build", False), ("packages_as_before", False), ("source", "cloud")])
def test_size_misses(key, bad):
    assert V.s1({**SIZES, key: bad})[0] is False


def test_missing_parts_and_unknown_sources_fail(engine, page, videos):
    for fn in dict.fromkeys(f for f, _ in ENGINE_BAD):
        for doc in (None, {**engine, "source": "elsewhere"}, {"source": "cloud"}):
            assert fn(doc)[0] is False
    for fn in dict.fromkeys(f for f, _ in PAGE_BAD):
        for doc in (None, {**page, "source": "elsewhere"}, {"source": "chrome-cloud"}, {**page, "error": "stopped"}):
            assert fn(doc)[0] is False
    for fn in dict.fromkeys(f for f, _ in VIDEO_BAD):
        for doc in (None, {**videos, "source": "elsewhere"}, {"source": "chrome-cloud"}):
            assert fn(doc)[0] is False
    assert V.h1(None)[0] is False


def test_limits_are_the_plan_s():
    """PLAN 8.10, 8.11, 8.14, UI_SPEC 10 and PLAN 11 T31."""
    assert (V.SIDECAR_MB, V.INSTALLER_MB, V.PAGE_SWITCH_MS, V.TEXT_CONTRAST, V.LINE_CONTRAST) == (700.0, 300.0, 150.0, 4.5, 3.0)
    assert (V.PLAY_FPS, V.PLAY_WIDTH, V.PLAY_HEIGHT, V.IDLE_FPS) == (30.0, 1280, 640, 10.0)
    assert V.SAMPLES == 10 and len(V.OLD_EXAMPLES) == 10
