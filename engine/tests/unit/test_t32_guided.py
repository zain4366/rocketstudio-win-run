"""T32, SH-11: the first-run tour and "Evaluate in 15 minutes" (data/help/evaluate.json, help/guide.py, js/guided.js, js/evaluate.js; ADR-036 decisions 7 to 10)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).parent))
from rocketstudio.help import guide  # noqa: E402
import verify_T32 as v  # noqa: E402

DATA = guide._load("evaluate.json")
JS = ROOT / "app" / "ui" / "shell" / "js"
NAV = v.nav_tabs()


def test_the_tour_is_short_and_stays_on_pages_that_exist():
    t = DATA["tour"]
    assert v.TOUR_STEPS[0] <= len(t) <= v.TOUR_STEPS[1] and len({s["id"] for s in t}) == len(t)
    for s in t:
        assert s["page"] in NAV and s["target"] and s["side"] in ("left", "right", "top", "bottom") and 8 <= v.words(s["text"]) <= v.TOUR_WORDS, s["id"]


def test_the_evaluation_visits_the_pages_a_new_user_needs():
    e = DATA["evaluate"]
    assert len(e) >= v.EVALUATE_MIN_STEPS and set(v.EVALUATE_PAGES) <= {s["page"] for s in e}
    for s in e:
        assert not s.get("tab") or s["tab"] in NAV[s["page"]], s["id"]
        assert guide.STEP.fullmatch(s["id"]) and s["text"] and s["check"] and 1 <= s["actions"] <= 6, s["id"]


def test_each_step_has_a_test_of_its_own_in_the_page():
    """A step is ticked by the app's own state: every `done` names a function of evaluate.js, and none is left over."""
    src = (JS / "evaluate.js").read_text(encoding="utf-8")
    body = src[src.index("const TESTS = {"):src.index("\n};", src.index("const TESTS = {"))]
    assert {s["done"] for s in DATA["evaluate"]} == set(re.findall(r"^  (\w+): \(\)", body, re.M))


def test_what_a_step_waits_for_exists_in_the_pages():
    """An element that a test of a step looks for by its id is made by some page: a renamed one would leave the step open for ever."""
    src = (JS / "evaluate.js").read_text(encoding="utf-8")
    body = src[src.index("const TESTS = {"):src.index("\n};", src.index("const TESTS = {"))]
    others = "".join(f.read_text(encoding="utf-8") for f in JS.rglob("*.js") if f.name != "evaluate.js")
    ids = set(re.findall(r'getElementById\("([\w-]+)"\)', body))
    assert ids
    for i in ids:
        head, _, tail = i.partition("-")          # written out, or put together from the prefix that a page gives its player: `${id}-play` with createPlayer("rp")
        assert f'"{i}"' in others or (f"}}-{tail}`" in others and re.search(rf'["\']{head}["\']', others)), i


def test_the_promised_numbers_stand_in_the_words():
    for s in DATA["evaluate"]:
        for n in s.get("numbers") or []:
            assert re.search(rf"(?<![\d.,]){re.escape(format(n['says'], ',.%df' % n['digits']))}(?!\d|[.,]\d)", s["text"] + " " + s["check"]), (s["id"], n)


def test_reading_and_doing_leave_time_for_the_app():
    e = DATA["evaluate"]
    read = sum(v.words(f"{s['title']} {s['text']} {s['check']}") for s in e) / v.WORDS_PER_MINUTE * 60
    assert read + sum(s["actions"] for s in e) * v.ACTION_S < v.EVALUATE_S - 200          # the rest is waiting, measured in the page


def test_the_route_names_what_the_steps_look_for_and_keeps_the_numbers_back():
    r = guide.evaluate()
    d = json.loads((ROOT / "examples" / f"{DATA['example']}.rocketstudio").read_text(encoding="utf-8"))["modules"]
    assert r["fins"]["id"] in json.dumps(d["design"]) and r["fins"]["span_m"] == pytest.approx(0.095) and r["motor"]["key"] in d["motor_library"]["inputs"]["motors"]
    assert not any("numbers" in s for s in r["evaluate"]) and r["example_title"]


@pytest.mark.parametrize("value", [{}, {"answer": "no"}, {"answer": "tour", "done": ["open", "fly"], "open": True}, {"answer": None, "open": False}])
def test_an_answer_that_is_kept(value):
    assert guide.tour_ok(value)


@pytest.mark.parametrize("value", [None, [], "no", {"answer": "later"}, {"done": "fly"}, {"done": ["fly", "fly"]}, {"done": ["Fly!"]}, {"done": [3]}, {"open": 1}, {"seen": True}, {"done": [f"s{'x' * 40}"]}])
def test_an_answer_that_is_refused(value):
    assert not guide.tour_ok(value)


def test_the_offer_covers_nothing():
    """Home's own section, not a window over the page (ADR-036 decision 7)."""
    src = (JS / "guided.js").read_text(encoding="utf-8")
    assert "h(\"section.welcome\"" in src and "aria-modal\": \"true\"" not in src and "showModal" not in src
