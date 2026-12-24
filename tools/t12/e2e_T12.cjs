#!/usr/bin/env node
// e2e_T12.cjs - T12 end-to-end run of the Aerodynamics page (UI_SPEC 5.10; UX-AE1..AE3; verify_T12 U1).
// Playwright over CDP into the installed app's WebView2 window on the laptop (source "webview2"), or a local
// Chrome against the development sidecar in the cloud (source "chrome-cloud", which verify_T12 never counts).
// The rocket is our own (tools/t12/sample_rocket.json), never an OpenRocket example file.
//
// Usage
//   node e2e_T12.cjs --cdp 9333 --out results/T12 --source webview2
//   node e2e_T12.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// Writes <out>/ui/e2e.json and 6 screenshots (Components, Sweep, Drag breakdown x Dark, Light at 1536x864).
// Exit 0 when the run finished (verify_T12 judges), 2 when it could not run.
"use strict";
const fs = require("fs");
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
const OUT = path.resolve(args.out || "results/T12");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HOME = require("os").homedir();
const homeOut = (x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~") : x);
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a.map(homeOut));
const FIX = JSON.parse(fs.readFileSync(path.join(__dirname, "sample_rocket.json"), "utf8"));
const EXPECTED = /409 \(Conflict|422 \(Unprocessable/;     // the refused source change is a request this run makes on purpose

function loadPlaywright() {
  const tries = [process.env.PLAYWRIGHT_CORE, "playwright-core", "playwright"].filter(Boolean);
  for (const t of tries) {
    try { const m = require(t); if (m.chromium) return m; } catch (_) { /* next */ }
  }
  throw new Error(`playwright-core not found (tried ${tries.join(", ")}); set PLAYWRIGHT_CORE`);
}

async function getPage(pw) {
  const { chromium } = pw;
  if (args.cdp) {
    const endpoint = `http://127.0.0.1:${args.cdp}`;
    let browser = null;
    for (let k = 0; k < 60 && !browser; k++) {
      try { browser = await chromium.connectOverCDP(endpoint, { timeout: 5000 }); } catch (_) { await sleep(1000); }
    }
    if (!browser) throw new Error(`no CDP endpoint at ${endpoint}`);
    for (let k = 0; k < 120; k++) {
      for (const ctx of browser.contexts()) {
        for (const p of ctx.pages()) {
          const u = p.url();
          if (/^http:\/\/127\.0\.0\.1:\d+\//.test(u) && !u.includes("/auth")) return { page: p, close: async () => { /* leave the app running */ } };
        }
      }
      await sleep(500);
    }
    throw new Error("the app window never reached the sidecar page");
  }
  const browser = await chromium.launch({ executablePath: args.chrome, headless: true,
    args: ["--no-sandbox", "--disable-background-networking", "--disable-component-update", "--no-first-run"] });
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  await page.goto(args.url);
  return { page, close: () => browser.close() };
}

async function run(page) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, date: new Date().toISOString(), screenshots: [], coverage: {}, perf: {}, notes: [] };
  const cov = (id, name, ok, detail) => {
    (R.coverage[id] = R.coverage[id] || []).push({ name, ok: !!ok, ...(detail !== undefined ? { detail } : {}) });
    if (!ok) log(`  FAILED ${id}: ${name}`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 300));
  };
  const ev = (fn, arg) => page.evaluate(fn, arg);
  let consoleErrors = [];
  const allErrors = [];
  page.on("console", (m) => { if (m.type() === "error") { consoleErrors.push(m.text()); allErrors.push(m.text()); } });
  page.on("pageerror", (e) => { consoleErrors.push(`pageerror: ${e.message}`); allErrors.push(`pageerror: ${e.message}`); });
  const requests = [];
  page.on("request", (r) => requests.push(r.url()));
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1, mobile: false });
  const api = (method, p, body) => ev(async ([m, pp, b]) => {
    const r = await fetch(pp, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, p, body]);
  const nav = async (id) => {
    const ms = await ev(async (id) => {
      const t0 = performance.now();
      const shown = new Promise((r) => addEventListener("rs:pageshown", () => r(), { once: true }));
      location.hash = `#/${id}`;
      await Promise.race([shown, new Promise((r) => setTimeout(r, 4000))]);
      return performance.now() - t0;
    }, id);
    await sleep(200);
    return ms;
  };
  const setTheme = async (theme) => { await ev((t) => window.__rs.prefs.set({ theme: t }), theme); await sleep(400); };
  const tab = async (name) => {
    await ev((n) => { const pg = window.__rs.shell.pages.get("aero"); pg.frame.setTab([...pg.frame.tabsEl.children].findIndex((b) => b.textContent === n)); }, name);
    await sleep(700);
  };
  const waitFor = async (fn, arg, ms = 30000, step = 100) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { const v = await ev(fn, arg); if (v) return v; await sleep(step); }
    return null;
  };
  const settle = async () => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(600); };
  const shot = async (tabName, theme) => {
    await ev(() => { const a = document.activeElement; if (a && a.blur) a.blur(); document.querySelectorAll(".results-body, .input-col").forEach((e) => e.scrollTo(0, 0)); });
    await settle();
    const file = `T12_aero_${tabName.toLowerCase().replace(/\W+/g, "_")}_${theme}.png`;
    const png = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(png.data, "base64"));
    const overflow = await ev(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    R.screenshots.push({ page: "aero", tab: tabName, theme, file, w: W, h: H, dpr: 1, console_errors: consoleErrors.filter((e) => !EXPECTED.test(e)), overflow_x: overflow });
    consoleErrors = [];
  };
  const S = () => ev(() => { const a = window.__aero; return a ? JSON.parse(JSON.stringify({ result: a.state.result, cond: a.state.cond, sweep: { rows: a.state.sweep.rows, csv: !!a.state.sweep.csv } })) : null; });
  const setSlider = async (sel, value) => {
    await ev(([s, v]) => { const r = document.querySelector(`#${s}`); r.value = String(v); r.dispatchEvent(new Event("input", { bubbles: true })); }, [sel, value]);
  };

  // ------------------------------------------------------------------ set-up: an empty project, then our rocket
  await setTheme("dark");
  await api("POST", "/v1/project/new", { name: "T12 e2e" });
  await ev(() => window.__rs.project.refresh());
  await nav("aero");
  const emptyOk = await waitFor(() => !!document.querySelector('.layout[data-page="aero"] .empty'), null, 15000);
  cov("UX-AE1", "with no rocket in the project the page says what to do and offers a button (UX-P4)", emptyOk);
  const put = await api("POST", "/v1/project/inputs", { module: "design", inputs: FIX.design });
  cov("UX-AE1", "our sample rocket is stored in modules.design.inputs", put.status === 200, put.status);
  await ev(() => window.__rs.project.refresh());
  await ev(() => window.__aero.reload());
  const loaded = await waitFor(() => (window.__aero && window.__aero.state.result ? 1 : 0), null, 30000);
  cov("UX-AE1", "the analysis arrives for the default configuration", !!loaded);

  // ------------------------------------------------------------------ UX-AE1: component table with sliders
  let s = await S();
  const rows = await ev(() => document.querySelectorAll("#aero-table tbody tr, #aero-table [role=row]").length);
  const comps = (s.result.table.rows || []).length;
  cov("UX-AE1", "the component table lists every component (nose, body, fins, lug, button)", comps === 5 && rows >= 5, { comps, rows });
  cov("UX-AE1", "CN_alpha, CP, margin and CD shown as KPI cards with a badge",
    await ev(() => ["aero-kpi-cna", "aero-kpi-cp", "aero-kpi-margin", "aero-kpi-cd"].every((i) => document.querySelector(`#${i} .kpi-value`) && document.querySelector(`#${i} [data-badge]`))));
  cov("UX-AE1", "sliders for Mach, angle of attack and roll rate", await ev(() => ["aero-mach", "aero-alpha", "aero-roll"].every((i) => document.querySelector(`#${i}[type=range]`))));
  const cna0 = s.result.cna;
  const t0 = Date.now();
  await setSlider("aero-mach", 1.0);
  const tr = await waitFor(() => (window.__aero.state.result && window.__aero.state.result.condition.mach === 1 ? window.__aero.state.result.badge : 0), null, 10000);
  R.perf.mach_slider_to_result_ms = Date.now() - t0;
  cov("UX-AE1", "Mach 1.0 on the slider: the results are transonic and carry ESTIMATE", tr === "ESTIMATE", tr);
  cov("UX-AE1", "the header badge reads ESTIMATE at Mach 1.0", await ev(() => !!document.querySelector('.layout[data-page="aero"] .state-badges [data-badge="ESTIMATE"]')));
  await setSlider("aero-mach", 0.3);
  await waitFor(() => (window.__aero.state.result.condition.mach === 0.3 ? 1 : 0), null, 10000);
  await setSlider("aero-alpha", 12);
  const hi = await waitFor(() => (window.__aero.state.result.condition.alpha_deg === 12 ? window.__aero.state.result : 0), null, 10000);
  cov("UX-AE1", "angle of attack 12 deg: body lift raises CN_alpha and the 10 deg validity warning shows (AER-06)",
    hi && hi.cna > cna0 && (hi.warnings || []).some((w) => w.code === "ALPHA_ABOVE_10"), hi && { cna: hi.cna, cna0, warnings: hi.warnings.map((w) => w.code) });
  await setSlider("aero-alpha", 0);
  await setSlider("aero-roll", 20);
  const rr = await waitFor(() => (window.__aero.state.result.condition.roll_rate_rad_s === 20 ? window.__aero.state.result : 0), null, 10000);
  cov("UX-AE1", "roll rate 20 rad/s: the fins' roll damping in the table is non-zero (AER-03)",
    rr && rr.table.rows.some((r) => r.type === "trapezoid_fins" && r.roll_damping > 0), rr && rr.table.rows.map((r) => r.roll_damping));
  await setSlider("aero-roll", 0);
  await waitFor(() => (window.__aero.state.result.condition.roll_rate_rad_s === 0 ? 1 : 0), null, 10000);
  s = await S();
  cov("UX-AE1", "pitch natural frequency and damping ratio shown (AER-08)", await ev(() => /Natural frequency/.test((document.querySelector("#aero-stability") || {}).textContent || "")));
  await shot("Components", "dark");

  // ------------------------------------------------------------------ UX-AE2: sweep, CSV, source used by flight
  await tab("Sweep");
  await ev(() => document.querySelector("#aero-sweep-run").click());
  const sw = await waitFor(() => (window.__aero.state.sweep.rows ? window.__aero.state.sweep.rows.length : 0), null, 30000);
  cov("UX-AE2", "a Mach sweep runs and plots (40 points)", sw === 40 && await ev(() => !!document.querySelector("#aero-sweep-plot canvas")), sw);
  for (const [v, label] of [["alpha", "Angle of attack"], ["roll_rate", "Roll rate"]]) {
    await ev((val) => document.querySelector(`#aero-sweep-var [data-value="${val}"]`).click(), v);
    await sleep(200);
    await ev(() => { window.__aero.state.sweep.rows = null; document.querySelector("#aero-sweep-run").click(); });
    const n = await waitFor(() => (window.__aero.state.sweep.rows ? window.__aero.state.sweep.rows.length : 0), null, 30000);
    cov("UX-AE2", `a sweep against ${label.toLowerCase()} runs`, n > 1, n);
  }
  await ev(() => document.querySelector('#aero-sweep-var [data-value="mach"]').click());
  await sleep(200);
  await ev(() => document.querySelector("#aero-sweep-run").click());
  await waitFor(() => (window.__aero.state.sweep.rows && window.__aero.state.sweep.rows[0].alpha_deg === 0 && window.__aero.state.sweep.rows.length === 40 ? 1 : 0), null, 30000);
  const csvR = await ev(async () => {
    const a = window.__aero.state.sweep;
    const r = await fetch("/v1/export/save", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ filename: "aero_sweep_mach.csv", text: a.csv }) });
    return { status: r.status, body: await r.json(), head: a.csv.split("\n")[0], lines: a.csv.trim().split("\n").length };
  });
  cov("UX-AE2", "CSV export: the sidecar saves it, header with units, one line per point",
    csvR.status === 200 && /cn_alpha_per_rad/.test(csvR.head) && /cp_m/.test(csvR.head) && csvR.lines === 41, { status: csvR.status, head: csvR.head, lines: csvR.lines });
  cov("UX-AE2", "the CSV button is enabled after a sweep", await ev(() => !document.querySelector("#aero-sweep-csv").disabled));
  const src = await ev(() => ["cd", "cna"].map((c) => ({ checked: (document.querySelector(`#aero-src-${c}-builtin`) || {}).checked,
    disabled: [...document.querySelectorAll(`input[name="aero-src-${c}"]`)].filter((r) => r.disabled).length })));
  cov("UX-AE2", "source used by flight: one radio per curve, built-in estimate chosen, imported (T22) and CFD (T29) shown disabled",
    src.every((x) => x.checked === true && x.disabled === 2), src);
  const refused = await api("POST", "/v1/aero/source", { cd: "cfd" });
  cov("UX-AE2", "a source that does not exist yet is refused with a reason", refused.status >= 400 && refused.body.code === "SOURCE_UNAVAILABLE", refused.body && refused.body.code);
  const ok = await api("POST", "/v1/aero/source", { cd: "builtin", cna: "builtin" });
  const mod = await api("GET", "/v1/project/module/aero");
  cov("UX-AE2", "the choice is stored in modules.aero.inputs.flight_source", ok.status === 200 && mod.body && mod.body.inputs && mod.body.inputs.flight_source.cd === "builtin",
    mod.body && mod.body.inputs);
  await shot("Sweep", "dark");

  // ------------------------------------------------------------------ UX-AE3: drag breakdown
  await tab("Drag breakdown");
  const drag = await waitFor(() => !!document.querySelector("#aero-drag-plot canvas"), null, 10000);
  s = await S();
  const d = s.result.drag.power_off;
  cov("UX-AE3", "stacked drag chart: friction, + pressure, + base against Mach", drag && d.mach.length >= 30 && d.friction.every((f, i) => f <= d.friction[i] + d.pressure[i] + 1e-12 && f + d.pressure[i] <= d.cd[i] + 1e-12));
  cov("UX-AE3", "transonic and supersonic points carry ESTIMATE", d.mach.every((m, i) => (m >= 0.8 ? d.badge[i] === "ESTIMATE" : d.badge[i] === "VERIFIED")));
  await ev(() => document.querySelector('#aero-power [data-value="on"]').click());
  await sleep(400);
  cov("UX-AE3", "power on / power off switch redraws the chart (AER-07)", await ev(() => /power on/.test(document.querySelector("#aero-drag-plot .plot-title").textContent)));
  await ev(() => document.querySelector('#aero-power [data-value="off"]').click());
  await sleep(300);
  await shot("Drag breakdown", "dark");

  // ------------------------------------------------------------------ light theme
  await setTheme("light");
  for (const t of ["Components", "Sweep", "Drag breakdown"]) {
    await tab(t);
    await shot(t, "light");
  }
  await setTheme("dark");
  await api("POST", "/v1/project/new", { name: "Untitled" });
  await ev(() => window.__rs.project.refresh());
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext.length, external_urls: ext.slice(0, 5) };
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page);
    fs.writeFileSync(path.join(OUT, "ui", "e2e.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.coverage).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T12: ${R.screenshots.length} screenshots, ${Object.values(R.coverage).flat().length} assertions, ${fails.length} failed; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await handle.close();
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T12: could not run: ${homeOut(String(e.stack || e))}`);
    try { if (handle) await handle.close(); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
