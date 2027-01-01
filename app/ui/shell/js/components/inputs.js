// Inputs: UX-C1 number input with units, UX-C2 slider + input pair, UX-C3 segmented control,
// UX-C4 select/combobox with search and recent items. Values are SI; text in and out goes
// through the sidecar's T5 unit functions (SH-13 parse, UX-NF1 format).
import { h, icon, uid, debounce, announce } from "../dom.js";
import { format, parse, unitTable, displayUnit, onUnits } from "../format.js";
import { tooltip, fieldTip } from "./overlay.js";

const stripUnit = (r) => (r.unit_text && r.text.endsWith(r.unit_text) ? r.text.slice(0, -r.unit_text.length).trim() : r.text);

/**
 * UX-C1. opts: {label, quantity, kind?, value (SI), min, max (hard limits, SI), vmin, vmax (validated
 * range, SI), step (in the shown unit, default 1), onCommit(valueSI) (may return a promise),
 * linked: "text" (value computed from another field), tip: {definition, symbol, source}, id, units?,
 * and for T27 optional: true (the field may be emptied; onCommit(null)), auto: the value taken while it is empty (SI), empty: what an
 * empty field says instead of "auto", bare: true (a cell of a table: no unit, the value taken in brackets), unit: the unit shown first,
 * whole: true (a count)}
 * Exact values (A13): the value is the exact SI double parsed from what was typed; the shown
 * rounding never feeds back (an unedited field commits nothing).
 */
