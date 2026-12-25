"""Negative and positive tests of verify_T18 (T18 "Checks first"): every measured check refuses cloud sources and data that misses
its threshold by a little, and passes data that meets it. Synthetic inputs only; nothing here measures anything."""

from __future__ import annotations

import copy
import re
import json
import math
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "t18"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T18 as V  # noqa: E402
import p1_matrix  # noqa: E402


def ui_base(**kw):
    d = {"source": "webview2", "console_errors": 0, "coverage": {}, "screenshots": []}
    d.update(kw)
    return d


# ----------------------------------------------------------------------------- golden comparison

def test_compare_golden_equal_and_tolerance():
    g = {"values": {"a": 1.0, "b": 2.0, "z": 0.0}}
    assert V.compare_golden(g, {"a": 1.0, "b": 2.0 * (1 + 5e-10), "z": 1e-13})["bad"] == []
    c = V.compare_golden(g, {"a": 1.0, "b": 2.0 * (1 + 2e-9), "z": 0.0})
    assert c["bad"] == ["b"]


def test_compare_golden_missing_and_new():
    c = V.compare_golden({"values": {"a": 1.0, "b": 2.0}}, {"a": 1.0, "c": 3.0})
    assert c["missing"] == ["b"] and c["new"] == ["c"]


def test_rel_close_nan_fails():
    assert not V.rel_close(math.nan, 1.0)
    assert not V.rel_close("x", 1.0)


# ----------------------------------------------------------------------------- examples

def test_e2_refuses_cloud_and_unsolved():
    ok, msg = V.e2(ui_base(source="chrome-cloud"))
    assert not ok and "chrome-cloud" in msg
    ex = {e: {"opened_from": "home", "modules": {"flight": "solved"}} for e in V.EXAMPLES}
    ui = ui_base(examples=copy.deepcopy(ex), home={"examples_listed": list(V.EXAMPLES)})
    assert V.e2(ui)[0]
    ui["examples"][V.EXAMPLES[0]]["modules"]["flight"] = "stale"
    assert not V.e2(ui)[0]
    ui = ui_base(examples=copy.deepcopy(ex), home={"examples_listed": list(V.EXAMPLES)})
    ui["examples"][V.EXAMPLES[1]]["opened_from"] = "api"
    assert not V.e2(ui)[0]
    ui = ui_base(examples=copy.deepcopy(ex), home={"examples_listed": list(V.EXAMPLES[:4])})
    assert not V.e2(ui)[0]


def _published():
    return {"apogee_agl_m": 815.26, "max_speed_m_s": 124.036, "apogee_time_s": 13.978, "rail_exit_speed_m_s": 22.603,
            "max_mach": 0.368, "static_margin_t0_cal": 2.951}


def test_e4_threshold_both_sides():
    pub = _published()
    ours = {k: v * (1 + 0.0049) for k, v in pub.items()}
    ours["static_margin_t0_cal"] = pub["static_margin_t0_cal"] + 0.09
    eng = {"source": "laptop", "validated_flight": {"case": V.VALIDATED_CASE, "example": V.VALIDATED_EXAMPLE, "citation": "x",
                                                    "ours": ours, "published": pub}}
    assert V.e4(eng)[0]
    bad = copy.deepcopy(eng)
    bad["validated_flight"]["ours"]["apogee_agl_m"] = pub["apogee_agl_m"] * 1.0051
    assert not V.e4(bad)[0]
    bad = copy.deepcopy(eng)
    bad["validated_flight"]["ours"]["static_margin_t0_cal"] = pub["static_margin_t0_cal"] + 0.11
    assert not V.e4(bad)[0]
    bad = copy.deepcopy(eng)
    bad["source"] = "cloud-dry-run"
    assert not V.e4(bad)[0]
    bad = copy.deepcopy(eng)
    bad["validated_flight"]["citation"] = ""
    assert not V.e4(bad)[0]


