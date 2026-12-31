"""T30 over HTTP: the Optimize page's routes. The studies run in this process (there is no engine program in a unit test); the process of their own and every feature by name are asked by tools/t30/routes.py."""

from __future__ import annotations

import csv
import io
import json
import time

import pytest

from rocketstudio.api import t30
from t17_helpers import Box
from t30_helpers import EXAMPLES, KNSB, L1, optimise


@pytest.fixture(scope="module")
def box(tmp_path_factory):
    b = Box(tmp_path_factory.mktemp("t30"))
    yield b
    b.stop()


def ok(b, method, path, body=None):
    st, v = b.req(method, path, body)
    assert st in (200, 202), (path, st, v)
    return v


def opened(b, name=L1):
    ok(b, "POST", "/v1/project/open", {"path": str(EXAMPLES / f"{name}.rocketstudio")})
    return ok(b, "GET", "/v1/opt/state")


def saved(b) -> dict:
    d = json.loads(ok(b, "GET", "/v1/project/document")["text"])
    return {k: v.get("inputs") for k, v in d["modules"].items()}


def refused(b, path, body):
    st, v = b.req("POST", path, body)
    assert 400 <= st < 500, (st, v)
    return v


def flown(b, **changes):
    s = ok(b, "GET", "/v1/opt/state")
    have = {k: v for k, v in (s["inputs"] or {}).items() if v}
    ok(b, "POST", "/v1/opt/inputs", {"inputs": {**have, "rocket": {**s["rocket"]["suggested"], "max_flights": 8, **changes}}})
    j = b.job("/v1/opt/run", {"what": "rocket"})
    assert j["state"] == "done", j
    return ok(b, "GET", "/v1/opt/state")["rocket"]


def test_an_empty_project_says_what_is_missing(box):
    ok(box, "POST", "/v1/project/new", {"name": "empty"})
    s = ok(box, "GET", "/v1/opt/state")
    assert not s["rocket"]["ready"] and s["rocket"]["why"]["code"] == "NO_ROCKET" and s["engine"]["kinds"] == []
    assert refused(box, "/v1/opt/run", {"what": "rocket"})["code"] == "NO_ROCKET"
    assert refused(box, "/v1/opt/run", {"what": "engine"})["code"] == "NO_ENGINE"
    assert refused(box, "/v1/opt/run", {"what": "dinner"})["code"]


def test_what_the_page_gets(box):
    s = opened(box)
    ids = {v["id"] for v in s["rocket"]["catalog"]}
    assert s["rocket"]["ready"] and {v["id"] for v in s["rocket"]["suggested"]["variables"]} <= ids
    assert {o["id"] for o in s["outputs"]} >= {"apogee_m", "stability_cal"} and all(o["kind"] and o["label"] for o in s["outputs"])
    assert s["credibility"] == {} and s["job"] is None and s["rocket"]["result"] is None


def test_looking_changes_nothing(box):
    opened(box)
    a = saved(box)
    ok(box, "GET", "/v1/opt/state")
    ok(box, "GET", "/v1/opt/live?since=0")
    assert saved(box) == a


def test_run_apply_undo(box):
    opened(box)
    before = saved(box)
    r = flown(box)
    q = r["result"]
    assert r["status"] == "current" and r["same_settings"] and q["flights"] <= 8 and q["drawing"]["before"]["items"]
    assert {k: v for k, v in saved(box).items() if k != "opt"} == {k: v for k, v in before.items() if k != "opt"}                     # a study changes nothing
    live = ok(box, "GET", "/v1/opt/live?since=0")
    assert len(live["rows"]) == len(q["rows"]) and ok(box, "GET", f"/v1/opt/live?since={live['next']}")["rows"] == []
    ready = saved(box)
    assert list(ok(box, "GET", "/v1/opt/state")["credibility"]) == ["opt.rocket"]
    ok(box, "POST", "/v1/opt/apply", {"what": "rocket"})
    s = ok(box, "GET", "/v1/opt/state")["rocket"]
    assert s["status"] == "applied" and saved(box)["design"] != ready["design"]
    now = {v["id"]: v["value"] for v in s["catalog"]}
    assert all(now[v["id"]] == v["after"] for v in q["best"]["variables"])
    assert refused(box, "/v1/opt/apply", {"what": "rocket"})["code"]
    ok(box, "POST", "/v1/project/undo")
    assert saved(box) == ready and ok(box, "GET", "/v1/opt/state")["rocket"]["status"] == "current"


