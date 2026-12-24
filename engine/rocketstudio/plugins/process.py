"""FLT-16: flying a project whose flight names plugins, from the app (ADR-025 decision 5).

One worker process per flight, made for it and thrown away after it: `<sidecar> --worker plugins` (api/worker.py PluginHandler). The app's own
flight engine and the Monte Carlo's workers never load a plugin. When the worker goes away in a plugin's call, the error names the plugin.
"""

from __future__ import annotations

import shutil
import tempfile
from typing import Any, Callable

from . import PluginError
from .guard import running, timeout_error
from .trust import Store


def plugin_rows(project: Any) -> list[dict]:
    m = project.modules.get("flight")
    rows = (m.inputs or {}).get("plugins") if m is not None else None
    return [r for r in rows or [] if isinstance(r, dict)]


def needed(project: Any, module: str) -> bool:
    """Will solving `module` fly a flight with plugins?"""
    if not plugin_rows(project):
        return False
    if module == "flight":
        return True
    from ..core import pipeline
    try:
        return "flight" in pipeline.plan(project, module)
    except Exception:  # noqa: BLE001 - the solve itself reports what is wrong with the project
        return False


def request(sc: Any, ctx: Any, args: dict, on_progress: Callable[[dict], None] | None = None, timeout: float = 1800.0) -> dict:
    """`pipeline_solve` in a worker of its own. `ctx` (a job's context) can stop it."""
    from ..api import paths
    from ..api.engines import EngineError, EngineProcess
    from ..core.jobs import JobCancelled
    cfg = Store(sc.user_dir).config()
    if cfg["enabled"] is not True:                                    # said here, before a process is started for nothing
        from .host import check
        check([], cfg)
    t = getattr(sc.engines, "engines", {}).get("flight")
    work = tempfile.mkdtemp(prefix="plugins-")
    cfg["marker"] = work
    e = EngineProcess("plugins", paths.worker_argv("plugins"), env=t.env if t else paths.worker_env(), cwd=t.cwd if t else None, log_path=t.log_path if t else None, max_restarts=0)
    ctx.on_cancel(e.stop)
    e.start()
    try:
        e.request("arm", cfg, timeout=120.0)
        return e.request("pipeline_solve", {**args, "use_cache": False}, timeout=timeout, on_progress=on_progress)
    except EngineError as exc:
        if ctx.cancelled:
            raise JobCancelled(ctx.job_id) from None
        w = running(work) if exc.code in ("ENGINE_CRASHED", "ENGINE_UNAVAILABLE") else None
        if w is None:
            raise
        import time
        if time.time() - float(w["since"]) >= float(w["limit_s"]):
            raise EngineError.from_dict(timeout_error(w["plugin"], w["hook"], float(w["limit_s"]))) from None
        raise EngineError("PLUGIN_CRASHED", f"plugin {w['plugin']} ended the process in {w['hook']}; the flight was stopped",
                          "the plugin left Python or crashed a library", f"correct {w['plugin']}, or take it out of the flight", "plugins") from None
    finally:
        e.stop()
        shutil.rmtree(work, ignore_errors=True)


__all__ = ["PluginError", "needed", "plugin_rows", "request"]
