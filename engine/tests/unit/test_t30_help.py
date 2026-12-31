"""T30: the help of the Optimize page: every card has its calculation, every equation its reference, every method its record, and the page's words are found."""

from __future__ import annotations

import json
import re

import pytest

from rocketstudio.help import calc, content
from t30_helpers import ROOT

PAGES = ROOT / "app" / "ui" / "shell" / "js" / "pages"
FILES = ("optimize.js", "optimize_common.js", "optimize_engine.js", "optimize_sens.js")


def page_text() -> str:
    return "\n".join((PAGES / f).read_text(encoding="utf-8") for f in FILES)


def test_every_card_has_its_calculation():
    ids = set(re.findall(r'id: "(opt-[\w-]+)"', page_text())) | {f"opt-engine-{k}" for k in ("of", "eps", "pc_Pa")}
    assert len(ids) == 11 and not ids - set(calc.CALCS)
    assert {k for k in calc.CALCS if k.startswith("opt-")} == ids


def test_methods_page():
    pages = json.loads((ROOT / "data" / "help" / "methods.json").read_text(encoding="utf-8"))["pages"]
    p = next(q for q in pages if q["module"] == "optimize")
    kinds = [b["type"] for b in p["blocks"]]
    bib = content.bibliography()
    assert kinds.count("equation") >= 4 and "range" in kinds and kinds[-1] == "list" and len(p["blocks"][-1]["items"]) >= 5
    assert all(r in bib for b in p["blocks"] for r in b.get("refs", []))


@pytest.mark.parametrize("term", ["Optimiser", "Goal", "Limit", "Gradient", "Elasticity", "Local sensitivity"])
def test_glossary(term):
    g = {t["term"]: t for t in content.glossary()}
    assert len(g[term]["text"]) > 40 and g[term]["refs"]


def test_method_records():
    m = {q["method_id"]: q for q in json.loads((ROOT / "data" / "credibility" / "methods.json").read_text(encoding="utf-8"))["methods"] if q["module"] == "opt"}
    assert set(m) == {"opt.rocket", "opt.engine", "opt.gradients"}
    assert all(q["kind"] == "estimate" and q["validation"] == [] and q["verification"] and q["notes"] for q in m.values())


def test_the_page_names_no_address_and_no_product():
    t = page_text()
    assert not re.search(r"https?://", t) and not re.search(r"OpenRocket|RocketPy|RockSim|RASAero", t)
