"""The header of a classic netCDF file (CDF-1 and CDF-2, the format's published grammar), enough to find one value in a large file by its
byte position. header(first bytes) -> Header; Header.position(var, *index) -> (byte offset, length); Header.value(var, raw)."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Any

from . import WeatherError

TYPES = {1: ("b", 1), 2: ("c", 1), 3: ("h", 2), 4: ("i", 4), 5: ("f", 4), 6: ("d", 8)}


def _bad(message: str) -> WeatherError:
    return WeatherError("BAD_FILE", f"the netCDF file could not be read: {message}", fix="try the download again", status=502)


@dataclass
class Header:
    dims: list[tuple[str, int]]
    variables: dict[str, dict[str, Any]]                                    # name -> {dims, attrs, type, begin}

    def shape(self, name: str) -> tuple[int, ...]:
        if name not in self.variables:
            raise _bad(f"it has no {name}")
        return tuple(self.dims[d][1] for d in self.variables[name]["dims"])

    def position(self, name: str, *index: int) -> tuple[int, int]:
        shape = self.shape(name)
        v = self.variables[name]
        if len(index) != len(shape) or any(not 0 <= i < n for i, n in zip(index, shape)):
            raise _bad("a position outside the file")
        k = 0
        for i, n in zip(index, shape):
            k = k * n + i
        size = TYPES[v["type"]][1]
        return v["begin"] + k * size, size

    def value(self, name: str, raw: bytes) -> float | None:
        v = self.variables[name]
        code, size = TYPES[v["type"]]
        if len(raw) != size:
            raise _bad("a value is cut off")
        x, a = struct.unpack(">" + code, raw)[0], v["attrs"]
        if x in (a.get("_FillValue"), a.get("missing_value")):
            return None
        return x * a.get("scale_factor", 1.0) + a.get("add_offset", 0.0)

    def array(self, name: str, data: bytes) -> list[float]:
        """A one-dimensional variable that lies inside `data`."""
        shape = self.shape(name)
        if len(shape) != 1:
            raise _bad(f"{name} is not a list")
        v, n = self.variables[name], shape[0]
        code, size = TYPES[v["type"]]
        raw = data[v["begin"]:v["begin"] + n * size]
        if len(raw) != n * size:
            raise _bad(f"{name} is cut off")
        return [float(x) for x in struct.unpack(f">{n}{code}", raw)]


def header(data: bytes) -> Header:
    if data[:3] != b"CDF" or data[3:4] not in (b"\x01", b"\x02"):
        raise _bad("it is not a classic netCDF file")
    wide, p = data[3] == 2, 4

    def i4() -> int:
        nonlocal p
        if p + 4 > len(data):
            raise _bad("its header is cut off")
        x = int.from_bytes(data[p:p + 4], "big")
        p += 4
        return x

    def name() -> str:
        nonlocal p
        n = i4()
        if n > 4096 or p + n > len(data):
            raise _bad("a name is too long")
        s = data[p:p + n].decode("utf-8", "replace")
        p += (n + 3) // 4 * 4
        return s

    def count(tag: int) -> int:
        t, n = i4(), i4()
        if (t, n) == (0, 0):
            return 0
        if t != tag or n > 10_000:
            raise _bad("its header is damaged")
        return n

    def attrs() -> dict[str, Any]:
        nonlocal p
        out = {}
        for _ in range(count(12)):
            k, t, n = name(), i4(), i4()
            if t not in TYPES or n > 100_000:
                raise _bad("an attribute is damaged")
            code, size = TYPES[t]
            raw = data[p:p + n * size]
            if len(raw) != n * size:
                raise _bad("its header is cut off")
            p += (n * size + 3) // 4 * 4
            if t == 2:
                out[k] = raw.decode("utf-8", "replace")
            else:
                x = struct.unpack(f">{n}{code}", raw)
                out[k] = x[0] if n == 1 else list(x)
        return out

    i4()                                                                    # number of records; a file with a record dimension is refused below
    dims = [(name(), i4()) for _ in range(count(10))]
    attrs()
    out: dict[str, dict[str, Any]] = {}
    for _ in range(count(11)):
        nm, nd = name(), i4()
        if nd > 16:
            raise _bad("its header is damaged")
        ids = [i4() for _ in range(nd)]
        a, t = attrs(), i4()
        i4()                                                                # the variable's size; the shape gives it
        begin = i4()
        if wide:
            begin = (begin << 32) | i4()
        if t not in TYPES or any(d >= len(dims) for d in ids):
            raise _bad("a variable is damaged")
        if any(dims[d][1] == 0 for d in ids):
            raise _bad("a record dimension is not supported")
        out[nm] = {"dims": ids, "attrs": a, "type": t, "begin": begin}
    return Header(dims, out)
