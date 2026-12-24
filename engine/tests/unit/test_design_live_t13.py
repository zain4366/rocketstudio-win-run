"""T13: the Designer's live numbers (DES-09, DES-10, QA-04): equal to the engine functions called directly; quick mode;
stability colours; mount links (ADR-011 decision 8); newest-wins cancel; the vectorised fin strips equal the loop they
replace bit for bit (aero.geometry._chords)."""

from __future__ import annotations

import copy
import math

import numpy as np
import pytest

from rocketstudio.design import edit, live, mounts
from t13_helpers import big, live_values, ml_inputs, reference_live, rel, two_stage

KEYS = ("mass_kg", "cg_x_m", "cp_x_m", "cna", "margin_cal", "margin_pct_length", "apogee_m")


def _vals(design, keys=("generic-h",)):
    return mounts.solved_configurations(ml_inputs(design, keys))


@pytest.mark.parametrize("make", [edit.starter, two_stage, big])
def test_DES_09_live_equals_the_engine(make):
    d = make()
    ml = _vals(d, ("generic-h",) * len(mounts.mount_components(d)) if len(mounts.mount_components(d)) <= 1 else ("generic-h", "generic-j"))
    r = live.compute(d, ml)
    ref = reference_live(d, ml)
    got = live_values(r)
    for k in KEYS:
        assert rel(got[k], ref[k]) <= 1e-12, (k, got[k], ref[k])
    assert r["apogee"]["attitude"] == "velocity" and r["apogee"]["apogee_m"] > 0


def test_DES_09_without_motor_no_apogee_and_says_why():
    d = edit.starter()
    r = live.compute(d, None)
    assert r["apogee"] is None and "choose a motor" in r["apogee_why"]
    ref = reference_live(d, None)
    assert rel(r["margin_cal"], ref["margin_cal"]) <= 1e-12
    assert r["stability_note"]


def test_DES_10_quick_mode():
    d = edit.starter()
    d["quick"] = {"enabled": True, "mass_kg": 0.9, "diameter_m": 0.06, "cd": 0.45}
    ml = _vals(d)
    r = live.compute(d, ml)
    assert r["mode"] == "quick" and r["margin_cal"] is None and r["stability_status"] == "na"
    from rocketstudio.flight.fast3dof import Fast3DofInput, simulate
    m = ml["configurations"][0]["stages"][0]["mounts"][0]
    th = m["thrust_curve"]
    inp = Fast3DofInput(dry_mass_kg=0.9 + m["total_mass_kg"] - m["propellant_mass_kg"], propellant_mass_kg=m["propellant_mass_kg"],
                        thrust_time_s=[p[0] for p in th], thrust_N=[p[1] for p in th], reference_area_m2=math.pi * 0.06 ** 2 / 4,
                        cd_mach=[0.0, 5.0], cd_power_off=[0.45, 0.45], cd_power_on=[0.45, 0.45], rail_length_m=1.0, inclination_deg=90.0,
                        heading_deg=0.0, elevation_m=0.0, attitude="velocity")
    assert rel(r["apogee"]["apogee_m"], simulate(inp).apogee_agl_m) <= 1e-12


@pytest.mark.parametrize("m,want", [(None, "na"), (-0.2, "red"), (0.5, "amber"), (1.0, "green"), (2.9, "green"), (3.5, "amber")])
def test_UX_RD3_stability_colours(m, want):
    assert live.stability_status(m) == want


def test_mounts_link_by_component_id_and_warn_unknown():
    d = edit.starter()
    mid = mounts.mount_components(d)[0]["id"]
    linked = mounts.link(d, _vals(d))
    assert list(linked["motors"]) == [mid] and linked["linked"][0]["designation"] == "GEN-H" and not linked["warnings"]
    bad = mounts.link(d, mounts.solved_configurations(ml_inputs(d, names=["no-such-part"])))
    assert not bad["motors"] and any("no-such-part" in w and "no motor mount" in w for w in bad["warnings"])
    unnamed = mounts.link(d, mounts.solved_configurations(ml_inputs(d, names=[""])))
    assert list(unnamed["motors"]) == [mid]                       # the only mount takes an unnamed motor


