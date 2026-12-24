"""A report as one HTML file that opens anywhere without a network (RPT-05; T25, ADR-025 decision 12).

Drawn from the same document model as the PDF, after the PDF's writer has run, so both say the same: every number of the PDF is in it but the
page numbers, for a web page has none. The file carries its style and its pictures (SVG) inside itself. It has no script, names no address, and
its content policy forbids the browser to load anything, so it stays what it is on the day it was made. All text is escaped: a project's name
cannot become markup.
"""

from __future__ import annotations

import re
from html import escape
from typing import Any

from .doc import Block, Document, Num, Part

POLICY = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"
STYLE = """
:root{color-scheme:light;--ink:#1d2330;--muted:#5b6474;--rule:#c9cfd9;--accent:#1f5fd6}
*{box-sizing:border-box}
body{margin:0;background:#eef1f5;color:var(--ink);font:15px/1.5 Inter,"Segoe UI",system-ui,-apple-system,Roboto,"Helvetica Neue",Arial,sans-serif}
main{max-width:920px;margin:24px auto;padding:36px 44px 48px;background:#fff;border:1px solid var(--rule);border-radius:6px}
h1{font-size:27px;line-height:1.25;margin:0 0 2px}
.sub{color:var(--muted);margin:0 0 14px}
h2{font-size:18px;margin:30px 0 8px}
h2.part{font-size:22px;color:var(--accent);margin-top:46px;padding-top:18px;border-top:2px solid var(--rule)}
h2.part+h2{margin-top:10px}
h3{font-size:14px;color:var(--accent);margin:18px 0 6px}
p{margin:6px 0}
.small{font-size:13px}.muted{font-size:13px;color:var(--muted)}
.n{font-family:"JetBrains Mono",ui-monospace,"Cascadia Mono",Consolas,Menlo,monospace;font-size:.94em;white-space:nowrap}
.wide{overflow-x:auto}
table{border-collapse:collapse;width:100%;margin:8px 0 14px;font-size:14px}
th,td{text-align:left;vertical-align:top;padding:5px 8px;border-bottom:1px solid #e3e7ee}
thead th{border-bottom:2px solid var(--ink)}
.r{text-align:right}
.kv th{width:20%;font-weight:600}
.kpis{display:flex;flex-wrap:wrap;margin:10px 0 14px;border:1px solid var(--rule);border-radius:4px}
.kpis div{flex:1 1 130px;padding:8px 12px;border-right:1px solid var(--rule)}
.kpis div:last-child{border-right:0}
.kpis dt{font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--muted)}
.kpis dd{margin:2px 0 0;font-size:18px;font-weight:600}
.note{margin:10px 0;padding:9px 13px;border-left:4px solid var(--accent);background:#e8f0fe}
.note.warning,.note.stale{border-color:#a36b00;background:#fff4dc}
.note.error{border-color:#b42318;background:#fde8e8}
.note.ok{border-color:#127a4a;background:#e6f4ec}
.mark{position:sticky;top:0;margin:-12px 0 16px;padding:8px 13px;border-left:4px solid #a36b00;background:#fff4dc;color:#7a5000;font-weight:600}
figure{margin:14px 0}figcaption{font-weight:600;font-size:14px;margin-bottom:4px}
svg{display:block;width:100%;height:auto;max-width:760px}
nav ol{margin:6px 0;padding-left:22px;columns:2}nav a{color:var(--accent)}
.sign{display:flex;gap:16px;margin:14px 0}.sign div{flex:1;border:1px solid var(--ink);padding:8px 12px 46px;font-weight:600}
.logo{max-width:220px;max-height:80px;display:block;margin-bottom:14px}
footer{margin-top:36px;padding-top:10px;border-top:1px solid var(--rule);font-size:13px;color:var(--muted)}
@media(max-width:640px){main{margin:0;padding:20px 16px;border:0}nav ol{columns:1}.sign{flex-direction:column}}
@media print{body{background:#fff}main{margin:0;padding:0;border:0;max-width:none}h2.part{break-before:page}figure,.note,tr{break-inside:avoid}.mark{position:static}}
"""
PAGE_NUMBERS = ("footer.", "mark.p", "toc.")            # keys of the numbers only a paged document has (toc.*.page), or that repeat on each page


def _runs(rs: Any) -> str:
    out = []
    for r in rs:
        if isinstance(r, Num):
            out.append(f'<span class="n">{escape(r.text)}</span>' if r.role != "label" else escape(r.text))
        else:
            out.append(escape(str(r)))
    return "".join(out)


