// Propellants page, Sweeps tab (UX-PR3; PRP-03): O/F and chamber-pressure sweeps and the
// Isp(O/F, Pc) map. A sweep is a job (POST /v1/jobs thermo.sweep): progress arrives over the
// WebSocket, Cancel stops it, the page stays usable. Line plots are the shared uPlot component;
// the heat map is drawn by the vendored Plotly (ADR-008). Numbers are formatted by the sidecar.
import { h, icon, cssVar } from "../dom.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { kpi } from "../components/kpi.js";
import { emptyState, progress } from "../components/feedback.js";
import { banner, toastError } from "../components/toast.js";
import { plot } from "../components/plot.js";
import { dataTable } from "../components/table.js";
import { modal } from "../components/modal.js";
import { COLORMAPS } from "../components/colormap.js";
import * as jobs from "../jobs.js";
import { format, onUnits } from "../format.js";
import { project, STATE_TEXT } from "../project.js";
import { prefs, onPrefs, pageLayout, setPageLayout } from "../prefs.js";
import { setLastAction } from "../shell.js";
import { figureFrame, titleBlock, sourceRow } from "./propellants.js";

const PAGE = "propellants";
const PLOTLY_JS = new URL("../../vendor/plotly/plotly-cartesian.min.js", import.meta.url).href;
const KINDS = [["of", "O/F sweep"], ["pc", "Pc sweep"], ["map", "Isp map"]];
const OBJECTIVES = [["Isp_vac_s", "Isp vacuum"], ["Isp_sl_s", "Isp sea level"], ["cstar_m_s", "c*"]];
const OBJ = { Isp_vac_s: ["Isp vacuum", "isp"], Isp_sl_s: ["Isp sea level", "isp"], cstar_m_s: ["c*", "cstar"] };
const DEFAULTS = { kind: "of", of_min: 2.0, of_max: 3.0, n_of: 41, pc_min_Pa: 2.0e6, pc_max_Pa: 2.0e7, n_curves: 3, n_pc: 25, objective: "Isp_vac_s", forKey: "" };

let plotlyLoading = null;
function loadPlotly() {
  if (window.Plotly) return Promise.resolve(window.Plotly);
  if (!plotlyLoading) {
    plotlyLoading = new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = PLOTLY_JS;
      s.onload = () => resolve(window.Plotly);
      s.onerror = () => { plotlyLoading = null; reject(new Error("the heat-map library failed to load")); };
      document.head.append(s);
    });
  }
  return plotlyLoading;
}

const inUnit = async (values, kind) => {
  const rs = await Promise.all(values.map((v) => (v === null || v === undefined ? null : format({ value: v, kind }))));
  const first = rs.find((r) => r);
  return { values: rs.map((r) => (r ? r.value_in_unit : null)), texts: rs.map((r) => (r ? r.text : "—")), unit: first ? (first.unit_text || first.unit || "") : "" };
};

