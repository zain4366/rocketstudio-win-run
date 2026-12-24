"""T12 unit tests: extended Barrowman (AER-01, AER-06), V-AERO-01 (TIR-33), badges (PLAN 8.13)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from rocketstudio.aero import barrowman as bm, geometry as geo, module as am
from rocketstudio.design.model import component

ROOT = Path(__file__).resolve().parents[3]


def rocket(*body, ref=None):
    st = component("stage", "s", children=list(body))
    kw = {"reference": ref} if ref else {}
    return {"schema": 1, "rocket": component("rocket", "r", children=[st], **kw), "configurations": []}


def test_AER_01_tir33_worked_examples_within_half_percent_of_length():
    case = json.loads((ROOT / "validation/cases/V-AERO-01/case.yaml").read_text(encoding="utf-8"))
    rows = am.tir33_rows(case)
    assert len(rows) == 3
    for r in rows:
        assert abs(r["err_rel_length"]) <= 0.005, r
    arcon = rows[0]
    assert abs(arcon["cna_rel"]) < 0.005                    # 96.2 printed


def test_AER_01_cone_nose_cna_and_cp():
    d = rocket(component("nose_cone", "n", length_m=0.3, shape="conical", shape_param=0.0, aft_radius_m=0.05),
               component("body_tube", "b", length_m=1.0, outer_radius_m=0.05))
    a = bm.analyze(geo.build(d), 0.0, 0.0)
    assert a["cna"] == pytest.approx(2.0, rel=1e-12)
    assert a["cp_x_m"] == pytest.approx(0.2, rel=1e-6)      # 2/3 of the cone length


def test_AER_01_von_karman_cp_half_length_and_boattail_negative():
    d = rocket(component("nose_cone", "n", length_m=0.4, shape="haack", shape_param=0.0, aft_radius_m=0.05),
               component("body_tube", "b", length_m=1.0, outer_radius_m=0.05),
               component("transition", "t", length_m=0.1, shape="conical", shape_param=0.0, fore_radius_m=0.05, aft_radius_m=0.04))
    rows = {r["type"]: r for r in bm.analyze(geo.build(d), 0.3, 0.0)["rows"]}
    assert rows["nose_cone"]["cp_x"] == pytest.approx(0.2, rel=1e-4)
    assert rows["transition"]["cna"] == pytest.approx(2 * (0.04 ** 2 - 0.05 ** 2) / 0.05 ** 2, rel=1e-9)


def test_AER_01_fin_set_closed_form_and_interference():
    fins = component("trapezoid_fins", "f", fin_count=4, root_chord_m=0.1, tip_chord_m=0.05, sweep_m=0.05, span_m=0.08,
                     thickness_m=0.0)
    d = rocket(component("nose_cone", "n", length_m=0.2, aft_radius_m=0.04),
               component("body_tube", "b", length_m=0.8, outer_radius_m=0.04, children=[fins]))
    m = geo.build(d)
    f = m.fins[0]
    aref = m.ref_area
    gc = math.atan2(0.05 + 0.025 - 0.05, 0.08)
    c1 = 2 * math.pi * 0.08 ** 2 / aref / (1 + math.sqrt(1 + (math.sqrt(1 - 0.09) * 0.08 ** 2 / (f.area * math.cos(gc))) ** 2))
    assert bm.fin_cna1(f, 0.3, aref) == pytest.approx(c1, rel=1e-12)
    row = [r for r in bm.analyze(m, 0.3, 0.0)["rows"] if r["type"] == "trapezoid_fins"][0]
    assert row["cna"] == pytest.approx(c1 * 2 * (1 + 0.04 / 0.12), rel=1e-12)
    assert bm.fin_fin_factor(6) == 0.913 and bm.fin_fin_factor(12) == 0.75


def test_AER_01_two_fins_depend_on_roll_angle():
    assert bm.roll_angle_sum([0.0, math.pi], 0.0) == pytest.approx(0.0, abs=1e-30)
    assert bm.roll_angle_sum([0.0, math.pi], math.pi / 2) == pytest.approx(2.0)
    assert bm.roll_angle_sum([0.0, 2.0, 4.0], 0.3) == 1.5


def test_AER_01_cp_fraction_continuous():
    for ar in (0.8, 2.0, 5.0):
        assert bm.fin_cp_fraction(ar, 0.5) == pytest.approx(0.25)
        assert bm.fin_cp_fraction(ar, 2.0 - 1e-9) == pytest.approx(bm.fin_cp_fraction(ar, 2.0), abs=1e-6)


def test_AER_06_badges_and_regimes():
    assert bm.regime(0.79) == "subsonic" and bm.regime(0.8) == "transonic" and bm.regime(1.2) == "transonic"
    assert bm.regime(1.21) == "supersonic"
    assert bm.badge(0.3) == "VERIFIED"
    assert bm.badge(0.8) == bm.badge(1.0) == bm.badge(3.0) == "ESTIMATE"
    assert bm.badge(0.3, math.radians(11)) == "OUTSIDE VALIDATED RANGE"
    assert bm.badge(0.3, 0.0, 5.0) == "OUTSIDE VALIDATED RANGE"


def test_AER_06_warnings_named():
    fins = [component("trapezoid_fins", "f1", fin_count=3, root_chord_m=0.05, tip_chord_m=0.03, sweep_m=0.02, span_m=0.04),
            component("trapezoid_fins", "f2", fin_count=3, root_chord_m=0.05, tip_chord_m=0.03, sweep_m=0.02, span_m=0.04,
                      position={"method": "top", "offset": 0.0})]
    d = rocket(component("nose_cone", "n", length_m=0.05, aft_radius_m=0.03),
               component("body_tube", "b", length_m=0.2, outer_radius_m=0.03, children=fins))
    w = {x["code"] for x in bm.analyze(geo.build(d), 1.0, math.radians(15))["warnings"]}
    assert {"MULTIPLE_FIN_SETS", "ALPHA_ABOVE_10", "NOT_SLENDER", "ESTIMATE_TRANSONIC"} <= w


def test_AER_01_body_lift_moves_cp_forward_and_adds_cna():
    d = rocket(component("nose_cone", "n", length_m=0.2, aft_radius_m=0.03),
               component("body_tube", "b", length_m=1.2, outer_radius_m=0.03, children=[
                   component("trapezoid_fins", "f", fin_count=3, root_chord_m=0.08, tip_chord_m=0.04, sweep_m=0.04, span_m=0.06)]))
    m = geo.build(d)
    a0, a1 = bm.analyze(m, 0.3, 0.0), bm.analyze(m, 0.3, math.radians(8))
    assert a1["cna"] > a0["cna"]
    assert a1["cp_x_m"] != a0["cp_x_m"]


def test_AER_01_tube_fins_estimate():
    tubes = component("tube_fins", "t", fin_count=6, length_m=0.06, outer_radius_m=0.012)
    d = rocket(component("nose_cone", "n", length_m=0.1, aft_radius_m=0.012),
               component("body_tube", "b", length_m=0.4, outer_radius_m=0.012, children=[tubes]))
    a = bm.analyze(geo.build(d), 0.3, 0.0)
    row = [r for r in a["rows"] if r["type"] == "tube_fins"][0]
    assert row["cna"] > 2.0
    assert any(w["code"] == "TUBE_FIN_ESTIMATE" for w in a["warnings"])


def test_AER_01_freeform_sweep_matches_trapezoid():
    tr = component("trapezoid_fins", "a", root_chord_m=0.1, tip_chord_m=0.05, sweep_m=0.06, span_m=0.07)
    ff = component("freeform_fins", "b", points=[[0, 0], [0.06, 0.07], [0.11, 0.07], [0.1, 0]])
    g1, g2 = geo.fin_geometry(tr), geo.fin_geometry(ff)
    assert g2["cos_gamma_c"] == pytest.approx(g1["cos_gamma_c"], rel=1e-9)
    assert g2["mac_length"] == pytest.approx(g1["mac_length"], rel=1e-3)
