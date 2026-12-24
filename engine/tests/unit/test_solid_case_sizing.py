"""SOL-07, STR-03 (case part), SOL-01 sizing."""

import math

import pytest

from rocketstudio.solid import case, checks

CASE = {"inner_diameter_m": 0.0762, "wall_thickness_m": 0.003, "yield_strength_Pa": 276e6, "ultimate_strength_Pa": 310e6}


def test_hoop_stress_and_states():
    c = case.check(CASE, 6e6)
    assert c["hoop_stress_Pa"] == pytest.approx(6e6 * 0.0381 / 0.003)
    assert c["wall_model"] == "thin wall"
    assert c["safety_factor_yield"] == pytest.approx(276e6 / c["hoop_stress_Pa"])
    assert (case.state(2.1), case.state(1.8), case.state(1.2)) == ("ok", "below-target", "warn")
    thick = case.check(dict(CASE, wall_thickness_m=0.01), 6e6)
    assert thick["wall_model"].startswith("thick")


def test_retention_bolts_and_snap_ring():
    bolts = {"type": "bolts", "count": 8, "bolt_diameter_m": 0.006, "bolt_minor_diameter_m": 0.0048, "edge_distance_m": 0.012,
             "bolt_shear_strength_Pa": 480e6}
    r = case.check(dict(CASE, retention=bolts), 6e6)["retention"]
    F = 6e6 * math.pi * 0.0762 ** 2 / 4
    assert r["closure_force_N"] == pytest.approx(F)
    assert r["label"] == "ESTIMATE" and len(r["checks"]) == 4
    assert r["checks"][0]["stress_Pa"] == pytest.approx(F / (8 * math.pi * 0.0048 ** 2 / 4))
    ring = {"type": "snap_ring", "ring_thickness_m": 0.0015, "groove_depth_m": 0.001, "edge_distance_m": 0.01,
            "ring_shear_strength_Pa": 600e6}
    r = case.check(dict(CASE, retention=ring), 6e6)["retention"]
    assert len(r["checks"]) == 3 and r["assumed"]
    with pytest.raises(case.CaseError):
        case.check(dict(CASE, retention=dict(ring, groove_depth_m=0.004)), 6e6)


def test_case_uses_hot_curve_in_a_motor():
    m = checks.demo_motors()["BATES x3"]
    m["case"] = CASE
    v = checks.solve(m).values
    assert v["case"]["pressure_from"] == "hot"
    assert v["case"]["design_pressure_Pa"] == pytest.approx(v["hot"]["pc_max_Pa"])


def sizing_inputs(**t):
    targets = {"total_impulse_Ns": 2000.0, "burn_time_s": 2.0, "max_pc_Pa": 6.0e6, "grain_od_m": 0.070}
    targets.update(t)
    return {"mode": "sizing", "propellant": checks.demo_propellant(), "sizing": targets}


def test_sizing_meets_targets():
    out = checks.solve(sizing_inputs())
    z = out.values["sizing"]
    cmp_ = {c["target"]: c for c in z["comparison"]}
    assert abs(cmp_["total_impulse_Ns"]["deviation"]) <= 0.02
    assert abs(cmp_["burn_time_s"]["deviation"]) <= 0.05
    assert cmp_["max_pc_Pa"]["result"] <= 6.0e6
    assert cmp_["grain_od_m"]["deviation"] == 0.0
    assert z["peak_checked_at"] == "hot" and z["all_met"]
    p = z["proposal"]
    assert p["segments"] >= 1 and p["expansion_ratio"] > 1.5


def test_sizing_reports_unreachable_burn_time():
    out = checks.solve(sizing_inputs(burn_time_s=8.0))
    z = out.values["sizing"]
    assert not z["all_met"] and z["limits"]
    assert any("burn_time_s" in w for w in out.warnings)
