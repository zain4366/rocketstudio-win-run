// Explorer & Provenance (UI_SPEC 5.17). T31: the Runs table (UX-EX1, explorer_runs.js) and the Correlogram (UX-EX2, explorer_matrix.js), which share one filter and one inspector.
// T17: the Design diff tab (UX-DF1, EXP-04): pick two versions (the current project, an
// undo checkpoint, or a saved file) -> the table of changed inputs (old, new, change), the delta of every key result with better /
// worse arrows and colours, overlaid plots (baseline grey dashed, current accent solid) and overlaid rocket side views; export the
// diff as a PDF report.
// Every number comes from the two projects' stored results (rocketstudio.diff: new - old is its only arithmetic) and is shown
// through the shared formatter.
import { h, icon, debounce, cssVar, SVG_NS } from "../dom.js";
import { pageFrame, setLastAction } from "../shell.js";
import { card } from "../components/card.js";
import { emptyState } from "../components/feedback.js";
import { plot } from "../components/plot.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { onProject } from "../project.js";
import { num, fmt } from "../format.js";
import { prefs } from "../prefs.js";
import { filterCard, runInspector, runsTab } from "./explorer_runs.js";
import { matrixTab } from "./explorer_matrix.js";

const note = (kind, text, id) => { const b = banner(kind, text); if (id) b.id = id; return b; };
const put = (el, ...xs) => el.replaceChildren(...xs.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const kpaOpts = (k) => (k.opts === "kpa" && prefs.unit_system === "SI" ? { overrides: { pressure: "kPa" } } : {});   // as the Flight page (ADR-015)
const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };

