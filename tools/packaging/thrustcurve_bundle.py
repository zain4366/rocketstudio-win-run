"""ThrustCurve.org snapshot for the installer (MOT-07, ADR-010 amendment 2, ADR-018 decision 21).

ThrustCurve.org gave its written permission to ship the whole motor database with the app (owner's decision 2026-11-28).
This tool builds the snapshot on the build machine with the app's own downloader (rocketstudio.motors.thrustcurve:
the same requests, the 1.0 s spacing, the licence manifest), into a temporary data folder, then writes

  <out>/files/...        the files exactly as downloaded (sha256 in the manifest)
  <out>/manifest.json    ThrustCurve's licence manifest of every file (licence class, data source, URLs)
  <out>/index.json       the library records (prebuilt so the app reads them once, without parsing 1,000+ files)
  <out>/PERMISSION.txt   the permission wording as the owner saved it (no e-mail addresses)
  <out>/BUNDLE.json      schema, snapshot time, counts, licence counts, the permission's sha256 and summary

The app reads <out> as data/motors/thrustcurve (rocketstudio-sidecar.spec). Without the owner's permission file nothing
is built and the spec ships no snapshot (the app then offers the download as before).

usage: thrustcurve_bundle.py --permission <file> --out <dir>      (network: www.thrustcurve.org only)
       thrustcurve_bundle.py --check <dir>                          (no network: re-hash the files against the manifest)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))

SCHEMA = "rocketstudio.thrustcurve_bundle/1"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
MIN_PERMISSION_CHARS = 20


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def read_permission(p: Path) -> tuple[str, str]:
    """(text, summary). The text is shipped in About: e-mail addresses are removed (privacy), nothing else changed."""
    raw = p.read_text(encoding="utf-8-sig", errors="replace").strip()
    text = EMAIL.sub("[address removed]", raw)
    if len(text) < MIN_PERMISSION_CHARS:
        raise SystemExit(f"thrustcurve_bundle: {p} holds no permission wording ({len(text)} characters)")
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return text, first[:200]


def build(permission: Path, out: Path, transport=None) -> dict:
    """`transport`: tests only (rocketstudio.net.fixture.FixtureTransport); the build uses the real one."""
    from rocketstudio.motors import thrustcurve
    from rocketstudio.motors.library import Library
    from rocketstudio.net import Client, OnlineSettings, grant_for_button
    text, summary = read_permission(permission)
    tmp = Path(tempfile.mkdtemp(prefix="tc_bundle_"))
    try:
        online = OnlineSettings(tmp / "settings")
        online.set_enabled(True)                       # this temporary folder only; the user's settings are not touched
        lib = Library(tmp / "data")
        t0 = time.perf_counter()
        kw = {"transport": transport, "min_gap_s": 0.0} if transport is not None else {}
        res = thrustcurve.run_download(lib, Client(grant_for_button("thrustcurve.download", online), **kw))
        secs = time.perf_counter() - t0
        man = thrustcurve.read_manifest(lib.tc_dir) or {}
        recs = [r for r in lib.stored() if r.get("origin") == "thrustcurve"]
        if not man.get("files") or not recs:
            raise SystemExit(f"thrustcurve_bundle: the download stored {len(man.get('files') or [])} files, {len(recs)} records")
        stage = out.with_name(out.name + ".new")
        shutil.rmtree(stage, ignore_errors=True)
        shutil.copytree(lib.tc_dir / "files", stage / "files")
        (stage / "manifest.json").write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")
        (stage / "index.json").write_text(json.dumps({"schema": "rocketstudio.motor_index/1", "records": recs},
                                                     separators=(",", ":"), sort_keys=True), encoding="utf-8")
        (stage / "PERMISSION.txt").write_text(text + "\n", encoding="utf-8")
        files = [e for e in man["files"] if isinstance(e, dict) and e.get("file")]
        info = {"schema": SCHEMA, "source": "ThrustCurve.org", "site": thrustcurve.SITE, "api": thrustcurve.BASE,
                "snapshot_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                "files": len(files), "records": len(recs), "download_seconds": round(secs, 1),
                "requests": res.get("requests"), "licence_counts": man.get("licence_counts") or {},
                "source_counts": man.get("source_counts") or {},
                "permission": {"sha256": sha256(text.encode("utf-8")), "summary": summary, "file": "PERMISSION.txt",
                               "decision": "owner's decision 2026-11-28 (ADR-010 amendment 2, ADR-018 decision 21)"},
                "note": "Each file keeps the licence class its contributor chose (manifest.json); the Motor Library shows it."}
        (stage / "BUNDLE.json").write_text(json.dumps(info, indent=1, sort_keys=True), encoding="utf-8")
        shutil.rmtree(out, ignore_errors=True)
        stage.rename(out)
        return info
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check(d: Path) -> dict:
    """Every manifest file present with its sha256; index records = BUNDLE.json's count; permission present and hashed."""
    info = json.loads((d / "BUNDLE.json").read_text(encoding="utf-8"))
    man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    idx = json.loads((d / "index.json").read_text(encoding="utf-8"))
    probs = []
    if info.get("schema") != SCHEMA:
        probs.append(f"BUNDLE.json schema {info.get('schema')!r}")
    files = [e for e in man.get("files") or [] if isinstance(e, dict) and e.get("file")]
    bad = 0
    for e in files:
        p = d / "files" / e["file"]
        if not p.is_file() or sha256(p.read_bytes()) != e.get("sha256"):
            bad += 1
    if bad:
        probs.append(f"{bad} of {len(files)} files missing or changed")
    if len(files) != info.get("files"):
        probs.append(f"manifest lists {len(files)} files, BUNDLE.json says {info.get('files')}")
    recs = idx.get("records") or []
    if len(recs) != info.get("records"):
        probs.append(f"index.json has {len(recs)} records, BUNDLE.json says {info.get('records')}")
    lic = {str(e.get("licence")) for e in files}
    if not lic <= {"PD", "free", "other", "unknown"}:
        probs.append(f"licence classes outside PD/free/other/unknown: {sorted(lic)}")
    if any((r.get("licence") or {}).get("class") not in ("PD", "free", "other", "unknown") for r in recs):
        probs.append("a record lost its licence class")
    perm = d / "PERMISSION.txt"
    ptxt = perm.read_text(encoding="utf-8").strip() if perm.is_file() else ""
    if not ptxt or sha256(ptxt.encode("utf-8")) != (info.get("permission") or {}).get("sha256"):
        probs.append("PERMISSION.txt missing or not the text BUNDLE.json hashed")
    if EMAIL.search(ptxt):
        probs.append("PERMISSION.txt contains an e-mail address")
    return {"ok": not probs, "problems": probs, "files": len(files), "records": len(recs), "snapshot_utc": info.get("snapshot_utc"),
            "licence_counts": info.get("licence_counts")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--permission", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--check", type=Path)
    a = ap.parse_args()
    if a.check:
        r = check(a.check)
        print(json.dumps(r, indent=1))
        return 0 if r["ok"] else 1
    if not (a.permission and a.out):
        ap.error("--permission and --out (or --check)")
    if not a.permission.is_file():
        print(f"thrustcurve_bundle: no permission file at {a.permission}: no snapshot built (the app offers the download)")
        return 3
    info = build(a.permission, a.out)
    r = check(a.out)
    print(json.dumps({"built": info, "check": r}, indent=1))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
