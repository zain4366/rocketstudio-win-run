"""T23a FLT-23: the logbook: what a flight of record keeps, its photos, the copy of its prediction, the comparison with a log, and what it costs a
project that has none."""

from __future__ import annotations

import base64
import copy
import json

import pytest

from t23a_helpers import PNG, text
from rocketstudio.api.session import ProjectSession
from rocketstudio.core.schema import ProjectSettings
from rocketstudio.flight import logbook as L
from rocketstudio.io import project_file

NOW = "2026-12-24T12:00:00.000Z"
T = [float(i) for i in range(21)]
UP = {"id": "g1", "name": "altimeter", "traces": {"height_m": {"t": T, "v": [380.0 * (1 - ((t - 10) / 10) ** 2) for t in T]}}}


def pred(peak=400.0):
    y = [peak * (1 - ((t - 10) / 10) ** 2) for t in T]
    v = {"summary": {"apogee_agl_m": peak, "apogee_t_s": 10.0}, "engine": "6dof", "configuration": {"id": "default", "name": "Default", "designations": ["H 100"]},
         "series": {"t": T, "vars": {"altitude": y, "speed": [0.0] * 21}}}
    return L.prediction(v, {"site": {"name": "Field"}, "wind": {"levels": []}, "rail": {}, "atmosphere": {}, "more": 1}, "hash", NOW)


def book(**given):
    return L.add(L.empty(), "f1", {"date": "2026-10-03", "motor": "H100", **given}, pred(), NOW)


@pytest.mark.parametrize("bad, code", [({"date": "3 Oct"}, "BAD_DATE"), ({"date": "2026-02-30"}, "BAD_DATE"), ({"notes": "x" * 4001}, "BAD_TEXT"), ({"outcome": "great"}, "BAD_OUTCOME"),
                                       ({"apogee_m": -3}, "BAD_APOGEE"), ({"apogee_m": True}, "BAD_APOGEE"), ({"log_id": ""}, "BAD_LOG")])
def test_what_is_typed_is_checked(bad, code):
    with pytest.raises(L.LogbookError) as e:
        L.fields(bad)
    assert e.value.code == code


def test_add_edit_remove_newest_first():
    b = L.add(L.add(book(), "f2", {"date": "2026-11-01"}, None, NOW), "f3", {"date": "2025-01-01"}, None, NOW)
    assert [f["id"] for f in b["flights"]] == ["f2", "f1", "f3"]
    e = L.edit(b, "f3", {"date": "2026-12-01", "notes": "  windy "})
    assert [f["id"] for f in e["flights"]] == ["f3", "f2", "f1"] and e["flights"][0]["notes"] == "windy" and b["flights"][2]["notes"] == ""
    assert e["flights"][2]["prediction"] == b["flights"][1]["prediction"]
    with pytest.raises(L.LogbookError):
        L.edit(b, "nope", {})
    assert L.stored(L.remove(L.remove(L.remove(b, "f1"), "f2"), "f3")) is None
    full = {"flights": [{"id": str(i)} for i in range(L.FLIGHTS_MAX)], "calibrations": []}
    with pytest.raises(L.LogbookError):
        L.add(full, "x", {}, None, NOW)


def test_the_prediction_is_a_copy_with_only_what_is_needed():
    p = pred()
    assert p["summary"]["apogee_agl_m"] == 400.0 and set(p["environment"]) == {"site", "wind", "rail", "atmosphere"} and p["design_hash"] == "hash" and p["marks"] == []
    assert len(json.dumps(p)) < 20000 and p["trace"]["t"][0] == 0.0


def test_photos_are_pictures_of_a_bounded_size():
    p = L.photo("../on the pad?.png", PNG)
    assert p["type"] == "image/png" and "/" not in p["name"] and "?" not in p["name"]
    for data in (base64.b64encode(b"<svg onload=alert(1)>").decode(), "not base64 !", None, base64.b64encode(b"\xff\xd8\xff" + bytes(L.PHOTO_BYTES)).decode()):
        with pytest.raises(L.LogbookError):
            L.photo("x.jpg", data)
    b = book()
    for i in range(L.PHOTOS_MAX):
        b = L.add_photo(b, "f1", f"p{i}", p)
    with pytest.raises(L.LogbookError):
        L.add_photo(b, "f1", "more", p)
    assert len(L.remove_photo(b, "f1", "p2")["flights"][0]["photos"]) == L.PHOTOS_MAX - 1
    row = L.view(b, [])["flights"][0]
    assert "base64" not in json.dumps(row) and row["photos"][0]["bytes"] == pytest.approx(len(base64.b64decode(PNG)), abs=2)


