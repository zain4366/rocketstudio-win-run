#!/usr/bin/env node
// e2e_T30a.cjs - T30a page run: the Flight Computer Bench (UX-HB1 to UX-HB4; FLT-25): what is missing before a flight, the connection and its safety word, the format with its columns, check value and example lines,
// the load of the line, rules, a test in the loop-back with the timeline, the log and the pace, Cancel, the verdicts, a kept test, files, Undo; first and later visits, also during a test; three window sizes,
// contrast in four themes (T18's sampler), the keyboard walk, 0 console errors, 0 external requests. Built like T30's (tools/t30/e2e_T30.cjs).
// Playwright over CDP into the installed app's WebView2 window (source "webview2"), or a Chromium against the development sidecar (source "chrome-cloud", "chrome-github-windows").
// Writes <out>/ui.json (what verify_T30a P1-P5 read) and screenshots in <out>/ui. The projects with a solved flight and with a kept test come from tools/run_T30a.py e2edata (<out>/logs/e2e_inputs.json).
// The lists of serial ports are made up here (the route is answered by this script), so that a machine with and one without a port show the same; the tests that run are real ones in the loop-back.
//
// Usage
//   node e2e_T30a.cjs --cdp 9333 --out results/T30a --source webview2
//   node e2e_T30a.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--inputs FILE] [--only section,section]
// Sections: switch empty connect format rules run verdicts cancel kept windows contrast keyboard. Exit 0 when the run finished (verify_T30a judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T30a");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const ROOT = path.resolve(__dirname, "..", "..");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// verify_T30a NEW_TABS and WINDOWS: [key, page, tab]
const NEW_TABS = [["bench/Test", "bench", "Test"], ["bench/Format", "bench", "Format"]];
const WINDOWS = ["1280x720", "1536x864", "1920x1080"];
const T30A_IDS = ["UX-HB1", "UX-HB2", "UX-HB3", "UX-HB4", "FLT-25"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T30a P3 says "as T18")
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
  const browser = await chromium.launch({ executablePath: args.chrome || undefined, headless: true, ignoreDefaultArgs: ["--hide-scrollbars"], args: ["--no-sandbox", "--disable-background-networking", "--no-first-run", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu", "--use-webgpu-adapter=swiftshader", "--enable-features=Vulkan"] });
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  await page.goto(args.url);
  return { page, close: () => browser.close() };
}

async function run(page, IN) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, code_hash: IN.code_hash, date: new Date().toISOString(), ids: {}, features: {}, page_switch: {}, contrast: {}, keyboard: { tabs: {} }, screenshots: [], notes: [],
    inputs: { code_hash: IN.code_hash } };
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
  const shot = async (name) => { const f = `T30a_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); };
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
  const into = async (sel) => { await ev((s) => { const e = document.querySelector(s); if (e) e.scrollIntoView({ block: "center" }); }, sel); await settle(250); };
  const cdp = await page.context().newCDPSession(page);
  const windowSize = async (w, h) => { if (!args.cdp) await page.setViewportSize({ width: w || W, height: h || H }); else if (w) await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 0, mobile: false }); else await cdp.send("Emulation.clearDeviceMetricsOverride"); await settle(500); };


  // ---------------------------------------------------------------- what the sections use
  const name = (key) => key.toLowerCase().replace(/[^a-z]+/g, "_");
  const st = async () => (await api("GET", "/v1/bench/state")).body;
  const open = async (t, filename) => { const r = await api("POST", "/v1/project/open", { text: t, filename, discard: true }); if (r.status !== 200) throw new Error(`open: ${JSON.stringify(r.body).slice(0, 200)}`); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await settle(900); };
  /** The projects of run_T30a.py e2edata: "flown" (a solved flight) and "kept" (the same with a test kept in it). Not opened again when it is the one that is open. */
  let opened = null;
  const have = async (which, { fresh = false } = {}) => { if (!fresh && opened === which) return; await open(IN[which], `${which}.rocketstudio`); opened = which; };
  const touched = () => { opened = null; };
  /** The kept test on the Test tab: a page full of results. */
  const results = async () => { await have("kept"); await openTab("bench", "Test", 400); await click('#hb-kept [data-act="show"]'); await settle(500); };
  const bench = async (t = "Test", ms = 600) => openTab("bench", t, ms);
  const set = async (inputs) => { const r = await api("POST", "/v1/bench/inputs", { inputs }); if (r.status !== 200) throw new Error(`settings: ${JSON.stringify(r.body).slice(0, 200)}`); await ev(() => window.__bench.reload()); await refresh(); await settle(400); touched(); return r.body; };
  const rule = (id, event, words, more = {}) => ({ id, event, way: "text", text: words, ...more });
  const QUICK = { pad_s: 1, stop_after_s: 1, rules: [rule("a", "apogee", "EVENT APOGEE")] };
  const running = () => ev(() => window.__bench.state.running);
  const ended = async (ms = 60000) => { const ok = await waitFor(() => !window.__bench.state.running, null, ms, 150); await ev(() => window.__bench.ended()); await settle(700); return ok; };
  const sent = (n) => waitFor((n) => { const v = window.__bench.state.live; return v && v.sent >= n; }, n, 45000, 60);
  const value = (sel) => ev((s) => { const e = document.querySelector(s); return e ? e.value : null; }, sel);
  const said = (sel) => ev((s) => { const e = document.querySelector(s), f = e && e.closest(".field"), m = f && f.querySelector(".field-msg"); return { bad: !!e && e.getAttribute("aria-invalid") === "true", text: m ? m.textContent : "" }; }, sel);
  const banners = (sel) => ev((s) => [...document.querySelectorAll(`${s} .banner`)].map((b) => b.innerText.replace(/\s+/g, " ").trim()), sel);
  const options = (sel) => ev((s) => [...document.querySelector(s).options].map((o) => [o.value, o.textContent]), sel);
  const visible = (sel) => ev((s) => { const e = document.querySelector(s); return !!e && !!e.offsetParent; }, sel);
  const off = (sel) => ev((s) => { const e = document.querySelector(s); return !e || e.disabled; }, sel);
  const undo = async () => { const ok = await ev(() => { const b = [...document.querySelectorAll("button")].find((x) => /^Undo/.test(x.getAttribute("aria-label") || x.title || "") && !x.disabled && x.offsetParent); if (b) b.click(); return !!b; }); if (!ok) throw new Error("the Undo button of the title bar is not there"); await settle(1000); };
  const saved = async (sel) => { const wait = page.waitForResponse((r) => r.url().includes("/v1/export/save"), { timeout: 20000 }); await click(sel); const r = await wait, b = await r.json(); await settle(500); const f = b.path && fs.existsSync(b.path) ? fs.readFileSync(b.path, "utf8").replace(/^\uFEFF/, "") : ""; const told = (await toasts()).join(" "); await clearToasts(); return { status: r.status(), file: path.basename(b.path || ""), text: f, lines: f.trim().split(/\r?\n/), told }; };
  /** The table of events: [{rule, verdict, off, landed, text}]. */
  const events = () => ev(() => [...document.querySelectorAll("#hb-events tbody tr")].map((r) => ({ rule: r.dataset.rule, verdict: r.dataset.verdict, off: r.dataset.off === "" ? null : Number(r.dataset.off), landed: r.dataset.landed === "" ? null : Number(r.dataset.landed), text: r.innerText.replace(/\s+/g, " ").trim() })));
  const drawn = () => ev(() => { const e = document.querySelector("#hb-timeline"); return { landed: e.dataset.landed, planned: e.dataset.planned, now: e.dataset.now, canvas: [...e.querySelectorAll("canvas")].filter((c) => c.width > 200).length }; });
  let portList = null;                                                         // the answer of /v1/bench/ports while it is set
  await page.route("**/v1/bench/ports", (r) => (portList ? r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(portList) }) : r.continue()));

  await ready();
  await setPrefs({ theme: "dark", accent: "blue", unit_system: "SI", unit_overrides: {} });

  // ---------------------------------------------------------------- first and later visits (before anything else has shown the page)
  await section("switch", "UX-HB1", async () => {
    await nav("nozzle"); await have("kept"); await sleep(2500);                                                                      // the pages load ahead when the window is idle
    const visit = async (pid, t) => { if (t === "Test") return nav(pid); await nav(pid); await settle(250); return tab(pid, t); };
    const away = async (pid, t) => { if (t === "Test") { await tab(pid, t); await settle(150); await nav("nozzle"); } else { await nav(pid); await tab(pid, "Test"); } await settle(300); };
    for (const [key, pid, t] of NEW_TABS) { R.page_switch[key] = { first_ms: await visit(pid, t), later_ms: [] }; await settle(1200); }
    for (let i = 0; i < 6; i++) for (const [key, pid, t] of NEW_TABS) { await away(pid, t); R.page_switch[key].later_ms.push(await visit(pid, t)); await settle(300); }
    log(`page switch: ${Object.entries(R.page_switch).map(([k, v]) => `${k} ${v.first_ms.toFixed(0)} then ${Math.max(...v.later_ms).toFixed(0)} ms`).join(", ")}`);
    cov("UX-HB1", "both tabs open under 150 ms, the first time and later", Object.values(R.page_switch).every((v) => v.first_ms < 150 && v.later_ms.every((x) => x < 150)), R.page_switch);
  });

  // ---------------------------------------------------------------- before a test can start
  await section("empty", "UX-HB1", async () => {
    await api("POST", "/v1/project/new", { name: "Empty", discard: true }); touched(); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await bench("Test", 900);
    const none = (await text("#hb-empty")).replace(/\s+/g, " "); await shot("no_flight");
    both("UX-HB1", "no_flight_said", "without a flight the page says what is missing and leads to the Flight page", /There is no flight yet/.test(none) && /Flight page/.test(none) && await off("#hb-run") && (await click("#hb-empty button"), await settle(600), await ev(() => location.hash === "#/flight")), none);
    await bench("Format"); cov("UX-HB2", "the format can be set before anything has flown", (await text("#hb-lines")).split("\n").length === 3 && await exists("#hb-doc"));
    await open(fs.readFileSync(path.join(ROOT, "examples", "l1-generic-h.rocketstudio"), "utf8"), "l1.rocketstudio"); touched();
    const m = (await api("GET", "/v1/project/module/flight")).body;
    await api("POST", "/v1/project/inputs", { module: "flight", inputs: { ...(m.inputs || {}), engine: "3dof" } });
    const j = (await api("POST", "/v1/project/solve", { module: "flight" })).body.job_id; for (let i = 0; i < 300 && !["done", "failed"].includes((await api("GET", `/v1/jobs/${j}`)).body.state); i++) await sleep(200);
    await refresh(); await bench("Test", 900); const three = (await text("#hb-empty")).replace(/\s+/g, " ");
    both("UX-HB1", "needs_6dof_said", "a 3-DOF flight is not enough, and the page says why", /six degrees of freedom/.test(three) && /6-DOF/.test(three) && await off("#hb-run"), three);
    // Simple mode has no such page
    const link = () => ev(() => [...document.querySelectorAll("nav a, nav button, .rail a, .rail button")].filter((e) => e.offsetParent && /Flight Computer Bench/.test(`${e.textContent} ${e.title} ${e.getAttribute("aria-label") || ""}`)).length);
    const full = await link(); await nav("home"); await api("POST", "/v1/project/settings", { mode: "simple" }); await refresh(); await settle(900); const simple = await link(); await shot("simple_mode"); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await settle(600);
    both("UX-HB1", "hidden_in_simple_mode", "Simple mode does not show the page, Full mode does", full >= 1 && simple === 0 && await link() >= 1, { full, simple });
  });

  // ---------------------------------------------------------------- UX-HB1: the connection
  await section("connect", "UX-HB1", async () => {
    await have("flown", { fresh: true }); portList = { ports: [], last: null, error: null }; await bench("Test", 700);
    const who = await options("#hb-player"); const notes = []; for (const [v] of who) { await change("#hb-player", v); await settle(350); notes.push(await text("#hb-player-note")); } await shot("loop_back");
    both("UX-HB1 FLT-25", "loopback_players", "three computers of software can answer, each said in words", who.map(([v]) => v).join() === "practice,perfect,wire" && new Set(notes).size === 3 && notes.every((n) => n.length > 30) && (await st()).inputs.player === "wire", notes);
    await change("#hb-player", "practice"); await settle(300); await seg("hb-connection", "Serial or USB port"); await settle(700); const nothing = await text("#hb-no-port"); await shot("no_port");
    both("UX-HB1", "no_port_said", "a computer without a port is told so", /No serial port found/.test(nothing) && await exists("#hb-port-name"), nothing);
    portList = { ports: [{ name: "COM3", description: "Arduino Uno", maker: "Arduino", usb: "2341:0043" }, { name: "COM12", description: "USB Serial Device", maker: "Microsoft", usb: "16C0:0483" }], last: "COM12", error: null };
    await ev(() => { window.__bench.state.port = ""; }); await click("#hb-ports-again"); await settle(600); const list = await options("#hb-port");
    both("UX-HB1", "port_list", "the ports are listed with their names, the last one first chosen", list[0][1] === "COM3: Arduino Uno" && list[1][0] === "COM12" && await value("#hb-port") === "COM12" && !(await exists("#hb-no-port")), list);
    cov("UX-HB1", "the page says how many ports it found", /2 ports found/.test((await toasts()).join(" "))); await clearToasts();
    const bare = await off("#hb-run"), why = await text("#hb-start-note"); await shot("port"); await click("#hb-word"); await settle(400); const with_ = await off("#hb-run");
    const r = await api("POST", "/v1/bench/run", { port: "COM12" }); await change("#hb-port", "COM3"); await settle(400); const other = await off("#hb-run");
    both("UX-HB1 FLT-25", "word_needed", "a test with a real port waits for the word that nothing can fire, for this port and this test", bare && why.length > 10 && !with_ && other && r.status === 422 && /NOT_CONFIRMED/.test(JSON.stringify(r.body)) && /no igniter, no e-match, no charge/.test(await text(".hb-word")), { bare, why, with_, other, r: r.body });
    await change("#hb-baud", "230400"); await settle(400); await ev(() => { document.querySelector(".hb-more").open = true; }); await settle(200);
    await change("#hb-parity", "even"); await settle(350); await change("#hb-stop-bits", "2"); await settle(350); await change("#hb-reset", false); await settle(350); await change("#hb-own-usb", true); await settle(350); await change("#hb-settle", "3.5"); await settle(450); const s = (await st()).inputs; await into("#hb-settle"); await shot("port_settings");
    both("UX-HB1", "port_settings", "baud rate, parity, stop bits, restart, own USB port and the pause are set", s.serial.baud === 230400 && s.serial.parity === "even" && s.serial.stop_bits === 2 && s.serial.reset === false && s.serial.own_usb === true && s.settle_s === 3.5, { ...s.serial, settle: s.settle_s });
    await change("#hb-port", ""); await settle(400); await change("#hb-port-name", "socket://10.0.0.1:5"); await settle(300); await click("#hb-word"); await settle(300); await click("#hb-run"); await settle(700); const bad = (await toasts()).join(" "); await clearToasts();
    cov("UX-HB1 FLT-25", "an address in the place of a port is refused in words", /not the name of a serial port/.test(bad) && !await running(), bad);
    await seg("hb-connection", "Loop-back"); await settle(500);
    both("UX-HB1", "connection_choice", "the page goes from the port back to the loop-back", (await st()).inputs.connection === "loop" && !(await exists("#hb-word")) && await exists("#hb-player"));
    await change("#hb-pad", "12"); await settle(450); const pad = (await st()).inputs.pad_s; await change("#hb-pad", "-1"); await settle(450); const no = await said("#hb-pad"); await shot("wrong_entry");
    both("UX-HB1", "pad_time", "the time on the pad is set", pad === 12 && /about \d+ seconds/.test(await text("#hb-start-note")), { pad, note: await text("#hb-start-note") });
    feat("wrong_entry_said", no.bad && no.text.length > 5 && (await st()).inputs.pad_s === 12, no); await change("#hb-pad", "1"); await settle(400);
    await change("#hb-wait-for", "READY"); await settle(500); await change("#hb-wait-s", "7"); await settle(400); await change("#hb-send-first", "SIM ON"); await settle(400); const w = (await st()).inputs;
    both("UX-HB1", "wait_and_send_first", "a text to wait for and a line to send first are set", w.wait_for === "READY" && w.wait_s === 7 && w.send_first === "SIM ON", w); await change("#hb-wait-for", ""); await settle(300); await change("#hb-send-first", ""); await settle(300);
    const one = (await st()).end_s; await change("#hb-stop", "landing"); await settle(500); const two = await st(); const gone = !(await exists("#hb-stop-after")); await change("#hb-stop", "after_last"); await settle(400); await change("#hb-stop-after", "2"); await settle(400);
    both("UX-HB1", "stop_choice", "the stream stops after the last event or at the landing", two.inputs.stop === "landing" && two.end_s > one && gone && (await st()).inputs.stop_after_s === 2, { one, two: two.end_s });
    await click("#hb-sensors-open"); await settle(700); const dlg = await text(".modal"); await shot("sensors"); await modalClose();
    both("UX-HB1", "sensors_open", "the sensors of the stream open from the page", /barometer/i.test(dlg) && /gyroscope/i.test(dlg) && /100 times/.test(await text("#hb-sensors")), dlg.slice(0, 200));
    portList = null;
  });

  // ---------------------------------------------------------------- UX-HB2: the format
  await section("format", "UX-HB2", async () => {
    await have("flown", { fresh: true }); await bench("Format", 900); touched();
    const cols = async () => (await st()).inputs.text.columns.map((c) => c.key), first = await cols(), shown = await ev(() => [...document.querySelectorAll("#hb-columns li.hb-col")].map((e) => e.dataset.column)); await shot("format");
    both("UX-HB2 FLT-25", "columns_table", "every column stands in the order of the line", first.length === 12 && first.join() === shown.join(), shown);
    await change("#hb-col-0-unit", "us"); await settle(450); await change("#hb-col-7-digits", "3"); await settle(450); const c = (await st()).inputs.text.columns; const l2 = (await text("#hb-lines")).split("\n")[1].split(",");
    both("UX-HB2", "column_unit_and_digits", "unit and digits of a column change the lines", c[0].unit === "us" && c[7].digits === 3 && l2[1] === "10000" && /\.\d{3}$/.test(l2[8]), { c0: c[0], c7: c[7], l2 });
    await change("#hb-col-7-digits", "12"); await settle(400); const no = await text("#hb-col-msg"); cov("UX-HB2", "twelve digits are refused beside the column", /digits|at most|9/.test(no) && (await st()).inputs.text.columns[7].digits === 3, no); await change("#hb-col-7-digits", "1"); await settle(400);
    await click('li.hb-col:nth-of-type(1) [data-act="down"]'); await settle(450); const moved = await cols(); await click('li.hb-col[data-column="gyro_x"] [data-act="remove"]'); await settle(450); const fewer = await cols();
    await page.click("#hb-col-add"); await page.keyboard.type("Pressure altitude", { delay: 5 }); await settle(300); await page.keyboard.press("Enter"); await settle(600); const more = await cols();
    both("UX-HB2", "column_add_move_remove", "a column moves, goes and comes", moved[1] === "clock" && moved[0] === "accel_x" && fewer.length === 11 && !fewer.includes("gyro_x") && more.length === 12 && more[11] === "pressure_altitude", { moved, more });
    await change("#hb-separator", "semicolon"); await settle(350); await change("#hb-check", "crc16"); await settle(350); await change("#hb-prefix", "$HIL"); await settle(350); await change("#hb-end", "crlf"); await settle(350); await change("#hb-header", true); await settle(450); const lines = (await text("#hb-lines")).split("\n");
    both("UX-HB2", "separator_and_check", "separator, first word and check value are in the lines", lines.slice(1).every((x) => /^\$HIL;[^,]*\*[0-9A-F]{4}$/.test(x)), lines);
    both("UX-HB2", "preview_lines", "example lines with the names of the columns above", lines.length === 4 && lines[0].startsWith("#accel_x_m_s2;clock_us") && lines[1].split(";").length === 13, lines); await into("#hb-lines"); await shot("format_changed");
    const doc = await text("#hb-doc"), words = await text(".hb-words"); both("UX-HB2", "format_document", "the format is written out beside the lines, as it is set", await count("#hb-doc tbody tr") === 12 && /semicolon/.test(words) && /CRC-16\/CCITT-FALSE/.test(words) && /CR LF/.test(words) && /Pressure altitude/.test(doc), words);
    const code = await text("#hb-example"); const f = await saved("#hb-code-save"); both("UX-HB2", "example_receiver", "a receiver for this format is shown and saved", /benchRead/.test(code) && /pressure_altitude_m/.test(code) && /0x1021/.test(code) && f.status === 200 && /\.ino$/.test(f.file) && /benchRead/.test(f.text), { file: f.file, n: code.length });
    const load = await ev(() => { const e = document.querySelector("#hb-load"); return { state: e.dataset.state, percent: Number(e.dataset.percent), text: e.innerText }; }); await into("#hb-load");
    both("UX-HB2 FLT-25", "line_load", "how full the line gets is shown", load.percent > 20 && load.percent < 100 && /%/.test(load.text), load);
    await set({ ...(await st()).inputs, serial: { baud: 9600 } }); const over = await ev(() => { const e = document.querySelector("#hb-load"); return { state: e.dataset.state, percent: Number(e.dataset.percent), text: e.innerText }; }); await into("#hb-load"); await shot("line_full"); await tab("bench", "Test"); await settle(500);
    both("UX-HB2 FLT-25", "overfull_said", "a stream that the line cannot carry does not start, and the page says why", over.percent > 100 && over.state !== load.state && await off("#hb-run") && /baud|carry|line/i.test(await text("#hb-start-note")), { over, note: await text("#hb-start-note") });
    await set({ ...(await st()).inputs, serial: { baud: 115200 } }); await bench("Format"); await seg("hb-format-kind", "MAVLink"); await settle(700); const mav = await text("#hb-lines"); await shot("mavlink");
    both("UX-HB2 FLT-25", "format_choice", "MAVLink instead of text lines", (await st()).inputs.format === "mavlink" && /^HEARTBEAT: FD /.test(mav) && /HIL_SENSOR/.test(mav) && /HIL_ACTUATOR_CONTROLS/.test(await text("#hb-doc")) && !await visible("#hb-separator"), mav.slice(0, 120));
    await change("#hb-system", "42"); await settle(400); cov("UX-HB2", "the sender's numbers are set", (await st()).inputs.mavlink.system === 42);
    await seg("hb-format-kind", "Text lines"); await settle(500); await click("#hb-cols-first"); await settle(600); cov("UX-HB2", "the app's own format comes back with one press", (await cols()).join() === first.join() && (await st()).inputs.text.separator === "comma");
  });

  // ---------------------------------------------------------------- UX-HB1: the rules
  await section("rules", "UX-HB1", async () => {
    await have("flown", { fresh: true }); await bench("Test", 700); touched();
    const s0 = await st(), n0 = await count(".hb-rule"); await into("#hb-back-card"); await shot("rules");
    both("UX-HB1 FLT-25", "rules_table", "the page starts with a rule for apogee and one for each parachute", n0 === s0.inputs.rules.length && n0 >= 3 && !s0.own_rules && s0.inputs.rules[0].event === "apogee", s0.inputs.rules.map((r) => r.event));
    await change("#hb-rule-0-way", "pin"); await settle(500); await change("#hb-rule-0-pin", "dsr"); await settle(400); await change("#hb-rule-0-edge", "off"); await settle(400); const ways = await options("#hb-rule-1-way"); await set({ ...(await st()).inputs, format: "mavlink" }); const wm = await options("#hb-rule-1-way");
    await change("#hb-rule-1-way", "actuator"); await settle(500); await change("#hb-rule-1-channel", "3"); await settle(400); const r = (await st()).inputs.rules; await into("#hb-back-card"); await shot("rule_ways");
    both("UX-HB1 FLT-25", "rule_ways", "an event comes back as a text, on a pin or as a MAVLink output", r[0].way === "pin" && r[0].pin === "dsr" && r[0].edge === "off" && r[1].way === "actuator" && r[1].channel === 3 && ways.length === 2 && wm.length === 3, { r: r.slice(0, 2), ways, wm });
    await change("#hb-rule-0-early", "0.2"); await settle(400); await change("#hb-rule-0-late", "0.4"); await settle(400); const q = (await st()).inputs.rules[0]; both("UX-HB1", "rule_tolerance", "each rule has its own allowed time", q.early_s === 0.2 && q.late_s === 0.4, q);
    await click("#hb-rule-add"); await settle(500); const more = await count(".hb-rule"); await change(`#hb-rule-${more - 1}-event`, "none"); await settle(450); await change(`#hb-rule-${more - 1}-text`, "ERROR"); await settle(450); const last = (await st()).inputs.rules.at(-1);
    cov("UX-HB1", "a rule is added, and may say that something must not come", more === n0 + 1 && last.event === "none" && last.text === "ERROR", last); await change(`#hb-rule-${more - 1}-text`, ""); await settle(450); const no = await said(`#hb-rule-${more - 1}-text`); cov("UX-HB1", "a rule without a text is refused beside its field", no.bad && /text/.test(no.text), no);
    await click(`.hb-rule:nth-of-type(${more}) [data-act="remove"]`); await settle(450); await change("#hb-rule-0-on", false); await settle(400); cov("UX-HB1", "a rule goes, another is switched off", await count(".hb-rule") === n0 && (await st()).inputs.rules[0].on === false);
    await click("#hb-rules-first"); await settle(500); cov("UX-HB1", "the first rules come back", !(await st()).own_rules);
  });

  // ---------------------------------------------------------------- UX-HB3: a test, watched
  await section("run", "UX-HB3", async () => {
    await have("flown", { fresh: true }); await bench("Test", 600); await set({ ...QUICK, rules: [rule("a", "apogee", "EVENT APOGEE"), rule("b", "drogue", "EVENT DROGUE {t_ms}")] });
    await click("#hb-run"); await sent(150); const p1 = await drawn(), bar = (await text("#hb-progress")).replace(/\s+/g, " "); await shot("running"); const lines = await ev(() => Number(document.querySelector("#hb-log").dataset.lines));
    const ms = []; const others = ["designer", "flight", "nozzle"]; for (let i = 0; i < 6; i++) { ms.push(await nav(others[i % 3])); await settle(180); if (i === 0) await ev(() => document.querySelector(".page:not([hidden])").innerText.length > 200); ms.push(await nav("bench")); await settle(180); }
    const on = await running(); await tab("bench", "Format"); await settle(250); const fmt = await exists("#hb-lines"); await tab("bench", "Test"); await settle(250); const p2 = await drawn(); R.while_running = { switch_ms: ms, running: on };
    both("UX-HB3", "rest_usable_during_a_test", "the other pages open while a test runs, and it goes on", on && fmt && ms.length >= 5 && ms.every((x) => x < 150), ms.map((x) => Math.round(x)));
    both("UX-HB3", "run_progress", "the test shows where the flight is, how many lines went out and how to stop it", /in flight|on the pad/i.test(bar) && /of [\d,]+ lines sent/.test(bar) && /Cancel/.test(bar) && await off("#hb-run"), bar);
    both("UX-HB3 FLT-25", "timeline_bar", "the timeline follows the flight", p1.canvas >= 1 && Number(p2.now) > Number(p1.now) + 1 && Number(p1.planned) >= 4, { p1, p2 });
    await ended(); const s = await st(), t = s.last, e = await events(), d = await drawn(); await shot("finished");
    both("UX-HB3 FLT-25", "events_land", "what came back lands on the timeline and in the table at its time", t.state === "finished" && e.length === 2 && e.every((x, i) => x.verdict === "on_time" && Math.abs(x.landed - t.events[i].landed_s) < 1e-9) && d.landed === "2" && t.events[1].own_time, { e, d });
    const logText = await text("#hb-log"); both("UX-HB3", "log_lines", "the lines of the flight computer are listed with their times", lines >= 1 && /PRACTICE COMPUTER READY/.test(logText) && /EVENT APOGEE \d+/.test(logText), logText.slice(0, 200));
    const time = await ev(() => ({ ...document.querySelector("#hb-timing").dataset, text: document.querySelector("#hb-timing").innerText.replace(/\s+/g, " ") })); await into("#hb-timing"); await shot("pace");
    both("UX-HB3 FLT-25", "counts_and_timing", "how many lines went out and how late they left", Number(time.lines) === t.lines && t.lines === t.lines_of_the_trace && /99\.9 %/.test(time.text) && /ms/.test(time.text), time);
    const rows = await ev(() => document.querySelector("#hb-events").innerText.replace(/\s+/g, " ")); both("UX-HB4 FLT-25", "verdict_table", "planned, came back, difference, allowed time, height and verdict of each event", /Planned/.test(rows) && /Difference/.test(rows) && (rows.match(/on time/g) || []).length === 2 && / m\b/.test(rows) && /As planned: all 2 events/.test((await banners("#hb-state")).join(" ")), rows.slice(0, 300));
    const ft = async () => (await text("#hb-events")).replace(/\s+/g, " "); await setPrefs({ unit_system: "Imperial" }); await settle(600); const us = await ft(); await setPrefs({ unit_system: "SI" }); await settle(500); both("UX-HB4", "units", "heights follow the user's units", / ft\b/.test(us) && !/ ft\b/.test(await ft()), us.slice(0, 200));
    const b = await ev(() => document.querySelector('.page[data-page-id="bench"] .state-badges').innerText.replace(/\s+/g, " ").trim()); await click('.page[data-page-id="bench"] .state-badges button', ""); await settle(600); const dlg = await text(".modal, .popover, .drawer"); await shot("badge"); await modalClose();
    both("UX-HB1", "badge", "the page carries how far it can be trusted", /ESTIMATE/i.test(b), { b, dlg: dlg.slice(0, 160) });
    both("UX-HB4", "open_loop_said", "the page says that the test changes nothing in the flight", /worked out before the test/.test(await text("#hb-open-loop")));
    const csv = await saved("#hb-csv"), lg = await saved("#hb-log-save"); both("UX-HB4", "csv", "the events are saved as a table", csv.status === 200 && csv.lines.length === 3 && /Verdict/.test(csv.lines[0]) && /\.csv$/.test(csv.file), csv.lines); both("UX-HB4", "log_file", "the lines are saved as a text file", lg.status === 200 && /EVENT APOGEE/.test(lg.text) && /\.txt$/.test(lg.file), lg.lines.slice(0, 4));
    await change("#hb-keep-name", "First board"); await ev(() => { window.__bench.state.name = "First board"; }); await click("#hb-keep"); await settle(700); const k = await ev(() => [...document.querySelectorAll("#hb-kept tbody tr")].map((r) => r.innerText.replace(/\s+/g, " "))); await into("#hb-kept"); await shot("kept");
    both("UX-HB4", "keep_test", "a test is kept in the project under a name", k.length === 1 && /First board/.test(k[0]) && (await st()).tests.length === 1 && !(await exists("#hb-keep")), k);
    await undo(); const u = (await st()).tests.length; both("UX-HB4", "undo", "one Undo takes it out again", u === 0 && !await visible("#hb-kept") && await exists("#hb-keep"), u);
  });

  // ---------------------------------------------------------------- UX-HB4: what else can be said of an event
  await section("verdicts", "UX-HB4", async () => {
    await have("flown", { fresh: true }); await bench("Test", 600);
    await set({ ...QUICK, rules: [rule("a", "apogee", "EVENT APOGEE", { late_s: 0 }), rule("b", "drogue", "SECOND CHARGE"), rule("c", "none", "EVENT LAUNCH"), rule("d", "none", "ERROR")] }); await click("#hb-run"); await sent(5); await ended(); const e = Object.fromEntries((await events()).map((x) => [x.rule, x])), said_ = (await banners("#hb-state")).join(" "); await shot("verdicts");
    both("UX-HB4 FLT-25", "missing_said", "an event that did not come is said by name", e.b.verdict === "missing" && /did not come/.test(e.b.text) && /Did not come: Drogue/i.test(said_), { e, said_ });
    both("UX-HB4 FLT-25", "late_said", "an event outside its time is said, and one that must not come", e.a.verdict === "late" && /too late/.test(e.a.text) && e.a.off > 0 && /Outside the time allowed: Apogee/.test(said_) && e.c.verdict === "unexpected" && /must not/.test(said_) && e.d.verdict === "as_wanted", { a: e.a, c: e.c });
    await set({ ...QUICK, player: "wire" }); await click("#hb-run"); await sent(5); await ended(); const w = (await banners("#hb-state")).join(" "), t = (await st()).last; await shot("wire"); both("UX-HB4 FLT-25", "wire_said", "a wire from TX to RX gives back every line, and the page says how fast", t.echo.lines === t.lines && /lines came back from the wire/.test(w), w);
  });

  await section("cancel", "UX-HB3", async () => {
    await have("flown", { fresh: true }); await bench("Test", 600); await set(QUICK); await click("#hb-run"); await sent(60); const t0 = Date.now(); await click("#hb-progress button", "Cancel"); await ended(15000); const took = Date.now() - t0, t = (await st()).last, b = (await banners("#hb-state")).join(" "); await shot("cancelled");
    both("UX-HB3", "cancel", "Cancel ends the test and leaves what there was", t.state === "cancelled" && t.lines >= 60 && t.lines < t.lines_of_the_trace && /Cancelled at/.test(b) && took < 6000 && !await off("#hb-run"), { took, b, lines: t.lines });
  });

  await section("kept", "UX-HB4", async () => {
    await results(); const e = await events(), b = (await banners("#hb-state")).join(" "); await shot("kept_shown"); const n = await ev(() => document.querySelector("#hb-kept").innerText.replace(/\s+/g, " "));
    both("UX-HB4", "kept_table", "a kept test is listed and shown again", e.length === 5 && /kept test “Bench test 1”/.test(b) && /2 of 5/.test(n), { b, n });
    const env = (await api("GET", "/v1/project/module/environment")).body.inputs; await api("POST", "/v1/project/inputs", { module: "environment", inputs: { ...env, rail: { ...env.rail, length_m: env.rail.length_m * 1.2 } } }); touched(); await refresh(); await settle(900); const o = (await banners("#hb-state")).join(" "); await shot("outdated");
    both("UX-HB4", "outdated_said", "after a change of the flight a test is marked outdated", /Outdated: the flight has changed/.test(o) && await count('#hb-kept tr[data-outdated="1"]') === 1 && await off("#hb-run") && await off("#primary button"), o);
    await click('#hb-kept [data-act="remove"]'); await settle(700); cov("UX-HB4", "a kept test is removed", (await st()).tests.length === 0);
  });

  // ---------------------------------------------------------------- the three window sizes
  await section("windows", "UX-HB1", async () => {
    const look = (w) => ev((w) => {
      const pg = document.querySelector(".page:not([hidden])"), boxes = [document.documentElement, pg, ...pg.querySelectorAll("*")].filter((e) => e === document.documentElement || e === pg || /auto|scroll/.test(getComputedStyle(e).overflowX));
      const over = boxes.filter((e) => e.clientWidth > 0).map((e) => e.scrollWidth - e.clientWidth), out = [];
      const edge = (e) => { let r = innerWidth; for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) if (getComputedStyle(p).overflowX !== "visible") r = Math.min(r, p.getBoundingClientRect().right); return r; };
      for (const e of pg.querySelectorAll(".sheet:not([hidden]) *, .inputs-stack *")) {
        if (!e.offsetParent && !(e instanceof SVGElement)) continue;
        if (e.closest("canvas, .u-legend, .uplot, [hidden], details:not([open]) > :not(summary)")) continue;
        const own = [...e.childNodes].some((n) => n.nodeType === 3 && n.nodeValue.trim()); if (!own) continue;
        const b = e.getBoundingClientRect(); if (b.width <= 1 || b.height <= 1) continue;                                             // a label for screen readers is one pixel
        const st = getComputedStyle(e), cut = !(e instanceof SVGElement) && st.overflowX !== "visible" && e.scrollWidth > e.clientWidth + 1;
        if (cut || b.right > edge(e) + 1) out.push(`${e.tagName.toLowerCase()}${e.id ? `#${e.id}` : ""}: ${e.textContent.trim().slice(0, 40)}`);
      }
      if (innerWidth !== w) out.unshift(`the window is ${innerWidth} px wide, not ${w}`);
      return { sideways_px: Math.max(0, ...over), cut_off: out.slice(0, 6), longer: boxes.filter((e) => (e === document.documentElement || e === pg) && e.scrollHeight > e.clientHeight + 1).map((e) => `${e.className || e.tagName}: ${e.scrollHeight - e.clientHeight} px`) };
    }, w);
    R.windows = {};
    for (const size of WINDOWS) {
      const [w, hgt] = size.split("x").map(Number); R.windows[size] = {}; await windowSize(w, hgt);
      await results();
      for (const [key, pid, t] of NEW_TABS) { await openTab(pid, t, 900); R.windows[size][key] = await look(w); if (!args.cdp && size === "1280x720") await shot(`small_${name(key)}`); }
    }
    await windowSize(0);
    const badly = Object.entries(R.windows).flatMap(([s, o]) => Object.entries(o).filter(([, r]) => r.sideways_px || r.cut_off.length).map(([k, r]) => `${s} ${k}: ${r.sideways_px} px, ${r.cut_off.join("; ")}`));
    cov("UX-HB1", "nothing is cut off or wider than its box in three window sizes", !badly.length, badly.slice(0, 12));
    const longer = Object.entries(R.windows).flatMap(([s, o]) => Object.entries(o).filter(([, r]) => r.longer.length).map(([k, r]) => `${s} ${k}: ${r.longer.join(", ")}`));
    cov("UX-HB1", "the page itself does not scroll beside its two columns", !longer.length, longer);
  });

  await section("contrast", "UX-HB1", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t30aSample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setPrefs({ theme: th, accent: "blue" });
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      await results();
      for (const [key, pid, t] of NEW_TABS) {
        await openTab(pid, t, 1200);
        const c = await ev(() => window.__t30aSample());
        agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(key);
        if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${key}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${key}: ${c.worst_line_where}`; }
        for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: key, ...f });
        if (th === "light" || th === "hc-dark") await shot(`${th}_${name(key)}`);
      }
      R.contrast[th] = agg; log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)} (${agg.worst_line_where})`);
    }
    await setPrefs({ theme: "dark", accent: "blue" });
  });

  await section("keyboard", "UX-HB1", async () => {
    await results();
    for (const [key, pid, t] of NEW_TABS) {
      await openTab(pid, t, 900);
      await ev(() => { for (const d of document.querySelectorAll(".page:not([hidden]) details")) d.open = true; });                        // what a fold holds is walked too
      // reached = the element, or one with the same stable key (tag, id, aria-label, text): a tab that redraws makes new elements
      const start = await ev(() => { window.__seen = new Set(); window.__keys = new Set(); window.__key = (e) => `${e.tagName}|${e.id || ""}|${e.getAttribute("aria-label") || ""}|${(e.textContent || "").trim().slice(0, 40)}`;
        const pg = document.querySelector(".page:not([hidden])"); const f = pg.querySelector("a[href], button:not([disabled]):not([tabindex='-1']), input:not([disabled]):not([hidden]):not([tabindex='-1']), select:not([disabled]), textarea"); f.focus(); window.__seen.add(document.activeElement); window.__keys.add(window.__key(document.activeElement)); return f.outerHTML.slice(0, 80); });
      const total = await ev(() => document.querySelectorAll("a[href], button, input, select, textarea, [tabindex='0'], summary").length);
      for (let i = 0; i < total + 20; i++) { await page.keyboard.press("Tab"); const back = await ev((i) => { const a = document.activeElement; if (!a || a === document.body) return false; const again = i > 10 && window.__seen.has(a) && [...window.__seen][0] === a; window.__seen.add(a); window.__keys.add(window.__key(a)); return again; }, i); if (back) break; }
      const c = await ev(() => { const pg = document.querySelector(".page:not([hidden])"), vis = (e) => { const b = e.getBoundingClientRect(), s = getComputedStyle(e); return b.width > 0 && b.height > 0 && s.visibility !== "hidden" && !e.closest("[hidden]"); };
        const all = [...pg.querySelectorAll("a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex='-1'])")].filter(vis).filter((e) => e.tabIndex >= 0)
          .filter((e, _, l) => e.type !== "radio" || e === (l.find((x) => x.type === "radio" && x.name === e.name && x.checked) || l.find((x) => x.type === "radio" && x.name === e.name)));    // radio buttons of one name are one stop of Tab; the arrow keys choose in it
        const missed = all.filter((e) => !window.__seen.has(e) && !window.__keys.has(window.__key(e))); return { focusable: all.length, reached: all.length - missed.length, missed: missed.slice(0, 5).map((e) => window.__key(e)) }; });
      R.keyboard.tabs[key] = c; if (c.reached !== c.focusable) log(`  keyboard ${key}: ${c.reached} of ${c.focusable}; missed ${c.missed.join(", ")} (from ${start})`);
    }
    cov("UX-HB1", "every new page is walked with Tab", Object.values(R.keyboard.tabs).every((c) => c.focusable > 0 && c.reached === c.focusable));
  });

  await nav("home");
  cov("UX-HB1", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  R.stray_words = strays.length; R.strays = strays.slice(0, 12);
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.external_requests = ext.length;
  R.external_urls = ext.slice(0, 5);
  for (const id of ONLY ? [] : T30A_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T30a.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));                                                                             // the code this run belongs to, and the projects with a solved flight and a kept test
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1).split(HOME).join("~") + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T30a: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors, ${R.stray_words} stray words, ${R.external_requests} external requests`);
    for (const f of fails) log(`  failed: ${f}`);
    for (const e of R.all_console_errors.slice(0, 10)) log(`  console: ${e.slice(0, 300)}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T30a: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: homeOut(String(e.message || e)).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
