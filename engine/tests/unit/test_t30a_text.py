"""T30a: the text lines, byte by byte."""

from __future__ import annotations

import math
import re

import numpy as np
import pytest
from pydantic import ValidationError

from rocketstudio.api.t30a import example_trace
from rocketstudio.bench import example, text
from rocketstudio.bench.settings import AXES, BITS, COLUMNS, BenchInputs, Text, column
from t30a_helpers import G0, ROOT, small

SENSORS = [{"id": "accelerometer", "rate_hz": 100.0, "on": True}, {"id": "gyroscope", "rate_hz": 100.0, "on": True}, {"id": "barometer", "rate_hz": 50.0, "on": True}, {"id": "gnss", "rate_hz": 10.0, "on": True}]


def lines(tr, **kw) -> list[str]:
    return [b.decode("ascii") for b in text.encode(tr, Text.model_validate(kw))]


def col(key, unit=None, digits=None) -> dict:
    return column(key, unit, digits)


def test_check_values_of_the_books():
    assert text.check_value("crc16", b"123456789") == "29B1"                                                      # CRC-16/CCITT-FALSE's own check value
    assert text.check_value("xor", b"$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,") == "47"         # NMEA 0183's well-known sentence
    assert text.check_value("none", b"abc") == "" and text.check_value("xor", b"") == "00"


def test_the_document_shows_the_lines_that_go_out():
    doc = (ROOT / "docs" / "flight_computer_bench.md").read_text(encoding="utf-8")
    tr = example_trace({"latitude_deg": 32.94, "longitude_deg": -106.91, "elevation_m": 1401.0}, SENSORS)
    assert "```\n" + "".join(lines(tr)[:4]) + "```" in doc
    for key, (_, _, units) in COLUMNS.items():
        row = next(ln for ln in doc.splitlines() if ln.startswith("|") and f"`{key}`" in ln)
        assert row.rstrip(" |").split("|")[-1].strip() == ", ".join(u for u in units if u != "1") or list(units) == ["1"], row


def test_one_line_per_moment_and_who_is_new():
    tr = small()
    got = [re.fullmatch(r"(\d+),(-?[\d.]+),(\d+)\n", x).groups() for x in lines(tr, columns=[col("clock", "ms"), col("time", "s"), col("fresh")], prefix="", check="none")]
    assert len(got) == len(tr) == 61
    assert [int(a) for a, _, _ in got] == [10 * i for i in range(61)] and float(got[0][1]) == -0.1
    assert [int(c) for *_, c in got[:11]] == [15, 3, 7, 3, 7, 3, 7, 3, 7, 3, 15]
    assert tr.samples() == {"accelerometer": 61, "gyroscope": 61, "barometer": 31, "gnss": 7}


def test_the_last_reading_again_or_empty_cells():
    cols = [col("line"), col("pressure", "Pa", 1), col("accel_x", "m/s2", 2)]
    assert [x.strip() for x in lines(small(), columns=cols, prefix="", check="none")[:3]] == ["0,101325.0,0.00", "1,101325.0,0.01", "2,101322.0,0.02"]
    assert [x.strip() for x in lines(small(), columns=cols, prefix="", check="none", missing="empty")[:3]] == ["0,101325.0,0.00", "1,,0.01", "2,101322.0,0.02"]
    early = small(late_gnss=True)                                                                                  # nothing from the GNSS in the first lines
    assert lines(early, columns=[col("latitude")], prefix="", check="none")[4:6] == ["\n", "32.940005\n"]
    assert lines(early, columns=[col("latitude")], prefix="", check="none", separator="space")[4] == "nan\n"


@pytest.mark.parametrize("separator,end,check", [("comma", "lf", "xor"), ("semicolon", "crlf", "crc16"), ("tab", "lf", "none"), ("space", "crlf", "xor")])
def test_lines_read_back(separator, end, check):
    tr, fmt = small(), Text.model_validate({"separator": separator, "end": end, "check": check})
    r = text.Reader(fmt)
    data = text.header(fmt) + b"".join(text.encode(tr, fmt))
    got = [x for i in range(0, len(data), 7) for x in r.feed(data[i:i + 7])]                                       # in pieces, as a port gives them
    assert len(got) == len(tr) and r.bad == 0
    for i, x in enumerate(got):
        assert abs(x["accel_z"] - tr.values["accelerometer"][i, 2]) <= 0.005 + 1e-9 and abs(x["pressure"] - tr.values["barometer"][i, 0]) <= 0.05 + 1e-9 and int(x["fresh"]) == tr.new[i]