def test_QA_04_newest_wins_cancel_stops_between_stages():
    d = edit.starter()
    calls = []
    r = live.compute(d, _vals(d), lambda: calls.append(1) or True)
    assert r is None and len(calls) == 1


def test_QA_04_live_compute_fits_the_budget_on_200_components():
    d = big()
    live.compute(d, None)
    r = live.compute(d, _vals(d, ("generic-h", "generic-j")))
    assert r["components"] if "components" in r else True
    assert sum(1 for _ in mounts.mount_components(d)) == 2
    assert max(r["timing_ms"].values()) < 200.0


def _chords_loop(outline, span, n=1000):
    """aero.geometry._chords as it was before T13 (the reference of the vectorised version)."""
    p = np.asarray(outline, dtype=float)
    if span <= 0 or len(p) < 3:
        return np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0)
    ys = (np.arange(n) + 0.5) * span / n
    xle, cfill, ctrue = np.zeros(n), np.zeros(n), np.zeros(n)
    q = np.roll(p, -1, axis=0)
    for i, y in enumerate(ys):
        xs = []
        for (x0, y0), (x1, y1) in zip(p, q):
            if (y0 <= y < y1) or (y1 <= y < y0):
                xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
        if len(xs) < 2:
            continue
        xs.sort()
        xle[i] = xs[0]
        cfill[i] = xs[-1] - xs[0]
        ctrue[i] = sum(xs[k + 1] - xs[k] for k in range(0, len(xs) - 1, 2))
    return ys, xle, cfill, ctrue


@pytest.mark.parametrize("outline", [
    "trapezoid", "elliptical", [[0, 0], [0.02, 0.05], [0.04, 0.02], [0.06, 0.05], [0.08, 0]],
    [[0, 0], [0.01, 0.04], [0.05, 0.04], [0.03, 0.02], [0.07, 0.0]], [[0, 0], [0, 0.05], [0.05, 0.05], [0.08, 0]],
    [[0, 0], [0.02, 0.05], [0.05, 0.0], [0.07, 0.05], [0.1, 0.0]]])
def test_AER_01_vectorised_fin_strips_equal_the_loop_bit_for_bit(outline):
    from rocketstudio.aero.geometry import _chords
    from rocketstudio.design import fins
    o = {"trapezoid": lambda: fins.trapezoid(0.1, 0.05, 0.03, 0.06).outline, "elliptical": lambda: fins.elliptical(0.12, 0.05).outline}
    o = o[outline]() if isinstance(outline, str) else outline
    span = max(p[1] for p in o)
    for a, b in zip(_chords_loop(o, span), _chords(o, span)):
        assert np.array_equal(a, b)


def test_ADR013_d20_curve_pair_equals_two_curves_bit_for_bit():
    from rocketstudio.aero import drag as dg, geometry as geo, stability as st
    from rocketstudio.aero.module import MACH_GRID
    for d, names in ((edit.starter(), ("generic-h",)), (big(), ("generic-h", "generic-j"))):
        motors = mounts.link(d, _vals(d, names))["motors"]
        m = geo.build(d)
        areas = st.motor_base_areas(d, m, motors)
        assert areas
        air = dg.isa(0.0)
        off, on = dg.curve_pair(m, MACH_GRID, air, areas)
        assert off == dg.curve(m, MACH_GRID, air)
        assert on == dg.curve(m, MACH_GRID, air, True, areas)
        for mach in (0.1, 0.3, 0.95, 2.0):
            a, b = dg.build_up_pair(m, mach, air, areas)
            assert a == dg.build_up(m, mach, air) and b == dg.build_up(m, mach, air, True, areas)
            assert list(a["rows"][0]) == ["id", "name", "type", "friction", "pressure", "base", "override", "total"]


def test_ADR013_d20_clone_equals_deepcopy():
    import copy
    from rocketstudio.design import model
    for d in (edit.starter(), big(), two_stage()):
        c = model.clone(d)
        assert c == copy.deepcopy(d) and c is not d and c["rocket"] is not d["rocket"]
        c["rocket"]["children"][0]["name"] = "changed"
        assert d["rocket"]["children"][0]["name"] != "changed"
    t = {"a": (1, [2, 3]), "b": [{"c": None}]}
    c = model.clone(t)
    assert c == t and c["a"][1] is not t["a"][1] and c["b"][0] is not t["b"][0]