def _fake_examples(tmp: Path, extra: dict | None = None, motor: str = "generic:generic-h", third_party=None):
    root = tmp / "root"
    shutil.copytree(ROOT / "engine", root / "engine", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    (root / "app" / "sidecar").mkdir(parents=True)
    (root / "app" / "sidecar" / "rocketstudio-sidecar.spec").write_text("datas = []\n", encoding="utf-8")
    (root / "shared").mkdir()
    shutil.copy(ROOT / "shared" / "constants.json", root / "shared" / "constants.json")
    ex = root / "examples"
    (ex / "goldens").mkdir(parents=True)
    from rocketstudio.core.schema import ModuleData, new_project
    from rocketstudio.io import project_file
    items = []
    for eid in V.EXAMPLES:
        p = new_project(eid, created_utc="2026-11-26T00:00:00.000Z")
        mk = motor if eid != V.VALIDATED_EXAMPLE else "V-FLT-03 motor"
        p.modules["motor_library"] = ModuleData(inputs={"motors": {}, "configurations": [{"id": "c", "name": "c", "stages": [
            {"name": "Stage 1", "mounts": [{"motor": mk, "count": 1}]}]}], "active": "c"})
        (ex / f"{eid}.rocketstudio").write_text(project_file.dumps(p), encoding="utf-8")
        tp = third_party if third_party is not None else ([{"what": "thrust curve", "source": "RocketPy repository", "licence": "MIT",
                                                             "citation": "RocketPy v1.13.0"}] if eid == V.VALIDATED_EXAMPLE else [])
        items.append({"id": eid, "title": eid, "description": "d", "difficulty": "beginner", "tutorial": f"tut-{eid}",
                      "file": f"{eid}.rocketstudio", "level": "L1", "third_party": tp})
    (ex / "index.json").write_text(json.dumps({"examples": items}), encoding="utf-8")
    (ex / "README.md").write_text("x", encoding="utf-8")
    for k, v in (extra or {}).items():
        (ex / k).write_text(v, encoding="utf-8")
    return root


def test_e1_positive_and_negatives(tmp_path):
    root = _fake_examples(tmp_path)
    ok, msg = V.e1(root)
    assert ok, msg
    root = _fake_examples(tmp_path / "a", extra={"thrust.eng": "x"})
    assert not V.e1(root)[0]
    root = _fake_examples(tmp_path / "b", motor="thrustcurve:abc")
    assert not V.e1(root)[0]
    root = _fake_examples(tmp_path / "c", third_party=[{"what": "thrust curve", "source": "x"}])
    assert not V.e1(root)[0]


# ----------------------------------------------------------------------------- page path and contrast

def _pages():
    return V.all_pages(ROOT)


def test_p1_every_page_under_150():
    ps = {p: {"first_ms": 40.0, "later_ms": [20.0, 21.0, 22.0]} for p in _pages()}
    ui = ui_base(perf={"page_switch": ps})
    assert V.p1(ui)[0]
    ps[_pages()[3]]["later_ms"] = [20.0, 150.0, 30.0]
    assert not V.p1(ui)[0]
    ps = {p: {"first_ms": 40.0, "later_ms": [20.0, 21.0]} for p in _pages()}
    assert not V.p1(ui_base(perf={"page_switch": ps}))[0]
    ps = {p: {"first_ms": 40.0, "later_ms": [20.0, 21.0, 22.0]} for p in _pages()[1:]}
    assert not V.p1(ui_base(perf={"page_switch": ps}))[0]
    assert not V.p1(ui_base(source="chrome-cloud", perf={"page_switch": ps}))[0]


def test_k1_rendered_contrast_thresholds():
    pages = _pages()
    good = {th: {"samples": 500, "pages": pages, "worst_text": 4.6, "worst_line": 3.1} for th in V.THEMES}
    assert V.k1(ui_base(contrast=copy.deepcopy(good)))[0]
    bad = copy.deepcopy(good)
    bad["hc-light"]["worst_text"] = 4.49
    assert not V.k1(ui_base(contrast=bad))[0]
    bad = copy.deepcopy(good)
    bad["light"]["worst_line"] = 2.99
    assert not V.k1(ui_base(contrast=bad))[0]
    bad = copy.deepcopy(good)
    bad.pop("hc-dark")
    assert not V.k1(ui_base(contrast=bad))[0]
    bad = copy.deepcopy(good)
    bad["dark"]["samples"] = 10
    assert not V.k1(ui_base(contrast=bad))[0]


# ----------------------------------------------------------------------------- first run, clean install, walkthrough

def _first(**kw):
    d = {"source": "laptop", "fresh_folder": True, "app_data_absent": True, "engines_ready_s": {"thermo": 1.2, "flight": 3.4},
         "warmup": {"ran_at": "install", "font_cache_files": ["fontlist-v390.json"], "failed": [], "seconds": 12.0}}
    d.update(kw)
    return d


def _owner(**kw):
    d = {"source": "owner", "engines_ready_s": {"thermo": 1.5, "flight": 3.9}}
    d.update(kw)
    return d


def test_i3_eight_seconds():
    assert V.i3(_first(), _owner())[0]
    assert not V.i3(_first(engines_ready_s={"thermo": 1.0, "flight": 8.01}), _owner())[0]
    assert not V.i3(_first(), _owner(engines_ready_s={"flight": 9.0}))[0]
    assert not V.i3(_first(app_data_absent=False), _owner())[0]
    assert not V.i3(_first(source="cloud"), _owner())[0]
    assert not V.i3(_first(), _owner(source="laptop"))[0]


def test_w1_pointer_events():
    k = {"pointer_events": 0, "steps_done": list(V.WALK_STEPS), "pdf_exported": True}
    ui = ui_base(keyboard=dict(k))
    walk = {"source": "owner", "pointer_events": 0, "steps_done": list(V.WALK_STEPS), "pdf": "walk.pdf", "pdf_sha256": "x"}
    ok, msg = V.w1(ui, walk)
    assert not ok and "PDF" in msg                     # the PDF must be kept beside the record
    ui2 = ui_base(keyboard=dict(k, pointer_events=1))
    assert "pointer" in V.w1(ui2, walk)[1]
    walk2 = dict(walk, steps_done=list(V.WALK_STEPS)[::-1])
    assert "steps" in V.w1(ui, walk2)[1]
    walk3 = dict(walk, source="laptop")
    assert "owner" in V.w1(ui, walk3)[1]


def test_clean_install_from_github_actions_must_name_its_run():
    """ADR-018 decision 24: a GitHub Actions run counts for the clean install when it names its run; no limit is looser for it."""
    ci = {"source": "github-actions", "ci": {"run_id": "123"}}
    assert V.i3(_first(), _owner(**ci))[0]
    assert not V.i3(_first(), _owner(source="github-actions"))[0]
    assert not V.i3(_first(), _owner(**ci, engines_ready_s={"flight": 9.0}))[0]
    assert not V.i3(_first(**ci), _owner())[0]
    good = [{"source": s} for s in ("laptop", "webview2", "laptop", "laptop")]
    ok, msg = V.l1(*good, _owner(**ci), dict(ci))
    assert "clean_install" not in msg and "walkthrough" not in msg and (not ok or "github-actions" in msg)
    assert not V.l1(*good, _owner(source="github-actions"), dict(ci))[0]
    assert not V.l1(dict(ci), *good[1:], _owner(), {"source": "owner"})[0]


def test_c1_needs_owner_file_and_earlier_verifies(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    ok, msg = V.c1(None, None, ROOT, logs)
    assert not ok and "not run" in msg
    for v in V.EARLIER:
        (logs / f"{v}.log").write_text(f"[PASS] A1 x\n{v}: PASS\n", encoding="utf-8")
    (logs / "verify_T15.log").write_text("[PASS] R1 x\n[FAIL] B1 y\nverify_T15: FAIL\n", encoding="utf-8")
    ok, msg = V.c1(None, {"source": "laptop", "fresh_folder": True, "sha256": "abc"}, ROOT, logs)
    assert not ok and "owner" in msg and "verify_T15" not in msg
    (logs / "verify_T15.log").write_text("[FAIL] R1 x\n[FAIL] B1 y\nverify_T15: FAIL\n", encoding="utf-8")
    ok, msg = V.c1(None, {"source": "laptop", "fresh_folder": True, "sha256": "abc"}, ROOT, logs)
    assert not ok and "verify_T15" in msg
    owner = {"source": "owner", "installer_sha256": "zzz", "app_data_absent_before": True, "fresh_folder": True}
    (logs / "verify_T15.log").write_text("[FAIL] B1 y\nverify_T15: FAIL\n", encoding="utf-8")
    ok, msg = V.c1(owner, {"source": "laptop", "fresh_folder": True, "sha256": "abc"}, ROOT, logs)
    assert not ok and "SHA-256" in msg


def test_c1_accepts_fr_t17_01_alone(tmp_path):
    """FR-T17-01 (owner, 2026-11-27): verify_T17 failing on S2 alone is accepted; S2 with any other check is not."""
    logs = tmp_path / "logs"
    logs.mkdir()
    for v in V.EARLIER:
        (logs / f"{v}.log").write_text(f"[PASS] A1 x\n{v}: PASS\n", encoding="utf-8")
    (logs / "verify_T15.log").write_text("[FAIL] B1 y\nverify_T15: FAIL\n", encoding="utf-8")
    inst = {"source": "laptop", "fresh_folder": True, "sha256": "abc"}
    (logs / "verify_T17.log").write_text("[PASS] S1 x\n[FAIL] S2 y\nverify_T17: FAIL\n", encoding="utf-8")
    ok, msg = V.c1(None, inst, ROOT, logs)
    assert not ok and "verify_T17" not in msg and "verify_T15" not in msg
    (logs / "verify_T17.log").write_text("[FAIL] R2 x\n[FAIL] S2 y\nverify_T17: FAIL\n", encoding="utf-8")
    ok, msg = V.c1(None, inst, ROOT, logs)
    assert not ok and "verify_T17" in msg


def _q1_root(tmp: Path, known: str) -> Path:
    (tmp / "tools").mkdir(parents=True)
    (tmp / "tools" / "run_T6.ps1").write_text((ROOT / "tools" / "run_T6.ps1").read_text(encoding="utf-8"), encoding="utf-8")
    t18 = (ROOT / "tools" / "run_T18.ps1").read_text(encoding="utf-8")
    t18 = re.sub(r"\$KnownFailures\s*=\s*@\{[^}]*\}", lambda _m: "$KnownFailures = " + known, t18, count=1)
    (tmp / "tools" / "run_T18.ps1").write_text(t18, encoding="utf-8")
    return tmp


def test_q1_known_failure_list_exact(tmp_path):
    assert V.q1(_q1_root(tmp_path / "a", "@{ 'verify_T15' = @('B1'); 'verify_T17' = @('S2') }"))[0]
    assert not V.q1(_q1_root(tmp_path / "b", "@{ 'verify_T15' = @('B1') }"))[0]
    assert not V.q1(_q1_root(tmp_path / "c", "@{ 'verify_T15' = @('B1'); 'verify_T17' = @('S2', 'R2') }"))[0]
    assert not V.q1(_q1_root(tmp_path / "d", "@{ 'verify_T15' = @('B1'); 'verify_T17' = @('S2'); 'verify_T16' = @('W1') }"))[0]


def _r2_root(tmp_path):
    for d in ("shared", "app/src-tauri", "docs/adr"):
        (tmp_path / d).mkdir(parents=True)
    for f in ("shared/constants.json", "app/src-tauri/tauri.conf.json", "app/src-tauri/Cargo.toml", "app/src-tauri/Cargo.lock", "CHANGELOG.md"):
        (tmp_path / f).write_text((ROOT / f).read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "docs" / "adr" / "ADR-018-a-test.md").write_text("Status: Accepted\n", encoding="utf-8")      # the papers are not in every copy
    return (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def test_r2_lists_both_known_failures(tmp_path):
    ch = _r2_root(tmp_path)
    (tmp_path / "docs" / "adr" / "ADR-018-a-test.md").unlink()
    adr = sorted((ROOT / "docs" / "adr").glob("ADR-018-*.md"))[0]
    (tmp_path / "docs" / "adr" / adr.name).write_text(adr.read_text(encoding="utf-8"), encoding="utf-8")
    assert V.r2(tmp_path)[0]
    (tmp_path / "CHANGELOG.md").write_text(ch.replace("FR-T17-01", "FR-T17-0x"), encoding="utf-8")
    ok, msg = V.r2(tmp_path)
    assert not ok and "FR-T17-01" in msg


@pytest.mark.parametrize("name", ["shared/constants.json", "app/src-tauri/tauri.conf.json", "app/src-tauri/Cargo.toml", "app/src-tauri/Cargo.lock"])
def test_r2_refuses_one_version_left_behind(tmp_path, name):
    _r2_root(tmp_path)
    v = json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_VERSION"]
    p = tmp_path / name
    s = p.read_text(encoding="utf-8")
    at = s.index('name = "rocketstudio"') if name.endswith(".lock") else 0
    p.write_text(s[:at] + s[at:].replace(f'"{v}"', '"0.4.9"', 1), encoding="utf-8")
    ok, msg = V.r2(tmp_path)
    assert not ok and "versions differ" in msg and "0.4.9" in msg


def test_r2_wants_the_notes_of_a_later_release_with_every_known_failure(tmp_path):
    ch = _r2_root(tmp_path)
    v = json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_VERSION"]
    head = f"## v{v} "
    assert v != "0.1.0" and head in ch
    (tmp_path / "CHANGELOG.md").write_text(ch.replace(head, "## Unreleased "), encoding="utf-8")
    assert not V.r2(tmp_path)[0]
    i, j = ch.index(head), ch.index("## v0.1.0")
    for fr in V.RELEASE_FAILURES:
        (tmp_path / "CHANGELOG.md").write_text(ch[:i] + ch[i:j].replace(fr, "FR-X") + ch[j:], encoding="utf-8")
        ok, msg = V.r2(tmp_path)
        assert not ok and fr in msg


# ----------------------------------------------------------------------------- About, validation

def test_a2_required_texts_and_offer():
    ent = [{"name": "simplekml", "text": "GNU LESSER GENERAL PUBLIC LICENSE Version 3" + " x" * 200,
            "extra_texts": [{"text": "GNU GENERAL PUBLIC LICENSE Version 3"}], "source_offer": "The source of simplekml 1.3.5 ..."},
           {"name": "openrocket-database", "text": "Apache License Version 2.0", "notices": ["README"]},
           {"name": "reportlab", "text": "Redistribution and use in source and binary forms"},
           {"name": "KaTeX", "text": "Permission is hereby granted, free of charge"},
           {"name": "Inter", "text": "SIL OPEN FONT LICENSE Version 1.1"},
           {"name": "JetBrains Mono", "text": "SIL OPEN FONT LICENSE Version 1.1"}]
    eng = {"source": "laptop", "about": {"entries": ent}}
    ok, msg = V.a2(eng)
    assert ("module_collection_mode" in msg) or ok      # the spec part is judged on the repository
    bad = copy.deepcopy(eng)
    bad["about"]["entries"][0]["source_offer"] = ""
    assert "source offer" in V.a2(bad)[1]
    bad = copy.deepcopy(eng)
    bad["about"]["entries"][0]["extra_texts"] = []
    assert "gpl" in V.a2(bad)[1].lower()
    bad = copy.deepcopy(eng)
    bad["about"]["entries"][1]["notices"] = []
    assert "notices" in V.a2(bad)[1]


def test_v2_landings_minimum():
    eng = {"source": "laptop", "validation_page": {"rows": [{"key": "k1", "error_text": "0.10 %"}]}}
    ui = ui_base(validation={"rows": [{"key": "k1", "text": "V-X 0.10 % of 0.50 %"}],
                             "landings": [{"case": "V-A", "landed": True, "focused_case": "V-A"}] * 3})
    assert V.v2(eng, ui)[0]
    ui["validation"]["landings"] = [{"case": "V-A", "landed": True, "focused_case": "V-B"}] * 3
    assert not V.v2(eng, ui)[0]
    ui = ui_base(validation={"rows": [{"key": "k1", "text": "V-X 0.20 %"}], "landings": [{"case": "V-A", "landed": True, "focused_case": "V-A"}] * 3})
    assert not V.v2(eng, ui)[0]


def test_v1_needs_laptop_engine():
    assert not V.v1({"source": "cloud-dry-run", "validation_page": {"rows": []}})[0]


# ----------------------------------------------------------------------------- competitive table

def _table(tmp: Path, rows: list[str]) -> Path:
    root = tmp / "r"
    (root / "docs").mkdir(parents=True)
    head = "| Persona | Job | Verdict | How measured | Notes |\n|---|---|---|---|---|\n"
    (root / "docs" / "competitive_v0.1.md").write_text(head + "\n".join(rows) + "\n", encoding="utf-8")
    return root


def _rows(verdict_l1="faster", notes_l1="x"):
    out = []
    for per in V.PERSONAS:
        for k in range(V.JOBS_MIN):
            v = verdict_l1 if (per == "L1/L2 flyer" and k == 0) else "equal"
            n = notes_l1 if (per == "L1/L2 flyer" and k == 0) else "-"
            out.append(f"| {per} | job {k} | {v} | counted user actions in both apps on the laptop | {n} |")
    return out


def test_r1_slower_l1l2_needs_owner_decision(tmp_path):
    assert V.r1(_table(tmp_path / "a", _rows()))[0]
    assert not V.r1(_table(tmp_path / "b", _rows("slower", "we are slower")))[0]
    assert not V.r1(_table(tmp_path / "c", _rows("slower", "needs the owner's decision at G2")))[0]
    assert V.r1(_table(tmp_path / "c2", _rows("slower", "owner's decision (2026-12-01): keep, ThrustCurve files are never bundled")))[0]
    assert not V.r1(_table(tmp_path / "d", _rows()[:-1]))[0]
    assert not V.r1(_table(tmp_path / "e", [r.replace("counted user actions in both apps on the laptop", "x") for r in _rows()]))[0]


# ----------------------------------------------------------------------------- P1 matrix generator

def test_p1_expand_ids():
    assert p1_matrix.expand_ids("PRP-01…08")[-1] == "PRP-08"
    assert p1_matrix.expand_ids("UX-RD1–RD3, RD6–RD8") == ["UX-RD1", "UX-RD2", "UX-RD3", "UX-RD6", "UX-RD7", "UX-RD8"]
    assert p1_matrix.expand_ids("AER-01, 02, 03") == ["AER-01", "AER-02", "AER-03"]
    assert p1_matrix.expand_ids("CFD-01, 02 (inviscid, laminar), 06") == ["CFD-01", "CFD-02", "CFD-06"]


def test_p1_ids_from_plan_include_t18_and_exclude_later():
    ids = p1_matrix.p1_ids(ROOT / "PLAN.md")["ids"]
    for i in ("SH-09", "HLP-03", "HLP-04", "HOME-01", "UX-H1", "UX-SE1", "PRP-01", "FLT-17", "UI-08", "CERT-05"):
        assert i in ids, i
    for i in ("SH-07", "LIQ-01", "HYB-01", "CFD-01", "OPT-01", "UX-L1", "MC-04", "DES-07", "UX-RD4"):
        assert i not in ids, i


def test_p1_matrix_missing_fails_m1(tmp_path, monkeypatch):
    fake = {"p1_ids": 2, "covered": 1, "missing": ["SH-09"], "rows": [], "untiered": []}
    monkeypatch.setattr(p1_matrix, "matrix", lambda *a, **k: fake)
    monkeypatch.setattr(V, "OUT", tmp_path)
    ok, msg = V.m1(ROOT)
    assert not ok and "SH-09" in msg


def test_p1_evidence_counts_only_webview2(tmp_path):
    root = tmp_path / "r"
    (root / "results" / "T18" / "ui").mkdir(parents=True)
    (root / "results" / "T18" / "ui" / "e2e.json").write_text(json.dumps({"source": "chrome-cloud", "coverage": {"SH-09": [{"ok": True}]}}))
    (root / "engine" / "tests" / "unit").mkdir(parents=True)
    (root / "tools").mkdir()
    ev = p1_matrix.evidence(root, root / "results" / "T18" / "logs")
    assert "SH-09" not in ev
    (root / "results" / "T18" / "ui" / "e2e.json").write_text(json.dumps({"source": "webview2", "coverage": {"SH-09": [{"ok": False}]}}))
    ev = p1_matrix.evidence(root, root / "results" / "T18" / "logs")
    assert ev["SH-09"][0]["ok"] is False


# ----------------------------------------------------------------------------- the rest of the measured checks refuse cloud sources

@pytest.mark.parametrize("fn", ["e3", "v1", "a1", "a2", "b1"])
def test_engine_checks_refuse_cloud(fn):
    eng = {"source": "cloud-dry-run", "examples": [], "validation_page": {"rows": []}, "about": {"entries": []},
           "byte_identity": {"files": 99, "identical": 99, "examples": list(V.EXAMPLES), "recent_reopen_identical": True}}
    f = getattr(V, fn)
    ok, msg = f(eng) if fn != "e3" else f(eng, ui_base())
    assert not ok and "cloud-dry-run" in msg


@pytest.mark.parametrize("fn", ["e2", "h1", "p1", "u1"])
def test_page_checks_refuse_cloud(fn):
    ok, msg = getattr(V, fn)(ui_base(source="chrome-cloud"))
    assert not ok and "chrome-cloud" in msg


def test_h1_settings_must_persist():
    ui = ui_base(home={"engine_badges": ["thermo", "flight"], "offline_ready": True, "recent_listed_saved": True, "recent_opened": True,
                       "example_cards": [{"description": "d", "difficulty": "beginner"}] * 5},
                 settings={k: {"changed": True, "persisted": True} for k in ("units", "theme", "online_data", "safety_limits")})
    assert V.h1(ui)[0]
    ui["settings"]["theme"]["persisted"] = False
    assert not V.h1(ui)[0]


def test_l1_refuses_any_non_laptop_source():
    good = ({"source": "laptop"}, {"source": "webview2"}, {"source": "laptop"}, {"source": "laptop"}, {"source": "owner"}, {"source": "owner"})
    ok, msg = V.l1(*good)
    assert ok or "golden" in msg
    bad = list(good)
    bad[4] = {"source": "laptop"}
    assert "owner/clean_install.json" in V.l1(*bad)[1]


def test_n1_needs_t18_capture_and_runtime_version(tmp_path):
    cap = {"task": "T18", "mode": "app", "etw_ok": True, "app_events_not_excepted": 0, "app_dns_not_excepted": 0, "app_events_loopback": 10,
           "network": {"default_routes": 1}}
    tour = {"tour": {"pages": _pages(), "example_opened": True, "solved": True, "pdf_exported": 1, "walkthrough": True},
            "webview2_version": "999.0.0.0"}
    ok, msg = V.n1(cap, tour)
    assert not ok and "docs/offline.md" in msg              # the doc must name the runtime of the capture
    cap2 = dict(cap, app_events_not_excepted=1)
    assert "outside" in V.n1(cap2, tour)[1]
    tour2 = copy.deepcopy(tour)
    tour2["tour"]["pdf_exported"] = 0
    assert "pdf_exported" in V.n1(cap, tour2)[1]


def test_runtime_imports_scan_finds_the_engines():
    got = V.runtime_imports(ROOT)
    assert {"numpy", "scipy", "rocketpy", "reportlab", "pydantic"} <= got
    assert "json" not in got and "rocketstudio" not in got


# ----------------------------------------------------------------------------- Q2: T17's additions counted in the release

def _q2_inputs(tmp_path):
    lic = tmp_path / "licences.json"
    lic.write_text(json.dumps({"rows": [{"name": "reportlab", "version": "5.0.1"}]}), encoding="utf-8")
    text = "Permission is hereby granted " * 20
    eng = {"source": "laptop", "about": {"entries": [{"name": "reportlab", "version": "5.0.1", "text": text},
                                                     {"name": "KaTeX", "version": "0.19.1", "text": text}]}}
    con = {th: {"paper_samples": 40, "worst_paper": 6.1} for th in V.THEMES}
    ui = {"source": "webview2", "keyboard": {"pdf_exported": True}, "contrast": con}
    return lic, eng, ui


def _q2_root(tmp: Path) -> Path:
    for f in ("engine/requirements.txt", "app/ui/shell/vendor/manifest.json", "engine/rocketstudio/api/server.py",
              "app/ui/shell/css/tokens.css", "tools/run_T11.py", "tools/run_T18.ps1"):
        (tmp / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, tmp / f)
    return tmp


def test_q2_good(tmp_path):
    lic, eng, ui = _q2_inputs(tmp_path)
    ok, msg = V.q2(eng, ui, ROOT, lic)
    assert ok, msg
    assert "reportlab 5.0.1" in msg and "KaTeX 0.19.1" in msg


def test_q2_faults(tmp_path):
    lic, eng, ui = _q2_inputs(tmp_path)
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"rows": [{"name": "reportlab", "version": "4.4.4"}]}), encoding="utf-8")
    assert "licence list" in V.q2(eng, ui, ROOT, old)[1]
    e2 = copy.deepcopy(eng)
    e2["about"]["entries"][1]["version"] = "0.16.0"
    assert "KaTeX".lower() in V.q2(e2, ui, ROOT, lic)[1].lower()
    e3 = copy.deepcopy(eng)
    e3["about"]["entries"][0]["text"] = "BSD"
    assert "full licence text for reportlab" in V.q2(e3, ui, ROOT, lic)[1]
    u2 = copy.deepcopy(ui)
    u2["contrast"]["hc-light"]["paper_samples"] = 3
    assert "hc-light" in V.q2(eng, u2, ROOT, lic)[1]
    u3 = copy.deepcopy(ui)
    u3["contrast"]["dark"]["worst_paper"] = 4.2
    assert "4.20" in V.q2(eng, u3, ROOT, lic)[1]
    u4 = copy.deepcopy(ui)
    u4["keyboard"]["pdf_exported"] = False
    assert "no PDF" in V.q2(eng, u4, ROOT, lic)[1]
    u5 = dict(ui, source="chrome-cloud")
    assert not V.q2(eng, u5, ROOT, lic)[0]
    # repository faults: a smaller body limit, a route dropped, a paper token removed, run_T11's console fix removed
    r = _q2_root(tmp_path / "r")
    srv = r / "engine/rocketstudio/api/server.py"
    s = srv.read_text(encoding="utf-8")
    srv.write_text(s.replace("PROJECT_BODY = 64 << 20", "PROJECT_BODY = 16 << 20"), encoding="utf-8")
    assert "64 MiB" in V.q2(eng, ui, r, lic)[1]
    srv.write_text(s.replace('"/v1/reports/export"', '"/v1/reports/x"'), encoding="utf-8")
    assert "/v1/reports/export" in V.q2(eng, ui, r, lic)[1]
    srv.write_text(s, encoding="utf-8")
    tok = r / "app/ui/shell/css/tokens.css"
    tok.write_text(tok.read_text(encoding="utf-8").replace("--paper-muted:", "--paper-mute:"), encoding="utf-8")
    assert "--paper-muted" in V.q2(eng, ui, r, lic)[1]
    shutil.copy(ROOT / "app/ui/shell/css/tokens.css", tok)
    t11 = r / "tools/run_T11.py"
    t11.write_text(t11.read_text(encoding="utf-8").replace('reconfigure(errors="replace")', "reconfigure()"), encoding="utf-8")
    assert "run_T11.py" in V.q2(eng, ui, r, lic)[1]


