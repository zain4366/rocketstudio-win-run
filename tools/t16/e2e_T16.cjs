#!/usr/bin/env node
// e2e_T16.cjs - T16 end-to-end run of the Monte Carlo page and the Flight page's uncertainty (UI_SPEC 5.13, 4 UX-C19; MC-01, MC-02,
// MC-03, MC-05, MC-08, UX-MC1, UX-MC2, UX-MC3, UX-C19, FLT-17, FLT-18; verify_T16 P2, U1). Playwright over CDP into the installed
// app's WebView2 window on the laptop (source "webview2"), or a local Chrome against the development sidecar in the cloud (source
// "chrome-cloud", which verify_T16 never counts). The rocket is our own: the starter rocket made dual-deployment (a drogue bay
// behind the nose), the bundled generic H motor, a three-level wind table; the Monte Carlo flies on the app's warm worker pool.
//
// Usage
//   node e2e_T16.cjs --cdp 9333 --out results/T16 --source webview2
//   node e2e_T16.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// Writes <out>/ui/e2e.json and >= 10 screenshots. Exit 0 when the run finished (verify_T16 judges), 2 when it could not run.
"use strict";
const fs = require("fs");
const os = require("os");
const path = require("path");

const args = {};
for (let i = 2; i < process.argv.length; i++) {
  const a = process.argv[i];
  if (a.startsWith("--")) {
    const next = process.argv[i + 1];
    if (next === undefined || next.startsWith("--")) args[a.slice(2)] = true;
    else { args[a.slice(2)] = next; i++; }
  }
}
const OUT = path.resolve(args.out || "results/T16");
const SOURCE = args.source || "unknown";
const RUNS = Number(args.runs || 100);           // the Quick preset (PLAN 8.9)
const W = 1536, H = 864;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HOME = os.homedir();
const homeOut = (x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~") : x);
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a.map(homeOut));
// deliberate refusals this run makes (a crossing field boundary): the sidecar answers 422
const EXPECTED = /422 \(Unprocessable/;

function loadPlaywright() {
  const tries = [process.env.PLAYWRIGHT_CORE, "playwright-core", "playwright"].filter(Boolean);
  for (const t of tries) {
    try { const m = require(t); if (m.chromium) return m; } catch (_) { /* next */ }
  }
  throw new Error(`playwright-core not found (tried ${tries.join(", ")}); set PLAYWRIGHT_CORE`);
}

async function getPage(pw) {
  const { chromium } = pw;
  if (args.cdp) {
    const endpoint = `http://127.0.0.1:${args.cdp}`;
    let browser = null;
    for (let k = 0; k < 60 && !browser; k++) {
      try { browser = await chromium.connectOverCDP(endpoint, { timeout: 5000 }); } catch (_) { await sleep(1000); }
    }
    if (!browser) throw new Error(`no CDP endpoint at ${endpoint}`);
    for (let k = 0; k < 120; k++) {
      for (const ctx of browser.contexts()) {
        for (const p of ctx.pages()) {
          const u = p.url();
          if (/^http:\/\/127\.0\.0\.1:\d+\//.test(u) && !u.includes("/auth")) return { page: p, close: async () => { /* leave the app running */ } };
        }
      }
      await sleep(500);
    }
    throw new Error("the app window never reached the sidecar page");
  }
  const browser = await chromium.launch({ executablePath: args.chrome, headless: true,
    args: ["--no-sandbox", "--disable-background-networking", "--disable-component-update", "--no-first-run"] });
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  await page.goto(args.url);
  return { page, close: () => browser.close() };
}

async function run(page) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, date: new Date().toISOString(), screenshots: [], coverage: {}, perf: {}, notes: [], runs: RUNS };
  const cov = (id, name, ok, detail) => {
    (R.coverage[id] = R.coverage[id] || []).push({ name, ok: !!ok, ...(detail !== undefined ? { detail } : {}) });
    if (!ok) log(`  FAILED ${id}: ${name}`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 300));
  };
  const ev = (fn, arg, ms = 600000) => {
    let t;
    return Promise.race([page.evaluate(fn, arg).finally(() => clearTimeout(t)),
      new Promise((_, rej) => { t = setTimeout(() => rej(new Error(`page call timed out after ${ms} ms: ${String(fn).replace(/\s+/g, " ").slice(0, 120)}`)), ms); })]);
  };
  let consoleErrors = [];
  const allErrors = [];
  page.on("console", (m) => { if (m.type() === "error") { consoleErrors.push(m.text()); allErrors.push(m.text()); } });
  page.on("pageerror", (e) => { consoleErrors.push(`pageerror: ${e.message}`); allErrors.push(`pageerror: ${e.message}`); });
  const requests = [];
  page.on("request", (r) => requests.push(r.url()));
  const cdp = await page.context().newCDPSession(page);
  const size = async (w, h) => { await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: false }); await sleep(400); };
  await size(W, H);
  const api = (method, p, body) => ev(async ([m, pp, b]) => {
    const r = await fetch(pp, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, p, body]);
  const nav = async (id) => {
    const ms = await ev(async (id) => {
      const t0 = performance.now();
      const shown = new Promise((r) => addEventListener("rs:pageshown", (e) => r(e.detail && e.detail.ms), { once: true }));
      location.hash = `#/${id}`;
      const m = await Promise.race([shown, new Promise((r) => setTimeout(() => r(null), 4000))]);
      return m == null ? performance.now() - t0 : m;
    }, id);
    await sleep(250);
    return ms;
  };
  const waitFor = async (fn, arg, ms = 60000, step = 150) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { const v = await ev(fn, arg); if (v) return v; await sleep(step); }
    return null;
  };
  const settle = async (ms = 600) => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(ms); };
  const setTheme = async (theme) => { await ev((t) => window.__rs.prefs.set({ theme: t }), theme); await sleep(500); };
  const shot = async (pageName, name, theme, w = W, h = H) => {
    await ev(() => { const a = document.activeElement; if (a && a.blur && !a.closest(".modal")) a.blur(); });
    await settle(800);
    const file = `T16_${pageName}_${name}_${theme}_${w}x${h}.png`;
    const png = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(png.data, "base64"));
    const overflow = await ev(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    R.screenshots.push({ page: pageName, name, theme, file, w, h, dpr: 1, console_errors: consoleErrors.filter((e) => !EXPECTED.test(e)), overflow_x: overflow });
    consoleErrors = [];
  };
  const both = async (pageName, name, prep) => { for (const th of ["dark", "light"]) { await setTheme(th); if (prep) await prep(); await shot(pageName, name, th); } await setTheme("dark"); };
  const mcState = async () => (await api("GET", "/v1/mc/state")).body;
  const setTab = async (i) => { await ev((k) => window.__mc.frame.setTab(k), i); await settle(500); };
  const sheet = (tab) => `.page[data-page-id="monte-carlo"] .sheet[data-tab="${tab}"]`;
  const finished = (ms = 900000) => waitFor(() => window.__mc && window.__mc.state.job && window.__mc.state.job.finished && window.__mc.state.st
    && !window.__mc.state.st.job, null, ms, 400);
  // start a run from the page and wait until the page holds the new job (run() assigns it when the sidecar has answered)
  const startRun = async (resume) => {
    const prev = await ev(() => (window.__mc.state.job ? window.__mc.state.job.id : null));
    await ev((r) => { window.__mc.run(r); }, resume);
    await waitFor((p) => window.__mc.state.job && window.__mc.state.job.id && window.__mc.state.job.id !== p, prev, 30000, 100);
  };

  // ---------------------------------------------------------------- start: app ready, Full mode, an empty project
  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(3500);
  await api("POST", "/v1/project/new", { name: "T16 e2e" });
  await api("POST", "/v1/project/settings", { mode: "full" });
  await ev(() => window.__rs.project.refresh());
  await setTheme("dark");

  // ---------------------------------------------------------------- P2 page switch (UX-PF1)
  await nav("home");
  const first = await nav("monte-carlo");
  const later = [];
  for (let k = 0; k < 4; k++) { await nav("home"); later.push(await nav("monte-carlo")); }
  R.perf.page_switch = { first_ms: first, later_ms: later };
  log(`page switch: first ${first && first.toFixed(1)} ms, later ${later.map((x) => x.toFixed(1)).join(", ")}`);
  cov("UX-MC1", "empty state without a rocket says what to do", await ev((s) => !!document.querySelector(`${s} .empty`), sheet("Landing")));

  // ---------------------------------------------------------------- the rocket: starter + drogue bay, main at 150 m, generic H, wind
  let st = (await api("POST", "/v1/design/new", { kind: "starter" })).body;
  st = (await api("POST", "/v1/design/motor", { mount_id: st.mounts[0].id, key: "generic:generic-h" })).body;
  const sid = st.design.rocket.children[0].id;
  const main = st.design.rocket.children[0].children.flatMap((c) => c.children || []).find((c) => c.type === "parachute");
  const bay = (await api("POST", "/v1/design/edit", { command: { op: "add", type: "body_tube", parent: sid, index: 1,
    fields: { name: "Drogue bay", outer_radius_m: 0.0275, length_m: 0.3, thickness_m: 0.001 } } })).body;
  await api("POST", "/v1/design/edit", { command: { op: "add", type: "parachute", parent: bay.info.id, fields: { name: "Drogue", diameter_m: 0.3,
    deploy: { event: "apogee", altitude_m: 0, delay_s: 0 } } } });
  await api("POST", "/v1/design/edit", { commands: [{ op: "set", id: main.id, path: "name", value: "Main" }, { op: "set", id: main.id, path: "diameter_m", value: 0.9 },
    { op: "set", id: main.id, path: "deploy", value: { event: "altitude", altitude_m: 150, delay_s: 0 } }] });
  await api("POST", "/v1/flight/environment", { inputs: { site: { elevation_m: 300, latitude_deg: 40.0, longitude_deg: -105.0 }, rail: { length_m: 2.0, inclination_deg: 87.0, heading_deg: 0.0 },
    wind: { levels: [{ height_agl_m: 0, speed_m_s: 3, from_deg: 270 }, { height_agl_m: 300, speed_m_s: 6, from_deg: 260 }, { height_agl_m: 1000, speed_m_s: 10, from_deg: 250 }] } } });
  await ev(() => window.__rs.project.refresh());
  await nav("monte-carlo");
  await ev(() => window.__mc.reload());
  await settle(400);

  // ---------------------------------------------------------------- UX-MC1 / MC-01 the stochastic-input table
  cov("UX-MC1", "left cards: Runs, Stochastic inputs, Launch field", await ev(() => ["mc-runs-card", "mc-table-card", "mc-field-card"].every((i) => !!document.getElementById(i))));
  const rows = await ev(() => [...document.querySelectorAll(".mc-prow")].map((r) => ({ id: r.dataset.param, on: r.dataset.on,
    dist: (r.querySelector("select.mc-dist") || {}).value, nominal: (r.querySelector(".mc-nominal") || {}).textContent })));
  const want = ["wind_speed", "wind_direction", "thrust_scale", "burn_time", "drag_scale", "structure_mass", "structure_cg", "rail_inclination", "rail_heading", "fin_cant", "chute_cd", "chute_delay"];
  cov("MC-01", "every parameter of MC-01 in the table (wind speed and direction, thrust, burn time, drag, mass, CG, rail inclination and heading, fin cant, parachute Cd and delay)",
    want.every((k) => rows.some((r) => r.id === k)), rows.map((r) => r.id));
  cov("UX-MC1", "table: on/off, distribution and spread for each parameter (defaults on)", rows.every((r) => ["normal", "uniform", "custom"].includes(r.dist))
    && rows.filter((r) => r.on === "1").length >= 10, rows.slice(0, 3));
  // edits through the page: drag sigma 8 %, wind per layer, fin cant on, burn time uniform, a custom thrust table, Quick preset
  // the table re-renders after each stored edit: wait for the field to exist before setting it
  const setVal = async (sel, v, evt = "change") => {
    if (!(await waitFor((s) => !!document.querySelector(s), sel, 15000))) throw new Error(`${sel} never appeared`);
    return ev(([s, x, e]) => { const i = document.querySelector(s); i.value = String(x); i.dispatchEvent(new Event(e)); }, [sel, v, evt]);
  };
  await setVal("#mc-p-drag_scale-spread", 8);
  await waitFor(() => ((window.__mc.state.st.inputs || {}).parameters || {}).drag_scale && window.__mc.state.st.inputs.parameters.drag_scale.sd === 0.08, null, 10000);
  await setVal("#mc-p-wind_speed-mode", "per_layer");
  await waitFor(() => (((window.__mc.state.st.inputs || {}).parameters || {}).wind_speed || {}).mode === "per_layer", null, 10000);
  await ev(() => { const c = document.getElementById("mc-p-fin_cant-on"); c.checked = true; c.dispatchEvent(new Event("change")); });
  await waitFor(() => (((window.__mc.state.st.inputs || {}).parameters || {}).fin_cant || {}).on === true, null, 10000);
  await setVal("#mc-p-burn_time-dist", "uniform");
  await waitFor(() => (((window.__mc.state.st.inputs || {}).parameters || {}).burn_time || {}).dist === "uniform", null, 10000);
  await setVal("#mc-p-thrust_scale-dist", "custom");
  await waitFor(() => (((window.__mc.state.st.inputs || {}).parameters || {}).thrust_scale || {}).dist === "custom", null, 10000);
  await setVal("#mc-p-thrust_scale-values", "0.97, 1.0, 1.03");
  await setVal("#mc-p-thrust_scale-weights", "1, 2, 1");
  await waitFor(() => { const p = (((window.__mc.state.st.inputs || {}).parameters || {}).thrust_scale || {}); return p.values && p.values.length === 3 && p.weights && p.weights[1] === 2; }, null, 10000);
  const inp = (await mcState()).inputs.parameters;
  cov("MC-01", "normal, uniform and custom distributions set from the table (stored as given)", inp.drag_scale.sd === 0.08 && inp.burn_time.dist === "uniform"
    && inp.thrust_scale.dist === "custom" && inp.thrust_scale.values.join() === "0.97,1,1.03" && inp.wind_speed.mode === "per_layer" && inp.fin_cant.on === true, inp);
  await ev(() => document.querySelector('#mc-preset button[data-value="quick"]').click());
  await waitFor((n) => window.__mc.state.st.resolved.runs === n, RUNS === 100 ? 100 : RUNS, 10000);
  if (RUNS !== 100) await api("POST", "/v1/mc/inputs", { inputs: { ...(await mcState()).inputs, runs: RUNS } });
  await ev(() => window.__mc.reload());
  const S0 = await mcState();
  cov("MC-02", "run-count presets: quick 100, default 500, full 1000 (PLAN 8.9); seed 42 by default", S0.presets.quick === 100 && S0.presets.default === 500
    && S0.presets.full === 1000 && S0.resolved.seed === 42 && S0.resolved.runs === RUNS, { presets: S0.presets, seed: S0.resolved.seed });
  cov("MC-02", "the pool defaults to the physical cores' number of workers", S0.pool.physical_cores >= 1, S0.pool);
  await both("mc", "inputs", async () => { await ev(() => { const c = document.getElementById("mc-table-card"); if (c) c.scrollIntoView(); }); await settle(300); });

  // ---------------------------------------------------------------- UX-MC2 run, live points, cancel keeps the finished runs
  await startRun(false);
  const live = await waitFor(() => { const s = window.__mc.state; return s.liveInfo && s.job && s.liveInfo.job_id === s.job.id && s.liveInfo.state === "running"
    && s.liveInfo.done >= 12 && s.live.length >= 8 && document.getElementById("mc-progress-bar") ? s.liveInfo : null; }, null, 600000, 250);
  cov("UX-MC2", "while running: progress with runs done and total, ETA, live landing points on the map", !!live && live.total === RUNS && live.eta_s !== undefined
    && await ev(() => /of \d+ runs/.test(document.querySelector("#mc-progress-bar .progress-msg").textContent) && /ETA/.test(document.querySelector("#mc-progress-bar").textContent)), live);
  await shot("mc", "running", "dark");
  await ev(() => document.querySelector("#mc-progress-bar button").click());
  await finished();
  let S1 = await mcState();
  const kept = S1.result && S1.result.runs_done;
  cov("MC-02", "Cancel keeps the finished runs and says the result is incomplete", S1.result && S1.result.cancelled && !S1.result.complete && kept >= 10 && kept < RUNS
    && await ev(() => /Resume/.test(document.querySelector('.page[data-page-id="monte-carlo"]').textContent)), { kept, complete: S1.result && S1.result.complete });
  // after a cancel the progress bar goes and the banner says what was kept (it once stayed at "running")
  await waitFor(() => !document.getElementById("mc-progress-bar") && /Cancelled: \d+ of \d+ runs are kept/.test(document.getElementById("mc-progress").textContent), null, 10000);
  cov("UX-MC2", "after Cancel: no progress bar; a banner says how many runs are kept, with Resume", await ev(() => !document.getElementById("mc-progress-bar")
    && /Cancelled: \d+ of \d+ runs are kept/.test(document.getElementById("mc-progress").textContent)), await ev(() => document.getElementById("mc-progress").textContent.slice(0, 120)));
  await ev(() => document.querySelector(".page-scroll, .sheet:not([hidden])") && document.getElementById("mc-progress").scrollIntoView({ block: "start" }));
  const counts = await ev(() => {
    const num = (e) => (e ? Number((e.textContent.match(/(\d+) warning/) || [])[1]) : null);
    return { header: num(document.querySelector('.page[data-page-id="monte-carlo"] .badge-btn[aria-label*="warning"]')),
             bar: num(document.querySelector("#statusbar .badge-btn[aria-label*='warning']") || document.querySelector("#statusbar .badge")) };
  });
  cov("UX-MC2", "the status bar counts the page header's warnings (an incomplete result has one)", counts.header >= 1 && counts.bar === counts.header, counts);
  await shot("mc", "cancelled", "dark");
  await startRun(true);
  await finished();
  S1 = await mcState();
  const r = S1.result;
  cov("MC-02", "Resume flies only the missing runs; the result is complete", r && r.complete && r.runs_done === RUNS && r.timing.reused_runs === kept, r && r.timing);
  log(`Monte Carlo: ${r.runs_ok} runs ok, ${r.timing.reused_runs} reused, ${r.timing.wall_s && r.timing.wall_s.toFixed(1)} s on ${r.timing.workers} workers`);
  const nominal = await ev(() => [...document.querySelectorAll(".mc-prow")].map((x) => ({ id: x.dataset.param, nominal: (x.querySelector(".mc-nominal") || {}).textContent })));
  cov("UX-MC1", "the table shows each parameter's nominal value from the solved project", /m\/s at/.test((nominal.find((x) => x.id === "wind_speed") || {}).nominal || "")
    && /N s/.test((nominal.find((x) => x.id === "thrust_scale") || {}).nominal || "") && /kg/.test((nominal.find((x) => x.id === "structure_mass") || {}).nominal || ""), nominal.slice(0, 6));

  // ---------------------------------------------------------------- UX-MC3 / MC-03 landing map, ellipses, KPIs equal the result
  await setTab(0);
  await waitFor(() => !!document.querySelector("#mc-map[data-painted]"), null, 15000);
  const mapLab = await ev(() => document.querySelector("#mc-map canvas").getAttribute("aria-label"));
  cov("UX-MC3", "landing map: the runs' landing points, ellipses, nominal track on the offline grid", new RegExp(`${r.runs_ok} landing points`).test(mapLab) && /3σ ellipse/.test(mapLab)
    && /range rings every/.test(mapLab) && S1.ground.background === null && r.nominal.track.length > 2, mapLab);
  cov("FLT-17", "failure-mode impact points on the same map", /failure-mode impact points/.test(mapLab) && r.nominal.failure.length >= 4
    && r.nominal.failure.every((m) => m.impact_6dof_m), r.nominal.failure.map((m) => m.title));
  const ell = await ev(() => [...document.querySelectorAll("#mc-ellipses tbody tr[aria-rowindex]")].length);
  cov("MC-03", "1σ, 2σ, 95 % and 3σ ellipses (PLAN 8.9 radii 1, 2, 2.4477, 3)", ell === 4 && r.landing.ellipses.map((e) => e.r).join() === "1,2,3,2.4477", ell);
  const kp = await ev(() => Object.fromEntries(["runs", "apogee", "apogee-sd", "e95", "landing"].map((k) => {
    const el = document.getElementById(`mc-kpi-${k}`);
    const n = el && el.querySelector(".num");
    return [k, n ? n.dataset.si : null];
  })));
  const eq = (a, b) => a !== null && a !== undefined && b !== null && b !== undefined && Number(a) === Number(b);
  const e95 = r.landing.ellipses.find((e) => e.key === "95");
  const nums = { runs: eq(kp.runs, r.runs_ok), apogee: eq(kp.apogee, r.stats.apogee_agl_m.mean), apogee_sd: eq(kp["apogee-sd"], r.stats.apogee_agl_m.sd),
    e95: eq(kp.e95, e95.semi_major_m), landing: eq(kp.landing, r.stats.landing_distance_m.mean) };
  await both("mc", "landing", async () => { await setTab(0); await settle(400); });
  // the map's "Landing points" extent: the grid is sized to the cluster (rings shrink), the layers are the same
  const ringsAll = Number((mapLab.match(/range rings every ([\d.]+) m/) || [])[1]);
  await ev(() => document.querySelector('#mc-map-fit [data-value="landing"]').click());
  await waitFor(() => /range rings every/.test(document.querySelector("#mc-map canvas").getAttribute("aria-label")), null, 5000);
  await settle(300);
  const mapZoom = await ev(() => document.querySelector("#mc-map canvas").getAttribute("aria-label"));
  const ringsZoom = Number((mapZoom.match(/range rings every ([\d.]+) m/) || [])[1]);
  cov("UX-MC3", "map extent 'Landing points' sizes the grid to the runs' cluster", ringsZoom > 0 && ringsZoom < ringsAll && new RegExp(`${r.runs_ok} landing points`).test(mapZoom), { ringsAll, ringsZoom });
  await ev(() => document.getElementById("mc-map").scrollIntoView({ block: "center" }));
  await settle(200);
  await shot("mc", "landing_zoom", "dark");
  await ev(() => document.querySelector('#mc-map-fit [data-value="all"]').click());
  await settle(200);

  // ---------------------------------------------------------------- MC-03 distributions and the statistics table
  await setTab(1);
  await waitFor(() => document.querySelectorAll(".mc-hist[data-painted]").length >= 4, null, 15000);
  const hists = await ev(() => [...document.querySelectorAll(".mc-hist canvas")].map((c) => c.getAttribute("aria-label")));
  cov("MC-03", "histograms of apogee, max Mach and rail-exit speed (and landing distance) with mean and percentiles", hists.length === 4
    && /Apogee/.test(hists[0]) && /Max Mach/.test(hists[1]) && /Rail-exit speed/.test(hists[2]) && hists.every((x) => /mean/.test(x)), hists);
  const statRows = await ev(() => [...document.querySelectorAll("#mc-stats tbody tr[aria-rowindex]")].length);
  cov("MC-03", "statistics table: every output with mean, σ, min, max, p5, p50, p95", statRows === Object.keys(r.stats).length
    && await ev(() => ["Mean", "σ", "Min", "Max", "p5", "p50", "p95"].every((t) => [...document.querySelectorAll("#mc-stats thead th")].some((th) => th.textContent.includes(t)))), statRows);
  const tableCells = await ev(() => { const t = document.getElementById("mc-stats"); return t && t.tableData ? t.tableData : null; });
  nums.stats_rows = statRows === Object.keys(r.stats).length;
  await both("mc", "distributions", async () => { await setTab(1); await settle(400); });

  // ---------------------------------------------------------------- MC-08 convergence
  await setTab(2);
  await waitFor(() => !!document.querySelector("#mc-conv-a canvas") && !!document.querySelector("#mc-conv-sd canvas"), null, 15000);
  // the plots must actually draw: a finite y-range on every convergence plot (a NaN gap once left them blank)
  await waitFor(() => ["mc-conv-a", "mc-conv-sd", "mc-conv-d"].every((k) => { const e = document.getElementById(k); const u = e && e.handle && e.handle.state.u;
    return u && u.scales.y && Number.isFinite(u.scales.y.min) && Number.isFinite(u.scales.y.max) && u.scales.y.max > u.scales.y.min; }), null, 15000).catch(() => {});
  const yr = await ev(() => ["mc-conv-a", "mc-conv-sd", "mc-conv-d"].map((k) => { const e = document.getElementById(k); const u = e && e.handle && e.handle.state.u;
    return u && u.scales.y ? [u.scales.y.min, u.scales.y.max] : null; }));
  cov("MC-08", "every convergence plot has a finite y-range (lines drawn)", yr.every((q) => q && Number.isFinite(q[0]) && Number.isFinite(q[1]) && q[1] > q[0]), yr);
  const c = r.convergence;
  cov("MC-08", "convergence: mean (with standard error) and σ of apogee and landing distance against N", c.n.length === r.runs_ok && c.apogee_mean[c.n.length - 1] === r.stats.apogee_agl_m.mean
    && c.distance_sd[c.n.length - 1] === r.stats.landing_distance_m.sd && await ev(() => document.querySelectorAll('.sheet[data-tab="Convergence"] figure.plot').length === 3), { n: c.n.length });
  await both("mc", "convergence", async () => { await setTab(2); await settle(500); });

  // ---------------------------------------------------------------- runs table and sensitivity (T21)
  await setTab(3);
  await waitFor(() => !!document.querySelector("#mc-runs-table tbody tr[aria-rowindex]"), null, 15000);
  const nRuns = await ev(() => (window.__mc.state.runs || {}).n);
  cov("MC-03", "runs table: every run with its seed, status, outputs and draws (CSV export)", nRuns === RUNS
    && await ev(() => /Seed/.test(document.querySelector("#mc-runs-table thead").textContent) && /Wind speed/.test(document.querySelector("#mc-runs-table thead").textContent)), nRuns);
  await shot("mc", "runs", "dark");
  await setTab(4);
  // T21 built the sheet: before a sensitivity run it says what to do, what it costs, and has the button for it
  const sens = await ev((s) => { const e = document.querySelector(s), b = e.querySelector("#mc-sens-run"), c = e.querySelector("#mc-sens-cost"), t = e.querySelector(".empty");
    return { button: !!b && !b.disabled && !!b.offsetParent, cost: c && c.textContent, says: t && t.textContent }; }, sheet("Sensitivity"));
  cov("UX-MC1", "Sensitivity before its run: what to do, how many flights, and the button", sens.button && /\d+ flights/.test(sens.cost || "") && /Run the sensitivity/.test(sens.says || ""), sens);

  // ---------------------------------------------------------------- MC-05 launch field drawn on the map, checked when read, stales nothing
  await setTab(0);
  await ev(() => document.getElementById("mc-field-draw").click());
  await waitFor(() => window.__mc.state.draft !== null && !!document.querySelector("#mc-map.fl-pick"), null, 10000);
  const canvas = page.locator("#mc-map canvas");
  await canvas.scrollIntoViewIfNeeded();
  const box = await canvas.boundingBox();
  for (const [fx, fy] of [[0.08, 0.08], [0.92, 0.08], [0.92, 0.92], [0.08, 0.92]]) {
    await canvas.click({ position: { x: fx * box.width, y: fy * box.height } });
    await sleep(150);
  }
  await ev(() => document.getElementById("mc-field-done").click());
  await waitFor(() => window.__mc.state.st.field.boundary && window.__mc.state.st.field.boundary.length === 4, null, 10000);
  let S2 = await mcState();
  cov("MC-05", "field drawn by clicking its corners on the map; the 3σ ellipse fits: pass", S2.field.boundary.length === 4 && S2.field.check.verdict === "pass"
    && S2.field.check.ellipses.every((e) => e.fits), S2.field.check);
  cov("MC-05", "changing the field stales nothing (checked when read)", S2.status === "solved", S2.status);
  await both("mc", "field", async () => { await setTab(0); await ev(() => { const c = document.getElementById("mc-field-card"); if (c) c.scrollIntoView(); }); await settle(400); });
  const [mx, my] = r.landing.mean;
  const e3 = r.landing.ellipses.find((e) => e.key === "3sigma");
  const half = e3.semi_minor_m * 0.5;
  await api("POST", "/v1/mc/field", { boundary: [[mx - half, my - half], [mx + half, my - half], [mx + half, my + half], [mx - half, my + half]] });
  await ev(() => window.__mc.reload());
  S2 = await mcState();
  const vShown = await ev(() => (document.querySelector("#mc-field-verdict .badge") || {}).dataset);
  cov("MC-05", "a field smaller than the 3σ ellipse: warn, with how far it crosses", S2.field.check.verdict === "warn" && /does not fit/.test(S2.field.check.why) && vShown && vShown.verdict === "warn", S2.field.check.why);
  const bad = await api("POST", "/v1/mc/field", { boundary: [[0, 0], [100, 100], [100, 0], [0, 100]] });
  cov("MC-05", "a crossing boundary is refused with why", bad.status === 422 && bad.body.code === "BAD_FIELD", bad.body);
  await api("POST", "/v1/mc/field", { boundary: null });

  // ---------------------------------------------------------------- FLT-18 the 3σ apogee against the ceiling, with no new solve
  await nav("flight");
  await ev(() => window.__flight.reload());
  let F = (await api("GET", "/v1/flight/state")).body;
  const a3 = r.stats.apogee_agl_m.mean + 3 * r.stats.apogee_agl_m.sd;
  const ceil = Math.round((F.result.summary.apogee_agl_m + a3) / 2);
  const env = (await api("GET", "/v1/project/module/environment")).body.inputs;
  await api("POST", "/v1/flight/environment", { inputs: { ...env, site: { ...(env.site || {}), ceiling_agl_m: ceil } } });
  await ev(() => window.__flight.reload());
  F = (await api("GET", "/v1/flight/state")).body;
  cov("FLT-18", "Monte Carlo 3σ apogee (mean + 3σ) checked against the ceiling: warn above it, the nominal still passes, no new solve", F.ceiling.mc_3sigma_m === a3
    && F.ceiling.mc_verdict === "warn" && F.ceiling.nominal_verdict === "pass" && F.ceiling.verdict === "warn" && F.status === "solved", F.ceiling);
  const mcLine = await ev(() => (document.getElementById("fl-ceiling-mc") || {}).textContent || "");
  cov("FLT-18", "the Flight page shows the 3σ line with its verdict (no longer n/a)", /mean/.test(mcLine) && /above the site ceiling/.test(mcLine), mcLine);
  await api("POST", "/v1/flight/environment", { inputs: env });

  // ---------------------------------------------------------------- UX-C19 ± 1σ on the Flight cards, hover histogram; hidden when stale
  await ev(() => window.__flight.reload());
  await ev(() => window.__flight.frame.setTab(0));
  await settle(500);
  F = (await api("GET", "/v1/flight/state")).body;
  const sig = await ev(() => Object.fromEntries(["apogee", "vmax", "accel", "rail", "margin", "maxq", "landing", "descent", "time"].map((k) => {
    const el = document.getElementById(`fl-kpi-${k}`);
    const s = el && el.querySelector(".kpi-sigma");
    return [k, el ? { shown: s && !s.hidden, sigma: el.dataset.sigma ? Number(el.dataset.sigma) : null, text: s ? s.textContent : "" } : null];
  })));
  const map = { apogee: "apogee_agl_m", vmax: "max_speed_m_s", accel: "max_acceleration_m_s2", rail: "rail_exit_speed_m_s", margin: "min_stability_margin_cal",
    maxq: "max_q_Pa", landing: "landing_distance_m", descent: "main_descent_m_s", time: "flight_time_s" };
  const sigOk = Object.entries(map).filter(([k, q]) => r.stats[q] && r.stats[q].sd !== null).every(([k, q]) => sig[k] && sig[k].shown && sig[k].sigma === r.stats[q].sd && /±/.test(sig[k].text));
  nums.card_sigmas = sigOk;
  cov("UX-C19", "Flight cards show ± 1σ equal to the Monte Carlo's σ when its result is fresh", sigOk && F.mc.fresh, sig);
  await ev(() => { const t = document.querySelector("#fl-kpi-apogee .kpi-sigma-text"); t.dispatchEvent(new Event("mouseenter")); t.dispatchEvent(new Event("focus")); });
  const tip = await waitFor(() => { const svg = document.querySelector(".tooltip svg.kpi-hist, [role=tooltip] svg.kpi-hist, svg.kpi-hist"); return svg ? svg.getAttribute("aria-label") : null; }, null, 5000);
  cov("UX-C19", "a tiny histogram of the runs on hover", !!tip && new RegExp(`${r.runs_ok} runs`).test(tip), tip);
  await both("flight", "summary_sigma", async () => { await ev(() => window.__flight.frame.setTab(0)); await ev(() => { const t = document.querySelector("#fl-kpi-apogee .kpi-sigma-text"); if (t) { t.dispatchEvent(new Event("mouseenter")); t.dispatchEvent(new Event("focus")); } }); await settle(500); });
  await api("POST", "/v1/flight/inputs", { inputs: { ...(F.inputs || {}), sensors: { noise_sd_Pa: 25.0 } } });
  await ev(() => window.__rs.project.refresh());
  await ev(() => window.__flight.reload());
  await settle(400);
  F = (await api("GET", "/v1/flight/state")).body;
  const hidden = await ev(() => ["apogee", "vmax", "landing"].every((k) => { const s = document.querySelector(`#fl-kpi-${k} .kpi-sigma`); return s && s.hidden && !document.querySelector(`#fl-kpi-${k}`).dataset.sigma; }));
  cov("UX-C19", "a flight input change stales the Monte Carlo: the ± 1σ are hidden (not dimmed)", F.mc.fresh === false && hidden && F.ceiling.mc_3sigma.startsWith("n/a"), { fresh: F.mc.fresh, hidden });
  const S3 = await mcState();
  cov("UX-MC3", "the Monte Carlo page says Stale and why", S3.status === "stale" && S3.why_stale.length > 0, S3.why_stale);
  await api("POST", "/v1/project/undo", {});
  await ev(() => window.__rs.project.refresh());
  F = (await api("GET", "/v1/flight/state")).body;
  cov("UX-C19", "undo: the Monte Carlo is fresh again and the ± 1σ return", F.mc.fresh === true, F.mc.fresh);

  // ---------------------------------------------------------------- 1280 x 720 and finish
  await nav("monte-carlo");
  await size(1280, 720);
  await setTab(0);
  cov("UX-C19", "the Flight card's hover histogram does not outlive its card (page switch, re-render)", await ev(() => !document.querySelector(".tooltip svg.kpi-hist")), null);
  await shot("mc", "landing", "dark", 1280, 720);
  await size(W, H);
  R.numbers = { equal: Object.values(nums).every(Boolean), checked: nums, mismatch: Object.keys(nums).filter((k) => !nums[k]) };
  cov("MC-03", "numbers on the page equal the result (runs, apogee mean and σ, 95 % ellipse, landing distance, statistics rows, card sigmas)", R.numbers.equal, R.numbers);
  await api("POST", "/v1/project/new", { name: "Untitled" });
  await ev(() => window.__rs.project.refresh());
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext.length, external_urls: ext.slice(0, 5) };
  cov("UX-MC3", "no request left the sidecar's origin during the page run (no tiles, no fonts, no CDNs)", ext.length === 0, R.requests);
  return R;
}

const closeSoon = (h) => Promise.race([h.close(), sleep(15000)]);

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page);
    fs.writeFileSync(path.join(OUT, "ui", "e2e.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.coverage).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T16: ${R.screenshots.length} screenshots, ${Object.values(R.coverage).flat().length} assertions, ${fails.length} failed; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await closeSoon(handle);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T16: could not run: ${homeOut(String(e.stack || e))}`);
    try { if (handle) await closeSoon(handle); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
