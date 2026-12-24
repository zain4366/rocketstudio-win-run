"""T22: add-on drag parts (AER-13), imported aero tables (AER-04), body lift at high angle (AER-09), roll from a misalignment
(AER-10) and weathercocking (AER-11). Reference values: validation/cases/V-AERO-03; tolerances as in PLAN 8.6 and verify_T22."""

import copy
import json
import math
from pathlib import Path

import pytest

from t14_helpers import rocket
from rocketstudio.aero import addons, barrowman as bm, drag as dg, dynamics as dy, extensions as ex, geometry as geo, imported as im
from rocketstudio.aero import module as am
from rocketstudio.design.model import component

ROOT = Path(__file__).resolve().parents[3]
CASE = json.loads((ROOT / "validation" / "cases" / "V-AERO-03" / "case.yaml").read_text(encoding="utf-8"))


def _cw(i: dict) -> dict:
    mm = 1e-3
    return addons.item_cw(i["kind"], i["h_mm"] * mm, i["delta_mm"] * mm, i["length_mm"] * mm,
                          i["length_mm"] * mm if i["kind"] == "camera_shroud" else 0.0,      # a wedge is all ramp
                         
                          i.get("base_fraction", 1.0), i.get("angle_deg", 90.0))


@pytest.mark.parametrize("i", CASE["items"], ids=lambda i: i["item"])
def test_AER_13_items_against_TM_1299(i):
    ref = i["C_w"] if "C_w" in i else None
    got = _cw(i)
    if ref is not None:
        assert got["C_w"] == pytest.approx(ref, rel=0.10)
    if "c_w" in i:
        assert got["c_w"] == pytest.approx(i["c_w"], rel=0.10)


@pytest.mark.parametrize("i", CASE["q_ratios"], ids=lambda i: f"{i['item']} {i['delta_mm']}")
def test_AER_13_mean_dynamic_pressure(i):
    assert addons.qbar_ratio(i["h_mm"], i["delta_mm"]) == pytest.approx(i["c_w"] / i["C_w"], rel=0.06)


def _with_addon(kind: str, **kw) -> dict:
    d = rocket()
    tube = [c for c in d["rocket"]["children"][0]["children"] if c["type"] == "body_tube"][-1]
    part = component("add_on", f"add-on {kind}", addon_kind=kind, length_m=0.1, width_m=0.03, height_m=0.02, mass_kg=0.05, **kw)
    part["position"] = {"method": "top", "offset": 0.1}
    tube["children"].append(part)
    return d


@pytest.mark.parametrize("kind", ["camera_shroud", "rail_guide", "raceway", "bracket", "fairing"])
def test_AER_13_part_adds_exactly_its_row(kind):
    base, with_ = geo.build(rocket()), geo.build(_with_addon(kind))
    for mach in (0.1, 0.3, 0.9, 1.5):
        for on in (False, True):
            a, b = dg.build_up(base, mach, None, on, None), dg.build_up(with_, mach, None, on, None)
            row = next(r for r in b["rows"] if r["type"] == "add_on")
            assert row["total"] > 0 and row.get("notes")
            assert b["cd"] - a["cd"] == pytest.approx(row["total"], abs=1e-12)


def test_AER_13_override_and_mass():
    d = _with_addon("camera_shroud")
    part = next(c for c in d["rocket"]["children"][0]["children"][-1]["children"] if c["type"] == "add_on")
    part["overrides"] = {**part["overrides"], "cd": 0.123}
    row = next(r for r in dg.build_up(geo.build(d), 0.3, None, False, None)["rows"] if r["type"] == "add_on")
    assert row["total"] == pytest.approx(0.123)
    from rocketstudio.design import massprops as mp
    assert mp.compute(_with_addon("fairing"), None)["structure"]["mass_kg"] - mp.compute(rocket(), None)["structure"]["mass_kg"] == pytest.approx(0.05)


# ----------------------------------------------------------------------------- AER-04

RAS = ("Mach,Alpha,CD Power-Off,CD Power-On,CNalpha (0 to 4 deg) (per rad),CP (0 to 4 deg)\n"
       "0.1,0,0.50,0.40,10,40\n0.1,2,0.51,0.41,10,40\n0.5,0,0.45,0.36,10.5,40.5\n0.5,2,0.46,0.37,10.5,40.5\n")


