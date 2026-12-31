"""T31 (EXP-01, EXP-02, UX-EX1, UX-EX2): the history of runs as the Explorer shows it: a page of the table with filters, search and order; one run in detail; the numbers behind the correlogram; CSV.

The numbers of a run (rocketstudio.explore.columns) are worked out once and kept beside it. For new runs that happens when the table is next read; a long history from before T31 is read in steps
of READ_S seconds, and every answer says how many runs are still to be read.
"""

from __future__ import annotations

import csv
import io
import json
import re
import time
from typing import Any

from ..core import snapshot
from ..core.modules import Registry
from . import columns as C

READ_S = 0.35
PAGE_MAX, MATRIX_MAX, MATRIX_COLUMNS = 200, 5000, 6
MANY = 12                                   # so many different values of a number are counted, for the first choice of axes
TAG_MAX, TAGS_MAX = 40, 20
STATUS = ("solved", "failed")
_TAG = re.compile(r"[^\x00-\x1f,]{1,40}\Z")
SORTS = {"date": "runs.id", "module": "module", "project": "project_name COLLATE NOCASE", "duration": "duration_s"}


class ExploreError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field, self.status = code, message, why, fix, field, status


def title(module: str) -> str:
    return C.MODULE_WORDS.get(module, module)


# ----------------------------------------------------------------------------- numbers beside the runs

def _numbers(store: Any, run: dict, known: dict) -> tuple[int, int, dict, str]:
    kept = store.design_of(run["id"])
    if kept:
        cols = known.get(kept[0])
        if cols is None:
            cols = columns_of(store, [kept[0]]).get(kept[0], {})
            known[kept[0]] = cols
    else:
        try:
            cols = C.of_design({"schema_version": 1, "settings": {}, "modules": {run["module"]: run["inputs"]["inputs"]}})
        except Exception:  # noqa: BLE001 - inputs of an old version that no longer read: the run is listed without them
            cols = {}
    up = run["inputs"].get("upstream") or {}
    motor = C.motor_of(run["module"], run["result"], up)
    inputs = C.key_inputs(run["module"], cols, motor)
    nums = {"inputs": inputs, "results": C.of_result(run["module"], run["result"], up), "motor": motor, **({} if kept else {"columns": cols})}
    words = " ".join(str(x) for x in (title(run["module"]), run["module"], run["project_name"] or "", motor, run["status"], run["kind"], *(i["value"] for i in inputs if isinstance(i["value"], str)),
                                      (run["error"] or {}).get("message", ""))).lower()
    return run["id"], C.VERSION, nums, words


def columns_of(store: Any, keys: list[str]) -> dict[str, dict]:
    """The named numbers of stored designs, worked out where they are missing."""
    for k in store.designs_without_columns(C.VERSION, keys):
        try:
            cols = C.of_design(store.design(k))
        except Exception:  # noqa: BLE001 - a design of another version that does not read here
            cols = {}
        store.put_columns(k, C.VERSION, cols)
    return store.columns(keys)


def read_new(store: Any, seconds: float = READ_S) -> int:
    """Works out the numbers of runs that have none yet, newest first, for `seconds`. Returns how many are left (at most 1000 are counted)."""
    t0, known = time.perf_counter(), {}
    left = store.runs_without_numbers(C.VERSION, 1000)
    while left and time.perf_counter() - t0 < seconds:
        part, left = left[:20], left[20:]
        rows = []
        for i in part:
            try:
                rows.append(_numbers(store, store.get(i), known))
            except KeyError:
                continue                                                    # deleted meanwhile
        store.put_numbers(rows)
    return len(left)


# ----------------------------------------------------------------------------- which runs

