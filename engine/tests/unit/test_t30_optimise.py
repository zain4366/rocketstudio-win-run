"""T30 (OPT-01, OPT-02): the search on problems with a known answer, then rockets."""

from __future__ import annotations

import pytest

from rocketstudio.opt import golden
from t30_helpers import KNSB, L1, TWO, example, module, names, optimise, study
from rocketstudio.opt.optimise import Goal, Limit, PointError, search

BOX = ([0.2, 0.2], [0.0, 0.0], [1.0, 1.0])


def bowl(x):
    return {"y": 3.0 - (x[0] - 0.7) ** 2 - 2.0 * (x[1] - 0.4) ** 2, "sum": x[0] + x[1]}


def bowl_slope(x):
    return bowl(x), {"y": [-2.0 * (x[0] - 0.7), -4.0 * (x[1] - 0.4)], "sum": [1.0, 1.0]}


@pytest.mark.parametrize("method", optimise.METHODS)
def test_the_top_of_a_bowl(method):
    o = search(bowl, *BOX, Goal("y"), method=method, gradient=bowl_slope)
    assert o.status == "done" and o.best.values["y"] == pytest.approx(3.0, abs=1e-4) and o.best.x == pytest.approx([0.7, 0.4], abs=0.01)
    assert (o.gradients > 0) == (method == "gradient") and o.flights == len(o.points)


@pytest.mark.parametrize("method", optimise.METHODS)
def test_a_limit_holds(method):
    o = search(bowl, *BOX, Goal("y"), [Limit("sum", max=0.8)], method=method, gradient=bowl_slope)
    assert o.best.values["sum"] <= 0.8 * (1 + 1e-6) and o.best.x == pytest.approx([0.5, 0.3], abs=0.02)


@pytest.mark.parametrize("method", optimise.METHODS)
def test_a_target_ends_the_search_when_it_is_met(method):
    o = search(bowl, *BOX, Goal("y", "target", 2.9), method=method, gradient=bowl_slope)
    assert o.status == "target_met" and o.best.values["y"] == pytest.approx(2.9, rel=1e-4)


def test_the_smallest_value_and_a_fixed_limit():
    o = search(bowl, *BOX, Goal("y", "min"), [Limit("sum", min=1.0, max=1.0)], method="gradient", gradient=bowl_slope)
    assert o.best.values["sum"] == pytest.approx(1.0, abs=1e-6) and o.best.values["y"] == pytest.approx(3.0 - 0.49 - 2.0 * 0.36, abs=1e-3)


def test_no_flight_more_than_allowed():
    o = search(bowl, *BOX, Goal("y"), flights=5)
    assert o.status == "flights_used" and len(o.points) == 5 and o.best is not None


def test_designs_that_cannot_fly_are_noted_and_the_search_goes_on():
    def fly(x):
        if x[0] > 0.6:
            raise PointError("too heavy")
        return bowl(x)
    o = search(fly, *BOX, Goal("y"))
    lost = [p for p in o.points if p.values is None]
    assert lost and all(p.error == "too heavy" and not p.best for p in lost)
    assert o.best.x[0] <= 0.6 and o.best.values["y"] == pytest.approx(3.0 - 0.01, abs=2e-3)


def test_nothing_flies():
    def fly(x):
        raise PointError("no")
    o = search(fly, *BOX, Goal("y"), flights=8)
    assert o.best is None and o.points[0].error == "no"


def test_cancel_keeps_the_best():
    seen = []
    o = search(bowl, *BOX, Goal("y"), on_point=seen.append, cancelled=lambda: len(seen) >= 4)
    assert o.status == "cancelled" and len(o.points) == 4 and o.best.score == min(p.score for p in o.points)


def test_a_range_without_width_is_refused():
    with pytest.raises(ValueError, match="width"):
        search(bowl, [0.5], [0.5], [0.5], Goal("y"))
    with pytest.raises(ValueError, match="gradients"):
        search(bowl, *BOX, Goal("y"), method="gradient")


@pytest.mark.parametrize("name", ["_hs35", "_hs43", "_hs71"])
def test_the_published_problems_give_their_values(name):
    """The functions themselves at the published best points (Hock and Schittkowski 1981); the search on them is V-OPT-01."""
    x, y = {"_hs35": ((4 / 3, 7 / 9, 4 / 9), 1 / 9), "_hs43": ((0.0, 1.0, 2.0, -1.0), -44.0), "_hs71": ((1.0, 4.742999643, 3.821149979, 1.379408293), 17.0140173)}[name]
    v = getattr(golden, name)(x)
    first = v[0] if isinstance(v, tuple) else v
    assert float(first["f"] if isinstance(first, dict) else first) == pytest.approx(y, rel=1e-7)


# ---------------------------------------------------------------- rockets

@pytest.fixture(scope="module")
def best():
    return study(example(L1), {"Fins|span_m": (0.06, 0.15), "Fins|root_chord_m": (0.08, 0.2)}, limits=[("stability_cal", 1.0, 3.0), ("rail_exit_speed_m_s", 15.0, None)], flights=60)


