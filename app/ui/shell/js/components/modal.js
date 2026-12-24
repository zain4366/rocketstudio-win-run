// Modals (UX-C11: only for confirming destructive actions and for "Show calculation", UX-X7).
// Focus is trapped inside; Esc closes; focus returns to the element that opened it (UX-A2).
import { h, icon, focusables } from "../dom.js";
import { num } from "../format.js";
import { renderTex } from "../katex.js";

export function modal({ title, body, actions = [], label, wide = false, onClose }) {
  const opener = document.activeElement;
  const titleId = `m-${Math.random().toString(36).slice(2)}`;
  const close = () => {
    scrim.remove();
    document.removeEventListener("keydown", key, true);
    if (opener && opener.isConnected) opener.focus();
    if (onClose) onClose();
  };
  const btns = actions.map((a) => h(`button.btn${a.primary ? ".primary" : ""}${a.danger ? ".danger" : ""}`,
    { type: "button", onclick: () => { if (a.onClick) a.onClick(); if (a.close !== false) close(); } }, a.label));
  const dlg = h(`div.modal${wide ? ".wide" : ""}`, { role: "dialog", "aria-modal": "true", "aria-labelledby": titleId,
    "aria-label": label || null },
  h("div.modal-head", h("h2.modal-title", { id: titleId }, title),
    h("button.icon-btn", { type: "button", "aria-label": "Close", onclick: () => close() }, icon("x"))),
  h("div.modal-body", body),
  btns.length ? h("div.modal-actions", btns) : null);
  const scrim = h("div.scrim", dlg);
  scrim.addEventListener("mousedown", (e) => { if (e.target === scrim) close(); });
  const key = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (e.key !== "Tab") return;
    const f = focusables(dlg);
    if (!f.length) return;
    if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
  };
  document.addEventListener("keydown", key, true);
  (document.getElementById("overlay-layer") || document.body).append(scrim);
  requestAnimationFrame(() => {
    const f = focusables(dlg);
    const first = f.find((x) => x.classList.contains("primary")) || f[f.length - 1] || dlg;
    first.focus();
  });
  return { el: dlg, close };
}

/** Confirm a destructive action. Resolves true / false. */
export function confirm({ title, message, confirmLabel = "Delete", danger = true }) {
  return new Promise((resolve) => {
    let ok = false;
    modal({ title, body: h("p", message), onClose: () => resolve(ok),
      actions: [{ label: "Cancel" }, { label: confirmLabel, danger, primary: !danger, onClick: () => { ok = true; } }] });
  });
}

/** UX-X7 / HLP-02 Show calculation: formula (TeX, drawn by KaTeX offline), input values with units, intermediate results, the
 *  result (formatted exactly as the card shows it) and its textbook references (HLP-05).
 *  calc = {title, formula, inputs: [{symbol, name, value, kind, opts?}], steps: [...], result: {symbol, name, value, kind, opts?},
 *          references: [text] | reference: text, note?, source?} */
export function showCalculation(calc) {
  const sym = (s) => { const el = h("span.calc-sym"); if (s) renderTex(el, s, false); return el; };
  const row = (r) => h("tr", h("td", sym(r.symbol)), h("td", r.name || ""), h("td.mono.right", num(r.value, r.kind, r.opts || {})));
  const table = (rows, cap) => rows && rows.length ? h("table.calc-table", h("caption", cap),
    h("thead", h("tr", h("th", { scope: "col" }, "Symbol"), h("th", { scope: "col" }, "Quantity"), h("th.right", { scope: "col" }, "Value"))),
    h("tbody", rows.map(row))) : null;
  const formula = h("div.calc-formula", { "aria-label": `Formula: ${calc.formula}` });
  renderTex(formula, calc.formula || "", true);
  const refs = calc.references || (calc.reference ? [calc.reference] : []);
  const r = calc.result;
  return modal({
    title: `Show calculation: ${calc.title}`, wide: true,
    body: h("div.calc",
      formula,
      table(calc.inputs, "Inputs"),
      table(calc.steps, "Intermediate results"),
      r ? h("div.calc-result", h("span", `${r.name || calc.title} =`), h("span.calc-result-value.mono", num(r.value, r.kind, r.opts || {})),
        calc.source ? h("span.muted.small", ` (from ${calc.source})`) : null) : null,
      calc.note ? h("p.small", calc.note) : null,
      refs.length ? h("div.calc-refs", h("div.small.muted", "References"), h("ol.calc-ref-list", refs.map((t) => h("li.calc-ref.small", t)))) : null),
    actions: [{ label: "Close", primary: true }],
  });
}

/** Show calculation of a KPI card from the sidecar (POST /v1/help/calc): the module's own result and the inputs it used. */
export async function showCalculationFor(id, { value, kind, opts, context } = {}) {
  const { api } = await import("../api.js");
  let c;
  try {
    c = await api.post("/v1/help/calc", { id, value, kind, context: { ...(context || {}), numOpts: opts || null } });
  } catch (e) {
    c = { title: id, formula: "", inputs: [], result: { name: id, value, kind, opts }, references: [], note: `No calculation available: ${(e.info && e.info.message) || e.message}` };
  }
  if (c.result && opts && !c.result.opts) c.result.opts = opts;
  return showCalculation(c);
}
