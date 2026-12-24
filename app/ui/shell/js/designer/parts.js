// Parts & build tab of the Rocket Designer (T24; DES-15, DES-16): the parts list with suppliers and costs, totals for each stage, the build checklist with
// its progress, and the dated design log. The parts, their numbers and masses come from the rocket (GET /v1/design/build); what is typed here is kept in
// the project, and changes no result.
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { card } from "../components/card.js";
import { toast, toastError } from "../components/toast.js";
import { setLastAction } from "../shell.js";
import { glyph } from "./glyphs.js";
import { value, table, today, keeping, cell, newId, money } from "./common.js";

export function partsPage(ctx) {
  const el = h("div.rd-page", { id: "rd-parts" });
  const S = { st: null, seq: 0, edit: null };

  async function load() {
    const my = ++S.seq;
    try { const st = await api.get("/v1/design/build"); if (my === S.seq) { S.st = st; draw(); } } catch (e) { toastError("The parts list was not read", e); }
  }
  async function patch(p, said) {
    const my = ++S.seq;
    Object.assign(S.st.build, p);                                 // so that a second change made at once builds on the first
    try { const st = await api.post("/v1/design/build/set", { patch: p }); await ctx.saved(st.revision); if (said) setLastAction(said); if (my === S.seq) { S.st = st; draw(); } } catch (e) { toastError("Not stored", e); load(); }
  }
  const b = () => S.st.build;

  // ------------------------------------------------------------------ parts list
  function buy(r, k, v) {
    if (r.id.startsWith("extra:")) { patch({ extra: (b().extra || []).map((e) => (`extra:${e.id}` === r.id ? { ...e, [k]: v } : e)) }); return; }
    patch({ buy: { ...(b().buy || {}), [r.id]: { ...((b().buy || {})[r.id] || {}), [k]: v } } });
  }
  function row(r) {
    const extra = r.id.startsWith("extra:"), q = r.id.replace(/\W/g, "-");
    const have = h("input", { type: "checkbox", id: `rd-have-${q}`, checked: r.done, "aria-label": `Have ${r.name}` });
    have.addEventListener("change", () => buy(r, "done", have.checked));
    const known = ctx.has(r.id);
    return h("tr", { dataset: { part: r.id } },
      h("td", h("span.rd-part-name", extra ? icon("plus") : glyph(r.type), known ? h("button.link-btn", { type: "button", onclick: () => ctx.open(r.id) }, r.name) : extra
        ? cell({ id: `rd-xn-${q}`, label: "Name of the item", v: r.name, width: "8.5rem", onChange: (v) => { if (v) buy(r, "name", v); } }) : r.name),
      r.note ? h("span.rd-note", { title: r.note }, icon("file-text", "ctl", `Note: ${r.note}`)) : null),
      h("td.right", extra ? cell({ id: `rd-xq-${q}`, label: `Quantity of ${r.name}`, v: r.quantity, number: true, min: 0.001, max: 1e6, width: "3rem", blank: false, onChange: (v) => buy(r, "quantity", v) }) : String(r.quantity)),
      h("td.rd-wrap", r.material || ""), h("td.right", value(r.mass_kg, "mass")),
      h("td", h("div.rd-source", cell({ id: `rd-sup-${q}`, label: `Supplier of ${r.name}`, v: r.supplier, hint: "Supplier", onChange: (v) => buy(r, "supplier", v) }),
        cell({ id: `rd-pno-${q}`, label: `Part number of ${r.name}`, v: r.part_no, hint: "Part number", width: "7rem", max_len: 80, onChange: (v) => buy(r, "part_no", v) }))),
      h("td.right", cell({ id: `rd-cost-${q}`, label: `Cost of one ${r.name}`, v: r.unit_cost, number: true, width: "5rem", onChange: (v) => buy(r, "unit_cost", v) })),
      h("td.right.mono", money(r.cost)), h("td.rd-have", have, extra ? h("button.icon-btn", { type: "button", "aria-label": `Remove ${r.name}`, onclick: () => patch({ extra: (b().extra || []).filter((e) => `extra:${e.id}` !== r.id) }) }, icon("trash")) : null));
  }
  function partsCard() {
    const p = S.st.parts, cur = p.currency ? ` (${p.currency})` : "", many = p.stages.length > 1, rows = [];
    const sum = (s, name, cls) => h(`tr.${cls}`, h("td", name), h("td"), h("td"), h("td.right", value(s.mass_kg, "mass")), h("td"), h("td.right.muted.small", s.unpriced ? `${s.unpriced} without a cost` : ""), h("td.right.mono", { dataset: { total: name } }, money(s.cost)), h("td.small", `${s.done} of ${s.rows}`));
    for (const s of p.stages) {
      if (many) rows.push(h("tr.rd-stage-row", h("th", { scope: "rowgroup", colspan: "8" }, h("span", s.name))));
      rows.push(...p.rows.filter((r) => r.stage === s.id).map(row));
      if (many) rows.push(sum(s, `Total of ${s.name}`, "rd-sub"));
    }
    return card({ title: "Parts list", id: "rd-bom-card", collapsible: false, body: [
      h("div.rd-inline", h("label.field-label", { for: "rd-currency" }, "Currency"), cell({ id: "rd-currency", label: "Currency", v: p.currency, width: "5rem", max_len: 8, onChange: (v) => patch({ currency: v || null }) }), h("span.grow"),
        h("button.btn", { type: "button", id: "rd-bom-add", onclick: () => patch({ extra: [...(b().extra || []), { id: newId(), name: "Epoxy", quantity: 1 }] }, "Item added to the parts list") }, icon("plus"), "Add an item"),
        h("button.btn", { type: "button", id: "rd-bom-csv", onclick: csv }, icon("download"), "Save as CSV")),
      table({ id: "rd-bom", label: "Parts list", head: ["Part", { text: "Quantity", right: true }, "Material", { text: "Mass", right: true }, "Supplier, part number", { text: `Cost each${cur}`, right: true }, { text: `Cost${cur}`, right: true }, "Have it"], rows, foot: [sum(p.total, "Total", "rd-total")] }),
      h("div", { id: "rd-bom-saved", "aria-live": "polite" })] });
  }
  async function csv() {
    try {
      const s = await api.post("/v1/export/save", await api.post("/v1/design/build/csv", {}));
      document.getElementById("rd-bom-saved").replaceChildren(h("p.small.ok-text", { dataset: { path: s.path } }, `Saved ${s.path}`));
      toast("success", "Parts list saved", { message: s.path });
      setLastAction(`Parts list saved: ${s.path}`);
    } catch (e) { toastError("The parts list was not saved", e); }
  }

  // ------------------------------------------------------------------ checklist (DES-15) and log (DES-16)
  const list = () => ({ done: [], own: [], hidden: [], ...(b().checklist || {}) });
  function checklistCard() {
    const c = S.st.checklist, share = c.total ? c.done / c.total : 0;
    const add = () => { const i = document.getElementById("rd-step-new"), t = i.value.trim(); if (!t) return; i.value = i.defaultValue = ""; const l = list(); patch({ checklist: { ...l, own: [...l.own, { id: newId(), text: t, done: false }] } }, "Step added to the checklist"); };
    const step = h("input.text-field", { id: "rd-step-new", maxlength: "400", placeholder: "A step of your own", "aria-label": "A step of your own" });
    step.addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
    return card({ title: "Build checklist", id: "rd-check-card", collapsible: false, body: [
      h("div.rd-inline", h("div.progress-track.rd-progress", { role: "progressbar", "aria-label": "Build progress", "aria-valuemin": "0", "aria-valuemax": String(c.total), "aria-valuenow": String(c.done) }, (() => { const f = h("div.progress-fill"); f.style.width = `${share * 100}%`; return f; })()),
        h("span.mono", { id: "rd-check-count" }, `${c.done} of ${c.total}`)),
      h("ul.rd-steps", { id: "rd-steps" }, c.rows.map((s) => {
        const i = h("input", { type: "checkbox", id: `rd-step-${s.id.replace(/\W/g, "-")}`, checked: s.done });
        i.addEventListener("change", () => { const l = list(); patch({ checklist: s.own ? { ...l, own: l.own.map((o) => (o.id === s.id ? { ...o, done: i.checked } : o)) } : { ...l, done: i.checked ? [...l.done, s.id] : l.done.filter((x) => x !== s.id) } }); });
        const off = h("button.icon-btn", { type: "button", "aria-label": `Take off the list: ${s.text}`, onclick: () => { const l = list(); patch({ checklist: s.own ? { ...l, own: l.own.filter((o) => o.id !== s.id) } : { ...l, hidden: [...l.hidden, s.id] } }); } }, icon("x"));
        return h("li", h(`label.rd-check${s.done ? ".done" : ""}`, i, s.text), off);
      })),
      h("div.rd-inline", step, h("button.btn.small", { type: "button", id: "rd-step-add", onclick: add }, icon("plus"), "Add"),
        c.hidden ? h("button.btn.small", { type: "button", id: "rd-steps-back", onclick: () => patch({ checklist: { ...list(), hidden: [] } }) }, `Bring back ${c.hidden} removed`) : null)] });
  }
  function logCard() {
    const log = b().log || [], date = h("input.text-field", { type: "date", id: "rd-log-date", value: today(), "aria-label": "Date" });
    const text = h("textarea.text-field", { id: "rd-log-text", rows: "3", maxlength: "4000", "aria-label": "What was done or decided", placeholder: "What was done or decided, and why" });
    if (S.edit) { date.value = S.edit.date; text.value = S.edit.text; }
    const save = () => {
      const t = text.value.trim();
      if (!t || !date.value) return;
      const e = S.edit;
      S.edit = null;
      text.value = "";
      patch({ log: e ? log.map((x) => (x.id === e.id ? { ...x, date: date.value, text: t } : x)) : [...log, { id: newId(), date: date.value, text: t }] }, e ? "Log entry changed" : "Log entry added");
    };
    const shown = log.map((x, i) => [x, i]).sort((p, q) => (p[0].date < q[0].date ? 1 : p[0].date > q[0].date ? -1 : q[1] - p[1])).map(([x]) => x);
    return card({ title: "Design log", id: "rd-log-card", collapsible: false, body: [
      h("div.rd-log-new", date, text, h("div.rd-inline", h("button.btn.primary", { type: "button", id: "rd-log-add", onclick: save }, S.edit ? "Save the change" : "Add to the log"), S.edit ? h("button.btn", { type: "button", onclick: () => { S.edit = null; draw(); } }, "Cancel") : null)),
      shown.length ? h("ol.rd-log", { id: "rd-log" }, shown.map((x) => h("li", h("div.rd-log-head", h("time.mono", { datetime: x.date }, x.date), h("span.grow"),
        h("button.btn.small", { type: "button", onclick: () => { S.edit = x; draw(); document.getElementById("rd-log-text").focus(); } }, "Change"),
        h("button.icon-btn", { type: "button", "aria-label": `Remove the entry of ${x.date}`, onclick: () => patch({ log: log.length > 1 ? log.filter((y) => y.id !== x.id) : null }, "Log entry removed") }, icon("trash"))), h("p", x.text))))
        : h("p.muted", "No entry yet. Notes on a single part go into its Comment tab in the editor.")] });
  }

  function draw() {
    const kept = document.getElementById("rd-log-text"), draft = kept && !S.edit && el.contains(kept) ? kept.value : "";
    keeping(el, () => el.replaceChildren(partsCard(), h("div.rd-cols", h("div.rd-col", checklistCard()), h("div.rd-col", logCard()))));
    if (draft) document.getElementById("rd-log-text").value = draft;
  }
  return { el, load };
}
