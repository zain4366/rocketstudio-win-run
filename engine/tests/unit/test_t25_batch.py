"""T25 batch runs (API-03) and the notebook interface (API-02): a case of a study is the single solve, bit for bit; the project does not
change; a failing case says why and the rest run; a header nobody knows stops the run; the example notebooks run and their tables hold the
results themselves."""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys

import pytest

import t25_helpers as T
from rocketstudio import batch
from rocketstudio import notebook as rs
from rocketstudio.core import pipeline
from rocketstudio.io import project_file

EXAMPLE = T.ROOT / "examples" / "l1-generic-h.rocketstudio"
NOTEBOOKS = sorted((T.ROOT / "docs" / "notebooks").glob("*.ipynb"))


@pytest.fixture()
def project():
    return project_file.load(EXAMPLE)


def _single(project, **changes):
    p = project.model_copy(deep=True)
    for path, v in changes.items():
        batch.set_value(p, path, v)
    assert pipeline.solve(p, "flight", store=None, use_cache=False)[-1].status == "solved"
    return p.results["flight"].values["summary"]


CSV = """case,environment.rail.length_m [ft],design.Fins.span_m [mm],environment.wind.levels[0].speed_m_s
first,6,,
second,,55,5
broken,-1,,
third,10,60,1.5
"""


def test_a_case_is_the_single_solve(project):
    before = project_file.dumps(project)
    t = batch.run(project, batch.read(CSV), ["flight.summary.apogee_agl_m", "flight.summary.max_q_Pa", "design.length_m"])
    assert project_file.dumps(project) == before
    assert [r["case"] for r in t.rows] == ["first", "second", "broken", "third"] and [r["status"] for r in t.rows] == ["ok", "ok", "failed", "ok"]
    assert "rail.length_m" in t.rows[2]["error"] and t.rows[2]["outputs"] == {}
    from rocketstudio.units import to_si
    for row, ch in ((0, {"environment.rail.length_m": to_si(6.0, "ft", "length")}), (1, {"design.Fins.span_m": 0.055, "environment.wind.levels[0].speed_m_s": 5.0}),
                    (3, {"environment.rail.length_m": to_si(10.0, "ft", "length"), "design.Fins.span_m": 0.06, "environment.wind.levels[0].speed_m_s": 1.5})):
        s = _single(project, **ch)
        assert t.rows[row]["outputs"]["flight.summary.apogee_agl_m"] == s["apogee_agl_m"] and t.rows[row]["outputs"]["flight.summary.max_q_Pa"] == s["max_q_Pa"]
    back = list(csv.reader(io.StringIO(t.csv())))
    assert back[0] == ["case", "environment.rail.length_m [ft]", "design.Fins.span_m [mm]", "environment.wind.levels[0].speed_m_s", "flight.summary.apogee_agl_m [m]", "flight.summary.max_q_Pa [Pa]",
                       "design.length_m [m]", "status", "error"]
    assert [float(x[4]) for x in back[1:] if x[4]] == [r["outputs"]["flight.summary.apogee_agl_m"] for r in t.rows if r["status"] == "ok"]


@pytest.mark.parametrize("name,code", [("nope.rail.length_m", "UNKNOWN_COLUMN"), ("environment.rail.nope_m", "UNKNOWN_COLUMN"), ("environment.wind.levels[9].speed_m_s", "UNKNOWN_COLUMN"), ("design.Nobody.span_m", "UNKNOWN_COLUMN"),
                                       ("environment.rail.length_m [kg]", "BAD_UNIT"), ("aero.condition.mach [m]", "NO_UNIT"), ("environment", "UNKNOWN_COLUMN"), ("environment.rail..length_m", "BAD_COLUMN")])
def test_a_column_nobody_knows_stops_the_run(project, name, code):
    seen = []
    with pytest.raises(batch.BatchError) as e:
        batch.run(project, [{name: "1"}], ["flight.summary.apogee_agl_m"], lambda *a: seen.append(a))
    assert e.value.code == code and not seen


def test_values_keep_their_type_and_unit(project):
    for path, text, want in (("flight.failure.enabled", "no", False), ("flight.engine", "3dof", "3dof"), ("environment.rail.inclination_deg [rad]", "1.5", 85.94366926962348), ("environment.rail.length_m", "2.50", 2.5),
                             ("flight.sensors.seed", "7", 7), ("environment.site.elevation_m [ft]", "1000", 304.8), ("mc.runs", "9", None)):
        p = project.model_copy(deep=True)
        if want is None:
            with pytest.raises(batch.BatchError):
                batch.set_value(p, path, text)
            continue
        batch.set_value(p, path, text)
        c = batch.column(p, path)
        got = batch._get(batch._view(p, c), c.path)[0]
        assert got == pytest.approx(want, rel=1e-15) and type(got) is type(want), path
        assert project.modules[c.module].inputs != p.modules[c.module].inputs
    for path, text in (("flight.failure.enabled", "maybe"), ("environment.rail.length_m", "two"), ("environment.rail.length_m", "nan"), ("environment.rail", "1")):
        with pytest.raises(batch.BatchError):
            batch.set_value(project.model_copy(deep=True), path, text)


def test_reading_a_csv():
    assert batch.read("﻿a.b;c.d\n1;2\n;3\n\n") == [{"a.b": "1", "c.d": "2"}, {"a.b": "", "c.d": "3"}]
    assert batch.read("a.b\n1\n2\n") == [{"a.b": "1"}, {"a.b": "2"}]
    for bad, code in (("", "NO_CASES"), ("a.b,c.d\n", "NO_CASES"), ("a.b,a.b\n1,2\n", "BAD_HEADER"), ("a.b,\n1,2\n", "BAD_HEADER"), ("a.b\n1,2\n", "BAD_ROW")):
        with pytest.raises(batch.BatchError) as e:
            batch.read(bad)
        assert e.value.code == code
    t = batch.Table(["a.b"], ["x.y_m"], [{"case": "=cmd()", "inputs": {"a.b": "-1"}, "outputs": {"x.y_m": -1.5}, "status": "ok", "error": ""}])
    assert t.csv().splitlines()[1] == "'=cmd(),-1,-1.5,ok,"                  # a word cannot become a formula, a negative number stays one


