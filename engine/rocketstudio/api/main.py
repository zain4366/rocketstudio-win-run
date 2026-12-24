"""Sidecar entry point shared by `python -m rocketstudio.api` and the frozen executable.

  (no arguments)     HTTP server; prints "ROCKETSTUDIO_READY {port, pid}" when listening
  --worker NAME      engine worker process (thermo | flight | echo ...), see worker.py
  --selfcheck        headless check of both engines, prints JSON (tools/run_T2.ps1 -Stage sidecar)
  --warmup [install|manual] [--log-dir DIR]   first-run warm-up (T18): font cache and library imports, run by the installer
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    import os
    if argv and argv[0] == "--warmup" and "--log-dir" in argv:
        i = argv.index("--log-dir")
        if i + 1 < len(argv):
            os.environ["ROCKETSTUDIO_LOG_DIR"] = argv[i + 1]       # the app's logs folder: MPLCONFIGDIR goes beside it (paths.py)
    from . import paths
    paths.configure_frozen_env()
    if argv and argv[0] == "--warmup":
        from .warmup import run as warmup
        return warmup(argv[1:])
    if len(argv) >= 2 and argv[0] == "--worker":
        from .worker import run
        return run(argv[1])
    if argv and argv[0] == "--selfcheck":
        from .selfcheck import run as selfcheck
        return selfcheck(argv[1:])
    from .server import serve
    return serve()
