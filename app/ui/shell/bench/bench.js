// Chart library benchmark (amendment A8, RQ10, ADR-008; rule pre-registered in tools/t6/chart_rule.py).
//
// Line plots: 4 linked plots x 10,000 points per library (uPlot, Plotly.js cartesian partial bundle,
// Apache ECharts), 3 runs each. Two measurements per run:
//   pan/zoom      every step changes the x range of all 4 plots (linked zoom: a sliding, zooming
//                 window); a step counts once every plot has finished redrawing (the library's own
//                 "drawn" signal) and the browser has produced the next frame
//   linked hover  every step moves the hover cursor to the same x on all 4 plots; a step counts once
//                 every plot has drawn its cursor/tooltip and the next frame is out
// fps = completed steps / elapsed seconds. Animations are off in every library. Each library uses
// its own defaults otherwise (no hand tuning for one candidate).
// Field plots (Plotly vs ECharts): histogram of 5,000 samples, heat map 200 x 200, contour 200 x 200,
// each with the library's built-in series types; total render time per run.
// window.runBench() returns the result; tools/t6/e2e_T6.cjs adds the source and writes bench.json.

const POINTS = 10000;
const PLOTS = 4;
const RUNS = 3;
const PANZOOM_STEPS = 150;
const HOVER_STEPS = 240;
const MAX_PHASE_MS = 8000;      // cap per phase so a slow library cannot stall the run
const STEP_TIMEOUT_MS = 2000;

const stage = document.getElementById("stage");
const statusEl = document.getElementById("status");
const say = (t) => { statusEl.textContent = t; };
const raf = () => new Promise((r) => requestAnimationFrame(() => r()));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const withTimeout = (p, ms) => Promise.race([p, sleep(ms).then(() => "timeout")]);

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src;
    s.onload = () => resolve();
    s.onerror = () => reject(new Error(`failed to load ${src}`));
    document.head.append(s);
  });
}

// deterministic data: 4 signals over the same x
function makeData() {
  const x = new Float64Array(POINTS);
  const ys = Array.from({ length: PLOTS }, () => new Float64Array(POINTS));
  for (let i = 0; i < POINTS; i++) {
    const t = (20 * i) / (POINTS - 1);
    x[i] = t;
    ys[0][i] = 400 * (1 - Math.exp(-t / 0.4)) * Math.exp(-t / 14) + 6 * Math.sin(9 * t);
    ys[1][i] = 7e6 * (1 - Math.exp(-t / 0.3)) * (1 + 0.1 * Math.sin(1.3 * t)) * Math.exp(-t / 18);
    ys[2][i] = 1500 * Math.sin(Math.PI * t / 20) + 20 * Math.sin(5 * t);
    ys[3][i] = 9.81 * Math.cos(0.7 * t) + 2 * Math.sin(13 * t);
  }
  return { x: Array.from(x), ys: ys.map((y) => Array.from(y)) };
}

function cells(n, cls = "cell") {
  stage.replaceChildren();
  return Array.from({ length: n }, () => { const d = document.createElement("div"); d.className = cls; stage.append(d); return d; });
}

// window schedule shared by every library: zoom in from the full range to 5 %, slide, zoom out
function windowAt(k, n, x0, x1) {
  const span = x1 - x0;
  const f = k / Math.max(1, n - 1);
  const w = span * (f < 0.5 ? 1 - 1.9 * f : 0.05 + 1.9 * (f - 0.5));
  const c = x0 + span * (0.2 + 0.6 * f);
  const a = Math.max(x0, c - w / 2);
  return [a, Math.min(x1, a + w)];
}

async function phase(steps, step) {
  const t0 = performance.now();
  let done = 0, timeouts = 0;
  for (let k = 0; k < steps; k++) {
    const r = await step(k, steps);
    if (r === "timeout") timeouts += 1;
    await raf();
    done += 1;
    if (performance.now() - t0 > MAX_PHASE_MS && done >= 10) break;
  }
  const s = (performance.now() - t0) / 1000;
  return { steps: done, seconds: s, fps: done / s, timeouts };
}

