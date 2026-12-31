// UX-C8 data table and UX-C9 editable table (RPT-04: copy as TSV, export CSV).
// C8: sticky header, sortable, resizable columns (drag or Alt+Arrow), units in the header,
// monospace numbers right-aligned, row selection (click, Shift, Ctrl; arrows, Shift+arrows,
// Ctrl+A), filter row, Ctrl+C copies the selection as TSV, Export CSV, virtual scrolling for
// 10k+ rows, highlight of rows linked to plot hover (table.highlight(i)).
import { h, icon, uid, announce } from "../dom.js";
import { format } from "../format.js";
import { toast } from "./toast.js";
import { csvHead } from "../project.js";
import { contextMenu } from "./context_menu.js";

// T25: the token reads back as "calc(32px * 1.2 * max(1, 1.12))"; a row is as tall as that comes to (it was taken as 32 px at every zoom)
const ROW_PX = () => {
  const cs = getComputedStyle(document.documentElement);
  const n = (k, d) => parseFloat(cs.getPropertyValue(k)) || d;
  return (document.documentElement.dataset.density === "compact" ? 26 : 32) * n("--zoom", 1) * Math.max(1, n("--fs-k", 1));
};
const OVERSCAN = 20;

function csvCell(v) {
  const s = v === null || v === undefined ? "" : String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function matches(f, v) {
  const s = f.trim();
  if (!s) return true;
  if (typeof v === "number") {
    let m;
    if ((m = /^([<>]=?)\s*(-?[\d.eE+-]+)$/.exec(s))) {
      const x = parseFloat(m[2]);
      return m[1] === "<" ? v < x : m[1] === "<=" ? v <= x : m[1] === ">" ? v > x : v >= x;
    }
    if ((m = /^(-?[\d.eE+-]+)\s*\.\.\s*(-?[\d.eE+-]+)$/.exec(s))) return v >= parseFloat(m[1]) && v <= parseFloat(m[2]);
  }
  return String(v).toLowerCase().includes(s.toLowerCase());
}

/** columns: [{key, label, unit?, numeric?, int?, sig?, width?}]; rows: array of objects.
 *  fit (T29): a table of few rows that takes the width of its box: the headings and the words wrap, there is no filter row, and `width` is only the share of a column. */
export function dataTable({ columns, rows, label = "Table", height = 320, filename = "table.csv", onRowHover, id: given, fit = false } = {}) {
  const id = given || uid("tbl");
  let view = rows.map((_, i) => i);          // indices into rows after filter + sort
  let sortKey = null, sortDir = 1;
  const filters = Object.fromEntries(columns.map((c) => [c.key, ""]));
  const selected = new Set();
  let anchor = null, activeRow = 0, hl = -1;
  // default width fits the header text (label + unit + sort icon) so headers never overlap
  const widths = columns.map((c) => c.width || Math.max(c.numeric ? 120 : 160, Math.round(7.5 * (c.label.length + (c.unit ? c.unit.length + 3 : 0))) + 44));

  const colgroup = h("colgroup", columns.map((c, i) => h("col", { dataset: { i } })));
  const headRow = h("tr");
  const filterRow = h("tr.filter-row");
  const thead = h("thead", headRow, fit ? null : filterRow);
  const topPad = h("tr.pad", h("td", { colspan: columns.length }));
  const botPad = h("tr.pad", h("td", { colspan: columns.length }));
  const tbody = h("tbody");
  const table = h(fit ? "table.dtable.fit" : "table.dtable", { role: "grid", "aria-label": label, "aria-rowcount": String(rows.length + 1),
    "aria-multiselectable": "true", tabindex: "0" }, colgroup, thead, tbody);
  const scroller = h("div.dtable-scroll", table);
  if (fit) scroller.style.maxHeight = `${height}px`; else scroller.style.height = `${height}px`;
  const count = h("span.muted.small");
  const toolbar = h("div.dtable-tools",
    count,
    h("button.btn.small", { type: "button", onclick: () => copySelection() }, icon("copy"), "Copy TSV"),
    h("button.btn.small", { type: "button", onclick: () => exportCsv() }, icon("download"), "Export CSV"));
  const el = h("div.dtable-wrap", { id, dataset: { component: "UX-C8" } }, toolbar, scroller);

  function applyWidths() {
    const all = widths.reduce((a, b) => a + b, 0);
    [...colgroup.children].forEach((c, i) => { c.style.width = fit ? `${(100 * widths[i]) / all}%` : `${widths[i]}px`; });
    table.style.width = fit ? "100%" : `${all}px`;
  }

  columns.forEach((c, i) => {
    const sortBtn = h("button.th-btn", { type: "button" }, h("span", c.label), c.unit ? h("span.th-unit", ` (${c.unit})`) : null, icon("arrow-up-down"));
    const grip = h("span.col-grip", { "aria-hidden": "true" });
    const th = h(`th${c.numeric ? ".right" : ""}`, { scope: "col", "aria-sort": "none", dataset: { key: c.key } }, sortBtn, grip);
    sortBtn.addEventListener("click", () => sortBy(c.key));
    sortBtn.addEventListener("keydown", (e) => {
      if (e.altKey && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
        e.preventDefault();
        widths[i] = Math.max(60, widths[i] + (e.key === "ArrowRight" ? 16 : -16));
        applyWidths();
        announce(`${c.label} column ${widths[i]} pixels`);
      }
    });
    grip.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      const x0 = e.clientX, w0 = widths[i];
      grip.setPointerCapture(e.pointerId);
      const move = (ev) => { widths[i] = Math.max(60, w0 + ev.clientX - x0); applyWidths(); };
      const up = () => { grip.removeEventListener("pointermove", move); grip.removeEventListener("pointerup", up); };
      grip.addEventListener("pointermove", move);
      grip.addEventListener("pointerup", up);
    });
    headRow.append(th);
    const f = h("input.filter-input", { type: "text", placeholder: c.numeric ? "e.g. >5, 1..2" : "Filter", "aria-label": `Filter ${c.label}` });
    f.addEventListener("input", () => { filters[c.key] = f.value; refilter(); });
    filterRow.append(h("td", f));
  });
  applyWidths();

  function refilter() {
    view = rows.map((_, i) => i).filter((i) => columns.every((c) => matches(filters[c.key], rows[i][c.key])));
    if (sortKey) sortView();
    selected.clear();
    activeRow = 0;
    render(true);
  }
  function sortView() {
    view.sort((a, b) => {
      const x = rows[a][sortKey], y = rows[b][sortKey];
      return (x < y ? -1 : x > y ? 1 : 0) * sortDir;
    });
  }
  function sortBy(key) {
    sortDir = sortKey === key ? -sortDir : 1;
    sortKey = key;
    sortView();
    headRow.querySelectorAll("th").forEach((th) => th.setAttribute("aria-sort", th.dataset.key === key ? (sortDir > 0 ? "ascending" : "descending") : "none"));
    render(true);
  }

  function cell(c, v) {
    const td = h(`td${c.numeric ? ".num-cell" : ""}`, { role: "gridcell" });
    if (c.int && typeof v === "number") td.textContent = Math.round(v).toLocaleString("en-US");
    else if (c.numeric && typeof v === "number") {
      td.textContent = "…";
      format({ format: "number", value: v, sig: c.sig || 4 }).then((r) => { td.textContent = r.text; }).catch(() => { td.textContent = String(v); });
    } else td.textContent = v === null || v === undefined ? "" : String(v);
    return td;
  }

  let lastStart = -1, lastEnd = -1;
  function render(force = false) {
    const rh = ROW_PX();
    const top = scroller.scrollTop;
    const viewH = scroller.clientHeight || height;
    const start = fit ? 0 : Math.max(0, Math.floor(top / rh) - OVERSCAN);
    const end = fit ? view.length : Math.min(view.length, Math.ceil((top + viewH) / rh) + OVERSCAN);
    if (!force && start === lastStart && end === lastEnd) return;
    lastStart = start; lastEnd = end;
    topPad.firstChild.style.height = `${start * rh}px`;
    botPad.firstChild.style.height = `${(view.length - end) * rh}px`;
    const frag = [topPad];
    for (let k = start; k < end; k++) {
      const i = view[k];
      const tr = h("tr", { "aria-rowindex": String(k + 2), "aria-selected": String(selected.has(i)), dataset: { k, i } },
        columns.map((c) => cell(c, rows[i][c.key])));
      if (selected.has(i)) tr.classList.add("selected");
      if (k === activeRow) tr.classList.add("active");
      if (i === hl) tr.classList.add("linked");
      tr.style.height = `${rh}px`;
      frag.push(tr);
    }
    frag.push(botPad);
    tbody.replaceChildren(...frag);
    count.textContent = `${view.length.toLocaleString("en-US")} of ${rows.length.toLocaleString("en-US")} rows · ${selected.size} selected`;
  }
  scroller.addEventListener("scroll", () => render());

  function select(k, { shift = false, ctrl = false } = {}) {
    if (k < 0 || k >= view.length) return;
    const i = view[k];
    if (shift && anchor !== null) {
      selected.clear();
      const [a, b] = [Math.min(anchor, k), Math.max(anchor, k)];
      for (let x = a; x <= b; x++) selected.add(view[x]);
    } else if (ctrl) {
      if (selected.has(i)) selected.delete(i); else selected.add(i);
      anchor = k;
    } else {
      selected.clear(); selected.add(i); anchor = k;
    }
    activeRow = k;
    const rh = ROW_PX();
    if (k * rh < scroller.scrollTop) scroller.scrollTop = k * rh;
    else if ((k + 1) * rh > scroller.scrollTop + scroller.clientHeight - rh * 2) scroller.scrollTop = (k + 3) * rh - scroller.clientHeight;
    render(true);
  }
  tbody.addEventListener("click", (e) => {
    const tr = e.target.closest("tr[data-k]");
    if (tr) select(+tr.dataset.k, { shift: e.shiftKey, ctrl: e.ctrlKey || e.metaKey });
  });
  tbody.addEventListener("mousemove", (e) => {
    const tr = e.target.closest("tr[data-i]");
    if (tr && onRowHover) onRowHover(+tr.dataset.i);
  });
  table.addEventListener("keydown", (e) => {
    if (e.target !== table) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      select(activeRow + (e.key === "ArrowDown" ? 1 : -1), { shift: e.shiftKey });
      if (onRowHover && view[activeRow] !== undefined) onRowHover(view[activeRow]);
    } else if (e.key === "Home") { e.preventDefault(); select(0, { shift: e.shiftKey }); }
    else if (e.key === "End") { e.preventDefault(); select(view.length - 1, { shift: e.shiftKey }); }
    else if (e.key === "PageDown" || e.key === "PageUp") {
      e.preventDefault();
      const n = Math.floor(scroller.clientHeight / ROW_PX());
      select(Math.max(0, Math.min(view.length - 1, activeRow + (e.key === "PageDown" ? n : -n))), { shift: e.shiftKey });
    } else if (e.key === " ") { e.preventDefault(); select(activeRow, { ctrl: true }); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
      e.preventDefault(); view.forEach((i) => selected.add(i)); render(true);
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "c") { e.preventDefault(); copySelection(); }
  });

  function tsv(indices) {
    const head = columns.map((c) => (c.unit ? `${c.label} (${c.unit})` : c.label)).join("\t");
    return [head, ...indices.map((i) => columns.map((c) => rows[i][c.key]).join("\t"))].join("\n");
  }
  async function copySelection() {
    const idx = selected.size ? view.filter((i) => selected.has(i)) : view;
    const text = tsv(idx);
    el.lastCopied = text;
    try { await navigator.clipboard.writeText(text); } catch (_) { /* clipboard may be unavailable */ }
    toast("success", "Copied", { message: `${idx.length} rows as TSV (full precision)` });
    return text;
  }
  async function exportCsv() {
    const head = columns.map((c) => csvCell(c.unit ? `${c.key}_${c.unit.replace(/[^A-Za-z0-9]+/g, "")}` : c.key)).join(",");
    const text = csvHead() + [head, ...view.map((i) => columns.map((c) => csvCell(rows[i][c.key])).join(","))].join("\n") + "\n";
    try {
      const { api } = await import("../api.js");
      const r = await api.post("/v1/export/save", { filename, text });
      toast("success", "CSV exported", { message: r.path });
    } catch (e) { toast("error", "Export failed", e.info || { message: String(e) }); }
  }

  contextMenu(el, () => [{ label: selected.size ? `Copy ${selected.size} rows (Ctrl+C)` : "Copy every row", onSelect: copySelection },
    { label: "Select every row (Ctrl+A)", onSelect: () => { view.forEach((i) => selected.add(i)); render(true); } }, "-", { label: "Export CSV", onSelect: exportCsv }], "Table menu");

  // linked hover (UX-X2): highlight the row and keep it in view (virtual scrolling renders it)
  el.highlight = (i) => {
    hl = i;
    const k = view.indexOf(i);
    if (k >= 0) {
      const rh = ROW_PX();
      if (k * rh < scroller.scrollTop || (k + 1) * rh > scroller.scrollTop + scroller.clientHeight - 2 * rh) {
        scroller.scrollTop = Math.max(0, k * rh - scroller.clientHeight / 2);
        render(true);
      }
    }
    tbody.querySelectorAll("tr.linked").forEach((r) => r.classList.remove("linked"));
    const r = tbody.querySelector(`tr[data-i="${i}"]`);
    if (r) r.classList.add("linked");
  };
  el.copySelection = copySelection;
  el.exportCsv = exportCsv;
  el.table = table;
  el.selectedRows = () => view.filter((i) => selected.has(i));
  el.sortBy = sortBy;
  requestAnimationFrame(() => render(true));
  render(true);
  return el;
}