def _where(f: dict) -> tuple[str, list]:
    w, a = ["1"], []
    if f.get("module"):
        w.append("module=?")
        a.append(str(f["module"]))
    if f.get("status"):
        if f["status"] not in STATUS:
            raise ExploreError("BAD_FILTER", f"status must be one of {', '.join(STATUS)}", field="status")
        w.append("status=?")
        a.append(f["status"])
    if f.get("project"):
        w.append("project_name=?")
        a.append(str(f["project"]))
    if f.get("tag"):
        w.append("runs.id IN (SELECT run_id FROM tags WHERE tag=?)")
        a.append(str(f["tag"]))
    for word in str(f.get("q") or "").lower().split()[:12]:
        if re.fullmatch(r"#\d{1,12}", word):
            w.append("runs.id=?")
            a.append(int(word[1:]))
            continue
        like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        w.append("(words LIKE ? ESCAPE '\\' OR created_utc LIKE ? ESCAPE '\\' OR runs.id IN (SELECT run_id FROM tags WHERE lower(tag) LIKE ? ESCAPE '\\'))")
        a += [like] * 3
    return " AND ".join(w), a


FROM = "FROM runs LEFT JOIN run_numbers ON run_numbers.run_id=runs.id"


def _order(sort: str, down: bool) -> tuple[str, list]:
    if sort in SORTS:
        return f"ORDER BY {SORTS[sort]} {'DESC' if down else 'ASC'}, runs.id DESC", []
    if not re.fullmatch(r"[A-Za-z0-9_.]{3,120}", sort or ""):
        raise ExploreError("BAD_SORT", f"the table cannot be sorted by {str(sort)[:60]!r}", field="sort")
    x = f"json_extract(numbers_json, '$.results.\"{sort}\"')"
    return f"ORDER BY {x} IS NULL, {x} {'DESC' if down else 'ASC'}, runs.id DESC", []


def table(store: Any, f: dict | None = None, sort: str = "date", down: bool = True, offset: int = 0, limit: int = 50) -> dict:
    f = f or {}
    left = read_new(store)
    where, args = _where(f)
    order, _ = _order(sort, down)
    limit, offset = max(1, min(int(limit), PAGE_MAX)), max(0, int(offset))
    total = store._all(f"SELECT COUNT(*) n {FROM} WHERE {where}", args)[0]["n"]
    # first which runs, then what they hold: some columns stand behind the result, and SQLite walks through half a megabyte per flight to reach them
    ids_ = [r["id"] for r in store._all(f"SELECT runs.id {FROM} WHERE {where} {order} LIMIT ? OFFSET ?", [*args, limit, offset])]
    held = {r["id"]: r for r in store._all(f"SELECT runs.id, created_utc, module, kind, status, project_name, duration_s, versions_json, numbers_json, error_json, EXISTS(SELECT 1 FROM run_designs d WHERE d.run_id=runs.id) whole "
                                           f"{FROM} WHERE runs.id IN ({','.join('?' * len(ids_))})", ids_)} if ids_ else {}
    rows = [held[i] for i in ids_ if i in held]
    tags = store.tags_of([r["id"] for r in rows])
    all_runs = store._all("SELECT module, COUNT(*) n FROM runs GROUP BY module")
    return {"rows": [_row(r, tags.get(r["id"], [])) for r in rows], "total": total, "offset": offset, "limit": limit, "unread": left, "count": sum(r["n"] for r in all_runs),
            "modules": sorted(({"id": r["module"], "label": title(r["module"]), "runs": r["n"]} for r in all_runs), key=lambda m: m["label"]),
            "projects": [r["project_name"] for r in store._all("SELECT project_name, MAX(id) m FROM runs WHERE project_name IS NOT NULL GROUP BY project_name ORDER BY m DESC LIMIT 200")],
            "tags": [{"tag": r["tag"], "runs": r["n"]} for r in store._all("SELECT tag, COUNT(*) n FROM tags GROUP BY tag ORDER BY tag COLLATE NOCASE")]}


def named(versions: dict) -> dict:
    """The versions of a run as the page shows them: the history keeps this app's own under the name of its engine package."""
    own = __name__.partition(".")[0]
    return {"app" if k == own else k: v for k, v in versions.items()}


