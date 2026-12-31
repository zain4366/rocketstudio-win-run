#!/usr/bin/env node
// e2e_T28.cjs - T28 page run: Flowfield Studio (UX-CF1 to UX-CF4, UX-CF6; CFD-01, 02, 06 to 11; SET-07): inputs and estimates, a run on the graphics card with its live picture, Cancel and Stop, the
// viewer, residuals and forces, the three files; first and later visits, also during a run; three window sizes, contrast in four themes (T18's sampler), the keyboard walk, 0 console errors, 0 external requests.
// Playwright over CDP into the installed app's WebView2 window (source "webview2"), or a Chromium against the development sidecar (source "chrome-cloud", "chrome-github").
// Writes <out>/ui.json (what verify_T28 P1-P7 read) and screenshots in <out>/ui. One finished flow field comes from tools/run_T28.py e2edata (its path in <out>/logs/e2e_inputs.json); every other one is worked out on the way.
//
// Usage
//   node e2e_T28.cjs --cdp 9333 --out results/T28 --source webview2
//   node e2e_T28.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--inputs FILE] [--only section,section]
// Sections: switch inputs run field residuals export processor windows contrast keyboard. Exit 0 when the run finished (verify_T28 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T28");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const ROOT = path.resolve(__dirname, "..", "..");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// verify_T28 NEW_TABS and WINDOWS: [key, page, tab]
const NEW_TABS = ["Field", "Residuals", "Export"].map((t) => [`flowfield/${t}`, "flowfield", t]);
const WINDOWS = ["1280x720", "1536x864", "1920x1080"];
const T28_IDS = ["UX-CF1", "UX-CF2", "UX-CF3", "UX-CF4", "UX-CF6", "CFD-01", "CFD-02", "CFD-06", "CFD-07", "CFD-08", "CFD-09", "CFD-10", "CFD-11", "SET-07"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T28 P3 says "as T18")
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
  const shot = async (name) => { const f = `T28_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); };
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
  const flow = (fn, arg) => ev(`(async () => { const pg = window.__rs.shell.pages.get("flowfield"), T = pg.test, V = T.view, arg = ${JSON.stringify(arg === undefined ? null : arg)}; return (${fn})({ pg, T, V, S: T.state }, arg); })()`);
  const cfd = async () => (await api("GET", "/v1/cfd/page")).body;
  /** The finished flow field of the draft mesh, made before this run (run_T28.py e2edata). */
  const finished = async (t = "Field", ms = 900) => { const r = await api("POST", "/v1/project/open", { text: IN.project, filename: "Flow example.rocketstudio", discard: true }); if (r.status !== 200) throw new Error(`open: ${JSON.stringify(r.body).slice(0, 200)}`); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await openTab("flowfield", t, ms); };
  /** A new project with the Nozzle page's own first nozzle, solved, and a flow field with these inputs. */
  const nozzle = async (set = {}, { run = true } = {}) => {
    await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await api("POST", "/v1/project/settings", { mode: "full" });
    await api("POST", "/v1/project/inputs", { module: "nozzle", inputs: (await api("GET", "/v1/nozzle/defaults")).body.standalone }); if (run) await solve("nozzle");
    await api("POST", "/v1/cfd/create", {}); if (Object.keys(set).length) { const r = await api("POST", "/v1/project/inputs", { module: "cfd", set }); if (r.status !== 200) throw new Error(`cfd inputs: ${JSON.stringify(r.body).slice(0, 200)}`); }
    await refresh(); await settle(400); };
  const est = () => ev(() => Object.fromEntries([...document.querySelectorAll("#cfd-estimate dd")].map((e) => [e.dataset.est, e.innerText.trim()])));
  const inp = async () => (await cfd()).inputs;
  const topButton = (re) => ev((s) => { const b = [...document.querySelectorAll(".top-right button")].find((x) => new RegExp(s).test(x.textContent.trim())); if (!b || b.disabled) return false; b.click(); return true; }, re);
  const running = () => flow("({ T }) => T.run.running()");
  const ended = async (ms = 240000) => { const ok = await waitFor(() => !window.__rs.shell.pages.get("flowfield").test.run.running(), null, ms, 250); await settle(1200); return ok; };
  /** What the field's canvas shows, drawn once more and read at 160 x 90. */
  const pixels = () => flow(`({ V }) => { V.paint(); const o = document.createElement("canvas"); o.width = 160; o.height = 90; const g = o.getContext("2d"); g.drawImage(V.el.querySelector(".ff-field"), 0, 0, 160, 90); g.drawImage(V.canvas, 0, 0, 160, 90); const d = g.getImageData(0, 0, 160, 90).data, s = new Set(); let h = 0; for (let i = 0; i < d.length; i += 4) { s.add((d[i] >> 3) * 1024 + (d[i + 1] >> 3) * 32 + (d[i + 2] >> 3)); h = (h * 31 + d[i] + d[i + 1] * 3 + d[i + 2] * 7) >>> 0; } return { colours: s.size, h }; }`);
  const canvasAt = (x, r) => flow(`async ({ V }, [x, r]) => { V.canvas.scrollIntoView({ block: "center" }); await new Promise((f) => setTimeout(f, 120)); const b = V.canvas.getBoundingClientRect(), k = b.width / V.canvas.width, [px, py] = V.toPx(x, r); return [b.left + px * k, b.top + py * k]; }`, [x, r]);

  await ready();
  await setPrefs({ theme: "dark", accent: "blue", unit_system: "SI", unit_overrides: {} });

  // ---------------------------------------------------------------- first and later visits (before anything else has shown the page)
  await section("switch", "UX-CF1", async () => {
    const r = await api("POST", "/v1/project/open", { text: IN.project, filename: "Flow example.rocketstudio", discard: true }); if (r.status !== 200) throw new Error(`open: ${JSON.stringify(r.body).slice(0, 200)}`);
    await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await sleep(2500);                                // the pages load ahead when the window is idle
    for (const [key, , t] of NEW_TABS) R.page_switch[key] = { first_ms: t === "Field" ? await nav("flowfield") : await tab("flowfield", t), later_ms: [], ...(await settle(1500), {}) };
    for (let i = 0; i < 6; i++) for (const [key, , t] of NEW_TABS) {
      if (t === "Field") { await tab("flowfield", "Field"); await settle(150); await nav("nozzle"); await settle(250); R.page_switch[key].later_ms.push(await nav("flowfield")); } else R.page_switch[key].later_ms.push(await tab("flowfield", t));
      await settle(350);
    }
    log(`page switch: ${Object.entries(R.page_switch).map(([k, v]) => `${k} ${v.first_ms.toFixed(0)} then ${Math.max(...v.later_ms).toFixed(0)} ms`).join(", ")}`);
    cov("UX-CF1", "the page opens and changes its tabs within the time (P2 has the numbers)", Object.values(R.page_switch).every((x) => x.later_ms.length >= 5));
  });

  // ---------------------------------------------------------------- UX-CF1: inputs, live cells, memory and time, the graphics card
  await section("inputs", "UX-CF1", async () => {
    await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await openTab("flowfield", "Field", 1500);
    const cases = await ev(() => [...document.querySelectorAll("#cfd-cases .ff-case")].map((e) => ({ name: e.querySelector(".ff-case-name").textContent, off: e.querySelector("input").disabled, on: e.querySelector("input").checked, why: (e.querySelector(".ff-case-why") || {}).textContent || "" })));
    both("UX-CF1 CFD-01", "case_picker", "the cases to choose from, the project's nozzle chosen", cases.length >= 3 && cases.filter((c) => c.on).length === 1 && cases[0].on && !cases[0].off, cases);
    both("UX-CF1", "unavailable_cases_say_why", "a case that is not built says so", cases.filter((c) => c.off).length === 2 && cases.filter((c) => c.off).every((c) => c.why.length > 20), cases);
    const none = await text("#cfd-empty"), but = await ev(() => { const b = document.getElementById("primary"); return b ? { off: b.disabled || b.getAttribute("aria-disabled") === "true", title: b.title || b.getAttribute("aria-description") || "" } : null; });
    cov("UX-CF1", "without a nozzle the page says what is missing and leads there", /nozzle/i.test(none) && await exists("#cfd-source a[href='#/nozzle']"), { none, but }); await shot("no_nozzle");

    await nozzle(); await waitFor(() => /\d/.test((document.querySelector("#cfd-estimate") || {}).innerText || ""), null, 15000); await settle(400);
    const source = await text("#cfd-source"); both("UX-CF1", "source_shown", "where contour and gas come from, with a link", /Cone/.test(source) && /Nozzle page/.test(source), source);
    const seen = [];
    for (const [label, key, cells] of [["Draft", "draft", 6000], ["Coarse", "coarse", 25000], ["Medium", "medium", 100000], ["Fine", "fine", 200000]]) {
      await seg("in-cfd-mesh", label); await waitFor((n) => { const e = document.querySelector('#cfd-estimate [data-est="cells"]'); return e && Math.abs(Number(e.textContent.split(" ")[0].replaceAll(",", "")) / n - 1) < 0.06; }, cells, 8000);
      { const x = await est(); seen.push({ key, stored: (await inp()).mesh, preset: cells, shown: x.cells, ...x }); }
    }
    const n = (x) => Number(String(x).split(" ")[0].replaceAll(",", "")), mb = (x) => parseFloat(x) * (/GB/.test(x) ? 1000 : 1);
    both("UX-CF1 CFD-08", "mesh_presets_live", "each preset at once with its cells", seen.every((s) => s.stored === s.key && Math.abs(n(s.shown) / s.preset - 1) < 0.05) && seen.length === 4, seen);
    both("UX-CF1 CFD-08 SET-07", "memory_estimate", "memory of the mesh beside the limit", seen.every((s, k) => mb(s.memory) > 0 && (!k || mb(s.memory) > mb(seen[k - 1].memory)) && /%/.test(s.limit)), seen);
    await seg("in-cfd-mesh", "Own"); await waitFor(() => !!document.querySelector("#in-cfd-cells"), null, 5000); await change("#in-cfd-cells", "12000"); await settle(700);
    const own = { e: await est(), i: await inp() }; both("UX-CF1 CFD-08", "mesh_custom", "an own number of cells", own.i.mesh === "custom" && own.i.cells === 12000 && Math.abs(n(own.e.cells) / 12000 - 1) < 0.05, own);
    await change("#in-cfd-cells", "10"); const wrong = await ev(() => { const f = document.querySelector("#in-cfd-cells").closest(".field"); return f ? f.innerText : ""; });
    both("UX-CF1", "wrong_input_said", "too few cells are refused beside the field", /2,?000|least|between/i.test(wrong) && (await inp()).cells === 12000, { wrong, cells: (await inp()).cells });
    await seg("in-cfd-mesh", "Draft"); await settle(700);
    await waitFor(() => { const e = document.querySelector('#cfd-estimate [data-est="time"]'); return e && /\d|second/.test(e.textContent); }, null, 60000, 400);
    const e = await est(); both("UX-CF1 SET-07", "time_estimate", "how long the run will take, from a short measurement on this card", /\d (s|min|h)|second/.test(e.time) && n(e.iterations.replace("about ", "")) > 1000, e);
    const card = await text("#cfd-adapter"), info = await ev(async () => { const a = await navigator.gpu.requestAdapter(); return a ? { vendor: a.info.vendor, description: a.info.description, device: a.info.device, architecture: a.info.architecture } : null; });
    R.adapter = card.replace(/\s+/g, " ").trim(); both("UX-CF1 SET-07", "adapter_shown", "the graphics card before the run", card.length > 3 && info && [info.vendor, info.architecture, info.device].filter(Boolean).some((x) => card.toLowerCase().includes(x.toLowerCase())), { card, info });
    await click("#cfd-adapter-help summary"); const help = await text("#cfd-adapter-help"); await into("#card-cfd-gpu"); await shot("graphics_card");
    both("UX-CF1 SET-07", "adapter_help", "how to choose the other graphics card in Windows, and that the app never does it", /Windows Settings/.test(help) && /WebView2/.test(help) && /High performance/.test(help) && /never changes/.test(help), help);

    await seg("in-cfd-model", "Laminar"); const lam = await inp(); await seg("in-cfd-model", "Inviscid"); both("UX-CF1 CFD-02", "model_picker", "inviscid or laminar", lam.model === "laminar" && (await inp()).model === "euler" && /Turbulent/.test(await text("#card-cfd-solver")), { lam: lam.model });
    await seg("in-cfd-start", "Sudden"); await settle(500); await change("#in-cfd-t_end_s", "0.5 ms"); const sud = await inp(), hid = await exists("#in-cfd-max_iterations"); await seg("in-cfd-start", "Steady"); await settle(400);
    both("UX-CF1 CFD-01", "start_picker", "steady, or a sudden start with its time", sud.start === "sudden" && near(sud.t_end_s, 5e-4) && !hid && (await inp()).start === "steady", sud);
    await change("#in-cfd-max_iterations", "9000"); await change("#in-cfd-orders", "5"); const lim = await inp(); both("UX-CF1 CFD-07", "limits", "most iterations and how far the residual has to fall", lim.max_iterations === 9000 && lim.orders === 5, lim);
    await page.keyboard.press("Control+z"); await settle(900); const back = await inp(); both("UX-CF1", "undo", "Ctrl and Z takes the last change back", back.orders === 4 && back.max_iterations === 9000 && /4/.test(await ev(() => document.querySelector("#in-cfd-orders").value)), back);
    await seg("in-cfd-ambient", "Own"); await settle(400); await change("#in-cfd-ambient_p_Pa", "0 Pa"); await settle(700); const low = await text("#cfd-estimate"); cov("UX-CF1 CFD-01", "a plume into a vacuum is refused with the reason", /vacuum/i.test(low) && /nozzle alone/i.test(low), low); await seg("in-cfd-ambient", "The engine"); await settle(500);
    const l0 = (await est()).limit; await setPrefs({ gpu: { memory_percent: 40 } }); await waitFor(() => /40 %/.test(document.querySelector("#cfd-estimate").innerText), null, 8000); const l1 = (await est()).limit; await setPrefs({ gpu: { memory_percent: 70 } }); await settle(500);
    both("SET-07 UX-CF1", "settings_live", "the memory limit of Settings, GPU holds at once", /70 %/.test(l0) && /40 %/.test(l1), { l0, l1 });
    // a computer without a usable graphics card: the browser's answer is replaced by "none"
    await ev(async () => { const p = Object.getPrototypeOf(navigator.gpu); window.__ask = p.requestAdapter; p.requestAdapter = async () => null; await window.__rs.shell.pages.get("flowfield").test.findCard(true); }); await settle(800);
    const gone = { said: await text("#cfd-no-adapter"), where: await ev(() => document.querySelector("#in-cfd-where [aria-checked=true]").textContent) }; await into("#card-cfd-gpu"); await shot("no_graphics_card");
    both("SET-07 UX-CF1", "no_adapter_said", "without a graphics card the page says so and offers the processor", /graphics card/i.test(gone.said) && /driver/.test(gone.said) && gone.where === "Processor", gone);
    await ev(() => { Object.getPrototypeOf(navigator.gpu).requestAdapter = window.__ask; }); await click("#cfd-no-adapter button"); await settle(900); cov("SET-07", "looking again finds the card", (await text("#cfd-adapter")).length > 3 && !await exists("#cfd-no-adapter"));
  });

  // ---------------------------------------------------------------- CFD-01, 07: a run on the graphics card
  await section("run", "CFD-01", async () => {
    await nozzle({ mesh: "draft", max_iterations: 200000 }, { run: false }); await openTab("flowfield", "Field", 1500);
    if (!await topButton("^Start CFD")) throw new Error("Start CFD cannot be pressed");
    const live = await waitFor(() => window.__rs.shell.pages.get("flowfield").test.state.live, null, 90000); await settle(1500);
    const p1 = await pixels(), t1 = await text("#cfd-run-text"), f1 = await ev(() => Number(document.querySelector("#cfd-run-bar").getAttribute("aria-valuenow"))); await sleep(3500);
    const p2 = await pixels(), t2 = await text("#cfd-run-text"); await shot("running");
    both("UX-CF1 CFD-01", "run_live", "the picture changes while the flow is worked out; the nozzle was solved first", !!live && p1.colours > 20 && p1.h !== p2.h && (await status()).modules.nozzle.status === "solved", { p1, p2 });
    both("UX-CF1 CFD-07", "run_progress", "iteration, how far the residual fell, a progress bar and the top bar's percentage", /iteration [\d,]+/.test(t1) && t1 !== t2 && /powers of ten/.test(t2) && f1 >= 0 && f1 < 100 && await ev(() => /%/.test(document.querySelector(".top-right").innerText)), { t1, t2, f1 });
    const sw = [];
    for (let i = 0; i < 6; i++) { sw.push(await nav("nozzle")); await sleep(500); sw.push(await nav("flowfield")); await sleep(500); }
    R.while_running = { switch_ms: sw }; await tab("flowfield", "Residuals"); await sleep(2500); const curve = await canvases("cfd-residual-figure"); await shot("running_residuals"); await tab("flowfield", "Field");
    both("UX-CF1 UX-CF4", "page_usable_while_running", "other pages and tabs open during the run, the residual is drawn as it falls", await running() && curve >= 1 && sw.length === 12, { sw: sw.map(Math.round), curve });
    await topButton("^Cancel"); await ended(20000); const c = await cfd();
    both("UX-CF1", "run_cancel", "Cancel ends the run and leaves nothing", !await running() && !c.results && c.status !== "solved" && !await exists(".ff-run"), { status: c.status });
    await api("POST", "/v1/project/inputs", { module: "cfd", set: { max_iterations: 300 } }); await refresh(); await settle(700); await topButton("^Start CFD"); await sleep(1500); await ended();
    const v = await cfd(), badge = await ev(() => { const b = document.querySelector("#cfd-badge"); return b && { v: b.dataset.verdict, t: b.innerText }; }), k = await text("#cfd-kpis"); await shot("not_converged");
    both("UX-CF1 CFD-01", "run_finishes", "at its end the engine has the flow field and the page its numbers", v.status === "solved" && v.results.solver.id === "webgpu" && v.results.convergence.iterations === 300 && /5,9\d\d|6,0\d\d/.test(k), { status: v.status, k });
    both("UX-CF4 CFD-07", "badge_not_converged", "a run that ended too early says so everywhere", badge && badge.v === "not_converged" && /Not converged/.test(badge.t) && v.warnings.some((w) => /not converged/.test(w)), { badge, w: v.warnings });
    // Stop and keep, on a sudden start
    await api("POST", "/v1/project/inputs", { module: "cfd", set: { start: "sudden", t_end_s: 0.002 } }); await refresh(); await settle(900);
    both("UX-CF1", "stale_flag", "after a change the old picture is marked as old", (await cfd()).status === "stale" && /changed/.test(await text("#cfd-stale")) && await ev(() => document.querySelector('.page[data-page-id="flowfield"] .results').classList.contains("stale") && /again/.test(document.querySelector(".top-right").innerText)));
    await topButton("^Start CFD"); await waitFor(() => window.__rs.shell.pages.get("flowfield").test.state.live, null, 60000); await sleep(2500); const words = await text("#cfd-run"); await click("#cfd-stop"); await ended(20000);
    const s = await cfd(); cov("CFD-01 CFD-07", "a sudden start is followed in time; Stop keeps what there is and says so", /ms/.test(words) && s.status === "solved" && s.results.case.start === "sudden" && s.results.convergence.stopped === true && s.results.convergence.verdict === "not_ended" && s.results.convergence.time_reached_s > 0, { words, c: s.results && s.results.convergence.verdict });
    await shot("sudden_start");
  });

  // ---------------------------------------------------------------- UX-CF2: the picture
  await section("field", "UX-CF2", async () => {
    await finished(); const page0 = await cfd(), fields = page0.choices.fields, looks = [];
    for (const f of fields) {
      await change("#cfd-field", f.id); await waitFor((id) => { const t = window.__rs.shell.pages.get("flowfield").test; return t.state.fields.has(id) && t.view.state.values === t.state.fields.get(id); }, f.id, 8000); await settle(250);
      looks.push({ id: f.id, ...(await pixels()), bar: await ev(() => document.querySelector("#cfd-bar").getAttribute("aria-label")) }); if (/pressure_Pa|density_gradient|temperature_K/.test(f.id)) { await into("#cfd-view"); await shot(`field_${f.id.toLowerCase()}`); }
    }
    both("UX-CF2 CFD-06", "field_every", "pressure, Mach number, density, temperature, pressure coefficient, velocities and the density gradient", ["mach", "pressure_Pa", "density_kg_m3", "temperature_K", "pressure_coefficient", "speed_m_s", "density_gradient"].every((x) => looks.some((l) => l.id === x)) && looks.every((l) => l.colours > 20) && new Set(looks.map((l) => l.h)).size === looks.length, looks);
    both("UX-CF2 CFD-06", "colour_bar", "a colour bar with name, unit and range for each", looks.every((l) => /from .* to /.test(l.bar)) && /MPa|bar|Pa/.test(looks.find((l) => l.id === "pressure_Pa").bar) && await ev(() => { const c = document.querySelector("#cfd-bar"), d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data, s = new Set(); for (let i = 0; i < d.length; i += 4) if (d[i + 3]) s.add(d[i] * 65536 + d[i + 1] * 256 + d[i + 2]); return s.size > 50; }), looks.map((l) => l.bar));
    await change("#cfd-field", "pressure_Pa"); await settle(500); await setPrefs({ unit_system: "Imperial" }); await settle(900); const imp = { bar: await ev(() => document.querySelector("#cfd-bar").getAttribute("aria-label")), kpi: await text("#cfd-kpis"), len: await flow("({ V }) => V.state.length.unit") }; await shot("imperial"); await setPrefs({ unit_system: "SI" }); await settle(700);
    both("UX-CF2 CFD-06", "field_units", "picture, colour bar and scales in the units of Settings", /psi/.test(imp.bar) && imp.len === "in", imp); feat("units", /lbf/.test(imp.kpi) && /MPa/.test(await ev(() => document.querySelector("#cfd-bar").getAttribute("aria-label"))), imp);
    await change("#cfd-field", "mach"); await settle(400);
    const maps = await ev(() => [...document.querySelectorAll("#flow-colours select option")].map((o) => o.value)), m0 = await pixels(); await change("#flow-colours select", "magma"); await settle(300); const m1 = await pixels();
    both("UX-CF2 CFD-06", "colormap_picker", "other colours at once", maps.length >= 5 && m0.h !== m1.h, maps); await change("#flow-colours select", "viridis");
    await change("#cfd-field", "density_gradient"); await settle(500); both("UX-CF2 CFD-06", "shock_colormap", "the app's own colours for shock waves, by name", await ev(() => { const s = document.querySelector("#flow-colours select"); return s.value === "contrail" && s.selectedOptions[0].textContent.length > 3; }), maps); await change("#cfd-field", "mach"); await settle(400);
    // range lock
    await ev(() => document.querySelector("#flow-colours").scrollIntoView({ block: "center" })); const r0 = await flow("({ V }) => [...V.state.range]");
    await ev(() => { const c = [...document.querySelectorAll("#flow-colours label")].find((l) => /Lock/.test(l.textContent)).querySelector("input"); c.click(); }); await settle(300);
    await ev(() => { const [a, b] = document.querySelectorAll("#flow-colours .cmap-num"); a.value = "1"; a.dispatchEvent(new Event("change", { bubbles: true })); b.value = "2"; b.dispatchEvent(new Event("change", { bubbles: true })); }); await settle(400);
    const r1 = await flow("({ V }) => [...V.state.range]"); await change("#cfd-field", "temperature_K"); await settle(300); await change("#cfd-field", "mach"); await settle(400); const r2 = await flow("({ V }) => [...V.state.range]");
    await ev(() => { const c = [...document.querySelectorAll("#flow-colours label")].find((l) => /Lock/.test(l.textContent)).querySelector("input"); c.click(); }); await settle(400); const r3 = await flow("({ V }) => [...V.state.range]");
    both("UX-CF2 CFD-06", "range_lock", "a locked range stays when the picture changes, and lets go again", r1[0] === 1 && r1[1] === 2 && r2[0] === 1 && r2[1] === 2 && r3[1] === r0[1], { r0, r1, r2, r3 });
    // overlays
    const q0 = await pixels(); await change("#cfd-streamlines", true); await waitFor(() => (window.__rs.shell.pages.get("flowfield").test.view.state.streams || []).length > 0, null, 8000); await settle(300); const q1 = await pixels(), ns = await flow("({ V }) => V.state.streams.length"); await into("#cfd-view"); await shot("streamlines");
    both("UX-CF2 CFD-06", "streamlines", "streamlines on and off", ns >= 5 && q1.h !== q0.h, { ns }); await change("#cfd-streamlines", false);
    await change("#cfd-mesh", true); await settle(300); const q2 = await pixels(); await click("#cfd-fit-nozzle"); await settle(300); await shot("mesh"); await change("#cfd-mesh", false); await click("#cfd-fit"); await settle(300); const q3 = await pixels();
    both("UX-CF2 CFD-08", "mesh_overlay", "the mesh over the picture", q2.h !== q0.h && q3.h === q0.h, { q0, q2, q3 });
    await change("#cfd-mirror", false); await settle(400); const q4 = await pixels(); await shot("half"); await change("#cfd-mirror", true); await settle(400); const q5 = await pixels(); both("UX-CF2", "mirror", "the mirror image on and off", q4.h !== q0.h && q5.h === q0.h, { q0, q4, q5 });
    // zoom, pan, reset: by mouse and by keys
    const v0 = await flow("({ V }) => ({ ...V.state.view })"), [cx, cy] = await canvasAt(v0.x, v0.r); await page.mouse.move(cx, cy); await page.mouse.wheel(0, -400); await settle(300); const v1 = await flow("({ V }) => ({ ...V.state.view })");
    await page.mouse.down(); await page.mouse.move(cx + 60, cy + 20, { steps: 4 }); await page.mouse.up(); await settle(250); const v2 = await flow("({ V }) => ({ ...V.state.view })"); await click("#cfd-zoom-out"); const v3 = await flow("({ V }) => ({ ...V.state.view })");
    await ev(() => document.querySelector("#cfd-view-canvas").focus()); await page.keyboard.press("ArrowRight"); await page.keyboard.press("+"); await settle(200); const v4 = await flow("({ V }) => ({ ...V.state.view })");
    both("UX-CF2", "zoom_pan", "wheel, drag, buttons and keys move the picture", v1.scale > v0.scale * 1.5 && v2.x < v1.x && v2.r > v1.r && v3.scale < v2.scale && v4.x > v3.x && v4.scale > v3.scale, { v0, v1, v2, v3, v4 });
    await page.keyboard.press("0"); await settle(250); const v5 = await flow("({ V }) => ({ ...V.state.view })"); both("UX-CF2", "reset_view", "0 or the button shows everything again", near(v5.scale, v0.scale, 1e-6) && near(v5.x, v0.x, 1e-6), { v0, v5 });
    both("CFD-11 UX-CF2", "label_preliminary", "the page says nonreacting and preliminary beside the picture", /nonreacting/i.test(await text("#cfd-label")) && /preliminary/i.test(await text("#cfd-label")), await text("#cfd-label"));

    // to scale: lengths of the drawing in pixels against the engine's metres, all with one scale (P6)
    const spec = page0.results.mesh, sizes = [["throat radius", [0, 0], [0, spec.throat_radius_m]], ["exit radius", [spec.exit_x_m, 0], [spec.exit_x_m, spec.exit_radius_m]], ["throat to exit", [0, 0], [spec.exit_x_m, 0]], ["exit diameter", [spec.exit_x_m, -spec.exit_radius_m], [spec.exit_x_m, spec.exit_radius_m]]];
    // where the wall is really drawn: the bright line's outermost pixel above the axis in the overlay, at the throat and just before the exit
    const wall = await flow(`({ V }, xs) => { V.state.mark = null; V.paint(); const c = V.canvas, g = c.getContext("2d"); return xs.map((x) => { const [px, p0] = V.toPx(x, 0), col = g.getImageData(Math.round(px), 0, 1, Math.round(p0) - 3).data; let a = -1, b = -1; for (let y = V.state.box[1] + 2; y < Math.round(p0) - 3; y++) if (col[4 * y + 3] > 150) { if (a < 0) a = y; b = y; } else if (a >= 0) break; return { mid: a < 0 ? null : (a + b + 1) / 2, axis: p0 }; }); }`, [0, spec.exit_x_m * 0.6]);
    const { px_per_m, ends } = await flow("({ V }, s) => ({ px_per_m: V.state.view.scale, ends: s.map(([, a, b]) => [V.toPx(...a), V.toPx(...b)]) })", sizes), at6 = await flow("({ V }, x) => { const m = V.state.mesh, w = m.columns + 1; let best = 0; for (let i = 0; i <= m.exit_column; i++) if (Math.abs(m.nodes[2 * (m.wall_row * w + i)] - x) < Math.abs(m.nodes[2 * (m.wall_row * w + best)] - x)) best = i; return m.nodes[2 * (m.wall_row * w + best) + 1]; }", spec.exit_x_m * 0.6);
    R.scale = { px_per_m, rows: sizes.map(([what, a, b], i) => ({ what, size_m: Math.hypot(b[0] - a[0], b[1] - a[1]), drawn_px: Math.hypot(ends[i][1][0] - ends[i][0][0], ends[i][1][1] - ends[i][0][1]) })), wall_drawn: wall, probes: [] };
    cov("UX-CF2 CFD-06", "the wall is drawn where the engine's contour is (to a pixel or two)", wall.every((w) => w.mid !== null) && Math.abs((wall[0].axis - wall[0].mid) - spec.throat_radius_m * px_per_m) < 2.5 && Math.abs((wall[1].axis - wall[1].mid) - at6 * px_per_m) < 2.5, { wall, px_per_m, at6 });
    // probes: the hover's value and the click's against the engine's own answer
    const pts = [[spec.exit_x_m * 0.5, 0.2 * spec.throat_radius_m], [spec.exit_x_m * 1.5, 0.3 * spec.exit_radius_m], [-spec.throat_radius_m, 0.3 * spec.throat_radius_m], [0, 0.5 * spec.throat_radius_m]];
    for (const [x, r] of pts) {
      const [a, b] = await canvasAt(x, r); await page.mouse.move(a, b); await settle(150); const hov = await ev(() => { const e = document.querySelector("#cfd-hover"); return e && Number(e.dataset.value); });
      await page.mouse.click(a, b); await waitFor(([x, r]) => { const q = window.__rs.shell.pages.get("flowfield").test.state.probe; return q && Math.hypot(q.x - x, q.r - r) < 1e-3; }, [x, r], 5000);
      const q = await flow("({ S }) => S.probe && { x: S.probe.x, r: S.probe.r, v: S.probe.d.values, inside: S.probe.d.inside }"), own = (await api("POST", "/v1/cfd/probe", { x_m: q.x, r_m: q.r })).body;
      R.scale.probes.push({ what: `Mach number at x ${(1000 * q.x).toFixed(1)} mm, r ${(1000 * q.r).toFixed(1)} mm`, page: hov, engine: own.values.mach });
    }
    const shown = await text("#cfd-probe-facts"); await into("#cfd-point-figure"); await shot("probe");
    both("UX-CF2 CFD-06", "probe", "a click reads every quantity at that point; a place can be typed too", /Mach number/.test(shown) && /Temperature/.test(shown) && R.scale.probes.length >= 3 && R.scale.probes.every((x) => near(x.page, x.engine, 5e-3)), { shown, probes: R.scale.probes });
    await change("#in-cfd-probe-x", "5 mm"); await settle(500); cov("UX-CF2", "a typed place is read", near(await flow("({ S }) => S.probe.x"), 0.005, 1e-9));
    await seg("cfd-tool", "Line"); const [ax, ay] = await canvasAt(spec.exit_x_m * 0.9, 0), [bx, by] = await canvasAt(spec.exit_x_m * 3, 0); await page.mouse.move(ax, ay); await page.mouse.down(); await page.mouse.move((ax + bx) / 2, ay + 4, { steps: 5 }); await page.mouse.move(bx, by, { steps: 5 }); await page.mouse.up(); await waitFor(() => !!document.querySelector("#cfd-line-plot"), null, 8000); await settle(500);
    const line = await flow("({ S }) => S.line && { a: S.line.a, b: S.line.b, n: S.line.d.distance_m.length, ok: S.line.d.fields.mach.filter((x) => x !== null).length }"); await into("#cfd-line-figure"); await shot("line_probe"); await seg("cfd-tool", "Point");
    both("UX-CF2", "line_probe", "a line drawn across the flow gives its plot", line && line.n === 300 && line.ok > 250 && line.b[0] > line.a[0] && (await canvases("cfd-line-plot")) >= 1, line);
  });

  // ---------------------------------------------------------------- UX-CF4: residuals, forces, screening
  await section("residuals", "UX-CF4", async () => {
    await finished("Residuals", 1600); const v = await cfd(), c = v.results.convergence;
    both("UX-CF4 CFD-07", "residual_plot", "the residual on a logarithmic scale", (await canvases("cfd-plot-residual")) >= 1 && c.history.residual.length > 50 && Math.max(...c.history.residual) / Math.min(...c.history.residual) > 1000);
    both("UX-CF4 CFD-07", "integral_plot", "thrust and Mach number along the run", (await canvases("cfd-plot-thrust")) >= 1 && (await canvases("cfd-plot-mach")) >= 1);
    const b = await ev(() => ({ v: document.querySelector("#cfd-verdict").dataset.verdict, t: document.querySelector("#cfd-verdict").innerText, facts: document.querySelector("#cfd-convergence").innerText })); await shot("residuals");
    both("UX-CF4 CFD-07", "badge_converged", "converged, with iterations, fall of the residual, flow balance, cells and the card", ["converged", "floor"].includes(b.v) && /Converged/.test(b.t) && /Iterations/.test(b.facts) && /Flow out less flow in/.test(b.facts) && /Cells/.test(b.facts) && b.facts.includes(v.results.solver.adapter), b);
    const f = await rows("#cfd-forces"), sum = v.results.forces.rows; await into("#cfd-forces-figure"); await shot("forces");
    both("UX-CF4 CFD-10", "forces_table", "axial and normal force and pitching moment of every part, pitch damping, and the parts add up", f.length === sum.length && f.length >= 4 && /Pitch damping/.test(await text("#cfd-forces-figure")) && near(sum.slice(0, -1).reduce((a, r) => a + r.axial_N, 0), sum[sum.length - 1].axial_N, 1e-3), f.map((r) => r.text));
    const s = await rows("#cfd-screening"); await into("#cfd-screening-figure"); await shot("screening");
    both("UX-CF4 CFD-07", "screening", "flow separation judged at the throat, in the expansion section and at the exit", s.length === 3 && ["Throat", "Expansion", "Exit"].every((w, i) => s[i].text.startsWith(w)) && s.every((r) => /Attached|Separation likely/.test(r.text)), s.map((r) => r.text));
    const w = await text("#cfd-warnings"); both("UX-CF4 CFD-07", "warnings", "the warnings of the flow field, also counted at the top", v.warnings.length > 0 && v.warnings.every((x) => w.includes(x.slice(0, 40))) && /\d+ warning/.test(await text('.page[data-page-id="flowfield"] .state-badges')), w);
    cov("CFD-10 UX-CF4", "beside one-dimensional flow", (await rows("#cfd-compare")).length >= 4 && /One-dimensional/.test(await text("#cfd-compare")));
  });

  // ---------------------------------------------------------------- UX-CF3, CF6: picture, VTK, CSV
  await section("export", "UX-CF6", async () => {
    await finished("Export", 2500); await waitFor(() => !!document.querySelector("#cfd-picture canvas"), null, 15000); await shot("export");
    const save = async (sel, route) => { const wait = page.waitForResponse((r) => r.url().includes(route) && r.request().method() === "POST", { timeout: 30000 }); await click(sel); const r = await wait, b = await r.json(); await settle(500); const f = b.path && fs.existsSync(b.path) ? fs.readFileSync(b.path) : null; const told = (await toasts()).join(" "); await clearToasts(); return { status: r.status(), name: b.path && path.basename(b.path), f, told }; };
    const png = await save("#cfd-save-png", "/v1/cfd/picture"), facts = await flow("({ S }) => S.picture");
    // ink in the places of the saved file itself
    const paint = await ev(async ([b64, places]) => { const raw = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)), bmp = await createImageBitmap(new Blob([raw], { type: "image/png" })), c = document.createElement("canvas"); c.width = bmp.width; c.height = bmp.height; const g = c.getContext("2d"); g.drawImage(bmp, 0, 0);
      const look = ([x, y, w, h]) => { const d = g.getImageData(Math.round(x), Math.round(y), Math.round(w), Math.round(h)).data, s = new Set(); let dark = 0; for (let i = 0; i < d.length; i += 4) { if (d[i] + d[i + 1] + d[i + 2] < 380) dark++; s.add((d[i] >> 3) * 1024 + (d[i + 1] >> 3) * 32 + (d[i + 2] >> 3)); } return { dark, colours: s.size }; };
      return { w: bmp.width, h: bmp.height, ...Object.fromEntries(Object.entries(places).map(([k, b]) => [k, look(b)])) }; }, [png.f.toString("base64"), facts.places]);
    const { places, ...said } = facts; R.picture = { ...said, width: paint.w, height: paint.h, bytes: png.f.length, header_painted: paint.header.dark > 500, footer_painted: paint.footer.dark > 200, colour_bar_painted: paint.colour_bar.colours > 40 };
    fs.writeFileSync(path.join(OUT, "ui", "T28_saved_picture.png"), png.f); R.screenshots.push("T28_saved_picture.png");
    both("UX-CF6 UX-CF3 CFD-09", "png", "the picture is saved", png.status === 200 && /\.png$/.test(png.name) && png.told.includes("Saved") && paint.field.colours > 60, { name: png.name, paint });
    both("UX-CF3 CFD-06 CFD-11", "png_header", "above it: case, solver, model, cells, iterations", R.picture.header_painted && ["case", "solver", "model", "cells", "iterations"].every((k) => facts.header[k]), facts.header);
    both("UX-CF3 CFD-11", "png_footer", "below it: nonreacting, preliminary", R.picture.footer_painted && /nonreacting/i.test(facts.footer) && /preliminary/i.test(facts.footer), facts.footer);
    const vtk = await save("#cfd-save-vtk", "/v1/cfd/vtk"); both("UX-CF6 CFD-09", "vtk", "the flow field as a VTK file", vtk.status === 200 && /\.vtk$/.test(vtk.name) && vtk.f.subarray(0, 26).toString() === "# vtk DataFile Version 3.0" && vtk.f.length > 100000, { name: vtk.name, bytes: vtk.f && vtk.f.length });
    const csv = await save("#cfd-save-csv", "/v1/cfd/line"), txt = csv.f ? csv.f.toString("utf8") : "", lines = txt.trim().split(/\r?\n/); both("UX-CF6", "csv", "the values along a line as CSV", csv.status === 200 && /\.csv$/.test(csv.name) && lines.length > 490 && /mach/i.test(txt.slice(0, 600)), { name: csv.name, lines: lines.length, head: lines.slice(0, 3) });
    await settle(300);
  });

  // ---------------------------------------------------------------- CFD-08: the processor's own solver, a small mesh
  await section("processor", "CFD-08", async () => {
    await nozzle({ mesh: "custom", cells: 2000, domain: "nozzle", max_iterations: 150 }); await openTab("flowfield", "Field", 1500); await seg("in-cfd-where", "Processor"); await settle(700); const e = await est();
    await topButton("^Start CFD"); await waitFor(() => { const s = window.__rs.project.project.status; return s && s.modules.cfd && s.modules.cfd.status === "solved"; }, null, 120000, 400); await settle(1500); const v = await cfd();
    both("CFD-08 UX-CF1", "cpu_run", "without a graphics card the engine works a small mesh out itself", v.status === "solved" && v.results.solver.id !== "webgpu" && /Mach/i.test(await text("#cfd-kpis")) && (await pixels()).colours > 15 && /\d/.test(e.time), { status: v.status, solver: v.results && v.results.solver, e });
    await seg("in-cfd-mesh", "Medium"); await settle(900); cov("CFD-08", "a mesh too large for the processor is refused", /processor/i.test(await text("#cfd-estimate")) && !await topButton("^Start CFD"), await text("#cfd-estimate"));
    await seg("in-cfd-where", "Graphics card"); await shot("processor");
  });

  // ---------------------------------------------------------------- the three window sizes
  await section("windows", "UX-CF1", async () => {
    await finished();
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
      for (const [key, pid, t] of NEW_TABS) { await openTab(pid, t, 700); R.windows[size][key] = await look(w); if (!args.cdp && size === "1280x720" && true) await shot(`small_${pid}_${t.toLowerCase()}`); }
    }
    await windowSize(0);
    const badly = Object.entries(R.windows).flatMap(([s, o]) => Object.entries(o).filter(([, r]) => r.sideways_px || r.cut_off.length).map(([k, r]) => `${s} ${k}: ${r.sideways_px} px, ${r.cut_off.join("; ")}`));
    cov("UX-CF1", "nothing is cut off or wider than its box in three window sizes", !badly.length, badly.slice(0, 12));
  });

  await section("contrast", "UX-CF1", async () => {
    await finished();
    await ev(`(() => { ${samplerSource()}\n window.__t28Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setPrefs({ theme: th, accent: "blue" });
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [key, pid, t] of NEW_TABS) {
        await openTab(pid, t, 900);
        const c = await ev(() => window.__t28Sample());
        agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(key);
        if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${key}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${key}: ${c.worst_line_where}`; }
        for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: key, ...f });
        if (th === "light" || (th === "hc-dark" && t === "Field")) await shot(`${th}_${pid}_${t.toLowerCase()}`);
      }
      R.contrast[th] = agg; log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)} (${agg.worst_line_where})`);
    }
    await setPrefs({ theme: "dark", accent: "blue" });
  });

  await section("keyboard", "UX-CF1", async () => {
    await finished();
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
  for (const id of ONLY ? [] : T28_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T28.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));                                                                             // the code this run belongs to, and the finished flow field
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1).split(HOME).join("~") + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T28: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors, ${R.stray_words} stray words, ${R.external_requests} external requests`);
    for (const f of fails) log(`  failed: ${f}`);
    for (const e of R.all_console_errors.slice(0, 10)) log(`  console: ${e.slice(0, 300)}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T28: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: homeOut(String(e.message || e)).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
