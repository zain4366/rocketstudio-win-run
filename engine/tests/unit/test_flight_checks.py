"""FLT-09 colouring, FLT-15 warnings, FLT-18 ceiling (T15): evaluated against the SET-09 limits when read (no RocketPy needed:
synthetic flight values)."""

from __future__ import annotations

import math

import numpy as np

from rocketstudio.flight import checks
from rocketstudio.recovery import limits


def values(mach_peak=0.5, alpha_peak=0.05, margin_min=1.6, rail=22.0, deploy_t=12.0, deploy_v=15.0, apogee=900.0):
    t = np.linspace(0.0, 60.0, 601)
    t_ap = 11.0
    mach = np.where(t < t_ap, mach_peak * np.sin(np.pi * t / t_ap), 0.05)
    alpha = np.where((t > 0.5) & (t < t_ap), alpha_peak, 0.0)
    alpha = np.where(t > t_ap - 0.3, np.radians(80.0), alpha)      # nose-over near apogee at low q: never a warning
    marg = np.where(t < t_ap, margin_min + 0.05 * t, 2.0)
    return {"summary": {"apogee_agl_m": apogee, "apogee_t_s": t_ap, "rail_exit_t_s": 0.2, "burnout_t_s": 1.5, "rail_exit_speed_m_s": rail},
            "series": {"t": t.tolist(), "vars": {"mach": mach.tolist(), "alpha": alpha.tolist(), "stability_margin": marg.tolist(),
                                                 "dynamic_pressure": (5e4 * mach * mach).tolist()}},
            "deployments": [{"name": "Drogue", "trigger_t_s": deploy_t, "inflated_t_s": deploy_t, "speed_m_s": deploy_v}],
            "events": [{"t_s": 0.0, "kind": "launch", "label": "Lift-off"}, {"t_s": t_ap, "kind": "apogee", "label": "Apogee"}],
            "measures": {"margin_cal": margin_min, "rail_exit_m_s": rail, "max_mach": mach_peak, "apogee_m": apogee}}


def kinds(v, lim=None, env=None):
    lim = lim or limits.resolve(None)
    c = checks.ceiling(v, env, lim)
    return {w["kind"]: w for w in checks.warnings(v, lim, c)}


def test_benign_flight_raises_nothing():
    assert kinds(values()) == {}


def test_each_warning_kind_with_its_time():
    lim = limits.resolve(None)
    w = kinds(values(mach_peak=0.9))
    assert "mach" in w and 0.0 < w["mach"]["t_s"] < 11.0
    w = kinds(values(deploy_t=1.0))
    assert w["deploy_under_thrust"]["t_s"] == 1.0
    w = kinds(values(alpha_peak=math.radians(12.0)))
    assert "high_alpha" in w and "tumbling" not in w
    w = kinds(values(alpha_peak=math.radians(95.0)))
    assert "tumbling" in w
    w = kinds(values(deploy_v=45.0))
    assert w["recovery_speed"]["value"] == 45.0
    w = kinds(values(rail=12.0))
    assert w["rail_exit"]["t_s"] == 0.2 and w["rail_exit"]["limit"] == lim["rail_exit"]["min_m_s"]
    w = kinds(values(margin_min=0.8))
    assert "stability" in w and w["stability"]["t_s"] >= 0.2
    w = kinds(values(apogee=900.0), env={"site": {"ceiling_agl_m": 800.0}})
    assert w["ceiling"]["t_s"] == 11.0


def test_limits_move_the_warnings():
    v = values(mach_peak=0.7)
    lim = limits.resolve({"max_mach": {"warn_above": 0.6}})
    assert "mach" in kinds(v, lim) and "mach" not in kinds(v)
    lim = limits.resolve({"rail_exit": {"enabled": False}})
    assert "rail_exit" not in kinds(values(rail=12.0), lim)


def test_ceiling_site_then_limit_and_mc_na():
    lim = limits.resolve(None)
    c = checks.ceiling(values(apogee=900.0), None, lim)
    assert c["verdict"] == "na" and c["mc_3sigma"].startswith("n/a")
    lim = limits.resolve({"altitude_ceiling": {"max_m": 1000.0}})
    c = checks.ceiling(values(apogee=900.0), None, lim)
    assert (c["source"], c["verdict"]) == ("limit", "pass")
    c = checks.ceiling(values(apogee=900.0), {"site": {"ceiling_agl_m": 850.0}}, lim)
    assert (c["source"], c["verdict"]) == ("site", "warn")
    lim = limits.resolve({"altitude_ceiling": {"enabled": False, "max_m": 10.0}})
    assert checks.ceiling(values(), None, lim)["verdict"] == "off"


def test_cards_use_the_ceiling_in_force():
    lim = limits.resolve(None)
    v = values(apogee=900.0)
    c = checks.ceiling(v, {"site": {"ceiling_agl_m": 850.0}}, lim)
    row = next(r for r in checks.cards(v, lim, c) if r["id"] == "altitude_ceiling")
    assert row["verdict"] == "warn"


def test_markers_hold_events_and_warnings():
    v = values(mach_peak=0.9)
    w = checks.warnings(v, limits.resolve(None))
    m = checks.markers(v, w)
    assert {x["type"] for x in m} == {"event", "warning"} and m == sorted(m, key=lambda x: x["t_s"])
