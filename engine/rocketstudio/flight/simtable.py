"""FLT-14, UX-F6 (T23, ADR-023 decision 12): the simulation table: motor, wind and site combinations of the open rocket, flown one by one.

A row is {id, name, changes: {flight: {...}, environment: {...}}}: parts of those two modules' inputs laid over the project's own (objects
merge, lists and plain values replace). Flying a row is solving the Flight module of a copy of the project with the changes in, without the
failure modes, so it is the same flight, bit for bit, as making the changes in the project and pressing Run.
Its status compares the hash of everything the flight depends on, then and now:
  not_run      never flown
  up_to_date   flown, and nothing it depends on has changed since
  outdated     flown, and the rocket, a motor, the site or the row itself has changed since
  aborted      the last run ended without a result (stopped, or refused with a reason) and nothing has changed since
Stored in the project's settings.simulations {rows, runs, logs} (rocketstudio.core.schema), never among the modules' inputs.
"""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
from typing import Any

from .. import plugins

ROWS_MAX, POINTS, LOGS_MAX = 200, 300, 20
MODULES = ("flight", "environment")
TRACE_VARS = ("altitude", "vz", "speed", "acceleration", "mach")
STATES = ("not_run", "up_to_date", "outdated", "aborted")
# (key in the CSV and the page, key in the flight's summary)
COLUMNS = (("apogee_agl_m", "apogee_agl_m"), ("apogee_t_s", "apogee_t_s"), ("max_speed_m_s", "max_speed_m_s"), ("max_mach", "max_mach"),
           ("max_acceleration_m_s2", "max_acceleration_m_s2"), ("rail_exit_speed_m_s", "rail_exit_speed_m_s"), ("min_margin_cal", "min_stability_margin_cal"),
           ("landing_distance_m", "landing_distance_m"), ("impact_speed_m_s", "impact_speed_m_s"), ("flight_time_s", "flight_time_s"), ("liftoff_mass_kg", "liftoff_mass_kg"))


class SimError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def merged(base: Any, change: Any) -> Any:
    if isinstance(base, dict) and isinstance(change, dict):
        return {**base, **{k: merged(base.get(k), v) for k, v in change.items()}}
    return copy.deepcopy(change)


def check_rows(rows: Any, project_inputs: dict) -> list[dict]:
    """The rows, checked: ids unique, names given, and every change accepted by the module it changes."""
    from pydantic import ValidationError
    from .environment import EnvironmentInputs
    from .module import FlightInputs
    if not isinstance(rows, list) or len(rows) > ROWS_MAX:
        raise SimError("BAD_ROWS", f"the table takes up to {ROWS_MAX} rows", field="rows")
    out, seen = [], set()
    for i, r in enumerate(rows):
        where = f"rows[{i}]"
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not 0 < len(r["id"]) <= 64 or r["id"] in seen:
            raise SimError("BAD_ROW", f"row {i + 1} has no id of its own", field=where)
        seen.add(r["id"])
        ch = r.get("changes") or {}
        if not isinstance(ch, dict) or set(ch) - set(MODULES) or not all(isinstance(v, dict) for v in ch.values()):
            raise SimError("BAD_CHANGES", f"row {i + 1} can change the flight and the launch environment only", field=f"{where}.changes")
        for m, model in (("flight", FlightInputs), ("environment", EnvironmentInputs)):
            if m in ch:
                try:
                    model.model_validate(merged(project_inputs.get(m) or {}, ch[m]))
                except ValidationError as exc:
                    e = exc.errors()[0]
                    raise SimError("BAD_CHANGES", f"row {i + 1}: {e.get('msg')}", field=f"{where}.changes.{m}." + ".".join(str(x) for x in e.get("loc") or ())) from None
        out.append({"id": r["id"], "name": str(r.get("name") or f"Run {i + 1}")[:80], "changes": {k: copy.deepcopy(v) for k, v in ch.items() if v}})
    return out


def project_of(project: Any, row: dict) -> Any:
    """A copy of the project with the row's changes in and the failure modes off, ready to solve `flight`."""
    from ..core.schema import ModuleData
    p = project.model_copy(deep=True)
    p.settings.simulations = None
    for m in MODULES:
        base = p.modules[m].inputs if m in p.modules else {}
        new = merged(base, (row.get("changes") or {}).get(m) or {})
        if m == "flight":
            new = merged(new, {"failure": {"enabled": False}})
        p.modules[m] = ModuleData(inputs=new)
    for m in ("aero", "recovery"):
        if m not in p.modules:
            p.modules[m] = ModuleData(inputs={})
    return p


