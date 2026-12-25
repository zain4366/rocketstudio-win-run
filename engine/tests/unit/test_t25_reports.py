"""T25 reports: the combined design review (RPT-01), the failure table and the packs as documents, and the HTML file (RPT-05): every number
is the formatter's and stands on the page the manifest says, the contents name the right pages, the HTML shows the same numbers, names no
address and runs nothing, whatever a project is called; a plugin's mark is on every page."""

from __future__ import annotations

import base64
import html as H
import io
import re

import pytest

import t25_helpers as T
from t17_helpers import Box
from test_t17_reports import _formatter, _norm, _pages

KINDS = ("full_review", "fmea", "l1_package", "l2_package", "l3_package", "competition_pack")
HOSTILE = '<img src=x onerror=alert(1)>"\'&</title><script>alert(2)</script>'


@pytest.fixture(scope="module")
def box(tmp_path_factory):
    b = Box(tmp_path_factory.mktemp("t25rep"))
    T.everything(b)
    b.sc.session.set_fly_day("card", {"flyer": "T. Flyer", "member_number": "1", "site_name": "Field"})
    b.req("POST", "/v1/cert/select", {"org": "NAR", "level": "L2"})
    yield b
    b.stop()


@pytest.fixture(scope="module")
def built(box):
    from rocketstudio import reports
    done: dict = {}

    def get(kind: str) -> dict:
        if kind not in done:
            done[kind] = reports.build(kind, box.sc, {"html": True})
        return done[kind]
    return get


def _text(page: str) -> str:
    """What a reader of the HTML file sees (styles and tags away)."""
    page = re.sub(r"<style>.*?</style>", " ", page, flags=re.S)
    return _norm(H.unescape(re.sub(r"<[^>]+>", " ", page)))


@pytest.mark.parametrize("kind", KINDS)
def test_numbers_are_the_formatters_on_their_page(built, kind):
    r = built(kind)
    assert not r.get("errors"), r["errors"]
    pages = _pages(r["pdf"])
    assert len(pages) == r["pages"] >= 1
    for m in r["manifest"]:
        assert 1 <= m["page"] <= len(pages) and _norm(m["text"]) in pages[m["page"] - 1], m
        if m.get("format"):
            assert _norm(_formatter(m["format"])) == _norm(m["text"]), m


@pytest.mark.parametrize("kind", KINDS)
def test_no_loose_digits(built, kind):
    r = built(kind)
    for i, txt in enumerate(_pages(r["pdf"]), 1):
        for m in sorted((m for m in r["manifest"] if m["page"] == i), key=lambda m: -len(_norm(m["text"]))):
            txt = txt.replace(_norm(m["text"]), " ", 1)
        assert not re.search(r"\d", txt), (kind, i, re.findall(r".{0,20}\d.{0,20}", txt)[:3])


@pytest.mark.parametrize("kind", ("full_review", "l3_package", "competition_pack"))
def test_the_contents_name_the_right_pages(built, kind):
    r = built(kind)
    pages, rows = _pages(r["pdf"]), [b for s in r["doc"]["sections"] for b in s["blocks"] if b["type"] == "contents"][0]["rows"]
    nums = r["doc"]["numbers"]
    assert len(rows) >= 5
    for x in rows:
        title = "".join(t if isinstance(t, str) else nums[t["n"]]["text"] for t in x["text"])
        assert _norm(title) in pages[int(nums[x["num"]["n"]]["text"]) - 1], (title, nums[x["num"]["n"]])
    ids = {f"sec-{s['id']}" for s in r["doc"]["sections"]} | {f"part-{p['id']}" for p in r["doc"].get("parts") or []}
    assert {x["to"] for x in rows} <= ids


def test_the_combined_review_holds_every_solved_module(box, built):
    from rocketstudio.reports import full
    d = built("full_review")["doc"]
    solved = [m for m, x in box.sc.session.status()["modules"].items() if x["status"] == "solved"]
    assert len(solved) >= 11, solved
    have = {s["id"] for s in d["sections"]}
    assert not [m for m in solved if m not in have], (solved, have)
    assert {"details", "contents", "checks", "inputs", "assumptions", "warnings", "provenance"} <= have
    text = " ".join(_pages(built("full_review")["pdf"]))
    for word in ("NASA CEA", "default of the app", "entered in this project", "ESTIMATE", "Page 1 /"):
        assert word in text, word
    assert set(solved) <= set(full.TOPICS)


def test_sections_can_be_left_out(box):
    from rocketstudio import reports
    r = reports.build("full_review", box.sc, {"sections": ["summary", "flight"]})
    assert {s["id"] for s in r["doc"]["sections"]} <= {"details", "contents", "summary", "flight"}
    assert r["pages"] < 8


# ================================================================================ HTML

