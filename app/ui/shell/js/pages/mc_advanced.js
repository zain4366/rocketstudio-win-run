// Monte Carlo advanced (T21; UI_SPEC 5.13 UX-MC4; MC-04, MC-06, MC-07, MC-09; PLAN 8.9). Parts of the Monte Carlo page:
//   Sampling card   (MC-07, MC-09) random (default) or Latin hypercube; the auto-stop with its editable band (PLAN 8.9: the mean
//                   and σ of apogee and landing distance within the band over the last 100 runs, after at least 200); the
//                   rank-correlation matrix editor, checked by the sidecar (MC_CORRELATION_INVALID / MC_CORRELATION_NOT_PSD shown
//                   by name before anything runs)
//   Motor card      (MC-06) the motor rows the project offers: TST-07 calibrated parameters and TST-08's erosion coefficient with
//                   their standard errors, the grain temperature (SOL-11); on/off and σ per row
//   Landing         the spread split by source: "apogee 1,840 ± 95 m, of which ± 60 m from the motor" (MC-06)
//   Convergence     the auto-stop marked on the plots (MC-09)
//   Sensitivity     UX-MC4: tornado chart of the total (and first-order) Sobol indices with 95 % intervals and a ranked table; a
//                   bar (a button: click, Enter or Space) opens the scatter of that input against the output (MC-04)
// Every number comes from the sidecar (GET /v1/mc/state's result, GET /v1/mc/advanced, POST /v1/mc/correlation/check); the page
// computes nothing but where to draw it.
import { h, icon, cssVar, plainWords } from "../dom.js";
import { card } from "../components/card.js";
import { segmented } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { kpi } from "../components/kpi.js";
import { dataTable } from "../components/table.js";
import { banner, toast, toastError } from "../components/toast.js";
import { num } from "../format.js";
import { api } from "../api.js";
import { localBlock } from "./optimize_sens.js";

const OUT = {
  apogee_agl_m: ["Apogee (AGL)", "apogee"], landing_distance_m: ["Landing distance", "altitude"], max_speed_m_s: ["Max speed", "speed"],
  max_mach: ["Max Mach", "mach"], rail_exit_speed_m_s: ["Rail-exit speed", "speed"], min_stability_margin_cal: ["Min stability margin", "stability"],
  flight_time_s: ["Flight time", "time"], impact_speed_m_s: ["Impact speed", "speed"] };
// the SI unit of an output, for the table that lists several outputs in one column
const SI = { apogee_agl_m: "m", landing_distance_m: "m", max_speed_m_s: "m/s", max_mach: "1", rail_exit_speed_m_s: "m/s", min_stability_margin_cal: "cal",
  flight_time_s: "s", impact_speed_m_s: "m/s" };
const SOURCES = [["motor", "motor"], ["rocket", "rocket (drag, mass, CG, fin cant)"], ["launch", "launch (rail)"], ["weather", "weather (wind)"],
  ["recovery", "recovery"], ["other", "interactions and other"]];
