"""SOL-10 exports, .eng / .ric / DXF import (SOL-02), QA-02 error shapes."""

import math
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from rocketstudio.io import dxf_min, eng
from rocketstudio.solid import ric
from rocketstudio.io.errors import MotorFileError
from rocketstudio.solid import checks, export, module

RIC = Path(__file__).resolve().parents[1] / "data" / "ric"


@pytest.fixture(scope="module")
def solved():
    m = checks.demo_motors()["BATES x3"]
    m["hardware"] = {"dry_mass_kg": 1.1, "outer_diameter_m": 0.0822}
    mi = module.SolidInputs.model_validate(m)
    inputs = {"segments": [s.geometry() for s in mi.segments], "nozzle": mi.nozzle.model_dump(mode="python")}
    return module.solve(mi, {}, {}, None).values, inputs


def test_eng_round_trip(solved):
    v, _ = solved
    text = export.to_eng(v)
    m = eng.read(text)[0]
    assert eng.write(m) == text
    assert len(m["points"]) <= 32 and m["points"][-1][1] == 0.0
    assert m["diameter_m"] == pytest.approx(0.0822) and m["propellant_mass_kg"] == pytest.approx(v["hardware"]["propellant_mass_kg"], abs=1e-4)
    assert m["total_mass_kg"] == pytest.approx(v["hardware"]["loaded_mass_kg"], abs=1e-4)
    assert m["total_impulse_Ns"] == pytest.approx(v["nominal"]["total_impulse_Ns"], rel=0.005)


def test_eng_errors():
    for bad, code in (("", "ENG_NO_MOTOR"), ("K1 54 300 P 1 2 X\n 0.5 100\n", "ENG_NO_END"),
                      ("K1 54 300 P 1\n", "ENG_BAD_HEADER"), ("K1 54 300 P 1 2 X\n 0.5 100\n 0.4 0\n", "ENG_BAD_POINT"),
                      ("K1 54 300 P 2 1 X\n 0.5 100\n 0.6 0\n", "ENG_BAD_HEADER"), (b"\x00\x01", "BAD_FILE")):
        with pytest.raises(MotorFileError) as e:
            eng.read(bad)
        assert e.value.code == code, bad


def test_rse_csv(solved):
    v, _ = solved
    root = ET.fromstring(export.to_rse(v))
    e = root.find(".//engine")
    assert float(e.get("Itot")) == pytest.approx(v["nominal"]["total_impulse_Ns"], rel=1e-6)
    ms = [float(x.get("m")) for x in root.iter("eng-data")]
    assert all(a >= b for a, b in zip(ms, ms[1:]))
    back = export.read_csv(export.to_csv(v))
    assert back["pc_Pa"] == v["nominal"]["curves"]["pc_Pa"]
    assert {"t_s", "pc_Pa", "thrust_amb_N", "kn", "mass_flux_kg_m2s", "port_to_throat"} <= set(back)


def test_dxf_round_trip(solved):
    v, inputs = solved
    texts = export.to_dxf(v, inputs)
    assert set(texts) == {"section", "port"}
    for name, ents in (("section", export.section_entities(inputs)), ("port", export.port_entities(inputs))):
        doc = dxf_min.read(texts[name])
        lines = [e for e in ents if e[0] != "circle"]
        assert len(doc["polylines"]) == len(lines)
        for e, got in zip(lines, doc["polylines"]):
            want = [[e[1], e[2]], [e[3], e[4]]] if e[0] == "line" else e[1]
            assert max(math.dist(a, b) for a, b in zip(want, got["points"])) < 1e-9
        for e, c in zip([e for e in ents if e[0] == "circle"], doc["circles"]):
            assert c["radius"] == pytest.approx(e[3], abs=1e-9)


def test_dxf_port_polygons_from_lines_and_bulges():
    d = ("0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n"
         "0\nLINE\n8\n0\n10\n0\n20\n0\n11\n10\n21\n0\n0\nLINE\n8\n0\n10\n10\n20\n0\n11\n10\n21\n10\n"
         "0\nLINE\n8\n0\n10\n10\n20\n10\n11\n0\n21\n10\n0\nLINE\n8\n0\n10\n0\n20\n10\n11\n0\n21\n0\n"
         "0\nLWPOLYLINE\n8\n0\n70\n1\n10\n20\n20\n0\n42\n1\n10\n30\n20\n0\n42\n1\n0\nTEXT\n8\n0\n0\nENDSEC\n0\nEOF\n")
    doc = dxf_min.read(d)
    polys, warnings = dxf_min.port_polygons(doc)
    from rocketstudio.solid.grains import polygon_area
    areas = sorted(abs(polygon_area(p)) for p in polys)
    assert areas[1] == pytest.approx(1e-4, rel=1e-9)                     # 10 mm square
    assert areas[0] == pytest.approx(math.pi * 0.005 ** 2, rel=2e-3)     # two half-circle bulges
    assert any("TEXT" in w for w in warnings)
    with pytest.raises(MotorFileError):
        dxf_min.port_polygons(dxf_min.read("0\nSECTION\n2\nENTITIES\n0\nLINE\n10\n0\n20\n0\n11\n1\n21\n1\n0\nENDSEC\n"))


GOOD = sorted(p for p in RIC.glob("*.ric") if p.stem != "unsupported_conical")


@pytest.mark.parametrize("path", GOOD, ids=[p.stem for p in GOOD])
def test_ric_import_and_simulate(path):
    r = ric.read(path.read_bytes(), path.name)
    v = checks.solve(r["inputs"], dict(r["settings"], map_size=192)).values
    assert v["nominal"]["total_impulse_Ns"] > 0
    assert v["source_kind"] == "screening" and v["badge"] == "ESTIMATE"


def test_ric_unsupported_and_unsafe():
    with pytest.raises(MotorFileError) as e:
        ric.read((RIC / "unsupported_conical.ric").read_bytes())
    assert e.value.code == "RIC_UNSUPPORTED_GRAIN" and "Conical" in e.value.message
    for text, code in (("data: !!python/object/apply:os.getcwd []\n", "RIC_UNSAFE_TAG"),
                       ("a: &x [1]\nb: *x\n", "RIC_ALIASES"), ("[" * 100 + "]" * 100, "RIC_TOO_DEEP"),
                       ("just text", "RIC_NOT_MOTOR"), (":\n- [", "RIC_NOT_YAML")):
        with pytest.raises(MotorFileError) as e:
            ric.read(text)
        assert e.value.code == code, text
