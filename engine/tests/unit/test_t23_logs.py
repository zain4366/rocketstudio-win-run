"""FLT-22: altimeter and tracker logs. The real MIT files in validation/flight_ext/logs; the other makers' files are read by run_T23."""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "t23"))

import fetch_logs  # noqa: E402
import log_variants  # noqa: E402
from rocketstudio.flight import logs  # noqa: E402

SRC = [r for r in fetch_logs.sources() if r["in_repository"]]
RAW = {r["id"]: fetch_logs.load(r, None) for r in SRC}
NAMES = ("semicolon", "decimal_comma", "semicolon_decimal_comma", "no_header")


@pytest.mark.parametrize("row", SRC, ids=lambda r: r["id"])
def test_real_file_and_every_resaved_form(row):
    raw = RAW[row["id"]]
    log = logs.read(raw)
    assert (log.maker, log.rows_read, log.sha256) == (row["maker"], log.rows_in_file, row["sha256"])
    assert log.summary()["max_height_m"] == pytest.approx(row["max_height_m"], rel=1e-6) if row.get("max_height_m") else log.summary()["max_height_m"] > 100
    for name in NAMES:
        data = log_variants.variant(row, raw, name)
        try:
            again = logs.read(data)
        except logs.LogError as exc:
            assert exc.code == "NEEDS_MAPPING" and name == "no_header" and exc.preview["columns"]
            again = logs.read(data, mapping=log_variants.by_hand(row))
            assert again.mapping == "by hand"
        assert again.digest() == log.digest(), name


def test_utf16_and_bom_are_read():
    raw = RAW["rrc3-juno3"]
    ref = logs.read(raw).digest()
    for enc in ("utf-16", "utf-16-le", "utf-8-sig"):
        assert logs.read(raw.decode("latin-1").encode(enc)).digest() == ref, enc


def _eggtimer(rows):
    return "T,Alt,Veloc,Filt_Alt,FVeloc,LDA,LowV,Apogee,N-O,Drogue,Main\n" + "\n".join(rows)


def test_eggtimer_units_events_and_stated_apogee():
    g = logs.read(_eggtimer([f"{50 * i},{min(i, 100) * 10},{0},{0},{100.0},{0},{0},{1000 if i == 100 else 0},0,0,0" for i in range(200)]))
    assert g.maker == "Eggtimer" and g.traces["height_m"]["t"][1] == pytest.approx(0.05) and g.stated["apogee_m"] == pytest.approx(304.8)
    assert g.summary()["max_height_m"] == pytest.approx(304.8) and g.traces["speed_m_s"]["v"][0] == pytest.approx(30.48)
    assert g.events == [{"t_s": pytest.approx(5.0), "name": "apogee"}]


def test_rows_out_of_order_are_sorted_not_dropped_and_said():
    rows = [f"{t:g},{10 * t},{1000 - t},{0},20,-,9" for t in (1, 10, 100, 2, 20, 3)]
    head = "Time,Altitude,Pressure,Velocity,Temperature,Events,Voltages\n"
    g = logs.read(head + "\n".join(rows))
    assert g.traces["height_m"]["t"] == [1, 2, 3, 10, 20, 100] and g.rows_read == 6 and any("time order" in n for n in g.notes)


def test_a_pressure_spike_stays_in_the_trace_but_not_in_the_peak():
    h = {"t": [i * 0.05 for i in range(200)], "v": [float(i) for i in range(200)]}
    h["v"][150] = 9000.0
    assert logs.spikes(h) == {150}
    gap = {"t": [0.0, 0.05, 5.0, 5.05], "v": [0.0, 1.0, 20000.0, 20001.0]}
    assert logs.spikes(gap) == set()


@pytest.mark.parametrize("data, code", [
    (b"", "EMPTY"), (b"\x00\x01\x02\x03\x00\x05", "NOT_TEXT"), (b"hello\nworld\n", "NO_COLUMNS"), (b"a,b\nc,d\ne,f\n", "NO_ROWS"),
    (b"foo,bar\n1,2\n2,3\n3,4\n", "NEEDS_MAPPING"), (b"1,2\n2,3\n3,4\n", "NEEDS_MAPPING")])
