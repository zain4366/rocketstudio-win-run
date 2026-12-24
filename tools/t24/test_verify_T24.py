"""Negative and positive tests of verify_T24 (T24 "Checks first"): every measured check passes data that meets its threshold, refuses data that
misses it by a little, refuses a missing part and a source nobody named, and an open check is never called a pass. Made-up inputs only."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T24 as V  # noqa: E402

CASES = V.EXAMPLES + V.STUDIES


def good_eng() -> dict:
    trip = lambda c, f: {"case": c, "format": f, "mass_kg": 1.0, "mass_rel": 0.001, "cg_of_length": 0.001, "cp_of_length": 0.001, "margin_cal": 0.01}
    mesh = lambda i, t: {"id": f"m{i}", "type": t, "open_edges": 0, "wrong_edges": 0, "volume_rel": 0.001, "stl_volume_rel": 0.001,
                         "obj_volume_rel": 0.001, "stl_open_edges": 0}
    veh = {"motor_fits": True, "stable": True, "rail_exit_ok": True}
    return {
        "source": "cloud",
        "roundtrip": {"rows": [trip(c, "rkt") for c in CASES] + [trip(c, "CDX1") for c in V.CDX1_CASES]},
        "fidelity": {"rows": [{"case": c, "format": f, "lines": 2, "silent": []} for c in CASES for f in ("rkt", "CDX1")], "planted": {"found": True}},
        "hostile": {"rows": [{"id": h, "format": f, "refused": True, "code": "X"} for h in V.HOSTILE for f in ("rkt", "CDX1")],
                    "fuzz": {f: {"files": V.FUZZ_MIN, "other_exceptions": 0} for f in ("rkt", "CDX1")}},
        "meshes": {"rows": [mesh(i, V.PART_TYPES[i % len(V.PART_TYPES)]) for i in range(V.MESHES_MIN)], "planted": {"found": True}},
        "scene3d": {"rows": [{"case": c, "max_difference_m": 5e-5, "where": "x1"} for c in CASES]},
        "fin_files": {"rows": [{"id": f"f{i}", "format": f, "max_deviation_m": 5e-10, "points_equal": True, "true_size": True}
                               for i in range(V.FIN_FILES_MIN) for f in ("svg", "dxf")]},
        "templates": {"rows": [{"id": k, "kind": k, "paper": p, "pages": 2, "bars": 2, "bar_error_mm": 0.001, "outline_error_mm": 0.001, "covered": True}
                               for k in V.PDF_KINDS for p in V.PAPERS]},
        "aids": {"fins": [{"id": f"f{i}", "margin_cal": 1.505, "target_cal": 1.5} for i in range(4)],
                 "vehicle": [{"id": f"v{i}", "apogee_m": 1005.0, "target_m": 1000.0, **veh} for i in range(4)],
                 "layout": [{"id": f"l{i}", **veh} for i in range(4)], "impossible": {"refused": True, "message": "why"}},
        "clusters": {"rows": [{"id": f, "features": [f], "mass_rel": 0.0, "cg_rel": 0.0, "inertia_rel": 0.0, "motors_rel": 0.0}
                              for f in ("custom", "scaled", "rotated", "radial")]},
        "budgets": {"rows": [{"case": c, "mass_rel": 0.0, "impulse_rel": 0.0, "margins_rel": 0.0, "unassigned_parts": 0} for c in V.EXAMPLES],
                    "iterations": {"kept": True}},
        "bom": {"rows": [{"case": c, "total_rel": 0.0, "stages_rel": 0.0, "mass_rel": 0.0, "csv_equal": True, "every_part_listed": True} for c in V.EXAMPLES],
                "checklist": {"counts": True}},
        "stale": {"rows": [{"edit": e, "stays": True} for e in ("colour", "texture", "decal", "note", "hide", "lock", "log", "budget", "cost",
                                                                "checklist", "iteration")] + [{"edit": "length", "stays": False}]},
        "unchanged": {"before_commit": "0" * 40, "rows": [{"case": c, "what": k, "before": "a", "now": "a"} for c in V.EXAMPLES
                                                          for k in ("mass", "live", "scene", "input_hash")]},
        "api": {k: True for k in V.API_FEATURES},
    }


def good_ui() -> dict:
    return {
        "source": "chrome-cloud", "ids": {i: [{"name": "x", "ok": True}] for i in V.T24_IDS}, "features": {f: True for f in V.UI_FEATURES},
        "console_errors": 0, "external_requests": 0,
        "page_switch": {t: {"first_ms": 100.0, "later_ms": [50.0] * V.LATER_VISITS_MIN} for t in V.NEW_TABS},
        "contrast": {th: {"samples": 200, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for th in V.THEMES},
        "keyboard": {"tabs": {t: {"focusable": 5, "reached": 5} for t in V.NEW_TABS},
                     **{k: True for k in ("view3d_turns", "view3d_moves", "view3d_zooms", "view3d_home")}},
        "view3d": {"components": 200, "work_ms": 1.5, "draw_calls": 300, "triangles": 500_000, "frames_differ": True},
    }


ENG = {"r1": V.r1, "r2": V.r2, "r3": V.r3, "r4": V.r4, "m1": V.m1, "m2": V.m2, "f1": V.f1, "pdf1": V.pdf1, "d1": V.d1, "c1": V.c1, "b1": V.b1,
       "b2": V.b2, "n1": V.n1, "z1": V.z1, "a1": V.a1}
PARTS = {"r1": "roundtrip", "r2": "roundtrip", "r3": "fidelity", "r4": "hostile", "m1": "meshes", "m2": "scene3d", "f1": "fin_files", "pdf1": "templates",
         "d1": "aids", "c1": "clusters", "b1": "budgets", "b2": "bom", "n1": "stale", "z1": "unchanged", "a1": "api"}
UI = {"p3": V.p3, "p4": V.p4, "p5": V.p5, "p6": V.p6, "g1": V.g1}


@pytest.mark.parametrize("name", list(ENG))
def test_good_engine_numbers_pass(name):
    ok, msg = ENG[name](good_eng())
    assert ok is True, msg


@pytest.mark.parametrize("name", list(ENG))
def test_missing_failed_or_foreign_numbers_fail(name):
    assert ENG[name](None)[0] is False
    e = good_eng()
    e["source"] = "somewhere"
    assert ENG[name](e)[0] is False
    e = good_eng()
    del e[PARTS[name]]
    assert ENG[name](e)[0] is False
    e = good_eng()
    e[PARTS[name]] = {"error": "crashed"}
    assert ENG[name](e)[0] is False


def _set(doc, path, value):
    cur = doc
    for p in path[:-1]:
        cur = cur[p]
    if value is KeyError:
        del cur[path[-1]]
    else:
        cur[path[-1]] = value


BAD = [
    ("r1", ("roundtrip", "rows", 0, "mass_rel"), 0.0101), ("r1", ("roundtrip", "rows", 1, "cg_of_length"), -0.0051),
    ("r1", ("roundtrip", "rows", 2, "cp_of_length"), 0.0101), ("r1", ("roundtrip", "rows", 3, "margin_cal"), 0.101),
    ("r1", ("roundtrip", "rows", 0, "mass_rel"), KeyError), ("r1", ("roundtrip", "rows", 0, "mass_kg"), 0.0),
    ("r2", ("roundtrip", "rows", -1, "cp_of_length"), 0.0101),
    ("r3", ("fidelity", "rows", 0, "silent"), ["nose.length_m"]), ("r3", ("fidelity", "rows"), []), ("r3", ("fidelity", "planted", "found"), False),
    ("r4", ("hostile", "rows", 0, "refused"), False), ("r4", ("hostile", "rows", 0, "code"), ""), ("r4", ("hostile", "fuzz", "rkt", "other_exceptions"), 1),
    ("r4", ("hostile", "fuzz", "CDX1", "files"), V.FUZZ_MIN - 1),
    ("m1", ("meshes", "rows", 0, "open_edges"), 1), ("m1", ("meshes", "rows", 0, "wrong_edges"), 2), ("m1", ("meshes", "rows", 0, "volume_rel"), 0.0051),
    ("m1", ("meshes", "rows", 0, "stl_volume_rel"), KeyError), ("m1", ("meshes", "rows"), []), ("m1", ("meshes", "planted", "found"), False),
    ("m2", ("scene3d", "rows", 0, "max_difference_m"), 1.1e-4), ("m2", ("scene3d", "rows"), []),
    ("f1", ("fin_files", "rows", 0, "max_deviation_m"), 1.1e-9), ("f1", ("fin_files", "rows", 0, "true_size"), False),
    ("f1", ("fin_files", "rows", 1, "points_equal"), False),
    ("pdf1", ("templates", "rows", 0, "bar_error_mm"), 0.011), ("pdf1", ("templates", "rows", 0, "bars"), 1), ("pdf1", ("templates", "rows", 0, "covered"), False),
    ("pdf1", ("templates", "rows", 0, "outline_error_mm"), None),
    ("d1", ("aids", "fins", 0, "margin_cal"), 1.511), ("d1", ("aids", "vehicle", 0, "apogee_m"), 1011.0), ("d1", ("aids", "layout", 0, "motor_fits"), False),
    ("d1", ("aids", "vehicle", 0, "rail_exit_ok"), False), ("d1", ("aids", "impossible", "refused"), False),
    ("c1", ("clusters", "rows", 0, "cg_rel"), 1e-8), ("c1", ("clusters", "rows"), []),
    ("b1", ("budgets", "rows", 0, "mass_rel"), 1e-8), ("b1", ("budgets", "rows", 0, "unassigned_parts"), 1), ("b1", ("budgets", "iterations", "kept"), False),
    ("b2", ("bom", "rows", 0, "total_rel"), 1e-8), ("b2", ("bom", "rows", 0, "csv_equal"), False), ("b2", ("bom", "checklist", "counts"), False),
    ("n1", ("stale", "rows", 0, "stays"), False), ("n1", ("stale", "rows", -1, "stays"), True),
    ("z1", ("unchanged", "rows", 0, "now"), "b"), ("z1", ("unchanged", "before_commit"), "main"),
    ("a1", ("api", "import_rkt"), False), ("a1", ("api", "undo_restores"), KeyError),
]


@pytest.mark.parametrize("name,path,value", BAD, ids=[f"{n}-{'-'.join(map(str, p))}" for n, p, _ in BAD])
def test_a_near_miss_fails(name, path, value):
    e = copy.deepcopy(good_eng())
    _set(e, path, value)
    assert ENG[name](e)[0] is False


@pytest.mark.parametrize("name", list(UI))
def test_page_checks(name):
    ok, msg = UI[name](good_ui())
    assert ok is True, msg
    assert UI[name](None)[0] is False
    u = good_ui()
    u["source"] = "unknown"
    assert UI[name](u)[0] is False


BAD_UI = [
    ("p3", ("ids", "DES-13"), []), ("p3", ("ids", "UX-RD4", 0, "ok"), False), ("p3", ("features", "section_cut"), False), ("p3", ("console_errors",), 1),
    ("p3", ("external_requests",), 1), ("p4", ("page_switch", "designer/3D view", "first_ms"), 150.0), ("p4", ("page_switch", "designer/Export", "later_ms"), [1.0]),
    ("p5", ("contrast", "light", "worst_text"), 4.4), ("p5", ("contrast", "dark", "tabs"), []), ("p6", ("keyboard", "view3d_turns"), False),
    ("p6", ("keyboard", "tabs", "designer/Budgets", "reached"), 4), ("g1", ("view3d", "components"), 199), ("g1", ("view3d", "work_ms"), 4.1),
    ("g1", ("view3d", "frames_differ"), False), ("g1", ("view3d", "draw_calls"), 0), ("g1", ("view3d", "triangles"), 1_500_001),
]


@pytest.mark.parametrize("name,path,value", BAD_UI, ids=[f"{n}-{'-'.join(map(str, p))}" for n, p, _ in BAD_UI])
def test_a_page_near_miss_fails(name, path, value):
    u = copy.deepcopy(good_ui())
    _set(u, path, value)
    assert UI[name](u)[0] is False


def test_hands_on_checks_are_open_until_measured():
    assert V.p2(None)[0] is V.OPEN and V.g2(None)[0] is V.OPEN
    assert V.p2({"measured_mm": 100.4})[0] is True and V.p2({"measured_mm": 99.4})[0] is False and V.p2({})[0] is False
    fps = {"renderer": "ANGLE (Intel, Intel(R) UHD Graphics 620)", "components": 200, "fps": 60.0}
    assert V.g2(fps)[0] is True
    assert V.g2({**fps, "fps": 59.0})[0] is False and V.g2({**fps, "renderer": "SwiftShader"})[0] is False and V.g2({**fps, "components": 10})[0] is False


def test_an_open_check_is_not_a_pass():
    rows = [("R1 a", True, ""), ("P2 b", V.OPEN, "")]
    text, code = V.verdict(rows, {"source": "cloud"}, {"source": "chrome-cloud"})
    assert code == 0 and "1 checks open: P2" in text and "cloud" in text
    assert V.verdict(rows + [("R2 c", False, "")], None, None) == ("verify_T24: FAIL (1 failed)", 1)
    assert V.verdict([("R2 c", None, "")], None, None)[1] == 1                      # neither passed nor open: failed
    assert "open" not in V.verdict(rows[:1], None, None)[0]


def test_every_check_is_listed_once():
    labels = [x[0].split()[0] for x in V.checks(None, None, None, None, None)]
    assert len(labels) == len(set(labels)) == 26
    assert set(re_ids()) == set(labels)


def re_ids():
    import re
    return re.findall(r"^  ([A-Z]\d) ", V.__doc__, re.M)
