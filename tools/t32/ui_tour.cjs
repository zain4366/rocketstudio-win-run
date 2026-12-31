// The evaluation done the way its steps say it, in the real page (verify_T32 G3; used by e2e_T32.cjs and by hand:
//   node tools/t32/ui_tour.cjs URL [photograph folder]).
// Each step: is it open before, is it ticked by the app itself afterwards, how long was the wait for the app.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const state = (page) => page.evaluate(async () => (await import("/static/js/evaluate.js")).evaluateState());

const DO = {
  open: async (p) => { await p.click('[data-example="l1-generic-h"]'); },
  fly: async (p) => { await p.click("#primary .primary-action"); },
  watch: async (p) => { await p.click("#rp-play"); },
  change: async (p) => {
    await p.click('[role="treeitem"][data-type="trapezoid_fins"]');
    await p.waitForSelector("#rd-f-span_m");
    const f = p.locator("#rd-f-span_m");
    await f.fill("75 mm");
    await f.press("Enter");
  },
  again: async (p) => { await p.click("#primary .primary-action"); },
  motor: async (p) => { await p.fill("#ml-search", "generic h"); await p.click('.ml-row[data-key="generic:generic-h"]'); },
  safe: async () => {},
  spread: async (p) => { await p.click("#primary .primary-action"); },
  report: async (p) => { await p.click("#primary .primary-action"); },
  trust: async () => {},
};
/** Until the button of the page can be pressed: the engines and the page may still be starting. */
const ready = (p) => p.waitForFunction(() => { const b = document.querySelector("#primary .primary-action"); return b && !b.disabled; }, null, { timeout: 60000 });

async function evaluateWalk(page, { shots = null, limit_s = 240, only = null } = {}) {
  const ids = await page.evaluate(async () => (await (await import("/static/js/guided.js")).guidedSteps()).evaluate.map((s) => s.id)).then((l) => (only ? l.slice(0, only) : l));
  const out = [];
  for (const id of ids) {
    const go = await page.$("#eval-go");
    if (go) await go.click();
    await sleep(700);
    const before = await state(page), row = { id, open_before: before.at === id && (!before.done.includes(id) || ["safe", "trust"].includes(id)), done_by_itself: false, waited_s: 0 };
    if (["safe", "trust"].includes(id)) row.open_before = !!go;                     // to go there is the step
    if (["fly", "again", "spread", "report"].includes(id)) await ready(page);
    try {
      await DO[id](page);
      const t0 = Date.now();
      while (!(await state(page)).done.includes(id) && Date.now() - t0 < 1000 * limit_s) await sleep(100);
      row.done_by_itself = (await state(page)).done.includes(id);
      row.waited_s = (Date.now() - t0) / 1000;
    } catch (e) { row.error = String(e.message).replace(/\u001b\[\d+m/g, "").slice(0, 700); }
    await sleep(600);
    row.says = await page.evaluate(() => (document.querySelector("#evaluate .eval-text p") || {}).textContent);
    if (shots) await page.screenshot({ path: `${shots}/e-${out.length}-${id}.png` });
    out.push(row);
    if (!row.done_by_itself) { const s = await page.$("#eval-skip"); if (s) await s.click(); continue; }
    const next = await page.$("#eval-next");
    if (next) { await next.click(); await sleep(200); }
  }
  return out;
}
module.exports = { evaluateWalk, evaluateState: state };

if (require.main === module) (async () => {
  const b = await require("playwright").chromium.launch({ headless: true, args: ["--no-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await b.newPage({ viewport: { width: 1536, height: 864 } }), errs = [];
  page.on("console", (m) => { if (m.type() === "error") errs.push(m.text()); });
  page.on("pageerror", (e) => errs.push(`pageerror ${e.message}`));
  await page.goto(process.argv[2]);
  await page.waitForSelector("#welcome-evaluate");
  await page.click("#welcome-evaluate");
  await page.waitForSelector("#evaluate");
  for (const r of await evaluateWalk(page, { shots: process.argv[3], limit_s: 75 })) console.log(JSON.stringify(r));
  console.log("errors", errs);
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
