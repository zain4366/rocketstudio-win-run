"""T27: the truncated ideal contour and the minimum-length nozzle as contours of the Nozzle page (nozzle/contour.py, module.py; NOZ-01)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from rocketstudio.nozzle import contour, module

ASK = {"throat_diameter_m": 0.04, "exit_diameter_m": 0.04 * math.sqrt(10.0), "gamma": 1.2}
OWN = {"engine": {"source": None}, "geometry": {"throat_diameter_m": 0.02, "exit_diameter_m": 0.06}, "gas": {"gamma": 1.2, "cstar_m_s": 1500.0, "pc_Pa": 4e6}}


def build(kind, **more):
    return contour.build({**ASK, "type": kind, **more})


def refused(**ask):
    with pytest.raises(contour.NozzleError) as e:
        contour.build({**ASK, **ask})
    d = e.value.as_dict()
    assert d["code"] and d["message"] and d["fix"]
    return d


@pytest.mark.parametrize("kind", ["tic", "moc"])
def test_wall_from_throat_to_exit(kind):
    c = build(kind)
    x, r = c.x[c.divergent_from:], c.r[c.divergent_from:]
    assert np.min(c.r) == pytest.approx(0.02, rel=1e-12) and r[-1] == pytest.approx(0.5 * ASK["exit_diameter_m"], rel=1e-12) and np.all(np.diff(c.x) > -1e-15) and np.all(np.diff(r) > -1e-12)
    # the stored angles are the slope of the stored points
    slope = np.degrees(np.arctan2(np.diff(r), np.diff(x))[2:])
    mid = np.degrees(0.5 * (c.angle[c.divergent_from:][1:] + c.angle[c.divergent_from:][:-1])[2:])
    assert np.max(np.abs(slope - mid)) < 0.35
    assert c.dims["design_mach"] > 1 and c.dims["gamma"] == 1.2 and c.in_table_range in (None, True) and "characteristics" in c.angles_from


def test_a_truncated_wall_beats_a_cone_of_its_length_and_a_minimum_length_one_loses_nothing():
    t, m = build("tic"), build("moc")
    cone = math.degrees(math.atan((t.r[-1] - 0.02) / t.dims["length_m"]))
    assert 0.5 * (1 + math.cos(math.radians(cone))) < t.divergence["factor"] < 1.0 and m.divergence["factor"] == pytest.approx(1.0, abs=5e-4)
    assert m.dims["length_m"] > t.dims["length_m"] and m.dims["theta_e_rad"] == pytest.approx(0.0, abs=1e-3)


def test_length_is_given_or_follows_from_a_design_mach_number():
    a = build("tic", tic_fraction=0.9)
    assert a.dims["length_m"] == pytest.approx(0.9 * a.dims["reference_cone_length_m"], rel=1e-9) and a.dims["length_fraction"] == pytest.approx(0.9)
    b = build("tic", tic_fraction=2.0, tic_design_mach=a.dims["design_mach"])
    assert b.dims["length_m"] == pytest.approx(a.dims["length_m"], rel=2e-3) and any("follows from the design Mach number" in w for w in b.warnings)


def test_a_wall_cut_before_it_turns_back_says_so():
    c = build("tic", gamma=1.1, exit_diameter_m=0.04 * math.sqrt(3.0), tic_fraction=0.4)
    assert any("never turns back" in w for w in c.warnings) and c.stations["steepest"]["x_m"] <= c.stations["exit"]["x_m"]
    assert not build("tic").warnings and build("tic").stations["steepest"]["x_m"] < build("tic").stations["exit"]["x_m"]


def test_refusals_say_why_and_what_to_do():
    assert refused(type="tic", gamma=None)["code"] == refused(type="moc", gamma=None)["code"] == "GAS_NEEDED"
    s = refused(type="tic", gamma=1.4, tic_fraction=0.4)
    assert s["code"] == "TIC_TOO_SHORT" and s["field"] == "tic_fraction" and "%" in s["fix"]
    assert refused(type="tic", tic_fraction=4.0)["code"] == "TIC_TOO_LONG"
    assert refused(type="tic", tic_design_mach=1.5)["code"] == "TIC_MACH_TOO_LOW"
    for kind in ("tic", "moc", "bell"):
        assert refused(type=kind, exit_diameter_m=0.03)["field"] == "exit_diameter_m"
    assert refused(type="moc", gamma=1.66, exit_diameter_m=0.04 * math.sqrt(200.0))["code"] == "NO_WALL"


@pytest.mark.parametrize("kind", ["tic", "moc"])
def test_module_solves_them_and_names_the_method(kind):
    out = module.solve(module.NozzleInputs.model_validate({**OWN, "contour": {"type": kind}}), {}, {}, None)
    g = out.values["geometry"]
    assert g["type"] == kind and g["design_mach"] > 1 and out.values["operating"]["thrust_vac_N"] > 0
    assert any(c.method_id == "nozzle.moc" for c in out.credibility)
    bell = module.solve(module.NozzleInputs.model_validate({**OWN, "contour": {"type": "bell"}}), {}, {}, None)
    assert not any(c.method_id == "nozzle.moc" for c in bell.credibility) and "design_mach" not in bell.values["geometry"]