def _svg(text: str) -> str:
    """The plot's own SVG inside the page: inline SVG needs no namespace, so the file names no address at all."""
    return re.sub(r'\s(?:xmlns(?::\w+)?|class|data-key)="[^"]*"', "", text)


def _anchor(x: Any) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "-", ("part-" if isinstance(x, Part) else f"{x.part.id}-" if x.part else "s-") + x.id)


def _block(b: Block) -> str:
    d = b.data
    if b.type == "para":
        style = d.get("style", "body")
        return f"<h3>{_runs(d['runs'])}</h3>" if style == "group" else f'<p class="{style}">{_runs(d["runs"])}</p>' if style != "body" else f"<p>{_runs(d['runs'])}</p>"
    if b.type == "kv":
        cols, cells = max(1, int(d.get("cols", 1))), [f"<th>{_runs(a)}</th><td>{_runs(v)}</td>" for a, v in d["rows"]]
        return '<div class="wide"><table class="kv"><tbody>' + "".join("<tr>" + "".join(cells[i:i + cols]) + "</tr>" for i in range(0, len(cells), cols)) + "</tbody></table></div>"
    if b.type == "table":
        al = d.get("align") or []

        def row(tag: str, cells: list) -> str:
            return "<tr>" + "".join(f"<{tag}{' class=\"r\"' if i < len(al) and al[i] == 'right' else ''}>{_runs(c)}</{tag}>" for i, c in enumerate(cells)) + "</tr>"
        return f'<div class="wide"><table><thead>{row("th", d["header"])}</thead><tbody>{"".join(row("td", r) for r in d["rows"])}</tbody></table></div>'
    if b.type == "kpis":
        return '<dl class="kpis">' + "".join(f"<div><dt>{escape(str(lab))}</dt><dd>{_runs(v)}</dd></div>" for lab, v in d["items"]) + "</dl>"
    if b.type in ("plot", "picture"):
        return f"<figure><figcaption>{escape(d['title'])}</figcaption>{_svg(d['svg'])}</figure>"
    if b.type == "contents":
        return "<nav><ol>" + "".join(f'<li><a href="#{_anchor(r["of"])}">{_runs(r["text"])}</a></li>' for r in d["rows"]) + "</ol></nav>"
    if b.type == "callout":
        return f'<div class="note {escape(str(d.get("tone") or "info"))}">{_runs(d["runs"])}</div>'
    if b.type == "signoff":
        return '<div class="sign">' + "".join(f"<div>{escape(x)}</div>" for x in d["boxes"]) + "</div>"
    raise ValueError(f"no HTML for a block of type {b.type!r}")


def write(doc: Document) -> str:
    """The whole file. `doc` as reports.build leaves it."""
    from ..core.appinfo import app_ref
    out = ['<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">', f'<meta http-equiv="Content-Security-Policy" content="{POLICY}">',
           '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer">', f"<title>{escape(doc.title)}</title><style>{STYLE}</style></head><body><main>"]
    if re.fullmatch(r"data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+", doc.logo or ""):
        out.append(f'<img class="logo" alt="" src="{doc.logo}">')
    out.append(f"<h1>{escape(doc.title)}</h1><p class=\"sub\">{_runs(doc.subtitle if isinstance(doc.subtitle, list) else [doc.subtitle])}</p>")
    if doc.marks:
        out.append(f'<div class="mark">{"<br>".join(escape(m) for m in doc.marks)}</div>')
    rows = [(k, v) for k, v in [*(doc.cover.get("rows") or []), *(doc.meta.get("rows") or [])]]
    if rows:
        out.append(_block(Block("kv", {"rows": [(a if isinstance(a, list) else [a], v if isinstance(v, list) else [v]) for a, v in rows], "cols": 2})))
    part = None
    for s in doc.sections:
        if s.part is not part:
            part = s.part
            if part is not None:
                out.append(f'<h2 class="part" id="{_anchor(part)}">{escape(part.title)}</h2>')
        out.append(f'<section id="{_anchor(s)}">' + ("" if doc.repeats_part(s) else f"<h2>{escape(s.title)}</h2>"))
        out += [_block(b) for b in s.blocks]
        out.append("</section>")
    app = app_ref()
    out.append(f"<footer>{escape(' '.join(str(app.get(k) or '') for k in ('name', 'version')).strip())}. This file is complete: it loads nothing from the network.</footer></main></body></html>\n")
    return "".join(out)


def numbers(doc: Document) -> list[Num]:
    """The printed numbers a page without pages also shows (verify_T25 R1)."""
    return [n for n in doc.fmt.nums if not n.key.startswith(PAGE_NUMBERS[:2]) and not (n.key.startswith("toc.") and n.key.endswith(".page"))]
