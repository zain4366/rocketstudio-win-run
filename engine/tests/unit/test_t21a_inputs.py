"""T21a, SOL-14: the propellant list of a motor and the propellant of a segment (UX-SM7)."""

from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError
from t21a_helpers import one, solve, solved, two

from rocketstudio.solid import motor as SM
from rocketstudio.solid.module import MORE_PROPELLANTS_MAX, SolidInputs


def dump(m):
    return SolidInputs.model_validate(m).model_dump(mode="json")


def test_a_motor_of_one_propellant_writes_nothing_new():
    d = dump(one())
    assert "more_propellants" not in d and not any("propellant_key" in s for s in d["segments"])
    assert "more_propellants" not in dump(dict(one(), more_propellants=[]))


def test_the_choice_of_each_segment_is_kept():
    d = dump(two())
    assert [p["key"] for p in d["more_propellants"]] == ["p2"]
    assert [s.get("propellant_key") for s in d["segments"]] == [None, "p2", None]
    assert dump(d) == d


@pytest.mark.parametrize("change, text", [
    (lambda m: m["segments"][1].update(propellant_key="nobody"), "segment 2 names the propellant 'nobody'"),
    (lambda m: m["more_propellants"].append(copy.deepcopy(m["more_propellants"][0])), "the same key"),
    (lambda m: m["more_propellants"][0].update(key="a b"), "key"),
    (lambda m: m.update(more_propellants=[dict(copy.deepcopy(m["more_propellants"][0]), key=f"p{i + 2}") for i in range(MORE_PROPELLANTS_MAX + 1)]), "at most 8"),
])
def test_what_cannot_be_solved_is_refused_by_name(change, text):
    m = two()
    change(m)
    with pytest.raises(ValidationError) as e:
        SolidInputs.model_validate(m)
    assert text in str(e.value)


def groups(m):
    d = SolidInputs.model_validate(m).model_dump(mode="python")
    props, of = SM.propellant_groups(d)
    return [p.get("name") for p in props], list(of)


def test_equal_propellants_count_as_one():
    m = one()
    m["more_propellants"] = [dict(copy.deepcopy(m["propellant"]), key="b", name="Second batch")]
    m["segments"][2]["propellant_key"] = "b"
    assert groups(m) == (["Slow one"], [0, 0, 0])
    a, b = solve(m, {"map_size": 96}).values, solve(one(), {"map_size": 96}).values
    assert a["nominal"] == b["nominal"] and a["by_segment"]["mixed"] is False


def test_a_propellant_that_no_segment_uses_changes_nothing():
    m = two()
    m["segments"][1].pop("propellant_key")
    assert groups(m) == (["Slow one"], [0, 0, 0])
    assert solve(m).values["nominal"] == solved("one")["nominal"]


def test_the_motors_own_propellant_may_be_unused():
    m = two()
    for s in m["segments"]:
        s["propellant_key"] = "p2"
    names, of = groups(m)
    assert names == ["Steep one"] and of == [0, 0, 0]
    v = solve(m).values
    assert v["by_segment"]["propellants"][0]["name"] == "Steep one" and v["by_segment"]["mixed"] is False


def test_sizing_proposes_a_motor_of_one_propellant():
    m = two()
    v = solve({"mode": "sizing", "propellant": m["propellant"], "more_propellants": m["more_propellants"],
               "sizing": {"total_impulse_Ns": 1200.0, "burn_time_s": 2.0, "max_pc_Pa": 6.0e6, "grain_od_m": 0.05}}, {"map_size": 96, "web_steps": 200}).values
    assert "more_propellants" not in v["sizing"]["proposed_inputs"]
