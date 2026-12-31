// UX-NF1 number display and SH-13 unit input through the T5 functions in the sidecar
// (rocketstudio.units.format_quantity / parse). The UI never rounds or converts numbers itself,
// so display rounding cannot feed back into the model (A13).
//
// fmt(valueSI, kind, opts) -> Promise<{text, unit, unit_text, value_in_unit}>; calls made in the
// same task are batched into one POST /v1/units/format. Elements made by num() re-format when
// the unit system or a per-quantity override changes (UX-X5).
import { api } from "./api.js";
import { prefs, onPrefs } from "./prefs.js";
import { h } from "./dom.js";

let table = null;
let tablePromise = null;
const cache = new Map();
let queue = [];
let scheduled = false;

export function unitTable() {
  if (table) return Promise.resolve(table);
  if (!tablePromise) {
    tablePromise = api.get("/v1/units/table").then((t) => (table = t)).catch((e) => { tablePromise = null; throw e; });
  }
  return tablePromise;
}

export function quantityOf(kind) {
  if (!table) return kind;
  return (table.kinds[kind] && table.kinds[kind].quantity) || kind;
}

function systemOpts() {
  return { system: prefs.unit_system === "Imperial" ? "Imperial" : "SI", overrides: prefs.unit_overrides || {},
    sci: prefs.sci_notation !== false, ...(prefs.decimals >= 0 ? { decimals: prefs.decimals } : {}) };       // SET-01 (T25)
}

function key(item) {
  return JSON.stringify(item);
}

async function flush() {
  scheduled = false;
  const batch = queue;
  queue = [];
  if (!batch.length) return;
  try {
    const res = await api.post("/v1/units/format", { items: batch.map((b) => b.item) });
    res.items.forEach((r, i) => {
      const b = batch[i];
      if (r.error) { cache.delete(b.k); b.reject(Object.assign(new Error(r.error.message), { info: r.error })); }
      else { cache.set(b.k, Promise.resolve(r)); b.resolve(r); }
    });
  } catch (e) {
    for (const b of batch) { cache.delete(b.k); b.reject(e); }
  }
}

/** Format one value. item: {value, kind, unit?, sig?} or {format: "duration"|"motor"|"number", ...}. */
export function format(item) {
  const full = { ...systemOpts(), ...item };
  if (!full.format || full.format === "quantity") {
    if (prefs.unit_system !== "Custom") full.overrides = item.overrides || {};
    if (prefs.unit_system === "Custom") full.overrides = { ...(prefs.unit_overrides || {}), ...(item.overrides || {}) };
  }
  const k = key(full);
  if (cache.has(k)) return cache.get(k);
  const p = new Promise((resolve, reject) => queue.push({ item: full, k, resolve, reject }));
  cache.set(k, p);
  if (!scheduled) { scheduled = true; queueMicrotask(flush); }
  if (cache.size > 20000) cache.clear();
  return p;
}

export const fmt = (value, kind, opts = {}) => format({ value, kind, ...opts });

/** A number element (UX-P2, UX-NF1): mono, tabular, always with its unit; re-formats on unit change. */
export function num(value, kind, opts = {}) {
  const el = h("span.num", { dataset: { kind } });
  setNum(el, value, kind, opts);
  return el;
}

export function setNum(el, value, kind, opts = {}) {
  el._num = { value, kind, opts };
  el.dataset.si = value === null || value === undefined ? "" : String(value);
  if (value === null || value === undefined || !Number.isFinite(value)) {
    el.textContent = "—";
    el.setAttribute("aria-label", "no value");
    return Promise.resolve();
  }
  const gen = (el._gen = (el._gen || 0) + 1);
  return fmt(value, kind, opts).then((r) => {
    if (el._gen !== gen) return;
    el.textContent = r.text;
    el.title = `${r.text} (exact SI: ${value})`;
  }).catch(() => {
    if (el._gen === gen) el.textContent = String(value);
  });
}

// T32: a sentence of the engine with SI numbers in it ("31.2 m/s is above 27 m/s", "15 to 35 m/s"), in the user's units. In SI it stays as the engine wrote it.
const NUMBER = "-?\\d+(?:\\.\\d+)?(?:e[+-]?\\d+)?";
const SI_NUMBERS = new RegExp(`(?<![\\w.])(${NUMBER}(?:(?: to | · )${NUMBER})*) (m/s|Pa|J|m)(?![\\w/²³])`, "g");
const SI_KIND = { "m/s": "speed", Pa: "pressure", J: "energy", m: "altitude" };
async function setWords(el) {
  const text = el.dataset.siWords, gen = (el._gen = (el._gen || 0) + 1);
  if (prefs.unit_system === "SI") { el.textContent = text; return; }
  const found = [...text.matchAll(SI_NUMBERS)];
  const now = await Promise.all(found.map(async ([, list, unit]) => {
    const parts = list.split(/( to | · )/), done = await Promise.all(parts.filter((_, i) => i % 2 === 0).map((v) => fmt(Number(v), SI_KIND[unit]).then((r) => r.text)));
    const last = done.length - 1, end = done[last].replace(/^[^ ]+/, "");
    return parts.map((x, i) => (i % 2 ? x : i / 2 < last && done[i / 2].endsWith(end) ? done[i / 2].slice(0, done[i / 2].length - end.length) : done[i / 2])).join("");
  })).catch(() => null);
  if (el._gen !== gen) return;
  let i = 0;
  el.textContent = now ? text.replace(SI_NUMBERS, () => now[i++]) : text;
}
export function inYourUnits(text) {
  const el = h("span.si-words", { dataset: { siWords: String(text) } }, String(text));
  setWords(el);
  return el;
}

/** UX-X5: re-format every number on screen after a unit change. */
export function refreshAll(root = document) {
  cache.clear();
  const els = root.querySelectorAll(".num");
  return Promise.all([...[...els].map((el) => el._num && setNum(el, el._num.value, el._num.kind, el._num.opts)), ...[...root.querySelectorAll(".si-words")].map(setWords)]);
}

onPrefs((p, changed) => {
  if (changed.some((k) => ["unit_system", "unit_overrides", "sci_notation", "decimals"].includes(k))) {
    refreshAll();
    for (const fn of unitSubs) fn();
  }
});

const unitSubs = new Set();
export function onUnits(fn) { unitSubs.add(fn); return () => unitSubs.delete(fn); }

/** SH-13: parse "4 in", "2 in + 5 mm", "300 psi" -> exact SI double (T5 parser). */
export function parse(text, quantity, unit, field = "") {
  return api.post("/v1/units/parse", { text, quantity, unit, field });
}

export async function displayUnit(quantity) {
  const t = await unitTable();
  const q = t.quantities[quantity];
  if (!q) return null;
  const ov = prefs.unit_system === "Custom" ? (prefs.unit_overrides || {}) : {};
  if (ov[quantity]) return ov[quantity];
  return prefs.unit_system === "Imperial" ? q.imperial_unit : q.si_unit;
}
