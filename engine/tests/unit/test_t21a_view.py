"""T21a: what the pages show of a motor of several propellants (UX-SM8, UX-SM9) and what else reads such a motor."""

from __future__ import annotations

import copy

import pytest
from t21a_helpers import NAMES, one, solve, solved, two

from rocketstudio.recovery import limits
from rocketstudio.solid import view

LIMIT = limits.SOLID_DEFAULTS["core_mach"]


def review(which):
    return view.review(solved(which), {"two": two, "one": one}[which](), [], [], "solved", LIMIT)


def test_the_shares_table_names_the_propellant_of_every_segment():
    b = review("two")["by_segment"]
    assert [x["propellant"] for x in b["segments"]] == [NAMES[0], NAMES[1], NAMES[0]]
    assert all(len(b["curves"][k]) == 3 for k in ("kn", "pc_Pa", "thrust_amb_N"))
    whole = solved("two")["by_segment"]["curves"]
    for i, t in enumerate(whole["t_s"]):
        assert sum(c[i] or 0.0 for c in b["curves"]["thrust_amb_N"]) == pytest.approx(whole["thrust_amb_N"][i], abs=1e-3 * max(whole["thrust_amb_N"]))
        assert sum(c[i] or 0.0 for c in b["curves"]["pc_Pa"]) == pytest.approx(whole["pc_Pa"][i], abs=1e-3 * max(whole["pc_Pa"]))


def test_port_flow_has_one_curve_per_segment_and_the_alert():
    p = view.port_flow(solved("two"), "solved", LIMIT)
    assert [s["segment"] for s in p["segments"]] == [1, 2, 3]
    assert all(len(p["curves"][k]) == 3 for k in ("core_mach", "port_to_throat", "mass_flux_kg_m2s"))
    assert p["alert"]["level"] == "none" and p["alert"]["segment"] == 3


@pytest.mark.parametrize("values", [None, {"by_segment": None}])
def test_nothing_solved_shows_no_numbers(values):
    if values is not None:
        values = {k: v for k, v in solved("one").items() if k != "by_segment"}
    p = view.port_flow(values, "solved" if values else "unsolved", LIMIT)
    assert not p.get("segments") and not (p.get("curves") or {}).get("core_mach")


def test_burnback_keeps_the_propellants_apart():
    b = view.burnback(solved("two"))
    assert [s["propellant"] for s in b["sets"]] == list(NAMES)
    end = {s["propellant"]: s["levels"][-1]["t_s"] for s in b["sets"]}
    assert end[NAMES[1]] < end[NAMES[0]]
    assert "propellant" not in view.burnback(solved("one"))["sets"][0]


def test_the_section_says_which_propellant_only_when_there_is_a_choice():
    parts = [p for p in view.section(two(), solved("two"))["parts"] if p["kind"] == "segment"]
    assert [p["propellant_index"] for p in parts] == [0, 1, 0]
    assert parts[1]["dimensions"]["Propellant"] == {"text": NAMES[1]}
    parts = [p for p in view.section(one(), solved("one"))["parts"] if p["kind"] == "segment"]
    assert not any("Propellant" in p["dimensions"] or "propellant" in p for p in parts)


def test_the_motor_library_names_both():
    from rocketstudio.motors import project
    assert project._propellant({"inputs": two(), "result": {"values": solved("two")}}) == " + ".join(NAMES)
    assert project._propellant({"inputs": one(), "result": {"values": solved("one")}}) == NAMES[0]


def test_calibration_of_a_mixed_motor_changes_the_motors_own_propellant_only():
    import types

    from rocketstudio.api import t20
    m, kept = two(), {}
    cal = {"model": "solid_bates", "record_id": "f", "level": 0.95, "values": {"n": 0.33}, "parameters": [
        {"id": "a", "value": 2.0e-5, "ci_low": 1.9e-5, "ci_high": 2.1e-5}, {"id": "n", "value": 0.33, "ci_low": 0.32, "ci_high": 0.34}, {"id": "eta_cstar", "value": 0.97, "ci_low": 0.96, "ci_high": 0.98}]}

    class Session:
        def module(self, mid):
            if mid == "test_data":
                return {"status": "solved", "inputs": {}, "result": {"status": "solved", "values": {"calibration": cal, "records": {}}}}
            return {"status": "solved", "inputs": copy.deepcopy(m), "result": {"status": "solved", "values": solved("two")}}

        def set_inputs(self, mid, inputs=None, **_):
            kept[mid] = inputs
            return {}
    done = t20.apply(types.SimpleNamespace(session=Session()), {})
    assert kept["solid"]["propellant"]["burn_rate"]["ranges"][0]["n"] == 0.33
    assert kept["solid"]["more_propellants"] == m["more_propellants"] and kept["solid"]["segments"] == m["segments"]
    assert any("other propellants" in s for s in done["skipped"])


def test_monte_carlo_draws_the_burn_rate_of_every_propellant_together():
    from rocketstudio.mc import propulsion
    block = propulsion.case_block(two(), solved("two"))
    n = solved("two")["nominal"]
    curve = propulsion.solved_curve(block, {})
    assert max(f for _, f in curve) == pytest.approx(n["peak_thrust_N"], rel=1e-9)
    fast = two()
    for p in (fast["propellant"], fast["more_propellants"][0]):
        for r in p["burn_rate"]["ranges"]:
            r["a_m_s_Pa_n"] *= 1.04
    want = solve(fast).values["nominal"]
    got = propulsion.solved_curve(block, {"motor_rate": 0.04})
    assert max(f for _, f in got) == pytest.approx(want["peak_thrust_N"], rel=1e-6) and got[-1][0] == pytest.approx(want["burn_time_s"], rel=0.05)
