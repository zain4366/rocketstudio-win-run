#!/usr/bin/env node
// e2e_T9.cjs - T9 end-to-end run of the Solid Motor and Nozzle pages (UI_SPEC 5.4, 5.6; UX-SM1..SM4,
// SM6, UX-N1..N3; verify_T9 U1, S2, P1, P2, T1, L1, B1).
// Playwright over CDP into the installed app's WebView2 window on the laptop (source "webview2"),
// or a local Chrome against the development sidecar in the cloud (source "chrome-cloud", which
// verify_T9 never counts).
//
// Usage
//   node e2e_T9.cjs --cdp 9333 --out results/T9 --source webview2
//   node e2e_T9.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// Writes <out>/ui/e2e.json and 12 screenshots (Define, Review, Burnback, Drawings, Nozzle Contour,
// Nozzle Export x Dark, Light at 1536x864). Exit 0 when the run finished (verify_T9 judges), 2 when
// it could not run.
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
const OUT = path.resolve(args.out || "results/T9");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// A saved export's path: "<name><suffix>.<ext>", or "<name><suffix> (n).<ext>" when a file of that name
// already exists in the export folder (the sidecar never overwrites; laptop round 2 saved "... (1).dxf")
const SAVED = (suffix, ext) => new RegExp(`${suffix}( \\(\\d+\\))?\\.${ext}$`);
const HOME = require("os").homedir();
const log = (...a) => console.log(new Date().toISOString().slice(11, 19),
  ...a.map((x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~").split(JSON.stringify(HOME).slice(1, -1)).join("~") : x)));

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

// T32a compared KNSB's and KNDX's burn-rate tables with their source; the badge on them belongs only to a record that still has unchecked ranges
const RANGES_CHECKED = JSON.parse(fs.readFileSync(require("path").join(__dirname, "..", "..", "data", "propellants", "burn_rates.json"), "utf8")).burn_rates.find((r) => r.id === "KNSB (Nakka)").ranges.every((r) => r.verified === true);

// The test motor: the page's own example (two BATES segments) plus a finocyl segment (its fronts
// come from the fast-marching map), a case with bolt retention and an entered gas viscosity, so
// every "not checked at source" item of T8 is present (burn-rate ranges, erosive screening,
// retention screening).
function testMotor(example) {
  const m = JSON.parse(JSON.stringify(example));
  m.segments.push({ shape: "finocyl", outer_diameter_m: 0.05, length_m: 0.085, core_diameter_m: 0.016, fins: 6, fin_width_m: 0.004,
    fin_length_m: 0.008, inhibited: {} });
  m.propellant.viscosity_Pa_s = 8.0e-5;
  // hot and cold grain need a temperature sensitivity; the library records publish none, so the
  // run enters 0.002 1/K as a model value (the same value the T8 checks use, labelled so)
  m.propellant.burn_rate = { ...m.propellant.burn_rate, sigma_p_per_K: 0.002 };
  m.case = { inner_diameter_m: 0.0508, wall_thickness_m: 0.003, material: "6061-T6", yield_strength_Pa: 2.75e8, ultimate_strength_Pa: 3.1e8,
    retention: { type: "bolts", count: 8, bolt_diameter_m: 0.005, bolt_minor_diameter_m: 0.0040, bolt_shear_strength_Pa: 4.0e8, edge_distance_m: 0.010 } };
  delete m.sizing;
  return m;
}

async function run(page) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, date: new Date().toISOString(), screenshots: [], extras: [], coverage: {}, perf: {}, stale: {}, loss_inputs: {},
    badges: {}, requests: {}, notes: [] };
  const cov = (id, name, ok, detail) => {
    (R.coverage[id] = R.coverage[id] || []).push({ name, ok: !!ok, ...(detail !== undefined ? { detail } : {}) });
    if (!ok) log(`  FAILED ${id}: ${name}`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 300));
  };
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
    const ms = await ev(async (id) => {
      const t0 = performance.now();
      if (location.hash === `#/${id}` && document.querySelector(`.page[data-page-id="${id}"]:not([hidden])`)) return 0;
      const shown = new Promise((r) => addEventListener("rs:pageshown", () => r(), { once: true }));
      location.hash = `#/${id}`;
      await Promise.race([shown, new Promise((r) => setTimeout(r, 4000))]);
      return performance.now() - t0;
    }, id);
    await sleep(150);
    return ms;
  };
  const setTheme = async (theme) => { await ev((t) => window.__rs.prefs.set({ theme: t }), theme); await sleep(400); };
  const tab = async (pageId, name) => {
    await ev(([pid, n]) => { const pg = window.__rs.shell.pages.get(pid); pg.frame.setTab([...pg.frame.tabsEl.children].findIndex((b) => b.textContent === n)); }, [pageId, name]);
    await sleep(500);
  };
  const waitFor = async (fn, arg, ms = 30000, step = 100) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { const v = await ev(fn, arg); if (v) return v; await sleep(step); }
    return null;
  };
  const settle = async () => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(600); };
  const shot = async (pageId, tabName, theme, extra = false) => {
    await ev(() => { const a = document.activeElement; if (a && a.blur) a.blur(); document.querySelectorAll(".results-body, .input-col").forEach((e) => e.scrollTo(0, 0)); });
    await settle();
    const file = `T9_${pageId}_${tabName.toLowerCase().replace(/\W+/g, "_")}_${theme}.png`;
    const png = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(png.data, "base64"));
    const overflow = await ev(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    const rec = { page: pageId, tab: tabName, theme, file, w: W, h: H, dpr: 1, console_errors: consoleErrors.slice(), overflow_x: overflow };
    if (extra) R.extras.push(rec); else R.screenshots.push(rec);
    consoleErrors = [];
  };
  const status = () => ev(() => window.__rs.project.project.status);
  const modState = async (m) => { const s = await api("GET", "/v1/project/status"); return ((s.body.modules || {})[m] || { status: "absent" }).status; };
  const refresh = () => ev(() => window.__rs.project.refresh());
  const solidPg = '.page[data-page-id="solid"]';
  const nozPg = '.page[data-page-id="nozzle"]';
  const primaryText = () => ev(() => ((document.querySelector("#primary .primary-action") || {}).textContent || "").trim());
  const clickPrimary = () => ev(() => document.querySelector("#primary .primary-action").click());
  const waitModule = (m, states, ms = 120000) => waitFor(([m, s]) => {
    const st = window.__rs.project.project.status; const x = st && st.modules[m];
    const j = window.__rs.shell.primaryJob;
    return x && s.includes(x.status) && (!j || j.finished) ? x.status : null;
  }, [m, states], ms, 200);
  const runPrimary = async (m) => { await clickPrimary(); await sleep(300); return waitModule(m, ["solved", "failed"]); };
  const reloadSolid = () => ev(async () => { await window.__rs.shell.pages.get("solid").test.reload(); });
  const reloadNozzle = () => ev(async () => { await window.__rs.shell.pages.get("nozzle").test.reload(); });
  const typeInto = async (sel, text) => {
    await page.focus(sel);
    await page.keyboard.press("Control+a");
    await page.keyboard.type(text);
    await page.keyboard.press("Enter");
    await sleep(700);
  };
  const solidInputs = async () => (await api("GET", "/v1/project/module/solid")).body.inputs;
  const waitMode = (mode) => waitFor((m) => { const pg = window.__rs.shell.pages.get("solid"); return pg && pg.test.state.inp && pg.test.state.inp.mode === m ? 1 : 0; }, mode, 10000, 50);
  const nudge = async () => {          // defeat the result cache: a 0.1 mm longer last segment
    const inp = await solidInputs();
    const s = inp.segments[inp.segments.length - 1];
    s.length_m = +(s.length_m + 1e-4).toFixed(7);
    await api("POST", "/v1/project/inputs", { module: "solid", inputs: inp });
    await refresh();
    await sleep(300);
  };

  // ------------------------------------------------------------------ set-up
  await setTheme("dark");
  await api("POST", "/v1/project/new", { name: "T9 e2e" });
  await refresh();
  await waitFor(() => { const e = window.__rs.shell.engines.thermo; return e && e.state !== "starting" ? 1 : 0; }, null, 90000, 500);
  R.engine = await ev(() => (window.__rs.shell.engines.thermo || {}).state);
  log(`thermo engine: ${R.engine}`);
  const defs = (await api("GET", "/v1/solid/defaults")).body;
  const MOTOR = testMotor(defs.inputs);
  let r = await api("POST", "/v1/project/inputs", { module: "solid", inputs: MOTOR });
  if (r.status !== 200) throw new Error(`the test motor was refused: ${JSON.stringify(r.body)}`);
  r = await api("POST", "/v1/project/inputs", { module: "nozzle", inputs: { engine: { source: "solid" } } });
  if (r.status !== 200) throw new Error(`the nozzle inputs were refused: ${JSON.stringify(r.body)}`);
  await refresh();
  // visit every page once so later switches measure switching, not first construction
  for (const id of ["home", "propellants", "nozzle", "solid"]) await nav(id);
  await waitFor(() => { const pg = window.__rs.shell.pages.get("solid"); return pg && pg.test && pg.test.state.defs && pg.test.state.inp ? 1 : 0; });
  await reloadSolid();
  await tab("solid", "Define");
  await sleep(800);

  // ------------------------------------------------------------------ UX-SM1 Define: segment cards, live cross-sections
  const sm1 = await ev((sel) => {
    const root = document.querySelector(sel);
    const cards = [...root.querySelectorAll(".seg-card")];
    return { cards: cards.length, svgs: cards.map((c) => !!c.querySelector(".xsec-host svg.xsec")), ports: cards.map((c) => c.querySelectorAll(".xsec-host .xs-port").length),
      mode: [...root.querySelectorAll('#card-solid-mode [role="radio"]')].map((b) => [b.textContent, b.getAttribute("aria-checked")]),
      badge: !!root.querySelector("#card-solid-propellant .not-checked") };
  }, solidPg);
  cov("UX-SM1", "one card per segment, each with a live cross-section showing its port", sm1.cards === MOTOR.segments.length && sm1.svgs.every(Boolean) && sm1.ports.every((n) => n >= 1), sm1);
  cov("UX-SM1", "mode control: grain definition or sizing", sm1.mode.length === 2 && sm1.mode[0][1] === "true", sm1.mode);
  cov("UX-SM1", "a burn-rate record carries the badge on Define while it has ranges not checked at source, and only then", sm1.badge === !RANGES_CHECKED);
  // typed dimension -> cross-section preview (< 50 ms; verify_T9 P2), through the real input and the sidecar parser
  const previewMs = [];
  for (let k = 0; k < 7; k++) {
    const text = `${(16 + 0.25 * (k % 4)).toFixed(2)} mm`;
    const ms = await ev(async ([text]) => {
      const host = document.getElementById("solid-xsec-0");
      const f = document.getElementById("in-seg-0-core_diameter_m");
      f.focus();
      f.value = text;
      f.dispatchEvent(new Event("input", { bubbles: true }));
      const t0 = performance.now();
      const done = new Promise((res) => { const o = new MutationObserver(() => { o.disconnect(); res(performance.now() - t0); }); o.observe(host, { childList: true }); setTimeout(() => { o.disconnect(); res(null); }, 3000); });
      f.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      return done;
    }, [text]);
    previewMs.push(ms);
    await sleep(400);
  }
  R.perf.preview_ms = previewMs.filter((x) => x !== null);
  R.perf.preview_shape = "bates (segment 1 core diameter)";
  const coreNow = (await solidInputs()).segments[0].core_diameter_m;
  cov("UX-SM1", "a typed core diameter reaches the project in SI and redraws the cross-section", previewMs.every((x) => x !== null) && Math.abs(coreNow - 0.0165) < 1e-9, { previewMs, coreNow });
  // add a segment with the button, then remove it (one undo step each)
  const nSeg0 = (await solidInputs()).segments.length;
  await ev(() => document.getElementById("solid-add-segment").click());
  await sleep(900);
  const nSeg1 = (await solidInputs()).segments.length;
  const cards1 = await ev((sel) => document.querySelectorAll(`${sel} .seg-card`).length, solidPg);
  await ev(() => document.querySelector('.page[data-page-id="solid"] [aria-label="Undo"], #topbar [aria-label^="Undo"]') ? null : null);
  await api("POST", "/v1/project/undo");
  await refresh();
  await sleep(700);
  const nSeg2 = (await solidInputs()).segments.length;
  cov("UX-SM1", "Add segment adds a card and a project segment; undo removes it", nSeg1 === nSeg0 + 1 && cards1 === nSeg1 && nSeg2 === nSeg0, { nSeg0, nSeg1, cards1, nSeg2 });

  // ------------------------------------------------------------------ UX-SM2 motor section
  const sm2 = await ev((sel) => {
    const root = document.querySelector(sel);
    const svg = root.querySelector("#solid-section-figure svg.section");
    const segs = svg ? [...svg.querySelectorAll(".sec-seg")] : [];
    return { svg: !!svg, segs: segs.length, nozzle: !!(svg && svg.querySelector(".sec-nozzle")), case: !!(svg && svg.querySelector(".sec-case")),
      axis: !!(svg && svg.querySelector(".sec-axis")) };
  }, solidPg);
  cov("UX-SM2", "section to scale: every segment, the case, the nozzle and the axis", sm2.svg && sm2.segs === MOTOR.segments.length && sm2.nozzle && sm2.case && sm2.axis, sm2);
  await page.hover(`${solidPg} #solid-section-figure .sec-seg[data-segment="2"]`);
  await sleep(500);
  const hover = await ev((sel) => document.querySelector(`${sel} #solid-section-figure .section-readout`).textContent, solidPg);
  cov("UX-SM2", "hovering a segment shows its dimensions", /Segment 3/.test(hover) && /Outer diameter/.test(hover) && /Fin/.test(hover), hover);
  await page.click(`${solidPg} #solid-section-figure .sec-seg[data-segment="1"]`);
  await sleep(500);
  const picked = await ev((sel) => ({ sel: [...document.querySelectorAll(`${sel} .seg-card.selected`)].map((c) => c.dataset.segment),
    port: document.querySelector(`${sel} #solid-port-figure .figure-cap span`).textContent }), solidPg);
  cov("UX-SM2", "clicking a segment selects its card and shows its port at full size", picked.sel.length === 1 && picked.sel[0] === "1" && /segment 2/.test(picked.port), picked);
  await shot("solid", "Define", "dark");

  // ------------------------------------------------------------------ simulate (solid.simulate job)
  const ptext = await primaryText();
  const simState = await runPrimary("solid");
  const lastJob = await ev(() => { const j = window.__rs.shell.primaryJob; return j ? { kind: j.kind, state: j.state, events: j.events.length } : null; });
  cov("UX-SM3", "Simulate runs the solid.simulate job and stores a solved result", ptext === "Simulate" && simState === "solved" && lastJob && lastJob.kind === "solid.simulate" && lastJob.state === "done", { ptext, simState, lastJob });
  await tab("solid", "Review");
  await waitFor(() => { const pg = window.__rs.shell.pages.get("solid"); return pg.test.review.view && pg.test.review.view.kpis.length ? 1 : 0; });
  await sleep(1500);

  // ------------------------------------------------------------------ UX-SM3 Review
  const rv = await ev((sel) => {
    const root = document.querySelector(sel);
    const kpis = [...root.querySelectorAll('.sheet[data-tab="Review"] .kpi')].filter((k) => !k.closest("#solid-igniter"));          // the motor's own; the igniter card (T32a) says "estimate" in its banner
    const plots = [...root.querySelectorAll('.sheet[data-tab="Review"] figure.plot')];
    const view = window.__rs.shell.pages.get("solid").test.review.view;
    return {
      kpis: kpis.map((k) => ({ label: k.querySelector(".kpi-label").textContent, value: k.querySelector(".kpi-value").textContent, badge: (k.querySelector(".kpi-badge [data-badge]") || { dataset: {} }).dataset.badge })),
      cls: (root.querySelector("#solid-class-label") || {}).textContent, designation: view.class.designation,
      peak: (root.querySelector("#solid-peak-value") || {}).textContent, peakFacts: root.querySelectorAll("#solid-peak-card dd").length,
      plots: plots.map((p) => ({ id: p.id, canvas: !!p.querySelector("canvas"), series: p.querySelectorAll(".u-legend .u-series").length })),
      events: view.events.map((e) => e.id), hot: !!view.curves.hot, cold: !!view.curves.cold,
      source: (root.querySelector('.sheet[data-tab="Review"] .source-row .source-text') || {}).textContent || "", thermo: view.thermo_source,
      sourceBadge: (root.querySelector('.sheet[data-tab="Review"] .source-row [data-badge]') || { dataset: {} }).dataset.badge,
      unverified: [...root.querySelectorAll("#solid-unverified .not-checked")].map((b) => b.dataset.unverified),
      verifiedAnywhere: [...root.querySelectorAll('[data-badge="VERIFIED"]')].length,
      warnings: root.querySelectorAll("#solid-warnings .warn-list li").length, viewWarnings: view.warnings.length,
      separation: (root.querySelector("#solid-separation-note") || {}).textContent || "", sepFlag: view.separation ? view.separation.flag : null,
    };
  }, solidPg);
  cov("UX-SM3", "six KPIs with values and the ESTIMATE badge", rv.kpis.length === 6 && rv.kpis.every((k) => k.value && k.value !== "—" && k.badge === "ESTIMATE"), rv.kpis);
  cov("UX-SM3", "class card shows the motor class (letter and average thrust)", rv.cls === rv.designation && /^[A-O] \d+/.test(rv.cls || ""), { cls: rv.cls });
  cov("UX-SM3", "peak-pressure card with its value and the conditions at the peak", rv.peak && rv.peak !== "…" && rv.peakFacts >= 6, { peak: rv.peak, facts: rv.peakFacts });
  cov("UX-SM3", "thrust and chamber pressure plots (uPlot) with hot and cold grain and three event markers", rv.plots.length >= 2 && rv.plots.every((p) => p.canvas) && rv.hot && rv.cold && rv.events.length === 3, { plots: rv.plots, events: rv.events });
  cov("UX-SM3", "thermo source named on Review with its ESTIMATE badge", rv.source.length > 8 && rv.source === rv.thermo && rv.sourceBadge === "ESTIMATE", { source: rv.source.slice(0, 80) });
  cov("UX-SM3", "solver warnings listed", rv.warnings === rv.viewWarnings && rv.viewWarnings >= 1, { warnings: rv.warnings });
  // linked cursors: hovering the thrust plot moves the pressure plot's cursor
  await ev(() => document.querySelector("#solid-plot-thrust").scrollIntoView());
  await sleep(400);
  const tBox = await page.locator("#solid-plot-thrust .u-over").boundingBox();
  if (tBox) {
    await page.mouse.move(tBox.x + tBox.width * 0.40, tBox.y + tBox.height * 0.5);
    await sleep(100);
    await page.mouse.move(tBox.x + tBox.width * 0.45, tBox.y + tBox.height * 0.5);
  }
  await sleep(400);
  const linked = await ev(() => ["#solid-plot-thrust", "#solid-plot-pc"].map((id) => { const u = document.querySelector(id).handle.state.u; return { left: u.cursor.left, idx: u.cursor.idx }; }));
  cov("UX-SM3", "the two time plots share their cursor (hover on thrust moves the pressure cursor to the same sample)",
    linked[0].idx !== null && linked[0].idx === linked[1].idx && linked[1].left > 0, linked);
  // B1 badges: popovers on every item not checked at source
  R.badges = { kpi_badges: [...new Set(rv.kpis.map((k) => k.badge))], kpi_badge_count: rv.kpis.filter((k) => k.badge).length, thermo_source_shown: rv.source.length > 8 && rv.source === rv.thermo,
    verified_shown_anywhere: rv.verifiedAnywhere > 0, unverified: {} };
  for (const item of ["burn-rate ranges", "erosive screening", "retention screening"]) {
    const shown = rv.unverified.includes(item);
    let pop = { opens: false, says: false };
    if (shown) {
      await ev((it) => document.querySelector(`#solid-unverified .not-checked[data-unverified="${it}"]`).click(), item);
      await sleep(700);
      pop = await ev(() => { const p = document.querySelector(".cred-pop"); return { opens: !!p, says: !!p && /not checked at source/i.test(p.textContent) && /ESTIMATE|Estimate/.test(p.textContent) }; });
      await page.keyboard.press("Escape");
      await sleep(300);
    }
    R.badges.unverified[item] = { badge_shown: shown, popover_opens: pop.opens, says_not_verified: pop.says, ...(item === "burn-rate ranges" && RANGES_CHECKED ? { checked_at_source: true } : {}) };
  }
  cov("UX-SM3", "each item not checked at source has a badge that opens the credibility popover",
    Object.values(R.badges.unverified).every((u) => (u.checked_at_source ? !u.badge_shown : u.badge_shown && u.popover_opens && u.says_not_verified)), R.badges.unverified);
  await shot("solid", "Review", "dark");

  // ------------------------------------------------------------------ UX-SM4 Burnback
  await tab("solid", "Burnback");
  await waitFor(() => { const pg = window.__rs.shell.pages.get("solid"); return pg.test.burnback.view && pg.test.burnback.view.sets.length ? 1 : 0; });
  await sleep(1000);
  const bb = await ev((sel) => {
    const root = document.querySelector(sel);
    const pg = window.__rs.shell.pages.get("solid");
    const v = pg.test.burnback.view;
    const sl = root.querySelector("#solid-burnback-slider");
    return { sets: v.sets.length, levels: v.sets.map((s) => s.levels.length), methods: v.sets.map((s) => s.method), fmm: v.fmm_calls,
      slider: sl ? +sl.max : null, canvas: !!root.querySelector("#solid-burnback-canvas"), legend: !!root.querySelector(".burnback-legend canvas"),
      plots: [...root.querySelectorAll('.sheet[data-tab="Burnback"] figure.plot')].map((p) => p.id), picker: root.querySelectorAll(".burnback-pick [role=radio]").length };
  }, solidPg);
  cov("UX-SM4", "stored fronts for every distinct port (closed-form and fast-marching), slider over the stored levels", bb.sets >= 2 && bb.canvas && bb.slider === bb.levels[0] - 1 && bb.methods.some((m) => /fast-marching/.test(m)), bb);
  cov("UX-SM4", "time legend and burning area and Kn against web plots", bb.legend && bb.plots.includes("solid-plot-area") && bb.plots.includes("solid-plot-kn"), bb);
  cov("UX-SM4", "segment picker when segments have different ports", bb.picker === bb.sets, { picker: bb.picker, sets: bb.sets });
  // pick the finocyl set (fast-marching) for the animation
  const fmSet = bb.methods.findIndex((m) => /fast-marching/.test(m));
  if (bb.picker && fmSet >= 0) await ev((k) => document.querySelectorAll('.burnback-pick [role="radio"]')[k].click(), fmSet);
  await sleep(500);
  const h0 = await ev(() => { const t = window.__rs.shell.pages.get("solid").test.burnback; t.setLevel(0); return t.frameHash(); });
  const h1 = await ev(() => { const t = window.__rs.shell.pages.get("solid").test.burnback; t.setLevel(20); return t.frameHash(); });
  cov("UX-SM4", "the drawn frame changes with the level shown", h0 !== h1, { h0, h1 });
  const before = requests.length;
  const runs = [];
  for (let k = 0; k < 3; k++) runs.push(await ev(() => window.__rs.shell.pages.get("solid").test.burnback.measure(3.2)));
  // the shell polls /v1/status on its own all the time (engine dots); everything else counts
  const sinceStart = requests.slice(before).filter((u) => u.includes("/v1/"));
  const during = sinceStart.filter((u) => !/\/v1\/status(\?|$)/.test(u));
  const gpu = await ev(() => {
    try {
      const gl = document.createElement("canvas").getContext("webgl");
      const ext = gl && gl.getExtension("WEBGL_debug_renderer_info");
      return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : (gl ? gl.getParameter(gl.RENDERER) : "no WebGL");
    } catch (e) { return String(e); }
  });
  const bbAfter = (await api("GET", "/v1/solid/burnback")).body;
  R.perf.burnback = { runs, gpu_renderer: gpu, requests_while_playing: during.length, shell_status_polls_meanwhile: sinceStart.length - during.length,
    requests_seen: [...new Set(during.map((u) => new URL(u).pathname))], fmm_calls_while_playing: during.length === 0 && bbAfter.fmm_calls === 0 ? 0 : during.length + bbAfter.fmm_calls,
    frames_differ: h0 !== h1 && runs.every((x) => x.distinct_levels > 5), note: "fps = frames drawn per second while playing; each frame redraws every stored front up to the time shown; no request is made while playing" };
  cov("UX-SM4", "play animates the stored fronts without any request to the sidecar", during.length === 0 && runs.every((x) => x.distinct_levels > 5), { during: during.length, runs });
  await ev(() => window.__rs.shell.pages.get("solid").test.burnback.setLevel(22));
  await shot("solid", "Burnback", "dark");

  // ------------------------------------------------------------------ UX-SM6 Drawings
  await tab("solid", "Drawings");
  await waitFor(() => { const pg = window.__rs.shell.pages.get("solid"); return pg.test.drawings.view ? 1 : 0; });
  await sleep(800);
  const dw = await ev((sel) => {
    const root = document.querySelector(sel);
    const v = window.__rs.shell.pages.get("solid").test.drawings.view;
    return { drawings: v.drawings.map((d) => ({ id: d.id, entities: d.entities.length, drawn: (root.querySelector(`#solid-drawing-${d.id} svg.drawing-entities`) || { querySelectorAll: () => [] }).querySelectorAll(".dw").length,
      tb: [...(root.querySelectorAll(`#solid-drawing-${d.id} .drawing-title tr`) || [])].map((tr) => tr.firstChild.textContent) })),
    buttons: [...root.querySelectorAll('.sheet[data-tab="Drawings"] .export-btn')].map((b) => [b.dataset.kind, b.disabled]) };
  }, solidPg);
  cov("UX-SM6", "section and port drawings drawn from the DXF entity lists", dw.drawings.length === 2 && dw.drawings.every((d) => d.entities > 0 && d.drawn === d.entities), dw.drawings);
  cov("UX-SM6", "title block on each drawing (project, drawing, scale, units, date, revision, state)",
    dw.drawings.every((d) => ["Project", "Drawing", "Scale", "Units", "Date", "Revision", "State"].every((k) => d.tb.includes(k))), dw.drawings.map((d) => d.tb));
  cov("UX-SM6", "DXF, .eng, .rse and .csv export buttons enabled on a current result",
    ["dxf_section", "dxf_port", "eng", "rse", "csv"].every((k) => dw.buttons.some(([kk, dis]) => kk === k && !dis)), dw.buttons);
  for (const k of ["dxf_section", "eng"]) {
    await ev((k) => document.querySelector(`#solid-export-${k}`).click(), k);
    await sleep(900);
  }
  const toasts = await ev(() => [...document.querySelectorAll('.toast[data-kind="success"] .toast-line')].map((t) => t.textContent));
  cov("UX-SM6", "export from the page writes the files (toast with the saved path)", toasts.some((t) => SAVED("_section", "dxf").test(t)) && toasts.some((t) => SAVED("", "eng").test(t)), toasts);
  await shot("solid", "Drawings", "dark");

  // ------------------------------------------------------------------ Nozzle page
  // a failure here is recorded against UX-N1..N3 and the run goes on (laptop round 1 stopped here when
  // the installed sidecar lacked data/nozzle: GET /v1/nozzle/defaults failed and the page had no view)
  try {
  await nav("nozzle");
  const nzReady = await waitFor(() => { const pg = window.__rs.shell.pages.get("nozzle"); return pg && pg.test && pg.test.state.defs ? 1 : 0; }, null, 15000);
  if (!nzReady) {
    const why = await api("GET", "/v1/nozzle/defaults");
    throw new Error(`the Nozzle page has no defaults: GET /v1/nozzle/defaults -> ${why.status} ${JSON.stringify(why.body).slice(0, 300)}`);
  }
  await reloadNozzle();
  await sleep(600);
  const nzState = await runPrimary("nozzle");
  await reloadNozzle();
  await sleep(1500);
  const n1 = await ev((sel) => {
    const root = document.querySelector(sel);
    const v = window.__rs.shell.pages.get("nozzle").test.state.view;
    const svg = root.querySelector("#noz-contour-figure svg.nozzle-svg");
    return { status: v.status, walls: svg ? svg.querySelectorAll(".nz-wall").length : 0, stations: svg ? svg.querySelectorAll(".nz-station").length : 0,
      kpis: [...root.querySelectorAll(".kpi")].map((k) => [k.querySelector(".kpi-label").textContent, k.querySelector(".kpi-value").textContent]),
      linked: [...root.querySelectorAll("#card-noz-geometry .linked")].length, owner: v.geometry_owner.module, type: v.geometry.type,
      anglePlot: !!root.querySelector("#noz-plot-angle canvas") };
  }, nozPg);
  cov("UX-N1", "nozzle solved from the motor: wall drawn to scale (both walls, stations) and the wall-angle plot", nzState === "solved" && n1.walls === 2 && n1.stations >= 3 && n1.anglePlot, n1);
  cov("UX-N1", "throat, exit and half angle are the motor's shared inputs (linked fields)", n1.owner === "solid" && n1.linked === 3, { owner: n1.owner, linked: n1.linked });
  cov("UX-N1", "KPIs: area ratio, exit Mach, length, Cf, exit pressure, Isp", n1.kpis.length === 6 && n1.kpis.every(([, v]) => v && v !== "—"), n1.kpis);
  // switch to a bell: the contour is redrawn from the preview before solving, with the table badge
  await ev(() => [...document.querySelectorAll('#card-noz-contour [role="radio"]')].find((b) => b.dataset.value === "bell").click());
  await sleep(1500);
  const bell = await ev((sel) => {
    const root = document.querySelector(sel);
    const S = window.__rs.shell.pages.get("nozzle").test.state;
    return { previewType: S.preview && S.preview.geometry ? S.preview.geometry.type : null, badge: !!root.querySelector('#noz-table-badge .not-checked'),
      caption: (root.querySelector("#noz-contour-figure .figure-fill > p") || {}).textContent || "", fraction: !!root.querySelector("#in-noz-bell_fraction") };
  }, nozPg);
  cov("UX-N1", "bell contour previewed at once (Sutton Table 3-4 angles, marked not checked at the printed source)", bell.previewType === "bell" && bell.badge && bell.fraction && /bell/i.test(bell.caption), bell);
  await runPrimary("nozzle");
  await reloadNozzle();
  await sleep(1500);
  const n2 = await ev((sel) => {
    const root = document.querySelector(sel);
    const v = window.__rs.shell.pages.get("nozzle").test.state.view;
    const labels = [...root.querySelectorAll(".screen-label")].map((l) => ({ c: l.dataset.criterion, tag: (l.querySelector(".screening-tag") || {}).textContent, badge: (l.querySelector("[data-badge]") || { dataset: {} }).dataset.badge }));
    const rows = root.querySelectorAll("#noz-screening-table tbody tr:not(.pad)").length;
    return { labels, rows, altitudes: v.inputs.altitudes_m.length, agree: (root.querySelector("#noz-motor-agreement") || {}).textContent || "", motorAgrees: v.screening.motor ? v.screening.motor.agrees : null,
      mach: !!root.querySelector("#noz-plot-mach canvas"), p: !!root.querySelector("#noz-plot-p canvas"), thrust: !!root.querySelector("#noz-plot-thrust canvas"), isp: !!root.querySelector("#noz-plot-isp canvas"),
      type: v.geometry.type };
  }, nozPg);
  cov("UX-N2", "Mach number and p/pc along the axis (quasi-1D)", n2.mach && n2.p, n2);
  cov("UX-N2", "Summerfield and Schmucker screening, both labelled Screening and ESTIMATE", n2.labels.length === 2 && n2.labels.every((l) => l.tag === "Screening" && l.badge === "ESTIMATE"), n2.labels);
  cov("UX-N2", "screening rows: sea level and every chosen altitude", n2.rows === n2.altitudes + 1, { rows: n2.rows, altitudes: n2.altitudes });
  cov("UX-N2", "the Nozzle page's Summerfield call agrees with the motor's separation warning", n2.motorAgrees === true && /agrees with/.test(n2.agree), n2.agree);
  cov("UX-N2", "thrust and Isp against altitude", n2.thrust && n2.isp, n2);
  // add an altitude through the page: one more screening row
  await ev(() => document.getElementById("noz-add-altitude").click());
  await sleep(800);
  await runPrimary("nozzle");
  await reloadNozzle();
  await sleep(1200);
  const rows2 = await ev((sel) => document.querySelectorAll(`${sel} #noz-screening-table tbody tr:not(.pad)`).length, nozPg);
  cov("UX-N2", "an altitude added on the page adds a screening row after solving", rows2 === n2.rows + 1, { before: n2.rows, after: rows2 });
  await shot("nozzle", "Contour", "dark");
  await tab("nozzle", "Export");
  await sleep(1000);
  const n3 = await ev((sel) => {
    const root = document.querySelector(sel);
    const S = window.__rs.shell.pages.get("nozzle").test.state;
    const facts = Object.fromEntries([...root.querySelectorAll("#noz-export-facts dt")].map((dt) => [dt.textContent, dt.nextElementSibling.textContent]));
    return { drawn: root.querySelectorAll("#noz-export-figure svg.drawing-entities .dw").length, entities: S.exp ? S.exp.entities.length : 0, facts, hash: S.exp ? S.exp.hash : null,
      buttons: [...root.querySelectorAll("#noz-export-figure .export-btn")].map((b) => [b.dataset.kind, b.disabled]) };
  }, nozPg);
  cov("UX-N3", "DXF preview is the entity list the file will hold, with units, point count and hash", n3.drawn === n3.entities && n3.entities > 0 && n3.facts["Units in the file"] === "millimetres" && +n3.facts.Points > 50 && n3.facts["Content hash"] === n3.hash, n3);
  await ev(() => document.getElementById("noz-export-dxf").click());
  await sleep(1000);
  const nt = await ev(() => [...document.querySelectorAll('.toast[data-kind="success"] .toast-line')].map((t) => t.textContent));
  cov("UX-N3", "DXF export from the page writes the file", nt.some((t) => SAVED("_nozzle", "dxf").test(t)), nt);
  await shot("nozzle", "Export", "dark");
  // back to a cone for the rest of the run (the motor's own geometry is unchanged by the contour)
  await ev(() => [...document.querySelectorAll('#card-noz-contour [role="radio"]')].find((b) => b.dataset.value === "conical").click());
  await sleep(800);
  await tab("nozzle", "Contour");
  } catch (e) {
    for (const id of ["UX-N1", "UX-N2", "UX-N3"]) cov(id, `Nozzle page section could not run: ${String(e.message || e).slice(0, 300)}`, false);
    R.notes.push(`nozzle section: ${String(e.stack || e).slice(0, 800)}`);
  }

  // ------------------------------------------------------------------ T1 stale test, from the Solid Motor page and from the Nozzle page
  await runPrimary("nozzle");
  await nav("solid");
  if ((await modState("solid")) !== "solved") await runPrimary("solid");
  const beforeStale = { solid: await modState("solid"), nozzle: await modState("nozzle") };
  await tab("solid", "Define");
  const throat0 = (await solidInputs()).nozzle.throat_diameter_m;
  await typeInto("#in-solid-nozzle-throat_diameter_m", `${(1000 * throat0 + 0.5).toFixed(2)} mm`);
  await waitFor(() => { const s = window.__rs.project.project.status; return s && s.modules.solid.status === "stale" ? 1 : 0; }, null, 5000);
  await tab("solid", "Review");
  await sleep(800);
  const afterSolid = await ev((sel) => ({ badge: !!document.querySelector(`${sel} .results-state .badge[data-state="stale"]`), dimmed: !!document.querySelector(`${sel} .results.stale`),
    banner: !!document.querySelector(`${sel} .sheet[data-tab="Review"] .sheet-banner .banner, ${sel} .sheet[data-tab="Review"] .sheet-banner [role]`) }), solidPg);
  const primaryStale = await primaryText();
  await nav("nozzle");
  await sleep(800);
  const nozBadge = await ev((sel) => !!document.querySelector(`${sel} .results-state .badge[data-state="stale"]`), nozPg);
  await nav("propellants");
  await waitFor(() => !!document.querySelector("#card-prop-losses"), null, 10000);
  await sleep(1200);
  const lossNote = await ev(() => [...document.querySelectorAll("#card-prop-losses p")].some((p) => /its result is stale/.test(p.textContent)));
  const afterThroat = { solid: await modState("solid"), nozzle: await modState("nozzle"), review_badge_stale: afterSolid.badge, review_dimmed: afterSolid.dimmed,
    primary_text: primaryStale, nozzle_page_badge_stale: nozBadge, loss_inputs_stale_note: lossNote };
  // ------------------------------------------------------------------ L1 Propellants loss inputs (read-only, from the project)
  const li = (await api("GET", "/v1/propellants/loss-inputs")).body;
  const proj = await solidInputs();
  const lossUi = await ev(() => {
    const out = {};
    for (const k of ["half_angle_rad", "throat_diameter_m", "time_s", "lstar_m"]) {
      const f = document.getElementById(`in-loss-${k}`);
      const wrap = f && f.closest(".field");
      out[k] = { ro: !!f && f.readOnly, value: wrap && wrap.getValue ? wrap.getValue() : null };
    }
    const lay = (window.__rs.prefs.pageLayout("propellants") || {}).losses || {};
    return { out, layoutKeys: Object.keys(lay) };
  });
  const near = (a, b) => typeof a === "number" && typeof b === "number" && Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(b));
  R.loss_inputs = { from: li.from, read_only: Object.fromEntries(Object.entries(lossUi.out).map(([k, v]) => [k, v.ro])),
    values_match_project: near(lossUi.out.throat_diameter_m.value, proj.nozzle.throat_diameter_m) && near(lossUi.out.half_angle_rad.value, proj.nozzle.half_angle_rad ?? 0.2617993877991494)
      && near(lossUi.out.time_s.value, li.time_s) && near(lossUi.out.lstar_m.value, li.lstar_m),
    page_layout_keeps_copy: lossUi.layoutKeys.some((k) => ["half_angle_rad", "throat_diameter_m", "throat_diameter_mean_m", "time_s", "lstar_m"].includes(k)),
    shown: lossUi.out, project_throat_m: proj.nozzle.throat_diameter_m };
  // solve again: Review clears
  await nav("solid");
  await tab("solid", "Review");
  await runPrimary("solid");
  await sleep(1200);
  const afterSolve = { solid: await modState("solid"),
    review_badge_stale: await ev((sel) => !!document.querySelector(`${sel} .results-state .badge[data-state="stale"]`), solidPg) };
  // the same change from the Nozzle page marks the motor stale too; undo clears it
  await nav("nozzle");
  await runPrimary("nozzle");
  await sleep(600);
  const throat1 = (await solidInputs()).nozzle.throat_diameter_m;
  await typeInto("#in-noz-throat_diameter_m", `${(1000 * throat1 - 0.5).toFixed(2)} mm`);
  await waitFor(() => { const s = window.__rs.project.project.status; return s && s.modules.solid.status === "stale" ? 1 : 0; }, null, 5000);
  const fromNozzle = { solid: await modState("solid"), nozzle: await modState("nozzle"), motor_throat_m: (await solidInputs()).nozzle.throat_diameter_m };
  await api("POST", "/v1/project/undo");
  await refresh();
  await sleep(600);
  const undone = { solid: await modState("solid"), nozzle: await modState("nozzle") };
  R.stale = { before: beforeStale, edited_on: "solid", after_throat: afterThroat, after_solve: afterSolve, from_nozzle_page: fromNozzle, after_undo: undone,
    also_from_other_page: fromNozzle.solid === "stale" && fromNozzle.nozzle === "stale" && Math.abs(fromNozzle.motor_throat_m - (throat1 - 0.0005)) < 1e-9 && undone.solid === "solved" };
  log(`stale: ${JSON.stringify(R.stale.after_throat)}`);

  // ------------------------------------------------------------------ P2: page switches during a running job; UI cancel
  await nav("solid");
  await tab("solid", "Define");
  await nudge();
  await clickPrimary();
  await waitFor(() => { const j = window.__rs.shell.primaryJob; return j && !j.finished && j.id ? 1 : 0; }, null, 5000, 20);
  const switches = [];
  for (const id of ["nozzle", "propellants", "home", "solid", "nozzle", "solid", "propellants", "solid"]) switches.push(await ev(async (id) => {
    const t0 = performance.now();
    const shown = new Promise((r) => addEventListener("rs:pageshown", () => r(), { once: true }));
    location.hash = `#/${id}`;
    await Promise.race([shown, new Promise((r) => setTimeout(r, 4000))]);
    return performance.now() - t0;
  }, id));
  const stillRunning = await ev(() => { const j = window.__rs.shell.primaryJob; return !!j && !j.finished; });
  R.perf.page_switch_during_job_ms = switches;
  R.perf.job_running_during_switches = stillRunning;
  await waitModule("solid", ["solved", "failed"]);
  R.perf.ui_cancel = {};
  for (const kind of ["solid.simulate", "solid.size"]) {
    if (kind === "solid.size") {
      const inp = await solidInputs();
      inp.mode = "sizing";
      inp.sizing = { total_impulse_Ns: 900.0, burn_time_s: 1.6, max_pc_Pa: 6.0e6, grain_od_m: 0.05 };
      await api("POST", "/v1/project/inputs", { module: "solid", inputs: inp });
      await refresh();
      await waitMode("sizing");
      await sleep(400);
    } else await nudge();
    const stateBefore = await modState("solid");
    await clickPrimary();
    const shown = await waitFor(() => { const j = window.__rs.shell.primaryJob; return j && !j.finished && document.querySelector("#primary .pbtn.running") && document.querySelector("#primary .cancel-btn") ? 1 : 0; }, null, 5000, 20);
    await sleep(350);
    const c = await ev(async () => {
      const j = window.__rs.shell.primaryJob;
      if (!j || j.finished) return { state: j ? j.state : null, cancel_ms: null, kind: j ? j.kind : null };
      const t0 = performance.now();
      document.querySelector("#primary .cancel-btn").click();
      while (!j.finished && performance.now() - t0 < 5000) await new Promise((r) => setTimeout(r, 2));
      return { state: j.state, cancel_ms: performance.now() - t0, kind: j.kind };
    });
    await sleep(800);
    const stateAfter = await modState("solid");
    R.perf.ui_cancel[kind] = { ...c, cancel_button_shown: !!shown, progress_shown: !!shown, state_before: stateBefore, state_after: stateAfter,
      nothing_stored: stateBefore === stateAfter, note: "the run store is checked on the engine side (verify_T9 J1)" };
  }
  // back to grain definition, solved (for the screenshots)
  {
    const inp = await solidInputs();
    inp.mode = "grain";
    await api("POST", "/v1/project/inputs", { module: "solid", inputs: inp });
    await refresh();
    await waitMode("grain");
    await sleep(400);
    await runPrimary("solid");
    await nav("nozzle");
    await runPrimary("nozzle");
  }
  log(`switches ${switches.map((x) => x.toFixed(0)).join(", ")} ms; preview ${R.perf.preview_ms.map((x) => x.toFixed(1)).join(", ")} ms; cancel ${JSON.stringify(R.perf.ui_cancel)}`);

  // ------------------------------------------------------------------ Light theme screenshots
  await setTheme("light");
  await nav("solid");
  for (const t of ["Define", "Review", "Burnback", "Drawings"]) {
    await tab("solid", t);
    if (t === "Burnback") await ev(() => window.__rs.shell.pages.get("solid").test.burnback.setLevel(22));
    await shot("solid", t, "light");
  }
  await nav("nozzle");
  for (const t of ["Contour", "Export"]) { await tab("nozzle", t); await shot("nozzle", t, "light"); }
  await setTheme("dark");
  await tab("nozzle", "Contour");

  // ------------------------------------------------------------------ wrap up
  await api("POST", "/v1/project/new", { name: "Untitled" });
  await refresh();
  R.all_console_errors = allErrors.filter((e) => !/422 \(Unprocessable|409 \(Conflict/.test(e));
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext };
  // the product name stays out of result files (verify_T0 C4): export paths can contain it
  const name = await ev(() => (window.__rs.shell.app || {}).name || "");
  // and the user's home folder stays out of them too (export paths are under it)
  const home = HOME;
  const redactStr = (x) => { let y = name ? x.split(name).join("<APP_NAME>") : x; if (home && home.length > 3) y = y.split(home).join("~"); return y; };
  const redact = (x) => (typeof x === "string" ? redactStr(x)
    : Array.isArray(x) ? x.map(redact) : x && typeof x === "object" ? Object.fromEntries(Object.entries(x).map(([k, v]) => [k, redact(v)])) : x);
  return redact(R);
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page);
    fs.writeFileSync(path.join(OUT, "ui", "e2e.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.coverage).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    const fps = (R.perf.burnback || { runs: [] }).runs.map((x) => x.fps.toFixed(0)).join(", ");
    log(`e2e_T9: ${R.screenshots.length} screenshots, ${Object.values(R.coverage).flat().length} assertions, ${fails.length} failed; burnback ${fps} fps on ${(R.perf.burnback || {}).gpu_renderer}; ${R.all_console_errors.length} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await handle.close();
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T9: could not run: ${e.stack || e}`);
    try { if (handle) await handle.close(); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
