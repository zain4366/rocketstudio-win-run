"""T11: the rocket in a project (modules.design.inputs): canonical round trip and the stale graph."""

from __future__ import annotations

import copy
import importlib
import sys
from pathlib import Path

from rocketstudio.core import pipeline, state
from rocketstudio.core.modules import PROVIDERS, Registry, SolverOutput
from rocketstudio.core.schema import ModuleData, new_project
from rocketstudio.design import module as dmod, ork
from rocketstudio.io import project_file

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_design_ork_presets import ork_bytes  # noqa: E402


def _design():
    d = ork.import_ork(ork_bytes(), "test.ork")
    return {k: d[k] for k in ("schema", "rocket", "configurations", "source")}


def test_DES_01_project_roundtrip_byte_identical():
    p = new_project("t11", created_utc="2026-11-15T00:00:00Z")
    p.modules["design"] = ModuleData(inputs=_design())
    a = project_file.dumps(p)
    assert project_file.dumps(project_file.loads(a)) == a
    assert project_file.loads(a).modules["design"].inputs["rocket"]["name"] == "Test rocket"


def test_SH_06_design_change_marks_dependents_stale():
    reg = Registry()
    for mod in PROVIDERS:
        importlib.import_module(mod).register(reg)
    dmod.register(reg)
    for mid in ("aero", "recovery", "flight"):
        reg.register_solver(mid, lambda i, up, s, c: SolverOutput(values={}), None, None)
    p = new_project("t11")
    p.modules["design"] = ModuleData(inputs=_design())
    for mid in ("aero", "recovery", "flight"):
        p.modules[mid] = ModuleData(inputs={})
    pipeline.solve(p, "flight", registry=reg)
    assert all(state.status(p, m, reg) == "solved" for m in ("design", "aero", "recovery", "flight"))
    assert p.results["design"].values["structure"]["mass_kg"] > 0
    inp = copy.deepcopy(p.modules["design"].inputs)
    inp["rocket"]["children"][0]["children"][1]["length_m"] = 0.35
    p.modules["design"] = ModuleData(inputs=inp)
    assert {m: state.status(p, m, reg) for m in ("aero", "recovery", "flight")} == {"aero": "stale", "recovery": "stale", "flight": "stale"}
