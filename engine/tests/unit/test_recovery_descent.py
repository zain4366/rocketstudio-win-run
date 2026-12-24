"""STR-04, STR-06, STR-09, STR-11, STR-12, STR-13 (T14): descent and drift layer by layer, deployment events, opening shock,
shock cord, shear pins both ways, landing energy per part (verify_T14 D1, E1, O1, C1)."""

from __future__ import annotations

import math

import pytest

from t14_helpers import compute, env_inputs, ml_inputs, rocket

EQUAL = 1e-9


def _atm(levels, elev=0.0):
    """ISA thermodynamics (exact, whatever the wind table) and the wind table's linear interpolation in u and v."""
    from rocketstudio.flight.environment import Profile
    return Profile([{"height_agl_m": h, "speed_m_s": s, "from_deg": f} for h, s, f in levels], elev)


def _devices(kind: str) -> list[dict]:
    drogue = {"id": "d", "name": "Drogue", "kind": "parachute", "cda_m2": 0.8 * math.pi * 0.3 ** 2 / 4, "diameter_m": 0.3, "cd": 0.8,
              "event": "apogee", "altitude_m": 0.0, "delay_s": 1.0}
    main = {"id": "m", "name": "Main", "kind": "parachute", "cda_m2": 0.8 * math.pi * 1.2 ** 2 / 4, "diameter_m": 1.2, "cd": 0.8,
            "event": "altitude", "altitude_m": 200.0, "delay_s": 0.0}
    if kind == "single":
        return [dict(main, event="apogee", delay_s=0.5)]
    if kind == "dual":
        return [drogue, main]
    return [dict(drogue, event="launch", delay_s=25.0), main]          # timer after launch


START = {"t_s": 20.0, "x_m": 30.0, "y_m": -10.0, "z_asl_m": 1200.0, "vx": 12.0, "vy": 5.0, "vz": 0.0, "v_est": 0.0}


@pytest.mark.parametrize("kind", ["single", "dual", "timer"])
def test_STR_12_uniform_table_equals_single_layer_and_W_times_T(kind):
    from rocketstudio.recovery import events
    one = [(0.0, 7.0, 250.0)]
    many = [(h, 7.0, 250.0) for h in (0.0, 100.0, 300.0, 600.0, 900.0, 1500.0)]
    r1 = events.descend(START, 2.0, _devices(kind), 0.004, _atm(one), 0.0, [0.0])
    rn = events.descend(START, 2.0, _devices(kind), 0.004, _atm(many), 0.0, [h for h, _, _ in many])
    for a, b in ((r1["landing"]["x_m"], rn["landing"]["x_m"]), (r1["landing"]["y_m"], rn["landing"]["y_m"]),
                 (r1["descent_time_s"], rn["descent_time_s"])):
        assert abs(a - b) <= EQUAL * max(1.0, abs(a))
    from rocketstudio.flight.atmosphere import wind_uv
    u, v = wind_uv(7.0, 250.0)
    for r in (r1, rn):
        T = r["descent_time_s"]
        dx, dy = r["wind_drift_m"]
        assert abs(dx - u * T) <= EQUAL * abs(u * T) and abs(dy - v * T) <= EQUAL * abs(v * T)
        sx = sum(L["drift_m"][0] for L in r["layers"])
        sy = sum(L["drift_m"][1] for L in r["layers"])
        assert abs(sx - dx) <= EQUAL * abs(dx) and abs(sy - dy) <= EQUAL * abs(dy)


def test_STR_12_sheared_table_uses_the_layers():
    from rocketstudio.recovery import events
    sheared = [(0.0, 3.0, 270.0), (100.0, 6.0, 260.0), (300.0, 9.0, 250.0), (600.0, 12.0, 240.0), (1000.0, 15.0, 230.0)]
    r = events.descend(START, 2.0, _devices("dual"), 0.004, _atm(sheared), 0.0, [h for h, _, _ in sheared])
    single = events.descend(START, 2.0, _devices("dual"), 0.004, _atm(sheared[:1]), 0.0, [0.0])
    dx, dy = r["wind_drift_m"]
    assert abs(sum(L["drift_m"][0] for L in r["layers"]) - dx) <= EQUAL * abs(dx)
    assert abs(sum(L["drift_m"][1] for L in r["layers"]) - dy) <= EQUAL * abs(dy)
    assert len(r["layers"]) == len(sheared)
    assert math.hypot(*r["wind_drift_m"]) > 1.5 * math.hypot(*single["wind_drift_m"])
    assert sum(L["time_s"] for L in r["layers"]) == pytest.approx(r["descent_time_s"], rel=1e-12)


