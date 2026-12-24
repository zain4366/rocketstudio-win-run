#!/usr/bin/env node
// e2e_T24.cjs - T24 page run, all in the Rocket Designer: the 3-D view turned, moved and zoomed with mouse and keyboard, the view cube, the three
// ways of drawing, exploded view, section cut and picking (UX-RD4); colour while it is chosen, patterns, fin sides, words and a picture (DES-08);
// the cluster editor (DES-07); the three design aids (DES-11); budgets and iterations (DES-14); parts list, costs, checklist (DES-15); notes and
// the design log (DES-16); templates and every export, read back from the disk (DES-13, STR-07); a RockSim and a RASAero file imported with their
// reports; that none of it makes a result out of date; the work per frame with 200 parts; tab switches, contrast in four themes (T18's sampler),
// the keyboard walk, 0 console errors and 0 external requests.
// Playwright over CDP into the installed app's WebView2 window (source "webview2"), or a local Chromium against the development sidecar
// (source "chrome-cloud"). Writes <out>/ui.json (what verify_T24 P3-P6 and G1 read) and screenshots in <out>/ui. What it imports and draws comes
// from run_T24.py e2edata (<out>/logs/e2e_inputs.json, or --inputs FILE).
//
// Usage
//   node e2e_T24.cjs --cdp 9333 --out results/T24 --source webview2
//   node e2e_T24.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--quick] [--only section,section]
//   node e2e_T24.cjs --cdp 9333 --out results/T24 --fps          only the frame rate, on this computer's screen (laptop_fps.json, verify_T24 G2)
// Exit 0 when the run finished (verify_T24 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T24");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const SOURCE = args.source || "unknown";
const QUICK = !!args.quick;
if (process.env.ROCKET_T24_FPS) args.fps = true;                               // run_T24.ps1 -Stage laptopfps: the launcher passes no options of its own
const W = 1440, H = 860;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// the tabs T24 added (verify_T24 NEW_TABS)
const NEW_PAGES = { designer: ["3D view", "Design aids", "Budgets", "Parts & build", "Export"] };
const KEY = (pid, t) => `${pid}/${t}`;
const T24_IDS = ["UX-RD4", "DES-07", "DES-08", "DES-11", "DES-13", "DES-14", "DES-15", "DES-16", "STR-07"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T24 P5 says "as T18")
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
  const tab = async (pid, name) => ev(async ([pid, name]) => { const pg = window.__rs.shell.pages.get(pid); const i = [...pg.frame.tabsEl.children].findIndex((b) => b.textContent === name);
    const t0 = performance.now(); pg.frame.setTab(i); await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t0; }, [pid, name]);
  const job = async (route, body = {}, ms = 900000) => { const r = await api("POST", route, body); if (r.status !== 202 && r.status !== 200) return { state: "failed", why: r.body }; const id = r.body && r.body.job_id; if (!id) return { state: "done" };
    const end = Date.now() + ms; while (Date.now() < end) { const s = (await api("GET", `/v1/jobs/${id}`)).body || {}; if (["done", "failed", "cancelled"].includes(s.state)) return s; await sleep(400); } return { state: "timeout" }; };
  const shot = async (name) => { const f = `T24_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); await wide(name); };
  const wides = [];                                                           // a table that is wider than its box: its last columns are out of sight
  const wide = async (where) => { const bad = await ev(() => (innerWidth < 1280 ? [] : [...document.querySelectorAll(".layout[data-page=designer] .table-scroll")].filter((e) => e.offsetParent && e.scrollWidth > e.clientWidth + 1).map((e) => `${e.getAttribute("aria-label")} ${e.scrollWidth} px in ${e.clientWidth} px`))); wides.push(...bad.map((b) => `${where}: ${b}`)); };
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
  const D = (fn, arg) => ev(fn, arg);
  const idle = async () => { await waitFor(() => { const S = window.__designer.S; return !S.busyEdits && !S.inflight && !S.pending; }, null, 30000, 60); await settle(250); };
  const load = async (design, name) => {                                       // a whole design into a fresh project, as one input change
    await api("POST", "/v1/project/new", { name });
    await api("POST", "/v1/project/settings", { mode: "full" });
    const r = await api("POST", "/v1/project/inputs", { module: "design", inputs: design });
    if (r.status !== 200) throw new Error(`design not stored: ${JSON.stringify(r.body).slice(0, 200)}`);
    await refresh(); await nav("designer"); await waitFor((n) => window.__designer && window.__designer.S.design && window.__designer.S.design.rocket.name === n, design.rocket.name, 20000, 100); await idle();
  };
  const example = async (id) => { const o = await api("POST", "/v1/examples/open", { id }); if (o.status !== 200) throw new Error(`example ${id}: ${o.status}`); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await nav("designer"); await waitFor(() => window.__designer && window.__designer.S.design, null, 20000, 100); await settle(900); };
  const click_face = (f) => ev((f) => document.getElementById(`rd3-face-${f}`).dispatchEvent(new MouseEvent("click", { bubbles: true })), f);
  const design = async () => (await api("GET", "/v1/design/state")).body.design;
  const same = (d) => JSON.stringify(d.rocket);
  const parts = (d) => { const out = []; const w = (c, p) => { out.push({ ...c, children: undefined, parent: p }); for (const x of c.children || []) w(x, c.id); }; w(d.rocket, null); return out; };
  const select = async (id) => { await ev((i) => { const e = document.getElementById(`rd-ti-${i}`); (e.querySelector(".rd-row, .rd-ti-row, span") || e).click(); }, id); await settle(400); if (!await ev((i) => window.__designer.S.sel.includes(i), id)) throw new Error(`part ${id} not selected`); };
  const three = async () => { await openTab("designer", "3D view", 500); const ok = await waitFor(() => { const v = window.__designer.view3; return v && v.V.scene && v.V.groups.length > 0 && !v.failed(); }, null, 30000, 100); if (!ok) throw new Error(`no 3-D picture: ${await ev(() => window.__designer.view3 && window.__designer.view3.failed())}`); await settle(300); };
  /** The 3-D picture now: a hash of its pixels and how many differ from the background (the corner). */
  const picture = () => ev(() => { const [w, h, d] = window.__designer.view3.pixels(); let s = 7, lit = 0; const b = [d[0], d[1], d[2]]; for (let i = 0; i < d.length; i += 4) { s = (Math.imul(s, 31) + d[i] * 65536 + d[i + 1] * 256 + d[i + 2]) >>> 0; if (Math.abs(d[i] - b[0]) + Math.abs(d[i + 1] - b[1]) + Math.abs(d[i + 2] - b[2]) > 24) lit++; } return { hash: s, lit, size: [w, h] }; });
  const cam = () => ev(() => { const V = window.__designer.view3.V; return { az: V.az, el: V.el, dist: V.dist, target: [...V.target] }; });
  const at3 = () => ev(() => { const r = document.getElementById("rd3-canvas").getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; });
  const number = async (sel, v) => { await page.focus(sel); await page.keyboard.press("Control+A"); await page.keyboard.type(String(v)); await page.keyboard.press("Enter"); await settle(500); await idle(); };
  const cellType = async (sel, v) => { await page.focus(sel); await page.keyboard.press("Control+A"); if (v === "") await page.keyboard.press("Delete"); else await page.keyboard.type(String(v)); await page.keyboard.press("Tab"); await settle(900); };
  const slide = async (sel, v) => { await change(sel, String(v)); await settle(300); };
  const tick = async (sel, on) => { await ev(([s, on]) => { const e = document.querySelector(s); if (e.checked !== on) e.click(); }, [sel, on]); await settle(500); };
  const seg = async (id, v) => { const ok = await click(`#${id} [data-value='${v}']`); if (!ok) throw new Error(`#${id} has no ${v}`); await settle(400); };
  const show = async (sel) => { await ev((s) => { const e = document.querySelector(s); if (e) e.scrollIntoView({ block: "center" }); }, sel); await settle(250); };
  const choose = async (button, files) => { const [fc] = await Promise.all([page.waitForEvent("filechooser", { timeout: 15000 }), click(button)]); await fc.setFiles(files); await settle(1500); await idle(); };
  const build = async () => (await api("GET", "/v1/design/build")).body;
  const near = (a, b, tol) => Number.isFinite(a) && Number.isFinite(b) && Math.abs(a - b) <= tol;

  if (args.fps) return fps();

  // ---------------------------------------------------------------- UX-RD4: the 3-D view
  await section("view3d", "UX-RD4", async () => {
    await load(IN.designs["every-part"], "T24 parts");
    await three();
    const first = await picture();
    cov("UX-RD4", "the rocket is drawn", first.lit > 0.01 * first.size[0] * first.size[1], first);
    const [x, y, w, h] = await at3(), cx = x + w / 2, cy = y + h / 2;
    const a = await cam();
    await page.mouse.move(cx, cy); await page.mouse.down(); await page.mouse.move(cx + 90, cy + 40, { steps: 5 }); await page.mouse.up(); await settle(300);
    const b = await cam(), pb = await picture();
    feat("orbit_mouse", b.az !== a.az && b.el !== a.el && pb.hash !== first.hash, { a, b });
    await page.keyboard.down("Shift"); await page.mouse.move(cx, cy); await page.mouse.down(); await page.mouse.move(cx + 60, cy + 30, { steps: 5 }); await page.mouse.up(); await page.keyboard.up("Shift"); await settle(300);
    const c = await cam(), pc = await picture();
    feat("pan_mouse", c.az === b.az && c.el === b.el && c.target.some((t, i) => Math.abs(t - b.target[i]) > 1e-6) && pc.hash !== pb.hash, { b, c });
    await page.mouse.move(cx, cy); await page.mouse.wheel(0, -240); await settle(300);
    const z = await cam();
    feat("zoom_wheel", z.dist < c.dist, { from: c.dist, to: z.dist });
    const covered = () => ev(() => { const hidden = []; for (const s of [".rd-stab-label", ".rd-stab-value", ".rd-strip-label", ".rd-strip-value"]) for (const e of document.querySelectorAll(s)) { const r = e.getBoundingClientRect(); if (!r.width || !e.offsetParent) continue;
      if ([r.top + 1, r.bottom - 1].some((y) => { const t = document.elementFromPoint(r.left + r.width / 2, y); return t && t.closest(".rd3-wrap"); })) hidden.push(e.textContent); } return { hidden, window: [innerWidth, innerHeight] }; });
    const now = await covered(), small = now.window[0] < 1280 || now.window[1] < 720;          // a machine whose screen is smaller than the app's smallest window (main.rs) can't answer
    if (small) R.notes.push(`window ${now.window.join(" x ")}: smaller than the app allows, so what the 3-D picture covers was not judged`);
    if (!args.cdp) { await page.setViewportSize({ width: 1280, height: 720 }); await settle(500); now.smallest = await covered(); await page.setViewportSize({ width: W, height: H }); await settle(500); }
    cov("UX-RD4", "the 3-D picture covers no number below it", (small || !now.hidden.length) && !(now.smallest && now.smallest.hidden.length), now);
    cov("UX-RD4", "it turns, moves and zooms with the mouse", R.features.orbit_mouse && R.features.pan_mouse && R.features.zoom_wheel);
    // each face of the cube looks at the rocket from its own side
    const faces = {};
    for (const [f, az, el] of [["top", null, 90], ["nose", null, 0], ["tail", null, 0], ["left", null, 0], ["right", null, 0], ["bottom", null, -90]]) {
      await click_face(f); await settle(600);
      const q = await cam(); faces[f] = { az: Math.round(q.az), el: Math.round(q.el), ok: Math.abs(q.el - el) < 0.01 };
    }
    feat("view_cube", Object.values(faces).every((q) => q.ok) && new Set(["nose", "tail", "left", "right"].map((f) => faces[f].az)).size === 4, faces);
    cov("UX-RD4", "every face of the view cube turns the rocket to that side", R.features.view_cube);
    await click("#rd3-fit"); await ev(() => window.__designer.view3.look(35, 20)); await settle(600);
    const mode = {};
    for (const m of ["wireframe", "solid", "realistic"]) { await seg("rd3-mode", m); mode[m] = await picture(); await shot(`3d_${m}`); }
    const hs = new Set(Object.values(mode).map((q) => q.hash));
    feat("mode_wireframe", hs.size === 3 && mode.wireframe.lit > 200 && mode.wireframe.lit < mode.solid.lit, mode);
    feat("mode_solid", hs.size === 3 && mode.solid.lit > 1000);
    feat("mode_realistic", hs.size === 3 && mode.realistic.lit > 1000);
    cov("UX-RD4", "wireframe, solid and realistic are three pictures", hs.size === 3);
    await seg("rd3-mode", "solid");
    const p0 = await picture();
    await slide("#rd3-explode", 70); const ex = await picture(); await shot("3d_exploded");
    const labels = await text(".rd3-bar");
    await slide("#rd3-explode", 0); const back = await picture();
    feat("exploded_slider", ex.hash !== p0.hash && /70 %/.test(labels) && Math.abs(back.lit - p0.lit) <= 0.02 * p0.lit, { p0, ex, back });
    cov("UX-RD4", "the exploded view pulls the parts apart and puts them back", R.features.exploded_slider);
    // the cut opens the body: what the same ray meets first is then inside it
    await click_face("left"); await settle(600);
    const hit = () => ev((id) => { const v = window.__designer.view3, V = v.V, out = new Set(); for (let f = 0.15; f < 0.9; f += 0.05) { const s = v.pick(V.w * f, V.h / 2); if (s) out.add(s.p.type); } return [...out].sort(); });
    const whole = await hit();
    await seg("rd3-cut", "along"); await ev(() => window.__designer.view3.setCut({ turn: Math.PI / 2 })); await settle(300);
    let cut = await hit(), used = 90;
    for (const deg of [0, 45, 135]) { if (cut.some((t) => /tube|mass|parachute|bulkhead|coupler/.test(t) && !whole.includes(t))) break; await ev((r) => window.__designer.view3.setCut({ turn: r }), deg * Math.PI / 180); await settle(200); cut = await hit(); used = deg; }
    const pcut = await picture();
    await ev(() => { const v = window.__designer.view3; v.setCut({ turn: 0 }); v.look(-60, 22); }); await settle(700);     // for the picture: the cut face towards the eye
    await shot("3d_section");
    await seg("rd3-cut", "across"); const across = await picture(); await seg("rd3-cut", "off");
    feat("section_cut", cut.some((t) => !whole.includes(t)) && across.hash !== pcut.hash, { whole, cut, used });
    cov("UX-RD4", "a section cut shows and picks the parts inside", R.features.section_cut);
    // picking: a click on the body selects the part the ray meets, in the tree and the editor too
    const spot = await ev(() => { const v = window.__designer.view3, V = v.V; for (let f = 0.12; f < 0.9; f += 0.02) { const s = v.pick(V.w * f, V.h / 2); if (s && s.p.type === "body_tube") return { x: V.w * f, y: V.h / 2, cid: s.cid }; } return null; });
    const [x1, y1] = await at3();
    await page.mouse.click(x1 + spot.x, y1 + spot.y); await settle(600);
    const sel = await ev(() => ({ sel: [...window.__designer.S.sel], tree: [...document.querySelectorAll("[role=treeitem][aria-selected=true]")].map((e) => e.id), title: (document.getElementById("rd-ed-title") || {}).textContent }));
    feat("pick_selects_part", sel.sel.length === 1 && sel.sel[0] === spot.cid && sel.tree.includes(`rd-ti-${spot.cid}`) && !!sel.title, { spot, sel });
    cov("UX-RD4", "a click on a part selects it in the tree and the editor", R.features.pick_selects_part);
    // keyboard
    await page.focus("#rd3-view");
    await page.keyboard.press("Home"); await settle(500); const k0 = await cam();
    await page.keyboard.press("ArrowRight"); await page.keyboard.press("ArrowUp"); await settle(200); const k1 = await cam();
    await page.keyboard.press("Shift+ArrowLeft"); await settle(200); const k2 = await cam();
    await page.keyboard.press("+"); await settle(200); const k3 = await cam();
    await page.keyboard.press("Home"); await settle(500); const k4 = await cam();
    R.keyboard.view3d_turns = k1.az !== k0.az && k1.el !== k0.el;
    R.keyboard.view3d_moves = k2.az === k1.az && k2.target.some((t, i) => Math.abs(t - k1.target[i]) > 1e-6);
    R.keyboard.view3d_zooms = k3.dist < k2.dist;
    R.keyboard.view3d_home = near(k4.az, k0.az, 1e-6) && near(k4.el, k0.el, 1e-6) && near(k4.dist, k0.dist, 1e-6 + 0.01 * k0.dist);
    cov("UX-RD4", "it turns, moves, zooms and returns from the keyboard", R.keyboard.view3d_turns && R.keyboard.view3d_moves && R.keyboard.view3d_zooms && R.keyboard.view3d_home, { k0, k1, k2, k3, k4 });
  });

  // ---------------------------------------------------------------- DES-08: what a part looks like
  await section("looks", "DES-08", async () => {
    await load(IN.designs["every-part"], "T24 looks");
    const all = parts(await design()), nose = all.find((c) => c.type === "nose_cone").id, tube = all.find((c) => c.type === "body_tube").id, fin = all.find((c) => c.type === "trapezoid_fins").id;
    await three(); await seg("rd3-mode", "realistic"); await ev(() => window.__designer.view3.look(35, 15)); await settle(600);
    const look = async (id) => (parts(await design()).find((c) => c.id === id) || {}).appearance || {};
    await select(nose); await click("#rd-ed-t3"); await settle(300);
    const a = await picture(), r0 = (await api("GET", "/v1/design/state")).body.revision;
    await ev(() => { const e = document.getElementById("rd-colour"); e.value = "#ff2010"; e.dispatchEvent(new Event("input", { bubbles: true })); }); await settle(200);
    const live = await picture(), r1 = (await api("GET", "/v1/design/state")).body.revision;
    await ev(() => document.getElementById("rd-colour").dispatchEvent(new Event("change", { bubbles: true }))); await idle(); await settle(500);
    const kept = await look(nose);
    feat("appearance_live", live.hash !== a.hash && r1 === r0 && kept.color === "#ff2010", { changed: live.hash !== a.hash, r0, r1, kept });
    cov("DES-08", "a colour shows in the 3-D view while it is being chosen and is kept when chosen", R.features.appearance_live);
    await select(tube); await click("#rd-ed-t3"); await settle(300);
    const b = await picture();
    await change("#rd-texture", "checker"); await idle(); await settle(700);
    const t = await picture(), kt = await look(tube);
    feat("texture", t.hash !== b.hash && kt.texture === "checker" && await exists("#rd-texture-size"), kt);
    cov("DES-08", "a surface pattern shows on the part", R.features.texture);
    await change("#rd-texture", "none"); await idle(); await settle(500);
    // words, then a picture; both turned to the side the camera sees
    await click("#rd-decal-text"); await idle(); await settle(700);
    await click_face("left"); await settle(600);
    const spin = async (i) => { const seen = []; for (const v of [-1.57, 0, 1.57, 3.14]) { await slide(`#rd-decal-${i}-angle_rad`, v); await idle(); await settle(300); seen.push((await picture()).hash); } return new Set(seen).size; };
    await number("#rd-decal-0-size", 40);
    const words = await spin(0);
    const png = await ev(() => { const c = document.createElement("canvas"); c.width = 96; c.height = 48; const g = c.getContext("2d"); g.fillStyle = "#ffcc00"; g.fillRect(0, 0, 96, 48); g.fillStyle = "#0040ff"; g.fillRect(12, 12, 40, 24); return c.toDataURL("image/png").split(",")[1]; });
    await choose("#rd-decal-image", { name: "flag.png", mimeType: "image/png", buffer: Buffer.from(png, "base64") });
    const pictureTurns = await spin(1), dk = (await look(tube)).decals || [];
    feat("decal", words >= 2 && pictureTurns >= 2 && dk.length === 2 && dk[0].kind === "text" && dk[1].kind === "image" && /^data:image\/png;base64,/.test(dk[1].image || ""), { words, pictureTurns, kinds: dk.map((d) => d.kind) });
    cov("DES-08", "words and a picture are put on a tube and turned about it", R.features.decal);
    await shot("3d_decals");
    await select(fin); await click("#rd-ed-t3"); await settle(300);
    await tick("#rd-side-left", true); await idle(); await change("#rd-side-left-colour", "#00c040"); await idle();
    await tick("#rd-side-right", true); await idle(); await change("#rd-side-right-colour", "#d000c0"); await idle(); await settle(500);
    const count = async (az) => { await ev((az) => window.__designer.view3.look(az, 35), az); await settle(500); return ev(() => { const [, , d] = window.__designer.view3.pixels(); let g = 0, m = 0; for (let i = 0; i < d.length; i += 4) { if (d[i + 1] > 1.5 * d[i] && d[i + 1] > 1.1 * d[i + 2] && d[i + 1] > 60) g++; if (d[i] > 1.6 * d[i + 1] && d[i + 2] > 1.4 * d[i + 1] && d[i] > 60) m++; } return [g, m]; }); };
    const s1 = await count(60), sides = (await look(fin)).sides || {};
    feat("fin_sides", s1[0] > 50 && s1[1] > 50 && sides.left === "#00c040" && sides.right === "#d000c0", { s1, sides });
    cov("DES-08", "the two sides of a fin carry two colours", R.features.fin_sides);
    await shot("3d_fin_sides");
    await seg("rd3-mode", "solid");
  });

  // ---------------------------------------------------------------- DES-07: clusters
  await section("cluster", "DES-07", async () => {
    await example("l1-generic-h");
    const mount = (await api("GET", "/v1/design/state")).body.mounts[0].id, before = same(await design());
    await openTab("designer", "Side view", 500); await select(mount); await click("#rd-ed-t0"); await settle(400);
    if (!await exists("#rd-cluster")) throw new Error("no cluster editor on the motor tube");
    const tubes = () => ev(() => document.querySelectorAll(".rd-cl-tube").length), me = async () => parts(await design()).find((c) => c.id === mount), motors = () => ev(() => (window.__designer.S.live.mass || {}).launch_kg);
    const m1 = await motors();
    await change("#rd-cluster", "3-ring"); await waitFor(() => document.querySelectorAll(".rd-cl-tube").length === 3, null, 10000); await idle();
    const ring = await me(), m3 = await motors(), n3 = await tubes();
    await show("#rd-cluster-box"); await shot("cluster");
    // one tube dragged: the pattern becomes the user's own, and the places drawn are the ones kept
    const box = await ev(() => { const r = document.querySelectorAll(".rd-cl-tube circle")[1].getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
    await page.mouse.move(box[0], box[1]); await page.mouse.down(); await page.mouse.move(box[0] - 14, box[1] + 9, { steps: 4 }); await page.mouse.up(); await settle(900); await idle();
    const own = await me();
    await click("#rd-cluster-add"); await waitFor(() => document.querySelectorAll(".rd-cl-tube").length === 4, null, 10000); await idle();
    const four = await me();
    await page.focus(".rd-cl-tube"); await page.keyboard.press("ArrowUp"); await settle(900); await idle();
    const keyed = await me();
    feat("cluster_editor", n3 === 3 && ring.cluster === "3-ring" && m3 > 1.5 * m1 && own.cluster === "custom" && own.cluster_points.length === 3 && four.cluster_points.length === 4 && Math.abs(keyed.cluster_points[0][1] - four.cluster_points[0][1] - 0.001) < 1e-6, { n3, m1, m3, own: own.cluster_points, keyed: keyed.cluster_points });
    cov("DES-07", "a pattern is chosen, a tube dragged, one added, one moved by key; the motors follow", R.features.cluster_editor);
    await change("#rd-cluster", "single"); await settle(900); await idle();
    await number("#rd-radial-pos", 5); await number("#rd-radial-dir", 90);
    const side = await me();
    feat("radial_position", near(side.radial_position_m, 0.005, 1e-9) && near(side.radial_direction_rad, Math.PI / 2, 1e-9), { r: side.radial_position_m, d: side.radial_direction_rad });
    cov("DES-07", "a tube stands beside the axis where it is told to", R.features.radial_position);
    let undone = false;
    for (let k = 0; k < 12 && !undone; k++) { await undo(); undone = same(await design()) === before; }
    cov("DES-07", "undo goes back to the single tube", undone);
  });

  // ---------------------------------------------------------------- DES-11: design aids
  await section("aids", "DES-11", async () => {
    await example("l2-generic-j");
    const before = same(await design());
    await openTab("designer", "Design aids", 900);
    await number("#rd-aid-target", 2.2);
    await click("#rd-aid-fins-go");
    await waitFor(() => document.querySelector("#rd-aid-fins-use"), null, 30000);
    await shot("aids_fins");
    await click("#rd-aid-fins-use"); await settle(1200); await idle();
    const margin = await ev(() => window.__designer.S.live.margin_cal);
    feat("aid_fins", near(margin, 2.2, 0.01), { margin });
    await undo(); await idle();
    const back1 = same(await design()) === before;
    // what cannot be reached is refused in words
    await number("#rd-aid-target", 19); await click("#rd-aid-fins-go");
    const no = await waitFor(() => { const e = document.querySelector("#rd-aid-fins-out .banner"); return e && e.innerText; }, null, 30000);
    cov("DES-11", "fins are sized for a margin, and a margin out of reach is refused with the closest", R.features.aid_fins && /reach/i.test(no || ""), { margin, no });
    await click("#rd-aid-motor-pick"); await waitFor(() => document.querySelector("#rd-aid-motor-list [data-key]"), null, 15000);
    await ev((k) => document.querySelector(`#rd-aid-motor-list [data-key='${k}']`).click(), IN.motor); await settle(300);
    await click("#rd-aid-layout-go"); await waitFor(() => document.querySelector("#rd-aid-use-layout"), null, 60000); await show("#rd-aid-layout"); await shot("aids_layout");
    const said = await text("#rd-aid-layout-out");
    await click("#rd-aid-use-layout"); await settle(1500); await idle();
    const laid = await design(), live = await ev(() => { const L = window.__designer.S.live; return { margin: L.margin_cal, apogee: (L.apogee || {}).apogee_m }; });
    feat("aid_layout", same(laid) !== before && /Motor fits/.test(said) && live.margin > 1 && live.apogee > 50, { live, said: (said || "").slice(0, 200) });
    cov("DES-11", "a vehicle is laid out round a motor and flies", R.features.aid_layout);
    await undo(); await idle();
    const back2 = same(await design()) === before;
    await openTab("designer", "Design aids", 700);
    await number("#rd-aid-apogee", IN.apogee_m);
    await click("#rd-aid-vehicle-go"); const got = await waitFor(() => document.querySelector("#rd-aid-vehicle-out [data-proposal]") || document.querySelector("#rd-aid-vehicle-out .banner"), null, 300000, 300);
    await settle(400); await show("#rd-aid-vehicle"); await shot("aids_vehicle");
    const offer = await ev(() => { const e = document.querySelector("#rd-aid-vehicle-out [data-proposal]"); return e && e.innerText; });
    await click("#rd-aid-use-0"); await settle(1500); await idle();
    const st = (await api("GET", "/v1/design/aids")).body, apo = await ev(() => (window.__designer.S.live.apogee || {}).apogee_m);
    const shown = Number(((offer || "").match(/Apogee\s+([\d.,]+)/) || [])[1]?.replace(",", ""));
    feat("aid_vehicle", !!got && near(shown / IN.apogee_m, 1, 0.012) && apo > 0.8 * IN.apogee_m && st.has_design, { shown, want: IN.apogee_m, apo });
    cov("DES-11", "a motor and a vehicle are found for an apogee", R.features.aid_vehicle, { shown });
    await undo(); await idle();
    const back3 = same(await design()) === before;
    feat("aid_one_undo", back1 && back2 && back3, { back1, back2, back3 });
    cov("DES-11", "each aid is one undo step", R.features.aid_one_undo);
  });

  // ---------------------------------------------------------------- DES-14: budgets
  await section("budgets", "DES-14", async () => {
    await example("l2-generic-j");
    await openTab("designer", "Budgets", 1200);
    const b0 = await build(), sub = b0.mass.rows.find((r) => r.mass_kg > 0);
    await cellType(`#rd-g-${sub.id}`, 25);
    await number(`#rd-a-${sub.id}`, 2);
    const b1 = await build(), r1 = b1.mass.rows.find((r) => r.id === sub.id), row = await ev((id) => { const e = document.getElementById(`rd-g-${id}`); return e && e.closest("tr").innerText; }, sub.id);
    feat("budget_table", near(r1.predicted_kg, sub.mass_kg * 1.25, 1e-9) && near(r1.allotted_kg, 2, 1e-9) && near(r1.margin_kg, 2 - sub.mass_kg * 1.25, 1e-9) && /kg/.test(row || ""), { r1: { ...r1, parts: undefined }, row });
    cov("DES-14", "a subsystem's growth and allotted mass give its expected mass and room", R.features.budget_table);
    await number("#rd-t-apogee", 900); await settle(500);
    const b2 = await build(), apo = b2.margins.rows.find((r) => r.id === "apogee"), rows = await ev(() => document.querySelectorAll("#rd-margins tbody tr").length);
    feat("margins_table", rows === b2.margins.rows.length && rows >= 7 && apo.limit.target_m === 900 && near(apo.margin, apo.value - 900, 1e-6), { rows, apo });
    cov("DES-14", "the margins stand against their limits and the apogee against its target", R.features.margins_table);
    await shot("budgets");
    await ev(() => { document.getElementById("rd-iter-name").value = "first"; }); await click("#rd-iter-add"); await waitFor(() => document.querySelectorAll("#rd-iter tbody tr").length === 1, null, 15000); await settle(300);
    const c = parts(await design()).find((q) => q.type === "nose_cone");
    await ev(([id, v]) => window.__designer.command({ op: "set", ids: [id], path: "length_m", value: v }), [c.id, c.length_m * 1.4]); await idle(); await settle(900);
    await ev(() => { document.getElementById("rd-iter-name").value = "longer nose"; }); await click("#rd-iter-add"); await waitFor(() => document.querySelectorAll("#rd-iter tbody tr").length === 2, null, 15000); await settle(300);
    const it = (await build()).build.iterations || [];
    await show("#rd-iter-card"); await shot("iterations");
    feat("iteration_recorded", it.length === 2 && it[0].name === "first" && it[1].numbers.mass_kg > it[0].numbers.mass_kg && it[0].numbers.length_m < it[1].numbers.length_m, it.map((q) => [q.name, q.numbers.mass_kg]));
    cov("DES-14", "two iterations keep their own numbers", R.features.iteration_recorded);
  });

  // ---------------------------------------------------------------- DES-15, DES-16: parts, checklist, notes, log
  await section("parts", "DES-15", async () => {
    await example("three-stage-model");
    await openTab("designer", "Parts & build", 1200);
    const p0 = (await build()).parts, x = p0.rows.find((r) => r.quantity > 1), y = p0.rows.find((r) => r.quantity === 1 && r.id !== x.id);
    const q = (id) => id.replace(/\W/g, "-");
    await cellType("#rd-currency", "EUR");
    await cellType(`#rd-cost-${q(x.id)}`, "2.5"); await cellType(`#rd-sup-${q(x.id)}`, "Balsa shop"); await cellType(`#rd-cost-${q(y.id)}`, "11,20");
    const p1 = (await build()).parts, foot = await ev(() => document.querySelector("#rd-bom tfoot").innerText), want = x.quantity * 2.5 + 11.2;
    feat("bom_costs", near(p1.total.cost, want, 1e-9) && foot.includes(want.toFixed(2)) && p1.stages.length === 3 && near(p1.stages.reduce((a, s) => a + (s.cost || 0), 0), want, 1e-9) && p1.rows.find((r) => r.id === x.id).supplier === "Balsa shop", { want, total: p1.total, foot });
    cov("DES-15", "costs and suppliers are typed in; each stage and the whole have totals", R.features.bom_costs);
    await shot("parts");
    if (!args.cdp) { await page.setViewportSize({ width: 1280, height: 720 }); await settle(500); await wide("parts, smallest window"); await page.setViewportSize({ width: W, height: H }); await settle(500); }
    await click("#rd-bom-csv"); const f = await waitFor(() => { const e = document.querySelector("#rd-bom-saved [data-path]"); return e && e.dataset.path; }, null, 20000);
    const csv = f && fs.existsSync(f) ? fs.readFileSync(f, "utf8") : "";
    feat("bom_csv", csv.includes("Balsa shop") && csv.includes("Cost (EUR)") && csv.split(/\r?\n/).length > p1.rows.length, { file: !!f, head: csv.slice(0, 160) });
    cov("DES-15", "the parts list is saved as a CSV file", R.features.bom_csv);
    const c0 = (await build()).checklist;
    await ev(() => document.querySelector("#rd-steps input[type=checkbox]").click()); await settle(900);
    await page.focus("#rd-step-new"); await page.keyboard.type("Test the igniter leads"); await page.keyboard.press("Enter"); await settle(900);
    const c1 = (await build()).checklist, shown = await text("#rd-check-count");
    feat("checklist_progress", c1.done === c0.done + 1 && c1.total === c0.total + 1 && shown === `${c1.done} of ${c1.total}`, { c0: [c0.done, c0.total], c1: [c1.done, c1.total], shown });
    cov("DES-15", "steps are ticked and added, and the progress counts them", R.features.checklist_progress);
    await show("#rd-check-card");
    await page.focus("#rd-log-text"); await page.keyboard.type("Fins cut from 1.6 mm balsa; the grain runs along the leading edge."); await click("#rd-log-add"); await settle(900);
    const log = (await build()).build.log || [], listed = await text("#rd-log");
    feat("design_log", log.length === 1 && /grain/.test(log[0].text) && /^\d{4}-\d\d-\d\d$/.test(log[0].date) && (listed || "").includes(log[0].date), { log });
    cov("DES-16", "a dated entry goes into the design log", R.features.design_log);
    await shot("checklist_log");
    const tube = parts(await design()).find((c) => c.type === "body_tube");
    await openTab("designer", "Side view", 400); await select(tube.id); await click("#rd-ed-t4"); await settle(300);
    await page.focus("#rd-comment"); await page.keyboard.type("Sand inside before gluing"); await page.keyboard.press("Tab"); await settle(900); await idle();
    await openTab("designer", "Parts & build", 1200);
    const noted = await ev((id) => { const e = document.querySelector(`#rd-bom tr[data-part='${id}'] .rd-note`); return e && e.title; }, tube.id);
    feat("part_notes", noted === "Sand inside before gluing" && parts(await design()).find((c) => c.id === tube.id).comment === noted, { noted });
    cov("DES-16", "a note on a part is kept with it and shows in the parts list", R.features.part_notes);
  });

  // ---------------------------------------------------------------- DES-13, STR-07: files out and in
  await section("files", "DES-13", async () => {
    await load(IN.designs["every-part"], "T24 files");
    await openTab("designer", "Export", 1200);
    const pv = await waitFor(() => { const im = document.querySelector("#rd-draw-preview img"); return im && im.complete && im.naturalWidth > 0 && document.getElementById("rd-draw-size").innerText; }, null, 20000);
    const list = await ev(() => [...document.querySelectorAll("#rd-draw-list [role=option]")].map((e) => e.dataset.kind));
    const w0 = await text("#rd-draw-size"); await page.focus("#rd-draw-list"); await page.keyboard.press("ArrowDown"); await settle(900); const w1 = await text("#rd-draw-size");
    feat("template_preview", /mm/.test(pv || "") && ["fin", "nose", "wrap", "rings", "guide"].every((k) => list.includes(k)) && w1 !== w0, { pv, kinds: [...new Set(list)], w0, w1 });
    cov("STR-07", "templates for fins, nose, wraps, rings and guides are listed and drawn to scale", R.features.template_preview);
    await shot("export");
    const get = async (button, host, ms = 120000) => { await ev((h) => document.getElementById(h).replaceChildren(), host); if (!await click(`#${button}`)) throw new Error(`#${button} missing`); const f = await waitFor((h) => { const e = document.querySelector(`#${h} [data-path]`); return e && e.dataset.path; }, host, ms, 200); await settle(200); return f && fs.existsSync(f) ? fs.readFileSync(f) : Buffer.alloc(0); };
    const svg = (await get("rd-exp-svg", "rd-draw-saved")).toString("utf8"), dxf = (await get("rd-exp-dxf", "rd-draw-saved")).toString("latin1"), all = (await get("rd-exp-dxf-all", "rd-draw-saved")).toString("latin1");
    feat("export_svg", /<svg[^>]+width="[\d.]+mm"/.test(svg) && svg.includes("<path"), { bytes: svg.length, head: svg.slice(0, 160) });
    feat("export_dxf", dxf.includes("SECTION") && dxf.trimEnd().endsWith("EOF") && all.length > dxf.length, { one: dxf.length, all: all.length });
    const one = await get("rd-exp-pdf1", "rd-draw-saved"), pdf = await get("rd-exp-pdf", "rd-draw-saved"), pages = (b) => (b.toString("latin1").match(/\/Type\s*\/Page\b/g) || []).length;
    feat("export_pdf", one.subarray(0, 5).toString() === "%PDF-" && pdf.subarray(0, 5).toString() === "%PDF-" && pages(pdf) > pages(one) && pages(one) >= 1, { one: pages(one), all: pages(pdf) });
    cov("STR-07", "a template, all of them, and the pages to print are saved", R.features.export_svg && R.features.export_dxf && R.features.export_pdf);
    const obj = (await get("rd-exp-obj", "rd-mesh-saved")).toString("utf8"), stl = await get("rd-exp-stl", "rd-mesh-saved"), part = await get("rd-exp-stl-part", "rd-mesh-saved"), zip = await get("rd-exp-stl-zip", "rd-mesh-saved");
    const whole = (b) => b.length > 84 && b.length === 84 + 50 * b.readUInt32LE(80);
    feat("export_obj", /^v /m.test(obj) && /^f /m.test(obj) && /units: mm/.test(obj), { bytes: obj.length });
    feat("export_stl", whole(stl) && whole(part) && stl.length > part.length && zip.subarray(0, 2).toString() === "PK", { all: stl.length, part: part.length, zip: zip.length });
    const rkt = (await get("rd-exp-rkt", "rd-xchg-saved")).toString("utf8"), rep1 = await ev(() => document.querySelectorAll("#rd-report li").length);
    const cdx = (await get("rd-exp-cdx1", "rd-xchg-saved")).toString("utf8"), rep2 = await ev(() => document.querySelectorAll("#rd-report li").length);
    feat("export_rkt", rkt.includes("<RockSimDocument>"), { bytes: rkt.length }); feat("export_cdx1", cdx.includes("<RASAeroDocument>"), { bytes: cdx.length });
    feat("fidelity_report", rep1 > 0 && rep2 > rep1, { rkt: rep1, cdx1: rep2 });
    cov("DES-13", "meshes and RockSim and RASAero files are saved, with what those formats could not hold", ["export_obj", "export_stl", "export_rkt", "export_cdx1", "fidelity_report"].every((k) => R.features[k]));
    await show("#rd-xchg-card"); await shot("export_report");
    // files made from another rocket come in, take its place, say what they left out, and undo brings the old one back
    const before = same(await design());
    for (const [k, file] of [["import_rkt", IN.files.rkt], ["import_cdx1", IN.files.cdx1]]) {
      await openTab("designer", "Export", 700);
      await choose("#rd-imp-file", path.resolve(path.join(__dirname, "..", ".."), file.path)); await settle(1000);
      const d = await design(), L = await ev(() => window.__designer.S.live.length_m), note = await ev(() => { const e = document.querySelector("[data-page-id=designer] .banner, .page:not([hidden]) .banner"); return e && e.innerText; });
      if (k === "import_cdx1") await shot("imported");
      const changed = same(d) !== before;
      await undo(); await idle();
      feat(k, changed && near(L, file.length_m, 0.002 * file.length_m) && (k === "import_rkt" || /note/.test(note || "")) && same(await design()) === before, { L, want: file.length_m, note: (note || "").slice(0, 200) });
    }
    cov("DES-13", "a RockSim and a RASAero file are read in, each as one undo step, with notes", R.features.import_rkt && R.features.import_cdx1);
  });

  // ---------------------------------------------------------------- units, and results that stay as they are
  await section("units", "DES-14", async () => {
    await example("l2-generic-j");
    const seen = async () => { const out = {}; await openTab("designer", "Budgets", 1000); out.budget = await text("#rd-mass"); await tab("designer", "Parts & build"); await settle(800); out.parts = await text("#rd-bom"); await tab("designer", "Export"); await settle(1000); out.size = await text("#rd-draw-size"); return out; };
    const si = await seen();
    await ev(() => window.__rs.prefs.set({ unit_system: "Imperial" })); await settle(800);
    const im = await seen(); await shot("imperial");
    await ev(() => window.__rs.prefs.set({ unit_system: "SI" })); await settle(600);
    feat("units", /\bkg\b/.test(si.budget) && /\bmm\b/.test(si.size) && /\b(lb|oz)\b/.test(im.budget) && /\b(lb|oz)\b/.test(im.parts) && /\bin\b/.test(im.size), { si: si.size, im: im.size, budget: (im.budget || "").slice(0, 120) });
    cov("DES-14", "the new tables follow the unit system", R.features.units);
  });
  await section("stays", "DES-16", async () => {
    await example("l1-generic-h");
    const st = async () => { await refresh(); return ev(() => Object.fromEntries(Object.entries(window.__rs.project.project.status.modules).map(([k, v]) => [k, v.status]))); };
    await job("/v1/project/solve", { module: "design" }); await refresh();
    const s0 = await st();
    await openTab("designer", "Parts & build", 900);
    const r = (await build()).parts.rows[0].id.replace(/\W/g, "-");
    await cellType(`#rd-cost-${r}`, "3"); await ev(() => document.querySelector("#rd-steps input[type=checkbox]").click()); await settle(700);
    await page.focus("#rd-log-text"); await page.keyboard.type("Nothing here changes a number."); await click("#rd-log-add"); await settle(700);
    await openTab("designer", "Budgets", 900); await number("#rd-t-apogee", 400); await click("#rd-iter-add"); await settle(700);
    const c = parts(await design()).find((q) => q.type === "nose_cone").id;
    for (const [p, v] of [["appearance.color", "#336699"], ["appearance.texture", "wood"], ["appearance.decals", [{ kind: "text", text: "A", color: "#ffffff", at: 0.5, out: 0.5, angle_rad: 0, size_m: 0.02, turn_rad: 0, side: "both" }]], ["comment", "a note"]]) { await ev(([id, p, v]) => window.__designer.command({ op: "set", ids: [id], path: p, value: v }), [c, p, v]); await idle(); }
    const s1 = await st();
    await ev((id) => window.__designer.command({ op: "set", ids: [id], path: "length_m", value: 0.5 }), c); await idle(); await settle(500);
    const s2 = await st();
    feat("results_stay_current", s0.design === "solved" && JSON.stringify(s1) === JSON.stringify(s0) && s2.design === "stale", { s0, s1, s2 });
    cov("DES-16", "costs, ticks, log, targets, looks and notes leave every result current; a length does not", R.features.results_stay_current);
  });

  // ---------------------------------------------------------------- G1: the page's work per frame with 200 parts
  async function big() {
    await load(IN.designs.big, "T24 frame rate");
    await three(); await seg("rd3-mode", "solid"); await click("#rd3-fit"); await settle(800);
    return ev(() => window.__designer.view3.V.scene.parts.length);
  }
  await section("frames", "UX-RD4", async () => {
    const n = await big(); await shot("3d_200_parts");
    const b = await ev(() => window.__designer.view3.bench(4), null, 120000);
    R.view3d = { components: n, work_ms: b.work_ms, work_p95_ms: b.work_p95_ms, draw_calls: b.draw_calls, triangles: b.triangles, frames_differ: b.frames_differ > 0, frames: b.frames, fps: b.fps, renderer: b.renderer, size: [b.width, b.height] };
    cov("UX-RD4", "200 parts turn", n >= 200 && b.frames > 5 && b.frames_differ > 0, R.view3d);
    log(`200 parts: ${n} drawn, ${b.work_ms.toFixed(2)} ms of work, ${b.draw_calls} draw calls, ${b.triangles} triangles, ${b.fps.toFixed(0)} fps on ${b.renderer}`);
  });
  async function fps() {
    const n = await big(), b = await ev(() => window.__designer.view3.bench(10), null, 180000);
    const m = await ev(() => { const v = window.__designer.view3; v.setMode("realistic"); return v.bench(5).then((q) => { v.setMode("solid"); return q; }); }, null, 180000);
    return { source: SOURCE, date: new Date().toISOString(), components: n, fps: b.fps, gap_p95_ms: b.gap_p95_ms, work_ms: b.work_ms, realistic_fps: m.fps, renderer: b.renderer, size: [b.width, b.height], code_hash: IN.code_hash };
  }

  // the tab checks below look at a rocket with something in every table
  await section("fill", "DES-14", async () => { await example("three-stage-model"); await api("POST", "/v1/design/build/record", { date: "2026-12-24", name: "as drawn" }); await refresh(); });

  // ---------------------------------------------------------------- tab switches
  await section("switch", "UX-RD4", async () => {
    const later = QUICK ? 5 : 8;
    for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
      await nav("home"); await settle(300);
      const first = await nav(pid);
      // a page with one new tab: switch to a neighbour and back for the later visits
      const all = await ev((pid) => [...window.__rs.shell.pages.get(pid).frame.tabsEl.children].map((b) => b.textContent), pid);
      for (const [i, t] of tabs.entries()) {
        await sleep(150);
        const ms = await tab(pid, t);
        R.page_switch[KEY(pid, t)] = { first_ms: i === 0 ? Math.max(first || 0, ms) : ms, later_ms: [] };
        await sleep(300); await stray(KEY(pid, t));
      }
      for (let k = 0; k < later; k++) {
        for (const t of tabs) {
          const other = all.find((x) => x !== t);
          await tab(pid, other); await sleep(120);
          R.page_switch[KEY(pid, t)].later_ms.push(await tab(pid, t)); await sleep(120);
        }
      }
    }
    cov("DES-15", "no table is wider than its box", !wides.length, wides);
    cov("UX-RD4", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  });

  // ---------------------------------------------------------------- contrast in four themes, keyboard walk
  await section("contrast", "UX-RD4", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t24Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setTheme(th);
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
        await nav(pid); await settle(600);
        for (const t of tabs) {
          await tab(pid, t); await settle(QUICK ? 300 : 700);
          const c = await ev(() => window.__t24Sample());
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

  await section("keyboard", "UX-RD4", async () => {
    for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
      await nav(pid); await settle(600);
      for (const t of tabs) {
        await tab(pid, t); await settle(600);
        await ev(() => { for (const d of document.querySelectorAll(".page:not([hidden]) details")) d.open = true; });     // what a fold holds is walked too
        // reached = the element, or one with the same stable key (tag, id, aria-label, text): a tab that redraws makes new elements
        await ev(() => { window.__t24seen = new Set(); window.__t24keys = new Set();
          window.__t24key = (e) => `${e.tagName}|${e.id || ""}|${e.getAttribute("aria-label") || ""}|${(e.textContent || "").trim().slice(0, 40)}`;
          (document.querySelector("[role=tablist] [role=tab][aria-selected=true]") || document.body).focus(); });
        const N = 500;
        for (let i = 0; i < N; i++) {
          await page.keyboard.press("Tab");
          if (i % 25 === 24) await sleep(10);
          await ev(() => { const a = document.activeElement; if (a) { window.__t24seen.add(a); window.__t24keys.add(window.__t24key(a)); } });
        }
        // Tab stops once in a group of radio buttons; its other choices are reached with the arrow keys (WAI-ARIA radio group). Each one Tab
        // did not reach is pressed to from its neighbour with a real key, must hold the focus after the page has redrawn, and is put back
        const arrows = {};
        const radios = await ev(() => [...document.querySelectorAll(".page:not([hidden]) input[type=radio]:not([disabled])")]
          .filter((e) => e.getBoundingClientRect().width > 0).map((e) => ({ id: e.id, name: e.name, checked: e.checked, seen: window.__t24keys.has(window.__t24key(e)) })));
        for (const r of radios.filter((x) => !x.seen)) {
          const group = radios.filter((x) => x.name === r.name), from = group.find((x) => x.checked && x.seen);
          if (!from) continue;
          await ev((id) => document.getElementById(id).focus(), from.id);
          const steps = (group.indexOf(r) - group.indexOf(from) + group.length) % group.length;
          for (let i = 0; i < steps; i++) { await page.keyboard.press("ArrowDown"); await settle(1500); }
          arrows[r.id] = await ev((id) => document.activeElement?.id === id && document.getElementById(id).checked, r.id);
          for (let i = 0; i < steps; i++) { await page.keyboard.press("ArrowUp"); await settle(1500); }
          arrows[r.id] = arrows[r.id] && await ev((id) => document.activeElement?.id === id && document.getElementById(id).checked, from.id);
          if (arrows[r.id]) await ev((id) => window.__t24keys.add(window.__t24key(document.getElementById(id))), r.id);
        }
        const counts = await ev(() => {
          const page = document.querySelector(".page:not([hidden])") || document.body;
          const sheet = page.querySelector(".sheet:not([hidden])");
          const region = [page.querySelector(".inputs-stack"), sheet].filter(Boolean);
          const sel = "a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";
          const vis = (e) => { const b = e.getBoundingClientRect(); const cs = getComputedStyle(e); return b.width > 0 && b.height > 0 && cs.visibility !== "hidden" && !e.closest("[hidden]"); };
          const all = region.flatMap((r) => [...r.querySelectorAll(sel)]).filter(vis).filter((e) => e.tabIndex >= 0 && !(e.tagName === "INPUT" && e.type === "file" && e.hidden));
          const missed = all.filter((e) => !window.__t24seen.has(e) && !window.__t24keys.has(window.__t24key(e)));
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
  for (const id of T24_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T24.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    if (args.fps) {
      fs.writeFileSync(path.join(OUT, "laptop_fps.json"), JSON.stringify(R, null, 1) + "\n");
      log(`${R.fps.toFixed(1)} frames per second with ${R.components} parts on ${R.renderer}`);
      await Promise.race([handle.close(), sleep(15000)]);
      process.exit(0);
    }
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T24: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T24: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: String(e.message || e).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