def test_predicted_and_measured():
    b = L.edit(book(apogee_m=390.0), "f1", {"log_id": "g1"})
    r = L.view(b, [UP])["flights"][0]
    assert r["measured"]["source"] == "log" and r["measured"]["apogee_m"] == 380.0 and r["comparable"]
    assert r["difference_m"] == -20.0 and r["difference_rel"] == pytest.approx(-0.05)
    o = L.overlay(b["flights"][0], [UP])
    assert [c["source"] for c in o["curves"]] == ["run", "log"] and o["reference"] == "prediction" and o["differences"][0]["vars"]["altitude"]["max_abs"] == pytest.approx(20.0)
    assert not L.view(b, [{**UP, "traces": {"temperature": {"t": T, "v": T}}}])["flights"][0]["comparable"]
    gone = L.view(b, [])["flights"][0]
    assert gone["measured"]["source"] == "typed" and gone["measured"]["apogee_m"] == 390.0 and gone["measured"]["log_missing"]
    with pytest.raises(L.LogbookError) as e:
        L.overlay(b["flights"][0], [])
    assert "no longer in the project" in e.value.message
    assert L.view(b, [UP], None, "other")["flights"][0]["rocket_changed"] and not L.view(b, [UP], None, "hash")["flights"][0]["rocket_changed"]


def test_a_correction_belongs_to_its_flight():
    found = {"factor": 1.1, "engine": "6dof", "measured_m": 380.0, "predicted_m": 400.0, "reached_m": 380.0, "motor_spread_m": 5.0, "within_motor_spread": False}
    b = L.add_calibration(book(site="Field"), "c1", "f1", found, NOW)
    b = L.add_calibration(b, "c2", "f1", {**found, "factor": 1.2}, NOW)
    assert [c["id"] for c in b["calibrations"]] == ["c2"] and b["calibrations"][0]["name"] == "H100 at Field" and b["calibrations"][0]["date"] == "2026-10-03"
    act = L.applied_input(b["calibrations"][0])
    assert L.view(b, [], act)["calibrations"][0]["applied"] and not L.view(b, [], {**act, "factor": 1.0})["calibrations"][0]["applied"]
    assert L.remove(b, "f1") == L.empty()


# ---- in the project and its undo steps

def session(name="l1-generic-h") -> ProjectSession:
    s = ProjectSession()
    s.open_text(text(name), "x.rocketstudio")
    return s


def test_a_project_without_a_logbook_is_saved_as_before():
    assert session().document() == project_file.dumps(project_file.loads(text("l1-generic-h")))
    assert "logbook" not in ProjectSettings().model_dump(mode="json") and "field_day" not in ProjectSettings().model_dump(mode="json")


def test_undo_steps_hold_a_photo_once_and_give_it_back():
    s = session()
    before = s.document()
    pic = {"id": "p", **L.photo("a.png", PNG)}
    b = book()
    b["flights"][0]["photos"] = [pic]
    s.set_logbook(b)
    for i in range(5):
        s.set_logbook(L.edit(s.logbook(), "f1", {"notes": f"n{i}"}))
    assert not any(PNG in snap for snap in s._undo) and len(s._photos) == 1
    end = s.document()
    assert PNG in end and PNG not in s.document(photos=False) and '"logbook"' not in s.document(photos=False)
    for _ in range(5):
        s.undo()
    assert s.logbook() == b
    s.undo()
    assert s.document() == before and s.logbook() == L.empty()
    for _ in range(6):
        s.redo()
    assert s.document() == end
    again = ProjectSession()
    again.open_text(end, "y.rocketstudio")
    assert again.logbook() == s.logbook() and again.document() == end


def test_the_logbook_stales_nothing():
    s = session()
    st = copy.deepcopy(s.status()["modules"])
    s.set_logbook(book())
    s.set_field_day({"launch_utc": "2026-12-24T15:00"})
    assert s.status()["modules"] == st and s.status()["undo"] == 2
