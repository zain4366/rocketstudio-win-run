"""T24a (STR-14): ejection charge, target pressure, shear pins, vent holes; what the project keeps of them."""

import copy
import math

import pytest

import t24a_helpers as H
from rocketstudio.recovery import charge, shearpins
from rocketstudio.recovery import ejection as X

INCH, PSI = 0.0254, charge.PSI


def bay(d_in, l_in, **more):
    return X.size_bay({"diameter_m": d_in * INCH, "length_m": l_in * INCH, **more})


def test_the_published_examples():
    assert bay(4, 18)["bp_g"] == pytest.approx(15 * 226 * 454 / (22.16 * 12 * 3307), rel=0.01)
    assert round(bay(6, 22, pressure_Pa=10 * PSI)["bp_g"], 1) == 3.2


@pytest.mark.parametrize("d_in, by", [(2.1, "pressure"), (5.4, "pressure"), (5.5, "force"), (11.4, "force")])
def test_the_pressure_to_aim_for(d_in, by):
    t = X.target(d_in * INCH)
    push = t["pressure_Pa"] * charge.area(d_in * INCH) / charge.LBF
    assert t["limited_by"] == by and push <= 350.0 * (1 + 1e-12) and (by == "pressure" or push == pytest.approx(350.0, rel=1e-12))
    assert X.target(d_in * INCH, 5e4) == {"pressure_Pa": 5e4, "limited_by": "own"}


def test_packed_parts_make_the_charge_smaller_and_cannot_fill_the_bay():
    whole = bay(4, 18)
    half = bay(4, 18, taken_m3=whole["volume_m3"] / 2)
    assert half["bp_g"] == pytest.approx(whole["bp_g"] / 2, rel=1e-12) and half["force_N"] == whole["force_N"] and half["free_length_m"] == pytest.approx(9 * INCH)
    with pytest.raises(X.EjectionError) as e:
        bay(4, 18, taken_m3=whole["volume_m3"])
    assert e.value.code == "NO_VOLUME"


def test_the_grams_are_the_recovery_tabs():
    d, length, p = 0.098, 0.4, 1.0e5
    assert X.size_bay({"diameter_m": d, "length_m": length, "pressure_Pa": p})["bp_g"] == charge.size(d, length, p)["bp_g"]


@pytest.mark.parametrize("hold, force, count, verdict", [
    (50, 3000, None, "ok"), (50, 3000, 2, "ok"), (50, 3000, 1, "two_pins_at_least"), (300, 5000, 3, "too_few_pins"), (50, 1200, 9, "too_many_pins"), (900, 1400, None, "no_count_works"), (50, 300, None, "charge_too_small"), (50, 300, 12, "charge_too_small")])
def test_pin_verdicts(hold, force, count, verdict):
    p = X.pins(hold, force, 100.0, 0.7, 1.4, count)
    assert p["verdict"] == verdict and (verdict == "ok") == (p["why"] == "")
    if verdict == "ok":
        n = p["count"]
        assert n >= 2 and n * 0.7 * 100.0 >= 2 * hold and 2 * n * 1.4 * 100.0 <= force


def test_the_pressure_the_pins_need_opens_them():
    r = bay(2.9, 20)
    need = r["pins"]["pressure_needed_Pa"]
    assert r["pins"]["verdict"] == "charge_too_small" and bay(2.9, 20, pressure_Pa=need * (1 + 1e-9))["pins"]["verdict"] == "ok" and bay(2.9, 20, pressure_Pa=need * 0.99)["pins"]["verdict"] == "charge_too_small"


def test_no_pins_and_a_pin_of_the_users_own():
    none, own, open_ = bay(4, 18, pin_id="none")["pins"], bay(4, 18, pin_id="custom", strength_N=50.0)["pins"], bay(4, 18, pin_id="custom")["pins"]
    assert none["verdict"] is None and "friction" in none["why"] and none["count"] is None
    assert own["verdict"] == "ok" and own["pin_N"] == 50.0 and own["source"] == "entered by you" and open_["verdict"] is None and "strength" in open_["why"]


def test_ground_tests_say_more_powder():
    r = bay(4, 18)
    assert r["bp_g"] < r["tests"]["low_g"] < r["tests"]["high_g"] and r["tests"]["high_g"] == pytest.approx(r["bp_g"] * 4.0 / 1.8) and r["label"] == "estimate: confirm with a ground test"


def test_vent_holes_by_both_rules():
    r = {m["id"]: m for m in X.vents(3.9 * INCH, 12 * INCH, 1)["methods"]}
    assert r["manual"]["hole_m"] / INCH == pytest.approx(3.9 ** 2 * 12 * 0.0016, rel=1e-12)
    volume = math.pi / 4 * 3.9 ** 2 * 12
    assert r["area"]["total_area_m2"] / INCH ** 2 == pytest.approx(volume / 100 * math.pi / 4 * 0.25 ** 2, rel=1e-12)
    four = {m["id"]: m for m in X.vents(3.9 * INCH, 12 * INCH, 4)["methods"]}
    assert all(four[k]["hole_m"] == pytest.approx(r[k]["hole_m"] / 2) for k in r)