const put = (el, ...k) => el.replaceChildren(...k.filter((x) => x !== null && x !== undefined && x !== false));
const sig = (v, n = 3) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : String(+Number(v).toPrecision(n)));
const unitText = (u) => (u === "1" ? "" : String(u || "").replace(/^1 \((.*)\)$/, "$1"));        // a number without a unit shows none
const errText = (e) => { const i = (e && e.info) || {}; return `${i.code ? `${i.code}: ` : ""}${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };
// ESTIMATE (PLAN 8.13): V-MC-01 checks the estimators at 65,536 base samples on an analytic function; a project uses far fewer, on flights
// that are estimates themselves. The bootstrap interval beside each index says how far it can be trusted.
const CRED_SOBOL = { badge: "ESTIMATE", method_id: "mc.sobol", validation_case: "V-MC-01",
  reference: "Saltelli et al. 2010 (first order), Jansen 1999 (total), outputs centred on their mean, percentile bootstrap; the estimators are checked on the Ishigami function with 65,536 base samples (validation case V-MC-01)",
  verification: ["the app's own check on the Ishigami function"], input_sources: { runs: "the Monte Carlo's own flights" } };
const CRED_SPLIT = { badge: "ESTIMATE", method_id: "mc.split", reference: "least squares on every draw, share = Cov(ŷ_source, y) / Var(y)",
  verification: ["the app's own check on a case with known shares"], input_sources: { runs: "the Monte Carlo's own runs" } };

export function advanced(ctx) {
  // ctx: { S, raw(), putInputs(patch, what), run(resume), frame }
  const A = { info: null, corr: null, out: "apogee_agl_m", pick: null, plots: [] };
  const H = { sampling: h("div", { id: "mc-sampling" }), motor: h("div", { id: "mc-motor" }), sens: h("div.sheet-stack", { id: "mc-sens" }), local: h("div", { id: "mc-local-host" }) };
  const LOCAL = localBlock(H.local);                                  // T30 (OPT-05): the exact local derivatives beside the global indices
  const cards = [card({ title: "Sampling, correlation, auto-stop", id: "mc-sampling-card", collapsible: true, body: [H.sampling] }),
    card({ title: "Motor uncertainty", id: "mc-motor-card", collapsible: true, body: [H.motor] })];

  async function loadInfo() {
    try { A.info = await api.get("/v1/mc/advanced"); } catch (e) { A.info = { error: errText(e) }; }
  }

  // ---------------------------------------------------------------- sampling, auto-stop, correlation
  function bandField(cur) {
    const i = h("input.num-field", { id: "mc-autostop-band", type: "text", inputmode: "decimal", value: String(+(cur * 100).toPrecision(4)), "aria-label": "Auto-stop band (%)" });
    i.addEventListener("change", () => {
      const v = parseFloat(i.value);
      if (!Number.isFinite(v) || v <= 0 || v > 20) { toast("error", "Auto-stop band: enter more than 0 and up to 20 %"); i.value = String(+(cur * 100).toPrecision(4)); return; }
      ctx.putInputs({ auto_stop: { on: true, band: v / 100 } }, `Auto-stop band: ${v} %`);
    });
    return h("div.mc-spread", i, h("span.mono.small.muted", "%"));
  }

  function renderSampling() {
    const raw = ctx.raw(), info = A.info || {};
    const samp = segmented({ label: "Sampling", small: true, value: raw.sampling || "random", options: [["random", "Random (default)"], ["lhs", "Latin hypercube"]],
      onChange: (v) => ctx.putInputs({ sampling: v === "random" ? null : "lhs" }, `Sampling: ${v === "lhs" ? "Latin hypercube" : "random"}`) });
    samp.id = "mc-sampling-mode";
    const as = raw.auto_stop && raw.auto_stop.on !== false ? raw.auto_stop : null;
    const asBox = h("input", { type: "checkbox", id: "mc-autostop-on", checked: !!as, "aria-label": "Auto-stop on" });
    asBox.addEventListener("change", () => ctx.putInputs({ auto_stop: asBox.checked ? { on: true, band: (as && as.band) || (info.auto_stop || {}).band || 0.005 } : null },
      `Auto-stop ${asBox.checked ? "on" : "off"}`));
    const r = ctx.S.st && ctx.S.st.result;
    const stopLine = r && r.autostop ? h("p.mono.small", { id: "mc-autostop-result" }, r.autostop.stopped
      ? `Stopped after ${r.autostop.k} runs (run ${r.autostop.runs} of the cap ${r.autostop.cap}).` : `Did not settle within the cap of ${r.autostop.cap} runs.`) : null;
    const c = raw.correlation;
    put(H.sampling,
      h("div.field", h("span.field-label", "Sampling"), samp),
      h("p.small.muted", "Latin hypercube: one sample in each of N equal-probability strata of every input (built for N; an auto-stop before N leaves it unstratified)."),
      h("div.field", h("label.check", asBox, "Auto-stop"), as ? h("div.field", h("label.field-label", { for: "mc-autostop-band" }, "Band"), bandField(as.band || 0.005)) : null),
      h("p.small.muted", (info.auto_stop || {}).rule ? `Stops when ${plainWords(info.auto_stop.rule)}; N stays the cap.` : "Stops when apogee and landing distance have settled; N stays the cap."),
      stopLine,
      h("div.field", h("span.field-label", "Correlated inputs"),
        h("p.small.mono", { id: "mc-corr-summary" }, c && c.ids && c.ids.length ? `${c.ids.length} inputs correlated (rank correlation)` : "none: inputs drawn independently")),
      h("div.btn-row", h("button.btn.small", { type: "button", id: "mc-corr-edit", onclick: () => openCorr() }, icon("grid-3x3"), "Edit correlation matrix"),
        c && c.ids && c.ids.length ? h("button.btn.small.ghost", { type: "button", id: "mc-corr-clear", onclick: () => ctx.putInputs({ correlation: null }, "Correlation cleared") }, "Clear") : null),
      A.corr ? corrEditor() : null);
  }

  function openCorr() {
    const raw = ctx.raw(), c = raw.correlation || {};
    const ids = (c.ids && c.ids.length ? c.ids : ((A.info || {}).correlatable || []).filter((x) => ["structure_mass", "structure_cg"].includes(x))).slice();
    const m = ids.map((a, i) => ids.map((b, j) => (c.matrix && c.matrix[i] ? c.matrix[i][j] : (i === j ? 1 : 0))));
    A.corr = { ids, m, error: null };
    renderSampling();
  }

  function corrEditor() {
    const info = A.info || {}, z = A.corr, lab = info.labels || {};
    const pick = (info.correlatable || []).map((id) => {
      const b = h("input", { type: "checkbox", id: `mc-corr-pick-${id}`, checked: z.ids.includes(id) });
      b.addEventListener("change", () => {
        const ids = (info.correlatable || []).filter((x) => document.getElementById(`mc-corr-pick-${x}`).checked);
        z.m = ids.map((a, i) => ids.map((bb, j) => { const oi = z.ids.indexOf(a), oj = z.ids.indexOf(bb); return oi >= 0 && oj >= 0 ? z.m[oi][oj] : (i === j ? 1 : 0); }));
        z.ids = ids; z.error = null; renderSampling();
      });
      return h("label.check", b, lab[id] || id);
    });
    const grid = z.ids.length >= 2 ? h("table.mc-corr-grid", { id: "mc-corr-grid", "aria-label": "Rank correlation matrix" },
      h("thead", h("tr", h("th", ""), z.ids.map((id) => h("th.small", { scope: "col" }, lab[id] || id)))),
      h("tbody", z.ids.map((a, i) => h("tr", h("th.small", { scope: "row" }, lab[a] || a), z.ids.map((b, j) => {
        if (i === j) return h("td.mono.small.center", "1");
        const inp = h("input.num-field.mc-corr-cell", { id: `mc-corr-${i}-${j}`, type: "text", inputmode: "decimal", value: String(z.m[i][j]),
          "aria-label": `Rank correlation of ${lab[a] || a} and ${lab[b] || b}`, disabled: j < i });
        inp.addEventListener("change", () => { const v = parseFloat(inp.value); z.m[i][j] = Number.isFinite(v) ? v : NaN; z.m[j][i] = z.m[i][j]; z.error = null; renderSampling(); });
        return h("td", inp);
      }))))) : h("p.small.muted", "Pick two or more inputs (single-value inputs that are on).");
    const err = z.error ? banner("error", z.error, {}) : null;
    if (err) err.id = "mc-corr-error";
    const check = async () => {
      try { await api.post("/v1/mc/correlation/check", { ids: z.ids, matrix: z.m }); z.error = null; return true; }
      catch (e) { z.error = errText(e); renderSampling(); return false; }
    };
    return h("div.mc-corr", { id: "mc-corr-editor" }, h("div.check-row", pick), grid, err,
      h("p.small.muted", "Rank (Spearman) correlation, applied by Iman-Conover: each input keeps its own values (and a Latin hypercube its strata). The matrix must be positive semi-definite."),
      h("div.btn-row",
        h("button.btn.small", { type: "button", id: "mc-corr-check", onclick: async () => { if (await check()) { toast("success", "The matrix is valid"); renderSampling(); } } }, "Check"),
        h("button.btn.small.primary", { type: "button", id: "mc-corr-save", onclick: async () => { if (await check()) { await ctx.putInputs({ correlation: { ids: z.ids, matrix: z.m } }, `Correlation: ${z.ids.length} inputs`); A.corr = null; renderSampling(); } } }, icon("check"), "Use this matrix"),
        h("button.btn.small.ghost", { type: "button", onclick: () => { A.corr = null; renderSampling(); } }, "Close")));
  }

  // ---------------------------------------------------------------- motor rows
  function renderMotor() {
    const info = A.info || {}, raw = ctx.raw();
    if (info.error) { put(H.motor, banner("error", info.error)); return; }
    const rows = info.motor_rows || [];
    const on = !!(raw.propulsion && raw.propulsion.on !== false);
    const box = h("input", { type: "checkbox", id: "mc-motor-on", checked: on, disabled: !rows.length, "aria-label": "Include the motor's uncertainty" });
    box.addEventListener("change", () => ctx.putInputs({ propulsion: box.checked ? { on: true } : null }, `Motor uncertainty ${box.checked ? "on" : "off"}`));
    const setRow = (rid, patch, what) => {
      const p = { on: true, ...(raw.propulsion || {}) };
      p.rows = { ...(p.rows || {}), [rid]: { ...((p.rows || {})[rid] || {}), ...patch } };
      return ctx.putInputs({ propulsion: p }, what);
    };
    const list = rows.map((r) => {
      const cb = h("input", { type: "checkbox", id: `mc-motor-${r.id}-on`, checked: on && r.on, disabled: !on || !!r.why_off, "aria-label": `${r.label}: dispersed` });
      cb.addEventListener("change", () => setRow(r.id, { on: cb.checked }, `${r.label} ${cb.checked ? "on" : "off"}`));
      const sd = h("input.num-field", { id: `mc-motor-${r.id}-sd`, type: "text", inputmode: "decimal", value: sig(r.sd, 4), disabled: !on, "aria-label": `${r.label}: standard deviation (${r.unit})` });
      sd.addEventListener("change", () => { const v = parseFloat(sd.value); if (!Number.isFinite(v) || v < 0) { toast("error", `${r.label}: enter 0 or more`); return; } setRow(r.id, { sd: v }, `${r.label}: σ ${v} ${r.unit}`); });
      return h("div.mc-prow", { dataset: { param: r.id, on: on && r.on ? "1" : "0", from: r.from } },
        h("div.mc-prow-head", cb, h("label.mc-plabel", { for: `mc-motor-${r.id}-on`, title: r.help }, r.label), h("span.small.muted", r.from === "test_data" ? "Test Data" : "Solid Motor")),
        h("div.mc-prow-body", h("div.mc-spread", h("span.mono.small.muted", "σ"), sd, h("span.mono.small.muted", unitText(r.unit)))),
        h("div.mc-nominal.small.muted", r.why_off || (r.id === "motor_rate" ? "a relative change of the motor's burn rate; σ from the calibrated a and n and their correlation" : `nominal ${sig(r.nominal, 5)}${unitText(r.unit) ? ` ${unitText(r.unit)}` : ""}${r.record ? ` · fitted ${sig(r.record.value, 5)}, ${Math.round(100 * (r.record.level || 0.95))} % [${sig(r.record.ci_low, 4)}, ${sig(r.record.ci_high, 4)}]` : ""}${r.sd_rule ? ` · default σ ${r.sd_rule}` : ""}`)));
    });
    put(H.motor,
      h("label.check", box, "Include the motor's uncertainty (calibrated parameters and grain temperature)"),
      rows.length ? h("div.mc-ptable", { role: "list", "aria-label": "Motor rows", id: "mc-motor-rows" }, list)
        : h("p.small.muted", "No motor rows: calibrate the solid motor to a static fire (Test Data), or give its propellant a temperature sensitivity."),
      ...(info.motor_notes || []).map((n) => h("p.small.muted", n)),
      info.motor_correlation ? h("p.small.muted", `The calibration's correlation between ${info.motor_correlation.ids.join(", ")} is kept (${info.motor_correlation.from}).`) : null,
      h("p.small.muted", "Each run re-solves the project's solid motor with its draws and flies that thrust curve."));
  }

  // ---------------------------------------------------------------- Landing: split by source
  function splitBlock(r) {
    if (!r || !r.split) return null;
    const rows = [];
    for (const [o, b] of Object.entries(r.split)) {
      if (!OUT[o]) continue;
      for (const [k, lab] of SOURCES) rows.push({ output: OUT[o][0], source: lab, share: 100 * b.shares[k], sd: b.sd_from[k], unit: SI[o] });
    }
    const ap = r.split.apogee_agl_m;
    const line = (o) => {
      const b = r.split[o];
      if (!b) return null;
      const [lab, kind] = OUT[o];
      return h("p.mc-split-line", { dataset: { output: o } }, `${lab} `, num(b.mean, kind), " ± ", num(b.sd, kind), ", of which ± ", num(b.sd_from.motor, kind), " from the motor");
    };
    const calc = ap ? { title: "Apogee spread from the motor", formula: "\\sigma_{motor} = \\sigma_{apogee}\\,\\sqrt{\\mathrm{Cov}(\\hat y_{motor}, y) / \\mathrm{Var}(y)}",
      inputs: [{ symbol: "\\sigma_{apogee}", name: "apogee σ over the runs", value: ap.sd, kind: "apogee" }, { symbol: "s_{motor}", name: "motor share of the variance", value: ap.shares.motor, kind: "ratio" }],
      result: { name: "σ from the motor", value: ap.sd_from.motor, kind: "apogee" }, note: ap.method, references: ["covariance shares of the runs, normal to the output's mean"] } : null;
    const box = h("div.mc-split", { id: "mc-split" },
      ap ? kpi({ label: "Apogee σ from the motor", value: ap.sd_from.motor, kind: "apogee", id: "mc-kpi-motor-share", calc, credibility: CRED_SPLIT }) : null,
      line("apogee_agl_m"), line("landing_distance_m"),
      dataTable({ id: "mc-split-table", label: "Variance split by source", height: 200, filename: "mc_split_by_source.csv",
        columns: [{ key: "output", label: "Output", width: 140 }, { key: "source", label: "Source", width: 270 }, { key: "share", label: "Share of the variance", unit: "%", numeric: true, sig: 3 },
          { key: "sd", label: "σ from it (SI)", numeric: true, sig: 3 }, { key: "unit", label: "Unit", width: 80 }], rows }),
      h("p.small.muted", "Variance shares add up to 100 %. ± from a source = σ × √share (σ's do not add, variances do); 'interactions and other' is what the draws cannot explain one by one."));
    return box;
  }

  // ---------------------------------------------------------------- Convergence: stop mark
  function stopEvents(r) {
    const s = r && r.convergence && r.convergence.stop;
    return s ? [{ x: s.k, label: `auto-stop at ${s.k} runs`, tone: "accent" }] : [];
  }

  // ---------------------------------------------------------------- Sensitivity (UX-MC4)
  function tornado(block, outKey) {
    const rows = block.rows || [];
    const lab = (A.info && A.info.labels) || {};
    const max = Math.max(0.05, ...rows.map((r) => Math.max(r.ST_ci[1] || 0, r.ST || 0, r.S_ci[1] || 0)));
    const pct = (x) => `${Math.max(0, Math.min(100, (100 * Math.max(0, x)) / max))}%`;
    const list = h("div.tornado", { id: "mc-tornado", role: "list", "aria-label": `Sensitivity of ${OUT[outKey][0]}: total and first-order Sobol indices` },
      rows.map((r, i) => {
        const name = r.input.split("+").map((x) => lab[x] || x).join(" + ");
        const b = h("button.tornado-row", { type: "button", role: "listitem", id: `mc-tornado-${i}`, dataset: { input: r.input }, "aria-pressed": String(A.pick === r.input),
          "aria-label": `${name}: total index ${sig(r.ST, 2)} (95 % ${sig(r.ST_ci[0], 2)} to ${sig(r.ST_ci[1], 2)}), first order ${sig(r.S, 2)}. Open its scatter.` },
          h("span.tornado-name", name),
          h("span.tornado-track", h("span.tornado-st", { style: `width:${pct(r.ST)}` }), h("span.tornado-s", { style: `width:${pct(r.S)}` }),
            h("span.tornado-ci", { style: `left:${pct(r.ST_ci[0])};width:calc(${pct(r.ST_ci[1])} - ${pct(r.ST_ci[0])})` })),
          h("span.tornado-val.mono", r.ST > 0 && r.ST < 0.001 ? "< 0.001" : sig(r.ST, 2)));
        b.addEventListener("click", () => { A.pick = r.input; renderSens(); });
        return b;
      }));
    return h("figure.sheet-figure.sheet-figure-auto", h("figcaption.figure-cap", h("span", `Tornado: what drives ${OUT[outKey][0][0].toLowerCase()}${OUT[outKey][0].slice(1)} (bar = total index, inner bar = first order, line = 95 % interval)`)), h("div.figure-fill", list));
  }

  function scatter(sens, outKey, group) {
    const cols = (sens.scatter.columns || []).filter((c) => c.group === group);
    if (!cols.length) return null;
    const col = cols[0];
    const xs = sens.scatter.x[col.key] || [];
    const R = sens.runs, N = sens.N;
    const ys = [];
    for (let j = 0; j < N; j += 1) { const k = R.index.indexOf(j); ys.push(k >= 0 && R.ok[k] ? R.out[outKey][k] : null); }
    const pts = xs.map((x, j) => [x, ys[j]]).filter((p) => p[1] !== null && p[1] !== undefined && Number.isFinite(p[1]));
    const lab = (A.info && A.info.labels) || {};
    const c = h("canvas", { role: "img", "aria-label": `Scatter of ${lab[col.input] || col.input} against ${OUT[outKey][0]}: ${pts.length} runs` });
    const box = h("div.fl-canvas.mc-scatter", { id: "mc-scatter", style: "height:260px" }, c);
    const paint = () => {
      const r = window.devicePixelRatio || 1, w = Math.max(200, box.clientWidth || 420), H = 260;
      c.width = Math.round(w * r); c.height = Math.round(H * r); c.style.width = `${w}px`; c.style.height = `${H}px`;
      const g = c.getContext("2d"); g.setTransform(r, 0, 0, r, 0, 0); g.clearRect(0, 0, w, H);
      if (!pts.length) return;
      const L = 56, Rr = 10, T = 10, B = 36, W = w - L - Rr, HH = H - T - B;
      const x0 = Math.min(...pts.map((p) => p[0])), x1 = Math.max(...pts.map((p) => p[0])), y0 = Math.min(...pts.map((p) => p[1])), y1 = Math.max(...pts.map((p) => p[1]));
      const px = (x) => L + ((x - x0) / ((x1 - x0) || 1)) * W, py = (y) => T + HH - ((y - y0) / ((y1 - y0) || 1)) * HH;
      g.strokeStyle = cssVar("--border-strong"); g.strokeRect(L, T, W, HH);
      g.fillStyle = cssVar("--plot-1") || cssVar("--accent");
      for (const [x, y] of pts) { g.beginPath(); g.arc(px(x), py(y), 2.5, 0, 2 * Math.PI); g.fill(); }
      g.fillStyle = cssVar("--text-muted"); g.font = `11px ${cssVar("--font-mono") || "monospace"}`; g.textAlign = "center";
      g.fillText(`${lab[col.input] || col.input}${col.key !== col.input ? ` (${col.key})` : ""}`, L + W / 2, H - 6);
      g.textAlign = "left"; g.fillText(sig(x0, 4), L, T + HH + 14);
      g.textAlign = "right"; g.fillText(sig(x1, 4), L + W, T + HH + 14); g.fillText(sig(y1, 4), L - 4, T + 10); g.fillText(sig(y0, 4), L - 4, T + HH);
    };
    requestAnimationFrame(paint);
    return h("figure.sheet-figure.sheet-figure-auto", { id: "mc-scatter-fig" }, h("figcaption.figure-cap", h("span", `${lab[col.input] || col.input} against ${OUT[outKey][0]} (the ${pts.length} base runs A)`)),
      box, h("p.small.muted", "x: the draw (factor × or amount added); y: the output in SI. The base sample A of the Sobol design."));
  }

  function renderSens() {
    LOCAL.show(A.out);
    const st = ctx.S.st, r = st && st.result, raw = ctx.raw(), info = A.info || {};
    const sinfo = info.sensitivity || {};
    const nb = (raw.sensitivity && raw.sensitivity.base_runs) || sinfo.base_runs || 128;
    const nIn = h("input.num-field", { id: "mc-sens-n", type: "text", inputmode: "numeric", value: String(nb), "aria-label": "Base runs N" });
    nIn.addEventListener("change", () => { const v = Math.round(parseFloat(nIn.value)); if (!Number.isFinite(v) || v < 16 || v > 4096) { toast("error", "Base runs: 16 to 4096"); nIn.value = String(nb); return; }
      ctx.putInputs({ sensitivity: { on: true, base_runs: v } }, `Sensitivity: N ${v}`); });
    const groups = sinfo.groups || [];
    const runBtn = h("button.btn.primary", { type: "button", id: "mc-sens-run", onclick: async () => {
      if (!(raw.sensitivity && raw.sensitivity.on !== false)) await ctx.putInputs({ sensitivity: { on: true, base_runs: nb } }, "Sensitivity on");
      ctx.run(false);
    } }, icon("play"), "Run sensitivity");
    const setup = h("div.mc-sens-setup", { id: "mc-sens-setup" },
      h("div.field", h("label.field-label", { for: "mc-sens-n" }, "Base runs N (Sobol design: N × (inputs + 2) flights)"), nIn),
      h("p.small.mono", { id: "mc-sens-cost" }, `${groups.length} inputs → ${nb * (groups.length + 2)} flights after the Monte Carlo's own`),
      h("div.btn-row", runBtn), h("p.small.muted", "Correlated inputs form one group. Indices with 95 % bootstrap intervals; Saltelli 2010 (first order) and Jansen 1999 (total)."));
    const sens = r && r.sensitivity;
    if (!sens || !sens.outputs || !Object.keys(sens.outputs).length) {
      put(H.sens, setup, emptyState({ iconName: "bar-chart-3", text: "Run the sensitivity to see which inputs drive apogee and the landing spread (tornado chart, ranked table, scatter)." }), H.local);
      return;
    }
    const outs = Object.keys(sens.outputs).filter((o) => OUT[o] && (sens.outputs[o].rows || []).length);
    if (!outs.includes(A.out)) A.out = outs[0];
    const sel = segmented({ label: "Output", small: true, value: A.out, options: outs.map((o) => [o, OUT[o][0]]), onChange: (v) => { A.out = v; A.pick = null; renderSens(); } });
    sel.id = "mc-sens-output"; sel.classList.add("wrap");
    const block = sens.outputs[A.out];
    const top = block.rows[0];
    const lab = info.labels || {};
    const calc = { title: `Total Sobol index of ${top.input} on ${OUT[A.out][0]}`, formula: "S_{T,i} = \\frac{\\frac{1}{N}\\sum_j \\left(f(A)_j - f(A_B^{i})_j\\right)^2}{2\\,V}",
      inputs: [{ symbol: "N", name: "base rows", value: block.N, kind: "ratio" }, { symbol: "V", name: "output variance", value: block.V, kind: "ratio" }],
      result: { name: "S_T", value: top.ST, kind: "ratio" }, note: `First order S = ${sig(top.S, 3)}; 95 % interval of S_T ${sig(top.ST_ci[0], 3)} to ${sig(top.ST_ci[1], 3)}. ${sens.method}`,
      references: ["A. Saltelli et al., Computer Physics Communications 181 (2010) 259-270", "M. J. W. Jansen, Computer Physics Communications 117 (1999) 35-43", "V-MC-01 (Ishigami)"] };
    const k1 = kpi({ label: "Top driver: total index", value: top.ST, kind: "ratio", id: "mc-sens-top", calc, credibility: CRED_SOBOL, stale: st.status === "stale" });
    k1.append(h("div.kpi-extra.small", top.input.split("+").map((x) => lab[x] || x).join(" + ")));
    const k2 = kpi({ label: "Sum of first-order indices", value: block.sum_S, kind: "ratio", id: "mc-sens-sum", stale: st.status === "stale" });
    if (block.sum_S_ci) k2.append(h("div.kpi-extra.small", { id: "mc-sens-sum-ci" }, `${Math.round(100 * sens.level)} % interval ${sig(block.sum_S_ci[0], 2)} to ${sig(block.sum_S_ci[1], 2)}${block.sum_S_ci[1] - block.sum_S_ci[0] > 0.5 ? ` (wide: N = ${block.N} is few, raise N)` : ""}`));
    // 1 − sum is not read as the interactions: at a small N it is mostly noise. The totals bound them (sobol.py)
    if (block.interactions_max !== undefined) k2.append(h("div.kpi-extra.small", { id: "mc-sens-interactions" }, block.interactions_max < 0.01 ? "Interactions: below 1 % of the variance"
      : `Interactions: at most ${sig(100 * block.interactions_max, 2)} % of the variance`));
    const rows = block.rows.map((x, i) => ({ rank: i + 1, input: x.input.split("+").map((y) => lab[y] || y).join(" + "), ST: x.ST, st_lo: x.ST_ci[0], st_hi: x.ST_ci[1], S: x.S, s_lo: x.S_ci[0], s_hi: x.S_ci[1] }));
    const table = dataTable({ id: "mc-sens-table", label: `Inputs ranked by total index (${OUT[A.out][0]})`, height: 420, fit: true, filename: `sensitivity_${A.out}.csv`,
      columns: [{ key: "rank", label: "Rank", numeric: true, int: true, width: 70 }, { key: "input", label: "Input", width: 220 }, { key: "ST", label: "Total S_T", numeric: true, sig: 3 },
        { key: "st_lo", label: "S_T 95 % low", numeric: true, sig: 3 }, { key: "st_hi", label: "S_T 95 % high", numeric: true, sig: 3 }, { key: "S", label: "First order S", numeric: true, sig: 3 },
        { key: "s_lo", label: "S 95 % low", numeric: true, sig: 3 }, { key: "s_hi", label: "S 95 % high", numeric: true, sig: 3 }], rows });
    const stale = st.status === "stale" ? banner("warning", "Stale: the inputs changed since this sensitivity. Run it again for current indices.") : null;
    put(H.sens, stale, h("div.kpi-row", k1, k2), h("div.field", h("span.field-label", "Output"), sel), tornado(block, A.out),
      A.pick ? scatter(sens, A.out, A.pick) : h("p.small.muted", { id: "mc-scatter-hint" }, "Click a bar (or focus it and press Enter) for the scatter of that input against the output."),
      h("figure.sheet-figure.sheet-figure-auto", h("figcaption.figure-cap", h("span", "Ranked table")), h("div.figure-fill", table)),
      h("p.small.muted", `N ${sens.N} base rows, ${sens.runs_done} of ${sens.runs_total} flights${sens.dropped ? `, ${sens.dropped} base rows dropped (a failed run)` : ""}; ${sens.bootstrap} bootstrap resamples, ${Math.round(100 * sens.level)} % intervals.`),
      setup, H.local);
  }

  return {
    cards, sensHost: H.sens, loadInfo,
    async render() { if (!A.info) await loadInfo(); renderSampling(); renderMotor(); },
    async reload() { await loadInfo(); renderSampling(); renderMotor(); },
    renderSens, splitBlock, stopEvents, loadLocal: () => LOCAL.load(),
    state: A,
  };
}
