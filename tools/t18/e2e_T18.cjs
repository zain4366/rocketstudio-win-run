#!/usr/bin/env node
// e2e_T18.cjs - T18 (v0.1 hardening, Gate G2) end-to-end run of the installed app: UX-PF1 page switch on every page; the rendered
// contrast of text and control outlines on every page in all four themes; Home (engine badges, Offline ready, current rocket and
// motor, examples gallery, recent projects); every example opened from Home and solved end to end, its values read back for
// verify_T18 E3 (golden); the validation page (every row with the model's error) and the credibility popover's "Open validation
// page" landing on its case; About with every licence; the tutorials; Settings (units, theme, online data, safety limits change and
// persist); the keyboard-only walkthrough (open an example -> solve motor -> design -> flight -> PDF) with the in-app recorder
// counting pointer events; the P1 sweep (P1 IDs of PLAN 12 that earlier page runs did not name); screenshots in four themes.
// Playwright over CDP into the installed app's WebView2 window on the laptop (source "webview2"), or a local Chrome against the
// development sidecar in the cloud (source "chrome-cloud", which verify_T18 never counts).
//
// Usage
//   node e2e_T18.cjs --cdp 9333 --out results/T18 --source webview2
//   node e2e_T18.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// Exit 0 when the run finished (verify_T18 judges), 2 when it could not run.
"use strict";
const fs = require("fs");
const os = require("os");
const path = require("path");
const { execFileSync } = require("child_process");

/** Park the OS cursor away from the app's windows (tools/t18/park_cursor.ps1; Windows only, a no-op elsewhere). */
function parkCursor() {
  if (process.platform !== "win32") return { parked: null, reason: `not Windows (${process.platform}): no OS cursor to park` };
  try {
    const out = execFileSync("powershell", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path.join(__dirname, "park_cursor.ps1"), "-ProcessName", "rocketstudio"],
      { encoding: "utf8", timeout: 20000, windowsHide: true });
    return JSON.parse(out.trim().split(/\r?\n/).filter(Boolean).pop());
  } catch (e) {
    const txt = String((e && (e.stdout || e.message)) || e);
    try { return JSON.parse(txt.trim().split(/\r?\n/).filter(Boolean).pop()); } catch (_) { return { parked: false, reason: txt.slice(0, 300) }; }
  }
}

const args = {};
for (let i = 2; i < process.argv.length; i++) {
  const a = process.argv[i];
  if (a.startsWith("--")) {
    const next = process.argv[i + 1];
    if (next === undefined || next.startsWith("--")) args[a.slice(2)] = true;
    else { args[a.slice(2)] = next; i++; }
  }
}
const OUT = path.resolve(args.out || "results/T18");
const SOURCE = args.source || "unknown";
const QUICK = !!args.quick;                       // cloud dry runs: fewer later visits and contrast pages
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
const EXAMPLES = ["l1-generic-h", "l2-generic-j", "l3-generic-m", "knsb-dual-deploy", "rocketpy-valetudo"];
const WALK = ["open_example", "solve_motor", "design", "flight", "pdf"];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HOME = os.homedir();
const homeOut = (x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~") : x);
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a.map(homeOut));
const EXPECTED = /422 \(Unprocessable|404 \(Not Found\)|409 \(Conflict\)/;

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

// ---------------------------------------------------------------- in-page contrast sampler (WCAG 2.x relative luminance)
function sampleContrast() {
  const parse = (c) => {
    const s = c || "";
    let m = /rgba?\(([^)]+)\)/.exec(s);
    if (m) {
      const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
      return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
    }
    m = /color\(srgb ([^)]+)\)/.exec(s);                  // color-mix() and relative colours compute to color(srgb r g b / a)
    if (m) {
      const p = m[1].split(/[ /]+/).filter(Boolean).map(Number);
      return { r: 255 * p[0], g: 255 * p[1], b: 255 * p[2], a: p.length > 3 ? p[3] : 1 };
    }
    return null;
  };
  const lin = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const lum = (c) => 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const over = (top, bot) => ({ r: top.r * top.a + bot.r * (1 - top.a), g: top.g * top.a + bot.g * (1 - top.a), b: top.b * top.a + bot.b * (1 - top.a), a: 1 });
  const rootBg = parse(getComputedStyle(document.body).backgroundColor);
  const baseBg = rootBg && rootBg.a > 0 ? rootBg : parse(getComputedStyle(document.documentElement).backgroundColor) || { r: 255, g: 255, b: 255, a: 1 };
  function bgOf(el) {
    // the backgrounds painted behind the element: an ancestor's background counts only where its box covers the element's
    // centre (a label positioned outside a thin timeline track is painted over the figure, not over the track)
    const layers = [];
    const r0 = el.getBoundingClientRect();
    const cx = r0.left + r0.width / 2, cy = r0.top + r0.height / 2;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const cs = getComputedStyle(e);
      const rb = e.getBoundingClientRect();
      const covers = e === el || (cx >= rb.left && cx <= rb.right && cy >= rb.top && cy <= rb.bottom) || e === document.body || e === document.documentElement;
      if (!covers) continue;
      if (cs.backgroundImage && cs.backgroundImage !== "none" && !/gradient/.test(cs.backgroundImage)) return null;   // text over a picture
      const c = parse(cs.backgroundColor);
      if (c && c.a > 0) { layers.push(c); if (c.a >= 1) break; }
    }
    let bg = { ...baseBg, a: 1 };
    for (let i = layers.length - 1; i >= 0; i--) bg = over(layers[i], bg);
    return bg;
  }
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || r.bottom < 0 || r.right < 0 || r.top > innerHeight || r.left > innerWidth) return false;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.visibility === "hidden" || cs.display === "none" || e.hidden || e.getAttribute("aria-hidden") === "true") return false;
      if (parseFloat(cs.opacity) < 0.95) return "translucent";
    }
    return true;
  };
  // WCAG 1.4.3 exempts text of inactive controls: a disabled control, or the label of one
  const disabled = (el) => {
    if (el.closest(":disabled, [aria-disabled='true'], .disabled, [inert]")) return true;
    const lab = el.closest("label");
    if (lab && ((lab.control && lab.control.disabled) || lab.querySelector("input:disabled, select:disabled, button:disabled"))) return true;
    return false;
  };
  let worstText = 99, worstLine = 99, wtWhere = "", wlWhere = "", n = 0, nl = 0, skipped = 0;
  let np = 0, worstPaper = 99, wpWhere = "";      // T17's report preview: text on the --paper-* tokens (verify_T18 Q2)
  const fails = [];
  const desc = (el) => `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${el.className && typeof el.className === "string" ? "." + el.className.split(/\s+/).slice(0, 2).join(".") : ""} "${(el.textContent || "").trim().slice(0, 30)}"`;
  const all = document.querySelectorAll("body *");
  for (const el of all) {
    if (el.closest("svg, canvas, .katex-mathml, .uplot .u-legend .u-marker, .js-plotly-plot .main-svg")) continue;
    const own = [...el.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim());
    const isControl = el.matches("input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=file]), select, textarea, button.btn:not(.primary), .seg");
    if (!own && !isControl) continue;
    const v = visible(el);
    if (!v) continue;
    if (v === "translucent") { skipped++; continue; }
    const bg = bgOf(el);
    if (!bg) { skipped++; continue; }
    const cs = getComputedStyle(el);
    if (own && !disabled(el)) {
      const fg = parse(cs.color);
      if (fg && fg.a > 0) {
        const r = ratio(over(fg, bg), bg);
        n++;
        if (r < worstText) { worstText = r; wtWhere = desc(el); }
        if (el.closest(".rp-page")) { np++; if (r < worstPaper) { worstPaper = r; wpWhere = desc(el); } }
        if (r < 4.5 && fails.length < 12) fails.push({ kind: "text", ratio: +r.toFixed(2), where: desc(el), color: cs.color });
      }
    }
    if (isControl && !disabled(el)) {
      const bw = parseFloat(cs.borderTopWidth);
      const bc = parse(cs.borderTopColor);
      if (bw > 0 && bc && bc.a > 0) {
        const pbg = el.parentElement ? bgOf(el.parentElement) : bg;
        if (pbg) {
          const r = ratio(over(bc, pbg), pbg);
          nl++;
          if (r < worstLine) { worstLine = r; wlWhere = desc(el); }
          if (r < 3 && fails.length < 12) fails.push({ kind: "outline", ratio: +r.toFixed(2), where: desc(el), color: cs.borderTopColor });
        }
      }
    }
  }
  return { texts: n, lines: nl, skipped, paper: np, worst_paper: worstPaper, worst_paper_where: wpWhere, worst_text: worstText, worst_line: worstLine, worst_text_where: wtWhere, worst_line_where: wlWhere, fails };
}

