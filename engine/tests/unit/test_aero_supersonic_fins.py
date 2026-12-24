"""T12 unit tests: fin lift and roll damping above Mach 1 (AER-01, AER-03; V-AERO-05, FR-T12-01)."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

from rocketstudio.aero import barrowman as bm, dynamics as dy, geometry as geo, module as am
from rocketstudio.design.model import component

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "t12"))
import linear_fin_theory as lt  # noqa: E402

CASE = json.loads((ROOT / "validation/cases/V-AERO-05/case.yaml").read_text(encoding="utf-8"))


def model(fin, body_radius=0.02, nose=0.2, length=0.8):
    body = component("body_tube", "b", length_m=length, outer_radius_m=body_radius, children=[fin])
    parts = [component("nose_cone", "n", length_m=nose, aft_radius_m=body_radius), body]
    return geo.build({"schema": 1, "rocket": component("rocket", "r", children=[component("stage", "s", children=parts)]), "configurations": []})


def trapezoid(cr, ct, span, sweep, **kw):
    kw = {"fin_count": 4, **kw}
    return component("trapezoid_fins", "f", root_chord_m=cr, tip_chord_m=ct, span_m=span, sweep_m=sweep, thickness_m=0.0, **kw)


def slope(fin, mach, alpha=0.0):
    f = model(fin).fins[0]
    return bm.fin_cna1(f, mach, f.area, alpha)


def test_reference_solver_reproduces_the_closed_forms_and_the_report():
    for M in (1.5, 2.0, 3.0):
        b = math.sqrt(M * M - 1)
        assert lt.fin_slope(1.0, 1.0, 1.0, 0.0, M) == pytest.approx(4 / b * (1 - 1 / (4 * b)), rel=0.01)
        assert lt.fin_slope(1.0, 0.0, 1.0, 1.0, M) == pytest.approx(4 / b, rel=0.01)
        assert lt.shock_expansion(M, math.radians(0.01)) == pytest.approx(4 / b, rel=1e-3)
    w = CASE["wind_tunnel"]
    assert math.radians(lt.fin_slope(2.0, 1.0, 3.0, 0.5, w["mach"])) == pytest.approx(w["lift_slope_per_deg_linear_theory"], rel=0.005)


def test_AER_01_wind_tunnel_wing_at_mach_1_53():
    w = CASE["wind_tunnel"]
    ours = math.radians(slope(trapezoid(2.0, 1.0, 3.0, 0.5), w["mach"]))
    assert ours == pytest.approx(w["lift_slope_per_deg_measured"], rel=CASE["tolerance"]["wind_tunnel_rel"])


@pytest.mark.parametrize("mach", [1.5, 2.0, 3.0])
@pytest.mark.parametrize("deg", [0.5, 2.0, 5.0])
def test_AER_01_both_sides_of_the_fin_carry_lift(mach, deg):
    a = math.radians(deg)
    fin = trapezoid(0.1, 0.0, 0.1, 0.1)                      # no area behind the tip's Mach line
    assert slope(fin, mach, a) == pytest.approx(lt.shock_expansion(mach, a), rel=CASE["tolerance"]["shock_expansion_rel"])
    assert slope(fin, mach) == pytest.approx(4 / math.sqrt(mach * mach - 1), rel=1e-12)
    assert slope(fin, mach, -a) == slope(fin, mach, a)


@pytest.mark.parametrize("ar", [2.0, 3.0, 4.0])
def test_AER_01_tip_mach_cone_is_exact_for_a_rectangular_fin(ar):
    for M in (1.5, 2.0, 3.0):
        b = math.sqrt(M * M - 1)
        assert slope(trapezoid(0.1, 0.1, 0.05 * ar, 0.0), M) == pytest.approx(4 / b * (1 - 1 / (2 * ar * b)), rel=1e-4)


def test_AER_01_swept_fins_against_linear_theory_from_mach_2():
    for q in CASE["swept_linear"]["fins"]:
        g = (q["root_chord"], q["tip_chord"], q["span"], q["sweep"])
        for M in CASE["swept_linear"]["machs_judged"]:
            assert slope(trapezoid(*g), M) == pytest.approx(lt.fin_slope(*g, M, n=80), rel=CASE["tolerance"]["swept_linear_rel"]), (q["name"], M)


def test_AER_01_freeform_and_elliptical_fins_use_the_same_rule():
    tr = slope(trapezoid(0.1, 0.05, 0.07, 0.06), 2.0)
    ff = slope(component("freeform_fins", "f", fin_count=4, points=[[0, 0], [0.06, 0.07], [0.11, 0.07], [0.1, 0]]), 2.0)
    assert ff == pytest.approx(tr, rel=1e-6)
    el = slope(component("elliptical_fins", "f", fin_count=4, root_chord_m=0.1, span_m=0.08), 2.0)
    assert 0.9 * 4 / math.sqrt(3) < el <= 4 / math.sqrt(3)


def test_AER_01_slope_joins_at_both_ends_of_the_transonic_blend():
    f = model(trapezoid(0.08, 0.04, 0.06, 0.04)).fins[0]
    h = 1e-4
    for M in (bm.M_SUB, bm.M_SUP):
        lo, at, hi = (bm.fin_cna1(f, M + k * h, f.area) for k in (-1, 0, 1))
        assert (hi - at) == pytest.approx(at - lo, abs=2e-3 * h * at + 1e-6)
    vals = [bm.fin_cna1(f, 0.9 + 0.01 * i, f.area) for i in range(61)]
    assert min(vals) > 0.9 * min(vals[0], vals[-1]) and max(vals) < 1.3 * max(vals[0], vals[-1])


def test_AER_01_subsonic_values_do_not_change():
    """The correction of FR-T12-01 starts at Mach 0.9: the slope of the T12 sample fin below it, as v0.1.0 gives it."""
    f = model(trapezoid(0.08, 0.04, 0.06, 0.04)).fins[0]
    for M in (0.0, 0.3, 0.9):
        b = math.sqrt(1 - M * M)
        closed = 2 * math.pi * f.span ** 2 / f.area / (1 + math.sqrt(1 + (b * f.span ** 2 / (f.area * f.cos_gamma_c)) ** 2))
        assert bm.fin_cna1(f, M, f.area) == pytest.approx(closed, rel=1e-12)


@pytest.mark.parametrize("mach", [1.5, 2.0, 3.0])
def test_AER_03_roll_damping_and_forcing_agree_above_mach_1(mach):
    """Far from the axis every strip meets the air at the same angle omega R / v: rolling at that rate damps as much as canting the fin
    by the angle forces, if both count the same sides and the same tip."""
    v, cant = 340.0 * mach, 1e-4
    m = model(trapezoid(0.08, 0.04, 0.06, 0.04), body_radius=300.0, nose=1.0, length=2.0)
    f = m.fins[0]
    w = cant * v / (f.body_radius + f.mac_span)
    ratio = dy.roll_damping(f, mach, m.ref_area, m.ref_length, w, v) / dy.roll_forcing(f, mach, m.ref_area, m.ref_length, cant)
    assert ratio == pytest.approx(1.0, rel=1e-3)
    assert dy.roll_damping(f, mach, m.ref_area, m.ref_length, -w, v) == pytest.approx(-dy.roll_damping(f, mach, m.ref_area, m.ref_length, w, v))


def test_UX_AE1_supersonic_page_values_stay_estimates_and_name_the_source():
    fx = json.loads((ROOT / "tools/t12/sample_rocket.json").read_text(encoding="utf-8"))
    r = am.analyze(fx["design"], "cfg-1", fx["motors"], 2.0)
    assert r["badge"] == "ESTIMATE"
    # Help names the source beside its equation; the result's own list stays as it was, for T21's and T22's "as before, bit for bit"
    from rocketstudio.help import content
    page = next(p for p in content.methods_pages() if p["module"] == "aero")
    assert any("barrowman1966_fin" in b.get("refs", []) for b in page["blocks"]) and "X-721-66-162" in content.ref_text("barrowman1966_fin")
