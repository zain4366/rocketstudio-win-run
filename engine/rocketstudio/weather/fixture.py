"""Development and tests only: generated weather and terrain files in the sources' own formats, for the fixture transport
(ROCKETSTUDIO_NET_FIXTURE; refused in the installed app). The numbers are made up from the pressure level and say so in their names; no
weather data is copied. Every GRIB2 record holds one value for the whole grid (0 bits per value), so a record is about 200 bytes.
"""

from __future__ import annotations

import json
import math
import re
import struct
import zlib
from datetime import datetime, timedelta

import numpy as np

from .sources import ERA5_LEVELS, HRRR_GRID, isa_pressure_hpa

GROUND_M = 1200.0
LEVELS = (1000, 975, 950, 925, 900, 875, 850, 825, 800, 750, 700, 650, 600, 550, 500, 400, 300, 250, 200, 100)


def truth(hpa: float) -> dict[str, float]:
    """The made-up weather: height from the standard atmosphere, 5 K warmer than it, wind growing with height."""
    lo, hi = -1000.0, 40000.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if isa_pressure_hpa(mid) > hpa else (lo, mid)
    z = 0.5 * (lo + hi)
    return {"HGT": round(z, 1), "TMP": round(max(216.65, 288.15 - 0.0065 * z) + 5.0, 2), "UGRD": round(2.0 + z / 1000.0, 2), "VGRD": round(-1.0 - z / 4000.0, 2)}


def _sm(v: int, n: int) -> bytes:
    return ((1 << (8 * n - 1)) | -v if v < 0 else v).to_bytes(n, "big")


def _sec(num: int, body: bytes) -> bytes:
    return (len(body) + 5).to_bytes(4, "big") + bytes([num]) + body


def grib(name: str, surface: tuple[int, float], value: float, run: datetime, f: int, lambert: bool) -> bytes:
    cat, num = {"TMP": (0, 0), "UGRD": (2, 2), "VGRD": (2, 3), "HGT": (3, 5), "PRES": (3, 0)}[name]
    s1 = _sec(1, struct.pack(">HHBBBHBBBBBBB", 7, 0, 2, 1, 1, run.year, run.month, run.day, run.hour, 0, 0, 0, 1))
    u6 = lambda x: _sm(round(x * 1e6), 4)
    earth = bytes([6]) + b"\xff" + b"\xff" * 4 + (b"\xff" + b"\xff" * 4) * 2
    if lambert:
        g = HRRR_GRID
        t = earth + struct.pack(">II", g["nx"], g["ny"]) + u6(g["lat1"]) + u6(g["lon1"]) + b"\x08" + u6(g["lad"]) + u6(g["lov"]) + struct.pack(">II", 3000000, 3000000) \
            + b"\x00\x40" + u6(g["latin1"]) + u6(g["latin2"]) + u6(-90.0) + u6(0.0)
        n, no = g["points"], 30
    else:
        t = earth + struct.pack(">II", 1440, 721) + struct.pack(">II", 0, 0xFFFFFFFF) + u6(90.0) + u6(0.0) + b"\x30" + u6(-90.0) + u6(359.75) + struct.pack(">II", 250000, 250000) + b"\x00"
        n, no = 1440 * 721, 0
    s3 = _sec(3, b"\x00" + n.to_bytes(4, "big") + b"\x00\x00" + no.to_bytes(2, "big") + t)
    s4 = _sec(4, struct.pack(">HHBBBBBHBBIBBIBBI", 0, 0, cat, num, 2, 0, 84, 0, 0, 1, f, surface[0], 0, round(surface[1]), 255, 0, 0))
    s5 = _sec(5, n.to_bytes(4, "big") + struct.pack(">H", 0) + struct.pack(">f", value * 100.0) + _sm(0, 2) + _sm(2, 2) + b"\x00\x00")
    body = s1 + s3 + s4 + s5 + _sec(6, b"\xff") + _sec(7, b"") + b"7777"
    return b"GRIB\x00\x00\x00\x02" + (16 + len(body)).to_bytes(8, "big") + body


