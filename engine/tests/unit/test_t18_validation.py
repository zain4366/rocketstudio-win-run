"""T18 HLP-03 validation page: every case folder, the CERT-05 .ork table with explained differences, FR-T15-01 as a known failure,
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
    assert fr and all(r["status"] == "known failure" for r in fr)


def test_errors_equal_the_verify_results():
    import verify_T18 as V
    ok, msg = V.v1({"source": "laptop", "validation_page": validation.page()})
    assert ok, msg


def test_tolerances_equal_the_verify_scripts_constants():
    import verify_T11
    import verify_T12
    import verify_T15
    assert validation.CERT05_TOL == {"mass": verify_T11.MASS_TOL, "cg": verify_T11.CG_TOL, "cp": verify_T12.CP_TOL, "margin": verify_T12.MARGIN_TOL}
    assert validation.FR_T15_01_TOL == verify_T15.BALLISTIC_TOL
