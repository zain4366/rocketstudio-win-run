"""T24: build drawings (STR-07, DES-13): true outlines, SVG and DXF read back equal, 1:1 PDF pages that cover the whole drawing."""

from __future__ import annotations

import io
import math
import re
import xml.etree.ElementTree as ET

import pytest

from t24_helpers import designs
from rocketstudio.design import drawfiles, drawings, massprops, mesh, model
from rocketstudio.io import dxf_min

SVG = "{http://www.w3.org/2000/svg}"


def _points(svg: str) -> list[tuple[float, float]]:
    g = next(g for g in ET.fromstring(svg).iter(SVG + "g") if g.get("id") == "CUT")
    return [tuple(map(float, p.split(","))) for p in re.findall(r"-?[\d.]+,-?[\d.]+", g.find(SVG + "path").get("d"))]


@pytest.mark.parametrize("name", ["every-part", "freeform-fins", "elliptical-fins", "pods"])
def test_fin_files_hold_the_fins_outline(name):
    d, _ = designs.case(name)
    ds = drawings.build(d, ("fin",))
    assert ds
    for x in ds:
        c = model.find(d, x["parts"][0]["id"])
        want = mesh.fin_outline(c)
        root = ET.fromstring(drawfiles.svg(x))
        assert root.get("width").endswith("mm") and float(root.get("width")[:-2]) == pytest.approx(float(root.get("viewBox").split()[2]))
        got = _points(drawfiles.svg(x))
        x0, _, _, y1 = x["box"]
        assert len(got) == len(want)
        assert max(max(abs((gx - 5) / 1000 + x0 - wx), abs(y1 - (gy - 5) / 1000 - wy)) for (gx, gy), (wx, wy) in zip(got, want)) <= 1e-9
        poly = next(p for p in dxf_min.read(drawfiles.dxf([x]))["polylines"] if p["layer"] == "CUT")
        assert poly["closed"] and max(math.dist(a, b) for a, b in zip(poly["points"], want)) <= 1e-9
        assert x["pieces"] == c["fin_count"] * (2 if name == "pods" and c["name"] == "Pod fins" else 1)


def test_the_wrap_is_one_turn_and_marks_every_fin_at_its_angle():
    d, _ = designs.case("every-part")
    tube = next(c for c, _ in model.walk(d["rocket"]) if c["name"] == "Motor tube section")
    w = next(x for x in drawings.build(d, ("wrap",)) if x["parts"][0]["id"] == tube["id"])
    fold = next(e for e in w["entities"] if e[-1] == "FOLD")
    C = 2 * math.pi * tube["outer_radius_m"]
    assert fold[2] == pytest.approx(C)
    fins = next(c for c in tube["children"] if c["type"] == "trapezoid_fins")
    ys = sorted({round(e[2], 9) for e in w["entities"] if e[0] == "line" and e[-1] == "MARK" and e[2] == e[4]})
    assert len(ys) == fins["fin_count"] and all(b - a == pytest.approx(C / fins["fin_count"], abs=1e-8) for a, b in zip(ys, ys[1:]))
    assert min(ys) > 0.01 * C and max(ys) < 0.99 * C                             # none on the glue line


def test_the_guides_hole_and_slots_and_the_rings_of_a_cluster():
    d, _ = designs.case("clustered")
    ring = next(x for x in drawings.build(d, ("rings",)) if x["parts"][0]["name"] == "Front ring")
    circles = [e for e in ring["entities"] if e[0] == "circle"]
    assert len(circles) == 1 + 5
    g = drawings.build(d, ("guide",))[0]
    fin = model.find(d, g["parts"][1]["id"])
    tube = model.find(d, g["parts"][0]["id"])
    pts = next(e for e in g["entities"] if e[0] == "polyline")[1]
    R = tube["outer_radius_m"]
    r = [math.hypot(*p) for p in pts]
    assert min(r) == pytest.approx(R + drawings.GUIDE_GAP, abs=1e-6) and max(r) >= R + massprops.fin_planform(fin).span


def test_a_cone_rolls_from_its_flat_pattern():
    d, _ = designs.case("every-part")
    x = drawings.build(d, ("shroud",))[0]
    c = model.find(d, x["parts"][0]["id"])
    pts = next(e for e in x["entities"] if e[0] == "polyline")[1]
    fold = next(e for e in x["entities"] if e[-1] == "FOLD")
    slant = math.dist(fold[1:3], fold[3:5])
    r1, r2 = c["fore_radius_m"], c["aft_radius_m"]
    assert slant == pytest.approx(math.hypot(c["length_m"], r1 - r2), rel=1e-9)
    big = math.hypot(*fold[3:5])
    end = next(i for i, p in enumerate(pts) if math.dist(p, fold[3:5]) < 1e-9)
    arc = sum(math.dist(a, b) for a, b in zip(pts[:end], pts[1:end + 1]))
    assert arc == pytest.approx(2 * math.pi * max(r1, r2), rel=1e-4) and big > slant - 1e-9


@pytest.mark.parametrize("paper", ["A4", "Letter"])
def test_pdf_pages_have_the_paper_size_a_bar_and_ask_for_actual_size(paper):
    from pypdf import PdfReader
    d, ml = designs.case("l3-generic-m")
    from rocketstudio.design import build
    ds = drawings.build(d)
    r = PdfReader(io.BytesIO(drawfiles.pdf(ds, paper, "Test", build.parts_list(d, ml))))
    w, h = drawfiles.PAPERS[paper]
    assert len(r.pages) > 5
    for p in r.pages:
        assert float(p.mediabox.width) == pytest.approx(w * 72 / 25.4, abs=1e-3) and float(p.mediabox.height) == pytest.approx(h * 72 / 25.4, abs=1e-3)
        t = p.extract_text()
        assert "100 mm" in t and "4 in" in t and "100 %" in t
    assert r.trailer["/Root"]["/ViewerPreferences"]["/PrintScaling"] == "/None"
    assert drawfiles.pdf(ds, paper, "Test") == drawfiles.pdf(ds, paper, "Test")   # the same drawing gives the same file


def test_tiles_overlap_and_cover():
    for w, h, tw, th in ((190.0, 200.0, 190.0, 240.0), (190.1, 100.0, 190.0, 240.0), (1000.0, 700.0, 190.0, 240.0)):
        c, r = drawfiles.tiles(w, h, tw, th)
        assert tw + (c - 1) * (tw - drawfiles.OVERLAP) >= w - 1e-6 and th + (r - 1) * (th - drawfiles.OVERLAP) >= h - 1e-6
        if c > 1:
            assert tw + (c - 2) * (tw - drawfiles.OVERLAP) < w


def test_names_cannot_break_out_of_a_file():
    d, _ = designs.case("elliptical-fins")
    d = model.clone(d)
    for c, _ in model.walk(d["rocket"]):
        c["name"] = '"><script>x</script>\n0\nEOF'
    ds = drawings.build(d)
    for x in ds:
        s = drawfiles.svg(x)
        assert "<script" not in s
        ET.fromstring(s)
    assert drawfiles.dxf(ds).count("\nEOF\n") == 1


def test_nothing_to_print_and_unknown_paper_are_refused():
    with pytest.raises(drawings.DrawingError):
        drawfiles.pdf([], "A4")
    d, _ = designs.case("elliptical-fins")
    with pytest.raises(drawings.DrawingError):
        drawfiles.pdf(drawings.build(d), "A0")
