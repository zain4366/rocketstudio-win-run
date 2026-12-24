"""Where the sidecar finds its UI, constants, CEA data and its own executable (ADR-007).

Two layouts:
  development  repo checkout; `python -m rocketstudio.api` from engine/
  frozen       PyInstaller onedir: <install>/sidecar/rocketstudio-sidecar.exe with the bundle in
               sys._MEIPASS (<install>/sidecar/_internal): ui/, shared/constants.json,
               data/propellants/, cea/data/{thermo,trans}.lib
Standard library only: the HTTP process must start fast (amendment A2), so nothing here may
import NumPy, SciPy, CEA or RocketPy.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import MutableMapping

REPO = Path(__file__).resolve().parents[3]


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Root of bundled read-only files (sys._MEIPASS when frozen, the repo otherwise)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return REPO


def ui_dir() -> Path:
    env = os.environ.get("ROCKETSTUDIO_UI_DIR")
    if env:
        return Path(env)
    return bundle_dir() / "ui" if is_frozen() else REPO / "app" / "ui" / "shell"


def constants() -> dict:
    p = bundle_dir() / "shared" / "constants.json"
    return json.loads(p.read_text(encoding="utf-8"))


def worker_argv(name: str) -> list[str]:
    """Command line for an engine worker: the same executable, in worker mode."""
    if is_frozen():
        return [sys.executable, "--worker", name]
    return [sys.executable, "-m", "rocketstudio.api", "--worker", name]


def worker_env() -> dict[str, str]:
    """The environment of an engine worker: this process's own without the app's token, and in a development tree with the engine on the path."""
    env = dict(os.environ)
    env.pop("ROCKETSTUDIO_TOKEN", None)
    env.update(PYTHONUNBUFFERED="1", MPLBACKEND="Agg", PYTHONIOENCODING="utf-8")
    if not is_frozen():
        eng = str(REPO / "engine")
        env["PYTHONPATH"] = eng + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def configure_frozen_env(environ: MutableMapping[str, str] | None = None) -> None:
    """Point CEA and the data library at the bundle (T1 notes; ADR-002 decision 4).

    rocketstudio.thermo loads thermo.lib/trans.lib from ROCKETSTUDIO_CEA_DATA when set, never
    from the working directory. Values already set (for tests or diagnosis) are kept.
    """
    env = os.environ if environ is None else environ
    if not is_frozen():
        return
    b = bundle_dir()
    env.setdefault("ROCKETSTUDIO_CEA_DATA", str(b / "cea" / "data"))
    env.setdefault("ROCKETSTUDIO_DATA", str(b / "data"))
    env.setdefault("CEA_SKIP_INIT", "1")
    env.setdefault("MPLBACKEND", "Agg")
    # PyInstaller's matplotlib runtime hook points MPLCONFIGDIR at a fresh temporary folder in
    # every process, so matplotlib would rebuild its font cache (seconds) on every launch and the
    # flight engine would start slowly (UX-S2). Keep the cache beside the app's logs instead.
    logs = env.get("ROCKETSTUDIO_LOG_DIR")
    if logs:
        mpl = Path(logs).parent / "mplconfig"
        try:
            mpl.mkdir(parents=True, exist_ok=True)
            env["MPLCONFIGDIR"] = str(mpl)
        except OSError:
            pass


def log_dir() -> Path:
    env = os.environ.get("ROCKETSTUDIO_LOG_DIR")
    p = Path(env) if env else (REPO / "build" / "T2" / "dev_logs")
    p.mkdir(parents=True, exist_ok=True)
    return p