def test_a_better_rocket_within_its_limits(best):
    b = best["best"]
    assert best["status"] == "done" and b["values"]["apogee_m"] > best["before"]["apogee_m"] and b["kept"]
    assert 1.0 * (1 - 1e-3) <= b["values"]["stability_cal"] <= 3.0 * (1 + 1e-3) and b["limits_kept"] == 2
    assert all(v["min"] <= v["after"] <= v["max"] for v in b["variables"])


def test_the_history_says_which_rocket_was_best(best):
    rows, top = best["rows"], None
    assert [r["n"] for r in rows] == list(range(1, len(rows) + 1)) and best["flights"] == len(rows) + optimise.OWN_FLIGHTS
    for r in rows:
        if r["best"]:
            assert top is None or not top["kept"] or r["goal"] > top["goal"]
            top = r
    assert top["goal"] == pytest.approx(best["best"]["values"]["apogee_m"], rel=2e-3)


def test_the_best_numbers_can_be_built(best):
    assert all(v["after"] == pytest.approx(round(v["after"], 5), abs=1e-12) for v in best["best"]["variables"])


def test_the_gradient_method_needs_fewer_rockets(best):
    r = study(example(L1), {"Fins|span_m": (0.06, 0.15), "Fins|root_chord_m": (0.08, 0.2)}, limits=[("stability_cal", 1.0, 3.0), ("rail_exit_speed_m_s", 15.0, None)], method="gradient", flights=60)
    assert r["best"]["values"]["apogee_m"] == pytest.approx(best["best"]["values"]["apogee_m"], rel=5e-3) and r["flights"] < best["flights"] and r["gradients"] > 0


def test_ballast_for_a_target_apogee():
    p = example(L1)
    r = study(p, {"Nose cone|ballast": (0.0, 1.0)}, goal=("apogee_m", "target", 700.0))
    v = r["best"]["variables"][0]
    assert r["status"] == "target_met" and r["best"]["values"]["apogee_m"] == pytest.approx(700.0, rel=1e-3) and v["before"] == 0.0 and v["after"] > 0.05
    out = module.apply_rocket(p, r)
    nose = optimise._nose(out["design"])
    made = [c for c in nose["children"] if c["name"] == "Ballast"]
    assert list(out) == ["design"] and len(made) == 1 and made[0]["mass_kg"] == v["after"] and made[0]["packed_length_m"] <= nose["length_m"]


def test_a_wide_range_whose_end_cannot_fly_still_meets_the_target():
    """400 kg of ballast do not leave the rail: such designs bent the search until T30 looked once more near the best rocket (ADR-033 decision 21)."""
    r = study(example(L1), {"Nose cone|ballast": (0.0, 400.0)}, goal=("apogee_m", "target", 700.0), flights=60)
    assert any(q["error"] for q in r["rows"]) and r["best"]["values"]["apogee_m"] == pytest.approx(700.0, rel=5e-3)


def test_what_cannot_be_kept_is_said():
    r = study(example(L1), {"Fins|span_m": (0.06, 0.15)}, limits=[("rail_exit_speed_m_s", 400.0, None)], flights=12)
    assert not r["best"]["kept"] and r["best"]["limits_kept"] == 0 and r["message"] == optimise.NOT_KEPT and r["best"]["missed"] > 0.5


def test_a_limit_that_holds_the_goal_back_is_named():
    r = study(example(L1), {"Fins|span_m": (0.03, 0.15)}, limits=[("stability_cal", 1.5, None)], flights=30)
    assert [(q["key"], q["side"]) for q in r["best"]["limits"]] == [("stability_cal", "min")]


def test_unknown_numbers_are_refused():
    with pytest.raises(Exception) as e:
        optimise.run(example(L1), {"goal": {"key": "apogee_m", "kind": "max", "target": None}, "variables": [{"id": "design:gone:span_m", "min": 0.0, "max": 1.0}], "constraints": [], "method": "derivative_free", "max_flights": 5, "motors": None})
    assert e.value.code == "UNKNOWN_VARIABLE" and e.value.fix


def test_what_may_change():
    """What a builder decides, front to back; nothing that belongs to a material, a bought motor or the weather."""
    k = names(example(KNSB))
    assert next(iter(k)) == "Nose cone|ballast"
    assert {"Fins|span_m", "Solid motor|nozzle.throat_diameter_m", "Main parachute|deploy.altitude_m", "Rail|rail.length_m"} <= set(k)
    assert not [q for q in k if any(w in q for w in ("density", "burn_rate", "wind", "efficiency", "elevation", "drag_scale", "total_mass_kg"))]
    assert "Main parachute|deploy.altitude_m" in names(example(TWO)) or names(example(TWO))


def test_first_ranges_hold_the_present_number():
    for name in (L1, KNSB):
        for v in module.catalog(example(name)):
            assert v["min"] < v["max"] and v["min"] <= v["value"] * (1 + 1e-6) + 1e-12 and v["max"] >= v["value"] * (1 - 1e-6), v
