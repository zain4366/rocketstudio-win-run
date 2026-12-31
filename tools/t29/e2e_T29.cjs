#!/usr/bin/env node
// e2e_T29.cjs - T29 page run: Flowfield Studio's port and body cases with the Drag table tab (UX-CF1, 2, 4, 6; CFD-03, CFD-04, CFD-08), the flow picture of the Port flow tab on the Solid Motor page (UX-SM5, SOL-09) and
// the CFD curve on Aerodynamics (UX-AE2, AER-04): inputs and estimates, runs on the graphics card with live pictures, Cancel and Stop, pictures to scale, probes, the table, its file and "Send to Aerodynamics";
// first and later visits, also during a run; three window sizes, contrast in four themes (T18's sampler), the keyboard walk, 0 console errors, 0 external requests. Built like T28's (tools/t28/e2e_T28.cjs).
// Playwright over CDP into the installed app's WebView2 window (source "webview2"), or a Chromium against the development sidecar (source "chrome-cloud", "chrome-github").
// Writes <out>/ui.json (what verify_T29 P1-P6 read) and screenshots in <out>/ui. The two finished flow fields come from tools/run_T29.py e2edata (<out>/logs/e2e_inputs.json); the others are worked out on the way.
//
// Usage
//   node e2e_T29.cjs --cdp 9333 --out results/T29 --source webview2
//   node e2e_T29.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--inputs FILE] [--only section,section]
// Sections: switch cases port body port_run body_run port_field body_field table aero port_tab files windows contrast keyboard. Exit 0 when the run finished (verify_T29 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T29");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const ROOT = path.resolve(__dirname, "..", "..");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// verify_T29 NEW_TABS and WINDOWS: [key, page, tab]
const NEW_TABS = [["flowfield/Field, port", "flowfield", "Field", "port"], ["flowfield/Field, body", "flowfield", "Field", "body"], ["flowfield/Drag table", "flowfield", "Drag table", "body"],
  ["solid/Port flow", "solid", "Port flow", "port"], ["aero/Sweeps", "aero", "Sweep", "body"]];                          // key, page, tab, the finished project it is looked at with
