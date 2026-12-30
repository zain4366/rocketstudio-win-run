// what the first visit of the flow field page waits for, in the installed app on a machine without a graphics card
const { spawn, execSync } = require("child_process"); const { chromium } = require(process.env.PLAYWRIGHT_CORE);
const exe = process.argv[2]; const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  for (const [k, flags] of [["visit", ""], ["visit", ""], ["card", ""], ["card", ""], ["visit", "--enable-unsafe-webgpu --ignore-gpu-blocklist"], ["late", ""], ["late", ""]]) {
    const port = 9400 + Math.floor(Math.random() * 500), env = { ...process.env, ROCKETSTUDIO_EXTRA_BROWSER_ARGS: `--remote-debugging-port=${port} ${flags}`.trim() };
    const p = spawn(exe, [], { env, stdio: "ignore" }); let out = "no page";
    try {
      let b = null; for (let i = 0; i < 40 && !b; i++) { try { b = await chromium.connectOverCDP(`http://127.0.0.1:${port}`, { timeout: 4000 }); } catch (_) { await sleep(1000); } }
      let page = null; for (let i = 0; i < 60 && !page; i++) { for (const c of b.contexts()) for (const q of c.pages()) if (/^http:\/\/127/.test(q.url())) page = q; await sleep(500); }
      await sleep(4000);
      out = JSON.stringify(await page.evaluate(async (k) => {
        const wait = (ms) => new Promise((r) => setTimeout(r, ms)), r = {}, laf = [];
        new PerformanceObserver((l) => { for (const e of l.getEntries()) laf.push({ at: Math.round(e.startTime), ms: Math.round(e.duration), block: Math.round(e.blockingDuration), render: Math.round(e.renderStart ? e.startTime + e.duration - e.renderStart : 0), scripts: (e.scripts || []).map((s) => `${s.invoker} ${Math.round(s.duration)} ${s.sourceFunctionName} ${String(s.sourceURL).split("/").pop()}`).slice(0, 5) }); }).observe({ type: "long-animation-frame" });
        const card = async () => { let worst = 0, last = performance.now(), on = true; const f = () => { const t = performance.now(); worst = Math.max(worst, t - last); last = t; if (on) requestAnimationFrame(f); }; requestAnimationFrame(f); await wait(100); worst = 0; const t = performance.now(), q = navigator.gpu.requestAdapter({}), sync = performance.now() - t; const a = await q, all = performance.now() - t; await wait(200); on = false; return { sync: Math.round(sync), all: Math.round(all), longest_frame: Math.round(worst), got: !!a }; };
        const nav = async (id) => { const shown = new Promise((r) => addEventListener("rs:pageshown", (e) => r(e.detail && e.detail.ms), { once: true })); location.hash = `#/${id}`; const ms = await Promise.race([shown, wait(4000).then(() => null)]); await wait(300); return Math.round(ms); };
        if (k === "card") r.card = [await card(), await card(), await card()];
        await nav("home"); r.liquid = await nav("liquid"); await nav("home"); r.nozzle = await nav("nozzle"); await nav("home");
        const real = navigator.gpu.requestAdapter.bind(navigator.gpu); r.asked = [];
        navigator.gpu.requestAdapter = async (...a) => { if (k === "late") await wait(400); const t = performance.now(), q = real(...a), s = performance.now() - t; const x = await q; r.asked.push([Math.round(t), Math.round(s), Math.round(performance.now() - t)]); return x; };
        const t0 = performance.now(); r.t0 = Math.round(t0); r.flowfield = await nav("flowfield"); await wait(500); await nav("home"); r.again = await nav("flowfield"); r.frames = laf.filter((x) => x.at > t0 - 50); return r; }, k));
      await b.close();
    } catch (e) { out = "ERR " + e.message.slice(0, 300); }
    console.log(`${k} ${flags}: ${out}`);
    try { execSync(`taskkill /T /F /PID ${p.pid}`, { stdio: "ignore" }); } catch (_) { /* gone */ }
    await sleep(3000);
  }
  process.exit(0);
})();
