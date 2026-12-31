#!/usr/bin/env node
// e2e_T27.cjs - T27 page run: the Liquid Engine page (UX-L1 to UX-L7, LIQ-17), the Nozzle page's new contours, 3-D view and files (UX-N1, N3, N4; NOZ-01, 05, 06) and the
// two example engines (SH-09); first and later visits, three window sizes, contrast in four themes (T18's sampler), the keyboard walk, 0 console errors, 0 external requests.
// Playwright over CDP into the installed app's WebView2 window (source "webview2"), or a Chromium against the development sidecar (source "chrome-cloud", "chrome-github").
// Writes <out>/ui.json (what verify_T27 P1-P6 and J1 read) and screenshots in <out>/ui. Every engine is one of the app's own starting engines, made on the way.
//
// Usage
//   node e2e_T27.cjs --cdp 9333 --out results/T27 --source webview2
//   node e2e_T27.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud --hash CODEHASH [--only section,section]
// Sections: switch inputs define tabs cycle nozzle examples windows contrast keyboard. Exit 0 when the run finished (verify_T27 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T27");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const ROOT = path.resolve(__dirname, "..", "..");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// verify_T27 NEW_TABS and WINDOWS: [key, page, tab]
const NEW_TABS = [...["Define", "Injector", "Feed", "Thermal", "Cycle", "Stability"].map((t) => [`liquid/${t}`, "liquid", t]), ...["Contour", "3-D", "Export"].map((t) => [`nozzle/${t}`, "nozzle", t])];
const WINDOWS = ["1280x720", "1536x864", "1920x1080"];
const T27_IDS = ["UX-L1", "UX-L2", "UX-L3", "UX-L4", "UX-L5", "UX-L6", "UX-L7", "UX-N1", "UX-N3", "UX-N4", "NOZ-01", "NOZ-05", "NOZ-06", "LIQ-17", "SH-09"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T27 P3 says "as T18")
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
  const shot = async (name) => { const f = `T27_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); };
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
  const preset = async (name) => (await api("GET", `/v1/liquid/defaults?preset=${name}`)).body.inputs;
  /** A project with one of the app's own engines, solved (or not), and its nozzle where asked. */
  const engine = async (name, { inputs = null, run = true, nozzle = false } = {}) => {
    await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await api("POST", "/v1/project/settings", { mode: "full" });
    const r = await api("POST", "/v1/project/inputs", { module: "liquid", inputs: inputs || await preset(name) }); if (r.status !== 200) throw new Error(`inputs: ${JSON.stringify(r.body).slice(0, 200)}`);
    if (nozzle) await api("POST", "/v1/project/inputs", { module: "nozzle", inputs: (await api("GET", "/v1/nozzle/defaults")).body.with_engine });
    if (run) await solve(nozzle ? "nozzle" : "liquid"); await refresh(); await settle(300); };
  const project = async (m) => (await api("GET", `/v1/project/module/${m}`)).body.inputs;
  const view = async () => (await api("GET", "/v1/liquid/view")).body;
  const results = async () => (await api("GET", "/v1/liquid/page")).body;
  /** The big button at the top right, as a user presses it, until the module has an answer. */
  const press = async (m) => { const rev = (await status()).revision; await ev(() => { const b = [...document.querySelectorAll(".top-right button")].find((x) => /^Solve/.test(x.textContent.trim())); if (!b || b.disabled) throw new Error("the Solve button cannot be pressed"); b.click(); });
    const st = await waitFor(([m, rev]) => { const s = window.__rs.project.project.status, x = s && s.modules[m]; return s.revision >= rev && x && ["solved", "failed"].includes(x.status) && !document.querySelector(".top-right [aria-busy=true]") ? x.status : null; }, [m, rev], 180000); await settle(900); return st; };
  const rows = (sel) => ev((s) => [...document.querySelectorAll(`${s} tbody tr`)].map((r) => ({ id: r.dataset.row || r.dataset.step || "", text: r.innerText.replace(/\s+/g, " ").trim(), si: [...r.querySelectorAll("[data-si]")].map((e) => (e.dataset.si === "" ? null : Number(e.dataset.si))) })), sel);
  const factsOf = (sel) => ev((s) => Object.fromEntries([...document.querySelectorAll(`${s} dl.lq-facts dd`)].map((e) => [e.dataset.row || e.previousElementSibling.textContent, e.innerText.replace(/\s+/g, " ").trim()])), sel);
  const near = (a, b, tol = 1e-9) => Math.abs(a - b) <= tol * Math.max(Math.abs(a), Math.abs(b), 1e-300);
  const shownTab = (t) => ev((t) => { const e = document.querySelector(`.page:not([hidden]) .sheet[data-tab="${t}"]`); return e && !e.hidden ? e.innerText : ""; }, t);
  const into = async (sel) => { await ev((s) => { const e = document.querySelector(s); if (e) e.scrollIntoView({ block: "center" }); }, sel); await settle(250); };
  const canvases = (id) => ev((id) => { const e = document.getElementById(id); return e ? [...e.querySelectorAll("canvas")].filter((c) => c.width > 100 && c.height > 40).length : 0; }, id);
  const cdp = await page.context().newCDPSession(page);
  const windowSize = async (w, h) => { if (!args.cdp) await page.setViewportSize({ width: w || W, height: h || H }); else if (w) await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 0, mobile: false }); else await cdp.send("Emulation.clearDeviceMetricsOverride"); await settle(500); };

  await ready();
  await setPrefs({ theme: "dark", accent: "blue", unit_system: "SI" });

  // ---------------------------------------------------------------- first and later visits (before anything else has shown the pages)
  await section("switch", "UX-L1", async () => {
    await engine("gas_generator", { nozzle: true });
    await sleep(1500);                                                        // the pages load ahead when the window is idle
    for (const pid of ["liquid", "nozzle"]) {
      const tabs = NEW_TABS.filter((x) => x[1] === pid), [k0, , t0] = tabs[0];
      R.page_switch[k0] = { first_ms: await nav(pid), later_ms: [] };                                                                    // the first tab is what the page opens on
      await settle(700);
      for (let k = 0; k < 6; k++) { await nav("home"); await settle(150); R.page_switch[k0].later_ms.push(await nav(pid)); await settle(150); }
      for (const [key, , t] of tabs.slice(1)) {
        R.page_switch[key] = { first_ms: await tab(pid, t), later_ms: [] }; await settle(500);
        for (let k = 0; k < 6; k++) { await tab(pid, t0); await settle(150); R.page_switch[key].later_ms.push(await tab(pid, t)); await settle(150); }
      }
    }
  });

  // ---------------------------------------------------------------- UX-L1: from an empty page to an engine
  await section("inputs", "UX-L1", async () => {
    await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh();
    const empties = [], bare = () => ev(() => [...document.querySelectorAll('.page[data-page-id="liquid"] .empty')].filter((e) => e.offsetParent).map((e) => ((e.querySelector(".btn.primary") || {}).textContent || "").trim()));
    for (const t of ["Define", "Injector", "Feed", "Thermal", "Cycle", "Stability"]) { await openTab("liquid", t, 500); empties.push([t, await bare()]); if (t === "Define") await shot("before_solve"); }
    cov("UX-L1 UX-L3 UX-L4 UX-L5 UX-L6 UX-L7", "before the first solve every tab has an empty state with a button (UX-P4)", empties.every(([, b]) => b.length === 1 && b[0] === "Solve"), empties);
    await click('.page[data-page-id="liquid"] .empty .btn.primary', "Solve"); await waitFor(() => { const s = window.__rs.project.project.status, m = s && s.modules.liquid; return m && m.status === "solved"; }, null, 60000); await settle(900);
    cov("UX-L7", "that button solves the engine and the tab fills", (await bare()).length === 0 && /Hz/.test(await text('.page[data-page-id="liquid"] .results')));
    await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await refresh();
    await openTab("liquid", "Define", 900);
    both("UX-L1", "define_cards", "a card for the operating point, the target, chamber, injector, feed system and nozzle", (await ev(() => ["point", "target", "chamber", "injector", "feed", "nozzle"].filter((k) => { const e = document.getElementById(`card-liquid-${k}`); return e && e.offsetParent && e.querySelector("input, select, button, a"); }))).length === 6);
    await click("#liquid-start-pressure_fed"); await settle(700);
    const want = await preset("pressure_fed"), got = await project("liquid");
    both("UX-L1", "start_from_a_preset", "one press fills the page with an engine that solves", near(got.target.value, want.target.value) && near(got.operating.pc_Pa, want.operating.pc_Pa) && got.propellant.fuel === want.propellant.fuel, { got: got.target, want: want.target });
    const st = await press("liquid");
    both("UX-L1 UX-L2", "solve_button", "the Solve button solves the engine", st === "solved" && /Converged/.test(await text("#liquid-converged")), { st });
    // the five targets: each takes over the value this engine has, so the engine stays the same
    const kinds = await ev(() => [...document.querySelectorAll('#card-liquid-target [role=radiogroup] button')].map((b) => [b.dataset.value, b.textContent.trim()])), engineWas = (await view()).values.performance.thrust_vac_N, five = {};
    const answers = await ev(() => [...document.querySelectorAll("#liquid-target-answers dd")].map((e) => [e.dataset.row, e.innerText]));
    both("UX-L1", "target_answers_shown", "the other four quantities are shown beside the target", answers.length === 5 && answers.every(([, t]) => /\d/.test(t)) && answers.filter(([, t]) => /asked/.test(t)).length === 1, answers);
    for (const [k, label] of kinds) {
      await click(`#card-liquid-target [role=radiogroup] button[data-value="${k}"]`); await settle(500);
      const t = (await project("liquid")).target; await press("liquid");
      five[k] = { label, kind: t.kind, value: t.value, thrust: (await view()).values.performance.thrust_vac_N };
    }
    both("UX-L1", "target_five_kinds", "thrust, mass flow, throat, injector and tank pressure each size the same engine", kinds.length === 5 && Object.entries(five).every(([k, v]) => v.kind === k && v.value > 0 && near(v.thrust, engineWas, 1e-3)), { engineWas, five });
    await click(`#card-liquid-target [role=radiogroup] button[data-value="vacuum_thrust"]`); await press("liquid");
    // injector elements, the table behind the pressure budget
    const pics = await ev(() => [...document.querySelectorAll("#card-liquid-injector .lq-picker button")].map((b) => ({ id: b.dataset.value, drawn: b.querySelectorAll("svg.lq-element *").length, name: b.textContent.trim() })));
    await click('#card-liquid-injector .lq-picker button[data-value="pintle"]'); await settle(500);
    both("UX-L1", "element_diagrams", "every injector element has a small diagram and can be picked", pics.length >= 6 && pics.every((p) => p.drawn >= 3 && p.name) && (await project("liquid")).injector.element === "pintle", pics);
    await click('#card-liquid-injector .lq-picker button[data-value="doublet"]'); await settle(500);
    await change("#in-liquid-feed-oxidizer-line-diameter-m", "14 mm"); await settle(600);
    const f = (await project("liquid")).feed;
    both("UX-L1", "budget_table_inputs", "the feed table holds lines, losses and valves of both streams; an entry reaches the project", (await count("#liquid-feed-inputs input, #liquid-feed-inputs select")) >= 10 && near(f.oxidizer.line_diameter_m, 0.014), f);
    // stale at once, undo
    const stale = { note: await exists("#liquid-stale"), dimmed: await ev(() => document.querySelector('.page[data-page-id="liquid"] .results').classList.contains("stale")), banner: /changed since/.test(await text("#liquid-notes")) };
    both("UX-L2", "stale_flag", "after a change the result is marked stale and dimmed until it is solved again", stale.note && stale.dimmed && stale.banner, stale);
    await shot("stale");
    await ev(() => document.activeElement && document.activeElement.blur()); await page.keyboard.press("Control+z"); await settle(900);
    const back = (await project("liquid")).feed;
    both("UX-L1", "undo", "Ctrl+Z takes an input back, on the page too", !(back.oxidizer && near(back.oxidizer.line_diameter_m, 0.014)) && !/^14/.test(await ev(() => document.querySelector("#in-liquid-feed-oxidizer-line-diameter-m").value)), back.oxidizer);
    // the point of the Propellants page
    await api("POST", "/v1/project/inputs", { module: "thermo", inputs: { propellants: { fuel: [{ name: "RP-1" }], oxidizer: [{ name: "LOX" }] }, of: 2.3, pc_Pa: 3.1e6, pe_Pa: 7.0e4 } }); await refresh(); await settle(700);
    await click("#liquid-take-point"); await settle(900);
    const p = await project("liquid");
    both("UX-L1", "point_from_propellants", "the operating point can come from the Propellants page", p.propellant.oxidizer === "LOX" && p.propellant.fuel === "RP-1" && near(p.operating.of, 2.3) && near(p.operating.pc_Pa, 3.1e6) && near(p.operating.pe_Pa, 7.0e4), p.operating);
    // what cannot be is said with a way out, and the page keeps working
    const low = await preset("pressure_fed"); low.target = { kind: "tank_pressure", value: 1e5 };
    await engine("", { inputs: low, run: false }); await openTab("liquid", "Define", 700);
    const failed = await press("liquid"), said = await text("#liquid-notes");
    both("UX-L1 UX-L2", "refusal_said", "an engine that cannot be is refused with the reason and a fix", failed === "failed" && /cannot feed/.test(said) && /Fix:/.test(said), { failed, said });
    await shot("refused");
    const odd = await preset("pressure_fed"); odd.tanks = { ...(odd.tanks || {}), oxidizer_Pa: 5e6, fuel_Pa: 2.1e6 };
    await engine("", { inputs: odd }); await openTab("liquid", "Define", 900);
    const nc = { state: await ev(() => document.querySelector("#liquid-converged").dataset.state), title: await text("#liquid-converged"), why: await text("#liquid-summary") };
    both("UX-L2", "not_converged_said", "two tanks that do not fit each other: not converged, with the reason", nc.state === "not_converged" && /Not converged/.test(nc.title) && /holds the chamber|mixture ratio/.test(nc.why), nc);
    await shot("not_converged");
    // the start page's card
    await nav("home"); await settle(700); await click("#home-new"); await settle(400); await shot("wizard"); await click("#nw-liquid"); await settle(500);
    const ask = await ev(() => { const b = [...document.querySelectorAll(".modal-actions button")].find((x) => /^Discard and start/.test(x.textContent)); if (b) b.click(); return !!b; }); await settle(1200);
    both("UX-L1 SH-09", "wizard_liquid", "'Design a liquid engine' on Home opens this page in a new project", (await ev(() => location.hash)) === "#/liquid" && (await status()).name === "New liquid engine", { ask, name: (await status()).name });
  });

  // ---------------------------------------------------------------- UX-L2: numbers, drawing to scale, units
  await section("define", "UX-L2", async () => {
    await engine("gas_generator"); await openTab("liquid", "Define", 1300);
    const v = (await view()).values, page1 = (await results()).results;
    const cards = await ev(() => [...document.querySelectorAll("#liquid-kpis .kpi")].filter((e) => !e.hidden).map((e) => ({ id: e.id, si: Number((e.querySelector("[data-si]") || { dataset: {} }).dataset.si), text: e.innerText.replace(/\s+/g, " ") })));
    both("UX-L2", "kpi_row", "thrust, specific impulse, c*, thrust coefficient and flows as headline numbers", cards.length === page1.kpis.length && cards.length >= 8 && cards.every((c) => /\d/.test(c.text)), cards);
    const eng = { thrust_vac: v.performance.thrust_vac_N, isp_vac: v.performance.isp_vac_s, cstar: v.performance.cstar_m_s, mdot_ox: v.performance.mdot_oxidizer_kg_s };
    both("UX-L2", "kpis_equal_engine", "they are the engine's own numbers", page1.kpis.every((k) => { const c = cards.find((x) => x.id === `liquid-kpi-${k.id}`); return c && near(c.si, k.value); }) && near(page1.kpis.find((k) => k.id === "cstar").value, eng.cstar), { eng, cards: cards.map((c) => [c.id, c.si]) });
    const dims = await ev(() => { const s = document.querySelector("svg.lq-engine"); return { px_per_m: Number(s.dataset.pxPerM), width: s.getBoundingClientRect().width, place: [...s.querySelectorAll(".lq-place")].map((e) => e.textContent),
      rows: [...s.querySelectorAll("[data-dim]")].map((g) => { const b = g.querySelector(".lq-dim-line").getBoundingClientRect(), k = s.width.baseVal.value / s.getBoundingClientRect().width; return { what: g.dataset.dim, size_m: Number(g.dataset.si), drawn_px: Math.max(b.width, b.height) * k, name: g.getAttribute("aria-label") }; }) }; });
    R.scale = { px_per_m: dims.px_per_m, rows: dims.rows.map(({ what, size_m, drawn_px }) => ({ what, size_m, drawn_px })) };
    both("UX-L2", "drawing_labels", "the engine cut along its axis with its parts and its dimensions named", dims.rows.length >= 6 && dims.rows.every((d) => /\d/.test(d.name)) && dims.place.length >= 2, dims);
    const spot = await ev(() => { const l = document.querySelector('[data-dim="throat_diameter"] .lq-hit'); l.scrollIntoView({ block: "center" }); const b = l.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; });
    await page.mouse.move(spot[0], spot[1]); await settle(250); const read = await text("#liquid-readout"); await page.mouse.move(5, 5); await settle(250);
    both("UX-L2", "drawing_hover", "pointing at a dimension reads it out", /throat/i.test(read) && /\d/.test(read) && /Point at/.test(await text("#liquid-readout")), read);
    const sum = await text("#liquid-summary"), one = await factsOf("#liquid-summary");
    both("UX-L2", "solve_summary", "converged or not, steps, residual and warnings", /Converged/.test(sum) && /Steps/.test(sum) && /Residual/.test(sum) && /2 warnings/.test(sum), one);
    await ev(() => document.querySelector(".page:not([hidden]) .results-body").scrollTo(0, 0)); await settle(200); await shot("define");
    const si = await text("#liquid-kpi-thrust_vac"), grid = await text("#liquid-feed-inputs");
    await setPrefs({ unit_system: "Imperial" }); await settle(900);
    const im = { kpi: await text("#liquid-kpi-thrust_vac"), grid: await text("#liquid-feed-inputs"), dim: await text("#liquid-dimensions"), same: (await project("liquid")).target.value };
    await shot("define_imperial"); await setPrefs({ unit_system: "SI" }); await settle(500);
    both("UX-L2 UX-L1", "units", "numbers, inputs and the drawing follow the chosen units, the project does not change", /\d N\b|kN/.test(si) && /mm/.test(grid) && /lbf/.test(im.kpi) && /\(in\)/.test(im.grid) && /in/.test(im.dim) && !/mm/.test(im.dim) && near(im.same, (await preset("gas_generator")).target.value), { si, im });
    await click("#liquid-nozzle-link"); await settle(700);
    both("UX-L1", "nozzle_link", "the nozzle card leads to the Nozzle page", (await ev(() => location.hash)) === "#/nozzle");
  });

  // ---------------------------------------------------------------- UX-L3 injector, UX-L4 feed, UX-L5 thermal
  await section("tabs", "UX-L3", async () => {
    const warm = await preset("pressure_fed"); warm.tanks = { ...(warm.tanks || {}), burn_time_s: 20 }; warm.injector = { ...warm.injector, oxidizer: { ...((warm.injector || {}).oxidizer || {}), dp_over_pc: 0.05 } };
    await engine("", { inputs: warm }); await openTab("liquid", "Injector", 1000);
    const v = (await view()).values, pg = (await results()).results, table = await rows("#liquid-injector-table");
    both("UX-L3", "injector_table", "openings, sizes, speeds and drops of both streams", table.length >= 6 && table.filter((r) => r.si.length === 2 && r.si.every((x) => x > 0)).length >= 5, table.map((r) => r.text));
    const holes = await count("svg.lq-face .lq-hole"), orifices = v.injector.streams.reduce((a, s) => a + s.orifices, 0);
    both("UX-L3", "injector_face", "the face seen from the chamber with every hole", holes === pg.injector.face.holes.length && holes === orifices, { holes, orifices });
    const checks = await ev(() => [...document.querySelectorAll("#liquid-injector-checks li")].map((e) => ({ id: e.dataset.check, ok: e.dataset.ok, text: e.innerText.replace(/\s+/g, " ") })));
    both("UX-L3", "injector_checks", "each check with its value and what is wanted", checks.length >= 3 && checks.every((c) => /wanted/.test(c.text) && /\d/.test(c.text)), checks);
    const bad = checks.filter((c) => c.ok === "false");
    both("UX-L3", "injector_warns", "a drop of 5 % of the chamber pressure is flagged, with the reason", bad.length >= 1 && bad.some((c) => /5(\.\d+)? ?%/.test(c.text) && c.text.length > 60) && /to look at/.test(await text("#liquid-checks-card")), bad);
    await shot("injector");

    await openTab("liquid", "Feed", 1000);
    const bars = await ev(() => [...document.querySelectorAll("svg.lq-waterfall .lq-stream")].map((g) => ({ stream: g.dataset.stream, bars: [...g.querySelectorAll("rect")].map((r) => ({ id: r.dataset.step, from: Number(r.dataset.from), to: Number(r.dataset.to), h: r.height.baseVal.value, level: r.classList.contains("lq-level") })), text: g.textContent })));
    both("UX-L4", "feed_waterfall", "the pressure budget of each stream as a waterfall from tank to chamber", bars.length === 2 && bars.every((s) => s.bars.length >= 4 && s.bars[0].level && s.bars[s.bars.length - 1].level && s.bars.every((b) => b.h > 0)), bars.map((s) => s.bars.map((b) => b.id)));
    const budget = await rows("#liquid-budget-table"), column = (k) => budget.map((r) => r.si[k]).filter((x) => x !== null && x !== undefined), left = [0, 1].map((k) => { const c = column(k); return c[0] - c.slice(1, -1).reduce((a, b) => a + b, 0) - c[c.length - 1]; });
    const linked = bars.every((s) => s.bars.slice(1, -1).every((b, i) => near(b.from, s.bars[i].to)));
    both("UX-L4", "feed_adds_up", "tank pressure less every drop is the chamber pressure, in the table and in the bars", left.every((x) => Math.abs(x) < 1e-6 * v.performance.pc_Pa) && linked, { left, budget: budget.map((r) => r.text) });
    const gas = await factsOf("#liquid-pressurant"), tanks = [await factsOf("#liquid-tank-0"), await factsOf("#liquid-tank-1")];
    both("UX-L4", "feed_pressurant", "pressurant: gas, mass, bottle", /helium/i.test(await text("#liquid-pressurant")) && Object.values(gas).filter((x) => /\d/.test(x)).length >= 3, gas);
    both("UX-L4", "feed_tanks", "both tanks with volume, wall and mass", tanks.every((t) => Object.values(t).filter((x) => /\d/.test(x)).length >= 4), tanks);
    await shot("feed");

    await openTab("liquid", "Thermal", 1100);
    const words = await shownTab("Thermal");
    both("UX-L5", "thermal_uncooled", "a chamber without cooling: the curve is for a wall held at a temperature, which is said", /no cooling/i.test(words) && /held at/i.test(words) && (await canvases("liquid-plot-flux")) > 0 && !(await exists("#liquid-plot-jacket")), words.slice(0, 300));

    await engine("expander"); await openTab("liquid", "Thermal", 1500);
    const t2 = await shownTab("Thermal"), flux = await ev(() => { const x = window.__rs.shell.pages.get("liquid").test.state.page.results.thermal.flux; return { n: x.x_m.length, peak_x: x.x_m[x.q_W_m2.indexOf(Math.max(...x.q_W_m2))], span: x.x_m[x.x_m.length - 1] - x.x_m[0] }; });
    both("UX-L5", "thermal_curve", "heat flux along the wall, greatest near the throat", (await canvases("liquid-plot-flux")) > 0 && flux.n > 50 && Math.abs(flux.peak_x) < 0.1 * flux.span, flux);
    both("UX-L5", "thermal_screening_label", "the curve says that it is a screening estimate", /screening estimate/i.test(await text("#liquid-flux-figure")) && /screening estimate/i.test(await text("#liquid-jacket-figure")));
    both("UX-L5", "thermal_wall_and_coolant", "hot wall, coolant temperature and pressure along the jacket", (await canvases("liquid-plot-jacket")) > 0 && (await canvases("liquid-plot-coolant")) > 0 && /Hottest wall/.test(t2) && /Coolant warms/.test(t2), t2.slice(0, 400));
    await into("#liquid-jacket-figure"); await shot("thermal");
    await engine("gas_generator"); R.jacket_warning = {};
    for (const t of ["Feed", "Thermal", "Cycle"]) { await openTab("liquid", t, 900); R.jacket_warning[t] = await ev((t) => { const e = document.querySelector(`.page:not([hidden]) .sheet[data-tab="${t}"] .lq-jacket`); return e && e.offsetParent ? e.innerText.replace(/\s+/g, " ") : ""; }, t); }
    cov("UX-L4 UX-L5 UX-L6", "the jacket's pressure drop is marked as not validated", Object.values(R.jacket_warning).every((x) => /not validated/.test(x)), R.jacket_warning);
  });

  // ---------------------------------------------------------------- UX-L6, LIQ-17: the pump cycle; UX-L7 stability and mass
  await section("cycle", "UX-L6", async () => {
    await engine("gas_generator"); await openTab("liquid", "Cycle", 1200);
    const names = await ev(() => [...document.querySelectorAll("#card-liquid-cycle [role=radiogroup]")][0].querySelectorAll("button").length);
    both("UX-L6 LIQ-17", "cycle_picker", "the five cycles to choose from", names === 5, names);
    const bal = await ev(() => [...document.querySelectorAll("#liquid-balance-table tbody tr")].map((r) => ({ id: r.dataset.row, role: r.dataset.role, si: Number(r.querySelector("[data-si]").dataset.si), text: r.innerText.replace(/\s+/g, " ") })));
    const parts = bal.filter((r) => r.role !== "sum" && r.role !== "total" && r.role !== "left"), sum = parts.reduce((a, r) => a + r.si, 0), most = Math.max(...parts.map((r) => Math.abs(r.si)));
    both("UX-L6 LIQ-17", "cycle_balance_table", "what the turbine gives and the pumps take adds up to nothing", parts.length >= 3 && parts.some((r) => r.si > 0) && parts.some((r) => r.si < 0) && Math.abs(sum) < 1e-6 * most, bal);
    const nodes = await ev(() => [...document.querySelectorAll("svg.lq-cycle [data-node]")].map((g) => [g.dataset.node, g.textContent])), pipes = await count("svg.lq-cycle .lq-pipe");
    both("UX-L6 LIQ-17", "cycle_diagram", "the flow diagram: tanks, pumps, turbine, generator, chamber and the lines between them", nodes.length >= 7 && pipes >= 6 && ["pump", "turbine", "chamber", "tank"].every((w) => nodes.some(([id, t]) => new RegExp(w, "i").test(`${id} ${t}`))), nodes);
    both("UX-L6 LIQ-17", "cycle_label", "marked as a screening estimate", /screening/i.test(await text("#liquid-cycle-label")), await text("#liquid-cycle-label"));
    await shot("cycle");
    await click("#liquid-compare-run"); await waitFor(() => !!document.querySelector("#liquid-compare-table"), null, 90000); await settle(400);
    const five = await rows("#liquid-compare-table"), no = await ev(() => [...document.querySelectorAll(".lq-refused li")].map((e) => e.innerText));
    both("UX-L6 LIQ-17", "cycle_compare", "the five cycles side by side, the ones that cannot be with the reason", five.length === 5 && five.some((r) => /balances/.test(r.text)) && no.length >= 1 && no.every((x) => x.length > 40), { five: five.map((r) => r.text), no });
    await into("#liquid-compare-table"); await shot("cycle_compared");
    const high = await preset("expander"); high.operating.pc_Pa = 1.5e7; await engine("", { inputs: high, run: false }); await openTab("liquid", "Cycle", 600);
    const st = await press("liquid"), why = await shownTab("Cycle") + await text("#liquid-notes");
    both("UX-L6 LIQ-17", "cycle_refused", "a cycle that cannot reach the chamber pressure is refused with the greatest it could", st === "failed" && await ev(() => /below about [\d.]+ (bar|MPa)/.test(document.querySelector(".page:not([hidden])").innerText)), { st, why: why.slice(0, 300) });
    await engine("pressure_fed"); await openTab("liquid", "Cycle", 700);
    const none = await shownTab("Cycle"), had = await exists("#liquid-use-pumps"); await click("#liquid-use-pumps"); await settle(700);
    both("UX-L6", "cycle_pressure_fed_said", "an engine fed by its tanks has no cycle; one press gives it pumps", /No pump cycle/.test(none) && had && (await project("liquid")).feed.kind === "pump_fed", { had, none: none.slice(0, 200) });

    const s0 = await preset("storable"); s0.tanks = { ...(s0.tanks || {}), burn_time_s: 60 }; await engine("", { inputs: s0 }); await openTab("liquid", "Stability", 1000);
    const modes = await rows("#liquid-modes-table"), val = (await view()).values.stability;
    both("UX-L7", "stability_modes", "the chamber's acoustic modes with their frequencies", modes.length >= 3 && modes.every((r) => /Hz/.test(r.text)), { modes: modes.map((r) => r.text) });
    const before = await ev(() => document.querySelector("#liquid-chug-verdict").dataset.stable), tried = [];
    for (const ms of ["0.1 ms", "20 ms"]) { await change("#liquid-try-dead-time", ms); await settle(600); tried.push([ms, await ev(() => document.querySelector("#liquid-chug-verdict").dataset.stable), await text("#liquid-chug-verdict")]); }
    const untouched = ((await project("liquid")).stability || {}).dead_time_s ?? null; await shot("stability"); await click("#liquid-keep-dead-time"); await settle(700);
    both("UX-L7", "stability_dead_time", "a combustion dead time can be tried; the verdict changes and the project only when it is kept", tried[0][1] === "true" && tried[1][1] === "false" && untouched === null && near((await project("liquid")).stability.dead_time_s, 0.020), { before, tried, untouched, val: Object.keys(val) });
    const mass = await rows("#liquid-mass-table"), last = mass[mass.length - 1], total = mass.slice(0, -1).reduce((a, r) => a + (r.si[0] || 0), 0);
    both("UX-L7", "mass_estimate", "dry mass by part, which adds up, marked as an estimate", mass.length >= 5 && last.id === "total" && near(last.si[0], total, 1e-9) && /estimate|screening/i.test(await text("#liquid-mass")), mass.map((r) => r.text));
  });

  // ---------------------------------------------------------------- UX-N1, N3, N4: the Nozzle page
  await section("nozzle", "UX-N1", async () => {
    await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await refresh(); await openTab("nozzle", "Contour", 700);           // seen without an engine first: the page may not stay on "its own"
    await engine("pressure_fed"); await openTab("nozzle", "Contour", 900);
    const src = await ev(() => { const b = [...document.querySelectorAll("#card-noz-source [role=radiogroup] button")].find((x) => /liquid engine/i.test(x.textContent)); return b ? b.getAttribute("aria-checked") : null; });
    const st = await press("nozzle"), n = (await api("GET", "/v1/nozzle/view")).body, e = (await view()).values;
    both("UX-N1 NOZ-01", "nozzle_liquid_source", "the nozzle takes gas, throat and exit from the liquid engine", src === "true" && st === "solved" && near(n.geometry.throat_diameter_m, e.chamber.throat_diameter_m) && near(n.operating.thrust_vac_N, e.performance.thrust_vac_N), { src, st });
    const ro = { facts: await text("#noz-engine-geometry"), inputs: await count("#card-noz-geometry input"), link: await ev(() => { const a = document.querySelector("#noz-open-engine"); return a && a.getAttribute("href"); }) };
    both("UX-N1", "nozzle_liquid_read_only", "its geometry is shown, not edited; a link leads to the engine", /\d/.test(ro.facts) && ro.inputs === 0 && ro.link === "#/liquid", ro);
    for (const [k, label, name] of [["tic", "Truncated ideal", "nozzle_tic"], ["moc", "Minimum length", "nozzle_moc"]]) {
      await click("#card-noz-contour [role=radiogroup] button", label); await settle(700);
      const s = await press("nozzle"), g = (await api("GET", "/v1/nozzle/view")).body.geometry;
      both("UX-N1 NOZ-01", name, `${label.toLowerCase()} contour from the method of characteristics`, s === "solved" && g.type === k && g.design_mach > 1 && near(g.exit_diameter_m, e.chamber.exit_diameter_m), { s, type: g.type });
      const facts = await text("#noz-moc-facts"), note = await text("#noz-engine-note");
      both("UX-N1 NOZ-01", "nozzle_moc_facts", "design Mach number, wall angles and how far the wall can be trusted", /Mach/.test(facts) && /°/.test(facts) && /friction|boundary layer|inviscid/i.test(await text("#noz-moc-figure")) && /engine/.test(note), { facts, note });
      await into("#noz-moc-figure"); await shot(`nozzle_${k}`);
    }
    await tab("nozzle", "3-D"); await waitFor(() => { const e = document.querySelector("#noz-3d-facts"); return e && /\d/.test(e.innerText); }, null, 15000); await settle(900);
    const px = () => ev(() => { const c = document.querySelector("#nz3-canvas"), o = document.createElement("canvas"); o.width = 160; o.height = 90; const g = o.getContext("2d"); window.__rs.shell.pages.get("nozzle").test.solid.view().draw?.(); g.drawImage(c, 0, 0, 160, 90); const d = g.getImageData(0, 0, 160, 90).data, s = new Set(); let h = 0; for (let i = 0; i < d.length; i += 4) { s.add(`${d[i] >> 3},${d[i + 1] >> 3},${d[i + 2] >> 3}`); h = (h * 31 + d[i] + d[i + 1] * 3 + d[i + 2] * 7) >>> 0; } return { colours: s.size, h }; });
    const shape = await text("#noz-3d-facts"), view1 = await page.locator("#nz3-canvas").screenshot();
    both("UX-N4 NOZ-05", "nozzle_3d", "the nozzle turned about its axis, with its sizes", /Throat diameter/.test(shape) && /Volume/.test(shape) && view1.length > 6000, { shape, png: view1.length, px: await px().catch((x) => String(x.message).slice(0, 100)) });
    await shot("nozzle_3d");
    await click("#nz3-cut button", "Lengthwise"); await settle(700);
    const view2 = await page.locator("#nz3-canvas").screenshot();
    both("UX-N4 NOZ-05", "nozzle_3d_section", "a section cut opens it", Buffer.compare(view1, view2) !== 0 && await ev(() => document.querySelector('#nz3-cut [aria-checked=true], #nz3-cut [aria-pressed=true]').textContent.trim().startsWith("Lengthwise")));
    await click("#noz-solid-kind button", "Wall"); await settle(300);
    const needs = { why: await text("#noz-solid-why"), off: await ev(() => document.querySelector("#noz-export-step").disabled) };
    await change("#in-noz-wall", "4 mm"); await settle(300); await change("#noz-solid-chamber", true); await settle(1000); await shot("nozzle_3d_wall");
    const save = async (sel) => { const wait = page.waitForResponse((r) => /\/v1\/nozzle\/export$/.test(r.url()), { timeout: 20000 }); await click(sel); const r = await wait, b = await r.json(); await settle(500); const f = b.path && fs.existsSync(b.path) ? fs.readFileSync(b.path) : null; return { status: r.status(), name: b.path && path.basename(b.path), bytes: f && f.length, head: f && f.subarray(0, 80).toString("latin1"), told: (await toasts()).join(" ") }; };
    const wall = await save("#noz-export-step");
    both("UX-N3 UX-N4 NOZ-06", "nozzle_export_wall", "a wall needs its thickness first; then it is saved with the chamber", needs.off && /wall thickness/.test(needs.why) && wall.status === 200 && /_wall.*\.step$/.test(wall.name) && /^ISO-10303-21;/.test(wall.head), { needs, wall });
    await clearToasts(); await tab("nozzle", "Export"); await settle(700);
    await click("#noz-solid-kind button", "Inside"); await settle(300); if (await ev(() => document.querySelector("#noz-solid-chamber").checked)) await change("#noz-solid-chamber", false);
    const step = await save("#noz-export-step"), stl = await save("#noz-export-stl");
    both("UX-N3 UX-N4 NOZ-06", "nozzle_export_step", "STEP for CAD, saved from the page", step.status === 200 && /_gas\.step$/.test(step.name) && /^ISO-10303-21;/.test(step.head) && step.told.includes(step.name), step);
    both("UX-N3 UX-N4 NOZ-06", "nozzle_export_stl", "STL for printing, saved from the page", stl.status === 200 && /_gas\.stl$/.test(stl.name) && stl.bytes > 25000 && (stl.bytes - 84) % 50 === 0, stl);
    await shot("nozzle_export"); await clearToasts();
  });

  // ---------------------------------------------------------------- SH-09: the two example engines from Home
  await section("examples", "SH-09", async () => {
    for (const [id, name, fuel] of [["liquid-lox-rp1-pressure-fed", "example_lox_rp1", "RP-1"], ["liquid-lm-ascent-class", "example_lm", "Aerozine-50"]]) {
      await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await refresh(); await nav("home"); await settle(900);
      const pic = await ev((id) => { const c = document.getElementById(`home-ex-${id}`); c.scrollIntoView({ block: "center" }); return c.querySelectorAll("svg polygon, svg path").length; }, id);
      if (name === "example_lm") await shot("home_examples");
      await click(`#home-ex-${id}`); await settle(1500);
      const at = await ev(() => location.hash), p = await project("liquid"); await nav("nozzle"); await settle(500); const s = await press("nozzle"); await openTab("liquid", "Define", 1000);
      both("SH-09", name, "opens from Home with a picture, on its own page, and solves", pic >= 3 && at === "#/liquid" && p.propellant.fuel === fuel && s === "solved" && /Converged/.test(await text("#liquid-converged")) && /No warnings/.test(await text("#liquid-warning-count")), { pic, at, s, fuel: p.propellant.fuel });
      await shot(name);
    }
  });

  // ---------------------------------------------------------------- the three window sizes
  await section("windows", "UX-L1", async () => {
    await engine("gas_generator", { nozzle: true });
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
      for (const [key, pid, t] of NEW_TABS) { await openTab(pid, t, 700); R.windows[size][key] = await look(w); if (!args.cdp && size === "1280x720" && /Define|Feed|Cycle|3-D/.test(t)) await shot(`small_${pid}_${t.toLowerCase()}`); }
    }
    await windowSize(0);
    const badly = Object.entries(R.windows).flatMap(([s, o]) => Object.entries(o).filter(([, r]) => r.sideways_px || r.cut_off.length).map(([k, r]) => `${s} ${k}: ${r.sideways_px} px, ${r.cut_off.join("; ")}`));
    cov("UX-L1 UX-N1", "nothing is cut off or wider than its box in three window sizes", !badly.length, badly.slice(0, 12));
  });

  await section("contrast", "UX-L1", async () => {
    await engine("gas_generator", { nozzle: true });
    await ev(`(() => { ${samplerSource()}\n window.__t27Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setPrefs({ theme: th, accent: "blue" });
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [key, pid, t] of NEW_TABS) {
        await openTab(pid, t, 900);
        const c = await ev(() => window.__t27Sample());
        agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(key);
        if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${key}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${key}: ${c.worst_line_where}`; }
        for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: key, ...f });
        if (th === "light" || (th === "hc-dark" && /Define|Cycle/.test(t))) await shot(`${th}_${pid}_${t.toLowerCase()}`);
      }
      R.contrast[th] = agg; log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)} (${agg.worst_line_where})`);
    }
    await setPrefs({ theme: "dark", accent: "blue" });
  });

  await section("keyboard", "UX-L1", async () => {
    await engine("gas_generator", { nozzle: true });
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
    cov("UX-L1 UX-N1", "every new page is walked with Tab", Object.values(R.keyboard.tabs).every((c) => c.focusable > 0 && c.reached === c.focusable));
  });

  await nav("home");
  cov("UX-L1 UX-N1", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  R.stray_words = strays.length; R.strays = strays.slice(0, 12);
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.external_requests = ext.length;
  R.external_urls = ext.slice(0, 5);
  for (const id of ONLY ? [] : T27_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!args.hash && !fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T27.py e2edata first`);
    const IN = args.hash ? { code_hash: args.hash } : JSON.parse(fs.readFileSync(INPUTS, "utf8"));                                          // the code this run belongs to
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1).split(HOME).join("~") + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T27: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors, ${R.stray_words} stray words, ${R.external_requests} external requests`);
    for (const f of fails) log(`  failed: ${f}`);
    for (const e of R.all_console_errors.slice(0, 10)) log(`  console: ${e.slice(0, 300)}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T27: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: homeOut(String(e.message || e)).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
