"""MOT-02 / SET-06: the "Download ThrustCurve database" job (ADR-010).

Runs only with a grant from the Download button's route (rocketstudio.net). Steps: metadata, one
search per impulse class (every availability), the motors whose search result lists data files
(dataFiles > 0, checked here), then downloads of at most 20 motor IDs per request with data "both"
(the file, and ThrustCurve's own parsed points). Every press is a full refresh: the cache becomes
exactly what ThrustCurve.org lists now. Everything lands in a staging folder; the files folder, the
manifest and the library index are replaced by renames in one commit at the end (library.commit,
library.Swap), so a cancelled or failed download stores nothing.

Criteria not sent (ADR-010 amendment 1, T10 laptop round 1, 2026-11-14): the live API answers
hasDataFiles and dataUpdatedSince with 0 matches whatever their value, so every search came back
empty and the first laptop download stored 0 files. A search criterion the API reports with an
error, or a download that finds no motor or no file, fails the job (nothing stored) instead of
ending "done" with an empty cache.

Manifest (cache/thrustcurve/manifest.json), one entry per file: motor_id, simfile_id, format, file
(name in files/), sha256, size, licence (PD / free / other / unknown: the API's "license", absent =
unknown), data_source (cert / mfr / user / unknown), data_url, info_url, downloaded_utc, the motor's
catalogue values from the search result, tc_impulse_Ns (the integral of ThrustCurve's own points of
this file, verify_T10 L1's reference), tc_samples, parse_error (if our reader refused it).
"""

from __future__ import annotations

import base64
import binascii
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from ..io.errors import MotorFileError
from . import curve
from .library import Library, Swap, commit, make_record, parse_file, sha256

BASE = "https://www.thrustcurve.org/api/v1/"
SITE = "https://www.thrustcurve.org/"
MANIFEST_SCHEMA = "rocketstudio.thrustcurve_cache/1"
IDS_PER_REQUEST = 20                     # ADR-010
SEARCH_MAX_RESULTS = 10000
FORMATS = {"RASP": ".eng", "RockSim": ".rse"}
LICENCE_CLASSES = ("PD", "free", "other")
DATA_SOURCES = ("cert", "mfr", "user")
CATALOGUE_KEYS = ("totImpulseNs", "avgThrustN", "maxThrustN", "burnTimeS", "totalWeightG", "propWeightG", "diameter", "length",
                  "delays", "delayAdjustable", "propInfo", "type", "commonName", "designation", "manufacturer",
                  "manufacturerAbbrev", "impulseClass", "certOrg", "availability", "updatedOn", "infoUrl", "caseInfo")


class DownloadError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def read_manifest(tc_dir: Path | None) -> dict | None:
    if tc_dir is None:
        return None
    p = tc_dir / "manifest.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def licence_class(item: dict) -> str:
    v = item.get("license")
    return v if v in LICENCE_CLASSES else "unknown"


def data_source(item: dict) -> str:
    v = item.get("source")
    return v if v in DATA_SOURCES else "unknown"


def samples_impulse(samples: Any) -> tuple[float | None, int]:
    """Integral of ThrustCurve's own parsed points of a file (trapezoid, from (0, 0))."""
    pts = []
    if isinstance(samples, list):
        for s in samples:
            if isinstance(s, dict):
                try:
                    t, f = float(s.get("time")), float(s.get("thrust"))
                except (TypeError, ValueError):
                    return None, 0
                pts.append([t, f])
    if len(pts) < 2 or any(b[0] < a[0] for a, b in zip(pts, pts[1:])):
        return None, len(pts)
    return curve.impulse(pts), len(pts)


def decode_item(item: Any) -> tuple[str, bytes]:
    """(format, file bytes) of one download result; MotorFileError when malformed (QA-02)."""
    if not isinstance(item, dict):
        raise MotorFileError("TC_BAD_ITEM", "a download result is not an object")
    fmt = item.get("format")
    if not isinstance(fmt, str) or fmt not in FORMATS:
        raise MotorFileError("TC_FORMAT", f"unsupported data format {str(fmt)[:20]!r}")
    raw = item.get("data")
    if not isinstance(raw, str) or not raw:
        raise MotorFileError("TC_NO_DATA", "the result carries no file")
    if len(raw) > 2_000_000:
        raise MotorFileError("FILE_TOO_LARGE", "the file is larger than 1.5 MB")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise MotorFileError("TC_BASE64", "the file is not valid Base64") from None
    return fmt, data


