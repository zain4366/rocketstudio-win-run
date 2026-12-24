"""PDF writer of the report model (RPT-01, RPT-06, UX-RP3; T17, ADR-017: reportlab).

Light theme always (UI_SPEC 5.16 RP1), A4 or Letter, Inter and JetBrains Mono embedded as TrueType subsets (the UI's own faces,
OFL-1.1, bundled in reports/fonts), plots as vector drawings (reports.plots), tables split cleanly across pages with their header
row repeated, a footer with the project name, the report, and "Page x / y" on every page (UX-RP3). Nothing is read from outside
the app and nothing is fetched: the fonts are local files and the only image is the user's logo (SET-08), kept in the settings.

The writer records the page every number lands on (Num.page), so the manifest says where to find each number in the PDF and the
preview can place it on the same page (verify_T17 R1, R2).

T25: a report of several parts starts each on a new page; a list of contents is printed with the pages the parts land on (the
document is laid out again until those numbers stand still); a flight changed by a plugin is marked at the top of every page.
"""

from __future__ import annotations

import io
import threading
from pathlib import Path
from xml.sax.saxutils import escape

from .doc import Document, Num
from . import pictures, plots

FONT_DIR = Path(__file__).resolve().parent / "fonts"
SANS, SANS_B, MONO, MONO_B = "RS-Sans", "RS-Sans-SemiBold", "RS-Mono", "RS-Mono-Medium"
FONT_FILES = {SANS: "Inter-Regular.ttf", SANS_B: "Inter-SemiBold.ttf", MONO: "JetBrainsMono-Regular.ttf", MONO_B: "JetBrainsMono-Medium.ttf"}
INK, MUTED, RULE, ACCENT = "#1d2330", "#5b6474", "#c9cfd9", "#1f5fd6"
TONES = {"warning": ("#fff4dc", "#a36b00"), "stale": ("#fff4dc", "#a36b00"), "info": ("#e8f0fe", "#1f5fd6"),
         "error": ("#fde8e8", "#b42318"), "ok": ("#e6f4ec", "#127a4a")}
_lock = threading.Lock()
_registered = False


def register_fonts() -> None:
    global _registered
    with _lock:
        if _registered:
            return
        from reportlab.lib.fonts import addMapping
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        for name, f in FONT_FILES.items():
            pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / f)))
        for fam, reg, bold in ((SANS, SANS, SANS_B), (MONO, MONO, MONO_B)):
            addMapping(fam, 0, 0, reg)
            addMapping(fam, 1, 0, bold)
            addMapping(fam, 0, 1, reg)
            addMapping(fam, 1, 1, bold)
        # reportlab.graphics starts every Drawing with Times-Roman in its state, which would add a font that is not embedded
        from reportlab.graphics import shapes
        shapes.STATE_DEFAULTS["fontName"] = SANS
        _registered = True


def _runs_xml(runs, mono_bold: bool = False) -> tuple[str, list[Num]]:
    parts, nums = [], []
    for r in runs:
        if isinstance(r, Num):
            nums.append(r)
            face = MONO_B if mono_bold else MONO
            if r.role == "label":                                # names, dates, IDs: ordinary text, not a figure
                face = SANS_B if mono_bold else SANS
            t = escape(r.text)
            if r.role != "label" and len(r.text) <= 24:          # a number and its unit never part at a line end
                t = t.replace(" ", "&nbsp;")
            parts.append(f'<font face="{face}">{t}</font>')
        else:
            parts.append(escape(str(r)))
    return "".join(parts), nums


PASSES = 5                                # layouts tried until the contents name the right pages (two are enough in practice)


def write(doc: Document) -> tuple[bytes, int]:
    """Build the PDF. Returns (bytes, pages). Sets Num.page on every number and _page on blocks, sections and parts."""
    rows = [r for s in doc.sections for b in s.blocks if b.type == "contents" for r in b.data["rows"]]
    for _ in range(PASSES):
        out = _write(doc)
        now = [str(getattr(r["of"], "_page", 0)) for r in rows]
        if now == [r["num"].text for r in rows]:
            return out
        for r, t in zip(rows, now):
            r["num"].text = t
        _forget_pages(doc)
    raise RuntimeError("the contents did not settle")                                            # a page number that moves its own page


