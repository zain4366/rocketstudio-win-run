"""Three generic solved motors (T10 prompt): H, J and M class, labelled "generic - not a real product",
ESTIMATE with the thermo source named, solved by our solid engine from inputs kept in the repository;
a fresh solve reproduces the shipped files (verify_T10 G1)."""

import json
from pathlib import Path

from rocketstudio import units
from rocketstudio.motors import generic

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data" / "motors"


def test_manifest_lists_three_motors_h_j_m():
    rows = generic.manifest(DATA)["motors"]
    assert sorted(r["class"] for r in rows) == ["H", "J", "M"]
    for r in rows:
        assert (DATA / "generic" / r["eng"]).is_file() and (DATA / "generic" / r["rse"]).is_file()
        assert r["inputs"].startswith("data/motors/generic/") and (ROOT / r["inputs"]).is_file()
        spec = json.loads((ROOT / r["inputs"]).read_text(encoding="utf-8"))
        assert spec["settings"]["thermo_sources"] == ["table"] and "not a real product" in spec["about"].lower()
        assert r["badge"] == "ESTIMATE" and r["thermo_source"]


def test_a_fresh_solve_reproduces_the_shipped_files():
    for c in generic.fresh_check(DATA):
        assert c["eng"]["header_ok"] and c["eng"]["points_ok"], c
        assert c["rse"]["header_ok"] and c["rse"]["points_ok"], c
        assert c["impulse_rel"] <= 0.001
        assert c["label_in_file"] and c["badge"] == "ESTIMATE" and c["thermo_source"]
        assert c["class"] == c["class_from_curve"]


def test_records_are_labelled_and_classed_by_units():
    recs = generic.records(DATA)
    assert len(recs) == 3
    for r in recs:
        assert r["labels"] == [generic.LABEL] and r["badge"] == "ESTIMATE" and r["licence"]["class"] == "app"
        assert r["stats"]["class"] == units.motor_class(r["stats"]["total_impulse_Ns"])