def _ident(v: Any, n: int = 40) -> str:
    s = str(v or "")
    return "".join(ch for ch in s if ch.isalnum())[:n]


def record_for(tc_dir: Path | None, e: dict) -> dict | None:
    """Library records of one manifest entry (re-read from the cached file)."""
    if tc_dir is None or not isinstance(e, dict) or e.get("parse_error"):
        return None
    p = tc_dir / "files" / str(e.get("file", ""))
    if not p.is_file():
        return {"records": [], "error": {"name": str(e.get("file")), "code": "MISSING", "message": "cached file missing"}}
    data = p.read_bytes()
    try:
        motors = parse_file(data, e.get("format", "RASP"))
    except MotorFileError as exc:
        return {"records": [], "error": {"name": p.name, **exc.as_dict()}}
    return {"records": [_record(m, j, e, data) for j, m in enumerate(motors)]}


def _record(m: dict, j: int, e: dict, data: bytes) -> dict:
    cat = e.get("catalogue") or {}
    m = dict(m)
    m["manufacturer"] = cat.get("manufacturer") or m.get("manufacturer") or cat.get("manufacturerAbbrev") or ""
    m["propellant"] = cat.get("propInfo") or ""
    m["type"] = cat.get("type") or m.get("type") or ""
    if not m.get("delays") and cat.get("delays"):
        m["delays"] = str(cat.get("delays"))
    rec = make_record(m, key=f"tc:{e['simfile_id']}" + (f":{j}" if j else ""), origin="thrustcurve",
                      file={"name": e.get("file"), "stored": e.get("file"), "format": e.get("format"), "sha256": sha256(data), "size": len(data)},
                      licence=e.get("licence", "unknown"),
                      source={"kind": "thrustcurve", "data_source": e.get("data_source", "unknown"), "url": e.get("data_url"),
                              "info_url": e.get("info_url"), "simfile_id": e.get("simfile_id"), "motor_id": e.get("motor_id"),
                              "downloaded_utc": e.get("downloaded_utc"),
                              "text": f"ThrustCurve.org file {e.get('simfile_id')} ({e.get('data_source', 'unknown')} data)"})
    it = rec["stats"]["total_impulse_Ns"]
    c_it = cat.get("totImpulseNs")
    rec["catalogue"] = {"total_impulse_Ns": c_it, "average_thrust_N": cat.get("avgThrustN"), "burn_time_s": cat.get("burnTimeS"),
                        "impulse_class": cat.get("impulseClass"), "common_name": cat.get("commonName"),
                        "impulse_diff_rel": (it - float(c_it)) / float(c_it) if isinstance(c_it, (int, float)) and c_it else None}
    rec["tc_parse"] = {"total_impulse_Ns": e.get("tc_impulse_Ns"), "samples": e.get("tc_samples")}
    return rec


def site_url(v: Any) -> str:
    """An absolute https://www.thrustcurve.org/ link from the API's (often relative) infoUrl/dataUrl;
    "" for anything pointing elsewhere."""
    u = urljoin(SITE, str(v or "").strip()[:300])
    sp = urlsplit(u)
    return u if sp.scheme == "https" and sp.hostname == urlsplit(SITE).hostname else ""


def _criteria_errors(ans: Any) -> list[str]:
    out: list[str] = []
    if not isinstance(ans, dict):
        return out
    for c in ans.get("criteria") or []:
        if isinstance(c, dict) and c.get("error"):
            out.append(f"{str(c.get('name'))[:40]}: {str(c.get('error'))[:200]}")
    if ans.get("error"):
        out.append(str(ans.get("error"))[:200])
    return out


