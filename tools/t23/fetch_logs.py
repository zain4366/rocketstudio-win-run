"""Development only, never shipped: downloads the altimeter logs of validation/flight_ext/logs/sources.json that may not be copied into the
repository (GPL-3.0 or no licence stated) for verify_T23 L1 and L2, and checks every file against its pinned SHA-256.

    python tools/t23/fetch_logs.py <folder>

A file already there with the right SHA-256 is kept. Exit code 1 if any file could not be had; the check then says so."""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

LOGS = Path(__file__).resolve().parents[2] / "validation" / "flight_ext" / "logs"


def sources() -> list[dict]:
    return json.loads((LOGS / "sources.json").read_text(encoding="utf-8"))["files"]


def load(row: dict, folder: Path | None) -> bytes:
    """The file's bytes, checked; FileNotFoundError when it was not downloaded, ValueError when it is not the pinned file."""
    if row["in_repository"]:
        raw = (LOGS / row["file"]).read_bytes()
        raw = gzip.decompress(raw) if row["file"].endswith(".gz") else raw
    else:
        if folder is None:
            raise FileNotFoundError(f"{row['id']} is not in the repository; run tools/t23/fetch_logs.py")
        raw = (Path(folder) / f"{row['id']}{Path(row['file']).suffix}").read_bytes()
    if hashlib.sha256(raw).hexdigest() != row["sha256"]:
        raise ValueError(f"{row['id']} is not the pinned file")
    return raw


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    folder = Path(argv[0])
    folder.mkdir(parents=True, exist_ok=True)
    bad = 0
    for row in sources():
        if row["in_repository"]:
            continue
        try:
            load(row, folder)
            print(f"kept     {row['id']}")
            continue
        except (OSError, ValueError):
            pass
        try:
            with urllib.request.urlopen(row["url"], timeout=60) as r:  # noqa: S310 - https addresses pinned in sources.json
                raw = r.read(row["bytes"] + 1)
            (folder / f"{row['id']}{Path(row['file']).suffix}").write_bytes(raw)
            load(row, folder)
            print(f"fetched  {row['id']} ({len(raw)} bytes)")
        except (OSError, ValueError) as exc:
            bad += 1
            print(f"FAILED   {row['id']}: {exc}")
        time.sleep(0.5)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
