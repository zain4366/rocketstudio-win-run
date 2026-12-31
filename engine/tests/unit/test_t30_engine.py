"""T30 (OPT-03): the best mixture ratio, nozzle and chamber pressure of the project's own engine."""

from __future__ import annotations

import copy

import pytest

from rocketstudio.opt import engine_opt
from t30_helpers import L1, chain, example, module, with_engine

PA = 101325.0


def lossless(p, kind: str, eta: float = 1.0):
    m = p.modules[kind].inputs
    if kind == "liquid":
        m["efficiency"] = {**(m.get("efficiency") or {}), "nozzle": eta}
    else:
        m["nozzle"] = {**(m.get("nozzle") or {}), "efficiency": eta}
    return p


def run(p, kind, goal="isp_s", free=("of", "eps"), points=60, **kw):
    e = engine_opt.subject(p, kind)
    vs = [{"id": v["id"], "min": v["min"], "max": v["max"]} for v in engine_opt.default_ranges(e.now(), e, goal) if v["id"] in free]
    return engine_opt.run(p, {"engine": kind, "goal": goal, "variables": vs, "max_points": points}, **kw)


@pytest.mark.parametrize("eta", [1.0, 0.95])
def test_the_best_nozzle_expands_to_the_outside_pressure_over_its_efficiency(eta):
    """The efficiency multiplies the thrust coefficient in vacuum, so with losses the best nozzle ends above the outside pressure (ADR-033 decision 18)."""
    r = run(lossless(with_engine("liquid"), "liquid", eta), "liquid")
    e = engine_opt.subject(lossless(with_engine("liquid"), "liquid", eta), "liquid")
    assert e.eta_n == eta and r["best"]["values"]["exit_pressure_Pa"] == pytest.approx(r["ambient_p_Pa"] / eta, rel=0.02)
    assert r["after"]["isp_s"] > r["before"]["isp_s"] and r["inputs"]["operating"]["of"] == r["best"]["x"]["of"]


def test_best_mixture_is_a_top_and_not_an_end():
    r = run(with_engine("liquid"), "liquid", goal="isp_vac_s", free=("of",))
    e, x = engine_opt.subject(with_engine("liquid"), "liquid"), r["best"]["x"]
    top = engine_opt.isp(e, x)["isp_vac_s"]
    assert r["best"]["at_end"] == [] and all(engine_opt.isp(e, {**x, "of": x["of"] + d})["isp_vac_s"] < top for d in (-0.1, 0.1))
    assert max(r["curve"]["isp"]) <= top * (1 + 1e-4) and len(r["curve"]["of"]) == len(r["curve"]["isp"]) > 10


def test_pressure_alone_goes_to_the_end_of_its_range():
    r = run(with_engine("liquid"), "liquid", free=("pc_Pa",))
    assert r["best"]["at_end"] == ["pc_Pa"] and r["best"]["x"]["pc_Pa"] == r["variables"][0]["max"]


def test_an_engine_flies_in_the_place_of_the_motor():
    p, steps = with_engine("liquid"), []
    r = run(p, "liquid", goal="apogee_m", free=("of", "eps"), points=16, on_step=lambda f, m: steps.append(m))
    a, b = r["before"], r["after"]
    assert b["thrust_N"] == pytest.approx(a["thrust_N"], rel=1e-3) and b["propellant_kg"] == pytest.approx(a["propellant_kg"], rel=1e-3)                         # the same thrust from the same propellant
    assert r["flight"]["after"]["apogee_m"] >= r["flight"]["before"]["apogee_m"] and b["isp_s"] > a["isp_s"] and steps
    assert engine_opt.numbers({"a": 1, "_curve": []}) == {"a": 1}


def test_several_motors_leave_no_place_for_one_engine():
    p = with_engine("liquid")
    ml = copy.deepcopy(p.modules["motor_library"].inputs)
    ml["configurations"][0]["stages"][0]["mounts"][0]["count"] = 3
    p.modules["motor_library"].inputs = ml
    with pytest.raises(chain.ChainError) as e:
        engine_opt.Rocket(p)
    assert e.value.code == "ONE_MOTOR" and "one motor" in e.value.fix


def test_no_engine_and_a_solid_motor_are_said():
    with pytest.raises(chain.ChainError) as e:
        engine_opt.subject(example(L1), None)
    assert e.value.code and e.value.fix
    assert engine_opt.kinds(example(L1)) == [] and engine_opt.kinds(with_engine("hybrid")) == ["hybrid"]


def test_cancel_between_two_engines():
    seen = []
    r = run(with_engine("liquid"), "liquid", on_row=seen.append, cancelled=lambda: len(seen) >= 3)
    assert r["status"] == "cancelled" and len(r["rows"]) == 3 and r["best"]["x"]


def test_applying_an_engine_changes_only_its_own_module():
    p = with_engine("liquid")
    r = run(p, "liquid")
    out = module.apply_changes(p, "engine", r)
    assert list(out) == ["liquid"] and out["liquid"]["operating"]["of"] == r["best"]["x"]["of"] and out["liquid"]["propellant"] == p.modules["liquid"].inputs["propellant"]


# ---------------------------------------------------------------- what T30 changed in the hybrid code

def hybrid_inputs() -> dict:
    return copy.deepcopy(with_engine("hybrid").modules["hybrid"].inputs)


def test_a_hybrid_can_be_sized_for_a_given_expansion_ratio():
    e = engine_opt.subject(with_engine("hybrid"), "hybrid")
    now = e.now()
    x = {k: now[k] for k in ("of", "eps", "pc_Pa")}
    d, m = e.sized({**x, "eps": 1.3 * now["eps"]})
    assert m["eps"] == pytest.approx(1.3 * now["eps"], rel=1e-3) and m["propellant_kg"] == pytest.approx(now["propellant_kg"], rel=0.01)
    assert "sizing" not in e.inputs_for(d) or "eps" not in (e.inputs_for(d).get("sizing") or {})                                                              # nothing of the study stays in the project


def test_a_regulated_feed_without_a_bottle_gives_a_result():
    """Stopped with an error before T30: the oxidizer that is loaded was not known, and the propellant left over needs it."""
    from rocketstudio.core import pipeline
    p = with_engine("hybrid")
    feed = p.modules["hybrid"].inputs["feed"]
    assert feed["kind"] == "gox_regulated"
    p.modules["hybrid"].inputs["feed"] = {**{k: v for k, v in feed.items() if "bottle" not in k}, "duration_s": 3.0}
    o = pipeline.solve(p, "hybrid", use_cache=False)[-1]
    assert o.status == "solved", o.error
    v = p.results["hybrid"].values
    m = v["nominal"]["curves"]["propellant_mass_kg"]
    assert m[0] > m[-1] >= 0.0 and all(b <= a + 1e-9 for a, b in zip(m, m[1:]))
    b = v["mass_balance"]
    assert m[0] - m[-1] == pytest.approx(b["oxidizer_feed_kg"] + b["fuel_integral_kg"], rel=1e-9) and v["hardware"]["propellant_mass_kg"] == pytest.approx(m[0], rel=1e-9)
