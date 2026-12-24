"""T13 sidecar routes /v1/design/* (UI_SPEC 5.9, 5.21; ADR-011 decision 8): schema-checked bodies, edits with live
numbers and scene diffs (newest request wins), a drag as one undo step, refusals with reasons, the .ork import with
motors resolved against the motor library into motor configurations whose mounts name the rocket's components, a
library motor put into a mount, materials, presets, fin import; the CLI's design import and mass."""

from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

import pytest

from t6_helpers import req, start, stop
from t7_helpers import DownEngines
from test_design_ork_presets import XML, ork_bytes

ROOT = Path(__file__).resolve().parents[3]

GEN_XML = XML.replace("<manufacturer>Estes</manufacturer><digest>abc</digest>\n                <designation>C6</designation>",
                      "<manufacturer>Generic</manufacturer><digest>abc</digest>\n                <designation>GEN-H</designation>")


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, eng = start(tmp_path, engines=DownEngines())
    req(httpd.server_port, "POST", "/v1/project/new", {"name": "t13"})
    yield httpd.server_port, sc, tmp_path
    stop(httpd)


def test_state_without_rocket_says_what_to_do(up):
    port, _, _ = up
    st, s = req(port, "GET", "/v1/design/state")
    assert st == 200 and s["has_design"] is False and s["fix"]
    assert all(not b["enabled"] and b["reason"] for b in s["palette"])
    st, e = req(port, "POST", "/v1/design/live", {})
    assert st == 409 and e["code"] == "NO_ROCKET" and e["fix"]


def test_bodies_are_schema_checked(up):
    port, _, _ = up
    req(port, "POST", "/v1/design/new", {"kind": "starter"})
    for path, body in (("/v1/design/new", {"kind": "rocket-ship"}), ("/v1/design/edit", {"command": {"op": "set"}, "extra": 1}),
                       ("/v1/design/live", {"seq": -1}), ("/v1/design/fin_import", {"format": "dxf", "text": "x"})):
        st, e = req(port, "POST", path, body)
        assert st == 422 and e["code"] == "BAD_REQUEST" and e["field"], (path, e)


def test_edit_live_scene_and_drag_undo(up):
    port, _, _ = up
    st, s = req(port, "POST", "/v1/design/new", {"kind": "starter"})
    mount = s["mounts"][0]["id"]
    st, s = req(port, "POST", "/v1/design/motor", {"mount_id": mount, "key": "generic:generic-h"})
    assert st == 200 and s["mounts"][0]["motor"]["designation"] == "GEN-H"
    fins = next(c["id"] for c in s["design"]["rocket"]["children"][0]["children"][1]["children"] if c["type"] == "trapezoid_fins")
    st, full = req(port, "POST", "/v1/design/scene", {})
    assert st == 200 and full["mode"] == "full" and full["components"] == 5 and any(i["kind"] == "motor" for i in full["side"])
    undo0 = req(port, "GET", "/v1/project/status")[1]["undo"]
    for j in range(35):
        st, r = req(port, "POST", "/v1/design/edit", {"command": {"op": "set", "ids": [fins], "path": "span_m", "value": 0.09 + 0.001 * j},
                                                      "coalesce": "drag-x", "live": True, "seq": j, "scene": "diff", "design": False})
        assert st == 200 and r["live"]["seq"] == j and "design" not in r
        assert [i["id"] for i in r["scene"]["side"]] == [fins]                 # only the dragged fin set changed
    assert r["undo"] == undo0 + 1 and r["live"]["apogee"]["apogee_m"] > 0 and r["live"]["margin_cal"] > 0
    st, lv = req(port, "POST", "/v1/design/live", {"seq": 1000, "nocache": True})
    assert lv["margin_cal"] == r["live"]["margin_cal"] and lv["apogee"]["apogee_m"] == r["live"]["apogee"]["apogee_m"]
    st, old = req(port, "POST", "/v1/design/live", {"seq": 3})
    assert old.get("superseded") is True or old.get("cached") is True          # an older request never shows newer numbers as its own
    req(port, "POST", "/v1/project/undo")
    st, s2 = req(port, "GET", "/v1/design/state")
    f2 = next(c for c in s2["design"]["rocket"]["children"][0]["children"][1]["children"] if c["type"] == "trapezoid_fins")
    assert f2["span_m"] == 0.095


def test_refusal_keeps_the_design_and_says_why(up):
    port, _, _ = up
    req(port, "POST", "/v1/design/new", {"kind": "starter"})
    rev = req(port, "GET", "/v1/project/status")[1]["revision"]
    st, e = req(port, "POST", "/v1/design/edit", {"command": {"op": "add", "type": "parachute"}})
    assert st == 422 and e["code"] == "NO_PARENT" and e["why"] and e["fix"]
    assert req(port, "GET", "/v1/project/status")[1]["revision"] == rev


