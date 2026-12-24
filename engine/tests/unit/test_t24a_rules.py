"""T24a (CERT-08): the Challenge's design rules, limits of the user's own, the egg preset, the flight sheet."""

import copy

import pytest

import t24a_helpers as H
from rocketstudio.cert import CertError, arc
from rocketstudio.design import edit, model

RULES = arc.load()
GOOD = {"design": True, "quick": False, "tubes": [(0.067, 0.32), (0.0416, 0.42)], "stages": 1, "parachutes": 1, "payload_kg": [0.059, 0.059], "length_m": 0.94, "mass_kg": 0.6, "motors_Ns": [55.0], "impulse_Ns": 55.0, "guidance_m": 2.0}


def verdicts(m: dict, own: dict | None = None) -> dict:
    return {r["id"]: (r["verdict"], r["why"]) for r in arc.evaluate({**GOOD, **m}, H.limits(**(own or {})), RULES)}


def test_a_good_rocket_passes_and_five_points_stay_for_a_person():
    v = verdicts({})
    assert sorted(x for x, _ in v.values()) == ["hand"] * 5 + ["pass"] * 10


@pytest.mark.parametrize("change, rule, why", [
    ({"mass_kg": 0.6501}, "liftoff_mass", "too heavy"), ({"length_m": 0.6499}, "overall_length", "too short"), ({"tubes": [(0.0659, 0.32), (0.04, 0.4)]}, "large_tube", "widest"), ({"tubes": [(0.07, 0.299), (0.04, 0.4)]}, "large_tube", "widest"),
    ({"tubes": [(0.067, 0.7)]}, "second_tube", "only one"), ({"tubes": [(0.067, 0.32), (0.0581, 0.4)]}, "second_tube", "alike"), ({"tubes": []}, "large_tube", "no body tube"), ({"stages": 2}, "one_stage", "more than one"),
    ({"motors_Ns": [81.0], "impulse_Ns": 81.0}, "motor_class", "too much"), ({"motors_Ns": [50.0, 50.0], "impulse_Ns": 100.0}, "total_impulse", "too much"), ({"parachutes": 0}, "parachute", "no parachute"),
    ({"payload_kg": []}, "eggs", "add the eggs"), ({"payload_kg": [0.059, 0.07]}, "eggs", "not enough"), ({"guidance_m": 1.82}, "guidance", "too short")])
def test_each_rule_flags_its_failing_design(change, rule, why):
    v, text = verdicts(change)[rule]
    assert v == "fail" and why in text


def test_what_is_not_known_is_never_a_pass():
    v = verdicts({"motors_Ns": [], "impulse_Ns": None})
    assert [v[k][0] for k in ("liftoff_mass", "motor_class", "total_impulse")] == ["na"] * 3
    assert verdicts({"motors_Ns": [], "mass_kg": 0.7})["liftoff_mass"][0] == "fail"                 # too heavy already without its motor
    assert {x[0] for k, x in verdicts({"design": False}).items()} == {"na", "hand"}
    assert verdicts({"quick": True})["large_tube"][0] == "na"


def test_a_limit_of_the_user_is_used_and_marked():
    rows = {r["id"]: r for r in arc.evaluate({**GOOD}, H.limits(liftoff_mass={"max_kg": 0.5}), RULES)}
    x = rows["liftoff_mass"]["limits"][0]
    assert rows["liftoff_mass"]["verdict"] == "fail" and x["edited"] and x["value"] == 0.5 and x["file_value"] == 0.65 and not rows["overall_length"]["limits"][0]["edited"]


def test_merge_keeps_only_what_differs():
    s = arc.merge(None, {"limit": {"rule": "duration", "field": "max_s", "value": 41}})
    assert s == {"limits": {"duration": {"max_s": 41.0}}}
    assert arc.merge(s, {"limit": {"rule": "duration", "field": "max_s", "value": 40.0}}) is None and arc.merge(s, {"limit": {"rule": "duration", "field": "max_s", "value": None}}) is None
    s = arc.merge(s, {"year": 2028})
    assert s["year"] == 2028 and arc.merge(s, {"reset": True}) is None and arc.merge(s, {"year": 2027}) == {"limits": {"duration": {"max_s": 41.0}}}


