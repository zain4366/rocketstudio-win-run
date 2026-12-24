"""T24: budgets, margins, iterations, parts list, checklist and log (DES-14, DES-15, DES-16)."""

from __future__ import annotations

import csv
import io

import pytest

from t24_helpers import designs
from rocketstudio.design import build as B
from rocketstudio.design import live, model


@pytest.mark.parametrize("name", ["three-stage-model", "l1-generic-h", "pods", "overrides", "every-part"])
def test_subsystems_and_parts_add_up_to_the_live_mass(name):
    d, ml = designs.case(name)
    want = live.compute(model.clone(d), ml)["mass"]["launch_kg"]
    b = B.mass_budget(d, ml)
    assert b["mass_kg"] == pytest.approx(want, rel=1e-12)
    assert sum(p["mass_kg"] for r in b["rows"] for p in r["parts"]) == pytest.approx(want, rel=1e-12)
    pl = B.parts_list(d, ml)
    assert pl["total"]["mass_kg"] == pytest.approx(want, rel=1e-12)
    ids = {c["id"] for c, _ in model.walk(d["rocket"]) if c["type"] not in ("rocket", "stage", "booster", "pod_set")}
    assert ids <= {r["id"] for r in pl["rows"]}


def test_growth_allotments_and_moving_a_part_to_another_subsystem():
    d, ml = designs.case("l1-generic-h")
    fin = next(c for c, _ in model.walk(d["rocket"]) if c["type"].endswith("_fins"))
    b0 = B.mass_budget(d, ml)
    build = B.check({"part_of": {fin["id"]: "airframe"}, "targets": {"mass_kg": 1.2},
                     "subsystems": [{"id": i, "name": n, "growth": 0.2, "allotted_kg": 0.5 if i == "airframe" else None} for i, n in B.SUBSYSTEMS]})
    b1 = B.mass_budget(d, ml, build)
    r0, r1 = ({r["id"]: r for r in b["rows"]} for b in (b0, b1))
    assert r1["fins"]["mass_kg"] == 0 and r1["airframe"]["mass_kg"] == pytest.approx(r0["airframe"]["mass_kg"] + r0["fins"]["mass_kg"])
    assert b1["predicted_kg"] == pytest.approx(b1["mass_kg"] * 1.2)
    assert r1["airframe"]["margin_kg"] == pytest.approx(0.5 - 1.2 * r1["airframe"]["mass_kg"])
    assert b1["margin_kg"] == pytest.approx(1.2 - b1["predicted_kg"])


def test_impulse_budget_per_burn():
    d, ml = designs.case("three-stage-model")
    x = B.impulse_budget(d, ml, {"targets": {"impulse_Ns": 40.0}})
    assert len(x["rows"]) == 3
    masses = [r["mass_kg"] for r in x["rows"]]
    assert masses == sorted(masses, reverse=True) and masses[0] == pytest.approx(live.compute(model.clone(d), ml)["mass"]["launch_kg"])
    assert sum(r["share"] for r in x["rows"]) == pytest.approx(1.0) and x["margin_Ns"] == pytest.approx(40.0 - x["impulse_Ns"])
    assert all(r["dv_m_s"] > 0 for r in x["rows"])


def test_margins_are_the_live_numbers_against_the_projects_limits():
    d, ml = designs.case("l2-generic-j")
    m = B.margins(d, ml, {"targets": {"apogee_m": 1700.0}})
    r = live.compute(model.clone(d), ml)
    by = {x["id"]: x for x in m["rows"]}
    assert by["stability"]["value"] == r["margin_cal"] and by["apogee"]["value"] == r["apogee"]["apogee_m"] and by["rail_exit"]["value"] == r["apogee"]["rail_exit_speed_m_s"]
    assert by["apogee"]["verdict"] == "pass" and by["apogee"]["grown_m"] < by["apogee"]["value"]
    assert by["drogue_descent"]["value"] > by["main_descent"]["value"] > 0
    assert by["stability"]["margin"] == pytest.approx(min(r["margin_cal"] - 1.0, 3.0 - r["margin_cal"]))


