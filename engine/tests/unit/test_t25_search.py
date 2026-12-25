"""T25 the one search index (A16, SH-07, UX-SE1) and "Solve everything": what is listed is what the pages have, and what is typed is found."""

import json
import re
from pathlib import Path

import pytest
import t25_helpers as H

from rocketstudio.api import ui_routes
from rocketstudio.core.jobs import JobCancelled
from rocketstudio.desk import Desk
from rocketstudio.help import search


ROOT = Path(__file__).resolve().parents[3]
JS = ROOT / "app" / "ui" / "shell" / "js"
DATA = json.loads((ROOT / "data" / "help" / "search.json").read_text(encoding="utf-8"))


def _pages_of_nav() -> dict[str, dict]:
    text = (JS / "nav.js").read_text(encoding="utf-8")
    block = text[text.index("export const PAGES = {"):text.index("\n};", text.index("export const PAGES = {"))]
    out = {}
    for m in re.finditer(r'^  "?([a-z-]+)"?: \{ title: "([^"]+)"(.*?)(?=^  "?[a-z-]+"?: \{ title|\Z)', block, re.S | re.M):
        tabs = re.search(r"tabs: \[(.*?)\]", m[3], re.S)
        out[m[1]] = {"title": m[2], "tabs": re.findall(r'"([^"]+)"', tabs[1]) if tabs else [], "hidden": "hidden: true" in m[3]}
    return out


def test_pages_and_tabs_are_those_of_the_app():
    nav = _pages_of_nav()
    assert len(nav) > 20
    listed = {p["id"]: p for p in DATA["pages"]}
    assert {k for k, v in nav.items() if not v["hidden"]} <= set(listed) <= set(nav)
    for k, p in listed.items():
        assert (p["title"], p["tabs"]) == (nav[k]["title"], nav[k]["tabs"]), k


def test_every_action_can_be_done_and_the_palette_has_no_other():
    text = (JS / "search.js").read_text(encoding="utf-8")
    block = text[text.index("export const ACTIONS = {"):text.index("\n};", text.index("export const ACTIONS = {"))]
    assert set(re.findall(r"^  (\w+):", block, re.M)) == {a["id"] for a in DATA["actions"]}


def test_every_setting_is_in_a_section_of_the_page():
    sections = next(p["tabs"] for p in DATA["pages"] if p["id"] == "settings")
    assert {s["section"] for s in DATA["settings"]} == set(sections)
    source = "".join((JS / "pages" / f).read_text(encoding="utf-8") for f in ("settings.js", "settings_more.js"))
    assert [s["id"] for s in DATA["settings"] if s["id"] not in source] == []


def test_features_of_the_plan_are_all_listed_and_lead_to_a_page():
    want = json.loads((ROOT / "tools" / "t25" / "feature_ids.json").read_text(encoding="utf-8"))
    have = {f["id"]: f for f in DATA["features"]}
    assert len(want) >= 170 and [i for i in want if i not in have] == []
    pages = {p["id"]: p["tabs"] for p in DATA["pages"]}
    assert [f["id"] for f in DATA["features"] if f["page"] not in pages or (f.get("tab") and f["tab"] not in pages[f["page"]])] == []
    plan = ROOT / "PLAN.md"
    if plan.is_file():                                      # the public test copy has no plan
        import importlib.util
        spec = importlib.util.spec_from_file_location("t25_feature_ids", ROOT / "tools" / "t25" / "feature_ids.py")
        feature_ids = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(feature_ids)
        assert feature_ids.from_plan(plan.read_text(encoding="utf-8")) == want


def test_ids_are_unique_within_a_kind():
    entries = search.index()
    ids = [(e["kind"], e["id"]) for e in entries]
    assert len(ids) == len(set(ids))
    assert {e["kind"] for e in entries} == set(search.KINDS) - {"component"}      # no project open


