#!/usr/bin/env node
// e2e_T25.cjs - T25 page run: Home (hero, badges, project strip with both drawings, lanes, recent, examples: HOME-01 to 03, UX-H1 to H4); Settings,
// all thirteen sections with their search, reset, file and preview (SET-01 to 09, UI-02, UX-SE1); the command palette, the shortcuts and the
// right-click menus (SH-07); editing several parts at once; the autosave line and the copy a killed app left behind (SH-08); the document packs,
// the IREC checks and the failure table (CERT-02, 03, 09, 10, UX-CE3); the HTML report and the combined review (RPT-01, RPT-05); a Python plugin
// from "off" to a marked flight, a changed file and one that hangs (FLT-16); an AI agent that asks and is allowed and refused (API-04); first and
// later visits of every new page, contrast in four themes and five accents (T18's sampler), the keyboard walk, 0 console errors, 0 external requests.
// Playwright over CDP into the installed app's WebView2 window (source "webview2"), or a Chromium against the development sidecar (source
// "chrome-cloud", "chrome-github"). Writes <out>/ui.json (what verify_T25 P7-P9 and K1 read) and screenshots in <out>/ui. The copy of a killed app
// comes from run_T25.py e2edata (<out>/logs/e2e_inputs.json, or --inputs FILE).
//
// Usage
//   node e2e_T25.cjs --cdp 9333 --out results/T25 --source webview2
//   node e2e_T25.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--quick] [--only section,section]
// Exit 0 when the run finished (verify_T25 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T25");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const ROOT = path.resolve(__dirname, "..", "..");
const SOURCE = args.source || "unknown";
const QUICK = !!args.quick;
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"], ACCENTS = ["blue", "teal", "violet", "orange", "green"];
const SECTIONS = ["Appearance", "Units", "Solvers", "Launch site defaults", "Libraries & data folder", "Online data", "GPU", "Reports", "Safety checks", "Plugins", "AI agents", "Shortcuts", "Advanced"];
// the pages, tabs and sections T25 added (verify_T25 NEW_TABS): [key, page, tab]
const NEW_TABS = [["home", "home", null], ...["Document packs", "FMEA", "IREC checks"].map((t) => [`certification/${t}`, "certification", t]), ...SECTIONS.map((s) => [`settings/${s}`, "settings", s])];
const T25_IDS = ["HOME-01", "HOME-02", "HOME-03", "UX-H1", "UX-H2", "UX-H3", "UX-H4", "SET-01", "SET-02", "SET-03", "SET-04", "SET-05", "SET-06", "SET-07", "SET-08", "SET-09", "UX-SE1", "SH-07", "SH-08", "UI-02",
  "CERT-02", "CERT-03", "CERT-09", "CERT-10", "UX-CE3", "RPT-01", "RPT-05", "API-04", "FLT-16"];