def test_palette_copy_materials_presets(up):
    port, _, _ = up
    st, s = req(port, "POST", "/v1/design/new", {"kind": "empty"})
    pal = {b["key"]: b for b in s["palette"]}
    assert pal["parachute"]["reason"] == "add a body tube first" and pal["nose_cone"]["enabled"]
    st, s = req(port, "POST", "/v1/design/new", {"kind": "starter"})
    tube = s["design"]["rocket"]["children"][0]["children"][1]["id"]
    st, p = req(port, "POST", "/v1/design/palette", {"selected": tube})
    assert {b["key"] for b in p["buttons"] if b["enabled"]} >= {"parachute", "trapezoid_fins", "inner_tube"}
    st, c = req(port, "POST", "/v1/design/copy", {"ids": [tube]})
    assert c["items"][0]["type"] == "body_tube"
    st, m = req(port, "POST", "/v1/design/materials", {"text": "birch"})
    assert st == 200 and m["materials"] and all(x["source"] for x in m["materials"])
    st, pr = req(port, "POST", "/v1/design/presets", {"type": "body_tube"})
    assert st == 200 and pr["count"] > 0


def test_UX_RD8_fin_import_csv_and_svg(up):
    port, _, _ = up
    st, r = req(port, "POST", "/v1/design/fin_import", {"format": "csv", "text": "x_mm,y_mm\n0,0\n40,60\n90,60\n100,0\n", "unit": "mm"})
    assert st == 200 and r["points"] == [[0.0, 0.0], [0.04, 0.06], [0.09, 0.06], [0.1, 0.0]] and abs(r["root_chord_m"] - 0.1) < 1e-15
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M 0 60 L 40 0 H 90 L 100 60 Z"/></svg>'
    st, r2 = req(port, "POST", "/v1/design/fin_import", {"format": "svg", "text": svg, "unit": "mm"})
    assert st == 200 and r2["points"] == r["points"]
    st, e = req(port, "POST", "/v1/design/fin_import", {"format": "svg", "text": '<svg><path d="M0 0 C 1 1 2 2 3 3 Z"/></svg>'})
    assert st == 422 and e["code"] == "SVG_CURVE" and e["fix"]


def test_DES_13_ork_import_resolves_motors_and_links_mounts(up):
    port, _, _ = up
    data = base64.b64encode(ork_bytes(GEN_XML)).decode()
    st, s = req(port, "POST", "/v1/design/import", {"name": "ours.ork", "base64": data})
    assert st == 200 and s["has_design"], s
    assert s["import"]["configurations"] == 1 and "Estes B6" in " ".join(s["import"]["unresolved_motors"])
    mount = s["mounts"][0]
    assert mount["motor"] and mount["motor"]["designation"] == "GEN-H"
    st, ml = req(port, "GET", "/v1/project/module/motor_library")
    m = ml["inputs"]["configurations"][0]["stages"][0]["mounts"][0]
    assert m["name"] == mount["id"]
    st, stt = req(port, "GET", "/v1/project/status")
    req(port, "POST", "/v1/project/undo")
    st, s2 = req(port, "GET", "/v1/design/state")
    assert s2["has_design"] is False and req(port, "GET", "/v1/project/module/motor_library")[1]["inputs"] is None   # one undo step


def test_CLI_design_import_and_mass(tmp_path):
    ork = tmp_path / "ours.ork"
    ork.write_bytes(ork_bytes(GEN_XML))
    proj = tmp_path / "p.rocketstudio"
    env = {"PYTHONPATH": str(ROOT / "engine"), "ROCKETSTUDIO_USER_DATA": str(tmp_path / "user"), "PATH": ""}
    a = subprocess.run([sys.executable, "-m", "rocketstudio", "design", "import", str(ork), "--project", str(proj), "--json"],
                       capture_output=True, text=True, env=env)
    assert a.returncode == 0, a.stderr
    out = json.loads(a.stdout)
    assert out["configurations"] == 1 and out["resolved_motors"]
    b = subprocess.run([sys.executable, "-m", "rocketstudio", "design", "mass", str(proj), "--json"], capture_output=True, text=True, env=env)
    assert b.returncode == 0, b.stderr
    mass = json.loads(b.stdout)
    from rocketstudio.design.cli import mass_report
    ref = mass_report(proj)
    assert mass["launch"]["mass_kg"] == ref["launch"]["mass_kg"] > mass["structure"]["mass_kg"]
