"""T28: the module behind Flowfield Studio: inputs, conditions, the stored result, warnings, and a run without a graphics card."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from rocketstudio.core.modules import ModuleError
from t28_helpers import GAS, cm, finished, nozzle_values


def test_the_defaults_are_the_plans():
    d = cm.default_inputs()
    assert d["mesh"] == "medium" and d["domain"] == "nozzle_plume" and d["model"] == "euler" and d["start"] == "steady" and d["max_iterations"] == 200_000 and d["orders"] == 4.0
    assert cm.CfdInputs(**d).wanted_cells == 100_000 and cm.CfdInputs(mesh="coarse").wanted_cells == 25_000 and cm.CfdInputs(mesh="fine").wanted_cells == 200_000


@pytest.mark.parametrize("bad", [{"mesh": "custom"}, {"chamber": "own"}, {"ambient": "altitude"}, {"ambient": "own"}, {"gas": "own"}, {"cells": 1000}, {"max_iterations": 300_000}, {"orders": 3.0}, {"model": "rans"}, {"model": "turbulent", "start": "sudden"}, {"unknown": 1}])
def test_a_choice_without_its_value_or_out_of_range_is_refused(bad):
    with pytest.raises(ValidationError):
        cm.CfdInputs(**bad)


def test_the_conditions_say_where_they_come_from():
    n = nozzle_values()
    k = cm.conditions(cm.CfdInputs(), n)
    assert k["gas"].p0_Pa == 5e6 and k["ambient_p_Pa"] == 101325.0 and k["molar_mass_from"] == "assumed" and "average" in k["p0_from"]
    k = cm.conditions(cm.CfdInputs(chamber="highest", ambient="altitude", altitude_m=11000, molar_mass_kg_mol=0.022), n)
    assert k["gas"].p0_Pa == 6e6 and k["ambient_p_Pa"] == pytest.approx(22700, rel=1e-3) and k["molar_mass_from"] == "the engine's combustion gas"
    k = cm.conditions(cm.CfdInputs(chamber="own", pc_Pa=3e6, ambient="own", ambient_p_Pa=5e4, gas="own", molar_mass_kg_mol=0.02), n)
    assert k["gas"].p0_Pa == 3e6 and k["ambient_p_Pa"] == 5e4 and k["molar_mass_from"] == "entered"


def test_without_a_nozzle_the_solver_says_so():
    with pytest.raises(ModuleError) as e:
        cm.solve(cm.CfdInputs(), {}, {}, None)
    assert e.value.code == "NO_NOZZLE" and e.value.fix


def test_a_large_mesh_is_not_for_the_engines_own_solver():
    with pytest.raises(ModuleError) as e:
        cm.solve(cm.CfdInputs(mesh="medium"), {"nozzle": nozzle_values()}, {}, None)
    assert e.value.code == "TOO_LARGE_FOR_CPU" and e.value.field == "mesh"


def test_a_plume_into_a_vacuum_is_refused_and_the_nozzle_alone_is_not():
    n = nozzle_values(pa=0.0)
    with pytest.raises(ModuleError) as e:
        cm.build(cm.CfdInputs(mesh="draft"), n)
    assert e.value.code == "AMBIENT_TOO_LOW" and e.value.field == "domain"
    c, _ = cm.build(cm.CfdInputs(mesh="draft", domain="nozzle"), n)
    assert c.meta["ambient_p"] == 0.0 and c.meta["pe_over_pa_1d"] is None


def test_a_run_cut_short_is_not_called_converged():
    v = finished(iterations=300, domain="nozzle_plume")
    c = v["convergence"]
    assert c["verdict"] == "not_converged" and c["converged"] is False and c["iterations"] == 300 and c["words"] == "not converged"
    assert len(c["history"]["iteration"]) == len(c["history"]["thrust_N"]) <= 2000 and v["label"] == cm.LABEL and v["badge"] == "ESTIMATE"


def test_the_warnings_name_what_limits_the_result():
    i = cm.CfdInputs(domain="nozzle", model="laminar", mesh="custom", cells=2000, max_iterations=200)
    out = cm.solve(i, {"nozzle": nozzle_values()}, {}, None)
    text = " ".join(out.warnings)
    for part in ("not converged", "Reynolds number", "molar mass is assumed", "first look"):
        assert part in text, part
    assert {r.method_id for r in out.credibility} >= {"cfd.euler", "cfd.laminar"} and "cfd.plume" not in {r.method_id for r in out.credibility}


def test_separation_is_said_when_the_exit_pressure_is_low():
    i = cm.CfdInputs(domain="nozzle", mesh="custom", cells=2000, max_iterations=400)
    out = cm.solve(i, {"nozzle": nozzle_values(eps=16.0, pc=1.0e6)}, {}, None)
    assert any("separation likely" in w for w in out.warnings)


def test_a_sudden_start_ends_at_its_time():
    i = cm.CfdInputs(domain="nozzle", mesh="custom", cells=2000, start="sudden", t_end_s=2e-5)
    v = cm.solve(i, {"nozzle": nozzle_values()}, {}, None).values
    c = v["convergence"]
    assert c["verdict"] == "ended" and c["time_reached_s"] == pytest.approx(2e-5) and c["orders"] is None and c["history"]["time_s"][-1] == pytest.approx(2e-5) and v["case"]["t_end_s"] == 2e-5
    auto = cm.build(cm.CfdInputs(domain="nozzle", mesh="draft", start="sudden"), nozzle_values())[1]["t_end_s"]
    assert 1e-5 < auto < 1e-2


def test_a_field_that_is_not_usable_is_refused():
    i = cm.CfdInputs(domain="nozzle", mesh="custom", cells=2000)
    c, k = cm.build(i, nozzle_values())
    U = c.U0.copy()
    U[3, 3, 0] = math.nan
    with pytest.raises(ModuleError) as e:
        cm.finish(i, nozzle_values(), c, k, {"U": U, "history": [[1, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0]], "solver": {}})
    assert e.value.code == "DIVERGED"


def test_the_history_keeps_the_numbers_and_leaves_out_the_field():
    v = finished()
    h = cm.without_field(v)
    assert "field" in v and "field" not in h and h["exit"] == v["exit"]


def test_it_can_be_stopped():
    class Stop(Exception):
        pass

    class Ctx:
        calls = 0

        def check_cancelled(self):
            Ctx.calls += 1
            raise Stop

        def progress(self, *a):
            return None
    with pytest.raises(Stop):
        cm.solve(cm.CfdInputs(domain="nozzle", mesh="custom", cells=6000), {"nozzle": nozzle_values()}, {}, Ctx())
    assert Ctx.calls == 1 and GAS.gamma == 1.2