# ----------------------------------------------------------------------------- E3: values and data sources = the golden's

def _e3_case(tmp_path, golden_sources, eng_sources, app_sources):
    vals = {f"m.v{i}": 1.0 + i for i in range(V.GOLDEN_VALUES_MIN + 5)}
    gd = tmp_path / "examples" / "goldens"
    gd.mkdir(parents=True)
    eng = {"source": "laptop", "examples": []}
    ui = {"source": "webview2", "examples": {}}
    for eid in V.EXAMPLES:
        g = {"example": eid, "source": "laptop", "values": vals}
        if golden_sources is not None:
            g["sources"] = golden_sources if eid == "knsb-dual-deploy" else {}
        (gd / f"{eid}.json").write_text(json.dumps(g), encoding="utf-8")
        eng["examples"].append({"id": eid, "values": vals, "sources": eng_sources if eid == "knsb-dual-deploy" else {}})
        ui["examples"][eid] = {"values": vals, "sources": app_sources if eid == "knsb-dual-deploy" else {}}
    return eng, ui


def test_e3_sources_must_match(tmp_path):
    cea = {"solid.thermo.source_kind": "cea"}
    eng, ui = _e3_case(tmp_path / "a", cea, cea, cea)
    assert V.e3(eng, ui, tmp_path / "a")[0]
    # T18 laptop run 1: a golden from the embedded table against the installed app on NASA CEA
    eng, ui = _e3_case(tmp_path / "b", {"solid.thermo.source_kind": "table"}, {"solid.thermo.source_kind": "table"}, cea)
    ok, msg = V.e3(eng, ui, tmp_path / "b")
    assert not ok and "installed app" in msg and "table" in msg
    # an old golden without sources holds no source-dependent numbers: equal only to a run that has none either
    eng, ui = _e3_case(tmp_path / "c", None, cea, cea)
    assert not V.e3(eng, ui, tmp_path / "c")[0]
    eng, ui = _e3_case(tmp_path / "d", cea, cea, None)
    ok, msg = V.e3(eng, ui, tmp_path / "d")
    assert not ok and "no data sources recorded" in msg


