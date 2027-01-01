"""The project the UI has open (SH-03, SH-04 UI side, UX-X1, UX-X4, UX-S9).

The sidecar keeps one project in memory and calls the same T5 functions as the CLI: the project
file reader/writer (rocketstudio.io.project_file), the stale graph (rocketstudio.core.state) and
the module registry. The UI never computes solve states itself; it shows what status() returns.

Undo/redo (UX-X4): up to 100 snapshots of every module's inputs and the project settings. Solver
results are not part of a snapshot, so undoing an edit makes the old result current (Solved)
again, exactly as the stale graph defines it. Solver runs are not undoable (UI_SPEC UX-X4).

Imports pydantic lazily (A2: the HTTP process answers before the engine packages are loaded).
"""

from __future__ import annotations

import copy
import hashlib
import json
import threading
from pathlib import Path
from typing import Any

UNDO_STEPS = 100
MODES = ("full", "simple")
# The UI gallery's demo project (UI_SPEC 11.6, UI side): the T5 stale-test pipeline with
# placeholder results computed from the real input hashes, so it starts fully Solved.
DEMO_INPUTS: dict[str, dict] = {
    "solid": {"throat_diameter_m": 0.0125, "grain": {"segments": 4, "core_m": 0.02}},
    "design": {"length_m": 1.8, "components": [{"type": "nose", "shape": "ogive"}, {"type": "body"}]},
    "aero": {},
    "recovery": {"main_deploy_m": 150.0},
    "flight": {"motor": {"source": "solid"}, "rail_m": 3.0},
    "mc": {"runs": 500, "seed": 42},
    "structures": {"factor_of_safety": 2.0},
}
DEMO_NOTE = "UI gallery demo: placeholder result; no solver ran"


def default_dir() -> str:
    """Where Save As suggests a file: Documents if it exists, else the home folder."""
    home = Path.home()
    docs = home / "Documents"
    return str(docs if docs.is_dir() else home)


class SessionError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "",
                 status: int = 400):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


