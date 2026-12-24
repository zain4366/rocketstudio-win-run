"""T8 carry-over from T7: with a solid motor in the project, the loss inputs that belong to the
motor (throat, mean throat, half angle, burn time, L*) come from the project, not the page."""

import pytest

from rocketstudio.solid import checks
from t6_helpers import req, start, stop
from t7_helpers import THERMO_INPUTS, DownEngines, wait_job


@pytest.fixture()
def down(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, eng = start(tmp_path, engines=DownEngines())
    yield httpd.server_port, sc, eng
    stop(httpd)


def solve(port, module):
    st, body = req(port, "POST", "/v1/project/solve", {"module": module})
    assert st == 202, body
    return wait_job(port, body["job_id"])


PAGE = {"divergence": {"half_angle_rad": 0.5}, "boundary_layer": {"throat_diameter_m": 0.3, "time_s": 99.0},
        "two_phase": {"lstar_m": 50.0, "throat_diameter_m": 0.3, "condensed_mol_per_100g": 0.0},
        "erosion": {"throat_diameter_m": 0.3, "throat_diameter_mean_m": 0.3}}


def test_loss_inputs_come_from_the_solid_motor(down):
    port, _, _ = down
    assert req(port, "POST", "/v1/project/new", {"name": "t8"})[0] == 200
    assert req(port, "POST", "/v1/project/inputs", {"module": "thermo", "inputs": THERMO_INPUTS})[0] == 200
    assert solve(port, "thermo")["state"] == "done"
    st, li = req(port, "GET", "/v1/propellants/loss-inputs")
    assert st == 200 and li == {"from": "page"}
    st, out = req(port, "POST", "/v1/propellants/losses", {"inputs": PAGE})
    assert st == 200 and out["loss_inputs_from"] == "page"
    page_div = next(r for r in out["rows"] if r["id"] == "divergence")["fraction"]

    motor = checks.demo_motors()["BATES x3"]
    st, body = req(port, "POST", "/v1/project/inputs", {"module": "solid", "inputs": motor})
    assert st == 200, body
    st, li = req(port, "GET", "/v1/propellants/loss-inputs")
    assert li["from"] == "project" and li["throat_diameter_m"] == 0.014 and li["time_s"] is None
    job = solve(port, "solid")
    assert job["state"] == "done", job
    st, li = req(port, "GET", "/v1/propellants/loss-inputs")
    assert li["time_s"] > 0 and li["lstar_m"] > 0 and li["stale"] is False
    st, out = req(port, "POST", "/v1/propellants/losses", {"inputs": PAGE})
    assert st == 200 and out["loss_inputs_from"] == "project"
    used = out["loss_inputs_project"]
    assert used["boundary_layer.throat_diameter_m"] == 0.014 and used["boundary_layer.time_s"] == pytest.approx(li["time_s"])
    assert used["divergence.half_angle_rad"] == pytest.approx(0.2617993877991494)
    div = next(r for r in out["rows"] if r["id"] == "divergence")["fraction"]
    assert div < page_div                                  # 15 degrees from the motor, not 0.5 rad from the page
    assert "solid motor" in out["credibility"]["input_sources"]["loss inputs"]
    # a throat change makes the motor result stale and the route says so
    req(port, "POST", "/v1/project/inputs", {"module": "solid", "set": {"nozzle.throat_diameter_m": 0.015}})
    st, li = req(port, "GET", "/v1/propellants/loss-inputs")
    assert li["stale"] is True and li["throat_diameter_m"] == 0.015
