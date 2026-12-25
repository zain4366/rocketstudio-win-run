#!/usr/bin/env node
// e2e_T17.cjs - T17 end-to-end run of the Reports, Simple flight wizard, Certification, Flight Card, Explorer (Design diff) and Help
// pages, Show calculation on every KPI card, and the Flight page's Max-Q sigma unit (T16 carry-over). Playwright over CDP into the
// installed app's WebView2 window on the laptop (source "webview2"), or a local Chrome against the development sidecar in the
// cloud (source "chrome-cloud", which verify_T17 never counts). verify_T17 reads <out>/ui/e2e.json: P1 page switches, U1
// coverage, R2 report numbers (preview vs the exported PDFs saved in <out>/ui/pdf, read back by verify_T17 with pypdf, and the
// same numbers on the module pages), K1 Show calculation per KPI card, K2 help, C2 guidance banner, S1 Simple mode from a kit and
// from an .ork file, M1 sigma units on the Flight cards.
//
// Usage
//   node e2e_T17.cjs --cdp 9333 --out results/T17 --source webview2 --ork results/T17/fixtures/simple.ork
//   node e2e_T17.cjs --chrome /usr/bin/google-chrome --url http://127.0.0.1:PORT/auth?token=T --out DIR --source chrome-cloud --ork F
// Exit 0 when the run finished (verify_T17 judges), 2 when it could not run.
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
const OUT = path.resolve(args.out || "results/T17");
const SOURCE = args.source || "unknown";
const MC_RUNS = Number(args.runs || 40);
const W = 1536, H = 864;
const NEW_PAGES = ["reports", "certification", "flight-card", "simple", "explorer", "help"];
const KPI_PAGES = ["propellants", "solid", "nozzle", "motor-library", "designer", "aero", "structures", "flight", "monte-carlo", "flight-card", "certification"];
const V01 = ["propellants", "solid", "nozzle", "motor-library", "designer", "aero", "structures", "flight", "monte-carlo"];
const KINDS = ["solid_motor", "flight", "design_review", "flight_card", "design_diff"];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HOME = os.homedir();
const homeOut = (x) => (typeof x === "string" && HOME && HOME.length > 3 ? x.split(HOME).join("~") : x);
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a.map(homeOut));
const EXPECTED = /422 \(Unprocessable|404 \(Not Found\)/;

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
  const R = { source: SOURCE, date: new Date().toISOString(), screenshots: [], coverage: {}, perf: { page_switch: {} }, notes: [], reports: {},
    kpi_calc: {}, help: {}, cert: {}, simple: {}, sigma_units: { cards: [] } };
  const cov = (id, name, ok, detail) => {
    (R.coverage[id] = R.coverage[id] || []).push({ name, ok: !!ok, ...(detail !== undefined ? { detail } : {}) });
    if (!ok) log(`  FAILED ${id}: ${name}`, detail === undefined ? "" : JSON.stringify(detail).slice(0, 300));
  };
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
  // every HTTP error answer with its route, so a console error can be traced to the request that caused it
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
    const file = `T17_${pageName}_${name}_${theme}_${w}x${h}.png`;
    const png = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, "ui", file), Buffer.from(png.data, "base64"));
    const overflow = await ev(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    R.screenshots.push({ page: pageName, name, theme, file, w, h, dpr: 1, console_errors: consoleErrors.filter((e) => !EXPECTED.test(e)), overflow_x: overflow });
    consoleErrors = [];
  };
  const both = async (pageName, name, prep) => { for (const th of ["dark", "light"]) { await setTheme(th); if (prep) await prep(); await shot(pageName, name, th); } await setTheme("dark"); };
  const job = async (route, body = {}, ms = 600000) => {
    const r = await api("POST", route, body);
    if (r.status !== 202 && r.status !== 200) return { state: "failed", why: r.body };
    const id = r.body && r.body.job_id;
    if (!id) return { state: "done", body: r.body };
    const end = Date.now() + ms;
    while (Date.now() < end) { const s = (await api("GET", `/v1/jobs/${id}`)).body || {}; if (["done", "failed", "cancelled"].includes(s.state)) return s; await sleep(400); }
    return { state: "timeout" };
  };
  const refresh = () => ev(() => window.__rs.project.refresh());
  const section = async (name, fn) => { try { await fn(); } catch (e) { log(`  section ${name} crashed: ${e.message}`); R.notes.push(`${name}: ${String(e.message).slice(0, 300)}`); cov("UX-HE1", `section ${name} ran`, false, String(e.message).slice(0, 300)); } };
  const screenText = (sel) => ev((s) => {
    const [pageId, id] = s.split("#");
    const el = document.getElementById(id);
    if (!el) return null;
    const n = el.querySelector(".kpi-value .num") || el.querySelector(".num") || el;
    const t = (n.textContent || "").trim();
    return t.split(" · ")[0].trim();
  }, sel);

  // ---------------------------------------------------------------- start: app ready, Full mode, an empty project
  await waitFor(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, 60000);
  await sleep(3500);
  await api("POST", "/v1/project/new", { name: "T17 e2e" });
  await api("POST", "/v1/project/settings", { mode: "full" });
  await refresh();
  await setTheme("dark");

  // ---------------------------------------------------------------- P1 page switch for each new page (UX-PF1)
  await section("page switch", async () => {
    for (const id of NEW_PAGES) {
      await nav("home");
      const first = await nav(id);
      const later = [];
      for (let k = 0; k < 4; k++) { await nav("home"); later.push(await nav(id)); }
      R.perf.page_switch[id] = { first_ms: first, later_ms: later };
      log(`page switch ${id}: first ${first && first.toFixed(1)} ms, later ${later.map((x) => x.toFixed(1)).join(", ")}`);
    }
  });

  // ---------------------------------------------------------------- the project: rocket, motor, site, wind; solid motor and nozzle too
  let fixture = null;
  await section("project", async () => {
    let st = (await api("POST", "/v1/design/new", { kind: "starter" })).body;
    st = (await api("POST", "/v1/design/motor", { mount_id: st.mounts[0].id, key: "generic:generic-h" })).body;
    await api("POST", "/v1/flight/environment", { inputs: { site: { elevation_m: 300, latitude_deg: 40.0, longitude_deg: -105.0 }, rail: { length_m: 2.0, inclination_deg: 87.0, heading_deg: 0.0 },
      wind: { levels: [{ height_agl_m: 0, speed_m_s: 3, from_deg: 270 }, { height_agl_m: 500, speed_m_s: 8, from_deg: 250 }] } } });
    const fl = await job("/v1/flight/solve");
    const rc = await job("/v1/recovery/solve");
    const sd = (await api("GET", "/v1/solid/defaults")).body || {};
    const motor = sd.inputs || null;
    if (motor) await api("POST", "/v1/project/inputs", { module: "solid", inputs: motor });
    const so = motor ? await job("/v1/project/solve", { module: "solid" }) : { state: "no example motor" };
    await api("POST", "/v1/project/inputs", { module: "nozzle", inputs: { engine: { source: "solid" } } });
    const nz = await job("/v1/project/solve", { module: "nozzle" });
    await refresh();
    log(`project: flight ${fl.state}, recovery ${rc.state}, solid ${so.state}, nozzle ${nz.state}`);
    cov("RPT-01", "the test project solves (flight, recovery, solid motor, nozzle)", fl.state === "done" && rc.state === "done" && so.state === "done", { fl: fl.state, rc: rc.state, so: so.state, nz: nz.state });
    // the Monte Carlo for the Flight cards' sigma (UX-C19) and the Monte Carlo KPIs
    await api("POST", "/v1/mc/inputs", { inputs: { runs: MC_RUNS } });
    const mc = await job("/v1/mc/run", {}, 1800000);
    log(`monte carlo ${MC_RUNS} runs: ${mc.state}`);
    await refresh();
    const doc = (await api("GET", "/v1/project/document")).body;
    fixture = typeof doc === "string" ? doc : (doc && (doc.text || doc.document)) || null;
    // a propellant point on the Propellants page (its own inputs) for the propellant KPI cards
    await nav("propellants");
    await waitFor(() => { const pg = window.__rs.shell.pages.get("propellants"); return pg && pg.test && pg.test.state.inp; }, null, 20000);
    await ev(async () => { const pg = window.__rs.shell.pages.get("propellants"); await fetch("/v1/project/inputs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ module: "thermo", inputs: pg.test.state.inp }) }); });
    const th = await job("/v1/project/solve", { module: "thermo" });
    await refresh();
    log(`propellants: ${th.state}`);
  });

  // ---------------------------------------------------------------- M1 / UX-C19: Flight cards, sigma and delta in the card's unit
  await section("sigma units", async () => {
    await nav("flight");
    await ev(() => window.__flight.reload && window.__flight.reload());
    await ev(() => window.__flight.frame.setTab(0));
    await settle(800);
    const cards = await ev(() => [...document.querySelectorAll("#fl-kpis .kpi")].map((k) => {
      const s = k.querySelector(".kpi-sigma");
      const d = k.querySelector(".kpi-delta .mono");
      return { id: k.id.replace(/^fl-kpi-/, "fl-kpi-").replace("fl-kpi-maxq", "fl-kpi-max_q"), value: (k.querySelector(".kpi-value .num") || {}).textContent || "",
        sigma: s && !s.hidden ? ((s.querySelector(".mono") || {}).textContent || null) : null, delta: d ? d.textContent : null };
    }));
    R.sigma_units.cards = cards;
    const unit = (t) => ((t || "").replace(/^[±+−\-\s]*[\d.,]+(?:e[−+\-]?\d+)?\s*/, "").trim());
    const bad = cards.filter((c) => (c.sigma && unit(c.sigma) !== unit(c.value)) || (c.delta && unit(c.delta) !== unit(c.value)));
    const mq = cards.find((c) => c.id === "fl-kpi-max_q") || {};
    cov("UX-C19", "every Flight card's ± 1σ and delta are in the card's own unit (Max-Q in kPa, not MPa)", !bad.length && !!mq.sigma && cards.filter((c) => c.sigma).length >= 5, { bad, mq });
    await both("flight", "summary_sigma_units");
  });

  // ---------------------------------------------------------------- K1 Show calculation on every KPI card of every page
  await section("show calculation", async () => {
    for (const pid of KPI_PAGES) {
      await nav(pid);
      if (pid === "certification") await ev(() => window.__cert.select("NAR", "L1"));
      if (pid === "motor-library") await waitFor(() => document.querySelector('.page[data-page-id="motor-library"] #ml-kpi-it'), null, 20000);
      if (pid === "designer") await waitFor(() => /\d/.test((document.getElementById("rd-strip-margin") || {}).textContent || ""), null, 20000);
      if (pid === "aero") await waitFor(() => document.getElementById("aero-kpi-cp"), null, 20000);
      if (pid === "solid") await ev(() => { const pg = window.__rs.shell.pages.get("solid"); if (pg && pg.frame) pg.frame.setTab(1); });
      await settle(1500);
      const ids = await ev((pid) => {
        const root = document.querySelector(`.page[data-page-id="${pid}"]`);
        if (!root) return [];
        const out = [];
        root.querySelectorAll(".kpi").forEach((k, i) => {
          const n = k.querySelector(".kpi-value .num");
          if (!n || !n.dataset.si || !Number.isFinite(+n.dataset.si) || k.closest("[hidden]")) return;
          k.dataset.e2eCalc = `${pid}-${i}`;
          out.push({ key: k.dataset.e2eCalc, id: k.id || `${pid}#${i}`, strip: false });
        });
        root.querySelectorAll("[data-kpi]").forEach((s) => { if (s.closest("[hidden]")) return; s.dataset.e2eCalc = s.dataset.kpi; out.push({ key: s.dataset.kpi, id: s.dataset.kpi, strip: true }); });
        return out;
      }, pid);
      const cards = [];
      for (const c of ids) {
        const r = await ev(async (c) => {
          const el = document.querySelector(`[data-e2e-calc="${c.key}"]`);
          if (!el) return { id: c.id, gone: true };
          const btn = c.strip ? el.querySelector(".rd-strip-calc") : el.querySelector("button.kpi-calc");
          const valEl = c.strip ? el.querySelector(".rd-strip-value") : el.querySelector(".kpi-value .num");
          const card = ((valEl || {}).textContent || "").split(" · ")[0].trim();
          if (!btn) return { id: c.id, has_button: false, card };
          btn.click();
          const t0 = performance.now();
          let m = null;
          while (performance.now() - t0 < 10000) {
            m = document.querySelector(".modal .calc");
            const res = m && m.querySelector(".calc-result-value .num");
            if (m && m.querySelector(".calc-formula .katex, .calc-formula.tex-failed") && res && res.textContent && res.textContent !== "—" && !/\.\.\.|…/.test(res.textContent)) break;
            await new Promise((r) => setTimeout(r, 100));
          }
          await new Promise((r) => setTimeout(r, 300));
          const out = { id: c.id, has_button: true, card,
            katex: m ? m.querySelectorAll(".calc-formula .katex").length : 0, katex_errors: m ? m.querySelectorAll(".katex-error, .tex-failed").length : 0,
            inputs: m ? (m.querySelector("table.calc-table tbody") ? m.querySelector("table.calc-table tbody").children.length : 0) : 0,
            result: m ? ((m.querySelector(".calc-result-value .num") || {}).textContent || "").trim() : "",
            reference: m ? [...m.querySelectorAll(".calc-ref")].map((x) => x.textContent).join(" | ") : "" };
          document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
          await new Promise((r) => setTimeout(r, 150));
          document.querySelectorAll(".scrim").forEach((s) => s.remove());
          return out;
        }, c);
        if (!r.gone) cards.push(r);
      }
      R.kpi_calc[pid] = { cards };
      const bad = cards.filter((c) => !c.has_button || !c.katex || c.katex_errors || !(c.inputs >= 1) || c.result !== c.card || !c.reference);
      log(`show calculation ${pid}: ${cards.length} cards, ${bad.length} not right`);
      cov("HLP-02", `${pid}: every KPI card opens Show calculation with formula, inputs, the card's result and a reference`, cards.length > 0 && !bad.length, bad.slice(0, 3));
    }
    // one modal in both themes, for the owner
    await nav("flight");
    await ev(() => window.__flight.frame.setTab(0));
    await settle(500);
    for (const th of ["dark", "light"]) {
      await setTheme(th);
      await ev(() => document.querySelector("#fl-kpi-apogee button.kpi-calc").click());
      await waitFor(() => document.querySelector(".modal .calc-formula .katex"), null, 10000);
      await shot("flight", "show_calculation", th);
      await ev(() => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); document.querySelectorAll(".scrim").forEach((s) => s.remove()); });
    }
    await setTheme("dark");
    cov("HLP-05", "every Show calculation names a textbook reference", Object.values(R.kpi_calc).every((p) => p.cards.every((c) => c.reference)), null);
  });

  // ---------------------------------------------------------------- Certification (UX-CE1, CE2, CERT-01)
  // ---------------------------------------------------------------- HLP-07 (UI): the credibility popover on KPI cards, to the methods page
  await section("credibility", async () => {
    const out = [];
    for (const [pid, card] of [["aero", "aero-kpi-cp"], ["flight", "fl-kpi-apogee"], ["nozzle", null]]) {
      await nav(pid);
      if (pid === "flight") await ev(() => window.__flight.frame.setTab(0));
      await settle(900);
      const r = await ev(async ([pid, card]) => {
        const root = document.querySelector(`.page[data-page-id="${pid}"]`);
        const k = card ? document.getElementById(card) : [...root.querySelectorAll(".kpi")].find((x) => x.querySelector("button.badge-btn") && !x.closest("[hidden]"));
        const b = k && k.querySelector("button.badge-btn");
        if (!b) return { pid, card, badge: false };
        b.click();
        const t0 = performance.now();
        let pop = null;
        while (performance.now() - t0 < 5000 && !(pop = document.querySelector(".popover.cred-pop"))) await new Promise((r) => setTimeout(r, 100));
        await new Promise((r) => setTimeout(r, 300));
        const dl = pop ? [...pop.querySelectorAll(".cred-dl dt")].map((d) => [d.textContent, (d.nextElementSibling || {}).textContent || ""]) : [];
        const link = pop && pop.querySelector("#cred-open-methods");
        return { pid, card: k.id || null, badge: true, open: !!pop, method: (dl.find(([t]) => t === "Method") || [])[1] || "", reference: (dl.find(([t]) => t === "Reference") || [])[1] || "",
          sections: pop ? [...pop.querySelectorAll(".cred-sub")].map((x) => x.textContent) : [], help: link ? link.dataset.help : null };
      }, [pid, card]);
      if (r.open && r.help) {
        if (pid === "aero") await shot("aero", "credibility_popover", "dark");
        const shown = ev(() => new Promise((res) => addEventListener("rs:pageshown", (e) => res(e.detail), { once: true })));
        await ev(() => document.getElementById("cred-open-methods").click());
        await shown;
        r.help_opened = await waitFor((m) => window.__help && window.__help.state.page === m && document.querySelector('.page[data-page-id="help"] .katex') ? m : null, r.help, 15000);
      }
      await ev(() => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); document.querySelectorAll(".popover").forEach((x) => x.remove()); });
      out.push(r);
    }
    R.credibility = out;
    cov("HLP-07", "a KPI card's verification badge opens the credibility popover (status, method, reference, range check, input pedigree) and its link opens that method's offline methods page",
      out.length === 3 && out.every((r) => r.open && r.reference && r.reference !== "—" && r.sections.includes("Range check") && r.sections.includes("Input pedigree") && r.help && r.help_opened === r.help), out);
  });

  await section("certification", async () => {
    await nav("certification");
    await ev(() => window.__cert.select("NAR", "L1"));
    await settle(600);
    const c = await ev(() => ({ banner: ((document.querySelector("#cert-banner .banner-text") || {}).textContent || "").trim(),
      verdict: (document.getElementById("cert-check") || {}).dataset ? document.getElementById("cert-check").dataset.verdict : null,
      rule: (document.getElementById("cert-rule") || {}).textContent || "", items: document.querySelectorAll("#cert-checklist .cert-item").length,
      dated: /Dated \d{4}-\d{2}-\d{2}/.test((document.getElementById("cert-source") || {}).textContent || "") }));
    R.cert = c;
    cov("UX-CE1", "organisation and level from the dated rules file; the motor class checked against L1 (pass for an H)", c.verdict === "pass" && /H and I/.test(c.rule) && c.dated, c);
    cov("CERT-01", "the guidance banner: Guidance only; check your organisation's current rules.", c.banner === "Guidance only; check your organisation's current rules.", c.banner);
    await both("certification", "level");
    await ev(() => window.__cert.frame.setTab(1));
    await settle(400);
    const items = await ev(() => [...document.querySelectorAll("#cert-checklist .cert-item")].map((i) => ({ id: i.dataset.id, status: i.dataset.status, link: !!i.querySelector("button") })));
    cov("UX-CE2", "the checklist lists what L1 usually needs, each with its status and a link to the page that makes it", items.length >= 4 && items.some((i) => i.status === "done") && items.filter((i) => i.link).length >= 3, items);
    await both("certification", "checklist", async () => { await ev(() => window.__cert.frame.setTab(1)); });
    await api("POST", "/v1/cert/select", { org: "NAR", level: "L2" });
    const l2 = (await api("GET", "/v1/cert/state")).body;
    cov("CERT-01", "an H motor is below L2 (needs J to L)", l2.check && l2.check.verdict === "below", l2.check);
    await api("POST", "/v1/cert/limits", { org: "NAR", level: "L2", min_class: "H" });
    const l2e = (await api("GET", "/v1/cert/state")).body;
    cov("CERT-01", "an edited L2 lowest class (H) changes the verdict, marked as edited", l2e.check && l2e.check.verdict === "pass" && l2e.check.edited.min_class === "H", l2e.check);
    await api("POST", "/v1/cert/limits", { org: "NAR", level: "L2", min_class: "J" });
    await api("POST", "/v1/cert/select", { org: "NAR", level: "L1" });
  });

  // ---------------------------------------------------------------- Flight card (UX-FC1, RPT-06)
  await section("flight card", async () => {
    await nav("flight-card");
    await ev(() => window.__flightcard.reload());
    await settle(400);
    const before = await ev(() => [...document.querySelectorAll("#fc-fields tr")].map((r) => ({ id: r.dataset.field, status: r.dataset.status, text: r.textContent })));
    cov("UX-FC1", "a field the project cannot fill says Missing: and what to do (flyer before it is typed)", before.some((f) => f.id === "flyer" && f.status === "missing" && /Missing: Flyer/.test(f.text)), before.slice(0, 2));
    await both("flight-card", "missing_flyer");
    await ev(() => window.__flightcard.save({ flyer: "T. Flyer", member_number: "12345", site_name: "Club field" }, "e2e"));
    await settle(600);
    const after = await ev(() => [...document.querySelectorAll("#fc-fields tr")].map((r) => ({ id: r.dataset.field, status: r.dataset.status, text: r.textContent })));
    cov("UX-FC1", "with the flyer, number and site typed every field is filled", after.length >= 20 && after.every((f) => f.status === "ok"), after.filter((f) => f.status !== "ok"));
    cov("RPT-06", "the card shows rocket, motor and class, lift-off mass, CG/CP and margin, apogee, recovery and deployment, site, rail, wind, checks",
      ["rocket", "motor", "motor_class", "liftoff_mass", "cg", "cp", "stability", "apogee", "recovery", "deployment", "launch_site", "rail", "wind", "safety_checks"].every((k) => after.some((f) => f.id === k)), after.map((f) => f.id));
    await both("flight-card", "card");
    await ev(() => window.__flightcard.frame.setTab(1));
    await settle(600);
    cov("UX-FC1", "print preview in the light theme with sign-off boxes", await ev(() => !!document.querySelector("#fc-pages .rp-page .rp-signoff")), null);
    await both("flight-card", "print_preview", async () => { await ev(() => window.__flightcard.frame.setTab(1)); });
    const ex = await ev(() => window.__flightcard.exportCard());
    cov("RPT-06", "Export PDF writes the flight card to the export folder", !!(ex && ex.name && ex.bytes > 1000), ex);
    // stale: a design change marks the card's fields stale and names the module; undo restores
    const d = (await api("GET", "/v1/design/state")).body;
    const fins = [];
    (function walk(c) { if (c.type === "trapezoid_fins") fins.push(c); (c.children || []).forEach(walk); })(d.design.rocket);
    await api("POST", "/v1/design/edit", { command: { op: "set", ids: [fins[0].id], path: "span_m", value: fins[0].span_m + 0.005 } });
    await refresh();
    const stale = (await api("GET", "/v1/flycard/state")).body;
    cov("UX-FC1", "values flagged stale when the design changed after the card was made (module named)", stale.stale.length > 0 && (stale.status.stale || []).length > 0, { stale: stale.stale, mods: (stale.status.stale || []).map((m) => m.title) });
    await api("POST", "/v1/project/undo", {});
    await refresh();
  });

  // ---------------------------------------------------------------- Reports: every kind, preview vs exported PDF, module pages (R2)
  await section("reports", async () => {
    // a second version for the design diff: the current project as a file, then a changed fin span and a new flight
    const d = (await api("GET", "/v1/design/state")).body;
    const fins = [];
    (function walk(c) { if (c.type === "trapezoid_fins") fins.push(c); (c.children || []).forEach(walk); })(d.design.rocket);
    await api("POST", "/v1/design/edit", { command: { op: "set", ids: [fins[0].id], path: "span_m", value: fins[0].span_m + 0.01 } });
    await job("/v1/flight/solve");
    await job("/v1/recovery/solve");
    await refresh();
    await nav("explorer");
    if (fixture) await ev(([t]) => window.__explorer.setFile("a", t, "version1.rocketstudio"), [fixture]);
    await settle(1000);
    cov("UX-DF1", "two versions: changed inputs, key results with better/worse, overlaid plots and side views", await ev(() => document.querySelectorAll("#df-input-table tbody tr").length >= 1
      && document.querySelectorAll("#df-kpi-table tbody tr").length >= 3 && !!document.querySelector("#df-plots canvas, #df-plots .plot") && !!document.querySelector("#df-side polyline")), null);
    const df = await ev(() => ({ inputs: [...document.querySelectorAll("#df-input-table tbody tr")].map((r) => r.dataset.path), arrows: document.querySelectorAll("#df-kpi-table .delta").length }));
    cov("EXP-04", "the diff names the changed input (fin span) and moves the key results", df.inputs.some((p) => /span_m$/.test(p)) && df.arrows >= 1, df);
    await both("explorer", "design_diff");
    await nav("reports");
    await waitFor(() => window.__reports && window.__reports.state.kinds.length, null, 20000);
    for (const kind of KINDS) {
      if (kind === "design_diff" && fixture) await ev(([t]) => { const S = window.__reports.state; S.diffText = t; S.diffName = "version1.rocketstudio"; S.diffWith = "file"; }, [fixture]);
      await ev((k) => window.__reports.setKind(k), kind);
      await waitFor((k) => window.__reports.state.last && window.__reports.state.last.kind === k && !window.__reports.state.building, kind, 60000);
      await settle(500);
      const pv = await ev(() => ({ id: window.__reports.state.last.id, numbers: window.__reports.view.numbers(), doc: window.__reports.state.last.doc.numbers.filter((n) => n.screen) }));
      const b64 = await ev(async (rid) => { const r = await fetch(`/v1/reports/pdf?id=${rid}`); const buf = new Uint8Array(await r.arrayBuffer()); let s = ""; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000)); return btoa(s); }, pv.id);
      fs.mkdirSync(path.join(OUT, "ui", "pdf"), { recursive: true });
      fs.writeFileSync(path.join(OUT, "ui", "pdf", `${kind}.pdf`), Buffer.from(b64, "base64"));
      if (kind === "flight") await both("reports", "builder_flight", async () => { await ev(() => window.__reports.frame.setTab(0)); });
      if (kind === "design_review") await both("reports", "preview_design_review", async () => { await ev(() => window.__reports.frame.setTab(1)); });
      const refs = [];
      for (const n of pv.doc) {
        await nav(n.screen.split("#")[0]);
        if (n.screen.startsWith("explorer#") && fixture) await ev(([t]) => window.__explorer.setFile("a", t, "version1.rocketstudio"), [fixture]);
        await settle(n.screen.startsWith("designer#") ? 1500 : 900);
        refs.push({ key: n.key, pdf: n.text, screen: await screenText(n.screen) });
      }
      await nav("reports");
      R.reports[kind] = { pdf: `pdf/${kind}.pdf`, preview: pv.numbers, screen_refs: refs };
      const exp = await ev(() => window.__reports.exportPdf());
      cov("UX-RP3", `${kind}: Export PDF writes the file`, !!(exp && exp.bytes > 1000), exp);
      cov("RPT-01", `${kind}: the preview shows the PDF's numbers (${pv.numbers.length}) and ${refs.length} also stand on a module page`, pv.numbers.length > 5 && refs.length >= 1 && refs.every((r) => r.screen === r.pdf), refs.filter((r) => r.screen !== r.pdf).slice(0, 3));
      log(`report ${kind}: ${pv.numbers.length} numbers, ${refs.length} module-page refs`);
    }
    const order = await ev(async () => {
      const R = window.__reports;
      await R.setKind("flight");
      const before = R.state.order.flight.slice();
      document.querySelector("#rp-sections li:nth-child(2) button[aria-label^='Move'][aria-label$='up']").click();
      await new Promise((r) => setTimeout(r, 1500));
      const after = R.state.order.flight.slice();
      const secs = R.state.last.doc.sections.map((s) => s.id);
      return { before, after, secs };
    });
    cov("UX-RP1", "the section checklist reorders (button) and the preview follows the new order", order.after[0] === order.before[1] && order.secs.indexOf(order.after[0]) < order.secs.indexOf(order.after[1]), order);
    cov("UX-RP2", "live preview with page thumbnails", await ev(() => document.querySelectorAll("#rp-thumbs .rp-thumb").length >= 1 && document.querySelectorAll("#rp-pages .rp-page").length >= 1), null);
    await api("POST", "/v1/project/undo", {});
    await refresh();
  });

  // ---------------------------------------------------------------- Help (UX-HE1, HLP-01, HLP-05, About EX-01/EX-02)
  await section("help", async () => {
    await nav("help");
    await waitFor(() => window.__help && window.__help.state.index, null, 20000);
    const methods = [];
    for (const m of V01) {
      await ev((mm) => window.__help.openPage(mm), m);
      await waitFor(() => document.querySelectorAll("#help-doc .help-eq .katex").length > 0, null, 10000);
      methods.push(await ev((mm) => ({ module: mm, katex: document.querySelectorAll("#help-doc .help-eq .katex").length,
        katex_errors: document.querySelectorAll("#help-doc .katex-error, #help-doc .tex-failed").length, refs: document.querySelectorAll("#help-doc .help-ref").length }), m));
    }
    await both("help", "methods_flight", async () => { await ev(() => window.__help.openPage("flight")); await settle(500); });
    await ev(() => window.__help.frame.setTab(1));
    await settle(500);
    const terms = await ev(() => document.querySelectorAll("#help-glossary dt").length);
    await both("help", "glossary", async () => { await ev(() => window.__help.frame.setTab(1)); });
    await ev(() => window.__help.frame.setTab(3));
    await settle(400);
    const about = await ev(() => ({ exceptions_shown: [...document.querySelectorAll("#help-exceptions tr[data-ex]")].map((r) => r.dataset.ex), text: (document.getElementById("help-about") || {}).textContent || "" }));
    await both("help", "about", async () => { await ev(() => window.__help.frame.setTab(3)); });
    R.help = { methods, glossary: { terms }, about: { exceptions_shown: about.exceptions_shown }, offline: true };
    cov("HLP-01", "methods pages of every v0.1 module open with their equations drawn by KaTeX", methods.length === V01.length && methods.every((m) => m.katex >= 1 && !m.katex_errors), methods);
    cov("HLP-05", "every methods-page equation lists its textbook reference", methods.every((m) => m.refs >= m.katex), methods.map((m) => [m.module, m.katex, m.refs]));
    cov("UX-HE1", "glossary and About open offline; About discloses EX-01 and EX-02 (substrate.office.com, odc.officeapps.live.com)",
      terms >= 25 && about.exceptions_shown.includes("EX-01") && about.exceptions_shown.includes("EX-02") && /substrate\.office\.com/.test(about.text), { terms, ex: about.exceptions_shown });
    await nav("designer");
    await ev(() => { const f = document.querySelector('.page[data-page-id="designer"] .field input, .page[data-page-id="designer"] input'); if (f) f.focus(); document.dispatchEvent(new KeyboardEvent("keydown", { key: "F1", bubbles: true })); });
    const f1 = await waitFor(() => document.getElementById("help-open-methods"), null, 5000);
    if (f1) { await ev(() => document.getElementById("help-open-methods").click()); await settle(1200); }
    const f1page = await ev(() => (document.querySelector("#help-doc h2") || {}).textContent || "");
    cov("UX-HE1", "F1 on a page opens its methods page in Help", /Rocket Designer/.test(f1page), f1page);
  });

  // ---------------------------------------------------------------- Simple mode from a kit and from an .ork file (CERT-07, S1)
  await section("simple", async () => {
    // the launcher passes no --ork: the fixture run_T17 fixtures wrote beside the results
    const orkPath = args.ork || path.join(OUT, "fixtures", "simple.ork");
    const ork = fs.existsSync(orkPath) ? fs.readFileSync(orkPath).toString("base64") : null;
    for (const start of ["kit", "ork"]) {
      await api("POST", "/v1/project/new", { name: `Simple ${start}` });
      await refresh();
      await nav("simple");
      await waitFor(() => window.__simple && window.__simple.state.st, null, 20000);
      const steps = [];
      const cmp = async (wizSel, pageRef) => {
        const wiz = await ev((s) => ((document.getElementById(s) || {}).textContent || "").trim(), wizSel);
        await nav(pageRef.split("#")[0]);
        await settle(pageRef.startsWith("designer#") ? 1500 : 900);
        const mod = await screenText(pageRef);
        await nav("simple");
        await settle(700);
        return { key: wizSel, wizard: wiz, module_page: mod };
      };
      if (start === "kit") await ev(() => window.__simple.startKit());
      else if (ork) await ev(async (b) => { const bin = atob(b); const u = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i); await window.__simple.importOrk(new File([u], "simple.ork")); }, ork);
      const ok1 = await waitFor(() => window.__simple.state.st && window.__simple.state.st.rocket.done, null, 30000)
        && await waitFor(() => /\d/.test((document.getElementById("sw-length") || {}).textContent || ""), null, 15000);
      if (start === "kit") await shotOnce("simple", "rocket_kit");
      steps.push({ id: "rocket", ok: !!ok1, why: ok1 ? "" : "no rocket", numbers: ok1 ? [await cmp("sw-length", "designer#rd-strip-length")] : [] });
      await ev(() => window.__simple.go("stability"));
      await settle(800);
      const mOk = await waitFor(() => /\d/.test((document.getElementById("sw-margin") || {}).textContent || ""), null, 15000);
      steps.push({ id: "stability", ok: !!mOk, numbers: mOk ? [await cmp("sw-margin", "designer#rd-strip-margin")] : [] });
      if (start === "kit") await shotOnce("simple", "stability");
      await ev(() => window.__simple.go("motor"));
      await settle(800);
      const mounts = await ev(() => window.__simple.state.st.motor.mount_ids);
      if (!(await ev(() => window.__simple.state.st.motor.done))) await ev(([m]) => window.__simple.useMotor(m, "generic:generic-h", "GEN-H"), [mounts[0]]);
      await ev(() => window.__simple.go("motor"));
      const motOk = await waitFor(() => /\d/.test((document.getElementById("sw-mass") || {}).textContent || ""), null, 15000);
      steps.push({ id: "motor", ok: !!motOk, numbers: motOk ? [await cmp("sw-mass", "designer#rd-strip-mass")] : [] });
      if (start === "kit") await shotOnce("simple", "motor");
      await ev(() => window.__simple.go("parachute"));
      // before the first solve the step already has the rocket's parachute and the button that solves it
      const chute = await ev(() => !!document.getElementById("sw-chute-d") && !!document.getElementById("sw-solve-recovery"));
      await ev(() => window.__simple.solveRecovery());
      await ev(() => window.__simple.go("parachute"));
      await waitFor(() => window.__simple.state.st.parachute.status === "solved", null, 60000);
      // a parachute left closed (the kit's generic motor has a plugged ejection charge): the step says so, and the flyer picks
      // "apogee" in the step's own Deploys-at list, as the warning asks
      if (!(await ev(() => window.__simple.state.st.parachute.done))) {
        R.simple_notes = R.simple_notes || [];
        R.simple_notes.push({ start, warning: await ev(() => ((document.getElementById("sw-chute-warnings") || {}).textContent || "").trim()) });
        await ev(() => { const s = document.getElementById("sw-chute-event"); s.value = "apogee"; s.dispatchEvent(new Event("change")); });
        await waitFor(() => window.__simple.state.st.parachute.done, null, 60000);
        await ev(() => window.__simple.go("parachute"));
      }
      const pOk = await waitFor(() => window.__simple.state.st.parachute.done, null, 60000);
      const pNums = await waitFor(() => /\d/.test((document.getElementById("sw-descent") || {}).textContent || ""), null, 15000);
      steps.push({ id: "parachute", ok: chute && !!pOk && !!pNums, why: !chute ? "the step does not show the rocket's parachute before the solve" : pOk ? (pNums ? "" : "no descent rate shown") : "no parachute opens",
        numbers: pNums ? [await cmp("sw-descent", "structures#sr-kpi-main")] : [] });
      if (start === "kit") await shotOnce("simple", "parachute");
      await ev(() => window.__simple.go("flight_card"));
      await ev(() => window.__simple.fly());
      await api("POST", "/v1/flycard/fields", { card: { flyer: "S. Flyer", member_number: "777", site_name: "Club field" } });
      await api("POST", "/v1/cert/select", { org: "NAR", level: "L1" });
      await ev(() => window.__simple.load());
      await ev(() => window.__simple.go("flight_card"));
      const fOk = await waitFor(() => /\d/.test((document.getElementById("sw-apogee") || {}).textContent || ""), null, 60000);
      const nums = fOk ? [await cmp("sw-apogee", "flight#fl-kpi-apogee")] : [];
      const ex = await ev(() => window.__simple.exportCard());
      steps.push({ id: "flight_card", ok: !!fOk && !!(ex && ex.name), numbers: nums, why: ex ? "" : "no PDF" });
      if (start === "kit") await shotOnce("simple", "flight_card");
      const mods = (await api("GET", "/v1/project/status")).body.modules;
      R.simple[start] = { steps, flight_card_pdf: ex ? ex.name : null, modules_solved: Object.entries(mods).filter(([, v]) => v.status === "solved").map(([k]) => k) };
      cov("CERT-07", `Simple mode from ${start === "kit" ? "a kit" : "an .ork file"} to a flight card PDF, every number = the module page's`,
        steps.every((s) => s.ok && s.numbers.every((n) => n.wizard === n.module_page)), steps);
    }
  });

  async function shotOnce(p, n) { await both(p, n); }

  // ---------------------------------------------------------------- 1280 x 720 and finish
  await size(1280, 720);
  await nav("reports");
  await settle(600);
  await shot("reports", "builder", "dark", 1280, 720);
  await size(W, H);
  await api("POST", "/v1/project/new", { name: "Untitled" });
  await refresh();
  R.http_errors = httpErrors;
  R.all_console_errors = allErrors.filter((e) => !EXPECTED.test(e));
  R.console_errors = R.all_console_errors.length;
  const ext = requests.filter((u) => { try { return new URL(u).origin !== origin && !u.startsWith("data:") && !u.startsWith("blob:"); } catch (_) { return false; } });
  R.requests = { total: requests.length, external: ext.length, external_urls: ext.slice(0, 5) };
  R.help.offline = ext.length === 0;
  cov("UX-HE1", "no request left the sidecar's origin during the page run (KaTeX, fonts and PDFs are local)", ext.length === 0, R.requests);
  cov("UX-RP2", "0 console errors in the run", R.console_errors === 0, R.all_console_errors.slice(0, 3));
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
    log(`e2e_T17: ${R.screenshots.length} screenshots, ${Object.values(R.coverage).flat().length} assertions, ${fails.length} failed; ${R.console_errors} console errors`);
    for (const f of fails) log(`  failed: ${f}`);
    await closeSoon(handle);
    process.exit(0);
  } catch (e) {
    console.error(`e2e_T17: could not run: ${homeOut(String(e.stack || e))}`);
    try { if (handle) await closeSoon(handle); } catch (_) { /* ignore */ }
    process.exit(2);
  }
})();