export function numberInput(opts) {
  const id = opts.id || uid("num");
  const msgId = `${id}-msg`;
  const kind = opts.kind || opts.quantity;
  const field = h("input.num-field", { id, type: "text", inputmode: "decimal", autocomplete: "off", spellcheck: "false",
    "aria-describedby": msgId, dataset: { quantity: opts.quantity } });
  const unitSel = h("select.unit-select", { "aria-label": `${opts.label} unit` });
  const msg = h("div.field-msg", { id: msgId, "aria-live": "polite" });
  const link = opts.linked ? h("span.linked", { tabindex: "0", "aria-label": `Linked: ${opts.linked}` }, icon("link")) : null;
  if (link) tooltip(link, `Computed from ${opts.linked}`);
  const label = h("label.field-label", { for: id }, opts.label);
  const oneUnit = opts.bare ? null : h("span.unit-text.unit-one", { hidden: true });      // T27: the only unit of a field, "%" for one
  const wrap = h("div.num-input", field, unitSel, oneUnit, link);
  const digits = opts.whole ? { decimals: 0 } : { sig: opts.sig };
  // inline: label and value on one row (input sheets on module pages); default: label above
  const el = h(`div.field${opts.inline ? ".inline" : ""}`, { dataset: { component: "UX-C1" } }, label, wrap, msg);
  const st = { value: opts.value, unit: null, edited: false, busy: null, shownText: "" };
  if (opts.tip) {
    tooltip(label, () => fieldTip({ title: opts.label, symbol: opts.tip.symbol, definition: opts.tip.definition,
      units: st.unit, range: rangeText(), source: opts.tip.source }));
  }

  let rangeStr = "";
  async function computeRange() {
    if (!Number.isFinite(opts.min) && !Number.isFinite(opts.max)) { rangeStr = ""; return; }
    const f = (v) => (Number.isFinite(v) ? format({ value: v, kind, unit: st.unit, ...digits }).then(stripUnit) : Promise.resolve("…"));
    const [a, b] = await Promise.all([f(opts.min), f(opts.max)]);
    rangeStr = `${a} to ${b} ${unitLabel()}`;
  }
  const rangeText = () => rangeStr;
  const unitLabel = () => (unitSel.selectedOptions[0] ? unitSel.selectedOptions[0].textContent : "");

  async function fillUnits() {
    const t = await unitTable();
    const q = t.quantities[opts.quantity];
    const list = opts.units || (q ? q.units.map((u) => u.symbol) : []);
    unitSel.replaceChildren(...list.map((u) => {
      const d = q && q.units.find((x) => x.symbol === u);
      return h("option", { value: u }, d ? d.display || u : u);
    }));
    const usual = opts.unit || (await displayUnit(opts.quantity));
    st.unit = st.unit && list.includes(st.unit) ? st.unit : list.includes(usual) ? usual : list[0];
    unitSel.value = st.unit;
    unitSel.hidden = list.length <= 1 || !!opts.bare;
    const only = q && list.length === 1 ? q.units.find((x) => x.symbol === list[0]) : null;
    if (oneUnit) { oneUnit.textContent = only ? only.display : ""; oneUnit.hidden = !oneUnit.textContent; }
  }

  // T27: an empty optional field says "auto", with the value the solver took if there is one
  async function showAuto() {
    if (!opts.optional) return;
    const r = Number.isFinite(opts.auto) ? await format({ value: opts.auto, kind, unit: st.unit, ...digits }) : null;
    field.placeholder = r ? (opts.bare ? `(${stripUnit(r)})` : `auto (${stripUnit(r)})`) : opts.empty || "auto";
  }

  async function show() {
    showAuto().catch(() => {});
    if (st.value === null || st.value === undefined || !Number.isFinite(st.value)) { field.value = ""; return; }
    const r = await format({ value: st.value, kind, unit: st.unit, ...digits });
    st.shownText = stripUnit(r);
    st.inUnit = r.value_in_unit;
    if (document.activeElement !== field || !st.edited) field.value = st.shownText;
  }

  function setState(cls, text) {
    el.classList.remove("invalid", "outside");
    if (cls) el.classList.add(cls);
    field.setAttribute("aria-invalid", cls === "invalid" ? "true" : "false");
    msg.textContent = text || "";
  }

  function check(v) {
    if (Number.isFinite(opts.min) && v < opts.min || Number.isFinite(opts.max) && v > opts.max) {
      return ["invalid", `Out of range: allowed ${rangeText()}`];
    }
    if (Number.isFinite(opts.vmin) && v < opts.vmin || Number.isFinite(opts.vmax) && v > opts.vmax) {
      return ["outside", "Outside the validated range; allowed, but the result will be marked"];
    }
    return [null, ""];
  }

  async function commit(text) {
    if (!st.edited) return;
    if (!String(text).trim() && opts.optional) {
      setState(null, "");
      st.value = null; st.inUnit = null; st.edited = false;
      delete field.dataset.dirty;
      if (opts.onCommit) await opts.onCommit(null);
      return;
    }
    if (!String(text).trim()) { setState("invalid", "Enter a value with a unit, e.g. 12.5 mm"); return; }
    try {
      const r = await parse(text, opts.quantity, st.unit, opts.label);
      const [cls, m] = check(r.value_si);
      if (cls === "invalid") { setState(cls, m); return; }
      setState(cls, m);
      st.value = r.value_si;
      st.edited = false;
      delete field.dataset.dirty;
      if (opts.onCommit) await opts.onCommit(st.value);
      el.dispatchEvent(new CustomEvent("commit", { detail: { value: st.value }, bubbles: true }));
      await show();
    } catch (e) {
      const i = e.info || { message: String(e.message || e) };
      setState("invalid", [i.message, i.fix].filter(Boolean).join(". "));
    }
  }

  async function stepBy(n) {
    if (opts.optional && !Number.isFinite(st.inUnit)) return;          // nothing entered: nothing to step from
    const base = Number.isFinite(st.inUnit) ? st.inUnit : 0;
    const step = (opts.step || 1) * n;
    const next = +(base + step).toPrecision(12);
    st.edited = true;
    await commit(String(next));
    announce(`${opts.label} ${field.value} ${unitLabel()}`);
  }

  field.addEventListener("input", () => { st.edited = true; field.dataset.dirty = "1"; setState(null, ""); });
  field.addEventListener("focus", async () => {
    await ready;                                                        // a field focused the moment it is made: its unit first
    await computeRange();
    if (!el.classList.contains("invalid") && !el.classList.contains("outside")) msg.textContent = rangeStr ? `Valid: ${rangeStr}` : "";
    field.select();
  });
  field.addEventListener("blur", () => { commit(field.value); if (!el.classList.contains("invalid") && !el.classList.contains("outside")) msg.textContent = ""; });
  field.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); commit(field.value); }
    else if (e.key === "Escape" && st.edited) { e.preventDefault(); e.stopPropagation(); st.edited = false; delete field.dataset.dirty; setState(null, ""); show(); }
    else if (e.key === "ArrowUp" || e.key === "ArrowDown") { e.preventDefault(); stepBy((e.key === "ArrowUp" ? 1 : -1) * (e.shiftKey ? 10 : 1)); }
  });
  // scroll changes the value only while the field has focus (UX-C1)
  field.addEventListener("wheel", (e) => {
    if (document.activeElement !== field) return;
    e.preventDefault();
    stepBy((e.deltaY < 0 ? 1 : -1) * (e.shiftKey ? 10 : 1));
  }, { passive: false });
  unitSel.addEventListener("change", () => { st.unit = unitSel.value; st.edited = false; show(); });

  const ready = fillUnits().then(show).then(computeRange).catch(() => {});
  const off = onUnits(() => { st.unit = null; fillUnits().then(show); });
  el.ready = ready;
  el.input = field;
  el.getValue = () => st.value;
  el.setValue = (v) => { st.value = v; st.edited = false; setState(null, ""); return show(); };
  el.destroy = off;
  return el;
}

