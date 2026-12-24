"""STR-07, DES-13 (T24): build drawings as files (ADR-024 decision 7): SVG for a laser cutter, DXF for CAD, PDF pages at true size to print.

  svg    one drawing; the page size is in millimetres and one user unit is one millimetre, so every program opens it at true size
  dxf    one drawing or several side by side, millimetres (R12)
  pdf    pages at 1:1 for A4 or Letter. A drawing larger than a page is cut into tiles that overlap, with cut marks, row and column and a small map;
         a small drawing shares its page with others. Every page has a 100 mm bar and a 4 inch bar to check the printer with

Lines on the CUT layer are red hairlines in the SVG, the usual convention for "cut" on laser cutters; MARK is blue for "engrave"."""

from __future__ import annotations

import io
import math
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from .drawings import DrawingError

PAPERS = {"A4": (210.0, 297.0), "Letter": (215.9, 279.4)}       # mm
MARGIN, HEAD, FOOT = 10.0, 13.0, 15.0                           # mm: what printers cannot reach; the page's title strip; the strip with the bars
OVERLAP = 10.0                                                  # mm two neighbouring tiles share
GAP = 9.0                                                       # mm between drawings that share a page, with room for a title
MAX_PAGES = 200
COLORS = {"CUT": "#ff0000", "MARK": "#0000ff", "FOLD": "#008040", "CENTER": "#808080", "TEXT": "#0000ff"}
SVG_WIDTH = {"CUT": 0.1, "MARK": 0.1, "FOLD": 0.1, "CENTER": 0.1}
PDF_STYLE = {"CUT": (0.35, None), "MARK": (0.2, None), "FOLD": (0.25, (3.0, 1.5)), "CENTER": (0.15, (5.0, 1.2, 1.0, 1.2))}


def _n(v: float) -> str:
    """Millimetres to a millionth."""
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# ================================================================================ SVG

