#!/usr/bin/env node
// e2e_T32.cjs - T32 page run (UI-01, UI-08, SH-11, HLP-01, HLP-03, SH-09, UX-HE1, UX-PF1, UX-T1, UX-T5, UX-A1, UX-A2; UI_SPEC 11, checks 1 to 9): the finished app looked at tab by tab, as verify_T32 reads it.
// Playwright drives the installed app's WebView2 window over CDP (source "github-windows-webview2" or "webview2"), or a Chromium against a development sidecar that this script starts itself (source "chrome-cloud").
// Either way it can close the app and start it again: a first start, "is it still there after a restart" and Windows' contrast themes need that.
//
// The run is cut into shares that can run side by side, each in an app of its own (run_T32.py page starts them and joins what they write; verify_T32 sees one ui.json):
//   a  the first start, the tour, "Evaluate in 15 minutes", the layout after a restart, Windows' contrast themes
//   b  every tab in Dark and Light at three window sizes: cut off, contrast, edges, selection, focus, grids        c  the same in the two high-contrast themes
//   d  the words of every tab, F1 on every field, the guide, the methods, the tutorials, the keyboard, the walkthrough and the stale marks in four themes, the small faults of 0.5.0
//   e  how fast it is: typing, page switches, drawing. Alone on the machine.
//
// Usage
//   node e2e_T32.cjs --serve PYTHON --user DIR --out results/T32 --share a --source chrome-cloud --hash HASH
//   node e2e_T32.cjs --cdp 9333 --out results/T32 --share a --source github-windows-webview2 --hash HASH        ($ROCKET_T32_SHARE when --share is not given)
//   [--only section,section] [--inputs FILE] [--tabs page,page] [--pictures]
// Exit 0 when the run finished (verify_T32 judges), 2 when it could not run.
"use strict";
const fs = require("fs");
const os = require("os");
const path = require("path");
const { spawn, execFileSync } = require("child_process");
const { evaluateWalk } = require("./ui_tour.cjs");

const args = {};
for (let i = 2; i < process.argv.length; i++) {
  const a = process.argv[i];
  if (a.startsWith("--")) {
    const next = process.argv[i + 1];
    if (next === undefined || next.startsWith("--")) args[a.slice(2)] = true;
    else { args[a.slice(2)] = next; i++; }
  }
}
const ROOT = path.resolve(__dirname, "..", ".."), WIN = process.platform === "win32";
const OUT = path.resolve(args.out || "results/T32");
const INPUTS = path.resolve(args.inputs || path.join(ROOT, "build", "t32", "e2e_inputs.json"));
const SOURCE = args.source || "unknown", SHARE = args.share || process.env.ROCKET_T32_SHARE || "a";
const USER = args.user ? path.resolve(args.user) : process.env.ROCKETSTUDIO_USER_DATA;
const FILE = path.join(OUT, "parts", `ui_${SHARE}.json`);
const W = 1536, H = 864, TALL = 2600;                                              // TALL: a window in which most of a tab is in sight at once, for the contrast of its words
const THEMES = ["dark", "light", "hc-dark", "hc-light"], HIGH = (t) => t.startsWith("hc-");
const WINDOWS = ["1920x1080", "1536x864", "1280x720"];                             // from large to small: what does not shrink with the window is found
const TEXT = { dark: 4.5, light: 4.5, "hc-dark": 7, "hc-light": 7 }, LINE = { dark: 3, light: 3, "hc-dark": 4.5, "hc-light": 4.5 };
const F1_MIN = 30;
const ONLY = typeof args.only === "string" ? args.only.split(",") : null, SOME = typeof args.tabs === "string" ? args.tabs.split(",") : null;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HOME = os.homedir();
const homeOut = (x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~") : x);
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), SHARE, ...a.map(homeOut));
const EXPECTED = /422 \(Unprocessable|404 \(Not Found\)|409 \(Conflict\)|ERR_CONNECTION_REFUSED|ERR_CONNECTION_RESET|ERR_EMPTY_RESPONSE|WebSocket connection/;     // refusals the page shows in words; and the moment in which this script closes the engine
const PROBE = fs.readFileSync(path.join(__dirname, "probe.js"), "utf8");
const TOUR = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "help", "evaluate.json"), "utf8")).tour;

function loadPlaywright() {
  const tries = [process.env.PLAYWRIGHT_CORE, "playwright-core", "playwright"].filter(Boolean);
  for (const t of tries) { try { const m = require(t); if (m.chromium) return m; } catch (_) { /* next */ } }
  throw new Error(`playwright-core not found (tried ${tries.join(", ")}); set PLAYWRIGHT_CORE`);
}
/** The contrast sampler of T18, as it is: one definition of the check. */
function samplerSource() {
  const s = fs.readFileSync(path.join(__dirname, "..", "t18", "e2e_T18.cjs"), "utf8"), a = s.indexOf("function sampleContrast()"), b = s.indexOf("\nasync function run(");
  if (a < 0 || b < 0) throw new Error("sampleContrast not found in e2e_T18.cjs");
  return s.slice(a, b);
}

// ----------------------------------------------------------------------------- the app: started, stopped and started again
const pw = loadPlaywright();
let page = null, cdp = null, browser = null, server = null, origin = "";
const errors = [], requests = [];