def _set_path(d: dict, dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    if not dotted or any(not p for p in parts):
        raise SessionError("BAD_PATH", f"bad input path {dotted!r}", fix="use names like 'grain.core_m'",
                           field="set")
    cur = d
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[p] = nxt
        cur = nxt
    if value is None:
        cur.pop(parts[-1], None)
    else:
        cur[parts[-1]] = value


class ProjectSession:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.project = None
        self.path: str | None = None
        self.dirty = False
        self.revision = 0
        self._undo: list[str] = []
        self._redo: list[str] = []
        self._photos: dict[str, str] = {}                # T23a: the logbook's photos of the undo steps, by their hash
        self._results_at: dict[str, dict] = {}           # T31: the results that belong to an undo step, for steps that brought results with them (put_design)
        self._coalesce: tuple[str, int] | None = None   # (key, revision) of the last coalescing edit (T13 drags)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _reg():
        from ..core.modules import Registry
        return Registry.default()

    def _ensure(self):
        if self.project is None:
            from ..core.schema import new_project
            self.project = new_project("Untitled")
        return self.project

    def _snapshot(self) -> str:
        # Key order kept (no sort_keys): the project file writes inputs in their stored order, so an undo must
        # restore that order for save -> undo -> save to be byte-identical (PLAN 8.12; T13 R1).
        p = self._ensure()
        return json.dumps({"modules": {m: d.inputs for m, d in p.modules.items()},
                           "settings": self._photos_out(p.settings.model_dump(mode="json"))})

    def _photos_out(self, settings: dict) -> dict:
        """T23a: the logbook's photos go into the undo steps by name only, once each: a hundred steps must not hold a hundred copies."""
        for f in (settings.get("logbook") or {}).get("flights") or []:
            for q in f.get("photos") or []:
                k = hashlib.sha256(q["base64"].encode("ascii", "replace")).hexdigest()
                self._photos[k] = q["base64"]
                q["base64"] = k
        return settings

    def _photos_in(self, settings: dict) -> dict:
        for f in (settings.get("logbook") or {}).get("flights") or []:
            for q in f.get("photos") or []:
                q["base64"] = self._photos[q["base64"]]
        return settings

    def _restore(self, snap: str) -> None:
        from ..core.schema import ModuleData, ProjectSettings
        d = json.loads(snap)
        p = self._ensure()
        order = sorted(d["modules"], key=self._reg().sort_key)
        p.modules = {m: ModuleData(inputs=d["modules"][m]) for m in order}
        runs = (p.settings.simulations or {}).get("runs")
        p.settings = ProjectSettings.model_validate(self._photos_in(d["settings"]))
        if runs and p.settings.simulations is not None:        # T23: what a row gave is a result, not an edit: undo leaves it, as it does results
            p.settings.simulations["runs"] = {k: v for k, v in runs.items() if any(r["id"] == k for r in p.settings.simulations.get("rows") or [])}

    def _changed(self) -> None:
        self.dirty = True
        self.revision += 1

    def _push_undo(self, coalesce: str | None = None) -> None:
        """One undo step, unless this edit continues the previous edit's coalesce key with nothing in between
        (a drag sends many edits with one key and is undone in one step; UX-X4, ADR-013 decision 1)."""
        if coalesce and self._coalesce == (coalesce, self.revision):
            self._redo.clear()
            return
        self._undo.append(self._snapshot())
        del self._undo[:-UNDO_STEPS]
        self._redo.clear()

    def _replace(self, project, path: str | None) -> None:
        self.project, self.path, self.dirty = project, path, False
        self.opened = getattr(self, "opened", 0) + 1           # T28: tells one open project from the next
        self._undo.clear()
        self._redo.clear()
        self._photos.clear()
        self._results_at.clear()
        self._coalesce = None
        self.revision += 1

    # ------------------------------------------------------------------ queries
    def status(self) -> dict[str, Any]:
        from ..core import state
        with self._lock:
            p = self._ensure()
            reg = self._reg()
            sts = state.statuses(p, reg)
            mods = {}
            for m, s in sts.items():
                spec = reg.get(m) if m in reg else None
                mods[m] = {"status": s, "why": state.explain(p, m, reg) if s == "stale" else [],
                           "title": spec.title if spec else m,
                           "has_solver": bool(spec and spec.solver is not None)}
            for m, marks in self._plugin_marks(p, reg).items():
                mods[m]["marks"] = marks
            return {"name": p.project.name, "path": self.path, "dirty": self.dirty, "mode": p.settings.mode,
                    "modules": mods, "undo": len(self._undo), "redo": len(self._redo),
                    "revision": self.revision, "default_dir": default_dir()}

    @staticmethod
    def _plugin_marks(p: Any, reg: Any) -> dict[str, list[str]]:
        """T25 (FLT-16): "modified by plugin ..." for the modules whose results came from a flight with plugins, or stand on one. Only present
        when there is one."""
        from ..plugins import marks_of
        own = {m: x for m, r in p.results.items() if (x := marks_of(r.values))}
        out = dict(own)
        if own:
            for m, r in p.results.items():
                if m not in own and r.status == "solved" and m in reg:
                    got = [x for u in reg.deps_of(p, m) for x in own.get(u, [])]
                    if got:
                        out[m] = list(dict.fromkeys(got))
        return out

    def module(self, mid: str) -> dict[str, Any]:
        from ..core import state
        with self._lock:
            p = self._ensure()
            reg = self._reg()
            if mid not in reg:
                raise SessionError("UNKNOWN_MODULE", f"unknown module '{mid}'", field="module", status=404)
            res = p.results.get(mid)
            return {"module": mid, "inputs": copy.deepcopy(p.modules[mid].inputs) if mid in p.modules else None,
                    "result": res.model_dump(mode="json") if res is not None else None,
                    "status": state.status(p, mid, reg), "why": state.explain(p, mid, reg)}

    def document(self, photos: bool = True) -> str:
        """The project file's text. `photos` False leaves the logbook out (T23a): what a solve in an engine does not need to read."""
        from ..io import project_file
        with self._lock:
            p = self._ensure()
            if not photos and p.settings.logbook is not None:
                p = p.model_copy(update={"settings": p.settings.model_copy(update={"logbook": None})})
            if not photos and "cfd" in p.results:                  # T28: nor the flow field itself, a megabyte that no solve reads
                r = p.results["cfd"]
                p = p.model_copy(update={"results": {**p.results, "cfd": r.model_copy(update={"values": {k: v for k, v in r.values.items() if k not in ("field", "eddy")}})}})
            return project_file.dumps(p)

    # ------------------------------------------------------------------ files
    def new(self, name: str = "Untitled") -> dict:
        from ..core.schema import new_project
        with self._lock:
            self._replace(new_project(str(name or "Untitled")[:200]), None)
            return self.status()

    def start_with(self, modules: dict, reports: dict | None) -> dict:
        """T25 (SET-03, SET-04, SET-08): the user's defaults as ordinary inputs of the project just made; no undo step and nothing unsaved."""
        from ..core.schema import ModuleData
        reg = self._reg()
        with self._lock:
            p = self._ensure()
            p.modules = {m: ModuleData(inputs=copy.deepcopy(modules[m])) for m in sorted(modules, key=reg.sort_key)}
            if reports:
                p.settings = p.settings.model_copy(update={"fly_day": {"reports": copy.deepcopy(reports)}})
            self.revision += 1
            return self.status()

    def open_text(self, text: str, filename: str = "") -> dict:
        from ..io import project_file
        try:
            proj = project_file.loads(text)
        except project_file.ProjectFileError as exc:
            d = exc.as_dict()
            raise SessionError(d["code"], d["message"], d["why"], d["fix"], d["field"], status=422) from None
        with self._lock:
            self._replace(proj, None)
            return self.status()

    def open_path(self, path: str) -> dict:
        p = Path(path)
        if not p.is_file():
            raise SessionError("NOT_FOUND", f"no project file at {path}", fix="check the path", field="path",
                               status=404)
        try:
            text = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise SessionError("READ_FAILED", f"cannot read {path}", why=str(exc), field="path", status=422) from None
        self.open_text(text, p.name)
        with self._lock:
            self.path = str(p)
            return self.status()

    def save(self, path: str | None = None) -> dict:
        from ..io import project_file
        with self._lock:
            target = path or self.path
            if not target:
                raise SessionError("NO_PATH", "this project has not been saved yet", fix="use Save As",
                                   field="path", status=409)
            try:
                out = project_file.save(self._ensure(), target)
            except OSError as exc:
                raise SessionError("WRITE_FAILED", f"cannot write {target}", why=str(exc), field="path",
                                   status=422) from None
            self.path, self.dirty = str(out), False
            st = self.status()
            st["bytes"] = Path(out).stat().st_size
            return st

    def demo(self) -> dict:
        from ..core import state
        from ..core.appinfo import app_ref, utc_now
        from ..core.schema import AppRef, CacheInfo, ModuleData, Provenance, ResultRecord, new_project
        reg = self._reg()
        p = new_project("UI gallery demo", description=DEMO_NOTE)
        for m in sorted(DEMO_INPUTS, key=reg.sort_key):
            p.modules[m] = ModuleData(inputs=copy.deepcopy(DEMO_INPUTS[m]))
        now = utc_now()
        memo: dict = {}
        for m in reg.topo_order(p):
            p.results[m] = ResultRecord(
                status="solved", input_hash=state.effective_hash(p, m, reg, memo),
                own_input_hash=state.own_hash(p, m, reg), upstream=state.upstream_hashes(p, m, reg, memo),
                values={}, warnings=[DEMO_NOTE],
                provenance=Provenance(app=AppRef(**app_ref()), engines={}, started_utc=now, finished_utc=now,
                                      duration_s=0.0, cache=CacheInfo(hit=False, key="demo")))
        p.results = {m: p.results[m] for m in sorted(p.results, key=reg.sort_key)}
        with self._lock:
            self._replace(p, None)
            return self.status()

    # ------------------------------------------------------------------ edits
    def set_inputs(self, module: str, set_: dict | None = None, inputs: dict | None = None, coalesce: str | None = None) -> dict:
        from ..core.schema import ModuleData
        reg = self._reg()
        if not isinstance(module, str) or module not in reg:
            raise SessionError("UNKNOWN_MODULE", f"unknown module '{module}'", fix="one of: " + ", ".join(reg.order),
                               field="module", status=404)
        if (set_ is None) == (inputs is None):
            raise SessionError("BAD_EDIT", "give either 'set' {path: value} or 'inputs' {...}", field="set")
        if set_ is not None and not isinstance(set_, dict):
            raise SessionError("BAD_EDIT", "'set' must be an object of path: value", field="set")
        if inputs is not None and not isinstance(inputs, dict):
            raise SessionError("BAD_EDIT", "'inputs' must be an object", field="inputs")
        with self._lock:
            p = self._ensure()
            new = copy.deepcopy(p.modules[module].inputs) if module in p.modules else {}
            if inputs is not None:
                new = copy.deepcopy(inputs)
            else:
                for k, v in set_.items():
                    _set_path(new, k, v)
            self._push_undo(coalesce)
            mods = dict(p.modules)
            mods[module] = ModuleData(inputs=new)
            p.modules = {m: mods[m] for m in sorted(mods, key=reg.sort_key)}
            self._changed()
            self._coalesce = (coalesce, self.revision) if coalesce else None
            return self.status()

    def adopt(self, module: str, values: dict) -> None:
        """T28: fields of a module's inputs that another module's result gives (the gas of the engine): no undo step of their own, because the user entered nothing."""
        from ..core.schema import ModuleData
        with self._lock:
            p = self._ensure()
            if module not in p.modules:
                return
            mods = dict(p.modules)
            mods[module] = ModuleData(inputs={**copy.deepcopy(mods[module].inputs), **values})
            p.modules = mods
            self._changed()

    def set_many(self, changes: dict, coalesce: str | None = None) -> dict:
        """Several modules' inputs replaced as ONE undo step (T13: an .ork import writes the rocket and its motor
        configurations together; UX-X4). `changes` = {module id: inputs dict}."""
        from ..core.schema import ModuleData
        reg = self._reg()
        if not isinstance(changes, dict) or not changes:
            raise SessionError("BAD_EDIT", "give {module: inputs}", field="changes")
        for m, v in changes.items():
            if m not in reg:
                raise SessionError("UNKNOWN_MODULE", f"unknown module '{m}'", field="module", status=404)
            if not isinstance(v, dict):
                raise SessionError("BAD_EDIT", f"inputs of '{m}' must be an object", field="inputs")
        with self._lock:
            p = self._ensure()
            self._push_undo(coalesce)
            mods = dict(p.modules)
            for m, v in changes.items():
                mods[m] = ModuleData(inputs=copy.deepcopy(v))
            p.modules = {m: mods[m] for m in sorted(mods, key=reg.sort_key)}
            self._changed()
            self._coalesce = (coalesce, self.revision) if coalesce else None
            return self.status()

    def put_design(self, design: dict, results: dict | None = None, expect: int | None = None) -> bool:
        """T31 (EXP-02): a design from the history (rocketstudio.core.snapshot) in the place of the open one, as ONE undo step. `results` ({module: ResultRecord}) come with it, and the undo of
        this step brings the results of before back too. Everything that is no part of a design stays as it is. False (and no step) when the open project has this design already."""
        from ..core import snapshot
        from ..core.schema import ModuleData
        reg = self._reg()
        with self._lock:
            p = self._ensure()
            if expect is not None and self.revision != expect:
                raise SessionError("CHANGED", "the project changed while the design was fetched", "", "restore it again", "design", status=409)
            same = snapshot.text(snapshot.take(p, reg)) == snapshot.text(design)
            if not same:
                self._push_undo()
                self._results_at[self._undo[-1]] = p.results
                p.modules = {m: ModuleData(inputs=copy.deepcopy(design["modules"][m])) for m in sorted(design["modules"], key=reg.sort_key)}
                for k in snapshot.SETTINGS:
                    setattr(p.settings, k, copy.deepcopy(design["settings"][k]))
            if results is not None:
                p.results = {m: results[m] for m in sorted(results, key=reg.sort_key) if m in p.modules}
            self._changed()
            return not same

    def inputs_of(self, module: str):
        """A copy of one module's stored inputs (None when the project has none)."""
        with self._lock:
            p = self._ensure()
            return copy.deepcopy(p.modules[module].inputs) if module in p.modules else None

    def peek(self, module: str, fn):
        """T15: fn(values, result_status, status, why) under the lock, without copying the whole result (the flight result's
        series are large; fn copies only what it returns)."""
        from ..core import state
        with self._lock:
            p = self._ensure()
            reg = self._reg()
            res = p.results.get(module)
            st = state.status(p, module, reg) if module in reg else "absent"
            why = state.explain(p, module, reg) if st == "stale" else []
            return fn(res.values if res is not None else None, res.status if res is not None else None, st, why,
                      (res.error.model_dump(mode="json") if getattr(res, "error", None) is not None and hasattr(res.error, "model_dump")
                       else getattr(res, "error", None)) if res is not None else None)

    def result_values(self, module: str):
        with self._lock:
            p = self._ensure()
            r = p.results.get(module)
            return copy.deepcopy(r.values) if r is not None else None

    def set_settings(self, mode: str) -> dict:
        if mode not in MODES:
            raise SessionError("BAD_MODE", f"mode must be one of {', '.join(MODES)}", field="mode")
        with self._lock:
            p = self._ensure()
            if p.settings.mode != mode:
                self._push_undo()
                p.settings = p.settings.model_copy(update={"mode": mode})
                self._changed()
                self._coalesce = None
            return self.status()

    def safety_stored(self) -> dict | None:
        """SET-09 (T14): the safety-check limits the project changed from PLAN 8.8 (None: all defaults)."""
        with self._lock:
            return copy.deepcopy(self._ensure().settings.safety)

    def set_safety(self, patch: dict | None = None, reset: bool = False) -> dict | None:
        """SET-09 (T14): change the project's safety-check limits (one undo step). Values equal to their default are not
        stored, and `reset` (Settings > Safety checks > Reset section) removes them all, so the file goes back to having
        no settings.safety. Limits are not module inputs: changing one stales no result; the verdicts follow at once."""
        from ..recovery import limits
        with self._lock:
            p = self._ensure()
            try:
                new = None if reset else limits.merge(p.settings.safety, patch)
            except limits.LimitError as exc:
                d = exc.as_dict()
                raise SessionError(d["code"], d["message"], d["why"], d["fix"], d["field"], status=422) from None
            if new != p.settings.safety:
                self._push_undo()
                p.settings = p.settings.model_copy(update={"safety": new})
                self._changed()
                self._coalesce = None
            return copy.deepcopy(new)

    # ------------------------------------------------------------------ T17 fly day
    FLY_DAY_KEYS = ("card", "cert", "reports", "irec", "fmea", "packs", "arc", "charges", "igniter")           # irec to packs: T25; arc, charges: T24a; igniter: T32a

    def fly_day(self) -> dict:
        """T17: the project's fly-day settings ({card, cert, reports}); {} when none are set."""
        with self._lock:
            return copy.deepcopy(self._ensure().settings.fly_day or {})

    def set_fly_day(self, part: str, value: dict | None) -> dict:
        """T17: replace one part of the fly-day settings (one undo step). Empty parts are dropped and an empty whole is not
        written (byte identity of files that never set them). Not module inputs: nothing becomes stale."""
        if part not in self.FLY_DAY_KEYS:
            raise SessionError("BAD_PART", f"part must be one of {', '.join(self.FLY_DAY_KEYS)}", field="part")
        if value is not None and not isinstance(value, dict):
            raise SessionError("BAD_VALUE", f"{part} must be an object", field=part)
        with self._lock:
            p = self._ensure()
            cur = copy.deepcopy(p.settings.fly_day or {})
            if value:
                cur[part] = copy.deepcopy(value)
            else:
                cur.pop(part, None)
            new = cur or None
            if new != p.settings.fly_day:
                self._push_undo()
                p.settings = p.settings.model_copy(update={"fly_day": new})
                self._changed()
                self._coalesce = None
            return copy.deepcopy(new or {})

    # ------------------------------------------------------------------ T24 budgets, costs, checklist, log
    def build(self) -> dict:
        """T24 (DES-14..16): what the Designer's Budgets and Parts & build pages keep; {} when nothing was entered."""
        with self._lock:
            return copy.deepcopy(self._ensure().settings.build or {})

    def set_build(self, new: dict | None, coalesce: str | None = None) -> dict:
        """T24: replace it (one undo step; edits with one coalesce key are one). Not module inputs: nothing becomes stale. The caller checks it
        (rocketstudio.design.build.merged)."""
        with self._lock:
            p = self._ensure()
            new = copy.deepcopy(new) or None
            if new != p.settings.build:
                self._push_undo(coalesce)
                p.settings = p.settings.model_copy(update={"build": new})
                self._changed()
                self._coalesce = (coalesce, self.revision) if coalesce else None
            return copy.deepcopy(new or {})

    # ------------------------------------------------------------------ T23a logbook, go/no-go
    def logbook(self) -> dict:
        """T23a (FLT-23): {flights, calibrations} (a copy; empty lists when the project has none)."""
        from ..flight import logbook
        with self._lock:
            return logbook.of(self._ensure().settings)

    def set_logbook(self, book: dict, coalesce: str | None = None) -> None:
        """T23a: replace it (one undo step). Not module inputs: nothing becomes stale. The caller checks it (rocketstudio.flight.logbook)."""
        from ..flight import logbook
        self._set_block("logbook", logbook.stored(book), coalesce)

    def field_day(self) -> dict | None:
        """T23a (FLT-24): what the go/no-go page is set to; None when untouched."""
        with self._lock:
            return copy.deepcopy(self._ensure().settings.field_day)

    def set_field_day(self, new: dict | None, coalesce: str | None = None) -> None:
        self._set_block("field_day", new, coalesce)

    def set_bench(self, new: dict | None, coalesce: str | None = None) -> None:
        """T30a (FLT-25): the bench's settings and kept tests; one undo step. The caller checks them (rocketstudio.bench.settings)."""
        self._set_block("bench", new, coalesce)

    def _set_block(self, name: str, new: dict | None, coalesce: str | None) -> None:
        with self._lock:
            p = self._ensure()
            if new != getattr(p.settings, name):
                self._push_undo(coalesce)
                p.settings = p.settings.model_copy(update={name: copy.deepcopy(new)})
                self._changed()
                self._coalesce = (coalesce, self.revision) if coalesce else None

    # ------------------------------------------------------------------ T23 simulation table
    def simulations(self) -> dict:
        """T23 (FLT-14): {rows, runs, logs}; {} when the project has none."""
        with self._lock:
            return copy.deepcopy(self._ensure().settings.simulations or {})

    def set_simulations(self, rows: list | None = None, logs: list | None = None) -> dict:
        """T23: replace the table's rows or the imported logs (one undo step). What a removed row gave goes with it."""
        with self._lock:
            p = self._ensure()
            old = copy.deepcopy(p.settings.simulations or {})
            cur = {"rows": old.get("rows") or [], "runs": old.get("runs") or {}, "logs": old.get("logs") or []}
            if rows is not None:
                cur["rows"] = copy.deepcopy(rows)
                cur["runs"] = {k: v for k, v in cur["runs"].items() if any(r["id"] == k for r in rows)}
            if logs is not None:
                cur["logs"] = copy.deepcopy(logs)
            new = {k: v for k, v in cur.items() if v} or None
            if new != p.settings.simulations:
                self._push_undo()
                p.settings = p.settings.model_copy(update={"simulations": new})
                self._changed()
                self._coalesce = None
            return copy.deepcopy(new or {})

    def put_simulation_run(self, row_id: str, run: dict) -> bool:
        """T23: store what a row gave (no undo step, as a module's result). False when the row was removed meanwhile."""
        with self._lock:
            p = self._ensure()
            cur = copy.deepcopy(p.settings.simulations or {})
            if not any(r["id"] == row_id for r in cur.get("rows") or []):
                return False
            cur["runs"] = {**(cur.get("runs") or {}), row_id: copy.deepcopy(run)}
            p.settings = p.settings.model_copy(update={"simulations": cur})
            self._changed()
            return True

    def provenance(self, module: str) -> dict | None:
        """T17: when, with which app and engines a module's stored result was solved (reports' provenance section)."""
        with self._lock:
            r = self._ensure().results.get(module)
            return r.provenance.model_dump(mode="json") if r is not None else None

    def undo_document(self, n: int) -> dict:
        """T17 (UX-DF1): the inputs and settings of undo checkpoint n (1 = the newest), as a project document without
        results (results of earlier versions are not kept)."""
        with self._lock:
            if not 1 <= n <= len(self._undo):
                raise SessionError("NO_CHECKPOINT", f"there are {len(self._undo)} undo checkpoints", field="undo")
            d = json.loads(self._undo[-n])
            p = self._ensure()
            return {"schema_version": p.schema_version, "project": p.project.model_dump(mode="json"), "settings": self._photos_in(d["settings"]),
                    "modules": {m: {"inputs": v} for m, v in d["modules"].items()}, "results": {}}

    def document_copy(self):
        """T17: a deep copy of the open project (the design diff compares it with another version)."""
        with self._lock:
            return self._ensure().model_copy(deep=True)

    def _step(self, to: str, came_from: str) -> None:
        """Goes to an undo step. T31: one that brought results with it (put_design) takes them back, and a redo brings them again."""
        p = self._ensure()
        now, then = p.results, self._results_at.get(to)
        self._restore(to)
        if then is not None:
            self._results_at[came_from] = now
            p.results = then
        self._changed()
        for k in set(self._results_at) - set(self._undo) - set(self._redo):
            del self._results_at[k]

    def undo(self) -> dict:
        with self._lock:
            if self._undo:
                self._redo.append(self._snapshot())
                self._step(self._undo.pop(), self._redo[-1])
            return self.status()

    def redo(self) -> dict:
        with self._lock:
            if self._redo:
                self._undo.append(self._snapshot())
                self._step(self._redo.pop(), self._undo[-1])
            return self.status()

    # ------------------------------------------------------------------ solve
    def check_solvable(self, module: str) -> None:
        reg = self._reg()
        if not isinstance(module, str) or module not in reg:
            raise SessionError("UNKNOWN_MODULE", f"unknown module '{module}'", field="module", status=404)
        spec = reg.get(module)
        if spec.solver is None:
            raise SessionError("NO_SOLVER", f"{spec.title} has no solver yet (built in {spec.task})",
                               field="module", status=409)
        with self._lock:
            if module not in self._ensure().modules:
                raise SessionError("NO_INPUTS", f"the project has no inputs for '{module}'", field="module",
                                   status=409)

    def merge_solved(self, document: str, modules: list[str]) -> None:
        """Take the results a solve produced. A result computed from inputs that changed while it
        ran is kept too: the stale graph shows it as Stale (UX-P3), never as fresh."""
        from ..io import project_file
        solved = project_file.loads(document)
        reg = self._reg()
        with self._lock:
            p = self._ensure()
            res = dict(p.results)
            for m in modules:
                if m in solved.results:
                    res[m] = solved.results[m]
            p.results = {m: res[m] for m in sorted(res, key=reg.sort_key)}
            self.dirty = True
            self.revision += 1
