"""Sidecar routes the T6 UI needs, besides projects and jobs (UI_SPEC 4, 8; QA-03; RPT-04).

units        UX-NF1 display through rocketstudio.units.format_* and SH-13 input through
             rocketstudio.units.parse: the UI never formats or parses numbers itself
prefs        UI preferences (theme, accent, zoom, density, units, layout per page): a JSON file in
             the per-user data folder, because the sidecar's origin (random port) changes every
             launch, so browser storage would forget them
diagnostics  QA-03: local crash log (JSON lines, never sent anywhere) and "copy diagnostic info"
export       RPT-04: plot images and tables saved to the user's Downloads folder (the webview has
             no download handler; the shell only allows navigation to the sidecar's origin)
jobs         the job kinds POST /v1/jobs accepts: demo.steps (gallery, UX-C12, tests) and
             project.solve (the T5 pipeline inside the thermo worker; T7: thermo.sweep in t7.py)
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import platform
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

THEMES = ("dark", "light", "hc-dark", "hc-light")
ACCENTS = ("blue", "teal", "violet", "orange", "green")
DENSITIES = ("comfortable", "compact")
UNIT_SYSTEMS = ("SI", "Imperial", "Custom")
ZOOM_MIN, ZOOM_MAX = 0.9, 1.5                       # UX-T7
DEFAULT_PREFS: dict[str, Any] = {
    "theme": "dark", "contrast_follow": True, "tour": {}, "accent": "blue", "zoom": 1.0, "density": "comfortable", "reduce_motion": False,
    "unit_system": "SI", "unit_overrides": {}, "sci_notation": True, "sidebar_collapsed": False,
    "layout": {}, "recent": [],
    # T25 (SET-01..SET-08; core/settings_file.py lists them): groups are dictionaries, an entry that is absent has its default
    "decimals": -1, "font_size": "normal", "shortcuts": {}, "plot_style": {}, "solver_defaults": {}, "atmosphere_default": None, "gpu": {}, "report_defaults": {},
    "launch_site": None,                            # T25: was missing here, so the default site (SET-04, T15) was lost at every restart
}
PREF_GROUPS = ("plot_style", "solver_defaults", "gpu", "report_defaults")
EXPORT_EXT = (".html", ".csv", ".tsv", ".png", ".svg", ".json", ".txt", ".pdf", ".eng", ".rse", ".dxf", ".kml", ".obj", ".stl", ".step", ".zip", ".rkt", ".cdx1", ".ork", ".vtk", ".ino")
CRASH_LOG_MAX = 1 << 20
MAX_ITEMS = 5000


def _launch_site_ok(v: Any) -> bool:
    """SET-04: the launch-site default {elevation_m, latitude_deg, longitude_deg, rail_length_m, inclination_deg, heading_deg}
    (only numbers, inside the environment module's ranges)."""
    if not isinstance(v, dict):
        return False
    from ..flight.environment import SITE_DEFAULT_KEYS, from_site_default
    if set(v) - set(SITE_DEFAULT_KEYS):
        return False
    if any(x is not None and (isinstance(x, bool) or not isinstance(x, (int, float))) for x in v.values()):
        return False
    try:
        from_site_default(v)
    except Exception:  # noqa: BLE001 - pydantic ValidationError: out of range
        return False
    return True


class RouteError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "",
                 status: int = 400):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


def _num(x: Any, field: str) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise RouteError("BAD_NUMBER", f"{field} must be a number", field=field)
    return float(x)


# ------------------------------------------------------------------------------ units

def units_table() -> dict[str, Any]:
    from .. import units
    from ..units.format import KIND_QUANTITY, SIG_FIGS, DEFAULT_SIG
    qs = {}
    for name, q in units.QUANTITIES.items():
        qs[name] = {"base": q.base, "si_unit": q.si_unit, "imperial_unit": q.imperial_unit,
                    "description": q.description,
                    "units": [{"symbol": u, "display": units.display_text(u)} for u in q.units]}
    kinds = {k: {"quantity": v, "sig": SIG_FIGS.get(k, DEFAULT_SIG)} for k, v in KIND_QUANTITY.items()}
    return {"systems": list(units.SYSTEMS), "quantities": qs, "kinds": kinds, "set_01": list(units.SET_01)}


