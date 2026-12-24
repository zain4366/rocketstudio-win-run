"""Negative tests of verify_T11: every check passes on a complete, good result and fails on each
planted fault (wrong source, a number past its threshold, a missing part). No engine needed."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_T11 as v  # noqa: E402

FILES = [f"Example {i}.ork" for i in range(17)]


def good_engine() -> dict:
    an = {k: {"volume_rel": 2e-5, "mass_rel": 2e-5, "cg_rel_length": 1e-5} for k in v.ANALYTIC_CASES + v.ANALYTIC_MORE}
    an["inertia"] = {k: {"axial_rel": 1e-5, "transverse_rel": 3e-5} for k in v.INERTIA_CASES}
    shapes = {s: {"end_error_m": 0.0, "monotonic": True, "parameter_changes_profile": True} for s in v.SHAPES}
    shapes["ogive_tangent"]["base_slope"] = 0.0
    shapes["extras"] = {k: True for k in ("wall_thickness", "filled", "hollow", "clipped_transition", "unclipped_transition")}
    fins = {t: {"area_rel": 1e-9, "centroid_rel": 1e-9} for t in v.FIN_TYPES}
    fins["options"] = {"cant": True, "tabs": True, "fillets": True}
    fins["cross_sections"] = {k: True for k in v.CROSS_SECTIONS}
    fins["airfoil"] = {"selig": True, "lednicer": True, "malformed_refused": True}
    seen = ["nosecone/length", "bodytube/radius", "trapezoidfinset/appearance"]
    cov = {"paths": {"nosecone/length": {"status": "used"}, "bodytube/radius": {"status": "used"},
                     "trapezoidfinset/appearance": {"status": "ignored", "why": "appearance (T24)"}},
           "seen_in_examples": seen, "unsupported_met_without_warning": []}
    part = {"in_file": 3, "imported": 3}
    imports = {"files": [{"file": f, **{k: dict(part) for k in v.IMPORT_PARTS}, "unresolved_motors_warned": True} for f in FILES]}
    return {
        "source": "laptop", "analytic": an, "shapes": shapes, "fins": fins,
        "fuzz": {"inputs": 1200, "other_exceptions": 0, "timeouts": 0, "slowest_s": 0.2, "example": "",
                 "hostile": {h: {"refused": True, "wrote_files": False} for h in v.HOSTILE}},
        "coverage": cov, "imports": imports,
        "presets": {"bundled_count": 4000, "parse_errors": [], "missing_fields": 0,
                    "behaviour": {k: True for k in ("search", "diameter_filter", "user_folder_read", "newer_user_wins",
                                                    "newer_bundled_wins", "malformed_skipped_warned")}},
        "materials": {"custom_kept_in_project": True, "ork_density_kept": True},
        "overrides": {k: True for k in ("mass_component", "mass_subtree", "cg_component", "cg_subtree", "cd_stored",
                                        "stage_override", "examples_applied")},
        "inertia": {"examples": [{"file": f, "symmetric": True, "positive_definite": True, "triangle": True,
                                  "rocketpy_keys": True, "long_rel_or": 0.02, "rot_rel_or": 0.03} for f in FILES]},
        "warnings": {"cases": [{"case": f"c{i}", "warned": True, "names_all": True} for i in range(9)], "clean_design_warnings": 0},
        "project": {"stored_at": "modules.design.inputs", "roundtrip_identical": True, "examples_roundtripped": 17,
                    "stale_after_design_change": ["aero", "recovery", "flight"]},
    }


def good_ref() -> dict:
    return {"source": "laptop", "openrocket_version": "24.12", "examples_in_program": 17,
            "files": [{"file": f, "sha256": f"{i:064x}"} for i, f in enumerate(FILES)]}


def good_cert() -> dict:
    rows = [{"file": f, "sha256": f"{i:064x}", "structure": {"mass_rel": 0.004, "cg_rel_length": -0.002},
             "launch": {"mass_rel": -0.003, "cg_rel_length": 0.001}} for i, f in enumerate(FILES)]
    return {"source": "laptop", "rows": rows}


@pytest.mark.parametrize("fn", [v.a1, v.a2, v.a3, v.f1, v.i1, v.p1, v.o1, v.n1, v.w1, v.j1])
def test_good_engine_passes(fn):
    ok, msg = fn(good_engine())
    assert ok, msg


@pytest.mark.parametrize("fn", [v.a1, v.a2, v.a3, v.f1, v.i1, v.p1, v.o1, v.n1, v.w1, v.j1])
def test_cloud_source_fails(fn):
    e = good_engine()
    e["source"] = "cloud-dry-run"
    assert not fn(e)[0]
    assert not fn(None)[0]


def _bad(path: list, value):
    e = good_engine()
    d = e
    for k in path[:-1]:
        d = d[k]
    d[path[-1]] = value
    return e


@pytest.mark.parametrize("fn,path,value", [
    (v.a1, ["analytic", "cone", "volume_rel"], 0.0011),
    (v.a1, ["analytic", "ogive_tangent", "mass_rel"], 0.002),
    (v.a1, ["analytic", "fin_trapezoid", "cg_rel_length"], float("nan")),
    (v.a1, ["analytic", "inertia", "tube", "transverse_rel"], 0.0015),
    (v.a2, ["shapes", "haack_lv", "end_error_m"], 1e-6),
    (v.a2, ["shapes", "power", "parameter_changes_profile"], False),
    (v.a2, ["shapes", "ogive_tangent", "base_slope"], 0.01),
    (v.a2, ["shapes", "extras", "filled"], False),
    (v.a3, ["fins", "freeform", "area_rel"], 1e-5),
    (v.a3, ["fins", "options", "tabs"], False),
    (v.a3, ["fins", "cross_sections", "airfoil"], False),
    (v.a3, ["fins", "airfoil", "malformed_refused"], False),
    (v.f1, ["fuzz", "inputs"], 999),
    (v.f1, ["fuzz", "other_exceptions"], 1),
    (v.f1, ["fuzz", "slowest_s"], 2.5),
    (v.f1, ["fuzz", "hostile", "zip_bomb", "refused"], False),
    (v.f1, ["fuzz", "hostile", "parent_path", "wrote_files"], True),
    (v.p1, ["presets", "behaviour", "newer_user_wins"], False),
    (v.o1, ["overrides", "cg_subtree"], False),
    (v.w1, ["warnings", "clean_design_warnings"], 1),
    (v.j1, ["project", "roundtrip_identical"], False),
    (v.j1, ["project", "stale_after_design_change"], ["aero"]),
])
def test_planted_faults_fail(fn, path, value):
    assert not fn(_bad(path, value))[0]


def test_i1_counts_and_warning():
    e = good_engine()
    e["imports"]["files"][3]["overrides"] = {"in_file": 3, "imported": 2}
    assert not v.i1(e)[0]
    e = good_engine()
    e["imports"]["files"][0]["unresolved_motors_warned"] = False
    assert not v.i1(e)[0]
    e = good_engine()
    e["imports"]["files"] = e["imports"]["files"][:16]
    assert not v.i1(e)[0]


def test_n1_needs_every_example_and_properties():
    e = good_engine()
    e["inertia"]["examples"][2]["positive_definite"] = False
    assert not v.n1(e)[0]
    e = good_engine()
    e["inertia"]["examples"].pop()
    assert not v.n1(e)[0]


def test_w1_names_and_count():
    e = good_engine()
    e["warnings"]["cases"][0]["names_all"] = False
    assert not v.w1(e)[0]
    e = good_engine()
    e["warnings"]["cases"] = e["warnings"]["cases"][:7]
    assert not v.w1(e)[0]


def test_c1_good_and_thresholds():
    ok, msg = v.c1(good_cert(), good_ref(), expl={})
    assert ok, msg
    for kind, key, val in (("structure", "mass_rel", 0.0101), ("launch", "mass_rel", -0.011),
                           ("structure", "cg_rel_length", 0.0051), ("launch", "cg_rel_length", float("nan"))):
        c = good_cert()
        c["rows"][5][kind][key] = val
        assert not v.c1(c, good_ref(), expl={})[0], (kind, key, val)


def test_c1_explained_miss_passes_only_with_entry():
    c = good_cert()
    c["rows"][4]["launch"]["mass_rel"] = 0.02
    assert not v.c1(c, good_ref(), expl={})[0]
    expl = {(FILES[4], "launch_mass"): {"cause": "method"}}
    assert v.c1(c, good_ref(), expl=expl)[0]
    assert not v.c1(c, good_ref(), expl={(FILES[4], "launch_cg"): {"cause": "method"}})[0]


def test_c1_needs_all_examples_and_laptop():
    c = good_cert()
    c["rows"] = c["rows"][:16]
    assert not v.c1(c, good_ref(), expl={})[0]
    c = good_cert()
    c["source"] = "cloud-dry-run"
    assert not v.c1(c, good_ref(), expl={})[0]
    r = good_ref()
    r["source"] = "cloud-dry-run"
    assert not v.c1(good_cert(), r, expl={})[0]
    c = good_cert()
    c["rows"][1]["error"] = "BadOrk: no rocket"
    assert not v.c1(c, good_ref(), expl={})[0]


def test_explanations_file_rules(tmp_path):
    p = tmp_path / "e.json"
    p.write_text(json.dumps({"entries": [
        {"file": "A.ork", "quantity": "launch_mass", "cause": "method", "why": "OpenRocket counts X; we count Y, a measured difference."},
        {"file": "B.ork", "quantity": "launch_mass", "cause": "because", "why": "an unknown cause is not an explanation at all"},
        {"file": "C.ork", "quantity": "launch_mass", "cause": "method", "why": "short"}]}), encoding="utf-8")
    e = v.explanations(p)
    assert ("A.ork", "launch_mass") in e and len(e) == 1


def _fake_repo(tmp_path: Path, jar_bytes=b"jar", src_text="// SPDX-License-Identifier: GPL-3.0-or-later\nclass A {}\n"):
    src = tmp_path / "tools/or_reference/src"
    src.mkdir(parents=True)
    (src / "A.java").write_text(src_text, encoding="utf-8")
    dist = tmp_path / "tools/or_reference/dist"
    dist.mkdir(parents=True)
    (dist / "or_reference.jar").write_bytes(jar_bytes)
    man = {"jar": "tools/or_reference/dist/or_reference.jar", "jar_sha256": hashlib.sha256(jar_bytes).hexdigest(),
           "sources": {"tools/or_reference/src/A.java": hashlib.sha256(src_text.encode()).hexdigest()}}
    (dist / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    (tmp_path / "engine").mkdir()
    (tmp_path / "app").mkdir()
    return tmp_path


def test_r1_and_build_manifest(tmp_path):
    root = _fake_repo(tmp_path)
    ok, msg = v.r1(good_ref(), good_cert(), root=root)
    assert ok, msg
    r = good_ref()
    r["openrocket_version"] = "23.09"
    assert not v.r1(r, good_cert(), root=root)[0]
    r = good_ref()
    r["files"][0]["error"] = "RocketLoadException"
    assert not v.r1(r, good_cert(), root=root)[0]
    c = good_cert()
    c["rows"][2]["sha256"] = "f" * 64
    assert not v.r1(good_ref(), c, root=root)[0]
    r = good_ref()
    r["examples_in_program"] = 18
    assert not v.r1(r, good_cert(), root=root)[0]
    (root / "tools/or_reference/src/A.java").write_text("// changed\n", encoding="utf-8")
    assert not v.r1(good_ref(), good_cert(), root=root)[0]


def test_x1_gpl_separation(tmp_path):
    root = _fake_repo(tmp_path)
    assert v.x1(good_ref(), root=root)[0]
    (root / "engine" / "bad.py").write_text("import jpype  # info.openrocket.core\n", encoding="utf-8")
    assert not v.x1(good_ref(), root=root)[0]
    (root / "engine" / "bad.py").unlink()
    ex = root / "engine" / "copy.ork"
    ex.write_bytes(b"PK example")
    ref = good_ref()
    ref["files"][0]["sha256"] = hashlib.sha256(b"PK example").hexdigest()
    assert not v.x1(ref, root=root)[0]
    ex.unlink()
    (root / "tools/or_reference/src/A.java").write_text("class A {}\n", encoding="utf-8")
    assert not v.x1(good_ref(), root=root)[0]
    assert not v.x1(None, root=root)[0]


def test_k1_coverage(tmp_path):
    root = tmp_path
    (root / "results/T11").mkdir(parents=True)
    md = root / "results/T11/ork_coverage.md"
    md.write_text("| `nosecone/length` | used |\n| `bodytube/radius` | used |\n| `trapezoidfinset/appearance` | ignored |\n", encoding="utf-8")
    assert v.k1(good_engine(), root=root)[0]
    e = good_engine()
    e["coverage"]["seen_in_examples"].append("rocket/revision")
    assert not v.k1(e, root=root)[0]
    e = good_engine()
    e["coverage"]["paths"]["bodytube/radius"]["status"] = "maybe"
    assert not v.k1(e, root=root)[0]
    e = good_engine()
    e["coverage"]["unsupported_met_without_warning"] = ["podset/x"]
    assert not v.k1(e, root=root)[0]
    md.write_text("| `nosecone/length` | used |\n", encoding="utf-8")
    assert not v.k1(good_engine(), root=root)[0]


def _snapshot(root: Path, modify=False, mark=False):
    snap = root / "data/parts/openrocket-database"
    snap.mkdir(parents=True)
    (snap / "LICENSE").write_text("Apache License\nVersion 2.0, January 2004\n", encoding="utf-8")
    body = b"<?xml version='1.0'?>\n<!-- by Dave Cook -->\n<OpenRocketComponent/>\n"
    (snap / "a.orc").write_bytes(body)
    man = {"commit": "c2e7c291c06b4a9c2ed7cf8179bc70856e8bfe64", "files": {"a.orc": hashlib.sha256(body).hexdigest()},
           "modified": ["a.orc"] if mark else []}
    (snap / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    if modify:
        txt = body.replace(b"<!-- by", b"<!-- Modified by the app (T11): x. by" if mark else b"<!-- by")
        (snap / "a.orc").write_bytes(txt + b"<!-- edit -->")
    (root / "docs").mkdir()
    (root / "docs/licences.md").write_text("bundled at data/parts/openrocket-database\n", encoding="utf-8")
    (root / "NOTICE.md").write_text("openrocket-database (Apache-2.0)\n", encoding="utf-8")
    return root


def test_d1_snapshot(tmp_path):
    assert v.d1(good_engine(), root=_snapshot(tmp_path / "a"))[0]
    assert not v.d1(good_engine(), root=_snapshot(tmp_path / "b", modify=True))[0]
    assert v.d1(good_engine(), root=_snapshot(tmp_path / "c", modify=True, mark=True))[0]
    e = good_engine()
    e["presets"]["parse_errors"] = ["x.orc: line 3"]
    assert not v.d1(e, root=_snapshot(tmp_path / "d"))[0]
    e = good_engine()
    e["presets"]["missing_fields"] = 2
    assert not v.d1(e, root=_snapshot(tmp_path / "e"))[0]


def test_m1_materials(tmp_path):
    (tmp_path / "data").mkdir()
    recs = [{"name": f"m{i}", "type": ("bulk", "surface", "line")[i % 3], "density": 1.0 + i, "source": "a book, p. 3"} for i in range(31)]
    (tmp_path / "data/materials.json").write_text(json.dumps({"records": recs}), encoding="utf-8")
    assert v.m1(good_engine(), root=tmp_path)[0]
    recs[4]["source"] = ""
    (tmp_path / "data/materials.json").write_text(json.dumps({"records": recs}), encoding="utf-8")
    assert not v.m1(good_engine(), root=tmp_path)[0]
    recs[4]["source"] = "x"
    recs[5]["density"] = 0
    (tmp_path / "data/materials.json").write_text(json.dumps({"records": recs}), encoding="utf-8")
    assert not v.m1(good_engine(), root=tmp_path)[0]


def test_h1_stale(monkeypatch):
    import types
    monkeypatch.setitem(sys.modules, "run_T11", types.SimpleNamespace(code_hash=lambda: "a" * 64))
    assert v.h1({"code_hash": "a" * 64})[0]
    assert not v.h1({"code_hash": "b" * 64})[0]
    assert not v.h1(None)[0]
