"""T30a over HTTP: the bench page's routes. The test runs in this process (there is no engine program in a unit test); the process of its own, its sockets and every feature by name: tools/t30a."""

from __future__ import annotations

import json
import time

import pytest

from rocketstudio.api import t30a
from rocketstudio.bench.trace import BenchError
from t17_helpers import Box
from t30a_helpers import ROOT, rule

KNSB = ROOT / "examples" / "knsb-dual-deploy.rocketstudio"
APOGEE = {"pad_s": 0.5, "stop_after_s": 0.0, "rules": [rule("apogee", late_s=1.0, early_s=1.0)]}


@pytest.fixture(scope="module")
def box(tmp_path_factory):
    b = Box(tmp_path_factory.mktemp("t30a"))
    yield b
    b.stop()


def ok(b, method, path, body=None):
    st, v = b.req(method, path, body)
    assert st in (200, 202), (path, st, v)
    return v


def refused(b, path, body):
    st, v = b.req("POST", path, body)
    assert 400 <= st < 500, (st, v)
    return v


def setting(b, **kw):
    return ok(b, "POST", "/v1/bench/inputs", {"inputs": kw})


@pytest.fixture(scope="module")
def flown(box):
    ok(box, "POST", "/v1/project/open", {"path": str(KNSB)})
    j = box.job("/v1/project/solve", {"module": "flight"})
    assert j["state"] == "done", j
    setting(box, **APOGEE)
    j = box.job("/v1/bench/run", {})
    assert j["state"] == "done", j
    return box


def test_an_empty_project_says_what_is_missing(box):
    ok(box, "POST", "/v1/project/new", {"name": "empty"})
    s = ok(box, "GET", "/v1/bench/state")
    assert s["why"]["code"] == "NOT_SOLVED" and s["planned"] == [] and s["last"] is None and s["tests"] == [] and s["job"] is None
    assert refused(box, "/v1/bench/run", {})["code"] == "NOT_SOLVED" and refused(box, "/v1/bench/keep", {"name": "x"})["code"] == "NO_TEST"
    assert len(s["preview"]["lines"]) == 3 and s["preview"]["load"]["percent"] > 0                                       # the format can be set before anything has flown
    assert s["credibility"]["badge"] == "ESTIMATE" and len(s["choices"]["columns"]) == 15


def test_settings_are_kept_undone_and_refused_in_words(box):
    ok(box, "POST", "/v1/project/new", {"name": "settings"})
    assert "bench" not in json.loads(ok(box, "GET", "/v1/project/document")["text"])["settings"]                         # nothing in the file until something is set
    s = setting(box, pad_s=3, format="mavlink")
    assert s["inputs"]["pad_s"] == 3 and s["preview"]["lines"][0].startswith("HEARTBEAT: FD ")
    assert json.loads(ok(box, "GET", "/v1/project/document")["text"])["settings"]["bench"]["inputs"]["pad_s"] == 3
    ok(box, "POST", "/v1/project/undo", {})
    assert ok(box, "GET", "/v1/bench/state")["inputs"]["pad_s"] == 5.0
    for bad, field, words in (({"pad_s": -1}, "pad_s", "at least 0"), ({"text": {"prefix": "A B"}}, "text", "without spaces"), ({"serial": {"baud": 5}}, "serial.baud", "at least 300"), ({"colour": 1}, "colour", "")):
        v = refused(box, "/v1/bench/inputs", {"inputs": bad})
        assert v["code"] == "BAD_SETTINGS" and v["field"] == field and words in v["message"], v


def test_a_test_from_start_to_verdict(flown):
    s = ok(flown, "GET", "/v1/bench/state")
    t, e = s["last"], s["last"]["events"][0]
    assert t["state"] == "finished" and t["lines"] == t["lines_of_the_trace"] > 500 and not t["outdated"] and not s["kept"] and "log" not in t
    assert e["event"] == "apogee" and e["verdict"] == "on_time" and 0 < e["off_s"] < 1.0
    full = ok(flown, "GET", "/v1/bench/last")
    assert any("EVENT APOGEE" in x["text"] for x in full["log"]) and full["curve"]
    live = ok(flown, "GET", "/v1/bench/live?since=1")
    assert live["state"] == "finished" and live["next"] == len(live["log"]) + 1