def _decimals(it: dict) -> int | None:
    """SET-01 (T25): the decimals the user asked for, or None for the rule of the quantity."""
    d = it.get("decimals")
    return d if isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6 else None


def _format_one(it: dict, system: str, overrides: dict | None, sci: bool) -> dict[str, Any]:
    from .. import units
    from ..units.format import KIND_QUANTITY
    fmt = it.get("format", "quantity")
    if fmt == "number":
        sig = it.get("sig", units.DEFAULT_SIG)
        return {"text": units.format_number(_num(it.get("value"), "value"), int(sig), sci=bool(it.get("sci", sci)), decimals=_decimals(it))}
    if fmt == "duration":
        return {"text": units.format_duration(_num(it.get("value"), "value"), str(it.get("style", "burn")))}
    if fmt == "motor":
        return {"text": units.motor_label(_num(it.get("impulse"), "impulse"), _num(it.get("thrust"), "thrust"),
                                          str(it.get("system", system)))}
    if fmt != "quantity":
        raise RouteError("BAD_FORMAT", f"unknown format {fmt!r}", field="format")
    v = _num(it.get("value"), "value")
    kind = str(it.get("kind", ""))
    sys_ = str(it.get("system", system))
    if sys_ == "Custom":
        sys_ = "SI"
    ov = it.get("overrides", overrides)
    text = units.format_quantity(v, kind, sys_, it.get("unit"), it.get("sig"), bool(it.get("sci", sci)), ov, decimals=_decimals(it))
    quantity = KIND_QUANTITY.get(kind, kind)
    unit = it.get("unit") or units.display_unit(quantity, sys_, ov)
    return {"text": text, "unit": unit, "unit_text": units.display_text(unit), "quantity": quantity,
            "value_in_unit": units.from_si(v, unit, quantity)}


def units_format(body: dict) -> dict[str, Any]:
    items = body.get("items")
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise RouteError("BAD_ITEMS", f"items must be a list of at most {MAX_ITEMS} objects", field="items")
    system = str(body.get("system", "SI"))
    overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
    sci = bool(body.get("sci", True))
    out = []
    for it in items:
        try:
            if not isinstance(it, dict):
                raise RouteError("BAD_ITEM", "each item must be an object")
            out.append(_format_one(it, system, overrides, sci))
        except Exception as exc:  # noqa: BLE001 - one bad item must not fail the batch
            d = exc.as_dict() if hasattr(exc, "as_dict") else {"code": "FORMAT_FAILED", "message": str(exc)}
            out.append({"error": {k: str(d.get(k) or "") for k in ("code", "message", "why", "fix", "field")}})
    return {"items": out}


def units_parse(body: dict) -> dict[str, Any]:
    from .. import units
    text, quantity = body.get("text"), body.get("quantity")
    field = str(body.get("field") or "")
    if not isinstance(quantity, str):
        raise RouteError("BAD_QUANTITY", "quantity must be a quantity name", field="quantity")
    try:
        v = units.parse("" if text is None else str(text), quantity, body.get("unit") or None, field=field)
    except units.UnitError as exc:
        d = exc.as_dict()
        raise RouteError(d["code"], d["message"], d.get("why", ""), d.get("fix", ""), d.get("field") or field,
                         status=422) from None
    return {"value_si": v, "quantity": quantity, "unit_si": units.QUANTITIES[quantity].base}


# ------------------------------------------------------------------------------ prefs

