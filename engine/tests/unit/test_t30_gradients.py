"""T30 (OPT-05, RQ25): the slopes of the whole flight. The tight comparison (1e-4 and 1e-8 on 60 inputs) is verify_T30's; here a few inputs, the table and its words."""

from __future__ import annotations

import math

import pytest

from rocketstudio.opt import gradients, variables
from rocketstudio.opt.ad import twin
from rocketstudio.opt.ad.dual import value
from t30_helpers import KNSB, L1, chain, example


@pytest.fixture(scope="module")
def table():
    steps = []
    t = gradients.table(example(L1), on_step=lambda f, m: steps.append((f, m)))
    t["steps"] = steps
    return t


def row(t, part, last):
    return next(r for r in t["rows"] if r["part"] == part and r["id"].endswith(last))


def test_the_run_with_derivatives_gives_the_flight_s_own_numbers(table):
    data = chain.complete_inputs(example(L1))
    own = chain.evaluate(chain.PRODUCTION, data)
    for k, v in table["outputs"].items():
        assert v == pytest.approx(own[k], rel=1e-12), k


@pytest.mark.parametrize("part, last, step", [("Fins", "span_m", 1e-4), ("Nose cone", "length_m", 1e-3), ("Main parachute", "diameter_m", 1e-3), ("Rail", "rail.length_m", 1e-3)])
def test_slopes_against_two_flights(table, part, last, step):
    data = chain.complete_inputs(example(L1))
    v = next(v for v in variables.of_project(data, chain.devices(data)) if v.part == part and v.id.endswith(last))
    a, b = (chain.evaluate(chain.PRODUCTION, variables.with_values(data, [v], [v.value + s * step])) for s in (1, -1))
    for k in ("apogee_m", "rail_exit_speed_m_s", "stability_cal"):
        assert row(table, part, last)["derivative"][k] == pytest.approx((a[k] - b[k]) / (2 * step), rel=2e-3, abs=2e-3), k


def test_a_burning_motor_is_differentiated_through_to_the_apogee():
    """The solver chooses its own steps on each side of a difference, so only 1e-2 is asked here; verify_T30 G1 and G4 ask for more."""
    p = example(KNSB)
    p.modules["solid"].inputs["propellant"] = {**p.modules["solid"].inputs["propellant"], "burn_rate": {"library_id": None, "ranges": [{"p_min_Pa": 0.0, "p_max_Pa": 5e7, "a_m_s_Pa_n": 1.0068854087119397e-4, "n": 0.319}], "source": "one range of Nakka's KNSB law, for this comparison"}}          # one range: a law in ranges jumps where they meet
    data = chain.complete_inputs(p)
    v = next(v for v in variables.of_project(data, chain.devices(data)) if v.id.endswith("nozzle.throat_diameter_m"))
    w = twin.world()
    r = chain.evaluate(chain.Twin(w), variables.with_values(data, [v], w.kit.seeds([v.value])))
    h = 1e-3 * v.value
    a, b = (chain.evaluate(chain.PRODUCTION, variables.with_values(data, [v], [v.value + s * h])) for s in (1, -1))
    for k in ("apogee_m", "total_impulse_Ns", "max_pressure_Pa"):
        assert r[k].d[0] == pytest.approx((a[k] - b[k]) / (2 * h), rel=1e-2), k


def test_effect_and_elasticity(table):
    r = row(table, "Fins", "span_m")
    assert r["step"] == pytest.approx(0.01 * r["value"]) and r["step_words"] == "+1 %"
    for k, y in table["outputs"].items():
        assert r["effect"][k] == pytest.approx(r["derivative"][k] * r["step"]) and r["elasticity"][k] == pytest.approx(r["derivative"][k] * r["value"] / y)


def test_what_is_left_out_has_a_reason(table):
    assert len(table["rows"]) + len(table["left_out"]) == table["inputs"] >= 60
    assert table["left_out"] and all(len(r["why"]) > 8 for r in table["left_out"])
    assert not {r["id"] for r in table["rows"]} & {r["id"] for r in table["left_out"]}
    assert all(math.isfinite(x) for r in table["rows"] for d in ("derivative", "effect", "elasticity") for x in r[d].values() if x is not None)
    assert table["steps"] and table["steps"] == sorted(table["steps"], key=lambda s: s[0])


def test_ranked(table):
    r = gradients.ranked(table["rows"], "apogee_m")
    size = [abs(q["effect"]["apogee_m"]) for q in r]
    assert size == sorted(size, reverse=True) and size[-1] > 0.0
    idle = {q["id"] for q in table["rows"] if q["effect"]["apogee_m"] == 0.0}
    assert idle and not idle & {q["id"] for q in r}


def test_shares_of_the_scatter():
    rows = [{"id": f"spread:{k}", "module": "spread", "derivative": {"apogee_m": d}} for k, d in (("a", 3.0), ("b", -4.0), ("c", 9.0))]
    s = gradients.shares(rows, {"a": 1.0, "b": 1.0, "nobody": 5.0}, "apogee_m")
    assert s == pytest.approx({"a": 9.0 / 25.0, "b": 16.0 / 25.0})
    assert gradients.shares(rows, {}, "apogee_m") == {}


def test_the_mass_the_spreads_are_shares_of(table):
    """The Monte Carlo's default spread of the structure's mass is a share of this mass, also when the design has not been solved."""
    from rocketstudio.core import pipeline
    p = example(L1)
    v = pipeline.solve(p, "design", use_cache=False)[-1]
    assert v.status == "solved"
    assert table["nominal"]["structure_mass_kg"] == pytest.approx(p.results["design"].values["structure"]["mass_kg"], rel=1e-9)
    assert table["nominal"]["length_m"] == pytest.approx(p.results["design"].values["length_m"], rel=1e-9)


def test_cancelled_between_two_steps():
    from rocketstudio.opt.optimise import Cancelled

    def stop():
        raise Cancelled()
    with pytest.raises(Cancelled):
        gradients.table(example(L1), watch=stop)


def test_no_motor_says_so():
    p = example(L1)
    p.modules["motor_library"].inputs = {**p.modules["motor_library"].inputs, "configurations": [], "active": None}
    with pytest.raises(chain.ChainError) as e:
        gradients.table(p)
    assert e.value.code == "NO_MOTOR" and e.value.fix


def test_the_twin_is_not_the_production_code():
    """The replaced modules live beside the real ones and never in their place."""
    import rocketstudio.flight.fast3dof as real
    m = twin.world().get("flight.fast3dof")
    assert m is not real and m.__file__ == real.__file__ and real.math is math and m.math is not math
    assert value(1.5) == 1.5
