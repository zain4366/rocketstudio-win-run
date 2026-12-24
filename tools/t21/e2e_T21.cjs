#!/usr/bin/env node
// e2e_T21.cjs - T21 page run: Monte Carlo advanced (UX-MC4 sensitivity tornado, ranked table and scatter, MC-04; Latin hypercube
// and correlated inputs, MC-07; the auto-stop and its mark, MC-09; the motor rows and the split by source, MC-06), the throat
// erosion input of the Solid Motor (SOL-12) and the Test Data page's Erosion tab (TST-08, Apply as one undo step); UX-PF1 tab
// switches, contrast in four themes (T18's sampler), the keyboard walk of every new tab and a tornado bar opened from the keyboard,
// 0 console errors and 0 external requests. Playwright over CDP into the installed app's WebView2 window on the laptop (source
// "webview2"), or a local Chromium against the development sidecar in the cloud (source "chrome-cloud", which verify_T21 never
// counts). Writes <out>/ui.json (what verify_T21 P1-P4 read) and screenshots in <out>/ui.
//
// Its inputs (the synthetic static fire on the KNSB example's motor, the throat diameters) come from run_T21.py e2edata
// (<out>/logs/e2e_inputs.json, or --inputs FILE): our synthetic data, nothing measured.
//
// Usage
//   node e2e_T21.cjs --cdp 9333 --out results/T21 --source webview2
//   node e2e_T21.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--quick]
// Exit 0 when the run finished (verify_T21 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T21");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const SOURCE = args.source || "unknown";
const QUICK = !!args.quick;
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// the tabs T21 added to or changed (verify_T21 NEW_TABS)
const NEW_PAGES = { "monte-carlo": ["Landing", "Convergence", "Sensitivity"], solid: ["Define"], "test-data": ["Erosion"] };
const T21_IDS = ["MC-04", "MC-06", "MC-07", "MC-09", "SOL-12", "TST-08", "UX-MC4"];
const RUNS = QUICK ? 400 : 500;          // enough for the split by source (>= 20 runs per regressor, ADR-021 decision 7)
const STOP_CAP = 400;                    // the auto-stop run: a cap above the 200-run minimum
const STOP_BAND = 5;                     // %: a band the 3-DOF flights settle in before the cap (the default 0.5 % needs ~800)
const SENS_N = QUICK ? 16 : 32;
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T21 P3 says "as T18")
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
    inputs: { file: path.basename(INPUTS), code_hash: IN.code_hash, note: IN.note }, runs: {} };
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
  // Nothing on the sheet lies over its neighbour and no panel is shorter than what it holds (a chart was drawn over the tornado's rows
  // in the run of 2026-12-23 while every other assertion passed)
  const layout = () => ev(() => {
    const seen = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden" && !["absolute", "fixed"].includes(getComputedStyle(e).position);
    const name = (e) => e.id ? `#${e.id}` : `${e.tagName.toLowerCase()}.${[...e.classList].join(".")}`;
    const bad = [];
    for (const host of document.querySelectorAll(".sheet, .sheet-stack, .mc-split, .tornado")) {
      if (!seen(host)) continue;
      const kids = [...host.children].filter(seen);
      for (let i = 0; i < kids.length; i += 1) for (let j = i + 1; j < kids.length; j += 1) {
        const a = kids[i].getBoundingClientRect(), b = kids[j].getBoundingClientRect();
        const w = Math.min(a.right, b.right) - Math.max(a.left, b.left), v = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (w > 1 && v > 1) bad.push(`${name(kids[i])} and ${name(kids[j])} overlap by ${Math.round(v)} px`);
      }
    }
    for (const f of document.querySelectorAll(".sheet-figure, .mc-split, .tornado")) {
      if (seen(f) && getComputedStyle(f).overflowY === "visible" && f.scrollHeight > f.clientHeight + 1) bad.push(`${name(f)} holds ${f.scrollHeight - f.clientHeight} px more than its height`);
    }
    // numbers cut off by their own field, and controls that lie outside the input column (both seen on 2026-12-23; ADR-021 decision 17)
    for (const f of document.querySelectorAll("input.num-field")) {
      if (seen(f) && f.scrollWidth > f.clientWidth + 1) bad.push(`${name(f)} shows ${f.clientWidth} px of ${f.scrollWidth}: ${f.value}`);
    }
    for (const col of document.querySelectorAll("aside.input-col")) {
      if (!seen(col)) continue;
      const c = col.getBoundingClientRect();
      for (const e of col.querySelectorAll("button, input, select")) {
        const b = e.getBoundingClientRect();
        if (seen(e) && b.width > 0 && (b.right > c.right + 1 || b.left < c.left - 1)) bad.push(`${e.getAttribute("aria-label") || name(e)} ends at ${Math.round(b.right)} px, the input column at ${Math.round(c.right)}`);
      }
    }
    return bad;
  });
  // an empty value written out as a word (T20's check, from its own page run)
  const words = () => ev(() => {
    const bad = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) {
      const n = w.currentNode, e = n.parentElement;
      if (!e || e.closest("script, style") || !/(^|[^\w-])(null|undefined|NaN|\[object Object\])($|[^\w-])/.test(n.data)) continue;
      if (e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden") bad.push(`${e.id || e.className || e.tagName}: ${n.data.trim().slice(0, 60)}`);
    }
    return bad;
  });
  const shot = async (name, id, sel) => {
    if (sel) { await ev((s) => { const e = document.querySelector(s); if (e) e.scrollIntoView({ block: "center" }); }, sel); await settle(500); }
    const f = `T21_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f);
    const bad = await layout();
    cov(id, `${name}: no panel lies over another or is shorter than what it holds, no number is cut off, no control lies outside the input column`, bad.length === 0, bad);
    const w = await words();
    cov(id, `${name}: no empty value is written out as a word`, w.length === 0, w);
  };
  const text = (sel) => ev((s) => { const e = document.querySelector(s); return e ? e.innerText : null; }, sel);
  const exists = (sel) => ev((s) => !!document.querySelector(s), sel);
  const click = (sel) => ev((s) => { const e = document.querySelector(s); if (!e) return false; e.click(); return true; }, sel);
  const change = (sel, v) => ev(([s, v]) => { const e = document.querySelector(s); if (!e) return false; e.value = v; e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); return true; }, [sel, v]);
  const undo = async () => { await api("POST", "/v1/project/undo", {}); await refresh(); await settle(500); };
  const section = async (name, fn) => { try { await fn(); } catch (e) { log(`  section ${name} crashed: ${e.message}`); R.notes.push(`${name}: ${String(e.message).slice(0, 300)}`); cov("UX-MC4", `section ${name} ran`, false, String(e.message).slice(0, 300)); } };
  // Monte Carlo page helpers (T16's hooks: window.__mc; T21's: window.__mc.advanced)
  const mcState = async () => (await api("GET", "/v1/mc/state")).body || {};
  const mcInputs = async () => (await mcState()).inputs || {};
  const mcPut = async (patch) => { const r = await api("POST", "/v1/mc/inputs", { inputs: { ...(await mcInputs()), ...patch } }); await ev(() => window.__mc.reload()); await settle(600); return r; };
  const finished = (ms = 1800000) => waitFor(() => window.__mc && window.__mc.state.job && window.__mc.state.job.finished && window.__mc.state.st && !window.__mc.state.st.job, null, ms, 500);
  const startRun = async (resume) => {
    const prev = await ev(() => (window.__mc.state.job ? window.__mc.state.job.id : null));
    await ev((r) => { window.__mc.run(r); }, resume);
    await waitFor((p) => window.__mc.state.job && window.__mc.state.job.id && window.__mc.state.job.id !== p, prev, 60000, 150);
  };

  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(2500);
  await api("POST", "/v1/project/settings", { mode: "full" });
  await setTheme("dark");
  await ev(() => window.__rs.prefs.set({ unit_system: "SI" }));

  // ---------------------------------------------------------------- the KNSB example, a 3-DOF flight, the synthetic static fire
  await section("setup", async () => {
    const o = await api("POST", "/v1/examples/open", { id: IN.example });
    const fl = await inputsOf("flight");
    await api("POST", "/v1/project/inputs", { module: "flight", inputs: { ...fl, engine: "3dof", failure: { ...(fl.failure || {}), enabled: false } } });
    await api("POST", "/v1/project/inputs", { module: "test_data", inputs: IN.test_data });
    await refresh();
    const s = await solve("solid");
    const t = await solve("test_data");
    await refresh();
    R.setup = { open: o.status, solid: s.state, test_data: t.state, why: s.error || t.error || t.why };
    if (t.state !== "done") throw new Error(`test data did not solve: ${JSON.stringify(t.error || t.why || t.state).slice(0, 200)}`);
    // apply the calibration to the motor (T20's Apply to design), so the motor rows are the calibrated ones
    await nav("test-data"); await settle(1200);
    await tab("test-data", "Calibration"); await settle(1500);
    await click("#td-apply"); await settle(1500);
    R.setup.calibration_applied = ((await inputsOf("solid")).propellant || {}).burn_rate || null;
  });

  // ---------------------------------------------------------------- TST-08: the Erosion tab, the fit and Apply to motor
  await section("erosion", async () => {
    await nav("test-data"); await settle(800);
    await tab("test-data", "Erosion"); await settle(1200);
    cov("TST-08", "Erosion tab: record, throat before and after, their uncertainty and the transducer's", await exists("#in-td-ero-record") && await exists("#in-td-ero-throat_pre_m")
      && await exists("#in-td-ero-throat_post_m") && await exists("#in-td-ero-diameter_sd_m") && await exists("#in-td-ero-pressure_cal_rel"));
    await ev((e) => { const z = window.__rs.shell.pages.get("test-data").test.tabs.Erosion.setup; Object.assign(z, e); }, IN.erosion);
    await click("#td-ero-save"); await settle(1200);
    const setUp = (await inputsOf("test_data")).erosion;
    const j = await solve("test_data"); await refresh();
    await tab("test-data", "Results"); await tab("test-data", "Erosion"); await settle(1800);
    const v = ((await api("GET", "/v1/testdata/view")).body || {}).values || {};
    const er = v.erosion, p = er && er.parameters && er.parameters[0];
    const expect = (IN.erosion.throat_post_m - IN.erosion.throat_pre_m) / (2 * (er ? er.integral_Pa_s : NaN));
    feat("erosion_fit", j.state === "done" && !!p && p.value > 0 && p.std_error > 0 && p.ci_low < p.value && p.value < p.ci_high && p.level === 0.95
      && Math.abs(p.value - expect) <= 1e-9 * expect && await exists("#td-ero-kpi") && await exists("#td-ero-table"), { job: j.state, p, expect, setUp: !!setUp });
    const rec = (v.uncertainty || []).find((u) => /erosion/i.test(`${u.id} ${u.name || ""}`));
    cov("TST-08", "the erosion coefficient fitted with its standard error and 95 % interval, stored like TST-07 (MC-06 form)", R.features.erosion_fit && !!rec, { rec });
    R.erosion = { value: p && p.value, std_error: p && p.std_error, ci: p && [p.ci_low, p.ci_high], integral_Pa_s: er && er.integral_Pa_s };
    await shot("td_erosion", "TST-08");
    // Apply to motor: one undo step
    const before = await inputsOf("solid");
    const ok = await click("#td-ero-apply"); await settle(1500);
    const after = await inputsOf("solid");
    const te = (after.nozzle || {}).throat_erosion || {};
    await undo();
    const back = await inputsOf("solid");
    feat("erosion_apply_one_undo", ok && te.model === "pressure" && p && te.rate === p.value && JSON.stringify(back) === JSON.stringify(before),
      { ok, te, restored: JSON.stringify(back) === JSON.stringify(before) });
    cov("TST-08", "Apply to motor writes the coefficient into the solid motor's throat erosion as one undo step", R.features.erosion_apply_one_undo);
  });

  // ---------------------------------------------------------------- SOL-12: the throat erosion input of the Solid Motor
  await section("solid", async () => {
    await nav("solid"); await settle(1000);
    await tab("solid", "Define"); await settle(1200);
    const off = await exists("#in-solid-erosion-on") && !(await ev(() => document.getElementById("in-solid-erosion-on").checked));
    await click("#in-solid-erosion-on"); await settle(1200);
    const on = (await inputsOf("solid")).nozzle || {};
    await waitFor(() => !!document.getElementById("in-solid-erosion-rate"), null, 10000);
    await change("#in-solid-erosion-material", "graphite"); await settle(400);
    const rate = R.erosion && R.erosion.value ? R.erosion.value : 1e-10;
    await change("#in-solid-erosion-rate", String(rate)); await settle(1200);
    const nz = (await inputsOf("solid")).nozzle || {};
    feat("erosion_input", off && !!on.throat_erosion && nz.throat_erosion && nz.throat_erosion.rate === rate && nz.throat_erosion.model === "pressure"
      && await exists("#in-solid-erosion-model") && await exists("#in-solid-erosion-fit"), { off, te: nz.throat_erosion });
    const note = await text("#in-solid-erosion-note");
    cov("SOL-12", "Solid Motor: the note under the erosion rate follows the rate just entered", /follow the eroding throat/.test(note || ""), { note });
    const s = await solve("solid"); await refresh();
    const sv = ((await moduleOf("solid")).result || {}).values || {};
    const c = ((sv.nominal || {}).curves) || {};
    const d = c.throat_diameter_m || [];
    cov("SOL-12", "Solid Motor: throat erosion on (material, model, coefficient); the solved throat grows over the burn",
      R.features.erosion_input && s.state === "done" && d.length > 2 && d[d.length - 1] > d[0] && !!((sv.nozzle || {}).throat_erosion), { job: s.state, d0: d[0], d1: d[d.length - 1] });
    await shot("solid_define_erosion", "SOL-12", "#in-solid-erosion-rate");
  });

  // ---------------------------------------------------------------- MC-07, MC-06, MC-04: sampling, correlation, motor rows, sensitivity
  await section("mc_setup", async () => {
    await nav("monte-carlo"); await settle(2000);
    await waitFor(() => window.__mc && window.__mc.state.st, null, 30000);
    await mcPut({ runs: RUNS, auto_stop: null, sensitivity: null, propulsion: null, correlation: null, sampling: null });
    const def = (await mcInputs()).sampling;
    await click('#mc-sampling-mode button[data-value="lhs"]'); await settle(1200);
    const lhs = (await mcInputs()).sampling;
    feat("sampling_lhs_selectable", (def === undefined || def === null || def === "random") && lhs === "lhs" && await exists("#mc-sampling-mode"), { def, lhs });
    // correlation: a matrix that is not positive semi-definite is refused by name; a valid one is stored
    await click("#mc-corr-edit"); await settle(800);
    const info = (await api("GET", "/v1/mc/advanced")).body || {};
    R.mc_info = { correlatable: info.correlatable, motor_rows: (info.motor_rows || []).map((r) => ({ id: r.id, from: r.from, on: r.on, why_off: r.why_off })) };
    const third = (info.correlatable || []).find((x) => !["structure_mass", "structure_cg"].includes(x));
    const ids0 = await ev(() => [...document.querySelectorAll("#mc-corr-editor input[id^='mc-corr-pick-']")].filter((b) => b.checked).map((b) => b.id.slice(13)));
    if (third && ids0.length < 3) { await click(`#mc-corr-pick-${third}`); await settle(500); }
    const ids = await ev(() => [...document.querySelectorAll("#mc-corr-editor input[id^='mc-corr-pick-']")].filter((b) => b.checked).map((b) => b.id.slice(13)));
    for (const [cell, val] of [["#mc-corr-0-1", "0.9"], ["#mc-corr-0-2", "0.9"], ["#mc-corr-1-2", "-0.9"]]) { await change(cell, val); await settle(300); }
    await click("#mc-corr-check"); await settle(1200);
    const err = await text("#mc-corr-error");
    feat("correlation_error_named", ids.length >= 3 && /MC_CORRELATION_NOT_PSD/.test(err || ""), { ids, err });
    cov("MC-07", "a correlation matrix that is not positive semi-definite is refused with its code before anything runs", R.features.correlation_error_named);
    for (const [cell, val] of [["#mc-corr-0-1", "0.6"], ["#mc-corr-0-2", "0"], ["#mc-corr-1-2", "0"]]) { await change(cell, val); await settle(300); }
    await click("#mc-corr-save"); await settle(1500);
    const corr = (await mcInputs()).correlation;
    feat("correlation_matrix", !!corr && corr.ids.length === ids.length && corr.matrix[0][1] === 0.6 && /inputs correlated/.test(await text("#mc-corr-summary") || ""), { corr });
    // motor rows from the Test Data calibration (TST-07) and the erosion fit (TST-08)
    await click("#mc-motor-on"); await settle(1500);
    const prop = (await mcInputs()).propulsion;
    const fromTd = await ev(() => [...document.querySelectorAll(".mc-prow[data-from='test_data']")].map((e) => e.dataset.param));
    feat("motor_rows_from_test_data", !!prop && prop.on !== false && fromTd.length >= 2, { prop, fromTd });
    await shot("mc_inputs", "MC-06", "#mc-motor-rows");
    // sensitivity: N from the Sensitivity tab
    await tab("monte-carlo", "Sensitivity"); await settle(1200);
    await change("#mc-sens-n", String(SENS_N)); await settle(1200);
    const sens = (await mcInputs()).sensitivity;
    R.mc_setup = { sampling: lhs, correlation: corr, propulsion: prop, sensitivity: sens, runs: RUNS };
  });

  await section("mc_run", async () => {
    await tab("monte-carlo", "Sensitivity"); await settle(500);
    const t0 = Date.now();
    await click("#mc-sens-run");
    await waitFor(() => window.__mc.state.job && window.__mc.state.job.id, null, 60000, 200);
    await finished();
    await settle(2500);
    const r = (await mcState()).result || {};
    R.runs.main = { s: Math.round((Date.now() - t0) / 1000), runs_done: r.runs_done, sens: r.sensitivity ? { N: r.sensitivity.N, flights: r.sensitivity.runs_done } : null,
      design: r.mc_design, split: !!r.split, warnings: (r.warnings || []).slice(0, 8) };
    log(`MC run: ${r.runs_done} runs, sensitivity ${R.runs.main.sens ? R.runs.main.sens.flights : "none"} flights, ${R.runs.main.s} s`);
    cov("MC-07", "Latin hypercube selectable (random stays the default) and the run says it used it, with the correlation",
      R.features.sampling_lhs_selectable && R.features.correlation_matrix && r.mc_design && r.mc_design.sampling === "lhs" && !!r.mc_design.correlation, r.mc_design);
    // MC-06: the motor rows flown and the spread split by source
    const rows = ((r.motor_rows || {}).rows || []).map((x) => x.id);
    await tab("monte-carlo", "Landing"); await settle(1500);
    const line = await text("#mc-split .mc-split-line[data-output='apogee_agl_m']");
    feat("source_split_text", !!r.split && /^Apogee \(AGL\) .+ ± .+, of which ± .+ from the motor$/.test((line || "").trim()) && await exists("#mc-split-table"), { line, split: !!r.split });
    const shares = r.split && r.split.apogee_agl_m && r.split.apogee_agl_m.shares;
    const sumShares = shares ? Object.values(shares).reduce((a, b) => a + b, 0) : NaN;
    cov("MC-06", "the motor's calibrated parameters and grain temperature feed the Monte Carlo; the spread is split by source (\"of which ± ... from the motor\")",
      R.features.motor_rows_from_test_data && R.features.source_split_text && rows.length >= 2 && Math.abs(sumShares - 1) < 1e-9, { rows, sumShares });
    // units: the split line follows the unit system
    await ev(() => window.__rs.prefs.set({ unit_system: "Imperial" })); await settle(1500);
    const lineImp = await text("#mc-split .mc-split-line[data-output='apogee_agl_m']");
    await ev(() => window.__rs.prefs.set({ unit_system: "SI" })); await settle(800);
    feat("units", !!line && !!lineImp && line !== lineImp && /\bft\b/.test(lineImp) && /\bm\b/.test(line), { line, lineImp });
    await shot("mc_landing_split", "MC-06");
    // UX-MC4 / MC-04: tornado, ranked table, scatter on click and from the keyboard, Show calculation, credibility
    await tab("monte-carlo", "Sensitivity"); await settle(2000);
    const bars = await ev(() => document.querySelectorAll("#mc-tornado .tornado-row").length);
    const sens = r.sensitivity || {};
    const block = (sens.outputs || {}).apogee_agl_m || {};
    const ciOk = (block.rows || []).length >= 2 && block.rows.every((x) => x.ST_ci[0] <= x.ST_ci[1] && x.S_ci[0] <= x.S_ci[1]);
    // an index lies between 0 and 1: with the outputs centred, 32 base rows give first-order intervals well under 1.5 wide (over 10 before)
    const widest = Math.max(0, ...(block.rows || []).map((x) => x.S_ci[1] - x.S_ci[0]));
    feat("tornado_chart", bars >= 2 && bars === (block.rows || []).length && ciOk, { bars, rows: (block.rows || []).length });
    feat("ranked_table", await exists("#mc-sens-table") && (await ev(() => document.querySelectorAll("#mc-sens-table tbody tr").length)) >= Math.min(bars, 3));
    await click("#mc-tornado-0"); await settle(1200);
    feat("bar_click_scatter", await exists("#mc-scatter-fig canvas") && (await ev(() => document.getElementById("mc-tornado-0").getAttribute("aria-pressed"))) === "true");
    await shot("mc_sensitivity", "UX-MC4");
    await shot("mc_sensitivity_scatter", "UX-MC4", "#mc-scatter-fig");
    await page.focus("#mc-tornado-1"); await page.keyboard.press("Enter"); await settle(1200);
    R.keyboard.tornado_bar_keyboard = bars >= 2 && (await ev(() => { const b = document.getElementById("mc-tornado-1"); return !!b && b.getAttribute("aria-pressed") === "true"; }))
      && await exists("#mc-scatter-fig canvas");
    await click("#mc-sens-top .kpi-calc"); await settle(600);
    feat("show_calculation", /Show calculation/.test(await text(".modal") || "") && /Sobol|S_T|total/i.test(await text(".modal") || ""));
    await page.keyboard.press("Escape"); await settle(300);
    const badge = await page.$("#mc-sens-top .badge-btn, #mc-sens-top button.badge");
    if (badge) { await badge.click(); await settle(600); }
    feat("credibility_popover", await exists(".cred-pop") && /V-MC-01/.test(await text(".cred-pop") || ""));
    await page.keyboard.press("Escape"); await settle(300);
    cov("UX-MC4", "Sensitivity tab: tornado of total and first-order indices with 95 % intervals, ranked table, a bar opens its scatter (click and keyboard)",
      R.features.tornado_chart && R.features.ranked_table && R.features.bar_click_scatter && R.keyboard.tornado_bar_keyboard);
    cov("MC-04", "Sobol indices (Saltelli first order, Jansen total) with bootstrap intervals for apogee and the landing distance",
      ciOk && widest < 1.5 && !!(sens.outputs || {}).landing_distance_m && sens.bootstrap >= 500 && sens.N === SENS_N, { N: sens.N, bootstrap: sens.bootstrap, widest_first_order_interval: widest, sum_S: block.sum_S, outputs: Object.keys(sens.outputs || {}) });
    // the sum card gives its interval and bounds the interactions by the totals: 1 − sum alone read as "half" at N = 32 (2026-12-24)
    const card = { ci: await text("#mc-sens-sum-ci"), inter: await text("#mc-sens-interactions") };
    cov("MC-04", "the sum of the first-order indices is shown with its interval, and the interactions as a bound from the total indices",
      /interval -?[\d.]+ to -?[\d.]+/.test(card.ci || "") && /^Interactions: (at most [\d.]+|below 1) % of the variance$/.test((card.inter || "").trim()),
      { ...card, sum_S: block.sum_S, sum_S_ci: block.sum_S_ci, sum_ST: block.sum_ST, sum_ST_ci: block.sum_ST_ci, interactions_max: block.interactions_max });
    // stale: a changed input dims the result and the Sensitivity says it is stale; undo takes it back
    await mcPut({ seed: ((await mcInputs()).seed || 42) + 1 }); await refresh(); await tab("monte-carlo", "Sensitivity"); await settle(1500);
    const st = (await mcState()).status;
    feat("stale_badge", st === "stale" && /Stale/i.test(await text("#mc-sens") || ""), { st });
    await undo(); await ev(() => window.__mc.reload()); await settle(800);
  });

  // ---------------------------------------------------------------- MC-09: the auto-stop, its editable band and its mark
  await section("mc_autostop", async () => {
    await nav("monte-carlo"); await settle(1000);
    await mcPut({ runs: STOP_CAP, sensitivity: null, sampling: null });
    await click("#mc-autostop-on"); await settle(1500);
    const on = (await mcInputs()).auto_stop;
    await waitFor(() => !!document.getElementById("mc-autostop-band"), null, 10000);
    await change("#mc-autostop-band", String(STOP_BAND)); await settle(1500);
    const as = (await mcInputs()).auto_stop;
    feat("autostop_band_editable", !!on && on.on !== false && !!as && Math.abs(as.band - STOP_BAND / 100) < 1e-12, { on, as });
    const t0 = Date.now();
    await startRun(false);
    await finished();
    await settle(2500);
    const r = (await mcState()).result || {};
    const a = r.autostop || {};
    R.runs.autostop = { s: Math.round((Date.now() - t0) / 1000), autostop: a, stop: (r.convergence || {}).stop, runs_done: r.runs_done };
    await tab("monte-carlo", "Convergence"); await settle(1500);
    const mark = await text("#mc-conv-stop");
    feat("convergence_stop_mark", a.stopped === true && a.k >= 200 && a.k <= STOP_CAP && !!(r.convergence || {}).stop && new RegExp(`at ${a.k} runs`).test(mark || ""), { a, mark });
    await shot("mc_convergence_stop", "MC-09");
    cov("MC-09", "auto-stop: the band editable, the run stops when the mean and σ of apogee and landing distance stay within it over 100 runs (>= 200), the stop marked",
      R.features.autostop_band_editable && R.features.convergence_stop_mark, a);
    // leave the page as a user would find it: auto-stop off, motor rows and sensitivity as set
    await click("#mc-autostop-on"); await settle(800);
  });

  // ---------------------------------------------------------------- UX-PF1 on every new tab
  await section("switch", async () => {
    const later = QUICK ? 5 : 8, many = QUICK ? 10 : 40;                        // 40 visits of Convergence: it slowed down with every visit until 2026-12-24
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
      if (tabs.includes("Convergence")) {
        const ms = R.page_switch[`${pid}/Convergence`].later_ms;
        while (ms.length < many) { await tab(pid, "Landing"); await sleep(120); ms.push(await tab(pid, "Convergence")); await sleep(120); }
        const mid = (a) => [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)];
        const k = Math.floor(many / 4), early = mid(ms.slice(0, k)), late = mid(ms.slice(-k));
        cov("UX-MC4", `Convergence opens as fast after ${many} visits as at first`, late <= 1.5 * early + 15, { early_ms: early, late_ms: late });
      }
    }
  });

  // ---------------------------------------------------------------- contrast in four themes, keyboard walk
  await section("contrast", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t21Sample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setTheme(th);
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
        await nav(pid); await settle(600);
        for (const t of tabs) {
          await tab(pid, t); await settle(QUICK ? 300 : 700);
          const c = await ev(() => window.__t21Sample());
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

  await section("keyboard", async () => {
    for (const [pid, tabs] of Object.entries(NEW_PAGES)) {
      await nav(pid); await settle(600);
      for (const t of tabs) {
        await tab(pid, t); await settle(600);
        // reached = the element, or one with the same stable key (tag, id, aria-label, text): the Solid Motor's section drawing is
        // redrawn when a segment card takes focus (T8: the selected segment is highlighted), so its parts are new elements each lap
        await ev(() => { window.__t21seen = new Set(); window.__t21keys = new Set();
          window.__t21key = (e) => `${e.tagName}|${e.id || ""}|${e.getAttribute("aria-label") || ""}|${(e.textContent || "").trim().slice(0, 40)}`;
          (document.querySelector("[role=tablist] [role=tab][aria-selected=true]") || document.body).focus(); });
        const N = 500;
        for (let i = 0; i < N; i++) {
          await page.keyboard.press("Tab");
          if (i % 25 === 24) await sleep(10);
          await ev(() => { const a = document.activeElement; if (a) { window.__t21seen.add(a); window.__t21keys.add(window.__t21key(a)); } });
        }
        const counts = await ev(() => {
          const page = document.querySelector(".page:not([hidden])") || document.body;
          const sheet = page.querySelector(".sheet:not([hidden])");
          const region = [page.querySelector(".inputs-stack"), sheet].filter(Boolean);
          const sel = "a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";
          const vis = (e) => { const b = e.getBoundingClientRect(); const cs = getComputedStyle(e); return b.width > 0 && b.height > 0 && cs.visibility !== "hidden" && !e.closest("[hidden]"); };
          const all = region.flatMap((r) => [...r.querySelectorAll(sel)]).filter(vis).filter((e) => e.tabIndex >= 0 && !(e.tagName === "INPUT" && e.type === "file" && e.hidden));
          const missed = all.filter((e) => !window.__t21seen.has(e) && !window.__t21keys.has(window.__t21key(e)));
          return { focusable: all.length, reached: all.length - missed.length, missed: missed.slice(0, 5).map((e) => `${e.tagName.toLowerCase()}#${e.id}.${String(e.getAttribute("class") || "").split(" ")[0]} ${e.getAttribute("aria-label") || ""}`) };
        });
        R.keyboard.tabs[`${pid}/${t}`] = counts;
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
  for (const id of T21_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T21.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T21: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T21: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: String(e.message || e).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