function sideView(outlines, id) {
  // the two rockets' side outlines on one scale (baseline grey dashed, current accent); metres from the nose tip, mirrored about the axis
  const L = Math.max((outlines.old || {}).length_m || 0, (outlines.new || {}).length_m || 0) || 1;
  const R = Math.max((outlines.old || {}).max_radius_m || 0, (outlines.new || {}).max_radius_m || 0, 0.01);
  const W = 820, Hh = 150, pad = 10, k = (W - 2 * pad) / L;
  const sy = (y) => Hh / 2 - y * k;
  const ns = SVG_NS;
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${Hh}`);
  svg.setAttribute("id", id);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Side views overlaid: baseline dashed, current solid");
  for (const [side, col, dash] of [["old", cssVar("--text-muted") || "#888", "5 4"], ["new", cssVar("--accent") || "#36f", ""]]) {
    const o = outlines[side];
    if (!o) continue;
    for (const part of o.parts || []) {
      for (const s of part.shapes || []) {
        for (const [dx, dy] of s.inst || [[0, 0]]) {
          const pl = document.createElementNS(ns, "polyline");
          pl.setAttribute("points", s.poly.map(([x, y]) => `${pad + (x + dx) * k},${sy(y + dy)}`).join(" "));
          pl.setAttribute("fill", "none");
          pl.setAttribute("stroke", col);
          pl.setAttribute("stroke-width", side === "new" ? "1.5" : "1.2");
          if (dash) pl.setAttribute("stroke-dasharray", dash);
          svg.append(pl);
        }
      }
      for (const f of part.fins || []) {
        const pl = document.createElementNS(ns, "polyline");
        pl.setAttribute("points", (f.outline || []).map(([x, y]) => `${pad + (f.x0 + x) * k},${sy(f.r + y)}`).join(" "));
        pl.setAttribute("fill", "none");
        pl.setAttribute("stroke", col);
        pl.setAttribute("stroke-width", "1.2");
        if (dash) pl.setAttribute("stroke-dasharray", dash);
        svg.append(pl);
      }
    }
  }
  svg.style.width = "100%";
  svg.style.maxHeight = `${Math.max(120, Math.min(260, 2 * R * k + 40))}px`;
  return svg;
}

export function explorerPage(id, p) {
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 0 })]));
  const inputsHost = h("div.inputs-stack"), diffSide = h("div.inputs-stack", { hidden: true }), runSide = h("div.inputs-stack"), matrixSide = h("div.inputs-stack", { hidden: true });
  const S = { a: "undo:1", aText: null, aName: "", b: "current", bText: null, bName: "", d: null, plots: [], tab: "Runs" };
  const go = (page) => { location.hash = `#/${page}`; };
  // the Runs and Correlogram tabs: one filter, one inspector; what the hidden tab shows is read again when it is opened
  const stale = { Runs: true, Correlogram: true };
  const filter = filterCard(() => { stale.Runs = stale.Correlogram = true; fresh(); });
  const fill = filter.fill;
  filter.fill = (t) => { filter.modules = t.modules; fill(t); };
  const inspector = runInspector((what) => { if (what === "runs" || what === "tags") { stale.Runs = stale.Correlogram = true; if (what === "tags" && S.tab === "Correlogram") stale.Correlogram = !!filter.F.tag; fresh(true); } });
  const runs = runsTab({ sheet: sheets.Runs, side: runSide, filter, inspector, go });
  const matrix = matrixTab({ sheet: sheets.Correlogram, side: matrixSide, filter, inspector, go, tagRuns: (ids) => runs.tagMany(ids) });
  async function fresh(keep = false) {
    if (S.tab === "Runs" && stale.Runs) { stale.Runs = false; await runs.load({ keep }); }
    if (S.tab === "Correlogram" && stale.Correlogram) { stale.Correlogram = false; if (!filter.modules) await runs.load(); await matrix.load(); }
  }
  inputsHost.append(filter.el, runSide, matrixSide, diffSide);
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const pickHost = h("div", { id: "df-pick" });
  diffSide.append(card({ title: "Compare (UX-DF1)", collapsible: false, body: [pickHost] }),
    card({ title: "Report", collapsible: false, body: [h("div.btn-row", h("button.btn", { type: "button", id: "df-export", onclick: () => exportDiff() }, icon("download"), "Export the diff as PDF")),
      h("p.small.muted", { id: "df-export-note", "aria-live": "polite" })] }));
  const D = sheets["Design diff"];
  const headHost = h("div", { id: "df-head" });
  const kpiHost = h("div", { id: "df-kpis" });
  const inHost = h("div", { id: "df-inputs" });
  const plotHost = h("div.df-plots", { id: "df-plots" });
  const viewHost = h("div", { id: "df-views" });
  D.append(headHost, h("h3.df-h", "Key results"), kpiHost, h("h3.df-h", "Changed inputs"), inHost, h("h3.df-h", "Overlaid plots"), plotHost, h("h3.df-h", "Side views"), viewHost);

  function side(key, label) {
    const cur = S[key];
    const sel = h("select.unit-select", { id: `df-${key}`, "aria-label": label });
    const n = S.undo || 0;
    sel.append(h("option", { value: "current", selected: cur === "current" || null }, "The current project"));
    for (let i = 1; i <= Math.min(n, 20); i++) sel.append(h("option", { value: `undo:${i}`, selected: cur === `undo:${i}` || null }, `Undo checkpoint ${i} (inputs only)`));
    if (S[`${key}Text`]) sel.append(h("option", { value: "file", selected: cur === "file" || null }, `File: ${S[`${key}Name`]}`));
    sel.addEventListener("change", () => { S[key] = sel.value; run(); });
    const file = h("input", { type: "file", id: `df-${key}-file`, accept: ".rocketstudio,.json", "aria-label": `${label}: a saved project file` });
    file.addEventListener("change", async () => { const f = file.files[0]; if (!f) return; S[`${key}Text`] = await f.text(); S[`${key}Name`] = f.name; S[key] = "file"; renderPick(); run(); });
    return h("div.field", h("label.field-label", { for: `df-${key}` }, label), sel, h("div.small.muted", "or a saved file: "), file);
  }
  function renderPick() { put(pickHost, side("a", "Baseline (old)"), side("b", "Current (new)"), h("p.small.muted", "Saved files keep their results; an undo checkpoint keeps the inputs only.")); }
  function src(key) {
    const v = S[key];
    if (v === "current") return { current: true };
    if (v === "file") return { text: S[`${key}Text`], name: S[`${key}Name`] };
    return { undo: +(v.split(":")[1] || 1) };
  }

  async function run() {
    let d;
    // a side on an undo checkpoint the project does not have yet (a new or just-opened project): nothing to compare, no request
    const missing = ["a", "b"].find((k) => String(S[k]).startsWith("undo:") && +(String(S[k]).split(":")[1] || 1) > (S.undo || 0));
    if (missing) {
      S.d = null;
      for (const host of [kpiHost, inHost, plotHost, viewHost]) host.replaceChildren();
      put(headHost, note("info", "No undo checkpoint yet. Change the design, or pick a saved file as the baseline.", "df-note-no-checkpoint"));
      return;
    }
    try { d = await api.post("/v1/diff", { a: src("a"), b: src("b") }); } catch (e) {
      // no comparison is shown under an error: the tables of an earlier pair would read as this pair's
      S.d = null;
      for (const host of [kpiHost, inHost, plotHost, viewHost]) host.replaceChildren();
      put(headHost, banner("error", errText(e)));
      return;
    }
    S.d = d;
    S.undo = d.undo_checkpoints;
    render();
  }

  function deltaCell(k) {
    if (k.delta === null || k.delta === undefined) return h("td", "—");
    const opts = kpaOpts(k);
    const tone = k.verdict === "better" ? "better" : k.verdict === "worse" ? "worse" : "neutral";
    const arrow = k.delta > 0 ? "arrow-up" : k.delta < 0 ? "arrow-down" : "minus";
    const t = h("span.mono");
    fmt(Math.abs(k.delta), k.kind, opts).then((r) => { t.textContent = `${k.delta > 0 ? "+" : k.delta < 0 ? "−" : ""}${r.text}`; }).catch(() => {});
    return h("td", h(`span.delta.${tone}`, { "aria-label": `${k.verdict || "change"}` }, icon(arrow), t), k.verdict ? h("span.small.muted", ` ${k.verdict}`) : null);
  }

  function render() {
    const d = S.d;
    for (const pl of S.plots) if (pl && pl.destroy) pl.destroy();
    S.plots = [];
    put(headHost, h("p.small", { id: "df-labels" }, `Baseline: ${d.label_old} · Current: ${d.label_new} · ${d.changed.length} changed input${d.changed.length === 1 ? "" : "s"}, ${d.kpis.length} key results.`));
    put(kpiHost, d.kpis.length ? h("table.data-table.df-table", { id: "df-kpi-table", "aria-label": "Key results, old and new" },
      h("thead", h("tr", h("th", "Result"), h("th.right", "Old"), h("th.right", "New"), h("th", "Change"))),
      h("tbody", d.kpis.map((k) => { const o = kpaOpts(k);
        return h("tr", { dataset: { kpi: k.id } }, h("td", k.label), h("td.right", { id: `df-kpi-old-${k.id}` }, num(k.old, k.kind, o)),
          h("td.right", { id: `df-kpi-new-${k.id}` }, num(k.new, k.kind, o)), deltaCell(k)); })))
      : emptyState({ iconName: "table", text: "Neither version holds solved results to compare. Solve, save, change and solve again; or pick saved files." }));
    const val = (v, kind) => (v === "<absent>" ? h("span.muted", "absent") : typeof v === "number" ? (kind ? num(v, kind) : h("span.mono", String(v))) : typeof v === "boolean" ? (v ? "yes" : "no") : h("span", v === null ? "none" : String(v)));
    put(inHost, d.changed.length ? h("div.df-scroll", h("table.data-table.df-table", { id: "df-input-table", "aria-label": "Changed inputs" },
      h("thead", h("tr", h("th", "Input"), h("th.right", "Old"), h("th.right", "New"), h("th.right", "Change"))),
      h("tbody", d.changed.map((c) => h("tr", { dataset: { path: c.path } }, h("td", { title: c.path }, c.label || c.path), h("td.right", val(c.old, c.kind)), h("td.right", val(c.new, c.kind)),
        h("td.right", c.delta === undefined ? "—" : c.kind ? num(c.delta, c.kind) : h("span.mono", String(c.delta))))))))
      : h("p.muted", "No input differs."));
    put(plotHost, );
    for (const ov of d.overlays) {
      const host = h("div.df-plot", { id: `df-plot-${ov.id.replace(/\W/g, "-")}` });
      plotHost.append(h("figure.sheet-figure", h("figcaption.figure-cap", ov.title), host));
      const series = [];
      if (ov.baseline) series.push({ label: `Baseline: ${ov.baseline.name}`, values: ov.baseline.values, role: "baseline" });
      if (ov.current) series.push({ label: `Current: ${ov.current.name}`, values: ov.current.values, role: "current" });
      try {
        const pl = plot({ id: `df-pl-${ov.id.replace(/\W/g, "-")}`, title: ov.title, x: { label: "Time", unit: "s", values: ov.t }, y: { label: ov.ylabel, unit: ov.ykind === "thrust" ? "N" : "m" },
          series, height: 240, filename: `diff_${ov.id.replace(/\W/g, "_")}.csv` });
        host.append(pl.el || pl);
        S.plots.push(pl.handle || pl);
      } catch (e) { host.append(h("p.muted", "The plot could not be drawn.")); }
    }
    if (!d.overlays.length) plotHost.append(h("p.muted", "No curve is stored in both versions."));
    put(viewHost, (d.outlines.old || d.outlines.new) ? sideView(d.outlines, "df-side") : h("p.muted", "No rocket in either version."),
      h("p.small.muted", "Baseline grey dashed, current solid."));
  }

  async function exportDiff() {
    try {
      const r = await api.post("/v1/reports/export", { kind: "design_diff", diff: { a: src("a"), b: src("b") } });
      document.getElementById("df-export-note").textContent = `Saved ${r.name} in the export folder.`;
      setLastAction(`Design diff exported: ${r.name}`);
      toast("success", "Design diff exported", { message: r.path });
      return r;
    } catch (e) { toastError("Not exported", e); return null; }
  }

  function show(t) {
    S.tab = t;
    for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t;
    const diff = t === "Design diff";
    diffSide.hidden = !diff; filter.el.hidden = diff; runSide.hidden = t !== "Runs"; matrixSide.hidden = t !== "Correlogram";
    if (diff) run(); else { fresh(true); if (t === "Correlogram") matrix.draw(); }
  }
  api.get("/v1/project/status").then((st) => { S.undo = st.undo || 0; renderPick(); if (S.tab === "Design diff") run(); }).catch(() => { renderPick(); });
  const reloadSoon = debounce(() => { if (!frame.el.hidden && S.tab === "Design diff" && (S.a === "current" || S.b === "current")) run(); }, 300);
  const runsSoon = debounce(() => { if (!frame.el.hidden) fresh(true); }, 400);
  let revision = null;
  onProject((st) => {
    if (st && st.undo !== undefined && st.undo !== S.undo) { S.undo = st.undo; if (!frame.el.hidden) renderPick(); }
    const now = JSON.stringify([st.modules, st.undo]);                                         // a solve elsewhere has added runs
    if (now !== revision) { revision = now; stale.Runs = stale.Correlogram = true; if (!frame.el.hidden) runsSoon(); }
    reloadSoon();
  });
  const onDiff = (then) => { if (S.tab !== "Design diff") frame.setTab(p.tabs.indexOf("Design diff")); return then(); };
  const pg = { el: frame.el, frame, tab: "Runs", state: S, run, exportDiff, runs, matrix, filter, inspector, setSides: (a, b) => onDiff(() => { S.a = a; S.b = b; renderPick(); return run(); }),
    setFile: (key, text, name) => onDiff(() => { S[`${key}Text`] = text; S[`${key}Name`] = name; S[key] = "file"; renderPick(); return run(); }),
    onVisible: (on) => { if (!on) return; if (S.tab === "Design diff") run(); else { stale.Runs = stale.Correlogram = true; fresh(true); } } };
  window.__explorer = pg;
  return pg;
}
