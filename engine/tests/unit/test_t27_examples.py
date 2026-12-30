"""T27: the two example engines, their tutorials and what they were made from (SH-09)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from rocketstudio import examples
from rocketstudio.io import project_file

ROOT = Path(__file__).resolve().parents[3]
IDS = ("liquid-lox-rp1-pressure-fed", "liquid-lm-ascent-class")


def entry(eid):
    return next(e for e in examples.index()["examples"] if e["id"] == eid)


@pytest.mark.parametrize("eid", IDS)
def test_a_file_of_inputs_with_its_sources(eid):
    e, p = entry(eid), project_file.loads(examples.text_of(eid)[1])
    assert set(p.modules) == {"liquid", "nozzle"} == set(e["modules"]) and not p.results
    assert p.modules["nozzle"].inputs["engine"]["source"] == "liquid" and not p.modules["nozzle"].inputs.get("gas")
    assert e["sources"] and all(s and "\\" not in s for s in e["sources"]) and len(e["drawing"]) > 0


@pytest.mark.parametrize("eid", IDS)
def test_its_tutorial_leads_through_the_pages(eid):
    t = {x["id"]: x for x in json.loads((ROOT / "data" / "help" / "tutorials.json").read_text(encoding="utf-8"))["tutorials"]}[entry(eid)["tutorial"]]
    assert t["example"] == eid and len(t["steps"]) >= 4 and {s["page"] for s in t["steps"]} >= {"liquid", "nozzle"}


def test_the_lunar_module_class_engine_uses_the_published_design_point():
    d = project_file.loads(examples.text_of(IDS[1])[1]).modules["liquid"].inputs
    # Apollo Operations Handbook, LM: 3,500 lbf, 120 psia, mixture ratio 1.6, area ratio 45.6
    assert d["target"]["value"] == pytest.approx(3500 * 4.4482216152605, rel=1e-5) and d["operating"]["pc_Pa"] == pytest.approx(120 * 6894.757, rel=1e-5)
    assert d["operating"]["of"] == 1.6 and d["operating"]["eps"] == 45.6 and d["operating"]["ambient_p_Pa"] == 0


def test_the_files_are_what_their_script_writes():
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "t27" / "make_examples.py"), "--check"], capture_output=True, text=True, encoding="utf-8", cwd=ROOT, timeout=300)
    assert p.returncode == 0, p.stdout + p.stderr
