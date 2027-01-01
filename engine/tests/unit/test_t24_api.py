"""T24 sidecar routes (UX-RD4, DES-07, DES-11, DES-13..16, STR-07): every change is one undo step, notes for the build leave results current, files
go out and come back, and a request that cannot be met says why."""

from __future__ import annotations

import base64
import csv
import io
import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from t6_helpers import req, start, stop
from t7_helpers import wait_job
from t24_helpers import designs
from rocketstudio.design import massprops, model


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, _ = start(tmp_path)
    port = httpd.server_port
    req(port, "POST", "/v1/project/new", {"name": "t24"})
    yield port, sc
    stop(httpd)


def ok(port, method, path, body=None):
    st, out = req(port, method, path, body)
    assert st in (200, 202), (path, st, out)
    return out


def starter(port):
    s = ok(port, "POST", "/v1/design/new", {"kind": "starter"})
    ok(port, "POST", "/v1/design/motor", {"mount_id": s["mounts"][0]["id"], "key": "generic:generic-h"})
    return s["design"], s["mounts"][0]["id"]


def live(port):
    return ok(port, "POST", "/v1/design/live", {})


def one(d, *types):
    return next(c for c, _ in model.walk(d["rocket"]) if c["type"] in types)


def test_the_3d_scene_holds_motors_and_sends_a_mesh_once(up):
    port, _ = up
    st, e = req(port, "POST", "/v1/design/scene3d", {})
    assert st in (404, 409, 422) and e["fix"]
    starter(port)
    a = ok(port, "POST", "/v1/design/scene3d", {})
    assert any(p["type"] == "motor" for p in a["parts"]) and a["revision"] >= 1
    b = ok(port, "POST", "/v1/design/scene3d", {"have": list(a["meshes"])})
    assert b["meshes"] == {} and len(b["parts"]) == len(a["parts"])
    assert req(port, "POST", "/v1/design/scene3d", {"have": [1]})[0] == 422


def test_a_cluster_takes_its_motors_along_as_one_undo_step(up):
    port, sc = up
    d, mount = starter(port)
    before = json.dumps([sc.session.inputs_of("design"), sc.session.inputs_of("motor_library")], sort_keys=True)
    st, e = req(port, "POST", "/v1/design/cluster", {"id": one(d, "body_tube")["id"], "cluster": "double"})
    assert st == 422 and e["code"] == "NOT_AN_INNER_TUBE"
    r = ok(port, "POST", "/v1/design/cluster", {"id": mount, "points": [[0.0, 0.015], [0.0, -0.015], [0.01, 0.0]]})
    assert r["motors"] == 3 and r["configurations_changed"] == 1
    assert sc.session.inputs_of("motor_library")["configurations"][0]["stages"][0]["mounts"][0]["count"] == 3
    r = ok(port, "POST", "/v1/design/cluster", {"id": mount, "scale": 1.5, "rotation_rad": 0.3})
    assert massprops.cluster_count(model.find(r["design"], mount)) == 3 and r["configurations_changed"] == 0
    ok(port, "POST", "/v1/project/undo", {})
    ok(port, "POST", "/v1/project/undo", {})
    assert json.dumps([sc.session.inputs_of("design"), sc.session.inputs_of("motor_library")], sort_keys=True) == before
    assert req(port, "POST", "/v1/design/cluster", {"id": mount})[0] == 422


def test_cluster_places_tell_when_tubes_touch_or_leave_the_body(up):
    port, _ = up
    d, mount = starter(port)
    where = lambda: ok(port, "POST", "/v1/design/cluster/places", {"id": mount})  # noqa: E731
    r = model.find(d, mount)["outer_radius_m"]
    a = where()
    assert a["offsets"] == [[0.0, 0.0]] and a["center"] == [0.0, 0.0] and a["tube_radius_m"] == r and not a["overlap"] and not a["outside"]
    ok(port, "POST", "/v1/design/cluster", {"id": mount, "points": [[0.0, 0.0], [1.9 * r, 0.0]]})
    b = where()
    assert b["overlap"] and b["offsets"][1] == pytest.approx([1.9 * r, 0.0])
    ok(port, "POST", "/v1/design/cluster", {"id": mount, "scale": 20.0})
    assert where()["outside"] and not where()["overlap"]
    st, e = req(port, "POST", "/v1/design/cluster/places", {"id": one(d, "body_tube")["id"]})
    assert st == 422 and e["code"] == "NOT_AN_INNER_TUBE"


