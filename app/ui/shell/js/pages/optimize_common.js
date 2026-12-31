// What the three tabs of the Optimize page share (T30; UI_SPEC 5.14; optimize.js): numbers of inputs held in degrees, the before/after table, the plot of a search, the two side views to one scale, the words above a result.
// Every number and outline comes from the sidecar; the picture only places them.
import { h } from "../dom.js";
import { fmt, num } from "../format.js";
import { setLastAction } from "../shell.js";
import { plot } from "../components/plot.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { seriesInUnit } from "./sheet.js";
import { svgEl } from "./drawing.js";

// replaceChildren() would print a null child as the text "null"; skip the absent ones
export const put = (el, ...k) => el.replaceChildren(...k.flat().filter((x) => x !== null && x !== undefined && x !== false));
const RAD = Math.PI / 180;
/** Some inputs are held in degrees (the rail's); the unit functions take radians. */
export const kindOf = (v, kind) => (kind === "angle_deg" ? [v === null || v === undefined ? v : v * RAD, "angle"] : [v, kind]);
export const shown = (v, kind, opts) => num(...kindOf(v, kind), opts);
export const held = (v, kind) => (kind === "angle_deg" && v !== null ? +(v / RAD).toPrecision(13) : v);

/** The difference of two numbers with its sign, in the unit shown. */
export function change(before, after, kind) {
  const el = h("span.mono", "—");
  const [a, k] = kindOf(before, kind), [b] = kindOf(after, kind);
  if (!Number.isFinite(a) || !Number.isFinite(b)) return el;
  const d = Math.abs(b - a) <= 1e-9 * Math.max(Math.abs(a), Math.abs(b)) ? 0 : b - a;                  // the last digits of the calculation are no change
  fmt(Math.abs(d), k, { sig: 3 }).then((r) => { el.textContent = d === 0 ? "none" : `${d > 0 ? "+" : "−"}${r.text}`; }).catch(() => {});
  return el;
}

/** Rows [name, before, after, kind, dataset] of a before/after table (UX-OP3); a string alone is a heading. */
export function beforeAfter(id, label, rows, heads = ["Before", "After"]) {
  return h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": label }, h("table.lq-table", { id, "aria-label": label },
    h("thead", h("tr", h("th", { scope: "col" }, ""), heads.map((t) => h("th.right", { scope: "col" }, t)), h("th.right", { scope: "col" }, "Change"))),
    h("tbody", rows.map((r) => (typeof r === "string" ? h("tr.op-head", h("th", { scope: "rowgroup", colspan: "4" }, r))
      : h("tr", { dataset: r[4] || {} }, h("th", { scope: "row" }, r[0]), h("td.right", shown(r[1], r[3])), h("td.right", shown(r[2], r[3])), h("td.right", change(r[1], r[2], r[3]))))))));
}

/** The goal against the points tried: every point and the best so far (UX-OP2). A plot that goes on with setRows(). */
export function historyPlot(id, { title, x, y, kind, height = 260 }) {
  const box = h("div", { id }, h("p.muted", "Waiting for the first one."));
  let p = null, seq = 0;
  async function setRows(rows) {
    const k = ++seq;
    let best = null;
    const flown = rows.map((r) => (r.error || !Number.isFinite(r.goal) ? null : kindOf(r.goal, kind)[0]));
    const top = rows.map((r, i) => { if (r.best && flown[i] !== null) best = flown[i]; return best; });
    const u = await seriesInUnit([flown, top], kindOf(1, kind)[1]);
    if (k !== seq) return;
    const n = rows.map((r) => r.n), unit = u.unit;
    if (p && p.opUnit === unit) { p.setValues(n, [u.arrays[1], u.arrays[0]]); return; }
    if (p) p.destroy();
    p = plot({ id: `${id}-plot`, title, x: { label: x, unit: "", values: n, int: true }, y: { label: y, unit }, height, filename: "history.csv",
      series: [{ label: "Best so far", values: u.arrays[1], role: "current" }, { label: "Each one tried", values: u.arrays[0] }] });
    p.opUnit = unit;
    box.replaceChildren(p);
  }
  box.setRows = setRows;
  box.close = () => { seq++; if (p) p.destroy(); p = null; box.replaceChildren(); };
  return box;
}

/** Two rockets from the side in one drawing, to one scale, nose tip on nose tip: before in grey dashes, after in the accent colour (UX-OP3). */
export function overlay(d) {
  const boxes = [d.before, d.after];
  const L = Math.max(...boxes.map((r) => r.length_m)), xs = [], ys = [];
  for (const r of boxes) for (const i of r.items) for (const q of i.poly) { xs.push(q[0]); ys.push(q[1]); }
  const m = 0.03 * L, x0 = Math.min(0, ...xs) - m, x1 = Math.max(L, ...xs) + m, y1 = Math.max(...ys.map(Math.abs)) + m;
  const svg = svgEl("svg", { class: "drawing op-overlay", id: "op-overlay", viewBox: `${x0} ${-y1} ${x1 - x0} ${2 * y1}`, role: "img", preserveAspectRatio: "xMidYMid meet",
    "aria-label": "Side view of both rockets to one scale: the present one in grey dashes, the optimised one in the accent colour" });
  for (const which of ["before", "after"]) {
    const g = svgEl("g", { class: `op-${which}`, transform: "scale(1,-1)", "data-which": which });
    for (const i of d[which].items) g.append(svgEl("polygon", { points: i.poly.map((q) => `${q[0]},${q[1]}`).join(" "), class: `op-part op-${i.kind}`, "data-part": i.id, "data-name": i.name, "data-kind": i.kind }));
    svg.append(g);
  }
  return h("div", svg, h("p.small.op-legend", h("span.op-key.before", { "aria-hidden": "true" }), "before, ", shown(d.before.length_m, "length"), " long", h("span.op-key.after", { "aria-hidden": "true" }), "after, ", shown(d.after.length_m, "length"), " long"));
}

/** What to say above a result about whether it still belongs to the project. */
export function standing(part, st, { run, undo }) {
  const v = st[part];
  if (v.status === "outdated") return banner("warning", "Outdated: the project has changed since this run, so its numbers are not those of the present design.", { action: "Run again", onAction: run });
  if (v.status === "applied") return banner("success", "The project has this design now.", { action: "Undo", onAction: undo });
  if (v.status === "current" && v.same_settings === false) return banner("info", "The settings on the left have changed since this run.", { action: "Run again", onAction: run });
  return null;
}

export async function saveCsv(what) {
  try {
    const f = await api.post("/v1/opt/csv", { what });
    const r = await api.post("/v1/export/save", { filename: f.filename, text: f.text });
    toast("success", "Table saved", { message: r.path });
    setLastAction(`Saved ${f.filename}`);
    return f;
  } catch (e) { toastError("The table was not saved", e); return null; }
}
