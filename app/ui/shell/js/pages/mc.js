// Monte Carlo page (T16; UI_SPEC 5.13 UX-MC1, UX-MC2, UX-MC3; MC-01, MC-02, MC-03, MC-05, MC-08; FLT-17, FLT-18 on the landing map
// and the ceiling line; PLAN 8.9). The T6 layout: input cards on the left (UX-MC1): Runs (preset, seed, cores, the warm pool) ·
// Stochastic inputs (parameter, nominal, distribution, spread, on/off) · Launch field (MC-05: the boundary drawn on the map or
// typed, the ellipse that must fit); result sheets on the right:
//   Landing        UX-MC3 landing map on the offline grid (UX-MP1): every run's landing point, the nominal track, the 1σ, 2σ,
//                  95 % and 3σ ellipses (PLAN 8.9), the failure-mode impact points (FLT-17), the launch field and its verdict;
//                  while a Monte Carlo runs (UX-MC2): progress with runs done and total, ETA, the live points, Cancel (the
//                  finished runs are kept: Resume flies the rest); ellipse table; the 3σ apogee against the ceiling (FLT-18)
//   Distributions  histograms of apogee, max Mach, rail-exit speed and landing distance with mean and percentiles; the
//                  statistics table (mean, σ, min, max, p5, p50, p95) of every output
//   Convergence    MC-08: mean (with its standard error) and σ of apogee and landing distance against the number of runs
//   Runs           every run: index, seed, status, outputs and draws; CSV export
//   Sensitivity    UX-MC4 (T21, mc_advanced.js): tornado chart, ranked table, a bar's scatter (MC-04); T21 also adds the sampling,
//                  correlation and auto-stop card (MC-07, MC-09), the motor-uncertainty card and the split by source (MC-06), and
//                  the auto-stop mark on the convergence plots
// Every number comes from the sidecar (GET /v1/mc/state, /v1/mc/live, POST /v1/mc/runs): the Monte Carlo module's result and the
// field check evaluated when read. The page computes nothing; the drawings only place the sidecar's numbers.
import { h, icon, debounce, cssVar } from "../dom.js";
import { pageFrame, setLastAction, renderTopbar, shell, pageWarnings } from "../shell.js";
import { card } from "../components/card.js";
import { segmented } from "../components/inputs.js";
import { emptyState, warningsPanel, progress } from "../components/feedback.js";
import { stateBadge } from "../components/badge.js";
import { kpi } from "../components/kpi.js";
import { plot } from "../components/plot.js";
import { dataTable } from "../components/table.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { refresh, onProject } from "../project.js";
import { verdictBadge } from "./structures.js";
import { groundView } from "./flight_draw.js";
import { onPrefs } from "../prefs.js";
import { advanced } from "./mc_advanced.js";