def test_budgets_parts_checklist_and_log_keep_the_results_current(up):
    port, sc = up
    d, _ = starter(port)
    m = live(port)["mass"]["launch_kg"]
    fin = one(d, "trapezoid_fins", "freeform_fins", "elliptical_fins")
    h = sc.session.input_hash("design") if hasattr(sc.session, "input_hash") else None
    s = ok(port, "GET", "/v1/design/build")
    assert s["mass"]["mass_kg"] == pytest.approx(m, rel=1e-12) and not s["build"].get("iterations")
    s = ok(port, "POST", "/v1/design/build/set", {"patch": {"buy": {fin["id"]: {"unit_cost": 4.0, "supplier": "Shop"}}, "currency": "EUR", "targets": {"mass_kg": 2.0},
                                                             "log": [{"id": "l1", "date": "2026-12-24", "text": "Cut the fins."}]}})
    assert s["parts"]["total"]["cost"] == pytest.approx(4.0 * fin["fin_count"]) and s["build"]["log"][0]["text"] == "Cut the fins."
    first = s["checklist"]["rows"][0]["id"]
    s = ok(port, "POST", "/v1/design/build/set", {"patch": {"checklist": {"done": [first], "own": [], "hidden": []}}})
    assert s["checklist"]["done"] == 1 and s["parts"]["currency"] == "EUR"
    s = ok(port, "POST", "/v1/design/build/record", {"date": "2026-12-24", "name": "first"})
    assert len(s["build"]["iterations"]) == 1 and s["build"]["iterations"][0]["numbers"]["mass_kg"] == pytest.approx(m, rel=1e-9)
    if h is not None:
        assert sc.session.input_hash("design") == h
    f = ok(port, "POST", "/v1/design/build/csv", {})
    assert f["filename"].endswith(".csv") and next(csv.reader(io.StringIO(f["text"].lstrip("\ufeff"))))[0]
    for bad in ({"patch": {"log": [{"id": "a", "date": "x", "text": "y"}]}}, {"patch": {"nothing": 1}}, {"patch": {}}):
        st, e = req(port, "POST", "/v1/design/build/set", bad)
        assert st == 422 and e["message"]
    for _ in range(3):
        ok(port, "POST", "/v1/project/undo", {})
    assert ok(port, "GET", "/v1/design/build")["parts"]["total"]["cost"] in (0, None)


def test_aids_preview_then_one_undo_step(up):
    port, _ = up
    s = ok(port, "GET", "/v1/design/aids")
    assert s["has_design"] is False and s["options"]["margin_cal"] > 0
    d, _ = starter(port)
    a = ok(port, "POST", "/v1/design/aids/fins", {"target_cal": 2.0})
    ok(port, "POST", "/v1/design/edit", {"commands": a["commands"]})
    assert live(port)["margin_cal"] == pytest.approx(2.0, abs=0.01)
    ok(port, "POST", "/v1/project/undo", {})
    st, e = req(port, "POST", "/v1/design/aids/fins", {"target_cal": 40})
    assert st == 422 and e["fix"]
    p = ok(port, "POST", "/v1/design/aids/layout", {"motor_key": "generic:generic-j", "options": {"payload_kg": 0.4}})
    out = ok(port, "POST", "/v1/design/aids/apply", {"proposal": p["proposal"]})
    r = live(port)
    assert r["apogee"]["apogee_m"] == pytest.approx(p["summary"]["apogee_m"], rel=1e-6) and r["margin_cal"] == pytest.approx(p["summary"]["margin_cal"], rel=1e-6)
    assert out["design"]["rocket"]["name"] != d["rocket"]["name"]
    ok(port, "POST", "/v1/project/undo", {})
    assert ok(port, "GET", "/v1/design/state")["design"] == d
    assert req(port, "POST", "/v1/design/aids/apply", {"proposal": "gone"})[0] == 404
    st, e = req(port, "POST", "/v1/design/aids/layout", {"motor_key": "generic:none"})
    assert st == 404 and e["message"]


def test_vehicle_for_an_apogee_is_a_job(up):
    port, _ = up
    j = ok(port, "POST", "/v1/design/aids/vehicle", {"target_m": 1500.0, "answers": 1})
    job = wait_job(port, j["job_id"])
    assert job["state"] == "done", job
    x = job["result"]["answers"][0]
    ok(port, "POST", "/v1/design/aids/apply", {"proposal": x["proposal"]})
    assert live(port)["apogee"]["apogee_m"] == pytest.approx(1500.0, rel=0.01)
    j = ok(port, "POST", "/v1/design/aids/vehicle", {"target_m": 50000.0})
    job = wait_job(port, j["job_id"])
    assert job["state"] == "failed" and job["error"]["code"] == "OUT_OF_REACH"
    assert req(port, "POST", "/v1/design/aids/vehicle", {"target_m": 500.0, "options": {"margin_cal": -3}})[0] == 422