// ------------------------------------------------------------------ libraries
const LIBS = {
  uplot: {
    script: "/static/vendor/uplot/uPlot.iife.min.js",
    async build(els, D) {
      const plots = els.map((el, p) => {
        let drawn = null;
        const u = new window.uPlot({
          width: el.clientWidth, height: el.clientHeight - 30,
          scales: { x: { time: false } },
          series: [{}, { label: `s${p}`, stroke: "#2563EB", width: 1.5 }],
          cursor: { sync: { key: "bench" }, drag: { x: true, y: false } },
          legend: { show: true },
          hooks: { draw: [() => { if (drawn) { drawn(); drawn = null; } }] },
        }, [D.x, D.ys[p]], el);
        return { u, drawnNext: () => new Promise((r) => { drawn = r; }) };
      });
      await raf();
      return plots;
    },
    async zoom(plots, a, b) {
      const w = plots.map((p) => p.drawnNext());
      plots.forEach((p) => p.u.setScale("x", { min: a, max: b }));
      return withTimeout(Promise.all(w), STEP_TIMEOUT_MS);
    },
    async reset(plots, D) { await this.zoom(plots, D.x[0], D.x[POINTS - 1]); },
    async hover(plots, i, D) {
      // linked hover: the same x on all 4 (uPlot's cursor sync also links them; setting each makes
      // the measurement independent of which plot the pointer is over)
      for (const p of plots) {
        const left = p.u.valToPos(D.x[i], "x");
        p.u.setCursor({ left, top: p.u.over.clientHeight / 2 });
      }
      return "ok";
    },
    destroy(plots) { plots.forEach((p) => p.u.destroy()); },
  },

  plotly: {
    script: "/static/vendor/plotly/plotly-cartesian.min.js",
    async build(els, D) {
      const plots = [];
      for (let p = 0; p < els.length; p++) {
        const gd = els[p];
        await window.Plotly.newPlot(gd, [{ x: D.x, y: D.ys[p], type: "scatter", mode: "lines", line: { width: 1.5, color: "#2563EB" }, name: `s${p}` }],
          { margin: { l: 60, r: 10, t: 10, b: 30 }, hovermode: "x", transition: { duration: 0 }, showlegend: false },
          { displayModeBar: false, responsive: false });
        plots.push({ gd });
      }
      await raf();
      return plots;
    },
    async zoom(plots, a, b) {
      return withTimeout(Promise.all(plots.map((p) => window.Plotly.relayout(p.gd, { "xaxis.range": [a, b] }))), STEP_TIMEOUT_MS);
    },
    async reset(plots, D) { await this.zoom(plots, D.x[0], D.x[POINTS - 1]); },
    async hover(plots, i) {
      // Plotly draws hover labels through Fx.hover, which the library throttles; a step counts only
      // when every plot's drawn hover (gd._hoverdata) is at point i
      plots.forEach((p) => window.Plotly.Fx.hover(p.gd, [{ curveNumber: 0, pointNumber: i }]));
      const t0 = performance.now();
      while (!plots.every((p) => (p.gd._hoverdata || [])[0] && p.gd._hoverdata[0].pointNumber === i)) {
        if (performance.now() - t0 > STEP_TIMEOUT_MS) return "timeout";
        await raf();
      }
      return "ok";
    },
    async destroy(plots) {
      await sleep(120);          // let a throttled hover call finish before the plots go
      plots.forEach((p) => { window.Plotly.Fx.unhover(p.gd); window.Plotly.purge(p.gd); });
    },
  },

  echarts: {
    script: "/static/vendor/echarts/echarts.min.js",
    async build(els, D) {
      const plots = els.map((el, p) => {
        const c = window.echarts.init(el, null, { renderer: "canvas" });
        const data = D.x.map((x, i) => [x, D.ys[p][i]]);
        c.setOption({
          animation: false, grid: { left: 60, right: 10, top: 10, bottom: 30 },
          tooltip: { trigger: "axis", transitionDuration: 0, showDelay: 0, hideDelay: 0 },
          xAxis: { type: "value", min: D.x[0], max: D.x[POINTS - 1] }, yAxis: { type: "value", scale: true },
          dataZoom: [{ type: "inside", xAxisIndex: 0, filterMode: "none" }],
          series: [{ type: "line", data, showSymbol: false, lineStyle: { width: 1.5, color: "#2563EB" } }],
        });
        let rendered = null;
        c.on("rendered", () => { if (rendered) { rendered(); rendered = null; } });
        return { c, renderedNext: () => new Promise((r) => { rendered = r; }) };
      });
      window.echarts.connect(plots.map((p) => p.c));
      await sleep(200);
      return plots;
    },
    async zoom(plots, a, b) {
      const w = plots.map((p) => p.renderedNext());
      plots.forEach((p) => p.c.dispatchAction({ type: "dataZoom", startValue: a, endValue: b }));
      return withTimeout(Promise.all(w), STEP_TIMEOUT_MS);
    },
    async reset(plots, D) { await this.zoom(plots, D.x[0], D.x[POINTS - 1]); },
    async hover(plots, i) {
      const w = plots.map((p) => p.renderedNext());
      plots.forEach((p) => p.c.dispatchAction({ type: "showTip", seriesIndex: 0, dataIndex: i }));
      return withTimeout(Promise.all(w), STEP_TIMEOUT_MS);
    },
    destroy(plots) { window.echarts.disconnect && plots.forEach((p) => p.c.dispose()); },
  },
};

