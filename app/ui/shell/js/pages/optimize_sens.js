// Optimize page, Sensitivity tab (T30; UI_SPEC 5.14; OPT-05): how the apogee, the largest Mach number, the rail-exit speed, the stability margin, the landing distance and the total impulse answer to every number of the project,
// from the exact derivatives of the app's own flight, ranked; beside it the Monte Carlo's global sensitivity (MC-04) for the same spreads. `localBlock` is the short table on the Monte Carlo page's Sensitivity tab.
// Every number comes from the sidecar (rocketstudio.opt.gradients through GET /v1/opt/state); the page sorts and filters.
import { h, icon } from "../dom.js";
import { num } from "../format.js";
import { card } from "../components/card.js";
import { segmented } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { kpi } from "../components/kpi.js";
import { banner, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { figureFrame } from "./sheet.js";
import { put, saveCsv, shown, standing } from "./optimize_common.js";

const MC = { apogee_m: "apogee_agl_m", max_mach: "max_mach", rail_exit_speed_m_s: "rail_exit_speed_m_s", stability_cal: "min_stability_margin_cal", landing_distance_m: "landing_distance_m" };
const SHORT = { apogee_m: "Apogee", max_mach: "Max Mach", rail_exit_speed_m_s: "Rail exit", stability_cal: "Stability", landing_distance_m: "Landing distance", total_impulse_Ns: "Total impulse" };
const FIRST = 20;
const share = (v) => (!Number.isFinite(v) ? "—" : v <= 0 ? "0 %" : v < 0.001 ? "< 0.1 %" : `${(100 * v).toPrecision(v < 0.1 ? 2 : 3)} %`);
const pct = (v) => (Number.isFinite(v) ? `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toPrecision(2)} %` : "—");
const kindFor = (st, key) => (st.outputs.find((o) => o.id === key) || {}).kind || "ratio";
const labelFor = (st, key) => (st.outputs.find((o) => o.id === key) || {}).label || key;

// the Monte Carlo's additions to the rail's angles are the rail's own inputs once more
const TWICE = new Set(["spread:rail_inclination", "spread:rail_heading"]);
const partOf = (r) => (r.module === "spread" ? "Whole flight" : r.part);
/** The rows by the size of their effect on one output; those without any are left out. */
export const rank = (rows, key) => rows.filter((r) => r.effect[key] !== 0 && !TWICE.has(r.id)).sort((a, b) => Math.abs(b.effect[key]) - Math.abs(a.effect[key]));

/** A signed change in the unit shown. */
function signed(v, kind) {
  const el = h("span.op-signed", v > 0 ? "+" : v < 0 ? "−" : "");
  el.append(num(Math.abs(v), kind, { sig: 3 }));
  return el;
}

/** The ranked table (id) of one output: part, input, its value, the step, what the step does, a bar of that size. */
export function rankTable(id, st, rows, key, top) {
  const kind = kindFor(st, key);
  return h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": `Inputs ranked by their effect on ${labelFor(st, key).toLowerCase()}` }, h("table.lq-table.op-rank", { id, "aria-label": `Inputs ranked by their effect on ${labelFor(st, key).toLowerCase()}` },
    h("thead", h("tr", h("th.right", { scope: "col" }, "Rank"), h("th", { scope: "col" }, "Input"), h("th.right", { scope: "col" }, "Now"), h("th.right", { scope: "col" }, "Step"), h("th.right", { scope: "col" }, `${SHORT[key]} changes by`), h("th", { scope: "col" }, h("span.sr-only", "Size")), h("th.right", { scope: "col", title: "The change in per cent when the input grows by 1 %" }, "For +1 %"))),
    h("tbody", rows.map((r) => {
      const e = r.effect[key], size = top ? Math.abs(e) / top : 0;
      return h("tr", { dataset: { input: r.id, effect: String(e) } }, h("td.right.mono", String(r.rank)), h("th", { scope: "row" }, h("span.op-part-name", partOf(r)), h("span", r.label)), h("td.right", shown(r.value, r.kind)), h("td.right.mono", r.step_words), h("td.right", signed(e, kind)),
        h("td.op-bar-cell", h(`span.op-bar.${e < 0 ? "down" : "up"}`, { "aria-hidden": "true", style: `width:${Math.max(1, 100 * size).toFixed(1)}%` })), h("td.right.mono", pct(r.elasticity[key])));
    }))));
}

