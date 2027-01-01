"""T32a: thin-fin wave drag and the bevelled fin section (AER-02, DES-03; ADR-037 decisions 1 to 4)."""

from __future__ import annotations

import copy
import math

import pytest

from rocketstudio.aero import drag as dg, geometry as geo
from rocketstudio.design import edit, fins, massprops, mesh, model
from rocketstudio.design.model import component


def rocket(section: str, **fin) -> dict:
    f = component("trapezoid_fins", "fins", fin_count=4, root_chord_m=0.12, tip_chord_m=0.06, sweep_m=0.05, span_m=0.07, thickness_m=0.004, cross_section=section, **fin)
    tube = component("body_tube", "body", length_m=0.9, outer_radius_m=0.03, children=[f])
    return {"schema": 1, "rocket": component("rocket", "r", children=[component("stage", "s", children=[component("nose_cone", "nose", length_m=0.2, aft_radius_m=0.03), tube])]), "configurations": []}


def fin_row(section: str, mach: float, **fin) -> dict:
    return next(r for r in dg.build_up(geo.build(rocket(section, **fin)), mach)["rows"] if r["type"] == "trapezoid_fins")


def test_wave_drag_is_ackerets_for_a_double_wedge():
    for t, m in ((0.03, 1.5), (0.05, 2.0), (0.06, 3.0)):
        assert dg.wave_cd(t, 4.0, m) == pytest.approx(4 * t * t / math.sqrt(m * m - 1), rel=1e-12)
    assert dg.bevel_k(1.0, 0.5) == 4.0 and dg.bevel_k(1.0, 0.1) == 20.0 and dg.bevel_k(1.0, 0.8) == 4.0


def test_wave_drag_fades_in_and_is_held_for_a_subsonic_leading_edge():
    assert dg.wave_cd(0.05, 4.0, 0.9) == 0.0 and 0 < dg.wave_cd(0.05, 4.0, 1.0) < dg.wave_cd(0.05, 4.0, 1.1)
    sweep = math.radians(70)
    assert dg.wave_cd(0.05, 4.0, 1.5, sweep) == pytest.approx(4 * 0.0025 / math.tan(sweep), rel=1e-12)
    assert dg.wave_cd(0.05, 4.0, 4.0, sweep) == dg.wave_cd(0.05, 4.0, 4.0)


def test_sharp_fins_have_far_less_supersonic_drag_than_blunt_ones():
    at = {s: fin_row(s, 2.5)["pressure"] for s in model.CROSS_SECTIONS}
    assert max(at["bevelled"], at["airfoil"]) < 0.5 * at["rounded"] and at["rounded"] < at["square"]


def test_a_longer_bevel_is_sharper():
    assert fin_row("bevelled", 2.0, bevel_length_m=0.03)["pressure"] < fin_row("bevelled", 2.0, bevel_length_m=0.01)["pressure"]


def test_bevel_is_stored_only_where_it_is_used():
    d = rocket("bevelled", bevel_length_m=0.012)
    f = d["rocket"]["children"][0]["children"][1]["children"][0]
    assert model.normalize(d["rocket"])["children"][0]["children"][1]["children"][0]["bevel_length_m"] == 0.012
    g = copy.deepcopy(f)
    g["cross_section"] = "square"
    assert "bevel_length_m" not in model.normalize(g)
    assert fins.bevel_of(g) == 0.0 and fins.bevel_of({**f, "bevel_length_m": 0.0}) == pytest.approx(0.012)


@pytest.mark.parametrize("bad", [-0.001, 11.0, "x"])
def test_a_wrong_bevel_is_refused(bad):
    f = rocket("square")["rocket"]["children"][0]["children"][1]["children"][0]
    with pytest.raises(model.DesignError):
        model.normalize({**f, "cross_section": "bevelled", "bevel_length_m": bad})


def test_bevel_in_one_edit_step_and_refused_on_other_sections():
    d = rocket("square")
    fid = d["rocket"]["children"][0]["children"][1]["children"][0]["id"]
    with pytest.raises(edit.EditError):
        edit._set_path(d["rocket"]["children"][0]["children"][1]["children"][0], "bevel_length_m", 0.01)
    c = d["rocket"]["children"][0]["children"][1]["children"][0]
    edit._set_path(c, "cross_section", "bevelled")
    edit._set_path(c, "bevel_length_m", 0.01)
    assert c["id"] == fid and c["bevel_length_m"] == 0.01


def test_volume_of_the_bevelled_plate_by_hand_and_as_a_closed_mesh():
    pl = fins.trapezoid(0.12, 0.06, 0.05, 0.07)
    v = fins.section_volume(pl, 0.004, "bevelled", bevel=0.01)
    assert v == pytest.approx(0.004 * (pl.area - 0.01 * 0.07), rel=1e-9)
    wide = fins.section_volume(pl, 0.004, "bevelled", bevel=1.0)                  # a double wedge everywhere: half the plate
    assert wide == pytest.approx(0.004 * pl.area / 2, rel=1e-6)
    c = rocket("bevelled", bevel_length_m=0.01)["rocket"]["children"][0]["children"][1]["children"][0]
    shells, notes = mesh.fin_shells(model.normalize(c), 0.03, mesh.DETAIL["fine"])
    assert not notes and sum(abs(mesh.signed_volume(m)) for m in shells) == pytest.approx(v, rel=2e-3)


def test_a_bevelled_fin_weighs_less_than_a_square_one():
    mat = {"name": "glass", "type": "bulk", "density": 1850.0, "source": "test"}
    mass = lambda s: massprops.structure({**rocket(s, material=mat), "rocket": model.normalize(rocket(s, material=mat)["rocket"])})["body"].m  # noqa: E731
    assert mass("bevelled") < mass("square")


def test_rasaero_carries_the_bevel():
    from rocketstudio.design import rasaero
    d = {"schema": 1, "rocket": model.normalize(rocket("bevelled", bevel_length_m=0.015)["rocket"]), "configurations": []}
    text = rasaero.write(d)
    raw = text["data"] if isinstance(text, dict) else text[0] if isinstance(text, tuple) else text
    raw = raw if isinstance(raw, bytes) else raw.encode()
    back = rasaero.read(raw)
    f = next(c for c in _all(back["rocket"]) if c["type"] == "trapezoid_fins")
    assert f["cross_section"] == "bevelled" and f["bevel_length_m"] == pytest.approx(0.015, abs=1e-6)


def _all(c):
    yield c
    for k in c.get("children") or []:
        yield from _all(k)