@pytest.mark.parametrize("q,kind,title", [("save", "action", "Save the project"), ("SAVE", "action", "Save the project"), ("monte", "page", "Monte Carlo"), ("fmea", "page", "FMEA"),
                                          ("accent colour", "setting", "Accent colour"), ("accent color", "setting", "Accent colour"), ("burnback", "page", "Burnback")])
def test_the_best_match_comes_first(q, kind, title):
    first = search.find(q)[0]
    assert (first["kind"], first["title"]) == (kind, title)


@pytest.mark.parametrize("q,kind", [("cg", "term"), ("isp", "term"), ("mach", "term"), ("tolerance", "setting"), ("nozzle", "page")])
def test_found_early(q, kind):
    assert any(e["kind"] == kind for e in search.find(q, limit=6))


def test_every_word_must_be_there():
    assert search.find("monte carlo") and search.find("carlo monte")
    assert search.find("monte zebra") == []
    assert search.find("nothing of this kind exists") == []


def test_odd_questions_do_not_break():
    for q in ("", "   ", "(", "[a-z", "\\", "*", "é", "x" * 5000, "\x00", "%20", "<script>"):
        assert isinstance(search.find(q), list)


def test_nothing_typed_gives_actions_and_pages_in_their_order():
    e = search.find("", limit=100)
    kinds = [x["kind"] for x in e]
    assert kinds == sorted(kinds, key=search.KINDS.index) and set(kinds) == {"action", "page"}
    assert [x["id"] for x in e if x["kind"] == "page"] == [p["id"] for p in DATA["pages"]]


def test_parts_of_the_open_rocket(desk):
    part = next(e for e in search.find("nose", desk.session, limit=5) if e["kind"] == "component")
    assert part["go"]["page"] == "designer" and part["go"]["component"] == part["id"]


# ------------------------------------------------------------------------------- "Solve everything that needs it"

class Asked(H.Ctx):
    """A job's context, and a solve that remembers what it was asked for."""

    def __init__(self, desk):
        super().__init__()
        self.desk, self.modules, self.stop_after = desk, [], None

    def solve(self, ctx, module):
        self.modules.append(module)
        ctx.progress(0.5, module)
        if len(self.modules) == self.stop_after:
            self.cancel()
        return {"outcomes": self.desk.solve(module)}

    def everything(self):
        self.modules = []
        return ui_routes.solve_everything(self.desk, self, self.solve)


@pytest.fixture
def desk(tmp_path):
    d = Desk(user_dir=tmp_path)
    d.session.open_text((ROOT / "examples" / "l1-generic-h.rocketstudio").read_text(encoding="utf-8"), "x.rocketstudio")
    return d


def test_solve_everything_solves_what_needs_it_and_only_that(desk):
    job = Asked(desk)
    r = job.everything()
    assert r["states"]["flight"] == "solved" and not {"unsolved", "stale", "failed"} & set(r["states"].values())
    shares = [f for f, _ in job.seen]
    assert shares == sorted(shares) and shares[-1] == 1.0 and len(shares) > 3
    r = job.everything()
    assert job.modules == [] and r["outcomes"] == []
    desk.session.set_inputs("environment", {"rail.length_m": 3.0})
    r = job.everything()
    assert "flight" in job.modules and "design" not in job.modules and r["states"]["flight"] == "solved"


def test_solve_everything_goes_on_after_a_module_that_fails(desk):
    doc = json.loads((ROOT / "examples" / "knsb-dual-deploy.rocketstudio").read_text(encoding="utf-8"))
    solid = doc["modules"]["solid"]["inputs"]
    desk.session.set_inputs("solid", inputs={**solid, "throat_diameter_m": 5.0})            # wider than its case; the rocket flies another motor
    r = Asked(desk).everything()
    assert r["states"]["solid"] != "solved" and r["states"]["flight"] == "solved"


def test_solve_everything_stops_when_asked(desk):
    job = Asked(desk)
    job.stop_after = 1
    with pytest.raises(JobCancelled):
        job.everything()
    assert len(job.modules) == 1
