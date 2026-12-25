"""PDF reports (RPT-01 solid motor, flight and design review; RPT-06 flight card; EXP-04 design diff; UX-RP1..RP3; T17), and since T25 the
combined review of every module (RPT-01), the failure table (CERT-10), the document packs (CERT-02, CERT-03) and every one of them as a single
HTML file (RPT-05, reports.html).

    result = build(kind, sc, options)

`sc` is the sidecar (or any object with .session, a ProjectSession, and .prefs); options:
    sections    ids of the sections to include (UX-RP1 checklist; default all), in the order given (drag order)
    cover       {author, organisation, date}
    page_size   "A4" (default) or "Letter"
    card        the flight card's fields (default: the project's fly-day card); cert {org, level}
    diff        {"a": source, "b": source} for the design diff; a source is {"current": true}, {"path": file}, {"text": json,
                "name": label} or {"undo": n} (an undo checkpoint of the open project: inputs only)
    docs        the documents of a pack, by id (default: the project's choice, else all that the pack has)
    html        also write the report as one HTML file ("html" in the result)
The result: pdf bytes, pages, the document model as JSON (the live preview draws it, UX-RP2), the manifest of every printed
number with its page (verify_T17 R1), the status of the modules it quotes (stale propagation), the pages that hold plots.
Engine: reportlab (ADR-017), fully offline.
"""

from __future__ import annotations

import time
from typing import Any

from .doc import Document, Formatter, Num
from .kinds import BUILDERS, KINDS, SECTIONS, SUBTITLES, Ctx, T, _details, _stale_section, doc_for, quoted_status
from . import full as _full

SECTIONS["full_review"], BUILDERS["full_review"] = _full.FULL_SECTIONS, _full.build_full
SECTIONS["fmea"] = [("fmea", "Failure modes and effects")]
SECTIONS.update({k: [] for k in ("l1_package", "l2_package", "l3_package", "competition_pack")})     # their documents are picked, not sections


