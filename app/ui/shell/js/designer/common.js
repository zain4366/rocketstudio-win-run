// What the Designer's table pages share (T24): numbers that may be missing, plain tables, and drawing a page anew without taking the field the user
// is typing in away from them.
import { h, uid } from "../dom.js";
import { num } from "../format.js";

export const value = (v, kind, opts) => (v === null || v === undefined || !Number.isFinite(v) ? h("span.muted", "—") : num(v, kind, opts));
export const today = () => { const d = new Date(), p = (n) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`; };
export const newId = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
export const money = (v) => (v === null || v === undefined ? "" : v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

/** A table in a scrolling region: head as [text | {text, right}], rows as arrays of cells or whole tr elements. */
export function table({ id, label, head, rows, foot = [], cls = "" }) {
  const th = head.map((t) => (typeof t === "string" ? { text: t } : t));
  const tr = (cells) => (cells instanceof Node ? cells : h("tr", cells.map((c, i) => (c instanceof HTMLTableCellElement ? c : h(th[i] && th[i].right ? "td.right" : "td", c)))));
  return h("div.table-scroll.rd-table-scroll", { tabindex: "0", role: "region", "aria-label": label }, h(`table.mapping-table.rd-table${cls}`, { id: id || uid("rdt"), "aria-label": label },
    h("thead", h("tr", th.map((t) => h(t.right ? "th.right" : "th", { scope: "col" }, t.text)))), h("tbody", rows.map(tr)), foot.length ? h("tfoot", foot.map(tr)) : null));
}

/** Runs draw(), then gives the keyboard back to the field that had it, with what was typed in it so far. */
export function keeping(host, draw) {
  const a = document.activeElement, on = a && a.id && host.contains(a) ? { id: a.id, typed: "value" in a && a.type !== "checkbox" && a.value !== a.defaultValue ? a.value : null } : null;
  const at = [...host.querySelectorAll(".table-scroll")].map((e) => [e.scrollTop, e.scrollLeft]);
  draw();
  [...host.querySelectorAll(".table-scroll")].forEach((e, i) => { if (at[i]) [e.scrollTop, e.scrollLeft] = at[i]; });
  const b = on && document.getElementById(on.id);
  if (!b) return;
  if (on.typed !== null && b.tagName === "INPUT") b.value = on.typed;
  b.focus({ preventScroll: true });
}

/** A text or plain-number cell that reports a finished change. */
export function cell({ id, label, v, number = false, min = 0, max = 1e9, width = "9rem", hint, onChange, max_len = 120, blank = true }) {
  const i = h("input.text-field.rd-cell", { id, "aria-label": label, inputmode: number ? "decimal" : null, maxlength: number ? null : String(max_len), placeholder: hint || null });
  i.defaultValue = v === null || v === undefined ? "" : String(v);
  i.style.width = width;
  i.addEventListener("change", () => {
    const t = i.value.trim();
    if (!number) { i.removeAttribute("aria-invalid"); onChange(t); return; }
    const x = t === "" ? null : Number(t.replace(",", "."));
    if ((x === null && !blank) || (x !== null && !(Number.isFinite(x) && x >= min && x <= max))) { i.setAttribute("aria-invalid", "true"); i.title = `Enter a number from ${min} to ${max}`; return; }
    i.removeAttribute("aria-invalid");
    onChange(x);
  });
  return i;
}
