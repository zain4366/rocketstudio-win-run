"""T26: the module the pipeline runs: inputs, labels, the same digits every time, the drawing."""

from __future__ import annotations

import json
import math
import threading

import pytest
from t26_helpers import preset, refused, small, solve, solved, strip

from rocketstudio.core.pipeline import ModuleError
from rocketstudio.liquid import engine, library, module
from rocketstudio.liquid.library import LiquidError


def dump(v):
    return json.dumps(strip(v), sort_keys=True, default=str)


@pytest.mark.parametrize(("change", "where"), [({"operating": {"pc_Pa": 2e6, "of": 1.4}}, "exactly one of eps"), ({"operating": {"pc_Pa": 2e6, "of": 1.4, "eps": 4.0, "pe_Pa": 1e5}}, "exactly one of eps"), ({"injector": {"oxidizer": {"orifices": 10}}}, "number of holes and their diameter"),
                                               ({"injector": {"fuel": {"orifices": 10, "diameter_m": 1e-3, "area_m2": 1e-5}}}, "not both"), ({"feed": {"oxidizer": {"valve_cv": 4.0, "valve_id": "bv-1/2"}}}, "not both"), ({"tanks": {"wall": 3}}, "Extra inputs"), ({"operating": {"pc_Pa": float("nan"), "of": 1.0, "eps": 4.0}}, "finite")])
def test_inputs_are_checked(change, where):
    with pytest.raises(ValueError, match=where):
        module.LiquidInputs.model_validate({**small(), **change})


def test_same_inputs_same_digits():
    """CEA starts from its last answer: without a clean start the last digits depended on what had been solved before."""
    a = dump(solve(small()))
    solve(small(operating={"pc_Pa": 3.1e6, "of": 1.9, "eps": 7.0}))
    assert dump(solve(small())) == a


def test_no_film_and_a_film_of_nothing_are_one_engine():
    d = preset("gas_generator")
    d["cooling"].pop("film")
    assert dump(solve(d)) == dump(solve(preset("gas_generator", cooling={"film": {"fraction": 0.0}})))


def test_two_at_once_do_not_disturb_each_other():
    want = [dump(solve(small())), dump(solve(small(operating={"pc_Pa": 2.6e6, "of": 1.6, "eps": 5.0})))]
    got = [None, None]

    def run(i, d):
        got[i] = dump(solve(d))
    ts = [threading.Thread(target=run, args=(0, small())), threading.Thread(target=run, args=(1, small(operating={"pc_Pa": 2.6e6, "of": 1.6, "eps": 5.0})))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert got == want


@pytest.mark.parametrize("name", list(module.PRESETS))
def test_starting_engines_solve_with_finite_numbers(name):
    v = solved(name)

    def walk(x, at=""):
        if isinstance(x, dict):
            for k, y in x.items():
                walk(y, f"{at}.{k}")
        elif isinstance(x, list):
            for y in x:
                walk(y, at)
        elif isinstance(x, float):
            assert math.isfinite(x), at
    walk(v)
    assert v["coupled"]["status"] == "not_applicable" and "turbine" in v["coupled"]["message"] if name == "expander" else v["coupled"]["converged"]
    assert v["effects_left_out"] and v["engine"]["mdot_kg_s"] >= v["performance"]["mdot_kg_s"] * (1 - 1e-12)


def test_the_pipeline_gets_credibility_and_a_refusal_it_can_show():
    out = module.solve(module.LiquidInputs.model_validate(preset("gas_generator")), {}, {}, None)
    ids = {c.method_id for c in out.credibility}
    assert ids == {f"liquid.{k}" for k in ("performance", "coupled", "stability", "dry_mass", "heat", "film", "cycle")} and all(c.badge == "ESTIMATE" for c in out.credibility)
    assert "_known" not in out.values and "warnings" not in out.values and out.values["label"] == "screening"
    with pytest.raises(ModuleError) as e:
        module.solve(module.LiquidInputs.model_validate(small(chamber={"lstar_m": 0.05})), {}, {}, None)
    assert e.value.code == "CHAMBER_TOO_SHORT" and e.value.fix


def test_unknown_names_are_refused_with_the_known_ones():
    e = refused(small(propellant={"oxidizer": "LOX", "fuel": "coal"}))
    assert e.fix and e.field.startswith("propellant")
    with pytest.raises(LiquidError) as x:
        module.default_inputs("raptor")
    assert x.value.code == "UNKNOWN_PRESET"


def test_every_number_of_the_library_names_a_source():
    d = library.data()
    for key in ("propellants", "valves", "wall_materials"):
        for r in d[key]:
            assert library.source(r["source"]), (key, r)


def test_freezing_and_the_end_of_the_data_are_told_apart():
    f = library.Fluid("ParaHydrogen")
    with pytest.raises(LiquidError) as e:
        f.tp(20.0, 3.0e7)
    assert "freeze" in e.value.message and "300 bar" in e.value.message
    with pytest.raises(LiquidError) as e:
        f.tp(300.0, 1.0e10)
    assert "data end" in e.value.message and e.value.fix


def test_a_wall_too_hot_for_its_material_is_said():
    v = solve(preset("gas_generator", cooling={"film": {"fraction": 0.0}, "regenerative": {"wall_m": 0.004}}))
    assert any("wall" in w.lower() and "K" in w for w in v["warnings"]) and v["cooling"]["jacket"]["wall_max_K"] > solved("gas_generator")["cooling"]["jacket"]["wall_max_K"]


def test_the_drawing_and_an_engine_without_a_result():
    from rocketstudio.reports import pictures
    assert pictures.liquid(None) is None
    p = pictures.liquid(solved("gas_generator"))
    assert len(p["shapes"]) >= 3 and json.loads(json.dumps(p, allow_nan=False)) == json.loads(json.dumps(p))


def test_a_solve_reports_progress():
    seen = []
    engine.solve(module.plain(module.LiquidInputs.model_validate(small())), lambda f, m="": seen.append(f))
    assert seen == sorted(seen) and 0 <= seen[0] and seen[-1] <= 1.0
