"""First-run warm-up (T18; PLAN 8.11, T2 finding 3): `rocketstudio-sidecar --warmup [install|manual] [--log-dir <dir>]`.

Run by the installer's post-install hook (app/src-tauri/installer_hooks.nsh) so that the first launch after install starts as fast
as later ones: builds the matplotlib font cache in the app's own data folder (MPLCONFIGDIR beside the logs folder, the one the
sidecar uses at run time, api/paths.py), and imports every library the engines load (which also lets the virus scanner see the new
files once, here, instead of during the first launch). Writes <log dir>/warmup.json. Never touches the network.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import time
from pathlib import Path

# what the engines import at start-up and on their first solve (thermo: cea; flight: rocketpy, scipy, netCDF4, matplotlib)
IMPORTS = ("numpy", "scipy", "scipy.integrate", "scipy.interpolate", "pydantic", "matplotlib", "matplotlib.font_manager",
           "matplotlib.pyplot", "netCDF4", "cftime", "rocketpy", "cea", "reportlab.platypus", "reportlab.pdfbase.ttfonts", "yaml",
           "skfmm", "rocketstudio.flight.module", "rocketstudio.solid.motor", "rocketstudio.reports.pdf", "rocketstudio.aero.barrowman")


def run(argv: list[str]) -> int:
    when = argv[0] if argv and not argv[0].startswith("--") else "manual"
    t0 = time.perf_counter()
    out: dict = {"ran_at": when, "date_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "imports": {}, "failed": [],
                 "frozen": bool(getattr(sys, "frozen", False)), "executable": sys.executable}
    log_dir = Path(os.environ.get("ROCKETSTUDIO_LOG_DIR") or ".")
    mpl = os.environ.get("MPLCONFIGDIR")
    out["mplconfigdir"] = mpl
    for name in IMPORTS:
        t = time.perf_counter()
        try:
            importlib.import_module(name)
            out["imports"][name] = round(time.perf_counter() - t, 3)
        except Exception as exc:  # noqa: BLE001 - a missing optional library (skfmm) is recorded, not fatal
            out["failed"].append(f"{name}: {type(exc).__name__}: {exc}")
    try:
        from matplotlib import font_manager
        t = time.perf_counter()
        font_manager.findfont("DejaVu Sans")          # builds (or loads) the font cache
        out["font_cache_s"] = round(time.perf_counter() - t, 3)
        cache_dir = Path(mpl) if mpl else Path(font_manager.get_cachedir())
        out["font_cache_files"] = sorted(p.name for p in cache_dir.glob("fontlist*.json"))
        out["font_cache_dir"] = str(cache_dir)
    except Exception as exc:  # noqa: BLE001
        out["failed"].append(f"font cache: {type(exc).__name__}: {exc}")
        out["font_cache_files"] = []
    out["seconds"] = round(time.perf_counter() - t0, 3)
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "warmup.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    except OSError:
        pass
    print(json.dumps({k: out[k] for k in ("ran_at", "seconds", "failed")}))
    return 0
