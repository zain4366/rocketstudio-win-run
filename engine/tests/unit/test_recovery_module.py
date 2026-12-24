"""T14 carry-overs: the recovery and environment modules are providers with pydantic input models, recovery reads design,
motor configurations, aero and environment, the pipeline solves it, the stale graph follows (design, motor or environment
change -> recovery Stale; recovery change -> flight Stale), and the .ork deploy fields are used (verify_T14 M1, S1, E1)."""

from __future__ import annotations

import copy

import pytest
from pydantic import BaseModel

from t14_helpers import env_inputs, ml_inputs, project, rocket


def test_providers_with_pydantic_models():
    from rocketstudio.core.modules import PROVIDERS, Registry
    reg = Registry.default()
    for mod, mid in (("rocketstudio.recovery.module", "recovery"), ("rocketstudio.flight.environment", "environment")):
        assert mod in PROVIDERS
        spec = reg.get(mid)
        assert spec.solver is not None and issubclass(spec.input_model, BaseModel)
    assert set(reg.get("recovery").depends_on) >= {"design", "motor_library", "aero", "environment"}
    assert "recovery" in reg.get("flight").depends_on


def test_pipeline_solves_recovery():
    from rocketstudio.core import pipeline, state
    from rocketstudio.core.modules import Registry
    reg = Registry.default()
    p = project(rocket())
    out = pipeline.solve(p, "recovery", registry=reg)
    assert {o.module for o in out} >= {"design", "aero", "environment", "recovery"}
    assert all(o.status == "solved" for o in out), [o.as_dict() for o in out]
    assert state.status(p, "recovery", reg) == "solved"
    v = p.results["recovery"].values
    assert v["ascent"]["apogee_m"] > 100 and v["landing"]["vertical_m_s"] > 0
    assert {"measures", "events", "devices", "joints", "opening", "drift", "method"} <= set(v)


def test_recovery_inputs_model_writes_only_what_was_given():
    from rocketstudio.recovery.module import RecoveryInputs
    assert RecoveryInputs.model_validate({}).model_dump() == {}
    m = RecoveryInputs.model_validate({"joints": {"abc": {"pins": {"count": 3}}}})
    assert m.model_dump() == {"joints": {"abc": {"pins": {"count": 3}}}}
    with pytest.raises(Exception):
        RecoveryInputs.model_validate({"main_deploy_m": 150.0})     # the T5 demo placeholder is not a recovery input


def _flight_stub_registry():
    from rocketstudio.core.modules import Registry, SolverOutput
    reg = Registry.default()
    r2 = Registry()
    for mid in reg.order:
        s = reg.get(mid)
        r2._specs[mid] = s
    r2.register_solver("flight", lambda i, up, s, c: SolverOutput(values={"up": sorted(up)}), None, None)
    return r2


def test_UX_X1_stale_propagation():
    from rocketstudio.core import pipeline, state
    reg = _flight_stub_registry()
    d = rocket()
    p = project(d, flight=True)
    pipeline.solve(p, "flight", registry=reg)
    assert state.status(p, "recovery", reg) == "solved" and state.status(p, "flight", reg) == "solved"

    def check(mutate, undo, expect_flight=True):
        mutate(p)
        assert state.status(p, "recovery", reg) == "stale"
        if expect_flight:
            assert state.status(p, "flight", reg) == "stale"
        undo(p)
        assert state.status(p, "recovery", reg) == "solved" and state.status(p, "flight", reg) == "solved"

    des = copy.deepcopy(p.modules["design"].inputs)
    tube = next(c for c in des["rocket"]["children"][0]["children"] if c["type"] == "body_tube")

    def m_design(pp):
        dd = copy.deepcopy(des)
        next(c for c in dd["rocket"]["children"][0]["children"] if c["id"] == tube["id"])["length_m"] *= 1.1
        pp.modules["design"].inputs = dd

    check(m_design, lambda pp: setattr(pp.modules["design"], "inputs", copy.deepcopy(des)))
    ml = copy.deepcopy(p.modules["motor_library"].inputs)

    def m_motor(pp):
        mm = copy.deepcopy(ml)
        mm["configurations"][0]["stages"][0]["mounts"][0]["ejection_delay"] = 8.0
        pp.modules["motor_library"].inputs = mm

    check(m_motor, lambda pp: setattr(pp.modules["motor_library"], "inputs", copy.deepcopy(ml)))
    env = copy.deepcopy(p.modules["environment"].inputs)
    check(lambda pp: setattr(pp.modules["environment"], "inputs", env_inputs(levels=[(0.0, 5.0, 270.0)])),
          lambda pp: setattr(pp.modules["environment"], "inputs", copy.deepcopy(env)))
    rec = copy.deepcopy(p.modules["recovery"].inputs)
    check(lambda pp: setattr(pp.modules["recovery"], "inputs", {"joints": {tube["id"]: {"pins": {"count": 4}}}}),
          lambda pp: setattr(pp.modules["recovery"], "inputs", copy.deepcopy(rec)))


def test_ork_deploy_fields_are_used():
    from rocketstudio.design import ork
    for p in ("deployevent", "deployaltitude", "deploydelay", "deploymentconfiguration"):
        for tag in ("parachute", "streamer"):
            st = ork.status(tag, p)[0]
            assert st == "used", (tag, p, st)


def test_ork_deploy_fields_reach_the_events():
    from rocketstudio.recovery import module
    d = rocket(dual=True, main_altitude_m=180.0)
    main = next(c for c in _walk(d["rocket"]) if c["type"] == "parachute" and c["name"] == "Main")
    main["deploy_by_config"] = {"c1": {"event": "altitude", "altitude_m": 222.0, "delay_s": 0.0}}
    devs = module.devices_of(d, "c1", None)
    m = next(x for x in devs if x["name"] == "Main")
    assert (m["event"], m["altitude_m"]) == ("altitude", 222.0)
    devs = module.devices_of(d, "other", None)
    assert next(x for x in devs if x["name"] == "Main")["altitude_m"] == 180.0


def _walk(c):
    yield c
    for k in c.get("children", []):
        yield from _walk(k)


def test_no_motor_says_what_to_do():
    from rocketstudio.core.modules import ModuleError
    from rocketstudio.flight import environment
    from rocketstudio.recovery import module
    with pytest.raises(ModuleError) as e:
        module.compute(rocket(), None, None, environment.resolve({}), {})
    assert e.value.code == "NO_MOTOR" and e.value.fix


def test_environment_change_moves_the_landing_point():
    from t14_helpers import compute
    d = rocket()
    calm = compute(d)
    windy = compute(d, env=env_inputs(levels=[(0.0, 4.0, 270.0), (300.0, 9.0, 270.0)]))
    assert windy["landing"]["x_m"] > calm["landing"]["x_m"] + 50.0          # a west wind blows it east
    assert ml_inputs(d)
