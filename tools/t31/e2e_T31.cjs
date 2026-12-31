#!/usr/bin/env node
// e2e_T31.cjs - T31 page run: the Explorer's Runs and Correlogram tabs (UX-EX1, UX-EX2; EXP-01, EXP-02, EXP-03), the launch replay (UX-F5, FLT-12, UX-X2), video of the replay, the burnback and a sudden start
// (RPT-03, CFD-09), the playback of a sudden start (UX-CF5): every feature through the page itself, the replay's state and scale, its clock, the playing speed, canvases that rest, first and later visits, three window
// sizes, contrast in four themes (T18's sampler), the keyboard walk, 0 console errors, 0 external requests. Built like T30's (tools/t30/e2e_T30.cjs).
// Playwright over CDP into the installed app's WebView2 window (source "webview2", "github-windows-webview2"), or a Chromium against the development sidecar (source "chrome-cloud", "chrome-github").
// Writes <out>/ui.json (verify_T31 L1, L3, L5, C1 to C3, P1 to P5), screenshots in <out>/ui, and in <out>/video the videos and pictures that the page saved with some of the pictures it had drawn, which
// tools/t31/videos.py compares (F1 to F3). It works in the sidecar's own history: run it with a data folder of its own.
//
// Usage
//   node e2e_T31.cjs --cdp 9333 --out results/T31 --source webview2 --hash H
//   node e2e_T31.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--hash H] [--only section,section] [--ui FILE]
// Sections: empty runs inspector correlogram replay cameras state said video cancel burn noencoder flow flowvideo | switch clock playback canvases | windows contrast keyboard.
// Exit 0 when the run finished (verify_T31 judges), 2 when it could not run.
"use strict";
const crypto = require("crypto");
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
const OUT = path.resolve(args.out || "results/T31");
// the launcher of the installed app (tools/t6/launch_T6.ps1) passes no other arguments: what it leaves out comes from the environment and from `run_T31.py e2edata`
const given = (name) => { try { return JSON.parse(fs.readFileSync(path.join(OUT, "logs", "e2e_inputs.json"), "utf8"))[name]; } catch (_) { return undefined; } };
args.only = args.only || process.env.ROCKET_T31_SECTIONS; args.ui = args.ui || process.env.ROCKET_T31_UI; args.hash = args.hash || given("code_hash");
const VIDEO = path.join(OUT, "video");
const ROOT = path.resolve(__dirname, "..", "..");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// verify_T31 NEW_TABS and WINDOWS: [key, page, tab]
const NEW_TABS = [["explorer/Runs", "explorer", "Runs"], ["explorer/Correlogram", "explorer", "Correlogram"], ["flight/Replay", "flight", "Replay"], ["solid/Burnback", "solid", "Burnback"], ["flowfield/Field", "flowfield", "Field"]];
const WINDOWS = ["1280x720", "1536x864", "1920x1080"];
const T31_IDS = ["EXP-01", "EXP-02", "EXP-03", "UX-EX1", "UX-EX2", "FLT-12", "UX-F5", "RPT-03", "CFD-09", "UX-CF5", "UX-X2"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T31 P3 says "as T18")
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

