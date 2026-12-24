"""GRIB edition 2 messages (WMO FM 92), as far as NOAA's HRRR and GFS pressure-level files need them.

fields(data) -> [Field]. Grid templates 3.0 (latitude/longitude) and 3.30 (Lambert conformal); product template 4.0 (also read for 4.8:
only the shared first part); data templates 5.0 (simple), 5.2 (complex) and 5.3 (complex with spatial differencing), missing-value
management 0 and 1; no bitmap or a plain one. Anything else is refused by name. Written from the WMO tables; checked against ecCodes
(verify_T23 W1, W2).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Any

import numpy as np

from . import WeatherError

MAX_POINTS = 20_000_000
NAMES = {(0, 0, 0): "TMP", (0, 2, 2): "UGRD", (0, 2, 3): "VGRD", (0, 3, 5): "HGT", (0, 3, 0): "PRES"}      # (discipline, category, number)
SURFACES = {1: "surface", 100: "isobaric", 103: "above_ground"}


def _bad(message: str) -> WeatherError:
    return WeatherError("BAD_FILE", f"the weather file could not be read: {message}", fix="try the download again", status=502)


def _sm(raw: bytes) -> int:
    """GRIB's signed integers: the first bit is the sign, the rest the size."""
    v = int.from_bytes(raw, "big")
    top = 1 << (8 * len(raw) - 1)
    return -(v - top) if v & top else v


@dataclass
class Field:
    name: str                          # TMP, HGT, UGRD, VGRD, PRES or 'discipline.category.number'
    surface: str                       # surface, isobaric, above_ground or the type's number
    level: float                       # Pa on an isobaric surface, m above ground
    ref_utc: str
    forecast_h: float
    grid: dict[str, Any]
    _s5: bytes
    _s6: bytes
    _s7: bytes

    def values(self) -> np.ndarray:
        """Every grid value in file order (NaN where missing)."""
        return _unpack(self._s5, self._s6, self._s7, self.grid["points"], self.grid["points"])

    def value(self, index: int) -> float:
        """One grid value (NaN when missing); only the part of the record up to it is unpacked."""
        if not 0 <= index < self.grid["points"]:
            raise _bad("a position outside the grid")
        return float(_unpack(self._s5, self._s6, self._s7, self.grid["points"], index + 1)[index])


def fields(data: bytes) -> list[Field]:
    out, pos = [], 0
    try:
        while pos < len(data):
            if data[pos:pos + 4] != b"GRIB":
                raise _bad("a record does not start with GRIB")
            if data[pos + 7] != 2:
                raise _bad(f"edition {data[pos + 7]} instead of 2")
            discipline, total = data[pos + 6], int.from_bytes(data[pos + 8:pos + 16], "big")
            end = pos + total
            if total < 20 or end > len(data) or data[end - 4:end] != b"7777":
                raise _bad("a record is cut off")
            p, sec = pos + 16, {}
            while p < end - 4:
                n, num = int.from_bytes(data[p:p + 4], "big"), data[p + 4]
                if n < 5 or p + n > end - 4 or not 1 <= num <= 7:
                    raise _bad("a section is cut off")
                sec[num] = data[p:p + n]
                if num == 7:
                    out.append(_field(discipline, sec))
                p += n
            pos = end
    except (IndexError, KeyError, ValueError, OverflowError, struct.error):
        raise _bad("a section is missing or cut off") from None
    return out


def _field(discipline: int, s: dict[int, bytes]) -> Field:
    s1, s4 = s[1], s[4]
    y, mo, d, h, mi = int.from_bytes(s1[12:14], "big"), *s1[14:18]
    t4 = int.from_bytes(s4[7:9], "big")
    if t4 not in (0, 8):
        raise _bad(f"product template 4.{t4}")
    key = (discipline, s4[9], s4[10])
    unit = {0: 1 / 60.0, 1: 1.0, 2: 24.0, 10: 3.0, 11: 6.0, 12: 12.0, 13: 1 / 3600.0}.get(s4[17])
    if unit is None:
        raise _bad(f"time unit {s4[17]}")
    scale = _sm(s4[23:24]) if s4[23] != 255 else 0
    level = int.from_bytes(s4[24:28], "big") if s4[24:28] != b"\xff\xff\xff\xff" else 0
    return Field(NAMES.get(key, "%d.%d.%d" % key), SURFACES.get(s4[22], str(s4[22])), level / 10.0 ** scale,
                 f"{y:04d}-{mo:02d}-{d:02d}T{h:02d}:{mi:02d}", int.from_bytes(s4[18:22], "big") * unit, _grid(s[3]), s[5], s[6], s[7])