const sig = (v, n = 3) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : String(+Number(v).toPrecision(n)));
const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };
const fmtS = (s) => (s === null || s === undefined || !Number.isFinite(s) ? "—" : s >= 90 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`);
// replaceChildren() would print a null child as the text "null"; skip the absent ones.
const put = (el, ...k) => el.replaceChildren(...k.filter((x) => x !== null && x !== undefined && x !== false));
const OUT_LABEL = {
  apogee_agl_m: ["Apogee (AGL)", "m"], apogee_t_s: ["Time to apogee", "s"], max_speed_m_s: ["Max speed", "m/s"], max_mach: ["Max Mach", "1"],
  max_acceleration_m_s2: ["Max acceleration", "m/s²"], rail_exit_speed_m_s: ["Rail-exit speed", "m/s"], min_stability_margin_cal: ["Min stability margin", "cal"],
  max_q_Pa: ["Max-Q", "Pa"], landing_x_m: ["Landing East", "m"], landing_y_m: ["Landing North", "m"], landing_distance_m: ["Landing distance", "m"],
  impact_speed_m_s: ["Impact speed", "m/s"], main_descent_m_s: ["Main descent rate", "m/s"], drogue_descent_m_s: ["Drogue descent rate", "m/s"],
  main_deploy_speed_m_s: ["Main deployment speed", "m/s"], flight_time_s: ["Flight time", "s"], liftoff_mass_kg: ["Lift-off mass", "kg"] };
const HIST = [["apogee_agl_m", "Apogee"], ["max_mach", "Max Mach"], ["rail_exit_speed_m_s", "Rail-exit speed"], ["landing_distance_m", "Landing distance"]];
const ELLIPSES = [["1sigma", "1σ"], ["2sigma", "2σ"], ["95", "95 %"], ["3sigma", "3σ"]];
const DIST = [["normal", "Normal"], ["uniform", "Uniform"], ["custom", "Custom"]];

function figure(caption, tools = null) {
  const body = h("div.figure-fill");
  return { el: h("figure.sheet-figure.sheet-figure-auto", h("figcaption.figure-cap", h("span", caption), tools ? h("span.figure-tools", tools) : null), body), body };
}

/** A histogram of the sidecar's bins (edges, counts) with the mean and the 5th, 50th and 95th percentiles marked. */
function histogramView({ id, title, unit, hist, height = 210 }) {
  const label = `${title}: ${hist.n} runs; mean ${sig(hist.mean, 4)} ${unit}, 5th to 95th percentile ${sig(hist.p5, 4)} to ${sig(hist.p95, 4)} ${unit}`;
  const c = h("canvas", { role: "img", "aria-label": label });
  const box = h("div.fl-canvas.mc-hist", { id, style: `height:${height}px` }, c);
  const paint = () => {
    const r = window.devicePixelRatio || 1;
    const w = Math.max(160, box.clientWidth || 360);
    c.width = Math.round(w * r); c.height = Math.round(height * r); c.style.width = `${w}px`; c.style.height = `${height}px`;
    const ctx = c.getContext("2d");
    ctx.setTransform(r, 0, 0, r, 0, 0);
    ctx.clearRect(0, 0, w, height);
    ctx.font = `11px ${cssVar("--font-mono") || "monospace"}`;
    const L = 40, R = 10, T = 10, B = 34, W = w - L - R, H = height - T - B;
    const e = hist.edges, n = hist.counts, lo = e[0], hi = e[e.length - 1], cmax = Math.max(1, ...n);
    const px = (x) => L + ((x - lo) / ((hi - lo) || 1)) * W, py = (k) => T + H - (k / cmax) * H;
    ctx.fillStyle = cssVar("--plot-1") || cssVar("--accent");
    n.forEach((k, i) => { const a = px(e[i]), b = px(e[i + 1]); ctx.fillRect(a + 0.5, py(k), Math.max(1, b - a - 1), T + H - py(k)); });
    ctx.strokeStyle = cssVar("--border-strong"); ctx.beginPath(); ctx.moveTo(L, T + H); ctx.lineTo(L + W, T + H); ctx.stroke();
    ctx.fillStyle = cssVar("--text-muted"); ctx.textAlign = "center";
    [lo, (lo + hi) / 2, hi].forEach((x) => ctx.fillText(sig(x, 4), px(x), T + H + 14));
    ctx.fillText(`${title} (${unit})`, L + W / 2, T + H + 28);
    ctx.textAlign = "right"; ctx.fillText(String(cmax), L - 4, T + 10); ctx.fillText("0", L - 4, T + H);
    const mark = (x, col, dash, lab) => { if (!Number.isFinite(x)) return; ctx.strokeStyle = col; ctx.setLineDash(dash); ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(px(x), T); ctx.lineTo(px(x), T + H); ctx.stroke(); ctx.setLineDash([]); ctx.fillStyle = col; ctx.textAlign = "left"; ctx.fillText(lab, px(x) + 3, T + 10); };
    mark(hist.mean, cssVar("--danger"), [], "mean");
    mark(hist.p5, cssVar("--text"), [4, 3], "p5");
    mark(hist.p95, cssVar("--text"), [4, 3], "p95");
    box.dataset.painted = String((+box.dataset.painted || 0) + 1);
  };
  const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => paint()) : null;
  if (ro) ro.observe(box);
  const off = onPrefs((_, ch) => { if (ch.includes("theme") || ch.includes("accent")) paint(); });
  requestAnimationFrame(paint);
  box.dispose = () => { if (ro) ro.disconnect(); off(); };
  const tbl = h("div.mc-hist-table", { hidden: true });
  const btn = h("button.btn.small", { type: "button", onclick: () => {
    tbl.hidden = !tbl.hidden;
    if (!tbl.hidden && !tbl.firstChild) {
      tbl.append(dataTable({ id: `${id}-table`, label: `${title} histogram`, height: 180, filename: `${id}.csv`,
        columns: [{ key: "lo", label: "From", unit, numeric: true, sig: 5 }, { key: "hi", label: "To", unit, numeric: true, sig: 5 }, { key: "n", label: "Runs", numeric: true, int: true }],
        rows: hist.counts.map((k, i) => ({ lo: hist.edges[i], hi: hist.edges[i + 1], n: k })) }));
    }
  } }, icon("table"), "View as table");
  return h("div.mc-hist-wrap", box, h("div.btn-row", btn), tbl);
}

export function mcPage(id, p) {
  const TABS = p.tabs;
  const sheets = Object.fromEntries(TABS.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 0 })]));
  const inputsHost = h("div.inputs-stack");
  const frame = pageFrame(id, { tabs: TABS, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const badgeHost = h("div.state-badges");
  frame.badgeRow.prepend(badgeHost);
  const S = { fit: "all", st: null, tab: TABS[0], job: null, live: [], liveNext: 0, liveInfo: null, draft: null, poll: null, ms: null, runs: null };

  // T21: Monte Carlo advanced (mc_advanced.js): its two input cards, the Sensitivity sheet, the split and the stop mark
  const ADV = advanced({ S, raw: () => raw(), putInputs: (p, w) => putInputs(p, w), run: (r) => run(r), frame });
  sheets.Sensitivity.append(ADV.sensHost);

  // ------------------------------------------------------------------ left column (UX-MC1)
  const H = { runs: h("div", { id: "mc-runs" }), table: h("div", { id: "mc-table" }), field: h("div", { id: "mc-field" }) };
  inputsHost.append(
    card({ title: "Runs (MC-02)", id: "mc-runs-card", collapsible: false, body: [H.runs] }),
    card({ title: "Stochastic inputs (MC-01)", id: "mc-table-card", collapsible: false, body: [H.table] }),
    card({ title: "Launch field (MC-05)", id: "mc-field-card", collapsible: true, body: [H.field] }), ...ADV.cards);

  async function post(path, body, what) {
    try {
      S.st = await api.post(path, body);
      await refresh();
      setLastAction(what);
      render();
      return true;
    } catch (e) { toastError(`${what}: not changed`, e.info || { message: e.message }); return false; }
  }
  const raw = () => (S.st && S.st.inputs) || {};
  const putInputs = (patch, what) => post("/v1/mc/inputs", { inputs: { ...raw(), ...patch } }, what);
  const putParam = (pid, patch, what) => {
    const params = { ...(raw().parameters || {}) };
    params[pid] = { ...(params[pid] || {}), ...patch };
    return putInputs({ parameters: params }, what);
  };

  function numField(label, value, idd, lo, hi, onCommit, opts = {}) {
    const i = h("input.num-field", { id: idd, type: "text", inputmode: "decimal", autocomplete: "off", value: value === null || value === undefined ? "" : String(value),
      "aria-label": label, placeholder: opts.placeholder || "" });
    i.addEventListener("change", () => {
      const t = i.value.trim();
      if (t === "" && opts.blank) { onCommit(null); return; }
      const v = parseFloat(t);
      if (!Number.isFinite(v) || v < lo || v > hi) { toast("error", `${label}: enter ${lo} to ${hi}`); i.value = value === null || value === undefined ? "" : String(value); return; }
      onCommit(opts.int ? Math.round(v) : v);
    });
    return opts.bare ? i : h("div.field", h("label.field-label", { for: idd }, label), h("div.num-input", i), opts.hint ? h("div.field-msg.muted", opts.hint) : null);
  }

  function renderRuns() {
    const st = S.st, r = st.resolved, pool = st.pool || {};
    const preset = Object.entries(st.presets).find(([, n]) => n === r.runs);
    const seg = segmented({ label: "Number of runs", value: preset ? preset[0] : "custom",
      options: [["quick", `Quick ${st.presets.quick}`], ["default", `Default ${st.presets.default}`], ["full", `Full ${st.presets.full}`], ["custom", "Custom"]],
      onChange: (v) => { if (v !== "custom") putInputs({ runs: st.presets[v] }, `Runs: ${st.presets[v]}`); } });
    seg.id = "mc-preset";
    const partial = st.result && !st.result.complete && st.status !== "stale";
    put(H.runs, h("div.field-label", "Runs (PLAN 8.9: quick 100 · default 500 · full 1000)"), seg,
      numField("Runs", r.runs, "mc-n", 10, 10000, (v) => putInputs({ runs: v }, `Runs: ${v}`), { int: true }),
      numField("Seed (master)", r.seed, "mc-seed", 0, 2147483647, (v) => putInputs({ seed: v }, `Seed: ${v}`), { int: true, hint: "run i's seed = hash(seed, i): the same seed gives the same runs" }),
      numField("Cores (workers)", r.workers, "mc-workers", 1, 64, (v) => putInputs({ workers: v }, v ? `Workers: ${v}` : "Workers: physical cores"),
        { int: true, blank: true, placeholder: `${pool.physical_cores || "all"} (physical cores)`, hint: "blank = the physical cores; the runs are the same for any number" }),
      h("p.mono.small", { id: "mc-pool" }, `Pool: ${pool.workers || 0} workers, ${pool.ready || 0} warm (${pool.state || "cold"})${pool.error ? ` · ${pool.error}` : ""}`),
      h("div.btn-row", h("button.btn.primary", { type: "button", id: "mc-run", disabled: !st.has_design || st.has_motor === false || (S.job && !S.job.finished), onclick: () => run(false) },
        icon("play"), st.status === "stale" ? "Run again" : "Run Monte Carlo"),
      partial ? h("button.btn", { type: "button", id: "mc-resume", onclick: () => run(true) }, icon("step-forward"), `Resume (${st.result.runs_done} of ${st.result.runs_requested} flown)`) : null));
  }

  function spreadField(row) {
    const pid = row.id, scale = row.kind === "scale";
    if (row.dist === "custom") {
      const i = h("input.text-field.mono", { id: `mc-p-${pid}-values`, type: "text", value: (row.values || []).join(", "), "aria-label": `${row.label}: custom values`,
        placeholder: scale ? "factors, e.g. 0.95, 1, 1.05" : `amounts in ${row.unit}` });
      const w = h("input.text-field.mono", { id: `mc-p-${pid}-weights`, type: "text", value: (row.weights || []).join(", "), "aria-label": `${row.label}: weights`, placeholder: "weights (blank: equal)" });
      const commit = () => {
        const vals = i.value.split(/[,\s;]+/).filter(Boolean).map(Number);
        const wts = w.value.trim() ? w.value.split(/[,\s;]+/).filter(Boolean).map(Number) : null;
        if (!vals.length || vals.some((x) => !Number.isFinite(x))) { toast("error", `${row.label}: enter numbers separated by commas`); return; }
        putParam(pid, { dist: "custom", values: vals, weights: wts }, `${row.label}: custom table`);
      };
      i.addEventListener("change", commit);
      w.addEventListener("change", commit);
      return h("div.mc-custom", i, w);
    }
    const key = row.dist === "uniform" ? "half_range" : "sd";
    const shown = row[key] === null || row[key] === undefined ? "" : scale ? +(row[key] * 100).toPrecision(4) : +Number(row[key]).toPrecision(4);
    const unit = scale ? "%" : row.unit;
    const f = numField(`${row.label}: ${row.dist === "uniform" ? "± half range" : "standard deviation"} (${unit})`, shown, `mc-p-${pid}-spread`, 0, scale ? 1000 : 1e4,
      (v) => putParam(pid, { [key]: scale ? v / 100 : v }, `${row.label}: ${row.dist === "uniform" ? "±" : "σ"} ${v} ${unit}`), { bare: true });
    return h("div.mc-spread", h("span.mono.small.muted", row.dist === "uniform" ? "±" : "σ"), f, h("span.mono.small.muted", unit));
  }

  function renderTable() {
    const rows = S.st.resolved.parameters;
    const body = rows.map((row) => {
      const on = h("input", { type: "checkbox", id: `mc-p-${row.id}-on`, checked: !!row.on, "aria-label": `${row.label}: dispersed` });
      on.addEventListener("change", () => putParam(row.id, { on: on.checked }, `${row.label} ${on.checked ? "on" : "off"}`));
      const dist = h("select.text-field.mc-dist", { id: `mc-p-${row.id}-dist`, "aria-label": `${row.label}: distribution` }, DIST.map(([v, l]) => h("option", { value: v }, l)));
      dist.value = row.dist;
      dist.addEventListener("change", () => {
        if (dist.value === "custom") putParam(row.id, { dist: "custom", values: row.kind === "scale" ? [0.95, 1.0, 1.05] : [-1, 0, 1] }, `${row.label}: custom table`);
        else putParam(row.id, { dist: dist.value }, `${row.label}: ${dist.value}`);
      });
      const nom = Array.isArray(row.nominal) ? row.nominal.join("; ") : row.nominal || "";
      const mode = row.items === "layers" ? (() => {
        const sel = h("select.text-field.mc-mode", { id: `mc-p-${row.id}-mode`, "aria-label": `${row.label}: per layer or one value` },
          h("option", { value: "scale" }, "one for all layers"), h("option", { value: "per_layer" }, "each layer"));
        sel.value = row.mode || "scale";
        sel.addEventListener("change", () => putParam(row.id, { mode: sel.value }, `${row.label}: ${sel.value === "scale" ? "one value for all layers" : "per layer"}`));
        return sel;
      })() : row.items === "devices" ? h("span.small.muted", "each device") : null;
      return h("div.mc-prow", { dataset: { param: row.id, on: row.on ? "1" : "0" } },
        h("div.mc-prow-head", on, h("label.mc-plabel", { for: `mc-p-${row.id}-on`, title: row.help }, row.label), dist),
        h("div.mc-prow-body", spreadField(row), mode),
        h("div.mc-nominal.small.muted", { title: nom }, nom ? `nominal: ${nom}` : row.help, row.sd_rule && !(row.given || []).includes("sd") ? ` · default σ ${row.sd_rule}` : ""));
    });
    const solved = rows.some((x) => x.nominal);
    put(H.table, h("p.muted.small", "Default spread: edit to your data. Factors (%) multiply the nominal value; the others add to it in their unit."
      + (solved ? "" : " The nominal values show once the flight has been solved.")),
      h("div.mc-ptable", { role: "list", "aria-label": "Stochastic inputs" }, body),
      h("div.btn-row", h("button.btn.small", { type: "button", id: "mc-reset", onclick: () => putInputs({ parameters: null }, "Stochastic inputs reset to the defaults") }, icon("rotate-ccw"), "Reset to defaults")));
  }

  function renderFieldCard() {
    const f = S.st.field, chk = f.check || {};
    const sel = h("select.text-field", { id: "mc-field-ellipse", "aria-label": "Ellipse that must fit inside the field" }, ELLIPSES.map(([k, l]) => h("option", { value: k }, `${l} ellipse`)));
    sel.value = f.ellipse || "3sigma";
    sel.addEventListener("change", () => post("/v1/mc/field", { boundary: f.boundary || null, ellipse: sel.value }, `Field must hold the ${sel.selectedOptions[0].textContent}`));
    const drawing = S.draft !== null;
    const rows = (f.boundary || []).map((q, i) => ({ corner: i + 1, east: q[0], north: q[1] }));
    put(H.field, 
      h("div.mc-verdict", { id: "mc-field-verdict" }, verdictBadge(chk.verdict || "na"), h("span.muted", ` ${chk.why || ""}`)),
      chk.landed ? h("p.mono.small", { id: "mc-field-landed" }, `${chk.landed_inside} of ${chk.landed} runs landed inside the field`) : null,
      h("div.field", h("label.field-label", { for: "mc-field-ellipse" }, "Must fit inside the field"), sel),
      h("div.btn-row",
        drawing ? h("button.btn.small.primary", { type: "button", id: "mc-field-done", disabled: S.draft.length < 3, onclick: () => finishDraw() }, icon("check"), `Done (${S.draft.length} corners)`)
          : h("button.btn.small", { type: "button", id: "mc-field-draw", onclick: () => { S.draft = []; frame.setTab(0); render(); } }, icon("pen-tool"), f.boundary ? "Redraw on the map" : "Draw on the map"),
        drawing ? h("button.btn.small", { type: "button", onclick: () => { S.draft = null; render(); } }, "Cancel drawing") : null,
        f.boundary && !drawing ? h("button.btn.small", { type: "button", id: "mc-field-clear", onclick: () => post("/v1/mc/field", { boundary: null }, "Launch field cleared") }, icon("trash-2"), "Clear") : null),
      drawing ? h("p.small.warn-text", "Click the corners of the field on the landing map in order, then Done.") : null,
      rows.length ? dataTable({ id: "mc-field-corners", label: "Field corners", height: 140, filename: "launch_field.csv",
        columns: [{ key: "corner", label: "Corner", numeric: true, int: true }, { key: "east", label: "East", unit: "m", numeric: true, sig: 5 }, { key: "north", label: "North", unit: "m", numeric: true, sig: 5 }], rows }) : null,
      h("p.muted.small", "Metres East and North of the pad. The check is exact (whitened ellipse against each edge) and is made when the result is read: changing the field stales nothing."));
  }

  function finishDraw() {
    const pts = S.draft;
    S.draft = null;
    post("/v1/mc/field", { boundary: pts.map(([x, y]) => [Math.round(x * 10) / 10, Math.round(y * 10) / 10]) }, `Launch field: ${pts.length} corners`);
  }

  // ------------------------------------------------------------------ Landing sheet (UX-MC3, UX-MC2)
  const land = { kpis: h("div.kpi-row.mc-kpis", { id: "mc-kpis" }), split: h("div", { id: "mc-split-host" }), progress: h("div", { id: "mc-progress" }), map: figure("Landing points and dispersion ellipses on the offline grid (UX-MC3, UX-MP1)",
    Object.assign(segmented({ label: "Map extent", small: true, value: "all", options: [["all", "Everything"], ["landing", "Landing points"]],
      onChange: (v) => { S.fit = v; drawMap(); } }), { id: "mc-map-fit" })),
    ellipses: figure("Ellipses (PLAN 8.9)"), ceiling: figure("Altitude ceiling (FLT-18)"), warn: figure("Warnings and basis") };

  // "Landing points": the grid is sized to the runs' points and ellipses (still centred on the pad) so a
  // tight cluster is readable; "Everything" keeps the Flight page's extent (track, failure modes, field).
  function niceStep(x) { const e = 10 ** Math.floor(Math.log10(x)); return [1, 2, 5, 10].map((k) => k * e).find((v) => v >= x) || x; }
  function ground() {
    const st = S.st, r = st.result || {};
    let m = 0;
    for (const p of (r.points || []).concat(S.live || [])) m = Math.max(m, Math.abs(p[1]), Math.abs(p[2]));
    for (const e of (r.landing || {}).ellipses || []) for (const q of e.polygon) m = Math.max(m, Math.abs(q[0]), Math.abs(q[1]));
    if (!m) return st.ground;
    if (S.fit === "landing") return { ...st.ground, extent_m: m, ring_step_m: niceStep(m / 4) };
    // "Everything": never smaller than the points (the live points of a first run land outside the unsolved project's grid)
    if (m <= st.ground.extent_m) return st.ground;
    return { ...st.ground, extent_m: m, ring_step_m: niceStep(m / 4) };
  }

  function overlay() {
    const st = S.st, r = st.result || {};
    const nom = r.nominal || st.nominal_flight || {};
    return { ground: ground(), track: nom.track, landing_m: nom.landing_m, apogee_m: nom.apogee_m, failure: nom.failure, points: r.points || [],
      live: S.live, ellipses: ((r.landing || {}).ellipses || []).map((e) => ({ key: e.key, label: e.label, polygon: e.polygon })),
      field: st.field.boundary, draft: S.draft, highlight: st.field.ellipse };
  }

  function mapLabel() {
    const r = S.st.result;
    if (!r) return "Landing map: the nominal flight's track on the offline grid; run the Monte Carlo for the landing points";
    const e = (r.landing || {}).ellipses || [];
    const e3 = e.find((x) => x.key === "3sigma");
    return `Landing map, North up: ${r.runs_ok} landing points; 3σ ellipse ${sig(e3 && e3.semi_major_m, 3)} by ${sig(e3 && e3.semi_minor_m, 3)} m; `
      + `${(r.nominal.failure || []).length} failure-mode impact points; range rings every ${sig(ground().ring_step_m)} m`;
  }

  function drawMap() {
    const gv = groundView({ id: "mc-map", result: null, height: 470, overlay: overlay(), label: mapLabel(),
      onPick: S.draft !== null ? (x, y) => { S.draft.push([x, y]); renderFieldCard(); land.mapBox.repaint(); } : null });
    land.mapBox = gv;
    put(land.map.body, gv, h("p.muted.small", `${S.st.ground.background_note}.${S.draft !== null ? " Drawing the field: click its corners in order." : ""}`));
  }

  function card9(label, key, kind, idd, extra) {
    const r = S.st.result, t = r.stats[key] || {};
    const el = kpi({ label, value: t.mean, kind, id: idd, stale: S.st.status === "stale" });
    el.append(h("div.kpi-extra.mono.small", extra || `σ ${sig(t.sd, 3)} · ${t.n} runs`));
    return el;
  }

  function renderLanding() {
    const st = S.st, r = st.result;
    if (r) {
      const ell = r.landing || {};
      const e95 = (ell.ellipses || []).find((e) => e.key === "95");
      put(land.kpis, 
        kpi({ label: "Runs", value: r.runs_ok, kind: "ratio", id: "mc-kpi-runs", numOpts: { sig: Math.max(1, String(Math.round(r.runs_ok || 0)).length) } }),
        card9("Apogee mean", "apogee_agl_m", "apogee", "mc-kpi-apogee"),
        kpi({ label: "Apogee 1σ", value: r.stats.apogee_agl_m.sd, kind: "apogee", id: "mc-kpi-apogee-sd" }),
        kpi({ label: "95 % ellipse (semi-axes)", value: e95 ? e95.semi_major_m : null, kind: "altitude", id: "mc-kpi-e95" }),
        card9("Landing distance mean", "landing_distance_m", "altitude", "mc-kpi-landing", `σ ${sig(r.stats.landing_distance_m.sd, 3)} m`));
      const e95el = land.kpis.querySelector("#mc-kpi-e95");
      if (e95el && e95) e95el.append(h("div.kpi-extra.mono.small", `by ${sig(e95.semi_minor_m, 3)} m, axis ${sig(ell.major_axis_bearing_deg, 3)} deg`));
      put(land.split, ADV.splitBlock(r));                                          // T21 (MC-06)
      const chk = st.field.check || {};
      const fits = Object.fromEntries((chk.ellipses || []).map((x) => [x.key, x]));
      put(land.ellipses.body, dataTable({ id: "mc-ellipses", label: "Landing ellipses", height: 190, filename: "landing_ellipses.csv",
        columns: [{ key: "label", label: "Ellipse", width: 70 }, { key: "r", label: "Radius r", numeric: true, sig: 5 }, { key: "theory", label: "Gaussian share", unit: "%", numeric: true, sig: 4 },
          { key: "inside", label: "Runs inside", unit: "%", numeric: true, sig: 4 }, { key: "semi_major_m", label: "Semi-major", unit: "m", numeric: true, sig: 4 },
          { key: "semi_minor_m", label: "Semi-minor", unit: "m", numeric: true, sig: 4 }, { key: "fits", label: "Fits the field", width: 110 }],
        rows: (ell.ellipses || []).map((e) => ({ ...e, theory: e.theory * 100, inside: e.inside * 100, fits: fits[e.key] ? (fits[e.key].fits ? "yes" : "no") : "—" })) }),
      h("p.muted.small", `Mean landing point (${sig(ell.mean && ell.mean[0], 4)}, ${sig(ell.mean && ell.mean[1], 4)}) m East, North; major axis bearing ${sig(ell.major_axis_bearing_deg, 3)} deg. `
        + "Ellipses of Mahalanobis radius r from the landing points' own mean and covariance (2-D Gaussian share 1 − exp(−r²/2))."));
    } else {
      put(land.kpis);
      put(land.split);
      put(land.ellipses.body, h("p.muted", "Run the Monte Carlo to draw the ellipses."));
    }
    const c = st.ceiling;
    put(land.ceiling.body, h("dl.inspector-dl", { id: "mc-ceiling" }, h("dt", "Ceiling"), h("dd.mono", c.ceiling_m === null || c.ceiling_m === undefined ? "not set" : `${sig(c.ceiling_m, 4)} m AGL (${c.source === "site" ? "site" : "Safety checks limit"})`),
      h("dt", "Nominal apogee"), h("dd.mono", c.apogee_m === null || c.apogee_m === undefined ? "—" : `${sig(c.apogee_m, 4)} m`),
      h("dt", "Monte Carlo 3σ"), h("dd", c.mc_verdict ? verdictBadge(c.mc_verdict) : null, h("span.muted", ` ${c.mc_3sigma}`)),
      h("dt", "Verdict"), h("dd", verdictBadge(c.verdict), h("span.muted", ` ${c.why}`))), h("p.muted.small", c.guidance));
    if (r) {
      const ws = (r.warnings || []).map((w) => ({ severity: "warning", what: w }));
      put(land.warn.body, warningsPanel({ warnings: ws, methods: [r.method.name, r.method.engine, r.method.sampling, r.method.statistics],
        leftOut: [...(r.method.effects_left_out || []), ...(r.method.known_issues || []).map((k) => `Known issue: ${k}`)] }),
      h("p.muted.small", `${r.runs_done} of ${r.runs_requested} runs flown${r.timing.wall_s ? ` in ${fmtS(r.timing.wall_s)}` : ""}${r.timing.workers ? ` on ${r.timing.workers} workers` : ""}`
        + `${r.timing.reused_runs ? `; ${r.timing.reused_runs} runs reused` : ""}; seed ${r.seed}.`));
    } else put(land.warn.body);
    renderProgress();
    drawMap();
  }

  function renderProgress() {
    const st = S.st, r = st.result;
    const running = S.job && !S.job.finished;
    const info = S.liveInfo || st.job;
    const items = [];
    if (running || (info && info.state === "running")) {
      const pr = progress({ label: "Monte Carlo runs", onCancel: () => cancel() });
      pr.id = "mc-progress-bar";
      const done = info ? info.done : 0, total = info ? info.total : st.resolved.runs;
      const prep = info && info.state === "preparing";
      pr.update({ fraction: total ? done / total : 0, etaS: info ? info.eta_s : null,
        message: prep ? `Preparing: ${info.message || "starting the worker pool"}` : `${done} of ${total} runs${info && info.failed ? ` (${info.failed} failed)` : ""} · ${info ? info.workers : "—"} workers` });
      items.push(pr);
    } else if (r && r.cancelled && !r.complete && st.status !== "stale") {
      items.push(banner("warning", `Cancelled: ${r.runs_done} of ${r.runs_requested} runs are kept. Resume flies the other ${r.runs_requested - r.runs_done}.`, { action: "Resume", onAction: () => run(true) }));
    }
    if (st.status === "stale" && r) items.push(banner("warning", `Stale: ${(st.why_stale || []).join(", ")}. Run the Monte Carlo again for current numbers.`, { action: "Run again", onAction: () => run(false) }));
    put(land.progress, ...items);
  }

  // ------------------------------------------------------------------ Distributions (MC-03)
  const dist = { hist: h("div.mc-hists", { id: "mc-hists" }), stats: figure("Statistics of every output (MC-03)") };
  function renderDistributions() {
    const r = S.st.result;
    if (!r) { put(sheets.Distributions, h("p.muted", "Run the Monte Carlo for the distributions.")); return; }
    put(dist.hist, ...HIST.map(([k, t]) => {
      const hh = r.histograms[k];
      return hh ? h("figure.sheet-figure.mc-hist-fig", h("figcaption.figure-cap", h("span", `${t}: ${hh.n} runs`)),
        histogramView({ id: `mc-hist-${k}`, title: t, unit: OUT_LABEL[k][1], hist: hh })) : null;
    }).filter(Boolean));
    const rows = Object.entries(r.stats).map(([k, t]) => ({ q: (OUT_LABEL[k] || [k])[0], unit: (OUT_LABEL[k] || [k, ""])[1], ...t }));
    put(dist.stats.body, dataTable({ id: "mc-stats", label: "Monte Carlo statistics", height: 420, filename: "mc_statistics.csv",
      columns: [{ key: "q", label: "Output", width: 170 }, { key: "unit", label: "Unit", width: 50 }, { key: "n", label: "Runs", numeric: true, int: true },
        { key: "mean", label: "Mean", numeric: true, sig: 5 }, { key: "sd", label: "σ", numeric: true, sig: 4 }, { key: "min", label: "Min", numeric: true, sig: 5 },
        { key: "max", label: "Max", numeric: true, sig: 5 }, { key: "p5", label: "p5", numeric: true, sig: 5 }, { key: "p50", label: "p50", numeric: true, sig: 5 }, { key: "p95", label: "p95", numeric: true, sig: 5 }],
      rows }), h("p.muted.small", "σ is the sample standard deviation (n − 1); percentiles are linear between runs. Failed runs are left out and listed under Warnings."));
    put(sheets.Distributions, dist.hist, dist.stats.el);
  }

  // ------------------------------------------------------------------ Convergence (MC-08)
  const conv = { a: h("div", { id: "mc-conv-apogee" }), d: h("div", { id: "mc-conv-distance" }), plots: [] };
  // every visit draws the plots again: the old ones leave their sync group and stop listening first (kept, each visit was slower)
  const convPlot = (o) => { const p = plot(o); conv.plots.push(p); return p; };
  function renderConvergence() {
    for (const p of conv.plots.splice(0)) { try { p.destroy(); } catch (_) { /* gone */ } }
    const r = S.st.result;
    if (!r) { put(sheets.Convergence, h("p.muted", "Run the Monte Carlo for the convergence plot.")); return; }
    const c = r.convergence;
    // gaps are null (uPlot skips them); a NaN would poison the y-range and the plot would draw nothing
    const ok = (x) => x !== null && x !== undefined && Number.isFinite(x);
    const band = (m, se, sgn) => m.map((x, i) => (ok(x) && ok(se[i]) ? x + sgn * se[i] : null));
    const nz = (a) => a.map((x) => (ok(x) ? x : null));
    const events = ADV.stopEvents(r);                                              // T21 (MC-09): the auto-stop
    put(conv.a, convPlot({ id: "mc-conv-a", events, title: "Apogee: mean ± standard error against the number of runs", x: { label: "Runs", unit: "", values: c.n },
      y: { label: "Apogee", unit: "m" }, height: 260, syncKey: "mc-conv", filename: "convergence_apogee.csv",
      series: [{ label: "mean (m)", values: nz(c.apogee_mean), role: "current" }, { label: "mean + SE (m)", values: band(c.apogee_mean, c.apogee_se, 1) },
        { label: "mean − SE (m)", values: band(c.apogee_mean, c.apogee_se, -1) }] }));
    put(conv.d, convPlot({ id: "mc-conv-sd", events, title: "σ of apogee and of landing distance against the number of runs", x: { label: "Runs", unit: "", values: c.n },
      y: { label: "σ", unit: "m" }, height: 240, syncKey: "mc-conv", filename: "convergence_sigma.csv",
      series: [{ label: "apogee σ (m)", values: nz(c.apogee_sd), role: "current" }, { label: "landing distance σ (m)", values: nz(c.distance_sd) }] }),
    convPlot({ id: "mc-conv-d", events, title: "Landing distance: mean ± standard error against the number of runs", x: { label: "Runs", unit: "", values: c.n },
      y: { label: "Landing distance", unit: "m" }, height: 240, syncKey: "mc-conv", filename: "convergence_distance.csv",
      series: [{ label: "mean (m)", values: nz(c.distance_mean), role: "current" }, { label: "mean + SE (m)", values: band(c.distance_mean, c.distance_se, 1) },
        { label: "mean − SE (m)", values: band(c.distance_mean, c.distance_se, -1) }] }));
    const as = r.autostop;
    put(sheets.Convergence, conv.a, conv.d, h("p.muted.small", "When the mean's band and σ stop moving, more runs add little. Runs in index order (the same in any pool)."),
      as ? h("p.mono.small", { id: "mc-conv-stop" }, as.stopped ? `Auto-stop (MC-09) at ${as.k} runs: ${as.rule}.` : `Auto-stop (MC-09) on: not settled within the cap of ${as.cap} runs.`) : null);
  }

  // ------------------------------------------------------------------ Runs
  async function renderRuns2() {
    const r = S.st.result;
    if (!r) { put(sheets.Runs, h("p.muted", "Run the Monte Carlo for the runs table.")); return; }
    let d;
    try { d = await api.post("/v1/mc/runs", { offset: 0, limit: 2000 }); } catch (e) { put(sheets.Runs, banner("error", errText(e))); return; }
    S.runs = d;
    const draws = Object.keys(d.rows[0] || {}).filter((k) => k.startsWith("draw_"));
    const label = Object.fromEntries((S.st.resolved.parameters || []).map((x) => [`draw_${x.id}`, x]));
    const cols = [{ key: "index", label: "Run", numeric: true, int: true }, { key: "status", label: "Status", width: 70 }, { key: "seed", label: "Seed (hex)", width: 170 },
      ...["apogee_agl_m", "landing_x_m", "landing_y_m", "landing_distance_m", "max_mach", "rail_exit_speed_m_s", "flight_time_s"].map((k) => ({ key: k, label: OUT_LABEL[k][0], unit: OUT_LABEL[k][1], numeric: true, sig: 5 })),
      ...draws.map((k) => ({ key: k, label: label[k] ? label[k].label : k, unit: label[k] ? (label[k].kind === "scale" ? "×" : label[k].unit) : "", numeric: true, sig: 5 }))];
    put(sheets.Runs, dataTable({ id: "mc-runs-table", label: "Monte Carlo runs", height: 520, filename: "mc_runs.csv", columns: cols,
      rows: d.rows.map((x) => ({ ...x, status: x.ok ? "ok" : `failed: ${x.error}`, seed: String(x.seed) })) }),
    h("p.muted.small", `${d.n} runs. ${d.draw_note}. Draws are factors (×) or amounts added to the nominal value.`));
  }

  // ------------------------------------------------------------------ frame
  function renderResults() {
    const st = S.st;
    if (!st.has_design || st.has_motor === false) {
      const e = emptyState({ iconName: "dices", text: `${st.why}. ${st.fix || ""}`, action: "Open the Rocket Designer", onAction: () => { location.hash = "#/designer"; } });
      put(sheets.Landing, e);
      for (const t of ["Distributions", "Convergence", "Runs"]) put(sheets[t], emptyState({ iconName: "dices", text: st.why }));
      return;
    }
    const top = [];
    if (!st.result && st.error) top.push(banner("error", `The Monte Carlo failed: ${st.error.message}${st.error.fix ? `. ${st.error.fix}` : ""}`));
    if (!st.result && !(S.job && !S.job.finished) && !st.job) top.push(emptyState({ iconName: "dices", text: "Fly the flight many times with dispersed inputs: the landing ellipses, the spread of apogee and speed, and how many runs are enough.",
      action: "Run Monte Carlo", onAction: () => run(false) }));
    put(sheets.Landing, ...top, land.progress, land.kpis, land.split, land.map.el, land.ellipses.el, land.ceiling.el, land.warn.el);
    renderLanding();
    if (S.tab === "Distributions") renderDistributions();
    if (S.tab === "Convergence") renderConvergence();
    if (S.tab === "Runs") renderRuns2();
    if (S.tab === "Sensitivity") ADV.renderSens();
  }

  function renderBadges() {
    const st = S.st, r = st && st.result;
    put(badgeHost, stateBadge(st ? (st.status === "absent" ? "unsolved" : st.status) : "unsolved"),
      // the status bar shows the same count (T15: pages publish it through pageWarnings)
      ...(r ? [pageWarnings(id, (r.warnings || []).length, () => frame.setTab(0))] : (pageWarnings(id, 0), [])));
  }

  function render() {
    if (!S.st) return;
    if (shell.page === "monte-carlo") renderTopbar();
    renderBadges();
    renderRuns();
    renderTable();
    renderFieldCard();
    ADV.render().then(() => { if (S.tab === "Sensitivity") ADV.renderSens(); }).catch(() => {});
    renderResults();
  }

  async function load() {
    const t0 = performance.now();
    try { S.st = await api.get("/v1/mc/state"); } catch (e) { put(sheets.Landing, banner("error", errText(e))); return; }
    S.ms = performance.now() - t0;
    await ADV.loadInfo();                                                          // T21: motor rows, correlatable inputs, run counts
    if (S.st.job && !(S.job && !S.job.finished)) startPolling();
    render();
  }

  // UX-MC2: live progress and points while a run goes on
  function startPolling() {
    if (S.poll) return;
    S.live = [];
    S.liveNext = 0;
    const tick = async () => {
      try {
        const lv = await api.get(`/v1/mc/live?since=${S.liveNext}`);
        if (S.job && S.job.id && lv.job_id && lv.job_id !== S.job.id) return;      // another job's buffer: not this run's
        S.liveInfo = lv;
        S.live = S.live.concat(lv.points || []);
        S.liveNext = lv.next || S.liveNext;
        renderProgress();
        if (land.mapBox) {
          land.mapBox.dispose && land.mapBox.dispose();
          drawMap();
        }
        if (lv.state !== "running" && !(S.job && !S.job.finished)) stopPolling();
      } catch (_) { /* next tick */ }
    };
    S.poll = setInterval(tick, 700);
    tick();
  }
  function stopPolling() { if (S.poll) clearInterval(S.poll); S.poll = null; }

  async function run(resume) {
    if (S.job && !S.job.finished) return S.job;
    try {
      const j = await jobs.start("mc.run", { resume }, "/v1/mc/run");
      S.job = j;
      S.liveInfo = null;
      startPolling();
      render();
      await j.done;
      stopPolling();
      S.live = [];
      S.liveInfo = null;                  // the last live buffer said "running": the progress bar must go
      await refresh();
      await load();
      setLastAction(j.state === "done" ? `Monte Carlo: ${S.st.result ? S.st.result.runs_ok : "?"} runs` : `Monte Carlo ${j.state}${S.st.result ? `: ${S.st.result.runs_done} runs kept` : ""}`);
      if (j.state === "failed") toast("error", "The Monte Carlo failed", j.error || {});
      return j;
    } catch (e) { stopPolling(); toastError("The Monte Carlo did not start", e.info || { message: e.message }); return null; }
  }

  async function cancel() {
    if (S.job && !S.job.finished) await S.job.cancel();
  }

  function show(t) {
    S.tab = t;
    for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t;
    if (t === "Sensitivity" && S.st) { ADV.renderSens(); return; }
    if (!S.st || !S.st.result) return;
    if (t === "Distributions") renderDistributions();
    if (t === "Convergence") renderConvergence();
    if (t === "Runs") renderRuns2();
  }

  load();
  api.post("/v1/mc/pool", { warm: true }).catch(() => {});          // PLAN 8.9: warm the pool while the user sets up
  const reloadSoon = debounce(() => { if (!frame.el.hidden && !(S.job && !S.job.finished)) load(); }, 200);
  onProject(() => reloadSoon());
  const pg = { el: frame.el, frame, tab: TABS[0], state: S, reload: load, run, cancel,
    onVisible: (on) => { if (on) { load(); api.post("/v1/mc/pool", { warm: true }).catch(() => {}); } },
    // the top bar's primary action: run the Monte Carlo (creates the missing inputs the first time); Cancel keeps the runs
    get primary() {
      const st = S.st;
      if (!st || !st.has_design) return { text: "Run Monte Carlo", disabled: true, reason: "The project has no rocket yet: build or import one first" };
      if (st.has_motor === false) return { text: "Run Monte Carlo", disabled: true, reason: "The rocket has no motor: choose one in the Rocket Designer" };
      return { text: st.status === "stale" ? "Run again" : "Run Monte Carlo",
        run: () => jobs.start("mc.run", {}, "/v1/mc/run").then((j) => { S.job = j; startPolling(); j.done.then(() => { stopPolling(); S.live = []; S.liveInfo = null; refresh().then(load); }); return j; }) };
    } };
  pg.advanced = ADV;                     // T21 e2e hook (tools/t21/e2e_T21.cjs)
  window.__mc = pg;                     // e2e hook (tools/t16/e2e_T16.cjs); same origin only
  return pg;
}
