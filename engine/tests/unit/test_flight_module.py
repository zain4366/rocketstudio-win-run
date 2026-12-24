"""FLT-01, FLT-04, FLT-09, FLT-10, FLT-11, FLT-17 (T15): the flight module through the pipeline: the adapter gives RocketPy our
model (mass, CG, inertia, drag, wind, parachutes), the result's summary, events, series and failure modes, the 3-DOF engine,
the provider and its dependencies, stale propagation, and the rebuilt Calisto against RocketPy's own."""

from __future__ import annotations

import copy
import math

import numpy as np
import pytest

pytest.importorskip("rocketpy")

from t15_helpers import WIND, env_inputs, flight_project, fly, solve_flight, upstream  # noqa: E402


@pytest.fixture(scope="module")
def solved():
    p = flight_project()
    return p, solve_flight(p)


def test_adapter_gives_rocketpy_our_model():
    from rocketstudio.flight.environment import profile_of
    p = flight_project()
    fl, b = fly(p)
    r, info = b.rocket, b.info
    assert abs(float(r.total_mass(0)) - info["launch_mass_kg"]) / info["launch_mass_kg"] <= 1e-9
    assert abs(float(r.center_of_mass(0)) - info["launch_cg_m"]) <= 1e-6
    # RocketPy's I_11 is about the dry centre of mass (rocket + empty motor): ours moved there
    i_dry = info["launch_I11"] + info["launch_mass_kg"] * (info["launch_cg_m"] - float(r.center_of_dry_mass_position)) ** 2
    assert abs(float(r.I_11(0)) - i_dry) / i_dry <= 1e-6
    up = upstream(p)
    aero = up["aero"]
    for which, fn in (("power_off", r.power_off_drag), ("power_on", r.power_on_drag)):
        for m, c in zip(aero["drag"][which]["mach"], aero["drag"][which]["cd"]):
            assert abs(float(fn(m)) - c) <= 1e-9
    prof = profile_of(up["environment"])
    for z in [b.environment.elevation + x[0] for x in WIND]:
        u, v = prof.wind(z)
        assert abs(float(b.environment.wind_velocity_x(z)) - u) <= 1e-9 and abs(float(b.environment.wind_velocity_y(z)) - v) <= 1e-9
    rec = {d["id"]: d["cda_m2"] for d in up["recovery"]["devices"]}
    for pch in r.parachutes:
        assert abs(pch.cd_s - rec[pch.name]) / rec[pch.name] <= 1e-9


def test_summary_events_series(solved):
    p, v = solved
    sm = v["summary"]
    assert sm["apogee_agl_m"] > 100 and sm["max_speed_m_s"] > 30 and sm["rail_exit_speed_m_s"] > 10
    assert sm["main_descent_m_s"] and sm["drogue_descent_m_s"] and sm["drogue_descent_m_s"] > sm["main_descent_m_s"]
    kinds = [e["kind"] for e in v["events"]]
    assert kinds[0] == "launch" and kinds[-1] == "landing" and {"apogee", "burnout", "rail_exit", "drogue", "main", "max_q"} <= set(kinds)
    s = v["series"]
    n = len(s["t"])
    assert n > 50 and all(len(a) == n for a in s["vars"].values())
    i_ap = int(np.argmax(np.array([x if x is not None else -1 for x in s["vars"]["altitude"]])))
    assert abs(s["vars"]["altitude"][i_ap] - sm["apogee_agl_m"]) < 1.0
    assert v["network"]["attempts"] == 0 and v["rocketpy_version"]
    assert v["badge"] == ("VERIFIED" if v["summary"]["max_mach"] < 0.8 else "ESTIMATE")
    assert abs(sm["landing_distance_m"] - math.hypot(sm["landing_x_m"], sm["landing_y_m"])) < 1e-9