def test_drawings_and_every_file_format(up):
    port, _ = up
    starter(port)
    s = ok(port, "GET", "/v1/design/drawings")
    fin = next(x for x in s["drawings"] if x["kind"] == "fin")
    ET.fromstring(ok(port, "POST", "/v1/design/drawings/preview", {"id": fin["id"]})["svg"])
    part = next(p for p in s["parts"] if p["type"] == "nose_cone")
    sizes = {}
    for f, extra in (("obj", {}), ("stl", {}), ("stl_part", {"ids": [part["id"]]}), ("stl_zip", {}), ("svg", {"drawings": [fin["id"]]}), ("dxf", {}), ("pdf", {"paper": "Letter", "parts_list": True}), ("rkt", {}), ("cdx1", {}), ("ork", {})):
        x = ok(port, "POST", "/v1/design/export", {"format": f, **extra})
        data = base64.b64decode(x["base64"]) if "base64" in x else x["text"].encode()
        saved = ok(port, "POST", "/v1/design/export", {"format": f, **extra, "save": True})
        assert "base64" not in saved and "text" not in saved and saved["bytes"] == len(data) > 300 and Path(saved["path"]).read_bytes() == data
        sizes[f] = data
        if f in ("rkt", "cdx1", "ork"):
            assert x["report"] and all(ln["text"] for ln in x["report"])
    assert sizes["pdf"][:5] == b"%PDF-" and len(zipfile.ZipFile(io.BytesIO(sizes["stl_zip"])).namelist()) == 4                 # the starter: nose cone, body tube, motor mount, fins
    st, e = req(port, "POST", "/v1/design/export", {"format": "svg"})
    assert st == 422 and "one drawing" in e["message"]
    assert req(port, "POST", "/v1/design/drawings/preview", {"id": "no such"})[0] == 404


@pytest.mark.parametrize("fmt,name", [("rkt", "back.rkt"), ("cdx1", "back.CDX1")])
def test_a_file_comes_back_as_one_undo_step_and_a_bad_one_changes_nothing(up, fmt, name):
    port, _ = up
    d, _ = starter(port)
    m0 = live(port)
    x = ok(port, "POST", "/v1/design/export", {"format": fmt})
    st, e = req(port, "POST", "/v1/design/import", {"name": name, "base64": base64.b64encode(b"<!DOCTYPE x [<!ENTITY a 'b'>]><x/>").decode()})
    assert st == 422 and e["code"] and ok(port, "GET", "/v1/design/state")["design"] == d
    out = ok(port, "POST", "/v1/design/import", {"name": name, "base64": x["base64"]})
    assert out["has_design"] and out["import"]["warnings"] is not None
    m1 = live(port)
    assert m1["length_m"] == pytest.approx(m0["length_m"], rel=1e-6) and m1["cp_x_m"] == pytest.approx(m0["cp_x_m"], abs=0.01 * m0["length_m"])
    ok(port, "POST", "/v1/project/undo", {})
    assert ok(port, "GET", "/v1/design/state")["design"] == d


def test_the_command_line_writes_the_same_files(tmp_path):
    from rocketstudio.cli import main
    d, _ = designs.case("elliptical-fins")
    src = tmp_path / "d.json"
    src.write_text(json.dumps({"design": {k: v for k, v in d.items()}}), encoding="utf-8")
    for name, extra in (("a.ork", []), ("a.rkt", []), ("a.CDX1", []), ("a.obj", []), ("a.stl", []), ("a.zip", []), ("a.svg", ["--drawing", "nose"]), ("a.dxf", []), ("a.pdf", ["--paper", "Letter"])):
        assert main(["design", "export", str(src), "--out", str(tmp_path / name), *extra]) == 0, name
        assert (tmp_path / name).stat().st_size > 300
    assert main(["design", "import", str(tmp_path / "a.rkt"), "--out", str(tmp_path / "b.json")]) == 0
    assert "rocket" in json.dumps(json.loads((tmp_path / "b.json").read_text(encoding="utf-8")))
    assert main(["design", "export", str(src), "--out", str(tmp_path / "a.xyz")]) != 0
