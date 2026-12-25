#!/usr/bin/env node
// e2e_T24a.cjs - T24a page run: the Rocketry Challenge tab (CERT-08, UX-CE6: the rules with their year and address, limits of the user's own, the
// eggs, the score of the simulated flight and of the Monte Carlo, the finals' goal, the sheet of flights flown) and the Charge & vents tab (STR-14,
// UX-SR5: bays, own numbers, pressure, pins, ground tests, vents, use in Recovery, the level 3 package); first and later visits of both, contrast in
// four themes (T18's sampler), the keyboard walk, 0 console errors, 0 external requests.
// Playwright over CDP into the installed app's WebView2 window (source "webview2"), or a Chromium against the development sidecar (source
// "chrome-cloud", "chrome-github"). Writes <out>/ui.json (what verify_T24a P1-P4 read) and screenshots in <out>/ui. The Challenge rocket comes from
// run_T24a.py e2edata (<out>/logs/e2e_inputs.json, or --inputs FILE).
//
// Usage
//   node e2e_T24a.cjs --cdp 9333 --out results/T24a --source webview2
//   node e2e_T24a.cjs --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud [--quick] [--only section,section]
// Exit 0 when the run finished (verify_T24a judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T24a");
const INPUTS = path.resolve(args.inputs || path.join(OUT, "logs", "e2e_inputs.json"));
const ROOT = path.resolve(__dirname, "..", "..");
const SOURCE = args.source || "unknown";
const QUICK = !!args.quick;
const W = 1536, H = 864;
const THEMES = ["dark", "light", "hc-dark", "hc-light"];
// the tabs T24a added (verify_T24a NEW_TABS): [key, page, tab], and the tab a later visit comes from
const NEW_TABS = [["certification/Rocketry Challenge", "certification", "Rocketry Challenge"], ["structures/Charge & vents", "structures", "Charge & vents"]];
const OTHER = { certification: "Checklist", structures: "Safety checks" };
const T24A_IDS = ["CERT-08", "STR-14", "UX-CE6", "UX-SR5"];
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

// the T18 contrast sampler, taken from e2e_T18.cjs as it is (one definition of the check: verify_T24a P3 says "as T18")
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
  const browser = await chromium.launch({ executablePath: args.chrome || undefined, headless: true, ignoreDefaultArgs: ["--hide-scrollbars"], args: ["--no-sandbox", "--disable-background-networking", "--no-first-run", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: W, height: H } });
  await page.goto(args.url);
  return { page, close: () => browser.close() };
}

