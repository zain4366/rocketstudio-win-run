// Live preview of a report (UX-RP2; RPT-01, RPT-06, EXP-04; T17, ADR-017). The sidecar builds the PDF and returns its document
// model: sections of blocks whose numbers are indexes into the report's number list, each with the PDF page it landed on. This
// view draws that model page by page, white paper in the light theme always (UI_SPEC 5.16 RP1): the same texts the PDF prints,
// on the pages the PDF puts them (rows of a table split across pages follow the PDF's rows). It formats nothing itself.
// Every number is a span.rn with data-page (verify_T17 R2 reads them in the installed app and compares with the exported PDF).
import { h } from "../dom.js";

function runs(rs, numbers) {
  return (rs || []).map((r) => {
    if (typeof r === "string") return r;
    const n = numbers[r.n] || {};
    return h("span.rn", { dataset: { page: String(n.page || 0), key: n.key || "", role: n.role || "" } }, n.text || "");
  });
}

function blockEl(b, numbers, rows = null) {
  if (b.type === "para") return h(`p.rp-p.rp-${b.style || "body"}`, runs(b.runs, numbers));
  if (b.type === "callout") return h(`div.rp-callout.rp-${b.tone || "info"}`, runs(b.runs, numbers));
  if (b.type === "kpis") {
    return h("div.rp-kpis", b.items.map(([lab, v]) => h("div.rp-kpi", h("div.rp-kpi-label", lab), h("div.rp-kpi-value", runs(v, numbers)))));
  }
  if (b.type === "kv") {
    const cols = Math.max(1, b.cols || 1);
    const list = rows || b.rows;
    const trs = [];
    for (let i = 0; i < list.length; i += cols) {
      trs.push(h("tr", list.slice(i, i + cols).flatMap(([a, v]) => [h("th", runs(a, numbers)), h("td", runs(v, numbers))])));
    }
    return h(`table.rp-kv.rp-cols-${cols}`, h("tbody", trs));
  }
  if (b.type === "table") {
    const al = b.align || [];
    return h("table.rp-table", h("thead", h("tr", b.header.map((c, i) => h(`th${al[i] === "right" ? ".right" : ""}`, runs(c, numbers))))),
      h("tbody", (rows || b.rows).map((r) => h("tr", r.map((c, i) => h(`td${al[i] === "right" ? ".right" : ""}`, runs(c, numbers)))))));
  }
  if (b.type === "plot") {
    const fig = h("figure.rp-plot", h("figcaption", b.title));
    const host = h("div.rp-svg");
    host.innerHTML = b.svg || "";              // built by the sidecar from the same plot spec as the PDF (reports.plots.svg)
    // each tick label keeps the page the PDF printed it on (its number's page), the block's page only as a fallback
    const byKey = new Map((numbers || []).map((x) => [x.key, x]));
    host.querySelectorAll("text.rn").forEach((t) => { const n = byKey.get(t.dataset.key); t.dataset.page = String((n && n.page) || b.page || 0); });
    fig.append(host);
    return fig;
  }
  if (b.type === "picture") {                  // T25: an outline drawing to scale (reports.pictures), built by the sidecar like the plots
    const host = h("div.rp-svg");
    host.innerHTML = b.svg || "";
    return h("figure.rp-plot", h("figcaption", b.title), host);
  }
  if (b.type === "contents") {                 // T25: the contents of a report of several documents
    return h("table.rp-toc", h("tbody", b.rows.map((r) => h(`tr.rp-toc-${r.level}`, h("td", runs(r.text, numbers)), h("td.right", runs([r.num], numbers))))));
  }
  if (b.type === "signoff") {
    return h("div.rp-signoff", b.boxes.map((x) => h("div.rp-sign", h("div.rp-sign-label", x), h("div.rp-sign-note", "Sign at the pad"),
      h("div.rp-sign-space"), h("div.rp-sign-note", "Name and date"))));
  }
  return h("div");
}