async function run(page) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, code_hash: args.hash || "", date: new Date().toISOString(), ids: {}, features: {}, page_switch: {}, contrast: {}, keyboard: { tabs: {} }, screenshots: [], notes: [] };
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
  const shot = async (name) => { const f = `T31_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); };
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
  /** The window's size in CSS pixels, and how many of the screen's pixels stand for one; windowSize(0) gives back the window as it was. */
  const windowSize = async (w, h, scale = 0) => { if (!args.cdp && !scale) { await cdp.send("Emulation.clearDeviceMetricsOverride"); await page.setViewportSize({ width: w || W, height: h || H }); } else if (w) await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: scale, mobile: false }); else await cdp.send("Emulation.clearDeviceMetricsOverride"); await settle(500); };

  // ---------------------------------------------------------------- what the sections use
  await ready();
  fs.mkdirSync(VIDEO, { recursive: true });
  const near = (a, b, tol = 1e-9) => Number.isFinite(a) && Number.isFinite(b) && Math.abs(a - b) <= tol * Math.max(Math.abs(a), Math.abs(b), 1e-300);
  /** Calls a page's own hook: rp the launch replay, ex the Explorer, burn the burnback, flow the flow field. */
  const on = (hook) => (fn, arg) => ev(`(async () => (${fn})(${hook}, ${JSON.stringify(arg ?? null)}))()`);
  const rp = on("window.__flight.replay"), ex = on("window.__explorer"), burn = on('window.__rs.shell.pages.get("solid").test.burnback'), flow = on('window.__rs.shell.pages.get("flowfield").test');
  const mod = async (m) => (await api("GET", `/v1/project/module/${m}`)).body;
  const put = async (m, body) => { const r = await api("POST", "/v1/project/inputs", { module: m, ...body }); if (r.status !== 200) throw new Error(`inputs ${m}: ${JSON.stringify(r.body).slice(0, 200)}`); };
  const solve = async (m, { may_fail = false } = {}) => {
    const r = await api("POST", "/v1/project/solve", { module: m });
    if (r.status >= 300) throw new Error(`solve ${m}: ${JSON.stringify(r.body).slice(0, 200)}`);
    await waitFor(async (id) => { const v = await (await fetch(`/v1/jobs/${id}`)).json(); return ["done", "failed", "cancelled"].includes(v.state); }, r.body.job_id, 240000, 150);
    const v = await mod(m); if (!may_fail && v.status !== "solved") throw new Error(`${m} is ${v.status}: ${JSON.stringify(v.why || (v.result || {}).error || "").slice(0, 200)}`);
    await refresh(); return v;
  };
  let opened = null;
  const openPath = async (p) => { opened = null; const r = await api("POST", "/v1/project/open", { path: p, discard: true }); if (r.status !== 200) throw new Error(`open: ${JSON.stringify(r.body).slice(0, 200)}`); await refresh(); await settle(500); };
  const example = async (n) => { opened = null; const r = await api("POST", "/v1/project/open", { text: fs.readFileSync(path.join(ROOT, "examples", `${n}.rocketstudio`), "utf8"), filename: `${n}.rocketstudio`, discard: true }); if (r.status !== 200) throw new Error(`open: ${JSON.stringify(r.body).slice(0, 200)}`); await refresh(); await settle(400); };
  const flown = async (n) => { if (opened === n) return; await example(n); await solve("flight"); opened = n; };
  const changed = async (type, set) => { const d = (await mod("design")).inputs; let hit = false; const walk = (c) => { for (const x of c.children || []) { if (!hit && x.type === type) { Object.assign(x, set); hit = true; } walk(x); } }; walk(d.rocket); if (!hit) throw new Error(`no ${type}`); await put("design", { inputs: d }); };
  const fins = (span_m) => changed("trapezoid_fins", { span_m });
  const runs = async (q = "") => (await api("GET", `/v1/explorer/runs${q}`)).body;
  /** A history to look through: a rocket with its own motor, another with 14 different fins, one flight that fails. */
  let filled = false;
  const SPANS = [0.05, 0.053, 0.056, 0.059, 0.062, 0.065, 0.068, 0.071, 0.074, 0.077, 0.08, 0.083, 0.086, 0.089];
  const history = async () => {
    if (filled) return;
    await flown("knsb-dual-deploy"); await example("l1-generic-h");
    const span0 = (await mod("design")).inputs; for (const s of SPANS) { await fins(s); await solve("flight"); }
    await changed("mass_component", { mass_kg: 60 }); await solve("flight", { may_fail: true }); await put("design", { inputs: span0 });
    for (let i = 0; i < 40 && (await runs()).total <= 56; i++) { await fins(0.0501 + 0.0001 * i); await solve("design"); }
    await fins(0.09); await refresh(); filled = true; opened = null; log(`history: ${(await runs()).total} runs`);
  };
  /** One project with everything the new tabs show: a flight, an own motor and a small sudden start worked out by the processor. */
  let whole = null;
  const everything = async () => {
    if (opened === "everything") return;
    if (whole) { await openPath(whole); opened = "everything"; return; }
    await history(); await flown("knsb-dual-deploy");
    await put("nozzle", { inputs: (await api("GET", "/v1/nozzle/defaults")).body.standalone }); await solve("nozzle"); await api("POST", "/v1/cfd/create", {});
    await put("cfd", { set: { mesh: "custom", cells: 2000, max_iterations: 100000, start: "sudden", t_end_s: 8e-5 } }); await solve("cfd");
    const p = path.join(os.tmpdir(), `t31_everything_${process.pid}.rocketstudio`), r = await api("POST", "/v1/project/save", { path: p }); if (r.status === 200) whole = p; else log(`  save: ${JSON.stringify(r.body).slice(0, 200)}`);
    await refresh(); await settle(600); opened = "everything";
  };
  const replayTab = async (ms = 900) => { await openTab("flight", "Replay", ms); const ok = await waitFor(() => { const r = window.__flight.replay; return !!(r.S.R && r.S.shown && r.S.H && (!r.S.doc.refly || r.S.doc.attitude || !r.S.job)); }, null, 60000); if (!ok) throw new Error("the replay did not open"); await settle(300); };
  const seek = (t) => rp((r, t) => { r.player.pause(); r.player.seek(t); r.draw(); return r.S.shown.st.t; }, t);
  /** A number for what a canvas shows: two pictures that differ give two numbers. */
  const picture = (sel) => ev((s) => { const c = document.querySelector(s); if (!c || !c.width) return null; const o = document.createElement("canvas"); o.width = 240; o.height = 135; const g = o.getContext("2d", { willReadFrequently: true }); g.drawImage(c, 0, 0, 240, 135); const d = g.getImageData(0, 0, 240, 135).data; let a = 7; const q = new Set(); for (let i = 0; i < d.length; i += 4) { const v = d[i] * 65536 + d[i + 1] * 256 + d[i + 2]; a = (a * 31 + v) >>> 0; q.add(v); } return { hash: a, colours: q.size }; }, sel);
  /** The same for what stands in the window: a canvas of the graphics card keeps nothing to read back. */
  const seenIn = async (sel) => { const b = await ev((s) => { const e = document.querySelector(s); e.scrollIntoView({ block: "center" }); const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, width: r.width, height: r.height }; }, sel); await settle(150); return crypto.createHash("sha1").update(await page.screenshot({ clip: b })).digest("hex"); };
  const key = async (k, sel) => { if (sel) await ev((s) => document.querySelector(s).focus(), sel); await page.keyboard.press(k); await settle(200); };
  const answer = async (route, act, ms = 60000) => { const wait = page.waitForResponse((r) => r.url().includes(route) && r.request().method() === "POST", { timeout: ms }); await act(); const r = await wait; return { status: r.status(), body: await r.json().catch(() => null) }; };
  const inputsOf = async () => JSON.stringify((await mod("design")).inputs);
  const undoSteps = async () => (await api("GET", "/v1/project/status")).body.undo;

  R.webview = await ev(async () => { try { const v = await navigator.userAgentData.getHighEntropyValues(["fullVersionList"]); return v.fullVersionList.filter((b) => !/not.?a/i.test(b.brand)).map((b) => `${b.brand} ${b.version}`).join(", "); } catch (_) { return navigator.userAgent; } });

  // ---------------------------------------------------------------- the Explorer (EXP-01, EXP-02, EXP-03, UX-EX1, UX-EX2)
  await section("empty", "UX-EX1", async () => {
    const n = (await runs()).count; if (n) throw new Error(`this data folder has ${n} runs already: the page run needs one of its own`);
    await openTab("explorer", "Runs", 900); await shot("runs_empty");
    const a = await text("#ex-empty"); await click("#ex-empty button"); const at = await ev(() => location.hash);
    await openTab("explorer", "Correlogram", 900); const b = await text("#cg-empty"); await tab("explorer", "Runs");
    both("UX-EX1 EXP-01", "empty_history", "an empty history says what will be here, with a way to the first run", /No runs yet/.test(a) && at === "#/flight" && /No runs to compare yet/.test(b), { a, at, b });
  });

  const shownRows = () => ev(() => [...document.querySelectorAll("#ex-table tbody tr")].map((r) => ({ id: +r.dataset.run, module: r.dataset.module, status: r.dataset.status, text: r.innerText.replace(/\s+/g, " ") })));
  const same = (rows, t) => rows.length === t.rows.length && rows.every((r, i) => r.id === t.rows[i].id);
  const clearFilter = async () => { await ex((x) => x.filter.set({ q: "", module: "", status: "", project: "", tag: "" })); await settle(500); };
  await section("runs", "UX-EX1", async () => {
    await history(); await example("l1-generic-h"); await openTab("explorer", "Runs", 900); await clearFilter();
    const t = await runs("?limit=50"), rows = await shownRows();
    // every number in the table is the stored one, as the engine lists it (parts.py compares those with the stored results)
    const cells = await ev(() => [...document.querySelectorAll("#ex-table tbody tr")].map((r) => [...r.querySelectorAll(".ex-fact")].map((f) => { const n = f.querySelector("[data-si]"); return [f.dataset.column, n && n.dataset.si !== "" ? Number(n.dataset.si) : null]; })));
    const wrong = []; let numbers = 0;
    t.rows.forEach((r, i) => { const list = r.error ? r.inputs : [...r.inputs, ...r.results]; list.forEach((c, k) => { if (typeof c.value !== "number") return; numbers++; const [col, v] = (cells[i] || [])[k] || []; const si = /_deg$/.test(c.column) ? (c.value * Math.PI) / 180 : c.value; if (col !== c.column || !near(v, si, 1e-12)) wrong.push([r.id, c.column, c.value, v]); }); });
    await shot("runs");
    both("UX-EX1 EXP-01", "runs_table", "50 newest runs with date, type, key inputs and results, project and versions", rows.length === 50 && same(rows, t) && numbers > 100 && !wrong.length && /Flight engine/.test(rows.map((r) => r.text).join()) && (await text("#ex-count")).startsWith(`${t.count} runs`), { rows: rows.length, numbers, wrong: wrong.slice(0, 4), count: await text("#ex-count") });
    await click("#ex-more"); await settle(700); const more = await shownRows(), all = await runs("?limit=200");
    both("UX-EX1", "runs_more", "the next runs come under the first 50", more.length === Math.min(100, t.total) && more.every((r, i) => r.id === all.rows[i].id), { shown: more.length, of: t.total });
    await change("#ex-module", "flight"); await settle(600); const fl = await shownRows(), flights = await runs("?module=flight&limit=50");
    both("UX-EX1", "runs_filter_module", "one type of run", fl.length > 10 && fl.every((r) => r.module === "flight") && same(fl, flights) && /of \d+ runs/.test(await text("#ex-count")), fl.length);
    const apogee = await ev(() => { const o = [...document.querySelector("#ex-sort").options].find((o) => /apogee/i.test(o.textContent) && !/time/i.test(o.textContent)); return o && o.value; });
    await change("#ex-sort", apogee); await settle(600); const highest = await runs(`?module=flight&limit=50&sort=${encodeURIComponent(apogee)}&down=1`), a = await shownRows(), shown = await ev((c) => [...document.querySelectorAll(`#ex-table .ex-fact[data-column="${c}"] [data-si]`)].map((n) => Number(n.dataset.si)), apogee);
    await click("#ex-dir"); await settle(600); const b = await shownRows(); await click('#ex-table button[data-sort="date"]'); await settle(600); const byDate = await ev(() => document.querySelector('#ex-table button[data-sort="date"]').closest("th").getAttribute("aria-sort"));
    both("UX-EX1", "runs_sort", "ordered by a result both ways, and by a column's heading", same(a, highest) && shown.length > 10 && shown.every((v, i) => !i || v <= shown[i - 1]) && b.filter((r) => r.status === "solved")[0].id !== a[0].id && byDate === "descending", { apogee, shown: shown.slice(0, 4), byDate });
    await click("#ex-clear"); await settle(500); await change("#ex-status", "failed"); await settle(600); const f = await shownRows(); both("UX-EX1 EXP-01", "runs_filter_status", "the failed ones, with what went wrong", f.length >= 1 && f.every((r) => r.status === "failed" && /failed/.test(r.text) && r.text.length > 60), f);
    await click("#ex-clear"); await settle(600); await change("#ex-q", `#${flights.rows[2].id}`); await settle(800); const one = await shownRows(); await change("#ex-q", "KNSB"); await settle(800); const k = await shownRows(), kn = await runs("?q=KNSB&limit=50");
    both("UX-EX1", "runs_search", "found by number and by words", one.length === 1 && one[0].id === flights.rows[2].id && k.length > 3 && same(k, kn) && kn.total < t.total, { one: one.length, words: k.length });
    await change("#ex-q", "no such run"); await settle(800); both("UX-EX1", "runs_search", "no match says so", /No run fits/.test(await text("#ex-none"))); await click("#ex-none button"); await settle(500);
    const saved = await answer("/v1/export/save", () => click("#ex-csv")), lines = saved.body && fs.existsSync(saved.body.path) ? fs.readFileSync(saved.body.path, "utf8").trim().split(/\r?\n/) : [];
    both("UX-EX1 EXP-01", "csv", "the runs on show as CSV with units in the header", saved.status === 200 && lines.length === t.total + 1 && /^\W*run,date_utc,type/.test(lines[0]) && /\[m\]/.test(lines[0]), { lines: lines.length, of: t.total, head: (lines[0] || "").slice(0, 120) });
    await setPrefs({ unit_system: "Imperial" }); await settle(900); const ft = await text("#ex-table"); await openTab("explorer", "Correlogram", 1500); const axis = await ex((x) => x.matrix.state.data.cols.map((c) => c.unit)); await setPrefs({ unit_system: "SI" }); await settle(700);
    both("UX-EX1 UX-EX2", "units", "the table and the correlogram follow the unit system", / ft\b/.test(ft) && axis.some((u) => /ft|in|lb/.test(u)), { axis });
    await tab("explorer", "Runs"); await settle(500);
  });

  await section("inspector", "UX-EX1", async () => {
    await history(); await example("l1-generic-h"); await fins(0.091); await refresh(); await openTab("explorer", "Runs", 900); await clearFilter(); await change("#ex-module", "flight"); await settle(600);
    const list = (await runs("?module=flight&status=solved&limit=50")).rows, target = list[4];
    const open = async (id) => { await click(`#ex-table tr[data-run="${id}"] button.ex-open`); await waitFor((id) => { const e = document.querySelector("#ex-inspector"); return e && +e.dataset.run === id; }, id, 8000); await settle(300); };
    await open(target.id); const r = (await api("GET", `/v1/explorer/run?id=${target.id}`)).body, ins = await text("#ex-inspector"), ver = await text("#ex-versions"); await shot("inspector");
    both("UX-EX1 EXP-01", "run_inspector", "one run: inputs, results, the versions it was made with", new RegExp(`run ${target.id}\\b`).test(ins) && /Results/.test(ins) && /Inputs/.test(ins) && /Flight engine/.test(ver) && /App/.test(ver) && /Python/.test(ver) && r.results.length > 5, ins.slice(0, 200));
    const span = r.differences.find((d) => /span/i.test(d.label)), said = span && await ev((c) => [...document.querySelectorAll(`#ex-diff tr[data-column="${c}"] [data-si]`)].map((n) => Number(n.dataset.si)), span.column);
    both("UX-EX1", "inspector_differences", "how the run differs from the project now, this run beside now", !!span && near(said[0], span.value) && near(said[1], 0.091) && (await count("#ex-diff tbody tr")) === Math.min(60, r.differences.length), { span, said });
    // tags, from the keyboard
    await page.click("#ex-tag-new"); await page.keyboard.type("best so far"); await page.keyboard.press("Enter"); await settle(900); const tagged = (await runs("?module=flight&limit=50")).rows.find((x) => x.id === target.id).tags, inRow = await text(`#ex-table tr[data-run="${target.id}"] .ex-rowtags`);
    both("UX-EX1 EXP-01", "tag_add", "a tag on the run, in the table too", tagged.includes("best so far") && /best so far/.test(inRow), { tagged, inRow });
    await click(`#ex-table tr[data-run="${target.id}"] .ex-tag`); await settle(700); const only = await shownRows(), choice = await ev(() => document.querySelector("#ex-tag").value);
    both("UX-EX1", "tag_filter", "a click on the tag shows the runs that have it", only.length === 1 && only[0].id === target.id && choice === "best so far", { only: only.length, choice });
    await click('#ex-tags button[aria-label^="Remove the tag"]'); await settle(900); both("UX-EX1", "tag_remove", "and it can be taken off", !(await runs("?limit=200")).rows.some((x) => x.tags.length) && !/best so far/.test(await text("#ex-tags"))); await clearFilter(); await change("#ex-module", "flight"); await settle(600);
    // EXP-02: the design of the run, one step to undo
    await open(target.id); const before = await inputsOf(), steps = await undoSteps(); await click("#ex-restore"); await waitFor(() => !!document.querySelector("#ex-said .banner"), null, 15000); await settle(500); const after = JSON.parse(await inputsOf()), told = await text("#ex-said"); await shot("restored");
    const spanOf = (d) => { let v = null; const walk = (c) => { for (const x of c.children || []) { if (x.type === "trapezoid_fins" && v === null) v = x.span_m; walk(x); } }; walk(d.rocket); return v; }, fl = await mod("flight");
    both("EXP-02 UX-EX1", "restore", "the run's design is the project's, and its results came back with it", near(spanOf(after), span.value, 1e-12) && (await undoSteps()) === steps + 1 && fl.status === "solved" && near(fl.result.values.summary.apogee_agl_m, r.results.find((c) => /apogee_agl_m/.test(c.column)).value, 1e-12) && /came back/.test(told), { span: spanOf(after), told, flight: fl.status });
    await click("#ex-said button", "Undo"); await settle(900); both("EXP-02 UX-EX1", "restore_undo", "one Undo gives back the design from before, letter for letter", (await inputsOf()) === before && (await undoSteps()) === steps);
    // a run from another project asks where to
    await clearFilter(); const other = (await runs("?q=KNSB&module=flight&limit=5")).rows[0]; await change("#ex-q", `#${other.id}`); await settle(800); await open(other.id); await click("#ex-restore"); await settle(400); const ask = await text(".modal"); await shot("restore_other"); await click(".modal button", "Cancel"); await settle(500); const kept = (await inputsOf()) === before;
    await click("#ex-restore"); await settle(400); await click(".modal button", "Open as a new project"); await settle(700); if (await exists(".modal")) { await click(".modal button", "Open without saving"); } await settle(1500); const name = (await api("GET", "/v1/project/status")).body.name;
    both("EXP-02 UX-EX1", "restore_other_project", "a run from another project asks first, and opens as a project of its own", /from another project/.test(ask) && kept && /KNSB/i.test(name || "") && /KNSB/i.test(other.project), { name, kept, project: other.project });
    // EXP-03
    await example("l1-generic-h"); await openTab("explorer", "Runs", 700); await clearFilter(); const n0 = (await runs()).total; await change("#ex-module", "flight"); await settle(600); await open(target.id); await click("#ex-rerun"); await waitFor(() => /Kept as run/.test((document.querySelector("#ex-said") || {}).innerText || ""), null, 60000); const again = await text("#ex-said"); await shot("again");
    await click("#ex-said button", "Open run"); await settle(900); both("EXP-03 UX-EX1", "rerun", "the stored inputs once more through today's engines: the same numbers, kept as a run of its own", /The same numbers again/.test(again) && (await runs()).total === n0 + 1 && /a run again/.test(await text("#ex-inspector")), again);
    // deleting
    await clearFilter(); const t0 = await runs("?limit=50"), two = [t0.rows[1].id, t0.rows[2].id]; for (const id of two) await click(`#ex-table input[data-pick="${id}"]`); await click("#ex-delete"); await settle(300); const sure = await text(".modal"); await click(".modal button", "Cancel"); await settle(400);
    both("UX-EX1", "delete_confirm", "deleting asks first, and Cancel leaves every run", /Delete 2 runs\?/.test(sure) && /for good/.test(sure) && (await runs()).total === t0.total, sure.slice(0, 200));
    await click("#ex-delete"); await settle(300); await click(".modal button", "Delete"); await settle(1200); const left = await runs("?limit=200"); both("UX-EX1 EXP-01", "delete", "the chosen runs are gone, the others are there", left.total === t0.total - 2 && !left.rows.some((x) => two.includes(x.id)) && !(await shownRows()).some((x) => two.includes(x.id)), { left: left.total, was: t0.total });
    // help: F1 and the page's methods
    await key("F1"); await settle(500); const f1 = await exists("#help-open-methods"); if (f1) await click("#help-open-methods"); await settle(900); const help = await text('.page[data-page-id="help"]'); both("UX-EX1 UX-F5", "help_opens", "F1 leads to the help of the Explorer", f1 && /Explorer/.test(help) && (await ev(() => location.hash)).startsWith("#/help"), help.slice(0, 160));
  });

  await section("correlogram", "UX-EX2", async () => {
    await history(); await example("l1-generic-h"); await fins(0.09); await refresh(); await openTab("explorer", "Correlogram", 900); await ex((x, project) => x.filter.set({ q: "", module: "flight", status: "solved", project, tag: "" }), (await api("GET", "/v1/project/status")).body.name); await settle(1500);
    const look = () => ex((x) => { const s = x.matrix.state; return { cols: s.data.cols.map((c) => c.column), labels: s.data.cols.map((c) => c.label), runs: s.data.runs.length, pairs: s.data.pairs, values: s.data.cols.map((c) => c.values), panels: [...s.points.values()].map((p) => p.length), picked: s.picked && s.picked.size, at: s.at, colour: s.colour }; });
    const a = await look(), pearson = (p) => { const u = a.values[p.a], v = a.values[p.b], k = u.map((x, i) => i).filter((i) => Number.isFinite(u[i]) && Number.isFinite(v[i])), m = (w) => k.reduce((s, i) => s + w[i], 0) / k.length, mu = m(u), mv = m(v); let c = 0, x = 0, y = 0; for (const i of k) { c += (u[i] - mu) * (v[i] - mv); x += (u[i] - mu) ** 2; y += (v[i] - mv) ** 2; } return x && y ? c / Math.sqrt(x * y) : null; };
    const far = a.pairs.filter((p) => p.r !== null).map((p) => Math.abs(p.r - pearson(p))), drawn = await picture("#cg-box canvas"); await shot("correlogram");
    both("UX-EX2 EXP-02", "correlogram", "every pair of numbers as points, on the diagonal how often each occurs, above it how closely they go together", a.cols.length >= 2 && a.panels.every((n) => n >= 10) && a.panels.length === (a.cols.length * (a.cols.length - 1)) / 2 && far.length >= 1 && Math.max(...far) < 1e-9 && drawn.colours > 20, { cols: a.labels, far, colours: drawn.colours });
    // choosing the numbers
    await page.click("#cg-add"); await page.keyboard.type("max mach"); await settle(300); const offered = await ev(() => [...document.querySelectorAll("#cg-add-list .combo-opt")].map((o) => o.textContent)); await page.keyboard.press("Enter"); await settle(1300); const b = await look(); await click('#cg-chosen [data-column] button[aria-label^="Leave out"]'); await settle(1300); const c = await look();
    both("UX-EX2", "correlogram_choose", "numbers added and left out", offered.length >= 1 && offered.length <= 3 && b.cols.length === a.cols.length + 1 && b.labels.includes("Max Mach") && !a.labels.includes("Max Mach") && c.cols.length === a.cols.length && c.cols.join() === b.cols.slice(1).join(), { was: a.labels, offered, added: b.labels, left: c.labels });
    // a place in a panel, in the window's points
    await into("#cg-canvas"); const spot = (fn, arg) => ex(`(x, arg) => { const s = x.matrix.state, c = document.querySelector("#cg-canvas"), r = c.getBoundingClientRect(), p = (${fn})(s, arg); return p && [r.left + p[0] * r.width / s.g.W, r.top + p[1] * r.height / s.g.H]; }`, arg);
    const p0 = await spot((s) => [s.g.x(0) + 2, s.g.y(1) + 2]), p1 = await spot((s) => [s.g.x(0) + 0.55 * s.g.w, s.g.y(1) + s.g.h - 2]);
    await page.mouse.move(...p0); await page.mouse.down(); await page.mouse.move((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2, { steps: 4 }); await page.mouse.move(...p1, { steps: 4 }); await page.mouse.up(); await settle(500);
    const d = await look(), inside = await ex((x) => { const s = x.matrix.state; return s.points.get("0,1").filter((p) => p[0] >= s.g.x(0) + 2 && p[0] <= s.g.x(0) + 0.55 * s.g.w + 0.5).length; }); await shot("correlogram_marked");
    both("UX-EX2", "correlogram_brush", "a box dragged round points marks the same runs in every panel", d.picked > 0 && d.picked < d.runs && Math.abs(d.picked - inside) <= 1 && new RegExp(`${d.picked} marked`).test(await text("#cg-count")), { picked: d.picked, inside, of: d.runs }); await click("#cg-clear"); await settle(400);
    // a click on a point
    const q = await ex((x) => { const s = x.matrix.state, p = s.points.get("0,1"); let best = null, room = -1; for (const u of p) { const m = Math.min(...p.filter((v) => v !== u).map((v) => Math.hypot(v[0] - u[0], v[1] - u[1]))); if (m > room) { room = m; best = u; } } return { q: best[2], run: s.data.runs[best[2]], room }; });
    const at = await spot((s, q) => s.points.get("0,1").find((p) => p[2] === q), q.q); await page.mouse.move(...at); await settle(400); const tip = await text("#cg-tip"); await page.mouse.click(...at); await waitFor((id) => { const e = document.querySelector("#ex-inspector"); return e && +e.dataset.run === id; }, q.run, 8000); await settle(300);
    both("UX-EX2 EXP-02", "correlogram_click_inspector", "a click on a point opens its run", new RegExp(`Run ${q.run}\\b`).test(tip) && (await ev(() => +(document.querySelector("#ex-inspector") || { dataset: {} }).dataset.run)) === q.run, { q, tip }); await shot("correlogram_point");
    const was = await inputsOf(); await click("#ex-restore"); await waitFor(() => !!document.querySelector("#ex-said .banner"), null, 15000); await settle(400); const flight = await mod("flight"); both("UX-EX2 EXP-02", "correlogram_restore", "and its design comes back from there", (await inputsOf()) !== was && flight.status === "solved", flight.status);
    // colours, keyboard
    const plain = await picture("#cg-box canvas"); const byNumber = await ev(() => { const o = [...document.querySelectorAll("#cg-colour optgroup option")]; return o.length ? o[o.length - 1].value : null; }); await change("#cg-colour", byNumber); await settle(1300); const col = await picture("#cg-box canvas"), legend = await exists("#cg-legend canvas"); await shot("correlogram_colour");
    both("UX-EX2", "correlogram_colour", "points coloured by a number, with its scale", legend && col.hash !== plain.hash && (await look()).colour === byNumber, { byNumber, legend });
    await key("Home", "#cg-canvas"); const k0 = await look(); await key("ArrowRight"); const k1 = await look(); const word = await text("#cg-say"); await page.keyboard.press("Enter"); await settle(900); const opens = await ev(() => +(document.querySelector("#ex-inspector") || { dataset: {} }).dataset.run), runAt = await ex((x) => x.matrix.state.data.runs[x.matrix.state.at]).catch(() => null);
    const said = +(/Run (\d+)/.exec(word) || [])[1]; await key("Escape", "#cg-canvas"); const k2 = await look();
    both("UX-EX2", "correlogram_keyboard", "arrows from run to run, Enter opens it, Escape lets go", k0.at !== null && k1.at !== null && k1.at !== k0.at && opens === said && k2.at === null, { k0: k0.at, k1: k1.at, opens, said, runAt });
  });

  // ---------------------------------------------------------------- the launch replay (UX-F5, FLT-12, UX-X2)
  await section("replay", "UX-F5", async () => {
    await flown("l1-generic-h"); await replayTab(); const doc = await rp((r) => ({ end: r.S.R.end, marks: r.player.marks.map((m) => m.label), events: r.S.doc.events.map((e) => [e.kind, e.t_s]), length: r.player.length })), first = await picture("#rpl-canvas"); await shot("replay");
    const fl = (await mod("flight")).result.values; both("UX-F5 FLT-12", "replay_opens", "the replay of the whole flight, from the pad to the landing", near(doc.end, fl.series.t[fl.series.t.length - 1]) && near(doc.length, doc.end) && first.colours > 100 && await exists("#rp-play"), { doc, colours: first.colours });
    const at = () => rp((r) => ({ s: r.player.s, playing: r.player.playing, frames: r.player.frames, speed: r.player.speed }));
    await click("#rp-play"); await sleep(700); const a = await at(); await click("#rp-play"); const b = await at(), later = await picture("#rpl-canvas"); await sleep(400); const c = await at();
    both("UX-F5", "play_pause", "Play runs it, Pause holds it", a.playing && a.s > 0 && !b.playing && c.s === b.s && later.hash !== first.hash, { a, b, c });
    // Space (UX-SM4)
    await seek(0); await ev(() => document.activeElement && document.activeElement.blur()); await page.keyboard.press("Space"); await sleep(400); const p1 = await at(); await page.keyboard.press("Space"); await settle(200); const p2 = await at(); await key("Space", "#rpl-stage"); const p3 = await at(); await page.keyboard.press("Space"); await settle(200);
    both("UX-F5", "space_plays", "the Space key plays and pauses", p1.playing && !p2.playing && p3.playing && !(await at()).playing, { p1, p2, p3 });
    const cut0 = await rp((r) => r.S.how.cut); await key("Space", "#rpl-cut"); const cut1 = await rp((r) => [r.S.how.cut, r.player.playing]); await key("Space", "#rpl-cut"); both("UX-F5", "space_leaves_controls_alone", "on a button, Space presses the button", cut0 === false && cut1[0] === true && cut1[1] === false && (await rp((r) => r.S.how.cut)) === false, cut1);
    // the bar
    const box = await ev(() => { const b = document.querySelector("#rp-bar"); b.scrollIntoView({ block: "center" }); const r = b.getBoundingClientRect(); return [r.left, r.top + r.height / 2, r.width]; }); await page.mouse.move(box[0] + 0.2 * box[2], box[1]); await page.mouse.down(); await page.mouse.move(box[0] + 0.5 * box[2], box[1], { steps: 6 }); await page.mouse.up(); await settle(300); const s1 = await at(), time = await text("#rp-time");
    both("UX-F5", "scrub", "the bar goes to any moment", Math.abs(s1.s / doc.end - 0.5) < 0.03 && near(parseFloat(time), s1.s, 1e-3) && !s1.playing, { s: s1.s, of: doc.end, time });
    const speeds = []; for (const v of ["0.25", "0.5", "1", "2", "4", "8"]) { await click(`#rp-speed button[data-value="${v}"]`); speeds.push((await at()).speed); } await click('#rp-speed button[data-value="1"]'); both("UX-F5", "speeds", "0.25x to 8x (L5 has the clock)", speeds.join() === "0.25,0.5,1,2,4,8", speeds);
    const T = fl.series.t; await seek(1); await key(".", "#rpl-stage"); const n1 = (await at()).s; await page.keyboard.press(","); await settle(200); const n2 = (await at()).s; await key("ArrowRight", "#rp-bar"); const n3 = (await at()).s; await click("#rp-back"); const n4 = (await at()).s;
    both("UX-F5", "step_keys", "comma and full stop, the bar's arrows and the buttons go from one stored moment to the next", T.includes(n1) && n1 > 1 && T.includes(n2) && T.indexOf(n1) - T.indexOf(n2) === 1 && n3 === n1 && n4 === n2, { n1, n2, n3, n4 });
    const jump = await ev(() => [...document.querySelector("#rp-jump").options].map((o) => o.textContent)), ticks = await count("#rp .pl-ticks i"), k = jump.findIndex((x) => /^Apogee/i.test(x)); await ev((k) => { const s = document.querySelector("#rp-jump"); s.value = s.options[k].value; s.dispatchEvent(new Event("change", { bubbles: true })); }, k); await settle(300);
    both("UX-F5", "events_on_the_bar", "the flight's events stand on the bar, and one can be gone to", ticks >= 6 && jump.length === ticks + 1 && near((await at()).s, fl.summary.apogee_t_s, 1e-6), { ticks, jump, s: (await at()).s, apogee: fl.summary.apogee_t_s }); await shot("replay_apogee");
    // the numbers over the picture
    await seek(1); const cells = () => rp((r) => r.hudAt(r.S.shown.st, r.S.how, r.player.s).cells), h0 = await cells(), on1 = await picture("#rpl-canvas"); await click("#rpl-hud"); const off = await picture("#rpl-canvas"); await click("#rpl-hud"); const v = await rp((r) => r.S.shown.st.values), of = (w) => (h0.find((q) => q[0] === w) || [])[1];
    both("UX-F5", "hud", "time, altitude, speed, Mach number, acceleration and attitude over the picture, and they can be hidden", ["TIME", "ALTITUDE", "SPEED", "MACH", "ACCELERATION", "ATTITUDE"].every((w) => of(w) !== undefined && of(w) !== "—") && near(+of("ALTITUDE"), v.altitude, 1e-2) && near(+of("SPEED"), v.speed, 1e-2) && Math.abs(+of("MACH") - v.mach) <= 0.0051 && on1.hash !== off.hash, h0);
    await setPrefs({ unit_system: "Imperial" }); await settle(1200); await seek(1); const h1 = await cells(), u = (w) => h1.find((q) => q[0] === w); await shot("replay_feet"); both("UX-F5", "hud_units", "in the unit system of the app", u("ALTITUDE")[2] === "ft" && near(+u("ALTITUDE")[1], v.altitude / 0.3048, 1e-2), h1); await setPrefs({ unit_system: "SI" }); await settle(900);
    // UX-X2: the plots and the picture
    await seek(1); await into("#rpl-plot-altitude"); const plotAt = await ev(() => { const o = document.querySelector("#rpl-plot-altitude .u-over").getBoundingClientRect(); return [o.left, o.top, o.width, o.height]; }); await page.mouse.move(plotAt[0] + 0.4 * plotAt[2], plotAt[1] + 0.5 * plotAt[3]); await settle(150); await page.mouse.move(plotAt[0] + 0.5 * plotAt[2], plotAt[1] + 0.5 * plotAt[3], { steps: 3 }); await settle(400); const hov = (await at()).s;
    await page.mouse.move(5, 5); await seek(0.25 * doc.end); await settle(400); const line = await ev(() => { const m = document.querySelector("#rpl-plot-altitude .rpl-now"), o = document.querySelector("#rpl-plot-altitude .u-over"); return m && [new DOMMatrix(getComputedStyle(m).transform).e, o.clientWidth, document.querySelector("#rpl-plot-altitude").handle.state.u.posToVal(new DOMMatrix(getComputedStyle(m).transform).e, "x")]; });
    both("UX-X2 UX-F5", "linked_plot", "a place on the plot is the same moment in the picture, and the picture's moment stands on the plot", T.includes(hov) && Math.abs(hov / doc.end - 0.5) < 0.1 && line && Math.abs(line[2] - 0.25 * doc.end) < 0.01 * doc.end, { hov, line }); await shot("replay_plots");
    // the camera by hand
    await click('#rpl-camera button[data-value="follow"]'); await into("#rpl-stage"); await seek(1); const l0 = await rp((r) => ({ ...r.S.how.look })), g0 = await picture("#rpl-canvas"), mid = await ev(() => { const r = document.querySelector("#rpl-canvas").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
    await page.mouse.move(...mid); await page.mouse.down(); await page.mouse.move(mid[0] + 160, mid[1] + 30, { steps: 6 }); await page.mouse.up(); await settle(300); const l1 = await rp((r) => ({ ...r.S.how.look })), g1 = await picture("#rpl-canvas"); await key("ArrowLeft", "#rpl-stage"); await key("+"); const l2 = await rp((r) => ({ ...r.S.how.look })); await key("Home"); const l3 = await rp((r) => ({ ...r.S.how.look }));
    both("UX-F5", "drag_turns_camera", "dragging turns the camera, arrows and plus do it from the keyboard, Home turns it back", Math.abs(l1.yaw - l0.yaw) > 20 && g1.hash !== g0.hash && l2.yaw !== l1.yaw && l2.zoom > l1.zoom && l3.yaw === l0.yaw && l3.zoom === 1, { l0, l1, l2, l3 });
  });

  await section("cameras", "UX-F5", async () => {
    await flown("l1-generic-h"); await replayTab(); const seen = {};
    for (const [m, t] of [["ground", 0.4], ["follow", 0.8], ["onboard", 0.6], ["cinematic", 0.6]]) {
      await click(`#rpl-camera button[data-value="${m}"]`); const s = await rp((r, t) => { const T = r.S.F, film = r.S.how.mode === "cinematic"; let s = t; if (film) { let k = 0; while (k + 1 < T.t.length && T.t[k + 1] <= t) k++; s = T.s[k] + ((t - T.t[k]) / (T.t[k + 1] - T.t[k])) * (T.s[k + 1] - T.s[k]); } r.player.pause(); r.player.seek(s); r.draw(); return { mode: r.S.shown.cam.mode, t: r.S.shown.st.t, px: r.S.shown.bodies[0].px, marker: r.S.shown.bodies[0].marker, cut: r.S.shown.cam.cut, length: r.player.length }; }, t); await settle(250);
      const pic = await picture("#rpl-canvas"); seen[m] = { ...s, ...pic }; await shot(`camera_${m}`);
      both("UX-F5 FLT-12", `camera_${m}`, `the ${m} camera shows the rocket at the same moment of the flight`, s.mode === m && Math.abs(s.t - t) < 0.02 && !s.marker && pic.colours > 100 && Object.entries(seen).every(([k, v]) => k === m || v.hash !== pic.hash), s);
    }
    // the motor cut open while it burns, with the grain burning back
    await click('#rpl-camera button[data-value="follow"]'); await seek(0.3); const shut = await picture("#rpl-canvas"); await click("#rpl-cut"); const open = await rp((r) => ({ cut: r.S.shown.cam.cut, part: r.S.shown.cam.motor && r.S.shown.cam.motor.part, burning: r.S.shown.cam.motor && r.S.shown.cam.motor.burning })), pic = await picture("#rpl-canvas"), sec0 = await picture("#rpl-section"); await shot("motor_cut_open"); await seek(1.0); const sec1 = await picture("#rpl-section"), open1 = await rp((r) => r.S.shown.cam.motor && r.S.shown.cam.motor.part), say = await text("#rpl-section-say"); await click("#rpl-cut");
    both("UX-F5 FLT-12", "motor_cut_open", "the motor cut open while it burns: its grain grows thinner", open.cut === 1 && open.burning && open1 < open.part && pic.hash !== shut.hash && sec0.hash !== sec1.hash && /% of its propellant left/.test(say), { open, open1, say });
    // parachutes and stages
    const chute = await rp((r) => { const c = r.S.R.canopies[0], t = c.inflated_t_s + 5, S = r.S; r.player.seek(t); r.draw(); const g = (R) => { const k = document.createElement("canvas"); k.width = 960; k.height = 540; const x = k.getContext("2d", { alpha: false, willReadFrequently: true }); r.picture(x, 960, 540, { mode: "follow", look: { yaw: 52, pitch: 7, zoom: 1 }, cut: false, film: S.F, still: true }, t, 1, false); return x.getImageData(0, 0, 960, 540).data; }, a = g(), keep = S.R.canopies; S.R.canopies = []; const b = g(); S.R.canopies = keep; let n = 0; for (let i = 0; i < a.length; i += 4) if (Math.abs(a[i] - b[i]) + Math.abs(a[i + 1] - b[i + 1]) + Math.abs(a[i + 2] - b[i + 2]) > 24) n++; return { t, hanging: S.shown.st.hanging, open: S.shown.st.canopies.length, pixels: n }; }); await settle(200); await shot("parachute");
    both("UX-F5 FLT-12", "parachutes_drawn", "the parachute over the rocket", chute.hanging && chute.open === 1 && chute.pixels > 1500, chute);
    await flown("three-stage-model"); await replayTab(); const stages = []; for (const t of [0.5, 1.4, 2.6]) stages.push(await rp((r, t) => { r.setMode("follow"); r.player.pause(); r.player.seek(t); r.draw(); return { t, bodies: r.S.shown.bodies.map((b) => [b.name, Math.round(b.px)]), gone: r.S.shown.st.gone.length }; }, t)); await settle(200); await rp((r) => { r.player.seek(1.12); r.draw(); }); await settle(200); await shot("stages"); await seek(1.4); await shot("stages_later");
    both("UX-F5 FLT-12", "stages_drawn", "dropped stages fall on their own paths", stages.map((x) => x.bodies.length).join() === "1,2,3" && stages[1].gone > 0 && stages[2].gone > stages[1].gone, stages);
    // reduced motion: the film's camera stands still where nothing in the flight moves
    await flown("l1-generic-h"); await replayTab(); const eyes = () => rp((r) => [2.5, 3.1].map((s) => { r.setMode("cinematic"); r.player.pause(); r.player.seek(s); r.draw(); return r.S.shown.cam.eye; }));
    const move = await eyes(); await setPrefs({ reduce_motion: true }); const still = await eyes(); await setPrefs({ reduce_motion: false }); const off = (e) => Math.hypot(...e[0].map((x, i) => x - e[1][i])); await rp((r) => r.setMode("follow"));
    both("UX-F5", "reduced_motion_still", "with reduced motion the film's camera does not wander", off(move) > 0 && off(still) === 0, { moves: off(move), still: off(still) });
  });

  await section("state", "FLT-12", async () => {
    // L1: ten and more stored moments of three flights: what the picture stands at, against the flight's own result
    const STATE = ["altitude", "x_east", "y_north", "speed", "mach", "acceleration", "vz", "propellant_mass"], out = [];
    for (const n of ["l1-generic-h", "knsb-dual-deploy", "three-stage-model"]) {
      await flown(n); await replayTab(); const res = (await mod("flight")).result.values, T = res.series.t, V = res.series.vars, open = Math.min(...res.deployments.map((d) => d.trigger_t_s), Infinity), up = T.findIndex((t) => t >= open), all = up < 0 ? T.length : up;
      const pick = [...Array.from({ length: 9 }, (_, k) => Math.round(((k + 0.4) / 9) * (all - 1))), ...(up < 0 ? [] : Array.from({ length: 4 }, (_, k) => Math.round(up + ((k + 0.5) / 4) * (T.length - 1 - up))))].filter((x, i, a) => a.indexOf(x) === i);
      for (const i of pick) { const s = await rp((r, t) => { r.setMode("follow"); r.player.pause(); r.player.seek(t); r.draw(); const s = r.S.shown.st; return { t: s.t, values: s.values, axis: s.noseUp }; }, T[i]); out.push({ project: n, t: T[i], under_parachute: T[i] >= open, shown_t: s.t, axis_drawn: s.axis, shown: Object.fromEntries([...STATE, "attitude"].map((k) => [k, s.values[k]])), flight: Object.fromEntries([...STATE, "attitude"].map((k) => [k, V[k][i]])) }); }
    }
    R.replay_state = { rows: out }; const bad = out.filter((r) => r.shown_t !== r.t || STATE.some((k) => r.shown[k] !== r.flight[k])); cov("FLT-12 UX-F5", "the replay stands at the flight's stored numbers (L1)", out.length >= 30 && !bad.length, bad.slice(0, 2));
    cov("FLT-12 UX-F5", "the rocket is drawn at the flight's attitude (L1)", out.filter((r) => !r.under_parachute).every((r) => Math.abs(r.axis_drawn - r.flight.attitude) <= 1e-9), out.filter((r) => !r.under_parachute && !(Math.abs(r.axis_drawn - r.flight.attitude) <= 1e-9)).slice(0, 4).map((r) => [r.project, r.t, r.axis_drawn, r.flight.attitude]));
    // L3: what one thing adds to a picture of 1920 x 1080 points, along the line between its true ends; the ends through a pinhole camera of this file's own
    await flown("l1-generic-h"); await replayTab(); const design = (await mod("design")).result.values, env = (await mod("environment")).inputs, series = (await mod("flight")).result.values.series.vars, rows = [];
    const size = (o) => rp(async (r, o) => {
      const S = r.S, R = S.R, W = 1920, H = 1080, look = { yaw: 52, pitch: 7, zoom: 1, ...o.look }, paint = () => { const c = document.createElement("canvas"); c.width = W; c.height = H; const g = c.getContext("2d", { alpha: false, willReadFrequently: true }), p = r.picture(g, W, H, { mode: o.camera, look, cut: false, film: S.F, still: true }, o.s, 1, false); return [g.getImageData(0, 0, W, H).data, p]; };
      const [A, p] = paint(), cam = p.cam, see = (q) => { const v = q.map((x, i) => x - cam.eye[i]), d = (a) => a[0] * v[0] + a[1] * v[1] + a[2] * v[2], z = -d(cam.back), k = (cam.f * H) / 2 / z; return [W / 2 + d(cam.right) * k, H / 2 - d(cam.up) * k]; };
      let B, ends, thick = 0, rim = [];
      if (o.what === "rocket") { const v = S.view, none = document.createElement("canvas"); none.getContext("webgl2"); S.view = { failed: () => false, canvas: none, paint: (q) => { none.width = q.w; none.height = q.h; return true; } }; B = paint()[0]; S.view = v;          /* an empty picture in the place of the rocket: without any, a computer without a graphics card draws the edges of the flame behind it another way */ const { origin, frame } = p.st; ends = [origin, origin.map((x, i) => x + frame.aft[i] * o.length)].map(see); for (let a = 0; a < 6.28; a += 0.02) rim.push(see(origin.map((x, i) => x + frame.aft[i] * o.length + (frame.y[i] * Math.cos(a) + frame.z[i] * Math.sin(a)) * o.radius))); }
      else if (o.what === "rail") { const l = R.railLength; R.railLength = 0; B = paint()[0]; R.railLength = l; const foot = (await import("/static/js/replay/draw.js")).railLine(R)[0]; ends = [foot, foot.map((x, i) => x + R.railDir[i] * o.length)].map(see); }
      else { const P = R.path; R.path = { t: P.t, x: P.x.map(() => P.x[0]), y: P.y.map(() => P.y[0]), z: P.z.map(() => P.z[0]) }; B = paint()[0]; R.path = P; const all = o.points.map(see), top = all.reduce((a, b) => (b[1] < a[1] ? b : a)), low = all.reduce((a, b) => (b[1] > a[1] ? b : a)); ends = [[top[0], top[1]], [top[0], low[1]]]; thick = 2.2; }
      const along = [ends[1][0] - ends[0][0], ends[1][1] - ends[0][1]], line = Math.hypot(...along), e = along.map((x) => x / line), side = (x, y) => Math.abs((x - ends[0][0]) * e[1] - (y - ends[0][1]) * e[0]), band = 0.4 * (o.radius / o.length) * line;
      // the tail is a round plate, not a point: along the middle of the body the picture ends at the edge of it that is lowest there
      const should = Math.max(line, ...rim.filter((q) => side(...q) <= band).map((q) => (q[0] - ends[0][0]) * e[0] + (q[1] - ends[0][1]) * e[1])); let lo = Infinity, hi = -Infinity, n = 0;
      for (let i = 0; i < A.length; i += 4) if (Math.abs(A[i] - B[i]) + Math.abs(A[i + 1] - B[i + 1]) + Math.abs(A[i + 2] - B[i + 2]) > 18) { const q = i / 4, x = q % W, y = (q - x) / W; let a = Infinity, b = -Infinity; for (const [dx, dy] of [[0, 0], [1, 0], [0, 1], [1, 1]]) { const k = (x + dx - ends[0][0]) * e[0] + (y + dy - ends[0][1]) * e[1]; a = Math.min(a, k); b = Math.max(b, k); } if (o.what === "rocket" && side(x + 0.5, y + 0.5) > band) continue; lo = Math.min(lo, a); hi = Math.max(hi, b); n++; }
      const c = [e[0] !== 0 ? Math.abs(e[0]) : 0, e[1] !== 0 ? Math.abs(e[1]) : 0], pixel = c[0] + c[1];                                            // a pixel's own extent along the line: half of it at each end is not the thing
      if (o.name === "ground" && o.what === "rocket") {
        const far = []; for (let i = 0; i < A.length; i += 4) if (Math.abs(A[i] - B[i]) + Math.abs(A[i + 1] - B[i + 1]) + Math.abs(A[i + 2] - B[i + 2]) > 18) { const q = i / 4, x = q % W, y = (q - x) / W, k = (x - ends[0][0]) * e[0] + (y - ends[0][1]) * e[1]; if (k > should + 1) far.push([x, y, Math.round(k), Math.round(side(x + 0.5, y + 0.5) * 10) / 10, [...A.slice(i, i + 3)], [...B.slice(i, i + 3)]]); }
        const url = (D) => { const c = document.createElement("canvas"); c.width = W; c.height = H; c.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(D), W, H), 0, 0); return c.toDataURL("image/png"); };
        const [A2] = paint(); let same = 0; for (let i = 0; i < A.length; i += 4) if (Math.abs(A[i] - A2[i]) + Math.abs(A[i + 1] - A2[i + 1]) + Math.abs(A[i + 2] - A2[i + 2]) > 18) same++; window.__diag = { twice: same, band, ends, should, count: far.length, far: far.slice(0, 80), A: url(A), B: url(B) };
      }
      return { what: o.what, camera: o.name, drawn_px: hi - lo - pixel + 1 - thick, should_px: should, from: lo, to: hi, pixels: n, inside: ends.every((q) => q[0] > 0 && q[0] < W && q[1] > 0 && q[1] < H) };
    }, o);
    const L = design.length_m, radius = design.reference_diameter_m / 2, rail = env.rail.length_m, points = series.altitude.map((z, i) => [series.x_east[i], series.y_north[i], z]), end = await rp((r) => r.S.R.end); log(`  scale: rocket ${L} m, rail ${rail} m`);
    rows.push(await size({ what: "rocket", camera: "follow", name: "follow, burning", s: 0.9, length: L, radius }), await size({ what: "rocket", camera: "follow", name: "follow, coasting", s: 6, length: L, radius, look: { yaw: 10, zoom: 1.6 } }), await size({ what: "rocket", camera: "ground", name: "ground", s: 0.35, length: L, radius }),
      await size({ what: "rail", camera: "follow", name: "follow", s: 0, length: rail, look: { zoom: 0.6 } }), await size({ what: "rail", camera: "ground", name: "ground", s: 0, length: rail, look: { zoom: 0.7 } }), await size({ what: "path", camera: "cinematic", name: "cinematic, whole path", s: 0.2, points }));
    { const d = await ev(() => window.__diag); for (const k of ["A", "B"]) { fs.writeFileSync(path.join(OUT, "ui", `diag_${k}.png`), Buffer.from(d[k].split(",")[1], "base64")); delete d[k]; } R.diag_scale = d; }
    R.replay_scale = { rows }; for (const r of rows) log(`  scale ${r.what} (${r.camera}): ${r.drawn_px.toFixed(1)} of ${r.should_px.toFixed(1)} px, ${((r.drawn_px / r.should_px - 1) * 100).toFixed(2)} % (from ${r.from.toFixed(1)} to ${r.to.toFixed(1)})`); cov("FLT-12 UX-F5", "rocket, rail and path to scale (L3)", rows.every((r) => r.inside && r.drawn_px >= 50 && Math.abs(r.drawn_px / r.should_px - 1) <= 0.01), rows); void end;
  });

  await section("said", "UX-F5", async () => {
    await flown("knsb-dual-deploy"); await replayTab(); const own = await text("#rpl-said"); await shot("replay_own_motor"); both("UX-F5 FLT-12", "own_grain_said", "the project's own motor: its grain as in the motor's result", /grain is the project's own/.test(own), own);
    await flown("l1-generic-h"); await replayTab(); const lib = await text("#rpl-said"); both("UX-F5 FLT-12", "drawn_grain_said", "a motor from the library: its inside is a drawing, and that is said", /inside of this motor is a drawing/.test(lib), lib);
    opened = null; await fins(0.0777); await refresh(); await settle(900); const old = await text("#rpl-notes"); await shot("replay_stale"); both("UX-F5", "stale_said", "a changed design: the replay says that it shows the flight from before", /has changed since this flight/.test(old), old);
    await example("l1-generic-h"); await openTab("flight", "Replay", 1200); const none = await text("#rpl-none"); await shot("replay_none"); both("UX-F5", "no_flight_said", "without a flight it says what appears here", /appears here after a flight/.test(none) && /Run flight/.test(none), none);
  });

  // ---------------------------------------------------------------- video (RPT-03, CFD-09)
  R.videos = []; R.sequences = [];
  /** Four times three pictures that follow one another: a decoded picture has to be nearest to its own. */
  const some = (n) => [0.02, 0.34, 0.62, 0.95].flatMap((f) => { const a = Math.min(n - 3, Math.max(0, Math.round(f * n))); return [a, a + 1, a + 2]; });
  /** Films with a Record panel (run() is what its button calls) and keeps some of the pictures as they were drawn, in <out>/video. */
  const film = async (panel, what, camera, o) => {
    const frames = Math.round(o.seconds * o.fps), t0 = Date.now(), tag = `${what}_${o.format}_${o.shape}`;
    const r = await ev(`(async () => { const v = ${panel}, keep = new Set(${JSON.stringify(some(frames))}), kept = {}; const b64 = (b) => new Promise((r) => { const f = new FileReader(); f.onload = () => r(f.result.split(",")[1]); f.readAsDataURL(b); });
      const q = await v.run({ ...${JSON.stringify(o)}, onFrame: async (i, c) => { if (keep.has(i)) kept[i] = await b64(await new Promise((r) => c.toBlob(r, "image/png"))); } }); return q && { ...q, at: undefined, kept }; })()`, undefined, 900000);
    if (!r || r.error || r.cancelled) throw new Error(`${tag}: ${JSON.stringify(r).slice(0, 300)}`);
    const file = `${tag}.${o.format}`, drawn = {}; fs.copyFileSync(r.path, path.join(VIDEO, file)); for (const [i, b] of Object.entries(r.kept)) { drawn[i] = `${tag}_${String(i).padStart(5, "0")}.png`; fs.writeFileSync(path.join(VIDEO, drawn[i]), Buffer.from(b, "base64")); }
    const v = { what, container: r.container, shape: o.shape, camera, view: o.view, codec: r.codec, fps: o.fps, asked_seconds: o.seconds, asked_frames: frames, told_frames: r.frames, asked_size: [r.width, r.height], bytes: fs.statSync(r.path).size, file, drawn, seconds_taken: r.seconds_taken };
    R.videos.push(v); log(`  ${tag}: ${frames} frames, ${r.codec}, ${(v.bytes / 1e6).toFixed(2)} MB in ${((Date.now() - t0) / 1000).toFixed(1)} s`); return v;
  };
  /** The same as numbered PNG files; of every picture drawn the page gives the SHA-256 of its colours. */
  const sequence = async (panel, what, o) => {
    const frames = Math.round(o.seconds * o.fps), r = await ev(`(async () => { const v = ${panel}, sums = []; const q = await v.run({ ...${JSON.stringify(o)}, format: "png", onFrame: async (i, c) => { const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data, u = new Uint8Array((d.length / 4) * 3); for (let a = 0, b = 0; a < d.length; a += 4) { u[b++] = d[a]; u[b++] = d[a + 1]; u[b++] = d[a + 2]; }
      sums[i] = [...new Uint8Array(await crypto.subtle.digest("SHA-256", u))].map((x) => x.toString(16).padStart(2, "0")).join(""); } }); return q && { ...q, at: undefined, sums }; })()`, undefined, 900000);
    if (!r || r.error || r.cancelled) throw new Error(`${what} pictures: ${JSON.stringify(r).slice(0, 300)}`);
    const to = path.join(VIDEO, `${what}_png`); fs.rmSync(to, { recursive: true, force: true }); fs.mkdirSync(to, { recursive: true }); const names = fs.readdirSync(r.path).sort(); for (const n of names) fs.copyFileSync(path.join(r.path, n), path.join(to, n));
    const v = { what, asked_frames: frames, told_files: r.files, size: [r.width, r.height], folder: `${what}_png`, names, sums: r.sums }; R.sequences.push(v); log(`  ${what}: ${names.length} PNG files`); return v;
  };
  const REPLAY = "window.__flight.replay.video", BURN = 'window.__rs.shell.pages.get("solid").test.burnback.video', FLOW = 'window.__rs.shell.pages.get("flowfield").test.start.video';
  const panelOpen = async (button, panel) => { await into(button); if (await ev(`${panel}.el.hidden`)) await click(button); await waitFor(new Function(`return !!${panel}.can && !${panel}.el.hidden`), null, 15000); await settle(500); };

  await section("video", "RPT-03", async () => {
    await flown("l1-generic-h"); await replayTab(); await panelOpen("#rpl-record", REPLAY); const can = await ev(`${REPLAY}.can`), form = await text("#rpl-video"), facts = await text("#rpl-video-facts"), pre = await picture("#rpl-video-preview"); R.encoders = can; await shot("record");
    both("RPT-03 UX-F5", "record_dialog", "Record opens a panel: camera, part, format, shape, size, pictures per second, length, with a preview", ["Camera", "Part", "Format", "Shape", "Size", "Pictures per second", "Length"].every((w) => form.includes(w)) && /\d+ pictures of 1280 × 720/.test(facts) && pre.colours > 60, { facts, can });
    // as a person does it: the panel's own controls and its button
    await change("#rpl-video-view", "cinematic"); await change("#rpl-video-part", "burn"); await seg("rpl-video-shape", "Wide"); await change("#rpl-video-seconds", "2"); const wide = await text("#rpl-video-facts"), saw = []; await click("#rpl-video-go");
    for (let i = 0; i < 1200; i++) { const s = await ev(() => { const p = document.querySelector("#rpl-video-progress"); return [p.hidden, p.innerText.replace(/\s+/g, " "), document.querySelector("#rpl-video-result").innerText]; }); if (!s[0]) { if (!saw.length) await shot("recording"); saw.push(s[1]); } else if (s[2]) break; await sleep(60); }
    const done = await text("#rpl-video-result"), file = /Video saved: (.*)/.exec(done), told = await ev(`(({ path, frames, width, height, codec, container }) => ({ path, frames, width, height, codec, container }))(${REPLAY}.last || {})`); await shot("recorded");
    both("RPT-03 UX-F5", "record_wide", "a wide video of the film's camera, saved where the panel says", /60 pictures of 1280 × 720/.test(wide) && !!file && fs.existsSync(file[1]) && fs.statSync(file[1]).size > 20000 && told.frames === 60 && told.width === 1280, { wide, done, told });
    both("RPT-03", "record_progress", "while it works: which picture of how many, and how far", saw.some((x) => /Picture \d+ of 60/.test(x) && /%/.test(x)), saw.slice(0, 3));
    await seg("rpl-video-shape", "Tall"); await settle(400); const tall = await text("#rpl-video-facts"); await shot("record_tall");
    const a = await film(REPLAY, "replay", "moving", { format: "mp4", view: "cinematic", part: "all", shape: "wide", size: "720", seconds: 3, fps: 30, numbers: true }), b = await film(REPLAY, "replay", "fixed", { format: "webm", view: "ground", part: "burn", shape: "tall", size: "720", seconds: 2, fps: 30, numbers: true });
    both("RPT-03 UX-F5", "record_tall", "a tall video", /720 × 1280/.test(tall) && b.asked_size.join() === "720,1280" && b.told_frames === 60, { tall, size: b.asked_size }); cov("RPT-03", "MP4 and WebM are both written (F1, F2 read them)", a.container === "mp4" && b.container === "webm" && a.bytes > 50000 && b.bytes > 50000, [a.codec, b.codec]);
    const s = await sequence(REPLAY, "replay", { view: "follow", part: "burn", shape: "wide", size: "720", seconds: 1, fps: 30, numbers: true }); both("RPT-03", "record_png_sequence", "and the same as numbered pictures (F3 reads them)", s.names.length === 30 && s.told_files === 30 && s.names.every((n) => /\.png$/.test(n)), s.names.slice(0, 2));
  });

  await section("cancel", "RPT-03", async () => {
    await flown("l1-generic-h"); await replayTab(); await panelOpen("#rpl-record", REPLAY); await change("#rpl-video-seconds", "20"); const saves = requests.filter((u) => u.includes("/v1/video/save")).length; await click("#rpl-video-go"); await waitFor(() => /Picture [1-9]\d* of/.test(document.querySelector("#rpl-video-progress").innerText), null, 30000, 40);
    await click("#rpl-video-progress button", "Cancel"); await waitFor(() => document.querySelector("#rpl-video-progress").hidden, null, 15000, 60); const said = await text("#rpl-video-result"); await settle(400);
    both("RPT-03", "record_cancel", "Cancel stops it, and nothing is saved", /cancelled\. Nothing was saved/i.test(said) && requests.filter((u) => u.includes("/v1/video/save")).length === saves && !(await ev(`${REPLAY}.busy()`)), said);
  });

  await section("burn", "RPT-03", async () => {
    await flown("knsb-dual-deploy"); await openTab("solid", "Burnback", 1500); await waitFor(() => window.__rs.shell.pages.get("solid").test.burnback.player.length > 0, null, 20000); await panelOpen("#solid-burnback-record", BURN); await shot("record_burn");
    const a = await film(BURN, "burn", "fixed", { format: "mp4", view: "fixed", shape: "tall", size: "720", seconds: 2, fps: 30, numbers: true }), b = await film(BURN, "burn", "moving", { format: "webm", view: "moving", shape: "wide", size: "720", seconds: 2, fps: 30, numbers: true });
    both("RPT-03", "burn_video", "a video of the burn, tall with a fixed camera and wide with a moving one", a.told_frames === 60 && b.told_frames === 60 && a.bytes > 20000 && b.bytes > 20000, [a.codec, b.codec]);
    const s = await sequence(BURN, "burn", { view: "fixed", shape: "wide", size: "720", seconds: 1, fps: 24, numbers: true }); both("RPT-03", "burn_image_sequence", "the burn as numbered pictures", s.names.length === 24 && s.told_files === 24, s.names.slice(0, 2));
  });

  await section("noencoder", "RPT-03", async () => {
    // a web view without a video encoder: the page is loaded again and its encoder taken away before the panel looks for one
    await flown("knsb-dual-deploy"); await page.reload(); await ready(); await ev(() => { delete window.VideoEncoder; if (typeof VideoEncoder !== "undefined") window.VideoEncoder = undefined; }); await openTab("solid", "Burnback", 1500); await waitFor(() => window.__rs.shell.pages.get("solid").test.burnback.player.length > 0, null, 20000); await panelOpen("#solid-burnback-record", BURN);
    const note = await text("#solid-burnback-video-note"), off = await ev(() => [...document.querySelectorAll("#solid-burnback-video-format button")].map((b) => [b.dataset.value, b.disabled, b.getAttribute("aria-checked")])); await shot("no_encoder"); await change("#solid-burnback-video-seconds", "1"); await click("#solid-burnback-video-go"); await waitFor(() => /pictures saved/.test(document.querySelector("#solid-burnback-video-result").innerText), null, 60000); const done = await text("#solid-burnback-video-result");
    both("RPT-03", "record_no_encoder_said", "without an encoder it says so and saves numbered pictures", /no video encoder/.test(note) && JSON.stringify(off) === JSON.stringify([["mp4", true, "false"], ["webm", true, "false"], ["png", false, "true"]]) && /30 pictures saved/.test(done), { note, off, done }); await page.reload(); await ready();
  });

  // ---------------------------------------------------------------- a sudden start in time (CFD-09, UX-CF5)
  const nozzleOnly = async (set) => { opened = null; await api("POST", "/v1/project/new", { name: "sudden start", discard: true }); await put("nozzle", { inputs: (await api("GET", "/v1/nozzle/defaults")).body.standalone }); await solve("nozzle"); await api("POST", "/v1/cfd/create", {}); await put("cfd", { set }); await refresh(); };
  const card = async (ms = 400000) => { await settle(600); await flow(() => { window.__rs.shell.pages.get("flowfield").primary.run(); }); await sleep(500); const ok = await waitFor(() => { const j = window.__rs.shell.pages.get("flowfield").test.run.run.job; return !!j && j.finished; }, null, ms, 250); const r = await flow((t) => { const r = t.run.run; return { state: r.job.state, error: r.job.error, frames: r.frames, lost: r.frames_lost }; }); if (!ok || r.state !== "done") throw new Error(`the run on the graphics card: ${JSON.stringify(r).slice(0, 300)}`); await refresh(); return r; };
  const frames = () => waitFor(() => { const s = window.__rs.shell.pages.get("flowfield").test.start; return s.state.F && s.state.F.has(document.querySelector("#cfd-field").value) ? { count: s.state.F.count, times: [...s.state.F.times], length: s.player.length } : null; }, null, 60000);
  const START = { mesh: "custom", cells: 3000, start: "sudden", t_end_s: 2.5e-4 };
  let started = false;
  const start = async () => { if (started && opened === "start") return; await nozzleOnly(START); await openTab("flowfield", "Field", 1500); const t = Date.now(), r = await card(); log(`  a sudden start: ${r.frames} frames in ${((Date.now() - t) / 1000).toFixed(0)} s`); await settle(800); started = true; opened = "start"; };
  await section("flow", "UX-CF5", async () => {
    await start(); const F = await frames(), res = (await mod("cfd")).result.values; await into("#cfd-start-host"); await shot("start");
    both("UX-CF5 CFD-09", "flow_transient_player", "a sudden start has a player under its picture, with the frames the card kept", F && F.count >= 24 && await ev(() => { const e = document.querySelector("#cfd-start-host"); return !e.hidden && !!e.querySelector("#cfd-start-play"); }), F && F.count);
    const name = "pressure_Pa"; await change("#cfd-field", name); await frames(); await settle(500);
    // C1: the frames' times, and the last one against the finished field
    const last = await flow((t, name) => { const s = t.start.state.F.set(name), q = s.q[s.q.length - 1], f = t.state.fields.get(name); let worst = 0, top = 0; for (const x of f) top = Math.max(top, Math.abs(x)); for (let i = 0; i < f.length; i++) worst = Math.max(worst, Math.abs(q[i] - f[i]) / Math.max(Math.abs(f[i]), 1e-3 * top)); return { worst, cells: f.length, same: q.length === f.length }; }, name);
    R.flow_frames = { times_s: F.times, end_s: res.t_end_s ?? res.convergence?.time_s ?? res.time_s, last_against_result: last.same ? last.worst : null, cells: last.cells, ended_at_frame: [] };
    const mid = Math.round(0.45 * F.count); await flow((t, k) => { t.start.player.seek(k / 30); }, mid); await settle(500); const seen = await text("#cfd-start-time"), one = await seenIn("#cfd-view"), fr = await flow((t) => t.start.frame());
    both("UX-CF5 CFD-09", "flow_frame_counter", "which frame of how many", new RegExp(`frame ${mid + 1} of ${F.count}\\b`).test(seen) && fr === mid, seen); both("UX-CF5 CFD-09", "flow_time", "and its physical time", near(parseFloat(/, ([\d.]+) ms/.exec(seen)[1]) / 1000, F.times[mid], 1e-3), { seen, time: F.times[mid] });
    const box = await ev(() => { const b = document.querySelector("#cfd-start-bar"); b.scrollIntoView({ block: "center" }); const r = b.getBoundingClientRect(); return [r.left, r.top + r.height / 2, r.width]; }); await page.mouse.move(box[0] + 0.5 * box[2], box[1]); await page.mouse.down(); await page.mouse.move(box[0] + 0.15 * box[2], box[1], { steps: 6 }); await page.mouse.up(); await settle(500); const early = await flow((t) => t.start.frame()), two = await seenIn("#cfd-view"); await key("ArrowRight", "#cfd-start-bar"); const next = await flow((t) => t.start.frame());
    both("UX-CF5 CFD-09", "flow_scrub", "the bar goes from frame to frame, the picture and the readings with it", Math.abs(early / F.count - 0.15) < 0.05 && next === early + 1 && two !== one, { early, next, changed: two !== one }); await shot("start_early");
    // the frames are of their result: kept with it, there again when the project is opened again
    const file = path.join(os.tmpdir(), `t31_start_${process.pid}.rocketstudio`), sv = await api("POST", "/v1/project/save", { path: file }), keep = await flow((t, k) => { const s = t.start.state.F.set("pressure_Pa"); return [...s.q[k]]; }, mid); await example("l1-generic-h"); await openTab("flowfield", "Field", 700); await openPath(file); await openTab("flowfield", "Field", 1500); await change("#cfd-field", name); const G = await frames(); const back = G && await flow((t, k) => [...t.start.state.F.set("pressure_Pa").q[k]], mid);
    both("UX-CF5 CFD-09", "flow_frames_after_reopen", "saved, closed and opened again: the same frames", sv.status === 200 && G && G.count === F.count && JSON.stringify(G.times) === JSON.stringify(F.times) && JSON.stringify(back) === JSON.stringify(keep), G && G.count);
    // C1: runs that end at a frame's time
    for (const k of [Math.round(0.3 * F.count), Math.round(0.7 * F.count)]) {
      const q = await flow((t, k) => [...t.start.state.F.set("pressure_Pa").q[k]], k); await put("cfd", { set: { t_end_s: F.times[k] } }); await refresh(); await card(); await settle(900); await change("#cfd-field", name); await frames();
      const f = await flow((t) => [...t.state.fields.get("pressure_Pa")]), hi = Math.max(...f), lo = Math.min(...f), worst = Math.max(...f.map((x, i) => Math.abs(x - q[i]))) / (hi - lo); R.flow_frames.ended_at_frame.push({ frame: k + 1, time_s: F.times[k], difference: f.length === q.length ? worst : null }); log(`  ended at frame ${k + 1}: ${worst.toExponential(2)}`); await openPath(file); await openTab("flowfield", "Field", 1200); await change("#cfd-field", name); await frames();
    }
    cov("CFD-09 UX-CF5", "the frames are the solver's own states (C1)", R.flow_frames.ended_at_frame.length === 2 && R.flow_frames.ended_at_frame.every((r) => r.difference !== null && r.difference <= 0.01) && last.worst <= 1.1e-3, { last, again: R.flow_frames.ended_at_frame });
    opened = null; await put("cfd", { set: { start: "steady", cells: 2000, max_iterations: 150 } }); await refresh(); await card(); await settle(900); both("UX-CF5", "flow_steady_has_no_player", "a steady flow has no player", await ev(() => document.querySelector("#cfd-start-host").hidden)); await shot("steady");
  });

  await section("flowvideo", "CFD-09", async () => {
    await start(); await openTab("flowfield", "Field", 900); await change("#cfd-field", "mach"); await frames(); await settle(500); await panelOpen("#cfd-start-record", FLOW); await shot("record_start"); const n = Math.max(2, Math.ceil(60 / 30));
    const a = await film(FLOW, "flow", "moving", { format: "mp4", view: "moving", shape: "wide", size: "720", seconds: n, fps: 30 }), b = await film(FLOW, "flow", "fixed", { format: "webm", view: "whole", shape: "tall", size: "720", seconds: n, fps: 30 });
    both("CFD-09 RPT-03", "flow_video", "a video of the start, wide with a moving camera and tall with a fixed one", a.told_frames === 60 && b.told_frames === 60 && a.bytes > 20000 && b.bytes > 20000, [a.codec, b.codec]); const s = await sequence(FLOW, "flow", { view: "shown", shape: "wide", size: "720", seconds: 1, fps: 24 }); both("CFD-09 RPT-03", "flow_image_sequence", "and as numbered pictures", s.names.length === 24 && s.told_files === 24, s.names.slice(0, 2));
  });

  // ---------------------------------------------------------------- times: these run alone
  await section("switch", "UX-F5", async () => {
    await everything(); await page.reload(); await ready(); await nav("nozzle"); await sleep(3000);                                      // the pages load ahead when the window is idle
    const home = { explorer: "Design diff", flight: "Summary", solid: "Define", flowfield: "Setup" }, first = { explorer: "Runs" };
    const visit = async (pid, t) => { if (first[pid] === t) return nav(pid); await nav(pid); await settle(250); return tab(pid, t); };
    const away = async (pid, t) => { if (first[pid] === t) { await tab(pid, t); await settle(150); await nav("nozzle"); } else { await nav(pid); await tab(pid, pid === "explorer" ? "Runs" : home[pid]); } await settle(300); };
    for (const [key, pid, t] of NEW_TABS) { R.page_switch[key] = { first_ms: await visit(pid, t), later_ms: [] }; await settle(1500); }
    for (let i = 0; i < 6; i++) for (const [key, pid, t] of NEW_TABS) { await away(pid, t); R.page_switch[key].later_ms.push(await visit(pid, t)); await settle(400); }
    log(`page switch: ${Object.entries(R.page_switch).map(([k, v]) => `${k} ${v.first_ms.toFixed(0)} then ${Math.max(...v.later_ms).toFixed(0)} ms`).join(", ")}`);
    cov("UX-F5", "the new tabs open within the time (P2 has the numbers)", Object.values(R.page_switch).every((x) => x.later_ms.length >= 5));
  });

  await section("clock", "UX-F5", async () => {
    await flown("l1-generic-h"); await replayTab(); await into("#rpl-stage"); const rows = [];
    for (const v of [0.25, 0.5, 1, 2, 4, 8]) rows.push({ speed: v, ...(await rp(async (r, v) => { r.setMode("follow"); r.player.pause(); r.player.setSpeed(v); r.player.seek(0); await new Promise((q) => setTimeout(q, 250)); r.player.play(); const seen = []; await new Promise((done) => { const f = () => { seen.push([r.S.shown.st.t, performance.now()]); if (seen[seen.length - 1][1] - seen[0][1] >= 2000) done(); else requestAnimationFrame(f); }; requestAnimationFrame(() => requestAnimationFrame(f)); }); r.player.pause(); const [a, b] = [seen[0], seen[seen.length - 1]]; return { replay_s: b[0] - a[0], clock_s: (b[1] - a[1]) / 1000, frames: seen.length }; }, v)) });
    await rp((r) => r.player.setSpeed(1)); R.clock = { rows }; log(`clock: ${rows.map((r) => `${r.speed}x ${((r.replay_s / r.clock_s / r.speed - 1) * 100).toFixed(1)} %`).join(", ")}`); cov("UX-F5", "a second of the replay lasts a second at every speed (L5)", rows.every((r) => Math.abs(r.replay_s / r.clock_s / r.speed - 1) <= 0.03), rows);
  });

  await section("playback", "UX-CF5", async () => {
    await windowSize(1920, 1080, 1.35); await flown("l1-generic-h"); await replayTab(); await into("#rpl-stage");                    // a screen at 135 %: both pictures are larger than 1280 x 640 then
    const gl = await ev(() => { const g = document.createElement("canvas").getContext("webgl2"), e = g && g.getExtension("WEBGL_debug_renderer_info"); return g ? String(e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : g.getParameter(g.RENDERER)) : "none"; });
    const replay = await rp(async (r) => { r.setMode("follow"); r.player.pause(); r.player.setSpeed(1); r.player.seek(0); await new Promise((q) => setTimeout(q, 300)); const c = document.querySelector("#rpl-canvas"), f0 = r.player.frames, t0 = performance.now(); r.player.play(); await new Promise((q) => setTimeout(q, 3000)); const s = (performance.now() - t0) / 1000, n = r.player.frames - f0; r.player.pause(); return { fps: n / s, frames: n, seconds: s, width: c.width, height: c.height }; });
    R.diag_play = await rp(async (r) => {
      const out = {}, wait = (ms) => new Promise((q) => setTimeout(q, ms)), S = r.S, view = S.view, c = document.querySelector("#rpl-canvas");
      const raf = async (ms, f) => { let n = 0, own = 0; const t0 = performance.now(); await new Promise((q) => { const w = () => { const a = performance.now(); f && f(n); own += performance.now() - a; n++; performance.now() - t0 < ms ? requestAnimationFrame(w) : q(); }; requestAnimationFrame(w); }); return { fps: n / ((performance.now() - t0) / 1000), own_ms: own / n }; };
      r.player.pause(); r.player.seek(0.5); await wait(300);
      out.nothing = await raf(1500); const g = c.getContext("2d");
      out.one_rect = await raf(1500, (n) => { g.fillStyle = n % 2 ? "#123" : "#124"; g.fillRect(0, 0, 40, 40); });
      out.whole_rect = await raf(1500, (n) => { g.fillStyle = n % 2 ? "#123" : "#124"; g.fillRect(0, 0, c.width, c.height); });
      const at = (n) => { r.player.seek(0.3 + 0.01 * n); r.draw(); };
      out.all = await raf(2000, at); S.view = null; out.no_rocket = await raf(2000, at); S.hud = false; out.no_rocket_no_hud = await raf(2000, at); S.view = view; S.hud = true;
      out.offscreen = await (async () => { const o = document.createElement("canvas"); o.width = 1280; o.height = 640; const q = o.getContext("2d"); return raf(2000, (n) => { r.picture(q, 1280, 640, { ...S.how, film: S.F }, 0.3 + 0.01 * n, 1, true); q.getImageData(0, 0, 1, 1); }); })();
      const w = c.width, h = c.height; out.size = [w, h]; return out;
    }).catch((e) => String(e)); log(JSON.stringify(R.diag_play));
    await everything(); await openTab("flowfield", "Field", 1500); await frames(); await into("#cfd-start-host");
    // at 2x two of the stored frames are due in every thirtieth of a second; what counts is pictures that differ, over as many playings as fill the time
    const f = await flow(async (t) => { const s = t.start, p = s.player; p.pause(); p.setSpeed(2); let n = 0, ms = 0; while (ms < 2600) { p.seek(0); await new Promise((q) => setTimeout(q, 120)); const d0 = t.view.state.draws, t0 = performance.now(); p.play(); await new Promise((q) => { const w = () => (p.playing && performance.now() - t0 < 2600 ? requestAnimationFrame(w) : q()); requestAnimationFrame(w); }); n += t.view.state.draws - d0; ms += performance.now() - t0; p.pause(); } p.setSpeed(1); return { fps: (1000 * n) / ms, frames: n, seconds: ms / 1000, width: t.view.canvas.width, height: t.view.canvas.height }; });
    R.playback = { flow: f, replay, renderer: gl }; log(`playback: replay ${replay.fps.toFixed(0)} at ${replay.width} x ${replay.height}, flow ${f.fps.toFixed(0)} at ${f.width} x ${f.height} (${gl.slice(0, 60)})`); await windowSize(0); cov("UX-CF5 UX-F5", "30 pictures a second and more (C2)", f.fps >= 30 && replay.fps >= 30, R.playback);
  });

  await section("canvases", "UX-CF5", async () => {
    // A21: pictures drawn while it plays, on another page, scrolled out of sight, and at rest
    await everything(); await windowSize(1280, 720); R.canvases = {};
    const list = [["replay", "flight", "Replay", "#rpl-stage", "window.__flight.replay.player.frames", "window.__flight.replay.player"], ["burnback", "solid", "Burnback", "#solid-burnback-canvas", 'window.__rs.shell.pages.get("solid").test.burnback.player.frames', 'window.__rs.shell.pages.get("solid").test.burnback.player'], ["flow", "flowfield", "Field", "#cfd-view", 'window.__rs.shell.pages.get("flowfield").test.view.state.draws', 'window.__rs.shell.pages.get("flowfield").test.start.player']];
    for (const [k, pid, t, sel, n, player] of list) {
      const frames = () => ev(n), over = async (ms) => { const a = await frames(); await sleep(ms); return (await frames()) - a; };
      await openTab(pid, t, 1800); await into(sel); await ev(`(() => { const p = ${player}; p.setSpeed(${k === "flow" ? 0.25 : 1}); p.seek(0); p.play(); })()`); await sleep(400); const playing = await over(900);
      await nav("nozzle"); await sleep(500); const hidden = await over(1000); await nav(pid); await settle(600); await ev(`(() => { const p = ${player}; p.pause(); p.seek(0); p.play(); })()`); await sleep(300);
      // out of sight: the box that scrolls goes to its end; where the page is too short for that, a long block goes under it
      await ev((sel) => { const e = document.querySelector(sel); let p = e.parentElement; while (p && !(/auto|scroll/.test(getComputedStyle(p).overflowY) && p.clientHeight > 200)) p = p.parentElement; const f = document.createElement("div"); f.id = "t31-long"; f.style.height = "3000px"; e.closest(".sheet").append(f); (p || document.scrollingElement).scrollTop = 1e6; }, sel); await sleep(500);
      const out = await ev((sel) => { const r = document.querySelector(sel).getBoundingClientRect(); return r.bottom <= 0 || r.top >= innerHeight; }, sel), scrolled = await over(1000); await ev(() => document.querySelector("#t31-long").remove()); await into(sel); await ev(`${player}.pause()`); await sleep(1200); const idle = (await over(2000)) / 2;
      R.canvases[k] = { playing_frames: playing, hidden_frames: hidden, scrolled_away_frames: scrolled, out_of_sight: out, idle_fps: idle }; await ev(`${player}.setSpeed(1)`);
    }
    await windowSize(0); log(`canvases: ${JSON.stringify(R.canvases)}`); cov("UX-CF5 UX-F5", "a canvas that nobody sees draws nothing, a resting one hardly anything (C3)", Object.values(R.canvases).every((c) => c.playing_frames > 0 && c.hidden_frames === 0 && c.out_of_sight && c.scrolled_away_frames === 0 && c.idle_fps <= 10), R.canvases);
  });

  // ---------------------------------------------------------------- the three window sizes
  await section("windows", "UX-F5", async () => {
    await everything();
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
      return { sideways_px: Math.max(0, ...over), cut_off: out.slice(0, 6) };
    }, w);
    R.windows = {};
    for (const size of WINDOWS) {
      const [w, hgt] = size.split("x").map(Number); R.windows[size] = {}; await windowSize(w, hgt);
      for (const [key, pid, t] of NEW_TABS) { await openTab(pid, t, 700); R.windows[size][key] = await look(w); if (!args.cdp && size === "1280x720") await shot(`small_${pid}_${t.toLowerCase()}`); }
    }
    await windowSize(0);
    const badly = Object.entries(R.windows).flatMap(([s, o]) => Object.entries(o).filter(([, r]) => r.sideways_px || r.cut_off.length).map(([k, r]) => `${s} ${k}: ${r.sideways_px} px, ${r.cut_off.join("; ")}`));
    cov("UX-F5", "nothing is cut off or wider than its box in three window sizes", !badly.length, badly.slice(0, 12));
  });

  await section("contrast", "UX-F5", async () => {
    await everything();
    await ev(`(() => { ${samplerSource()}\n window.__t31Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setPrefs({ theme: th, accent: "blue" });
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [key, pid, t] of NEW_TABS) {
        await openTab(pid, t, 900);
        const c = await ev(() => window.__t31Sample());
        agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(key);
        if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${key}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${key}: ${c.worst_line_where}`; }
        for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: key, ...f });
        if (th === "light" || (th === "hc-dark" && t !== "Field")) await shot(`${th}_${pid}_${t.toLowerCase()}`);
      }
      R.contrast[th] = agg; log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)} (${agg.worst_line_where})`);
    }
    await setPrefs({ theme: "dark", accent: "blue" });
  });

  await section("keyboard", "UX-F5", async () => {
    await everything();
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
    cov("UX-F5", "every new page is walked with Tab", Object.values(R.keyboard.tabs).every((c) => c.focusable > 0 && c.reached === c.focusable));
  });

  await nav("home");
  cov("UX-F5", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  R.stray_words = strays.length; R.strays = strays.slice(0, 12);
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.external_requests = ext.length;
  R.external_urls = ext.slice(0, 5);
  for (const id of ONLY ? [] : T31_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page);
    fs.writeFileSync(path.join(OUT, args.ui || "ui.json"), JSON.stringify(R, null, 1).split(HOME).join("~") + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T31: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors, ${R.stray_words} stray words, ${R.external_requests} external requests`);
    for (const f of fails) log(`  failed: ${f}`);
    for (const e of R.all_console_errors.slice(0, 10)) log(`  console: ${e.slice(0, 300)}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T31: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, args.ui || "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: homeOut(String(e.message || e)).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
