"""SOL-04, SOL-05, SOL-06, SOL-11: burn-rate laws, ballistics, erosive screening, temperature."""

import math

import numpy as np
import pytest

from rocketstudio.solid import ballistics, burnback, burnrate, checks, erosive, thermo_link


def law_two_ranges():
    return burnrate.make_law([{"p_min_Pa": 0, "p_max_Pa": 4e6, "a_m_s_Pa_n": 5e-5, "n": 0.3},
                              {"p_min_Pa": 4e6, "p_max_Pa": 2e7, "a_m_s_Pa_n": 5e-5 * (4e6 ** 0.3) / (4e6 ** 0.5), "n": 0.5}],
                             sigma_p=0.002, source="test law for the ballistics unit tests")


def test_burn_rate_law_ranges_and_steady_pressure():
    law = law_two_ranges()
    assert law.index(1e6) == 0 and law.index(5e6) == 1 and law.index(5e7) == 1
    assert law.rate(4e6 - 1) == pytest.approx(law.rate(4e6), rel=1e-6)
    for x in (2e5, 4e5, 1e6):
        p, i, ok = law.steady_pressure(x)
        assert ok and p == pytest.approx(x * law.rate(p), rel=1e-9)
        assert law.ranges[i].p_min <= p < law.ranges[i].p_max or i == len(law.ranges) - 1
    assert law.pi_k(5e6) == pytest.approx(0.002 / 0.5)
    with pytest.raises(burnrate.BurnRateError):
        burnrate.make_law([{"p_min_Pa": 0, "p_max_Pa": 4e6, "a_m_s_Pa_n": 1e-5, "n": 0.3},
                           {"p_min_Pa": 3e6, "p_max_Pa": 9e6, "a_m_s_Pa_n": 1e-5, "n": 0.3}])
    with pytest.raises(burnrate.BurnRateError):
        burnrate.make_law([{"p_min_Pa": 0, "p_max_Pa": 4e6, "a_m_s_Pa_n": 1e-5, "n": 1.3}])


def test_library_laws_and_unavailable_records():
    lib = burnrate.library()
    assert {"KNSB (Nakka)", "KNDX (Nakka)", "KNSU (Nakka)"} <= set(lib)
    law = burnrate.from_library("KNSB (Nakka)")
    assert len(law.ranges) == 5 and law.source
    assert not any("not yet checked" in n for n in law.notes) and all(law.verified)                   # T32a: every range was compared with the source table
    with pytest.raises(burnrate.BurnRateError) as e:
        burnrate.from_library("APCP generic")
    assert e.value.code == "BURN_RATE_UNAVAILABLE"
    with pytest.raises(burnrate.BurnRateError):
        burnrate.from_library("nope")


@pytest.mark.parametrize("idx", [1, 2])
def test_published_pressure_examples(idx):
    e = checks.hand_calculations()[idx]
    for r in e["rows"]:
        assert r["rel"] <= 0.01, r


def test_nakka_kn350_uses_the_range_that_holds_its_pressure():
    e = checks.hand_calculations()[2]
    rng = e["range_used_Pa"]
    assert len(rng) == 1 and rng[0]["n"] == pytest.approx(0.535)


@pytest.mark.parametrize("name", checks.IMPULSE_MOTORS)
@pytest.mark.parametrize("transients", [False, True])
def test_impulse_identity(name, transients):
    r = checks.impulse_row(name, checks.demo_motors()[name], transients)
    assert r["rel"] <= 0.005, r
    assert r["mass_expelled_kg"] == pytest.approx(r["m_prop_geometry_kg"], rel=0.005)


def solve_bates(**kw):
    m = checks.demo_motors()["BATES x3"]
    m.update(kw)
    return checks.solve(m).values


def test_ignition_burn_end_and_channels():
    v = solve_bates()
    n = v["nominal"]
    assert n["ignition"]["criterion"] == 0.90
    assert n["ignition"]["p_end_over_first_quasi_steady"] == pytest.approx(0.90, abs=1e-6)
    assert 0 < n["t_ignition_s"] < 0.1
    b = n["burn_end"]
    assert b["thrust_end_over_peak"] == pytest.approx(0.02, abs=1e-9)
    assert b["thrust_before_end_over_peak"] >= 0.02
    assert n["t_tailoff_s"] > 0
    assert n["burn_rate_ranges_used"] >= 2
    for c in ballistics.CHANNELS:
        assert c in n["curves"]
    assert n["kn_initial"] == pytest.approx(checks.hand_calculations()[0]["rows"][4]["ours"] * (0.013 / 0.014) ** 2, rel=1e-6)
    c = n["curves"]
    f_vac, f_amb, pc = (np.array(c[k], dtype=float) for k in ("thrust_vac_N", "thrust_amb_N", "pc_Pa"))
    on = f_amb > 0
    assert np.allclose(f_vac[on] - f_amb[on], 101325.0 * n["exit_area_m2"], rtol=1e-6)