/** {el, pages, numbers()}: the preview of `doc` (the model from POST /v1/reports/preview). */
export function renderDoc(doc, { id = "rp-pages" } = {}) {
  const numbers = doc.numbers || [];
  let n = 1;
  for (const x of numbers) n = Math.max(n, x.page || 0);
  for (const s of doc.sections || []) { n = Math.max(n, s.page || 0); for (const b of s.blocks || []) n = Math.max(n, b.page || 0); }
  const bodies = [];
  const pages = [];
  for (let i = 1; i <= n; i++) {
    const body = h("div.rp-body");
    const foot = h("div.rp-foot");
    const proj = numbers.find((x) => x.key === `footer.project.p${i}`);
    const pg = numbers.find((x) => x.key === `footer.page.p${i}`);
    foot.append(h("span", proj ? runs([{ n: numbers.indexOf(proj) }], numbers) : doc.title),
      h("span", pg ? runs([{ n: numbers.indexOf(pg) }], numbers) : `Page ${i}`));
    const page = h(`div.rp-page.rp-${(doc.page_size || "A4").toLowerCase()}`, { dataset: { page: String(i) }, role: "region", "aria-label": `Page ${i} of ${n}` }, body, foot);
    bodies.push(body);
    pages.push(page);
  }
  // T25: a mark ("modified by plugin <name> <hash>", FLT-16) stands on every page, as in the PDF; a logo (SET-08) on the first
  if ((doc.marks || []).length) for (const b of bodies) b.append(h("div.rp-marks", doc.marks.map((m) => h("div", m))));
  if (doc.logo) bodies[0].append(h("img.rp-logo", { src: doc.logo, alt: "" }));
  bodies[0].append(h("h1.rp-title", doc.title), h("p.rp-subtitle", doc.subtitle));
  const parts = new Map((doc.parts || []).map((p) => [p.id, p]));
  for (const s of doc.sections || []) {
    const sp = Math.max(1, s.page || 1);
    let headed = !!s.no_heading;
    if (parts.has(s.part)) { const p = parts.get(s.part); parts.delete(s.part); bodies[Math.max(1, p.page || sp) - 1].append(h("h2.rp-part", p.title)); }
    const head = () => { if (!headed) { bodies[sp - 1].append(h("h2.rp-h", s.title)); headed = true; } };
    for (const b of s.blocks || []) {
      const bp = Math.max(1, b.page || sp);
      if ((b.type === "table" || b.type === "kv") && Array.isArray(b.row_pages) && b.row_pages.length) {
        const groups = new Map();
        b.rows.forEach((r, i) => {
          const p = Math.max(1, b.row_pages[i] || bp);
          if (!groups.has(p)) groups.set(p, []);
          groups.get(p).push(r);
        });
        for (const [p, rws] of groups) {
          if (p === sp) head();
          bodies[p - 1].append(blockEl(b, numbers, rws));
        }
      } else {
        if (bp === sp) head();
        bodies[bp - 1].append(blockEl(b, numbers));
      }
    }
    head();
  }
  const el = h("div.rp-doc", { id }, pages);
  return { el, pages, numbers: () => [...el.querySelectorAll(".rn")].map((x) => ({ page: +x.dataset.page, text: x.textContent, key: x.dataset.key })) };
}

/** Small page pictures beside the preview (UX-RP2); clicking one scrolls its page into view. */
export function thumbnails(view, onPick) {
  return h("div.rp-thumbs", { role: "list", "aria-label": "Pages" }, view.pages.map((p, i) => {
    const c = p.cloneNode(true);
    c.removeAttribute("role");
    c.querySelectorAll(".rn").forEach((x) => x.classList.replace("rn", "rn-thumb"));
    return h("button.rp-thumb", { type: "button", role: "listitem", "aria-label": `Page ${i + 1}`, onclick: () => { p.scrollIntoView({ block: "start" }); if (onPick) onPick(i); } },
      h("div.rp-thumb-inner", c), h("span.rp-thumb-n", String(i + 1)));
  }));
}