# ----------------------------------------------------------------------------- M2: the shipped ThrustCurve.org snapshot (MOT-07)

def _m2_inputs(tmp_path):
    root = tmp_path / "root"
    (root / "results" / "T10").mkdir(parents=True)
    (root / "results" / "T2" / "logs").mkdir(parents=True)
    (root / "results" / "T10" / "library.json").write_text(json.dumps({"source": "laptop", "download_report": {"files": 1944}}), encoding="utf-8")
    (root / "results" / "T2" / "logs" / "licences.json").write_text(json.dumps({"ui_fonts_data": [
        {"name": V.TC_ROW, "licence": "Bundled with ThrustCurve.org's written permission; per-file licence classes kept",
         "files": ["data/thrustcurve/LICENSE.txt"]}]}), encoding="utf-8")
    tcb = {"source": "laptop", "check": {"ok": True, "problems": []}, "files": 1950, "records": 3540, "snapshot_utc": "2026-11-29T10:00:00Z",
           "licence_counts": {"PD": 662, "free": 36, "unknown": 1252}, "permission_sha256": "a" * 64, "bundle_json_sha256": "b" * 64}
    inst = {"source": "laptop", "tc_snapshot": {"ok": True, "problems": [], "files": 1950, "records": 3540, "bundle_json_sha256": "b" * 64}}
    snap = {"records": 3540, "files": 1950, "shown": False}
    ui = ui_base(coverage={"MOT-07": [{"name": n, "ok": True} for n in "abcd"]},
                 bundled_motors={"state": "hidden by the user's download", "ok": True, "snapshot": snap, "online_enabled": False})
    owner = _owner(bundled_motors={"state": "shown", "ok": True, "listed": 3540, "motor": {"designation": "H128W"},
                                   "flight": {"apogee_agl_m": 512.0}, "errors": []})
    return root, tcb, inst, ui, owner