async function lineRuns(name, D, manifest) {
  const lib = LIBS[name];
  const out = { version: manifest[name] && manifest[name].version, bundle_bytes: manifest[name] && manifest[name].bundle_bytes,
    plots: PLOTS, points: POINTS, runs: [] };
  try {
    if (!(name === "uplot" ? window.uPlot : name === "plotly" ? window.Plotly : window.echarts)) await loadScript(lib.script);
  } catch (e) { out.error = String(e.message || e); return out; }
  for (let r = 0; r < RUNS; r++) {
    say(`${name}: run ${r + 1} of ${RUNS}`);
    const els = cells(PLOTS);
    let plots = null;
    const run = {};
    try {
      const tb = performance.now();
      plots = await lib.build(els, D);
      run.build_ms = performance.now() - tb;
      const x0 = D.x[0], x1 = D.x[POINTS - 1];
      const pz = await phase(PANZOOM_STEPS, (k, n) => { const [a, b] = windowAt(k, n, x0, x1); return lib.zoom(plots, a, b); });
      run.panzoom_fps = pz.fps; run.panzoom_steps = pz.steps; run.panzoom_s = pz.seconds; run.panzoom_timeouts = pz.timeouts;
      await lib.reset(plots, D);
      await raf();
      const hv = await phase(HOVER_STEPS, (k, n) => lib.hover(plots, Math.round((k * (POINTS - 1)) / (n - 1)), D));
      run.hover_fps = hv.fps; run.hover_steps = hv.steps; run.hover_s = hv.seconds; run.hover_timeouts = hv.timeouts;
      // a step that timed out did not draw: such a run cannot claim its fps
      if (pz.timeouts || hv.timeouts) run.error = `${pz.timeouts + hv.timeouts} steps timed out after ${STEP_TIMEOUT_MS} ms`;
    } catch (e) {
      run.error = String(e.message || e);
    } finally {
      try { if (plots) await lib.destroy(plots); } catch (_) { /* ignore */ }
    }
    out.runs.push(run);
    await sleep(300);
  }
  return out;
}

// ------------------------------------------------------------------ field plots
function fieldData() {
  let s = 12345;
  const rnd = () => { s = (s * 16807) % 2147483647; return s / 2147483647; };
  const samples = Array.from({ length: 5000 }, () => 1840 + 42 * Math.sqrt(-2 * Math.log(rnd())) * Math.cos(2 * Math.PI * rnd()));
  const N = 200;
  const z = Array.from({ length: N }, (_, j) => Array.from({ length: N }, (_, i) => {
    const x = (i - N / 2) / 30, y = (j - N / 2) / 30;
    return Math.exp(-(x * x + y * y)) + 0.4 * Math.sin(2 * x) * Math.cos(1.5 * y);
  }));
  return { samples, z, N };
}

async function plotlyField(F) {
  const out = {};
  const [a, b, c] = cells(3, "cell field");
  const t0 = performance.now();
  try { await window.Plotly.newPlot(a, [{ x: F.samples, type: "histogram", nbinsx: 40 }], { margin: { t: 10 } }, { displayModeBar: false }); out.histogram_ok = true; } catch (e) { out.histogram_ok = false; out.histogram_error = String(e); }
  try { await window.Plotly.newPlot(b, [{ z: F.z, type: "heatmap", colorscale: "Viridis" }], { margin: { t: 10 } }, { displayModeBar: false }); out.heatmap_ok = true; } catch (e) { out.heatmap_ok = false; out.heatmap_error = String(e); }
  try { await window.Plotly.newPlot(c, [{ z: F.z, type: "contour", colorscale: "Viridis" }], { margin: { t: 10 } }, { displayModeBar: false }); out.contour_ok = true; } catch (e) { out.contour_ok = false; out.contour_error = String(e); }
  await raf();
  out.total_ms = performance.now() - t0;
  [a, b, c].forEach((g) => { try { window.Plotly.purge(g); } catch (_) { /* ignore */ } });
  return out;
}

