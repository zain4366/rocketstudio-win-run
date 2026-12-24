"""Negative tests of verify_T13: every check passes on a complete, good result and fails on each planted fault
(wrong source, a number past its threshold, a missing part, a failed assertion). No engine needed."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_T13 as v  # noqa: E402


def good_ui(tmp: Path | None = None) -> dict:
    shots = [{"file": f"shot_{i}.png"} for i in range(v.SHOTS_MIN)]
    if tmp is not None:
        (tmp / "ui").mkdir(parents=True, exist_ok=True)
        for s in shots:
            (tmp / "ui" / s["file"]).write_bytes(b"png")
    live = {"latencies_ms": [120.0] * 40, "margin_changed": True, "apogee_changed": True, "margin_rel_err": 0.0, "apogee_rel_err": 0.0}
    return {
        "source": "webview2",
        "coverage": {i: [{"name": f"{i} works", "ok": True}] for i in v.UX_IDS},
        "console_errors": 0,
        "screenshots": shots,
        "perf": {"live": {"fin_drag": dict(live), "mass_edit": dict(live, latencies_ms=[90.0] * 12), "engine_ms_worst": 70.0},
                 "view": {"runs": [{"seconds": 3.2, "fps": 75.0}] * 3, "components": 210, "gpu_renderer": "ANGLE (Intel, Intel(R) UHD Graphics 620)",
                          "frames_differ": True, "readback_each_frame": True, "raf_fps": 60.0},
                 "page_switch": {"first_ms": 60.0, "later_ms": [20.0, 25.0, 30.0]}},
        "undo": {"steps": 100, "kinds": ["add", "delete", "move", "reorder", "duplicate", "paste", "set", "drag", "hide", "lock", "quick"],
                 "b_differs": True, "a_equals_c": True, "b_equals_d": True},
        "keyboard": {"pointer_events": 0, "types": ["stage", "nose_cone", "body_tube", "trapezoid_fins", "parachute"],
                     "inside_body_tube": ["trapezoid_fins", "parachute"], "numbers_shown": True},
    }


def good_engine() -> dict:
    errs = {k: 0.0 for k in ("mass_kg", "cg_x_m", "cp_x_m", "cna", "margin_cal", "margin_pct_length", "apogee_m")}
    return {
        "source": "laptop",
        "live": {"cases": [{"name": "small", "components": 8, "with_motors": True, "rel_err": dict(errs), "attitude": "velocity", "ms": 40.0},
                           {"name": "two stage", "components": 30, "with_motors": False, "rel_err": dict(errs), "attitude": "velocity", "ms": 50.0},
                           {"name": "big", "components": 210, "with_motors": True, "rel_err": dict(errs), "attitude": "velocity", "ms": 90.0}],
                 "quick": {"stability": None, "apogee_rel_err": 0.0}},
        "scene": {"cases": [{"name": "small", "checked": 40, "max_err_m": 1e-15, "items": {"side": 8, "back": 5}}]},
        "edits": {"roundtrip_ok": list(v.EDIT_KINDS), "roundtrip_failures": [], "refusals_ok": True, "locked_refused": True,
                  "drag_steps": 40, "drag_undo_steps": 1, "palette": {"checked": 50, "disabled_without_reason": []}},
        "undo_file": {"steps": 100, "b_differs": True, "a_equals_c": True, "b_equals_d": True},
        "carry": {"providers": {p: {"input_model_is_pydantic": True} for p in v.PROVIDERS_NEEDED},
                  "pipeline_solved": ["design", "aero"], "cli": {"import_rc": 0, "mass_rc": 0, "mass_rel_err": 0.0},
                  "routes_ok": ["/v1/design/state", "/v1/design/edit", "/v1/design/live", "/v1/design/scene", "/v1/design/import"],
                  "mount_link": {"linked": True, "unknown_warned": True}, "ork_motors": {"expected": 2, "resolved": 2}},
    }


def good_bundle() -> dict:
    return {"source": "laptop", "snapshot_files": 15, "snapshot_missing": [], "snapshot_mismatch": [], "licence_apache": True,
            "snapshot_md": True, "materials_equal": True}


@pytest.fixture()
def out(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "OUT", tmp_path)
    return tmp_path


def good_spec(tmp_path: Path) -> Path:
    p = tmp_path / "spec.spec"
    p.write_text('datas += [(str(ROOT / "data" / "parts"), "data/parts"), (str(ROOT / "data" / "materials.json"), "data")]\n', encoding="utf-8")
    return p


# ----------------------------------------------------------------------------- good results pass

def test_all_good(out):
    ui, eng = good_ui(out), good_engine()
    for name, fn in (("q1", lambda: v.q1(ui)), ("p1", lambda: v.p1(ui)), ("s1", lambda: v.s1(ui)), ("r1", lambda: v.r1(ui, eng)),
                     ("k1", lambda: v.k1(ui)), ("u1", lambda: v.u1(ui)), ("l1", lambda: v.l1(eng)), ("v1", lambda: v.v1(eng)),
                     ("e1", lambda: v.e1(eng)), ("m1", lambda: v.m1(eng)), ("b1", lambda: v.b1(good_bundle(), good_spec(out)))):
        ok, msg = fn()
        assert ok, f"{name}: {msg}"


# ----------------------------------------------------------------------------- sources

@pytest.mark.parametrize("fn", ["q1", "p1", "s1", "k1", "u1"])
def test_ui_checks_need_the_installed_app(out, fn):
    ui = good_ui(out)
    ui["source"] = "chrome-cloud"
    ok, msg = getattr(v, fn)(ui)
    assert not ok and "webview2" in msg
    assert not getattr(v, fn)(None)[0]


@pytest.mark.parametrize("fn", ["l1", "v1", "e1", "m1"])
def test_engine_checks_need_the_laptop(fn):
    eng = good_engine()
    eng["source"] = "cloud-dry-run"
    assert not getattr(v, fn)(eng)[0]
    assert not getattr(v, fn)(None)[0]


# ----------------------------------------------------------------------------- Q1 QA-04

@pytest.mark.parametrize("run", ["fin_drag", "mass_edit"])
@pytest.mark.parametrize("fault", ["slow_step", "few_steps", "nan_step", "margin_static", "apogee_static", "margin_off", "apogee_off", "missing"])
def test_q1_faults(out, run, fault):
    ui = good_ui(out)
    r = ui["perf"]["live"][run]
    if fault == "slow_step":
        r["latencies_ms"][-1] = 200.1
    elif fault == "few_steps":
        r["latencies_ms"] = r["latencies_ms"][:5]
    elif fault == "nan_step":
        r["latencies_ms"][3] = None
    elif fault == "margin_static":
        r["margin_changed"] = False
    elif fault == "apogee_static":
        r["apogee_changed"] = False
    elif fault == "margin_off":
        r["margin_rel_err"] = 2e-9
    elif fault == "apogee_off":
        r["apogee_rel_err"] = None
    else:
        del ui["perf"]["live"][run]
    assert not v.q1(ui)[0]


def test_q1_exactly_200_ms_passes(out):
    ui = good_ui(out)
    ui["perf"]["live"]["fin_drag"]["latencies_ms"][0] = 200.0
    assert v.q1(ui)[0]


# ----------------------------------------------------------------------------- P1 fps

@pytest.mark.parametrize("fault", ["slow_run", "short_runs", "few_runs", "components", "gpu", "static", "no_readback"])
def test_p1_faults(out, fault):
    ui = good_ui(out)
    vw = ui["perf"]["view"]
    if fault == "slow_run":
        vw["runs"] = [{"seconds": 3.2, "fps": 75.0}, {"seconds": 3.2, "fps": 59.9}, {"seconds": 3.1, "fps": 80.0}]
    elif fault == "short_runs":
        vw["runs"] = [{"seconds": 2.9, "fps": 75.0}] * 3
    elif fault == "few_runs":
        vw["runs"] = vw["runs"][:2]
    elif fault == "components":
        vw["components"] = 199
    elif fault == "gpu":
        vw["gpu_renderer"] = "ANGLE (AMD Radeon RX 540)"
    elif fault == "static":
        vw["frames_differ"] = False
    else:
        vw["readback_each_frame"] = False
    assert not v.p1(ui)[0]


# ----------------------------------------------------------------------------- S1 page switch

@pytest.mark.parametrize("fault", ["first", "later", "few"])
def test_s1_faults(out, fault):
    ui = good_ui(out)
    ps = ui["perf"]["page_switch"]
    if fault == "first":
        ps["first_ms"] = 150.0
    elif fault == "later":
        ps["later_ms"] = [20.0, 151.0, 30.0]
    else:
        ps["later_ms"] = [20.0]
    assert not v.s1(ui)[0]


# ----------------------------------------------------------------------------- R1 undo

@pytest.mark.parametrize("fault", ["page_steps", "page_kinds", "page_a_c", "page_b_d", "page_no_edit", "eng_steps", "eng_a_c",
                                   "eng_b_d", "eng_missing", "ui_missing"])
def test_r1_faults(out, fault):
    ui, eng = good_ui(out), good_engine()
    if fault == "page_steps":
        ui["undo"]["steps"] = 99
    elif fault == "page_kinds":
        ui["undo"]["kinds"].remove("move")
    elif fault == "page_a_c":
        ui["undo"]["a_equals_c"] = False
    elif fault == "page_b_d":
        ui["undo"]["b_equals_d"] = False
    elif fault == "page_no_edit":
        ui["undo"]["b_differs"] = False
    elif fault == "eng_steps":
        eng["undo_file"]["steps"] = 50
    elif fault == "eng_a_c":
        eng["undo_file"]["a_equals_c"] = False
    elif fault == "eng_b_d":
        eng["undo_file"]["b_equals_d"] = None
    elif fault == "eng_missing":
        eng = None
    else:
        ui = None
    assert not v.r1(ui, eng)[0]


# ----------------------------------------------------------------------------- K1 keyboard

@pytest.mark.parametrize("fault", ["pointer", "missing_type", "fins_outside", "chute_outside", "no_numbers", "pointer_unknown"])
def test_k1_faults(out, fault):
    ui = good_ui(out)
    k = ui["keyboard"]
    if fault == "pointer":
        k["pointer_events"] = 1
    elif fault == "missing_type":
        k["types"].remove("parachute")
    elif fault == "fins_outside":
        k["inside_body_tube"] = ["parachute"]
    elif fault == "chute_outside":
        k["inside_body_tube"] = ["trapezoid_fins"]
    elif fault == "no_numbers":
        k["numbers_shown"] = False
    else:
        del k["pointer_events"]
    assert not v.k1(ui)[0]


# ----------------------------------------------------------------------------- U1 coverage

@pytest.mark.parametrize("fault", ["failed", "missing_id", "console", "shots"])
def test_u1_faults(out, fault):
    ui = good_ui(out)
    if fault == "failed":
        ui["coverage"]["UX-RD8"].append({"name": "drag a point", "ok": False})
    elif fault == "missing_id":
        del ui["coverage"]["UX-NW1"]
    elif fault == "console":
        ui["console_errors"] = 1
    else:
        (out / "ui" / "shot_0.png").unlink()
    assert not v.u1(ui)[0]


# ----------------------------------------------------------------------------- L1 live numbers

@pytest.mark.parametrize("fault", ["few", "no_big", "no_motors", "err", "missing_key", "attitude", "quick_stab", "quick_apogee", "quick_missing"])
def test_l1_faults(fault):
    eng = good_engine()
    lv = eng["live"]
    if fault == "few":
        lv["cases"] = lv["cases"][:2]
    elif fault == "no_big":
        lv["cases"][2]["components"] = 199
    elif fault == "no_motors":
        for c in lv["cases"]:
            c["with_motors"] = False
    elif fault == "err":
        lv["cases"][1]["rel_err"]["margin_pct_length"] = 1e-11
    elif fault == "missing_key":
        del lv["cases"][0]["rel_err"]["apogee_m"]
    elif fault == "attitude":
        lv["cases"][0]["attitude"] = "pitch"
    elif fault == "quick_stab":
        lv["quick"]["stability"] = 1.2
    elif fault == "quick_apogee":
        lv["quick"]["apogee_rel_err"] = 1e-6
    else:
        del lv["quick"]["stability"]
    assert not v.l1(eng)[0]


# ----------------------------------------------------------------------------- V1 scene

@pytest.mark.parametrize("fault", ["err", "nothing", "no_back", "no_cases"])
def test_v1_faults(fault):
    eng = good_engine()
    c = eng["scene"]["cases"][0]
    if fault == "err":
        c["max_err_m"] = 2e-9
    elif fault == "nothing":
        c["checked"] = 0
    elif fault == "no_back":
        c["items"]["back"] = 0
    else:
        eng["scene"]["cases"] = []
    assert not v.v1(eng)[0]


# ----------------------------------------------------------------------------- E1 edits

@pytest.mark.parametrize("fault", ["kind", "rt_fail", "refusal", "locked", "drag_steps", "drag_two", "palette_none", "palette_reason"])
def test_e1_faults(fault):
    eng = good_engine()
    e = eng["edits"]
    if fault == "kind":
        e["roundtrip_ok"].remove("paste")
    elif fault == "rt_fail":
        e["roundtrip_failures"] = ["move"]
    elif fault == "refusal":
        e["refusals_ok"] = False
    elif fault == "locked":
        e["locked_refused"] = False
    elif fault == "drag_steps":
        e["drag_steps"] = 10
    elif fault == "drag_two":
        e["drag_undo_steps"] = 2
    elif fault == "palette_none":
        e["palette"]["checked"] = 0
    else:
        e["palette"]["disabled_without_reason"] = ["parachute with nothing selected"]
    assert not v.e1(eng)[0]


# ----------------------------------------------------------------------------- M1 carry-overs

@pytest.mark.parametrize("fault", ["provider", "pipeline", "cli_rc", "cli_mass", "route", "mount", "unknown", "ork_some", "ork_none"])
def test_m1_faults(fault):
    eng = good_engine()
    c = eng["carry"]
    if fault == "provider":
        c["providers"]["rocketstudio.aero.module"]["input_model_is_pydantic"] = False
    elif fault == "pipeline":
        c["pipeline_solved"] = ["design"]
    elif fault == "cli_rc":
        c["cli"]["import_rc"] = 1
    elif fault == "cli_mass":
        c["cli"]["mass_rel_err"] = 1e-6
    elif fault == "route":
        c["routes_ok"].remove("/v1/design/live")
    elif fault == "mount":
        c["mount_link"]["linked"] = False
    elif fault == "unknown":
        c["mount_link"]["unknown_warned"] = False
    elif fault == "ork_some":
        c["ork_motors"]["resolved"] = 1
    else:
        c["ork_motors"] = {"expected": 0, "resolved": 0}
    assert not v.m1(eng)[0]


# ----------------------------------------------------------------------------- B1 bundle

@pytest.mark.parametrize("fault", ["spec_parts", "spec_materials", "source", "no_files", "missing", "mismatch", "licence", "md", "materials"])
def test_b1_faults(tmp_path, fault):
    spec, b = good_spec(tmp_path), good_bundle()
    if fault == "spec_parts":
        spec.write_text('(str(ROOT / "data" / "materials.json"), "data")\n', encoding="utf-8")
    elif fault == "spec_materials":
        spec.write_text('(str(ROOT / "data" / "parts"), "data/parts")\n', encoding="utf-8")
    elif fault == "source":
        b["source"] = "cloud-dry-run"
    elif fault == "no_files":
        b["snapshot_files"] = 0
    elif fault == "missing":
        b["snapshot_missing"] = ["orc/estes.orc"]
    elif fault == "mismatch":
        b["snapshot_mismatch"] = ["orc/estes.orc"]
    elif fault == "licence":
        b["licence_apache"] = False
    elif fault == "md":
        b["snapshot_md"] = False
    else:
        b["materials_equal"] = False
    assert not v.b1(b, spec)[0]


# ----------------------------------------------------------------------------- X1 branding, addresses

def test_x1_finds_branding_and_addresses(tmp_path):
    pages = tmp_path / "app/ui/shell/js/pages"
    pages.mkdir(parents=True)
    f = pages / "designer.js"
    f.write_text('// OpenRocket file import (comment only)\nconst t = "Import an OpenRocket .ork file";\nconst u = "http://127.0.0.1:1";\n',
                 encoding="utf-8")
    assert v.x1(tmp_path)[0]
    f.write_text('const t = "Looks like OpenRocket";\n', encoding="utf-8")
    assert not v.x1(tmp_path)[0]
    f.write_text('const u = "https://example.com/x";\n', encoding="utf-8")
    assert not v.x1(tmp_path)[0]
    f.unlink()
    assert not v.x1(tmp_path)[0]


# ----------------------------------------------------------------------------- H1

def test_h1_stale_and_missing(monkeypatch):
    import run_T13
    monkeypatch.setattr(run_T13, "code_hash", lambda: "a" * 64)
    assert v.h1({"code_hash": "a" * 64})[0]
    assert not v.h1({"code_hash": "b" * 64})[0]
    assert not v.h1(None)[0]


def test_code_hash_covers_the_page_and_engine():
    import run_T13
    pats = " ".join(run_T13.HASHED)
    for must in ("design/*.py", "aero/*.py", "fast3dof.py", "api/*.py", "app/ui/shell/js/*/*.js", "rocketstudio-sidecar.spec", "tools/t13/*.cjs"):
        assert must in pats, must
    h = run_T13.code_hash()
    assert len(h) == 64 and h == run_T13.code_hash()


def test_thresholds_are_plans():
    assert v.LIVE_MS == 200.0 and v.FPS_MIN == 60.0 and v.VIEW_COMPONENTS == 200 and v.UNDO_STEPS == 100
    assert v.PAGE_SWITCH_MS == 150.0 and len(v.KEYBOARD_TYPES) == 4
