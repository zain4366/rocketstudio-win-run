"""MOT-02 / QA-02: the motor-file readers the library uses. RASP read leniently (OpenRocket's rules,
each repair named), RockSim .rse read with a hardened XML parse, and a fuzz run per format."""

import sys
from pathlib import Path

import pytest

from rocketstudio.io import eng, rse
from rocketstudio.io.errors import MotorFileError
from rocketstudio.motors import curve

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fuzz"))
import fuzz_motor_files as fz  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]


def test_strict_mode_is_unchanged():
    with pytest.raises(MotorFileError) as ei:
        eng.read("K1 54 300 P 1 2 X\n 0.0 100\n 0.6 0\n")
    assert ei.value.code == "ENG_BAD_POINT"
    with pytest.raises(MotorFileError) as ei:
        eng.read("K1 54 300 P 1 2 X\n 0.5 100\n")
    assert ei.value.code == "ENG_NO_END"


def test_lenient_rasp_repairs_are_named_and_add_no_impulse():
    text = ("; maker's comment\nA8 18 70 3-5 0.0033 0.0161 FX ; trailing\n 0.0 0.0\n 0.1 10 ; inline\n 0.5 4\n"
            "B6 18 70 0-4 0.006 0.02 FX\n 0 12\n 0.4 12\n 0.4 6\n 0.8 6\n")
    a, b = eng.read(text, strict=False)
    assert a["designation"] == "A8" and a["comments"] == ["maker's comment"]
    assert "an explicit (0, 0) point: kept as the origin" in a["repairs"]
    assert a["points"][-1] == [0.5, 0.0] and any("did not end" in r for r in a["repairs"])
    assert a["total_impulse_Ns"] == pytest.approx(0.5 * 10 * 0.1 + 0.5 * 14 * 0.4)
    assert b["points"][0] == [0.0, 12.0] and any("starts at that thrust" in r for r in b["repairs"])
    assert any("step" in r for r in b["repairs"])
    assert b["total_impulse_Ns"] == pytest.approx(12 * 0.4 + 6 * 0.4)
    assert curve.impulse(b["points"]) == pytest.approx(b["total_impulse_Ns"])


def test_lenient_rasp_keeps_a_zero_inside_the_curve():
    m = eng.read("D12 24 70 3-5-7 0.021 0.042 FX\n 0.1 25\n 0.5 0\n 1.2 10\n 1.6 0\n", strict=False)
    assert len(m) == 1 and m[0]["burn_time_s"] == 1.6


def test_rse_reads_our_own_writer_and_the_fixtures():
    for p in sorted((ROOT / "data/motors/generic").glob("*.rse")):
        m = rse.read(p.read_bytes())[0]
        e = eng.read((p.with_suffix(".eng")).read_bytes())[0]
        assert m["designation"] == e["designation"]
        assert m["stated"]["total_impulse_Ns"] == pytest.approx(curve.impulse(m["points"]), rel=0.01)
        assert m["mass_kg"] and m["mass_kg"][0][1] > m["mass_kg"][-1][1]
    from rocketstudio.net import fixture
    ms = fixture.make_motors(seed=3, n=4)
    for x in ms:
        m = rse.read(fixture.rse_text(x, x["_files"][0]["points"]))[0]
        assert curve.impulse(m["points"]) == pytest.approx(fixture._impulse(x["_files"][0]["points"]), rel=1e-6)


@pytest.mark.parametrize("bad,codename", [
    (b'<!DOCTYPE x [<!ENTITY a "b">]><engine-database/>', "RSE_DTD"),
    (b"<engine-database><engine-list/></engine-database>", "RSE_NO_ENGINE"),
    (b"<engine-database><engine code='X' dia='18' len='70'><data><eng-data t='0.1' f='1'/></data></engine></engine-database>", "RSE_NO_DATA"),
    (b"<engine-database><engine code='X' dia='0' len='70'/></engine-database>", "RSE_BAD_HEADER"),
    (b"<engine-database><engine code='X' dia='18' len='70'><data><eng-data t='0.2' f='1'/><eng-data t='0.1' f='0'/></data></engine></engine-database>", "RSE_BAD_POINT"),
    (b"<engine-database><engine code='X' dia='nan' len='70'/></engine-database>", "RSE_BAD_NUMBER"),
    (b"<engine", "RSE_BAD_XML"),
    (b'<?xml version="1.0" encoding="UTF0.0.0"?><engine', "RSE_BAD_XML"),
])
def test_rse_refuses_malformed_files(bad, codename):
    with pytest.raises(MotorFileError) as ei:
        rse.read(bad)
    assert ei.value.code == codename


@pytest.mark.parametrize("kind", ["eng", "rse", "tc"])
def test_fuzz_no_crash(kind):
    r = fz.run(kind, 400, seed=3)
    assert r["other_exceptions"] == 0, r["example"]
    assert r["timeouts"] == 0 and r["accepted"] > 0 and r["typed_errors"] > 0


def test_fuzz_library_import_stays_consistent(tmp_path):
    r = fz.library_import(tmp_path, n=120)
    assert r["crashed"] == 0 and r["index_consistent"] is True
