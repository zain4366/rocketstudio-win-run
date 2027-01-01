#!/usr/bin/env node
// e2e_T22.cjs - T22 page run: the Structures page's Loads (UX-SR1; STR-01, STR-10), Fin flutter (UX-SR2; STR-02) and Heating tabs
// (AER-12); the Aerodynamics page's table import with one source per curve (AER-04, UX-AE2), High angle (AER-09) and Roll and wind
// tabs (AER-10, AER-11); the add-on part in the Rocket Designer and in the drag table (AER-13); RASAero II's case on the validation
// page; UX-PF1 tab switches, contrast in four themes (T18's sampler), the keyboard walk of every new tab and the instant picker moved
// with the arrow keys, 0 console errors and 0 external requests. Playwright over CDP into the installed app's WebView2 window on the
// laptop (source "webview2"), or a local Chromium against the development sidecar in the cloud (source "chrome-cloud", which verify_T22
// never counts). Writes <out>/ui.json (what verify_T22 P1-P4 read) and screenshots in <out>/ui.
//
// Its inputs (a design with materials whose strengths are on file, the table to import, a bad file) come from run_T22.py e2edata
// (<out>/logs/e2e_inputs.json, or --inputs FILE): our own numbers, nothing measured.
//
// Usage
//   node e2e_T22.cjs --cdp 9333 --out results/T22 --source webview2
//   node e2e_T22.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--quick]
// Exit 0 when the run finished (verify_T22 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T22");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const SOURCE = args.source || "unknown";
const QUICK = !!args.quick;
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// the tabs T22 added (verify_T22 NEW_TABS)
const NEW_PAGES = { structures: ["Loads", "Fin flutter", "Heating"], aero: ["High angle", "Roll and wind"] };
const T22_IDS = ["STR-01", "STR-02", "STR-10", "AER-04", "AER-09", "AER-10", "AER-11", "AER-12", "AER-13", "UX-SR1", "UX-SR2"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T22 P3 says "as T18")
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
  const browser = await chromium.launch({ executablePath: args.chrome || undefined, headless: true, args: ["--no-sandbox", "--disable-background-networking", "--no-first-run"] });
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
  const solve = (module) => job("/v1/project/solve", { module });
  const moduleOf = async (mid) => (await api("GET", `/v1/project/module/${mid}`)).body || {};
  const inputsOf = async (mid) => (await moduleOf(mid)).inputs || {};
  // What a screenshot shows and no other assertion would notice: an empty value written out as a word, a panel over its neighbour or
  // shorter than what it holds (as in T20's page test)
  const faults = () => ev(() => {
    const seen = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
    const inFlow = (e) => seen(e) && !["absolute", "fixed"].includes(getComputedStyle(e).position);
    const name = (e) => (e.id ? `#${e.id}` : `${e.tagName.toLowerCase()}.${[...e.classList].join(".")}`);
    const words = [], panels = [];
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) { const n = w.currentNode, e = n.parentElement; if (e && /(^|[^\w-])(null|undefined|NaN|\[object Object\])($|[^\w-])/.test(n.data) && !e.closest("script, style") && seen(e)) words.push(`${name(e)}: ${n.data.trim().slice(0, 60)}`); }
    for (const host of document.querySelectorAll(".sheet, .sheet-stack, .mini-row, .kpi-row")) {
      if (!seen(host)) continue;
      const kids = [...host.children].filter(inFlow);
      for (let i = 0; i < kids.length; i += 1) for (let j = i + 1; j < kids.length; j += 1) {
        const a = kids[i].getBoundingClientRect(), b = kids[j].getBoundingClientRect();
        const dx = Math.min(a.right, b.right) - Math.max(a.left, b.left), dy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (dx > 1 && dy > 1) panels.push(`${name(kids[i])} and ${name(kids[j])} overlap by ${Math.round(dy)} px`);
      }
    }
    for (const f of document.querySelectorAll(".sheet-figure")) if (seen(f) && getComputedStyle(f).overflowY === "visible" && f.scrollHeight > f.clientHeight + 1) panels.push(`${name(f)} holds ${f.scrollHeight - f.clientHeight} px more than its height`);
    return { words, panels };
  });
  const shot = async (name, id) => {
    const f = `T22_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f);
    const bad = await faults();
    cov(id, `${name}: no empty value is written out as a word`, bad.words.length === 0, bad.words);
    cov(id, `${name}: no panel lies over another or is shorter than what it holds`, bad.panels.length === 0, bad.panels);
  };
  const text = (sel) => ev((s) => { const e = document.querySelector(s); return e ? e.innerText : null; }, sel);
  const exists = (sel) => ev((s) => !!document.querySelector(s), sel);
  const click = (sel) => ev((s) => { const e = document.querySelector(s); if (!e) return false; e.click(); return true; }, sel);
  const change = (sel, v) => ev(([s, v]) => { const e = document.querySelector(s); if (!e) return false; e.value = v; e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); return true; }, [sel, v]);
  const undo = async () => { await api("POST", "/v1/project/undo", {}); await refresh(); await settle(500); };
  const section = async (name, id, fn) => { try { await fn(); } catch (e) { log(`  section ${name} crashed: ${e.message}`); R.notes.push(`${name}: ${String(e.message).slice(0, 300)}`); cov(id, `section ${name} ran`, false, String(e.message).slice(0, 300)); } };
  const near = (a, b, rel = 1e-9) => Number.isFinite(a) && Number.isFinite(b) && Math.abs(a - b) <= rel * Math.max(Math.abs(a), Math.abs(b), 1e-300);
  const tableRows = (id) => ev((s) => [...document.querySelectorAll(`#${s} tbody tr[data-k]`)].map((r) => [...r.children].map((c) => c.textContent)), id);
  const drawn = (id) => ev((s) => { const c = document.querySelector(`#${s} canvas`); if (!c || !c.width) return false; const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data; for (let i = 3; i < d.length; i += 4) if (d[i]) return true; return false; }, id);
  const ST = () => ev(() => { const s = window.__structures.loads.state.st; return s && { status: s.status, settings: s.settings, result: s.result }; });
  const solveLoads = async () => { await ev(() => { window.__structures.loads.solve(); }); return waitFor(() => { const S = window.__structures.loads.state; return S.st && S.st.status === "solved" && (!S.job || S.job.finished); }, null, 300000, 300); };
  const openTab = async (pid, t, ms = 900) => { await nav(pid); await settle(400); await tab(pid, t); await settle(ms); };
  const calc = async (kpiId) => { if (!await click(`#${kpiId} .kpi-calc`)) return null; await waitFor(() => { const m = document.querySelector(".modal"); return m && m.innerText.length > 80; }, null, 10000); await settle(500);
    const t = await text(".modal"); await page.keyboard.press("Escape"); await settle(300); return t; };
  const cred = async (kpiId) => { if (!await click(`#${kpiId} .badge-btn`)) return null; await settle(600); const t = await text(".cred-pop"); await page.keyboard.press("Escape"); await settle(300); return t; };

  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(2500);
  await api("POST", "/v1/project/settings", { mode: "full" });
  await setTheme("dark");
  await ev(() => window.__rs.prefs.set({ unit_system: "SI" }));

  // ---------------------------------------------------------------- the level 1 example with fibreglass parts and a 3-DOF flight
  let ok3 = false;
  await section("setup", "STR-01", async () => {
    const o = await api("POST", "/v1/examples/open", { id: IN.example });
    const fl = await inputsOf("flight");
    await api("POST", "/v1/project/inputs", { module: "flight", inputs: { ...fl, engine: "3dof", failure: { ...(fl.failure || {}), enabled: false } } });
    const d = await api("POST", "/v1/project/inputs", { module: "design", inputs: IN.design });
    await refresh();
    R.setup = { open: o.status, design: d.status };
    ok3 = o.status === 200 && d.status === 200;
    if (!ok3) throw new Error(`the example did not open: ${JSON.stringify(o.body).slice(0, 200)} ${JSON.stringify(d.body).slice(0, 200)}`);
  });

  // ---------------------------------------------------------------- UX-SR1: loads, diagrams, picker, tables
  let solvedResult = null;
  await section("loads", "UX-SR1", async () => {
    await openTab("structures", "Loads", 1200);
    const asked = await ev(() => { const b = [...document.querySelectorAll(".sheet[data-tab='Loads'] .empty button")].find((x) => /Solve loads/.test(x.textContent)); if (!b) return false; b.click(); return true; });
    cov("UX-SR1", "before the first solve the Loads tab says what Solve does and offers it", asked);
    if (!asked) await ev(() => { window.__structures.loads.solve(); });
    const done = await waitFor(() => { const S = window.__structures.loads.state; return S.st && S.st.status === "solved"; }, null, 300000, 300);
    await settle(1500);
    const r = solvedResult = ((await ST()) || {}).result;
    if (!done || !r) throw new Error("the loads did not solve");
    const w = r.worst, top = Math.max(...w.bending_moment_N_m.map(Math.abs));
    feat("shear_moment_diagrams", await drawn("st-shear") && await drawn("st-moment") && await drawn("st-axial") && w.x_m.length === w.shear_N.length && near(top, w.max_moment_N_m, 1e-6), { top, max: w.max_moment_N_m });
    // the outline and the diagrams on one x axis: the same left edge and width of the plotting area on the screen
    const ax = await ev(() => { const s = document.querySelector(".st-outline"), b = s.getBoundingClientRect(); const o = (id) => { const r = document.querySelector(`#${id} .u-over`).getBoundingClientRect(); return [r.left, r.width]; };
      return { outline: [b.left + Number(s.dataset.left), Number(s.dataset.width)], shear: o("st-shear"), moment: o("st-moment"), axial: o("st-axial"), shapes: s.querySelectorAll("polygon").length }; });
    feat("rocket_outline_same_axis", ax.shapes >= 3 && [ax.shear, ax.moment, ax.axial].every((q) => Math.abs(q[0] - ax.outline[0]) <= 1.5 && Math.abs(q[1] - ax.outline[1]) <= 1.5), ax);
    const stress = await tableRows("st-stress"), joints = await tableRows("st-joints"), buck = await tableRows("st-buckling");
    const all = [...r.parts, ...r.fins];
    feat("stress_margin_table", stress.length === all.length && all.some((p) => Number.isFinite(p.margin)) && stress.every((c, i) => c[1] === ({ pass: "Pass", fail: "Fail", warn: "Warn" }[all[i].verdict] || "Not judged")), { rows: stress.map((c) => c.slice(0, 3)) });
    feat("joint_table", r.joints.length >= 1 && joints.length === r.joints.length, { joints });
    feat("buckling_table", r.buckling.tubes.length >= 1 && buck.length === r.buckling.tubes.length && r.buckling.tubes.some((t) => t.ratio > 0), { buck });
    await shot("structures_loads", "UX-SR1");
    // the picker: a named instant from the list, then the slider with the arrow keys
    const k0 = await text("#st-kpi-moment"), l0 = await text("#st-pick-label");
    const sel = await ev(() => { const s = document.getElementById("st-event"); const o = [...s.options].find((x) => x.value !== "worst" && x.value !== "other"); if (!o) return null; s.value = o.value; s.dispatchEvent(new Event("change", { bubbles: true })); return o.textContent; });
    await waitFor(() => window.__structures.loads.state.inst, null, 15000);
    await settle(800);
    const inst = await ev(() => window.__structures.loads.state.inst && window.__structures.loads.state.inst.instant);
    const l1 = await text("#st-pick-label"), k1 = await text("#st-kpi-moment"), when = await text("#st-stress-when");
    feat("instant_picker", !!sel && !!inst && l1 !== l0 && k1 !== k0 && inst.shear_residual_rel <= 1e-6 && inst.moment_residual_rel <= 1e-6 && /At .+ s/.test(when || ""), { sel, l1, when });
    await page.focus("#st-instant");
    const v0 = await ev(() => +document.getElementById("st-instant").value);
    for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
    const v1 = await ev(() => +document.getElementById("st-instant").value);
    await settle(1500);
    const l2 = await text("#st-pick-label"), aria = await ev(() => document.getElementById("st-instant").getAttribute("aria-valuetext"));
    R.keyboard.instant_picker_keyboard = v1 !== v0 && l2 !== l1 && /largest bending moment/.test(aria || "");
    await ev(() => { const s = document.getElementById("st-event"); s.value = "worst"; s.dispatchEvent(new Event("change", { bubbles: true })); }); await settle(800);
    cov("UX-SR1", "the rocket's outline above the shear, bending-moment and axial diagrams on one x axis; the instant picked from the list and with the keys; stress and margin table",
      R.features.rocket_outline_same_axis && R.features.shear_moment_diagrams && R.features.instant_picker && R.features.stress_margin_table && R.keyboard.instant_picker_keyboard, { v0, v1 });
    cov("STR-01", "loads at the worst instant: diagrams in equilibrium, tube stress and fin root loads with their margins",
      w.shear_residual_rel <= 1e-6 && w.moment_residual_rel <= 1e-6 && r.fins.length >= 1 && r.fins[0].root_moment_N_m > 0 && R.features.stress_margin_table, { shear: w.shear_residual_rel, moment: w.moment_residual_rel });
    cov("STR-10", "joint and coupler loads, tube buckling under thrust, drag and bending", R.features.joint_table && R.features.buckling_table);
    // units, Show calculation, the credibility popover
    const si = await text("#st-kpi-moment .kpi-value");
    await ev(() => window.__rs.prefs.set({ unit_system: "Imperial" })); await settle(1500);
    const imp = await text("#st-kpi-moment .kpi-value");
    await ev(() => window.__rs.prefs.set({ unit_system: "SI" })); await settle(1200);
    feat("units", /N·m/.test(si || "") && /ft·lbf/.test(imp || "") && si !== imp, { si, imp });
    const c1 = await calc("st-kpi-moment"), c2 = await calc("st-kpi-margin");
    feat("show_calculation", /Show calculation/i.test(c1 || "") && /Show calculation/i.test(c2 || "") && /References|Reference/i.test(c1 || ""), { c1: (c1 || "").slice(0, 200) });
    const p = await cred("st-kpi-moment");
    feat("credibility_popover", !!p && /loads/i.test(p), { p: (p || "").slice(0, 200) });
  });

  // ---------------------------------------------------------------- UX-SR2: flutter
  await section("flutter", "UX-SR2", async () => {
    await openTab("structures", "Fin flutter", 1500);
    const F = solvedResult.flutter, f = F.fins[0];
    feat("flutter_plot", await drawn("st-flutter") && f.points.length >= 10 && F.altitude_m.length === f.points.length, { points: f.points.length });
    // the shading: pixels in the theme's pass or fail colour at the band's opacity
    const px = await ev(() => { const c = document.querySelector("#st-flutter canvas"), d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data; const q = document.createElement("canvas").getContext("2d");
      const rgb = (v) => { q.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(v).trim(); q.fillRect(0, 0, 1, 1); return [...q.getImageData(0, 0, 1, 1).data]; };
      const out = {}; for (const v of ["--success", "--danger"]) { const [r, g, b] = rgb(v); let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i + 3] > 35 && d[i + 3] < 80 && Math.abs(d[i] - r) < 14 && Math.abs(d[i + 1] - g) < 14 && Math.abs(d[i + 2] - b) < 14) n++; out[v] = n; } return out; });
    const above = f.points.some((q) => q.flutter_m_s > q.airspeed_m_s * (1 + F.warn)), below = f.points.some((q) => q.flutter_m_s < q.airspeed_m_s * (1 + F.warn));
    feat("flutter_margin_shaded", (!above || px["--success"] > 200) && (!below || px["--danger"] > 20) && (above || below), { px, above, below });
    const v = await text("#st-flutter-verdict");
    feat("flutter_badge", new RegExp(`^\\s*${f.verdict}`, "i").test(v || "") && f.verdict === (f.min_margin < F.fail ? "fail" : f.min_margin < F.warn ? "warn" : "pass"), { v, verdict: f.verdict, margin: f.min_margin });
    const c = await calc("st-kpi-flutter"), p = await cred("st-kpi-flutter");
    cov("UX-SR2", "flutter speed and flight speed against altitude on one plot, the margin shaded, a pass or warn badge", R.features.flutter_plot && R.features.flutter_margin_shaded && R.features.flutter_badge);
    cov("STR-02", "fin flutter along the trajectory after NACA TN 4197 with its smallest margin, its calculation and its validation case", Number.isFinite(f.min_margin) && /Show calculation/i.test(c || "") && /V-STR-01/.test(p || ""), { p: (p || "").slice(0, 200) });
    await shot("structures_flutter", "UX-SR2");
  });

  // ---------------------------------------------------------------- AER-12: heating
  await section("heating", "AER-12", async () => {
    await openTab("structures", "Heating", 1500);
    const H = solvedResult.heating, lab = await text("#st-heating-label");
    feat("heating_screening_label", /screening/i.test(lab || ""), { lab });
    const rows = await tableRows("st-heating-table");
    cov("AER-12", "stagnation and recovery temperature along the ascent against the materials' service temperatures, labelled screening",
      R.features.heating_screening_label && await drawn("st-heating") && rows.length === H.parts.length && rows.length >= 2 && H.max_total_K >= H.max_recovery_K, { rows: rows.map((c) => c.slice(0, 7)) });
    await shot("structures_heating", "AER-12");
  });

  // ---------------------------------------------------------------- stale after an edit, back after one undo
  await section("stale", "STR-01", async () => {
    await openTab("structures", "Loads", 800);
    const g = solvedResult.inputs.gust_m_s;
    await page.focus("#st-gust_m_s"); await page.keyboard.press("Control+A"); await page.keyboard.type(String(g + 2)); await page.keyboard.press("Enter"); await settle(1500);
    const s = await ST(), t = await text(".sheet[data-tab='Loads'] .banner");
    feat("stale_badge", s.settings.gust_m_s === g + 2 && s.status === "stale" && /Stale/.test(t || ""), { gust: s.settings.gust_m_s, status: s.status, t });
    await undo(); await ev(() => window.__structures.loads.load()); await settle(1000);
    const b = await ST();
    cov("STR-01", "a changed gust makes the loads stale; one undo makes them current again", R.features.stale_badge && b.status === "solved", { back: b.status });
  });

  // ---------------------------------------------------------------- AER-04, UX-AE2: import, one source per curve, the flight uses it
  await section("import", "AER-04", async () => {
    await openTab("aero", "Sweep", 1500);
    const before = ((await moduleOf("flight")).result || {}).values || {};
    await page.setInputFiles("#aero-import-file", { name: IN.bad.name, mimeType: "text/csv", buffer: Buffer.from(IN.bad.text, "utf8") }); await settle(1500);
    const code = await ev(() => { const e = document.querySelector("#aero-import-msg [data-code]"); return e && e.dataset.code; }), msg = await text("#aero-import-msg");
    feat("import_error_named", code === IN.bad.code && /line|row/i.test(msg || "") && !(await inputsOf("aero")).imported, { code, msg });
    await page.setInputFiles("#aero-import-file", { name: IN.table.name, mimeType: "text/csv", buffer: Buffer.from(IN.table.text, "utf8") });
    await waitFor(() => !!document.getElementById("aero-import-name"), null, 15000); await settle(800);
    const t = (await inputsOf("aero")).imported || {};
    feat("import_table", t.name === IN.table.name && t.mach.length === IN.table.rows && !!t.cd_off && !!t.cd_on && !!t.cna_per_rad && (await text("#aero-import-name") || "").includes(IN.table.name), { rows: (t.mach || []).length });
    // Cd from the table, CN_alpha stays built-in
    const def = await ev(() => ["cd", "cna"].map((c) => (document.querySelector(`input[name='aero-src-${c}']:checked`) || {}).value));
    await click("#aero-src-cd-imported"); await settle(1500);
    const src = (await inputsOf("aero")).flight_source || {};
    const now = await ev(() => ["cd", "cna"].map((c) => (document.querySelector(`input[name='aero-src-${c}']:checked`) || {}).value));
    feat("source_per_curve", def.join() === "builtin,builtin" && src.cd === "imported" && (src.cna || "builtin") === "builtin" && now.join() === "imported,builtin", { def, src, now });
    await click("#aero-sweep-run"); await settle(2500);
    const ov = await ev(() => { const s = window.__aero.state.sweep; return { n: (s.overlays || []).length, rows: (s.rows || []).length }; }), used = await text("#aero-sweep-used");
    feat("sweep_overlay", ov.n >= 1 && ov.rows >= 10 && await drawn("aero-sweep-plot") && new RegExp(IN.table.name.replace(".", "\\.") + "|import", "i").test(used || ""), { ov, used });
    await shot("aero_sweep_sources", "AER-04");
    const s = await solve("flight"); await refresh();
    const after = ((await moduleOf("flight")).result || {}).values || {};
    const a0 = (before.summary || {}).apogee_agl_m, a1 = (after.summary || {}).apogee_agl_m;
    cov("AER-04", "a table is imported, a bad file is refused by name, and the flight flies the chosen curve (20 % more drag flies lower)",
      R.features.import_table && R.features.import_error_named && R.features.source_per_curve && R.features.sweep_overlay && s.state === "done" && a1 < a0 && /imported table/.test((after.adapter || {}).drag_source || ""), { a0, a1, source: (after.adapter || {}).drag_source });
    await click("#aero-src-cd-builtin"); await settle(1000);
    const back = await solve("flight"); await refresh();
    const a2 = ((((await moduleOf("flight")).result || {}).values || {}).summary || {}).apogee_agl_m;
    cov("AER-04", "back on the built-in estimate the flight is the first one again", back.state === "done" && a2 === a0, { a0, a2 });
  });

  // ---------------------------------------------------------------- AER-09, AER-10, AER-11
  await section("high_angle", "AER-09", async () => {
    await openTab("aero", "High angle", 2000);
    const h = await ev(() => { const x = window.__aero.ext.state.high; return x && { a: x.alpha_deg, cp: x.cp_x_m, lin: x.cp_linear_m, cn: x.cn, cnl: x.cn_linear }; });
    const n = h ? h.a.length - 1 : 0;
    feat("cp_vs_alpha", !!h && h.a[n] >= 20 && h.cp[n] < h.lin && h.cn[n] > 0 && await drawn("aero-cp-alpha") && await drawn("aero-cn-alpha"), h && { to: h.a[n], cp: h.cp[n], linear: h.lin });
    await change("#aero-high-max", "20"); await settle(1500);
    const to = await ev(() => { const x = window.__aero.ext.state.high; return x.alpha_deg[x.alpha_deg.length - 1]; });
    const c = await calc("aero-kpi-cp-high");
    cov("AER-09", "CP and normal force against the angle of attack with nonlinear body lift, beside the linear method", R.features.cp_vs_alpha && to === 20 && /Show calculation/i.test(c || ""), { to });
    await change("#aero-high-max", "30"); await settle(1200);
    await shot("aero_high_angle", "AER-09");
  });
  await section("roll_wind", "AER-10", async () => {
    await openTab("aero", "Roll and wind", 2000);
    const get = () => ev(() => { const x = window.__aero.ext.state.roll; return x && { angle: x.misalignment.angle_deg, rows: x.misalignment.rows.map((q) => [q.speed_m_s, q.roll_rate_rad_s]), judged: x.misalignment.resonance.judged, wc: x.weathercock.rows, own: x.weathercock.own }; });
    const a = await get();
    await page.focus("#aero-mis-angle"); await page.keyboard.press("Control+A"); await page.keyboard.type("1 deg"); await page.keyboard.press("Enter"); await settle(2000);
    const b = await get(), n = a.rows.length - 1;
    feat("misalignment_roll", near(a.angle, 0.5, 1e-9) && near(b.angle, 1, 1e-9) && a.rows[n][1] > 0 && near(b.rows[n][1], 2 * a.rows[n][1], 1e-6) && await drawn("aero-roll-plot"), { a: a.angle, b: b.angle, r0: a.rows[n], r1: b.rows[n] });
    cov("AER-10", "roll rate from a fin misalignment, proportional to the angle, with the roll-pitch resonance judged", R.features.misalignment_roll && a.judged && !!(await text("#aero-roll-verdict")));
    const okw = a.wc.length >= 20 && a.wc.every((q) => near(q.angle_deg, (Math.atan2(q.wind_m_s, q.speed_m_s) * 180) / Math.PI, 1e-9) || q.angle_deg === 0 && q.wind_m_s === 0);
    feat("weathercock_plot", okw && await drawn("aero-weathercock"), { n: a.wc.length });
    cov("AER-11", "weathercocking against rail-exit speed and wind, with this rocket's own point after a flight", R.features.weathercock_plot && !!a.own && /leaves the rail/.test(await text("#aero-weathercock-own") || ""), { own: a.own });
    await shot("aero_roll_wind", "AER-10");
  });

  // ---------------------------------------------------------------- AER-13: the add-on part
  await section("addon", "AER-13", async () => {
    await nav("designer"); await waitFor(() => window.__designer && window.__designer.S.design && window.__designer.S.live, null, 30000); await settle(1500);
    const d0 = await inputsOf("design"), live0 = await ev(() => window.__designer.S.live.apogee);
    const tube = await ev(() => { const li = document.querySelector("[role=treeitem][data-type=body_tube]"); if (!li) return null; (li.firstElementChild || li).click(); return li.dataset.id; });
    await waitFor((id) => window.__designer.S.sel.includes(id), tube, 10000); await settle(800);
    const pressed = await click("#rd-add-add_on"); await settle(2500);
    const part = await ev(() => { const li = document.querySelector("[role=treeitem][data-type=add_on]"); return li && li.dataset.id; });
    const walk = (c, out = []) => { out.push(c); for (const k of c.children || []) walk(k, out); return out; };
    const d1 = await inputsOf("design"), comp = walk(d1.rocket).find((c) => c.type === "add_on");
    const live1 = await ev(() => window.__designer.S.live.apogee);
    feat("addon_in_designer", pressed && !!part && !!comp && !!comp.addon_kind && comp.width_m > 0 && comp.height_m > 0 && JSON.stringify(live0) !== JSON.stringify(live1), { tube, part, kind: comp && comp.addon_kind });
    await shot("designer_addon", "AER-13");
    await openTab("aero", "Drag breakdown", 2500);
    const rows = await tableRows("aero-addon-table");
    feat("addon_in_drag_table", rows.length === 1 && /coefficient from/.test(rows[0].join(" ")), { rows });
    await undo();
    const same = JSON.stringify(await inputsOf("design")) === JSON.stringify(d0);
    cov("AER-13", "an add-on part placed in the Rocket Designer changes the live apogee, has its own drag row with what it is valid for, and one undo removes it",
      R.features.addon_in_designer && R.features.addon_in_drag_table && same, { same });
  });

  await section("validation", "AER-04", async () => {
    await openTab("help", "Validation", 2000);
    await waitFor(() => !!document.querySelector("#help-validation .val-case"), null, 20000);
    const c = await ev(() => { const s = document.getElementById("val-case-V-AERO-02"); return s && { rows: s.querySelectorAll("tbody tr").length, text: s.textContent.slice(0, 4000) }; });          // not innerText: cases out of sight are not drawn (T32)
    feat("rasaero_on_validation_page", !!c && c.rows >= 30 && /RASAero II/.test(c.text) && /CD/.test(c.text) && /CP/.test(c.text), { rows: c && c.rows });
    await ev(() => { const s = document.getElementById("val-case-V-AERO-02"); if (s) s.scrollIntoView(); }); await settle(400);
    await shot("help_validation_rasaero", "AER-04");
  });

  // ---------------------------------------------------------------- UX-PF1 on every new tab
  await section("switch", "UX-SR1", async () => {
    const later = QUICK ? 5 : 8;
    for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
      await nav("home"); await settle(300);
      const first = await nav(pid);
      // a page with one new tab: switch to a neighbour and back for the later visits
      const all = await ev((pid) => [...window.__rs.shell.pages.get(pid).frame.tabsEl.children].map((b) => b.textContent), pid);
      for (const [i, t] of tabs.entries()) {
        await sleep(150);
        const ms = await tab(pid, t);
        R.page_switch[`${pid}/${t}`] = { first_ms: i === 0 ? Math.max(first || 0, ms) : ms, later_ms: [] };
      }
      for (let k = 0; k < later; k++) {
        for (const t of tabs) {
          const other = all.find((x) => x !== t);
          await tab(pid, other); await sleep(120);
          R.page_switch[`${pid}/${t}`].later_ms.push(await tab(pid, t)); await sleep(120);
        }
      }
    }
  });

  // ---------------------------------------------------------------- contrast in four themes, keyboard walk
  await section("contrast", "UX-SR1", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t22Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setTheme(th);
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
        await nav(pid); await settle(600);
        for (const t of tabs) {
          await tab(pid, t); await settle(QUICK ? 300 : 700);
          const c = await ev(() => window.__t22Sample());
          agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(`${pid}/${t}`);
          if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${pid}/${t}: ${c.worst_text_where}`; }
          if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${pid}/${t}: ${c.worst_line_where}`; }
          for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: `${pid}/${t}`, ...f });
        }
      }
      R.contrast[th] = agg;
      log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)}`);
    }
    await setTheme("dark");
  });

  await section("keyboard", "UX-SR1", async () => {
    for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
      await nav(pid); await settle(600);
      for (const t of tabs) {
        await tab(pid, t); await settle(600);
        // reached = the element, or one with the same stable key (tag, id, aria-label, text): a tab that redraws makes new elements
        await ev(() => { window.__t22seen = new Set(); window.__t22keys = new Set();
          window.__t22key = (e) => `${e.tagName}|${e.id || ""}|${e.getAttribute("aria-label") || ""}|${(e.textContent || "").trim().slice(0, 40)}`;
          (document.querySelector("[role=tablist] [role=tab][aria-selected=true]") || document.body).focus(); });
        const N = 500;
        for (let i = 0; i < N; i++) {
          await page.keyboard.press("Tab");
          if (i % 25 === 24) await sleep(10);
          await ev(() => { const a = document.activeElement; if (a) { window.__t22seen.add(a); window.__t22keys.add(window.__t22key(a)); } });
        }
        // Tab stops once in a group of radio buttons; its other choices are reached with the arrow keys (WAI-ARIA radio group). Each one Tab
        // did not reach is pressed to from its neighbour with a real key, must hold the focus after the page has redrawn, and is put back
        const arrows = {};
        const radios = await ev(() => [...document.querySelectorAll(".page:not([hidden]) input[type=radio]:not([disabled])")]
          .filter((e) => e.getBoundingClientRect().width > 0).map((e) => ({ id: e.id, name: e.name, checked: e.checked, seen: window.__t22keys.has(window.__t22key(e)) })));
        for (const r of radios.filter((x) => !x.seen)) {
          const group = radios.filter((x) => x.name === r.name), from = group.find((x) => x.checked && x.seen);
          if (!from) continue;
          await ev((id) => document.getElementById(id).focus(), from.id);
          const steps = (group.indexOf(r) - group.indexOf(from) + group.length) % group.length;
          for (let i = 0; i < steps; i++) { await page.keyboard.press("ArrowDown"); await settle(1500); }
          arrows[r.id] = await ev((id) => document.activeElement?.id === id && document.getElementById(id).checked, r.id);
          for (let i = 0; i < steps; i++) { await page.keyboard.press("ArrowUp"); await settle(1500); }
          arrows[r.id] = arrows[r.id] && await ev((id) => document.activeElement?.id === id && document.getElementById(id).checked, from.id);
          if (arrows[r.id]) await ev((id) => window.__t22keys.add(window.__t22key(document.getElementById(id))), r.id);
        }
        const counts = await ev(() => {
          const page = document.querySelector(".page:not([hidden])") || document.body;
          const sheet = page.querySelector(".sheet:not([hidden])");
          const region = [page.querySelector(".inputs-stack"), sheet].filter(Boolean);
          const sel = "a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";
          const vis = (e) => { const b = e.getBoundingClientRect(); const cs = getComputedStyle(e); return b.width > 0 && b.height > 0 && cs.visibility !== "hidden" && !e.closest("[hidden]"); };
          const all = region.flatMap((r) => [...r.querySelectorAll(sel)]).filter(vis).filter((e) => e.tabIndex >= 0 && !(e.tagName === "INPUT" && e.type === "file" && e.hidden));
          const missed = all.filter((e) => !window.__t22seen.has(e) && !window.__t22keys.has(window.__t22key(e)));
          return { focusable: all.length, reached: all.length - missed.length, missed: missed.slice(0, 5).map((e) => `${e.tagName.toLowerCase()}#${e.id}.${String(e.getAttribute("class") || "").split(" ")[0]} ${e.getAttribute("aria-label") || ""}`) };
        });
        R.keyboard.tabs[`${pid}/${t}`] = { ...counts, by_arrow_keys: arrows };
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
  for (const id of T22_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T22.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T22: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T22: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: String(e.message || e).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
