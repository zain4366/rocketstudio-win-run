"""FLT-01 RocketPy adapter (T3): conventions (RQ7, PLAN 9) and the no-network guard (ADR-003).

Skipped where RocketPy is not installed (the cloud workspace), unless ROCKET_REQUIRE_ROCKETPY=1,
which tools/verify_T3.ps1 sets on the laptop so that a missing package fails loudly.
"""

import importlib.util
import os
import socket
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HAVE_RP = importlib.util.find_spec("rocketpy") is not None

if not HAVE_RP:
    if os.environ.get("ROCKET_REQUIRE_ROCKETPY") == "1":
        def test_rocketpy_installed():
            pytest.fail("ROCKET_REQUIRE_ROCKETPY=1 but 'rocketpy' is not importable")
    else:
        pytestmark = pytest.mark.skip(reason="RocketPy not installed here")

from rocketstudio.flight import cases, rocketpy_adapter as rpa  # noqa: E402

BELLA = ROOT / "validation/cases/V-FLT-01"


def _calm(case, **launch):
    case = cases.copy(case)
    case["environment"]["atmosphere"] = {"model": "standard"}
    case["launch"].update(launch)
    return case


def test_rocketpy_version_matches_pin():
    import rocketpy  # noqa: F401
    from importlib.metadata import version
    pin = [ln.split("==")[1].strip() for ln in (ROOT / "engine/requirements.txt").read_text().splitlines()
           if ln.strip().lower().startswith("rocketpy==")]
    assert pin and version("rocketpy") == pin[0]
    assert rpa.source_tag() == f"RocketPy {pin[0]}"


def test_nose_tip_axis_reproduces_notebook_mass_and_margin():
    """Our x (from nose tip, positive aft) converts to RocketPy 'nose_to_tail' with the origin at
    the nose tip; mass and static margin equal the notebook's own tail_to_nose build."""
    case = cases.load(BELLA)
    built = rpa.build(case)
    assert built.rocket.total_mass(0) == pytest.approx(19.051, abs=5e-4)        # notebook info()
    assert built.rocket.static_margin(0) == pytest.approx(2.777, abs=5e-4)      # notebook info()


@pytest.mark.parametrize("heading,axis", [(90.0, "x"), (0.0, "y")])
def test_heading_from_north_clockwise(heading, axis):
    r = rpa.run(_calm(cases.load(BELLA), inclination_deg=85.0, heading_deg=heading), terminate_on_apogee=True)
    other = "y" if axis == "x" else "x"
    assert r[f"apogee_{axis}_m"] > 5 * abs(r[f"apogee_{other}_m"])


def test_wind_from_west_is_positive_u():
    case = _calm(cases.load(BELLA), inclination_deg=90.0, heading_deg=0.0)
    case["environment"]["atmosphere"] = {"model": "layered", "levels": [
        {"z_m": 0.0, "wind_speed_m_s": 5.0, "wind_from_deg": 270.0},
        {"z_m": 5000.0, "wind_speed_m_s": 5.0, "wind_from_deg": 270.0}]}
    built = rpa.build(case)
    z = case["environment"]["elevation_m"] + 100.0
    assert built.environment.wind_velocity_x(z) == pytest.approx(5.0)
    assert built.environment.wind_velocity_y(z) == pytest.approx(0.0, abs=1e-9)
    assert built.environment.wind_direction(z) == pytest.approx(270.0)


def test_time_zero_is_ignition():
    """t = 0 is ignition: the burn starts at 0 and thrust is already up 10 ms later (thrust
    curves themselves start from zero thrust at t = 0)."""
    r = rpa.run(_calm(cases.load(BELLA)), terminate_on_apogee=True)
    assert r["burn_start_time_s"] == 0.0
    assert r["thrust_at_10ms_N"] > 0
    assert 0 < r["rail_exit_time_s"] < r["burnout_time_s"]


def test_socket_guard_blocks_and_counts():
    with rpa.NetworkGuard() as g:
        with pytest.raises(rpa.NetworkBlocked):
            socket.create_connection(("192.0.2.1", 80), timeout=0.1)   # TEST-NET-1, never routed
    assert g.attempts == 1
    with rpa.NetworkGuard() as g2:
        rpa.run(_calm(cases.load(BELLA)), terminate_on_apogee=True)
    assert g2.attempts == 0