def test_class_letters():
    assert ballistics.motor_class(2.5, 1)["letter"] == "A"
    assert ballistics.motor_class(2.51, 1)["letter"] == "B"
    assert ballistics.motor_class(0.3, 1)["letter"] == "1/8A"
    assert ballistics.motor_class(5000.0, 1000.0)["designation"] == "L 1000"
    assert ballistics.motor_class(41000.0, 1)["letter"] == "P"


def test_separation_flag():
    over = solve_bates(nozzle={"throat_diameter_m": 0.014, "exit_diameter_m": 0.014 * math.sqrt(40.0)})
    adapted = solve_bates(nozzle={"throat_diameter_m": 0.014, "exit_diameter_m": 0.014 * math.sqrt(6.0)})
    assert over["nominal"]["separation"]["flag"] is True
    assert adapted["nominal"]["separation"]["flag"] is False


def test_temperature_sensitivity_on_a_neutral_grain():
    """End burner, one burn-rate range: peak pressure ratio = exp(sigma_p dT / (1 - n))."""
    m = {"propellant": {"reference": checks.DEMO_REFERENCE, "density_kg_m3": 1890.0,
                        "burn_rate": {"library_id": "KNSU (Nakka)", "sigma_p_per_K": 0.002}},
         "segments": [checks.SHAPE_EXAMPLES["end_burner"]],
         "nozzle": {"throat_diameter_m": 0.0045, "exit_diameter_m": 0.0045 * math.sqrt(8)}}
    v = checks.solve(m, {"transients": False}).values
    pk = v["temperature"]["peak_pc_Pa"]
    k = math.exp(0.002 * 25.0 / (1 - 0.319))
    assert pk["hot"] / pk["nominal"] == pytest.approx(k, rel=0.005)
    assert pk["nominal"] / pk["cold"] == pytest.approx(k, rel=0.005)
    assert v["temperature"]["case_check_uses"] == "hot"


def test_no_sigma_means_no_hot_cold_and_says_so():
    m = checks.demo_motors()["BATES x3"]
    m["propellant"] = checks.demo_propellant(sigma=None)
    out = checks.solve(m)
    assert "hot" not in out.values and out.values["temperature"]["case_check_uses"] == "nominal"
    assert any("sigma_p" in w for w in out.warnings)


def test_erosive_formula_and_skip():
    eta, g = erosive.ratio(np.array([0.0, 1e4]), 1800.0, np.array([0.01, 0.01]), np.array([0.02, 0.02]), 8e-5)
    g0 = 1e4 / (1800 * 0.01)
    re0 = 1800 * 0.01 * 0.02 / 8e-5
    gg = g0 * (re0 / 1000) ** -0.125
    assert g[1] == pytest.approx(gg)
    assert eta[1] == pytest.approx(1 + 0.023 * (gg ** 0.8 - 35 ** 0.8))
    assert eta[0] == 1.0
    m = checks.demo_motors()["BATES x3"]
    m["propellant"] = checks.demo_propellant(viscosity=8e-5)
    with_mu = checks.solve(m).values["erosive"]
    assert with_mu["status"] == "screened" and with_mu["label"] == "ESTIMATE" and with_mu["max_ratio"] >= 1.0
    without = solve_bates()["erosive"]
    assert without["status"] == "skipped" and without["max_ratio"] is None and "viscosity" in without["reason"]


def test_does_not_pressurise_error():
    with pytest.raises(ballistics.BallisticsError) as e:
        solve_bates(nozzle={"throat_diameter_m": 0.06, "exit_diameter_m": 0.07})
    assert e.value.code == "MOTOR_DOES_NOT_PRESSURISE"


def test_thermo_comes_through_the_chain_and_names_its_source():
    v = solve_bates()
    assert v["thermo"]["through"] == "rocketstudio.propellants.sources"
    assert v["source_kind"] == "screening" and v["badge"] == "ESTIMATE"
    lib = checks.demo_motors()["BATES x3"]
    lib["propellant"] = {"library_id": "KNSB", "density_kg_m3": 1841.0, "burn_rate": {"library_id": "KNSB (Nakka)"}}
    out = checks.solve(lib, {"thermo_sources": ["table", "screening"]})
    assert out.values["source_kind"] == "table" and out.values["badge"] == "ESTIMATE"
    assert out.values["burn_rate"]["source"]
    assert {c.method_id for c in out.credibility} >= {"solid.ballistics.quasi_steady", "thermo.table.interpolated"}


def test_web_step_convergence_quick():
    m = checks.demo_motors()["BATES x3"]
    r = checks.convergence_row("BATES x3", m, "web_steps", 500, 1000)
    assert r["rel"] < 0.0025
