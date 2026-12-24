"""Application identity and version strings for provenance (SH-03, EXP-01).

Reads shared/constants.json (APP_NAME is never written as a literal outside that file; PLAN 4.5).
Standard library plus pydantic only: nothing here imports an engine.
"""

from __future__ import annotations

import json
import os
import platform
import sys
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def _bundle() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return REPO


@lru_cache(maxsize=1)
def constants() -> dict:
    return json.loads((_bundle() / "shared" / "constants.json").read_text(encoding="utf-8"))


def app_ref() -> dict[str, str]:
    c = constants()
    return {"name": str(c["APP_NAME"]), "version": str(c.get("APP_VERSION", "0.0.0"))}


def base_engines() -> dict[str, str]:
    """Versions every result records: our engine package, Python and pydantic."""
    from .. import __version__
    try:
        import pydantic
        pyd = str(pydantic.VERSION)
    except Exception:  # noqa: BLE001
        pyd = "missing"
    return {"rocketstudio": __version__, "python": platform.python_version(), "pydantic": pyd}


def utc_now() -> str:
    """ISO 8601 UTC with milliseconds, e.g. 2026-11-10T09:15:30.250Z."""
    t = datetime.now(timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def user_data_dir() -> Path:
    """Per-user folder for the run store and caches (SET-05 makes it configurable in T25).

    ROCKETSTUDIO_USER_DATA overrides; otherwise %LOCALAPPDATA%\\<package> on Windows and
    ~/.local/share/<package> elsewhere (PLAN 4.7: portable paths).
    """
    env = os.environ.get("ROCKETSTUDIO_USER_DATA")
    if env:
        return Path(env)
    pkg = str(constants().get("PACKAGE_NAME", "rocketstudio"))
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / pkg
    return Path.home() / ".local" / "share" / pkg


def data_dir() -> Path:
    """Bundled read-only data/ (ROCKETSTUDIO_DATA overrides, as in rocketstudio.thermo)."""
    env = os.environ.get("ROCKETSTUDIO_DATA")
    return Path(env) if env else _bundle() / "data"