def svg(d: dict[str, Any], margin_mm: float = 5.0, text: bool = True, screen: bool = False) -> str:
    """`screen`: lines wide enough to see when the drawing is shown at the size of a picture; a file to cut from has hairlines."""
    x0, y0, x1, y1 = (v * 1000 for v in d["box"])
    w, h = x1 - x0 + 2 * margin_mm, y1 - y0 + 2 * margin_mm
    wide = round(max(w, 1.7 * h) / 320, 4) if screen else None
    X = lambda x: _n(x * 1000 - x0 + margin_mm)                                          # noqa: E731
    Y = lambda y: _n(y1 - y * 1000 + margin_mm)                                          # noqa: E731
    out = ['<?xml version="1.0" encoding="UTF-8"?>', f'<svg xmlns="http://www.w3.org/2000/svg" width="{_n(w)}mm" height="{_n(h)}mm" viewBox="0 0 {_n(w)} {_n(h)}">',
           f"<title>{escape(d['title'])}</title>", f"<desc>{escape('. '.join(d['notes']))}</desc>"]
    for layer in ("CUT", "FOLD", "MARK", "CENTER", "TEXT"):
        body = []
        for e in d["entities"]:
            if e[-1] != layer or (e[0] == "text" and not text):
                continue
            if e[0] == "line":
                body.append(f'<path d="M{X(e[1])},{Y(e[2])} L{X(e[3])},{Y(e[4])}"/>')
            elif e[0] == "circle":
                body.append(f'<circle cx="{X(e[1])}" cy="{Y(e[2])}" r="{_n(e[3] * 1000)}"/>')
            elif e[0] == "polyline":
                body.append('<path d="M' + " L".join(f"{X(x)},{Y(y)}" for x, y in e[1]) + (" Z" if e[2] else "") + '"/>')
            elif e[0] == "text":
                body.append(f'<text x="{X(e[1])}" y="{Y(e[2])}" font-size="{_n(e[3] * 1000)}">{escape(str(e[4]))}</text>')
        if body:
            style = f'fill="{COLORS[layer]}" stroke="none" font-family="sans-serif"' if layer == "TEXT" else f'fill="none" stroke="{COLORS[layer]}" stroke-width="{wide or SVG_WIDTH[layer]}"'
            out.append(f"<g id={quoteattr(layer)} {style}>" + "".join(body) + "</g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


# ================================================================================ DXF

def moved(ents: list[tuple], dx: float, dy: float) -> list[tuple]:
    out: list[tuple] = []
    for e in ents:
        if e[0] == "line":
            out.append(("line", e[1] + dx, e[2] + dy, e[3] + dx, e[4] + dy, e[-1]))
        elif e[0] == "circle":
            out.append(("circle", e[1] + dx, e[2] + dy, e[3], e[-1]))
        elif e[0] == "polyline":
            out.append(("polyline", [[x + dx, y + dy] for x, y in e[1]], e[2], e[-1]))
        else:
            out.append(("text", e[1] + dx, e[2] + dy, *e[3:]))
    return out


def dxf(drawings: list[dict[str, Any]], comment: str = "") -> str:
    """One drawing in its own coordinates, or several in a column, 20 mm apart, each with its title."""
    from ..io import dxf_min
    if not drawings:
        raise DrawingError("NOTHING", "there is nothing to draw", "", "choose a drawing")
    if len(drawings) == 1:
        return dxf_min.write(drawings[0]["entities"], comment or drawings[0]["title"])
    ents, y = [], 0.0
    for d in drawings:
        x0, y0, _, y1 = d["box"]
        ents.append(("text", 0.0, y + 0.004, 0.005, d["title"], "TEXT"))
        y -= y1 - y0
        ents += moved(d["entities"], -x0, y - y0)
        y -= 0.020
    return dxf_min.write(ents, comment)


# ================================================================================ PDF

def _turned(d: dict) -> dict:
    """A quarter turn, for a drawing that needs fewer pages lying down."""
    ents: list[tuple] = []
    for e in d["entities"]:
        if e[0] == "line":
            ents.append(("line", -e[2], e[1], -e[4], e[3], e[-1]))
        elif e[0] == "circle":
            ents.append(("circle", -e[2], e[1], e[3], e[-1]))
        elif e[0] == "polyline":
            ents.append(("polyline", [[-y, x] for x, y in e[1]], e[2], e[-1]))
        else:
            ents.append(("text", -e[2], e[1], e[3], e[4], e[-1], 90))
    x0, y0, x1, y1 = d["box"]
    return {**d, "entities": ents, "box": (-y1, x0, -y0, x1)}


def tiles(w: float, h: float, tw: float, th: float) -> tuple[int, int]:
    """(columns, rows) of pages of tw x th mm for w x h mm, with the overlap."""
    def n(a: float, t: float) -> int:
        return 1 if a <= t + 1e-9 else math.ceil((a - OVERLAP - 1e-9) / (t - OVERLAP))
    return n(w, tw), n(h, th)


def _plan(drawings: list[dict], paper: str) -> list[dict]:
    """Pages: {"items": [(drawing, x, y of its lower left corner in the drawing area, mm)], "tile": None | (column, columns, row, rows)}."""
    pw, ph = PAPERS[paper]
    tw, th = pw - 2 * MARGIN, ph - 2 * MARGIN - HEAD - FOOT
    pages: list[dict] = []
    shelf: dict[str, Any] | None = None                                                  # the page small drawings are being put on
    for d in drawings:
        best = None
        for v in (d, _turned(d)):
            x0, y0, x1, y1 = v["box"]
            w, h = (x1 - x0) * 1000, (y1 - y0) * 1000
            c, r = tiles(w, h, tw, th - GAP)
            if best is None or c * r < best[0]:
                best = (c * r, v, w, h, c, r)
        n, v, w, h, c, r = best
        if n > MAX_PAGES:
            raise DrawingError("TOO_LARGE", f"'{d['title']}' would need {n} pages of {paper}", "", "save it as SVG or DXF and have it plotted")
        if n == 1:
            if shelf is None or not _put(shelf, v, w, h, tw, th):
                shelf = {"items": [], "tile": None, "x": 0.0, "top": 0.0, "low": 0.0}
                pages.append(shelf)
                _put(shelf, v, w, h, tw, th)
            continue
        shelf = None
        sx, sy = tw - OVERLAP, th - GAP - OVERLAP
        # centred over the whole field, so the outermost tiles are not nearly empty on one side
        fx, fy = tw + (c - 1) * sx, th - GAP + (r - 1) * sy
        ox, oy = (fx - w) / 2, (fy - h) / 2
        for row in range(r):
            for col in range(c):
                pages.append({"items": [(v, ox - col * sx, oy - (r - 1 - row) * sy)], "tile": (col, c, row, r)})
    return pages


def _put(page: dict, v: dict, w: float, h: float, tw: float, th: float) -> bool:
    """On the current shelf, or on a new one under it; `low` is the lowest point used, measured down from the top."""
    if page["x"] > 0 and page["x"] + w <= tw + 1e-9 and page["top"] + GAP + h <= th + 1e-9:
        x, top = page["x"], page["top"]
    elif page["low"] + GAP + h <= th + 1e-9:
        x, top = 0.0, page["low"]
    else:
        return False
    page["items"].append((v, x, th - top - GAP - h))
    page["x"], page["top"], page["low"] = x + max(w, 45.0) + 8.0, top, max(page["low"], top + GAP + h)
    return True


def pdf(drawings: list[dict[str, Any]], paper: str = "A4", rocket: str = "", parts: dict | None = None) -> bytes:
    """STR-07: 1:1 pages. `parts` (rocketstudio.design.build.parts_list) adds the parts list in front."""
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    from ..reports import pdf as P
    if paper not in PAPERS:
        raise DrawingError("BAD_PAPER", f"unknown paper {str(paper)[:20]!r}", "", "choose A4 or Letter")
    drawings = [d for d in drawings if d["kind"] != "side"]                              # larger than any printer: DXF and SVG hold it
    if not drawings and not parts:
        raise DrawingError("NOTHING", "there is nothing to print", "", "choose a template")
    P.register_fonts()
    pw, ph = PAPERS[paper]
    pages = _plan(drawings, paper)
    if len(pages) > MAX_PAGES:
        raise DrawingError("TOO_LARGE", f"these templates need {len(pages)} pages of {paper}", f"the limit is {MAX_PAGES}", "print fewer at a time")
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(pw * mm, ph * mm), invariant=1, pageCompression=1, initialFontName=P.SANS)
    c.setTitle(f"{rocket or 'Rocket'}: build templates")
    c.setCreator("Rocket templates at 1:1")
    c.setViewerPreference("PrintScaling", "None")                                        # asks the print dialog for 100 %
    lists = _list_pages(parts, ph) if parts else []
    total = len(pages) + len(lists)
    no = 0
    for rows in lists:
        no += 1
        _frame(c, P, mm, pw, ph, rocket, "Parts list", no, total)
        _parts_page(c, P, mm, pw, ph, rows)
        c.showPage()
    for p in pages:
        no += 1
        first = p["items"][0][0]
        t = p["tile"]
        name = first["title"] if len(p["items"]) == 1 else f"{len(p['items'])} templates"
        if t:
            name += f", part {chr(65 + t[0]) if t[0] < 26 else t[0] + 1}{t[2] + 1} of {t[1]} × {t[3]}"
        _frame(c, P, mm, pw, ph, rocket, name, no, total)
        ax, ay, tw, th = MARGIN, MARGIN + FOOT, pw - 2 * MARGIN, ph - 2 * MARGIN - HEAD - FOOT
        if t:
            th -= GAP
            _notes(c, P, mm, ax, ay + th + 3.0, first, tw - 32)
            _map(c, mm, ax + tw, ay + th + GAP - 1.0, t)
            _marks(c, mm, ax, ay, tw, th, t)
        c.saveState()
        clip = c.beginPath()
        clip.rect(ax * mm, ay * mm, tw * mm, th * mm)
        c.clipPath(clip, stroke=0, fill=0)
        for d, x, y in p["items"]:
            _draw(c, P, mm, d, ax + x, ay + y)
        c.restoreState()
        if not t:
            for d, x, y in p["items"]:
                h = (d["box"][3] - d["box"][1]) * 1000
                _notes(c, P, mm, ax + x, ay + y + h + 2.4, d, tw - x)
        c.showPage()
    c.save()
    return buf.getvalue()


