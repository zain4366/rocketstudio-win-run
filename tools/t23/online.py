"""Development only (verify_T23 W1 to W3): the five weather and terrain buttons pressed once each with the internet on, their raw answers kept,
read again by other people's libraries (reference.py), and the stored result flown with the network blocked. results/T23/online.json.

The routes, the grant, the client and the store are the app's own (run_T18.AppBox); only the transport is wrapped to keep what came in.
Dates are fixed, so that a later run asks for the same files. The place is a public launch site in New Mexico."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import parts as P
from fetch_dev import python_of

SITE = {"latitude_deg": 32.99, "longitude_deg": -106.97, "elevation_m": 1400.0}
ASK = (("hrrr", "weather.hrrr", "2026-06-20T15:00", "grib"), ("gfs", "weather.gfs", "2026-06-20T15:00", "grib"), ("era5", "weather.era5", "2023-06-20T15:00", "nc"),
       ("sounding", "weather.sounding", "2023-06-20T12:00", None), ("terrain", "terrain.dem", None, "tif"))
RAW = P.DEV / "online"


class Keep:
    """The app's transport, with every answer written to a folder."""

    def __init__(self, inner, folder: Path):
        self.inner, self.folder, self.rows = inner, folder, []
        self.name = inner.name

    def request(self, method, url, headers, data, timeout, max_bytes):
        st, hd, raw, final = self.inner.request(method, url, headers, data, timeout, max_bytes)
        low = {k.lower(): v for k, v in hd.items()}
        f = f"{len(self.rows):03d}.bin"
        (self.folder / f).write_bytes(raw)
        self.rows.append({"url": url, "host": urlsplit(url).hostname, "status": st, "asked_range": next((v for k, v in headers.items() if k.lower() == "range"), None),
                          "content_range": low.get("content-range"), "bytes": len(raw), "file": f})
        (self.folder / "requests.json").write_text(json.dumps(self.rows, indent=1), encoding="utf-8")
        return st, hd, raw, final


def _press(b, key: str, button: str, valid: str | None) -> tuple[Path, Keep, str]:
    from rocketstudio.net import transport
    folder = RAW / key
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    params = {**SITE, **({"valid_utc": valid} if valid else {})}
    (folder / "asked.json").write_text(json.dumps(params), encoding="utf-8")
    real, kept = transport.default_transport, []

    def wrapped():
        kept.append(Keep(real(), folder))
        return kept[-1]
    transport.default_transport = wrapped
    P.ok(b, "PUT", "/v1/online/settings", {"enabled": True})
    try:
        P.job(b, "/v1/online/download", {"button": button, "params": params}, 900.0)
    finally:
        transport.default_transport = real
        P.ok(b, "PUT", "/v1/online/settings", {"enabled": False})
    if len(kept) != 1:
        raise RuntimeError(f"{len(kept)} clients were made for one press")
    e = [x for x in P.ok(b, "GET", "/v1/flight/extras")["downloads"]["entries"] if x["source"] == key]
    if len(e) != 1:
        raise RuntimeError(f"the store holds {len(e)} entries of {key}")
    return folder, kept[0], e[0]["id"]