def refused(project: Any, row: dict) -> dict | None:
    """Why the row cannot be flown as it says, or None. A row that names a motor configuration the project no longer has would otherwise be
    flown with the active one, and its numbers would stand beside the wrong motors."""
    cid = ((row.get("changes") or {}).get("flight") or {}).get("configuration")
    ml = project.modules["motor_library"].inputs if "motor_library" in project.modules else {}
    if cid is None or any(isinstance(c, dict) and c.get("id") == cid for c in (ml or {}).get("configurations") or []):
        return None
    return SimError("NO_CONFIGURATION", f"the project has no motor configuration {str(cid)[:64]!r}", "it was removed after this row was made",
                    "change the row and choose one of the project's configurations", "changes.flight.configuration").as_dict()


def row_hash(project: Any, row: dict, registry: Any = None) -> str:
    from ..core import state
    return state.effective_hash(project_of(project, row), "flight", registry)


def digest(values: dict) -> str:
    """SHA-256 of everything the flight gave except how long it took."""
    keep = {k: values.get(k) for k in ("engine", "configuration", "summary", "events", "deployments", "series", "landing", "apogee_m", "staging", "air_brakes")}
    return hashlib.sha256(json.dumps(keep, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _thin(values: dict) -> dict:
    s = values.get("series") or {}
    t = s.get("t") or []
    n = len(t)
    keep = set(range(n)) if n <= POINTS else {round(i * (n - 1) / (POINTS - 1)) for i in range(POINTS)}
    alt = [(-1.0 if v is None else v) for v in (s.get("vars") or {}).get("altitude") or []]
    if alt:
        keep.add(max(range(len(alt)), key=alt.__getitem__))
    k = sorted(keep)
    return {"t": [t[i] for i in k], "vars": {v: [s["vars"][v][i] for i in k] for v in TRACE_VARS if v in (s.get("vars") or {})}}


def record(row: dict, h: str, values: dict | None, error: dict | None, finished_utc: str) -> dict:
    """What is stored for a row after a run (values None: it was aborted)."""
    if values is None:
        return {"hash": h, "status": "aborted", "error": error or {"code": "STOPPED", "message": "stopped before it was finished"}, "finished_utc": finished_utc}
    sm = values["summary"]
    return {"hash": h, "status": "solved", "digest": digest(values), "summary": {a: sm.get(b) for a, b in COLUMNS}, "engine": values.get("engine"),
            "configuration": (values.get("configuration") or {}).get("name"), "designations": (values.get("configuration") or {}).get("designations") or [],
            "warnings": len(values.get("warnings") or []), "trace": _thin(values), "finished_utc": finished_utc,
            **({"plugins": plugins.marks_of(values)} if values.get("plugins") else {})}                                  # T25 (FLT-16)


def status_of(run: dict | None, now: str) -> str:
    if not run:
        return "not_run"
    if run["hash"] != now:
        return "outdated"
    return "aborted" if run["status"] == "aborted" else "up_to_date"


def table(project: Any, registry: Any = None) -> list[dict]:
    """The rows as the page shows them: what each changes, its status and its last result (without the traces)."""
    sim = project.settings.simulations or {}
    out = []
    for r in sim.get("rows") or []:
        run = (sim.get("runs") or {}).get(r["id"])
        st = status_of(run, row_hash(project, r, registry)) if run else "not_run"
        out.append({**copy.deepcopy(r), "status": st, "result": {k: v for k, v in run.items() if k not in ("trace", "hash")} if run else None})
    return out


def to_csv(rows: list[dict]) -> str:
    """One line per row: name, status, the configuration, the results in SI (15 significant digits, so that they read back equal)."""
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    marked = any((r.get("result") or {}).get("plugins") for r in rows)                     # T25 (FLT-16): the column is there only when a plugin flew
    w.writerow(["name", "status", "configuration", "motors", *(a for a, _ in COLUMNS), "error", *(["plugins"] if marked else [])])
    for r in rows:
        x = r.get("result") or {}
        sm = x.get("summary") or {}
        name = r["name"]
        name = "'" + name if name[:1] in "=+-@\t" else name             # a spreadsheet must not run a row's name as a formula
        w.writerow([name, r["status"], x.get("configuration") or "", " + ".join(x.get("designations") or []),
                    *("" if sm.get(a) is None else repr(float(sm[a])) for a, _ in COLUMNS), (x.get("error") or {}).get("message", ""),
                    *(["; ".join(x.get("plugins") or [])] if marked else [])])
    return f.getvalue()


def read_csv(text: str) -> list[dict]:
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        out.append({"name": r["name"], "status": r["status"], "summary": {a: (float(r[a]) if r[a] else None) for a, _ in COLUMNS}})
    return out
