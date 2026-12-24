#!/usr/bin/env node
// e2e_T21a.cjs - T21a page run on the Solid Motor page: a second propellant added, edited, chosen in a segment, refused removal while in use and
// removed (UX-SM7); the shares by segment on Review (UX-SM8); fronts per propellant on Burnback; core Mach number, port-to-throat ratio and mass flux on Port
// flow (UX-SM9) with the alert at its three levels, its link to the limits and the limits' effect; a result from before T21a; undo; units; a motor of one
// propellant, which shows none of the new choices. Then tab switches (UX-PF1), contrast in four themes (T18's sampler), a keyboard walk of the four tabs,
// 0 console errors and 0 external requests. Playwright over CDP into the installed app's WebView2 window ("webview2", "github-windows-webview2"), or
// Chromium against the development sidecar in the cloud ("chrome-cloud"; ADR-026 decision 1 counts it). Writes <out>/ui.json (verify_T21a P3 to P6) and <out>/ui/*.png.
// Its inputs come from run_T21a.py e2edata (<out>/logs/e2e_inputs.json).
//
//   node e2e_T21a.cjs --cdp 9333 --out results/T21a --source github-windows-webview2
//   node e2e_T21a.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// Exit 0 when the run finished (verify_T21a judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T21a");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
const TABS = ["Define", "Review", "Burnback", "Port flow"];                  // verify_T21a TABS
const IDS = ["UX-SM7", "UX-SM8", "UX-SM9", "SOL-14", "SOL-15", "SET-09"];
const LATER = 6;                                                            // visits of each tab after the first (UX-PF1)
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T21a P5 says "as T18")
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
  const R = { source: SOURCE, date: new Date().toISOString(), ids: {}, features: {}, page_switch: {}, contrast: {}, keyboard: { tabs: {} }, screenshots: [], notes: [], inputs: { file: path.basename(INPUTS), code_hash: IN.code_hash, note: IN.note } };
  const brief = (d) => (d === undefined ? "" : JSON.stringify(d).slice(0, 400));
  const cov = (id, name, ok, detail) => { (R.ids[id] = R.ids[id] || []).push({ name, ok: !!ok, ...(detail !== undefined ? { detail } : {}) }); if (!ok) log(`  FAILED ${id}: ${name}`, brief(detail)); };
  const feat = (k, ok, detail) => { R.features[k] = (R.features[k] === undefined ? true : R.features[k]) && !!ok; if (!ok) log(`  FEATURE ${k} failed`, brief(detail)); };
  const ev = (fn, arg, ms = 120000) => { let t; return Promise.race([page.evaluate(fn, arg).finally(() => clearTimeout(t)), new Promise((_, rej) => { t = setTimeout(() => rej(new Error("page call timed out")), ms); })]); };
  const allErrors = [], requests = [];
  page.on("console", (m) => { if (m.type() === "error") allErrors.push(m.text()); });
  page.on("pageerror", (e) => allErrors.push(`pageerror: ${e.message}`));
  page.on("request", (r) => requests.push(r.url()));
  const api = (method, p, body) => ev(async ([m, pp, b]) => { const r = await fetch(pp, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) }); return { status: r.status, body: await r.json().catch(() => null) }; }, [method, p, body]);
  const get = async (p) => (await api("GET", p)).body || {};
  const refresh = () => ev(() => window.__rs.project.refresh());
  const waitFor = async (fn, arg, ms = 30000, step = 100) => { const end = Date.now() + ms; while (Date.now() < end) { let v = null; try { v = await ev(fn, arg); } catch (_) { v = null; } if (v) return v; await sleep(step); } return null; };
  const settle = async (ms = 400) => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(ms); };
  const setTheme = async (th) => { await ev((t) => window.__rs.prefs.set({ theme: t }), th); await sleep(300); };
  const nav = async (id) => ev(async (id) => { const t0 = performance.now(); const shown = new Promise((r) => addEventListener("rs:pageshown", (e) => r(e.detail && e.detail.ms), { once: true }));
    location.hash = `#/${id}`; const m = await Promise.race([shown, new Promise((r) => setTimeout(() => r(null), 4000))]); return m == null ? performance.now() - t0 : m; }, id);
  const tab = async (name) => ev(async (name) => { const pg = window.__rs.shell.pages.get("solid"); const i = [...pg.frame.tabsEl.children].findIndex((b) => b.textContent === name);
    const t0 = performance.now(); pg.frame.setTab(i); await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t0; }, name);
  const inputs = async () => (await get("/v1/project/module/solid")).inputs || {};
  const text = (sel) => ev((s) => { const e = document.querySelector(s); return e ? e.innerText : null; }, sel);
  const exists = (sel) => ev((s) => !!document.querySelector(s), sel);
  const shown = (sel) => ev((s) => { const e = document.querySelector(s); return !!e && e.getClientRects().length > 0; }, sel);
  const rows = (sel) => ev((s) => [...document.querySelectorAll(`${s} tbody tr`)].map((r) => [...r.children].map((c) => c.textContent.trim())).filter((r) => r.length > 2), sel);
  /** Labels and numbers of a plot, from the plot itself. */
  const series = (id) => ev((id) => { const p = document.getElementById(id); const t = p && p.querySelectorAll(".u-legend .u-label"); return t ? [...t].map((x) => x.textContent) : null; }, id);
  const press = async (sel) => { const e = await page.$(sel); if (!e) return false; await e.scrollIntoViewIfNeeded(); await e.click(); return true; };
  /** Simulate with the page's own button and wait until the page shows the result. */
  const simulate = async () => {
    await refresh(); await settle(200);
    await ev(() => window.__rs.shell.pages.get("solid").primary.run());
    const ok = await waitFor(async () => { const m = (await (await fetch("/v1/project/status")).json()).modules.solid; return m && ["solved", "failed"].includes(m.status) ? m.status : null; }, null, 60000, 200);
    await refresh(); await settle(500);
    return ok;
  };
  const put = async (m) => { const r = await api("POST", "/v1/project/inputs", { module: "solid", inputs: m }); await refresh(); await settle(300); return r.status; };
  const combo = async (sel, word) => { await page.click(sel); await page.keyboard.press("Control+A"); await page.keyboard.type(word); await sleep(150); await page.keyboard.press("Enter"); await settle(700); };
  // Nothing on the sheet lies over its neighbour and no panel is shorter than what it holds (a chart was drawn over the tornado's rows
  // in the run of 2026-12-23 while every other assertion passed)
  const layout = () => ev(() => {
    const seen = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden" && !["absolute", "fixed"].includes(getComputedStyle(e).position);
    const name = (e) => e.id ? `#${e.id}` : `${e.tagName.toLowerCase()}.${[...e.classList].join(".")}`;
    const bad = [];
    for (const host of document.querySelectorAll(".sheet, .sheet-stack, .sheet-cards")) {
      if (!seen(host)) continue;
      const kids = [...host.children].filter(seen);
      for (let i = 0; i < kids.length; i += 1) for (let j = i + 1; j < kids.length; j += 1) {
        const a = kids[i].getBoundingClientRect(), b = kids[j].getBoundingClientRect();
        const w = Math.min(a.right, b.right) - Math.max(a.left, b.left), v = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (w > 1 && v > 1) bad.push(`${name(kids[i])} and ${name(kids[j])} overlap by ${Math.round(v)} px`);
      }
    }
    for (const f of document.querySelectorAll(".sheet-figure, .mini-card")) {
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
    if (sel) { await ev((s) => { const e = document.querySelector(s); if (e) e.scrollIntoView({ block: "center" }); }, sel); await settle(400); }
    const f = `T21a_${name}.png`;
    await page.screenshot({ path: path.join(OUT, "ui", f) });
    R.screenshots.push(f);
    const bad = await layout();
    cov(id, `${name}: no panel lies over another or is shorter than what it holds, no number is cut off, no control lies outside the input column`, bad.length === 0, bad);
    const w = await words();
    cov(id, `${name}: no empty value is written out as a word`, w.length === 0, w);
  };
  const section = async (name, id, fn) => { const t = Date.now(); try { await fn(); } catch (e) { cov(id, `section ${name} ran`, false, String(e.message).slice(0, 300)); } log(`${name}: ${((Date.now() - t) / 1000).toFixed(1)} s`); };

  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(1500);
  await api("POST", "/v1/project/settings", { mode: "full" });
  await setTheme("dark");
  await ev(() => window.__rs.prefs.set({ unit_system: "SI" }));

  // ---------------------------------------------------------------- a motor of one propellant shows no choice
  await section("one propellant", "UX-SM7", async () => {
    const o = await api("POST", "/v1/examples/open", { id: IN.example });
    await refresh(); await nav("solid"); await tab("Define"); await settle(1000);
    const text0 = JSON.stringify(await inputs());
    const define = !(await exists("[id^='in-seg-'][id$='-propellant']")) && !(await exists(".prop-legend")) && !(await exists(".propellant-card")) && await exists("#solid-add-propellant");
    const st = await simulate();
    await tab("Review"); await settle(1200);
    feat("single_motor_unchanged", o.status === 200 && define && st === "solved" && !(await shown("#solid-by-segment")) && !/more_propellants|propellant_key/.test(text0), { define, st });
    cov("UX-SM7", "a motor of one propellant shows no choice on its segments and no table of shares", R.features.single_motor_unchanged);
  });

  // ---------------------------------------------------------------- UX-SM7: add, edit, choose, keep while in use, remove, undo
  let doc0 = "";
  await section("propellants", "UX-SM7", async () => {
    await tab("Define"); await settle(500);
    doc0 = JSON.stringify(await inputs());
    await press("#solid-add-propellant"); await settle(800);
    let m = await inputs();
    feat("propellant_added", (m.more_propellants || []).length === 1 && m.more_propellants[0].key === "p2" && await exists("#card-solid-propellant-p2") && await exists("#in-seg-1-propellant"), m.more_propellants);
    await combo("#in-solid-prop-p2", "KNDX");
    await page.fill("#in-solid-prop-p2-name", "Dextrose batch"); await page.keyboard.press("Tab"); await settle(700);
    m = await inputs();
    const p = (m.more_propellants || [])[0] || {};
    feat("propellant_edited", p.library_id === "KNDX" && p.name === "Dextrose batch" && /KNDX/.test((p.burn_rate || {}).library_id || "") && /Dextrose batch/.test(await text("#card-solid-propellant-p2") || ""), p);
    await page.selectOption("#in-seg-1-propellant", "p2"); await settle(800);
    m = await inputs();
    const key = await text(".prop-legend");
    feat("segment_propellant_chosen", m.segments[1].propellant_key === "p2" && !m.segments[0].propellant_key && /KNSB: segments 1, 3, 4/.test(key || "") && /Dextrose batch: segment 2/.test(key || ""), { key });
    await page.hover(".sec-seg[data-segment='1']"); await settle(300);
    cov("UX-SM7", "the motor section colours the segments by propellant and names it under the pointer", /Propellant Dextrose batch/.test(await text(".section-readout") || ""), await text(".section-readout"));
    await shot("define_two_propellants", "UX-SM7", "#card-solid-propellant-p2");
    await ev(() => document.getElementById("in-solid-prop-p2-remove").click()); await settle(500);
    feat("propellant_in_use_not_removable", ((await inputs()).more_propellants || []).length === 1 && /Give segment 2 another propellant first/.test(await text("#card-solid-propellant-p2") || ""));
    // a third one, unused, can go
    await press("#solid-add-propellant"); await settle(700);
    const three = ((await inputs()).more_propellants || []).map((x) => x.key);
    await press("#in-solid-prop-p3-remove"); await settle(700);
    feat("propellant_removed", three.join() === "p2,p3" && ((await inputs()).more_propellants || []).map((x) => x.key).join() === "p2" && !(await exists("#card-solid-propellant-p3")), { three });
    cov("UX-SM7", "a propellant is added, named, edited, chosen in one segment, kept while that segment uses it, and removed when none does",
      ["propellant_added", "propellant_edited", "segment_propellant_chosen", "propellant_in_use_not_removable", "propellant_removed"].every((k) => R.features[k]));
  });

  // ---------------------------------------------------------------- SOL-14, UX-SM8: the mixed motor solved, its shares
  await section("shares", "UX-SM8", async () => {
    const st = await simulate();
    const v = (((await get("/v1/project/module/solid")).result || {}).values) || {};
    const by = v.by_segment || {};
    feat("mixed_solved", st === "solved" && by.mixed === true && by.propellants.length === 2, { st, n: (by.propellants || []).length });
    const sum = (by.segments || []).reduce((a, s) => a + s.impulse_fraction, 0);
    cov("SOL-14", "the segments' shares of the impulse add up to the motor's and the other propellant burns out at another time", Math.abs(sum - 1) < 1e-9 && Math.abs(by.segments[1].t_burnout_s - by.segments[0].t_burnout_s) > 0.02,
      { sum, burnout: (by.segments || []).map((s) => s.t_burnout_s) });
    await tab("Review"); await waitFor(() => document.querySelectorAll("#solid-segments-table tbody tr").length > 3 && document.querySelector("#solid-plot-seg-kn .u-legend"), null, 15000); await settle(800);
    const t = (await rows("#solid-segments-table")).filter((r) => /^[1-4]$/.test(r[0]));
    feat("shares_table", t.length === 4 && t[1][1] === "Dextrose batch" && t[0][1] === "KNSB" && /kg/.test(t[0][2]) && /N·s/.test(t[0][4]), t);
    const pc = await series("solid-plot-seg-pc"), kn = await series("solid-plot-seg-kn");
    feat("pressure_by_segment", !!pc && pc.length === 5 && /Segment 2 \(Dextrose batch\)/.test(pc.join()), pc);
    feat("kn_by_segment", !!kn && kn.length === 5 && /Segment 4 \(KNSB\)/.test(kn.join()), kn);
    cov("UX-SM8", "Review shows each segment's share of mass and impulse, and its pressure and Kn against time", R.features.shares_table && R.features.pressure_by_segment && R.features.kn_by_segment);
    await shot("review_shares", "UX-SM8", "#solid-by-segment");
    await tab("Burnback"); await settle(900);
    const picks = await ev(() => [...document.querySelectorAll(".burnback-pick button")].map((b) => b.textContent));
    const bb = await get("/v1/solid/burnback");
    const ends = (bb.sets || []).map((s) => s.levels[s.levels.length - 1].t_s);
    feat("burnback_by_propellant", picks.length === 2 && /KNSB/.test(picks[0]) && /Dextrose batch/.test(picks[1]) && ends.length === 2 && Math.abs(ends[0] - ends[1]) > 0.02, { picks, ends });
    cov("SOL-14", "Burnback shows the fronts of each propellant with their own times", R.features.burnback_by_propellant);
    await ev(() => { document.querySelectorAll(".burnback-pick button")[1].click(); }); await settle(400);
    await ev(() => window.__rs.shell.pages.get("solid").test.burnback.setLevel(20)); await settle(300);
    await shot("burnback_two_propellants", "SOL-14");
    await tab("Port flow"); await waitFor(() => document.querySelector("#solid-plot-mass-flux .u-legend"), null, 15000); await settle(800);
    const has = async (id) => { const s = await series(id); return !!s && s.length === 5; };
    feat("port_flow_mach", await has("solid-plot-core-mach")); feat("port_flow_area_ratio", await has("solid-plot-port-ratio")); feat("port_flow_mass_flux", await has("solid-plot-mass-flux"));
    cov("UX-SM9", "Port flow shows core Mach number, port-to-throat ratio and mass flux of every segment against time", R.features.port_flow_mach && R.features.port_flow_area_ratio && R.features.port_flow_mass_flux);
    await shot("port_flow", "UX-SM9");
    // units: the burnout times stay, masses and pressures follow the unit system
    const kg = (await rows("#solid-segments-table"))[1];
    await ev(() => window.__rs.prefs.set({ unit_system: "Imperial" })); await tab("Review"); await settle(1800);
    const lb = (await rows("#solid-segments-table")).filter((r) => /^[1-4]$/.test(r[0]))[0], ax = await text("#solid-plot-seg-pc");
    await ev(() => window.__rs.prefs.set({ unit_system: "SI" })); await settle(1000);
    feat("units", !!lb && /lb/.test(lb[2]) && !!kg, { lb, kg, ax: (ax || "").slice(0, 60) });
    cov("UX-SM8", "the table of shares follows the unit system", R.features.units);
    // undo: back to the motor of one propellant, step by step
    let n = 0;
    while (n < 12 && JSON.stringify(await inputs()) !== doc0) { await api("POST", "/v1/project/undo", {}); n += 1; }
    await refresh(); await tab("Define"); await settle(700);
    feat("undo", JSON.stringify(await inputs()) === doc0 && !(await exists(".propellant-card")), { steps: n });
    cov("UX-SM7", "undo takes every step back to the motor of one propellant", R.features.undo, { steps: n });
  });

  // ---------------------------------------------------------------- SOL-15, SET-09: the alert at its levels, the limits
  await section("alert", "SOL-15", async () => {
    for (const lv of ["none", "caution", "strong"]) {
      await put(IN.levels[lv]);
      const st = await simulate();
      await tab("Port flow"); await waitFor((lv) => (document.getElementById("solid-portflow-alert") || { dataset: {} }).dataset.level === lv, lv, 8000); await settle(800);
      const card = await ev(() => { const c = document.getElementById("solid-portflow-alert"); return c && { level: c.dataset.level, text: c.innerText }; });
      feat(`alert_${lv}`, st === "solved" && !!card && card.level === lv && /segment 3/.test(card.text) && /Rogers/.test(card.text) && /Guidance, not a rule/.test(card.text) && (lv === "none" || /What helps/.test(card.text)), { st, card });
      if (lv !== "none") await shot(`alert_${lv}`, "SOL-15");
    }
    cov("SOL-15", "the alert is quiet, cautions or warns strongly at the cited limits, names the segment and says that it is guidance", ["none", "caution", "strong"].every((k) => R.features[`alert_${k}`]));
    await tab("Review"); await settle(1200);
    const rv = await ev(() => { const c = document.getElementById("solid-core-mach-card"); return c && { level: c.dataset.level, text: c.innerText }; });
    feat("alert_on_review", !!rv && rv.level === "strong" && /0\.7/.test(rv.text) && /warning/.test(await text(".state-badges") || ""), rv);
    await shot("review_alert", "SOL-15", "#solid-core-mach-card");
    await press("#solid-core-mach-card-open"); await settle(700);
    cov("SOL-15", "the card on Review opens Port flow", await shown("#solid-portflow-alert"));
    await press("#solid-portflow-alert-limits"); await settle(1200);
    feat("limit_link", (await ev(() => location.hash)) === "#/settings" && await shown("#set-lim-core_mach-warn_above") && await shown("#set-lim-core_mach-strong_above"));
    await shot("limits", "SET-09");
    await page.fill("#set-lim-core_mach-strong_above", "0.95"); await page.keyboard.press("Tab"); await settle(700);
    await page.fill("#set-lim-core_mach-warn_above", "0.9"); await page.keyboard.press("Tab"); await settle(700);
    const lim = await get("/v1/safety/limits");
    await nav("solid"); await tab("Port flow"); await settle(1500);
    const after = await ev(() => { const c = document.getElementById("solid-portflow-alert"); return c && { level: c.dataset.level, text: c.innerText }; });
    const state = (await get("/v1/project/status")).modules.solid.status;
    feat("limit_edited_follows", lim.stored && lim.stored.core_mach && lim.stored.core_mach.warn_above === 0.9 && !!after && after.level === "none" && /0\.9/.test(after.text) && state === "solved", { stored: lim.stored, after, state });
    cov("SET-09", "both limits are edited in Settings > Safety checks, the page follows and the result stays current", R.features.limit_link && R.features.limit_edited_follows);
    await api("POST", "/v1/safety/limits", { reset: true });
  });

  // ---------------------------------------------------------------- a result from before T21a
  await section("old result", "SOL-15", async () => {
    const o = await api("POST", "/v1/project/open", { path: IN.old_project, discard: true });
    await refresh(); await nav("solid"); await tab("Port flow"); await settle(1200);
    const t = await text("#solid-portflow-alert");
    await tab("Review"); await settle(1200);
    feat("old_result_named", o.status === 200 && /Simulate again to see it/.test(t || "") && /Total impulse/i.test(await text("#solid-kpi-total_impulse") || "") && /N·s/.test(await text("#solid-kpi-total_impulse") || ""), { status: o.status, t });
    cov("SOL-15", "a result saved before T21a opens and says that a new run shows the core Mach number", R.features.old_result_named);
    await tab("Port flow"); await settle(500); await shot("old_result", "SOL-15");
  });

  // ---------------------------------------------------------------- the mixed motor again: tab switches, contrast, keyboard
  await api("POST", "/v1/examples/open", { id: IN.example, discard: true });
  const mixed = await inputs();
  mixed.more_propellants = [{ ...JSON.parse(JSON.stringify(mixed.propellant)), key: "p2", name: "KNDX", library_id: "KNDX", burn_rate: { library_id: "KNDX (Nakka)" } }];
  mixed.segments[1].propellant_key = "p2";
  await put(mixed); await nav("solid"); await simulate();
  for (const t of TABS) { await tab(t); await settle(900); }

  await section("tab switches", "UX-SM9", async () => {
    await nav("home"); await settle(300);
    const first = await nav("solid");
    for (const [i, t] of TABS.entries()) { await sleep(120); const ms = await tab(t); R.page_switch[`solid/${t}`] = { first_ms: i === 0 ? Math.max(first || 0, ms) : ms, later_ms: [] }; }
    for (let k = 0; k < LATER; k++) for (const t of TABS) { await sleep(120); R.page_switch[`solid/${t}`].later_ms.push(await tab(t)); }
  });

  await section("contrast", "UX-SM9", async () => {
    await ev(`(() => { ${samplerSource()}\n window.__t21aSample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setTheme(th);
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const t of TABS) {
        await tab(t); await settle(500);
        const c = await ev(() => window.__t21aSample());
        agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(`solid/${t}`);
        if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${t}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${t}: ${c.worst_line_where}`; }
        for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: t, ...f });
      }
      R.contrast[th] = agg;
      log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)} (${agg.worst_line_where})`);
    }
    await setTheme("dark");
  });

  await section("keyboard", "UX-SM7", async () => {
    for (const t of TABS) {
      await tab(t); await settle(500);
      // reached = the element, or one with the same stable key (tag, id, aria-label, text): the motor section is drawn again when a segment card takes the focus
      await ev(() => { window.__seen = new Set(); window.__keys = new Set();
        window.__key = (e) => `${e.tagName}|${e.id || ""}|${e.getAttribute("aria-label") || ""}|${(e.textContent || "").trim().slice(0, 40)}`;
        window.__start = document.querySelector("[role=tablist] [role=tab][aria-selected=true]") || document.body; window.__start.focus(); });
      for (let i = 0; i < 600; i++) {
        await page.keyboard.press("Tab");
        const round = await ev(() => { const a = document.activeElement; if (a) { window.__seen.add(a); window.__keys.add(window.__key(a)); } return a === window.__start; });
        if (round) break;                                                 // once around the whole window
      }
      const counts = await ev(() => {
        const pg = document.querySelector(".page:not([hidden])") || document.body;
        const region = [pg.querySelector(".inputs-stack"), pg.querySelector(".sheet:not([hidden])")].filter(Boolean);
        const sel = "a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";
        const vis = (e) => { const b = e.getBoundingClientRect(); const cs = getComputedStyle(e); return b.width > 0 && b.height > 0 && cs.visibility !== "hidden" && !e.closest("[hidden]"); };
        const all = region.flatMap((r) => [...r.querySelectorAll(sel)]).filter(vis).filter((e) => e.tabIndex >= 0);
        const missed = all.filter((e) => !window.__seen.has(e) && !window.__keys.has(window.__key(e)));
        return { focusable: all.length, reached: all.length - missed.length, missed: missed.slice(0, 5).map((e) => `${e.tagName.toLowerCase()}#${e.id}.${String(e.getAttribute("class") || "").split(" ")[0]} ${e.getAttribute("aria-label") || ""}`) };
      });
      R.keyboard.tabs[`solid/${t}`] = counts;
      if (counts.reached !== counts.focusable) log(`  keyboard ${t}: ${counts.reached} of ${counts.focusable}; missed ${counts.missed.join(", ")}`);
    }
  });

  await nav("home");
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.external_requests = ext.length;
  R.external_urls = ext.slice(0, 5);
  for (const id of IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1).split(HOME && HOME.length > 3 ? HOME : "\u0000").join("~") + "\n");
    const bad = Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k);
    log(`page run finished: ${Object.keys(R.features).length} features, failed: ${bad.join(", ") || "none"}; ${R.console_errors} console errors, ${R.external_requests} external requests`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    log("page run could not finish:", String(e.stack || e).slice(0, 1500));
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