def _row(r: Any, tags: list[str]) -> dict:
    n = json.loads(r["numbers_json"]) if r["numbers_json"] else {}
    v = named(json.loads(r["versions_json"]))
    return {"id": r["id"], "created_utc": r["created_utc"], "module": r["module"], "type": title(r["module"]), "kind": r["kind"], "status": r["status"], "project": r["project_name"], "duration_s": r["duration_s"], "whole": bool(r["whole"]), "tags": tags,
            "inputs": n.get("inputs") or [], "results": C.key_results(r["module"], n.get("results") or {}), "versions": v, "error": (json.loads(r["error_json"]) or {}).get("message") if r["error_json"] else None}


# ----------------------------------------------------------------------------- one run

def details(store: Any, run_id: int, project: Any = None) -> dict:
    """Everything about one run, and how its design differs from the open project's."""
    try:
        run = store.get(run_id)
    except KeyError:
        raise ExploreError("NO_RUN", f"the history has no run {run_id}", "it may have been deleted", field="run_id", status=404) from None
    row = _numbers(store, run, {})
    if store.runs_without_numbers(C.VERSION, 1):
        store.put_numbers([row])
    nums = row[2]
    kept = store.design_of(run_id)
    cols = columns_of(store, [kept[0]]).get(kept[0], {}) if kept else nums.get("columns") or {}
    out = {"id": run["id"], "created_utc": run["created_utc"], "module": run["module"], "type": title(run["module"]), "kind": run["kind"], "status": run["status"], "project": run["project_name"], "duration_s": run["duration_s"], "whole": kept is not None,
           "tags": store.tags_of([run_id]).get(run_id, []), "versions": named(run["versions"]), "settings": run["settings"], "warnings": run["warnings"] or [], "error": run["error"],
           "inputs": [_cell(c, x) for c, x in cols.items() if c.split(".")[0] == run["module"]], "results": [_cell(c, x) for c, x in nums["results"].items()], "key_inputs": nums["inputs"], "rerun": how_to_rerun(run)}
    if project is not None:
        reg = Registry.default()
        now = snapshot.take(project, reg)
        same_project = snapshot.is_of(project, kept[1] if kept else None, run["project_name"])
        if not kept:
            now = {"schema_version": now["schema_version"], "settings": {}, "modules": {run["module"]: now["modules"].get(run["module"], {})}}
        try:
            mine = C.of_design(now)
        except Exception:  # noqa: BLE001 - an open project with inputs that do not read yet
            mine = {}
        differ = [{**_cell(c, cols.get(c)), "now": mine.get(c)} for c in dict.fromkeys([*cols, *mine]) if cols.get(c) != mine.get(c)]
        text_same = snapshot.text(store.design(kept[0])) == snapshot.text(now) if kept else not differ
        out.update(same_project=same_project, same_design=text_same, differences=differ)
    return out


def _cell(column: str, value: Any) -> dict:
    return {"column": column, "label": C.label(column), "value": value, "kind": None if isinstance(value, str) else C.kind_of(column)}


def how_to_rerun(run: dict) -> dict:
    """Whether a run can be repeated from the table, and if not, what to do instead."""
    page = {"cfd": ("flowfield", "A flow field is worked out on its own page, with the graphics card"), "opt": ("optimize", "A study shows its search on its own page")}.get(run["module"])
    if page:
        return {"how": "page", "page": page[0], "why": page[1] + ": restore the design and start it there."}
    if (run["inputs"].get("inputs") or {}).get("plugins"):
        return {"how": "page", "page": "flight", "why": "Plugins flew along: restore the design and run the flight on its page, where the plugins are watched."}
    return {"how": "here"}


# ----------------------------------------------------------------------------- the correlogram

def _chosen(store: Any, f: dict) -> list[Any]:
    where, args = _where(f)
    return store._all(f"SELECT runs.id, created_utc, module, status, design, numbers_json {FROM} LEFT JOIN run_designs d ON d.run_id=runs.id WHERE {where} AND numbers_json IS NOT NULL ORDER BY runs.id DESC LIMIT ?", [*args, MATRIX_MAX])


