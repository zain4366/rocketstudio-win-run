"""API-01 / SH-06: the thermo module through the project pipeline, against a fake CEA.

The fake (from test_thermo_wrapper_fake) returns RP-1311 Example 8 numbers for any input, so
these tests check plumbing only: input model, values layout, provenance, credibility, cache.
Real CEA numbers are checked in test_t5_cea.py and by the golden harness on the laptop.
"""

from pathlib import Path

import pytest

from rocketstudio.core import credibility as cr, modules, pipeline, schema, state, store as store_mod
from rocketstudio.io import project_file
from rocketstudio.thermo import api
from test_thermo_wrapper_fake import FakeCea, FakeSolver

P2 = Path(__file__).resolve().parents[1] / "data" / "projects" / "p2_thermo_inputs.rocketstudio"


@pytest.fixture()
def fake(monkeypatch):
    monkeypatch.setattr(api, "_CEA", FakeCea)
    api.clear_cache()
    FakeSolver.calls.clear()
    yield
    api.clear_cache()


def test_API_01_thermo_registered():
    reg = modules.Registry.default()
    spec = reg.get("thermo")
    assert spec.solver is not None and spec.input_model is not None
    assert reg.order[0] == "thermo"


def test_PRP_01_solve_thermo_project(fake, tmp_path):
    p = project_file.load(P2)
    st = store_mod.RunStore(tmp_path / "runs.sqlite")
    out = pipeline.solve(p, "thermo", store=st)
    st.close()
    assert out[-1].status == "solved", out[-1].error
    r = p.results["thermo"]
    v = r.values
    assert v["source"] == "NASA CEA 3.3.4"
    for k in ("Tc_K", "M_kg_mol", "gamma", "cstar_m_s", "Isp_vac_s", "Isp_amb_s", "Cf_vac", "eps",
              "c_e_m_s", "c_vac_m_s"):
        assert isinstance(v[k], float), k
    assert set(v["stations"]) == {"chamber", "throat", "exit"}
    assert v["stations"]["chamber"]["T_K"] == v["Tc_K"]
    assert r.provenance.engines["NASA CEA"] == "3.3.4"
    assert r.provenance.app.name and r.provenance.engines["rocketstudio"]
    assert r.credibility[0].method_id == "thermo.cea.rocket.shifting"
    assert r.credibility[0].badge == cr.VERIFIED and r.credibility[0].validation_case == "V-THERMO-10"
    src = r.credibility[0].input_sources
    assert src["fuel RP-1"].startswith("NASA CEA database") and src["of"] == "user input"
    assert state.status(p, "thermo") == "solved"
    f = tmp_path / "solved.rocketstudio"
    project_file.save(p, f)
    assert project_file.dumps(project_file.load(f)) == f.read_text(encoding="utf-8")


def test_PRP_01_input_validation_errors(fake):
    p = project_file.load(P2)
    p.modules["thermo"].inputs["pe_Pa"] = 1e5                     # eps and pe both given
    out = pipeline.solve(p, "thermo")
    assert out[-1].status == "failed" and p.results["thermo"].error.code == "BAD_INPUTS"
    assert "eps" in p.results["thermo"].error.message


def test_PRP_01_thermo_error_becomes_result_error(fake):
    p = project_file.load(P2)
    p.modules["thermo"].inputs["model"] = "frozen_throat"
    p.modules["thermo"].inputs["eps"] = 0.5
    out = pipeline.solve(p, "thermo")
    assert out[-1].status == "failed" and p.results["thermo"].error.code == "BAD_EPS"
    assert p.results["thermo"].error.field == "eps"


def test_PRP_01_frozen_throat_is_an_estimate(fake):
    p = project_file.load(P2)
    p.modules["thermo"].inputs["model"] = "frozen_throat"
    pipeline.solve(p, "thermo")
    assert p.results["thermo"].credibility[0].badge == cr.ESTIMATE


def test_SH_04_editing_thermo_input_marks_stale(fake):
    p = project_file.load(P2)
    pipeline.solve(p, "thermo")
    p.modules["thermo"].inputs["of"] = 2.7
    assert state.status(p, "thermo") == "stale"
    p.modules["thermo"].inputs["of"] = 2.6
    assert state.status(p, "thermo") == "solved"
    p.modules["thermo"].inputs["eps"] = 20                       # int vs float: same input
    assert state.status(p, "thermo") == "solved"


def test_SH_06_new_project_with_thermo():
    p = schema.new_project("x")
    assert p.project.created_utc.endswith("Z") and p.schema_version == 1