function attach(p) {
  p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  p.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  p.on("request", (r) => requests.push([r.url(), origin]));
  p.on("response", (r) => { if (r.status() === 400 || r.status() >= 500) R.notes.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`); });
}

const EXE = () => JSON.parse(fs.readFileSync(path.join(ROOT, "results", "T2", "logs", "installer.json"), "utf8").replace(/^\uFEFF/, "")).exe;

async function connect() {
  const endpoint = `http://127.0.0.1:${args.cdp}`;
  browser = null;
  for (let k = 0; k < 90 && !browser; k++) { try { browser = await pw.chromium.connectOverCDP(endpoint, { timeout: 5000 }); } catch (_) { await sleep(1000); } }
  if (!browser) throw new Error(`no CDP endpoint at ${endpoint}`);
  for (let k = 0; k < 240; k++) {
    for (const ctx of browser.contexts()) for (const p of ctx.pages()) { const u = p.url(); if (/^http:\/\/127\.0\.0\.1:\d+\//.test(u) && !u.includes("/auth")) return p; }
    await sleep(500);
  }
  throw new Error("the app window never reached the page of its engine");
}

async function serve() {
  const env = { ...process.env, PYTHONPATH: path.join(ROOT, "engine"), ROCKETSTUDIO_USER_DATA: USER, ROCKETSTUDIO_EXPORT_DIR: path.join(USER, "exports") };
  server = spawn(args.serve, ["-u", "-m", "rocketstudio.api"], { cwd: path.join(ROOT, "engine"), env, stdio: ["ignore", "pipe", "pipe"] });
  let said = "";
  const url = await new Promise((ok, no) => {
    const t = setTimeout(() => no(new Error(`the development sidecar did not start: ${said.slice(-400)}`)), 90000);
    const read = (d) => { said = (said + d).slice(-20000); const m = /http:\/\/127\.0\.0\.1:\d+[^\s"]*/.exec(said); if (m) { clearTimeout(t); ok(m[0]); } };
    server.stdout.on("data", read); server.stderr.on("data", read);
    server.on("exit", (c) => { clearTimeout(t); no(new Error(`the development sidecar ended with ${c}: ${said.slice(-400)}`)); });
  });
  return url;
}

/** Start the app (or take the one that is running) and wait until the page is drawn. `emulate`: the colours Windows asks for. */
async function start({ emulate = null } = {}) {
  if (args.cdp) page = await connect();
  else {
    const url = await serve();
    if (!browser) browser = await pw.chromium.launch({ executablePath: args.chrome || undefined, headless: true, ignoreDefaultArgs: ["--hide-scrollbars"],
      args: ["--no-sandbox", "--disable-background-networking", "--no-first-run", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--enable-unsafe-webgpu", "--use-webgpu-adapter=swiftshader", "--enable-features=Vulkan"] });
    page = await browser.newPage({ viewport: { width: W, height: H } });
    page.toOpen = url;
  }
  cdp = await page.context().newCDPSession(page);
  if (emulate) await colours(emulate);
  origin = new URL(page.toOpen || page.url()).origin;
  attach(page);
  if (page.toOpen) await page.goto(page.toOpen);
  await ready();
}

async function stop() {
  await sleep(700);                                                                // the page keeps a changed setting 250 ms before it writes it
  if (args.cdp) {
    const exe = path.basename(EXE());
    try { await browser.close(); } catch (_) { /* the connection ends with the app */ }
    try { execFileSync("taskkill", ["/F", "/T", "/IM", exe], { stdio: "ignore", windowsHide: true }); } catch (_) { /* it had ended */ }
    await sleep(6000);
  } else {
    await page.close();
    const s = server;
    server = null;
    s.removeAllListeners("exit");
    const gone = new Promise((r) => s.once("exit", r));
    s.kill();
    await Promise.race([gone, sleep(15000)]);
  }
}

const PREFS = () => path.join(USER, "ui_prefs.json");
/** Close the app and start it again; `forget`: as on a new computer, no setting was ever stored. */
async function restart({ forget = false, emulate = null, prefs = null } = {}) {
  await stop();
  if (forget && fs.existsSync(PREFS())) fs.unlinkSync(PREFS());
  if (prefs) fs.writeFileSync(PREFS(), JSON.stringify({ ...JSON.parse(fs.readFileSync(PREFS(), "utf8")), ...prefs }));
  if (args.cdp) spawn(EXE(), [], { detached: true, stdio: "ignore", env: { ...process.env, ROCKETSTUDIO_EXTRA_BROWSER_ARGS: `--remote-debugging-port=${args.cdp}` } }).unref();
  await start({ emulate });
}

/** What Windows' contrast settings say to the page: {forced, more, light}. Null: the ordinary colours. */
async function colours(c) {
  await page.emulateMedia({ forcedColors: c && c.forced ? "active" : c ? "none" : null, contrast: c && c.more ? "more" : c ? "no-preference" : null, colorScheme: c ? (c.light ? "light" : "dark") : null });
}

// ----------------------------------------------------------------------------- what every section uses
const madeWith = () => { try { return JSON.parse(fs.readFileSync(INPUTS, "utf8")).code_hash || ""; } catch (_) { return ""; } };          // run_T6.ps1 names no code: the inputs were made with it on this machine
const R = { source: SOURCE, code_hash: args.hash || madeWith(), date: new Date().toISOString(), ids: {}, features: {}, console_errors: [], stray_words: [], external_requests: 0, external_urls: [], screenshots: [], notes: [], seconds: {} };
const cov = (ids, name, ok, detail) => {
  for (const id of ids.split(" ")) (R.ids[id] = R.ids[id] || []).push({ name, ok: !!ok, ...(ok || detail === undefined ? {} : { detail }) });
  if (!ok) log(`  FAILED ${ids}: ${name}`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 700));
  return !!ok;
};
const feat = (k, ok, detail) => { R.features[k] = (R.features[k] === undefined ? true : R.features[k]) && !!ok; if (!ok) log(`  FEATURE ${k} failed`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 500)); return !!ok; };
const both = (ids, k, name, ok, detail) => { cov(ids, name, ok, detail); feat(k, ok); return !!ok; };
const ev = (fn, arg, ms = 600000) => { let t; return Promise.race([page.evaluate(fn, arg).finally(() => clearTimeout(t)), new Promise((_, no) => { t = setTimeout(() => no(new Error("page call timed out")), ms); })]); };
const waitFor = async (fn, arg, ms = 30000, step = 100) => { const end = Date.now() + ms; while (Date.now() < end) { let v = null; try { v = await ev(fn, arg); } catch (_) { v = null; } if (v) return v; await sleep(step); } return null; };
const settle = async (ms = 250) => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); if (ms) await sleep(ms); };
const api = (method, p, body) => ev(async ([m, pp, b]) => { const r = await fetch(pp, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) }); return { status: r.status, body: await r.json().catch(() => null) }; }, [method, p, body]);
const refresh = () => ev(() => window.__rs.project.refresh());
const setPrefs = async (p) => { await ev((q) => window.__rs.prefs.set(q), p); await settle(150); };
const exists = (sel) => ev((s) => { const e = document.querySelector(s); return !!e && e.getClientRects().length > 0; }, sel);
const text = (sel) => ev((s) => { const e = document.querySelector(s); return e ? e.innerText : ""; }, sel);
const click = async (sel) => { const ok = await ev((s) => { const e = [...document.querySelectorAll(s)].find((x) => x.getClientRects().length); if (!e) return false; e.click(); return true; }, sel); if (!ok) throw new Error(`nothing to click: ${sel}`); };
const active = () => ev(() => { const a = document.activeElement; return a ? a.id || a.className || a.tagName : ""; });
const windowSize = async (w = W, h = H) => { if (!args.cdp) await page.setViewportSize({ width: w, height: h }); else await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 0, mobile: false }); await settle(60); };
const stray = async (where) => { const bad = await ev(() => { const out = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); while (w.nextNode()) { const n = w.currentNode, e = n.parentElement; if (/^(null|undefined|NaN|\[object Object\])$/.test(n.nodeValue.trim()) && e && e.offsetParent && !/^(SCRIPT|STYLE)$/.test(e.tagName)) out.push(e.id || e.className || e.tagName); } return out; }); R.stray_words.push(...bad.map((b) => `${where}: ${b}`)); };
const shot = async (name) => { const f = `T32_${name}.png`; fs.mkdirSync(path.join(OUT, "ui"), { recursive: true }); await page.screenshot({ path: path.join(OUT, "ui", f) }); if (!R.screenshots.includes(f)) R.screenshots.push(f); return f; };
const section = async (name, ids, fn) => {
  if (ONLY && !ONLY.includes(name)) return;
  const t0 = Date.now();
  log(`-- ${name}`);
  try { await fn(); } catch (e) { log(`  section ${name} stopped: ${homeOut(String(e.stack || e)).slice(0, 600)}`); R.notes.push(`${name}: ${homeOut(String(e.message)).slice(0, 300)}`); cov(ids, `${name} ran to its end`, false, homeOut(String(e.message)).slice(-650)); }
  R.seconds[name] = Math.round((Date.now() - t0) / 100) / 10;
  log(`   ${name}: ${R.seconds[name]} s`);
  save();
};
function save() {
  const own = requests.filter(([u, o]) => { try { return new URL(u).origin !== o && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } }).map(([u]) => u).filter((u) => !/^http:\/\/127\.0\.0\.1:\d+\//.test(u));
  Object.assign(R, { console_errors: errors.filter((e) => !EXPECTED.test(e)).slice(0, 30), external_requests: own.length, external_urls: own.slice(0, 5) });
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  fs.writeFileSync(FILE, JSON.stringify(R, null, 1).split(HOME).join("~") + "\n");
}
async function ready() {
  if (!await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 90000)) throw new Error("the page was not drawn");
  await ev(PROBE);
  await ev(`(() => { ${samplerSource()}\n window.__sample = sampleContrast; })()`);
  await ev(() => window.__rs.loadFields());
  await sleep(900);
}
/** The page of an address, drawn; and one of its tabs. */
const open = async (id, tab = null, ms = 350) => {
  await ev(async ([id, tab]) => {
    location.hash = `#/${id}`;
    await window.__rs.route();
    const pg = window.__rs.shell.pages.get(id);
    if (tab && pg) { if (id === "settings") pg.show(tab); else { const i = [...pg.frame.tabsEl.children].findIndex((b) => b.textContent === tab); if (i < 0) throw new Error(`no tab ${tab} on ${id}`); pg.frame.setTab(i); } }
  }, [id, tab]);
  await settle(ms);
};
const load = async (textOf, filename) => { const r = await api("POST", "/v1/project/open", { text: textOf, filename, discard: true }); if (r.status !== 200) throw new Error(`open: ${JSON.stringify(r.body).slice(0, 200)}`); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await settle(900); };
let IN = null;
/** The project that has something on every tab (run_T32.py e2edata). */
const filled = async () => { if (!IN) { if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T32.py e2edata first`); IN = JSON.parse(fs.readFileSync(INPUTS, "utf8")); } await load(IN.all, "every page.rocketstudio"); };
const example = (id) => load(fs.readFileSync(path.join(ROOT, "examples", `${id}.rocketstudio`), "utf8"), `${id}.rocketstudio`);
const statusOf = async () => Object.fromEntries(Object.entries((await api("GET", "/v1/project/status")).body.modules).map(([k, v]) => [k, v.status]));
const solve = async (module, ms = 420000) => {
  const j = (await api("POST", "/v1/project/solve", { module })).body || {};
  if (!j.job_id) return null;
  const done = await waitFor(async (id) => { const s = await (await fetch(`/v1/jobs/${id}`)).json(); return ["done", "failed", "error", "cancelled"].includes(s.state) ? s.state : null; }, j.job_id, ms, 250);
  await refresh();
  return done;
};
/** Every tab of the app: [key, page, tab or null], the pages without tabs once. */
const tabsOf = async () => (await ev(async () => { const m = await import("/static/js/nav.js"); return m.orderedPages("full").flatMap((id) => { const t = m.PAGES[id].tabs || []; return t.length ? t.map((x) => [`${id}/${x}`, id, x]) : [[`${id}/`, id, null]]; }); })).concat([["simple/", "simple", null]])
  .filter((t, i, all) => all.findIndex((x) => x[0] === t[0]) === i).filter(([, id]) => !SOME || SOME.includes(id));

// ============================================================================= share a
async function shareA() {
  const offer = () => exists("#home-welcome");
  const palette = async (words) => { await page.keyboard.press("Control+k"); await waitFor(() => !!document.querySelector("#palette-list, .palette-list")); await page.keyboard.type(words, { delay: 15 }); await sleep(350); await page.keyboard.press("Enter"); await sleep(500); };
  const tour = () => ev(async () => { const s = (await import("/static/js/guided.js")).tourState(); return s && s.step; });
  const answer = () => ev(() => window.__rs.prefs.prefs ? window.__rs.prefs.prefs.tour : null);
  const evalState = () => ev(async () => (await import("/static/js/evaluate.js")).evaluateState());

  await section("tour", "SH-11", async () => {
    const T = R.tour = {};
    await restart({ forget: true });
    T.offered_on_first_start = await offer() && !await exists(".modal") && await tour() === null;
    both("SH-11", "tour_offered", "the first start offers the tour on Home, without opening anything", T.offered_on_first_start);
    cov("UI-01", "an ordinary first start is dark", await ev(() => document.documentElement.dataset.theme) === "dark");
    await shot("first_start");
    await click('.nav-item[data-page="solid"]');
    const solid = await waitFor(() => location.hash === "#/solid" && !!document.querySelector('.layout[data-page="solid"]:not([hidden])'));
    await click('.nav-item[data-page="home"]');
    await settle(400);
    T.app_usable_while_offered = !!solid && await offer();
    cov("SH-11", "the app is usable while the offer stands", T.app_usable_while_offered);
    const badges = await ev(() => [...document.querySelectorAll("#home-examples .ex-card, .ex-card")].filter((c) => c.getClientRects().length).map((c) => (c.querySelector(".ex-diff") || {}).textContent || ""));
    both("SH-09", "example_badges", "Home shows ten examples, each with how hard it is", badges.length === 10 && badges.every(Boolean), badges);
    await click("#welcome-no");
    await settle(200);
    const gone = !await offer();
    await restart();
    T.not_offered_again = gone && !await offer();
    both("SH-11", "tour_declined_stays_away", "after \"No, thank you\" it is not offered again", T.not_offered_again, { gone, stored: (await api("GET", "/v1/prefs")).body.tour });
    // a later version of the app: everything the sidecar says about its version is one higher
    const later = (r) => r.fetch().then(async (a) => r.fulfill({ response: a, body: (await a.text()).replace(/1\.0\.0/g, "1.1.0") }));
    await page.route(/\/v1\/(status|home|app)|constants\.json/, later);
    await page.reload(); await ready();
    const v = await ev(() => (document.querySelector(".app-version") || {}).textContent);
    T.not_on_a_later_version_start = v === "v1.1.0" && !await offer();
    cov("SH-11", "nor by a later version", T.not_on_a_later_version_start, v);
    await page.unroute(/\/v1\/(status|home|app)|constants\.json/, later);
    await page.reload(); await ready();

    // again from Help
    await open("help");
    await click("#help-guides");
    await waitFor(() => !!document.querySelector("#guide-tour"));
    await ev(() => document.querySelector("#guide-tour").focus());
    await page.keyboard.press("Enter");
    T.from_help = !!await waitFor(async () => { const s = (await import("/static/js/guided.js")).tourState(); return s && s.step === "pages"; });
    both("SH-11 HLP-01", "tour_from_help", "the tour starts again from Help", T.from_help);
    await page.keyboard.press("Escape"); await settle(200);
    T.escape_ends = await tour() === null && !await exists("#tour-card") && !await exists(".tour-ring");
    both("SH-11 UX-A2", "tour_escape", "Esc ends it", T.escape_ends);
    // from the palette, with the keyboard only, and the focus back where it was
    await open("home");
    await ev(() => document.querySelector("#home-ex-l1-generic-h").focus());
    await palette("tour");
    T.from_palette = !!await waitFor(async () => { const s = (await import("/static/js/guided.js")).tourState(); return s && s.step === "pages"; });
    both("SH-11", "tour_from_palette", "and from the search (Ctrl+K)", T.from_palette);
    await settle(300);
    await page.keyboard.press("Escape"); await settle(250);
    const back = await active();
    T.focus_back = back === "home-ex-l1-generic-h";
    both("SH-11 UX-A2", "tour_focus_back", "the focus goes back to where it was", T.focus_back, back);
    await palette("tour");
    const seen = [];
    for (let i = 0; i < TOUR.length; i++) { await waitFor(async (id) => (await import("/static/js/guided.js")).tourState().step === id, TOUR[i].id, 8000); await settle(350); seen.push(await tour()); if (i < TOUR.length - 1) await page.keyboard.press("Enter"); }
    const last = await active();
    await page.keyboard.press("Shift+Tab");
    const done = await active();
    await page.keyboard.press("Enter"); await settle(250);
    T.by_keyboard = JSON.stringify(seen) === JSON.stringify(TOUR.map((s) => s.id)) && done === "tour-done" && await tour() === null;
    both("SH-11 UX-A2", "tour_by_keyboard", "all its steps with Enter only, Done with one more key", T.by_keyboard, { seen, last, done });
    both("SH-11", "tour_ends_offers_evaluate", "its last step offers the evaluation", last === "tour-evaluate", last);
    await sleep(500);
    const stored = (await api("GET", "/v1/prefs")).body.tour;
    await restart();
    T.remembered_when_done = !!stored && stored.answer === "tour" && !await offer();
    cov("SH-11", "a finished tour is remembered after a restart", T.remembered_when_done, stored);
  });

  await section("tour_steps", "SH-11", async () => {
    R.tour_steps = {};
    for (const th of THEMES) {
      await setPrefs({ theme: th });
      for (const size of WINDOWS) {
        const [w, hh] = size.split("x").map(Number), row = R.tour_steps[`${th}|${size}`] = {};
        await windowSize(w, hh); await open("home", null, 100);
        await ev(async () => { await (await import("/static/js/guided.js")).startTour(); });
        for (const s of TOUR) {
          await waitFor(async (id) => { const t = (await import("/static/js/guided.js")).tourState(); return t && t.step === id && !t.ring.hidden; }, s.id, 6000, 60);
          await sleep(260);
          // the sidebar and the bars are drawn anew now and then, and the tour looks for its target again every 200 ms: a look in between would measure an element that is gone
          await waitFor(async () => { const t = (await import("/static/js/guided.js")).tourState(); return t && t.target && t.target.isConnected; }, null, 1000, 20);
          row[s.id] = await ev(async (min) => {
            const t = (await import("/static/js/guided.js")).tourState(), P = window.__probe;
            if (!t || !t.target) return { target_shown: false };
            const a = t.target.getBoundingClientRect(), b = t.card.getBoundingClientRect(), g = t.ring.getBoundingClientRect(), near = (x, y) => Math.abs(x - y) <= 6;
            const seen = [Math.max(0, a.left), Math.max(0, a.top), Math.min(innerWidth, a.right), Math.min(innerHeight, a.bottom)], part = ((seen[2] - seen[0]) * (seen[3] - seen[1])) / (a.width * a.height);
            const cx = (seen[0] + seen[2]) / 2, cy = (seen[1] + seen[3]) / 2, at = document.elementsFromPoint(cx, cy);
            const gap = Math.max(a.left - b.right, b.left - a.right, a.top - b.bottom, b.top - a.bottom);
            const words = [...t.card.querySelectorAll("h3, p, button.btn, .tour-count")].map((e) => P.ratio(P.colour(getComputedStyle(e).color), P.behind(e)));
            const cut = [...t.card.querySelectorAll("h3, p, button.btn")].some((e) => { const q = e.getBoundingClientRect(); return q.left < b.left - 1 || q.right > b.right + 1 || q.bottom > b.bottom + 1 || e.scrollWidth > e.clientWidth + 1; });
            return { target_shown: part > 0.5 && !t.ring.hidden && near(g.left, a.left - 4) && near(g.top, a.top - 4) && at.some((e) => t.target.contains(e) || e.contains(t.target)), card_beside: gap >= 0 && gap <= 40,
              card_whole: b.left >= 0 && b.top >= 0 && b.right <= innerWidth && b.bottom <= innerHeight, card_readable: !cut && Math.min(...words) >= min, gap: Math.round(gap), part: Math.round(100 * part), worst: Math.round(10 * Math.min(...words)) / 10 };
          }, TEXT[th]);
          if ((th === "dark" || th === "hc-light") && size === "1280x720") await shot(`tour_${th}_${s.id}`);
          if (s !== TOUR[TOUR.length - 1]) await click("#tour-next");
        }
        await click("#tour-done"); await settle(80);
      }
    }
    await windowSize(); await setPrefs({ theme: "dark" });
    const bad = Object.entries(R.tour_steps).flatMap(([k, r]) => Object.entries(r).filter(([, v]) => !(v.target_shown && v.card_beside && v.card_whole && v.card_readable)).map(([s, v]) => `${k} ${s}: ${JSON.stringify(v)}`));
    cov("SH-11 UI-01", "every step shows its target with the card beside it, in four themes and three window sizes", !bad.length, bad.slice(0, 12));
  });

  await section("evaluate", "SH-11", async () => {
    await restart({ forget: true });
    await click("#welcome-evaluate");
    both("SH-11", "evaluate_opens", "the offer opens \"Evaluate in 15 minutes\"", !!await waitFor(() => !!document.querySelector("#evaluate")));
    // one step, then the app is closed: the evaluation goes on where it was
    await click('[data-example="l1-generic-h"]');
    const first = await waitFor(async () => (await import("/static/js/evaluate.js")).evaluateState().done.includes("open"));
    await restart();
    await waitFor(() => !!document.querySelector("#evaluate"), null, 10000);
    const again = await evalState();
    both("SH-11", "evaluate_goes_on_after_restart", "after a restart it goes on with the next step", !!first && again.open && again.done.includes("open") && again.at === "fly", again);
    await click("#eval-close"); await settle(150);
    const closed = !await exists("#evaluate");
    await open("help"); await click("#help-guides"); await waitFor(() => !!document.querySelector("#guide-evaluate")); await click("#guide-evaluate");
    const resumed = await waitFor(() => !!document.querySelector("#evaluate")) && (await evalState()).done.includes("open");
    both("SH-11 HLP-01", "evaluate_close_and_resume", "it can be closed, and Help brings it back with what was done", closed && resumed);
    // now all of it, as it says it
    await click("#eval-list"); await click("#eval-again"); await settle(200); await click("#eval-list");
    const rows = await evaluateWalk(page, { limit_s: 300, only: +args.steps || null });
    R.evaluate = { steps: rows };
    both("SH-11", "evaluate_step_done_by_itself", "each step ticks itself off when it is done", rows.length >= 8 && rows.every((r) => r.done_by_itself && r.open_before), rows.filter((r) => !r.done_by_itself || !r.open_before));
    await shot("evaluated");
    const fin = await exists("#eval-finish");
    if (fin) await click("#eval-finish");
    await settle(150);
    both("SH-11", "evaluate_finished", "after the last step it can be finished", fin && !await exists("#evaluate"));
    log(`  evaluate: waited ${rows.reduce((a, r) => a + r.waited_s, 0).toFixed(0)} s in ${rows.length} steps`);
  });

  await section("layout", "UI-08", async () => {
    const L = R.layout = {}, wide = (id) => ev((id) => { const l = document.querySelector(`.layout[data-page="${id}"]`); return { px: +l.querySelector(".splitter").getAttribute("aria-valuenow"), preset: l.dataset.preset || "default", hidden: l.querySelector(".input-col").hidden }; }, id);
    const menuPick = async (id, label) => {                                         // with the keyboard only
      await ev((id) => document.querySelector(`.layout[data-page="${id}"] [aria-label="Layout presets"]`).focus(), id);
      await page.keyboard.press("Enter"); await settle(200);
      for (let i = 0; i < 8; i++) { if (await ev((l) => (document.activeElement || {}).textContent === l, label)) break; await page.keyboard.press("ArrowDown"); }
      await page.keyboard.press("Enter"); await settle(200);
    };
    await open("solid");
    const w0 = await wide("solid");
    await ev(() => document.querySelector('.layout[data-page="solid"] .splitter').focus());
    for (let i = 0; i < 4; i++) await page.keyboard.press("ArrowRight");
    const w1 = await wide("solid");
    both("UI-08 UX-A2", "splitter_keys", "the splitter moves with the arrow keys", w1.px > w0.px, [w0, w1]);
    await open("nozzle"); await menuPick("nozzle", "Plots large");
    const n1 = await wide("nozzle");
    L.keyboard = w1.px > w0.px && n1.preset === "plots";
    cov("UI-08 UX-A2", "a layout is chosen from its menu with the keyboard", L.keyboard, n1);
    await open("flight");
    const f1 = await wide("flight");
    await restart();
    await open("solid"); const w2 = await wide("solid");
    await open("nozzle"); const n2 = await wide("nozzle");
    await open("flight"); const f2 = await wide("flight");
    L.width_after_restart = w2.px === w1.px; L.preset_after_restart = n2.preset === "plots"; L.each_page_its_own = w2.preset === "default" && f2.px === f1.px && f2.px !== w2.px && f2.preset === "default";
    both("UI-08", "layout_after_restart", "width and layout come back after a restart, each page its own", L.width_after_restart && L.preset_after_restart && L.each_page_its_own, { w1, w2, n2, f2 });
    await open("solid"); await menuPick("solid", "Reset layout"); await open("nozzle"); await menuPick("nozzle", "Reset layout");
    const w3 = await wide("solid"), n3 = await wide("nozzle");
    L.reset = w3.px === 380 && n3.preset === "default" && n3.px === 380;
    both("UI-08", "layout_reset", "\"Reset layout\" brings back the usual one", L.reset, { w3, n3 });
  });

  await section("windows_contrast", "UI-01", async () => {
    const C = R.windows_contrast = { tabs: {} }, theme = () => ev(() => document.documentElement.dataset.theme);
    await restart({ forget: true });
    await colours({ forced: true }); await page.reload(); await ready();
    C.starts_dark = await theme() === "hc-dark";
    await shot("windows_contrast_dark");
    await colours({ forced: true, light: true }); await page.reload(); await ready();
    C.starts_light = await theme() === "hc-light";
    await colours({ more: true }); await page.reload(); await ready();
    C.more_contrast_starts = await theme() === "hc-dark";
    both("UI-01 UX-A1", "contrast_theme_first_start", "with a Windows contrast theme the app starts in high contrast, dark or light as Windows is", C.starts_dark && C.starts_light && C.more_contrast_starts, C);
    await colours({ forced: true }); await page.reload(); await ready();
    await open("settings", "Appearance");
    await click('#set-theme .seg[data-value="light"]'); await settle(600);
    const picked = await theme();
    await restart({ emulate: { forced: true } });
    C.choice_kept = picked === "light" && await theme() === "light";
    both("UI-01 UX-T1", "contrast_theme_choice_kept", "a theme the user picks stays, also under a contrast theme and after a restart", C.choice_kept, [picked, await theme()]);
    await setPrefs({ contrast_follow: true, theme: "dark" });
    await filled();
    for (const [key, id, tab] of await tabsOf()) {
      await open(id, tab, 200);
      C.tabs[key] = await ev(() => ({ weak: [...new Set(window.__probe.edges().filter((e) => e.ratio < 4.5).map((e) => `${e.el} ${e.ratio.toFixed(2)}`))].slice(0, 8), cut: window.__probe.cut().slice(0, 5) }));
    }
    const bad = Object.entries(C.tabs).filter(([, v]) => v.weak.length || v.cut.length);
    cov("UI-01 UX-A1", "under a Windows contrast theme every edge is seen and nothing is cut", !bad.length, bad.slice(0, 8));
    const sel = await selections();
    C.selected = Object.fromEntries(Object.entries(sel).map(([k, v]) => [k, v.ratio >= 3]));
    C.selected_ratios = sel;
    C.states = await ev(async () => {
      const { stateBadge } = await import("/static/js/components/badge.js"), P = window.__probe, box = document.createElement("div"), out = {};
      document.querySelector(".page:not([hidden])").prepend(box);
      const made = ["solved", "stale", "failed"].map((s) => { const b = stateBadge(s); box.append(b); return [s, b]; }), says = made.map(([, b]) => b.textContent.trim()), pics = made.map(([, b]) => (b.querySelector("svg") || {}).innerHTML || "");
      made.forEach(([s, b], i) => { out[s] = says[i].length > 2 && says.filter((x) => x === says[i]).length === 1 && pics.filter((x) => x === pics[i]).length === 1 && P.ratio(P.colour(getComputedStyle(b).color), P.behind(b)) >= 4.5; });
      box.remove();
      return out;
    });
    cov("UI-01 UX-A1", "what is selected and how a page stands is told by a mark, a word and a picture", Object.values(C.selected).every(Boolean) && Object.values(C.states).every(Boolean), { sel, states: C.states });
    await colours(null);
  });
}

// ----------------------------------------------------------------------------- the marks of a selected item and of the focus
/** How far the mark of a selected item stands out from what is round it, for the six kinds of item. */
async function selections() {
  const mark = `(el) => {
    const P = window.__probe, b = P.behind(el.parentElement), got = [], add = (c, on) => { const k = P.colour(c); if (k[3] > 0.05) got.push(P.ratio(P.over(k, on), on)); };
    for (const e of [el, el.querySelector("td")].filter(Boolean)) {
      const s = getComputedStyle(e), v = getComputedStyle(e, "::before");
      add(s.backgroundColor, b);
      if (s.boxShadow !== "none") for (const m of s.boxShadow.matchAll(/(rgba?\\([^)]*\\)|color\\([^)]*\\))/g)) add(m[1], b);
      if (parseFloat(s.borderBottomWidth) >= 2 && s.borderBottomStyle !== "none") add(s.borderBottomColor, b);
      if (parseFloat(s.outlineWidth) >= 2 && s.outlineStyle !== "none") add(s.outlineColor, b);
      if (v.content !== "none" && v.content !== "normal" && parseFloat(v.width) >= 2) add(v.backgroundColor, b);
    }
    return { ratio: Math.round(100 * Math.max(0, ...got)) / 100 };
  }`;
  const of = (sel) => ev(`((sel) => { const e = [...document.querySelectorAll(sel)].find((x) => x.getClientRects().length); return e ? (${mark})(e) : { ratio: 0, none: sel }; })(${JSON.stringify(sel)})`), out = {};
  await open("gallery", null, 500);
  await ev(() => { const r = document.querySelector("#g-table tbody tr:nth-child(3)"); if (r) r.click(); }); await settle(150);
  out.table_row = await of(".dtable tbody tr.selected, .dtable tbody tr.active");
  await open("flight", "Summary", 200);
  out.sidebar = await of('.nav-item[aria-current="page"]');
  out.tab = await of('.subtab[aria-selected="true"]');
  out.segment = await of('#mode-switch .seg[aria-checked="true"]');
  await ev(() => document.querySelector('.page:not([hidden]) [aria-label="Layout presets"]').focus());
  await page.keyboard.press("Enter"); await settle(200);
  if (!await exists(".menu-item:focus-visible")) await page.keyboard.press("ArrowDown");
  out.menu_item = await of(".menu-item:focus-visible");
  await page.keyboard.press("Escape"); await settle(100);
  await open("settings", null, 200);
  out.settings_section = await of('.settings-nav button[aria-current="true"]');
  return out;
}

/** The focus ring on every kind of control that a page has. */
async function focusRings() {
  await open("flight", "Plots", 250);
  await page.keyboard.press("Tab");                                                // the keyboard was used last: the ring shows
  const kinds = {};
  for (const [id, tab] of [["flight", "Plots"], ["designer", null], ["settings", "Appearance"], ["motor-library", null]]) {
    await open(id, tab, 250); await page.keyboard.press("Tab");
    Object.assign(kinds, await ev((seen) => {
      const P = window.__probe, KIND = { "primary button": ".btn.primary", button: ".btn:not(.primary)", "icon button": ".icon-btn", field: "input.num-field, input[type=text], input[type=search]", list: "select", tab: ".subtab", segment: ".seg", box: "input[type=checkbox]", link: ".link-btn", "side bar": ".nav-item", slider: "input[type=range]", splitter: ".splitter", row: ".ml-row" }, out = {};
      for (const [k, sel] of Object.entries(KIND)) {
        if (seen.includes(k)) continue;
        const e = [...document.querySelectorAll(sel)].find((x) => P.shown(x) && !x.disabled && x.tabIndex >= 0);
        if (!e) continue;
        e.focus({ preventScroll: true });
        if (document.activeElement !== e || !e.matches(":focus-visible")) continue;
        const s = getComputedStyle(e), after = getComputedStyle(e, "::after"), b = P.behind(e.parentElement), ring = s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0;
        out[k] = ring ? { px: parseFloat(s.outlineWidth), ratio: P.ratio(P.over(P.colour(s.outlineColor), b), b) } : { px: parseFloat(after.width) || 0, ratio: P.ratio(P.over(P.colour(after.backgroundColor), b), b) };
      }
      return out;
    }, Object.keys(kinds)));
  }
  const v = Object.entries(kinds), thin = v.reduce((a, b) => (b[1].px < a[1].px ? b : a)), pale = v.reduce((a, b) => (b[1].ratio < a[1].ratio ? b : a));
  return { kinds: v.length, thinnest_px: thin[1].px, thinnest: thin[0], weakest: Math.round(100 * pale[1].ratio) / 100, weakest_where: pale[0] };
}

// ============================================================================= shares b and c
async function shareViews(themes) {
  await section("views", "UI-01", async () => {
    Object.assign(R, { tabs: {}, contrast: {}, controls: {}, grids: {}, gallery_shots: [] });
    for (const th of themes) { for (const w of WINDOWS) R.tabs[`${th}|${w}`] = {}; R.contrast[th] = {}; R.controls[th] = { edges: 0, weak: [] }; R.grids[th] = { behind_words: 1 }; }
    await filled();
    const started = await ev(() => performance.timeOrigin), all = await tabsOf();
    for (const [key, id, tab] of all) {
      await windowSize(1920, 1080); await open(id, tab, 300);
      for (const th of themes) {
        await ev((t) => window.__rs.prefs.set({ theme: t }, { save: false }), th);
        for (const size of WINDOWS) {
          await windowSize(...size.split("x").map(Number)); await settle(110);
          let cut = await ev(() => window.__probe.cut());
          if (cut.length) { await sleep(500); cut = await ev(() => window.__probe.cut()); }                 // a plot that is still being drawn anew for this size
          R.tabs[`${th}|${size}`][key] = { cut: cut.slice(0, 6) };
          if (cut.length || args.pictures) await shot(`cut_${th}_${size}_${key.replace(/[^a-z0-9]+/gi, "_")}`);
        }
        await windowSize(W, TALL); await settle(200);
        const c = await ev(() => { const s = window.__sample(), P = window.__probe; return { s, edges: P.edges(), lines: P.lines() }; });
        R.contrast[th][key] = { samples: c.s.texts, worst_text: c.s.texts ? Math.round(1000 * c.s.worst_text) / 1000 : null, worst_text_where: c.s.worst_text_where, worst_line: c.s.lines ? Math.round(1000 * c.s.worst_line) / 1000 : null, worst_line_where: c.s.worst_line_where };
        const Q = R.controls[th];
        Q.edges += c.edges.length;
        for (const e of c.edges) if (!(e.ratio >= LINE[th])) { const s = `${key}: ${e.el} ${e.ratio.toFixed(2)}`; if (Q.weak.length < 40 && !Q.weak.includes(s)) Q.weak.push(s); }
        if (c.lines) R.grids[th].behind_words = Math.max(R.grids[th].behind_words, ...Object.values(c.lines));
      }
      await stray(key);
    }
    cov("UX-T1", "every theme is put on while the app runs, without loading the page again", await ev(() => performance.timeOrigin) === started && await ev(() => document.documentElement.dataset.theme) === themes[themes.length - 1]);
    await windowSize();
    const cut = Object.entries(R.tabs).flatMap(([v, t]) => Object.entries(t).filter(([, r]) => r.cut.length).map(([k, r]) => `${v} ${k}: ${r.cut[0]}`));
    cov("UI-01", "no tab has anything cut off in any of its windows", !cut.length, cut.slice(0, 12));
    const pale = themes.flatMap((th) => Object.entries(R.contrast[th]).filter(([, r]) => (r.samples && r.worst_text < TEXT[th]) || (r.worst_line !== null && r.worst_line < LINE[th])).map(([k, r]) => `${th} ${k}: ${r.worst_text} ${r.worst_text_where} / ${r.worst_line} ${r.worst_line_where}`));
    cov("UX-A1 UI-01", "the words and lines of every tab have the contrast of their theme", !pale.length, pale.slice(0, 12));
    cov("UX-A1", "every control has an edge that is seen", themes.every((th) => !R.controls[th].weak.length), themes.flatMap((th) => R.controls[th].weak.slice(0, 8)));
  });

  await section("marks", "UX-A2", async () => {
    R.controls = R.controls || {}; R.grids = R.grids || {}; R.gallery_shots = R.gallery_shots || [];
    if (!IN) await filled();
    for (const th of themes) {
      await windowSize(); await setPrefs({ theme: th });
      const Q = R.controls[th] = R.controls[th] || { edges: 0, weak: [] };
      Q.selected = await selections();
      cov("UI-01 UX-A1", `${th}: what is selected is told by a mark`, Object.values(Q.selected).every((x) => x.ratio >= 3), Q.selected);
      Q.focus = await focusRings();
      cov("UX-A2", `${th}: the focus ring is seen on every kind of control`, Q.focus.kinds >= 6 && Q.focus.thinnest_px >= (HIGH(th) ? 3 : 2) && Q.focus.weakest >= LINE[th], Q.focus);
      await open("flight", "Plots", 900);
      Object.assign(R.grids[th] = R.grids[th] || {}, await ev(() => {
        const P = window.__probe, at = document.querySelector("#fl-plot .fl-canvas, #fl-plot, .page:not([hidden]) .plot") || document.body, g = P.behind(at), on = (t) => P.ratio(P.over(P.token(t, at), g), g), names = [...Array(12).keys()].map((i) => `--plot-${i + 1}`).filter((t) => getComputedStyle(document.documentElement).getPropertyValue(t).trim());
        const r2 = (v) => Math.round(1000 * v) / 1000, curves = names.map((t) => [t, on(t)]).sort((a, b) => a[1] - b[1]);
        return { plot_grid: r2(on("--plot-grid")), weakest_curve: r2(curves[0][1]), weakest_curve_name: curves[0][0], curves: curves.length };
      }));
      const G = R.grids[th];
      both("UI-01", "plot_grid_soft", `${th}: the grid of a plot is behind its curves`, G.plot_grid >= 1.15 && G.plot_grid <= 2.5 && G.weakest_curve > G.plot_grid && G.weakest_curve >= LINE[th], G);
      for (const size of WINDOWS) { await windowSize(...size.split("x").map(Number)); await open("gallery", null, 350); await ev(() => { for (const s of document.querySelectorAll(".page:not([hidden]), .page:not([hidden]) .results-body")) s.scrollTop = 0; }); R.gallery_shots.push(await shot(`gallery_${th}_${size}`)); }
      const maps = await ev(() => { const el = document.querySelector("#g-cmap") || document.querySelector('[id^="g-cmap"]'); if (!el) return null; const P = window.__probe, sel = el.matches("select") ? el : el.querySelector("select, [role=combobox], [role=radiogroup]"), bar = (el.closest(".gallery-row, .field") || el).querySelector("canvas, .cmap-bar, [style*=gradient]"); return { choices: sel ? sel.querySelectorAll("option, [role=radio], [role=option]").length : 0, bar: !!bar && P.shown(bar) }; });
      cov("UX-T5", `${th}: the colour scales of a field can be chosen and seen`, !!maps && maps.choices >= 3 && maps.bar, maps);
    }
    await windowSize(); await setPrefs({ theme: "dark" });
  });
}

// ============================================================================= share d
async function shareWords() {
  const helpTab = (t) => open("help", t, 250);
  await filled();
  const all = await tabsOf();

  await section("words", "HLP-01", async () => {
    R.numbers = {}; R.f1 = {}; R.f1_text_min = F1_MIN;
    // the names of the reference cases and of the four accepted failures on the validation page, and the names of the exceptions in About, are names of things (N1)
    const allow = { "help/Validation": ".val-case, .val-known, [data-case], .val-table", "help/About": "[data-ex]" };
    for (const [key, id, tab] of all) {
      await open(id, tab, 350);
      const r = await ev(([a, min]) => { const f = window.__probe.fields(); return { n: window.__probe.numbers(a), fields: f.length, without: f.filter((x) => (x.text || "").trim().length < min).map((x) => `${x.el} | ${x.label}`) }; }, [allow[key] || "", F1_MIN]);
      R.numbers[key] = [...new Set(r.n)].slice(0, 12);
      R.f1[key] = { fields: r.fields, without: r.without.slice(0, 12) };
      await stray(key);
    }
    const n = Object.entries(R.numbers).filter(([, v]) => v.length), w = Object.entries(R.f1).filter(([, v]) => v.without.length);
    cov("HLP-01", "no tab speaks in the plan's numbers", !n.length, n.slice(0, 8));
    cov("UX-HE1", "F1 explains every field of every tab", !w.length, w.slice(0, 8));
    log(`  ${Object.values(R.f1).reduce((a, v) => a + v.fields, 0)} fields asked`);
  });

  await section("f1", "UX-HE1", async () => {
    await open("hybrid", null, 400);
    await ev(() => document.querySelector("#in-hybrid-pair, .page:not([hidden]) .input-col select, .page:not([hidden]) .input-col input").focus());
    await page.keyboard.press("F1");
    await waitFor(() => !!document.querySelector("#field-help .fh-text"));
    const t = await text("#field-help");
    both("UX-HE1 HLP-01", "f1_field", "F1 in a field says what it is", (await text("#field-help .fh-text")).length >= F1_MIN, t.slice(0, 200));
    await shot("f1");
    await click("#help-open-methods");
    const h = await waitFor(() => location.hash === "#/help" && /hybrid/i.test((document.querySelector(".page:not([hidden]) .results-body h2") || {}).textContent || "") && document.querySelectorAll(".help-eq .katex").length);
    both("UX-HE1 HLP-01", "f1_to_methods", "and leads on to the methods of the page", !!h);
    await open("flight", null, 300);
    await ev(() => { document.activeElement.blur(); document.getElementById("main").focus(); });
    await page.keyboard.press("F1");
    const n = await waitFor(() => { const e = document.querySelector("#field-help"); return e && e.dataset.field === "" && e.innerText; });
    both("UX-HE1", "f1_no_field", "without a field it says how to ask, and offers the guide of the page", !!n && /cursor/.test(n) && await exists("#help-open-guide"), n);
    await click("#help-open-guide");
    both("HLP-01", "guide_opens", "the guide of the page opens from there", !!await waitFor(() => location.hash === "#/help" && [...document.querySelectorAll(".page:not([hidden]) h2")].some((x) => x.getClientRects().length && x.textContent === "Flight")));
  });

  await section("guide", "HLP-01", async () => {
    R.guide = {};
    const pages = [...new Set(all.map((t) => t[1]))], title = await ev(async () => { const m = await import("/static/js/nav.js"); return Object.fromEntries(Object.entries(m.PAGES).map(([k, p]) => [k, p.title])); });
    const shown = (t) => waitFor((t) => { const w = document.querySelector(".guide-what"), h2 = [...document.querySelectorAll(".page:not([hidden]) h2")].find((x) => x.getClientRects().length); return location.hash === "#/help" && !!w && w.getClientRects().length > 0 && h2.textContent === t; }, t, 5000, 60);
    let head = 0;
    for (const id of pages) {
      const row = R.guide[id] = { shown: false, dead_links: [] };
      await open(id, null, 120);
      const button = await exists(".page:not([hidden]) .page-guide");
      if (button) { await click(".page:not([hidden]) .page-guide"); head++; } else await ev((id) => window.__rs.shell.pages.get("help").openGuide(id), id).catch(async () => { await helpTab("Guide"); await ev((id) => window.__help.openGuide(id), id); });
      if (!button) await open("help", null, 60);
      row.shown = !!await shown(title[id]);
      row.from_header = button;
      const links = await ev(() => { const at = document.querySelector(".guide-what").closest("div"); return { tabs: [...at.querySelectorAll("[data-tab]")].map((b) => b.dataset.tab), methods: [...at.querySelectorAll("[data-methods]")].map((b) => b.dataset.methods), tutorials: [...at.querySelectorAll("[data-tutorial]")].map((b) => b.dataset.tutorial), page: !!at.querySelector("#guide-open-page") }; });
      const again = async () => { await ev((id) => window.__help.openGuide(id), id); if (await ev(() => location.hash) !== "#/help") await open("help", "Guide", 0); await ev((id) => window.__help.openGuide(id), id); };
      const follow = async (sel, name, fn, arg) => { await click(sel); if (!await waitFor(fn, arg, 4000, 40)) row.dead_links.push(name); await again(); };
      if (links.page) await follow("#guide-open-page", "the page itself", (id) => location.hash === `#/${id}`, id);
      for (const t of links.tabs) await follow(`.guide-tabs [data-tab="${t}"]`, `tab ${t}`, ([id, t]) => location.hash === `#/${id}` && [...document.querySelectorAll('.page:not([hidden]) .subtab[aria-selected="true"], .settings-nav button[aria-current="true"]')].some((b) => b.textContent.trim() === t), [id, t]);
      for (const m of links.methods) await follow(`.guide-on [data-methods="${m}"]`, `methods ${m}`, (m) => window.__help.state.page === m && [...document.querySelectorAll(".help-range")].some((e) => e.getClientRects().length), m);
      for (const t of links.tutorials) await follow(`.guide-on [data-tutorial="${t}"]`, `tutorial ${t}`, (t) => { const e = document.getElementById(`tut-${t}`); return e && e.getClientRects().length > 0 && document.activeElement === e; }, t);
    }
    const bad = Object.entries(R.guide).filter(([, v]) => !v.shown || v.dead_links.length);
    both("HLP-01", "guide_links", "every guide opens and each of its links leads somewhere", !bad.length, bad);
    both("HLP-01", "guide_from_header", "each page has its guide in its header", head >= pages.length - 4, { head, of: pages.length, without: pages.filter((p) => !R.guide[p].from_header) });
    await open("flight", null, 200);
    await ev(() => document.querySelector('.nav-item[data-page="flight"]').dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: 60, clientY: 300 }))); await settle(200);
    const item = await ev(() => { const b = [...document.querySelectorAll(".menu-item")].find((x) => x.textContent.trim() === "Guide to this page"); if (b) b.click(); return !!b; });
    both("HLP-01", "guide_of_the_page", "and in the menu of its name in the side bar", item && !!await shown("Flight"));
    await open("home", null, 200);
    await page.keyboard.press("Control+k"); await sleep(300); await page.keyboard.type("guide monte", { delay: 15 }); await sleep(400);
    const hit = await text(".palette-item.active"); await page.keyboard.press("Enter");
    both("HLP-01", "guide_search", "the search finds the guide of a page", !!await shown("Monte Carlo"), hit);
  });

  await section("methods", "HLP-01", async () => {
    R.methods = {};
    for (const m of await ev(async () => (await (await fetch("/v1/help/index")).json()).methods.map((x) => x.module))) {
      await helpTab("Docs").catch(() => {});
      await ev(async (m) => { window.__help.frame.setTab(0); await window.__help.openPage(m); }, m); await settle(120);
      R.methods[m] = await ev(() => { const q = [...document.querySelectorAll(".help-eq")].filter((e) => e.getClientRects().length); return { drawn: q.filter((e) => e.querySelector(".katex") && !e.querySelector(".katex-error")).length, errors: q.filter((e) => e.querySelector(".katex-error") || !e.querySelector(".katex")).length }; });
      if (["hybrid", "test-data"].includes(m)) { both("HLP-01", `methods_${m.replace("-", "_")}`, `the methods page of ${m} is there with its equations`, R.methods[m].drawn > 0 && !R.methods[m].errors, R.methods[m]); await shot(`methods_${m}`); }
    }
    cov("HLP-01", "every equation is drawn", Object.values(R.methods).every((r) => r.drawn > 0 && !r.errors), R.methods);
  });

  await section("tutorials", "HLP-03", async () => {
    R.tutorials = {};
    const T = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "help", "tutorials.json"), "utf8")).tutorials;
    let opened = 0, went = 0, steps = 0;
    for (const t of T) {
      const row = R.tutorials[t.id] = { steps: 0, wrong: [] };
      await helpTab("Tutorials"); await waitFor((id) => !!document.getElementById(`tut-${id}`), t.id);
      row.steps = await ev((id) => document.querySelectorAll(`#tut-${id} .tut-steps li`).length, t.id);
      await click(`#tut-open-${t.example}`);
      await waitFor((n) => { const m = document.querySelector(".modal"); if (m) { const b = [...m.querySelectorAll("button")].find((x) => /discard|don.t save/i.test(x.textContent)); if (b) b.click(); } return false; }, null, 700, 200);
      const mine = JSON.parse(fs.readFileSync(path.join(ROOT, "examples", `${t.example}.rocketstudio`), "utf8")).project.name;
      const got = await waitFor((n) => (window.__rs.project.status || (window.__rs.project.project || {}).status || {}).name === n, mine, 8000);
      if (got) opened++; else row.wrong.push(`the example did not open (${mine})`);
      const solved = new Set();
      for (const [i, s] of t.steps.entries()) {
        steps++;
        await helpTab("Tutorials");
        await click(`#tut-${t.id} .tut-steps li:nth-child(${i + 1}) [data-page]`);
        if (await waitFor((p) => location.hash === `#/${p}` && !!document.querySelector(".page:not([hidden])"), s.page, 4000, 50)) went++; else row.wrong.push(`step ${i + 1} does not lead to ${s.page}`);
        // what the step names is on one of the page's tabs, some of it only once there is a result
        let missing = s.controls || [];
        const look = async () => {
          await waitFor((ids) => ids.every((x) => document.getElementById(x)), missing, 900);
          for (const tab of [null, ...all.filter((x) => x[1] === s.page && x[2]).map((x) => x[2])]) { if (!missing.length) return; if (tab) await open(s.page, tab, 350); missing = await ev((ids) => ids.filter((x) => !document.getElementById(x)), missing); }
        };
        await look();
        if (missing.length && !solved.has(s.page)) { solved.add(s.page); for (const m of await ev(async (p) => (await import("/static/js/nav.js")).PAGES[p].modules || [], s.page)) await solve(m, 120000); await open(s.page, null, 600); await look(); }
        if (missing.length) row.wrong.push(`step ${i + 1}: no ${missing.join(", ")} on ${s.page}`);
      }
    }
    both("HLP-03 SH-09", "tutorial_opens_example", "each tutorial opens its example", opened === T.length, R.tutorials);
    both("HLP-03", "tutorial_step_goes_to_page", "each step leads to the page it speaks of, and what it names is there", went === steps && Object.values(R.tutorials).every((r) => !r.wrong.length), R.tutorials);
  });

  await section("typed", "UX-A2", async () => {
    // [what is typed, metres or null when it must be refused]
    const CASES = [["6 in", 0.1524], ["75 mm", 0.075], ["0.25 ft", 0.0762], ["2 in + 5 mm", 0.0558], ["7.5 cm", 0.075], ["0.08 m", 0.08], ["3.5 in", 0.0889], ["90", 0.09], ["1e-1 m", 0.1], ["80mm", 0.08], ["3 1/2 in", null], ["5 kg", null], ["abc", null], ["", null]], wrong = [];
    await example("l1-generic-h"); await open("designer", "Side view", 900);
    await page.click('[role="treeitem"][data-type="trapezoid_fins"]'); await waitFor(() => !!document.querySelector("#rd-f-span_m"));
    const span = async () => { const d = JSON.parse((await api("GET", "/v1/project/document")).body.text).modules.design.inputs; let v = null; (function walk(n) { if (n && typeof n === "object") { if (n.type === "trapezoid_fins") v = n.span_m; else for (const x of Object.values(n)) walk(x); } })(d); return v && typeof v === "object" ? v.value : v; };
    let now = await span();
    for (const [t, si] of CASES) {
      const f = page.locator("#rd-f-span_m");
      await f.click(); await f.fill(t); await f.press("Enter"); await sleep(450);
      const got = await span(), bad = await f.getAttribute("aria-invalid") === "true";
      const ok = si === null ? bad && got === now : Math.abs(got - si) <= 1e-12 && !bad;
      if (!ok) wrong.push(`"${t}": ${got}${bad ? " refused" : ""}, not ${si === null ? "refused" : si}`);
      now = got;
      if (bad) { await f.press("Escape"); await sleep(120); }
    }
    R.typed = { cases: CASES.length, wrong };
    cov("UX-A2", "values with any unit typed into a field arrive in SI, and what cannot be read is refused", !wrong.length, wrong);
  });

  await section("faults", "UI-01", async () => {
    const F = R.faults = {}, put = (k, gone, found) => { F[k] = { gone: !!gone, found }; cov(k === "offline_note_version" ? "HLP-01" : "UI-01", `fault of 0.5.0 gone: ${k.replace(/_/g, " ")}`, gone, found); };
    await api("POST", "/v1/project/new", { name: "nothing yet" }); await refresh(); await open("designer", "Side view", 700);
    const off = await ev(() => { const b = [...document.querySelectorAll(".rd-pbtn")].find((x) => /unavailable|:/.test(x.getAttribute("aria-label") || "")); if (!b) return ""; b.focus(); return document.querySelector("#rd-pal-why").textContent; });
    await example("l1-generic-h"); await open("designer", "Side view", 800);
    const why = await ev(() => { document.getElementById("main").focus(); return document.querySelector("#rd-pal-why").textContent; });
    put("start_a_rocket_first", off.length > 5 && !/first/i.test(why), { before: off, after: why });
    await filled(); await setPrefs({ unit_system: "Imperial" }); await open("structures", "Safety checks", 1200);
    const sheet = await ev(() => { const s = [...document.querySelectorAll('.page:not([hidden]) .sheet')].find((x) => x.getClientRects().length) || document.querySelector(".page:not([hidden]) .results-body"); return s.innerText; });
    const si = [...sheet.matchAll(/-?\d[\d.,]*\s?(m\/s|kg|J|N|mm|m)(?![\w/²·])/g)].map((m) => m[0]).slice(0, 6), us = (sheet.match(/\d\s?(ft\/s|ft|lbf?|in|mph)\b/g) || []).length;
    put("us_units_on_checks", !si.length && us >= 3, { si, us });
    await setPrefs({ unit_system: "SI" }); await settle(400);
    const head = await ev(() => { const L = document.querySelector('.page:not([hidden]) .results-state'), b = [...document.querySelectorAll("#statusbar button, #statusbar [data-warnings], #statusbar .status-item")].map((x) => x.innerText).join(" | "); const s = [...document.querySelectorAll('.page:not([hidden]) .sheet')].find((x) => x.getClientRects().length); return { head: L.innerText, bar: b, missed: [...s.querySelectorAll(".badge.danger, .badge.warning")].filter((x) => x.getClientRects().length).map((x) => x.innerText) }; });
    const n = Number((/(\d+)\s*warning/i.exec(`${head.head} ${head.bar}`) || [])[1] || 0);
    put("header_counts_checks", head.missed.length === 0 || n >= head.missed.length, { n, missed: head.missed.length });
    await setPrefs({ font_size: "larger" }); await windowSize(1280, 720); await open("motor-library", null, 900);
    const cut = await ev(() => window.__probe.cut());
    put("largest_text", !cut.length && await ev(() => +getComputedStyle(document.documentElement).getPropertyValue("--fs-k") > 1), cut.slice(0, 4));
    await setPrefs({ font_size: "normal" }); await windowSize();
    await helpTab("About"); await sleep(400);
    const v = (await api("GET", "/v1/status")).body, app = (v.app || {}).version || await ev(() => (document.querySelector(".app-version") || {}).textContent.replace("v", ""));
    const about = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "help", "about.json"), "utf8")), told = [about.offline, about.exceptions_intro].join(" "), named = [...told.matchAll(/(?<![\d.])(\d+\.\d+\.\d+)(?![\d.]*\.?\d)/g)].map((m) => m[1]), page_ = await text(".page:not([hidden]) .results-body");
    put("offline_note_version", !named.filter((x) => x !== app).length && page_.includes(app), { named, app });
  });

  await section("keyboard", "UX-A2", async () => {
    R.keyboard = { tabs: {} };
    await filled();
    for (const [key, id, tab] of all) {
      await open(id, tab, 350);
      if (id === "reports") { await sleep(600); await waitFor(() => !document.querySelector(".rp-preview.busy") && !!document.querySelector("#rp-pages, #rp-pages-big")); await sleep(300); }          // its pages are drawn a moment later
      await ev(() => { for (const d of document.querySelectorAll(".page:not([hidden]) details")) d.open = true; });
      // a licence text is fetched when its part opens: count when every one is there and nothing more arrives
      await waitFor(() => ![...document.querySelectorAll(".page:not([hidden]) details.lic-item[open] .lic-body")].some((b) => !b.querySelector(".lic-text, .banner")), null, 60000);
      for (let k = 0, was = -1; k < 40; k++) { const now = await ev(() => document.querySelectorAll(".page:not([hidden]) [tabindex='0'], .page:not([hidden]) button").length); if (now === was) break; was = now; await sleep(300); }
      // reached = the element, or one with the same stable key: a part that is drawn anew makes new elements (as T30's walk)
      const n = await ev(() => { window.__seen = new Set(); window.__keys = new Set(); window.__key = (e) => `${e.tagName}|${e.id || ""}|${e.getAttribute("aria-label") || ""}|${(e.textContent || "").trim().slice(0, 40)}`.replace(/just now|\d+ (s|min|h|d) ago/g, "ago");
        const see = () => { const a = document.activeElement; if (!a || a === document.body) return; window.__seen.add(a); window.__keys.add(window.__key(a)); }; if (window.__see) document.removeEventListener("focusin", window.__see, true); window.__see = see; document.addEventListener("focusin", see, true);
        const pg = document.querySelector(".page:not([hidden])"), f = [...pg.querySelectorAll("a[href], button:not([disabled]):not([tabindex='-1']), input:not([disabled]):not([hidden]):not([tabindex='-1']), select:not([disabled]), textarea, [tabindex='0']")].find((e) => e.getClientRects().length); if (f) { f.focus(); see(); }
        return [...document.querySelectorAll("a[href], button, input, select, textarea, [tabindex='0'], summary")].filter((e) => e.tabIndex >= 0 && e.getClientRects().length && !e.disabled).length; });
      for (let i = 0; i < n + 30; i += 10) { for (let k = 0; k < 10; k++) await page.keyboard.press("Tab"); if (i > n && await ev(() => false)) break; }
      R.keyboard.tabs[key] = await ev(() => { const pg = document.querySelector(".page:not([hidden])"), vis = (e) => { const b = e.getBoundingClientRect(), s = getComputedStyle(e); return b.width > 0 && b.height > 0 && s.visibility !== "hidden" && !e.closest("[hidden], [inert]"); };
        const all = [...pg.querySelectorAll("a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex='-1'])")].filter(vis).filter((e) => e.tabIndex >= 0)
          .filter((e, _, l) => e.type !== "radio" || e === (l.find((x) => x.type === "radio" && x.name === e.name && x.checked) || l.find((x) => x.type === "radio" && x.name === e.name)));
        const missed = all.filter((e) => !window.__seen.has(e) && !window.__keys.has(window.__key(e))); return { focusable: all.length, reached: all.length - missed.length, missed: missed.slice(0, 5).map((e) => window.__key(e)) }; });
      if (await exists(".modal")) await page.keyboard.press("Escape");
    }
    const bad = Object.entries(R.keyboard.tabs).filter(([, c]) => !c.focusable || c.reached !== c.focusable);
    cov("UX-A2", "every control of every tab is reached with Tab", !bad.length, bad.slice(0, 8));
  });

  await section("walk", "UX-A2", async () => {
    R.walk = {};
    for (const th of THEMES) {
      await setPrefs({ theme: th });
      await api("POST", "/v1/project/new", { name: "before the walkthrough" }); await refresh();
      await open("home", null, 300); await ev(() => window.__home && window.__home.reload()); await waitFor(() => !!document.getElementById("home-ex-knsb-dual-deploy"));
      await park(); await sleep(400);
      await ev(() => window.__rsWalk.start());
      const key = (k) => page.keyboard.press(k), palette = async (t) => { await key("Control+k"); await sleep(350); await page.keyboard.type(t, { delay: 15 }); await sleep(300); await key("Enter"); await sleep(800); }, step = (s, ms) => waitFor((s) => window.__rsWalk.state().steps_done.includes(s), s, ms, 250);
      await ev(() => { const m = document.getElementById("main"); if (document.activeElement) document.activeElement.blur(); m.focus(); });
      for (let i = 0; i < 300 && await ev(() => document.activeElement && document.activeElement.id) !== "home-ex-knsb-dual-deploy"; i++) await key("Tab");
      await key("Enter"); await step("open_example", 20000); await waitFor(() => location.hash === "#/solid", null, 10000); await sleep(800);
      await key("Control+Enter"); await step("solve_motor", 300000);
      await palette("Rocket Designer"); await step("design", 20000);
      await palette("Go to Flight"); await key("Control+Enter"); await step("flight", 300000);
      await palette("Reports"); await sleep(900); await key("Control+Enter"); await step("pdf", 180000);
      const s = await ev(() => window.__rsWalk.stop());
      R.walk[th] = { pointer_events: s.pointer_events, key_events: s.key_events, steps_done: s.steps_done, pdf_exported: !!s.pdf };
      cov("UX-A2 UI-01", `${th}: example, motor, design, flight and PDF with the keyboard only`, s.pointer_events === 0 && s.steps_done.length === 5 && !!s.pdf, { ...R.walk[th], detail: s.pointer_detail });
    }
  });

  await section("stale", "UI-01", async () => {
    R.stale = {};
    const some = ["flight", "mc", "structures"];
    let throat = 0;
    await filled();
    const inputs = JSON.parse((await api("GET", "/v1/project/document")).body.text).modules, solid = inputs.solid.inputs, mc = inputs.mc.inputs || {};
    await api("POST", "/v1/project/inputs", { module: "mc", inputs: { ...mc, runs: Math.min(mc.runs || 30, 30) } });
    for (const m of some) await solve(m);
    for (const th of THEMES) {
      await setPrefs({ theme: th });
      const row = R.stale[th] = {}, pick = (s) => Object.fromEntries(some.map((m) => [m, s[m]]));
      throat++;
      const next = JSON.parse(JSON.stringify(solid)), field = "nozzle" in next && next.nozzle && "throat_diameter_m" in next.nozzle ? next.nozzle : next;
      const k = Object.keys(field).find((x) => /throat.*_m$|^throat_d/.test(x));
      if (!k) throw new Error(`no throat among ${Object.keys(next).join(", ")}`);
      const at = field[k], v = typeof at === "object" ? at.value : at, w = v * (1 + 0.01 * throat);
      field[k] = typeof at === "object" ? { ...at, value: w } : w;
      await api("POST", "/v1/project/inputs", { module: "solid", inputs: next }); await refresh(); await open("flight", "Summary", 500);
      row.after_change = pick(await statusOf());
      const words = await text('.page:not([hidden]) .state-badges'), dot = await ev(() => document.querySelector('.nav-item[data-page="flight"]').getAttribute("aria-label") || document.querySelector('.nav-item[data-page="flight"]').innerText + [...document.querySelectorAll('.nav-item[data-page="flight"] [aria-label]')].map((x) => x.getAttribute("aria-label")).join(" "));
      row.words = `${words.replace(/\n/g, " ")} / ${dot}`;
      row.words_shown = /stale|out of date|outdated/i.test(words) && /stale|out of date|outdated/i.test(dot);
      if (th === "hc-dark") await shot("stale_hc-dark");
      for (const m of some) await solve(m);
      row.after_solve = pick(await statusOf());
      cov("UI-01", `${th}: a changed throat makes flight, Monte Carlo and structures stale, in words; solved again they are not`, some.every((m) => row.after_change[m] === "stale" && row.after_solve[m] === "solved") && row.words_shown, row);
    }
    await setPrefs({ theme: "dark" });
  });
}

