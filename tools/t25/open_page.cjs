#!/usr/bin/env node
// open_page.cjs URL DONE_FILE - opens the development sidecar's page in Chromium and keeps it open until the tour has written its report
// (tools/t25/capture.py). Exit 0 when the report came within 15 minutes.
"use strict";
const fs = require("fs");
const [url, done] = process.argv.slice(2);
(async () => {
  let pw = null;
  for (const m of [process.env.PLAYWRIGHT_CORE, "playwright-core", "playwright"].filter(Boolean)) { try { pw = require(m); break; } catch (_) { /* next */ } }
  if (!pw) throw new Error("playwright not found");
  const b = await pw.chromium.launch({ headless: true, args: ["--no-sandbox", "--disable-background-networking", "--disable-component-update", "--no-first-run", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await b.newPage({ viewport: { width: 1536, height: 864 } });
  page.on("pageerror", (e) => console.log("page error:", String(e).slice(0, 300)));
  await page.goto(url);
  const end = Date.now() + 15 * 60000;
  while (!fs.existsSync(done) && Date.now() < end) await new Promise((r) => setTimeout(r, 500));
  await b.close();
  process.exit(fs.existsSync(done) ? 0 : 1);
})().catch((e) => { console.log(String(e.stack || e).slice(0, 1500)); process.exit(2); });
