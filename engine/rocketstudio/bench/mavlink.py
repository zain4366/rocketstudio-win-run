"""MAVLink 2 as PX4's hardware-in-the-loop reads it: HEARTBEAT, HIL_SENSOR and HIL_GPS out, HIL_ACTUATOR_CONTROLS and STATUSTEXT back.

The layouts and the check bytes are the public message definitions (mavlink.io, common.xml); no code of the MAVLink project is used. A packet: 0xFD, payload length, 0, 0, sequence, system,
component, message number (3 bytes), payload with its zeros at the end cut off, CRC-16/MCRF4XX over everything after the first byte and the message's check byte.
Body axes are MAVLink's: x to the nose, y and z across it. The magnetometer's and the airspeed's bits stay off: neither is simulated."""

from __future__ import annotations

import math
import re
import struct

import numpy as np

from .settings import BITS, Mavlink

HEARTBEAT, HIL_ACTUATOR_CONTROLS, HIL_SENSOR, HIL_GPS, STATUSTEXT = 0, 93, 107, 113, 253
# number: (check byte, layout in wire order, name)
MESSAGES = {HEARTBEAT: (50, "<IBBBBB", "HEARTBEAT"), HIL_ACTUATOR_CONTROLS: (47, "<QQ16fB", "HIL_ACTUATOR_CONTROLS"), HIL_SENSOR: (108, "<Q13fIB", "HIL_SENSOR"),
            HIL_GPS: (124, "<QiiiHHHhhhHBBBH", "HIL_GPS"), STATUSTEXT: (83, "<B50sHB", "STATUSTEXT")}
# HIL_SENSOR's bits for what is new
NEW = {"accelerometer": 0b111, "gyroscope": 0b111 << 3, "barometer": (1 << 9) | (1 << 11) | (1 << 12)}     # absolute pressure, pressure altitude, temperature
UNKNOWN = 65535
PLAIN = re.compile(rb"[\x20-\x7e\t]*\Z")


def crc(data: bytes) -> int:
    c = 0xFFFF
    for b in data:
        t = b ^ (c & 0xFF)
        t = (t ^ (t << 4)) & 0xFF
        c = ((c >> 8) ^ (t << 8) ^ (t << 3) ^ (t >> 4)) & 0xFFFF
    return c


def packet(number: int, values: tuple, seq: int, system: int, component: int) -> bytes:
    extra, layout, _ = MESSAGES[number]
    payload = struct.pack(layout, *values).rstrip(b"\0") or b"\0"
    head = struct.pack("<BBBBBBBHB", 0xFD, len(payload), 0, 0, seq & 0xFF, system, component, number & 0xFFFF, number >> 16)
    return head + payload + struct.pack("<H", crc(head[1:] + payload + bytes([extra])))


def _course(e: float, n: float) -> int:
    return UNKNOWN if math.hypot(e, n) < 0.5 else int(round(math.degrees(math.atan2(e, n)) % 360.0 * 100.0)) % 36000


def _short(x: float) -> int:
    return int(min(max(round(x), -32768), 32767))


def last_number(frame: bytes) -> int:
    """The sequence number of the last packet in a line of ours."""
    at = 0
    while (after := at + 12 + frame[at + 1]) < len(frame):
        at = after
    return frame[at + 4]


def encode(trace, cfg: Mavlink, t0: float | None = None, seq: int = 0, second: int = -1) -> list[bytes]:
    """The packets of each moment of the trace, joined; a HEARTBEAT opens the stream and every full second. `t0`, `seq`, `second`: where a stream that goes on has its clock's zero, its next
    sequence number and its last full second."""
    from .text import axes
    from .trace import pressure_altitude, standard_temperature
    n, zero = len(trace), np.zeros((len(trace), 3))
    acc = axes(np.nan_to_num(trace.values.get("accelerometer", zero)), "+x")
    gyr = axes(np.nan_to_num(trace.values.get("gyroscope", zero)), "+x")
    p = trace.values["barometer"][:, 0] if "barometer" in trace.values else np.full(n, math.nan)
    height, temperature = np.nan_to_num(pressure_altitude(p)), np.nan_to_num(standard_temperature(p) - 273.15)
    p = np.nan_to_num(p)
    gps = trace.values.get("gnss")
    clock = np.round((trace.t - (trace.t[0] if t0 is None else t0)) * 1e6).astype(np.int64)
    acc, gyr, vel = acc.tolist(), gyr.tolist(), trace.velocity.tolist()
    out = []
    imu = BITS["accelerometer"] | BITS["gyroscope"] | BITS["barometer"]
    for i in range(n):
        new, us, parts = int(trace.new[i]), int(clock[i]), []

        def add(number: int, values: tuple) -> None:
            nonlocal seq
            parts.append(packet(number, values, seq, cfg.system, cfg.component))
            seq += 1
        if us // 1_000_000 > second:
            second = us // 1_000_000
            add(HEARTBEAT, (0, 6, 8, 0, 4, 3))                                                    # a ground station, no autopilot, active, MAVLink 3 as its version field
        if new & imu:
            bits = sum(NEW[k] for k in NEW if new & BITS[k])
            add(HIL_SENSOR, (us, *acc[i], *gyr[i], 0.0, 0.0, 0.0, float(p[i]) / 100.0, 0.0, float(height[i]), float(temperature[i]), bits, 0))
        if new & BITS["gnss"]:
            lat, lon, alt = gps[i].tolist()
            e, no, up = vel[i]
            add(HIL_GPS, (us, round(lat * 1e7), round(lon * 1e7), round(alt * 1e3), max(1, min(UNKNOWN - 1, round(trace.gnss_sd[0] * 100))), max(1, min(UNKNOWN - 1, round(trace.gnss_sd[1] * 100))),
                          min(UNKNOWN - 1, round(math.sqrt(e * e + no * no + up * up) * 100)), _short(no * 100), _short(e * 100), _short(-up * 100), _course(e, no), 3, 10, 0, 0))
        out.append(b"".join(parts))
    return out


