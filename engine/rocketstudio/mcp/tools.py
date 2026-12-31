"""What an agent can do (API-04; T25, ADR-025 decision 7).

An agent works on its own copies of projects, never on the one open in the window. Opening, reading and computing need no question. Four tools
reach further: changing the inputs of a copy, saving a project file, saving a report, showing the copy in the window. Each of these asks the
user in the app's window, every time, and says exactly what would happen; "no", no answer in time and a closed window all mean no. An answer
passes `filter.clean` before it leaves (PRP-07).
"""

from __future__ import annotations

import json
import re
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

from .. import batch
from . import filter as F

WAIT_S = 120.0
MAX_PROJECTS = 4
MAX_NUMBERS = 4000              # what one answer may hold: an agent asks for a part, not for everything
MAX_CASES = 200
READ, WRITE = {"readOnlyHint": True, "openWorldHint": False}, {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
STR, INT = {"type": "string"}, {"type": "integer"}
PROJECT = {"type": "string", "description": "Which copy: the word open_project gave. Left out: the one opened last."}


class ToolError(Exception):
    """An answer that says what was wrong (isError); the agent can read it and try again."""


def _schema(props: dict | None = None, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": props or {}, **({"required": list(required)} if required else {}), "additionalProperties": False}


TOOLS: dict[str, dict] = {
    "list_projects": {"title": "List projects", "annotations": READ, "inputSchema": _schema(),
                      "description": "The project open in the app, the example projects, and the copies opened so far."},
    "open_project": {"title": "Open a copy of a project", "annotations": READ,
                     "description": "Open a copy to work on: of the project open in the app (source \"current\") or of an example (source \"example\", with its id). The original does not change.",
                     "inputSchema": _schema({"source": {"type": "string", "enum": ["current", "example"]}, "id": {"type": "string", "description": "the example's id"}}, ("source",))},
    "project_state": {"title": "State of the project", "annotations": READ, "inputSchema": _schema({"project": PROJECT}),
                      "description": "Every module of the project and whether its result is solved, stale (its inputs changed), unsolved or failed, with the warnings."},
    "get_inputs": {"title": "Read inputs", "annotations": READ, "description": "Inputs with their paths, values and units (SI). Name a module, or a word to look for.",
                   "inputSchema": _schema({"project": PROJECT, "module": STR, "contains": {"type": "string", "description": "only paths with this word in them"}})},
    "solve": {"title": "Solve", "annotations": READ, "description": "Solve one module with what it stands on, or \"all\". The result stays in the copy.",
              "inputSchema": _schema({"project": PROJECT, "module": {"type": "string", "description": "for example solid, aero, flight, recovery, structures, or all"}}, ("module",))},
    "fly": {"title": "Fly the rocket", "annotations": READ, "description": "Solve the flight and give its summary, its events and the safety checks. Values are in SI units, as the names say.",
            "inputSchema": _schema({"project": PROJECT})},
    "get_results": {"title": "Read results", "annotations": READ, "description": "The solved values of a module, or of one part of it by its path (for example module flight, path summary). Long lists are left out: get_curves gives them.",
                    "inputSchema": _schema({"project": PROJECT, "module": STR, "path": STR}, ("module",))},
    "get_curves": {"title": "Read curves", "annotations": READ, "description": "Curves of a module: flight, solid, hybrid, liquid, nozzle, aero, environment, recovery or structures. At most 500 points of each column, evenly picked.",
                   "inputSchema": _schema({"project": PROJECT, "module": STR, "which": {"type": "string", "description": "a set of curves, when the module has several"}, "columns": {"type": "array", "items": STR},
                                           "points": {"type": "integer", "minimum": 2, "maximum": 500}}, ("module",))},
    "study": {"title": "Parameter study", "annotations": READ, "description": "Solve many cases of the project without changing it. Each case is an object: input path to value, for example {\"environment.rail.length_m\": 2.5}. A unit can stand behind the path: \"... [ft]\".",
              "inputSchema": _schema({"project": PROJECT, "cases": {"type": "array", "items": {"type": "object"}, "minItems": 1, "maxItems": MAX_CASES},
                                      "results": {"type": "array", "items": STR, "description": "for example flight.summary.apogee_agl_m"}}, ("cases",))},
    "set_inputs": {"title": "Change inputs", "annotations": WRITE, "description": "Change inputs of the copy, by path. The user is asked first and sees every change.",
                   "inputSchema": _schema({"project": PROJECT, "changes": {"type": "object", "description": "path to new value, for example {\"design.Fins.span_m [mm]\": 60}"}}, ("changes",))},
    "save_project": {"title": "Save the project", "annotations": WRITE, "description": "Save the copy as a new project file in the app's export folder. The user is asked first. No file is replaced.",
                     "inputSchema": _schema({"project": PROJECT, "name": {"type": "string", "description": "a file name without a folder"}}, ("name",))},
    "save_report": {"title": "Save a report", "annotations": WRITE, "description": "Save a report of the copy as PDF or HTML in the app's export folder. The user is asked first. No file is replaced.",
                    "inputSchema": _schema({"project": PROJECT, "kind": {"type": "string", "enum": ["full_review", "design_review", "flight", "solid_motor", "flight_card", "fmea", "l1_package", "l2_package", "l3_package",
                                                                                                    "competition_pack"]}, "format": {"type": "string", "enum": ["pdf", "html"]}}, ("kind",))},
    "show_in_app": {"title": "Show in the app", "annotations": WRITE, "description": "Open the copy in the app's window in place of the project there. The user is asked first. Undo does not bring the other project back.",
                    "inputSchema": _schema({"project": PROJECT})},
}
WRITES = tuple(k for k, t in TOOLS.items() if not t["annotations"]["readOnlyHint"])


def _short(v: Any) -> str:
    s = "nothing" if v is None else ("yes" if v else "no") if isinstance(v, bool) else f"{v:.6g}" if isinstance(v, float) else str(v)
    return s if len(s) <= 80 else s[:77] + "..."


class Toolbox:
    """ask(question) -> bool: puts the question to the user and waits. app: what the tools reach outside a copy:
         .current() -> (project text, name, has it unsaved changes)      .show(text, name)      .export_dir (Path)      .desk(text, name) -> a Desk
         .solve(desk, module) -> outcomes      .study(desk, cases, results) -> {outputs, rows}"""

    def __init__(self, app: Any, ask: Callable[[dict], bool]):
        self.app, self.ask = app, ask
        self.projects: OrderedDict[str, Any] = OrderedDict()
        self._n = 0
        self._lock = threading.RLock()                     # one tool at a time: two agents take turns

    # -------------------------------------------------------------------------------- for the protocol
    def list(self) -> list[dict]:
        return [{"name": k, **t} for k, t in TOOLS.items()]

    def call(self, name: str, args: dict, client: str = "") -> dict:
        t = TOOLS[name]                                                  # KeyError: the protocol answers "no such tool"
        try:
            self._check(t["inputSchema"], args)
            with self._lock:
                out = F.clean(getattr(self, f"t_{name}")(client=client, **args))
        except ToolError as exc:
            return self._error(str(exc))
        except Exception as exc:  # noqa: BLE001 - the engine's own errors carry a message and a way out
            msg = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
            return self._error(". ".join(x.strip(". ") for x in (msg, getattr(exc, "why", ""), getattr(exc, "fix", "")) if x) + ".")
        return {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, default=str)}], "structuredContent": out, "isError": False}

    @staticmethod
    def _error(text: str) -> dict:
        return {"content": [{"type": "text", "text": F.clean(text)}], "isError": True}

    @staticmethod
    def _check(schema: dict, args: dict) -> None:
        props = schema["properties"]
        for k in args:
            if k not in props:
                raise ToolError(f"no argument {k!r}; there are: {', '.join(props) or 'none'}")
        for k in schema.get("required", []):
            if k not in args:
                raise ToolError(f"the argument {k!r} is missing")
        kinds = {"string": str, "integer": int, "array": list, "object": dict}
        for k, v in args.items():
            p = props[k]
            if not isinstance(v, kinds[p["type"]]) or isinstance(v, bool):
                raise ToolError(f"{k!r} must be {p['type']}")
            if "enum" in p and v not in p["enum"]:
                raise ToolError(f"{k!r} is one of: {', '.join(p['enum'])}")
            if p["type"] == "array" and ("maxItems" in p and len(v) > p["maxItems"] or any(not isinstance(x, kinds[p["items"]["type"]]) for x in v)):
                raise ToolError(f"{k!r} holds at most {p.get('maxItems', 'any number of')} items of type {p['items']['type']}")
            if p["type"] == "integer" and not p.get("minimum", v) <= v <= p.get("maximum", v):
                raise ToolError(f"{k!r} is from {p['minimum']} to {p['maximum']}")

    def _desk(self, project: str | None) -> tuple[str, Any]:
        if not self.projects:
            raise ToolError("no project is open yet: call open_project first")
        pid = project or next(reversed(self.projects))
        if pid not in self.projects:
            raise ToolError(f"no copy {pid!r}; there are: {', '.join(self.projects)}")
        self.projects.move_to_end(pid)
        return pid, self.projects[pid]

    def _allowed(self, client: str, tool: str, title: str, lines: list[str]) -> None:
        who = re.sub(r"[^\w .()/-]", "", client)[:40].strip()
        if not self.ask({"tool": tool, "title": title, "lines": lines, "client": who}):
            raise ToolError("the user did not allow it; nothing was changed")

    # -------------------------------------------------------------------------------- reading and computing
    def t_list_projects(self, client: str = "") -> dict:
        from .. import examples
        return {"open_in_the_app": self.app.current()[1], "examples": [{k: x.get(k) for k in ("id", "title", "description", "difficulty")} for x in examples.listing()],
                "copies": [{"project": k, "name": d.session.status()["name"]} for k, d in self.projects.items()]}

    def t_open_project(self, source: str, id: str = "", client: str = "") -> dict:  # noqa: A002 - the argument's name in the tool
        if source == "current":
            text, name, _ = self.app.current()
        else:
            from .. import examples
            known = [x["id"] for x in examples.listing()]
            if id not in known:
                raise ToolError(f"no example {id!r}; there are: {', '.join(known)}")
            name, text = examples.text_of(id)
        self._n += 1
        pid = f"p{self._n}"
        self.projects[pid] = self.app.desk(text, name)
        while len(self.projects) > MAX_PROJECTS:
            self.projects.popitem(last=False)
        return {"project": pid, **self._state(self.projects[pid])}

    @staticmethod
    def _state(desk: Any) -> dict:
        st = desk.session.status()
        rows = {}
        for m, x in st["modules"].items():
            r = desk.session.module(m).get("result") or {}
            rows[m] = {"title": x["title"], "state": x["status"], **({"warnings": r["warnings"][:20]} if r.get("warnings") else {}), **({"error": (r.get("error") or {}).get("message")} if r.get("error") else {})}
        return {"name": st["name"], "modules": rows}

    def t_project_state(self, project: str | None = None, client: str = "") -> dict:
        pid, d = self._desk(project)
        return {"project": pid, **self._state(d)}

    def t_get_inputs(self, project: str | None = None, module: str = "", contains: str = "", client: str = "") -> dict:
        pid, d = self._desk(project)
        rows = [x for x in batch.inputs(d.session.document_copy()) if (not module or x["column"].startswith(module + ".")) and contains.lower() in x["column"].lower() and F.path_ok(x["column"])]
        return {"project": pid, "inputs": [{"path": x["column"], "value": x["value"], "unit": x["unit"]} for x in rows[:500]], "more": max(0, len(rows) - 500)}

    def t_solve(self, module: str, project: str | None = None, client: str = "") -> dict:
        pid, d = self._desk(project)
        outs = self.app.solve(d, module)
        return {"project": pid, "solved": [{"module": o["module"], "status": o["status"], **({"error": o["error"]["message"]} if o.get("error") else {})} for o in outs], **self._state(d)}

    def t_fly(self, project: str | None = None, client: str = "") -> dict:
        pid, d = self._desk(project)
        bad = next((o for o in self.app.solve(d, "flight") if o["status"] == "failed"), None)
        if bad:
            raise ToolError(f"{bad['module']} could not be solved: {bad['error']['message']}. {bad['error'].get('fix') or ''}".strip())
        v = d.session.peek("flight", lambda v, *_: {k: v.get(k) for k in ("engine", "badge", "summary", "events", "deployments", "warnings", "plugins")})
        from ..api import t15
        st = t15.state(d)
        return {"project": pid, **{k: x for k, x in json.loads(json.dumps(v, default=str)).items() if x is not None}, "safety_checks": st["cards"], "safety_summary": st["cards_summary"]}

    def t_get_results(self, module: str, project: str | None = None, path: str = "", client: str = "") -> dict:
        pid, d = self._desk(project)
        if module not in d.session.status()["modules"]:
            raise ToolError(f"the project has no module {module!r}")
        r = d.session.module(module).get("result")
        if not r or r.get("status") != "solved":
            raise ToolError(f"{module} is not solved: call solve first" if not r else f"{module} failed: {(r.get('error') or {}).get('message')}")
        v, known = batch._get(d.session.document_copy().results[module].values, batch.split(path)) if path else (d.session.document_copy().results[module].values, True)
        if not known:
            raise ToolError(f"the {module} result has no {path!r}; call get_results without a path to see what there is")
        left: list[str] = []
        budget = [MAX_NUMBERS]

        def cut(x: Any, at: str) -> Any:
            if isinstance(x, dict):
                return {k: cut(y, f"{at}.{k}" if at else str(k)) for k, y in x.items()}
            if isinstance(x, (list, tuple)):
                if len(x) > 60 and not (path and at == path):
                    left.append(f"{at} ({len(x)} items)")
                    return None
                return [cut(y, at) for y in x]
            budget[0] -= 1
            return x if budget[0] >= 0 else None
        out = {"project": pid, "module": module, "state": d.session.status()["modules"][module]["status"], "path": path, "values": cut(v, path)}
        if budget[0] < 0:
            raise ToolError(f"that is more than {MAX_NUMBERS} values: ask for a part of it by its path" + (f", one of: {', '.join(list(v)[:40])}" if isinstance(v, dict) else ""))
        return {**out, **({"long_lists_left_out": left[:60]} if left else {})}

    def t_get_curves(self, module: str, project: str | None = None, which: str = "", columns: list[str] | None = None, points: int = 100, client: str = "") -> dict:
        from ..notebook import SERIES
        pid, d = self._desk(project)
        sets = {k: p for k, p in SERIES.get(module, {}).items()}
        name = which or next(iter(sets), "")
        if name not in sets or module == "mc":
            raise ToolError(f"no such curves; {module} has: {', '.join(sets) or 'none'}" if module in SERIES else f"{module!r} has no curves; modules with curves: {', '.join(k for k in SERIES if k != 'mc')}")
        res = d.session.document_copy().results.get(module)
        if res is None or res.status != "solved":
            raise ToolError(f"{module} is not solved: call solve first")
        src = batch._get(res.values, batch.split(sets[name]))[0] or {}
        cols = {k: x for k, x in src.items() if isinstance(x, list) and x and not isinstance(x[0], (list, dict)) and not F.forbidden(k)}
        if module == "flight":
            cols = {"t": res.values["series"]["t"], **cols}
        n = max((len(x) for x in cols.values()), default=0)
        cols = {k: x for k, x in cols.items() if len(x) == n}
        base = [k for k in ("t", "t_s", "x_m", "mach", "altitude_m", "web_m") if k in cols][:1]
        want = list(dict.fromkeys(base + (columns or list(cols)[:12])))
        gone = [c for c in want if c not in cols]
        if gone:
            raise ToolError(f"no column {gone[0]!r}; there are: {', '.join(cols)}")
        pick = sorted({round(i * (n - 1) / (min(points, n) - 1)) for i in range(min(points, n))}) if n > 1 else list(range(n))
        return {"project": pid, "module": module, "which": name, "columns": {c: [cols[c][i] for i in pick] for c in want}, "points": len(pick), "of": n, "all_columns": list(cols)}

    def t_study(self, cases: list[dict], project: str | None = None, results: list[str] | None = None, client: str = "") -> dict:
        pid, d = self._desk(project)
        for c in cases:
            self._paths(c)
        t = self.app.study(d, [dict(c) for c in cases], results)
        return {"project": pid, "results": t["outputs"], "cases": [{"inputs": r["inputs"], "values": r["outputs"], "status": r["status"], **({"error": r["error"]} if r["error"] else {})} for r in t["rows"]]}

    @staticmethod
    def _paths(changes: dict) -> None:
        for k, v in changes.items():
            if not F.path_ok(re.sub(r"\s*\[[^\d\]][^\]]*\]\s*$", "", k)):
                raise ToolError(f"{k!r} is not open to agents: the app gives and takes no propellant formulations")
            if isinstance(v, (dict, list)):
                raise ToolError(f"{k!r}: one value for one path")

    # -------------------------------------------------------------------------------- what asks the user first
    def t_set_inputs(self, changes: dict, project: str | None = None, client: str = "") -> dict:
        pid, d = self._desk(project)
        if not changes or len(changes) > 100:
            raise ToolError("give from 1 to 100 changes")
        self._paths(changes)
        proj = d.session.document_copy()
        lines, mods = [], []
        for path, v in changes.items():
            c = batch.column(proj, path)                                 # an unknown path is said before the user is asked
            old = batch._get(batch._view(proj, c), c.path)[0]
            batch.set_value(proj, c, v)
            new = batch._get(batch._view(proj, c), c.path)[0]
            u = batch.unit_of_key(c.key)
            lines.append(f"{re.sub(r'\s*\[[^\d\]][^\]]*\]\s*$', '', path)}: {_short(old)} to {_short(new)}" + (f" {u[0]}" if u and new is not None else ""))
            mods.append(c.module)
        self._allowed(client, "set_inputs", f"Change {len(lines)} input{'s' if len(lines) > 1 else ''} in its copy of \"{d.session.status()['name']}\"", lines)
        d.session.set_many({m: {"inputs": proj.modules[m].inputs} for m in dict.fromkeys(mods)}) if len(set(mods)) > 1 else d.session.set_inputs(mods[0], inputs=proj.modules[mods[0]].inputs)
        return {"project": pid, "changed": lines, **self._state(d)}

    def _new_file(self, name: str, ending: str) -> Path:
        stem = re.sub(r"[^\w .()+-]", "_", Path(str(name).replace("\\", "/")).name)
        stem = stem[: -len(ending)] if stem.lower().endswith(ending) else stem
        stem = stem.strip(" .")[:80] or "project"
        if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", stem, re.I):
            stem = "_" + stem
        folder = Path(self.app.export_dir)
        n, p = 1, folder / f"{stem}{ending}"
        while p.exists():
            n += 1
            p = folder / f"{stem} ({n}){ending}"
        return p

    def _write(self, p: Path, data: bytes) -> str:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "xb") as f:                                         # "x": never over a file that came in between
            f.write(data)
        return str(p)

    def t_save_project(self, name: str, project: str | None = None, client: str = "") -> dict:
        pid, d = self._desk(project)
        p = self._new_file(name, ".rocketstudio")
        self._allowed(client, "save_project", f"Save its copy of \"{d.session.status()['name']}\" as a new file", [str(p)])
        return {"project": pid, "saved": self._write(p, d.session.document().encode("utf-8"))}

    def t_save_report(self, kind: str, format: str = "pdf", project: str | None = None, client: str = "") -> dict:  # noqa: A002
        from .. import reports
        pid, d = self._desk(project)
        ending = f".{format}"
        name = d.session.status()["name"]
        p = self._new_file(f"{name} {reports.KINDS[kind]['title'].lower()}", ending)
        self._allowed(client, "save_report", f"Save a report of its copy of \"{name}\"", [f"{reports.KINDS[kind]['title']} ({format.upper()})", str(p)])
        r = reports.build(kind, d, {"html": format == "html"})
        return {"project": pid, "saved": self._write(p, r["html"].encode("utf-8") if format == "html" else r["pdf"]), "pages": r["pages"], "marks": r["marks"]}

    def t_show_in_app(self, project: str | None = None, client: str = "") -> dict:
        pid, d = self._desk(project)
        name = d.session.status()["name"]
        _, now, unsaved = self.app.current()
        self._allowed(client, "show_in_app", f"Show its copy of \"{name}\" in this window",
                      [f"It takes the place of \"{now}\", which is open now.", *(["That project has changes that are not saved: they would be lost."] if unsaved else [])])
        self.app.show(d.session.document(), name)
        return {"project": pid, "shown": name}


class Alone:
    """The tools without the app's window (tests, a script of the user's own): the "open project" is a text given at the start, solving happens in this process."""

    def __init__(self, text: str, name: str, export_dir: Path, user_dir: Path | None = None):
        self.text, self.name, self.export_dir, self.user_dir, self.shown = text, name, Path(export_dir), user_dir, 0

    def current(self) -> tuple[str, str, bool]:
        return self.text, self.name, False

    def show(self, text: str, name: str) -> None:
        self.text, self.name, self.shown = text, name, self.shown + 1

    def desk(self, text: str, name: str) -> Any:
        from ..desk import Desk
        return Desk(text, name, self.user_dir)

    def solve(self, desk: Any, module: str) -> list[dict]:
        return desk.solve(module)

    def study(self, desk: Any, cases: list[dict], results: list[str] | None) -> dict:
        t = batch.run(desk.session.document_copy(), cases, results)
        return {"outputs": t.outputs, "rows": t.rows}
