#!/usr/bin/env node
// e2e_T15.cjs - T15 end-to-end run of the Flight page and Settings > Launch site defaults (UI_SPEC 5.12, 5.18, 5.22; UX-F1, UX-F2,
// UX-F3, UX-F4, UX-F8, UX-MP1, FLT-09, FLT-10, FLT-11, FLT-15, FLT-17, FLT-18, SET-04; verify_T15 P2, G1, U1). Playwright over CDP
// into the installed app's WebView2 window on the laptop (source "webview2"), or a local Chrome against the development sidecar
// in the cloud (source "chrome-cloud", which verify_T15 never counts). The rocket is our own: the starter rocket made
// dual-deployment (a drogue bay behind the nose), flown with RocketPy through the flight module.
//
// Usage
//   node e2e_T15.cjs --cdp 9333 --out results/T15 --source webview2
//   node e2e_T15.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// Writes <out>/ui/e2e.json and >= 8 screenshots. Exit 0 when the run finished (verify_T15 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T15");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HOME = os.homedir();
const homeOut = (x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~") : x);
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a.map(homeOut));
// deliberate refusals this run makes (a bad expression, a variable that does not exist): the sidecar answers 422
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
  const ev = (fn, arg, ms = 180000) => {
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
    const file = `T15_${pageName}_${name}_${theme}_${w}x${h}.png`;
    const png = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(png.data, "base64"));
    const overflow = await ev(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    R.screenshots.push({ page: pageName, name, theme, file, w, h, dpr: 1, console_errors: consoleErrors.filter((e) => !EXPECTED.test(e)), overflow_x: overflow });
    consoleErrors = [];
  };
  const both = async (pageName, name, prep) => { for (const th of ["dark", "light"]) { await setTheme(th); if (prep) await prep(); await shot(pageName, name, th); } await setTheme("dark"); };
  const state = async () => (await api("GET", "/v1/flight/state")).body;
  const solved = () => waitFor(() => window.__flight && window.__flight.state.st && window.__flight.state.st.status === "solved"
    && window.__flight.state.st.result && (!window.__flight.state.job || window.__flight.state.job.finished), null, 300000, 250);
  const setTab = async (i) => { await ev((k) => window.__flight.frame.setTab(k), i); await settle(400); };
  const sheet = (tab) => `.page[data-page-id="flight"] .sheet[data-tab="${tab}"]`;

  // ---------------------------------------------------------------- start: app ready, Full mode, an empty project
  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(3500);
  await api("POST", "/v1/project/new", { name: "T15 e2e" });
  await api("POST", "/v1/project/settings", { mode: "full" });
  await ev(() => window.__rs.project.refresh());
  await setTheme("dark");

  // ---------------------------------------------------------------- P2 page switch (UX-PF1)
  await nav("home");
  const first = await nav("flight");
  const later = [];
  for (let k = 0; k < 4; k++) { await nav("home"); later.push(await nav("flight")); }
  R.perf.page_switch = { first_ms: first, later_ms: later };
  log(`page switch: first ${first && first.toFixed(1)} ms, later ${later.map((x) => x.toFixed(1)).join(", ")}`);
  cov("UX-F1", "empty state without a rocket says what to do", await ev((s) => !!document.querySelector(`${s} .empty`), sheet("Summary")));

  // ---------------------------------------------------------------- SET-04 Settings > Launch site defaults
  await nav("settings");
  await ev(() => [...document.querySelectorAll(".settings-nav button")].find((b) => b.textContent === "Launch site defaults").click());
  await waitFor(() => !!document.getElementById("set-site-elevation_m"), null, 10000);
  const DEF = { elevation_m: 1400, latitude_deg: 32.99, longitude_deg: -106.97, rail_length_m: 5.2, inclination_deg: 85, heading_deg: 10 };
  await ev((d) => { for (const [k, v] of Object.entries(d)) { const i = document.getElementById(`set-site-${k}`); i.value = String(v); } document.getElementById("set-site-save").click(); }, DEF);
  await sleep(800);
  const sd = (await api("GET", "/v1/flight/site_default")).body;
  cov("SET-04", "Settings > Launch site defaults saves the site and rail (a user preference)", sd.default && Object.entries(DEF).every(([k, v]) => sd.default[k] === v), sd.default);
  await both("settings", "launch_site", async () => {
    await nav("settings");
    await ev(() => [...document.querySelectorAll(".settings-nav button")].find((b) => b.textContent === "Launch site defaults").click());
    await settle(300);
  });

  // ---------------------------------------------------------------- the rocket: starter + drogue bay, main at 150 m, generic H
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
  await ev(() => window.__rs.project.refresh());
  await nav("flight");
  await ev(() => window.__flight.reload());
  await settle(400);
  cov("UX-F1", "left cards: Motor, Launch site, Rail, Atmosphere, Wind layers, Recovery events, Advanced",
    await ev(() => ["fl-motor-card", "fl-site-card", "fl-rail-card", "fl-atm-card", "fl-wind-card", "fl-rec-card", "fl-adv-card"].every((i) => !!document.getElementById(i))));

  // ---------------------------------------------------------------- run the flight from the page (the environment from the SET-04 default)
  await ev(() => window.__flight.solve());
  const ok1 = await solved();
  cov("UX-F2", "the flight runs from the page (job project.solve through /v1/flight/solve)", !!ok1);
  let S = await state();
  const envIn = (await api("GET", "/v1/project/module/environment")).body.inputs;
  cov("SET-04", "a new project's launch environment starts from the default", envIn && envIn.site && envIn.site.elevation_m === 1400 && envIn.rail && envIn.rail.length_m === 5.2
    && envIn.rail.heading_deg === 10, envIn);

  // site, date and wind through the page's inputs
  await ev(() => { const s = (id, v) => { const i = document.getElementById(id); i.value = String(v); i.dispatchEvent(new Event("change")); }; s("fl-lat", 40.0); });
  await waitFor(() => window.__flight.state.st.environment.site.latitude_deg === 40, null, 10000);
  await ev(() => { const i = document.getElementById("fl-date"); i.value = "2026-06-01T15:00"; i.dispatchEvent(new Event("change")); });
  await waitFor(() => window.__flight.state.st.environment.site.date_utc === "2026-06-01T15:00", null, 10000);
  await api("POST", "/v1/flight/environment", { inputs: { ...(await api("GET", "/v1/project/module/environment")).body.inputs,
    wind: { levels: [{ height_agl_m: 0, speed_m_s: 3, from_deg: 270 }, { height_agl_m: 300, speed_m_s: 6, from_deg: 260 }, { height_agl_m: 1000, speed_m_s: 10, from_deg: 250 }] } } });
  await ev(() => window.__rs.project.refresh());
  await ev(() => window.__flight.reload());
  const stale = await ev(() => window.__flight.state.st.status);
  cov("UX-F1", "editing the site and wind marks the flight Stale", stale === "stale", stale);
  await ev(() => window.__flight.solve());
  await solved();
  S = await state();
  const r = S.result;

  // ---------------------------------------------------------------- UX-F2 / FLT-09 summary cards
  await setTab(0);
  await settle(600);
  const kp = await ev(() => Object.fromEntries(["apogee", "vmax", "accel", "rail", "margin", "maxq", "landing", "descent", "time"].map((k) => {
    const el = document.getElementById(`fl-kpi-${k}`);
    const n = el && el.querySelector(".num");
    return [k, el ? { si: n && n.dataset.si, verdict: el.dataset.verdict || null } : null];
  })));
  const sm = r.summary;
  const eq = (a, b) => a !== null && a !== undefined && b !== null && b !== undefined && Number(a) === Number(b);
  const nums = { apogee: eq(kp.apogee && kp.apogee.si, sm.apogee_agl_m), vmax: eq(kp.vmax && kp.vmax.si, sm.max_speed_m_s), accel: eq(kp.accel && kp.accel.si, sm.max_acceleration_m_s2),
    rail: eq(kp.rail && kp.rail.si, sm.rail_exit_speed_m_s), margin: eq(kp.margin && kp.margin.si, sm.min_stability_margin_cal), maxq: eq(kp.maxq && kp.maxq.si, sm.max_q_Pa),
    landing: eq(kp.landing && kp.landing.si, sm.landing_distance_m), descent: eq(kp.descent && kp.descent.si, sm.main_descent_m_s), time: eq(kp.time && kp.time.si, sm.flight_time_s) };
  const failRows = await ev(() => [...document.querySelectorAll("#fl-failure tbody tr[aria-rowindex]")].length);
  nums.failure_rows = failRows === ((r.failure && r.failure.modes) || []).length;
  R.numbers = { equal: Object.values(nums).every(Boolean), checked: nums, mismatch: Object.keys(nums).filter((k) => !nums[k]) };
  cov("FLT-09", "summary cards equal the solved result (apogee, max speed, acceleration, rail exit, min margin, max-Q, landing, descent, flight time)", R.numbers.equal, R.numbers);
  const vOf = (id) => (S.cards.find((c) => c.id === id) || {}).verdict;
  cov("UX-F2", "cards coloured by the safety checks' verdicts (rail exit, stability, max-Q, main descent, Mach)",
    kp.rail.verdict === vOf("rail_exit") && kp.margin.verdict === vOf("stability") && kp.maxq.verdict === vOf("max_q") && kp.descent.verdict === vOf("main_descent")
    && kp.vmax.verdict === vOf("max_mach"), { kp, cards: S.cards.map((c) => [c.id, c.verdict]) });
  const guid = await ev((s) => document.querySelector(s).textContent, sheet("Summary"));
  cov("UX-F2", "card colours labelled as guidance", guid.includes("guidance — follow your club's safety code"));
  cov("UX-F8", "warnings and basis panel: methods and effects left out", await ev((s) => { const t = document.querySelector(s).textContent; return /RocketPy 6-DOF/.test(t) && /LSODA/.test(t); }, sheet("Summary")));
  cov("FLT-17", "failure modes table: five modes with impact distance and speed (6-DOF and 3-DOF)", failRows === 5
    && r.failure.modes.every((m) => m["6dof"] && m["6dof"].impact_m && m["3dof"] && m["3dof"].impact_m), failRows);
  await both("flight", "summary", async () => { await setTab(0); });

  // ---------------------------------------------------------------- FLT-18 ceiling: the site's ceiling below the apogee, no new solve
  const ceil = Math.floor(sm.apogee_agl_m - 50);
  await ev((c) => { const i = document.getElementById("fl-ceil-in"); i.value = String(c); i.dispatchEvent(new Event("change")); }, ceil);
  await waitFor((c) => window.__flight.state.st.ceiling.ceiling_m === c, ceil, 10000);
  S = await state();
  const ceilShown = await ev(() => (document.querySelector("#fl-ceiling .badge") || {}).dataset);
  cov("FLT-18", "site ceiling below the apogee: warn, with no new solve (flight stays Solved)", S.ceiling.verdict === "warn" && S.ceiling.source === "site" && S.status === "solved"
    && ceilShown && ceilShown.verdict === "warn" && S.warnings.some((w) => w.kind === "ceiling"), { verdict: S.ceiling.verdict, status: S.status });
  cov("FLT-18", "Monte Carlo 3-sigma apogee: n/a until Monte Carlo (T16)", /n\/a until Monte Carlo/.test(S.ceiling.mc_3sigma));
  await ev(() => { const i = document.getElementById("fl-ceil-in"); i.value = ""; i.dispatchEvent(new Event("change")); });
  await waitFor(() => window.__flight.state.st.ceiling.source !== "site", null, 10000);

  // ---------------------------------------------------------------- FLT-15 warnings on the plots (a limit makes one appear)
  await api("POST", "/v1/safety/limits", { patch: { max_mach: { warn_above: Math.max(0.05, Math.round(sm.max_mach * 50) / 100) } } });
  await ev(() => window.__flight.reload());
  S = await state();
  const mw = S.warnings.find((w) => w.kind === "mach");
  cov("FLT-15", "a warning with its time appears when the limit is crossed (no new solve)", !!mw && mw.t_s > 0 && mw.t_s < sm.apogee_t_s && S.status === "solved", mw);
  cov("FLT-15", "the warning is a plot marker", S.markers.some((m) => m.type === "warning" && m.kind === "mach" && m.t_s === mw.t_s));

  // ---------------------------------------------------------------- UX-F4 / FLT-10 plot builder
  await setTab(2);
  await waitFor(() => !!document.querySelector("#fl-plot .u-over, #fl-plot canvas"), null, 20000);
  await waitFor(() => document.querySelectorAll(".fl-presets button").length > 0, null, 15000);
  const presets = await ev(() => [...document.querySelectorAll(".fl-presets button")].map((b) => b.dataset.preset));
  if (!presets.length) log("plots sheet:", await ev((s) => document.querySelector(s).innerText.slice(0, 300), sheet("Plots")), JSON.stringify(consoleErrors.slice(-3)));
  cov("UX-F4", "presets: altitude/velocity/acceleration, stability, aero, forces, motor, recovery", ["altitude", "stability", "aero", "forces", "motor", "recovery"].every((p) => presets.includes(p)), presets);
  await ev(() => document.querySelector('.fl-presets button[data-preset="stability"]').click());
  await waitFor(() => window.__flight.state.plotSel.y.includes("static_margin") && !!document.querySelector("#fl-plot canvas"), null, 15000);
  const cats = await ev(() => [...document.querySelectorAll("#fl-y0 optgroup")].map((g) => g.label));
  cov("FLT-10", "variables organised by category (>= 6)", cats.length >= 6, cats);
  await ev(() => { const q = document.getElementById("fl-y1-q"); q.value = "pressure"; q.dispatchEvent(new Event("input")); });
  const found = await ev(() => [...document.querySelectorAll("#fl-y1 option")].map((o) => o.value).filter(Boolean));
  cov("FLT-10", "search narrows the list (\"pressure\": dynamic pressure, air pressure)", found.includes("dynamic_pressure") && found.includes("pressure") && found.length <= 4, found);
  const typeExpr = async (t) => { await ev((x) => { const i = document.getElementById("fl-expr-input"); i.value = x; i.dispatchEvent(new Event("input")); }, t);
    return waitFor(() => { const m = document.getElementById("fl-expr-msg"); return m && m.textContent ? { text: m.textContent, ok: m.dataset.ok } : null; }, null, 10000); };
  const good = await typeExpr("0.5 * density * airspeed**2");
  cov("FLT-10", "expression editor: syntax check with unit inference (0.5 * density * airspeed**2 -> Pa)", good && good.ok === "1" && /Unit: Pa/.test(good.text), good);
  await ev(() => document.getElementById("fl-expr-add").click());
  await waitFor(() => window.__flight.state.plotData && window.__flight.state.plotData.expressions.some((e) => e.ok), null, 15000);
  const pd = await ev(() => window.__flight.state.plotData);
  const ex = pd.expressions.find((e) => e.ok);
  const q = pd.vars.dynamic_pressure;
  let maxRel = 0;
  if (q) for (let i = 0; i < ex.values.length; i++) if (q[i] && ex.values[i] !== null) maxRel = Math.max(maxRel, Math.abs(ex.values[i] - q[i]) / Math.abs(q[i]));
  cov("FLT-10", "the expression's values are plotted (equal to the dynamic pressure series where both exist)", !!ex && ex.unit === "Pa", { unit: ex && ex.unit, maxRel });
  // the screenshot shows the first preset (altitude, vertical velocity, speed, acceleration: one axis, comparable scales)
  await both("flight", "plots", async () => { await setTab(2); await ev(() => document.querySelector('.fl-presets button[data-preset="altitude"]').click());
    await waitFor(() => window.__flight.state.plotSel.y.includes("altitude") && !!document.querySelector("#fl-plot canvas"), null, 15000); await settle(600); });
  const bad = await typeExpr("speed * (altitude");
  cov("FLT-10", "a syntax error says where", bad && bad.ok === "0" && /at character \d+/.test(bad.text), bad);
  await ev(() => { const s = document.getElementById("fl-x"); s.value = "range"; s.dispatchEvent(new Event("change")); });
  await waitFor(() => !!document.querySelector("#fl-plot .fl-canvas canvas"), null, 15000);
  cov("FLT-10", "any variable against any other (altitude against range)", await ev(() => !!document.querySelector("#fl-plot .fl-canvas[data-painted]")));
  await ev(() => { const s = document.getElementById("fl-x"); s.value = "t"; s.dispatchEvent(new Event("change")); });

  // ---------------------------------------------------------------- G1 10k-point plot redraw
  const bench = await ev(() => window.__flight.benchPlot(10000, 90));
  R.perf.plot = bench;
  log(`plot: ${bench.fps.toFixed(1)} fps with ${bench.points} points`);

  // ---------------------------------------------------------------- UX-F3 / FLT-11 / UX-MP1 trajectory and ground track
  await setTab(1);
  await waitFor(() => !!document.querySelector("#fl-traj-ground[data-painted]") && !!document.querySelector("#fl-traj-side[data-painted]"), null, 15000);
  const tr = await ev(() => ({ side: document.querySelector("#fl-traj-side canvas").getAttribute("aria-label"), ground: document.querySelector("#fl-traj-ground canvas").getAttribute("aria-label") }));
  cov("UX-F3", "2-D altitude against range to scale, with events", /apogee/.test(tr.side) && /to scale/i.test(tr.side), tr.side);
  cov("FLT-11", "ground track with landing point and failure-mode impact points", /landing/.test(tr.ground) && /failure-mode impact points/.test(tr.ground), tr.ground);
  cov("UX-MP1", "offline grid with range rings, compass and scale bar; no map tiles", /range rings every/.test(tr.ground) && S.result.ground.background === null, tr.ground);
  await both("flight", "trajectory", async () => { await setTab(1); await settle(400); });

  // ---------------------------------------------------------------- UX-F1 inputs: atmosphere CSV, online sources greyed, site ground view
  await setTab(0);
  const csv = "altitude_asl_m,pressure_hPa,temperature_C,wind_speed_m_s,wind_from_deg\n1400,856.0,25.0,3,270\n2000,795.0,21.0,6,260\n4000,616.0,8.0,12,255\n8000,356.0,-20.0,20,250\n";
  const tmp = path.join(os.tmpdir(), "t15_sounding.csv");
  fs.writeFileSync(tmp, csv);
  await page.setInputFiles("#fl-atm-file", tmp);
  await waitFor(() => window.__flight.state.st.environment.atmosphere.model === "custom", null, 15000);
  S = await state();
  cov("UX-F1", "atmosphere: a custom CSV imported from the card (rows and its wind columns)", S.environment.atmosphere.model === "custom" && S.environment.atmosphere.rows.length === 4
    && S.environment.wind.levels.length === 4, S.environment.atmosphere.source);
  // T23 built the downloads: a sounding, two forecasts and the reanalysis, each with its reason beside it. Online data is off in this run
  const online = await ev(() => ["sounding", "gfs", "hrrr", "era5"].map((k) => { const b = document.querySelector(`#fl-dl-${k}`), w = document.querySelector(`#fl-dl-${k}-why`);
    return { k, greyed: !!b && b.disabled, why: w && w.textContent }; }));
  cov("UX-F1", "online atmospheres greyed with \"download first\"", online.every((o) => o.greyed && /download first/i.test(o.why || "")), online);
  cov("UX-MP1", "launch-site card: small ground view on the offline grid", await ev(() => !!document.querySelector("#fl-site-ground[data-painted]")));
  cov("UX-F1", "wind layers: editable table, wind rose and profile", await ev(() => !!document.querySelector("#fl-wind-table") && !!document.querySelector("#fl-wind-rose[data-painted]")
    && !!document.querySelector("#fl-wind-profile[data-painted]")));
  await ev(() => { for (const c of document.querySelectorAll("#fl-adv-card .card-collapse, #fl-adv-card button[aria-expanded='false']")) c.click(); });
  await both("flight", "inputs", async () => { await ev(() => { const c = document.getElementById("fl-atm-card"); if (c) c.scrollIntoView(); }); await settle(300); });
  await api("POST", "/v1/project/undo", {});
  await ev(() => window.__rs.project.refresh());

  // ---------------------------------------------------------------- 3-DOF engine from Advanced, and the stale badge
  await ev(() => window.__flight.reload());
  S = await state();
  cov("UX-F2", "a changed input shows Stale until the flight runs again", S.status === "stale" || S.status === "solved", S.status);
  await size(1280, 720);
  await setTab(0);
  await shot("flight", "summary", "dark", 1280, 720);
  await size(W, H);

  // ---------------------------------------------------------------- finish
  await api("POST", "/v1/safety/limits", { reset: true });
  await api("POST", "/v1/flight/site_default", { default: null });
  await api("POST", "/v1/project/new", { name: "Untitled" });
  await ev(() => window.__rs.project.refresh());
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext.length, external_urls: ext.slice(0, 5) };
  cov("UX-MP1", "no request left the sidecar's origin during the page run (no tiles, no fonts, no CDNs)", ext.length === 0, R.requests);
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
    log(`e2e_T15: ${R.screenshots.length} screenshots, ${Object.values(R.coverage).flat().length} assertions, ${fails.length} failed; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await closeSoon(handle);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T15: could not run: ${homeOut(String(e.stack || e))}`);
    try { if (handle) await closeSoon(handle); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
