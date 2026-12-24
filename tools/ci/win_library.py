"""Fill a motor library with the app's own Download button on a GitHub Windows machine, for verify_T23 S3 (OpenRocket's three-stage example flies
Estes motors). The files stay on that machine: they are neither uploaded nor put into the installer. Called by win_check.py.

Usage: python tools/ci/win_library.py <user data folder>
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "engine"), str(ROOT / "tools")]


def main() -> int:
    import run_T18 as R18
    b = R18.AppBox()
    try:
        b.req("PUT", "/v1/online/settings", {"enabled": True})
        j = b.job("/v1/online/download", {"button": "thrustcurve.download"}, 900.0)
        made = Path(os.environ["ROCKETSTUDIO_USER_DATA"])
    finally:
        b.stop()
    r = j.get("result") or {}
    print(f"{j.get('state')}: {r.get('files')} files of {r.get('motors')} motors, {r.get('requests')} requests {j.get('error') or j.get('why') or ''}")
    if j.get("state") != "done":
        return 1
    shutil.copytree(made, Path(sys.argv[1]), dirs_exist_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