async function run(page) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, date: new Date().toISOString(), screenshots: [], coverage: {}, perf: { page_switch: {} }, notes: [], examples: {},
    home: {}, settings: {}, validation: { rows: [], landings: [] }, about: {}, help: {}, keyboard: {}, contrast: {}, p1_sweep_ids: [] };
  const cov = (id, name, ok, detail) => {
    (R.coverage[id] = R.coverage[id] || []).push({ name, ok: !!ok, ...(detail !== undefined ? { detail } : {}) });
    if (!ok) log(`  FAILED ${id}: ${name}`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 300));
  };
  const sweep = (id, name, ok, detail) => { if (!R.p1_sweep_ids.includes(id)) R.p1_sweep_ids.push(id); cov(id, name, ok, detail); };
  const ev = (fn, arg, ms = 600000) => {
    let t;
    return Promise.race([page.evaluate(fn, arg).finally(() => clearTimeout(t)),
      new Promise((_, rej) => { t = setTimeout(() => rej(new Error(`page call timed out after ${ms} ms: ${String(fn).replace(/\s+/g, " ").slice(0, 120)}`)), ms); })]);
  };
  let consoleErrors = [];
  const allErrors = [];
  page.on("console", (m) => { if (m.type() === "error") { consoleErrors.push(m.text()); allErrors.push(m.text()); } });
  page.on("pageerror", (e) => { consoleErrors.push(`pageerror: ${e.message}`); allErrors.push(`pageerror: ${e.message}`); });
  const requests = [];
  const httpErrors = [];
  page.on("request", (r) => requests.push(r.url()));
  page.on("response", (r) => { if (r.status() >= 400) httpErrors.push({ status: r.status(), method: r.request().method(), url: r.url().replace(/^https?:\/\/[^/]+/, "") }); });
  const cdp = await page.context().newCDPSession(page);
  const size = async (w, h) => { await cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: false }); await sleep(400); };
  await size(W, H);
  const api = (method, p, body) => ev(async ([m, pp, b]) => {
    const r = await fetch(pp, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, p, body]);
  const nav = async (id) => {
    const ms = await ev(async (id) => {
      const t0 = performance.now();
      const shown = new Promise((r) => addEventListener("rs:pageshown", (e) => r(e.detail && e.detail.ms), { once: true }));
      location.hash = `#/${id}`;
      const m = await Promise.race([shown, new Promise((r) => setTimeout(() => r(null), 4000))]);
      return m == null ? performance.now() - t0 : m;
    }, id);
    await sleep(250);
    return ms;
  };
  const waitFor = async (fn, arg, ms = 60000, step = 150) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { let v = null; try { v = await ev(fn, arg); } catch (_) { v = null; } if (v) return v; await sleep(step); }
    return null;
  };
  const settle = async (ms = 600) => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(ms); };
  const setTheme = async (theme) => { await ev((t) => window.__rs.prefs.set({ theme: t }), theme); await sleep(500); };
  const shot = async (pageName, name, theme, w = W, h = H) => {
    await ev(() => { const a = document.activeElement; if (a && a.blur && !a.closest(".modal")) a.blur(); });
    await settle(800);
    const file = `T18_${pageName}_${name}_${theme}_${w}x${h}.png`;
    const png = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(png.data, "base64"));
    const overflow = await ev(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    R.screenshots.push({ page: pageName, name, theme, file, w, h, dpr: 1, console_errors: consoleErrors.filter((e) => !EXPECTED.test(e)), overflow_x: overflow });
    consoleErrors = [];
  };
  const themes = async (pageName, name, prep, list = THEMES) => { for (const th of list) { await setTheme(th); if (prep) await prep(); await shot(pageName, name, th); } await setTheme("dark"); };
  const job = async (route, body = {}, ms = 900000) => {
    const r = await api("POST", route, body);
    if (r.status !== 202 && r.status !== 200) return { state: "failed", why: r.body };
    const id = r.body && r.body.job_id;
    if (!id) return { state: "done", body: r.body };
    const end = Date.now() + ms;
    while (Date.now() < end) { const s = (await api("GET", `/v1/jobs/${id}`)).body || {}; if (["done", "failed", "cancelled"].includes(s.state)) return s; await sleep(400); }
    return { state: "timeout" };
  };
  const refresh = () => ev(() => window.__rs.project.refresh());
  const ONLY = args.sections ? new Set(String(args.sections).split(",")) : null;
  const section = async (name, fn) => { if (ONLY && !ONLY.has(name)) return; try { await fn(); } catch (e) { log(`  section ${name} crashed: ${e.message}`); R.notes.push(`${name}: ${String(e.message).slice(0, 300)}`); cov("SH-09", `section ${name} ran`, false, String(e.message).slice(0, 300)); } };
  const key = async (k, n = 1) => { for (let i = 0; i < n; i++) { await page.keyboard.press(k); await sleep(60); } };

  // ---------------------------------------------------------------- start: app ready, Full mode, an empty project
  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(3500);
  await api("POST", "/v1/project/new", { name: "T18 e2e" });
  await api("POST", "/v1/project/settings", { mode: "full" });
  await refresh();
  await setTheme("dark");
  const sidebar = await ev(() => [...document.querySelectorAll("#sidebar a[href^='#/']")].map((a) => a.getAttribute("href").slice(2)));
  const allPages = [...new Set([...sidebar, "diagnostics"])];
  log(`pages: ${allPages.join(", ")}`);

  // ---------------------------------------------------------------- P1 page switch on every page (UX-PF1): first visits, then >= 3 later
  await section("page switch", async () => {
    for (const id of allPages) {
      if (id === "home") continue;
      await nav("home");
      R.perf.page_switch[id] = { first_ms: await nav(id), later_ms: [] };
    }
    R.perf.page_switch.home = { first_ms: await nav("home"), later_ms: [] };
    for (let k = 0; k < (QUICK ? 3 : 4); k++) {
      for (const id of allPages) { await nav(id === "home" ? "settings" : "home"); R.perf.page_switch[id].later_ms.push(await nav(id)); }
    }
    const worst = Math.max(...Object.values(R.perf.page_switch).flatMap((d) => [d.first_ms, ...d.later_ms]));
    cov("UX-PF1", `page switch < 150 ms on all ${allPages.length} pages, first and later visits (worst ${worst.toFixed(1)} ms)`, worst < 150, worst);
  });

  // ---------------------------------------------------------------- Home (HOME-01..03, UX-H1..H4, SH-09)
  await section("home", async () => {
    await nav("home");
    await waitFor(() => document.querySelectorAll("#home-examples .ex-card").length >= 5, null, 20000);
    const h = await ev(() => ({
      examples_listed: [...document.querySelectorAll("#home-examples .ex-card")].map((c) => c.dataset.example),
      example_cards: [...document.querySelectorAll("#home-examples .ex-card")].map((c) => ({ id: c.dataset.example, description: (c.querySelector(".ex-desc") || {}).textContent || "",
        difficulty: (c.querySelector(".ex-diff") || {}).textContent || "" })),
      engine_badges: [...document.querySelectorAll("#home-badges .ver-badge")].map((b) => b.textContent.trim()),
      offline_ready: !!document.getElementById("home-offline"),
      current: [...document.querySelectorAll("#home-current .home-cur-item")].map((a) => a.getAttribute("aria-label")),
      lanes: document.querySelectorAll(".lanes .lane").length }));
    Object.assign(R.home, h);
    cov("HOME-01", "hero with version badges for the app, thermochemistry, flight and own solvers, and \"Offline ready\"", h.engine_badges.length >= 4 && h.offline_ready, h.engine_badges);
    cov("UX-H1", "hero: app name, description, engine version badges, Offline ready pill", h.engine_badges.length >= 4 && h.offline_ready, h);
    cov("HOME-02", "examples gallery (5 cards) and recent projects on Home", EXAMPLES.every((e) => h.examples_listed.includes(e)), h.examples_listed);   // T20 adds hybrid examples after the five
    cov("UX-H4", "example cards with description and difficulty", h.example_cards.filter((c) => c.description && c.difficulty).length >= 5, h.example_cards);
    cov("HOME-03", "current rocket, motor and flight with their solve state (minimal)", h.current.length === 3, h.current);
    cov("UX-H2", "project strip with the rocket and motor and their state, KPI row", h.current.length === 3, h.current);
    cov("UX-H3", "workflow lanes in pipeline order", h.lanes >= 4, h.lanes);
    await themes("home", "examples", async () => { await nav("home"); await settle(400); });
  });

  // ---------------------------------------------------------------- examples opened from Home, solved end to end (SH-09, E2, E3)
  await section("examples", async () => {
    for (const eid of EXAMPLES) {
      await nav("home");
      await waitFor((e) => !!document.getElementById(`home-ex-${e}`), eid, 20000);
      await ev(() => { window.__t18Open = null; window.addEventListener("rs:api", (e) => { if (e.detail.path === "/v1/examples/open") window.__t18Open = e.detail; }, { once: false }); });
      await ev((e) => document.getElementById(`home-ex-${e}`).focus(), eid);
      await key("Enter");
      const opened = await waitFor(() => window.__t18Open && window.__t18Open.status === 200 && window.__t18Open.body.id, null, 20000);
      const r = { opened_from: opened === eid ? "home" : `api? (${opened})`, jobs: {}, errors: [] };
      const st = (await api("GET", "/v1/project/status")).body;
      if ((st.modules || {}).solid) { const j = await job("/v1/project/solve", { module: "solid", force: true }); r.jobs.solid = j.state; if (j.state !== "done") r.errors.push(`solid ${j.state}`); }
      for (const route of ["/v1/flight/solve", "/v1/recovery/solve"]) {
        const j = await job(route, {});
        r.jobs[route.split("/")[2]] = j.state;
        if (j.state !== "done") r.errors.push(`${route} ${j.state} ${JSON.stringify(j.error || j.why || "").slice(0, 200)}`);
      }
      await refresh();
      const v = (await api("GET", "/v1/examples/values")).body || {};
      r.values = v.values;
      r.sources = v.sources || {};
      r.modules = v.states;
      R.examples[eid] = r;
      log(`example ${eid}: ${JSON.stringify(r.jobs)}, ${Object.keys(r.values || {}).length} values, states ${JSON.stringify(r.modules)}`);
      cov("SH-09", `example ${eid} opened from Home and solved end to end`, r.opened_from === "home" && Object.values(r.modules || {}).every((s) => s === "solved") && !r.errors.length, r);
      await nav((st.modules || {}).solid ? "solid" : "flight");
      await settle(800);
      await shot(eid, "solved", "dark");
    }
  });

  // ---------------------------------------------------------------- recent projects (HOME-02, UX-H4): save, listed, reopened from Home
  await section("recent", async () => {
    const tmp = (await api("GET", "/v1/project/status")).body.default_dir;
    const target = `${tmp}${tmp && /[\\/]$/.test(tmp) ? "" : (tmp && tmp.includes("\\") ? "\\" : "/")}T18_recent_check.rocketstudio`;
    const s = await api("POST", "/v1/project/save", { path: target });
    await api("POST", "/v1/project/new", { name: "after save" });
    await refresh();
    await nav("home");
    await ev(() => window.__home && window.__home.reload());
    const listed = await waitFor(() => { const b = document.querySelector("#home-recent .recent-item"); return b ? b.dataset.path : null; }, null, 10000);
    await ev(() => document.querySelector("#home-recent .recent-item").focus());
    await key("Enter");
    const reopened = await waitFor((p) => window.__rs.project.project.status && window.__rs.project.project.status.path === p ? p : null, listed, 10000);
    R.home.recent_listed_saved = !!(s.status === 200 && listed && listed.endsWith("T18_recent_check.rocketstudio"));
    R.home.recent_opened = !!reopened;
    cov("HOME-02", "a saved project appears in Home's recent list and opens from it", R.home.recent_listed_saved && R.home.recent_opened, { listed, reopened });
    cov("UX-H4", "recent projects list on Home", R.home.recent_listed_saved, listed);
  });

  // ---------------------------------------------------------------- validation page (HLP-03) and credibility landings
  await section("validation", async () => {
    const model = (await api("GET", "/v1/help/validation")).body;
    R.validation.model_rows = (model.rows || []).map((r) => ({ key: r.key, error: r.error, tolerance: r.tolerance, status: r.status, error_text: r.error_text }));
    await nav("help");
    await waitFor(() => window.__help, null, 20000);
    await ev(() => window.__help.frame.setTab(2));
    await waitFor(() => document.querySelectorAll("#help-validation tr[data-key]").length > 0, null, 30000);
    R.validation.rows = await ev(() => [...document.querySelectorAll("#help-validation tr[data-key]")].map((tr) => ({ key: tr.dataset.key, text: tr.textContent.replace(/\s+/g, " ").trim() })));
    const shown = new Set(R.validation.rows.map((r) => r.key));
    const missing = R.validation.model_rows.filter((r) => !shown.has(r.key)).map((r) => r.key);
    cov("HLP-03", `validation page shows all ${R.validation.model_rows.length} rows of the model`, !missing.length && R.validation.rows.length > 100, missing.slice(0, 5));
    cov("HLP-03", "FR-T15-01 shown as a known failure", R.validation.rows.some((r) => r.key.startsWith("FR-T15-01") && /known failure/.test(r.text)));
    sweep("CERT-05", "the CERT-05 .ork table is on the validation page (mass, CG, CP, margin vs OpenRocket)", R.validation.rows.filter((r) => r.key.startsWith("CERT-05|")).length >= 4);
    await themes("help", "validation", async () => { await ev(() => window.__help.frame.setTab(2)); await settle(300); });
    // the real credibility popover (components/credibility.js) on VERIFIED records of the app's own methods, opened with the keyboard
    const recs = await ev(async () => {
      const ms = (await (await fetch("/v1/credibility/methods")).json()).methods;
      const out = [];
      const seen = new Set();
      for (const m of ms) for (const v of m.validation || []) if (v.passed && !seen.has(v.case_id) && out.length < 4) { seen.add(v.case_id); out.push({ method_id: m.method_id, badge: "VERIFIED", validation_case: v.case_id, reference: v.reference, error: v.error, tolerance: v.tolerance }); }
      return out;
    });
    for (const rec of recs) {
      await nav("flight");
      await ev(async (rec) => {
        const m = await import("/static/js/components/credibility.js");
        const anchor = document.querySelector("#topbar") || document.body;
        await m.openCredibility(anchor, rec);
      }, rec);
      await waitFor(() => !!document.getElementById("cred-open-validation"), null, 5000);
      await ev(() => document.getElementById("cred-open-validation").focus());
      await key("Enter");
      const landed = await waitFor((c) => { const a = document.activeElement; const sec = a && a.closest && a.closest(".val-case"); return location.hash === "#/help" && sec ? sec.dataset.case : null; }, rec.validation_case, 15000);
      R.validation.landings.push({ case: rec.validation_case, landed: !!landed, focused_case: landed || null });
    }
    const good = R.validation.landings.filter((x) => x.landed && x.focused_case === x.case);
    cov("HLP-03", `credibility popover "Open validation page" lands on the case (${good.length} of ${recs.length})`, good.length >= 3, R.validation.landings);
    if (good.length) await shot("help", "validation_landing", "dark");
  });

  // ---------------------------------------------------------------- About (HLP-04) and tutorials
  await section("about", async () => {
    const model = (await api("GET", "/v1/help/licences")).body;
    await nav("help");
    await ev(() => window.__help.frame.setTab(3));
    await waitFor(() => document.querySelectorAll("#help-licences details.lic-item").length > 0, null, 20000);
    R.about.entries_shown = await ev(() => [...document.querySelectorAll("#help-licences details.lic-item")].map((d) => d.dataset.name));
    R.about.exceptions_shown = await ev(() => [...document.querySelectorAll("#help-exceptions tr[data-ex]")].map((r) => r.dataset.ex));
    R.about.model_entries = (model.entries || []).length;
    // open simplekml's (or the first) entry with the keyboard and read its text
    const target = (model.entries || []).find((e) => /simplekml/i.test(e.name)) || (model.entries || [])[0];
    if (target) {
      await ev((n) => { const d = document.querySelector(`#help-licences details.lic-item[data-name="${n}"] summary`); if (d) { d.scrollIntoView(); d.focus(); } }, target.name);
      await key("Enter");
      R.about.opened = await waitFor((n) => { const d = document.querySelector(`#help-licences details.lic-item[data-name="${n}"] pre.lic-text`); return d && d.textContent.length > 200 ? d.textContent.length : null; }, target.name, 15000);
      R.about.offer_shown = await ev(() => !!document.querySelector("#help-licences .lic-offer"));
    }
    cov("HLP-04", `About lists every licence entry of the build (${R.about.entries_shown.length} of ${R.about.model_entries})`, R.about.entries_shown.length === R.about.model_entries && R.about.model_entries > 20, R.about.entries_shown.length);
    cov("HLP-04", "a licence text opens with the keyboard; simplekml's source offer shown", !!R.about.opened && (!/simplekml/i.test((target || {}).name || "") || R.about.offer_shown), { opened: R.about.opened, offer: R.about.offer_shown });
    cov("HLP-04", "About keeps the EX-01/EX-02 disclosure", ["EX-01", "EX-02"].every((x) => R.about.exceptions_shown.includes(x)), R.about.exceptions_shown);
    await themes("help", "about", async () => { await ev(() => window.__help.frame.setTab(3)); await settle(300); }, ["dark", "light"]);
    await ev(() => window.__help.frame.setTab(4));
    await waitFor(() => document.querySelectorAll("#help-tutorials section.tut").length > 0, null, 20000);
    R.help.tutorials_listed = await ev(() => [...document.querySelectorAll("#help-tutorials section.tut")].map((s) => s.dataset.tutorial));
    cov("HLP-03", `tutorials listed (${R.help.tutorials_listed.length})`, ["tut-l1", "tut-l2", "tut-l3", "tut-knsb", "tut-valetudo"].every((t) => R.help.tutorials_listed.includes(t)), R.help.tutorials_listed);   // T18's five; T27 and T32 add theirs
    await themes("help", "tutorials", async () => { await ev(() => window.__help.frame.setTab(4)); await settle(300); }, ["dark", "light"]);
  });

  // ---------------------------------------------------------------- MOT-07: the ThrustCurve.org motors shipped in the app
  await section("bundled motors", async () => {
    const { bundledCheck } = require("./bundled_check.cjs");
    const b = await bundledCheck(api, job);
    R.bundled_motors = b;
    log(`bundled motors: ${b.state}; listed ${b.listed} of ${(b.snapshot || {}).records}; flight ${JSON.stringify(b.flight || null).slice(0, 200)}`);
    cov("MOT-07", `the app ships the ThrustCurve.org snapshot (${(b.snapshot || {}).records} motors, ${(b.snapshot || {}).files} files)`, !!b.snapshot && b.snapshot.records > 0, b.snapshot);
    cov("MOT-07", b.state === "shown" ? "the snapshot is listed in full and a 38 mm H motor from it flies the L1 example (kept as ThrustCurve data with its licence)"
      : "the snapshot is hidden while the user's own download is there", b.ok === true, { state: b.state, listed: b.listed, motor: b.motor, flight: b.flight, errors: b.errors });
    cov("MOT-07", "nothing was downloaded: Online data unchanged and off", b.online_enabled === false, b.online_enabled);
    await nav("motor-library");
    const note = await waitFor(() => { const n = document.getElementById("ml-bundled-note"); return n ? n.textContent.trim() : null; }, null, 15000);
    R.bundled_motors.note = note;
    cov("MOT-07", "the Motor Library says the ThrustCurve.org motors are included with ThrustCurve.org's permission",
      !!note && /ThrustCurve\.org motors are included in the app/.test(note) && /permission/.test(note), note);
    const lic = (await api("GET", `/v1/help/licences?name=${encodeURIComponent("ThrustCurve.org motor database")}`)).body || {};
    const ltxt = String(lic.text || (lic.entry || {}).text || "");
    R.bundled_motors.about = { found: !!ltxt, chars: ltxt.length, permission: /permission/i.test(ltxt), address: /[\w.+-]+@[\w-]+\.[\w.-]+/.test(ltxt) };
    cov("MOT-07", "About lists the ThrustCurve.org database with its licence classes and the permission wording (no e-mail address)",
      ltxt.length > 200 && R.bundled_motors.about.permission && !R.bundled_motors.about.address, R.bundled_motors.about);
    await themes("motor-library", "bundled", async () => { await nav("motor-library");
      await ev(() => { const n = document.getElementById("ml-bundled-note"); if (n) n.scrollIntoView({ block: "center" }); }); await settle(300); }, ["dark", "light"]);
    await api("POST", "/v1/project/new", { name: "T18 e2e" });
    await refresh();
  });

  // ---------------------------------------------------------------- Settings minimal (UX-SE1): units, theme, online data, safety limits
  await section("settings", async () => {
    const prefsNow = async () => (await api("GET", "/v1/prefs")).body;
    await nav("settings");
    // theme: Light from the Appearance section, live and stored
    await ev(() => window.__rs.shell.pages.get("settings").show("Appearance"));
    await ev(() => document.querySelector('#set-theme [data-value="light"]').click());
    await sleep(500);
    const th = { changed: await ev(() => document.documentElement.dataset.theme === "light"), persisted: (await prefsNow()).theme === "light" };
    await ev(() => document.querySelector('#set-theme [data-value="dark"]').click());
    R.settings.theme = th;
    // units: Imperial, a number on a page shown in feet
    await ev(() => window.__rs.shell.pages.get("settings").show("Units"));
    await ev(() => { const g = [...document.querySelectorAll(".settings-panel .segmented")].find((s) => s.getAttribute("aria-label") === "Unit system"); g.querySelector('[data-value="Imperial"]').click(); });
    await sleep(600);
    const u = { persisted: (await prefsNow()).unit_system === "Imperial", changed: await ev(() => /Imperial/.test(document.getElementById("statusbar").textContent)) };
    await ev(() => { const g = [...document.querySelectorAll(".settings-panel .segmented")].find((s) => s.getAttribute("aria-label") === "Unit system"); g.querySelector('[data-value="SI"]').click(); });
    R.settings.units = u;
    // online data: On, then Off again (nothing is downloaded: no button is pressed)
    await ev(() => window.__rs.shell.pages.get("settings").show("Online data"));
    await waitFor(() => document.querySelector('#set-online [data-value="on"]'), null, 10000);
    await ev(() => document.querySelector('#set-online [data-value="on"]').click());
    await sleep(800);
    const st = (await api("GET", "/v1/online/status")).body, on = st.enabled === true, inc = ((st.sources || {}).thrustcurve || {}).bundled;
    const said = await ev(() => (document.getElementById("set-online-included") || {}).textContent || "");
    cov("MOT-07", "Settings > Online data says how many ThrustCurve.org motors the app includes, as the engine counts them",
      inc && inc.records ? said.startsWith(`${inc.records} ThrustCurve.org motors are included in the app`) : /includes no ThrustCurve\.org motors/.test(said), said);
    await shot("settings", "online_on", "dark");
    await ev(() => document.querySelector('#set-online [data-value="off"]').click());
    await sleep(800);
    const off = (await api("GET", "/v1/online/status")).body.enabled === false;
    R.settings.online_data = { changed: on, persisted: on && off };
    // safety limits: the stability warning limit, stored with the project and read back; then reset
    await ev(() => window.__rs.shell.pages.get("settings").show("Safety checks"));
    await waitFor(() => document.getElementById("set-lim-stability-min_cal"), null, 10000);
    await ev(() => { const i = document.getElementById("set-lim-stability-min_cal"); i.value = "1.7"; i.dispatchEvent(new Event("change")); });
    await sleep(800);
    const lim = (await api("GET", "/v1/safety/limits")).body;
    const sl = { changed: Math.abs(((lim.resolved || {}).stability || {}).min_cal - 1.7) < 1e-9, persisted: false };
    const doc = JSON.parse((await api("GET", "/v1/project/document")).body.text);
    sl.persisted = JSON.stringify(doc.settings || {}).includes("1.7");
    await ev(() => document.getElementById("set-lim-reset").click());
    await sleep(500);
    R.settings.safety_limits = sl;
    for (const [k, v] of Object.entries(R.settings)) cov("UX-SE1", `Settings ${k} changes the app and persists`, v.changed && v.persisted, v);
    sweep("SET-02", "Settings > Appearance: theme, accent, UI zoom (font size), density", await ev(() => { window.__rs.shell.pages.get("settings").show("Appearance");
      return !!(document.getElementById("set-theme") && document.querySelector(".swatches [data-accent]") && document.getElementById("set-zoom") && [...document.querySelectorAll(".segmented")].some((s) => s.getAttribute("aria-label") === "Density")); }));
    await themes("settings", "appearance", async () => { await ev(() => window.__rs.shell.pages.get("settings").show("Appearance")); await settle(300); }, ["dark", "light"]);
  });

  // ---------------------------------------------------------------- P1 sweep: shell and theme IDs no earlier page run named
  await section("p1 sweep", async () => {
    await nav("solid");
    const s = await ev(() => ({
      groups: [...document.querySelectorAll("#sidebar .nav-group-label")].map((g) => g.textContent.trim()),
      crumb: !!document.querySelector("#topbar .breadcrumb"), unitPill: !!document.getElementById("unit-pill"), primary: !!document.querySelector("#primary .primary-action, #primary .pbtn"),
      undo: !!document.querySelector('#topbar [aria-label^="Undo"]'), save: !!document.querySelector('#topbar [aria-label^="Save"]'),
      status: document.getElementById("statusbar") ? document.getElementById("statusbar").textContent : "",
      cards: document.querySelectorAll(".card .card-chevron").length, help: document.querySelectorAll(".card .help-btn").length,
      fields: document.querySelectorAll('[data-component="UX-C1"] .unit-select').length, msgs: document.querySelectorAll('[data-component="UX-C1"] .field-msg').length }));
    sweep("SH-01", "sidebar grouped (Propulsion, Vehicle, Flight, Fly day, Workspace)", ["Propulsion", "Vehicle", "Flight", "Fly day", "Workspace"].every((g) => s.groups.some((x) => x.toLowerCase() === g.toLowerCase())), s.groups);
    sweep("SH-02", "top bar: breadcrumb, undo, save, unit pill, primary button", s.crumb && s.unitPill && s.primary && s.undo && s.save, s);
    await ev(() => window.__rs.shell && document.dispatchEvent(new CustomEvent("noop")));
    const last = await ev(async () => { const m = await import("/static/js/shell.js"); m.setLastAction("T18 status bar check"); return document.getElementById("statusbar").textContent; });
    sweep("SH-10", "status bar shows the last action, the GPU and the units", /T18 status bar check/.test(last) && /GPU|Units/.test(last), last.slice(0, 160));
    sweep("UI-06", "cards are collapsible, have a help button; inputs show units and a message line (range)", s.cards > 0 && s.fields > 0 && s.msgs > 0, s);
    // SH-05: a solved example's warnings badge opens the "Warnings and basis" panel
    await api("POST", "/v1/examples/open", { id: "knsb-dual-deploy" });
    await job("/v1/project/solve", { module: "solid", force: true });
    await refresh();
    await nav("solid");
    await waitFor(() => document.querySelector(".page:not([hidden]) .page-head .badge-btn, .page:not([hidden]) .layout .badge-btn.warning"), null, 15000);
    const w = await ev(async () => {
      const b = document.querySelector(".page:not([hidden]) .page-head .badge-btn") || document.querySelector(".page:not([hidden]) .layout .badge-btn.warning");
      if (!b) return { badge: null };
      b.click();
      await new Promise((r) => setTimeout(r, 700));
      const panel = document.querySelector(".drawer, .modal, [role=dialog]");
      const t = panel ? panel.textContent : "";
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      return { badge: b.textContent.trim(), panel: !!panel, text: t.slice(0, 200) };
    });
    sweep("SH-05", "warnings badge with count opens the warnings and basis panel", !!w.badge && /\d/.test(w.badge) && w.panel, w);
    // the panel belongs to the page it was opened on: no other page shows it as its own (v0.1.0 kept it open)
    const inPanel = () => ev(() => { const d = document.querySelector('.drawer[data-kind="warnings"]'); return d ? d.textContent.slice(0, 120) : null; });
    if (!(await inPanel())) { await ev(() => document.querySelector(".page:not([hidden]) .page-head .badge-btn").click()); await sleep(300); }
    const kept = { opened: await inPanel() };
    await nav("designer"); await sleep(500);
    kept.on_next_page = await inPanel();
    kept.designer = await ev(() => ({ strip: Number(((document.querySelector("#rd-warn-btn") || {}).textContent) || 0), bar: parseInt(document.querySelector("#statusbar .badge-btn").textContent, 10) }));
    sweep("SH-05", "the panel closes with its page, and the status bar counts the open page's warnings", !!kept.opened && kept.on_next_page === null && kept.designer.strip === kept.designer.bar, kept);
    await nav("solid");
    // UI-01..05: themes live, accents and zoom, bundled fonts, plot palette per theme, density
    const t = await ev(async () => {
      const cs = () => getComputedStyle(document.documentElement);
      const out = {};
      for (const th of ["dark", "light", "hc-dark", "hc-light"]) { await window.__rs.prefs.set({ theme: th }); await new Promise((r) => setTimeout(r, 120)); out[th] = { bg: cs().getPropertyValue("--bg").trim(), plot1: cs().getPropertyValue("--plot-1").trim(), baseline: cs().getPropertyValue("--baseline").trim() }; }
      await window.__rs.prefs.set({ theme: "dark", accent: "teal" }); await new Promise((r) => setTimeout(r, 120));
      const teal = cs().getPropertyValue("--accent").trim();
      await window.__rs.prefs.set({ accent: "blue", zoom: 1.2 }); await new Promise((r) => setTimeout(r, 120));
      const zoom = cs().getPropertyValue("--zoom").trim();
      await window.__rs.prefs.set({ zoom: 1.0, density: "compact" }); await new Promise((r) => setTimeout(r, 120));
      const dens = document.documentElement.dataset.density;
      await window.__rs.prefs.set({ density: "comfortable" });
      await document.fonts.ready;
      const fonts = [...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family.replace(/"/g, ""));
      const ext = performance.getEntriesByType("resource").filter((r) => /woff2?|ttf/.test(r.name) && new URL(r.name).origin !== location.origin).length;
      return { themes: out, teal, zoom, dens, fonts: [...new Set(fonts)], external_fonts: ext };
    });
    const bgs = new Set(Object.values(t.themes).map((x) => x.bg));
    sweep("UI-01", "four themes switch live (Dark, Light, High contrast dark and light)", bgs.size === 4, t.themes);
    sweep("UI-02", "accent colour and UI zoom change live", /14B8A6/i.test(t.teal) && Math.abs(parseFloat(t.zoom) - 1.2) < 1e-6, { teal: t.teal, zoom: t.zoom });
    sweep("UI-03", "Inter and JetBrains Mono loaded from the app itself", t.fonts.some((f) => /Inter/.test(f)) && t.fonts.some((f) => /JetBrains/.test(f)) && t.external_fonts === 0, t.fonts);
    sweep("UI-04", "plot palette and baseline defined per theme", Object.values(t.themes).every((x) => x.plot1 && x.baseline) && new Set(Object.values(t.themes).map((x) => x.plot1)).size >= 2, t.themes);
    sweep("UI-05", "density comfortable / compact", t.dens === "compact", t.dens);
    // UI-08: the splitter resizes the input column from the keyboard and the layout is saved per page
    await nav("solid");
    const sp = await ev(async () => {
      const s2 = document.querySelector(".layout[data-page='solid'] .splitter");
      if (!s2) return { splitter: false };
      const w0 = +s2.getAttribute("aria-valuenow");
      s2.focus(); s2.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
      await new Promise((r) => setTimeout(r, 600));
      const w1 = +s2.getAttribute("aria-valuenow");
      const p = await (await fetch("/v1/prefs")).json();
      s2.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true }));
      return { splitter: true, w0, w1, saved: JSON.stringify(p.layout || {}).includes("solid") };
    });
    sweep("UI-08", "splitter resizes the input column (keyboard too) and the layout is saved per page", sp.splitter && sp.w1 !== sp.w0 && sp.saved, sp);
    // PRP-02: Propellants flow models (frozen at chamber, frozen at throat, shifting) and the nozzle outputs
    await nav("propellants");
    await waitFor(() => { const pg = window.__rs.shell.pages.get("propellants"); return pg && pg.test; }, null, 15000);
    await ev(async () => { const pg = window.__rs.shell.pages.get("propellants"); await pg.ready; await fetch("/v1/project/inputs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ module: "thermo", inputs: pg.test.state.inp }) }); });
    const pj = await job("/v1/project/solve", { module: "thermo", force: true });
    await refresh();
    await nav("home");
    await nav("propellants");
    await waitFor(() => document.getElementById("prop-stations"), null, 20000);
    const pr = await ev(() => { const t2 = document.body.innerText; const st = (document.getElementById("prop-stations") || {}).innerText || "";
      return { models: ["Shifting", "Frozen (chamber)", "Frozen (throat)"].every((x) => t2.includes(x)), cf: /\bCf\b|thrust coefficient/i.test(st + t2), exit: /Mach/.test(st) && /Exit/.test(st), isp: /Isp/.test(t2) }; });
    pr.solve = pj.state;
    sweep("PRP-02", "nozzle flow: shifting, frozen at chamber or throat; Isp, Cf and exit conditions on the page after a solve", pr.solve === "done" && pr.models && pr.cf && pr.exit && pr.isp, pr);
  });

  // ---------------------------------------------------------------- keyboard-only walkthrough (W1): 0 pointer events, five steps
  await section("keyboard walkthrough", async () => {
    await api("POST", "/v1/project/new", { name: "before the walkthrough" });
    await refresh();
    await nav("home");
    await ev(() => window.__home && window.__home.reload());
    await waitFor(() => document.getElementById("home-ex-knsb-dual-deploy"), null, 15000);
    // the cursor goes where no window of the app is before the recorder starts: a cursor resting over the window gets
    // pointerover/pointerenter from the webview whenever the content under it changes (T18 laptop run 1: 102 such events,
    // no move, press or click). The count itself keeps every pointer event (park_cursor.ps1).
    const cursor = parkCursor();
    log(`cursor: ${JSON.stringify(cursor)}`);
    await sleep(500);
    await ev(() => window.__rsWalk.start());
    const palette = async (text) => { await key("Control+k"); await sleep(400); await page.keyboard.type(text, { delay: 20 }); await sleep(300); await key("Enter"); await sleep(900); };
    // focus moves from the top of the page to the KNSB card with Tab only
    await ev(() => { document.activeElement && document.activeElement.blur && document.activeElement.blur(); const m = document.getElementById("main") || document.body; m.focus && m.focus(); });
    let tabs = 0;
    for (; tabs < 300; tabs++) {
      const id = await ev(() => document.activeElement && document.activeElement.id);
      if (id === "home-ex-knsb-dual-deploy") break;
      await page.keyboard.press("Tab");
    }
    await key("Enter");
    await waitFor(() => window.__rsWalk.state().steps_done.includes("open_example"), null, 20000);
    await waitFor(() => location.hash === "#/solid", null, 10000);
    await sleep(800);
    await key("Control+Enter");
    await waitFor(() => window.__rsWalk.state().steps_done.includes("solve_motor"), null, 300000, 500);
    await palette("Rocket Designer");
    await waitFor(() => window.__rsWalk.state().steps_done.includes("design"), null, 20000);
    await shot("walkthrough", "design", "dark");
    await palette("Go to Flight");
    await sleep(800);
    await key("Control+Enter");
    await waitFor(() => window.__rsWalk.state().steps_done.includes("flight"), null, 300000, 500);
    await palette("Reports");
    await sleep(1000);
    await key("Control+Enter");
    await waitFor(() => window.__rsWalk.state().steps_done.includes("pdf"), null, 120000, 500);
    const st = await ev(() => window.__rsWalk.stop());
    R.keyboard = { pointer_events: st.pointer_events, key_events: st.key_events, steps_done: st.steps_done, pdf_exported: !!st.pdf, pdf: st.pdf, tabs_to_card: tabs,
      events: st.events, pointer_detail: st.pointer_detail, cursor };
    log(`walkthrough: ${JSON.stringify({ p: st.pointer_events, k: st.key_events, steps: st.steps_done, pdf: st.pdf })}`);
    cov("UX-PF1", "keyboard-only walkthrough finished (open example, solve motor, design, flight, PDF)", JSON.stringify(st.steps_done) === JSON.stringify(WALK), st.steps_done);
    cov("SH-09", "keyboard-only walkthrough with 0 pointer events", st.pointer_events === 0 && JSON.stringify(st.steps_done) === JSON.stringify(WALK), { pointer: st.pointer_events, detail: st.pointer_detail });
    await shot("walkthrough", "pdf", "dark");
  });

  // ---------------------------------------------------------------- rendered contrast on every page in all four themes (UI-07, K1)
  await section("contrast", async () => {
    await api("POST", "/v1/examples/open", { id: "l2-generic-j" });
    await job("/v1/flight/solve", {});
    await refresh();
    for (const th of THEMES) {
      await setTheme(th);
      const agg = { samples: 0, lines: 0, skipped: 0, paper_samples: 0, worst_paper: 99, worst_paper_where: "", worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", pages: [], fails: [] };
      for (const id of allPages) {
        await nav(id);
        await settle(QUICK ? 200 : 500);
        const c = await ev(sampleContrast);
        agg.samples += c.texts; agg.lines += c.lines; agg.skipped += c.skipped; agg.pages.push(id);
        agg.paper_samples += c.paper;
        if (c.worst_paper < agg.worst_paper) { agg.worst_paper = c.worst_paper; agg.worst_paper_where = `${id}: ${c.worst_paper_where}`; }
        if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${id}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${id}: ${c.worst_line_where}`; }
        for (const f of c.fails) if (agg.fails.length < 25) agg.fails.push({ page: id, ...f });
      }
      R.contrast[th] = agg;
      log(`contrast ${th}: ${agg.samples} texts, ${agg.lines} outlines, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst outline ${agg.worst_line.toFixed(2)} (${agg.worst_line_where}); report paper ${agg.paper_samples} texts, worst ${agg.worst_paper.toFixed(2)}`);
      cov("UI-07", `contrast in ${th}: text >= 4.5:1, outlines >= 3:1 on every page`, agg.worst_text >= 4.5 && agg.worst_line >= 3, { text: agg.worst_text, line: agg.worst_line, fails: agg.fails.slice(0, 5) });
    }
    await setTheme("dark");
    await nav("flight");
    await themes("flight", "l2_solved", async () => { await nav("flight"); await settle(400); });
  });

  // ---------------------------------------------------------------- finish
  await size(W, H);
  await api("POST", "/v1/project/new", { name: "Untitled" });
  await refresh();
  await nav("home");
  R.http_errors = httpErrors;
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext.length, external_urls: ext.slice(0, 5) };
  cov("HLP-04", "no request left the sidecar's origin during the page run", ext.length === 0, R.requests);
  return R;
}

const closeSoon = (h) => Promise.race([h.close(), sleep(15000)]);

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page);
    fs.writeFileSync(path.join(OUT, "ui", "e2e.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.coverage).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T18: ${R.screenshots.length} screenshots, ${Object.values(R.coverage).flat().length} assertions, ${fails.length} failed; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await closeSoon(handle);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T18: could not run: ${homeOut(String(e.stack || e))}`);
    try { if (handle) await closeSoon(handle); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