def _draw(c, P, mm: float, d: dict, x: float, y: float) -> None:
    """One drawing with its lower left corner at (x, y) mm: the only place that turns metres into points."""
    x0, y0 = d["box"][:2]
    k = 1000 * mm
    X = lambda v: (v - x0) * k + x * mm                                                  # noqa: E731
    Y = lambda v: (v - y0) * k + y * mm                                                  # noqa: E731
    c.setStrokeColorRGB(0, 0, 0)
    c.setLineJoin(1)
    for e in d["entities"]:
        if e[0] == "text":
            c.saveState()
            c.setFont(P.SANS, max(e[3] * k * 1.35, 4.0))                                 # the height is that of capitals
            c.setFillColorRGB(0.25, 0.25, 0.25)
            c.translate(X(e[1]), Y(e[2]))
            if len(e) > 6:
                c.rotate(e[6])
            c.drawString(0, 0, str(e[4]))
            c.restoreState()
            continue
        width, dash = PDF_STYLE[e[-1]]
        c.setLineWidth(width * mm)
        c.setDash([v * mm for v in dash] if dash else [])
        if e[0] == "line":
            c.line(X(e[1]), Y(e[2]), X(e[3]), Y(e[4]))
        elif e[0] == "circle":
            c.circle(X(e[1]), Y(e[2]), e[3] * k, stroke=1, fill=0)
        else:
            p = c.beginPath()
            p.moveTo(X(e[1][0][0]), Y(e[1][0][1]))
            for q in e[1][1:]:
                p.lineTo(X(q[0]), Y(q[1]))
            if e[2]:
                p.close()
            c.drawPath(p, stroke=1, fill=0)
    c.setDash([])


