"""QA-01: golden harness logic (discovery, comparison, drift detection) without NASA CEA.

The harness itself runs on the laptop with real CEA (tools/run_T5.py golden); these tests check
that it finds every case, knows which kinds it can run, and that a planted drift fails.
"""

import json
from pathlib import Path

import pytest

from rocketstudio.core import golden

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "validation" / "cases"


def test_QA_01_discovers_every_case():
    found = golden.discover(CASES)
    ids = [c.id for c in found]
    assert len(ids) == len(list(CASES.glob("*/case.yaml"))) and ids == sorted(ids)
    th = [c for c in found if c.id.startswith("V-THERMO-")]
    assert len(th) == 15
    reg = golden.registry()
    assert all(c.kind in reg for c in th), [c.kind for c in th if c.kind not in reg]
    flt = [c for c in found if c.id.startswith("V-FLT-")]
    assert flt and all(c.kind not in reg for c in flt)          # flight runner arrives in T15


def test_QA_01_compare_values_relative():
    ours = {"a": 1.0 + 5e-10, "b": 2.0, "c": "text", "d": {"e": 3.0}}
    gold = {"a": 1.0, "b": 2.0, "c": "text", "d": {"e": 3.0}}
    res = golden.compare_values(ours, gold, rtol=1e-9)
    assert res.ok and res.compared == 3 and res.max_rel == pytest.approx(5e-10, rel=1e-6)


def test_QA_01_planted_drift_fails():
    ours = {"a": 1.0 + 2e-9, "b": 2.0}
    res = golden.compare_values(ours, {"a": 1.0, "b": 2.0}, rtol=1e-9)
    assert not res.ok and res.worst == "a"


def test_QA_01_missing_or_changed_text_fails():
    assert not golden.compare_values({"b": 2.0}, {"a": 1.0, "b": 2.0}, rtol=1e-9).ok
    assert not golden.compare_values({"c": "x"}, {"c": "y"}, rtol=1e-9).ok
    assert not golden.compare_values({"a": float("nan")}, {"a": 1.0}, rtol=1e-9).ok


def test_QA_01_seeded_goldens_from_T1():
    gdir = ROOT / "engine" / "tests" / "golden"
    for cid in ("V-THERMO-10", "V-THERMO-11", "V-THERMO-12", "V-THERMO-13", "V-THERMO-14",
                "V-THERMO-15", "V-THERMO-20", "V-THERMO-21", "V-THERMO-30"):
        g = json.loads((gdir / f"{cid}.json").read_text(encoding="utf-8"))
        assert g["case"] == cid and g["points"] and "T1" in g["seeded_from"]
        assert g["tolerance_rel"] == 1e-9
    g15 = json.loads((gdir / "V-THERMO-15.json").read_text(encoding="utf-8"))
    refused = [p for p in g15["points"] if p.get("error_code")]
    assert len(refused) == 9 and {p["error_code"] for p in refused} == {"FROZEN_CONDENSED_UNSUPPORTED"}


def test_QA_01_reference_rule_for_refusal():
    case = golden.load_case(CASES / "V-THERMO-15")
    assert case.data["scope"]["frozen_chamber"]["expected_code"] == "FROZEN_CONDENSED_UNSUPPORTED"
