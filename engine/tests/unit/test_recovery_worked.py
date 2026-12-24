"""STR-04, STR-05, STR-11 (T14 "Checks first"): the hand-calc worked examples of validation/cases/V-REC-01..03, each cited
with its source and page, <= 0.5 % (verify_T14 W1). The case files say which printed values are compared at the tolerance
and which, printed to fewer than 3 significant figures, only as a bracket."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOL = 0.005


def case(cid: str) -> dict:
    return json.loads((ROOT / "validation" / "cases" / cid / "case.yaml").read_text(encoding="utf-8"))


def test_STR_04_V_REC_01_parachute_sizing_worked_examples():
    from rocketstudio.recovery import cases
    rows = cases.run("V-REC-01")
    assert rows and all(r["case"] == "V-REC-01" for r in rows)
    tol = [r for r in rows if r["check"] == "tolerance"]
    assert tol
    for r in tol:
        assert abs(r["rel_err"]) <= TOL, r
    for r in rows:
        if r["check"] == "bracket":
            assert r["lo"] <= r["printed"] <= r["hi"], r


def test_STR_04_V_REC_01_direct():
    from rocketstudio.recovery import descent
    ex = case("V-REC-01")["examples"][0]
    i = ex["inputs"]
    d = descent.diameter_for_rate(i["mass_kg"], i["rate_m_s"], i["cd"], i["rho_kg_m3"], i["g_m_s2"])
    assert abs(d - ex["printed"]["diameter_m"]) / ex["printed"]["diameter_m"] <= TOL
    # the inverse: that diameter descends at the target rate
    v = descent.terminal_velocity(i["mass_kg"], descent.parachute_cda(d, i["cd"]), i["rho_kg_m3"], i["g_m_s2"])
    assert v == pytest.approx(i["rate_m_s"], rel=1e-12)
    # Knacke p. 5-129: 2.547 is 8/pi
    assert abs(case("V-REC-01")["formula_check"]["printed_constant"] / (8 / math.pi) - 1) <= 0.0005


def test_STR_11_V_REC_02_knacke_table_5_7():
    from rocketstudio.recovery import cases
    rows = cases.run("V-REC-02")
    tol = [r for r in rows if r["check"] == "tolerance"]
    assert [r["example"] for r in tol] == ["Aircraft (landing deceleration)"]
    assert abs(tol[0]["rel_err"]) <= TOL
    br = [r for r in rows if r["check"] == "bracket"]
    assert len(br) == 2
    for r in br:
        assert r["lo"] <= r["printed"] <= r["hi"], r


def test_STR_11_opening_force_units():
    from rocketstudio.recovery import opening
    c = case("V-REC-02")["common"]
    q = opening.q_from_eas(c["v_keas"] * 1852.0 / 3600.0)
    assert q == pytest.approx(0.5 * 1.225 * (180 * 1852 / 3600) ** 2, rel=1e-15)
    f = opening.opening_force(c["cds_ft2"] * 0.3048 ** 2, q, c["cx"], 1.0) / 4.4482216152605
    assert abs(f / 91200.0 - 1) <= TOL


def test_STR_11_pflanz_x1_infinite_mass_and_closed_form():
    from rocketstudio.recovery import opening
    p = case("V-REC-02")["pflanz"]
    assert opening.pflanz_x1(p["infinite_mass_a"], p["n_solid_cloth"]) >= p["infinite_mass_x1_min"]
    for n in (1, 2, 3):
        for a in (0.01, 0.1, 0.3, 1.0, 3.0, 30.0):
            grid = max((t / 20000) ** n / (1 + (t / 20000) ** (n + 1) / ((n + 1) * a)) ** 2 for t in range(20001))
            assert abs(opening.pflanz_x1(a, n) - grid) <= 1e-6, (n, a)
    # X1 grows with the ballistic parameter (more mass per drag area: less speed lost while it fills)
    xs = [opening.pflanz_x1(a, 2) for a in (0.05, 0.2, 1.0, 5.0, 50.0)]
    assert xs == sorted(xs)


def test_STR_11_fill_time_knacke():
    from rocketstudio.recovery import opening
    fc = case("V-REC-02")["fill_constant"]
    assert opening.FILL_N_STANDARD == fc["n_standard"] and opening.FILL_N_LOW_POROSITY == fc["n_low_porosity"]
    assert opening.fill_time(1.2, 30.0) == pytest.approx(4.0 * 1.2 / 30.0, rel=1e-15)


def test_STR_05_V_REC_03_ideal_gas_charge():
    from rocketstudio.recovery import cases, charge
    rows = cases.run("V-REC-03")
    assert {r["quantity"] for r in rows} == {"pressure_psi", "bp_mass_g"}
    for r in rows:
        assert r["check"] == "tolerance" and abs(r["rel_err"]) <= TOL, r
    assert charge.LABEL == "estimate — ground-test it"


def test_cases_cite_pages():
    for cid in ("V-REC-01", "V-REC-02", "V-REC-03"):
        src = (ROOT / "validation" / "cases" / cid / "source.md").read_text(encoding="utf-8")
        assert "p. " in src or "section EXAMPLE" in src
        assert all(e.get("page") for e in case(cid)["examples"])
