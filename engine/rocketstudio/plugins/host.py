"""FLT-16: loading the trusted plugins of a flight and calling their hooks.

`permit(config, on_timeout)` says that this process may run plugins (the plugins' own worker, api/worker.py, or the command line); without it
`flying()` refuses. The code is loaded only there, for a flight whose inputs name it: {"name", "sha256", "params"}. The bytes that run
are the bytes that were hashed, and the hash must equal both the user's trust and the project's.
"""

from __future__ import annotations

import contextlib
import math
import random
import re
import shutil
import tempfile
import time
import traceback
import types
from pathlib import Path
from typing import Any, Callable, Iterator

import numpy as np

from . import PluginError, _set_active, mark
from .api import HOOKS, LOG_LINES, RESULTS_MAX, Api, Flight, State
from .guard import GUARD, PluginBlocked, Watch
from .trust import check_params, inspect, read

WIND_HEIGHTS = tuple([50.0 * i for i in range(61)] + [3000.0 + 250.0 * i for i in range(1, 29)] + [10000.0 + 1000.0 * i for i in range(1, 21)])
FILES_MAX = 200

_PERMIT: dict[str, Any] | None = None


def permit(config: dict, on_timeout: Callable[[str, str, float], None]) -> None:
    """This process may run the user's trusted plugins (config: trust.Store.config())."""
    global _PERMIT
    _PERMIT = {**config, "on_timeout": on_timeout}


def permit_user() -> None:
    """A process of the command line's or a notebook's own: the plugins the user turned on and trusted in the app run here as well. One that
    hangs ends the process, with its name on the error stream. A user without a home folder has no plugins."""
    from ..core.appinfo import user_data_dir
    from .trust import Store
    if _PERMIT is None:
        try:
            folder = user_data_dir()
        except RuntimeError:                            # neither a home folder nor ROCKETSTUDIO_USER_DATA: a service's account, for one
            folder = None
        permit(Store(folder).config(), _end)


@contextlib.contextmanager
def as_user() -> Iterator[None]:
    """The same for as long as a command or a notebook's solve lasts; afterwards this process runs plugins only if it did before."""
    global _PERMIT
    before = _PERMIT
    permit_user()
    try:
        yield
    finally:
        _PERMIT = before


def _end(plugin: str, hook: str, limit_s: float) -> None:
    import os
    import sys

    from . import guard
    err = guard.timeout_error(plugin, hook, limit_s)
    print(f"error {err['code']}: {err['message']}", file=sys.stderr, flush=True)
    os._exit(guard.EXIT)


class Plugin:
    def __init__(self, name: str, sha: str, data: bytes, params: dict, output: Path):
        info = inspect(data)
        if info["problem"]:
            raise PluginError("PLUGIN_BROKEN", f"{name}: {info['problem']}", fix="correct the file and trust it again")
        unknown = set(params) - set(info["params"])
        if unknown:
            raise PluginError("PLUGIN_PARAMS", f"{name} has no parameter {sorted(unknown)[0]!r}", "", "choose the plugin again on the Flight page")
        self.name, self.sha, self.data, self.hooks = name, sha, data, list(info["hooks"])
        self.params = {**info["params"], **params}
        self.calls = {h: 0 for h in self.hooks}
        self.log: list[str] = []
        self.results: dict = {}
        self.output = output
        self.api = Api(self.params, output, self._log)
        self.module: types.ModuleType | None = None

    def _log(self, text: str) -> None:
        if len(self.log) < LOG_LINES:
            self.log.append(text)