def test_refusals(data, code):
    with pytest.raises(logs.LogError) as e:
        logs.read(data)
    assert e.value.code == code


def test_mapping_is_checked():
    data = b"foo,bar\n1,2\n2,3\n3,4\n"
    ok = [{"index": 0, "quantity": "time", "unit": "s"}, {"index": 1, "quantity": "height_m", "unit": "ft"}]
    assert logs.read(data, mapping={"columns": ok}).traces["height_m"]["v"] == [pytest.approx(x * 0.3048) for x in (2, 3, 4)]
    for bad in ([ok[1]], [ok[0], {**ok[1], "unit": "V"}], [ok[0], {**ok[1], "index": 7}], [ok[0], ok[1], ok[1]], [ok[0], {**ok[1], "quantity": "x"}], "x"):
        with pytest.raises(logs.LogError) as e:
            logs.read(data, mapping={"columns": bad})
        assert e.value.code == "BAD_MAPPING"


def test_random_text_never_escapes_as_another_error():
    rng = random.Random(3)
    base = RAW["raven-ndrt"][:4000].decode("latin-1")
    for i in range(300):
        s = list(base[: rng.randrange(1, 4000)])
        for _ in range(rng.randrange(1, 40)):
            s[rng.randrange(len(s))] = rng.choice(";,\t\"'#b01.eE-+\n\x7fÿ")
        try:
            logs.read("".join(s))
        except logs.LogError:
            pass


def test_merge_finds_the_offset_and_keeps_every_row():
    f = lambda t: 50.0 * math.sin(0.7 * t) * math.exp(-0.05 * t) + 9.8
    mk = lambda ts, off: logs.Log("Featherweight", "x", {"accel_axial_m_s2": {"t": [t - off for t in ts], "v": [f(t) for t in ts]}},
                                  rows_in_file=len(ts), rows_read=len(ts))
    low, high = mk([0.05 * i for i in range(600)], 0.0), mk([2.0 + 0.0025 * i for i in range(4000)], 0.3125)
    log, info = logs.merge(low, high)
    assert abs(info["offset_s"] - 0.3125) < 0.025 and info["rows_low"] == 600 and info["rows_high"] == 4000
    assert len(log.traces["accel_axial_m_s2"]["t"]) == 4000 and len(log.traces["accel_axial_m_s2 (slow)"]["t"]) == 600
    with pytest.raises(logs.LogError):
        logs.merge(low, logs.Log("x", "x", {"voltage_v": {"t": [0, 1], "v": [1, 1]}}))


GPX = """<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1" version="1.1" creator="t"><trk><trkseg>{}</trkseg></trk></gpx>"""
KML = """<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><LineString><coordinates>{}</coordinates></LineString></Placemark></kml>"""


def test_trackers():
    pts = [(32.99 + 0.0001 * min(i, 30), -106.97, 1400.0 + i) for i in range(40)]
    gpx = GPX.format("".join(f'<trkpt lat="{a}" lon="{b}"><ele>{c}</ele><time>2026-06-20T10:00:{i:02d}Z</time></trkpt>' for i, (a, b, c) in enumerate(pts)))
    kml = KML.format(" ".join(f"{b},{a},{c}" for a, b, c in pts))
    for text in (gpx, kml):
        t = logs.track(text)
        assert len(t["points"]) == 40 and t["landing"]["lat"] == pytest.approx(32.993, abs=1e-9) and t["landing"]["points"] >= 10
    assert logs.track(gpx)["points"][5]["t_s"] == 5.0
    for bad, code in (("<!DOCTYPE x><gpx/>", "XML_REFUSED"), ("<gpx>", "BAD_XML"), ("<html></html>", "BAD_XML"), ("<gpx></gpx>", "NO_TRACK"),
                      (KML.format("200,95,1 1,2,3"), "BAD_TRACK")):
        with pytest.raises(logs.LogError) as e:
            logs.track(bad)
        assert e.value.code == code
