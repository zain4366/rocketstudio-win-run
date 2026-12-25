"""T17 Simple mode (UX-C19, CERT-07): the wizard's state is an aggregator over the existing modules (no second copy of any
calculation): its stability, motor, parachute and flight numbers are the module routes' numbers, and its next step follows them."""

from __future__ import annotations

import base64

import pytest

from t17_helpers import Box, solve_all, starter


@pytest.fixture()
def box(tmp_path):
    b = Box(tmp_path)
    yield b
    b.stop()


def test_empty_project_starts_at_rocket(box):
    box.req("POST", "/v1/project/new", {"name": "empty"})
    st, s = box.req("GET", "/v1/simple/state")
    assert st == 200 and s["next"] == "rocket" and s["steps"] == ["rocket", "stability", "motor", "parachute", "flight_card"]


def test_numbers_are_the_modules_numbers(box):
    starter(box, "simple")
    solve_all(box, solid=False)
    box.sc.session.set_fly_day("card", {"flyer": "T. Flyer", "member_number": "1", "site_name": "Field"})
    box.req("POST", "/v1/cert/select", {"org": "NAR", "level": "L1"})
    st, s = box.req("GET", "/v1/simple/state")
    st, live = box.req("POST", "/v1/design/live", {})
    assert s["stability"]["margin_cal"] == live["margin_cal"] and s["stability"]["cg_x_m"] == live["cg_x_m"]
    assert s["motor"]["designations"] == live["motor"]["designations"]
    st, rec = box.req("GET", "/v1/recovery/state")
    assert s["parachute"]["main_descent_m_s"] == rec["result"]["descent"]["main_rate_m_s"]
    st, fl = box.req("GET", "/v1/flight/state")
    assert s["flight_card"]["apogee_agl_m"] == fl["result"]["summary"]["apogee_agl_m"]
    assert s["next"] is None and s["flight_card"]["missing"] == []


def test_ork_start(box):
    from test_api_design_t13 import GEN_XML
    from test_design_ork_presets import ork_bytes
    box.req("POST", "/v1/project/new", {"name": "ork"})
    st, r = box.req("POST", "/v1/design/import", {"name": "simple.ork", "base64": base64.b64encode(ork_bytes(GEN_XML)).decode()})
    assert st == 200, r
    st, s = box.req("GET", "/v1/simple/state")
    assert s["rocket"]["done"] and s["rocket"]["source"] == "ork"


def test_no_simple_math():
    """The aggregator imports module routes only: no numpy, no formula of its own."""
    import inspect
    from rocketstudio.api import t17_simple
    src = inspect.getsource(t17_simple)
    assert "import numpy" not in src and "math." not in src and "**" not in src


def test_parachute_left_closed_is_not_done(box):
    """The kit's parachute at the motor's ejection charge with a plugged motor stays closed: the step is not done and says why."""
    box.req("POST", "/v1/project/new", {"name": "closed"})
    st, s = box.req("POST", "/v1/design/new", {"kind": "starter"})
    box.req("POST", "/v1/design/motor", {"mount_id": s["mounts"][0]["id"], "key": "generic:generic-h"})
    assert box.job("/v1/recovery/solve")["state"] == "done"
    st, s = box.req("GET", "/v1/simple/state")
    p = s["parachute"]
    assert p["status"] == "solved" and p["done"] is False and p["main_descent_m_s"] is None
    assert any("left closed" in w for w in p["warnings"])
    assert s["next"] in ("parachute", "rocket", "stability", "motor")


def test_the_parachute_step_knows_the_parachute_before_it_is_solved(box):
    """The step sizes the parachute and has the button that solves it: it must not say that the rocket has none (T17 until v0.5)."""
    starter(box, "simple")
    st, s = box.req("GET", "/v1/simple/state")
    st, rec = box.req("GET", "/v1/recovery/state")
    assert rec["result"] is None and rec["devices"]
    assert [d["id"] for d in s["parachute"]["devices"]] == [d["id"] for d in rec["devices"]] and s["parachute"]["devices"][0]["diameter_m"] > 0
    assert s["parachute"]["done"] is False and s["parachute"]["verdict"] is None and s["parachute"]["why"] is None