@pytest.mark.parametrize("patch, code", [
    ({}, "BAD_PATCH"), ({"limit": {"rule": "duration", "field": "max_s", "value": "41"}}, "BAD_LIMIT"), ({"limit": {"rule": "duration", "field": "max_s", "value": float("inf")}}, "BAD_LIMIT"), ({"limit": {"rule": "duration", "field": "min_s", "value": 41}}, "BAD_LIMIT"),
    ({"limit": {"rule": "eggs", "field": "count", "value": 1.5}}, "BAD_LIMIT"), ({"limit": {"rule": "eggs", "field": "count", "value": True}}, "BAD_LIMIT"), ({"limit": {"rule": "tethered", "field": "x", "value": 1}}, "UNKNOWN_LIMIT"), ({"limit": 5}, "UNKNOWN_LIMIT"),
    ({"year": "2028"}, "BAD_YEAR"), ({"year": 1900}, "BAD_YEAR"), ({"event": "test"}, "BAD_EVENT"), ({"finals_goal_ft": 700}, "BAD_GOAL"), ({"add_flight": {"altitude": 3}}, "BAD_FLIGHT"), ({"add_flight": {"times_s": [1]}}, "BAD_TIME"),
    ({"add_flight": {"reading_ft": -1}}, "BAD_READING"), ({"add_flight": {"date": "tomorrow"}}, "BAD_DATE"), ({"flight": {"id": "none"}}, "UNKNOWN_FLIGHT"), ({"remove_flight": "none"}, "UNKNOWN_FLIGHT")])
def test_bad_changes_are_refused_and_change_nothing(patch, code):
    stored = {"event": "finals", "finals_goal_ft": 790.0}
    was = copy.deepcopy(stored)
    with pytest.raises(CertError) as e:
        arc.merge(stored, patch)
    assert e.value.code == code and stored == was


def test_the_sheet_scores_every_flight_with_its_own_goal():
    s = None
    for r, t in ((812, 36.5), (795, 38.6), (842, 36.0)):
        s = arc.merge(s, {"add_flight": {"date": "2027-02-06", "kind": "qualification", "reading_ft": r, "times_s": [t, t]}})
    with pytest.raises(CertError) as e:
        arc.merge(s, {"add_flight": {"kind": "qualification"}})
    assert e.value.code == "TOO_MANY"
    for goal, r in ((775, 778), (825, 820)):
        s = arc.merge(s, {"add_flight": {"kind": "finals", "reading_ft": r, "times_s": [38, 38], "goal_ft": goal}})
    sheet = arc._sheet(s, H.limits())
    assert [x["points"] for x in sheet["rows"]] == [14.0, 5.0, 46.0, 3.0, 5.0] and sheet["qualification"]["sum"] == 19.0 and sheet["finals"]["sum"] == 8.0
    s = arc.merge(s, {"flight": {"id": s["flights"][0]["id"], "eggs_ok": False}})
    assert arc._sheet(s, H.limits())["qualification"]["sum"] == 51.0 and s["flights"][0]["reading_ft"] == 812


def test_two_eggs_fit_side_by_side_in_the_widest_tube():
    d, L = H.rocket(eggs=False), H.limits()
    cmds = arc.egg_commands(d, None, None, RULES, L)
    new, _ = edit.apply_all(d, cmds)
    eggs = [(c, p) for c, p in model.walk(new["rocket"]) if c.get("kind") == "payload"]
    assert len(eggs) == 2 and {p["name"] for _, p in eggs} == {"Egg tube"} and [c["mass_kg"] for c, _ in eggs] == [0.059] * 2
    at = sorted(c["position"]["offset"] for c, _ in eggs)
    assert at[1] - at[0] >= eggs[0][0]["packed_length_m"] - 1e-12                       # they do not overlap
    with pytest.raises(CertError) as e:
        arc.egg_commands(new, None, None, RULES, L)
    assert e.value.code == "EGGS_ABOARD"


def test_one_egg_is_added_when_one_is_on_board():
    d, L = H.rocket(eggs=False), H.limits()
    one, _ = edit.apply(d, arc.egg_commands(d, None, None, RULES, L)[0])
    assert len(arc.egg_commands(one, None, None, RULES, L)) == 1


@pytest.mark.parametrize("place, mass, code", [("nowhere", None, "NO_PLACE"), (None, 0.08, "BAD_MASS"), (None, "0.059", "BAD_MASS")])
def test_eggs_that_do_not_fit_the_rules_are_refused(place, mass, code):
    with pytest.raises(CertError) as e:
        arc.egg_commands(H.rocket(eggs=False), place, mass, RULES, H.limits())
    assert e.value.code == code


def test_no_tube_wide_enough():
    with pytest.raises(CertError) as e:
        arc.egg_commands(H.rocket(eggs=False, large_radius_m=0.021), None, None, RULES, H.limits())
    assert e.value.code == "NO_PLACE" and arc.egg_places(None, RULES) == []


def test_an_egg_mass_inside_limits_of_the_users_own():
    cmds = arc.egg_commands(H.rocket(eggs=False), None, None, RULES, H.limits(eggs={"min_kg": 0.065, "max_kg": 0.071}))
    assert cmds[0]["fields"]["mass_kg"] == pytest.approx(0.068)
