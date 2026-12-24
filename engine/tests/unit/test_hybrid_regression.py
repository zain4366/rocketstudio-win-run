"""Regression laws (HYB-03, RQ15, V-HYB-01, V-HYB-06): library, SI conversion, custom laws, curves, closed form, range warnings."""

import json
import math
from pathlib import Path

import pytest

from rocketstudio.hybrid import regression

CASE6 = json.loads((Path(__file__).resolve().parents[3] / "validation/cases/V-HYB-06/case.yaml").read_text(encoding="utf-8"))


def test_HYB_03_library_records_complete_and_transcribed():
    lib = {r["id"]: r for r in regression.library()}
    assert len(lib) >= 14 and {"GOX", "N2O"} <= {r["oxidizer"] for r in lib.values()}
    for p in CASE6["published"]:
        r = lib[p["id"]]
        if "gox_g_cm2s" in p:
            assert r["a_si"] == pytest.approx(1e-3 * p["a"] * 10 ** (-p["n"]), rel=1e-12)
            assert r["gox_min_kg_m2s"] == pytest.approx(10 * p["gox_g_cm2s"][0], rel=1e-12)
        else:
            assert r["a_si"] == pytest.approx(1e-3 * p["a"], rel=1e-12)
        for k in regression.LAW_FIELDS:
            assert r[k] not in (None, ""), (p["id"], k)


def test_HYB_03_si_conversion_matches_published_units():
    r = regression.find("ZK06-01")                     # paraffin SP1A/GOX: r = 0.488 G^0.62, mm/s with G in g/cm2-s
    G_si = 150.0
    assert regression.rate(r, G_si) == pytest.approx(1e-3 * 0.488 * (G_si / 10) ** 0.62, rel=1e-12)


def test_custom_law_validation():
    good = {"id": "mine", "oxidizer": "N2O", "fuel": "paraffin", "a": 0.155, "n": 0.5, "units": "mm/s, Gox in kg/m2-s",
            "gox_min_kg_m2s": 50.0, "gox_max_kg_m2s": 300.0, "conditions": "lab motor, 2 MPa",
            "source": "Our own static fires, test log 2026-11, motor M1, ten firings"}
    assert regression.validate_law(good)["a_si"] == pytest.approx(0.155e-3)
    for k, v in (("gox_max_kg_m2s", 10.0), ("units", "furlongs"), ("source", "me"), ("oxidizer", "air"), ("n", 2.0)):
        bad = dict(good, **{k: v})
        with pytest.raises(regression.RegressionError):
            regression.validate_law(bad)


def test_law_curve_over_tested_range():
    c = regression.law_curve("IKN21-HDPE")
    assert c["gox_kg_m2s"][0] == pytest.approx(40.0) and c["gox_kg_m2s"][-1] == pytest.approx(240.0)
    assert len(c["r_m_s"]) == len(c["gox_kg_m2s"]) == regression.CURVE_POINTS
    assert all(b > a for a, b in zip(c["r_m_s"], c["r_m_s"][1:]))


def test_closed_form_inverse():
    law = regression.find("ZK06-07")
    R1 = regression.closed_form_radius(law, 0.01, 0.1, 5.0)
    assert regression.closed_form_R0(law, R1, 0.1, 5.0) == pytest.approx(0.01, rel=1e-12)


def test_HYB_03_range_tracker_spans_and_warning():
    law = regression.find("IKN21-HDPE")
    tr = regression.RangeTracker(law)
    for i in range(101):
        t = i * 0.01
        tr.add(t, 300.0 - 280.0 * t)                    # 300 -> 20 kg/m2s: above, inside, below
    tr.close()
    assert tr.outside and len(tr.spans) == 2
    assert tr.spans[0][0] == 0.0 and tr.spans[1][1] == pytest.approx(1.0)
    w = tr.warning()
    assert "IKN21-HDPE" in w and "40-240" in w
    tr2 = regression.RangeTracker(law)
    tr2.add(0.0, 100.0)
    tr2.add(1.0, 120.0)
    tr2.close()
    assert not tr2.outside and tr2.warning() is None
