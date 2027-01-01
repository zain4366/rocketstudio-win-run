#!/usr/bin/env node
// e2e_T32a.cjs - T32a page run: what T32a added to the pages (verify_T32a U2): the bevelled fin section, own hybrid and liquid engines in flight, a measured liquid engine's file, the board that flies the
// rocket on the Flight Computer Bench, the Monte Carlo with a plugin, the tank with two temperatures, turbulence on the flow pages, the igniter card, the .ork export. Contrast of the new parts in four themes
// (T18's sampler), 0 console errors, 0 external requests. Built like T30a's (tools/t30a/e2e_T30a.cjs); started by tools/t32a/page.py, which makes the projects with solved results.
//   node e2e_T32a.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --inputs FILE --source chrome-cloud [--only section,section]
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
const OUT = path.resolve(args.out || "results/T32a");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const ROOT = path.resolve(__dirname, "..", "..");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
const ONLY = typeof args.only === "string" ? args.only.split(",") : null;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HOME = os.homedir();
const APP_NAME = JSON.parse(fs.readFileSync(path.join(ROOT, "shared", "constants.json"), "utf8")).APP_NAME;          // never in a result file (verify_T0 C4)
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
  const shot = async (name) => { const f = `T32a_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); };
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
  const open = async (which) => { const r = await api("POST", "/v1/project/open", { text: IN.projects[which], filename: `${which}.rocketstudio`, discard: true }); if (r.status !== 200) throw new Error(`open: ${JSON.stringify(r.body).slice(0, 200)}`); await refresh(); await settle(900); };
  const last = new Map();                                                     // what the contrast section shows again: key -> function
  /** Keep the project as it is now, and show this part of it again for the contrast in each theme. */
  const again = async (key, show) => { const text_ = (await api("GET", "/v1/project/document")).body.text; last.set(key, async () => { const r = await api("POST", "/v1/project/open", { text: text_, filename: `${key}.rocketstudio`, discard: true }); if (r.status !== 200) throw new Error(`open ${key}: ${JSON.stringify(r.body).slice(0, 200)}`); await refresh(); await settle(900); await show(); }); };
  const type = async (sel, v) => { await page.click(sel); await page.fill(sel, v); await page.keyboard.press("Enter"); await settle(500); };

  await section("igniter", "T32a", async () => {
    await open("solid");
    const show = async () => { await openTab("solid", "Review", 1200); await into("#solid-igniter"); };
    await show();
    await waitFor(() => { const e = document.querySelector("#ig-charge .num"); return e && /g$/.test(e.textContent.trim()); }, null, 20000);
    const first = await text("#ig-charge .num"), sv = (await api("GET", "/v1/solid/igniter")).body.result;
    both("T32a", "igniter_card", "the igniter card shows the charge, the volume, the pressure and the rule", parseFloat(first) > 0 && Math.abs(parseFloat(first) / (1000 * sv.charge_kg) - 1) < 0.01 && !!(await text("#ig-volume .num")) && !!(await text("#ig-rule .num")), { first, kg: sv.charge_kg });
    feat("igniter_warning", /Estimate: confirm with a test firing/.test(await text("#ig-label")), await text("#ig-label"));
    await shot("igniter");
    await type("#ig-have", "40"); await into("#solid-igniter");
    await waitFor(() => !!document.querySelector("#ig-have-says"), null, 8000);
    feat("igniter_warning", /can open the case/.test(await text("#ig-warnings")), await text("#ig-warnings"));
    await change("#ig-material", "own"); await settle(400);
    feat("igniter_card", await exists("#ig-force") && /datasheet/.test(await text("#ig-ask")), "asks for the datasheet's number");
    await type("#ig-force", "300");
    await waitFor(() => /datasheet/.test((document.querySelector("#ig-charge") || {}).innerText || ""), null, 8000);
    const own = (await api("GET", "/v1/solid/igniter")).body;
    feat("igniter_card", own.choice.force_J_kg === 300000 && Math.abs(own.result.charge_kg * 300000 / (sv.charge_kg * sv.material.force_J_kg) - 1) < 1e-9, own.choice);
    await shot("igniter_own"); await again("igniter", show);
  });

  await section("ork", "T32a DES-13", async () => {
    await open("solid");
    const show = async () => { await openTab("designer", "Export", 1200); await into("#rd-xchg-card"); };
    await show();
    const before = JSON.stringify((await api("GET", "/v1/design/state")).body.design);
    await click("#rd-exp-ork");
    const at = await waitFor(() => { const e = document.querySelector("#rd-xchg-saved [data-path]"); return e && e.dataset.path; }, null, 20000);
    const file = at ? fs.readFileSync(at) : Buffer.alloc(0);
    both("T32a DES-13", "ork_export", "the rocket is saved as an .ork file", /\.ork$/.test(at || "") && file.subarray(0, 2).toString() === "PK" && file.length > 1000, { bytes: file.length });
    const lines = await ev(() => [...document.querySelectorAll("#rd-report li")].map((e) => e.textContent));
    both("T32a DES-13", "ork_export_report", "the page says what the file does not hold", lines.some((t) => /Simulations/.test(t)) && lines.some((t) => /\.eng file/.test(t)), lines);
    await shot("ork");
    const L = (await api("POST", "/v1/design/live", {})).body, r = await api("POST", "/v1/design/import", { name: "back.ork", base64: file.toString("base64") });
    const M = (await api("POST", "/v1/design/live", {})).body;
    feat("ork_export", r.status === 200 && Math.abs(M.length_m / L.length_m - 1) < 1e-9 && Math.abs(M.cp_x_m / L.cp_x_m - 1) < 1e-9, { status: r.status, L: L.length_m, M: M.length_m });
    await api("POST", "/v1/project/undo", {});
    feat("ork_export", JSON.stringify((await api("GET", "/v1/design/state")).body.design) === before, "undo brings the rocket back");
  });

  const solve = async (module) => { const j = (await api("POST", "/v1/project/solve", { module })).body; if (j && j.job_id) { for (let i = 0; i < 1500; i++) { const v = (await api("GET", `/v1/jobs/${j.job_id}`)).body; if (["done", "failed", "cancelled"].includes(v.state)) { if (v.state !== "done") throw new Error(`solve ${module}: ${JSON.stringify(v.error).slice(0, 300)}`); break; } await sleep(200); } } await refresh(); await settle(500); };
  const state = async (module) => (await api("GET", `/v1/project/module/${module}`)).body;

  await section("fins", "T32a DES-03 AER-02", async () => {
    await open("flown");
    const fin = await ev(() => { const walk = (c) => (/fin/.test(c.type) && !/tube/.test(c.type) ? c.id : (c.children || []).map(walk).find(Boolean)); return walk(window.__designer ? window.__designer.S.design.rocket : {}); }).catch(() => null)
      || await (async () => { const d = (await api("GET", "/v1/design/state")).body.design; const walk = (c) => (/fin/.test(c.type) && !/tube/.test(c.type) ? c.id : (c.children || []).map(walk).find(Boolean)); return walk(d.rocket); })();
    const show = async () => { await openTab("designer", "Side view", 1200); await ev((i) => { const e = document.getElementById(`rd-ti-${i}`); (e.querySelector(".rd-row, .rd-ti-row, span") || e).click(); }, fin); await settle(500); await into("#rd-f-cross_section"); };
    await show();
    const before = await exists("#rd-f-bevel_length_m"), drag0 = (await api("POST", "/v1/design/live", {})).body;
    await change("#rd-f-cross_section", "bevelled"); await settle(1500); await into("#rd-f-cross_section");
    const is = async () => { const d = (await api("GET", "/v1/design/state")).body.design, walk = (c) => (c.id === fin ? c : (c.children || []).map(walk).find(Boolean)); return walk(d.rocket); };
    both("T32a DES-03", "bevelled_fin", "the fins can have sharp ground edges", (await is()).cross_section === "bevelled" && !before, { before, drag0: drag0 && drag0.length_m });
    await type("#rd-f-bevel_length_m", "4 mm"); await settle(900); const f = await is();
    both("T32a DES-03", "bevel_length", "how far the edges are ground is a field of its own, only for this section", Math.abs(f.bevel_length_m - 0.004) < 1e-9 && await exists("#rd-f-bevel_length_m"), f.bevel_length_m);
    await shot("bevelled_fins"); await again("fins", show);
  });

  for (const [which, page_, tab_, button, label] of [["hybrid", "hybrid", "Drawings", "#hybrid-use", "This project's hybrid motor"], ["liquid", "liquid", "Feed", "#liquid-use", "This project's liquid engine"]])
    await section(which, "T32a", async () => {
      await open(which);
      const show = async () => { await openTab(page_, tab_, 1200); await into(button); };
      await show(); await again(which, show);
      await click(button); await settle(1500);
      const told = (await toasts()).join(" "); await shot(`${which}_use`); await clearToasts();
      await openTab("motor-library", "Configurations", 1200);
      const listed = await ev((t) => (document.querySelector(".page:not([hidden])").innerText || "").includes(t) || [...document.querySelectorAll(".page:not([hidden]) option, .page:not([hidden]) input")].some((e) => (e.textContent || e.value || "").includes(t)), label);
      const conf = (await state("motor_library")).inputs.configurations[0].stages[0].mounts[0].motor; await shot(`${which}_configuration`);
      both("T32a", `own_${which}_chosen`, "one press puts the project's own engine into the motor configuration", conf === `project:${which}` && told.includes("is in the motor configuration") && listed, { conf, told, listed });
      await openTab("flight", "Summary", 1000); await click(".top-right button", "Run flight").catch(async () => { await solve("flight"); });
      await waitFor(async () => { const r = await (await fetch("/v1/project/module/flight")).json(); return r.status === "solved"; }, null, 120000, 400); await refresh(); await settle(1500);
      const fl = await state("flight"), s = (fl.result.values || {}).summary || {}; await shot(`${which}_flight`);
      both("T32a", `own_${which}_flies`, "the flight is flown with it", fl.status === "solved" && s.apogee_agl_m > 50, { status: fl.status, apogee: s.apogee_agl_m });
      if (which === "liquid") {
        await openTab("liquid", "Feed", 900); await into("#liquid-export-eng"); await click("#liquid-export-eng"); await settle(1200); const t2 = (await toasts()).join(" "); const saved = (await api("POST", "/v1/liquid/export", { kind: "eng" })).body; const txt = fs.readFileSync(saved.path, "utf8"); await clearToasts();
        both("T32a", "liquid_eng_file", "the liquid engine is saved as a motor file", /\.eng/.test(t2) && txt.split("\n").length > 10 && /^\S+ \d/m.test(txt), { t2, head: txt.split("\n").slice(0, 4) }); await shot("liquid_export");
      }
      const inp = (await state(which)).inputs; if (which === "hybrid") inp.grain.length_m *= 1.01; else inp.tanks.burn_time_s *= 1.01;
      await api("POST", "/v1/project/inputs", { module: which, inputs: inp }); await refresh(); await openTab("flight", "Summary", 900);
      const badge = await ev(() => document.querySelector(".page:not([hidden]) .state-badges, .page:not([hidden]) .page-head").innerText); await shot(`${which}_outdated`);
      both("T32a", "engine_changed_flight_outdated", "a change of the engine makes the flight outdated", (await state("flight")).status === "stale" && /stale|outdated|changed/i.test(badge), { badge, status: (await state("flight")).status });
    });

  await section("bench", "T32a FLT-25", async () => {
    await open("flown");
    const show = async () => { await openTab("bench", "Test", 700); await into("#hb-board-flies"); };
    await show(); const off = await text("#hb-board-flies-note");
    await change("#hb-player", "perfect"); await settle(400); await change("#hb-pad", "1"); await settle(400); await change("#hb-board-flies", true); await settle(700); await into("#hb-board-flies");
    const on = (await api("GET", "/v1/bench/state")).body.inputs; await shot("bench_choice");
    both("T32a FLT-25", "bench_loop_choice", "the board can fly the rocket, and the page says what that means", on.board_flies === true && /goes as planned/.test(off) && /opens only when the flight computer says so/.test(await text("#hb-board-flies-note")), { off, on: on.board_flies });
    const go = async () => { await click("#hb-run"); await sleep(1500); await shot("bench_running"); await waitFor(() => !window.__bench.state.running, null, 150000, 300); await ev(() => window.__bench.ended()); await settle(900); await into("#hb-flown"); return ev(() => { const e = document.querySelector("#hb-flown"); return e && { ...e.dataset, text: e.innerText.replace(/\s+/g, " "), opened: [...document.querySelectorAll("#hb-opened li")].map((x) => x.textContent), banner: [...document.querySelectorAll(".page:not([hidden]) .banner")].map((b) => b.innerText).join(" ") }; }); };
    const good = await go(); await shot("bench_result");
    both("T32a FLT-25", "bench_loop_result", "the landing that the board made stands beside the planned one", !!good && good.ballistic === "0" && Number(good.speed) > 0 && good.opened.length >= 1 && /As planned/.test(good.text), good);
    await show(); await change("#hb-player", "wire"); await settle(500); const bad = await go(); await shot("bench_ballistic");
    both("T32a FLT-25", "bench_ballistic_named", "a board that opens nothing: the page says that the rocket came down ballistic", !!bad && bad.ballistic === "1" && /No parachute opened/.test(bad.banner) && Number(bad.speed) > 2 * Number(good.speed), bad);
    await click("#hb-keep"); await settle(900); await again("bench", async () => { await openTab("bench", "Test", 700); await click('#hb-kept [data-act="show"]'); await settle(500); await into("#hb-flown"); });
  });

  await section("plugins", "T32a FLT-16", async () => {
    await open("flown");
    const keep = (await api("GET", "/v1/plugins")).body;
    await api("POST", "/v1/plugins/examples", {}); await api("POST", "/v1/plugins/enable", { on: true });
    const f = (await api("GET", "/v1/plugins")).body.files.find((x) => x.name === "sea_breeze.py"); await api("POST", "/v1/plugins/trust", { name: f.name, sha256: f.sha256 }); await api("POST", "/v1/plugins/flight", { plugins: [{ name: f.name }] });
    await api("POST", "/v1/project/inputs", { module: "mc", inputs: { runs: 10 } }); await refresh(); await openTab("monte-carlo", "Landing", 1000);
    await click(".top-right button", "Run Monte Carlo"); await waitFor(async () => { const r = await (await fetch("/v1/project/module/mc")).json(); return r.status === "solved"; }, null, 240000, 500); await refresh(); await settle(1500);
    const m = await ev(() => { const p = document.querySelector(".page:not([hidden])"); return p.innerText.replace(/\s+/g, " "); }), st = (await state("mc")).status; await shot("mc_plugin");
    both("T32a FLT-16", "mc_plugin_marked", "a Monte Carlo that flew with a plugin says which one", st === "solved" && /modified by plugin sea_breeze\.py/i.test(m), { st, m: m.slice(0, 400) });
    await again("plugins", async () => openTab("monte-carlo", "Landing", 900)); R.notes.push(`plugins on before: ${keep.on}`);
  });

  await section("tank", "T32a HYB-02", async () => {
    await open("nitrous");
    const show = async () => { await openTab("hybrid", "Define", 1000); await into("#hybrid-tank-model"); };
    await show(); const first = (await state("hybrid")).inputs.feed.tank.model || "equilibrium", field0 = await exists("#in-hybrid-tank-diameter");
    await click("#hybrid-tank-model button", "Liquid and vapour apart"); await settle(900); await show();
    const i = (await state("hybrid")).inputs, note = await text("#hybrid-tank-model-note"); await shot("tank_model");
    const own_ = i.feed.tank.model === "liquid_vapour_apart" && i.feed.tank.inner_diameter_m > 0 && await exists("#in-hybrid-tank-diameter") && await exists("#in-hybrid-inj-cd-vapour") && !field0 && first === "equilibrium";
    await type("#in-hybrid-tank-diameter", "150 mm"); await settle(600); await solve("hybrid"); await openTab("hybrid", "Tank", 1200); const t = await text(".page:not([hidden])"); await shot("tank_two_temperatures");
    both("T32a HYB-02", "tank_model_choice", "the tank can have its liquid and its vapour apart, and shows both temperatures", own_ && /published test/.test(note) && /Liquid temperature/.test(t) && /Vapour temperature/.test(t) && Math.abs((await state("hybrid")).inputs.feed.tank.inner_diameter_m - 0.15) < 1e-9, { own_, first, note: note.slice(0, 120) });
    await again("tank", show);
  });

  await section("flow", "T32a CFD-02", async () => {
    await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await api("POST", "/v1/project/settings", { mode: "full" });
    await api("POST", "/v1/project/inputs", { module: "nozzle", inputs: (await api("GET", "/v1/nozzle/defaults")).body.standalone }); await solve("nozzle"); await api("POST", "/v1/cfd/create", {});
    await api("POST", "/v1/project/inputs", { module: "cfd", set: { domain: "nozzle", mesh: "custom", cells: 2000 } }); await refresh();
    const show = async () => { await openTab("flowfield", "Setup", 1500); await into("#in-cfd-model"); };
    await show(); await click("#in-cfd-model button", "Turbulent"); await settle(900); await into("#in-cfd-model");
    const card_ = await text("#card-cfd-solver"), i = (await api("GET", "/v1/cfd/page")).body.inputs; await shot("flow_turbulent");
    await click("#in-cfd-start button", "Sudden"); await settle(700); const sud = (await api("GET", "/v1/cfd/page")).body.inputs; await click("#in-cfd-start button", "Steady"); await settle(500); await click("#in-cfd-model button", "Turbulent"); await settle(900);
    feat("flow_turbulent_choice", sud.start === "sudden" && sud.model === "laminar", { start: sud.start, model: sud.model });
    await openTab("flowfield", "Field", 1200); await click(".top-right button", "Start CFD"); await sleep(1000);
    const ended = await waitFor(() => !window.__rs.shell.pages.get("flowfield").test.run.running(), null, 420000, 500); await settle(1500);
    const c = (await state("cfd")), v = (c.result || {}).values || {}, fields = await ev(() => [...document.querySelectorAll("#cfd-field option")].map((o) => o.textContent)); await shot("flow_result");
    both("T32a CFD-02", "flow_turbulent_choice", "a nozzle can be solved with turbulence, and its eddy viscosity shown", i.model === "turbulent" && /Spalart/.test(card_) && !!ended && c.status === "solved" && v.case.model === "turbulent" && fields.some((x) => /eddy/i.test(x)), { model: i.model, card: card_.slice(0, 200), status: c.status, err: (c.result || {}).error, fields });
    const opt = await ev(() => { const s = document.querySelector("#cfd-field"), o = [...s.options].find((x) => /eddy/i.test(x.textContent)); if (!o) return false; s.value = o.value; s.dispatchEvent(new Event("change", { bubbles: true })); return true; }); await settle(1500); await shot("flow_eddy"); feat("flow_turbulent_choice", opt, "the eddy viscosity can be picked"); await again("flow", async () => { await show(); });
  });

  await section("contrast", "T32a", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t32aSample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setPrefs({ theme: th, accent: "blue" });
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [key, show] of last) {
        await show();
        const c = await ev(() => window.__t32aSample());
        agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(key);
        if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${key}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${key}: ${c.worst_line_where}`; }
        for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: key, ...f });
        if (th === "light" || th === "hc-dark") await shot(`${th}_${key}`);
      }
      R.contrast[th] = agg; log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)} (${agg.worst_line_where})`);
    }
    await setPrefs({ theme: "dark", accent: "blue" });
  });

  /** Another project opened while the picture of a flow is still on its way: no error is shown, and none is hidden in the console (found by T31's page run, T32a). */
  await section("flow_gone", "T32a CFD-02", async () => {
    await api("POST", "/v1/project/new", { name: "Page run", discard: true });
    await api("POST", "/v1/project/inputs", { module: "nozzle", inputs: (await api("GET", "/v1/nozzle/defaults")).body.standalone }); await solve("nozzle"); await api("POST", "/v1/cfd/create", {});
    await api("POST", "/v1/project/inputs", { module: "cfd", set: { domain: "nozzle", mesh: "custom", cells: 2000, max_iterations: 300 } }); await solve("cfd");
    await nav("home"); await page.reload(); await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000); await sleep(1000);
    let held = 0; const hold = async (r) => { held++; const got = await r.fetch(); await sleep(2500); await r.fulfill({ response: got }).catch(() => {}); };
    await page.route(/\/v1\/cfd\/field/, hold); const errors = allErrors.length;
    await nav("flowfield"); await sleep(1200); const there = await ev(() => !!window.__rs.shell.pages.get("flowfield").test.state.page.results);
    await api("POST", "/v1/project/new", { name: "Page run", discard: true }); await refresh(); await sleep(4000); await page.unroute(/\/v1\/cfd\/field/, hold);
    const said = await ev(() => [...document.querySelectorAll(".toast")].map((t) => t.innerText.replace(/\n+/g, " | ")));
    both("T32a CFD-02", "flow_turbulent_choice", "another project can be opened while a flow's picture is loading", held > 0 && there && !said.length && allErrors.length === errors, { held, there, said, errors: allErrors.slice(errors) });
  });

  /** A computer without working graphics (found on GitHub's Intel Mac): the drawing context is there, but lost from the start. The pages say so, and show the rest. */
  await section("no_graphics", "T32a UX-F5", async () => {
    const dead = () => { const real = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (k, o) { const g = real.call(this, k, o); if (k === "webgl2" && g && !g.__dead) { g.__dead = g.getExtension("WEBGL_lose_context"); g.__dead.loseContext(); (window.__lost = window.__lost || []).push(g.__dead); } return g; }; };
    const fresh = async () => { await nav("home"); await page.reload(); await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000); await sleep(1000); };
    await api("POST", "/v1/project/open", { text: fs.readFileSync(path.join(ROOT, "examples", "l1-generic-h.rocketstudio"), "utf8"), filename: "l1-generic-h.rocketstudio", discard: true }); await api("POST", "/v1/project/settings", { mode: "full" }); await solve("flight");
    await fresh(); await ev(dead);
    const words = (id) => ev((id) => window.__rs.shell.pages.get(id).frame.el.innerText.replace(/\s+/g, " "), id);
    await nav("designer"); await tab("designer", "3D view"); await sleep(1200); const view = /The 3-D view needs WebGL 2/.test(await words("designer"));
    await ev(() => window.__lost[0].restoreContext()); await sleep(1200); const back = !/The 3-D view needs WebGL 2/.test(await words("designer"));
    await nav("flight"); await tab("flight", "Replay"); await sleep(2500); const replay = /offers no WebGL 2: the rocket is not drawn/.test(await words("flight"));
    await fresh(); cov("T32a UX-F5", "without working graphics the 3-D view and the replay say so, and the view comes back with the graphics", view && back && replay, { view, back, replay });
  });

  await nav("home");
  cov("T32a", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  R.stray_words = strays.length; R.strays = strays.slice(0, 12);
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.external_requests = ext.length;
  R.external_urls = ext.slice(0, 5);
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/t32a/page.py`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));                                                                             // the code this run belongs to, and the projects with a solved flight and a kept test
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1).split(HOME).join("~").split(APP_NAME).join("<APP_NAME>") + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T32a: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors, ${R.stray_words} stray words, ${R.external_requests} external requests`);
    for (const f of fails) log(`  failed: ${f}`);
    for (const e of R.all_console_errors.slice(0, 10)) log(`  console: ${e.slice(0, 300)}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T32a: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: homeOut(String(e.message || e)).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
