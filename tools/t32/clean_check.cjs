#!/usr/bin/env node
// clean_check.cjs - the installed app on a computer that never had it (verify_T32 I1), driven over CDP by tools/t32/clean_install.ps1.
//   --mode first   the window with its version and the offer of the tour; the ten example projects opened and solved, every number against examples/goldens within 1e-9
//   --mode again   the second start: when the window was there
// Usage: node clean_check.cjs --cdp 9336 --mode first --t0 <epoch ms of the start> --goldens <repo>/examples/goldens --install <folder> --out <json>
"use strict";
const fs = require("fs");
const path = require("path");
const args = {};
for (let i = 2; i < process.argv.length; i++) { const a = process.argv[i]; if (a.startsWith("--")) { args[a.slice(2)] = process.argv[i + 1]; i++; } }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const RTOL = 1e-9, ZERO = 1e-12;          // tools/verify_T18.py compare_golden

function pw() {
  for (const t of [process.env.PLAYWRIGHT_CORE, "playwright-core", "playwright"].filter(Boolean)) { try { const m = require(t); if (m.chromium) return m; } catch (_) { /* next */ } }
  throw new Error("playwright-core not found; set PLAYWRIGHT_CORE");
}

/** The solved numbers beside the stored ones. */
function compare(g, v) {
  let worst = 0, at = null, n = 0;
  const missing = Object.keys(g).filter((k) => !(k in v)), extra = Object.keys(v).filter((k) => !(k in g)), bad = [];
  for (const k of Object.keys(g)) {
    if (!(k in v)) continue;
    const m = Math.max(Math.abs(g[k]), Math.abs(v[k])), d = Math.abs(g[k] - v[k]);
    n += 1;
    if (m > ZERO && !(d <= RTOL * m)) bad.push(k);
    if (m > ZERO && !(d / m <= worst)) { worst = d / m; at = k; }
  }
  return { values: n, difference: worst, at, bad: bad.slice(0, 5), missing: missing.slice(0, 5), extra: extra.slice(0, 5), equal_to_golden: n > 0 && !bad.length && !missing.length && !extra.length };
}

(async () => {
  const out = { mode: args.mode, errors: [] };
  let browser;
  try {
    const { chromium } = pw();
    for (let k = 0; k < 120 && !browser; k++) { try { browser = await chromium.connectOverCDP(`http://127.0.0.1:${args.cdp}`, { timeout: 5000 }); } catch (_) { await sleep(500); } }
    if (!browser) throw new Error("the app offers no debugging port");
    let page = null;
    for (let k = 0; k < 240 && !page; k++) {
      for (const c of browser.contexts()) for (const p of c.pages()) if (/^http:\/\/127\.0\.0\.1:\d+\//.test(p.url()) && !p.url().includes("/auth")) page = p;
      if (!page) await sleep(250);
    }
    if (!page) throw new Error("the app's window never reached its first page");
    await page.waitForFunction(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, { timeout: 60000 });
    out.shell_visible_s = Math.round(await page.evaluate(() => window.__rs.shell.shellVisibleMs) - Number(args.t0)) / 1000;
    const api = (m, p, b) => page.evaluate(async ([m, p, b]) => { const r = await fetch(p, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) }); return { status: r.status, body: await r.json().catch(() => null) }; }, [m, p, b]);
    out.version = await page.evaluate(() => (document.querySelector(".app-version") || {}).textContent || "");
    if (args.mode === "first") {
      await page.waitForFunction(() => { const e = document.getElementById("home-welcome"); return e && e.offsetParent; }, null, { timeout: 20000 }).then(() => { out.tour_offered = true; }, () => { out.tour_offered = false; });
      for (let k = 0; k < 240; k++) { const e = ((await api("GET", "/v1/status")).body || {}).engines || {}; out.engines = Object.fromEntries(["thermo", "flight"].map((n) => [n, (e[n] || {}).state])); if (Object.values(out.engines).every((s) => s === "ready")) break; await sleep(500); }
      const st = (await api("GET", "/v1/status")).body || {}, exe = String((st.sidecar || {}).executable || "");
      out.runs_from_the_install_folder = !!exe && path.resolve(exe).toLowerCase().startsWith(path.resolve(args.install).toLowerCase());
      const job = async (route, body) => {
        const r = await api("POST", route, body), id = r.body && r.body.job_id;
        if (!id) return `no job (${r.status})`;
        for (let k = 0; k < 2400; k++) { const s = (await api("GET", `/v1/jobs/${id}`)).body || {}; if (["done", "failed", "cancelled"].includes(s.state)) return s.state; await sleep(250); }
        return "not finished in 10 minutes";
      };
      out.examples = [];
      for (const e of ((await api("GET", "/v1/examples")).body || {}).examples || []) {          // the order of tools/t32/goldens.py
        const m = e.modules || [], t = Date.now(), jobs = [];
        await api("POST", "/v1/examples/open", { id: e.id });
        if (m.includes("solid")) jobs.push(await job("/v1/project/solve", { module: "solid", force: true }));
        if (m.includes("flight")) jobs.push(await job("/v1/flight/solve", {}), await job("/v1/recovery/solve", {})); else jobs.push(await job("/v1/project/solve", { module: "all" }));
        const v = ((await api("GET", "/v1/examples/values")).body || {}).values || {}, g = JSON.parse(fs.readFileSync(path.join(args.goldens, `${e.id}.json`), "utf8")).values;
        const r = { example: e.id, jobs, seconds: (Date.now() - t) / 1000, ...compare(g, v) };
        r.equal_to_golden = r.equal_to_golden && jobs.every((x) => x === "done");
        out.examples.push(r);
        console.log(`${e.id}: ${jobs.join(", ")}; ${r.values} values, largest difference ${r.difference.toExponential(1)}; ${r.equal_to_golden ? "equal" : "NOT equal"} (${r.seconds.toFixed(1)} s)`);
      }
    }
  } catch (e) { out.errors.push(String(e.stack || e).slice(0, 800)); console.log(out.errors[0]); }
  fs.writeFileSync(args.out, JSON.stringify(out, null, 1) + "\n");
  process.exit(out.errors.length ? 1 : 0);
})();
