"""T31 (FLT-12, UX-F5): what the launch replay draws is the flight: its series, its stages, its parachutes, its motors with the propellant that is left, and the attitude flown again."""

from __future__ import annotations

import copy
import math

import numpy as np
import pytest

from rocketstudio.flight import replay as R
from t17_helpers import Box
from t31_helpers import KNSB, L1, THREE, example, fins, pipeline

SOLVED: dict = {}


def flown(name):
    """The example with its flight; solved once for all tests here."""
    if name not in SOLVED:
        p = example(name)
        assert pipeline.solve(p, "flight", store=None)[-1].status == "solved"
        SOLVED[name] = (p, R.replay(p))
    return SOLVED[name]


def test_the_series_are_the_flights_own():
    p, d = flown(L1)
    v = p.results["flight"].values
    assert d["status"] == "solved" and d["t"] == v["series"]["t"]
    for k, x in d["vars"].items():
        if k in v["series"]["vars"]:
            assert x == v["series"]["vars"][k], k
    assert d["rocket"]["length_m"] > 0.3 and d["rocket"]["radius_m"] > 0.01


def test_the_attitude_flown_again_is_the_stored_one():
    p, d = flown(L1)
    a = R.attitude(R.inputs_of(p))
    e = np.array(a["e"])
    assert a["same"] is True and e.shape == (4, len(d["t"])) and np.abs((e ** 2).sum(axis=0) - 1).max() < 1e-4                 # RocketPy integrates the four numbers without scaling them
    axis = np.array([2 * (e[1] * e[3] + e[0] * e[2]), 2 * (e[2] * e[3] - e[0] * e[1]), 1 - 2 * (e[1] ** 2 + e[2] ** 2)])
    assert np.abs(np.arctan2(axis[2], np.hypot(axis[0], axis[1])) - np.array(d["vars"]["attitude"])).max() < 1e-9


def test_a_flight_that_comes_out_different_is_not_shown_as_the_same():
    p, _ = flown(L1)
    case = copy.deepcopy(R.inputs_of(p))
    s = case["series"]["vars"]
    s["altitude"] = [x * 1.001 for x in s["altitude"]]
    a = R.attitude(case)
    assert a["same"] is False and a["why"]


def test_a_parachute_opens_where_the_flight_says():
    p, d = flown(L1)
    v = p.results["flight"].values
    assert len(d["deployments"]) == len([x for x in v["deployments"]]) >= 1
    c = d["deployments"][0]
    assert 0 < c["trigger_t_s"] <= c["inflated_t_s"] < d["t"][-1] and c["diameter_m"] > 0.1


def test_the_drawn_tube_holds_the_propellant_that_is_left():
    _, d = flown(L1)
    m = d["motors"][0]
    g = d["grains"][m["grain"]]
    assert g["kind"] == "tube" and m["left"]["part"][0] == 1.0 and m["left"]["part"][-1] == pytest.approx(0.0, abs=1e-3)
    for part in (1.0, 0.75, 0.4, 0.1, 0.0):
        t = R.tube_at(g, part)
        assert t["volume_m3"] == pytest.approx(part * g["volume_m3"], rel=1e-9, abs=1e-15) and 0 <= t["port_m"] <= g["outer_m"]


def test_the_projects_own_grain_burns_as_its_motor_did():
    p, d = flown(KNSB)
    s = p.results["solid"].values
    g = next(d["grains"][m["grain"]] for m in d["motors"] if d["grains"][m["grain"]]["kind"] == "own")
    assert len(g["segments"]) >= 1
    start = sum(R.segment_at(g, k, 0.0)["volume_m3"] for k in range(len(g["segments"])))
    end = sum(R.segment_at(g, k, g["t"][-1])["volume_m3"] for k in range(len(g["segments"])))
    mid = [sum(R.segment_at(g, k, t)["volume_m3"] for k in range(len(g["segments"]))) for t in np.linspace(0, g["t"][-1], 25)]
    assert start == pytest.approx(g["volume_m3"], rel=1e-3) and end < 0.02 * start and all(b <= a * (1 + 1e-9) for a, b in zip(mid, mid[1:]))
    assert s["performance"]["burn_time_s"] <= g["t"][-1] * 1.001 if "performance" in s else True


def test_every_stage_burns_drops_and_falls():
    p, d = flown(THREE)
    v = p.results["flight"].values
    assert len(d["legs"]) == len(v["staging"]["separations"]) + 1 == 3
    gone = [len(x["gone"]) for x in d["legs"]]
    assert gone[0] == 0 and gone == sorted(gone) and gone[-1] > 0
    assert d["legs"][0]["t0_s"] == 0 and d["legs"][-1]["t1_s"] == d["t"][-1] and all(a["t1_s"] == b["t0_s"] for a, b in zip(d["legs"], d["legs"][1:]))
    lit = sorted(m["t_ignition_s"] for m in d["motors"])
    assert len(lit) >= 3 and lit[0] == 0 and lit[-1] > lit[0]
    for q in d["parts"]:
        k = int(np.argmin(np.abs(np.array(d["t"]) - q["t_s"])))
        assert q["components"] and len(q["t"]) == len(q["altitude"]) and q["t"][0] == q["t_s"] and q["altitude"][-1] == 0.0
        assert math.dist([q[c][0] for c in ("x_east", "y_north", "altitude")], [d["vars"][c][k] for c in ("x_east", "y_north", "altitude")]) < 0.05 * d["apogee_m"]       # it begins where the rocket is


def test_over_http_a_project_without_a_flight_says_so_and_an_old_flight_is_marked(tmp_path):
    from rocketstudio.io import project_file
    b = Box(tmp_path)
    try:
        assert b.req("GET", "/v1/flight/replay")[1]["status"] == "none"
        st, e = b.req("POST", "/v1/flight/replay/attitude", {})
        assert st == 409 and e["code"] == "NO_FLIGHT"
        p, _ = flown(L1)
        f = tmp_path / "l1.rocketstudio"
        f.write_text(project_file.dumps(p), encoding="utf-8")
        assert b.req("POST", "/v1/project/open", {"path": str(f)})[0] == 200
        d = b.req("GET", "/v1/flight/replay")[1]
        assert d["status"] == "solved" and "attitude" not in d and d["key"]
        j = b.job("/v1/flight/replay/attitude", {}, timeout=60)
        assert j["state"] == "done" and j["result"]["same"] is True and j["result"]["key"] == d["key"]
        assert b.req("GET", "/v1/flight/replay")[1]["attitude"]["same"] is True             # kept for the next look
        q = example(L1)
        q.modules["design"].inputs = p.modules["design"].inputs
        fins(q, 0.09)
        assert b.req("POST", "/v1/project/inputs", {"module": "design", "inputs": q.modules["design"].inputs})[0] == 200
        assert b.req("GET", "/v1/flight/replay")[1]["status"] == "stale"
        assert b.req("POST", "/v1/flight/replay/attitude", {})[1]["code"] == "FLIGHT_STALE"
    finally:
        b.stop()