def test_STR_04_events_on_their_definition():
    from rocketstudio.recovery import events
    devs = [dict(_devices("dual")[0], event="apogee", delay_s=1.5), dict(_devices("dual")[1], event="altitude", altitude_m=321.0)]
    r = events.descend(START, 2.0, devs, 0.004, _atm([(0.0, 0.0, 0.0)]), 0.0, [0.0])
    dep = {d["id"]: d for d in r["deployments"]}
    assert abs(dep["d"]["t_s"] - (START["t_s"] + 1.5)) <= 1e-6
    assert abs(dep["m"]["altitude_agl_m"] - 321.0) <= 1e-6
    # a timer after launch deploys at its time
    devs = [dict(_devices("dual")[0], event="launch", delay_s=31.25), _devices("dual")[1]]
    r = events.descend(START, 2.0, devs, 0.004, _atm([(0.0, 0.0, 0.0)]), 0.0, [0.0])
    assert abs(next(d for d in r["deployments"] if d["id"] == "d")["t_s"] - 31.25) <= 1e-6


def test_STR_04_dual_and_single_deployment_flights():
    dual = compute(rocket(dual=True, main_altitude_m=150.0))
    ev = {e["name"]: e for e in dual["events"]["devices"]}
    assert abs(ev["Drogue"]["t_s"] - dual["ascent"]["apogee_time_s"]) <= 1e-6
    assert abs(ev["Main"]["altitude_agl_m"] - 150.0) <= 1e-6
    assert dual["deployment"] == "dual"
    single = compute(rocket(dual=False))
    ev = {e["name"]: e for e in single["events"]["devices"]}
    assert abs(ev["Main"]["t_s"] - single["ascent"]["apogee_time_s"]) <= 1e-6
    assert single["deployment"] == "single"
    # timeline: launch, burnout, apogee, deployments, landing in time order
    tl = dual["events"]["timeline"]
    assert [e["kind"] for e in tl][0] == "launch" and tl[-1]["kind"] == "landing"
    assert all(a["t_s"] <= b["t_s"] for a, b in zip(tl, tl[1:]))


def test_STR_04_ejection_and_accelerometer_events():
    d = rocket(dual=True, drogue_event="ejection")
    r = compute(d, ml_inputs(d, delay=4.0))
    ev = {e["name"]: e for e in r["events"]["devices"]}
    assert abs(ev["Drogue"]["t_s"] - (r["ascent"]["burnout_time_s"] + 4.0)) <= 1e-6
    d = rocket(dual=True, drogue_event="accelerometer")
    r = compute(d)
    ev = {e["name"]: e for e in r["events"]["devices"]}
    assert abs(ev["Drogue"]["t_s"] - r["ascent"]["apogee_time_s"]) <= 0.05
    tilted = compute(d, env=env_inputs(inclination_deg=75.0))
    ev = {e["name"]: e for e in tilted["events"]["devices"]}
    ve = tilted["ascent"]["accel_v_est_apogee_m_s"]
    after = ev["Drogue"]["t_s"] > tilted["ascent"]["apogee_time_s"]
    assert after == (ve > 0)              # the estimate decides the side of apogee (ADR-014 decision 4)


def test_STR_11_zipper_flag_follows_the_limit():
    from rocketstudio.recovery import limits, safety
    r = compute(rocket(dual=False), env=env_inputs(inclination_deg=80.0))   # main at apogee: deploys at the apogee's horizontal speed
    v = r["measures"]["main_deploy_m_s"]
    assert v > 5.0
    lim = limits.resolve({"main_deploy_speed": {"max_m_s": v * 1.01}})
    c = {x["id"]: x for x in safety.evaluate(r["measures"], lim)}
    assert c["main_deploy_speed"]["verdict"] == "pass"
    lim = limits.resolve({"main_deploy_speed": {"max_m_s": v * 0.99}})
    c = {x["id"]: x for x in safety.evaluate(r["measures"], lim)}
    assert c["main_deploy_speed"]["verdict"] == "warn" and "zipper" in c["main_deploy_speed"]["why"].lower()


def test_STR_11_shock_cord_energy_sizing():
    from rocketstudio.recovery import opening
    e, fb, eps, k = 900.0, 8000.0, 0.15, 2.0
    lmin = opening.cord_min_length(e, fb, eps, k)
    assert opening.cord_peak_force(e, fb, eps, lmin) == pytest.approx(fb / k, rel=1e-12)
    assert opening.cord_peak_force(e, fb, eps, 0.9 * lmin) > fb / k


