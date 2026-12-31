#!/usr/bin/env node
// before_T32.cjs - how the pages were before T32 (ADR-036), measured with the same questions the page run asks: node before_T32.cjs URL PROJECT OUT.json [page,page]
const pw = require("playwright"), fs = require("fs"), path = require("path");
const [, , url, proj, out, only] = process.argv, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await pw.chromium.launch({ headless: true, ignoreDefaultArgs: ["--hide-scrollbars"], args: ["--no-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await b.newPage({ viewport: { width: 1536, height: 864 } }), errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); }); page.on("pageerror", (e) => errors.push(e.message.slice(0, 200)));
  await page.goto(url); await page.waitForFunction(() => window.__rs && window.__rs.shell && window.__rs.shell.shellVisibleMs); await sleep(1500);
  await page.evaluate(async (text) => { const post = (p, b) => fetch(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }); await post("/v1/project/open", { text, filename: "all.rocketstudio", discard: true }); await post("/v1/project/settings", { mode: "full" }); await window.__rs.project.refresh(); }, fs.readFileSync(proj, "utf8"));
  await page.evaluate(fs.readFileSync(path.join(__dirname, "probe.js"), "utf8"));
  const tabs = (await page.evaluate(async () => { const m = await import("/static/js/nav.js"); return m.orderedPages("full").flatMap((id) => { const t = m.PAGES[id].tabs || []; return t.length ? t.map((x) => [id, x]) : [[id, null]]; }); })).filter(([id]) => !only || only.split(",").includes(id));
  const R = { tabs: {} };
  for (const [id, tab] of tabs) {
    await page.evaluate(async ([id, tab]) => { location.hash = "#/" + id; await window.__rs.route(); const pg = window.__rs.shell.pages.get(id); if (tab && pg) { if (id === "settings") pg.show(tab); else if (pg.frame) pg.frame.setTab([...pg.frame.tabsEl.children].findIndex((b) => b.textContent === tab)); } }, [id, tab]);
    await sleep(800);
    const r = await page.evaluate(() => { const P = window.__probe, f = P.fields(); return { fields: f.length, no_help: f.filter((x) => x.text.length < 20).map((x) => `${x.el} | ${x.label}`), numbers: P.numbers(), cut: P.cut(), lines: P.lines(), edges_low: P.edges().filter((e) => e.ratio < 3).map((e) => `${e.el} ${e.ratio.toFixed(2)}`) }; });
    R.tabs[`${id}/${tab || ""}`] = r;
  }
  R.console_errors = errors; fs.writeFileSync(out, JSON.stringify(R, null, 1));
  const s = (k) => Object.values(R.tabs).reduce((n, t) => n + (Array.isArray(t[k]) ? t[k].length : t[k]), 0);
  console.log(tabs.length, "tabs; fields", s("fields"), "without help", s("no_help"), "numbers", s("numbers"), "cut", s("cut"), "weak edges", s("edges_low"), "errors", errors.length);
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
