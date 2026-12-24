"""SH-03 / SH-12: project file schema v1 and canonical writer (PLAN 8.12).

PLAN 8.12: UTF-8 JSON, schema_version 1, 2-space indent, schema key order, numbers written with
the shortest round-trip repr, cached results in a separate top-level `results` block; save ->
open -> save is byte-identical.

The five files in engine/tests/data/projects/ were written by hand to that specification (not
by the writer), so "open -> save equals the file" checks the writer against the rule, and
"save -> open -> save" checks that it is stable.
"""

import json
import math
from pathlib import Path

import pytest

from rocketstudio.core import schema
from rocketstudio.io import project_file

PROJECTS = sorted((Path(__file__).resolve().parents[1] / "data" / "projects").glob("*.rocketstudio"))


def test_SH_03_five_fixture_projects():
    assert len(PROJECTS) >= 5


@pytest.mark.parametrize("path", PROJECTS, ids=[p.stem for p in PROJECTS])
def test_SH_03_open_save_byte_identical(path, tmp_path):
    raw = path.read_bytes()
    proj = project_file.load(path)
    out = tmp_path / path.name
    project_file.save(proj, out)
    assert out.read_bytes() == raw
    again = project_file.load(out)
    out2 = tmp_path / ("2_" + path.name)
    project_file.save(again, out2)
    assert out2.read_bytes() == raw


@pytest.mark.parametrize("path", PROJECTS, ids=[p.stem for p in PROJECTS])
def test_SH_12_canonical_layout(path):
    text = path.read_text(encoding="utf-8")
    assert text.endswith("}\n") and "\r" not in text and "\t" not in text
    doc = json.loads(text)
    assert list(doc) == ["schema_version", "project", "settings", "modules", "results"]
    assert doc["schema_version"] == 1
    for line in text.splitlines():
        indent = len(line) - len(line.lstrip(" "))
        assert indent % 2 == 0 and not line.endswith(" ")


def test_SH_12_numbers_round_trip_exactly(tmp_path):
    edge = [0.1, 1e-300, 5e-324, 1.7976931348623157e308, -0.0, 2.5e-05, 1e16, 123456789012345678,
            math.pi, 1 / 3]
    proj = schema.new_project("edge", created_utc="2026-11-10T00:00:00.000Z")
    proj.modules["zz_future"] = schema.ModuleData(inputs={"values": edge})
    p = tmp_path / "edge.rocketstudio"
    project_file.save(proj, p)
    back = project_file.load(p).modules["zz_future"].inputs["values"]
    assert [repr(x) for x in back] == [repr(x) for x in edge]
    assert math.copysign(1.0, back[4]) == -1.0


def test_SH_12_non_finite_numbers_refused(tmp_path):
    proj = schema.new_project("bad", created_utc="2026-11-10T00:00:00.000Z")
    proj.modules["zz_future"] = schema.ModuleData(inputs={"x": math.nan})
    with pytest.raises(project_file.ProjectFileError) as e:
        project_file.save(proj, tmp_path / "bad.rocketstudio")
    assert e.value.code == "NON_FINITE"


def test_SH_03_schema_key_order_for_registered_module(tmp_path):
    """Inputs of a registered module are written in its schema order whatever order they came in."""
    proj = schema.new_project("order", created_utc="2026-11-10T00:00:00.000Z")
    proj.modules["thermo"] = schema.ModuleData(inputs={
        "model": "shifting", "eps": 20, "pc_Pa": 7e6, "of": 2.6,
        "propellants": {"oxidizer": [{"name": "O2(L)", "T_K": 90.17}], "fuel": [{"name": "RP-1"}]}})
    text = project_file.dumps(proj)
    inputs = json.loads(text)["modules"]["thermo"]["inputs"]
    assert list(inputs) == ["propellants", "of", "pc_Pa", "eps", "pe_Pa", "model", "ambient_p_Pa",
                            "options"]
    assert list(inputs["propellants"]) == ["fuel", "oxidizer"]
    assert inputs["eps"] == 20.0 and isinstance(inputs["eps"], float)
    assert project_file.dumps(project_file.loads(text)) == text


def test_SH_03_module_and_result_order_follows_pipeline(tmp_path):
    proj = schema.new_project("o", created_utc="2026-11-10T00:00:00.000Z")
    for m in ("structures", "zz_future", "flight", "solid"):
        proj.modules[m] = schema.ModuleData(inputs={})
    doc = json.loads(project_file.dumps(proj))
    assert list(doc["modules"]) == ["solid", "flight", "structures", "zz_future"]


@pytest.mark.parametrize("text,code", [
    ("not json", "BAD_JSON"),
    ("[]", "BAD_SCHEMA"),
    ('{"project": {"name": "x", "created_utc": "t"}}', "NO_SCHEMA_VERSION"),
    ('{"schema_version": 2, "project": {"name": "x", "created_utc": "t"}}', "NEWER_SCHEMA"),
    ('{"schema_version": 1, "project": {"name": "x", "created_utc": "t"}, "bogus": 1}', "BAD_SCHEMA"),
])
def test_SH_03_bad_files(text, code):
    with pytest.raises(project_file.ProjectFileError) as e:
        project_file.loads(text)
    assert e.value.code == code
    assert e.value.as_dict()["message"]


def test_SH_03_atomic_save_keeps_old_file_on_error(tmp_path):
    p = tmp_path / "keep.rocketstudio"
    good = schema.new_project("keep", created_utc="2026-11-10T00:00:00.000Z")
    project_file.save(good, p)
    before = p.read_bytes()
    bad = schema.new_project("keep", created_utc="2026-11-10T00:00:00.000Z")
    bad.modules["zz_future"] = schema.ModuleData(inputs={"x": math.inf})
    with pytest.raises(project_file.ProjectFileError):
        project_file.save(bad, p)
    assert p.read_bytes() == before
    assert [x.name for x in tmp_path.iterdir()] == ["keep.rocketstudio"]
