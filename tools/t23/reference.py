"""Development only (verify_T23 W1, W2): what the downloaded bytes say when somebody else's library reads them. Nothing of RocketStudio is
imported here; the raw answers were kept by tools/t23/online.py.

    python -I reference.py grib <folder> <latitude> <longitude>     ecCodes (ECMWF), in its own environment (fetch_dev.py)
    python -I reference.py nc   <folder> <latitude> <longitude>     netCDF4 (Unidata's netCDF-C)
    python -I reference.py tif  <folder> <out.npy>                  libtiff through Pillow

<folder> holds requests.json (url, status, content_range, file) and one file per answer. Prints one line of JSON."""

from __future__ import annotations

import json
import math
import re
import struct
import sys
from pathlib import Path


def answers(folder: Path) -> list[dict]:
    return [r for r in json.loads((folder / "requests.json").read_text(encoding="utf-8")) if r["status"] in (200, 206)]


def _span(r: dict) -> tuple[int, int]:
    """(first byte, length of the whole file) of a partial answer."""
    m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", r["content_range"] or "")
    if not m:
        raise SystemExit(f"no byte range in the answer to {r['url']}")
    return int(m.group(1)), int(m.group(3))


def grib(folder: Path, lat: float, lon: float) -> dict:
    import eccodes as E
    E.codes_grib_multi_support_on()
    levels, point = {}, {}
    for r in answers(folder):
        if r["url"].endswith(".idx"):
            continue
        with open(folder / r["file"], "rb") as f:
            while (h := E.codes_grib_new_from_file(f)) is not None:
                if E.codes_get(h, "typeOfLevel") == "isobaricInhPa":
                    n = E.codes_grib_find_nearest(h, lat, lon)[0]
                    if not point:
                        point = {"index": n.index, "lat": n.lat, "lon": (n.lon + 180.0) % 360.0 - 180.0, "distance_m": 1000.0 * n.distance, "turn": 0.0}
                        if E.codes_get(h, "uvRelativeToGrid"):
                            # the grid's x direction against true east, from the grid points on both sides as ecCodes places them
                            la, lo = E.codes_get_array(h, "latitudes"), E.codes_get_array(h, "longitudes")
                            a, b = n.index - 1, n.index + 1
                            east = math.radians((lo[b] - lo[a] + 180.0) % 360.0 - 180.0) * math.cos(math.radians(n.lat))
                            point["turn"] = math.atan2(math.radians(la[b] - la[a]), east)
                    if n.index != point["index"]:
                        raise SystemExit("two messages with different grids")
                    levels.setdefault(float(E.codes_get(h, "level")), {})[E.codes_get(h, "shortName")] = n.value
                E.codes_release(h)
    c, s = math.cos(point["turn"]), math.sin(point["turn"])
    rows = [{"hpa": p, "t_k": v["t"], "u_m_s": v["u"] * c - v["v"] * s, "v_m_s": v["u"] * s + v["v"] * c, "z_gpm": v["gh"]}
            for p, v in sorted(levels.items(), reverse=True) if {"t", "u", "v", "gh"} <= v.keys()]
    return {"reference": f"ecCodes {E.codes_get_api_version()}", "point": point, "levels": rows}


def nc(folder: Path, lat: float, lon: float) -> dict:
    import netCDF4
    import numpy as np
    want = json.loads((folder / "asked.json").read_text(encoding="utf-8"))["valid_utc"]
    parts: dict[str, list[dict]] = {}
    for r in answers(folder):
        parts.setdefault(r["url"], []).append(r)
    levels, point, tmp = {}, {}, folder / "whole.nc"
    try:
        for url, rs in parts.items():
            var, hpa = url.rsplit("/", 2)[1], float(url.rsplit("/", 1)[1].split(".")[0])
            with open(tmp, "wb") as f:                                     # the file at its full length, with the bytes that were asked for in place
                f.truncate(_span(rs[0])[1])
                for r in rs:
                    f.seek(_span(r)[0])
                    f.write((folder / r["file"]).read_bytes())
            with netCDF4.Dataset(tmp) as d:
                la, lo = np.asarray(d["latitude"][:], float), np.asarray(d["longitude"][:], float)
                j, i = int(np.abs(la - lat).argmin()), int(np.abs((lo - lon + 180.0) % 360.0 - 180.0).argmin())
                t = d["time"]
                k = [x.strftime("%Y-%m-%dT%H:%M") for x in netCDF4.num2date(t[:], t.units)].index(want)
                name = next(n for n, v in d.variables.items() if v.dimensions == ("time", "latitude", "longitude"))
                levels.setdefault(hpa, {})[var] = float(d[name][k, j, i])
                point = {"index": j * len(lo) + i, "lat": float(la[j]), "lon": float((lo[i] + 180.0) % 360.0 - 180.0)}
    finally:
        tmp.unlink(missing_ok=True)
    rows = [{"hpa": p, "t_k": v["temperature"], "u_m_s": v["u_component_of_wind"], "v_m_s": v["v_component_of_wind"], "z_gpm": v["geopotential"] / 9.80665}
            for p, v in sorted(levels.items(), reverse=True) if len(v) == 4]
    return {"reference": f"netCDF4 {netCDF4.__version__} (netCDF-C {netCDF4.__netcdf4libversion__})", "point": point, "levels": rows}


def tif(folder: Path, out: Path) -> dict:
    """The one tile that was downloaded, put into a TIFF of its own with the first file's own tags for how it is stored."""
    import numpy as np
    from PIL import Image, features
    head, tile = (folder / r["file"] for r in answers(folder)[:2])
    data = head.read_bytes()
    e = "<" if data[:2] == b"II" else ">"
    p, tags = struct.unpack(e + "I", data[4:8])[0], {}
    for k in range(struct.unpack(e + "H", data[p:p + 2])[0]):
        tag, typ, n = struct.unpack(e + "HHI", data[p + 2 + 12 * k:p + 10 + 12 * k])
        if n == 1 and typ in (3, 4):
            tags[tag] = struct.unpack(e + ("H" if typ == 3 else "I"), data[p + 10 + 12 * k:p + 10 + 12 * k + (2 if typ == 3 else 4)])[0]
    raw = tile.read_bytes()
    entries = {256: tags[322], 257: tags[323], 258: tags[258], 259: tags[259], 262: tags.get(262, 1), 277: 1, 317: tags.get(317, 1), 322: tags[322], 323: tags[323],
               324: 0, 325: len(raw), 339: tags[339]}
    first = 8 + 2 + 12 * len(entries) + 4
    entries[324] = first
    ifd = b"".join(struct.pack(e + "HHII", t, 4, 1, v) for t, v in sorted(entries.items()))
    one = folder / "one_tile.tif"
    one.write_bytes((b"II*\x00" if e == "<" else b"MM\x00*") + struct.pack(e + "I", 8) + struct.pack(e + "H", len(entries)) + ifd + struct.pack(e + "I", 0) + raw)
    with Image.open(one) as im:
        z = np.asarray(im, dtype=np.float64)
    np.save(out, z)
    return {"reference": f"libtiff {features.version('libtiff')} through Pillow {features.version('pil')}", "shape": list(z.shape), "min_m": float(z.min()), "max_m": float(z.max())}


if __name__ == "__main__":
    kind, where = sys.argv[1], Path(sys.argv[2])
    print(json.dumps(tif(where, Path(sys.argv[3])) if kind == "tif" else {"grib": grib, "nc": nc}[kind](where, float(sys.argv[3]), float(sys.argv[4]))))