const WINDOWS = ["1280x720", "1536x864", "1920x1080"];
const T29_IDS = ["UX-SM5", "UX-CF1", "UX-CF2", "UX-CF4", "UX-CF6", "UX-AE2", "CFD-03", "CFD-04", "SOL-09", "AER-04"];
const ONLY = ["switch"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T29 P3 says "as T18")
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
  const shot = async (name) => { const f = `T29_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); };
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
  const solve = async (module) => { const j = await job("/v1/project/solve", { module }); if (j.state !== "done") throw new Error(`solve ${module}: ${JSON.stringify(j.error || j.state).slice(0, 200)}`); await refresh(); await settle(300); };
  const rows = (sel) => ev((s) => [...document.querySelectorAll(`${s} tbody tr`)].map((r) => ({ id: r.dataset.row || "", text: r.innerText.replace(/\s+/g, " ").trim() })), sel);
  const near = (a, b, tol = 1e-9) => Math.abs(a - b) <= tol * Math.max(Math.abs(a), Math.abs(b), 1e-300);
  const into = async (sel) => { await ev((s) => { const e = document.querySelector(s); if (e) e.scrollIntoView({ block: "center" }); }, sel); await settle(250); };
  const canvases = (id) => ev((id) => { const e = document.getElementById(id); return e ? [...e.querySelectorAll("canvas")].filter((c) => c.width > 100 && c.height > 40).length : 0; }, id);
  const cdp = await page.context().newCDPSession(page);
  const windowSize = async (w, h) => { if (!args.cdp) await page.setViewportSize({ width: w || W, height: h || H }); else if (w) await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 0, mobile: false }); else await cdp.send("Emulation.clearDeviceMetricsOverride"); await settle(500); };


  // ---------------------------------------------------------------- what the sections use
  const name = (key) => key.toLowerCase().replace(/[^a-z]+/g, "_");
  const flow = (fn, arg) => ev(`(async () => { const pg = window.__rs.shell.pages.get("flowfield"), T = pg.test, V = T.view, arg = ${JSON.stringify(arg === undefined ? null : arg)}; return (${fn})({ pg, T, V, S: T.state }, arg); })()`);
  const portView = (fn, arg) => ev(`(async () => { const P = window.__rs.shell.pages.get("solid").test.portflow.port, V = P.view, arg = ${JSON.stringify(arg === undefined ? null : arg)}; return (${fn})({ P, V, S: P.state }, arg); })()`);
  const cfd = async () => (await api("GET", "/v1/cfd/page")).body;
  const inp = async () => (await cfd()).inputs;
  const document_ = async () => JSON.parse((await api("GET", "/v1/project/document")).body.text);
  const open = async (text, filename) => { const r = await api("POST", "/v1/project/open", { text, filename, discard: true }); if (r.status !== 200) throw new Error(`open: ${JSON.stringify(r.body).slice(0, 200)}`); await api("POST", "/v1/project/settings", { mode: "full" }); };
  /** The project whose flow in the motor's port, or whose sweep round its outside, was worked out before this run (run_T29.py e2edata); the second one's table is in Aerodynamics. Not opened again when it is the one that is open. */
  let opened = null;
  const finished = async (which, { fresh = false, sent = true } = {}) => {
    if (!fresh && opened === `${which} ${sent}`) return;
    await open(IN[which], `${which} example.rocketstudio`);
    if (which === "body" && sent) { const r = await api("POST", "/v1/cfd/send", {}); if (r.status !== 200) throw new Error(`send: ${JSON.stringify(r.body).slice(0, 200)}`); }
    await refresh(); await settle(900); opened = `${which} ${sent}`;
  };
  const inputs = async (module, set) => { opened = null; const r = await api("POST", "/v1/project/inputs", { module, set }); if (r.status !== 200) throw new Error(`${module} inputs: ${JSON.stringify(r.body).slice(0, 200)}`); await refresh(); await settle(600); };
  const est = () => ev(() => Object.fromEntries([...document.querySelectorAll("#cfd-estimate dd")].map((e) => [e.dataset.est, e.innerText.trim()])));
  const cells = (x) => Number(String(x.cells).split(" ")[0].replaceAll(",", ""));
  const topButton = (re) => ev((s) => { const b = [...document.querySelectorAll(".top-right button")].find((x) => new RegExp(s).test(x.textContent.trim())); if (!b || b.disabled) return false; b.click(); return true; }, re);
  const running = () => flow("({ T }) => T.run.running()");
  const ended = async (ms = 240000) => { const ok = await waitFor(() => !window.__rs.shell.pages.get("flowfield").test.run.running(), null, ms, 250); await settle(1300); return ok; };
  const live = () => waitFor(() => window.__rs.shell.pages.get("flowfield").test.state.live, null, 90000);
  const chooseCase = async (id) => { await ev((id) => { const e = document.querySelector(`#cfd-cases input[value="${id}"]`); if (!e || e.disabled) throw new Error(`case ${id} cannot be chosen`); e.click(); }, id); await settle(900); };
  /** What a viewer's canvases show, drawn once more and read at 160 x 90. */
  const PIXELS = `V.paint(); const o = document.createElement("canvas"); o.width = 160; o.height = 90; const g = o.getContext("2d"); g.drawImage(V.el.querySelector(".ff-field"), 0, 0, 160, 90); g.drawImage(V.canvas, 0, 0, 160, 90);
    const d = g.getImageData(0, 0, 160, 90).data, s = new Set(); let h = 0; for (let i = 0; i < d.length; i += 4) { s.add((d[i] >> 3) * 1024 + (d[i + 1] >> 3) * 32 + (d[i + 2] >> 3)); h = (h * 31 + d[i] + 7 * d[i + 1] + 13 * d[i + 2]) >>> 0; } return { colours: s.size, h };`;
  const pixels = () => flow(`({ V }) => { ${PIXELS} }`), portPixels = () => portView(`({ V }) => { ${PIXELS} }`);
  const canvasAt = (x, r) => flow(`async ({ V }, [x, r]) => { V.canvas.scrollIntoView({ block: "center" }); await new Promise((f) => setTimeout(f, 120)); const b = V.canvas.getBoundingClientRect(), k = b.width / V.canvas.width, [px, py] = V.toPx(x, r); return [b.left + px * k, b.top + py * k]; }`, [x, r]);
  /** The sweep of the Aerodynamics page over the Mach number, with the drag of the whole rocket. */
  const aeroSweep = async () => { await change("#aero-sweep-coeff", "cd"); await click("#aero-sweep-run"); await waitFor(() => [...document.querySelectorAll('.page[data-page-id="aero"] .sheet:not([hidden]) canvas')].some((k) => k.width > 100), null, 15000); await settle(500); };
  const kinds = () => flow("({ V }) => (V.state.mesh.outline || []).map((o) => o.kind)");
  const save = async (sel, route) => { const wait = page.waitForResponse((r) => r.url().includes(route) && r.request().method() === "POST", { timeout: 30000 }); await click(sel); const r = await wait, b = await r.json(); await settle(500); const f = b.path && fs.existsSync(b.path) ? fs.readFileSync(b.path) : null; const told = (await toasts()).join(" "); await clearToasts(); return { status: r.status(), name: b.path && path.basename(b.path), f, told }; };
  R.scale = {};
  /** Lengths of the picture against one scale, and the value under the pointer and at a click against the engine's own answer. sizes: [what, [x, r], [x, r]]; pts: [x, r]. */
  const measure = async (which, sizes, pts) => {
    const at = await flow("({ V }, list) => list.map(([a, b]) => [V.toPx(...a), V.toPx(...b)])", sizes.map(([, a, b]) => [a, b]));
    const px_per_m = await flow("({ V }) => V.state.view.scale"), out = { px_per_m, rows: sizes.map(([what, a, b], i) => ({ what, size_m: Math.hypot(b[0] - a[0], b[1] - a[1]), drawn_px: Math.hypot(at[i][1][0] - at[i][0][0], at[i][1][1] - at[i][0][1]) })), probes: [] };
    for (const [x, r] of pts) {
      const [a, b] = await canvasAt(x, r); await page.mouse.move(a, b); await settle(150); const hov = await ev(() => { const e = document.querySelector("#cfd-hover"); return e && Number(e.dataset.value); });
      await page.mouse.click(a, b); await waitFor(([x, r]) => { const q = window.__rs.shell.pages.get("flowfield").test.state.probe; return q && Math.hypot(q.x - x, q.r - r) < 0.02 * Math.max(0.05, Math.abs(x)); }, [x, r], 5000);
      const q = await flow("({ S }) => S.probe && { x: S.probe.x, r: S.probe.r }"), own = (await api("POST", "/v1/cfd/probe", { x_m: q.x, r_m: q.r })).body;
      out.probes.push({ what: `Mach number at x ${(1000 * q.x).toFixed(1)} mm, r ${(1000 * q.r).toFixed(1)} mm`, page: hov, engine: own.values ? own.values.mach : null });
    }
    R.scale[which] = out; return out;
  };

  await ready();
  await setPrefs({ theme: "dark", accent: "blue", unit_system: "SI", unit_overrides: {} });

  // ---------------------------------------------------------------- first and later visits (before anything else has shown the pages)
  await section("switch", "UX-CF1", async () => {
    const args0 = { out: OUT }, fs2 = require("fs"), cdp = await page.context().browser().newBrowserCDPSession();
    const events = []; cdp.on("Tracing.dataCollected", (e) => events.push(...e.value));
    const trace = async (label, f) => {
      events.length = 0;
      await cdp.send("Tracing.start", { transferMode: "ReportEvents", traceConfig: { includedCategories: ["toplevel", "gpu", "viz", "cc", "blink", "devtools.timeline", "v8.execute", "disabled-by-default-gpu.dawn", "disabled-by-default-gpu.service", "gpu.angle", "loading", "blink.user_timing", "ipc"], recordMode: "recordAsMuchAsPossible" } });
      const r = await f();
      const done = new Promise((r) => cdp.once("Tracing.tracingComplete", r)); await cdp.send("Tracing.end"); await done;
      const names = {}, th = {}; for (const e of events) { if (e.name === "process_name") names[e.pid] = e.args.name; if (e.name === "thread_name") th[`${e.pid}/${e.tid}`] = e.args.name; }
      const marks = events.filter((e) => e.cat && e.cat.includes("user_timing") && /^diag/.test(e.name)).sort((a, b) => a.ts - b.ts);
      const t0 = marks.length ? marks[0].ts : Math.min(...events.filter((e) => e.ts).map((e) => e.ts));
      log(`== ${label}: ${JSON.stringify(r)}; ${events.length} events`);
      for (const m of marks) log(`   mark ${m.name} at ${((m.ts - t0) / 1000).toFixed(0)} ms`);
      const open = {}, long = [];
      for (const e of events.filter((e) => e.ts).sort((a, b) => a.ts - b.ts)) { const k = `${e.pid}/${e.tid}`; if (e.ph === "X") { if (e.dur > 40000) long.push([e.ts, e.dur, k, e.name, e.args]); } else if (e.ph === "B") (open[k] = open[k] || []).push(e); else if (e.ph === "E") { const q = (open[k] || []).pop(); if (q && e.ts - q.ts > 40000) long.push([q.ts, e.ts - q.ts, k, q.name, q.args]); } }
      fs2.mkdirSync(args0.out || ".", { recursive: true }); fs2.writeFileSync(require("path").join(args0.out || ".", "ui", "trace.json.gz"), require("zlib").gzipSync(JSON.stringify(events)));
      const seen = new Map(); for (const x of long) { const q = `${x[2]} ${Math.round(x[0] / 3000)} ${Math.round(x[1] / 6000)}`, had = seen.get(q); if (!had) seen.set(q, x); else if (!/functionName|src_func/.test(JSON.stringify(had[4] || {}))) had[3] = `${had[3]} > ${x[3]}`.slice(0, 160); else { had[3] = `${had[3]} > ${x[3]}`.slice(0, 160); } }
      for (const [ts, dur, k, name, args] of [...seen.values()].sort((a, b) => a[0] - b[0]).slice(0, 220)) log(`   ${((ts - t0) / 1000).toFixed(0).padStart(6)} +${(dur / 1000).toFixed(0).padStart(5)} ms  ${names[k.split("/")[0]]}/${th[k]}  ${name}  ${JSON.stringify(args || {}).replace(/http:\/\/127[^"?]*/g, "").slice(0, 170)}`);
    };
    const mark = (n) => ev((n) => performance.mark(n), n);
    const visit = async (pid, t) => { if (pid === "flowfield" && t === "Field") return nav("flowfield"); if (pid !== "flowfield") await nav(pid); await settle(250); await mark(`diag tab ${pid}/${t}`); const r = await tab(pid, t); await mark(`diag shown ${pid}/${t}`); return r; };
    await nav("nozzle"); await finished("port"); await sleep(2500);
    const mine = NEW_TABS.filter((x) => x[3] === "port");
    await trace("first", async () => { const out = []; await mark("diag begin"); for (const [key, pid, t] of mine) { out.push([key, await visit(pid, t)]); await settle(1500); await mark(`diag settled ${key}`); } return out; });
  });


  // ---------------------------------------------------------------- UX-CF1: which case
  await section("cases", "UX-CF1", async () => {
    opened = null; await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await openTab("flowfield", "Field", 1500);
    const look = () => ev(() => [...document.querySelectorAll("#cfd-cases .ff-case")].map((e) => ({ id: e.querySelector("input").value, name: e.querySelector(".ff-case-name").textContent, off: e.querySelector("input").disabled, on: e.querySelector("input").checked, why: (e.querySelector(".ff-case-why") || {}).textContent || "" })));
    const none = await look(); await shot("nothing_yet");
    await finished("port", { fresh: true }); await openTab("flowfield", "Field", 900); const all = await look();
    both("UX-CF1 CFD-03 CFD-04", "three_cases", "nozzle, port flow and outside of the rocket; a case the project has nothing for says what is missing", none.length === 3 && none.filter((c) => c.off && c.why.length > 20).length === 2 && all.length === 3 && all.every((c) => !c.off) && all.find((c) => c.id === "solid").on, { none, all });
    // the nozzle's own case, as T28 left it
    opened = null; await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await api("POST", "/v1/project/settings", { mode: "full" });
    await api("POST", "/v1/project/inputs", { module: "nozzle", inputs: (await api("GET", "/v1/nozzle/defaults")).body.standalone }); await solve("nozzle"); await api("POST", "/v1/cfd/create", {}); await inputs("cfd", { mesh: "custom", cells: 2500, max_iterations: 400 }); await settle(900);
    await topButton("^Start CFD"); await sleep(1500); await ended(); const v = await cfd(), k = await text("#cfd-kpis");
    both("UX-CF1", "nozzle_case_still", "the nozzle's case runs as before, with its thrust", v.status === "solved" && v.results.case.source === "nozzle" && /Thrust/i.test(k) && !(await kinds()).includes("grain"), { status: v.status, k });
  });

  // ---------------------------------------------------------------- UX-CF1, UX-SM5: what the port case asks for
  await section("port", "CFD-03", async () => {
    await finished("port", { fresh: true }); await openTab("flowfield", "Field", 1200); opened = null;
    await waitFor(() => /\d/.test((document.querySelector("#cfd-estimate") || {}).innerText || ""), null, 15000); await settle(600);
    const opts = await ev(() => [...document.querySelector("#in-cfd-instant").options].map((o) => o.textContent)), before = await text("#cfd-port-state");
    await change("#in-cfd-instant", "end"); await settle(900); const end = { i: await inp(), said: await text("#cfd-port-state") };
    both("UX-CF1 UX-SM5 CFD-03 SOL-09", "port_instants", "start, highest pressure and end of the burn with their times; pressure and mass flow of the motor follow", opts.length === 4 && opts.slice(0, 3).every((t) => /\(.*\d.*\)/.test(t)) && end.i.instant === "end" && end.said !== before && /MPa|kPa|bar/.test(end.said), { opts, before, end });
    both("UX-CF1", "stale_flag", "after a change the old picture is marked as old", (await cfd()).status === "stale" && /changed/.test(await text("#cfd-stale")), await text("#cfd-stale"));
    await change("#in-cfd-instant", "custom"); await settle(700); const t = (await cfd()).solid.instants, own = +(0.5 * (t.start + t.end)).toFixed(3); await change("#in-cfd-t_burn_s", `${own} s`); await settle(700); const cu = await inp();
    both("UX-CF1 SOL-09", "port_custom_time", "a time of one's own", cu.instant === "custom" && near(cu.t_burn_s, own, 1e-6), cu); await shot("port_inputs");
    await change("#in-cfd-t_burn_s", "99 s"); await settle(500); const wrong = await ev(() => { const f = document.querySelector("#in-cfd-t_burn_s").closest(".field"); return f ? f.innerText : ""; });
    feat("wrong_input_said", /out of range/i.test(wrong) && near((await inp()).t_burn_s, own, 1e-6), wrong); cov("UX-CF1", "a time outside the burn is refused beside the field", /out of range/i.test(wrong), wrong);
    await change("#in-cfd-instant", "peak"); await settle(600); const seen = [];
    for (const [label, key, want] of [["Draft", "draft", 6000], ["Coarse", "coarse", 25000], ["Medium", "medium", 100000], ["Fine", "fine", 200000]]) {
      await seg("in-cfd-mesh", label); await waitFor((n) => { const e = document.querySelector('#cfd-estimate [data-est="cells"]'); return e && Math.abs(Number(e.textContent.split(" ")[0].replaceAll(",", "")) / n - 1) < 0.06; }, want, 8000); const x = await est(); seen.push({ key, stored: (await inp()).mesh, want, ...x });
    }
    both("UX-CF1 CFD-03", "port_mesh_live", "each mesh at once with its cells and its memory", seen.every((s) => s.stored === s.key && Math.abs(cells(s) / s.want - 1) < 0.05 && /[MG]B/.test(s.memory)), seen);
    await seg("in-cfd-mesh", "Draft"); await settle(700); await change("#in-cfd-gap_m", "5 mm"); await settle(500); const gap = (await inp()).gap_m; await page.keyboard.press("Control+z"); await settle(900);
    both("UX-CF1", "undo", "Ctrl and Z takes the last change back", near(gap, 0.005, 1e-9) && (await inp()).gap_m === undefined && (await inp()).mesh === "draft", { gap, now: await inp() });
    R.adapter = (await text("#cfd-adapter")).replace(/\s+/g, " ").trim();
    await ev(async () => { const p = Object.getPrototypeOf(navigator.gpu); window.__ask = p.requestAdapter; p.requestAdapter = async () => null; await window.__rs.shell.pages.get("flowfield").test.findCard(true); }); await settle(800);
    const gone = { said: await text("#cfd-no-adapter"), where: await ev(() => document.querySelector("#in-cfd-where [aria-checked=true]").textContent) };
    both("UX-CF1", "no_adapter_said", "without a graphics card the page says so and offers the processor", /graphics card/i.test(gone.said) && gone.where === "Processor", gone);
    await ev(() => { Object.getPrototypeOf(navigator.gpu).requestAdapter = window.__ask; }); await click("#cfd-no-adapter button"); await settle(900);
  });

  // ---------------------------------------------------------------- UX-CF1: what the case round the body asks for
  await section("body", "CFD-04", async () => {
    await finished("body", { fresh: true }); await openTab("flowfield", "Field", 1200); opened = null;
    const said = { angle: await text("#cfd-no-angle"), out: await text("#cfd-left-out"), src: await text("#cfd-source") }; await shot("body_inputs");
    both("UX-CF1 CFD-04", "body_no_angle_said", "no angle of attack, and why", /0°/.test(said.angle) && /normal force/.test(said.angle), said); both("UX-CF1 CFD-04", "body_fins_said", "fins are not in this flow, and where their drag comes from", /fin/i.test(said.out) && /build-up/.test(said.out), said);
    await change("#in-cfd-altitude_m", "3000 m"); await settle(700); both("UX-CF1 CFD-04", "body_altitude", "the altitude of the air", near((await inp()).altitude_m, 3000, 1e-9), await inp());
    await seg("in-cfd-machs-how", "One"); await settle(600); const one = (await inp()).machs; await change("#in-cfd-machs", "1.7"); await settle(700); const own = (await inp()).machs, e1 = await est();
    both("UX-CF1 CFD-04", "one_mach", "one Mach number", one.length === 1 && own.length === 1 && own[0] === 1.7, { one, own });
    await seg("in-cfd-machs-how", "Sweep"); await settle(600); await change("#in-cfd-machs", "2, 0.6; 1.2 0.9"); await settle(700); const sw = (await inp()).machs, e2 = await est();
    both("UX-CF1 CFD-04", "mach_sweep", "a list of Mach numbers, sorted, with the time of all of them", JSON.stringify(sw) === "[0.6,0.9,1.2,2]" && Math.abs(cells(e2) / 6000 - 1) < 0.05, { sw, e1, e2 });
    await change("#in-cfd-machs", "0.5, 9"); await settle(400); const wrong = await text("#in-cfd-machs-msg"); await change("#in-cfd-machs", "0.5, fast"); await settle(400); const word = await text("#in-cfd-machs-msg");
    feat("wrong_input_said", /Mach 9 is outside/.test(wrong) && /fast is not a number/.test(word) && (await inp()).machs.length === 4, { wrong, word }); cov("UX-CF1", "a wrong Mach number is refused beside the field", /outside/.test(wrong), wrong);
  });

  // ---------------------------------------------------------------- CFD-03: a run in the port
  await section("port_run", "CFD-03", async () => {
    await finished("port", { fresh: true }); await inputs("cfd", { mesh: "draft", max_iterations: 200000, instant: "start" }); await openTab("flowfield", "Field", 1500);
    if (!await topButton("^Start CFD")) throw new Error("Start CFD cannot be pressed");
    const on = await live(); await settle(1500);
    const p1 = await pixels(), t1 = await text("#cfd-run-text"), f1 = await ev(() => Number(document.querySelector("#cfd-run-bar").getAttribute("aria-valuenow"))); await sleep(3500);
    const p2 = await pixels(), t2 = await text("#cfd-run-text"), drawn = await kinds(); await shot("port_running");
    both("UX-CF1 CFD-03", "port_run", "the picture of the gas in the port changes while it is worked out", !!on && p1.colours > 15 && p1.h !== p2.h && drawn.filter((k) => k === "grain").length === 4, { p1, p2, drawn });
    both("UX-CF1 CFD-03", "port_run_progress", "iteration, how far the residual fell and a progress bar", /iteration [\d,]+/.test(t1) && t1 !== t2 && f1 >= 0 && f1 < 100, { t1, t2, f1 });
    const sw = []; for (let i = 0; i < 6; i++) { sw.push(await nav("solid")); await sleep(500); sw.push(await nav("flowfield")); await sleep(500); }
    R.while_running = { switch_ms: sw }; both("UX-CF1", "page_usable_while_running", "other pages open during the run", await running() && sw.length === 12, sw.map(Math.round));
    await topButton("^Cancel"); await ended(20000); const c = await cfd();
    both("UX-CF1", "port_run_cancel", "Cancel ends the run; the flow of before stays, marked as old", !await running() && c.status === "stale" && c.results.case.instant === "peak" && !await exists("#cfd-run .ff-run"), { status: c.status, at: c.results && c.results.case.instant });
  });

  // ---------------------------------------------------------------- CFD-04: a sweep
  await section("body_run", "CFD-04", async () => {
    await finished("body", { fresh: true }); await inputs("cfd", { mesh: "custom", cells: 2500, max_iterations: 60000, machs: [1.5, 2, 2.5] }); await openTab("solid", "Port flow", 600); await openTab("flowfield", "Field", 1500);                    // from the other page that shows a run
    if (!await topButton("^Start CFD")) throw new Error("Start CFD cannot be pressed");
    await live(); const w1 = await text("#cfd-run-what"), t1 = Date.now(); await settle(800); const p1 = await pixels(); log(`  sweep: "${w1}" at the first picture, read in ${Date.now() - t1} ms`);
    await waitFor(() => window.__rs.shell.pages.get("flowfield").test.run.run.points.length >= 1, null, 200000, 200); await settle(700); const w2 = await text("#cfd-run-what"), list = await text("#cfd-run-points"); await shot("sweep_running");
    both("UX-CF1 CFD-04", "sweep_progress", "which Mach number it is at, and the drag of the finished ones", /Mach 1\.5 \(1 of 3\)/.test(w1) && /Mach (2|2\.5) \([23] of 3\)/.test(w2) && /1\.5/.test(list) && /0\.\d/.test(list), { w1, w2, list });
    await ended(400000); const v = await cfd(), r = v.results;
    both("UX-CF1 CFD-04", "sweep_run", "every Mach number settles, one after the other", v.status === "solved" && r.sweep.length === 3 && r.sweep.every((q) => q.converged && q.cd > 0) && p1.colours > 15, { status: v.status, sweep: r && r.sweep && r.sweep.map((q) => [q.mach, q.cd, q.words]) });
    const k = await text("#cfd-kpis"); both("UX-CF2 CFD-04", "sweep_point_shown", "the picture is of the last Mach number, and the page says so", r.case.mach === 2.5 && /2\.5/.test(k), { mach: r.case.mach, k });
    // Stop inside the second point keeps the first
    await inputs("cfd", { cells: 6000, machs: [0.6, 1.6, 2.2], orders: 8 }); await inputs("cfd", { cells: 2500, orders: 4, machs: [1.6, 0.7, 2.2] }); await openTab("flowfield", "Field", 900); await topButton("^Start CFD"); await live();
    await waitFor(() => { const x = window.__rs.shell.pages.get("flowfield").test.run.run; return x.points.length >= 1 && x.head && x.head.point === 1 && x.history.length > 2; }, null, 300000, 100); await click("#cfd-stop"); await ended(30000); const s = await cfd();
    both("UX-CF1 CFD-04", "sweep_stop", "Stop keeps the Mach numbers that are finished, and says how many", s.status === "solved" && s.results.sweep.length >= 1 && s.results.sweep.length < 3 && s.warnings.some((w) => /stopped after \d of 3/.test(w)), { n: s.results && s.results.sweep && s.results.sweep.length, w: s.warnings }); await shot("sweep_stopped");
  });

  // ---------------------------------------------------------------- UX-CF2, CFD-03: the picture of a port
  await section("port_field", "CFD-03", async () => {
    await finished("port", { fresh: true }); await openTab("flowfield", "Field", 1800); const v = (await cfd()).results, look = await pixels(), drawn = await kinds(), kpis = await text("#cfd-kpis"); await into("#cfd-view"); await shot("port_field");
    both("UX-CF2 CFD-03", "port_picture", "the flow in the port as a picture", look.colours > 40, look); both("UX-CF2 CFD-03 SOL-09", "port_grain_drawn", "the four segments are drawn", drawn.filter((k) => k === "grain").length === 4, drawn);
    both("CFD-03 SOL-09", "port_results", "highest Mach number in the port, pressure at the head end, mass flow", /Mach number/i.test(kpis) && /head/i.test(kpis) && /Mass flow/i.test(kpis) && (kpis.match(/\d/g) || []).length > 6, kpis);
    both("CFD-03", "label_preliminary", "nonreacting, preliminary beside the picture", /nonreacting|preliminary/i.test(await ev(() => document.querySelector('.page[data-page-id="flowfield"] .results').innerText)));
    const grain = await flow("({ V }) => V.state.mesh.outline.filter((o) => o.kind === 'grain').map((o) => o.points)"), last = grain[grain.length - 1], wall = await flow("({ V }) => V.state.mesh.outline[0].points");
    const far = wall.reduce((a, p) => (p[1] > a[1] ? p : a)), low = wall.filter((p) => p[1] > 0).reduce((a, p) => (p[1] < a[1] ? p : a));
    const m = await measure("port", [["length of the last segment", last[0], last[1]], ["thickness of its web", last[0], last[3]], ["distance of the first and the last segment", grain[0][0], last[0]], ["radius of the throat", [low[0], 0], low], ["radius of the chamber", [far[0], 0], far]],
      [[0.5 * (last[0][0] + last[1][0]), 0.5 * last[0][1]], [last[1][0], 0.3 * last[0][1]], [low[0], 0.4 * low[1]], [0.5 * (grain[1][0][0] + grain[1][1][0]), 0.5 * grain[1][0][1]]]);
    const shown = await text("#cfd-probe-facts"); await into("#cfd-point-figure"); await shot("port_probe");
    both("UX-CF2 CFD-03", "probe", "a click reads every quantity at that point, the engine's own value", /Mach number/.test(shown) && /Temperature/.test(shown) && m.probes.length >= 3 && m.probes.every((x) => near(x.page, x.engine, 5e-3)), { shown, probes: m.probes });
    const h0 = (await pixels()).h; await change("#cfd-streamlines", true); await waitFor(() => (window.__rs.shell.pages.get("flowfield").test.view.state.streams || []).length > 0, null, 8000); await settle(300); const lines = await flow("({ V }) => V.state.streams.map((s) => s[0])"); await into("#cfd-view"); await shot("port_lines");
    const wallAt = ([x, r]) => grain.some((g) => r > 0.9 * g[0][1] && x > g[0][0] - 0.004 && x < g[1][0] + 0.004); both("UX-CF2 SOL-09", "port_lines", "the gas comes out of the burning wall: each line begins there", lines.length >= 6 && lines.filter(wallAt).length === lines.length && (await pixels()).h !== h0, lines); await change("#cfd-streamlines", false);
    await seg("cfd-tool", "Line"); const [ax, ay] = await canvasAt(grain[0][0][0], 0.2 * last[0][1]), [bx, by] = await canvasAt(last[1][0], 0.2 * last[0][1]); await page.mouse.move(ax, ay); await page.mouse.down(); await page.mouse.move((ax + bx) / 2, ay + 1, { steps: 5 }); await page.mouse.move(bx, by, { steps: 5 }); await page.mouse.up(); await waitFor(() => !!document.querySelector("#cfd-line-plot"), null, 8000); await settle(500);
    const line = await flow("({ S }) => S.line && { a: S.line.a, b: S.line.b, n: S.line.d.distance_m.length, ok: S.line.d.fields.mach.filter((x) => x !== null).length }"); await into("#cfd-line-figure"); await shot("port_line_probe"); await seg("cfd-tool", "Point");
    both("UX-CF2 CFD-03", "line_probe", "a line drawn along the port gives its plot", line && line.n === 300 && line.ok > 250 && (await canvases("cfd-line-plot")) >= 1, line);
    await setPrefs({ unit_system: "Imperial" }); await settle(900); await change("#cfd-field", "pressure_Pa"); await settle(500); const imp = { bar: await ev(() => document.querySelector("#cfd-bar").getAttribute("aria-label")), kpi: await text("#cfd-kpis") }; await shot("port_imperial"); await setPrefs({ unit_system: "SI" }); await settle(700); await change("#cfd-field", "mach");
    both("UX-CF2 CFD-03", "units", "picture and numbers in the units of Settings", /psi/.test(imp.bar) && /psi/.test(imp.kpi) && /lb/.test(imp.kpi), imp);
    await tab("flowfield", "Residuals"); await settle(1500); const badge = await ev(() => { const b = document.querySelector("#cfd-verdict"); return b && { v: b.dataset.verdict, t: b.innerText }; }), n = await canvases("cfd-residual-figure"); await shot("port_residuals");
    both("UX-CF4 CFD-03", "residuals", "the residual and the gas balance along the run", n >= 1 && (await canvases("cfd-integral-figure")) >= 1, n); both("UX-CF4", "badge", "converged, said in words", badge && ["converged", "floor"].includes(badge.v) && /Converged/.test(badge.t), badge);
    const one = await rows("#cfd-compare"); both("CFD-03 SOL-09", "port_one_dimensional", "beside the motor's one-dimensional numbers: mass flow, pressure and the core Mach number of every segment", one.length >= 6 && one.filter((r) => /aft end of segment/.test(r.text)).length === 4, one.map((r) => r.text));
    cov("CFD-03", "the engine's result is the one shown", v.case.source === "solid" && Math.abs(v.balance.mass) < 0.005, v.balance);
  });

  // ---------------------------------------------------------------- UX-CF2, CFD-04: the picture round the body
  await section("body_field", "CFD-04", async () => {
    await finished("body", { fresh: true }); await openTab("flowfield", "Field", 1800); const v = (await cfd()).results, look = await pixels(), drawn = await kinds(); await into("#cfd-view"); await shot("body_field");
    both("UX-CF2 CFD-04", "body_picture", "the flow round the body as a picture", look.colours > 40, look);
    const skin = await flow("({ V }) => V.state.mesh.outline.find((o) => o.kind === 'body').points"), L = v.body.length_m, D = v.body.diameter_m, tip = skin[0], wide = skin.reduce((a, p) => (p[1] > a[1] + 1e-9 ? p : a));
    both("UX-CF2 CFD-04", "body_drawn", "the rocket's outline is drawn, with its own length and radius", drawn.includes("body") && near(wide[1], D / 2, 2e-3) && Math.abs(tip[1]) < 0.02 * D, { drawn, tip, wide, L, D });
    await measure("body", [["length of the nose to the full width", [tip[0], 0], [wide[0], 0]], ["length of the rocket", [tip[0], 0], [tip[0] + L, 0]], ["radius of the rocket", [wide[0], 0], wide]], [[0.25 * L, 1.2 * D], [0.6 * L, 0.9 * D], [0.05 * L, 0.7 * D], [0.9 * L, 2 * D]]);
    cov("UX-CF2 CFD-04", "the value under the pointer is the engine's own", R.scale.body.probes.length === 4 && R.scale.body.probes.every((x) => near(x.page, x.engine, 5e-3)), R.scale.body.probes);
    await into("#cfd-along-cp"); await shot("pressure_along_body"); const cp = await text("#cfd-along-cp"); both("UX-CF2 CFD-04", "pressure_along_body", "the pressure along the body", (await canvases("cfd-along-cp")) >= 1 && /Pressure coefficient/.test(cp), cp);
  });

  // ---------------------------------------------------------------- UX-CF6: the drag table
  await section("table", "UX-CF6", async () => {
    await finished("body", { fresh: true, sent: false }); await openTab("aero", "Sweep", 1200); opened = null;
    const why = await ev(() => ({ off: document.querySelector("#aero-src-cd-cfd").disabled, why: (document.querySelector("#aero-src-cd-cfd-why") || {}).innerText || "", cna: (document.querySelector("#aero-src-cna-cfd-why") || {}).innerText || "" })); await shot("aero_before");
    both("UX-AE2 AER-04", "aero_unavailable_why", "without a table CFD cannot be chosen, and the page says why", why.off && /Flowfield Studio/.test(why.why) && /angle of attack/.test(why.cna), why);
    await openTab("flowfield", "Drag table", 1200); const v = (await cfd()).results, r = await rows("#cfd-drag-table"); await shot("drag_table");
    const shown = r.map((x) => x.text.split(" ").slice(0, 5).map(Number)); both("UX-CF6 CFD-04", "drag_table", "a row for every Mach number: the body's pressure drag and the whole rocket, beside the build-up", r.length === v.sweep.length && v.sweep.every((q, i) => shown[i][0] === q.mach && Math.abs(shown[i][1] - q.cd) < 6e-5 && Math.abs(shown[i][3] - q.total) < 6e-5 && Math.abs(shown[i][4] - q.build_up_total) < 6e-5), shown);
    both("UX-CF6 CFD-04", "drag_plot", "the same as curves", (await canvases("cfd-drag-plot-figure")) >= 1);
    const pick = v.sweep[1]; await change("#cfd-part-mach", String(pick.mach)); await settle(300); const parts = await rows("#cfd-parts"); await into("#cfd-drag-parts-figure"); await shot("drag_by_part");
    both("UX-CF6 CFD-04", "drag_by_part", "part by part at a chosen Mach number, with their sum", parts.length === pick.parts.filter((p) => !p.step).length + 1 && Math.abs(Number(parts[parts.length - 1].text.split(" ").pop().replace("−", "-")) - pick.cd) < 6e-5, parts.map((p) => p.text));
    const csv = await save("#cfd-save-table", "/v1/cfd/table"), lines = csv.f ? csv.f.toString("utf8").replace(/^\uFEFF/, "").trim().split(/\r?\n/) : []; both("UX-CF6", "drag_csv", "the table as a CSV file", csv.status === 200 && /\.csv$/.test(csv.name) && lines.length === v.sweep.length + 1 && near(Number(lines[1].split(",")[1]), v.sweep[0].cd, 1e-6), lines);
    await into("#cfd-drag-table"); const before = await text("#cfd-send-state"); await click("#cfd-send"); await settle(1200); const told = (await toasts()).join(" "); await clearToasts(); const after = await text("#cfd-send-state"), t = (await document_()).modules.aero.inputs.cfd;
    both("UX-CF6 AER-04", "send_to_aerodynamics", "the table goes into Aerodynamics", !!t && t.mach.length === v.sweep.filter((q) => q.converged).length && near(t.parts.reduce((a, p) => a + p.cd[0], 0), v.sweep[0].cd, 1e-9), t && t.mach);
    both("UX-CF6 AER-04", "send_said", "the page says that it was sent and that the flight changes only by a choice", /settled/.test(before) && before !== after && /Aerodynamics/.test(after) && /flight/i.test(after) && await ev(() => document.querySelector("#cfd-send").disabled), { before, after, told }); await shot("sent");
  });

  // ---------------------------------------------------------------- UX-AE2, AER-04: the curve on Aerodynamics
  await section("aero", "UX-AE2", async () => {
    await finished("body", { fresh: true }); await openTab("aero", "Sweep", 1500); await aeroSweep(); opened = null;
    const v = (await cfd()).results, c = await ev(() => { const all = document.querySelector('.page[data-page-id="aero"] .sheet:not([hidden])').innerText; return { text: all }; });
    both("UX-AE2 AER-04", "aero_curve", "the drag with the flow field's table is a curve of the sweep", /CFD/.test(c.text) && (await ev(() => [...document.querySelectorAll('.page[data-page-id="aero"] .sheet:not([hidden]) canvas')].filter((k) => k.width > 100).length)) >= 1, c.text.slice(0, 600)); await shot("aero_curve");
    const on = await ev(() => !document.querySelector("#aero-src-cd-cfd").disabled && document.querySelector("#aero-src-cna-cfd").disabled), note = await text("#aero-cfd-note"); both("UX-AE2 AER-04", "aero_choice", "CFD can be chosen for the drag, not for the normal force; what is in the table", on && /Mach numbers/.test(note), note);
    await click("#aero-src-cd-cfd"); await settle(1200); const st = (await api("GET", "/v1/aero/state")).body; await openTab("flowfield", "Drag table", 900); const said = await text("#cfd-send-state"); await shot("used_by_the_flight");
    both("UX-AE2 AER-04", "aero_choice_used", "the flight's drag is now the flow field's, and the Studio says so", st.flight_source.cd === "cfd" && st.flight_source.cna === "builtin" && /flight uses it/.test(said), { src: st.flight_source, said });
    const d = (await document_()).modules.design.inputs, nose = d.rocket.children[0].children.find((x) => x.type === "nose_cone"); nose.length_m *= 1.15; await api("POST", "/v1/project/inputs", { module: "design", inputs: d }); await refresh(); await openTab("aero", "Sweep", 1800);
    const warn = await text("#aero-source-card"); both("UX-AE2 AER-04", "aero_other_shape_said", "after a change of the rocket's outside the page says that the table belongs to another one", /outside changed/.test(warn), warn); await shot("aero_other_shape"); cov("AER-04", "the sweep's table is the flow field's", v.sweep.length >= 2);
  });

  // ---------------------------------------------------------------- UX-SM5, SOL-09: the Port flow tab of the Solid Motor page
  await section("port_tab", "UX-SM5", async () => {
    await finished("port", { fresh: true }); await openTab("solid", "Port flow", 2200); opened = null;
    const look = await portPixels(), facts = await text("#port-facts"); await into("#port-view"); await shot("port_tab");
    both("UX-SM5 SOL-09 CFD-03", "port_tab_viewer", "the flow in the port on the Solid Motor page, with its numbers", look.colours > 40 && /head end/.test(facts) && /Mach number/.test(facts) && (await rows("#port-core")).length === 4, { look, facts });
    await change("#port-field", "temperature_K"); await waitFor(() => document.querySelector("#port-bar").getAttribute("aria-label").includes("emperature"), null, 5000); await settle(400); const hot = await portPixels(), bar = await ev(() => document.querySelector("#port-bar").getAttribute("aria-label"));
    both("UX-SM5 SOL-09", "port_tab_field", "another quantity, with its colour bar", hot.h !== look.h && /emperature.*from .* to /.test(bar), bar); await change("#port-field", "mach");
    both("UX-SM5 SOL-09", "port_tab_core_flow_still", "the core flow curves are still below", (await canvases("solid-plot-core-mach")) >= 1 && await exists("#solid-portflow-table"));
    const opts = await ev(() => [...document.querySelector("#port-instant").options].map((o) => o.value)); await change("#port-instant", "start"); await settle(900); const asked = await text("#port-estimate");
    both("UX-SM5 SOL-09", "port_tab_instants", "the instant of the burn beside the picture: start, peak, end, an own time", ["start", "peak", "end", "custom"].every((x) => opts.includes(x)) && /cells/.test(asked), { opts, asked });
    await inputs("cfd", { mesh: "custom", cells: 2500, max_iterations: 60000 }); await settle(700); await change("#port-instant", "start"); await settle(700); await click("#port-run"); const on = await waitFor(() => window.__rs.shell.pages.get("solid").test.portflow.port.state.live, null, 60000); await sleep(1500);
    const a = await portPixels(), t = await text("#port-run-text"); await sleep(2500); const b = await portPixels(); await shot("port_tab_running"); await click("#port-stop"); await waitFor(() => !window.__rs.shell.pages.get("solid").test.portflow.port.state.live, null, 30000); await settle(1500); const v = await cfd();
    both("UX-SM5 SOL-09 CFD-03", "port_tab_run", "a run from here, live, and Stop keeps the flow", !!on && a.h !== b.h && /iteration/.test(t) && v.status === "solved" && v.results.case.instant === "start" && v.results.convergence.stopped === true && /Not converged|stopped/i.test(await text("#port-verdict")), { a, b, t, status: v.status, at: v.results && v.results.case.instant });
    await click("#port-studio"); await settle(1500); both("UX-SM5 UX-CF1", "port_tab_to_studio", "one click leads to the same flow in Flowfield Studio", await ev(() => location.hash === "#/flowfield") && (await cfd()).inputs.geometry_source === "solid" && (await kinds()).includes("grain")); await shot("port_in_studio");
  });

  // ---------------------------------------------------------------- UX-CF6: the files, for the two new cases
  await section("files", "UX-CF6", async () => {
    for (const [which, word] of [["port", /port/i], ["body", /rocket|body|outside/i]]) {
      await finished(which, { fresh: true }); await openTab("flowfield", "Export", 2500); await waitFor(() => !!document.querySelector("#cfd-picture canvas"), null, 15000); await shot(`export_${which}`);
      const png = await save("#cfd-save-png", "/v1/cfd/picture"), f = await flow("({ S }) => S.picture"), vtk = await save("#cfd-save-vtk", "/v1/cfd/vtk"); fs.writeFileSync(path.join(OUT, "ui", `T29_saved_picture_${which}.png`), png.f); R.screenshots.push(`T29_saved_picture_${which}.png`);
      both("UX-CF6", "png_header", `${which}: the saved picture says case, solver, model, cells and iterations, and that it is preliminary`, png.status === 200 && png.f.length > 20000 && word.test(f.header.case) && ["solver", "model", "cells", "iterations"].every((k) => f.header[k]) && /nonreacting/i.test(f.footer) && /preliminary/i.test(f.footer), { header: f.header, footer: f.footer });
      both("UX-CF6", "vtk", `${which}: the flow field as a VTK file`, vtk.status === 200 && vtk.f.subarray(0, 26).toString() === "# vtk DataFile Version 3.0" && vtk.f.length > 100000, { name: vtk.name, bytes: vtk.f && vtk.f.length });
    }
  });

  // ---------------------------------------------------------------- the three window sizes
  await section("windows", "UX-CF1", async () => {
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
      for (const [key, pid, t, which] of NEW_TABS) { await finished(which); await openTab(pid, t, 900); if (pid === "aero") await aeroSweep(); R.windows[size][key] = await look(w); if (!args.cdp && size === "1280x720") await shot(`small_${name(key)}`); }
    }
    await windowSize(0);
    const badly = Object.entries(R.windows).flatMap(([s, o]) => Object.entries(o).filter(([, r]) => r.sideways_px || r.cut_off.length).map(([k, r]) => `${s} ${k}: ${r.sideways_px} px, ${r.cut_off.join("; ")}`));
    cov("UX-CF1", "nothing is cut off or wider than its box in three window sizes", !badly.length, badly.slice(0, 12));
  });

  await section("contrast", "UX-CF1", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t29Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setPrefs({ theme: th, accent: "blue" });
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [key, pid, t, which] of NEW_TABS) {
        await finished(which); await openTab(pid, t, 1200); if (pid === "aero") await aeroSweep();
        const c = await ev(() => window.__t29Sample());
        agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(key);
        if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${key}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${key}: ${c.worst_line_where}`; }
        for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: key, ...f });
        if (th === "light" || (th === "hc-dark" && pid === "flowfield")) await shot(`${th}_${name(key)}`);
      }
      R.contrast[th] = agg; log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)} (${agg.worst_line_where})`);
    }
    await setPrefs({ theme: "dark", accent: "blue" });
  });

  await section("keyboard", "UX-CF1", async () => {
    for (const [key, pid, t, which] of NEW_TABS) {
      await finished(which); await openTab(pid, t, 900); if (pid === "aero") await aeroSweep();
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
    cov("UX-CF1", "every new page is walked with Tab", Object.values(R.keyboard.tabs).every((c) => c.focusable > 0 && c.reached === c.focusable));
  });

  await nav("home");
  cov("UX-CF1", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  R.stray_words = strays.length; R.strays = strays.slice(0, 12);
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.external_requests = ext.length;
  R.external_urls = ext.slice(0, 5);
  for (const id of ONLY ? [] : T29_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T29.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));                                                                             // the code this run belongs to, and the finished flow fields
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1).split(HOME).join("~") + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T29: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors, ${R.stray_words} stray words, ${R.external_requests} external requests`);
    for (const f of fails) log(`  failed: ${f}`);
    for (const e of R.all_console_errors.slice(0, 10)) log(`  console: ${e.slice(0, 300)}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T29: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: homeOut(String(e.message || e)).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