/** UX-C2 slider + input pair for continuous values; live update with debounce (in the shown unit). */
export function sliderPair({ label, min, max, step = 1, value, unit = "", quantity = "ratio", onInput, id: given }) {
  const id = given || uid("sl");
  const range = h("input.slider", { type: "range", id, min, max, step, value, "aria-label": label });
  const box = h("input.num-field.slider-num", { type: "text", inputmode: "decimal", value: String(value), "aria-label": `${label} value` });
  const send = debounce(async (v) => {
    if (!onInput) return;
    const r = quantity === "ratio" ? { value_si: v } : await parse(`${v} ${unit}`, quantity);
    onInput(r.value_si, v);
  }, 120);
  range.addEventListener("input", () => { box.value = range.value; send(+range.value); });
  box.addEventListener("change", () => {
    const v = Math.min(max, Math.max(min, parseFloat(box.value)));
    if (!Number.isFinite(v)) { box.value = range.value; return; }
    range.value = String(v); box.value = String(v); send(v);
  });
  return h("div.field.slider-pair", { dataset: { component: "UX-C2" } },
    h("label.field-label", { for: id }, label), h("div.slider-row", range, box, unit ? h("span.unit-text", unit) : null));
}

/** UX-C3 segmented control (radiogroup, arrow keys move and select). */
export function segmented({ label, options, value, onChange, small = false }) {
  const group = h(`div.segmented${small ? ".small" : ""}`, { role: "radiogroup", "aria-label": label, dataset: { component: "UX-C3" } });
  const btns = options.map(([v, text]) => h("button.seg", { type: "button", role: "radio", dataset: { value: v },
    "aria-checked": String(v === value), tabindex: v === value ? "0" : "-1", onclick: () => select(v, true) }, text));
  group.append(...btns);
  function select(v, fire) {
    value = v;
    for (const b of btns) {
      const on = b.dataset.value === v;
      b.setAttribute("aria-checked", String(on));
      b.tabIndex = on ? 0 : -1;
    }
    if (fire && onChange) onChange(v);
  }
  group.addEventListener("keydown", (e) => {
    const i = btns.findIndex((b) => b.dataset.value === value);
    let j = null;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") j = (i + 1) % btns.length;
    if (e.key === "ArrowLeft" || e.key === "ArrowUp") j = (i - 1 + btns.length) % btns.length;
    if (e.key === "Home") j = 0;
    if (e.key === "End") j = btns.length - 1;
    if (j !== null) { e.preventDefault(); select(btns[j].dataset.value, true); btns[j].focus(); }
  });
  group.setValue = (v) => select(v, false);
  group.getValue = () => value;
  return group;
}

