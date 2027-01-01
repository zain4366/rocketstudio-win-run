// The pages of the app in the web engine of a Mac (ADR-037 decision 27). The Mac app shows its pages in WebKit, every other page run uses Chromium. Started by tools/t32a/mac_pages.py:
//   node mac_pages.cjs --url URL --inputs FILE --out DIR [--browser webkit|chromium]
// Opens the project that has something on every tab (run_T32.py e2edata), shows every tab and looks for errors, empty tabs and bare words; then flies an example and plays its replay.
"use strict";
const fs = require("fs");
const os = require("os");
const path = require("path");

const args = {};
for (let i = 2; i < process.argv.length; i += 2) args[process.argv[i].slice(2)] = process.argv[i + 1];
const ROOT = path.resolve(__dirname, "..", ".."), OUT = path.resolve(args.out), W = 1440, H = 900;
const APP_NAME = JSON.parse(fs.readFileSync(path.join(ROOT, "shared", "constants.json"), "utf8")).APP_NAME;
const EXPECTED = /422 \(Unprocessable|404 \(Not Found\)|409 \(Conflict\)|status of (422|404|409)/;                       // refusals that the page shows in words
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const clean = (x) => x.split(os.homedir()).join("~").split(APP_NAME).join("<APP_NAME>");
const pw = require([process.env.PLAYWRIGHT_CORE, "playwright-core", "playwright"].filter(Boolean).find((t) => { try { return !!require(t).webkit; } catch (_) { return false; } }));

(async () => {
  fs.mkdirSync(path.join(OUT, "pages"), { recursive: true });
  const kind = args.browser || "webkit", browser = await pw[kind].launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: W, height: H } }), errors = [], outside = [];
  let where = "start";
  page.on("console", (m) => { if (m.type() === "error" && !EXPECTED.test(m.text())) errors.push(`${where}: ${m.text()}`); });
  page.on("pageerror", (e) => errors.push(`${where}: ${e.message}`));
  await page.goto(args.url);
  const origin = new URL(page.url()).origin;
  page.on("request", (r) => { if (!r.url().startsWith(origin) && !/^(data|blob):/.test(r.url())) outside.push(r.url()); });
  await page.waitForFunction(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, { timeout: 90000 });
  await sleep(1500);
  const ev = (fn, a) => page.evaluate(fn, a);
  const api = (m, u, d) => ev(async ([m, u, d]) => { const r = await fetch(u, { method: m, headers: { "Content-Type": "application/json" }, body: d === undefined ? undefined : JSON.stringify(d) }); return { status: r.status, body: await r.json().catch(() => null) }; }, [m, u, d]);
  const open = async (text, filename) => { const r = await api("POST", "/v1/project/open", { text, filename, discard: true }); if (r.status !== 200) throw new Error(`open: ${JSON.stringify(r.body).slice(0, 200)}`); await api("POST", "/v1/project/settings", { mode: "full" }); await ev(() => window.__rs.project.refresh()); await sleep(900); };
  const shot = (name) => page.screenshot({ path: path.join(OUT, "pages", `${name.replace(/[^A-Za-z0-9]+/g, "_").toLowerCase()}.png`) });
  const show = async (id, tab, ms) => {
    await ev((id) => { location.hash = `#/${id}`; }, id);
    await page.waitForFunction((id) => window.__rs.shell.page === id && window.__rs.shell.pages.get(id), id, { timeout: 20000 });
    await sleep(150);
    await ev(([id, tab]) => { const pg = window.__rs.shell.pages.get(id); if (tab) { if (id === "settings") pg.show(tab); else pg.frame.setTab([...pg.frame.tabsEl.children].findIndex((b) => b.textContent === tab)); } }, [id, tab]);
    await sleep(ms);
  };
  const look = () => ev(() => {
    const el = [...document.querySelectorAll(".page")].find((p) => !p.hidden) || document.body, bare = [], w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) { const n = w.currentNode, e = n.parentElement; if (/^(null|undefined|NaN|\[object Object\])$/.test(n.nodeValue.trim()) && e && e.offsetParent) bare.push(e.id || e.className || e.tagName); }
    return { words: el.innerText.trim().split(/\s+/).length, bare, wide: document.documentElement.scrollWidth - innerWidth, toasts: [...document.querySelectorAll(".toast")].map((t) => t.innerText.replace(/\n+/g, " | ")).filter((t) => /could not|error|failed|cannot/i.test(t)) };
  });
  const R = { browser: kind, version: browser.version(), date: new Date().toISOString(), tabs: {}, problems: [] };
  R.has = await ev(() => ({ webgpu: !!navigator.gpu, webgl2: !!document.createElement("canvas").getContext("webgl2"), video_encoder: typeof VideoEncoder !== "undefined" }));
  await open(JSON.parse(fs.readFileSync(args.inputs, "utf8")).all, "every page.rocketstudio");
  const tabs = await ev(async () => { const m = await import("/static/js/nav.js"); return m.orderedPages("full").flatMap((id) => { const t = m.PAGES[id].tabs || []; return t.length ? t.map((x) => [id, x]) : [[id, null]]; }); });
  let last = null;
  for (const [id, tab] of [...tabs, ["simple", null]]) {
    where = `${id}/${tab || ""}`;
    try {
      await show(id, tab, 900);
      const s = await look();
      R.tabs[where] = s.words;
      if (s.words < 8) R.problems.push(`${where}: nearly empty (${s.words} words)`);
      if (s.bare.length) R.problems.push(`${where}: a bare word in ${s.bare.slice(0, 3).join(", ")}`);
      if (s.wide > 1) R.problems.push(`${where}: ${s.wide} px wider than the window`);
      if (s.toasts.length) { R.problems.push(`${where}: ${s.toasts.join("; ").slice(0, 200)}`); await ev(() => document.querySelectorAll(".toast").forEach((t) => t.remove())); }
      if (id !== last) { await shot(id); last = id; }
    } catch (e) { R.problems.push(`${where}: ${e.message.slice(0, 200)}`); }
  }
  // an example flown from the page's own engine, and the launch replay drawn and moving
  where = "flight";
  await open(fs.readFileSync(path.join(ROOT, "examples", "l1-generic-h.rocketstudio"), "utf8"), "l1-generic-h.rocketstudio");
  const job = (await api("POST", "/v1/project/solve", { module: "flight" })).body.job_id;
  for (let k = 0; k < 400; k++) { const s = (await api("GET", `/v1/jobs/${job}`)).body.state; if (["done", "failed", "error", "cancelled"].includes(s)) { R.flight = { state: s }; break; } await sleep(300); }
  await ev(() => window.__rs.project.refresh());
  R.flight.apogee_m = ((((await api("GET", "/v1/project/module/flight")).body || {}).result || {}).values || { summary: {} }).summary.apogee_agl_m;
  await show("flight", "Replay", 2500);
  R.replay = await ev(async () => { const r = window.__flight.replay, a = r.player.s; r.player.play(); await new Promise((q) => setTimeout(q, 1500)); r.player.pause(); return { moved_s: r.player.s - a, words: document.querySelector("#rpl-said") ? document.querySelector("#rpl-said").innerText.slice(0, 200) : "" }; }).catch((e) => ({ error: e.message.slice(0, 200) }));
  await shot("flight_replay");
  await ev(() => window.__rs.prefs.set({ theme: "light" }));
  await sleep(500);
  await shot("flight_replay_light");
  await show("designer", tabs.find(([id]) => id === "designer")[1], 1500);
  await shot("designer_light");
  Object.assign(R, { tabs_shown: Object.keys(R.tabs).length, errors, outside });
  if (!(R.flight.state === "done" && R.flight.apogee_m > 700)) R.problems.push(`flight: ${JSON.stringify(R.flight)}`);
  if (!(R.replay.moved_s > 0.5)) R.problems.push(`replay: ${JSON.stringify(R.replay)}`);
  R.ok = !R.problems.length && !errors.length && !outside.length;
  fs.writeFileSync(path.join(OUT, "pages.json"), clean(JSON.stringify(R, null, 1)) + "\n");
  console.log(clean(`${kind} ${R.version}: ${R.tabs_shown} tabs, ${errors.length} errors, ${R.problems.length} problems; ${JSON.stringify(R.has)}; flight ${JSON.stringify(R.flight)}; replay ${JSON.stringify(R.replay)}`));
  for (const x of [...R.problems, ...errors].slice(0, 40)) console.log(clean(`  ${x}`.slice(0, 400)));
  await browser.close();
  process.exit(R.ok ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
