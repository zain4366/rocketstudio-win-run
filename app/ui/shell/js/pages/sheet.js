// Helpers shared by the Solid Motor and Nozzle result sheets (T9): figure frames, title blocks,
// arrays in display units, the "not checked at source" badge and the data-source row.
import { h, icon, plainWords } from "../dom.js";
import { format, num } from "../format.js";
import { api } from "../api.js";
import { prefs } from "../prefs.js";
import { verifyBadge, sourceTag } from "../components/badge.js";
import { openCredibility } from "../components/credibility.js";

export const clone = (x) => JSON.parse(JSON.stringify(x));
export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export function figureFrame(caption, tools = null, id = null) {
  const body = h("div.figure-fill");
  const cap = h("figcaption.figure-cap", h("span", caption), tools ? h("span.figure-tools", tools) : null);
  return { el: h("figure.sheet-figure.sheet-figure-auto", { id }, cap, body), body, cap };
}

export function titleBlock(rows, label = "Title block") {
  return h("table.title-block", { "aria-label": label },
    h("tbody", rows.map(([k, v]) => h("tr", h("th", { scope: "row" }, k), h("td", v)))));
}

/** SI array -> values in the display unit of `kind`, with the unit text (formatted by the sidecar). */
export async function inUnit(values, kind) {
  const rs = await Promise.all(values.map((v) => (v === null || v === undefined ? null : format({ value: v, kind }))));
  const first = rs.find((r) => r);
  return { values: rs.map((r) => (r ? r.value_in_unit : null)), texts: rs.map((r) => (r ? r.text : "—")),
    unit: first ? (first.unit_text || first.unit || "") : "" };
}

/** One formatted value as text, into an element (async, "…" until it arrives). */
export function valueText(value, kind, opts = {}) {
  const el = h("span.mono", value === null || value === undefined ? "—" : "…");
  if (value !== null && value !== undefined) format({ value, kind, ...opts }).then((r) => { el.textContent = r.text; }).catch(() => { el.textContent = "—"; });
  return el;
}

/** Data source of a result: tag, ESTIMATE badge (opens the credibility record) and the source's own words. */
const TAGS = { cea: "NASA data", table: "Embedded table", screening: "Screening correlation", entered: "Entered values" };
export function sourceRow(label, text, badge, cred, kind = null) {
  if (!text) return h("div.source-row");
  text = plainWords(text);
  return h("div.source-row", { dataset: { sourceKind: kind || "motor" } },
    h("span.muted", label), kind ? sourceTag(TAGS[kind] || kind) : null,
    badge ? verifyBadge(badge, cred ? (a) => openCredibility(a, cred) : null) : null,
    h("span.source-text", text));
}

/** Badge for a number or formula that has not been compared with its source (verified: false). */
export function notCheckedBadge(item) {
  const b = h("button.badge.warning.badge-btn.not-checked", { type: "button", dataset: { unverified: item.item },
    "aria-label": `${item.title}: open credibility details`, "aria-haspopup": "dialog" },
  icon("triangle-exclamation-point"), h("span", "Not checked at source"));
  b.addEventListener("click", () => openCredibility(b, item.credibility,
    h("div.cred-unverified", { dataset: { unverified: item.item } }, h("div.cred-head.warning", icon("triangle-exclamation-point"), h("strong", "Not checked at source")),
      h("p.cred-rule", item.note))));
  return h("div.unverified-row", b, h("span.small", h("strong", `${item.title}. `), item.note));
}

/** A definition list of label / formatted value pairs. rows: [[label, value, kind]] */
export function factList(rows) {
  return h("dl.inspector-dl.fact-list", rows.flatMap(([k, v, kind]) => [h("dt", k),
    h("dd", typeof v === "number" ? valueText(v, kind || "ratio") : (v === null || v === undefined ? "—" : v))]));
}

/** Regression rates (stored in m/s) as the length unit per second: mm/s in SI, in/s in Imperial. */
export async function rateInUnit(arrays) {
  const r = await seriesInUnit(arrays, "length");
  return Object.assign({}, r, { unit: `${r.unit}/s` });
}

/** Long SI arrays (curves) -> display-unit arrays, converted by the sidecar in a few requests. */
export async function seriesInUnit(arrays, kind) {
  const flat = [];
  for (const a of arrays) for (const v of a) flat.push(v);
  const out = new Array(flat.length);
  let unit = "";
  const system = prefs.unit_system === "Imperial" ? "Imperial" : "SI";
  const overrides = prefs.unit_system === "Custom" ? (prefs.unit_overrides || {}) : {};
  for (let a = 0; a < flat.length; a += 4000) {
    const chunk = flat.slice(a, a + 4000);
    const res = await api.post("/v1/units/format", { system, overrides, items: chunk.map((v) => ({ value: Number.isFinite(v) ? v : 0, kind })) });
    res.items.forEach((r, k) => { out[a + k] = Number.isFinite(chunk[k]) ? r.value_in_unit : null; if (!unit) unit = r.unit_text || r.unit || ""; });
  }
  const split = [];
  let o = 0;
  for (const a of arrays) { split.push(out.slice(o, o + a.length)); o += a.length; }
  return { arrays: split, unit };
}

/** A number element that re-formats itself on a unit change (same as KPI values). */
export const numEl = (value, kind) => num(value, kind);

/** Message of a sidecar error with its fix. */
export const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.why ? ` (${i.why})` : ""}${i.fix ? `. Fix: ${i.fix}` : ""}`; };

/** An export button: POST `route` {kind} and what `more()` adds (T27), toast with the saved path; disabled with a reason when `why` is set. */
export function exportButton({ label, route, kind, id, why = null, onDone, more }) {
  const b = h("button.btn.small.export-btn", { type: "button", id, dataset: { kind }, disabled: why ? true : null, "aria-disabled": why ? "true" : null }, icon("download"), label);
  if (why) b.title = why;
  b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      const r = await api.post(route, { kind, ...(more ? more() : {}) });
      const { toast } = await import("../components/toast.js");
      toast("success", `${label} saved`, { message: r.path });
      if (onDone) onDone(r);
    } catch (e) {
      const { toastError } = await import("../components/toast.js");
      toastError(`Could not save ${label}`, e);
    } finally { b.disabled = !!why; }
  });
  return b;
}
