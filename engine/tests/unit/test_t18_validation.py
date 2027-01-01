"""T18 HLP-03 validation page: every case folder, the CERT-05 .ork table with explained differences, FR-T15-01 (closed by T32a),
and every error and tolerance equal to what verify_T18 reads itself from the verify results."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

from rocketstudio.help import validation  # noqa: E402


def test_every_case_folder_is_on_the_page():
    pg = validation.page()
    shown = {r["case"] for r in pg["rows"]}
    for c in validation.case_ids():
        assert c in shown, c
    assert len(validation.case_ids()) >= 30


def test_rows_have_every_field_and_no_pass_over_tolerance():
    for r in validation.rows():
        for k in ("key", "case", "quantity", "reference", "ours", "status", "error_text", "tolerance_text"):
            assert r.get(k) not in (None, ""), (r["key"], k)
        if r["status"] == "pass" and r["error"] is not None and r["tolerance"] is not None:
            assert r["error"] <= r["tolerance"], r["key"]


def test_cert05_and_known_failure():
    rows = validation.rows()
    c5 = [r for r in rows if r["case"] == "CERT-05"]
    assert c5 and {r["key"].split("|")[-1] for r in c5} >= {"mass", "cg", "cp", "margin"}
    for r in c5:
        if r["error"] is not None and r["error"] > r["tolerance"]:
            assert r["status"] == "explained" and r["note"], r["key"]
    fr = [r for r in rows if r["case"] == "FR-T15-01"]
    assert len(fr) == 2 and all(r["status"] == "pass" and r["error"] <= 0.05 for r in fr)            # a known failure until T32a
    assert {r["case"] for r in rows if r["status"] == "known failure"} == {"V-TST-01"}                  # FR-T20-01


def test_errors_equal_the_verify_results():
    import verify_T18 as V
    ok, msg = V.v1({"source": "laptop", "validation_page": validation.page()})
    assert ok, msg


def test_supersonic_fin_lift_rows_equal_the_verify_results(monkeypatch):
    """V-AERO-05 (T12, FR-T12-01): one row per measured value; the swept fins at Mach 1.5 are reported, the others judged."""
    import verify_T12
    import verify_T18 as V
    rel = {"wind_tunnel": 0.016, "shock_expansion": 0.002, "exact_linear": -1e-7, "swept_linear": 0.048}
    rows = [{"kind": k, "name": f"case {k}", "mach": 2.0, "ours": 2.0 * (1 + e), "reference": 2.0, "rel": e, "judged": True, "unit": "per radian"} for k, e in rel.items()]
    rows.append(dict(rows[-1], mach=1.5, rel=0.19, ours=2.38, judged=False))
    page_load, check_load = validation._load, V.load
    monkeypatch.setattr(validation, "_load", lambda f: dict(page_load(f), fin_lift={"rows": rows}) if f == "results/T12/engine.json" else page_load(f))
    monkeypatch.setattr(V, "load", lambda n, d: dict(check_load(n, d) or {}, fin_lift={"rows": rows}) if (n, d.name) == ("engine.json", "T12") else check_load(n, d))
    pg = validation.page()
    mine = [r for r in pg["rows"] if r["case"] == "V-AERO-05"]
    assert [r["status"] for r in mine] == ["pass"] * 4 + ["reported"] and [r["tolerance"] for r in mine[:4]] == list(verify_T12.FIN_LIFT_TOL.values())
    ok, msg = V.v1({"source": "laptop", "validation_page": pg})
    assert ok, msg
    mine[0]["error"] = 0.03
    assert not V.v1({"source": "laptop", "validation_page": pg})[0]


def test_tolerances_equal_the_verify_scripts_constants():
    import verify_T11
    import verify_T12
    import verify_T15
    assert validation.CERT05_TOL == {"mass": verify_T11.MASS_TOL, "cg": verify_T11.CG_TOL, "cp": verify_T12.CP_TOL, "margin": verify_T12.MARGIN_TOL}
    assert validation.FR_T15_01_TOL == verify_T15.BALLISTIC_TOL
