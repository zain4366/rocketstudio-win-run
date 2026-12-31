"""T18 sidecar routes: examples (open as an unsaved project; values and states), recent projects (save -> listed -> reopen
byte-identical), the validation page, tutorials, About licences, and the walkthrough recorder (only when started for it)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from t6_helpers import req, start, stop  # noqa: E402


def _box(tmp_path):
    os.environ["ROCKETSTUDIO_USER_DATA"] = str(tmp_path / "user")
    httpd, sc, _ = start(tmp_path)
    return httpd, sc, httpd.server_port


def test_examples_list_open_and_values(tmp_path):
    httpd, sc, port = _box(tmp_path)
    try:
        st, d = req(port, "GET", "/v1/examples")
        assert st == 200 and len([x for x in d["examples"] if not x["id"].startswith(("hybrid-", "liquid-")) and x["id"] != "three-stage-model"]) == 5   # T20, T23, T27: + theirs
        st, s = req(port, "POST", "/v1/examples/open", {"id": "l1-generic-h"})
        assert st == 200 and s["example"] == "l1-generic-h" and s["path"] is None and s["name"].startswith("L1")
        st, v = req(port, "GET", "/v1/examples/values")
        assert st == 200 and v["values"] == {} and set(v["states"]) >= {"design", "flight", "motor_library"}
        assert all(x != "solved" for x in v["states"].values())
        st, e = req(port, "POST", "/v1/examples/open", {"id": "nope"})
        assert st == 404 and e["code"] == "NO_EXAMPLE"
    finally:
        stop(httpd)


def test_recent_projects_save_list_reopen_identical(tmp_path):
    httpd, sc, port = _box(tmp_path)
    try:
        req(port, "POST", "/v1/examples/open", {"id": "l2-generic-j"})
        f = tmp_path / "mine.rocketstudio"
        st, s = req(port, "POST", "/v1/project/save", {"path": str(f)})
        assert st == 200
        before = f.read_bytes()
        st, r = req(port, "GET", "/v1/recent")
        assert st == 200 and r["recent"][0]["path"] == str(f.resolve()) and r["recent"][0]["exists"]
        req(port, "POST", "/v1/project/new", {"name": "other"})
        st, s = req(port, "POST", "/v1/recent/open", {"path": str(f.resolve())})
        assert st == 200 and s["path"] == str(f.resolve())
        req(port, "POST", "/v1/project/save", {})
        assert f.read_bytes() == before
        st, e = req(port, "POST", "/v1/recent/open", {"path": str(tmp_path / "not-listed.rocketstudio")})
        assert st == 404 and e["code"] == "NOT_RECENT"
    finally:
        stop(httpd)


def test_help_validation_tutorials_licences(tmp_path):
    lic = tmp_path / "licenses"
    (lic / "python" / "x").mkdir(parents=True)
    (lic / "python" / "x" / "LICENSE").write_text("Permission is hereby granted " * 20, encoding="utf-8")
    (lic / "licences_index.json").write_text(json.dumps({"entries": [{"name": "x", "version": "1", "kind": "python", "licence": "MIT",
                                                                       "files": ["python/x/LICENSE"]}]}), encoding="utf-8")
    os.environ["ROCKETSTUDIO_LICENSES_DIR"] = str(lic)
    httpd, sc, port = _box(tmp_path)
    try:
        st, v = req(port, "GET", "/v1/help/validation")
        assert st == 200 and len(v["rows"]) > 100 and "FR-T15-01" in {r["case"] for r in v["rows"]}
        st, t = req(port, "GET", "/v1/help/tutorials")
        assert st == 200 and len([x for x in t["tutorials"] if not x["example"].startswith("liquid-")]) == 8     # T27: + its two; T32: + two hybrids and the three stages
        st, a = req(port, "GET", "/v1/help/licences")
        assert st == 200 and a["entries"][0]["name"] == "x" and "text" not in a["entries"][0] and a["network_exceptions"]
        st, e = req(port, "GET", "/v1/help/licences?name=x")
        assert st == 200 and e["text"].startswith("Permission")
        st, e = req(port, "GET", "/v1/help/licences?name=missing")
        assert st == 404
    finally:
        os.environ.pop("ROCKETSTUDIO_LICENSES_DIR", None)
        stop(httpd)


def test_walkthrough_report_only_when_recording(tmp_path):
    httpd, sc, port = _box(tmp_path)
    try:
        st, e = req(port, "POST", "/v1/walkthrough/report", {"pointer_events": 0})
        assert st == 409 and e["code"] == "NOT_RECORDING"
        target = tmp_path / "walk.json"
        os.environ["ROCKETSTUDIO_WALKTHROUGH"] = str(target)
        st, s = req(port, "GET", "/v1/status")
        assert s["walkthrough"] is True
        st, r = req(port, "POST", "/v1/walkthrough/report", {"pointer_events": 0, "steps_done": ["open_example"], "junk": 1})
        assert st == 200 and json.loads(target.read_text())["steps_done"] == ["open_example"] and "junk" not in json.loads(target.read_text())
    finally:
        os.environ.pop("ROCKETSTUDIO_WALKTHROUGH", None)
        stop(httpd)