def grib_file(run: datetime, f: int, lambert: bool) -> tuple[bytes, str]:
    recs = []
    for p in LEVELS:
        w = truth(p)
        recs += [(q, f"{p} mb", (100, p * 100.0), w[q]) for q in ("HGT", "TMP", "UGRD", "VGRD")]
    g = truth(isa_pressure_hpa(GROUND_M))
    recs += [("PRES", "surface", (1, 0), isa_pressure_hpa(GROUND_M) * 100.0), ("HGT", "surface", (1, 0), GROUND_M), ("TMP", "2 m above ground", (103, 2), g["TMP"]),
             ("UGRD", "10 m above ground", (103, 10), 2.5), ("VGRD", "10 m above ground", (103, 10), -1.0), ("PRES", "mean sea level", (1, 0), 101325.0)]
    out, idx = b"", []
    for k, (nm, lv, sf, v) in enumerate(recs):
        idx.append(f"{k + 1}:{len(out)}:d={run:%Y%m%d%H}:{nm}:{lv}:{f'{f} hour fcst' if f else 'anl'}:")
        out += grib(nm, sf, v, run, f, lambert)
    return out, "\n".join(idx) + "\n"


def era5_part(var: str, hpa: int, day: datetime, first: int, last: int) -> bytes:
    """Bytes first..last of a file laid out as ERA5's (24 hours, 721 latitudes, 1440 longitudes, 2-byte integers)."""
    w = truth(hpa)
    v = {"geopotential": w["HGT"] * 9.80665, "temperature": w["TMP"], "u_component_of_wind": w["UGRD"], "v_component_of_wind": w["VGRD"]}[var]
    pad = lambda b: b + b"\x00" * (-len(b) % 4)
    nm = lambda s: len(s).to_bytes(4, "big") + pad(s.encode())
    i4 = lambda *x: b"".join(int(q).to_bytes(4, "big") for q in x)
    text = lambda k, s: nm(k) + i4(2) + nm(s)
    begin, n = 1024, (1440, 721, 24)
    starts = [begin, begin + 5760, begin + 5760 + 2884, begin + 5760 + 2884 + 96]
    head = b"CDF\x02" + i4(0, 10, 3) + nm("longitude") + i4(n[0]) + nm("latitude") + i4(n[1]) + nm("time") + i4(n[2]) + i4(12, 1) + text("title", "generated fixture") + i4(11, 4)
    for k, (name, typ) in enumerate((("longitude", 5), ("latitude", 5), ("time", 4))):
        unit = "hours since 1900-01-01 00:00:00.0" if name == "time" else "degrees"
        head += nm(name) + i4(1, k, 12, 1) + text("units", unit) + i4(typ, n[k] * 4) + starts[k].to_bytes(8, "big")
    head += nm("x") + i4(3, 2, 1, 0, 12, 3) + nm("scale_factor") + i4(6, 1) + struct.pack(">d", 0.001) + nm("add_offset") + i4(6, 1) + struct.pack(">d", v) \
        + nm("_FillValue") + i4(3, 1) + struct.pack(">hh", -32767, 0) + i4(3, 1440 * 721 * 24 * 2) + starts[3].to_bytes(8, "big")
    t0 = int((day - datetime(1900, 1, 1)).total_seconds() // 3600)
    head = head.ljust(begin, b"\x00") + np.arange(1440, dtype=">f4").__mul__(0.25).astype(">f4").tobytes() + (90.0 - 0.25 * np.arange(721)).astype(">f4").tobytes() \
        + (t0 + np.arange(24)).astype(">i4").tobytes()
    size = starts[3] + 1440 * 721 * 24 * 2
    last = min(last, size - 1)
    return (head[first:last + 1] + b"\x00" * max(0, last + 1 - max(first, len(head))))


def dem_file(name: str) -> bytes:
    """A 60 x 60 tile file with heights 1000 m + row + column / 100, packed as the Copernicus files are."""
    m = re.search(r"_([NS])(\d\d)_00_([EW])(\d{3})_00_DEM", name)
    lat, lon = int(m.group(2)) * (1 if m.group(1) == "N" else -1), int(m.group(4)) * (1 if m.group(3) == "E" else -1)
    n = tw = 64
    z = (1000.0 + np.arange(n)[:, None] + np.arange(n)[None, :] / 100.0).astype(">f4")
    planes = np.frombuffer(z.tobytes(), dtype=np.uint8).reshape(n, tw, 4).transpose(0, 2, 1).reshape(n, tw * 4)
    raw = zlib.compress(np.diff(planes, axis=1, prepend=np.uint8(0)).tobytes())
    tags = [(256, 3, [n]), (257, 3, [n]), (258, 3, [32]), (259, 3, [8]), (277, 3, [1]), (317, 3, [3]), (322, 3, [tw]), (323, 3, [tw]), (324, 4, None), (325, 4, [len(raw)]),
            (339, 3, [3]), (33550, 12, [1.0 / n, 1.0 / n, 0.0]), (33922, 12, [0.0, 0.0, 0.0, lon, lat + 1.0, 0.0]), (34735, 3, [1, 1, 0, 1, 1025, 0, 1, 1])]
    extra_at = 8 + 2 + 12 * len(tags) + 4
    data_at = extra_at + sum(struct.calcsize("<" + {3: "H", 4: "I", 12: "d"}[t] * len(v)) for _, t, v in tags if v and len(v) * {3: 2, 4: 4, 12: 8}[t] > 4)
    ifd, extra = struct.pack("<H", len(tags)), b""
    for tag, typ, v in tags:
        v = [data_at] if v is None else v
        b = struct.pack("<" + {3: "H", 4: "I", 12: "d"}[typ] * len(v), *v)
        if len(b) > 4:
            ifd += struct.pack("<HHII", tag, typ, len(v), extra_at + len(extra))
            extra += b
        else:
            ifd += struct.pack("<HHI", tag, typ, len(v)) + b.ljust(4, b"\x00")
    return b"II*\x00" + struct.pack("<I", 8) + ifd + b"\x00" * 4 + extra + raw


def sounding(t: datetime, sid: str) -> dict:
    rows = [{"pres": 1000.0, "hght": 110.0, "tmpc": None, "dwpc": None, "drct": None, "sknt": None}]
    for p in LEVELS:
        w = truth(p)
        if w["HGT"] >= GROUND_M:
            rows.append({"pres": float(p), "hght": w["HGT"], "tmpc": round(w["TMP"] - 273.15, 2), "dwpc": None, "drct": 270.0 if p != 700 else None, "sknt": 10.0 if p != 700 else None})
    return {"profiles": [{"station": sid, "valid": f"{t:%Y-%m-%dT%H:%M:%SZ}", "profile": rows}]}


def answer(path: str, query: dict, headers: dict) -> tuple[int, dict, bytes]:
    """(status, headers, body) for an address that net.fixture has taken apart; nothing outside rocketstudio.net handles addresses."""
    whole = None
    rng = re.fullmatch(r"bytes=(\d+)-(\d+)", next((v for k, v in headers.items() if k.lower() == "range"), ""))
    a, b = (int(rng.group(1)), int(rng.group(2))) if rng else (0, 1 << 40)
    if m := re.fullmatch(r"/hrrr\.(\d{8})/conus/hrrr\.t(\d\d)z\.wrfprsf(\d\d)\.grib2(\.idx)?", path) or re.fullmatch(r"/gfs\.(\d{8})/(\d\d)/atmos/gfs\.t\d\dz\.pgrb2\.0p25\.f(\d{3})(\.idx)?", path):
        data, idx = grib_file(datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H"), int(m.group(3)), path.startswith("/hrrr"))
        whole = idx.encode() if m.group(4) else data
    elif m := re.fullmatch(r"/gcp-public-data-arco-era5/raw/date-variable-pressure_level/(\d{4}/\d\d/\d\d)/(\w+)/(\d+)\.nc", path):
        if int(m.group(3)) in ERA5_LEVELS and rng:
            return 206, {}, era5_part(m.group(2), int(m.group(3)), datetime.strptime(m.group(1), "%Y/%m/%d"), a, b)
    elif path == "/geojson/network/RAOB.geojson":
        whole = json.dumps({"type": "FeatureCollection", "features": [{"id": s, "properties": {"sid": s, "sname": f"Fixture {s}", "online": True},
                                                                       "geometry": {"type": "Point", "coordinates": [lon, lat]}}
                                                                      for s, lat, lon in (("KEPZ", 31.87, -106.7), ("KABQ", 35.04, -106.62), ("_XYZ", 32.9, -106.9))]}).encode()
    elif path == "/json/raob.py":
        whole = json.dumps(sounding(datetime.strptime(query["ts"], "%Y%m%d%H%M"), query["station"])).encode()
    elif m := re.fullmatch(r"/(Copernicus_DSM_COG_10_\w+_DEM)/\1\.tif", path):
        whole = None if "_N00_00_W030_" in path else dem_file(m.group(1))                # one place in the open Atlantic
    if whole is None:
        return 404, {}, b""
    if rng:
        return (206, {}, whole[a:b + 1]) if a < len(whole) else (416, {}, b"")
    return 200, {}, whole
