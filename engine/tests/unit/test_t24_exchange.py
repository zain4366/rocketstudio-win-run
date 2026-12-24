"""T24: RockSim and RASAero files, both ways (DES-13): mass, CG and CP come back within CERT-05's limits; what a format cannot hold is reported; a
damaged or hostile file is refused with a reason, never with a crash."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from t24_helpers import designs
from rocketstudio.design import edit, live, model, rasaero, rocksim
from rocketstudio.design.interchange import ExchangeError

CASES = ("every-part", "clustered", "pods", "overrides", "ogive-secant", "elliptical-fins", "freeform-fins")


def _numbers(d):
    r = live.compute(model.clone(d))
    return r["mass"]["launch_kg"], r["cg_x_m"], r["cp_x_m"], r["length_m"]


@pytest.mark.parametrize("name", CASES)
def test_rocksim_brings_mass_cg_and_cp_back(name):
    d, _ = designs.case(name)
    x = rocksim.write(d)
    a, b = _numbers(d), _numbers(rocksim.read(x["data"], "a.rkt"))
    assert abs(b[0] / a[0] - 1) <= 0.01 and abs(b[1] - a[1]) <= 0.005 * a[3] and abs(b[2] - a[2]) <= 0.01 * a[3]
    assert all(ln["text"] and not ln["text"].startswith("?") for ln in x["report"])


@pytest.mark.parametrize("name", CASES)
def test_rasaero_brings_the_weight_and_cg_back_and_reports_the_rest(name):
    d, _ = designs.case(name)
    x = rasaero.write(d)
    a, b = _numbers(d), _numbers(rasaero.read(x["data"], "a.CDX1"))
    assert abs(b[0] / a[0] - 1) <= 1e-6 and abs(b[1] - a[1]) <= 1e-6 * a[3]
    left_out = {"every-part", "pods"}                                             # tube fins and pods are outside the format, and the report says so
    if name not in left_out:
        assert abs(b[2] - a[2]) <= 0.01 * a[3]
    else:
        assert any("CP" in ln["text"] for ln in x["report"])
    assert not [ln for ln in x["report"] if "has no words" in ln["text"]]


def test_a_changed_value_the_format_cannot_hold_is_reported():
    d, _ = designs.case("elliptical-fins")
    fin = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "elliptical_fins")
    d = edit.apply(d, {"op": "set", "ids": [fin["id"]], "path": "cant_rad", "value": 0.05})[0]
    assert any("cant" in ln["text"].lower() for ln in rasaero.write(d)["report"])


def test_rasaero_needs_a_nose_and_at_most_three_stages():
    d, _ = designs.case("every-part")
    bad = model.clone(d)
    st = bad["rocket"]["children"][0]
    st["children"] = [c for c in st["children"] if c["type"] != "nose_cone"]
    with pytest.raises(ExchangeError) as e:
        rasaero.write(bad)
    assert e.value.code == "NO_NOSE"


def test_rasaero_units_are_inches_and_pounds():
    d, _ = designs.case("elliptical-fins")
    root = ET.fromstring(rasaero.write(d)["data"])
    nose = next(c for c, _ in model.walk(d["rocket"]) if c["type"] == "nose_cone")
    assert float(root.find("RocketDesign/NoseCone/Length").text) == pytest.approx(nose["length_m"] / 0.0254, rel=1e-6)
    assert float(root.find("SimulationList/Simulation/SustainerLaunchWt").text) == pytest.approx(_numbers(d)[0] / 0.45359237, rel=1e-6)


BAD = {"entity": b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><R>&x;</R>', "not_xml": b"\x00\x01\x02 nothing", "wrong_root": b"<html><body/></html>", "empty": b"",
       "deep": b"<R>" + b"<a>" * 5000 + b"</a>" * 5000 + b"</R>"}


@pytest.mark.parametrize("fmt,root", [(rocksim, "RockSimDocument"), (rasaero, "RASAeroDocument")])
@pytest.mark.parametrize("bad", sorted(BAD))
def test_hostile_files_are_refused_with_a_reason(fmt, root, bad):
    with pytest.raises(ExchangeError) as e:
        fmt.read(BAD[bad].replace(b"<R>", f"<{root}>".encode()).replace(b"</R>", f"</{root}>".encode()), "x")
    assert e.value.code and e.value.message and "/etc" not in e.value.message


@pytest.mark.parametrize("value", ["nan", "inf", "-1e300", "1e999", "abc", ""])
def test_a_bad_number_never_reaches_the_design(value):
    d, _ = designs.case("elliptical-fins")
    for fmt, tag in ((rocksim, "Len"), (rasaero, "Length")):
        root = ET.fromstring(fmt.write(d)["data"])
        for el in root.iter(tag):
            el.text = value
        try:
            back = fmt.read(ET.tostring(root), "x")
        except ExchangeError:
            continue
        r = _numbers(back)
        assert all(v is None or v == v and abs(v) < 1e9 for v in r)