/** UX-C9 editable table: add / duplicate / delete / reorder rows, paste from Excel (TSV), per-cell
 *  validation. columns: [{key, label, unit?, numeric?, validate?(v) -> error text or ""}] */
export function editableTable({ columns, rows, label = "Editable table", onChange, id: given } = {}) {
  const id = given || uid("etbl");
  rows = rows.map((r) => ({ ...r }));
  let focusRow = 0, focusCol = 0;
  const tbody = h("tbody");
  const table = h("table.etable", { "aria-label": label },
    h("thead", h("tr", h("th", { scope: "col" }, "#"), columns.map((c) => h(`th${c.numeric ? ".right" : ""}`, { scope: "col" }, c.label, c.unit ? h("span.th-unit", ` (${c.unit})`) : null)))),
    tbody);
  const status = h("div.field-msg", { "aria-live": "polite" });
  const btn = (ic, text, fn) => h("button.btn.small", { type: "button", onclick: fn }, icon(ic), text);
  const tools = h("div.dtable-tools",
    btn("plus", "Add row", () => { rows.splice(focusRow + 1, 0, Object.fromEntries(columns.map((c) => [c.key, c.numeric ? 0 : ""]))); focusRow += rows.length > 1 ? 1 : 0; changed(); }),
    btn("copy", "Duplicate", () => { if (rows[focusRow]) { rows.splice(focusRow + 1, 0, { ...rows[focusRow] }); focusRow += 1; changed(); } }),
    btn("trash", "Delete", () => { if (rows.length) { rows.splice(focusRow, 1); focusRow = Math.max(0, Math.min(focusRow, rows.length - 1)); changed(); } }),
    btn("arrow-up", "Move up", () => move(-1)),
    btn("arrow-down", "Move down", () => move(1)));
  const el = h("div.etable-wrap", { id, dataset: { component: "UX-C9" } }, tools, h("div.etable-scroll", table), status);

  function move(d) {
    const j = focusRow + d;
    if (j < 0 || j >= rows.length) return;
    [rows[focusRow], rows[j]] = [rows[j], rows[focusRow]];
    focusRow = j;
    changed();
    announce(`Row moved to position ${j + 1}`);
  }
  function validate(c, raw) {
    if (c.numeric) {
      const v = Number(String(raw).trim());
      if (String(raw).trim() === "" || !Number.isFinite(v)) return [null, "Enter a number"];
      const err = c.validate ? c.validate(v) : "";
      return [v, err];
    }
    return [raw, c.validate ? c.validate(raw) : ""];
  }
  function render() {
    tbody.replaceChildren(...rows.map((r, ri) => h("tr", { dataset: { r: ri } }, h("td.muted.mono", String(ri + 1)),
      columns.map((c, ci) => {
        const inp = h(`input.cell-input${c.numeric ? ".right" : ""}`, { type: "text", value: r[c.key] ?? "", "aria-label": `${c.label}, row ${ri + 1}`,
          dataset: { r: ri, c: ci } });
        const [, err] = validate(c, inp.value);
        if (err) { inp.setAttribute("aria-invalid", "true"); inp.title = err; }
        inp.addEventListener("focus", () => { focusRow = ri; focusCol = ci; });
        inp.addEventListener("change", () => {
          const [v, e] = validate(c, inp.value);
          inp.setAttribute("aria-invalid", e ? "true" : "false");
          inp.title = e || "";
          status.textContent = e ? `Row ${ri + 1}, ${c.label}: ${e}` : "";
          if (v !== null) { r[c.key] = v; if (onChange) onChange(rows); }
        });
        inp.addEventListener("keydown", (e) => {
          if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) { e.preventDefault(); move(e.key === "ArrowUp" ? -1 : 1); }
        });
        return h("td", inp);
      }))));
    const target = tbody.querySelector(`input[data-r="${focusRow}"][data-c="${focusCol}"]`);
    if (target && el.contains(document.activeElement)) target.focus();
  }
  // paste from Excel: tab-separated rows starting at the focused cell; adds rows as needed
  table.addEventListener("paste", (e) => {
    const text = (e.clipboardData || window.clipboardData).getData("text");
    if (!text || (!text.includes("\t") && !text.includes("\n"))) return;
    e.preventDefault();
    const lines = text.replace(/\r/g, "").split("\n").filter((l) => l.length);
    let bad = 0;
    lines.forEach((ln, k) => {
      const ri = focusRow + k;
      if (!rows[ri]) rows[ri] = Object.fromEntries(columns.map((c) => [c.key, c.numeric ? 0 : ""]));
      ln.split("\t").forEach((cellText, j) => {
        const c = columns[focusCol + j];
        if (!c) return;
        const [v, err] = validate(c, cellText);
        if (err || v === null) bad += 1;
        rows[ri][c.key] = v === null ? cellText : v;
      });
    });
    changed();
    status.textContent = `Pasted ${lines.length} rows${bad ? `; ${bad} cells need fixing` : ""}`;
  });
  function changed() { render(); if (onChange) onChange(rows); }
  render();
  el.getRows = () => rows.map((r) => ({ ...r }));
  el.table = table;
  return el;
}