export function sensTab({ S, left, sheet, run, undo, running, runBar }) {
  const V = { out: "apogee_m", filter: "", all: false };
  const H = { about: h("div", { id: "op-sens-about" }), look: h("div", { id: "op-sens-look" }) };
  left.append(card({ title: "Local sensitivity (OPT-05)", id: "op-sens-card", collapsible: false, body: [H.about] }), card({ title: "What to look at", id: "op-sens-look-card", collapsible: false, body: [H.look] }));
  const table = figureFrame("Inputs ranked by what a small step of each does"), beside = figureFrame("Beside the Monte Carlo (MC-04)");
  const R = { empty: h("div", { id: "op-sens-empty" }), state: h("div.op-state", { id: "op-sens-state", "aria-live": "polite" }), kpis: h("div.kpi-row", { id: "op-sens-kpis" }), basis: h("div", { id: "op-sens-basis" }) };
  sheet.append(R.empty, R.state, R.kpis, table.el, beside.el, R.basis);
  let bar = null;

  function live() {
    if (!running("sensitivity")) { render(); return; }
    if (!bar || !bar.isConnected) { bar = runBar("sensitivity"); put(R.state, bar); }
    bar.tick();
  }

  function renderTable() {
    const st = S.st, r = st.sensitivity.result;
    const all = rank(r.rows, V.out).map((q, i) => ({ ...q, rank: i + 1 })), f = V.filter.trim().toLowerCase();
    const hit = f ? all.filter((q) => `${partOf(q)} ${q.label} ${q.group}`.toLowerCase().includes(f)) : all;
    const rows = V.all || f ? hit : hit.slice(0, FIRST);
    put(table.body, rows.length ? rankTable("op-sens-table", st, rows, V.out, all.length ? Math.abs(all[0].effect[V.out]) : 0) : h("p.muted", { id: "op-sens-none" }, f ? `No input matches "${V.filter}".` : "No input has an effect on this number."),
      h("div.btn-row", !f && hit.length > FIRST ? h("button.btn.small", { type: "button", id: "op-sens-all", onclick: () => { V.all = !V.all; renderTable(); } }, V.all ? `Show the first ${FIRST}` : `Show all ${hit.length}`) : null,
        h("span.small.muted", { id: "op-sens-count" }, `${rows.length} of ${all.length} inputs that count; ${r.rows.filter((q) => q.effect[V.out] === 0).length} have no effect on ${labelFor(st, V.out).toLowerCase()}.`)));
  }

  function renderBeside() {
    const st = S.st, parts = (st.sensitivity.shares || {})[V.out] || {}, mc = st.monte_carlo, mk = MC[V.out];
    const block = mc && mk && mc.sensitivity.outputs ? mc.sensitivity.outputs[mk] : null;
    const ids = Object.keys(parts).sort((a, b) => parts[b] - parts[a]);
    const rows = ids.map((k) => { const q = st.sensitivity.result.rows.find((x) => x.id === `spread:${k}`) || { label: k }; const g = block ? block.rows.find((x) => x.input === k) : null;
      return h("tr", { dataset: { parameter: k } }, h("th", { scope: "row" }, q.label), h("td.right.mono", share(parts[k])), h("td.right.mono", g ? share(g.S) : "—"), h("td.right.mono", g ? share(g.ST) : "—")); });
    put(beside.body, rows.length ? h("div.table-scroll", h("table.lq-table", { id: "op-sens-mc", "aria-label": "Local and global sensitivity" }, h("thead", h("tr", h("th", { scope: "col" }, "Spread of the Monte Carlo"), h("th.right", { scope: "col" }, "Share, local"), h("th.right", { scope: "col" }, "Share, global (first order)"), h("th.right", { scope: "col" }, "With interactions (total)"))), h("tbody", rows))) : h("p.muted", "None of the Monte Carlo's spreads is switched on."),
      block ? null : h("p.small.muted", { id: "op-sens-mc-none" }, mk ? ["The global numbers come from the Monte Carlo's own sensitivity, which has not been run for this project. ", h("a", { href: "#/monte-carlo" }, "Open Monte Carlo"), "."] : "The Monte Carlo does not follow this number."),
      block && mc.status === "stale" ? banner("warning", "The Monte Carlo's numbers are stale: the project has changed since.") : null,
      h("p.small.muted", "The share of each spread in the scatter of this number. Local: from the derivatives, as if the flight answered in a straight line. Global: from thousands of flights. Where the two differ, the flight bends within the spread or the spreads act together."));
  }

  function render() {
    const st = S.st, v = st.sensitivity, r = v.result, on = running("sensitivity");
    for (const el of left.children) el.hidden = !v.ready;
    put(H.about, h("p", "What a small change of every number in the project does to the flight: the slope at the present design, exact and all inputs at once."),
      h("p.small.muted", "It tells what matters most and what to measure better. It says nothing about large changes: for those, change the input and fly it."), h("p.small.muted", { id: "op-sens-cost" }, "Takes 5 to 40 seconds."),
      h("div.btn-row", h("button.btn.primary", { type: "button", id: "op-sens-run", disabled: running(), onclick: () => run("sensitivity") }, icon("play"), r ? "Work out again" : "Work out the table")));
    const seg = segmented({ label: "Number of the flight", small: true, value: V.out, options: st.sensitivity_outputs.map((k) => [k, SHORT[k] || labelFor(st, k)]), onChange: (k) => { V.out = k; if (S.st.sensitivity.result) renderResult(); } });
    seg.id = "op-sens-output"; seg.classList.add("wrap");
    const find = h("input.text-field", { id: "op-sens-filter", type: "search", value: V.filter, placeholder: "Part or input", autocomplete: "off" });
    find.addEventListener("input", () => { V.filter = find.value; if (S.st.sensitivity.result) renderTable(); });
    if (!left.contains(document.activeElement) || document.activeElement.id !== "op-sens-filter") put(H.look, h("div.field", h("span.field-label", "Effect on"), seg), h("div.field", h("label.field-label", { for: "op-sens-filter" }, "Find an input"), find));
    put(R.empty, !v.ready ? emptyState({ iconName: "rocket", text: h("span", h("strong", `${v.why.message.charAt(0).toUpperCase()}${v.why.message.slice(1)}.`), v.why.fix ? ` To go on: ${v.why.fix}.` : ""), action: "Open the Rocket Designer", onAction: () => { location.hash = "#/designer"; } })
      : !r && !on ? emptyState({ iconName: "bar-chart-3", text: "See which numbers of this rocket matter most for its flight.", action: "Work out the table", onAction: () => run("sensitivity") }) : null);
    for (const el of [R.kpis, table.el, beside.el, R.basis]) el.hidden = !r || on;
    if (on) { live(); return; }
    bar = null;
    if (!r) { put(R.state); return; }
    sheet.closest(".results").classList.toggle("stale", v.status === "outdated");
    put(R.state, standing("sensitivity", st, { run: () => run("sensitivity"), undo }));
    renderResult();
  }
  function renderResult() {
    const st = S.st, r = st.sensitivity.result, stale = st.sensitivity.status === "outdated", top = rank(r.rows, V.out)[0], k = kindFor(st, V.out);
    const first = kpi({ label: "What counts most", value: top ? Math.abs(top.effect[V.out]) : null, kind: k, id: "opt-sens-top", credibility: st.credibility["opt.gradients"], stale, numOpts: { sig: 3 }, calcContext: { output: V.out } });
    if (top) first.append(h("div.kpi-extra.small", `${partOf(top)}: ${top.label}, ${top.step_words}`));
    put(R.kpis, kpi({ label: `${labelFor(st, V.out)} now`, value: r.outputs[V.out], kind: k, id: "opt-sens-now", stale, calcContext: { output: V.out } }), first, kpi({ label: "Inputs worked out", value: r.rows.length, kind: "ratio", id: "opt-sens-inputs", stale, numOpts: { sig: Math.max(1, String(r.rows.length).length) } }));
    renderTable();
    renderBeside();
    const left_ = r.left_out;
    put(R.basis, left_.length ? h("details.op-left", { id: "op-sens-left" }, h("summary", `${left_.length} of ${r.inputs} inputs are not in the table`), h("ul.small", left_.map((q) => h("li", `${partOf(q)}: ${q.label.toLowerCase()} (${q.why})`)))) : null, ...(r.notes || []).map((n) => h("p.small.muted.op-note", n)),
      h("p.small.muted", `Derivatives of the app's own 3-DOF flight, its drag and mass and the solid motor's burn, carried through every step of the calculation (${r.seconds.toFixed(1)} s for ${r.rows.length} inputs).`),
      h("div.btn-row", h("button.btn.small", { type: "button", id: "op-sens-csv", onclick: () => saveCsv("sensitivity") }, icon("download"), "Save the whole table (CSV)")));
  }
  return { render, live, view: V };
}