def test_what_was_typed_is_checked_and_only_that_is_kept():
    assert B.check(None) is None and B.check({}) is None and B.check({"log": [], "targets": {}}) is None
    with pytest.raises(B.BuildError):
        B.check({"extra": [{"id": "a", "name": "epoxy", "unit_cost": float("inf")}]})
    with pytest.raises(B.BuildError):
        B.check({"log": [{"id": "a", "date": "yesterday", "text": "x"}]})
    with pytest.raises(B.BuildError):
        B.check({"part_of": {"x": "nowhere"}})
    with pytest.raises(B.BuildError):
        B.merged(None, {"unknown": 1})
    d, _ = designs.case("l1-generic-h")
    cid = d["rocket"]["children"][0]["children"][0]["id"]
    kept = B.merged({"buy": {cid: {"unit_cost": 5.0}, "gone": {"unit_cost": 1.0}}}, {"currency": "EUR"}, d)
    assert kept == {"buy": {cid: {"unit_cost": 5.0}}, "currency": "EUR"}


def test_costs_per_stage_and_the_csv_reads_back():
    d, ml = designs.case("three-stage-model")
    stages = [s["id"] for s in d["rocket"]["children"]]
    ids = [c["id"] for c, _ in model.walk(d["rocket"]) if c["type"].endswith("_fins")]
    build = B.check({"currency": "USD", "buy": {i: {"unit_cost": 2.5, "supplier": "Shop, \"North\""} for i in ids},
                     "extra": [{"id": "e1", "name": "=cmd|' /C calc'!A0", "quantity": 2, "unit_cost": 7.0, "stage": stages[0]}, {"id": "e2", "name": "Epoxy", "unit_cost": 12.0}]})
    pl = B.parts_list(d, ml, build)
    fins = sum(r["quantity"] for r in pl["rows"] if r["id"] in ids)
    assert pl["total"]["cost"] == pytest.approx(2.5 * fins + 14.0 + 12.0)
    assert sum(s["cost"] for s in pl["stages"]) == pytest.approx(pl["total"]["cost"]) and pl["stages"][-1]["name"] == "Whole rocket"
    rows = list(csv.reader(io.StringIO(B.to_csv(pl))))
    assert rows[0][10] == "Cost each (USD)"
    body = rows[1:1 + len(pl["rows"])]
    for a, r in zip(body, pl["rows"]):
        assert float(a[4]) == r["quantity"] and (a[6] == "" if r["mass_kg"] is None else float(a[6]) == r["mass_kg"]) and (a[11] == "" if r["cost"] is None else float(a[11]) == r["cost"])
    assert not any(c.startswith("=") for a in rows for c in a)                    # a spreadsheet must not run a name


def test_checklist_counts_and_keeps_ticks_through_edits():
    d, _ = designs.case("every-part")
    s = B.steps(d)
    assert s["total"] == len(s["rows"]) >= 20 and s["done"] == 0 and len({r["id"] for r in s["rows"]}) == s["total"]
    first = s["rows"][0]["id"]
    b = B.check({"checklist": {"done": [first, "cut:gone"], "own": [{"id": "o1", "text": "Order epoxy", "done": True}], "hidden": [s["rows"][1]["id"]]}})
    t = B.steps(d, b)
    assert t["total"] == s["total"] and t["done"] == 2 and t["hidden"] == 1


def test_an_iteration_is_a_record():
    d, ml = designs.case("l1-generic-h")
    it = B.record(d, ml, None, None, None, "2026-12-24", "first")
    assert B.check({"iterations": [it]})["iterations"][0]["numbers"]["margin_cal"] == live.compute(model.clone(d), ml)["margin_cal"]
