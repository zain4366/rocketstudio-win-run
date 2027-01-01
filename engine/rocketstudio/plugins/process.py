"""FLT-16: flying a project whose flight names plugins, from the app (ADR-025 decision 5).

One worker process per flight, made for it and thrown away after it: `<sidecar> --worker plugins` (api/worker.py PluginHandler). The app's own
flight engine and the Monte Carlo's standing workers never load a plugin: a Monte Carlo of a flight with plugins gets workers of its own, made for it and
thrown away after it (`Pool`, ADR-037 decision 15). When a worker goes away in a plugin's call, the error names the plugin.
"""

from __future__ import annotations

import contextlib
import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable

from . import PluginError
from .guard import MARKER, running, timeout_error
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


def config_of(sc: Any, rows: list) -> dict:
    """What a worker is armed with, after the same look at the switch, the trust and the files that the worker takes: said before a process is started or anything flies."""
    from types import SimpleNamespace

    from .host import check
    cfg = Store(sc.user_dir).config()
    check([SimpleNamespace(**r) for r in rows], cfg)
    return cfg


def _worker(sc: Any, name: str, max_restarts: int = 0, log: Any = None) -> Any:
    from ..api import paths
    from ..api.engines import EngineProcess
    t = (getattr(sc.engines, "engines", None) or {}).get("flight") if sc.engines is not None else None
    return EngineProcess(name, paths.worker_argv("plugins"), env=t.env if t else paths.worker_env(), cwd=t.cwd if t else None, log_path=log or (t.log_path if t else None),
                         max_restarts=max_restarts)


def _gone(exc: Any, marker: Any) -> Any:
    """The worker went away: the error that names the plugin it was in, or the error itself."""
    import time

    from ..api.engines import EngineError
    w = running(marker) if exc.code in ("ENGINE_CRASHED", "ENGINE_UNAVAILABLE", "ENGINE_TIMEOUT") else None
    if w is None:
        return exc
    if time.time() - float(w["since"]) >= float(w["limit_s"]):
        return EngineError.from_dict(timeout_error(w["plugin"], w["hook"], float(w["limit_s"])))
    return EngineError("PLUGIN_CRASHED", f"plugin {w['plugin']} ended the process in {w['hook']}; the flight was stopped",
                       "the plugin left Python or crashed a library", f"correct {w['plugin']}, or take it out of the flight", "plugins")


class _Armed:
    """A Monte Carlo worker that flies plugins. Each request carries what the worker is armed with, because a worker that a plugin brought down comes back unarmed."""

    def __init__(self, process: Any, cfg: dict, marker: str):
        self.process, self.cfg, self.marker = process, {**cfg, "marker": marker}, marker

    def request(self, op: str, args: dict, timeout: float | None = None) -> Any:
        from ..api.engines import EngineError
        try:
            return self.process.request(op, {**args, "plugins": self.cfg}, timeout=timeout)
        except EngineError as exc:
            said = _gone(exc, self.marker)
            over = exc.code == "PLUGIN_TIMEOUT"                        # the worker said so itself, and is about to end: the next run must not reach it
            if over:
                self.process.interrupt()
            if over or said is not exc:                                # read once: the next worker may go away before it has written its own
                with contextlib.suppress(OSError):
                    (Path(self.marker) / MARKER).unlink()
            raise said from None

    def interrupt(self) -> None:
        self.process.interrupt()


class Pool:
    """The workers of one Monte Carlo with plugins (mc.runner.run_pool flies on them): `with Pool(sc, rows, n) as p: p.run(case, folder, indices, on_result, cancel)`."""

    def __init__(self, sc: Any, rows: list, n: int, folder: Any):
        self.cfg, self.work = config_of(sc, rows), tempfile.mkdtemp(prefix="plugins-")
        Path(folder).mkdir(parents=True, exist_ok=True)
        self.workers = []
        for k in range(int(n)):
            marker = Path(self.work) / str(k)
            marker.mkdir()
            self.workers.append(_Armed(_worker(sc, f"plugins{k + 1}", 1000, Path(folder) / f"engine_plugins{k + 1}.log"), self.cfg, str(marker)))

    def __enter__(self) -> Any:
        for w in self.workers:
            w.process.start()
        return self

    def __exit__(self, *_: Any) -> None:
        for w in self.workers:
            w.process.stop()
        shutil.rmtree(self.work, ignore_errors=True)

    def run(self, case: dict, folder: Any, indices: list[int], on_result: Callable[[dict], None], cancel: Any = None) -> dict:
        from ..mc import runner
        path, key = runner.write_case(case, folder)
        return runner.run_pool(self.workers, case, path, key, indices, on_result, cancel)


def request(sc: Any, ctx: Any, args: dict, on_progress: Callable[[dict], None] | None = None, timeout: float = 1800.0) -> dict:
    """`pipeline_solve` in a worker of its own. `ctx` (a job's context) can stop it."""
    from ..api.engines import EngineError
    from ..core.jobs import JobCancelled
    cfg = Store(sc.user_dir).config()
    if cfg["enabled"] is not True:                                    # said here, before a process is started for nothing
        from .host import check
        check([], cfg)
    work = tempfile.mkdtemp(prefix="plugins-")
    cfg["marker"] = work
    e = _worker(sc, "plugins")
    ctx.on_cancel(e.stop)
    e.start()
    try:
        e.request("arm", cfg, timeout=120.0)
        return e.request("pipeline_solve", {**args, "use_cache": False}, timeout=timeout, on_progress=on_progress)
    except EngineError as exc:
        if ctx.cancelled:
            raise JobCancelled(ctx.job_id) from None
        raise _gone(exc, work) from None
    finally:
        e.stop()
        shutil.rmtree(work, ignore_errors=True)


__all__ = ["PluginError", "Pool", "config_of", "needed", "plugin_rows", "request"]