/** The Monte Carlo page's Sensitivity tab: the ten inputs that count most for `mcOutput`, or a button that works the table out. */
export function localBlock(host) {
  const back = Object.fromEntries(Object.entries(MC).map(([a, b]) => [b, a]));
  let st = null, busy = null, out = "apogee_m", seq = 0;
  const fig = figureFrame("Local sensitivity of this flight (OPT-05)", null, "mc-local");
  host.replaceChildren(fig.el);
  function draw() {
    const v = st.sensitivity, r = v.result, key = back[out] || (Object.values(MC).includes(out) ? out : "apogee_m");
    const go = h("button.btn", { type: "button", id: "mc-local-run", disabled: !!busy || !v.ready || !!st.job, title: v.ready ? null : v.why.message, onclick: work }, icon("play"), busy ? "Working…" : r ? "Work out again" : "Work out the local table");
    const words = h("p.small.muted", "What one small step of each input does, from exact derivatives. The Monte Carlo's indices say which spread causes the scatter; this table says which way and how much each input moves the flight.");
    if (!r) { put(fig.body, words, h("div.btn-row", go)); return; }
    const rows = rank(r.rows, key).slice(0, 10).map((q, i) => ({ ...q, rank: i + 1 }));
    put(fig.body, words, v.status === "outdated" ? banner("warning", "Outdated: the project has changed since this table was worked out.") : null, rankTable("mc-local-table", st, rows, key, rows.length ? Math.abs(rows[0].effect[key]) : 0),
      h("div.btn-row", h("a.btn.small", { href: "#/optimize", id: "mc-local-open", onclick: () => setTimeout(() => { const b = document.getElementById("optimize-tab-2"); if (b) b.click(); }, 300) }, `All ${r.rows.length} inputs`), v.status === "outdated" ? go : null));
  }
  async function work() {
    try {
      busy = await jobs.start("opt.run", { what: "sensitivity" }, "/v1/opt/run");
      draw();
      await busy.done;
      if (busy.state === "failed") toastError("The local table was not worked out", { info: busy.error || {} });
    } catch (e) { toastError("The local table was not worked out", e); }
    busy = null;
    await load();
  }
  async function load() {
    const k = ++seq;
    let v;
    try { v = await api.get("/v1/opt/state"); } catch (_) { return; }
    if (k === seq) { st = v; draw(); }
  }
  return { load, show(output) { out = output; if (st) draw(); } };
}