def _forget_pages(doc: Document) -> None:
    doc.fmt.nums = [n for n in doc.fmt.nums if not n.key.startswith(("footer.", "mark.p"))]      # written while drawing: written again
    for n in doc.fmt.nums:
        n.page = 0
    for x in [*doc.sections, *doc.parts()]:
        x._page = 0
    for s in doc.sections:
        for b in s.blocks:
            b.data.pop("_page", None)


def _logo(doc: Document, st: dict):
    """The user's logo (SET-08) as a flowable at most 45 mm by 18 mm, or None. A picture that cannot be read is left out."""
    if not doc.logo:
        return None
    import base64
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image
    try:
        raw = base64.b64decode(doc.logo.split(",", 1)[1])
        w, h = ImageReader(io.BytesIO(raw)).getSize()
        k = min(45 * mm / w, 18 * mm / h)
        im = Image(io.BytesIO(raw), width=w * k, height=h * k)
    except Exception:  # noqa: BLE001 - a broken picture must not cost the user the report
        return None
    im.hAlign = "LEFT"
    return im


def _write(doc: Document) -> tuple[bytes, int]:
    register_fonts()
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4, LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table,
                                    TableStyle)

    size = LETTER if doc.page_size == "Letter" else A4
    ParagraphStyle.defaults["splitLongWords"] = 0      # never break inside a word: a number must stay whole for the reader
    st = {
        "title": ParagraphStyle("t", fontName=SANS_B, fontSize=18, leading=22, textColor=HexColor(INK), spaceAfter=2),
        "subtitle": ParagraphStyle("st", fontName=SANS, fontSize=10.5, leading=14, textColor=HexColor(MUTED), spaceAfter=8),
        "part": ParagraphStyle("p", fontName=SANS_B, fontSize=15.5, leading=20, textColor=HexColor(ACCENT), spaceAfter=4),
        "h": ParagraphStyle("h", fontName=SANS_B, fontSize=12.5, leading=16, textColor=HexColor(INK), spaceBefore=10, spaceAfter=4),
        "body": ParagraphStyle("b", fontName=SANS, fontSize=9.2, leading=12.5, textColor=HexColor(INK)),
        "small": ParagraphStyle("s", fontName=SANS, fontSize=8, leading=10.5, textColor=HexColor(INK)),
        "group": ParagraphStyle("g", fontName=SANS_B, fontSize=9, leading=12, textColor=HexColor(ACCENT), spaceBefore=4),
        "muted": ParagraphStyle("m", fontName=SANS, fontSize=8, leading=10.5, textColor=HexColor(MUTED)),
        "cell": ParagraphStyle("c", fontName=SANS, fontSize=8.6, leading=11, textColor=HexColor(INK)),
        "head": ParagraphStyle("hd", fontName=SANS_B, fontSize=8.2, leading=10.5, textColor=HexColor(INK)),
        "kpil": ParagraphStyle("kl", fontName=SANS_B, fontSize=7, leading=9, textColor=HexColor(MUTED)),
        "kpiv": ParagraphStyle("kv", fontName=MONO_B, fontSize=12.5, leading=15, textColor=HexColor(INK)),
    }

    class NumPara(Paragraph):
        """A paragraph that knows its numbers; when platypus splits it across pages each part keeps the numbers it holds."""

        def __init__(self, text, style, nums=(), **parts):          # split() makes both parts with bulletText and frags
            super().__init__(text, style, **parts)
            self._rs_nums = list(nums)

        def split(self, availWidth, availHeight):
            parts = super().split(availWidth, availHeight)
            rest = list(self._rs_nums)
            for p in parts:
                txt = p.getPlainText().replace(" ", " ")
                mine = []
                for n in list(rest):
                    i = txt.find(n.text)
                    if i >= 0:
                        mine.append(n)
                        txt = txt[:i] + txt[i + len(n.text):]
                        rest.remove(n)
                p._rs_nums = mine
            if parts:
                parts[-1]._rs_nums = parts[-1]._rs_nums + rest
            return parts

    def para(runs, style="body", bold=False):
        xml, nums = _runs_xml(runs, bold)
        return NumPara(xml or "&nbsp;", st[style], nums)

    class PlotFlowable(Flowable):
        def __init__(self, spec):
            super().__init__()
            self.spec = spec
            self.d = plots.drawing(spec, SANS, MONO)
            self._rs_nums = [t["num"] for ax in ("x", "y") for t in spec["ticks"][ax]] + list(spec.get("_legend") or [])

        def wrap(self, aw, ah):
            self.scale = min(1.0, aw / self.d.width)
            return self.d.width * self.scale, self.d.height * self.scale

        def draw(self):
            self.canv.saveState()
            self.canv.scale(self.scale, self.scale)
            self.d.drawOn(self.canv, 0, 0)
            self.canv.restoreState()

    class PictureFlowable(Flowable):
        def __init__(self, spec):
            super().__init__()
            self.d = pictures.drawing(spec, SANS_B)

        def wrap(self, aw, ah):
            self.scale = min(1.0, aw / self.d.width)
            return self.d.width * self.scale, self.d.height * self.scale

        draw = PlotFlowable.draw

    def _no_orphans(items: list) -> list:
        """Headings stay with what they head. Reportlab's own keepWithNext moves a long table to the next page whole and leaves its
        heading behind; so a heading joins a plot's or a drawing's block, and before a table or a text it starts a new page when
        less than a few lines would fit under it."""
        done, run, heads = [], [], 0
        for x in items:
            if isinstance(x, Marker) or getattr(x, "style", None) in (st["part"], st["h"], st["group"]):
                run.append(x)
                heads += not isinstance(x, Marker)
            elif heads and isinstance(x, Spacer):
                run.append(x)
            elif not heads:
                done += [*run, x]
                run = []
            elif isinstance(x, KeepTogether):
                done.append(KeepTogether([*run, *x._content]))
                run, heads = [], 0
            else:
                done += [CondPageBreak(24 * heads + 88), *run, x]
                run, heads = [], 0
        return done + run

    class Marker(Flowable):
        """Zero-size flowable that records the page a block or section starts on."""

        def __init__(self, target):
            super().__init__()
            self.target = target

        def wrap(self, aw, ah):
            return 0, 0

        def draw(self):
            pass

    base_tbl = [("FONT", (0, 0), (-1, -1), SANS, 8.6), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    frame_w = size[0] - 36 * mm

    def block_flowables(b) -> list:
        t, d = b.type, b.data
        out: list = [Marker(d)]
        if t == "para":
            out.append(para(d["runs"], d.get("style", "body")))
            out.append(Spacer(1, 3))
        elif t == "kv":
            cols = max(1, int(d.get("cols", 1)))
            rows, cur = [], []
            for lab, val in d["rows"]:
                cur += [para(lab, "head"), para(val, "cell")]
                if len(cur) == 2 * cols:
                    rows.append(cur)
                    cur = []
            if cur:
                rows.append(cur + [para([""], "cell")] * (2 * cols - len(cur)))
            lw, vw = 0.38 * frame_w / cols, 0.62 * frame_w / cols
            tb = Table(rows, colWidths=[lw, vw] * cols, splitByRow=1)
            tb.setStyle(TableStyle(base_tbl + [("LINEBELOW", (0, 0), (-1, -1), 0.4, HexColor(RULE))]))
            out += [tb, Spacer(1, 6)]
        elif t == "table":
            ncol = len(d["header"])
            if any(isinstance(r, Num) for h in d["header"] for r in h):
                raise ValueError("table headers carry no numbers (they repeat on every page)")
            rows = [[para(h, "head") for h in d["header"]]]
            al = d.get("align") or []
            for r in d["rows"]:
                rows.append([para(c, "cell") for c in r])
            w = d.get("widths")
            widths = [frame_w * x for x in w] if w else [frame_w / ncol] * ncol
            tb = Table(rows, colWidths=widths, repeatRows=1, splitByRow=1)
            style = base_tbl + [("LINEBELOW", (0, 0), (-1, 0), 0.8, HexColor(INK)), ("LINEBELOW", (0, 1), (-1, -1), 0.3, HexColor(RULE))]
            for i, a in enumerate(al):
                if a == "right":
                    style.append(("ALIGN", (i, 0), (i, -1), "RIGHT"))
            tb.setStyle(TableStyle(style))
            out += [tb, Spacer(1, 6)]
        elif t == "kpis":
            items = d["items"]
            n = max(1, len(items))
            cells = [[para([lab.upper()], "kpil") for lab, _ in items], [para(v, "kpiv", True) for _, v in items]]
            tb = Table(cells, colWidths=[frame_w / n] * n)
            tb.setStyle(TableStyle(base_tbl + [("BOX", (0, 0), (-1, -1), 0.5, HexColor(RULE)),
                                               ("LINEAFTER", (0, 0), (-2, -1), 0.5, HexColor(RULE))]))
            out += [tb, Spacer(1, 8)]
        elif t == "plot":
            out.append(KeepTogether([para([d["title"]], "head"), Spacer(1, 2), PlotFlowable(d), Spacer(1, 8)]))
        elif t == "picture":
            out.append(KeepTogether([para([d["title"]], "head"), Spacer(1, 2), PictureFlowable(d), Spacer(1, 6)]))
        elif t == "contents":
            tb = Table([[para(r["text"], "cell"), para([r["num"]], "cell")] for r in d["rows"]], colWidths=[0.9 * frame_w, 0.1 * frame_w], splitByRow=1)
            tb.setStyle(TableStyle(base_tbl + [("LINEBELOW", (0, 0), (-1, -1), 0.3, HexColor(RULE))]))
            out += [tb, Spacer(1, 6)]
        elif t == "callout":
            fill, edge = TONES.get(d.get("tone"), TONES["info"])
            tb = Table([[para(d["runs"], "small")]], colWidths=[frame_w])
            tb.setStyle(TableStyle(base_tbl + [("BACKGROUND", (0, 0), (-1, -1), HexColor(fill)),
                                               ("LINEBEFORE", (0, 0), (0, -1), 2.2, HexColor(edge)),
                                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
            out += [tb, Spacer(1, 6)]
        elif t == "signoff":
            boxes = d["boxes"]
            n = max(1, len(boxes))
            cells = [[para([b], "head") for b in boxes], [para(["Sign at the pad"], "muted") for _ in boxes],
                     [para([""], "cell") for _ in boxes], [para(["Name and date"], "muted") for _ in boxes]]
            tb = Table(cells, colWidths=[frame_w / n] * n, rowHeights=[None, None, 34, None])
            tb.setStyle(TableStyle(base_tbl + [("BOX", (0, 0), (-1, -1), 0.8, HexColor(INK)),
                                               ("LINEAFTER", (0, 0), (-2, -1), 0.8, HexColor(INK)),
                                               ("LINEBELOW", (0, 2), (-1, 2), 0.5, HexColor(MUTED))]))
            out += [KeepTogether([tb]), Spacer(1, 6)]
        return out

    story: list = []
    cv = doc.cover
    logo = _logo(doc, st)
    if logo is not None:
        story += [logo, Spacer(1, 6)]
    story.append(para([doc.fmt.label(doc.title, "footer.title") if any(ch.isdigit() for ch in doc.title) else doc.title], "title"))
    sub = [doc.subtitle] if not isinstance(doc.subtitle, list) else doc.subtitle
    story.append(para(sub, "subtitle"))
    meta_rows = [(k, v) for k, v in (doc.meta.get("rows") or [])]
    if cv:
        meta_rows = [(k, v) for k, v in (cv.get("rows") or [])] + meta_rows
    if meta_rows:
        from .doc import Block
        story += block_flowables(Block("kv", {"rows": [(_l(a), _l(b)) for a, b in meta_rows], "cols": 2}))
    part = None
    for s in doc.sections:
        if s.part is not part:
            part = s.part
            if part is not None:
                story += [PageBreak(), Marker(part), para([part.title], "part")]
        story.append(Marker(s))
        if not doc.repeats_part(s):
            story.append(para([s.title], "h"))
        for b in s.blocks:
            story += block_flowables(b)

    story = _no_orphans(story)

    pages_state: list = []
    fmt = doc.fmt
    footer_left = doc.meta.get("footer") or doc.title

    class RSCanvas(Canvas):
        """Deferred page drawing so the footer can say "Page x / y" (UX-RP3)."""

        def __init__(self, *a, **k):
            k.setdefault("initialFontName", SANS)
            super().__init__(*a, **k)
            self._saved = []
            self.setTitle(doc.title)
            self.setAuthor(str(doc.cover.get("author_text") or ""))
            from ..core.appinfo import app_ref
            self.setCreator(f"{app_ref().get('name', '')} report engine (reportlab)".strip())
            self.setSubject(doc.subtitle if isinstance(doc.subtitle, str) else "")

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved)
            for i, state in enumerate(self._saved, 1):
                self.__dict__.update(state)
                self._footer(i, total)
                Canvas.showPage(self)
            Canvas.save(self)

        def _footer(self, i, total):
            w, h = self._pagesize
            self.saveState()
            self.setStrokeColor(HexColor(RULE))
            self.setLineWidth(0.5)
            self.line(18 * mm, 14 * mm, w - 18 * mm, 14 * mm)
            self.setFillColor(HexColor(MUTED))
            self.setFont(SANS, 7.5)
            left = footer_left
            if isinstance(left, Num) or any(ch.isdigit() for ch in str(left)):
                n = fmt.label(left.text if isinstance(left, Num) else str(left), f"footer.project.p{i}")
                n.page = i
                left = n.text
            self.drawString(18 * mm, 10 * mm, str(left))
            pg = fmt.label(f"Page {i} / {total}", f"footer.page.p{i}")
            pg.page = i
            self.drawRightString(w - 18 * mm, 10 * mm, pg.text)
            if doc.marks:                                                      # T25 (FLT-16): on every page, never dropped for room
                self.setFillColor(HexColor(TONES["warning"][1]))
                for k, text in enumerate(doc.marks):
                    n = fmt.label(text, f"mark.p{i}.{k}")
                    n.page = i
                    size = min(7.5, 7.5 * (w - 36 * mm) / max(1.0, self.stringWidth(text, SANS_B, 7.5)))
                    self.setFont(SANS_B, size)
                    self.drawRightString(w - 18 * mm, h - 8 * mm - 8.5 * k, text)
            self.restoreState()

    page_box = {"n": 0}
    pending: list = []

    class Doc(BaseDocTemplate):
        def afterFlowable(self, flowable):
            pg = self.page
            page_box["n"] = max(page_box["n"], pg)
            for n in getattr(flowable, "_rs_nums", []) or []:
                if not n.page:
                    n.page = pg
            cells = getattr(flowable, "_cellvalues", None)
            if cells:
                for row in cells:
                    for c in row:
                        for x in (c if isinstance(c, (list, tuple)) else [c]):
                            for n in getattr(x, "_rs_nums", []) or []:
                                if not n.page:
                                    n.page = pg
            # a block or section starts on the page of its first drawn flowable after its marker: a marker drawn at the foot of a
            # page whose block (a plot kept together, a heading kept with the next) moves on to the next page takes that page
            if isinstance(flowable, Marker):
                pending.append(flowable.target)
                return
            if isinstance(flowable, Spacer) or not pending or type(flowable).__name__ in ("PageBreak", "FrameBreak", "CondPageBreak"):
                return
            for t in pending:
                if isinstance(t, dict):
                    t.setdefault("_page", pg)
                elif not getattr(t, "_page", 0):
                    t._page = pg
            pending.clear()

    buf = io.BytesIO()
    dt = Doc(buf, pagesize=size, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=max(16 * mm, 11 * mm + 8.5 * len(doc.marks)), bottomMargin=20 * mm,
             title=doc.title, initialFontName=SANS)
    frame = Frame(dt.leftMargin, dt.bottomMargin, dt.width, dt.height, id="body", leftPadding=0, rightPadding=0, topPadding=0,
                  bottomPadding=0)
    dt.addPageTemplates([PageTemplate(id="page", frames=[frame])])
    dt.build(story, canvasmaker=RSCanvas)
    pages = max(page_box["n"], 1)
    # rows of tables and key-value blocks take the page of their first number (the preview splits them the same way)
    for s in doc.sections:
        for b in s.blocks:
            if b.type in ("table", "kv"):
                cur = b.data.get("_page", 0)
                rp = []
                for r in (b.data["rows"] if b.type == "table" else [list(x) for x in b.data["rows"]]):
                    ps = [x.page for c in r for x in c if isinstance(x, Num) and x.page]
                    cur = min(ps) if ps else cur
                    rp.append(cur)
                b.data["row_pages"] = rp
    return buf.getvalue(), pages


def _l(x):
    return x if isinstance(x, list) else [x]
