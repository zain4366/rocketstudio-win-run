#!/usr/bin/env node
// clean_check.cjs - the owner's clean-account check of the installed app (verify_T18 C1), driven over CDP by
// tools/t18/owner_clean_install.ps1: the app runs its frozen sidecar and bundled UI from the install folder; every example opens,
// solves end to end and equals its golden (examples/goldens, read from the repository) within 1e-9; a PDF is exported (its path
// and SHA-256 recorded); the ThrustCurve.org motors shipped in the app listed and one flown (MOT-07, bundled_check.cjs). Writes <out>.
// Usage: node clean_check.cjs --cdp 9334 --out <json> --goldens <repo>\examples\goldens --install <install dir>
"use strict";
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const args = {};
for (let i = 2; i < process.argv.length; i++) { const a = process.argv[i]; if (a.startsWith("--")) { args[a.slice(2)] = process.argv[i + 1]; i++; } }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const RTOL = 1e-9, ZERO = 1e-12;
const EXAMPLES = ["l1-generic-h", "l2-generic-j", "l3-generic-m", "knsb-dual-deploy", "rocketpy-valetudo"];

function pw() {
  for (const t of [process.env.PLAYWRIGHT_CORE, "playwright-core"].filter(Boolean)) { try { const m = require(t); if (m.chromium) return m; } catch (_) { /* next */ } }
  throw new Error("playwright-core not found; set PLAYWRIGHT_CORE");
}

(async () => {
  const out = { source: "owner", date: new Date().toISOString(), examples: {}, errors: [] };
  let browser;
  try {
    const { chromium } = pw();
    for (let k = 0; k < 60 && !browser; k++) { try { browser = await chromium.connectOverCDP(`http://127.0.0.1:${args.cdp}`, { timeout: 5000 }); } catch (_) { await sleep(1000); } }
    if (!browser) throw new Error("no CDP endpoint");
    let page = null;
    for (let k = 0; k < 120 && !page; k++) {
      for (const c of browser.contexts()) for (const p of c.pages()) if (/^http:\/\/127\.0\.0\.1:\d+\//.test(p.url()) && !p.url().includes("/auth")) page = p;
      if (!page) await sleep(500);
    }
    if (!page) throw new Error("the app window never reached the sidecar page");
    await page.waitForFunction(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs, null, { timeout: 60000 });
    const api = (m, p, b) => page.evaluate(async ([m, p, b]) => { const r = await fetch(p, { method: m, headers: { "Content-Type": "application/json" }, body: b === undefined ? undefined : JSON.stringify(b) }); return { status: r.status, body: await r.json().catch(() => null) }; }, [m, p, b]);
    const job = async (route, body) => {
      const r = await api("POST", route, body || {});
      const id = r.body && r.body.job_id;
      if (!id) return r.status === 200 ? "done" : "failed";
      for (let k = 0; k < 2400; k++) { const s = (await api("GET", `/v1/jobs/${id}`)).body || {}; if (["done", "failed", "cancelled"].includes(s.state)) return s.state; await sleep(500); }
      return "timeout";
    };
    const st = (await api("GET", "/v1/status")).body || {};
    const diag = (await api("GET", "/v1/diagnostics")).body || {};
    const inst = path.resolve(args.install).toLowerCase();
    const exe = String((st.sidecar || {}).executable || "");
    out.sidecar_executable = exe;
    out.sidecar_frozen = !!(st.sidecar || {}).frozen && path.resolve(exe).toLowerCase().startsWith(inst);
    const ui = String(((diag.paths || {}).ui_dir) || ((diag.paths || {}).ui) || "");
    out.ui_dir = ui;
    out.ui_bundled = !!ui && path.resolve(ui).toLowerCase().startsWith(inst);
    for (const eid of EXAMPLES) {
      const r = { jobs: {} };
      await api("POST", "/v1/examples/open", { id: eid });
      const s = (await api("GET", "/v1/project/status")).body || {};
      if ((s.modules || {}).solid) r.jobs.solid = await job("/v1/project/solve", { module: "solid", force: true });
      r.jobs.flight = await job("/v1/flight/solve", {});
      r.jobs.recovery = await job("/v1/recovery/solve", {});
      const v = ((await api("GET", "/v1/examples/values")).body || {}).values || {};
      const g = JSON.parse(fs.readFileSync(path.join(args.goldens, `${eid}.json`), "utf8")).values || {};
      let worst = 0, wkey = null;
      const bad = [], missing = Object.keys(g).filter((k) => !(k in v)), extra = Object.keys(v).filter((k) => !(k in g));
      for (const k of Object.keys(g)) {
        if (!(k in v)) continue;
        const a = g[k], b = v[k];
        const m = Math.max(Math.abs(a), Math.abs(b));
        const ok = (Math.abs(a) <= ZERO && Math.abs(b) <= ZERO) || Math.abs(a - b) <= RTOL * m;
        if (!ok) bad.push(k);
        if (m > ZERO && Math.abs(a - b) / m > worst) { worst = Math.abs(a - b) / m; wkey = k; }
      }
      Object.assign(r, { values: Object.keys(v).length, max_rel: worst, worst: wkey, bad: bad.slice(0, 5), missing: missing.slice(0, 5), extra: extra.slice(0, 5),
        equal_golden: !bad.length && !missing.length && !extra.length && Object.keys(g).length > 0 });
      out.examples[eid] = r;
      console.log(`${eid}: ${JSON.stringify(r.jobs)} ${r.values} values, max rel ${worst.toExponential(2)}, equal ${r.equal_golden}`);
    }
    const ex = await api("POST", "/v1/reports/export", { kind: "flight" });
    const pdfPath = ex.body && ex.body.path;
    out.pdf_path = pdfPath || null;
    if (pdfPath && fs.existsSync(pdfPath)) out.pdf_sha256 = crypto.createHash("sha256").update(fs.readFileSync(pdfPath)).digest("hex");
    // MOT-07: the ThrustCurve.org snapshot on a fresh account (no download): listed in full, an H motor from it flown
    out.bundled_motors = await require("./bundled_check.cjs").bundledCheck(api, job);
    console.log(`bundled motors: ${out.bundled_motors.state}, listed ${out.bundled_motors.listed}, ok ${out.bundled_motors.ok}`);
  } catch (e) { out.errors.push(String(e.stack || e)); }
  fs.mkdirSync(path.dirname(args.out), { recursive: true });
  fs.writeFileSync(args.out, JSON.stringify(out, null, 1) + "\n");
  console.log(`clean_check: ${Object.values(out.examples).filter((x) => x.equal_golden).length} of ${EXAMPLES.length} examples equal their goldens; PDF ${out.pdf_sha256 ? "yes" : "NO"}; errors ${out.errors.length}`);
  process.exit(0);
})();
