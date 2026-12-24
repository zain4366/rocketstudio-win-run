#!/usr/bin/env node
// e2e_T6.cjs - T6 end-to-end run of the UI (UI_SPEC 11 checks 2, 4, 5, 6 UI side, 8 in-page; UX-PF1)
// and the chart benchmark (A8). Playwright over CDP into the installed app's WebView2 window on the
// laptop (source "webview2"), or a local Chrome against the development sidecar in the cloud
// (source "chrome-cloud", which verify_T6 never counts).
//
// Usage
//   node e2e_T6.cjs --cdp 9333 --out results/T6 --source webview2            (UI run)
//   node e2e_T6.cjs --cdp 9333 --out results/T6 --source webview2 --bench    (chart benchmark page)
//   node e2e_T6.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// playwright-core is found through PLAYWRIGHT_CORE (path to the package folder), else require().
// Writes <out>/ui/e2e.json + gallery PNGs, or <out>/bench/bench.json. Exit 0 when the run finished
// (the checks themselves are judged by verify_T6), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T6");
const SOURCE = args.source || "unknown";
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
const SIZES = [[1280, 720], [1536, 864], [1920, 1080]];
const COMPONENTS = Array.from({ length: 19 }, (_, i) => `UX-C${i + 1}`);
const T6_IDS = [...[1, 2, 3, 4, 5, 6].map((i) => `UX-P${i}`), ...[1, 2, 3, 4, 5, 6, 7, 8].map((i) => `UX-T${i}`),
  ...[1, 2, 3, 4, 5, 6, 7, 8, 9].map((i) => `UX-S${i}`), ...COMPONENTS, ...[1, 2, 3, 4, 5, 6, 7].map((i) => `UX-X${i}`),
  "UX-K1", ...[1, 2, 3, 4].map((i) => `UX-A${i}`)];
const PAGE_OF = { solid: "solid", flight: "flight", mc: "monte-carlo", structures: "structures", design: "designer", aero: "aero" };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);

function loadPlaywright() {
  const tries = [process.env.PLAYWRIGHT_CORE, "playwright-core", "playwright"].filter(Boolean);
  for (const t of tries) {
    try { const m = require(t); if (m.chromium) return { pw: m, from: t, version: safeVersion(t) }; } catch (_) { /* next */ }
  }
  throw new Error(`playwright-core not found (tried ${tries.join(", ")}); set PLAYWRIGHT_CORE`);
}
function safeVersion(t) {
  try { return require(path.join(t, "package.json")).version; } catch (_) {
    try { return require(`${t}/package.json`).version; } catch (__) { return null; }
  }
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
          if (/^http:\/\/127\.0\.0\.1:\d+\//.test(u) && !u.includes("/auth")) return { browser, page: p, close: async () => { /* leave the app running */ } };
        }
      }
      await sleep(500);
    }
    throw new Error("the app window never reached the sidecar page");
  }
  const browser = await chromium.launch({ executablePath: args.chrome, headless: true,
    args: ["--no-sandbox", "--disable-background-networking", "--disable-component-update", "--no-first-run"] });
  const page = await browser.newPage({ viewport: { width: 1536, height: 864 } });
  await page.goto(args.url);
  return { browser, page, close: () => browser.close() };
}

// ------------------------------------------------------------------------------------------ bench
async function runBench(page) {
  const origin = new URL(page.url()).origin;
  await page.goto(`${origin}/static/bench/index.html`);
  await page.waitForFunction(() => typeof window.runBench === "function", null, { timeout: 30000 });
  log("bench: running (about 3-8 minutes)");
  const res = await page.evaluate(() => window.runBench(), null);
  res.source = SOURCE;
  const dir = path.join(OUT, "bench");
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "bench.json"), JSON.stringify(res, null, 1) + "\n");
  for (const [k, v] of Object.entries(res.libs)) {
    log(`bench ${k}: ${v.error || ""}`, (v.runs || []).map((r) => `${(r.panzoom_fps || 0).toFixed(1)}/${(r.hover_fps || 0).toFixed(1)} fps${r.error ? ` (${r.error})` : ""}`).join(", "));
  }
  log(`bench renderer: ${res.gpu_renderer}`);
  await page.goto(`${origin}/`);
}