def test_two_columns_for_one_input_are_refused(project):
    with pytest.raises(batch.BatchError) as e:
        batch.run(project, [{"environment.rail.length_m": "1", "environment.rail.length_m [ft]": "3"}])
    assert e.value.code == "SAME_INPUT_TWICE"


def test_the_command_line_writes_the_same_table(project, tmp_path):
    (tmp_path / "cases.csv").write_text(CSV, encoding="utf-8")
    out = tmp_path / "out.csv"
    before = EXAMPLE.read_bytes()
    r = subprocess.run([sys.executable, "-m", "rocketstudio", "batch", "run", str(EXAMPLE), str(tmp_path / "cases.csv"), "--out", str(out), "--results", "flight.summary.apogee_agl_m", "--jobs", "2", "--json"],
                       capture_output=True, text=True, timeout=300, cwd=T.ROOT / "engine", env={**__import__("os").environ, "ROCKETSTUDIO_USER_DATA": str(tmp_path / "user")})
    assert r.returncode == 1 and json.loads(r.stdout)["failed"] == 1, r.stdout + r.stderr          # one case is meant to fail
    assert out.read_text(encoding="utf-8").replace("\r\n", "\n") == batch.run(project, batch.read(CSV), ["flight.summary.apogee_agl_m"]).csv().replace("\r\n", "\n")
    assert EXAMPLE.read_bytes() == before
    r = subprocess.run([sys.executable, "-m", "rocketstudio", "batch", "run", str(EXAMPLE), str(tmp_path / "cases.csv"), "--out", str(EXAMPLE), "--json"], capture_output=True, text=True, timeout=60, cwd=T.ROOT / "engine")
    assert r.returncode == 2 and json.loads(r.stdout)["error"]["code"] == "SAME_FILE" and EXAMPLE.read_bytes() == before


def test_a_report_from_the_command_line(tmp_path):
    out = tmp_path / "r.html"
    r = subprocess.run([sys.executable, "-m", "rocketstudio", "report", str(EXAMPLE), "--solve", "--kind", "flight", "--out", str(out), "--json"], capture_output=True, text=True, timeout=300, cwd=T.ROOT / "engine",
                       env={**__import__("os").environ, "ROCKETSTUDIO_USER_DATA": str(tmp_path / "user")})
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["numbers"] > 50 and "Apogee" in out.read_text(encoding="utf-8")


# ================================================================================ API-02

@pytest.fixture(scope="module")
def flown():
    p = rs.example("l1-generic-h")
    p.solve()
    return p


def test_every_table_value_is_the_result(flown):
    n = 0
    for mod in ("flight", "recovery", "aero", "design"):
        values = flown._values(mod)
        table = flown.table(mod)
        for name in table.index:
            v, known = batch._get(values, name.split("."))
            assert known and (table.at[name, "value"] is v or table.at[name, "value"] == v), (mod, name)
            n += 1
    s = flown.series("flight")
    for k in s.columns:
        assert list(s[k]) == flown.value(f"flight.series.vars.{k}")
    assert n > 300 and s.index.name == "t" and s.attrs["units"]["altitude"] == "m"
    assert len(flown.table("flight.events")) == len(flown.value("flight.events"))


def test_inputs_results_and_errors(flown):
    assert flown["environment.rail.length_m"] == 1.83 and flown["flight.summary.apogee_agl_m"] == flown.value("flight.summary.apogee_agl_m")
    p = rs.example("l1-generic-h")
    p["design.Fins.span_m [mm]"] = 60
    assert p["design.Fins.span_m"] == 0.06
    for f, code in ((lambda: p.table("flight.summary"), "NOT_SOLVED"), (lambda: flown.value("flight.nope"), "NO_SUCH_VALUE"), (lambda: flown.series("flight", "nope"), "NO_CURVES"), (lambda: flown.series("design"), "NO_CURVES"),
                    (lambda: flown.plot("flight", "nope"), "NO_SUCH_COLUMN"), (lambda: flown.report("flight", "x.doc"), "BAD_ENDING"), (lambda: flown.table("flight.series.t"), "NOT_A_TABLE")):
        with pytest.raises(batch.BatchError) as e:
            f()
        assert e.value.code == code
    p["environment.rail.length_m"] = -1
    with pytest.raises(rs.NotebookError) as e:
        p.solve("flight")
    assert "rail.length_m" in str(e.value)


def test_curves_of_every_kind(flown):
    import matplotlib
    matplotlib.use("Agg")
    for mod, kinds in rs.SERIES.items():
        for k in kinds:
            if mod in ("flight", "aero", "environment", "recovery"):
                assert len(flown.series(mod, k)) > 5, (mod, k)
    assert flown.plot("flight", "altitude").get_ylabel() == "Altitude above ground (m)"
    assert len(flown.plot("flight", "altitude", "speed")) == 2


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda p: p.stem)
def test_the_example_notebooks_run(path):
    r = T.run_notebook(path)
    assert r["error"] == "" and r["cells"] >= 4


def test_there_are_three_notebooks_without_stored_output():
    assert len(NOTEBOOKS) >= 3
    for p in NOTEBOOKS:
        assert all(not c.get("outputs") for c in json.loads(p.read_text(encoding="utf-8"))["cells"])
