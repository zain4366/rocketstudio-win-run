"""T27: the Prandtl-Meyer function and nozzle walls by the method of characteristics (nozzle/moc.py; NOZ-01)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from rocketstudio.nozzle import moc

DEG = math.degrees


# NACA Report 1135 (1953), Table II, gamma = 7/5: Mach number, Prandtl-Meyer angle in degrees
@pytest.mark.parametrize(("mach", "angle"), [(1.5, 11.91), (2.0, 26.38), (2.5, 39.12), (3.0, 49.76), (4.0, 65.78), (5.0, 76.92)])
def test_prandtl_meyer_angle_of_the_naca_table(mach, angle):
    assert DEG(moc.prandtl_meyer(mach, 1.4)) == pytest.approx(angle, abs=0.006)


@pytest.mark.parametrize("gamma", [1.08, 1.2, 1.4, 5 / 3])
def test_the_angle_turns_back_into_its_mach_number(gamma):
    for m in (1.0, 1.0001, 1.01, 1.3, 2.0, 4.5, 9.0, 25.0):
        assert moc.mach_from_prandtl_meyer(moc.prandtl_meyer(m, gamma), gamma) == pytest.approx(m, rel=1e-9)


def test_the_angle_is_what_its_differential_equation_says():
    """d(angle)/dM = sqrt(M2 - 1) / (M (1 + (g - 1) M2 / 2)): a slope that does not come from the closed form."""
    for g, m in ((1.15, 1.7), (1.25, 3.0), (1.4, 6.0)):
        h = 1e-5 * m
        slope = (moc.prandtl_meyer(m + h, g) - moc.prandtl_meyer(m - h, g)) / (2 * h)
        assert slope == pytest.approx(math.sqrt(m * m - 1) / (m * (1 + 0.5 * (g - 1) * m * m)), rel=1e-7)


def test_what_cannot_be_is_refused():
    with pytest.raises(moc.FlowError, match="Mach"):
        moc.prandtl_meyer(0.99, 1.4)
    with pytest.raises(moc.FlowError):
        moc.mach_from_prandtl_meyer(moc.prandtl_meyer_limit(1.3), 1.3)
    with pytest.raises(moc.FlowError):
        moc.mach_from_prandtl_meyer(-0.01, 1.3)
    assert DEG(moc.prandtl_meyer_limit(1.4)) == pytest.approx(130.45, abs=0.01)


@pytest.mark.parametrize(("gamma", "mach"), [(1.2, 2.0), (1.3, 3.5), (1.4, 2.4)])
def test_minimum_length_walls_end_at_the_isentropic_area(gamma, mach):
    area = moc.area_ratio(mach, gamma)
    flat, round_ = moc.ideal(gamma, mach, plane=True), moc.ideal(gamma, mach)
    assert flat.lip == pytest.approx(area, rel=2e-3) and round_.lip ** 2 == pytest.approx(area, rel=2e-3)
    for w in (flat, round_):
        assert float(w.turn[-1, 3]) == pytest.approx(mach, rel=1e-3) and w.axis_mach == pytest.approx(mach, rel=1e-3) and abs(float(w.turn[-1, 2])) < 1e-3
        assert abs(w.mass_error) < 2e-3
    # a sharp corner in plane flow turns the stream by half the Prandtl-Meyer angle of the exit
    assert flat.throat_angle == pytest.approx(0.5 * moc.prandtl_meyer(mach, gamma), rel=1e-3)


def test_a_finer_net_gives_the_same_wall():
    a, b = moc.ideal(1.22, 3.2), moc.ideal(1.22, 3.2, lines=2 * moc.LINES)
    x = np.linspace(0.02, 0.98, 25) * min(a.length, b.length)
    assert np.max(np.abs(a.sample(x)[:, 1] - b.sample(x)[:, 1])) < 1e-3 * a.lip and a.length == pytest.approx(b.length, rel=2e-3)


def test_truncated_walls_meet_the_exit_that_is_asked_for():
    rr = math.sqrt(12.0)
    ref = (rr - 1.0) / math.tan(math.radians(15.0))
    short, long_ = moc.truncated(1.2, rr, 0.8 * ref, 0.382), moc.truncated(1.2, rr, 1.2 * ref, 0.382)
    for cut, length in ((short, 0.8 * ref), (long_, 1.2 * ref)):
        assert cut.length == pytest.approx(length, rel=1e-12) and float(cut.wall.sample(length)[0, 1]) == pytest.approx(rr, rel=1e-9)
    assert short.wall.design_mach > long_.wall.design_mach > moc._mach_of_area(12.0, 1.2)      # shorter means cut from a greater nozzle
    by_mach = moc.truncated(1.2, rr, None, 0.382, short.wall.design_mach)
    assert by_mach.length == pytest.approx(0.8 * ref, rel=1e-3)
    assert 0.9 < short.wall.thrust(short.length) / long_.wall.thrust(long_.length) < 1.0       # less thrust when shorter, and not much less


@pytest.mark.parametrize(("length", "side"), [(1.0, "short"), (60.0, "long")])
def test_a_length_that_no_ideal_contour_has_names_its_limit(length, side):
    with pytest.raises(moc.OutOfReach) as e:
        moc.truncated(1.4, 2.2, length, 0.382)
    assert e.value.side == side and e.value.length > 0
    limit = e.value.length * (1.02 if side == "short" else 0.98)
    assert moc.truncated(1.4, 2.2, limit, 0.382).length == pytest.approx(limit)


def test_a_design_mach_number_below_the_exit_is_refused():
    with pytest.raises(moc.OutOfReach) as e:
        moc.truncated(1.2, 3.0, None, 0.382, 2.0)
    assert e.value.side == "low" and e.value.mach > 2.0
