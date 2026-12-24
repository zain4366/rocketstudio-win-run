"""T12 unit tests: Niskanen drag build-up (AER-02), power-on base drag (AER-07), roughness table."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from rocketstudio.aero import drag as dg, geometry as geo, stability as st
from rocketstudio.design.model import component

ROOT = Path(__file__).resolve().parents[3]


def rocket(cross="rounded", finish="normal", lug=True, cd_override=None):
    kids = [component("trapezoid_fins", "f", fin_count=3, root_chord_m=0.08, tip_chord_m=0.04, sweep_m=0.04, span_m=0.06,
                      thickness_m=0.003, cross_section=cross, finish=finish)]
    if lug:
        kids.append(component("launch_lug", "lug", length_m=0.04, outer_radius_m=0.0035, thickness_m=0.0005))
    mount = component("inner_tube", "mount", length_m=0.1, outer_radius_m=0.012, motor_mount={"overhang_m": 0.0},
                      position={"method": "bottom", "offset": 0.0})
    kids.append(mount)
    ov = {"cd": cd_override} if cd_override is not None else None
    body = component("body_tube", "b", length_m=0.6, outer_radius_m=0.025, finish=finish, children=kids,
                     **({"overrides": ov} if ov else {}))
    st_ = component("stage", "s", children=[component("nose_cone", "n", length_m=0.15, aft_radius_m=0.025, finish=finish), body])
    return {"schema": 1, "rocket": component("rocket", "r", children=[st_]), "configurations": []}, mount["id"]


def test_AER_02_roughness_table_cited():
    d = json.loads((ROOT / "data/aero/roughness.json").read_text(encoding="utf-8"))
    assert "Table 3.2" in d["source"] and "p. 44" in d["source"]
    assert len(d["table_3_2"]) == 10
    assert geo.finish_height("normal") == pytest.approx(60e-6)
    assert geo.finish_height("unknown-finish") == pytest.approx(60e-6)


def test_AER_02_skin_friction_closed_forms():
    assert dg.cf_turbulent(1e3) == 1.48e-2
    assert dg.cf_turbulent(1e6) == pytest.approx(1 / (1.5 * math.log(1e6) - 5.6) ** 2)
    assert dg.re_critical(60e-6, 1.0) == pytest.approx(51 * (60e-6) ** -1.039)
    cf, cr = 0.003, 0.004
    assert dg.cf_compressible(cf, cr, 0.5) == pytest.approx(0.004 * (1 - 0.025))
    assert dg.cf_compressible(cf, 0.0, 2.0) == pytest.approx(0.003 / 1.6 ** 0.58)
    # continuous through the transonic blend
    v = [dg.cf_compressible(cf, cr, m / 1000) for m in range(880, 1121)]
    assert max(abs(b - a) for a, b in zip(v, v[1:])) < 1e-3 * cr        # no step: < 0.1 % per 0.001 Mach


def test_AER_02_rougher_finish_more_friction():
    a = dg.build_up(geo.build(rocket(finish="polished")[0]), 0.3)
    b = dg.build_up(geo.build(rocket(finish="rough")[0]), 0.3)
    assert b["friction_cd"] > a["friction_cd"]


def test_AER_02_square_fins_more_pressure_drag_than_airfoil():
    sq = dg.build_up(geo.build(rocket(cross="square")[0]), 0.3)
    af = dg.build_up(geo.build(rocket(cross="airfoil")[0]), 0.3)
    assert sq["pressure_cd"] > af["pressure_cd"]


def test_AER_07_power_on_removes_motor_area_from_base():
    d, mid = rocket()
    m = geo.build(d)
    areas = st.motor_base_areas(d, m, {mid: {"launch_mass_kg": 0.1, "burnout_mass_kg": 0.05, "length_m": 0.1,
                                             "launch_cg_m": 0.05, "burnout_cg_m": 0.05, "diameter_m": 0.024}})
    assert sum(areas.values()) == pytest.approx(math.pi * 0.012 ** 2)
    for mach in (0.3, 0.9, 1.5):
        on, off = dg.build_up(m, mach, power_on=True, motor_area=areas), dg.build_up(m, mach)
        assert on["base_cd"] < off["base_cd"]
        assert off["base_cd"] - on["base_cd"] == pytest.approx(dg.base_cd(mach) * math.pi * 0.012 ** 2 / m.ref_area)
    full = {k: math.pi * 0.025 ** 2 for k in areas}
    assert dg.build_up(m, 0.3, power_on=True, motor_area=full)["base_cd"] == pytest.approx(0.0, abs=1e-15)


def test_AER_02_override_replaces_component_drag():
    m = geo.build(rocket(cd_override=0.123)[0])
    row = [r for r in dg.build_up(m, 0.3)["rows"] if r["type"] == "body_tube"][0]
    assert row["total"] == 0.123 and row["overridden"]


def test_AER_02_regime_badge_and_curve():
    m = geo.build(rocket()[0])
    c = dg.curve(m, [0.3, 0.8, 1.5])
    assert c["badge"] == ["VERIFIED", "ESTIMATE", "ESTIMATE"]
    assert all(x > 0 for x in c["cd"])


def test_AER_02_nose_pressure_pieces():
    assert dg.nose_pressure_cd("ogive", 1.0, 3.0, 0.0, 0.3) < 1e-5           # tangent ogive: smooth joint, ~0 at Mach 0.3
    fn = 3.0
    sup = 2.1 / (1 + 4 * fn * fn) + 0.5 / math.sqrt((1 + 4 * fn * fn) * 3)
    assert dg.nose_pressure_cd("conical", 0.0, fn, 0.0, 2.0) == pytest.approx(sup)
    assert dg.nose_pressure_cd("ogive", 0.5, fn, 0.0, 2.0) == pytest.approx(0.82 * sup)
    assert dg.nose_pressure_cd("conical", 0.0, 0.0, 0.0, 0.5) == pytest.approx(dg.stagnation_cd(0.5))
    # continuous at Mach 1 and 1.3
    for m0 in (1.0, 1.3):
        a, b = dg.nose_pressure_cd("conical", 0.0, fn, 0.1, m0 - 1e-7), dg.nose_pressure_cd("conical", 0.0, fn, 0.1, m0 + 1e-7)
        assert abs(a - b) < 1e-5


def test_AER_02_isa_sea_level():
    a = dg.isa(0.0)
    assert a.density == pytest.approx(1.225, rel=1e-3)
    assert a.speed_of_sound == pytest.approx(340.29, rel=1e-4)
    assert dg.isa(11000.0).temperature_K == pytest.approx(216.65)


def test_rail_button_cylinder_in_boundary_layer():
    """Rail buttons: NACA TN 2960 cylinder drag on the profile, felt through the 1/7-power boundary layer."""
    assert dg.cylinder_cd(0.0) == 1.2 and dg.cylinder_cd(1.0) == 2.1 and dg.cylinder_cd(5.0) == 1.33
    assert dg.cylinder_cd(0.25) == pytest.approx(1.235, rel=1e-12)
    parts = [(0.0, 0.002, 0.0097), (0.002, 0.0077, 0.008), (0.0077, 0.0097, 0.0097)]
    area = 0.002 * 0.0097 * 2 + 0.0057 * 0.008
    # no boundary layer: the isolated cylinder
    assert dg.protrusion_cd_area(parts, 0.0, 0.3) == pytest.approx(dg.cylinder_cd(0.3) * area, rel=1e-12)
    # a thicker layer (further aft) shields more; never more than the isolated cylinder
    a1 = dg.protrusion_cd_area(parts, 0.005, 0.3)
    a2 = dg.protrusion_cd_area(parts, 0.02, 0.3)
    assert 0 < a2 < a1 < dg.cylinder_cd(0.3) * area
    # delta = 0.37 x Re^-0.2
    assert dg.boundary_layer_thickness(1.0, 1e6) == pytest.approx(0.37 * 1e6 ** -0.2, rel=1e-12)


def test_rail_button_in_the_build_up():
    from rocketstudio.aero import geometry as geo
    d, _ = rocket(lug=False)
    body = d["rocket"]["children"][0]["children"][1]
    body["children"].append(component("rail_button", "button", position={"method": "top", "offset": 0.1}))
    m = geo.build(d)
    row = next(r for r in dg.build_up(m, 0.3)["rows"] if r["type"] == "rail_button")
    assert row["friction"] == 0.0 and 0 < row["pressure"] < 0.05