@pytest.mark.parametrize("kind", (*KINDS, "solid_motor", "flight", "design_review", "flight_card"))
def test_html_shows_every_number_and_loads_nothing(built, kind):
    r = built(kind)
    page, text = r["html"], _text(r["html"])
    assert not re.search(r"https?:|//[a-z]|<script|<link|<iframe|<object|\bon\w+=|@import|url\(", _tags(page), re.I)
    assert "default-src 'none'" in page and len(page) < 10e6
    for m in r["manifest"]:
        if not m["key"].startswith(("footer.", "mark.p")) and not (m["key"].startswith("toc.") and m["key"].endswith(".page")):
            assert _norm(m["text"]) in text, m
    for target in re.findall(r'href="([^"]*)"', page):
        assert target.startswith("#") and f'id="{target[1:]}"' in page, target
    assert len(re.findall(r'\sid="([^"]+)"', page)) == len(set(re.findall(r'\sid="([^"]+)"', page)))


def _tags(page: str) -> str:
    """The markup without the words a reader sees: a source's address may be printed, no tag may use one."""
    return " ".join(re.findall(r"<[^>]*>", page)) + " ".join(re.findall(r"<style>.*?</style>", page, flags=re.S))


def test_a_hostile_project_cannot_write_markup(tmp_path):
    from rocketstudio import reports
    b = Box(tmp_path)
    try:
        b.req("POST", "/v1/project/new", {"name": HOSTILE})
        b.req("POST", "/v1/design/new", {"kind": "starter"})
        d = b.sc.session.inputs_of("design")
        d["rocket"]["name"] = HOSTILE
        b.sc.session.set_inputs("design", inputs=d)
        b.sc.session.set_fly_day("packs", {"texts": {"overview": HOSTILE}})
        for kind in ("full_review", "l3_package"):
            page = reports.build(kind, b.sc, {"html": True, "cover": {"title": HOSTILE, "author": HOSTILE, "organisation": HOSTILE}})["html"]
            assert "alert(1)" in page
            assert set(re.findall(r"<(\w+)", page)) <= {"html", "head", "meta", "title", "style", "body", "main", "h1", "h2", "h3", "p", "div", "table", "thead", "tbody", "tr", "th", "td", "span", "section",
                                                        "nav", "ol", "li", "a", "dl", "dt", "dd", "figure", "figcaption", "svg", "rect", "line", "polyline", "polygon", "path", "text", "circle", "g", "footer", "br"}
    finally:
        b.stop()


# ================================================================================ logo and marks

PNG = base64.b64encode(bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c4944415478da63f8cfc0000003010100c9fe92ef0000000049454e44ae426082")).decode()


def test_the_logo_is_on_the_first_page_and_a_broken_one_is_left_out(box):
    from pypdf import PdfReader
    from rocketstudio import reports
    from rocketstudio.reports import doc as D
    for logo, n in ((f"data:image/png;base64,{PNG}", 1), ("data:image/png;base64,AAAA", 0)):
        d = D.Document("flight", "T", "s", D.Formatter({}), logo=logo)
        d.section("a", "A").para("words")
        from rocketstudio.reports import pdf
        first = PdfReader(io.BytesIO(pdf.write(d)[0])).pages[0]
        assert len(first.images) == n
    assert reports.build("flight", box.sc, {})["pages"] >= 1


@pytest.mark.parametrize("kind", ("flight", "design_review", "flight_card", *KINDS))
def test_a_plugin_marks_every_page(tmp_path_factory, kind):
    r = _marked(tmp_path_factory)[kind]
    assert r["marks"] and re.fullmatch(r"modified by plugin cold_motor\.py [0-9a-f]{12}", r["marks"][0]), r["marks"]
    pages = _pages(r["pdf"])
    assert all(r["marks"][0] in p for p in pages), [i for i, p in enumerate(pages, 1) if r["marks"][0] not in p]
    assert pages[0].count(r["marks"][0]) >= 2                              # in the text of the first page too, not only in its margin
    assert f'<div class="mark">{r["marks"][0]}' in r["html"]


_CACHE: dict = {}


def _marked(factory) -> dict:
    if not _CACHE:
        import os

        from rocketstudio import reports
        b = Box(factory.mktemp("t25mark"))
        try:
            T.open_example(b, "l1-generic-h")
            store = T.user_with(__import__("pathlib").Path(os.environ["ROCKETSTUDIO_USER_DATA"]), {"cold_motor.py": "example"})
            f = b.sc.session.inputs_of("flight")
            b.sc.session.set_inputs("flight", inputs={**f, "plugins": [T.ref(store, "cold_motor.py")]})
            states = T.solve_every(b)
            assert states.get("flight") == "done", states
            for k in ("flight", "design_review", "flight_card", *KINDS):
                _CACHE[k] = reports.build(k, b.sc, {"html": True})
        finally:
            b.stop()
    return _CACHE
