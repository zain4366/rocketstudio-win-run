"""STR-04, STR-05, STR-11 (T14): the worked examples of validation/cases/V-REC-01..03 run through the engine functions,
one row per printed value: ours, printed, relative error (rows compared at the case's tolerance) or the bracket our value
gives for a value printed to fewer than 3 significant figures (verify_T14 W1). The case files decide which is which."""

from __future__ import annotations

import json
import math
from pathlib import Path

from . import charge, descent, opening

LBF = 4.4482216152605
FT = 0.3048
KN = 1852.0 / 3600.0
IN = 0.0254


def _root() -> Path:
    return Path(__file__).resolve().parents[3]


def load(cid: str, root: Path | None = None) -> dict:
    return json.loads(((root or _root()) / "validation" / "cases" / cid / "case.yaml").read_text(encoding="utf-8"))


def _half_unit(x: float, sig: int) -> float:
    if x == 0:
        return 0.0
    return 0.5 * 10 ** (math.floor(math.log10(abs(x))) - sig + 1)


def _row(cid, ex, quantity, ours, printed, check, lo=None, hi=None) -> dict:
    r = {"case": cid, "example": ex["example"], "page": ex.get("page"), "quantity": quantity, "ours": ours, "printed": printed, "check": check}
    if check == "tolerance":
        r["rel_err"] = (ours - printed) / printed
    else:
        r["lo"], r["hi"] = lo, hi
    return r


def v_rec_01(case: dict) -> list[dict]:
    rows = []
    for ex in case["examples"]:
        i = ex["inputs"]
        d = descent.diameter_for_rate(i["mass_kg"], i["rate_m_s"], i["cd"], i["rho_kg_m3"], i["g_m_s2"])
        pr = ex["printed"]["diameter_m"]
        if ex["check"] == "tolerance":
            rows.append(_row(case["id"], ex, "diameter_m", d, pr, "tolerance"))
        else:
            h = _half_unit(pr, ex["sig_figs"])
            rows.append(_row(case["id"], ex, "diameter_m", d, pr, "bracket", d - h, d + h))
    return rows


def v_rec_02(case: dict) -> list[dict]:
    c = case["common"]
    cds = c["cds_ft2"] * FT * FT
    q = opening.q_from_eas(c["v_keas"] * KN)
    rows = []
    for ex in case["examples"]:
        pr = ex["printed"]["force_lb"]
        f = opening.opening_force(cds, q, c["cx"], ex["x1"]) / LBF
        if ex["check"] == "tolerance":
            r = _row(case["id"], ex, "force_lb", f, pr, "tolerance")
        else:
            h = ex["x1_half_unit"]
            lo = opening.opening_force(cds, q, c["cx"], ex["x1"] - h) / LBF
            hi = opening.opening_force(cds, q, c["cx"], ex["x1"] + h) / LBF
            r = _row(case["id"], ex, "force_lb", f, pr, "bracket", lo, hi)
        # our Pflanz X1 for the row, reported (Table 5-7's X1 come from drop tests, Method 1)
        m = ex["weight_lb"] * LBF / 9.80665
        v = c["v_keas"] * KN
        tf = opening.fill_time(c["diameter_ft"] * FT, v)
        r["pflanz_x1"] = opening.pflanz_x1(opening.ballistic_parameter(m, cds, opening.RHO0, v, tf), opening.GROWTH_N_SOLID)
        rows.append(r)
    return rows


def v_rec_03(case: dict) -> list[dict]:
    rows = []
    k = case["constants"]
    assert abs(charge.R_BP - k["r_ft_lbf_per_lbm_R"] * LBF * FT / 0.45359237 * 1.8) < 1e-9 and abs(charge.T_BP - k["t_R"] / 1.8) < 1e-9
    for ex in case["examples"]:
        i = ex["inputs"]
        p = charge.pressure_for_force(i["force_N"], i["diameter_m"])
        vol = charge.area(i["diameter_m"]) * i["length_m"]
        ours = {"pressure_psi": p / charge.PSI, "bp_mass_g": charge.bp_mass_kg(p, vol) * 1000.0, "volume_in3": vol / IN ** 3,
                "area_mm2": charge.area(i["diameter_m"]) * 1e6}
        for qn in ex["compare"]:
            rows.append(_row(case["id"], ex, qn, ours[qn], ex["printed"][qn], "tolerance"))
    return rows


RUNNERS = {"V-REC-01": v_rec_01, "V-REC-02": v_rec_02, "V-REC-03": v_rec_03}


def run(cid: str, root: Path | None = None) -> list[dict]:
    """The rows of one worked-example case."""
    return RUNNERS[cid](load(cid, root))


def extras(root: Path | None = None) -> dict:
    """verify_T14 W1's side checks: Knacke's 2.547 vs 8/pi; Pflanz X1 at infinite mass and the closed form vs a grid."""
    c1 = load("V-REC-01", root)["formula_check"]
    p = load("V-REC-02", root)["pflanz"]
    worst = 0.0
    for n in (1, 2, 3):
        for a in (0.01, 0.1, 0.3, 1.0, 3.0, 30.0):
            grid = max((t / 20000) ** n / (1 + (t / 20000) ** (n + 1) / ((n + 1) * a)) ** 2 for t in range(20001))
            worst = max(worst, abs(opening.pflanz_x1(a, n) - grid))
    return {"formula": {"knacke_constant": c1["printed_constant"], "eight_over_pi": 8 / math.pi,
                        "knacke_constant_rel": c1["printed_constant"] / (8 / math.pi) - 1},
            "pflanz": {"x1_infinite": opening.pflanz_x1(p["infinite_mass_a"], p["n_solid_cloth"]), "closed_form_vs_grid": worst}}
