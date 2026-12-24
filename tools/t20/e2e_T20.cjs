#!/usr/bin/env node
// e2e_T20.cjs - T20 page run: the Hybrid Motor pages (UX-HY1..HY4, HYB-06) and the Test Data pages (UX-TD1..TD3, TST-01..07),
// the SH-09 hybrid examples, UX-PF1 tab switches on every new tab, contrast in four themes (as T18), the keyboard walk of every
// new tab and the burn handles, 0 console errors and 0 external requests. Playwright over CDP into the installed app's WebView2
// window on the laptop (source "webview2"), or a local Chromium against the development sidecar in the cloud (source
// "chrome-cloud", which verify_T20 never counts). Writes <out>/ui.json (what verify_T20 P1-P4 read) and screenshots in <out>/ui.
//
// Usage
//   node e2e_T20.cjs --cdp 9333 --out results/T20 --source webview2
//   node e2e_T20.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--quick]
// Exit 0 when the run finished (verify_T20 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T20");
const SOURCE = args.source || "unknown";
const QUICK = !!args.quick;
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
const NEW_PAGES = { hybrid: ["Define", "Review", "Tank", "Drawings"], "test-data": ["Import", "Results", "Calibration"] };
const T20_IDS = ["HYB-06", "UX-HY1", "UX-HY2", "UX-HY3", "UX-HY4", "TST-01", "TST-02", "TST-03", "TST-04", "TST-05", "TST-06", "TST-07", "TST-09", "UX-TD1", "UX-TD2", "UX-TD3", "SH-09"];
const HAZARD_LABEL = "guidance — not a safety analysis";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HOME = os.homedir();
const homeOut = (x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~") : x);
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a.map(homeOut));
const EXPECTED = /422 \(Unprocessable|404 \(Not Found\)|409 \(Conflict\)/;
const SAMPLER = fs.readFileSync(path.join(__dirname, "..", "t18", "e2e_T18.cjs"), "utf8");

function loadPlaywright() {
  const tries = [process.env.PLAYWRIGHT_CORE, "playwright-core", "playwright"].filter(Boolean);
  for (const t of tries) { try { const m = require(t); if (m.chromium) return m; } catch (_) { /* next */ } }
  throw new Error(`playwright-core not found (tried ${tries.join(", ")}); set PLAYWRIGHT_CORE`);
}

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check, as verify_T20 P3 says "as T18")
function samplerSource() {
  const a = SAMPLER.indexOf("function sampleContrast()");
  const b = SAMPLER.indexOf("\nasync function run(");
  if (a < 0 || b < 0) throw new Error("sampleContrast not found in e2e_T18.cjs");
  return SAMPLER.slice(a, b);
}