export function sweepsTab({ sheet, getInputs, getLib, onChange }) {
  const cfg = { ...DEFAULTS, ...(pageLayout(PAGE).sweep || {}) };
  const S = { job: null, result: null, error: null, spec: null, plots: [], heat: null, seq: 0, visible: false };
  const save = () => setPageLayout(PAGE, { sweep: cfg });

  function rangeFor(inp) {
    const lib = getLib();
    const key = JSON.stringify(inp.propellants);
    if (cfg.forKey === key) return;
    cfg.forKey = key;
    const nm = (c) => JSON.stringify((c || []).map((x) => x.name));
    const rec = [...lib.hybrid_pairs, ...lib.solids, ...lib.custom.propellants].find((r) => nm(r.fuel) === nm(inp.propellants.fuel) && nm(r.oxidizer) === nm(inp.propellants.oxidizer));
    const liq = (role, comps) => (lib.liquids.find((l) => l.role === role && nm(l.components) === nm(comps)) || {}).id;
    const d = lib.liquid_defaults.pairs[`${liq("oxidizer", inp.propellants.oxidizer)}|${liq("fuel", inp.propellants.fuel)}`];
    const rng = (rec && rec.of_range) || (d && d.of_range) || (inp.of > 0 ? [+(0.6 * inp.of).toPrecision(3), +(1.5 * inp.of).toPrecision(3)] : [0, 1]);
    [cfg.of_min, cfg.of_max] = rng;
    const small = rec && rec.pc_default_Pa && rec.pc_default_Pa < 7e6;
    cfg.pc_min_Pa = small ? 1.0e6 : 2.0e6;
    cfg.pc_max_Pa = small ? 1.0e7 : 2.0e7;
    save();
  }

  // ------------------------------------------------------------------ input card
  function inputCard() {
    const inp = getInputs();
    rangeFor(inp);
    const hasOx = inp.propellants.oxidizer.length > 0;
    if (!hasOx && cfg.kind !== "pc") cfg.kind = "pc";
    const f = (label, key, quantity, extra = {}) => numberInput({ label, quantity, value: cfg[key], inline: true, id: `in-sweep-${key}`, ...extra,
      tip: { definition: extra.tip || label, source: "sweep setting (kept with this page's layout)" },
      onCommit: (v) => { cfg[key] = extra.int ? Math.round(v) : v; save(); } });
    const steps = (label, key, lo, hi) => f(label, key, "ratio", { min: lo, max: hi, int: true, units: ["1"], sig: 3, step: 1 });
    const kindSeg = segmented({ label: "Sweep type", options: hasOx ? KINDS : KINDS.filter(([k]) => k === "pc"), value: cfg.kind, small: true,
      onChange: (v) => { cfg.kind = v; save(); rebuild(); } });
    const objSeg = segmented({ label: "Optimise", options: OBJECTIVES, value: cfg.objective, small: true, onChange: (v) => { cfg.objective = v; save(); } });
    const body = h("div.card-fields");
    function rebuild() {
      const rows = [h("div.field", h("span.field-label", "Sweep"), kindSeg)];
      if (cfg.kind !== "pc") rows.push(f("O/F from", "of_min", "ratio", { min: 0, max: 100, kind: "of" }), f("O/F to", "of_max", "ratio", { min: 0, max: 100, kind: "of" }),
        steps("O/F steps", "n_of", 3, 201));
      rows.push(f("Pressure from", "pc_min_Pa", "pressure", { min: 1e4, max: 1e8 }), f("Pressure to", "pc_max_Pa", "pressure", { min: 1e4, max: 1e8 }));
      rows.push(cfg.kind === "of" ? steps("Pressure curves", "n_curves", 1, 6) : steps("Pressure steps", "n_pc", 3, 101));
      if (cfg.kind !== "pc") rows.push(h("div.field", h("span.field-label", "Optimum of"), objSeg));
      rows.push(h("p.small.muted", cfg.kind === "pc" ? "At the mixture ratio of the operating point." : "The exit condition and flow model are those of the operating point. Run with the Run sweep button or Ctrl+Enter."));
      body.replaceChildren(...rows);
    }
    rebuild();
    return card({ title: "Sweep", id: "card-prop-sweep", body, getValues: () => cfg, onReset: () => { Object.assign(cfg, DEFAULTS); save(); rangeFor(getInputs()); rebuild(); } });
  }

  function buildSpec() {
    const inp = getInputs();
    rangeFor(inp);
    const spec = { kind: cfg.kind, propellants: inp.propellants, model: inp.model, ambient_p_Pa: inp.ambient_p_Pa, options: inp.options || {},
      objective: cfg.objective };
    if (inp.eps !== null && inp.eps !== undefined) spec.eps = inp.eps; else spec.pe_Pa = inp.pe_Pa;
    const n = Math.max(1, Math.round(cfg.n_curves));
    if (cfg.kind === "of") {
      spec.of = { min: cfg.of_min, max: cfg.of_max, n: Math.round(cfg.n_of) };
      spec.pc_Pa = n === 1 ? { values: [inp.pc_Pa] } : { min: cfg.pc_min_Pa, max: cfg.pc_max_Pa, n, spacing: "log" };
      if (n > 1) {
        // log-spaced curves; the one nearest the operating point is drawn at the operating pressure itself
        const vals = Array.from({ length: n }, (_, i) => cfg.pc_min_Pa * (cfg.pc_max_Pa / cfg.pc_min_Pa) ** (i / (n - 1)));
        if (inp.pc_Pa > cfg.pc_min_Pa && inp.pc_Pa < cfg.pc_max_Pa) {
          let k = 0;
          vals.forEach((v, i) => { if (Math.abs(Math.log(v / inp.pc_Pa)) < Math.abs(Math.log(vals[k] / inp.pc_Pa))) k = i; });
          if (k > 0 && k < n - 1) vals[k] = inp.pc_Pa;
        }
        spec.pc_Pa = { values: vals };
      }
    } else if (cfg.kind === "pc") {
      spec.of = inp.of;
      spec.pc_Pa = { min: cfg.pc_min_Pa, max: cfg.pc_max_Pa, n: Math.round(cfg.n_pc), spacing: "log" };
    } else {
      spec.of = { min: cfg.of_min, max: cfg.of_max, n: Math.round(cfg.n_of) };
      spec.pc_Pa = { min: cfg.pc_min_Pa, max: cfg.pc_max_Pa, n: Math.round(cfg.n_pc), spacing: "log" };
    }
    return spec;
  }

  // ------------------------------------------------------------------ results sheet
  const kOpt = kpi({ label: "Optimum O/F", value: null, kind: "of", id: "sweep-kpi-opt" });
  const kBest = kpi({ label: "Best Isp vacuum", value: null, kind: "isp", id: "sweep-kpi-best" });
  const kPts = kpi({ label: "At chamber pressure", value: null, kind: "pressure", id: "sweep-kpi-pc" });
  const kTime = kpi({ label: "Sweep time", value: null, kind: "time", id: "sweep-kpi-time" });
  const kpiRow = h("div.kpi-row.sheet-kpis", kOpt, kBest, kPts, kTime);
  const bannerHost = h("div.sheet-banner");
  const srcHost = h("div.source-host");
  const prog = progress({ label: "Sweep", onCancel: () => S.job && S.job.cancel() });
  const progHost = h("div.sweep-progress", { hidden: true }, prog);
  const tableBtn = h("button.btn.small", { type: "button", id: "sweep-map-table", hidden: true }, icon("table"), "View as table");
  const fig1 = figureFrame("Performance against mixture ratio", tableBtn);
  const fig2 = figureFrame("Chamber temperature");
  const title = h("table.title-block", { "aria-label": "Title block" });
  sheet.append(bannerHost, kpiRow, srcHost, progHost, fig1.el, fig2.el, title);
  tableBtn.addEventListener("click", () => {
    const r = S.result;
    if (!r) return;
    const rows = [];
    r.pc_Pa.forEach((pc, j) => r.of.forEach((of, i) => rows.push({ of, pc_MPa: pc / 1e6, isp: r.data[r.objective][j][i] })));
    modal({ title: "Isp map as a table", wide: true, body: dataTable({ label: "Isp map values", height: 420, filename: "isp_map.csv",
      columns: [{ key: "of", label: "O/F", numeric: true, sig: 4 }, { key: "pc_MPa", label: "Chamber pressure", unit: "MPa", numeric: true, sig: 4 },
        { key: "isp", label: OBJ[r.objective][0], unit: r.objective === "cstar_m_s" ? "m/s" : "s", numeric: true, sig: 5 }], rows }), actions: [{ label: "Close", primary: true }] });
  });

  function clearPlots() {
    for (const pl of S.plots) { try { pl.destroy(); } catch (_) { /* gone */ } }
    S.plots = [];
    if (S.heat && window.Plotly) { try { window.Plotly.purge(S.heat); } catch (_) { /* gone */ } }
    S.heat = null;
  }

  function renderTitle() {
    const st = project.status;
    const r = S.result;
    title.replaceChildren(titleBlock([["Project", (st && st.name) || "Untitled"], ["Module", "Propellants: sweeps"],
      ["State", S.job && !S.job.finished ? "sweeping" : r ? "sweep done" : STATE_TEXT.unsolved], ["Units", prefs.unit_system],
      ["Points", r ? `${r.points}${r.failed.length ? `, ${r.failed.length} failed` : ""}` : "—"],
      ["Run", r && r.run ? `${r.run.workers} ${r.run.workers === 1 ? "process" : "processes"}, ${r.run.where}` : "—"]]));
  }

  async function render() {
    const seq = ++S.seq;
    const r = S.result;
    renderTitle();
    bannerHost.replaceChildren();
    if (S.error) bannerHost.append(banner("error", `${S.error.message || "The sweep failed"}${S.error.fix ? `. Fix: ${S.error.fix}` : ""}`));
    tableBtn.hidden = !(r && r.kind === "map");
    if (!r) {
      clearPlots();
      [kOpt, kBest, kPts, kTime].forEach((k) => k.update({ value: null }));
      srcHost.replaceChildren();
      fig1.body.replaceChildren(emptyState({ iconName: "trending-up", text: "Sweep curves appear here. Set the range on the left and press Run sweep." }));
      fig2.body.replaceChildren(emptyState({ iconName: "gauge", text: "Chamber temperature along the sweep appears here." }));
      return;
    }
    const [objLabel, objKind] = OBJ[r.objective];
    const inp = getInputs();
    // reference curve: the pressure nearest the operating point
    let jr = 0;
    r.pc_Pa.forEach((pc, j) => { if (Math.abs(Math.log(pc / inp.pc_Pa)) < Math.abs(Math.log(r.pc_Pa[jr] / inp.pc_Pa))) jr = j; });
    const opt = r.optimum[jr] || null;
    const calcContext = { of: opt ? opt.of : null, best: opt ? opt.value : null, pc_Pa: r.pc_Pa[jr], points: r.points };   // T17 Show calculation
    kOpt.update({ value: opt ? opt.of : null, calcContext });
    kBest.update({ value: opt ? opt.value : null, calcContext });
    kBest.querySelector(".kpi-label").textContent = r.kind === "pc" ? "Best in sweep" : `Best ${objLabel}`;
    kPts.update({ value: r.kind === "pc" ? null : r.pc_Pa[jr], calcContext });
    kTime.update({ value: r.run ? r.run.seconds : null, calcContext });
    srcHost.replaceChildren(...r.sources.map((s) => sourceRow({ kind: s.kind, label: `${s.points} points: ${s.label}`, badge: s.badge })));
    if (r.estimate) bannerHost.append(banner("info", "Estimate: these points come from embedded tables or a screening correlation, not from the equilibrium solver."));
    if (r.failed.length) bannerHost.append(banner("warning", `${r.failed.length} of ${r.points} points have no value (${r.failed[0].code}: ${r.failed[0].message}). They are left blank, never guessed.`));
    if (opt && opt.at_edge) bannerHost.append(banner("warning", "The best value is at the edge of the swept range: widen the O/F range to find the optimum."));
    const pcU = await inUnit(r.pc_Pa, "pressure");
    const conv = async (rows, kind) => { const out = []; let unit = ""; for (const row of rows) { const u = await inUnit(row, kind); out.push(u.values); unit = u.unit || unit; } return { rows: out, unit }; };
    const Y = await conv(r.data[r.objective], objKind);
    const T = await conv(r.data.Tc_K, "temperature");
    if (seq !== S.seq) return;
    clearPlots();
    const curve = (j) => `pc ${pcU.texts[j]}`;
    const order = [jr, ...r.pc_Pa.map((_, j) => j).filter((j) => j !== jr)];     // reference curve first: accent, solid
    if (r.kind === "of") {
      fig1.cap.firstChild.textContent = `${objLabel} against mixture ratio`;
      const optText = opt ? await format({ value: opt.of, kind: "of" }) : null;
      const p1 = plot({ id: "sweep-plot-isp", title: `${objLabel} vs O/F`, x: { label: "O/F", unit: "", values: r.of }, y: { label: objLabel, unit: Y.unit },
        series: order.map((j) => ({ label: curve(j), values: Y.rows[j], role: j === jr ? "current" : undefined })),
        events: opt ? [{ x: opt.of, label: `optimum O/F ${optText.text} (${curve(jr)})` }] : [], syncKey: "prop-sweep", height: 300, filename: "sweep_of.csv" });
      const p2 = plot({ id: "sweep-plot-tc", title: "Chamber temperature vs O/F", x: { label: "O/F", unit: "", values: r.of }, y: { label: "Chamber temperature", unit: T.unit },
        series: order.map((j) => ({ label: curve(j), values: T.rows[j], role: j === jr ? "current" : undefined })), syncKey: "prop-sweep", height: 240, filename: "sweep_of_tc.csv" });
      S.plots = [p1, p2];
      fig1.body.replaceChildren(p1.el || p1);
      fig2.body.replaceChildren(p2.el || p2);
    } else if (r.kind === "pc") {
      fig1.cap.firstChild.textContent = `${objLabel} against chamber pressure`;
      const col = (rows) => rows.map((row) => row[0]);
      const p1 = plot({ id: "sweep-plot-isp", title: `${objLabel} vs chamber pressure`, x: { label: "Chamber pressure", unit: pcU.unit, values: pcU.values }, y: { label: objLabel, unit: Y.unit },
        series: [{ label: `O/F ${r.of[0]}`, values: col(Y.rows), role: "current" }], syncKey: "prop-sweep", height: 300, filename: "sweep_pc.csv" });
      const p2 = plot({ id: "sweep-plot-tc", title: "Chamber temperature vs chamber pressure", x: { label: "Chamber pressure", unit: pcU.unit, values: pcU.values }, y: { label: "Chamber temperature", unit: T.unit },
        series: [{ label: `O/F ${r.of[0]}`, values: col(T.rows), role: "current" }], syncKey: "prop-sweep", height: 240, filename: "sweep_pc_tc.csv" });
      S.plots = [p1, p2];
      fig1.body.replaceChildren(p1.el || p1);
      fig2.body.replaceChildren(p2.el || p2);
    } else {
      fig1.cap.firstChild.textContent = `${objLabel} map: mixture ratio and chamber pressure`;
      const host = h("div.heatmap-host", { id: "sweep-heatmap", role: "img", tabindex: "0",
        "aria-label": `${objLabel} heat map over O/F and chamber pressure with the optimum O/F line. Use View as table for the values.` });
      fig1.body.replaceChildren(host);
      const optOf = r.optimum.map((o) => (o ? o.of : null));
      const p2 = plot({ id: "sweep-plot-opt", title: "Optimum O/F vs chamber pressure", x: { label: "Chamber pressure", unit: pcU.unit, values: pcU.values }, y: { label: "Optimum O/F", unit: "" },
        series: [{ label: `optimum O/F (${objLabel})`, values: optOf, role: "current" }], height: 240, filename: "sweep_optimum.csv" });
      S.plots = [p2];
      fig2.cap.firstChild.textContent = "Optimum mixture ratio";
      fig2.body.replaceChildren(p2.el || p2);
      const texts = [];
      for (const row of r.data[r.objective]) texts.push((await inUnit(row, objKind)).texts.map((t) => `${t} ${Y.unit}`));
      if (seq !== S.seq) return;
      try {
        const Plotly = await loadPlotly();
        if (seq !== S.seq) return;
        const stops = COLORMAPS.viridis.stops;
        const text = cssVar("--text"), grid = cssVar("--plot-grid");
        const font = { family: cssVar("--font-ui") || "Inter, sans-serif", size: 12, color: text };
        await Plotly.newPlot(host, [
          { type: "heatmap", x: r.of, y: pcU.values, z: Y.rows, text: texts, hovertemplate: `O/F %{x}<br>pc %{y} ${pcU.unit}<br>%{text}<extra></extra>`,
            colorscale: stops.map((c, i) => [i / (stops.length - 1), c]), colorbar: { title: { text: `${objLabel}, ${Y.unit}`, side: "right" }, thickness: 14, outlinewidth: 0, tickfont: font } },
          { type: "scatter", mode: "lines+markers", x: optOf, y: pcU.values, name: "optimum O/F", line: { color: text, width: 2, dash: "dot" }, marker: { color: text, size: 5 },
            hovertemplate: `optimum O/F %{x}<br>pc %{y} ${pcU.unit}<extra></extra>` },
        ], { paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)", font, showlegend: false, margin: { l: 64, r: 16, t: 12, b: 48 },
          xaxis: { title: { text: "O/F" }, gridcolor: grid, linecolor: grid, zeroline: false },
          yaxis: { title: { text: `Chamber pressure, ${pcU.unit}` }, type: "log", gridcolor: grid, linecolor: grid, zeroline: false } },
        { displayModeBar: false, responsive: true, staticPlot: false });
        S.heat = host;
        host.dataset.ready = "1";
      } catch (e) {
        host.replaceChildren(banner("error", `The heat map could not be drawn: ${e.message}. The values are in View as table.`));
      }
    }
  }

  async function start() {
    let spec;
    try { spec = buildSpec(); } catch (e) { toastError("The sweep could not be set up", e); throw e; }
    S.error = null;
    const job = await jobs.start("thermo.sweep", { spec });
    S.job = job;
    S.spec = spec;
    progHost.hidden = false;
    prog.update({ fraction: 0, message: "queued", state: "queued" });
    renderTitle();
    job.onUpdate((j, ev) => {
      prog.update({ fraction: j.fraction, etaS: j.eta, message: j.message, state: j.finished ? j.state : "running" });
      if (ev && ev.type === "failed") S.error = j.error || { message: "The sweep failed" };
    });
    job.done.then(async (j) => {
      if (S.job !== j) return;
      progHost.hidden = true;
      if (j.state === "done" && j.result) { S.result = j.result; S.error = null; setLastAction(`Sweep done: ${j.result.points} points`); }
      if (j.state === "cancelled") setLastAction("Sweep cancelled");
      if (S.visible) await render(); else S.dirty = true;
      if (onChange) onChange();
    });
    return job;
  }

  onUnits(() => { if (S.result && S.visible) render(); });
  onPrefs((pp, changed) => { if (changed.includes("theme") && S.result && S.visible) render(); });
  render();
  return { inputCard, start, buildSpec, render, state: S, cfg,
    onShow: () => { S.visible = true; if (S.dirty || S.result) { S.dirty = false; render(); } },
    onHide: () => { S.visible = false; } };
}