def run_download(lib: Library, client: Any, ctx: Any = None, refresh: bool = True) -> dict[str, Any]:
    """The job behind the "Download ThrustCurve database" button (MOT-02, SET-06). `refresh` is kept
    for the route's signature; every download is a full refresh (module text)."""
    from ..net import utc_now
    if lib.tc_dir is None:
        raise DownloadError("NO_DATA_FOLDER", "there is no data folder to keep the downloaded files in")
    with lib.write_lock:
        old = read_manifest(lib.tc_dir) or {}
        stage = lib.staging("thrustcurve")
        try:
            prog = (lambda f, m: ctx.progress(f, m)) if ctx is not None else (lambda f, m: None)
            prog(0.01, "asking ThrustCurve.org for its motor list")
            meta = client.post_json(BASE + "metadata.json", {}, ctx)
            classes = [c for c in (meta or {}).get("impulseClasses") or [] if isinstance(c, str) and len(c) <= 4]
            if not classes:
                raise DownloadError("TC_NO_CLASSES", "ThrustCurve.org listed no impulse classes")
            motors: dict[str, dict] = {}
            listed = no_data = 0
            for k, c in enumerate(classes):
                body = {"impulseClass": c, "availability": "all", "maxResults": SEARCH_MAX_RESULTS}
                prog(0.02 + 0.13 * k / len(classes), f"listing class {c} motors")
                ans = client.post_json(BASE + "search.json", body, ctx)
                errs = _criteria_errors(ans)
                if errs:
                    raise DownloadError("TC_SEARCH_REFUSED", f"ThrustCurve.org refused the search for class {c}",
                                        why="; ".join(errs)[:300], fix="the API may have changed; see ADR-010")
                for r in (ans or {}).get("results") or []:
                    if not (isinstance(r, dict) and _ident(r.get("motorId"))):
                        continue
                    listed += 1
                    n = r.get("dataFiles")
                    if isinstance(n, (int, float)) and not isinstance(n, bool) and n <= 0:
                        no_data += 1
                        continue
                    motors[_ident(r["motorId"])] = r
            ids = sorted(motors)
            if not ids:
                raise DownloadError("TC_NO_MOTORS", f"ThrustCurve.org listed {listed} motors and none with data files",
                                    why="every search came back without a motor that has a data file",
                                    fix="the API may have changed; see ADR-010")
            started = utc_now()
            entries: dict[str, dict] = {}
            nbatch = (len(ids) + IDS_PER_REQUEST - 1) // IDS_PER_REQUEST
            for b in range(nbatch):
                batch = ids[b * IDS_PER_REQUEST:(b + 1) * IDS_PER_REQUEST]
                prog(0.15 + 0.7 * b / nbatch, f"downloading files: batch {b + 1} of {nbatch} ({len(entries)} files so far)")
                ans = client.post_json(BASE + "download.json", {"motorIds": batch, "data": "both"}, ctx)
                errs = _criteria_errors(ans)
                if errs and not (ans or {}).get("results"):
                    raise DownloadError("TC_DOWNLOAD_REFUSED", "ThrustCurve.org refused a download request",
                                        why="; ".join(errs)[:300], fix="try again later; see ADR-010")
                for item in (ans or {}).get("results") or []:
                    e = _entry(item, motors, stage, started)
                    if e is not None:
                        entries[e["simfile_id"]] = e
            stored = [e for e in entries.values() if e.get("file")]
            if not stored:
                raise DownloadError("TC_NO_FILES", f"ThrustCurve.org returned no usable file for {len(ids)} motors",
                                    fix="the API may have changed; see ADR-010")
            if ctx is not None:
                ctx.check_cancelled()
            prog(0.86, "reading the files and writing the licence manifest")
            files = sorted(entries.values(), key=lambda e: e["simfile_id"])
            manifest = {"schema": MANIFEST_SCHEMA, "source": "ThrustCurve.org", "api": BASE, "adr": "ADR-010",
                        "last_download_utc": started, "previous_download_utc": old.get("last_download_utc"),
                        "origin": client.grant.origin, "motors_listed": listed, "motors_without_data": no_data,
                        "motors_with_data": len(ids), "files": files,
                        "licence_counts": _counts(files, "licence"), "source_counts": _counts(files, "data_source"),
                        "note": "Downloaded at runtime from the Download button; never bundled with the app. Each file keeps "
                                "the licence its contributor chose (PD, free, other, unknown)."}
            # library records: imported files as before, ThrustCurve ones from the new files only
            recs = [r for r in lib.stored() if r.get("origin") != "thrustcurve"]
            perr = 0
            for k, e in enumerate(files):
                if ctx is not None and k % 50 == 0:
                    ctx.check_cancelled()
                if not e.get("file") or e.get("parse_error"):
                    perr += 1
                    continue
                data = (stage / "files" / e["file"]).read_bytes()
                try:
                    recs.extend(_record(m, j, e, data) for j, m in enumerate(parse_file(data, e["format"])))
                except MotorFileError:
                    perr += 1
            sw = Swap(lib, stage)
            sw.folder(lib.tc_dir / "files", stage / "files")
            man_new = stage / "manifest.new.json"
            man_new.write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
            sw.file(lib.tc_dir / "manifest.json", man_new)
            prog(0.95, "storing the files and the licence manifest")
            lib.prepare_index(sw, recs, ctx)
            if ctx is not None:
                ctx.check_cancelled()
            commit(ctx, sw.apply, sw.rollback)
            return {"files": len(stored), "files_total": len(files), "motors": len(ids), "motors_listed": listed,
                    "motors_without_data": no_data, "parse_errors": perr,
                    "requests": len(client.requests), "bytes_received": client.bytes_received, "bytes_sent": client.bytes_sent,
                    "origin": client.grant.origin, "licence_counts": manifest["licence_counts"]}
        finally:
            lib.discard(stage)