def _radius(s3: bytes) -> float:
    shape = s3[14]
    if shape == 6:
        return 6371229.0
    if shape == 8:
        return 6371200.0
    if shape == 0:
        return 6367470.0
    if shape == 1:
        return int.from_bytes(s3[16:20], "big") / 10.0 ** _sm(s3[15:16])
    raise _bad(f"Earth shape {shape}")


def _grid(s3: bytes) -> dict[str, Any]:
    n, t = int.from_bytes(s3[6:10], "big"), int.from_bytes(s3[12:14], "big")
    if not 0 < n <= MAX_POINTS:
        raise _bad(f"{n} grid points")
    i4 = lambda o: int.from_bytes(s3[o - 1:o + 3], "big")                 # octet numbers as the WMO tables count them
    deg = lambda o: _sm(s3[o - 1:o + 3]) * 1e-6
    g: dict[str, Any] = {"points": n, "nx": i4(31), "ny": i4(35), "radius_m": _radius(s3)}
    if t == 0:
        if i4(39) not in (0, 1) and i4(39) != 0xFFFFFFFF:
            raise _bad("a basic angle other than degrees")
        g.update(kind="latlon", lat1=deg(47), lon1=deg(51), dx=i4(64) * 1e-6, dy=i4(68) * 1e-6, flags=s3[54], scan=s3[71])
    elif t == 30:
        g.update(kind="lambert", lat1=deg(39), lon1=deg(43), lad=deg(48), lov=deg(52), dx=i4(56) * 1e-3, dy=i4(60) * 1e-3, flags=s3[46], centre=s3[63],
                 scan=s3[64], latin1=deg(66), latin2=deg(70))
        if g["centre"]:
            raise _bad("a southern Lambert grid")
    else:
        raise _bad(f"grid template 3.{t}")
    if g["nx"] * g["ny"] != n:
        raise _bad("the grid's size does not fit its rows and columns")
    if g["scan"] & 0b10110000:
        raise _bad(f"scanning mode {g['scan']}")
    g["wind_on_grid"] = bool(g["flags"] & 0b00001000)                     # flag table 3.3, bit 5: u and v along the grid's own axes
    return g


def _bits(buf: np.ndarray, offset: np.ndarray, width: np.ndarray) -> np.ndarray:
    """Unsigned integers of width[i] <= 32 bits that start offset[i] bits into buf (which has 8 spare bytes at its end)."""
    b = offset >> 3
    v = np.zeros(len(offset), dtype=np.uint64)
    for k in range(5):
        v = (v << np.uint64(8)) | buf[b + k]
    v >>= (40 - (offset & 7) - width).astype(np.uint64)
    return (v & ((np.uint64(1) << width.astype(np.uint64)) - np.uint64(1))).astype(np.int64)


def _fixed(buf: np.ndarray, start_byte: int, count: int, bits: int) -> tuple[np.ndarray, int]:
    """count integers of one width from a byte boundary, and the byte boundary after them."""
    end = start_byte + (count * bits + 7) // 8
    if end > len(buf) - 8:
        raise _bad("the packed data is cut off")
    if bits == 0:
        return np.zeros(count, dtype=np.int64), end
    return _bits(buf, start_byte * 8 + np.arange(count, dtype=np.int64) * bits, np.full(count, bits, dtype=np.int64)), end


def _unpack(s5: bytes, s6: bytes, s7: bytes, points: int, upto: int) -> np.ndarray:
    try:
        return _decode(s5, s6, s7, points, upto)
    except (IndexError, ValueError, OverflowError, struct.error):
        raise _bad("its packed data is damaged") from None