async function echartsField(F) {
  const out = {};
  const [a, b, c] = cells(3, "cell field");
  const t0 = performance.now();
  const rendered = (ch) => new Promise((r) => ch.on("finished", () => r()));
  const charts = [];
  try {
    // ECharts has no histogram series: the built-in bar series over bins counted here
    const lo = Math.min(...F.samples), hi = Math.max(...F.samples), nb = 40, w = (hi - lo) / nb;
    const counts = new Array(nb).fill(0);
    F.samples.forEach((v) => { counts[Math.min(nb - 1, Math.floor((v - lo) / w))]++; });
    const ch = window.echarts.init(a); charts.push(ch);
    const p = rendered(ch);
    ch.setOption({ animation: false, xAxis: { type: "category", data: counts.map((_, i) => (lo + (i + 0.5) * w).toFixed(0)) }, yAxis: { type: "value" },
      series: [{ type: "bar", data: counts, barCategoryGap: 0 }] });
    await withTimeout(p, 5000);
    out.histogram_ok = true;
    out.histogram_note = "bar series over bins counted in JS (no built-in histogram series)";
  } catch (e) { out.histogram_ok = false; out.histogram_error = String(e); }
  try {
    const data = [];
    F.z.forEach((row, j) => row.forEach((v, i) => data.push([i, j, v])));
    const ch = window.echarts.init(b); charts.push(ch);
    const p = rendered(ch);
    ch.setOption({ animation: false, xAxis: { type: "category", data: Array.from({ length: F.N }, (_, i) => i) },
      yAxis: { type: "category", data: Array.from({ length: F.N }, (_, i) => i) },
      visualMap: { min: -0.5, max: 1.5, calculable: false, inRange: { color: ["#440154", "#21918c", "#fde725"] }, show: false },
      series: [{ type: "heatmap", data, progressive: 0 }] });
    await withTimeout(p, 10000);
    out.heatmap_ok = true;
  } catch (e) { out.heatmap_ok = false; out.heatmap_error = String(e); }
  // contour: ECharts has no built-in contour series type (A8 rule: built-in series types only)
  out.contour_ok = false;
  out.contour_error = "no built-in contour series in ECharts 6";
  out.total_ms = performance.now() - t0;
  charts.forEach((ch) => ch.dispose());
  c.remove();
  return out;
}

async function fieldRuns(name, F) {
  const out = { runs: [] };
  try {
    if (name === "plotly" && !window.Plotly) await loadScript(LIBS.plotly.script);
    if (name === "echarts" && !window.echarts) await loadScript(LIBS.echarts.script);
  } catch (e) { out.notes = String(e.message || e); return out; }
  for (let r = 0; r < RUNS; r++) {
    say(`${name} field plots: run ${r + 1} of ${RUNS}`);
    out.runs.push(name === "plotly" ? await plotlyField(F) : await echartsField(F));
    await sleep(200);
  }
  out.notes = name === "echarts" ? "contour not available as a built-in series" : "histogram, heatmap and contour are built-in trace types";
  return out;
}

// ------------------------------------------------------------------ environment
function gpuRenderer() {
  try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl2") || c.getContext("webgl");
    if (!gl) return "no WebGL";
    const ext = gl.getExtension("WEBGL_debug_renderer_info");
    return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
  } catch (e) { return `error: ${e.message}`; }
}

async function manifestInfo() {
  const m = await (await fetch("/static/vendor/manifest.json", { cache: "no-store" })).json();
  const key = { "uPlot": "uplot", "Plotly.js": "plotly", "Apache ECharts": "echarts" };
  const out = {};
  for (const p of m.packages) if (key[p.name]) out[key[p.name]] = { version: p.version, bundle_bytes: p.bundle_bytes };
  return out;
}

window.runBench = async function runBench(opts = {}) {
  const libs = opts.libs || ["uplot", "plotly", "echarts"];
  const res = { date: new Date().toISOString(), user_agent: navigator.userAgent, gpu_renderer: gpuRenderer(),
    viewport: `${innerWidth}x${innerHeight}`, dpr: devicePixelRatio, plots: PLOTS, points: POINTS, runs: RUNS,
    method: "steps completed after every plot's own drawn signal plus the next animation frame, per second (bench.js header)",
    libs: {}, fields: {} };
  const manifest = await manifestInfo();
  const D = makeData();
  for (const name of libs) res.libs[name] = await lineRuns(name, D, manifest);
  const F = fieldData();
  for (const name of ["plotly", "echarts"]) if (libs.includes(name)) res.fields[name] = await fieldRuns(name, F);
  stage.replaceChildren();
  say("done");
  window.__benchResult = res;
  return res;
};
say("ready");
