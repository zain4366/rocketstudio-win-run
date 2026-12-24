"""T17 certification (CERT-01, UX-CE1, UX-CE2): the rules file has a date and a source on every rule; motor class vs level at
the L1/L2/L3 boundaries on both sides; every answer carries the Guidance label; editable limits are stored only when they differ."""

from __future__ import annotations

import re

import pytest

from rocketstudio import cert

GUIDANCE = "Guidance only; check your organisation's current rules."
EDGES = {"G": 160.0, "H": 320.0, "I": 640.0, "J": 1280.0, "K": 2560.0, "L": 5120.0, "M": 10240.0, "N": 20480.0, "O": 40960.0}


def test_rules_dated_and_sourced():
    r = cert.load_rules()
    d = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    assert d.match(r["date"]) and r["source"] and r["guidance"] == GUIDANCE
    for o in r["organisations"]:
        assert [x["level"] for x in o["levels"]] == ["L1", "L2", "L3"]
        for lv in o["levels"]:
            for x in [lv] + list(lv.get("requirements") or []):
                assert d.match(x["date"]) and x["source"].startswith("https://"), (o["id"], lv["level"], x)


@pytest.mark.parametrize("org", ["NAR", "TRA"])
@pytest.mark.parametrize("level,lo,hi", [("L1", "H", "I"), ("L2", "J", "L"), ("L3", "M", "O")])
def test_boundaries_both_sides(org, level, lo, hi):
    below_lo = EDGES[chr(ord(lo) - 1)]
    assert cert.check_motor(below_lo, org, level)["verdict"] == "below"
    assert cert.check_motor(below_lo + 0.01, org, level)["verdict"] == "pass"
    assert cert.check_motor(EDGES[hi], org, level)["verdict"] == "pass"
    v = cert.check_motor(EDGES[hi] + 0.01, org, level)["verdict"]
    assert v == "above"
    assert cert.check_motor(EDGES[hi], org, level)["guidance"] == GUIDANCE


def test_class_of_impulse():
    assert cert.motor_class(160.0) == "G" and cert.motor_class(160.01) == "H" and cert.motor_class(40960.0) == "O"


def test_overrides_change_the_verdict_and_are_stored_only_when_different():
    assert cert.check_motor(300.0, "NAR", "L2")["verdict"] == "below"
    ov = cert.merge_overrides(None, "NAR", "L2", "H", None)
    assert ov == {"NAR:L2": {"min_class": "H"}}
    r = cert.check_motor(300.0, "NAR", "L2", overrides=ov)
    assert r["verdict"] == "pass" and r["edited"]
    assert cert.merge_overrides(ov, "NAR", "L2", "J", None) is None
    with pytest.raises(cert.CertError):
        cert.merge_overrides(None, "NAR", "L2", "N", "K")
    with pytest.raises(cert.CertError):
        cert.merge_overrides(None, "NAR", "L2", "Z9", None)


def test_cert_api_stores_nothing_until_set(tmp_path):
    from t17_helpers import Box, starter
    b = Box(tmp_path)
    try:
        starter(b, "cert api")
        before = b.sc.session.document()
        st, s = b.req("GET", "/v1/cert/state")
        assert st == 200 and s["guidance"] == GUIDANCE
        assert b.sc.session.document() == before
        st, s = b.req("POST", "/v1/cert/select", {"org": "TRA", "level": "L1"})
        assert st == 200 and s["check"]["verdict"] == "pass" and s["check"]["guidance"] == GUIDANCE
        st, s = b.req("POST", "/v1/cert/limits", {"org": "TRA", "level": "L1", "min_class": "G"})
        assert "limits" in b.sc.session.fly_day()["cert"]
        b.req("POST", "/v1/cert/limits", {"org": "TRA", "level": "L1", "min_class": "H"})
        assert "limits" not in b.sc.session.fly_day()["cert"]
        stale = [m for m, v in b.sc.session.status()["modules"].items() if v["status"] == "stale"]
        assert stale == []
    finally:
        b.stop()