def _fit(c, P, text: str, size: float, width: float, font: str) -> str:
    from reportlab.pdfbase.pdfmetrics import stringWidth
    if stringWidth(text, font, size) <= width:
        return text
    while text and stringWidth(text + "…", font, size) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _notes(c, P, mm: float, x: float, y: float, d: dict, width: float) -> None:
    c.setFillColorRGB(0.1, 0.1, 0.1)
    c.setFont(P.SANS_B, 7.5)
    title = _fit(c, P, d["title"], 7.5, width * mm, P.SANS_B)
    c.drawString(x * mm, (y + 2.6) * mm, title)
    c.setFont(P.SANS, 6)
    c.setFillColorRGB(0.3, 0.3, 0.3)
    c.drawString(x * mm, y * mm, _fit(c, P, ". ".join(d["notes"]), 6, width * mm, P.SANS))


def _frame(c, P, mm: float, pw: float, ph: float, rocket: str, name: str, no: int, total: int) -> None:
    """The title strip, and the two bars to check the scale with."""
    c.setFillColorRGB(0.1, 0.1, 0.1)
    c.setFont(P.SANS_B, 10)
    y = ph - MARGIN - 4
    c.drawString(MARGIN * mm, y * mm, _fit(c, P, name, 10, (pw - 2 * MARGIN - 30) * mm, P.SANS_B))
    c.setFont(P.SANS, 8)
    c.drawRightString((pw - MARGIN) * mm, y * mm, f"{no} / {total}")
    c.setFillColorRGB(0.35, 0.35, 0.35)
    c.drawString(MARGIN * mm, (y - 4.5) * mm, _fit(c, P, f"{rocket}. Print at 100 % (actual size), then measure the bar at the bottom." if rocket else
                                                   "Print at 100 % (actual size), then measure the bar at the bottom.", 8, (pw - 2 * MARGIN) * mm, P.SANS))
    c.setStrokeColorRGB(0, 0, 0)
    c.setLineWidth(0.25 * mm)
    c.setDash([])
    for y, length, step, label in ((MARGIN + 6.0, 100.0, 10.0, "100 mm"), (MARGIN + 0.8, 101.6, 25.4, "4 in")):
        c.line(MARGIN * mm, y * mm, (MARGIN + length) * mm, y * mm)
        for i in range(int(round(length / step)) + 1):
            t = 2.4 if i in (0, int(round(length / step))) else 1.4
            c.line((MARGIN + i * step) * mm, y * mm, (MARGIN + i * step) * mm, (y + t) * mm)
        c.setFont(P.SANS, 8)
        c.setFillColorRGB(0.1, 0.1, 0.1)
        c.drawString((MARGIN + length + 2.5) * mm, y * mm, label)


