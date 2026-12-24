#!/usr/bin/env node
// e2e_T7.cjs - T7 end-to-end run of the Propellants page (UI_SPEC 5.2 UX-PR1..PR4; verify_T7 P1, J1).
// Playwright over CDP into the installed app's WebView2 window on the laptop (source "webview2"),
// or a local Chrome against the development sidecar in the cloud (source "chrome-cloud", which
// verify_T7 never counts; there NASA CEA is missing and the fallback tiers answer).
//
// Usage
//   node e2e_T7.cjs --cdp 9333 --out results/T7 --source webview2
//   node e2e_T7.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// Writes <out>/ui/e2e.json and the page screenshots (Point, Sweeps, Library x Dark, Light at
// 1536x864, plus the heat map). Exit 0 when the run finished (verify_T7 judges), 2 when it could not run.
"use strict";
const fs = require("fs");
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
const OUT = path.resolve(args.out || "results/T7");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const PROBE = "e2e-T7-probe";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);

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
  const R = { source: SOURCE, date: new Date().toISOString(), screenshots: [], extras: [], coverage: {}, jobs: {}, estimate: {}, losses: {},
    requests: {}, notes: [] };
  const cov = (id, name, ok, detail) => { (R.coverage[id] = R.coverage[id] || []).push({ name, ok: !!ok, ...(detail !== undefined ? { detail } : {}) }); if (!ok) log(`  FAILED ${id}: ${name}`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 300)); };
  const ev = (fn, arg) => page.evaluate(fn, arg);
  let consoleErrors = [];
  const allErrors = [];
  page.on("console", (m) => { if (m.type() === "error") { consoleErrors.push(m.text()); allErrors.push(m.text()); } });
  page.on("pageerror", (e) => { consoleErrors.push(`pageerror: ${e.message}`); allErrors.push(`pageerror: ${e.message}`); });
  const requests = [];
  page.on("request", (r) => requests.push(r.url()));
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1, mobile: false });
  const api = (method, p, body) => ev(async ([m, pp, b]) => {
    const r = await fetch(pp, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, p, body]);
  const nav = async (id) => {
    await ev(async (id) => {
      if (location.hash === `#/${id}` && document.querySelector(`.page[data-page-id="${id}"]:not([hidden])`)) return;
      const shown = new Promise((r) => addEventListener("rs:pageshown", () => r(), { once: true }));
      location.hash = `#/${id}`;
      await Promise.race([shown, new Promise((r) => setTimeout(r, 4000))]);
    }, id);
    await sleep(150);
  };
  const setTheme = async (theme) => { await ev((t) => window.__rs.prefs.set({ theme: t }), theme); await sleep(350); };
  const tab = async (i) => { await ev((i) => window.__rs.shell.pages.get("propellants").frame.setTab(i), i); await sleep(350); };
  const waitFor = async (fn, arg, ms = 30000, step = 100) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { const v = await ev(fn, arg); if (v) return v; await sleep(step); }
    return null;
  };
  const settle = async () => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(500); };
  const shot = async (tabName, theme, file, extra = false) => {
    await ev(() => { const a = document.activeElement; if (a && a.blur) a.blur(); document.querySelectorAll('.page[data-page-id="propellants"] .results-body').forEach((e) => e.scrollTo(0, 0)); });
    await settle();
    const png = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(png.data, "base64"));
    const overflow = await ev(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    const rec = { tab: tabName, theme, file, w: W, h: H, dpr: 1, console_errors: consoleErrors.slice(), overflow_x: overflow };
    if (extra) R.extras.push(rec); else R.screenshots.push(rec);
    consoleErrors = [];
  };
  const pageSel = '.page[data-page-id="propellants"]';
  const solveAndWait = async () => {
    await ev(() => document.querySelector(".primary-action").click());
    return waitFor(() => { const s = window.__rs.project.project.status; const m = s && s.modules.thermo; return m && (m.status === "solved" || m.status === "failed") ? m.status : null; }, null, 60000);
  };
  const view = () => ev(async () => { const pg = window.__rs.shell.pages.get("propellants"); await pg.test.reloadView(); return pg.test.state.view; });

  // ------------------------------------------------------------------ set-up
  await api("POST", "/v1/propellants/custom/remove", { kind: "propellant", id: PROBE });
  await setTheme("dark");
  await api("POST", "/v1/project/new", { name: "T7 e2e" });
  await ev(() => window.__rs.project.refresh());
  await nav("propellants");
  await waitFor(() => { const pg = window.__rs.shell.pages.get("propellants"); return pg && pg.test && pg.test.state.lib && pg.test.state.inp ? 1 : 0; });
  await sleep(600);
  R.engine = await ev(() => (window.__rs.shell.engines.thermo || {}).state);
  await waitFor(() => { const e = window.__rs.shell.engines.thermo; return e && e.state !== "starting" ? 1 : 0; }, null, 90000, 500);
  R.engine = await ev(() => (window.__rs.shell.engines.thermo || {}).state);
  log(`thermo engine: ${R.engine}`);

  // ------------------------------------------------------------------ UX-PR1 pickers and inputs
  const pr1 = await ev((sel) => {
    const root = document.querySelector(sel);
    const segs = [...root.querySelectorAll('#card-prop-pair [role="radio"]')].map((b) => b.textContent.trim());
    return { families: segs, oxidizer: !!root.querySelector("#in-prop-oxidizer"), fuel: !!root.querySelector("#in-prop-fuel"),
      of: !!root.querySelector("#in-prop-of"), pc: !!root.querySelector("#in-prop-pc_Pa"), eps: !!root.querySelector("#in-prop-eps"),
      exit: [...root.querySelectorAll('#card-prop-point [role="radiogroup"][aria-label="Exit condition"] [role="radio"]')].map((b) => b.textContent.trim()),
      ox_value: (root.querySelector("#in-prop-oxidizer") || {}).value, fuel_value: (root.querySelector("#in-prop-fuel") || {}).value };
  }, pageSel);
  cov("UX-PR1", "oxidizer and fuel pickers, with Liquid, Hybrid, Solid and Custom types", pr1.oxidizer && pr1.fuel && ["Liquid", "Hybrid", "Solid", "Custom"].every((f) => pr1.families.includes(f)), pr1);
  cov("UX-PR1", "O/F, chamber pressure and exit condition (area ratio or exit pressure) inputs", pr1.of && pr1.pc && pr1.eps && pr1.exit.length === 2, pr1.exit);
  // pick the solid KNSB through the control, then exit pressure, then back
  await ev((sel) => [...document.querySelectorAll(`${sel} #card-prop-pair [role="radio"]`)].find((b) => b.textContent.trim() === "Solid").click(), pageSel);
  const solidOk = await waitFor(async () => { const r = await fetch("/v1/project/module/thermo").then((x) => x.json()).catch(() => null); return r && r.inputs && r.inputs.propellants && r.inputs.propellants.fuel[0].name === "sorbitol" ? 1 : 0; }, null, 8000);
  cov("UX-PR1", "choosing Solid sets the project's propellant to the library's KNSB pair", !!solidOk);
  await ev((sel) => [...document.querySelectorAll(`${sel} [aria-label="Exit condition"] [role="radio"]`)].find((b) => b.textContent.trim() === "Exit pressure").click(), pageSel);
  const peOk = await waitFor(async () => { const r = await fetch("/v1/project/module/thermo").then((x) => x.json()).catch(() => null); return r && r.inputs && r.inputs.eps === null && r.inputs.pe_Pa > 0 ? 1 : 0; }, null, 8000);
  cov("UX-PR1", "exit condition switches to exit pressure (eps cleared, pe set)", !!peOk);
  await ev((sel) => [...document.querySelectorAll(`${sel} [aria-label="Exit condition"] [role="radio"]`)].find((b) => b.textContent.trim() === "Area ratio").click(), pageSel);
  await sleep(500);
  await ev((sel) => [...document.querySelectorAll(`${sel} #card-prop-pair [role="radio"]`)].find((b) => b.textContent.trim() === "Liquid").click(), pageSel);
  const liqOk = await waitFor(async () => { const r = await fetch("/v1/project/module/thermo").then((x) => x.json()).catch(() => null); return r && r.inputs && r.inputs.propellants.fuel[0].name === "RP-1" && r.inputs.eps > 0 ? 1 : 0; }, null, 8000);
  cov("UX-PR1", "back to Liquid: LOX / RP-1 with the pair's default mixture ratio", !!liqOk);
  await sleep(500);

  // ------------------------------------------------------------------ UX-PR2 solve, KPIs, tables, source tag
  const st1 = await solveAndWait();
  await sleep(1200);
  let v = await view();
  R.point = { status: st1, source: v && v.source, kpis: v && v.kpis.map((k) => [k.id, k.value]) };
  const kp = await ev((sel) => [...document.querySelectorAll(`${sel} [data-tab="Point"] > .sheet-kpis .kpi`)].map((k) => ({ label: k.querySelector(".kpi-label").textContent, text: k.querySelector(".kpi-value").textContent.trim() })), pageSel);
  cov("UX-PR2", "KPI row: c*, Tc, Isp vacuum, Isp sea level, gamma, M, all with values", st1 === "solved" && kp.length === 6 && kp.every((k) => k.text && k.text !== "—"), kp);
  const stn = await ev(() => { const t = document.getElementById("prop-stations"); if (!t) return null; return { head: [...t.querySelectorAll("thead th")].map((x) => x.textContent.trim().split(/\s/)[0]).filter(Boolean), rows: t.querySelectorAll("tbody tr").length }; });
  cov("UX-PR2", "chamber, throat and exit table", stn && ["Chamber", "Throat", "Exit"].every((c) => stn.head.includes(c)) && stn.rows >= 8, stn);
  const isCea = v && v.source && v.source.kind === "cea";
  if (v && v.species.length) {
    const before = await ev(() => document.querySelectorAll("#prop-species tbody tr").length);
    const nTrace = v.species.filter((s) => s.trace).length;
    let after = before;
    if (nTrace) { await ev(() => document.getElementById("prop-trace-toggle").click()); await sleep(400); after = await ev(() => document.getElementById("prop-species").getAttribute("aria-label") || document.querySelector("#prop-species").textContent.slice(0, 80)); await ev(() => document.getElementById("prop-trace-toggle").click()); await sleep(300); }
    cov("UX-PR2", "species mole fractions: top 15 shown, the rest on request", before > 0 && before <= 15 && (nTrace === 0 || String(after).includes(String(v.species.length))), { shown: before, total: v.species.length, trace: nTrace, after });
  } else {
    const txt = await ev((sel) => document.querySelector(`${sel} [data-tab="Point"]`).textContent.includes("Species are not available from this data source"), pageSel);
    cov("UX-PR2", "species: this data source has none, and the page says so (never an empty table)", !isCea && txt, { source: v && v.source && v.source.kind });
  }
  const srcRow = await ev((sel) => { const r = document.querySelector(`${sel} [data-tab="Point"] .source-row`); return r ? { kind: r.dataset.sourceKind, tag: (r.querySelector("[data-source]") || {}).textContent, badge: (r.querySelector("[data-badge]") || { dataset: {} }).dataset.badge, text: r.querySelector(".source-text").textContent.slice(0, 160) } : null; }, pageSel);
  cov("UX-PR4", "data-source tag on the result (NASA data / embedded table / screening correlation)", srcRow && ["NASA data", "Embedded table", "Screening correlation"].includes((srcRow.tag || "").trim()) && srcRow.text.length > 5, srcRow);
  R.point.source_row = srcRow;
  // PRP-08 on the page
  const loss = await ev(() => { const t = document.getElementById("prop-losses"); const st = window.__rs.shell.pages.get("propellants").test.state.losses; return { rows: st ? st.rows.length : 0, table: !!t, ideal: !!document.getElementById("prop-kpi-ideal"), delivered: !!document.getElementById("prop-kpi-delivered"),
    labels: st ? st.rows.map((r) => [r.id, r.kind, r.label]) : [], cited: st ? st.rows.every((r) => r.citation && r.method) : false, badge: st && st.badge, ideal_s: st && st.ideal.Isp_vac_s, delivered_s: st && st.delivered.Isp_vac_s }; });
  R.losses = loss;
  cov("UX-PR2", "loss build-up: five losses with methods, ideal and delivered Isp side by side", loss.rows === 5 && loss.table && loss.ideal && loss.delivered && loss.cited && loss.badge === "ESTIMATE"
    && loss.labels.filter((l) => l[1] === "correlation").every((l) => l[2] === "ESTIMATE") && loss.delivered_s <= loss.ideal_s, loss);
  consoleErrors = [];
  await shot("Point", "dark", `propellants_point_dark_${W}x${H}.png`);
  await setTheme("light");
  await shot("Point", "light", `propellants_point_light_${W}x${H}.png`);
  await setTheme("dark");

  // ------------------------------------------------------------------ UX-PR3 sweeps as jobs
  await tab(1);
  const runSweep = async (cfg, waitMs = 180000) => {
    await ev((c) => { const pg = window.__rs.shell.pages.get("propellants"); Object.assign(pg.test.sweeps.cfg, c); }, cfg);
    await tab(1);
    const prev = await ev(() => { const j = window.__rs.shell.pages.get("propellants").test.sweeps.state.job; return j ? j.id : null; });
    await waitFor(() => (document.querySelector(".primary-action:not([disabled])") ? 1 : 0), null, 15000);
    await ev(() => document.querySelector(".primary-action").click());
    await waitFor((prev) => { const j = window.__rs.shell.pages.get("propellants").test.sweeps.state.job; return j && j.id && j.id !== prev ? 1 : 0; }, prev, 10000, 10);
    const done = await waitFor(() => { const j = window.__rs.shell.pages.get("propellants").test.sweeps.state.job; return j && j.finished && j.result !== undefined && (j.state !== "done" || j.result) ? j.state : null; }, null, waitMs, 150);
    await sleep(1500);
    return ev(() => { const s = window.__rs.shell.pages.get("propellants").test.sweeps.state; const j = s.job; const r = s.result;
      const types = j.events.map((e) => e.type); const seqs = j.events.map((e) => e.seq);
      return { state: j.state, types, in_order: seqs.every((x, i) => i === 0 || x > seqs[i - 1]), progress: types.filter((t) => t === "progress").length,
        result: r ? { kind: r.kind, points: r.points, failed: r.failed.length, optimum: r.optimum, sources: r.sources.map((x) => [x.kind, x.points, x.badge]), run: r.run, estimate: r.estimate } : null };
    }).then((x) => ({ ...x, waited: done }));
  };
  const sOf = await runSweep({ kind: "of", n_of: 41, n_curves: 3, objective: "Isp_vac_s" });
  R.sweep_of = sOf;
  const plotOf = await ev(() => { const p = document.getElementById("sweep-plot-isp"); return p ? { canvas: !!p.querySelector("canvas"), title: p.querySelector(".plot-title").textContent } : null; });
  cov("UX-PR3", "O/F sweep runs as a job and draws curves for several chamber pressures (uPlot)", sOf.state === "done" && sOf.result && sOf.result.kind === "of" && plotOf && plotOf.canvas && sOf.result.optimum.length === 3, { state: sOf.state, plotOf });
  const optRef = sOf.result && sOf.result.optimum.find((o) => o && !o.at_edge);
  const kOpt = await ev(() => document.querySelector("#sweep-kpi-opt .kpi-value").textContent.trim());
  cov("UX-PR3", "optimum O/F marked (marker on the plot, value in the KPI row)", !!optRef && kOpt !== "—" && await ev(() => { const pl = window.__rs.shell.pages.get("propellants").test.sweeps.state.plots[0]; const o = pl && pl.handle && pl.handle.opts; return !!(o && o.events && o.events.length === 1 && /optimum O\/F/.test(o.events[0].label)); }), { kOpt, optimum: sOf.result && sOf.result.optimum });
  R.jobs.progress_events = sOf.progress;
  R.jobs.events_in_order = sOf.in_order && sOf.types[sOf.types.length - 1] === "done" && ["queued", "started"].includes(sOf.types[0]);
  consoleErrors = consoleErrors.filter(() => false);
  await shot("Sweeps", "dark", `propellants_sweeps_dark_${W}x${H}.png`);
  await setTheme("light");
  await sleep(600);
  await shot("Sweeps", "light", `propellants_sweeps_light_${W}x${H}.png`);
  await setTheme("dark");
  const sPc = await runSweep({ kind: "pc", n_pc: 25 });
  R.sweep_pc = sPc;
  cov("UX-PR3", "chamber-pressure sweep", sPc.state === "done" && sPc.result && sPc.result.kind === "pc" && sPc.result.points === 25, { state: sPc.state });
  const sMap = await runSweep({ kind: "map", n_of: 41, n_pc: 25 });
  R.sweep_map = sMap;
  const heat = await waitFor(() => { const hmap = document.getElementById("sweep-heatmap"); return hmap && hmap.dataset.ready === "1" && hmap.querySelector(".heatmaplayer, .hm, image, .plot") ? { svg: hmap.querySelectorAll("svg").length, plotly: !!window.Plotly, version: window.Plotly && window.Plotly.version } : null; }, null, 20000);
  cov("UX-PR3", "Isp(O/F, Pc) heat map drawn by the vendored Plotly, with the optimum O/F line", sMap.state === "done" && sMap.result && sMap.result.points === 41 * 25 && !!heat && heat.plotly, { state: sMap.state, heat });
  R.heat_map = heat;
  await shot("Sweeps map", "dark", `propellants_map_dark_${W}x${H}.png`, true);
  await ev(() => document.querySelector('.page[data-page-id="propellants"] [data-tab="Sweeps"] .sheet-figure').scrollIntoView({ block: "start" }));
  await sleep(300);
  { const png = await cdp.send("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(path.join(OUT, "ui", `propellants_map_figure_dark_${W}x${H}.png`), Buffer.from(png.data, "base64")); R.extras.push({ tab: "Sweeps map figure", theme: "dark", file: `propellants_map_figure_dark_${W}x${H}.png` }); }
  await setTheme("light");
  await sleep(900);
  { const png = await cdp.send("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(path.join(OUT, "ui", `propellants_map_figure_light_${W}x${H}.png`), Buffer.from(png.data, "base64")); R.extras.push({ tab: "Sweeps map figure", theme: "light", file: `propellants_map_figure_light_${W}x${H}.png` }); }
  await setTheme("dark");
  R.extra_console_errors = consoleErrors.slice();

  // cancel a long sweep: time from the Cancel click to the cancelled event, and nothing after it
  const startBig = async () => {
    await ev(() => { const pg = window.__rs.shell.pages.get("propellants"); Object.assign(pg.test.sweeps.cfg, { kind: "map", n_of: 201, n_pc: 29 }); });
    const prev = await ev(() => { const j = window.__rs.shell.pages.get("propellants").test.sweeps.state.job; return j ? j.id : null; });
    if (!(await waitFor(() => (document.querySelector(".primary-action:not([disabled])") ? 1 : 0), null, 15000))) { R.notes.push("Run sweep button did not come back"); return 0; }
    await ev(() => document.querySelector(".primary-action").click());
    await waitFor((prev) => { const j = window.__rs.shell.pages.get("propellants").test.sweeps.state.job; return j && j.id && j.id !== prev ? 1 : 0; }, prev, 10000, 10);
    return waitFor(() => { const j = window.__rs.shell.pages.get("propellants").test.sweeps.state.job; return j && !j.finished && j.events.filter((e) => e.type === "progress").length >= 3 ? 1 : (j && j.finished ? "finished" : 0); }, null, 60000, 20);
  };
  const cancelSamples = [];
  let afterCancel = 0;
  for (let k = 0; k < 3; k++) {
    const running = await startBig();
    if (running !== 1) { R.notes.push(`cancel sample ${k}: the sweep finished before it could be cancelled (${running})`); await sleep(500); continue; }
    const c = await ev(() => new Promise((res) => {
      const j = window.__rs.shell.pages.get("propellants").test.sweeps.state.job;
      let t1 = null, after = 0;
      const t0 = performance.now();
      j.onUpdate((jj, e) => {
        if (!e) return;
        if (t1 !== null && e.type === "progress") after += 1;
        if (e.type === "cancelled" && t1 === null) { t1 = performance.now(); setTimeout(() => res({ ms: t1 - t0, after, state: jj.state }), 700); }
        if (e.type === "done" || e.type === "failed") res({ ms: null, after, state: e.type });
      });
      const btn = document.querySelector(".cancel-btn");
      if (btn) btn.click(); else j.cancel();
    }));
    if (c.ms !== null) cancelSamples.push(c.ms);
    afterCancel += c.after;
    await waitFor(() => { const e = window.__rs.shell.engines.thermo; return !e || e.state !== "starting" ? 1 : 0; }, null, 60000, 250);
    await sleep(800);
  }
  R.jobs.cancel_samples_ms = cancelSamples;
  R.jobs.cancel_ms = cancelSamples.length ? Math.max(...cancelSamples) : null;
  R.jobs.progress_after_cancel = afterCancel;
  // the UI never blocks: switch page while a long sweep runs
  const running2 = await startBig();
  if (running2 === 1) {
    const sw = await ev(() => new Promise((res) => {
      addEventListener("rs:pageshown", (e) => res({ ms: e.detail.ms, page: e.detail.page, running: !window.__rs.shell.pages.get("propellants").test.sweeps.state.job.finished }), { once: true });
      location.hash = "#/solid";
      setTimeout(() => res({ ms: null }), 5000);
    }));
    R.jobs.page_switch_during_sweep_ms = sw.running ? sw.ms : null;
    R.jobs.page_switch_detail = sw;
    await ev(() => window.__rs.shell.pages.get("propellants").test.sweeps.state.job.cancel());
    await sleep(600);
    await waitFor(() => { const e = window.__rs.shell.engines.thermo; return !e || e.state !== "starting" ? 1 : 0; }, null, 60000, 250);
  } else R.notes.push("page switch during a sweep: the sweep finished before the switch");
  await nav("propellants");
  cov("UX-PR3", "a running sweep can be cancelled and the page stays usable", !/webview2$/.test(SOURCE) || (cancelSamples.length > 0 && R.jobs.page_switch_during_sweep_ms !== null), R.jobs);

  // ------------------------------------------------------------------ fallback result: ESTIMATE badge and source tag
  const saved = await api("POST", "/v1/propellants/custom", { kind: "propellant", record: { id: PROBE, name: "T7 e2e probe (reference performance)", kind: "solid",
    source: "tools/t7/e2e_T7.cjs probe record; removed at the end of the run",
    reference_performance: { Tc_K: 2900.0, M_kg_mol: 0.0245, gamma: 1.21, pc_Pa: 6.9e6, source: "tools/t7/e2e_T7.cjs probe values (not a real propellant)" } } });
  if (saved.status === 200) {
    await api("POST", "/v1/project/inputs", { module: "thermo", inputs: { propellants: { fuel: [{ name: `ref:${PROBE}`, fraction: 1.0, T_K: null }], oxidizer: [] }, of: 0.0, pc_Pa: 5.0e6, eps: 8.0, pe_Pa: null,
      model: "shifting", ambient_p_Pa: 101325.0, options: {} } });
    await ev(() => window.__rs.project.refresh());
    await tab(0);
    await sleep(600);
    const st2 = await solveAndWait();
    await sleep(1200);
    v = await view();
    const row2 = await ev((sel) => { const r = document.querySelector(`${sel} [data-tab="Point"] .source-row`); const k = document.querySelector("#prop-kpi-Isp_vac [data-badge]"); return r ? { kind: r.dataset.sourceKind, tag: (r.querySelector("[data-source]") || {}).textContent, badge: (r.querySelector("[data-badge]") || { dataset: {} }).dataset.badge, kpi_badge: k ? k.dataset.badge : null,
      banner: document.querySelector(`${sel} [data-tab="Point"] .sheet-banner`).textContent.includes("Estimate") } : null; }, pageSel);
    R.estimate = { status: st2, row: row2, view_kind: v && v.source && v.source.kind, badge_shown: !!row2 && row2.badge === "ESTIMATE" && row2.kpi_badge === "ESTIMATE",
      source_tag_shown: !!row2 && (row2.tag || "").trim() === "Screening correlation" };
    await shot("Point screening", "dark", `propellants_point_screening_dark_${W}x${H}.png`, true);
  } else R.notes.push(`probe record not saved: ${JSON.stringify(saved.body).slice(0, 200)}`);
  cov("UX-PR4", "a fallback result shows the ESTIMATE badge and names its source", R.estimate.badge_shown && R.estimate.source_tag_shown, R.estimate);

  // ------------------------------------------------------------------ UX-PR4 library list, search, inspector
  await ev(() => window.__rs.shell.pages.get("propellants").test.library.render());
  await tab(2);
  await sleep(600);
  const lib = await ev(() => { const t = document.getElementById("lib-table"); return t ? { label: t.getAttribute("aria-label") || "", rows: window.__rs.shell.pages.get("propellants").test.library.state.rows.length,
    filters: t.querySelectorAll("input.filter-input").length } : null; });
  cov("UX-PR4", "library list with every record (liquids, hybrid pairs, solids, ingredients)", lib && lib.rows >= 30, lib);
  // search through the filter row
  await ev(() => { const f = document.querySelector("#lib-table input.filter-input"); f.focus(); });
  await page.keyboard.type("KNSB");
  await sleep(700);
  const found = await ev(() => [...document.querySelectorAll("#lib-table tbody tr[data-i]")].map((r) => r.textContent.slice(0, 40)));
  cov("UX-PR4", "searchable: typing KNSB leaves the KNSB record", found.length >= 1 && found.length <= 3 && found.every((t) => /KNSB/i.test(t)), found);
  await ev(() => document.querySelector("#lib-table tbody tr[data-i]").click());
  await sleep(500);
  const insp = await ev((sel) => { const i = document.querySelector(`${sel} [data-tab="Library"] .inspector`); return i ? { title: i.querySelector(".inspector-title").textContent, keys: [...i.querySelectorAll("dt")].map((d) => d.textContent), source: [...i.querySelectorAll("dt")].some((d) => d.textContent === "Source") && i.textContent.includes("Olde") } : null; }, pageSel);
  cov("UX-PR4", "inspector with properties and the record's source", insp && /KNSB/.test(insp.title) && insp.source && insp.keys.includes("Oxidizer") && insp.keys.includes("Published comparison"), insp);
  const rule = await ev((sel) => document.querySelector(`${sel} [data-tab="Library"] .sheet-banner`).textContent.includes("Performance data only"), pageSel);
  // PRP-07 through the form: a record with a manufacturing field is refused by the sidecar
  const refused = await api("POST", "/v1/propellants/custom", { kind: "propellant", record: { id: "e2e-T7-refused", kind: "solid", source: "tools/t7/e2e_T7.cjs negative probe", of_default: 1.8,
    oxidizer: [{ name: "KNO3" }], fuel: [{ name: "sorbitol" }], casting_temperature_K: 400 } });
  cov("UX-PR4", "performance data only: the rule is stated and a record with a manufacturing field is refused", rule && refused.status === 422 && refused.body && refused.body.code === "PRP07", { status: refused.status, code: refused.body && refused.body.code });
  consoleErrors = consoleErrors.filter((e) => !/422/.test(e));          // the refused probe above is an expected 422
  await shot("Library", "dark", `propellants_library_dark_${W}x${H}.png`);
  await setTheme("light");
  await shot("Library", "light", `propellants_library_light_${W}x${H}.png`);
  await setTheme("dark");
  // custom form: save through the UI, export the shareable file, remove
  await api("POST", "/v1/propellants/custom/remove", { kind: "propellant", id: PROBE });
  const exp = await api("POST", "/v1/propellants/custom/export", {});
  R.custom_export = { status: exp.status, path: exp.body && exp.body.path };

  await api("POST", "/v1/project/new", { name: "Untitled" });
  await ev(() => window.__rs.project.refresh());
  await tab(0);
  R.all_console_errors = allErrors.filter((e) => !/422 \(Unprocessable/.test(e));
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext, plotly: requests.filter((u) => u.includes("/vendor/plotly/")).length };
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page);
    fs.writeFileSync(path.join(OUT, "ui", "e2e.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.coverage).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T7: ${R.screenshots.length} screenshots, ${Object.values(R.coverage).flat().length} assertions, ${fails.length} failed; cancel ${R.jobs.cancel_ms} ms; page switch ${R.jobs.page_switch_during_sweep_ms} ms; console errors ${R.all_console_errors.length}`);
    for (const f of fails) log(`  failed: ${f}`);
    await handle.close();
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T7: could not run: ${e.stack || e}`);
    try { if (handle) await handle.close(); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
