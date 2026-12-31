"""T30: the Optimise module: its inputs, what a result belongs to, the picture of the two rockets, old projects and the pipeline."""

from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

from rocketstudio.core import pipeline
from rocketstudio.core.modules import Registry
from rocketstudio.core.schema import ModuleData
from rocketstudio.io import project_file
from rocketstudio.units import table
from rocketstudio.units.parse import to_si
from t30_helpers import KNSB, L1, TWO, example, module, names, text_of, with_engine

M = module


def small(p) -> dict:
    k = names(p)
    return {"rocket": {"variables": [{"id": k["Fins|span_m"], "min": 0.06, "max": 0.15}, {"id": k["Fins|sweep_m"], "on": False, "min": 0.0, "max": 0.1}],
                       "constraints": [{"key": "stability_cal", "min": 1.0}, {"key": "max_mach", "on": False, "max": 1.0}, {"key": "length_m"}], "max_flights": 6}}


@pytest.mark.parametrize("bad, words", [
    ({"rocket": {"variables": [{"id": "a", "min": 1.0, "max": 1.0}]}}, "largest value must be above"),
    ({"rocket": {"goal": {"key": "apogee_m", "kind": "target"}}}, "target value"),
    ({"rocket": {"constraints": [{"key": "stability_cal", "min": 3.0, "max": 1.0}]}}, "largest allowed value"),
    ({"rocket": {"goal": {"key": "happiness"}}}, "Input should be"), ({"rocket": {"max_flights": 1}}, "greater than or equal to 3"), ({"rocket": {"goals": {}}}, "Extra"),
    ({"engine": {"variables": [{"id": "thrust", "min": 0.0, "max": 1.0}]}}, "unknown engine variable"),
    ({"rocket": {"variables": [{"id": "a", "min": 0.0, "max": float("inf")}]}}, "finite")])
def test_inputs_that_make_no_sense_are_refused(bad, words):
    with pytest.raises(ValidationError, match=words):
        M.OptInputs.model_validate(bad)


def test_only_what_is_ticked_runs():
    p = example(L1)
    s = M.spec_of(p, M.OptInputs.model_validate(small(p)), "rocket")
    assert [v["min"] for v in s["variables"]] == [0.06] and s["constraints"] == [{"key": "stability_cal", "min": 1.0, "max": None}]
    with pytest.raises(M.StudyError) as e:
        M.spec_of(p, M.OptInputs(), "rocket")
    assert e.value.code == "NO_VARIABLES" and e.value.field == "variables"


def test_a_result_belongs_to_the_inputs_it_was_flown_from():
    p = example(L1)
    s = M.spec_of(p, M.OptInputs.model_validate(small(p)), "rocket")
    k = M.key_of(p, "rocket", s)
    p.modules["opt"] = ModuleData(inputs=small(p))                           # the settings of the page are no input of the rocket
    p.modules["mc"] = ModuleData(inputs={"runs": 50})
    assert M.key_of(p, "rocket", s) == k and M.key_of(p, "sensitivity", {}) != k
    q = example(L1)
    M.optimise._nose(q.modules["design"].inputs)["length_m"] *= 1.01
    assert M.key_of(q, "rocket", s) != k


def test_the_page_s_settings_make_no_other_module_stale():
    assert M.hash_view(small(example(L1))) == {}
    assert "opt" in Registry.default()
    assert M.reads({}) and M.engine_source({"engine": {"engine": "liquid"}}) == ["liquid"] and M.engine_source({}) == [] and M.engine_source(None) == []


def test_it_runs_in_the_pipeline_as_every_module():
    """The command line and `project.solve("opt")` give what the page gives, without an engine process."""
    p = example(L1)
    p.modules["opt"] = ModuleData(inputs=small(p))
    o = pipeline.solve(p, "opt", use_cache=False)[-1]
    assert o.status == "solved", o.error
    v = p.results["opt"].values["rocket"]
    assert v["best"]["variables"][0]["label"] and v["check"]["after"]["apogee_m"] > 0.0 and v["key"] == M.key_of(p, "rocket", v["spec"]) and v["flights"] <= 6
    assert [c.method_id for c in p.results["opt"].credibility] == ["opt.rocket"] or [c["method_id"] for c in p.results["opt"].credibility] == ["opt.rocket"]