def _marks(c, mm: float, x: float, y: float, w: float, h: float, t: tuple[int, int, int, int]) -> None:
    """Cut marks at the tile's corners and dotted lines where the next tile's edge comes to lie."""
    col, cols, row, rows = t
    c.setStrokeColorRGB(0.35, 0.35, 0.35)
    c.setLineWidth(0.15 * mm)
    c.setDash([])
    for cx, sx in ((x, 1), (x + w, -1)):
        for cy, sy in ((y, 1), (y + h, -1)):
            c.line(cx * mm, cy * mm, (cx + 5 * sx) * mm, cy * mm)
            c.line(cx * mm, cy * mm, cx * mm, (cy + 5 * sy) * mm)
    c.setDash([0.6 * mm, 1.4 * mm])
    if col + 1 < cols:
        c.line((x + w - OVERLAP) * mm, y * mm, (x + w - OVERLAP) * mm, (y + h) * mm)
    if row + 1 < rows:
        c.line(x * mm, (y + OVERLAP) * mm, (x + w) * mm, (y + OVERLAP) * mm)
    c.setDash([])


def _map(c, mm: float, right: float, top: float, t: tuple[int, int, int, int]) -> None:
    col, cols, row, rows = t
    s = min(28.0 / cols, 7.0 / rows, 6.0)
    c.setStrokeColorRGB(0.35, 0.35, 0.35)
    c.setLineWidth(0.12 * mm)
    for i in range(cols):
        for j in range(rows):
            on = (i, j) == (col, row)
            c.setFillColorRGB(*((0.35,) * 3 if on else (1, 1, 1)))
            c.rect((right - (cols - i) * s) * mm, (top - (j + 1) * s) * mm, s * mm, s * mm, stroke=1, fill=1)


COLS = ((0.0, 62.0, "l", "Part"), (64.0, 12.0, "r", "Pieces"), (79.0, 58.0, "l", "Material"), (140.0, 24.0, "r", "Mass, g"), (167.0, 10.0, "r", "Have"))
ROW_MM = 5.6


def _list_pages(parts: dict, ph: float) -> list[list[tuple]]:
    """The parts list cut into pages: ("head", stage) | ("row", part) | ("sum", totals)."""
    lines: list[tuple] = []
    for s in parts["stages"]:
        lines.append(("head", s["name"]))
        lines += [("row", r) for r in parts["rows"] if r["stage"] == s["id"]]
        lines.append(("sum", s))
    n = int((ph - 2 * MARGIN - HEAD - FOOT) / ROW_MM) - 1
    return [lines[i:i + n] for i in range(0, len(lines), n)] or [[]]


def _parts_page(c, P, mm: float, pw: float, ph: float, lines: list[tuple]) -> None:
    y = ph - MARGIN - HEAD - 3
    c.setFont(P.SANS_B, 8)
    c.setFillColorRGB(0.1, 0.1, 0.1)

    def cells(vals: tuple, font: str) -> None:
        for (x, w, side, _), v in zip(COLS, vals):
            t = _fit(c, P, str(v), 8, w * mm, font)
            (c.drawString if side == "l" else c.drawRightString)((MARGIN + x + (w if side == "r" else 0)) * mm, y * mm, t)
    cells(tuple(k[3] for k in COLS), P.SANS_B)
    c.setStrokeColorRGB(0.6, 0.6, 0.6)
    c.setLineWidth(0.15 * mm)
    for kind, v in lines:
        y -= ROW_MM
        if kind == "head":
            c.setFont(P.SANS_B, 9)
            c.drawString(MARGIN * mm, y * mm, _fit(c, P, v, 9, (pw - 2 * MARGIN) * mm, P.SANS_B))
            continue
        c.setFont(P.SANS, 8)
        if kind == "row":
            q = v["quantity"]
            cells((v["name"], int(q) if float(q).is_integer() else q, v["material"], "" if v["mass_kg"] is None else f"{v['mass_kg'] * 1000:.1f}", ""), P.SANS)
            c.rect((MARGIN + 171.0) * mm, (y - 0.7) * mm, 3.2 * mm, 3.2 * mm, stroke=1, fill=0)
            if v["done"]:
                c.line((MARGIN + 171.6) * mm, (y + 0.8) * mm, (MARGIN + 172.4) * mm, y * mm)
                c.line((MARGIN + 172.4) * mm, y * mm, (MARGIN + 173.8) * mm, (y + 2.0) * mm)
        else:
            c.line(MARGIN * mm, (y + 4.0) * mm, (pw - MARGIN) * mm, (y + 4.0) * mm)
            c.setFont(P.SANS_B, 8)
            cells((f"Together, {v['rows']} kinds of part", "", "", f"{v['mass_kg'] * 1000:.1f}", ""), P.SANS_B)
