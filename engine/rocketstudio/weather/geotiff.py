"""One tile of a cloud-optimised GeoTIFF of heights (Copernicus DEM GLO-30: float32, deflate, floating-point predictor), read by byte range.

header(first bytes) -> Header; Header.locate(lat, lon) -> (tile number, row, column in it); Header.tiles[k] -> (offset, length);
decode(header, k, raw) -> the tile's heights in metres. TIFF 6.0 with Adobe's predictor 3 (Technical Note 3)."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from typing import Any

import numpy as np

from . import WeatherError

SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 11: 4, 12: 8}
CODES = {3: "H", 4: "I", 11: "f", 12: "d"}


def _bad(message: str) -> WeatherError:
    return WeatherError("BAD_FILE", f"the terrain file could not be read: {message}", fix="try the download again", status=502)


@dataclass
class Header:
    width: int
    height: int
    tile_w: int
    tile_h: int
    tiles: list[tuple[int, int]]
    predictor: int
    lon0: float                                                             # longitude and latitude of the first pixel's middle
    lat0: float
    dlon: float
    dlat: float

    def locate(self, lat: float, lon: float) -> tuple[int, int, int, float, float]:
        """(tile number, row and column inside it, latitude and longitude of the pixel's middle)."""
        c, r = round((lon - self.lon0) / self.dlon), round((self.lat0 - lat) / self.dlat)
        if not (-1 <= c <= self.width and -1 <= r <= self.height):
            raise _bad("the place is not on this tile")
        c, r = min(max(c, 0), self.width - 1), min(max(r, 0), self.height - 1)     # a place on the seam belongs to the edge pixel
        across = -(-self.width // self.tile_w)
        return (r // self.tile_h) * across + c // self.tile_w, r % self.tile_h, c % self.tile_w, self.lat0 - r * self.dlat, self.lon0 + c * self.dlon


def header(data: bytes) -> Header:
    e = {b"II*\x00": "<", b"MM\x00*": ">"}.get(data[:4])
    if e is None:
        raise _bad("it is not a TIFF file")
    try:
        p = struct.unpack(e + "I", data[4:8])[0]
        tags: dict[int, Any] = {}
        for k in range(struct.unpack(e + "H", data[p:p + 2])[0]):
            q = p + 2 + 12 * k
            tag, typ, n = struct.unpack(e + "HHI", data[q:q + 8])
            size = SIZES.get(typ, 1) * n
            raw = data[q + 8:q + 8 + size] if size <= 4 else data[(o := struct.unpack(e + "I", data[q + 8:q + 12])[0]):o + size]
            if typ in CODES and n < 1_000_000:
                tags[tag] = struct.unpack(f"{e}{n}{CODES[typ]}", raw)
        one = lambda t, default=None: tags[t][0] if t in tags else default
        if (one(258), one(339), one(277, 1)) != (32, 3, 1) or one(259) not in (8, 32946) or one(317, 1) not in (1, 3):
            raise _bad("its heights are stored in a way this program does not read")
        (sx, sy, _), tie, keys = tags[33550], tags[33922], tags.get(34735, ())
        area = True
        for i in range(4, len(keys) - 3, 4):
            if keys[i] == 1025:
                area = keys[i + 3] != 2                                      # GeoKey 1025: 1 = pixels are areas, 2 = points
        half = 0.5 if area else 0.0
        w, h, tw, th = one(256), one(257), one(322), one(323)
        tiles = list(zip(tags[324], tags[325]))
        if not (0 < tw <= 4096 and 0 < th <= 4096 and len(tiles) == -(-w // tw) * -(-h // th)):
            raise _bad("its tile table is damaged")
        return Header(w, h, tw, th, tiles, one(317, 1), tie[3] + (half - tie[0]) * sx, tie[4] - (half - tie[1]) * sy, sx, sy)
    except (KeyError, struct.error, ValueError, IndexError, TypeError, ZeroDivisionError, OverflowError):
        raise _bad("its header is damaged or cut off") from None


def decode(h: Header, raw: bytes) -> np.ndarray:
    size = h.tile_w * h.tile_h * 4
    z = zlib.decompressobj()
    try:
        data = z.decompress(raw, size + 1)
    except zlib.error:
        raise _bad("a tile is damaged") from None
    if len(data) != size:
        raise _bad("a tile has the wrong size")
    if h.predictor == 1:
        return np.frombuffer(data, dtype="<f4").reshape(h.tile_h, h.tile_w)
    rows = np.frombuffer(data, dtype=np.uint8).reshape(h.tile_h, h.tile_w * 4)
    rows = np.cumsum(rows, axis=1, dtype=np.uint8).reshape(h.tile_h, 4, h.tile_w)          # byte differences, then the four byte planes, high byte first
    return rows.transpose(0, 2, 1).copy().view(">f4").reshape(h.tile_h, h.tile_w).astype(np.float32)