def _values(store: Any, rows: list[Any]) -> list[dict]:
    designs = columns_of(store, sorted({r["design"] for r in rows if r["design"]}))
    out = []
    for r in rows:
        n = json.loads(r["numbers_json"])
        out.append((designs.get(r["design"]) or n.get("columns") or {}, n["results"]))
    return out


def axes(store: Any, f: dict) -> dict:
    """The numbers that an axis can show: those that differ between the runs first, then those that never change."""
    left = read_new(store)
    rows = _chosen(store, f)
    seen: dict[str, dict] = {}
    for given, got in _values(store, rows):
        for group, part in (("Input", given), ("Result", got)):
            for c, x in part.items():
                if isinstance(x, str):
                    continue
                e = seen.setdefault(c, {"group": group, "n": 0, "lo": x, "hi": x, "values": set()})
                e["n"] += 1
                if len(e["values"]) < MANY:
                    e["values"].add(x)
                e["lo"], e["hi"] = min(e["lo"], x), max(e["hi"], x)
    cols = [{"column": c, "label": C.label(c), "kind": C.kind_of(c), "group": e["group"], "runs": e["n"], "differs": e["hi"] != e["lo"], "values": len(e["values"])} for c, e in seen.items()]
    cols.sort(key=lambda c: (c["group"] != "Result", not c["differs"], c["label"].lower()))
    return {"columns": cols, "runs": len(rows), "unread": left, "suggested": suggested(cols, f.get("module"))}


def suggested(cols: list[dict], module: str | None) -> list[str]:
    """Two inputs and two results that differ, for a first picture: those that took the most different values, of the chosen type of run first."""
    own = [f"{m}.{p}" for m, ps in C.RESULTS.items() for p in ps]
    kept = module or ("flight" if any(c["column"].startswith("flight.") and c["differs"] for c in cols) else None)

    def rank(c: dict) -> tuple:
        return (c["group"] == "Result" and c["column"].split(".")[0] != kept, -c["values"], -c["runs"], own.index(c["column"]) if c["column"] in own else 999, c["column"])
    r, i = (sorted((c for c in cols if c["group"] == g and c["differs"]), key=rank) for g in ("Result", "Input"))
    return [c["column"] for c in (*i[:2], *r[:2])]


def matrix(store: Any, f: dict, wanted: list[str]) -> dict:
    if not wanted or len(wanted) > MATRIX_COLUMNS:
        raise ExploreError("TOO_MANY_COLUMNS" if wanted else "NO_COLUMNS", f"choose one to {MATRIX_COLUMNS} numbers", field="columns")
    if len(set(wanted)) != len(wanted):
        raise ExploreError("TWICE", "a number is chosen twice", field="columns")
    read_new(store)
    rows = _chosen(store, f)
    vals = _values(store, rows)
    out = []
    for c in wanted:
        got = [a.get(c, b.get(c)) for a, b in vals]
        if all(x is None or isinstance(x, str) for x in got):
            raise ExploreError("UNKNOWN_COLUMN", f"no run on show has a number {c[:80]!r}", "the filter may have left out the runs that do", "choose another number", "columns")
        out.append({"column": c, "label": C.label(c), "kind": C.kind_of(c), "values": [None if isinstance(x, str) else x for x in got]})
    return {"runs": [r["id"] for r in rows], "modules": [r["module"] for r in rows], "columns": out, "pairs": pairs([c["values"] for c in out])}


def pairs(cols: list[list]) -> list[dict]:
    """How closely every two of the numbers go together: Pearson's r over the runs that have both, None where one of them does not vary or fewer than three runs do."""
    import numpy as np
    a = [np.array([np.nan if x is None else float(x) for x in c]) for c in cols]
    out = []
    for i in range(len(a)):
        for k in range(i + 1, len(a)):
            both = np.isfinite(a[i]) & np.isfinite(a[k])
            x, y, r = a[i][both], a[k][both], None
            if len(x) >= 3 and x.max() > x.min() and y.max() > y.min():
                x, y = (x - x.mean()) / np.ptp(x), (y - y.mean()) / np.ptp(y)
                r = float(max(-1.0, min(1.0, np.sum(x * y) / np.sqrt(np.sum(x * x) * np.sum(y * y)))))
            out.append({"a": i, "b": k, "runs": int(len(x)), "r": r})
    return out


