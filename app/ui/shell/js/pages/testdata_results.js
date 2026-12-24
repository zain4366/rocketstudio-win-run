// Test Data, Results tab (UX-TD2; TST-02, TST-03, TST-06): raw against filtered (the burn channel) with burn start and end
// handles you drag with the pointer or move with the arrow keys (Shift: ten samples); while dragging, POST /v1/testdata/preview
// reduces without storing, and on release the handles are written to the record (one undo step for the whole drag). Reduced
// KPIs (total impulse, burn time, class, Isp, c*, Cf, Cd, O/F) each with Show calculation, credibility and its residual; the
// residuals of the record against itself; the cold-flow Cd with its 95 % interval.
import { h, icon } from "../dom.js";
import { kpi } from "../components/kpi.js";
import { plot } from "../components/plot.js";
import { emptyState } from "../components/feedback.js";
import { openCredibility } from "../components/credibility.js";
import { verifyBadge } from "../components/badge.js";
import { banner, toastError } from "../components/toast.js";
import { dataTable } from "../components/table.js";
import { api } from "../api.js";
import { format, onUnits } from "../format.js";
import { refresh } from "../project.js";
import { setLastAction } from "../shell.js";
import { svgEl } from "./drawing.js";
import { clone, figureFrame, factList, seriesInUnit, errText } from "./sheet.js";

const KIND = { thrust: "thrust", pc: "pressure", p_tank: "pressure", p_injector: "pressure", dp: "pressure", mdot_ox: "mass_flow", mdot_fuel: "mass_flow", mdot: "mass_flow", m_tank: "mass", T_tank: "temperature" };
const KPIS = [["total_impulse_Ns", "Total impulse", "impulse"], ["burn_time_s", "Burn time", "time"], ["average_thrust_N", "Average thrust", "thrust"],
  ["peak_thrust_N", "Peak thrust", "thrust"], ["isp_s", "Specific impulse", "isp"], ["cstar_m_s", "c* measured", "cstar"], ["cf", "Thrust coefficient Cf", "ratio"],
  ["cd", "Injector Cd", "ratio"], ["of", "O/F", "of"], ["pc_average_Pa", "Average Pc", "pressure"], ["propellant_mass_kg", "Propellant", "mass"]];
const FORMULA = { total_impulse_Ns: "I_t = \\int_{t_s}^{t_e} F\\,dt", burn_time_s: "t_b = t_e - t_s", average_thrust_N: "\\bar F = I_t / t_b", peak_thrust_N: "F_{max}",
  isp_s: "I_{sp} = I_t / (g_0 m_p)", cstar_m_s: "c^* = A_t \\int p_c\\,dt / m_p", cf: "C_F = I_t / (A_t \\int p_c\\,dt)",
  cd: "C_d = \\int \\dot m_{ox} dt / \\int A \\sqrt{2\\rho (p_{up} - p_c)}\\,dt", of: "O/F = m_{ox} / m_f", pc_average_Pa: "\\bar p_c = \\int p_c\\,dt / t_b", propellant_mass_kg: "m_p" };
const NEED = { isp_s: "Isp", cstar_m_s: "c*", cf: "Cf", cd: "Cd", of: "O/F" };          // KPI -> its name in missing_needs
const REFS = ["Sutton and Biblarz, Rocket Propulsion Elements, 9th ed., ch. 2-3 (performance parameters)", "NAR/TRA motor testing: burn time between the 5 % of peak crossings"];

