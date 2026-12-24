"""T16 MC-01, MC-02 (PLAN 8.9): per-run seeds from (master, index), one stream per run and parameter, the three distributions,
truncated factors, per-layer and per-device draws, and the stochastic-input table's defaults."""

from __future__ import annotations

import numpy as np

from rocketstudio.mc import params as P
from rocketstudio.mc import sampling as Sm

NOM = {"structure_mass_kg": 2.0, "length_m": 1.5}


def rows(given=None):
    return P.resolve(given or {}, NOM)


def test_run_seed_is_a_hash_of_master_and_index():
    assert Sm.run_seed(42, 0) == Sm.run_seed(42, 0)
    seeds = {Sm.run_seed(42, i) for i in range(2000)}
    assert len(seeds) == 2000
    assert Sm.run_seed(42, 7) != Sm.run_seed(43, 7)
    assert 0 <= Sm.sensor_seed(42, 7) < 2 ** 31


def test_a_run_does_not_depend_on_other_parameters_or_order():
    a = Sm.sample(rows(), 42, 17, 3, ["d1", "d2"])
    off = rows({"wind_speed": {"on": False}, "drag_scale": {"on": False}})
    b = Sm.sample(off, 42, 17, 3, ["d1", "d2"])
    for k in ("thrust_scale", "rail_heading", "chute_cd"):
        assert a[k] == b[k]
    assert "wind_speed" not in b and "drag_scale" not in b
    c = Sm.sample(rows(), 42, 17, 3, ["d2", "d1"])                        # device order does not matter
    assert a == c


def test_normal_draws_have_the_set_spread():
    r = next(x for x in rows({"rail_heading": {"sd": 3.0}}) if x["id"] == "rail_heading")
    v = np.array([Sm.draw(r, Sm.stream(42, i, "rail_heading"))[0] for i in range(4000)])
    assert abs(v.mean()) < 0.15 and abs(v.std(ddof=1) - 3.0) < 0.12


def test_uniform_and_custom():
    r = next(x for x in rows({"drag_scale": {"dist": "uniform", "half_range": 0.1}}) if x["id"] == "drag_scale")
    v = np.array([Sm.draw(r, Sm.stream(1, i, "drag_scale"))[0] for i in range(3000)])
    assert v.min() >= 0.9 and v.max() <= 1.1 and abs(v.mean() - 1.0) < 0.01
    c = next(x for x in rows({"thrust_scale": {"dist": "custom", "values": [0.95, 1.0, 1.05], "weights": [1, 2, 1]}}) if x["id"] == "thrust_scale")
    v = [Sm.draw(c, Sm.stream(1, i, "thrust_scale"))[0] for i in range(4000)]
    assert set(np.round(v, 12)) == {0.95, 1.0, 1.05}
    assert abs(v.count(1.0) / 4000 - 0.5) < 0.03
    d = next(x for x in rows({"chute_delay": {"dist": "custom", "values": [0.0, 0.5]}}) if x["id"] == "chute_delay")
    assert {Sm.draw(d, Sm.stream(2, i, "chute_delay"))[0] for i in range(200)} == {0.0, 0.5}


def test_factors_never_reach_zero():
    r = next(x for x in rows({"drag_scale": {"sd": 2.0}}) if x["id"] == "drag_scale")
    vals = [Sm.draw(r, Sm.stream(5, i, "drag_scale")) for i in range(500)]
    assert all(v > P.SCALE_MIN for v, _ in vals) and sum(n for _, n in vals) > 0


def test_per_layer_and_per_device():
    s = Sm.sample(rows({"wind_speed": {"mode": "per_layer"}}), 42, 3, 4, ["a", "b", "c"])
    assert isinstance(s["wind_speed"], list) and len(s["wind_speed"]) == 4 and len(set(s["wind_speed"])) == 4
    assert isinstance(s["wind_direction"], float)
    assert sorted(s["chute_cd"]) == ["a", "b", "c"] and len(set(s["chute_cd"].values())) == 3


def test_defaults_resolve_relative_spreads():
    r = {x["id"]: x for x in rows()}
    assert r["structure_mass"]["sd"] == 0.02 * 2.0 and "2 %" in r["structure_mass"]["sd_rule"]
    assert r["structure_cg"]["sd"] == 0.005 * 1.5
    assert r["fin_cant"]["on"] is False and r["wind_speed"]["mode"] == "scale"
    assert P.spread_text(r["drag_scale"]) == "sd 5 %" and P.spread_text(r["rail_heading"]) == "sd 2 deg"
    u = {x["id"]: x for x in rows({"rail_heading": {"dist": "uniform"}})}["rail_heading"]
    assert abs(u["half_range"] - 2.0 * 3 ** 0.5) < 1e-12                   # a uniform with the same sigma


def test_rail_and_launch_heading_are_one_parameter():
    assert "rail_heading" in P.SPECS and "launch_heading" not in P.SPECS
    assert "Launch heading" in P.SPECS["rail_heading"]["label"]
