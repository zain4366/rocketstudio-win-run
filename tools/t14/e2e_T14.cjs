#!/usr/bin/env node
// e2e_T14.cjs - T14 end-to-end run of Structures & Recovery and Settings > Safety checks (UI_SPEC 5.11, 5.18; UX-SR3, UX-SR4,
// SET-09, STR-04, STR-05, STR-08; verify_T14 P1, U1). Playwright over CDP into the installed app's WebView2 window on the
// laptop (source "webview2"), or a local Chrome against the development sidecar in the cloud (source "chrome-cloud", which
// verify_T14 never counts). The rocket is our own: the starter rocket made dual-deployment (a drogue bay behind the nose).
//
// Usage
//   node e2e_T14.cjs --cdp 9333 --out results/T14 --source webview2
//   node e2e_T14.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// Writes <out>/ui/e2e.json and >= 8 screenshots. Exit 0 when the run finished (verify_T14 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T14");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HOME = os.homedir();
const homeOut = (x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~") : x);
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a.map(homeOut));
// deliberate refusals this run makes (a limit out of range): the sidecar answers 422
const EXPECTED = /422 \(Unprocessable/;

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
  const ev = (fn, arg, ms = 60000) => {
    let t;
    return Promise.race([page.evaluate(fn, arg).finally(() => clearTimeout(t)),
      new Promise((_, rej) => { t = setTimeout(() => rej(new Error(`page call timed out after ${ms} ms: ${String(fn).replace(/\s+/g, " ").slice(0, 120)}`)), ms); })]);
  };
  let consoleErrors = [];
  const allErrors = [];
  page.on("console", (m) => { if (m.type() === "error") { consoleErrors.push(m.text()); allErrors.push(m.text()); } });
  page.on("pageerror", (e) => { consoleErrors.push(`pageerror: ${e.message}`); allErrors.push(`pageerror: ${e.message}`); });
  const requests = [];
  page.on("request", (r) => requests.push(r.url()));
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
  const waitFor = async (fn, arg, ms = 60000, step = 100) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { const v = await ev(fn, arg); if (v) return v; await sleep(step); }
    return null;
  };
  const settle = async (ms = 600) => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(ms); };
  const setTheme = async (theme) => { await ev((t) => window.__rs.prefs.set({ theme: t }), theme); await sleep(500); };
  const shot = async (pageName, name, theme, w = W, h = H) => {
    await ev(() => { const a = document.activeElement; if (a && a.blur && !a.closest(".modal")) a.blur(); });
    await settle(800);
    const file = `T14_${pageName}_${name}_${theme}_${w}x${h}.png`;
    const png = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(png.data, "base64"));
    const overflow = await ev(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    R.screenshots.push({ page: pageName, name, theme, file, w, h, dpr: 1, console_errors: consoleErrors.filter((e) => !EXPECTED.test(e)), overflow_x: overflow });
    consoleErrors = [];
  };
  const state = async () => (await api("GET", "/v1/recovery/state")).body;
  const solved = () => waitFor(() => window.__structures && window.__structures.state.st && window.__structures.state.st.status === "solved"
    && window.__structures.state.st.result && (!window.__structures.state.job || window.__structures.state.job.finished), null, 120000, 200);
  const sheetOf = (tab) => `.page[data-page-id="structures"] .sheet[data-tab="${tab}"]`;
  const setTab = async (i) => { await ev((k) => window.__structures.frame.setTab(k), i); await settle(300); };

  // ---------------------------------------------------------------- start: app ready, Full mode, a dual-deployment rocket
  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(3500);                                               // the idle prefetch of page code (main.js) has run
  await api("POST", "/v1/project/new", { name: "T14 e2e" });
  await api("POST", "/v1/project/settings", { mode: "full" });
  await ev(() => window.__rs.project.refresh());
  await setTheme("dark");

  // ---------------------------------------------------------------- P1 page switch (UX-PF1): first visit, then later visits
  await nav("home");
  const first = await nav("structures");
  const later = [];
  for (let k = 0; k < 4; k++) { await nav("home"); later.push(await nav("structures")); }
  R.perf.page_switch = { first_ms: first, later_ms: later };
  log(`page switch: first ${first && first.toFixed(1)} ms, later ${later.map((x) => x.toFixed(1)).join(", ")}`);
  cov("UX-SR3", "empty state without a rocket says what to do", await ev(() => !!document.querySelector('.page[data-page-id="structures"] .sheet[data-tab="Recovery"] .empty')));

  // the rocket: starter + drogue bay with a drogue, the starter's chute as the main at 150 m, the bundled generic H
  let st = (await api("POST", "/v1/design/new", { kind: "starter" })).body;
  st = (await api("POST", "/v1/design/motor", { mount_id: st.mounts[0].id, key: "generic:generic-h" })).body;
  const sid = st.design.rocket.children[0].id;
  const main = st.design.rocket.children[0].children.flatMap((c) => c.children || []).find((c) => c.type === "parachute");
  const bay = (await api("POST", "/v1/design/edit", { command: { op: "add", type: "body_tube", parent: sid, index: 1,
    fields: { name: "Drogue bay", outer_radius_m: 0.0275, length_m: 0.3, thickness_m: 0.001 } } })).body;
  await api("POST", "/v1/design/edit", { command: { op: "add", type: "parachute", parent: bay.info.id, fields: { name: "Drogue", diameter_m: 0.3,
    deploy: { event: "apogee", altitude_m: 0, delay_s: 0 } } } });
  await api("POST", "/v1/design/edit", { commands: [{ op: "set", id: main.id, path: "name", value: "Main" }, { op: "set", id: main.id, path: "diameter_m", value: 0.9 },
    { op: "set", id: main.id, path: "deploy", value: { event: "altitude", altitude_m: 150, delay_s: 0 } }] });
  await api("POST", "/v1/recovery/environment", { inputs: { rail: { length_m: 2.0 }, wind: { levels: [{ height_agl_m: 0, speed_m_s: 3, from_deg: 270 },
    { height_agl_m: 300, speed_m_s: 6, from_deg: 260 }, { height_agl_m: 1000, speed_m_s: 10, from_deg: 250 }] } } });
  await ev(() => window.__rs.project.refresh());
  await nav("home");
  later.push(await nav("structures"));
  await ev(() => window.__structures.reload());
  await settle(500);

  // ---------------------------------------------------------------- solve through the page (the primary button's job)
  await ev(() => window.__structures.solve());
  const ok = await solved();
  cov("UX-SR3", "recovery solves from the page (job project.solve through /v1/recovery/solve)", !!ok);
  await settle(800);
  let S = await state();
  const r = S.result || {};

  // ---------------------------------------------------------------- UX-SR3 Recovery sheet
  const tl = await ev((sel) => [...document.querySelectorAll(`${sel} #sr-timeline .sr-tl-mark`)].map((m) => m.dataset.kind), sheetOf("Recovery"));
  cov("UX-SR3", "event timeline bar: lift-off, burnout, apogee, drogue, main, landing in order",
    ["launch", "burnout", "apogee", "drogue", "main", "landing"].every((k) => tl.includes(k)) && tl[0] === "launch" && tl[tl.length - 1] === "landing", tl);
  const kpis = await ev(() => Object.fromEntries(["apogee", "drogue", "main", "deploy"].map((k) => {
    const el = document.querySelector(`#sr-kpi-${k} .num`);
    return [k, el ? { si: el.dataset.si, text: el.textContent } : null];
  })));
  const eq = (a, b) => a !== null && a !== undefined && b !== null && b !== undefined && Number(a) === Number(b);
  const numbers = { apogee: eq(kpis.apogee && kpis.apogee.si, r.ascent && r.ascent.apogee_m), drogue: eq(kpis.drogue && kpis.drogue.si, r.descent && r.descent.drogue_rate_m_s),
    main: eq(kpis.main && kpis.main.si, r.descent && r.descent.main_rate_m_s), deploy: eq(kpis.deploy && kpis.deploy.si, r.measures && r.measures.main_deploy_m_s) };
  const partsShown = await ev(() => [...document.querySelectorAll("#sr-parts tbody tr[aria-rowindex]")].length);
  numbers.parts = partsShown === ((r.landing && r.landing.parts) || []).length;
  R.numbers = { equal: Object.values(numbers).every(Boolean), checked: numbers, mismatch: Object.keys(numbers).filter((k) => !numbers[k]) };
  cov("UX-SR3", "descent-rate readouts and KPIs equal the solved result (apogee, drogue, main, main deployment speed, parts)", R.numbers.equal, R.numbers);
  const rates = await ev(() => ({ d: (document.getElementById("sr-rate-drogue") || {}).textContent, m: (document.getElementById("sr-rate-main") || {}).textContent }));
  cov("STR-04", "dual deployment shown: drogue and main descent rates", r.deployment === "dual" && !/—/.test(rates.d) && !/—/.test(rates.m), { rates, deployment: r.deployment });
  // the sizing calculator card (stateless route)
  const sz = (await api("POST", "/v1/recovery/size", { mass_kg: S.result.descent_mass_kg, rate_m_s: 5, cd: 0.8, altitude_m: 0 })).body;
  await ev(() => { const i = document.getElementById("sr-size-rate_m_s"); i.value = "5"; i.dispatchEvent(new Event("change")); });
  const want = Number(sz.diameter_m).toPrecision(4);
  const sizeOut = (await waitFor((w) => { const e = document.getElementById("sr-size-d"); return e && e.textContent.startsWith(w) ? e.textContent : null; }, want, 10000))
    || await ev(() => (document.getElementById("sr-size-d") || {}).textContent);
  cov("UX-SR3", "parachute sizing calculator card: diameter for a 5 m/s target from the sizing route, with the guideline's verdict",
    !!sizeOut && sizeOut.startsWith(Number(sz.diameter_m).toPrecision(4)), { shown: sizeOut, route: sz && sz.diameter_m });
  const chargeTxt = await ev(() => (document.querySelector('#sr-kpis') ? [...document.querySelectorAll(".sr-charge")].map((e) => e.textContent).join(" | ") : ""));
  const bpShown = await ev(() => [...document.querySelectorAll('.sr-charge [data-charge="bp"]')].map((e) => e.textContent));
  cov("UX-SR3", "ejection-charge estimate card with the ground-test note", /ground-test it/.test(chargeTxt) && bpShown.length === (r.joints || []).length, { bpShown });
  cov("STR-05", "each bay's black-powder and CO2 charge shown, labelled 'estimate — ground-test it'", bpShown.length >= 2 && bpShown.every((t) => / g$/.test(t))
    && (r.joints || []).every((j) => j.charge.label === "estimate — ground-test it"), bpShown);
  await shot("structures", "recovery", "dark");
  await setTheme("light");
  await shot("structures", "recovery", "light");
  await setTheme("dark");

  // ---------------------------------------------------------------- STR-04 a deployment edited from the page, per configuration
  const mainDev = S.devices.find((d) => d.name === "Main");
  await ev(([id]) => { const s = document.getElementById(`sr-scope-${id}`); s.value = "cfg"; s.dispatchEvent(new Event("change")); }, [mainDev.id]);
  await waitFor((id) => { const s = window.__structures.state.st; const d = s && s.devices.find((x) => x.id === id); return d && d.per_configuration; }, mainDev.id, 10000);
  await settle(300);
  await ev(([id]) => { const a = document.getElementById(`sr-alt-${id}`); a.value = "200"; a.dispatchEvent(new Event("change")); }, [mainDev.id]);
  await waitFor(() => window.__structures.state.st && window.__structures.state.st.status === "stale", null, 10000);
  await ev(() => window.__structures.solve());
  await solved();
  S = await state();
  const md = S.result.events.devices.find((d) => d.name === "Main");
  cov("STR-04", "main deployment altitude edited on the page (this configuration) deploys at 200 m", Math.abs(md.altitude_agl_m - 200) < 1e-6
    && S.devices.find((d) => d.name === "Main").per_configuration === true, md);

  // ---------------------------------------------------------------- UX-SR4 Safety checks
  await setTab(3);
  const cards = await ev(() => [...document.querySelectorAll("#sr-checks .sr-check")].map((c) => ({ id: c.dataset.check, verdict: c.dataset.verdict,
    value: (c.querySelector('[data-role="value"]') || {}).textContent, limit: (c.querySelector('[data-role="limit"]') || {}).textContent,
    badge: !!c.querySelector(".badge"), edit: !!c.querySelector(".link-btn") })));
  const ids = ["stability", "rail_exit", "thrust_weight", "max_mach", "max_q", "main_descent", "drogue_descent", "landing_ke", "main_deploy_speed", "altitude_ceiling", "motor_class"];
  cov("UX-SR4", "a card per guideline with value, limit, pass/warn badge and an Edit limit link", ids.every((i) => cards.some((c) => c.id === i && c.badge && c.edit && c.limit)), cards.map((c) => c.id));
  cov("UX-SR4", "verdicts on the page equal the sidecar's", cards.every((c) => (S.checks.find((x) => x.id === c.id) || {}).verdict === c.verdict));
  const guidance = await ev(() => document.querySelector(".page[data-page-id='structures'] .sheet[data-tab='Safety checks']").textContent);
  cov("STR-08", "labelled 'guidance — follow your club's safety code'", guidance.includes("guidance — follow your club's safety code"));
  cov("STR-08", "max-Q and motor class against the flyer's level are checks", cards.some((c) => c.id === "max_q") && cards.some((c) => c.id === "motor_class"));
  await shot("structures", "safety", "dark");
  await setTheme("light");
  await shot("structures", "safety", "light");
  await setTheme("dark");

  // ---------------------------------------------------------------- SET-09 Settings > Safety checks: change a limit, the verdict follows
  const rail = S.checks.find((c) => c.id === "rail_exit");
  await ev(() => document.querySelector('#sr-checks [data-check="rail_exit"] .link-btn').click());
  await waitFor(() => !!document.getElementById("set-lim-rail_exit-min_m_s"), null, 10000);
  await settle(400);
  const focused = await ev(() => !!document.querySelector('.sl-row.focus[data-check="rail_exit"]'));
  cov("SET-09", "Edit limit opens Settings > Safety checks at that check", focused);
  const newMin = Math.ceil(rail.value) + 1;
  await ev((v) => { const i = document.getElementById("set-lim-rail_exit-min_m_s"); i.value = String(v); i.dispatchEvent(new Event("change")); }, newMin);
  await waitFor(async () => true, null, 1000);
  await sleep(600);
  const lim = (await api("GET", "/v1/safety/limits")).body;
  cov("SET-09", "the limit is stored in the project (only what was changed)", lim.stored && lim.stored.rail_exit && lim.stored.rail_exit.min_m_s === newMin
    && Object.keys(lim.stored).length === 1, lim.stored);
  await ev(() => { const i = document.getElementById("set-lim-motor_class-level"); i.value = "L1"; i.dispatchEvent(new Event("change")); });
  await sleep(600);
  await shot("settings", "safety", "dark");
  await setTheme("light");
  await shot("settings", "safety", "light");
  await setTheme("dark");
  await nav("structures");
  await ev(() => window.__structures.reload());
  await setTab(3);
  const after = await ev(() => Object.fromEntries([...document.querySelectorAll("#sr-checks .sr-check")].map((c) => [c.dataset.check, c.dataset.verdict])));
  const stAfter = await state();
  cov("SET-09", "rail-exit verdict follows the changed limit without a solve (warn), motor class checked for L1", after.rail_exit === "warn"
    && after.motor_class === (stAfter.checks.find((c) => c.id === "motor_class") || {}).verdict && after.motor_class !== "na" && stAfter.status === "solved", after);
  const bad = await api("POST", "/v1/safety/limits", { patch: { rail_exit: { min_m_s: -3 } } });
  cov("SET-09", "a limit out of range is refused with the field named", bad.status === 422 && bad.body && bad.body.field === "rail_exit.min_m_s", bad.body);

  // ---------------------------------------------------------------- SET-09 the Rocket Designer's stability bar follows the same limit
  const m = (await api("POST", "/v1/design/live", { nocache: true })).body.margin_cal;
  await api("POST", "/v1/safety/limits", { patch: { stability: { min_cal: Math.round((m + 0.4) * 100) / 100, max_cal: Math.round((m + 2) * 100) / 100 } } });
  await nav("designer");
  await ev(() => window.__designer && window.__designer.load && window.__designer.load());
  const bar = await waitFor((v) => { const e = document.getElementById("rd-stab"); const s = document.getElementById("rd-stab-value");
    return e && s && (e.getAttribute("aria-label") || "").includes(String(v)) ? { label: e.getAttribute("aria-label"), status: s.dataset.status, text: s.textContent } : null; },
  Math.round((m + 0.4) * 100) / 100, 15000);
  cov("SET-09", "Rocket Designer stability bar: zones and colour from the changed SET-09 limit (amber below its minimum)", !!bar && bar.status === "amber" && /below the/.test(bar.text), bar);
  await shot("designer", "stability_limit", "dark");
  await setTheme("light");
  await shot("designer", "stability_limit", "light");
  await setTheme("dark");
  await api("POST", "/v1/safety/limits", { reset: true });
  const doc = (await api("GET", "/v1/project/document")).body.text;
  cov("SET-09", "Reset section: no safety limits left in the project file", !doc.includes('"safety"'));

  // ---------------------------------------------------------------- finish
  await api("POST", "/v1/project/new", { name: "Untitled" });
  await ev(() => window.__rs.project.refresh());
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext.length, external_urls: ext.slice(0, 5) };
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
    log(`e2e_T14: ${R.screenshots.length} screenshots, ${Object.values(R.coverage).flat().length} assertions, ${fails.length} failed; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await closeSoon(handle);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T14: could not run: ${homeOut(String(e.stack || e))}`);
    try { if (handle) await closeSoon(handle); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
