"""The network capture of version 1.0 (verify_T32 O1; ADR-003): the app shows every page, solves, flies with a plugin that tries to reach other computers and writes its reports, and no packet may leave the machine.

T25's capture and its tour through every page of the navigation (tools/t25/capture.py, app/ui/shell/js/tour.js t25Tour), run on this code: in the cloud in a network namespace whose only way out is read packet by
packet, on Windows in the installed app under offline_check.ps1. Called by `python tools/run_T32.py capture` -> results/T32/capture.json"""

from __future__ import annotations

import importlib.util
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(logs: Path) -> dict:
    spec = importlib.util.spec_from_file_location("t25_capture", ROOT / "tools" / "t25" / "capture.py")
    c = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(c)
    with tempfile.TemporaryDirectory() as tmp:
        d = c.windows(Path(tmp)) if os.name == "nt" else c.linux(Path(tmp))
        for f in Path(tmp).glob("sidecar.log"):
            logs.mkdir(parents=True, exist_ok=True)
            (logs / "capture_sidecar.log").write_bytes(f.read_bytes())
    return d