def test_a_changed_project_makes_the_result_outdated(box):
    opened(box)
    r = flown(box)
    d = saved(box)["design"]
    optimise._nose(d)["length_m"] *= 1.02
    ok(box, "POST", "/v1/project/inputs", {"module": "design", "inputs": d})
    s = ok(box, "GET", "/v1/opt/state")["rocket"]
    assert s["status"] == "outdated" and s["result"]["best"] == r["result"]["best"]
    assert refused(box, "/v1/opt/apply", {"what": "rocket"})["code"] == "PROJECT_CHANGED"


def test_bad_settings_name_their_field(box):
    s = opened(box)
    v = s["rocket"]["suggested"]
    row = dict(v["variables"][0])
    for bad, code in (({**v, "variables": [{**row, "min": 1.0, "max": 0.5}]}, "BAD_SETTINGS"), ({**v, "variables": [{**row, "id": "design:gone:span_m"}]}, "UNKNOWN_VARIABLE"), ({**v, "variables": [{**row, "on": False}]}, "NO_VARIABLES")):
        st, r = box.req("POST", "/v1/opt/inputs", {"inputs": {"rocket": bad}})
        if st < 400:
            r = refused(box, "/v1/opt/run", {"what": "rocket"})
        assert r["message"] and (code is None or r["code"] == code), r


def test_cancel_keeps_the_best_rocket(box):
    opened(box, KNSB)
    s = ok(box, "GET", "/v1/opt/state")
    ok(box, "POST", "/v1/opt/inputs", {"inputs": {"rocket": {**s["rocket"]["suggested"], "max_flights": 400}}})
    j = ok(box, "POST", "/v1/opt/run", {"what": "rocket"})
    for _ in range(600):
        if len(ok(box, "GET", "/v1/opt/live?since=0")["rows"]) >= 3:
            break
        time.sleep(0.05)
    assert ok(box, "GET", "/v1/opt/state")["job"] and refused(box, "/v1/opt/run", {"what": "sensitivity"})["code"]                    # one study at a time
    box.req("DELETE", f"/v1/jobs/{j['job_id']}")
    for _ in range(600):
        v = ok(box, "GET", f"/v1/jobs/{j['job_id']}")
        if v["state"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.05)
    r = ok(box, "GET", "/v1/opt/state")["rocket"]["result"]
    assert v["state"] == "cancelled" and r["status"] == "cancelled" and r["best"]["values"]["apogee_m"] >= r["before"]["apogee_m"] * 0.999 and r["message"]


def test_sensitivity_table_and_files(box):
    opened(box)
    flown(box)
    assert box.job("/v1/opt/run", {"what": "sensitivity"})["state"] == "done"
    s = ok(box, "GET", "/v1/opt/state")
    t = s["sensitivity"]
    assert t["status"] == "current" and s["rocket"]["status"] == "current" and len(t["result"]["rows"]) > 60                          # one study does not push the other out
    share = t["shares"]["apogee_m"]
    assert sum(share.values()) == pytest.approx(1.0) and share["structure_mass"] > 0.0 and share["thrust_scale"] > 0.0
    for what, head in (("sensitivity", "Input"), ("rocket", "")):
        f = ok(box, "POST", "/v1/opt/csv", {"what": what})
        rows = list(csv.reader(io.StringIO(f["text"].lstrip("\ufeff"))))
        assert f["filename"].endswith(".csv") and len(rows) > 5 and head in ",".join(rows[0] + rows[1]), rows[:2]
    assert refused(box, "/v1/opt/csv", {"what": "engine"})["code"]


def test_the_report_and_the_calculation_use_the_same_numbers(box):
    r = ok(box, "GET", "/v1/opt/state")["rocket"]["result"]
    v = ok(box, "POST", "/v1/help/calc", {"id": "opt-best", "value": 1.0, "kind": "altitude"})
    assert v["source"] == "the solved result" and v["result"]["value"] == r["best"]["values"]["apogee_m"] and v["note"] and v["references"]
    p = json.dumps(ok(box, "POST", "/v1/reports/preview", {"kind": "full_review"}))
    assert "Optimisation" in p and "The best rocket" in p and "What counts most" in p


def test_a_project_with_many_results_opens(box):
    """A solved project is soon larger than 1 MB; "Open project" sends its whole text."""
    text = json.loads(ok(box, "GET", "/v1/project/document")["text"])
    text["modules"]["design"]["inputs"]["rocket"]["comment"] = "x" * (3 << 20)
    v = ok(box, "POST", "/v1/project/open", {"text": json.dumps(text), "filename": "large.rocketstudio", "discard": True})
    assert v and len(ok(box, "GET", "/v1/project/module/design")["inputs"]["rocket"]["comment"]) == 3 << 20


def test_a_study_ends_with_the_app(box):
    """Nothing of its own is left running when there is no engine program, and stopping twice is no error."""
    assert t30.worker_of(box.sc).proc is None
    t30.stop(box.sc)
    t30.stop(box.sc)
