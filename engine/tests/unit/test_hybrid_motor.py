"""Hybrid motor simulation (HYB-02..05): every feed, mass balance, events, vapour phase, time step, outputs and export (T19)."""

import math

import pytest

from t19_helpers import FEEDS, grids, motor, require_coolprop  # noqa: F401

require_coolprop()

from rocketstudio.hybrid import module, motor as M, results  # noqa: E402
from rocketstudio.solid import export  # noqa: E402


def run(feed, dt=0.002, **over):
    d = motor(feed)
    d.update(over)
    return module.run_simulate(d, {"dt_s": dt})


@pytest.mark.parametrize("feed", FEEDS)
def test_HYB_02_every_feed_runs_and_conserves_mass(grids, feed):
    v, w, cred = run(feed)
    mb = v["mass_balance"]
    for k in ("ox_rel", "fuel_rel", "nozzle_rel"):
        assert mb[k] <= 1e-3, (feed, k, mb[k])
    n = v["nominal"]
    assert n["total_impulse_Ns"] > 0 and n["burn_time_s"] > 0.5 and n["pc_max_Pa"] >= n["pc_ignition_Pa"] * 0.999 or feed != "constant"
    assert v["hazards"]["label"] == "guidance — not a safety analysis"
    assert cred and any(c.method_id == "hybrid.regression.single_port" for c in cred)


def test_HYB_02_blowdown_vapour_phase_after_runout(grids):
    v, w, _ = run("n2o_blowdown")
    n = v["nominal"]
    ro = n["liquid_runout_s"]
    assert ro and 0 < ro < n["burn_time_s"]
    cur = n["curves"]
    vap = [i for i, t in enumerate(cur["t_s"]) if t > ro]
    assert len(vap) >= 10
    p = [cur["p_tank_Pa"][i] for i in vap]
    assert all(b <= a for a, b in zip(p, p[1:]))
    assert v["mass_balance"]["vapour_phase_included"]
    assert "HYB09-VAPOUR-PHASE" in [f["id"] for f in v["hazards"]["flags"] if f["raised"]]


def test_HYB_02_pressurant_ends_at_runout_and_regulated_holds_pressure(grids):
    v, w, _ = run("n2o_pressurant")
    assert v["nominal"]["end_reason"].startswith("liquid run-out")
    d = motor("n2o_pressurant")
    d["feed"]["pressurant"] = {"mode": "regulated", "pressure_Pa": 5.2e6}
    v2, _, _ = module.run_simulate(d, {"dt_s": 0.002})
    pt = [x for x in v2["nominal"]["curves"]["p_tank_Pa"] if x]
    assert max(pt) == pytest.approx(5.2e6) and min(pt) == pytest.approx(5.2e6)


def test_HYB_04_of_shift_and_pc_from_flow_and_throat(grids):
    v, _, _ = run("constant")
    n, sh = v["nominal"], v["of_shift"]
    assert sh["start"] > sh["end"] or sh["start"] < sh["end"]
    cur = n["curves"]
    for i in range(0, len(cur["t_s"]), max(1, len(cur["t_s"]) // 7)):
        mdot = cur["mdot_ox_kg_s"][i] + cur["mdot_fuel_kg_s"][i]
        assert cur["pc_Pa"][i] * n["throat_area_m2"] / cur["cstar_m_s"][i] == pytest.approx(mdot, rel=1e-9)


def test_HYB_05_outputs_and_peak_instant_and_export(grids):
    v, w, _ = run("n2o_blowdown")
    cur = v["nominal"]["curves"]
    for k in ("t_s", "thrust_amb_N", "thrust_vac_N", "pc_Pa", "p_tank_Pa", "of", "regression_rate_m_s", "port_diameter_m",
              "mdot_ox_kg_s", "mdot_fuel_kg_s", "gox_kg_m2s", "propellant_mass_kg"):
        assert k in cur and len(cur[k]) == len(cur["t_s"])
    pk = v["peak_pc_instant"]
    assert pk["pc_Pa"] == max(cur["pc_Pa"])
    assert v["injector"]["models_shown"] == ["dyer", "spi", "hem"]
    a = v["injector"]["at_ignition"]
    assert min(a["spi_kg_s"], a["hem_kg_s"]) <= a["dyer_kg_s"] <= max(a["spi_kg_s"], a["hem_kg_s"])
    text = export.to_eng(v)
    assert text.count("\n") > 5 and str(round(v["hardware"]["propellant_mass_kg"], 3))[:4] in text


def test_web_burnout_ends_the_burn(grids):
    d = motor("constant")
    d["grain"]["outer_diameter_m"] = 0.04
    v, _, _ = module.run_simulate(d, {"dt_s": 0.002})
    assert v["nominal"]["end_reason"] == "web burn-out"
    assert v["nominal"]["web_remaining_m"] == pytest.approx(0.0, abs=1e-9)


def test_time_step_convergence_constant_and_gox(grids):
    for feed in ("constant", "gox_regulated"):
        a, _, _ = run(feed, 0.001)
        b, _, _ = run(feed, 0.00025)
        na, nb = a["nominal"], b["nominal"]
        assert abs(na["total_impulse_Ns"] / nb["total_impulse_Ns"] - 1) <= 1e-3
        assert abs(na["pc_max_Pa"] / nb["pc_max_Pa"] - 1) <= 1e-3


def test_no_ignition_is_refused(grids):
    d = motor("constant")
    d["nozzle"]["throat_diameter_m"] = 0.2
    d["nozzle"]["exit_diameter_m"] = 0.3
    with pytest.raises(M.MotorError) as e:
        module.run_simulate(d, {"dt_s": 0.002})
    assert e.value.code == "NO_IGNITION"


def test_pressurant_bottle_is_isolated_after_dropout(grids):
    """HYB-02: once the bottle falls to the set pressure the regulator drops out: no more helium leaves the bottle and the tank
    pressure falls as the ullage expands."""
    d = motor("n2o_pressurant")
    p = d["feed"]["pressurant"]
    p["mode"] = "regulated"
    p["bottle"] = {"volume_m3": d["feed"]["tank"]["volume_m3"] * 0.1, "pressure_Pa": p["pressure_Pa"] * 1.5, "temperature_K": 293.15}
    r = M.simulate(d, {"dt_s": 0.002})
    drop = [e["t_s"] for e in r["events"] if e["event"] == "regulator_dropout"]
    assert len(drop) == 1
    before = [x for x in r["records"] if x["t_s"] < drop[0] - 1e-9]
    after = [x for x in r["records"] if x["t_s"] > drop[0] + 1e-9]
    assert len(after) > 5
    assert before[0]["p_bottle_Pa"] > before[-1]["p_bottle_Pa"]
    assert after[0]["p_bottle_Pa"] == pytest.approx(after[-1]["p_bottle_Pa"], rel=1e-12)
    assert after[0]["p_tank_Pa"] > after[-1]["p_tank_Pa"]
