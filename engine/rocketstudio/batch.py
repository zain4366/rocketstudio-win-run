"""Batch runs (API-03; T25, ADR-025 decision 15): a parameter study from a CSV of cases, its results to a CSV.

One row is one case: the project's inputs with the values of that row in their place, solved exactly as `solve` does it. The project itself is
never changed. A column names an input:

    case                              optional: the name of the row
    environment.rail.length_m         module, then the path as in the project file; the value in the unit the name ends with (SI)
    environment.rail.length_m [ft]    the same input typed in another unit
    solid.segments[0].core_diameter_m [mm]
    design.Trapezoid fins.height_m    a part of the rocket by its name (or its id), then the field

An empty cell leaves the project's own value. A column nobody knows stops the run before the first case. A case that fails says why in its row,
and the rows after it run. Numbers are written with every digit a float has, so a result read back is the result.

    run(project, rows, outputs=None, ...) -> Table        rows: a list of dicts; Table.rows, Table.columns, Table.csv()
    read(text) / Table.csv()                              the CSV side
    set_value(project, column, value)                     one input by its column name (rocketstudio.notebook uses it too)
"""

from __future__ import annotations

import copy
import csv
import io
import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from .core import pipeline, state
from .core.modules import ModuleError, Registry
from .core.schema import ModuleData, Project

MAX_ROWS = 10_000
KIND_KEYS = ("kind", "type", "model", "source", "mode", "shape")       # a group that says which kind it is keeps that word when it is first written
MAX_CSV = 20_000_000
UNITS = (("_kg_m3", "kg/m3", "density"), ("_m_s2", "m/s2", "acceleration"), ("_m_s", "m/s", "speed"), ("_N_m", "N*m", "moment"), ("_m2", "m2", "area"), ("_m3", "m3", "volume"), ("_kg_s", "kg/s", "mass_flow"),
         ("_Pa", "Pa", "pressure"), ("_Ns", "N*s", "impulse"), ("_kg", "kg", "mass"), ("_K", "K", "temperature"), ("_N", "N", "force"), ("_J", "J", "energy"), ("_s", "s", "time"), ("_m", "m", "length"),
         ("_rad", "rad", "angle"), ("_deg", "deg", "angle"), ("_cal", "cal", "stability"))
# what a study writes when nobody says what: the first numbers of each page's results
OUTPUTS = {
    "flight": ("summary.apogee_agl_m", "summary.max_speed_m_s", "summary.max_mach", "summary.max_acceleration_m_s2", "summary.rail_exit_speed_m_s", "summary.min_stability_margin_cal", "summary.max_q_Pa",
               "summary.landing_distance_m", "summary.flight_time_s"),
    "solid": ("nominal.total_impulse_Ns", "nominal.burn_time_s", "nominal.pc_max_Pa", "nominal.average_thrust_N", "nominal.isp_vac_s"),
    "hybrid": ("nominal.total_impulse_Ns", "nominal.burn_time_s", "nominal.pc_max_Pa", "nominal.average_thrust_N"),
    "liquid": ("engine.thrust_vac_N", "engine.isp_vac_s", "engine.mdot_kg_s", "performance.throat_diameter_m", "coupled.pc_Pa", "coupled.of", "cooling.jacket.wall_max_K", "dry_mass.total_kg"),
    "design": ("length_m", "structure.mass_kg"),
    "aero": ("cna_alpha0", "cp_x_alpha0_m"),
}


