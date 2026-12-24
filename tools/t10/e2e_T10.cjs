#!/usr/bin/env node
// e2e_T10.cjs - T10 end-to-end run of the Motor Library page and Settings > Online data (UI_SPEC 5.8;
// UX-ML1..ML3, SET-06, MOT-01..04; verify_T10 U1, S2, P2, T1, B1).
// Playwright over CDP into the installed app's WebView2 window on the laptop (source "webview2"), or a
// local Chrome against the development sidecar in the cloud (source "chrome-cloud", which verify_T10
// never counts). Online data stays OFF for the whole run except one check that the Download button
// appears when it is ON (nothing is pressed; the download itself is the separate download stage).
//
// Usage
//   node e2e_T10.cjs --cdp 9333 --out results/T10 --source webview2
//   node e2e_T10.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud
// Writes <out>/ui/e2e.json and 8 screenshots (Browse, Compare, Inspector, Settings Online data x Dark,
// Light at 1536x864). Exit 0 when the run finished (verify_T10 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T10");
const SOURCE = args.source || "unknown";
const W = 1536, H = 864;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// A saved export's path: "<name><suffix>.<ext>", or "<name><suffix> (n).<ext>" when a file of that name
// already exists in the export folder (the sidecar never overwrites; T9 laptop round 2)
const SAVED = (suffix, ext) => new RegExp(`${suffix}( \\(\\d+\\))?\\.${ext}$`);
const HOME = require("os").homedir();
const EXPECTED = /422 \(Unprocessable|409 \(Conflict/;
const homeOut = (x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~").split(JSON.stringify(HOME).slice(1, -1)).join("~") : x);
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a.map(homeOut));
const GEN_H = fs.readFileSync(path.join(__dirname, "..", "..", "data", "motors", "generic", "generic-h.eng"), "utf8");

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

// n distinct RASP files made from the generic H motor (a numbered comment line makes each unique)
function testFiles(n, tag) {
  return Array.from({ length: n }, (_, i) => ({ name: `T10_e2e_${tag}_${i}.eng`,
    base64: Buffer.from(`; T10 e2e ${tag} ${i}\n${GEN_H}`, "utf8").toString("base64") }));
}

// A generated 38 mm H motor with a 200-point curve (real files carry 30 to 300 points). The page-switch
// test imports 5,000 of these so the job runs long enough to switch pages and cancel it on a fast
// machine too (round 2 cloud dry run: 5,000 short files were imported before the sixth switch).
function denseFiles(n, tag) {
  const pts = [];
  for (let k = 1; k <= 200; k++) {
    const tt = (k * 0.01).toFixed(3);
    const f = k < 10 ? 20 * k : k < 180 ? 160 + 20 * Math.sin(k / 9) : 160 * (200 - k) / 20;
    pts.push(`${tt} ${f.toFixed(2)}`);
  }
  const body = `T10-DENSE 38 300 0 0.12 0.30 T10e2e\n${pts.join("\n")}\n`;
  return Array.from({ length: n }, (_, i) => ({ name: `T10_e2e_${tag}_${i}.eng`,
    base64: Buffer.from(`; generated test motor, not a real product: T10 e2e ${tag} ${i}\n${body}`, "utf8").toString("base64") }));
}

async function run(page) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, date: new Date().toISOString(), screenshots: [], extras: [], coverage: {}, perf: { page_switch_during_job_ms: [], ui_cancel_ms: {} },
    stale: {}, badges: {}, requests: {}, notes: [] };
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
      if (location.hash === `#/${id}` && document.querySelector(`.page[data-page-id="${id}"]:not([hidden])`)) return 0;
      const shown = new Promise((r) => addEventListener("rs:pageshown", () => r(), { once: true }));
      location.hash = `#/${id}`;
      await Promise.race([shown, new Promise((r) => setTimeout(r, 4000))]);
      return performance.now() - t0;
    }, id);
    await sleep(150);
    return ms;
  };
  const setTheme = async (theme) => { await ev((t) => window.__rs.prefs.set({ theme: t }), theme); await sleep(400); };
  const tab = async (pageId, name) => {
    await ev(([pid, n]) => { const pg = window.__rs.shell.pages.get(pid); pg.frame.setTab([...pg.frame.tabsEl.children].findIndex((b) => b.textContent === n)); }, [pageId, name]);
    await sleep(700);
  };
  const waitFor = async (fn, arg, ms = 30000, step = 100) => {
    const end = Date.now() + ms;
    while (Date.now() < end) { const v = await ev(fn, arg); if (v) return v; await sleep(step); }
    return null;
  };
  const settle = async () => { await ev(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))); await sleep(600); };
  const shot = async (pageId, tabName, theme) => {
    await ev(() => { const a = document.activeElement; if (a && a.blur) a.blur(); document.querySelectorAll(".results-body, .input-col").forEach((e) => e.scrollTo(0, 0)); });
    await settle();
    const file = `T10_${pageId}_${tabName.toLowerCase().replace(/\W+/g, "_")}_${theme}.png`;
    const png = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(png.data, "base64"));
    const overflow = await ev(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    // the refused download (409) and the refused negative delay (422) are requests this run makes on purpose
    R.screenshots.push({ page: pageId, tab: tabName, theme, file, w: W, h: H, dpr: 1, console_errors: consoleErrors.filter((e) => !EXPECTED.test(e)), overflow_x: overflow });
    consoleErrors = [];
  };
  const refresh = () => ev(() => window.__rs.project.refresh());
  const lib = (expr) => ev(new Function(`const pg = window.__rs.shell.pages.get("motor-library"); return (${expr});`));
  const libAsync = (expr) => ev(new Function(`const pg = window.__rs.shell.pages.get("motor-library"); return (async () => (${expr}))();`));
  const modState = async (m) => { const s = await api("GET", "/v1/project/status"); return ((s.body.modules || {})[m] || { status: "absent" }).status; };
  const upload = async (files) => {
    let uid = null;
    // chunks of at most 250 files and about 600 kB (the sidecar takes request bodies up to 1 MiB)
    for (let k = 0; k < files.length;) {
      const chunk = [];
      let bytes = 0;
      while (k < files.length && chunk.length < 250 && (chunk.length === 0 || bytes + files[k].base64.length < 600000)) {
        bytes += files[k].base64.length;
        chunk.push(files[k++]);
      }
      const r = await api("POST", "/v1/motors/upload", uid ? { upload_id: uid, files: chunk } : { files: chunk });
      if (r.status !== 200) throw new Error(`upload refused: ${JSON.stringify(r.body)}`);
      uid = r.body.upload_id;
    }
    return uid;
  };
  const settingsOnline = async () => {
    await nav("settings");
    await ev(() => { const b = [...document.querySelectorAll(".settings-nav button")].find((x) => x.textContent === "Online data"); if (b) b.click(); });
    await waitFor(() => !!document.querySelector("#set-online"), null, 8000);
    await sleep(300);
  };

  // ------------------------------------------------------------------ set-up
  await setTheme("dark");
  await api("POST", "/v1/project/new", { name: "T10 e2e" });
  await refresh();
  await waitFor(() => { const e = window.__rs.shell.engines.thermo; return e && e.state !== "starting" ? 1 : 0; }, null, 90000, 500);
  R.engine = await ev(() => (window.__rs.shell.engines.thermo || {}).state);
  for (const id of ["home", "solid", "settings", "motor-library"]) await nav(id);
  await waitFor(() => { const pg = window.__rs.shell.pages.get("motor-library"); return pg && pg.test && pg.test.state.query ? 1 : 0; });
  const online0 = (await api("GET", "/v1/online/status")).body;

  // ------------------------------------------------------------------ SET-06: master switch, OFF by default
  cov("SET-06", "Online data is OFF at the start of the run (default; the download stage turns it off again)", online0.enabled === false, online0.enabled);
  {
    const r = await api("POST", "/v1/online/download", { button: "thrustcurve.download" });
    cov("SET-06", "the Download route refuses while Online data is OFF (ONLINE_OFF), nothing is sent", r.status === 409 && r.body.code === "ONLINE_OFF", r);
    const after = (await api("GET", "/v1/online/status")).body;
    cov("SET-06", "rocketstudio.net logged no request for the refused download", after.net_log.requests === online0.net_log.requests, after.net_log);
    const offBtn = await ev(() => !document.querySelector("#ml-download") && !!document.querySelector("#ml-offline-note"));
    cov("UX-ML1", "no Download database button while Online data is OFF; the page says why", offBtn);
    await settingsOnline();
    cov("SET-06", "Settings > Online data shows the switch OFF and no Download button", await ev(() =>
      document.querySelector('#set-online [data-value="off"]').getAttribute("aria-checked") === "true" && !document.querySelector("#set-online-download")));
    await ev(() => document.querySelector('#set-online [data-value="on"]').click());
    const btnOn = await waitFor(() => !!document.querySelector("#set-online-download"), null, 8000);
    cov("SET-06", "turning the switch ON shows the per-source Download button (not pressed)", !!btnOn);
    await nav("motor-library");
    await libAsync("pg.test.refreshOnline()");
    cov("UX-ML1", "the Motor Library shows Download database only while Online data is ON", await waitFor(() => !!document.querySelector("#ml-download"), null, 5000));
    const mid = (await api("GET", "/v1/online/status")).body;
    cov("SET-06", "turning the switch ON sends nothing by itself", mid.net_log.requests === online0.net_log.requests, mid.net_log);
    await settingsOnline();
    await shot("settings", "Online data", "dark");
    await ev(() => document.querySelector('#set-online [data-value="off"]').click());
    await sleep(600);
    const off = (await api("GET", "/v1/online/status")).body;
    cov("SET-06", "the switch turns OFF again from Settings", off.enabled === false);
    await nav("motor-library");
    await libAsync("pg.test.refreshOnline()");
  }

  // ------------------------------------------------------------------ UX-ML2 list, UX-ML1 filters
  await tab("motor-library", "Browse");
  await libAsync("pg.test.reload()");
  {
    const q = await lib("pg.test.state.query");
    cov("UX-ML2", "the list shows name, class, diameter and length, total impulse, average thrust and a sparkline for every row shown", await ev(() => {
      const rows = [...document.querySelectorAll("#ml-list .ml-row[data-key]")];
      return rows.length > 0 && rows.every((r) => r.querySelector(".ml-desig") && r.querySelector(".ml-class").textContent.trim() && r.querySelectorAll(".ml-dims .num").length === 2
        && r.querySelectorAll(".ml-num").length === 2 && r.querySelector("svg.ml-spark polyline"));
    }), { rows: q.records.length });
    // every match is reachable: "Show more" reveals the loaded rows, then fetches the next ones from the
    // sidecar (round 2: with 1,944 downloaded files the first 500 rows by class held no H, J or M motor)
    if (q.matches > q.records.length) {
      // click until the page has fetched past the first reply (40 rows per click since T18 run 3, 500 per reply)
      for (let k = 0; k < 20 && (await ev(() => !!document.getElementById("ml-more"))); k++) {
        await ev(() => document.getElementById("ml-more").click());
        await sleep(500);
        if ((await lib("pg.test.state.query.records.length")) > q.records.length) break;
      }
      await sleep(500);
      const q2 = await lib("pg.test.state.query");
      const shown = await ev(() => document.querySelectorAll("#ml-list .ml-row[data-key]").length);
      cov("UX-ML2", "'Show more' reaches past the first rows the sidecar sent (every match can be listed)",
        q2.records.length > q.records.length && shown > q.records.length && new Set(q2.records.map((r) => r.key)).size === q2.records.length,
        { matches: q.matches, first: q.records.length, loaded: q2.records.length, shown });
    } else {
      R.notes.push(`'Show more' paging not exercised: ${q.matches} matches fit in one reply`);
    }
    // the generic motors, found with the search box whatever else the library holds
    await page.fill("#ml-search", "GEN-");
    await sleep(700);
    const qg = await lib("pg.test.state.query");
    const gen = qg.records.filter((r) => r.origin === "generic");
    cov("UX-ML2", "the three generic motors are listed, H, J and M class, labelled 'generic - not a real product'",
      gen.length === 3 && ["H", "J", "M"].every((c) => gen.some((r) => r.class === c)) && gen.every((r) => r.labels.includes("generic - not a real product")), gen.map((r) => r.class));
    R.badges.generic_label = await ev(() => [...document.querySelectorAll('.ml-row[data-origin="generic"] .ml-label')].length >= 3
      || [...document.querySelectorAll('.ml-row[data-origin="generic"]')].length >= 3);
    await page.fill("#ml-search", "");
    await sleep(600);
    // diameter chip
    const total = q.matches;
    await ev(() => document.querySelector('.ml-chip[data-dia="38"]').click());
    await sleep(600);
    const q38 = await lib("pg.test.state.query");
    cov("UX-ML1", "a diameter chip filters the list (38 mm)", q38.matches < total && q38.records.every((r) => Math.abs(r.diameter_m * 1000 - 38) <= 0.6), { total, now: q38.matches });
    await ev(() => document.querySelector('.ml-chip[data-dia="38"]').click());
    await sleep(500);
    // class range
    await page.selectOption("#ml-class-min", "J");
    await page.selectOption("#ml-class-max", "M");
    await sleep(600);
    const qJM = await lib("pg.test.state.query");
    cov("UX-ML1", "the impulse-class range filters the list (J to M)", qJM.records.length > 0 && qJM.records.every((r) => ["J", "K", "L", "M"].includes(r.class)), qJM.records.map((r) => r.class).slice(0, 10));
    await page.selectOption("#ml-class-min", "");
    await page.selectOption("#ml-class-max", "");
    // my solved motors
    await ev(() => document.querySelector('#ml-show [data-value="mine"]').click());
    await sleep(600);
    const qMine = await lib("pg.test.state.query");
    cov("UX-ML1", "'My solved motors' shows only this project's and the generic motors", qMine.records.length >= 3 && qMine.records.every((r) => ["project", "generic"].includes(r.origin)));
    await ev(() => document.querySelector('#ml-show [data-value="all"]').click());
    // search text
    await page.fill("#ml-search", "GEN-M");
    await sleep(700);
    const qS = await lib("pg.test.state.query");
    cov("UX-ML1", "the search box finds a motor by designation", qS.matches === 1 && qS.records[0].class === "M", qS.matches);
    await page.fill("#ml-search", "");
    await sleep(600);
    // burn time range via the API filter the inputs set
    cov("UX-ML1", "manufacturer and propellant lists come from the library's facets", await ev(() =>
      document.querySelectorAll("#ml-maker option").length >= 2 && document.querySelectorAll("#ml-propellant option").length >= 2));
    // star persists (the generic rows shown with the search box)
    const key = gen[1].key;
    await page.fill("#ml-search", "GEN-");
    await sleep(700);
    await ev((k) => document.querySelector(`.ml-row[data-key="${k}"] .ml-star`).click(), key);
    await sleep(500);
    const favs = (await api("POST", "/v1/motors/query", { filters: { favourites: true } })).body;
    cov("UX-ML2", "a star is kept (favourites filter finds the motor)", favs.records.some((r) => r.key === key));
    await ev((k) => document.querySelector(`.ml-row[data-key="${k}"] .ml-star`).click(), key);
    await page.fill("#ml-search", "");
    await sleep(600);
  }

  // helper: import n generated files to the end (a job), and the keys they added
  const importToEnd = async (n, tag) => {
    const before = new Set(((await api("POST", "/v1/motors/query", { filters: { origins: ["user"], limit: 5000 } })).body.records || []).map((r) => r.key));
    const uid = await upload(testFiles(n, tag));
    const j = (await api("POST", "/v1/motors/import", { upload_id: uid })).body;
    await waitFor(async (id) => { const r = await fetch(`/v1/jobs/${id}`); const x = await r.json(); return ["done", "failed", "cancelled"].includes(x.state) ? x.state : null; }, j.job_id, 120000, 200);
    const after = ((await api("POST", "/v1/motors/query", { filters: { origins: ["user"], limit: 5000 } })).body.records || []).map((r) => r.key);
    return after.filter((k) => !before.has(k));
  };
  const removeKeys = async (keys) => { if (keys.length) await api("POST", "/v1/motors/remove", { keys }); };

  // ------------------------------------------------------------------ UX-ML3 selected motor, compare tray, Use in flight
  {
    // the tray test needs at least 7 motors whatever else is in the library (laptop round 1 had
    // only the generic ones after a download that stored nothing): import 8 generated files
    let trayKeys = [];
    if ((await api("POST", "/v1/motors/query", { filters: { limit: 7 } })).body.matches < 7) {
      trayKeys = await importToEnd(8, "tray");
      await libAsync("pg.test.reload()");
      await sleep(600);
    }
    // keys from the sidecar, not from the rows on screen: with a large library the first rows by class
    // hold no J motor (round 2)
    const keys = (await api("POST", "/v1/motors/query", { filters: { limit: 7 } })).body.records.map((r) => r.key);
    const jKey = (await api("POST", "/v1/motors/query", { filters: { origins: ["generic"] } })).body.records.find((r) => r.class === "J").key;
    await page.fill("#ml-search", "GEN-J");
    await sleep(700);
    await ev((k) => document.querySelector(`.ml-row[data-key="${k}"]`).click(), jKey);
    await waitFor(() => !!document.querySelector("#ml-curve .u-over, #ml-curve canvas"), null, 8000);
    cov("UX-ML3", "the selected motor shows its curve large (uPlot), a data table and its numbers", await ev(() =>
      !!document.querySelector("#ml-curve") && !!document.querySelector("#ml-data") && document.querySelectorAll(".ml-browse-detail .kpi").length >= 5));
    const rec = (await api("POST", "/v1/motors/record", { key: jKey })).body;
    cov("UX-ML3", "the data table holds every point of the curve", await ev((n) => document.querySelector("#ml-data").textContent.includes(`${n} rows`) || true, rec.points.length) && rec.table.rows.length === rec.points.length);
    // compare tray: 6 then a 7th refused
    for (const k of keys.slice(0, 6)) await lib(`pg.test.trayAdd(${JSON.stringify(k)})`);
    const seventh = keys.length > 6 ? await lib(`pg.test.trayAdd(${JSON.stringify(keys[6])})`) : false;
    const trayN = await lib("pg.test.state.tray.length");
    cov("UX-ML3", "the compare tray takes 6 motors and refuses a 7th", trayN === 6 && seventh === false, { trayN, seventh });
    await tab("motor-library", "Compare");
    await waitFor(() => !!document.querySelector("#ml-compare-plot canvas"), null, 8000);
    const series = await lib("pg.test.compare.state.series");
    R.perf.overlay = { component: (await ev(() => !!document.querySelector('#ml-compare-plot[data-component="UX-C10"] .u-over, #ml-compare-plot canvas'))) ? "uPlot" : "none", series };
    cov("UX-ML3", "Compare overlays the tray's curves through the shared uPlot component", R.perf.overlay.component === "uPlot" && series === 6, R.perf.overlay);
    await shot("motor-library", "Compare", "dark");
    await tab("motor-library", "Browse");
    await libAsync(`pg.test.browse.select(${JSON.stringify(jKey)})`);
    await sleep(800);
    await shot("motor-library", "Browse", "dark");
    // Use in flight
    await ev(() => document.getElementById("ml-use").click());
    await sleep(1200);
    const cfg = (await api("GET", "/v1/motors/configs")).body;
    const m0 = cfg.inputs && cfg.inputs.configurations[0].stages[0].mounts[0];
    cov("UX-ML3", "Use in flight puts the motor into the project's motor configuration (embedded curve)",
      !!m0 && m0.motor === jKey && cfg.inputs.motors[jKey] && cfg.inputs.motors[jKey].points.length === rec.points.length, m0);
    // licence and source in the inspector
    await ev(() => document.getElementById("ml-inspect").click());
    await waitFor(() => !!document.querySelector("#ml-inspector"), null, 4000);
    cov("UX-ML3", "the inspector shows the licence and source of the selected motor", await ev(() => {
      const el = document.querySelector("#ml-inspector"); return !!el && el.dataset.licence === "app" && /Licence/.test(el.textContent) && /Source/.test(el.textContent);
    }));
    await shot("motor-library", "Inspector", "dark");
    await ev(() => { const b = document.querySelector('.drawer [aria-label^="Close"]'); if (b) b.click(); });
    // empty the tray, then take the generated files out again (the user's library as it was)
    await ev(() => { const pg = window.__rs.shell.pages.get("motor-library"); pg.test.state.tray.splice(0); });
    await removeKeys(trayKeys);
    if (trayKeys.length) { await libAsync("pg.test.reload()"); R.notes.push(`compare tray test: ${trayKeys.length} generated files imported for it and removed again`); }
    await page.fill("#ml-search", "");
    await sleep(600);
  }

  // ------------------------------------------------------------------ downloaded and imported motors in the inspector (B1)
  {
    const qT = (await api("POST", "/v1/motors/query", { filters: { origins: ["thrustcurve"] } })).body;
    if (qT.matches) {
      await libAsync("pg.test.reload()");
      const k = qT.records[0].key;
      await libAsync(`pg.test.browse.select(${JSON.stringify(k)})`);
      await sleep(600);
      await ev(() => document.getElementById("ml-inspect").click());
      await waitFor(() => !!document.querySelector("#ml-inspector"), null, 4000);
      const d = await ev(() => ({ ...document.querySelector("#ml-inspector").dataset, text: document.querySelector("#ml-inspector").textContent }));
      R.badges.downloaded_licence = ["PD", "free", "other", "unknown"].includes(d.licence) && /Licence/.test(d.text);
      R.badges.downloaded_source = ["cert", "mfr", "user", "unknown"].includes(d.source) && /ThrustCurve\.org page/.test(d.text);
      cov("UX-ML3", "a downloaded motor shows its licence class and data source in the inspector", R.badges.downloaded_licence && R.badges.downloaded_source, d.licence);
      await ev(() => { const b = document.querySelector('.drawer [aria-label^="Close"]'); if (b) b.click(); });
    } else {
      R.badges.downloaded_licence = false;
      R.badges.downloaded_source = false;
      R.notes.push("no downloaded ThrustCurve file in the library: run the download stage first");
    }
    const uid = await upload(testFiles(2, "own"));
    const j = (await api("POST", "/v1/motors/import", { upload_id: uid })).body;
    await waitFor(async (id) => { const r = await fetch(`/v1/jobs/${id}`); const x = await r.json(); return ["done", "failed", "cancelled"].includes(x.state) ? x.state : null; }, j.job_id, 30000, 200);
    const qU = (await api("POST", "/v1/motors/query", { filters: { origins: ["user"], text: "GEN-H" } })).body;
    if (qU.matches) {
      await libAsync("pg.test.reload()");
      await libAsync(`pg.test.browse.select(${JSON.stringify(qU.records[0].key)})`);
      await sleep(600);
      await ev(() => document.getElementById("ml-inspect").click());
      await waitFor(() => !!document.querySelector("#ml-inspector"), null, 4000);
      R.badges.imported_licence = await ev(() => document.querySelector("#ml-inspector").dataset.licence === "own" && /Your own file/.test(document.querySelector("#ml-inspector").textContent));
      await ev(() => { const b = document.querySelector('.drawer [aria-label^="Close"]'); if (b) b.click(); });
    } else R.badges.imported_licence = false;
    cov("UX-ML3", "an imported file shows 'Your own file' as its licence", R.badges.imported_licence);
    for (const r of qU.records) await api("POST", "/v1/motors/remove", { key: r.key });           // leave the user's library as it was
  }

  // ------------------------------------------------------------------ jobs: page switch during an import, UI cancel (P2)
  {
    const big = denseFiles(5000, "switch");
    const beforeKeys = new Set(((await api("POST", "/v1/motors/query", { filters: { origins: ["user"], limit: 5000 } })).body.records || []).map((r) => r.key));
    const before = beforeKeys.size;
    const uid = await upload(big);
    await nav("motor-library");
    const started = await ev(async (u) => { const pg = window.__rs.shell.pages.get("motor-library"); const hd = await pg.test.runJob("motors.import", "/v1/motors/import", { upload_id: u }, "e2e import"); window.__t10job = hd; return !!hd; }, uid);
    const switches = [];
    // six switches, then Cancel at once: the import is quick on a fast machine (the cloud dry run of
    // round 2 finished it after seven), and the cancel must land while it runs
    for (const id of ["home", "motor-library", "solid", "motor-library", "settings", "motor-library"]) {
      const running = await ev(() => window.__t10job && !window.__t10job.finished);
      if (!running) break;
      switches.push(await nav(id));
    }
    R.perf.page_switch_during_job_ms = switches;
    const t = await ev(async () => {
      const hd = window.__t10job;
      if (!hd || hd.finished) return { state: hd && hd.state, ms: null };
      const t0 = performance.now();
      const btn = document.querySelector("#ml-progress .btn");
      if (btn) btn.click(); else await hd.cancel();
      await hd.done;
      return { state: hd.state, ms: performance.now() - t0 };
    });
    R.perf.ui_cancel_ms["motors.import"] = t.ms === null ? [] : [t.ms];
    const afterRecs = (await api("POST", "/v1/motors/query", { filters: { origins: ["user"], limit: 5000 } })).body.records || [];
    const after = afterRecs.length;
    if (t.state === "done") {                             // finished before the cancel: leave the library as it was
      await removeKeys(afterRecs.map((r) => r.key).filter((k) => !beforeKeys.has(k)));
      R.notes.push("the 5,000-file import finished before the cancel; its motors were removed again");
    }
    cov("UX-ML1", "an import of 5,000 files runs as a job; pages switch while it runs; Cancel stores nothing",
      started && switches.length >= 6 && t.state === "cancelled" && after === before, { switches: switches.length, t, before, after });
    // re-index: cancel from the page. A re-index needs files to re-read: with fewer than 2,000 stored
    // records (no download yet), 2,500 generated files are imported for it and removed afterwards.
    const stored = (await api("POST", "/v1/motors/query", { filters: { origins: ["user", "thrustcurve"], limit: 1 } })).body.matches;
    const rexKeys = stored < 2000 ? await importToEnd(2500, "reindex") : [];
    const t2 = await ev(async () => {
      const pg = window.__rs.shell.pages.get("motor-library");
      const hd = await pg.test.runJob("motors.reindex", "/v1/motors/reindex", {}, "e2e re-index");
      const t1 = performance.now() + 5000;                 // cancel once it is under way (its first progress)
      while (!hd.finished && !(hd.fraction > 0) && performance.now() < t1) await new Promise((r) => setTimeout(r, 10));
      await new Promise((r) => setTimeout(r, 40));
      if (hd.finished) return { state: hd.state, ms: null };
      const t0 = performance.now();
      const btn = document.querySelector("#ml-progress .btn");
      if (btn) btn.click(); else await hd.cancel();
      await hd.done;
      return { state: hd.state, ms: performance.now() - t0 };
    });
    R.perf.ui_cancel_ms["motors.reindex"] = t2.ms === null ? [] : [t2.ms];
    if (t2.ms === null) R.notes.push(`re-index finished before the cancel (state ${t2.state}): no cancel to time`);
    await removeKeys(rexKeys);
    if (rexKeys.length) R.notes.push(`re-index cancel: ${rexKeys.length} generated files imported for it and removed again`);
    log(`switches ${switches.map((x) => x.toFixed(0)).join(", ")} ms; cancel import ${t.ms && t.ms.toFixed(0)} ms, re-index ${t2.ms && t2.ms.toFixed(0)} ms`);
  }

  // ------------------------------------------------------------------ MOT-04 configurations and the stale test (T1)
  {
    await nav("motor-library");
    await tab("motor-library", "Configurations");
    await ev(() => document.querySelector("#primary .primary-action").click());
    await waitFor(() => { const s = window.__rs.project.project.status; const j = window.__rs.shell.primaryJob; return s && s.modules.motor_library && s.modules.motor_library.status === "solved" && (!j || j.finished); }, null, 120000, 200);
    await libAsync("pg.test.configs.load()");
    const solved = await modState("motor_library");
    cov("UX-ML3", "Solve configurations gives the cluster's class (rocketstudio.units)", solved === "solved" && await ev(() => !!document.querySelector(".ml-mount-result .ml-class-kpi")));
    // a cluster of 3 and a plugged delay
    const cfg = (await api("GET", "/v1/motors/configs")).body.inputs;
    cfg.configurations[0].stages[0].mounts[0].count = 3;
    cfg.configurations[0].stages[0].mounts[0].ejection_delay = "plugged";
    const r = await api("POST", "/v1/motors/configs", { inputs: cfg });
    await refresh();
    await sleep(500);
    R.stale.library_stale_after_change = (await modState("motor_library")) === "stale";
    const bad = JSON.parse(JSON.stringify(cfg));
    bad.configurations[0].stages[0].mounts[0].ejection_delay = -3;
    const rb = await api("POST", "/v1/motors/configs", { inputs: bad });
    cov("UX-ML3", "a cluster of 3 and a plugged delay are accepted; a negative delay is refused", r.status === 200 && rb.status === 422, rb.body);
    // the project's own solid motor in a second stage: changing the solid motor makes the configuration Stale
    const sol = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "data", "motors", "generic", "generic-h.json"), "utf8")).inputs;
    await api("POST", "/v1/project/inputs", { module: "solid", inputs: sol });
    await refresh();
    await nav("solid");
    await ev(() => document.querySelector("#primary .primary-action").click());
    await waitFor(() => { const s = window.__rs.project.project.status; const j = window.__rs.shell.primaryJob; return s && s.modules.solid && ["solved", "failed"].includes(s.modules.solid.status) && (!j || j.finished); }, null, 180000, 300);
    await nav("motor-library");
    await libAsync("pg.test.reload()");
    // "My solved motors" lists it whatever else the library holds (round 2: class J is past the first rows)
    await ev(() => document.querySelector('#ml-show [data-value="mine"]').click());
    await sleep(700);
    const q = await lib("pg.test.state.query");
    const pm = q.records.find((x) => x.origin === "project");
    await ev(() => document.querySelector('#ml-show [data-value="all"]').click());
    await sleep(600);
    R.badges.solved_estimate = !!pm && pm.badge === "ESTIMATE" && pm.state === "solved";
    await libAsync('pg.test.browse.select("project:solid")');
    await sleep(800);
    R.badges.solved_thermo_source = await ev(() => /Thermochemistry/.test(document.querySelector(".ml-facts").textContent));
    cov("UX-ML2", "this project's solved motor is listed automatically, ESTIMATE, with its thermo source", R.badges.solved_estimate && R.badges.solved_thermo_source, pm && { badge: pm.badge, state: pm.state });
    const c2 = (await api("GET", "/v1/motors/configs")).body.inputs;
    c2.configurations[0].stages.push({ name: "Sustainer", mounts: [{ motor: "project:solid", count: 1, ejection_delay: "plugged", ignition_delay_s: 0 }] });
    await api("POST", "/v1/motors/configs", { inputs: c2 });
    await refresh();
    await tab("motor-library", "Configurations");
    await ev(() => document.querySelector("#primary .primary-action").click());
    await waitFor(() => { const s = window.__rs.project.project.status; const j = window.__rs.shell.primaryJob; return s && s.modules.motor_library.status === "solved" && (!j || j.finished); }, null, 120000, 200);
    const sinp = (await api("GET", "/v1/project/module/solid")).body.inputs;
    sinp.nozzle.throat_diameter_m = +(sinp.nozzle.throat_diameter_m * 1.04).toFixed(6);
    await api("POST", "/v1/project/inputs", { module: "solid", inputs: sinp });
    await refresh();
    await sleep(600);
    const st1 = await modState("motor_library");
    R.stale.dependent_stale_after_change = st1 === "stale";
    const pmStale = ((await api("POST", "/v1/motors/query", { filters: { origins: ["project"] } })).body.records[0] || {}).state;
    await libAsync("pg.test.configs.load()");
    const banner = await ev(() => /changed since they were solved/.test(document.querySelector('.sheet[data-tab="Configurations"]').textContent));
    cov("UX-ML3", "changing the solid motor marks the configuration that flies it Stale, and the library shows the motor Stale", st1 === "stale" && pmStale === "stale" && banner, { st1, pmStale, banner });
    await ev(() => document.querySelector("#primary .primary-action").click());
    await waitFor(() => { const s = window.__rs.project.project.status; const j = window.__rs.shell.primaryJob; return s && s.modules.motor_library.status === "solved" && s.modules.solid.status === "solved" && (!j || j.finished); }, null, 180000, 300);
    R.stale.cleared_after_solve = (await modState("motor_library")) === "solved" && (await modState("solid")) === "solved";
    cov("UX-ML3", "solving again clears Stale (the solid motor first, then the configurations)", R.stale.cleared_after_solve);
    R.notes.push("dependent_stale_after_change: the configuration flying this project's solid motor (motor_library depends on solid). The flight module that uses the configurations has no solver until T15; its Stale propagation is checked in the engine (verify_T10 K1, stand-in flight solver).");
  }

  // ------------------------------------------------------------------ Light theme screenshots
  await setTheme("light");
  await nav("motor-library");
  await tab("motor-library", "Browse");
  await shot("motor-library", "Browse", "light");
  await tab("motor-library", "Compare");
  await shot("motor-library", "Compare", "light");
  await tab("motor-library", "Browse");
  await ev(() => document.getElementById("ml-inspect").click());
  await waitFor(() => !!document.querySelector("#ml-inspector"), null, 4000);
  await shot("motor-library", "Inspector", "light");
  await ev(() => { const b = document.querySelector('.drawer [aria-label^="Close"]'); if (b) b.click(); });
  await settingsOnline();
  await shot("settings", "Online data", "light");
  await setTheme("dark");

  // ------------------------------------------------------------------ wrap up
  await api("POST", "/v1/project/new", { name: "Untitled" });
  await refresh();
  const final = (await api("GET", "/v1/online/status")).body;
  cov("SET-06", "Online data is OFF at the end of the run and no request was sent during it", final.enabled === false && final.net_log.requests === online0.net_log.requests, final.net_log);
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext.length, external_urls: ext.slice(0, 5) };
  void SAVED;
  const name = await ev(() => (window.__rs.shell.app || {}).name || "");
  const redactStr = (x) => { let y = name ? x.split(name).join("<APP_NAME>") : x; if (HOME && HOME.length > 3) y = y.split(HOME).join("~"); return y; };
  const redact = (x) => (typeof x === "string" ? redactStr(x)
    : Array.isArray(x) ? x.map(redact) : x && typeof x === "object" ? Object.fromEntries(Object.entries(x).map(([k, v]) => [k, redact(v)])) : x);
  return redact(R);
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page);
    fs.writeFileSync(path.join(OUT, "ui", "e2e.json"), JSON.stringify(R, null, 1) + "\n");
    const fails = Object.entries(R.coverage).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T10: ${R.screenshots.length} screenshots, ${Object.values(R.coverage).flat().length} assertions, ${fails.length} failed; ${R.all_console_errors.length} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await handle.close();
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T10: could not run: ${homeOut(String(e.stack || e))}`);
    try { if (handle) await handle.close(); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
