"""The report document model and its number manifest (RPT-01, RPT-06, EXP-04, UX-RP1..RP3; T17, ADR-017).

A report is built once as a document model: sections of blocks (paragraphs, key-value tables, tables, KPI rows, plots, call-outs,
sign-off boxes) whose numbers are `Num` objects. Every number printed in a report, the page numbers and dates included, is a Num,
and every quantity Num is formatted by the same function the user interface uses (rocketstudio.api.ui_routes._format_one, the
code behind POST /v1/units/format), with the same unit system, overrides and scientific-notation preference as the screen
(app/ui/shell/js/format.js format()). The PDF writer (reports.pdf) and the live preview (the Reports page) both draw this one
model, so the preview shows the PDF's numbers; the manifest records each number's page in the PDF (verify_T17 R1, R2).

The model is plain JSON (to_json) for the preview: text runs are strings, numbers are {"n": index into the manifest}.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from ..api.ui_routes import _format_one


@dataclass
class Num:
    key: str
    text: str
    role: str = "quantity"              # quantity | number | label (page numbers, dates, versions, IDs) | tick
    format: dict | None = None          # the formatter item (quantity / number) that produced `text`
    value: float | None = None          # SI value (quantity) or the plain number
    screen: str | None = None           # "<page id>#<element id>": where the same number stands on a module page
    page: int = 0                       # page in the PDF (set by the writer)

    def as_dict(self) -> dict:
        d = {"key": self.key, "text": self.text, "role": self.role, "page": self.page}
        if self.format is not None:
            d["format"] = self.format
        if self.value is not None:
            d["value"] = self.value
        if self.screen:
            d["screen"] = self.screen
        return d


class Formatter:
    """The UI's number formatting (format.js format(), UX-NF1) for one unit-system preference set, recording a manifest."""

    def __init__(self, prefs: dict | None = None):
        p = prefs or {}
        self.system = "Imperial" if p.get("unit_system") == "Imperial" else ("Custom" if p.get("unit_system") == "Custom" else "SI")
        self.prefs_overrides = dict(p.get("unit_overrides") or {})
        self.sci = p.get("sci_notation") is not False
        self.nums: list[Num] = []

    # format.js systemOpts() + format(): SI/Imperial ignore the per-quantity overrides unless the item brings its own;
    # Custom merges the user's overrides with the item's
    def item(self, value: float, kind: str, opts: dict | None = None) -> dict:
        o = dict(opts or {})
        full = {"system": "Imperial" if self.system == "Imperial" else "SI", "overrides": self.prefs_overrides, "sci": self.sci,
                "value": float(value), "kind": kind, **o}
        if self.system != "Custom":
            full["overrides"] = o.get("overrides") or {}
        else:
            full["overrides"] = {**self.prefs_overrides, **(o.get("overrides") or {})}
        return full

    def _add(self, n: Num) -> Num:
        self.nums.append(n)
        return n

    def q(self, value: Any, kind: str, key: str, opts: dict | None = None, screen: str | None = None) -> Num | str:
        """A quantity with its unit, or the text "—" (no number) when the value is missing or not finite."""
        if not _finite(value):
            return "—"
        it = self.item(float(value), kind, opts)
        text = _format_one(dict(it), it["system"], it["overrides"], it["sci"])["text"]
        return self._add(Num(key=key, text=text, format=it, value=float(value), screen=screen))

    def n(self, value: Any, key: str, sig: int = 4, screen: str | None = None) -> Num | str:
        """A plain number (counts, ratios without unit) through the formatter's "number" format."""
        if not _finite(value):
            return "—"
        it = {"format": "number", "value": float(value), "sig": int(sig), "sci": self.sci}
        text = _format_one(dict(it), "SI", None, self.sci)["text"]
        return self._add(Num(key=key, text=text, role="number", format=it, value=float(value), screen=screen))

    def label(self, text: str, key: str) -> Num:
        """Text that holds digits but is not a quantity: page numbers, dates, versions, IDs, motor designations."""
        return self._add(Num(key=key, text=str(text), role="label"))

    def tick(self, value: float, key: str, sig: int = 3) -> Num:
        it = {"format": "number", "value": float(value), "sig": int(sig), "sci": self.sci}
        text = _format_one(dict(it), "SI", None, self.sci)["text"]
        return self._add(Num(key=key, text=text, role="tick", format=it, value=float(value)))

    def unit_text(self, kind: str, opts: dict | None = None) -> str:
        """The display unit of a kind (for plot axes and table headers), as the screen shows it."""
        it = self.item(1.0, kind, opts)
        return _format_one(dict(it), it["system"], it["overrides"], it["sci"]).get("unit_text", "")

    def to_si_factor(self, kind: str, opts: dict | None = None) -> tuple[str, float, float]:
        """(unit text, scale, offset) so that display = SI * scale + offset, from the formatter itself."""
        it = self.item(0.0, kind, opts)
        a = _format_one(dict(it), it["system"], it["overrides"], it["sci"])
        it1 = self.item(1.0, kind, opts)
        b = _format_one(dict(it1), it1["system"], it1["overrides"], it1["sci"])
        off = float(a.get("value_in_unit", 0.0))
        return b.get("unit_text", ""), float(b.get("value_in_unit", 1.0)) - off, off