export function resultsTab(ctx) {
  const { S, sheets } = ctx;
  const sheet = sheets.Results;
  const R = { rec: null, red: null, chart: null, drag: null, previewSeq: 0, renderSeq: 0, timer: null, plots: [], keyTimer: null, wanted: null };
  const bannerHost = h("div.sheet-banner");
  const chartFig = figureFrame("Raw and filtered, with the burn handles", null, "td-chart");
  const kcalc = Object.fromEntries(KPIS.map(([k, label]) => [k, { title: label, formula: FORMULA[k], references: REFS }]));
  const kpis = Object.fromEntries(KPIS.map(([k, label, kind]) => [k, kpi({ label, value: null, kind, id: `td-kpi-${k}`, calc: kcalc[k] })]));
  const kpiRow = h("div.kpi-row.sheet-kpis.kpis-3", { id: "td-kpis" }, Object.values(kpis));
  const classHost = h("div.sheet-cards", { id: "td-class" });
  const resFig = figureFrame("Residuals", null, "td-residuals");
  const cfFig = figureFrame("Cold-flow discharge coefficient (TST-06)", null, "td-coldflow");
  const chanFig = figureFrame("Other channels", null, "td-channels");
  sheet.append(bannerHost, chartFig.el, kpiRow, classHost, resFig.el, cfFig.el, chanFig.el);

  // ------------------------------------------------------------------ the chart with handles (own SVG: the handles need pointer and keys)
  async function drawChart(red) {
    const ch = red.burn.channel;
    const raw = red.series.raw, pro = red.series.processed;
    const T = await seriesInUnit([raw.t_s], "time");
    const Y = await seriesInUnit([raw[ch], pro[ch], [red.burn.threshold]], KIND[ch] || "ratio");
    const tS = raw.t_s, yR = Y.arrays[0], yP = Y.arrays[1], yT = Y.arrays[2][0];
    const Wd = 900, Ht = 316, L = 64, Rt = 16, Tp = 30, B = 36;
    const t0 = tS[0], t1 = tS[tS.length - 1];
    let ymin = Math.min(0, ...yP.filter(Number.isFinite)), ymax = Math.max(...yR.filter(Number.isFinite), ...yP.filter(Number.isFinite));
    if (!(ymax > ymin)) ymax = ymin + 1;
    const X = (t) => L + (t - t0) / (t1 - t0 || 1) * (Wd - L - Rt);
    const Yp = (y) => Tp + (1 - (y - ymin) / (ymax - ymin)) * (Ht - Tp - B);
    const tOf = (x) => t0 + (x - L) / (Wd - L - Rt) * (t1 - t0);
    const line = (ts, ys, cls) => svgEl("polyline", { class: cls, points: ts.map((t, i) => (Number.isFinite(ys[i]) ? `${X(t).toFixed(1)},${Yp(ys[i]).toFixed(1)}` : "")).filter(Boolean).join(" ") });
    const svg = svgEl("svg", { class: "td-chart", viewBox: `0 0 ${Wd} ${Ht}`, role: "group", "aria-label": `${ch} raw and filtered against time, with the burn start and end handles` });
    const k = (T.arrays[0][1] - T.arrays[0][0]) / ((tS[1] - tS[0]) || 1);
    const ticks = 6;
    for (let i = 0; i <= ticks; i++) {
      const t = t0 + (t1 - t0) * i / ticks, y = ymin + (ymax - ymin) * i / ticks;
      svg.append(svgEl("line", { x1: X(t), y1: Tp, x2: X(t), y2: Ht - B, class: "td-grid" }), svgEl("text", { x: X(t), y: Ht - B + 16, "text-anchor": "middle", class: "td-tick" }, (t * k).toPrecision(3)),
        svgEl("line", { x1: L, y1: Yp(y), x2: Wd - Rt, y2: Yp(y), class: "td-grid" }), svgEl("text", { x: L - 6, y: Yp(y) + 4, "text-anchor": "end", class: "td-tick" }, y.toPrecision(3)));
    }
    svg.append(svgEl("text", { x: (L + Wd) / 2, y: Ht - 4, "text-anchor": "middle", class: "td-axis" }, `Time (${T.unit})`),
      svgEl("text", { x: 12, y: 14, class: "td-axis" }, `${ch} (${Y.unit})`), line(tS, yR, "td-raw"), line(pro.t_s, yP, "td-filtered"));          // each on its own kept rows
    const thr = svgEl("line", { x1: L, x2: Wd - Rt, y1: Yp(yT), y2: Yp(yT), class: "td-threshold" });
    const shade = svgEl("rect", { class: "td-burn", y: Tp, height: Ht - Tp - B });
    svg.insertBefore(shade, svg.firstChild);
    svg.append(thr);
    const mk = (which) => {
      const g = svgEl("g", { class: `td-handle td-handle-${which}`, tabindex: "0", role: "slider", id: `td-handle-${which}`, "aria-label": `Burn ${which}`,
        "aria-valuemin": String(t0), "aria-valuemax": String(t1) });
      g.append(svgEl("rect", { class: "td-handle-hit", y: Tp, height: Ht - Tp - B, width: 18 }), svgEl("line", { class: "td-handle-line", y1: Tp, y2: Ht - B }),
        svgEl("rect", { class: "td-handle-grip", y: Tp - 2, width: 12, height: 18, rx: 3 }));
      svg.append(g);
      return g;
    };
    const hs = mk("start"), he = mk("end");
    const C = { svg, X, tOf, hs, he, shade, thr, Yp, t0, t1, dt: red.burn.sample_interval_s, k, unit: T.unit, shift: red.burn.time_shift_s || 0 };
    // pointer
    for (const [g, which] of [[hs, "start"], [he, "end"]]) {
      g.addEventListener("pointerdown", (e) => { e.preventDefault(); g.setPointerCapture(e.pointerId); R.drag = { which, s: R.burn.start, e: R.burn.end }; g.focus({ preventScroll: true }); });
      g.addEventListener("pointermove", (e) => {
        if (!R.drag || R.drag.which !== which) return;
        const pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
        const loc = pt.matrixTransform(svg.getScreenCTM().inverse());
        moveTo(which, tOf(loc.x));
      });
      for (const end of ["pointerup", "pointercancel"]) g.addEventListener(end, () => { if (R.drag) { R.drag = null; commitHandles(); } });
      g.addEventListener("keydown", (e) => {
        const step = (e.shiftKey ? 10 : 1) * (C.dt || (t1 - t0) / 1000);
        let d = 0;
        if (e.key === "ArrowLeft" || e.key === "ArrowDown") d = -step;
        if (e.key === "ArrowRight" || e.key === "ArrowUp") d = step;
        if (!d) return;
        e.preventDefault();
        moveTo(which, (which === "start" ? R.burn.start : R.burn.end) + d);
        clearTimeout(R.keyTimer);
        R.keyTimer = setTimeout(() => { R.keyTimer = null; commitHandles(); }, 600);
      });
    }
    return C;                      // render() puts it on the page: until then the handles of the chart on show stay in use
  }

  function place(ts, te) {
    const C = R.chart;
    R.burn = { start: ts, end: te };
    const xs = C.X(ts), xe = C.X(te);
    for (const [g, x, t] of [[C.hs, xs, ts], [C.he, xe, te]]) {
      g.setAttribute("transform", `translate(${x.toFixed(1)},0)`);
      g.querySelector(".td-handle-hit").setAttribute("x", "-9");
      g.querySelector(".td-handle-grip").setAttribute("x", "-6");
      g.setAttribute("aria-valuenow", String(t));
      g.setAttribute("aria-valuetext", `${(t * C.k).toPrecision(5)} ${C.unit}`);
    }
    C.shade.setAttribute("x", String(Math.min(xs, xe)));
    C.shade.setAttribute("width", String(Math.abs(xe - xs)));
  }

  function moveTo(which, t) {
    const C = R.chart;
    let { start, end } = R.burn;
    const gap = (C.dt || 1e-3) * 2;
    if (which === "start") start = Math.max(C.t0, Math.min(t, end - gap));
    else end = Math.min(C.t1, Math.max(t, start + gap));
    place(start, end);
    R.wanted = handleTimes();          // until it is stored: a chart drawn from older settings must not put the handle back
    schedulePreview();
  }

  // the settings hold the handles in the record's own clock; the chart's zero is the time zero chosen at import
  const handleTimes = () => ({ start_s: R.burn.start + R.chart.shift, end_s: R.burn.end + R.chart.shift });

  function schedulePreview() {
    if (R.timer) return;
    R.timer = setTimeout(async () => {
      R.timer = null;
      const seq = ++R.previewSeq;
      const t0 = performance.now();
      try {
        const st = clone(R.rec.settings || {});
        st.burn = Object.assign({}, st.burn || {}, handleTimes());
        const pv = await api.post("/v1/testdata/preview", { record_id: R.rec.id, settings: st });
        if (seq !== R.previewSeq) return;
        S.perf.preview_ms.push(performance.now() - t0);
        renderKpis(pv, true);
      } catch (e) { /* the release commits and the solve reports */ }
    }, 120);
  }

  async function commitHandles() {
    const w = R.wanted;
    const st = clone(R.rec.settings || {});
    st.burn = Object.assign({}, st.burn || {}, handleTimes());
    await ctx.changeRecord({ settings: st }, "Burn start and end dragged", "td-burn-handles");
    if (R.wanted === w) R.wanted = null;
  }

  // ------------------------------------------------------------------ KPIs, residuals
  function renderKpis(red, preview = false) {
    const k = red.kpis || {};
    const cred = ((S.view && S.view.credibility) || [])[0];
    for (const [key, , kind] of KPIS) {
      const it = k[key];
      kpis[key].update({ value: it ? it.value : null, credibility: cred || undefined, stale: false });
      const c = kcalc[key];
      c.inputs = [{ symbol: "t_s", name: "Burn start", value: red.burn.start_s, kind: "time" }, { symbol: "t_e", name: "Burn end", value: red.burn.end_s, kind: "time" }];
      c.result = { name: kpis[key].getAttribute("aria-label"), value: it ? it.value : null, kind };
      c.note = it ? `${it.how}.${it.residual !== null && it.residual !== undefined ? ` Residual ${(100 * it.residual).toPrecision(3)} %.` : ""}${preview ? " (handles being dragged: not stored yet)" : ""}` : `Needs ${(red.missing_needs || {})[NEED[key]] || "more data"}.`;
    }
    const cls = k.class && k.class.value;
    classHost.replaceChildren(h("section.mini-card", { id: "td-class-card", "aria-label": "Motor class" }, h("header.mini-head", h("h3", "Motor class"),
      cred ? verifyBadge(cred.badge, (a) => openCredibility(a, cred)) : null), h("div.class-label.mono", { id: "td-class-label" }, cls || "—"),
      red.missing && red.missing.length ? h("p.small.muted", { id: "td-missing" }, `Not reduced: ${red.missing.map((m) => `${m} (needs ${red.missing_needs[m]})`).join("; ")}.`) : null));
    const rows = KPIS.filter(([key]) => k[key]).map(([key, label]) => ({ quantity: label, how: k[key].how, residual: k[key].residual === null || k[key].residual === undefined ? null : 100 * k[key].residual }));
    const r = red.residuals || {};
    const balance = [["impulse_raw_vs_processed", "Impulse, raw vs processed"], ["oxidizer_mass", "Oxidizer flow integral vs the given mass"], ["fuel_mass", "Fuel flow integral vs the given mass"],
      ["tank_mass_vs_oxidizer", "Tank load cell vs oxidizer used"], ["cstar_mass_vs_flows", "c* from the masses vs from the flows"]].filter(([key]) => r[key] !== undefined && r[key] !== null)
      .map(([key, label]) => ({ quantity: label, how: "two ways from the same record", residual: 100 * r[key] }));
    const sig = Object.entries(r.signal || {}).map(([q, s]) => ({ channel: q, rms: s.rms, max_abs: s.max_abs, noise: s.noise_sigma, spikes: s.despiked }));
    resFig.body.replaceChildren(
      dataTable({ id: "td-residual-table", label: "Reduced values with their residuals", height: 220, filename: "test_residuals.csv",
        columns: [{ key: "quantity", label: "Quantity", width: 260 }, { key: "residual", label: "Residual", unit: "%", numeric: true, sig: 3, width: 120 }, { key: "how", label: "How", width: 420 }], rows: rows.concat(balance) }),
      dataTable({ id: "td-signal-table", label: "Raw minus processed, inside the burn (SI)", height: 160, filename: "test_signal_residuals.csv",
        columns: [{ key: "channel", label: "Channel", width: 120 }, { key: "rms", label: "RMS", numeric: true, sig: 3 }, { key: "max_abs", label: "Largest", numeric: true, sig: 3 },
          { key: "noise", label: "Noise sigma", numeric: true, sig: 3 }, { key: "spikes", label: "Spikes removed", numeric: true, int: true }], rows: sig }));
  }

  function destroyPlots() { for (const p of R.plots) { try { p.destroy(); } catch (_) { /* gone */ } } R.plots = []; }

  async function renderChannels(red) {
    destroyPlots();
    const pro = red.series.processed;
    const others = Object.keys(pro).filter((q) => q !== "t_s" && q !== red.burn.channel);
    if (!others.length) { chanFig.el.hidden = true; return; }
    chanFig.el.hidden = false;
    const T = await seriesInUnit([pro.t_s], "time");
    const pls = [];
    const k = (T.arrays[0][1] - T.arrays[0][0]) / ((pro.t_s[1] - pro.t_s[0]) || 1);
    for (const q of others) {
      const Y = await seriesInUnit([pro[q]], KIND[q] || "ratio");
      pls.push(plot({ title: q, id: `td-plot-${q}`, x: { label: "Time", unit: T.unit, values: T.arrays[0] }, y: { label: q, unit: Y.unit }, height: 150, syncKey: "td-channels",
        events: [{ x: red.burn.start_s * k, label: "burn start" }, { x: red.burn.end_s * k, label: "burn end" }],
        series: [{ label: `${q} (processed)`, values: Y.arrays[0], role: "current" }], filename: `test_${q}.csv` }));
    }
    R.plots = pls;
    chanFig.body.replaceChildren(...pls);
  }

  // ------------------------------------------------------------------ cold flow
  function renderColdflow() {
    const v = S.view;
    const cf = v.coldflow || {};
    const res = v.values && v.values.coldflow;
    const isCold = R.rec && R.rec.kind === "cold_flow";
    if (!isCold && !v.coldflow) { cfFig.el.hidden = true; return; }
    cfFig.el.hidden = false;
    const area = h("input.num-field", { type: "text", id: "td-cf-area", value: cf.area_m2 !== undefined && cf.area_m2 !== null ? String(cf.area_m2) : "", "aria-label": "Orifice flow area, m²" });
    const rho = h("input.num-field", { type: "text", id: "td-cf-rho", value: String(cf.density_kg_m3 || 998), "aria-label": "Liquid density, kg/m³" });
    const pts = h("textarea.text-field", { id: "td-cf-points", rows: 4, "aria-label": "Flow-bench points: pressure drop in Pa and mass flow in kg/s per line" }, (cf.points || []).map((p) => `${p.dp_Pa}, ${p.mdot_kg_s}`).join("\n"));
    const save = h("button.btn.small", { type: "button", id: "td-cf-save" }, icon("check"), "Use for Cd");
    save.addEventListener("click", async () => {
      const lines = pts.value.split(/\n+/).filter((l) => l.trim()).map((l) => l.split(/[,;\s]+/).filter(Boolean).map(Number));
      const bad = lines.findIndex((a) => a.length !== 2 || !a.every(Number.isFinite));
      if (bad >= 0) { toastError("The bench points were not used", new Error(`Point ${bad + 1} is not two numbers: write the pressure drop in Pa and the flow in kg/s, with a decimal point.`)); return; }
      const body = { area_m2: Number(area.value), density_kg_m3: Number(rho.value) };
      if (lines.length) body.points = lines.map(([dp, m]) => ({ dp_Pa: dp, mdot_kg_s: m }));
      else body.record_id = R.rec && R.rec.id;
      try { await api.post("/v1/testdata/coldflow", { coldflow: body }); await refresh(); setLastAction("Cold-flow set-up changed"); } catch (e) { toastError("The cold-flow set-up was not accepted", e); }
    });
    const out = [];
    if (res && res.parameters) {
      const p = res.parameters[0];
      out.push(h("div.cd-result", { id: "td-cd-result" }, factList([["Cd", p.value, "ratio"], ["Standard error", p.std_error, "ratio"], [`${Math.round(100 * p.level)} % interval, low`, p.ci_low, "ratio"],
        [`${Math.round(100 * p.level)} % interval, high`, p.ci_high, "ratio"], ["Points", String(p.points)], ["Least-squares line (cross-check)", res.cd_least_squares, "ratio"]]), h("p.small.muted", p.method)),
      dataTable({ id: "td-cf-residuals", label: "Cold-flow points and residuals (SI)", height: 160, filename: "coldflow_residuals.csv",
        columns: [{ key: "dp_Pa", label: "Pressure drop", unit: "Pa", numeric: true, sig: 4 }, { key: "mdot_kg_s", label: "Measured flow", unit: "kg/s", numeric: true, sig: 4 },
          { key: "fit_kg_s", label: "Fit", unit: "kg/s", numeric: true, sig: 4 }, { key: "residual_kg_s", label: "Residual", unit: "kg/s", numeric: true, sig: 3 }], rows: res.residuals }));
    }
    cfFig.body.replaceChildren(h("p.small.muted", "Cd from a cold or water flow: mdot = Cd A sqrt(2 rho dp). Use the record's dp and mdot channels, or type the bench points (dp in Pa, mdot in kg/s)."),
      h("div.field.inline", h("label.field-label", { for: "td-cf-area" }, "Flow area (m²)"), area), h("div.field.inline", h("label.field-label", { for: "td-cf-rho" }, "Liquid density (kg/m³)"), rho),
      h("div.field", h("label.field-label", { for: "td-cf-points" }, "Bench points (optional)"), pts), save, ...out);
  }

  async function render() {
    const v = S.view;
    bannerHost.replaceChildren();
    const before = R.rec && R.rec.id;
    R.rec = ctx.active();
    if (before !== (R.rec && R.rec.id)) { clearTimeout(R.keyTimer); R.keyTimer = R.drag = R.wanted = null; }        // a move not yet stored belongs to the other record
    const red = ctx.result();
    if (v.status === "stale") bannerHost.append(banner("warning", "The record or its settings changed since the last reduction: press Reduce again. The KPIs show the old values, dimmed."));
    if (!R.rec) {
      chartFig.body.replaceChildren(emptyState({ iconName: "activity", text: "Import a test record to see it here.", action: "Open Import", onAction: () => ctx.go("Import") }));
      classHost.replaceChildren(); resFig.body.replaceChildren(); chanFig.el.hidden = true; renderColdflow();
      return;
    }
    const err = v.values && v.values.errors && v.values.errors[R.rec.id];
    if (err) bannerHost.append(banner("error", `${err.message}${err.fix ? `. Fix: ${err.fix}` : ""}`));
    let use = red;
    if (!use) {
      try { use = await api.post("/v1/testdata/preview", { record_id: R.rec.id, series: true }); bannerHost.append(banner("info", "Not reduced yet: a preview is shown. Press Reduce to store it.")); }
      catch (e) { chartFig.body.replaceChildren(banner("error", errText(e))); return; }
    }
    const seq = ++R.renderSeq;
    const chart = await drawChart(use);
    if (seq !== R.renderSeq || R.drag) return;          // a handle held by the pointer keeps its chart: letting go stores it and redraws
    const held = document.activeElement && document.activeElement.closest(".td-handle");
    R.red = use;
    R.chart = chart;
    const reset = h("button.btn.small", { type: "button", id: "td-handles-reset", disabled: !(use.burn.manual.start || use.burn.manual.end) }, icon("rotate-ccw"), "Use the detected start and end");
    reset.addEventListener("click", async () => { clearTimeout(R.keyTimer); R.keyTimer = R.wanted = null; const st = clone(R.rec.settings || {}); if (st.burn) { delete st.burn.start_s; delete st.burn.end_s; } await ctx.changeRecord({ settings: st }, "Burn handles back to the detected start and end"); });
    chartFig.body.replaceChildren(h("div.td-chart-host", chart.svg), h("div.td-chart-foot",
      h("span.small", h("span.td-key-raw", "—"), " raw  ", h("span.td-key-filtered", "—"), " processed (tared, despiked, filtered)  ", h("span.td-key-burn", "■"), " burn  ", h("span.td-key-raw", "- -"), " threshold"),
      reset, h("p.small.muted", `Drag the handles, or focus one and use the arrow keys (Shift: ten samples). Detected at ${Number((100 * use.burn.threshold_fraction).toPrecision(3))} % of the peak${use.burn.baseline > 0 ? " above the ambient pressure" : ""}${use.burn.manual.start || use.burn.manual.end ? "; dragged handles in use" : ""}. Tare: ${(use.tare.channels || []).map((c) => c.how).join("; ") || use.tare.mode}.`)));
    // the handles show the record's settings (a drag stored but not reduced yet), the KPIs the last reduction (dimmed when stale)
    const sb = R.wanted || (R.rec.settings || {}).burn || {};
    const sh = chart.shift;
    place(Number.isFinite(sb.start_s) ? sb.start_s - sh : use.burn.start_s, Number.isFinite(sb.end_s) ? sb.end_s - sh : use.burn.end_s);
    if (held) document.getElementById(held.id).focus({ preventScroll: true });          // the keys go on where they were
    // a preview still on its way must not overwrite these cards and take the stale mark off, unless a key move still waits to be stored
    if (!R.keyTimer) { clearTimeout(R.timer); R.timer = null; R.previewSeq += 1; }
    renderKpis(use);
    for (const c of Object.values(kpis)) c.classList.toggle("stale", v.status === "stale");
    renderChannels(use).catch(() => {});
    renderColdflow();
  }

  onUnits(() => { if (!sheet.hidden && S.view) render(); });
  return { dirty: true, async load() { await render(); }, onShow() {}, onHide() {}, get chart() { return R.chart; }, get burn() { return R.burn; }, moveTo, commitHandles };
}
void format;