def test_m2_good(tmp_path):
    root, tcb, inst, ui, owner = _m2_inputs(tmp_path)
    ok, msg = V.m2(tcb, inst, ui, owner, root)
    assert ok, msg
    assert "1950 files" in msg and "H128W" in msg


def test_m2_faults(tmp_path):
    root, tcb, inst, ui, owner = _m2_inputs(tmp_path)

    def bad(what, **ch):
        a = {"tcb": copy.deepcopy(tcb), "inst": copy.deepcopy(inst), "ui": copy.deepcopy(ui), "owner": copy.deepcopy(owner)}
        for k, f in ch.items():
            f(a[k])
        ok, msg = V.m2(a["tcb"], a["inst"], a["ui"], a["owner"], root)
        assert not ok and what in msg, (what, msg)

    bad("needs 'laptop'", tcb=lambda d: d.update(source="cloud"))
    bad("not the whole database", tcb=lambda d: d.update(files=1943, licence_counts={"PD": 662, "free": 34, "unknown": 1247}))
    bad("fails its check", tcb=lambda d: d.update(check={"ok": False, "problems": ["1 of 1950 files missing or changed"]}))
    bad("licence classes", tcb=lambda d: d.update(licence_counts={"PD": 662, "free": 36, "unknown": 1251}))
    bad("licence classes", tcb=lambda d: d.update(licence_counts={"PD": 662, "free": 36, "cc-by": 1252}))
    bad("holds no data/motors/thrustcurve", inst=lambda d: d.update(tc_snapshot=None))
    bad("not the one the tcbundle stage built", inst=lambda d: d["tc_snapshot"].update(bundle_json_sha256="c" * 64))
    bad("shipped snapshot fails", inst=lambda d: d["tc_snapshot"].update(ok=False, problems=["x"]))
    bad("page run", ui=lambda d: d["coverage"]["MOT-07"].__setitem__(1, {"name": "listed", "ok": False}))
    bad("MOT-07 assertions", ui=lambda d: d["coverage"].update({"MOT-07": [{"name": "a", "ok": True}]}))
    bad("the app shows 10 motors", ui=lambda d: d["bundled_motors"]["snapshot"].update(records=10))
    bad("needs 'webview2'", ui=lambda d: d.update(source="chrome-cloud"))
    bad("owner's clean account: snapshot", owner=lambda d: d["bundled_motors"].update(state="hidden by the user's download"))
    bad("owner's clean account: snapshot", owner=lambda d: d["bundled_motors"].update(ok=False))
    bad("owner's clean account lists 3539", owner=lambda d: d["bundled_motors"].update(listed=3539))
    bad("needs 'owner'", owner=lambda d: d.update(source="laptop"))
    # no T10 laptop download to compare with, and no licences row
    (root / "results" / "T10" / "library.json").write_text(json.dumps({"source": "cloud", "download_report": {"files": 1944}}), encoding="utf-8")
    assert "no laptop download" in V.m2(tcb, inst, ui, owner, root)[1]
    (root / "results" / "T10" / "library.json").write_text(json.dumps({"source": "laptop", "download_report": {"files": 1944}}), encoding="utf-8")
    (root / "results" / "T2" / "logs" / "licences.json").write_text(json.dumps({"ui_fonts_data": []}), encoding="utf-8")
    assert "written permission" in V.m2(tcb, inst, ui, owner, root)[1]
    assert not V.m2(None, inst, ui, owner, root)[0]


def test_l1_refuses_a_cloud_snapshot():
    good = ({"source": "laptop"}, {"source": "webview2"}, {"source": "laptop"}, {"source": "laptop"}, {"source": "owner"}, {"source": "owner"})
    assert "tcbundle.json" in V.l1(*good, {"source": "cloud"})[1]
