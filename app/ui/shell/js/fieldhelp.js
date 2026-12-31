// What a field means (UX-HE1; T32, ADR-036 decision 11): F1 in a field opens this in the drawer. A field's own tip comes first (the inputs that carry
// one), then the description of its row in Settings, then the dictionary data/help/fields.json, found by page and by the field's id or label.
// fieldOf(el) is what the browser test asks for every field of every tab.
import { h, icon } from "./dom.js";
import { api } from "./api.js";
import { PAGES } from "./nav.js";

let book = null, loading = null;
export const loadFields = () => loading || (loading = api.get("/v1/help/fields").then((d) => {
  book = d.fields.map((f) => ({ ...f, pages: f.page ? [].concat(f.page) : null, id: f.id ? new RegExp(f.id) : null, name: f.name ? new RegExp(f.name, "i") : null }));
  return book;
}).catch((e) => { loading = null; throw e; }));

const text = (n) => (n ? n.textContent.replace(/\s+/g, " ").trim() : "");
const MIN = 30;                                         // a shorter tip says a unit or repeats the label: the dictionary explains

function labelOf(el, box) {
  const own = box && box.querySelector(".field-label, label, .set-title");
  const td = el.closest("td"), head = td && td.closest("table").querySelectorAll("thead th")[td.cellIndex];
  return { own, label: text(own) || el.getAttribute("aria-label") || (el.labels && text(el.labels[0])) || text(head) || el.getAttribute("placeholder") || "" };
}

/** The tip a field was made with, in its parts. */
function tipOf(anchor) {
  const t = anchor && anchor._tip;
  if (!t) return null;
  const n = typeof t === "function" ? t() : t;
  if (typeof n === "string") return { text: n };
  if (!n || !n.querySelector) return null;
  if (!n.matches(".tip-field")) return { text: text(n) };
  const rows = Object.fromEntries([...n.querySelectorAll(".tip-row")].map((r) => [text(r.children[0]), text(r.children[1])]));
  return { text: text([...n.children].find((c) => !c.matches(".tip-title, .tip-row"))), symbol: text(n.querySelector(".tip-sym")), unit: rows.Units, range: rows["Valid range"], source: rows.Source };
}

function inBook(page, el, label) {
  if (!book) return null;
  const id = el.id || "", names = [label, el.getAttribute("aria-label") || ""];
  return book.find((f) => (!f.pages || f.pages.includes(page)) && (!f.id || f.id.test(id)) && (!f.name || names.some((n) => f.name.test(n)))) || null;
}

/** {label, text, symbol, unit, range, source, methods} of the field an element belongs to, or null when it belongs to none. */
export function fieldOf(el, page = location.hash.replace(/^#\/?/, "").split(/[/?]/)[0]) {
  if (!el || !el.closest) return null;
  const box = el.closest(".field, .set-row");
  if (!box && !el.closest("input, select, textarea, [role=combobox], [role=radiogroup], [role=slider]")) return null;
  const at = el.closest("input, select, textarea, [role=combobox], [role=radiogroup], [role=slider]") || el;
  const { own, label } = labelOf(at, box);
  const tip = tipOf(own) || tipOf(at) || tipOf(at.closest("[aria-describedby]")) || {}, set = box && text(box.querySelector(".set-what")), f = inBook(page, at, label);
  const unitEl = box && box.querySelector(".unit-select"), unit = (unitEl && !unitEl.hidden && unitEl.selectedOptions[0] ? text(unitEl.selectedOptions[0]) : "") || tip.unit || (f && f.unit) || "";
  const own30 = tip.text && tip.text.length >= MIN ? tip.text : "";
  return { label, text: own30 || (f && f.text) || (set && set.length >= MIN ? set : "") || tip.text || set || "", more: own30 && f && f.also ? f.text : "",
    symbol: tip.symbol || "", unit, range: tip.range || (f && f.range) || "", source: tip.source || (f && f.source) || "", page };
}

/** The drawer's content for F1. `links`: {guide(page), methods(page)} from the shell. */
export function helpCard(el, page, links) {
  const f = fieldOf(el, page), title = (PAGES[page] || {}).title || "this page";
  const row = (k, v) => (v ? h("div.fh-row", h("dt", k), h("dd", v)) : "");
  const go = h("div.fh-links",
    links.hasGuide ? h("button.btn.small", { type: "button", id: "help-open-guide", onclick: () => links.guide(page) }, icon("circle-question-mark"), `Guide to ${title}`) : "",
    links.hasMethods ? h("button.btn.small", { type: "button", id: "help-open-methods", onclick: () => links.methods(page) }, icon("file-text"), "Methods and assumptions for this page") : "");
  if (!f || !f.text) return h("div.fh", { id: "field-help", dataset: { field: "" } }, h("h4", title), h("p", "Put the cursor into a field and press F1 to read what it means. The guide explains the page as a whole."), go, h("p.small.muted", "Press ? for the keyboard shortcuts."));
  return h("div.fh", { id: "field-help", dataset: { field: at(el) } }, h("h4", f.label, f.symbol ? h("span.tip-sym", ` ${f.symbol}`) : ""), h("p.fh-text", f.text), f.more ? h("p", f.more) : "",
    h("dl.fh-facts", row("Unit", f.unit), row("Valid range", f.range), row("Source", f.source)), go, h("p.small.muted", "Press ? for the keyboard shortcuts."));
}
const at = (el) => (el && (el.id || (el.closest(".field") || {}).id)) || "field";