class Prefs:
    def __init__(self, folder: Path | None):
        self.path = (Path(folder) / "ui_prefs.json") if folder else None
        self._lock = threading.Lock()
        self._data = json.loads(json.dumps(DEFAULT_PREFS))
        if self.path and self.path.is_file():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    self._data.update({k: v for k, v in saved.items() if k in DEFAULT_PREFS})
                    if isinstance(self._data.get("solver_defaults"), dict):                  # T28: settings of older versions that did nothing yet
                        from ..core.settings_file import of_today
                        self._data["solver_defaults"] = {k.partition(".")[2]: v for k, v in of_today({f"solver_defaults.{k}": v for k, v in self._data["solver_defaults"].items()}).items()}
            except (OSError, ValueError):
                pass

    def get(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._data))

    @staticmethod
    def validate(patch: dict) -> None:
        from ..help.guide import tour_ok
        checks: dict[str, Callable[[Any], bool]] = {
            "theme": lambda v: v in THEMES, "contrast_follow": lambda v: isinstance(v, bool), "accent": lambda v: v in ACCENTS,
            "density": lambda v: v in DENSITIES, "unit_system": lambda v: v in UNIT_SYSTEMS,
            "zoom": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and ZOOM_MIN - 1e-9 <= v <= ZOOM_MAX + 1e-9,
            "reduce_motion": lambda v: isinstance(v, bool), "sci_notation": lambda v: isinstance(v, bool),
            "sidebar_collapsed": lambda v: isinstance(v, bool),
            "unit_overrides": lambda v: isinstance(v, dict) and all(isinstance(x, str) for x in v.values()),
            "layout": lambda v: isinstance(v, dict), "recent": lambda v: isinstance(v, list) and len(v) <= 20,
            "tour": tour_ok,                                                          # SH-11 (T32)
            "launch_site": lambda v: v is None or _launch_site_ok(v),                 # SET-04 (T15)
        }
        from ..core import settings_file as S
        for k, v in patch.items():
            if k in PREF_GROUPS or k in ("decimals", "font_size", "atmosphere_default", "shortcuts"):      # T25
                if k in PREF_GROUPS and not isinstance(v, dict):
                    raise RouteError("BAD_PREF", f"{k} must be an object", field=k)
                try:
                    for key, x in ({f"{k}.{e}": y for e, y in v.items() if y is not None} if k in PREF_GROUPS else {k: v}).items():
                        S.check(key, x)
                except S.SettingsError as exc:
                    raise RouteError("BAD_PREF", exc.message, exc.why, exc.fix, exc.field) from None
                continue
            if k not in checks:
                raise RouteError("UNKNOWN_PREF", f"unknown preference {k!r}", field=k)
            if not checks[k](v):
                raise RouteError("BAD_PREF", f"bad value for {k}", field=k)
        ov = patch.get("unit_overrides") or {}
        if ov:
            from .. import units
            for q, u in ov.items():
                try:
                    units.display_unit(q, "SI", {q: u})
                except Exception as exc:  # noqa: BLE001
                    raise RouteError("BAD_PREF", f"{u!r} is not a unit of {q}", why=str(exc),
                                     field="unit_overrides") from None

    def update(self, patch: dict) -> dict[str, Any]:
        if not isinstance(patch, dict):
            raise RouteError("BAD_PREFS", "preferences must be an object")
        self.validate(patch)
        with self._lock:
            if "layout" in patch:
                lay = dict(self._data.get("layout") or {})
                lay.update(patch["layout"])
                patch = dict(patch, layout=lay)
            for g in PREF_GROUPS:                                                     # T25: one entry at a time; null takes it back to its default
                if g in patch:
                    patch = dict(patch, **{g: {k: v for k, v in {**(self._data.get(g) or {}), **patch[g]}.items() if v is not None}})
            self._data.update(patch)
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self._data, indent=1, sort_keys=True), encoding="utf-8")
                os.replace(tmp, self.path)
            return json.loads(json.dumps(self._data))


# ------------------------------------------------------------------------------ diagnostics