def test_a_broken_line_is_left_out():
    fmt = Text()
    r = text.Reader(fmt)
    a, b, c = text.encode(small(), fmt)[:3]
    assert len(r.feed(a + b.replace(b"$SIM,10", b"$SIM,11") + c)) == 2 and r.bad == 1
    assert r.feed(b"$SIM,1,2*00\n") == [] and r.bad == 2


@pytest.mark.parametrize("nose", AXES)
def test_the_boards_axes_are_a_turn(nose):
    m = text.axes(np.eye(3), nose).T                                                                              # the board's axes, each written in the rocket's
    assert np.allclose(m @ m.T, np.eye(3)) and np.linalg.det(m) == pytest.approx(1.0)
    v = np.zeros(3)
    v["xyz".index(nose[1])] = 1.0 if nose[0] == "+" else -1.0
    assert np.allclose(text.axes(np.array([[0.0, 0.0, 1.0]]), nose)[0], v)
    x = np.array([[1.0, -2.0, 3.0]])
    assert np.allclose(text.back(text.axes(x, nose), nose), x)


def test_units_and_digits():
    tr = small()
    row = lines(tr, columns=[col("accel_z", "g", 5), col("accel_z", "mg", 1), col("gyro_z", "deg/s", 4), col("pressure", "hPa", 3), col("pressure_altitude", "ft", 2), col("latitude", "1e-7 deg"), col("gnss_altitude", "mm")],
                prefix="", check="none")[10].strip().split(",")
    assert row[0] == f"{(G0 + 0.3) / G0:.5f}" and row[1] == f"{(G0 + 0.3) / G0 * 1e3:.1f}" and row[2] == f"{math.degrees(-0.03):.4f}" and row[3] == f"{(101325 - 15) / 100:.3f}"
    assert float(row[4]) == pytest.approx(15 / (1.225 * G0) / 0.3048, abs=0.02) and row[5] == "329400100" and row[6] == "1406000"
    assert text.number(-0.0004, 2) == "0.00" and text.number(-0.006, 2) == "-0.01" and "e" not in text.number(1e-9, 3)


def test_names_and_header():
    fmt = Text.model_validate({"columns": [col("accel_z", "m/s2"), col("latitude", "1e-7 deg"), col("fresh")], "separator": "semicolon", "header": True})
    assert text.header(fmt) == b"#accel_z_m_s2;latitude_1e7_deg;fresh\n"
    assert all(re.fullmatch(r"[a-z]\w*", n) for n in text.names(Text.model_validate({"columns": [col(k, u) for k, (_, _, us) in COLUMNS.items() for u in us]})))


@pytest.mark.parametrize("bad", [{"columns": []}, {"columns": [col("line"), col("line")]}, {"prefix": "$A B"}, {"prefix": "A*"}, {"prefix": "A,B"}, {"separator": "space", "missing": "empty"},
                                 {"columns": [{"key": "line", "unit": "s"}]}, {"columns": [{"key": "magnet_x", "unit": "T"}]}, {"columns": [{**col("line"), "digits": 10}]}, {"colour": "red"}])
def test_formats_that_nobody_could_read(bad):
    with pytest.raises(ValidationError):
        Text.model_validate(bad)


@pytest.mark.parametrize("check,has,has_not", [("xor", "XORed", "0x1021"), ("crc16", "0x1021", "XORed"), ("none", "benchRead", "benchCheck")])
def test_the_example_receiver_is_made_for_the_format(check, has, has_not):
    inp = BenchInputs.model_validate({"text": {"check": check, "separator": "tab", "prefix": "$A"}, "serial": {"baud": 57600}})
    src = example.receiver(inp, "FIRED 1")
    assert has in src and has_not not in src and "Serial.begin(57600)" in src and 'Serial.println("FIRED 1")' in src and "'\\t'" in src
    assert all(f"  double {n};" in src for n in text.names(inp.text)) and src.count("{") == src.count("}")
    assert "HIL_SENSOR" in example.receiver(BenchInputs(format="mavlink"))


def test_bits():
    assert BITS == {"accelerometer": 1, "gyroscope": 2, "barometer": 4, "gnss": 8}