class Host:
    """The plugins of one flight (and of its failure modes)."""

    def __init__(self, plugins: list[Plugin], watch: Watch):
        self.plugins, self.watch, self.warnings = plugins, watch, []

    # ------------------------------------------------------------------ calling
    def _run(self, p: Plugin, what: str, fn: Callable, *args: Any) -> Any:
        """One call of a plugin's code: guarded, timed, its error named."""
        GUARD.current, GUARD.output = p.name, str(p.output.resolve())
        self.watch.enter(p.name, what)
        before, GUARD.inside = len(GUARD.refused), True
        try:
            return fn(*args)
        except PluginBlocked as exc:
            raise PluginError("PLUGIN_BLOCKED", f"plugin {p.name}, {what}: {exc}", "a plugin has no network and writes only into its own folder", f"correct {p.name}") from None
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 - whatever a plugin raises (sys.exit too) is its error, never the app's
            if len(GUARD.refused) > before and isinstance(exc, OSError):       # a library put its own error around the refusal
                r = GUARD.refused[-1]
                raise PluginError("PLUGIN_BLOCKED", f"plugin {p.name}, {what}: a plugin may not {r['what']} ({r['detail'][:120]})",
                                  "a plugin has no network and writes only into its own folder", f"correct {p.name}") from None
            line = next((f.lineno for f in reversed(traceback.extract_tb(exc.__traceback__)) if f.filename == _file(p)), None)
            raise PluginError("PLUGIN_FAILED", f"plugin {p.name}, {what}: {type(exc).__name__}: {str(exc)[:300]}" + (f" (line {line})" if line else ""),
                              "the plugin's own code raised this", f"correct {p.name}") from None
        finally:
            GUARD.inside = False
            self.watch.leave()

    def load(self) -> None:
        for p in self.plugins:
            m = types.ModuleType("plugin_" + p.name[:-3].replace("-", "_"))
            m.__file__ = _file(p)
            code = compile(p.data, _file(p), "exec", dont_inherit=True)
            self._run(p, "loading", exec, code, m.__dict__)
            p.module = m

    def _call(self, p: Plugin, hook: str, *args: Any) -> Any:
        fn = getattr(p.module, hook, None)
        if not callable(fn):
            raise PluginError("PLUGIN_FAILED", f"plugin {p.name}: {hook} is not a function any more", "the file replaced it while loading", f"correct {p.name}")
        p.calls[hook] = p.calls.get(hook, 0) + 1
        return self._run(p, hook, fn, *args, p.api)

    def _number(self, p: Plugin, hook: str, v: Any, lo: float, hi: float, where: str) -> float:
        try:
            x = float(v)
        except (TypeError, ValueError):
            x = math.nan
        if not (math.isfinite(x) and lo <= x <= hi):
            raise PluginError("PLUGIN_VALUE", f"plugin {p.name}, {hook}: {str(v)[:60]} {where}", f"{hook} must return a number from {lo:g} to {hi:g}", f"correct {p.name}")
        return x

    def with_hook(self, hook: str) -> list[Plugin]:
        return [p for p in self.plugins if hook in p.hooks]

    # ------------------------------------------------------------------ the hooks
    def new_flight(self) -> None:
        for p in self.plugins:
            p.api.memory = {}

    def drag(self, tab: list, motor_on: bool) -> list:
        for p in self.with_hook("drag"):
            tab = [(float(m), self._number(p, "drag", self._call(p, "drag", float(m), float(c), motor_on), 1e-6, 100.0, f"at Mach {m:g}")) for m, c in tab]
        return tab

    def thrust(self, curve: list) -> list:
        for p in self.with_hook("thrust"):
            curve = [(float(t), self._number(p, "thrust", self._call(p, "thrust", float(t), float(f)), 0.0, 1e9, f"at t = {t:g} s")) for t, f in curve]
        return curve

    def wind(self, env_values: dict) -> dict:
        """The environment with the plugins' wind: read at its own heights and at WIND_HEIGHTS."""
        ps = self.with_hook("wind")
        if not ps:
            return env_values
        from ..flight import atmosphere as atm
        from ..flight import environment as envm
        prof, elev = envm.profile_of(env_values), float(env_values["site"]["elevation_m"])
        hs = sorted({float(x["height_agl_m"]) for x in env_values["wind"]["levels"]} | set(WIND_HEIGHTS))
        levels = []
        for h in hs:
            u, v = prof.wind(elev + h)
            for p in ps:
                r = self._call(p, "wind", h, float(u), float(v))
                if not isinstance(r, (tuple, list, np.ndarray)) or len(r) != 2:
                    raise PluginError("PLUGIN_VALUE", f"plugin {p.name}, wind: {str(r)[:60]} at {h:g} m", "wind must return (east, north) in m/s", f"correct {p.name}")
                u, v = (self._number(p, "wind", x, -400.0, 400.0, f"at {h:g} m") for x in r)
            s, d = atm.wind_from(u, v)
            levels.append({"height_agl_m": h, "speed_m_s": float(s), "from_deg": float(d)})
        return {**env_values, "wind": {**env_values["wind"], "levels": levels}}

    def air_brakes(self, state: State) -> float | None:
        """The wanted deployment, or None when no plugin has the hook."""
        ps = self.with_hook("air_brakes")
        if not ps:
            return None
        return self._number(ps[0], "air_brakes", self._call(ps[0], "air_brakes", state), -1e9, 1e9, f"at t = {state.t:.2f} s")

    def results(self, summary: dict, events: list, series: dict) -> None:
        for p in self.with_hook("results"):
            r = self._call(p, "results", Flight(summary, events, series))
            if r is None:
                continue
            if not isinstance(r, dict) or len(r) > RESULTS_MAX:
                raise PluginError("PLUGIN_VALUE", f"plugin {p.name}, results: not a dictionary of at most {RESULTS_MAX} entries", "", f"correct {p.name}")
            for k, v in r.items():
                unit = ""
                if isinstance(v, (tuple, list)) and len(v) == 2 and isinstance(v[1], str):
                    v, unit = v
                if not isinstance(v, str):
                    v = self._number(p, "results", v, -1e300, 1e300, f"for {str(k)[:40]!r}")
                p.results[str(k)[:60]] = {"value": v[:200] if isinstance(v, str) else v, "unit": unit[:20]}

    # ------------------------------------------------------------------ what the result says
    def report(self) -> list[dict]:
        out = []
        for p in self.plugins:
            files = sorted(f.relative_to(p.output).as_posix() for f in p.output.rglob("*") if f.is_file())[:FILES_MAX]
            row = {"name": p.name, "sha256": p.sha, "hooks": p.hooks, "params": p.params, "calls": dict(p.calls), "results": p.results, "log": list(p.log),
                   "refused": [{k: r[k] for k in ("what", "detail")} for r in GUARD.refused if r["plugin"] == p.name], "files": files}
            out.append({**row, "mark": mark(row)})
        return out