async function run(page, IN) {
  const origin = new URL(page.url()).origin;
  const R = { source: SOURCE, date: new Date().toISOString(), ids: {}, features: {}, page_switch: {}, contrast: {}, keyboard: { tabs: {} }, screenshots: [], notes: [],
    inputs: { file: path.basename(INPUTS), code_hash: IN.code_hash, example: IN.example } };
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
  const shot = async (name) => { const f = `T24a_${name}.png`; await page.screenshot({ path: path.join(OUT, "ui", f) }); R.screenshots.push(f); await stray(name); };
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
  const status = async () => (await api("GET", "/v1/project/status")).body;
  const job = async (route, body = {}, ms = 600000) => { const r = await api("POST", route, body); const id = r.body && r.body.job_id; if (!id) return { state: r.status < 300 ? "done" : "failed", error: r.body };
    const end = Date.now() + ms; while (Date.now() < end) { const s = (await api("GET", `/v1/jobs/${id}`)).body || {}; if (["done", "failed", "cancelled"].includes(s.state)) return s; await sleep(300); } return { state: "timeout" }; };
  const example = async (id, solve = false) => { const o = await api("POST", "/v1/examples/open", { id }); if (o.status !== 200) throw new Error(`example ${id}: ${o.status}`); await api("POST", "/v1/project/settings", { mode: "full" });
    if (solve) { const j = await job("/v1/project/solve", { module: "all" }); if (j.state !== "done") throw new Error(`solve all: ${JSON.stringify(j.error || j.state).slice(0, 200)}`); } await refresh(); await settle(300); };
  const setting = async (key) => ((await api("GET", "/v1/settings")).body.settings.find((s) => s.key === key) || {}).value;
  const palette = async (q) => { await page.keyboard.press("Control+K"); await waitFor(() => document.activeElement && document.activeElement.classList.contains("palette-input"), null, 3000, 30); await page.keyboard.type(q); await sleep(500); return ev(() => [...document.querySelectorAll("#palette-list .palette-item")].map((e) => ({ kind: e.dataset.kind, id: e.dataset.id, title: e.querySelector(".palette-title").textContent, active: e.classList.contains("active") }))); };
  const folders = async () => (await api("GET", "/v1/folders")).body;

  const solve = async (module) => { const j = await job("/v1/project/solve", { module }); if (j.state !== "done") throw new Error(`solve ${module}: ${JSON.stringify(j.error || j.state).slice(0, 200)}`); await refresh(); await settle(300); };
  /** The Challenge rocket (no eggs yet); all: with eggs, flown, with its Monte Carlo and a bay's charge. */
  const openChallenge = async (all = false) => { const o = await api("POST", "/v1/project/open", { text: IN.challenge, filename: "challenge.rocketstudio" }); if (o.status !== 200) throw new Error(`open: ${o.status}`); await api("POST", "/v1/project/settings", { mode: "full" });
    if (all) { await api("POST", "/v1/arc/eggs", {}); await api("POST", "/v1/arc/set", { add_flight: { date: "2027-02-06", kind: "qualification", reading_ft: 812, times_s: [36.5, 36.5] } }); await solve("flight"); await solve("mc"); } await refresh(); await settle(300); };

  await ready();
  await setPrefs({ theme: "dark", accent: "blue", unit_system: "SI" });

  // ---------------------------------------------------------------- first and later visits (before anything else has shown the pages)
  await section("switch", "UX-CE6", async () => {
    await openChallenge();
    await sleep(1500);                                                        // the pages load ahead when the window is idle
    for (const [key, pid, t] of NEW_TABS) {
      R.page_switch[key] = { first_ms: null, later_ms: [] };
      await nav(pid); await settle(700);
      R.page_switch[key].first_ms = await tab(pid, t); await settle(400);
      for (let k = 0; k < (QUICK ? 5 : 6); k++) { await tab(pid, OTHER[pid]); await settle(150); R.page_switch[key].later_ms.push(await tab(pid, t)); await settle(150); }
    }
  });

  const rule = (id) => ev((id) => { const r = document.querySelector(`#arc-rows tr[data-rule="${id}"]`); return r ? { verdict: r.dataset.verdict, text: r.innerText, value: r.children[1].innerText, badge: r.querySelector(".badge").innerText } : null; }, id);
  const ARC = ["certification", "Rocketry Challenge"], CH = ["structures", "Charge & vents"];

  // ---------------------------------------------------------------- the rules, the eggs and the limits
  await section("rules", "CERT-08", async () => {
    await openChallenge();
    await openTab(...ARC, 1200);
    const state = (await api("GET", "/v1/arc")).body, src = await text("#arc-source"), guide = await text("#arc-guidance");
    both("CERT-08 UX-CE6", "arc_year_and_link", "the rules' year, edition, date and address", src.includes(state.source.url) && /^https:\/\//.test(state.source.url) && src.includes("2027") && src.includes(state.source.date) && (await ev(() => document.querySelector("#arc-year").value)) === "2027", src);
    both("CERT-08 UX-CE6", "arc_check_current_rules", "check the current rules", /check the current rules/i.test(guide), guide);
    const rows = await ev(() => [...document.querySelectorAll("#arc-rows tbody tr")].map((r) => ({ id: r.dataset.rule, year: /2027, \d/.test(r.innerText), limit: r.querySelector(".ir-limits").innerText !== "" })));
    both("CERT-08 UX-CE6", "arc_rules_listed", "every rule with its section and year", rows.length === state.rows.length && rows.length >= 15 && rows.every((r) => r.year), rows);
    const mass = await rule("liftoff_mass"), eggs = await rule("eggs"), hand = await rule("approved_motor");
    both("CERT-08 UX-CE6", "arc_rule_passes", "a rule the rocket keeps passes, with its number", mass.verdict === "pass" && mass.badge === "Pass" && /\d.*(g|kg)/.test(mass.value), mass);
    both("CERT-08 UX-CE6", "arc_rule_fails", "a rule it breaks fails and says why", eggs.verdict === "fail" && eggs.badge === "Fail" && /add the eggs/i.test(eggs.text), eggs);
    both("CERT-08 UX-CE6", "arc_by_hand", "what the app cannot check is said", hand.verdict === "hand" && /by hand/i.test(hand.badge), hand);
    await shot("rules");
    // the eggs: two payload parts, one undo step
    const before = (await status()).undo;
    await click("#arc-egg-add"); await settle(1200);
    const e2 = await rule("eggs"), after = (await api("GET", "/v1/arc")).body;
    both("CERT-08 UX-CE6", "arc_eggs_added", "the eggs are added and the rule passes", e2.verdict === "pass" && after.eggs.aboard === 2 && /on board/.test(await text("#arc-eggs")), { before, e2, eggs: after.eggs.aboard });
    // a limit of the user's own, and back
    await change("#arc-lim-liftoff_mass-max_kg", "300 g"); await settle(900);
    const own = await rule("liftoff_mass"), marked = await text("#arc-own");
    both("CERT-08 UX-CE6", "arc_limit_edit", "a changed limit is used at once and marked as the user's", own.verdict === "fail" && /changed by you/.test(marked) && await exists("#arc-back-liftoff_mass-max_kg"), { own, marked });
    await click("#arc-back-liftoff_mass-max_kg"); await settle(900);
    both("CERT-08 UX-CE6", "arc_limit_back", "one click takes the rules' limit again", (await rule("liftoff_mass")).verdict === "pass" && !(await exists("#arc-back-liftoff_mass-max_kg")) && !(await exists("#arc-own")));
    await setPrefs({ unit_system: "Imperial" }); await openTab(...ARC, 1200);
    const imp = await rule("liftoff_mass"), len = await rule("overall_length");
    await setPrefs({ unit_system: "SI" }); await openTab(...ARC, 1200);
    both("CERT-08 UX-CE6", "arc_units", "masses and lengths follow the chosen units, the score stays in feet", /(oz|lb)/.test(imp.value) && /(in|ft)/.test(len.value) && /ft/.test(await text("#arc-goal")), { imp, len });
  });

  // ---------------------------------------------------------------- the score, its spread, the flights flown
  await section("score", "CERT-08", async () => {
    await openChallenge();
    await openTab(...ARC, 1000);
    both("CERT-08 UX-CE6", "arc_score_needs_flight", "without a flight the page says what to do", /fly the rocket/i.test(await text("#arc-need-flight")) && await exists("#arc-go-flight"));
    await api("POST", "/v1/arc/eggs", {}); await solve("flight"); await openTab(...ARC, 1200);
    const f = (await api("GET", "/v1/arc")).body.flight, shown = await text("#arc-flight");
    both("CERT-08 UX-CE6", "arc_score_shown", "score, altimeter reading and time of the simulated flight", f.points !== null && (await text("#arc-score .num")) === String(+f.points.toFixed(2)) && shown.includes(`${f.reading_ft} ft`), { f, shown });
    both("CERT-08 UX-CE6", "arc_score_needs_mc", "without a Monte Carlo the page says what to do", /monte carlo/i.test(await text("#arc-need-mc")) && await exists("#arc-go-mc"));
    await solve("mc"); await openTab(...ARC, 1600);
    const m = (await api("GET", "/v1/arc")).body.spread, dots = await count(".arc-target .arc-run");
    both("CERT-08 UX-CE6", "arc_score_distribution", "every run as a point, the histogram and the expected best two of three", m.n >= 50 && dots === m.runs.length && await exists("#arc-hist canvas") && (await text("#arc-p50 .num")) === String(+m.points.p50.toFixed(2)) && (await text("#arc-best .num")) === String(+m.best.expected.toFixed(2)), { n: m.n, dots });
    await shot("score");
    await click("#arc-event button", "Finals"); await settle(700);
    const mid = (await api("GET", "/v1/arc")).body.goal_ft;
    await change("#arc-finals-goal", "815"); await settle(700);
    const fin = (await api("GET", "/v1/arc")).body;
    await change("#arc-finals-goal", "900"); const refused = (await toasts()).some((t) => /775 and 825/.test(t)); await clearToasts();
    both("CERT-08 UX-CE6", "arc_finals_goal", "the finals' goal is the user's, inside the rules' range", mid === 800 && fin.goal_ft === 815 && refused && (await api("GET", "/v1/arc")).body.goal_ft === 815, { mid, goal: fin.goal_ft, refused });
    await click("#arc-event button", "Qualification"); await settle(500);
    // the flight sheet: three qualification flights, the best two count
    for (const [date, r, a, b] of [["2027-02-06", 812, 36.5, 36.5], ["2027-02-20", 795, 38.58, 38.62], ["2027-03-06", 842, 36, null]]) {
      await click("#arc-flight-add"); await settle(300);
      await change("#arc-f-date", date); await change("#arc-f-reading", String(r)); await change("#arc-f-t1", String(a)); if (b !== null) await change("#arc-f-t2", String(b));
      R.live_score = await text("#arc-f-score");
      if (date === "2027-02-06") await shot("flight_form");
      await click(".modal-actions .btn.primary"); await settle(700);
    }
    const pts = await ev(() => [...document.querySelectorAll("#arc-flights tbody tr")].map((r) => Number(r.dataset.points)));
    both("CERT-08 UX-CE6", "arc_flight_sheet", "a flight entered with its altimeter and its watches is scored", JSON.stringify(pts) === "[14,5,46]" && /46/.test(R.live_score), { pts, live: R.live_score });
    both("CERT-08 UX-CE6", "arc_best_two", "the best two of the three count", /19\b/.test(await text("#arc-best-sum")), await text("#arc-best-sum"));
    await ev(() => document.querySelector("#arc-sheet").scrollIntoView({ block: "nearest" })); await settle(300); await shot("flight_sheet");
  });

  // ---------------------------------------------------------------- the ejection charge, the pins and the vents
  await section("charges", "STR-14", async () => {
    await example(IN.example, true);
    await openTab(...CH, 1500);
    const st = (await api("GET", "/v1/charges")).body, b = st.bays[0], id = b.key;
    const bays = await ev(() => [...document.querySelectorAll('.sheet[data-tab="Charge & vents"] figure[data-bay]')].map((e) => e.dataset.bay));
    both("STR-14 UX-SR5", "charges_bays_from_design", "a card for every bay of the rocket, with its own measures", bays.length === st.bays.length && bays.length >= 1 && st.bays.every((x) => x.source === "design"), bays);
    both("STR-14 UX-SR5", "charges_label", "estimate: confirm with a ground test", /estimate: confirm with a ground test/i.test(await text("#ch-label")) && /ground test/i.test(await text(`#ch-bp-${id}`)));
    await shot("charges");
    const g0 = await text(`#ch-bp-${id} .num`);
    await change(`#ch-pressure_Pa-${id}`, "8 psi"); await settle(900);
    const now = (await api("GET", "/v1/charges")).body.bays[0], g1 = await text(`#ch-bp-${id} .num`);
    both("STR-14 UX-SR5", "charges_pressure_changes_grams", "another pressure gives other grams, in proportion", g0 !== g1 && Math.abs(now.bp_g / b.bp_g - now.pressure_Pa / b.pressure_Pa) < 1e-9, { g0, g1 });
    await click(`#ch-back-pressure_Pa-${id}`); await settle(700);
    both("STR-14 UX-SR5", "charges_source_shown", "the method and its sources, with their addresses", st.sources.charge.url && (await text("#ch-sources")).includes(st.sources.charge.url) && (await text("#ch-sources")).includes(st.sources.ground_tests.author));
    both("STR-14 UX-SR5", "charges_ground_tests", "what published ground tests needed", /published ground tests/.test(await text(`#ch-tests-${id}`)) && /\d.* to \d/.test(await text(`#ch-tests-${id}`)), await text(`#ch-tests-${id}`));
    // a bay of the user's own: the published worked example, 4 by 18 inches at 15 psi
    await click("#ch-add"); await settle(300);
    await change("#ch-new-name", "Test bay"); await change("#ch-new-diameter_m", "4 in"); await change("#ch-new-length_m", "18 in"); await click(".modal-actions .btn.primary"); await settle(900);
    const mine = (await api("GET", "/v1/charges")).body.bays.find((x) => x.source === "own");
    both("STR-14 UX-SR5", "charges_own_numbers", "a bay with the user's own numbers", !!mine && Math.abs(mine.bp_g - 1.75) < 0.0175 && (await text(`#ch-bay-${mine.key}`)).includes("Test bay"), mine && { g: mine.bp_g, name: mine.name });
    // pins: a small tube at 15 psi does not shear two #4-40 screws, which is said with the pressure that would; 30 psi does; twelve are too many
    const verdict = async () => [await ev((i) => document.getElementById(`ch-verdict-${i}`).dataset.verdict, id), await text(`#ch-verdict-${id}`)];
    const [v0, t0] = await verdict();
    await change(`#ch-pressure_Pa-${id}`, "30 psi"); await settle(900);
    const [v1, t1] = await verdict();
    both("STR-14 UX-SR5", "charges_pins_ok", "pins that hold in flight and let go", v1 === "ok" && /lets go/.test(t1) && /2 × /.test(t1), { v1, t1 });
    await change(`#ch-count-${id}`, "12"); await settle(900);
    const [v2, t2] = await verdict();
    both("STR-14 UX-SR5", "charges_pins_flagged", "a charge too small for the pins and too many pins are flagged with the reason", v0 === "charge_too_small" && /kPa/.test(t0) && v2 === "too_many_pins" && /Too many pins/.test(t2) && /shears \d+ pins/.test(t2), { v0, t0, v2, t2 });
    await shot("pins_flagged");
    await click(`#ch-reset-${id}`); await settle(700);
    await setPrefs({ unit_system: "Imperial" }); await openTab(...CH, 1200);
    const impF = await text(`#ch-f-${id} .num`), impV = await text("#ch-vent-table");
    await setPrefs({ unit_system: "SI" }); await openTab(...CH, 1200);
    both("STR-14 UX-SR5", "charges_units", "the numbers follow the chosen units", /lb/.test(impF) && /in/.test(impV), { impF });
    // into the Recovery tab: pressure and pins, then the same grams there
    await change(`#ch-pressure_Pa-${id}`, "25 psi"); await settle(900); await click(`#ch-use-${id}`); await settle(900); await solve("recovery"); await openTab(...CH, 1200);
    const used = (await api("GET", "/v1/charges")).body.bays[0];
    both("STR-14 UX-SR5", "charges_use_in_recovery", "the Recovery tab then solves with this charge", used.same_as_recovery === true && Math.abs(used.recovery.bp_g - used.bp_g) < 1e-9 && /Recovery uses this/.test(await text(`#ch-use-${id}`)), used.recovery);
    const table = await ev(() => [...document.querySelectorAll("#ch-vent-table tbody tr")].map((r) => ({ id: r.dataset.method, hole: r.children[1].innerText, drill: r.children[2].innerText, source: /https:/.test(r.children[3].innerText) })));
    both("STR-14 UX-SR5", "vents_two_methods", "the vent holes by two rules, each with its source and a drill", table.length === 2 && table.every((r) => /\d/.test(r.hole) && /in or .*mm/.test(r.drill) && r.source), table);
    await change("#ch-vent-ports", "3"); await settle(800);
    const three = await text("#ch-vent-table thead");
    both("STR-14 UX-SR5", "vents_ports", "another number of holes shares the area", /Each of 3 holes/.test(three) && (await api("GET", "/v1/charges")).body.vents.result.ports === 3, three);
    await ev(() => document.querySelector("#ch-vents").scrollIntoView({ block: "nearest" })); await settle(300); await shot("vents");
    // and into the level 3 package
    await click("#ch-to-pack"); await settle(1200);
    await click("#pk-pick button", "Level 3"); await settle(900);
    const row = await ev(() => { const r = document.querySelector('#pk-documents tr[data-doc="charges"]'); return r ? { status: r.dataset.status, on: r.querySelector("input").checked } : null; });
    both("STR-14 UX-SR5", "charges_to_pack", "the level 3 package holds the charges", !!row && row.on && row.status === "ready", row);
    await shot("level3_package");
  });

  // ---------------------------------------------------------------- contrast in four themes, the keyboard
  await section("contrast", "UX-CE6", async () => {
    await openChallenge(true);
    await ev(`(() => { ${samplerSource()}\n window.__t24aSample = sampleContrast; })()`);
    for (const th of THEMES) {
      await setPrefs({ theme: th, accent: "blue" });
      const agg = { samples: 0, lines: 0, worst_text: 99, worst_line: 99, worst_text_where: "", worst_line_where: "", tabs: [], fails: [] };
      for (const [key, pid, t] of NEW_TABS) {
        await openTab(pid, t, 900);
        const c = await ev(() => window.__t24aSample());
        agg.samples += c.texts; agg.lines += c.lines; agg.tabs.push(key);
        if (c.worst_text < agg.worst_text) { agg.worst_text = c.worst_text; agg.worst_text_where = `${key}: ${c.worst_text_where}`; }
        if (c.worst_line < agg.worst_line) { agg.worst_line = c.worst_line; agg.worst_line_where = `${key}: ${c.worst_line_where}`; }
        for (const f of c.fails) if (agg.fails.length < 20) agg.fails.push({ tab: key, ...f });
        if (th === "light") await shot(`light_${pid}`);
      }
      R.contrast[th] = agg; log(`contrast ${th}: ${agg.samples} texts, worst text ${agg.worst_text.toFixed(2)} (${agg.worst_text_where}), worst line ${agg.worst_line.toFixed(2)} (${agg.worst_line_where})`);
    }
    await setPrefs({ theme: "dark", accent: "blue" });
  });

  await section("keyboard", "UX-CE6", async () => {
    await openChallenge(true);
    for (const [key, pid, t] of NEW_TABS) {
      await openTab(pid, t, 700);
      await ev(() => { for (const d of document.querySelectorAll(".page:not([hidden]) details")) d.open = true; });                        // what a fold holds is walked too
      // reached = the element, or one with the same stable key (tag, id, aria-label, text): a tab that redraws makes new elements
      const start = await ev(() => { window.__seen = new Set(); window.__keys = new Set(); window.__key = (e) => `${e.tagName}|${e.id || ""}|${e.getAttribute("aria-label") || ""}|${(e.textContent || "").trim().slice(0, 40)}`;
        const pg = document.querySelector(".page:not([hidden])"); const f = pg.querySelector("a[href], button:not([disabled]):not([tabindex='-1']), input:not([disabled]):not([hidden]):not([tabindex='-1']), select:not([disabled]), textarea"); f.focus(); window.__seen.add(document.activeElement); window.__keys.add(window.__key(document.activeElement)); return f.outerHTML.slice(0, 80); });
      const total = await ev(() => document.querySelectorAll("a[href], button, input, select, textarea, [tabindex='0'], summary").length);
      for (let i = 0; i < total + 20; i++) { await page.keyboard.press("Tab"); const back = await ev((i) => { const a = document.activeElement; if (!a || a === document.body) return false; const again = i > 10 && window.__seen.has(a) && [...window.__seen][0] === a; window.__seen.add(a); window.__keys.add(window.__key(a)); return again; }, i); if (back) break; }
      const c = await ev(() => { const pg = document.querySelector(".page:not([hidden])"), vis = (e) => { const b = e.getBoundingClientRect(), s = getComputedStyle(e); return b.width > 0 && b.height > 0 && s.visibility !== "hidden" && !e.closest("[hidden]"); };
        const all = [...pg.querySelectorAll("a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex='-1'])")].filter(vis).filter((e) => e.tabIndex >= 0);
        const missed = all.filter((e) => !window.__seen.has(e) && !window.__keys.has(window.__key(e))); return { focusable: all.length, reached: all.length - missed.length, missed: missed.slice(0, 5).map((e) => window.__key(e)) }; });
      R.keyboard.tabs[key] = c; if (c.reached !== c.focusable) log(`  keyboard ${key}: ${c.reached} of ${c.focusable}; missed ${c.missed.join(", ")} (from ${start})`);
    }
    cov("UX-CE6 UX-SR5", "every new page is walked with Tab", Object.values(R.keyboard.tabs).every((c) => c.focusable > 0 && c.reached === c.focusable));
  });

  await nav("home");
  cov("UX-CE6 UX-SR5", "no page shows a bare 'null', 'undefined' or 'NaN'", !strays.length, strays.slice(0, 12));
  R.stray_words = strays.length; R.strays = strays.slice(0, 12);
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.external_requests = ext.length;
  R.external_urls = ext.slice(0, 5);
  for (const id of T24A_IDS) if (!R.ids[id]) cov(id, "asserted", false, "no assertion ran");
  return R;
}

(async () => {
  let handle = null;
  try {
    fs.mkdirSync(path.join(OUT, "ui"), { recursive: true });
    if (!fs.existsSync(INPUTS)) throw new Error(`${INPUTS} not found: run tools/run_T24a.py e2edata first`);
    const IN = JSON.parse(fs.readFileSync(INPUTS, "utf8"));
    handle = await getPage(loadPlaywright());
    const R = await run(handle.page, IN);
    fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify(R, null, 1).split(HOME).join("~") + "\n");
    const fails = Object.entries(R.ids).flatMap(([id, a]) => a.filter((x) => !x.ok).map((x) => `${id}: ${x.name}`));
    log(`e2e_T24a: ${Object.values(R.ids).flat().length} assertions, ${fails.length} failed; features failed: ${Object.entries(R.features).filter(([, v]) => !v).map(([k]) => k).join(", ") || "none"}; ${R.console_errors} console errors, ${R.stray_words} stray words, ${R.external_requests} external requests`);
    for (const f of fails) log(`  failed: ${f}`);
    for (const e of R.all_console_errors.slice(0, 10)) log(`  console: ${e.slice(0, 300)}`);
    await Promise.race([handle.close(), sleep(15000)]);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T24a: could not run: ${homeOut(String(e.stack || e))}`);
    try { fs.writeFileSync(path.join(OUT, "ui.json"), JSON.stringify({ source: SOURCE, date: new Date().toISOString(), error: homeOut(String(e.message || e)).slice(0, 500) }, null, 1) + "\n"); } catch (_) { /* ignore */ }
    try { if (handle) await Promise.race([handle.close(), sleep(15000)]); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
