"""T23a MOT-05 (PLAN 8.7): the motor finder: which motors fit, their numbers from the project's own 3-DOF, the filters, orders and the CSV."""

from __future__ import annotations

import copy
import csv
import io

import pytest

pytest.importorskip("rocketpy")

from t23a_helpers import case, library  # noqa: E402
from rocketstudio.flight import case as C  # noqa: E402
from rocketstudio.motors import finder as F  # noqa: E402
from rocketstudio.recovery import limits  # noqa: E402

LIM = limits.resolve(None)


def mount(name="l1-generic-h"):
    c = case(name)
    return c, F.mounts(c["design"], c["ml"])[0]


def test_what_fits_and_what_is_left_out():
    c, m = mount()
    recs, known = library()
    x = F.candidates(list(recs), m, known)
    listed = {q["designation"] for q in x["cards"]}
    want = {r["designation"] for r in recs if r["diameter_m"] <= m["bore_m"] + F.SLACK_M and r["length_m"] <= m["longest_m"] + F.SLACK_M}
    assert listed == want and len(recs) == len(listed) + sum(x["left_out"].values()) and x["left_out"]["diameter"] and x["left_out"]["length"]
    assert len(F.candidates(list(recs), m, known, longest_m=0.12)["cards"]) < len(listed)
    bad = {**recs[0], "total_mass_kg": None}
    assert F.fits(bad, m) == "mass" and F.fits({**recs[0], "propellant_mass_kg": recs[0]["total_mass_kg"]}, m) == "mass"


def test_the_motor_in_the_mount_counts_as_its_size():
    c, m = mount()
    assert m["note"] and m["bore_m"] == 0.038                                      # 36 mm bore, 38 mm motor in it
    empty = F.mounts(c["design"], None)[0]
    assert empty["note"] is None and empty["bore_m"] < 0.0365 and empty["motor"] is None


def test_one_file_of_each_motor_the_certification_one_first():
    recs, known = library()
    from motors import second_file
    user, cert = second_file(recs[3]), recs[3]
    mfr = {**second_file(recs[3], "mfr"), "key": recs[3]["key"] + "c"}
    got, more = F.one_file([user, mfr, cert, recs[4]])
    assert [r["key"] for r in got] == [cert["key"], recs[4]["key"]] and more == 2
    assert F.one_file([user, mfr])[0][0]["key"] == mfr["key"]


def test_a_rows_numbers_are_a_flight_with_that_motor():
    c, m = mount()
    recs, known = library()
    card = next(q for q in F.candidates(list(recs), m, known)["cards"] if q["class"] == "H")
    n = F.fly(c, m, card)
    ml = F.put(c["ml"], m, card, None, c["inputs"].configuration)
    r = C.fly_fast({**C.with_motors(c, ml), "inputs": c["inputs"].model_copy(update={"configuration": None})})
    assert n["error"] is None and n["apogee_agl_m"] == r["apogee_agl_m"] and n["max_mach"] == r["max_mach"]
    assert n["launch_mass_kg"] - card["total_mass_kg"] == pytest.approx(F.fly(c, m, {**card, "total_mass_kg": card["total_mass_kg"] + 0.1})["launch_mass_kg"] - card["total_mass_kg"] - 0.1)
    row = F.row(card, n, LIM, 0.0)
    assert row["delay"]["ideal_s"] == pytest.approx(n["apogee_t_s"] - n["burnout_t_s"]) and row["checks_pass"] == (not [x for x in row["checks"] if x["verdict"] == "warn"])
    assert F.row(card, n, LIM, 2.0)["delay"]["ideal_s"] == pytest.approx(row["delay"]["ideal_s"] - 2.0) and "points" not in row


def test_a_cluster_flies_one_motor_in_each_tube():
    c, m = mount()
    card = F.candidates(list(library()[0]), m, {})["cards"][0]
    ml = F.put(c["ml"], {**m, "count": 3}, card)
    e = ml["configurations"][0]["stages"][0]["mounts"][0]
    assert e["count"] == 3 and e["total_mass_kg"] == pytest.approx(3 * card["total_mass_kg"]) and e["total_impulse_Ns"] == pytest.approx(3 * card["total_impulse_Ns"])
    assert c["ml"]["configurations"][0]["stages"][0]["mounts"][0]["motor"] == "generic:generic-h"      # the project's own is untouched


def test_a_motor_that_is_too_weak_is_a_row_with_its_reason():
    c, m = mount("l3-generic-m")
    weak = min(F.candidates(list(library()[0]), m, {})["cards"], key=lambda q: q["average_thrust_N"])
    n = F.fly(c, m, weak)
    assert n["error"]["code"] == "NEVER_LEAVES_RAIL" and "too weak" in n["error"]["message"]
    row = F.row(weak, n, LIM)
    assert row["error"] and "apogee_agl_m" not in row and F.order([row, {**row, "error": None, "apogee_agl_m": 5.0}], "apogee_agl_m", False)[-1]["error"]