def test_keep_files_and_undo(flown):
    v = ok(flown, "POST", "/v1/bench/keep", {"name": "First light"})
    assert [t["name"] for t in v["tests"]] == ["First light"] and v["kept"] and "port" not in v["tests"][0]
    csv = ok(flown, "POST", "/v1/bench/csv", {})["text"]
    log = ok(flown, "POST", "/v1/bench/log", {})["text"]
    assert "Apogee" in csv and "EVENT APOGEE" in log
    ok(flown, "POST", "/v1/project/undo", {})
    assert ok(flown, "GET", "/v1/bench/state")["tests"] == []


def test_a_port_needs_a_name_and_the_word(flown):
    try:
        setting(flown, **{**APOGEE, "connection": "port"})
        assert refused(flown, "/v1/bench/run", {"port": "", "word": True})["code"] == "BAD_PORT"
        assert refused(flown, "/v1/bench/run", {"port": "socket://10.0.0.1:1", "word": True})["code"] == "BAD_PORT"
        for no in ({"port": "COM250"}, {"port": "COM250", "word": False}):
            assert refused(flown, "/v1/bench/run", no)["code"] == "NOT_CONFIRMED"
        setting(flown, **{**APOGEE, "connection": "port", "serial": {"baud": 9600}})
        assert refused(flown, "/v1/bench/run", {"port": "COM250", "word": True})["code"] == "LINE_FULL"
    finally:
        setting(flown, **APOGEE)
    with pytest.raises(BenchError) as e:                                                                                # and once more in the process that opens the port
        t30a.op_run({"inputs": {"connection": "port"}, "port": "COM250", "document": "", "key": "", "cancel_file": ""}, lambda m: None)
    assert e.value.code == "NOT_CONFIRMED"


def test_a_rule_for_an_event_that_the_flight_has_not(flown):
    assert refused(flown, "/v1/bench/inputs", {"inputs": {"rules": [rule("sustainer")]}})["code"] == "NO_EVENT"


def test_one_test_at_a_time_and_cancel(flown):
    j = ok(flown, "POST", "/v1/bench/run", {})
    assert refused(flown, "/v1/bench/run", {})["code"] == "BUSY" and ok(flown, "GET", "/v1/bench/state")["job"]["job_id"] == j["job_id"]
    end = time.time() + 60
    while time.time() < end and not (ok(flown, "GET", "/v1/bench/live").get("sent") or 0) > 20:
        time.sleep(0.05)
    ok(flown, "DELETE", f"/v1/jobs/{j['job_id']}")
    while time.time() < end and ok(flown, "GET", f"/v1/jobs/{j['job_id']}")["state"] not in ("cancelled", "done", "failed"):
        time.sleep(0.05)
    s = ok(flown, "GET", "/v1/bench/state")
    assert ok(flown, "GET", f"/v1/jobs/{j['job_id']}")["state"] == "cancelled" and s["last"]["state"] == "cancelled" and s["last"]["events"][0]["verdict"] == "not_sent" and s["job"] is None


def test_a_new_flight_makes_the_test_an_older_ones(flown):
    ok(flown, "POST", "/v1/bench/keep", {"name": "Old"})
    ok(flown, "POST", "/v1/flight/environment", {"inputs": {"rail": {"length_m": 3.0, "inclination_deg": 80.0, "heading_deg": 0.0}}})
    s = ok(flown, "GET", "/v1/bench/state")
    assert s["why"]["code"] == "STALE" and s["last"]["outdated"] and s["tests"][0]["outdated"] and refused(flown, "/v1/bench/run", {})["code"] == "STALE"
    j = flown.job("/v1/project/solve", {"module": "flight"})
    assert j["state"] == "done"
    s = ok(flown, "GET", "/v1/bench/state")
    assert s["why"] is None and s["last"]["outdated"] and s["tests"][0]["outdated"]


def test_the_agent_server_has_no_bench():
    text = "\n".join(f.read_text(encoding="utf-8") for f in (ROOT / "engine" / "rocketstudio" / "agent").glob("*.py")) if (ROOT / "engine" / "rocketstudio" / "agent").is_dir() else ""
    assert "/v1/bench" not in text and "bench.run" not in text