// ------------------------------------------------------------------------------------------ e2e
async function runE2E(page) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, date: new Date().toISOString(), origin_port: Number(new URL(origin).port),
    screenshots: [], extras: [], keyboard: {}, requests: {}, page_switch: {}, jobs: {}, stale: {}, coverage: {}, notes: [] };
  const cov = (id, what, ok, detail) => { (R.coverage[id] = R.coverage[id] || []).push({ what, ok: !!ok, ...(detail !== undefined ? { detail } : {}) }); };
  const ev = (fn, arg) => page.evaluate(fn, arg);
  const key = (k) => page.keyboard.press(k);
  // console errors and every request the page makes (O1 in-page part)
  let consoleErrors = [];
  const allErrors = [];
  page.on("console", (m) => { if (m.type() === "error") { consoleErrors.push(m.text()); allErrors.push(m.text()); } });
  page.on("pageerror", (e) => { consoleErrors.push(`pageerror: ${e.message}`); allErrors.push(`pageerror: ${e.message}`); });
  const requests = [];
  page.on("request", (r) => requests.push(r.url()));
  page.on("websocket", (w) => requests.push(w.url()));
  const visited = new Set();
  let mouseUsed = false;
  const mouse = page.mouse;
  for (const m of ["move", "click", "down", "up", "wheel", "dblclick"]) {
    const orig = mouse[m].bind(mouse);
    mouse[m] = (...a) => { mouseUsed = true; return orig(...a); };
  }
  const cdp = await page.context().newCDPSession(page);
  const setSize = async (w, h) => {
    await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: false });
    await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r()))));
    await sleep(150);
  };
  const api = (method, p, body) => ev(async ([m, pp, b]) => {
    const r = await fetch(pp, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, p, body]);
  const nav = async (id) => {
    visited.add(id);
    await ev(async (id) => {
      if (location.hash === `#/${id}` && document.querySelector(`.page[data-page-id="${id}"]:not([hidden])`)) return;
      const shown = new Promise((r) => addEventListener("rs:pageshown", () => r(), { once: true }));
      location.hash = `#/${id}`;
      await Promise.race([shown, new Promise((r) => setTimeout(r, 4000))]);
    }, id);
    await sleep(100);
  };
  const focusSel = (sel) => ev((s) => { const e = document.querySelector(s); if (!e) return false; e.scrollIntoView({ block: "center" }); e.focus(); return document.activeElement === e; }, sel);
  const waitFn = async (fn, arg, timeout = 5000) => { try { await page.waitForFunction(fn, arg, { timeout, polling: 50 }); return true; } catch (_) { return false; } };
  const refreshProject = () => ev(() => window.__rs.project.refresh());
  const setPrefs = (p) => ev((p) => window.__rs.prefs.set(p, { save: false }), p);
  const galleryReady = () => waitFn(() => document.querySelectorAll('.page[data-page-id="gallery"] .plot-canvas canvas').length >= 4
    && document.querySelectorAll('.page[data-page-id="gallery"] .kpi').length >= 5, null, 15000);

  await page.waitForFunction(() => window.__rs && document.querySelector("#sidebar .nav-item"), null, { timeout: 60000 });
  const origPrefs = (await api("GET", "/v1/prefs")).body;
  await setPrefs({ theme: "dark", accent: "blue", zoom: 1, density: "comfortable", reduce_motion: false, sidebar_collapsed: false, unit_system: "SI", unit_overrides: {} });
  await setSize(1536, 864);
  const status0 = (await api("GET", "/v1/status")).body;
  R.app_version = status0.app && status0.app.version;
  R.engines = Object.fromEntries(Object.entries(status0.engines || {}).map(([k, v]) => [k, v.state]));
  R.user_agent = await ev(() => navigator.userAgent);

  // ------------------------------------------------------------------ shell structure (UX-S2..S5)
  await nav("home");
  const shellInfo = await ev(() => {
    const groups = [...document.querySelectorAll("#sidebar .nav-group")].map((g) => g.getAttribute("aria-label"));
    const dots = [...document.querySelectorAll("#sidebar .nav-item .state-dot")].map((d) => d.getAttribute("aria-label"));
    const eng = [...document.querySelectorAll("#sidebar .engine-dot")].map((d) => d.getAttribute("aria-label"));
    const top = [...document.querySelectorAll("#topbar [aria-label]")].map((e) => e.getAttribute("aria-label"));
    return { groups, dots, eng, top, foot: (document.querySelector("#sidebar .footer-note") || {}).textContent || "",
      status: document.getElementById("statusbar").textContent, crumb: (document.querySelector(".breadcrumb") || {}).textContent || "",
      primary: !!document.querySelector("#primary") };
  });
  cov("UX-S2", "engine status dots with labels in the sidebar footer", shellInfo.eng.length === 3 && shellInfo.eng.every((l) => / — /.test(l)), shellInfo.eng);
  cov("UX-S2", "shell_visible mark recorded by the sidecar", !!(status0.marks && status0.marks.shell_visible));
  cov("UX-S3", "sidebar groups Home, Propulsion, Vehicle, Flight, Fly day, CFD, Workspace (Full mode)",
    JSON.stringify(shellInfo.groups) === JSON.stringify(["Home", "Propulsion", "Vehicle", "Flight", "Fly day", "CFD", "Workspace"]), shellInfo.groups);
  cov("UX-S3", "footer card 'All calculations stay on this device'", /stay on this device/.test(shellInfo.foot));
  const needTop = ["Open project (Ctrl+O)", "Save (Ctrl+S)", "Save as (Ctrl+Shift+S)", "Simple or Full mode", "Verification badges legend"];
  cov("UX-S4", "top bar: breadcrumb, open, save, save as, undo, redo, mode switch, unit pill, badge legend, primary slot",
    needTop.every((t) => shellInfo.top.includes(t)) && shellInfo.top.some((t) => t.startsWith("Undo")) && shellInfo.top.some((t) => t.startsWith("Unit system"))
    && shellInfo.crumb.includes("Home") && shellInfo.primary, shellInfo.top);
  cov("UX-S5", "status bar: last action, warnings, GPU, units, autosave, offline",
    ["Ready", "warning", "Units", "Autosave", "Offline"].every((t) => shellInfo.status.includes(t)), shellInfo.status);

  // ------------------------------------------------------------------ X4 undo depth, then the demo project
  await api("POST", "/v1/project/demo");
  for (let k = 0; k < 105; k++) await api("POST", "/v1/project/inputs", { module: "recovery", set: { main_deploy_m: 100 + k } });
  const st105 = (await api("GET", "/v1/project/status")).body;
  cov("UX-X4", "undo history keeps the last 100 edits (105 made)", st105.undo === 100, st105.undo);
  await api("POST", "/v1/project/demo");
  await refreshProject();

  // ------------------------------------------------------------------ P1 page switch (3 rounds, Full mode)
  const order = await ev(() => {
    const st = window.__rs.project.project.status;
    return [...document.querySelectorAll("#sidebar .nav-item")].map((a) => a.dataset.page).filter(Boolean);
  });
  const samples = [];
  const slow = [];
  for (let round = 0; round < 3; round++) {
    for (const id of order) {
      if (id === (await ev(() => (location.hash.replace(/^#\/?/, "") || "home")))) continue;
      visited.add(id);
      const got = await ev(async (id) => {
        // diagnostics only (not gated): the long animation frames inside a slow switch, so a laptop run says what took the time
        const frames = [];
        let obs = null;
        try {
          obs = new PerformanceObserver((l) => { for (const e of l.getEntries()) frames.push(e); });
          obs.observe({ type: "long-animation-frame", buffered: false });
        } catch (_) { obs = null; }
        const t0 = performance.now();
        const p = new Promise((r) => addEventListener("rs:pageshown", () => r(performance.now() - t0), { once: true }));
        location.hash = `#/${id}`;
        const ms = await Promise.race([p, new Promise((r) => setTimeout(() => r(null), 3000))]);
        await new Promise((r) => setTimeout(r, 30));
        if (obs) obs.disconnect();
        const loaf = ms !== null && ms > 100 ? frames.filter((e) => e.startTime + e.duration >= t0).map((e) => ({
          start_ms: Math.round(e.startTime - t0), duration_ms: Math.round(e.duration), blocking_ms: Math.round(e.blockingDuration || 0),
          render_ms: e.renderStart ? Math.round(e.startTime + e.duration - e.renderStart) : null,
          style_layout_ms: e.styleAndLayoutStart ? Math.round(e.startTime + e.duration - e.styleAndLayoutStart) : null,
          scripts: (e.scripts || []).map((x) => ({ fn: x.sourceFunctionName || x.invoker || "", src: String(x.sourceURL || "").split("/").pop(), ms: Math.round(x.duration) })).slice(0, 8) })) : null;
        return { ms, loaf };
      }, id);
      const ms = got.ms;
      samples.push(ms === null ? 9999 : ms);
      if (got.loaf) slow.push({ page: id, round, ms: Math.round(ms), frames: got.loaf });
      await sleep(60);
    }
  }
  R.page_switch = { rounds: 3, pages: order.length, samples_ms: samples, max_ms: Math.max(...samples), slow_over_100ms: slow };
  for (const x of slow) log(`slow switch ${x.page} (round ${x.round + 1}) ${x.ms} ms: ${JSON.stringify(x.frames).slice(0, 400)}`);
  log(`page switch: ${samples.length} switches, max ${R.page_switch.max_ms.toFixed(1)} ms`);

  // ------------------------------------------------------------------ X1 stale state, UI side (UI_SPEC 11.6)
  await nav("solid");
  const throatSel = "#in-solid-solid-throat_diameter_m";
  await waitFn((s) => !!document.querySelector(s), throatSel, 8000);
  const readDots = () => ev((map) => {
    const out = {}, aria = {};
    for (const [m, pid] of Object.entries(map)) {
      const d = document.querySelector(`#sidebar .nav-item[data-page="${pid}"] .state-dot`);
      out[m] = d ? d.dataset.state : null;
      aria[m] = d ? d.getAttribute("aria-label") : null;
    }
    return { out, aria };
  }, PAGE_OF);
  const before = await readDots();
  const edited = await focusSel(throatSel);
  await page.keyboard.press("Control+a");
  await page.keyboard.type("14 mm");
  await key("Enter");
  await waitFn(() => { const d = document.querySelector('#sidebar .nav-item[data-page="solid"] .state-dot'); return d && d.dataset.state === "stale"; }, null, 5000);
  await sleep(300);
  const after = await readDots();
  const titles = await ev(() => Object.fromEntries([...document.querySelectorAll("#sidebar .nav-item")].map((a) => [a.dataset.page, a.querySelector(".nav-label").textContent])));
  const ariaOk = Object.entries(PAGE_OF).every(([m, pid]) => after.aria[m] === `${titles[pid]} — ${after.out[m]}`);
  const resInfo = await ev(() => ({ badge: !!document.querySelector('.page[data-page-id="solid"]:not([hidden]) .results-state .badge[data-state="stale"]'),
    primary: ((document.querySelector("#primary .primary-action") || {}).textContent || "").trim(),
    dimmed: !!document.querySelector('.page[data-page-id="solid"] .results.stale') }));
  await focusSel(throatSel);
  await key("Control+z");
  await waitFn(() => { const d = document.querySelector('#sidebar .nav-item[data-page="solid"] .state-dot'); return d && d.dataset.state === "solved"; }, null, 5000);
  await sleep(300);
  const undone = await readDots();
  R.stale = { before: before.out, after: after.out, after_undo: undone.out, aria: after.aria, aria_ok: ariaOk, badge_shown: resInfo.badge,
    primary_text: resInfo.primary, results_dimmed: resInfo.dimmed, edited_by_input: edited };
  const staleOk = ["solid", "flight", "mc", "structures"].every((m) => after.out[m] === "stale") && after.out.design === "solved" && after.out.aero === "solved"
    && Object.values(undone.out).every((s) => s === "solved") && ariaOk && resInfo.badge && resInfo.primary === "Solve again";
  cov("UX-X1", "throat edit -> solid, flight, MC, structures stale; designer, aero solved; Stale badge; Solve again; undo -> solved", staleOk, R.stale);
  cov("UX-P3", "a stale result shows a Stale badge and dimmed values", resInfo.badge && resInfo.dimmed);
  cov("UX-A3", "sidebar dots carry their state in text (aria-label), not colour only", ariaOk);
  cov("UX-C1", "typed '14 mm' in the throat field changed the project (exact SI through the T5 parser)", edited && after.out.solid === "stale");
  log(`stale: ${staleOk ? "ok" : "FAILED"} ${JSON.stringify(after.out)}`);

  // layout on a working page (UX-P1, UX-S6, UX-S7)
  const lay = await ev(() => {
    const pg = document.querySelector('.page[data-page-id="solid"]');
    const inp = pg.querySelector(".input-col").getBoundingClientRect();
    const res = pg.querySelector(".results").getBoundingClientRect();
    const prim = document.querySelector("#primary").getBoundingClientRect();
    return { inputLeft: inp.left, resLeft: res.left, primRight: prim.right, W: innerWidth, inputW: inp.width,
      tabs: [...pg.querySelectorAll(".subtab")].map((t) => t.textContent), sel: [...pg.querySelectorAll(".subtab")].findIndex((t) => t.getAttribute("aria-selected") === "true") };
  });
  cov("UX-P1", "inputs left, results right, primary action at the top right", lay.inputLeft < lay.resLeft && lay.primRight > lay.W - 40, lay);
  await focusSel('.page[data-page-id="solid"] .splitter');
  await key("ArrowRight");
  const splitNow = await ev(() => +document.querySelector('.page[data-page-id="solid"] .splitter').getAttribute("aria-valuenow"));
  await key("ArrowLeft");
  cov("UX-S6", "splitter resizes the input column from the keyboard (380 -> 396 px) within 320-520", splitNow === Math.round(lay.inputW) + 16 || splitNow === 396, splitNow);
  cov("UX-S6", "layout presets menu present", await ev(() => !!document.querySelector('.page[data-page-id="solid"] [aria-label="Layout presets"]')));
  cov("UX-S7", "Solid Motor sub-tabs Define, Review, Burnback, Port flow, Drawings", JSON.stringify(lay.tabs) === JSON.stringify(["Define", "Review", "Burnback", "Port flow", "Drawings"]), lay.tabs);
  await ev(() => document.querySelector('.page[data-page-id="solid"] .results').focus());
  await key("Control+Tab");
  await sleep(150);
  const tabSel = await ev(() => [...document.querySelectorAll('.page[data-page-id="solid"] .subtab')].findIndex((t) => t.getAttribute("aria-selected") === "true"));
  cov("UX-S7", "Ctrl+Tab moves to the next sub-tab", tabSel === 1, tabSel);
  await key("Control+Shift+Tab");

  // P4 empty state with a button (no dead ends): every page that has no data in this project. The hybrid page was the one looked at until T20 built it
  const empties = [];
  for (const id of ["liquid", "hybrid", "optimize", "flowfield"]) {
    await nav(id);
    empties.push(await ev((id) => { const e = [...document.querySelectorAll(`.page[data-page-id="${id}"] .empty`)].filter((x) => x.offsetParent);
      return { id, empty: e.length, button: e.filter((x) => x.querySelector(".btn.primary")).length }; }, id));
  }
  cov("UX-P4", "a page without data shows an empty state with a button", empties.some((e) => e.empty) && empties.every((e) => e.button === e.empty), empties);

  // S9 Simple / Full by keyboard
  await nav("home");
  await focusSel('#mode-switch [aria-checked="true"]');
  await key("ArrowLeft");
  await waitFn(() => window.__rs.project.project.status && window.__rs.project.project.status.mode === "simple", null, 4000);
  await sleep(200);
  const simplePages = await ev(() => [...document.querySelectorAll("#sidebar .nav-item")].map((a) => a.dataset.page));
  const hiddenOk = ["propellants", "liquid", "solid", "hybrid", "nozzle", "test-data", "flowfield", "optimize", "explorer"].every((p) => !simplePages.includes(p));
  const shownOk = ["certification", "flight-card", "motor-library", "designer", "flight"].every((p) => simplePages.includes(p));
  await focusSel('#mode-switch [aria-checked="true"]');
  await key("ArrowRight");
  await waitFn(() => window.__rs.project.project.status.mode === "full", null, 4000);
  const fullBack = await ev(() => document.querySelectorAll("#sidebar .nav-item").length);
  cov("UX-S9", "Simple hides the propulsion design pages, CFD, Optimize and Explorer and shows Fly day; Full shows all again",
    hiddenOk && shownOk && fullBack === order.length, { simplePages, fullBack });

  // ------------------------------------------------------------------ gallery screenshots (S1)
  fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
  await nav("gallery");
  await galleryReady();
  await ev(() => document.fonts.ready.then(() => true));
  for (const theme of THEMES) {
    await setPrefs({ theme });
    for (const [w, hgt] of SIZES) {
      await setSize(w, hgt);
      await ev(() => { const m = document.getElementById("main"); m.scrollTop = 0; });
      await sleep(500);
      consoleErrors = [];
      const info = await ev((comps) => {
        const vis = (e) => { if (!e) return false; const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
          return r.width > 0 && r.height > 0 && cs.display !== "none" && cs.visibility !== "hidden" && !e.closest("[hidden]"); };
        const root = document.querySelector('.page[data-page-id="gallery"]');
        const components = {};
        for (const c of comps) {
          const sec = root.querySelector(`[data-gallery-id="${c}"]`);
          const body = sec ? [...sec.children].filter((x) => x.tagName !== "H2") : [];
          components[c] = vis(sec) && body.some(vis);
        }
        const main = document.getElementById("main");
        const kv = root.querySelector(".kpi-value");
        return { components, sidebar_px: Math.round(document.getElementById("sidebar").getBoundingClientRect().width),
          overflow_x: main.scrollWidth > main.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth + 1,
          kpi_font_px: kv ? parseFloat(getComputedStyle(kv).fontSize) : null, inner: [innerWidth, innerHeight], dpr: devicePixelRatio };
      }, COMPONENTS);
      // full-page PNG at device scale 1: viewport stretched to the page height in capture mode
      await ev(() => document.body.classList.add("capture"));
      await sleep(200);
      const fullH = await ev(() => Math.ceil(document.documentElement.scrollHeight));
      await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: fullH, deviceScaleFactor: 1, mobile: false });
      await sleep(400);
      const shot = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
      const file = `gallery_${theme}_${w}x${hgt}.png`;
      fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(shot.data, "base64"));
      await ev(() => document.body.classList.remove("capture"));
      await setSize(w, hgt);
      R.screenshots.push({ theme, w, h: hgt, dpr: 1, file, components_visible: info.components, sidebar_px: info.sidebar_px,
        overflow_x: info.overflow_x, kpi_font_px: info.kpi_font_px, inner: info.inner, console_errors: consoleErrors.slice(), full_height: fullH });
      log(`shot ${file}: sidebar ${info.sidebar_px} px, overflow ${info.overflow_x}, kpi ${info.kpi_font_px} px, errors ${consoleErrors.length}`);
    }
  }
  await setPrefs({ theme: "dark" });
  await setSize(1536, 864);
  for (const c of COMPONENTS) cov(c, "rendered and visible in the gallery in 4 themes x 3 sizes", R.screenshots.every((s) => s.components_visible[c]));
  const narrowOk = R.screenshots.every((s) => s.sidebar_px === (s.w < 1440 ? 64 : 240));
  cov("UX-S8", "sidebar 64 px below 1440 px, 240 px at or above; no horizontal overflow; KPI font constant", narrowOk
    && R.screenshots.every((s) => !s.overflow_x) && new Set(R.screenshots.map((s) => s.kpi_font_px)).size === 1);
  cov("UX-S1", "designed (1536x864) and verified (1280x720, 1920x1080) sizes render without overflow",
    R.screenshots.filter((s) => s.theme === "dark").length === 3 && R.screenshots.every((s) => !s.overflow_x));
  // extra screenshots for review (not part of S1): Home and the stale Solid Motor page
  for (const theme of ["dark", "light"]) {
    await setPrefs({ theme });
    for (const [id, prep] of [["home", null], ["solid", theme === "dark" ? async () => {
      await focusSel(throatSel); await page.keyboard.press("Control+a"); await page.keyboard.type("15 mm"); await key("Enter"); await sleep(600);
    } : null], ["flight", null], ["hybrid", null]]) {
      await nav(id);
      if (prep) await prep();
      await ev(() => { const a = document.activeElement; if (a && a.blur) a.blur(); });
      await sleep(400);
      const shot = await cdp.send("Page.captureScreenshot", { format: "png" });
      const file = `page_${id}_${theme}_1536x864.png`;
      fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(shot.data, "base64"));
      R.extras.push(file);
    }
  }
  await setPrefs({ theme: "dark" });
  await api("POST", "/v1/project/demo");
  await refreshProject();

  // ------------------------------------------------------------------ themes, tokens (UX-T1..T8, A1, A4)
  await nav("gallery");
  await galleryReady();
  const tok = {};
  for (const theme of THEMES) {
    await setPrefs({ theme });
    await sleep(80);
    tok[theme] = await ev(() => {
      const cs = getComputedStyle(document.documentElement);
      const g = (n) => cs.getPropertyValue(n).trim();
      const rgb = (c) => { const d = document.createElement("div"); d.style.color = c; document.body.append(d); const v = getComputedStyle(d).color; d.remove(); return v.match(/\d+(\.\d+)?/g).slice(0, 3).map(Number); };
      const lum = ([r, gg, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(gg) + 0.0722 * f(b); };
      const cr = (a, b) => { const [x, y] = [lum(rgb(a)), lum(rgb(b))].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
      return { bg: g("--bg").toLowerCase(), accent: g("--accent"), success: g("--success"),
        text_bg: cr(g("--text"), g("--bg")), muted_s1: cr(g("--text-muted"), g("--surface-1")), muted_s2: cr(g("--text-muted"), g("--surface-2")),
        plot: [1, 2, 3, 4, 5, 6, 7].map((i) => g(`--plot-${i}`)), dom: ["--dom-oxidizer", "--dom-fuel", "--dom-pressurant", "--dom-recovery", "--dom-cg", "--dom-cp"].map(g) };
    });
  }
  const wantBg = { dark: "#0b0f17", light: "#f8fafc", "hc-dark": "#000000", "hc-light": "#ffffff" };
  cov("UX-T1", "four themes switch live (canvas colour per UI_SPEC 2.1)", THEMES.every((t) => tok[t].bg === wantBg[t]), Object.fromEntries(THEMES.map((t) => [t, tok[t].bg])));
  cov("UX-A1", "text >= 4.5:1 on the canvas and muted text >= 4.5:1 on surfaces, 4 themes (in-page check; full pair list in contrast_check.py)",
    THEMES.every((t) => tok[t].text_bg >= 4.5 && tok[t].muted_s1 >= 4.5 && tok[t].muted_s2 >= 4.5), tok);
  cov("UX-T3", "domain colours defined (oxidizer, fuel, pressurant, recovery, CG, CP)", THEMES.every((t) => tok[t].dom.every(Boolean)));
  cov("UX-T4", "Okabe-Ito plot palette (7 tokens) in every theme", THEMES.every((t) => tok[t].plot.every(Boolean)));
  await setPrefs({ theme: "dark", accent: "teal" });
  await sleep(80);
  const teal = await ev(() => { const cs = getComputedStyle(document.documentElement); return [cs.getPropertyValue("--accent").trim(), cs.getPropertyValue("--success").trim()]; });
  await setPrefs({ accent: "blue" });
  cov("UX-T2", "accent choice changes the accent only (status colours unchanged)", teal[0] !== tok.dark.accent && teal[1] === tok.dark.success, teal);
  const baselineDash = await ev(() => { const u = document.getElementById("g-plot-thrust").handle.state.u; return { dash: u.series[2].dash, stroke: u.series[2].stroke }; });
  cov("UX-T4", "baseline series grey dashed, current solid accent", Array.isArray(baselineDash.dash) && baselineDash.dash.length > 0, baselineDash);
  const fonts = await ev(async () => { await document.fonts.ready; return { inter: document.fonts.check('13px "Inter"'), mono: document.fonts.check('13px "JetBrains Mono"'),
    num: getComputedStyle(document.querySelector('.page[data-page-id="gallery"] .kpi-value .num')).fontFamily }; });
  cov("UX-T6", "Inter and JetBrains Mono load from the bundle; numbers use the mono font", fonts.inter && fonts.mono && /JetBrains Mono/.test(fonts.num), fonts);
  cov("UX-P2", "KPI numbers are large mono numbers with units", /JetBrains Mono/.test(fonts.num) && await ev(() => /\s\S+$/.test(document.querySelector("#g-kpi-isp .num").textContent)));
  await focusSel("#g-tip");
  await key("Control+Equal");
  await sleep(150);
  const z1 = await ev(() => [getComputedStyle(document.documentElement).getPropertyValue("--zoom").trim(), parseFloat(getComputedStyle(document.querySelector(".kpi-value")).fontSize)]);
  await key("Control+0");
  await sleep(150);
  const z0 = await ev(() => [getComputedStyle(document.documentElement).getPropertyValue("--zoom").trim(), parseFloat(getComputedStyle(document.querySelector(".kpi-value")).fontSize)]);
  cov("UX-T7", "Ctrl+= zooms the UI to 110 % (KPI 28 -> 30.8 px), Ctrl+0 resets", z1[0] === "1.1" && Math.abs(z1[1] - 30.8) < 0.2 && z0[0] === "1" && z0[1] === 28, { z1, z0 });
  await setPrefs({ density: "compact" });
  const rowC = await ev(() => getComputedStyle(document.querySelector(".num-input")).height);
  await setPrefs({ density: "comfortable" });
  const rowN = await ev(() => getComputedStyle(document.querySelector(".num-input")).height);
  cov("UX-T8", "density Compact 26 px rows, Comfortable 32 px", rowC === "26px" && rowN === "32px", [rowC, rowN]);
  await setPrefs({ reduce_motion: true });
  const motion = await ev(() => getComputedStyle(document.documentElement).getPropertyValue("--motion").trim());
  await setPrefs({ reduce_motion: false });
  const unnamed = await ev(() => {
    const root = document.querySelector('.page[data-page-id="gallery"]');
    const name = (e) => (e.getAttribute("aria-label") || e.getAttribute("aria-labelledby") || (e.id && document.querySelector(`label[for="${e.id}"]`)) || e.closest("label") || e.textContent.trim() || e.title);
    return [...root.querySelectorAll("button, input, select, [role=radio], [role=tab], [tabindex='0']")].filter((e) => !name(e)).map((e) => e.outerHTML.slice(0, 80));
  });
  cov("UX-A4", "every control in the gallery has an accessible name; reduce motion sets motion to 0", unnamed.length === 0 && motion === "0", { unnamed, motion });
  const badges = await ev(() => [...document.querySelectorAll('.page[data-page-id="gallery"] .badge')].map((b) => !!b.querySelector("svg") && b.textContent.trim().length > 0));
  cov("UX-A3", "every badge has an icon and text (colour never alone)", badges.length > 10 && badges.every(Boolean), badges.length);
  cov("UX-C7", "badges: solve state, verification, warning count, source tag", badges.length >= 14);

  // ------------------------------------------------------------------ jobs through the UI (J1 UI part; UX-C12, UX-P6)
  await nav("gallery");
  await focusSel("#g-start-job");
  await key("Enter");
  await waitFn(() => { const p = document.getElementById("g-progress"); return p && p.dataset.jobId && +p.querySelector(".progress-track").getAttribute("aria-valuenow") >= 15; }, null, 15000);
  const jobId = await ev(() => document.getElementById("g-progress").dataset.jobId);
  await focusSel("#g-progress .btn");
  const tCancel = await ev(() => performance.now());
  await key("Enter");
  await waitFn(() => document.getElementById("g-progress").dataset.state === "cancelled", null, 10000);
  const cancelMs = (await ev(() => performance.now())) - tCancel;
  await sleep(800);
  const evs = jobId ? ((await api("GET", `/v1/jobs/${jobId}/events?since=0`)).body || {}).events || [] : [];
  const uiEvs = await ev((id) => { const hd = window.__rs.jobs.all().find((x) => x.id === id); return hd ? hd.events.map((e) => [e.seq, e.type]) : []; }, jobId);
  const types = evs.map((e) => e.type);
  const seqOk = evs.every((e, i) => i === 0 || e.seq > evs[i - 1].seq);
  const ci = types.indexOf("cancelled");
  const shapeOk = types[0] === "queued" && types[1] === "started" && ci > 1 && types.slice(2, ci).every((t) => t === "progress");
  const uiOrder = uiEvs.length > 0 && uiEvs.every((e, i) => i === 0 || e[0] > uiEvs[i - 1][0]) && uiEvs.map((e) => e[1]).join() === types.slice(types.length - uiEvs.length).join();
  R.jobs = { job_id: jobId, events: types, events_in_order: seqOk && shapeOk && uiOrder, server_in_order: seqOk && shapeOk, ui_in_order: uiOrder,
    cancel_ok: ci > 0, progress_events: ci > 0 ? types.slice(0, ci).filter((t) => t === "progress").length : 0,
    progress_after_cancel: ci > 0 ? types.slice(ci + 1).filter((t) => t === "progress").length : null, cancel_ms: cancelMs };
  cov("UX-C12", "progress bar fills from job events; Cancel stops the job", R.jobs.cancel_ok && R.jobs.progress_events >= 2, R.jobs);
  cov("UX-P6", "a long job shows progress and is cancellable", R.jobs.cancel_ok && R.jobs.progress_after_cancel === 0);
  log(`jobs: ${JSON.stringify(R.jobs).slice(0, 200)}`);

  // ------------------------------------------------------------------ X2 linked hover (mouse; outside the keyboard run)
  await ev(() => document.getElementById("g-plot-thrust").scrollIntoView({ block: "center" }));
  await sleep(200);
  const box = await ev(() => { const r = document.querySelector("#g-plot-thrust .u-over").getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; });
  await page.mouse.move(box[0] + box[2] * 0.4, box[1] + box[3] / 2);
  await sleep(200);
  await page.mouse.move(box[0] + box[2] * 0.45, box[1] + box[3] / 2);
  await sleep(300);
  const linked = await ev(() => {
    const ids = ["g-plot-thrust", "g-plot-pc", "g-plot-mass", "g-plot-acc"];
    return { idx: ids.map((i) => document.getElementById(i).handle.state.u.cursor.idx), row: !!document.querySelector("#g-table tr.linked") };
  });
  cov("UX-X2", "hover on one plot shows the same instant on the 3 others and highlights the linked table row",
    linked.idx.every((i) => i !== null && i === linked.idx[0]) && linked.row, linked);
  mouseUsed = false;

  // ------------------------------------------------------------------ keyboard walkthrough of the gallery (K1)
  await setSize(1536, 864);
  await nav("gallery");
  await galleryReady();
  await ev(() => document.querySelectorAll(".toast").forEach((t) => t.remove()));
  const nFocus = await ev(() => {
    const root = document.querySelector('.page[data-page-id="gallery"]');
    const sel = "a[href], button, input:not([type=hidden]), select, textarea, [tabindex]";
    const vis = (e) => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e); return r.width > 0 && r.height > 0 && cs.visibility !== "hidden" && !e.closest("[hidden]"); };
    const list = [...root.querySelectorAll(sel)].filter((e) => e.tabIndex >= 0 && !e.disabled && vis(e));
    document.querySelectorAll("[data-kbd]").forEach((e) => e.removeAttribute("data-kbd"));
    list.forEach((e, i) => { e.dataset.kbd = String(i); });
    root.setAttribute("tabindex", "-1");
    document.getElementById("main").scrollTop = 0;
    root.focus({ preventScroll: true });
    return list.length;
  });
  const seen = new Set();
  const seq = [];
  const noRing = [];
  for (let k = 0; k < nFocus + 30; k++) {
    await key("Tab");
    const a = await ev(() => {
      const e = document.activeElement;
      if (!e || !e.closest('.page[data-page-id="gallery"]')) return { out: true, tag: e ? e.tagName : null };
      const main = document.getElementById("main");
      // visible box: the element clipped by its scrolling ancestors (a scrolled table counts where it shows)
      const rr = e.getBoundingClientRect();
      const r = { top: rr.top, bottom: rr.bottom, left: rr.left, right: rr.right, height: rr.height };
      for (let p = e.parentElement; p && p !== main; p = p.parentElement) {
        const cs = getComputedStyle(p);
        if (/(auto|scroll|hidden)/.test(cs.overflowY + cs.overflowX)) {
          const b = p.getBoundingClientRect();
          r.top = Math.max(r.top, b.top); r.bottom = Math.min(r.bottom, b.bottom);
          r.left = Math.max(r.left, b.left); r.right = Math.min(r.right, b.right);
        }
      }
      r.height = Math.max(0, r.bottom - r.top);
      let ring = 0, el = e;
      for (let d = 0; d < 3 && el; d++, el = el.parentElement) {
        const cs = getComputedStyle(el);
        if (d === 0 && cs.outlineStyle !== "none") ring = Math.max(ring, parseFloat(cs.outlineWidth) || 0);
        if (d === 0 || el.matches(":focus-within")) {
          const px = (cs.boxShadow || "").match(/-?[\d.]+px/g);
          if (cs.boxShadow && cs.boxShadow !== "none" && px && px.length >= 4) ring = Math.max(ring, parseFloat(px[3]));
        }
      }
      return { k: e.dataset.kbd, ring, top: r.top + main.scrollTop, left: r.left, right: r.right, bottom: r.bottom + main.scrollTop,
        h: r.height, desc: `${e.tagName.toLowerCase()}${e.id ? "#" + e.id : ""} ${(e.getAttribute("aria-label") || e.textContent || "").trim().slice(0, 40)}` };
    });
    if (a.out) { if (seq.length) break; else continue; }
    if (a.k === undefined) continue;          // an element created after numbering (e.g. a tooltip target)
    if (seen.has(a.k)) break;
    seen.add(a.k);
    seq.push(a);
    if (!(a.ring >= 2)) noRing.push(a.desc);
  }
  const violations = [];
  for (let i = 1; i < seq.length; i++) {
    const p = seq[i - 1], n = seq[i];
    const vOverlap = Math.min(p.bottom, n.bottom) - Math.max(p.top, n.top);
    const sameRow = vOverlap > 0.5 * Math.min(p.h, n.h);
    if (sameRow) { if (n.left < p.left - 2) violations.push(`${p.desc} -> ${n.desc}`); continue; }
    if (n.top < p.top - 2) {
      const hOverlap = Math.min(p.right, n.right) - Math.max(p.left, n.left);
      if (hOverlap > 0 && !(n.left >= p.right - 2)) violations.push(`${p.desc} -> ${n.desc} (up)`);
    }
  }
  R.keyboard = { focusables: nFocus, reached: seen.size, no_ring: noRing, order_violations: violations, steps: [], mouse_used: false };
  log(`keyboard: reached ${seen.size}/${nFocus}, no ring ${noRing.length}, order violations ${violations.length}`);

  // scripted keyboard tasks (no mouse)
  mouseUsed = false;
  const tasks = [];
  const task = async (name, ids, fn) => {
    let ok = false, detail;
    try { const r = await Promise.race([fn(), sleep(20000).then(() => ({ ok: false, detail: "timeout" }))]); ok = r === true || (r && r.ok === true); detail = r && r.detail; } catch (e) { detail = String(e.message || e); }
    tasks.push({ name, ok, ...(detail !== undefined ? { detail } : {}) });
    for (const id of ids) cov(id, `keyboard task: ${name}`, ok);
    await ev(() => { document.querySelectorAll(".scrim").forEach((s) => s.remove()); });
    log(`  task ${ok ? "ok  " : "FAIL"} ${name}${!ok && detail ? ` (${JSON.stringify(detail).slice(0, 120)})` : ""}`);
  };
  const active = () => ev(() => { const e = document.activeElement; return e ? (e.id || e.getAttribute("aria-label") || e.className || e.tagName) : null; });
  const fieldVal = (sel) => ev((s) => document.querySelector(s).value, sel);
  await task("skip link moves focus to the content", ["UX-P5"], async () => {
    await ev(() => { const r = document.getElementById("root"); r.setAttribute("tabindex", "-1"); r.focus(); });
    await key("Tab");
    const isSkip = await ev(() => document.activeElement && document.activeElement.classList.contains("skip-link"));
    await key("Enter");
    return { ok: isSkip && (await ev(() => document.activeElement && document.activeElement.id === "main")) };
  });
  await task("typed unit converts: '300 psi' -> 2.068 MPa", ["UX-C1"], async () => {
    await focusSel("#g-pc"); await key("Control+a"); await page.keyboard.type("300 psi"); await key("Enter");
    await waitFn(() => document.querySelector("#g-pc").value === "2.068", null, 4000);
    return { ok: (await fieldVal("#g-pc")) === "2.068", detail: await fieldVal("#g-pc") };
  });
  await task("arrow keys step the value (Up +0.1, Shift+Up +1.0 MPa)", ["UX-C1"], async () => {
    await focusSel("#g-pc"); await key("ArrowUp");
    await waitFn(() => document.querySelector("#g-pc").value === "2.168", null, 4000);
    await key("Shift+ArrowUp");
    await waitFn(() => document.querySelector("#g-pc").value === "3.168", null, 4000);
    return { ok: (await fieldVal("#g-pc")) === "3.168", detail: await fieldVal("#g-pc") };
  });
  await task("Escape reverts an unsaved edit", ["UX-C1"], async () => {
    await focusSel("#g-pc"); await key("Control+a"); await page.keyboard.type("9"); await key("Escape"); await sleep(300);
    return { ok: (await fieldVal("#g-pc")) === "3.168", detail: await fieldVal("#g-pc") };
  });
  await task("out-of-range value is refused with a message", ["UX-C1"], async () => {
    await focusSel("#g-pc"); await key("Control+a"); await page.keyboard.type("1000 MPa"); await key("Enter");
    await waitFn(() => document.querySelector("#g-pc").closest(".field").classList.contains("invalid"), null, 4000);
    const r = await ev(() => { const f = document.querySelector("#g-pc").closest(".field"); return [f.classList.contains("invalid"), f.querySelector(".field-msg").textContent]; });
    await key("Escape");
    return { ok: r[0] && /range/i.test(r[1]), detail: r };
  });
  await task("slider moves with arrow keys and updates its box", ["UX-C2"], async () => {
    await focusSel("#g-rail"); const v0 = await fieldVal("#g-rail"); await key("ArrowRight"); await sleep(200);
    const v1 = await fieldVal("#g-rail");
    const box = await ev(() => document.querySelector("#g-rail").parentElement.querySelector(".slider-num").value);
    return { ok: +v1 > +v0 && box === v1, detail: [v0, v1, box] };
  });
  await task("segmented control: arrow selects the next mode", ["UX-C3"], async () => {
    await focusSel('[aria-label="Solid motor mode"] [aria-checked="true"]'); await key("ArrowRight");
    const r = await ev(() => document.querySelector('[aria-label="Solid motor mode"] [aria-checked="true"]').textContent);
    await key("ArrowLeft");
    return { ok: r === "Grain definition", detail: r };
  });
  await task("combobox: search and pick with the keyboard", ["UX-C4"], async () => {
    await focusSel("#g-prop"); await key("Control+a"); await page.keyboard.type("paraffin"); await sleep(150); await key("Enter"); await sleep(150);
    return { ok: (await fieldVal("#g-prop")) === "N2O / paraffin", detail: await fieldVal("#g-prop") };
  });
  await task("card collapses and expands from its chevron", ["UX-C5"], async () => {
    const sel = '[data-gallery-id="UX-C5"] .card-chevron';
    await focusSel(sel); await key("Enter"); await sleep(100);
    const c = await ev((s) => document.querySelector(s).getAttribute("aria-expanded"), sel);
    await key("Enter"); await sleep(100);
    const e = await ev((s) => document.querySelector(s).getAttribute("aria-expanded"), sel);
    return { ok: c === "false" && e === "true", detail: [c, e] };
  });
  await task("card menu opens, arrows move, Esc closes and returns focus", ["UX-C5"], async () => {
    await focusSel('[aria-label="Propellant: more actions"]'); await key("Enter"); await sleep(150);
    const open = await ev(() => !!document.querySelector(".menu-pop [role=menu]"));
    await key("ArrowDown"); await key("Escape"); await sleep(100);
    return { ok: open && !(await ev(() => !!document.querySelector(".menu-pop"))) && (await active()) === "Propellant: more actions" };
  });
  await task("KPI number opens Show calculation; Esc closes", ["UX-C6", "UX-X7"], async () => {
    await focusSel("#g-kpi-isp .kpi-calc"); await key("Enter"); await sleep(250);
    const t = await ev(() => (document.querySelector(".modal .modal-title") || {}).textContent || "");
    await key("Escape"); await sleep(100);
    return { ok: /Show calculation/.test(t) && !(await ev(() => !!document.querySelector(".modal"))), detail: t };
  });
  await task("verification badge opens the credibility popover (Enter); Esc closes", ["UX-C17", "UX-P3"], async () => {
    await focusSel("#g-cred .badge-btn"); await key("Enter");
    await waitFn(() => !!document.querySelector(".cred-pop"), null, 4000);
    const body = await ev(() => (document.querySelector(".cred-pop") || {}).textContent || "");
    await key("Escape"); await sleep(100);
    return { ok: /Validation case/.test(body) && /Input pedigree/.test(body) && /Range check/.test(body) && !(await ev(() => !!document.querySelector(".cred-pop"))), detail: body.slice(0, 120) };
  });
  await task("plot: arrows move the cursor, + zooms, 0 resets", ["UX-C10"], async () => {
    await focusSel("#g-plot-thrust .plot-canvas");
    for (let i = 0; i < 6; i++) await key("ArrowRight");
    const idx = await ev(() => document.getElementById("g-plot-thrust").handle.state.u.cursor.idx);
    await key("Equal"); await sleep(100);
    const z = await ev(() => { const u = document.getElementById("g-plot-thrust").handle.state.u; return [u.scales.x.min, u.scales.x.max]; });
    await key("0"); await sleep(100);
    const r = await ev(() => { const u = document.getElementById("g-plot-thrust").handle.state.u; return [u.scales.x.min, u.scales.x.max]; });
    return { ok: idx > 0 && z[1] - z[0] < r[1] - r[0], detail: { idx, z, r } };
  });
  await task("plot menu: View as table opens the data table", ["UX-C18", "UX-C10"], async () => {
    await focusSel('[aria-label="Thrust: plot menu"]'); await key("Enter"); await sleep(150);
    const first = await ev(() => (document.activeElement.textContent || "").trim());
    await key("Enter"); await sleep(400);
    const t = await ev(() => ({ title: (document.querySelector(".modal .modal-title") || {}).textContent, rows: (document.querySelector(".modal .dtable-tools .muted") || {}).textContent }));
    await key("Escape"); await sleep(100);
    return { ok: first === "View as table" && /data/.test(t.title || "") && /2,000 of 2,000 rows/.test(t.rows || ""), detail: t };
  });
  await task("data table: arrows select, Shift extends, header sorts", ["UX-C8"], async () => {
    await focusSel("#g-table table"); await key("ArrowDown"); await key("ArrowDown"); await key("Shift+ArrowDown"); await sleep(100);
    const c = await ev(() => document.querySelector("#g-table .dtable-tools .muted").textContent);
    await focusSel("#g-table th .th-btn"); await key("Enter"); await sleep(100); await key("Enter"); await sleep(150);
    const s = await ev(() => document.querySelector("#g-table th").getAttribute("aria-sort"));
    await key("Enter");
    return { ok: /2 selected/.test(c) && s === "descending", detail: [c, s] };
  });
  await task("editable table: Alt+Down moves a row; paste from Excel adds rows", ["UX-C9", "UX-X6"], async () => {
    await focusSel('#g-etable input[data-r="0"][data-c="0"]'); await key("Alt+ArrowDown"); await sleep(150);
    const firstAlt = await ev(() => document.querySelector('#g-etable input[data-r="0"][data-c="0"]').value);
    const n = await ev(() => {
      const inp = document.querySelector('#g-etable input[data-r="2"][data-c="0"]');
      inp.focus();
      const dt = new DataTransfer(); dt.setData("text/plain", "1500\t14\t300\n2000\t17\t310\n");
      inp.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
      return document.querySelectorAll("#g-etable tbody tr").length;
    });
    return { ok: firstAlt === "300" && n === 4, detail: { firstAlt, n } };
  });
  await task("toasts: error stays, success leaves after 4 s (A15)", ["UX-C11"], async () => {
    await focusSel("#g-toast-error"); await key("Enter");
    await focusSel("#g-toast-success"); await key("Enter");
    await sleep(4600);
    const r = await ev(() => ({ err: document.querySelectorAll('.toast[data-kind="error"]').length, ok: document.querySelectorAll('.toast[data-kind="success"]:not(.leaving)').length,
      role: (document.querySelector('.toast[data-kind="error"]') || {}).getAttribute && document.querySelector('.toast[data-kind="error"]').getAttribute("role") }));
    await focusSel('.toast[data-kind="error"] .toast-close'); await key("Enter"); await sleep(250);
    return { ok: r.err >= 1 && r.ok === 0 && r.role === "alert", detail: r };
  });
  await task("confirm modal traps focus; Esc closes and returns focus", ["UX-C11", "UX-A2"], async () => {
    await focusSel("#g-confirm"); await key("Enter"); await sleep(200);
    let inside = true;
    for (let i = 0; i < 5; i++) { await key("Tab"); inside = inside && (await ev(() => !!document.activeElement.closest(".modal"))); }
    await key("Escape"); await sleep(100);
    return { ok: inside && (await active()) === "g-confirm" };
  });
  await task("progress: Ctrl+Enter runs the page's primary action, Esc cancels it", ["UX-C12", "UX-K1"], async () => {
    await focusSel("#g-tip");
    await key("Control+Enter");
    const running = await waitFn(() => !!document.querySelector("#primary .pbtn.running"), null, 4000);
    await sleep(500);
    await key("Escape");
    const back = await waitFn(() => !!document.querySelector("#primary .primary-action"), null, 6000);
    return { ok: running && back };
  });
  await task("empty state's primary button is reachable and labelled", ["UX-C13"], async () => {
    return { ok: await focusSel('[data-gallery-id="UX-C13"] .btn.primary') };
  });
  await task("inspector drawer opens and closes from the keyboard", ["UX-C14", "UX-S6"], async () => {
    await focusSel("#g-inspector"); await key("Enter"); await sleep(250);
    const open = await ev(() => !!document.querySelector('.drawer[data-kind="inspector"]'));
    const onClose = /Close/.test(await active());
    await key("Enter"); await sleep(150);
    return { ok: open && onClose && !(await ev(() => !!document.querySelector(".drawer"))) };
  });
  await task("tooltip appears on focus after 400 ms, not over its field", ["UX-C15"], async () => {
    await focusSel("#g-tip"); await sleep(650);
    const r = await ev(() => { const t = document.querySelector(".tooltip"); const a = document.querySelector("#g-tip").getBoundingClientRect();
      if (!t) return null; const b = t.getBoundingClientRect(); return { overlap: !(b.bottom <= a.top || b.top >= a.bottom || b.right <= a.left || b.left >= a.right), text: t.textContent.slice(0, 40) }; });
    await key("Escape");
    return { ok: !!r && !r.overlap, detail: r };
  });
  await task("warnings panel: 'Go to' jumps to the input", ["UX-C16"], async () => {
    await focusSel("#g-warnings"); await key("Enter"); await sleep(250);
    await focusSel(".drawer .link-btn"); await key("Enter"); await sleep(250);
    const id = await active();
    await ev(() => { const c = document.querySelector('.drawer [aria-label^="Close"]'); if (c) c.click(); });
    return { ok: id === "g-throat", detail: id };
  });
  await task("± 1σ hides (not dims) when the Monte Carlo result is stale", ["UX-C19"], async () => {
    const shown = await ev(() => !document.querySelector("#g-kpi-sigma .kpi-sigma").hidden);
    await focusSel("#g-mc-stale"); await key("Enter"); await sleep(100);
    const hidden = await ev(() => document.querySelector("#g-kpi-sigma .kpi-sigma").hidden);
    await key("Enter");
    return { ok: shown && hidden };
  });
  await task("colormap picker: choose a map and reverse it from the keyboard", ["UX-T5"], async () => {
    await focusSel("#g-cmap-sel"); await key("ArrowDown"); await sleep(100);
    await focusSel("#g-cmap-rev"); await key("Space"); await sleep(100);
    const label = await ev(() => document.querySelector("#g-cmap .cmap-bar").getAttribute("aria-label"));
    return { ok: /Magma/.test(label) && /reversed/.test(label), detail: label };
  });
  await task("units: Imperial shows psi, SI shows MPa (UX-X5)", ["UX-X5"], async () => {
    await focusSel("#g-pc"); await key("Control+a"); await page.keyboard.type("7 MPa"); await key("Enter");
    await waitFn(() => document.querySelector("#g-pc").value === "7.000", null, 4000);
    await setPrefs({ unit_system: "Imperial" });
    await waitFn(() => document.querySelector("#g-pc").value !== "7.000", null, 4000);
    const imp = await fieldVal("#g-pc");
    await setPrefs({ unit_system: "SI" });
    await waitFn(() => document.querySelector("#g-pc").value === "7.000", null, 4000);
    return { ok: /^1,?015$/.test(imp) && (await fieldVal("#g-pc")) === "7.000", detail: imp };
  });
  await task("? opens the shortcut cheat sheet; Esc closes", ["UX-K1"], async () => {
    await focusSel("#g-tip");
    await key("Shift+Slash"); await sleep(200);
    const t = await ev(() => (document.querySelector(".modal .modal-title") || {}).textContent);
    await key("Escape"); await sleep(100);
    return { ok: t === "Keyboard shortcuts", detail: t };
  });
  await task("Ctrl+K palette navigates to Settings and back to the gallery", ["UX-K1"], async () => {
    await key("Control+k"); await sleep(150); await page.keyboard.type("Go to Settings"); await key("Enter"); await sleep(300);
    const h1 = await ev(() => location.hash);
    await key("Control+k"); await sleep(150); await page.keyboard.type("UI gallery"); await key("Enter"); await sleep(400);
    return { ok: h1 === "#/settings" && (await ev(() => location.hash)) === "#/gallery", detail: h1 };
  });
  await task("Ctrl+B collapses and expands the sidebar", ["UX-K1", "UX-S3"], async () => {
    await key("Control+b"); await sleep(250);
    const c = await ev(() => Math.round(document.getElementById("sidebar").getBoundingClientRect().width));
    await key("Control+b"); await sleep(250);
    const e = await ev(() => Math.round(document.getElementById("sidebar").getBoundingClientRect().width));
    return { ok: c === 64 && e === 240, detail: [c, e] };
  });
  await task("Alt+2 goes to the second module", ["UX-K1"], async () => {
    await key("Alt+2"); await sleep(300);
    const h = await ev(() => location.hash);
    await key("Alt+1"); await sleep(300);
    return { ok: h === "#/propellants" && (await ev(() => location.hash)) === "#/home", detail: h };
  });
  R.keyboard.steps = tasks;
  R.keyboard.mouse_used = mouseUsed;
  const kOk = R.keyboard.reached === R.keyboard.focusables && !R.keyboard.no_ring.length && !R.keyboard.order_violations.length && tasks.every((t) => t.ok);
  cov("UX-P5", "keyboard walkthrough: every control reached in visual order, every task passed", kOk);
  cov("UX-A2", "every focused control shows a >= 2 px focus indicator", R.keyboard.focusables > 0 && !R.keyboard.no_ring.length, R.keyboard.no_ring.slice(0, 5));
  cov("UX-K1", `${tasks.length} scripted keyboard tasks passed`, tasks.length >= 15 && tasks.every((t) => t.ok));
  await nav("gallery");
  cov("UX-X3", "send-to buttons (Use in flight, Send to Aerodynamics, Open in CFD, Add to report)",
    await ev(() => ["Use in flight", "Send to Aerodynamics", "Open in CFD", "Add to report"].every((t) => [...document.querySelectorAll('[data-gallery-id="UX-X"] button')].some((b) => b.textContent.includes(t)))));

  // ------------------------------------------------------------------ other pages: settings, diagnostics (QA-03)
  await nav("settings");
  await nav("diagnostics");
  await waitFn(() => !!document.querySelector("#copy-diag"), null, 5000);
  await focusSel("#copy-diag"); await key("Enter");
  await waitFn(() => !!window.__lastDiagnostic, null, 5000);
  const diag = await ev(() => { try { const d = JSON.parse(window.__lastDiagnostic); return { ok: !!(d.engines && d.platform && d.ui), token: /token/i.test(window.__lastDiagnostic) && /[0-9a-f]{64}/.test(window.__lastDiagnostic) }; } catch (e) { return { ok: false }; } });
  R.diagnostics = diag;
  R.notes.push(`copy diagnostic info: ${diag.ok ? "ok" : "failed"}${diag.token ? " (contains a token-like string!)" : ""}`);

  // ------------------------------------------------------------------ O1 in-page request log
  const ext = requests.filter((u) => { try { const x = new URL(u); return !["data:", "blob:", "about:"].includes(x.protocol) && x.host !== new URL(origin).host; } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext, pages_visited: visited.size, websocket_seen: requests.some((u) => u.startsWith("ws:")) };
  R.console_errors_total = allErrors.length;
  R.console_errors_sample = allErrors.slice(0, 20);

  // restore the user's preferences and leave a clean project
  try { if (origPrefs) await api("PUT", "/v1/prefs", origPrefs); } catch (_) { /* ignore */ }
  await api("POST", "/v1/project/new", { name: "Untitled" });
  await cdp.send("Emulation.clearDeviceMetricsOverride").catch(() => {});
  const missing = T6_IDS.filter((i) => !(R.coverage[i] || []).some((a) => a.ok));
  R.coverage_missing = missing;
  // the product name stays out of result files (verify_T0 C4: only shared/constants.json holds it)
  const appName = status0.app && status0.app.name;
  let text = JSON.stringify(R, null, 1) + "\n";
  if (appName) text = text.split(appName).join("<APP_NAME>");
  fs.writeFileSync(path.join(OUT, "ui", "e2e.json"), text);
  log(`e2e done: ${R.screenshots.length} screenshots, ${tasks.filter((t) => t.ok).length}/${tasks.length} keyboard tasks, requests ${requests.length} (${ext.length} external), coverage missing ${missing.length}: ${missing.join(", ")}`);
}

(async () => {
  let pwInfo;
  try { pwInfo = loadPlaywright(); } catch (e) { console.error(String(e.message)); process.exit(2); }
  log(`playwright-core ${pwInfo.version || "?"} from ${pwInfo.from}`);
  let s;
  try { s = await getPage(pwInfo.pw); } catch (e) { console.error(`cannot reach the app: ${e.message}`); process.exit(2); }
  try {
    if (args.bench) await runBench(s.page);
    else await runE2E(s.page);
  } catch (e) {
    console.error(`run failed: ${e.stack || e}`);
    try { await s.close(); } catch (_) { /* ignore */ }
    process.exit(1);
  }
  await s.close();
  process.exit(0);
})();
