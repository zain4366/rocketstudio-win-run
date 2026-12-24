"""FLT-05, DES-01 (T23): staged flights against closed forms, the books at a separation, the schedule from the motors, dropped parts, pods."""

from __future__ import annotations

import copy
import math

import numpy as np
import pytest

pytest.importorskip("rocketpy")

from t15_helpers import flight_project, solve_flight, upstream  # noqa: E402
from t23_helpers import analytic_cases, env_inputs, fly_vertical, motor, stack, staged_project, three_stage  # noqa: E402

CASES = analytic_cases()


def _plan(design, ml, variant=None):
    from rocketstudio.flight import staging
    up = upstream(flight_project(design, env=env_inputs(), flight={}, ml=ml))
    return staging.schedule(up["design"]["design"], up["motor_library"], None, variant)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_3dof_equals_the_closed_form(case):
    r, _ = fly_vertical(case["design"], case["ml"], "3dof")
    for k in ("apogee", "apogee_t", "burnout_speed"):
        assert abs(r[k] / case["exact"][k] - 1) <= 1e-9, (k, r[k], case["exact"][k])


@pytest.mark.parametrize("case", [CASES[2], CASES[3]], ids=[CASES[2]["id"], CASES[3]["id"]])
def test_6dof_equals_the_closed_form_and_the_books_balance(case):
    r, fl = fly_vertical(case["design"], case["ml"])
    for k in ("apogee", "burnout_speed"):
        assert abs(r[k] / case["exact"][k] - 1) <= 1e-3, (k, r[k], case["exact"][k])
    assert fl.separations
    for s in fl.separations:
        assert abs(s["mass_after_kg"] / s["mass_before_kg"] - 1) <= 1e-11                     # a coasting leg carries 1e-12 kg of propellant in name
        assert s["position_jump_m"] <= 1e-9 and s["velocity_jump_m_s"] <= 1e-9
    for x in fl.parts:
        assert x["landed"] and abs(x["end_height_m"]) < 1e-6 and len(x["track"]["t_s"]) > 20


def test_needed_only_for_staged_flights():
    from rocketstudio.flight import staging
    p = flight_project()
    up = upstream(p)
    assert not staging.needed(up["design"]["design"], up["motor_library"], None)
    d, ml = three_stage()
    up = upstream(flight_project(d, env=env_inputs(), flight={}, ml=ml))
    assert staging.needed(up["design"]["design"], up["motor_library"], None)


def test_schedule_follows_the_events():
    top = {"name": "Top", "r": 0.02, "length": 0.3, "motor": motor(50, 1.0, 0.03, 0.03), "fins": 0.05}
    low = {"name": "Low", "r": 0.02, "length": 0.2, "motor": motor(100, 0.5, 0.04, 0.04), "fins": 0.07}
    p = _plan(*stack([top, dict(low, delay=2.0)]))                       # automatic: at the ejection charge of the stage below
    assert [round(x.t0, 9) for x in p.legs] == [0.0, 2.5] and p.drops[0]["t_s"] == 2.5
    p = _plan(*stack([top, low]))                                        # no ejection charge: at burnout, and it says so
    assert [round(x.t0, 9) for x in p.legs] == [0.0, 0.5] and any("no ejection charge" in w for w in p.warnings)
    p = _plan(*stack([dict(top, ignition=("burnout", 1.5)), dict(low, separation=("burnout", 0.5))]))
    assert [round(x.t0, 9) for x in p.legs] == [0.0, 1.0, 2.0]
    p = _plan(*stack([dict(top, ignition=("burnout", 0.2)), dict(low, separation=("burnout", 3.0))]))
    assert p.drops[0]["t_s"] == pytest.approx(0.7) and any("still be attached" in w for w in p.warnings)
    p = _plan(*stack([dict(top, ignition=("never", 0.0)), low]))
    assert not p.drops and any("never lights" in w for w in p.warnings)
    p = _plan(*stack([dict(top, ignition=("ejection", 0.0)), low]))      # waits for a charge that does not exist
    assert not p.drops and any("never lights" in w for w in p.warnings)


def test_refusals_have_a_name():
    from rocketstudio.flight.project_adapter import AdapterError
    top = {"name": "Top", "r": 0.02, "length": 0.3, "motor": motor(50, 1.0, 0.03, 0.03), "fins": 0.05}
    low = {"name": "Low", "r": 0.02, "length": 0.2, "motor": motor(100, 0.5, 0.04, 0.04), "fins": 0.07}
    with pytest.raises(AdapterError) as e:
        _plan(*stack([top, dict(low, separation=("launch", 0.0))]))
    assert e.value.code == "SEPARATES_AT_LAUNCH"
    with pytest.raises(AdapterError) as e:
        _plan(*stack([dict(top, ignition=("never", 0.0)), dict(low, ignition=("never", 0.0))]))
    assert e.value.code == "NO_IGNITION"


def test_a_motor_failure_cuts_the_motor_that_burns():
    from rocketstudio.flight.project_adapter import Variant
    d, ml = three_stage()
    full, cut = _plan(d, ml), _plan(d, ml, Variant(motor_fail_t_s=1.2))
    assert [b.t_ign for b in cut.burns] == [b.t_ign for b in full.burns]
    mid = next(b for b in cut.burns if b.t_ign == pytest.approx(0.8))
    ref = next(b for b in full.burns if b.t_ign == pytest.approx(0.8))
    assert mid.impulse(99.0) == pytest.approx(0.5 * ref.impulse(99.0), rel=2e-3)
    assert mid.prop_kg + mid.dead_kg == pytest.approx(ref.prop_kg, rel=1e-12)