def _reference(kind: str, folder: Path, *more) -> dict:
    py = python_of(P.DEV) if kind == "grib" else Path(sys.executable)
    if not py.is_file():
        raise RuntimeError("ecCodes is missing: run tools/t23/fetch_dev.py first")
    r = subprocess.run([str(py), "-I", str(Path(__file__).with_name("reference.py")), kind, str(folder), *map(str, more)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"reference reader: {(r.stderr or r.stdout)[-400:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def _fly_offline(b, ident: str) -> dict:
    """The stored result applied to the project (one step, undone afterwards), solved in this process with every way out blocked."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.flight import simtable
    from rocketstudio.flight.rocketpy_adapter import NetworkBlocked, NetworkGuard
    from rocketstudio.io import project_file
    with NetworkGuard() as g:
        ans = P.ok(b, "POST", "/v1/flight/weather/apply", {"id": ident})
        p = simtable.project_of(project_file.loads(b.sc.session.document()), {})      # with the modules that pressing Run adds
        out = pipeline.solve(p, "flight", registry=Registry.default())
    P.ok(b, "POST", "/v1/project/undo", {})
    bad = [o.error for o in out if o.status == "failed"]
    if bad:
        raise RuntimeError(f"the flight failed: {bad}")
    with NetworkGuard() as g2:                                   # that the block works at all, shown apart so that the flight's own count stays its own
        try:
            socket.create_connection(("noaa-hrrr-bdp-pds.s3.amazonaws.com", 443), timeout=5).close()
            blocked = False
        except NetworkBlocked:
            blocked = g2.attempts > 0
    return {"apogee_m": p.results["flight"].values["summary"]["apogee_agl_m"], "network_attempts": g.attempts, "network_blocked": blocked,
            "atmosphere": (p.modules["environment"].inputs.get("atmosphere") or {}).get("source"), "warnings": ans.get("warnings")}


def _levels(ours: dict, ref: dict) -> list[dict]:
    by = {round(r["hpa"], 3): r for r in ref["levels"]}
    rows = []
    for x in ours["levels"]:
        r = by.get(round(x["hpa"], 3))
        if r is None:
            raise RuntimeError(f"the reference reader has no {x['hpa']} hPa level")
        rows.append({"hpa": x["hpa"], **{k: x[k] for k in ("t_k", "u_m_s", "v_m_s", "z_gpm")}, **{f"ref_{k}": r[k] for k in ("t_k", "u_m_s", "v_m_s", "z_gpm")}})
    return rows


def one(b, key: str, button: str, valid: str | None, kind: str | None) -> tuple[dict, dict]:
    from rocketstudio.weather import geotiff
    from rocketstudio.weather.cache import Cache
    t0 = time.time()
    folder, keep, ident = _press(b, key, button, valid)
    ours = Cache(b.sc.user_dir).load(ident)
    req = {"hosts": sorted({r["host"] for r in keep.rows}), "requests": len(keep.rows), "bytes": sum(r["bytes"] for r in keep.rows), "seconds": round(time.time() - t0, 1)}
    out: dict = {"id": ident, "cached": True, "valid_utc": ours.get("valid_utc"), "file": ours.get("file"), "sha256": ours.get("sha256")}
    if kind in ("grib", "nc"):
        ref = _reference(kind, folder, SITE["latitude_deg"], SITE["longitude_deg"])
        if ref["point"]["index"] != ours["grid"]["index"]:
            raise RuntimeError(f"another grid point: {ours['grid']} against {ref['point']}")
        out.update(reference=ref["reference"], reference_point=ref["point"], grid_distance_m=ours["grid"]["distance_m"], levels=_levels(ours, ref))
    if kind == "tif":
        import numpy as np
        ref = _reference(kind, folder, folder / "reference.npy")
        z = np.load(folder / "reference.npy")
        head, raw = ((folder / r["file"]).read_bytes() for r in keep.rows[:2])
        mine = geotiff.decode(geotiff.header(head), raw)
        if mine.shape != z.shape:
            raise RuntimeError(f"tile {mine.shape} against {z.shape}")
        t = ours["tile"]
        out.update(reference=ref["reference"], pixels=int(z.size), tile_max_difference_m=float(np.abs(mine.astype(float) - z).max()), elevation_m=ours["elevation_m"],
                   reference_elevation_m=float(z[t["row"], t["column"]]), tile=t["name"])
    else:
        out["offline_flight"] = _fly_offline(b, ident)
    return out, req


def run(save, only: list[str] | None = None) -> None:
    """Every button into online.json, saved after each (save(key, value))."""
    b = P.box()
    P.ok(b, "POST", "/v1/project/new", {"name": "t23 online"})
    s = P.ok(b, "POST", "/v1/design/new", {"kind": "starter"})
    P.ok(b, "POST", "/v1/design/motor", {"mount_id": s["mounts"][0]["id"], "key": "generic:generic-h"})
    P.ok(b, "POST", "/v1/flight/inputs", {"inputs": P.NO_FAIL})
    P.ok(b, "POST", "/v1/flight/environment", {"inputs": {"site": SITE}})
    requests: dict = {}
    for key, button, valid, kind in ASK:
        if only and key not in only:
            continue
        try:
            out, requests[button] = one(b, key, button, valid, kind)
        except Exception as exc:  # noqa: BLE001 - written down, the check then fails with it
            out = {"error": f"{type(exc).__name__}: {exc}"[:500]}
        save(key, out)
        save("requests", requests)
        print(f"{key}: {out.get('error') or 'ok'}", flush=True)
