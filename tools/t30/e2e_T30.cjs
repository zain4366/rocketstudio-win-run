#!/usr/bin/env node
// e2e_T30.cjs - T30 page run: the Optimize page (UX-OP1, UX-OP2, UX-OP3; OPT-01, OPT-02, OPT-03, OPT-05) and the local table on Monte Carlo's Sensitivity tab: what may change, the goal, the limits, runs with a live plot,
// Cancel, before and after in numbers and to scale, Apply and Undo, the engine tab, the ranked sensitivity table; first and later visits, also during a run; three window sizes, contrast in four themes (T18's sampler),
// the keyboard walk, 0 console errors, 0 external requests. Built like T29's (tools/t29/e2e_T29.cjs).
// Playwright over CDP into the installed app's WebView2 window (source "webview2"), or a Chromium against the development sidecar (source "chrome-cloud", "chrome-github").
// Writes <out>/ui.json (what verify_T30 P1-P6 read) and screenshots in <out>/ui. The project with finished studies comes from tools/run_T30.py e2edata (<out>/logs/e2e_inputs.json); the other studies run on the way.
//
// Usage
//   node e2e_T30.cjs --cdp 9333 --out results/T30 --source webview2
//   node e2e_T30.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--inputs FILE] [--only section,section]
// Sections: switch empty inputs goal run apply cancel motors keyboard_run engine sens beside windows contrast keyboard. Exit 0 when the run finished (verify_T30 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T30");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const ROOT = path.resolve(__dirname, "..", "..");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// verify_T30 NEW_TABS and WINDOWS: [key, page, tab]
const NEW_TABS = [["optimize/Rocket", "optimize", "Rocket"], ["optimize/Engine", "optimize", "Engine"], ["optimize/Sensitivity", "optimize", "Sensitivity"], ["mc/Sensitivity", "monte-carlo", "Sensitivity"]];
const WINDOWS = ["1280x720", "1536x864", "1920x1080"];
const T30_IDS = ["UX-OP1", "UX-OP2", "UX-OP3", "OPT-01", "OPT-02", "OPT-03", "OPT-05"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T30 P3 says "as T18")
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
  const shot = async (name) => { const f = `T30_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); };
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
  const st = async () => (await api("GET", "/v1/opt/state")).body;
  const modules = async () => { const d = JSON.parse((await api("GET", "/v1/project/document")).body.text); return Object.fromEntries(Object.entries(d.modules).map(([k, v]) => [k, v.inputs])); };
  const running = () => ev(() => { const j = window.__opt.state.job; return !!(j && !j.finished); });
  const ended = async (ms = 300000) => { const ok = await waitFor(() => { const j = window.__opt.state.job; return !(j && !j.finished); }, null, ms, 200); await settle(1500); return ok; };
  const rowsSeen = (n) => waitFor((n) => window.__opt.state.live.length >= n, n, 90000, 100);
  const open = async (text, filename) => { const r = await api("POST", "/v1/project/open", { text, filename, discard: true }); if (r.status !== 200) throw new Error(`open: ${JSON.stringify(r.body).slice(0, 200)}`); await api("POST", "/v1/project/settings", { mode: "full" }); };
  const example = async (n) => { opened = null; await open(fs.readFileSync(path.join(ROOT, "examples", `${n}.rocketstudio`), "utf8"), `${n}.rocketstudio`); await refresh(); await settle(700); };
  /** The project whose studies were finished before this run (run_T30.py e2edata). Not opened again when it is the one that is open. */
  let opened = null;
  const finished = async ({ fresh = false } = {}) => { if (!fresh && opened === "all") return; await open(IN.all, "finished example.rocketstudio"); await refresh(); await settle(1100); opened = "all"; };
  const touched = () => { opened = null; };
  const near = (a, b, tol = 1e-9) => Number.isFinite(a) && Number.isFinite(b) && Math.abs(a - b) <= tol * Math.max(Math.abs(a), Math.abs(b), 1e-300);
  const si = (sel) => ev((s) => { const e = document.querySelector(s), n = e && (e.matches(".num") ? e : e.querySelector(".num")); return n && n.dataset.si !== "" ? Number(n.dataset.si) : null; }, sel);
  const value = (sel) => ev((s) => { const e = document.querySelector(s); return e ? e.value : null; }, sel);
  const said = (sel) => ev((s) => { const e = document.querySelector(s), f = e && e.closest(".field"), m = f && f.querySelector(".field-msg"); return { bad: !!e && e.getAttribute("aria-invalid") === "true", text: m ? m.textContent : "" }; }, sel);
  const canvases = (sel) => ev((s) => [...document.querySelectorAll(`${s} canvas`)].filter((c) => c.width > 200 && c.height > 80 && c.offsetParent).length, sel);
  /** Different colours on a plot: an empty plot has its axes only. */
  const colours = (sel) => ev((s) => { const c = document.querySelector(`${s} canvas`); if (!c) return 0; const o = document.createElement("canvas"); o.width = 200; o.height = 100; const g = o.getContext("2d"); g.drawImage(c, 0, 0, 200, 100); const d = g.getImageData(0, 0, 200, 100).data, q = new Set(); for (let i = 0; i < d.length; i += 4) q.add((d[i] >> 4) * 256 + (d[i + 1] >> 4) * 16 + (d[i + 2] >> 4)); return q.size; }, sel);
  const badges = () => ev(() => document.querySelector('.page[data-page-id="optimize"] .state-badges').innerText.replace(/\s+/g, " ").trim());
  const undo = async () => { const ok = await ev(() => { const b = [...document.querySelectorAll("button")].find((x) => /^Undo/.test(x.getAttribute("aria-label") || x.title || "") && !x.disabled && x.offsetParent); if (b) b.click(); return !!b; }); if (!ok) throw new Error("the Undo button of the title bar is not there"); await settle(1200); };
  const pick = async (sel, words) => { await page.click(sel); await page.keyboard.type(words, { delay: 5 }); await settle(250); await page.keyboard.press("Enter"); await settle(700); };
  const opt = async (t = "Rocket", ms = 700) => openTab("optimize", t, ms);
  const saved = async (sel) => { const wait = page.waitForResponse((r) => r.url().includes("/v1/export/save"), { timeout: 20000 }); await click(sel); const r = await wait, b = await r.json(); await settle(500); const f = b.path && fs.existsSync(b.path) ? fs.readFileSync(b.path, "utf8").replace(/^\uFEFF/, "") : ""; const told = (await toasts()).join(" "); await clearToasts(); return { status: r.status(), lines: f.trim() ? f.trim().split(/\r?\n/) : [], told }; };
  const banners = (sel) => ev((s) => [...document.querySelectorAll(`${s} .banner`)].map((b) => b.innerText.replace(/\s+/g, " ").trim()), sel);
  /** A before/after table as {key: [before, after] in SI}. */
  const numbers = (sel, attr) => ev(([s, a]) => Object.fromEntries([...document.querySelectorAll(`${s} tbody tr`)].filter((r) => r.dataset[a]).map((r) => [r.dataset[a], [...r.querySelectorAll("td .num")].slice(0, 2).map((n) => Number(n.dataset.si))])), [sel, attr]);

  await ready();
  await setPrefs({ theme: "dark", accent: "blue", unit_system: "SI", unit_overrides: {} });

  // ---------------------------------------------------------------- first and later visits (before anything else has shown the pages)
  await section("switch", "UX-OP1", async () => {
    await nav("nozzle"); await finished(); await sleep(2500);                                                                          // the pages load ahead when the window is idle
    const visit = async (pid, t) => { if (t === "Rocket") return nav(pid); await nav(pid); await settle(250); return tab(pid, t); };
    const away = async (pid, t) => { if (t === "Rocket") { await tab(pid, t); await settle(150); await nav("nozzle"); } else { await nav(pid); await tab(pid, pid === "optimize" ? "Rocket" : "Setup"); } await settle(300); };
    for (const [key, pid, t] of NEW_TABS) { R.page_switch[key] = { first_ms: await visit(pid, t), later_ms: [] }; await settle(1500); }
    for (let i = 0; i < 6; i++) for (const [key, pid, t] of NEW_TABS) { await away(pid, t); R.page_switch[key].later_ms.push(await visit(pid, t)); await settle(350); }
    log(`page switch: ${Object.entries(R.page_switch).map(([k, v]) => `${k} ${v.first_ms.toFixed(0)} then ${Math.max(...v.later_ms).toFixed(0)} ms`).join(", ")}`);
    cov("UX-OP1", "the new tabs open within the time (P2 has the numbers)", Object.values(R.page_switch).every((x) => x.later_ms.length >= 5));
  });

  // ---------------------------------------------------------------- a project without a rocket or an engine
  await section("empty", "UX-OP1", async () => {
    touched(); await api("POST", "/v1/project/new", { name: "Empty one", discard: true }); await api("POST", "/v1/project/settings", { mode: "full" }); await refresh(); await settle(500);
    await opt(); const a = await text("#op-empty"); await shot("no_rocket");
    both("UX-OP1", "no_rocket_said", "without a rocket the page says what is missing and leads to the Rocket Designer", /rocket/i.test(a) && /Rocket Designer/.test(a) && !await ev(() => { const c = document.querySelector("#op-run"); return !!(c && c.offsetParent); }), a.slice(0, 200));
    await opt("Engine"); const e = await text("#op-eng-empty"); await shot("no_engine");
    both("OPT-03", "engine_none_said", "without an engine the Engine tab says so and leads to the engine pages", /engine/i.test(e) && /Liquid Engine/.test(e) && /Hybrid Motor/.test(e), e.slice(0, 200));
    await opt("Sensitivity"); const s = await text("#op-sens-empty");
    cov("OPT-05", "without a rocket the Sensitivity tab says so", /rocket/i.test(s) && /Rocket Designer/.test(s), s.slice(0, 200));
  });

  // ---------------------------------------------------------------- UX-OP1: what may change
  await section("inputs", "UX-OP1", async () => {
    await example("l1-generic-h"); await opt(); await shot("inputs");
    const s = (await st()).rocket, table = await ev(() => [...document.querySelectorAll("#op-vars-table tbody tr")].map((r) => ({ id: r.dataset.variable, on: r.dataset.on === "1", now: Number((r.querySelector("th .num") || { dataset: {} }).dataset.si), text: r.innerText.replace(/\s+/g, " ") })));
    const known = Object.fromEntries(s.catalog.map((c) => [c.id, c]));
    both("UX-OP1 OPT-01", "variables_table", "the table lists the suggested inputs, each with its part, its present value and its range", table.length === s.suggested.variables.length && table.length >= 5 && table.every((r, i) => r.id === s.suggested.variables[i].id && r.on === s.suggested.variables[i].on && near(r.now, known[r.id].value) && r.text.includes(known[r.id].part)), table);
    const kept = async () => (await st()).inputs.rocket;
    await click("#op-var-2-on"); const on = await kept();
    both("UX-OP1", "variable_on_off", "a tick lets an input change, and it is kept in the project", on.variables[2].on === true && /3 of/.test(await text("#op-vars-count")), on.variables[2]);
    await change("#op-var-0-max", "120 mm"); const b = await kept();
    both("UX-OP1", "variable_bounds", "a range is typed with its unit and kept in metres", near(b.variables[0].max, 0.12) && /120/.test(await value("#op-var-0-max")), { max: b.variables[0].max, shown: await value("#op-var-0-max") });
    await change("#op-var-0-min", "500 mm"); const w = await said("#op-var-0-min"), still = await kept(); await shot("wrong_range");
    both("UX-OP1", "wrong_bounds_said", "a smallest value above the largest is refused at the field in plain words, and nothing changes", w.bad && /^The largest value must be above the smallest one\.?$/i.test(w.text) && near(still.variables[0].min, b.variables[0].min), w);
    await opt(); const n0 = (await kept()).variables.length;
    await click('#op-vars-table tbody tr:last-child [data-act="remove"]'); const gone = await kept();
    both("UX-OP1", "variable_remove", "an input is taken off the list", gone.variables.length === n0 - 1 && await count("#op-vars-table tbody tr") === n0 - 1, gone.variables.length);
    await undo(); const back = await kept();
    both("UX-OP1", "undo", "Undo brings it back", back.variables.length === n0 && await count("#op-vars-table tbody tr") === n0, back.variables.length);
    await pick("#op-var-add", "rail"); const added = await kept(), last = added.variables[added.variables.length - 1];
    both("UX-OP1", "variable_add", "an input is found by its name and added with a range", added.variables.length === n0 + 1 && last.on && last.min < last.max && /rail/i.test(await ev(() => document.querySelector("#op-vars-table tbody tr:last-child").innerText)), last);
    await setPrefs({ unit_system: "Imperial" }); await settle(900);
    const inch = await ev(() => ({ row: document.querySelector("#op-vars-table tbody tr").innerText.replace(/\s+/g, " "), max: document.querySelector("#op-var-0-max").value })); await shot("imperial");
    await change("#op-var-0-max", "5"); const five = await kept(); await setPrefs({ unit_system: "SI" }); await settle(700);
    both("UX-OP1", "units", "the page follows the units: 120 mm is 4.72 in, and 5 typed there is 5 inches", /in\b/.test(inch.row) && /^4\.72/.test(inch.max) && near(five.variables[0].max, 0.127), { ...inch, stored: five.variables[0].max });
  });

  await section("goal", "UX-OP1", async () => {
    await example("l1-generic-h"); await opt(); const kept = async () => (await st()).inputs.rocket, s = await st();
    const listed = await ev(() => [...document.querySelectorAll("#op-goal-key option")].map((o) => o.value));
    await change("#op-goal-key", "max_mach"); await seg("op-goal-kind", "Lowest"); const g = await kept();
    both("UX-OP1 OPT-01", "goal_picker", "any number of the flight can be the goal, as high or as low as possible", JSON.stringify(listed) === JSON.stringify(s.goals) && g.goal.key === "max_mach" && g.goal.kind === "min", { listed, goal: g.goal });
    await change("#op-goal-key", "apogee_m"); await seg("op-goal-kind", "A value"); await change("#op-goal-target", "700 m"); const t = await kept(); await shot("target");
    both("UX-OP1 OPT-01", "target_goal", "a wanted apogee is typed and kept", t.goal.key === "apogee_m" && t.goal.kind === "target" && near(t.goal.target, 700), t.goal);
    const lim = await count("#op-limits-table tbody tr"); await click("#op-lim-2-on"); await change("#op-lim-0-min", "1.5"); await change("#op-lim-add", "landing_distance_m"); await change(`#op-lim-${lim}-max`, "900 m"); const l = await kept(), q = l.constraints;
    await click('#op-limits-table tbody tr:nth-child(4) [data-act="remove"]'); const less = await kept(); await shot("limits");
    both("UX-OP1 OPT-01", "constraints_table", "limits are switched on, changed, added and removed", q.length === lim + 1 && q[2].on && near(q[0].min, 1.5) && q[lim].key === "landing_distance_m" && near(q[lim].max, 900) && less.constraints.length === lim, { q, left: less.constraints.map((c) => c.key) });
    const by = await text("#op-method-cost"); await seg("op-method", "With exact gradients"); const m = await kept(), gr = await text("#op-method-cost");
    both("OPT-01 OPT-05", "method_choice", "the search can go by trying or with exact gradients", m.method === "gradient" && (await st()).methods.length === 2, m.method);
    both("UX-OP1", "method_cost_said", "the page says what each method costs", /one rocket after the other/.test(by) && /20 to 30 times/.test(gr), { by, gr });
    await change("#op-flights", "40"); cov("UX-OP1", "the most flights are kept", (await kept()).max_flights === 40);
  });

  // ---------------------------------------------------------------- UX-OP2 and UX-OP3: a run, its result, Apply
  await section("run", "UX-OP2", async () => {
    await example("l1-generic-h"); await opt();
    await click("#op-run"); await rowsSeen(4); await settle(700);
    const bar = await ev(() => { const e = document.querySelector("#op-rocket-progress"); return e && { text: e.innerText.replace(/\s+/g, " "), pct: Number(e.querySelector('[role="progressbar"]').getAttribute("aria-valuenow")) }; }), live = await canvases("#op-history"), best = await text("#op-best"), busy = await badges(); await shot("running");
    both("UX-OP2 OPT-02", "run_progress", "the run shows how far it is, how many rockets it has tried and Cancel", !!bar && bar.pct > 0 && /\d+ rockets tried/.test(bar.text) && /Cancel/.test(bar.text), bar);
    cov("UX-OP2", "the plot and the best rocket so far are there while it runs", live > 0 && /Apogee/.test(best) && /solving|running/i.test(busy), { live, best, busy });
    await ended(); await into("#op-kpis"); const s = await st(), r = s.rocket.result;
    feat("run", r && r.status !== "cancelled" && r.best && r.best.kept && s.rocket.status === "current", r && r.message); cov("OPT-01", "the run ends with a rocket that keeps every limit", r && r.best.kept && r.best.values.apogee_m > r.before.apogee_m);
    const k = { best: await si("#opt-best"), before: await si("#opt-before"), flights: await si("#opt-flights"), limits: await si("#opt-limits") }; await shot("result");
    cov("UX-OP3 OPT-02", "the cards show the engine's own numbers", k.best === r.best.values.apogee_m && k.before === r.before.apogee_m && k.flights === r.flights && k.limits === r.best.limits_kept, k);
    const drawn = await ev(() => { const p = window.__opt.state.st.rocket.result; return p.rows.length; });
    both("UX-OP2 OPT-02", "goal_plot", "the goal of every rocket flown is drawn against its number", await canvases("#op-history") > 0 && await colours("#op-history") > 6 && drawn === r.rows.length && r.rows.length >= 20, { canvases: await canvases("#op-history"), colours: await colours("#op-history"), rows: drawn });
    const card = await ev(() => [...document.querySelectorAll("#op-best dd .num")].map((n) => Number(n.dataset.si)));
    both("UX-OP2 OPT-02", "best_card", "the best rocket: its goal, each input and each limit", near(card[0], r.best.values.apogee_m) && r.best.x.every((x) => card.some((c) => near(c, x))) && r.constraints.every((c) => card.some((q) => near(q, r.best.values[c.key]))) && /Keeps every limit/.test(await text("#op-best-kept")), card);
    await into("#op-numbers"); const vs = await numbers("#op-numbers", "variable"), os_ = await numbers("#op-numbers", "output"), ck = await numbers("#op-numbers", "check"); await shot("before_after");
    both("UX-OP3", "before_after_table", "before and after of every input that changed and of every number of the flight", r.best.variables.every((v) => near(vs[v.id][0], v.before) && near(vs[v.id][1], v.after)) && Object.keys(os_).length >= 8 && Object.entries(os_).every(([o, [a, b]]) => near(a, r.before[o]) && near(b, r.best.values[o])), { vs, os_ });
    both("UX-OP3", "six_dof_shown", "the best rocket is flown again as the Flight page does", r.check.engine === "6dof" && Object.keys(ck).length >= 5 && near(ck.apogee_m[1], r.check.after.apogee_m) && /6-DOF/.test(await text("#op-numbers")), ck);
    const held = await text("#op-touching"), first = (key) => s.outputs.find((o) => o.id === key).label;
    both("UX-OP3", "limits_named", "the limits and the ends of the ranges that hold it back are named", r.best.limits.length + r.best.variables.filter((v) => v.at_end).length > 0 ? r.best.limits.every((c) => held.includes(first(c.key))) && /What holds it back/.test(held) : /Neither/.test(held), held);
    // P6: the lengths of both rockets as the design and the study give them, against the picture's own
    await into("#op-overlay"); const parts = []; (function walk(c) { parts.push(c); for (const k of c.children || []) walk(k); })((await modules()).design.rocket);
    const nose = parts.find((c) => c.type === "nose_cone"), tube = parts.find((c) => c.type === "body_tube"), fins = parts.find((c) => /fin/.test(c.type)), after = Object.fromEntries(r.best.variables.map((v) => [v.id, v.after])), get = (which, c, f) => (which === "after" && after[`design:${c.id}:${f}`] !== undefined ? after[`design:${c.id}:${f}`] : c[f]);
    const px = await ev(([nose, tube, fins]) => { const svg = document.querySelector("#op-overlay"), m = svg.getScreenCTM(); const box = (w, id) => { const p = [...svg.querySelectorAll(`[data-which="${w}"] polygon`)].filter((e) => e.dataset.part === id).flatMap((e) => [...e.points].map((q) => q.matrixTransform(e.getScreenCTM()))); const x = p.map((q) => q.x), y = p.map((q) => q.y); return { x0: Math.min(...x), x1: Math.max(...x), y0: Math.min(...y), y1: Math.max(...y) }; };
      return { px_per_m: m.a, ...Object.fromEntries(["before", "after"].map((w) => [w, { nose: box(w, nose), tube: box(w, tube), fins: box(w, fins) }])) }; }, [nose.id, tube.id, fins.id]);
    const rows_ = ["before", "after"].flatMap((w) => { const q = px[w], span = get(w, fins, "span_m"), root = get(w, fins, "root_chord_m"), axis = (q.tube.y0 + q.tube.y1) / 2; const row = (what, size_m, drawn_px, changed) => ({ which: w, what, size_m, drawn_px, changed: w === "after" && !!changed });
      return [row("nose length", get(w, nose, "length_m"), q.nose.x1 - q.nose.x0), row("airframe length", get(w, tube, "length_m"), q.tube.x1 - q.tube.x0), row("airframe diameter", 2 * tube.outer_radius_m, q.tube.y1 - q.tube.y0), row("fin tip from the axis", tube.outer_radius_m + span, axis - q.fins.y0, !near(span, fins.span_m, 1e-3)), row("root chord", Math.max(root, get(w, fins, "sweep_m") + get(w, fins, "tip_chord_m")), q.fins.x1 - q.fins.x0, !near(root, fins.root_chord_m, 1e-3))]; });
    R.scale = { px_per_m: px.px_per_m, rows: rows_ }; await shot("picture");
    both("UX-OP3", "before_after_picture", "both rockets are drawn to one scale, the changed fins with their new size", rows_.every((x) => near(x.drawn_px / px.px_per_m, x.size_m, 0.01)) && rows_.some((x) => x.changed), rows_.map((x) => [x.which, x.what, x.size_m, x.drawn_px / px.px_per_m]));
    both("UX-OP3", "badge", "the result carries how far it can be trusted", /ESTIMATE/i.test(await text("#opt-best")) && /ESTIMATE/i.test(await badges()), await badges());
    const csv = await saved("#op-csv"); both("OPT-02", "csv_history", "the history is saved as a table with one line per rocket", csv.status === 200 && csv.lines.length === r.rows.length + 1 && /saved/i.test(csv.told), { lines: csv.lines.length, head: (csv.lines[0] || "").slice(0, 200) });
  });

  await section("apply", "UX-OP3", async () => {
    if (!(await st()).rocket.result) { await example("l1-generic-h"); await opt(); await click("#op-run"); await ended(); }
    await opt(); const r = (await st()).rocket.result, before = await modules(); await into("#op-apply"); await click("#op-apply"); await settle(1500); const after = await modules(), s = await st(), v = r.best.variables[0], find = (c, id) => (c.id === id ? c : (c.children || []).map((k) => find(k, id)).find(Boolean));
    const [, part, field] = v.id.split(":"), now = find(after.design.rocket, part); await into("#op-state"); await shot("applied");
    both("UX-OP3 OPT-02", "apply", "Apply puts the numbers into the design, and the page says that it is done", near(now[field], v.after) && s.rocket.status === "applied" && /has this design now/.test((await banners("#op-state")).join(" ")) && await ev(() => document.querySelector("#op-apply").disabled), { now: now[field], want: v.after, status: s.rocket.status });
    await clearToasts(); await click("#op-state .banner button", "Undo"); await settle(1200); const back = await modules();
    both("UX-OP3 OPT-02", "apply_undo", "one Undo takes everything back", JSON.stringify(back.design) === JSON.stringify(before.design) && (await st()).rocket.status === "current", (await st()).rocket.status);
    const env = back.environment; await api("POST", "/v1/project/inputs", { module: "environment", inputs: { ...env, rail: { ...env.rail, length_m: env.rail.length_m * 1.2 } } }); await refresh(); await settle(900); const o = await banners("#op-state"); await into("#op-state"); await shot("outdated");
    both("UX-OP3", "outdated_said", "after a change of the project the result is marked outdated and cannot be applied", (await st()).rocket.status === "outdated" && /Outdated/.test(o.join(" ")) && await ev(() => document.querySelector("#op-apply").disabled && document.querySelector("#opt-best").classList.contains("stale")), o);
    await undo(); cov("UX-OP3", "the result counts again when the change is undone", (await st()).rocket.status === "current");
  });

  // ---------------------------------------------------------------- UX-OP2: Cancel, and the app while a study runs
  await section("cancel", "UX-OP2", async () => {
    await example("l1-generic-h"); await opt(); for (const i of [2, 3, 4]) await click(`#op-var-${i}-on`); await change("#op-flights", "400"); await click("#op-run"); await rowsSeen(3);
    const ms = []; let edited = false;
    for (let i = 0; i < 6; i++) { const [a, b] = [["designer", "optimize"], ["flight", "optimize"], ["nozzle", "optimize"]][i % 3]; ms.push(await nav(a)); await settle(200); if (i === 0) { const r = await api("GET", "/v1/project/module/design"); edited = r.status === 200 && await ev(() => document.querySelector(".page:not([hidden])").innerText.length > 200); } ms.push(await nav(b)); await settle(200); }
    const on = await running(); R.while_running = { switch_ms: ms, running: on };
    both("UX-OP2", "page_usable_while_running", "the other pages open while a study runs, and it goes on", on && edited && ms.length >= 5, ms.map((x) => Math.round(x)));
    await rowsSeen(12); const t0 = Date.now(); await click("#op-rocket-progress button", "Cancel"); await ended(20000); const took = Date.now() - t0, r = (await st()).rocket.result; await into("#op-state"); await shot("cancelled");
    both("UX-OP2 OPT-02", "cancel", "Cancel stops the study", !await running() && r && r.status === "cancelled" && took < 15000, { took, status: r && r.status });
    both("UX-OP2 OPT-02", "cancel_keeps_best", "the best rocket until then is kept and can be applied", r && r.rows.length >= 12 && r.best && await si("#opt-best") === r.best.values.apogee_m && /Cancelled/.test((await banners("#op-state")).join(" ")) && !await ev(() => document.querySelector("#op-apply").disabled), r && { rows: r.rows.length, best: r.best && r.best.values.apogee_m });
  });

  await section("motors", "OPT-01", async () => {
    touched(); await open(IN.motors, "three motors.rocketstudio"); await refresh(); await settle(700); await opt(); await click("#op-motor-1"); await click("#op-motor-2"); await change("#op-flights", "15"); const k = (await st()).inputs.rocket;
    await into("#op-motors"); await shot("motor_choice"); await click("#op-run"); await ended(); const r = (await st()).rocket.result; await into("#op-motors-table"); await shot("motors_tried"); const t = await ev(() => [...document.querySelectorAll("#op-motors-table tbody tr")].map((x) => ({ motor: x.dataset.motor, best: x.dataset.best === "1", goal: Number(x.querySelector(".num").dataset.si) })));
    both("UX-OP1 OPT-01", "motor_choice", "three motors are ticked, each is tried, and the table names the best", k.motors.length === 3 && t.length === 3 && t.filter((x) => x.best).length === 1 && t.find((x) => x.best).motor === r.motor && t.every((x) => x.goal <= t.find((y) => y.best).goal), t);
  });

  await section("keyboard_run", "UX-OP1", async () => {
    await example("l1-generic-h"); await opt(); await change("#op-flights", "12"); await ev(() => document.querySelector("#op-flights").focus());
    let there = false; for (let i = 0; i < 12 && !there; i++) { await page.keyboard.press("Tab"); there = await ev(() => document.activeElement.id === "op-run"); }
    await page.keyboard.press("Enter"); const began = await waitFor(() => { const j = window.__opt.state.job; return !!(j && !j.finished); }, null, 5000, 50); await ended(); const r = (await st()).rocket.result;
    both("UX-OP1 UX-OP2", "keyboard_run", "a study is started with Tab and Enter", there && began && r && r.flights <= 12, { there, began, flights: r && r.flights });
  });

  // ---------------------------------------------------------------- OPT-03: the Engine tab
  await section("engine", "OPT-03", async () => {
    await finished({ fresh: true }); touched(); await opt("Engine"); const s0 = (await st()).engine;
    const vars = await ev(() => [...document.querySelectorAll("#op-eng-vars-table tbody tr")].map((r) => ({ id: r.dataset.variable, now: Number(r.querySelector("th .num").dataset.si) })));
    both("OPT-03", "engine_page", "the Engine tab names the engine and lists mixture ratio, expansion ratio and chamber pressure with their present values", /Liquid engine/.test(await text("#op-eng-goal")) && vars.length === 3 && vars.every((v) => near(v.now, s0.now[v.id])), vars);
    await change("#op-eng-goal-key", "isp_vac_s"); await click("#op-eng-pc_Pa-on"); const k = (await st()).inputs.engine;
    both("OPT-03", "engine_goal", "another goal is chosen, and what may change", k.goal === "isp_vac_s" && k.variables.find((v) => v.id === "pc_Pa").on !== s0.suggested.find((v) => v.id === "pc_Pa").on, k);
    await change("#op-eng-goal-key", "isp_s"); const cost = await text("#op-eng-cost"); await click("#op-eng-run"); const began = await waitFor(() => !!document.querySelector("#op-eng-state .progress") || window.__opt.state.st.engine.result, null, 20000, 50); await ended(); const r = (await st()).engine.result; await shot("engine");
    both("OPT-03", "engine_run", "the page says how long it takes and runs the study", /second|minute/.test(cost) && !!began && r && r.status !== "cancelled" && r.goal === "isp_s", { cost, status: r && r.status });
    const c = { best: await si("#opt-engine-best"), of: await si("#opt-engine-of"), eps: await si("#opt-engine-eps"), pc: await si("#opt-engine-pc_Pa") }, t = await numbers("#op-eng-numbers", "output");
    both("OPT-03", "engine_result", "the cards and the before/after table show the engine's own numbers, and the best is better than before", c.best === r.after.isp_s && c.of === r.after.of && c.eps === r.after.eps && c.pc === r.after.pc_Pa && r.after.isp_s > r.before.isp_s && Object.keys(t).length >= 6 && Object.entries(t).every(([o, [a, b]]) => near(a, r.before[o]) && near(b, r.after[o])), { c, t });
    both("OPT-03", "engine_plot", "specific impulse against the mixture ratio, with the engine before and the best one, and the search", await canvases("#op-eng-curve") > 0 && await canvases("#op-eng-history") > 0 && r.curve.of.length >= 10 && await colours("#op-eng-curve") > 5, { of: r.curve.of.length });
    const before = await modules(); await click("#op-eng-apply"); await settle(1500); const after = await modules(), s = await st(); await shot("engine_applied"); await clearToasts(); await click("#op-eng-state .banner button", "Undo"); await settle(1200); const back = await modules();
    both("OPT-03", "engine_apply", "Apply puts the engine into its page in one step of Undo", near(after.liquid.operating.of, r.after.of, 1e-9) && s.engine.status === "applied" && JSON.stringify(after.liquid) !== JSON.stringify(before.liquid) && JSON.stringify(back.liquid) === JSON.stringify(before.liquid), { of: after.liquid.operating.of, want: r.after.of, status: s.engine.status });
  });

  // ---------------------------------------------------------------- OPT-05: the Sensitivity tab
  await section("sens", "OPT-05", async () => {
    await example("l1-generic-h"); await opt("Sensitivity"); await click("#op-sens-run"); await sleep(600); await shot("sensitivity_running"); await ended(); let r = (await st()).sensitivity.result; await shot("sensitivity");
    both("OPT-05", "sensitivity_run", "the table is worked out for every input at once", r && r.rows.length >= 60 && Object.keys(r.outputs).length === 6 && await si("#opt-sens-now") === r.outputs.apogee_m && await si("#opt-sens-inputs") === r.rows.length, r && r.rows.length);
    const read = () => ev(() => [...document.querySelectorAll("#op-sens-table tbody tr")].map((x) => ({ id: x.dataset.input, effect: Number(x.dataset.effect), bar: parseFloat(x.querySelector(".op-bar").style.width), up: x.querySelector(".op-bar").classList.contains("up"), text: x.innerText.replace(/\s+/g, " ") })));
    const by = Object.fromEntries(r.rows.map((q) => [q.id, q])), a = await read(), falls = (l) => l.every((x, i) => !i || Math.abs(x.effect) <= Math.abs(l[i - 1].effect));
    both("OPT-05", "sensitivity_table", "the inputs are ranked by what a small step of each does to the apogee", a.length === 20 && falls(a) && a.every((x) => x.effect === by[x.id].effect.apogee_m) && Math.abs(a[0].effect) === await si("#opt-sens-top"), a.slice(0, 3));
    both("OPT-05", "sensitivity_bars", "each row has a bar of its size that shows the direction", a.every((x) => Math.abs(x.bar - Math.max(1, 100 * Math.abs(x.effect / a[0].effect))) < 0.06 && x.up === (x.effect > 0)), a.slice(0, 4).map((x) => [x.effect, x.bar, x.up]));
    await seg("op-sens-output", "Stability"); const b = await read(); await shot("sensitivity_stability");
    both("OPT-05", "sensitivity_output_choice", "another number of the flight has its own ranking", falls(b) && b.every((x) => x.effect === by[x.id].effect.stability_cal) && b[0].id !== a[0].id && await si("#opt-sens-now") === r.outputs.stability_cal, b.slice(0, 3));
    await seg("op-sens-output", "Apogee"); await change("#op-sens-filter", "fins"); const f = await read(); await change("#op-sens-filter", "zzzz"); const none = await text("#op-sens-none"); await change("#op-sens-filter", ""); await click("#op-sens-all"); const all = await read();
    both("OPT-05", "sensitivity_filter", "a part is found by its name, and all inputs can be shown", f.length >= 3 && f.length < 20 && f.every((x) => /fin/i.test(x.text)) && /No input matches/.test(none) && all.length > 40 && falls(all), { fins: f.length, none, all: all.length });
    const csv = await saved("#op-sens-csv"); both("OPT-05", "csv_sensitivity", "the whole table is saved", csv.status === 200 && csv.lines.length === r.rows.length + 1, { lines: csv.lines.length, head: (csv.lines[0] || "").slice(0, 200) });
    const env = (await modules()).environment; await api("POST", "/v1/project/inputs", { module: "environment", inputs: { ...env, rail: { ...env.rail, length_m: env.rail.length_m * 1.1 } } }); await refresh(); await settle(900); const o = await banners("#op-sens-state"); await into("#op-sens-state"); await shot("sensitivity_outdated");
    both("OPT-05", "sensitivity_outdated", "after a change of the project the table is marked outdated", (await st()).sensitivity.status === "outdated" && /Outdated/.test(o.join(" ")), o);
  });

  await section("beside", "OPT-05", async () => {
    await finished(); await opt("Sensitivity"); await into("#op-sens-mc"); const s = await st(), t = await ev(() => [...document.querySelectorAll("#op-sens-mc tbody tr")].map((r) => ({ id: r.dataset.parameter, text: r.innerText.replace(/\s+/g, " ") }))); await shot("beside_monte_carlo");
    const share = s.sensitivity.shares.apogee_m, big = Object.keys(share).sort((a, b) => share[b] - share[a])[0];
    await openTab("monte-carlo", "Sensitivity", 1200); await into("#mc-local-table"); const m = await ev(() => [...document.querySelectorAll("#mc-local-table tbody tr")].map((r) => Number(r.dataset.effect))); await shot("monte_carlo_local");
    both("OPT-05", "sensitivity_beside_mc", "the local shares stand beside the Monte Carlo's own numbers, and the Monte Carlo page has the local table", t.length === Object.keys(share).length && t[0].id === big && t.every((x) => (x.text.match(/%/g) || []).length === 3) && m.length === 10 && m.every((x, i) => !i || Math.abs(x) <= Math.abs(m[i - 1])), { t, m: m.slice(0, 3) });
    await click("#mc-local-open"); await settle(1200); cov("OPT-05", "the short table leads to the whole one", await ev(() => location.hash === "#/optimize" && document.querySelector("#op-sens-table") && !!document.querySelector("#op-sens-table").offsetParent));
  });

  // ---------------------------------------------------------------- the three window sizes
  await section("windows", "UX-OP1", async () => {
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
      await finished();
      for (const [key, pid, t] of NEW_TABS) { await openTab(pid, t, 900); R.windows[size][key] = await look(w); if (!args.cdp && size === "1280x720") await shot(`small_${name(key)}`); }
    }
    await windowSize(0);
    const badly = Object.entries(R.windows).flatMap(([s, o]) => Object.entries(o).filter(([, r]) => r.sideways_px || r.cut_off.length).map(([k, r]) => `${s} ${k}: ${r.sideways_px} px, ${r.cut_off.join("; ")}`));
    cov("UX-OP1", "nothing is cut off or wider than its box in three window sizes", !badly.length, badly.slice(0, 12));
    const longer = Object.entries(R.windows).flatMap(([s, o]) => Object.entries(o).filter(([, r]) => r.longer.length).map(([k, r]) => `${s} ${k}: ${r.longer.join(", ")}`));
    cov("UX-OP1", "the page itself does not scroll beside its two columns", !longer.length, longer);
  });

  await section("contrast", "UX-OP1", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t30Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setPrefs({ theme: th, accent: "blue" });
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      await finished();
      for (const [key, pid, t] of NEW_TABS) {
        await openTab(pid, t, 1200);
        const c = await ev(() => window.__t30Sample());
        agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(key);
        if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${key}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${key}: ${c.worst_line_where}`; }
        for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: key, ...f });
        if (th === "light" || (th === "hc-dark" && pid === "optimize")) await shot(`${th}_${name(key)}`);
      }
      R.contrast[th] = agg; log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)} (${agg.worst_line_where})`);
    }
    await setPrefs({ theme: "dark", accent: "blue" });
  });

  await section("keyboard", "UX-OP1", async () => {
    await finished();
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
    cov("UX-OP1", "every new page is walked with Tab", Object.values(R.keyboard.tabs).every((c) => c.focusable > 0 && c.reached === c.focusable));
  });

  await nav("home");
  cov("UX-OP1", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  R.stray_words = strays.length; R.strays = strays.slice(0, 12);
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.external_requests = ext.length;
  R.external_urls = ext.slice(0, 5);
  for (const id of ONLY ? [] : T30_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T30.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));                                                                             // the code this run belongs to, and the project with finished studies
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1).split(HOME).join("~") + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T30: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors, ${R.stray_words} stray words, ${R.external_requests} external requests`);
    for (const f of fails) log(`  failed: ${f}`);
    for (const e of R.all_console_errors.slice(0, 10)) log(`  console: ${e.slice(0, 300)}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T30: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: homeOut(String(e.message || e)).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