def _file(p: Plugin) -> str:
    return f"<plugin {p.name}>"


def _folder_of(root: Path, name: str) -> Path:
    """The plugin's output folder for this flight, a new one each time."""
    base = root / re.sub(r"[^A-Za-z0-9_\-]", "_", name[:-3])
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for k in range(1000):
        p = base / (stamp + (f"-{k}" if k else ""))
        try:
            p.mkdir(parents=True)
            return p
        except FileExistsError:
            continue
    raise PluginError("PLUGIN_OUTPUT", "no folder for the plugin's files", "a thousand flights in one second", "try again")


def check(rows: list, config: dict) -> list[tuple[Any, bytes]]:
    """The bytes of every plugin a flight names, or the reason it does not fly. Runs nothing."""
    if config.get("enabled") is not True:
        raise PluginError("PLUGINS_OFF", "this flight uses plugins, and plugins are switched off", "a plugin is somebody's program, so they are off until you allow them",
                          "Settings > Plugins, or take the plugins out of the flight")
    if not config.get("folder"):
        raise PluginError("NO_FOLDER", "there is no plugins folder")
    out, brakes = [], []
    for r in rows:
        name, want = r.name, r.sha256
        data, sha = read(config["folder"], name)
        ok = (config.get("trusted") or {}).get(name)
        if ok is None:
            raise PluginError("PLUGIN_NOT_TRUSTED", f"plugin {name} is not trusted on this computer", "a project names its plugins, but only you decide which may run here",
                              "read it in Settings > Plugins and trust it, or take it out of the flight")
        if ok != sha:
            raise PluginError("PLUGIN_CHANGED", f"plugin {name} has changed since you trusted it", "trust is given to exactly one text of a file",
                              "read it again in Settings > Plugins and trust it, if it is right")
        if want != sha:
            raise PluginError("PLUGIN_OTHER_VERSION", f"this project was made with another version of plugin {name}", f"it names {want[:12]}, the file here is {sha[:12]}",
                              "choose the plugin again on the Flight page")
        if "air_brakes" in inspect(data)["hooks"]:
            brakes.append(name)
        out.append((r, data))
    if len(brakes) > 1:
        raise PluginError("PLUGIN_TWO_LAWS", f"{' and '.join(brakes)} both move the air brakes", "only one law can", "take one of them out of the flight")
    return out


def ready(rows: list) -> list[tuple[Any, bytes]]:
    """What `check` says, in a process that may run plugins; any other process says that it does not."""
    if _PERMIT is None:
        raise PluginError("PLUGINS_NOT_HERE", "plugins fly in a process of their own", "this process does not run them", "run the flight from the Flight page or the command line")
    return check(rows, _PERMIT)


@contextlib.contextmanager
def flying_run(rows: list, seed: int):
    """One run of a Monte Carlo with plugins (ADR-037 decisions 15 to 17): loaded afresh, so nothing of an earlier run is left in them; Python's and NumPy's shared random numbers
    start from the run's seed; what the plugins write is thrown away with the run."""
    if not rows:
        yield None
        return
    ready(rows)
    work = tempfile.mkdtemp(prefix="run-", dir=_PERMIT.get("marker"))
    before = random.getstate(), np.random.get_state()
    random.seed(seed)
    np.random.seed(seed)
    try:
        with flying(rows, Path(work)) as host:
            yield host
    finally:
        random.setstate(before[0])
        np.random.set_state(before[1])
        shutil.rmtree(work, ignore_errors=True)


@contextlib.contextmanager
def flying(rows: list, output: Path | None = None):
    """The plugins of a flight, loaded and active while it is flown; None for a flight without any. `output`: where their files go instead of the user's folder."""
    if not rows:
        yield None
        return
    found = ready(rows)
    root = output or Path(_PERMIT["output"])
    root.mkdir(parents=True, exist_ok=True)
    plugins = []
    for r, data in found:
        try:
            params = check_params(dict(r.params or {}))
        except ValueError as exc:
            raise PluginError("PLUGIN_PARAMS", f"{r.name}: {exc}") from None
        plugins.append(Plugin(r.name, r.sha256, data, params, _folder_of(root, r.name)))
    watch = Watch(_PERMIT["limit_s"], Path(_PERMIT.get("marker") or root), _PERMIT["on_timeout"])
    host = Host(plugins, watch)
    GUARD.arm()
    GUARD.refused.clear()                                     # the last flight's, in a process that flies several
    _set_active(host)
    try:
        host.load()
        yield host
    finally:
        _set_active(None)
        watch.close()
