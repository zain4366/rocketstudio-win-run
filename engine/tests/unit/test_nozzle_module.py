"""Nozzle module in the project pipeline (NOZ-01 to NOZ-05): geometry shared with the solid motor,
one separation implementation, stale graph, DXF and CSV export, ESTIMATE labels."""

import copy
import math

import pytest

from rocketstudio.core import pipeline, state
from rocketstudio.core.schema import ModuleData, new_project
from rocketstudio.io import dxf_min
from rocketstudio.nozzle import export as nexport
from rocketstudio.nozzle import module as nmod
from rocketstudio.nozzle import separation
from rocketstudio.solid import ballistics, checks


def project(motor="BATES x3", nozzle=None):
    p = new_project("t9")
    p.modules["solid"] = ModuleData(inputs=copy.deepcopy(checks.demo_motors()[motor]))
    p.modules["nozzle"] = ModuleData(inputs=nozzle or nmod.default_inputs("solid"))
    return p


def solved(motor="BATES x3", nozzle=None):
    p = project(motor, nozzle)
    outs = pipeline.solve(p, "nozzle")
    assert [o.status for o in outs] == ["solved", "solved"], [o.error for o in outs]
    return p


def test_nozzle_solves_from_the_solid_motor_and_is_an_estimate():
    p = solved()
    v = p.results["nozzle"].values
    s = p.results["solid"].values
    g = v["geometry"]
    assert v["source"] == "solid" and v["badge"] == "ESTIMATE" and v["thermo_source"] == s["source"]
    assert g["throat_diameter_m"] == 0.014 and g["area_ratio"] == pytest.approx(8.0)
    assert g["half_angle_rad"] == pytest.approx(math.radians(15.0)) and g["type"] == "conical"
    op = v["operating"]
    assert op["gamma"] == s["thermo"]["gamma"] and op["pc_Pa"] == s["nominal"]["pc_average_Pa"]
    assert op["thrust_vac_N"] == pytest.approx(s["nominal"]["total_impulse_vac_Ns"] / s["nominal"]["burn_time_s"])
    assert op["exit_mach"] > 2.0 and len(v["contour"]["x_m"]) == len(v["contour"]["r_m"]) >= 100
    assert all(c.badge == "ESTIMATE" for c in p.results["nozzle"].credibility)
    assert {c.method_id for c in p.results["nozzle"].credibility} >= {"nozzle.contour", "nozzle.screening"}


def test_one_separation_implementation():
    assert ballistics.separation is separation
    assert ballistics.SEPARATION_RATIO == separation.SUMMERFIELD_RATIO
    import inspect
    src = inspect.getsource(ballistics.simulate)
    assert "separation.summerfield_separates(" in src and "pe < separation_ratio * pa" not in src


@pytest.mark.parametrize("motor", ["BATES x3", "Finocyl", "Moon", "Rod and tube", "End burner"])
def test_summerfield_on_the_nozzle_page_equals_the_motor_flag(motor):
    p = solved(motor)
    sc = p.results["nozzle"].values["screening"]
    sep = p.results["solid"].values["nominal"]["separation"]
    assert sc["motor"]["flag"] is sep["flag"] and sc["motor"]["agrees"] is True
    assert sc["motor"]["ambient_p_Pa"] == p.results["solid"].values["nominal"]["ambient_p_Pa"]
    assert sc["ratio"] == sep["criterion_pe_over_pa"]


def test_screening_rows_cover_sea_level_and_the_chosen_altitudes():
    inp = nmod.default_inputs("solid")
    inp["altitudes_m"] = [1500.0, 4000.0]
    p = solved("Finocyl", inp)
    rows = p.results["nozzle"].values["screening"]["rows"]
    assert [r["altitude_m"] for r in rows] == [0.0, 1500.0, 4000.0]
    for r in rows:
        assert set(r["criteria"]) == {"summerfield", "schmucker"}
        for c in r["criteria"].values():
            assert c["badge"] == "ESTIMATE" and "screening" in c["label"].lower()
        assert r["expansion"] in ("over-expanded", "under-expanded", "adapted")
    assert rows[0]["pa_Pa"] == pytest.approx(101325.0, rel=1e-6) and rows[1]["pa_Pa"] < rows[0]["pa_Pa"]
    alt = p.results["nozzle"].values["altitude"]
    assert alt["altitude_m"][0] == 0.0 and alt["thrust_N"][-1] > alt["thrust_N"][0] and len(alt["isp_s"]) == len(alt["altitude_m"]) >= 20


