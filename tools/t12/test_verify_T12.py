"""Negative tests of verify_T12: every check passes on a complete, good result and fails on each planted fault
(wrong source, a number past its threshold, a missing part, an unexplained miss). No engine needed."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_T12 as v  # noqa: E402

FILES = [f"Example {i}.ork" for i in range(17)]
GRID = [0.01, 0.1, 0.2, 0.3, 0.5, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.5, 2.0]


def good_engine() -> dict:
    badges = []
    for mach in (0.1, 0.3, 0.5, 0.7, 0.79, 0.8, 0.9, 1.0, 1.1, 1.2, 1.5, 2.0, 3.0):
        for alpha, sl in ((0.0, 12.0), (12.0, 12.0), (2.0, 4.0)):
            want = "ESTIMATE" if mach >= 0.8 else ("OUTSIDE VALIDATED RANGE" if (alpha > 10 or sl < 6) else "VERIFIED")
            badges.append({"mach": mach, "alpha_deg": alpha, "slender": sl, "cp": want, "cna": want, "cd": want})
    return {
        "source": "laptop",
        "barrowman_example": {"rows": [{"example": e, "ours_cp": 20.8, "printed_cp": 20.8, "err_rel_length": 0.001, "page": "p. 29"}
                                       for e in ("ARCON-HI booster", "ARCON-HI sustainer", "Recruiter")]},
        "badges": {"rows": badges, "api_rows_carry_badge": True},
        "compressibility": {"subsonic_fin_rel_max": 1e-15, "subsonic_samples": 18, "supersonic_fin_rel_max": 1e-15,
                            "supersonic_samples": 16, "max_step": {q: 0.004 for q in ("cna", "cp", "cd_total", "cd_friction",
                                                                                      "cd_pressure", "cd_base")}},
        "fin_lift": {"rows": [{"kind": k, "name": f"{k} {i}", "mach": 2.0, "ours": 2.0, "reference": 2.0, "rel": 0.0, "judged": True}
                              for k, n in v.FIN_LIFT_MIN.items() for i in range(n)]},
        "drag_closed_forms": {k: {"ours": 1.0, "closed": 1.0, "rel": 0.0} for k in v.DRAG_PIECES},
        "power_on": {"on_le_off_everywhere": True, "base_equal_motor_cd": 0.0},
        "roll": {k: {"rel": 2e-6} for k in v.ROLL_CASES},
        "dynamics": {**{k: {"rel": 0.0} for k in v.DYN_KEYS}, "resonance": {"warned_when_crossing": True, "silent_when_not": True}},
        "stability": {"t0_vs_launch_cal": 0.0, "burnout_vs_burnout_cal": 0.0, "samples": 40, "alpha_wind_rel": 0.0,
                      "body_lift_included": True},
        "warnings": {**{k: {"warned": True, "named": True} for k in v.WARN_NAMES}, "clean_warnings": 0},
        "sweep": {k: {"points": 30, "csv_roundtrip": True, "units_in_header": True} for k in v.SWEEP_VARS},
        "pitch_term": {"no_wind_vertical_rel": 1e-9},
    }


def good_ref() -> dict:
    return {"source": "laptop", "openrocket_version": "24.12", "examples_in_program": 17,
            "files": [{"file": f, "sha256": f"{i:064x}", "configs": [{"id": "c0", "cp": {"x_m": 0.3}}, {"id": "c1", "cp": {"x_m": 0.3}}]}
                      for i, f in enumerate(FILES)]}


def good_cert() -> dict:
    rows = [{"file": f, "config": c, "cp_rel_length": 0.002, "margin_diff_cal": 0.02} for f in FILES for c in ("c0", "c1")]
    cd = [{"file": f, "config": "c0", "mach": 0.3, "cd_rel": 0.04} for f in FILES]
    return {"source": "laptop", "rows": rows, "cd_rows": cd}


def good_aref() -> dict:
    pt = {"cd": 0.5, "friction_cd": 0.3, "pressure_cd": 0.05, "base_cd": 0.15, "components": []}
    return {"source": "laptop", "openrocket_version": "24.12", "examples_in_program": 17, "mach_grid": GRID,
            "files": [{"file": f, "sha256": f"{i:064x}", "configs": [{"name": "c0", "drag": [dict(pt) for _ in GRID]}]}
                      for i, f in enumerate(FILES)]}


def good_t3() -> dict:
    return {"code_hash": "abc", "set": [{"id": f"V-FLT-{i}", "attitude": "pitch", "rel_err": 0.01 * (-1) ** i,
                                         "margin_ours_cal": 2.0, "static_margin_t0_cal": 2.05} for i in range(10)]}


def good_ui() -> dict:
    return {"source": "webview2", "coverage": {i: [{"name": f"{i} ok", "ok": True}] for i in v.UX_IDS}, "console_errors": 0,
            "screenshots": [{"file": f"shot{i}.png"} for i in range(3)]}


# ----------------------------------------------------------------------------- good results pass

def test_all_pass_on_good_results(tmp_path, monkeypatch):
    case = tmp_path / "case"
    case.mkdir()
    (case / "source.md").write_text("Barrowman, TIR-33, pp. 27-30", encoding="utf-8")
    assert v.b1(good_engine(), case)[0]
    assert v.c1(good_cert(), good_ref(), {})[0]
    assert v.d1(good_cert(), good_aref(), {})[0]
    for fn in (v.e1, v.k1, v.k2, v.l1, v.y1, v.s1, v.w1, v.v1):
        assert fn(good_engine())[0], fn.__name__
    assert v.g1(good_t3(), good_engine(), "abc")[0]
    shots = tmp_path / "ui"
    shots.mkdir()
    for i in range(3):
        (shots / f"shot{i}.png").write_bytes(b"x" * 10)
    monkeypatch.setattr(v, "OUT", tmp_path)
    assert v.u1(good_ui())[0]


# ----------------------------------------------------------------------------- sources

@pytest.mark.parametrize("fn", [v.e1, v.k1, v.k2, v.l1, v.y1, v.s1, v.w1, v.v1])
def test_cloud_source_never_counts(fn):
    e = good_engine()
    e["source"] = "cloud-dry-run"
    assert not fn(e)[0]
    assert not fn(None)[0]


def test_reference_source():
    c, r = good_cert(), good_ref()
    r["source"] = "cloud"
    assert not v.c1(c, r, {})[0]
    a = good_aref()
    a["source"] = "cloud"
    assert not v.d1(c, a, {})[0]


# ----------------------------------------------------------------------------- B1

def test_b1_threshold_and_citation(tmp_path):
    case = tmp_path / "case"
    case.mkdir()
    (case / "source.md").write_text("Barrowman, TIR-33, pp. 27-30", encoding="utf-8")
    e = good_engine()
    e["barrowman_example"]["rows"][1]["err_rel_length"] = 0.0051
    assert not v.b1(e, case)[0]
    e = good_engine()
    e["barrowman_example"]["rows"] = e["barrowman_example"]["rows"][:2]
    assert not v.b1(e, case)[0]
    (case / "source.md").write_text("a textbook", encoding="utf-8")
    assert not v.b1(good_engine(), case)[0]
    e = good_engine()
    e["barrowman_example"]["rows"][0]["page"] = ""
    (case / "source.md").write_text("TIR-33 p. 3", encoding="utf-8")
    assert not v.b1(e, case)[0]


# ----------------------------------------------------------------------------- C1 and D1

def test_c1_cp_and_margin_limits_and_explanations():
    c = good_cert()
    c["rows"][3]["cp_rel_length"] = 0.0101
    assert not v.c1(c, good_ref(), {})[0]
    c = good_cert()
    c["rows"][5]["margin_diff_cal"] = -0.11
    assert not v.c1(c, good_ref(), {})[0]
    expl = {(c["rows"][5]["file"], "margin"): {"cause": "method"}}
    assert v.c1(c, good_ref(), expl)[0]
    c = good_cert()
    c["rows"] = c["rows"][:-1]                          # a configuration not compared
    assert not v.c1(c, good_ref(), {})[0]
    c = good_cert()
    c["rows"][0]["cp_rel_length"] = float("nan")
    assert not v.c1(c, good_ref(), {})[0]


def test_d1_cd_limit_mach_and_coverage():
    c = good_cert()
    c["cd_rows"][2]["cd_rel"] = 0.101
    assert not v.d1(c, good_aref(), {})[0]
    assert v.d1(c, good_aref(), {(c["cd_rows"][2]["file"], "cd"): {}})[0]
    c = good_cert()
    c["cd_rows"][0]["mach"] = 0.5
    assert not v.d1(c, good_aref(), {})[0]
    c = good_cert()
    c["cd_rows"] = c["cd_rows"][:10]
    assert not v.d1(c, good_aref(), {})[0]


def test_explanations_file_rules(tmp_path):
    p = tmp_path / "e.json"
    p.write_text(json.dumps({"entries": [{"file": "a", "quantity": "cp", "cause": "method", "why": "x" * 25},
                                         {"file": "b", "quantity": "cp", "cause": "guess", "why": "x" * 25},
                                         {"file": "c", "quantity": "cp", "cause": "method", "why": "short"}]}), encoding="utf-8")
    e = v.explanations(p)
    assert ("a", "cp") in e and ("b", "cp") not in e and ("c", "cp") not in e


# ----------------------------------------------------------------------------- R1

def _tool(tmp_path: Path) -> Path:
    t = tmp_path / "tools" / "or_aero_reference"
    (t / "src").mkdir(parents=True)
    (t / "dist").mkdir()
    src = t / "src" / "ORAeroReference.java"
    src.write_bytes(b"// SPDX-License-Identifier: GPL-3.0-or-later\nclass X {}\n")   # bytes: write_text gives CRLF on Windows
    jar = t / "dist" / "or_aero_reference.jar"
    jar.write_bytes(b"jar")
    man = {"jar": "tools/or_aero_reference/dist/or_aero_reference.jar", "jar_sha256": hashlib.sha256(b"jar").hexdigest(),
           "sources": {"tools/or_aero_reference/src/ORAeroReference.java": hashlib.sha256(src.read_bytes()).hexdigest()}}
    (t / "dist" / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    return tmp_path


def test_r1_provenance(tmp_path):
    root = _tool(tmp_path)
    assert v.r1(good_aref(), good_ref(), root)[0]
    a = good_aref()
    a["openrocket_version"] = "23.09"
    assert not v.r1(a, good_ref(), root)[0]
    a = good_aref()
    a["mach_grid"] = [m for m in GRID if m != 0.3]
    assert not v.r1(a, good_ref(), root)[0]
    a = good_aref()
    a["files"][0]["error"] = "boom"
    assert not v.r1(a, good_ref(), root)[0]
    a = good_aref()
    del a["files"][1]["configs"][0]["drag"][0]["base_cd"]
    assert not v.r1(a, good_ref(), root)[0]
    a = good_aref()
    a["files"][2]["sha256"] = "f" * 64
    assert not v.r1(a, good_ref(), root)[0]
    (root / "tools" / "or_aero_reference" / "src" / "ORAeroReference.java").write_text("// changed\n", encoding="utf-8")
    assert not v.r1(good_aref(), good_ref(), root)[0]


# ----------------------------------------------------------------------------- E1 K1 F1 L1 Y1 S1 W1 V1

def test_e1_transonic_must_be_estimate():
    e = good_engine()
    for r in e["badges"]["rows"]:
        if r["mach"] == 1.0:
            r["cd"] = "VERIFIED"
    assert not v.e1(e)[0]
    e = good_engine()
    e["badges"]["api_rows_carry_badge"] = False
    assert not v.e1(e)[0]
    e = good_engine()
    for r in e["badges"]["rows"]:
        if r["mach"] == 0.3 and r["alpha_deg"] == 12.0:
            r["cp"] = "VERIFIED"
    assert not v.e1(e)[0]


def test_k1_compressibility_and_steps():
    e = good_engine()
    e["compressibility"]["subsonic_fin_rel_max"] = 1e-6
    assert not v.k1(e)[0]
    e = good_engine()
    e["compressibility"]["max_step"]["cd_total"] = 0.05
    assert not v.k1(e)[0]
    e = good_engine()
    del e["compressibility"]["max_step"]["cp"]
    assert not v.k1(e)[0]


@pytest.mark.parametrize("kind", sorted(v.FIN_LIFT_TOL))
def test_k2_fin_lift_limits_and_coverage(kind):
    tol = v.FIN_LIFT_TOL[kind]
    for factor, good in ((1 + 0.9 * tol, True), (1 + 1.1 * tol, False), (1 - 1.1 * tol, False), (0.5, False)):    # 0.5: one side only
        e = good_engine()
        next(r for r in e["fin_lift"]["rows"] if r["kind"] == kind)["ours"] *= factor
        assert v.k2(e)[0] is good, (kind, factor)
    e = good_engine()
    e["fin_lift"]["rows"].remove(next(r for r in e["fin_lift"]["rows"] if r["kind"] == kind))
    assert not v.k2(e)[0]
    e = good_engine()
    next(r for r in e["fin_lift"]["rows"] if r["kind"] == kind)["judged"] = False
    assert not v.k2(e)[0]


def test_f1_drag_pieces(tmp_path):
    e = good_engine()
    e["drag_closed_forms"]["base_on"]["rel"] = 1e-6
    assert not v.f1(e)[0]
    e = good_engine()
    del e["drag_closed_forms"]["lug"]
    assert not v.f1(e)[0]
    e = good_engine()
    e["power_on"]["on_le_off_everywhere"] = False
    assert not v.f1(e)[0]
    (tmp_path / "data" / "aero").mkdir(parents=True)
    (tmp_path / "data" / "aero" / "roughness.json").write_text(json.dumps({"source": "a book", "table_3_2": []}), encoding="utf-8")
    assert not v.f1(good_engine(), tmp_path)[0]


def test_l1_y1_s1_w1_v1_faults():
    e = good_engine()
    e["roll"]["damping_elliptical"]["rel"] = 2e-3
    assert not v.l1(e)[0]
    e = good_engine()
    e["dynamics"]["resonance"]["silent_when_not"] = False
    assert not v.y1(e)[0]
    e = good_engine()
    e["dynamics"]["damping_ratio"]["rel"] = 1e-6
    assert not v.y1(e)[0]
    e = good_engine()
    e["stability"]["burnout_vs_burnout_cal"] = 1e-6
    assert not v.s1(e)[0]
    e = good_engine()
    e["stability"]["body_lift_included"] = False
    assert not v.s1(e)[0]
    e = good_engine()
    e["warnings"]["MULTIPLE_FIN_SETS"]["named"] = False
    assert not v.w1(e)[0]
    e = good_engine()
    e["warnings"]["clean_warnings"] = 1
    assert not v.w1(e)[0]
    e = good_engine()
    e["sweep"]["roll_rate"]["csv_roundtrip"] = False
    assert not v.v1(e)[0]


# ----------------------------------------------------------------------------- G1

def test_g1_set_rules():
    t = good_t3()
    t["set"][4]["rel_err"] = 0.0308
    assert not v.g1(t, good_engine(), "abc")[0]
    t = good_t3()
    t["set"][2]["attitude"] = "velocity"
    assert not v.g1(t, good_engine(), "abc")[0]
    t = good_t3()
    t["set"][7]["margin_ours_cal"] = 2.2
    assert not v.g1(t, good_engine(), "abc")[0]
    assert not v.g1(good_t3(), good_engine(), "other-hash")[0]
    t = good_t3()
    t["set"] = t["set"][:9]
    assert not v.g1(t, good_engine(), "abc")[0]
    e = good_engine()
    e["pitch_term"]["no_wind_vertical_rel"] = 1e-3
    assert not v.g1(good_t3(), e, "abc")[0]
    assert not v.g1(None, good_engine(), "abc")[0]


# ----------------------------------------------------------------------------- U1, X1

def test_u1_faults(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "OUT", tmp_path)
    (tmp_path / "ui").mkdir()
    for i in range(3):
        (tmp_path / "ui" / f"shot{i}.png").write_bytes(b"x")
    u = good_ui()
    u["coverage"]["UX-AE2"][0]["ok"] = False
    assert not v.u1(u)[0]
    u = good_ui()
    u["console_errors"] = 2
    assert not v.u1(u)[0]
    u = good_ui()
    u["source"] = "chrome-cloud"
    assert not v.u1(u)[0]
    u = good_ui()
    del u["coverage"]["UX-AE3"]
    assert not v.u1(u)[0]
    (tmp_path / "ui" / "shot2.png").unlink()
    assert not v.u1(good_ui())[0]


def test_x1_gpl_rules(tmp_path):
    root = _tool(tmp_path)
    (root / "tools" / "or_reference" / "src").mkdir(parents=True)
    (root / "tools" / "or_reference" / "src" / "ORReference.java").write_text("// SPDX-License-Identifier: GPL-3.0-or-later\n", encoding="utf-8")
    (root / "engine").mkdir()
    (root / "app").mkdir()
    ref = {"files": [{"sha256": hashlib.sha256(b"example").hexdigest()}]}
    assert v.gpl_problems(root, ref) == []
    (root / "engine" / "x.py").write_text("import info.openrocket\n", encoding="utf-8")
    assert v.gpl_problems(root, ref)
    (root / "engine" / "x.py").unlink()
    (root / "app" / "y.js").write_text("// see tools/or_aero_reference\n", encoding="utf-8")
    assert v.gpl_problems(root, ref)
    (root / "app" / "y.js").unlink()
    (root / "data.ork").write_bytes(b"example")
    assert v.gpl_problems(root, ref)
    (root / "data.ork").unlink()
    (root / "tools" / "or_aero_reference" / "src" / "ORAeroReference.java").write_text("class X {}\n", encoding="utf-8")
    assert v.gpl_problems(root, ref)


def test_h1_and_main_do_not_crash(monkeypatch, capsys):
    monkeypatch.setattr(v, "t2", lambda: (True, "skipped here"))
    code = v.main()
    out = capsys.readouterr().out
    assert "verify_T12:" in out and code in (0, 1)
    assert copy.deepcopy(good_engine())["source"] == "laptop"