class BatchError(Exception):
    def __init__(self, code: str, message: str, field: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.field, self.fix = code, message, field, fix

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": "", "fix": self.fix, "field": self.field}


def unit_of_key(key: str) -> tuple[str, str] | None:
    """(unit, quantity) a field's name ends with, or None for a plain number or a word."""
    return next(((u, q) for s, u, q in UNITS if key.endswith(s)), None)


# ================================================================================ naming an input or a result

_STEP = re.compile(r"\[(\d+)\]|([^.\[\]]+)")


def split(path: str) -> list[str | int]:
    out: list[str | int] = []
    at = 0
    for m in _STEP.finditer(path):
        if path[at:m.start()] not in ("", "."):
            raise BatchError("BAD_COLUMN", f"{path!r} is not a path", path)
        out.append(int(m.group(1)) if m.group(1) else m.group(2).strip())
        at = m.end()
    if at != len(path) or not out:
        raise BatchError("BAD_COLUMN", f"{path!r} is not a path", path)
    return out


@dataclass
class Column:
    name: str                          # as the user wrote it
    module: str
    path: list
    unit: str | None                   # the unit of the cells, None: the field's own
    part: str | None = None            # the id of a component of the rocket the path starts at

    @property
    def key(self) -> str:
        return str(next((p for p in reversed(self.path) if isinstance(p, str)), ""))


def _parts(project: Project) -> list[dict]:
    from .design import model
    rocket = (project.modules["design"].inputs or {}).get("rocket") if "design" in project.modules else None
    return [c for c, _ in model.walk(rocket)] if rocket else []


def column(project: Project, name: str) -> Column:
    """The input a header names, checked against the project: BatchError says what is wrong with it."""
    m = re.fullmatch(r"\s*(.*?)\s*(?:\[\s*([^\[\]]*?[^\d\s\[\]][^\[\]]*?)\s*\])?\s*", name)
    path, unit = (m.group(1), m.group(2)) if m else (name.strip(), None)
    mod, _, rest = path.partition(".")
    if mod not in project.modules or not rest:
        raise BatchError("UNKNOWN_COLUMN", f"no input {path!r}: the project has no module {mod!r}", name, "a column is module.path, for example environment.rail.length_m; modules here: " + ", ".join(sorted(project.modules)))
    c = Column(name, mod, [], unit)
    if mod == "design" and not rest.startswith("rocket"):
        parts = _parts(project)
        hits = [p for p in parts if rest.startswith((f"{p['name']}.", f"{p['id']}."))]
        longest = max((len(p["name"]) if rest.startswith(p["name"] + ".") else len(p["id"]) for p in hits), default=0)
        hits = [p for p in hits if rest.startswith((p["name"] + "." if len(p["name"]) == longest else "\0", p["id"] + "." if len(p["id"]) == longest else "\0"))]
        if len(hits) != 1:
            raise BatchError("UNKNOWN_COLUMN", f"no part of the rocket for {path!r}" if not hits else f"{len(hits)} parts are called {hits[0]['name']!r}", name,
                             "parts: " + ", ".join(p["name"] for p in parts[:30]) if not hits else "give the parts names of their own, or use the part's id")
        c.part, rest = hits[0]["id"], rest[longest + 1:]
    c.path = split(rest)
    _, known = _get(_view(project, c), c.path)
    if not known:
        raise BatchError("UNKNOWN_COLUMN", f"no input {path!r} in this project", name, "write the path as the project file does; `python -m rocketstudio batch inputs <project>` lists them")
    if unit is not None:
        own = unit_of_key(c.key)
        from . import units
        if own is None:
            raise BatchError("NO_UNIT", f"{path!r} has no unit", name, f"write the column without [{unit}]")
        try:
            units.to_si(1.0, unit, own[1])
        except units.UnitError as exc:
            raise BatchError("BAD_UNIT", f"{unit!r} is not a unit for {path!r}: {getattr(exc, 'message', exc)}", name) from None
    return c


def _view(project: Project, c: Column) -> Any:
    """What a path starts at: the module's inputs with its defaults filled in, or one part of the rocket."""
    if c.part is not None:
        return next(p for p in _parts(project) if p["id"] == c.part)
    return state.filled_inputs(project, c.module)


def _get(x: Any, path: list) -> tuple[Any, bool]:
    for p in path:
        if isinstance(p, int):
            if not isinstance(x, list) or p >= len(x):
                return None, False
            x = x[p]
        elif isinstance(x, dict) and p in x:
            x = x[p]
        else:
            return None, False
    return x, True


def _cell(c: Column, text: Any, now: Any) -> Any:
    """The value a cell means, in the unit and the type of the field."""
    if isinstance(text, str):
        text = text.strip()
    if isinstance(now, bool):
        v = {"true": True, "yes": True, "1": True, "on": True, "false": False, "no": False, "0": False, "off": False}.get(str(text).lower())
        if v is None:
            raise BatchError("BAD_VALUE", f"{c.name}: {text!r} is neither yes nor no", c.name)
        return v
    if isinstance(now, str) and c.unit is None:
        return str(text)
    if isinstance(now, (dict, list)):
        raise BatchError("BAD_COLUMN", f"{c.name} is a group of inputs, not one value", c.name)
    try:
        v = float(text)
    except (TypeError, ValueError):
        if now is None and unit_of_key(c.key) is None:
            return text
        raise BatchError("BAD_VALUE", f"{c.name}: {text!r} is not a number", c.name) from None
    if not math.isfinite(v):
        raise BatchError("BAD_VALUE", f"{c.name}: {text!r} is not a finite number", c.name)
    own = unit_of_key(c.key)
    if c.unit is not None and own is not None and c.unit != own[0]:
        from . import units
        si = units.to_si(v, c.unit, own[1])
        v = si if own[0] != "deg" else units.from_si(si, "deg", "angle")
    if isinstance(now, int) and v.is_integer():
        return int(v)
    return v


def set_value(project: Project, c: Column | str, value: Any) -> None:
    """Put one value into the project's inputs (in place)."""
    c = column(project, c) if isinstance(c, str) else c
    view = _view(project, c)
    now, _ = _get(view, c.path)
    v = _cell(c, value, now)
    if c.part is not None:
        at = view                                                      # the project's own part, not a copy
    else:
        at = project.modules[c.module].inputs = dict(project.modules[c.module].inputs or {})
        full = view
        for p in c.path[:-1]:                                         # what the file leaves to the default is written on the way, and no more
            sub = at[p] if isinstance(p, int) or p in at else None
            full = full[p]
            if sub is None:
                sub = copy.deepcopy(full) if isinstance(full, list) else {k: v for k, v in full.items() if k in KIND_KEYS and v is not None}
            at[p] = sub = copy.copy(sub)
            at = sub
        at[c.path[-1]] = v
        return
    for p in c.path[:-1]:
        at = at[p]
    at[c.path[-1]] = v


def inputs(project: Project) -> list[dict]:
    """Every input a column can name: [{column, value, unit}]."""
    out: list[dict] = []

    def walk(x: Any, name: str) -> None:
        if isinstance(x, dict):
            for k in x:
                walk(x[k], f"{name}.{k}")
        elif isinstance(x, list):
            if len(x) <= 50:
                for i, v in enumerate(x):
                    walk(v, f"{name}[{i}]")
        else:
            u = unit_of_key(re.sub(r"\[\d+\]", "", name).split(".")[-1])
            out.append({"column": name, "value": x, "unit": u[0] if u else ""})
    for mid in project.modules:
        if mid == "design":
            parts = _parts(project)
            names = [p["name"] for p in parts]
            for p in parts:
                walk({k: v for k, v in p.items() if k not in ("id", "type", "children", "name", "appearance", "preset", "comment", "hidden", "locked")}, f"design.{p['name'] if names.count(p['name']) == 1 else p['id']}")
        elif mid not in ("motor_library", "test_data"):
            walk(state.filled_inputs(project, mid), mid)
    return out


# ================================================================================ running

@dataclass
class Table:
    inputs: list[str]
    outputs: list[str]
    rows: list[dict] = field(default_factory=list)                    # {"case", "inputs": {}, "outputs": {}, "status", "error"}

    def columns(self) -> list[str]:
        return ["case", *self.inputs, *(output_title(o) for o in self.outputs), "status", "error"]

    def csv(self) -> str:
        f = io.StringIO()
        w = csv.writer(f, lineterminator="\r\n")
        w.writerow(self.columns())
        for r in self.rows:
            w.writerow([_safe(r["case"]), *(_safe(r["inputs"].get(c, "")) for c in self.inputs), *("" if (v := r["outputs"].get(o)) is None else repr(float(v)) if isinstance(v, float) else _safe(v) for o in self.outputs), r["status"], _safe(r["error"])])
        return f.getvalue()


def _safe(v: Any) -> Any:
    """A spreadsheet runs a cell that starts with =, +, - or @ as a formula: a word that does is written behind an apostrophe."""
    s = "" if v is None else str(v)
    try:
        float(s)
        return s
    except ValueError:
        return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def output_title(o: str) -> str:
    u = unit_of_key(re.sub(r"\[\d+\]", "", o).split(".")[-1])
    return f"{o} [{u[0]}]" if u else o


def read(text: str) -> list[dict]:
    """A CSV of cases as rows; the header's order is the order of the keys."""
    if len(text) > MAX_CSV:
        raise BatchError("TOO_LARGE", f"the file is larger than {MAX_CSV // 1_000_000} MB")
    text = text.lstrip("﻿")
    try:
        dialect: Any = csv.Sniffer().sniff(text.splitlines()[0] if text.strip() else "", delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel                                            # one column only
    rows = [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise BatchError("NO_CASES", "the file has no cases", "", "the first line names the inputs, each line after it is one case")
    head = [h.strip() for h in rows[0]]
    if len(set(head)) != len(head) or "" in head:
        raise BatchError("BAD_HEADER", "a column has no name, or two have the same one", next((h for h in head if head.count(h) > 1), ""))
    if len(rows) - 1 > MAX_ROWS:
        raise BatchError("TOO_MANY_CASES", f"at most {MAX_ROWS} cases")
    long = next((i for i, r in enumerate(rows[1:], 2) if len(r) > len(head)), None)
    if long:
        raise BatchError("BAD_ROW", f"line {long} has more cells than the header")
    return [dict(zip(head, r + [""] * (len(head) - len(r)))) for r in rows[1:]]


def _wanted(project: Project, outputs: list[str] | None, cols: list[Column]) -> list[str]:
    reg = Registry.default()
    if outputs:
        for o in outputs:
            mod = o.split(".")[0]
            if mod not in project.modules or "." not in o:
                raise BatchError("UNKNOWN_OUTPUT", f"no result {o!r}: the project has no module {mod!r}", o, "a result is module.path, for example flight.summary.apogee_agl_m")
            split(o)
        return list(outputs)
    out = []
    for mid, paths in OUTPUTS.items():
        if mid in project.modules and reg.get(mid).solver is not None:
            touched = {c.module for c in cols}
            if mid == "flight" or mid in touched or ("flight" not in project.modules and touched & _upstream(project, mid)):
                out += [f"{mid}.{p}" for p in paths]
    if not out:
        raise BatchError("NO_OUTPUT", "nothing to write: name the results", "outputs", "for example flight.summary.apogee_agl_m")
    return out


def _upstream(project: Project, mid: str) -> set[str]:
    reg, seen, todo = Registry.default(), set(), [mid]
    while todo:
        for d in reg.deps_of(project, todo.pop()):
            if d not in seen and d in project.modules:
                seen.add(d)
                todo.append(d)
    return seen


def one(project: Project, cols: dict[str, Column], row: dict, outputs: list[str]) -> dict:
    """One case. A failure is the row's own: {"status": "failed", "error": text}."""
    p = project.model_copy(deep=True)
    out: dict[str, Any] = {"case": str(row.get("case") or ""), "inputs": {k: row.get(k, "") for k in cols}, "outputs": {}, "status": "ok", "error": ""}
    try:
        for name, c in cols.items():
            v = row.get(name)
            if v is None or (isinstance(v, str) and not v.strip()):
                continue
            set_value(p, c, v)
        for mid in dict.fromkeys(o.split(".")[0] for o in outputs):
            if state.status(p, mid) == "solved":
                continue
            for r in pipeline.solve(p, mid, store=None, use_cache=False):
                if r.status == "failed":
                    raise BatchError(r.error["code"], f"{r.module}: {r.error['message']}")
        for o in outputs:
            mid, _, path = o.partition(".")
            v, known = _get(p.results[mid].values, split(path))
            if not known:
                raise BatchError("UNKNOWN_OUTPUT", f"the {mid} result has no {path!r}", o)
            out["outputs"][o] = v if isinstance(v, (int, float, str, bool)) or v is None else str(v)
    except (BatchError, ModuleError) as exc:
        out.update(status="failed", error=exc.message, outputs={})
    except Exception as exc:  # noqa: BLE001 - one case must not end the study
        out.update(status="failed", error=f"{type(exc).__name__}: {exc}", outputs={})
    return out


def run(project: Project, rows: list[dict], outputs: list[str] | None = None, progress: Callable[[int, int, dict], None] | None = None, workers: int = 1) -> Table:
    """Every case of `rows`, in their order. With `workers` > 1 the cases are shared out over that many processes; the numbers are the same."""
    if not rows:
        raise BatchError("NO_CASES", "no cases")
    names = list(dict.fromkeys(k for r in rows for k in r if k != "case"))
    cols = {n: column(project, n) for n in names}
    for r in rows:
        aims = [((c := cols[n]).module, c.part, tuple(c.path)) for n in names if r.get(n) is not None]
        if len(set(aims)) != len(aims):
            raise BatchError("SAME_INPUT_TWICE", "two columns set the same input in one case", next(n for n, a in zip([n for n in names if r.get(n) is not None], aims) if aims.count(a) > 1))
    want = _wanted(project, outputs, list(cols.values()))
    for mid in dict.fromkeys(o.split(".")[0] for o in want):
        spec = Registry.default().get(mid)
        if spec.solver is None:
            raise BatchError("UNKNOWN_OUTPUT", f"the module {mid!r} has no solver", mid)
    t = Table(names, want)
    base = _solved_base(project, cols, want)
    if workers > 1 and len(rows) > 1:
        from concurrent.futures import ProcessPoolExecutor
        from multiprocessing import get_context

        from .io import project_file
        text = project_file.dumps(base)
        with ProcessPoolExecutor(min(workers, len(rows)), mp_context=get_context("spawn"), initializer=_child, initargs=(text, names, want)) as pool:
            for i, r in enumerate(pool.map(_child_one, rows)):
                t.rows.append(r)
                if progress:
                    progress(i + 1, len(rows), r)
        return t
    for i, row in enumerate(rows):
        t.rows.append(one(base, cols, row, want))
        if progress:
            progress(i + 1, len(rows), t.rows[-1])
    return t


def _solved_base(project: Project, cols: dict[str, Column], want: list[str]) -> Project:
    """A copy of the project where what no column touches is solved once (a case then solves only what its values change)."""
    base = project.model_copy(deep=True)
    touched = {c.module for c in cols.values()}
    for mid in {m for o in want for m in _upstream(base, o.split(".")[0])}:
        if not touched & {mid, *_upstream(base, mid)} and state.status(base, mid) != "solved":
            try:
                pipeline.solve(base, mid, store=None, use_cache=False)
            except Exception:  # noqa: BLE001 - every case then says what is wrong
                pass
    return base


_CHILD: dict[str, Any] = {}


def _child(text: str, names: list[str], want: list[str]) -> None:
    from .io import project_file
    from .plugins import host
    host.permit_user()
    p = project_file.loads(text)
    _CHILD.update(project=p, cols={n: column(p, n) for n in names}, want=want)


def _child_one(row: dict) -> dict:
    return one(_CHILD["project"], _CHILD["cols"], row, _CHILD["want"])
