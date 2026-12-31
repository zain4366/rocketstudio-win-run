"""T32 help (HLP-01, HLP-03, UX-HE1): the guide of every page, the words behind F1, the methods pages, the glossary and the tutorials' numbers."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).parent))
from rocketstudio.help import content, guide, search  # noqa: E402
import verify_T32 as v  # noqa: E402

NAV = v.nav_tabs()


@pytest.mark.parametrize("page", NAV)
def test_guide_of_a_page(page):
    g = guide.guide(page)
    assert list(g["tabs"]) and set(g["tabs"]) == set(NAV[page]) if NAV[page] else g["tabs"] == {}
    assert len(g["steps"]) >= 3 and all(len(s) > 20 for s in g["steps"])
    assert v.words(" ".join([g["what"], g["read"], g["limits"], *g["steps"], *g["tabs"].values()])) >= v.GUIDE_WORDS
    assert all(m["title"] for m in g["methods"]) and all(t["title"] for t in g["tutorials"])


def test_a_page_without_a_guide_and_the_index():
    assert guide.guide("no-such-page") is None
    assert {p["page"] for p in guide.index()["pages"]} == set(NAV)


@pytest.mark.parametrize("page", NAV)
def test_every_guide_is_found_by_its_title(page):
    title = next(p["title"] for p in content._load("search.json")["pages"] if p["id"] == page)
    hit = next(e for e in search.find(f"guide {title}") if e["kind"] == "guide")
    assert hit["go"] == {"guide": page}


def test_the_tour_and_the_evaluation_are_found():
    for q, a in (("tour", "tour"), ("evaluate", "evaluate"), ("15 minutes", "evaluate"), ("guide to this page", "guide")):
        assert search.find(q)[0]["go"].get("action") == a, q


def test_guide_texts_say_only_what_the_app_has():
    """Limits and tab names that a text quotes: a page renamed later must be renamed here."""
    names = {t for ts in NAV.values() for t in ts} | {p["title"] for p in content._load("search.json")["pages"]}
    text = json.dumps(content._load("guide.json"), ensure_ascii=False)
    for name in re.findall(r"on the ([A-Z][A-Za-z/ -]+?) (?:page|tab)\b", text):
        assert name in names, name


def test_fields_are_plain_and_their_patterns_work():
    d = guide.fields()["fields"]
    pages = set(NAV)
    for f in d:
        assert set(f) <= {"page", "id", "name", "text", "unit", "source", "also"} and (f.get("id") or f.get("name"))
        assert {*([f["page"]] if isinstance(f["page"], str) else f["page"])} <= pages, f
        assert v.FIELD_TEXT <= len(f["text"]) <= 260 and f["text"].endswith("."), f
        re.compile(f.get("id", "")), re.compile(f.get("name", ""))
        assert not re.search(r"\b(ADR|PLAN|UX-|T\d\d)\b", f["text"])


def test_the_first_entry_that_fits_wins_so_the_general_ones_stand_last():
    d, seen = guide.fields()["fields"], []
    for page, fid, want in (("monte-carlo", "mc-p-drag_scale-on", "Tick it to let this input vary"), ("monte-carlo", "mc-p-drag_scale-dist", "Normal:"), ("structures", "sr-pinN-x", "Force at which one"),
                            ("structures", "sr-pin-x", "The nylon screw"), ("structures", "ch-vent-ports", "Number of holes"), ("settings", "set-lim-stability-on", "Switches this"), ("settings", "set-lim-max_q-max_Pa", "A limit of this"),
                            ("designer", "rd-step-new", "A step of your own"), ("designer", "rd-step-cut-1", "A step of the build"), ("optimize", "op-eng-of-min", "The smallest value the search")):
        f = next(f for f in d if page in ([f["page"]] if isinstance(f["page"], str) else f["page"]) and f.get("id") and not f.get("name") and re.search(f["id"], fid))
        assert f["text"].startswith(want), (fid, f["text"])
        seen.append(fid)


def test_methods_pages_cover_every_method_once():
    pages = content.methods_pages()
    known = {m["method_id"] for m in json.loads((ROOT / "data" / "credibility" / "methods.json").read_text(encoding="utf-8"))["methods"]}
    covered = [m for p in pages for m in p.get("covers") or []]
    assert sorted(covered) == sorted(known) and set(v.METHODS_PAGES) <= {p["module"] for p in pages}
    refs = content.bibliography()
    for p in pages:
        eq = [b for b in p["blocks"] if b["type"] == "equation"]
        assert eq and any(b["type"] == "range" for b in p["blocks"]) and all(b["refs"] and set(b["refs"]) <= set(refs) for b in eq), p["module"]


def test_glossary():
    ok, said = v.d4()
    assert ok, said
    refs = content.bibliography()
    assert all(r in refs for t in content.glossary() for r in t.get("refs") or [])
    names = [t["term"].lower() for t in content.glossary()]
    assert len(set(names)) == len(names)


def test_every_example_has_its_tutorial_and_its_numbers_are_in_the_text():
    tuts = content._load("tutorials.json")["tutorials"]
    index = json.loads((ROOT / "examples" / "index.json").read_text(encoding="utf-8"))["examples"]
    assert {e["id"]: e["tutorial"] for e in index} == {t["example"]: t["id"] for t in tuts} and len(tuts) == 10
    for t in tuts:
        text = " ".join(s["text"] for s in t["steps"])
        assert len(t["numbers"]) >= v.TUTORIAL_NUMBERS_MIN and all(s["page"] in NAV for s in t["steps"])
        for n in t["numbers"]:
            assert re.search(rf"(?<![\d.,]){re.escape(format(n['says'], ',.%df' % n['digits']))}(?!\d|[.,]\d)", text), (t["id"], n)


@pytest.mark.parametrize("task", ["t20", "t23", "t27"])
def test_the_scripts_that_write_the_examples_know_their_tutorials(task):
    p = subprocess.run([sys.executable, str(ROOT / "tools" / task / "make_examples.py"), "--check"], capture_output=True, text=True, encoding="utf-8", cwd=ROOT, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr[-500:]


def test_routes(tmp_path):
    from t6_helpers import req, start, stop
    httpd, _sc, _ = start(tmp_path)
    port = httpd.server_port
    try:
        assert len(req(port, "GET", "/v1/help/guide")[1]["pages"]) == len(NAV)
        assert req(port, "GET", "/v1/help/guide?page=hybrid")[1]["methods"][0]["module"] == "hybrid"
        assert req(port, "GET", "/v1/help/guide?page=nothing")[0] == 404 and req(port, "POST", "/v1/help/guide", {})[0] == 405
        assert len(req(port, "GET", "/v1/help/fields")[1]["fields"]) > 250
        assert len(req(port, "GET", "/v1/help/evaluate")[1]["evaluate"]) >= 8
        hits = [x["id"] for x in req(port, "GET", "/v1/help/index")[1]["search"] if "drogue" in x["text"].lower() or "drogue" in x["title"].lower()]
        assert "glossary/Drogue" in hits
    finally:
        stop(httpd)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not here")
def test_the_pages_patterns_are_valid_in_the_browser_too():
    js = "const d=JSON.parse(require('fs').readFileSync(process.argv[1],'utf8')).fields;for(const f of d){if(f.id)new RegExp(f.id);if(f.name)new RegExp(f.name,'i')}console.log(d.length)"
    r = subprocess.run(["node", "-e", js, str(ROOT / "data" / "help" / "fields.json")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and int(r.stdout) == len(guide.fields()["fields"]), r.stderr