const ONLY = typeof args.only === "string" ? args.only.split(",") : null;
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T25 P9 says "as T18")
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
  const browser = await chromium.launch({ executablePath: args.chrome || undefined, headless: true, ignoreDefaultArgs: ["--hide-scrollbars"], args: ["--no-sandbox", "--disable-background-networking", "--no-first-run", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  await page.goto(args.url);
  return { page, close: () => browser.close() };
}

async function run(page, IN) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, date: new Date().toISOString(), ids: {}, features: {}, page_switch: {}, contrast: {}, keyboard: { tabs: {} }, screenshots: [], notes: [],
    inputs: { file: path.basename(INPUTS), code_hash: IN.code_hash, example: IN.example } };
  /** One assertion for one or more IDs ("HOME-01 UX-H1"). */
  const cov = (ids, name, ok, detail) => { for (const id of ids.split(" ")) (R.ids[id] = R.ids[id] || []).push({ name, ok: !!ok, ...(detail !== undefined ? { detail } : {}) }); if (!ok) log(`  FAILED ${ids}: ${name}`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 400)); };
  const feat = (k, ok, detail) => { R.features[k] = (R.features[k] === undefined ? true : R.features[k]) && !!ok; if (!ok) log(`  FEATURE ${k} failed`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 400)); return !!ok; };
  const both = (ids, k, name, ok, detail) => { cov(ids, name, ok, detail); feat(k, ok, detail); };
  const ev = (fn, arg, ms = 600000) => { let t; return Promise.race([page.evaluate(fn, arg).finally(() => clearTimeout(t)), new Promise((_, rej) => { t = setTimeout(() => rej(new Error("page call timed out")), ms); })]); };
  const allErrors = [], requests = [];
  page.on("console", (m) => { if (m.type() === "error") allErrors.push(m.text()); });
  page.on("pageerror", (e) => allErrors.push(`pageerror: ${e.message}`));
  page.on("request", (r) => requests.push(r.url()));
  const api = (method, p, body) => ev(async ([m, pp, b]) => { const r = await fetch(pp, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) }); return { status: r.status, body: await r.json().catch(() => null) }; }, [method, p, body]);
  const refresh = () => ev(() => window.__rs.project.refresh());
  const waitFor = async (fn, arg, ms = 60000, step = 120) => { const end = Date.now() + ms; while (Date.now() < end) { let v = null; try { v = await ev(fn, arg); } catch (_) { v = null; } if (v) return v; await sleep(step); } return null; };
  const settle = async (ms = 400) => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(ms); };
  const setPrefs = async (p) => { await ev((p) => window.__rs.prefs.set(p), p); await sleep(350); };
  const nav = async (id) => ev(async (id) => { const t0 = performance.now(); const shown = new Promise((r) => addEventListener("rs:pageshown", (e) => r(e.detail && e.detail.ms), { once: true }));
    if (location.hash === `#/${id}`) return 0; location.hash = `#/${id}`; const m = await Promise.race([shown, new Promise((r) => setTimeout(() => r(null), 4000))]); return m == null ? performance.now() - t0 : m; }, id);
  /** Show a tab or a section and say how long it took to be drawn. */
  const tab = (pid, name) => ev(async ([pid, name]) => { const pg = window.__rs.shell.pages.get(pid), t0 = performance.now();
    if (pid === "settings") pg.show(name); else if (name) pg.frame.setTab([...pg.frame.tabsEl.children].findIndex((b) => b.textContent === name));
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t0; }, [pid, name]);
  const openTab = async (pid, t, ms = 700) => { await nav(pid); await settle(200); if (t) await tab(pid, t); await settle(ms); };
  const strays = [];                                                          // a bare "null" or "undefined" that a page prints as text
  const stray = async (where) => { const bad = await ev(() => { const out = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); while (w.nextNode()) { const n = w.currentNode, e = n.parentElement; if (/^(null|undefined|NaN|\[object Object\])$/.test(n.nodeValue.trim()) && e && e.offsetParent && !/^(SCRIPT|STYLE)$/.test(e.tagName)) out.push(e.id || e.className || e.tagName); } return out; }); strays.push(...bad.map((b) => `${where}: ${b}`)); };
  const shot = async (name) => { const f = `T25_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); };
  const text = (sel) => ev((s) => { const e = document.querySelector(s); return e ? e.innerText : ""; }, sel);
  const exists = (sel) => ev((s) => !!document.querySelector(s), sel);
  const count = (sel) => ev((s) => document.querySelectorAll(s).length, sel);
  const click = async (sel, what = "") => { const ok = await ev(([s, t]) => { const e = [...document.querySelectorAll(s)].find((x) => !t || x.textContent.trim().startsWith(t)); if (!e) return false; e.click(); return true; }, [sel, what]); if (!ok) throw new Error(`nothing to click: ${sel} ${what}`); await settle(350); };
  const change = async (sel, v) => { const ok = await ev(([s, v]) => { const e = document.querySelector(s); if (!e) return false; if (e.type === "checkbox") { if (e.checked !== v) e.click(); return true; } e.focus(); e.value = v; e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); if (e.tagName === "INPUT") e.blur(); return true; }, [sel, v]); if (!ok) throw new Error(`no field ${sel}`); await settle(450); };
  const seg = (id, label) => click(`#${id} button`, label);
  const toasts = () => ev(() => [...document.querySelectorAll(".toast")].map((t) => t.innerText.replace(/\n+/g, " | ")));
  const clearToasts = () => ev(() => { for (const t of [...document.querySelectorAll(".toast")]) t.remove(); });
  const modalClose = async () => { for (let i = 0; i < 3 && await exists(".modal"); i++) { await page.keyboard.press("Escape"); await settle(250); } };
  const section = async (name, id, fn) => { if (ONLY && !ONLY.includes(name)) return; log(`-- ${name}`); try { await fn(); } catch (e) { log(`  section ${name} crashed: ${e.message}`); R.notes.push(`${name}: ${homeOut(String(e.message)).slice(0, 300)}`); cov(id, `section ${name} ran`, false, homeOut(String(e.message)).slice(0, 300)); try { await modalClose(); } catch (_) { /* the page is gone */ } } };
  const ready = async () => { await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000); await sleep(1500); };
  const status = async () => (await api("GET", "/v1/project/status")).body;
  const job = async (route, body = {}, ms = 600000) => { const r = await api("POST", route, body); const id = r.body && r.body.job_id; if (!id) return { state: r.status < 300 ? "done" : "failed", error: r.body };
    const end = Date.now() + ms; while (Date.now() < end) { const s = (await api("GET", `/v1/jobs/${id}`)).body || {}; if (["done", "failed", "cancelled"].includes(s.state)) return s; await sleep(300); } return { state: "timeout" }; };
  const example = async (id, solve = false) => { const o = await api("POST", "/v1/examples/open", { id }); if (o.status !== 200) throw new Error(`example ${id}: ${o.status}`); await api("POST", "/v1/project/settings", { mode: "full" });
    if (solve) { const j = await job("/v1/project/solve", { module: "all" }); if (j.state !== "done") throw new Error(`solve all: ${JSON.stringify(j.error || j.state).slice(0, 200)}`); } await refresh(); await settle(300); };
  const setting = async (key) => ((await api("GET", "/v1/settings")).body.settings.find((s) => s.key === key) || {}).value;
  const palette = async (q) => { await page.keyboard.press("Control+K"); await waitFor(() => document.activeElement && document.activeElement.classList.contains("palette-input"), null, 3000, 30); await page.keyboard.type(q); await sleep(500); return ev(() => [...document.querySelectorAll("#palette-list .palette-item")].map((e) => ({ kind: e.dataset.kind, id: e.dataset.id, title: e.querySelector(".palette-title").textContent, active: e.classList.contains("active") }))); };
  const folders = async () => (await api("GET", "/v1/folders")).body;

  await ready();
  for (const s of ["Plugins", "AI agents", "Appearance", "Units", "Solvers", "Launch site defaults", "Reports", "GPU", "Shortcuts"]) await api("POST", "/v1/settings/reset", { section: s });       // a second run starts as the first did
  await page.reload(); await ready();
  R.fresh = { plugins_on: (await api("GET", "/v1/plugins")).body.on, agent_on: (await api("GET", "/v1/agent")).body.on };
  await example(IN.example);

  // ---------------------------------------------------------------- first and later visits (before anything else has shown the pages)
  await section("switch", "UX-SE1", async () => {
    await sleep(1500);                                                        // the pages load ahead when the window is idle
    const later = QUICK ? 5 : 6;
    for (const [key, pid, t] of NEW_TABS) R.page_switch[key] = { first_ms: null, later_ms: [] };
    await nav("designer"); await settle(600);
    R.page_switch.home.first_ms = await nav("home"); await settle(300);
    for (const pid of ["certification", "settings"]) {
      await nav(pid); await settle(500);
      for (const [key, p, t] of NEW_TABS) if (p === pid) { R.page_switch[key].first_ms = await tab(pid, t); await settle(250); }
    }
    for (let k = 0; k < later; k++) {
      await nav("designer"); await settle(200); R.page_switch.home.later_ms.push(await nav("home")); await settle(150);
      for (const pid of ["certification", "settings"]) { await nav(pid); await settle(150); for (const [key, p, t] of NEW_TABS) if (p === pid) { R.page_switch[key].later_ms.push(await tab(pid, t)); await sleep(90); } }
    }
  });

  // ---------------------------------------------------------------- Home
  await section("home", "HOME-01", async () => {
    await example(IN.example, true);
    await nav("home"); await settle(1500);
    const hero = await text("#home-hero"), badges = await ev(() => [...document.querySelectorAll("#home-badges .ver-badge")].map((b) => b.innerText.replace(/\s+/g, " ")));
    both("HOME-01 UX-H1", "home_hero", "hero: the app, its version and the versions of the engines", hero.length > 20 && badges.length >= 4 && badges.some((b) => /NASA CEA \d/.test(b)) && badges.some((b) => /RocketPy \d/.test(b)) && badges.some((b) => /App \d/.test(b)), badges);
    both("HOME-01 UX-H1", "home_offline_badge", "the 'Offline ready' badge", /Offline ready/.test(await text("#home-offline")));
    const cur = await ev(() => [...document.querySelectorAll("#home-current .home-cur-item")].map((e) => ({ cls: e.className, state: (e.querySelector(".lane-state") || {}).innerText, shapes: e.querySelectorAll("svg polygon, svg polyline, svg path").length, label: (e.querySelector("svg[role=img]") || document.body).getAttribute("aria-label"), name: e.querySelector(".cur-name").innerText })));
    both("HOME-03 UX-H2", "home_project_strip", "project strip: rocket, motor and flight, each with its solve state", cur.length === 3 && cur.every((c) => /solved/i.test(c.state)), cur);
    both("HOME-03 UX-H2", "home_rocket_view", "the rocket from the side, drawn to scale", /cur-rocket/.test(cur[0].cls) && cur[0].shapes >= 5 && !!cur[0].label, cur[0]);
    both("HOME-03 UX-H2", "home_motor_view", "the motor in section", /cur-motor/.test(cur[1].cls) && cur[1].shapes >= 3 && !!cur[1].label, cur[1]);
    const home = (await api("GET", "/v1/home")).body, k = await ev(() => Object.fromEntries([...document.querySelectorAll("#home-kpis .kpi")].map((e) => [e.dataset.kpi, e.querySelector(".kpi-value").innerText])));
    const want = {}; for (const x of home.kpis) want[x.id] = await ev(async ([v, kind]) => { const { fmt } = await import("/static/js/format.js"); return (await fmt(v, kind)).text; }, [x.value, x.kind]);
    both("UX-H2", "home_kpis", "five headline numbers, equal to the solved results", home.kpis.length === 5 && home.kpis.every((x) => x.value !== null && (k[x.id] || "").replace(/\s+/g, "") === want[x.id].replace(/\s+/g, "")), { k, want });
    await nav("flight"); await settle(400); await nav("home"); await settle(800);
    const lanes = await ev(() => [...document.querySelectorAll("#home-lanes .lane-item")].map((e) => ({ id: e.dataset.page, state: e.querySelector(".lane-state").innerText, used: (e.querySelector(".lane-used") || {}).innerText || "" })));
    both("UX-H3", "home_lanes", "workflow lanes with states and when each page was last used", lanes.length >= 15 && lanes.every((l) => l.state) && /just now|min ago/.test((lanes.find((l) => l.id === "flight") || {}).used), lanes.slice(0, 20));
    // recent: a project saved from here is listed, with its picture, and opens
    const file = path.join((await folders()).folder, "e2e_T25_recent.rocketstudio");
    const sv = await api("POST", "/v1/project/save", { path: file }); await nav("designer"); await nav("home"); await settle(600);
    const recent = await waitFor((f) => { const e = [...document.querySelectorAll("#home-recent .recent-item")].find((x) => x.dataset.path === f); return e && e.querySelector("svg") ? e.innerText : null; }, file, 15000);
    both("HOME-02 UX-H4", "home_recent", "recent projects with a picture", sv.status === 200 && !!recent, { saved: sv.status, recent });
    await api("POST", "/v1/project/new", { name: "Empty one" }); await refresh(); await settle(300);
    await click("#home-recent .recent-item"); await settle(700);
    cov("HOME-02 UX-H4", "a recent project opens with one click", (await status()).path === file, (await status()).path);
    const ex = await waitFor(() => { const c = [...document.querySelectorAll("#home-examples .ex-card[data-example]")]; return c.length >= 6 && c.every((e) => e.querySelector("svg")) ? c.map((e) => [e.dataset.example, e.querySelectorAll("svg polygon, svg polyline, svg path").length]) : null; }, null, 30000);
    both("HOME-02 UX-H4", "home_examples_pictures", "every example has its picture", !!ex && ex.every(([, n]) => n >= 3), ex);
    cov("HOME-02 UX-H4", "quick launch: new project, open, demo", await exists("#home-new") && await exists("#home-open") && await ev(() => [...document.querySelectorAll(".project-actions .btn")].some((b) => /demo/i.test(b.textContent))));
    await shot("home");
  });

  // ---------------------------------------------------------------- Settings
  await section("settings", "UX-SE1", async () => {
    await openTab("settings", "Appearance");
    const secs = await ev(() => [...document.querySelectorAll(".settings-nav button")].map((b) => b.textContent));
    cov("UX-SE1", "the sections stand in a list on the left", JSON.stringify(secs) === JSON.stringify(SECTIONS), secs);
    await ev(() => document.getElementById("set-search").focus()); await page.keyboard.type("rail length"); await sleep(600);
    const hits = await ev(() => [...document.querySelectorAll("#set-found-list .palette-item")].map((e) => e.innerText.replace(/\n/g, " · "))); await page.keyboard.press("Enter"); await settle(900);
    const at = await ev(() => ({ section: (document.querySelector(".settings-nav [aria-current=true]") || {}).textContent, found: (document.querySelector(".set-row.found") || { dataset: {} }).dataset.setting, focus: document.activeElement.id }));
    both("UX-SE1", "settings_search", "search finds a setting by its words, opens its section and puts the focus on it", hits.length > 0 && at.section === "Launch site defaults" && !!at.found && /^set-site-/.test(at.focus), { hits: hits.slice(0, 4), at });
    // preview, theme, accents (SET-02, UI-02)
    await tab("settings", "Appearance"); await settle(500);
    const look = () => ev(() => { const e = document.querySelector("#set-preview .btn.primary"), k = document.querySelector("#set-preview .kpi"); return { accent: getComputedStyle(e).backgroundColor, card: getComputedStyle(k).backgroundColor, curves: document.querySelectorAll("#set-preview .prev-plot polyline").length, width: (document.querySelector("#set-preview .prev-plot polyline") || document.body).getAttribute("stroke-width"), points: document.querySelectorAll("#set-preview .prev-plot circle").length, grid: document.querySelectorAll("#set-preview .prev-plot line").length }; });
    const a0 = await look(); await click('#set-theme button', "Light"); const a1 = await look(); await click('#set-theme button', "Dark");
    both("UX-SE1 SET-02", "settings_preview", "the preview card shows the theme at once", a0.card !== a1.card && a0.curves === 2, { a0, a1 });
    const seen = new Set();
    for (const a of ACCENTS) { await click(`.swatches [data-accent=${a}]`); seen.add((await look()).accent); }
    both("UI-02 SET-02", "accents", "five accents, each with its own colour, stored", seen.size === 5 && await setting("accent") === "green", [...seen]);
    await click(".swatches [data-accent=blue]");
    const fs0 = await ev(() => parseFloat(getComputedStyle(document.querySelector(".set-title")).fontSize)); await seg("set-font", "Larger"); const fs1 = await ev(() => parseFloat(getComputedStyle(document.querySelector(".set-title")).fontSize));
    await shot("settings_appearance_larger"); await seg("set-font", "Normal");
    both("UI-02 SET-02", "font_size", "text size changes every text and is stored", fs1 > fs0 * 1.1, { fs0, fs1 });
    await seg("set-plot-lines", "Thick"); await change("#set-plot-points", true); const st = await look(); await change("#set-plot-grid", false); const st2 = await look();
    await example(IN.example, true); await openTab("flight", "Plots", 1200);
    const uplot = await count(".page:not([hidden]) .u-wrap canvas");
    both("SET-02", "plot_style", "plot style: thicker lines, points and no grid in the preview and stored", Number(st.width) > Number(a0.width) && st.points > 10 && a0.points === 0 && st2.grid === 0 && (await setting("plot_style.lines")) === "thick" && uplot > 0, { st, st2, uplot });
    await shot("plot_style"); await api("POST", "/v1/settings/reset", { section: "Appearance" }); await page.reload(); await ready();
    // units and decimals (SET-01)
    await openTab("settings", "Units");
    const ex0 = await text("#set-number-example"); await change("#set-decimals", "1"); const ex1 = await waitFor((o) => { const t = document.getElementById("set-number-example").innerText; return t !== o ? t : null; }, ex0, 5000);
    both("SET-01", "decimals", "decimal places: every number shows as many as chosen", !!ex1 && /1[,. ]?234\.6/.test(ex1.replace(/,/g, "")), { ex0, ex1 });
    await seg("set-units", "Imperial"); const imp = await waitFor((o) => { const t = document.getElementById("set-number-example").innerText; return t !== o && /ft|in/.test(t) ? t : null; }, ex1, 5000);
    const opts = await count("#set-overrides select"); await change("#set-overrides select", await ev(() => document.querySelector("#set-overrides select").options[1].value));
    both("SET-01", "units", "unit system and a unit for each quantity", !!imp && opts >= 5 && (await setting("unit_system")) === "Custom", { imp, opts });
    await change("#set-decimals", "-1"); await api("POST", "/v1/settings/reset", { section: "Units" }); await page.reload(); await ready();
    // what new projects start with (SET-03, SET-04, SET-08)
    await openTab("settings", "Solvers"); await change("#set-mc_seed", "777"); await change("#set-flight_max_step_s", "0.02"); await seg("set-thermo", "Frozen from the chamber");
    await tab("settings", "Launch site defaults"); await settle(400); await change("#set-site-rail_length_m", "4.5"); await change("#set-site-elevation_m", "321"); await click("#set-site-save");
    await tab("settings", "Reports"); await settle(500); await change("#set-report-author", "E. Tester"); await seg("set-report-page", "Letter");
    await ev(() => { const d = [...document.querySelectorAll("#set-report-sections details")].find((x) => /Flight report/.test(x.textContent)); d.open = true; }); await change("#set-sec-flight-provenance", false);
    await shot("settings_reports");
    await api("POST", "/v1/project/new", { name: "Defaults" }); await refresh();
    await openTab("reports", "Builder", 1800); await ev(() => window.__reports.setKind("flight")); await settle(1200);
    const rp = await ev(() => ({ author: document.getElementById("rp-cover-author").value, size: window.__reports.state.page_size, prov: document.getElementById("rp-sec-provenance").checked, summary: document.getElementById("rp-sec-summary").checked }));
    both("SET-08", "report_defaults_used", "a new project's reports start with the name, the paper and the sections chosen in Settings", rp.author === "E. Tester" && rp.size === "Letter" && rp.prov === false && rp.summary === true, rp);
    await api("POST", "/v1/project/inputs", { module: "design", inputs: IN.design }); await refresh();
    const env = (await api("GET", "/v1/flight/state")).body, mcs = (await api("GET", "/v1/mc/state")).body;
    const site = env && env.environment, seed = JSON.stringify(mcs).includes("777");
    cov("SET-04", "a new project flies from the launch site chosen in Settings", !!site && Math.abs(site.site.elevation_m - 321) < 1e-9 && Math.abs(site.rail.length_m - 4.5) < 1e-9, site && { site: site.site, rail: site.rail });
    both("SET-03", "solver_defaults_new_project", "a new project's solvers start with the chosen settings", seed && /"integrator":\{[^}]*"max_step_s":0\.02/.test(JSON.stringify(env)), { seed, integ: (JSON.stringify(env).match(/"integrator":\{[^}]*\}/) || [])[0] });
    for (const s of ["Solvers", "Launch site defaults", "Reports"]) await api("POST", "/v1/settings/reset", { section: s });
    // folders, GPU, online data, file (SET-05, 06, 07)
    await page.reload(); await ready(); await openTab("settings", "Libraries & data folder", 900);
    const lib = await ev(() => [...document.querySelectorAll("#set-libraries tbody tr")].map((r) => r.innerText.replace(/\s+/g, " "))), f = await folders();
    both("SET-05", "folders_shown", "the data folder and every library with its place", lib.length === f.libraries.length && lib.every((t, i) => t.includes(f.libraries[i].title)) && (await text("#set-folders")).includes(f.folder), lib.length);
    await clearToasts(); await click("#set-export"); const exp = await waitFor(() => { const t = [...document.querySelectorAll(".toast")].map((x) => x.innerText).find((x) => /Settings exported/.test(x)); return t || null; }, null, 8000);
    const file = exp && exp.split("\n").map((s) => s.trim()).find((s) => s.endsWith(".json")), doc = file && fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : null;
    both("SET-05 UX-SE1", "settings_export", "the settings go into one file", !!doc && Object.keys(doc.settings || {}).length >= 30, { exp, n: doc && Object.keys(doc.settings || {}).length });
    const other = { ...doc, settings: { ...doc.settings, theme: "light", accent: "violet", "online.enabled": true, plugins_on: true } }; delete other.settings["online.enabled"]; delete other.settings.plugins_on;
    await clearToasts(); await page.setInputFiles("#set-import-file", { name: "settings.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(other)) }); await settle(1200);
    both("SET-05 UX-SE1", "settings_import", "a settings file is read back, and online data, plugins and the agents' server stay as they were", (await setting("accent")) === "violet" && (await setting("theme")) === "light" && (await toasts()).some((t) => /settings read/.test(t) && /Online data \(off\)/i.test(t)) && !(await api("GET", "/v1/plugins")).body.on, await toasts());
    await tab("settings", "Appearance"); await settle(300); await click("#set-reset"); await settle(400);
    both("UX-SE1", "settings_reset_section", "'Reset section' brings the defaults back", (await setting("accent")) === "blue" && (await setting("theme")) === "dark");
    await tab("settings", "GPU"); await settle(400); await seg("set-gpu", "The fast one");
    both("SET-07", "gpu_choice", "the graphics card to ask Windows for, and the one in use", (await setting("gpu.preference")) !== "auto" && /In use now/.test(await text("#set-gpu-used")), await text("#set-gpu-used"));
    await api("POST", "/v1/settings/reset", { section: "GPU" });
    await tab("settings", "Online data"); await settle(700);
    cov("SET-06", "online data: off, every source with its host, size and last download, and the log of what was sent", /Off: the app sends nothing/.test(await text("#set-online-panel")) && await count("#set-weather tbody tr") === 5 && /thrustcurve/i.test(await text("#set-online-panel")) && /What was sent/.test(await text("#set-online-panel")));
    await tab("settings", "Safety checks"); await settle(700);
    cov("SET-09", "the limits of the safety checks", await count("#set-safety-panel input") >= 15, await count("#set-safety-panel input"));
    await shot("settings_safety");
  });

  // ---------------------------------------------------------------- the command palette, shortcuts and right-click menus (SH-07)
  await section("palette", "SH-07", async () => {
    await example(IN.example, true); await nav("home"); await settle(500);
    let r = await palette("solve everything"); const opens = await exists(".palette-input");
    both("SH-07", "palette_actions", "the palette finds actions", r[0] && r[0].kind === "action" && r[0].id === "solve_all", r.slice(0, 3)); R.keyboard.palette_opens = opens; await modalClose();
    r = await palette("monte carlo"); both("SH-07", "palette_pages", "… pages", r.some((x) => x.kind === "page" && /Monte Carlo/.test(x.title)), r.slice(0, 4));
    const before = r.findIndex((x) => x.active); await page.keyboard.press("ArrowDown"); await sleep(120); const moved = await ev(() => [...document.querySelectorAll("#palette-list .palette-item")].findIndex((e) => e.classList.contains("active"))); R.keyboard.palette_arrows = before === 0 && moved === 1; await modalClose();
    await palette("Go to Monte Carlo"); await page.keyboard.press("Enter"); await settle(900); R.keyboard.palette_runs = await ev(() => location.hash) === "#/monte-carlo" && !await exists(".palette-input");
    r = await palette("accent"); const s0 = r.find((x) => x.kind === "setting"); await modalClose(); both("SH-07", "palette_settings", "… settings", !!s0 && /accent/i.test(s0.title), r.slice(0, 4));
    const st = (await api("GET", "/v1/design/state")).body.design, fins = []; (function w(c) { if (/fins$/.test(c.type)) fins.push(c); for (const x of c.children || []) w(x); })(st.rocket);
    r = await palette(fins[0].name); const c0 = r.findIndex((x) => x.kind === "component"); for (let i = 0; i < c0; i++) await page.keyboard.press("ArrowDown"); await page.keyboard.press("Enter"); await settle(1800);
    both("SH-07", "palette_components", "… parts of the rocket, and opens them in the designer", c0 >= 0 && await ev((id) => location.hash === "#/designer" && window.__designer.S.sel.includes(id), fins[0].id), { r: r.slice(0, 4), sel: await ev(() => window.__designer && window.__designer.S.sel) });
    r = await palette("static margin"); const t0 = r.findIndex((x) => x.kind === "term"); for (let i = 0; i < t0; i++) await page.keyboard.press("ArrowDown"); await page.keyboard.press("Enter"); await settle(1500);
    both("SH-07", "palette_terms", "… terms of the glossary", t0 >= 0 && await ev(() => location.hash === "#/help"), r.slice(0, 4));
    r = await palette("FLT-16"); both("SH-07", "palette_features", "… features by their number", r.some((x) => x.kind === "feature" && x.id === "FLT-16"), r.slice(0, 4)); await shot("palette"); await modalClose();
    await ev(() => document.activeElement && document.activeElement.blur()); await page.keyboard.press("?"); await settle(500);
    const sheet = await ev(() => [...document.querySelectorAll(".modal .keys-table tbody tr")].length); await modalClose();
    // another key for an action, then its own again
    await openTab("settings", "Shortcuts"); let own = null;
    await ev(() => document.querySelector("[data-change=save_as]").click()); await sleep(200); await page.keyboard.press("Control+Shift+E"); await settle(700); own = await setting("shortcuts");
    const row = await ev(() => document.querySelector("tr[data-action=save_as]").innerText.replace(/\s+/g, " "));
    await ev(() => document.querySelector("[data-change=save]").click()); await sleep(200); await page.keyboard.press("Control+K"); await settle(500); const no = await ev(() => document.querySelector("tr[data-action=save] .set-key-msg").textContent);
    both("SH-07", "shortcuts_list", "the list of shortcuts opens with ?, and an action can have other keys (never one that is taken)", sheet >= 15 && own && own.save_as === "Ctrl+Shift+E" && /Ctrl\+Shift\+E/.test(row) && /already/.test(no), { sheet, own, row, no });
    await click("#set-reset"); await settle(400);
    // right-click: a plot, a table, a card, the page's background
    await nav("flight"); await settle(1200);
    const box = await ev(() => { const e = document.querySelector("#fl-kpi-apogee").getBoundingClientRect(); return [e.left + 20, e.top + 30]; });
    await page.mouse.click(box[0], box[1], { button: "right" }); await settle(300);
    const m1 = await ev(() => [...document.querySelectorAll("[role=menu] [role=menuitem]")].map((e) => e.innerText.trim())); R.keyboard.menu_opens = false; await page.keyboard.press("Escape"); await settle(200); const shut = !await exists("[role=menu]");
    await ev(() => { const b = document.querySelector("#fl-kpi-apogee button, #fl-kpi-apogee [tabindex='0']"); b.focus(); }); await page.keyboard.press("Shift+F10"); await settle(300); R.keyboard.menu_opens = await exists("[role=menu]");
    const f0 = await ev(() => document.activeElement.innerText); await page.keyboard.press("ArrowDown"); await sleep(120); const f1 = await ev(() => document.activeElement.innerText); R.keyboard.menu_arrows = !!f1 && (f0 !== f1 || m1.length === 1);
    await page.keyboard.press("Escape"); await settle(250); R.keyboard.menu_closes = !await exists("[role=menu]") && await ev(() => !!document.activeElement.closest("#fl-kpi-apogee"));
    cov("SH-07", "a card's menu opens under the pointer and from the keyboard, and Esc gives the focus back", m1.length >= 1 && shut && R.keyboard.menu_closes, { m1, shut });
  });

  // ---------------------------------------------------------------- several parts at once (SH-07)
  await section("tree", "SH-07", async () => {
    await example("three-stage-model"); await nav("designer"); await waitFor(() => window.__designer && window.__designer.S.design, null, 20000); await settle(1200);
    const parts = (d) => { const out = []; (function w(c) { out.push(c); for (const x of c.children || []) w(x); })(d.rocket); return out; };
    const design = async () => (await api("GET", "/v1/design/state")).body.design;
    const d0 = await design(), tubes = parts(d0).filter((c) => c.type === "body_tube");
    const xy = (id) => ev((i) => { const e = document.querySelector(`#rd-ti-${CSS.escape(i)} > .rd-row .rd-name`); e.scrollIntoView({ block: "nearest" }); const b = e.getBoundingClientRect(); return [b.left + 8, b.top + b.height / 2]; }, id);
    const p0 = await xy(tubes[0].id); await page.mouse.click(p0[0], p0[1]); await settle(300);
    await page.keyboard.press("Shift+ArrowDown"); await settle(250); await page.keyboard.press("Shift+ArrowDown"); await settle(250); const ext = await ev(() => window.__designer.S.sel.length); R.keyboard.tree_extends_selection = ext === 3;
    await page.mouse.click(...await xy(tubes[0].id)); await settle(200); await page.keyboard.down("Control"); await page.mouse.click(...await xy(tubes[1].id)); await page.keyboard.up("Control"); await settle(400);
    both("SH-07", "tree_multi_select", "Ctrl+click and Shift+arrows select several parts", ext === 3 && await ev(() => window.__designer.S.sel.length) === 2, { ext });
    const q = await xy(tubes[1].id); await page.mouse.click(q[0], q[1], { button: "right" }); await settle(300);
    const items = await ev(() => [...document.querySelectorAll("[role=menu] [role=menuitem]")].map((e) => e.innerText.trim().split("\n")[0])), place = await ev(() => { const b = document.querySelector("[role=menu]").getBoundingClientRect(); return [b.left, b.top]; });
    both("SH-07", "tree_context_menu", "the tree's menu opens at the pointer and holds what can be done", ["Edit 2 parts together", "Add child", "Duplicate", "Copy", "Cut", "Paste into", "Delete", "Hide", "Lock", "Rename", "Select every"].every((w) => items.some((t) => t.startsWith(w))) && Math.abs(place[0] - q[0]) < 40 && place[1] < q[1] + 40, { items, place, q });
    await shot("tree_menu");
    await click("[role=menu] [role=menuitem]", "Select every"); await settle(400);
    const all = await ev(() => window.__designer.S.sel.length), title = await text("#rd-ed-title");
    await click("#rd-ed-t1"); const undo0 = (await status()).undo;
    const finish = await ev(() => { const s = [...document.querySelectorAll("#rd-ed-p1 select")].find((x) => [...x.options].some((o) => o.value === "mirror")); return s && s.id; }); await change(`#${finish}`, "mirror"); await settle(1200);
    const d1 = await design(), undo1 = (await status()).undo, now = parts(d1).filter((c) => c.type === "body_tube").map((c) => c.finish);
    await api("POST", "/v1/project/undo", {}); await refresh(); await settle(900); const d2 = await design();
    both("SH-07", "tree_multi_edit_one_undo", "one change goes to every selected part and one undo takes it back", all === tubes.length && title === `${tubes.length} parts selected` && now.every((x) => x === "mirror") && undo1 === undo0 + 1 && JSON.stringify(d2.rocket) === JSON.stringify(d0.rocket), { all, title, now, undo0, undo1 });
  });

  // ---------------------------------------------------------------- autosave and the copy of an app that was killed (SH-08)
  await section("autosave", "SH-08", async () => {
    await example(IN.example); await refresh();
    const env = (await api("GET", "/v1/project/module/environment")).body.inputs; await api("POST", "/v1/project/inputs", { module: "environment", inputs: { ...env, rail: { ...env.rail, length_m: 3.21 } } }); await refresh();
    const line = await waitFor(() => { const t = document.getElementById("sb-autosave").innerText; return /Copy made \d\d:\d\d/.test(t) ? t : null; }, null, 75000, 1000);
    both("SH-08", "autosave_status", "the status bar says when the last copy was made, within a minute of a change", !!line, line);
    // a copy that a killed app left behind is laid into the folder; the next start asks
    const dir = path.join((await folders()).folder, "autosave"); fs.mkdirSync(dir, { recursive: true });
    for (const f of IN.recovery.files) fs.writeFileSync(path.join(dir, f.name), Buffer.from(f.base64, "base64"));
    await page.reload(); await ready();
    const ask = await waitFor(() => { const e = document.querySelector("#recovery"); return e ? { title: document.querySelector(".modal .modal-title, .modal h2").innerText, text: e.innerText, offers: e.querySelectorAll(".offer").length } : null; }, null, 10000);
    both("SH-08", "recovery_prompt", "after a crash the start asks: open the copy, discard it or decide later", !!ask && ask.offers >= 1 && ask.text.includes(IN.recovery.name) && /Discard/.test(ask.text) && /closed without saving/.test(ask.title), ask);
    await shot("recovery");
    await ev((n) => { const o = [...document.querySelectorAll("#recovery .offer")].find((e) => e.innerText.includes(n)); o.querySelector(".btn.primary").click(); }, IN.recovery.name); await settle(1500);
    const s2 = await status(), rail = (((await api("GET", "/v1/flight/state")).body.environment || {}).rail || {}).length_m;
    both("SH-08", "recovery_opens", "the copy opens as unsaved work with the last edit in it", s2.name === IN.recovery.name && s2.dirty === true && Math.abs(rail - IN.recovery.rail_length_m) < 1e-12 && !await exists("#recovery"), { name: s2.name, dirty: s2.dirty, rail });
    cov("SH-08", "an opened copy is not offered again", !(await api("GET", "/v1/autosave")).body.offers.some((o) => o.name === IN.recovery.name));
  });

  // ---------------------------------------------------------------- packs, IREC checks, failure table
  await section("cert", "UX-CE3", async () => {
    await example(IN.example, true); await openTab("certification", "Document packs", 1200);
    const row = (id) => ev((i) => { const r = document.querySelector(`#pk-documents tr[data-doc=${i}]`); return r && { status: r.dataset.status, on: r.querySelector("input").checked, text: r.innerText.replace(/\s+/g, " ") }; }, id);
    await seg("pk-pick", "Level 3"); await settle(500);
    const docs = (await api("GET", "/v1/packs")).body; const id0 = docs.documents.find((d) => d.chosen).id; await ev((i) => document.getElementById(`pk-doc-${i}`).click(), id0); await settle(600); const off = await row(id0); await ev((i) => document.getElementById(`pk-doc-${i}`).click(), id0); await settle(600); const on = await row(id0);
    both("UX-CE3 CERT-02", "pack_choose", "the builder: a pack, and which documents go into it", docs.pack === "l3" && docs.documents.length >= 8 && off.on === false && on.on === true, { off, on });
    const miss = await ev(() => [...document.querySelectorAll("#pk-documents tr[data-status=missing]")].map((r) => [r.dataset.doc, !!r.querySelector("[id^=pk-go-]"), r.innerText.replace(/\s+/g, " ")]));
    const go = miss[0] && await ev((i) => { document.getElementById(`pk-go-${i}`).click(); return true; }, miss[0][0]); await settle(900); const went = await ev(() => location.hash + (document.querySelector(".page:not([hidden]) [role=tab][aria-selected=true]") || {}).textContent);
    both("UX-CE3 CERT-02", "pack_missing_links", "what is missing is listed with a link to where it is made", miss.length >= 1 && miss.every((m) => m[1]) && go && went !== "#/certificationDocument packs", { miss, went });
    await openTab("certification", "Document packs", 900);
    const tid = docs.texts.find((t) => docs.documents.some((d) => d.chosen && d.texts.includes(t.id))).id;
    await click(`#pk-text-${tid}`); await settle(300); await change("#pk-area", "The fin can is bonded with aerospace epoxy.\nChecked by E. Tester."); await shot("pack_text"); await click(".modal-actions .btn", "Save the text"); await settle(700);
    const t1 = (await api("GET", "/v1/packs")).body.texts.find((t) => t.id === tid);
    both("CERT-02", "l3_template_edit", "a template's text can be edited and is kept", t1.edited === true && /aerospace epoxy/.test(t1.text), t1.text.slice(0, 80));
    await clearToasts(); await click("#pk-export-pdf"); const w = await waitFor(() => { const t = [...document.querySelectorAll(".toast")].map((x) => x.innerText).find((x) => /exported/.test(x)); return t || null; }, null, 60000);
    const pdf = w && w.split("\n").map((s) => s.trim()).find((s) => s.endsWith(".pdf"));
    both("UX-CE3 CERT-02", "pack_pdf", "the pack is one PDF", !!pdf && fs.existsSync(pdf) && fs.readFileSync(pdf).subarray(0, 5).toString() === "%PDF-" && fs.statSync(pdf).size > 20000, homeOut(w));
    await shot("packs");
    await seg("pk-pick", "Competition"); await settle(500); const comp = (await api("GET", "/v1/packs")).body;
    cov("CERT-03", "the competition pack holds the technical report, the checks, the test data and the dispersion", comp.pack === "competition" && comp.documents.length >= 8 && comp.documents.every((d) => d.title && d.status), comp.documents.map((d) => `${d.id} ${d.status}`));
    // IREC
    await tab("certification", "IREC checks"); await settle(1500);
    const ir = () => ev(() => Object.fromEntries([...document.querySelectorAll("#ir-rows tr[data-rule]")].map((r) => [r.dataset.rule, r.dataset.verdict]))), v0 = await ir();
    const plots = await ev(() => document.querySelectorAll("#ir-graph .u-wrap").length);
    both("CERT-09", "irec_flags", "every point of the guide with its limit, this rocket's value and a verdict; the edition is named", Object.keys(v0).length === 12 && Object.values(v0).includes("fail") && Object.values(v0).filter((x) => x === "pass").length >= 6 && /20\d\d/.test(await text("#ir-source")) && /Check the current rules/i.test(await text("#ir-guidance")) && plots === 3, { v0, plots });
    const sp = await ev(() => document.querySelector("#ir-rows tr[data-rule=rail_departure] input").id), was = (await api("GET", "/v1/irec")).body.rows.find((r) => r.id === "rail_departure");
    await change(`#${sp}`, "500"); await settle(900); const v1 = await ir(); await click("#ir-back-rail_departure-" + was.limits[0].field); await settle(800); const v2 = await ir();
    both("CERT-09", "irec_limit_edit", "a limit can be changed and given back", was.verdict === "pass" && v1.rail_departure === "fail" && v2.rail_departure === "pass", { v1: v1.rail_departure, v2: v2.rail_departure });
    await shot("irec");
    const td = await api("POST", "/v1/testdata/import", IN.static_fire); await refresh(); await settle(1500); await tab("certification", "IREC checks"); await settle(1200);
    if (await exists("#ir-csv")) { await clearToasts(); await click("#ir-csv"); }
    const cw = await waitFor(() => { const t = [...document.querySelectorAll(".toast")].map((x) => x.innerText).find((x) => /samples exported/.test(x)); return t || null; }, null, 10000), csv = cw && cw.split("\n").map((s) => s.trim()).find((s) => s.endsWith(".csv"));
    both("CERT-09", "irec_csv", "the static fire goes out as the guide's CSV", !!csv && fs.readFileSync(csv, "utf8").split(/\r?\n/)[0] === "Time (sec),Pressure (pascals),Thrust (newtons)", { import: td.status, cw: homeOut(cw) });
    // failure table
    await tab("certification", "FMEA"); await settle(1200);
    const fm = await ev(() => [...document.querySelectorAll("#fm-rows tr[data-row]")].map((r) => ({ id: r.dataset.row, p: Number(r.querySelector("[data-prio]").textContent), s: [...r.querySelectorAll("[data-score]")].map((x) => Number(x.value)), seed: !!r.querySelector(".fm-seed") || r.dataset.from === "app" })));
    both("CERT-10", "fmea_rows", "failure modes with severity, occurrence, detection and their product, seeded by the app's own findings", fm.length >= 12 && fm.every((r) => r.p === r.s[0] * r.s[1] * r.s[2]) && fm.some((r) => r.seed) && /not a safety analysis/.test(await text("#fm-note")), { n: fm.length, seeds: fm.filter((r) => r.seed).length });
    const one = fm[0]; await ev((i) => { const s = document.querySelector(`#fm-rows tr[data-row="${i}"] [data-score=o]`); s.value = "9"; s.dispatchEvent(new Event("change", { bubbles: true })); }, one.id); await settle(700);
    const p1 = await ev((i) => Number(document.querySelector(`#fm-rows tr[data-row="${i}"] [data-prio]`).textContent), one.id);
    await click("#fm-add"); await settle(300); await change("#fm-in-mode", "The key switch is out of reach on the pad"); await click(".modal-actions .btn", "Add"); await settle(700);
    const added = await ev(() => document.querySelector("#fm-rows tr[data-from=user]") && document.querySelector("#fm-rows tr[data-from=user]").innerText);
    await api("POST", "/v1/project/undo", {}); await refresh(); await settle(900);
    both("CERT-10", "fmea_edit", "a score, a row of your own, and undo", p1 === one.s[0] * 9 * one.s[2] && /key switch/.test(added || "") && !await exists("#fm-rows tr[data-from=user]"), { p1, added });
    await shot("fmea");
  });

  // ---------------------------------------------------------------- reports (RPT-01, RPT-05)
  await section("reports", "RPT-01", async () => {
    await example(IN.example, true); await openTab("reports", "Builder", 1500); await ev(() => window.__reports.setKind("full_review")); await waitFor(() => window.__reports.state.last && window.__reports.state.last.kind === "full_review", null, 30000);
    const r = await ev(() => { const x = window.__reports.state.last; return { pages: x.pages, sections: x.doc.sections.length, quoted: x.status.quoted.length, pictures: document.querySelectorAll("#rp-pages .rp-svg svg").length, toc: document.querySelectorAll("#rp-pages .rp-toc tr").length, shown: document.querySelectorAll("#rp-pages .rp-page").length }; });
    both("RPT-01", "report_full_review", "the combined design review: every solved module, the drawings and the contents", r.pages >= 6 && r.quoted >= 4 && r.pictures >= 3 && r.toc >= 6 && r.shown === r.pages, r);
    await shot("full_review");
    await clearToasts(); await click("#rp-export-html"); const w = await waitFor(() => { const t = [...document.querySelectorAll(".toast")].map((x) => x.innerText).find((x) => /HTML report exported/.test(x)); return t || null; }, null, 60000);
    const f = w && w.split("\n").map((s) => s.trim()).find((s) => s.endsWith(".html")), html = f && fs.existsSync(f) ? fs.readFileSync(f, "utf8") : "";
    both("RPT-05", "report_html", "one HTML file without a script or an address", html.length > 20000 && !/<script/i.test(html) && !/https?:\/\//i.test(html) && /Content-Security-Policy/.test(html), { bytes: html.length, w: homeOut(w) });
  });

  // ---------------------------------------------------------------- Python plugins (FLT-16)
  await section("plugins", "FLT-16", async () => {
    await api("POST", "/v1/settings/reset", { section: "Plugins" }); await example(IN.example);
    await openTab("settings", "Plugins", 900); const p0 = (await api("GET", "/v1/plugins")).body;
    both("FLT-16", "plugin_off_by_default", "plugins are off until the user switches them on", R.fresh.plugins_on === false && p0.on === false && await ev(() => document.querySelector("#set-plugins-on [aria-checked=true], #set-plugins-on [aria-pressed=true], #set-plugins-on .active").textContent) === "Off", p0.on);
    fs.mkdirSync(p0.folder, { recursive: true }); for (const n of ["sea_breeze.py", "hangs_here.py"]) fs.rmSync(path.join(p0.folder, n), { force: true });
    await click("#set-plugins-examples"); await settle(700); await clearToasts();
    const card = (n) => ev((n) => { const e = document.querySelector(`#set-plugin-files [data-plugin="${n}"]`); return e && { state: e.dataset.state, text: e.innerText.replace(/\s+/g, " ") }; }, n);
    const trust = async (n) => { await ev((n) => document.querySelector(`#set-plugin-files [data-plugin="${n}"] .btn`).click(), n); await waitFor(() => document.getElementById("plugin-look"), null, 5000); await settle(300); const t = await text("#plugin-look"); await click(".modal-actions .btn", "Trust exactly this text"); await settle(700); return t; };
    const c0 = await card("sea_breeze.py"); const seen = await trust("sea_breeze.py"); const c1 = await card("sea_breeze.py");
    both("FLT-16", "plugin_trust", "a file is trusted only after its text and its SHA-256 were shown", c0.state === "not_trusted" && /def wind\(/.test(seen) && /[0-9a-f]{64}/.test(seen.replace(/\s/g, "")) && c1.state === "trusted", { c0, c1 });
    await seg("set-plugins-on", "On"); await settle(500); await shot("settings_plugins");
    await openTab("flight", "Summary", 1200); await ev(() => { const c = document.getElementById("fl-plug-card"); const b = c.querySelector("[aria-expanded=false]"); if (b) b.click(); }); await settle(500);
    await change("#fl-pl-sea_breeze_py", true); await settle(900); const run = async () => { await ev(() => { window.__flown = null; (window.__fl || window.__rs.shell.pages.get("flight")).solve().then((j) => { window.__flown = { state: j && j.state, error: j && j.error }; }); }); return waitFor(() => window.__flown, null, 180000, 300); };
    const r1 = await run(); await settle(1200);
    const marks = await ev(() => ({ cards: [...document.querySelectorAll("#fl-kpis .kpi")].map((k) => (k.querySelector(".kpi-marks") || {}).innerText || ""), page: (document.querySelector(".page:not([hidden]) .page-marks") || {}).innerText || "", out: (document.querySelector(".fl-plugin-out") || {}).innerText || "" }));
    const MARK = /modified by plugin sea_breeze\.py [0-9a-f]{8,}/i;
    both("FLT-16", "plugin_flight_marked_cards", "every number of a flight with a plugin says so", r1.state === "done" && marks.cards.length === 9 && marks.cards.every((t) => MARK.test(t)) && /sea_breeze\.py/.test(marks.out), { r1, marks });
    both("FLT-16", "plugin_flight_marked_badges", "the mark stands beside the page's badges, here and on the reports", MARK.test(marks.page), marks.page); await shot("plugin_flight");
    await openTab("home", null, 900); cov("FLT-16", "the mark follows the numbers to Home", (await ev(() => [...document.querySelectorAll("#home-kpis .kpi[data-kpi=apogee] .kpi-marks")].map((e) => e.innerText).join())).match(MARK) !== null);
    await openTab("reports", "Builder", 1200); await ev(() => window.__reports.setKind("flight")); await settle(1200); cov("FLT-16", "the mark stands on every page of the report", await ev(() => { const p = [...document.querySelectorAll("#rp-pages .rp-page")]; return p.length > 0 && p.every((x) => /modified by plugin sea_breeze\.py/.test(x.innerText)); }));
    // one byte of the file changes: it does not run
    fs.appendFileSync(path.join(p0.folder, "sea_breeze.py"), "\n"); await openTab("flight", "Summary", 1200); await ev(() => window.__rs.project.refresh()); await settle(900); const warn = await text("#fl-plug"); await clearToasts();
    await api("POST", "/v1/project/inputs", { module: "environment", inputs: { ...(await api("GET", "/v1/project/module/environment")).body.inputs, rail: { length_m: 2.6, inclination_deg: 88, heading_deg: 0 } } }); await refresh(); await settle(700);
    await run(); await settle(700); const r2 = (await api("GET", "/v1/project/status")).body.modules.flight.status, t2 = await ev(() => (document.querySelector(".page:not([hidden]) .banner.error") || {}).innerText || ""), bar = await text("#statusbar");
    both("FLT-16", "plugin_changed_refused", "a file that changed since it was trusted does not run, and the page says why", /has changed since you trusted it/.test(warn) && r2 === "failed" && /sea_breeze\.py/.test(t2) && /changed/.test(t2) && !/Flight flown/.test(bar), { warn: warn.slice(0, 160), r2, t2, bar });
    // a plugin that never comes back
    fs.writeFileSync(path.join(p0.folder, "hangs_here.py"), "\"\"\"Never comes back.\"\"\"\n\n\ndef wind(height, east, north, api):\n    while True:\n        pass\n");
    await openTab("settings", "Plugins", 900); await click("#set-plugins-again"); await settle(600); await trust("hangs_here.py"); await change("#set-plugins-limit", "0.5"); await clearToasts();
    await openTab("flight", "Summary", 1200); await ev(() => { const c = document.querySelector(".fl-plugin[data-plugin='sea_breeze.py'] input"); if (c && c.checked) c.click(); }); await settle(900);
    await click("#fl-plug .btn", "Take sea_breeze.py out").catch(() => {}); await settle(700); await change("#fl-pl-hangs_here_py", true); await settle(900); await clearToasts();
    const s0 = Date.now(), r3 = await run(), took = Date.now() - s0; await settle(500); const t3 = (await toasts()).join(" ");
    both("FLT-16", "plugin_timeout_message", "a plugin that never returns is stopped at its limit, and the message names it", r3.state === "failed" && /hangs_here\.py/.test(t3) && /0\.5 s|time limit/.test(t3), { r3, t3, took }); await shot("plugin_timeout");
    await api("POST", "/v1/plugins/flight", { plugins: [] }); await api("POST", "/v1/settings/reset", { section: "Plugins" }); for (const n of ["sea_breeze.py", "hangs_here.py"]) fs.rmSync(path.join(p0.folder, n), { force: true });
  });

  // ---------------------------------------------------------------- an AI agent (API-04)
  await section("agent", "API-04", async () => {
    await example(IN.example); await openTab("settings", "AI agents", 900); const a0 = (await api("GET", "/v1/agent")).body;
    both("API-04", "mcp_off_by_default", "the server for AI agents is off until the user switches it on", R.fresh.agent_on === false && a0.on === false && a0.url === null, a0.on);
    await seg("set-mcp-on", "On"); await settle(900); const a = (await api("GET", "/v1/agent")).body;
    cov("API-04", "it listens on this computer only", /^http:\/\/127\.0\.0\.1:\d+\//.test(a.url), a.url);
    let n = 0; const V = "2026-07-28", M = "io.modelcontextprotocol/";
    const tool = async (name, args2 = {}) => { const r = await fetch(a.url, { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json, text/event-stream", Authorization: `Bearer ${a.key}`, "MCP-Protocol-Version": V, "Mcp-Method": "tools/call", "Mcp-Name": name },
      body: JSON.stringify({ jsonrpc: "2.0", id: ++n, method: "tools/call", params: { name, arguments: args2, _meta: { [`${M}protocolVersion`]: V, [`${M}clientInfo`]: { name: "Page test agent", version: "1" }, [`${M}clientCapabilities`]: {} } } }) }); return (await r.json()).result; };
    await tool("open_project", { source: "current" });
    const rail = async () => (await tool("get_inputs", { contains: "rail.length" })).structuredContent.inputs[0].value, before = await rail();
    const answer = async (label) => { const p = tool("set_inputs", { changes: { "environment.rail.length_m": 3.75 } }); const q = await waitFor(() => { const e = document.getElementById("agent-ask"); return e ? { text: e.innerText, focus: document.activeElement.textContent } : null; }, null, 10000); await settle(300); await shot(`agent_${label.startsWith("Allow") ? "allow" : "refuse"}`); const focus = await ev(() => document.activeElement.textContent); await click(".modal-actions .btn", label); return { q, focus, r: await p, open: await exists("#agent-ask") }; };
    const no = await answer("Don't allow"), mid = await rail();
    both("API-04", "mcp_confirm_refuse", "a change asks in the window; 'Don't allow' has the focus and changes nothing", !!no.q && /Page test agent/.test(no.q.text) && /3\.75/.test(no.q.text) && /Don/.test(no.focus) && no.r.isError === true && mid === before, { no, before, mid });
    const yes = await answer("Allow"), after = await rail();
    both("API-04", "mcp_confirm_allow", "'Allow' lets that one change through, on the agent's copy only", yes.r.isError === false && after === 3.75 && Math.abs((await api("GET", "/v1/project/module/environment")).body.inputs.rail.length_m - before) < 1e-12 && !yes.open, { r: yes.r, after });
    await settle(700); cov("API-04", "the page lists what the agent did", await count("#set-mcp-log tbody tr") >= 5, await text("#set-mcp-log")); await shot("settings_agents");
    await seg("set-mcp-on", "Off"); await settle(500); const dead = await fetch(a.url, { method: "POST", body: "{}" }).then((r) => r.status).catch(() => "no answer"); cov("API-04", "switched off, the address no longer answers, also to a program that was connected", dead === "no answer", dead);
  });

  // ---------------------------------------------------------------- contrast in four themes and five accents, keyboard walk
  // ---------------------------------------------------------------- every page of T25 fits the app's own window and the smallest one, scroll bars shown
  await section("fit", "UX-SE1", async () => {
    await modalClose(); await example(IN.example, true);
    const wide = [], pages = [...NEW_TABS.map(([, pid, t]) => [pid, t]), ["reports", null], ["flight", null]];
    for (const [w, hgt] of args.cdp ? [[0, 0]] : [[1440, 860], [1280, 720]]) {
      if (w) await page.setViewportSize({ width: w, height: hgt });
      for (const [pid, t] of pages) {
        await openTab(pid, t, 500);
        if (w === 1440 && t === "FMEA") await shot("fmea_window");
        if (pid === "flight") { await ev(() => { const b = document.querySelector("#fl-plug-card [aria-expanded=false]"); if (b) b.click(); }); await settle(400); }
        wide.push(...(await ev((pid) => [...document.querySelectorAll(pid === "flight" ? "#fl-plug-card, #fl-plug-card *" : `.page[data-page-id="${pid}"], .page[data-page-id="${pid}"] *`)].filter((e) => e.offsetParent && e.clientWidth > 0 && e.scrollWidth > e.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(e).overflowX) && !/^(TEXTAREA|INPUT|SELECT)$/.test(e.tagName))
          .map((e) => `${e.getAttribute("aria-label") || e.id || e.className} ${e.scrollWidth} px in ${e.clientWidth} px`), pid)).map((x) => `${pid}${t ? `/${t}` : ""} at ${w || "the app's size"}: ${x}`));
      }
    }
    if (!args.cdp) await page.setViewportSize({ width: W, height: H });
    cov("UX-SE1 UX-H1 UX-CE3", "nothing on a page of T25 is wider than its box", !wide.length, wide.slice(0, 12));
  });

  await section("contrast", "UI-02", async () => {
    await example(IN.example, true);
    await ev(`(() => { ${samplerSource()}\n window.__t25Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setPrefs({ theme: th, accent: "blue" });
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], accents: {}, fails: [] };
      const take = async (key) => { const c = await ev(() => window.__t25Sample()); agg.samples += c.texts; agg.lines += c.lines; if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${key}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${key}: ${c.worst_line_where}`; } for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: key, ...f }); return c.worst_text; };
      for (const [key, pid, t] of NEW_TABS) { await openTab(pid, t, QUICK ? 350 : 700); await take(key); agg.tabs.push(key); if (th === "light" && ["home", "certification/IREC checks", "settings/Plugins"].includes(key)) await shot(`light_${key.replace(/\W+/g, "_")}`); }
      for (const a of ACCENTS) { await setPrefs({ accent: a }); let w = 99; for (const [key, pid, t] of NEW_TABS.filter(([k]) => ["home", "settings/Appearance", "certification/Document packs"].includes(k))) { await openTab(pid, t, 400); w = Math.min(w, await take(`${key}, ${a}`)); } agg.accents[a] = w; }
      R.contrast[th] = agg; log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)} (${agg.worst_line_where})`);
    }
    await setPrefs({ theme: "dark", accent: "blue" });
  });

  await section("keyboard", "UX-SE1", async () => {
    await example(IN.example, true);
    for (const [key, pid, t] of NEW_TABS) {
      await openTab(pid, t, 700);
      await ev(() => { for (const d of document.querySelectorAll(".page:not([hidden]) details")) d.open = true; });                        // what a fold holds is walked too
      // reached = the element, or one with the same stable key (tag, id, aria-label, text): a tab that redraws makes new elements
      const start = await ev(() => { window.__seen = new Set(); window.__keys = new Set(); window.__key = (e) => `${e.tagName}|${e.id || ""}|${e.getAttribute("aria-label") || ""}|${(e.textContent || "").trim().slice(0, 40)}`;
        const pg = document.querySelector(".page:not([hidden])"); const f = pg.querySelector("a[href], button:not([disabled]):not([tabindex='-1']), input:not([disabled]):not([hidden]):not([tabindex='-1']), select:not([disabled]), textarea"); f.focus(); window.__seen.add(document.activeElement); window.__keys.add(window.__key(document.activeElement)); return f.outerHTML.slice(0, 80); });
      const total = await ev(() => document.querySelectorAll("a[href], button, input, select, textarea, [tabindex='0'], summary").length);
      for (let i = 0; i < total + 20; i++) { await page.keyboard.press("Tab"); const back = await ev((i) => { const a = document.activeElement; if (!a || a === document.body) return false; const again = i > 10 && window.__seen.has(a) && [...window.__seen][0] === a; window.__seen.add(a); window.__keys.add(window.__key(a)); return again; }, i); if (back) break; }
      const c = await ev(() => { const pg = document.querySelector(".page:not([hidden])"), vis = (e) => { const b = e.getBoundingClientRect(), s = getComputedStyle(e); return b.width > 0 && b.height > 0 && s.visibility !== "hidden" && !e.closest("[hidden]"); };
        const all = [...pg.querySelectorAll("a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex='-1'])")].filter(vis).filter((e) => e.tabIndex >= 0);
        const missed = all.filter((e) => !window.__seen.has(e) && !window.__keys.has(window.__key(e))); return { focusable: all.length, reached: all.length - missed.length, missed: missed.slice(0, 5).map((e) => window.__key(e)) }; });
      R.keyboard.tabs[key] = c; if (c.reached !== c.focusable) log(`  keyboard ${key}: ${c.reached} of ${c.focusable}; missed ${c.missed.join(", ")} (from ${start})`);
    }
    cov("UX-SE1 UX-H1", "every new page is walked with Tab", Object.values(R.keyboard.tabs).every((c) => c.focusable > 0 && c.reached === c.focusable));
  });

  await nav("home");
  cov("UX-H1", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  R.stray_words = strays.length; R.strays = strays.slice(0, 12);
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.external_requests = ext.length;
  R.external_urls = ext.slice(0, 5);
  for (const id of T25_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T25.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1).split(HOME).join("~") + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T25: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors, ${R.stray_words} stray words, ${R.external_requests} external requests`);
    for (const f of fails) log(`  failed: ${f}`);
    for (const e of R.all_console_errors.slice(0, 10)) log(`  console: ${e.slice(0, 300)}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T25: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: homeOut(String(e.message || e)).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
