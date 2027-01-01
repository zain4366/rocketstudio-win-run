"""T30a: the MAVLink packets against those that the MAVLink project's own pymavlink 2.4.50 writes for the same values (written down here once; the package is not needed)."""

from __future__ import annotations

import struct

import numpy as np
import pytest

from rocketstudio.bench import mavlink as M
from rocketstudio.bench.settings import Mavlink
from t30a_helpers import small

BY_PYMAVLINK = [
    (M.HEARTBEAT, (0, 6, 8, 0, 4, 3), 0, "fd09000000ffbe0000000000000006080004033d48"),
    (M.HIL_SENSOR, (1234567, 1.5, -2.25, 9.75, 0.125, -0.5, 3.0, 0, 0, 0, 887.65, 0, 1093.5, 8.0, 0x1A3F, 0), 7,
     "fd3e000007ffbe6b000087d61200000000000000c03f000010c000001c410000003e000000bf000040400000000000000000000000009ae95d440000000000b08844000000413f1a82c9"),
    (M.HIL_GPS, (1234567, 329400001, -1069100002, 1450250, 100, 200, 12345, -300, 400, -12340, 12687, 3, 10, 0, 0), 8,
     "fd24000008ffbe71000087d6120000000000c13ea2131ed446c00a2116006400c8003930d4fe9001cccf8f31030a8b26"),
    (M.HIL_ACTUATOR_CONTROLS, (5000000, 0, 0.0, 1.0, *[0.0] * 14, 129), 9,
     "fd51000009ffbe5d0000404b4c00000000000000000000000000000000000000803f000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000081397e"),
    (M.STATUSTEXT, (6, b"EVENT DROGUE", 0, 0), 10, "fd0d00000affbefd0000064556454e542044524f4755456882"),
]


@pytest.mark.parametrize("number,values,seq,want", BY_PYMAVLINK)
def test_packets(number, values, seq, want):
    data = M.packet(number, values, seq, 255, 190)
    assert data.hex() == want
    (n, got), = M.Parser().feed(data)
    layout = M.MESSAGES[number][1]
    assert n == number and got == struct.unpack(layout, struct.pack(layout, *values))


def test_check_value_of_the_books():
    assert M.crc(b"123456789") == 0x6F91                                                       # CRC-16/MCRF4XX's own check value


def test_a_stream_reads_back():
    tr = small()
    p, back = M.Parser(), M.Reader()
    data = b"".join(M.encode(tr, Mavlink()))
    got = p.feed(data)
    assert [n for n, _ in got].count(M.HEARTBEAT) == 1 and p.bad == p.unknown == 0
    sensors, gps = [v for n, v in got if n == M.HIL_SENSOR], [v for n, v in got if n == M.HIL_GPS]
    assert len(sensors) == len(tr) == 61 and len(gps) == 7
    for i, v in enumerate(sensors):
        a = tr.values["accelerometer"][i]
        assert v[0] == i * 10_000 and v[1] == np.float32(a[2])                                 # x to the nose
        assert bool(v[14] & (1 << 9)) == (i % 2 == 0) and v[14] & (0b111 << 6) == 0 and v[14] & (1 << 10) == 0          # no magnetometer, no airspeed
    r = [x for x in back.feed(data) if "accel_z" in x]
    assert all(x["accel_z"] == pytest.approx(tr.values["accelerometer"][i, 2], rel=1e-6) and x["accel_x"] == pytest.approx(tr.values["accelerometer"][i, 0], abs=1e-6) for i, x in enumerate(r))
    v = gps[3]
    assert v[1:4] == (329400300, -1069100300, 1416000) and v[4:6] == (100, 200) and v[7:10] == (0, 0, -1200) and v[10] == M.UNKNOWN and v[11:13] == (3, 10)


def test_pieces_text_and_broken_packets():
    a = M.packet(M.STATUSTEXT, (6, b"EVENT MAIN", 0, 0), 1, 1, 1)
    b = M.packet(M.HEARTBEAT, (0, 2, 12, 81, 4, 3), 2, 1, 1)
    p = M.Parser()
    broken = b[:-1] + bytes([b[-1] ^ 1])
    data = b"boot: ready\r\n" + a + broken + b + b"done\n" + a
    out = [x for i in range(0, len(data), 5) for x in p.feed(data[i:i + 5])]
    assert [n for n, _ in out] == [None, M.STATUSTEXT, M.HEARTBEAT, None, M.STATUSTEXT] and p.bad == 1
    assert out[0][1] == "boot: ready" and out[3][1].endswith("done") and M.status_text(out[1][1]) == "EVENT MAIN"


def test_an_unknown_message_is_passed_over():
    unknown = bytes([0xFD, 3, 0, 0, 0, 1, 1, 30, 0, 0, 1, 2, 3, 0x12, 0x34])                    # ATTITUDE, whose check byte this app does not know
    b = M.packet(M.HEARTBEAT, (0, 2, 12, 81, 4, 3), 2, 1, 1)
    p = M.Parser()
    assert [n for n, _ in p.feed(unknown + b)] == [M.HEARTBEAT] and p.unknown == 1


def test_course():
    assert M._course(0.0, 1.0) == 0 and M._course(1.0, 0.0) == 9000 and M._course(-1.0, 0.0) == 27000 and M._course(0.1, 0.1) == M.UNKNOWN and M._course(-1e-6, 1.0) in (0, 35999)