@pytest.mark.parametrize("hole_in, inch", [(0.13, "9/64"), (0.125, "1/8"), (0.01, "1/32"), (1.01, "1 1/64"), (0.5, "1/2")])
def test_the_drill_is_the_next_one_up(hole_in, inch):
    d = X.drill_of(hole_in * INCH)
    assert d["inch"] == inch and d["mm"] / 1000 >= hole_in * INCH - 1e-12


def test_the_bays_are_the_rockets_own():
    b = X.bays_of(H.rocket())
    assert [x["name"] for x in b] == ["Motor tube"] and b[0]["diameter_m"] == pytest.approx(2 * (0.0208 - 0.0008)) and b[0]["devices"] == ["Parachute"] and b[0]["hold_N"] is None and X.bays_of(None) == []
    v = X.vent_bays_of(H.rocket())
    assert v[0]["altimeter"] and v[0]["name"] == "Egg tube"


def test_a_bay_the_motor_opens_starts_without_pins():
    from rocketstudio.design import edit, model
    d = H.rocket()
    chute = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "parachute")
    d, _ = edit.apply(d, {"op": "set", "id": chute["id"], "path": "deploy", "value": {"event": "ejection", "altitude_m": 0.0, "delay_s": 0.0}})
    row = X.state(d, None, None, None)["bays"][0]
    assert row["fired_by"] == ["motor"] and row["pins"]["pin_id"] == "none"


def test_only_what_was_entered_is_kept():
    s = X.merge(None, {"bay": "t1", "values": {"pressure_Pa": 9e4, "count": 3}})
    assert s == {"bays": {"t1": {"pressure_Pa": 9e4, "count": 3}}}
    assert X.merge(s, {"bay": "t1", "values": {"count": None}}) == {"bays": {"t1": {"pressure_Pa": 9e4}}} and X.merge(s, {"bay": "t1", "values": None}) is None
    s = X.merge(None, {"add": {"diameter_m": 0.1, "length_m": 0.4}})
    assert s["own"][0]["name"] == "Bay 1" and X.merge(s, {"remove": "own-1"}) is None


@pytest.mark.parametrize("patch, code", [
    ({}, "BAD_PATCH"), ({"bay": "t", "values": 3}, "BAD_PATCH"), ({"bay": "t", "values": {"pressure_Pa": "9"}}, "BAD_VALUE"), ({"bay": "t", "values": {"pressure_Pa": float("nan")}}, "BAD_VALUE"), ({"bay": "t", "values": {"count": 2.0}}, "BAD_VALUE"),
    ({"bay": "t", "values": {"pin_id": "steel"}}, "UNKNOWN_PIN"), ({"bay": "t", "values": {"grams": 1}}, "UNKNOWN_FIELD"), ({"add": {"length_m": 0.3}}, "BAD_VALUE"), ({"remove": "own-9"}, "UNKNOWN_BAY"), ({"vents": {"ports": 9}}, "BAD_VALUE"), ({"vents": {"holes": 3}}, "UNKNOWN_FIELD")])
def test_bad_entries_are_refused(patch, code):
    stored = {"bays": {"t": {"count": 2}}}
    was = copy.deepcopy(stored)
    with pytest.raises(X.EjectionError) as e:
        X.merge(stored, patch)
    assert e.value.code == code and stored == was


def test_at_most_six_bays_of_the_users_own():
    s = None
    for _ in range(X.OWN_MAX):
        s = X.merge(s, {"add": {"diameter_m": 0.1, "length_m": 0.4}})
    with pytest.raises(X.EjectionError) as e:
        X.merge(s, {"add": {"diameter_m": 0.1, "length_m": 0.4}})
    assert e.value.code == "TOO_MANY" and len({x["id"] for x in s["own"]}) == X.OWN_MAX


def test_use_writes_recoverys_own_inputs_and_is_not_repeated():
    d = H.rocket()
    key = X.bays_of(d)[0]["key"]
    stored = X.merge(None, {"bay": key, "values": X.with_length(None, key, {"taken_m3": 2e-4, "pressure_Pa": 3e5, "pin_id": "custom", "strength_N": 40.0}, 0.42)})
    row = X.state(d, None, None, stored)["bays"][0]
    new = X.use({"joints": {"other": {"x": 1}}, "configuration": "c1"}, row)
    j = new["joints"][key]
    assert j["charge"] == {"pressure_Pa": 3e5, "kind": "bp"} and j["pins"]["strength_N"] == 40.0 and j["bay_length_m"] == row["free_length_m"] and new["joints"]["other"] == {"x": 1} and new["configuration"] == "c1"
    again = X.state(d, new, None, stored)["bays"][0]                       # the shorter bay in Recovery is not shortened once more
    assert again["bp_g"] == row["bp_g"] and X.use(new, again) == new
    with pytest.raises(X.EjectionError):
        X.use({}, {**row, "source": "own"})


def test_shear_pin_factors_are_strs_own():
    p = bay(5, 20)["pins"]
    lo, hi = shearpins.env_factors()
    assert p["shear_all_N"] == pytest.approx(p["count"] * hi * p["pin_N"] * shearpins.SEP_FACTOR)
