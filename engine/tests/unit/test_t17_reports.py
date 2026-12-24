"""T17 reports (RPT-01, RPT-06, EXP-04, UX-RP1..RP3; ADR-017): every report kind builds from a solved project; every printed
number is the UI formatter's text and sits on the page the manifest says; the PDF embeds its own fonts and draws plots as vectors;
the Imperial system changes the units; a report build opens no network connection."""

from __future__ import annotations

import io
import re
import socket

import pytest

from t17_helpers import Box, solve_all, starter

KINDS = ("solid_motor", "flight", "design_review", "flight_card")


@pytest.fixture(scope="module")
def box(tmp_path_factory):
    b = Box(tmp_path_factory.mktemp("t17rep"))
    starter(b, "T17 report test")
    solve_all(b)
    b.sc.session.set_fly_day("card", {"flyer": "T. Flyer", "member_number": "1", "site_name": "Field"})
    b.req("POST", "/v1/cert/select", {"org": "NAR", "level": "L1"})
    yield b
    b.stop()


def _pages(pdf: bytes) -> list[str]:
    from pypdf import PdfReader
    return [" ".join((p.extract_text() or "").replace(" ", " ").replace(" ", " ").split()) for p in PdfReader(io.BytesIO(pdf)).pages]


def _norm(s: str) -> str:
    return " ".join(str(s).replace(" ", " ").replace(" ", " ").split())


def _formatter(item: dict) -> str | None:
    from rocketstudio.api.ui_routes import units_format
    q = dict(item)
    system, overrides, sci = q.pop("system", "SI"), q.pop("overrides", None), q.pop("sci", True)
    r = units_format({"items": [q], "system": system, "overrides": overrides, "sci": sci})["items"][0]
    return None if "error" in r else r.get("text")


@pytest.mark.parametrize("kind", KINDS)
def test_numbers_are_the_formatters_on_their_page(box, kind):
    from rocketstudio import reports
    r = reports.build(kind, box.sc, {})
    assert not r.get("errors"), r.get("errors")
    pages = _pages(r["pdf"])
    assert len(pages) == r["pages"] >= 1
    quant = [m for m in r["manifest"] if m.get("format")]
    assert len(quant) >= 10
    for m in quant:
        assert _formatter(m["format"]) is not None and _norm(_formatter(m["format"])) == _norm(m["text"]), m
    for m in r["manifest"]:
        assert 1 <= m["page"] <= len(pages) and _norm(m["text"]) in pages[m["page"] - 1], m


@pytest.mark.parametrize("kind", KINDS)
def test_no_loose_digits(box, kind):
    """Every digit printed is in a manifest number (no number bypasses the formatter)."""
    from rocketstudio import reports
    r = reports.build(kind, box.sc, {})
    pages = _pages(r["pdf"])
    for i, txt in enumerate(pages, 1):
        rest = txt
        for m in sorted((m for m in r["manifest"] if m["page"] == i), key=lambda m: -len(_norm(m["text"]))):
            rest = rest.replace(_norm(m["text"]), " ", 1)
        assert not re.search(r"\d", rest), (kind, i, re.findall(r".{0,20}\d.{0,20}", rest)[:3])


def test_a_paragraph_that_runs_onto_the_next_page_keeps_its_numbers():
    from rocketstudio.reports import pdf
    from rocketstudio.reports.doc import Document, Formatter
    fmt = Formatter()
    doc = Document("test", "Long text", "", fmt)
    sec = doc.section("long", "Long text")
    for i in range(4):
        sec.para(*(run for k in range(150) for run in ("a length of ", fmt.q(1.0 + i + k / 1000.0, "length", f"n.{i}.{k}"), ", then ")))
    data, n = pdf.write(doc)
    pages = _pages(data)
    assert len(pages) == n >= 2 and len({m.page for m in fmt.nums}) == n
    for m in fmt.nums:
        assert _norm(m.text) in pages[m.page - 1], (m.key, m.text, m.page)


def test_fonts_embedded_and_plots_vector(box):
    from pypdf import PdfReader
    from rocketstudio import reports
    r = reports.build("flight", box.sc, {})
    rd = PdfReader(io.BytesIO(r["pdf"]))
    fonts, images = set(), 0
    for page in rd.pages:
        res = page.get("/Resources") or {}
        for _, f in (res.get("/Font") or {}).items():
            fo = f.get_object()
            fonts.add(str(fo.get("/BaseFont")))
            d = fo.get("/FontDescriptor") or (fo.get("/DescendantFonts")[0].get_object().get("/FontDescriptor") if fo.get("/DescendantFonts") else None)
            d = d.get_object() if d is not None else {}
            assert any(k in d for k in ("/FontFile", "/FontFile2", "/FontFile3")), fo.get("/BaseFont")
        for _, x in (res.get("/XObject") or {}).items():
            images += x.get_object().get("/Subtype") == "/Image"
    assert images == 0
    assert not any(("Helvetica" in f or "Times" in f or "Courier" in f) for f in fonts), fonts
    assert r["plot_pages"], "the flight report has plots"


def test_imperial_changes_units(box):
    from rocketstudio import reports
    box.sc.prefs.update({"unit_system": "Imperial"})
    try:
        r = reports.build("flight", box.sc, {})
    finally:
        box.sc.prefs.update({"unit_system": "SI"})
    units = " ".join(m["text"] for m in r["manifest"] if m.get("format"))
    quantities = [m for m in r["manifest"] if m.get("format") and m["format"].get("format") != "number"]
    assert " ft" in units and quantities and all(m["format"].get("system") == "Imperial" for m in quantities)


def test_preview_and_export_routes(box):
    st, k = box.req("GET", "/v1/reports/kinds")
    assert st == 200 and {x["id"] for x in k["kinds"]} >= set(KINDS) | {"design_diff"}
    st, p = box.req("POST", "/v1/reports/preview", {"kind": "flight"})
    assert st == 200 and p["doc"]["sections"] and p["pages"] >= 1
    nums = {n["key"]: n["text"] for n in p["doc"]["numbers"]}
    from rocketstudio import reports
    r = reports.build("flight", box.sc, {"now": nums["meta.date"]})      # the preview's minute: the clock may pass one between the two
    assert nums == {m["key"]: m["text"] for m in r["manifest"]}, "the preview prints the PDF's numbers"


def test_report_build_opens_no_connection(box, monkeypatch):
    from rocketstudio import reports
    seen = []

    def deny(self, addr):
        seen.append(addr)
        raise OSError("blocked")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: seen.append(a) or (_ for _ in ()).throw(OSError("blocked")))
    for kind in KINDS:
        reports.build(kind, box.sc, {})
    assert seen == []