/** The cursor of Windows away from the window: a page that changes under it gets pointer events nobody made (T18). */
async function park() {
  await page.mouse.move(-20, -20);          // the pointer of the clicks before: at rest over the window it is told of everything that changes under it
  if (!WIN) return;
  try { execFileSync("powershell", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path.join(__dirname, "..", "t18", "park_cursor.ps1"), "-ProcessName", "rocketstudio"], { stdio: "ignore", timeout: 20000, windowsHide: true }); } catch (_) { /* the count shows it */ }
}

// ============================================================================= share e
async function shareSpeed() {
  const nav = (id) => ev(async (id) => {
    if (location.hash === `#/${id}`) return null;
    const t0 = performance.now(), shown = new Promise((r) => addEventListener("rs:pageshown", (e) => r(e.detail && e.detail.ms), { once: true }));
    location.hash = `#/${id}`;
    const m = await Promise.race([shown, new Promise((r) => setTimeout(() => r(null), 4000))]);
    return m == null ? performance.now() - t0 : m;
  }, id);
  const tab = (id, name) => ev(async ([id, name]) => {
    const pg = window.__rs.shell.pages.get(id), t0 = performance.now();
    if (id === "settings") pg.show(name); else pg.frame.setTab([...pg.frame.tabsEl.children].findIndex((b) => b.textContent === name));
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    return performance.now() - t0;
  }, [id, name]);

  await section("switch", "UX-PF1", async () => {
    const P = R.page_switch = {}, r1 = (v) => Math.round(10 * v) / 10;
    await restart(); await filled(); await open("home", null, 1500);
    const all = await tabsOf(), pages = [...new Set(all.map((t) => t[1]))];
    for (let round = 0; round < 6; round++) {
      for (const id of pages) {
        const tabs = all.filter((t) => t[1] === id);
        await nav(id === "home" ? "settings" : "home"); await sleep(round ? 60 : 250);
        const ms = await nav(id);
        if (tabs[0][2]) await tab(id, tabs[0][2]);
        await sleep(round ? 60 : 500);
        for (const [i, [key, , t]] of tabs.entries()) {
          const v = i === 0 ? ms : await tab(id, t);
          if (i) await sleep(round ? 60 : 400);
          if (round === 0) P[key] = { first_ms: r1(v), later_ms: [] }; else P[key].later_ms.push(r1(v));
        }
      }
    }
    const slow = Object.entries(P).map(([k, v]) => [k, Math.max(v.first_ms, ...v.later_ms), v]).sort((a, b) => b[1] - a[1]);
    cov("UX-PF1", "every page and tab opens within 150 ms, the first time and later", slow[0][1] < 150, slow.filter((s) => s[1] >= 150).slice(0, 12));
    log(`  slowest: ${slow.slice(0, 5).map(([k, v]) => `${k} ${v} ms`).join(", ")}`);
  });

  await section("typing", "UX-PF1", async () => {
    const S = R.speed = R.speed || {};
    await example("l1-generic-h"); await open("designer", "Side view", 1200);
    await page.click('[role="treeitem"][data-type="trapezoid_fins"]'); await waitFor(() => !!document.querySelector("#rd-f-span_m")); await sleep(500);
    // from the key to the next picture on the screen with the letter in the field; the numbers in the strip under it follow
    await page.click("#rd-f-span_m"); await page.keyboard.press("Control+A"); await sleep(250);
    await ev(() => { window.__typed = []; document.addEventListener("keydown", (e) => { if (e.target.id !== "rd-f-span_m") return; const t = e.timeStamp; requestAnimationFrame(() => { const c = new MessageChannel(); c.port1.onmessage = () => window.__typed.push(performance.now() - t); c.port2.postMessage(0); }); }, true); });
    for (const k of "0.0812 m") { await page.keyboard.press(k === " " ? "Space" : k); await sleep(130); }
    for (let i = 0; i < 6; i++) { await page.keyboard.press("Backspace"); await sleep(130); }
    for (const k of "7 mm") { await page.keyboard.press(k === " " ? "Space" : k); await sleep(130); }
    S.typing_ms = (await ev(() => window.__typed)).map((v) => Math.round(10 * v) / 10);
    await page.keyboard.press("Escape");
    cov("UX-PF1", "a typed key is on the screen within 50 ms", S.typing_ms.length >= 10 && Math.max(...S.typing_ms) < 50, S.typing_ms);
  });

  await section("drawing", "UX-PF1", async () => {
    const S = R.speed = R.speed || {}, r1 = (v) => Math.round(10 * v) / 10;
    await filled(); await api("POST", "/v1/project/new", { name: "200 parts" }); await api("POST", "/v1/project/settings", { mode: "full" });
    const put = await api("POST", "/v1/project/inputs", { module: "design", inputs: IN.big }); if (put.status !== 200) throw new Error(`design: ${JSON.stringify(put.body).slice(0, 200)}`);
    await refresh(); await open("designer", "Side view", 2500);                 // the rocket that T24 measured on the laptop
    const b2 = await ev(() => window.__designer.bench(3, true));
    S.view_2d = { fps: r1(b2.fps), parts: b2.components, paced_fps: r1(b2.raf_fps), frames_differ: b2.frames_differ };
    await open("designer", "3D view", 900);
    if (!await waitFor(() => { const v = window.__designer.view3; return v && v.V.scene && v.V.scene.parts.length >= 200 && v.V.groups.length > 0 && !v.failed(); }, null, 40000)) throw new Error(`no 3-D picture: ${await ev(() => window.__designer.view3 && window.__designer.view3.failed())}`);
    await sleep(800);
    // the page's own frames, each waited for until the graphics unit has finished it, as in the side view: what the drawing takes, not what the screen shows
    const b3 = await ev(async () => {
      const v = window.__designer.view3, b = await v.bench(3);
      return { ...(await v.bench(3, true)), parts: v.V.scene.parts.length, paced_fps: b.fps, work_ms: b.work_ms, draw_calls: b.draw_calls, triangles: b.triangles };
    });
    b3.size = [b3.width, b3.height];
    S.view_3d = { fps: r1(b3.fps), parts: b3.parts, paced_fps: r1(b3.paced_fps), work_ms: r1(b3.work_ms), frames_differ: b3.frames_differ > 0, draw_calls: b3.draw_calls, triangles: b3.triangles, size: b3.size, renderer: b3.renderer };
    S.renderer = b3.renderer;
    await filled(); await open("flight", "Plots", 1200);
    const bp = await ev(() => window.__flight.benchPlot(10000, 90));
    S.plot = { fps: r1(bp.fps), points: bp.points };
    // the landing map of the Monte Carlo with 5,000 landing points, drawn anew for every picture
    await open("monte-carlo", null, 900);
    S.scatter = await ev(async () => {
      const { groundView } = await import("/static/js/pages/flight_draw.js"), pts = Array.from({ length: 5000 }, (_, i) => [250 * Math.sin(i * 1.7) * Math.cos(i * 0.31), 250 * Math.cos(i * 2.3) * Math.sin(i * 0.17)]);
      const o = { ground: { extent_m: 300, ring_step_m: 100 }, points: pts, ellipses: [] }, box = groundView({ id: "t32-map", result: null, height: 470, overlay: o, label: "5,000 landing points" });
      document.querySelector(".page:not([hidden]) .results-body").prepend(box);
      await new Promise((r) => setTimeout(r, 300));
      const c = box.querySelector("canvas"), g = c.getContext("2d"), t0 = performance.now(); let n = 0;
      while (performance.now() - t0 < 3000) { o.ground = { extent_m: 300 + 60 * Math.sin(n / 9), ring_step_m: 100 }; box.repaint(); g.getImageData(n % 50, 5, 1, 1); n++; await new Promise((r) => requestAnimationFrame(r)); }
      const seen = new Set(); { const d = g.getImageData(0, 0, c.width, c.height).data; for (let i = 0; i < d.length; i += 4) seen.add((d[i] << 16) | (d[i + 1] << 8) | d[i + 2]); }
      const fps = n / ((performance.now() - t0) / 1000); box.remove();
      return { fps, points: pts.length, colours: seen.size, width: c.width };
    });
    S.scatter.fps = r1(S.scatter.fps);
    // a flow field 1,280 points wide: other values for every picture, as a sudden start plays them
    await windowSize(1920, 1080); await open("flowfield", "Field", 2500);
    S.flow = await ev(async () => {
      const v = window.__rs.shell.pages.get("flowfield").test.view, el = v.el, was = el.style.cssText, columns = 150, rows = 40, wall = (x) => (x < 1 ? 1 - 0.6 * Math.sin(Math.PI * x / 2) ** 2 : 0.4 + 0.25 * (x - 1)), nodes = new Float32Array(2 * (columns + 1) * (rows + 1));
      for (let j = 0; j <= rows; j++) for (let i = 0; i <= columns; i++) { const x = 4 * i / columns, n = 2 * (j * (columns + 1) + i); nodes[n] = 0.05 * x; nodes[n + 1] = 0.05 * wall(x) * j / rows; }
      const m = { columns, rows, nodes, there: new Uint8Array(columns * rows).fill(1), wall_row: rows, exit_column: columns };              // a nozzle on the page's draft mesh, 6,000 cells: twice and three times what verify_T31 C2 plays
      for (let e = el; e && e !== document.body; e = e.parentElement) if (e.hidden) { e.hidden = false; }
      v.setMesh(m);
      el.style.cssText = "position:fixed;left:0;top:0;width:1344px;height:690px;z-index:99";
      const n = m.columns * m.rows, frames = [...Array(12).keys()].map((q) => Float32Array.from({ length: n }, (_, k) => 1 + Math.sin((k % m.columns) / 9 + q / 2) * Math.cos(Math.floor(k / m.columns) / 7)));
      v.setColours("viridis", false); v.setValues(frames[0], false); v.set({ range: [0, 2] });
      for (let i = 0; i < 60 && !v.painter; i++) await new Promise((r) => setTimeout(r, 50));
      if (!v.painter) { el.style.cssText = was; return { fps: 0, why: v.broken || "no picture" }; }
      await new Promise((r) => setTimeout(r, 400));
      const gl = v.painter.gl, px = new Uint8Array(4), seen = new Set(), t0 = performance.now(); let k = 0;
      while (performance.now() - t0 < 3000) {
        v.painter.field(frames[k % 12], false); v.paint();
        gl.readPixels(gl.drawingBufferWidth >> 1, gl.drawingBufferHeight * 0.52 | 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); seen.add(px.join());        // the graphics unit has finished this picture
        k++; await new Promise((r) => requestAnimationFrame(r));
      }
      const fps = k / ((performance.now() - t0) / 1000), box = v.state.box;
      el.style.cssText = was; v.redraw();
      return { fps, width: box[2], height: box[3], cells: n, different: seen.size };
    });
    S.flow.fps = r1(S.flow.fps);
    log(`  side view ${S.view_2d.fps}, 3-D ${S.view_3d.fps} (on the screen ${S.view_3d.paced_fps}), plot ${S.plot.fps}, landing points ${S.scatter.fps}, flow ${S.flow.fps} a second; ${S.renderer}`);
    await windowSize();
    cov("UX-PF1", "side view with 200 parts: 60 pictures a second or more", S.view_2d.fps >= 60 && S.view_2d.parts >= 200 && S.view_2d.frames_differ, S.view_2d);
    // how many pictures a graphics card makes of the 3-D view cannot be told without one: verify_T32 C7 sets the work of this picture (draw calls, triangles) beside the one the laptop's was measured with
    const soft = /swiftshader|basic render|llvmpipe|warp/i.test(S.renderer);
    cov("UX-PF1", `3-D view with 200 parts: ${soft ? "it turns, also without a graphics card" : "60 pictures a second or more"}`, S.view_3d.parts >= 200 && S.view_3d.frames_differ && (soft ? S.view_3d.fps >= 10 : S.view_3d.fps >= 60), S.view_3d);
    cov("UX-PF1", "plots, landing points and flow field: 30 pictures a second or more", S.plot.fps >= 30 && S.scatter.fps >= 30 && S.flow.fps >= 30, { p: S.plot, s: S.scatter, f: S.flow });
  });
}