class ReportError(ValueError):
    def __init__(self, code: str, message: str, field: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.field, self.fix = code, message, field, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": "", "fix": self.fix, "field": self.field}


def kinds() -> list[dict]:
    return [{"id": k, "title": v["title"], "page": v["page"], "sections": [{"id": s, "title": t} for s, t in SECTIONS[k]]}
            for k, v in KINDS.items()]


def _prefs(sc: Any) -> dict:
    try:
        return sc.prefs.get()
    except Exception:  # noqa: BLE001 - a headless caller without preferences gets the defaults (SI)
        return {}


def build(kind: str, sc: Any, options: dict | None = None) -> dict:
    from . import pdf
    from ..cert import packs
    if kind not in KINDS:
        raise ReportError("UNKNOWN_KIND", f"no report kind {kind!r}", "kind", "one of: " + ", ".join(KINDS))
    o = dict(options or {})
    t0 = time.perf_counter()
    fmt = Formatter(_prefs(sc))
    page_size = o.get("page_size") if o.get("page_size") in ("A4", "Letter") else "A4"
    doc = doc_for(kind, fmt, page_size)
    ctx = Ctx(sc, fmt)
    all_ids = [s for s, _ in SECTIONS[kind]]
    sel_order = [s for s in (o.get("sections") or all_ids) if s in all_ids]
    sel = set(sel_order)
    fly = {}
    try:
        fly = sc.session.fly_day()
    except Exception:  # noqa: BLE001
        fly = {}
    cover = {**(fly.get("reports") or {}).get("cover", {}), **(o.get("cover") or {})}
    doc.logo = str(((_prefs(sc).get("report_defaults") or {}).get("logo")) or "")
    card_fields = None
    if kind == "flight_card":
        from .flightcard import build_card
        from ..cert import load_rules  # noqa: F401  (the certification text comes from the dated rules file)
        card = dict(fly.get("card") or {})
        card.update(o.get("card") or {})
        cert = dict(fly.get("cert") or {})
        cert.update(o.get("cert") or {})
        card_fields = build_card(ctx, doc, card, cert)
    elif kind == "design_diff":
        _build_diff(ctx, doc, sel, o)
    elif kind == "fmea":
        from ..cert import fmea
        doc.status = quoted_status(ctx, kind)
        _details(ctx, doc, {**o, "cover": cover})
        fmea.section(ctx, doc, fly.get("fmea"))
    elif kind in packs.KIND_OF:
        try:
            packs.build(ctx, doc, packs.KIND_OF[kind], fly, {**o, "cover": cover})
        except packs.CertError as exc:
            raise ReportError(exc.code, exc.message, exc.field, exc.fix) from None
    else:
        doc.status = quoted_status(ctx, kind)
        BUILDERS[kind](ctx, doc, sel, {**o, "cover": cover})
        if o.get("sections"):
            keep = ["details", "contents"] + sel_order
            doc.sections.sort(key=lambda s: keep.index(s.id) if s.id in keep else len(keep))
    doc.marks = _marks(ctx, doc, kind, o)
    if doc.marks:                                                                # FLT-16: said on the first page, and by the writers on every page
        at = next((s for s in doc.sections if s.id == "details"), doc.sections[0])
        at.callout("warning", "This report quotes a flight that was ", *[x for i, m in enumerate(doc.marks) for x in ([" and "] if i else []) + [T(fmt, m, f"mark.first.{i}")]],
                   ". The numbers are not the app's alone.")
        at.blocks.insert(0, at.blocks.pop())
    pdf_bytes, pages = pdf.write(doc)
    plot_pages = sorted({b.data.get("_page", 0) for s in doc.sections for b in s.blocks if b.type == "plot" and b.data.get("_page")})
    out = {"kind": kind, "title": doc.title, "pdf": pdf_bytes, "pages": pages, "doc": doc.to_json(), "manifest": doc.manifest(),
           "status": doc.status, "plot_pages": plot_pages, "build_ms": (time.perf_counter() - t0) * 1000.0,
           "errors": ctx.errors, "page_size": page_size, "marks": doc.marks}
    if hasattr(doc, "documents"):
        out["documents"] = doc.documents
    if o.get("html"):
        from . import html
        out["html"] = html.write(doc)
    if card_fields is not None:
        out["card_fields"] = [{"id": f["id"], "label": f["label"], "status": f["status"], "module": f.get("module"),
                               "stale": f.get("stale", False), "entered": bool(f.get("entered")), "flag": f.get("flag"),
                               "text": "".join(x.text if isinstance(x, Num) else str(x) for x in f.get("runs") or [])} for f in card_fields]
    return out


def _marks(ctx: Ctx, doc: Document, kind: str, o: dict) -> list[str]:
    """"modified by plugin <name> <hash>" for every plugin behind a result this report quotes (FLT-16)."""
    from ..plugins import marks_of
    if kind == "design_diff":
        docs = [doc.diff_docs[k] for k in ("doc_a", "doc_b")] if getattr(doc, "diff_docs", None) else []
        got = [m for d in docs for r in (d.get("results") or {}).values() for m in marks_of((r or {}).get("values"))]
    else:
        got = [m for r in doc.status.get("quoted") or [] for m in marks_of(_full.values(ctx, r["id"]))]
    return list(dict.fromkeys(got))


def _diff_source(sc: Any, src: dict) -> tuple[dict, str, dict]:
    """A project document for one side of the diff, its label and its stale map {module: True}."""
    from ..io import project_file
    if not isinstance(src, dict):
        raise ReportError("BAD_SOURCE", "a diff side must be an object", "diff")
    if src.get("current"):
        p = sc.session.document_copy()
        st = sc.session.status()
        return project_file.to_document(p), str(src.get("name") or "Current"), {m: v.get("status") == "stale" for m, v in (st.get("modules") or {}).items()}
    if src.get("path"):
        p = project_file.load(src["path"])
        return project_file.to_document(p), str(src.get("name") or src["path"]).replace("\\", "/").split("/")[-1], {}
    if src.get("text") is not None:
        p = project_file.loads(src["text"])
        return project_file.to_document(p), str(src.get("name") or "Other version"), {}
    if src.get("undo") is not None:
        doc = sc.session.undo_document(int(src["undo"]))
        return doc, f"Undo checkpoint {int(src['undo'])}", {}
    raise ReportError("BAD_SOURCE", "a diff side needs current, path, text or undo", "diff")


def run_diff(sc: Any, spec: dict) -> dict:
    from ..diff import diff
    a, la, sa = _diff_source(sc, (spec or {}).get("a") or {})
    b, lb, sb = _diff_source(sc, (spec or {}).get("b") or {"current": True})
    out = diff(a, b, la, lb, sa, sb)
    out["doc_a"], out["doc_b"] = a, b
    return out


def _build_diff(ctx: Ctx, doc: Document, sel: set, o: dict) -> None:
    from . import plots
    from ..diff import ABSENT
    fmt = doc.fmt
    spec = o.get("diff") or {}
    d = run_diff(ctx.sc, spec) if spec else None
    doc.diff_docs = d
    cur = any((s or {}).get("current") for s in ((spec or {}).get("a"), (spec or {}).get("b")))
    st = ctx.status() or {}
    present = [m for m in ("design", "aero", "environment", "recovery", "flight", "solid", "mc") if m in (st.get("modules") or {})]
    doc.status = quoted_status(ctx, "design_diff", tuple(present)) if cur else {"quoted": [], "stale": [], "unsolved": [], "fresh": True}
    _details(ctx, doc, o)
    if d is None:
        doc.section("inputs", "Changed inputs").para("Pick two versions on the Design diff page.")
        return
    doc.section("versions", "Versions").kv([("Baseline (old)", T(fmt, d["label_old"], "diff.label_old")),
                                            ("Current (new)", T(fmt, d["label_new"], "diff.label_new"))])

    def val(v, kind, key):
        if v == ABSENT:
            return "absent"
        if isinstance(v, bool):
            return "yes" if v else "no"
        if isinstance(v, (int, float)):
            return fmt.q(v, kind, key) if kind else fmt.n(v, key, 6)
        return T(fmt, v if v is not None else "none", key)

    if "inputs" in sel:
        sec = doc.section("inputs", "Changed inputs")
        rows = []
        for i, c in enumerate(d["changed"]):
            k = f"diff.in{i}"
            rows.append([T(fmt, c.get("label") or c["path"], f"{k}.path"), val(c["old"], c.get("kind"), f"{k}.old"), val(c["new"], c.get("kind"), f"{k}.new"),
                         (fmt.q(c["delta"], c.get("kind"), f"{k}.delta") if c.get("kind") else fmt.n(c["delta"], f"{k}.delta", 4)) if "delta" in c else "—"])
        if rows:
            sec.table(["Input", "Old", "New", "Change"], rows, [0.43, 0.19, 0.19, 0.19])
        else:
            sec.para("No input differs.")
    if "kpis" in sel:
        sec = doc.section("kpis", "Key results")
        rows = []
        for i, k in enumerate(d["kpis"]):
            o2 = ctx.kpa() if k.get("opts") == "kpa" else None
            key = f"diff.kpi.{k['id']}"
            word = {"better": "better", "worse": "worse", "same": "no change"}.get(k.get("verdict") or "", "")
            rows.append([T(fmt, k["label"], f"{key}.label"), fmt.q(k["old"], k["kind"], f"{key}.old", o2, screen=f"explorer#df-kpi-old-{k['id']}"),
                         fmt.q(k["new"], k["kind"], f"{key}.new", o2, screen=f"explorer#df-kpi-new-{k['id']}"),
                         fmt.q(k.get("delta"), k["kind"], f"{key}.delta", o2) if k.get("delta") is not None else "—", word])
        if rows:
            sec.table(["Result", "Old", "New", "Change", ""], rows, [0.3, 0.17, 0.17, 0.2, 0.16])
        else:
            sec.para("Neither version holds solved results to compare.")
    if "curves" in sel:
        sec = doc.section("curves", "Overlay plots")
        drawn = False
        for ov in d["overlays"]:
            series = []
            if ov.get("baseline"):
                series.append({"name": "Baseline", "x": ov["t"], "y": ov["baseline"]["values"], "baseline": True})
            if ov.get("current"):
                series.append({"name": "Current", "x": ov["t"], "y": ov["current"]["values"]})
            sec.plot(plots.build(fmt, f"diff.{ov['id']}", ov["title"], {"kind": "time", "label": "Time"},
                                 {"kind": ov["ykind"], "label": ov["ylabel"]}, series))
            drawn = True
        if not drawn:
            sec.para("No curve is stored in both versions.")