# ----------------------------------------------------------------------------- tags, deleting, CSV

def check_tag(tag: Any) -> str:
    t = " ".join(str(tag).split()) if isinstance(tag, str) else ""
    if not _TAG.match(t):
        raise ExploreError("BAD_TAG", f"a tag is 1 to {TAG_MAX} characters without a comma", field="tag")
    return t


def ids(raw: Any) -> list[int]:
    if not isinstance(raw, list) or not raw or len(raw) > MATRIX_MAX or not all(isinstance(i, int) and not isinstance(i, bool) and i > 0 for i in raw):
        raise ExploreError("BAD_RUNS", "runs must be a list of run numbers", field="runs")
    return list(dict.fromkeys(raw))


def existing(store: Any, raw: Any) -> list[int]:
    want = ids(raw)
    have = {r["id"] for r in store.list_ids(want)}
    if gone := [i for i in want if i not in have]:
        raise ExploreError("NO_RUN", f"the history has no run {gone[0]}", "it may have been deleted", field="runs", status=404)
    return want


def set_tags(store: Any, raw: Any, add: Any = None, remove: Any = None) -> dict:
    runs = existing(store, raw)
    a, r = [check_tag(t) for t in add or []], [check_tag(t) for t in remove or []]
    now = store.tags_of(runs)
    if any(len({*now.get(i, []), *a} - set(r)) > TAGS_MAX for i in runs):
        raise ExploreError("TOO_MANY_TAGS", f"a run has at most {TAGS_MAX} tags", field="tag")
    store.tag(runs, a, r)
    return {"tags": {str(i): t for i, t in {**{i: [] for i in runs}, **store.tags_of(runs)}.items()}}


def to_csv(store: Any, f: dict) -> str:
    """The runs on show, one per line, with every number that is not the same in all of them and all their results. SI units, named in the header."""
    from ..batch import _safe, unit_of_key
    rows, vals = _chosen(store, f), []
    vals = _values(store, rows)
    meta = {r["id"]: r for part in _parts([r["id"] for r in rows]) for r in store._all(f"SELECT id, project_name, kind, duration_s, versions_json FROM runs WHERE id IN ({','.join('?' * len(part))})", part)}
    tags = store.tags_of([r["id"] for r in rows])
    seen: dict[str, set] = {}
    for a, _ in vals:
        for c, x in a.items():
            s = seen.setdefault(c, set())
            if len(s) < 2:
                s.add(x)
    n = len(vals)
    counted = {c: sum(c in a for a, _ in vals) for c, s in seen.items() if len(s) < 2}
    given = [c for c, s in seen.items() if len(s) > 1 or counted[c] < n]
    got = list(dict.fromkeys(c for _, b in vals for c in b))

    def head(c: str) -> str:
        u = unit_of_key(re.sub(r"\[\d+\]", "", c).split(".")[-1])
        return f"{c} [{u[0]}]" if u and u[0] else c
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["run", "date_utc", "type", "kind", "status", "project", "tags", "duration [s]", "versions", *map(head, given), *map(head, got)])
    for r, (a, b) in zip(rows, vals):
        m = meta[r["id"]]
        w.writerow([r["id"], r["created_utc"], r["module"], m["kind"], r["status"], _safe(m["project_name"]), _safe(" | ".join(tags.get(r["id"], []))), m["duration_s"], "; ".join(f"{k} {v}" for k, v in json.loads(m["versions_json"]).items()),
                    *(_safe(a.get(c)) if isinstance(a.get(c), str) or a.get(c) is None else repr(a[c]) for c in given), *("" if b.get(c) is None else repr(b[c]) for c in got)])
    return out.getvalue()


def _parts(x: list, n: int = 900) -> list[list]:
    return [x[i:i + n] for i in range(0, len(x), n)]
