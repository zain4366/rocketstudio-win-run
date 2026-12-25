"""T23a sidecar routes (UX-ML4, UX-F9, UX-FC1, UX-LB1..3, UX-GN1): every change is one undo step, a request that cannot be met says why and changes
nothing, and nothing asks the network."""

from __future__ import annotations

import base64
import copy
import csv
import io
import json

import pytest

pytest.importorskip("rocketpy")

from t23a_helpers import PNG, ROOT, job, ok, open_example, refused  # noqa: E402
from t6_helpers import stop  # noqa: E402


@pytest.fixture()
def up(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    import socket
    real, asked = socket.socket.connect, []

    def connect(self, address):
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
            asked.append(address)
            raise OSError("T23a must not ask the network")
        return real(self, address)
    monkeypatch.setattr(socket.socket, "connect", connect)
    httpd, sc = open_example(tmp_path, "l1-generic-h")
    yield httpd.server_port, sc
    stop(httpd)
    assert asked == []


@pytest.fixture(scope="module")
def flown(tmp_path_factory):
    tmp, mp = tmp_path_factory.mktemp("t23a"), pytest.MonkeyPatch()
    mp.setenv("ROCKETSTUDIO_USER_DATA", str(tmp / "user"))
    httpd, sc = open_example(tmp, "l1-generic-h")
    j = job(httpd.server_port, "/v1/flight/solve")
    assert j["state"] == "done", j.get("error")
    yield httpd.server_port, sc
    stop(httpd)
    mp.undo()


def undo(port, n=1):
    for _ in range(n):
        ok(port, "POST", "/v1/project/undo", {})


# ---------------------------------------------------------------- the motor finder

def test_the_finder_flies_what_the_filters_ask_for(up):
    port, sc = up
    few = {"filters": {"class_min": "H", "class_max": "H", "certified": True}}
    a = ok(port, "POST", "/v1/flier/finder", few)
    assert a["rows"] == [] and a["to_fly"] == a["wanted"] > 2 and a["fitting"] > a["wanted"] and a["library"] == 78
    j = job(port, "/v1/flier/finder/run", few)
    assert j["state"] == "done" and j["result"]["flown"] == a["wanted"]
    b = ok(port, "POST", "/v1/flier/finder", few)
    assert b["to_fly"] == 0 and len(b["rows"]) == b["matches"] == a["wanted"] and {r["class"] for r in b["rows"]} == {"H"}
    alt = [r["apogee_agl_m"] for r in b["rows"]]
    assert alt == sorted(alt, reverse=True)
    assert job(port, "/v1/flier/finder/run", few)["result"]["flown"] == 0                                # nothing is flown twice
    part = ok(port, "POST", "/v1/flier/finder", {**few, "sort": "delay_s", "descending": False, "offset": 1, "limit": 2})
    assert len(part["rows"]) == 2 and part["matches"] == b["matches"]
    assert len(list(csv.reader(io.StringIO(ok(port, "POST", "/v1/flier/finder/csv", few)["text"])))) == b["matches"] + 1
    # a changed rocket is another list; the same rocket again is the old one
    sc.session.set_inputs("flight", {"drag_calibration": {"factor": 1.2}})
    assert ok(port, "POST", "/v1/flier/finder", few)["to_fly"] == a["wanted"]
    undo(port)
    assert ok(port, "POST", "/v1/flier/finder", few)["to_fly"] == 0


def test_a_changed_safety_limit_shows_without_a_flight(up):
    port, sc = up
    f = {"filters": {"class_min": "H", "class_max": "H"}}
    job(port, "/v1/flier/finder/run", f)
    only = {"filters": {**f["filters"], "checks_pass": True}}
    sc.session.set_safety({"stability": {"min_cal": 0.1, "max_cal": 50.0}, "altitude_ceiling": {"max_m": 10.0, "enabled": True}})
    assert ok(port, "POST", "/v1/flier/finder", only)["matches"] == 0
    sc.session.set_safety({"altitude_ceiling": {"max_m": 9000.0}, "max_mach": {"warn_above": 5.0}})
    r = ok(port, "POST", "/v1/flier/finder", only)
    assert r["to_fly"] == 0 and r["matches"] > 0 and all(x["checks_pass"] for x in r["rows"])


def test_use_a_motor_is_one_undo_step(up):
    port, sc = up
    f = {"filters": {"class_min": "H", "class_max": "H"}}
    job(port, "/v1/flier/finder/run", f)
    q = ok(port, "POST", "/v1/flier/finder", f)
    row = next(r for r in q["rows"] if r["delay_s"] is not None)
    before = copy.deepcopy(sc.session.inputs_of("motor_library"))
    u = ok(port, "POST", "/v1/flier/finder/use", {"key": row["key"], "mount": q["mount"]})["used"]
    assert u["designation"] == row["designation"] and u["ejection_delay"] == row["delay_s"]
    m = sc.session.inputs_of("motor_library")
    e = m["configurations"][0]["stages"][0]["mounts"]
    assert len(e) == 1 and e[0]["motor"] == row["key"] and set(m["motors"]) == {row["key"]} and e[0]["name"] == q["mount"]
    assert job(port, "/v1/flight/solve")["state"] == "done"
    got = sc.session.result_values("flight")["summary"]["apogee_agl_m"]
    assert got == pytest.approx(row["apogee_agl_m"], rel=0.05)
    again = ok(port, "POST", "/v1/flier/finder", f)
    assert again["to_fly"] == 0 and {r["key"] for r in again["rows"]} == {r["key"] for r in q["rows"]}    # the motor in the mount is not part of what a row depends on
    undo(port)
    assert sc.session.inputs_of("motor_library") == before


def test_the_finder_says_why_not(up):
    port, sc = up
    assert refused(port, "POST", "/v1/flier/finder/run", {"filters": {"text": "no such motor"}})["code"] == "NOTHING_FITS"
    assert refused(port, "POST", "/v1/flier/finder", {"sort": "price"})["code"] == "BAD_ORDER"
    assert refused(port, "POST", "/v1/flier/finder", {"filters": {"colour": "red"}})["message"]
    assert refused(port, "POST", "/v1/flier/finder/csv", {})["code"] == "NO_ROWS"
    big = next(r["key"] for r in __import__("t23a_helpers").library()[0] if r["diameter_m"] > 0.09)
    m = ok(port, "POST", "/v1/flier/finder", {})["mount"]
    assert refused(port, "POST", "/v1/flier/finder/use", {"key": big, "mount": m})["code"] == "DOES_NOT_FIT"
    assert refused(port, "POST", "/v1/flier/finder/use", {"key": big, "mount": "gone"})["code"] == "NO_MOUNT"
    assert refused(port, "POST", "/v1/flier/finder/use", {"key": "tc:none", "mount": m})["code"] == "NO_MOTOR"
    sc.session.set_inputs("flight", {"plugins": [{"name": "x.py", "sha256": "0" * 64}]})
    for path in ("/v1/flier/finder/run", "/v1/flier/field-day/check"):
        assert refused(port, "POST", path, {})["code"] == "PLUGINS_NOT_HERE"
    ok(port, "POST", "/v1/project/new", {"name": "empty"})
    assert refused(port, "POST", "/v1/flier/finder", {})["code"] in ("NO_ROCKET", "NO_MOUNT")
    assert refused(port, "GET", "/v1/flier/nothing")["code"] == "NOT_FOUND" and refused(port, "GET", "/v1/flier/finder")["code"] == "METHOD"


def test_a_cancelled_run_keeps_what_was_flown(up, monkeypatch):
    port, sc = up
    from rocketstudio.api import t23a
    real, calls = t23a.OPS["finder"], []

    def slow(args, progress=None):
        calls.append(len(args["motors"]))
        if len(calls) == 3:
            for j in ok(port, "GET", "/v1/jobs")["jobs"]:
                if j["state"] == "running":
                    ok(port, "DELETE", f"/v1/jobs/{j['id']}")
        return real(args, progress)
    monkeypatch.setitem(t23a.OPS, "finder", slow)
    j = job(port, "/v1/flier/finder/run", {})
    q = ok(port, "POST", "/v1/flier/finder", {})
    assert j["state"] == "cancelled", j.get("error")
    assert len(calls) == 3 and 0 < q["matches"] <= sum(calls) and q["to_fly"] == q["wanted"] - q["matches"]


# ---------------------------------------------------------------- the ejection delay

def test_the_delay_of_the_solved_flight(flown):
    port, sc = flown
    d = ok(port, "GET", "/v1/flier/delay")
    sm = sc.session.result_values("flight")["summary"]
    assert d["available"] and d["status"] == "solved" and d["ideal_s"] == pytest.approx(sm["apogee_t_s"] - sm["burnout_t_s"]) and d["designation"] == "GEN-H"
    if d["delay_s"] is None:                                                                  # the example's motor is plugged
        assert refused(port, "POST", "/v1/flier/delay/use", {})["code"] == "NO_DELAY"
    card = {f["id"]: f for f in __import__("rocketstudio.reports", fromlist=["build"]).build("flight_card", sc, {})["card_fields"]}["ejection_delay"]
    assert card["status"] == "ok" and card["label"] == "Recommended ejection delay" and "ideal" in str(card.get("text") or card)


def test_the_delay_can_be_set_and_undone(up):
    port, sc = up
    q = ok(port, "POST", "/v1/flier/finder", {"filters": {"text": "TX38-150N"}})
    assert not ok(port, "GET", "/v1/flier/delay")["available"]                                 # not flown yet
    key = next(r["key"] for r in __import__("t23a_helpers").library()[0] if r["designation"] == "TX38-150N")
    ok(port, "POST", "/v1/flier/finder/use", {"key": key, "mount": q["mount"]})
    job(port, "/v1/flight/solve")
    d = ok(port, "GET", "/v1/flier/delay")
    now = sc.session.inputs_of("motor_library")["configurations"][0]["stages"][0]["mounts"][0]["ejection_delay"]
    assert d["sold"]["seconds"] and d["in_use"] is (now == d["delay_s"])
    assert ok(port, "POST", "/v1/flier/delay/use", {}) == {"delay_s": d["delay_s"]}
    assert ok(port, "GET", "/v1/flier/delay")["in_use"]


# ---------------------------------------------------------------- the logbook

LOG = ROOT / "validation" / "flight_ext" / "logs" / "raven-ndrt.csv"


def import_log(port) -> str:
    raw = LOG.read_bytes()
    up_ = ok(port, "POST", "/v1/flight/logs/upload", {"name": "flight.csv", "base64": base64.b64encode(raw).decode()})
    r = ok(port, "POST", "/v1/flight/logs/import", {"upload_id": up_["upload_id"], "names": ["flight.csv"], "title": "The day's log"})
    logs = r.get("logs") or ok(port, "GET", "/v1/flier/logbook")["logs"]
    return logs[-1]["id"]


def test_a_flight_from_entry_to_correction(up):
    port, sc = up
    assert refused(port, "POST", "/v1/flier/logbook/add", {})["code"] == "NO_FLIGHT"
    job(port, "/v1/flight/solve")
    u0 = sc.session.status()["undo"]
    a = ok(port, "POST", "/v1/flier/logbook/add", {"date": "2026-10-03", "notes": "calm"})
    f = a["flights"][0]
    assert f["motor"] == "GEN-H" and f["weather"].startswith("Wind") and f["prediction"]["summary"]["apogee_agl_m"] == sc.session.result_values("flight")["summary"]["apogee_agl_m"]
    assert "trace" not in f["prediction"] and sc.session.status()["undo"] == u0 + 1 and sc.session.status()["modules"]["flight"]["status"] == "solved"
    i = a["id"]
    assert refused(port, "POST", "/v1/flier/logbook/overlay", {"id": i})["code"] == "NOTHING_TO_COMPARE"
    assert refused(port, "POST", "/v1/flier/logbook/calibrate", {"id": i})["code"] == "NO_APOGEE"
    assert refused(port, "POST", "/v1/flier/logbook/edit", {"id": i, "log_id": "none"})["code"] == "UNKNOWN_LOG"
    assert refused(port, "POST", "/v1/flier/logbook/edit", {"id": i, "pilot": "x"})["code"] == "BAD_REQUEST"
    peak = f["prediction"]["summary"]["apogee_agl_m"]
    e = ok(port, "POST", "/v1/flier/logbook/edit", {"id": i, "apogee_m": 0.93 * peak, "outcome": "good"})["flights"][0]
    assert e["measured"]["source"] == "typed" and e["difference_rel"] == pytest.approx(-0.07)
    j = job(port, "/v1/flier/logbook/calibrate", {"id": i})
    assert j["state"] == "done" and j["result"]["factor"] > 1.0
    b = ok(port, "POST", "/v1/flier/logbook/apply", {"id": j["result"]["id"]})
    assert b["applied"]["factor"] == j["result"]["factor"] and b["calibrations"][0]["applied"] and sc.session.status()["modules"]["flight"]["status"] == "stale"
    job(port, "/v1/flight/solve")
    assert sc.session.result_values("flight")["summary"]["apogee_agl_m"] == pytest.approx(0.93 * peak, rel=5e-4)
    # what was predicted for the flown flight stays what it was
    assert ok(port, "GET", "/v1/flier/logbook")["flights"][0]["prediction"]["summary"]["apogee_agl_m"] == peak
    assert ok(port, "POST", "/v1/flier/logbook/clear", {})["applied"] is None and "drag_calibration" not in sc.session.inputs_of("flight")
    assert refused(port, "POST", "/v1/flier/logbook/clear", {})["code"] == "NOT_APPLIED" and refused(port, "POST", "/v1/flier/logbook/apply", {"id": "x"})["code"] == "UNKNOWN_CORRECTION"
    r = ok(port, "POST", "/v1/flier/logbook/remove", {"id": i})
    assert r["flights"] == r["calibrations"] == []
    undo(port)
    assert len(ok(port, "GET", "/v1/flier/logbook")["flights"]) == 1 and refused(port, "POST", "/v1/flier/logbook/remove", {"id": "no"})["code"] == "UNKNOWN_FLIGHT"


def test_a_linked_log_is_compared_lined_up_and_missed(up):
    port, sc = up
    job(port, "/v1/flight/solve")
    log = import_log(port)
    i = ok(port, "POST", "/v1/flier/logbook/add", {"log_id": log})["id"]
    o = ok(port, "POST", "/v1/flier/logbook/overlay", {"id": i})
    assert [c["source"] for c in o["curves"]] == ["run", "log"] and o["measured"]["source"] == "log"
    s = ok(port, "POST", "/v1/flier/logbook/align", {"id": i})
    assert s["id"] == log and next(x for x in sc.session.simulations()["logs"] if x["id"] == log)["offset_s"] == s["offset_s"]
    ok(port, "POST", "/v1/flight/logs/remove", {"id": log})
    f = ok(port, "GET", "/v1/flier/logbook")["flights"][0]
    assert f["measured"]["log_missing"] and not f["comparable"] and "no longer" in refused(port, "POST", "/v1/flier/logbook/overlay", {"id": i})["message"]


def test_photos_come_back_as_they_went_in(up):
    port, sc = up
    i = ok(port, "POST", "/v1/flier/logbook/add", {"prediction": False, "motor": "H100"})["id"]
    p = ok(port, "POST", "/v1/flier/logbook/photo", {"id": i, "name": "pad.png", "base64": PNG})["photo"]
    assert ok(port, "POST", "/v1/flier/logbook/photo/get", {"id": i, "photo": p})["base64"] == PNG
    assert refused(port, "POST", "/v1/flier/logbook/photo", {"id": i, "name": "x.svg", "base64": base64.b64encode(b"<svg/>").decode()})["code"] == "BAD_PHOTO"
    assert ok(port, "POST", "/v1/flier/logbook/photo/remove", {"id": i, "photo": p})["flights"][0]["photos"] == []
    undo(port)
    assert ok(port, "POST", "/v1/flier/logbook/photo/get", {"id": i, "photo": p})["base64"] == PNG
    assert refused(port, "POST", "/v1/flier/logbook/photo/get", {"id": i, "photo": "no"})["code"] == "UNKNOWN_PHOTO"


# ---------------------------------------------------------------- go/no-go

def test_the_field_day_check(up):
    port, sc = up
    g = ok(port, "GET", "/v1/flier/field-day")
    assert g["result"] is None and g["profiles"] == [] and g["settings"]["observed"] is None and g["project_levels"] > 0
    j = job(port, "/v1/flier/field-day/check")
    g = ok(port, "GET", "/v1/flier/field-day")
    assert j["state"] == "done" and g["current"] and g["result"]["verdict"] == j["result"]["verdict"] == "caution" and "landing" in g["result"]["reasons"]
    s = ok(port, "POST", "/v1/flier/field-day", {"observed": {"speed_m_s": 12.0, "from_deg": 200.0}})
    assert not s["current"] and s["result"]                                                   # the old answer stays on the page, marked as not current
    assert job(port, "/v1/flier/field-day/check")["result"]["reasons"] == ["surface_wind"]
    g = ok(port, "POST", "/v1/flier/field-day", {"limits": {"surface_no_go_m_s": 14.0, "surface_caution_m_s": 13.0}})
    assert g["current"] and "surface_wind" not in g["result"]["reasons"]                      # another limit is judged again without a flight
    assert sc.session.field_day() == {"observed": {"speed_m_s": 12.0, "from_deg": 200.0}, "limits": {"surface_no_go_m_s": 14.0, "surface_caution_m_s": 13.0}}
    undo(port, 2)
    assert sc.session.field_day() is None
    assert refused(port, "POST", "/v1/flier/field-day", {"weather_id": "gfs_x"})["code"] == "UNKNOWN_PROFILE"
    assert refused(port, "POST", "/v1/flier/field-day", {"limits": {"surface_no_go_m_s": 99}})["code"] == "BAD_LIMIT"
    assert refused(port, "POST", "/v1/flier/field-day/check", {"x": 1})["code"] == "BAD_PARAMS"


def test_a_downloaded_profile_is_flown_and_its_age_counts(up):
    port, sc = up
    import datetime as dt
    from rocketstudio.weather.cache import Cache
    import weather as air                                                                     # tools/t23a/weather.py
    now = air.utc_now()
    ident = Cache(sc.user_dir).store(air.profile(3.0))["id"]
    g = ok(port, "POST", "/v1/flier/field-day", {"weather_id": ident})
    assert [p["id"] for p in g["profiles"]] == [ident] and not g["missing"]
    j = job(port, "/v1/flier/field-day/check")
    assert j["state"] == "done", j.get("error")
    r = ok(port, "GET", "/v1/flier/field-day")["result"]
    assert r["weather"]["source"] == "download" and next(x for x in r["rows"] if x["id"] == "weather_age")["verdict"] == "go"
    late = (now + dt.timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M")
    g = ok(port, "POST", "/v1/flier/field-day", {"launch_utc": late})
    assert g["current"] and next(x for x in g["result"]["rows"] if x["id"] == "weather_age")["verdict"] == "caution"
    assert json.dumps(sc.session.inputs_of("environment")).find("GFS") < 0                    # the project's own weather is untouched