def test_a_motor_that_only_creeps_to_the_end_of_the_rail_is_too_weak():
    c, m = mount("l3-generic-m")
    cards = {q["designation"]: q for q in F.candidates(list(library()[0]), m, {})["cards"]}
    assert "only just reaches the end of the rail" in F.fly(c, m, cards["TX29-125R"])["error"]["message"]      # 0.1 m/s at most, thrust-to-weight 0.6
    assert F.fly(c, m, cards["TX38-150R"])["error"] is None                                                    # 4.6 m/s: a poor flight, but one


def test_a_curve_that_cannot_be_flown_says_so_in_words():
    c, m = mount()
    card = next(q for q in F.candidates(list(library()[0]), m, library()[1])["cards"] if q["designation"] == "TX38-150N")
    e = F.fly(c, m, {**card, "points": [[-0.01, 0.0], *card["points"][1:]]})["error"]
    assert e == {"code": "NOT_FLOWN", "message": "its file cannot be flown: thrust curve must start at t >= 0 (t = 0 is ignition)"}


def test_a_rocket_that_never_stops_climbing_says_so_in_words(monkeypatch):
    """One ThrustCurve.org file does this to the smallest example: no apogee within the 3-DOF's 600 s."""
    c, m = mount()
    card = next(q for q in F.candidates(list(library()[0]), m, library()[1])["cards"] if q["designation"] == "TX38-150N")

    def climbs(*_, **__):
        raise RuntimeError("no apogee before t_max = 600.0 s")
    monkeypatch.setattr(C, "fly_fast", climbs)
    assert F.fly(c, m, card)["error"] == {"code": "NOT_FLOWN", "message": "its file cannot be flown: the rocket is still climbing after 10 minutes"}


def test_a_motor_that_still_burns_at_the_highest_point():
    """ThrustCurve.org has such motors: a long weak tail. The 3-DOF ends at apogee and has no burnout then."""
    c, m = mount()
    card = next(q for q in F.candidates(list(library()[0]), m, library()[1])["cards"] if q["designation"] == "TX38-150N")
    tail = {**card, "points": [*card["points"][:-1], [card["points"][-1][0], 2.0], [60.0, 2.0], [60.1, 0.0]]}
    n = F.fly(c, m, tail)
    assert n["error"] is None and n["burnout_t_s"] == pytest.approx(60.1) and 0 < n["apogee_t_s"] < 60.0
    d = F.row(tail, n, LIM)["delay"]
    assert d["ideal_s"] < 0 and "before the motor has burnt out" in d["warning"]


def test_filters():
    m = mount()[1]
    cards = F.candidates(list(library()[0]), m, library()[1])["cards"]
    pick = lambda **f: [q for q in cards if F.matches(q, f)]  # noqa: E731
    assert {q["class"] for q in pick(class_min="G", class_max="H")} == {"G", "H"}
    assert all(q["certified"] is True for q in pick(certified=True)) and 0 < len(pick(certified=True)) < len(cards)
    org = "Tripoli Rocketry Association, Inc."
    assert {q["cert_org"] for q in pick(cert_org=org)} == {org}
    assert {q["availability"] for q in pick(availability=["regular", "occasional"])} == {"regular", "occasional"}
    assert all(not q["adapter"] for q in pick(same_diameter=True)) and {q["manufacturer"] for q in pick(manufacturer=["Lakeside Test Motors"])} == {"Lakeside Test Motors"}
    assert pick(text="tx38-110") and len(pick(text="tx38-110")) == 3 and len(pick()) == len(cards)
    ch = F.choices(cards)
    assert ch["all"] == len(cards) and sum(ch["class"].values()) == len(cards) and list(ch["class"]) == sorted(ch["class"])


def test_order_puts_rows_without_the_number_last():
    rows = [{"designation": n, "manufacturer": "M", "key": n, "delay_s": d} for n, d in (("b", 6.0), ("a", None), ("c", 10.0), ("d", 6.0))]
    assert [r["key"] for r in F.order(rows, "delay_s")] == ["c", "b", "d", "a"] and [r["key"] for r in F.order(rows, "delay_s", False)] == ["b", "d", "c", "a"]
    assert [r["key"] for r in F.order(rows, "name")] == ["a", "b", "c", "d"]
    with pytest.raises(F.FinderError):
        F.order(rows, "price")


def test_the_csv_holds_the_rows_and_no_formula():
    c, m = mount()
    card = F.candidates(list(library()[0]), m, library()[1])["cards"][7]
    row = F.row({**card, "designation": "=1+1"}, F.fly(c, m, card), LIM)
    out = list(csv.DictReader(io.StringIO(F.to_csv([row]))))
    assert out[0]["designation"] == "'=1+1" and float(out[0]["apogee_agl_m"]) == row["apogee_agl_m"] and float(out[0]["ideal_delay_s"]) == row["delay"]["ideal_s"]


def test_a_design_without_a_mount_has_none():
    d = copy.deepcopy(case("l1-generic-h")["design"])
    from rocketstudio.design.model import walk
    for x, _ in walk(d["rocket"]):
        x.pop("motor_mount", None)
    assert F.mounts(d, None) == []