/** UX-C4 combobox with search; recent items on top. items: [{value, label, hint?}] */
export function combobox({ label, items, value, recent = [], onChange, placeholder = "Search…", id: given }) {
  const id = given || uid("cb");
  const listId = `${id}-list`;
  const input = h("input.combo-input", { id, type: "text", role: "combobox", "aria-autocomplete": "list", "aria-expanded": "false",
    "aria-controls": listId, autocomplete: "off", placeholder, spellcheck: "false" });
  const list = h("ul.combo-list", { id: listId, role: "listbox", "aria-label": `${label} options`, hidden: true });
  const toggle = h("button.icon-btn.combo-toggle", { type: "button", tabindex: "-1", "aria-label": `Show ${label} options` }, icon("chevron-down"));
  const el = h("div.field.combo", { dataset: { component: "UX-C4" } }, h("label.field-label", { for: id }, label), h("div.combo-wrap", input, toggle), list);
  let active = -1;
  let shown = [];
  const byVal = new Map(items.map((i) => [i.value, i]));
  const recentList = () => recent.filter((v) => byVal.has(v));

  function render(q) {
    const s = (q || "").trim().toLowerCase();
    const match = (i) => !s || i.label.toLowerCase().includes(s) || String(i.value).toLowerCase().includes(s);
    const rec = s ? [] : recentList().map((v) => byVal.get(v));
    const rest = items.filter((i) => match(i) && !rec.includes(i));
    shown = [...rec, ...rest];
    list.replaceChildren();
    if (rec.length) list.append(h("li.combo-group", { role: "presentation" }, "Recent"));
    shown.forEach((it, k) => {
      if (k === rec.length && rec.length) list.append(h("li.combo-group", { role: "presentation" }, "All"));
      list.append(h("li.combo-opt", { role: "option", id: `${id}-o${k}`, "aria-selected": String(it.value === value),
        dataset: { value: it.value }, onmousedown: (e) => { e.preventDefault(); pick(it); } },
      h("span", it.label), it.hint ? h("span.muted.combo-hint", it.hint) : null));
    });
    if (!shown.length) list.append(h("li.combo-empty", { role: "presentation" }, "No match"));
    setActive(shown.length ? 0 : -1);
  }
  function setActive(k) {
    active = k;
    list.querySelectorAll(".combo-opt").forEach((o, i) => o.classList.toggle("active", i === k));
    if (k >= 0) {
      input.setAttribute("aria-activedescendant", `${id}-o${k}`);
      const o = document.getElementById(`${id}-o${k}`);
      if (o) o.scrollIntoView({ block: "nearest" });
    } else input.removeAttribute("aria-activedescendant");
  }
  function open() { if (!list.hidden) return; list.hidden = false; input.setAttribute("aria-expanded", "true"); render(""); }
  function close() { list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); }
  function pick(it) {
    value = it.value;
    input.value = it.label;
    recent = [it.value, ...recent.filter((v) => v !== it.value)].slice(0, 5);
    close();
    if (onChange) onChange(it.value);
  }
  input.addEventListener("input", () => { open(); render(input.value); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); if (list.hidden) open(); else setActive(Math.min(shown.length - 1, active + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive(Math.max(0, active - 1)); }
    else if (e.key === "Enter" && !list.hidden && active >= 0) { e.preventDefault(); pick(shown[active]); }
    else if (e.key === "Escape" && !list.hidden) { e.preventDefault(); e.stopPropagation(); close(); input.value = byVal.has(value) ? byVal.get(value).label : ""; }
  });
  input.addEventListener("blur", () => setTimeout(close, 100));
  toggle.addEventListener("click", () => { if (list.hidden) { open(); input.focus(); } else close(); });
  input.value = byVal.has(value) ? byVal.get(value).label : "";
  el.input = input;
  el.getValue = () => value;
  return el;
}
