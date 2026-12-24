"""Negative tests of verify_T14: every check passes on a complete, good result and fails on each planted fault (wrong
source, a number past its threshold, a missing part, a failed assertion). No engine needed, except where a check reads the
repository itself (case files, code scans)."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_T14 as v  # noqa: E402


def good_engine() -> dict:
    rows = [
        {"case": "V-REC-01", "example": "ex1", "quantity": "diameter_m", "check": "tolerance", "ours": 0.4347, "printed": 0.435, "rel_err": -0.0006},
        {"case": "V-REC-01", "example": "ex2", "quantity": "diameter_m", "check": "bracket", "printed": 1.4, "lo": 1.35, "hi": 1.45, "ours": 1.402},
        {"case": "V-REC-02", "example": "aircraft", "quantity": "force_lb", "check": "tolerance", "ours": 91373.0, "printed": 91200.0, "rel_err": 0.0019},
        {"case": "V-REC-02", "example": "ordnance", "quantity": "force_lb", "check": "bracket", "printed": 30100.0, "lo": 29696.0, "hi": 30610.0},
        {"case": "V-REC-03", "example": "ao", "quantity": "bp_mass_g", "check": "tolerance", "ours": 0.6848, "printed": 0.685, "rel_err": -0.0003},
    ]
    drift = {"name": "x", "deploy": "dual", "levels": 6, "uniform_vs_single_rel": 0.0, "wind_drift_vs_WT_rel": 1e-15,
             "sheared": {"levels": 6, "layers_sum_vs_total_rel": 0.0, "differs_from_single_rel": 0.2}}
    return {
        "source": "laptop",
        "worked": {"rows": rows, "formula": {"knacke_constant_rel": 0.0002}, "pflanz": {"x1_infinite": 0.99999, "closed_form_vs_grid": 1e-9}},
        "drift": {"cases": [dict(drift, deploy="single"), dict(drift), dict(drift, name="timer")]},
        "events": {"rows": [{"event": "apogee", "err_s": 0.0}, {"event": "altitude", "err_m": 0.0}, {"event": "launch", "err_s": 0.0},
                            {"event": "accelerometer", "vertical_err_s": 0.01, "tilted_v_est_err_m_s": 1e-9, "tilted_side_consistent": True}, {"event": "ejection", "err_s": 0.0}],
                   "dual": {"drogue_at_apogee": True, "main_at_altitude": True}, "single": {"chute_at_apogee": True},
                   "ork": {"reaches_events": True, "devices": 2}},
        "opening": {"fill_time_rel": 0.0, "zipper": {"below": False, "above": True}, "cord": {"min_length_holds": True, "shorter_fails": True}},
        "ke": {"parts": 2, "mass_sum_rel": 0.0},
        "pins": {"label": v.CHARGE_LABEL, "joints": [{"name": "main", "feasible": True, "hold_margin": 2.5, "hold_factor": 2.0, "sep_margin": 2.1,
                                                      "sep_factor": 2.0}], "infeasible": {"flagged": True, "count": None}},
        "limits": {"checks": {c: {f: {"flipped": True, "restored": True} for f in fs} for c, fs in v.REQUIRED_LIMITS.items()},
                   "designer_follows": True, "stored_only_when_set": True, "guidance_label": v.GUIDANCE_LABEL},
        "byte_identity": {"files": 7, "identical": 7, "failed": [], "limits_reset_identical": True},
        "carry": {"providers": {p: {"input_model_is_pydantic": True} for p in v.PROVIDERS_NEEDED}, "recovery_deps": list(v.RECOVERY_DEPS),
                  "pipeline_solved": ["design", "aero", "environment", "recovery"], "ork_paths": {p: "used" for p in v.ORK_DEPLOY_PATHS}},
        "stale": {"design": True, "motor": True, "environment": True, "recovery_to_flight": True, "undo_restores": True},
    }


def good_ui(tmp: Path) -> dict:
    shots = [{"file": f"shot_{i}.png", "theme": "dark" if i % 2 else "light"} for i in range(v.SHOTS_MIN)]
    (tmp / "ui").mkdir(parents=True, exist_ok=True)
    for s in shots:
        (tmp / "ui" / s["file"]).write_bytes(b"png")
    return {"source": "webview2", "coverage": {i: [{"name": f"{i} works", "ok": True}] for i in v.UX_IDS}, "console_errors": 0,
            "screenshots": shots, "numbers": {"equal": True}, "perf": {"page_switch": {"first_ms": 60.0, "later_ms": [20.0, 25.0, 30.0]}}}


def good_capture():
    cap = {"task": "T14", "mode": "app", "etw_ok": True, "app_events_not_excepted": 0, "app_dns_not_excepted": 0,
           "app_events_loopback": 120, "network": {"default_routes": 1}}
    tour = {"tour": {"pages": ["structures", "settings"], "recovery_status": "solved", "errors": []}}
    return cap, tour


ENGINE_CHECKS = (v.d1, v.e1, v.o1, v.c1, v.b1, v.m1, v.s1_stale)


@pytest.mark.parametrize("fn", ENGINE_CHECKS)
def test_engine_checks_pass_on_good(fn):
    ok, msg = fn(good_engine())
    assert ok, msg


def test_w1_passes_on_good_and_cases_exist():
    ok, msg = v.w1(good_engine())
    assert ok, msg


@pytest.mark.parametrize("fn", ENGINE_CHECKS + (v.w1,))
def test_engine_checks_refuse_cloud_source(fn):
    e = good_engine()
    e["source"] = "cloud-dry-run"
    assert not fn(e)[0]


def test_w1_faults():
    e = good_engine()
    e["worked"]["rows"][0]["rel_err"] = 0.006
    assert not v.w1(e)[0]
    e = good_engine()
    e["worked"]["rows"] = [r for r in e["worked"]["rows"] if r["case"] != "V-REC-03"]
    assert not v.w1(e)[0]
    e = good_engine()
    e["worked"]["rows"][1]["printed"] = 1.5
    assert not v.w1(e)[0]
    e = good_engine()
    e["worked"]["rows"] = [dict(r, check="bracket", lo=0, hi=1e9) if r["case"] == "V-REC-02" else r for r in e["worked"]["rows"]]
    assert not v.w1(e)[0]                                  # a case with no row at the tolerance
    e = good_engine()
    e["worked"]["pflanz"]["x1_infinite"] = 0.99
    assert not v.w1(e)[0]


def test_case_files_need_pages(tmp_path):
    for cid in v.WORKED_CASES:
        (tmp_path / cid).mkdir()
        (tmp_path / cid / "case.yaml").write_text(json.dumps({"examples": [{"page": "p. 1", "check": "tolerance"}]}), encoding="utf-8")
        (tmp_path / cid / "source.md").write_text("Author, Title, p. 5-51.", encoding="utf-8")
    assert v.case_files(tmp_path) == []
    (tmp_path / "V-REC-02" / "source.md").write_text("Author, Title.", encoding="utf-8")
    assert v.case_files(tmp_path)


def test_d1_faults():
    for mut in (lambda e: e["drift"]["cases"].pop(),
                lambda e: e["drift"]["cases"].__setitem__(0, dict(e["drift"]["cases"][0], uniform_vs_single_rel=1e-6)),
                lambda e: e["drift"]["cases"].__setitem__(1, dict(e["drift"]["cases"][1], wind_drift_vs_WT_rel=2e-9)),
                lambda e: e["drift"]["cases"].__setitem__(1, dict(e["drift"]["cases"][1], levels=2)),
                lambda e: e["drift"]["cases"][2]["sheared"].__setitem__("differs_from_single_rel", 0.0),
                lambda e: [c.__setitem__("deploy", "dual") for c in e["drift"]["cases"]]):
        e = copy.deepcopy(good_engine())
        mut(e)
        assert not v.d1(e)[0]


def test_e1_faults():
    for k in v.EVENT_KINDS:
        e = good_engine()
        e["events"]["rows"] = [r for r in e["events"]["rows"] if r["event"] != k]
        assert not v.e1(e)[0], k
    e = good_engine()
    e["events"]["rows"][0]["err_s"] = 1e-3
    assert not v.e1(e)[0]
    e = good_engine()
    e["events"]["rows"][3]["tilted_side_consistent"] = False
    assert not v.e1(e)[0]
    e = good_engine()
    e["events"]["rows"][3]["tilted_v_est_err_m_s"] = 1e-3
    assert not v.e1(e)[0]
    e = good_engine()
    e["events"]["dual"]["main_at_altitude"] = False
    assert not v.e1(e)[0]
    e = good_engine()
    e["events"]["ork"]["reaches_events"] = False
    assert not v.e1(e)[0]


def test_o1_c1_faults():
    e = good_engine()
    e["opening"]["zipper"]["below"] = True
    assert not v.o1(e)[0]
    e = good_engine()
    e["ke"]["mass_sum_rel"] = 1e-6
    assert not v.o1(e)[0]
    e = good_engine()
    e["pins"]["joints"][0]["sep_margin"] = 1.5
    assert not v.c1(e)[0]
    e = good_engine()
    e["pins"]["infeasible"]["count"] = 3
    assert not v.c1(e)[0]
    e = good_engine()
    e["pins"]["label"] = "estimate"
    assert not v.c1(e)[0]


def test_l1_engine_part_faults(monkeypatch):
    monkeypatch.setattr(v, "l1_static", lambda root=v.ROOT: [])
    assert v.l1(good_engine())[0]
    for c, fs in v.REQUIRED_LIMITS.items():
        e = good_engine()
        e["limits"]["checks"][c][fs[0]]["flipped"] = False
        assert not v.l1(e)[0], c
        e = good_engine()
        del e["limits"]["checks"][c]
        assert not v.l1(e)[0], c
    e = good_engine()
    e["limits"]["designer_follows"] = False
    assert not v.l1(e)[0]
    e = good_engine()
    e["limits"]["guidance_label"] = "guidance"
    assert not v.l1(e)[0]


def test_l1_static_finds_literals(tmp_path):
    rec = tmp_path / "engine" / "rocketstudio" / "recovery"
    rec.mkdir(parents=True)
    (tmp_path / "engine" / "rocketstudio" / "api").mkdir(parents=True)
    (tmp_path / "engine" / "rocketstudio" / "design").mkdir(parents=True)
    (rec / "safety.py").write_text("def f(x, lim):\n    return x >= lim['min']\n", encoding="utf-8")
    (tmp_path / "engine" / "rocketstudio" / "api" / "t14.py").write_text("X = 0\n", encoding="utf-8")
    (tmp_path / "engine" / "rocketstudio" / "design" / "live.py").write_text(
        "def stability_status(m, guide):\n    return 'amber' if m < guide['min_cal'] else 'green'\n", encoding="utf-8")
    assert v.l1_static(tmp_path) == []
    (rec / "safety.py").write_text("def f(x):\n    return x >= 15.0\n", encoding="utf-8")
    assert v.l1_static(tmp_path)
    (rec / "safety.py").write_text("def f(x, lim):\n    return x >= lim['min']\n", encoding="utf-8")
    (tmp_path / "engine" / "rocketstudio" / "design" / "live.py").write_text("GUIDE = {'min_cal': 1.0}\n", encoding="utf-8")
    assert v.l1_static(tmp_path)
    (tmp_path / "engine" / "rocketstudio" / "design" / "live.py").write_text(
        "def stability_status(m):\n    return 'amber' if m < 1.0 else 'green'\n", encoding="utf-8")
    assert v.l1_static(tmp_path)
    (tmp_path / "engine" / "rocketstudio" / "design" / "live.py").write_text("", encoding="utf-8")
    pages = tmp_path / "app" / "ui" / "shell" / "js" / "pages"
    pages.mkdir(parents=True)
    (pages / "structures.js").write_text("const ok = (v, lim) => v >= lim.min_m_s;\n", encoding="utf-8")
    assert v.l1_static(tmp_path) == []
    (pages / "structures.js").write_text("const ok = (v) => v >= 15;\n", encoding="utf-8")
    assert v.l1_static(tmp_path)
    (pages / "structures.js").write_text("", encoding="utf-8")
    (pages / "designer.js").write_text('const t = "below the 1.0 cal guideline";\n', encoding="utf-8")
    assert v.l1_static(tmp_path)


def test_b1_m1_s1_faults():
    e = good_engine()
    e["byte_identity"]["failed"] = ["p4.rocketstudio"]
    assert not v.b1(e)[0]
    e = good_engine()
    e["byte_identity"]["limits_reset_identical"] = False
    assert not v.b1(e)[0]
    e = good_engine()
    e["carry"]["recovery_deps"] = ["design"]
    assert not v.m1(e)[0]
    e = good_engine()
    e["carry"]["ork_paths"]["deployevent"] = "read-only"
    assert not v.m1(e)[0]
    e = good_engine()
    del e["carry"]["providers"]["rocketstudio.flight.environment"]
    assert not v.m1(e)[0]
    for k in ("design", "motor", "environment", "recovery_to_flight", "undo_restores"):
        e = good_engine()
        e["stale"][k] = False
        assert not v.s1_stale(e)[0], k


def test_page_checks(tmp_path, monkeypatch):
    ui = good_ui(tmp_path)
    assert v.p1(ui)[0]
    assert v.u1(ui, tmp_path)[0], v.u1(ui, tmp_path)[1]
    bad = copy.deepcopy(ui)
    bad["perf"]["page_switch"]["first_ms"] = 151.0
    assert not v.p1(bad)[0]
    bad = copy.deepcopy(ui)
    bad["perf"]["page_switch"]["later_ms"] = [20.0, 30.0]
    assert not v.p1(bad)[0]
    bad = copy.deepcopy(ui)
    bad["source"] = "chrome-cloud"
    assert not v.p1(bad)[0] and not v.u1(bad, tmp_path)[0]
    for i in v.UX_IDS:
        bad = copy.deepcopy(ui)
        bad["coverage"][i] = [{"name": "x", "ok": False}]
        assert not v.u1(bad, tmp_path)[0], i
    bad = copy.deepcopy(ui)
    bad["console_errors"] = 1
    assert not v.u1(bad, tmp_path)[0]
    bad = copy.deepcopy(ui)
    bad["numbers"] = {"equal": False, "mismatch": ["apogee"]}
    assert not v.u1(bad, tmp_path)[0]
    bad = copy.deepcopy(ui)
    bad["screenshots"] = [dict(s, theme="dark") for s in bad["screenshots"]]
    assert not v.u1(bad, tmp_path)[0]


def test_n1():
    cap, tour = good_capture()
    assert v.n1(cap, tour)[0]
    for k, val in (("app_events_not_excepted", 1), ("app_dns_not_excepted", 2), ("app_events_loopback", 0), ("task", "T10"), ("etw_ok", False)):
        c = dict(cap, **{k: val})
        assert not v.n1(c, tour)[0], k
    assert not v.n1(dict(cap, network={"default_routes": 0}), tour)[0]
    assert not v.n1(cap, {"tour": dict(tour["tour"], recovery_status="failed")})[0]
    assert not v.n1(cap, {"tour": dict(tour["tour"], pages=["home"])})[0]
    assert not v.n1(cap, {"tour": dict(tour["tour"], errors=["boom"])})[0]
    assert not v.n1(None, tour)[0]


def test_x1_flags_brands(tmp_path):
    pages = tmp_path / "app" / "ui" / "shell" / "js" / "pages"
    pages.mkdir(parents=True)
    (pages / "structures.js").write_text('const a = "Recovery";\n', encoding="utf-8")
    assert v.x1(tmp_path)[0]
    (pages / "structures.js").write_text('const a = "as OpenRocket does";\n', encoding="utf-8")
    assert not v.x1(tmp_path)[0]
    (pages / "structures.js").write_text('fetch("https://example.com/x");\n', encoding="utf-8")
    assert not v.x1(tmp_path)[0]