def test_nothing_set_up_is_said():
    p = example(L1)
    p.modules["opt"] = ModuleData(inputs={})
    o = pipeline.solve(p, "opt", use_cache=False)[-1]
    assert o.status == "failed" and "study" in str(o.error)


def test_a_project_without_the_module_opens_and_stays_as_it_was():
    p = example(KNSB)
    p.modules.pop("opt", None)
    before = project_file.dumps(p)
    q = project_file.loads(before)
    assert project_file.dumps(q) == before
    assert M.catalog(q) and M.suggest_rocket(q)["variables"]


def test_the_first_suggestion_runs_as_it_is():
    for name in (L1, KNSB, TWO):
        s = M.suggest_rocket(example(name))
        r = M.OptInputs.model_validate({"rocket": s})
        assert M.spec_of(example(name), r, "rocket")["variables"], name


def test_both_rockets_are_drawn_from_their_own_sizes():
    d = copy.deepcopy(example(L1).modules["design"].inputs)
    a = M.outline(d)
    nose = M.optimise._nose(d)
    more = 0.1
    nose["length_m"] += more
    nose.setdefault("children", []).append(M.optimise.ballast_component(nose, 0.2))
    b = M.outline(d)
    assert b["length_m"] == pytest.approx(a["length_m"] + more, rel=1e-6) and b["radius_m"] == a["radius_m"]
    for o in (a, b):
        xs = [x for i in o["items"] for x, _ in i["poly"]]
        assert min(xs) == pytest.approx(0.0, abs=1e-6) and max(xs) >= o["length_m"] * 0.99 and {i["kind"] for i in o["items"]}


def test_applying_what_is_there_already_is_said():
    p = example(L1)
    v = next(v for v in M.catalog(p) if v["part"] == "Fins" and v["id"].endswith("span_m"))
    row = {**v, "before": v["value"], "after": v["value"]}
    with pytest.raises(M.StudyError) as e:
        M.apply_changes(p, "rocket", {"best": {"variables": [row]}, "motor": None})
    assert e.value.code == "NOTHING_CHANGED"
    with pytest.raises(M.StudyError) as e:
        M.apply_changes(p, "rocket", {"best": None})
    assert e.value.code == "NO_BEST"
    with pytest.raises(M.StudyError) as e:
        M.apply_changes(p, "rocket", {"best": {"variables": [{**row, "id": "design:gone:span_m", "after": 0.2}]}, "motor": None})
    assert e.value.code == "PROJECT_CHANGED"


def test_apply_writes_the_shown_numbers_and_nothing_else():
    p = example(KNSB)
    before = copy.deepcopy(p.modules["solid"].inputs)
    v = next(v for v in M.catalog(p) if v["id"].endswith("nozzle.throat_diameter_m"))
    out = M.apply_changes(p, "rocket", {"best": {"variables": [{**v, "before": v["value"], "after": 0.0123}]}, "motor": None})
    assert list(out) == ["solid"] and out["solid"]["nozzle"]["throat_diameter_m"] == 0.0123
    out["solid"]["nozzle"]["throat_diameter_m"] = before["nozzle"]["throat_diameter_m"]
    assert text_of(out["solid"]) == text_of(before) == text_of(p.modules["solid"].inputs)


def test_new_units():
    """The table of what may change shows weights per area and per length (parachute cloth and lines)."""
    assert {"surface_density", "line_density"} <= set(table.QUANTITIES)
    assert to_si(1.0, "oz/yd2") == pytest.approx(0.0339057, rel=1e-5) and to_si(1.0, "oz/ft") == pytest.approx(0.0930102, rel=1e-5)


def test_engines_beside_a_rocket():
    p = with_engine("hybrid")
    s = M.spec_of(p, M.OptInputs.model_validate({"engine": {"goal": "apogee_m"}}), "engine")
    assert s["engine"] == "hybrid" and s["variables"] is None and M.key_of(p, "engine", s) != M.key_of(p, "engine", {**s, "goal": "isp_s"})
