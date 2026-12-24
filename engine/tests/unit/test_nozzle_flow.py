"""UX-N2, NOZ-03, NOZ-04: quasi-1D Mach, separation screening, thrust and Isp against altitude."""

import math

import numpy as np
import pytest

from rocketstudio.nozzle import contour, flow, separation

NACA_1135 = [(1.5, 1.176, None), (2.0, 1.688, 0.1278), (3.0, 4.235, 0.02722), (4.0, 10.72, None)]


@pytest.mark.parametrize("mach,area,pressure", NACA_1135)
def test_isentropic_relations_match_the_printed_tables(mach, area, pressure):
    assert flow.area_ratio(mach, 1.4) == pytest.approx(area, rel=1e-3)
    if pressure:
        assert flow.pressure_ratio(mach, 1.4) == pytest.approx(pressure, rel=1e-3)


@pytest.mark.parametrize("g", [1.136, 1.2, 1.4])
def test_mach_from_area_inverts_on_both_branches(g):
    for m in (0.05, 0.3, 0.9, 1.0, 1.2, 2.5, 4.5):
        a = flow.area_ratio(m, g)
        assert flow.mach_from_area(a, g, supersonic=m >= 1.0) == pytest.approx(m, rel=1e-9, abs=1e-7 if m == 1.0 else 0)
    with pytest.raises(ValueError):
        flow.mach_from_area(0.9, g)


def test_UX_N2_axis_profile_passes_through_mach_one_at_the_throat():
    c = contour.build({"type": "bell", "throat_diameter_m": 0.014, "exit_diameter_m": 0.014 * math.sqrt(10.0), "bell_fraction": 0.8,
                       "inlet_diameter_m": 0.05})
    p = flow.axis_profile(c, 1.2)
    x, m = np.array(p["x_m"]), np.array(p["mach"])
    assert len(x) == len(m) == len(p["p_over_pc"]) == len(p["area_ratio"]) >= 50
    i = int(np.argmin(np.abs(x)))
    assert x[i] == 0.0 and m[i] == pytest.approx(1.0, abs=1e-9)
    assert np.all(m[:i] < 1.0) and np.all(m[i + 1:] > 1.0) and np.all(np.diff(m) > 0)
    assert m[-1] == pytest.approx(flow.mach_from_area(10.0, 1.2), rel=1e-9)
    assert p["p_over_pc"][-1] == pytest.approx(flow.pressure_ratio(m[-1], 1.2), rel=1e-12)


def test_NOZ_03_summerfield_is_pe_below_ratio_times_pa():
    assert separation.SUMMERFIELD_RATIO == 0.4
    assert separation.summerfield_separates(0.39e5, 1.0e5) is True and separation.summerfield_separates(0.40e5, 1.0e5) is False
    arr = separation.summerfield_separates(np.array([0.1e5, 0.5e5]), 1.0e5, 0.4)
    assert arr.tolist() == [True, False]
    assert separation.summerfield_separates(0.5e5, 1.0e5, 0.6) is True


@pytest.mark.parametrize("mach", [2.0, 2.5, 3.0, 4.0])
def test_NOZ_03_schmucker_ratio(mach):
    want = (1.88 * mach - 1.0) ** -0.64
    assert separation.schmucker_ratio(mach) == pytest.approx(want, rel=1e-14)
    assert separation.schmucker_separates(0.99 * want * 1e5, 1e5, mach) is True
    assert separation.schmucker_separates(1.01 * want * 1e5, 1e5, mach) is False


def test_schmucker_needs_a_supersonic_exit():
    with pytest.raises(ValueError):
        separation.schmucker_ratio(0.5)


def test_screen_rows_are_labelled_screening_estimates_with_sources():
    rows = separation.screen(pe=0.3e5, pa=1.0e5, mach=2.6)
    by = {r["criterion"]: r for r in rows}
    assert set(by) == {"summerfield", "schmucker"}
    assert by["summerfield"]["separates"] is True and by["summerfield"]["p_sep_over_pa"] == 0.4
    assert by["schmucker"]["p_sep_over_pa"] == pytest.approx((1.88 * 2.6 - 1) ** -0.64)
    for r in rows:
        assert r["badge"] == "ESTIMATE" and "screening" in r["label"].lower() and len(r["source"]) > 30
        assert r["pe_over_pa"] == pytest.approx(0.3)
    vac = separation.screen(pe=0.3e5, pa=0.0, mach=2.6)
    assert all(r["separates"] is False and r["pe_over_pa"] is None for r in vac)


@pytest.mark.parametrize("h,pa", [(0.0, 101325.0), (5000.0, 54048.0), (11000.0, 22700.0), (20000.0, 5529.3)])
def test_NOZ_04_ambient_pressure_is_the_1976_standard_atmosphere(h, pa):
    assert flow.ambient_pressure(h) == pytest.approx(pa, rel=1e-3)


def test_NOZ_04_altitude_curve():
    alt = [0.0, 5000.0, 11000.0, 20000.0, 80000.0]
    c = flow.altitude_curve(thrust_vac=1000.0, exit_area=1.25e-3, mdot=0.6, altitudes=alt)
    assert c["altitude_m"] == alt
    for h, pa, f, isp in zip(alt, c["pa_Pa"], c["thrust_N"], c["isp_s"]):
        assert pa == pytest.approx(flow.ambient_pressure(h)) and f == pytest.approx(1000.0 - pa * 1.25e-3, rel=1e-12)
        assert isp == pytest.approx(f / (0.6 * 9.80665), rel=1e-12)
    assert c["thrust_N"][-1] == pytest.approx(1000.0, rel=1e-4)                       # vacuum limit
    assert flow.altitude_curve(thrust_vac=50.0, exit_area=1.25e-3, mdot=0.6, altitudes=[0.0])["thrust_N"] == [0.0]   # never negative