def _entry(item: Any, motors: dict, stage: Path, when: str) -> dict | None:
    if not isinstance(item, dict):
        return None
    sid, mid = _ident(item.get("simfileId")), _ident(item.get("motorId"))
    if not sid or not mid:
        return None
    try:
        fmt, data = decode_item(item)
    except MotorFileError as exc:
        return {"simfile_id": sid, "motor_id": mid, "format": str(item.get("format"))[:12], "file": None, "licence": licence_class(item),
                "data_source": data_source(item), "parse_error": exc.as_dict(), "downloaded_utc": when,
                "data_url": site_url(item.get("dataUrl")), "info_url": site_url(item.get("infoUrl"))}
    fname = f"{sid}{FORMATS[fmt]}"
    (stage / "files").mkdir(parents=True, exist_ok=True)
    (stage / "files" / fname).write_bytes(data)
    perr = None
    try:
        parse_file(data, fmt)
    except MotorFileError as exc:
        perr = exc.as_dict()
    tc_it, n = samples_impulse(item.get("samples"))
    cat = {k: motors.get(mid, {}).get(k) for k in CATALOGUE_KEYS if motors.get(mid, {}).get(k) is not None}
    return {"simfile_id": sid, "motor_id": mid, "format": fmt, "file": fname, "sha256": sha256(data), "size": len(data),
            "licence": licence_class(item), "data_source": data_source(item), "data_url": site_url(item.get("dataUrl")),
            "info_url": site_url(item.get("infoUrl")), "downloaded_utc": when, "catalogue": cat, "tc_impulse_Ns": tc_it,
            "tc_samples": n, "parse_error": perr}


def _counts(files: list[dict], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in files:
        out[f.get(key, "unknown")] = out.get(f.get(key, "unknown"), 0) + 1
    return dict(sorted(out.items()))


def _snapshot(lib: Library) -> dict[str, bytes | None]:
    out = {}
    for p in (lib.tc_dir / "manifest.json", lib.index_path):
        out[str(p)] = p.read_bytes() if p is not None and p.is_file() else None
    return out


def _restore(lib: Library, snap: dict[str, bytes | None]) -> None:
    for name, data in snap.items():
        p = Path(name)
        if data is None:
            p.unlink(missing_ok=True)
        else:
            tmp = p.with_name(p.name + ".restore.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, p)
    lib._cache = None


def clear_cache(lib: Library) -> dict[str, Any]:
    """Settings > Online data: remove every downloaded file, its manifest and its index records."""
    with lib.write_lock:
        n = 0
        if lib.tc_dir and lib.tc_dir.is_dir():
            n = sum(1 for _ in (lib.tc_dir / "files").glob("*")) if (lib.tc_dir / "files").is_dir() else 0
            lib.discard(lib.tc_dir)
        lib._set_index([r for r in lib.stored() if r.get("origin") != "thrustcurve"])
        return {"removed_files": n}


def status(lib: Library) -> dict[str, Any]:
    """What Settings > Online data shows. Read from the manifest only: no walk over the files folder,
    which a running download replaces by a rename (round 3: a walk racing that rename raised, the status
    route answered 500, and the download tour stopped following the job)."""
    man = read_manifest(lib.tc_dir) or {}
    files = man.get("files") or []
    size = sum(int(e.get("size") or 0) for e in files if isinstance(e, dict))
    b = lib.bundle_info() or {}
    bundled = {"records": b.get("records"), "files": b.get("files"), "snapshot_utc": b.get("snapshot_utc"),
               "licence_counts": b.get("licence_counts") or {}, "permission": (b.get("permission") or {}).get("summary"),
               "shown": bool(b) and not files} if b else None
    return {"files": len(files), "last_download_utc": man.get("last_download_utc"), "bytes": size,
            "licence_counts": man.get("licence_counts") or {}, "source_counts": man.get("source_counts") or {},
            "folder": str(lib.tc_dir) if lib.tc_dir else None, "bundled": bundled}