def test_solved_flight_reports_the_stages():
    d, ml = three_stage()
    v = solve_flight(staged_project(d, ml, flight={"failure": {"enabled": False}}))
    kinds = [e["kind"] for e in v["events"]]
    assert kinds.count("ignition") == 3 and kinds.count("burnout") == 3 and kinds.count("separation") == 2 and kinds[-1] == "landing"
    assert [e["t_s"] for e in v["events"]] == sorted(e["t_s"] for e in v["events"])
    s = v["staging"]
    assert len(s["legs"]) == 3 and len(s["parts"]) == 2 and all(p["badge"] == "ESTIMATE" for p in s["parts"])
    t = v["series"]["t"]
    assert all(b > a for a, b in zip(t, t[1:]))
    assert v["summary"]["max_acceleration_m_s2"] < 2000                 # no false peak where one leg ends and the next starts
    v3 = solve_flight(staged_project(d, ml, flight={"engine": "3dof", "failure": {"enabled": False}}))
    assert v3["summary"]["apogee_agl_m"] == pytest.approx(v["summary"]["apogee_agl_m"], rel=0.03)
    assert len(v3["staging"]["parts"]) == 2


def test_tumbling_follows_the_published_formula():
    from rocketstudio.flight import staging
    p = _plan(*three_stage())
    drop = p.drops[0]
    fins, body = (0.1 + 0.05) / 2 * 0.08, 0.2 * 2 * 0.02
    assert staging.tumbling_cda(p, drop) == pytest.approx(1.42 * fins * 1.41 + 0.56 * body, rel=1e-6)
    # terminal speed of the fall with it
    from rocketstudio.flight.environment import profile_of, resolve
    prof = profile_of(resolve(env_inputs()))
    f = staging.fall({"t_s": 0.0, "p": (0, 0, 500.0), "v": (0, 0, 0)}, 0.1, 0.0165, [], prof, 0.0)
    assert f["landed"] and f["landing"]["vertical_m_s"] == pytest.approx(math.sqrt(2 * 0.1 * 9.80665 / (1.225 * 0.0165)), rel=0.01)


def test_pod_fins_lift_once_per_pod():
    from rocketstudio.flight import module as fm
    from rocketstudio.flight import project_adapter as pa
    st = {"name": "Core", "r": 0.03, "length": 0.6, "motor": motor(60, 1.5, 0.05, 0.05), "fins": 0.06, "delay": 4.0, "chute": "apogee"}
    d, ml = stack([st], pods={"n": 2, "r": 0.015, "length": 0.2, "fins": 0.03, "chord": 0.05, "fin_count": 3, "motor": motor(20, 1.0, 0.01, 0.015)})
    up = upstream(flight_project(d, env=env_inputs(), flight={}, ml=ml))
    b = pa.build(up["design"]["design"], up["motor_library"], up["aero"], up["environment"], fm.FlightInputs())
    out = [s for s in b.info["surfaces"] if s.get("outboard")]
    assert sorted(s["type"] for s in out) == ["nose", "trapezoid_fins"] and all(s["outboard"] == 2 for s in out)
    spots = [(round(float(pos.x), 6), round(float(pos.y), 6)) for s, pos in b.rocket.aerodynamic_surfaces if abs(float(pos.x)) + abs(float(pos.y)) > 1e-9]
    assert len(spots) == 4 and all(any(abs(x + p) < 1e-9 and abs(y + q) < 1e-9 for p, q in spots) for x, y in spots)      # in opposite pairs
    assert float(b.rocket.total_mass(0)) == pytest.approx(b.info["launch_mass_kg"], rel=1e-9)
    assert copy.deepcopy(d) == d and np.isfinite(float(b.rocket.static_margin(0)))


def _real(F, tb, prop, case):
    """A motor whose thrust starts and ends at zero, as every real curve does."""
    return motor(F, tb, prop, case, points=[[0, 0], [0.05 * tb, F], [0.95 * tb, F], [tb, 0]])


def test_short_burns_are_not_stepped_over():
    """RocketPy's integrator starts with 0.6 s steps while nothing moves: a shorter burn, or a leg that ends at burnout, was missed."""
    from rocketstudio.flight.project_adapter import AdapterError
    one = {"name": "One", "r": 0.02, "length": 0.45, "motor": _real(160.0, 0.3, 0.028, 0.035), "delay": 5.0, "fins": 0.05, "chute": "apogee"}
    top, low = dict(one, name="Top"), {"name": "Low", "r": 0.02, "length": 0.2, "motor": _real(150.0, 0.4, 0.036, 0.04), "delay": 0.0, "fins": 0.08}
    for stages in ([one], [top, low]):
        d, ml = stack(stages)
        a = [solve_flight(staged_project(d, ml, flight={"engine": e, "failure": {"enabled": False}}))["summary"]["apogee_agl_m"] for e in ("6dof", "3dof")]
        assert a[0] == pytest.approx(a[1], rel=0.03) and a[0] > 200
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.flight import module as fm
    for stages in ([dict(one, motor=_real(0.5, 0.3, 0.001, 0.035))], [dict(top, motor=_real(0.5, 0.3, 0.001, 0.035)), dict(low, motor=_real(0.5, 0.4, 0.001, 0.04))]):
        p = staged_project(*stack(stages))
        for m in ("design", "motor_library", "aero", "environment"):
            pipeline.solve(p, m, registry=Registry.default())
        v = {m: p.results[m].values for m in ("design", "motor_library", "aero", "environment")}
        with pytest.raises(AdapterError) as e:
            fm.run_6dof(v["design"]["design"], v["motor_library"], v["aero"], v["environment"], fm.FlightInputs())
        assert e.value.code in ("NEVER_LEAVES_RAIL", "SEPARATES_ON_RAIL")