async function getPage(pw) {
  const { chromium } = pw;
  if (args.cdp) {
    const endpoint = `http://127.0.0.1:${args.cdp}`;
    let browser = null;
    for (let k = 0; k < 60 && !browser; k++) { try { browser = await chromium.connectOverCDP(endpoint, { timeout: 5000 }); } catch (_) { await sleep(1000); } }
    if (!browser) throw new Error(`no CDP endpoint at ${endpoint}`);
    for (let k = 0; k < 120; k++) {
      for (const ctx of browser.contexts()) for (const p of ctx.pages()) { const u = p.url(); if (/^http:\/\/127\.0\.0\.1:\d+\//.test(u) && !u.includes("/auth")) return { page: p, close: async () => {} }; }
      await sleep(500);
    }
    throw new Error("the app window never reached the sidecar page");
  }
  const browser = await chromium.launch({ executablePath: args.chrome || undefined, headless: true, args: ["--no-sandbox", "--disable-background-networking", "--no-first-run"] });
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  await page.goto(args.url);
  return { page, close: () => browser.close() };
}

// a static fire made here (not measured, not anyone's data): constant oxidizer flow, one port opening, noise and a load-cell offset
function syntheticCsv() {
  let s = 12345;
  const rnd = () => { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; };
  const gauss = () => { const u = Math.max(rnd(), 1e-12), v = rnd(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v); };
  const a = 1.98e-4, n = 0.325, etaCs = 0.93, etaCf = 0.96, R0 = 0.0125, L = 0.35, rho = 930, mox = 0.25, At = Math.PI * 0.014 ** 2 / 4, cs = 1550 * etaCs, cf = 1.4 * etaCf;
  const rows = ["time (s),thrust (N),Pc (bar),ox flow (kg/s)"];
  let fuel = 0;
  for (let i = 0; i <= 5700; i++) {
    const t = i / 1000 - 0.3;
    const on = t >= 0 && t <= 5;
    const m = 2 * n + 1;
    const R = on ? Math.pow(R0 ** m + m * a * Math.PI ** (-n) * mox ** n * t, 1 / m) : R0;
    const mf = on ? rho * 2 * Math.PI * R * L * a * Math.pow(mox / (Math.PI * R * R), n) : 0;
    if (on) fuel += mf / 1000;
    const pc = on ? cs * (mox + mf) / At : 0;
    const F = cf * pc * At;
    rows.push([(t + 0.3).toFixed(4), (F + 12 + 2.8 * gauss()).toFixed(3), ((Math.max(pc, 101325) + 0.005 * 2.7e6 * gauss()) / 1e5).toFixed(5), (on ? mox : 0).toFixed(5)].join(","));
  }
  // Pc is absolute: the chamber's pressure while it burns, the ambient at rest
  return { text: rows.join("\n") + "\n", fuel, truth: { a, n, eta_cstar: etaCs, eta_cf: etaCf }, fixed: { port_diameter_m: 2 * R0, outer_diameter_m: 0.07, length_m: L, fuel_density_kg_m3: rho, throat_diameter_m: 0.014, cstar_m_s: 1550, cf: 1.4 } };
}

function coldflowCsv() {
  const rows = ["t_s,dp (bar),flow (g/s)"];
  const A = 12 * Math.PI * 0.0015 ** 2 / 4, cd = 0.66, rho = 998;
  for (let i = 0; i < 400; i++) {
    const t = i * 0.01, dp = (t < 0.5 || t > 3.5) ? 0 : 2e5 + 2e6 * (t - 0.5) / 3;
    rows.push([t.toFixed(3), (dp / 1e5).toFixed(5), (1000 * cd * A * Math.sqrt(2 * rho * dp) * (1 + 0.003 * Math.sin(37 * i))).toFixed(5)].join(","));
  }
  return { text: rows.join("\n") + "\n", area: A, rho };
}

async function run(page) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, date: new Date().toISOString(), ids: {}, features: {}, page_switch: {}, contrast: {}, keyboard: { tabs: {} }, screenshots: [], notes: [] };
  const cov = (id, name, ok, detail) => { (R.ids[id] = R.ids[id] || []).push({ name, ok: !!ok, ...(detail !== undefined ? { detail } : {}) }); if (!ok) log(`  FAILED ${id}: ${name}`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 300)); };
  const feat = (k, ok, detail) => { R.features[k] = (R.features[k] === undefined ? true : R.features[k]) && !!ok; if (!ok) log(`  FEATURE ${k} failed`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 300)); };
  const ev = (fn, arg, ms = 600000) => { let t; return Promise.race([page.evaluate(fn, arg).finally(() => clearTimeout(t)), new Promise((_, rej) => { t = setTimeout(() => rej(new Error("page call timed out")), ms); })]); };
  const allErrors = [];
  page.on("console", (m) => { if (m.type() === "error") allErrors.push(m.text()); });
  page.on("pageerror", (e) => allErrors.push(`pageerror: ${e.message}`));
  const requests = [];
  page.on("request", (r) => requests.push(r.url()));
  const api = (method, p, body) => ev(async ([m, pp, b]) => { const r = await fetch(pp, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) }); return { status: r.status, body: await r.json().catch(() => null) }; }, [method, p, body]);
  const refresh = () => ev(() => window.__rs.project.refresh());
  const waitFor = async (fn, arg, ms = 60000, step = 150) => { const end = Date.now() + ms; while (Date.now() < end) { let v = null; try { v = await ev(fn, arg); } catch (_) { v = null; } if (v) return v; await sleep(step); } return null; };
  const settle = async (ms = 500) => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(ms); };
  const setTheme = async (th) => { await ev((t) => window.__rs.prefs.set({ theme: t }), th); await sleep(400); };
  const nav = async (id) => ev(async (id) => { const t0 = performance.now(); const shown = new Promise((r) => addEventListener("rs:pageshown", (e) => r(e.detail && e.detail.ms), { once: true }));
    location.hash = `#/${id}`; const m = await Promise.race([shown, new Promise((r) => setTimeout(() => r(null), 4000))]); return m == null ? performance.now() - t0 : m; }, id);
  const tab = async (pid, name) => ev(async ([pid, name]) => { const pg = window.__rs.shell.pages.get(pid); const i = [...pg.frame.tabsEl.children].findIndex((b) => b.textContent === name);
    const t0 = performance.now(); pg.frame.setTab(i); await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t0; }, [pid, name]);
  const job = async (route, body = {}, ms = 900000) => { const r = await api("POST", route, body); if (r.status !== 202 && r.status !== 200) return { state: "failed", why: r.body }; const id = r.body && r.body.job_id; if (!id) return { state: "done" };
    const end = Date.now() + ms; while (Date.now() < end) { const s = (await api("GET", `/v1/jobs/${id}`)).body || {}; if (["done", "failed", "cancelled"].includes(s.state)) return s; await sleep(400); } return { state: "timeout" }; };
  // What a screenshot shows and no other assertion would notice: an empty value written out as a word, a panel over its neighbour or
  // shorter than what it holds (layout check from T21's page test)
  const faults = () => ev(() => {
    const seen = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
    const inFlow = (e) => seen(e) && !["absolute", "fixed"].includes(getComputedStyle(e).position);
    const name = (e) => (e.id ? `#${e.id}` : `${e.tagName.toLowerCase()}.${[...e.classList].join(".")}`);
    const words = [], panels = [];
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) { const n = w.currentNode, e = n.parentElement; if (e && /(^|[^\w-])(null|undefined|NaN|\[object Object\])($|[^\w-])/.test(n.data) && !e.closest("script, style") && seen(e)) words.push(`${name(e)}: ${n.data.trim().slice(0, 60)}`); }
    for (const host of document.querySelectorAll(".sheet, .sheet-stack, .mini-row, .kpi-row")) {
      if (!seen(host)) continue;
      const kids = [...host.children].filter(inFlow);
      for (let i = 0; i < kids.length; i += 1) for (let j = i + 1; j < kids.length; j += 1) {
        const a = kids[i].getBoundingClientRect(), b = kids[j].getBoundingClientRect();
        const dx = Math.min(a.right, b.right) - Math.max(a.left, b.left), dy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (dx > 1 && dy > 1) panels.push(`${name(kids[i])} and ${name(kids[j])} overlap by ${Math.round(dy)} px`);
      }
    }
    for (const f of document.querySelectorAll(".sheet-figure")) if (seen(f) && getComputedStyle(f).overflowY === "visible" && f.scrollHeight > f.clientHeight + 1) panels.push(`${name(f)} holds ${f.scrollHeight - f.clientHeight} px more than its height`);
    return { words, panels };
  });
  const shot = async (name, id) => {
    const f = `T20_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f);
    const bad = await faults();
    cov(id, `${name}: no empty value is written out as a word`, bad.words.length === 0, bad.words);
    cov(id, `${name}: no panel lies over another or is shorter than what it holds`, bad.panels.length === 0, bad.panels);
  };
  const text = (sel) => ev((s) => { const e = document.querySelector(s); return e ? e.innerText : null; }, sel);
  const exists = (sel) => ev((s) => !!document.querySelector(s), sel);
  const section = async (name, fn) => { try { await fn(); } catch (e) { log(`  section ${name} crashed: ${e.message}`); R.notes.push(`${name}: ${String(e.message).slice(0, 300)}`); cov("SH-09", `section ${name} ran`, false, String(e.message).slice(0, 300)); } };
  const readExport = async (route, kind) => { const r = await api("POST", route, { kind }); if (r.status !== 200) return { status: r.status, body: r.body }; try { return { status: 200, path: r.body.path, text: fs.readFileSync(r.body.path, "utf8") }; } catch (e) { return { status: 200, path: r.body.path, error: String(e) }; } };

  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(2500);
  await api("POST", "/v1/project/settings", { mode: "full" });
  await setTheme("dark");

  // ---------------------------------------------------------------- SH-09: the hybrid examples open and solve
  await section("examples", async () => {
    const ex = ((await api("GET", "/v1/examples")).body || {}).examples || [];
    const hy = ex.filter((x) => String(x.id).startsWith("hybrid-"));
    cov("SH-09", "two hybrid examples listed (N2O blowdown, regulated GOX)", hy.length >= 2 && hy.some((x) => x.id.includes("blowdown")) && hy.some((x) => x.id.includes("gox")), hy.map((x) => x.id));
    for (const x of hy) {
      await api("POST", "/v1/examples/open", { id: x.id });
      const j = await job("/v1/project/solve", { module: "hybrid" });
      await refresh();
      const st = await ev(() => window.__rs.project.project.status.modules.hybrid);
      cov("SH-09", `${x.id} solves end to end`, j.state === "done" && st && st.status === "solved", { job: j.state, why: j.error || j.why, st });
    }
  });

  // ---------------------------------------------------------------- hybrid pages on the N2O blowdown example
  await section("hybrid", async () => {
    await api("POST", "/v1/examples/open", { id: "hybrid-n2o-htpb-blowdown" });
    await job("/v1/project/solve", { module: "hybrid" });
    await refresh();
    await nav("hybrid"); await settle(1500);
    await tab("hybrid", "Define"); await settle(1500);
    cov("UX-HY1", "Define: law picker, flux range and source, law plot with the run's flux band", await exists("#in-hybrid-law") && await exists("#hybrid-plot-law") && /run's flux spans/.test(await text("#hybrid-flux-band") || "") && /Source:/.test(await text("#card-hybrid-law") || ""));
    feat("law_curve_flux_span", /run's flux spans/.test(await text("#hybrid-flux-band") || ""));
    cov("UX-HY1", "Define: feed type picker with schematic diagrams, grain and nozzle cards, motor section", await exists("#card-hybrid-feed .feed-schematic") && await exists("#card-hybrid-grain") && await exists("#card-hybrid-nozzle") && await exists("#hybrid-section-figure svg"));
    const off = await ev(() => { const o = document.getElementById("hybrid-plot-law").handle.opts, xs = o.x.values; return o.events.filter((e) => e.x < xs[0] || e.x > xs[xs.length - 1]).map((e) => e.label); });
    cov("UX-HY1", "Define: the run's lowest and highest flux lie on the law plot's axis", off.length === 0, off);
    await shot("hybrid_define", "UX-HY1");
    await tab("hybrid", "Review"); await settle(2500);
    const plots = ["thrust", "pressure", "of", "rate", "port"].map((k) => `#hybrid-plot-${k}`);
    const ok = (await Promise.all(plots.map(exists))).every(Boolean);
    cov("UX-HY2", "Review: stacked time-linked plots (thrust; Pc and tank pressure; O/F; regression rate; port diameter)", ok);
    feat("dyer_spi_hem", await exists("#hybrid-dyer-spi-hem") && /SPI/.test(await text("#hybrid-injector") || "") && /HEM/.test(await text("#hybrid-injector") || ""));
    feat("of_shift", await exists("#hybrid-of-shift"));
    feat("peak_pc_instant", await exists("#hybrid-peak-card"));
    feat("events", /liquid run-out/.test(await text("#hybrid-events") || ""));
    const label = await text("#hybrid-hazard-label");
    R.hazard_label = label;
    feat("hazard_flags_label", label === HAZARD_LABEL);
    cov("UX-HY2", "Review: burn summary, peak-Pc card, O/F shift, events, hazard flags labelled guidance", R.features.of_shift && R.features.peak_pc_instant && R.features.events && R.features.hazard_flags_label);
    // Show calculation and credibility
    await page.click("#hybrid-kpi-total_impulse .kpi-calc"); await settle(600);
    feat("show_calculation", /Show calculation/.test(await text(".modal") || ""));
    await page.keyboard.press("Escape"); await settle(300);
    const badge = await page.$("#hybrid-kpi-total_impulse .badge-btn, #hybrid-kpi-total_impulse button.badge");
    if (badge) { await badge.click(); await settle(600); }
    feat("credibility_popover", await exists(".cred-pop"));
    await page.keyboard.press("Escape"); await settle(300);
    // units: switch to Imperial, a KPI follows, back to SI
    const before = await text("#hybrid-kpi-average_thrust .kpi-value");
    await ev(() => window.__rs.prefs.set({ unit_system: "Imperial" })); await settle(1500);
    const after = await text("#hybrid-kpi-average_thrust .kpi-value");
    await ev(() => window.__rs.prefs.set({ unit_system: "SI" })); await settle(800);
    feat("units", before !== after && /lbf/.test(after || ""), { before, after });
    // the law and the run as lines: a null between two points of a curve would hide it (points are not drawn)
    const gaps = await ev(() => { const e = document.getElementById("hybrid-plot-law-run"); return e ? e.handle.opts.series.map((s) => { const v = s.values, a = v.findIndex((x) => x !== null), b = v.length - 1 - [...v].reverse().findIndex((x) => x !== null);
      return a < 0 ? -1 : v.slice(a, b + 1).filter((x) => x === null).length; }) : null; });
    cov("UX-HY2", "Review: the law and this run are unbroken curves over the oxidizer flux", !!gaps && gaps.length === 2 && gaps.every((n) => n === 0), gaps);
    await shot("hybrid_review", "UX-HY2");
    // HYB-06: exports say hybrid
    const eng = await readExport("/v1/hybrid/export", "eng");
    const rse = await readExport("/v1/hybrid/export", "rse");
    const dxf = await readExport("/v1/hybrid/export", "dxf_section");
    cov("HYB-06", ".eng, .rse and the section DXF exported; their texts say hybrid and not solid",
      [eng, rse, dxf].every((x) => x.text && /hybrid/i.test(x.text.slice(0, 800)) && !/solid/i.test(x.text)), [eng, rse, dxf].map((x) => ({ status: x.status, head: (x.text || "").slice(0, 120) })));
    await tab("hybrid", "Drawings"); await settle(1500);
    feat("drawings_export", await exists("#hybrid-drawing-section svg") && await exists("#hybrid-drawing-port svg") && !(await ev(() => document.getElementById("hybrid-export-eng").disabled)));
    cov("UX-HY4", "Drawings: section and grain drawings with title blocks, DXF and motor-file exports enabled", R.features.drawings_export);
    await shot("hybrid_drawings", "UX-HY4");
    await tab("hybrid", "Tank"); await waitFor(() => !!document.getElementById("hybrid-tank-liquid"), null, 10000); await settle(500);
    const l0 = await ev(() => { const e = document.getElementById("hybrid-tank-liquid"); return e ? +e.getAttribute("height") : null; });
    await ev(() => { const s = document.getElementById("hybrid-tank-time"); s.value = String(Math.floor(+s.max * 0.9)); s.dispatchEvent(new Event("input")); });
    await settle(600);
    const l1 = await ev(() => { const e = document.getElementById("hybrid-tank-liquid"); return e ? +e.getAttribute("height") : null; });
    feat("tank_level_slider", l0 !== null && l1 !== null && l1 < l0, { l0, l1 });
    cov("UX-HY3", "Tank: schematic with the liquid level following the time slider; temperature and pressure readouts", R.features.tank_level_slider && /Tank temperature/.test(await text("#hybrid-tank-readout") || ""));
    await shot("hybrid_tank", "UX-HY3");
    // stale: change the throat, the result tabs dim and the badge says Stale
    const inp = (await api("GET", "/v1/hybrid/review")).body.inputs;
    inp.nozzle.throat_diameter_m *= 1.02;
    await api("POST", "/v1/project/inputs", { module: "hybrid", inputs: inp }); await refresh(); await settle(1200);
    // the badges of the Hybrid Motor page itself (every page visited has its own row)
    const badges = await ev(() => window.__rs.shell.pages.get("hybrid").el.querySelector(".state-badges").innerText);
    const hstate = await ev(() => window.__rs.project.project.status.modules.hybrid.status);
    feat("stale_badge", hstate === "stale" && /Stale/i.test(badges || ""), { state: hstate, badges });
    // sizing and Apply proposal (one undo step)
    const d = (await api("GET", "/v1/hybrid/defaults")).body;
    await api("POST", "/v1/project/inputs", { module: "hybrid", inputs: d.sizing.n2o_blowdown }); await refresh();
    const sj = await job("/v1/project/solve", { module: "hybrid" });
    await refresh(); await tab("hybrid", "Review"); await settle(2000);
    const hasBtn = await exists("#hybrid-apply-proposal");
    if (hasBtn) { await page.click("#hybrid-apply-proposal"); await settle(1500); }
    const modeAfter = (await api("GET", "/v1/hybrid/review")).body.inputs.mode;
    await api("POST", "/v1/project/undo", {}); await refresh(); await settle(500);
    const modeUndo = (await api("GET", "/v1/hybrid/review")).body.inputs.mode;
    feat("apply_proposal_one_undo", sj.state === "done" && hasBtn && modeAfter === "simulate" && modeUndo === "sizing", { sj: sj.state, hasBtn, modeAfter, modeUndo });
    cov("UX-HY2", "sizing: targets table and the proposal applied as one undo step", R.features.apply_proposal_one_undo);
  });

  // ---------------------------------------------------------------- Test Data
  await section("testdata", async () => {
    await api("POST", "/v1/examples/open", { id: "hybrid-n2o-htpb-blowdown" });   // a design to calibrate against
    await job("/v1/project/solve", { module: "hybrid" }); await refresh();
    await nav("test-data"); await settle(1200);
    await tab("test-data", "Import"); await settle(600);
    const syn = syntheticCsv();
    await ev(async (t) => { await window.__rs.shell.pages.get("test-data").test.tabs.Import.setText(t, "static_fire_synthetic.csv"); }, syn.text);
    await settle(800);
    const prevRows = await ev(() => document.querySelectorAll("#td-preview-table tbody tr").length);
    feat("import_preview_20_rows", prevRows === 20, prevRows);
    const mapOk = await ev(() => ["time", "thrust", "pc", "mdot_ox"].every((q) => [...document.querySelectorAll("#td-mapping select[id^='td-map-q-']")].some((s) => s.value === q)));
    const unitBar = await ev(() => [...document.querySelectorAll("#td-mapping select[id^='td-map-u-']")].some((s) => s.value === "bar"));
    feat("column_mapping_units", mapOk && unitBar, { mapOk, unitBar });
    feat("tare_time_zero", await exists("#td-step-tare [role=radiogroup]"));
    await shot("td_import", "UX-TD1");
    await page.click("#td-confirm"); await settle(1500);
    const v0 = (await api("GET", "/v1/testdata/view")).body;
    cov("TST-01", "import wizard: preview of 20 rows, mapping with units (bar), record in the project", prevRows === 20 && mapOk && v0.records.length === 1 && v0.records[0].rows === 5701, { prevRows, n: v0.records.length });
    cov("UX-TD1", "drop -> preview -> map with units -> tare and time zero -> confirm", R.features.import_preview_20_rows && R.features.column_mapping_units && R.features.tare_time_zero && v0.records.length === 1);
    const rid = v0.records[0].id;
    await api("POST", "/v1/testdata/record", { record_id: rid, motor: { throat_diameter_m: 0.014, oxidizer_mass_kg: 1.25, fuel_mass_kg: syn.fuel },
      export: { outer_diameter_m: 0.098, length_m: 1.2, propellant_mass_kg: 1.25 + syn.fuel, dry_mass_kg: 4.0 } });
    await refresh();
    const j = await job("/v1/project/solve", { module: "test_data" }); await refresh();
    await tab("test-data", "Results"); await settle(2000);
    const red = ((await api("GET", "/v1/testdata/view")).body.values || {}).records || {};
    const k = (red[rid] || {}).kpis || {};
    feat("reduced_kpis_residuals", j.state === "done" && ["total_impulse_Ns", "burn_time_s", "isp_s", "cstar_m_s", "cf", "of"].every((q) => k[q] && Number.isFinite(k[q].value)) && await exists("#td-residual-table"), Object.keys(k));
    cov("TST-03", "reduced to It, burn time, class, Isp, c*, Cf, O/F with residuals", R.features.reduced_kpis_residuals);
    cov("TST-02", "tare (offset removed), filter and burn detection shown with handles", await exists("#td-handle-start") && await exists("#td-handle-end") && /Tare/.test(await text("#td-chart") || ""));
    // drag the start handle with the pointer, then move it with the keys
    const card = () => ev(() => { const c = document.getElementById("td-kpi-burn_time_s"); return { text: c.querySelector(".kpi-value").textContent.trim(), stale: c.classList.contains("stale") }; });
    const card0 = await card();
    const s0 = +(await ev(() => document.getElementById("td-handle-start").getAttribute("aria-valuenow")));
    const box = await (await page.$("#td-handle-start .td-handle-grip")).boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2); await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 + 40, box.y + box.height / 2, { steps: 8 }); await page.mouse.up();
    await settle(1500);
    const s1 = (await api("GET", "/v1/testdata/view")).body.records[0].settings.burn || {};
    feat("burn_handles_drag", Number.isFinite(s1.start_s) && s1.start_s > s0, { s0, s1 });
    await page.focus("#td-handle-end");
    const e0 = +(await ev(() => document.getElementById("td-handle-end").getAttribute("aria-valuenow")));
    await page.keyboard.press("ArrowLeft"); await page.keyboard.press("Shift+ArrowLeft"); await settle(1200);
    const e1 = +(await ev(() => document.getElementById("td-handle-end").getAttribute("aria-valuenow")));
    R.keyboard.burn_handles_arrow_keys = e1 < e0;
    // Keys that arrive while the page stores a move and redraws the chart (0.6 s after the last key): none is lost, the focus stays
    const dt = red[rid].burn.sample_interval_s;
    for (let i = 0; i < 6; i++) { await page.keyboard.press("ArrowLeft"); await sleep(610 + 25 * i); }
    await settle(2000);
    const e2 = +(await ev(() => document.getElementById("td-handle-end").getAttribute("aria-valuenow")));
    const kept = await ev(() => document.activeElement && document.activeElement.id);
    const s2 = (await api("GET", "/v1/testdata/view")).body.records[0].settings.burn || {};
    cov("UX-TD2", "arrow keys pressed while the chart is redrawn all count, and the handle keeps the focus", Math.abs(e1 - e2 - 6 * dt) < 0.01 * dt && Math.abs(s2.end_s - e2 - (red[rid].burn.time_shift_s || 0)) < 0.01 * dt && kept === "td-handle-end",
      { e1, e2, steps: (e1 - e2) / dt, stored: s2.end_s, focus: kept });
    // 3 s after the last key the cards show the last reduction, dimmed, as the banner says: not the preview of the new handles
    await settle(1000);
    const card1 = await card(), says = await ev(() => document.body.innerText.includes("The KPIs show the old values"));
    cov("UX-TD2", "after quick key moves the cards show the stored reduction, dimmed, as the banner says", !card0.stale && card1.stale && card1.text === card0.text && says, { before: card0, after: card1, banner: says });
    cov("UX-TD2", "raw vs filtered with burn handles you drag (pointer and keys); KPIs with residuals", R.features.burn_handles_drag && R.keyboard.burn_handles_arrow_keys && R.features.reduced_kpis_residuals);
    await shot("td_results", "UX-TD2");
    // the handles with time zero at the burn start: the stored handles stay in the record's own clock (the chart's zero moves, they do not)
    const st0 = (await api("GET", "/v1/testdata/view")).body.records[0].settings;
    await api("POST", "/v1/testdata/record", { record_id: rid, settings: Object.assign({}, st0, { time_zero_s: "burn_start" }) });
    await refresh(); await job("/v1/project/solve", { module: "test_data" }); await refresh(); await settle(1500);
    await page.focus("#td-handle-end"); await page.keyboard.press("ArrowLeft"); await settle(1200);
    const stz = (await api("GET", "/v1/testdata/view")).body.records[0].settings.burn || {};
    cov("UX-TD2", "with time zero at the burn start a moved end handle leaves the start where it was and moves the end by a sample",
      Math.abs(stz.start_s - st0.burn.start_s) < 1e-6 && stz.end_s < st0.burn.end_s && st0.burn.end_s - stz.end_s < 0.05, { before: st0.burn, after: stz });
    // back to the start and end the app detects: the calibration below uses them, not the place this test dragged the handles to
    await api("POST", "/v1/testdata/record", { record_id: rid, settings: st0 }); await refresh(); await settle(1500);
    await page.click("#td-handles-reset"); await settle(1200);
    const sr = (await api("GET", "/v1/testdata/view")).body.records[0].settings.burn || {};
    cov("UX-TD2", "Use the detected start and end takes the moved handles back", Number.isFinite(st0.burn.start_s) && Number.isFinite(st0.burn.end_s) && !Number.isFinite(sr.start_s) && !Number.isFinite(sr.end_s), { before: st0.burn, after: sr });
    await job("/v1/project/solve", { module: "test_data" }); await refresh(); await settle(800);
    // cold flow (TST-06)
    const cfc = coldflowCsv();
    const sn = (await api("POST", "/v1/testdata/sniff", { text: cfc.text })).body;
    const map = { columns: { time: { column: "t_s", unit: "s" }, dp: { column: "dp (bar)", unit: "bar" }, mdot: { column: "flow (g/s)", unit: "g/s" } } };
    const im = await api("POST", "/v1/testdata/import", { text: cfc.text, mapping: map, name: "water flow", kind: "cold_flow" });
    await api("POST", "/v1/testdata/coldflow", { coldflow: { record_id: im.body.record_id, area_m2: cfc.area, density_kg_m3: cfc.rho } });
    await api("POST", "/v1/testdata/active", { record_id: im.body.record_id });
    await refresh(); await job("/v1/project/solve", { module: "test_data" }); await refresh(); await settle(1500);
    const cf = ((await api("GET", "/v1/testdata/view")).body.values || {}).coldflow;
    const cdp = cf && cf.parameters && cf.parameters[0];
    feat("coldflow_cd", !!cdp && cdp.ci_low < 0.66 && cdp.ci_high > 0.659 && await exists("#td-cd-result"), cdp);
    cov("TST-06", "cold-flow Cd with its standard error and 95 % interval", R.features.coldflow_cd && !!sn);
    await api("POST", "/v1/testdata/active", { record_id: rid }); await refresh();
    // calibration (TST-04, TST-07, UX-TD3)
    await tab("test-data", "Calibration"); await settle(1500);
    const hy0 = await exists("#in-td-fix-port_diameter_m");
    await page.click("#td-cal-setup [role=radio][data-value=solid_bates]"); await settle(300);
    const so1 = await exists("#in-td-fix-segments");
    await page.click("#td-cal-setup [role=radio][data-value=hybrid_single_port]"); await settle(300);
    cov("TST-04", "the model selector changes the set-up between the solid and the hybrid model", hy0 && so1 && await exists("#in-td-fix-port_diameter_m") && !(await exists("#in-td-fix-segments")), { hy0, so1 });
    await api("POST", "/v1/testdata/calibration", { calibration: { record_id: rid, model: "hybrid_single_port", fixed: syn.fixed, fuel_mass: { kg: syn.fuel, sigma_kg: 0.002 }, target: "hybrid" } });
    await refresh();
    const cj = await job("/v1/project/solve", { module: "test_data" }); await refresh();
    await tab("test-data", "Results"); await tab("test-data", "Calibration"); await settle(2500);
    const cal = ((await api("GET", "/v1/testdata/view")).body.values || {}).calibration;
    feat("calibration_overlay", cj.state === "done" && await exists("#td-overlay-pc") && await exists("#td-overlay-thrust"));
    const params = (cal && cal.parameters) || [];
    feat("parameters_with_ci", params.length === 4 && params.every((p) => p.std_error > 0 && p.ci_low < p.value && p.value < p.ci_high && p.level === 0.95) && await exists("#td-param-table"), params);
    cov("TST-04", "calibration of a, n and the efficiencies; before/after overlay", R.features.calibration_overlay && params.length === 4);
    const found = params.map((p) => ({ id: p.id, truth: syn.truth[p.id], value: p.value, ci: [p.ci_low, p.ci_high], in: p.ci_low <= syn.truth[p.id] && syn.truth[p.id] <= p.ci_high }));
    cov("TST-04", "the calibration finds the a, n, c* and Cf efficiency the made-up firing was built with, each inside its 95 % interval", found.length === 4 && found.every((p) => p.in), found);
    cov("TST-07", "every calibrated parameter stored with its standard error and 95 % interval (MC-06 form)",
      R.features.parameters_with_ci && (((await api("GET", "/v1/testdata/view")).body.values || {}).uncertainty || []).length >= 4);
    const hb = (await api("GET", "/v1/hybrid/review")).body.inputs;
    await page.click("#td-apply"); await settle(1500);
    const ha = (await api("GET", "/v1/hybrid/review")).body.inputs;
    await api("POST", "/v1/project/undo", {}); await refresh(); await settle(500);
    const hu = (await api("GET", "/v1/hybrid/review")).body.inputs;
    feat("apply_to_design_one_undo", JSON.stringify(ha) !== JSON.stringify(hb) && JSON.stringify(hu) === JSON.stringify(hb), { changed: ha && ha.regression });
    await job("/v1/project/solve", { module: "test_data" }); await refresh(); await settle(1200);
    const te = await readExport("/v1/testdata/export", "eng");
    const tr = await readExport("/v1/testdata/export", "rse");
    feat("export_eng_rse", [te, tr].every((x) => x.text && /measured thrust curve/i.test(x.text)), [te, tr].map((x) => ({ status: x.status, head: (x.text || JSON.stringify(x.body || "")).slice(0, 120) })));
    cov("TST-05", "the measured curve exported as .eng and .rse (comment: measured thrust curve)", R.features.export_eng_rse);
    cov("UX-TD3", "overlay, fitted parameters table, Apply to design (one undo step), Export .eng/.rse", R.features.calibration_overlay && R.features.parameters_with_ci && R.features.apply_to_design_one_undo && R.features.export_eng_rse);
    // TST-09: the trim card on the Calibration tab, and the exports holding exactly its reduced points and the CG curve
    await tab("test-data", "Results"); await tab("test-data", "Calibration"); await settle(1500);
    const tp = (await api("POST", "/v1/testdata/trim", {})).body || {};
    const engPts = te.text ? te.text.split(/\r?\n/).filter((l) => /^\s*[0-9.]+\s+[0-9.]+\s*$/.test(l)).length : 0;
    const rseCg = tr.text ? (tr.text.match(/<eng-data cg="/g) || []).length : 0;
    feat("trim_reduce_curve", await exists("#td-trim-plot") && await exists("#td-trim-kpis") && await exists("#in-td-trim-fraction") && await exists("#in-td-trim-points")
      && tp.points_reduced <= 32 && tp.impulse_rel <= 0.005 && tp.peak_rel <= 0.01 && engPts === tp.points_reduced
      && /auto-calc-cg="0"/.test(tr.text || "") && rseCg === tp.points_reduced + 1, { points: tp.points_reduced, impulse_rel: tp.impulse_rel, peak_rel: tp.peak_rel, engPts, rseCg });
    cov("TST-09", "trim rule and point budget on the Calibration tab; the reduced curve keeps impulse and peak; .eng/.rse hold its points and the CG curve", R.features.trim_reduce_curve);
    await shot("td_calibration", "UX-TD3");
  });

  // ---------------------------------------------------------------- UX-PF1 on every new tab
  await section("switch", async () => {
    const later = QUICK ? 5 : 8;
    for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
      await nav("home"); await settle(300);
      const first = await nav(pid);
      for (const [i, t] of tabs.entries()) {
        const key = `${pid}/${t}`;
        const ms = i === 0 ? first : await tab(pid, t);
        R.page_switch[key] = { first_ms: ms, later_ms: [] };
      }
      for (let k = 0; k < later; k++) {
        for (const t of tabs) {
          await tab(pid, t === tabs[0] ? tabs[1] : tabs[0]); await sleep(120);
          R.page_switch[`${pid}/${t}`].later_ms.push(await tab(pid, t)); await sleep(120);
        }
      }
    }
  });

  // ---------------------------------------------------------------- contrast in four themes, keyboard walk
  await section("contrast", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t20Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setTheme(th);
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
        await nav(pid); await settle(600);
        for (const t of tabs) {
          await tab(pid, t); await settle(QUICK ? 300 : 700);
          const c = await ev(() => window.__t20Sample());
          agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(`${pid}/${t}`);
          if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${pid}/${t}: ${c.worst_text_where}`; }
          if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${pid}/${t}: ${c.worst_line_where}`; }
          for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: `${pid}/${t}`, ...f });
        }
      }
      R.contrast[th] = agg;
      log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)}`);
    }
    await setTheme("dark");
  });

  await section("keyboard", async () => {
    for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
      await nav(pid); await settle(600);
      for (const t of tabs) {
        await tab(pid, t); await settle(600);
        // walk: press Tab and record which wanted elements got focus
        await ev(() => { window.__t20seen = new Set(); (document.querySelector("[role=tablist] [role=tab][aria-selected=true]") || document.body).focus(); });
        const N = 400;
        for (let i = 0; i < N; i++) {
          await page.keyboard.press("Tab");
          if (i % 25 === 24) await sleep(10);
          await ev(() => { const a = document.activeElement; if (a) window.__t20seen.add(a); });
        }
        const counts = await ev(() => {
          const page = document.querySelector(".page:not([hidden])") || document.body;
          const sheet = page.querySelector(".sheet:not([hidden])");
          const region = [page.querySelector(".inputs-stack"), sheet].filter(Boolean);
          const sel = "a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";
          const vis = (e) => { const b = e.getBoundingClientRect(); const cs = getComputedStyle(e); return b.width > 0 && b.height > 0 && cs.visibility !== "hidden" && !e.closest("[hidden]"); };
          // in the tab order only: tabindex -1 (a radio group's other options, a combobox's toggle) is reached by arrow keys
          const all = region.flatMap((r) => [...r.querySelectorAll(sel)]).filter(vis).filter((e) => e.tabIndex >= 0 && !(e.tagName === "INPUT" && e.type === "file" && e.hidden));
          const missed = all.filter((e) => !window.__t20seen.has(e));
          return { focusable: all.length, reached: all.length - missed.length, missed: missed.slice(0, 5).map((e) => `${e.tagName.toLowerCase()}#${e.id}.${String(e.className).split(" ")[0]}`) };
        });
        R.keyboard.tabs[`${pid}/${t}`] = counts;
        if (counts.reached !== counts.focusable) log(`  keyboard ${pid}/${t}: ${counts.reached} of ${counts.focusable}; missed ${counts.missed.join(", ")}`);
      }
    }
  });

  await nav("home");
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.external_requests = ext.length;
  R.external_urls = ext.slice(0, 5);
  for (const id of T20_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page);
    // the exports' first lines name the product: result files don't (verify_T0 C4, verify_T20 Q2)
    const app = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "shared", "constants.json"), "utf8")).APP_NAME;
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1).split(app).join("<APP_NAME>") + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T20: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T20: could not run: ${homeOut(String(e.stack || e))}`);
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