def _finite(x: Any) -> bool:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return False
    return f == f and f not in (float("inf"), float("-inf")) and not isinstance(x, bool)


Run = str | Num            # a text run or a number


@dataclass
class Block:
    type: str
    data: dict = field(default_factory=dict)


@dataclass
class Section:
    id: str
    title: str
    blocks: list[Block] = field(default_factory=list)

    def para(self, *runs: Run, style: str = "body") -> "Section":
        self.blocks.append(Block("para", {"runs": list(runs), "style": style}))
        return self

    def kv(self, rows: Iterable[tuple[Any, Any]], cols: int = 1) -> "Section":
        self.blocks.append(Block("kv", {"rows": [(_runs(a), _runs(b)) for a, b in rows], "cols": cols}))
        return self

    def table(self, header: list[Any], rows: list[list[Any]], widths: list[float] | None = None, align: list[str] | None = None) -> "Section":
        self.blocks.append(Block("table", {"header": [_runs(h) for h in header], "rows": [[_runs(c) for c in r] for r in rows],
                                           "widths": widths, "align": align}))
        return self

    def kpis(self, items: list[tuple[str, Any]]) -> "Section":
        self.blocks.append(Block("kpis", {"items": [(lab, _runs(v)) for lab, v in items]}))
        return self

    def plot(self, spec: dict) -> "Section":
        self.blocks.append(Block("plot", spec))
        return self

    def callout(self, tone: str, *runs: Run) -> "Section":
        self.blocks.append(Block("callout", {"tone": tone, "runs": list(runs)}))
        return self

    def signoff(self, boxes: list[str]) -> "Section":
        self.blocks.append(Block("signoff", {"boxes": list(boxes)}))
        return self


def _runs(x: Any) -> list[Run]:
    if isinstance(x, list):
        return x
    if isinstance(x, (Num, str)):
        return [x]
    return ["—" if x is None else str(x)]


@dataclass
class Document:
    kind: str
    title: str
    subtitle: str
    fmt: Formatter
    meta: dict = field(default_factory=dict)            # project, revision, units, created (label Nums), version
    status: dict = field(default_factory=dict)          # {fresh, stale_modules: [{id, title}], unsolved: [...], quoted: [...]}
    cover: dict = field(default_factory=dict)           # UX-RP1 cover fields: title, author, organisation, date
    sections: list[Section] = field(default_factory=list)
    page_size: str = "A4"

    def section(self, sid: str, title: str) -> Section:
        s = Section(sid, title)
        self.sections.append(s)
        return s

    def manifest(self) -> list[dict]:
        return [n.as_dict() for n in self.fmt.nums]

    def to_json(self) -> dict:
        idx = {id(n): i for i, n in enumerate(self.fmt.nums)}

        def runs(rs):
            return [{"n": idx[id(r)]} if isinstance(r, Num) else str(r) for r in rs]

        def block(b: Block) -> dict:
            d = dict(b.data)
            if b.type == "para":
                d["runs"] = runs(d["runs"])
            elif b.type == "kv":
                d["rows"] = [[runs(a), runs(v)] for a, v in d["rows"]]
            elif b.type == "table":
                d["header"] = [runs(h) for h in d["header"]]
                d["rows"] = [[runs(c) for c in r] for r in d["rows"]]
            elif b.type == "kpis":
                d["items"] = [[lab, runs(v)] for lab, v in d["items"]]
            elif b.type == "callout":
                d["runs"] = runs(d["runs"])
            elif b.type == "plot":
                d = {k: v for k, v in d.items() if k not in ("series_si",)}
                d["ticks"] = {ax: [{"pos": t["pos"], "n": idx[id(t["num"])]} for t in ts] for ax, ts in (b.data.get("ticks") or {}).items()}
            return {"type": b.type, **d, "page": b.data.get("_page", 0)}

        def clean(d):
            return {k: v for k, v in d.items() if not k.startswith("_")}

        return {"kind": self.kind, "title": self.title, "subtitle": self.subtitle, "page_size": self.page_size,
                "meta": {k: (runs([v]) if isinstance(v, Num) else v) for k, v in self.meta.items()},
                "cover": {k: (runs([v]) if isinstance(v, Num) else v) for k, v in self.cover.items()},
                "status": self.status,
                "sections": [{"id": s.id, "title": s.title, "page": getattr(s, "_page", 0),
                              "blocks": [clean(block(b)) for b in s.blocks]} for s in self.sections],
                "numbers": [{"text": n.text, "page": n.page, "key": n.key, "role": n.role, **({"screen": n.screen} if n.screen else {})}
                            for n in self.fmt.nums]}