class Parser:
    """Packets out of a stream of bytes: feed(data) -> [(number, values)]. What is not a whole packet with the right check value is passed over; printable text between packets
    comes out as (None, line)."""

    def __init__(self):
        self.buffer, self.text, self.bad, self.unknown = b"", b"", 0, 0

    def _plain(self, data: bytes) -> list:
        out = []
        self.text += data
        while b"\n" in self.text:
            line, self.text = self.text.split(b"\n", 1)
            line = PLAIN.search(line.rstrip(b"\r")).group()                         # after the last byte that is no text: the rest of a broken packet may stand before it
            if line:
                out.append((None, line.decode("ascii")))
        self.text = self.text[-400:]
        return out

    def feed(self, data: bytes) -> list:
        self.buffer += data
        out: list = []
        while self.buffer:
            i = self.buffer.find(b"\xfd")
            if i != 0:
                out += self._plain(self.buffer if i < 0 else self.buffer[:i])
                self.buffer = b"" if i < 0 else self.buffer[i:]
                continue
            if len(self.buffer) < 12:
                break
            size = self.buffer[1]
            signed = 13 if self.buffer[2] & 1 else 0
            if len(self.buffer) < 12 + size + signed:
                break
            number = int.from_bytes(self.buffer[7:10], "little")
            body, given = self.buffer[1:10 + size], int.from_bytes(self.buffer[10 + size:12 + size], "little")
            m = MESSAGES.get(number)
            if m is None:                                                          # its check byte is not known here: pass over it when another packet follows, or over one byte
                follows = self.buffer[12 + size + signed:13 + size + signed]
                self.unknown += follows in (b"", b"\xfd")
                self.buffer = self.buffer[12 + size + signed:] if follows in (b"", b"\xfd") else self.buffer[1:]
                continue
            if crc(body + bytes([m[0]])) != given:
                self.bad += 1
                self.buffer = self.buffer[1:]
                continue
            payload = self.buffer[10:10 + size].ljust(struct.calcsize(m[1]), b"\0")[:struct.calcsize(m[1])]
            out.append((number, struct.unpack(m[1], payload)))
            self.buffer = self.buffer[12 + size + signed:]
        return out


def status_text(values: tuple) -> str:
    return values[1].split(b"\0", 1)[0].decode("utf-8", "replace")


class Reader:
    """HIL_SENSOR and HIL_GPS back to readings, for the practice computer: the same dicts as text.Reader gives."""

    def __init__(self, _cfg: Mavlink | None = None):
        self.parser = Parser()

    @property
    def bad(self) -> int:
        return self.parser.bad

    def feed(self, data: bytes) -> list[dict]:
        from .text import back
        out = []
        for number, v in self.parser.feed(data):
            if number == HIL_SENSOR:
                r, bits = {"clock": v[0] / 1e6}, v[14]
                if bits & NEW["accelerometer"]:
                    r.update(zip(("accel_x", "accel_y", "accel_z"), back(np.array([v[1:4]]), "+x")[0].tolist()))
                if bits & NEW["gyroscope"]:
                    r.update(zip(("gyro_x", "gyro_y", "gyro_z"), back(np.array([v[4:7]]), "+x")[0].tolist()))
                if bits & (1 << 9):
                    r["pressure"] = v[10] * 100.0
                r["fresh"] = float(sum(BITS[k] for k in NEW if bits & NEW[k]))
                out.append(r)
            elif number == HIL_GPS:
                out.append({"clock": v[0] / 1e6, "latitude": v[1] / 1e7, "longitude": v[2] / 1e7, "gnss_altitude": v[3] / 1e3, "fresh": float(BITS["gnss"])})
        return out