def test_failure_modes(solved):
    p, v = solved
    modes = {m["id"]: m for m in v["failure"]["modes"]}
    assert set(modes) == {"no_parachute", "drogue_only", "main_at_apogee", "motor_failure", "early_deployment"}
    for m in modes.values():
        for e in ("6dof", "3dof"):
            assert len(m[e]["impact_m"]) == 2 and all(math.isfinite(x) for x in m[e]["impact_m"]) and m[e]["impact_speed_m_s"] > 0, (m["id"], e, m[e])
    sm = v["summary"]
    assert modes["no_parachute"]["6dof"]["impact_speed_m_s"] > modes["drogue_only"]["6dof"]["impact_speed_m_s"] > sm["impact_speed_m_s"]
    assert modes["main_at_apogee"]["6dof"]["landing_t_s"] > sm["flight_time_s"]
    assert modes["motor_failure"]["6dof"]["apogee_agl_m"] < sm["apogee_agl_m"]
    ed = modes["early_deployment"]["6dof"]
    assert abs(ed["deploy_t_s"] - ed["set_t_s"]) <= 1.0 / ed["sampling_rate_hz"] + 1e-6


def test_single_deployment_has_no_drogue_only():
    from t14_helpers import rocket
    p = flight_project(rocket(dual=False))
    v = solve_flight(p, {"failure": {"modes": ["drogue_only"]}})
    m = v["failure"]["modes"][0]
    assert m["applies"] is False and "no drogue" in m["why"]


def test_3dof_engine(solved):
    p, v6 = solved
    p2 = copy.deepcopy(p)
    v3 = solve_flight(p2, {"engine": "3dof"})
    assert v3["engine"] == "3dof" and v3["badge"] == "ESTIMATE"
    assert abs(v3["summary"]["apogee_agl_m"] - v6["summary"]["apogee_agl_m"]) / v6["summary"]["apogee_agl_m"] < 0.05
    assert {"altitude", "x_east", "y_north", "range"} <= set(v3["series"]["vars"])


def test_provider_and_dependencies():
    from pydantic import BaseModel
    from rocketstudio.core.modules import PROVIDERS, Registry
    reg = Registry.default()
    assert "rocketstudio.flight.module" in PROVIDERS
    spec = reg.get("flight")
    assert issubclass(spec.input_model, BaseModel) and spec.solver is not None
    assert {"design", "motor_library", "aero", "environment", "recovery"} <= set(spec.depends_on)


def test_stale_motor_change_and_undo():
    from rocketstudio.core import state
    p = flight_project()
    solve_flight(p, {"failure": {"enabled": False}})
    assert state.status(p, "flight") == "solved"
    ml = copy.deepcopy(p.modules["motor_library"].inputs)
    mm = copy.deepcopy(ml)
    mm["configurations"][0]["stages"][0]["mounts"][0]["ejection_delay"] = 9.0
    p.modules["motor_library"].inputs = mm
    assert state.status(p, "flight") == "stale" and "upstream motor_library changed" in state.explain(p, "flight")
    p.modules["motor_library"].inputs = ml
    assert state.status(p, "flight") == "solved"


def test_old_flight_placeholder_inputs_keep_their_bytes():
    from rocketstudio.core.modules import Registry
    from rocketstudio.io import project_file
    from pathlib import Path
    f = Path(__file__).resolve().parents[1] / "data" / "projects" / "p4_pipeline_stale.rocketstudio"
    raw = f.read_bytes()
    assert project_file.dumps(project_file.loads(raw.decode("utf-8")), Registry.default()).encode("utf-8") == raw


def test_rebuilt_calisto_against_rocketpys_own():
    from rocketstudio.flight import rebuild
    case = rebuild.load_case("V-FLT-21")
    own = rebuild.rocketpy_own(case)
    p = rebuild.project(case)
    v = solve_flight(p, {**p.modules["flight"].inputs, "failure": {"enabled": False}})
    assert abs(v["summary"]["apogee_agl_m"] / own["apogee_agl_m"] - 1) <= 0.005
    assert abs(v["summary"]["max_speed_m_s"] / own["max_speed_m_s"] - 1) <= 0.005
    assert abs(v["margin_ours_cal"] - v["summary"]["static_margin_t0_cal"]) <= 0.1
