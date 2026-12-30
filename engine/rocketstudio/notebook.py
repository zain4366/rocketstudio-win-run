"""The engine in a notebook (API-02; T25, ADR-025 decision 14): results as pandas tables and plots with units on their axes.

    from rocketstudio import notebook as rs
    p = rs.example("l1-generic-h")                     # or rs.open_project("my.rocketstudio")
    p.solve()                                          # every module that needs it; a table of what happened
    p.table("flight.summary")                          # value and unit of every number
    p.series("flight")                                 # the flight against time, one column per quantity
    p.plot("flight", "altitude", "speed")              # a matplotlib figure
    p["environment.rail.length_m"] = 3.0               # an input, by its path
    p.study({"environment.rail.length_m": [1, 2, 3]})  # a parameter study (rocketstudio.batch)
    p.report("full_review", "review.html")             # any report of the app, as .pdf or .html

It solves in the notebook's own process with the functions the app uses, so the numbers are the app's. pandas (BSD-3-Clause) is not part of
the app: `pip install -r engine/requirements-notebook.txt` puts it beside the engine. Nothing here opens a network connection.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any, Iterable

from . import batch
from .desk import Desk

# the curves of a module: {name: path of the dict or list of equally long lists}, the first is what series(module) gives
SERIES: dict[str, dict[str, str]] = {
    "flight": {"time": "series.vars"},
    "solid": {"time": "nominal.curves", "burnback": "geometry.burnback"},
    "hybrid": {"time": "nominal.curves"},
    "liquid": {"wall": "contour", "heat": "cooling.flux.curves", "jacket": "cooling.jacket.curves"},
    "nozzle": {"wall": "contour", "profile": "profile", "altitude": "altitude"},
    "aero": {"drag": "drag.power_off", "drag_burning": "drag.power_on"},
    "environment": {"profile": "profile"},
    "recovery": {"descent": "descent.trajectory", "ascent": "ascent.trajectory"},
    "structures": {"worst": "worst"},
    "mc": {"runs": "runs.out", "inputs": "runs.sample"},
}


class NotebookError(batch.BatchError):
    pass


def _pandas() -> Any:
    """By its name at run time: an `import` statement would make pandas a library the app has to ship (the sidecar's spec, verify_T18 I2), and
    this module is not in the app (ADR-025 decision 14)."""
    try:
        return importlib.import_module("pandas")
    except ImportError:
        raise NotebookError("NO_PANDAS", "pandas is not installed here", "", "pip install -r engine/requirements-notebook.txt") from None


def open_project(path: str | Path, user_dir: str | Path | None = None) -> "Project":
    p = Path(path)
    return Project(p.read_text(encoding="utf-8"), p.name, user_dir)


def example(name: str) -> "Project":
    """One of the app's example projects (rs.examples() lists them)."""
    from . import examples as ex
    filename, text = ex.text_of(name)
    return Project(text, filename)


def examples() -> Any:
    from . import examples as ex
    return _pandas().DataFrame(ex.listing()).set_index("id")[["title", "difficulty", "description"]]


class Project:
    """A copy of a project in memory. The file it came from changes only with save()."""

    def __init__(self, text: str, name: str = "", user_dir: str | Path | None = None):
        from .core.appinfo import user_data_dir
        self.desk = Desk(text, name, user_dir or user_data_dir())

    # -------------------------------------------------------------------------------- inputs and solving
    @property
    def name(self) -> str:
        return self.desk.session.status()["name"]

    def __repr__(self) -> str:
        st = {m: x["status"] for m, x in self.desk.session.status()["modules"].items()}
        return f"<Project {self.name!r}: " + ", ".join(f"{m} {s}" for m, s in st.items()) + ">"

    def modules(self) -> Any:
        """The state of every module."""
        return _pandas().DataFrame([{"module": m, "title": x["title"], "state": x["status"]} for m, x in self.desk.session.status()["modules"].items()]).set_index("module")

    def solve(self, module: str = "all") -> Any:
        """Solve; one row per module solved. A module that fails raises, with the app's own message."""
        from .plugins import host
        with host.as_user():                                            # plugins the user trusted in the app, and only those
            outs = self.desk.solve(module)
        bad = next((o for o in outs if o["status"] == "failed"), None)
        if bad:
            raise NotebookError(bad["error"]["code"], f"{bad['module']}: {bad['error']['message']}", bad["error"].get("field") or "", bad["error"].get("fix") or "")
        return _pandas().DataFrame([{"module": o["module"], "status": o["status"], "seconds": o["duration_s"]} for o in outs], columns=["module", "status", "seconds"]).set_index("module")

    def inputs(self, module: str | None = None) -> Any:
        """Every input a path can name, with its value and unit."""
        rows = [x for x in batch.inputs(self.desk.session.document_copy()) if module is None or x["column"].startswith(module + ".")]
        return _pandas().DataFrame(rows, columns=["column", "value", "unit"]).set_index("column")

    def __getitem__(self, path: str) -> Any:
        """An input or a result by its path: an input first, then the solved value."""
        proj = self.desk.session.document_copy()
        try:
            c = batch.column(proj, path)
        except batch.BatchError:
            return self.value(path)
        return batch._get(batch._view(proj, c), c.path)[0]

    def __setitem__(self, path: str, value: Any) -> None:
        """Set an input; "[unit]" after the path gives the unit of the value: p["environment.rail.length_m [ft]"] = 10."""
        proj = self.desk.session.document_copy()
        c = batch.column(proj, path)
        batch.set_value(proj, c, value)
        self.desk.session.set_inputs(c.module, inputs=proj.modules[c.module].inputs)

    # -------------------------------------------------------------------------------- results
    def _values(self, module: str) -> dict:
        r = self.desk.session.document_copy().results.get(module)
        if r is None or r.status != "solved":
            raise NotebookError("NOT_SOLVED", f"{module} is not solved", module, f"p.solve({module!r}) first")
        return r.values

    def value(self, path: str) -> Any:
        """One result, exactly as the solver gave it (SI)."""
        mod, _, rest = path.partition(".")
        v, known = batch._get(self._values(mod), batch.split(rest)) if rest else (self._values(mod), True)
        if not known:
            raise NotebookError("NO_SUCH_VALUE", f"no result {path!r}", path, "p.table(module) lists what there is")
        return v

    def table(self, path: str) -> Any:
        """Numbers and words of a group of results: one row each with its unit. A list of records becomes a table with a row per record."""
        pd = _pandas()
        v = self.value(path)
        if isinstance(v, list):
            if not v or not isinstance(v[0], dict):
                raise NotebookError("NOT_A_TABLE", f"{path!r} is a list of numbers", path, "p.series(module) gives curves")
            keys = list(dict.fromkeys(k for r in v for k, x in r.items() if not isinstance(x, (dict, list))))
            return pd.DataFrame([{k: r.get(k) for k in keys} for r in v], columns=keys)
        rows: list[dict] = []

        def walk(x: Any, name: str) -> None:
            for k, y in x.items():
                full = f"{name}.{k}" if name else str(k)
                if isinstance(y, dict):
                    walk(y, full)
                elif not isinstance(y, list):
                    u = batch.unit_of_key(str(k))
                    rows.append({"name": full, "value": y, "unit": u[0] if u else ""})
        if not isinstance(v, dict):
            raise NotebookError("NOT_A_TABLE", f"{path!r} is one value", path, f"p.value({path!r}) gives it")
        walk(v, "")
        df = pd.DataFrame(rows, columns=["name", "value", "unit"], dtype=object).set_index("name")
        return df

    def series(self, module: str, which: str | None = None) -> Any:
        """Curves as a table, one column per quantity; the flight's index is the time. Units are in .attrs["units"]."""
        pd = _pandas()
        known = SERIES.get(module)
        if not known:
            raise NotebookError("NO_CURVES", f"{module} has no curves", module, "modules with curves: " + ", ".join(SERIES))
        name = which or next(iter(known))
        if name not in known:
            raise NotebookError("NO_CURVES", f"{module} has no curves {name!r}", module, "there are: " + ", ".join(known))
        src = {k: x for k, x in self.value(f"{module}.{known[name]}").items() if isinstance(x, list) and not (x and isinstance(x[0], (dict, list)))}
        if module == "flight":
            src = {"t": self.value("flight.series.t"), **src}
        n = max((len(x) for x in src.values()), default=0)
        df = pd.DataFrame({k: x for k, x in src.items() if len(x) == n})
        units = {k: (batch.unit_of_key(k) or ("",))[0] for k in df.columns}
        labels = {}
        if module == "flight":
            for c in self.value("flight.catalogue"):
                units[c["id"]], labels[c["id"]] = c.get("unit") or "", c.get("label") or c["id"]
        df.attrs.update(units={k: units[k] for k in df.columns}, labels=labels, module=module)
        first = next((k for k in ("t", "t_s") if k in df.columns), None)
        return df.set_index(first) if first else df

    # -------------------------------------------------------------------------------- plots, studies, reports
    def plot(self, module: str, *columns: str, x: str | None = None, which: str | None = None, ax: Any = None) -> Any:
        """Curves of one module over each other (one axis each when their units differ); the matplotlib axes."""
        import matplotlib.pyplot as plt
        df = self.series(module, which)
        cols = list(columns) or [df.columns[0]]
        gone = [c for c in (*cols, *([x] if x else [])) if c not in df.columns]
        if gone:
            raise NotebookError("NO_SUCH_COLUMN", f"no column {gone[0]!r}", gone[0], "there are: " + ", ".join(df.columns))
        units, labels = df.attrs["units"], df.attrs["labels"]

        def title(c: str) -> str:
            return labels.get(c, c) + (f" ({units[c]})" if units.get(c) else "")
        by_unit: dict[str, list[str]] = {}
        for c in cols:
            by_unit.setdefault(units.get(c, ""), []).append(c)
        axes = [ax] if ax is not None and len(by_unit) == 1 else list(plt.subplots(len(by_unit), 1, sharex=True, squeeze=False, figsize=(8, 2.6 * len(by_unit) + 0.8))[1][:, 0])
        xs = df[x] if x else df.index
        for a, group in zip(axes, by_unit.values()):
            for c in group:
                a.plot(xs, df[c], label=labels.get(c, c))
            a.set_ylabel(title(group[0]) if len(group) == 1 else units.get(group[0], ""))
            a.grid(True, alpha=0.3)
            if len(group) > 1:
                a.legend()
        axes[-1].set_xlabel(title(x) if x else (f"{labels.get(df.index.name, 'Time')} ({units.get(df.index.name) or 's'})" if df.index.name else ""))
        return axes[0] if len(axes) == 1 else axes

    def study(self, cases: Any, outputs: Iterable[str] | None = None, workers: int = 1) -> Any:
        """A parameter study: a DataFrame or a list of dicts (a row per case), or {path: values} for one input after another in step.
        The project itself is not changed. A case that fails has its reason in the column "error"."""
        pd = _pandas()
        if isinstance(cases, dict):
            cases = pd.DataFrame(cases)
        rows = cases.to_dict("records") if hasattr(cases, "to_dict") else list(cases)
        rows = [{k: (None if v is None or v != v else v) for k, v in r.items()} for r in rows]
        from .plugins import host
        with host.as_user():
            t = batch.run(self.desk.session.document_copy(), rows, list(outputs) if outputs else None, workers=workers)
        return pd.DataFrame([{**({"case": r["case"]} if any(x["case"] for x in t.rows) else {}), **r["inputs"], **{o: r["outputs"].get(o) for o in t.outputs}, "status": r["status"], "error": r["error"]} for r in t.rows])

    def report(self, kind: str, path: str | Path, **options: Any) -> Path:
        """Write a report of the app (RPT-01, RPT-05): .html or .pdf by the ending."""
        p = Path(path)
        if p.suffix.lower() not in (".pdf", ".html"):
            raise NotebookError("BAD_ENDING", f"{p.name}: a report is a .pdf or an .html file", str(path))
        r = self.desk.report(kind, {**options, "html": p.suffix.lower() == ".html"})
        p.write_bytes(r["html"].encode("utf-8") if p.suffix.lower() == ".html" else r["pdf"])
        return p

    def save(self, path: str | Path) -> Path:
        from .io import project_file
        project_file.save(self.desk.session.document_copy(), path)
        return Path(path)
