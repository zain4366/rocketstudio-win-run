"""Headless check of the sidecar's engines (no shell, no browser): `--selfcheck [out.json]`.

Starts both engine workers exactly as the server does, waits for them, runs the two T2 cases
(the thermo one with a fresh solver, as T1 did) and one short hybrid burn (T19: CoolProp's binaries and
the shipped grids, which neither T2 case touches), and prints a JSON report. Used by
tools/run_T2.ps1 -Stage sidecar to prove the frozen folder works before Tauri is involved.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from .engines import EngineError, now_ms
from .worker import SMOKE_CASE


def hybrid_check() -> dict:
    """A 1-litre N2O blowdown motor on the shipped grid (the same motor tools/packaging/probe_imports.py runs)."""
    t = time.perf_counter()
    try:
        from ..hybrid import golden, module, n2o
        d = golden.demo_motor("n2o_blowdown")
        d["feed"]["tank"]["volume_m3"] = 0.001
        module.run_simulate(d, {"dt_s": 0.005})
        out = {"ok": True, "coolprop": n2o.coolprop_version(), "vapour_pressure_293K_Pa": n2o.sat(293.15).p}
    except Exception as exc:  # noqa: BLE001 - reported; the self-check fails on it
        out = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    out["seconds"] = time.perf_counter() - t
    return out


def run(argv: list[str]) -> int:
    from . import paths
    from .server import build_engines, setup_logging
    log_dir = paths.log_dir()
    setup_logging(log_dir)
    t0 = now_ms()
    mgr = build_engines(log_dir)
    mgr.start_all()
    ok = mgr.wait_all_ready(180.0)
    out: dict = {"frozen": paths.is_frozen(), "executable": sys.executable, "t0_ms": t0}
    try:
        if ok:
            for key, (eng, op, args) in {
                "thermo": ("thermo", "rocket", dict(SMOKE_CASE, fresh=True)),
                "flight": ("flight", "calisto_example", {}),
            }.items():
                t = time.perf_counter()
                try:
                    out[key] = {"ok": True, "result": mgr.request(eng, op, args, timeout=300.0)}
                except EngineError as exc:
                    out[key] = {"ok": False, "error": exc.as_dict()}
                    ok = False
                out[key]["seconds"] = time.perf_counter() - t
            out["hybrid"] = hybrid_check()
            ok = ok and out["hybrid"]["ok"]
        out["status"] = mgr.status()
        for name, s in out["status"].items():
            if s.get("ready_ms"):
                out.setdefault("ready_s", {})[name] = (s["ready_ms"] - t0) / 1000.0
    finally:
        mgr.stop_all()
    out["ok"] = bool(ok)
    text = json.dumps(out, indent=1, default=str)
    if argv:
        Path(argv[0]).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if ok else 1
