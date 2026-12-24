"""T17 flight card (UX-FC1, CERT-07) and fly-day settings: every required field is filled from the project or flagged by name;
the card's own fields stale nothing; files that never set fly-day settings stay byte-identical; stale propagation names the module."""

from __future__ import annotations

import io

import pytest

from t17_helpers import Box, fins_of, solve_all, starter

REQUIRED = {"flyer", "certification", "date", "rocket", "motor", "motor_class", "total_impulse", "liftoff_mass", "cg", "cp", "stability",
            "apogee", "max_speed", "rail_exit", "recovery", "deployment", "launch_site", "rail", "wind", "safety_checks", "signoff_flyer",
            "signoff_rso"}
MISSING = {"flyer", "certification", "launch_site", "recovery", "deployment", "apogee", "max_speed", "rail_exit"}


def _text(pdf: bytes) -> str:
    from pypdf import PdfReader
    return " ".join(" ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(pdf)).pages).replace(" ", " ").split())


@pytest.fixture()
def box(tmp_path):
    b = Box(tmp_path)
    yield b
    b.stop()


def test_complete_card(box):
    from rocketstudio import reports
    starter(box, "card")
    solve_all(box, solid=False)
    box.sc.session.set_fly_day("card", {"flyer": "T. Flyer", "member_number": "1", "site_name": "Field"})
    box.req("POST", "/v1/cert/select", {"org": "NAR", "level": "L1"})
    r = reports.build("flight_card", box.sc, {})
    f = {x["id"]: x for x in r["card_fields"]}
    assert set(f) >= REQUIRED
    assert [i for i in REQUIRED if f[i]["status"] not in ("ok", "signoff")] == []
    text = _text(r["pdf"])
    assert "Flight card" in text and "T. Flyer" in text
    for i in REQUIRED:
        assert f[i]["label"] in text, i


def test_missing_fields_flagged_by_name(box):
    from rocketstudio import reports
    starter(box, "card missing", chute=False, site=False)
    r = reports.build("flight_card", box.sc, {})
    f = {x["id"]: x for x in r["card_fields"]}
    text = _text(r["pdf"])
    for i in MISSING:
        assert f[i]["status"] == "missing", (i, f[i])
        assert f[i]["label"].lower() in f[i]["flag"].lower() and f[i]["flag"] in text, f[i]
    st, s = box.req("GET", "/v1/flycard/state")
    assert set(s["missing"]) >= {f[i]["label"] for i in MISSING}


def test_card_fields_stale_nothing_and_unset_is_byte_identical(box, tmp_path):
    starter(box, "card bytes")
    solve_all(box, solid=False)
    p = tmp_path / "a.rocketstudio"
    box.req("POST", "/v1/project/save", {"path": str(p)})
    before = p.read_text(encoding="utf-8")
    assert "fly_day" not in before
    st, s = box.req("POST", "/v1/flycard/fields", {"card": {"flyer": "Someone", "site_name": "X"}})
    assert st == 200
    assert [m for m, v in box.sc.session.status()["modules"].items() if v["status"] == "stale"] == []
    assert "fly_day" in box.sc.session.document()
    box.req("POST", "/v1/flycard/fields", {"card": {"flyer": None, "site_name": ""}})
    assert box.sc.session.document() == before


@pytest.mark.parametrize("kind", ["flight", "flight_card"])
def test_stale_named_on_the_report(box, kind):
    from rocketstudio import reports
    starter(box, "stale")
    solve_all(box, solid=False)
    assert reports.build(kind, box.sc, {})["status"]["fresh"]
    f = fins_of(box)
    box.req("POST", "/v1/design/edit", {"command": {"op": "set", "ids": [f["id"]], "path": "span_m", "value": f["span_m"] + 0.01}})
    r = reports.build(kind, box.sc, {})
    ids = [m["id"] for m in r["status"]["stale"]]
    assert r["status"]["fresh"] is False and {"design", "flight"} <= set(ids)
    text = _text(r["pdf"])
    assert "Stale:" in text and "Rocket design" in text and "Flight" in text
    box.sc.session.undo()
    assert reports.build(kind, box.sc, {})["status"]["fresh"]