def _decode(s5: bytes, s6: bytes, s7: bytes, points: int, upto: int) -> np.ndarray:
    n, t = int.from_bytes(s5[5:9], "big"), int.from_bytes(s5[9:11], "big")
    if t not in (0, 2, 3):
        raise _bad(f"packing 5.{t}")
    if s6[5] == 255:
        present = None
    elif s6[5] == 0:
        present = np.unpackbits(np.frombuffer(s6, dtype=np.uint8, offset=6))[:points].astype(bool)
        if len(present) != points or int(present.sum()) != n:
            raise _bad("its bitmap does not fit")
    else:
        raise _bad(f"bitmap {s6[5]}")
    if present is None and n != points:
        raise _bad(f"{n} values for {points} grid points")
    ref, e, d, bits = struct.unpack(">f", s5[11:15])[0], _sm(s5[15:17]), _sm(s5[17:19]), s5[19]
    if bits > 32 or abs(e) > 127 or abs(d) > 127 or not np.isfinite(ref):
        raise _bad("impossible packing numbers")
    buf = np.concatenate([np.frombuffer(s7, dtype=np.uint8, offset=5), np.zeros(8, dtype=np.uint8)])
    missing = None
    upto = n if present is not None else upto
    if t == 0:
        x = _fixed(buf, 0, upto, bits)[0]
    else:
        x, missing = _complex(s5, buf, n, bits, t, upto)
    v = (float(ref) + x.astype(np.float64) * 2.0 ** e) / 10.0 ** d
    if missing is not None:
        v[missing] = np.nan
    if present is not None:
        full = np.full(points, np.nan)
        full[present] = v
        v = full
    return v


def _complex(s5: bytes, buf: np.ndarray, n: int, bits: int, t: int, upto: int) -> tuple[np.ndarray, np.ndarray | None]:
    mgmt = s5[22]
    if mgmt not in (0, 1):
        raise _bad(f"missing-value management {mgmt}")
    ng = int.from_bytes(s5[31:35], "big")
    w_ref, w_bits = s5[35], s5[36]
    l_ref, l_inc, l_last, l_bits = int.from_bytes(s5[37:41], "big"), s5[41], int.from_bytes(s5[42:46], "big"), s5[46]
    if not 0 < ng <= n or w_bits > 32 or l_bits > 32:
        raise _bad("its group table is damaged")
    order, pos, first, least = 0, 0, [], 0
    if t == 3:
        order, nb = s5[47], s5[48]
        if order not in (1, 2) or not 1 <= nb <= 4:
            raise _bad(f"differencing of order {order}")
        first = [_sm(bytes(buf[nb * i:nb * (i + 1)])) for i in range(order)]
        least = _sm(bytes(buf[nb * order:nb * (order + 1)]))
        pos = nb * (order + 1)
    refs, pos = _fixed(buf, pos, ng, bits)
    widths, pos = _fixed(buf, pos, ng, w_bits)
    lengths, pos = _fixed(buf, pos, ng, l_bits)
    widths, lengths = widths + w_ref, lengths * l_inc + l_ref
    lengths[-1] = l_last
    if int(lengths.sum()) != n or widths.max() > 32 or lengths.min() < 0:
        raise _bad("its groups do not add up to the grid")
    if upto < n:                                                            # whole groups, up to the one that holds the last value wanted
        k = int(np.searchsorted(np.cumsum(lengths), max(upto, 3))) + 1
        refs, widths, lengths = refs[:k], widths[:k], lengths[:k]
        n = int(lengths.sum())
    w = np.repeat(widths, lengths)
    ends = np.cumsum(w)
    if pos * 8 + int(ends[-1]) > (len(buf) - 8) * 8:
        raise _bad("the packed data is cut off")
    x = _bits(buf, pos * 8 + ends - w, w)
    missing = None
    if mgmt == 1:
        whole = np.repeat(refs == (1 << bits) - 1, lengths) & (w == 0) if bits else np.zeros(n, dtype=bool)
        missing = whole | ((w > 0) & (x == (np.int64(1) << w) - 1))
    x = x + np.repeat(refs, lengths)
    if order:
        y = x if missing is None else x[~missing]
        if len(y) <= order:
            raise _bad("too few values for its differencing")
        y = y + least
        if order == 1:
            y[0] = first[0]
            y = np.cumsum(y)
        else:
            y[0], y[1] = 0, first[1] - first[0]
            y = first[0] + np.cumsum(np.cumsum(y))
        if missing is None:
            x = y
        else:
            x[~missing] = y
    return x, missing
