"""TST-01 and QA-02: the CSV importer (sniff, mapping, units, every malformed file refused by its code) (T20)."""

import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import run_T20 as R  # noqa: E402
from rocketstudio.testdata import importer  # noqa: E402
from rocketstudio.testdata.errors import TestDataError  # noqa: E402


def test_sniff_proposes_mapping_units_and_preview():
    sn = importer.sniff(R._valid_csv())
    assert sn["delimiter"] == "," and sn["decimal"] == "." and sn["header"] is True
    assert len(sn["preview"]) == importer.PREVIEW_ROWS
    cols = {c["name"]: c for c in sn["columns"]}
    assert cols["time (s)"]["quantity"] == "time" and cols["thrust (N)"]["quantity"] == "thrust" and cols["Pc (bar)"]["quantity"] == "pc"
    assert cols["Pc (bar)"]["unit_from_header"] == "bar"
    m = sn["proposed_mapping"]["columns"]
    assert m["pc"] == {"column": "Pc (bar)", "unit": "bar", "gauge": False}


def test_semicolon_decimal_comma_is_sniffed():
    sn = importer.sniff(R._valid_csv(delim=";", dec=","))
    assert sn["delimiter"] == ";" and sn["decimal"] == ","


def test_units_convert_to_si_and_gauge_adds_ambient():
    text = "t (ms),F (lbf),Pc (psig)\n" + "\n".join(f"{i},{i % 7 + 1},{100 + i}" for i in range(20))
    m = {"columns": {"time": {"column": "t (ms)", "unit": "ms"}, "thrust": {"column": "F (lbf)", "unit": "lbf"},
                     "pc": {"column": "Pc (psig)", "unit": "psi", "gauge": True}}, "ambient_Pa": 100000.0}
    rec = importer.parse(text, m)
    assert rec.channels["time"][3] == pytest.approx(0.003)
    assert rec.channels["thrust"][0] == pytest.approx(4.4482216152605)
    assert rec.channels["pc"][0] == pytest.approx(100 * 6894.757293168362 + 1e5)


def _csv(header):
    k = header.count(",")
    return header + "\n" + "\n".join(",".join([f"{i / 100}"] + [f"{i + 10 * j}" for j in range(k)]) for i in range(10))


@pytest.mark.parametrize("header,want", [
    ("t (s),Tank temp (K),Tank pressure (bar)", {"T_tank": "Tank temp (K)", "p_tank": "Tank pressure (bar)"}),
    ("t (s),Tank mass (kg),Thrust (N)", {"m_tank": "Tank mass (kg)", "thrust": "Thrust (N)"})])
def test_a_guess_agrees_with_the_header_unit(header, want):
    m = importer.sniff(_csv(header))["proposed_mapping"]["columns"]
    assert {q: c["column"] for q, c in m.items() if q != "time"} == want
    importer.parse(_csv(header), {"columns": m})


def test_kpag_header_is_gauge_kilopascal():
    m = importer.sniff(_csv("t (s),Pc (kPag)"))["proposed_mapping"]["columns"]
    assert m["pc"] == {"column": "Pc (kPag)", "unit": "kPa", "gauge": True}


def test_two_columns_with_one_name_are_told_apart_by_position():
    text = _csv("t (s),P (bar),P (bar)")
    with pytest.raises(TestDataError) as e:
        importer.parse(text, {"columns": {"time": {"column": "t (s)", "unit": "s"}, "pc": {"column": "P (bar)", "unit": "bar"}}})
    assert e.value.code == "AMBIGUOUS_COLUMN"
    rec = importer.parse(text, {"columns": {"time": {"column": 0, "unit": "s"}, "pc": {"column": 2, "unit": "bar"}}})
    assert rec.channels["pc"][0] == pytest.approx(10e5)
    chamber = _csv("t (s),chamber,chamber")
    assert importer.sniff(chamber)["proposed_mapping"]["columns"]["pc"]["column"] == 1


def test_a_column_without_a_name_can_be_mapped():
    text = _csv("t (s),,F (N)")
    name = importer.sniff(text)["columns"][1]["name"]
    rec = importer.parse(text, {"columns": {"time": {"column": "t (s)", "unit": "s"}, "pc": {"column": name, "unit": "Pa"}}})
    assert rec.rows == 10


@pytest.mark.parametrize("name,text,mapping,code", R.named_cases(), ids=[c[0] for c in R.named_cases()])
def test_named_malformed_files_are_refused_by_code(name, text, mapping, code):
    with pytest.raises(TestDataError) as e:
        importer.parse(text, mapping)
    assert e.value.code == code


@pytest.mark.parametrize("name,text,mapping", R.variants(), ids=[v[0] for v in R.variants()])
def test_variants_import_to_the_same_values(name, text, mapping):
    ref = importer.parse(R.variants()[0][1], R.MAP).channels
    got = importer.parse(text, mapping).channels
    for q in ref:
        assert len(got[q]) == len(ref[q])
        assert max(abs(a - b) for a, b in zip(got[q], ref[q])) <= 1e-12


def test_skip_bad_rows():
    lines = R._valid_csv().splitlines()
    text = "\n".join(lines[:10] + ["0.085,abc,1"] + lines[10:])
    rec = importer.parse(text, dict(R.MAP, skip_bad_rows=True))
    assert rec.rows == 60 and len(rec.dropped_rows) == 1 and rec.notes


def test_fuzz_small_only_own_error():
    out = R.p_fuzz(300)
    assert not out["crashes"], out["crashes"][:3]
    assert out["max_seconds"] < 1.0
    assert out["counts"]["refused"] > 0


def test_from_channels_rules():
    with pytest.raises(TestDataError) as e:
        importer.from_channels({"time": [0, 1, 1, 2, 3], "thrust": [0, 1, 2, 3, 4]})
    assert e.value.code == "TIME_NOT_INCREASING"
    with pytest.raises(TestDataError):
        importer.from_channels({"time": [0, 1, 2, 3, 4]})
    rng = random.Random(1)
    rec = importer.from_channels({"time": [i * 0.01 for i in range(10)], "thrust": [rng.random() for _ in range(10)]})
    assert rec.rows == 10