def test_STR_11_opening_rows_and_fill_time():
    r = compute(rocket(dual=True))
    for o in r["opening"]:
        assert o["force_N"] > 0 and 0 < o["x1"] <= 1.0
        if o["kind"] == "parachute":
            assert o["fill_time_s"] == pytest.approx(o["fill_n"] * o["diameter_m"] / o["speed_m_s"], rel=1e-12)


def test_STR_13_landing_energy_per_part():
    r = compute(rocket(dual=True))
    parts = r["landing"]["parts"]
    assert len(parts) >= 2
    tot = sum(p["mass_kg"] for p in parts)
    assert abs(tot - r["descent_mass_kg"]) <= 1e-9 * r["descent_mass_kg"]
    v = r["landing"]["vertical_m_s"]
    for p in parts:
        assert p["ke_J"] == pytest.approx(0.5 * p["mass_kg"] * v * v, rel=1e-12)


def test_STR_09_shear_pins_both_ways():
    from rocketstudio.recovery import shearpins
    j = shearpins.size_joint(hold_load_N=150.0, eject_force_N=1500.0, pin_N=111.2, f_min=0.74, f_max=1.38, hold_factor=2.0, sep_factor=2.0)
    assert j["feasible"] and j["count"] == j["n_min"]
    assert j["hold_margin"] >= 2.0 and j["sep_margin"] >= 2.0
    bad = shearpins.size_joint(hold_load_N=900.0, eject_force_N=800.0, pin_N=111.2, f_min=0.74, f_max=1.38, hold_factor=2.0, sep_factor=2.0)
    assert bad["feasible"] is False and bad["count"] is None and bad["why"]
    pins = shearpins.load_pins()
    assert pins and all(p.get("source") for p in pins)


def test_STR_09_STR_05_joints_in_a_flight():
    from rocketstudio.recovery import charge
    r = compute(rocket(dual=True))
    js = r["joints"]
    assert len(js) == 2
    for j in js:
        assert j["charge"]["label"] == charge.LABEL
        assert j["charge"]["bp_g"] > 0 and j["hold_load_N"] >= 0
        if j["pins"]["feasible"]:
            assert j["pins"]["hold_margin"] >= j["pins"]["hold_factor"] and j["pins"]["sep_margin"] >= j["pins"]["sep_factor"]


def test_STR_04_streamer_correlation_labelled():
    from rocketstudio.recovery import descent
    cd = descent.streamer_cd(1.0, 0.1, 0.080)
    assert cd == pytest.approx(0.034 * (0.080 + 0.025) / 0.105 * 2.0, rel=1e-12)
    r = compute(rocket(dual=True, streamer=True))
    dv = {d["name"]: d for d in r["devices"]}
    assert dv["Drogue"]["kind"] == "streamer" and dv["Drogue"]["badge"] == "ESTIMATE" and "correlation" in dv["Drogue"]["method"].lower()


def test_the_track_of_a_long_descent_reaches_the_ground(monkeypatch):
    """T23: the track used to stop at its 4000th sample, so a slow descent was drawn only part of the way down. The numbers are the same however
    many samples are kept, and a descent that fits is kept step by step as before."""
    from rocketstudio.recovery import events
    calm = _atm([(0.0, 0.0, 0.0)])
    whole = events.descend(START, 2.0, _devices("dual"), 0.004, calm, 0.0, [0.0])
    n = len(whole["trajectory"]["t_s"])
    assert 200 < n < events.TRACK_MAX
    monkeypatch.setattr(events, "TRACK_MAX", n // 5)
    thin = events.descend(START, 2.0, _devices("dual"), 0.004, calm, 0.0, [0.0])
    a, b = whole["trajectory"], thin["trajectory"]
    assert {k: v for k, v in thin.items() if k != "trajectory"} == {k: v for k, v in whole.items() if k != "trajectory"}
    assert n // 10 <= len(b["t_s"]) <= n // 5 + 1 and len({len(v) for v in b.values()}) == 1
    assert b["t_s"][0] == a["t_s"][0] and b["t_s"][-1] == a["t_s"][-1] == thin["t_land_s"] and abs(b["z_agl_m"][-1]) < 0.01
    at = {t: i for i, t in enumerate(a["t_s"])}
    assert all(b[k][j] == a[k][at[t]] for j, t in enumerate(b["t_s"]) for k in a)