def test_AER_04_rasaero_headers():
    t = im.parse(RAS, "ras.csv")
    assert t["mach"] == [0.1, 0.5] and t["cd_off"] == [0.50, 0.45] and t["cd_on"] == [0.40, 0.36] and t["cna_per_rad"] == [10, 10.5]
    assert t["cp_m"] or t["cp_percent"]


@pytest.mark.parametrize("text,code", [("", "AERO_TABLE_EMPTY"), ("speed,Cd\n1,2\n2,3\n", "AERO_TABLE_NO_MACH"), ("Mach,foo\n0.1,2\n0.2,3\n", "AERO_TABLE_NO_CURVE"),
                                       ("Mach,Cd\n0.1,x\n0.2,3\n", "AERO_TABLE_NOT_A_NUMBER"), ("Mach,Cd\n0.1,0.4\n0.2,-3\n", "AERO_TABLE_RANGE"),
                                       ("Mach,Cd\n0.1,0.4\n0.1,0.5\n", "AERO_TABLE_DUPLICATE_MACH"), ("Mach,Cd\n0.1,0.4\n", "AERO_TABLE_TOO_FEW_ROWS")])
def test_AER_04_errors_are_named(text, code):
    with pytest.raises(im.AeroTableError) as e:
        im.parse(text, "bad.csv")
    assert e.value.code == code and e.value.fix


def test_AER_04_own_table_changes_nothing_and_cna_moves_the_cp():
    d = rocket()
    m = geo.build(d)
    csv = am.sweep(d, "mach", am.MACH_GRID)["csv"]
    t = im.parse(csv, "own.csv")
    f = im.fin_factor(m, t)
    assert max(abs(x - 1.0) for x in f["factor"]) < 1e-9
    low = im.fin_factor(m, dict(t, cna_per_rad=[0.8 * x for x in t["cna_per_rad"]]))
    assert max(low["factor"]) < 0.8                              # the body keeps its lift, so the fins lose more than 20 %


def test_AER_04_default_inputs_keep_the_result_and_its_keys():
    from rocketstudio.aero.module import AeroInputs
    assert AeroInputs.model_validate({}).model_dump() == {}


# ----------------------------------------------------------------------------- AER-09, AER-10, AER-11

def test_AER_09_small_angle_and_growth():
    m = geo.build(rocket())
    s = ex.high_alpha(m, 0.3, 0.1, 0.1)
    assert abs(s["cp_x_m"][-1] - s["cp_linear_m"]) / s["length_m"] < 0.002
    h = ex.high_alpha(m, 0.3, 30.0, 1.0)
    assert h["alpha_deg"][-1] == 30.0 and h["cp_x_m"][-1] < h["cp_x_m"][0] and all(b > a for a, b in zip(h["cn"], h["cn"][1:]))
    b = h["body"][20]
    a = math.radians(b["alpha_deg"])
    assert b["cn"] == pytest.approx(b["base_area_ratio"] * math.sin(2 * a) * math.cos(a / 2) + b["eta_cdn"] * b["planform_ratio"] * math.sin(a) ** 2)


def test_AER_10_roll_rate_is_the_equilibrium_of_the_roll_model():
    d = rocket()
    m = geo.build(d)
    assert ex.roll_rate_for(m, 0.3, 100.0, 0.0) == 0.0
    ang = math.radians(0.5)
    assert ex.roll_rate_for(m, 0.3, 100.0, ang) == pytest.approx(dy.solve_equilibrium_roll(m.fins[0], 0.3, m.ref_area, m.ref_length, 100.0, ang), rel=1e-6)
    r = ex.misalignment(d, None, None, 0.5)
    assert r["resonance"]["judged"] and len(r["rows"]) >= 10


def test_AER_11_weathercock():
    r = ex.weathercock([10, 20, 30], [0, 5], 20.0, 5.0)
    assert len(r["rows"]) == 6 and r["own"]["angle_deg"] == pytest.approx(math.degrees(math.atan(0.25)))
    assert all(x["angle_deg"] == 0 for x in r["rows"] if x["wind_m_s"] == 0)


def test_old_design_is_unchanged():
    d = rocket()
    a = am.analyze(copy.deepcopy(d))
    assert "flight_curves" not in a and all(r["type"] != "add_on" for r in a["table"]["rows"])
    assert bm.analyze(geo.build(d), 0.3)["cna"] == a["cna"]
