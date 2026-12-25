#!/usr/bin/env node
// e2e_T23a.cjs - T23a page run: the motor finder (UX-ML4, MOT-05) run, stopped, sorted, filtered, used and saved; the ejection delay on the
// Flight page and on the flight card, with the Monte Carlo's +- (UX-F9, UX-FC1, MOT-06); a flight of record with a prediction, a log, a photo and
// notes, laid over its log, and the drag correction found, applied and taken off (UX-LB1 to LB3, FLT-23); go/no-go in calm, windy and old air, with
// the wind measured at the pad and other limits (UX-GN1, FLT-24); that none of it makes a result out of date; tab switches, contrast in four themes
// (T18's sampler), the keyboard walk, 0 console errors and 0 external requests.
// Playwright over CDP into the installed app's WebView2 window (source "webview2"), or a local Chromium against the development sidecar
// (source "chrome-cloud"). Writes <out>/ui.json (what verify_T23a P3-P6 read) and screenshots in <out>/ui. The motors, the weather, the log and the
// photo come from run_T23a.py e2edata (<out>/logs/e2e_inputs.json, or --inputs FILE), run with the app's own ROCKETSTUDIO_USER_DATA.
//
// Usage
//   node e2e_T23a.cjs --cdp 9333 --out results/T23a --source webview2
//   node e2e_T23a.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--quick] [--only section,section]
// Exit 0 when the run finished (verify_T23a judges), 2 when it could not run.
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
const ROOT = path.resolve(__dirname, "..", "..");
const OUT = path.resolve(args.out || "results/T23a");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const SOURCE = args.source || "unknown";
const QUICK = !!args.quick;
const W = 1440, H = 860;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// the tabs T23a added (verify_T23a NEW_TABS); null: a page without tabs
const NEW_PAGES = { "motor-library": ["Finder"], logbook: ["Flights", "Predicted and measured", "Drag correction"], "go-no-go": [null] };
const KEY = (pid, t) => (t ? `${pid}/${t}` : pid);
const T23A_IDS = ["UX-ML4", "UX-F9", "UX-FC1", "UX-LB1", "UX-LB2", "UX-LB3", "UX-GN1", "MOT-05", "MOT-06", "FLT-23", "FLT-24"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T23a P5 says "as T18")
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
  const tab = async (pid, name) => (name === null ? 0 : ev(async ([pid, name]) => { const pg = window.__rs.shell.pages.get(pid); const i = [...pg.frame.tabsEl.children].findIndex((b) => b.textContent === name);
    const t0 = performance.now(); pg.frame.setTab(i); await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t0; }, [pid, name]));
  const job = async (route, body = {}, ms = 900000) => { const r = await api("POST", route, body); if (r.status !== 202 && r.status !== 200) return { state: "failed", why: r.body }; const id = r.body && r.body.job_id; if (!id) return { state: "done" };
    const end = Date.now() + ms; while (Date.now() < end) { const s = (await api("GET", `/v1/jobs/${id}`)).body || {}; if (["done", "failed", "cancelled"].includes(s.state)) return s; await sleep(400); } return { state: "timeout" }; };
  const shot = async (name) => { const f = `T23a_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); await wide(name); };
  const wides = [];                                                           // a table that is wider than its box: its last columns are out of sight
  const wide = async (where) => { const bad = await ev(() => (innerWidth < 1280 ? [] : [...document.querySelectorAll(".page:not([hidden]) .table-scroll")].filter((e) => e.offsetParent && e.scrollWidth > e.clientWidth + 1).map((e) => `${e.getAttribute("aria-label")} ${e.scrollWidth} px in ${e.clientWidth} px`))); wides.push(...bad.map((b) => `${where}: ${b}`)); };
  const strays = [];                                                          // a bare "null" or "undefined" that a page prints as text
  const stray = async (where) => { const bad = await ev(() => { const out = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); while (w.nextNode()) { const n = w.currentNode, e = n.parentElement; if (/^(null|undefined|NaN|\[object Object\])$/.test(n.nodeValue.trim()) && e && e.offsetParent && !/^(SCRIPT|STYLE)$/.test(e.tagName)) out.push(e.id || e.className || e.tagName); } return out; }); strays.push(...bad.map((b) => `${where}: ${b}`)); };
  const text = (sel) => ev((s) => { const e = document.querySelector(s); return e ? e.innerText : null; }, sel);
  const exists = (sel) => ev((s) => !!document.querySelector(s), sel);
  const click = (sel) => ev((s) => { const e = document.querySelector(s); if (!e) return false; e.click(); return true; }, sel);
  const change = (sel, v) => ev(([s, v]) => { const e = document.querySelector(s); if (!e) return false; e.value = v; e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); return true; }, [sel, v]);
  const undo = async () => { await api("POST", "/v1/project/undo", {}); await refresh(); await settle(500); };
  const section = async (name, id, fn) => { if (ONLY && !ONLY.includes(name)) return; log(`-- ${name}`); try { await fn(); } catch (e) { log(`  section ${name} crashed: ${e.message}`); R.notes.push(`${name}: ${String(e.message).slice(0, 300)}`); cov(id, `section ${name} ran`, false, String(e.message).slice(0, 300)); } };
  const openTab = async (pid, t, ms = 900) => { await nav(pid); await settle(400); await tab(pid, t); await settle(ms); };
  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(2500);
  await api("POST", "/v1/project/settings", { mode: "full" });
  await setTheme("dark");
  await ev(() => window.__rs.prefs.set({ unit_system: "SI" }));

  // ---------------------------------------------------------------- the page's helpers
  const near = (a, b, rel) => a !== null && b !== null && Math.abs(Number(a) / Number(b) - 1) <= rel;
  const example = async (id) => { const o = await api("POST", "/v1/examples/open", { id }); if (o.status !== 200) throw new Error(`example ${id}: ${o.status}`); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await settle(300); };
  const show = async (sel) => { await ev((s) => { const e = document.querySelector(s); if (e) e.scrollIntoView({ block: "center" }); }, sel); await settle(300); };
  const status = async () => { const st = (await api("GET", "/v1/project/status")).body; return st; };
  const flightIs = async () => (await status()).modules.flight.status;
  const solve = async () => { const s = await job("/v1/flight/solve"); await refresh(); await settle(400); if (s.state !== "done") throw new Error(`the flight was not solved: ${JSON.stringify(s).slice(0, 200)}`); return s; };
  const num = (t) => { const m = String(t || "").replace(/,/g, "").replace("−", "-").match(/-?\d+(\.\d+)?/); return m ? Number(m[0]) : null; };
  const pick = async (sel, v) => { await change(sel, v); await settle(700); };
  const type = async (sel, v) => { await page.fill(sel, String(v)); await page.keyboard.press("Tab"); await settle(700); };
  const finder = async (body = {}) => (await api("POST", "/v1/flier/finder", body)).body;
  const summary = () => ev(() => { const d = document.getElementById("mf-summary").dataset; return { fitting: Number(d.fitting), matches: Number(d.matches), to_fly: Number(d.toFly) }; });
  const col = (k) => ev((k) => [...document.querySelectorAll(`#mf-table tbody tr[data-name] td[data-col='${k}']`)].map((e) => e.innerText.split("\n")[0]), k);
  const names = () => ev(() => [...document.querySelectorAll("#mf-table tbody tr[data-motor]")].map((e) => e.dataset.name));
  const FJ = 'window.__rs.shell.pages.get("motor-library").test.finder.state.job';
  const start = async () => { const old = await ev(`(${FJ} || {}).id || null`); await click("#mf-run"); await waitFor((q) => { const j = window.__rs.shell.pages.get("motor-library").test.finder.state.job; return j && j.id !== q; }, old, 15000, 20); };
  const finished = async () => { await waitFor(() => window.__rs.shell.pages.get("motor-library").test.finder.state.job.finished, null, 300000); await settle(900); };
  const useMotor = async (name) => { const q = await finder({ filters: { text: name } }); const r = q.rows.find((x) => x.designation === name); await api("POST", "/v1/flier/finder/use", { key: r.key, mount: q.mount }); await refresh(); return r; };

  // ---------------------------------------------------------------- MOT-05, UX-ML4: the motor finder
  await section("finder", "UX-ML4", async () => {
    await api("POST", "/v1/project/new", { name: "Empty" }); await refresh();
    await openTab("motor-library", "Finder", 1000);
    const none = await text("#mf-empty");
    await example(IN.example); await solve();
    const before = JSON.stringify((await status()).modules);
    await openTab("motor-library", "Finder", 1000);
    const s0 = await summary();
    cov("UX-ML4", "how many motors fit is said before anything is flown", s0.fitting > 20 && s0.to_fly === s0.fitting && s0.matches === 0 && /too wide/.test(await text("#mf-summary")), s0);
    await shot("finder_before");
    // stopped half-way: what was flown stays
    await start(); await waitFor(() => document.querySelector("#mf-progress button"), null, 10000, 20);
    await click("#mf-progress button"); await finished();
    const cut = await summary();
    feat("finder_cancel", cut.to_fly > 0 && cut.matches === cut.fitting - cut.to_fly && !await exists("#mf-progress"), cut);
    cov("UX-ML4", "a run can be stopped; the motors flown so far stay in the list", R.features.finder_cancel, cut);
    await start(); await finished();
    const all = await summary(), q = await finder({ limit: 500 }), shown = await col("apogee_agl_m");
    feat("finder_runs", all.to_fly === 0 && all.matches === all.fitting && shown.length === q.rows.length && q.rows.every((r, i) => near(num(shown[i]), r.apogee_agl_m, 0.006)), { all, first: shown[0], api: q.rows[0].apogee_agl_m });
    cov("MOT-05", "every fitting motor is flown and listed by apogee with the sidecar's numbers", R.features.finder_runs);
    await shot("finder");
    let sorted = true;
    for (const k of ["rail_exit_speed_m_s", "thrust_weight", "max_mach", "delay_s", "apogee_agl_m"]) {
      await click(`#mf-table [data-sort='${k}']`); await settle(700);
      const down = await names(), want = (await finder({ limit: 500, sort: k })).rows.map((r) => r.designation), mark = await ev((k) => document.querySelector(`#mf-table [data-sort='${k}']`).closest("th").getAttribute("aria-sort"), k);
      sorted = sorted && JSON.stringify(down) === JSON.stringify(want) && mark === "descending";
      if (k === "thrust_weight") { await click(`#mf-table [data-sort='${k}']`); await settle(700); sorted = sorted && JSON.stringify(await names()) === JSON.stringify((await finder({ limit: 500, sort: k, descending: false })).rows.map((r) => r.designation)); }
    }
    feat("finder_sorts", sorted);
    cov("UX-ML4", "each column sorts the list, up and down", sorted);
    const rows = q.rows, count = (f) => rows.filter(f).length;
    await pick("#mf-class-min", "H"); await pick("#mf-class-max", "H");
    const h = await summary(), facts = await ev(() => [...document.querySelectorAll("#mf-table tbody th")].map((e) => e.innerText));
    feat("finder_filter_class", h.matches === count((r) => r.class === "H") && h.matches > 0 && h.matches < all.matches && facts.every((t) => /· H \d/.test(t)), { h });
    await click("#mf-clear"); await settle(700);
    await click("#mf-certified"); await settle(700);
    const c = await summary();
    feat("finder_filter_certified", c.matches === count((r) => r.certified) && c.matches > 0 && c.matches < all.matches, { c, want: count((r) => r.certified) });
    await click("#mf-clear"); await settle(700);
    await pick("#mf-availability", "OOP");
    const o = await summary();
    feat("finder_filter_availability", o.matches === count((r) => r.availability === "OOP") && o.matches > 0 && o.matches < all.matches && (await summary()).fitting === all.fitting, { o });
    cov("MOT-05", "class, certification and availability each narrow the list as counted", R.features.finder_filter_class && R.features.finder_filter_certified && R.features.finder_filter_availability);
    await click("#mf-clear"); await settle(700);
    await type("#mf-search", "no such motor"); await settle(600);
    const empty = await text("#mf-empty"); await shot("finder_none"); await ev(() => [...document.querySelectorAll("#mf-empty button")].pop().click()); await settle(700);
    feat("finder_empty_state", /Rocket Designer/.test(none || "") && /No motor/.test(empty || "") && (await summary()).matches === all.matches, { none, empty });
    cov("UX-ML4", "no rocket and no match are said, with the way on", R.features.finder_empty_state);
    await click("#mf-csv"); const said = await waitFor(() => { const m = String(window.__rs.shell.lastAction).match(/Motor list saved: (.*\.csv)/); return m && m[1]; }, null, 15000);
    const csv = said && fs.existsSync(said) ? fs.readFileSync(said, "utf8") : "";
    feat("finder_csv", csv.split(/\r?\n/).filter(Boolean).length === all.matches + 1 && csv.includes(rows[0].designation), { said: !!said, lines: csv.split(/\r?\n/).length });
    cov("UX-ML4", "the list is saved as a CSV file", R.features.finder_csv);
    feat("results_stay_current", JSON.stringify((await status()).modules) === before, "finder");
    const first = rows.find((r) => r.delay_s !== null);
    await click(`#mf-table [data-use='${first.key}']`); await settle(1500);
    const conf = JSON.stringify((await api("GET", "/v1/motors/configs")).body.inputs), badge = await ev((k) => { const e = document.querySelector(`#mf-table tr[data-motor='${k}']`); return e && e.innerText; }, first.key);
    const stale = await flightIs();
    await undo(); await settle(500);
    feat("finder_uses_motor", conf.includes(first.key) && /in the rocket/.test(badge || "") && stale === "stale" && JSON.stringify((await status()).modules) === before, { stale, badge });
    cov("MOT-05", "a motor goes from the list into the rocket with its delay, and Undo takes it out", R.features.finder_uses_motor);
  });

  // ---------------------------------------------------------------- MOT-06, UX-F9, UX-FC1: the recommended delay
  await section("delay", "UX-F9", async () => {
    await example(IN.example);
    await useMotor("TX38-150R"); await solve();
    const configs = (await api("GET", "/v1/motors/configs")).body.inputs;
    for (const m of configs.configurations[0].stages[0].mounts) m.ejection_delay = 4;
    await api("POST", "/v1/motors/configs", { inputs: configs }); await refresh(); await solve();
    await openTab("flight", "Summary", 1200);
    const d = (await api("GET", "/v1/flier/delay")).body, sm = (await api("GET", "/v1/flight/state")).body, shown = await ev(() => ({ value: document.getElementById("fl-delay-value").innerText, ideal: document.getElementById("fl-delay-ideal").innerText, sold: document.getElementById("fl-delay-sold").innerText }));
    feat("delay_on_flight", d.delay_s === 7 && num(shown.value) === 7 && near(num(shown.ideal), d.ideal_s, 0.006) && /4, 7, 10/.test(shown.sold) && !!sm, { shown, d: d.delay_s });
    cov("MOT-06", "the Flight page names the delay to order, the ideal one and what the motor comes with", R.features.delay_on_flight);
    await show("#fl-delay-card"); await shot("flight_delay");
    await click("#fl-delay-use"); await settle(1500);
    const now = (await api("GET", "/v1/motors/configs")).body.inputs.configurations[0].stages[0].mounts[0].ejection_delay, off = await ev(() => document.getElementById("fl-delay-use").disabled);
    await undo();
    const back = (await api("GET", "/v1/motors/configs")).body.inputs.configurations[0].stages[0].mounts[0].ejection_delay;
    feat("delay_used", now === 7 && off && back === 4, { now, off, back });
    cov("UX-F9", "one press sets the motor's delay, one Undo takes it back", R.features.delay_used);
    await solve();
    const mc = (await api("GET", "/v1/mc/state")).body.inputs || {};
    await api("POST", "/v1/mc/inputs", { inputs: { ...mc, runs: 30 } });
    const run = await job("/v1/mc/run"); await refresh();
    await openTab("flight", "Summary", 1200); await ev(() => window.__rs.project.refresh());
    const sd = await waitFor(() => { const e = document.getElementById("fl-delay-sd"); return e && e.innerText; }, null, 8000), e = (await api("GET", "/v1/flier/delay")).body;
    feat("delay_monte_carlo", run.state === "done" && e.plus_minus_s > 0 && near(num(sd), e.plus_minus_s, 0.06) && /30 Monte Carlo/.test(await text("#fl-delay-how")), { run: run.state, sd, e: e.plus_minus_s });
    cov("MOT-06", "after a Monte Carlo the delay carries its spread", R.features.delay_monte_carlo);
    await nav("flight-card"); await settle(600); await ev(() => window.__flightcard.reload()); await settle(1200);
    const card = await ev(() => { const r = document.querySelector("#fc-fields tr[data-field='ejection_delay']"); return r && r.innerText; });
    feat("delay_on_card", /Recommended ejection delay/.test(card || "") && /7/.test(card || "") && /ideal/.test(card || ""), { card });
    cov("UX-FC1", "the flight card prints the recommended delay with the ideal one", R.features.delay_on_card, { card });
    await show("#fc-fields tr[data-field='ejection_delay']"); await shot("flight_card_delay");
  });

  // ---------------------------------------------------------------- FLT-23, UX-LB1 to LB3: the logbook
  await section("logbook", "UX-LB1", async () => {
    await example(IN.example); await openTab("logbook", "Flights", 900);
    const bare = await text("#lb-empty"), off = await ev(() => document.getElementById("lb-add-flight").disabled);
    cov("UX-LB1", "an empty logbook says what it is for, and a flight that was not flown cannot be kept", /No flight in the logbook/.test(bare || "") && off);
    await solve();
    const peak = num(await ev(() => (window.__logbook.state.b.flight || {}).apogee_agl_m));
    await openTab("logbook", "Flights", 900);
    await click("#lb-add-flight"); await settle(1200);
    const f0 = (await api("GET", "/v1/flier/logbook")).body.flights;
    feat("log_flight_added", f0.length === 1 && near(f0[0].prediction.summary.apogee_agl_m, peak, 1e-9) && (await ev(() => document.querySelectorAll("#lb-table tbody tr").length)) === 1 && await exists("#lb-predicted"), { n: f0.length, peak });
    cov("UX-LB1", "a flight goes into the logbook with the prediction of the day", R.features.log_flight_added);
    // the altimeter's file through the app's own importer
    const raw = fs.readFileSync(path.join(ROOT, IN.log));
    const up = (await api("POST", "/v1/flight/logs/upload", { name: "flight.csv", base64: raw.toString("base64") })).body;
    const imp = await api("POST", "/v1/flight/logs/import", { upload_id: up.upload_id, names: ["flight.csv"], title: "Altimeter log" }); await refresh(); await settle(900);
    const log = await ev(() => { const o = [...document.getElementById("lb-log").options].find((x) => x.text === "Altimeter log"); return o && o.value; });
    await pick("#lb-log", log);
    await pick("#lb-outcome", "good"); await type("#lb-site", "Club field"); await type("#lb-notes", "Straight off the rail. The left fin needs new glue.");
    const f1 = (await api("GET", "/v1/flier/logbook")).body.flights[0], row = await ev(() => document.querySelector("#lb-table tbody tr").innerText);
    feat("log_flight_edited", imp.status === 200 && f1.log_id === log && f1.site === "Club field" && f1.outcome === "good" && /new glue/.test(f1.notes) && near(f1.measured.apogee_m, IN.measured_m, 1e-9) && /Club field/.test(row) && /−5\.\d %/.test(row), { row, measured: f1.measured });
    cov("FLT-23", "date, site, outcome, notes and the imported log belong to the flight; the difference is shown", R.features.log_flight_edited);
    await page.setInputFiles("#lb-photo-file", path.join(ROOT, IN.photo));
    const px = await waitFor(() => { const i = document.querySelector("#lb-photos img"); return i && i.complete && i.naturalWidth > 0 && [i.naturalWidth, i.naturalHeight]; }, null, 20000);
    const kept = (await api("GET", "/v1/flier/logbook")).body;
    feat("log_photo", !!px && Math.max(...px) === 1400 && near(px[0] / px[1], IN.photo_px[0] / IN.photo_px[1], 0.01) && kept.flights[0].photos.length === 1 && kept.photo_bytes <= kept.limits.photo_bytes, { px, bytes: kept.photo_bytes });
    cov("UX-LB1", "a photo is made smaller and kept with the flight", R.features.log_photo);
    await ev(() => { const s = document.querySelector(".page:not([hidden]) .results, .page:not([hidden]) .sheet-stack"); if (s) s.scrollTop = 0; }); await shot("logbook");
    await openTab("logbook", "Predicted and measured", 1500);
    const o = await ev(() => { const s = window.__logbook.state.last; return s && { ids: s.curves.length, key: document.getElementById("lb-key").innerText, plots: document.querySelectorAll("#lb-plot canvas, #lb-diff canvas").length, d: s.curves[1].key_difference.apogee_agl_m }; });
    const moved = await ev(() => window.__logbook.align(window.__logbook.state.b.flights[0]));
    // both plots end where the shorter curve ends, or show the whole descent (they share the time axis)
    const ends = () => ev(() => ["lb-plot", "lb-diff"].map((id) => document.getElementById(id).handle.state.u.scales.x.max));
    const part = async (name) => { await ev((n) => [...document.querySelectorAll("#lb-overlay-tools button")].find((x) => x.textContent.trim() === n).click(), name); await settle(1200); return ends(); };
    await settle(1200);
    const short = await ends(), whole = await part("Whole flight"), back = await part("Where both are known");
    const axes = Math.max(...short, ...back) < 25 && whole[0] > 100;
    feat("log_overlay", axes && o && o.ids === 2 && o.plots >= 2 && /Predicted/.test(o.key) && /Measured/.test(o.key) && Math.abs(o.d - (IN.measured_m - peak)) < 1 && Math.abs(moved.offset_s - 0.4) < 0.25, { o, moved: moved && moved.offset_s, short, whole, back });
    cov("UX-LB2", "prediction and log lie over each other with their difference, and the log's clock is lined up", R.features.log_overlay);
    await settle(900); await shot("logbook_overlay");
    // the drag that fits
    await openTab("logbook", "Drag correction", 900);
    await click("#lb-find-drag"); await waitFor(() => document.querySelector("#lb-corrections tr[data-correction]"), null, 120000); await settle(700);
    const k = Number(await ev(() => document.querySelector("#lb-corrections [data-factor]").dataset.factor));
    feat("calibration_found", Math.abs(k / IN.drag_factor - 1) <= 0.01 && /×/.test(await text("#lb-corrections")), { k, want: IN.drag_factor });
    cov("UX-LB3", "the drag of the flown rocket is found from its log", R.features.calibration_found, { k });
    feat("results_stay_current", await flightIs() === "solved", "logbook");
    await click("#lb-corrections [data-apply]"); await settle(1500); await shot("logbook_drag");
    const on = { status: await flightIs(), said: await text("#lb-applied") };
    await solve();
    const flown = (await api("GET", "/v1/flier/logbook")).body.flight.apogee_agl_m;
    await openTab("flight", "Summary", 1200); const words = await text("#fl-drag-note");
    feat("calibration_applied", on.status === "stale" && /In use now/.test(on.said || "") && near(flown, IN.measured_m, 0.002) && /drag correction × 1\.1/.test(words || ""), { words, on, flown, want: IN.measured_m });
    cov("FLT-23", "applied by the user, the correction brings the flight to the measured apogee and is named in the result", R.features.calibration_applied);
    await openTab("logbook", "Drag correction", 900); await click("#lb-clear-drag"); await settle(1200); await solve();
    const clear = (await api("GET", "/v1/flier/logbook")).body;
    feat("calibration_cleared", clear.applied === null && near(clear.flight.apogee_agl_m, peak, 1e-9) && !await exists("#lb-applied"), { apogee: clear.flight.apogee_agl_m, peak });
    cov("UX-LB3", "taken off again, the flight is the old one", R.features.calibration_cleared);
    await openTab("logbook", "Flights", 900);
    await click("#lb-remove"); await waitFor(() => document.querySelector("dialog[open], .modal"), null, 5000); await settle(300);
    await ev(() => [...document.querySelectorAll("dialog[open] button, .modal button")].find((b) => b.textContent.trim() === "Remove").click()); await settle(1200);
    const gone = (await api("GET", "/v1/flier/logbook")).body.flights.length; await undo(); await settle(500);
    const again = (await api("GET", "/v1/flier/logbook")).body.flights;
    feat("log_removed_undo", gone === 0 && again.length === 1 && again[0].photos.length === 1 && (await ev(() => document.querySelectorAll("#lb-table tbody tr").length)) === 1, { gone, again: again.length });
    cov("UX-LB1", "a flight is removed after a question, and Undo brings it back with its photo", R.features.log_removed_undo);
  });

  // ---------------------------------------------------------------- FLT-24, UX-GN1: go/no-go
  await section("gonogo", "UX-GN1", async () => {
    await example(IN.example); await solve();
    const env = (await api("GET", "/v1/project/module/environment")).body.inputs;
    await api("POST", "/v1/flight/environment", { inputs: { ...env, site: { ...(env.site || {}), name: "Club field", ceiling_agl_m: IN.ceiling_m, field_boundary_m: IN.field_m } } });
    await api("POST", "/v1/safety/limits", { patch: { stability: { max_cal: IN.stability_max_cal } } }); await refresh(); await solve();
    await nav("go-no-go"); await settle(900);
    cov("UX-GN1", "before the first check the page says what it needs", /Choose the weather/.test(await text("#gn-empty") || ""));
    const verdict = () => ev(() => { const e = document.getElementById("gn-verdict"); return { verdict: e.dataset.verdict, reasons: e.dataset.reasons.split(" ").filter(Boolean), current: e.dataset.current, text: e.innerText }; });
    const check = async () => { await ev(() => window.__gonogo.check().then((h) => h.done)); await waitFor(() => { const e = document.getElementById("gn-verdict"); return e && e.dataset.current === "1"; }, null, 30000); await settle(500); return verdict(); };
    await pick("#gn-profile", IN.weather.calm);
    const calm = await check(); await shot("gonogo_go");
    feat("gonogo_go", calm.verdict === "go" && !calm.reasons.length && /range safety officer/.test(calm.text), calm);
    cov("FLT-24", "calm, fresh weather and a rocket that lands in its field: go, and still guidance", R.features.gonogo_go);
    const map = await ev(() => { const c = document.querySelector("#gn-map canvas"); if (!c) return null; const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++; const m = window.__gonogo.state.g.result.map; return { painted: n, ellipses: m.ellipses.length, field: (m.field || []).length, label: document.getElementById("gn-map").getAttribute("aria-label") || document.querySelector("#gn-map [aria-label]")?.getAttribute("aria-label") }; });
    feat("gonogo_map", map && map.painted > 2000 && map.ellipses >= 3 && map.field === IN.field_m.length && /field boundary/.test(map.label || ""), map);
    cov("UX-GN1", "the landing point, its ellipses and the field stand on one map", R.features.gonogo_map);
    await show("#gn-map"); await shot("gonogo_map");
    await pick("#gn-profile", IN.weather.windy);
    const old = await verdict();
    const windy = await check(); await shot("gonogo_no_go");
    feat("gonogo_no_go", old.current === "0" && windy.verdict === "no_go" && windy.reasons.includes("surface_wind"), { old: old.current, windy });
    cov("FLT-24", "another weather makes the old answer not current; too much wind is a no-go with its reason", R.features.gonogo_no_go);
    await pick("#gn-profile", IN.weather.old);
    const stale = await check();
    feat("gonogo_caution", stale.verdict === "caution" && stale.reasons.join() === "weather_age", stale);
    cov("FLT-24", "a forecast from yesterday is a caution", R.features.gonogo_caution);
    await pick("#gn-profile", IN.weather.calm);
    await click("#gn-observed"); await settle(900); await type("#gn-obs-speed", "12"); await type("#gn-obs-from", "200");
    const seen = await check();
    feat("gonogo_observed_wind", seen.verdict === "no_go" && seen.reasons.includes("surface_wind") && num(await ev(() => document.querySelector("#gn-table tr[data-row='surface_wind'] td.right").innerText)) === 12, seen);
    cov("UX-GN1", "the wind measured at the pad takes the place of the forecast's", R.features.gonogo_observed_wind);
    await type("#gn-surface_no_go_m_s", "14"); await type("#gn-surface_caution_m_s", "13");
    const own = await verdict(), src = await ev(() => document.querySelector("#gn-table tr[data-row='surface_wind']").innerText);
    await click("#gn-limits-reset"); await settle(900);
    const def = await verdict();
    feat("gonogo_limits", own.current === "1" && !own.reasons.includes("surface_wind") && /your limit/.test(src) && def.reasons.includes("surface_wind"), { own, def });
    cov("UX-GN1", "another limit is judged at once, without a flight, and called the user's own", R.features.gonogo_limits);
    await click("#gn-observed"); await settle(900); await check();
    feat("results_stay_current", await flightIs() === "solved", "go/no-go");
    cov("FLT-24", "the check leaves the project's own results as they are", R.features.results_stay_current);
  });

  // ---------------------------------------------------------------- units
  await section("units", "UX-ML4", async () => {
// a project with something on every new tab, which the switches, the contrast and the keyboard walk below look at too
    if (!(await api("GET", "/v1/flier/logbook")).body.flights.length) {
      if (ONLY) await example(IN.example);
      await solve();
      const f = (await api("POST", "/v1/flier/logbook/add", { site: "Club field", notes: "Calm" })).body;
      await api("POST", "/v1/flier/logbook/edit", { id: f.id, apogee_m: IN.measured_m }); await job("/v1/flier/logbook/calibrate", { id: f.id }); await refresh(); await settle(500);
    }
    await job("/v1/flier/finder/run", {});
    await openTab("motor-library", "Finder", 1200);
    const m = num((await col("apogee_agl_m"))[0]);
    await nav("go-no-go"); await settle(900); if (!await exists("#gn-table")) { await ev(() => window.__gonogo.check().then((h) => h.done)); await settle(900); }
    const v = num(await ev(() => document.querySelector("#gn-table tr[data-row='surface_wind'] td.right:nth-of-type(3), #gn-table tr[data-row='surface_wind'] td.right:last-of-type").innerText));
    await ev(() => window.__rs.prefs.set({ unit_system: "Imperial" })); await settle(900);
    await openTab("motor-library", "Finder", 1200);
    const ft = await col("apogee_agl_m");
    await openTab("logbook", "Flights", 900); const lb = await text("#lb-table");
    await nav("go-no-go"); await settle(900); const gn = await text("#gn-table");
    await shot("gonogo_us_units");
    await ev(() => window.__rs.prefs.set({ unit_system: "SI" })); await settle(900);
    feat("units", /ft/.test(ft[0]) && near(num(ft[0]) * 0.3048, m, 0.006) && /ft/.test(lb) && /ft\/s|mph/.test(gn) && /ft\b/.test(gn) && v > 0, { ft: ft[0], m, gn: (gn || "").slice(0, 120) });
    cov("UX-ML4", "the lists follow the chosen units", R.features.units);
  });

  // ---------------------------------------------------------------- page switches
  await section("switches", "UX-ML4", async () => {
    for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
      await nav("home"); await settle(500);
      const first = await nav(pid); await settle(700);
      if (tabs[0] === null) {
        const r = R.page_switch[KEY(pid, null)] = { first_ms: first, later_ms: [] };
        for (let k = 0; k < 6; k++) { await nav("home"); await sleep(200); r.later_ms.push(await nav(pid)); await sleep(200); }
        continue;
      }
      const all = await ev((pid) => [...window.__rs.shell.pages.get(pid).frame.tabsEl.children].map((b) => b.textContent), pid);
      for (const [i, t] of tabs.entries()) {
        await sleep(150);
        const ms = await tab(pid, t);
        R.page_switch[KEY(pid, t)] = { first_ms: i === 0 ? Math.max(first || 0, ms) : ms, later_ms: [] };
        await sleep(300); await stray(KEY(pid, t));
      }
      for (let k = 0; k < 6; k++) for (const t of tabs) { await tab(pid, all.find((x) => x !== t)); await sleep(120); R.page_switch[KEY(pid, t)].later_ms.push(await tab(pid, t)); await sleep(120); }
    }
    cov("UX-ML4", "no table is wider than its box", !wides.length, wides);
    cov("UX-LB1", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  });

  // ---------------------------------------------------------------- contrast in four themes, keyboard walk
  await section("contrast", "UX-ML4", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t23aSample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setTheme(th);
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
        await nav(pid); await settle(600);
        for (const t of tabs) {
          await tab(pid, t); await settle(QUICK ? 300 : 700);
          const c = await ev(() => window.__t23aSample());
          agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(KEY(pid, t));
          if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${KEY(pid, t)}: ${c.worst_text_where}`; }
          if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${KEY(pid, t)}: ${c.worst_line_where}`; }
          for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: KEY(pid, t), ...f });
        }
      }
      R.contrast[th] = agg;
      log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)}`);
    }
    await setTheme("dark");
  });

  await section("keyboard", "UX-ML4", async () => {
    for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
      await nav(pid); await settle(600);
      for (const t of tabs) {
        await tab(pid, t); await settle(600);
        await ev(() => { for (const d of document.querySelectorAll(".page:not([hidden]) details")) d.open = true; });     // what a fold holds is walked too
        // reached = the element, or one with the same stable key (tag, id, aria-label, text): a tab that redraws makes new elements
        await ev(() => { window.__t23aseen = new Set(); window.__t23akeys = new Set();
          window.__t23akey = (e) => `${e.tagName}|${e.id || ""}|${e.getAttribute("aria-label") || ""}|${(e.textContent || "").trim().slice(0, 40)}`;
          (document.querySelector("[role=tablist] [role=tab][aria-selected=true]") || document.body).focus(); });
        const N = 500;
        for (let i = 0; i < N; i++) {
          await page.keyboard.press("Tab");
          if (i % 25 === 24) await sleep(10);
          await ev(() => { const a = document.activeElement; if (a) { window.__t23aseen.add(a); window.__t23akeys.add(window.__t23akey(a)); } });
        }
        // Tab stops once in a group of radio buttons; its other choices are reached with the arrow keys (WAI-ARIA radio group). Each one Tab
        // did not reach is pressed to from its neighbour with a real key, must hold the focus after the page has redrawn, and is put back
        const arrows = {};
        const radios = await ev(() => [...document.querySelectorAll(".page:not([hidden]) input[type=radio]:not([disabled])")]
          .filter((e) => e.getBoundingClientRect().width > 0).map((e) => ({ id: e.id, name: e.name, checked: e.checked, seen: window.__t23akeys.has(window.__t23akey(e)) })));
        for (const r of radios.filter((x) => !x.seen)) {
          const group = radios.filter((x) => x.name === r.name), from = group.find((x) => x.checked && x.seen);
          if (!from) continue;
          await ev((id) => document.getElementById(id).focus(), from.id);
          const steps = (group.indexOf(r) - group.indexOf(from) + group.length) % group.length;
          for (let i = 0; i < steps; i++) { await page.keyboard.press("ArrowDown"); await settle(1500); }
          arrows[r.id] = await ev((id) => document.activeElement?.id === id && document.getElementById(id).checked, r.id);
          for (let i = 0; i < steps; i++) { await page.keyboard.press("ArrowUp"); await settle(1500); }
          arrows[r.id] = arrows[r.id] && await ev((id) => document.activeElement?.id === id && document.getElementById(id).checked, from.id);
          if (arrows[r.id]) await ev((id) => window.__t23akeys.add(window.__t23akey(document.getElementById(id))), r.id);
        }
        const counts = await ev(() => {
          const page = document.querySelector(".page:not([hidden])") || document.body;
          const sheet = page.querySelector(".sheet:not([hidden])");
          const region = [page.querySelector(".inputs-stack"), sheet].filter(Boolean);
          const sel = "a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";
          const vis = (e) => { const b = e.getBoundingClientRect(); const cs = getComputedStyle(e); return b.width > 0 && b.height > 0 && cs.visibility !== "hidden" && !e.closest("[hidden]"); };
          const all = region.flatMap((r) => [...r.querySelectorAll(sel)]).filter(vis).filter((e) => e.tabIndex >= 0 && !(e.tagName === "INPUT" && e.type === "file" && e.hidden));
          const missed = all.filter((e) => !window.__t23aseen.has(e) && !window.__t23akeys.has(window.__t23akey(e)));
          return { focusable: all.length, reached: all.length - missed.length, missed: missed.slice(0, 5).map((e) => `${e.tagName.toLowerCase()}#${e.id}.${String(e.getAttribute("class") || "").split(" ")[0]} ${e.getAttribute("aria-label") || ""}`) };
        });
        R.keyboard.tabs[KEY(pid, t)] = { ...counts, by_arrow_keys: arrows };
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
  for (const id of T23A_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T23a.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T23a: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T23a: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: String(e.message || e).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
