"""T29 (CFD-03, CFD-04; V-CFD-06 to 09): the exact and published answers the flows are measured against, and the places where they are measured."""

from __future__ import annotations

import json
import math
import sys

import numpy as np
import pytest

from rocketstudio.cfd_host import flow as F
from rocketstudio.cfd_host import known_flows as K
from t29_helpers import EXAMPLES

ROOT = EXAMPLES.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))


def data(case: str) -> dict:
    return json.loads((ROOT / "validation" / "cases" / case / "case.yaml").read_text(encoding="utf-8"))["data"]


@pytest.mark.parametrize("mach, angle_deg", [(1.0, 0.0), (2.0, 26.3798), (3.0, 49.7573), (5.0, 76.9202)])
def test_the_prandtl_meyer_function_is_that_of_naca_report_1135(mach, angle_deg):
    """Table II of the report, gamma 1.4."""
    assert math.degrees(float(K.prandtl_meyer(mach, 1.4))) == pytest.approx(angle_deg, abs=1e-3)
    assert float(K.mach_of_angle(math.radians(angle_deg), 1.4)) == pytest.approx(mach, abs=2e-4)


@pytest.mark.parametrize("mach, half_angle", [(1.5, 5.0), (2.0, 10.0), (2.0, 20.0), (3.0, 15.0), (4.0, 30.0)])
def test_two_solutions_of_the_cone_agree(mach, half_angle):
    """The engine's integration of Taylor and Maccoll's equation, and the check's own."""
    from verify_T29 import taylor_maccoll
    p, shock = K.cone_exact(mach, half_angle, 1.4)
    p2, shock2 = taylor_maccoll(mach, half_angle, 1.4)
    assert p == pytest.approx(p2, rel=2e-4) and shock == pytest.approx(shock2, abs=0.02) and p > 1 and shock > math.degrees(math.asin(1 / mach)) - 1e-6


def test_mccoys_fit_for_a_cone_lies_at_the_exact_value():
    """The report gives 5 % as two standard deviations; the fit was made to cones."""
    for cal, mach in ((2.0, 2.0), (3.0, 2.0), (3.0, 3.0)):
        exact = (K.cone_exact(mach, math.degrees(math.atan(0.5 / cal)), 1.4)[0] - 1) / (0.7 * mach * mach)
        assert K.head_drag(cal, mach, ogive=False) == pytest.approx(exact, rel=0.05)
    assert K.head_drag(3.0, 2.0) != K.head_drag(3.0, 2.0, ogive=False) and K.head_drag(5.0, 2.0) < K.head_drag(3.0, 2.0)


@pytest.mark.parametrize("case, make", [("V-CFD-06", K.corner), ("V-CFD-07", K.cone), ("V-CFD-08", K.culick), ("V-CFD-09", K.ogive)])
def test_a_known_flow_starts_as_a_flow(case, make):
    c = make(data(case))
    c = c[0] if isinstance(c, tuple) else c
    s = F.Solver(c)
    for _ in range(5):
        s.step()
    W = F.primitive(s.U, c.gamma)[~c.mesh.blank]
    assert np.isfinite(W).all() and (W[:, 0] > 0).all() and (W[:, 3] > 0).all()


def test_culicks_flow_is_measured_against_itself():
    """The solution put into the cells is found again: the places of the measurement are right."""
    d = data("V-CFD-08")
    c = K.culick(d)
    m = K.measure_culick(d, c, F.primitive(F.Solver(c).U, c.gamma))
    assert m["length_over_radius"] >= 5 and m["station_over_radius"] < m["length_over_radius"]
