"""T24a: the routes of both tabs over HTTP, the documents in the packs, what the search finds (CERT-08, STR-14, UX-CE6, UX-SR5)."""

import json

import pytest

import t24a_helpers as H


@pytest.fixture()
def box(tmp_path):
    b = H.box_with(tmp_path, H.project())
    yield b
    b.stop()


def ok(box, method, path, body=None):
    st, r = box.req(method, path, body)
    assert st == 200, r
    return r


def test_the_whole_rocket_passes_and_the_page_says_what_is_missing(box):
    s = ok(box, "GET", "/v1/arc")
    assert s["count"] == {"pass": 10, "fail": 0, "na": 0, "hand": 5}
    assert s["flight"].get("points") is None and s["flight"]["page"] == "flight"
    assert s["spread"]["page"] == "monte-carlo" and s["used"] is False and "check the current rules" in s["guidance"].lower()
    assert H.solve(box, "flight") == "done"
    f = ok(box, "GET", "/v1/arc")["flight"]
    assert f["points"] == pytest.approx(f["altitude_points"] + f["time_points"]) and abs(f["reading_ft"] - f["apogee_m"] / 0.3048) < 3


def test_eggs_are_one_edit_of_the_design(box):
    box.sc.session.set_inputs("design", inputs=H.rocket(eggs=False))
    text, n = box.sc.session.document(), ok(box, "GET", "/v1/project/status")["undo"]
    r = ok(box, "POST", "/v1/arc/eggs", {})
    assert r["added"] == 2 and r["eggs"]["aboard"] == 2 and ok(box, "GET", "/v1/project/status")["undo"] == n + 1
    ok(box, "POST", "/v1/project/undo", {})
    assert box.sc.session.document() == text


@pytest.mark.parametrize("path, body, status", [("/v1/arc/set", {"year": 3000}, 422), ("/v1/arc/eggs", {}, 422), ("/v1/arc/score", {"times_s": ["x", 1]}, 422), ("/v1/charges/set", {"bay": "none"}, 404), ("/v1/charges/use", {}, 404), ("/v1/charges/size", {}, 422),
                                                ("/v1/charges/size", {"bay": {"diameter_m": 0.1}}, 422), ("/v1/charges/size", {"vents": {"diameter_m": 0.1, "length_m": 0.2, "ports": 20}}, 422)])
def test_bad_requests_say_why(box, path, body, status):
    text = box.sc.session.document()
    st, r = box.req("POST", path, body)
    e = r.get("error") or r
    assert st == status and e["message"] and box.sc.session.document() == text


def test_methods_and_unknown_routes(box):
    assert box.req("POST", "/v1/arc", {})[0] == 405 and box.req("GET", "/v1/charges/use")[0] == 405 and box.req("GET", "/v1/arc/nothing")[0] == 404


def test_a_charge_that_fills_its_bay_is_refused_and_not_kept(box):
    b = ok(box, "GET", "/v1/charges")["bays"][0]
    st, r = box.req("POST", "/v1/charges/set", {"bay": b["key"], "values": {"taken_m3": 2 * b["volume_m3"]}})
    assert st == 422 and "whole bay" in json.dumps(r) and ok(box, "GET", "/v1/charges")["bays"][0]["taken_m3"] == 0.0


def test_a_bay_that_shrank_shows_its_problem_and_can_be_cleared(box):
    b = ok(box, "GET", "/v1/charges")["bays"][0]
    ok(box, "POST", "/v1/charges/set", {"bay": b["key"], "values": {"taken_m3": 0.9 * b["volume_m3"]}})
    fly = box.sc.session.fly_day()["charges"]
    fly["bays"][b["key"]]["length_m"] = 0.05
    box.sc.session.set_fly_day("charges", fly)
    r = ok(box, "GET", "/v1/charges")["bays"][0]
    assert r["bp_g"] is None and "whole bay" in r["error"]["message"]
    assert ok(box, "POST", "/v1/charges/set", {"bay": b["key"], "values": None})["bays"][0]["bp_g"] == b["bp_g"]


def test_vents_follow_the_chosen_bay_and_the_users_own(box):
    s = ok(box, "GET", "/v1/charges")["vents"]
    assert s["name"] == "Egg tube" and s["ports"] == 4
    other = next(x["key"] for x in s["bays"] if x["key"] != s["bay"])
    v = ok(box, "POST", "/v1/charges/set", {"vents": {"bay": other, "ports": 3}})["vents"]
    assert v["bay"] == other and v["result"]["ports"] == 3
    v = ok(box, "POST", "/v1/charges/set", {"vents": {"bay": "own", "diameter_m": 0.1, "length_m": 0.2}})["vents"]
    assert v["name"] == "Your own numbers" and v["result"]["diameter_m"] == 0.1
    assert ok(box, "POST", "/v1/charges/set", {"vents": None})["vents"]["bay"] == s["bay"]


def test_the_checks_enter_the_competition_pack_only_when_the_tab_is_used(box):
    doc = lambda: next(d for d in ok(box, "GET", "/v1/packs?pack=competition")["documents"] if d["id"] == "arc_checks")  # noqa: E731
    assert doc()["status"] == "not_needed"
    ok(box, "POST", "/v1/arc/set", {"event": "finals"})
    assert doc()["status"] in ("ready", "stale") and doc()["tab"] == "Rocketry Challenge"


def test_old_choices_of_a_pack_stay(box):
    """A project whose owner had picked the documents of the level 3 package does not get a new one without being asked."""
    box.sc.session.set_fly_day("packs", {"pack": "l3", "docs": {"l3": ["overview", "recovery"]}})
    docs = {d["id"]: d["chosen"] for d in ok(box, "GET", "/v1/packs?pack=l3")["documents"]}
    assert docs["overview"] and docs["recovery"] and not docs["charges"]


@pytest.mark.parametrize("q, tab", [("challenge", "Rocketry Challenge"), ("TARC", "Rocketry Challenge"), ("vent hole", "Charge & vents"), ("black powder", "Charge & vents")])
def test_the_search_leads_there(box, q, tab):
    from urllib.parse import quote
    assert any((e.get("go") or {}).get("tab") == tab for e in ok(box, "GET", f"/v1/search?q={quote(q)}&limit=12")["found"])