class CrashLog:
    """QA-03: crash records as JSON lines in the log folder; local only."""

    def __init__(self, log_dir: Path | None):
        self.path = (Path(log_dir) / "crash.log") if log_dir else None
        self._lock = threading.Lock()
        self._mem: list[dict] = []

    def add(self, rec: dict) -> dict:
        allowed = ("source", "message", "stack", "url", "kind", "time", "detail", "version")
        r = {k: str(rec.get(k, ""))[:8000] for k in allowed if rec.get(k) is not None}
        r.setdefault("source", "ui")
        r["logged_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with self._lock:
            self._mem.append(r)
            del self._mem[:-200]
            if self.path:
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    if self.path.is_file() and self.path.stat().st_size > CRASH_LOG_MAX:
                        os.replace(self.path, self.path.with_suffix(".log.1"))
                    with open(self.path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(r, ensure_ascii=False) + "\n")
                except OSError:
                    pass
        return r

    def recent(self, limit: int = 50) -> list[dict]:
        if self.path and self.path.is_file():
            try:
                lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
                out = []
                for ln in lines:
                    try:
                        out.append(json.loads(ln))
                    except ValueError:
                        continue
                return out
            except OSError:
                pass
        with self._lock:
            return list(self._mem[-limit:])


def install_python_hooks(crash: CrashLog) -> None:
    """Uncaught sidecar exceptions (any thread) go to the crash log as well as the normal log."""
    import traceback
    prev_sys, prev_thr = sys.excepthook, threading.excepthook

    def sys_hook(t, v, tb):
        crash.add({"source": "sidecar", "message": f"{t.__name__}: {v}",
                   "stack": "".join(traceback.format_exception(t, v, tb))})
        prev_sys(t, v, tb)

    def thr_hook(args):
        if args.exc_type is not SystemExit:
            crash.add({"source": f"sidecar thread {getattr(args.thread, 'name', '')}",
                       "message": f"{args.exc_type.__name__}: {args.exc_value}",
                       "stack": "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))})
        prev_thr(args)

    sys.excepthook, threading.excepthook = sys_hook, thr_hook


def diagnostics(sc: Any) -> dict[str, Any]:
    """Everything useful for a bug report, nothing secret (no token, no file contents)."""
    eng = sc.engines.status()
    for e in eng.values():
        if isinstance(e, dict):
            e.pop("pid", None)
    proj = None
    try:
        st = sc.session.status()
        proj = {"name": st["name"], "dirty": st["dirty"], "mode": st["mode"],
                "modules": {m: d["status"] for m, d in st["modules"].items()}}
    except Exception as exc:  # noqa: BLE001
        proj = {"error": str(exc)}
    app = {k: v for k, v in sc.app_info.items()}
    return {
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "app": app, "sidecar": {k: v for k, v in sc.sidecar_info().items() if k not in ("executable",)},
        "engines": eng, "platform": {"system": platform.system(), "release": platform.release(),
                                     "version": platform.version(), "machine": platform.machine(),
                                     "python": platform.python_version()},
        "paths": {"logs": str(sc.log_dir) if sc.log_dir else None,
                  "user_data": str(sc.user_dir) if sc.user_dir else None,
                  "crash_log": str(sc.crash.path) if sc.crash.path else None,
                  "exports": str(sc.export_dir),
                  "ui_dir": str(sc.ui_dir)},          # T18: the clean-install check proves the bundled UI is in use
        "crashes_recent": len(sc.crash.recent(200)), "prefs": sc.prefs.get(), "project": proj,
        "jobs": [{k: j[k] for k in ("kind", "state", "progress")} for j in sc.jobs.list()[-20:]],
        "network": ("offline by design: nothing leaves this computer unless Settings > Online data is on and you press a "
                    "Download button; then only that button's host is contacted (ADR-003, ADR-010)"),
    }


# ------------------------------------------------------------------------------ export

SAFE = re.compile(r"[^A-Za-z0-9 ._()-]+")


def default_export_dir(user_dir: Path | None) -> Path:
    env = os.environ.get("ROCKETSTUDIO_EXPORT_DIR")
    if env:
        return Path(env)
    dl = Path.home() / "Downloads"
    if dl.is_dir():
        return dl
    return (Path(user_dir) if user_dir else Path.home()) / "exports"


def export_save(folder: Path, body: dict) -> dict[str, Any]:
    name = Path(str(body.get("filename") or "")).name
    name = SAFE.sub("_", name).strip(" .")
    if not name:
        raise RouteError("BAD_FILENAME", "filename is empty", field="filename")
    stem, ext = os.path.splitext(name)
    if ext.lower() not in EXPORT_EXT:
        raise RouteError("BAD_EXTENSION", f"cannot export {ext or 'files without an extension'}",
                         fix="one of " + ", ".join(EXPORT_EXT), field="filename")
    if "text" in body:
        data = str(body["text"]).encode("utf-8")
    elif "base64" in body:
        try:
            data = base64.b64decode(str(body["base64"]), validate=True)
        except (binascii.Error, ValueError):
            raise RouteError("BAD_BASE64", "base64 data does not decode", field="base64") from None
    else:
        raise RouteError("NO_DATA", "give text or base64", field="text")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p, k = folder / name, 0
    while p.exists():
        k += 1
        p = folder / f"{stem} ({k}){ext}"
    tmp = p.with_name(p.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, p)
    return {"path": str(p), "bytes": len(data)}


def credibility_methods() -> dict[str, Any]:
    from ..core.appinfo import data_dir
    p = data_dir() / "credibility" / "methods.json"
    if not p.is_file():
        raise RouteError("NO_DATA", "credibility data missing", why=str(p), fix="reinstall the app", status=500)
    return json.loads(p.read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------ job kinds

def job_demo_steps(ctx, steps: int = 10, dt: float = 0.1) -> dict:
    """Gallery and test job (UX-C12): `steps` steps of `dt` seconds, cancellable at any time."""
    for i in range(steps):
        end = time.monotonic() + dt
        while True:
            ctx.check_cancelled()
            left = end - time.monotonic()
            if left <= 0:
                break
            time.sleep(min(0.01, left))
        ctx.check_cancelled()
        ctx.progress((i + 1) / steps, f"step {i + 1} of {steps}")
    return {"steps": steps}


def validate_demo(params: dict) -> dict:
    steps, dt = params.get("steps", 10), params.get("dt", 0.1)
    if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 1000:
        raise RouteError("BAD_PARAM", "steps must be an integer 1..1000", field="steps")
    if isinstance(dt, bool) or not isinstance(dt, (int, float)) or not 0 <= dt <= 2:
        raise RouteError("BAD_PARAM", "dt must be 0..2 s", field="dt")
    return {"steps": steps, "dt": float(dt)}


# T8: the solid motor runs in the thermo worker, beside NASA CEA (its combustion properties come
# through the PRP-06 chain there). Later tasks add theirs (flight -> "flight" in T15).
ENGINE_FOR_MODULE = {"thermo": "thermo", "solid": "thermo", "flight": "flight"}       # T15: RocketPy in the flight worker


def make_solve_job(sc: Any) -> Callable:
    def job_project_solve(ctx, module: str, use_cache: bool = True, force: bool = False) -> dict:
        """SH-06 through the sidecar: the T5 pipeline (same functions as the CLI) in the engine
        worker of the module, so a crashing engine costs one job, not the app (ADR-002 finding 6).
        Cancel is a hard stop: the worker is restarted."""
        from .engines import EngineError
        from ..core.jobs import JobCancelled
        if module == "mc":
            # T16: the Monte Carlo's runs fly on the warm worker pool from this process (api/t16.py), never one by one in a worker
            from . import t16
            return t16.run_job(sc, ctx)
        if module == "opt":
            from . import t30                                         # T30: in the optimiser's own engine process
            return t30.run_job(sc, ctx)
        engine = ENGINE_FOR_MODULE.get(module, "thermo")
        doc = sc.session.document(photos=False)                       # T23a: the logbook's photos are no part of a solve
        from ..plugins import process as plugin_process
        with_plugins = plugin_process.needed(sc.session.document_copy(), module)                      # T25 (FLT-16): in a process of its own, never here
        if engine in ("thermo", "flight") and not with_plugins:
            # T7, PRP-06: when the thermochemistry engine cannot start, the embedded tables and the
            # screening estimate answer in this process, and the result names its source. NASA CEA
            # itself only ever runs in the engine worker (ADR-002 finding 6). T8: the same for the
            # solid motor, whose combustion properties come through the same chain.
            try:
                state = str((sc.engines.status().get(engine) or {}).get("state"))
            except Exception:  # noqa: BLE001
                state = ""
            if state == "error":
                from .worker import pipeline_solve
                # T15: when the flight engine cannot start, RocketPy runs in this process (slower start, same numbers)
                ctx.progress(0.05, "thermochemistry engine not available: using embedded data" if engine == "thermo"
                             else "flight engine not available: flying in the sidecar")
                settings = {"thermo_sources": ["table", "screening"]} if engine == "thermo" else None
                res = pipeline_solve({"document": doc, "module": module, "use_cache": False, "force": True,
                                      "store": None, "settings": settings}, None, ctx)
                ctx.check_cancelled()
                outs = res.get("outcomes") or []
                sc.session.merge_solved(res["document"], [o["module"] for o in outs] or [module])
                ctx.progress(1.0, "results merged")
                return {"outcomes": outs, "states": res.get("states"), "fallback": True}
        ctx.progress(0.02, f"sending {module} to the {engine} engine")
        if not with_plugins:
            ctx.on_cancel(lambda: getattr(sc.engines, "interrupt", lambda n: None)(engine))

        def on_progress(msg: dict) -> None:
            try:
                ctx.progress(0.05 + 0.9 * float(msg.get("fraction", 0.0)), str(msg.get("message", "")))
            except Exception:  # noqa: BLE001
                pass

        args = {"document": doc, "module": module, "use_cache": bool(use_cache), "force": bool(force), "store": "default"}
        try:
            res = (plugin_process.request(sc, ctx, args, on_progress) if with_plugins
                   else sc.engines.request(engine, "pipeline_solve", args, timeout=1800.0, on_progress=on_progress))
        except EngineError:
            if ctx.cancelled:
                raise JobCancelled(ctx.job_id) from None
            raise
        ctx.check_cancelled()
        outs = res.get("outcomes") or []
        sc.session.merge_solved(res["document"], [o["module"] for o in outs] or [module])
        ctx.progress(1.0, "results merged")
        return {"outcomes": outs, "states": res.get("states")}

    def job(ctx, module: str, use_cache: bool = True, force: bool = False) -> dict:
        return solve_everything(sc, ctx, job_project_solve) if module == ALL else job_project_solve(ctx, module, use_cache, force)
    return job


ALL = "all"              # T25 (SH-07): "Solve everything that needs it"


class _Share:
    """The part of a job's progress that one of its solves fills."""

    def __init__(self, ctx: Any, k: int, n: int) -> None:
        self._ctx, self._k, self._n = ctx, k, n

    def progress(self, fraction: float, message: str = "") -> None:
        self._ctx.progress((self._k + max(0.0, min(1.0, fraction))) / self._n, message)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._ctx, name)


def solve_everything(sc: Any, ctx: Any, solve: Callable) -> dict:
    """Every module that has a solver and is unsolved or stale, in the order of the graph. A solve takes what it stands on with it, so a module is
    asked again when its turn comes; one that fails does not stop the others."""
    from ..core.modules import Registry
    reg = Registry.default()
    todo = [m for m in reg.topo_order(sc.session.document_copy()) if m in reg and reg.get(m).solver is not None and not reg.get(m).manual]
    needs = lambda m: ((sc.session.status()["modules"].get(m) or {}).get("status")) in ("unsolved", "stale")  # noqa: E731
    todo = [m for m in todo if needs(m)]
    out: list[dict] = []
    for k, m in enumerate(todo):
        ctx.check_cancelled()
        if needs(m):
            out += solve(_Share(ctx, k, len(todo)), m).get("outcomes") or []
    ctx.progress(1.0, "results merged")
    return {"outcomes": out, "states": {k: v["status"] for k, v in sc.session.status()["modules"].items()}}
