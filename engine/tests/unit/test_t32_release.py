"""T32: the release itself: one version everywhere, notes that name the accepted failures, ten examples with stored results (SH-09, QA-01), and the files the app writes (RPT-02: .eng .rse .dxf .svg .obj .stl .pdf .rkt .CDX1
.json .csv; .vtk is test_t28_api's, .kml test_t23_api's, .mp4 and .webm test_t31_video's)."""

from __future__ import annotations

import base64
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).parent))
import verify_T32 as v  # noqa: E402

INDEX = json.loads((ROOT / "examples" / "index.json").read_text(encoding="utf-8"))["examples"]


def test_one_version_and_its_notes():
    ok, said = v.b2()
    assert ok, said


def test_the_version_is_written_nowhere_else():
    """A second place would be forgotten: the engine and the page read shared/constants.json."""
    for f in [*(ROOT / "engine" / "rocketstudio").rglob("*.py"), *(ROOT / "app" / "ui" / "shell" / "js").rglob("*.js")]:
        assert not re.search(r"APP_VERSION\s*[:=]\s*[\"']\d", f.read_text(encoding="utf-8")), f.name


def test_ten_examples_each_with_its_file_and_its_tutorial():
    assert [e["id"] for e in INDEX if e["id"] not in v.EXAMPLES] == [] and len(INDEX) == len(v.EXAMPLES)
    readme = (ROOT / "examples" / "README.md").read_text(encoding="utf-8")
    for e in INDEX:
        assert (ROOT / "examples" / f"{e['id']}.rocketstudio").is_file() and e["tutorial"] and f"`{e['id']}.rocketstudio`" in readme


@pytest.mark.parametrize("eid", v.EXAMPLES)
def test_the_stored_result_of_an_example(eid):
    """Made once, on Windows, by the real engines (QA-01). Whether the app still gives the same is verify_T32 E1."""
    g = json.loads((ROOT / "examples" / "goldens" / f"{eid}.json").read_text(encoding="utf-8"))
    assert g["example"] == eid and g["source"] in ("laptop", "github-windows") and g["tolerance_rel"] == v.GOLDEN_REL
    assert len(g["values"]) >= v.GOLDEN_VALUES_MIN and g["engines"]["numpy"] and not [m for m, s in g.get("sources", {}).items() if s != "cea"]
    assert all(isinstance(x, (int, float)) for x in g["values"].values())


def test_every_file_format_of_a_design(tmp_path):
    from t6_helpers import req, start, stop
    httpd, _sc, _ = start(tmp_path)
    port = httpd.server_port
    try:
        assert req(port, "POST", "/v1/examples/open", {"id": "l1-generic-h"})[0] == 200
        fins = next(d["id"] for d in req(port, "GET", "/v1/design/drawings")[1]["drawings"] if d["kind"] == "fin")
        first = {"obj": b"", "stl": b"", "svg": b"<", "dxf": b"", "pdf": b"%PDF-", "rkt": b"<", "cdx1": b"<", "ork": b"PK"}
        for fmt, begins in first.items():
            st, x = req(port, "POST", "/v1/design/export", {"format": fmt, **({"drawings": [fins]} if fmt == "svg" else {})})
            assert st == 200, (fmt, x)
            data = base64.b64decode(x["base64"]) if "base64" in x else x["text"].encode()
            assert len(data) > 300 and data.lstrip().startswith(begins) and x["filename"].lower().rsplit(".", 1)[1] in (fmt, "zip"), fmt
        st, doc = req(port, "GET", "/v1/project/document")
        assert st == 200 and json.loads(doc["text"])["modules"]["design"]
    finally:
        stop(httpd)


def test_our_motors_say_the_same_in_eng_and_rse():
    from rocketstudio.io import eng, rse
    folder = ROOT / "data" / "motors" / "generic"
    pairs = [(f, f.with_suffix(".rse")) for f in sorted(folder.rglob("*.eng"))]
    assert len(pairs) >= 3
    for a, b in pairs:
        m, n = eng.read(a.read_bytes())[0], rse.read(b.read_bytes())[0]
        impulse = [sum((q[0] - p[0]) * (p[1] + q[1]) / 2 for p, q in zip(x["points"], x["points"][1:])) for x in (m, n)]
        assert impulse[0] == pytest.approx(impulse[1], rel=0.02) and m["propellant_mass_kg"] == pytest.approx(n["propellant_mass_kg"], rel=0.01), a.name
        assert eng.read(eng.write({**m, "points": [p for p in m["points"] if p[0] > 0]}))[0]["points"][-1][1] == 0.0


def test_lock_files_of_earlier_runs_go_when_the_app_starts(tmp_path):
    from rocketstudio.api.session import ProjectSession
    from rocketstudio.core import autosave as A
    d = tmp_path / A.FOLDER
    d.mkdir()
    (d / "20270101-000000-aaaaaaaa.lock").touch()                                        # a run that left no copy
    (d / "20270101-000001-bbbbbbbb.lock").touch()                                        # one that did: its copy is offered, and the lock stays with it
    (d / ("20270101-000001-bbbbbbbb" + A.EXT)).write_bytes(A.pack({"name": "x", "path": None, "saved_utc": "2027-01-01T00:00:01Z"}, "{}"))
    held = open(d / "20270101-000002-cccccccc.lock", "a+b")                              # another window of the app, still open
    assert A._lock(held)
    a = A.Autosave(ProjectSession(), tmp_path)
    a.start()
    try:
        assert sorted(p.name[:15] for p in d.glob("*.lock")) == ["20270101-000001", "20270101-000002"]
        assert [o["id"][:15] for o in a.offers()] == ["20270101-000001"]
    finally:
        a.close()
        held.close()