// ============================================================================= the run
(async () => {
  let code = 0;
  try {
    if (!USER) throw new Error("--user DIR or $ROCKETSTUDIO_USER_DATA is needed: the run stores and forgets settings there");
    fs.mkdirSync(USER, { recursive: true });
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    await start();
    await ({ a: shareA, b: () => shareViews(["dark", "light"]), c: () => shareViews(["hc-dark", "hc-light"]), d: shareWords, e: shareSpeed }[SHARE])();
    save();
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T32 ${SHARE}: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors.length} console errors, ${R.stray_words.length} stray words, ${R.external_requests} external requests; ${Object.values(R.seconds).reduce((a, b) => a + b, 0).toFixed(0)} s`);
    for (const e of R.console_errors.slice(0, 10)) log(`  console: ${e.slice(0, 300)}`);
    for (const e of R.stray_words.slice(0, 10)) log(`  stray: ${e}`);
  } catch (e) {
    console.error(`e2e_T32: could not run: ${homeOut(String(e.stack || e))}`);
    fs.mkdirSync(path.dirname(FILE), { recursive: true });
    fs.writeFileSync(FILE, JSON.stringify({ ...R, error: homeOut(String(e.message || e)).slice(0, 500) }, null, 1) + "\n");
    code = 2;
  }
  try { if (args.cdp) await Promise.race([stop(), sleep(20000)]); else { if (server) server.kill(); if (browser) await Promise.race([browser.close(), sleep(10000)]); } } catch (_) { /* it ends with this script */ }
  process.exit(code);
})();
