"""Development only, never shipped: what the T23 measurements need and the repository may not or need not hold.

    python tools/t23/fetch_dev.py [folder]        default: ROCKET_T23_DEV, else dev/T23 next to the repository's folder

  logs/      the altimeter logs of validation/flight_ext/logs/sources.json that may not be copied (fetch_logs.py; pinned by SHA-256)
  kml/       the OGC KML 2.2 schema and the two schemas it uses (pinned by SHA-256)
  eccodes/   a Python environment of its own with ECMWF's ecCodes, the independent GRIB2 reader; the app never uses it

What is there and right is kept. Exit code 1 if anything is missing at the end."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import urllib.request
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_logs  # noqa: E402

SCHEMAS = {
    "ogckml22.xsd": ("https://schemas.opengis.net/kml/2.2.0/ogckml22.xsd", "67bb8fd82e7098245360f2aeb2afb561a8eb868ec3660dc06542475f67a4b665"),
    "atom-author-link.xsd": ("https://schemas.opengis.net/kml/2.2.0/atom-author-link.xsd", "62bb577edde174cfcc68c7edfdab04f49c455d194d83e2dfa9649605126fa884"),
    "xAL.xsd": ("https://docs.oasis-open.org/election/external/xAL.xsd", "cc8353e803f2ccb594cea247b00935477d672f2c5b5affc95a04cb3721a50f0e")}
ECCODES = ("eccodes==2.51.0", "numpy==2.5.5")


def python_of(folder: Path) -> Path:
    return folder / "eccodes" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _schema(p: Path, url: str, sha: str) -> bool:
    good = lambda: p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == sha  # noqa: E731
    if good():
        print(f"kept     {p.name}")
        return True
    try:
        with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310 - the https addresses above
            p.write_bytes(r.read(2_000_000))
    except OSError as exc:
        print(f"FAILED   {p.name}: {exc}")
        return False
    ok = good()
    print(f"{'fetched ' if ok else 'FAILED  '} {p.name}{'' if ok else ': it is not the pinned file'}")
    if not ok:
        p.unlink()
    return ok


def _eccodes(folder: Path) -> bool:
    py = python_of(folder)
    probe = [str(py), "-I", "-c", "import eccodes; print(eccodes.codes_get_api_version())"]
    if not py.is_file():
        venv.create(folder / "eccodes", with_pip=True)
        subprocess.run([str(py), "-I", "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--only-binary", ":all:", *ECCODES], check=False)
    r = subprocess.run(probe, capture_output=True, text=True)
    print(f"{'ready   ' if r.returncode == 0 else 'FAILED  '} ecCodes {r.stdout.strip() or r.stderr.strip()[-200:]}")
    return r.returncode == 0


def main(argv: list[str]) -> int:
    folder = Path(argv[0]) if argv else Path(os.environ.get("ROCKET_T23_DEV") or ROOT.parent / "dev" / "T23")
    (folder / "kml").mkdir(parents=True, exist_ok=True)
    print(f"development files in {folder}")
    ok = [fetch_logs.main([str(folder / "logs")]) == 0, *(_schema(folder / "kml" / n, u, s) for n, (u, s) in SCHEMAS.items()), _eccodes(folder)]
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
