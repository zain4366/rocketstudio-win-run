#!/usr/bin/env node
// e2e_T23.cjs - T23 page run: the three-stage example flown (SH-09, FLT-05), the event bar (FLT-19), the 3-D view and the map file (FLT-11,
// UX-F3), sensor data (FLT-21), stored launch sites and declination (FLT-20), the download buttons while Online data is off and outside HRRR's
// area (FLT-02; nothing is ever requested here), the turning Earth (FLT-08), air brakes (FLT-07), the simulations table (FLT-14, UX-F6),
// flights and a real altimeter log over each other with the log wizard (FLT-13, FLT-22, UX-F7), stages, pods and boosters in the Rocket
// Designer (DES-01); tab switches, contrast in four themes (T18's sampler), the keyboard walk, 0 console errors and 0 external requests.
// Playwright over CDP into the installed app's WebView2 window on the laptop (source "webview2"), or a local Chromium against the development
// sidecar elsewhere (source "chrome-cloud", which verify_T23 never counts). Writes <out>/ui.json (what verify_T23 P1-P4 read) and
// screenshots in <out>/ui. The log files come from run_T23.py e2edata (<out>/logs/e2e_inputs.json, or --inputs FILE).
//
// Usage
//   node e2e_T23.cjs --cdp 9333 --out results/T23 --source webview2
//   node e2e_T23.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--quick]
// Exit 0 when the run finished (verify_T23 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T23");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const SOURCE = args.source || "unknown";
const QUICK = !!args.quick;
const W = 1440, H = 860;                         // the inside of the installed app's own window
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// the tabs T23 added (verify_T23 NEW_TABS)
const NEW_PAGES = { flight: ["Summary", "Trajectory", "Simulations", "Compare"], designer: ["Side view"] };
const KEY = (pid, t) => (pid === "designer" ? "designer/Rocket" : `${pid}/${t}`);     // verify_T23 NEW_TABS
const T23_IDS = ["FLT-02", "FLT-05", "FLT-07", "FLT-08", "FLT-11", "FLT-13", "FLT-14", "FLT-19", "FLT-20", "FLT-21", "FLT-22", "DES-01", "SH-09", "UX-F6", "UX-F7"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T23 P3 says "as T18")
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
  const browser = await chromium.launch({ executablePath: args.chrome || undefined, headless: true, ignoreDefaultArgs: ["--hide-scrollbars"], args: ["--no-sandbox", "--disable-background-networking", "--no-first-run"] });      // scroll bars take room in the app too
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
  const shot = async (name) => { const f = `T23_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); };
  const strays = [];                                                          // a bare "null" or "undefined" that a page prints as text
  const stray = async (where) => { const bad = await ev(() => { const out = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); while (w.nextNode()) { const n = w.currentNode, e = n.parentElement; if (/^(null|undefined|NaN|\[object Object\])$/.test(n.nodeValue.trim()) && e && e.offsetParent && !/^(SCRIPT|STYLE)$/.test(e.tagName)) out.push(e.id || e.className || e.tagName); } return out; }); strays.push(...bad.map((b) => `${where}: ${b}`)); };
  const text = (sel) => ev((s) => { const e = document.querySelector(s); return e ? e.innerText : null; }, sel);
  const exists = (sel) => ev((s) => !!document.querySelector(s), sel);
  const click = (sel) => ev((s) => { const e = document.querySelector(s); if (!e) return false; e.click(); return true; }, sel);
  const change = (sel, v) => ev(([s, v]) => { const e = document.querySelector(s); if (!e) return false; e.value = v; e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); return true; }, [sel, v]);
  const undo = async () => { await api("POST", "/v1/project/undo", {}); await refresh(); await settle(500); };
  const section = async (name, id, fn) => { try { await fn(); } catch (e) { log(`  section ${name} crashed: ${e.message}`); R.notes.push(`${name}: ${String(e.message).slice(0, 300)}`); cov(id, `section ${name} ran`, false, String(e.message).slice(0, 300)); } };
  const drawn = (sel) => ev((s) => { const c = document.querySelector(`${s} canvas`); if (!c || !c.width) return false; const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data; for (let i = 3; i < d.length; i += 4) if (d[i]) return true; return false; }, sel);
  const openTab = async (pid, t, ms = 900) => { await nav(pid); await settle(400); await tab(pid, t); await settle(ms); };
  const FL = async () => (await api("GET", "/v1/flight/state")).body || {};
  const X = async () => (await api("GET", "/v1/flight/extras")).body || {};
  const reload = async () => { await refresh(); await ev(() => window.__flight.reload()); await settle(500); };
  const typeIn = async (sel, v) => { await page.focus(sel); await page.keyboard.press("Control+A"); await page.keyboard.type(String(v)); await page.keyboard.press("Enter"); await settle(900); };
  const primary = async () => { const ok = await click(".modal .btn.primary"); await settle(900); return ok; };
  const fly = async () => { const s = await ev(async () => { const j = await window.__flight.solve(); return j && j.state; }, null, 1200000); await settle(1200); return s === "done" && (await FL()).status === "solved"; };
  const jobless = (host, ms = 900000) => waitFor((h) => !document.querySelector(`${h} .progress`), host, ms, 300);
  const undoTo = async (read, want, most = 12) => { for (let k = 0; k <= most; k++) { if (JSON.stringify(await read()) === want) return true; if (k < most) await undo(); } return false; };
  const lastAction = (re) => waitFor((s) => { const m = document.body.innerText.match(new RegExp(s)); return m && m[1]; }, re, 30000, 200);
  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(2500);
  await api("POST", "/v1/project/settings", { mode: "full" });
  await setTheme("dark");
  await ev(() => window.__rs.prefs.set({ unit_system: "SI" }));

  // ---------------------------------------------------------------- SH-09: the example, opened as the app opens it, and its flight
  let extras = null;
  await section("example", "SH-09", async () => {
    const x = ((await api("GET", "/v1/examples")).body || {}).examples || [];
    const mine = x.find((e) => e.id === IN.example);
    const o = await api("POST", "/v1/examples/open", { id: IN.example });
    await refresh();
    await openTab("flight", "Summary", 1200);
    const flown = await fly();
    const st = await FL(); extras = await X();
    const s = extras.staging || {}, stages = new Set((s.burns || []).map((b) => b.stage)).size;
    const down = (s.parts || []).filter((p) => p.landed).length + ((st.result || {}).events || []).filter((e) => e.kind === "landing").length;
    feat("example_three_stage", !!mine && o.status === 200 && flown && stages === 3 && down === 3, { listed: !!mine, open: o.status, flown, stages, down, status: st.status, error: st.error });
    cov("SH-09", "the three-stage example is listed, opens and flies; three stages burn and three parts land", R.features.example_three_stage);
    const rows = await ev(() => { const t = document.querySelector("#fl-staging"); return t ? t.innerText : ""; });
    cov("FLT-05", "the Summary tab lists when each stage burns, separates and lands", /separates/.test(rows) && /burns/.test(rows), rows.slice(0, 200));
    await shot("summary");
  });

  await section("timeline", "FLT-19", async () => {
    await openTab("flight", "Summary", 800);
    const up = await ev(() => Number(document.querySelector("#fl-timeline").dataset.events));
    await click("#fl-timeline-span [data-value=all]"); await settle(500);
    const all = await ev(() => Number(document.querySelector("#fl-timeline").dataset.events));
    const label = await ev(() => document.querySelector("#fl-timeline canvas").getAttribute("aria-label"));
    const clash = await ev(() => { const b = document.querySelector("#fl-timeline").labels || [], H = document.querySelector("#fl-timeline canvas").clientHeight, W = document.querySelector("#fl-timeline canvas").clientWidth; const out = b.filter((q) => q.left < 0 || q.right > W || q.bottom > H).map((q) => `${q.text} is cut off`);
      for (let i = 0; i < b.length; i++) for (let j = 0; j < i; j++) if (b[i].left < b[j].right && b[j].left < b[i].right && b[i].top < b[j].bottom && b[j].top < b[i].bottom) out.push(`${b[i].text} on ${b[j].text}`); return { labels: b.length, out }; });
    await ev(() => document.querySelector("#fl-timeline").scrollIntoView({ block: "center" })); await shot("event_bar");
    const want = extras.timeline.events;
    feat("timeline_bar", up > 0 && all === want.length && await drawn("#fl-timeline") && want.every((e) => label.includes(e.label)) && clash.labels === want.length && !clash.out.length, { up, all, want: want.length, clash });
    cov("FLT-19", "the event bar shows every event of the flight with its time, no label on another, and the part up to the apogee on its own", R.features.timeline_bar && up < all);
  });

  // ---------------------------------------------------------------- FLT-11, UX-F3: the 3-D view and the map file
  await section("trajectory", "FLT-11", async () => {
    await openTab("flight", "Trajectory", 900);
    await click("#fl-traj-view [data-value='3d']");
    await waitFor(() => document.querySelector("#fl-traj-3d canvas"), null, 20000); await settle(900);
    const at = () => ev(() => { const d = document.querySelector("#fl-traj-3d").dataset; return { az: +d.az, el: +d.el, zoom: +d.zoom }; });
    const a = await at(), first = await drawn("#fl-traj-3d");
    await ev(() => document.querySelector("#fl-traj-3d").scrollIntoView({ block: "center" })); await settle(300);
    const box = await ev(() => { const r = document.querySelector("#fl-traj-3d").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; });
    await page.mouse.move(box[0], box[1]); await page.mouse.down(); await page.mouse.move(box[0] + 80, box[1] + 30, { steps: 4 }); await page.mouse.up(); await settle(300);
    const b = await at();
    await page.mouse.wheel(0, -240); await settle(300);
    const z = await at();
    feat("track3d_orbit", first && b.az !== a.az && b.el !== a.el && z.zoom > b.zoom && await drawn("#fl-traj-3d"), { a, b, z });
    await page.focus("#fl-traj-3d");
    await page.keyboard.press("Home"); const h0 = await at();
    await page.keyboard.press("ArrowRight"); await page.keyboard.press("ArrowUp"); await page.keyboard.press("+"); const k = await at();
    await page.keyboard.press("Home"); const h1 = await at();
    R.keyboard.track3d_keyboard = k.az !== h0.az && k.el !== h0.el && k.zoom > h0.zoom && JSON.stringify(h0) === JSON.stringify(h1);
    cov("FLT-11", "the 3-D trajectory turns and zooms with the mouse and with the keyboard", R.features.track3d_orbit && R.keyboard.track3d_keyboard, { h0, k, h1 });
    await shot("trajectory_3d");
    await click("#fl-kml");
    const p = await waitFor(() => { const e = document.querySelector("#fl-kml-saved"); return e && e.dataset.path; }, null, 60000);
    const kml = p && fs.existsSync(p) ? fs.readFileSync(p, "utf8") : "";
    feat("kml_export", /\.kml$/.test(p || "") && kml.includes("http://www.opengis.net/kml/2.2") && (kml.match(/<LineString>|<gx:Track>/g) || []).length >= 3, { bytes: kml.length });
    cov("FLT-11", "the map file is saved with the flight and both dropped stages in it", R.features.kml_export);
  });

  await section("sensors", "FLT-21", async () => {
    await openTab("flight", "Trajectory", 600);
    await click("#fl-avionics-open"); await waitFor(() => document.querySelector("#fl-av-table"), null, 10000);
    const fits = await ev(() => { const b = document.querySelector("#fl-av-table").closest(".modal-body"); return { need: b.scrollWidth, have: b.clientWidth }; });
    await shot("sensors");
    await primary();
    const r = await waitFor(() => { const e = document.querySelector("#fl-avionics-saved"); return e && { rows: Number(e.dataset.rows), path: e.dataset.path }; }, null, 900000, 400);
    const text = r && fs.existsSync(r.path) ? fs.readFileSync(r.path, "utf8") : "";
    feat("avionics_export", !!r && r.rows > 100 && text.split(/\r?\n/).filter((l) => l && !l.startsWith("#")).length >= r.rows && fits.need <= fits.have, r && { rows: r.rows, bytes: text.length, fits });
    cov("FLT-21", "the sensors' readings are saved as a CSV file", R.features.avionics_export);
  });

  // ---------------------------------------------------------------- FLT-20: sites and declination; FLT-02: the buttons, without a request
  await section("sites", "FLT-20", async () => {
    await openTab("flight", "Summary", 600);
    const before = ((await X()).sites || []).length, name = "Page check field";
    const env = async () => (await FL()).environment_inputs || {}, want = JSON.stringify(await env());
    await ev((v) => { const e = document.querySelector("#fl-site-name"); e.value = v; }, name);
    await click("#fl-site-save");
    await waitFor((n) => [...document.querySelectorAll("#fl-site-list option")].some((o) => o.textContent === n), name, 20000); await settle(1200);
    const x = await X(), mine = (x.sites || []).find((s) => s.name === name);
    const chosen = await ev(() => { const s = document.querySelector("#fl-site-list"); return s.selectedOptions[0] && s.selectedOptions[0].textContent; });
    const deg = await ev(() => Number(document.querySelector("#fl-declination").dataset.deg)), words = await text("#fl-declination");
    feat("declination_shown", Number.isFinite(deg) && deg === x.declination.declination_deg && /West|East/.test(words || ""), { deg, words });
    await click("#fl-site-remove"); await waitFor(() => document.querySelector(".modal"), null, 10000); await settle(300);
    await ev(() => { const b = [...document.querySelectorAll(".modal button")].find((q) => /Remove/.test(q.textContent)); if (b) b.click(); }); await settle(1500);
    const after = ((await X()).sites || []).length;
    const back = await undoTo(env, want); await reload();                       // using a stored site writes its name into the project
    feat("site_library", !!mine && chosen === name && after === before, { stored: !!mine, chosen, before, after });
    cov("FLT-20", "a launch site is stored, chosen and removed; the magnetic declination and the compass reading stand beside it", R.features.site_library && R.features.declination_shown && back, { back });
  });

  await section("downloads", "FLT-02", async () => {
    const sent = async () => ((await api("GET", "/v1/online/status")).body || {}).net_log.requests;
    const was = ((await api("GET", "/v1/online/status")).body || {}).enabled, n0 = await sent();
    const ids = ["hrrr", "gfs", "era5", "sounding", "terrain"];
    const look = () => ev((ids) => ids.map((k) => ({ k, off: document.querySelector(`#fl-dl-${k}`).disabled, why: document.querySelector(`#fl-dl-${k}-why`).textContent })), ids);
    try {
      await api("PUT", "/v1/online/settings", { enabled: false }); await openTab("flight", "Summary", 500); await reload();
      const off = await look();
      feat("download_buttons_greyed_offline", off.every((b) => b.off && /Online data is off/.test(b.why)) && await exists("#fl-offline-note"), off);
      await ev(() => document.querySelector("#fl-online").scrollIntoView({ block: "center" })); await shot("downloads_off");
      await api("PUT", "/v1/online/settings", { enabled: true }); await reload();
      const on = await look(), h = on.find((b) => b.k === "hrrr");
      feat("hrrr_outside_domain_message", h.off && /outside the area HRRR covers/i.test(h.why) && !on.find((b) => b.k === "gfs").off, on);
      await shot("downloads_outside_hrrr");
    } finally { await api("PUT", "/v1/online/settings", { enabled: !!was }); }
    await api("PUT", "/v1/online/settings", { enabled: false }); await reload();
    cov("FLT-02", "the five download buttons are greyed while Online data is off and say why; a site outside HRRR's area gets a clear message", R.features.download_buttons_greyed_offline && R.features.hrrr_outside_domain_message);
    cov("FLT-02", "nothing was requested", await sent() === n0, { before: n0, after: await sent() });
  });

  // ---------------------------------------------------------------- units; FLT-08: the turning Earth makes the flight stale, undo makes it current
  await section("units", "FLT-05", async () => {
    await openTab("flight", "Summary", 600);
    const si = await text(".sheet[data-tab='Summary'] .kpi");
    await ev(() => window.__rs.prefs.set({ unit_system: "Imperial" })); await settle(900);
    const im = await text(".sheet[data-tab='Summary'] .kpi");
    await ev(() => window.__rs.prefs.set({ unit_system: "SI" })); await settle(600);
    feat("units", /\bm\b/.test(si || "") && /\bft\b/.test(im || ""), { si, im });
  });

  await section("earth", "FLT-08", async () => {
    await openTab("flight", "Summary", 600);
    await ev(() => { const c = document.querySelector("#fl-adv-card"); const b = c && c.querySelector("[aria-expanded=false]"); if (b) b.click(); }); await settle(400);
    const read = async () => (await FL()).inputs || {}, want = JSON.stringify(await read());
    await click("#fl-earth-rotation"); await settle(1500);
    const st = await FL(), t = await text(".sheet[data-tab='Summary'] .banner");
    feat("stale_badge", st.status === "stale" && /Stale/.test(t || ""), { status: st.status, t });
    feat("earth_card", ((st.inputs || {}).earth || {}).rotation === false && /latitude/i.test(await text("#fl-earth") || ""), st.inputs);
    const back = await undoTo(read, want); await reload();
    cov("FLT-08", "the Earth's rotation is switched off in one step, which makes the flight stale; undo makes it current again", R.features.earth_card && back && (await FL()).status === "solved", { back, status: (await FL()).status });
  });

  // ---------------------------------------------------------------- FLT-14, UX-F6: the simulations table
  await section("simulations", "UX-F6", async () => {
    await openTab("flight", "Simulations", 700);
    const rows = async () => ((await X()).simulations || {}).rows || [];
    const add = async (name, set) => { await click("#fl-sim-add"); await waitFor(() => document.querySelector("#fl-sim-name"), null, 10000); await change("#fl-sim-name", name); for (const [k, v] of Object.entries(set)) await change(`#fl-sim-${k}`, String(v)); await primary(); };
    await add("Calm, fast estimate", { engine: "3dof", wind: 0 });
    await add("Windy, fast estimate", { engine: "3dof", wind: 5, from: 250 });
    const fresh = await rows();
    await click("#fl-sim-run-all"); await sleep(800); await jobless("#fl-sim-job"); await settle(1200);
    const flown = await rows();
    await click("#fl-sim-combine"); await waitFor(() => document.querySelector("#fl-combo-winds"), null, 10000); await change("#fl-combo-winds", "2, 4"); await primary();
    const more = await rows();
    const pick = async (id, on = true) => { await ev(([i, on]) => { const c = document.getElementById(`fl-sim-pick-${i}`); if (c && c.checked !== on) c.click(); }, [id, on]); await settle(200); };
    const one = more[2] && more[2].id;
    await pick(one); await click("#fl-sim-run-selected"); await sleep(800); await jobless("#fl-sim-job"); await settle(1200);
    const picked = await rows();
    feat("simtable_run_selected", more.length === 4 && picked[2].status === "up_to_date" && picked[3].status === "not_run", picked.map((r) => [r.name, r.status, r.error && r.error.message]));
    await click("#fl-sim-csv");
    const file = await lastAction("Table saved: (.*\\.csv)"), csv = file && fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "";
    feat("simtable_csv", csv.split(/\r?\n/).filter(Boolean).length === picked.length + 1 && /apogee_agl_m/.test(csv), { file: file && path.basename(file), lines: csv.split(/\r?\n/).length });
    await shot("simulations");
    const box = await ev(() => { const b = document.querySelector(".fl-sim-scroll"); return { need: b.scrollWidth, have: b.clientWidth }; });
    feat("simtable_fits", box.need <= box.have + 1, box);                       // the last buttons of a row are in sight without scrolling sideways
    cov("UX-F6", "the whole table with its buttons fits the page", R.features.simtable_fits);
    const env = async () => (await FL()).environment_inputs || {}, want = JSON.stringify(await env());
    await typeIn("#fl-incl", 85); await settle(1000);
    const old = await rows();
    const badges = await ev(() => [...document.querySelectorAll("#fl-sim-table tbody tr")].map((r) => r.dataset.status));
    const back = await undoTo(env, want); await reload();
    const again = await rows();
    feat("simtable_status", fresh.every((r) => r.status === "not_run") && flown.every((r) => r.status === "up_to_date") && old.slice(0, 3).every((r) => r.status === "outdated") && JSON.stringify(badges) === JSON.stringify(old.map((r) => r.status))
      && back && again.slice(0, 3).every((r) => r.status === "up_to_date"), { fresh: fresh.map((r) => r.status), flown: flown.map((r) => r.status), old: old.map((r) => r.status), badges, again: again.map((r) => r.status) });
    cov("FLT-14", "rows for wind and engine are added one by one and as combinations, flown together or picked, and saved as a CSV file", R.features.simtable_run_selected && R.features.simtable_csv);
    cov("UX-F6", "each row says whether it was flown, is up to date or outdated, in the table as in the project", R.features.simtable_status);
    await tab("flight", "Simulations"); await settle(500);
    for (const [k, r] of again.entries()) await pick(r.id, k < 2);
    await click("#fl-sim-compare"); await waitFor(() => document.querySelector("#fl-cmp-diff canvas"), null, 30000); await settle(1200);
    const n = await ev(() => { const l = window.__flight.compare.state.last; return l && l.curves.length; });
    cov("UX-F6", "two picked rows open in the Compare tab", n === 2 && await drawn("#fl-cmp-plot"), { n });
  });

  // ---------------------------------------------------------------- FLT-13, FLT-22, UX-F7: a real log, the wizard, the comparison
  await section("logs", "UX-F7", async () => {
    await openTab("flight", "Compare", 900);
    const logs = async () => (await X()).logs || [];
    const file = (f) => path.resolve(__dirname, "..", "..", f);
    await page.setInputFiles("#fl-log-file", file(IN.log));
    const r = await waitFor(() => { const e = document.querySelector("#fl-log-read-0"); return e && { maker: e.dataset.maker, text: e.textContent }; }, null, 120000, 300);
    await ev(() => document.querySelector("#fl-log-wizard").scrollIntoView({ block: "start" })); await settle(300);
    await shot("log_recognised");
    await click("#fl-log-import"); await waitFor(() => document.querySelector(".fl-entry[data-kind=log]"), null, 60000); await settle(1200);
    const a = await logs();
    feat("log_wizard", !!r && r.maker === IN.maker && a.length === 1 && Math.abs(a[0].summary.max_height_m - IN.max_height_m) < 0.01, { r, log: a[0] && { maker: a[0].maker, rows: a[0].rows_read, top: a[0].summary && a[0].summary.max_height_m } });
    cov("FLT-22", "an altimeter's own file is recognised and imported", R.features.log_wizard);
    // the same file without its column names: named by hand
    await page.setInputFiles("#fl-log-file", file(IN.no_header));
    await waitFor(() => document.querySelector("#fl-log-map-0"), null, 120000, 300); await settle(400);
    const auto = await exists("#fl-log-read-0");
    for (const c of IN.mapping.columns) { await change(`#fl-log-q-0-${c.index}`, c.quantity); await settle(250); await change(`#fl-log-u-0-${c.index}`, c.unit); await settle(250); }
    await ev(() => document.querySelector("#fl-log-wizard").scrollIntoView({ block: "start" })); await settle(300);
    await shot("log_columns");
    await click("#fl-log-try-0");
    const m = await waitFor(() => { const e = document.querySelector("#fl-log-read-0"); return e && e.textContent; }, null, 120000, 300);
    await change("#fl-log-title", "Columns named by hand");
    await click("#fl-log-import"); await waitFor(() => document.querySelectorAll(".fl-entry[data-kind=log]").length === 2, null, 60000); await settle(1200);
    const b = await logs(), hand = b.find((l) => l.name === "Columns named by hand");
    feat("log_wizard_mapping", !auto && !!m && !!hand && Math.abs(hand.summary.max_height_m - IN.max_height_m) < 0.01, { auto, m, top: hand && hand.summary.max_height_m });
    cov("FLT-22", "the same file without column names is read after its columns are named by hand, with the same highest point", R.features.log_wizard_mapping);
    // the flight, both rows and the real log over each other, the flight as the reference
    const real = b.find((l) => l !== hand);
    for (const k of ["flight", `log:${real.id}`]) await ev((i) => { const c = document.getElementById(`fl-cmp-on-${i}`); if (c && !c.checked) c.click(); }, k), await settle(700);
    await ev(() => { const c = document.getElementById("fl-cmp-ref-flight"); if (c && !c.checked) c.click(); }); await settle(1500);
    const last = await ev(() => { const l = window.__flight.compare.state.last; return l && { ref: l.reference, curves: l.curves.map((c) => ({ name: c.name, vars: Object.keys(c.vars) })), diffs: l.differences.map((d) => (d.vars.altitude || {}).max_abs) }; });
    const rowsShown = await ev(() => document.querySelectorAll("#fl-cmp-table tbody tr").length);
    feat("compare_overlay", !!last && last.curves.length >= 4 && rowsShown === last.curves.length && await drawn("#fl-cmp-plot"), last);
    feat("compare_difference", !!last && last.diffs.length === last.curves.length - 1 && last.diffs.some((d) => d > 0) && await drawn("#fl-cmp-diff"), last && last.diffs);
    await click(`.fl-entry[data-log="${real.id}"] [data-act=align]`); await settle(2500);
    const off = ((await logs()).find((l) => l.id === real.id) || {}).offset_s;
    cov("FLT-13", "the flight, two rows of the table and a real log are drawn over each other with their differences below", R.features.compare_overlay && R.features.compare_difference);
    cov("UX-F7", "a real log is lined up in time with the reference by a button", Number.isFinite(off) && off !== 0, { off });
    await shot("compare");
    await click("#fl-cmp-var [data-value=vz]"); await settle(900);
    cov("UX-F7", "another quantity is chosen for both plots", await ev(() => window.__flight.compare.state.variable === "vz" && !!document.querySelector("#fl-cmp-out").textContent));
    await click("#fl-cmp-var [data-value=altitude]"); await settle(600);
  });

  // ---------------------------------------------------------------- DES-01, FLT-05: stages, pods and boosters in the Rocket Designer
  await section("designer", "DES-01", async () => {
    await openTab("designer", "Side view", 1200);
    const idle = async () => { await waitFor(() => { const S = window.__designer.S; return !S.busyEdits && !S.inflight && !S.pending; }, null, 30000, 100); await settle(500); };
    const all = () => ev(() => { const out = []; const w = (c, p) => { out.push({ ...c, children: undefined, parent: p }); for (const x of c.children || []) w(x, c.id); }; w(window.__designer.S.design.rocket, null); return out; });
    const design = () => ev(() => window.__designer.S.design), want = JSON.stringify(await design());
    const sel = async (id) => { await ev((i) => { const e = document.getElementById(`rd-ti-${i}`); (e.querySelector(".rd-row, .rd-ti-row, span") || e).click(); }, id); await settle(500); if (!await ev((i) => window.__designer.S.sel.includes(i), id)) throw new Error(`part ${id} not selected`); };
    const parts = await all(), stages = parts.filter((c) => c.type === "stage"), low = stages[stages.length - 1], tube = parts.find((c) => c.type === "body_tube" && c.parent === low.id);
    await sel(low.id);
    const note = await text("#rd-sep-note");
    await change("#rd-f-separation-event", "burnout"); await idle();
    const s1 = (await all()).find((c) => c.id === low.id).separation;
    const mount = parts.find((c) => c.type === "inner_tube" && c.motor_mount && c.parent !== tube.id);
    await sel(mount.id);
    const had = await ev(() => document.querySelector("#rd-f-motor_mount-ignition_event").value);
    await change("#rd-f-motor_mount-ignition_event", "burnout"); await idle();
    const m1 = (await all()).find((c) => c.id === mount.id).motor_mount;
    feat("stage_events_editable", !!note && s1.event === "burnout" && m1.ignition_event === "burnout", { separation: s1, before: had, ignition: m1 && m1.ignition_event });
    cov("FLT-05", "when a stage drops off and what lights a motor are chosen in the part's own settings", R.features.stage_events_editable);
    const addTo = async (parent, key) => { await sel(parent); const old = new Set((await all()).map((c) => c.id)); await waitFor((k) => { const b = document.getElementById(`rd-add-${k}`); return b && b.getAttribute("aria-disabled") !== "true"; }, key, 10000); await click(`#rd-add-${key}`); await idle(); return (await all()).find((c) => !old.has(c.id) && c.type === key); };
    const pod = await addTo(tube.id, "pod_set");
    if (pod) { await sel(pod.id); await change("#rd-f-instance_count", "3"); await idle(); }
    const cone = pod && await addTo(pod.id, "nose_cone");
    const p2 = pod && (await all()).find((c) => c.id === pod.id);
    if (pod) await sel(pod.id);
    feat("pods_added", !!p2 && p2.instance_count === 3 && !!cone && cone.parent === pod.id && !!await text("#rd-pod-note") && await exists("#rd-f-radius_offset-method"), { pod: p2 && p2.instance_count, cone: !!cone });
    const boost = await addTo(low.id, "booster"), body = boost && await addTo(boost.id, "body_tube");
    if (boost) await sel(boost.id);
    const views = await ev(() => window.__designer.view.V.paths.length), seen = await ev(() => window.__designer.view.inView());
    feat("boosters_added", !!boost && boost.instance_count >= 2 && !!body && await exists("#rd-f-separation-event") && views > 0, { boost: boost && boost.instance_count, body: !!body, views });
    await shot("designer_pods_boosters");
    cov("DES-01", "pods and boosters are added from the palette, take parts of their own and are drawn", R.features.pods_added && R.features.boosters_added);
    cov("DES-01", "the drawing still shows the whole rocket after pods and boosters were added", seen);
    // a long drag of a fin's corner: the fin ends where the pointer went, and the drawing stands still under it
    const V = () => ev(() => { const v = window.__designer.view, r = v.canvas.getBoundingClientRect(), H = v.V.handle; return { scale: v.V.scale, unit: v.V.unit.factor, at: H && [r.left + v.V.ox + H.wx * v.V.scale, r.top + v.V.oy - H.wy * v.V.scale], span: H && H.span, ca: H && H.ca }; });
    const fin = parts.find((c) => c.type === "trapezoid_fins" && c.parent === tube.id);
    await sel(fin.id);
    const v0 = await V(), up = 150;
    await page.mouse.move(v0.at[0], v0.at[1]); await page.mouse.down();
    for (let k = 1; k <= 30; k++) { await page.mouse.move(v0.at[0], v0.at[1] - k * up / 30); await sleep(16); }
    await idle(); const v1 = await V();
    await page.mouse.up(); await idle();
    const v2 = await V(), span = (await all()).find((c) => c.id === fin.id).span_m, hand = v0.span + up / v0.scale / v0.ca;
    cov("DES-01", "a long drag of a fin ends where the pointer went and the drawing does not move under it", v1.scale === v0.scale && v2.scale === v0.scale && Math.abs(span / hand - 1) < 0.03, { scale: [v0.scale, v1.scale, v2.scale], span, hand });
    // the user's own zoom stays when a part changes the rocket's length by more than a quarter
    await sel(tube.id); await click("#rd-zin"); await click("#rd-zin"); const z0 = (await V()).scale;
    await typeIn("#rd-f-length_m", 0.5 * v0.unit); await idle();
    const z1 = (await V()).scale, grown = (await all()).find((c) => c.id === tube.id).length_m;
    cov("DES-01", "a user who has zoomed in keeps the zoom when the rocket grows", z1 === z0 && Math.abs(grown - 0.5) < 1e-9, { z0, z1, grown });
    const back = await undoTo(design, want, 16); await idle();
    cov("DES-01", "undo takes every step back", back);
  });

  // ---------------------------------------------------------------- FLT-07: air brakes (last: it flies the rocket again)
  await section("brakes", "FLT-07", async () => {
    await openTab("flight", "Summary", 900);
    await ev(() => { const c = document.querySelector("#fl-adv-card"); const b = c && c.querySelector("[aria-expanded=false]"); if (b) b.click(); }); await settle(400);
    await click("#fl-ab-on"); await settle(1200);
    await change("#fl-ab-law", "expression"); await settle(1200);
    await page.focus("#fl-ab-expr"); await page.keyboard.type("(apogee - 100*m"); await settle(900);
    const bad = await text("#fl-ab-expr-msg");
    await page.keyboard.type(") / (20*m)"); await settle(900);
    const good = await text("#fl-ab-expr-msg");
    await change("#fl-ab-law", "deploy_at"); await settle(1200);
    await typeIn("#fl-ab-cd", 1.2); await typeIn("#fl-ab-alt", 60); await typeIn("#fl-ab-dep", 0.5);
    const given = ((await FL()).inputs || {}).air_brakes || {};
    await shot("air_brakes");
    const flown = await fly(), x = await X(), words = await text("#fl-ab-result");
    feat("airbrakes_card", given.enabled === true && given.cd_full === 1.2 && (given.law || {}).kind === "deploy_at" && given.law.altitude_agl_m === 60 && given.law.deployment === 0.5 && !/can be flown/.test(bad || "") && /can be flown/.test(good || "")
      && flown && x.air_brakes && x.air_brakes.max_deployment > 0 && /opened to/.test(words || ""), { given, bad, good, flown, opened: x.air_brakes && x.air_brakes.max_deployment, words });
    cov("FLT-07", "air brakes are fitted, a formula is checked while it is typed, and the flight opens them above the chosen height", R.features.airbrakes_card);
  });

  // ---------------------------------------------------------------- tab switches
  await section("switch", "UX-F6", async () => {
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
    cov("UX-F6", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  });

  // ---------------------------------------------------------------- contrast in four themes, keyboard walk
  await section("contrast", "UX-F6", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t23Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setTheme(th);
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
        await nav(pid); await settle(600);
        for (const t of tabs) {
          await tab(pid, t); await settle(QUICK ? 300 : 700);
          const c = await ev(() => window.__t23Sample());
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

  await section("keyboard", "UX-F6", async () => {
    for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
      await nav(pid); await settle(600);
      for (const t of tabs) {
        await tab(pid, t); await settle(600);
        // reached = the element, or one with the same stable key (tag, id, aria-label, text): a tab that redraws makes new elements
        await ev(() => { window.__t23seen = new Set(); window.__t23keys = new Set();
          window.__t23key = (e) => `${e.tagName}|${e.id || ""}|${e.getAttribute("aria-label") || ""}|${(e.textContent || "").trim().slice(0, 40)}`;
          (document.querySelector("[role=tablist] [role=tab][aria-selected=true]") || document.body).focus(); });
        const N = 500;
        for (let i = 0; i < N; i++) {
          await page.keyboard.press("Tab");
          if (i % 25 === 24) await sleep(10);
          await ev(() => { const a = document.activeElement; if (a) { window.__t23seen.add(a); window.__t23keys.add(window.__t23key(a)); } });
        }
        // Tab stops once in a group of radio buttons; its other choices are reached with the arrow keys (WAI-ARIA radio group). Each one Tab
        // did not reach is pressed to from its neighbour with a real key, must hold the focus after the page has redrawn, and is put back
        const arrows = {};
        const radios = await ev(() => [...document.querySelectorAll(".page:not([hidden]) input[type=radio]:not([disabled])")]
          .filter((e) => e.getBoundingClientRect().width > 0).map((e) => ({ id: e.id, name: e.name, checked: e.checked, seen: window.__t23keys.has(window.__t23key(e)) })));
        for (const r of radios.filter((x) => !x.seen)) {
          const group = radios.filter((x) => x.name === r.name), from = group.find((x) => x.checked && x.seen);
          if (!from) continue;
          await ev((id) => document.getElementById(id).focus(), from.id);
          const steps = (group.indexOf(r) - group.indexOf(from) + group.length) % group.length;
          for (let i = 0; i < steps; i++) { await page.keyboard.press("ArrowDown"); await settle(1500); }
          arrows[r.id] = await ev((id) => document.activeElement?.id === id && document.getElementById(id).checked, r.id);
          for (let i = 0; i < steps; i++) { await page.keyboard.press("ArrowUp"); await settle(1500); }
          arrows[r.id] = arrows[r.id] && await ev((id) => document.activeElement?.id === id && document.getElementById(id).checked, from.id);
          if (arrows[r.id]) await ev((id) => window.__t23keys.add(window.__t23key(document.getElementById(id))), r.id);
        }
        const counts = await ev(() => {
          const page = document.querySelector(".page:not([hidden])") || document.body;
          const sheet = page.querySelector(".sheet:not([hidden])");
          const region = [page.querySelector(".inputs-stack"), sheet].filter(Boolean);
          const sel = "a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";
          const vis = (e) => { const b = e.getBoundingClientRect(); const cs = getComputedStyle(e); return b.width > 0 && b.height > 0 && cs.visibility !== "hidden" && !e.closest("[hidden]"); };
          const all = region.flatMap((r) => [...r.querySelectorAll(sel)]).filter(vis).filter((e) => e.tabIndex >= 0 && !(e.tagName === "INPUT" && e.type === "file" && e.hidden));
          const missed = all.filter((e) => !window.__t23seen.has(e) && !window.__t23keys.has(window.__t23key(e)));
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
  for (const id of T23_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T23.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T23: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T23: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: String(e.message || e).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