def test_changing_the_throat_marks_motor_and_nozzle_stale_and_undo_restores():
    p = solved()
    assert state.statuses(p) == {"solid": "solved", "nozzle": "solved"}
    keep = p.modules["solid"].inputs["nozzle"]["throat_diameter_m"]
    p.modules["solid"].inputs["nozzle"]["throat_diameter_m"] = 0.015
    assert state.statuses(p) == {"solid": "stale", "nozzle": "stale"}
    assert "upstream solid changed" in state.explain(p, "nozzle")
    p.modules["solid"].inputs["nozzle"]["throat_diameter_m"] = keep
    assert state.statuses(p) == {"solid": "solved", "nozzle": "solved"}
    # the geometry is not duplicated in the nozzle inputs when the motor owns it
    assert p.modules["nozzle"].inputs.get("geometry") is None
    p.modules["nozzle"].inputs["contour"]["type"] = "bell"
    assert state.statuses(p) == {"solid": "solved", "nozzle": "stale"}


def test_standalone_nozzle_with_entered_gas():
    inp = nmod.default_inputs(None)
    assert inp["engine"]["source"] is None and inp["geometry"]["throat_diameter_m"] > 0 and inp["gas"]["gamma"] > 1
    p = new_project("alone")
    p.modules["nozzle"] = ModuleData(inputs=inp)
    assert [o.status for o in pipeline.solve(p, "nozzle")] == ["solved"]
    v = p.results["nozzle"].values
    assert v["source"] == "standalone" and v["badge"] == "ESTIMATE" and "entered" in v["thermo_source"]
    assert v["screening"]["motor"] is None and v["operating"]["thrust_vac_N"] > 0
    bad = copy.deepcopy(inp)
    bad["geometry"] = None
    p.modules["nozzle"] = ModuleData(inputs=bad)
    out = pipeline.solve(p, "nozzle")
    assert out[0].status == "failed" and out[0].error["code"] == "BAD_INPUTS"


def test_a_bell_contour_warns_that_the_motor_thrust_uses_the_cone_factor():
    inp = nmod.default_inputs("solid")
    inp["contour"].update(type="bell", bell_fraction=0.8)
    p = solved("BATES x3", inp)
    r = p.results["nozzle"]
    assert r.values["geometry"]["type"] == "bell" and r.values["geometry"]["in_table_range"] is False     # eps 8 < 10
    assert any("thrust" in w and "conical" in w for w in r.warnings)
    assert any("Table 3-4" in w for w in r.warnings)


@pytest.mark.parametrize("kind", ["conical", "bell"])
def test_NOZ_05_dxf_reread_equals_the_contour(kind):
    inp = nmod.default_inputs("solid")
    inp["contour"]["type"] = kind
    v = solved("BATES x3", inp).results["nozzle"].values
    text = nexport.to_dxf(v)
    doc = dxf_min.read(text)
    dev = nexport.reread_deviation(text, v)
    assert dev["max_deviation_m"] <= 1e-6 and dev["points"] == dev["points_reread"] == len(v["contour"]["x_m"])
    assert doc["unit_m"] == 1e-3
    pv = nexport.preview(v)
    assert pv["units"] == "mm" and pv["points"] == dev["points"] and pv["hash"] == nexport.entities_hash(nexport.entities(v))
    assert {e[0] for e in pv["entities"]} >= {"polyline", "line"}
    csv = nexport.to_csv(v)
    assert csv.splitlines()[0].startswith("#") and "x_m,r_m,wall_angle_rad" in csv
    assert len([ln for ln in csv.splitlines() if ln and not ln.startswith("#")]) == dev["points"] + 1


def test_cli_solves_the_nozzle(tmp_path):
    from rocketstudio.cli.main import main as cli_main
    from rocketstudio.io import project_file
    f = tmp_path / "p.rocketstudio"
    project_file.save(project(), f)
    assert cli_main(["solve", "nozzle", str(f), "--no-store"]) == 0
    assert project_file.load(f).results["nozzle"].status == "solved"
